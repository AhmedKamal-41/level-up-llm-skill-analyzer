"""Classify JD skills only when the posting supplies a reliable priority for each one."""

import re

from pydantic import BaseModel

from app.nlp.matcher import extract_skill_ids
from app.nlp.skill_identity import evidence_name, is_evidence_skill, literal_skill_match

_REQUIRED = r"required|minimum|basic|essential|mandatory|must[- ]haves?|requirements"
_PREFERRED = r"preferred|desired|desirable|nice[- ]to[- ]haves?|bonus|optional"
_HEADING = re.compile(
    rf"^(?P<label>{_REQUIRED}|{_PREFERRED})(?:\s+(?:technical\s+)?"
    r"(?:qualifications?|requirements?|experience|skills?|criteria|points?))*"
    r"(?:\s*[:–\u2014-]\s*|\s*$)",
    re.I,
)
# Inline markers describe their own clause, without assigning the next line a priority.
_INLINE = re.compile(
    rf"\b(?P<label>required|mandatory|must have|must know|{_PREFERRED}|a plus)\b", re.I
)
_NEGATED = re.compile(r"\b(?:not|never)\s+(?:strictly\s+)?(?:required|mandatory|preferred)\b", re.I)
_NEUTRAL = re.compile(
    r"^(?:responsibilities|what you.ll do|about (?:us|the (?:role|team|company))|"
    r"benefits|what we offer|compensation|our stack)\b",
    re.I,
)
_PREFERRED_LABEL = re.compile(rf"(?:{_PREFERRED}|a plus)$", re.I)
_BOUNDARY = re.compile(r"[\n;]+|(?<=[.!?])\s+|\s+(?=(?:preferred|required|optional)\s*:)", re.I)


class RequirementGroups(BaseModel):
    required: list[str]
    preferred: list[str]

    def overall(self, matched: set[str]) -> float:
        """V1 fit: weighted mean of nonempty bucket coverage, required:preferred = 2:1."""
        weighted_coverage = 0.0
        weights = 0
        for ids, weight in ((self.required, 2), (self.preferred, 1)):
            if ids:
                weighted_coverage += weight * len(matched.intersection(ids)) / len(ids)
                weights += weight
        return 100 * weighted_coverage / weights


def _bucket(label: str) -> str:
    return "preferred" if _PREFERRED_LABEL.fullmatch(label) else "required"


def classify_requirements(jd_text: str, jd_skill_ids: set[str]) -> RequirementGroups | None:
    buckets: dict[str, set[str]] = {"required": set(), "preferred": set()}
    report_labels = {key: evidence_name(key) for key in jd_skill_ids if is_evidence_skill(key)}
    section = None
    for raw in _BOUNDARY.split(jd_text):
        text = raw.strip().lstrip("•*-# \t")
        if not text:
            continue
        heading = _HEADING.match(text)
        if heading:
            section = _bucket(heading["label"])
            text = text[heading.end() :]
        elif _NEUTRAL.match(text) or text.endswith(":"):
            section = None
        skills = extract_skill_ids(text) & jd_skill_ids
        skills.update(
            key for key, label in report_labels.items() if literal_skill_match(text, label)
        )
        if not skills:
            continue
        # Mixed inline clauses cannot safely assign individual skills to priorities.
        labels = {_bucket(match["label"]) for match in _INLINE.finditer(text)}
        if _NEGATED.search(text) or len(labels) > 1:
            return None
        if heading and labels and section not in labels and len(skills) > 1:
            return None
        priority = next(iter(labels), section)
        if priority:
            buckets[priority].update(skills)

    # Omit the split on ambiguous input instead of guessing what an employer requires.
    if not jd_skill_ids or buckets["required"] | buckets["preferred"] != jd_skill_ids:
        return None
    return RequirementGroups(
        required=sorted(buckets["required"]),
        preferred=sorted(buckets["preferred"] - buckets["required"]),
    )
