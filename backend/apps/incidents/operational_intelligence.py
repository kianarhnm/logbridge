"""Pure-Python unified cross-incident Operational Intelligence engine.

Reuses structured outputs from LogBridge's existing incident, dependency, change,
and reliability components without introducing a duplicate engine or new models.

Non-negotiable honesty & safety invariants:
1. Correlation != causation: every related-incident match records structured reasons
   and explicitly sets `is_causation_asserted: False`.
2. Missing dependency/CMDB data returns `INSUFFICIENT_DATA`; never fabricates edges.
3. Explainable prioritization explicitly distinguishes FACT, CORRELATION,
   RECOMMENDATION, MISSING_DATA, and HYPOTHESIS.
4. Intelligence NEVER independently authorizes or executes remediation actions
   (`can_authorize_actions: False`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class KnowledgeTag(StrEnum):
    FACT = "FACT"
    CORRELATION = "CORRELATION"
    RECOMMENDATION = "RECOMMENDATION"
    MISSING_DATA = "MISSING_DATA"
    HYPOTHESIS = "HYPOTHESIS"


@dataclass(frozen=True, slots=True)
class IncidentSignalSnapshot:
    incident_id: str
    title: str
    status: str
    priority: str
    severity: str
    incident_category: str
    service_id: str | None = None
    service_name: str = ""
    environment_id: str | None = None
    asset_ids: frozenset[str] = field(default_factory=frozenset)
    canonical_modules: frozenset[str] = field(default_factory=frozenset)
    dependency_service_ids: frozenset[str] = field(default_factory=frozenset)
    failure_signatures: frozenset[str] = field(default_factory=frozenset)
    change_ids: frozenset[str] = field(default_factory=frozenset)
    occurred_at: datetime | None = None
    is_recurrence: bool = False
    reopened_count: int = 0


def correlate_related_incidents(
    target: IncidentSignalSnapshot,
    candidates: list[IncidentSignalSnapshot],
    *,
    window_hours: int = 72,
    max_results: int = 10,
) -> list[dict[str, Any]]:
    """Correlate incidents strictly from structured shared signals (never text-only)."""
    matches: list[dict[str, Any]] = []
    for cand in candidates:
        if cand.incident_id == target.incident_id:
            continue

        reasons: list[dict[str, str]] = []
        score = 0.0

        shared_assets = sorted(target.asset_ids & cand.asset_ids)
        if shared_assets:
            score += min(0.35, 0.20 + 0.05 * len(shared_assets))
            reasons.append(
                {
                    "type": "shared_asset",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Shares {len(shared_assets)} CMDB asset(s).",
                }
            )

        if target.service_id and cand.service_id and target.service_id == cand.service_id:
            score += 0.22
            reasons.append(
                {
                    "type": "shared_service",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Affects the same service ({target.service_name or target.service_id}).",
                }
            )

        shared_deps = sorted(target.dependency_service_ids & cand.dependency_service_ids)
        if shared_deps:
            score += min(0.18, 0.08 + 0.04 * len(shared_deps))
            reasons.append(
                {
                    "type": "shared_dependency",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Shares {len(shared_deps)} dependency service(s).",
                }
            )

        shared_modules = sorted(target.canonical_modules & cand.canonical_modules)
        if shared_modules:
            score += 0.08
            reasons.append(
                {
                    "type": "common_module",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Common operational module(s): {', '.join(shared_modules)}.",
                }
            )

        shared_sigs = sorted(target.failure_signatures & cand.failure_signatures)
        if shared_sigs:
            score += min(0.20, 0.12 + 0.04 * len(shared_sigs))
            reasons.append(
                {
                    "type": "failure_signature",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Shares {len(shared_sigs)} structured failure signature(s).",
                }
            )

        shared_changes = sorted(target.change_ids & cand.change_ids)
        if shared_changes:
            score += 0.18
            reasons.append(
                {
                    "type": "related_change",
                    "tag": KnowledgeTag.CORRELATION.value,
                    "detail": f"Linked to {len(shared_changes)} common change event(s).",
                }
            )

        if target.incident_category and target.incident_category == cand.incident_category:
            if score > 0:
                score += 0.05
                reasons.append(
                    {
                        "type": "same_classification",
                        "tag": KnowledgeTag.CORRELATION.value,
                        "detail": f"Same incident category: {target.incident_category}.",
                    }
                )

        if target.occurred_at is not None and cand.occurred_at is not None:
            same_tz_kind = (target.occurred_at.tzinfo is None) == (cand.occurred_at.tzinfo is None)
            if same_tz_kind:
                delta_hours = abs((target.occurred_at - cand.occurred_at).total_seconds()) / 3600.0
                if delta_hours <= float(window_hours) and score > 0:
                    score += 0.08
                    reasons.append(
                        {
                            "type": "time_window",
                            "tag": KnowledgeTag.CORRELATION.value,
                            "detail": f"Occurred within {delta_hours:.1f}h (window: {window_hours}h).",
                        }
                    )

        if score <= 0:
            continue

        matches.append(
            {
                "incident_id": cand.incident_id,
                "title": cand.title,
                "status": cand.status,
                "priority": cand.priority,
                "severity": cand.severity,
                "incident_category": cand.incident_category,
                "service_name": cand.service_name,
                "correlation_score": round(min(1.0, score), 2),
                "score_is_probability": False,
                "reasons": reasons,
                "is_causation_asserted": False,
                "knowledge_tag": KnowledgeTag.CORRELATION.value,
            }
        )

    matches.sort(key=lambda item: (-item["correlation_score"], item["incident_id"]))
    return matches[:max_results]


def summarize_dependency_impact(
    *,
    target_service_id: str | None,
    target_service_name: str,
    upstream_dependencies: list[dict[str, Any]],
    downstream_consumers: list[dict[str, Any]],
    has_dependency_graph_data: bool,
    linked_asset_count: int,
    cycle_detected: bool = False,
    max_depth_reached: int = 0,
) -> dict[str, Any]:
    """Summarize blast radius strictly from observed dependency engine output."""
    if not target_service_id:
        return {
            "status": "INSUFFICIENT_DATA",
            "knowledge_tag": KnowledgeTag.MISSING_DATA.value,
            "target_service_id": None,
            "target_service_name": "",
            "upstream_count": 0,
            "downstream_count": 0,
            "blast_radius_band": "UNKNOWN",
            "cycle_detected": False,
            "max_depth_reached": 0,
            "upstream_dependencies": [],
            "downstream_consumers": [],
            "critical_dependencies": [],
            "missing_data_warning": "Incident is not linked to a Service; blast radius cannot be computed.",
        }

    if not has_dependency_graph_data or (not upstream_dependencies and not downstream_consumers):
        return {
            "status": "INSUFFICIENT_DATA",
            "knowledge_tag": KnowledgeTag.MISSING_DATA.value,
            "target_service_id": target_service_id,
            "target_service_name": target_service_name,
            "upstream_count": len(upstream_dependencies),
            "downstream_count": len(downstream_consumers),
            "blast_radius_band": "UNKNOWN",
            "cycle_detected": cycle_detected,
            "max_depth_reached": max_depth_reached,
            "upstream_dependencies": upstream_dependencies,
            "downstream_consumers": downstream_consumers,
            "critical_dependencies": [],
            "missing_data_warning": (
                "No verified dependency graph edges exist in CMDB for this service. "
                "LogBridge does not invent unverified dependencies or assume zero impact."
            ),
        }

    critical_deps = [
        d
        for d in [*upstream_dependencies, *downstream_consumers]
        if (d.get("dependency_type") or "").lower() == "hard"
        or (d.get("criticality") or "").lower() in {"critical", "tier_0", "tier_1", "high"}
    ]
    total_downstream = len(downstream_consumers)
    if total_downstream >= 5 or len(critical_deps) >= 3:
        band = "WIDE"
    elif total_downstream >= 2 or len(critical_deps) >= 1:
        band = "MODERATE"
    elif total_downstream == 1:
        band = "LOCALIZED"
    else:
        band = "ISOLATED"

    return {
        "status": "COMPUTED",
        "knowledge_tag": KnowledgeTag.FACT.value,
        "target_service_id": target_service_id,
        "target_service_name": target_service_name,
        "upstream_count": len(upstream_dependencies),
        "downstream_count": total_downstream,
        "linked_asset_count": linked_asset_count,
        "blast_radius_band": band,
        "cycle_detected": cycle_detected,
        "max_depth_reached": max_depth_reached,
        "upstream_dependencies": upstream_dependencies[:15],
        "downstream_consumers": downstream_consumers[:15],
        "critical_dependencies": critical_deps[:10],
        "missing_data_warning": (
            None
            if linked_asset_count > 0
            else "No CMDB assets linked directly to this incident; asset-level exposure is incomplete."
        ),
    }


def compute_explainable_prioritization(
    *,
    severity: str,
    current_priority: str,
    risk_level: str,
    incident_category: str,
    blast_radius_band: str,
    recurrence_count: int,
    reopened_count: int,
    related_change_count: int,
    policy_violation_count: int,
    insufficient_policy_count: int,
    evidence_count: int,
    linked_asset_count: int,
    has_dependency_data: bool,
) -> dict[str, Any]:
    """Compute explainable prioritization without ever granting action authorization."""
    factors: list[dict[str, str]] = []
    missing: list[str] = []
    recommendations: list[dict[str, str]] = []
    score = 0

    sev = (severity or "").strip().lower()
    if sev in {"critical", "fatal"}:
        score += 35
        factors.append({"factor": "severity", "tag": KnowledgeTag.FACT.value, "detail": f"Severity is {sev.upper()}."})
    elif sev in {"error", "high"}:
        score += 22
        factors.append({"factor": "severity", "tag": KnowledgeTag.FACT.value, "detail": f"Severity is {sev.upper()}."})
    elif sev in {"warning", "medium"}:
        score += 12
        factors.append({"factor": "severity", "tag": KnowledgeTag.FACT.value, "detail": f"Severity is {sev.upper()}."})

    if risk_level == "CRITICAL":
        score += 25
        factors.append({"factor": "risk", "tag": KnowledgeTag.FACT.value, "detail": "Incident risk is CRITICAL."})
    elif risk_level == "HIGH":
        score += 16
        factors.append({"factor": "risk", "tag": KnowledgeTag.FACT.value, "detail": "Incident risk is HIGH."})
    elif risk_level == "INSUFFICIENT_DATA":
        missing.append("Complete CIA impact and likelihood inputs for incident risk assessment.")

    if blast_radius_band == "WIDE":
        score += 20
        factors.append({"factor": "dependency_impact", "tag": KnowledgeTag.FACT.value, "detail": "Wide downstream dependency blast radius."})
    elif blast_radius_band == "MODERATE":
        score += 10
        factors.append({"factor": "dependency_impact", "tag": KnowledgeTag.FACT.value, "detail": "Moderate downstream dependency blast radius."})
    elif not has_dependency_data:
        missing.append("CMDB dependency graph edges are missing.")

    if recurrence_count > 0 or reopened_count > 0:
        score += min(15, recurrence_count * 5 + reopened_count * 4)
        factors.append(
            {
                "factor": "recurrence",
                "tag": KnowledgeTag.CORRELATION.value,
                "detail": f"Observed {recurrence_count} recurrence link(s) and {reopened_count} reopen(s); recurrence != proven root cause.",
            }
        )
        recommendations.append(
            {
                "action": "Investigate systemic recurrence pattern",
                "tag": KnowledgeTag.RECOMMENDATION.value,
                "rationale": "Repeated failures suggest validating prior remediation effectiveness.",
            }
        )

    if related_change_count > 0:
        factors.append(
            {
                "factor": "change_correlation",
                "tag": KnowledgeTag.HYPOTHESIS.value,
                "detail": f"{related_change_count} change event(s) correlated temporally (hypothesis only; causation not proven).",
            }
        )
        recommendations.append(
            {
                "action": "Review correlated change events",
                "tag": KnowledgeTag.RECOMMENDATION.value,
                "rationale": "Verify whether deployment or config changes contributed without assuming causation.",
            }
        )

    if policy_violation_count > 0:
        score += 18
        factors.append(
            {
                "factor": "policy_exposure",
                "tag": KnowledgeTag.FACT.value,
                "detail": f"{policy_violation_count} policy evaluation(s) reported NOT_MET.",
            }
        )
    if insufficient_policy_count > 0:
        missing.append(f"{insufficient_policy_count} policy evaluation(s) have INSUFFICIENT_DATA.")
    if evidence_count == 0:
        missing.append("No incident evidence items or sanitized shares attached.")
        recommendations.append(
            {
                "action": "Collect initial diagnostic evidence",
                "tag": KnowledgeTag.RECOMMENDATION.value,
                "rationale": "Evidence is required for risk confidence and closure verification.",
            }
        )
    if linked_asset_count == 0:
        missing.append("No CMDB assets linked to this incident.")

    if score >= 65:
        recommended_priority = "p1"
    elif score >= 40:
        recommended_priority = "p2"
    elif score >= 20:
        recommended_priority = "p3"
    else:
        recommended_priority = "p4"

    l3_recommended = (
        recommended_priority == "p1"
        or risk_level == "CRITICAL"
        or (
            incident_category in {"security", "privacy", "compliance", "hybrid"}
            and (policy_violation_count > 0 or blast_radius_band in {"WIDE", "MODERATE"})
        )
    )
    if l3_recommended:
        recommendations.append(
            {
                "action": "Escalate for SOC L3 review",
                "tag": KnowledgeTag.RECOMMENDATION.value,
                "rationale": "High risk, wide blast radius, or sensitive policy exposure warrants L3 oversight (does NOT auto-grant Tier 4 execution).",
            }
        )

    confidence = "HIGH" if not missing else ("MEDIUM" if len(missing) <= 2 else "LOW")
    return {
        "current_priority": current_priority,
        "recommended_priority": recommended_priority,
        "priority_score": min(100, score),
        "risk_level": risk_level,
        "evidence_confidence": confidence,
        "confidence_is_probability": False,
        "confidence_note": "Qualitative data-completeness indicator only, not a statistical probability.",
        "contributing_factors": factors,
        "missing_information": missing,
        "recommended_next_steps": recommendations,
        "l3_review_recommended": l3_recommended,
        "can_authorize_actions": False,
        "reasoning": (
            f"Derived priority {recommended_priority.upper()} (score {min(100, score)}/100) "
            f"from {len(factors)} observed/correlated factor(s) with {confidence} evidence confidence."
        ),
    }


def build_operational_intelligence_bundle(
    *,
    target: IncidentSignalSnapshot,
    candidates: list[IncidentSignalSnapshot],
    dependency_impact: dict[str, Any],
    risk_level: str,
    recurrence_items: list[dict[str, Any]],
    related_changes: list[dict[str, Any]],
    policy_violation_count: int,
    insufficient_policy_count: int,
    evidence_count: int,
) -> dict[str, Any]:
    """Assemble unified Operational Intelligence payload with explicit knowledge tags."""
    related_incidents = correlate_related_incidents(target, candidates)
    prioritization = compute_explainable_prioritization(
        severity=target.severity,
        current_priority=target.priority,
        risk_level=risk_level,
        incident_category=target.incident_category,
        blast_radius_band=dependency_impact.get("blast_radius_band", "UNKNOWN"),
        recurrence_count=len(recurrence_items),
        reopened_count=target.reopened_count,
        related_change_count=len(related_changes),
        policy_violation_count=policy_violation_count,
        insufficient_policy_count=insufficient_policy_count,
        evidence_count=evidence_count,
        linked_asset_count=len(target.asset_ids),
        has_dependency_data=dependency_impact.get("status") == "COMPUTED",
    )
    return {
        "incident_id": target.incident_id,
        "prioritization": prioritization,
        "related_incidents": related_incidents,
        "dependency_impact": dependency_impact,
        "recurrence_summary": {
            "count": len(recurrence_items),
            "reopened_count": target.reopened_count,
            "items": recurrence_items[:10],
            "note": "Observed recurrence indicates a repeated pattern; it does NOT assert proven root cause.",
            "knowledge_tag": KnowledgeTag.CORRELATION.value,
        },
        "change_correlation": {
            "count": len(related_changes),
            "items": related_changes[:10],
            "note": "Temporal change correlation is a hypothesis until verified with diagnostic evidence.",
            "knowledge_tag": KnowledgeTag.HYPOTHESIS.value,
        },
        "policy_exposure": {
            "not_met_count": policy_violation_count,
            "insufficient_data_count": insufficient_policy_count,
            "knowledge_tag": KnowledgeTag.FACT.value,
        },
        "invariants": {
            "can_authorize_actions": False,
            "is_causation_asserted": False,
            "simulated_is_executed": False,
            "fabricates_dependencies": False,
        },
    }
