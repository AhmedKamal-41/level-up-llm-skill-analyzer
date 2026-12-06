"""Auth routes — HTTP only. All OAuth and session logic lives in app/auth/.

Flow: /auth/google/login sends the user to Google; /auth/google/callback brings
them back with a code, which we exchange for verified claims, upsert into a user,
and turn into a Redis-backed session carried by an HttpOnly cookie.
"""

import logging

import redis.asyncio as redis
from authlib.integrations.base_client.errors import OAuthError
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import google
from app.auth.sessions import create_session, revoke_session
from app.common.csrf import clear_csrf_cookie, require_csrf, set_csrf_cookie
from app.common.rate_limit import limit_auth_endpoints
from app.config import get_settings
from app.deps import get_current_user, get_db, get_redis
from app.models import User
from app.schemas.auth import MeResponse, TargetExperienceRequest

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

# Where the user lands after a successful sign-in.
POST_LOGIN_REDIRECT = "/analyze"
# Where a failed/cancelled sign-in lands (the page shows a "try again" message).
FAILED_LOGIN_REDIRECT = "/signin?error=google"


@router.get("/auth/google/login", dependencies=[Depends(limit_auth_endpoints)])
async def google_login(request: Request) -> RedirectResponse:
    return await google.build_login_redirect(request)


@router.get("/auth/google/callback", dependencies=[Depends(limit_auth_endpoints)])
async def google_callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
    client: redis.Redis = Depends(get_redis),
) -> RedirectResponse:
    try:
        claims = await google.fetch_verified_claims(request)
    except (OAuthError, JoseError, KeyError):
        # Cancelled consent, a forged/stale state, or an ID token that failed
        # validation. No session is created.
        logger.warning("google sign-in callback rejected", exc_info=True)
        return RedirectResponse(FAILED_LOGIN_REDIRECT, status_code=status.HTTP_303_SEE_OTHER)
    user = await google.upsert_user(db, claims)

    settings = get_settings()
    session_id = await create_session(client, user.id, settings.session_ttl_seconds)

    response = RedirectResponse(POST_LOGIN_REDIRECT, status_code=status.HTTP_303_SEE_OTHER)
    _set_session_cookie(response, session_id)
    set_csrf_cookie(response)  # readable token for double-submit on authed writes
    return response


@router.post("/auth/google/logout")
async def google_logout(
    request: Request,
    client: redis.Redis = Depends(get_redis),
) -> Response:
    session_id = request.cookies.get(get_settings().session_cookie_name)
    if session_id:
        await revoke_session(client, session_id)

    # The guest `gid` cookie is deliberately left alone — signing out must not hand
    # back a free analysis.
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_session_cookie(response)
    clear_csrf_cookie(response)
    return response


@router.get("/me", response_model=MeResponse)
async def me(response: Response, user: User = Depends(get_current_user)) -> User:
    # Identity must never be served from a cache (e.g. after sign-out, or via Back).
    response.headers["Cache-Control"] = "no-store"
    return user


@router.patch(
    "/me/target-experience", response_model=MeResponse, dependencies=[Depends(require_csrf)]
)
async def set_target_experience(
    payload: TargetExperienceRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    user.target_experience = payload.target_experience
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return user


def _set_session_cookie(response: Response, session_id: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def _clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
