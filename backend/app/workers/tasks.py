"""Arq task entry points for analysis submissions and the scheduled jobs refresh."""

import uuid

from app.greenhouse.client import load_allowlist
from app.pipeline_one import run_pipeline
from app.pipeline_one.state import PipelineState
from app.pipeline_two import run_refresh
from app.pipeline_two.state import JobsRefreshState


async def run_pipeline_one(
    ctx: dict[str, object],
    run_id: str,
    file_bytes: bytes,
    jd_text: str,
    filename: str | None = None,
    is_guest: bool = False,
) -> None:
    state = PipelineState(
        run_id=uuid.UUID(run_id),
        is_guest=is_guest,
        jd_text=jd_text,
        filename=filename,
        file_bytes=file_bytes,
    )
    attempt = ctx.get("job_try", 1)
    assert isinstance(attempt, int)  # supplied by Arq on each delivery
    await run_pipeline(state, attempt=attempt)


async def refresh_jobs(ctx: dict[str, object]) -> None:
    """The 6-hour jobs cron: refresh every allowlisted board's postings."""
    state = JobsRefreshState(companies=sorted(load_allowlist()))
    await run_refresh(state)
