# Offline tooling for scrapers

Offline tooling. **Never imported by `app/`.** The reverse is fine and intended:
these scripts import `app.models` / `app.db` to reach the same database. Runs on a
laptop or as a one-off job; the live FastAPI/worker image ships none of this.

Raw data is gitignored (`input/`, `output/`, `.cache/`); only the code is committed.

## DeepLearning.AI (saved-HTML parser, no network)

The site is behind a Cloudflare managed challenge that only clears for a real human
on a residential IP, so we don't fetch it live. A human saves the fully-rendered
course listing page into `input/`, then:

```bash
# 1. Parse saved HTML -> structured JSON
uv run python scrapers/deeplearning_ai.py
#    reads input/*.html, writes output/deeplearning_ai_courses.json

# 2. Load JSON -> courses table (needs Postgres up: docker compose up -d)
uv run python scrapers/load_courses.py
#    upserts on (platform='deeplearning_ai', external_id)
```

`deeplearning_ai.py` reconstructs the Next.js App Router `__next_f` streamed payload
and extracts each course (title, description, url, level; duration isn't in the
listing, so it stays null).

## Refresh Coursera course metadata

Run these commands from `backend/`. Choose canonical individual course links from [Coursera’s public course sitemap](https://www.coursera.org/sitemap~www~courses.xml). Put one `https://www.coursera.org/learn/<slug>` URL on each line of a text file. The collector reads each public page once, with a one-second pause between requests, and checks its canonical course identity and primary language.

```bash
python scrapers/fetch_coursera.py --urls course-urls.txt --output /tmp/coursera-review.json
uv run python -m app.catalog_import /tmp/coursera-review.json --validate-only
```

For offline normalization, save the provider’s published `Course` JSON-LD as a JSON object, graph or array and use the date you verified the snapshot. Offline mode reads the saved metadata without contacting Coursera.

```bash
python scrapers/fetch_coursera.py --jsonld saved-courses.json --verified-at 2026-11-28 --output /tmp/coursera-review.json
```

Review the proposed skill tags and descriptions before merging rows into `data/catalog/coursera*.json` by `external_id`. The output includes unambiguous taxonomy matches supported by course topics or curriculum. A live course receives `access_type=free` when its own FAQ explicitly grants free access to all course features. Subscription offers, zero-price offers and free enrollment alone leave access unknown. Preserve separately verified access and curriculum evidence when reconciling existing rows. After consolidation, run `uv run python -m app.catalog_import --validate-only` against the full catalog.
