"""Step 06 (select courses) - verified coverage and tie-break order.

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
    other_category = candidate("G", {"docker"})  # devops is outside this gap's categories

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
    # Without job evidence the next course still teaches a verified missing skill.
    assert result.course_b_id == course_x
    assert result.course_a_covered == ["docker", "fastapi"]
    assert result.course_b_covered == ["python"]


ROLE = extract_role_context(
    "Test Software Developer\nDevelop Linux diagnostics for manufacturing test stations."
)


def response(selections):
    picks = [
        {
            s["course_id"]: s["skill_id"],
            "course_evidence": s["course_evidence"],
            "job_evidence": s["job_evidence"],
        }
        for s in selections
    ]
    return ChatResult(json.dumps({"selections": picks}), "gpt-6-luna", 10, 10, 0)


def model_pick(course, *, skill="bash", course_evidence=None, job_evidence="Linux diagnostics"):
    return {
        "course_id": str(course.id),
        "skill_id": skill,
        "course_evidence": course_evidence or course.title,
        "job_evidence": job_evidence,
    }


async def test_coverage_tie_uses_identical_model_input_across_jobs_and_job_can_choose_runner_up(
    monkeypatch,
):
    generic = candidate("Hands-on Bash", {"bash", "python"})
    testing = candidate("Manufacturing test diagnostics", {"bash", "python"})
    analytics = candidate("Bash for ETL pipelines", {"bash"})
    outside = candidate("Sixth course", {"python", "bash", "sql"})
    fillers = [candidate(f"Shell command reference {i}", {"bash"}) for i in range(2)]
    courses = [generic, testing, analytics, *fillers, outside]
    coverage_messages = []
    job_messages = []

    async def decide(messages, **kwargs):
        assert kwargs["model"] == "gpt-6-luna"
        payload = json.loads(messages[1]["content"])
        if "job_description" not in payload:
            coverage_messages.append(messages)
            return response([model_pick(generic, job_evidence="")])
        job_messages.append(payload)
        if payload["job_title"] == "Data Engineer":
            return response([model_pick(analytics, job_evidence="Build ETL pipelines")])
        return response([model_pick(testing, job_evidence="manufacturing test stations")])

    monkeypatch.setattr(select_logic, "chat", decide)
    first = await select_logic.rerank_candidates(
        courses, ["python", "bash", "bash"], frozenset({"python"}), role=ROLE, run_id=None
    )
    second = await select_logic.rerank_candidates(
        courses,
        ["bash", "python"],
        frozenset({"bash"}),
        role=extract_role_context("Data Engineer\nBuild ETL pipelines."),
        run_id=None,
    )
    assert first.course_selection_method == second.course_selection_method == "model"
    assert first.course_a_id == second.course_a_id == generic.id
    assert first.course_b_id == testing.id and second.course_b_id == analytics.id
    assert first.course_a_covered == ["bash", "python"]
    assert first.course_reasons[str(generic.id)].startswith("Covers 2 missing skills")
    assert "manufacturing test stations" in first.course_reasons[str(testing.id)]
    assert coverage_messages[0] == coverage_messages[1]
    payload = json.loads(coverage_messages[0][1]["content"])
    assert set(payload) == {"missing_skills", "courses"}
    assert payload["missing_skills"] == [
        {"id": "bash", "name": "Bash"},
        {"id": "python", "name": "Python"},
    ]
    assert {c["course_id"] for c in payload["courses"]} == {str(generic.id), str(testing.id)}
    assert [[c["course_id"] for c in p["courses"]] for p in job_messages] == [
        [str(testing.id)],
        [str(analytics.id)],
    ]


@pytest.mark.parametrize(
    "failure",
    [
        "unknown",
        "wrong_skill",
        "duplicate",
        "too_many",
        "fake_quote",
        "fake_job",
        "bare_skill",
        "bad_json",
        "model_error",
        "timeout",
    ],
)
async def test_invalid_job_choices_preserve_both_verified_courses(monkeypatch, failure):
    primary = candidate("Data pipelines with Docker and Bash", {"docker", "bash"})
    focused = candidate("Linux diagnostics with Bash", {"bash"})
    generic = candidate("Bash basics", {"bash"})
    fake = candidate("Unretrieved course", {"bash"})
    pick = model_pick(focused)
    variations = {
        "unknown": [model_pick(fake)],
        "wrong_skill": [dict(pick, skill_id="docker")],
        "duplicate": [pick, pick],
        "too_many": [pick] * 3,
        "fake_quote": [dict(pick, course_evidence="Kubernetes labs")],
        "fake_job": [dict(pick, job_evidence="gameplay programming")],
        "bare_skill": [dict(pick, course_evidence="Bash")],
    }

    async def slow(*args, **kwargs):
        await asyncio.sleep(10)

    if failure == "model_error":
        call = AsyncMock(side_effect=OpenAIError("Provider unavailable"))
    elif failure == "timeout":
        monkeypatch.setattr(select_logic, "TIMEOUT_SECONDS", 0.01)
        call = slow
    elif failure == "bad_json":
        call = AsyncMock(return_value=ChatResult("bad", "gpt-6-luna", 0, 0, 0))
    else:
        call = AsyncMock(return_value=response(variations[failure]))
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [generic, primary, focused], ["bash", "docker"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == ("model" if failure == "duplicate" else "fallback")
    assert (result.course_a_id, result.course_b_id) == (primary.id, focused.id)
    assert result.course_a_covered == ["bash", "docker"] and result.course_b_covered == ["bash"]


async def test_small_catalog_uses_verified_data_and_skips_unnecessary_chat(monkeypatch):
    course = candidate("Abstract Bash", {"bash"})
    call = AsyncMock()
    monkeypatch.setattr(select_logic, "chat", call)
    for candidates, gaps in (([], ["bash"]), ([course], []), ([course], ["go"])):
        empty = await select_logic.rerank_candidates(
            candidates, gaps, frozenset(), role=ROLE, run_id=None
        )
        assert empty.course_selection_method == "empty" and empty.course_a_id is None
    result = await select_logic.rerank_candidates(
        [course, course], ["bash"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "coverage"
    assert result.course_a_id == course.id and result.course_b_id is None
    call.assert_not_awaited()


async def test_full_posting_reaches_only_the_job_choice_and_can_ground_a_late_duty(monkeypatch):
    broad = candidate("Data science with Python, Bash and Docker", {"bash", "python", "docker"})
    focused = candidate("Build and automate software deployment with Docker", {"docker"})
    posting = "Software Engineer\nPlan releases. Build and automate software deployment."
    call = AsyncMock(
        return_value=response(
            [
                model_pick(
                    focused, skill="docker", job_evidence="Build and automate software deployment"
                )
            ]
        )
    )
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [focused, broad],
        ["bash", "python", "docker"],
        frozenset({"docker"}),
        role=extract_role_context("Software Engineer"),
        job_description=posting,
        run_id=None,
    )
    assert result.course_selection_method == "model"
    assert (result.course_a_id, result.course_b_id) == (broad.id, focused.id)
    call.assert_awaited_once()
    context = json.loads(call.await_args.args[0][1]["content"])
    assert context["job_description"] == posting
    assert context["job_title"] == "Software Engineer"
    assert [c["course_id"] for c in context["courses"]] == [str(focused.id)]
    assert {s["id"] for s in context["missing_skills"] if s["required"]} == {"docker"}


async def test_bad_primary_preserves_valid_job_pick_and_no_duplicate_job_choice(monkeypatch):
    a = candidate("A maximum", {"docker", "bash"})
    b = candidate("B maximum", {"docker", "bash"})
    role_pick = candidate("Linux diagnostics", {"bash"})

    async def decide(messages, **kwargs):
        prompt = json.loads(messages[1]["content"])
        if "job_description" in prompt:
            return response([model_pick(role_pick)])
        return response([model_pick(role_pick, job_evidence="")])  # narrower, never eligible here

    monkeypatch.setattr(select_logic, "chat", decide)
    result = await select_logic.rerank_candidates(
        [a, b, role_pick], ["bash", "docker"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "fallback"
    assert (result.course_a_id, result.course_b_id) == (a.id, role_pick.id)
    assert "Linux diagnostics" in result.course_reasons[str(role_pick.id)]


async def test_unrelated_second_pick_covers_gaps_without_claiming_job_experience(monkeypatch):
    broad = candidate("Comprehensive systems practice", {"bash", "python"})
    narrow = candidate("Bash for marketing", {"bash"})
    call = AsyncMock(return_value=response([model_pick(narrow, job_evidence="")]))
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [broad, narrow], ["python", "bash"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "model"
    assert result.course_b_id == narrow.id
    assert "Practice Bash" in result.course_reasons[str(narrow.id)]
    assert "Job fit" not in result.course_reasons[str(narrow.id)]


async def test_benefits_quote_cannot_establish_job_fit(monkeypatch):
    broad = candidate("Python, Bash and Docker", {"python", "bash", "docker"})
    marketing = candidate("Bash scripts", {"bash"})
    posting = "Software Engineer\nBuild reliable applications.\nBenefits\nStudy digital marketing."
    monkeypatch.setattr(
        select_logic,
        "chat",
        AsyncMock(
            return_value=response([model_pick(marketing, job_evidence="Study digital marketing")])
        ),
    )
    result = await select_logic.rerank_candidates(
        [broad, marketing],
        ["bash", "docker", "python"],
        frozenset(),
        role=extract_role_context(posting),
        job_description=posting,
        run_id=None,
    )
    assert result.course_selection_method == "fallback" and result.course_b_id == marketing.id
    assert "digital marketing" not in result.course_reasons[str(marketing.id)]


@pytest.mark.parametrize("supply_direct_evidence", [False, True])
async def test_direct_role_training_beats_an_earlier_transferable_choice(
    monkeypatch, supply_direct_evidence
):
    broad = candidate("Data engineering with Bash and Python", {"bash", "python"})
    transfer = candidate("Bash for marketing analytics", {"bash"})
    direct = candidate("Linux diagnostics", {"bash"})
    proposed = [model_pick(transfer, job_evidence="")]
    if supply_direct_evidence:
        proposed.append(model_pick(direct, job_evidence="Linux diagnostics"))
    monkeypatch.setattr(select_logic, "chat", AsyncMock(return_value=response(proposed)))
    result = await select_logic.rerank_candidates(
        [broad, transfer, direct], ["bash", "python"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_a_id == broad.id and result.course_b_id == direct.id
    expected_method = "model" if supply_direct_evidence else "fallback"
    assert result.course_selection_method == expected_method


@pytest.mark.parametrize("invalid_first", [False, True])
async def test_rejects_only_the_unverified_suggestion(monkeypatch, caplog, invalid_first):
    leader = candidate("Docker and Bash", {"docker", "bash"})
    chosen = candidate("Build Linux diagnostics with Bash", {"bash"})
    unrelated = candidate("Use Bash for Linux diagnostics", {"bash"})
    valid = model_pick(chosen)
    invalid = model_pick(unrelated, course_evidence="private invented text")
    monkeypatch.setattr(
        select_logic,
        "chat",
        AsyncMock(return_value=response([invalid, valid] if invalid_first else [valid, invalid])),
    )
    result = await select_logic.rerank_candidates(
        [leader, chosen, unrelated], ["docker", "bash"], frozenset(), role=ROLE, run_id=None
    )
    assert result.course_selection_method == "model"
    assert (result.course_a_id, result.course_b_id) == (leader.id, chosen.id)
    assert f"job choice {1 if invalid_first else 2} rejected (excerpt_not_in_source)" in caplog.text
    assert "private invented text" not in caplog.text


async def test_strict_schema_binds_skills_and_evidence_to_each_candidate(monkeypatch):
    broad = candidate("Container testing with Bash and Docker", {"bash", "docker"})
    direct = candidate("Build Linux diagnostics with Bash", {"bash"})
    other = candidate("ETL pipelines for digital marketing using Docker", {"docker"})
    posting = ROLE.text + "\nBenefits\nPaid vacation."
    call = AsyncMock(return_value=response([model_pick(direct)]))
    monkeypatch.setattr(select_logic, "chat", call)
    result = await select_logic.rerank_candidates(
        [broad, direct, other],
        ["docker", "bash", "csharp"],
        frozenset(),
        role=ROLE,
        job_description=posting,
        run_id=None,
    )
    assert result.course_selection_method == "model"
    request = call.await_args
    context = json.loads(request.args[0][1]["content"])
    schema = request.kwargs["response_format"]["json_schema"]["schema"]
    items = schema["properties"]["selections"]
    assert items["minItems"] == items["maxItems"] == 1
    fields = {next(iter(v["properties"])): v["properties"] for v in items["items"]["anyOf"]}
    assert set(fields) == {str(direct.id)}
    for course in context["courses"]:
        key = course["course_id"]
        assert fields[key][key]["enum"] == course["covered_gaps"]
        assert (
            fields[key]["course_evidence"]["enum"]
            == course["course_evidence_options"]
            == [course["title"]]
        )
    allowed_job = fields[str(direct.id)]["job_evidence"]["enum"]
    assert "Develop Linux diagnostics for manufacturing test stations" in allowed_job
    assert "Paid vacation" not in allowed_job
    assert str(other.id) not in fields


def test_long_evidence_options_are_short_verbatim_excerpts():
    source = (
        "Use Linux diagnostics " + "to test networked systems under load " * 10 + ".\nMore labs."
    )
    excerpts = select_logic._excerpts(source, limit=10)
    assert len(excerpts) >= 3
    assert all(select_logic._evidence(e, source) == e and len(e) <= 130 for e in excerpts)


async def test_browser_qa_uses_testing_evidence_after_the_coverage_winner(monkeypatch):
    gap = {"playwright"}
    winner = replace(
        candidate("Python Automation with Playwright: Automate Your Work", gap),
        description="Topics include browser testing and file and directory handling.",
    )
    generic = replace(
        candidate("Playwright with TypeScript - Complete Beginner to Advanced", gap),
        description="The curriculum covers TypeScript and Playwright.",
    )
    specialist = replace(
        candidate("Playwright Power Techniques: Fast and Reliable Web Testing", gap),
        description="The curriculum covers Test Automation and Scenario Testing.",
    )
    browser = replace(
        candidate("Playwright: Web Automation Testing From Zero to Hero", gap),
        description=(
            "Automate interactions with Playwright in JavaScript, organize page objects "
            "and mock API requests to test browser workflows."
        ),
    )
    jd = "QA Automation Engineer\nBuild browser end-to-end regression tests with Playwright."
    calls = []

    async def choose(messages, **kwargs):
        request = json.loads(messages[1]["content"])
        calls.append(request)
        if "job_title" not in request:
            return response([model_pick(winner, skill="playwright", job_evidence="")])
        fields = kwargs["response_format"]["json_schema"]["schema"]["properties"]["selections"]
        options = request["courses"]
        assert {c["course_id"] for c in options} == {str(specialist.id), str(browser.id)}
        assert len(fields["items"]["anyOf"]) == 2 and fields["maxItems"] == 1
        by_id = {c["course_id"]: c for c in options}
        assert browser.description.rstrip(".") in by_id[str(browser.id)]["course_evidence_options"]
        pick = by_id[str(specialist.id)]
        return response(
            [
                model_pick(
                    specialist,
                    skill="playwright",
                    course_evidence=pick["course_evidence_options"][-1],
                    job_evidence=pick["job_evidence_options"][0],
                )
            ]
        )

    monkeypatch.setattr(select_logic, "chat", choose)
    result = await select_logic.rerank_candidates(
        [winner, generic, specialist, browser],
        ["playwright"],
        frozenset(),
        role=extract_role_context(jd),
        run_id=None,
    )
    assert len(calls) == 2
    assert result.course_selection_method == "model"
    assert (result.course_a_id, result.course_b_id) == (winner.id, specialist.id)
    assert result.course_role_topics == {str(specialist.id): ["software testing"]}
    assert "Test Automation" in result.course_reasons[str(specialist.id)]


async def test_generic_language_training_is_transferable_for_an_api_job(monkeypatch):
    leader = candidate("C# with SQL", {"csharp", "sql"})
    basic = replace(
        candidate("Beginning C Sharp", {"csharp"}),
        description="The curriculum covers C# console applications.",
    )
    jd = "Backend API Engineer\nBuild REST APIs using ASP.NET Core and C#."

    async def choose(messages, **kwargs):
        course = json.loads(messages[1]["content"])["courses"][0]
        assert course["job_evidence_options"] == [""]
        return response([model_pick(basic, skill="csharp", job_evidence="")])

    monkeypatch.setattr(select_logic, "chat", choose)
    result = await select_logic.rerank_candidates(
        [leader, basic], ["csharp", "sql"], frozenset(), role=extract_role_context(jd), run_id=None
    )
    assert result.course_selection_method == "model"
    assert result.course_b_id == basic.id
    assert result.course_role_topics == {}
    assert "Job fit" not in result.course_reasons[str(basic.id)]
