# LogBridge — Stage 5M Content Architecture Audit

**Date:** `2026-12-30`  
**Canonical Terminology Reference:** [`CANONICAL_TERMINOLOGY_GLOSSARY.md`](./CANONICAL_TERMINOLOGY_GLOSSARY.md)

---

## 1. Page-by-Page Content Audit Matrix

| Route / Surface | Primary Audience | Visitor's Main Question | Key Content Improved / Present | Status |
|---|---|---|---|---|
| `/` (`LandingPage.tsx`) | All 4 audiences | What is LogBridge and why does it matter? | Added canonical line (*"LogBridge bridges operational detection and governed resolution."*), **Four Audience Entry Paths** strip, readable prose sizing, and **canonical 6-label status badges** in the capability table alongside the 5-framework registry and 9-stage lifecycle. | `VERIFIED` (local `dist/`) |
| `/features` (`MarketingPages.tsx`) | Technical, Customer/Investor | What does it actually do vs. Sentry, Datadog, PagerDuty, etc.? | Added **Standardized Capability Specifications** table (roles, controls, outputs, canonical status) and **Grounded Positioning vs. 6 Existing Platforms** (crediting strengths, marking gaps honestly). | `VERIFIED` (local `dist/`) |
| `/how-it-works` (`MarketingPages.tsx`) | Technical, Executive | How does raw telemetry become a verified runbook? | 15-step workflow with explicit privacy-level badges (`PRIVATE`, `SANITIZED_SHARABLE`, etc.) and upgraded readable card typography. | `VERIFIED` (local `dist/`) |
| `/domains` (`MarketingPages.tsx`) | Technical, Academic | What do the 6 canonical modules cover? | Explicit `software`, `infrastructure` (physical hardware inside), `database`, `network`, `security`, `storage_backup` taxonomy with upgraded `text-sm` readability. | `VERIFIED` (local `dist/`) |
| `/pricing` (`MarketingPages.tsx`) | Customer, Investor | Is pricing live or experimental? | Re-labeled as **Commercial Hypotheses (`DEMO_ONLY` / `PLANNED`)** — explicit notice that zero paying customers, revenue claims, or live PSP gateways exist. | `VERIFIED` (local `dist/`) |
| `/security-demo` (`OrgSecurityOperationsPage.tsx`) | Executive, SOC | How do policy evaluation, SoD, and verification behave? | 14-step deterministic `HyperShop` synthetic playback (`SIMULATED LIVE`), zero live DB access, keyboard-accessible Event Explorer, non-certification boundary note. | `DEMO_ONLY` (isolated) |
| `/dossier` (`BusinessDossierPage.tsx`) | Academic, Investor | What is the origin, BMC, methodology, and 71-item rubric? | Links 4 phases, BMC, competitor analysis, scenario lab, and exact academic honesty notes (`69/71` verified; 2 external blockers flagged). | `VERIFIED_WITH_LIMITATIONS` |
| `/docs` (`PublicDocsPage.tsx`) | Technical, Academic | How is the architecture built and tested? | Bilingual architecture & workflow documentation linking ADRs and backend module boundaries. | `VERIFIED` |
| `/org/:slug/compliance` (`OrgCompliancePage.tsx`) | Executive, Compliance, DPO | How are ISO/NIST/GDPR/AFTA tracked? | 5 canonical frameworks (`AFTA` strictly `UNVERIFIED`), separate Art. 33(5)/33/34, nullable tri-state GDPR fields (`UNASSESSED` in lazy chunk `OrgCompliancePage-*.js`). | `VERIFIED` (UI) / `BLOCKED` (DB migration) |
| `/org/:slug/sanitization` | Technical, Privacy Reviewer | How is raw data prevented from leaking? | Side-by-side raw vs sanitized preview, SHA-256 digest chip, explicit edit-invalidates-approval button. | `VERIFIED` (Demo) / `VERIFIED_WITH_LIMITATIONS` (API) |

---

## 2. Canonical Four-Audience Narrative Alignment

1. **Executive / Management:** Core positioning line, governance-first workflow, explicit `MET` / `NOT_MET` / `INSUFFICIENT_DATA`, hard SOC-vs-Action-Tier separation, risk transparency, and live-vs-planned matrix directly on `/`.
2. **Technical / SRE / SOC:** Exact 6-module taxonomy, single `Incident` source of truth, non-causal correlation distinction, SHA-256 `EvidenceShare`, dry-run remediation default (`dry_run_completed`), 7-key engine chain → 9-stage lifecycle.
3. **Academic / University Evaluation:** Traceable links to `PROJECT_ORIGIN_AND_EVOLUTION.md`, `DEVELOPMENT_METHODOLOGY.md`, `ARCHITECTURE_DECISION_RECORDS.md` (ADR-001 to ADR-011), `AI_USAGE_AND_DEVELOPMENT_DISCLOSURE.md`, `RISK_REGISTER.md`, and exact test evidence (`203/203` Vitest, `12/12` `npm test`, `126/126` pure-Python `unittest`).
4. **Customer / Investor:** Honest `6`-competitor comparison, explicit commercial-hypothesis labeling on `/pricing`, BMC linked from `/pricing` and `/dossier`, zero invented traction/revenue/customers.

---

## 3. Terminology & Language Quality Rules Enforced

- `CANONICAL_TERMINOLOGY_GLOSSARY.md` standardizes **16 core EN/FA terms** (`Event`, `Alert`, `Incident`, `Evidence`, `TechnicalCase`, `Sanitization`, `EvidenceShare`, `Policy`, `Control`, `Requirement`, `Compliance`, `Remediation`, `Verification`, `SOC Tier`, `Action Authorization Tier`, `Expert / Specialist`).
- Canonical lifecycle consistently stated everywhere: **`Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit`**.
- `7-Stage Core Chain` explicitly explained as the 7-key backend `traceability_chain` dict inside `POLICY_ENGINE_EVALUATION_SPEC.md`, extended by **Verification** and **Audit** into the 9-stage lifecycle.
- No fake ISO/NIST/GDPR/AFTA certification claims anywhere in public copy.
