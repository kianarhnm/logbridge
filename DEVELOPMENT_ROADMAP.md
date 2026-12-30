# Development Roadmap — LogBridge

> **No Fabricated Commitments:** Time horizons represent **prioritized engineering sequences**, not guaranteed delivery dates.

---

## Horizon 1: Next 3 Months (Release Unblocking & Stabilization)
**Mandatory Release Blockers (P0)**
1. **Git & Branch Reconciliation:** Commit and push Stage 5H–5K deltas to a feature branch and open a draft PR on `kianarhnm/logbridge`.
2. **Django 5.1 Migrations (`compliance`, `remediation`):** Dispatch `.github/workflows/generate-django-migrations.yml` against disposable fresh and upgrade PostgreSQL 16 DBs; review every generated file (zero `--fake`, additive `DROP NOT NULL` for GDPR fields).
3. **Full Backend CI Green:** Pass `.github/workflows/backend-postgres-ci.yml` (PostgreSQL 16 schema, migrations, full `pytest`, Ruff CLI).
4. **Frontend CI Green:** Pass `.github/workflows/frontend-ci.yml` (`bun audit`, `tsc --noEmit`, full Vitest, `npm test`, `vite build`).
5. **Vercel Backend Verification:** Confirm the 6 mandatory fail-closed environment variables on the single canonical `backend` Vercel project and verify live `/api/health/` returns `200` against PostgreSQL 16.
6. **Live Browser Visual QA:** Capture rendered desktop (`1440px`) and mobile (`390px`) screenshots via Playwright/Chromium across public and authenticated routes to verify Stage 5K visual & WCAG 2.2 AA polish.

**High-Priority Hardening (P1)**
- Security regression tests covering multi-tenant isolation, SoD self-approval rejection, and Tier 5 hard block under real PostgreSQL 16 concurrency.
- Expand keyboard/screen-reader audit to remaining secondary org/expert/admin pages.

---

## Horizon 2: Next 6 Months (Operational Integration & Regulatory Evidence)
**High-Priority Product Expansion**
1. **Real Read-Only Monitoring Integrations:** Productionize Sentry, Prometheus, Zabbix, and OpenTelemetry webhook/polling connectors with signed payloads and rate limiting.
2. **On-Call & Notification Channels:** Integrate outbound Slack, Microsoft Teams, email, and webhook alerting (before attempting native telephony).
3. **Dedicated `OutboxEvent` Table (if scale requires):** Evaluate migrating from the `IncidentTimelineEvent` adapter to a dedicated transactional outbox table with dead-letter monitoring.
4. **Controlled Pilot Integrations:** Carefully scoped, opt-in live remediation connectors for 1–2 customer-approved targets (never enabled by default; retain Tier 5 block & SoD).
5. **Regulatory Evidence & Official AFTA Workflow:** Ingest official checksummed source PDFs from `afta.gov.ir` with independent verifier sign-off *only once legitimately obtained*; continue keeping unverified rules blocked.
6. **UX Consolidation:** Unify remaining page headers, tables, empty/error states, and RTL/LTR edge cases across Expert and Admin workspaces.

---

## Horizon 3: Long-Term Strategic Direction
**Commercial & Marketplace Validation**
1. **Customer Discovery Pilots:** Validate willingness-to-pay for governance/sanitization layer with 3–5 design-partner engineering teams.
2. **Licensed Payment & Escrow Integration:** Integrate regulated PSP/escrow rail with full legal/KYC/tax review before enabling `LIVE_SETTLEMENT_ENABLED`.
3. **Specialist Vetting & Liquidity:** Build domain verification rubrics, dispute resolution ops, and curated specialist supply across the 6 canonical modules.
4. **Third-Party Security Assurance:** Conduct independent penetration testing and evaluate readiness for formal SOC 2 Type II / ISO/IEC 27001 audit *(never claimed before accredited completion)*.
5. **Experimental Features (Low Priority):** Evaluated AI-assisted triage summaries strictly advisory-only (never autonomous action execution).
