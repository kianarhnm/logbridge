# LogBridge — User Journey Audit (16 Core Journeys)

- **Audit Date:** 2026-12-31
- **Verification Scope:** Local frontend unit/component tests (`40/40` Vitest files, `205/205` tests), pure-Python backend tests (`14/14` suites), and static inspection of API/route contracts. Live end-to-end backend execution against PostgreSQL 16 remains externally blocked.

| # | User Journey | Entry Route / Module | Status | Evidence & Notes |
|---|---|---|---|---|
| 1 | Public visitor evaluates LogBridge value & capabilities | `/`, `/features`, `/pricing` | `VERIFIED` | Live on `logbridge-six.vercel.app`; bilingual FA/EN typography (`Vazirmatn` / `Plus Jakarta Sans` / `JetBrains Mono`) and 6 canonical labels verified in Stage 5N & Vitest. |
| 2 | Visitor explores interactive SOC simulation | `/security-demo` | `DEMO_ONLY` | Deterministic 14-step HyperShop scenario; now explicitly displays `HyperShop Interactive SOC Simulation — Synthetic Data / No Production Access` alongside `SIMULATED LIVE`. |
| 3 | User switches between FA (RTL) and EN (LTR) | Global `UiPreferencesProvider` | `VERIFIED` | Persisted via `STORAGE_KEYS.LANG`; tested across Vitest suites and 5 responsive viewports. |
| 4 | New user views authentication & workspace onboarding | `/login`, `/register` | `VERIFIED_WITH_LIMITATIONS` | UI validated; live JWT/session round-trip blocked by missing production backend deployment. |
| 5 | Organization member views 6 canonical monitoring modules | `/org/:slug/modules/*` | `VERIFIED_WITH_LIMITATIONS` | Taxonomy strictly limited to 6 modules (`hardware` rejected) in `npm test` (12/12) and Vitest; live telemetry storage requires PG16. |
| 6 | Alert rule triggers deduplicated `Incident` | `alerts` -> `incidents` | `VERIFIED_WITH_LIMITATIONS` | Pure-Python and service tests pass; live DB execution blocked pending committed migrations. |
| 7 | Incident triage, timeline, & RCA context | `/org/:slug/incidents/:id` | `VERIFIED_WITH_LIMITATIONS` | Single `Incident` source of truth; timeline excludes internal `has_key` metadata; PG16 CI pending. |
| 8 | Policy Engine evaluates 7-stage chain / 9-stage lifecycle | `policies/governance.py` | `VERIFIED_WITH_LIMITATIONS` | Precedence `regulatory > security > emergency > operational`; missing evidence returns `INSUFFICIENT_DATA`; verified in `test_stage5g1` & `test_final_audit_remediation`. |
| 9 | Security operator reviews Controlled Remediation (Tiers 1–5) | `/org/:slug/remediation` | `BLOCKED` | Tier 5 permanently blocked for all roles; dry-run locked in UI/API; backend `remediation` migration not yet committed to `main`. |
| 10 | Sanitization gate & immutable `EvidenceShare` | `/org/:slug/cases` | `VERIFIED_WITH_LIMITATIONS` | Deterministic redaction + edit invalidation + 64-char SHA-256 tested in `npm test`, `stage3EnterpriseWorkflows.test.tsx`, and `test_stage5g2`. |
| 11 | Compliance Center reference review & 5-dimension tracking | `/org/:slug/compliance` | `VERIFIED_WITH_LIMITATIONS` | All 5 separate verification dimensions displayed; external certification explicitly `NOT_CLAIMED`; AFTA strictly `UNVERIFIED`. |
| 12 | Regulatory source verification (SHA-256 + URL + clause/version) | `RegulatorySourceVerifyView` | `BLOCKED` | Hash-only bypass closed (`F-02`); requires `https://` URL + clause/version + 64-char SHA-256; backend `compliance` migration uncommitted. |
| 13 | Conditional GDPR breach assessment (Art. 33(5)/33/34) | `/org/:slug/compliance?tab=breaches` | `BLOCKED` | Nullable tri-state fields (`default=None`) fail closed as `insufficient_data`; `No 72h Clock` verified for non-PII outage; DB migration uncommitted. |
| 14 | Export Compliance Audit Package (JSON) | `/org/:slug/compliance` | `VERIFIED` | Client-side JSON download includes UTC timestamp, explicit `LIVE_API`/`DEMO_ONLY` source tag, 5 verification dimensions, and non-certification disclaimer. |
| 15 | Explainable Expert Matching & budget compatibility | `collaboration/matching.py` | `VERIFIED_WITH_LIMITATIONS` | Negotiable/unspecified candidates never excluded; cross-currency requires FX rate + source + timestamp (`Decimal`); DB query path awaits PG16 CI. |
| 16 | Marketplace settlement / escrow & live connectors | `escrow_contract.py` | `PLANNED` | Intentionally disabled (`LIVE_SETTLEMENT_ENABLED=False`, `live_connector_enabled=False`); contract invariants verified in `test_escrow_contract.py` (8/8). |
