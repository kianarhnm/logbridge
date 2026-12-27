# AI Disclosure — LogBridge

> **Course**: University of Yazd — E-Commerce Course Final Submission
> **Notice**: Placeholders formatted as `[CONFIRM: ...]` mark details outside repository visibility (exact account subscriptions, model versions used in earlier sessions, dates, and student identity sign-off) and must be confirmed by the author before final submission.

---

## 1. AI Tools Used

| Tool / Platform | Role in Project | Confirmation Status |
|---|---|---|
| Google AI Studio Build (in-workspace coding agent) | Codebase auditing, targeted hardening, test authoring, documentation drafting, and CI workflow generation | Observed in workspace for Batch 1–3 & pre-push stabilization (`2026-12-27`); confirm full earlier usage window: `[CONFIRM: EARLIER DATES & SESSION COUNT]` |
| Additional AI coding or chat tools used outside this workspace | `[CONFIRM: TOOL NAME(S) OR "NONE"]` | `[CONFIRM: SUBSCRIPTION / PLAN TYPE]` |

---

## 2. Known Model Names & Versions

This repository does not store a complete log of model versions across earlier development phases (L0–L8 and prior stabilization runs). Do not treat any placeholder below as a confirmed historical record:

- Earlier L0–L8 architecture and implementation sessions: `[CONFIRM MODEL VERSION(S) AND PROVIDER(S)]`
- Final audit, Batch 1–3 engineering fixes, documentation, and CI workflow sessions: `[CONFIRM MODEL VERSION — not independently recorded in repository files]`

---

## 3. How AI Assisted in Development

Based on repository artifacts and the audited final-submission batches, AI assistance was used for:

1. **Structured codebase auditing**: Inspecting TypeScript, React, and Django modules, tracing authorization boundaries, policy evaluation callers, sanitization helpers, and documentation discrepancies.
2. **Targeted bug fixing and hardening (Batches 1 & 2)**: Upgrading the client-side artifact digest implementation, eliminating raw secret exposure in diagnostic output, enforcing fail-closed publish gating, and introducing three-state policy evaluation.
3. **Workflow extraction and refactoring**: Extracting pure workflow guard helpers (`src/services/workflowService.ts`) and an isolated Scenario Lab runner (`src/services/scenarioRunnerService.ts`).
4. **Automated test authoring**: Adding regression tests for SHA-256 test vectors, sanitized-output digest semantics, display truncation, three-state policy evaluation, workflow guards, competitor classification, and repeatable scenario execution (`src/tests/sanitizationAndPolicyRegression.test.ts`, `src/tests/ecommercePhases.test.tsx`).
5. **Documentation & CI configuration (Batch 3)**: Updating `README.md`, drafting this `AI_DISCLOSURE.md`, and creating `.github/workflows/frontend-ci.yml`.
6. **Prior product-phase assistance (L0–L8)**: `[CONFIRM: EXTENT OF AI ASSISTANCE IN EARLIER L0–L8 BACKEND/FRONTEND PHASES]`

---

## 4. Prompting & Iterative Workflow

Development followed a staged, review-driven loop rather than one-shot generation:

1. **Scope & constraint framing**: Prompts constrained each batch to targeted fixes without expanding product scope, deleting existing tests, or modifying protected handoff artifacts.
2. **Evidence-first inspection**: Before editing code or documentation, files were inspected on disk to verify actual function signatures, types, scripts, lockfiles, and directory layouts.
3. **Incremental batch execution**:
   - **Batch 1**: Sanitization cryptography, secret-redaction output safety, and policy fallback removal.
   - **Batch 2**: Three-state policy evaluation, SHA-256 display contract, fail-closed publish gate, real SC-01..SC-10 execution, and competitor classification split.
   - **Batch 3**: Root `README.md` rewrite, `AI_DISCLOSURE.md`, `.github/workflows/frontend-ci.yml`, and documentation consistency check.
   - **Pre-push stabilization (`2026-12-27`)**: Enforced `expiresAt` on client-side support sessions, stabilized async lookup in `src/tests/changeImpactAnalysis.test.tsx`, pinned Bun `1.4.5` and PR triggers in `.github/workflows/frontend-ci.yml`, and aligned `README.md` backend pytest count (`30` files / `283` test functions).
4. **Compile/test verification loop**: After edits, type checks (`tsc --noEmit`), custom tests (`npm test` and `bun run test`), the Vitest suite (`npx vitest run`), and the Vite production build (`vite build`) were executed.

---

## 5. Architectural & Engineering Decisions Influenced by AI

- **Explicit three-state policy evaluation (`MET` / `NOT_MET` / `INSUFFICIENT_DATA`)** in `src/services/policyService.ts` and `src/types/index.ts`, preventing missing telemetry from being misclassified as a healthy pass or simulated breach.
- **Synchronous pure-TS FIPS 180-4 SHA-256** (`sha256-<64hex>`) over `sanitizedText` in `src/services/sanitizationService.ts`, keeping browser-side sanitization synchronous and deterministic while providing `formatDigestForDisplay` solely for UI badges (leaving full digests intact in state, storage, and audit logs).
- **Pure workflow guard module** (`src/services/workflowService.ts`) centralizing `validateIncidentInput`, `checkPublishEligibility` (strictly rejecting missing, `draft`, and `dirtySinceApproval` artifacts), and `evaluateIncidentTransition`.
- **Isolated Scenario Lab runner** (`src/services/scenarioRunnerService.ts`) executing `SC-01`..`SC-10` against cloned state snapshots stored separately (`logbridge_v3_dossier_scenario_sandbox`) so repeated runs do not pollute live demo state or create duplicates.
- **Authoritative Bun-based frontend CI workflow** (`.github/workflows/frontend-ci.yml`) matching the root `bun.lock` lockfile and scoped to frontend paths so it does not overlap with `.github/workflows/backend-postgres-ci.yml`.
- **Explicit separation of verification tiers** across documentation (distinguishing locally executed checks, static inspection, external CI workflows, and externally blocked release gates `P1-16` and `P2-19`).

---

## 6. AI-Generated or Pre-Existing Code Requiring Correction

During audit and verification, the following concrete defects were identified and fixed:

| Area | Issue Found | Correction Applied |
|---|---|---|
| Sanitization hashing | `computeArtifactDigest` used a non-cryptographic 32-bit FNV-1a hash (`fnv1a-*`), unsuitable for integrity verification claims | Replaced with pure-TS FIPS 180-4 SHA-256 (`sha256-<64hex>`) computed strictly over `sanitizedText` and verified against NIST test vectors (including multi-block 56-byte input) |
| Secret leakage in diagnostics | `detectedEntities[].matchedText` could expose raw matched secret substrings | Redacted matched text so raw secret characters never appear in diagnostic output |
| Redaction masking bug | `password` / `customer_identifier` masking could corrupt original key names or produce unbalanced quotes (e.g., on unquoted `secret=...`) | Switched to single-pass regex callback replacement preserving original key names and emitting balanced `${key}${sep}[REDACTED_PASSWORD]` |
| Policy evaluation fallback | Missing metric data previously fell back to `metrics[0]` or a simulated breach, conflating missing data with healthy/failing states | Removed cross-module fallback and simulated defaults; introduced explicit `MET` / `NOT_MET` / `INSUFFICIENT_DATA` semantics |
| Publish gate enforcement | Draft or modified-since-approval artifacts required strict fail-closed rejection | Added `checkPublishEligibility` in `src/services/workflowService.ts` and wired it into `publishApprovedExpertRequest` |
| Scenario Lab integrity | Several dossier scenarios relied on static/placeholder outcomes rather than executing real domain functions | Implemented `executeExecutableScenario` for `SC-01`..`SC-10` on isolated cloned snapshots (`SC-03` and `SC-04` still run proposal-decline/KB-archiving transitions inline rather than calling `PlatformStoreContext` methods directly) |
| Competitor data modeling | Combined competitor entries lacked explicit individual classification | Split `PHASE2_COMPETITORS` into 7 individual entries labeled `direct`, `indirect`, or `substitute` with no invented pricing/market claims |
| Support-session expiry | Client-side RBAC checked `active` without enforcing `expiresAt` | Added `isSupportSessionActive` in `src/services/rbacService.ts` and wired it into `AuthSessionContext.tsx`, `SC-10`, `runTests.ts`, and regression tests |
| Async test stability | `src/tests/changeImpactAnalysis.test.tsx` used a synchronous lookup for `Evidence note` under concurrent load | Switched to `await screen.findByPlaceholderText(/Evidence note/i)` |
| TypeScript contract mismatches | Batch edits introduced missing property/import issues (`category` excess property on `CategoryPolicy`, `ServiceItem` vs `ServiceEntity`, missing `ExpertRequest` fields) | Caught via `tsc --noEmit` and corrected before passing final verification |
| Outdated README facts | Prior `README.md` listed `Hardware & Sensors` instead of `Storage & Backup`, `15` Django apps instead of `16`, `26` Vitest files instead of `34`, `15` runner checkpoints instead of `12`, `29` backend files instead of `30`, and `TypeScript 5.8+` instead of `7.0.2` | Rewrote root `README.md` directly from inspected repository files |

---

## 7. Human Review & Verification

The submitting student/developer bears final responsibility for reviewing, understanding, defending, and verifying all submitted code, documentation, and academic claims.

- **Author / Student Name(s)**: `[CONFIRM: FULL NAME(S) & STUDENT ID(S)]`
- **Review Date**: `[CONFIRM: YYYY-MM-DD]`
- **Human Verification Checklist** (confirm prior to final submission):
  - `[ ]` Reviewed `README.md`, `AI_DISCLOSURE.md`, and `.github/workflows/frontend-ci.yml`
  - `[ ]` Confirmed live Demo Sandbox flows (`/dossier`, `/login`, Organization, Expert, Platform Admin)
  - `[ ]` Confirmed official course rubric requirements against the course instructor's page (external URL not accessible from sandbox)
  - `[ ]` Confirmed GitHub Actions status for `backend-postgres-ci.yml` and newly added `frontend-ci.yml` on the target repository

---

## 8. Testing & Debugging Performed

Fresh verification executed in the current sandbox (final pre-push stabilization, `2026-12-27`):

- `npx vitest run --reporter=dot` → **34 passed (34 files), 177 passed (177 tests)**
- `npm test` / `bun run test` (`tsx src/tests/runTests.ts`) → **12 Passed, 0 Failed**
- `tsc --noEmit` → **0 errors**
- `vite build` → **Build succeeded**

Backend pure-Python checks executed in the same workspace (no backend files modified since):

- `python3 -m compileall -q backend` → **0 errors**
- `PYTHONPATH=backend python3 -m unittest backend.tests.test_escrow_contract backend.tests.test_verify_deployment_config -v` → **15/15 OK** (`8` escrow contract + `7` deployment preflight)

Not executed in this sandbox (require external infrastructure):

- Django system checks, migrations, `pytest` suite, and `ruff` against PostgreSQL 16 and Redis
- GitHub Actions workflow execution (`backend-postgres-ci.yml` and `frontend-ci.yml`)
- Public hosting deployment (`P1-16`) and live payment gateway integration (`P2-19`)

---

## 9. Limitations of AI Assistance

- **No external network / infrastructure verification**: Within this sandbox, AI had no access to `.git` history, GitHub CLI (`gh`), PostgreSQL 16, Redis, Docker, Django, `pytest`, Ruff, live Vercel deployments, or the external course rubric website.
- **No authoritative memory of prior external runs**: Historical references to GitHub commit hashes, CI run IDs (e.g., Run #21 / `eb3c59a`), or earlier AI tool versions cannot be independently verified from the current workspace and are explicitly labeled as requiring human confirmation.
- **Client-side sandbox boundaries**: Demo Sandbox persistence uses browser `localStorage` for synthetic data only; real multi-tenant persistence, RBAC enforcement, and live settlement remain backend/external responsibilities.
- **Academic integrity**: AI assistance does not replace the developer's obligation to understand, verify, and disclose all parts of the submitted work in accordance with University of Yazd course policies.
