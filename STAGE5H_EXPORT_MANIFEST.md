/**
 * Stage 5H Export Manifest — Delta against GitHub `main`
 *
 * Workspace Note:
 * - No `.git`, `gh`, `psql`/PostgreSQL 16, `redis-cli`, `django`, `pytest`, `ruff`, or `vercel` CLI exist in this sandbox.
 * - Live remote HEAD cannot be queried here; compare carefully against GitHub `main`
 *   (prompt referenced `666d7d0f3674a3cd5a8ee0b0a65ee2c575a9c7ed`; Stage 5G.3 prior baseline was `8912358f5623605df84e66f1ee7ffe0e9151f1fd`).
 */

# 1. Stage 5H Delta Files

## Backend (3 modified + 1 new test)
- `backend/apps/compliance/governance.py` — Canonical 5-framework catalog (`ISO_27001_2022`, `ISO_27035_SERIES`, `NIST_SP_800_61_R3`, `GDPR_2016_679`, `AFTA_IRAN_UNVERIFIED`), `serialize_framework_catalog()`, `validate_regulatory_registry_entry()`, `GdprBreachObligationAssessment`, `evaluate_gdpr_breach_obligations()`.
- `backend/apps/compliance/api.py` — Added `obligation_assessment` field on `PersonalDataBreachSerializer` and read-only `ComplianceRegistryCatalogView` (`compliance.view` RBAC).
- `backend/apps/compliance/urls.py` — Registered `compliance/registry-catalog/`.
- `backend/tests/test_stage5h_regulatory_and_soc.py` — New pure-Python `unittest` suite (also pytest-compatible).

## CI Workflow (1 modified)
- `.github/workflows/backend-postgres-ci.yml` — Registered `tests/test_stage5h_regulatory_and_soc.py` in step 7.

## Frontend (6 modified + 5 new)
- `src/services/complianceApiService.ts` — Optional `obligation_assessment` DTO, catalog DTOs, `getComplianceRegistryCatalog()`.
- `src/data/socRegulatoryRegistryData.ts` — New canonical frontend mirror of the 5 frameworks, CSF 2.0 alignment, capability statuses.
- `src/data/socDemoScenarioData.ts` — New deterministic 14-step HyperShop E-Commerce Cloud SOC scenario (`SIMULATED LIVE`).
- `src/services/socDemoRunnerService.ts` — New pure deterministic runner enforcing SoD, Tier 5 block, and `dry_run_completed`.
- `src/pages/organization/OrgSecurityOperationsPage.tsx` — New unified Security Operations Console (`PublicSecurityDemoPage` + `OrgSecurityOperationsPage`).
- `src/app/router.tsx` — Added `/security-demo` and `/org/:orgSlug/security-ops`.
- `src/layouts/OrganizationLayout.tsx` — Added `Security Operations` nav entry (`Sim`).
- `src/layouts/PublicLayout.tsx` — Added `Security Demo` nav & footer link.
- `src/pages/public/LandingPage.tsx` — Updated hero CTA to `/security-demo`; added Canonical Framework Registry & Product Capability Status sections.
- `src/pages/organization/OrgCompliancePage.tsx` — Added read-only registry reference in Demo mode and `obligation_assessment` breakdown in Live mode.
- `src/tests/stage5hSecurityOpsDemo.test.tsx` — New Vitest test suite for runner, Security Demo UI, and Landing page.
- `src/tests/landingRedesign.test.tsx` — Updated hero CTA assertions for Stage 5H (`Explore Security Operations Demo` + `Open Interactive Demo`).
- `src/tests/ecommercePhases.test.tsx` — Updated hero CTA assertions for Stage 5H (`Explore Security Operations Demo` + `Open Interactive Demo`).

## Documentation (7 new + 1 updated + 1 manifest)
- `SECURITY_OPERATIONS_DEMO.md`
- `REGULATORY_CONTROL_TRACEABILITY.md`
- `SECURITY_INCIDENT_SCENARIOS.md`
- `POLICY_ENGINE_EVALUATION_SPEC.md`
- `FRAMEWORK_ALIGNMENT_MATRIX.md`
- `PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md`
- `DEMO_DATA_AND_SIMULATION_BOUNDARIES.md`
- `README.md` — Corrected app count (`16` -> `18`), added new routes, docs, and non-certification disclaimers.
- `STAGE5H_EXPORT_MANIFEST.md` — This file.

> **Carry-over Check (if exporting from `8912358f5623605df84e66f1ee7ffe0e9151f1fd`)**: Include the Stage 5G.3 files listed in `STAGE5G3_EXPORT_MANIFEST.md` if not yet present on your target branch (`backend/apps/incidents/outbox.py`, `backend/tests/test_stage5g2_integration.py`, `backend/apps/organizations/usage.py`, `backend/apps/organizations/serializers.py`, `src/services/governanceApiService.ts`, `src/components/governance/LiveOrgGovernancePanels.tsx`, `src/tests/phase4OrgUsageGovernance.test.tsx`, `backend/tests/test_stage5g3_completion.py`).

# 2. Database Migration & CI Runbook (Feature Branch — Never Push Experimental Commits Directly to `main`)

No new Django model fields or migrations are introduced by Stage 5H (`compliance/governance.py`, `api.py`, and `urls.py` reuse existing models). Existing missing migrations from prior stages must still be generated and verified externally:

1. Create a feature branch (e.g., `stage5h/security-ops-and-migrations`) from GitHub `main` and apply the delta files above.
2. Push the branch and open a draft Pull Request (triggers CI without overwriting production Vercel alias on `main`).
3. Manually dispatch **Generate Django Migrations** (`.github/workflows/generate-django-migrations.yml`) against the feature branch.
4. Download and manually inspect every generated migration file (confirm zero destructive drops, zero `--fake`, clean FK/constraint ordering).
5. Commit the reviewed migrations to the feature branch and push.
6. Confirm **Backend PostgreSQL CI** (`.github/workflows/backend-postgres-ci.yml`) and **Frontend CI** (`.github/workflows/frontend-ci.yml`) both turn green.
7. Merge to `main` only after both CI workflows succeed and PostgreSQL 16 schema + migration upgrade checks pass.

# 3. Canonical Vercel `backend` Environment Checklist

Before promoting backend traffic, configure these 6 mandatory fail-closed environment variables on the single canonical Vercel backend project (`backend`, Root Directory `backend`) and retire/consolidate duplicate broken backend projects:

1. `DJANGO_SECRET_KEY` — high-entropy secret string (never committed).
2. `DATABASE_URL` — managed PostgreSQL 16 DSN with `?sslmode=require`.
3. `REDIS_URL` — managed TLS Redis URI (`rediss://...`).
4. `ALLOWED_HOSTS` — exact backend domain(s), comma-separated (no wildcard `*`).
5. `CORS_ALLOWED_ORIGINS` — exact frontend SPA origin (`https://logbridge-six.vercel.app` and/or custom domain).
6. `CSRF_TRUSTED_ORIGINS` — exact HTTPS origin(s) for SPA and backend.

On the frontend Vercel project, set `VITE_API_BASE_URL` to the canonical backend HTTPS origin (no trailing slash).
