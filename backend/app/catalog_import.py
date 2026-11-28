"""Load verified course manifests into the tables used by the live pgvector retriever.

From backend/ (or /app in the production image):
    python -m app.catalog_import --validate-only
    python -m app.catalog_import
    python -m app.catalog_import --verify-only --search docker kubernetes

Each course, its mappings and its vector are updated together. Courses outside the
manifest are preserved. Repeating an unchanged import makes no OpenAI calls.
"""

import argparse
import asyncio
import json
import math
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import delete, exists, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import get_engine, get_sessionmaker
from app.llm.embeddings import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, embed_texts
from app.models import Course, CourseEmbedding, CourseSkill
from app.nlp.taxonomy import get_surface_to_id_map
from app.rag.ranker import rank_courses
from app.rag.retriever import retrieve_candidates

CATALOG_DIR = Path(__file__).resolve().parents[1] / "data" / "catalog"
PROVIDER_HOSTS = {
    "coursera": {"coursera.org", "www.coursera.org"},
    "deeplearning_ai": {"deeplearning.ai", "www.deeplearning.ai", "learn.deeplearning.ai"},
    "udemy": {"udemy.com", "www.udemy.com"},
}
EmbedBatch = Callable[[list[str]], Awaitable[list[list[float]]]]


class CatalogItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    platform: Literal["coursera", "deeplearning_ai", "udemy"]
    external_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    url: str
    skill_tags: list[str] = Field(validation_alias=AliasChoices("skill_tags", "skills"))
    source_url: str
    verified_at: date
    access_type: Literal["free", "paid", "free_audit"] | None = None
    access_source_url: str | None = None
    level: Literal["beginner", "intermediate", "advanced"] | None = None
    duration_hours: Decimal | None = Field(default=None, gt=0)


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    return (parts.hostname or "").lower().removeprefix("www.") + parts.path.rstrip("/")


def resolve_skills(tags: list[str]) -> set[str]:
    surfaces = get_surface_to_id_map()
    unknown = [tag for tag in tags if tag.strip().lower() not in surfaces]
    if unknown:
        raise ValueError(f"Unrecognized skill tags: {unknown}")
    return {surfaces[tag.strip().lower()] for tag in tags}


def read_catalog(paths: Sequence[Path]) -> list[CatalogItem]:
    rows: list[CatalogItem] = []
    seen_ids: set[tuple[str, str]] = set()
    seen_urls: set[str] = set()
    for path in paths:
        for entry in TypeAdapter(list[CatalogItem]).validate_json(path.read_bytes()):
            key = (entry.platform, entry.external_id)
            url = canonical_url(entry.url)
            hosts = PROVIDER_HOSTS[entry.platform]
            sources = (
                hosts | {"community.deeplearning.ai"}
                if entry.platform == "deeplearning_ai"
                else hosts
            )
            for link, allowed in ((entry.url, hosts), (entry.source_url, sources)):
                parsed = urlsplit(link)
                if parsed.scheme != "https" or parsed.netloc.lower() not in allowed:
                    raise ValueError(f"{key}: expected an official HTTPS provider URL, got {link}")
            if entry.access_type and not entry.access_source_url:
                raise ValueError(f"{key}: access_type requires an official access_source_url")
            if entry.access_source_url:
                parsed = urlsplit(entry.access_source_url)
                domain = {
                    "coursera": "coursera.org",
                    "udemy": "udemy.com",
                    "deeplearning_ai": "deeplearning.ai",
                }[entry.platform]
                host = parsed.netloc.lower()
                if (
                    parsed.scheme != "https"
                    or host != parsed.hostname
                    or not (host == domain or host.endswith("." + domain))
                ):
                    raise ValueError(f"{key}: expected an official HTTPS access_source_url")
            if key in seen_ids or url in seen_urls:
                raise ValueError(f"Duplicate catalog identity: {key}, {entry.url}")
            if not resolve_skills(entry.skill_tags):
                raise ValueError(f"{key}: at least one taxonomy skill is required")
            seen_ids.add(key)
            seen_urls.add(url)
            rows.append(entry)
    if not rows:
        raise ValueError("No course rows found in the input manifests.")
    return rows


async def match_existing(
    session: AsyncSession, entries: Sequence[CatalogItem]
) -> list[tuple[CatalogItem, Course | None, bool]]:
    """Keep original UUIDs for saved plans, even when the provider changed its identifier."""
    platforms = {entry.platform for entry in entries}
    has_vector = exists().where(CourseEmbedding.course_id == Course.id)
    rows = (
        await session.execute(select(Course, has_vector).where(Course.platform.in_(platforms)))
    ).all()
    by_id = {(course.platform, course.external_id): course for course, _ in rows}
    by_url: dict[tuple[str, str], list[Course]] = {}
    embedded = set()
    for course, has_embedding in rows:
        by_url.setdefault((course.platform, canonical_url(course.url)), []).append(course)
        if has_embedding:
            embedded.add(course.id)

    result = []
    used = set()
    for entry in entries:
        key = (entry.platform, entry.external_id)
        exact = by_id.get(key)
        urls = by_url.get((entry.platform, canonical_url(entry.url)), [])
        if len(urls) > 1 or (exact is not None and urls and exact.id != urls[0].id):
            raise ValueError(
                f"{key}: conflicting existing course identities; resolve before import."
            )
        match = exact or (urls[0] if urls else None)
        if match is not None:
            if match.id in used:
                raise ValueError(f"{key}: two inputs refer to one existing course.")
            used.add(match.id)
        result.append((entry, match, match is not None and match.id in embedded))
    return result


async def import_catalog(
    session: AsyncSession, entries: Sequence[CatalogItem], embed: EmbedBatch = embed_texts
) -> int:
    """Caller owns the transaction. Serializing imports avoids duplicate embeddings in races."""
    await session.execute(text("SELECT pg_advisory_xact_lock(140018577, 1)"))
    matches = await match_existing(session, entries)
    ids = [course.id for _, course, _ in matches if course is not None]
    mappings: dict[uuid.UUID, set[str]] = {}
    for cid, skill in await session.execute(
        select(CourseSkill.course_id, CourseSkill.skill_id).where(CourseSkill.course_id.in_(ids))
    ):
        mappings.setdefault(cid, set()).add(skill)

    to_embed: list[Course] = []
    for entry, course, has_vector in matches:
        if course is None:
            course = Course(id=uuid.uuid4(), platform=entry.platform, external_id=entry.external_id)
            session.add(course)
        if not has_vector or (course.title, course.description) != (entry.title, entry.description):
            to_embed.append(course)
        course.title, course.description, course.url = entry.title, entry.description, entry.url
        # Unknown level or duration must not erase previous known metadata.
        if entry.level is not None:
            course.level = entry.level
        # Removing a price claim from a verified manifest should remove it from reports.
        course.access_type = entry.access_type
        if entry.duration_hours is not None:
            course.duration_hours = entry.duration_hours
        course.scraped_at = datetime.combine(entry.verified_at, datetime.min.time(), UTC)

        wanted = resolve_skills(entry.skill_tags)
        previous = mappings.get(course.id, set())
        removed = previous - wanted
        if removed:
            await session.execute(
                delete(CourseSkill).where(
                    CourseSkill.course_id == course.id, CourseSkill.skill_id.in_(removed)
                )
            )
        for skill in sorted(wanted - previous):
            session.add(CourseSkill(course_id=course.id, skill_id=skill))

    await session.flush()
    for offset in range(0, len(to_embed), 32):
        batch = to_embed[offset : offset + 32]
        vectors = await embed([f"{c.title}\n\n{c.description}" for c in batch])
        records = []
        for course, vector in zip(batch, vectors, strict=True):
            if (
                len(vector) != EMBEDDING_DIMENSIONS
                or not all(map(math.isfinite, vector))
                or not any(vector)
            ):
                raise ValueError(f"Invalid {EMBEDDING_MODEL} embedding for {course.external_id}")
            records.append({"course_id": course.id, "embedding": vector})
        stmt = insert(CourseEmbedding).values(records)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CourseEmbedding.course_id],
                set_={"embedding": stmt.excluded.embedding, "embedded_at": func.now()},
            )
        )
    return len(to_embed)


async def verify_catalog(
    session: AsyncSession, entries: Sequence[CatalogItem]
) -> dict[str, dict[str, int]]:
    matches = await match_existing(session, entries)
    expected = Counter(entry.platform for entry in entries)
    result: dict[str, dict[str, int]] = {
        p: {"expected": count, "courses": 0, "embedded": 0, "mapped": 0, "access_matches": 0}
        for p, count in sorted(expected.items())
    }
    course_ids = [course.id for _, course, _ in matches if course is not None]
    mappings: dict[uuid.UUID, set[str]] = {}
    for course_id, skill_id in await session.execute(
        select(CourseSkill.course_id, CourseSkill.skill_id).where(
            CourseSkill.course_id.in_(course_ids)
        )
    ):
        mappings.setdefault(course_id, set()).add(skill_id)
    for entry, course, has_vector in matches:
        counts = result[entry.platform]
        if course is not None:
            counts["courses"] += 1
            counts["access_matches"] += int(course.access_type == entry.access_type)
            counts["embedded"] += int(has_vector)
            counts["mapped"] += int(mappings.get(course.id) == resolve_skills(entry.skill_tags))
    return result


async def run(args: argparse.Namespace) -> None:
    entries = read_catalog(args.manifests or sorted(CATALOG_DIR.glob("*.json")))
    print(
        json.dumps({"manifest_courses": dict(Counter(row.platform for row in entries))}), flush=True
    )
    if args.validate_only:
        return
    try:
        count = None
        async with get_sessionmaker()() as session, session.begin():
            if not args.verify_only:
                count = await import_catalog(session, entries)
            result = await verify_catalog(session, entries)
            if any(len(set(counts.values())) != 1 for counts in result.values()):
                raise RuntimeError(f"Catalog verification failed: {result}")
        if count is not None:
            print(
                json.dumps({"model": EMBEDDING_MODEL, "new_or_updated_embeddings": count}),
                flush=True,
            )
        print(json.dumps({"manifest_verification": result}), flush=True)
        # Report the committed inventory, including older courses outside these manifests.
        async with get_sessionmaker()() as session:
            totals = await session.execute(
                select(
                    Course.platform,
                    func.count(),
                    func.count().filter(exists().where(CourseEmbedding.course_id == Course.id)),
                    func.count().filter(exists().where(CourseSkill.course_id == Course.id)),
                ).group_by(Course.platform)
            )
            print(
                json.dumps(
                    {
                        "database_inventory": {
                            provider: {"courses": courses, "embedded": embedded, "mapped": mapped}
                            for provider, courses, embedded, mapped in totals
                        }
                    }
                )
            )
        if args.search:
            skills = sorted(resolve_skills(args.search))
            async with get_sessionmaker()() as session:
                candidates = await retrieve_candidates(session, skills)
                ranked = rank_courses(candidates, skills)
                print(
                    json.dumps(
                        {
                            "search": skills,
                            "candidates": len(candidates),
                            "top_matches": [
                                {"title": row.course.title, "covered": sorted(row.covered)}
                                for row in ranked[:5]
                            ],
                        }
                    )
                )
                if not ranked:
                    raise RuntimeError("No retrieved courses cover the requested skills.")
    finally:
        await get_engine().dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", type=Path, nargs="*")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--validate-only", action="store_true", help="Validate offline without secrets."
    )
    mode.add_argument(
        "--verify-only", action="store_true", help="Inspect the DB without changing it."
    )
    parser.add_argument("--search", nargs="+", metavar="SKILL", help="Run actual gap retrieval.")
    asyncio.run(run(parser.parse_args()))
