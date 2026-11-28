"""Compare both skill extraction paths on the packaged synthetic inputs.

Run python -m app.skill_evaluation with the worker's model settings. No uploads,
profile, course queries or database writes. Gold labels are held separately.
"""

import asyncio
import importlib
import json
import time
import uuid
from pathlib import Path

from app.common.errors import PipelineStepError
from app.nlp.skill_identity import evidence_name
from app.nlp.taxonomy import get_skill_by_id
from app.nlp.text_clean import normalize
from app.pipeline_one.state import PipelineState

EXTRACT = importlib.import_module("app.pipeline_one.03_extract_skills")
GAPS = importlib.import_module("app.pipeline_one.04_gap_analysis")
INPUTS = Path(__file__).resolve().parents[1] / "data" / "evaluation" / "skill_inputs.json"


def names(ids: list[str] | None) -> list[str]:
    result: list[str] = []
    for key in ids or []:
        skill = get_skill_by_id(key)
        result.append(skill.canonical_name if skill else evidence_name(key))
    return result


async def observe(state: PipelineState, *, model: bool) -> dict[str, object]:
    started = time.monotonic()
    extracted = await EXTRACT.run(state, use_evidence=model)
    try:
        report = await GAPS.run(extracted)
    except PipelineStepError:
        report = extracted
    return {
        "resume": names(report.resume_skill_ids),
        "jd": names(report.jd_skill_ids),
        "gap": names(report.missing_ids),
        "completed": report.fit_score is not None,
        "status": report.skill_evidence_status,
        "seconds": round(time.monotonic() - started, 2),
    }


async def run() -> None:
    cases: list[dict[str, str]] = json.loads(INPUTS.read_text())
    slots = asyncio.Semaphore(3)

    async def compare(case: dict[str, str]) -> None:
        async with slots:
            state = PipelineState(
                run_id=uuid.uuid4(),
                is_guest=True,
                resume_text=normalize(case["resume"]),
                jd_text=case["jd"],
            )
            row = {
                "id": case["id"],
                "deterministic": await observe(state, model=False),
                "combined": await observe(state, model=True),
            }
            print("SKILL_ACCURACY_CASE", json.dumps(row), flush=True)

    await asyncio.gather(*(compare(case) for case in cases))
    print(f"SKILL_ACCURACY_DONE cases={len(cases)}", flush=True)


if __name__ == "__main__":
    asyncio.run(run())
