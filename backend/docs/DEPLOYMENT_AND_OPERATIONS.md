# LogBridge Deployment, Observability & CI Operations Guide

## 1. Environment & Database Requirements
- **Python**: `3.11+` (`backend/.python-version`).
- **Database**: PostgreSQL `16` (no silent SQLite fallback in staging/production).
- **Required Production Env Vars (`config.settings.prod`)**:
  - `DJANGO_SECRET_KEY`, `DATABASE_URL` (or `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_SSLMODE`)
  - `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`
  - `FRONTEND_APP_URL`, `AUTH_REFRESH_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`
  - `AUTH_REFRESH_COOKIE_SAMESITE` (`"Lax"` for custom subdomains; `"None"` only when frontend/API are on distinct registrable domains).

---

## 2. Runtime Observability & Health Endpoints
- **HTTP Request Middleware (`apps.core.middleware.RequestObservabilityMiddleware`)**:
  - Propagates incoming sanitized `X-Correlation-ID` / `X-Request-ID` or generates a UUID4 correlation ID.
  - Emits `X-Correlation-ID` and `X-Response-Time-Ms` headers on every response.
  - Records bounded in-process latency (avg, p95, max), 4xx/5xx counts, and slow requests (`LOGBRIDGE_SLOW_REQUEST_MS`, default `1000` ms) without logging Authorization headers, cookies, or request bodies.
- **Public Health Probe**: `GET /api/v1/health/` executes `SELECT 1` and returns `200 {"status": "ok", "database": "connected"}` or `503 {"status": "error", "database": "unavailable"}`.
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
The repository includes `.github/workflows/backend-postgres-ci.yml` (`Backend PostgreSQL CI`) which provisions a fresh `postgres:16-alpine` service and executes:
1. `python -m compileall -q .`
2. `ruff check .` (rules `E`, `F`, `I`, `UP`, `B`, `DJ`; ignore `E501`)
3. `python manage.py check`
4. `python manage.py makemigrations --check --dry-run`
5. `python manage.py migrate --noinput && python manage.py migrate --check`
6. `python scripts/verify_postgres_schema.py`
7. `pytest -v --tb=short -ra --junitxml=test-results/pytest-postgres.xml`

### How to Trigger CI on GitHub
Because sandboxed build environments lack PostgreSQL, `pytest`, `ruff`, and GitHub credentials, run full PostgreSQL 16 verification in GitHub Actions via any of:
1. **Push** changes touching `backend/**` or `.github/workflows/backend-postgres-ci.yml` to `main`, `master`, or `develop`.
2. **Open or update a Pull Request** modifying `backend/**`.
3. **Manual Dispatch**: On GitHub, open **Actions -> Backend PostgreSQL CI -> Run workflow** (`workflow_dispatch`), or via GitHub CLI:
   ```bash
   gh workflow run backend-postgres-ci.yml
   ```
