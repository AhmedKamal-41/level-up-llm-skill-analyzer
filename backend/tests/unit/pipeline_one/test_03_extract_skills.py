"""Step 03 (extract skills) — real matcher over both texts; empty is not an error."""

import importlib
import uuid

import pytest

from app.catalog_evaluation import CASES, Case
from app.common.errors import PipelineStepError
from app.nlp.matcher import extract_skill_ids
from app.pipeline_one.state import PipelineState
from app.rag.role_context import extract_role_context

skills_step = importlib.import_module("app.pipeline_one.03_extract_skills")
gap_step = importlib.import_module("app.pipeline_one.04_gap_analysis")


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
async def test_catalog_evaluation_cases_have_their_declared_gaps(case: Case) -> None:
    state = PipelineState(
        run_id=uuid.uuid4(), is_guest=True, jd_text=case.jd, resume_text=case.resume
    )
    extracted = await skills_step.run(state, use_evidence=False)
    assessed = await gap_step.run(extracted)

    assert set(assessed.missing_ids or []) == {case.gap, *case.additional_gaps}


async def test_extracts_ids_from_both_texts() -> None:
    state = PipelineState(
        run_id=uuid.uuid4(),
        jd_text="We build with Python, Docker, and Kubernetes.",
        resume_text="Backend engineer experienced in Python and FastAPI.",
    )

    result = await skills_step.run(state)

    assert "python" in result.resume_skill_ids
    assert "fastapi" in result.resume_skill_ids
    assert {"python", "docker", "kubernetes"} <= set(result.jd_skill_ids)
    # Deterministic, sorted output.
    assert result.resume_skill_ids == sorted(result.resume_skill_ids)


async def test_no_skills_yields_empty_lists_not_an_error() -> None:
    state = PipelineState(
        run_id=uuid.uuid4(),
        jd_text="The quick brown fox jumps over the lazy dog.",
        resume_text="A hardworking team player who loves a challenge.",
    )

    result = await skills_step.run(state)

    # Step 03 never fails on emptiness — that's step 04's job.
    assert result.resume_skill_ids == []
    assert result.jd_skill_ids == []


@pytest.mark.parametrize("resume_suffix", ["", "Experienced in object-oriented programming (OOP)."])
async def test_job_context_does_not_change_weighted_fit(resume_suffix: str) -> None:
    jd = (
        "Full Stack Developer\n"
        "Required skills: C#, API design, AWS, OOP, functional programming, system design, "
        "cloud computing.\n"
        "Preferred skills: Bash, unit testing, frontend development, backend development, "
        "web development, mobile development."
    )
    state = PipelineState(
        run_id=uuid.uuid4(),
        jd_text=jd,
        resume_text=f"My work covers C#, API design, AWS, and unit testing. {resume_suffix}",
    )
    assessed = await gap_step.run(await skills_step.run(state))

    assert assessed.resume_skill_ids == ["api-design", "aws", "csharp", "unit-testing"]
    assert assessed.jd_skill_ids == ["api-design", "aws", "bash", "csharp", "unit-testing"]
    assert assessed.matched_ids == assessed.resume_skill_ids
    assert assessed.missing_ids == ["bash"]
    assert assessed.requirement_groups.required == ["api-design", "aws", "csharp"]
    assert assessed.requirement_groups.preferred == ["bash", "unit-testing"]
    assert assessed.fit_score == 83  # All required skills and one of two preferred skills.
    assert extract_role_context(assessed.jd_text).title == "Full Stack Developer"
    assert "object-oriented-programming" in extract_skill_ids("Course: OOP in C#.")


async def test_posting_with_only_general_concepts_has_no_measurable_gap() -> None:
    state = PipelineState(
        run_id=uuid.uuid4(),
        jd_text="Frontend developer. Required: OOP and system design.",
        resume_text="Python and C#",
    )
    extracted = await skills_step.run(state)
    assert extracted.jd_skill_ids == []
    with pytest.raises(PipelineStepError, match="skills"):
        await gap_step.run(extracted)


async def test_optional_model_adds_only_evidence_ids_and_skips_guest_ledger(monkeypatch):
    from app.nlp.skill_evidence import EvidenceResult

    state = PipelineState(
        run_id=uuid.uuid4(),
        is_guest=True,
        resume_text="I used Python.",
        jd_text="Use Python and AcmeKit.",
    )
    calls = []

    async def fake_discovery(resume_text, jd_text, resume_ids, jd_ids, *, run_id):
        calls.append(run_id)
        return EvidenceResult(["python"], ["evidence:AcmeKit"], "ok")

    monkeypatch.setattr(skills_step, "discover_skills", fake_discovery)
    plain = await skills_step.run(state, use_evidence=False)
    assert plain.skill_evidence_status == "off" and not calls
    enhanced = await skills_step.run(state, use_evidence=True)
    assert enhanced.skill_evidence_status == "ok" and calls == [None]
    assert enhanced.resume_skill_ids == ["python"]
    assert enhanced.jd_skill_ids == ["evidence:AcmeKit", "python"]
    assert (await gap_step.run(enhanced)).missing_ids == ["evidence:AcmeKit"]
