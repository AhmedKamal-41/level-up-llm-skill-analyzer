"""Scope technical mentions to the applicant's experience or the job's requirements."""

import re
from collections.abc import Iterator
from typing import Literal

from app.nlp.matcher import extract_assessable_skill_ids

EvidenceSide = Literal["resume", "jd"]

# Keep commas within technology lists ("never used Java, Kotlin or Swift").
# Start a new clause at a contrast, a new subject or a new affirmative action.
_BOUNDARY = re.compile(
    r"[;\n•]+|(?<=[.!?])\s+|\s*\b(?:but(?!\s+also\b)|however|whereas|while)\b\s*|"
    r",?\s+(?=(?:and\s+)?(?:I|we|they|another team|a separate team)\s+)|"
    r",?\s+and\s+(?=(?:have never|never|have used|used|built|wrote|implemented|maintained)\s+)|"
    r",\s*(?!(?:and|or)\s)(?=(?:[^,;\n]{1,42}?\s+)is\s+(?:not\s+)?(?:required|preferred)\b)|"
    r",\s*(?=(?:no (?:experience|knowledge)|not\s+(?!only\b)))",
    re.I,
)
_OTHER_OWNER = re.compile(
    r"^(?:and\s+)?(?:another|a separate|the other|a different|other)\s+(?:\w+\s+){0,2}"
    r"(?:team|department|vendor|contractor)s?\s+"
    r"(?:(?:had|has|was|were|still|exclusively|also)\s+){0,2}"
    r"(?:use[ds]?|own(?:s|ed)?|maintain(?:s|ed)?|operat(?:e[ds]?|ing)|"
    r"handl(?:e[ds]?|ing)|manag(?:e[ds]?|ing)|work(?:s|ed)?\s+with|responsible\s+for)\b",
    re.I,
)
_NEGATIVE_USE = re.compile(
    r"\b(?:never|(?:do|did|have|has)\s+not|(?:do|did|have|has)n['’]t)\s+"
    r"(?:(?:personally|directly|previously|yet|actually|professionally)\s+)*"
    r"(?:use[ds]?|work(?:ed)?\s+(?:in|with|on)|learn(?:ed|t)?|touch(?:ed)?|"
    r"manage[ds]?|practice[ds]?|have\s+(?:any\s+)?experience)\b|"
    r"\b(?:no|without|lack(?:s|ed|ing)?)\s+(?:(?:prior|previous|hands[- ]on|direct)\s+)*"
    r"(?:experience|knowledge|exposure|familiarity)\s+(?:of|in|with|to)\b|"
    r"^no\s+[^,;.]{1,45}?\s+experience\b|"
    r"\b(?:not|never)\s+(?:familiar|experienced|proficient)\s+(?:in|with)\b",
    re.I,
)
_NOT_NEEDED = re.compile(
    r"\b(?:not|never)\s+(?:(?:strictly|currently|a|an)\s+)*"
    r"(?:required|requirement|mandatory|necessary|needed|used)\b|"
    r"\b(?:is|are)n['’]t\s+(?:required|mandatory|necessary|needed|used)\b|"
    r"\b(?:(?:do|does)\s+not|(?:do|does)n['’]t)\s+(?:require|need|use)\b|"
    r"^no\s+.{0,65}?\b(?:required|necessary|needed)\b|"
    r"\b(?:we(?:['’]re| are)\s+(?:retiring|decommissioning)|"
    r"(?:is|has been)\s+(?:retired|decommissioned))\b",
    re.I,
)
_PREFERENCE = r"(?:prefer(?:red)?|desir(?:ed|able)|nice[- ]to[- ]have|optional|a plus)"
# "Go is not required but is preferred" still names a hiring preference.
_OPTIONAL_AFTER = re.compile(
    rf"\s+(?:(?:is|are)\s+)?not\s+(?:required|mandatory|necessary)"
    rf"(?:\s*,?\s*(?:but|just|only|though)\s+|\s*,\s*)(?:(?:is|are)\s+)?{_PREFERENCE}\b",
    re.I,
)
_NOT_INSTEAD = re.compile(
    r"\s+(?:rather than|instead of|but not|and not)\s+|,\s*not\s+(?!only\b)|"
    r"\s+without\s+(?:(?:prior|previous|hands[- ]on|direct)\s+)*(?:experience|exposure)\b",
    re.I,
)
_ANDROID = re.compile(r"\b(?:Android|Kotlin|Jetpack)\b", re.I)
_ROOM_USE = re.compile(
    r"\b(?i:use|using|with|via|through)\s+Room\b|\bRoom\s+(?:DAO|entities|persistence)\b"
)


def _affirmative_clauses(text: str, side: EvidenceSide) -> Iterator[str]:
    if side == "jd":
        text = _OPTIONAL_AFTER.sub("", text)
    for sentence in _BOUNDARY.split(text):
        clause = _NOT_INSTEAD.split(sentence.strip(), maxsplit=1)[0].strip()
        if not clause or re.match(r"^not\s+(?!only\b)", clause, re.I):
            continue
        if _NEGATIVE_USE.search(clause) or _OTHER_OWNER.match(clause):
            continue
        if side == "jd" and _NOT_NEEDED.search(clause):
            continue
        yield clause


def affirmative_text(text: str, side: EvidenceSide) -> str:
    return "\n".join(_affirmative_clauses(text, side))


def evidence_is_affirmative(source_text: str, phrase: str, side: EvidenceSide) -> bool:
    """Require the proposed surface inside an affirmative clause, not a longer name."""
    words = phrase.strip().split()
    if not words:
        return False
    literal = r"\s+".join(re.escape(word) for word in words)
    pattern = re.compile(r"(?<![\w+#])" + literal + r"(?![\w+#])", re.I)
    return any(pattern.search(clause) for clause in _affirmative_clauses(source_text, side))


def assessed_skills(text: str, side: EvidenceSide) -> set[str]:
    evidence = affirmative_text(text, side)
    found = extract_assessable_skill_ids(evidence)
    if _ANDROID.search(evidence) and _ROOM_USE.search(evidence):
        found.add("android-room")
    return found
