"""Step 07 logic — two portfolio projects from parallel gpt-4o calls (design §8, §15).

Renders the two prompts (Jinja2 files in this step's prompts/), then fires both
gpt-4o calls at once with asyncio.gather. The calls are independent: if one fails
(after the client's 3 retries) the other still counts, and its slot gets a
placeholder — we only fail the whole run when BOTH fail. Cost is capped by bounding
output tokens and tracked by the client's per-call Logfire logging (§12).

Skill ids come in; only display names go into the prompt text.
"""

import asyncio
import json
import uuid
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from openai.types.chat import ChatCompletionMessageParam

from app.common.errors import PipelineStepError
from app.llm.client import chat
from app.nlp.skill_identity import evidence_name
from app.nlp.taxonomy import get_skill_by_id
from app.pipeline_one.state import PipelineState
from app.rag.role_context import RoleContext, extract_role_context

from . import showcase
from .course_practice import LearningCourse, resolve_references
from .schemas import GenerateResult

MODEL = "gpt-4o"
# Allow five worked phases and a demo in each brief, while bounding generation cost.
MAX_OUTPUT_TOKENS = 2000

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
_env = Environment(
    loader=FileSystemLoader(_PROMPTS_DIR),
    autoescape=False,  # prompt text is Markdown, not HTML — do not escape
    trim_blocks=True,
    lstrip_blocks=True,
)

BOTH_FAILED = "we couldn't generate your projects right now — please try again."
UNAVAILABLE_MD = (
    "## Project unavailable\n\n"
    "We couldn't generate this project right now. Re-run the analysis to try again."
)


NO_GAPS_MD = (
    "## No gap project needed\n\n"
    "Your résumé covers every technical skill we identified in this job description. "
    "Use the showcase project to demonstrate those skills in an interview."
)


async def generate_projects(state: PipelineState, *, record_ledger: bool = True) -> GenerateResult:
    """Generate the projects. Read-only synthetic evaluations omit the run ledger."""
    assert state.resume_skill_ids is not None and state.missing_ids is not None
    missing = set(state.missing_ids)
    groups = state.requirement_groups
    courses: list[LearningCourse] = []
    course_gaps: set[str] = set()
    for title, covered in (
        (state.course_a_title, state.course_a_covered),
        (state.course_b_title, state.course_b_covered),
    ):
        covered_gaps = [skill for skill in covered or [] if skill in missing]
        if title and covered_gaps:
            courses.append(
                {
                    "ref": f"[[course:{len(courses) + 1}]]",
                    "title": title,
                    "covers": _display_names(covered_gaps),
                }
            )
            course_gaps.update(covered_gaps)
    # Without a suitable course, the learning project uses self-directed practice.
    practice = course_gaps or missing
    resume_names = _display_names(state.resume_skill_ids)
    extra_tools = showcase.additional_resume_tools(state.resume_text or "")
    strengths = {
        "resume_skills": list(dict.fromkeys([*resume_names, *extra_tools])),
        "matched_skills": _display_names(state.matched_ids or []),
    }
    role = extract_role_context(state.jd_text)
    learning_context = json.dumps(
        {
            **strengths,
            "job_description": state.jd_text,
            "job_title": role.title,
            "job_duties": role.duties,
            "practice_skills": _display_names([s for s in state.missing_ids if s in practice]),
            "required_missing": _display_names([s for s in groups.required if s in practice])
            if groups
            else [],
            "preferred_missing": _display_names([s for s in groups.preferred if s in practice])
            if groups
            else [],
            "courses": courses,
        },
        ensure_ascii=False,
    )
    ledger_run_id = state.run_id if record_ledger else None
    requests = [_showcase(state, strengths, role, missing, ledger_run_id)]
    if missing:
        requests.append(_generate("project_skillbridge.j2", learning_context, ledger_run_id))
    outcomes = await asyncio.gather(*requests, return_exceptions=True)
    first = _project_text(outcomes[0])
    second = _project_text(outcomes[1]) if missing else NO_GAPS_MD
    if not first and (not missing or not second):
        raise PipelineStepError(BOTH_FAILED)
    if missing and second:
        second = resolve_references(second, courses)
    return GenerateResult(
        project_one_md=first or UNAVAILABLE_MD, project_two_md=second or UNAVAILABLE_MD
    )


async def _showcase(
    state: PipelineState,
    strengths: dict[str, list[str]],
    role: RoleContext,
    missing: set[str],
    ledger_run_id: uuid.UUID | None,
) -> str:
    resume_ids = state.resume_skill_ids or []
    resume = set(resume_ids) | set(showcase.additional_resume_tools(state.resume_text or ""))
    evidence = {
        **strengths,
        "role_context": showcase.role_context(role.text or state.jd_text, missing),
    }
    template = "project_fast_apply.j2"
    first = await _generate(template, json.dumps(evidence, ensure_ascii=False), ledger_run_id)
    rejected = showcase.violations(first, missing, resume)
    if not rejected:
        return first
    # A single content retry is independent of the learning project. Give precise
    # feedback without replaying the contaminated draft or the course suggestions.
    feedback = {**evidence, "remove_from_draft": _display_names(sorted(rejected))}
    try:
        retry = await _generate(template, json.dumps(feedback, ensure_ascii=False), ledger_run_id)
    except Exception:
        retry = ""
    if retry.strip() and not showcase.violations(retry, missing, resume):
        return retry
    return showcase.fallback(resume_ids, state.matched_ids or [], missing, role)


async def _generate(template: str, context: str, run_id: uuid.UUID | None) -> str:
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": _env.get_template(template).render()},
        {"role": "user", "content": context},
    ]
    result = await chat(messages, model=MODEL, max_tokens=MAX_OUTPUT_TOKENS, run_id=run_id)
    return result.text


def _project_text(outcome: str | BaseException) -> str | None:
    """The generated Markdown, or None if that call failed (gather captured the error)."""
    return outcome.strip() if isinstance(outcome, str) and outcome.strip() else None


def _display_names(skill_ids: list[str]) -> list[str]:
    names = []
    for skill_id in skill_ids:
        skill = get_skill_by_id(skill_id)
        names.append(skill.canonical_name if skill else evidence_name(skill_id))
    return names
