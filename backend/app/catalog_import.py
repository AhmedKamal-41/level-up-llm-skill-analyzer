"""Load verified course manifests into the tables used by the live pgvector retriever.

From backend/ (or /app in the production image):
    python -m app.catalog_import --validate-only
    python -m app.catalog_import
    python -m app.catalog_import --verify-only --search docker kubernetes

Each batch commits complete courses (metadata, skill mappings and vectors). After
an interrupted run, repeat the same command to resume from committed batches.
The release completes only after every manifest record passes a database readback.
Courses outside the manifests are preserved. An unchanged import makes no OpenAI calls.
"""

import argparse
import asyncio
import json
import math
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import batched
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import delete, exists, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.engine import get_engine, get_sessionmaker
from app.llm.embeddings import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, embed_texts, skill_list_text
from app.models import Course, CourseSkill, CourseSkillEmbedding
from app.nlp.taxonomy import get_surface_to_id_map
from app.rag.ranker import rank_courses
from app.rag.retriever import retrieve_candidates

CATALOG_DIR = Path(__file__).resolve().parents[1] / "data" / "catalog"
PROVIDER_HOSTS = {
    "coursera": {"coursera.org", "www.coursera.org"},
    "deeplearning_ai": {"deeplearning.ai", "www.deeplearning.ai", "learn.deeplearning.ai"},
    "udemy": {"udemy.com", "www.udemy.com"},
}
# An interrupted import repeats at most one provider request. A pgvector value is
# one SQL bind parameter; its 1,536 floats aren't individual SQL arguments.
BATCH_SIZE = 32
EMBEDDING_TIMEOUT_SECONDS = 120
CATALOG_LOCK = text("SELECT pg_advisory_xact_lock(140018577, 1)")
Match = tuple["CatalogItem", Course | None, str | None]
EmbedBatch = Callable[[list[str]], Awaitable[list[list[float]]]]


class CatalogItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    platform: Literal["coursera", "deeplearning_ai", "udemy"]
    external_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    url: str
    skill_tags: list[str] = Field(
        validation_alias=AliasChoices("skill_tags", "skills", "skill_ids")
    )
    skill_ids: list[str] | None = None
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
    adapter = TypeAdapter(list[CatalogItem])
    for path in paths:
        for entry in adapter.validate_json(path.read_bytes()):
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
            skills = resolve_skills(entry.skill_tags)
            if entry.skill_ids is not None and set(entry.skill_ids) != skills:
                raise ValueError(f"{key}: declared skill_ids disagree with resolved skill tags")
            if not skills:
                raise ValueError(f"{key}: at least one taxonomy skill is required")
            seen_ids.add(key)
            seen_urls.add(url)
            rows.append(entry)
    if not rows:
        raise ValueError("No course rows found in the input manifests.")
    return rows


async def match_existing(session: AsyncSession, entries: Sequence[CatalogItem]) -> list[Match]:
    """Keep original UUIDs for saved plans, even when the provider changed its identifier."""
    platforms = {entry.platform for entry in entries}
    rows = (
        await session.execute(
            select(Course, CourseSkillEmbedding.input_text)
            .outerjoin(CourseSkillEmbedding, CourseSkillEmbedding.course_id == Course.id)
            .where(Course.platform.in_(platforms))
        )
    ).all()
    by_id = {(course.platform, course.external_id): course for course, _ in rows}
    by_url: dict[tuple[str, str], list[Course]] = {}
    inputs = {}
    for course, input_text in rows:
        by_url.setdefault((course.platform, canonical_url(course.url)), []).append(course)
        inputs[course.id] = input_text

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
        result.append((entry, match, inputs[match.id] if match is not None else None))
    return result


async def load_mappings(
    session: AsyncSession, course_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, set[str]]:
    mappings: dict[uuid.UUID, set[str]] = {}
    # asyncpg's per-statement bind limit applies to an expanded IN clause.
    for ids in batched(course_ids, 1000):
        rows = await session.execute(
            select(CourseSkill.course_id, CourseSkill.skill_id).where(
                CourseSkill.course_id.in_(ids)
            )
        )
        for course_id, skill in rows:
            mappings.setdefault(course_id, set()).add(skill)
    return mappings


def metadata_matches(entry: CatalogItem, course: Course) -> bool:
    return (
        (course.title, course.description, course.url)
        == (entry.title, entry.description, entry.url)
        and (entry.level is None or course.level == entry.level)
        and (entry.duration_hours is None or course.duration_hours == entry.duration_hours)
        and course.scraped_at.astimezone(UTC).date() == entry.verified_at
    )


async def write_skill_vectors(
    session: AsyncSession,
    inputs: dict[uuid.UUID, str],
    embed: EmbedBatch,
    *,
    refresh: bool = False,
) -> int:
    """Store one skill vector per course, reusing vectors for identical skill lists."""
    for batch in batched(inputs.items(), BATCH_SIZE):
        texts = list(dict.fromkeys(value for _, value in batch))
        vectors: dict[str, list[float]] = {}
        if not refresh:
            existing = await session.execute(
                select(CourseSkillEmbedding.input_text, CourseSkillEmbedding.embedding)
                .where(CourseSkillEmbedding.input_text.in_(texts))
                .distinct(CourseSkillEmbedding.input_text)
            )
            vectors.update({row.input_text: row.embedding for row in existing})
        missing = [value for value in texts if value not in vectors]
        if missing:
            async with asyncio.timeout(EMBEDDING_TIMEOUT_SECONDS):
                fresh = await embed(missing)
            for value, vector in zip(missing, fresh, strict=True):
                if (
                    len(vector) != EMBEDDING_DIMENSIONS
                    or not all(map(math.isfinite, vector))
                    or not any(vector)
                ):
                    raise ValueError(f"Invalid {EMBEDDING_MODEL} embedding for skills {value!r}")
                vectors[value] = vector
        statement = insert(CourseSkillEmbedding).values(
            [
                {"course_id": key, "input_text": value, "embedding": vectors[value]}
                for key, value in batch
            ]
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[CourseSkillEmbedding.course_id],
                set_={
                    "input_text": statement.excluded.input_text,
                    "embedding": statement.excluded.embedding,
                },
            )
        )
    return len(inputs)


async def write_courses(
    session: AsyncSession,
    matches: Sequence[Match],
    mappings: dict[uuid.UUID, set[str]],
    embed: EmbedBatch,
) -> int:
    to_embed: dict[uuid.UUID, str] = {}
    for entry, course, stored_text in matches:
        if course is None:
            course = Course(id=uuid.uuid4(), platform=entry.platform, external_id=entry.external_id)
            session.add(course)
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
        wanted_text = skill_list_text(wanted)
        if wanted_text != stored_text:
            to_embed[course.id] = wanted_text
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
    return await write_skill_vectors(session, to_embed, embed)


async def import_catalog(
    session: AsyncSession, entries: Sequence[CatalogItem], embed: EmbedBatch = embed_texts
) -> int:
    """Apply entries inside the caller's transaction (used for small in-process imports)."""
    await session.execute(CATALOG_LOCK)
    matches = await match_existing(session, entries)
    mappings = await load_mappings(session, (c.id for _, c, _ in matches if c is not None))
    return await write_courses(session, matches, mappings, embed)


async def import_in_batches(
    sessions: async_sessionmaker[AsyncSession],
    entries: Sequence[CatalogItem],
    embed: EmbedBatch = embed_texts,
) -> tuple[int, dict[str, dict[str, int]]]:
    """Commit complete courses per provider batch; verify all entries before release."""
    embedded = 0
    # A coordinator transaction holds only the advisory lock, never catalog row locks.
    # The separate write session commits course/skills/vector together, so a timeout
    # keeps the prior complete batches usable and a retry skips their provider calls.
    async with sessions.begin() as coordinator, sessions(expire_on_commit=False) as session:
        await coordinator.execute(CATALOG_LOCK)
        async with session.begin():
            # Preflight ALL identities before writing to catch conflicts across batches.
            matches = await match_existing(session, entries)
            mappings = await load_mappings(session, (c.id for _, c, _ in matches if c is not None))
            pending = [
                (entry, course, stored_text)
                for entry, course, stored_text in matches
                if course is None
                or stored_text != skill_list_text(resolve_skills(entry.skill_tags))
                or not metadata_matches(entry, course)
                or course.access_type != entry.access_type
                or mappings.get(course.id) != resolve_skills(entry.skill_tags)
            ]
        processed = 0
        for batch in batched(pending, BATCH_SIZE):
            async with session.begin():
                count = await write_courses(session, batch, mappings, embed)
            embedded += count
            processed += len(batch)
            print(
                json.dumps(
                    {
                        "catalog_rows_committed": processed,
                        "catalog_rows_pending_at_start": len(pending),
                        "new_or_updated_embeddings": embedded,
                    }
                ),
                flush=True,
            )
        # Use the coordinator's READ COMMITTED snapshot and independent identity map.
        result = await verified_counts(coordinator, entries)
    return embedded, result


async def pending_skill_vectors(
    session: AsyncSession, *, refresh: bool = False
) -> list[tuple[uuid.UUID, str]]:
    """Compare saved inputs with current mappings, including courses outside provider manifests."""
    rows = await session.execute(
        select(
            CourseSkill.course_id,
            func.array_agg(CourseSkill.skill_id),
            CourseSkillEmbedding.input_text,
        )
        .outerjoin(CourseSkillEmbedding, CourseSkillEmbedding.course_id == CourseSkill.course_id)
        .group_by(CourseSkill.course_id, CourseSkillEmbedding.input_text)
        .order_by(CourseSkill.course_id)
    )
    pending = []
    for key, skill_ids, stored_text in rows:
        value = skill_list_text(skill_ids)
        if refresh or value != stored_text:
            pending.append((key, value))
    return pending


async def sync_skill_vectors(
    sessions: async_sessionmaker[AsyncSession],
    embed: EmbedBatch = embed_texts,
    *,
    refresh: bool = False,
    limit: int | None = None,
) -> int:
    """Backfill mapped courses outside the manifests and support the offline embedding CLI."""
    async with sessions.begin() as coordinator:
        await coordinator.execute(CATALOG_LOCK)
        pending = await pending_skill_vectors(coordinator, refresh=refresh)
        if limit is not None:
            pending = pending[: max(0, limit)]
        for batch in batched(pending, BATCH_SIZE):
            async with sessions.begin() as session:
                await write_skill_vectors(session, dict(batch), embed, refresh=refresh)
        return len(pending)


async def verify_catalog(
    session: AsyncSession, entries: Sequence[CatalogItem]
) -> dict[str, dict[str, int]]:
    matches = await match_existing(session, entries)
    expected = Counter(entry.platform for entry in entries)
    result: dict[str, dict[str, int]] = {
        p: {
            "expected": count,
            "courses": 0,
            "embedded": 0,
            "mapped": 0,
            "access_matches": 0,
            "metadata_matches": 0,
        }
        for p, count in sorted(expected.items())
    }
    mappings = await load_mappings(session, (c.id for _, c, _ in matches if c is not None))
    for entry, course, stored_text in matches:
        counts = result[entry.platform]
        if course is not None:
            counts["courses"] += 1
            counts["access_matches"] += int(course.access_type == entry.access_type)
            counts["metadata_matches"] += int(metadata_matches(entry, course))
            counts["embedded"] += int(
                stored_text == skill_list_text(resolve_skills(entry.skill_tags))
            )
            counts["mapped"] += int(mappings.get(course.id) == resolve_skills(entry.skill_tags))
    return result


async def verified_counts(
    session: AsyncSession, entries: Sequence[CatalogItem]
) -> dict[str, dict[str, int]]:
    result = await verify_catalog(session, entries)
    if any(len(set(counts.values())) != 1 for counts in result.values()):
        raise RuntimeError(f"Catalog verification failed: {result}")
    return result


async def run(args: argparse.Namespace) -> None:
    entries = read_catalog(args.manifests or sorted(CATALOG_DIR.glob("*.json")))
    provider_counts = Counter(row.platform for row in entries)
    if not args.manifests:
        missing = PROVIDER_HOSTS.keys() - provider_counts.keys()
        if missing:
            raise ValueError(f"The packaged catalog is missing providers: {sorted(missing)}")
    print(json.dumps({"manifest_courses": dict(provider_counts)}), flush=True)
    if args.validate_only:
        return
    try:
        sessions = get_sessionmaker()
        if args.verify_only:
            async with sessions() as session:
                result = await verified_counts(session, entries)
                if not args.manifests and (pending := await pending_skill_vectors(session)):
                    raise RuntimeError(
                        f"Skill vectors still need updating for {len(pending)} mapped courses."
                    )
        else:
            count, result = await import_in_batches(sessions, entries)
            if not args.manifests:
                count += await sync_skill_vectors(sessions)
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
                    func.count().filter(
                        exists().where(CourseSkillEmbedding.course_id == Course.id)
                    ),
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
