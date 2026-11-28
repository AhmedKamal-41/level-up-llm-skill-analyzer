"""Rank by verified coverage, JD requirements and taxonomy priority.

The second choice prioritizes uncovered skills. With equal coverage, a verified
free/paid pair (or audit/paid pair) and shorter courses help break ties.
"""

from dataclasses import dataclass

from app.nlp.taxonomy import get_priority_rank
from app.rag.retriever import CandidateCourse

# Weight by priority_rank: rank 1 (language) … rank 4 (technique).
PRIORITY_WEIGHT = {1: 4, 2: 3, 3: 2, 4: 1}


@dataclass(frozen=True)
class RankedCourse:
    course: CandidateCourse
    score: int
    covered: frozenset[str]  # the missing skills this course actually teaches


def rank_courses(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
) -> list[RankedCourse]:
    """Score and order the candidates that cover at least one missing skill.

    Courses covering nothing are dropped — they can't be recommended for this gap.
    """
    missing = set(missing_skill_ids)
    ranked = []
    for candidate in candidates:
        covered = frozenset(missing & candidate.skill_ids)
        if not covered:
            continue
        score = _coverage_weight(covered, required_skill_ids)
        ranked.append(RankedCourse(candidate, score, covered))
    ranked.sort(key=_sort_key)
    return ranked


def select_courses(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
) -> tuple[RankedCourse | None, RankedCourse | None]:
    """Pick grounded courses, prioritizing previously uncovered gaps for the second slot."""
    ranked = rank_courses(candidates, missing_skill_ids, required_skill_ids)
    if not ranked:
        return None, None

    # For equal coverage, prefer a verified access type over an unknown one so a
    # comparably useful free and paid pair can be offered where the catalog permits.
    first = min(
        ranked, key=lambda r: (-r.score, -len(r.covered), not r.course.access_type, _sort_key(r))
    )
    alternatives = [r for r in ranked if r.course.id != first.course.id]
    if not alternatives:
        return first, None

    def second_key(
        entry: RankedCourse,
    ) -> tuple[int, int, int, int, tuple[int, int, bool, float, str]]:
        additional = entry.covered - first.covered
        access_pair = {entry.course.access_type, first.course.access_type}
        access_order = 2
        if access_pair == {"free", "paid"}:
            access_order = 0
        elif access_pair == {"free_audit", "paid"}:
            access_order = 1
        return (
            -_coverage_weight(additional, required_skill_ids),
            -entry.score,
            -len(entry.covered),
            access_order,
            _sort_key(entry),
        )

    return first, min(alternatives, key=second_key)


def _coverage_weight(covered: frozenset[str], required_skill_ids: frozenset[str]) -> int:
    return sum(
        PRIORITY_WEIGHT[get_priority_rank(skill_id)] * (2 if skill_id in required_skill_ids else 1)
        for skill_id in covered
    )


def _sort_key(ranked: RankedCourse) -> tuple[int, int, bool, float, str]:
    """Deterministic base ordering for equivalent coverage."""
    course = ranked.course
    duration_unknown = course.duration_hours is None
    duration_value = float(course.duration_hours) if course.duration_hours is not None else 0.0
    return (
        -ranked.score,
        -len(ranked.covered),
        duration_unknown,
        duration_value,
        course.external_id,
    )
