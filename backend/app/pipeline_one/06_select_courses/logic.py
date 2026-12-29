"""Choose a role-blind coverage leader and a job-focused course from one shortlist."""

import asyncio
import json
import logging
import re
import textwrap
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from openai import OpenAIError
from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.completion_create_params import ResponseFormat
from pydantic import ValidationError

from app.llm.client import chat
from app.llm.models import STRUCTURED_MODEL
from app.nlp.skill_identity import is_evidence_skill
from app.nlp.taxonomy import get_skill_by_id
from app.rag.ranker import RankedCourse, rank_courses, secondary_options
from app.rag.retriever import CandidateCourse
from app.rag.role_context import RoleContext, extract_role_context, work_topics

from .schemas import CourseDecision, CoursePick, SelectionMethod, SelectResult

TIMEOUT_SECONDS = 12
ROLE_INSTRUCTIONS = Path(__file__).with_name("instructions.txt").read_text()
COVERAGE_INSTRUCTIONS = Path(__file__).with_name("coverage_instructions.txt").read_text()
logger = logging.getLogger(__name__)


def _skill_name(skill_id: str) -> str:
    skill = get_skill_by_id(skill_id)
    return skill.canonical_name if skill else skill_id


class InvalidChoice(ValueError):
    """Only fixed validation codes may appear in logs."""


def _excerpts(source: str, *, limit: int) -> list[str]:
    """Offer short, verbatim excerpts. Split long sentences only at word boundaries."""
    result: dict[str, None] = {}
    for sentence in re.split(r"\n+|(?<=[.!?;])\s+", source):
        normalized = " ".join(sentence.split())
        for part in textwrap.wrap(
            normalized, width=130, break_long_words=False, break_on_hyphens=False
        ):
            excerpt = part.strip(' "“”').rstrip(" .,;:")
            if 1 <= len(excerpt) <= 130 and not re.search(r"https?://|[<>]", excerpt, re.I):
                result[excerpt] = None
                if len(result) == limit:
                    return list(result)
    return list(result)


def _evidence(excerpt: str, source: str) -> str:
    """Return the original wording from the evidence supplied to the model."""
    quote = " ".join(excerpt.strip(' "“”').split()).rstrip(" .,;:")
    if not 1 <= len(quote) <= 130 or re.search(r"https?://|[<>]", quote, re.I):
        raise InvalidChoice("invalid_excerpt")
    # Preserve source casing in the report. Require complete tokens, not a match
    # on an arbitrary substring such as "Java" inside "JavaScript".
    match = re.search(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", " ".join(source.split()), re.I)
    if match is None:
        raise InvalidChoice("excerpt_not_in_source")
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
    if role is not None:
        others, _ = _job_options(others, role, frozenset(missing_skill_ids))
    second = others[0] if others else None
    if second:
        reasons[str(second.course.id)] = _secondary_reason(second)
    return _format_result(first, second, "fallback", reasons)


@dataclass(frozen=True)
class RoleEvidence:
    topic: str
    course_quotes: list[str]
    job_quotes: list[str]


def _job_options(
    entries: list[RankedCourse], role: RoleContext, gaps: frozenset[str]
) -> tuple[list[RankedCourse], dict[str, RoleEvidence]]:
    # Index source excerpts by subject after removing the same missing skills from
    # both sides. Prefer a concrete duty; the job title may establish a field when
    # no duty names that subject.
    job_topics: dict[str, list[str]] = {}
    for quote in _excerpts(role.duties, limit=32):
        for topic in sorted(work_topics(quote, gaps)):
            job_topics.setdefault(topic, []).append(quote)
    title_topics = work_topics(role.title, gaps)
    for quote in _excerpts(role.title, limit=1):
        for topic in sorted(work_topics(quote, gaps)):
            job_topics.setdefault(topic, [quote])

    choices = []
    evidence = {}
    for entry in entries:
        course = entry.course
        matches: dict[str, list[str]] = {}
        if entry.role_topics is not None:
            for quote in _excerpts(
                f"{course.title}\n{(course.description or '')[:2000]}", limit=20
            ):
                for topic in sorted(work_topics(quote, gaps) & job_topics.keys()):
                    matches.setdefault(topic, []).append(quote)
        if matches:
            # A single shared subject binds both quotation menus. Every legal pair
            # supports the same work, even when the course covers several subjects.
            topic = max(matches, key=lambda key: (key in title_topics, len(matches[key])))
            evidence[str(course.id)] = RoleEvidence(
                topic, matches[topic][:10], job_topics[topic][:10]
            )
            choices.append(replace(entry, role_topics=(topic,)))
        else:
            choices.append(
                replace(entry, role_topics=() if entry.role_topics is not None else None)
            )
    direct = [e for e in choices if str(e.course.id) in evidence]
    transferable = [e for e in choices if e.role_topics is not None]
    return direct or transferable or choices, evidence


async def _model_choices(
    entries: list[RankedCourse],
    missing_skill_ids: list[str],
    *,
    run_id: uuid.UUID | None,
    role: RoleContext | None = None,
    job_description: str = "",
    required: frozenset[str] = frozenset(),
    role_evidence: dict[str, RoleEvidence] | None = None,
) -> dict[str, str]:
    """Validated IDs and explanations, ordered best first. A failed slot falls back locally."""
    if not entries:
        return {}
    by_id = {str(entry.course.id): entry for entry in entries}
    skills = [{"id": key, "name": _skill_name(key)} for key in missing_skill_ids]
    courses = []
    skill_names = {skill["name"].casefold() for skill in skills}
    variants = []
    for entry in entries:
        course = entry.course
        description = (course.description or "")[:2000]
        excerpts = _excerpts(f"{course.title}\n{description}", limit=10)
        if not excerpts:
            continue
        course_id = str(course.id)
        direct = (role_evidence or {}).get(course_id)
        if direct:
            excerpts = direct.course_quotes
        # Distinct first keys discriminate anyOf variants in OpenAI strict output.
        # The value of that key is a verified missing skill taught by THIS course.
        fields = {
            course_id: {"type": "string", "enum": sorted(entry.covered)},
            "course_evidence": {"type": "string", "enum": excerpts},
            "job_evidence": {"type": "string", "enum": direct.job_quotes if direct else [""]},
        }
        variants.append(
            {
                "type": "object",
                "properties": fields,
                "required": list(fields),
                "additionalProperties": False,
            }
        )
        courses.append(
            {
                "course_id": str(course.id),
                "title": course.title,
                "description": description,
                "covered_gaps": sorted(entry.covered),
                "course_evidence_options": excerpts,
                **({"job_evidence_options": direct.job_quotes if direct else [""]} if role else {}),
            }
        )
    if not courses:
        return {}
    context: dict[str, object] = {"missing_skills": skills, "courses": courses}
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
    schema = {
        "type": "object",
        "properties": {
            "selections": {
                "type": "array",
                "minItems": 1,
                "maxItems": 1,
                "items": {"anyOf": variants},
            }
        },
        "required": ["selections"],
        "additionalProperties": False,
    }
    response_format: ResponseFormat = {
        "type": "json_schema",
        "json_schema": {"name": "rank_course_candidates", "strict": True, "schema": schema},
    }
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            answer = await chat(
                messages,
                model=STRUCTURED_MODEL,
                temperature=0,
                max_tokens=520,
                response_format=response_format,
                run_id=run_id,
            )
        choices = CourseDecision.model_validate_json(answer.text).selections
        if not 1 <= len(choices) <= (1 if role is None else 2):
            raise InvalidChoice("choice_count")
    except (OpenAIError, TimeoutError, ValueError) as exc:
        logger.warning(
            "Course %s choice fallback (%s)",
            "job" if role else "coverage",
            str(exc) if isinstance(exc, InvalidChoice) else type(exc).__name__,
        )
        return {}

    reasons: dict[str, str] = {}
    for index, raw in enumerate(choices, 1):
        try:
            if not isinstance(raw, dict):
                raise InvalidChoice("invalid_choice_shape")
            keys = raw.keys() - {"course_evidence", "job_evidence"}
            if len(keys) != 1:
                raise InvalidChoice("invalid_choice_shape")
            course_id = next(iter(keys))
            try:
                choice = CoursePick.model_validate(
                    {
                        "course_id": course_id,
                        "skill_id": raw[course_id],
                        "course_evidence": raw.get("course_evidence"),
                        "job_evidence": raw.get("job_evidence"),
                    }
                )
            except ValidationError:
                raise InvalidChoice("invalid_choice_shape") from None
            entry = by_id.get(choice.course_id)
            if entry is None or choice.skill_id not in entry.covered:
                raise InvalidChoice("course_or_gap_mismatch")
            if choice.course_id in reasons:
                raise InvalidChoice("duplicate_course")
            evidence = (role_evidence or {}).get(choice.course_id)
            reasons[choice.course_id] = _verify_choice(
                choice, entry, role, skill_names, evidence, frozenset(missing_skill_ids)
            )
        except InvalidChoice as exc:
            logger.warning(
                "Course %s choice %d rejected (%s)", "job" if role else "coverage", index, exc
            )
    return reasons


def _verify_choice(
    choice: CoursePick,
    entry: RankedCourse,
    role: RoleContext | None,
    skill_names: set[str],
    evidence: RoleEvidence | None,
    gaps: frozenset[str],
) -> str:
    quote = _evidence(
        choice.course_evidence, f"{entry.course.title}\n{(entry.course.description or '')[:2000]}"
    )
    if role is None:
        if choice.job_evidence:
            raise InvalidChoice("unexpected_job_evidence")
        reason = f"{_breadth_reason(entry)} Its material includes “{quote}”."
    elif choice.job_evidence:
        job_quote = _evidence(choice.job_evidence, role.text)
        if (
            evidence is None
            or evidence.topic not in work_topics(quote, gaps) & work_topics(job_quote, gaps)
            or skill_names.intersection({quote.casefold(), job_quote.casefold()})
        ):
            raise InvalidChoice("unsubstantiated_direct_fit")
        reason = (
            f"Job fit. Practice {_skill_name(choice.skill_id)} with “{quote}” "
            f"for work involving “{job_quote}”."
        )
    elif evidence is not None:
        raise InvalidChoice("missing_job_evidence")
    else:
        reason = f"Practice {_skill_name(choice.skill_id)} with material on “{quote}”."
    return reason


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

    # Resolve coverage first: the role selector gets the remaining eligible
    # shortlist and never has to guess which course will win the first slot.
    tied = len(leaders) > 1
    coverage_picks = await _model_choices(leaders if tied else [], gap_ids, run_id=run_id)
    if coverage_picks:
        chosen = next(iter(coverage_picks))
        first = next(e for e in leaders if str(e.course.id) == chosen)
        reason = coverage_picks[chosen]

    options, evidence = _job_options(
        secondary_options(ranked, first, required_skill_ids), job, frozenset(gap_ids)
    )
    role_picks = await _model_choices(
        options if job.text else [],
        gap_ids,
        run_id=run_id,
        role=job,
        job_description=job_description,
        required=required_skill_ids,
        role_evidence=evidence,
    )
    by_id = {str(entry.course.id): entry for entry in options}
    selected = next(iter(role_picks), None)
    second = by_id[selected] if selected else options[0]
    second_reason = role_picks[selected] if selected else _secondary_reason(second)
    method: SelectionMethod = "model" if (not tied or coverage_picks) and selected else "fallback"
    return _format_result(
        first, second, method, {str(first.course.id): reason, str(second.course.id): second_reason}
    )
