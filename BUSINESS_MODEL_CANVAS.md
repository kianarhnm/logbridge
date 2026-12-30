# Business Model Canvas — LogBridge

> **Important Honesty Notice:** LogBridge is currently a **pre-commercial prototype / academic & engineering platform**. All revenue streams, pricing tiers, and unit economics below are **unvalidated hypotheses**, NOT existing revenue.

| Block | Organization Side (Demand) | Specialist Side (Supply) |
|---|---|---|
| **Customer Segments** | Mid-market & enterprise SaaS, fintech, e-commerce, and infrastructure teams using existing monitoring tools (Sentry, Prometheus, Zabbix, Datadog) that need governed incident resolution and external help without exposing raw secrets | Independent DevOps, SRE, Cloud, Database, Network, and Security specialists seeking vetted, scoped, evidence-ready incident engagements |
| **Value Propositions** | Keep existing monitoring stack; turn noisy alerts into governed incidents; human-approved SHA-256 sanitization gate; regulatory traceability (`ISO 27001/27035`, `NIST 800-61r3`, `GDPR`); runbook retention | Clean, redacted technical evidence (`TechnicalCase`); clear scope & acceptance criteria; milestone protection *(planned)*; reputation built on verified resolution reports |
| **Channels** | Direct B2B outreach, technical content & open Security Operations Demo (`/security-demo`), DevOps/SRE communities, academic showcase, partner consultancies | Specialist application portal (`/experts/apply`), technical communities, referrals, curated security/SRE networks |
| **Customer Relationships** | Self-serve Demo Sandbox, guided onboarding wizard, dedicated enterprise governance reviews *(planned)*, immutable auditability | Vetting & credential review, scoped collaboration rooms, structured resolution sign-off & ratings *(planned)* |
| **Revenue Streams *(Hypotheses — Not Active)*** | Tiered SaaS subscription (team / org / enterprise governance, retention & compliance modules); optional managed connector add-ons | Marketplace take-rate on completed specialist engagements *(requires live PSP/escrow integration; `LIVE_SETTLEMENT_ENABLED=False`)* |
| **Key Resources** | Django 5.1 + React/Vite modular monolith, canonical 6-module taxonomy, sanitization engine, policy/regulatory registry, `HyperShop` demo, vetted specialist pool *(to be built)* | Domain expertise, verified credentials, historical runbook quality |
| **Key Activities** | Platform engineering, CI/PG16/security hardening, regulatory source verification, tenant onboarding, specialist vetting, dispute governance | Proposal authoring, root-cause investigation, remediation guidance, resolution report delivery |
| **Key Partnerships** | Observability ecosystems (OpenTelemetry, Sentry, Prometheus, Zabbix), cloud hosting (managed PG16, Redis, Vercel), accredited auditors/law firms *(needed for compliance guidance)*, licensed PSP/escrow provider *(required before live settlement)* | Industry certifications, consulting firms, security collectives |
| **Cost Structure *(Assumptions)*** | Cloud hosting (PostgreSQL 16, Redis, app servers, backups), security audits & pen-testing, engineering & maintenance, legal/compliance review, customer support, payment/escrow processing fees *(when live)* | Time invested in vetting, scoping proposals, and verified delivery |

### Key Assumptions Requiring Market Validation
1. Organizations will pay for a **governance & sanitization layer** atop Sentry/Prometheus/Datadog rather than relying solely on Slack + internal IAM.
2. External specialists are willing to work within **redacted, read-scoped evidence packs** rather than requesting full VPN/SSH access.
3. Compliance-conscious buyers value **honest non-certification tooling** (SoA, evidence expiry, GDPR Art. 33(5)/33/34 separation) enough to adopt before formal third-party accreditation.
