"""Step 05 (retrieve courses) — pgvector retrieval over a seeded DB.

Needs Postgres (skip-if-no-DB). The embedding call is monkeypatched so no OpenAI is
needed: seeded courses share the exact query vector, so they're the nearest matches
and land in the retrieval pool.
"""

import importlib
import uuid
from unittest.mock import AsyncMock

from app.models import CourseEmbedding
from app.pipeline_one.state import PipelineState
from app.rag import retriever

retrieve_step = importlib.import_module("app.pipeline_one.05_retrieve_courses")

QUERY_VECTOR = [1.0] * 1536


async def test_retrieve_stores_candidate_ids(course_seeder, db_sessionmaker, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    course_a = await course_seeder("test-step5-a", {"python"}, embedding=QUERY_VECTOR)
    course_b = await course_seeder("test-step5-b", {"fastapi"}, embedding=QUERY_VECTOR)

    async def fake_embed(_text: str) -> list[float]:
        return QUERY_VECTOR

    monkeypatch.setattr(retriever, "embed_text", fake_embed)
    monkeypatch.setattr(retrieve_step, "get_sessionmaker", lambda: db_sessionmaker)

    state = PipelineState(run_id=uuid.uuid4(), jd_text="jd", missing_ids=["python", "fastapi"])
    result = await retrieve_step.run(state)

    assert result.retrieved_course_ids == sorted([course_a, course_b])


async def test_sparse_gap_is_found_outside_the_nearest_untagged_courses(
    course_seeder, db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    # All nearer courses are unrelated, and the rare tag has fewer than TOP_K rows.
    for number in range(5):
        await course_seeder(f"nearest-{number}", {"python"}, embedding=QUERY_VECTOR)
    rare = await course_seeder("board-interface", {"i2c"}, embedding=[-1.0] * 1536)

    async def fake_embed(_text: str) -> list[float]:
        return QUERY_VECTOR

    monkeypatch.setattr(retriever, "embed_text", fake_embed)
    async with db_sessionmaker() as session:
        candidates = await retriever.retrieve_candidates(session, ["i2c"], top_k=1)
    assert [candidate.id for candidate in candidates] == [rare]


async def test_equal_gap_counts_use_skill_vector_distance_and_id_regardless_of_job(
    course_seeder, db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    query = [1.0, 0.0] + [0.0] * 1534
    embed = AsyncMock(return_value=query)
    monkeypatch.setattr(retriever, "embed_text", embed)
    monkeypatch.setattr(retrieve_step, "get_sessionmaker", lambda: db_sessionmaker)

    # A tagged course can teach multiple gaps. Ties straddle the five-course cutoff.
    course_distances = [4, 2, 0, 3, 1, 4, 5]
    ranked = []
    for index, offset in enumerate(course_distances):
        course_id = await course_seeder(
            f"five-course-{index}",
            {"bash", "linux"},
            embedding=[1.0, float(offset)] + [0.0] * 1534,
        )
        ranked.append((offset, course_id))
    await course_seeder("unrelated", {"python"}, embedding=query)
    await course_seeder("awaiting-embedding", {"bash"})
    state = PipelineState(
        run_id=uuid.uuid4(),
        missing_ids=["bash", "linux"],
        jd_text="Test Software Developer\nDevelop manufacturing test software for hardware.",
    )
    result = await retrieve_step.run(state)

    assert result.retrieved_course_ids == [course_id for _, course_id in sorted(ranked)[:5]]
    embed.assert_awaited_once_with("Bash, Linux")

    # Occupation, gap order and duplicate mentions cannot change the query.
    embed.reset_mock()
    different_job = state.model_copy(
        update={
            "jd_text": "Data Scientist. Model customer churn.",
            "missing_ids": ["linux", "bash", "bash"],
        }
    )
    second = await retrieve_step.run(different_job)
    assert second.retrieved_course_ids == result.retrieved_course_ids
    embed.assert_awaited_once_with("Bash, Linux")

    embed.reset_mock()
    same = await retrieve_step.run(state, query_vector=query)
    assert same.retrieved_course_ids == result.retrieved_course_ids
    embed.assert_not_awaited()


async def test_no_gaps_skips_embedding_and_missing_vectors_are_excluded(
    course_seeder, db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    embed = AsyncMock(return_value=QUERY_VECTOR)
    monkeypatch.setattr(retriever, "embed_text", embed)
    monkeypatch.setattr(retrieve_step, "get_sessionmaker", lambda: db_sessionmaker)
    state = PipelineState(run_id=uuid.uuid4(), jd_text="", missing_ids=[])
    result = await retrieve_step.run(state)
    assert result.retrieved_course_ids == []
    embed.assert_not_awaited()

    await course_seeder("untagged", {"python"}, embedding=QUERY_VECTOR)
    legacy = await course_seeder("legacy-text-vector-only", {"bash"})
    await course_seeder("legacy-zero", {"bash"}, embedding=[0.0] * 1536)
    async with db_sessionmaker() as session:
        # A description embedding cannot stand in for a skill-list embedding.
        session.add(CourseEmbedding(course_id=legacy, embedding=QUERY_VECTOR))
        await session.flush()
        assert await retriever.retrieve_course_ids(session, ["bash"], top_k=5) == []


async def test_report_only_gaps_do_not_query_course_embeddings(
    course_seeder, db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    embed = AsyncMock(return_value=QUERY_VECTOR)
    monkeypatch.setattr(retriever, "embed_text", embed)
    course_id = await course_seeder("report-only-filter", {"python"}, embedding=QUERY_VECTOR)
    async with db_sessionmaker() as session:
        assert await retriever.retrieve_course_ids(session, ["evidence:TraceLens"], 5) == []
        embed.assert_not_awaited()
        assert course_id in await retriever.retrieve_course_ids(
            session, ["evidence:TraceLens", "python"], 5
        )
        embed.assert_awaited_once_with("Python")


async def test_lower_coverage_never_outranks_higher_coverage_even_with_perfect_cosine(
    course_seeder, db_sessionmaker
) -> None:  # type: ignore[no-untyped-def]
    query = [1.0, 0.0] + [0.0] * 1534
    opposite = [-1.0, 0.0] + [0.0] * 1534
    missing = ["bash", "i2c", "cpp", "udp", "java", "pcie", "tcp-ip", "redfish"]
    # Twenty eligible candidates, including many perfect cosine matches.
    eight = await course_seeder("eight gaps", set(missing), embedding=opposite)
    seven = await course_seeder("seven gaps", set(missing[:7]), embedding=opposite)
    six = []
    for index in range(4):
        offset = float(index + 1)
        key = await course_seeder(
            f"six gaps {index}", set(missing[:6]), embedding=[1.0, offset] + [0.0] * 1534
        )
        six.append(key)
    for index in range(14):
        await course_seeder(f"three gaps {index}", set(missing[:3]), embedding=query)

    async with db_sessionmaker() as session:
        result = await retriever.retrieve_course_ids(
            session, [*missing, "bash", "cpp"], top_k=5, query_vector=query
        )
    assert result == [eight, seven, *six[:3]]
