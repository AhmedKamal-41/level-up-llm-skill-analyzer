"""Evidence checks for the showcase project, which must be buildable with current skills."""

import re
from pathlib import Path

from app.nlp.evidence_context import evidence_is_affirmative
from app.nlp.matcher import extract_skill_ids
from app.nlp.skill_identity import evidence_name, is_evidence_skill, literal_skill_match
from app.nlp.taxonomy import get_skill_by_id
from app.rag.role_context import RoleContext

_FALLBACK = (Path(__file__).with_name("prompts") / "project_showcase_fallback.txt").read_text()
_STACK = re.compile(r"(?im)^(?:#{1,6}[ \t]+|\*\*)(?:\*\*)?tech(?:nology)? stack\b")
_HEADING = re.compile(r"(?m)^#{1,6}\s")
# Specific commands, filenames and derivatives that directly require either platform.
_DOCKER = re.compile(r"\b(?:dockerfiles?|dockerized?|dockerizing|dockerd)\b|\.dockerignore", re.I)
_KUBERNETES = re.compile(r"\b(?:kubectl|kubeconfig|kubelet|kubeadm)\b", re.I)
_ACTION = re.compile(
    r"\b(?:build|maintain|develop|create|implement|deliver|design|write|sync|synchroni[sz]e|"
    r"integrate|automate|monitor|test|validate|verify|diagnose|debug|check|update|reconcile|"
    r"compare|track|document|troubleshoot|improve|analy[sz]e|keep|process|handle)\b",
    re.I,
)
_TOOL_CLAUSE = re.compile(r"(,\s*|\s+(?:using|with|via|in order to|to|in)\s+)", re.I)
_PHASE = re.compile(r"^#{1,6}\s+(?:phase|step)\s+\d+\b", re.I)
_DEPENDENCY_CUE = re.compile(
    r"\b(?:use|using|with|install|configure|import|open|run|"
    r"(?:tool|framework|library|client)\s+(?:like|such as))\s+(?:the\s+)?",
    re.I,
)
_PRODUCT_CATEGORIES = {"framework", "library", "tool", "database", "cloud", "devops"}
_EF_CORE = re.compile(r"\b(?:Entity\s*Framework\s*Core|EF\s*Core)\b", re.I)
_EF_NAME = "Entity Framework Core"


def mentioned_skills(text: str, local_ids: set[str] | None = None) -> set[str]:
    skills = extract_skill_ids(text)
    skills.update(
        key
        for key in local_ids or ()
        if is_evidence_skill(key) and literal_skill_match(text, evidence_name(key))
    )
    if _DOCKER.search(text) or "dockerfile" in skills:
        skills.add("docker")
    if _KUBERNETES.search(text) or "helm" in skills:
        skills.add("kubernetes")
    return skills


def additional_resume_tools(resume_text: str) -> list[str]:
    # EF Core has no taxonomy entry. Handle it only in project generation, where
    # an explicit résumé mention is required to recommend it as a dependency.
    return (
        [_EF_NAME]
        if any(
            evidence_is_affirmative(resume_text, m[0], "resume")
            for m in _EF_CORE.finditer(resume_text)
        )
        else []
    )


def _phase_dependencies(draft: str) -> set[str]:
    """Recognize named products the instructions ask someone to use."""
    dependencies: set[str] = set()
    in_phase = False
    for line in draft.splitlines():
        if _HEADING.match(line):
            in_phase = bool(_PHASE.match(line))
        if not in_phase:
            continue
        if _EF_CORE.search(line):
            dependencies.add(_EF_NAME)
        for cue in _DEPENDENCY_CUE.finditer(line):
            raw = line[cue.end() :]
            reference = raw.lstrip("*`")
            for skill_id in extract_skill_ids(reference):
                skill = get_skill_by_id(skill_id)
                if not skill or skill.category not in _PRODUCT_CATEGORIES:
                    continue
                names = (skill.canonical_name, *skill.aliases)
                if raw.startswith("`"):
                    names = (*names, skill.id)
                for name in names:
                    # In prose, "react" can be a verb. Use the product's spelling
                    # for single words; retain aliases such as "pgAdmin 4".
                    flags = re.I if " " in name else 0
                    if re.match(re.escape(name) + r"(?![\w+#])", reference, flags):
                        dependencies.add(skill_id)
                        break
    return dependencies


def role_context(jd: str, missing: set[str]) -> str:
    # A duty such as "reconcile offline orders using Swift" still tells us what
    # to build even when Swift is a gap. Retain its verb and object verbatim.
    retained = []
    for clause in re.split(r"(?:\n+|;\s*|(?<=[.!?])\s+)", jd.strip()):
        if not mentioned_skills(clause, missing) & missing:
            retained.append(clause.strip())
            continue
        parts = _TOOL_CLAUSE.split(clause)
        duty = ""
        for separator, part in zip(["", *parts[1::2]], parts[::2], strict=True):
            if mentioned_skills(part, missing) & missing:
                if _ACTION.search(duty) and len(duty.split()) >= 3:
                    retained.append(duty.strip())
                duty = ""
            else:
                duty = duty + separator + part if duty else part
        if _ACTION.search(duty) and len(duty.split()) >= 3:
            retained.append(duty.strip())
    return "\n".join(retained)


def violations(draft: str, missing: set[str], resume: set[str]) -> set[str]:
    rejected = mentioned_skills(draft, missing) & missing
    phase_tools = _phase_dependencies(draft)
    # The dotnet SDK runs an ASP.NET Core app. Optional packages such as EF Core
    # still need separate evidence.
    if "asp-net-core" in resume:
        phase_tools.discard("dotnet")
    rejected.update(phase_tools - resume)
    stack_heading = _STACK.search(draft)
    if stack_heading:
        section = _HEADING.split(draft[stack_heading.end() :], maxsplit=1)[0]
        # A named dependency can appear after a category label ("Storage: Redis")
        # or in the description of the main technology.
        rejected.update(extract_skill_ids(section) - resume)
        if _EF_CORE.search(section) and _EF_NAME not in resume:
            rejected.add(_EF_NAME)
    return rejected


def fallback(
    resume_ids: list[str], matched_ids: list[str], missing: set[str], role: RoleContext
) -> str:
    """A buildable work sample with verifiable steps when the generated drafts fail review."""
    available = []
    uses = {
        "language": "implement the core operation and its checks",
        "framework": "structure the workflow around a single user action",
        "database": "store the sample inputs and observed results",
        "library": "implement the operation on the sample inputs",
        "cloud": "run the sample in a small isolated environment",
        "devops": "set up the workspace and make each run repeatable",
        "technique": "define the method and apply it to the examples",
        "tool": "produce and inspect the finished work sample",
    }
    resume = set(resume_ids)
    for skill_id in dict.fromkeys([*matched_ids, *resume_ids]):
        skill = get_skill_by_id(skill_id)
        if skill_id not in resume:
            continue
        if skill:
            name, use = skill.canonical_name, uses[skill.category]
        elif is_evidence_skill(skill_id):
            name, use = evidence_name(skill_id), "produce and inspect the finished work sample"
        else:
            continue
        if not mentioned_skills(name, missing) & missing:
            available.append((skill_id, name, use))
        if len(available) == 3:
            break
    lead = available[0][1] if available else "Work sample"
    fit = (
        f"{lead} occurs in both your résumé and the posting."
        if available and available[0][0] in matched_ids
        else "This example demonstrates transferable strengths already on your résumé."
    )
    stack_lines = [f"- **{name}** — {use}." for _, name, use in available]
    stack = "\n".join(stack_lines) or "Use a familiar skill to construct the example."
    duty = next(
        (
            line
            for line in role_context(role.duties, missing).splitlines()
            if _ACTION.search(line) and mentioned_skills(line) <= resume
        ),
        "",
    )
    # The posting is untrusted text. Escape Markdown when quoting a duty or title.
    label = duty or (role.title if mentioned_skills(role.title) <= resume else "")
    quoted = re.sub(r"([\\`*_\[\]<>])", r"\\\1", label).strip()
    role_note = ""
    if quoted:
        role_note = (
            f"Use this job duty to pick the example you will build: “{quoted}”"
            if duty
            else f"Choose a sample request someone in the {quoted} role would handle."
        )
    draft = _FALLBACK.format(lead=lead, fit=fit, stack=stack, role_note=role_note).strip()
    if not violations(draft, missing, resume):
        return draft
    # Unusual names can overlap taxonomy entries across word boundaries. In that
    # case keep the full exercise and remove the ambiguous names.
    neutral = _FALLBACK.format(
        lead="Work sample",
        fit="Demonstrate a repeatable piece of work relevant to the role.",
        stack="Choose one familiar skill for constructing the example.",
        role_note="",
    ).strip()
    if violations(neutral, missing, resume):
        raise ValueError("showcase fallback includes an unverified skill")
    return neutral
