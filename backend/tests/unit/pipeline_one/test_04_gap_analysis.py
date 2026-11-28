"""Step 04 (gap analysis) — matched/missing/fit, and the §15 zero-skills failure."""

import importlib
import uuid

import pytest

from app.common.errors import PipelineStepError
from app.pipeline_one.state import PipelineState

gap_step = importlib.import_module("app.pipeline_one.04_gap_analysis")


def make_state(resume_ids: list[str], jd_ids: list[str]) -> PipelineState:
    return PipelineState(
        run_id=uuid.uuid4(),
        jd_text="a job description",
        resume_skill_ids=resume_ids,
        jd_skill_ids=jd_ids,
    )


async def test_matched_missing_and_fit_score() -> None:
    state = make_state(
        resume_ids=["python", "docker"],
        jd_ids=["python", "fastapi", "docker", "kubernetes"],
    )

    result = await gap_step.run(state)

    assert result.matched_ids == ["docker", "python"]  # sorted intersection
    # missing sorted by priority_rank: fastapi (framework, 2) before kubernetes (devops, 3)
    assert result.missing_ids == ["fastapi", "kubernetes"]
    assert result.fit_score == 50  # round(100 * 2/4)


async def test_empty_resume_skills_fails_the_run() -> None:
    with pytest.raises(PipelineStepError, match="technical skills"):
        await gap_step.run(make_state(resume_ids=[], jd_ids=["python"]))


async def test_empty_jd_skills_fails_the_run() -> None:
    with pytest.raises(PipelineStepError, match="technical skills"):
        await gap_step.run(make_state(resume_ids=["python"], jd_ids=[]))


async def test_demo_priorities_score_bucket_percentages() -> None:
    required = [
        "python",
        "java",
        "rust",
        "docker",
        "kubernetes",
        "react",
        "angular",
        "sql",
        "cobol",
    ]
    preferred = ["pytorch", "fastapi", "postgresql"]
    text = (
        "Required skills:\n"
        + ", ".join(required)
        + "\nPreferred qualifications:\n"
        + ", ".join(preferred)
    )
    state = make_state(required[:6] + preferred, required + preferred).model_copy(
        update={"jd_text": text}
    )
    result = await gap_step.run(state)
    assert result.fit_score == 78
    assert result.requirement_groups.required == sorted(required)
    assert result.requirement_groups.preferred == sorted(preferred)
    assert round(result.requirement_groups.overall(set(result.matched_ids)), 1) == 77.8


@pytest.mark.parametrize(
    ("text", "required", "preferred"),
    [
        (
            "Required: Python and Docker. Preferred: Docker and Kubernetes.",
            ["docker", "python"],
            ["kubernetes"],
        ),
        (
            "Minimum requirements\n- Python\n- Docker\nNice-to-haves\n- Kubernetes",
            ["docker", "python"],
            ["kubernetes"],
        ),
        ("Python is required; Docker is a plus.", ["python"], ["docker"]),
        ("Preferred qualifications: Docker and Kubernetes.", [], ["docker", "kubernetes"]),
        ("Required skills:\n- C#\nPreferred: Docker.", ["csharp"], ["docker"]),
    ],
)
async def test_explicit_priority_words_and_empty_buckets(text, required, preferred) -> None:  # type: ignore[no-untyped-def]
    state = make_state(["python", "docker"], required + preferred).model_copy(
        update={"jd_text": text}
    )
    result = await gap_step.run(state)
    assert result.requirement_groups.required == required
    assert result.requirement_groups.preferred == preferred
    if not required:
        assert result.fit_score == 50


@pytest.mark.parametrize(
    "text",
    [
        "Work with Python and Docker.",
        "We build with Python. Preferred: Docker.",
        "Required: Python. Responsibilities: Build images with Docker.",
        "Required: Python. Docker is not required.",
    ],
)
async def test_unclassified_skill_keeps_flat_fit(text: str) -> None:
    state = make_state(["python"], ["python", "docker"]).model_copy(update={"jd_text": text})
    result = await gap_step.run(state)
    assert result.fit_score == 50 and result.requirement_groups is None


async def test_report_only_skills_count_in_fit_and_keep_explicit_priorities() -> None:
    state = make_state(
        ["evidence:FluxProbe"], ["evidence:FluxProbe", "evidence:TraceLens", "python"]
    )
    state = state.model_copy(
        update={"jd_text": "Required: FluxProbe. Preferred: Python and TraceLens."}
    )
    result = await gap_step.run(state)
    assert result.matched_ids == ["evidence:FluxProbe"]
    assert result.missing_ids == ["python", "evidence:TraceLens"]
    assert result.fit_score == 67
    assert result.requirement_groups.preferred == ["evidence:TraceLens", "python"]
