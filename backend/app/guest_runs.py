"""Guest run records in Redis (design §10, requirement F3).

Guests have no Postgres rows. A guest analysis lives entirely in one Redis key,
`guest_run:{run_id}`, with a 1-hour TTL: the pipeline bumps its status/current_stage
as it runs, and step 8 writes the finished plan payload into it instead of a Plan row.
`GET /runs/{id}` reads it back. When the TTL lapses the run is gone.

Each record is bound to the guest browser that started it: `owner` is that guest's key
(app/auth/guest.py — a hash of the HttpOnly `gid` cookie), and GET /runs/{id} serves
the record only to a request carrying the same guest cookie. Copying the run URL into
another browser is not enough to read it.

Every function takes the Redis client so it stays unit-testable against fakeredis,
like app/auth/sessions.py. Each write resets the 1-hour TTL, so the finished plan is
readable for an hour after it completes.
"""

import json
import uuid
from collections.abc import Awaitable
from typing import Any, cast

import redis.asyncio as redis

from app.auth.guest import release_trial

GUEST_TTL_SECONDS = 3600  # 1 hour
_KEY_PREFIX = "guest_run:"


def _key(run_id: uuid.UUID) -> str:
    return f"{_KEY_PREFIX}{run_id}"


async def create_guest_run(
    client: redis.Redis, run_id: uuid.UUID, jd_text: str, owner: str
) -> None:
    await _write(
        client,
        run_id,
        {
            "owner": owner,
            "status": "queued",
            "current_stage": None,
            "error_message": None,
            "jd_text": jd_text,
            "plan": None,
        },
    )


async def read_guest_run(client: redis.Redis, run_id: uuid.UUID) -> dict[str, Any] | None:
    raw = await cast("Awaitable[str | None]", client.get(_key(run_id)))
    if raw is None:
        return None
    return cast("dict[str, Any]", json.loads(raw))


async def read_owned_guest_run(
    client: redis.Redis, run_id: uuid.UUID, owner: str | None
) -> dict[str, Any] | None:
    """The record, but only for the guest that owns it (None otherwise, or if expired)."""
    if owner is None:
        return None
    record = await read_guest_run(client, run_id)
    if record is None or record.get("owner") != owner:
        return None
    return record


async def delete_guest_run(client: redis.Redis, run_id: uuid.UUID) -> None:
    await client.delete(_key(run_id))


async def set_guest_stage(client: redis.Redis, run_id: uuid.UUID, stage: int) -> None:
    await _update(client, run_id, {"status": "running", "current_stage": stage})


async def mark_guest_failed(client: redis.Redis, run_id: uuid.UUID, message: str) -> None:
    await _update(client, run_id, {"status": "failed", "error_message": message})
    # A run that produced no report shouldn't cost the guest their one free analysis.
    record = await read_guest_run(client, run_id)
    if record is not None and record.get("owner"):
        await release_trial(client, record["owner"], str(run_id))


async def save_guest_plan(client: redis.Redis, run_id: uuid.UUID, plan: dict[str, Any]) -> None:
    await _update(client, run_id, {"status": "completed", "current_stage": 8, "plan": plan})


async def _update(client: redis.Redis, run_id: uuid.UUID, changes: dict[str, Any]) -> None:
    record = await read_guest_run(client, run_id)
    if record is None:
        return  # expired mid-run — nothing to update
    record.update(changes)
    await _write(client, run_id, record)


async def _write(client: redis.Redis, run_id: uuid.UUID, record: dict[str, Any]) -> None:
    await cast(
        "Awaitable[bool]",
        client.set(_key(run_id), json.dumps(record), ex=GUEST_TTL_SECONDS),
    )
