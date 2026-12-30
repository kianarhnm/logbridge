# Stage 5I Export Manifest & External Verification Runbook

**Generated:** 2026-12-30  
**Repository Target:** `kianarhnm/logbridge`  
**Workspace Git Access:** `UNAVAILABLE` (no `.git`, no `gh`, no `GITHUB_*` env vars, no `vercel` CLI)

---

## 1. Stage 5I Delta Files (Modified / Created in Stage 5I)
1. `backend/apps/compliance/governance.py` — Added fail-closed guard for contradictory GDPR risk flags (`risk_to_rights_and_freedoms=False` with `high_risk_to_individuals=True`).
2. `backend/tests/test_stage5h_regulatory_and_soc.py` — Added `test_contradictory_high_risk_without_art33_risk_fails_closed`.
3. `PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md` — Aligned all capability classifications strictly to the 6 canonical Stage 5I labels.
4. `STAGE5I_EXTERNAL_VERIFICATION_REPORT.md` — Full 14-section audit, security summary, PoC trace, and `BLOCKED` release verdict.
5. `STAGE5I_EXPORT_MANIFEST.md` — This manifest.

*(For cumulative Stage 5H delta against GitHub `main`, also apply the file list recorded in `STAGE5H_EXPORT_MANIFEST.md`.)*

## 2. Exact Missing External Permissions / Tooling
- Git working tree metadata (`.git`) & push rights on a feature branch.
- GitHub CLI (`gh`) or API token to inspect branches/PRs and dispatch Actions workflows.
- Python 3.12 + Django 5.1 + `pytest` + `ruff` + PostgreSQL 16 + Redis 7 runtime.
- Vercel CLI / dashboard read access for `logbridge-six.vercel.app` and the canonical `backend` project.

## 3. Feature-Branch Execution Checklist (External Operator)
1. Clone `kianarhnm/logbridge` and create a feature branch from actual latest `main` (never commit directly to `main`):
   ```bash
   git checkout -b stage5i/external-verification-and-migrations
   ```
2. Copy/apply the Stage 5H + Stage 5I delta files (preserve any newer remote commits).
3. Verify frontend locally or via `.github/workflows/frontend-ci.yml`:
   ```bash
   bun install --frozen-lockfile
   bun run lint && bun run test && bunx vitest run && bun run build
   ```
4. Consider upgrading transitive `ws` (`GHSA-37g9-w4hg-h9qr` in `@google/genai > ws@8.22.2`) once verified compatible with `@google/genai`.
5. Push the feature branch and open a draft Pull Request.
6. Manually dispatch **Generate Django Migrations (Manual Review Artifact)** (`.github/workflows/generate-django-migrations.yml`) against the feature branch — specifically verify generated initial migrations for `compliance` (9 models) and `remediation` (2 models) plus any drift in existing apps.
7. Download and inspect the generated SQL and migration files (confirm zero destructive drops and zero `--fake`). Commit reviewed migrations to the feature branch and push.
8. Confirm **Backend PostgreSQL CI** (`.github/workflows/backend-postgres-ci.yml`) passes all 8 steps including `makemigrations --check --dry-run`, PostgreSQL 16 fresh migrate, full `pytest`, and `ruff check`.
9. Confirm **Vercel** `backend` project (Root Directory: `backend`) has all 6 mandatory env vars set (`DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`) and frontend has `VITE_API_BASE_URL` pointing to the canonical HTTPS backend origin.
10. Follow-up backlog (do not rush before migration check): make `PersonalDataBreachRecord` boolean fields nullable in an additive migration so omitted API values return `INSUFFICIENT_DATA` instead of defaulting to `False`.
