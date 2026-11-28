import asyncio
import json
import uuid
from argparse import Namespace

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog_import import (
    BATCH_SIZE,
    MAX_EMBEDDING_BYTES,
    CatalogItem,
    embedding_input,
    import_catalog,
    import_in_batches,
    read_catalog,
    run,
    verify_catalog,
)
from app.llm.embeddings import EMBEDDING_DIMENSIONS
from app.models import Course, CourseEmbedding, CourseSkill
from tests.integration.test_taxonomy_sync import db_engine  # noqa: F401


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


async def test_import_preserves_ids_updates_skills_and_reuses_embeddings(db_engine):  # noqa: F811
    entry = CatalogItem.model_validate(row("catalog-test-" + uuid.uuid4().hex))
    entries = [entry]
    calls = []

    async def fake_embed(texts):
        calls.extend(texts)
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1) for _ in texts]

    async def fail_embed(texts):
        raise RuntimeError("simulated provider interruption")

    async with AsyncSession(db_engine, expire_on_commit=False) as session, session.begin() as scope:
        assert await import_catalog(session, entries, fake_embed) == 1
        assert await import_catalog(session, entries, fake_embed) == 0
        course = (await session.scalars(select(Course).where(Course.url == entry.url))).one()
        course_id = course.id
        assert course.access_type == "free_audit"
        assert len(calls) == 1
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
        assert await import_catalog(session, [new_id], fake_embed) == 0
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
        with pytest.raises(RuntimeError, match="provider interruption"):
            async with session.begin_nested():
                await import_catalog(session, [changed], fail_embed)
        await session.refresh(course)
        assert course.description == entry.description
        assert await import_catalog(session, [changed], fake_embed) == 1
        assert course.id == course_id
        assert await session.get(CourseEmbedding, course_id) is not None
        assert len(calls) == 2
        await scope.rollback()


def test_declared_canonical_ids_agree_with_skill_names(tmp_path):
    path = tmp_path / "courses.json"
    source = {**row(), "skill_tags": ["Docker", "CI/CD"], "skill_ids": ["docker", "ci-cd"]}
    path.write_text(json.dumps([source]))
    assert read_catalog([path])[0].skill_ids == ["docker", "ci-cd"]
    path.write_text(json.dumps([{**source, "skill_ids": ["docker", "kubernetes"]}]))
    with pytest.raises(ValueError, match="declared skill_ids"):
        read_catalog([path])


def test_embedding_input_preserves_short_text_and_bounds_long_unicode():
    course = Course(title="Containers", description="Practice Kubernetes")
    assert embedding_input(course) == "Containers\n\nPractice Kubernetes"
    course.description = "🥇" * MAX_EMBEDDING_BYTES
    bounded = embedding_input(course)
    assert len(bounded.encode()) <= MAX_EMBEDDING_BYTES and "�" not in bounded


async def test_interrupted_large_import_reuses_complete_batches(db_engine):  # noqa: F811
    prefix = "resume-import-" + uuid.uuid4().hex
    entries = [CatalogItem.model_validate(row(f"{prefix}-{i}")) for i in range(BATCH_SIZE + 3)]
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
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
        assert requested == [BATCH_SIZE, 3, 3]
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Course).where(Course.external_id.startswith(prefix)))
