"""Retrieve candidate courses for a skill gap (pipeline_one step 5).

Embed the missing skill names and target work with the same model used for the
course catalog. Rank eligible courses by their exact pgvector cosine distance.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.embeddings import embed_text
from app.models import Course, CourseEmbedding, CourseSkill
from app.nlp.skill_identity import is_evidence_skill
from app.nlp.taxonomy import get_skill_by_id
from app.rag.role_context import RoleContext

TOP_K = 50


@dataclass(frozen=True)
class CandidateCourse:
    id: uuid.UUID
    external_id: str
    title: str
    url: str
    duration_hours: Decimal | None
    skill_ids: frozenset[str]
    access_type: str | None = None
    description: str | None = None
    retrieval_rank: int = 0


def build_query_text(missing_skill_ids: list[str], role: RoleContext | None = None) -> str:
    """The retrieval query: the missing skills' display names, comma-joined.

    Display names (canonical_name) read more like course text than slugs do; an id
    with no taxonomy entry falls back to the slug itself.
    """
    names = []
    for skill_id in missing_skill_ids:
        skill = get_skill_by_id(skill_id)
        names.append(skill.canonical_name if skill else skill_id)
    skills = ", ".join(names)
    if not role or not role.text:
        return skills
    return f"Skills to learn: {skills}\nTarget work:\n{role.text}"


async def retrieve_course_ids(
    session: AsyncSession,
    missing_skill_ids: list[str],
    top_k: int,
    *,
    role: RoleContext | None = None,
    query_vector: list[float] | None = None,
) -> list[uuid.UUID]:
    """Return the exact nearest distinct courses that teach a missing skill."""
    # Course coverage is verified against taxonomy mappings, never inferred for a local label.
    missing_skill_ids = [key for key in missing_skill_ids if not is_evidence_skill(key)]
    if not missing_skill_ids or top_k < 1:
        return []

    if query_vector is None:
        query_vector = await embed_text(build_query_text(missing_skill_ids, role))
    eligible_ids = select(CourseSkill.course_id).where(CourseSkill.skill_id.in_(missing_skill_ids))
    distance = CourseEmbedding.embedding.cosine_distance(query_vector)
    # Materialize only IDs and distances before sorting. This keeps PostgreSQL
    # from substituting an approximate HNSW scan for the exact top five.
    scores = (
        select(CourseEmbedding.course_id, distance.label("distance"))
        .where(CourseEmbedding.course_id.in_(eligible_ids))
        .cte("eligible_scores")
        .prefix_with("MATERIALIZED")
    )
    statement = (
        select(scores.c.course_id)
        .where(scores.c.distance <= 2.0)  # Exclude undefined cosine distances from legacy zeros.
        .order_by(scores.c.distance, scores.c.course_id)
        .limit(top_k)
    )
    return list((await session.scalars(statement)).all())


async def retrieve_candidates(
    session: AsyncSession,
    missing_skill_ids: list[str],
    top_k: int = TOP_K,
    *,
    role: RoleContext | None = None,
) -> list[CandidateCourse]:
    """Retrieve the nearest courses with metadata and verified skill mappings."""
    ids = await retrieve_course_ids(session, missing_skill_ids, top_k, role=role)
    return await load_candidates_by_ids(session, ids)


async def load_candidates_by_ids(
    session: AsyncSession, course_ids: list[uuid.UUID]
) -> list[CandidateCourse]:
    """Rebuild CandidateCourses for a known set of course ids, order preserved.

    Step 5 stores only the retrieved ids on the pipeline state; step 6 calls this to
    get the full candidates (skill sets, duration) it needs to rank — without
    re-embedding or re-querying pgvector.
    """
    if not course_ids:
        return []
    courses = list((await session.scalars(select(Course).where(Course.id.in_(course_ids)))).all())
    skills_by_course = await _load_skill_sets(session, [course.id for course in courses])
    by_id = {course.id: course for course in courses}
    ordered = [by_id[course_id] for course_id in course_ids if course_id in by_id]
    return _build_candidates(ordered, skills_by_course)


def _build_candidates(
    courses: list[Course], skills_by_course: dict[uuid.UUID, frozenset[str]]
) -> list[CandidateCourse]:
    return [
        CandidateCourse(
            id=course.id,
            external_id=course.external_id,
            title=course.title,
            url=course.url,
            duration_hours=course.duration_hours,
            access_type=course.access_type,
            description=course.description,
            retrieval_rank=position,
            skill_ids=skills_by_course.get(course.id, frozenset()),
        )
        for position, course in enumerate(courses)
    ]


async def _load_skill_sets(
    session: AsyncSession, course_ids: list[uuid.UUID]
) -> dict[uuid.UUID, frozenset[str]]:
    """Fetch every course's skill set in one query, keyed by course id."""
    if not course_ids:
        return {}
    rows = await session.scalars(select(CourseSkill).where(CourseSkill.course_id.in_(course_ids)))
    sets: dict[uuid.UUID, set[str]] = {}
    for course_skill in rows:
        sets.setdefault(course_skill.course_id, set()).add(course_skill.skill_id)
    return {course_id: frozenset(skill_ids) for course_id, skill_ids in sets.items()}
