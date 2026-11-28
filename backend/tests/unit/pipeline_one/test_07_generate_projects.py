"""Step 07 (generate projects) — prompts, parallelism, and partial failure.

The LLM client is mocked, so no OpenAI is called. A fake `chat` inspects the prompt
it receives to decide which of the two projects it is and returns tagged Markdown.
"""

import asyncio
import importlib
import json
import uuid

import pytest

from app.catalog_project_evaluation import check_project_output, evaluate_manufacturing_projects
from app.common.errors import PipelineStepError
from app.llm.client import ChatResult
from app.nlp.requirements import RequirementGroups
from app.pipeline_one.state import PipelineState

projects_step = importlib.import_module("app.pipeline_one.07_generate_projects")
projects_logic = importlib.import_module("app.pipeline_one.07_generate_projects.logic")

MATCHED = ["python", "fastapi"]  # -> "Python", "FastAPI"
COURSE_COVERED = ["rag", "vector-search"]  # -> "RAG", "Vector Search"
JD = "Build and ship backend APIs."


def result_with(text: str) -> ChatResult:
    return ChatResult(
        text=text, model="gpt-4o", prompt_tokens=100, completion_tokens=200, cost_usd=0.0
    )


def is_skillbridge_prompt(messages: list[dict]) -> bool:
    return "Design a learning project" in messages[0]["content"]


def project_state() -> PipelineState:
    return PipelineState(
        run_id=uuid.uuid4(),
        jd_text=JD,
        resume_skill_ids=[*MATCHED, "postgresql"],
        matched_ids=MATCHED,
        missing_ids=[*COURSE_COVERED, "kubernetes", "docker"],
        requirement_groups=RequirementGroups(required=["docker"], preferred=["kubernetes"]),
        course_a_title="Retrieval Fundamentals",
        course_a_covered=COURSE_COVERED,
        course_b_title="Container Deployment",
        course_b_covered=["docker"],
    )


async def test_renders_prompts_with_evidence_for_both_projects(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen: list[list[dict]] = []

    async def fake_chat(
        messages, *, model, temperature=0.7, max_tokens=None, run_id=None
    ) -> ChatResult:  # type: ignore[no-untyped-def]
        seen.append(messages)
        assert model == "gpt-4o"
        assert max_tokens == projects_logic.MAX_OUTPUT_TOKENS
        assert run_id == state.run_id
        return result_with("skillbridge" if is_skillbridge_prompt(messages) else "fast-apply")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(
        update={"jd_text": JD + "\nRequired: Docker and Kubernetes."}
    )
    result = await projects_logic.generate_projects(state)

    for messages in seen:
        assert [m["role"] for m in messages] == ["system", "user"]
        context = json.loads(messages[1]["content"])
        assert context["resume_skills"] == ["Python", "FastAPI", "PostgreSQL"]
        assert context["matched_skills"] == ["Python", "FastAPI"]
        if is_skillbridge_prompt(messages):
            assert context["practice_skills"] == ["RAG", "Vector Search", "Docker"]
            assert context["required_missing"] == ["Docker"]
            assert context["preferred_missing"] == []
            assert context["job_description"] == state.jd_text
            assert context["courses"] == [
                {
                    "ref": "[[course:1]]",
                    "title": "Retrieval Fundamentals",
                    "covers": ["RAG", "Vector Search"],
                },
                {"ref": "[[course:2]]", "title": "Container Deployment", "covers": ["Docker"]},
            ]
        else:
            assert set(context) == {"role_context", "resume_skills", "matched_skills"}
            assert context["role_context"] == JD
        assert "### Phase 3" in messages[0]["content"]
        assert "### What to show" in messages[0]["content"]

    assert result.project_one_md == "fast-apply"
    assert result.project_two_md.startswith("skillbridge\n")
    assert "Retrieval Fundamentals" in result.project_two_md


async def test_no_catalog_match_uses_self_directed_gaps(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    seen = []

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(messages)
        return result_with("a project")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(update={"course_a_title": None, "course_b_title": None})
    await projects_logic.generate_projects(state)
    messages = next(m for m in seen if is_skillbridge_prompt(m))
    assert "self-directed" in messages[0]["content"]
    evidence = json.loads(messages[1]["content"])
    assert evidence["courses"] == []
    assert evidence["practice_skills"] == ["RAG", "Vector Search", "Kubernetes", "Docker"]


async def test_learning_targets_only_gaps_taught_by_the_final_choice(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    prompts = {}

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        prompts[is_skillbridge_prompt(messages)] = json.loads(messages[1]["content"])
        return result_with("Draft")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(
        update={
            "jd_text": "Test Software Developer\nValidate manufacturing test stations.",
            "missing_ids": ["docker", "bash"],
            "requirement_groups": RequirementGroups(required=["docker"], preferred=["bash"]),
            "retrieved_course_ids": [uuid.uuid4() for _ in range(5)],
            "course_a_title": "Linux Scripting for Manufacturing",
            "course_a_covered": ["bash", "python"],
            "course_b_title": None,
            "course_b_covered": None,
        }
    )
    await projects_logic.generate_projects(state)

    assert prompts[True]["courses"] == [
        {"ref": "[[course:1]]", "title": "Linux Scripting for Manufacturing", "covers": ["Bash"]}
    ]
    assert prompts[True]["practice_skills"] == ["Bash"]
    assert prompts[True]["required_missing"] == []
    assert prompts[True]["preferred_missing"] == ["Bash"]
    assert set(prompts[False]) == {"role_context", "resume_skills", "matched_skills"}
    assert prompts[False]["resume_skills"] == ["Python", "FastAPI", "PostgreSQL"]


async def test_learning_resolves_valid_refs_and_checks_only_outstanding_gaps(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = project_state().model_copy(
        update={
            "missing_ids": ["bash", "linux", "tcp-ip", "udp", "etl"],
            "course_a_title": "Linux Diagnostics in Practice",
            "course_a_covered": ["bash", "linux"],
            "course_b_title": "Packet Capture Lab",
            "course_b_covered": ["bash", "tcp-ip", "udp"],
        }
    )

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        if not is_skillbridge_prompt(messages):
            return result_with("Use Python for the board checker.")
        return result_with(
            "```markdown\n## Board validator\n"
            "1. Run the Bash check from [[course:1]], [[course:1]].\n"
            "2. Apply UDP from [[course:1]] to the packet fixture.\n"
            "3. Compare the Linux result against [[course:8]].\n```"
        )

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    result = await projects_step.run(state)
    assert result.project_one_md == "Use Python for the board checker."
    learning = result.project_two_md
    assert learning.startswith("## Board validator") and "[[course:" not in learning
    body, checks = learning.split("### Course practice checks")
    assert "Bash check from Linux Diagnostics in Practice." in body
    assert body.count("Linux Diagnostics in Practice") == 1
    assert "Apply UDP from the project exercise" in body
    assert "**Linux Diagnostics in Practice** — Apply Linux " in checks
    assert "**Packet Capture Lab** — Apply TCP/IP, UDP " in checks
    assert "expected result" in checks and "edge case" in checks
    assert "Bash" not in checks and "ETL" not in learning


@pytest.mark.parametrize(
    ("exercise", "passed"),
    [
        ("Use Bash to run a batch of board tests.", True),
        ("Use the provided tool to run board tests.", False),
        ("Use Bash to run board tests after reading the short guide.", False),
    ],
)
async def test_read_only_project_check(monkeypatch, exercise, passed) -> None:  # type: ignore[no-untyped-def]
    course = "Bash & Hardware Diagnostics"
    cited_title = "Hardware Diagnostics" if "short guide" in exercise else course
    state = project_state().model_copy(
        update={
            "missing_ids": ["bash"],
            "course_a_title": course,
            "course_a_covered": ["bash"],
            "course_b_title": None,
            "course_b_covered": None,
        }
    )
    run_ids = []
    raw_projects = []

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        run_ids.append(kwargs["run_id"])
        if is_skillbridge_prompt(messages):
            assert json.loads(messages[1]["content"])["courses"] == [
                {"ref": "[[course:1]]", "title": course, "covers": ["Bash"]}
            ]
            project = f"## Station script\nStudy **{cited_title}**. {exercise}"
        else:
            project = "## Board checker\nUse Python to check the board readings."
        text = (
            project + "\n### Phase 1\nRecord the fixture inputs for a known good board.\n"
            "### Phase 2\nAdd a failing record and compare its output to the baseline.\n"
            "### Phase 3\nRun the two records together and verify the expected pass and failure."
        )
        raw_projects.append(text)
        return result_with(text)

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    report = await evaluate_manufacturing_projects(state)
    assert run_ids == [None, None]
    assert (
        report["showcase_title"] == "Board checker" and report["learning_title"] == "Station script"
    )
    assert report["passed"] and all(report["checks"].values()) and report["cited_course"] == course
    # A shortened title or a reference that only names Bash within the title must
    # still fail if the saved document ever bypasses the grounding step.
    raw = check_project_output(state, *raw_projects)
    assert raw["passed"] == passed
    assert raw["checks"]["cites_selected_course_for_bash"] == (cited_title == course)
    assert raw["checks"]["practices_bash_outside_title"] == ("Use Bash" in exercise)


async def test_complete_fit_generates_only_a_showcase_project(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = []

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(messages)
        return result_with("a showcase project")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(update={"missing_ids": []})
    result = await projects_logic.generate_projects(state)
    assert len(calls) == 1 and not is_skillbridge_prompt(calls[0])
    assert result.project_two_md == projects_logic.NO_GAPS_MD


async def test_the_two_calls_run_in_parallel(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    both_started = asyncio.Event()
    started = 0

    async def fake_chat(
        messages, *, model, temperature=0.7, max_tokens=None, run_id=None
    ) -> ChatResult:  # type: ignore[no-untyped-def]
        nonlocal started
        started += 1
        if started == 2:
            both_started.set()
        # Each call blocks until BOTH have started — only possible if they run
        # concurrently (asyncio.gather). Sequential execution would deadlock here.
        await both_started.wait()
        return result_with("ok")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)

    # If the calls were sequential this would hang; the timeout turns that into a fail.
    result = await asyncio.wait_for(projects_logic.generate_projects(project_state()), timeout=2)
    assert result.project_one_md == "ok" and result.project_two_md.startswith("ok\n")


async def test_one_call_failing_still_yields_a_plan(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def fake_chat(
        messages, *, model, temperature=0.7, max_tokens=None, run_id=None
    ) -> ChatResult:  # type: ignore[no-untyped-def]
        if is_skillbridge_prompt(messages):
            raise RuntimeError("skillbridge call failed after retries")
        return result_with("fast-apply project")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)

    result = await projects_logic.generate_projects(project_state())

    assert result.project_one_md == "fast-apply project"  # the survivor
    assert result.project_two_md == projects_logic.UNAVAILABLE_MD  # placeholder


async def test_both_calls_failing_fails_the_run(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def fake_chat(
        messages, *, model, temperature=0.7, max_tokens=None, run_id=None
    ) -> ChatResult:  # type: ignore[no-untyped-def]
        raise RuntimeError("OpenAI down")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)

    with pytest.raises(PipelineStepError, match="couldn't generate"):
        await projects_logic.generate_projects(project_state())


async def test_run_threads_projects_onto_state(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def fake_chat(
        messages, *, model, temperature=0.7, max_tokens=None, run_id=None
    ) -> ChatResult:  # type: ignore[no-untyped-def]
        return result_with("skillbridge" if is_skillbridge_prompt(messages) else "fast-apply")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state()

    new_state = await projects_step.run(state)

    assert new_state.project_one_md == "fast-apply"
    assert new_state.project_two_md.startswith("skillbridge\n")


@pytest.mark.parametrize(
    "first_draft, rejected",
    [
        (
            "## Release verification\n### Phase 3\nCreate a Dockerfile and run the service.",
            "Docker",
        ),
        ("Use k8s for deployment. Run kubectl to verify rollout.", "Kubernetes"),
        ("## Service\n### Tech stack\n- **Git**: version control\n### Phase 2\n1. Build.", "Git"),
        ("## Service\n### Tech stack\n- Storage: Redis\n### Phase 2\n1. Build.", "Redis"),
        ("Include retrieval-augmented generation in the first milestone.", "RAG"),
    ],
)
async def test_showcase_repairs_known_gaps_and_unlisted_stack(
    monkeypatch, first_draft: str, rejected: str
) -> None:  # type: ignore[no-untyped-def]
    showcase_inputs = []
    learning_inputs = []

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        evidence = json.loads(messages[1]["content"])
        if is_skillbridge_prompt(messages):
            learning_inputs.append(evidence)
            return result_with("Practise Docker and Kubernetes with the course.")
        showcase_inputs.append(evidence)
        if "remove_from_draft" in evidence:
            return result_with(
                "## Release verification\n### Tech stack\n- Python — reproduce results"
            )
        return result_with(first_draft)

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(
        update={
            "jd_text": "Backend Software Engineer\nRequired skills: Python, Docker, Kubernetes.\n"
            "Build reproducible service releases and verify each release.",
        }
    )
    result = await projects_logic.generate_projects(state)
    assert len(showcase_inputs) == 2 and len(learning_inputs) == 1
    assert "Docker" not in showcase_inputs[0]["role_context"]
    assert "verify each release" in showcase_inputs[0]["role_context"]
    assert rejected in showcase_inputs[1]["remove_from_draft"]
    assert result.project_one_md.startswith("## Release verification")
    assert not projects_logic.showcase.violations(
        result.project_one_md, set(state.missing_ids), set(state.resume_skill_ids)
    )
    assert "Kubernetes" in result.project_two_md


@pytest.mark.parametrize("retry_raises", [True, False])
async def test_showcase_fallback_remains_buildable_with_no_matching_skills(
    monkeypatch, retry_raises
) -> None:  # type: ignore[no-untyped-def]
    calls = []

    async def fake_chat(messages, **kwargs):  # type: ignore[no-untyped-def]
        if is_skillbridge_prompt(messages):
            return result_with("Build a Kubernetes deployment.")
        evidence = json.loads(messages[1]["content"])
        calls.append(evidence)
        if "remove_from_draft" in evidence and retry_raises:
            raise RuntimeError("retry unavailable")
        return result_with("Run kubectl when the local work is complete.")

    monkeypatch.setattr(projects_logic, "chat", fake_chat)
    state = project_state().model_copy(
        update={
            "resume_skill_ids": ["python"],
            "matched_ids": [],
            "missing_ids": ["kubernetes"],
            "jd_text": "Kubernetes platform development",
        }
    )
    result = await projects_logic.generate_projects(state)
    assert len(calls) == 2 and calls[0]["role_context"] == ""
    assert "Python" in result.project_one_md and "transferable" in result.project_one_md
    for heading in (
        "### Tech stack",
        "### Phase 1",
        "### Phase 2",
        "### Phase 3",
        "### What to show",
    ):
        assert heading in result.project_one_md
    assert not projects_logic.showcase.violations(result.project_one_md, {"kubernetes"}, {"python"})
