# Project Overview — LogBridge

**LogBridge** is a two-sided B2B enterprise IT operations, security governance, and privacy-controlled expert collaboration platform designed to **complement existing monitoring tools** (such as Sentry, Zabbix, Prometheus, and OpenTelemetry) rather than replace them.

## Core Problem
Organizations face fragmented alerts, slow incident handoffs, and severe privacy risk when sharing raw production logs/telemetry with external specialists—while struggling to retain approved fixes as institutional knowledge.

## Solution & Four Pillars
1. **Monitor & Collect:** Canonical 6-module telemetry taxonomy (`software`, `infrastructure`, `database`, `network`, `security`, `storage_backup`).
2. **Analyze & Manage:** Single `Incident` source of truth, correlation (distinct from causation), dependency impact, changes, SLOs, and reliability intelligence.
3. **Protect & Collaborate:** Multi-tenant RBAC, deterministic secret sanitization gate (FIPS 180-4 SHA-256 + edit invalidation), immutable `EvidenceShare`, SoD enforcement, and 9-stage regulatory traceability.
4. **Connect & Resolve:** Controlled remediation governance (Tiers 1–5, dry-run default), specialist collaboration, independent verification, and runbook archiving.

## Technical Stack
- **Backend:** Django 5.1, Django REST Framework, PostgreSQL 16, Redis (18 Django apps in modular monolith).
- **Frontend:** React 19, TypeScript 7, Vite 8, Tailwind CSS v4, Vitest 5, Bun 1.4.5.
- **Public Frontend Deployment:** `https://logbridge-six.vercel.app` (HTTP/2 200 verified `2026-12-30`).

## Current Maturity Snapshot (Stage 5K)
- **Overall Production Release Status:** **`BLOCKED`** *(NOT Release Ready)* — pending external Django 5.1 `compliance`/`remediation` initial migrations, PostgreSQL 16 `pytest` CI, Ruff CLI, and Vercel backend environment verification.
- **Frontend & Local Pure-Python Verification:** Passing cleanly with `0` `bun audit` advisories.
- **Compliance Claim Boundary:** LogBridge is **NOT** certified under ISO/IEC 27001, NIST, GDPR, or Iranian AFTA.
- **Navigation:** Start with [`STAGE5K_PROJECT_DOSSIER_INDEX.md`](./STAGE5K_PROJECT_DOSSIER_INDEX.md) to browse every document in the dossier.
