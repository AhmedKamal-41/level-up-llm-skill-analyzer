"""Recent Greenhouse postings matching the signed-in user's target experience."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Numeric, and_, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_current_user, get_db
from app.models import JobPosting, JobSkill, User, UserSkill
from app.nlp.job_skills import teachable_skill_ids
from app.schemas.jobs import JobMatch, skill_refs

router = APIRouter(tags=["jobs"])

RECENT_DAYS = 21


@router.get("/jobs", response_model=list[JobMatch])
async def list_jobs(
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: Literal["match", "newest"] = "match",
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[JobMatch]:
    if user.target_experience is None:
        return []

    # One row per teachable job skill, joined to the user's active ownership (if any).
    # Keep postings with zero matches. Score and chips use the same database snapshot.
    owned = UserSkill.skill_id.is_not(None)
    overlap = func.count(UserSkill.skill_id)
    matched = func.array_agg(JobSkill.skill_id).filter(owned)
    missing = func.array_agg(JobSkill.skill_id).filter(JobSkill.skill_id.is_not(None), ~owned)
    statement = (
        select(JobPosting, overlap, matched, missing)
        .select_from(JobPosting)
        .outerjoin(
            JobSkill,
            and_(JobSkill.job_id == JobPosting.id, JobSkill.skill_id.in_(teachable_skill_ids())),
        )
        .outerjoin(
            UserSkill,
            and_(
                UserSkill.skill_id == JobSkill.skill_id,
                UserSkill.user_id == user.id,
                UserSkill.source != "removed",
            ),
        )
        .where(
            JobPosting.posted_at > datetime.now(UTC) - timedelta(days=RECENT_DAYS),
            JobPosting.experience_level == user.target_experience,
        )
        .group_by(JobPosting.id)
    )
    if sort == "match":
        # Divide by teachable skills on this posting. A posting with no such skills scores zero.
        total = func.count(JobSkill.skill_id)
        coverage = func.coalesce(cast(overlap, Numeric) / func.nullif(total, 0), 0)
        statement = statement.order_by(coverage.desc(), overlap.desc())
    # Opened date first when known. Undated rows follow in source-update order.
    statement = (
        statement.order_by(
            JobPosting.first_published_at.desc().nulls_last(),
            JobPosting.posted_at.desc(),
            JobPosting.id,
        )
        .limit(limit)
        .offset(offset)
    )
    return [
        JobMatch(
            id=job.id,
            company=job.company,
            title=job.title,
            location=job.location,
            url=job.url,
            posted_at=job.posted_at.date().isoformat(),
            first_published_at=job.first_published_at,
            experience_level=job.experience_level,
            overlap=count,
            matched_skills=skill_refs(sorted(owned_ids or [])),
            missing_skills=skill_refs(sorted(missing_ids or [])),
        )
        for job, count, owned_ids, missing_ids in await db.execute(statement)
    ]
