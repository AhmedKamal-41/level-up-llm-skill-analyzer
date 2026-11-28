"""Evidence checks for the showcase project, which must be buildable with current skills."""

import re
from pathlib import Path

from app.nlp.matcher import extract_skill_ids
from app.nlp.taxonomy import get_skill_by_id

_FALLBACK = (Path(__file__).with_name("prompts") / "project_showcase_fallback.txt").read_text()
_STACK = re.compile(r"(?im)^(?:#{1,6}[ \t]+|\*\*)(?:\*\*)?tech(?:nology)? stack\b")
_HEADING = re.compile(r"(?m)^#{1,6}\s")
# Specific commands, filenames and derivatives that directly require either platform.
_DOCKER = re.compile(r"\b(?:dockerfiles?|dockerized?|dockerizing|dockerd)\b|\.dockerignore", re.I)
_KUBERNETES = re.compile(r"\b(?:kubectl|kubeconfig|kubelet|kubeadm)\b", re.I)


def mentioned_skills(text: str) -> set[str]:
    skills = extract_skill_ids(text)
    if _DOCKER.search(text) or "dockerfile" in skills:
        skills.add("docker")
    if _KUBERNETES.search(text) or "helm" in skills:
        skills.add("kubernetes")
    return skills


def role_context(jd: str, missing: set[str]) -> str:
    # Drop qualification clauses containing gaps. Preserve role and business
    # responsibilities without asking the showcase model to solve a training problem.
    clauses = re.split(r"(?:\n+|;\s*|(?<=[.!?])\s+)", jd)
    return "\n".join(
        clause.strip()
        for clause in clauses
        if clause.strip() and not mentioned_skills(clause) & missing
    )


def violations(draft: str, missing: set[str], resume: set[str]) -> set[str]:
    rejected = mentioned_skills(draft) & missing
    stack_heading = _STACK.search(draft)
    if stack_heading:
        section = _HEADING.split(draft[stack_heading.end() :], maxsplit=1)[0]
        # A named dependency can appear after a category label ("Storage: Redis")
        # or in the description of the main technology.
        rejected.update(extract_skill_ids(section) - resume)
    return rejected


def fallback(resume_ids: list[str], matched_ids: list[str], missing: set[str]) -> str:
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
        if skill_id in resume and skill and not mentioned_skills(skill.canonical_name) & missing:
            available.append(skill)
        if len(available) == 3:
            break
    lead = available[0].canonical_name if available else "Work sample"
    fit = (
        f"{lead} occurs in both your résumé and the posting."
        if available and available[0].id in matched_ids
        else "This example demonstrates transferable strengths already on your résumé."
    )
    stack_lines = [f"- **{s.canonical_name}** — {uses[s.category]}." for s in available]
    stack = "\n".join(stack_lines) or "Use a familiar skill to construct the example."
    draft = _FALLBACK.format(lead=lead, fit=fit, stack=stack).strip()
    if not violations(draft, missing, resume):
        return draft
    # Unusual names can overlap taxonomy entries across word boundaries. In that
    # case keep the full exercise and remove the ambiguous names.
    neutral = _FALLBACK.format(
        lead="Work sample",
        fit="Demonstrate a repeatable piece of work relevant to the role.",
        stack="Choose one familiar skill for constructing the example.",
    ).strip()
    if violations(neutral, missing, resume):
        raise ValueError("showcase fallback includes an unverified skill")
    return neutral
