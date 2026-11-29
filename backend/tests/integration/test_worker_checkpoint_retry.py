"""A real Arq re-delivery resumes the guest's run in a fresh worker."""

import asyncio
import importlib
import uuid
from copy import deepcopy

import pytest
from arq import create_pool
from arq.worker import create_worker, get_kwargs
from redis.exceptions import ConnectionError as RedisConnectionError

from app.auth.guest import claim_trial, trial_run_id
from app.db.redis import get_redis_client
from app.guest_runs import create_guest_run, read_guest_run
from app.pipeline_one import STEP_MODULES
from app.pipeline_one.state import PipelineState
from app.workers.settings import WorkerSettings


async def test_fresh_worker_resumes_the_same_guest_job(monkeypatch: pytest.MonkeyPatch) -> None:
    run_id = uuid.uuid4()
    owner = f"test-owner-{run_id}"
    queue_name = f"test:retry:{run_id}"
    jd_text = "A manufacturing test developer role"
    shortlist = [uuid.uuid4(), uuid.uuid4()]
    stages: list[int] = []

    def simulated_step(number: int):
        async def run(state: PipelineState) -> PipelineState:
            stages.append(number)
            if number == 1:
                return state.model_copy(update={"file_bytes": None})
            if number == 5:
                return state.model_copy(update={"retrieved_course_ids": shortlist})
            if number == 6:
                assert state.retrieved_course_ids == shortlist
                if stages.count(6) == 1:
                    raise RuntimeError("course service temporarily unavailable")
            if number == 7:
                return state.model_copy(update={"project_one_md": "Build a test harness"})
            return state

        return run

    # Replace the seven external/model stages; the worker, checkpoints, progress
    # updates, stage 8 report persistence, and Redis queue all run normally.
    for number, module in enumerate(STEP_MODULES[:-1], start=1):
        monkeypatch.setattr(importlib.import_module(module), "run", simulated_step(number))

    async def process_one_delivery():
        # Sentry wraps Arq's functions in place when starting a worker.
        settings = deepcopy(get_kwargs(WorkerSettings))
        settings["cron_jobs"] = []
        worker = create_worker(
            settings,
            queue_name=queue_name,
            burst=True,
            max_burst_jobs=1,
            poll_delay=0.01,
            handle_signals=False,
        )
        try:
            await asyncio.wait_for(worker.async_run(), timeout=10)
            return worker
        finally:
            await worker.close()

    # Isolate the app's cached Redis connection on this test's event loop.
    get_redis_client.cache_clear()
    client = get_redis_client()
    try:
        await client.ping()
    except RedisConnectionError:
        await client.aclose()
        get_redis_client.cache_clear()
        pytest.skip("A Redis server is required to exercise real Arq delivery")

    try:
        await create_guest_run(client, run_id, jd_text, owner)
        assert await claim_trial(client, owner, str(run_id)) is None
        async with await create_pool(WorkerSettings.redis_settings) as producer:
            job = await producer.enqueue_job(
                "run_pipeline_one",
                str(run_id),
                b"resume",
                jd_text,
                "resume.pdf",
                True,
                _queue_name=queue_name,
                _job_id=str(run_id),
            )
            assert job is not None
            first = await process_one_delivery()
            assert first.jobs_retried == 1
            assert stages == [1, 2, 3, 4, 5, 6]
            record = await read_guest_run(client, run_id)
            assert record is not None and record["status"] in {"queued", "running"}
            assert await trial_run_id(client, owner) == str(run_id)

            assert await producer.zscore(queue_name, job.job_id) is not None
            second = await process_one_delivery()
            assert second.jobs_complete == 1
            assert stages == [1, 2, 3, 4, 5, 6, 6, 7]
            record = await read_guest_run(client, run_id)
            assert record is not None and record["status"] == "completed"
            assert record["plan"]["id"] == str(run_id)
            assert record["plan"]["project_one_md"] == "Build a test harness"
            assert await trial_run_id(client, owner) == str(run_id)
    finally:
        try:
            keys = [key async for key in client.scan_iter(match=f"*{run_id}*")]
            if keys:
                await client.delete(*keys)
        finally:
            await client.aclose()
            get_redis_client.cache_clear()
