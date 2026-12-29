# Deployment runbook for the SkillBridge backend on Railway

The topology (design §5) uses **two Railway services from one repo + one image**. The `web`
service runs FastAPI and the `worker` service runs Arq (Pipeline 1 jobs + the 6-hour jobs cron).
The backend also uses managed **Postgres (pgvector)**, **Redis**, and a **Cloudflare R2** bucket. The
Next.js frontend serves `https://skillbridge.cv` and proxies `/api/:path*` to the `web`
service's `/:path*` (`frontend/next.config.mjs`), so the browser only ever talks to one
origin and every cookie is first-party.

Config-as-code lives in `railway.toml` (web) and `railway.worker.toml` (worker); the
image is `Dockerfile`. The steps below (provisioning, secrets, DNS) are **human steps**.

---

## Automatic releases

Configure the frontend, web, and worker to deploy from the `production` branch. The [GitHub Actions workflow](../../.github/workflows/ci.yml) fast-forwards this branch after both the backend and frontend checks pass on `main`. Each Railway service builds the same tested commit. Apply fixes through a pull request to `main`.

## 1. Environment-variable contract

Set these on **both** services (Railway → service → Variables). Reference them from the
shared Postgres/Redis via Railway variable references where possible.

| Variable | Required | Prod value / example | Notes |
|---|---|---|---|
| `APP_ENV` | yes | `production` | Tags Logfire/Sentry env. |
| `DATABASE_URL` | yes | `postgresql+asyncpg://…` | **Must use the `+asyncpg` driver.** Railway's Postgres gives a `postgresql://` URL. Prepend `+asyncpg` (or set a reference and edit the scheme). |
| `REDIS_URL` | yes | `redis://…` | Railway Redis. Queue + sessions + guest runs + rate limits. |
| `OPENAI_API_KEY` | yes | `sk-…` | Access to `text-embedding-3-small`, `gpt-6-luna` and `gpt-6.1-terra`. |
| `R2_ACCOUNT_ID` | yes | `<cf-account-id>` | Cloudflare R2. |
| `R2_ACCESS_KEY_ID` | yes | `<key>` | R2 API token. |
| `R2_SECRET_ACCESS_KEY` | yes | `<secret>` | R2 API token. |
| `R2_BUCKET` | yes | `skillbridge-resumes` | Holds extracted resume `.txt` only. |
| `R2_ENDPOINT_URL` | no | *(empty)* | Local-dev override to point storage at MinIO. **Leave empty in prod** so the app derives the endpoint from `R2_ACCOUNT_ID`. |
| `GOOGLE_CLIENT_ID` | yes | `<id>.apps.googleusercontent.com` | OAuth. |
| `GOOGLE_CLIENT_SECRET` | yes | `<secret>` | OAuth. |
| `OAUTH_REDIRECT_URI` | yes | `https://skillbridge.cv/api/auth/google/callback` | Goes through the frontend's `/api` proxy. Must be allowlisted in the Google console (step 5). |
| `SESSION_SECRET` | yes | 32+ random bytes | Signs the OAuth-transaction cookie **and** seeds the guest IP daily-salt. Rotating it invalidates in-flight sign-ins and rotates the salt (sessions and guest identities are Redis-backed and survive). |
| `SESSION_COOKIE_NAME` | no | `sid` | Default is fine. |
| `SESSION_TTL_SECONDS` | no | `604800` | 7-day sliding session. |
| `COOKIE_SECURE` | **yes (prod)** | `true` | HTTPS-only cookies (`sid`, `csrf_token`, guest `gid`, OAuth state). |
| `COOKIE_SAMESITE` | **yes (prod)** | `lax` | Same-origin via the `/api` proxy, so `lax` works (and keeps CSRF protection). |
| `FRONTEND_ORIGIN` | **yes (prod)** | `https://skillbridge.cv` | The CORS allowlist (credentialed CORS can't use `*`). Exactly the frontend's origin. |
| `SENTRY_DSN` | no | `https://…@sentry.io/…` | Empty → Sentry disabled (safe no-op). |
| `LOGFIRE_TOKEN` | no | `<token>` | Empty → Logfire local no-op (nothing leaves the box). |

There is **no plaintext-secret file** in the repo or image. Everything is env-only,
and a pre-commit secret scanner blocks `.env` commits. `.env.example` mirrors this list.

**Frontend service** (root directory `frontend/`). Both variables are read by `next build`,
so they must be present at **build time**; change either → redeploy (rebuild) the frontend.

| Variable | Value | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `/api` | The browser calls same-origin `/api/...`. Inlined into the JS bundle at build. |
| `API_PROXY_TARGET` | the `web` service's URL, e.g. `https://<web>.up.railway.app` | Where `/api/:path*` is proxied. No trailing slash, no `/api`. The build fails fast if `NEXT_PUBLIC_API_URL` is a path and this is unset. |

---

## 2. Provision the managed services

1. **Postgres + pgvector.** Add Railway's Postgres plugin. Enable pgvector: the first
   migration runs `CREATE EXTENSION IF NOT EXISTS vector`, so no manual step is needed
   as long as the image/version supports it (Railway's Postgres does). Copy its
   connection URL into `DATABASE_URL` (switch the scheme to `postgresql+asyncpg://`).
2. **Redis.** Add Railway's Redis plugin; copy its URL into `REDIS_URL`.
3. **Cloudflare R2.** Create a bucket (`skillbridge-resumes`) and an API token scoped
   to that bucket; fill the four `R2_*` vars. Egress is free; the bucket holds only the
   extracted resume `.txt` files.

---

## 3. Create the two Railway services

Both point at this repo with **root directory = `backend/`** and build the `Dockerfile`.

- **Web.** `railway.toml` configures the API health check at `/healthz`. Its pre-deploy
  command migrates the database, syncs the taxonomy and imports the course catalog.
- **Worker.** Set its config path to `railway.worker.toml`. Its pre-deploy command
  checks the catalog every 15 seconds with `python -m app.catalog_import --verify-only`.
  When the skill mappings and course vectors are ready, Railway starts
  `arq app.workers.settings.WorkerSettings`. If the check times out after 30 minutes,
  inspect the web import logs, finish the import and redeploy the worker.

Set the env-var contract (section 1) on both services.

---

## 4. Verify the initial course import

The web release loads the packaged manifests on first boot and fills the stored
skill-list vectors. Each committed batch survives an interrupted import. Once the
release completes, check the catalog against the same database from `backend/`:

```bash
uv run python -m app.catalog_import --verify-only
```

---

## 5. Point OAuth + CORS at the real domains

1. **Google Cloud console** (OAuth client): the authorized redirect URI is
   `https://skillbridge.cv/api/auth/google/callback`; the authorized JavaScript origin is
   `https://skillbridge.cv`. Set `OAUTH_REDIRECT_URI` to exactly the redirect URI.
2. **CORS**: `FRONTEND_ORIGIN=https://skillbridge.cv`.
3. **Cookies**: `COOKIE_SECURE=true` + `COOKIE_SAMESITE=lax`. The API is same-origin
   through the proxy, so cookies are first-party.

---

## 6. Verify

- `GET https://skillbridge.cv/api/healthz` → **200** `{"status":"ok",…}` (Postgres +
  Redis reachable, through the proxy). Railway's healthcheck polls `/healthz` on `web`.
- `curl -sI https://skillbridge.cv/api/auth/google/login` → **302** to
  `accounts.google.com` with `redirect_uri=https%3A%2F%2Fskillbridge.cv%2Fapi%2Fauth%2Fgoogle%2Fcallback`.
- `GET https://skillbridge.cv/api/readyz` → **200** `{"status":"ready",…}` (adds
  taxonomy-loaded + OpenAI-authenticates). If `readyz` is 503 but `healthz` is 200,
  check `OPENAI_API_KEY` and that seeding (section 4) ran.
- Sign in end-to-end at `https://skillbridge.cv`: Google → callback → `/analyze`;
  `/api/me` returns the user; a completed plan appears in Saved Plans. Confirm the `sid`
  cookie is `HttpOnly; Secure; SameSite=Lax` on `skillbridge.cv`. Sign out → `/api/me` 401.
- Guest: Continue as guest → one analysis completes; a second submission shows the
  "You’ve used your free analysis…" message.

---

## 7. Go-live checklist

- [ ] Postgres, Redis, R2 provisioned; env contract set on **both** services.
- [ ] `DATABASE_URL` uses `postgresql+asyncpg://`.
- [ ] Web deploy ran `alembic upgrade head` (check the deploy logs); `alembic current`
      is at head.
- [ ] Taxonomy synced (`skills` populated) and course corpus seeded (`courses` /
      `course_skill_embeddings` populated).
- [ ] Google OAuth redirect URI + JS origin allowlisted; `OAUTH_REDIRECT_URI` matches.
- [ ] `FRONTEND_ORIGIN=https://skillbridge.cv`; `COOKIE_SECURE=true`; `COOKIE_SAMESITE=lax`.
- [ ] Frontend built with `NEXT_PUBLIC_API_URL=/api` and `API_PROXY_TARGET` set.
- [ ] `/healthz` and `/readyz` both 200.
- [ ] One real signed-in analysis produces a saved plan; `/jobs` returns ranked jobs
      after the first cron run (or trigger `refresh_jobs` once).
- [ ] Sentry receiving events and Logfire receiving spans (if their tokens are set).

---

## Rollback

Railway keeps every build, so you can redeploy a previous release in one click. Migrations follow
expand → migrate → contract (design §13), so a previous image stays compatible with the
current schema for the common case.
