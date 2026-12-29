# LogBridge — Stage 5G.3 Export Manifest

> **Supersedes `STAGE5G2_EXPORT_MANIFEST.md`.** Stage 5G.1 (`15742dbdec3c918c6d7f47739de8408a1754d3b5`) and Stage 5G.2 (`8912358f5623605df84e66f1ee7ffe0e9151f1fd`) are **already committed on GitHub `main`**. Do not re-apply the old Stage 5G.2 manifest over `main`.

Because the Google AI Studio workspace does not contain a `.git` repository, apply only the **9 Stage 5G.3 delta files** below onto a **new feature branch** created from `kianarhnm/logbridge` (`main` @ `8912358f5623605df84e66f1ee7ffe0e9151f1fd`). Do **not** push directly to `main`.

## 1. Stage 5G.3 Changed & Created Files (Delta vs `8912358f5623605df84e66f1ee7ffe0e9151f1fd`)

### Modified (8 files)
- `backend/apps/incidents/outbox.py` — Fixed Ruff `I001` (`23:1`): removed extra blank line between `from typing import Any` and `INTERNAL_OUTBOX_EVENT_KINDS`, matching repo convention (`governance_api.py`, `usage.py`).
- `backend/tests/test_stage5g2_integration.py` — Fixed Ruff `UP038` (`156:16`): replaced `isinstance(node, (ast.Import, ast.ImportFrom))` with `isinstance(node, ast.Import | ast.ImportFrom)`.
- `backend/apps/organizations/usage.py` — Added backward-compatible `active_otlp_credentials` alongside `active_ingestion_credentials` in infrastructure usage response. All Sections A–F metrics, grant rules, and `audit.view` redaction preserved.
- `backend/apps/organizations/serializers.py` — Added `active_otlp_credentials = serializers.IntegerField()` to `OrganizationUsageInfrastructureSerializer`.
- `src/services/governanceApiService.ts` — Added optional `active_otlp_credentials?: number;` to `OrganizationUsageSummaryDto.infrastructure`.
- `src/components/governance/LiveOrgGovernancePanels.tsx` — Expanded `LiveOrgUsageGovernancePanel` to display all returned Sections A–F metrics (members, suspended members, services, archived services, service dependencies, integrations, failing integrations, active OTLP credentials, active ingestion credentials, processed/duplicate records, payload bytes 24h, metric series, active alert rules, alerts window, resolved/closed incidents, active/completed collaborations, public knowledge articles, denied events window), fixed `active_integrations` label, preserved `audit_access_granted` gating for `Full Audit Trail`, and preserved explicit error gates with zero Demo fallback.
- `src/tests/phase4OrgUsageGovernance.test.tsx` — Updated fixture with `active_otlp_credentials`, added assertions for all newly rendered metrics across all 6 domains, added `404` and `500` error-gate assertions alongside `403`/`503`, and verified `Full Audit Trail` link is absent when `audit_access_granted=false`.
- `.github/workflows/backend-postgres-ci.yml` — Registered `tests/test_stage5g3_completion.py` in step 7.

### Created (1 test file + this manifest)
- `backend/tests/test_stage5g3_completion.py` — Pure-Python/AST regression suite covering Ruff `I001`/`UP038`/`B009` guards across touched files, Outbox crash-after-handler-before-ack with tenant-scoped `consumer_idempotency_key`, backoff `not_due`, idempotent ack, duplicate dispatch after ack, DLQ/requeue/`select_for_update` guard, Organization Usage grant/audit/OTLP/no-email/no-`raw_payload` source contracts, and `generate-django-migrations.yml` compliance contract.
- `STAGE5G3_EXPORT_MANIFEST.md` — This manifest.

## 2. Local Verification Summary (Executed in Workspace)
- `python3 -m compileall -q backend` + `PYTHONPATH=backend python3 -m unittest` (9 pure-Python suites): **84/84 OK** (`12.306s`).
- AST static checks across touched Python files: `F401=0`, `UP038=0`, `B009=0`, `OUTBOX_I001_OK=True`, `ISOLATED_IMPORTS=OK`.
- `npm test`: **12 passed, 0 failed**.
- `npx vitest run src/tests/phase4OrgUsageGovernance.test.tsx --reporter=dot`: **2/2 passed**.
- `npx vitest run --reporter=dot`: **38/38 files passed, 199/199 tests passed** (`103.16s`).
- Vite production build (`compile_applet`): **PASS**.
- TypeScript type-check (`lint_applet` / `tsc --noEmit`): **PASS**.

## 3. Exact GitHub Feature-Branch Execution Order

1. Branch from `8912358f5623605df84e66f1ee7ffe0e9151f1fd`:
   ```bash
   git fetch origin
   git checkout -b stage5g3-completion 8912358f5623605df84e66f1ee7ffe0e9151f1fd
   ```
2. Copy the 9 code/CI files (plus optionally `STAGE5G3_EXPORT_MANIFEST.md`) onto the branch, commit, and push to the feature branch (open a PR; do not push to `main`).
3. Manually trigger `.github/workflows/generate-django-migrations.yml` (`workflow_dispatch`) against the `stage5g3-completion` branch.
   - Workflow verified compliant: Python `3.12` (`backend/.python-version`), `Django>=5.1,<5.2`, `postgres:16-alpine`, `redis:7-alpine`, `makemigrations`, `makemigrations --check --dry-run`, `showmigrations --plan`, fresh (`logbridge_mig_fresh`) + upgrade (`logbridge_mig_upgrade`) PG16 runs, `verify_postgres_schema.py`, zero `--fake`, `permissions: contents: read`, exports `generated-django-migrations` artifact.
4. Download and review the `generated-django-migrations` artifact (check for destructive operations, verify zero `--fake`, inspect `showmigrations-plan.txt` and `ruff-migrations.log`).
5. Commit the reviewed generated migration files onto `stage5g3-completion` and run `.github/workflows/backend-postgres-ci.yml`.
6. Confirm Ruff CLI passes with zero errors, `makemigrations --check --dry-run` is clean, fresh/upgrade PG16 schema verification passes, and triage any remaining pytest failures from the full suite (job `162658618915` final result was not yet visible; prior baseline before migrations was `121 failed, 244 passed`).
7. Keep Vercel production unchanged until all CI gates pass.

## 4. Canonical Vercel Backend Configuration Checklist

**Canonical project**: `backend` (root directory: `backend/`)
- `backend/vercel.json`: `{"framework": "django"}`
- `backend/pyproject.toml`: `entrypoint = "config.wsgi:application"`
- `backend/config/wsgi.py`: defaults `DJANGO_SETTINGS_MODULE="config.settings.prod"`
- `backend/.python-version`: `3.12`
- `backend/config/settings/prod.py`: strict fail-closed validation (do **not** weaken)

**Required production environment variables** (set inside Vercel Project Settings -> Environment Variables -> Production; never paste or commit secrets):
1. `DJANGO_SECRET_KEY` (strong CSPRNG secret)
2. `ALLOWED_HOSTS` (exact comma-separated API hostname(s))
3. `CORS_ALLOWED_ORIGINS` (exact HTTPS frontend origin(s))
4. `CSRF_TRUSTED_ORIGINS` (exact HTTPS frontend/backend origin(s))
5. `DATABASE_URL` (TLS-enabled PostgreSQL 16 DSN)
6. `REDIS_URL` (TLS-enabled Redis 7 DSN)

Duplicate failing Vercel backend projects (`backend-sfh9`, `backend-xaka`, `backend-vgo6`, `backend-p5gf`) were not modified or deleted; consolidate only after the canonical `backend` project is configured and verified green.
