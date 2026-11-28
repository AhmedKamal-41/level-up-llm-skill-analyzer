"""Resolve learning-project course references against the selected catalog records."""

import re
from typing import TypedDict

from app.nlp.matcher import extract_skill_ids
from app.nlp.taxonomy import get_surface_to_id_map


class LearningCourse(TypedDict):
    ref: str
    title: str
    covers: list[str]


_REFERENCE = re.compile(r"\[\[\s*course\s*:\s*([^\]\n]*)\]\]", re.I)
_REPEAT = re.compile(r"(\[\[course:\d+\]\])(?:[ \t]*[,;]?[ \t]*\1)+", re.I)
_OUTER_FENCE = re.compile(r"^\s*```(?:markdown)?\s*\n([\s\S]*?)\n```\s*$", re.I)


def resolve_references(markdown: str, courses: list[LearningCourse]) -> str:
    """Render verified references and give every remaining course-backed gap a practice check."""
    # Run before adding a Markdown section, so a model-wrapped answer stays renderable.
    outer_fence = _OUTER_FENCE.fullmatch(markdown)
    if outer_fence:
        markdown = outer_fence[1]
    if not courses:
        return _REFERENCE.sub("the self-directed exercise", markdown)

    by_ref = {course["ref"]: course for course in courses}
    surfaces = get_surface_to_id_map()
    skill_names = {
        course["ref"]: {surfaces.get(name.casefold(), name): name for name in course["covers"]}
        for course in courses
    }
    practiced: set[str] = set()

    def render_line(line: str) -> str:
        plain = line
        for course in courses:
            plain = plain.replace(course["title"], "")
        line_skills = extract_skill_ids(_REFERENCE.sub("", plain))

        def replace(match: re.Match[str]) -> str:
            ref = f"[[course:{match[1].strip()}]]"
            course = by_ref.get(ref)
            if course and (taught := line_skills.intersection(skill_names[ref])):
                practiced.update(taught)
                return course["title"]
            return "the project exercise"

        # Accept an exact title the model wrote directly when the activity names its skill.
        for course in courses:
            if course["title"] in line:
                practiced.update(line_skills.intersection(skill_names[course["ref"]]))
        return _REFERENCE.sub(replace, _REPEAT.sub(r"\1", line))

    lines = [render_line(line) for line in markdown.splitlines()]
    checks = []
    for course in courses:
        remaining = {k: v for k, v in skill_names[course["ref"]].items() if k not in practiced}
        if remaining:
            skills = ", ".join(remaining.values())
            checks.append(
                f"- **{course['title']}** — Apply {skills} to a small extension of a phase above."
            )
            practiced.update(remaining)
    if checks:
        lines.extend(
            [
                "",
                "### Course practice checks",
                "",
                *checks,
                "",
                "For each skill, save one example input and its expected result. "
                "Run the extension, change the input to exercise an edge case, and record "
                "both results beside your expectations in the project README.",
            ]
        )
    return "\n".join(lines)
