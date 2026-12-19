# LogBridge Deployment, Observability & CI Operations Guide

## 1. Environment & Database Requirements
- **Python**: `3.11+` (`backend/.python-version`).
- **Database**: PostgreSQL `16` (no silent SQLite fallback in staging/production).
- **Required Production Env Vars (`config.settings.prod`)**:
  - `DJANGO_SECRET_KEY`, `DATABASE_URL` (or `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_SSLMODE`), `REDIS_URL`
  - `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` (`CORS_EXPOSE_HEADERS` exposes `Retry-After`, `X-Correlation-ID`, and `X-Response-Time-Ms` for cross-origin SPA clients)
  - `FRONTEND_APP_URL`, `AUTH_REFRESH_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`
  - `AUTH_REFRESH_COOKIE_SAMESITE` (`"Lax"` for custom subdomains; `"None"` only when frontend/API are on distinct registrable domains).
- **Vercel & Decoupled SPA Checklist**:
  - Set Vercel **Root Directory** to `backend` for the Django project (`backend/vercel.json` specifies `"framework": "django"`, `backend/config/wsgi.py` exposes `app = application`).
  - Ensure **all** required env vars (`DJANGO_SECRET_KEY`, `DATABASE_URL` or `POSTGRES_*`, `REDIS_URL` using `redis://` or `rediss://`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`) are present in both Production and Preview scopes, because `config/settings/prod.py` fails closed at import time (including during build/`collectstatic`).
  - For the separate React SPA Vercel project (whose root `vercel.json` rewrites `/(.*)` to `/index.html`), set `VITE_API_BASE_URL` **at build time** to the deployed backend origin (no trailing slash); leaving it empty causes `/api/*` requests to return `index.html`.
  - Prefer subdomains of the same registrable domain (e.g., `app.example.com` and `api.example.com`) with `SameSite=Lax`, since browsers may block cross-site refresh cookies between separate `*.vercel.app` origins (Public Suffix List).

---

## 2. Runtime Observability & Health Endpoints
- **HTTP Request Middleware (`apps.core.middleware.RequestObservabilityMiddleware`)**:
  - Propagates incoming sanitized `X-Correlation-ID` / `X-Request-ID` or generates a UUID4 correlation ID.
  - Emits `X-Correlation-ID` and `X-Response-Time-Ms` headers on every response.
  - Records bounded in-process latency (avg, p95, max), 4xx/5xx counts, and slow requests (`LOGBRIDGE_SLOW_REQUEST_MS`, default `1000` ms) without logging Authorization headers, cookies, or request bodies.
- **Public Health Probe**: `GET /api/health/` executes `SELECT 1` and returns `200 {"status": "ok", "database": "connected"}` or `503 {"status": "error", "database": "unavailable"}`.
- **Platform Admin Observability (`GET /api/v1/platform/observability/`)**:
  - Restricted strictly to verified `PlatformAdmin` superusers.
  - Returns live DB probe latency, applied migration count, bounded HTTP runtime latency/error metrics, 24h `RawTelemetryRecord` ingestion health (processed/duplicate/failed/retryable counts), `ServiceIntegration` status counts, and overdue grant/invitation/support-session sweep backlogs.

---

## 3. Operational Maintenance Commands
Run from `backend/` using the active environment settings module:

```bash
# 1. Synchronize central RBAC permission catalog after deployments
python manage.py sync_rbac_catalog

# 2. Preview overdue grants, invitations, and support access sessions
python manage.py sweep_expired_access --dry-run

# 3. Expire overdue external access & support sessions (recommended on cron / scheduler)
python manage.py sweep_expired_access --limit 500
```

`sweep_expired_access` is transactional, bounded, and idempotent; it transitions past-due `ACTIVE` `CollaborationAccessGrant` rows, expired `REQUESTED` `CollaborationRequest` invitations, and past-due `SupportAccessSession` rows to `expired` without altering audit history.

---

## 4. PostgreSQL 16 Verification & GitHub Actions CI
The repository includes `.github/workflows/backend-postgres-ci.yml` (`Backend PostgreSQL CI`), configured with least-privilege permissions (`contents: read`), Python from `backend/.python-version` (`3.12`, matching `requires-python = ">=3.11"`), and ephemeral `postgres:16-alpine` service containers. It defines two jobs:

1. **`backend-postgres-verify`** (disposable DB `logbridge_ci` on `127.0.0.1:5432`):
   - Installs strictly from `requirements/dev.txt` (with pip caching over `backend/requirements/*.txt`), runs `python -m pip check`, and records `test-results/pip-freeze.txt`.
   - Verifies the target is a disposable local test DB via `python scripts/check_ci_database_target.py --expected-db logbridge_ci` and asserts PostgreSQL major version `16` (`server_version_num` in `160000..169999`).
   - Executes 8 required checks in order (any failure fails the job; no `continue-on-error`):
     1. `python -m compileall -q .`
     2. `python manage.py check`
     3. `python manage.py makemigrations --check --dry-run`
     4. `python scripts/check_ci_database_target.py --expected-db logbridge_ci && python manage.py migrate --noinput && python manage.py migrate --check`
     5. `python scripts/verify_postgres_schema.py`
     6. `pytest tests/test_changes.py -v --tb=short -ra --junitxml=test-results/pytest-changes.xml`
     7. `pytest tests/test_incidents.py tests/test_incident_correlation_rca.py tests/test_observability_phase46.py tests/test_telemetry.py tests/test_opentelemetry_integrations.py tests/test_rbac.py tests/test_resource_grants.py tests/test_organizations.py -v --tb=short -ra --junitxml=test-results/pytest-related.xml`
     8. `ruff check --output-format=full .` (rules `E`, `F`, `I`, `UP`, `B`, `DJ`; ignore `E501`)
   - Writes a per-step outcome table to `$GITHUB_STEP_SUMMARY` and uploads `backend/test-results/` (`pip-freeze.txt`, JUnit XML files, and `.log` transcripts) for 14 days via artifact `backend-postgres-verify-artifacts`.
2. **`backend-full-regression`** (disposable DB `logbridge_ci_full` on `127.0.0.1:5432`):
   - Runs the complete `pytest` suite configured in `backend/pyproject.toml` (`testpaths = ["tests", "apps/services/tests"]`, 25 files / 210 test functions, including `tests/test_postgres_concurrency_and_constraints.py`).
   - Runs automatically on `push` (`main`, `master`, `develop`) and `pull_request` touching `backend/**` or `.github/workflows/backend-postgres-ci.yml`, and on `workflow_dispatch` unless `run_full_suite` is unchecked. Uploads `backend-postgres-pytest-report` for 14 days.

> **Dependency lockfile note**: `backend/requirements/base.txt`, `dev.txt`, and `prod.txt` currently declare bounded version ranges (no committed lockfile). CI logs `pip-freeze.txt` for auditability; to freeze exact transitive versions later in a provisioned Python/pip environment, generate a lockfile (for example with `pip-compile` or `uv pip compile`) and verify it in CI before pinning.

> **Database isolation**: `pytest-django` runs against Django's isolated `test_<POSTGRES_DB>` database (e.g., `test_logbridge_ci`) and tears it down automatically, while `manage.py migrate` and `verify_postgres_schema.py` target the disposable `logbridge_ci` container database. Never set `TEST_USE_POSTGRES=true` against a shared or production database; `scripts/check_ci_database_target.py` rejects non-local hosts and non-disposable database names.

### How to Trigger CI on GitHub
Because sandboxed build environments may lack PostgreSQL 16, `pip`, `pytest`, `ruff`, Docker, and Git metadata, run authoritative PostgreSQL 16 verification in GitHub Actions via:
1. **Push** changes touching `backend/**` or `.github/workflows/backend-postgres-ci.yml` to `main`, `master`, or `develop`.
2. **Open or update a Pull Request** modifying `backend/**` or `.github/workflows/backend-postgres-ci.yml`.
3. **Manual Dispatch**: On GitHub, open **Actions -> Backend PostgreSQL CI -> Run workflow** (`workflow_dispatch`, optionally toggling `run_full_suite`), or via GitHub CLI:
   ```bash
   gh workflow run backend-postgres-ci.yml
   ```

---

## 5. Backup, Recovery & Rollback Checklist
- **Pre-release backup**: Capture a logical PostgreSQL snapshot before running schema migrations in staging/production (`pg_dump --format=custom --no-owner --file=logbridge_$(date -u +%Y%m%dT%H%M%SZ).dump "$DATABASE_URL"`), and verify encrypted off-host retention on the managed database provider (automated PITR recommended).
- **Restore drill**: Periodically restore into a disposable database (`pg_restore --clean --if-exists --no-owner --dbname="$RESTORE_DB_URL" <backup.dump>`), then run `python manage.py migrate --check` and `GET /api/health/` to confirm schema and connectivity parity.
- **Migration & release rollback**: Keep migrations backward-compatible across adjacent releases (expand-and-contract). If a deploy fails health probes (`GET /api/health/` returns `503`), roll back the application deployment artifact first, verify DB connectivity, and only revert additive migrations if explicitly safe (`python manage.py migrate <app> <previous_migration>`).
- **Secrets rotation**: Rotate `DJANGO_SECRET_KEY` and integration credentials on a documented schedule. When rotating `CHANGE_WEBHOOK_SIGNING_KEY`, follow the dual-key rollover documented in `CHANGE_IMPACT_ANALYSIS.md`.

