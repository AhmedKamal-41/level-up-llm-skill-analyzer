"""Step 05 — Retrieve courses. Public entry point: run(state) -> state.

The shortlist depends only on the missing skills. The job description is used
later, when the second recommendation is selected.
"""

from app.db.engine import get_sessionmaker
from app.pipeline_one.state import PipelineState

from .logic import retrieve


async def run(
    state: PipelineState,
    *,
    query_vector: list[float] | None = None,
) -> PipelineState:
    """Accept a precomputed missing-skill vector for repeatable retrieval evaluations."""
    assert state.missing_ids is not None  # set by step 04
    async with get_sessionmaker()() as session:
        result = await retrieve(
            session,
            state.missing_ids,
            query_vector=query_vector,
        )
    return state.model_copy(update=result.model_dump())
