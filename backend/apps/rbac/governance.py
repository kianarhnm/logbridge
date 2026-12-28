"""Orthogonal SOC Responsibility Tiers and Action Authorization Tiers.

SOC Tiers (L1, L2, L3) represent operational responsibility and escalation ownership.
Action Authorization Tiers (1-5) independently govern whether an action may be
recommended, auto-executed, human-approved, L3-executed, or unconditionally prohibited.

CRITICAL INVARIANTS:
- SOC L3 ownership NEVER automatically grants Tier 4 execution permission.
- Tier 5 (PROHIBITED) is unconditionally blocked for ALL roles, including org owners,
  platform admins, SOC L3, and emergency policies.
- Separation of duties (SoD) requires approver_id != requester_id for Tier 3 and Tier 4.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Any


class SOCTier(StrEnum):
    UNASSIGNED = "unassigned"
    L1 = "l1"
    L2 = "l2"
    L3 = "l3"


class ActionAuthorizationTier(IntEnum):
    RECOMMENDED = 1
    AUTO_AUTHORIZED = 2
    HUMAN_APPROVED = 3
    L3_ONLY = 4
    PROHIBITED = 5


SOC_TIER_ORDER: dict[str, int] = {
    SOCTier.UNASSIGNED.value: 0,
    SOCTier.L1.value: 1,
    SOCTier.L2.value: 2,
    SOCTier.L3.value: 3,
}

# Explicit permission requirements for each action tier (Tier 5 intentionally has NONE).
ACTION_TIER_REQUIRED_PERMISSION: dict[ActionAuthorizationTier, str | None] = {
    ActionAuthorizationTier.RECOMMENDED: "action.tier.propose",
    ActionAuthorizationTier.AUTO_AUTHORIZED: "action.tier.auto_execute",
    ActionAuthorizationTier.HUMAN_APPROVED: "action.tier.approve",
    ActionAuthorizationTier.L3_ONLY: "action.tier.l3_execute",
    ActionAuthorizationTier.PROHIBITED: None,
}


@dataclass(frozen=True, slots=True)
class ActionAuthorizationDecision:
    allowed: bool
    reason_code: str
    message: str
    tier: ActionAuthorizationTier
    requires_human_approval: bool
    requires_l3_tier: bool
    requires_sod: bool


def evaluate_action_authorization(
    *,
    action_tier: int | ActionAuthorizationTier,
    actor_soc_tier: str,
    actor_permissions: set[str] | frozenset[str],
    actor_id: Any = None,
    requester_id: Any = None,
    has_explicit_approval: bool = False,
    approver_id: Any = None,
    is_within_policy_scope: bool = False,
    policy_allows_auto_execution: bool = False,
    is_emergency: bool = False,
    violates_mandatory_regulatory: bool = False,
    is_platform_admin: bool = False,
    is_org_owner: bool = False,
) -> ActionAuthorizationDecision:
    """Evaluate action execution eligibility independently of SOC tier seniority."""
    tier = ActionAuthorizationTier(int(action_tier))

    # Invariant 1: Mandatory legal/regulatory requirements can NEVER be bypassed.
    if violates_mandatory_regulatory:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="mandatory_regulatory_block",
            message="Blocked: mandatory legal or regulatory requirements cannot be bypassed (even during emergencies).",
            tier=tier,
            requires_human_approval=False,
            requires_l3_tier=False,
            requires_sod=False,
        )

    # Invariant 2: Tier 5 Prohibited is impossible for every role, owner, admin, or emergency.
    if tier == ActionAuthorizationTier.PROHIBITED:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="action_tier_prohibited",
            message="Blocked: Tier 5 actions are unconditionally prohibited for all roles.",
            tier=tier,
            requires_human_approval=False,
            requires_l3_tier=False,
            requires_sod=False,
        )

    if tier == ActionAuthorizationTier.RECOMMENDED:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="action_recommended_only",
            message="Tier 1 actions are recommendation-only and cannot be executed automatically or directly.",
            tier=tier,
            requires_human_approval=False,
            requires_l3_tier=False,
            requires_sod=False,
        )

    if not is_within_policy_scope:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="outside_policy_scope",
            message="Blocked: action target is outside the approved policy scope.",
            tier=tier,
            requires_human_approval=tier >= ActionAuthorizationTier.HUMAN_APPROVED,
            requires_l3_tier=tier == ActionAuthorizationTier.L3_ONLY,
            requires_sod=tier >= ActionAuthorizationTier.HUMAN_APPROVED,
        )

    if tier == ActionAuthorizationTier.AUTO_AUTHORIZED:
        if not policy_allows_auto_execution:
            return ActionAuthorizationDecision(
                allowed=False,
                reason_code="auto_execution_not_preauthorized",
                message="Blocked: Tier 2 auto-execution requires an active pre-authorized policy.",
                tier=tier,
                requires_human_approval=True,
                requires_l3_tier=False,
                requires_sod=False,
            )
        return ActionAuthorizationDecision(
            allowed=True,
            reason_code="auto_authorized_in_scope",
            message="Allowed: action is explicitly pre-authorized within approved policy scope.",
            tier=tier,
            requires_human_approval=False,
            requires_l3_tier=False,
            requires_sod=False,
        )

    if tier == ActionAuthorizationTier.HUMAN_APPROVED:
        if not has_explicit_approval or approver_id is None:
            return ActionAuthorizationDecision(
                allowed=False,
                reason_code="human_approval_required",
                message="Blocked: Tier 3 actions require explicit authorized human approval.",
                tier=tier,
                requires_human_approval=True,
                requires_l3_tier=False,
                requires_sod=True,
            )
        if requester_id is not None and str(approver_id) == str(requester_id):
            return ActionAuthorizationDecision(
                allowed=False,
                reason_code="sod_self_approval_forbidden",
                message="Blocked: separation of duties prohibits the requester from approving their own action.",
                tier=tier,
                requires_human_approval=True,
                requires_l3_tier=False,
                requires_sod=True,
            )
        if "action.tier.approve" not in actor_permissions:
            return ActionAuthorizationDecision(
                allowed=False,
                reason_code="missing_tier3_permission",
                message="Blocked: actor lacks explicit 'action.tier.approve' permission.",
                tier=tier,
                requires_human_approval=True,
                requires_l3_tier=False,
                requires_sod=True,
            )
        return ActionAuthorizationDecision(
            allowed=True,
            reason_code="tier3_human_approved",
            message="Allowed: Tier 3 action approved independently within policy scope.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=False,
            requires_sod=True,
        )

    # Tier 4: L3-only requires BOTH L3 SOC tier AND separate action.tier.l3_execute permission AND independent approval.
    normalized_soc = (actor_soc_tier or "").strip().lower()
    if normalized_soc != SOCTier.L3.value:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="soc_l3_required",
            message="Blocked: Tier 4 actions require SOC L3 responsibility.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=True,
            requires_sod=True,
        )
    if "action.tier.l3_execute" not in actor_permissions:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="missing_tier4_permission",
            message="Blocked: SOC L3 tier alone does not grant Tier 4 execution; 'action.tier.l3_execute' is required.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=True,
            requires_sod=True,
        )
    if not has_explicit_approval or approver_id is None:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="tier4_approval_required",
            message="Blocked: Tier 4 actions require explicit independent approval.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=True,
            requires_sod=True,
        )
    if requester_id is not None and str(approver_id) == str(requester_id):
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="sod_self_approval_forbidden",
            message="Blocked: separation of duties prohibits the requester from approving their own Tier 4 action.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=True,
            requires_sod=True,
        )
    if actor_id is not None and str(approver_id) == str(actor_id) and requester_id is None:
        return ActionAuthorizationDecision(
            allowed=False,
            reason_code="sod_self_approval_forbidden",
            message="Blocked: Tier 4 execution requires independent approval.",
            tier=tier,
            requires_human_approval=True,
            requires_l3_tier=True,
            requires_sod=True,
        )
    return ActionAuthorizationDecision(
        allowed=True,
        reason_code="tier4_l3_authorized",
        message="Allowed: SOC L3 actor holds explicit Tier 4 permission and independent approval.",
        tier=tier,
        requires_human_approval=True,
        requires_l3_tier=True,
        requires_sod=True,
    )
