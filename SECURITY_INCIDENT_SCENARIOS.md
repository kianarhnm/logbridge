# Security Incident Scenarios

This document catalogs the executable and demonstration security incident scenarios in LogBridge, linking each scenario directly to source code and verification status.

## 1. Primary Presentation Scenario — `INC-2026-SOC-0412` (HyperShop E-Commerce Cloud)
- **Status:** `Demonstration Only` (deterministic client-side sandbox; zero production DB connection).
- **Source:** `src/data/socDemoScenarioData.ts`, `src/services/socDemoRunnerService.ts`, `/security-demo`, `/org/hypershop/security-ops`.
- **Sequence:** Credential stuffing burst (`EVT-HS-0001`) → API enumeration (`EVT-HS-0002`) → Abnormal DB read scan (`EVT-HS-0003`) → Combined alert (`ALT-HS-091`) → Correlation (non-causal) → Single `Incident` → `TechnicalCase` + sanitized `EvidenceShare` → 7-stage policy check (`MET` / `NOT_MET` / `INSUFFICIENT_DATA` / `UNVERIFIED AFTA`) → Tier 3 recommended & Tier 5 blocked → Independent SoD approval → `dry_run_completed` simulation → Independent verification → Closure → Runbook archive.
- **GDPR Distinction:** Operational DB anomaly does **not** automatically trigger the Art. 33 72-hour clock; returns `INSUFFICIENT_DATA` until DPO confirms whether personal data breach and risk criteria apply.
- **Tests:** `src/tests/stage5hSecurityOpsDemo.test.tsx`.

## 2. Existing Executable Dossier Scenarios (`SC-01`–`SC-10`)
- **Status:** `Implemented & Locally Tested` (isolated browser runner).
- **Source:** `src/data/ecommerceDossierData.ts`, `src/services/scenarioRunnerService.ts`, `/dossier/scenarios`.
- **Coverage:** Secret redaction, approval invalidation on edit, SHA-256 verification, expert ranking, tenant boundary checks, and policy `INSUFFICIENT_DATA` handling.

## 3. Policy & Remediation Governance Edge Scenarios (Backend Pure-Python Verified)
- **Missing evidence on mandatory control:** Returns `INSUFFICIENT_DATA` (never `MET`). Tested in `backend/tests/test_stage5g1_policy_and_outbox.py` & `test_stage5h_regulatory_and_soc.py`.
- **Emergency operator requests Tier 5 destructive action:** Blocked unconditionally (`action_tier_prohibited`, `emergency_override_blocked=True`).
- **Requester tries to self-approve Tier 3/4 action:** Denied (`sod_violation`).
- **Unverified mandatory regulatory source (e.g., AFTA draft):** Blocked fail-closed (`mandatory_regulatory_source_unverified`).
- **Non-PII operational outage submitted to GDPR evaluator:** `art33_5_internal_register_required=False`, `art33_notification_deadline=None`, `art33_supervisory_notification_state="not_applicable"`.
- **Confirmed GDPR breach missing awareness timestamp:** Fails closed (`art33_supervisory_notification_state="insufficient_data"`, `missing_fields` contains `"awareness_at"`).

## 4. Database-Backed Scenarios Pending PostgreSQL 16 CI
Live end-to-end API execution across real PostgreSQL 16 migrations (tenant isolation, concurrent outbox locking, breach record persistence) remains **Blocked locally** until `generate-django-migrations.yml` and `backend-postgres-ci.yml` execute in GitHub Actions.
