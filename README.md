# LogBridge — Secure IT Operations & Expert Collaboration Platform

LogBridge is a specialized, privacy-preserving IT operations and expert collaboration platform built for organizations that need rigorous operational monitoring, automated incident policy evaluation, and secure escalation to external technical specialists.

---

## 1. Project Overview & Problem Statement

Modern enterprise IT systems span multi-cloud environments, distributed microservices, databases, networking equipment, physical servers, and edge hardware. When critical incidents occur:
- **Internal telemetry can overwhelm operations teams**, leading to alert fatigue and delayed mean-time-to-resolution (MTTR).
- **Internal teams often lack niche domain expertise** for complex, deep-layer issues (e.g., PostgreSQL query planner regression, hardware microcode anomalies, kernel race conditions).
- **Escalating to external specialists poses massive data security and compliance risks**: raw logs and diagnostics frequently contain database credentials, JWT auth tokens, private API keys, customer PII, and internal RFC-1918 network topologies.

**LogBridge bridges this gap** by combining:
1. An **Organization Operations Console** (inspired by Sentry and Zabbix) for domain-specific telemetry and deterministic policy enforcement.
2. An **Automated Privacy & Data Sanitization Engine** that strips credentials and PII before sharing technical evidence with outside consultants.
3. An **Expert Marketplace** offering transparent matching algorithms, milestone-based proposals, and isolated collaboration rooms.

---

## 2. Technical Stack

- **Frontend Core**: React 19, TypeScript 5.8+, Vite 8
- **Styling**: Tailwind CSS v4 (with semantic CSS custom properties and light/dark theme tokens)
- **Visuals & 3D**: Three.js, Lucide React, Motion
- **Persistence**: Modular `storageService` with versioned localStorage (`logbridge_v3_*`), fallback migrations, and corrupted JSON recovery (Demo Sandbox only); Live Backend mode stores JWT access tokens in React memory only with `HttpOnly` refresh cookies.
- **Engines & Services**:
  - `sanitizationService.ts`: 9+ heuristic regex patterns detecting sensitive tokens, connection URIs, private IPs, credentials, and customer IDs.
  - `policyService.ts`: Deterministic evaluation engine with threshold breach calculation, alert storm suppression, and execution audit history.
  - `expertService.ts`: 4-factor explainable recommendation scoring (Domain 40%, Skills 30%, Rating 15%, Availability 15%).
  - `storageService.ts`: Tenant-scoped state persistence and safe reset utilities.

---

## 3. Supported Technical Domains

1. **Application & Software**: Frontend, Backend, API latency, 5xx error rates, unhandled exceptions, and service health.
2. **Infrastructure & Runtime**: Linux hosts, containers, processes, CPU/Memory load, systemd services, and disk partitions.
3. **Database & Storage**: Connection pool saturation, query wait times, disk I/O, cache hit ratios, and storage volume capacity.
4. **Network & Connectivity**: Packet loss, interface bandwidth, DNS resolution times, TLS certificate expiration, and firewall drops.
5. **Hardware & Sensors**: CPU die temperatures, fan RPMs, power supply voltages, and SMART drive status.
6. **Security & Compliance**: Failed authentication spikes, privilege escalation alerts, CVE vulnerabilities, and suspicious port scans.

---

## 4. User Roles & Access Control Matrix (RBAC)

The platform supports 10 canonical roles persisted safely across browser refreshes:

| Role Identifier | Role Name | Authorized Telemetry Scope |
|---|---|---|
| `org_admin` | Organization Administrator | Full access across all 6 telemetry domains, policies, and expert sharing approvals |
| `it_operator` | IT Operations Lead | Assigned organization domains and general incident dispatching |
| `software_operator` | Software Operator | Application and Software domain (Frontend, Backend, APIs, microservices) |
| `infra_operator` | Infrastructure Operator | Infrastructure and Runtime domain (Linux servers, containers, VM metrics) |
| `database_operator` | Database Operator | Database and Storage domain (DB metrics, storage disks, connection pools) |
| `network_operator` | Network Operator | Network and Connectivity domain (Firewall, DNS, packet loss, interfaces) |
| `hardware_operator` | Hardware Operator | Hardware and Sensors domain (Physical chassis, fans, temperatures, PSU) |
| `security_operator` | Security Operator | Security domain (Auth failures, firewall rules, vulnerability compliance) |
| `expert` | Technical Specialist | Sandboxed to the Expert Marketplace; views **only** sanitized, approved cases |
| `platform_admin` | Platform Administrator | Global platform governance and system-wide monitoring metrics |

> **Security Notice**: LogBridge supports two strictly separated modes:
> - **Live Backend Mode** (`backend/`): Authentication (`JWT` access token in memory + `HttpOnly` refresh cookie + CSRF protection), organization membership, RBAC permissions, resource grants, and tenant isolation are enforced server-side in Django/DRF against PostgreSQL 16 (see `backend/apps/`). **Note**: Database-level PostgreSQL Row-Level Security (RLS) is **not** currently implemented; tenant isolation is enforced in the backend service/queryset layer alongside scoped unique constraints and composite checks.
> - **Demo Sandbox Mode**: Uses browser `localStorage` (`logbridge_v3_*`) with client-side context validation solely for interactive demonstrations and offline previews. Screens displaying simulated/local records show an explicit `DemoNotice` banner.

---

## 5. Multi-Tenant Organization Isolation

LogBridge supports multi-organization tenancies in both Live Backend mode (PostgreSQL-scoped organization slugs) and Demo Sandbox mode (`hypershop` and secondary demo tenants).
- The active organization is selected via the workspace switcher and persisted in client state/URL (`/org/:orgSlug/...`).
- Incidents, alerts, live logs, policies, and expert escalations are partitioned strictly by organization scope (`organizationId` in Demo mode; server-side membership & RBAC enforcement in Live Backend mode).
- Newly generated incidents and expert requests automatically inherit the active tenant's context.

---

## 6. Verification & Automated Testing

LogBridge includes an automated test runner validating 15 critical engineering checkpoints:

```bash
# Run the automated test suite
npm test
```

### Verified Checkpoints:
1. **Checkpoint 1 & 1b**: All 10 canonical roles validated in `VALID_ROLES`; invalid roles fall back safely.
2. **Checkpoint 2**: Incidents are strictly isolated by `organizationId`.
3. **Checkpoint 3**: Alerts are partitioned per tenant organization.
4. **Checkpoint 4**: Expert Requests preserve tenant isolation with explicit `organizationId`.
5. **Checkpoint 6**: New records explicitly inherit the active `organizationId`.
6. **Checkpoint 7**: Disabled policy guardrail prevents action triggering even when thresholds are breached.
7. **Checkpoint 8**: Enabled policies deterministically evaluate metrics and generate alerts.
8. **Checkpoint 9**: Alert storm suppression suppresses duplicate alerts when unacknowledged alerts are active.
9. **Checkpoint 10**: Critical policy breaches generate both an `AlertNotification` and an `Incident` ticket.
10. **Checkpoint 11**: JWT tokens are masked with safe placeholders (`[REDACTED_JWT_TOKEN]`).
11. **Checkpoint 12**: Database connection URIs and passwords are redacted (`[REDACTED_DB_CONNECTION]`).
12. **Checkpoint 13**: Internal RFC-1918 private IPs (`10.x`, `192.168.x`, `172.16.x`) are masked.
13. **Checkpoint 14**: Original evidence strings are non-destructively preserved with structured entity audit trails.
14. **Checkpoint 15**: Expert matching deterministically computes 4-factor scores with human-readable rationale.

---

## 7. Development & Build Commands

```bash
# Install dependencies
npm install

# Start local development server (port 3000)
npm run dev

# Run TypeScript typecheck / linter
npm run lint

# Run the full frontend Vitest suite (26 test files)
npx vitest run

# Build production bundle
npm run build
```

### Backend Verification (PostgreSQL 16 & CI)
The Django/DRF backend lives under `backend/` (Python `>=3.11`, CI pinned to `3.12` via `backend/.python-version`, dependencies in `backend/requirements/dev.txt` and `backend/pyproject.toml`, `pytest` and `ruff` configured in `backend/pyproject.toml`). Automated PostgreSQL 16 verification runs via `.github/workflows/backend-postgres-ci.yml` (`Backend PostgreSQL CI`) using disposable runner-local databases guarded by `backend/scripts/check_ci_database_target.py`. Health and OpenAPI endpoints are exposed at `GET /api/health/`, `GET /api/schema/`, `GET /api/docs/`, and `GET /api/redoc/`. See [`backend/docs/DEPLOYMENT_AND_OPERATIONS.md`](backend/docs/DEPLOYMENT_AND_OPERATIONS.md) for required environment variables, maintenance commands, backup/rollback procedures, and CI stages.

---

## 8. Implementation Status & Production Requirements

### Implemented vs. Simulated Features:
- **Implemented — Live Backend & Full-Stack (`backend/` + `src/`)**:
  - 15 Django/DRF modular-monolith apps targeting PostgreSQL 16 (`accounts`, `organizations`, `rbac`, `services`, `monitoring`, `telemetry`, `integrations`, `alerts`, `incidents`, `collaboration`, `analytics`, `slos`, `changes`, `platform_admin`, `core`).
  - JWT authentication with `HttpOnly` refresh-cookie rotation, CSRF protection, email verification/password reset token flows, server-side RBAC, organization memberships, resource grants, and audit logging.
  - **Live Logs & Real-Time Telemetry Foundation (L0)** (`backend/apps/telemetry`, `/org/:orgSlug/logs`), **Alerts & Suppression** (`backend/apps/alerts`), **Incidents & Correlation/RCA** (`backend/apps/incidents`), **SLOs** (`backend/apps/slos`), **Dependencies** (`backend/apps/services`), **Change Impact Analysis & HMAC Webhooks** (`backend/apps/changes`), **OTLP Ingestion** (`backend/apps/integrations`), **Analytics** (`backend/apps/analytics`), **Expert Collaboration & Marketplace** (`backend/apps/collaboration`), and **Platform Admin Observability/Governance** (`backend/apps/platform_admin`).
  - Bilingual localization (Persian/English) with RTL/LTR layout transitions, Light/Dark semantic theme engine, and Three.js WebGL hero visualization.
  - Deterministic client-side policy preview, multi-pattern heuristic sanitization engine, and 4-factor expert matching score calculator.
  - University of Yazd 4-phase e-commerce project dossier (`/dossier`, `69/71` verified after GitHub Actions Run #19; remaining 2 items are external blockers `P1-16` and `P2-19`).
  - Provider-agnostic escrow settlement & HMAC-SHA256 webhook verification contract (`backend/apps/collaboration/escrow_contract.py` + `backend/tests/test_escrow_contract.py`, `LIVE_SETTLEMENT_ENABLED = False`) and deployment preflight validator (`backend/scripts/verify_deployment_config.py`).
- **Hybrid / Demo Sandbox**:
  - Browser Demo Sandbox mode provides simulated continuous log/metric previews and local `localStorage` state for offline walkthroughs, explicitly labeled via `DemoNotice` banners and `DataModeToggle`.
  - Financial billing/escrow UI (`OrgBillingPage`, `AdminRevenueAnalyticsPage`, `ExpertEarningsPage`) and external outbound notification delivery (Slack/PagerDuty/SMS) remain **simulated** until live merchant/provider credentials are configured.

### Outstanding / Future Production Hardening:
1. **PostgreSQL 16 CI Verification (`P4-17`)**: Passed in GitHub Actions Run #19 at commit `3f10efd3e05a949400dccec5d4bf9abfef9d23ae` (migrations, schema, full pytest, and Ruff).
2. **Database-Level Row-Level Security (RLS)**: Not yet implemented; add PostgreSQL RLS policies if defense-in-depth beyond Django queryset/RBAC enforcement is required.
3. **Public Deployment & Live Integrations**: Hosting credentials/domain setup (including Vercel Root Directory = `backend`, required runtime/build env vars, and `VITE_API_BASE_URL` for decoupled SPA hosting), live escrow payment provider credentials, and outbound async notification workers (Celery/Redis) remain external milestones.
4. **Telemetry Scale-Out**: Optional ClickHouse/OpenSearch archival pipeline and ephemeral diagnostic enclaves for high-volume production deployments.
