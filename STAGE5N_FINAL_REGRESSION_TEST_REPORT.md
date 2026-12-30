# LogBridge — Stage 5N Final Regression Test Report

**Audit Timestamp (UTC):** `2026-12-30T11:53:30Z`–`2026-12-30T11:55:48Z`
**Baseline Commit Matched:** `267d8134070b3e7340fe86305092d3c8e2338c4b` (post final `src/index.css` `letter-spacing: 0` edit)
**Overall Local Regression Status:** `VERIFIED_WITH_LIMITATIONS` (all frontend, static, and 13 pure-Python backend suites passed; 27 Django/PostgreSQL pytest suites require external DB environment)

---

## 1. Executed Local Verification Matrix (After Final CSS Edit)

| Check | Exact Command | Exit Code | Result | Status |
| --- | --- | --- | --- | --- |
| Full Vitest suite | `npx vitest run --reporter=dot` | `0` | **39/39 files, 203/203 passed** (`103.45s`) | `VERIFIED` |
| Service & Architecture tests | `npm test` (`tsx src/tests/runTests.ts`) | `0` | **12 passed, 0 failed** | `VERIFIED` |
| TypeScript check | `tsc --noEmit` (`lint_applet`) | `0` | Clean, 0 errors | `VERIFIED` |
| Vite production build | `vite build` (`compile_applet`) | `0` | Build succeeded (`dist/assets/index-mSAKraRx.js`, `index-DOSsjgWU.css`) | `VERIFIED` |
| Dependency security audit | `bun audit` | `0` | **0 vulnerabilities** (`337` packages, `253ms`) | `VERIFIED` |
| Python bytecode compile | `python3 -m compileall -q backend` | `0` | Clean, 0 syntax errors | `VERIFIED` |
| Pure-Python backend suites | `python3 -m unittest tests.<mod>` across 40 `backend/tests/test_*.py` | `0` | **13/13 runnable suites, 126/126 tests OK**, `OTHER_FAILURES=0` (`27` skipped due to missing `django`/`pytest`/`psycopg`) | `VERIFIED_WITH_LIMITATIONS` |
| Documentation link & empty-file check | Python link/size scanner across `55` root `.md` files | `0` | **`EMPTY_FILES: 0`**, **`BROKEN_LINKS: 0`** | `VERIFIED` |

*(Non-fatal Vitest stderr note: 5 jsdom notices `Not implemented: navigation to another Document` occurred in tests clicking external/download anchors; zero failures.)*

---

## 2. Exact Breakdown of 13 Passing Pure-Python Backend Suites (126 Tests)

1. `test_escrow_contract.py` — 8
2. `test_governance_invariants.py` — 15
3. `test_incident_governance_api.py` — 8
4. `test_stage2_api_contracts.py` — 9
5. `test_stage5d_soc_and_intelligence.py` — 13
6. `test_stage5e_validation.py` — 11
7. `test_stage5f_unified_validation.py` — 10
8. `test_stage5g1_policy_and_outbox.py` — 10
9. `test_stage5g2_integration.py` — 5
10. `test_stage5g3_completion.py` — 5
11. `test_stage5h_regulatory_and_soc.py` — 15
12. `test_stage5j_release_blockers.py` — 10
13. `test_verify_deployment_config.py` — 7

---

## 3. Tests Not Executable Locally (27 Backend Suites)

- **Missing local Python packages:** `django`, `rest_framework`, `pytest`, `ruff`, `psycopg`, `psycopg2`, `redis`, `celery`.
- **Missing local CLIs:** `pytest`, `ruff`, `psql`, `redis-cli`, `docker`.
- **Skipped suites (`27`):** `test_alerts`, `test_alerts_phase45`, `test_analytics`, `test_auth`, `test_change_ingestion`, `test_changes`, `test_collaboration`, `test_collaboration_proposals`, `test_dependencies`, `test_e2e_operational_workflow`, `test_expert_matching_and_e2e_collaboration`, `test_foundation`, `test_incident_correlation_rca`, `test_incidents`, `test_live_logs_l0`, `test_monitoring_modules`, `test_observability_phase46`, `test_opentelemetry_integrations`, `test_organizations`, `test_phase4_e2e_and_production_readiness`, `test_platform_governance`, `test_policy_engine`, `test_postgres_concurrency_and_constraints`, `test_rbac`, `test_resource_grants`, `test_slos`, `test_telemetry`.
- **Limitation type:** External environment limitation — these tests run in GitHub Actions `Backend PostgreSQL CI` (see `STAGE5N_BACKEND_AND_MIGRATION_READINESS.md`).

---

## 4. Source, Terminology & Invariant Scans

| Scan | Result | Notes |
| --- | --- | --- |
| Canonical 6 modules (`software`, `infrastructure`, `database`, `network`, `security`, `storage_backup`) | `VERIFIED` | Confirmed in `src/types/index.ts`, `src/data/socDemoScenarioData.ts`, and `chk_incident_canonical_mod` CheckConstraint |
| No `SecurityIncident` parallel model | `VERIFIED` | `0` hits for `class SecurityIncident` in `backend/` |
| No fake ISO 27001 / SOC 2 certification claims | `VERIFIED` | `0` hits |
| Iranian AFTA remains `UNVERIFIED` | `VERIFIED` | All 19 regex hits across `src/` & docs explicitly mark AFTA as `UNVERIFIED` / `unverified` |
| `7-stage` vs `9-stage` traceability | `VERIFIED` | 3 hits document `7-Stage Core Chain` extended to `9-Stage Governance Lifecycle`; 1 hit (`bridgeLogDocumentationData.ts:709`) refers to the separate 7-stage incident status machine (`Detected to Reviewed`) |
| Secrets scan (`AKIA...`, `ghp_...`, `sk-...`, PEM private keys) | `VERIFIED` | `0` hits across `src/`, `backend/`, `.github/` |
| Final `src/index.css` typography polish | `VERIFIED` | `[dir="ltr"] body` and `[dir="rtl"] body` both set `letter-spacing: 0` (`normal` computed); `[dir="ltr"] h1, h2` set `-0.015em` / `1.22`; `[dir="rtl"] h1, h2` set `0` / `1.38` |
| All 9 Stage 5M reports + glossary + dossier | `VERIFIED` | All present, non-empty, `0` broken links |
