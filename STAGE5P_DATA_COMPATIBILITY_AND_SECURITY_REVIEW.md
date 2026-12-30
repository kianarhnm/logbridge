# LogBridge — Stage 5P Data Compatibility & Security Review

**Audit Timestamp (UTC):** `2026-12-30T12:19:58Z`
**Status:** **`VERIFIED_WITH_LIMITATIONS`** (all 30 unmigrated added fields and all 17 unmigrated models audited statically for additive DDL, nullability, tenant isolation, SoD, and immutability; runtime PostgreSQL 16 verification pending)

---

## 1. Scope

Pre-generation data-compatibility and security invariant review across all 6 apps with unmigrated schema changes (`compliance`, `remediation`, `services`, `incidents`, `collaboration`, `policies`).

## 2. Additive Field Compatibility Audit (All 30 Added Fields Safe)

- **`incidents.Incident` (22 unmigrated fields):** **ALL 22 marked `SAFE`** — every field uses either `null=True, blank=True` (`likelihood_score`, `risk_score`, `closure_verified_at`, `breach_awareness_at`, `statutory_deadline_at`) or an explicit safe non-affirmative `default` (`Category.OPERATIONAL`, `SOCTier.UNASSIGNED`, `BreachAssessmentStatus`, `list`, `''`). Zero historical rows require destructive backfills or one-off prompts.
- **`policies.OperationalPolicy` (8 unmigrated fields):** **ALL 8 marked `SAFE`** — `is_mandatory` defaults to `False`, **`source_verified` defaults to `False`** (preventing unverified regulatory sources from activating controls), `effective_from` & `expires_at` are `null=True, blank=True`, `default_action_tier` defaults to `1`.

## 3. GDPR Tri-State & Regulatory Safety (`compliance`)

- `PersonalDataBreachRecord` uses **nullable tri-state booleans**: `is_personal_data_breach`, `gdpr_scope_applies`, `risk_to_rights_and_freedoms`, and `high_risk_to_individuals` all declare `null=True, blank=True, default=None`.
- Unknown (`None`) is preserved strictly as unassessed/insufficient evidence — **never coerced to `False` or `True`**.
- `RegulatorySource.verification_status` defaults to `unverified`; `Control.clean()` blocks activating controls tied to unverified sources; Iranian AFTA remains strictly `UNVERIFIED`.

## 4. Security, Tenant Isolation, SoD & Immutability

- **All cross-app ForeignKeys use `on_delete=PROTECT`** (zero accidental cascade deletes of audit, incident, compliance, or remediation history).
- **Hard-delete guards preserved:** `RegulatorySource.delete()` and `RemediationExecution.delete()` raise `ValidationError`.
- **Separation of duties preserved:** `RemediationExecution.clean()` forbids `approved_by_id == requested_by_id` and forbids `EXECUTED_LIVE` when `is_dry_run=True`.
- **Tier 5 hard block preserved:** `RemediationActionDefinition.clean()` forbids enabling `action_tier == 5` and forbids `dry_run_simulator` running as a live connector.
- **Tenant isolation preserved:** Every org-owned model carries a non-null `organization` FK (`on_delete=PROTECT`) plus cross-tenant `clean()` checks.
- **Six canonical modules enforced at DB level:** `chk_asset_canonical_module` and `chk_incident_canonical_mod`.

## 5. Exact Commands Executed

- Python `ast` field nullability/default scanner on `incidents.Incident` (22 fields) and `policies.OperationalPolicy` (8 fields).
- AST ForeignKey `on_delete` and constraint audit across all 17 unmigrated concrete models.

## 6. Limitations & Remaining Blockers

- Upgrade-path DDL lock/performance behavior and historical row verification must still run in PostgreSQL 16 (via `generate-django-migrations.yml`'s `logbridge_mig_upgrade` job).
