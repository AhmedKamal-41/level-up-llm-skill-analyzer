"""Step 07 — Generate projects. Public entry point: run(state) -> state.

Renders the two prompts from the state and generates both projects with parallel
gpt-4o calls. Sets project_one_md and project_two_md.
"""

from app.pipeline_one.state import PipelineState

from .logic import generate_projects


async def run(state: PipelineState) -> PipelineState:
    result = await generate_projects(state)
    return state.model_copy(update=result.model_dump())
