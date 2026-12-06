"""A guest keeps its claim during recovery and gets it back only on terminal failure."""

import asyncio
import importlib
from unittest.mock import AsyncMock
from uuid import uuid4

import fakeredis.aioredis
import pytest
from arq import Retry

from app import pipeline_one
from app.auth.guest import claim_trial, trial_run_id
from app.common.errors import PipelineStepError
from app.guest_runs import create_guest_run, read_guest_run, set_guest_stage
from app.pipeline_one.checkpoints import load_checkpoint, save_checkpoint
from app.pipeline_one.state import PipelineState


@pytest.mark.parametrize("interrupted", [False, True])
async def test_maximum_two_executions_and_final_trial_release(monkeypatch, interrupted) -> None:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(pipeline_one, "get_redis_client", lambda: client)
    state = PipelineState(run_id=uuid4(), is_guest=True, jd_text="Test developer")
    owner = "test-owner"
    await create_guest_run(client, state.run_id, state.jd_text, owner)
    await claim_trial(client, owner, str(state.run_id))
    await save_checkpoint(client, state, completed_stage=5)
    executions = 0

    async def fail(_state, _current_stage):
        nonlocal executions
        executions += 1
        if interrupted:
            raise asyncio.CancelledError()
        raise PipelineStepError("Project service unavailable", retryable=True)

    monkeypatch.setattr(pipeline_one, "_run_stages", fail)
    with pytest.raises(Retry):
        await pipeline_one.run_pipeline(state, attempt=1)
    assert await trial_run_id(client, owner) == str(state.run_id)
    assert (await load_checkpoint(client, state))[0] == 5

    if interrupted:
        with pytest.raises(Retry):
            await pipeline_one.run_pipeline(state, attempt=2)
        assert await trial_run_id(client, owner) == str(state.run_id)
        await pipeline_one.run_pipeline(state, attempt=3)
    else:
        await pipeline_one.run_pipeline(state, attempt=2)

    assert executions == 2
    assert (await read_guest_run(client, state.run_id))["status"] == "failed"
    assert await trial_run_id(client, owner) is None
    assert (await load_checkpoint(client, state))[0] == 0
    await client.aclose()


@pytest.mark.parametrize("cached_stage", [None, 2], ids=["missing", "stale"])
async def test_guest_cannot_rewind_a_run_with_lost_progress(monkeypatch, cached_stage) -> None:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(pipeline_one, "get_redis_client", lambda: client)
    state = PipelineState(run_id=uuid4(), is_guest=True, jd_text="Test developer")
    owner = "test-owner"
    await create_guest_run(client, state.run_id, state.jd_text, owner)
    await claim_trial(client, owner, str(state.run_id))
    await set_guest_stage(client, state.run_id, 6)
    if cached_stage is not None:
        await save_checkpoint(client, state, completed_stage=cached_stage)

    advance = AsyncMock(side_effect=AssertionError("an earlier stage was replayed"))
    monkeypatch.setattr(pipeline_one, "_advance_stage", advance)
    await pipeline_one.run_pipeline(state, attempt=2)

    advance.assert_not_awaited()
    record = await read_guest_run(client, state.run_id)
    assert record["status"] == "failed"
    assert record["current_stage"] == 6
    assert await trial_run_id(client, owner) is None
    await client.aclose()


async def test_first_stage_retry_still_has_the_uploaded_file(monkeypatch) -> None:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(pipeline_one, "get_redis_client", lambda: client)
    persist = importlib.import_module("app.pipeline_one.08_persist.logic")
    monkeypatch.setattr(persist, "get_redis_client", lambda: client)
    state = PipelineState(
        run_id=uuid4(), is_guest=True, jd_text="Test developer", file_bytes=b"PDF"
    )
    await create_guest_run(client, state.run_id, state.jd_text, owner="test-owner")

    ingest = AsyncMock(side_effect=[TimeoutError(), state.model_copy(update={"file_bytes": None})])
    monkeypatch.setattr(importlib.import_module(pipeline_one.STEP_MODULES[0]), "run", ingest)
    for module in pipeline_one.STEP_MODULES[1:-1]:
        monkeypatch.setattr(
            importlib.import_module(module), "run", AsyncMock(side_effect=lambda s: s)
        )

    with pytest.raises(Retry):
        await pipeline_one.run_pipeline(state, attempt=1)
    assert (await read_guest_run(client, state.run_id))["current_stage"] == 1
    assert (await load_checkpoint(client, state))[0] == 0

    await pipeline_one.run_pipeline(state, attempt=2)
    assert [call.args[0].file_bytes for call in ingest.await_args_list] == [b"PDF", b"PDF"]
    assert (await read_guest_run(client, state.run_id))["status"] == "completed"
    await client.aclose()
