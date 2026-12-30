# Project Origin and Evolution — LogBridge

> **Evidence Note:** This workspace contains source code, manifests (`logbridge_*_manifest.json`, `STAGE5G2`–`STAGE5J` manifests), and documentation, **not** a `.git` directory. Earlier commit dates, contributor lists, and phase timestamps not present in workspace files are explicitly labeled **`UNDOCUMENTED / NOT VERIFIED`**.

---

## 1. Original Problem & Product Concept
- **Problem Identified:** Engineering, DevOps, and IT operations teams already rely on fragmented monitoring stacks (e.g., Sentry, Zabbix, Prometheus, Grafana), yet still struggle with (1) turning noisy alerts into structured, auditable incidents, (2) safely sharing sensitive telemetry/logs with external specialists without leaking credentials or PII, and (3) retaining verified fixes as reusable institutional knowledge.
- **Target Users:** Organizations running critical software/cloud/database/network/security/storage infrastructure, plus independent DevOps, SRE, DB, network, and security specialists.
- **Initial Concept:** A two-sided B2B incident-operations platform that **complements** existing monitoring tools rather than replacing agents, enforces human-approved secret sanitization before external sharing, and tracks structured remediation and knowledge retention.

---

## 2. Documented Evolution Timeline

| Phase / Stage | Evidence in Workspace | Scope & Key Changes | Exact Date |
|---|---|---|---|
| Early Foundations (L0–L8 & E-Commerce Phases) | `logbridge_l0_ci_handoff_manifest.json`, `logbridge_release_handoff_manifest.json`, `logbridge_run16_repair_manifest.json`, `BusinessDossierPage.tsx` | Core Django modular monolith + React/Vite/Tailwind SPA, 6 canonical modules, 4-phase academic E-Commerce dossier (71 items), Demo Sandbox | `UNDOCUMENTED` in workspace |
| Batches 1–3 & Pre-Push Stabilization | `AI_DISCLOSURE.md` | Pure-TS FIPS 180-4 SHA-256 sanitization digest, fail-closed publish gating, 3-state Policy Engine, isolated Scenario Lab (`SC-01`..`SC-10`), `frontend-ci.yml`, support-session expiry | `2026-12-27` (observed in `AI_DISCLOSURE.md`) |
| Stages 5C–5E | Referenced in prior stage reports & codebase (`incidents/governance_api.py`, `remediation/`) | SOC operational workflow, operational intelligence, runtime validation & hardening | `UNDOCUMENTED` exact date |
| Stage 5F | `backend/tests/test_stage5f_unified_validation.py`, `src/tests/stage5fVerificationAndDisclaimers.test.tsx` | Authoritative action verification API, closure gate enforcement, risk disclaimers | `UNDOCUMENTED` exact date |
| Stage 5G.1–5G.3 | `STAGE5G2_EXPORT_MANIFEST.md`, `STAGE5G3_EXPORT_MANIFEST.md`, `backend/apps/incidents/outbox.py`, `backend/apps/organizations/usage.py` | Policy Engine scoping & fail-closed validation, `dry_run_simulator` live block, outbox adapter, `TechnicalCase` SHA-256 hardening, Organization Usage & Governance (7/30/90d) | `UNDOCUMENTED` exact date |
| Stage 5H | `STAGE5H_EXPORT_MANIFEST.md`, `backend/apps/compliance/governance.py`, `OrgSecurityOperationsPage.tsx` | Canonical 5-framework registry (incl. `AFTA_IRAN_UNVERIFIED`), deterministic 14-step `HyperShop` SOC demo (`/security-demo`), 7 governance docs | `2026-12-29` (observed in `socRegulatoryRegistryData.ts`) |
| Stage 5I | `STAGE5I_EXTERNAL_VERIFICATION_REPORT.md`, `STAGE5I_EXPORT_MANIFEST.md` | External verification & integration audit; caught GDPR contradiction guard, non-nullable GDPR booleans, `ws@8.22.2` advisory, missing `compliance`/`remediation` migrations | `2026-12-30` (manifest) |
| Stage 5J | `STAGE5J_RELEASE_BLOCKER_RESOLUTION_REPORT.md`, `STAGE5J_EXPORT_MANIFEST.md` | Resolved `ws` (`8.22.2` → `8.23.4`, 0 advisories), converted 4 GDPR booleans to nullable tri-state (`True`/`False`/`None`), documented `compliance`/`remediation` migration graph | `2026-12-30` |
| **Stage 5K** | This dossier & Stage 5K reports | Enterprise visual/UX & WCAG 2.2 AA improvements, 6-competitor individually sourced analysis, positioning, AI disclosure, Business Model Canvas, Customer Journey Map, Roadmap, full dossier index | `2026-12-30` |

---

## 3. Core Architecture & Governance Milestones
- Preserved exactly **six canonical monitoring modules** (`software`, `infrastructure`, `database`, `network`, `security`, `storage_backup`).
- Preserved **Incident** as the single source of truth (no parallel `SecurityIncident` model).
- Enforced strict **separation of SOC Tier (L1/L2/L3) vs Action Authorization Tier (1–5)** with Tier 5 unconditionally prohibited.
- Enforced **fail-closed Policy Engine** and **non-certification honesty** (`ISO/IEC 27001`, `NIST`, `GDPR`, `AFTA` never falsely claimed).
- Maintained **complete isolation** between the synthetic `/security-demo` sandbox and live backend APIs.

---

## 4. Remaining Historical Gaps
- Exact Git commit SHAs and original commit timestamps require checking `kianarhnm/logbridge` directly on GitHub.
- Team contributors beyond the repository owner (`kianarhnm` / `kiana.rahnamapour@gmail.com`) are **`UNDOCUMENTED`**.
