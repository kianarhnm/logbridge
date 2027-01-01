# LogBridge — Final Capability Matrix

Uses strictly the six canonical labels: `VERIFIED`, `VERIFIED_WITH_LIMITATIONS`, `BLOCKED`, `FAILED`, `DEMO_ONLY`, `PLANNED`.

| Capability | Status | Evidence Summary |
|---|---|---|
| Frontend Marketing, Docs, Bilingual FA/EN Typography & Responsive Layout | `VERIFIED` | Live `HTTP/2 200` on `logbridge-six.vercel.app`; `vite build` & `tsc --noEmit` green; `bun audit` 0 vulnerabilities. |
| HyperShop 14-Step Interactive SOC Demo | `DEMO_ONLY` | Synthetic, isolated from production DB, explicitly labeled `HyperShop Interactive SOC Simulation — Synthetic Data / No Production Access` + `SIMULATED LIVE`. |
| Compliance Center 5-Dimension Traceability & JSON Audit Package Export | `VERIFIED` | Verified in `finalAuditRemediation.test.tsx`; external certification explicitly `NOT_CLAIMED`. |
| 6 Canonical Monitoring Modules Taxonomy | `VERIFIED_WITH_LIMITATIONS` | Verified in `npm test` (12/12) & Vitest; live PG16 persistence blocked externally. |
| Sanitization Gate & SHA-256 `EvidenceShare` | `VERIFIED_WITH_LIMITATIONS` | Verified in `npm test`, Vitest, and `test_stage5g2`; live PG16 verification blocked. |
| Policy Engine Precedence & Fail-Closed `INSUFFICIENT_DATA` | `VERIFIED_WITH_LIMITATIONS` | Verified in pure-Python suites (`test_stage5g1`, `test_final_audit_remediation`); live PG16 blocked. |
| Explainable Expert Matching Budget Compatibility (`Decimal` + FX Guard) | `VERIFIED_WITH_LIMITATIONS` | Pure-Python AST tests passing (`test_final_audit_remediation`); DB query integration awaits PG16 CI. |
| Regulatory Source Verification (`https://` + clause/version + SHA-256) | `VERIFIED_WITH_LIMITATIONS` | Hash-only bypass closed in `compliance/api.py`; awaits committed `compliance` migration & DRF test run. |
| Django 5.1 Initial Migrations (17 models, 6 apps) | `BLOCKED` | Generated in Run `#3` artifact `18318954544`, NOT yet committed to `main`. |
| Backend PostgreSQL 16 CI (`pytest` + Ruff + schema check) | `BLOCKED` | Latest run `#34` (`52738145944`) failed; must re-run after committing migrations. |
| Controlled Remediation (DB-backed Tiers 1–5) | `BLOCKED` | Tier 5 hard block verified in code; `remediation` migration uncommitted; live connectors disabled. |
| Conditional GDPR Breach Register (DB-backed Art. 33(5)/33/34) | `BLOCKED` | Pure-Python nullable tri-state logic verified; `compliance` migration uncommitted. |
| Vercel Production Backend API (`/api/v1/`, `/api/health/`) | `BLOCKED` | 5 duplicate failing backend projects return `HTTP 404`; env vars unverified. |
| Official Iranian AFTA Clause Catalog | `BLOCKED` | Strictly `UNVERIFIED`; zero clauses hardcoded; official documents not yet imported. |
| Live Firewall / EDR / IAM / Network Connectors | `PLANNED` | Intentionally disabled (`live_connector_enabled=False`). |
| Live Escrow / PSP Payments & Settlements | `PLANNED` | Intentionally disabled (`LIVE_SETTLEMENT_ENABLED=False`); contract tests `8/8` passing. |
| Third-Party ISO/NIST/GDPR/AFTA Product Certification | `PLANNED` | Not claimed anywhere (`externalCertification: NOT_CLAIMED`). |

Full implementation-level mapping is maintained in [PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md](../PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md).
