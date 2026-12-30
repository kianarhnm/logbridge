# Competitor Feature Comparison Matrix

**Research Date:** 2026-12-30  
**Legend:** `VERIFIED` · `PARTIAL` · `NOT FOUND IN REVIEWED SOURCES` · `NOT APPLICABLE` · `UNKNOWN`

> LogBridge column reflects **actual current repository state** (NOT aspirations). Demo-only and planned items are explicitly marked.

| Dimension | Sentry | Datadog | Better Stack | PagerDuty | Upwork | Freelancer.com | LogBridge (Current State) |
|---|---|---|---|---|---|---|---|
| **Core Category** | App Observability & Errors | Full-Stack Observability & SIEM | Uptime, Incidents & OTel | Incident Response & AIOps | Talent Marketplace | Talent Marketplace | Incident Ops, Governance & Expert Collab |
| **Target Customers** | Engineering teams | Mid/Enterprise cloud | Modern DevOps/SaaS | Enterprise IT/SRE/SecOps | SMB–Enterprise hiring | SMB–Corporate sourcing | Engineering, DevOps, SRE, SecOps & specialists |
| **Logs** | `VERIFIED` | `VERIFIED` | `VERIFIED` | `NOT FOUND IN REVIEWED SOURCES` | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (OTLP/webhook ingestion; PG16 CI pending) |
| **Metrics** | `VERIFIED` | `VERIFIED` | `VERIFIED` | `NOT FOUND IN REVIEWED SOURCES` | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (canonical 6 modules) |
| **Traces** | `VERIFIED` | `VERIFIED` | `VERIFIED` | `NOT FOUND IN REVIEWED SOURCES` | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (observability console) |
| **Error / Anomaly Detection** | `VERIFIED` | `VERIFIED` | `VERIFIED` | `VERIFIED` (AIOps grouping) | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (deterministic alert rules) |
| **Incident Management** | `PARTIAL` (issues/routing) | `VERIFIED` | `VERIFIED` | `VERIFIED` | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (single `Incident` SoT; PG16 CI pending) |
| **Root-Cause Investigation** | `VERIFIED` (Seer/traces) | `VERIFIED` | `VERIFIED` | `VERIFIED` (Paige/RCA) | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (correlation ≠ causation heuristics) |
| **SLOs & Reliability** | `NOT FOUND IN REVIEWED SOURCES` | `VERIFIED` | `PARTIAL` (uptime/status) | `NOT FOUND IN REVIEWED SOURCES` | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (`slos` app; PG16 CI pending) |
| **Security & Governance** | `PARTIAL` (SAML/SCIM/HIPAA BAA) | `VERIFIED` (SIEM/CSPM) | `UNKNOWN` | `VERIFIED` (SOC2/ISO27001/RBAC) | `PARTIAL` (Enterprise compliance) | `PARTIAL` (Enterprise NDA/controls) | `PARTIAL` (RBAC, SoD, Tier 1–5; **NO product cert**) |
| **Evidence Management** | `PARTIAL` (breadcrumbs/replays) | `PARTIAL` (logs/audit) | `PARTIAL` (timelines) | `PARTIAL` (audit logs) | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `PARTIAL` (SHA-256 `ControlEvidenceLink` & `EvidenceShare`) |
| **Data Sanitization Gate** | `NOT FOUND IN REVIEWED SOURCES` | `VERIFIED` (Sensitive Data Scanner) | `NOT FOUND IN REVIEWED SOURCES` | `PARTIAL` (Event Orchestration) | `NOT APPLICABLE` | `NOT APPLICABLE` | `PARTIAL` (FIPS 180-4 SHA-256 + edit invalidation) |
| **External Expert Discovery** | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `VERIFIED` | `VERIFIED` | `PARTIAL` (demo/API workspace; no live liquidity) |
| **Specialist Matching** | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `VERIFIED` | `VERIFIED` | `PARTIAL` (workflow prototype / demo) |
| **Controlled Expert Access** | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `NOT FOUND IN REVIEWED SOURCES` | `PARTIAL` (scoped `TechnicalCase` / `EvidenceShare`) |
| **Collaboration Workflows** | `PARTIAL` (Slack/Jira/GitHub) | `VERIFIED` (internal teams) | `VERIFIED` (Slack/Teams) | `VERIFIED` (ChatOps/workflows) | `VERIFIED` (messaging/files) | `VERIFIED` (chat/files) | `PARTIAL` (isolated collab rooms & runbook archive) |
| **Contracts & Payments** | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `VERIFIED` | `VERIFIED` | `NOT FOUND IN REVIEWED SOURCES` *(simulated only; `LIVE_SETTLEMENT_ENABLED=False`)* |
| **Escrow / Milestones** | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `NOT APPLICABLE` | `VERIFIED` (14-day review) | `VERIFIED` (Milestone Payment®) | `PARTIAL` *(contract test only; live disabled)* |
| **Auditability** | `UNKNOWN` | `VERIFIED` | `UNKNOWN` | `VERIFIED` | `PARTIAL` | `PARTIAL` | `PARTIAL` (immutable `AuthorizationAuditLog`; PG16 CI pending) |
| **Integrations** | `VERIFIED` | `VERIFIED` | `VERIFIED` | `VERIFIED` | `PARTIAL` | `VERIFIED` (API) | `PARTIAL` (OTLP/webhook; live infra connectors disabled) |
| **AI-Assisted Features** | `VERIFIED` (Seer) | `VERIFIED` (Bits) | `VERIFIED` (AI RCA) | `VERIFIED` (Paige) | `UNKNOWN` | `UNKNOWN` | `NOT APPLICABLE` *(no autonomous AI executor claimed)* |
| **Deployment Model** | SaaS (+ self-hosted Sentry) | SaaS | SaaS | SaaS | SaaS | SaaS | Modular monolith (Django 5.1 + React/Vite; PG16/Redis) |
| **Pricing Model** | Flat base + metered overages | Modular host/GB/event | Free + `$29–$34/responder` + GB | Per-seat / `$2.8k–$48k+/yr` | `%` fees / custom Enterprise | `3%` client / `10%–15%` talent | **Not yet commercialized** (early assumptions in BMC) |
