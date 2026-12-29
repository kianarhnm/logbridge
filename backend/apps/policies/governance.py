"""Pure-Python deterministic policy governance, conflict resolution, and trace builder.

Implements the non-negotiable invariants:
1. Three-state evaluation outcome: MET | NOT_MET | INSUFFICIENT_DATA.
   Missing telemetry MUST NEVER silently evaluate as MET.
2. Mandatory verified regulatory policies (`domain='regulatory', is_mandatory=True,
   source_verified=True`) have ABSOLUTE precedence. Emergency policies MUST NEVER
   bypass, weaken, or suspend them.
3. Unverified regulatory sources (`source_verified=False`) cannot activate as
   mandatory legal rules.
4. Expired policies and expired exceptions are excluded automatically.
5. Ambiguous or conflicting mandatory rules fail closed and require human review.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ThreeStateResult(StrEnum):
    MET = "MET"
    NOT_MET = "NOT_MET"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


DOMAIN_PRECEDENCE: dict[str, int] = {
    "regulatory": 100,
    "security": 70,
    "emergency": 50,
    "operational": 30,
}


@dataclass(frozen=True, slots=True)
class PolicyCandidate:
    policy_id: str
    version: int
    domain: str
    is_mandatory: bool
    source_verified: bool
    enforcement_mode: str
    condition_state: ThreeStateResult
    effective_from: datetime | None = None
    expires_at: datetime | None = None
    action_tier: int = 1
    scope_specificity: int = 0
    has_valid_exception: bool = False
    exception_id: str | None = None


@dataclass(frozen=True, slots=True)
class ConflictResolutionTrace:
    final_decision: str  # "allow" | "block" | "require_human_review" | "advisory" | "insufficient_data"
    winning_policy_id: str | None
    winning_domain: str | None
    mandatory_regulatory_enforced: bool
    emergency_override_blocked: bool
    fail_closed: bool
    evaluated_candidates: list[dict[str, Any]]
    skipped_expired: list[str]
    skipped_unverified_regulatory: list[str]
    applied_exceptions: list[str]
    rationale: str


def normalize_condition_state(raw_status: str, condition_result: bool | None) -> ThreeStateResult:
    """Map registry evaluation status strictly to MET, NOT_MET, or INSUFFICIENT_DATA."""
    normalized = (raw_status or "").strip().lower()
    if normalized in {"insufficient_data", "unsupported"} or condition_result is None:
        return ThreeStateResult.INSUFFICIENT_DATA
    if condition_result is True:
        return ThreeStateResult.MET
    return ThreeStateResult.NOT_MET


def is_within_validity_window(
    *,
    effective_from: datetime | None,
    expires_at: datetime | None,
    at_time: datetime | None = None,
) -> bool:
    now = at_time or datetime.now(tz=UTC)
    if effective_from is not None and now < effective_from:
        return False
    if expires_at is not None and now >= expires_at:
        return False
    return True


def resolve_policy_conflicts(
    candidates: list[PolicyCandidate],
    *,
    at_time: datetime | None = None,
) -> ConflictResolutionTrace:
    """Deterministically resolve competing policy evaluations with fail-closed semantics."""
    now = at_time or datetime.now(tz=UTC)
    skipped_expired: list[str] = []
    skipped_unverified_reg: list[str] = []
    applied_exceptions: list[str] = []
    evaluated_trace: list[dict[str, Any]] = []
    active: list[PolicyCandidate] = []

    for c in candidates:
        if not is_within_validity_window(
            effective_from=c.effective_from,
            expires_at=c.expires_at,
            at_time=now,
        ):
            skipped_expired.append(c.policy_id)
            continue
        if c.domain == "regulatory" and c.is_mandatory and not c.source_verified:
            skipped_unverified_reg.append(c.policy_id)
            continue
        active.append(c)
        evaluated_trace.append(
            {
                "policy_id": c.policy_id,
                "version": c.version,
                "domain": c.domain,
                "is_mandatory": c.is_mandatory,
                "enforcement_mode": c.enforcement_mode,
                "condition_state": c.condition_state.value,
                "action_tier": c.action_tier,
                "scope_specificity": c.scope_specificity,
                "has_valid_exception": c.has_valid_exception,
            }
        )

    if not active:
        return ConflictResolutionTrace(
            final_decision="insufficient_data" if skipped_unverified_reg else "require_human_review",
            winning_policy_id=None,
            winning_domain=None,
            mandatory_regulatory_enforced=False,
            emergency_override_blocked=False,
            fail_closed=True,
            evaluated_candidates=evaluated_trace,
            skipped_expired=skipped_expired,
            skipped_unverified_regulatory=skipped_unverified_reg,
            applied_exceptions=applied_exceptions,
            rationale="No active verified policies matched; failing closed for human review.",
        )

    has_emergency = any(c.domain == "emergency" for c in active)
    mandatory_reg = [c for c in active if c.domain == "regulatory" and c.is_mandatory and c.source_verified]

    # Step 1: Mandatory verified regulatory rules have ABSOLUTE precedence (never bypassed by emergency or exceptions).
    for reg in sorted(mandatory_reg, key=lambda x: (-x.scope_specificity, x.policy_id)):
        if reg.condition_state == ThreeStateResult.INSUFFICIENT_DATA:
            return ConflictResolutionTrace(
                final_decision="require_human_review",
                winning_policy_id=reg.policy_id,
                winning_domain=reg.domain,
                mandatory_regulatory_enforced=True,
                emergency_override_blocked=has_emergency,
                fail_closed=True,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale=(
                    "Mandatory regulatory rule has INSUFFICIENT_DATA; failing closed and blocking emergency bypass."
                    if has_emergency
                    else "Mandatory regulatory rule has INSUFFICIENT_DATA; failing closed for human review."
                ),
            )
        if reg.condition_state == ThreeStateResult.NOT_MET or reg.enforcement_mode == "enforce_block":
            return ConflictResolutionTrace(
                final_decision="block",
                winning_policy_id=reg.policy_id,
                winning_domain=reg.domain,
                mandatory_regulatory_enforced=True,
                emergency_override_blocked=has_emergency,
                fail_closed=True,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale=(
                    "Mandatory verified regulatory policy blocked the action; emergency override is prohibited."
                    if has_emergency
                    else "Mandatory verified regulatory policy blocked the action."
                ),
            )

    # Step 2: Tier 5 Prohibited always blocks unconditionally.
    for c in active:
        if c.action_tier >= 5:
            return ConflictResolutionTrace(
                final_decision="block",
                winning_policy_id=c.policy_id,
                winning_domain=c.domain,
                mandatory_regulatory_enforced=bool(mandatory_reg),
                emergency_override_blocked=has_emergency,
                fail_closed=True,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale="Action Tier 5 (Prohibited) unconditionally blocks execution across all domains.",
            )

    # Step 3: Sort remaining candidates by domain precedence, mandatory flag, specificity.
    ranked = sorted(
        active,
        key=lambda x: (
            -DOMAIN_PRECEDENCE.get(x.domain, 0),
            -(1 if x.is_mandatory else 0),
            -x.scope_specificity,
            x.policy_id,
        ),
    )

    for c in ranked:
        if c.has_valid_exception and not (c.domain == "regulatory" and c.is_mandatory):
            if c.exception_id:
                applied_exceptions.append(c.exception_id)
            continue
        if c.condition_state == ThreeStateResult.INSUFFICIENT_DATA:
            return ConflictResolutionTrace(
                final_decision="require_human_review",
                winning_policy_id=c.policy_id,
                winning_domain=c.domain,
                mandatory_regulatory_enforced=bool(mandatory_reg),
                emergency_override_blocked=False,
                fail_closed=True,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale="Insufficient telemetry/evidence; failing closed and requiring human review.",
            )
        if c.enforcement_mode == "enforce_block" and c.condition_state == ThreeStateResult.NOT_MET:
            return ConflictResolutionTrace(
                final_decision="block",
                winning_policy_id=c.policy_id,
                winning_domain=c.domain,
                mandatory_regulatory_enforced=bool(mandatory_reg),
                emergency_override_blocked=False,
                fail_closed=True,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale=f"Policy '{c.policy_id}' ({c.domain}) blocked execution.",
            )
        if c.enforcement_mode == "require_approval":
            return ConflictResolutionTrace(
                final_decision="require_human_review",
                winning_policy_id=c.policy_id,
                winning_domain=c.domain,
                mandatory_regulatory_enforced=bool(mandatory_reg),
                emergency_override_blocked=False,
                fail_closed=False,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale=f"Policy '{c.policy_id}' ({c.domain}) requires explicit human approval.",
            )
        if c.enforcement_mode == "advisory":
            return ConflictResolutionTrace(
                final_decision="advisory",
                winning_policy_id=c.policy_id,
                winning_domain=c.domain,
                mandatory_regulatory_enforced=bool(mandatory_reg),
                emergency_override_blocked=False,
                fail_closed=False,
                evaluated_candidates=evaluated_trace,
                skipped_expired=skipped_expired,
                skipped_unverified_regulatory=skipped_unverified_reg,
                applied_exceptions=applied_exceptions,
                rationale=f"Policy '{c.policy_id}' ({c.domain}) produced advisory guidance only.",
            )
        return ConflictResolutionTrace(
            final_decision="allow",
            winning_policy_id=c.policy_id,
            winning_domain=c.domain,
            mandatory_regulatory_enforced=bool(mandatory_reg),
            emergency_override_blocked=False,
            fail_closed=False,
            evaluated_candidates=evaluated_trace,
            skipped_expired=skipped_expired,
            skipped_unverified_regulatory=skipped_unverified_reg,
            applied_exceptions=applied_exceptions,
            rationale=f"Policy '{c.policy_id}' ({c.domain}) evaluated MET within authorized scope.",
        )

    return ConflictResolutionTrace(
        final_decision="require_human_review",
        winning_policy_id=None,
        winning_domain=None,
        mandatory_regulatory_enforced=bool(mandatory_reg),
        emergency_override_blocked=False,
        fail_closed=True,
        evaluated_candidates=evaluated_trace,
        skipped_expired=skipped_expired,
        skipped_unverified_regulatory=skipped_unverified_reg,
        applied_exceptions=applied_exceptions,
        rationale="All matching non-mandatory policies had valid exceptions; requiring explicit human review.",
    )


@dataclass(frozen=True, slots=True)
class PolicyObligationEvaluation:
    """Structured result linking Framework -> Requirement -> Control -> Policy -> Incident -> Action -> Evidence."""

    decision: str  # "allow" | "block" | "require_human_review" | "advisory" | "insufficient_data"
    compliance_state: ThreeStateResult
    fail_closed: bool
    emergency_override_blocked: bool
    blockers: tuple[str, ...]
    traceability_chain: dict[str, dict[str, Any]]
    rationale: str


def evaluate_incident_policy_obligations(
    *,
    framework_code: str | None,
    requirement_ref: str | None,
    control_code: str | None,
    control_applicable: bool = True,
    control_not_applicable_justification: str = "",
    policy_id: str,
    policy_domain: str,
    is_mandatory: bool,
    regulatory_source_verified: bool,
    enforcement_mode: str,
    policy_condition_state: ThreeStateResult | str,
    incident_id: str,
    incident_category: str,
    incident_priority: str,
    incident_service_id: str | None,
    incident_environment_id: str | None,
    policy_service_id: str | None = None,
    policy_environment_id: str | None = None,
    target_asset_id: str | None = None,
    target_asset_service_id: str | None = None,
    target_asset_environment_id: str | None = None,
    target_scope_type: str = "asset",
    soc_tier: str = "unassigned",
    action_code: str = "",
    action_tier: int = 1,
    is_destructive: bool = False,
    has_rollback_procedure: bool = False,
    has_independent_approval: bool = False,
    requester_id: str | None = None,
    approver_id: str | None = None,
    evidence_count: int = 0,
    is_emergency: bool = False,
    audit_reference: str = "",
) -> PolicyObligationEvaluation:
    """Evaluate complete incident policy obligations without simplistic severity-only shortcuts.

    Non-negotiable guarantees:
    - A critical/P1 incident NEVER auto-authorizes sensitive Tier 3/4 actions.
    - Tier 5 actions are unconditionally blocked for all actors and emergencies.
    - Missing evidence NEVER evaluates as MET (returns INSUFFICIENT_DATA).
    - Unverified mandatory regulatory sources fail closed even in emergency mode.
    - Service, environment (including unscoped incident vs scoped policy/asset), and asset
      scope mismatches fail closed.
    - SOC tier reflects operational ownership only and NEVER grants execution permission.
    """
    state_val = (
        policy_condition_state
        if isinstance(policy_condition_state, ThreeStateResult)
        else normalize_condition_state(str(policy_condition_state), True if str(policy_condition_state).upper() == "MET" else (False if str(policy_condition_state).upper() == "NOT_MET" else None))
    )
    blockers: list[str] = []
    emergency_blocked = False
    domain = (policy_domain or "operational").strip().lower()
    mode = (enforcement_mode or "require_approval").strip().lower()
    tier = int(action_tier) if not isinstance(action_tier, bool) else 5

    # 1. Scope integrity (service, environment, asset)
    service_scope_ok = policy_service_id is None or policy_service_id == incident_service_id
    env_scope_ok = policy_environment_id is None or policy_environment_id == incident_environment_id
    if not service_scope_ok:
        blockers.append("policy_service_scope_mismatch")
    if not env_scope_ok:
        blockers.append("policy_environment_scope_mismatch")

    asset_scope_ok = True
    if target_scope_type == "asset" and not target_asset_id:
        asset_scope_ok = False
        blockers.append("target_asset_required")
    elif target_asset_id is not None:
        if target_asset_service_id is not None and target_asset_service_id != incident_service_id:
            asset_scope_ok = False
            blockers.append("target_asset_service_scope_mismatch")
        if target_asset_environment_id is not None and target_asset_environment_id != incident_environment_id:
            asset_scope_ok = False
            blockers.append("target_asset_environment_scope_mismatch")

    # 2. Control applicability (SoA)
    soa_ok = True
    if not control_applicable:
        if len((control_not_applicable_justification or "").strip()) < 10:
            soa_ok = False
            blockers.append("control_not_applicable_missing_justification")

    # 3. Regulatory verification & mandatory rules (never bypassed by emergency)
    if domain == "regulatory" and is_mandatory and not regulatory_source_verified:
        blockers.append("mandatory_regulatory_source_unverified")
        if is_emergency:
            emergency_blocked = True

    # 4. Tier 5 unconditionally prohibited
    if tier >= 5 or tier < 1:
        blockers.append("action_tier_prohibited")
        if is_emergency:
            emergency_blocked = True

    # 5. Evidence requirement (missing evidence NEVER produces MET)
    if isinstance(evidence_count, bool) or evidence_count <= 0:
        blockers.append("missing_evidence")

    # 6. Separation of duties & approvals for sensitive actions
    if requester_id is not None and approver_id is not None and requester_id == approver_id:
        blockers.append("sod_violation")
    if tier in {3, 4} and not has_independent_approval:
        blockers.append("independent_approval_required")

    # 7. Rollback obligation for destructive actions
    if is_destructive and not has_rollback_procedure:
        blockers.append("rollback_procedure_required")

    # 8. Condition evaluation & mandatory regulatory enforcement
    if domain == "regulatory" and is_mandatory and regulatory_source_verified:
        if state_val == ThreeStateResult.NOT_MET and mode == "enforce_block":
            blockers.append("mandatory_regulatory_not_met")
            if is_emergency:
                emergency_blocked = True
        elif state_val == ThreeStateResult.INSUFFICIENT_DATA:
            blockers.append("mandatory_regulatory_insufficient_data")
            if is_emergency:
                emergency_blocked = True
    elif state_val == ThreeStateResult.NOT_MET and mode == "enforce_block":
        blockers.append("policy_condition_not_met")
    elif state_val == ThreeStateResult.INSUFFICIENT_DATA:
        blockers.append("policy_insufficient_data")

    # Compliance state: missing evidence or unverified regulatory source NEVER produces MET.
    if (
        "mandatory_regulatory_source_unverified" in blockers
        or "missing_evidence" in blockers
        or state_val == ThreeStateResult.INSUFFICIENT_DATA
        or not soa_ok
    ):
        compliance_state = ThreeStateResult.INSUFFICIENT_DATA
    elif (
        state_val == ThreeStateResult.NOT_MET
        or "mandatory_regulatory_not_met" in blockers
        or "policy_condition_not_met" in blockers
    ):
        compliance_state = ThreeStateResult.NOT_MET
    else:
        compliance_state = ThreeStateResult.MET

    # Final decision
    hard_block_codes = {
        "action_tier_prohibited",
        "mandatory_regulatory_source_unverified",
        "mandatory_regulatory_not_met",
        "policy_condition_not_met",
        "sod_violation",
        "policy_service_scope_mismatch",
        "policy_environment_scope_mismatch",
        "target_asset_service_scope_mismatch",
        "target_asset_environment_scope_mismatch",
        "target_asset_required",
    }
    if any(code in hard_block_codes for code in blockers):
        decision = "block"
        fail_closed = True
    elif tier == 1:
        decision = "advisory"
        fail_closed = False
    elif (
        "missing_evidence" in blockers
        or "mandatory_regulatory_insufficient_data" in blockers
        or "policy_insufficient_data" in blockers
        or "control_not_applicable_missing_justification" in blockers
    ):
        decision = "insufficient_data"
        fail_closed = True
    elif "independent_approval_required" in blockers or "rollback_procedure_required" in blockers:
        decision = "require_human_review"
        fail_closed = True
    elif mode == "require_approval":
        decision = "require_human_review"
        fail_closed = False
    elif mode == "advisory":
        decision = "advisory"
        fail_closed = False
    else:
        decision = "allow"
        fail_closed = False

    traceability_chain = {
        "framework": {"code": framework_code or "UNMAPPED"},
        "requirement": {
            "reference": requirement_ref or "UNMAPPED",
            "source_verified": bool(regulatory_source_verified),
        },
        "control": {
            "code": control_code or "UNMAPPED",
            "applicable": bool(control_applicable),
            "soa_valid": soa_ok,
        },
        "organization_policy": {
            "policy_id": policy_id,
            "domain": domain,
            "is_mandatory": bool(is_mandatory),
            "enforcement_mode": mode,
            "condition_state": state_val.value,
            "scope_valid": service_scope_ok and env_scope_ok,
        },
        "incident": {
            "incident_id": incident_id,
            "category": incident_category,
            "priority": incident_priority,
            "soc_tier": soc_tier,
            "soc_tier_grants_action_tier": False,
            "emergency_requested": bool(is_emergency),
        },
        "action": {
            "action_code": action_code,
            "action_tier": tier,
            "target_asset_id": target_asset_id,
            "asset_scope_valid": asset_scope_ok,
            "is_destructive": bool(is_destructive),
            "has_rollback_procedure": bool(has_rollback_procedure),
            "has_independent_approval": bool(has_independent_approval),
        },
        "evidence": {
            "evidence_count": max(0, int(evidence_count)) if not isinstance(evidence_count, bool) else 0,
            "sufficient": not isinstance(evidence_count, bool) and evidence_count > 0,
            "audit_reference": audit_reference,
        },
    }

    rationale = (
        f"Obligation evaluation returned '{decision}' (compliance={compliance_state.value}) "
        f"with {len(blockers)} blocker(s)."
        if blockers
        else f"Obligation chain satisfied within exact policy scope (compliance={compliance_state.value})."
    )
    return PolicyObligationEvaluation(
        decision=decision,
        compliance_state=compliance_state,
        fail_closed=fail_closed,
        emergency_override_blocked=emergency_blocked,
        blockers=tuple(blockers),
        traceability_chain=traceability_chain,
        rationale=rationale,
    )
