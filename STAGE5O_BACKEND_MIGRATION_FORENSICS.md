# LogBridge — Stage 5O Backend Migration Forensics Report

**Audit Timestamp (UTC):** `2026-12-30T12:13:22Z`–`2026-12-30T12:14:21Z`
**GitHub `main` HEAD:** `424304df41b5fc2977805f61dc2560c883e3de33`
**Last Backend-Affecting Commit:** `4aab9acf01` (`2026-12-30T11:13:20Z`)
**Status Summary:**
- `compliance` initial migration: **`BLOCKED`**
- `remediation` initial migration: **`BLOCKED`**
- Clean database migration: **`BLOCKED`**
- Migration consistency: **`FAILED`** (`Backend PostgreSQL CI #34`, step 9)

---

## 1. Scope

Complete static and dependency forensics of `backend/apps/compliance/`, `backend/apps/remediation/`, and all sibling Django apps under `backend/apps/` to determine the exact scope and root cause of migration drift blocking `Backend PostgreSQL CI #34`.

## 2. Exact Evidence & Critical Discovery (17 Unmigrated Concrete Models Across 6 Apps)

Static model-vs-migration inspection revealed that **missing migrations extend beyond `compliance` and `remediation`**: **17 concrete `UUIDTimestampedModel` models across 6 apps** currently have no migration definitions (`in_migrations=False`).

| Django App | Migration State | Unmigrated Concrete Models (`UUIDTimestampedModel`) | Cross-App FK Risk |
| --- | --- | --- | --- |
| **`compliance`** | Missing `0001_initial.py` (`__init__.py` only) | **9 models:** `ComplianceFramework`, `RegulatorySource`, `Control`, `OrganizationControlApplicability`, `RiskAssessment`, `RiskTreatmentPlan` (+ M2M `linked_controls`), `ControlEvidenceLink`, `ControlReviewRecord`, `PersonalDataBreachRecord` (GDPR tri-state nullable booleans) | FKs to `organizations.Organization`, `accounts.User` (`AUTH_USER_MODEL`), `services.Asset`, `incidents.Incident` |
| **`remediation`** | Missing `0001_initial.py` (`__init__.py` only) | **2 models:** `RemediationActionDefinition`, `RemediationExecution` | FKs to `organizations.Organization`, `incidents.Incident`, `services.Asset`, `policies.PolicyEvaluation`, `accounts.User` |
| **`services`** | Drift after `0002_service_dependency_mapping_and_history.py` | **2 models:** `Asset`, `AssetRelationship` | **Critical prerequisite:** Both `compliance.RiskAssessment.asset` and `remediation.RemediationExecution.target_asset` depend on `services.Asset` |
| **`incidents`** | Drift after `0006_l5_reliability_recurrence.py` | **2 models:** `IncidentEscalationHistory`, `IncidentAssetLink` | Referenced by governance API and incident lifecycle |
| **`collaboration`** | Drift after `0004_expert_matching_and_qualifications.py` | **1 model:** `TechnicalCase` | Added in Stage 5G.3 |
| **`policies`** | Drift after `0001_initial.py` | **1 model:** `PolicyException` *(note: `PolicyDomain` & `PolicyEnforcementMode` are `models.TextChoices`, not tables)* | Policy engine exception handling |

*(Note: `backend/apps/core/models.py` contains only abstract `UUIDTimestampedModel` with `abstract = True`, so zero migration is needed for `core`. `analytics` has zero models.)*

### Dependency Graph & Ordering Analysis
- **No circular dependencies detected:**
  - `accounts` (`0001_initial`), `organizations` (`0001_initial`), `services` (`0002` + new `Asset`/`AssetRelationship`), `incidents` (`0006` + new `IncidentEscalationHistory`/`IncidentAssetLink`), `policies` (`0001` + new `PolicyException`) sit strictly **upstream** of `compliance` and `remediation`.
  - No other app defines a `ForeignKey` back into `compliance` or `remediation` (cross-app references are URL includes in `organizations/urls.py`, RBAC permission strings in `rbac/catalog.py`, and Python imports in `incidents/governance_api.py` and `incidents/services.py`).
- **Key Constraints & GDPR Tri-State Fields Confirmed:**
  - `compliance`: `uq_compliance_fw_control`, `uq_soa_org_control`, `chk_risk_likelihood_1_5`, `chk_risk_impact_1_5`, `idx_reg_src_org_st`, and nullable tri-state booleans on `PersonalDataBreachRecord` (`is_personal_data_breach`, `gdpr_scope_applies`, `risk_to_rights_and_freedoms`, `high_risk_to_individuals` all `null=True, blank=True, default=None`).
  - `remediation`: `uq_remediation_org_code`, `chk_remediation_tier_1_5`, `uq_remediation_exec_idemp`, immutable `delete()` guard, and SoD `clean()` validation.
  - Note: All models use Django 5.1 `CheckConstraint(condition=Q(...))` syntax, matching `Django>=5.1,<5.2` in `backend/requirements/base.txt`.

### Exact Root Cause Timeline
- **Last green `Backend PostgreSQL CI`:** Run `#21` (`50632683716`, commit `eb3c59a4dd`, `2026-12-20T13:41:58Z`).
- **First failing run:** Run `#22` (`52112438373`, commit `3069897a9f`, `2026-12-27T13:01:44Z`, 109 files changed), followed by Stages 5G–5K adding models without running `makemigrations` inside a Django 5.1 environment.
- **Manual generation workflow unused:** `.github/workflows/generate-django-migrations.yml` has **`0` runs** in GitHub Actions history.

## 3. Commands Executed

- Static regex/AST model-vs-migration scanner across all 18 `backend/apps/*` directories (`python3`).
- `grep -rnE "compliance\.|remediation\.|apps\.compliance|apps\.remediation" backend/apps/ backend/config/`.
- Full inspection of `backend/apps/compliance/models.py`, `backend/apps/remediation/models.py`, `backend/apps/compliance/apps.py`, `backend/apps/remediation/apps.py`, `backend/apps/core/models.py`, `backend/config/settings/base.py`, and `.github/workflows/generate-django-migrations.yml`.

## 4. Known Limitations & Remaining Blockers

- `django`, `pytest`, `psycopg`, `psql`, `redis-cli`, and `docker` are absent inside `/app/applet`; real Django 5.1 migration files **were not manually fabricated** and `--fake` was **not used**.
- Note: Static inspection detects missing model classes only; existing models may also carry unmigrated field-level diffs that `python manage.py makemigrations --check --dry-run` will surface in Django 5.1.

## 5. Next Required Action (Reproducible External Procedure)

1. In GitHub Actions, manually dispatch **`.github/workflows/generate-django-migrations.yml`** with **`apps` left BLANK** (critical so `services`, `incidents`, `collaboration`, and `policies` are generated alongside `compliance` and `remediation`!).
2. Download artifact `generated-django-migrations`, review every generated file (confirming `compliance/0001_initial.py`, `remediation/0001_initial.py`, `services.Asset`, and GDPR tri-state `null=True, default=None` fields; verify no destructive `RemoveField`/`DeleteModel`), and commit on a feature branch.
3. Never use `--fake`. Verify both fresh install (`logbridge_mig_fresh`) and upgrade path (`logbridge_mig_upgrade`) pass inside the workflow before merging.
