"""Step 08 (persist) — writes the Plan (signed-in) or the Redis record (guest)."""

import asyncio
import importlib
import uuid
from unittest.mock import AsyncMock

import fakeredis.aioredis
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.auth.guest import claim_trial, trial_run_id
from app.guest_runs import (
    create_guest_run,
    mark_guest_failed,
    read_guest_run,
    save_guest_plan,
    set_guest_stage,
)
from app.models import Course, Plan, Run, Skill, User, UserSkill
from app.nlp.requirements import RequirementGroups
from app.nlp.taxonomy import get_skill_by_id
from app.pipeline_one.state import PipelineState
from app.schemas.plans import PlanDetail

persist_step = importlib.import_module("app.pipeline_one.08_persist")
persist_logic = importlib.import_module("app.pipeline_one.08_persist.logic")


def _course(title: str) -> Course:
    return Course(
        id=uuid.uuid4(),
        platform="persist-test",
        external_id=title,
        title=title,
        url="https://example.com/course",
    )


async def _seed_skills(session, skill_ids) -> None:  # type: ignore[no-untyped-def]
    """Insert real taxonomy skills (idempotent) so user_skills' FK holds."""
    for skill_id in skill_ids:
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


def _state_for(run_id: uuid.UUID, user_id: uuid.UUID, resume_skill_ids: list[str]) -> PipelineState:
    return PipelineState(
        run_id=run_id,
        user_id=user_id,
        jd_text="jd",
        resume_text="resume",
        resume_skill_ids=resume_skill_ids,
        matched_ids=[],
        missing_ids=[],
        fit_score=0,
        course_a_covered=[],
        course_b_covered=[],
        project_one_md="p1",
        project_two_md="p2",
    )


async def _extracted_and_manual(session, user_id: uuid.UUID):  # type: ignore[no-untyped-def]
    rows = (await session.scalars(select(UserSkill).where(UserSkill.user_id == user_id))).all()
    extracted = {r.skill_id for r in rows if r.source == "extracted"}
    manual = {r.skill_id for r in rows if r.source == "manual"}
    return extracted, manual


async def test_persist_writes_plan_and_completes_run(db_sessionmaker, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async with db_sessionmaker() as session:
        user = User(google_sub="persist-test-08", email="p@example.com")
        session.add(user)
        await session.flush()
        run = Run(user_id=user.id, status="running", current_stage=7)
        course = _course("Containerize a Python service")
        session.add_all([run, course])
        await session.commit()
        user_id, run_id, course_id = user.id, run.id, course.id

    monkeypatch.setattr(persist_step, "get_sessionmaker", lambda: db_sessionmaker)
    reason = "This course teaches Docker deployment for the Python services in the posting."
    state = PipelineState(
        run_id=run_id,
        user_id=user_id,
        jd_text="a job description",
        resume_text="resume text",
        resume_skill_ids=["evidence:FluxProbe"],
        matched_ids=["python", "evidence:FluxProbe"],
        missing_ids=["docker", "evidence:TraceLens"],
        fit_score=67,
        requirement_groups=RequirementGroups(required=["python"], preferred=["docker"]),
        course_a_id=course_id,
        course_reasons={str(course_id): reason},
        course_a_covered=["docker"],
        course_b_covered=[],
        project_one_md="project one",
        project_two_md="project two",
    )

    # A second worker receiving the same job cannot create a second plan.
    await asyncio.gather(persist_step.run(state), persist_step.run(state))
    await persist_step.run(state.model_copy(update={"project_one_md": "stale delivery"}))

    async with db_sessionmaker() as session:
        run_after = await session.get(Run, run_id)
        assert run_after is not None
        assert run_after.status == "completed"
        assert run_after.current_stage == 8
        assert run_after.completed_at is not None

        plan = (await session.scalars(select(Plan).where(Plan.run_id == run_id))).one()
        assert plan.matched_skill_ids == ["python", "evidence:FluxProbe"]
        assert plan.missing_skill_ids == ["docker", "evidence:TraceLens"]
        report = PlanDetail.from_plan(plan, {course_id: course})
        assert report.matched_skills[1].display_name == "FluxProbe"
        assert report.missing_skills[1].display_name == "TraceLens"
        assert await _extracted_and_manual(session, user_id) == (set(), set())
        assert plan.fit_score == 67
        assert plan.requirement_groups == {"required": ["python"], "preferred": ["docker"]}
        assert plan.project_one_md == "project one"
        assert plan.course_reasons == {str(course_id): reason}

        await session.execute(delete(User).where(User.id == user_id))  # cascades run + plan
        await session.execute(delete(Course).where(Course.id == course_id))
        await session.commit()


async def test_persist_merges_extracted_skills_preserving_manual(
    db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    async with db_sessionmaker() as session:
        await _seed_skills(session, ["python", "fastapi", "docker", "react"])
        user = User(google_sub="f5-merge", email="m@example.com")
        session.add(user)
        await session.flush()
        run = Run(user_id=user.id, status="running")
        session.add(run)
        # A skill the user added by hand — must survive the merge.
        session.add(UserSkill(user_id=user.id, skill_id="react", source="manual"))
        await session.commit()
        user_id, run_id = user.id, run.id

    monkeypatch.setattr(persist_step, "get_sessionmaker", lambda: db_sessionmaker)
    await persist_step.run(_state_for(run_id, user_id, ["python", "fastapi"]))

    try:
        async with db_sessionmaker() as session:
            extracted, manual = await _extracted_and_manual(session, user_id)
            assert extracted == {"python", "fastapi"}  # the resume's skills
            assert manual == {"react"}  # untouched
    finally:
        await _cleanup_user(db_sessionmaker, user_id)


async def test_reanalysis_replaces_extracted_not_appends(db_sessionmaker, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async with db_sessionmaker() as session:
        await _seed_skills(session, ["python", "fastapi", "docker", "react"])
        user = User(google_sub="f5-replace", email="r@example.com")
        session.add(user)
        await session.flush()
        run_one = Run(user_id=user.id, status="running")
        run_two = Run(user_id=user.id, status="running")
        session.add_all([run_one, run_two])
        session.add(UserSkill(user_id=user.id, skill_id="react", source="manual"))
        await session.commit()
        user_id, run_one_id, run_two_id = user.id, run_one.id, run_two.id

    monkeypatch.setattr(persist_step, "get_sessionmaker", lambda: db_sessionmaker)

    try:
        # First analysis: extracted = {python, fastapi}.
        await persist_step.run(_state_for(run_one_id, user_id, ["python", "fastapi"]))
        # Second analysis with a different resume: extracted REPLACED, not appended.
        await persist_step.run(_state_for(run_two_id, user_id, ["python", "docker"]))

        async with db_sessionmaker() as session:
            extracted, manual = await _extracted_and_manual(session, user_id)
            assert extracted == {"python", "docker"}  # fastapi dropped, docker added
            assert manual == {"react"}  # still preserved
    finally:
        await _cleanup_user(db_sessionmaker, user_id)


async def _cleanup_user(db_sessionmaker, user_id) -> None:  # type: ignore[no-untyped-def]
    async with db_sessionmaker() as session:
        await session.execute(delete(User).where(User.id == user_id))  # cascades run + user_skills
        await session.commit()


async def test_guest_persist_writes_the_plan_to_redis_no_db_rows(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    run_id = uuid.uuid4()
    await create_guest_run(fake_redis, run_id, "jd", owner="test-owner")

    monkeypatch.setattr(persist_logic, "get_redis_client", lambda: fake_redis)
    # No courses on this state, so the read-only course lookup does no DB work.
    state = PipelineState(
        run_id=run_id,
        is_guest=True,
        jd_text="jd",
        resume_text="resume",
        matched_ids=["python"],
        missing_ids=["evidence:TraceLens"],
        fit_score=67,
        requirement_groups=RequirementGroups(required=["python"], preferred=["evidence:TraceLens"]),
        course_a_covered=[],
        course_b_covered=[],
        project_one_md="p1",
        project_two_md="p2",
    )

    await persist_step.run(state)

    record = await read_guest_run(fake_redis, run_id)
    assert record is not None
    assert record["status"] == "completed"
    assert record["current_stage"] == 8
    plan = record["plan"]
    assert plan["fit_score"] == 67
    assert plan["score_breakdown"]["overall_percent"] == 66.7
    assert plan["score_breakdown"]["required"]["matched_skills"][0]["id"] == "python"
    assert [s["id"] for s in plan["matched_skills"]] == ["python"]
    assert plan["missing_skills"][0]["display_name"] == "TraceLens"
    assert plan["score_breakdown"]["preferred"]["missing_skills"] == plan["missing_skills"]
    assert plan["project_one_md"] == "p1"


async def test_guest_reasons_follow_selected_course_ids(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    fake_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    run_id = uuid.uuid4()
    await create_guest_run(fake_redis, run_id, "qa engineer", owner="test-owner")
    first = _course("Bash for test automation")
    second = _course("API testing with pytest")
    reasons = {
        str(second.id): "Practice pytest assertions for the API tests in this role.",
        str(first.id): "Use Bash to automate the test runs described in the job posting.",
    }
    monkeypatch.setattr(persist_logic, "get_redis_client", lambda: fake_redis)
    monkeypatch.setattr(
        persist_logic, "_load_courses", AsyncMock(return_value={second.id: second, first.id: first})
    )
    state = PipelineState(
        run_id=run_id,
        is_guest=True,
        jd_text="qa engineer",
        course_a_id=first.id,
        course_b_id=second.id,
        course_a_covered=["bash"],
        course_b_covered=["pytest"],
        course_reasons=reasons,
    )

    await persist_step.run(state)

    record = await read_guest_run(fake_redis, run_id)
    assert record is not None
    assert [(c["course_id"], c["selection_reason"]) for c in record["plan"]["courses"]] == [
        (str(first.id), reasons[str(first.id)]),
        (str(second.id), reasons[str(second.id)]),
    ]


async def test_late_delivery_cannot_overwrite_guest_report_or_release_its_trial() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    owner, run_id = "guest-owner", uuid.uuid4()
    await create_guest_run(redis, run_id, "jd", owner=owner)
    await claim_trial(redis, owner, str(run_id))
    await save_guest_plan(redis, run_id, {"report": "first result"})
    # Redelivery does not extend the one-hour report's remaining lifetime.
    key = f"guest_run:{run_id}"
    await redis.expire(key, 30)

    await asyncio.gather(
        set_guest_stage(redis, run_id, 5),
        save_guest_plan(redis, run_id, {"report": "stale result"}),
        mark_guest_failed(redis, run_id, "late error"),
    )

    record = await read_guest_run(redis, run_id)
    assert record is not None
    assert record["status"] == "completed" and record["current_stage"] == 8
    assert record["plan"] == {"report": "first result"}
    assert await trial_run_id(redis, owner) == str(run_id)
    assert 0 < await redis.ttl(key) <= 30


async def test_stale_guest_failure_cannot_release_replacement_run_claim() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    owner, run_id, next_id = "guest-owner", uuid.uuid4(), uuid.uuid4()
    await create_guest_run(redis, run_id, "jd", owner=owner)
    await claim_trial(redis, owner, str(run_id))

    await mark_guest_failed(redis, run_id, "both attempts failed")
    assert await claim_trial(redis, owner, str(next_id)) is None
    await mark_guest_failed(redis, run_id, "late error")
    await save_guest_plan(redis, run_id, {"report": "stale result"})

    record = await read_guest_run(redis, run_id)
    assert record is not None
    assert record["status"] == "failed" and record["plan"] is None
    assert record["error_message"] == "both attempts failed"
    assert await trial_run_id(redis, owner) == str(next_id)
