"""Teachability-filtered skill chips and their overlap count for the jobs list."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.nlp.taxonomy import get_skill_by_id


class SkillRef(BaseModel):
    id: str
    display_name: str
    category: str


class JobMatch(BaseModel):
    id: uuid.UUID
    company: str
    title: str
    location: str | None
    url: str
    posted_at: str  # Source update date (yyyy-mm-dd).
    first_published_at: datetime | None
    experience_level: str | None
    overlap: int  # skills the user has that this posting wants
    matched_skills: list[SkillRef]
    missing_skills: list[SkillRef]


def skill_refs(skill_ids: list[str]) -> list[SkillRef]:
    return [
        SkillRef(id=skill.id, display_name=skill.canonical_name, category=skill.category)
        for skill_id in skill_ids
        if (skill := get_skill_by_id(skill_id)) is not None
    ]
