"""Let GPT choose up to two courses from the cosine shortlist, with verified evidence."""

import asyncio
import json
import logging
import re
import uuid
from pathlib import Path

from openai import OpenAIError
from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.completion_create_params import ResponseFormat

from app.llm.client import chat
from app.nlp.skill_identity import is_evidence_skill
from app.nlp.taxonomy import get_skill_by_id
from app.rag.ranker import select_courses
from app.rag.retriever import CandidateCourse
from app.rag.role_context import RoleContext, course_relevance

from .schemas import CourseDecision, SelectionMethod, SelectResult

MODEL = "gpt-4o-mini"
TIMEOUT_SECONDS = 12
INSTRUCTIONS = Path(__file__).with_name("instructions.txt").read_text()
logger = logging.getLogger(__name__)


def _skill_name(skill_id: str) -> str:
    skill = get_skill_by_id(skill_id)
    return skill.canonical_name if skill else skill_id


def _evidence(excerpt: str, source: str) -> str:
    """Return the original wording from the evidence supplied to the model."""
    quote = " ".join(excerpt.strip(' "“”').split()).rstrip(".,;:")
    if not 1 <= len(quote) <= 130 or re.search(r"https?://|[<>]", quote, re.I):
        raise ValueError("Invalid evidence length or content")
    # Preserve source casing in the report. Require complete tokens, not a match
    # on an arbitrary substring such as "Java" inside "JavaScript".
    match = re.search(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", " ".join(source.split()), re.I)
    if match is None:
        raise ValueError("Missing source evidence")
    return match.group()


def _format_result(
    picks: list[CandidateCourse],
    missing: set[str],
    role: RoleContext | None,
    method: SelectionMethod,
    reasons: dict[str, str],
) -> SelectResult:
    topics = {}
    for course in picks:
        covered = frozenset(missing.intersection(course.skill_ids))
        matched = course_relevance(role, course.title, course.description, covered)
        if matched:
            topics[str(course.id)] = list(matched)
    first = picks[0] if picks else None
    second = picks[1] if len(picks) == 2 else None
    return SelectResult(
        course_selection_method=method,
        course_reasons=reasons,
        course_role_topics=topics,
        course_a_id=first.id if first else None,
        course_b_id=second.id if second else None,
        course_a_title=first.title if first else None,
        course_b_title=second.title if second else None,
        course_a_covered=sorted(missing.intersection(first.skill_ids)) if first else [],
        course_b_covered=sorted(missing.intersection(second.skill_ids)) if second else [],
    )


def select_from_candidates(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
    *,
    role: RoleContext | None = None,
) -> SelectResult:
    entries = select_courses(candidates, missing_skill_ids, required_skill_ids, role=role)
    picks = [entry.course for entry in entries if entry is not None]
    return _format_result(picks, set(missing_skill_ids), role, "fallback", {})


async def rerank_candidates(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str],
    *,
    role: RoleContext,
    run_id: uuid.UUID | None,
) -> SelectResult:
    missing_skill_ids = [key for key in missing_skill_ids if not is_evidence_skill(key)]
    missing = set(missing_skill_ids)
    shortlist = {
        str(course.id): course
        for course in candidates[:5]
        if missing.intersection(course.skill_ids)
    }
    if not shortlist:
        return _format_result([], missing, role, "empty", {})

    courses = [
        {
            "course_id": course_id,
            "title": course.title,
            "description": (course.description or "")[:2000],
            "covered_gaps": sorted(missing.intersection(course.skill_ids)),
        }
        for course_id, course in shortlist.items()
    ]
    context = {
        "job_title": role.title,
        "job_duties": role.duties,
        "missing_skills": [
            {"id": skill, "name": _skill_name(skill), "required": skill in required_skill_ids}
            for skill in missing_skill_ids
        ],
        "courses": courses,
    }
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": INSTRUCTIONS},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ]
    schema = CourseDecision.model_json_schema()
    schema["$defs"]["CoursePick"]["properties"]["course_id"]["enum"] = list(shortlist)
    response_format: ResponseFormat = {
        "type": "json_schema",
        "json_schema": {"name": "rank_course_candidates", "strict": True, "schema": schema},
    }
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            answer = await chat(
                messages,
                model=MODEL,
                temperature=0,
                max_tokens=520,
                response_format=response_format,
                run_id=run_id,
            )
        decisions = CourseDecision.model_validate_json(answer.text).selections
        if len(decisions) > 2:
            raise ValueError("Too many selections")
        picks: list[CandidateCourse] = []
        reasons: dict[str, str] = {}
        for choice in decisions:
            course = shortlist.get(choice.course_id)
            if course is None or choice.course_id in reasons:
                raise ValueError("Unknown or repeated course")
            if choice.skill_id not in missing.intersection(course.skill_ids):
                raise ValueError("Unverified course skill")
            if (
                picks
                and course.title.casefold().strip() == picks[0].title.casefold().strip()
                and not missing.intersection(course.skill_ids).difference(picks[0].skill_ids)
            ):
                raise ValueError("Duplicate listing with identical gap coverage")
            course_quote = _evidence(
                choice.course_evidence, f"{course.title}\n{(course.description or '')[:2000]}"
            )
            reason = f"Practice {_skill_name(choice.skill_id)} with material on “{course_quote}”"
            if role.text:
                job_quote = _evidence(choice.job_evidence, role.text)
                reason += f" for work involving “{job_quote}”"
            elif choice.job_evidence:
                raise ValueError("Unexpected job evidence")
            reasons[choice.course_id] = reason + "."
            picks.append(course)
        return _format_result(picks, missing, role, "model", reasons)
    except (OpenAIError, TimeoutError, ValueError) as exc:
        # Use independent, role-aware scoring only on provider/contract failures.
        # A valid empty selection is meaningful and must not be padded.
        # Plain ValueErrors here carry only our fixed validation messages. SDK
        # and Pydantic exception text can include request data, so omit it.
        failure = str(exc) if type(exc) is ValueError else type(exc).__name__
        logger.warning("Course selection fallback (%s)", failure)
        return select_from_candidates(
            list(shortlist.values()), missing_skill_ids, required_skill_ids, role=role
        )
