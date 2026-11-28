"""Step 04 logic — compare the two skill sets and score the fit (design §8 step 4).

matched = resume ∩ jd, missing = jd − resume. Missing skills are sorted by
priority_rank ascending (languages first, techniques last) so the UI shows the most
foundational gaps first. A fully classified JD uses the original 2:1 required/preferred
fit. Other postings use overall JD skill coverage.
"""

from app.common.errors import PipelineStepError
from app.nlp.requirements import classify_requirements
from app.nlp.skill_identity import is_evidence_skill
from app.nlp.taxonomy import get_priority_rank

from .schemas import GapResult

# Either side being empty means a junk upload or a soft-skills-only JD — and an empty
# JD set would also divide by zero below.
NO_SKILLS = (
    "we couldn't find technical skills — make sure the resume and the job "
    "description name specific tools, languages, or practices such as SQL or unit testing."
)


def analyze_gap(resume_skill_ids: list[str], jd_skill_ids: list[str], jd_text: str) -> GapResult:
    resume = set(resume_skill_ids)
    jd = set(jd_skill_ids)
    if not resume or not jd:
        raise PipelineStepError(NO_SKILLS)

    matched = resume & jd
    missing = jd - resume
    # Report-only skills have no catalog priority. Keep them after ranked skills.
    missing_sorted = sorted(
        missing,
        key=lambda key: (float("inf") if is_evidence_skill(key) else get_priority_rank(key), key),
    )
    groups = classify_requirements(jd_text, jd)
    score = groups.overall(matched) if groups else 100 * len(matched) / len(jd)
    return GapResult(
        matched_ids=sorted(matched),
        missing_ids=missing_sorted,
        fit_score=round(score),
        requirement_groups=groups,
    )
