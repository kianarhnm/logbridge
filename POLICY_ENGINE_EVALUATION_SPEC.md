# Policy Engine Evaluation Specification

**Source of Truth:**
- Pure-Python engine: `backend/apps/policies/governance.py` (`evaluate_incident_policy_obligations`, `resolve_policy_conflicts`, `ThreeStateResult`, `PolicyObligationEvaluation`)
- Django integration: `backend/apps/incidents/governance_api.py` (`_resolve_policy_control_mapping`), `backend/apps/incidents/services.py`, `backend/apps/remediation/api.py`
- Models: `OperationalPolicy`, `PolicyEvaluation`, `PolicyException` (`backend/apps/policies/models.py`), `RegulatorySource`, `ComplianceFramework`, `Control`, `OrganizationControlApplicability` (`backend/apps/compliance/models.py`)
- Tests: `backend/tests/test_stage5g1_policy_and_outbox.py`, `backend/tests/test_stage5g2_integration.py`, `backend/tests/test_stage5h_regulatory_and_soc.py`

## 7-Stage Engine Traceability Chain (Extended to 9-Stage Governance Lifecycle)
Every obligation evaluation emits a structured 7-key `traceability_chain` linking:
1. `framework` (`code`)
2. `requirement` (`reference`, `source_verified`)
3. `control` (`code`, `applicable`, `soa_valid`)
4. `organization_policy` (`policy_id`, `domain`, `is_mandatory`, `enforcement_mode`, `condition_state`, `scope_valid`)
5. `incident` (`incident_id`, `category`, `priority`, `soc_tier`, `soc_tier_grants_action_tier: false`, `emergency_requested`)
6. `action` (`action_code`, `action_tier`, `target_asset_id`, `asset_scope_valid`, `is_destructive`, `has_rollback_procedure`, `has_independent_approval`)
7. `evidence` (`evidence_count`, `sufficient`, `audit_reference`)

Downstream governance stages **8. Verification** (independent actor post-execution verification) and **9. Audit** (immutable audit trail record) complete the canonical 9-stage end-to-end traceability lifecycle (`Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit`).

## Three-State Compliance Semantics
- `MET` — Active verified policy evaluated true **and** valid evidence exists (`evidence_count > 0`) **and** SoA is valid.
- `NOT_MET` — Policy condition explicitly evaluated false or mandatory control rule failed.
- `INSUFFICIENT_DATA` — Missing evidence (`evidence_count <= 0`), unverified mandatory regulatory source, missing non-applicable SoA justification (`< 10` chars), or unknown condition state.

**Invariant:** Missing evidence **MUST NEVER** produce `MET`.

## Domain Precedence & Fail-Closed Rules
1. `regulatory` (100) — Mandatory verified regulatory rules have **absolute** precedence; emergency policies or exceptions can **never** bypass them.
2. `security` (70)
3. `emergency` (50)
4. `operational` (30)

Unverified mandatory regulatory sources (`source_verified=False`, e.g., unverified AFTA drafts) fail closed (`decision="block"`, `compliance_state=INSUFFICIENT_DATA`).

## Independent Action Authorization Tiers (1–5)
SOC Tier (`L1`/`L2`/`L3`), incident severity/priority (`P1`/`critical`), and emergency status **never** grant remediation authority.

| Tier | Meaning | Gate |
|---|---|---|
| 1 | Recommended only | Advisory; zero execution |
| 2 | Auto-authorized within exact approved policy scope | Service, environment, and asset scope match required |
| 3 | Human-approved | Independent approval (`requester_id != approver_id`) |
| 4 | L3 review + independent authorization | L3 review + SoD + rollback plan if destructive |
| 5 | **Prohibited** | Unconditionally blocked for all actors, including platform admins and emergency operators |

## Separation of Concerns
Policy evaluation **never** executes an action automatically. Operational Intelligence **never** authorizes or executes an action. Correlation **never** implies causation, and heuristic scores are **never** presented as calibrated probabilities.
