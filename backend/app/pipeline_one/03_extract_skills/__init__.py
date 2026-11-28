"""Step 03 — extract assessable skills and, when enabled, verify additional mentions."""

from app.config import get_settings
from app.nlp.skill_evidence import discover_skills
from app.pipeline_one.state import PipelineState

from .logic import extract_skills


async def run(state: PipelineState, *, use_evidence: bool | None = None) -> PipelineState:
    assert state.resume_text is not None
    result = extract_skills(state.resume_text, state.jd_text)
    enabled = get_settings().skill_evidence_enabled if use_evidence is None else use_evidence
    if not enabled:
        return state.model_copy(update={**result.model_dump(), "skill_evidence_status": "off"})

    extra = await discover_skills(
        state.resume_text,
        state.jd_text,
        result.resume_skill_ids,
        result.jd_skill_ids,
        run_id=state.run_id if state.user_id and not state.is_guest else None,
    )
    return state.model_copy(
        update={
            "resume_skill_ids": sorted(set(result.resume_skill_ids).union(extra.resume_ids)),
            "jd_skill_ids": sorted(set(result.jd_skill_ids).union(extra.jd_ids)),
            "skill_evidence_status": extra.status,
        }
    )
