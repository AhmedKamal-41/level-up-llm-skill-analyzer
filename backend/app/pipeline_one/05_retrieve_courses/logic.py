"""Retrieve the five closest courses eligible for the candidate's skill gaps."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.retriever import retrieve_course_ids
from app.rag.role_context import RoleContext

from .schemas import RetrieveResult

SHORTLIST_SIZE = 5


async def retrieve(
    session: AsyncSession,
    missing_skill_ids: list[str],
    role: RoleContext,
    *,
    query_vector: list[float] | None = None,
) -> RetrieveResult:
    ids = await retrieve_course_ids(
        session, missing_skill_ids, SHORTLIST_SIZE, role=role, query_vector=query_vector
    )
    return RetrieveResult(retrieved_course_ids=ids)
