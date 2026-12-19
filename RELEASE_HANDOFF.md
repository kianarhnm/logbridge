# LogBridge Release Handoff

Generated: `2026-12-19`
Repository reference: `kianarhnm/logbridge` (base commit reference: `737637a377ab905d6e339d25a0bdcd5677acaeae`; no `.git` metadata in this workspace)

## 1. Release Gate Status Summary

| Gate | Status | Notes |
|---|---|---|
| Frontend Release Candidate | **Runtime Tested** | Vitest `26/26` files, `126/126` tests passed (`2026-12-19`); `tsc --noEmit` 0 errors; Vite production build succeeded. No frontend code modified in this handoff step. |
| Backend Static Checks | **Static Checked** | `245` Python files parsed with `0` AST errors; `python3 -m compileall -q backend` passed; `27` migrations across `13` apps checked with `0` broken dependencies; Run #16 parity `11/12` MATCH + `1` expected L0 change (`backend/apps/telemetry/services.py`). |
| Backend Runtime Verification | **Blocked** | Environment has Python `3.11.2` only — `django`, `pytest`, `ruff`, `psql`, and `docker` are not installed. |
| PostgreSQL 16 CI Verification | **Blocked** | No `.git` metadata, `gh` CLI, or GitHub credentials in this workspace. Execute `.github/workflows/backend-postgres-ci.yml` externally on GitHub Actions. |
| Public Deployment Verification (`P1-16`) | **Blocked** | Requires external hosting credentials, production env vars, and target domain access. |
| Live Payment Gateway Verification (`P2-19`) | **Blocked** | Requires live escrow/PSP merchant credentials, webhook secrets, and sandbox/production endpoint verification. |
| Full-Stack Production Readiness | **Blocked** | Pending PostgreSQL 16 CI pass, public deployment verification, and live PSP integration (if real escrow settlement is enabled). |

---

## 2. Exact Backend CI Commands (Run Against PostgreSQL 16)

In GitHub Actions (`.github/workflows/backend-postgres-ci.yml` — preserved untouched) or a provisioned Python `3.12` + PostgreSQL `16` environment from `backend/`:

1. Install dependencies from `backend/requirements/dev.txt` and check `python -m pip check`.
2. Target a **disposable** local database (`logbridge_ci`, PostgreSQL major version `16`):
   - `python scripts/check_ci_database_target.py --expected-db logbridge_ci`
3. Compile & Django system check:
   - `python -m compileall -q .`
   - `python manage.py check`
4. Migration drift check:
   - `python manage.py makemigrations --check --dry-run`
5. Fresh migrations & consistency check:
   - `python manage.py migrate --noinput && python manage.py migrate --check`
6. Schema & constraints verification:
   - `python scripts/verify_postgres_schema.py`
7. Focused L0 Live Logs, Run #16 stabilization, auth/RBAC/isolation, and observability query budget suites:
   - `pytest tests/test_live_logs_l0.py -v --tb=short -ra`
   - `pytest tests/test_alerts_phase45.py tests/test_organizations.py tests/test_rbac.py tests/test_change_ingestion.py tests/test_observability_phase46.py -v --tb=short -ra`
   - `pytest tests/test_auth.py tests/test_incidents.py tests/test_incident_correlation_rca.py tests/test_telemetry.py tests/test_opentelemetry_integrations.py tests/test_resource_grants.py tests/test_changes.py -v --tb=short -ra`
8. Full backend regression (`27` test files, `234` `test_*` functions, including `test_postgres_concurrency_and_constraints.py`):
   - `pytest -v --tb=short -ra`
9. Lint:
   - `ruff check --output-format=full .`

> Note: `CORS_EXPOSE_HEADERS` (`Retry-After`, `X-Correlation-ID`, `X-Response-Time-Ms`) and `CORS_ALLOW_HEADERS` (`x-correlation-id`, `x-request-id`) were added in `backend/config/settings/base.py` with assertions in `backend/tests/test_auth.py` — verify these in the PostgreSQL 16 CI run above.

---

## 3. Root-Level Legacy Files (Deferred Cleanup — Do Not Delete Now)

All 7 files below differ from their active counterparts and are preserved untouched:

| Root File | Active Counterpart | References Found | Classification | Recommendation |
|---|---|---|---|---|
| `apiConfig.ts` | Replaced by `src/services/authApiService.ts` (`resolveApiBaseUrl`) | Imported only by root legacy TS files below | **Obsolete / historical** | Remove in a dedicated cleanup PR after archive verification |
| `collaborationApiService.ts` | `src/services/collaborationApiService.ts` | Zero imports from `src/` or build configs | **Obsolete / historical** | Remove in same cleanup PR |
| `incidentApiService.ts` | `src/services/incidentApiService.ts` | Zero imports from `src/` or build configs | **Obsolete / historical** | Remove in same cleanup PR |
| `otelApiService.ts` | `src/services/otelApiService.ts` | Zero imports from `src/` or build configs | **Obsolete / historical** | Remove in same cleanup PR |
| `base.py` | `backend/config/settings/base.py` | Zero imports from `backend/` or configs | **Obsolete / historical** | Remove in same cleanup PR |
| `prod.py` | `backend/config/settings/prod.py` | Zero imports from `backend/` or configs | **Obsolete / historical** | Remove in same cleanup PR |
| `prod.txt` | `backend/requirements/prod.txt` | Zero references from `backend/requirements.txt` (which points to `requirements/prod.txt`) | **Obsolete / historical** | Remove in same cleanup PR |

---

## 4. External Deployment & Payment Gateway Prerequisites

### Public Deployment (`P1-16`)
- Hosting target & domain DNS (`FRONTEND_APP_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`).
- Managed PostgreSQL `16` with SSL (`DATABASE_URL`, automated backups/PITR) and Redis (`REDIS_URL`).
- Secrets configured via hosting secret manager (never committed): `DJANGO_SECRET_KEY`, optional `CHANGE_WEBHOOK_SIGNING_KEY`, SMTP credentials (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`), and S3-compatible storage credentials if attachments are enabled.
- Cross-origin cookie settings: `AUTH_REFRESH_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, `AUTH_REFRESH_COOKIE_SAMESITE=None` (distinct registrable domains) or `Lax` (same-site subdomains).
- Post-deploy commands: `python manage.py migrate --noinput`, `python manage.py sync_rbac_catalog`, verify `GET /api/health/` returns `200 {"status": "ok", "database": "connected"}`, and schedule `python manage.py sweep_expired_access`.
- Frontend env var: `VITE_API_BASE_URL` pointing at the deployed backend origin.

### Live Escrow Payment Gateway (`P2-19`)
- Licensed merchant/escrow PSP account with API credentials and webhook signing secret (stored strictly server-side).
- Verified HTTPS webhook callback endpoint for payment authorization, milestone hold, release, refund, and dispute callbacks with idempotency keys and replay protection.
- Legal/compliance sign-off on escrow terms, fee disclosures, and KYC/payout onboarding requirements.

---

## 5. Known Technical Risks & Preserved Artifacts
- No committed Python lockfile yet (`backend/requirements/*.txt` use version ranges; CI logs `pip-freeze.txt`).
- Minor Vite `configLoader: 'native'` warning regarding `__dirname` in `vite.config.ts` (non-blocking; deferred).
- Preserved untouched: `package.json`, `bun.lock`, `.github/workflows/backend-postgres-ci.yml`, `logbridge_l0_ci_handoff.zip`, `logbridge_l0_ci_handoff_manifest.json`, `logbridge_run16_repair_transfer.zip`, `logbridge_run16_repair_manifest.json`, `HANDOFF_README.md`.
- Excluded from `logbridge_release_handoff.zip`: `node_modules/`, `dist/`, `__pycache__/`, `*.pyc`, `.env` (templates `.env.example` and `backend/.env.example` are included), `*.zip`, and existing handoff manifests.
