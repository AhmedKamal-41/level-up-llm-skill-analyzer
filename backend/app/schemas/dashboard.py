"""The editable skill profile. Categories hold canonical IDs, and skill_names
provides their display labels from the same taxonomy. PATCH accepts IDs only.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class DashboardResponse(BaseModel):
    # The resume the profile was last extracted from. None until Phase 4 populates
    # the extracted partition (resume upload); manual-only profiles have no resume.
    last_updated_from: str | None
    last_updated_at: str | None  # yyyy-mm-dd, the most recent skill change
    skills_by_category: dict[str, list[str]]
    skill_names: dict[str, str]  # canonical labels keyed by the same ids


class DashboardPatchRequest(BaseModel):
    # Skill ids to add or remove; either choice survives a resume refresh. Both
    # default to empty so a caller can send just one side.
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


class DashboardPlan(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    fit_score: int


class DashboardInsights(BaseModel):
    saved_plan_count: int
    recent_plans: list[DashboardPlan]
