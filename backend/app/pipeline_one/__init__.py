"""Run the eight analysis stages, restoring intermediate data after a worker retry."""

import asyncio
import importlib
import logging

import logfire
from arq import Retry
from redis.exceptions import RedisError
from sqlalchemy import update

from app.common.errors import PipelineStepError
from app.db.engine import get_sessionmaker
from app.db.redis import get_redis_client
from app.guest_runs import mark_guest_failed, read_guest_run, set_guest_stage
from app.models import Run
from app.pipeline_one.checkpoints import delete_checkpoint, load_checkpoint, save_checkpoint
from app.pipeline_one.state import PipelineState

STEP_MODULES = [
    "app.pipeline_one.01_ingest",
    "app.pipeline_one.02_extract_text",
    "app.pipeline_one.03_extract_skills",
    "app.pipeline_one.04_gap_analysis",
    "app.pipeline_one.05_retrieve_courses",
    "app.pipeline_one.06_select_courses",
    "app.pipeline_one.07_generate_projects",
    "app.pipeline_one.08_persist",
]

ANALYSIS_ATTEMPTS = 2
ACTIVE = ("queued", "running")
GENERIC_FAILURE = "Something went wrong while building your plan. Please try again."
logger = logging.getLogger(__name__)


async def run_pipeline(state: PipelineState, *, attempt: int) -> None:
    """Retry transient errors once, keeping the run and guest trial active in between."""
    if attempt > ANALYSIS_ATTEMPTS:
        # A killed worker can leave a run active. This delivery only finalizes it.
        await _mark_failed(state, GENERIC_FAILURE)
        await _discard_checkpoint(state)
        return

    try:
        pending = await _pending_state(state)
        if pending is not None:
            await _run_stages(*pending)
    except asyncio.CancelledError as exc:
        # Shutdown or Arq's execution timeout. The next delivery gets the checkpoint,
        # or only finalizes the run if the second execution was interrupted.
        raise Retry() from exc
    except PipelineStepError as exc:
        if exc.retryable and attempt < ANALYSIS_ATTEMPTS:
            raise Retry(defer=1) from exc
        await _record_failure(state, exc.message)
    except Exception as exc:
        if attempt < ANALYSIS_ATTEMPTS:
            raise Retry(defer=1) from exc
        await _record_failure(state, GENERIC_FAILURE)
        raise
    else:
        await _discard_checkpoint(state)


async def _record_failure(state: PipelineState, message: str) -> None:
    try:
        await _mark_failed(state, message)
    except Exception as exc:
        # If the status store was down too, leave the checkpoint intact for redelivery.
        raise Retry(defer=1) from exc
    await _discard_checkpoint(state)


async def _pending_state(state: PipelineState) -> tuple[PipelineState, int | None] | None:
    if state.is_guest:
        record = await read_guest_run(get_redis_client(), state.run_id)
        if record is None or record["status"] not in ACTIVE:
            return None
        return state, record["current_stage"]

    async with get_sessionmaker()() as session:
        run = await session.get(Run, state.run_id)
        if run is None or run.status not in ACTIVE:
            return None
        return state.model_copy(update={"user_id": run.user_id}), run.current_stage


async def _run_stages(initial_state: PipelineState, current_stage: int | None) -> None:
    client = get_redis_client()
    last_completed, state = await load_checkpoint(client, initial_state)
    # Stage N is marked running only after the output from N-1 was saved.
    if current_stage is not None and last_completed + 1 < current_stage:
        raise PipelineStepError(
            "Your saved analysis progress is unavailable. Please start a new analysis."
        )
    for index in range(last_completed, len(STEP_MODULES)):
        stage_number = index + 1
        module_name = STEP_MODULES[index]
        await _advance_stage(state, stage_number)
        step = importlib.import_module(module_name)
        with logfire.span(
            "pipeline_one.step {step}",
            step=module_name,
            stage=stage_number,
            run_id=str(state.run_id),
            user_id=str(state.user_id) if state.user_id else None,
        ):
            state = await step.run(state)
        # The last stage commits the finished report and its terminal status together.
        if stage_number < len(STEP_MODULES):
            await save_checkpoint(client, state, stage_number)


async def _discard_checkpoint(state: PipelineState) -> None:
    try:
        await delete_checkpoint(get_redis_client(), state.run_id)
    except RedisError:
        # The terminal status is authoritative. The checkpoint also has an expiry.
        logger.warning("Could not clear checkpoint for run %s", state.run_id, exc_info=True)


async def _advance_stage(state: PipelineState, stage_number: int) -> None:
    if state.is_guest:
        await set_guest_stage(get_redis_client(), state.run_id, stage_number)
        return
    async with get_sessionmaker()() as session:
        await session.execute(
            update(Run)
            .where(Run.id == state.run_id, Run.status.in_(ACTIVE))
            .values(status="running", current_stage=stage_number)
        )
        await session.commit()


async def _mark_failed(state: PipelineState, message: str) -> None:
    if state.is_guest:
        await mark_guest_failed(get_redis_client(), state.run_id, message)
        return
    async with get_sessionmaker()() as session:
        await session.execute(
            update(Run)
            .where(Run.id == state.run_id, Run.status.in_(ACTIVE))
            .values(status="failed", error_message=message)
        )
        await session.commit()
