"""Step 06 — Send the five retrieved courses to GPT and save its grounded selection."""

from app.db.engine import get_sessionmaker
from app.pipeline_one.state import PipelineState
from app.rag.retriever import load_candidates_by_ids
from app.rag.role_context import extract_role_context

from .logic import rerank_candidates


async def run(state: PipelineState) -> PipelineState:
    assert state.retrieved_course_ids is not None and state.missing_ids is not None
    required = (
        frozenset(state.requirement_groups.required) if state.requirement_groups else frozenset()
    )
    async with get_sessionmaker()() as session:
        candidates = await load_candidates_by_ids(session, state.retrieved_course_ids[:5])
    result = await rerank_candidates(
        candidates,
        state.missing_ids,
        required,
        role=extract_role_context(state.jd_text),
        job_description=state.jd_text,
        run_id=state.run_id if state.user_id and not state.is_guest else None,
    )
    return state.model_copy(update=result.model_dump())
