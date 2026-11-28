"""Analyze routes — trigger a run and poll it. HTTP only.

POST /analyze starts an analysis; GET /runs/{id} polls it. Both serve signed-in users
AND guests. A signed-in run gets Resume + Run rows in Postgres and (eventually) a Plan;
a guest run has NO DB rows — it lives only in a Redis record with a 1-hour TTL, and its
plan comes back inline from GET /runs (design §10, F3).

Guests get ONE free analysis per recognized guest browser (app/auth/guest.py). The
guest identity must already exist (POST /guest/session) — submitting never mints one,
so two tabs / a double-click share the same identity and race for the same claim.
Order matters for "invalid input never spends the trial": the upload is validated
first, the claim is taken second, and the claim is released if the run can't start.

The form also says which mode the user submitted from (`mode` = "user" | "guest").
A submission from the signed-in form whose session has expired is refused with 401
before anything else — it must never silently fall through to the guest path and
spend that browser's free analysis. Without `mode`, the session alone decides.
"""

import hashlib
import importlib
import logging
import uuid
from typing import Literal

import redis.asyncio as redis
from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guest import TRIAL_USED_MESSAGE, claim_trial, release_trial, resolve_guest
from app.common.errors import PipelineStepError
from app.common.rate_limit import (
    GUEST_ANALYZE_LIMIT,
    USER_ANALYZE_LIMIT,
    RateLimitExceeded,
    enforce,
    hashed_ip,
)
from app.deps import get_current_user_optional, get_db, get_redis
from app.guest_runs import create_guest_run, delete_guest_run, read_owned_guest_run
from app.models import Plan, Resume, Run, User
from app.schemas.analyze import AnalyzeResponse, RunStatusResponse
from app.workers.queue import get_arq_pool

logger = logging.getLogger(__name__)

router = APIRouter(tags=["analyze"])

# Step directories start with a digit, so load step 01's validator by name.
_ingest = importlib.import_module("app.pipeline_one.01_ingest.logic")

EMPTY_JD = "Please paste the job description."
SESSION_EXPIRED = "Your session expired. Please sign in again."
ENQUEUE_FAILED = "We couldn't start your analysis. Please try again."


@router.post("/analyze", response_model=AnalyzeResponse, status_code=status.HTTP_202_ACCEPTED)
async def analyze(
    request: Request,
    jd_text: str = Form(""),
    resume: UploadFile = File(...),
    mode: Literal["user", "guest"] | None = Form(None),
    user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
    client: redis.Redis = Depends(get_redis),
    queue: ArqRedis = Depends(get_arq_pool),
) -> AnalyzeResponse | Response:
    if mode == "user" and user is None:
        # Signed-in form, but no valid session: never fall back to the guest path.
        return _error(status.HTTP_401_UNAUTHORIZED, "session_expired", SESSION_EXPIRED)

    file_bytes = await resume.read()
    _validate_input(jd_text, file_bytes)  # 422 before anything is spent

    if user is None:
        return await _start_guest_run(request, client, queue, file_bytes, jd_text, resume.filename)

    # Signed-in: 20 per day per user (§11), then Resume + Run rows. The .txt key is
    # content-addressed, so we know it now even though step 02 writes the object later.
    await enforce(client, f"rl:user:{user.id}", USER_ANALYZE_LIMIT)
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    resume_row = Resume(
        user_id=user.id,
        r2_key_text=f"resumes/{file_hash}.txt",
        file_hash=file_hash,
        filename=resume.filename,
    )
    db.add(resume_row)
    await db.flush()
    run = Run(user_id=user.id, resume_id=resume_row.id, status="queued")
    db.add(run)
    await db.commit()

    await queue.enqueue_job("run_pipeline_one", str(run.id), file_bytes, jd_text, resume.filename)
    return AnalyzeResponse(run_id=run.id)


async def _start_guest_run(
    request: Request,
    client: redis.Redis,
    queue: ArqRedis,
    file_bytes: bytes,
    jd_text: str,
    filename: str | None,
) -> AnalyzeResponse | Response:
    guest_key = await resolve_guest(client, request)
    if guest_key is None:
        # No recognized guest browser — the frontend establishes one and retries.
        return _error(
            status.HTTP_401_UNAUTHORIZED,
            "guest_session_required",
            "Choose “Continue as guest” or sign in to run an analysis.",
        )

    run_id = uuid.uuid4()
    holder = await claim_trial(client, guest_key, str(run_id))
    if holder is not None:
        existing = await _alive_run_id(client, holder, guest_key)
        return _error(
            status.HTTP_403_FORBIDDEN, "guest_trial_used", TRIAL_USED_MESSAGE, run_id=existing
        )

    try:
        # Separate per-IP abuse cap, counted only for a guest who still has a trial.
        await enforce(client, f"rl:guest:{hashed_ip(request)}", GUEST_ANALYZE_LIMIT)
        await create_guest_run(client, run_id, jd_text, owner=guest_key)
        await queue.enqueue_job(
            "run_pipeline_one", str(run_id), file_bytes, jd_text, filename, True
        )
    except RateLimitExceeded:
        await _undo_guest_run(client, guest_key, run_id)
        raise  # → 429, and the trial is still theirs for later
    except Exception:
        logger.exception("guest analysis could not be enqueued")
        await _undo_guest_run(client, guest_key, run_id)
        return _error(status.HTTP_503_SERVICE_UNAVAILABLE, "enqueue_failed", ENQUEUE_FAILED)
    return AnalyzeResponse(run_id=run_id)


async def _undo_guest_run(client: redis.Redis, guest_key: str, run_id: uuid.UUID) -> None:
    await delete_guest_run(client, run_id)
    await release_trial(client, guest_key, str(run_id))


async def _alive_run_id(client: redis.Redis, run_id: str, guest_key: str) -> str | None:
    """`run_id` if that guest report still exists (so the UI can link it), else None."""
    try:
        record = await read_owned_guest_run(client, uuid.UUID(run_id), guest_key)
    except ValueError:
        return None
    return run_id if record is not None else None


def _validate_input(jd_text: str, file_bytes: bytes) -> None:
    if not jd_text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=EMPTY_JD)
    try:
        _ingest.validate_upload(file_bytes)
    except PipelineStepError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message) from exc


def _error(status_code: int, error: str, detail: str, **extra: object) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": error, "detail": detail, **extra}
    )


@router.get("/runs/{run_id}", response_model=RunStatusResponse)
async def get_run(
    run_id: uuid.UUID,
    request: Request,
    user: User | None = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
    client: redis.Redis = Depends(get_redis),
) -> RunStatusResponse:
    # A signed-in user's own run lives in Postgres.
    if user is not None:
        run = await db.get(Run, run_id)
        if run is not None and run.user_id == user.id:
            plan_id = None
            if run.status == "completed":
                plan_id = await db.scalar(select(Plan.id).where(Plan.run_id == run.id))
            return RunStatusResponse.from_run(run, plan_id=plan_id)

    # Otherwise it may be a guest run in Redis — readable only by the browser that
    # started it. Expired, unknown, and someone-else's all look the same: 404.
    guest_key = await resolve_guest(client, request)
    record = await read_owned_guest_run(client, run_id, guest_key)
    if record is not None:
        return RunStatusResponse.from_guest(run_id, record)

    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Run not found")
