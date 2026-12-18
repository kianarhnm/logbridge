"""Pure-Python deterministic evidence evaluation for Change Impact Analysis.

Zero Django imports so mathematical comparison, threshold rules, and epistemic
classification remain isolated, reproducible, and independently testable.

Epistemic discipline:
- Never assert causation ("caused by").
- Use strictly four non-causal association levels:
  `strongly_associated`, `potentially_related`, `temporally_correlated`,
  `insufficient_evidence`.
- Separate `observed_facts`, `temporal_correlations`, `potential_relationships`,
  and `unverified_hypotheses`.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

STRONGLY_ASSOCIATED = "strongly_associated"
POTENTIALLY_RELATED = "potentially_related"
TEMPORALLY_CORRELATED = "temporally_correlated"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"

TEMPORAL_BEFORE = "before"
TEMPORAL_DURING = "during"
TEMPORAL_AFTER = "after"

SLO_STATUS_RANK: dict[str, int] = {
    "healthy": 0,
    "warning": 1,
    "breaching": 2,
    "exhausted": 3,
}

# Deterministic degradation thresholds (documented in CHANGE_IMPACT_ANALYSIS.md)
ERROR_RATE_ABS_DEGRADE_PP = 1.0
ERROR_RATE_REL_DEGRADE_PCT = 50.0
ERROR_RATE_REL_MIN_ABS_PP = 0.5
LATENCY_P95_ABS_DEGRADE_MS = 50.0
LATENCY_P95_REL_DEGRADE_PCT = 25.0
SLO_BUDGET_JUMP_PP = 5.0


def _finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, int | float):
        return None
    num = float(value)
    return num if math.isfinite(num) else None


def build_metric_delta(
    *,
    baseline_value: float | None,
    post_value: float | None,
    baseline_status: str,
    post_status: str,
    baseline_source: str,
    post_source: str,
    unit: str,
    lower_is_better: bool | None,
    note: str = "",
) -> dict[str, Any]:
    """Compare baseline vs. post-change metric without fabricating missing values."""
    base_num = _finite_float(baseline_value)
    post_num = _finite_float(post_value)
    comparable = (
        baseline_status == "available"
        and post_status == "available"
        and base_num is not None
        and post_num is not None
    )
    delta: float | None = None
    delta_pct: float | None = None
    direction = "unavailable"
    if comparable and base_num is not None and post_num is not None:
        delta = round(post_num - base_num, 4)
        if base_num > 0.0:
            delta_pct = round(((post_num - base_num) / base_num) * 100.0, 2)
        if abs(delta) < 1e-6:
            direction = "unchanged"
        elif lower_is_better is True:
            direction = "degraded" if delta > 0 else "improved"
        elif lower_is_better is False:
            direction = "improved" if delta > 0 else "degraded"
        else:
            direction = "increased" if delta > 0 else "decreased"

    return {
        "status": "comparable" if comparable else ("partial" if (base_num is not None or post_num is not None) else "unavailable"),
        "unit": unit,
        "baseline": round(base_num, 4) if base_num is not None else None,
        "post": round(post_num, 4) if post_num is not None else None,
        "delta": delta,
        "delta_pct": delta_pct,
        "direction": direction,
        "baseline_status": baseline_status,
        "post_status": post_status,
        "baseline_source": baseline_source,
        "post_source": post_source,
        "note": note,
    }


def _make_evidence(
    *,
    code: str,
    message: str,
    source: str,
    service_id: str | None = None,
    service_slug: str | None = None,
    environment_id: str | None = None,
    required_permission: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "source": source,
        "service_id": service_id,
        "service_slug": service_slug,
        "environment_id": environment_id,
        "required_permission": required_permission,
        "timestamp": timestamp,
    }


def classify_change_impact(
    *,
    change_title: str,
    change_type: str,
    started_at_iso: str,
    direct_services: list[dict[str, Any]],
    dependent_services: list[dict[str, Any]],
    telemetry_comparison: dict[str, Any],
    alerts: list[dict[str, Any]],
    incidents: list[dict[str, Any]],
    slo_impacts: list[dict[str, Any]],
    concurrent_changes: list[dict[str, Any]],
    telemetry_permitted: bool,
    baseline_window_minutes: int,
    post_window_minutes: int,
) -> dict[str, Any]:
    """Deterministically evaluate evidence and assign a non-causal association level."""
    observed_facts: list[dict[str, Any]] = []
    temporal_correlations: list[dict[str, Any]] = []
    potential_relationships: list[dict[str, Any]] = []
    unverified_hypotheses: list[dict[str, Any]] = []
    limitations: list[str] = []

    observed_facts.append(
        _make_evidence(
            code="change_registered",
            message=(
                f"Change '{change_title}' ({change_type}) started at {started_at_iso} "
                f"targeting {len(direct_services)} directly affected service(s) "
                f"with {len(dependent_services)} downstream dependent service(s) visible."
            ),
            source="change_registry",
            timestamp=started_at_iso,
        )
    )

    err_cmp = telemetry_comparison.get("error_rate_pct") or {}
    avail_cmp = telemetry_comparison.get("availability_pct") or {}
    lat_cmp = telemetry_comparison.get("latency_p95_ms") or {}
    traf_cmp = telemetry_comparison.get("traffic_count") or {}

    has_any_telemetry = any(
        cmp_obj.get("status") in {"comparable", "partial"}
        for cmp_obj in (err_cmp, lat_cmp, traf_cmp)
    )
    has_comparable_telemetry = any(
        cmp_obj.get("status") == "comparable"
        for cmp_obj in (err_cmp, lat_cmp, traf_cmp)
    )

    if not telemetry_permitted:
        limitations.append(
            "Actor lacks telemetry read permissions on target environments; metric and log comparisons were omitted."
        )
    elif not has_any_telemetry:
        observed_facts.append(
            _make_evidence(
                code="telemetry_absent",
                message=(
                    f"No telemetry samples were recorded across the {baseline_window_minutes}m baseline "
                    f"or {post_window_minutes}m post-change window."
                ),
                source="telemetry",
            )
        )
        limitations.append(
            "No telemetry data was observed in the evaluated windows; missing data is not treated as healthy or degraded."
        )
    elif not has_comparable_telemetry:
        limitations.append(
            "Only one side (baseline or post-change) contained telemetry samples; deltas cannot be computed reliably."
        )

    # Track independent degradation dimensions
    degraded_dimensions: set[str] = set()
    strong_direct_signals = 0
    weak_signals = 0

    # 1. Error rate & derived availability
    err_delta = _finite_float(err_cmp.get("delta"))
    err_delta_pct = _finite_float(err_cmp.get("delta_pct"))
    if err_cmp.get("status") == "comparable" and err_delta is not None:
        observed_facts.append(
            _make_evidence(
                code="error_rate_observed",
                message=(
                    f"Observed error rate moved from {err_cmp['baseline']}% (baseline) "
                    f"to {err_cmp['post']}% (post-change), delta {err_delta:+.2f} pp."
                ),
                source="telemetry",
                required_permission="telemetry",
            )
        )
        if err_delta >= ERROR_RATE_ABS_DEGRADE_PP or (
            err_delta >= ERROR_RATE_REL_MIN_ABS_PP
            and err_delta_pct is not None
            and err_delta_pct >= ERROR_RATE_REL_DEGRADE_PCT
        ):
            degraded_dimensions.add("error_rate")
            if err_delta >= 5.0:
                strong_direct_signals += 1
            else:
                weak_signals += 1
            temporal_correlations.append(
                _make_evidence(
                    code="error_rate_increase_post_change",
                    message=(
                        f"Error rate increased by {err_delta:+.2f} pp within the {post_window_minutes}m "
                        "post-change window compared to baseline."
                    ),
                    source="telemetry",
                    required_permission="telemetry",
                )
            )
        if avail_cmp.get("status") == "comparable" and _finite_float(avail_cmp.get("delta")) is not None:
            avail_delta = float(avail_cmp["delta"])
            observed_facts.append(
                _make_evidence(
                    code="availability_derived_observed",
                    message=(
                        f"Availability (derived as 100% minus observed error rate) shifted from "
                        f"{avail_cmp['baseline']}% to {avail_cmp['post']}% ({avail_delta:+.2f} pp)."
                    ),
                    source="telemetry",
                    required_permission="telemetry",
                )
            )

    # 2. Latency P95
    lat_delta = _finite_float(lat_cmp.get("delta"))
    lat_delta_pct = _finite_float(lat_cmp.get("delta_pct"))
    if lat_cmp.get("status") == "comparable" and lat_delta is not None:
        observed_facts.append(
            _make_evidence(
                code="latency_p95_observed",
                message=(
                    f"Observed P95 latency moved from {lat_cmp['baseline']} ms to "
                    f"{lat_cmp['post']} ms ({lat_delta:+.2f} ms)."
                ),
                source="telemetry",
                required_permission="telemetry",
            )
        )
        if (
            lat_delta >= LATENCY_P95_ABS_DEGRADE_MS
            and lat_delta_pct is not None
            and lat_delta_pct >= LATENCY_P95_REL_DEGRADE_PCT
        ):
            degraded_dimensions.add("latency")
            if lat_delta_pct >= 100.0 and lat_delta >= 200.0:
                strong_direct_signals += 1
            else:
                weak_signals += 1
            temporal_correlations.append(
                _make_evidence(
                    code="latency_p95_increase_post_change",
                    message=(
                        f"P95 latency increased by {lat_delta:+.2f} ms ({lat_delta_pct:+.1f}%) "
                        f"within the {post_window_minutes}m post-change window."
                    ),
                    source="telemetry",
                    required_permission="telemetry",
                )
            )

    # Traffic (context fact only — spikes/drops are confounders, not direct faults alone)
    traf_delta = _finite_float(traf_cmp.get("delta"))
    traf_delta_pct = _finite_float(traf_cmp.get("delta_pct"))
    if traf_cmp.get("status") == "comparable" and traf_delta is not None:
        observed_facts.append(
            _make_evidence(
                code="traffic_observed",
                message=(
                    f"Observed traffic volume changed from {traf_cmp['baseline']} to "
                    f"{traf_cmp['post']} ({traf_delta:+.2f})."
                ),
                source="telemetry",
                required_permission="telemetry",
            )
        )
        if traf_delta_pct is not None and abs(traf_delta_pct) >= 50.0:
            unverified_hypotheses.append(
                _make_evidence(
                    code="traffic_shift_confounder",
                    message=(
                        f"Traffic volume shifted by {traf_delta_pct:+.1f}% during the post-change window; "
                        "external traffic changes rather than the change itself could contribute to observed anomalies."
                    ),
                    source="telemetry",
                    required_permission="telemetry",
                )
            )

    # 3. Alerts in post-change window
    direct_alerts = [a for a in alerts if a.get("impact_scope") == "direct"]
    dependent_alerts = [a for a in alerts if a.get("impact_scope") != "direct"]
    if alerts:
        degraded_dimensions.add("alerts")
        severe_direct_alerts = [
            a for a in direct_alerts if a.get("severity") in {"error", "critical"}
        ]
        if severe_direct_alerts:
            strong_direct_signals += 1
        else:
            weak_signals += 1
        for alert in alerts[:12]:
            svc_slug = alert.get("service_slug") or ""
            scope_lbl = "directly affected" if alert.get("impact_scope") == "direct" else "dependent"
            observed_facts.append(
                _make_evidence(
                    code="alert_observed_in_window",
                    message=(
                        f"Alert '{alert.get('title')}' ({alert.get('severity')}) fired on {scope_lbl} "
                        f"service '{svc_slug}' at {alert.get('detected_at')}."
                    ),
                    source="alerts",
                    service_id=alert.get("service_id"),
                    service_slug=svc_slug,
                    environment_id=alert.get("environment_id"),
                    required_permission="alerts.view",
                    timestamp=alert.get("detected_at"),
                )
            )
        temporal_correlations.append(
            _make_evidence(
                code="alerts_temporal_overlap",
                message=(
                    f"{len(alerts)} alert(s) detected in the post-change window "
                    f"({len(direct_alerts)} on directly affected services, {len(dependent_alerts)} on dependents)."
                ),
                source="alerts",
                required_permission="alerts.view",
            )
        )
        if dependent_alerts:
            potential_relationships.append(
                _make_evidence(
                    code="dependent_service_alerts",
                    message=(
                        f"{len(dependent_alerts)} alert(s) appeared on downstream dependent service(s); "
                        "investigate dependency paths for possible propagation."
                    ),
                    source="dependencies",
                    required_permission="alerts.view",
                )
            )

    # 4. Incidents in post-change window or explicitly linked
    direct_incidents = [i for i in incidents if i.get("impact_scope") == "direct"]
    dependent_incidents = [i for i in incidents if i.get("impact_scope") != "direct"]
    severe_direct_incident = any(
        (i.get("severity") == "critical" or i.get("priority") in {"P1", "P2"})
        for i in direct_incidents
    )
    if incidents:
        degraded_dimensions.add("incidents")
        if severe_direct_incident:
            strong_direct_signals += 1
        else:
            weak_signals += 1
        for inc in incidents[:12]:
            svc_slug = inc.get("service_slug") or ""
            link_note = " (explicitly linked)" if inc.get("explicitly_linked") else ""
            observed_facts.append(
                _make_evidence(
                    code="incident_observed_in_window",
                    message=(
                        f"Incident '{inc.get('title')}' [{inc.get('priority')}/{inc.get('severity')}] "
                        f"on '{svc_slug}' at {inc.get('first_detected_at')}{link_note}."
                    ),
                    source="incidents",
                    service_id=inc.get("service_id"),
                    service_slug=svc_slug,
                    environment_id=inc.get("environment_id"),
                    required_permission="incident.view",
                    timestamp=inc.get("first_detected_at"),
                )
            )
        temporal_correlations.append(
            _make_evidence(
                code="incidents_temporal_overlap",
                message=(
                    f"{len(incidents)} incident(s) overlap the post-change window or are explicitly linked "
                    f"({len(direct_incidents)} direct, {len(dependent_incidents)} dependent)."
                ),
                source="incidents",
                required_permission="incident.view",
            )
        )
        if direct_incidents and (direct_alerts or "error_rate" in degraded_dimensions or "latency" in degraded_dimensions):
            potential_relationships.append(
                _make_evidence(
                    code="multi_signal_direct_incident",
                    message=(
                        "Direct-service incident(s) coincide with degraded telemetry or alerts on "
                        "the changed service(s) within the same post-change window."
                    ),
                    source="incidents",
                    required_permission="incident.view",
                )
            )
        if dependent_incidents:
            potential_relationships.append(
                _make_evidence(
                    code="dependent_service_incidents",
                    message=(
                        f"{len(dependent_incidents)} incident(s) occurred on downstream dependent service(s) "
                        "connected to the changed service(s)."
                    ),
                    source="dependencies",
                    required_permission="incident.view",
                )
            )

    # 5. SLO regressions
    slo_regressions = [s for s in slo_impacts if s.get("regressed")]
    direct_slo_regression = any(s.get("impact_scope") == "direct" for s in slo_regressions)
    if slo_regressions:
        degraded_dimensions.add("slos")
        if direct_slo_regression:
            strong_direct_signals += 1
        else:
            weak_signals += 1
        for slo in slo_regressions[:12]:
            svc_slug = slo.get("service_slug") or ""
            observed_facts.append(
                _make_evidence(
                    code="slo_regression_observed",
                    message=(
                        f"SLO '{slo.get('slo_name')}' on '{svc_slug}' shifted from "
                        f"'{slo.get('baseline_status') or 'none'}' to '{slo.get('post_status')}'."
                    ),
                    source="slos",
                    service_id=slo.get("service_id"),
                    service_slug=svc_slug,
                    environment_id=slo.get("environment_id"),
                    required_permission="slo.view",
                    timestamp=slo.get("post_evaluated_at"),
                )
            )
        potential_relationships.append(
            _make_evidence(
                code="slo_budget_regression",
                message=(
                    f"{len(slo_regressions)} SLO(s) experienced status degradation or accelerated "
                    "error-budget consumption after the change started."
                ),
                source="slos",
                required_permission="slo.view",
            )
        )

    # Dependency blast-radius note (hard vs soft/async)
    hard_dependents = [d for d in dependent_services if d.get("dependency_type") == "hard"]
    if hard_dependents and degraded_dimensions:
        potential_relationships.append(
            _make_evidence(
                code="hard_dependency_exposure",
                message=(
                    f"{len(hard_dependents)} downstream service(s) declare a 'hard' dependency "
                    "on the changed service(s); verify their health independently."
                ),
                source="dependencies",
            )
        )

    # Concurrent-change confounders
    if concurrent_changes:
        titles = ", ".join(f"'{c['title']}'" for c in concurrent_changes[:3])
        extra = f" (+{len(concurrent_changes) - 3} more)" if len(concurrent_changes) > 3 else ""
        unverified_hypotheses.append(
            _make_evidence(
                code="concurrent_changes_confounder",
                message=(
                    f"{len(concurrent_changes)} other change(s) overlapped the evaluation window "
                    f"({titles}{extra}); observed symptoms may belong to a concurrent change or interaction."
                ),
                source="change_registry",
            )
        )
        limitations.append(
            "Overlapping changes occurred in the same evaluation window, reducing attribution specificity."
        )

    # Standard non-causal verification hypotheses whenever degradation exists
    if degraded_dimensions:
        unverified_hypotheses.append(
            _make_evidence(
                code="correlation_not_causation",
                message=(
                    "Temporal overlap and dependency proximity do not prove causation. "
                    "Confirm with release diffs, deployment logs, trace errors, or a controlled rollback test."
                ),
                source="methodology",
            )
        )
        if not direct_services:
            limitations.append("No directly affected services were visible to the current scope.")
        else:
            unverified_hypotheses.append(
                _make_evidence(
                    code="rollback_verification_candidate",
                    message=(
                        "If service impact is ongoing, validate whether reverting the change or "
                        "isolating the modified configuration restores baseline metrics."
                    ),
                    source="methodology",
                )
            )
    else:
        unverified_hypotheses.append(
            _make_evidence(
                code="delayed_impact_possible",
                message=(
                    "Absence of immediate degradation does not rule out latent defects (e.g., slow "
                    "memory leaks, batch jobs, or cached paths outside the evaluated post-change window)."
                ),
                source="methodology",
            )
        )

    limitations.append(
        "This engine uses deterministic rule-based comparison over persisted LogBridge records; "
        "it does not run automated causal inference or observe unmonitored external dependencies."
    )

    # Classification & bounded transparent confidence score
    has_any_signal = bool(has_any_telemetry or alerts or incidents or slo_impacts)
    dim_count = len(degraded_dimensions)

    if not has_any_signal:
        association_level = INSUFFICIENT_EVIDENCE
        confidence_score: float | None = None
        summary = (
            "Insufficient evidence: no telemetry, alerts, incidents, or SLO snapshots were "
            "observed in the evaluated baseline and post-change windows."
        )
    elif dim_count == 0:
        association_level = INSUFFICIENT_EVIDENCE
        confidence_score = None
        summary = (
            "No degradation observed within the evaluated post-change window; available signals "
            "remained stable or improved. Insufficient evidence of negative impact."
        )
    elif (
        (dim_count >= 3 and strong_direct_signals >= 1)
        or (dim_count >= 2 and (severe_direct_incident or (direct_slo_regression and strong_direct_signals >= 2)))
    ):
        association_level = STRONGLY_ASSOCIATED
        raw_score = min(0.92, 0.72 + (dim_count - 2) * 0.06 + min(strong_direct_signals, 3) * 0.04)
        if concurrent_changes:
            raw_score = max(0.65, raw_score - 0.1)
        confidence_score = round(raw_score, 2)
        summary = (
            f"Strongly associated (non-causal): {dim_count} independent signal dimension(s) "
            f"({', '.join(sorted(degraded_dimensions))}) degraded after the change started, "
            "including direct-service impact. Manual root-cause verification is still required."
        )
    elif dim_count >= 2 or strong_direct_signals >= 1:
        association_level = POTENTIALLY_RELATED
        raw_score = min(0.70, 0.48 + (dim_count - 1) * 0.10 + min(strong_direct_signals, 2) * 0.06)
        if concurrent_changes:
            raw_score = max(0.35, raw_score - 0.08)
        confidence_score = round(raw_score, 2)
        summary = (
            f"Potentially related (non-causal): {dim_count} signal dimension(s) "
            f"({', '.join(sorted(degraded_dimensions))}) showed degradation overlapping the "
            "post-change window. Review evidence alongside concurrent activity."
        )
    else:
        association_level = TEMPORALLY_CORRELATED
        raw_score = min(0.42, 0.25 + min(weak_signals, 3) * 0.05)
        if concurrent_changes:
            raw_score = max(0.18, raw_score - 0.05)
        confidence_score = round(raw_score, 2)
        summary = (
            f"Temporally correlated only: a single signal dimension ({', '.join(sorted(degraded_dimensions))}) "
            "shifted during the post-change window without corroborating strong direct-service signals."
        )

    return {
        "association_level": association_level,
        "confidence_score": confidence_score,
        "summary": summary,
        "has_sufficient_telemetry": has_comparable_telemetry,
        "degraded_dimensions": sorted(degraded_dimensions),
        "observed_facts": observed_facts,
        "temporal_correlations": temporal_correlations,
        "potential_relationships": potential_relationships,
        "unverified_hypotheses": unverified_hypotheses,
        "limitations": limitations,
    }


def _normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def classify_change_temporal_position(
    *,
    change_started_at: datetime,
    incident_detected_at: datetime,
    change_completed_at: datetime | None = None,
    incident_ended_at: datetime | None = None,
) -> dict[str, Any]:
    """Classify a change's start time relative to an incident without implying causation.

    Returns:
      - position: ``before`` | ``during`` | ``after``
      - offset_minutes: ``change_started_at - incident_detected_at`` in minutes (1 decimal)
      - overlapped_incident_start: True when the change began before detection and
        completed at or after ``incident_detected_at``.
    """
    c_start = _normalize_utc(change_started_at)
    i_start = _normalize_utc(incident_detected_at)
    c_end = _normalize_utc(change_completed_at) if change_completed_at is not None else None
    i_end = _normalize_utc(incident_ended_at) if incident_ended_at is not None else None

    raw_offset = round((c_start - i_start).total_seconds() / 60.0, 1)
    offset_minutes = 0.0 if raw_offset == 0.0 else raw_offset

    if c_start < i_start:
        position = TEMPORAL_BEFORE
    elif i_end is not None and c_start > i_end:
        position = TEMPORAL_AFTER
    else:
        position = TEMPORAL_DURING

    overlapped_incident_start = bool(
        c_start < i_start and c_end is not None and c_end >= i_start
    )

    return {
        "position": position,
        "offset_minutes": offset_minutes,
        "overlapped_incident_start": overlapped_incident_start,
    }
