"""The signed-in user's editable skill profile, shared by the dashboard and jobs."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.csrf import require_csrf
from app.deps import get_current_user, get_db
from app.models import Plan, Resume, Skill, SkillAlias, User, UserSkill
from app.nlp.job_skills import teachable_skill_ids
from app.nlp.taxonomy import CONTEXT_ONLY_SKILL_IDS
from app.schemas.dashboard import (
    DashboardInsights,
    DashboardPatchRequest,
    DashboardPlan,
    DashboardResponse,
)
from app.schemas.jobs import SkillRef

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=DashboardResponse)
async def get_dashboard(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    return await build_dashboard(user, db)


@router.get("/dashboard/insights", response_model=DashboardInsights)
async def get_dashboard_insights(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardInsights:
    """Return the account total and seven most recent saved scores in one snapshot."""
    owned = Plan.user_id == user.id
    total = select(func.count()).select_from(Plan).where(owned).correlate(None).scalar_subquery()
    rows = (
        await db.execute(
            select(Plan.id, Plan.jd_text, Plan.created_at, Plan.fit_score, total.label("total"))
            .where(owned)
            .order_by(Plan.created_at.desc(), Plan.id.desc())
            .limit(7)
        )
    ).all()

    recent = []
    for row in rows:
        first_line = row.jd_text.strip().partition("\n")[0].strip()
        title = first_line[:80] + "…" if len(first_line) > 80 else first_line
        recent.append(
            DashboardPlan(
                id=row.id,
                title=title or "Untitled analysis",
                created_at=row.created_at,
                fit_score=row.fit_score,
            )
        )
    return DashboardInsights(saved_plan_count=rows[0].total if rows else 0, recent_plans=recent)


@router.get("/dashboard/skills", response_model=list[SkillRef])
async def find_skills(
    q: str = Query(default="", max_length=100),
    category: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SkillRef]:
    """Search the skills the user can add, including their taxonomy aliases."""
    current_ids = select(UserSkill.skill_id).where(
        UserSkill.user_id == user.id, UserSkill.source != "removed"
    )
    query = select(Skill).where(Skill.id.in_(teachable_skill_ids()), Skill.id.not_in(current_ids))
    if category:
        query = query.where(Skill.category == category)
    term = q.strip().lower()
    if term:
        name = func.lower(Skill.display_name)
        alias_match = Skill.id.in_(select(SkillAlias.skill_id).where(SkillAlias.alias == term))
        query = query.where(
            or_(
                name.contains(term, autoescape=True),
                Skill.id.contains(term, autoescape=True),
                alias_match,
            )
        ).order_by(case((or_(name == term, Skill.id == term, alias_match), 0), else_=1))
    skills = await db.scalars(query.order_by(Skill.display_name, Skill.id).limit(limit))
    return [
        SkillRef(id=skill.id, display_name=skill.display_name, category=skill.category)
        for skill in skills
    ]


@router.patch("/dashboard", response_model=DashboardResponse, dependencies=[Depends(require_csrf)])
async def patch_dashboard(
    payload: DashboardPatchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardResponse:
    add_ids = set(payload.add)
    if add_ids:
        context_only = CONTEXT_ONLY_SKILL_IDS.intersection(add_ids)
        if context_only:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Choose a specific skill in place of {', '.join(sorted(context_only))}.",
            )
        eligible = await db.scalars(
            select(Skill.id).where(Skill.id.in_(add_ids), Skill.id.in_(teachable_skill_ids()))
        )
        if unavailable := sorted(add_ids.difference(eligible)):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Skills unavailable in the course catalog: {', '.join(unavailable)}.",
            )

    changes = {skill_id: "manual" for skill_id in add_ids}
    if payload.remove:
        # Allow removal of canonical skills from older profiles, even if the
        # catalog no longer teaches them. Repeating a removal is harmless.
        known = await db.scalars(select(Skill.id).where(Skill.id.in_(payload.remove)))
        changes.update((skill_id, "removed") for skill_id in known)
    if changes:
        statement = pg_insert(UserSkill).values(
            [
                {"user_id": user.id, "skill_id": skill_id, "source": changes[skill_id]}
                for skill_id in sorted(changes)
            ]
        )
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=[UserSkill.user_id, UserSkill.skill_id],
                set_={"source": statement.excluded.source, "added_at": func.now()},
                where=UserSkill.source != statement.excluded.source,
            )
        )
        await db.commit()
    return await build_dashboard(user, db)


async def build_dashboard(user: User, db: AsyncSession) -> DashboardResponse:
    rows = (
        await db.execute(
            select(
                Skill.id, Skill.display_name, Skill.category, UserSkill.source, UserSkill.added_at
            )
            .join(UserSkill, UserSkill.skill_id == Skill.id)
            .where(UserSkill.user_id == user.id, Skill.id.in_(teachable_skill_ids()))
        )
    ).all()

    skills_by_category: dict[str, list[str]] = {}
    skill_names: dict[str, str] = {}
    latest: datetime | None = None
    for skill_id, name, category, source, added_at in rows:
        if latest is None or added_at > latest:
            latest = added_at
        if source != "removed":
            skills_by_category.setdefault(category, []).append(skill_id)
            skill_names[skill_id] = name

    last_updated_from = await db.scalar(
        select(Resume.filename)
        .where(Resume.user_id == user.id)
        .order_by(Resume.created_at.desc())
        .limit(1)
    )

    return DashboardResponse(
        last_updated_from=last_updated_from,
        last_updated_at=latest.date().isoformat() if latest else None,
        skills_by_category={cat: sorted(ids) for cat, ids in skills_by_category.items()},
        skill_names=skill_names,
    )
