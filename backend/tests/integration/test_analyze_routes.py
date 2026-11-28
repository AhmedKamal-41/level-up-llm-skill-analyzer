"""Route tests for POST /analyze and GET /runs/{id} — signed-in AND guest.

The signed-in tests need Postgres (real Resume/Run rows) and skip without it. The guest
tests need no database: guests have no DB rows. Redis is faked (one concurrency test
also runs against a real Redis when reachable) and the Arq enqueue is a fake pool that
records the job. OpenAI/the worker are never touched — /analyze only creates the run
record and enqueues.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator

import fakeredis.aioredis
import pytest
import redis.asyncio as redis
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import NullPool, delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.guest import GUEST_COOKIE_NAME, TRIAL_USED_MESSAGE, guest_key_for, trial_run_id
from app.auth.sessions import create_session
from app.config import get_settings
from app.deps import get_db, get_redis
from app.guest_runs import (
    mark_guest_failed,
    read_guest_run,
    save_guest_plan,
)
from app.main import create_app
from app.models import Run, User
from app.workers.queue import get_arq_pool

PDF = ("resume.pdf", b"%PDF-1.4 fictional resume", "application/pdf")
GUEST_PLAN = {
    "id": str(uuid.uuid4()),
    "jd_text": "jd",
    "created_at": "2026-07-07",
    "fit_score": 42,
    "matched_skills": [{"id": "python", "display_name": "Python", "category": "language"}],
    "missing_skills": [],
    "courses": [],
    "project_one_md": "p1",
    "project_two_md": "p2",
}

SUB_PREFIX = "analyze-test-"


def app_with_overrides(maker, fake_redis, pool):  # type: ignore[no-untyped-def]
    app = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_arq_pool] = lambda: pool
    return app


class FakeArqPool:
    def __init__(self) -> None:
        self.jobs: list[tuple] = []

    async def enqueue_job(self, name: str, *args: object) -> None:
        await asyncio.sleep(0)  # yield, so concurrent requests genuinely interleave
        self.jobs.append((name, args))


class FailingArqPool:
    async def enqueue_job(self, name: str, *args: object) -> None:
        raise ConnectionError("queue unavailable")


async def override_get_db_noop() -> AsyncIterator[None]:
    yield None  # guests never touch the DB


def guest_app(fake_redis, pool) -> FastAPI:  # type: ignore[no-untyped-def]
    """The app with no database — enough for every guest path."""
    app = create_app()
    app.dependency_overrides[get_db] = override_get_db_noop
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_arq_pool] = lambda: pool
    return app


def browser(app: FastAPI) -> AsyncClient:
    """A fresh 'browser': its own cookie jar, no session, no guest identity yet."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def continue_as_guest(client: AsyncClient) -> str:
    """Click 'Continue as guest' (POST /guest/session); return the guest key."""
    response = await client.post("/guest/session")
    assert response.status_code == 200
    return guest_key_for(client.cookies[GUEST_COOKIE_NAME])


async def submit(client: AsyncClient, jd_text: str = "Python and Docker role", resume=PDF):  # type: ignore[no-untyped-def]
    return await client.post("/analyze", data={"jd_text": jd_text}, files={"resume": resume})


@pytest.fixture
async def sessionmaker_() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    try:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable, skipping analyze test: {exc}")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    async with maker() as session:
        await session.execute(delete(User).where(User.google_sub.startswith(SUB_PREFIX)))
        await session.commit()
    await engine.dispose()


@pytest.fixture
def fake_redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


async def make_user(session: AsyncSession, suffix: str) -> User:
    user = User(google_sub=SUB_PREFIX + suffix, email=f"{suffix}@example.com")
    session.add(user)
    await session.commit()
    return user


async def signed_in_client(maker, fake_redis, user, pool) -> AsyncClient:  # type: ignore[no-untyped-def]
    app = app_with_overrides(maker, fake_redis, pool)
    session_id = await create_session(fake_redis, user.id, get_settings().session_ttl_seconds)
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    client.cookies.set(get_settings().session_cookie_name, session_id)
    return client


def guest_client(maker, fake_redis, pool) -> AsyncClient:  # type: ignore[no-untyped-def]
    """An httpx client with NO session cookie — i.e. a guest."""
    app = app_with_overrides(maker, fake_redis, pool)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_analyze_creates_a_run_and_enqueues(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        user = await make_user(session, "enqueue")
    pool = FakeArqPool()

    async with await signed_in_client(sessionmaker_, fake_redis, user, pool) as client:
        response = await client.post(
            "/analyze",
            data={"jd_text": "Python and Docker role"},
            files={"resume": ("resume.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )

    assert response.status_code == 202
    run_id = response.json()["run_id"]

    # A queued Run row exists for this user.
    async with sessionmaker_() as session:
        run = await session.get(Run, uuid.UUID(run_id))
        assert run is not None
        assert run.user_id == user.id
        assert run.status == "queued"

    # The pipeline job was enqueued with the run id.
    assert len(pool.jobs) == 1
    name, args = pool.jobs[0]
    assert name == "run_pipeline_one"
    assert args[0] == run_id


async def test_get_run_returns_status_and_ui_stage(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        user = await make_user(session, "poll")
        run = Run(user_id=user.id, status="running", current_stage=4)  # gap analysis
        session.add(run)
        await session.commit()
        run_id = run.id

    async with await signed_in_client(sessionmaker_, fake_redis, user, FakeArqPool()) as client:
        response = await client.get(f"/runs/{run_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "running"
    assert body["current_stage"] == 4
    assert body["ui_stage"] == 3  # step 4 -> "Finding the gap" (index 3)


async def test_get_run_is_scoped_to_the_owner(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        owner = await make_user(session, "owner")
        other = await make_user(session, "other")
        run = Run(user_id=owner.id, status="queued")
        session.add(run)
        await session.commit()
        run_id = run.id

    # `other` must not see `owner`'s run — 404, not 403.
    async with await signed_in_client(sessionmaker_, fake_redis, other, FakeArqPool()) as client:
        response = await client.get(f"/runs/{run_id}")

    assert response.status_code == 404


async def test_signed_in_invalid_upload_is_rejected_before_a_run_row(
    sessionmaker_, fake_redis
) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        user = await make_user(session, "invalid")
    pool = FakeArqPool()

    async with await signed_in_client(sessionmaker_, fake_redis, user, pool) as client:
        response = await submit(client, resume=("notes.txt", b"plain text", "text/plain"))

    assert response.status_code == 422
    assert pool.jobs == []
    assert await fake_redis.get(f"rl:user:{user.id}") is None  # daily limit not spent


async def test_signed_in_user_is_not_bound_by_a_used_guest_trial(sessionmaker_, fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with sessionmaker_() as session:
        user = await make_user(session, "after-guest")
    pool = FakeArqPool()

    async with await signed_in_client(sessionmaker_, fake_redis, user, pool) as client:
        await continue_as_guest(client)
        # Spend the guest trial by hand, then sign-in runs are still allowed.
        await fake_redis.set(f"guest:trial:{guest_key_for(client.cookies[GUEST_COOKIE_NAME])}", "x")
        first = await submit(client)
        second = await submit(client)

    assert first.status_code == 202 and second.status_code == 202
    assert len(pool.jobs) == 2


# --- Guests: one free analysis per recognized guest browser -------------------


async def test_choosing_guest_mode_does_not_spend_the_trial(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        before = await client.get("/guest/session")
        assert before.json() == {"established": False, "trial_available": True, "run_id": None}

        await continue_as_guest(client)
        token = client.cookies[GUEST_COOKIE_NAME]
        again = await client.post("/guest/session")  # e.g. a second click

    assert again.json() == {"established": True, "trial_available": True, "run_id": None}
    assert GUEST_COOKIE_NAME not in again.cookies  # identity kept, not re-minted
    assert client.cookies[GUEST_COOKIE_NAME] == token
    assert pool.jobs == []


async def test_guest_cookie_is_httponly(fake_redis) -> None:  # type: ignore[no-untyped-def]
    async with browser(guest_app(fake_redis, FakeArqPool())) as client:
        response = await client.post("/guest/session")
    set_cookie = response.headers["set-cookie"].lower()
    assert set_cookie.startswith(f"{GUEST_COOKIE_NAME}=") and "httponly" in set_cookie


async def test_guest_must_choose_before_submitting(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        response = await submit(client)  # no gid cookie
        forged = browser(guest_app(fake_redis, pool))
        forged.cookies.set(GUEST_COOKIE_NAME, "self-minted")
        forged_response = await submit(forged)
        await forged.aclose()

    assert response.status_code == 401
    assert response.json()["error"] == "guest_session_required"
    assert forged_response.status_code == 401  # identities are server-issued only
    assert pool.jobs == []


async def test_guest_run_is_created_bound_to_its_browser(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        guest_key = await continue_as_guest(client)
        response = await submit(client)

    assert response.status_code == 202
    run_id = response.json()["run_id"]
    record = await read_guest_run(fake_redis, uuid.UUID(run_id))
    assert record is not None
    assert record["status"] == "queued"
    assert record["owner"] == guest_key
    # Enqueued with is_guest=True (the 5th positional arg).
    name, args = pool.jobs[0]
    assert name == "run_pipeline_one"
    assert args[0] == run_id
    assert args[4] is True


async def test_second_guest_submission_is_blocked_with_sign_in_message(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        await continue_as_guest(client)
        first = await submit(client)
        second = await submit(client)
        status = await client.get("/guest/session")

    assert first.status_code == 202
    assert second.status_code == 403
    assert second.json()["error"] == "guest_trial_used"
    assert second.json()["detail"] == TRIAL_USED_MESSAGE
    assert second.json()["run_id"] == first.json()["run_id"]  # link back to their report
    assert len(pool.jobs) == 1
    assert status.json()["trial_available"] is False
    assert status.json()["run_id"] == first.json()["run_id"]


async def test_concurrent_guest_submissions_create_one_run(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    app = guest_app(fake_redis, pool)
    async with browser(app) as tab_one:
        await continue_as_guest(tab_one)
        # A second tab in the same browser shares the cookie jar.
        async with browser(app) as tab_two:
            tab_two.cookies.set(GUEST_COOKIE_NAME, tab_one.cookies[GUEST_COOKIE_NAME])
            responses = await asyncio.gather(
                submit(tab_one), submit(tab_one), submit(tab_two), submit(tab_two)
            )

    codes = sorted(r.status_code for r in responses)
    assert codes == [202, 403, 403, 403]
    assert len(pool.jobs) == 1
    assert len(await fake_redis.keys("guest_run:*")) == 1


async def test_concurrent_guest_submissions_create_one_run_on_real_redis() -> None:
    """Same race against a real Redis server (skips if none is reachable)."""
    client = redis.from_url(get_settings().redis_url, decode_responses=True)  # type: ignore[no-untyped-call]
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        pytest.skip(f"Redis not reachable: {exc}")

    pool = FakeArqPool()
    try:
        async with browser(guest_app(client, pool)) as tab:
            guest_key = await continue_as_guest(tab)
            responses = await asyncio.gather(*(submit(tab) for _ in range(8)))
            winners = [r for r in responses if r.status_code == 202]
            assert len(winners) == 1
            assert len(pool.jobs) == 1
            assert await trial_run_id(client, guest_key) == winners[0].json()["run_id"]
    finally:
        await client.delete(
            f"guest:id:{guest_key}", f"guest:trial:{guest_key}", *await client.keys("rl:guest*")
        )
        for _name, args in pool.jobs:
            await client.delete(f"guest_run:{args[0]}")
        await client.aclose()


async def test_invalid_input_does_not_spend_the_trial(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        await continue_as_guest(client)
        empty_jd = await submit(client, jd_text="   ")
        wrong_type = await submit(client, resume=("resume.pdf", b"not a pdf", "application/pdf"))
        too_big = await submit(
            client, resume=("r.pdf", b"%PDF-1.4" + b"0" * (5 * 1024 * 1024), "application/pdf")
        )
        valid = await submit(client)

    assert empty_jd.status_code == 422
    assert wrong_type.status_code == 422
    assert "PDF or DOCX" in wrong_type.json()["detail"]
    assert too_big.status_code == 422
    assert valid.status_code == 202  # the trial was still there
    assert len(pool.jobs) == 1


async def test_enqueue_failure_lets_the_guest_retry(fake_redis) -> None:  # type: ignore[no-untyped-def]
    holder: dict[str, object] = {"pool": FailingArqPool()}
    app = create_app()
    app.dependency_overrides[get_db] = override_get_db_noop
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_arq_pool] = lambda: holder["pool"]

    async with browser(app) as client:
        guest_key = await continue_as_guest(client)
        failed = await submit(client)
        assert failed.status_code == 503
        assert failed.json()["error"] == "enqueue_failed"
        assert await trial_run_id(fake_redis, guest_key) is None  # claim released
        assert await fake_redis.keys("guest_run:*") == []  # no orphan record

        holder["pool"] = working = FakeArqPool()
        retried = await submit(client)

    assert retried.status_code == 202
    assert len(working.jobs) == 1


async def test_guest_can_refresh_own_report_without_spending_another_run(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        await continue_as_guest(client)
        run_id = (await submit(client)).json()["run_id"]
        await save_guest_plan(fake_redis, uuid.UUID(run_id), GUEST_PLAN)

        first_view = await client.get(f"/runs/{run_id}")
        refreshed = await client.get(f"/runs/{run_id}")

    assert first_view.status_code == 200 and refreshed.status_code == 200
    body = refreshed.json()
    assert body["status"] == "completed"
    assert body["plan_id"] is None
    assert body["plan"]["fit_score"] == 42
    assert body["plan"]["matched_skills"][0]["id"] == "python"
    assert len(pool.jobs) == 1  # viewing never enqueues


async def test_another_browser_cannot_read_a_guest_report(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    app = guest_app(fake_redis, pool)
    async with browser(app) as owner:
        await continue_as_guest(owner)
        run_id = (await submit(owner)).json()["run_id"]
        await save_guest_plan(fake_redis, uuid.UUID(run_id), GUEST_PLAN)

    async with browser(app) as stranger:
        no_identity = await stranger.get(f"/runs/{run_id}")  # copied URL, fresh browser
        await continue_as_guest(stranger)
        other_guest = await stranger.get(f"/runs/{run_id}")

    assert no_identity.status_code == 404
    assert other_guest.status_code == 404


async def test_expired_report_is_gone_but_the_trial_stays_used(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        await continue_as_guest(client)
        run_id = (await submit(client)).json()["run_id"]
        await fake_redis.delete(f"guest_run:{run_id}")  # the 1-hour TTL lapsed

        expired = await client.get(f"/runs/{run_id}")
        status = await client.get("/guest/session")
        again = await submit(client)

    assert expired.status_code == 404
    assert status.json() == {"established": True, "trial_available": False, "run_id": None}
    assert again.status_code == 403
    assert again.json()["run_id"] is None  # nothing left to link to
    assert len(pool.jobs) == 1


async def test_failed_guest_run_gives_the_trial_back(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        guest_key = await continue_as_guest(client)
        run_id = (await submit(client)).json()["run_id"]
        await mark_guest_failed(fake_redis, uuid.UUID(run_id), "We couldn't read that PDF.")

        assert await trial_run_id(fake_redis, guest_key) is None
        failed_view = await client.get(f"/runs/{run_id}")
        retry = await submit(client)

    assert failed_view.json()["status"] == "failed"
    assert retry.status_code == 202


async def test_signing_out_does_not_reset_the_guest_trial(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        await continue_as_guest(client)
        assert (await submit(client)).status_code == 202
        logout = await client.post("/auth/google/logout")
        after = await submit(client)

    assert logout.status_code == 204
    assert GUEST_COOKIE_NAME in client.cookies  # logout leaves the guest identity alone
    assert after.status_code == 403


# --- Signed-in form with an expired session ----------------------------------


async def test_signed_in_mode_with_expired_session_never_spends_the_guest_trial(fake_redis) -> None:  # type: ignore[no-untyped-def]
    """Regression: the signed-in form must not fall through to the guest path.

    The browser holds a valid, unused guest cookie AND a sid whose server session has
    expired. Submitting from the signed-in form must 401 before any guest claim or run.
    """
    pool = FakeArqPool()
    async with browser(guest_app(fake_redis, pool)) as client:
        guest_key = await continue_as_guest(client)
        sid = await create_session(fake_redis, uuid.uuid4(), 60)
        client.cookies.set(get_settings().session_cookie_name, sid)
        await fake_redis.delete(f"session:{sid}")  # the session expired server-side

        response = await client.post(
            "/analyze",
            data={"jd_text": "Python and Docker role", "mode": "user"},
            files={"resume": PDF},
        )
        status = await client.get("/guest/session")

    assert response.status_code == 401
    assert response.json() == {
        "error": "session_expired",
        "detail": "Your session expired. Please sign in again.",
    }
    assert pool.jobs == []  # no run enqueued
    assert await fake_redis.keys("guest_run:*") == []  # no guest run record
    assert await trial_run_id(fake_redis, guest_key) is None  # allowance untouched
    assert status.json() == {"established": True, "trial_available": True, "run_id": None}
    assert await fake_redis.keys("rl:guest:*") == []  # per-IP guest cap not counted either


async def test_guest_mode_and_missing_mode_still_use_the_guest_path(fake_redis) -> None:  # type: ignore[no-untyped-def]
    pool = FakeArqPool()
    app = guest_app(fake_redis, pool)
    async with browser(app) as explicit:
        await continue_as_guest(explicit)
        guest_mode = await explicit.post(
            "/analyze", data={"jd_text": "role", "mode": "guest"}, files={"resume": PDF}
        )
    async with browser(app) as legacy:
        await continue_as_guest(legacy)
        no_mode = await submit(legacy)  # older clients send no mode

    assert guest_mode.status_code == 202
    assert no_mode.status_code == 202
    assert len(pool.jobs) == 2
