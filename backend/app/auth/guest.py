"""Guest identity + the one-free-analysis allowance, backed by Redis.

A guest is recognized by a server-issued, opaque, HttpOnly cookie (`gid`). The
cookie value is 32 random bytes; Redis only ever stores its sha256 (the "guest key"),
so a Redis dump can't be replayed as cookies. A cookie is honoured only if its key is
in Redis — a client can't mint its own identity.

The allowance is a separate key per guest, claimed with SET NX: the first submission
atomically writes its run_id, and any concurrent or later submission sees the key
already taken. That is what makes a double-click or a second tab unable to enqueue a
second run. The claim is released (compare-and-delete) only when that exact run could
not be started, or the pipeline failed it — never on report expiry or sign-out.

IP rate limiting is deliberately NOT part of this: two people behind one Wi-Fi each
get their own trial (app/common/rate_limit.py holds the separate per-IP abuse caps).

Every function takes the Redis client, like app/auth/sessions.py, so it stays
unit-testable against fakeredis.
"""

import hashlib
import secrets
from collections.abc import Awaitable
from typing import cast

import redis.asyncio as redis
from fastapi import Request, Response
from redis.exceptions import WatchError

from app.config import get_settings

GUEST_COOKIE_NAME = "gid"
# The identity (and so the "already used" marker) outlives the 1-hour report by far:
# expiring a report must not hand the guest a fresh trial.
GUEST_IDENTITY_TTL_SECONDS = 365 * 24 * 60 * 60

TRIAL_USED_MESSAGE = (
    "You’ve used your free analysis. Sign in with Google to run another and save your plans."
)

_ID_PREFIX = "guest:id:"
_TRIAL_PREFIX = "guest:trial:"


def trial_key(guest_key: str) -> str:
    return _TRIAL_PREFIX + guest_key


def guest_key_for(token: str) -> str:
    """The Redis-side id for a cookie value (sha256 — the raw token is never stored)."""
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_guest(client: redis.Redis) -> tuple[str, str]:
    """Mint a new guest identity. Returns (cookie token, guest key)."""
    token = secrets.token_urlsafe(32)
    key = guest_key_for(token)
    await cast("Awaitable[bool]", client.set(_ID_PREFIX + key, "1", ex=GUEST_IDENTITY_TTL_SECONDS))
    return token, key


async def resolve_guest(client: redis.Redis, request: Request) -> str | None:
    """The guest key for this request's cookie, or None if absent or not server-issued."""
    token = request.cookies.get(GUEST_COOKIE_NAME)
    if not token:
        return None
    key = guest_key_for(token)
    if not await cast("Awaitable[int]", client.exists(_ID_PREFIX + key)):
        return None
    return key


async def claim_trial(client: redis.Redis, guest_key: str, run_id: str) -> str | None:
    """Atomically claim the free analysis for `run_id`.

    Returns None if this call won the claim, or the run_id that already holds it.
    """
    won = await cast(
        "Awaitable[bool | None]",
        client.set(trial_key(guest_key), run_id, nx=True, ex=GUEST_IDENTITY_TTL_SECONDS),
    )
    if won:
        return None
    existing = await cast("Awaitable[str | None]", client.get(trial_key(guest_key)))
    return existing or ""  # "" if it vanished between the two calls — still not ours


async def trial_run_id(client: redis.Redis, guest_key: str) -> str | None:
    """The run_id that used this guest's trial, or None if it's still available."""
    return await cast("Awaitable[str | None]", client.get(trial_key(guest_key)))


async def release_trial(client: redis.Redis, guest_key: str, run_id: str) -> None:
    """Give the trial back — but only if `run_id` is still the one holding it.

    Compare-and-delete under WATCH, so a stale release can never free a claim that a
    different run now holds.
    """
    key = trial_key(guest_key)
    async with client.pipeline(transaction=True) as pipe:
        try:
            await pipe.watch(key)
            if await pipe.get(key) != run_id:
                await pipe.unwatch()  # type: ignore[no-untyped-call]
                return
            pipe.multi()  # type: ignore[no-untyped-call]
            pipe.delete(key)
            await pipe.execute()
        except WatchError:
            return  # someone changed it under us — then it isn't ours to release


def set_guest_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=GUEST_COOKIE_NAME,
        value=token,
        max_age=GUEST_IDENTITY_TTL_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
