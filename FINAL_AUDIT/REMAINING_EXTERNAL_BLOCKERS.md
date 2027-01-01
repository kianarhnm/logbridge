# LogBridge — Remaining External Blockers & Operator Action Plan

- **Audit Date:** 2026-12-31

These items **cannot** be completed inside the AI Studio sandbox due to missing credentials, missing `.git`/GitHub write access, missing Vercel dashboard access, and missing external services (`PostgreSQL 16`, `Redis 7`, `Django`, `Ruff`, `pytest`).

## Priority Checklist (Exact Next Actions)

### 1. Commit Migration Artifact `18318954544` + Local Audit Changes (`EXT-01`, `EXT-02`)
1. Open GitHub Actions Run `#3` of **Generate Django Migrations (Manual Review Artifact)** (`run_id=52941727002` on commit `3fdb3080c6`) and download artifact **`generated-django-migrations`** (`id=18318954544`, 17,210 bytes).
2. Extract the generated migration `.py` files into `backend/apps/*/migrations/` on a new branch created from `main` (`3fdb3080c6`).
3. Apply the local workspace changes from this audit:
   - `.github/workflows/generate-django-migrations.yml`
   - `.github/workflows/backend-postgres-ci.yml`
   - `backend/apps/compliance/api.py`
   - `backend/apps/collaboration/matching.py`
   - `backend/tests/test_final_audit_remediation.py`
   - `src/data/socRegulatoryRegistryData.ts`
   - `src/pages/organization/OrgSecurityOperationsPage.tsx`
   - `src/pages/organization/OrgCompliancePage.tsx`
   - `src/tests/finalAuditRemediation.test.tsx`
   - `PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md`
   - `FINAL_AUDIT/*.md`
4. Open a PR, verify **`Frontend CI`**, **`Backend PostgreSQL CI`** (including new step `8b` Ruff migration check), and merge to `main`.

### 2. Consolidate Vercel Backend Projects & Configure Env Vars (`EXT-03`, `EXT-04`)
1. In Vercel Dashboard, keep **one** canonical backend project (`backend`) and remove/archive the 4 duplicate failing projects (`backend-vgo6`, `backend-p5gf`, `backend-sfh9`, `backend-xaka`).
2. Configure mandatory production environment variables (`DJANGO_SECRET_KEY`, `DATABASE_URL` pointing to PostgreSQL 16, `REDIS_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` including `https://logbridge-six.vercel.app`, and `CSRF_TRUSTED_ORIGINS`).
3. Trigger a production deploy and verify `GET /api/health/` returns `HTTP 200`, then point `VITE_API_BASE_URL` on the frontend project (`logbridge`) to the canonical backend URL.

### 3. External Regulatory Document Verification (`EXT-05`)
- Keep **Iranian AFTA** strictly `UNVERIFIED` until official directive documents are retrieved from `https://www.afta.gov.ir`, hashed with SHA-256 (64 hex chars), paired with exact clause references, and verified by an independent authorized reviewer via `RegulatorySourceVerifyView`.

### 4. Intentionally Disabled Production Features (Keep Off Until Approved)
- `live_connector_enabled = False` (no automated live mutation against firewalls, EDR, IAM, or networks).
- `LIVE_SETTLEMENT_ENABLED = False` (no live payments, escrow payouts, or PSP settlement until licensed provider, database locking adapter, and legal review are completed).
- No third-party certification claims (`externalCertification = NOT_CLAIMED`).
