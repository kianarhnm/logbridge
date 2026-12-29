# Demo Data and Simulation Boundaries

## 1. Strict Environment Isolation
LogBridge maintains a hard separation between two operational modes:

| Aspect | Demo Sandbox (`SIMULATED LIVE`) | Live Backend API |
|---|---|---|
| Data Store | In-memory / browser `localStorage` synthetic fixtures | PostgreSQL 16 via Django 5.1 DRF API |
| Routes | `/security-demo`, `/dossier`, Demo accounts inside `/org/hypershop/...` | `/org/:liveOrgSlug/...` authenticated via backend JWT |
| Labeling | Explicit `SIMULATED LIVE` / `Demo Sandbox` banner | `Live Backend` indicator |
| Silent Fallback | **Prohibited** — API errors render explicit `401`/`403`/`404`/`500`/`503` error gates | Never silently swaps in synthetic demo records |
| Billing / Invoices | Illustrative demo fixtures only — **not real billing** | Backend usage metrics via `GET /api/v1/organizations/<slug>/usage/` |
| Remediation | Simulated `dry_run_completed` only | Live connectors disabled by default (`dry_run_completed` unless externally configured) |

## 2. Fictional Demo Organization
- **Name:** HyperShop E-Commerce Cloud (`hypershop`, `org-ecom`)
- **All 7 Services, Events (`EVT-HS-0001`..`0014`), Alert (`ALT-HS-091`), Incident (`INC-2026-SOC-0412`), TechnicalCase (`TC-HS-0412`), SHA-256 Digests, and Matched Experts are deterministic synthetic data.**
- Zero real customer emails, passwords, API tokens, or production telemetry exist in the demo dataset.

## 3. Heuristic & Correlation Boundaries
- Event correlation reflects **temporal proximity and service dependency topology**, never proven root causation.
- Priority and operational risk indicators are deterministic **heuristics**, never empirically calibrated breach probabilities.
- Outbox event handling guarantees **at-least-once** delivery (requiring idempotent consumers via `consumer_idempotency_key`), never exactly-once delivery.

## 4. Regulatory & Certification Boundaries
- Demo Policy Center displays realistic traceability shapes alongside explicit `UNVERIFIED` (Iranian AFTA) and `INSUFFICIENT_DATA` (GDPR pending DPO confirmation) states.
- No demo screen claims that LogBridge is certified by ISO, NIST, GDPR authorities, or AFTA.
