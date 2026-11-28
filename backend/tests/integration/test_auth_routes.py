"""Route tests for the auth flow, with Google fully mocked (no live Google/JWKS).

Split by what they need:
  - login redirect + unauthenticated /me need neither Postgres nor Redis and run
    everywhere (fakeredis stands in for the client).
  - the full callback -> /me -> logout flow needs Postgres (it upserts a real user),
    so it skips cleanly when the database isn't reachable, like the schema test.

The provider-boundary test mocks Google at the HTTP layer only (OIDC discovery, token
endpoint, JWKS) and runs everything on our side for real: the app's own Authlib
registration, state/nonce/PKCE in the transaction cookie, ID-token signature + claims
validation, user upsert, the Redis session, and the sid/csrf cookies.
"""

import time
import uuid
from collections.abc import AsyncIterator, Iterator
from urllib.parse import parse_qs, urlparse

import fakeredis.aioredis
import httpx
import pytest
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from sqlalchemy import NullPool, delete, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth import google
from app.auth.google import GoogleClaims
from app.config import get_settings
from app.deps import get_db, get_redis
from app.main import create_app
from app.models import User

TEST_SUB = "test-google-sub-auth-routes"
PROVIDER_SUB = "test-google-sub-provider-boundary"
PROD_CALLBACK = "https://skillbridge.cv/api/auth/google/callback"


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def fake_redis() -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def client_for(app: FastAPI) -> AsyncClient:
    """An httpx client that talks to the ASGI app and does not auto-follow redirects."""
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", follow_redirects=False
    )


async def test_login_redirects_to_google_with_pkce(app: FastAPI, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Register Google with explicit endpoints so Authlib needs no network discovery,
    # but keep the real PKCE machinery so we can assert the challenge is sent.
    oauth = OAuth()
    oauth.register(
        name="google",
        client_id="test-client-id",
        client_secret="test-secret",
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        access_token_url="https://oauth2.googleapis.com/token",
        client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
    )
    monkeypatch.setattr(google, "get_oauth", lambda: oauth)
    csrf_redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: csrf_redis

    async with client_for(app) as http:
        response = await http.get("/auth/google/login")

    assert response.status_code in (302, 307)
    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth")
    assert "code_challenge=" in location
    assert "code_challenge_method=S256" in location
    assert "client_id=test-client-id" in location


async def test_me_without_a_session_is_401(app: FastAPI, fake_redis) -> None:  # type: ignore[no-untyped-def]
    app.dependency_overrides[get_redis] = lambda: fake_redis

    async with client_for(app) as http:
        response = await http.get("/me")

    assert response.status_code == 401


# --- Full flow (needs Postgres) ---------------------------------------------


@pytest.fixture
async def db_sessionmaker() -> AsyncIterator[async_sessionmaker]:
    """A NullPool session factory, or skip if Postgres isn't reachable."""
    try:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # missing config or unreachable DB — not a failure
        pytest.skip(f"Postgres not reachable, skipping auth flow test: {exc}")

    yield async_sessionmaker(engine, expire_on_commit=False)

    # Clean up the user this test created, then drop the engine.
    async with async_sessionmaker(engine)() as session:
        await session.execute(delete(User).where(User.google_sub.in_([TEST_SUB, PROVIDER_SUB])))
        await session.commit()
    await engine.dispose()


async def test_callback_creates_session_then_me_then_logout(
    app: FastAPI,
    fake_redis,  # type: ignore[no-untyped-def]
    db_sessionmaker: async_sessionmaker,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    async def fake_claims(_request: object) -> GoogleClaims:
        return GoogleClaims(
            google_sub=TEST_SUB,
            email="grad@example.com",
            name="New Grad",
            avatar_url="https://example.com/avatar.png",
        )

    monkeypatch.setattr(google, "fetch_verified_claims", fake_claims)

    async def override_get_db() -> AsyncIterator[object]:
        async with db_sessionmaker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    async with client_for(app) as http:
        # Callback: upserts the user, creates a session, sets the sid cookie.
        callback = await http.get("/auth/google/callback")
        assert callback.status_code == 303
        assert callback.headers["location"] == "/analyze"
        settings = get_settings()
        assert settings.session_cookie_name in callback.cookies

        # The user was persisted.
        async with db_sessionmaker() as session:
            user = await session.scalar(select(User).where(User.google_sub == TEST_SUB))
            assert user is not None
            assert user.email == "grad@example.com"

        # /me returns the signed-in user (cookie carried by the client jar).
        me = await http.get("/me")
        assert me.status_code == 200
        body = me.json()
        assert body["email"] == "grad@example.com"
        assert body["name"] == "New Grad"
        assert body["avatar_url"] == "https://example.com/avatar.png"
        assert body["id"] == str(user.id)

        # Logout revokes the session and clears the cookie -> /me is 401 again.
        logout = await http.post("/auth/google/logout")
        assert logout.status_code == 204

        after = await http.get("/me")
        assert after.status_code == 401


# --- Google mocked at the provider (HTTP) boundary ---------------------------


class FakeGoogle:
    """Serves Google's OIDC discovery, token and JWKS endpoints from memory."""

    ISSUER = "https://accounts.google.com"

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.key = RSAKey.generate_key(2048, parameters={"kid": "test-kid", "use": "sig"})
        self.nonce: str | None = None
        self.token_requests: list[dict[str, list[str]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == google.GOOGLE_DISCOVERY_URL:
            return httpx.Response(
                200,
                json={
                    "issuer": self.ISSUER,
                    "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
                    "token_endpoint": "https://oauth2.googleapis.com/token",
                    "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
                    "id_token_signing_alg_values_supported": ["RS256"],
                },
            )
        if url == "https://www.googleapis.com/oauth2/v3/certs":
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        if url == "https://oauth2.googleapis.com/token":
            form = parse_qs(request.content.decode())
            self.token_requests.append(form)
            now = int(time.time())
            id_token = jwt.encode(
                {"alg": "RS256", "kid": "test-kid"},
                {
                    "iss": self.ISSUER,
                    "aud": self.client_id,
                    "sub": PROVIDER_SUB,
                    "email": "provider@example.com",
                    "email_verified": True,
                    "name": "Provider Test",
                    "picture": "https://example.com/p.png",
                    "nonce": self.nonce,
                    "iat": now,
                    "exp": now + 600,
                },
                self.key,
            )
            return httpx.Response(
                200,
                json={
                    "access_token": "fake-access",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "id_token": id_token,
                },
            )
        return httpx.Response(404)


@pytest.fixture
def prod_callback_settings(monkeypatch) -> Iterator[None]:  # type: ignore[no-untyped-def]
    """Run with the production callback URI, rebuilding the cached settings/registry."""
    monkeypatch.setenv("OAUTH_REDIRECT_URI", PROD_CALLBACK)
    get_settings.cache_clear()
    google.get_oauth.cache_clear()
    yield
    get_settings.cache_clear()
    google.get_oauth.cache_clear()


@pytest.fixture
def fake_google(prod_callback_settings) -> FakeGoogle:  # type: ignore[no-untyped-def]
    """The app's REAL Google registration, with only its HTTP transport swapped."""
    provider = FakeGoogle(get_settings().google_client_id)
    google.get_oauth().google.client_kwargs["transport"] = httpx.MockTransport(provider.handler)
    return provider


async def test_login_sends_the_exact_https_callback(app: FastAPI, fake_redis, fake_google) -> None:  # type: ignore[no-untyped-def]
    app.dependency_overrides[get_redis] = lambda: fake_redis

    async with client_for(app) as http:
        response = await http.get("/auth/google/login")

    location = urlparse(response.headers["location"])
    params = parse_qs(location.query)
    assert f"{location.scheme}://{location.netloc}{location.path}" == (
        "https://accounts.google.com/o/oauth2/v2/auth"
    )
    assert params["redirect_uri"] == [PROD_CALLBACK]
    assert params["code_challenge_method"] == ["S256"]
    assert params["scope"] == ["openid email profile"]
    assert params["state"] and params["nonce"]


async def test_provider_boundary_sign_in_session_and_logout(
    app: FastAPI,
    fake_redis,  # type: ignore[no-untyped-def]
    fake_google: FakeGoogle,
    db_sessionmaker: async_sessionmaker,
) -> None:
    async def override_get_db() -> AsyncIterator[object]:
        async with db_sessionmaker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    settings = get_settings()

    async with client_for(app) as http:
        assert (await http.get("/me")).status_code == 401  # fresh browser

        login = await http.get("/auth/google/login")
        params = parse_qs(urlparse(login.headers["location"]).query)
        fake_google.nonce = params["nonce"][0]

        # Google sends the browser back with a code and the same state.
        callback = await http.get(
            "/auth/google/callback", params={"code": "auth-code", "state": params["state"][0]}
        )
        assert callback.status_code == 303
        assert callback.headers["location"] == "/analyze"
        sid = callback.cookies[settings.session_cookie_name]
        set_cookies = callback.headers.get_list("set-cookie")
        assert any(
            c.startswith(f"{settings.session_cookie_name}=") and "HttpOnly" in c
            for c in set_cookies
        )
        assert any(c.startswith("csrf_token=") for c in set_cookies)

        # The token exchange carried PKCE and the exact callback URI.
        (token_form,) = fake_google.token_requests
        assert token_form["code"] == ["auth-code"]
        assert token_form["redirect_uri"] == [PROD_CALLBACK]
        assert token_form["code_verifier"]

        me = await http.get("/me")
        assert me.status_code == 200
        assert me.json()["email"] == "provider@example.com"
        assert me.headers["cache-control"] == "no-store"
        assert (await http.get("/me")).status_code == 200  # a refresh keeps the session
        assert (await http.get("/plans")).status_code == 200

        logout = await http.post("/auth/google/logout")
        assert logout.status_code == 204
        assert (await http.get("/me")).status_code == 401
        assert (await http.get("/plans")).status_code == 401
        assert (await http.get(f"/plans/{uuid.uuid4()}")).status_code == 401

    # Replaying the old sid (e.g. a stale cookie) is useless: the session was revoked.
    async with client_for(app) as replay:
        replay.cookies.set(settings.session_cookie_name, sid)
        assert (await replay.get("/me")).status_code == 401
        assert (await replay.get("/plans")).status_code == 401


async def test_callback_with_a_forged_state_does_not_sign_in(
    app: FastAPI,
    fake_redis,  # type: ignore[no-untyped-def]
    fake_google: FakeGoogle,
) -> None:
    app.dependency_overrides[get_redis] = lambda: fake_redis

    async with client_for(app) as http:
        await http.get("/auth/google/login")
        rejected = await http.get("/auth/google/callback", params={"code": "c", "state": "forged"})
        assert rejected.status_code == 303
        assert rejected.headers["location"] == "/signin?error=google"
        assert get_settings().session_cookie_name not in rejected.cookies
        assert (await http.get("/me")).status_code == 401
    assert fake_google.token_requests == []  # never even exchanged the code


async def test_callback_with_an_invalid_id_token_does_not_sign_in(
    app: FastAPI,
    fake_redis,  # type: ignore[no-untyped-def]
    fake_google: FakeGoogle,
) -> None:
    app.dependency_overrides[get_redis] = lambda: fake_redis

    async with client_for(app) as http:
        login = await http.get("/auth/google/login")
        state = parse_qs(urlparse(login.headers["location"]).query)["state"][0]
        fake_google.nonce = "replayed-nonce"  # ID token doesn't match this transaction
        rejected = await http.get("/auth/google/callback", params={"code": "c", "state": state})
        assert rejected.status_code == 303
        assert rejected.headers["location"] == "/signin?error=google"
        assert (await http.get("/me")).status_code == 401
