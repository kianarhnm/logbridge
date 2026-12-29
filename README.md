# LogBridge

**Multi-Tenant Reliability Operations, Evidence Sanitization & Verified Expert Collaboration Platform**

LogBridge is a full-stack SaaS platform combining unified infrastructure/application observability, incident and reliability governance (L0–L8), privacy-safe log sanitization with SHA-256 integrity digests, and a consent-gated marketplace connecting organizations with verified external specialists. The interface is bilingual (**English** and **Persian / RTL**).

---

## 1. Project Overview

LogBridge operates across **four isolated application environments** defined in `src/app/router.tsx`:

1. **Public Website, Security Demo & E-Commerce Dossier** (`/`, `/security-demo`, `/features`, `/how-it-works`, `/domains`, `/experts`, `/docs`, `/dossier`, `/pricing`, `/login`, `/signup`)
2. **Organization Console** (`/org/:orgSlug/...`) — monitoring, live logs, alerts, observability, incidents, security operations demo (`security-ops`), action items, reliability intelligence, policy engine, compliance & GDPR register, SLO governance, sanitization, expert requests, collaboration, services, dependencies, changes, integrations, teams/RBAC, analytics, billing, and audit logs
3. **Expert Workspace** (`/expert/...`) — profile, skills, employment, credentials, opportunities, proposals, projects, collaboration, messages, resolution reports, reviews, and earnings
4. **Platform Admin Console** (`/admin/...`) — organizations/users, expert verification, marketplace operations, disputes, revenue analytics, audit events, consented support access, platform config, and runtime observability

---

## 2. Business Problem & Target Users

Organizations running distributed services often struggle with two conflicting pressures during critical outages: diagnosing complex incidents rapidly across fragmented tools, and safely sharing diagnostic evidence with external specialists without leaking credentials, tokens, or PII.

**Target Users**:
- **E-Commerce, SaaS, and Enterprise Engineering Teams** needing centralized telemetry, SLO/error-budget tracking, change-impact correlation, and incident governance.
- **Security & Privacy Reviewers** responsible for sanitizing logs and approving evidence packets before any external disclosure.
- **Verified Independent Experts** (SRE, database, security, network, infrastructure, storage specialists) collaborating on bounded, time-scoped cases.
- **Platform Administrators** overseeing expert verification, disputes, audit trails, and runtime health under strict consent-gated tenant access.

---

## 3. Main Value Proposition

- **Single Reliability Lifecycle (L0–L8)**: Live logs, OpenTelemetry ingestion, service dependencies, change-impact analysis, incident recurrence analytics, SLO governance, alert correlation, and three-state policy evaluation (`MET`, `NOT_MET`, `INSUFFICIENT_DATA`).
- **Privacy-First Evidence Exchange**: Client-side deterministic redaction plus pure-TypeScript FIPS 180-4 SHA-256 digesting over sanitized text (`sha256-<64hex>`), paired with a fail-closed publish gate that blocks missing, `draft`, or modified-since-approval artifacts.
- **Strict Access Boundaries**: Multi-tenant isolation, module/service-scoped RBAC, time-bounded external access grants, and explicit customer-consented platform support sessions (`SupportAccessSession`).
- **Interactive Academic & Stakeholder Verification**: A built-in E-Commerce Business Dossier (`/dossier`) containing **7 individually classified competitors** (`direct`, `indirect`, `substitute`) and an executable **Scenario Lab (`SC-01`–`SC-10`)** running real domain logic inside an isolated sandbox.

---

## 4. Architecture

LogBridge is structured as a decoupled **React SPA frontend** and a **Django / DRF modular-monolith backend** backed by **PostgreSQL 16** (authoritative datastore) and **Redis** (prepared for caching, Celery broker, and result backend).

```
┌───────────────────────────────────────────────┐
│  React 19 + TypeScript 7 + Vite 8 SPA (src/)  │
│  Public · Org Console · Expert · Admin        │
│  Demo Sandbox (localStorage) + API Services   │
└──────────────────────┬────────────────────────┘
                       │ HTTPS / REST (JWT + Refresh Cookie)
                       │ Dev proxy: VITE_API_PROXY_TARGET
                       │ Prod origin: VITE_API_BASE_URL
┌──────────────────────▼────────────────────────┐
│  Django 5.1 + DRF Modular Monolith (backend/) │
│  18 Domain Apps · RequestObservabilityMW      │
│  Health: GET /api/health/                     │
└──────────┬───────────────────────┬────────────┘
           │                       │
┌──────────▼──────────┐ ┌──────────▼──────────┐
│   PostgreSQL 16     │ │   Redis / Celery    │
│ (Authoritative DB)  │ │  (Broker / Cache)   │
└─────────────────────┘ └─────────────────────┘
```

---

## 5. Tech Stack

| Layer | Technology (exact versions from repository manifests) |
|---|---|
| Frontend | React `19.0.1`, Vite `8.3.0`, TypeScript `7.0.2`, Tailwind CSS `4.3.3`, React Router DOM `7.18.6`, Zod `4.6.7`, Three.js `0.187.0`, Motion `12.23.24`, Lucide React `0.546.0` |
| Frontend Tooling & Testing | Bun (`bun.lock` authoritative lockfile), Vitest `5.1.1`, `@testing-library/react` `16.3.3`, `jsdom` `31.0.1`, `tsx` `4.21.0` |
| Backend | Python `3.12` (`backend/.python-version`; `requires-python = ">=3.11"`), Django `>=5.1,<5.2`, Django REST Framework `>=3.15,<3.16`, `djangorestframework-simplejwt` `>=5.4,<5.6`, `django-cors-headers` `>=4.4,<5.0`, `drf-spectacular` `>=0.27,<0.29`, `whitenoise` `>=6.8,<7.0`, `opentelemetry-proto` `>=1.25,<2.0`, `protobuf` `>=4.25,<6.0` |
| Data & Infra | PostgreSQL `16` via `psycopg[binary] >=3.2,<3.3`, Redis `>=5.0,<6.0` |
| Backend Testing & Lint | `pytest >=8.3,<9.0`, `pytest-django >=4.9,<5.0`, `ruff >=0.7,<0.10`, Python stdlib `unittest` |
| Hosting Configs | `vercel.json` (SPA rewrite) and `backend/vercel.json` (Django WSGI entrypoint) |

---

## 6. Frontend & Backend Responsibilities

- **Frontend (`src/`)**:
  - Multi-environment routing with lazy-loaded layouts and role guards (`src/components/common/EnvironmentGuards.tsx`).
  - Client-side sanitization engine with SHA-256 digesting (`src/services/sanitizationService.ts`).
  - Three-state policy evaluation engine (`src/services/policyService.ts`).
  - Shared fail-closed workflow guards (`src/services/workflowService.ts`).
  - Isolated Scenario Lab runner (`src/services/scenarioRunnerService.ts`).
  - Typed API client services plus an offline-capable synthetic **Demo Sandbox** persisted in browser `localStorage` (`src/context/PlatformStoreContext.tsx`).
- **Backend (`backend/`)**:
  - Authoritative multi-tenant PostgreSQL schema, JWT auth with HTTP-only refresh cookie boundaries, RBAC catalog synchronization (`sync_rbac_catalog`), and resource-level grants.
  - Telemetry & OTLP ingestion, HMAC-signed CI/CD change webhooks, alert correlation, incident RCA/recurrence analytics, SLO burn-rate governance, and policy evaluation.
  - Request correlation & latency middleware (`RequestObservabilityMiddleware`), public health check (`GET /api/health/`), platform admin observability (`GET /api/v1/platform/observability/`), and access expiration sweeper (`sweep_expired_access`).

---

## 7. Multi-Tenant Architecture

- Organizations are isolated by tenant ID/slug (`Organization`), with memberships defining roles, allowed monitoring modules, and allowed services.
- **Role-based & scope-based gating**: `src/services/rbacService.ts` mirrors backend tenant checks (`canAccessOrganization`, `canAccessModule`, `hasOrgPermission`).
- **Consent-gated admin access**: Platform administrators (`isPlatformAdmin: true`) cannot open tenant consoles unless an active, organization-scoped `SupportAccessSession` exists for that exact organization; even then, permissions are strictly bounded (denied sanitization approval and billing mutations).
- **External collaboration grants**: Time-bounded `CollaborationAccessGrant` records limit verified experts to approved cases and sanitized artifacts; overdue grants/sessions are expired idempotently via `python manage.py sweep_expired_access`.
- **Important note**: Database-level PostgreSQL Row-Level Security (RLS) is not enabled; tenant isolation is enforced in the application/ORM and permission layers.

---

## 8. Modules

### Canonical 6 Monitoring Modules
1. `software` — Application & API errors, latency, and runtime exceptions.
2. `infrastructure` — Compute/server/cluster telemetry (includes hardware metrics).
3. `database` — Query performance, deadlocks, replication lag, and pool saturation.
4. `network` — Edge routing, DNS, TLS, packet loss, and ingress traffic.
5. `security` — Independent security module (IAM, WAF, anomaly/audit events).
6. `storage_backup` — Disk capacity, object storage health, snapshots, and backup verification.

### 18 Backend Django Apps (`backend/apps/`)
`accounts`, `alerts`, `analytics`, `changes`, `collaboration`, `compliance`, `core`, `incidents`, `integrations`, `monitoring`, `organizations`, `platform_admin`, `policies`, `rbac`, `remediation`, `services`, `slos`, `telemetry`.

---

## 9. Repository Structure

```text
.
├── .env.example                       # Frontend env template
├── .github/workflows/
│   ├── backend-postgres-ci.yml        # PostgreSQL 16 backend CI
│   ├── generate-django-migrations.yml # Manual migration generation workflow
│   └── frontend-ci.yml                # Bun frontend CI (typecheck, tests, build)
├── AI_DISCLOSURE.md                   # Academic AI usage disclosure
├── DEMO_DATA_AND_SIMULATION_BOUNDARIES.md
├── FRAMEWORK_ALIGNMENT_MATRIX.md
├── POLICY_ENGINE_EVALUATION_SPEC.md
├── PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md
├── README.md                          # Project documentation (this file)
├── REGULATORY_CONTROL_TRACEABILITY.md
├── RELEASE_HANDOFF.md                 # Historical release snapshot (2026-12-19)
├── SECURITY_INCIDENT_SCENARIOS.md
├── SECURITY_OPERATIONS_DEMO.md
├── bun.lock                           # Authoritative frontend lockfile
├── index.html
├── package.json
├── tsconfig.json
├── vercel.json                        # Frontend SPA Vercel rewrite config
├── vite.config.ts
├── src/
│   ├── app/router.tsx                 # 4-environment route map (incl. /security-demo & /org/:orgSlug/security-ops)
│   ├── components/                    # Shared UI, guards, layout components
│   ├── context/PlatformStoreContext.tsx
│   ├── data/                          # Business dossier, regulatory registry, HyperShop SOC demo
│   ├── demo/seedData.ts               # Synthetic demo organizations & accounts
│   ├── pages/
│   │   ├── public/                    # Landing, Security Demo, docs, auth, BusinessDossierPage
│   │   ├── organization/              # L0–L8 org console, Compliance & Security Operations pages
│   │   ├── expert/                    # Expert workspace pages
│   │   └── admin/                     # Platform admin console pages
│   ├── services/                      # Sanitization, policy, workflow, RBAC, SOC demo runner, APIs
│   ├── tests/                         # Vitest test suite + runTests.ts
│   └── types/                         # Shared TypeScript domain contracts
└── backend/
    ├── .env.example                   # Backend env template
    ├── .python-version                # 3.12
    ├── pyproject.toml                 # Dependencies, Ruff, Pytest, Vercel entrypoint
    ├── vercel.json                    # Django Vercel config
    ├── apps/                          # 18 modular-monolith Django apps
    ├── config/                        # Settings (base/dev/test/prod), urls, wsgi
    ├── docs/DEPLOYMENT_AND_OPERATIONS.md
    ├── requirements/                  # base.txt, dev.txt, prod.txt
    ├── scripts/                       # check_ci_database_target.py, verify_postgres_schema.py
    └── tests/                         # Django pytest + pure-Python unittest suites
```

> **Note on root-level duplicate & legacy files**: Seven older diverging root-level files (`apiConfig.ts`, `collaborationApiService.ts`, `incidentApiService.ts`, `otelApiService.ts`, `base.py`, `prod.py`, `prod.txt`) remain untouched for historical archive continuity and are not imported by active builds. Root `pyproject.toml` is an identical copy of `backend/pyproject.toml` (also kept untouched; backend tooling and Vercel read `backend/pyproject.toml`).

---

## 10. Prerequisites

- **Frontend**: [Bun](https://bun.sh) (matches `bun.lock`) **or** Node.js 20+ with `npm`.
- **Backend**: Python `3.11+` (`3.12` recommended per `backend/.python-version`).
- **Database & Services (full backend runtime)**: PostgreSQL `16` (no SQLite fallback in dev/prod) and Redis (`redis://` or `rediss://`).
- **Optional**: Git and GitHub CLI (`gh`) to trigger remote Actions workflows.

---

## 11. Environment Configuration

Copy the templates and replace placeholder values locally. **Never commit `.env` files or real secrets.**

### Frontend (`.env.example` → `.env`)
| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Backend API origin for decoupled SPA deployments (e.g., `https://api.example.com`). Leave empty when served same-origin or via Vite dev proxy. |
| `VITE_API_PROXY_TARGET` | Local Django dev server URL proxied by `vite.config.ts` (default `http://127.0.0.1:8000`). |
| `VITE_DISABLE_API_PROXY` | Optional (`'true'` to disable Vite's dev-server `/api` proxy in `vite.config.ts`; not set in `.env.example`). |
| `APP_URL` | Hosted application URL (used for self-referential links/callbacks when injected by host). |
| `GEMINI_API_KEY` | Placeholder from template; **not** required for core LogBridge Demo Sandbox or Django API operation. |

### Backend (`backend/.env.example` → `backend/.env`)
| Group | Key Variables |
|---|---|
| Django Core | `DJANGO_SECRET_KEY`, `DJANGO_SETTINGS_MODULE` (`config.settings.dev` / `config.settings.prod`), `DJANGO_DEBUG` |
| Hosts / CORS / CSRF | `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `FRONTEND_APP_URL` |
| JWT & Cookies | `JWT_ACCESS_TOKEN_LIFETIME_MINUTES`, `JWT_REFRESH_TOKEN_LIFETIME_DAYS`, `AUTH_REFRESH_COOKIE_NAME`, `AUTH_REFRESH_COOKIE_SECURE`, `AUTH_REFRESH_COOKIE_SAMESITE`, `EMAIL_VERIFICATION_TOKEN_TTL_SECONDS`, `PASSWORD_RESET_TOKEN_TTL_SECONDS`, `ORGANIZATION_INVITATION_TTL_SECONDS` |
| Email | `DJANGO_EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL` (SMTP vars commented for prod) |
| PostgreSQL | `DATABASE_URL` or `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_SSLMODE` |
| Redis / Celery | `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` |
| Object Storage | `S3_ENDPOINT_URL`, `S3_BUCKET_NAME`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_USE_SSL` |
| Change Webhooks | `CHANGE_WEBHOOK_SIGNING_KEY` (optional; derives via HKDF-SHA256 from `DJANGO_SECRET_KEY` if blank), `CHANGE_WEBHOOK_THROTTLE_RATE` |

---

## 12. PostgreSQL Setup

Install and start PostgreSQL `16`, then create a local database and user matching `backend/.env`:

```sql
CREATE USER logbridge_user WITH PASSWORD 'replace_password';
CREATE DATABASE logbridge_db OWNER logbridge_user;
```

Configure either `DATABASE_URL` or the individual `POSTGRES_*` variables in `backend/.env`. In `config.settings.prod`, SSL defaults to `require` unless overridden via `?sslmode=` or `POSTGRES_SSLMODE`.

---

## 13. Redis Setup

Install and start Redis locally on the default port (`6379`) and match `backend/.env`:

```env
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2
```

In production (`config.settings.prod`), `REDIS_URL` is mandatory (`redis://` or `rediss://`).

---

## 14. Backend Installation

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements/dev.txt
cp .env.example .env   # then set real local DB/secret values
```

> Runtime-only dependencies are also declared in `backend/pyproject.toml` (used by Vercel) and `backend/requirements/prod.txt`.

---

## 15. Backend Startup

From `backend/` (with virtual environment activated and PostgreSQL/Redis running):

```bash
python manage.py check
python manage.py runserver 127.0.0.1:8000
```

Verify runtime readiness:

```bash
curl http://127.0.0.1:8000/api/health/
# Expected: 200 {"status": "ok", "database": "connected"}
```

---

## 16. Frontend Installation

Because `bun.lock` is the authoritative lockfile at the repository root, prefer **Bun**:

```bash
bun install --frozen-lockfile
```

*(If Bun is not installed locally, `npm install` can also install dependencies from `package.json`, though `bun.lock` remains authoritative in CI.)*

---

## 17. Frontend Startup

```bash
bun run dev
# or: npm run dev
```

Vite serves the SPA on `http://localhost:3000` (`vite --port=3000 --host=0.0.0.0`) and proxies `/api` requests to `VITE_API_PROXY_TARGET` (`http://127.0.0.1:8000` by default). The app also runs fully standalone in **Demo Sandbox** mode without a running backend.

---

## 18. Database Migrations & Maintenance Commands

Run from `backend/` after PostgreSQL 16 is reachable:

```bash
# Apply schema migrations and confirm consistency
python manage.py migrate --noinput
python manage.py migrate --check
python manage.py makemigrations --check --dry-run

# Synchronize central RBAC permission catalog after deploys
python manage.py sync_rbac_catalog

# Preview and expire overdue external grants, invitations, and support sessions
python manage.py sweep_expired_access --dry-run
python manage.py sweep_expired_access --limit 500
```

---

## 19. Seed / Demo Data

- **Frontend Demo Sandbox**: Pre-populated synthetic organizations (`HyperShop E-Commerce Cloud`, `DevCraft SaaS Studio`), incidents, logs, policies, SLOs, sanitization artifacts, expert profiles, and audit logs load automatically from `src/demo/seedData.ts` into browser `localStorage`.
- **Scenario Lab Sandbox**: Interactive scenarios execute on cloned snapshots stored under a separate key (`logbridge_v3_dossier_scenario_sandbox`) so demo records are never polluted.
- **Backend Catalogs**: `python manage.py sync_rbac_catalog` populates the authoritative permission catalog in PostgreSQL.

---

## 20. Automated Testing

Each verification layer is distinct — run the command matching what you want to validate:

| Layer | Command | Scope & Latest Verified Status |
|---|---|---|
| TypeScript type check | `bun run lint` (or `npm run lint`) → `tsc --noEmit` | Full frontend static types — **Verified locally: 0 errors** |
| Custom engineering runner | `bun run test` (or `npm test`) → `tsx src/tests/runTests.ts` | 12 domain/engineering checks — **Verified locally: 12 Passed, 0 Failed** |
| Frontend Vitest suite | `bunx vitest run` (or `npx vitest run`) | 34 test files — **Verified locally: 34/34 files, 177/177 tests passed** |
| Frontend production build | `bun run build` (or `npm run build`) → `vite build` | Production SPA bundle — **Verified locally: Build succeeded** |
| Backend bytecode compile | `python3 -m compileall -q backend` | Syntax verification — **Verified locally: 0 errors** |
| Backend pure-Python `unittest` | `PYTHONPATH=backend python3 -m unittest backend.tests.test_escrow_contract backend.tests.test_verify_deployment_config -v` | 8 escrow contract + 7 deployment preflight checks — **Verified locally: 15/15 OK** |
| Backend `pytest` suite (PostgreSQL 16) | `cd backend && TEST_USE_POSTGRES=true pytest -v --tb=short -ra` | 30 pytest files (29 in `backend/tests/` + 1 in `backend/apps/services/tests/test_services.py`), 283 `def test_` functions — **Configured in CI; NOT executed in this sandbox (no PG16/Django/pytest)** |
| Backend Ruff lint | `cd backend && ruff check --output-format=full .` | Rules `E, F, I, UP, B, DJ` (ignore `E501`) — **Configured in CI; NOT executed in this sandbox (no Ruff)** |

> **Important**: `npm test` runs `tsx src/tests/runTests.ts` (12 checks), **not** Vitest. Always run `bunx vitest run` / `npx vitest run` separately for the full 34-file Vitest suite.

### CI Workflows
- **Frontend CI** (`.github/workflows/frontend-ci.yml`): Runs on `push` (`main`, `master`, `develop`), `pull_request` (any target branch matching frontend paths), and `workflow_dispatch` using pinned Bun `1.4.5` (`bun install --frozen-lockfile`, `bun run lint`, `bun run test`, `bunx vitest run`, `bun run build`). **Not yet executed remotely on GitHub.**
- **Backend PostgreSQL CI** (`.github/workflows/backend-postgres-ci.yml`): Preserved untouched. Spins up ephemeral `postgres:16-alpine` containers to verify migrations, schema constraints, focused & full `pytest`, and Ruff.

---

## 21. Scenario Lab Usage

Open `/dossier` (or `/dossier/scenarios`) in the running frontend to inspect and run all **10 executable scenarios (`SC-01`–`SC-10`)**:

1. Click any individual scenario to execute its verification logic on an isolated cloned state snapshot, or click **Run All 10 Scenarios**.
2. Inspect structured pass/fail assertions, executed state transitions, and persisted sandbox results (`logbridge_v3_dossier_scenario_sandbox`).
3. Re-running scenarios is idempotent and produces zero duplicate records in live demo state.
4. Highlights include fail-closed draft/dirty publish blocking (`checkPublishEligibility`), FIPS 180-4 SHA-256 sanitization verification, three-state policy evaluation (`MET`/`NOT_MET`/`INSUFFICIENT_DATA`), and **`SC-10` consent-gated and expiration-enforced platform admin access (`isSupportSessionActive`)**.
5. **Implementation scope note**: `SC-03` and `SC-04` invoke real domain helpers (`rankExpertsForCase`, `checkPublishEligibility`, `evaluateIncidentTransition`), while performing proposal single-winner auto-decline/room creation (`SC-03`) and `changes_requested`/Runbook KB archiving (`SC-04`) inline inside `src/services/scenarioRunnerService.ts` rather than invoking `PlatformStoreContext.acceptExpertProposal` or `PlatformStoreContext.reviewResolutionReport` directly.

---

## 22. User Roles & Permissions

| Role | Environment | Key Scope & Boundaries |
|---|---|---|
| `org_owner` | Organization Console (plus Expert if dual-account) | Full organization governance, modules, services, RBAC, billing, and policies |
| `security_operator` | Organization Console | Scoped strictly to `security` module and assigned services |
| `infra_operator` | Organization Console | Scoped strictly to `infrastructure` module and assigned services |
| `privacy_reviewer` | Organization Console | Reviews and signs off sanitized evidence packets (`org:approve_sanitization`) |
| Verified Independent Expert | Expert Workspace | Views published sanitized requests, submits proposals, collaborates on active granted cases |
| Pending Expert Applicant | Expert Workspace | Limited onboarding state awaiting platform verification |
| Platform Admin (`isPlatformAdmin`) | Platform Admin Console | Verification, disputes, platform audit, observability; **denied tenant org consoles without an active, unexpired consented `SupportAccessSession` for that exact organization** |

---

## 23. Demo Accounts

Demo Sandbox accounts require **no passwords** — select any account using the **1-click account switcher** on `/login` (or inside `/dossier`). Source of truth: `src/demo/seedData.ts`.

| Name | Email | Role / Scope |
|---|---|---|
| Amirhossein Kiani | `amir@hypershop.demo` | `org_owner` (HyperShop & DevCraft) + verified expert (`exp-01`) |
| Sara Rahimi | `sara.sec@hypershop.demo` | `security_operator` (HyperShop, `security` module only) |
| Pouya Farhadi | `pouya.infra@hypershop.demo` | `infra_operator` (HyperShop, `infrastructure` module only) |
| Neda Shams | `neda.privacy@hypershop.demo` | `privacy_reviewer` (HyperShop, sanitization sign-off) |
| Dr. Kasra Nouri | `kasra@expert.demo` | Verified independent expert (`exp-02`, Expert Workspace only) |
| Mina Alavi | `mina.apply@expert.demo` | Pending expert applicant (`exp-04`, Expert Workspace only) |
| Reza Motamedi | `admin@logbridge.demo` | Platform Admin (`isPlatformAdmin: true`; consent-gated tenant access) |

---

## 24. Deployment Configuration

The repository includes dual Vercel configuration files for decoupled hosting (see `backend/docs/DEPLOYMENT_AND_OPERATIONS.md` for full checklists):

- **Frontend SPA (`vercel.json`)**:
  - Rewrites `/(.*)` to `/index.html`.
  - **Required build-time env var**: `VITE_API_BASE_URL` pointing to the deployed backend origin (no trailing slash). Leaving it empty causes `/api/*` requests to hit `index.html`.
- **Backend API (`backend/vercel.json`)**:
  - Set Vercel Root Directory to `backend` (`"framework": "django"`, entrypoint `config.wsgi:application`).
  - `config/settings/prod.py` **fails closed at import time** if any required env var is missing (`DJANGO_SECRET_KEY`, `DATABASE_URL` or `POSTGRES_*`, `REDIS_URL`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`).
  - Prefer subdomains of the same registrable domain (e.g., `app.example.com` and `api.example.com`) with `AUTH_REFRESH_COOKIE_SAMESITE=Lax` so browsers reliably transmit refresh cookies. Set `SameSite=None` + `Secure=true` only across separate registrable domains.
- **Post-deploy steps**: Run `python manage.py migrate --noinput`, `python manage.py sync_rbac_catalog`, verify `GET /api/health/` returns `200`, and schedule `python manage.py sweep_expired_access`.

---

## 25. Security Considerations

- **Sanitization & Integrity**: Pure-TS FIPS 180-4 SHA-256 (`sha256-<64hex>`) hashes **only `sanitizedText`** (UTF-8), never raw secrets. `detectedEntities[].matchedText` is redacted so raw secret characters never leak into diagnostics. UI badges truncate hashes via `formatDigestForDisplay` while keeping full 64-hex digests in state, storage, and audit logs.
- **Fail-Closed Publishing**: `checkPublishEligibility` (`src/services/workflowService.ts`) strictly blocks publishing missing, `draft`, or `dirtySinceApproval` artifacts to experts.
- **Three-State Policy Evaluation**: `evaluateCondition` and `evaluatePolicyEngine` emit `MET`, `NOT_MET`, or `INSUFFICIENT_DATA` so missing telemetry never masquerades as a healthy pass or simulated breach.
- **No Live Settlement**: `LIVE_SETTLEMENT_ENABLED` remains `False`; escrow workflows operate in contract/sandbox simulation mode until a licensed PSP is integrated (`P2-19`).
- **Demo Sandbox Warning**: Client-side `localStorage` persistence is strictly for synthetic demo data and must never store production secrets or real customer logs.
- **Secret Hygiene**: All HMAC signing keys, Django secret keys, database URLs, and SMTP/S3 credentials live strictly in environment variables.

---

## 26. Known Limitations

- **Client-side sandbox vs. live backend**: When run without Django + PostgreSQL 16, the SPA persists synthetic state in browser `localStorage`.
- **No PostgreSQL RLS**: Multi-tenant isolation relies on application/ORM filtering and RBAC permissions rather than database-level row-level security policies.
- **No committed Python lockfile**: `backend/requirements/*.txt` uses bounded version ranges (CI logs `pip-freeze.txt` for auditability).
- **Non-blocking Vite warning**: `vite.config.ts` emits a minor `configLoader: 'native'` warning regarding `__dirname` (deferred).
- **Historical snapshots**: `RELEASE_HANDOFF.md` (`2026-12-19`) and handoff zip/manifest files reflect earlier frozen snapshots and should not be read as live test counts.
- **No regulatory certification claims**: LogBridge supports organizational ISMS and incident governance workflows only; it does **not** claim ISO/IEC 27001 certification, NIST SP 800-61 Rev. 3 certification, or Iranian AFTA compliance. AFTA remains strictly `UNVERIFIED` without official checksummed source documents. See `FRAMEWORK_ALIGNMENT_MATRIX.md`, `REGULATORY_CONTROL_TRACEABILITY.md`, and `PRODUCT_CAPABILITY_AND_EVIDENCE_MATRIX.md`.
- **Stage 5H Security Operations Demo**: `/security-demo` and `/org/:orgSlug/security-ops` run a deterministic, isolated `SIMULATED LIVE` HyperShop scenario with zero production database connection. See `SECURITY_OPERATIONS_DEMO.md`, `SECURITY_INCIDENT_SCENARIOS.md`, and `DEMO_DATA_AND_SIMULATION_BOUNDARIES.md`.
- **AI usage disclosure**: See `AI_DISCLOSURE.md` for tools, review findings, and `[CONFIRM: ...]` items requiring author confirmation before final academic submission.

---

## 27. External Blockers

The following items cannot be completed or independently verified inside this sandbox environment:

| ID / Item | Status | Reason / Required Action |
|---|---|---|
| `P1-16` — Public Deployment Verification | `blocked_external` | Requires external hosting credentials, DNS/domains, managed PostgreSQL 16, Redis, and production env vars. |
| `P2-19` — Live Payment Gateway Verification | `blocked_external` | Requires licensed escrow/PSP merchant credentials, server-side webhook signing secret, and compliance sign-off. |
| PostgreSQL 16 / Redis / Django / `pytest` / Ruff Execution | `blocked_external` | Sandbox lacks `.git`, `gh` CLI, PostgreSQL 16, Redis, Docker, Django, `pytest`, and Ruff. Execute `.github/workflows/backend-postgres-ci.yml` on GitHub Actions. |
| Remote Frontend CI Verification | `blocked_external` | `.github/workflows/frontend-ci.yml` was added locally; push to GitHub to run remotely and capture status badges/logs. |
| External Rubric & Prior CI Run Citation | `blocked_external` | The external course rubric URL and prior external GitHub commit/run references (e.g., Run #21 / `eb3c59a`) cannot be fetched or verified from this sandbox and require human confirmation. |
