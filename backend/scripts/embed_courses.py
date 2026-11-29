"""Embed the verified skill lists of mapped courses.

Default updates missing or stale skill vectors. --refresh forces a new vector.
Batches commit independently so a normal retry can resume after an interruption.
Run from backend/ with: uv run python scripts/embed_courses.py
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalog_import import sync_skill_vectors  # noqa: E402
from app.db.engine import get_sessionmaker  # noqa: E402


async def run(args: argparse.Namespace) -> None:
    count = await sync_skill_vectors(get_sessionmaker(), refresh=args.refresh, limit=args.limit)
    print(f"Updated skill vectors for {count} course(s).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Re-embed all mapped courses.")
    parser.add_argument("--limit", type=int, default=None, help="Embed at most N courses.")
    asyncio.run(run(parser.parse_args()))
