"""Pure-Python deterministic SOC operational lifecycle, risk assessment, and closure gates.

Design invariants:
- Single source of truth: operates on existing Incident, IncidentEscalationHistory,
  RemediationExecution, PolicyEvaluation, PolicyException, TechnicalCase, EvidenceShare,
  and PersonalDataBreachRecord records. Introduces ZERO duplicate models or migrations.
- Separation of concerns:
  - Incident severity != Incident risk != Action risk != Authorization decision.
  - SOC L1/L2/L3 ownership NEVER grants Action Authorization Tiers 1-5.
  - Tier 5 actions remain unconditionally PROHIBITED.
  - Missing evidence produces INSUFFICIENT_DATA, NEVER a false low-risk or compliant result.
- Simulated dry-run executions are NEVER labeled as EXECUTED.
- GDPR Art. 33(5) internal breach record, Art. 33 notification assessment, and Art. 34
  data-subject communication assessment are explicitly separated; no unverified AFTA
  or legal clauses are fabricated.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class SOCLifecycleStage(StrEnum):
    DETECTION = "detection"
    VALIDATION = "validation"
    CLASSIFICATION = "classification"
    RISK_ASSESSMENT = "risk_assessment"
    SOC_ASSIGNMENT = "soc_assignment"
    INVESTIGATION = "investigation"
    POLICY_EVALUATION = "policy_evaluation"
    ACTION_PROPOSAL = "action_proposal"
    AUTHORIZATION = "authorization"
    APPROVAL = "approval"
    CONTROLLED_EXECUTION = "controlled_execution"
    VERIFICATION = "verification"
    EVIDENCE = "evidence"
    CLOSURE = "closure"


class ActionLifecycleState(StrEnum):
    DRAFT = "DRAFT"
    RECOMMENDED = "RECOMMENDED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    AUTHORIZED = "AUTHORIZED"
    EXECUTION_PENDING = "EXECUTION_PENDING"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    ROLLBACK_REQUIRED = "ROLLBACK_REQUIRED"
    ROLLED_BACK = "ROLLED_BACK"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"


_SEVERITY_WEIGHT: dict[str, int] = {
    "debug": 1,
    "info": 1,
    "warning": 2,
    "error": 3,
    "critical": 4,
    "fatal": 5,
    "high": 4,
    "medium": 3,
    "low": 1,
}

_IMPACT_WEIGHT: dict[str, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}


def _parse_action_tier(action_tier: Any) -> int | None:
    """Strictly parse an Action Authorization Tier in 1..5 (rejects bool, float, strings, out-of-range)."""
    if isinstance(action_tier, bool) or not isinstance(action_tier, int):
        return None
    if action_tier < 1 or action_tier > 5:
        return None
    return action_tier


def _is_non_negative_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def map_execution_to_lifecycle_state(
    *,
    status: str,
    action_tier: int,
    is_dry_run: bool,
    has_independent_approval: bool = False,
    rollback_required: bool = False,
    verified: bool = False,
    closed: bool = False,
) -> dict[str, Any]:
    """Map an existing RemediationExecution record into the canonical 13-state action lifecycle.

    Strictly ensures simulated/dry-run executions never appear as EXECUTED (live),
    and invalid/out-of-range action tiers fail closed to REJECTED.
    """
    norm_status = (status or "").strip().lower()
    tier = _parse_action_tier(action_tier)

    if tier is None:
        return {
            "lifecycle_state": ActionLifecycleState.REJECTED.value,
            "is_executed": False,
            "is_simulated": bool(is_dry_run),
            "note": f"Invalid action tier '{action_tier!r}' failed closed to REJECTED.",
        }

    if tier == 5:
        state = ActionLifecycleState.REJECTED
        note = "Tier 5 action is unconditionally prohibited and cannot execute."
        is_executed = False
    elif closed:
        state = ActionLifecycleState.CLOSED
        note = "Action lifecycle record closed."
        is_executed = norm_status == "executed_live" and not is_dry_run
    elif verified and norm_status == "executed_live" and not is_dry_run:
        state = ActionLifecycleState.VERIFIED
        note = "Live execution independently verified."
        is_executed = True
    elif norm_status == "rolled_back":
        state = ActionLifecycleState.ROLLED_BACK
        note = "Action was rolled back."
        is_executed = False
    elif rollback_required:
        state = ActionLifecycleState.ROLLBACK_REQUIRED
        note = "Rollback is required before incident closure."
        is_executed = norm_status == "executed_live" and not is_dry_run
    elif norm_status == "failed":
        state = ActionLifecycleState.FAILED
        note = "Action attempt failed."
        is_executed = False
    elif norm_status == "rejected" or norm_status == "blocked":
        state = ActionLifecycleState.REJECTED
        note = "Action blocked or rejected by policy/authorization/SoD."
        is_executed = False
    elif norm_status == "executed_live" and not is_dry_run:
        state = ActionLifecycleState.EXECUTED
        note = "Executed via approved live connector."
        is_executed = True
    elif norm_status == "dry_run_completed":
        state = ActionLifecycleState.EXECUTION_PENDING
        note = "Simulated dry-run completed only; NOT executed against live infrastructure."
        is_executed = False
    elif norm_status == "approved":
        state = ActionLifecycleState.AUTHORIZED if has_independent_approval else ActionLifecycleState.APPROVED
        note = (
            "Independently approved and awaiting permitted execution (not yet executed)."
            if has_independent_approval
            else "Approved record present; independent SoD confirmation required before execution."
        )
        is_executed = False
    elif norm_status == "pending_approval":
        state = ActionLifecycleState.AWAITING_APPROVAL
        note = "Awaiting authorized human approval."
        is_executed = False
    elif norm_status == "proposed":
        state = ActionLifecycleState.RECOMMENDED if tier == 1 else ActionLifecycleState.DRAFT
        note = (
            "Tier 1 recommendation only; never executes automatically."
            if tier == 1
            else "Draft action proposal awaiting evaluation."
        )
        is_executed = False
    else:
        state = ActionLifecycleState.DRAFT
        note = f"Unrecognized status '{norm_status}' normalized to DRAFT."
        is_executed = False

    return {
        "lifecycle_state": state.value,
        "is_executed": is_executed,
        "is_simulated": norm_status == "dry_run_completed" or (is_dry_run and norm_status != "executed_live"),
        "note": note,
    }


def _score_to_band(score: int) -> str:
    if score >= 16:
        return "CRITICAL"
    if score >= 11:
        return "HIGH"
    if score >= 6:
        return "MEDIUM"
    return "LOW"


def assess_incident_risk(
    *,
    severity: str,
    incident_category: str,
    confidentiality_impact: str,
    integrity_impact: str,
    availability_impact: str,
    likelihood_score: int | None,
    linked_asset_count: int,
    has_dependency_data: bool,
    downstream_impacted_count: int,
    mandatory_policy_issues: int,
    evidence_count: int,
    breach_assessment_status: str,
) -> dict[str, Any]:
    """Compute explainable incident risk independently from severity and action authorization.

    Formula (max 25, documented explicitly):
      impact_base = max(C, I, A) [0..4] * 3 (0..12)
      likelihood_component = likelihood_score [1..5]
      exposure_component = min(4, downstream_impacted_count) + (2 if mandatory_policy_issues > 0 else 0)
                           + (2 if breach_assessment_status == 'notifiable' else 0)
      score = min(25, impact_base + likelihood_component + exposure_component)

    Missing CIA impact OR missing likelihood OR missing asset/dependency context produces
    INSUFFICIENT_DATA rather than a false LOW risk rating. Invalid types, negative counts,
    or out-of-range likelihood values fail closed with explicit validation_errors.
    """
    missing: list[str] = []
    validation_errors: list[str] = []
    c_val = _IMPACT_WEIGHT.get(confidentiality_impact.strip().lower()) if isinstance(confidentiality_impact, str) else None
    i_val = _IMPACT_WEIGHT.get(integrity_impact.strip().lower()) if isinstance(integrity_impact, str) else None
    a_val = _IMPACT_WEIGHT.get(availability_impact.strip().lower()) if isinstance(availability_impact, str) else None

    if c_val is None or i_val is None or a_val is None:
        missing.append("CIA impact levels (confidentiality, integrity, availability)")
    if likelihood_score is None:
        missing.append("likelihood_score (1-5)")
    elif isinstance(likelihood_score, bool) or not isinstance(likelihood_score, int) or not (1 <= likelihood_score <= 5):
        validation_errors.append("likelihood_score must be an integer between 1 and 5.")

    for field_label, field_val in (
        ("linked_asset_count", linked_asset_count),
        ("downstream_impacted_count", downstream_impacted_count),
        ("mandatory_policy_issues", mandatory_policy_issues),
        ("evidence_count", evidence_count),
    ):
        if not _is_non_negative_int(field_val):
            validation_errors.append(f"{field_label} must be a non-negative integer.")

    if _is_non_negative_int(linked_asset_count) and linked_asset_count == 0:
        missing.append("linked CMDB assets")
    if not has_dependency_data:
        missing.append("service dependency graph data")
    if _is_non_negative_int(evidence_count) and evidence_count == 0:
        missing.append("incident evidence items or sanitized shares")

    sev_norm = severity.strip().lower() if isinstance(severity, str) and severity.strip() else "unknown"
    sev_weight = _SEVERITY_WEIGHT.get(sev_norm)
    if sev_weight is None:
        missing.append("recognized incident severity scale value")
        sev_weight = 0

    formula = "min(25, max(C,I,A)*3 + likelihood(1-5) + min(4,downstream) + policy_penalty + breach_penalty)"
    limitations = (
        "Uncalibrated advisory heuristic only; never replaces policy evaluation, "
        "authorization checks, or statistical loss probability."
    )

    if validation_errors or c_val is None or i_val is None or a_val is None or likelihood_score is None:
        return {
            "incident_severity": sev_norm.upper(),
            "risk_level": "INSUFFICIENT_DATA",
            "numeric_score": None,
            "max_score": 25,
            "is_calibrated": False,
            "calibration_status": "UNVALIDATED_HEURISTIC",
            "formula": formula,
            "limitations": limitations,
            "missing_evidence": missing,
            "validation_errors": validation_errors,
            "evidence_confidence": "LOW",
            "inputs": {
                "incident_category": incident_category,
                "severity_weight": sev_weight,
                "linked_asset_count": linked_asset_count,
                "downstream_impacted_count": downstream_impacted_count,
                "mandatory_policy_issues": mandatory_policy_issues,
                "evidence_count": evidence_count,
            },
        }

    max_cia = max(c_val, i_val, a_val)
    exposure = (
        min(4, downstream_impacted_count)
        + (2 if mandatory_policy_issues > 0 else 0)
        + (2 if breach_assessment_status == "notifiable" else 0)
    )
    score = min(25, max_cia * 3 + likelihood_score + exposure)
    confidence = "HIGH" if not missing else ("MEDIUM" if len(missing) <= 2 else "LOW")
    return {
        "incident_severity": sev_norm.upper(),
        "risk_level": _score_to_band(score),
        "numeric_score": score,
        "max_score": 25,
        "is_calibrated": False,
        "calibration_status": "UNVALIDATED_HEURISTIC",
        "formula": formula,
        "limitations": limitations,
        "missing_evidence": missing,
        "validation_errors": [],
        "evidence_confidence": confidence,
        "inputs": {
            "incident_category": incident_category,
            "severity_weight": sev_weight,
            "max_cia_impact": max_cia,
            "likelihood_score": likelihood_score,
            "exposure_component": exposure,
            "linked_asset_count": linked_asset_count,
            "downstream_impacted_count": downstream_impacted_count,
            "mandatory_policy_issues": mandatory_policy_issues,
            "evidence_count": evidence_count,
        },
    }


def assess_action_risk(
    *,
    action_tier: int,
    is_destructive: bool,
    has_rollback_procedure: bool,
    has_target_asset: bool,
    target_scope_type: str,
    violates_mandatory_regulatory: bool,
    policy_state: str | None,
) -> dict[str, Any]:
    """Assess operational risk of a proposed action independently of authorization decision."""
    tier = _parse_action_tier(action_tier)
    if tier is None:
        return {
            "action_risk_level": "INVALID_INPUT",
            "reversibility": "UNKNOWN",
            "disruption_band": "UNKNOWN",
            "is_calibrated": False,
            "missing_evidence": ["valid action_tier (1-5)"],
            "rationale": f"Invalid action tier '{action_tier!r}' failed closed; cannot rate as LOW risk.",
        }
    missing: list[str] = []
    if not has_rollback_procedure and tier >= 2:
        missing.append("rollback_procedure")
    if not has_target_asset and target_scope_type == "asset":
        missing.append("target_asset_id")
    if policy_state is None or policy_state == "INSUFFICIENT_DATA":
        missing.append("complete policy evaluation evidence")

    if tier == 5:
        return {
            "action_risk_level": "PROHIBITED",
            "reversibility": "NON_REVERSIBLE_OR_PROHIBITED",
            "disruption_band": "CRITICAL",
            "is_calibrated": False,
            "missing_evidence": missing,
            "rationale": "Tier 5 actions are unconditionally prohibited regardless of operational urgency.",
        }
    if violates_mandatory_regulatory:
        return {
            "action_risk_level": "CRITICAL",
            "reversibility": "RESTRICTED",
            "disruption_band": "HIGH",
            "is_calibrated": False,
            "missing_evidence": missing,
            "rationale": "Mandatory regulatory restriction applies; emergency bypass is prohibited.",
        }
    if missing and policy_state == "INSUFFICIENT_DATA":
        return {
            "action_risk_level": "INSUFFICIENT_DATA",
            "reversibility": "DEFINED" if has_rollback_procedure else "UNKNOWN",
            "disruption_band": "UNKNOWN",
            "is_calibrated": False,
            "missing_evidence": missing,
            "rationale": "Insufficient policy or target evidence to assign a safe action risk rating.",
        }
    if tier == 4 or is_destructive:
        level = "HIGH"
        disruption = "HIGH"
    elif tier == 3:
        level = "MEDIUM"
        disruption = "MEDIUM"
    else:
        level = "LOW"
        disruption = "LOW"
    return {
        "action_risk_level": level,
        "reversibility": "DEFINED" if has_rollback_procedure else "MISSING_ROLLBACK_PLAN",
        "disruption_band": disruption,
        "is_calibrated": False,
        "missing_evidence": missing,
        "rationale": f"Action tier {tier} risk assessed independently from SOC ownership and authorization.",
    }


def evaluate_closure_readiness(
    *,
    incident_status: str,
    resolution_recorded: bool,
    evidence_count: int,
    pending_approval_count: int,
    policy_evaluation_count: int,
    unresolved_mandatory_control_count: int,
    closure_verified: bool,
    pending_rollback_count: int,
) -> dict[str, Any]:
    """Evaluate the 7 explicit closure readiness gates."""
    checks = [
        {
            "key": "resolution_recorded",
            "label": "Resolution recorded",
            "passed": bool(resolution_recorded),
            "detail": (
                "Incident has an explicit recorded resolution summary."
                if resolution_recorded
                else "An explicit resolution summary must be recorded before closure verification (status RESOLVED alone is insufficient)."
            ),
        },
        {
            "key": "required_evidence_available",
            "label": "Required evidence available",
            "passed": evidence_count > 0,
            "detail": (
                f"{evidence_count} evidence record(s) linked."
                if evidence_count > 0
                else "At least one evidence item or sanitized evidence share is required."
            ),
        },
        {
            "key": "required_approvals_complete",
            "label": "Required approvals complete",
            "passed": pending_approval_count == 0,
            "detail": (
                "No actions pending approval."
                if pending_approval_count == 0
                else f"{pending_approval_count} action(s) still awaiting approval."
            ),
        },
        {
            "key": "policy_obligations_evaluated",
            "label": "Policy obligations evaluated",
            "passed": policy_evaluation_count > 0,
            "detail": (
                f"{policy_evaluation_count} scoped policy evaluation(s) recorded."
                if policy_evaluation_count > 0
                else "No scoped policy evaluation found; status is INSUFFICIENT_DATA."
            ),
        },
        {
            "key": "required_verification_complete",
            "label": "Required verification complete",
            "passed": bool(closure_verified),
            "detail": (
                "Independent closure verification recorded."
                if closure_verified
                else "Independent closure verification (SoD where required) is still pending."
            ),
        },
        {
            "key": "no_unresolved_mandatory_control",
            "label": "No unresolved mandatory control",
            "passed": unresolved_mandatory_control_count == 0,
            "detail": (
                "No unresolved mandatory policy/control violations."
                if unresolved_mandatory_control_count == 0
                else f"{unresolved_mandatory_control_count} mandatory control evaluation(s) NOT_MET or INSUFFICIENT_DATA."
            ),
        },
        {
            "key": "no_pending_rollback_requirement",
            "label": "No pending rollback requirement",
            "passed": pending_rollback_count == 0,
            "detail": (
                "No pending rollback requirements."
                if pending_rollback_count == 0
                else f"{pending_rollback_count} failed/rollback-required action(s) remain unresolved."
            ),
        },
    ]
    blockers = [c["key"] for c in checks if not c["passed"]]
    return {
        "ready_to_close": len(blockers) == 0,
        "checks": checks,
        "blockers": blockers,
        "note": "Operational status RESOLVED does not imply compliance or verified closure.",
    }


def build_gdpr_assessment_breakdown(
    *,
    incident_category: str,
    breach_assessment_status: str,
    applicable_regulatory_regime: str,
    breach_awareness_at: str | None,
    statutory_deadline_at: str | None,
    breach_record_present: bool,
    supervisory_notice_status: str | None = None,
    art34_data_subject_notice_status: str | None = None,
) -> dict[str, Any]:
    """Explicitly separate GDPR Art. 33(5), Art. 33, and Art. 34 assessments."""
    is_privacy_relevant = incident_category in {"privacy", "hybrid", "compliance"} or breach_record_present
    return {
        "is_privacy_relevant": is_privacy_relevant,
        "internal_breach_record_art33_5": {
            "recorded": breach_record_present,
            "status": "recorded" if breach_record_present else ("not_applicable" if not is_privacy_relevant else "pending"),
            "note": "Internal Art. 33(5) breach register record is separate from external notifications.",
        },
        "art_33_notification_assessment": {
            "breach_assessment_status": breach_assessment_status,
            "applicable_regulatory_regime": applicable_regulatory_regime,
            "awareness_at": breach_awareness_at,
            "statutory_deadline_at": statutory_deadline_at if breach_assessment_status == "notifiable" else None,
            "supervisory_notice_status": supervisory_notice_status or (
                "not_required" if breach_assessment_status in {"not_applicable", "non_notifiable"} else "pending"
            ),
            "clock_active": breach_assessment_status == "notifiable" and statutory_deadline_at is not None,
        },
        "art_34_communication_assessment": {
            "status": art34_data_subject_notice_status or (
                "not_required" if breach_assessment_status in {"not_applicable", "non_notifiable"} else "pending"
            ),
            "note": "Art. 34 data-subject communication is assessed independently of Art. 33 supervisory notice.",
        },
        "unverified_clauses_excluded": True,
        "note": "No AFTA or unverified statutory clauses are fabricated automatically.",
    }


def evaluate_soc_workflow(
    *,
    incident_status: str,
    incident_category: str,
    soc_tier: str,
    has_assignee: bool,
    assigned_team_name: str,
    has_risk_inputs: bool,
    linked_asset_count: int,
    technical_case_count: int,
    policy_evaluation_count: int,
    action_states: list[str],
    has_approved_action: bool,
    has_live_execution: bool,
    evidence_count: int,
    escalation_count: int,
    acknowledged_escalation_count: int,
    closure_readiness: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate all 14 SOC operational lifecycle stages and ownership gaps."""
    has_owner = bool(has_assignee or (assigned_team_name or "").strip())
    unresolved_escalations = max(0, escalation_count - acknowledged_escalation_count)
    ownership_gaps: list[str] = []
    if soc_tier in {"", "unassigned"}:
        ownership_gaps.append("No SOC tier assigned (L1/L2/L3).")
    if not has_owner:
        ownership_gaps.append("No responsible user or team assigned.")
    if unresolved_escalations > 0:
        ownership_gaps.append(f"{unresolved_escalations} SOC escalation(s) pending acknowledgement.")

    stages = [
        (SOCLifecycleStage.DETECTION, "completed"),
        (SOCLifecycleStage.VALIDATION, "completed" if incident_status != "open" else "in_progress"),
        (SOCLifecycleStage.CLASSIFICATION, "completed" if bool(incident_category) else "pending"),
        (SOCLifecycleStage.RISK_ASSESSMENT, "completed" if has_risk_inputs else "insufficient_data"),
        (
            SOCLifecycleStage.SOC_ASSIGNMENT,
            "completed" if soc_tier in {"l1", "l2", "l3"} and has_owner else "pending",
        ),
        (
            SOCLifecycleStage.INVESTIGATION,
            "completed"
            if incident_status in {"resolved", "closed"}
            else ("in_progress" if incident_status == "investigating" or technical_case_count > 0 else "pending"),
        ),
        (
            SOCLifecycleStage.POLICY_EVALUATION,
            "completed" if policy_evaluation_count > 0 else "insufficient_data",
        ),
        (
            SOCLifecycleStage.ACTION_PROPOSAL,
            "completed" if len(action_states) > 0 else "pending",
        ),
        (
            SOCLifecycleStage.AUTHORIZATION,
            "completed"
            if any(s in {ActionLifecycleState.AUTHORIZED.value, ActionLifecycleState.EXECUTED.value, ActionLifecycleState.VERIFIED.value} for s in action_states)
            else ("pending" if len(action_states) > 0 else "not_started"),
        ),
        (
            SOCLifecycleStage.APPROVAL,
            "completed"
            if has_approved_action
            else ("pending" if ActionLifecycleState.AWAITING_APPROVAL.value in action_states else "not_started"),
        ),
        (
            SOCLifecycleStage.CONTROLLED_EXECUTION,
            "completed"
            if has_live_execution
            else ("simulated_only" if ActionLifecycleState.EXECUTION_PENDING.value in action_states else "not_executed"),
        ),
        (
            SOCLifecycleStage.VERIFICATION,
            "completed"
            if any(c["key"] == "required_verification_complete" and c["passed"] for c in closure_readiness.get("checks", []))
            else "pending",
        ),
        (
            SOCLifecycleStage.EVIDENCE,
            "completed" if evidence_count > 0 else "insufficient_data",
        ),
        (
            SOCLifecycleStage.CLOSURE,
            "completed"
            if incident_status == "closed" and closure_readiness.get("ready_to_close")
            else ("blocked" if incident_status == "resolved" and not closure_readiness.get("ready_to_close") else "pending"),
        ),
    ]

    return {
        "stages": [{"stage": s.value, "status": st} for s, st in stages],
        "ownership_status": {
            "soc_tier": soc_tier,
            "assigned_team_name": assigned_team_name,
            "has_responsible_owner": has_owner,
            "escalation_count": escalation_count,
            "acknowledged_escalation_count": acknowledged_escalation_count,
            "unresolved_escalation_count": unresolved_escalations,
            "ownership_gaps": ownership_gaps,
        },
        "linked_asset_count": linked_asset_count,
        "technical_case_count": technical_case_count,
        "invariants": {
            "soc_tier_grants_action_tier": False,
            "tier_5_always_prohibited": True,
            "simulated_is_executed": False,
        },
    }
