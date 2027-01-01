# LogBridge — Architecture Map (Final Audit Baseline)

- **Audit Date:** 2026-12-31
- **Remote Baseline:** `kianarhnm/logbridge` `main` @ `3fdb3080c65af3dcc1619845be0899d7911a686d`
- **Production Frontend:** `https://logbridge-six.vercel.app` (`HTTP/2 200`)
- **Workspace Mode:** AI Studio sandbox (no `.git`, no Django/PostgreSQL/Redis/Ruff/Vercel CLI)

## 1. High-Level System Architecture

```text
[Browser: Bilingual React 19 + Vite SPA (FA/RTL Vazirmatn, EN/LTR Plus Jakarta Sans, JetBrains Mono)]
   ├── Public Marketing & Evaluation Surface (Landing, Features, Pricing, Security Demo, Docs)
   ├── Interactive Demo Sandbox (localStorage-isolated; zero backend mutation)
   │     └── HyperShop 14-Step SOC Simulation (explicitly labeled synthetic, no production access)
   └── Live Backend API Mode (Bearer / Session HTTPS client -> /api/v1/*)
           │
           ▼
[Backend: Django 5.1 + DRF + PostgreSQL 16 (config/settings/prod.py)]
   ├── accounts, organizations, rbac (tenant scoping, SoD, AuthorizationAuditLog)
   ├── monitoring, telemetry, alerts (6 canonical modules: software, infrastructure,
   │     database, network, security, storage_backup; hardware rejected)
   ├── services (CMDB assets, environments, directed dependency graph)
   ├── incidents (Single Source of Truth `Incident` model + outbox adapter)
   ├── policies (7-stage core chain -> 9-stage governance lifecycle; MET/NOT_MET/INSUFFICIENT_DATA)
   ├── remediation (Tiers 1–5; Tier 5 permanently blocked; dry-run default)
   ├── compliance (9 models; 5 canonical frameworks; nullable tri-state GDPR Art. 33(5)/33/34)
   └── collaboration (TechnicalCase, EvidenceShare SHA-256, Expert Matching, escrow_contract)
```

## 2. Non-Negotiable Architectural Invariants

| Invariant | Primary Source Location | Current Status |
|---|---|---|
| 6 canonical modules only (`hardware` rejected) | `backend/apps/monitoring/models.py`, `src/types/index.ts` | Verified in code & tests |
| Single `Incident` source of truth (no `SecurityIncident`) | `backend/apps/incidents/models.py`, `governance_api.py` | Verified in code |
| Policy precedence: `regulatory > security > emergency > operational` | `backend/apps/policies/governance.py` | Verified in pure-Python tests |
| Missing policy/compliance evidence never evaluates as `MET` | `backend/apps/policies/governance.py`, `compliance/governance.py` | Verified in pure-Python tests |
| Remediation Tier 5 unconditionally blocked for ALL actors | `backend/apps/remediation/api.py`, `models.py` | Verified in code |
| Live remediation connectors disabled (`dry_run_completed` default) | `backend/apps/remediation/api.py` | Intentionally disabled |
| Live payment/escrow disabled (`LIVE_SETTLEMENT_ENABLED = False`) | `backend/apps/collaboration/escrow_contract.py` | Verified in unit tests |
| Iranian AFTA strictly `UNVERIFIED` until official import + verify | `backend/apps/compliance/governance.py`, `api.py` | Hardened against hash-only bypass |
| Synthetic demo isolated from production DB | `src/pages/organization/OrgSecurityOperationsPage.tsx` | Explicitly labeled |

## 3. Migration Graph & External Backend Topology

- **Static Forensics:** 91 concrete Django models across the backend; **17 unmigrated concrete models** across 6 apps (`compliance` 9, `remediation` 2, `services` 2, `incidents` 2, `collaboration` 1, `policies` 1) plus 30 additive unmigrated fields (`Incident` 22, `OperationalPolicy` 8).
- **CI Artifact Generated:** GitHub Actions workflow `Generate Django Migrations (Manual Review Artifact)` Run `#3` (`52941727002` on `3fdb3080c6`) **SUCCEEDED** across all 14 steps and uploaded `generated-django-migrations` (`id=18318954544`, 17,210 bytes). Those files are **not yet committed to `main`**.
- **Duplicate Vercel Backend Projects:** Five failing Vercel backend projects currently exist (`backend`, `backend-vgo6`, `backend-p5gf`, `backend-sfh9`, `backend-xaka`), all returning `HTTP 404` on `/api/health/`.

## 4. Related Audit Documents

- [User Journey Audit](USER_JOURNEY_AUDIT.md)
- [Issue Register](ISSUE_REGISTER.md)
- [Final Execution Report](FINAL_EXECUTION_REPORT.md)
- [Final Test Matrix](FINAL_TEST_MATRIX.md)
- [Final Security Report](FINAL_SECURITY_REPORT.md)
- [Final Deployment Report](FINAL_DEPLOYMENT_REPORT.md)
- [Final Capability Matrix](FINAL_CAPABILITY_MATRIX.md)
- [Remaining External Blockers](REMAINING_EXTERNAL_BLOCKERS.md)
- [Product Capability and Evidence Matrix](../PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md)
