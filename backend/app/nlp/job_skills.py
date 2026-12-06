"""Job matches only use canonical skills a course in the current catalog teaches."""

from sqlalchemy import Select, String, any_, literal, select
from sqlalchemy.dialects.postgresql import ARRAY

from app.models import CourseSkill
from app.nlp.taxonomy import CONTEXT_ONLY_SKILL_IDS, get_skill_index

# These integrations are outside the skills SkillBridge teaches, including when
# an imported course carries an overly broad or incorrect tag.
# The catalog's Databricks Genie tag does not teach the taxonomy's Genie language.
_EXCLUDED = CONTEXT_ONLY_SKILL_IDS | {"genie", "workday", "oba", "opa", "salesforce", "sftp"}


def teachable_skill_ids() -> Select[tuple[str]]:
    # One array parameter keeps the SQL stable as the taxonomy grows. Restricting
    # to the canonical file also covers legacy IDs that remain in a database.
    canonical_ids = sorted(get_skill_index().keys() - _EXCLUDED)
    allowed = literal(canonical_ids, type_=ARRAY(String))
    return select(CourseSkill.skill_id).where(CourseSkill.skill_id == any_(allowed))
