"""Exercise one skill-only search and two independent recommendation decisions."""

import importlib
import json
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from openai import OpenAIError
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.llm import embeddings
from app.llm.client import ChatResult
from app.models import Course, CourseSkill, CourseSkillEmbedding
from app.nlp.requirements import RequirementGroups
from app.pipeline_one.state import PipelineState

retrieve_step = importlib.import_module("app.pipeline_one.05_retrieve_courses")
select_step = importlib.import_module("app.pipeline_one.06_select_courses")
select_logic = importlib.import_module("app.pipeline_one.06_select_courses.logic")

GAPS = ["bash", "cpp", "i2c", "python", "sql"]
HARDWARE = "Manufacturing Software Engineer\nBuild firmware integration tests for I2C devices."
DATA = "Data Engineer\nBuild data pipelines and automate ETL jobs."
# Six courses tied in groups of four or three verified gaps. The last one misses
# the five-course cutoff because its cosine is lower than the other three-gap courses.
COURSES = [
    ("Programming labs in Bash, C++, Python and SQL", ["bash", "cpp", "python", "sql"]),
    ("Embedded Linux with Python, C++, Bash and I2C", ["python", "cpp", "bash", "i2c"]),
    ("Firmware integration tests for I2C devices", ["i2c", "cpp", "bash"]),
    ("Data pipelines and ETL with Bash", ["bash", "python", "sql"]),
    ("Building data structures", ["python", "cpp", "sql"]),
    ("I2C development and diagnostics", ["i2c", "sql", "python"]),
]


def vector(offset: float) -> list[float]:
    return [1.0, offset] + [0.0] * (embeddings.EMBEDDING_DIMENSIONS - 2)


@pytest.fixture
async def catalog(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            for table in ("courses", "course_skills", "course_skill_embeddings"):
                await conn.execute(text(f"CREATE TEMP TABLE {table} (LIKE {table} INCLUDING ALL)"))
            sessions = async_sessionmaker(conn)
            monkeypatch.setattr(retrieve_step, "get_sessionmaker", lambda: sessions)
            monkeypatch.setattr(select_step, "get_sessionmaker", lambda: sessions)
            async with sessions() as session:
                yield session
    finally:
        await engine.dispose()


def add_course(catalog, number, title, skills, cosine_offset):
    course_id = UUID(int=number)
    catalog.add(
        Course(
            id=course_id,
            platform="test",
            external_id=str(number),
            title=title,
            url=f"https://example.com/course/{number}",
        )
    )
    catalog.add_all(CourseSkill(course_id=course_id, skill_id=key) for key in skills)
    catalog.add(
        CourseSkillEmbedding(
            course_id=course_id,
            input_text=embeddings.skill_list_text(skills),
            embedding=vector(cosine_offset),
        )
    )
    return course_id


async def test_same_gaps_same_shortlist_and_primary_different_job_picks(catalog, monkeypatch):
    # 14 narrower courses have perfect cosine. None may outrank a broader course.
    for i in range(14):
        add_course(catalog, i + 1, f"Bash workshop {i}", ["bash"], 0.0)
    ids = [
        add_course(catalog, i + 15, title, skills, (i + 1) / 10)
        for i, (title, skills) in enumerate(COURSES)
    ]
    await catalog.commit()

    embed = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(embedding=vector(0))]))
    monkeypatch.setattr(
        embeddings, "_client", lambda: SimpleNamespace(embeddings=SimpleNamespace(create=embed))
    )
    primary_prompts = []
    role_prompts = []

    async def choose(messages, *, model, **kwargs):
        payload = json.loads(messages[1]["content"])
        if "job_description" in payload:
            role_prompts.append(payload)
            hardware = payload["job_description"] == HARDWARE
            index = 2 if hardware else 3
            job_evidence = "firmware integration tests" if hardware else "automate ETL jobs"
        else:
            primary_prompts.append(payload)
            # A model can choose the second of two equally broad courses for its lessons.
            index = 1
            job_evidence = ""
        title, skills = COURSES[index]
        pick = {
            "course_id": str(ids[index]),
            "skill_id": skills[0],
            "course_evidence": title,
            "job_evidence": job_evidence,
        }
        return ChatResult(json.dumps({"selections": [pick]}), model, 0, 0, 0)

    monkeypatch.setattr(select_logic, "chat", choose)
    for posting, expected_second in ((HARDWARE, 2), (DATA, 3)):
        required = ["cpp", "i2c"] if posting == HARDWARE else ["python", "sql"]
        state = PipelineState(
            run_id=uuid4(),
            jd_text=posting,
            missing_ids=GAPS,
            requirement_groups=RequirementGroups(
                required=required, preferred=sorted(set(GAPS) - set(required))
            ),
        )
        retrieved = await retrieve_step.run(state)
        assert retrieved.retrieved_course_ids == ids[:5]
        report = await select_step.run(retrieved)
        assert report.course_selection_method == "model"
        assert (report.course_a_id, report.course_b_id) == (ids[1], ids[expected_second])
        assert set(report.course_a_covered) == set(COURSES[1][1])
        assert set(report.course_b_covered) == set(COURSES[expected_second][1])

    assert len(embed.await_args_list) == 2
    assert all(
        call.kwargs["input"] == [embeddings.skill_list_text(GAPS)] for call in embed.await_args_list
    )
    assert len(primary_prompts) == 2 and primary_prompts[0] == primary_prompts[1]
    assert {c["course_id"] for c in primary_prompts[0]["courses"]} == {str(i) for i in ids[:2]}
    assert [p["job_description"] for p in role_prompts] == [HARDWARE, DATA]
    assert all(
        [c["course_id"] for c in p["courses"]] == list(map(str, ids[:5])) for p in role_prompts
    )


async def test_two_real_options_even_when_their_tasks_are_unrelated_to_the_job(
    catalog, monkeypatch
):
    primary = add_course(catalog, 1, "Data pipelines and ETL", ["bash", "python"], 1)
    other = add_course(catalog, 2, "Marketing campaigns with Bash", ["bash"], 0)
    await catalog.commit()
    monkeypatch.setattr(select_logic, "chat", AsyncMock(side_effect=OpenAIError("offline")))
    state = PipelineState(run_id=uuid4(), jd_text=HARDWARE, missing_ids=GAPS)
    retrieved = await retrieve_step.run(state, query_vector=vector(0))
    report = await select_step.run(retrieved)
    assert report.course_selection_method == "fallback"
    assert (report.course_a_id, report.course_b_id) == (primary, other)
    assert report.course_b_covered == ["bash"]
