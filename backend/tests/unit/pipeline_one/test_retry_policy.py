"""A guest keeps its claim during recovery and gets it back only on terminal failure."""

import asyncio
from uuid import uuid4

import fakeredis.aioredis
import pytest
from arq import Retry

from app import pipeline_one
from app.auth.guest import claim_trial, trial_run_id
from app.common.errors import PipelineStepError
from app.guest_runs import create_guest_run, read_guest_run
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

    async def fail(_state):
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
