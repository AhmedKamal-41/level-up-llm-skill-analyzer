"""Estimate a posting's target level from its title or stated experience requirements."""

import re
from typing import Literal

ExperienceLevel = Literal["intern", "new_grad", "junior", "mid", "senior", "lead"]

# A senior job may mention junior teammates, so title labels apply only to the title.
_TITLE_LEVELS: tuple[tuple[ExperienceLevel, str], ...] = (
    (
        "lead",
        r"\b(?:principal|distinguished|director|head of|vice president|VP)\b"
        r"|\bengineering manager\b|\bmanager(?:\s+of\s+|,\s*)"
        r"(?:software |data |systems )?engineering\b"
        r"|\bstaff\s+(?:[\w-]+\s+){0,3}(?:engineer|developer|scientist|designer|architect)\b"
        r"|\blead\b(?![ -]+(?:generation|development representative)\b)",
    ),
    ("senior", r"\b(?:senior|sr)\b"),
    ("intern", r"\b(?:intern(?:ship)?|co[ -]?op)\b"),
    (
        "new_grad",
        r"\b(?:new|recent|university|college)[ -]+grad(?:uate)?s?\b"
        r"|\bgraduate (?:software |program(?:me)?\b|engineer\b|developer\b|analyst\b|trainee\b)",
    ),
    (
        "junior",
        r"\b(?:junior|jr|entry[ -]level|early[ -]career)\b"
        r"|\bassociate (?:software |engineer\b|developer\b|analyst\b)",
    ),
    ("mid", r"\b(?:mid(?:dle)?[ -]level|intermediate)\b"),
)
# Prefer labels supplied by the employer. Numbered titles are a fallback.
_NUMBERED_ROLE = re.compile(
    r"\b(?:engineer|developer|scientist|analyst|designer)\s+(I{1,3}|IV|[1-4])\b", re.I
)
# Use the lower bound of a range and the largest required minimum across skills.
# "Our platform has been online for six years" does not express a qualification.
_YEARS = re.compile(
    r"\b(?P<years>\d{1,2})(?:\s*(?:[-–\u2014]|to)\s*\d{1,2})?\s*\+?\s*"
    r"years?['’]?\s+(?:of\s+)?"
    r"(?:(?:[\w/+-]+\s+){0,4}experience\b|(?:building|developing|working|designing|"
    r"leading|managing|supporting|writing|programming|scripting|as an?)\b)",
    re.I,
)
_SECTION = re.compile(
    r"\b(preferred qualifications?|nice[ -]to[ -]haves?|bonus (?:points|qualifications?)|"
    r"minimum qualifications?|required qualifications?|requirements|"
    r"what you(?:'|’)?ll (?:bring|need))\b",
    re.I,
)
_OPTIONAL_SECTION = re.compile(r"^(?:preferred|nice|bonus)", re.I)
_COMPANY_YEARS = re.compile(
    r"\b(?:our|the) (?:company|team|founders?) (?:has|have|brings?) (?:over |nearly |more than )?$",
    re.I,
)


def classify_job_experience(title: str, jd_text: str) -> ExperienceLevel | None:
    for level, pattern in _TITLE_LEVELS:
        if re.search(pattern, title, re.I):
            return level

    required_years: list[int] = []
    optional = False
    for segment in _SECTION.split(jd_text):
        if _SECTION.fullmatch(segment):
            optional = bool(_OPTIONAL_SECTION.match(segment))
        elif not optional:
            for match in _YEARS.finditer(segment):
                if _COMPANY_YEARS.search(segment[max(0, match.start() - 80) : match.start()]):
                    continue
                # "5 years of experience preferred" is not a required minimum.
                if re.match(
                    r"\s*(?:is\s+|are\s+)?(?:preferred|desirable|a plus)\b",
                    segment[match.end() :],
                    re.I,
                ):
                    continue
                required_years.append(int(match["years"]))
    if required_years:
        minimum = max(required_years)
        if minimum >= 5:
            return "senior"
        return "mid" if minimum >= 3 else "junior"

    numbered = _NUMBERED_ROLE.search(title)
    if numbered:
        rank = numbered[1].upper()
        if rank in {"1", "I"}:
            return "junior"
        return "mid" if rank in {"2", "II"} else "senior"
    return None
