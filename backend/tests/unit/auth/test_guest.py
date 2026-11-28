"""Unit tests for guest identity + the one-free-analysis claim (app/auth/guest.py)."""

import asyncio

import fakeredis.aioredis
import pytest
from starlette.requests import Request

from app.auth.guest import (
    GUEST_COOKIE_NAME,
    claim_trial,
    guest_key_for,
    issue_guest,
    release_trial,
    resolve_guest,
    trial_run_id,
)


@pytest.fixture
def fake_redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def request_with_cookie(token: str | None) -> Request:
    headers = [(b"cookie", f"{GUEST_COOKIE_NAME}={token}".encode())] if token else []
    return Request({"type": "http", "headers": headers})


async def test_issued_identity_resolves_and_stores_only_a_hash(fake_redis) -> None:  # type: ignore[no-untyped-def]
    token, key = await issue_guest(fake_redis)

    assert key == guest_key_for(token)
    assert await resolve_guest(fake_redis, request_with_cookie(token)) == key
    # The raw cookie value never appears in Redis.
    assert all(token not in k for k in await fake_redis.keys("*"))


async def test_unknown_or_missing_cookie_is_not_a_guest(fake_redis) -> None:  # type: ignore[no-untyped-def]
    assert await resolve_guest(fake_redis, request_with_cookie(None)) is None
    # A self-minted cookie value is not honoured — identities are server-issued.
    assert await resolve_guest(fake_redis, request_with_cookie("made-up-token")) is None


async def test_concurrent_claims_have_exactly_one_winner(fake_redis) -> None:  # type: ignore[no-untyped-def]
    _token, key = await issue_guest(fake_redis)

    results = await asyncio.gather(*(claim_trial(fake_redis, key, f"run-{i}") for i in range(10)))

    winners = [i for i, holder in enumerate(results) if holder is None]
    assert len(winners) == 1
    assert await trial_run_id(fake_redis, key) == f"run-{winners[0]}"
    # Every loser is told which run holds the trial.
    assert {holder for holder in results if holder is not None} == {f"run-{winners[0]}"}


async def test_release_only_frees_the_claim_it_owns(fake_redis) -> None:  # type: ignore[no-untyped-def]
    _token, key = await issue_guest(fake_redis)
    assert await claim_trial(fake_redis, key, "run-a") is None

    await release_trial(fake_redis, key, "run-b")  # stale / someone else's — no-op
    assert await trial_run_id(fake_redis, key) == "run-a"

    await release_trial(fake_redis, key, "run-a")
    assert await trial_run_id(fake_redis, key) is None
    assert await claim_trial(fake_redis, key, "run-c") is None  # available again


async def test_trials_are_per_guest_not_shared(fake_redis) -> None:  # type: ignore[no-untyped-def]
    _t1, first = await issue_guest(fake_redis)
    _t2, second = await issue_guest(fake_redis)

    assert await claim_trial(fake_redis, first, "run-1") is None
    assert await claim_trial(fake_redis, second, "run-2") is None
