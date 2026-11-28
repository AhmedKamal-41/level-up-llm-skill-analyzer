"""Guest session routes — HTTP only. Identity + allowance logic is in app/auth/guest.py.

POST /guest/session is what "Continue as guest" calls: it establishes the guest
browser's identity (sets the HttpOnly `gid` cookie) or re-confirms an existing one. It
never spends the free analysis — only a valid POST /analyze does.

GET /guest/session reports the same status without minting anything, so the analyze
page can tell a returning guest (show the form) from a first-time visitor (show the
choice between guest and Google sign-in).
"""

import uuid

import redis.asyncio as redis
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.auth.guest import issue_guest, resolve_guest, set_guest_cookie, trial_run_id
from app.common.rate_limit import GUEST_IDENTITY_LIMIT, enforce, hashed_ip
from app.deps import get_redis
from app.guest_runs import read_owned_guest_run

router = APIRouter(tags=["guest"])


class GuestSessionResponse(BaseModel):
    established: bool
    trial_available: bool
    # The guest's report, while it is still within its 1-hour lifetime.
    run_id: uuid.UUID | None = None


@router.get("/guest/session", response_model=GuestSessionResponse)
async def get_guest_session(
    request: Request, response: Response, client: redis.Redis = Depends(get_redis)
) -> GuestSessionResponse:
    response.headers["Cache-Control"] = "no-store"
    guest_key = await resolve_guest(client, request)
    if guest_key is None:
        return GuestSessionResponse(established=False, trial_available=True)
    return await _status(client, guest_key)


@router.post("/guest/session", response_model=GuestSessionResponse)
async def establish_guest_session(
    request: Request, response: Response, client: redis.Redis = Depends(get_redis)
) -> GuestSessionResponse:
    response.headers["Cache-Control"] = "no-store"
    guest_key = await resolve_guest(client, request)
    if guest_key is None:
        await enforce(client, f"rl:guest_id:{hashed_ip(request)}", GUEST_IDENTITY_LIMIT)
        token, guest_key = await issue_guest(client)
        set_guest_cookie(response, token)
    return await _status(client, guest_key)


async def _status(client: redis.Redis, guest_key: str) -> GuestSessionResponse:
    used_by = await trial_run_id(client, guest_key)
    if used_by is None:
        return GuestSessionResponse(established=True, trial_available=True)
    alive: uuid.UUID | None = None
    try:
        candidate = uuid.UUID(used_by)
        if await read_owned_guest_run(client, candidate, guest_key) is not None:
            alive = candidate
    except ValueError:
        pass
    return GuestSessionResponse(established=True, trial_available=False, run_id=alive)
