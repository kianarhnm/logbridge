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
from datetime import datetime, timezone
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
    now = at_time or datetime.now(tz=timezone.utc)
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
    now = at_time or datetime.now(tz=timezone.utc)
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
