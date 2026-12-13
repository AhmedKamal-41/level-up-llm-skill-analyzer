"""Step 06 output contract."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.common.prose import ReportProse


class CoursePick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str
    skill_id: str
    course_evidence: str
    job_evidence: str


class CourseDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Candidate-specific field names come from the shortlist. Validate each choice separately.
    selections: list[object]


SelectionMethod = Literal["model", "coverage", "fallback", "empty"]


class SelectResult(BaseModel):
    course_selection_method: SelectionMethod
    course_reasons: dict[str, ReportProse]
    course_role_topics: dict[str, list[str]]
    course_a_id: uuid.UUID | None
    course_b_id: uuid.UUID | None
    course_a_title: str | None
    course_b_title: str | None
    # The missing skills each chosen course actually teaches - feeds step 07.
    course_a_covered: list[str]
    course_b_covered: list[str]
