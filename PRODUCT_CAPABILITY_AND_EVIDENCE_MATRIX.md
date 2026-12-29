# Product Capability and Evidence Matrix

Strictly separates **Implemented**, **Locally Tested**, **Demonstration Only**, **Requires External Integration**, and **Blocked / Pending Verification** capabilities.

| Capability | Category | Source Code | API / Route | Automated Test Evidence | Status |
|---|---|---|---|---|---|
| 6 Canonical Monitoring Modules | Core Architecture | `src/demo/modulesMeta.ts`, `backend/apps/monitoring` | `/org/:slug/monitoring` | `npm test`, Vitest 38/38 | Implemented & Locally Tested |
| Incident Single Source of Truth | Core Architecture | `backend/apps/incidents/models.py`, `services.py`, `governance_api.py` | `/org/:slug/incidents` | Pure-Python `unittest` (84+ tests) | Implemented & Locally Tested (PG16 CI Pending) |
| Sanitization Gate & Immutable `EvidenceShare` | Privacy & Collaboration | `src/services/sanitizationService.ts`, `backend/apps/collaboration/technical_case_api.py` | `/org/:slug/sanitization`, `/org/:slug/technical-cases` | `test_stage5g2_integration.py`, Vitest | Implemented & Locally Tested (PG16 CI Pending) |
| Policy Engine 7-Stage Chain & Fail-Closed | Governance | `backend/apps/policies/governance.py` | `governance_api.py`, `remediation/api.py` | `test_stage5g1_policy_and_outbox.py`, `test_stage5h_regulatory_and_soc.py` | Implemented & Locally Tested (PG16 CI Pending) |
| Canonical Regulatory Registry & GDPR Art. 33(5)/33/34 Evaluator | Compliance | `backend/apps/compliance/governance.py`, `api.py`, `src/data/socRegulatoryRegistryData.ts` | `GET /api/v1/organizations/<slug>/compliance/registry-catalog/` | `test_stage5h_regulatory_and_soc.py` | Implemented & Locally Tested (PG16 CI Pending) |
| Organization Usage & Governance (7/30/90d) | Governance | `backend/apps/organizations/usage.py`, `serializers.py`, `src/components/governance/LiveOrgGovernancePanels.tsx` | `GET /api/v1/organizations/<slug>/usage/` | `phase4OrgUsageGovernance.test.tsx`, `test_stage5g3_completion.py` | Implemented & Locally Tested (PG16 CI Pending) |
| Security Operations Demo (`HyperShop` 14-Step) | Presentation Demo | `src/data/socDemoScenarioData.ts`, `src/services/socDemoRunnerService.ts`, `src/pages/organization/OrgSecurityOperationsPage.tsx` | `/security-demo`, `/org/:slug/security-ops` | `src/tests/stage5hSecurityOpsDemo.test.tsx` | **Demonstration Only** (Isolated Sandbox) |
| Controlled Remediation Engine (Tier 1–5) | Response Governance | `backend/apps/remediation/api.py`, `services.py`, `src/pages/organization/OrgRemediationPage.tsx` | `/org/:slug/remediation` | Pure-Python `unittest` + UI | Implemented (Execution is **Dry-Run Only**) |
| Live Firewall / EDR / IAM / Network Connectors | Integrations | Disabled by default (`live_connector_enabled=False`) | None active | N/A | **Requires External Integration** |
| Official Iranian AFTA Clause Catalog | Compliance | `AFTA_IRAN_UNVERIFIED` placeholder only | `/compliance/sources/` | Verified blocked in `test_stage5h_regulatory_and_soc.py` | **Planned / UNVERIFIED** |
| Django 5.1 Migrations & PostgreSQL 16 Full Pytest | Infrastructure / CI | `.github/workflows/generate-django-migrations.yml`, `backend-postgres-ci.yml` | GitHub Actions | Blocked in workspace (no PG16/Django) | **Blocked (External CI Required)** |
| Vercel Backend Deployment (`backend` canonical) | Production Ops | `backend/vercel.json`, `backend/config/settings/prod.py` | Vercel Project Settings | External status: `ERROR` (empty env vars) | **Blocked (External Env Config Required)** |
| Outbox Delivery Mechanism | Reliability | `backend/apps/incidents/outbox.py` | Internal helper (dedicated model migration pending) | `test_stage5g1`, `test_stage5g2`, `test_stage5g3` | At-Least-Once Only (**NOT** exactly-once) |
