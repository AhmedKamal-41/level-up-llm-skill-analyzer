"""Step 06 (select courses) — verified coverage and tie-break order.

The selection logic is pure and tested against hand-built candidates
(runs everywhere). One DB-backed test drives run() over seeded courses to prove the
load-by-ids wiring (skip-if-no-DB).
"""

import asyncio
import importlib
import json
import uuid
from dataclasses import replace
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from openai import OpenAIError

from app.llm.client import ChatResult
from app.pipeline_one.state import PipelineState
from app.rag.retriever import CandidateCourse
from app.rag.role_context import extract_role_context

select_step = importlib.import_module("app.pipeline_one.06_select_courses")
select_logic = importlib.import_module("app.pipeline_one.06_select_courses.logic")

# Real taxonomy ids and their ranks/categories:
#   python (language, 1), fastapi (framework, 2), docker (devops, 3), rag (technique, 4)
#   typescript, java (language)
GAP = ["python", "fastapi", "docker", "rag"]


def candidate(external_id: str, skills: set[str], duration: int | None = None) -> CandidateCourse:
    return CandidateCourse(
        id=uuid.uuid4(),
        external_id=external_id,
        title=external_id,
        url="https://example.com/course",
        duration_hours=Decimal(duration) if duration is not None else None,
        skill_ids=frozenset(skills),
    )


def test_selects_top_two_by_weighted_score_with_correct_covered_sets() -> None:
    course_y = candidate("Y", {"fastapi", "docker"})  # score 3+2 = 5
    course_x = candidate("X", {"python"})  # score 4
    course_z = candidate("Z", {"rag"})  # score 1

    result = select_logic.select_from_candidates([course_z, course_x, course_y], GAP)

    assert result.course_a_id == course_y.id  # highest score
    assert result.course_b_id == course_x.id  # second
    assert result.course_a_covered == ["docker", "fastapi"]  # sorted ∩ missing
    assert result.course_b_covered == ["python"]


def test_tie_break_prefers_shorter_duration_then_unknown_last() -> None:
    # All cover only docker -> equal score (2) and coverage count (1).
    quick = candidate("Q", {"docker"}, duration=5)
    slow = candidate("P", {"docker"}, duration=10)
    unknown = candidate("A", {"docker"}, duration=None)  # ext sorts first, but dur unknown

    result = select_logic.select_from_candidates([unknown, slow, quick], ["docker"])

    assert result.course_a_id == quick.id  # shortest duration wins
    assert result.course_b_id == slow.id  # then longer; unknown-duration sorts last


def test_tie_break_falls_back_to_external_id() -> None:
    # Same score, coverage, and duration -> external_id decides.
    course_b = candidate("B", {"docker"}, duration=5)
    course_a = candidate("A", {"docker"}, duration=5)

    result = select_logic.select_from_candidates([course_b, course_a], ["docker"])

    assert result.course_a_id == course_a.id  # "A" < "B"
    assert result.course_b_id == course_b.id


def test_related_category_alone_cannot_fill_an_empty_slot() -> None:
    exact = candidate("E", {"python"})  # covers the gap exactly
    same_category = candidate("F", {"typescript"})  # language, like the gap
    other_category = candidate("G", {"docker"})  # devops — not in this gap's categories

    result = select_logic.select_from_candidates([exact, same_category, other_category], ["python"])

    assert result.course_a_id == exact.id
    assert result.course_a_covered == ["python"]
    assert result.course_b_id is None
    assert result.course_b_covered == []
    # The unrelated-category course is never chosen.
    assert other_category.id not in (result.course_a_id, result.course_b_id)


def test_no_exact_picks_leaves_both_slots_empty() -> None:
    lang_one = candidate("G1", {"typescript"})  # language
    lang_two = candidate("G2", {"java"})  # language
    unrelated = candidate("G3", {"docker"})  # devops

    result = select_logic.select_from_candidates([lang_one, lang_two, unrelated], ["python"])

    assert result.course_a_id is None and result.course_b_id is None
    assert result.course_a_covered == [] and result.course_b_covered == []


async def test_run_over_seeded_db(course_seeder, db_sessionmaker, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    course_y = await course_seeder("test-s6-y", {"fastapi", "docker"})  # score 5
    course_x = await course_seeder("test-s6-x", {"python"})  # score 4
    course_z = await course_seeder("test-s6-z", {"rag"})  # score 1

    monkeypatch.setattr(select_step, "get_sessionmaker", lambda: db_sessionmaker)
    monkeypatch.setattr(select_logic, "chat", AsyncMock(side_effect=OpenAIError("outage")))
    state = PipelineState(
        run_id=uuid.uuid4(),
        jd_text="jd",
        retrieved_course_ids=[course_x, course_y, course_z],
        missing_ids=GAP,
    )

    result = await select_step.run(state)

    assert result.course_a_id == course_y
    assert result.course_b_id == course_x
    assert result.course_a_covered == ["docker", "fastapi"]
    assert result.course_b_covered == ["python"]


ROLE = extract_role_context(
    "Test Software Developer\nDevelop Linux diagnostics for manufacturing test stations."
)


def response(selections):
    return ChatResult(json.dumps({"selections": selections}), "gpt-4o-mini", 10, 10, 0)


def model_pick(course, *, skill="bash", course_evidence=None, job_evidence="Linux diagnostics"):
    return {
        "course_id": str(course.id),
        "skill_id": skill,
        "course_evidence": course_evidence or course.title,
        "job_evidence": job_evidence,
    }


async def test_reads_five_and_can_choose_fifth_over_nearest(monkeypatch):
    courses = [candidate(f"ETL pipelines with Bash {i}", {"bash"}) for i in range(4)]
    focused = replace(
        candidate("Systems diagnostics", {"bash", "linux"}),
        description=("Practice Bash when diagnosing Linux boot failures."),
    )
    sixth = candidate("Linux hardware", {"bash"})
    courses.extend([focused, sixth])
    answer = model_pick(focused, course_evidence="Linux boot failures")
    call = AsyncMock(return_value=response([answer]))
    monkeypatch.setattr(select_logic, "chat", call)
    run_id = uuid.uuid4()
    result = await select_logic.rerank_candidates(
        courses, ["bash"], frozenset({"bash"}), role=ROLE, run_id=run_id
    )
    assert result.course_selection_method == "model"
    assert result.course_a_id == focused.id and result.course_b_id is None
    assert result.course_a_covered == ["bash"]
    assert result.course_reasons == {
        str(focused.id): "Practice Bash with material on “Linux boot failures” "
        "for work involving “Linux diagnostics”."
    }
    messages = call.await_args.args[0]
    prompt = json.loads(messages[1]["content"])
    assert prompt["job_title"] == "Test Software Developer"
    assert prompt["job_duties"] == "Develop Linux diagnostics for manufacturing test stations."
    assert prompt["missing_skills"] == [{"id": "bash", "name": "Bash", "required": True}]
    assert [c["course_id"] for c in prompt["courses"]] == [str(c.id) for c in courses[:5]]
    assert prompt["courses"][-1]["description"] == focused.description
    assert prompt["courses"][-1]["covered_gaps"] == ["bash"]
    assert not any("resume" in key for key in prompt)
    assert call.await_args.kwargs["run_id"] == run_id
    schema = call.await_args.kwargs["response_format"]["json_schema"]
    assert schema["strict"]
    allowed = schema["schema"]["$defs"]["CoursePick"]["properties"]["course_id"]["enum"]
    assert allowed == [str(c.id) for c in courses[:5]]


@pytest.mark.parametrize(
    "failure",
    [
        "unknown",
        "wrong_skill",
        "duplicate",
        "too_many",
        "fake_quote",
        "fake_job",
        "bad_json",
        "model_error",
        "timeout",
    ],
)
async def test_invalid_model_results_fall_back_to_same_shortlist(monkeypatch, failure):
    good = candidate("Bash in Linux diagnostics", {"bash"})
    unrelated = candidate("ETL with Bash", {"bash"})
    fake = candidate("Unretrieved Bash", {"bash"})
    pick = model_pick(good, course_evidence="Bash")
    variations = {
        "unknown": [model_pick(fake)],
        "wrong_skill": [dict(pick, skill_id="docker")],
        "duplicate": [pick, pick],
        "too_many": [pick] * 3,
        "fake_quote": [dict(pick, course_evidence="Kubernetes labs")],
        "fake_job": [dict(pick, job_evidence="gameplay programming")],
    }

    async def slow(*args, **kwargs):
        await asyncio.sleep(10)

    if failure == "model_error":
        call = AsyncMock(side_effect=OpenAIError("Provider unavailable"))
    elif failure == "timeout":
        monkeypatch.setattr(select_logic, "TIMEOUT_SECONDS", 0.01)
        call = slow
    elif failure == "bad_json":
        call = AsyncMock(return_value=ChatResult("bad", "gpt-4o-mini", 0, 0, 0))
    else:
        call = AsyncMock(return_value=response(variations[failure]))
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [unrelated, good], ["bash"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "fallback"
    assert result.course_a_id == good.id and result.course_b_id is None
    assert result.course_reasons == {}


async def test_abstention_keeps_empty_selection_and_empty_gap_skips_chat(monkeypatch):
    course = candidate("Abstract Bash", {"bash"})
    call = AsyncMock(return_value=response([]))
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [course], ["bash"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "model" and result.course_a_id is None
    for candidates, gaps in (([], ["bash"]), ([course], []), ([course], ["go"])):
        empty = await select_logic.rerank_candidates(
            candidates, gaps, frozenset(), role=ROLE, run_id=None
        )
        assert empty.course_selection_method == "empty" and empty.course_a_id is None
    call.assert_awaited_once()


async def test_two_choices_keep_model_order_and_verified_gap_sets(monkeypatch):
    a = candidate("Linux systems", {"bash", "docker"})
    b = candidate("Linux testing", {"docker"})
    picks = [model_pick(b, skill="docker"), model_pick(a)]
    monkeypatch.setattr(select_logic, "chat", AsyncMock(return_value=response(picks)))
    result = await select_logic.rerank_candidates(
        [a, b], ["bash", "docker", "java"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "model"
    assert (result.course_a_id, result.course_b_id) == (b.id, a.id)
    assert result.course_a_covered == ["docker"]
    assert result.course_b_covered == ["bash", "docker"]
