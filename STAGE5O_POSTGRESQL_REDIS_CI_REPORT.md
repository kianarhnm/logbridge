# LogBridge — Stage 5O PostgreSQL 16 & Redis 7 CI Report

**Audit Timestamp (UTC):** `2026-12-30T12:13:22Z`–`2026-12-30T12:14:21Z`
**Repository:** `kianarhnm/logbridge` (`main` @ `424304df41b5fc2977805f61dc2560c883e3de33`)
**Status Summary:**
- PostgreSQL 16 CI: **`FAILED`** (Run `#34` skipped migrate/schema after migration consistency check failed; full pytest failed)
- Redis 7 CI: **`BLOCKED`** (service declared in workflow, unverified downstream because migrate/pytest failed)
- Django 5.1 system checks: **`VERIFIED`** (`Backend PostgreSQL CI #34` step 8 `success`)
- Pytest (PostgreSQL 16): **`FAILED`** (`Backend PostgreSQL CI #34` job `Full Backend Pytest Regression Suite`, step 7)
- Ruff static checks: **`VERIFIED`** (`Backend PostgreSQL CI #34` step 14 `success`)

---

## 1. Scope

Audit of `.github/workflows/backend-postgres-ci.yml`, `.github/workflows/generate-django-migrations.yml`, historical GitHub Actions run records, and exact CI failure point tracing.

## 2. Exact Evidence (GitHub Actions API)

- **Workflow Configuration:** `.github/workflows/backend-postgres-ci.yml`
  - **Services:** `postgres:16-alpine` (`logbridge_ci` & `logbridge_ci_full`), `redis:7-alpine` (`redis-cli ping` healthcheck), `REDIS_URL=redis://127.0.0.1:6379/0`.
  - **Python Version:** `backend/.python-version` = `3.12` (Django `>=5.1,<5.2`).
  - **Path filter:** Runs on pushes touching `backend/**` or `.github/workflows/backend-postgres-ci.yml` (hence Stage 5L `9831ec7986`, Stage 5M `267d813407`, and Stage 5N `424304df41` did not trigger Backend CI).
- **Last Green Run:** `#21` (`50632683716`, commit `eb3c59a4dd`, `2026-12-20T13:41:58Z`) — BOTH jobs `success`.
- **Consecutive Failures:** **13 consecutive failures** (`#22` `3069897a9f` `2026-12-27T13:01:47Z` through `#34` `4aab9acf01` `2026-12-30T11:13:23Z`).
- **Latest Run `#34` (`52738145944` on `4aab9acf01`):**
  - Job 1 (`Backend Verify, Migrations, Schema & Focused Pytest (PostgreSQL 16)`):
    - `1. Python bytecode compile` → `success`
    - `2. Django system checks` → `success`
    - **`3. Verify migration consistency (no pending model changes)` → `failure`**
    - `4. Apply migrations to fresh PG16` through `7. Related tests` → `skipped`
    - **`8. Run Ruff static checks` → `success`**
  - Job 2 (`Full Backend Pytest Regression Suite (PostgreSQL 16)`):
    - **`Run full pytest suite against PostgreSQL 16` → `failure`**
  - Artifacts uploaded (`expired=False`): `backend-postgres-verify-artifacts` (`18235757162`), `backend-postgres-pytest-report` (`18235614185`).
- **Migration Generation Workflow (`.github/workflows/generate-django-migrations.yml`):** `0` runs recorded in the top 30–40 GitHub Actions runs.

## 3. Commands Executed

- GitHub Actions REST API queries (`runs`, `jobs`, `artifacts`, `commits/3069897a9f`).
- Local inspection of `.github/workflows/backend-postgres-ci.yml`, `backend/requirements/base.txt`, and `backend/.python-version`.
- Local `python3 -m compileall -q backend` (`exit 0`) and 13 pure-Python `unittest` suites (`126/126 OK` in Stage 5N; no source changes occurred since Stage 5N).

## 4. Known Limitations & Remaining Blockers

- Unauthenticated requests to GitHub Actions log/artifact download endpoints return **`HTTP 403`**, so individual pytest failure stack traces from run `52738145944` cannot be read inside this sandbox.
- Local sandbox lacks `django`, `pytest`, `ruff`, `psycopg`, `psql`, `redis-cli`, and `docker`.
- **Do not treat passing Django system checks or passing Ruff as proof of PostgreSQL 16 / Redis 7 runtime readiness.**

## 5. Next Required Action

1. Download run `52738145944` artifacts from GitHub UI/CLI with authenticated access to inspect the exact pytest failure breakdown alongside the migration drift.
2. Execute `generate-django-migrations.yml` (blank `apps` input) and commit the validated migrations on a PR touching `backend/**`.
3. Confirm **`Backend PostgreSQL CI`** turns `success` across both jobs (clean DB migration, schema check, focused & full pytest including tenant isolation, RBAC, policy evaluation, evidence integrity, SoD, and Stages 5F–5N regression suites).
