"""Deterministic selection when the course-ranking model is unavailable."""

import re
from dataclasses import dataclass

from app.nlp.taxonomy import get_priority_rank
from app.rag.retriever import CandidateCourse
from app.rag.role_context import RoleContext, course_relevance

PRIORITY_WEIGHT = {1: 4, 2: 3, 3: 2, 4: 1}


@dataclass(frozen=True)
class RankedCourse:
    course: CandidateCourse
    score: int
    covered: frozenset[str]
    # None marks an explicit specialization mismatch. () is general or unknown.
    role_topics: tuple[str, ...] | None = ()


def rank_courses(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
    *,
    role: RoleContext | None = None,
) -> list[RankedCourse]:
    """Order by coverage and retrieval rank. Role evidence is for the second choice only."""
    missing = set(missing_skill_ids)
    ranked = []
    for candidate in candidates:
        covered = frozenset(missing & candidate.skill_ids)
        if covered:
            topics = course_relevance(role, candidate.title, candidate.description, covered)
            score = _coverage_weight(covered, required_skill_ids)
            ranked.append(RankedCourse(candidate, score, covered, topics))
    ranked.sort(
        key=lambda r: (
            -len(r.covered),
            r.course.retrieval_rank,
            -_coverage_weight(r.covered, frozenset()),
            not r.course.access_type,
            r.course.duration_hours is None,
            r.course.duration_hours or 0,
            r.course.external_id,
            r.course.id,
        )
    )
    return ranked


def select_courses(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
    *,
    role: RoleContext | None = None,
) -> tuple[RankedCourse | None, RankedCourse | None]:
    """Pick the broadest course, followed by a distinct job-fit or transferable option."""
    ranked = rank_courses(candidates, missing_skill_ids, required_skill_ids, role=role)
    if not ranked:
        return None, None
    first = ranked[0]
    alternatives = secondary_options(ranked, first, required_skill_ids)
    return first, alternatives[0] if alternatives else None


def secondary_options(
    ranked: list[RankedCourse], first: RankedCourse, required_skill_ids: frozenset[str]
) -> list[RankedCourse]:
    """Prefer direct job fit, then transferable skills. Favor a different listing title."""
    others = [entry for entry in ranked if entry.course.id != first.course.id]
    alternatives = [
        entry
        for entry in others
        if normalized_title(entry.course.title) != normalized_title(first.course.title)
        or entry.covered - first.covered
    ] or others

    def second_key(entry: RankedCourse) -> tuple[bool, int, int, int, int]:
        added = entry.covered - first.covered
        access = {entry.course.access_type, first.course.access_type}
        access_rank = (
            0 if access == {"free", "paid"} else 1 if access == {"free_audit", "paid"} else 2
        )
        return (
            entry.role_topics is None,
            -len(entry.role_topics or ()),
            -len(added),
            -_coverage_weight(added, required_skill_ids),
            access_rank,
        )

    return sorted(alternatives, key=second_key)


def _coverage_weight(covered: frozenset[str], required_skill_ids: frozenset[str]) -> int:
    return sum(
        PRIORITY_WEIGHT[get_priority_rank(skill_id)] * (2 if skill_id in required_skill_ids else 1)
        for skill_id in covered
    )


def normalized_title(title: str) -> str:
    # Keep # and + to distinguish C#, C++, and C courses.
    return " ".join(re.findall(r"[\w+#]+", title.casefold()))
