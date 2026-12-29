"""Step 07 - Generate projects. Public entry point: run(state) -> state.

Generates the showcase and, when there are skill gaps, a learning project
in parallel. Sets project_one_md and project_two_md.
"""

from app.pipeline_one.state import PipelineState

from .logic import generate_projects


async def run(state: PipelineState) -> PipelineState:
    result = await generate_projects(state)
    return state.model_copy(update=result.model_dump())
