# Development Methodology — LogBridge

## 1. Actual Iterative Engineering Process
LogBridge was **not** developed using strict textbook Test-Driven Development (TDD) from day one. Rather, it evolved through **evidence-first, stage-gated iterative engineering**:

1. **Baseline Recovery & Inspection:** Read actual files, router, models, settings, workflows, and previous stage manifests on disk before editing. Never assume historical reports match current source.
2. **Constraint & Invariant Scoping:** Define non-negotiable invariants per stage (6 modules, single `Incident` SoT, RBAC/SoD, Demo/Live isolation, non-certification honesty).
3. **Incremental Implementation:** Apply focused backend (`Django 5.1 / DRF`), frontend (`React 19 / TypeScript / Vite / Tailwind v4`), and CI/documentation edits.
4. **Regression-Oriented Verification:** Add targeted pure-Python `unittest` (pytest-compatible) and Vitest regression tests alongside bug fixes and security hardening (e.g., Stage 5H, Stage 5J, Stage 5K).
5. **Multi-Layer Build & Security Checks:** Execute `npx vitest run`, `npm test`, `tsc --noEmit`, `vite build`, `bun audit`, `python3 -m compileall`, and pure-Python `unittest`.
6. **External Release Gating:** Explicitly separate locally verified checks from externally gated checks (`generate-django-migrations.yml`, PostgreSQL 16 `pytest`, Ruff CLI, GitHub Actions, Vercel backend env vars).
7. **Export Manifest & Honest Reporting:** Record exact changed files, test counts, limitations, and unresolved blockers using standardized status labels (`VERIFIED`, `VERIFIED_WITH_LIMITATIONS`, `BLOCKED`, `FAILED`, `DEMO_ONLY`, `PLANNED`).

---

## 2. Stage Progression
`L0–L8 (Foundations)` → `Batches 1–3 (Hardening)` → `Stage 5C–5E (SOC & Runtime Audit)` → `Stage 5F (Unified Verification)` → `Stage 5G.1–5G.3 (Outbox, Policy, Usage)` → `Stage 5H (Regulatory Registry & Security Demo)` → `Stage 5I (External Verification Audit)` → `Stage 5J (Blocker Resolution)` → `Stage 5K (Product Excellence, Positioning & Dossier)`.

## 3. Known Process Limitations
- Because the sandbox environment lacks `.git`, `gh`, Django 5.1, PostgreSQL 16, Redis 7, `pytest`, Ruff, and Playwright/Chromium, live branch management, PG16 migration verification, and rendered screenshot capture must be executed externally before merging to production.
