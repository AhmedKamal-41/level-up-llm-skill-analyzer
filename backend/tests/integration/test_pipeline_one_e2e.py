"""Pipeline 1 end-to-end: run_pipeline_one over a fixture resume + JD.

Drives the real Arq task through all 8 steps with OpenAI mocked (embeddings + chat)
and R2 faked by moto. Needs Postgres. Asserts the run reaches 'completed' and the
Plan row holds the expected gap / courses / projects, and that a failing step marks
the run 'failed'.
"""

import importlib
import io
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from unittest.mock import AsyncMock

import boto3
import fakeredis.aioredis
import pytest
from arq import Retry
from docx import Document
from sqlalchemy import NullPool, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.plans import get_plan
from app.common.errors import PipelineStepError
from app.config import get_settings
from app.guest_runs import create_guest_run, read_guest_run
from app.llm.client import ChatResult
from app.llm.embeddings import skill_list_text
from app.models import Course, CourseSkill, CourseSkillEmbedding, Plan, Run, Skill, User, UserSkill
from app.nlp.taxonomy import get_skill_by_id
from app.rag import retriever
from app.storage.r2 import R2Storage
from app.workers import tasks

pytest.importorskip("moto")
from moto import mock_aws  # noqa: E402

# The digit-named step/orchestrator modules, loaded by string name.
orchestrator = importlib.import_module("app.pipeline_one")
step01 = importlib.import_module("app.pipeline_one.01_ingest")
step02 = importlib.import_module("app.pipeline_one.02_extract_text")
step06_logic = importlib.import_module("app.pipeline_one.06_select_courses.logic")
step07_logic = importlib.import_module("app.pipeline_one.07_generate_projects.logic")
step08_logic = importlib.import_module("app.pipeline_one.08_persist.logic")

QUERY_VECTOR = [1.0] + [0.0] * 1535
RESUME_TEXT = "Experienced Python developer skilled in FastAPI."
JD_TEXT = """Platform Engineer
Build reliable services for customer requests.
We need Python, FastAPI, Docker, and RAG experience."""

# All six cover one gap. The unrelated skills make their skill-list inputs distinct.
# The fixture vectors put them in the order below, independent of the job title.
COURSES = [
    ("Managing Docker Images", "Inspect and maintain Docker image layers.", "docker"),
    ("Building Retrieval Services", "Build RAG services for customer requests.", "rag"),
    ("Docker Networking", "Connect Docker containers across hosts.", "docker"),
    ("Docker for Service Releases", "Deploy and roll back Docker services.", "docker"),
    ("Document Retrieval", "Use RAG to retrieve relevant passages.", "rag"),
    ("Container Resource Limits", "Set Docker resource limits.", "docker"),
]


@pytest.fixture
async def sessionmaker_() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    try:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # DB down / not configured — not a failure
        pytest.skip(f"Postgres not reachable, skipping e2e: {exc}")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def moto_r2() -> Iterator[R2Storage]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="e2e-bucket")
        yield R2Storage(client, "e2e-bucket")


def make_docx(text_content: str) -> bytes:
    buffer = io.BytesIO()
    document = Document()
    document.add_paragraph(text_content)
    document.save(buffer)
    return buffer.getvalue()


def use_test_db(monkeypatch, maker) -> fakeredis.aioredis.FakeRedis:  # type: ignore[no-untyped-def]
    """Use a test-scoped sessionmaker and Redis for both run records and checkpoints."""
    fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    for module in (orchestrator, step08_logic):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: maker)
        monkeypatch.setattr(module, "get_redis_client", lambda: fake_redis)
    for name in ("05_retrieve_courses", "06_select_courses", "08_persist"):
        step = importlib.import_module(f"app.pipeline_one.{name}")
        monkeypatch.setattr(step, "get_sessionmaker", lambda: maker)
    return fake_redis


async def _make_user_and_run(maker) -> tuple[uuid.UUID, uuid.UUID]:  # type: ignore[no-untyped-def]
    async with maker() as session:
        user = User(google_sub=f"e2e-{uuid.uuid4()}", email="e2e@example.com")
        session.add(user)
        await session.flush()
        run = Run(user_id=user.id, status="queued")
        session.add(run)
        await session.commit()
        return user.id, run.id


@pytest.fixture
async def course_ids(sessionmaker_) -> AsyncIterator[list[uuid.UUID]]:  # type: ignore[no-untyped-def]
    ids = []
    async with sessionmaker_() as session:
        for position, (title, description, skill_id) in enumerate(COURSES):
            course = Course(
                platform="test",
                external_id=f"e2e-{position}",
                title=title,
                description=description,
                url=f"https://example.org/courses/{position}",
            )
            session.add(course)
            await session.flush()
            vector = [1.0, position / 10] + [0.0] * 1534
            tags = [skill_id, ("aws", "python", "linux", "git", "sql", "bash")[position]]
            session.add_all(CourseSkill(course_id=course.id, skill_id=tag) for tag in tags)
            session.add(
                CourseSkillEmbedding(
                    course_id=course.id, embedding=vector, input_text=skill_list_text(tags)
                )
            )
            ids.append(course.id)
        await session.commit()
    try:
        yield ids
    finally:
        async with sessionmaker_() as session:
            await session.execute(delete(Course).where(Course.id.in_(ids)))
            await session.commit()


async def _seed_skill(maker, skill_id: str) -> None:  # type: ignore[no-untyped-def]
    skill = get_skill_by_id(skill_id)
    assert skill is not None
    async with maker() as session:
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
        await session.commit()


async def test_full_run_completes_and_writes_a_plan(
    sessionmaker_, moto_r2, monkeypatch, course_ids
) -> None:  # type: ignore[no-untyped-def]
    user_id, run_id = await _make_user_and_run(sessionmaker_)
    course_a, course_b = course_ids[3], course_ids[1]
    # The resume's extracted skills need skills rows for the F5 merge's FK.
    await _seed_skill(sessionmaker_, "python")
    await _seed_skill(sessionmaker_, "fastapi")

    use_test_db(monkeypatch, sessionmaker_)
    prompts = _mock_openai_and_r2(monkeypatch, moto_r2, course_ids)

    try:
        await tasks.run_pipeline_one(
            {}, str(run_id), make_docx(RESUME_TEXT), JD_TEXT, "resume.docx"
        )

        async with sessionmaker_() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            assert run.status == "completed"
            assert run.current_stage == 8

            plan = (await session.scalars(select(Plan).where(Plan.run_id == run_id))).first()
            assert plan is not None
            assert plan.matched_skill_ids == ["fastapi", "python"]
            assert plan.missing_skill_ids == ["docker", "rag"]  # priority-sorted
            assert plan.fit_score == 50  # round(100 * 2/4)
            assert plan.course_a_id == course_a and plan.course_b_id == course_b
            assert plan.course_a_covered == ["docker"]
            assert plan.course_b_covered == ["rag"]
            _check_model_inputs(prompts, course_ids)
            user = await session.get(User, user_id)
            detail = await get_plan(plan.id, user=user, db=session)
            assert len(detail.courses) == 2
            for course in detail.courses:
                assert course.selection_reason == plan.course_reasons[str(course.course_id)]
                assert course.selection_reason

            assert plan.project_one_md == "fast-apply"
            _check_learning_references(plan.project_two_md)

            # F5: the resume's extracted skills were merged into the dashboard.
            extracted = (
                await session.scalars(
                    select(UserSkill.skill_id).where(
                        UserSkill.user_id == user_id, UserSkill.source == "extracted"
                    )
                )
            ).all()
            assert set(extracted) == {"fastapi", "python"}
    finally:
        await _delete_user(sessionmaker_, user_id)


async def test_signed_in_retry_saves_one_plan_without_repeating_completed_steps(
    sessionmaker_, moto_r2, monkeypatch, course_ids
) -> None:  # type: ignore[no-untyped-def]
    use_test_db(monkeypatch, sessionmaker_)
    _mock_openai_and_r2(monkeypatch, moto_r2, course_ids)
    await _seed_skill(sessionmaker_, "python")
    await _seed_skill(sessionmaker_, "fastapi")

    completed_steps = []
    for step_name in orchestrator.STEP_MODULES[:-1]:
        step = importlib.import_module(step_name)
        run = AsyncMock(wraps=step.run)
        monkeypatch.setattr(step, "run", run)
        completed_steps.append(run)

    user_id, run_id = await _make_user_and_run(sessionmaker_)
    args = (str(run_id), make_docx(RESUME_TEXT), JD_TEXT, "resume.docx")
    plans = select(Plan).where(Plan.run_id == run_id)

    async def fail_before_commit(session: AsyncSession, *_args: object) -> None:
        await session.flush()
        assert (await session.scalars(plans)).one().user_id == user_id
        raise ConnectionError("simulated transient failure before commit")

    try:
        with monkeypatch.context() as first:
            first.setattr(step08_logic, "_merge_extracted_skills", fail_before_commit)
            with pytest.raises(Retry):
                await tasks.run_pipeline_one({"job_try": 1}, *args)
        async with sessionmaker_() as session:
            run_record = await session.get(Run, run_id)
            assert run_record.status == "running"
            assert run_record.current_stage == 8
            assert (await session.scalars(plans)).all() == []

        await tasks.run_pipeline_one({"job_try": 2}, *args)
        async with sessionmaker_() as session:
            plan = (await session.scalars(plans)).one()
            assert plan.user_id == user_id
            assert (plan.course_a_id, plan.course_b_id) == (course_ids[3], course_ids[1])
            assert plan.project_one_md == "fast-apply"
            _check_learning_references(plan.project_two_md)
            assert (await session.get(Run, run_id)).status == "completed"
        for step_run in completed_steps:
            step_run.assert_awaited_once()
    finally:
        await _delete_user(sessionmaker_, user_id)


async def test_failing_step_marks_the_run_failed(sessionmaker_, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    user_id, run_id = await _make_user_and_run(sessionmaker_)
    use_test_db(monkeypatch, sessionmaker_)

    async def failing_run(_state):  # type: ignore[no-untyped-def]
        raise PipelineStepError("we couldn't read this file — try re-saving as PDF")

    monkeypatch.setattr(step01, "run", failing_run)

    try:
        await tasks.run_pipeline_one({}, str(run_id), b"irrelevant", JD_TEXT, "resume.pdf")

        async with sessionmaker_() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            assert run.status == "failed"
            assert "couldn't read this file" in (run.error_message or "")
    finally:
        await _delete_user(sessionmaker_, user_id)


async def test_signed_in_retry_with_missing_checkpoint_does_not_restart(
    sessionmaker_, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    user_id, run_id = await _make_user_and_run(sessionmaker_)
    use_test_db(monkeypatch, sessionmaker_)
    advance = AsyncMock(side_effect=AssertionError("an earlier stage was replayed"))
    monkeypatch.setattr(orchestrator, "_advance_stage", advance)
    try:
        async with sessionmaker_() as session:
            run = await session.get(Run, run_id)
            run.status = "running"
            run.current_stage = 6
            await session.commit()

        await tasks.run_pipeline_one({"job_try": 2}, str(run_id), b"resume", JD_TEXT, "resume.pdf")

        advance.assert_not_awaited()
        async with sessionmaker_() as session:
            run = await session.get(Run, run_id)
            assert run.status == "failed"
            assert run.current_stage == 6
            assert (await session.scalars(select(Plan).where(Plan.run_id == run_id))).all() == []
    finally:
        await _delete_user(sessionmaker_, user_id)


def _mock_openai_and_r2(monkeypatch, moto_r2, course_ids) -> dict:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(step01, "get_r2", lambda: moto_r2)
    monkeypatch.setattr(step02, "get_r2", lambda: moto_r2)
    prompts = {}

    async def fake_embed(query: str) -> list[float]:
        prompts["embedding"] = query
        return QUERY_VECTOR

    async def fake_selector(messages, *, model, **kwargs):  # type: ignore[no-untyped-def]
        context = json.loads(messages[1]["content"])
        job_fit = "job_description" in context
        prompts["role" if job_fit else "coverage"] = context
        index = 1 if job_fit else 3
        picks = [
            {
                str(course_ids[index]): COURSES[index][2],
                "course_evidence": COURSES[index][1].rstrip("."),
                "job_evidence": "",
            }
        ]
        return ChatResult(json.dumps({"selections": picks}), model, 10, 20, 0.0)

    async def fake_projects(messages, *, model, **kwargs):  # type: ignore[no-untyped-def]
        context = json.loads(messages[1]["content"])
        key = "learning" if "courses" in context else "showcase"
        prompts[key] = context
        answer = "fast-apply"
        if key == "learning":
            answer = (
                "1. Use Docker to package the service after [[course:1]]. "
                "Verify the expected service response.\n"
                "2. Use RAG to retrieve answers after [[course:2]]. "
                "Check the returned document against its expected ID."
            )
        return ChatResult(answer, model, 10, 20, 0.0)

    monkeypatch.setattr(retriever, "embed_text", fake_embed)
    monkeypatch.setattr(step06_logic, "chat", fake_selector)
    monkeypatch.setattr(step07_logic, "chat", fake_projects)
    return prompts


def _check_learning_references(markdown: str) -> None:
    assert COURSES[3][0] in markdown
    assert COURSES[1][0] in markdown
    assert "[[course:" not in markdown


def _check_model_inputs(prompts: dict, course_ids: list[uuid.UUID]) -> None:
    assert prompts["embedding"] == skill_list_text(["docker", "rag"])
    assert "job_description" not in prompts["coverage"]
    assert {c["course_id"] for c in prompts["role"]["courses"]} == {
        str(key) for i, key in enumerate(course_ids[:5]) if i != 3
    }
    selection = prompts["role"]
    assert selection["job_description"] == JD_TEXT
    assert selection["job_title"] == "Platform Engineer"
    assert "Build reliable services" in selection["job_duties"]
    assert {skill["id"] for skill in selection["missing_skills"]} == {"docker", "rag"}
    candidates = prompts["coverage"]["courses"]
    assert [course["course_id"] for course in candidates] == [str(key) for key in course_ids[:5]]
    for course, (title, description, skill_id) in zip(candidates, COURSES[:5], strict=True):
        assert course["title"] == title
        assert course["description"] == description
        assert course["covered_gaps"] == [skill_id]

    assert prompts["learning"]["courses"] == [
        {"ref": "[[course:1]]", "title": COURSES[3][0], "covers": ["Docker"]},
        {"ref": "[[course:2]]", "title": COURSES[1][0], "covers": ["RAG"]},
    ]
    assert set(prompts["learning"]["practice_skills"]) == {"Docker", "RAG"}
    assert set(prompts["showcase"]["resume_skills"]) == {"Python", "FastAPI"}
    assert "courses" not in prompts["showcase"]


async def test_guest_run_completes_in_redis_with_zero_db_writes(
    sessionmaker_, moto_r2, monkeypatch, course_ids
) -> None:  # type: ignore[no-untyped-def]
    course_a, course_b = course_ids[3], course_ids[1]

    fake_redis = use_test_db(monkeypatch, sessionmaker_)
    prompts = _mock_openai_and_r2(monkeypatch, moto_r2, course_ids)

    run_id = uuid.uuid4()
    await create_guest_run(fake_redis, run_id, JD_TEXT, owner="test-owner")

    await tasks.run_pipeline_one(
        {}, str(run_id), make_docx(RESUME_TEXT), JD_TEXT, "resume.docx", True
    )

    record = await read_guest_run(fake_redis, run_id)
    assert record is not None
    assert record["status"] == "completed"
    assert record["current_stage"] == 8

    plan = record["plan"]
    assert plan is not None
    assert [s["id"] for s in plan["matched_skills"]] == ["fastapi", "python"]
    assert [s["id"] for s in plan["missing_skills"]] == ["docker", "rag"]
    assert plan["fit_score"] == 50
    assert plan["project_one_md"] == "fast-apply"
    _check_learning_references(plan["project_two_md"])
    assert [c["course_id"] for c in plan["courses"]] == [str(course_a), str(course_b)]
    assert all(c["selection_reason"] for c in plan["courses"])
    _check_model_inputs(prompts, course_ids)

    # ZERO DB writes for the guest: no run or plan rows exist for this run_id.
    async with sessionmaker_() as session:
        assert await session.get(Run, run_id) is None
        leftover = (await session.scalars(select(Plan).where(Plan.run_id == run_id))).first()
        assert leftover is None


async def _delete_user(maker, user_id) -> None:  # type: ignore[no-untyped-def]
    async with maker() as session:
        await session.execute(delete(User).where(User.id == user_id))  # cascades run + plan
        await session.commit()
