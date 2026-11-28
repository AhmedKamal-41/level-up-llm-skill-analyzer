"""Choose up to two courses that teach the candidate’s actual missing skills."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.ranker import select_courses
from app.rag.retriever import CandidateCourse, load_candidates_by_ids

from .schemas import SelectResult


async def choose_courses(
    session: AsyncSession,
    retrieved_course_ids: list[uuid.UUID],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
) -> SelectResult:
    candidates = await load_candidates_by_ids(session, retrieved_course_ids)
    return select_from_candidates(candidates, missing_skill_ids, required_skill_ids)


def select_from_candidates(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
) -> SelectResult:
    first, second = select_courses(candidates, missing_skill_ids, required_skill_ids)
    return SelectResult(
        course_a_id=first.course.id if first else None,
        course_b_id=second.course.id if second else None,
        course_a_title=first.course.title if first else None,
        course_b_title=second.course.title if second else None,
        course_a_covered=sorted(first.covered) if first else [],
        course_b_covered=sorted(second.covered) if second else [],
    )
