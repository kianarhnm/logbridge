# Customer Journey Map — LogBridge

Status tags reflect **actual repository reality**: `Implemented (API/UI)` · `Demo/Simulated` · `Planned / External`.

---

## 1. Organization Journey

| Stage | User Action | Touchpoint / Route | Current Status | Key Pain Point Addressed |
|---|---|---|---|---|
| 1. Discovery & Demo | Explore value prop & 14-step HyperShop SOC walkthrough | `/`, `/security-demo` | `Demo/Simulated` (zero live DB coupling) | Evaluates governance & privacy flow safely before signup |
| 2. Registration | Create organization workspace & owner account | `/register-organization`, `/login` | `Implemented (API/UI)` *(PG16 CI pending)* | Structured tenant onboarding |
| 3. Organization Setup | Configure teams, members, RBAC roles, services, CMDB assets | `/org/:slug/onboarding`, `/services`, `/assets`, `/roles` | `Implemented (API/UI)` *(some panels Demo fallback)* | Single service/asset inventory across 6 modules |
| 4. Telemetry Integration | Connect OTLP/webhooks from existing monitoring tools | `/org/:slug/integrations`, `/monitoring` | `Implemented (API/UI)` *(live infra connectors external)* | Keeps existing Sentry/Zabbix/Prometheus agents |
| 5. Incident Detection | Correlate alerts into a single `Incident` record | `/org/:slug/alerts`, `/org/:slug/incidents` | `Implemented (API/UI)` *(PG16 CI pending)* | Reduces alert fragmentation |
| 6. Investigation | Analyze dependencies, related changes, recurrence & policies | `/org/:slug/incidents/:id`, `/changes`, `/dependencies` | `Implemented (API/UI)` | Separates correlation from proven causation |
| 7. Evidence Preparation | Run secret redaction, review digest, approve sanitized pack | `/org/:slug/sanitization`, `/technical-cases` | `Implemented (API/UI)` | Prevents credential/PII leakage; edit invalidates approval |
| 8. Expert Access Request | Publish approved `EvidenceShare` & invite specialists | `/org/:slug/expert-requests` | `Demo/Simulated` (marketplace liquidity planned) | Controlled, scoped external access |
| 9. Collaboration | Work inside isolated incident room with scoped specialist | `/org/:slug/collaboration` | `Implemented (API/UI)` / `Demo/Simulated` | Auditable communication without broad VPN access |
| 10. Action Authorization | Check Tier 1–5 rules, SoD (`requester ≠ approver`), dry-run | `/org/:slug/remediation`, `/compliance` | `Implemented (API/UI)` *(dry-run only; migration pending)* | Prevents unauthorized/Tier 5 actions |
| 11. Resolution Verification | Independent verifier checks outcome & approves closure | `/org/:slug/incidents/:id` | `Implemented (API/UI)` | Ensures fixes actually resolved impact |
| 12. Audit & Reporting | Review audit logs, archive runbook, track GDPR/SoA | `/org/:slug/audit-logs`, `/knowledge-base`, `/compliance` | `Implemented (API/UI)` *(migration & live cert external)* | Retains institutional knowledge & audit trail |

---

## 2. Specialist Journey

| Stage | Specialist Action | Touchpoint / Route | Current Status | Notes |
|---|---|---|---|---|
| 1. Registration | Apply to join specialist network | `/experts/apply`, `/signup` | `Implemented (UI/Demo)` | Real KYC/identity verification is `Planned / External` |
| 2. Profile & Skills | Declare domains across 6 canonical modules | `/expert/profile`, `/expert/skills`, `/expert/employment` | `Implemented (UI/Demo)` | Taxonomy aligned to org modules |
| 3. Verification | Platform admin reviews credentials | `/expert/credentials`, `/admin/experts` | `Demo/Simulated` | Background/certificate checks require external process |
| 4. Expertise Matching | Discover sanitized incident requests matching skills | `/expert/opportunities`, `/expert/requests/:id` | `Demo/Simulated` | No live commercial liquidity yet |
| 5. Controlled Access | Accept scoped `EvidenceShare` (no raw secrets) | `/expert/proposals`, `/expert/projects` | `Implemented (API/UI)` | Zero unredacted secret exposure |
| 6. Evidence Review | Inspect redacted logs/traces & SHA-256 integrity | `/expert/collaboration/:projectId` | `Implemented (API/UI)` | Read-only immutable snapshot |
| 7. Collaboration | Propose root-cause hypotheses & remediation steps | `/expert/messages`, `/expert/collaboration` | `Implemented (API/UI)` | Isolated room per engagement |
| 8. Work Execution | Submit structured Resolution Report | `/expert/reports` | `Implemented (API/UI)` | Org executes approved actions under SoD |
| 9. Verification | Org independently validates fix & closes engagement | Org console closure gate | `Implemented (API/UI)` | Triggers runbook archiving |
| 10. Feedback & Knowledge | Ratings, earnings & archived runbook reuse | `/expert/reviews`, `/expert/earnings` | `Demo/Simulated` / `Planned / External` | Live payouts/escrow require licensed PSP (`LIVE_SETTLEMENT_ENABLED=False`) |
