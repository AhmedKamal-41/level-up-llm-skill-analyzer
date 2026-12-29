<div align="center">
  <img src="frontend/app/icon.svg" alt="SkillBridge bridge logo" width="120" />
</div>

# SkillBridge 2.0 - LLM Skill Analyzer

A career-planning web application that takes a résumé and a target job description, extracts the
technical skills in both against a single canonical taxonomy, scores the fit, retrieves the courses
that teach the missing skills, and uses GPT to select courses for the target role. It generates
a showcase project for current strengths and a learning project for the gaps. A background worker also refreshes public Greenhouse job boards and ranks postings
per user by skill overlap.

Next.js 14 frontend · FastAPI backend · Arq worker on Redis · PostgreSQL with pgvector · OpenAI
embeddings, `gpt-6-luna`, and `gpt-6.1-terra` · S3-compatible object storage.

[![CI](https://github.com/AhmedKamal-41/level-up-llm-skill-analyzer/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AhmedKamal-41/level-up-llm-skill-analyzer/actions/workflows/ci.yml)
![Next.js](https://img.shields.io/badge/Next.js-14-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-Arq%20worker-DC382D?logo=redis&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-GPT--6.1%20Terra%20%2B%20GPT--6%20Luna-412991?logo=openai&logoColor=white)

**Live demo: [skillbridge.cv](https://skillbridge.cv/)**. The first analysis runs without an
account.

<p align="center">
  <a href="docs/screenshots/landing.png">
    <img src="docs/screenshots/landing.png" alt="SkillBridge landing page with the headline &quot;Close the gap between you and the role&quot; and buttons to analyze a résumé or see how it works" width="100%">
  </a>
</p>

## Table of contents

- [Overview](#overview)
- [Key features](#key-features)
- [Engineering highlights](#engineering-highlights)
- [System architecture](#system-architecture)
- [Skill analysis lifecycle](#skill-analysis-lifecycle)
- [RAG recommendation pipeline](#rag-recommendation-pipeline)
- [Job matching pipeline](#job-matching-pipeline)
- [Technology stack](#technology-stack)
- [AI and data implementation](#ai-and-data-implementation)
- [Security and privacy](#security-and-privacy)
- [Screenshots](#screenshots)
- [Testing strategy](#testing-strategy)
- [API reference](#api-reference)
- [Local setup](#local-setup)
- [Local infrastructure with Docker](#local-infrastructure-with-docker)
- [Environment variables](#environment-variables)
- [Deployment](#deployment)
- [Project structure](#project-structure)
- [Known limitations](#known-limitations)
- [Future improvements](#future-improvements)
- [Authors](#authors)

## Overview

SkillBridge answers one question concretely: *given this résumé and this job posting, what is
actually missing, and what should I build or study next?*

A user uploads a PDF or DOCX résumé and pastes a job description. The API validates the upload,
enqueues the work on a Redis-backed Arq worker, and returns a run id immediately. The worker walks
an eight-step pipeline: stage the file to object storage, extract and clean its text, match both
documents against the canonical skill taxonomy, diff the two skill sets into *matched* and
*missing*, search the catalog by verified gap count and skill-list similarity,
select courses for skill coverage and job fit, generate the showcase and learning projects,
and persist the result. The frontend polls the run and renders the finished plan.

A second, independent pipeline runs on a six-hour cron in the same worker. It fetches postings from
an allowlist of public Greenhouse job boards, filters them by recency and location, tags each with
canonical skill ids using the *same* matcher the analysis pipeline uses, upserts them, and purges
expired rows. Signed-in users choose a target experience level. Among postings at that level,
`GET /jobs` counts the user's matching skills that have a course in the current catalog.
Users can also sort by the employer's original publication date.

The two pipelines never share state, but they share a vocabulary. Every skill in a résumé, job description, course,
or job posting is normalized to a canonical id from one file,
`backend/data/taxonomy/skills.json`. That is what makes the scores comparable rather than
coincidental.

## Key features

- **Skill gap analysis.** Shows matched skills, missing skills ordered by how foundational they are, and
  a fit score expressing the share of the job description's skills the résumé already covers.
- **Role-specific course recommendations.** GPT reads the titles and descriptions of the five
  closest courses that teach a verified missing skill. The report shows up to two recommendations
  and explains how each relates to the work.
- **Two portfolio projects.** The showcase uses existing résumé skills. The learning project
  builds on those strengths and practices gaps taught by the selected courses.
- **Saved plans.** Every signed-in analysis is stored as an immutable snapshot and can be reopened
  or deleted from the saved-plans list.
- **Shared skill profile.** Add or remove skills from Jobs or the dashboard. Both pages read
  the same saved profile. Explicit additions and removals survive the next résumé analysis.
- **Ranked job matches.** Choose intern, new grad, junior, mid-level, senior, or lead. A posting
  needs a matching level, inferred from its title or experience requirements. Best skill match
  ranks by the share of a posting’s teachable skills you have, then by the number matched.
  Most recently opened uses the employer's first publication date. Postings without that date
  follow the dated results.
- **Guest runs.** One free analysis per guest browser without signing in. The result lives only in
  Redis under a one-hour TTL, is readable only by the browser that created it, and is returned
  inline; no database rows are created for a guest.
- **Google sign-in.** Users sign in through OAuth. The system stores no passwords.

## Engineering highlights

- **One canonical skill vocabulary.** `backend/data/taxonomy/skills.json` holds 1,091 skills across
  eight categories, each with a slug id, a display name, a category, a priority rank, and aliases.
  `app/nlp/taxonomy.py` loads it once per process, validates every entry against
  `categories.json` at load time (a category that doesn't exist, or a `priority_rank` that
  disagrees with its category, raises rather than silently poisoning the matcher), and memoizes the
  result.

- **Deterministic, symmetric skill extraction.** `app/nlp/matcher.py` builds a FlashText keyword
  trie that maps each canonical name, alias, and id to the
  canonical id, so a match *returns* the normalized id and normalization is free. There is no
  fuzzy matching and no LLM in this path: the same text always yields the same ids, and both
  pipelines call the same function, which is what makes a job posting's score comparable to a job
  description's.

- **What counts as a skill gap.** Programming paradigms such as OOP and functional programming,
  system design, broad development roles, and generic cloud computing provide context for the job.
  Fit scores and gap recommendations use specific skills such as C#, API design, Bash, and AWS.
  Courses retain their subject tags when the report uses another skill they teach.

- **Precision guards inside the matcher.** A second, case-*sensitive* trie rescues short surfaces
  whose lowercase forms are ordinary English (`R`, `Go`, `C`, `AD`), with `#`, `+`, and `&`
  registered as non-word-boundaries so `C#`, `C++`, and `R&D` do not yield `C` or `R`. A separate
  check rejects the `.js` tail of unmapped framework names so `D3.js` does not register as
  JavaScript.

- **Explicit gap scoring.** `matched = résumé ∩ JD`; `missing = JD − résumé`, sorted by
  `priority_rank` ascending so language gaps surface before technique gaps, with the skill id as a
  deterministic tie-break. The fit score uses overall coverage unless the posting's skills can
  all be classified as required or preferred, in which case it uses those groups. An empty skill set on
  either side is treated as a user-facing failure rather than a zero score, since it means a junk
  upload or a posting with no tech stack.

- **Course selection with verified evidence.** PostgreSQL orders eligible courses by the
  number of distinct missing skills they teach. Within a coverage tie, it compares the course's
  skill-list vector with the candidate's missing-skill vector. The first five form one shortlist.
  The first recommendation has maximum coverage. When several courses tie, GPT uses their lesson
  descriptions to choose. The second recommendation uses the job title and duties to select a
  different course from that shortlist. Two eligible courses are enough for two recommendations.

- **Asynchronous analysis with observable progress.** `POST /analyze` enqueues an Arq job and
  returns `202` with a run id. The orchestrator in `app/pipeline_one/__init__.py` imports each of
  the eight step modules by name, writes `runs.current_stage` before each step, and wraps each step
  in a Logfire span tagged with run id and stage. The frontend polls `GET /runs/{run_id}` once a
  second; the API maps the backend's eight steps onto the six stages the UI displays.

- **Partial-failure tolerance in generation.** The worker uses `asyncio.gather` for independent
  project requests. The chat client makes up to three attempts on transient OpenAI errors.
  If one of two projects fails, the report keeps the successful project and flags the other
  as unavailable. The step fails if no project succeeds.

- **Cost accounting per run.** The chat client estimates USD cost from standard token rates,
  logs it structurally, and appends an `llm_calls` row attributed to the run. The ledger then sums
  the run owner's spend for the day and emits a warning past a configured daily budget.

- **Guest runs without database rows.** The guest-facing run record lives in Redis with a
  one-hour TTL. The pipeline writes stage transitions into that record instead of a `runs` row, and
  the final step writes the whole plan payload into it, which `GET /runs/{run_id}` returns inline
  only to the browser holding the matching guest cookie. When the TTL lapses the run is gone.
- **One free analysis per guest browser.** `POST /guest/session` ("Continue as guest") issues an
  opaque HttpOnly `gid` cookie; Redis stores only its SHA-256. A submission claims the allowance with
  an atomic `SET NX`, so double-clicks and parallel tabs produce one run. Invalid input is rejected
  before the claim; an enqueue failure or a failed pipeline run releases it. Report expiry and
  sign-out leave it spent.

- **Server-side sessions, no tokens in the browser.** Google OAuth returns verified claims that are
  upserted into a user row; the session is 32 random bytes stored in Redis, carried by an HttpOnly
  cookie, with a sliding TTL refreshed on every successful read. There are no JWTs and nothing in
  `localStorage`. Logging out deletes the Redis key.

- **Greenhouse ingestion with an allowlist.** `app/greenhouse/client.py` refuses any company slug
  not present in `data/companies.json` before a request is even constructed, so no user-supplied
  value can reach the HTTP client. Boards are fetched over HTTP/2 with 500 ms spacing and three
  retries on transient failures; a board that keeps failing is logged and skipped for that cycle
  while existing data stays.

- **Bounded, self-cleaning job data.** Postings are kept only if updated within 21 days and located
  in the US or Canada by a documented location heuristic. Each row is upserted on
  `(company, gh_job_id)` and its skill rows fully replaced, so a re-run refreshes rather than
  duplicates. A final step deletes postings older than the same 21-day window, and `GET /jobs`
  applies that window again on read.

- **Object storage that discards the original.** The uploaded binary is written to a temporary
  staging key, read back for parsing, and **deleted** once text extraction succeeds. Only the
  extracted `.txt` is retained, under a content-addressed key, and it is read back through
  short-lived signed URLs from a client hard-bound to a single bucket.

- **Migrations that own their extensions.** Alembic revisions are hand-edited where autogenerate
  cannot help: the first revision runs `CREATE EXTENSION IF NOT EXISTS vector` before any vector
  column exists and creates the HNSW cosine index on `course_embeddings`. In deployment the web
  service runs `alembic upgrade head` as a pre-deploy hook so migrations run exactly once per
  release and the worker never repeats them.

- **Observability that is a no-op without secrets.** Logfire is configured with
  `send_to_logfire="if-token-present"` and Sentry with a `None` DSN when unset, so local runs and
  the test suite behave identically to production wiring minus the export.

## System architecture

Two deployable processes share one image and one database: a FastAPI web service and an Arq worker.
The worker owns both pipelines; the API only enqueues and reads.

```mermaid
flowchart TB
    subgraph Client["Browser"]
        UI["Next.js 14 App Router<br/>marketing · auth · analyze · dashboard · jobs · plans"]
    end

    subgraph Backend["Application services"]
        API["FastAPI web service<br/>routers: auth · analyze · dashboard · plans · jobs · health"]
        Worker["Arq worker<br/>Pipeline 1 jobs + 6-hour jobs cron"]
    end

    subgraph Data["Stateful services"]
        PG[("PostgreSQL + pgvector<br/>users · skills · courses<br/>course_skill_embeddings · plans<br/>runs · job_postings · llm_calls")]
        Redis[("Redis<br/>Arq queue · sessions<br/>guest runs · rate limits")]
        Store[("S3-compatible object storage<br/>extracted résumé text")]
    end

    subgraph External["External APIs"]
        OpenAI["OpenAI<br/>text-embedding-3-small · GPT course and project models"]
        GH["Greenhouse public job boards"]
    end

    UI -->|"credentialed fetch, CORS allowlist"| API
    API -->|"enqueue run_pipeline_one"| Redis
    Redis -->|"dequeue"| Worker
    API -->|"session read/write"| Redis
    API -->|"reads and writes"| PG
    Worker -->|"reads and writes"| PG
    Worker -->|"stage updates, guest plan"| Redis
    Worker -->|"stage, extract, delete original"| Store
    Worker -->|"embeddings, course selection and project generation"| OpenAI
    Worker -->|"fetch allowlisted boards"| GH
    API -->|"Google OAuth redirect"| Google["Google OAuth 2.0"]
```

## Skill analysis lifecycle

The eight steps live in `backend/app/pipeline_one/`, one directory per step, each with its own
`logic.py`, `schemas.py`, and a README describing its inputs, outputs, and failure modes. The
orchestrator threads a single `PipelineState` through them and updates the run's stage between each.

```mermaid
flowchart TD
    A["POST /analyze<br/>résumé file + JD text"] --> B{"Signed in?"}
    B -->|yes| C["Create Resume + Run rows<br/>rate limit per user"]
    B -->|no| D["Claim the guest's one free analysis<br/>Redis record bound to the gid cookie, 1-hour TTL<br/>separate per-IP abuse cap"]
    C --> E["Enqueue run_pipeline_one on Arq"]
    D --> E

    E --> S1["01 Ingest<br/>size cap + magic-byte type check<br/>stage binary to object storage"]
    S1 --> S2["02 Extract text<br/>pypdf / python-docx → normalize<br/>write .txt, delete staged binary"]
    S2 --> S3["03 Extract skills<br/>FlashText matcher over résumé and JD<br/>→ canonical skill ids"]
    S3 --> S4["04 Gap analysis<br/>matched = résumé ∩ JD<br/>missing = JD − résumé, priority-sorted<br/>fit_score"]
    S4 --> S5["05 Retrieve courses<br/>gap count, then skill-list cosine<br/>top five eligible courses"]
    S5 --> S6["06 Select courses<br/>GPT-6 Luna · coverage and job fit"]
    S6 --> S7["07 Generate projects<br/>GPT-6.1 Terra · showcase and learning projects"]
    S7 --> S8["08 Persist"]

    S8 -->|signed in| P1["Immutable Plan row<br/>run marked completed<br/>extracted skills merged into profile"]
    S8 -->|guest| P2["Plan payload written into<br/>the Redis guest record"]

    P1 --> R["GET /runs/:id polled every 1s<br/>→ redirect to /plans/:id"]
    P2 --> R2["GET /runs/:id polled every 1s<br/>→ plan rendered inline"]
```

After each of stages 1 through 7, the worker saves the stage output and number in a private
Redis checkpoint under the run ID. If the worker is interrupted or a service fails, Arq gives
the same analysis one more attempt. For example, a failure during course selection (stage 6)
resumes with the shortlist from stage 5. Both signed-in and guest runs use this path. The guest
keeps the same trial claim throughout recovery.

A checkpoint includes intermediate text, skill IDs, course choices and generated projects as
they become available. The raw upload stays out of the checkpoint. Each save refreshes its
one-hour expiry, and the worker removes it after completion or terminal failure. If the first
stage fails, the retry can use the original upload. Once the run has reached a later stage,
a missing, invalid or outdated checkpoint ends the run with a message that its progress could
not be restored. The worker never silently replays earlier stages.
User-fixable errors such as an unreadable document or missing technical skills end the run
immediately. A second interrupted execution can trigger a bookkeeping delivery that marks the
run failed and releases the guest's trial without executing the analysis again.

## RAG recommendation pipeline

Each mapped course has a stored vector for its canonical skill list. Course descriptions supply
the lesson evidence for the final selection.

```mermaid
flowchart TD
    G["Missing skill list"] --> V["Top five by gap count, then skill-list cosine"]
    C["Course skill mappings and vectors"] --> V
    V --> A["Course with broadest coverage"]
    V --> B["Different course for job fit"]
    D["Job title and duties"] --> B
    A --> R["Verified recommendations"]
    B --> R
    R --> P["Build learning project from selected course coverage"]
```

The importer and the live query embed the same kind of input with `text-embedding-3-small`:
sorted, distinct canonical skill names. Retrieval uses a single query embedding per nonempty
catalog-backed gap list. A course with seven verified gaps outranks every course covering six.
The selector returns two distinct eligible courses when available. If the catalog covers a gap
with only one course, the report shows that course. If no course qualifies, the list is empty.
The showcase project gets the candidate’s existing skills and role context separately.

## Job matching pipeline

Pipeline 2 lives in `backend/app/pipeline_two/`, runs on the worker's cron at 00:00, 06:00, 12:00,
and 18:00, and can be triggered once on demand with `scripts/trigger_jobs.py` so a fresh deployment
does not start with an empty feed.

```mermaid
flowchart TD
    Cron["Arq cron (every 6 hours)"] --> F1["01 Fetch boards<br/>allowlisted company slugs only<br/>HTTP/2, 500 ms spacing, 3 retries"]
    F1 --> F2["02 Filter recent<br/>updated within 21 days<br/>AND location reads as US or Canada"]
    F2 --> F3["03 Extract skills<br/>strip posting HTML → same FlashText matcher<br/>as the analysis pipeline"]
    F3 --> F4["04 Upsert<br/>job_postings on company + gh_job_id<br/>job_skills fully replaced"]
    F4 --> F5["05 Purge old<br/>delete postings older than 21 days<br/>cascading to job_skills"]

    F5 --> Q["GET /jobs (per-user ranking)"]
    Q --> Q1["Read the user's skill ids"]
    Q1 --> Q2["Count each posting's skills the user has<br/>= overlap"]
    Q2 --> Q3["Rank by coverage, matched count, then opening date"]
    Q3 --> Q4["Return matched and missing<br/>skill chips per posting"]
```

Postings are shared. Each user’s ranking is computed at read time from
their `user_skills` rows. Two users with different profiles get different orderings over the
same data.

## Technology stack

Frontend:

| Concern | Technology | Purpose |
|---|---|---|
| Framework | Next.js 14 (App Router) | Route groups for marketing, auth, and the signed-in app |
| UI | React 18, TypeScript 5 | Typed, component-driven screens |
| Styling | Tailwind CSS 3, Geist | Utility-first styling and typography |
| Motion / icons | `motion`, `lucide-react` | Transitions that respect reduced-motion, icon set |
| API access | `fetch` with `credentials: "include"` | Credentialed cross-origin calls carrying the session cookie |

Backend:

| Concern | Technology | Purpose |
|---|---|---|
| Language | Python 3.12 | Pinned by `.python-version` and `requires-python` |
| Web framework | FastAPI | Async API, dependency injection, generated OpenAPI docs |
| Server | Uvicorn (Gunicorn available) | ASGI server for the web service |
| ORM / migrations | SQLAlchemy 2.0 async, Alembic | Async data access and versioned schema changes |
| Validation / config | Pydantic v2, pydantic-settings | Request and response schemas, typed environment config |
| Task queue | Arq | Redis-backed job queue and cron for both pipelines |
| Auth | Authlib, itsdangerous | Google OAuth flow and the signed OAuth-state cookie |
| HTTP client | httpx with HTTP/2 | Greenhouse board fetching over a reused connection |
| Retries | tenacity | Backoff on transient OpenAI and Greenhouse failures |
| Package manager | uv | Locked, reproducible installs from `uv.lock` |

AI and data:

| Concern | Technology | Purpose |
|---|---|---|
| Embeddings | OpenAI `text-embedding-3-small`, 1536-d | Course corpus and gap queries in one vector space |
| Generation | OpenAI `gpt-6.1-terra` | Showcase project and a learning project when gaps exist |
| Course selection | OpenAI `gpt-6-luna` | Reads shortlisted lesson descriptions for coverage and job fit |
| Optional skill verification | OpenAI `gpt-6-luna` | Checks selected excerpts for additional skills when enabled |
| Corpus mapping | OpenAI `gpt-6-luna` | Offline course-to-skill mapping, validated against the taxonomy |
| Vector search | PostgreSQL + pgvector | Exact cosine distance breaks ties in verified gap coverage |
| Skill matching | FlashText | Rule-based canonical extraction from résumé, JD, and postings |
| Document parsing | pypdf, python-docx | Text extraction from PDF and DOCX uploads |
| File-type detection | python-magic | Magic-byte validation of uploads |
| Prompts | Jinja2 templates | Versioned prompt files checked in beside their step |

Infrastructure, testing, and tooling:

| Concern | Technology | Purpose |
|---|---|---|
| Cache / queue / sessions | Redis 7 | Arq queue, sessions, guest runs, rate-limit counters |
| Object storage | boto3 against S3-compatible storage | Extracted résumé text; MinIO locally, Cloudflare R2 in the deploy runbook |
| Local infrastructure | Docker Compose | Postgres with pgvector, Redis, MinIO, one-shot bucket creation |
| Container image | `python:3.12-slim` + uv | One image, two start commands (web and worker) |
| Tests | pytest, pytest-asyncio, fakeredis, moto, freezegun | Unit and integration tests without live third-party services |
| Lint / format | Ruff | `E`, `F`, `I`, `B`, `UP`, `SIM`, `RET` rule sets, 100-column lines |
| Types | mypy | Strict settings scoped to the `app` package |
| Pre-commit | pre-commit | Ruff, Ruff-format, and mypy on staged backend files |
| Observability | Logfire, Sentry | Request and pipeline spans, error reporting; both optional |

## AI and data implementation

**Model selection.** [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
writes the project briefs. [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)
handles structured tasks such as course selection and optional skill verification. Both models
use `reasoning_effort="none"` to keep interactive requests responsive. The
[model settings](backend/app/llm/models.py) are shared with the offline catalog tools.
The embedding model and the existing course vectors stay the same.

**Model inputs.** FlashText matches résumé and job text against the taxonomy. Retrieval embeds
the missing skills. The first recommendation uses the resulting gaps and course material alone.
Only the second decision receives the posting. The report keeps both explanations.

**Project generation.** The showcase prompt uses résumé strengths and role responsibilities. The
learning prompt receives the course titles and the gaps each one covers. When no course qualifies,
it can produce a self-directed exercise. Each project has a 2,000-token completion limit.
The worker generates both projects in parallel when it finds gaps. A complete match only
requires the showcase project.

**Validated structured output at corpus build time.** `scripts/map_course_skills.py` asks
`gpt-6-luna` at temperature 0 for strict JSON of the form `{"skill_ids": [...]}`, tuned for
precision over recall, and then validates every returned id against the taxonomy. Unknown ids are dropped. `course_skills` therefore contains only the same canonical slugs the
matcher produces, which is what makes retrieval scoring symmetric with gap scoring.

**Taxonomy drift detection.** Because extraction is dictionary-based, a technology the taxonomy does
not know is a technology the system cannot see. `python -m app.nlp.audit <dir>` scans a directory of
résumé and JD text for tokens that look like technologies (CamelCase, dotted names, all-caps
acronyms, tech-shaped suffixes) but that the matcher did not recognize, and reports the ones
recurring across several files as candidate taxonomy gaps. It is strictly read-only; accepted
candidates are added by hand.

**Corpus snapshot.** The catalog contains 3,098 courses across Coursera, Udemy, and
DeepLearning.AI. The manifests include 11,812 mappings to 452 distinct skills.
[Catalog and import procedure](backend/docs/phase-2-course-corpus.md)

## Security and privacy

Only mechanisms present in the code are listed here.

- **OAuth-only authentication.** Google is the sole sign-in method; no password is ever accepted,
  hashed, or stored, and there is no password-reset surface to misconfigure.
- **Opaque server-side sessions.** A session is 32 random URL-safe bytes stored in Redis as
  `session_id → user_id` with a sliding TTL. The browser holds only that id, in an HttpOnly cookie.
  Logout deletes the Redis key, which invalidates the session immediately.
- **Cookie hardening is environment-driven.** `COOKIE_SECURE` and `COOKIE_SAMESITE` are settings,
  set to `true`/`none` for the cross-origin production pairing and `false`/`lax` for local HTTP
  development. The short-lived OAuth-state cookie is separately signed with `SESSION_SECRET`.
- **CSRF double-submit on state-changing writes.** `PATCH /dashboard` and `DELETE /plans/{id}`
  require an `X-CSRF-Token` header matching a readable `csrf_token` cookie issued at sign-in,
  compared with `secrets.compare_digest`. This is defense in depth on top of SameSite, which stops
  being sufficient once the cookie is `SameSite=None`.
- **Explicit CORS allowlist.** Credentialed CORS cannot use a wildcard, so `FRONTEND_ORIGIN` names
  exactly one permitted origin and the allowed methods are enumerated.
- **Rate limiting on the expensive and abusable paths.** Redis fixed-window counters cap guest
  analyses and new guest identities per IP per day (an abuse cap, separate from the one-per-browser
  allowance), signed-in analyses per user per day, and requests to the `/auth/*` endpoints per IP
  per minute. Exceeding a limit returns `429` with `Retry-After`.
- **IP addresses are never stored.** The guest and auth limiters key on a SHA-256 of the client IP
  salted with a value derived from `SESSION_SECRET` and the current UTC date, so the identifier is
  non-reversible and rotates daily.
- **Upload validation before any work happens.** Files over 5 MB are rejected outright, and the file
  type is detected from its contents with libmagic. Filename and browser-declared content type are ignored.
  DOCX validation also checks for `word/document.xml` inside the archive.
- **The original résumé is not retained.** The uploaded binary is staged, parsed, and then deleted;
  only the extracted plain text is kept, under a content-addressed key, and it is fetched through
  signed URLs valid for five minutes. The storage client is bound to one configured bucket and never
  accepts a user-supplied bucket or URL.
- **SSRF guard on outbound fetching.** The Greenhouse client refuses any company slug not on the
  committed allowlist before building a request, so there is no path from user input to an arbitrary
  outbound URL.
- **PII kept out of telemetry.** Logfire is configured to scrub attributes whose keys match
  email/résumé/JD patterns, Sentry runs with `send_default_pii=False`, request tracing records
  method, path, status, and latency but no bodies, and the app's own structured logs identify users
  by UUID. Helpers exist to mask an email or strip emails from free text where one must be
  referenced.
- **No secrets in the repository.** All configuration is read from the environment through
  `pydantic-settings`. Only `.env.example` and `.env.local.example` are committed; `.env` and
  `.env.*` are git-ignored at the repository root.

## Screenshots

All three images are captured from the running application at a 1440 px viewport width. Paths are
exactly as stored under `docs/screenshots/`. Click any screenshot to open it at full resolution.

### Skill gap analyzer

The signed-in entry point. A résumé is dropped into the left panel (PDF or DOCX, up to 5 MB) and the
full job posting is pasted on the right. The submit button stays disabled until both are present;
submitting enqueues a run and navigates to a live, staged progress view.

<p align="center">
  <a href="docs/screenshots/analyze.png">
    <img src="docs/screenshots/analyze.png" alt="SkillBridge analyze screen with a résumé drop zone on the left, a job-description text area on the right, and a disabled &quot;Analyze the gap&quot; button" width="100%">
  </a>
</p>

### How it works

The marketing explainer on the landing page, summarizing the product in three steps: upload the
résumé and the role, get a fit score instead of a keyword count, and receive a plan of courses and
projects ordered by impact.

<p align="center">
  <a href="docs/screenshots/how-it-works.png">
    <img src="docs/screenshots/how-it-works.png" alt="SkillBridge &quot;Three steps from resume to plan&quot; marketing section showing an upload card, a 74% fit-score card, and a plan checklist card" width="100%">
  </a>
</p>

### Landing page

The full landing page shown at the top of this README is also available at
[`docs/screenshots/landing.png`](docs/screenshots/landing.png).

## Testing strategy

The backend test suite lives in `backend/tests/` and is split into unit and integration layers.
`pyproject.toml` sets `asyncio_mode = "auto"`, so async tests need no per-test decorator.

| Layer | Location | What it covers |
|---|---|---|
| Unit | `tests/unit/` | Every pipeline step in isolation, the taxonomy loader and integrity rules, the matcher, the RAG ranker, sessions, CSRF, rate limiting, the LLM client, the Greenhouse client, health checks, models, observability |
| Integration | `tests/integration/` | Route-level tests for analyze, auth, dashboard, jobs, and plans; both pipelines end to end; RAG retrieval against real pgvector; the database schema; the cost ledger; object storage; taxonomy sync |
| Fixtures | `tests/fixtures/` | Labeled résumé and job-description corpora, each `.txt` paired with an `.expected.json` skill-id set, plus a separate synthetic smoke corpus |

External dependencies are faked rather than reached: `fakeredis` for Redis, `moto` for S3-compatible
storage, patched clients for OpenAI, and `freezegun` where time matters. The integration tests that
exercise pgvector and schema behaviour need a real Postgres, which `docker compose up -d db`
provides.

**Matcher quality gate.** `tests/unit/nlp/test_matcher_eval.py` runs the matcher over every labeled
fixture pair and asserts micro-averaged F1 above 0.90. Only the human-labeled top-level corpora
count toward the gate; the synthetic set is excluded, and the test skips cleanly if no labeled
fixtures are present.

**Frontend checks.** The frontend runs ESLint, TypeScript, and a production Next.js build. A Chromium test opens the built app, enters as a guest, reloads the page, and checks that adding and removing a résumé updates the submit button. It uses local session responses for repeatable results.

**Continuous integration.** On pull requests and pushes to `main`, GitHub Actions runs the backend and frontend jobs in parallel. The backend uses PostgreSQL 16 with pgvector and Redis 7, applies the database migrations, and seeds the skills taxonomy. Ruff checks formatting and linting, mypy checks types, and pytest exercises the application. An unexpected test skip fails the job. [CI workflow](.github/workflows/ci.yml)

The course retrieval tests use a small catalog with known vectors and a fixed query embedding to exercise pgvector and course selection. From `backend/`, run `uv run --locked pytest` for the full suite with a migrated local database and Redis. To test the configured OpenAI service against a seeded course catalog, run `uv run --locked pytest tests/integration/test_rag_e2e.py --live-rag`.

To reproduce the frontend checks from `frontend/`, use Node.js 24 and run the following commands.

```sh
npm ci
npm run lint
npm run typecheck
API_PROXY_TARGET=http://127.0.0.1:8000 npm run build
npx playwright install --with-deps --only-shell chromium
npm run test:e2e
```

## API reference

FastAPI serves interactive documentation at `/docs` (Swagger UI) and `/redoc` while the server is
running.

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/healthz` | none | Returns 200 only if Postgres and Redis are reachable, else 503 |
| `GET` | `/readyz` | none | Checks liveness, taxonomy loading, and OpenAI authentication |
| `GET` | `/auth/google/login` | none | Redirect into the Google OAuth consent flow |
| `GET` | `/auth/google/callback` | none | OAuth callback; upserts the user, creates the session, sets `sid` and `csrf_token` |
| `POST` | `/auth/google/logout` | session | Revokes the Redis session and clears both cookies |
| `GET` | `/me` | session | The signed-in user and their target experience level |
| `PATCH` | `/me/target-experience` | session + CSRF | Save the target experience level for job matches |
| `GET` | `/guest/session` | none | Returns guest status, including `established`, `trial_available`, live `run_id`; never creates anything |
| `POST` | `/guest/session` | none | "Continue as guest": issues the HttpOnly `gid` cookie if needed; never spends the allowance |
| `POST` | `/analyze` | optional | Multipart `resume` file + `jd_text`; enqueues a run, returns `202` with `run_id`. Guests: `401 guest_session_required`, `403 guest_trial_used`, `422` invalid input |
| `GET` | `/runs/{run_id}` | optional | Run status, UI stage, and either `plan_id` (signed in) or the inline `plan` (guest) |
| `GET` | `/dashboard` | session | The user's skills grouped by category, with the source résumé filename and date |
| `GET` | `/dashboard/skills` | session | Search for teachable skills to add by name, ID, or alias |
| `PATCH` | `/dashboard` | session + CSRF | Add or remove profile skills, including skills extracted from a résumé |
| `GET` | `/plans` | session | Saved plans filtered by job description (`q`) and minimum fit score (`min_fit`), sorted by `newest` or `oldest` via `sort`, then paginated by `limit` and `offset` |
| `GET` | `/plans/{plan_id}` | session | One full plan: skills, courses with covered skills, and both project documents |
| `DELETE` | `/plans/{plan_id}` | session + CSRF | Delete a saved plan |
| `GET` | `/jobs` | session | Postings at the user's target level, sorted by `sort=match` (default) or `sort=newest`, paginated by `limit` and `offset` |

## Local setup

Prerequisites:

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.12 | Pinned in `backend/.python-version` and `requires-python` |
| uv | current | Installs from `backend/uv.lock`; also used to run every backend command |
| Node.js | 18.17+ | Required by Next.js 14 |
| npm | bundled with Node | `frontend/package-lock.json` is committed |
| Docker | with Compose v2 | Runs Postgres, Redis, and MinIO locally |

Catalog embeddings, live gap embeddings, and generated recommendations use the configured OpenAI API key.

### 1. Backend

```sh
cd backend
uv sync                                  # install dependencies into .venv from uv.lock
cp .env.example .env                     # local defaults are pre-filled; add your OPENAI_API_KEY
                                         # and Google OAuth credentials
docker compose up -d                     # Postgres (pgvector), Redis, MinIO + bucket creation
uv run alembic upgrade head              # apply migrations, create the vector extension and index
```

### 2. Seed the taxonomy and course corpus

The database is empty after migrations, and an analysis cannot retrieve courses from an empty
corpus. Seeding is a separate, idempotent step:

```sh
uv run python scripts/sync_taxonomy_to_db.py
uv run python -m app.catalog_import
```

The importer reads the packaged provider manifests and prepares reusable course skill vectors.
The first import calls OpenAI for embedding inputs that are missing from the database.

### 3. Run the API and the worker

```sh
uv run uvicorn app.main:app --reload     # API on http://localhost:8000
```

In a second terminal:

```sh
cd backend
uv run arq app.workers.settings.WorkerSettings   # analysis jobs + the 6-hour jobs cron
```

Health checks:

```sh
curl http://localhost:8000/healthz       # {"status":"ok","postgres":true,"redis":true}
curl http://localhost:8000/readyz        # adds taxonomy + OpenAI reachability
```

Optionally populate the jobs feed immediately instead of waiting for the cron:

```sh
uv run python scripts/trigger_jobs.py    # enqueues one refresh; the worker must be running
```

### 4. Frontend

```sh
cd frontend
npm install
cp .env.local.example .env.local         # NEXT_PUBLIC_API_URL defaults to http://localhost:8000
npm run dev                              # http://localhost:3000
```

### One-command alternative

`backend/scripts/dev.sh` performs steps 1, 3, and 4 in a single command. It starts the Docker
services and waits for them to be healthy, applies migrations, launches the API, worker, and
frontend as tracked background processes with logs under `backend/.dev-logs/`, waits for
`/healthz`, and stops everything it started on `Ctrl-C`. It deliberately does *not* seed, because
two seeding steps spend OpenAI credits; it prints a reminder if the `skills` table is empty.

```sh
cd backend
./scripts/dev.sh                         # infra + migrate + serve everything
./scripts/dev.sh --no-serve              # infra + migrate only
```

## Local infrastructure with Docker

`backend/docker-compose.yml` is local-development only and defines four services:

| Service | Image | Port | Purpose |
|---|---|---|---|
| `db` | `pgvector/pgvector:pg16` | 5432 | Postgres with the `vector` extension available; health-checked with `pg_isready`; data persisted in the `pgdata` volume |
| `redis` | `redis:7-alpine` | 6379 | Arq queue, sessions, guest runs, rate-limit counters; health-checked with `redis-cli ping` |
| `minio` | `minio/minio:latest` | 9000 (S3), 9001 (console) | Free, offline, S3-compatible stand-in for Cloudflare R2; data in the `miniodata` volume |
| `minio-setup` | `minio/mc:latest` | None | One-shot container that waits for MinIO, creates the `skillbridge-resumes` bucket, and exits; idempotent |

```sh
docker compose up -d                     # start everything
docker compose ps                        # confirm db and redis are healthy
docker compose logs -f db                # tail Postgres logs
docker compose down                      # stop, keeping volumes
docker compose down -v                   # stop and wipe volumes (re-seeding required afterwards)
```

The MinIO console is at `http://localhost:9001` with the development credentials from
`.env.example`. Pointing `R2_ENDPOINT_URL` at MinIO is what switches the storage client from
Cloudflare R2 to local path-style addressing; leaving it empty derives a Cloudflare endpoint from
`R2_ACCOUNT_ID`.

## Environment variables

Backend variables are read by `app/config.py`; the committed
[`backend/.env.example`](backend/.env.example) documents each one inline and ships working local
defaults for everything except the credentials you must supply yourself. Keep real values in git-ignored `.env` files.

| Variable | Service | Required | Description |
|---|---|---|---|
| `APP_ENV` | backend | no | `development` or `production`; tags Logfire and Sentry events. Defaults to `development` |
| `DATABASE_URL` | backend | yes | Postgres URL using the async driver. Must use `postgresql+asyncpg://` |
| `REDIS_URL` | backend | yes | Redis URL for the Arq queue, sessions, guest runs, and rate limits |
| `OPENAI_API_KEY` | backend | yes | Access to `text-embedding-3-small`, `gpt-6-luna` and `gpt-6.1-terra` |
| `SKILL_EVIDENCE_ENABLED` | worker | no | Enable additional source-based skill checks. Defaults to `false`. |
| `R2_ACCOUNT_ID` | backend | yes | Cloudflare account id; used to derive the storage endpoint when no override is set |
| `R2_ACCESS_KEY_ID` | backend | yes | Object-storage access key |
| `R2_SECRET_ACCESS_KEY` | backend | yes | Object-storage secret key |
| `R2_BUCKET` | backend | yes | Bucket holding extracted résumé text |
| `R2_ENDPOINT_URL` | backend | no | Set to `http://localhost:9000` to use MinIO locally; leave empty for Cloudflare R2 |
| `GOOGLE_CLIENT_ID` | backend | yes | Google OAuth client id |
| `GOOGLE_CLIENT_SECRET` | backend | yes | Google OAuth client secret |
| `OAUTH_REDIRECT_URI` | backend | no | Callback URL; must be allowlisted in the Google console. Defaults to the local callback |
| `SESSION_SECRET` | backend | yes | Signs the OAuth-state cookie and seeds the daily IP-hash salt; use 32+ random bytes |
| `SESSION_COOKIE_NAME` | backend | no | Session cookie name. Defaults to `sid` |
| `SESSION_TTL_SECONDS` | backend | no | Sliding session lifetime. Defaults to `604800` (7 days) |
| `COOKIE_SECURE` | backend | no | HTTPS-only cookies. Defaults to `false`; must be `true` in production |
| `COOKIE_SAMESITE` | backend | no | `lax`, `strict`, or `none`. Defaults to `lax`, which is also correct in production because the frontend proxies `/api` same-origin |
| `FRONTEND_ORIGIN` | backend | no | The single origin allowed to make credentialed requests. Defaults to `http://localhost:3000` |
| `SENTRY_DSN` | backend | no | Empty disables Sentry entirely |
| `LOGFIRE_TOKEN` | backend | no | Leave empty to keep Logfire local and disable export |
| `NEXT_PUBLIC_API_URL` | frontend | prod: yes | Base URL the browser calls. Production builds use `/api` (same-origin, proxied). Falls back to `http://localhost:8000` |
| `API_PROXY_TARGET` | frontend | prod: yes | Backend base URL that `/api/:path*` is rewritten to (`next.config.mjs`). Read at **build** time. Defaults to `http://localhost:8000` |

## Deployment

The live application is served at **[skillbridge.cv](https://skillbridge.cv/)**. After both CI jobs pass on the current `main` commit, the release job fast-forwards `production` to that exact commit. The Railway frontend, API, and worker follow `production`. A failed check leaves the currently deployed revision in place.

The repository's deployment configuration targets Railway for the backend, with the frontend
deployed separately as a Next.js application on a different origin. The [deployment runbook](backend/docs/deploy.md) covers the
environment contract, provisioning order, first-boot seeding, OAuth and CORS wiring, verification,
and rollback.

| Component | Where it runs | Configuration in this repository |
|---|---|---|
| Frontend | Railway service running Next.js at `skillbridge.cv` | In `frontend/`, `next.config.mjs` proxies `/api/:path*` to the backend; build with `NEXT_PUBLIC_API_URL=/api` and `API_PROXY_TARGET` |
| API / web service | Railway service built from `backend/Dockerfile` | [`backend/railway.toml`](backend/railway.toml) starts `uvicorn app.main:app`, health-checks `/healthz`, restarts on failure |
| Background worker | Railway service, same image, different start command | [`backend/railway.worker.toml`](backend/railway.worker.toml) starts `arq app.workers.settings.WorkerSettings`; no health check |
| Database | Managed Postgres with pgvector | `DATABASE_URL` must use `postgresql+asyncpg://`; the first migration creates the extension and HNSW index |
| Cache / queue | Managed Redis | `REDIS_URL`; shared by the API and the worker |
| Object storage | Cloudflare R2 bucket, S3-compatible | Four `R2_*` variables; leave `R2_ENDPOINT_URL` empty in production |
| Migrations | Web service pre-deploy hook | `preDeployCommand = "alembic upgrade head"` runs once per release; the worker never repeats it |

Production-specific settings that differ from local development:

- The browser only talks to `https://skillbridge.cv`; the Next.js server proxies `/api/:path*` to the
  FastAPI service, so cookies are first-party: `COOKIE_SECURE=true`, `COOKIE_SAMESITE=lax`.
- `FRONTEND_ORIGIN=https://skillbridge.cv` (CORS is effectively unused for same-origin calls).
- `OAUTH_REDIRECT_URI=https://skillbridge.cv/api/auth/google/callback`, allowlisted in the Google Cloud
  console.
- `R2_ENDPOINT_URL` left empty so the Cloudflare endpoint is derived from `R2_ACCOUNT_ID`.
- `APP_ENV=production`, plus `SENTRY_DSN` and `LOGFIRE_TOKEN` if telemetry is wanted.

The web pre-deploy hook syncs the taxonomy, imports the course manifests, and backfills skill-list
vectors before the new worker uses them. The first release with `course_skill_embeddings` needs
OpenAI access for this backfill. The importer reuses current vectors on subsequent releases.

## Project structure

```
level-up-llm-skill-analyzer/
├── backend/
│   ├── app/
│   │   ├── api/                    FastAPI routers: analyze, auth, dashboard, jobs, plans, health
│   │   ├── auth/                   Google OAuth flow, Redis-backed sessions
│   │   ├── common/                 CSRF, typed errors, file-type detection, HTML stripping, rate limits
│   │   ├── db/                     Async engine/sessionmaker and the shared Redis client
│   │   ├── greenhouse/             Allowlisted Greenhouse job-board client
│   │   ├── llm/                    OpenAI chat client with retries, embeddings, cost ledger
│   │   ├── models/                 SQLAlchemy models
│   │   ├── nlp/                    Taxonomy loader, FlashText matcher, text cleaning, drift audit CLI
│   │   ├── pipeline_one/           Analysis pipeline, one directory per step (01_ingest … 08_persist)
│   │   ├── pipeline_two/           Jobs pipeline (01_fetch_boards … 05_purge_old)
│   │   ├── rag/                    pgvector retrieval and fallback course ranking
│   │   ├── schemas/                Pydantic request/response DTOs
│   │   ├── storage/                S3-compatible object storage client
│   │   ├── workers/                Arq worker settings, tasks, queue helper
│   │   ├── config.py               Environment-driven settings
│   │   ├── deps.py                 Shared FastAPI dependencies
│   │   ├── observability.py        Logfire + Sentry wiring, PII scrubbing
│   │   └── main.py                 Application factory and middleware
│   ├── alembic/                    Migrations, including the pgvector extension and HNSW index
│   ├── data/
│   │   ├── taxonomy/               skills.json + categories.json (the canonical vocabulary)
│   │   └── companies.json          Greenhouse board allowlist
│   ├── docs/                       Deploy runbook, course-corpus report
│   ├── scrapers/                   Offline course-corpus tooling; never imported by app/
│   ├── scripts/                    Seeding, taxonomy build, dev bring-up, one-off job trigger
│   ├── tests/                      unit/, integration/, and labeled fixtures/
│   ├── docker-compose.yml          Local Postgres + Redis + MinIO
│   ├── Dockerfile                  One image for both the web and worker services
│   ├── railway.toml                Web service configuration
│   ├── railway.worker.toml         Worker service configuration
│   └── pyproject.toml              Dependencies, Ruff, mypy, and pytest configuration
├── frontend/
│   ├── app/
│   │   ├── (marketing)/            Landing, about, contact, privacy, terms, resources
│   │   ├── (auth)/                 Sign-in
│   │   └── (app)/                  Analyze, running, plans, saved, dashboard, jobs
│   ├── components/                 app/, landing/, and ui/ component groups
│   ├── lib/api/                    Typed API clients with credentialed fetch and CSRF headers
│   └── package.json
├── docs/screenshots/               README screenshots
├── skills_tax/                     Taxonomy seed data and authoring notes
└── JD-Resumes_examples/            Sample résumés and job descriptions for manual testing
```

## Known limitations

- **Catalog depth varies by skill.** A rare skill can have fewer than two eligible courses
  across the Coursera, Udemy and DeepLearning.AI manifests.
- **A skill outside the taxonomy is invisible.** Extraction is a dictionary match, so an emerging
  technology absent from `skills.json` is never detected on either side. The audit CLI surfaces
  candidates, but adding them is a manual step.
- **Course coverage counts distinct skills.** A short course and a long course can have the
  same coverage count. The selection step uses their lesson descriptions to assess what they teach.
- **Some employers leave the experience level unclear.** Jobs without a recognizable title
  level or experience requirement are left out of personalized results.
- **Guest results are ephemeral.** A guest run and its plan expire from Redis one hour after the last
  write, and there is no way to recover one afterwards.
- **Job coverage is narrow by construction.** Only 25 allowlisted Greenhouse boards are polled, only
  US and Canada postings are stored, and only the last 21 days are retained.
- **Course recommendations are limited to the retrieved five.** A specialist course outside
  that shortlist can still be relevant. The report lists missing skills that the selected courses leave uncovered.
- **Generation time varies.** Longer briefs and retries can extend step 07. The UI polls for
  progress while the worker records latency, token usage and estimated cost for each call.
- **Coverage reflects catalog tags.** A lesson can only receive credit for a mapped skill.
  New or changed skill lists are embedded during catalog import.

## Future improvements

- Extend coverage of rare skills in the course catalog.
- Add more job sources beyond Greenhouse, and widen the location filter beyond the US and Canada.
- Distinguish required from preferred skills in the job description and weight the fit score
  accordingly, matching how the landing page frames scoring.
- Persist a job title and company on plans so the saved-plans list shows the role rather than a
  derived heading.
- Give guests an option to claim a completed run by signing in before its TTL expires.

## Authors

- **Ahmed Ali** · [GitHub](https://github.com/AhmedKamal-41)
- **Surjo Barua** · [GitHub](https://github.com/Surfs101)
- **Jiayu Ouyang** · [GitHub](https://github.com/3ouyang3)
- **Ibnan Hasan**

---

<div align="center">

[Live demo](https://skillbridge.cv/) · [Star this repo](https://github.com/AhmedKamal-41/level-up-llm-skill-analyzer)

</div>
