"""Choose a role-blind coverage leader and a job-focused course from one shortlist."""

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from openai import OpenAIError
from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.completion_create_params import ResponseFormat

from app.llm.client import chat
from app.nlp.skill_identity import is_evidence_skill
from app.nlp.taxonomy import get_skill_by_id
from app.rag.ranker import RankedCourse, rank_courses, secondary_options
from app.rag.retriever import CandidateCourse
from app.rag.role_context import RoleContext, extract_role_context

from .schemas import CourseDecision, SelectionMethod, SelectResult

MODEL = "gpt-4o-mini"
TIMEOUT_SECONDS = 12
ROLE_INSTRUCTIONS = Path(__file__).with_name("instructions.txt").read_text()
COVERAGE_INSTRUCTIONS = Path(__file__).with_name("coverage_instructions.txt").read_text()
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
    first: RankedCourse | None,
    second: RankedCourse | None,
    method: SelectionMethod,
    reasons: dict[str, str],
) -> SelectResult:
    return SelectResult(
        course_selection_method=method,
        course_reasons=reasons,
        course_role_topics={str(second.course.id): list(second.role_topics)}
        if second and second.role_topics
        else {},
        course_a_id=first.course.id if first else None,
        course_b_id=second.course.id if second else None,
        course_a_title=first.course.title if first else None,
        course_b_title=second.course.title if second else None,
        course_a_covered=sorted(first.covered) if first else [],
        course_b_covered=sorted(second.covered) if second else [],
    )


def _breadth_reason(entry: RankedCourse) -> str:
    count = len(entry.covered)
    noun = "skill" if count == 1 else "skills"
    return f"Covers {count} missing {noun}, the most available in one course."


def _secondary_reason(entry: RankedCourse) -> str:
    if entry.role_topics:
        return f"Job fit. The course and the posting both cover {', '.join(entry.role_topics)}."
    skills = ", ".join(_skill_name(skill) for skill in sorted(entry.covered))
    return f"This course offers practice in {skills} from your missing skills list."


def select_from_candidates(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str] = frozenset(),
    *,
    role: RoleContext | None = None,
) -> SelectResult:
    ranked = rank_courses(candidates, missing_skill_ids, required_skill_ids, role=role)
    if not ranked:
        return _format_result(None, None, "empty", {})
    first = ranked[0]
    others = secondary_options(ranked, first, required_skill_ids)
    reasons = {str(first.course.id): _breadth_reason(first)}
    second = others[0] if others else None
    if second:
        reasons[str(second.course.id)] = _secondary_reason(second)
    return _format_result(first, second, "fallback", reasons)


@dataclass(frozen=True)
class VerifiedChoice:
    reason: str
    direct_job_fit: bool


async def _model_choices(
    entries: list[RankedCourse],
    missing_skill_ids: list[str],
    *,
    run_id: uuid.UUID | None,
    role: RoleContext | None = None,
    job_description: str = "",
    required: frozenset[str] = frozenset(),
) -> dict[str, VerifiedChoice]:
    """Validated IDs and explanations, ordered best first. A failed slot falls back locally."""
    if not entries:
        return {}
    by_id = {str(entry.course.id): entry for entry in entries}
    skills = [{"id": key, "name": _skill_name(key)} for key in missing_skill_ids]
    context: dict[str, object] = {
        "missing_skills": skills,
        "courses": [
            {
                "course_id": str(e.course.id),
                "title": e.course.title,
                "description": (e.course.description or "")[:2000],
                "covered_gaps": sorted(e.covered),
            }
            for e in entries
        ],
    }
    if role is not None:
        context.update(
            job_title=role.title,
            job_duties=role.duties[:2200],
            job_description=job_description,
            missing_skills=[{**skill, "required": skill["id"] in required} for skill in skills],
        )
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": COVERAGE_INSTRUCTIONS if role is None else ROLE_INSTRUCTIONS},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ]
    schema = CourseDecision.model_json_schema()
    schema["$defs"]["CoursePick"]["properties"]["course_id"]["enum"] = list(by_id)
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
        choices = CourseDecision.model_validate_json(answer.text).selections
        if not 1 <= len(choices) <= (1 if role is None else 2):
            raise ValueError("Invalid choice count")
        reasons = {}
        skill_names = {skill["name"].casefold() for skill in skills}
        for choice in choices:
            entry = by_id.get(choice.course_id)
            if entry is None or choice.course_id in reasons or choice.skill_id not in entry.covered:
                raise ValueError("Unknown choice, duplicate or unverified gap")
            quote = _evidence(
                choice.course_evidence,
                f"{entry.course.title}\n{(entry.course.description or '')[:2000]}",
            )
            if role is None:
                if choice.job_evidence:
                    raise ValueError("Unexpected job evidence in coverage decision")
                reason = f"{_breadth_reason(entry)} Its material includes “{quote}”."
            elif choice.job_evidence:
                job_quote = _evidence(choice.job_evidence, role.text)
                if (entry.role_topics is None and role.topics) or skill_names.intersection(
                    {quote.casefold(), job_quote.casefold()}
                ):
                    raise ValueError("Insufficient evidence for direct job fit")
                reason = (
                    f"Job fit. Practice {_skill_name(choice.skill_id)} with “{quote}” "
                    f"for work involving “{job_quote}”."
                )
            else:
                reason = f"Practice {_skill_name(choice.skill_id)} with material on “{quote}”."
            reasons[choice.course_id] = VerifiedChoice(reason, bool(choice.job_evidence))
        return reasons
    except (OpenAIError, TimeoutError, ValueError) as exc:
        logger.warning(
            "Course %s choice fallback (%s)", "job" if role else "coverage", type(exc).__name__
        )
        return {}


async def rerank_candidates(
    candidates: list[CandidateCourse],
    missing_skill_ids: list[str],
    required_skill_ids: frozenset[str],
    *,
    role: RoleContext,
    run_id: uuid.UUID | None,
    job_description: str = "",
) -> SelectResult:
    gap_ids = sorted({key for key in missing_skill_ids if not is_evidence_skill(key)})
    job_description = job_description[:40_000]
    job = extract_role_context(job_description, full_duties=True) if job_description else role
    distinct = {c.id: c for c in candidates[:5]}
    ranked = rank_courses(list(distinct.values()), gap_ids, required_skill_ids, role=job)
    if not ranked:
        return _format_result(None, None, "empty", {})

    first = ranked[0]
    leaders = [e for e in ranked if len(e.covered) == len(first.covered)]
    reason = _breadth_reason(first)
    if len(ranked) == 1:
        return _format_result(first, None, "coverage", {str(first.course.id): reason})

    # A unique leader is forced by the verified tags. For ties, ask both questions
    # concurrently and request a runner-up in case the job winner also wins coverage.
    tied = len(leaders) > 1
    job_candidates = ranked if tied else ranked[1:]
    coverage_picks, role_picks = await asyncio.gather(
        _model_choices(leaders if tied else [], gap_ids, run_id=run_id),
        _model_choices(
            job_candidates if job.text else [],
            gap_ids,
            run_id=run_id,
            role=job,
            job_description=job_description,
            required=required_skill_ids,
        ),
    )
    if coverage_picks:
        chosen = next(iter(coverage_picks))
        first = next(e for e in leaders if str(e.course.id) == chosen)
        reason = coverage_picks[chosen].reason

    options = secondary_options(ranked, first, required_skill_ids)
    by_id = {str(e.course.id): e for e in options}
    # Direct quoted evidence beats a transferable suggestion. If the model supplies
    # only transferable choices, retain a verified subject match from the local ranker.
    selected = next(
        (key for key, pick in role_picks.items() if key in by_id and pick.direct_job_fit), None
    )
    if selected is None:
        selected = next(
            (
                key
                for key in role_picks
                if key in by_id and (by_id[key].role_topics or not options[0].role_topics)
            ),
            None,
        )
    second = by_id[selected] if selected else options[0]
    second_reason = role_picks[selected].reason if selected else _secondary_reason(second)
    method: SelectionMethod = "model" if (not tied or coverage_picks) and selected else "fallback"
    return _format_result(
        first, second, method, {str(first.course.id): reason, str(second.course.id): second_reason}
    )
