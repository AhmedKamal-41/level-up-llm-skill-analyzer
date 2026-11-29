"""Retrieve candidate courses for a skill gap (pipeline_one step 5).

Order courses by their verified gap count, then by exact cosine distance between
the course's mapped skills and the missing skills. Both inputs use the same encoding.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.embeddings import embed_text, skill_list_text
from app.models import Course, CourseSkill, CourseSkillEmbedding
from app.nlp.skill_identity import is_evidence_skill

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


async def retrieve_course_ids(
    session: AsyncSession,
    missing_skill_ids: list[str],
    top_k: int,
    *,
    query_vector: list[float] | None = None,
) -> list[uuid.UUID]:
    """Return the best skill matches before the job description is considered."""
    # Report-only skills have no verified course mapping.
    gaps = {key for key in missing_skill_ids if not is_evidence_skill(key)}
    if not gaps or top_k < 1:
        return []
    if query_vector is None:
        query_vector = await embed_text(skill_list_text(gaps))

    coverage = (
        select(CourseSkill.course_id, func.count(distinct(CourseSkill.skill_id)).label("gap_count"))
        .where(CourseSkill.skill_id.in_(gaps))
        .group_by(CourseSkill.course_id)
        .subquery()
    )
    distance = CourseSkillEmbedding.embedding.cosine_distance(query_vector)
    scores = (
        select(coverage.c.course_id, coverage.c.gap_count, distance.label("distance"))
        .join(CourseSkillEmbedding, CourseSkillEmbedding.course_id == coverage.c.course_id)
        .cte("course_scores")
        .prefix_with("MATERIALIZED")
    )
    ranked = (
        select(scores.c.course_id)
        .where(scores.c.distance <= 2.0)  # Exclude undefined cosine for a zero vector.
        .order_by(scores.c.gap_count.desc(), scores.c.distance, scores.c.course_id)
        .limit(top_k)
    )
    return list((await session.scalars(ranked)).all())


async def retrieve_candidates(
    session: AsyncSession,
    missing_skill_ids: list[str],
    top_k: int = TOP_K,
) -> list[CandidateCourse]:
    """Retrieve shortlisted courses with metadata and verified skill mappings."""
    ids = await retrieve_course_ids(session, missing_skill_ids, top_k)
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
