"""Step 05 (retrieve courses) — pgvector retrieval over a seeded DB.

Needs Postgres (skip-if-no-DB). The embedding call is monkeypatched so no OpenAI is
needed: seeded courses share the exact query vector, so they're the nearest matches
and land in the retrieval pool.
"""

import importlib
import uuid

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

    ids = set(result.retrieved_course_ids)
    assert course_a in ids and course_b in ids
    assert len(result.retrieved_course_ids) <= 128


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


async def test_role_reranker_can_promote_a_course_beyond_the_first_fifty(
    course_seeder, db_sessionmaker, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    # Sixty semantically closer, tagged Bash courses specialize in ETL. The
    # relevant hardware-testing course would have been lost by a 50-row cutoff.
    for number in range(60):
        await course_seeder(
            f"ETL data pipelines with Bash {number}", {"bash"}, embedding=QUERY_VECTOR
        )
    hardware = await course_seeder(
        "Linux hardware testing with Bash", {"bash"}, embedding=[-1.0] * 1536
    )

    async def fake_embed(_text: str) -> list[float]:
        return QUERY_VECTOR

    select_step = importlib.import_module("app.pipeline_one.06_select_courses")
    monkeypatch.setattr(retriever, "embed_text", fake_embed)
    monkeypatch.setattr(retrieve_step, "get_sessionmaker", lambda: db_sessionmaker)
    monkeypatch.setattr(select_step, "get_sessionmaker", lambda: db_sessionmaker)
    state = PipelineState(
        run_id=uuid.uuid4(),
        missing_ids=["bash"],
        jd_text=(
            "Test Software Developer\n"
            "Develop manufacturing test software for hardware on Linux with Bash."
        ),
    )
    result = await retrieve_step.run(state)
    assert result.retrieved_course_ids.index(hardware) == 60
    result = await select_step.run(result)
    assert result.course_a_id == hardware and result.course_b_id is None
