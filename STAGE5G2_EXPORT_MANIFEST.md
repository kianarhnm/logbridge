# LogBridge — Stage 5F / 5G / 5G.1 / 5G.2 Export Manifest

Because the Google AI Studio workspace does not contain a `.git` repository, copy the files below into a **new feature branch** created from `kianarhnm/logbridge` (`main` @ `ab29524ffb65434e4326760299e852ef6d8e9aca`). Do **not** push directly to `main`.

## 1. Complete Changed & Created File List

### Created (not on GitHub `main`)
- `.github/workflows/generate-django-migrations.yml` *(Stage 5G.1 — manual `workflow_dispatch` only, `permissions: contents: read`, no `--fake`, fresh + upgrade PG16 checks, exports artifact)*
- `backend/apps/incidents/outbox.py` *(Stage 5G.1 + 5G.2 — `INTERNAL_OUTBOX_EVENT_KINDS`, `consumer_idempotency_key`, at-least-once/lock trade-off docs)*
- `backend/tests/test_stage5g1_policy_and_outbox.py` *(Stage 5G.1)*
- `backend/tests/test_stage5g2_integration.py` *(Stage 5G.2)*
- `STAGE5G2_EXPORT_MANIFEST.md` *(this manifest)*

### Modified (preserve and apply over GitHub `main`)
- `.github/workflows/backend-postgres-ci.yml` *(Stage 5F + 5G.1 + 5G.2 — registers `test_stage5g1_policy_and_outbox.py` and `test_stage5g2_integration.py`)*
- `backend/apps/incidents/governance_api.py` *(Stage 5F + 5G + 5G.2 — org-wide `PolicyEvaluation` scope, fail-closed env check, `_resolve_policy_control_mapping`, live `evaluate_incident_policy_obligations` wiring, enriched `policy_traceability`)*
- `backend/apps/incidents/services.py` *(Stage 5F + 5G + 5G.2 — org-wide `PolicyEvaluation` closure gate without 100-row truncation, PostgreSQL JSONB-safe `metadata__has_key="event_kind"` outbox timeline exclusion)*
- `backend/apps/incidents/soc_operations.py` *(Stage 5G — removed unused `dataclass` import, Ruff F401)*
- `backend/apps/incidents/urls.py` *(Stage 5F — action verification endpoint)*
- `backend/apps/policies/governance.py` *(Stage 5G.1 — `PolicyObligationEvaluation` and `evaluate_incident_policy_obligations`)*
- `backend/apps/remediation/api.py` *(Stage 5F + 5G + 5G.2 — fail-closed env check, `dry_run_simulator` live-execution block, live `evaluate_incident_policy_obligations` wiring, `incident.service` RBAC scoping)*
- `backend/apps/remediation/services.py` *(Stage 5G — `idempotency_key_conflict` validation)*
- `backend/apps/collaboration/technical_case_api.py` *(Stage 5G.2 — strict 64-char hex SHA-256 regex, cross-incident & inactive `EvidenceShare` rejection, lifecycle state-machine guards)*
- `backend/tests/test_stage5d_soc_and_intelligence.py` *(Stage 5G — `apps.*` import alignment)*
- `backend/tests/test_stage5e_validation.py` *(Stage 5G — `apps.*` import alignment)*
- `backend/tests/test_stage5f_unified_validation.py` *(Stage 5F + 5G)*
- `src/components/incidents/IncidentOperationalIntelligencePanel.tsx` *(Stage 5F + 5G — authorized inline `Verify Action` workflow)*
- `src/services/incidentGovernanceApiService.ts` *(Stage 5F)*
- `src/tests/stage5fVerificationAndDisclaimers.test.tsx` *(Stage 5F + 5G)*

## 2. Exact GitHub Branch Execution Order

1. Branch from `ab29524ffb65434e4326760299e852ef6d8e9aca`, e.g. `git checkout -b stage5g2-hardening-and-migrations`.
2. Copy the 20 files above into the branch and commit. Push the feature branch and open a PR (do not merge yet).
3. Run **Generate Django Migrations (Manual Review Artifact)** (`.github/workflows/generate-django-migrations.yml`) via `workflow_dispatch` against that feature branch.
4. Download the `generated-django-migrations` artifact and inspect every generated migration file (confirm zero destructive operations, zero `--fake`, valid fresh + upgrade PG16 checks, and inspect `showmigrations-plan.txt` + `ruff-migrations.log`).
5. Copy the reviewed migration files into the feature branch, commit, and run **Backend PostgreSQL CI** (`.github/workflows/backend-postgres-ci.yml`).
6. Triage any remaining failures from the full PostgreSQL 16 pytest suite (`121 failed, 244 passed` prior to migrations) using the uploaded `backend-postgres-verify-artifacts`.
7. Keep Vercel production unchanged until all CI gates are green and Stage 5H dedicated `OutboxEvent` migration planning is reviewed.

## 3. Canonical Vercel Backend Configuration Checklist

**Canonical backend project root**: `backend/`
- `backend/vercel.json`: `{"framework": "django"}`
- `backend/pyproject.toml`: `entrypoint = "config.wsgi:application"`
- `backend/config/wsgi.py`: defaults `DJANGO_SETTINGS_MODULE="config.settings.prod"`
- `backend/.python-version`: `3.12`
- `backend/config/settings/prod.py`: strict fail-closed validation (do **not** weaken)

**Required production environment variables** (configure only inside Vercel Project Settings -> Environment Variables -> Production; never commit or paste secrets in chat):
- `DJANGO_SECRET_KEY` (strong CSPRNG secret)
- `ALLOWED_HOSTS` (exact comma-separated API hostname(s))
- `CORS_ALLOWED_ORIGINS` (exact HTTPS frontend origin(s), e.g., production Vercel URL)
- `CSRF_TRUSTED_ORIGINS` (exact HTTPS frontend/backend origin(s))
- `DATABASE_URL` (TLS-enabled PostgreSQL 16 DSN)
- `REDIS_URL` (TLS-enabled Redis 7 DSN)

**Stale root-level duplicates to archive/remove in a separate cleanup PR (not deleted automatically)**:
- `prod.py`, `base.py`, `prod.txt`, `pyproject.toml`, `apiConfig.ts`, `collaborationApiService.ts`, `incidentApiService.ts`, `otelApiService.ts`
- Multiple duplicate Vercel backend projects (`backend-sfh9`, `backend-xaka`, `backend-vgo6`, `backend-p5gf`) should be consolidated down to one canonical backend project after env configuration is verified.
