# LogBridge — Stage 5P Migration Inventory & Dependency Graph

**Audit Timestamp (UTC):** `2026-12-30T12:19:25Z`–`2026-12-30T12:20:00Z`
**GitHub `main` HEAD:** `68a3988bba` (`docs: add stage 5o backend migration and ci audit reports`)
**Last Backend-Affecting Commit:** `4aab9acf01` (`Backend PostgreSQL CI #34`, run `52738145944`)
**Status:** `BLOCKED` (full AST inventory & dependency graph verified statically; Django 5.1 `makemigrations` execution requires external environment)

---

## 1. Scope

Complete AST-level inventory of all 18 directories under `backend/apps/` covering **91 concrete Django models**, abstract/proxy/unmanaged checks, unmigrated model classes, unmigrated added fields on existing models, ForeignKey/ManyToMany dependencies, constraints, indexes, and cycle detection.

## 2. Exact App-by-App Inventory (All 91 Concrete Models)

| App Label | Concrete Models | Existing Migrations | Latest Migration | Unmigrated Concrete Models | Unmigrated Added Fields on Existing Models |
| --- | ---: | ---: | --- | ---: | --- |
| `accounts` | 1 | 1 | `0001_initial.py` | 0 | 0 |
| `alerts` | 8 | 4 | `0004_l7_alert_intelligence.py` | 0 | 0 |
| `analytics` | 0 | 0 | *(no `models.py`)* | 0 | 0 |
| `changes` | 5 | 2 | `0002_phase4_8_change_ingestion.py` | 0 | 0 |
| **`collaboration`** | 10 | 4 | `0004_expert_matching_and_qualifications.py` | **1** (`TechnicalCase`) | 0 |
| **`compliance`** | 9 | 0 | **`NONE`** | **9** (all models) | N/A |
| `core` | 0 | 0 | *(abstract `UUIDTimestampedModel` only)* | 0 | 0 |
| **`incidents`** | 13 | 6 | `0006_l5_reliability_recurrence.py` | **2** (`IncidentEscalationHistory`, `IncidentAssetLink`) | **22 fields on `Incident`** |
| `integrations` | 4 | 2 | `0002_serviceintegration_archived.py` | 0 | 0 |
| `monitoring` | 2 | 1 | `0001_initial.py` | 0 | 0 |
| `organizations` | 6 | 1 | `0001_initial.py` | 0 | 0 |
| `platform_admin` | 1 | 1 | `0001_initial.py` | 0 | 0 |
| **`policies`** | 5 | 1 | `0001_initial.py` | **1** (`PolicyException`) | **8 fields on `OperationalPolicy`** |
| `rbac` | 8 | 2 | `0002_alter_audit_log_nullable_org.py` | 0 | 0 |
| **`remediation`** | 2 | 0 | **`NONE`** | **2** (all models) | N/A |
| **`services`** | 6 | 2 | `0002_service_dependency_mapping_and_history.py` | **2** (`Asset`, `AssetRelationship`) | 0 |
| `slos` | 5 | 3 | `0003_l6_slo_governance_policies.py` | 0 | 0 |
| `telemetry` | 6 | 3 | `0003_logevent_live_logs_indexes.py` | 0 | 0 |
| **Total** | **91** | **37** | — | **17** | **30** |

*(Static field scan also confirmed `PolicyDomain` and `PolicyEnforcementMode` in `policies/models.py` are `models.TextChoices`, not database tables. Field-level comparison checks whether each field name appears in that app's migration files — Django 5.1 `makemigrations --check --dry-run` remains authoritative for alterations/choices/indexes/constraints.)*

## 3. Dependency Graph & Cycle Check for All 17 Unmigrated Models

- **Upstream prerequisite layer:** `accounts.User` (`AUTH_USER_MODEL`), `organizations.Organization`, `services.Service` / `services.Environment`, **`services.Asset`** (new), `incidents.Incident`, `policies.OperationalPolicy` / `policies.PolicyEvaluation`.
- **Cross-app ForeignKey / M2M edges (all `on_delete=PROTECT`):**
  - `services.Asset` (`services_asset`) → `organizations.Organization`, `services.Service`, `services.Environment`, `accounts.User` (×2). Constraints: `chk_asset_canonical_module`, `chk_asset_data_classification`. Indexes: `idx_asset_org_type_st`, `idx_asset_org_class`, `idx_asset_org_mod`.
  - `services.AssetRelationship` (`services_asset_relationship`) → `organizations.Organization`, `services.Asset` (×2). Constraints: `chk_asset_rel_no_self_loop`, `uq_asset_rel_unique_edge`.
  - `incidents.IncidentAssetLink` (`incidents_asset_link`) → `organizations.Organization`, `incidents.Incident`, **`services.Asset`**. Constraint: `uq_inc_asset_unique`.
  - `incidents.IncidentEscalationHistory` (`incidents_escalation_history`) → `organizations.Organization`, `incidents.Incident`, `accounts.User`. Index: `idx_inc_esc_org_inc_ts`.
  - `collaboration.TechnicalCase` (`collaboration_technical_case`) → `organizations.Organization`, `incidents.Incident`, `collaboration.Skill` (M2M), `collaboration.EvidenceShare`, `accounts.User` (×2). Constraint: `chk_tech_case_valid_status`. Indexes: `idx_tech_case_org_st_ts`, `idx_tech_case_org_inc`.
  - `policies.PolicyException` (`policies_exception`) → `organizations.Organization`, `policies.OperationalPolicy`, `accounts.User` (×2). Index: `idx_pol_exc_org_st_exp`.
  - `compliance` (9 models): `ComplianceFramework`, `RegulatorySource` (`idx_reg_src_org_st`), `Control` (`uq_compliance_fw_control`), `OrganizationControlApplicability` (`uq_soa_org_control`), `RiskAssessment` (FK → **`services.Asset`**, `chk_risk_likelihood_1_5`, `chk_risk_impact_1_5`), `RiskTreatmentPlan` (M2M → `compliance.Control`), `ControlEvidenceLink`, `ControlReviewRecord`, `PersonalDataBreachRecord` (FK → `incidents.Incident`).
  - `remediation` (2 models): `RemediationActionDefinition` (`uq_remediation_org_code`, `chk_remediation_tier_1_5`), `RemediationExecution` (FK → `incidents.Incident`, `remediation.RemediationActionDefinition`, **`services.Asset`**, `policies.PolicyEvaluation`, `accounts.User` ×2; `uq_remediation_exec_idemp`).
- **Cycle analysis:**
  - App-level DFS detected **1 cycle**: `alerts -> incidents -> alerts`.
  - **Confirmed benign / already resolved** in existing split migration history: `alerts/0001_initial.py` has **no** dependency on `incidents`; `incidents/0001_initial.py` depends on `alerts/0001_initial.py`; `alerts/0004_l7_alert_intelligence.py` depends on `incidents/0001_initial.py`.
  - **Zero new cycles** introduced by `compliance`, `remediation`, `services`, `incidents`, `collaboration`, or `policies`.

## 4. Exact Commands Executed

- Custom Python `ast` model/relationship/constraint/index/field-drift/DFS cycle scanner across `backend/apps/*/models.py` and `backend/apps/*/migrations/0*.py`.

## 5. Limitations & Remaining Blockers

- Static AST inspection cannot detect every `AlterField`, `choices` diff, `help_text`, or `Index` rename; Django 5.1 `makemigrations --check --dry-run` must run externally to capture the complete delta.
- All 17 unmigrated models and 30 unmigrated added fields remain unmigrated until generated in Django 5.1.
