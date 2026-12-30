# Stage 5J Export Manifest & External Execution Checklist

**Generated:** 2026-12-30  
**Target Repository:** `kianarhnm/logbridge`  
**Workspace Git Access:** `UNAVAILABLE` (no `.git`, `gh`, `GITHUB_*`, or `vercel` CLI)

---

## 1. Stage 5J Delta Files
- `bun.lock` (`ws 8.22.2 -> 8.23.4`; `bun audit` 0 vulnerabilities)
- `backend/apps/compliance/models.py` (4 nullable tri-state booleans on `PersonalDataBreachRecord`)
- `backend/apps/compliance/governance.py` (`bool | None` deadline helper + `contradictory_breach_assessment` fail-closed guard)
- `backend/apps/compliance/api.py` (`PersonalDataBreachWriteSerializer` nullable `default=None` + safe `data.get`)
- `backend/tests/test_stage5j_release_blockers.py` (new 10-test regression suite)
- `.github/workflows/backend-postgres-ci.yml` (registered `tests/test_stage5j_release_blockers.py`)
- `src/services/complianceApiService.ts` (`boolean | null` DTO & create payload)
- `src/pages/organization/OrgCompliancePage.tsx` (3-state selects + `UNASSESSED` / `Missing / Conflict` display)
- `PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md`
- `STAGE5J_RELEASE_BLOCKER_RESOLUTION_REPORT.md`
- `STAGE5J_EXPORT_MANIFEST.md`

*(Apply alongside cumulative deltas from `STAGE5H_EXPORT_MANIFEST.md` and `STAGE5I_EXPORT_MANIFEST.md` on top of latest GitHub `main`.)*

## 2. Exact Verified Migration Graph for `compliance` & `remediation`
- **No reverse references** from any other app's `models.py` or `migrations/` (zero circular dependencies).
- **`compliance` (9 models + 1 M2M through table):** depends on `organizations`, `services` (`Asset`), `incidents` (`Incident`), and `settings.AUTH_USER_MODEL`.
- **`remediation` (2 models):** depends on `organizations`, `incidents` (`Incident`), `services` (`Asset`), `policies` (`PolicyEvaluation`), and `settings.AUTH_USER_MODEL`.
- Note: Existing `PersonalDataBreachRecord` rows keep explicit `False` values on initial deployment or additive `ALTER COLUMN ... DROP NOT NULL`.

## 3. External Feature-Branch Execution Steps
1. Branch from actual latest `main` (`git checkout -b stage5j/blocker-resolution`) — never commit directly to `main`.
2. Apply Stage 5H, 5I, and 5J delta files; run `bun install --frozen-lockfile && bun audit && bun run lint && bun run test && bunx vitest run && bun run build`.
3. Push the feature branch and open a draft Pull Request.
4. Manually dispatch `.github/workflows/generate-django-migrations.yml` against the feature branch (no `--fake`).
5. Download and review the generated migration SQL/files (especially `compliance/migrations/0001_initial.py` and `remediation/migrations/0001_initial.py`).
6. Commit the reviewed migrations to the feature branch and push.
7. Confirm **Backend PostgreSQL CI** (fresh migrate, schema verify, full `pytest` incl. `test_stage5j_release_blockers.py`, `ruff check`) and **Frontend CI** both pass.
8. Verify canonical Vercel `backend` env vars (`DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`) and frontend `VITE_API_BASE_URL` before any release promotion.
