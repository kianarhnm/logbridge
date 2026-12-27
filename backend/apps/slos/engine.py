"""Deterministic SLI calculation, error budget, burn rate, and telemetry inspection engine."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from apps.services.models import Environment, Service
from apps.slos.models import ServiceLevelObjective, SLOEvaluationSnapshot
from apps.telemetry.models import LogEvent, MetricPoint, MetricSeries


def ensure_utc_aware(dt: datetime) -> datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, UTC)
    return dt.astimezone(UTC)


def _attributes_match(candidate: dict[str, Any] | None, required: dict[str, Any] | None) -> bool:
    if not required:
        return True
    if not isinstance(candidate, dict):
        return False
    for key, expected in required.items():
        if key not in candidate:
            return False
        actual = candidate[key]
        if isinstance(expected, bool) or isinstance(actual, bool):
            if actual is not expected:
                return False
        elif actual != expected:
            return False
    return True


def _latency_to_ms(value: float, unit: str) -> float | None:
    if isinstance(value, bool) or not math.isfinite(value) or value < 0.0:
        return None
    normalized_unit = (unit or "ms").strip().lower()
    if normalized_unit in {"", "ms", "millisecond", "milliseconds"}:
        return float(value)
    if normalized_unit in {"s", "sec", "second", "seconds"}:
        return float(value) * 1000.0
    if normalized_unit in {"us", "µs", "microsecond", "microseconds"}:
        return float(value) / 1000.0
    if normalized_unit in {"ns", "nanosecond", "nanoseconds"}:
        return float(value) / 1_000_000.0
    return float(value)


def _valid_non_negative_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


def _extract_numeric_attr(attributes: dict[str, Any] | None, key: str) -> float | None:
    if not isinstance(attributes, dict) or key not in attributes:
        return None
    return _valid_non_negative_float(attributes[key])


@dataclass(frozen=True, slots=True)
class SLOCalculationResult:
    window_start: datetime
    window_end: datetime
    evaluated_at: datetime
    data_status: str
    status_reason: str
    telemetry_source_used: str
    good_events: int
    bad_events: int
    total_events: int
    sli_value: float | None
    target_pct: float
    allowed_error_budget_pct: float
    consumed_error_budget_pct: float | None
    remaining_error_budget_pct: float | None
    remaining_budget_share_pct: float | None
    burn_rate: float | None
    short_window_burn_rate: float | None
    window_coverage_pct: float
    is_incomplete_window: bool
    is_meeting_target: bool | None
    is_exhausted: bool
    breaching_burn_rate: bool
    daily_series: list[dict[str, Any]]
    evaluation_metadata: dict[str, Any]


def _compute_counter_contributions(
    *,
    series: MetricSeries,
    window_points: list[MetricPoint],
    prior_point: MetricPoint | None,
    window_start: datetime,
) -> tuple[list[tuple[datetime, float]], int]:
    """Convert raw MetricPoints for one MetricSeries into non-negative finite delta contributions."""
    if not window_points:
        return [], 0

    contributions: list[tuple[datetime, float]] = []
    skipped_invalid = 0
    is_cumulative = (
        series.temporality == MetricSeries.Temporality.CUMULATIVE
        or (
            series.temporality == MetricSeries.Temporality.UNSPECIFIED
            and series.is_monotonic
        )
    )

    if series.metric_type == MetricSeries.MetricType.GAUGE or not is_cumulative:
        for pt in window_points:
            val = _valid_non_negative_float(pt.value)
            if val is None:
                skipped_invalid += 1
                continue
            contributions.append((ensure_utc_aware(pt.timestamp), val))
        return contributions, skipped_invalid

    prev_val: float | None = (
        _valid_non_negative_float(prior_point.value) if prior_point is not None else None
    )
    first_valid_seen = False
    for pt in window_points:
        val = _valid_non_negative_float(pt.value)
        if val is None:
            skipped_invalid += 1
            continue
        ts = ensure_utc_aware(pt.timestamp)
        if not first_valid_seen and prev_val is None:
            # First observed valid point in a newly started series inside the window.
            delta = val
        elif prev_val is not None and val >= prev_val:
            delta = val - prev_val
        else:
            # Monotonic counter reset detected for this series.
            delta = val
        first_valid_seen = True
        prev_val = val
        if delta > 0.0:
            contributions.append((ts, delta))
    return contributions, skipped_invalid


def _query_metric_contributions(
    *,
    slo: ServiceLevelObjective,
    metric_name: str,
    window_start: datetime,
    window_end: datetime,
    attribute_match: dict[str, Any] | None,
) -> tuple[list[tuple[datetime, float]], list[MetricSeries], int, int]:
    series_qs = MetricSeries.objects.filter(
        organization=slo.organization,
        service=slo.service,
        name=metric_name,
    )
    if slo.environment_id is not None:
        series_qs = series_qs.filter(environment_id=slo.environment_id)

    matching_series = [
        s for s in series_qs if _attributes_match(s.attributes, attribute_match)
    ]
    if not matching_series:
        return [], [], 0, 0

    series_ids = [s.id for s in matching_series]
    points_by_series: dict[uuid.UUID, list[MetricPoint]] = defaultdict(list)
    raw_point_count = 0
    for pt in (
        MetricPoint.objects.filter(
            series_id__in=series_ids,
            timestamp__gte=window_start,
            timestamp__lte=window_end,
        )
        .order_by("series_id", "timestamp", "created_at", "id")
    ):
        points_by_series[pt.series_id].append(pt)
        raw_point_count += 1

    cumulative_ids = [
        s.id
        for s in matching_series
        if s.metric_type != MetricSeries.MetricType.GAUGE
        and (
            s.temporality == MetricSeries.Temporality.CUMULATIVE
            or (
                s.temporality == MetricSeries.Temporality.UNSPECIFIED
                and s.is_monotonic
            )
        )
    ]
    prior_by_series: dict[uuid.UUID, MetricPoint] = {}
    if cumulative_ids:
        latest_prior_subq = Subquery(
            MetricPoint.objects.filter(
                series_id=OuterRef("pk"),
                timestamp__lt=window_start,
            )
            .order_by("-timestamp", "-created_at", "-id")
            .values("id")[:1]
        )
        prior_pt_ids = list(
            MetricSeries.objects.filter(pk__in=cumulative_ids)
            .annotate(prior_pt_id=latest_prior_subq)
            .values_list("prior_pt_id", flat=True)
        )
        valid_prior_ids = [pid for pid in prior_pt_ids if pid is not None]
        if valid_prior_ids:
            for pt in MetricPoint.objects.filter(pk__in=valid_prior_ids):
                prior_by_series[pt.series_id] = pt

    all_contribs: list[tuple[datetime, float]] = []
    skipped_invalid = 0
    for series in matching_series:
        contribs, skipped = _compute_counter_contributions(
            series=series,
            window_points=points_by_series.get(series.id, []),
            prior_point=prior_by_series.get(series.id),
            window_start=window_start,
        )
        all_contribs.extend(contribs)
        skipped_invalid += skipped
    return all_contribs, matching_series, raw_point_count, skipped_invalid


def _compute_window_coverage(
    *,
    timestamps: list[datetime],
    window_start: datetime,
    window_end: datetime,
    window_days: int,
) -> tuple[float, bool]:
    if not timestamps:
        return 0.0, True
    total_window_seconds = float(window_days) * 86400.0
    first_ts = min(timestamps)
    last_ts = max(timestamps)
    span_from_first = max(0.0, (window_end - first_ts).total_seconds())
    observed_span = max(0.0, (last_ts - first_ts).total_seconds()) + 86400.0
    effective_seconds = min(total_window_seconds, span_from_first, observed_span)
    coverage_pct = round(max(0.0, min(100.0, (effective_seconds / total_window_seconds) * 100.0)), 2)
    is_incomplete = coverage_pct < 90.0
    return coverage_pct, is_incomplete


def _build_daily_series(
    *,
    slo: ServiceLevelObjective,
    window_start: datetime,
    window_end: datetime,
    day_good: dict[str, float],
    day_bad: dict[str, float],
    day_total: dict[str, float],
) -> list[dict[str, Any]]:
    allowed_budget = slo.allowed_error_budget_pct
    series: list[dict[str, Any]] = []
    start_date = window_start.date()
    rolling_start = window_end.date() - timedelta(days=slo.window_days - 1)
    cursor_date = start_date if start_date.isoformat() in day_total else rolling_start
    end_date = window_end.date()
    while cursor_date <= end_date:
        key = cursor_date.isoformat()
        total_cnt = int(round(day_total.get(key, 0.0)))
        good_cnt = int(round(day_good.get(key, 0.0)))
        bad_cnt = int(round(day_bad.get(key, 0.0)))
        if total_cnt > 0:
            good_cnt = min(good_cnt, total_cnt)
            bad_cnt = max(0, total_cnt - good_cnt)
            failure_pct = (bad_cnt / total_cnt) * 100.0
            if slo.sli_type == ServiceLevelObjective.SLIType.ERROR_RATE:
                sli_val = round(failure_pct, 4)
            else:
                sli_val = round((good_cnt / total_cnt) * 100.0, 4)
            consumed_pct = round((failure_pct / allowed_budget) * 100.0, 4)
        else:
            sli_val = None
            consumed_pct = None

        series.append(
            {
                "date": key,
                "good_events": good_cnt,
                "bad_events": bad_cnt,
                "total_events": total_cnt,
                "sli_value": sli_val,
                "consumed_error_budget_pct": consumed_pct,
            }
        )
        cursor_date += timedelta(days=1)
    return series


def compute_slo_evaluation(
    *,
    slo: ServiceLevelObjective,
    evaluated_at: datetime | None = None,
) -> SLOCalculationResult:
    """Evaluate an SLO deterministically over its rolling UTC compliance window."""
    now = ensure_utc_aware(evaluated_at or timezone.now())
    window_end = now
    window_start = window_end - timedelta(days=slo.window_days)
    config = slo.evaluation_config or {}

    telemetry_source = str(config.get("telemetry_source", "auto")).lower()
    attribute_match = config.get("attribute_match")
    min_events = int(config.get("min_events", 20))
    burn_threshold = float(config.get("burn_rate_threshold", 2.0))
    short_window_seconds = int(config.get("burn_rate_window_seconds", 3600))
    short_window_start = max(window_start, window_end - timedelta(seconds=short_window_seconds))
    allowed_budget = slo.allowed_error_budget_pct

    good_total = 0.0
    bad_total = 0.0
    total_count = 0.0
    short_good = 0.0
    short_bad = 0.0
    short_total = 0.0
    day_good: dict[str, float] = defaultdict(float)
    day_bad: dict[str, float] = defaultdict(float)
    day_total: dict[str, float] = defaultdict(float)
    timestamps: list[datetime] = []
    source_used = "none"
    unsupported_reason: str | None = None
    skipped_invalid_samples = 0
    metadata: dict[str, Any] = {
        "short_window_seconds": short_window_seconds,
        "min_events": min_events,
        "burn_rate_threshold": burn_threshold,
        "skipped_invalid_samples": 0,
    }

    has_total_paired = bool(
        config.get("total_metric_name")
        and (config.get("good_metric_name") or config.get("bad_metric_name"))
    )
    has_good_bad_paired = bool(
        config.get("good_metric_name")
        and config.get("bad_metric_name")
        and not config.get("total_metric_name")
    )
    has_paired_metrics = has_total_paired or has_good_bad_paired
    has_latency_metric = slo.sli_type == ServiceLevelObjective.SLIType.LATENCY and bool(
        config.get("latency_metric_name")
    )

    used_metrics = False
    if telemetry_source == "metrics" and not has_latency_metric and not has_paired_metrics:
        source_used = "metrics"
        if slo.sli_type == ServiceLevelObjective.SLIType.LATENCY:
            unsupported_reason = (
                "Metric-backed latency SLOs require 'latency_metric_name' (gauge) "
                "or paired good/total counters."
            )
        else:
            unsupported_reason = (
                "Metric-backed SLOs require paired metric names ('total_metric_name' with "
                "'good_metric_name' or 'bad_metric_name', or 'good_metric_name' with 'bad_metric_name')."
            )

    if telemetry_source in {"auto", "metrics"} and (has_paired_metrics or has_latency_metric):
        if has_latency_metric:
            lat_metric_name = str(config["latency_metric_name"])
            threshold_ms = float(config["latency_threshold_ms"])
            series_qs = MetricSeries.objects.filter(
                organization=slo.organization,
                service=slo.service,
                name=lat_metric_name,
            )
            if slo.environment_id is not None:
                series_qs = series_qs.filter(environment_id=slo.environment_id)
            matched_series = [
                s for s in series_qs if _attributes_match(s.attributes, attribute_match)
            ]
            if matched_series:
                gauge_series = [
                    s for s in matched_series if s.metric_type == MetricSeries.MetricType.GAUGE
                ]
                if not gauge_series:
                    unsupported_reason = (
                        f"Metric '{lat_metric_name}' uses cumulative/sum type, which cannot "
                        "be directly thresholded as per-request latency without paired good/total counters."
                    )
                    source_used = "metrics"
                else:
                    pts = list(
                        MetricPoint.objects.select_related("series")
                        .filter(
                            series__in=gauge_series,
                            timestamp__gte=window_start,
                            timestamp__lte=window_end,
                        )
                        .order_by("timestamp", "created_at", "id")
                    )
                    for pt in pts:
                        ms_val = _latency_to_ms(float(pt.value), pt.series.unit)
                        if ms_val is None:
                            skipped_invalid_samples += 1
                            continue
                        ts = ensure_utc_aware(pt.timestamp)
                        timestamps.append(ts)
                        day_key = ts.date().isoformat()
                        total_count += 1.0
                        day_total[day_key] += 1.0
                        if ms_val <= threshold_ms:
                            good_total += 1.0
                            day_good[day_key] += 1.0
                            if ts >= short_window_start:
                                short_good += 1.0
                        else:
                            bad_total += 1.0
                            day_bad[day_key] += 1.0
                            if ts >= short_window_start:
                                short_bad += 1.0
                        if ts >= short_window_start:
                            short_total += 1.0
                    if total_count > 0.0:
                        used_metrics = True
                        source_used = "metrics"
                        metadata["latency_threshold_ms"] = threshold_ms
                        metadata["metric_series_count"] = len(gauge_series)
                    elif pts and skipped_invalid_samples > 0:
                        source_used = "metrics"
                        unsupported_reason = (
                            f"Found {len(pts)} sample(s) for '{lat_metric_name}', "
                            "but all contained negative or non-finite values."
                        )

        elif has_total_paired:
            total_metric_name = str(config["total_metric_name"])
            total_contribs, total_series, total_raw_pts, total_skipped = _query_metric_contributions(
                slo=slo,
                metric_name=total_metric_name,
                window_start=window_start,
                window_end=window_end,
                attribute_match=attribute_match,
            )
            skipped_invalid_samples += total_skipped
            sub_contribs: list[tuple[datetime, float]] = []
            extra_bad_contribs: list[tuple[datetime, float]] = []
            has_both_good_bad = bool(
                config.get("good_metric_name") and config.get("bad_metric_name")
            )
            sub_mode = "good"
            if config.get("good_metric_name"):
                sub_mode = "good"
                sub_contribs, _, _, sub_skipped = _query_metric_contributions(
                    slo=slo,
                    metric_name=str(config["good_metric_name"]),
                    window_start=window_start,
                    window_end=window_end,
                    attribute_match=attribute_match,
                )
                skipped_invalid_samples += sub_skipped
                if has_both_good_bad:
                    extra_bad_contribs, _, _, extra_bad_skipped = _query_metric_contributions(
                        slo=slo,
                        metric_name=str(config["bad_metric_name"]),
                        window_start=window_start,
                        window_end=window_end,
                        attribute_match=attribute_match,
                    )
                    skipped_invalid_samples += extra_bad_skipped
            elif config.get("bad_metric_name"):
                sub_mode = "bad"
                sub_contribs, _, _, sub_skipped = _query_metric_contributions(
                    slo=slo,
                    metric_name=str(config["bad_metric_name"]),
                    window_start=window_start,
                    window_end=window_end,
                    attribute_match=attribute_match,
                )
                skipped_invalid_samples += sub_skipped

            if total_series and total_contribs:
                used_metrics = True
                source_used = "metrics"
                metadata["metric_series_count"] = len(total_series)
                for ts, delta in total_contribs:
                    timestamps.append(ts)
                    day_key = ts.date().isoformat()
                    total_count += delta
                    day_total[day_key] += delta
                    if ts >= short_window_start:
                        short_total += delta

                if sub_mode == "good":
                    for ts, delta in sub_contribs:
                        timestamps.append(ts)
                        day_key = ts.date().isoformat()
                        good_total += delta
                        day_good[day_key] += delta
                        if ts >= short_window_start:
                            short_good += delta
                    observed_bad_total = sum(delta for _, delta in extra_bad_contribs)
                    if good_total > total_count or (
                        has_both_good_bad and (good_total + observed_bad_total) > total_count
                    ):
                        metadata["good_bad_skew_adjusted"] = True
                    good_total = min(good_total, total_count)
                    bad_total = max(0.0, total_count - good_total)
                    short_good = min(short_good, short_total)
                    short_bad = max(0.0, short_total - short_good)
                    for k, tot_v in day_total.items():
                        g_v = min(day_good.get(k, 0.0), tot_v)
                        day_good[k] = g_v
                        day_bad[k] = max(0.0, tot_v - g_v)
                else:
                    for ts, delta in sub_contribs:
                        timestamps.append(ts)
                        day_key = ts.date().isoformat()
                        bad_total += delta
                        day_bad[day_key] += delta
                        if ts >= short_window_start:
                            short_bad += delta
                    if bad_total > total_count:
                        metadata["good_bad_skew_adjusted"] = True
                    bad_total = min(bad_total, total_count)
                    good_total = max(0.0, total_count - bad_total)
                    short_bad = min(short_bad, short_total)
                    short_good = max(0.0, short_total - short_bad)
                    for k, tot_v in day_total.items():
                        b_v = min(day_bad.get(k, 0.0), tot_v)
                        day_bad[k] = b_v
                        day_good[k] = max(0.0, tot_v - b_v)
            elif total_raw_pts > 0 and total_skipped == total_raw_pts:
                source_used = "metrics"
                unsupported_reason = (
                    f"Found {total_raw_pts} metric point(s) for '{total_metric_name}', "
                    "but all contained negative or non-finite values."
                )

        elif has_good_bad_paired:
            good_contribs, good_series, good_raw, good_skipped = _query_metric_contributions(
                slo=slo,
                metric_name=str(config["good_metric_name"]),
                window_start=window_start,
                window_end=window_end,
                attribute_match=attribute_match,
            )
            bad_contribs, bad_series, bad_raw, bad_skipped = _query_metric_contributions(
                slo=slo,
                metric_name=str(config["bad_metric_name"]),
                window_start=window_start,
                window_end=window_end,
                attribute_match=attribute_match,
            )
            skipped_invalid_samples += good_skipped + bad_skipped
            if (good_series or bad_series) and (good_contribs or bad_contribs):
                used_metrics = True
                source_used = "metrics"
                metadata["metric_series_count"] = len(good_series) + len(bad_series)
                for ts, delta in good_contribs:
                    timestamps.append(ts)
                    day_key = ts.date().isoformat()
                    good_total += delta
                    total_count += delta
                    day_good[day_key] += delta
                    day_total[day_key] += delta
                    if ts >= short_window_start:
                        short_good += delta
                        short_total += delta
                for ts, delta in bad_contribs:
                    timestamps.append(ts)
                    day_key = ts.date().isoformat()
                    bad_total += delta
                    total_count += delta
                    day_bad[day_key] += delta
                    day_total[day_key] += delta
                    if ts >= short_window_start:
                        short_bad += delta
                        short_total += delta
            elif (good_raw + bad_raw) > 0 and (good_skipped + bad_skipped) == (good_raw + bad_raw):
                source_used = "metrics"
                unsupported_reason = (
                    "Found metric sample(s) for paired good/bad series, "
                    "but all contained negative or non-finite values."
                )

    if not used_metrics and unsupported_reason is None and telemetry_source in {"auto", "logs"}:
        needs_attributes = bool(attribute_match) or slo.sli_type == ServiceLevelObjective.SLIType.LATENCY
        only_fields = ["id", "occurred_at", "created_at", "severity"]
        if needs_attributes:
            only_fields.append("attributes")
        logs_qs = (
            LogEvent.objects.filter(
                organization=slo.organization,
                service=slo.service,
                occurred_at__gte=window_start,
                occurred_at__lte=window_end,
            )
            .only(*only_fields)
            .order_by("occurred_at", "created_at", "id")
        )
        if slo.environment_id is not None:
            logs_qs = logs_qs.filter(environment_id=slo.environment_id)
        if config.get("event_type"):
            logs_qs = logs_qs.filter(event_type=str(config["event_type"]))
        if config.get("source"):
            logs_qs = logs_qs.filter(source=str(config["source"]))

        matched_logs = (
            [ev for ev in logs_qs if _attributes_match(ev.attributes, attribute_match)]
            if attribute_match
            else list(logs_qs)
        )

        if matched_logs:
            source_used = "logs"
            if slo.sli_type == ServiceLevelObjective.SLIType.LATENCY:
                lat_attr = str(config.get("latency_attribute", "duration_ms"))
                threshold_ms = float(config["latency_threshold_ms"])
                metadata["latency_attribute"] = lat_attr
                metadata["latency_threshold_ms"] = threshold_ms
                numeric_count = 0
                for ev in matched_logs:
                    lat_val = _extract_numeric_attr(ev.attributes, lat_attr)
                    if lat_val is None:
                        if isinstance(ev.attributes, dict) and lat_attr in ev.attributes:
                            skipped_invalid_samples += 1
                        continue
                    numeric_count += 1
                    ts = ensure_utc_aware(ev.occurred_at)
                    timestamps.append(ts)
                    day_key = ts.date().isoformat()
                    total_count += 1.0
                    day_total[day_key] += 1.0
                    if lat_val <= threshold_ms:
                        good_total += 1.0
                        day_good[day_key] += 1.0
                        if ts >= short_window_start:
                            short_good += 1.0
                    else:
                        bad_total += 1.0
                        day_bad[day_key] += 1.0
                        if ts >= short_window_start:
                            short_bad += 1.0
                    if ts >= short_window_start:
                        short_total += 1.0
                if numeric_count == 0:
                    unsupported_reason = (
                        f"Found {len(matched_logs)} log event(s), but none carry a valid numeric "
                        f"'{lat_attr}' attribute required for latency SLI evaluation."
                    )
            else:
                bad_sevs = set(config.get("bad_severities") or ["error", "critical"])
                good_sevs = (
                    set(config["good_severities"])
                    if config.get("good_severities")
                    else None
                )
                for ev in matched_logs:
                    ts = ensure_utc_aware(ev.occurred_at)
                    timestamps.append(ts)
                    day_key = ts.date().isoformat()
                    total_count += 1.0
                    day_total[day_key] += 1.0
                    if good_sevs is not None:
                        is_good = ev.severity in good_sevs
                    else:
                        is_good = ev.severity not in bad_sevs
                    if is_good:
                        good_total += 1.0
                        day_good[day_key] += 1.0
                        if ts >= short_window_start:
                            short_good += 1.0
                    else:
                        bad_total += 1.0
                        day_bad[day_key] += 1.0
                        if ts >= short_window_start:
                            short_bad += 1.0
                    if ts >= short_window_start:
                        short_total += 1.0

    metadata["skipped_invalid_samples"] = skipped_invalid_samples

    good_int = int(round(good_total))
    total_int = int(round(total_count))
    if total_int > 0:
        good_int = min(good_int, total_int)
        bad_int = max(0, total_int - good_int)
    else:
        good_int = 0
        bad_int = 0

    coverage_pct, is_incomplete = _compute_window_coverage(
        timestamps=timestamps,
        window_start=window_start,
        window_end=window_end,
        window_days=slo.window_days,
    )
    daily_series = _build_daily_series(
        slo=slo,
        window_start=window_start,
        window_end=window_end,
        day_good=day_good,
        day_bad=day_bad,
        day_total=day_total,
    )

    if unsupported_reason is not None:
        return SLOCalculationResult(
            window_start=window_start,
            window_end=window_end,
            evaluated_at=now,
            data_status=SLOEvaluationSnapshot.DataStatus.UNSUPPORTED_TELEMETRY,
            status_reason=unsupported_reason,
            telemetry_source_used=source_used,
            good_events=0,
            bad_events=0,
            total_events=0,
            sli_value=None,
            target_pct=float(slo.target_pct),
            allowed_error_budget_pct=allowed_budget,
            consumed_error_budget_pct=None,
            remaining_error_budget_pct=None,
            remaining_budget_share_pct=None,
            burn_rate=None,
            short_window_burn_rate=None,
            window_coverage_pct=0.0,
            is_incomplete_window=True,
            is_meeting_target=None,
            is_exhausted=False,
            breaching_burn_rate=False,
            daily_series=daily_series,
            evaluation_metadata=metadata,
        )

    if total_int == 0:
        return SLOCalculationResult(
            window_start=window_start,
            window_end=window_end,
            evaluated_at=now,
            data_status=SLOEvaluationSnapshot.DataStatus.NO_DATA,
            status_reason=(
                "No qualifying telemetry events or metric samples were observed inside the "
                f"{slo.window_days}-day window."
            ),
            telemetry_source_used="none",
            good_events=0,
            bad_events=0,
            total_events=0,
            sli_value=None,
            target_pct=float(slo.target_pct),
            allowed_error_budget_pct=allowed_budget,
            consumed_error_budget_pct=None,
            remaining_error_budget_pct=None,
            remaining_budget_share_pct=None,
            burn_rate=None,
            short_window_burn_rate=None,
            window_coverage_pct=0.0,
            is_incomplete_window=True,
            is_meeting_target=None,
            is_exhausted=False,
            breaching_burn_rate=False,
            daily_series=daily_series,
            evaluation_metadata=metadata,
        )

    actual_failure_pct = (bad_int / total_int) * 100.0
    if slo.sli_type == ServiceLevelObjective.SLIType.ERROR_RATE:
        sli_value = round(actual_failure_pct, 4)
        is_meeting_target = sli_value <= float(slo.target_pct)
    else:
        sli_value = round((good_int / total_int) * 100.0, 4)
        is_meeting_target = sli_value >= float(slo.target_pct)

    consumed_budget_pct = round((actual_failure_pct / allowed_budget) * 100.0, 4)
    remaining_budget_pct = round(allowed_budget - actual_failure_pct, 6)
    remaining_share_pct = round(100.0 - consumed_budget_pct, 4)
    burn_rate = round(actual_failure_pct / allowed_budget, 4)
    is_exhausted = actual_failure_pct >= allowed_budget

    short_total_int = int(round(short_total))
    short_window_burn_rate: float | None = None
    if short_total_int > 0:
        short_good_int = min(int(round(short_good)), short_total_int)
        short_bad_int = max(0, short_total_int - short_good_int)
        short_failure_pct = (short_bad_int / short_total_int) * 100.0
        short_window_burn_rate = round(short_failure_pct / allowed_budget, 4)

    breaching_burn = (
        (short_window_burn_rate is not None and short_window_burn_rate >= burn_threshold)
        or (burn_rate >= burn_threshold)
    )

    effective_burn = max(
        [b for b in (burn_rate, short_window_burn_rate) if b is not None],
        default=0.0,
    )
    if total_int < min_events:
        burn_rate_state = "insufficient_data"
    elif is_exhausted:
        burn_rate_state = "exhausted"
    elif effective_burn >= max(burn_threshold, 4.0):
        burn_rate_state = "rapid"
    elif effective_burn >= min(burn_threshold, 1.5):
        burn_rate_state = "elevated"
    else:
        burn_rate_state = "normal"

    is_confirmed_breach = bool(
        total_int >= min_events
        and not is_incomplete
        and (is_exhausted or breaching_burn or not is_meeting_target)
    )
    metadata["burn_rate_state"] = burn_rate_state
    metadata["burn_rate_thresholds_rationale"] = {
        "normal_max": 1.5,
        "elevated_min": 1.5,
        "rapid_min": max(burn_threshold, 4.0),
        "critical_min": 6.0,
        "explanation": (
            "1.0x consumes the full error budget over the rolling window; "
            "1.5x indicates elevated consumption; >=4.0x exhausts the budget in <=25% of the window; "
            ">=6.0x signals acute fast-burn requiring immediate review."
        ),
    }
    metadata["is_confirmed_breach"] = is_confirmed_breach
    metadata["is_provisional_measurement"] = bool(is_incomplete or total_int < min_events)
    metadata["measurement_model"] = {
        "sli_type": slo.sli_type,
        "formula": (
            "bad_events / total_events * 100"
            if slo.sli_type == ServiceLevelObjective.SLIType.ERROR_RATE
            else "good_events / total_events * 100"
        ),
        "good_events": good_int,
        "bad_events": bad_int,
        "total_events": total_int,
        "data_completeness_pct": coverage_pct,
        "min_events_required": min_events,
    }

    if total_int < min_events:
        data_status = SLOEvaluationSnapshot.DataStatus.INSUFFICIENT_TELEMETRY
        status_reason = (
            f"Observed {total_int} qualifying sample(s), below the configured minimum "
            f"threshold of {min_events} samples."
        )
    elif is_exhausted:
        data_status = SLOEvaluationSnapshot.DataStatus.EXHAUSTED
        suffix = (
            " (measurement window is incomplete; treat as provisional until full coverage)."
            if is_incomplete
            else ""
        )
        status_reason = (
            f"Error budget exhausted ({consumed_budget_pct:.2f}% consumed; "
            f"SLI={sli_value:.4f}% vs target {slo.target_pct}%).{suffix}"
        )
    elif breaching_burn or not is_meeting_target:
        data_status = SLOEvaluationSnapshot.DataStatus.BREACHING
        suffix = (
            " (provisional: measurement window is incomplete; not a confirmed breach)."
            if is_incomplete
            else ""
        )
        status_reason = (
            f"SLO breaching threshold (burn_rate={burn_rate:.2f}x, "
            f"short_burn={short_window_burn_rate if short_window_burn_rate is not None else 'n/a'}x, "
            f"SLI={sli_value:.4f}% vs target {slo.target_pct}%).{suffix}"
        )
    elif consumed_budget_pct >= 75.0 or (
        short_window_burn_rate is not None and short_window_burn_rate >= burn_threshold * 0.75
    ):
        data_status = SLOEvaluationSnapshot.DataStatus.WARNING
        status_reason = (
            f"Error budget consumption is elevated at {consumed_budget_pct:.2f}% "
            f"(SLI={sli_value:.4f}%)."
        )
    else:
        data_status = SLOEvaluationSnapshot.DataStatus.HEALTHY
        status_reason = (
            f"SLI is within objective at {sli_value:.4f}% "
            f"({consumed_budget_pct:.2f}% of error budget consumed)."
        )

    return SLOCalculationResult(
        window_start=window_start,
        window_end=window_end,
        evaluated_at=now,
        data_status=data_status,
        status_reason=status_reason,
        telemetry_source_used=source_used,
        good_events=good_int,
        bad_events=bad_int,
        total_events=total_int,
        sli_value=sli_value,
        target_pct=float(slo.target_pct),
        allowed_error_budget_pct=allowed_budget,
        consumed_error_budget_pct=consumed_budget_pct,
        remaining_error_budget_pct=remaining_budget_pct,
        remaining_budget_share_pct=remaining_share_pct,
        burn_rate=burn_rate,
        short_window_burn_rate=short_window_burn_rate,
        window_coverage_pct=coverage_pct,
        is_incomplete_window=is_incomplete,
        is_meeting_target=is_meeting_target,
        is_exhausted=is_exhausted,
        breaching_burn_rate=breaching_burn,
        daily_series=daily_series,
        evaluation_metadata=metadata,
    )


def inspect_service_telemetry_capabilities(
    *,
    service: Service,
    environment: Environment | None = None,
) -> dict[str, Any]:
    """Inspect real ingested MetricSeries and LogEvent shapes for an SLO target scope."""
    series_qs = MetricSeries.objects.filter(
        organization=service.organization,
        service=service,
    )
    logs_qs = LogEvent.objects.filter(
        organization=service.organization,
        service=service,
    )
    if environment is not None:
        series_qs = series_qs.filter(environment=environment)
        logs_qs = logs_qs.filter(environment=environment)

    metric_series_rows: list[dict[str, Any]] = []
    seen_metrics: set[tuple[str, str, str, str]] = set()
    for series in series_qs.order_by("name", "-last_point_at")[:50]:
        sig = (series.name, series.metric_type, series.temporality, series.unit)
        if sig in seen_metrics:
            continue
        seen_metrics.add(sig)
        metric_series_rows.append(
            {
                "name": series.name,
                "metric_type": series.metric_type,
                "temporality": series.temporality,
                "unit": series.unit,
                "last_point_at": series.last_point_at,
            }
        )

    recent_logs = list(logs_qs.order_by("-occurred_at")[:100])
    event_types = sorted({ev.event_type for ev in recent_logs if ev.event_type})[:25]
    sources = sorted({ev.source for ev in recent_logs if ev.source})[:20]
    numeric_attr_keys: set[str] = set()
    for ev in recent_logs:
        if isinstance(ev.attributes, dict):
            for k, v in ev.attributes.items():
                if not isinstance(v, bool) and isinstance(v, int | float) and math.isfinite(float(v)):
                    numeric_attr_keys.add(str(k))

    has_metrics = len(metric_series_rows) > 0
    has_logs = len(recent_logs) > 0

    warnings: list[str] = []
    if not has_metrics and not has_logs:
        warnings.append(
            "No telemetry (metrics or logs) has been ingested yet for this scope. "
            "SLOs can be created now and will report 'no_data' until telemetry arrives."
        )
    elif not has_metrics:
        warnings.append(
            "No OpenTelemetry metrics detected yet; availability and error-rate SLOs will "
            "evaluate from structured logs unless metrics are configured."
        )
    if has_logs and not numeric_attr_keys and not any(
        m["metric_type"] == MetricSeries.MetricType.GAUGE for m in metric_series_rows
    ):
        warnings.append(
            "No gauge latency metric or numeric log duration attribute detected; latency SLOs "
            "require a gauge metric (e.g. http.server.duration) or numeric log attribute (e.g. duration_ms)."
        )

    return {
        "service_id": service.id,
        "service_slug": service.slug,
        "service_name": service.name,
        "environment_id": environment.id if environment is not None else None,
        "environment_slug": environment.slug if environment is not None else None,
        "has_metrics": has_metrics,
        "has_logs": has_logs,
        "available_metrics": metric_series_rows,
        "available_log_event_types": event_types,
        "available_log_sources": sources,
        "numeric_log_attributes": sorted(numeric_attr_keys),
        "warnings": warnings,
    }
