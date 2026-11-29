"""Worker-only Redis snapshots of the last completed nonterminal analysis stage."""

import logging
import uuid
from collections.abc import Awaitable
from typing import cast

import redis.asyncio as redis
from pydantic import BaseModel, Field, ValidationError

from app.pipeline_one.state import PipelineState

logger = logging.getLogger(__name__)
CHECKPOINT_TTL_SECONDS = 60 * 60


def _key(run_id: uuid.UUID) -> str:
    return f"analysis:checkpoint:v1:{run_id}"


class _Checkpoint(BaseModel):
    # Stage 8 persists the finished report. Only stages with a successor need a checkpoint.
    completed_stage: int = Field(ge=1, le=7)
    state: PipelineState


async def save_checkpoint(client: redis.Redis, state: PipelineState, completed_stage: int) -> None:
    checkpoint = _Checkpoint(completed_stage=completed_stage, state=state)
    # Arq already holds the submitted upload. No binary copy belongs in this snapshot.
    payload = checkpoint.model_dump_json(exclude={"state": {"file_bytes"}}, exclude_none=True)
    await cast(
        "Awaitable[bool]", client.set(_key(state.run_id), payload, ex=CHECKPOINT_TTL_SECONDS)
    )


async def load_checkpoint(
    client: redis.Redis, initial_state: PipelineState
) -> tuple[int, PipelineState]:
    """Restore typed intermediate results, or restart from the original queued inputs."""
    raw = await cast("Awaitable[str | None]", client.get(_key(initial_state.run_id)))
    if raw is None:
        return 0, initial_state
    try:
        checkpoint = _Checkpoint.model_validate_json(raw)
    except ValidationError:
        # Validation errors can include the actual résumé or JD. Only log the run ID.
        logger.warning("Invalid analysis checkpoint for run %s", initial_state.run_id)
        return 0, initial_state
    state = checkpoint.state
    if (
        state.run_id != initial_state.run_id
        or state.is_guest != initial_state.is_guest
        or state.user_id != initial_state.user_id
    ):
        logger.warning("Analysis checkpoint identity mismatch for run %s", initial_state.run_id)
        return 0, initial_state
    return checkpoint.completed_stage, state


async def delete_checkpoint(client: redis.Redis, run_id: uuid.UUID) -> None:
    await client.delete(_key(run_id))
