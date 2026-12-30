# Demo Presentation Guide — LogBridge

> **Golden Rule:** Always state clearly before starting that the **HyperShop E-Commerce Cloud** walkthrough (`/security-demo`) uses **synthetic `SIMULATED LIVE` data** isolated from the production database.

## 1. Pre-Demo Checklist
- Open `https://logbridge-six.vercel.app` (or local `vite` dev server).
- Choose preferred language (`FA` RTL or `EN` LTR) and theme (Light / Dark).
- Open `/security-demo` in a fresh tab (starts deterministically at Step 1 / 14).
- Confirm audience focus:
  - **Academic / Executive (~5 min):** Landing Page → Four Pillars → `/security-demo` Play/Step overview → Policy & Compliance → Response Governance (Tier 5 block + SoD) → Honest Capability Status.
  - **Technical / Security (~12 min):** Full 14-step playback, Event Explorer filtering, Investigation timeline & dependency map, 9-stage Regulatory Traceability, GDPR nullable tri-state notes, TechnicalCase & SHA-256 `EvidenceShare`.

## 2. Core Narrative (14 Deterministic Steps)
1. **Enter LogBridge:** Services & telemetry become visible across 6 canonical modules.
2. **Trigger & Detect:** Synthetic HyperShop alert surfaces in Event Explorer.
3. **Correlate into Incident:** Single `Incident` source of truth links events without claiming proven causation.
4. **Investigate & Escalate:** Dependency impact graph + SOC L1 → L2 → L3 handoff (ownership ≠ execution authority).
5. **Evaluate Policy & Regulatory Traceability:** `Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit` (`MET` / `NOT_MET` / `INSUFFICIENT_DATA`).
6. **Identify Evidence Gaps:** Missing evidence never returns `MET`; AFTA stays `UNVERIFIED`.
7. **Prepare Sanitized Expert Case:** Deterministic redaction, SHA-256 `EvidenceShare`, scoped access.
8. **Authorize Response Safely:** Test **Self-Approval rejection (SoD)** and **Tier 5 hard block**, then perform independent approval.
9. **Simulated Remediation:** Run `dry_run_completed` simulation (live connectors remain disabled).
10. **Independent Verification & Audit:** Record independent verifier sign-off and inspect immutable audit trail + runbook retention.

## 3. Hard Boundaries to State Aloud
- LogBridge is **NOT** certified under ISO/IEC 27001, NIST, GDPR, or Iranian AFTA.
- Live escrow/payments (`LIVE_SETTLEMENT_ENABLED=False`) and live firewall/EDR/IAM connectors are **not active**.
- Release readiness remains **`BLOCKED`** pending external Django 5.1 PostgreSQL 16 migrations, CI, Ruff, and Vercel backend env verification.
