import json
import uuid

import fakeredis.aioredis
import pytest

from app.nlp.requirements import RequirementGroups
from app.pipeline_one.checkpoints import (
    CHECKPOINT_TTL_SECONDS,
    delete_checkpoint,
    load_checkpoint,
    save_checkpoint,
)
from app.pipeline_one.state import PipelineState


@pytest.fixture
def redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def make_input(run_id: uuid.UUID, is_guest: bool) -> PipelineState:
    return PipelineState(
        run_id=run_id,
        user_id=None if is_guest else uuid.uuid4(),
        is_guest=is_guest,
        filename="résumé.pdf",
        file_bytes=b"%PDF-1.7\xff",
        jd_text="Software test developer",
    )


@pytest.mark.parametrize("is_guest", [False, True])
async def test_round_trip_restores_typed_state_and_excludes_upload(redis, is_guest) -> None:
    initial = make_input(uuid.uuid4(), is_guest)
    course_ids = [uuid.uuid4(), uuid.uuid4()]
    saved = initial.model_copy(
        update={
            "resume_text": "Résumé: Python",
            "missing_ids": ["bash"],
            "requirement_groups": RequirementGroups(required=["bash"], preferred=[]),
            "retrieved_course_ids": course_ids,
            "course_a_id": course_ids[0],
            "course_role_topics": {str(course_ids[0]): ["testing"]},
            "project_one_md": "Build a test runner",
        }
    )
    await save_checkpoint(redis, saved, completed_stage=7)

    [key] = await redis.keys("*")
    assert "file_bytes" not in json.loads(await redis.get(key))["state"]
    assert 0 < await redis.ttl(key) <= CHECKPOINT_TTL_SECONDS
    stage, restored = await load_checkpoint(redis, initial)
    assert stage == 7
    assert restored == saved.model_copy(update={"file_bytes": None})
    assert isinstance(restored.requirement_groups, RequirementGroups)
    assert isinstance(restored.course_a_id, uuid.UUID)


async def test_latest_completed_stage_replaces_previous_then_cleanup_is_idempotent(redis) -> None:
    initial = make_input(uuid.uuid4(), False)
    await save_checkpoint(redis, initial, 1)
    await save_checkpoint(redis, initial.model_copy(update={"resume_text": "extracted"}), 2)
    stage, restored = await load_checkpoint(redis, initial)
    assert (stage, restored.resume_text) == (2, "extracted")
    await delete_checkpoint(redis, initial.run_id)
    await delete_checkpoint(redis, initial.run_id)
    assert await load_checkpoint(redis, initial) == (0, initial)


async def test_unusable_or_expired_snapshot_falls_back_to_queued_inputs(redis) -> None:
    initial = make_input(uuid.uuid4(), False)
    await save_checkpoint(redis, initial, 1)
    [key] = await redis.keys("*")
    # A snapshot copied from another run must never supply someone else's intermediate results.
    other = make_input(uuid.uuid4(), False)
    await save_checkpoint(redis, other, 3)
    [other_key] = await redis.keys(f"*{other.run_id}")
    await redis.set(key, await redis.get(other_key))
    assert await load_checkpoint(redis, initial) == (0, initial)
    await redis.set(key, "{")
    assert await load_checkpoint(redis, initial) == (0, initial)
    await redis.expire(key, 0)
    assert await load_checkpoint(redis, initial) == (0, initial)
    assert (await load_checkpoint(redis, other))[0] == 3
