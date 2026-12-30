# Stage 5K Project Dossier Index — LogBridge

Central navigable index linking every authoritative document across the LogBridge repository (marking where existing Stage 5H–5J documents serve as the canonical source to avoid duplicate drift).

## 1. Product, Business & Market Positioning
- [`PROJECT_OVERVIEW.md`](./PROJECT_OVERVIEW.md) — Executive summary, four pillars, stack, and maturity snapshot.
- [`BUSINESS_MODEL_CANVAS.md`](./BUSINESS_MODEL_CANVAS.md) — Two-sided canvas (organizations + specialists); revenue labeled as hypotheses.
- [`CUSTOMER_JOURNEY_MAP.md`](./CUSTOMER_JOURNEY_MAP.md) — Separate Organization (12-stage) and Specialist (10-stage) journeys with implementation status.
- [`PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md`](./PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md) — Canonical matrix using strictly the 6 Stage 5K labels (`VERIFIED`, `VERIFIED_WITH_LIMITATIONS`, `BLOCKED`, `FAILED`, `DEMO_ONLY`, `PLANNED`).
- [`COMPETITIVE_LANDSCAPE_ANALYSIS.md`](./COMPETITIVE_LANDSCAPE_ANALYSIS.md) — Individual profiles of Sentry, Datadog, Better Stack, PagerDuty, Upwork, and Freelancer.com.
- [`COMPETITOR_FEATURE_COMPARISON.md`](./COMPETITOR_FEATURE_COMPARISON.md) — 23-dimension feature matrix with `VERIFIED`/`PARTIAL`/`NOT FOUND IN REVIEWED SOURCES` labels.
- [`COMPETITIVE_SOURCE_REGISTER.md`](./COMPETITIVE_SOURCE_REGISTER.md) — Official source URLs & review date (`2026-12-30`).
- [`LOGBRIDGE_POSITIONING_AND_DIFFERENTIATION.md`](./LOGBRIDGE_POSITIONING_AND_DIFFERENTIATION.md) — Core positioning statement, four pillars, differentiators, gaps, and executive summary.
- [`STAGE5K_COMPETITIVE_ANALYSIS_REPORT.md`](./STAGE5K_COMPETITIVE_ANALYSIS_REPORT.md) — Consolidated Stage 5K competitive report.

## 2. Architecture & Engineering
- [`README.md`](./README.md) — Setup, 18 Django apps, frontend/backend architecture, and non-certification notice.
- [`ARCHITECTURE_DECISION_RECORDS.md`](./ARCHITECTURE_DECISION_RECORDS.md) — ADR-001 through ADR-011 documenting key technical and governance decisions.
- [`POLICY_ENGINE_EVALUATION_SPEC.md`](./POLICY_ENGINE_EVALUATION_SPEC.md) — Authoritative 7-stage fail-closed Policy Engine spec (`MET` / `NOT_MET` / `INSUFFICIENT_DATA`).
- [`DEMO_DATA_AND_SIMULATION_BOUNDARIES.md`](./DEMO_DATA_AND_SIMULATION_BOUNDARIES.md) — Strict separation between synthetic demos and live backend APIs.
- [`HANDOFF_README.md`](./HANDOFF_README.md) & [`RELEASE_HANDOFF.md`](./RELEASE_HANDOFF.md) — Deployment & release handoff notes.

## 3. Governance, Regulatory & Security
- [`FRAMEWORK_ALIGNMENT_MATRIX.md`](./FRAMEWORK_ALIGNMENT_MATRIX.md) — Canonical 5-framework alignment (`ISO/IEC 27001:2022`, `ISO/IEC 27035`, `NIST SP 800-61 Rev. 3`, `GDPR`, `AFTA UNVERIFIED`).
- [`REGULATORY_CONTROL_TRACEABILITY.md`](./REGULATORY_CONTROL_TRACEABILITY.md) — RegulatorySource schema & fail-closed activation rules.
- [`GDPR_BREACH_ASSESSMENT_GUIDE.md`](./GDPR_BREACH_ASSESSMENT_GUIDE.md) — Separate Art. 33(5)/33/34 + Stage 5J nullable tri-state booleans & contradiction guards.
- [`AFTA_SOURCE_VERIFICATION_STATUS.md`](./AFTA_SOURCE_VERIFICATION_STATUS.md) — Explicit `UNVERIFIED` status & import requirements for Iranian AFTA.
- [`SECURITY_INCIDENT_SCENARIOS.md`](./SECURITY_INCIDENT_SCENARIOS.md) — Reference security incident scenarios.

## 4. Demonstration & Walkthrough
- [`SECURITY_OPERATIONS_DEMO.md`](./SECURITY_OPERATIONS_DEMO.md) — Architecture of the 14-step `HyperShop` console.
- [`DEMO_PRESENTATION_GUIDE.md`](./DEMO_PRESENTATION_GUIDE.md) — 5-minute executive and 12-minute technical presentation plan.
- [`DEMO_SCENARIO_AND_SPEAKER_NOTES.md`](./DEMO_SCENARIO_AND_SPEAKER_NOTES.md) — Step-by-step narration notes.
- [`PRODUCT_WALKTHROUGH.md`](./PRODUCT_WALKTHROUGH.md) — Complete route-accurate walkthrough across Public, Org, Expert, and Admin workspaces.

## 5. Project History, AI Disclosure, Risks & Roadmap
- [`PROJECT_ORIGIN_AND_EVOLUTION.md`](./PROJECT_ORIGIN_AND_EVOLUTION.md) — Evidence-grounded origin & stage history (unverified dates marked explicitly).
- [`DEVELOPMENT_METHODOLOGY.md`](./DEVELOPMENT_METHODOLOGY.md) — Staged iterative engineering methodology.
- [`DEVELOPMENT_ROADMAP.md`](./DEVELOPMENT_ROADMAP.md) — 3-month, 6-month, and long-term roadmap.
- [`RISK_REGISTER.md`](./RISK_REGISTER.md) — Technical, CI, compliance, supply chain, UX, and commercial risks.
- [`AI_DISCLOSURE.md`](./AI_DISCLOSURE.md) — Original University of Yazd E-Commerce disclosure.
- [`AI_USAGE_AND_DEVELOPMENT_DISCLOSURE.md`](./AI_USAGE_AND_DEVELOPMENT_DISCLOSURE.md) — Extended Stage 5K Google AI Studio (`models/gemini-helium` for 5K; prior sessions `NOT VERIFIED`) & ChatGPT disclosure.

## 6. Stage Reports & Export Manifests
- **Stage 5M (Typography, Content Architecture & Product Excellence):**
  - [`STAGE5M_FINAL_PRODUCT_EXCELLENCE_REPORT.md`](./STAGE5M_FINAL_PRODUCT_EXCELLENCE_REPORT.md)
  - [`STAGE5M_TYPOGRAPHY_AND_VISUAL_AUDIT.md`](./STAGE5M_TYPOGRAPHY_AND_VISUAL_AUDIT.md)
  - [`STAGE5M_CONTENT_ARCHITECTURE_AUDIT.md`](./STAGE5M_CONTENT_ARCHITECTURE_AUDIT.md)
  - [`STAGE5M_PRODUCT_POSITIONING_AND_DIFFERENTIATION.md`](./STAGE5M_PRODUCT_POSITIONING_AND_DIFFERENTIATION.md)
  - [`STAGE5M_AUDIENCE_JOURNEY_AND_CONVERSION_REPORT.md`](./STAGE5M_AUDIENCE_JOURNEY_AND_CONVERSION_REPORT.md)
  - [`STAGE5M_DOSSIER_COMPLETENESS_AUDIT.md`](./STAGE5M_DOSSIER_COMPLETENESS_AUDIT.md)
  - [`STAGE5M_BROWSER_QA_REPORT.md`](./STAGE5M_BROWSER_QA_REPORT.md)
  - [`STAGE5M_RELEASE_READINESS_CHECKLIST.md`](./STAGE5M_RELEASE_READINESS_CHECKLIST.md)
  - [`STAGE5M_EXPORT_MANIFEST.md`](./STAGE5M_EXPORT_MANIFEST.md)
  - [`CANONICAL_TERMINOLOGY_GLOSSARY.md`](./CANONICAL_TERMINOLOGY_GLOSSARY.md) — Shared EN/FA domain glossary (16 terms).
- **Stage 5L (Final Integration & Live Browser QA):**
  - [`STAGE5L_FINAL_INTEGRATION_REPORT.md`](./STAGE5L_FINAL_INTEGRATION_REPORT.md), [`STAGE5L_BROWSER_QA_REPORT.md`](./STAGE5L_BROWSER_QA_REPORT.md), [`STAGE5L_RELEASE_READINESS_CHECKLIST.md`](./STAGE5L_RELEASE_READINESS_CHECKLIST.md), [`STAGE5L_EXPORT_MANIFEST.md`](./STAGE5L_EXPORT_MANIFEST.md)
- **Stage 5K & Earlier:**
  - [`STAGE5K_PRODUCT_EXCELLENCE_REPORT.md`](./STAGE5K_PRODUCT_EXCELLENCE_REPORT.md) — Master 24-section Stage 5K report.
  - [`STAGE5K_VISUAL_AUDIT_REPORT.md`](./STAGE5K_VISUAL_AUDIT_REPORT.md) — Live HTTP baseline & Stage 5K UI/A11y fixes.
  - [`STAGE5K_EXPORT_MANIFEST.md`](./STAGE5K_EXPORT_MANIFEST.md) — Complete Stage 5K changed-file manifest & external checklist.
  - [`STAGE5J_RELEASE_BLOCKER_RESOLUTION_REPORT.md`](./STAGE5J_RELEASE_BLOCKER_RESOLUTION_REPORT.md) & [`STAGE5J_EXPORT_MANIFEST.md`](./STAGE5J_EXPORT_MANIFEST.md)
  - [`STAGE5I_EXTERNAL_VERIFICATION_REPORT.md`](./STAGE5I_EXTERNAL_VERIFICATION_REPORT.md) & [`STAGE5I_EXPORT_MANIFEST.md`](./STAGE5I_EXPORT_MANIFEST.md)
  - [`STAGE5H_EXPORT_MANIFEST.md`](./STAGE5H_EXPORT_MANIFEST.md), [`STAGE5G3_EXPORT_MANIFEST.md`](./STAGE5G3_EXPORT_MANIFEST.md), [`STAGE5G2_EXPORT_MANIFEST.md`](./STAGE5G2_EXPORT_MANIFEST.md)

## 7. Requested Documents Not Created as Empty Placeholders
Per the rule *do not create empty or redundant overlapping documents*, standalone stubs were **intentionally omitted** where either (a) an existing canonical spec already covers the content (`SYSTEM_ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `DATABASE_SCHEMA_OVERVIEW.md` covered in `README.md` and `backend/`; `THREAT_MODEL.md` / `SECURITY_ARCHITECTURE.md` covered across `SECURITY_INCIDENT_SCENARIOS.md`, `POLICY_ENGINE_EVALUATION_SPEC.md`, and `REGULATORY_CONTROL_TRACEABILITY.md`), or (b) runtime metrics/production ops runbooks depend on unprovisioned external infrastructure (`BACKUP_AND_RECOVERY_GUIDE.md`, `OBSERVABILITY_AND_MONITORING_GUIDE.md`). These remain recommended for post-CI Horizon 2 completion.
