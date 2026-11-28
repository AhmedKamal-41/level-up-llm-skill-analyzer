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
    cited_course: str | None
    passed: bool


def _project_title(markdown: str) -> str | None:
    title = re.search(r"^#{1,2}[ \t]+([^\n]{3,180})$", markdown, re.M)
    phases = set(re.findall(r"^#{2,4}\s+Phase\s+([123])\b", markdown, re.I | re.M))
    if title and phases == {"1", "2", "3"} and len(markdown.split()) >= 40:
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
    showcase = result.project_one_md
    learning = result.project_two_md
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
    return {
        "showcase_title": showcase_title,
        "learning_title": learning_title,
        "cited_course": cited,
        "passed": bool(
            showcase_title and learning_title and cited
            and "bash" in (state.missing_ids or [])
            and "bash" in extract_skill_ids(learning_text)
            and "bash" not in showcase_skills
            and showcase_skills.intersection(state.resume_skill_ids or [])
        ),
    }
