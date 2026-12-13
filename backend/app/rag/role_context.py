"""Extract course subject evidence from a posting and from provider course content.

A family is evidence about the work being done. Common languages, company names,
and generic words such as "engineer", "data", and "automation" never establish
an occupational subject by themselves.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

from app.nlp.matcher import extract_skill_ids
from app.nlp.taxonomy import get_skill_by_id

# Unambiguous activity phrases and specialist terms, rather than employer/title exclusions.
_SUBJECTS = {
    "software engineering": (
        r"software (?:engineer(?:ing)?|developer|development)|software (?:design|architecture)|"
        r"application development|code reviews?|refactoring"
    ),
    "data science": r"data scien(?:ce|tist[s]?)|predictive model(?:ing|ling)",
    "software testing": (
        r"(?:software|hardware|firmware|manufacturing|integration|system|unit|functional|"
        r"end.to.end|automated|performance|regression|browser|web|scenario|visual) test(?:ing|s)?|"
        r"test (?:automation|software|"
        r"engineering|frameworks?|equipment)|test[- ]driven|quality assurance|sdet|pytest|selenium|"
        r"playwright|junit|testing frameworks?|qa automation|browser automation|"
        r"(?:web|browser) automation testing|test(?:ing)? browser workflows?"
    ),
    "hardware systems": (
        r"embedded|firmware|hardware|microcontrollers?|board bring.up|manufacturing test|i[2²]c|"
        r"pcie|pci express|ipmi|redfish|device drivers?|bare metal|systems programming|computer "
        r"architecture|fpga(?:s)?"
    ),
    "systems administration": (
        r"linux|unix|powershell|systems? administrat(?:ion|or)|operating systems?|"
        r"systems? scripting|linux diagnostics|server administration|user and group administration"
    ),
    "network protocols": (
        r"network(?:ing| protocols?| engineer(?:ing)?| programming| administration)|"
        r"tcp(?:/ip)?|udp|"
        r"sockets?|packet (?:capture|routing)|routing protocols?|computer networks?"
    ),
    "data engineering": (
        r"data engineer(?:ing)?|data pipelines?|etl|elt|airflow|kafka|data warehouse[s]?|"
        r"data warehousing|apache spark|pyspark|hadoop|dbt|stream processing"
    ),
    "machine learning": (
        r"machine learning|deep learning|model train(?:ing)?|train(?:ing)? models|mlops|"
        r"neural networks?|generative ai|(?:large )?language models?|llms?|rag|pytorch|tensorflow"
    ),
    "business automation": (
        r"business process automation|robotic process automation|workflow automation|"
        r"power automate|zapier|uipath|salesforce automation"
    ),
    "digital marketing": (
        r"digital marketing|marketing (?:campaigns?|automation|analytics)|search engine "
        r"optimi[sz]ation|google ads|social media marketing"
    ),
    "financial analysis": (
        r"quantitative finance|financial (?:model(?:ing|ling)|analysis|markets?)|"
        r"algorithmic trading|portfolio management|credit risk"
    ),
    "data analysis": (
        r"data analy(?:st|sis|tics)|business intelligence|analytics dashboard[s]?|power bi|tableau|"
        r"data visuali[sz]ation|statistical analysis"
    ),
    "web development": (
        r"(?:web|front.?end|back.?end|full.?stack) (?:developer|engineer|development)|"
        r"web (?:applications?|services?)|rest(?:ful)? apis?|react(?:js|\.js)?|angular|"
        r"vue(?:\.js)?|django|asp\.net|spring boot|fastapi"
    ),
    "cloud infrastructure": (
        r"cloud (?:engineer|architect|infrastructure|computing)|devops|site reliability|"
        r"software deployment|release pipelines?|"
        r"infrastructure as code|kubernetes|terraform|docker|container orchestration|ci/cd"
    ),
    "game development": (
        r"game (?:development|developer|engine|programming|programmer|design|mechanics)|"
        r"video games?|unity(?:3d)?|unreal engine|godot"
    ),
    "mobile development": (
        r"mobile (?:app(?:lication)?s?|developer|engineer|development)|ios|android|react native|"
        r"flutter|swiftui"
    ),
    "information security": (
        r"cybersecurity|cyber security|information security|security (?:engineer|operations)|"
        r"penetration testing|threat detection|vulnerability management|network security"
    ),
}
_PATTERNS = {
    topic: re.compile(rf"(?<!\w)(?:{terms})(?!\w)", re.I) for topic, terms in _SUBJECTS.items()
}
_ADMIN = re.compile(
    r"^(?:(?:about|why) (?:us|our company|the company)|who we are|our (?:company|mission|values)|"
    r"(?:pay|salary|compensation|benefits|rewards|perks|equal opportunity|diversity|"
    r"workplace accommodations|privacy notice|applicant privacy))\b",
    re.I,
)
_WORK = re.compile(
    r"^(?:about (?:the role|the position|this role)|job (?:summary|description|duties)|"
    r"responsibilities|what you(?:.ll| will) do|qualifications?|requirements?|"
    r"preferred|minimum qualifications|what you(?:.ll| will) bring)\b",
    re.I,
)
_AD_COPY = re.compile(
    r"\b(?:equal opportunity employer|reasonable accommodation|pay range|salary range|"
    r"our mission is|we are a leading|is a (?:global )?leader in|"
    r"401\s*\(k\)|health insurance|comprehensive benefits|base salary|"
    r"without regard to|paid time off)\b",
    re.I,
)
_TITLE_LABEL = re.compile(r"^(?:job title|position title|role title|position)\s*:\s*", re.I)
_TITLE = re.compile(
    r"\b(?:engineer|engineering|developer|architect|analyst|scientist|technician|tester|"
    r"administrator|designer|specialist|manager|programmer|sdet|intern)\b",
    re.I,
)
_TITLE_END = re.compile(
    r"\b(?:engineer|developer|architect|analyst|scientist|technician|tester|administrator|"
    r"designer|specialist|manager|programmer|sdet|intern)(?:\s+(?:i{1,3}|[1-5]))?$",
    re.I,
)
_QUALIFICATION = re.compile(
    r"\b(?:degrees?|bachelor.s|master.s|ph\.?d|years? of experience|years? of software|"
    r"related field|equivalent experience)\b",
    re.I,
)
_ACTION = re.compile(
    r"\b(?:build|develop|design|maintain|implement|automate|test|validate|integrate|"
    r"debug|verify|deploy|support|analyze|operate|create|monitor|optimize|diagnose)\w*\b",
    re.I,
)
_SENTENCE = re.compile(r"\n+|(?<=[.!?;])\s+")


@dataclass(frozen=True)
class RoleContext:
    text: str
    topics: frozenset[str]
    title: str = ""

    @property
    def duties(self) -> str:
        return self.text.partition("\n")[2] if self.title else self.text


def _topics(text: str) -> frozenset[str]:
    return frozenset(topic for topic, pattern in _PATTERNS.items() if pattern.search(text))


@lru_cache(maxsize=128)
def _gap_names(gaps: frozenset[str]) -> re.Pattern[str]:
    names = set(gaps)
    for gap in gaps:
        skill = get_skill_by_id(gap)
        if skill:
            names.update((skill.canonical_name, *skill.aliases))
    # Preserve the work around the tool ("run regression tests using Playwright").
    terms = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(r"(?<![\w+#])(?:" + terms + r")(?![\w+#])", re.I)


def work_topics(text: str, gaps: frozenset[str]) -> frozenset[str]:
    """Occupational evidence that survives removing the reported missing skills."""
    return _topics(_gap_names(gaps).sub(" ", text) if gaps else text)


def extract_role_context(jd_text: str, *, full_duties: bool = False) -> RoleContext:
    """Extract working context, compact for embeddings or complete for verifying job quotes."""
    title = ""
    statements: list[str] = []
    section = "intro"
    for raw in _SENTENCE.split(jd_text):
        line = raw.strip(" \t•*–\u2014-")
        if not line:
            continue
        if _ADMIN.match(line):
            section = "admin"
            continue
        if _WORK.match(line):
            section = "work"
        if section == "admin" or _AD_COPY.search(line):
            continue
        if _QUALIFICATION.search(line) or _WORK.fullmatch(line):
            continue
        # Job boards concatenate the employer, location and requisition to a title.
        # A title such as "Test Software Developer" can legitimately begin with a verb.
        title_line = _TITLE_LABEL.sub("", line)
        title_part = re.split(r"\s+(?:[|–\u2014-]|at)\s+|\s*\|\s*", title_line, maxsplit=1)[
            0
        ].strip()
        if (
            not title
            and (section == "intro" or title_line != line)
            and len(title_part.split()) <= 12
            and (
                _TITLE_END.search(title_part)
                or (_TITLE.search(title_part) and not _ACTION.match(line))
            )
        ):
            title = title_part
        elif len(line.split()) >= 3 and (
            section == "work" or _ACTION.search(line) or _topics(line)
        ):
            statements.append(line if full_duties else line[:350])
        if not full_duties and len(statements) >= 18:
            break
    text = "\n".join(filter(None, [title, *statements]))
    if not full_duties:
        text = text[:2200]
    return RoleContext(text=text, topics=_topics(text), title=title)


def course_relevance(
    role: RoleContext | None,
    title: str,
    description: str | None,
    covered: frozenset[str],
) -> tuple[str, ...] | None:
    """None rejects a specialist mismatch; an empty tuple is transferable/unknown."""
    if not role or not role.text:
        return ()
    # The subject precedes its implementation tools in common catalog titles:
    # "ETL on Linux with Bash" teaches ETL, not general Linux administration.
    main_title = re.split(r"\s+(?:with|using|on|via)\s+", title, maxsplit=1, flags=re.I)[0]
    title_topics = _topics(main_title) or _topics(title)
    title_skills = extract_skill_ids(title)
    body_topics = _topics(description or "")
    # For a named specialist course, a single supporting technology or generic
    # exercise in the description cannot turn it into a course in a different field.
    primary = title_topics or body_topics
    overlap = primary & role.topics
    if overlap:
        return tuple(sorted(overlap))
    # An explicitly requested specialist subject stays relevant across domains.
    # A general language by itself cannot override a specialist mismatch.
    explicit_specialty = any(
        _topics(skill.replace("-", " ")) for skill in extract_skill_ids(main_title) & covered
    )
    if explicit_specialty:
        return ()
    # Linux is often the environment for a general shell scripting course, not
    # its occupation. Preserve a portable foundation even when the job lists
    # Bash without declaring a systems profession.
    if (
        title_topics == {"systems administration"}
        and covered & {"bash", "shell", "shell-script"}
        and re.search(r"\b(?:bash|shell script(?:s|ing)?|shell program(?:s|ming)?)\b", title, re.I)
    ):
        return ()
    if title_topics:
        return None
    # A dedicated course titled for the gap can be an appropriate foundation
    # even if its exercises use a specialist example from a different domain.
    if body_topics and not (title_skills & covered):
        return None
    # An unrecognized specialist field need not be added to a growing taxonomy
    # of occupations. In a "skill for [application]" title, require the named
    # application to be supported by the job or be generic to learning that skill.
    application = re.search(r"\s+(?:for|applied to)\s+(.+)", title, re.I)
    if application and not title_topics and not body_topics:
        audience = application.group(1).lower()
        generic = re.search(
            r"^(?:(?:complete|absolute|total) )?(?:beginners?|everybody|everyone|"
            r"developers?|programmers?|professionals?|intermediate users?|advanced users?|"
            r"everyday (?:use|tasks))\b(?:\s*[:–\u2014-].*)?$",
            audience,
        )
        terms = {
            word
            for word in re.findall(r"[a-z]{4,}", audience)
            if word not in {"with", "your", "work", "from", "using", "practical", "introduction"}
        }
        if (
            not generic
            and terms
            and not any(re.search(rf"\b{re.escape(term)}\b", role.text, re.I) for term in terms)
        ):
            return None
    return ()
