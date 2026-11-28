"""Read-only project-generation check for the synthetic manufacturing catalog case."""

import importlib
import re
from html import unescape
from typing import TypedDict

from app.nlp.matcher import extract_skill_ids
from app.pipeline_one.state import PipelineState


class ProjectCheck(TypedDict):
    showcase_title: str | None
    learning_title: str | None
    showcase_phases: list[str]
    learning_phases: list[str]
    cited_course: str | None
    checks: dict[str, bool]
    passed: bool


def _project_title(markdown: str) -> str | None:
    title = re.search(r"^#{1,2}[ \t]+([^\n]{3,180})$", markdown, re.M)
    phases = []
    for section in re.split(r"^#{1,4}[ \t]+", markdown, flags=re.M):
        heading, _, body = section.partition("\n")
        phase = re.match(r"Phase[ \t]+(\d+)\b", heading, re.I)
        if phase:
            steps = re.findall(r"^[ \t]*\d+[.)][ \t]+\S", body, re.M)
            check = re.search(
                r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?Check(?:\*\*)?:(?:\*\*)?[ \t]+\S",
                body,
                re.I | re.M,
            )
            if len(steps) < 2 or not check:
                return None
            phases.append(int(phase[1]))
    if title and phases == [1, 2, 3, 4, 5]:
        return title[1].strip()
    return None


def _course_text(text: str) -> str:
    # Ignore Markdown styling and provider variations in punctuation, preserving words.
    words = re.findall(r"\w+", unescape(text).casefold().replace("&", " and "))
    return " " + " ".join(words) + " "


async def evaluate_manufacturing_projects(state: PipelineState) -> ProjectCheck:
    """Use the selected courses from the synthetic manufacturing case and return brief evidence."""
    step = importlib.import_module("app.pipeline_one.07_generate_projects.logic")
    result = await step.generate_projects(state, record_ledger=False)
    return check_project_output(state, result.project_one_md, result.project_two_md)


def check_project_output(state: PipelineState, showcase: str, learning: str) -> ProjectCheck:
    showcase_title = _project_title(showcase)
    learning_title = _project_title(learning)
    learning_text = _course_text(learning)
    cited = None
    for title, covered in (
        (state.course_a_title, state.course_a_covered),
        (state.course_b_title, state.course_b_covered),
    ):
        if title and "bash" in (covered or []) and _course_text(title) in learning_text:
            cited = cited or title
            learning_text = learning_text.replace(_course_text(title), " ")
    showcase_skills = extract_skill_ids(showcase)
    checks = {
        "showcase_has_five_actionable_phases": bool(showcase_title),
        "learning_has_five_actionable_phases": bool(learning_title),
        "cites_selected_course_for_bash": bool(cited),
        "bash_is_a_gap": "bash" in (state.missing_ids or []),
        "practices_bash_outside_title": "bash" in extract_skill_ids(learning_text),
        "showcase_avoids_bash": "bash" not in showcase_skills,
        "showcase_uses_resume_skill": bool(
            showcase_skills.intersection(state.resume_skill_ids or [])
        ),
    }
    return {
        "showcase_title": showcase_title,
        "learning_title": learning_title,
        "showcase_phases": re.findall(r"^#{1,4}[ \t]+(Phase \d+[^\n]*)", showcase, re.I | re.M),
        "learning_phases": re.findall(r"^#{1,4}[ \t]+(Phase \d+[^\n]*)", learning, re.I | re.M),
        "cited_course": cited,
        "checks": checks,
        "passed": all(checks.values()),
    }
