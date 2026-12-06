"""Route tests for GET /jobs — overlap ranking, matched/missing, paging, per-user.

Needs Postgres (real job_postings/user_skills); Redis faked. Two users with different
skills must get different rankings (design §9, F6).
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import NullPool, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.sessions import create_session
from app.config import get_settings
from app.deps import get_db, get_redis
from app.main import create_app
from app.models import Course, CourseSkill, JobPosting, JobSkill, Skill, User, UserSkill
from app.nlp.taxonomy import get_skill_by_id

SUB_PREFIX = "jobs-test-"
COMPANY_PREFIX = "jobs-test-"
NOW = datetime.now(UTC)
OBSOLETE_SKILL = "jobs-test-obsolete"


@pytest.fixture
async def sessionmaker_() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    try:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable, skipping jobs route test: {exc}")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        course = Course(
            platform="jobs-test",
            external_id="course",
            title="Catalog course",
            url="https://example.com",
        )
        session.add(course)
        await session.flush()
        for key in ("python", "fastapi", "react", "typescript", "docker"):
            session.add(CourseSkill(course_id=course.id, skill_id=key))
        await session.commit()
    yield maker
    async with maker() as session:
        await session.execute(delete(Course).where(Course.platform == "jobs-test"))
        await session.execute(delete(User).where(User.google_sub.startswith(SUB_PREFIX)))
        await session.execute(
            delete(JobPosting).where(JobPosting.company.startswith(COMPANY_PREFIX))
        )
        await session.execute(delete(Skill).where(Skill.id == OBSOLETE_SKILL))
        await session.commit()
    await engine.dispose()


@pytest.fixture
def fake_redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


async def seed_skill(session: AsyncSession, skill_id: str) -> None:
    skill = get_skill_by_id(skill_id)
    assert skill is not None
    await session.execute(
        pg_insert(Skill)
        .values(
            id=skill.id,
            display_name=skill.canonical_name,
            category=skill.category,
            priority_rank=skill.priority_rank,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )


async def make_user(session: AsyncSession, suffix: str, skill_ids: list[str]) -> User:
    user = User(
        google_sub=SUB_PREFIX + suffix, email=f"{suffix}@example.com", target_experience="junior"
    )
    session.add(user)
    await session.flush()
    for skill_id in skill_ids:
        session.add(UserSkill(user_id=user.id, skill_id=skill_id, source="manual"))
    await session.commit()
    return user


async def make_job(
    session: AsyncSession,
    name: str,
    skill_ids: list[str],
    *,
    days_ago: int = 1,
    opened_days_ago: int | None = None,
    level: str | None = "junior",
) -> uuid.UUID:
    job = JobPosting(
        company=f"{COMPANY_PREFIX}{name}",
        gh_job_id=name,
        title=f"{name} role",
        location="Remote - US",
        url=f"https://boards.greenhouse.io/x/jobs/{name}",
        jd_text="text",
        posted_at=NOW - timedelta(days=days_ago),
        first_published_at=NOW - timedelta(days=opened_days_ago)
        if opened_days_ago is not None
        else None,
        experience_level=level,
    )
    session.add(job)
    await session.flush()
    for skill_id in skill_ids:
        session.add(JobSkill(job_id=job.id, skill_id=skill_id))
    await session.commit()
    return job.id


async def signed_in_client(maker, fake_redis, user) -> AsyncClient:  # type: ignore[no-untyped-def]
    app = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    session_id = await create_session(fake_redis, user.id, get_settings().session_ttl_seconds)
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    client.cookies.set(get_settings().session_cookie_name, session_id)
    return client


async def test_ranking_matched_missing_and_per_user_scoping(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        for skill_id in ("python", "fastapi", "react", "typescript", "docker"):
            await seed_skill(session, skill_id)
        await session.commit()

        alice = await make_user(session, "alice", ["python", "fastapi"])
        bob = await make_user(session, "bob", ["react", "typescript"])

        job_py = await make_job(session, "py", ["python", "fastapi"], days_ago=1)
        job_fe = await make_job(session, "fe", ["react", "typescript"], days_ago=1)
        await make_job(session, "ops", ["docker"], days_ago=2)

    # Alice (python/fastapi) ranks the Python job first, with the right matched/missing.
    async with await signed_in_client(sessionmaker_, fake_redis, alice) as client:
        alice_jobs = (await client.get("/jobs")).json()

    assert alice_jobs[0]["id"] == str(job_py)
    assert alice_jobs[0]["url"] == "https://boards.greenhouse.io/x/jobs/py"
    assert alice_jobs[0]["overlap"] == 2
    assert {s["id"] for s in alice_jobs[0]["matched_skills"]} == {"python", "fastapi"}
    assert alice_jobs[0]["missing_skills"] == []
    # The frontend chip shape: {id, display_name, category}.
    assert {"id": "python", "display_name": "Python", "category": "language"} in alice_jobs[0][
        "matched_skills"
    ]

    # Bob (react/typescript) ranks the frontend job first instead — different ranking.
    async with await signed_in_client(sessionmaker_, fake_redis, bob) as client:
        bob_jobs = (await client.get("/jobs")).json()

    assert bob_jobs[0]["id"] == str(job_fe)
    assert bob_jobs[0]["overlap"] == 2
    # Bob has none of the Python job's skills — it's all "missing" for him.
    py_for_bob = next(j for j in bob_jobs if j["id"] == str(job_py))
    assert py_for_bob["overlap"] == 0
    assert {s["id"] for s in py_for_bob["missing_skills"]} == {"python", "fastapi"}


async def test_skill_coverage_then_match_count_then_opening_date_across_pages(
    sessionmaker_, fake_redis
) -> None:
    owned = [
        "python",
        "fastapi",
        "react",
        "typescript",
        "docker",
        "javascript",
        "go",
        "java",
        "cpp",
        "csharp",
        "rust",
        "ruby",
        "kotlin",
        "swift",
        "scala",
        "php",
        "flask",
        "django",
        "spring-boot",
        "angular",
        "vue-js",
        "node-js",
        "express",
        "redis",
        "postgresql",
        "mysql",
        "sqlite",
        "mongodb",
        "git",
        "linux",
        "bash",
        "kubernetes",
        "terraform",
    ]
    missing = ["ansible", "pandas", "numpy", "pytorch", "kafka-streams", "apache-spark"]
    assert len(owned) == 33

    async with sessionmaker_() as session:
        course_id = await session.scalar(select(Course.id).where(Course.platform == "jobs-test"))
        await session.execute(
            pg_insert(CourseSkill)
            .values([{"course_id": course_id, "skill_id": s} for s in owned + missing])
            .on_conflict_do_nothing()
        )
        user = await make_user(session, "coverage", owned)

        # Newer postings deliberately have fewer matches, to exercise every tie-break.
        await make_job(session, "empty", [], opened_days_ago=0)
        await make_job(session, "none", missing[:1], opened_days_ago=1)
        await make_job(session, "2-of-5", owned[:2] + missing[:3], opened_days_ago=2)
        await make_job(session, "4-of-10", owned[:4] + missing, opened_days_ago=3)
        await make_job(session, "1-of-2", owned[:1] + missing[:1], opened_days_ago=4)
        await make_job(session, "3-of-3-newer", owned[:3], opened_days_ago=5)
        await make_job(session, "3-of-3-older", owned[:3], opened_days_ago=6)
        await make_job(session, "33-of-33", owned, opened_days_ago=7)

    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        titles = []
        for offset in (0, 3, 6):
            response = await client.get("/jobs", params={"limit": 3, "offset": offset})
            assert response.status_code == 200
            titles.extend(row["title"] for row in response.json())

    assert titles == [
        "33-of-33 role",
        "3-of-3-newer role",
        "3-of-3-older role",
        "1-of-2 role",
        "4-of-10 role",
        "2-of-5 role",
        "empty role",
        "none role",
    ]


async def test_context_only_skills_do_not_rank_or_label_existing_jobs(
    sessionmaker_, fake_redis
) -> None:  # type: ignore[no-untyped-def]
    broad = "object-oriented-programming"
    async with sessionmaker_() as session:
        for skill_id in (broad, "full-stack-development", "python"):
            await seed_skill(session, skill_id)
        user = await make_user(session, "legacy", [broad, "python"])
        await make_job(session, "general", [broad, "full-stack-development"], days_ago=1)
        await make_job(session, "specific", ["python", broad], days_ago=2)

    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        jobs = (await client.get("/jobs")).json()
    specific, general = jobs
    assert specific["title"] == "specific role" and specific["overlap"] == 1
    assert [s["id"] for s in specific["matched_skills"]] == ["python"]
    assert specific["missing_skills"] == []
    assert general["overlap"] == 0 and general["matched_skills"] == general["missing_skills"] == []


async def test_only_recent_jobs_are_returned(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        await seed_skill(session, "python")
        await session.commit()
        user = await make_user(session, "recent", ["python"])
        fresh = await make_job(session, "fresh", ["python"], days_ago=1)
        await make_job(session, "stale", ["python"], days_ago=30)  # outside the 21-day window

    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        returned = (await client.get("/jobs")).json()

    ids = {j["id"] for j in returned}
    assert str(fresh) in ids
    assert all("stale" not in j["title"] for j in returned)


async def test_target_is_required_and_applies_before_ranking_or_paging(sessionmaker_, fake_redis):
    async with sessionmaker_() as session:
        await seed_skill(session, "python")
        user = await make_user(session, "target", ["python"])
        await make_job(session, "senior", ["python"], level="senior")
        await make_job(session, "unknown", ["python"], level=None)
        await make_job(session, "junior", [])
        user.target_experience = None
        await session.commit()

    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        assert (await client.get("/jobs")).json() == []
        async with sessionmaker_() as session:
            active_user = await session.get(User, user.id)
            active_user.target_experience = "junior"
            await session.commit()
        for sort in ("match", "newest"):
            rows = (await client.get("/jobs", params={"sort": sort, "limit": 1})).json()
            assert [row["experience_level"] for row in rows] == ["junior"]


async def test_newest_uses_original_opening_date_even_if_a_role_was_recently_edited(
    sessionmaker_, fake_redis
):
    async with sessionmaker_() as session:
        await seed_skill(session, "python")
        user = await make_user(session, "newest", ["python"])
        await make_job(session, "older", ["python"], days_ago=0, opened_days_ago=10)
        await make_job(session, "newer", [], days_ago=1, opened_days_ago=1)
        await make_job(session, "undated", [], days_ago=0)

    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        match = (await client.get("/jobs")).json()
        newest = (await client.get("/jobs", params={"sort": "newest"})).json()
        assert (await client.get("/jobs", params={"sort": "other"})).status_code == 422
    assert match[0]["title"] == "older role"
    assert [row["title"] for row in newest] == ["newer role", "older role", "undated role"]
    assert newest[1]["first_published_at"].startswith((NOW - timedelta(days=10)).date().isoformat())
    assert newest[2]["first_published_at"] is None


async def test_course_mapping_and_canonical_taxonomy_control_both_chips_and_ranking(
    sessionmaker_, fake_redis
):
    excluded = ["workday", "sftp", "salesforce", "opa", "genie"]
    async with sessionmaker_() as session:
        for key in [*excluded, "agda", "python", "docker"]:
            await seed_skill(session, key)
        # Simulate stale database-only skills and incorrect provider mappings.
        session.add(
            Skill(id=OBSOLETE_SKILL, display_name="Obsolete", category="tool", priority_rank=1)
        )
        course = await session.scalar(select(Course).where(Course.platform == "jobs-test"))
        for key in [*excluded, OBSOLETE_SKILL]:
            session.add(CourseSkill(course_id=course.id, skill_id=key))
        user = await make_user(session, "catalog", [*excluded, OBSOLETE_SKILL, "agda", "python"])
        session.add(UserSkill(user_id=user.id, skill_id="docker", source="removed"))
        await make_job(session, "real", ["python", "docker"], days_ago=2)
        await make_job(session, "hidden", [*excluded, OBSOLETE_SKILL, "agda"])
    async with await signed_in_client(sessionmaker_, fake_redis, user) as client:
        real, hidden = (await client.get("/jobs")).json()
    assert (real["title"], real["overlap"]) == ("real role", 1)
    assert [skill["id"] for skill in real["matched_skills"]] == ["python"]
    assert [skill["id"] for skill in real["missing_skills"]] == ["docker"]
    assert hidden["overlap"] == 0
    assert hidden["matched_skills"] == hidden["missing_skills"] == []


async def test_requires_authentication(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    app = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with sessionmaker_() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/jobs")
    assert response.status_code == 401
