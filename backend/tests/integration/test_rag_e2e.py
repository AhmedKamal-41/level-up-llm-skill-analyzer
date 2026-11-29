"""Gap -> pgvector retrieval -> course ranking, on a migrated PostgreSQL database.

By default the scenarios use a private test corpus and a fixed query embedding.
Pass --live-rag to use OpenAI and the configured corpus, including its stored embeddings.
"""

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.config import get_settings
from app.llm.embeddings import EMBEDDING_DIMENSIONS, skill_list_text
from app.models import Course, CourseSkill, CourseSkillEmbedding
from app.rag.ranker import select_courses
from app.rag.retriever import retrieve_candidates

IN_CORPUS_GAP = ["large-language-models", "rag", "vector-search"]
OUT_OF_CORPUS_GAP = ["unknown-skill-not-in-the-catalog"]


async def seed_test_corpus(session: AsyncSession) -> None:
    # Session-local tables copy the migrated schema, including the vector column and index.
    # This keeps the test independent of any courses already present in a developer's database.
    for table in ("courses", "course_skills", "course_skill_embeddings"):
        await session.execute(text(f"CREATE TEMP TABLE {table} (LIKE {table} INCLUDING ALL)"))

    # Closest to the query is a single-skill course. A farther course covers two skills
    # and must lead retrieval and final selection. UUID order differs from cosine order.
    courses = [
        (1, "llm-basics", ["large-language-models"], [-1.0, 0.0]),
        (2, "llm-search", ["large-language-models", "vector-search"], [0.0, 1.0]),
        (3, "rag-practice", ["rag"], [1.0, 0.0]),
        (4, "unrelated", ["docker"], [1.0, 0.0]),
    ]
    for number, name, skills, axes in courses:
        course_id = UUID(int=number)
        session.add(Course(id=course_id, platform="test", external_id=name, title=name, url=name))
        for skill in skills:
            session.add(CourseSkill(course_id=course_id, skill_id=skill))
        vector = axes + [0.0] * (EMBEDDING_DIMENSIONS - len(axes))
        session.add(
            CourseSkillEmbedding(
                course_id=course_id, embedding=vector, input_text=skill_list_text(skills)
            )
        )
    await session.flush()


@pytest.fixture
async def session(
    pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            if not pytestconfig.getoption("--live-rag"):
                await seed_test_corpus(session)
                monkeypatch.setattr(
                    "app.rag.retriever.embed_text",
                    AsyncMock(return_value=[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)),
                )
            yield session
    finally:
        await engine.dispose()


async def test_in_corpus_gap_returns_two_sensible_courses(
    session: AsyncSession, pytestconfig: pytest.Config
) -> None:
    candidates = await retrieve_candidates(session, IN_CORPUS_GAP)
    assert candidates, "retrieval returned no candidates"

    course_a, course_b = select_courses(candidates, IN_CORPUS_GAP)
    assert course_a is not None and course_b is not None

    gap = set(IN_CORPUS_GAP)
    for pick in (course_a, course_b):
        assert pick.covered, "a selected course must cover at least one gap skill"
        assert pick.covered <= gap, "covered skills must be a subset of the gap"
    assert len(course_a.covered) >= len(course_b.covered), "Course A must maximize gap coverage"
    if not pytestconfig.getoption("--live-rag"):
        assert [course.external_id for course in candidates] == [
            "llm-search",
            "rag-practice",
            "llm-basics",
        ]
        assert (course_a.course.external_id, course_b.course.external_id) == (
            "llm-search",
            "rag-practice",
        )


async def test_in_corpus_selection_is_deterministic(session: AsyncSession) -> None:
    first = select_courses(await retrieve_candidates(session, IN_CORPUS_GAP), IN_CORPUS_GAP)
    second = select_courses(await retrieve_candidates(session, IN_CORPUS_GAP), IN_CORPUS_GAP)
    assert first[0] is not None and second[0] is not None
    assert first[0].course.id == second[0].course.id
    assert first[1] is not None and second[1] is not None
    assert first[1].course.id == second[1].course.id


async def test_out_of_corpus_gap_degrades_gracefully(session: AsyncSession) -> None:
    # A query without matching skill tags must never recommend an unrelated course.
    candidates = await retrieve_candidates(session, OUT_OF_CORPUS_GAP)
    assert candidates == []
    course_a, course_b = select_courses(candidates, OUT_OF_CORPUS_GAP)
    assert course_a is None and course_b is None
