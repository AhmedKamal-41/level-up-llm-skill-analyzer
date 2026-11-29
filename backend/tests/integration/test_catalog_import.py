import asyncio
import json
import uuid
from argparse import Namespace

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.catalog_import import (
    BATCH_SIZE,
    CATALOG_DIR,
    CatalogItem,
    import_catalog,
    import_in_batches,
    read_catalog,
    run,
    sync_skill_vectors,
    verify_catalog,
)
from app.llm.embeddings import EMBEDDING_DIMENSIONS, skill_list_text
from app.models import Base, Course, CourseEmbedding, CourseSkill, CourseSkillEmbedding
from app.rag.retriever import retrieve_course_ids
from scrapers.udemy_catalog import skill_ids
from tests.integration.test_taxonomy_sync import db_engine  # noqa: F401


@pytest.fixture
async def catalog_engine(db_engine):  # noqa: F811
    # Both release sessions see the same private tables. A full backfill in this test
    # must never replace vectors in the database a developer is using locally.
    schema = f"catalog_test_{uuid.uuid4().hex}"
    engine = db_engine.execution_options(schema_translate_map={None: schema})
    async with engine.begin() as conn:
        await conn.execute(CreateSchema(schema))
        tables = [
            model.__table__
            for model in (Course, CourseSkill, CourseEmbedding, CourseSkillEmbedding)
        ]
        await conn.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables))
    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.execute(DropSchema(schema, cascade=True))


def row(slug="catalog-test"):
    return {
        "platform": "coursera",
        "external_id": slug,
        "url": f"https://www.coursera.org/learn/{slug}",
        "source_url": f"https://www.coursera.org/learn/{slug}",
        "verified_at": "2026-11-28",
        "title": "Import Test Course",
        "description": "Practice Docker and Kubernetes.",
        "skill_tags": ["Docker", "docker", "Kubernetes"],
        "access_type": "free_audit",
        "access_source_url": "https://blog.coursera.org/course-access",
    }


def test_manifest_rejects_duplicate_provider_urls(tmp_path):
    first = row()
    second = {**first, "external_id": "another-id", "url": first["url"] + "/?ref=other"}
    path = tmp_path / "courses.json"
    path.write_text(json.dumps([first, second]))
    with pytest.raises(ValueError, match="Duplicate catalog identity"):
        read_catalog([path])


async def test_packaged_catalog_catches_an_absent_provider_but_partial_imports_work(
    tmp_path, monkeypatch
):
    path = tmp_path / "coursera.json"
    path.write_text(json.dumps([row()]))
    monkeypatch.setattr("app.catalog_import.CATALOG_DIR", tmp_path)
    with pytest.raises(ValueError, match="missing providers"):
        await run(Namespace(manifests=[], validate_only=True))
    await run(Namespace(manifests=[path], validate_only=True))


def test_access_claim_requires_provider_evidence(tmp_path):
    path = tmp_path / "courses.json"
    for source in [
        None,
        "https://coursera.org.example.com/blog",
        "https://other.org@blog.coursera.org",
    ]:
        path.write_text(json.dumps([{**row(), "access_source_url": source}]))
        with pytest.raises(ValueError, match="access_source_url"):
            read_catalog([path])


async def test_import_preserves_ids_updates_skills_and_reuses_embeddings(catalog_engine):
    entry = CatalogItem.model_validate(row("catalog-test-" + uuid.uuid4().hex))
    entries = [entry]
    calls = []

    async def fake_embed(texts):
        calls.extend(texts)
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1) for _ in texts]

    async def fail_embed(texts):
        raise RuntimeError("simulated provider interruption")

    async with (
        AsyncSession(catalog_engine, expire_on_commit=False) as session,
        session.begin() as scope,
    ):
        assert await import_catalog(session, entries, fake_embed) == 1
        assert await import_catalog(session, entries, fake_embed) == 0
        course = (await session.scalars(select(Course).where(Course.url == entry.url))).one()
        course_id = course.id
        assert course.access_type == "free_audit"
        assert calls == ["Docker, Kubernetes"]
        assert await verify_catalog(session, entries) == {
            "coursera": {
                "expected": 1,
                "courses": 1,
                "embedded": 1,
                "mapped": 1,
                "access_matches": 1,
                "metadata_matches": 1,
            }
        }
        # A feed switches from slug to native ID, drops one skill and has no text changes.
        new_id = entry.model_copy(
            update={"external_id": "replacement", "skill_tags": ["Docker"], "access_type": None}
        )
        with pytest.raises(RuntimeError, match="provider interruption"):
            async with session.begin_nested():
                await import_catalog(session, [new_id], fail_embed)
        await session.refresh(course)
        assert course.access_type == "free_audit"
        assert (await verify_catalog(session, entries))["coursera"]["mapped"] == 1
        assert await import_catalog(session, [new_id], fake_embed) == 1
        assert course.access_type is None
        assert (
            await session.scalar(
                select(func.count()).select_from(Course).where(Course.url == entry.url)
            )
            == 1
        )
        assert (
            await session.scalars(
                select(CourseSkill.skill_id).where(CourseSkill.course_id == course_id)
            )
        ).all() == ["docker"]

        changed = new_id.model_copy(update={"description": "Practice Docker builds."})
        assert await import_catalog(session, [changed], fail_embed) == 0
        assert course.description == changed.description
        assert course.id == course_id
        assert (await session.get(CourseSkillEmbedding, course_id)).input_text == "Docker"
        assert calls == ["Docker, Kubernetes", "Docker"]
        await scope.rollback()


def test_declared_canonical_ids_agree_with_skill_names(tmp_path):
    path = tmp_path / "courses.json"
    source = {**row(), "skill_tags": ["Docker", "CI/CD"], "skill_ids": ["docker", "ci-cd"]}
    path.write_text(json.dumps([source]))
    assert read_catalog([path])[0].skill_ids == ["docker", "ci-cd"]
    path.write_text(json.dumps([{**source, "skill_ids": ["docker", "kubernetes"]}]))
    with pytest.raises(ValueError, match="declared skill_ids"):
        read_catalog([path])


def test_skill_vector_input_is_independent_of_order_and_duplicate_ids():
    assert (
        skill_list_text(["tcp-ip", "bash", "bash"])
        == skill_list_text(["bash", "tcp-ip"])
        == "Bash, TCP/IP"
    )


async def test_corrected_blog_workshop_is_retrievable_for_seo_only(catalog_engine):
    assert skill_ids("3-Part Blog Bash: blogging and SEO") == {"search-engine-optimization"}
    assert "bash" in skill_ids("Use Bash to automate a weekly report.")
    entry = next(
        item
        for item in read_catalog([CATALOG_DIR / "udemy_expanded_07.json"])
        if item.external_id == "blogging-for-beginners-blog-bash"
    )
    old = entry.model_copy(update={"skill_tags": ["bash"]})
    vector = [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)

    async def embed(texts):
        return [vector for _ in texts]

    async with AsyncSession(catalog_engine) as session:
        await import_catalog(session, [old], embed)
        (course_id,) = await retrieve_course_ids(session, ["bash"], 5, query_vector=vector)
        await import_catalog(session, [entry], embed)
        assert await retrieve_course_ids(session, ["bash"], 5, query_vector=vector) == []
        assert await retrieve_course_ids(
            session, ["search-engine-optimization"], 5, query_vector=vector
        ) == [course_id]
        assert (await session.get(CourseSkillEmbedding, course_id)).input_text == (
            "Search Engine Optimization"
        )


async def test_backfill_separates_legacy_vectors_and_reuses_identical_course_skills(catalog_engine):
    sessions = async_sessionmaker(catalog_engine, expire_on_commit=False)
    keys = [uuid.uuid4(), uuid.uuid4()]
    texts_requested = []
    old = [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)
    current = [0.0, 1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 2)

    async def embed(texts):
        texts_requested.extend(texts)
        return [current for _ in texts]

    try:
        async with sessions.begin() as db:
            for key in keys:
                db.add(
                    Course(
                        id=key,
                        platform="legacy",
                        external_id=str(key),
                        title="Legacy course",
                        url=str(key),
                    )
                )
                await db.flush()
                db.add(CourseSkill(course_id=key, skill_id="redfish"))
                db.add(CourseEmbedding(course_id=key, embedding=old))
        assert await sync_skill_vectors(sessions, embed) == 2
        assert await sync_skill_vectors(sessions, embed) == 0
        assert texts_requested == ["Redfish"]
        async with sessions() as db:
            for key in keys:
                assert (await db.get(CourseEmbedding, key)).embedding[0] == 1.0
                new = await db.get(CourseSkillEmbedding, key)
                assert new.embedding[1] == 1.0 and new.input_text == "Redfish"
    finally:
        async with sessions.begin() as db:
            await db.execute(delete(Course).where(Course.id.in_(keys)))


async def test_interrupted_large_import_reuses_complete_batches(catalog_engine):
    prefix = "resume-import-" + uuid.uuid4().hex
    entries = [
        CatalogItem.model_validate(
            {**row(f"{prefix}-{i}"), "skill_tags": ["docker"] if i < BATCH_SIZE else ["kubernetes"]}
        )
        for i in range(BATCH_SIZE + 3)
    ]
    sessions = async_sessionmaker(catalog_engine, expire_on_commit=False)
    requested = []

    async def embed(texts):
        requested.append(len(texts))
        if len(requested) == 2:
            raise TimeoutError("provider interrupted")
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1) for _ in texts]

    try:
        with pytest.raises(TimeoutError, match="provider interrupted"):
            await import_in_batches(sessions, entries, embed)
        async with sessions() as session:
            first = await verify_catalog(session, entries)
            assert first["coursera"]["courses"] == first["coursera"]["embedded"] == BATCH_SIZE
            assert (
                first["coursera"]["mapped"] == first["coursera"]["metadata_matches"] == BATCH_SIZE
            )
        # Two deployment retries racing for the same batch only embed the missing three once.
        results = await asyncio.gather(
            import_in_batches(sessions, entries, embed), import_in_batches(sessions, entries, embed)
        )
        assert sorted(count for count, _ in results) == [0, 3]
        assert all(set(result["coursera"].values()) == {len(entries)} for _, result in results)
        assert (await import_in_batches(sessions, entries, embed))[0] == 0
        assert requested == [1, 1, 1]
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Course).where(Course.external_id.startswith(prefix)))
