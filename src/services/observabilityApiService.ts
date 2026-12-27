/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage } from './authApiService';

export type ObservabilityRange = '1h' | '6h' | '24h' | '7d' | '30d';
export type MetricAggregation = 'avg' | 'min' | 'max' | 'sum' | 'count' | 'last';

export interface ObservabilityClientOptions {
  apiBaseUrl?: string;
  bearerToken?: string;
  signal?: AbortSignal;
}

export class ObservabilityApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'ObservabilityApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      sp.set(key, String(value));
    }
  });
  const encoded = sp.toString();
  return encoded ? `?${encoded}` : '';
}

async function requestJson<T>(
  path: string,
  options: ObservabilityClientOptions = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(
    path,
    options,
    options.signal ? { signal: options.signal } : {}
  );
  if (!response.ok) {
    throw new ObservabilityApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export type SignalAvailabilityStatus = 'available' | 'unavailable' | 'permission_denied';

export interface GoldenLatencySignalDto {
  status: SignalAvailabilityStatus;
  source: string;
  sample_count: number;
  avg_ms: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  max_ms: number | null;
}

export interface GoldenTrafficSignalDto {
  status: SignalAvailabilityStatus;
  source: string;
  total_requests_or_events: number | null;
  rate_per_minute: number | null;
}

export interface GoldenErrorRateSignalDto {
  status: SignalAvailabilityStatus;
  source: string;
  error_rate_pct: number | null;
  error_count: number | null;
  total_observed: number;
}

export interface GoldenSaturationSignalDto {
  status: SignalAvailabilityStatus;
  source: string;
  series_count: number;
  sample_count: number;
  avg_value: number | null;
  peak_value: number | null;
  dimensions: Record<
    string,
    {
      avg: number;
      peak: number;
      unit: string;
      sample_count: number;
    }
  >;
}

export interface GoldenTimelineBucketDto {
  bucket_start: string;
  bucket_end: string;
  label: string;
  has_telemetry: boolean;
  latency_avg_ms: number | null;
  latency_p95_ms: number | null;
  traffic_count: number | null;
  error_count: number | null;
  error_rate_pct: number | null;
  saturation_avg: number | null;
}

export interface GoldenSignalsResponseDto {
  range: string;
  window: {
    since: string;
    until: string;
    bucket_count: number;
    bucket_seconds: number;
  };
  scope: {
    service_id: string | null;
    service_slug: string | null;
    environment_id: string | null;
    environment_slug: string | null;
  };
  signals: {
    latency: GoldenLatencySignalDto;
    traffic: GoldenTrafficSignalDto;
    error_rate: GoldenErrorRateSignalDto;
    saturation: GoldenSaturationSignalDto;
  };
  timeline: GoldenTimelineBucketDto[];
}

export interface MetricsExplorerGroupDto {
  group_key: string;
  unit: string;
  sample_count: number;
  min: number | null;
  max: number | null;
  avg: number | null;
  latest: number | null;
  buckets: Array<{
    bucket_start: string;
    bucket_end: string;
    label: string;
    value: number | null;
    sample_count: number;
  }>;
}

export interface MetricsExplorerResponseDto {
  status: 'available' | 'unavailable';
  range: string;
  window: {
    since: string;
    until: string;
    bucket_count: number;
    bucket_seconds: number;
  };
  aggregation: MetricAggregation;
  group_by: string;
  matched_series: Array<{
    id: string;
    name: string;
    unit: string;
    metric_type: 'gauge' | 'sum';
    temporality: string;
    service_id: string;
    service_slug: string;
    environment_id: string;
    environment_slug: string;
    attributes: Record<string, unknown>;
    last_value: number | null;
    last_point_at: string | null;
  }>;
  groups: MetricsExplorerGroupDto[];
  summary: {
    point_count: number;
    min: number | null;
    max: number | null;
    avg: number | null;
    sum: number | null;
    latest: number | null;
  };
  comparison: {
    enabled: boolean;
    status: 'disabled' | 'available' | 'unavailable' | 'insufficient_prior_data';
    previous_since?: string;
    previous_until?: string;
    previous_point_count?: number;
    previous_avg: number | null;
    delta_pct: number | null;
  };
}

export interface LogIntelligenceItemDto {
  id: string;
  service: string;
  service_slug: string;
  environment: string;
  environment_slug: string;
  source: string;
  event_type: string;
  severity: string;
  message: string;
  occurred_at: string;
  received_at: string;
  trace_id: string | null;
  attributes: Record<string, unknown>;
  fingerprint: string;
}

export interface LogIntelligenceResponseDto {
  range: string;
  window: { since: string; until: string };
  total_matching: number;
  severity_breakdown: Record<string, number>;
  event_type_breakdown: Array<{ event_type: string; count: number }>;
  error_signatures: Array<{
    signature: string;
    count: number;
    severity: string;
    service_slug: string;
    event_type: string;
    latest_at: string;
    sample_event_id: string;
  }>;
  histogram: Array<{
    bucket_start: string;
    bucket_end: string;
    label: string;
    total_count: number;
    error_count: number;
    warning_count: number;
  }>;
  logs: LogIntelligenceItemDto[];
  correlated_alerts: Array<{
    id: string;
    title: string;
    severity: string;
    status: string;
    service_id: string;
    service_slug: string;
    environment_id: string | null;
    last_detected_at: string;
  }>;
  correlated_incidents: Array<{
    id: string;
    title: string;
    severity: string;
    priority: string;
    status: string;
    service_id: string;
    service_slug: string;
    environment_id: string | null;
    first_detected_at: string;
  }>;
}

export interface TraceSummaryDto {
  trace_id: string;
  root_operation: string;
  root_service_id: string;
  root_service_slug: string;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  span_count: number;
  log_count: number;
  error_count: number;
  status: 'error' | 'ok';
  source: 'otlp_traces' | 'log_correlation';
  services_involved: Array<{
    service_id: string;
    service_slug: string;
    service_name: string;
  }>;
}

export interface TraceWaterfallSpanDto {
  id: string;
  trace_id: string;
  span_id: string;
  parent_span_id: string | null;
  is_missing_parent?: boolean;
  name: string;
  kind: string;
  status_code: 'unset' | 'ok' | 'error';
  status_message: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string;
  environment_slug: string;
  started_at: string;
  ended_at: string;
  offset_ms: number;
  duration_ms: number;
  depth: number;
  is_slow: boolean;
  attributes: Record<string, unknown>;
}

export interface TraceDetailResponseDto {
  trace_id: string;
  correlation_source?: 'otlp_traces' | 'log_correlation' | 'mixed';
  started_at: string;
  ended_at: string;
  duration_ms: number;
  slow_threshold_ms: number;
  span_count: number;
  span_limit?: number;
  spans_truncated?: boolean;
  slow_span_count?: number;
  error_span_count?: number;
  has_missing_parents?: boolean;
  orphan_span_count?: number;
  log_count: number;
  log_limit?: number;
  logs_truncated?: boolean;
  error_log_count?: number;
  error_count: number;
  shared_request_ids?: string[];
  requested_context?: {
    service_id: string | null;
    environment_id: string | null;
    request_id: string | null;
    since: string | null;
    until: string | null;
  };
  services_involved: Array<{
    service_id: string;
    service_slug: string;
    service_name: string;
  }>;
  service_hops: Array<{
    source_service_id: string;
    source_service_slug: string;
    target_service_id: string;
    target_service_slug: string;
    call_count: number;
    error_count: number;
    max_duration_ms: number;
  }>;
  spans: TraceWaterfallSpanDto[];
  logs: Array<{
    id: string;
    service_id: string;
    service_slug: string;
    environment_id?: string;
    environment_slug: string;
    severity: string;
    event_type: string;
    message: string;
    span_id: string | null;
    request_id?: string | null;
    correlation_key_source?: 'otel.trace_id' | 'trace_id' | 'correlation_id' | 'none';
    occurred_at: string;
    attributes: Record<string, unknown>;
  }>;
  correlated_alerts: Array<{
    id: string;
    title: string;
    severity: string;
    status: string;
    service_id?: string;
    service_slug: string;
    environment_slug?: string | null;
    last_detected_at: string;
    correlation_reason?: string;
  }>;
  correlated_incidents: Array<{
    id: string;
    title: string;
    severity: string;
    priority: string;
    status: string;
    service_id?: string;
    service_slug: string;
    environment_id?: string | null;
    environment_slug?: string | null;
    first_detected_at: string;
    correlation_reason?: string;
  }>;
}

export interface ObservabilityAnomalyDto {
  id: string;
  classification: 'statistical_anomaly';
  is_confirmed_incident: false;
  signal_name: string;
  signal_category: string;
  unit: string;
  severity: 'high' | 'medium' | 'low';
  direction: 'spike' | 'drop';
  detection_method: string;
  observed_at: string;
  observed_value: number;
  baseline_mean: number;
  baseline_stddev: number;
  moving_average_3: number;
  seasonal_24h_baseline: number | null;
  z_score: number;
  deviation_pct: number;
  sample_buckets: number;
  service_id: string | null;
  service_slug: string | null;
  environment_id: string | null;
  environment_slug: string | null;
  series_id: string | null;
}

export interface ObservabilityAnomaliesResponseDto {
  analysis_status: 'evaluated' | 'insufficient_history' | 'permission_denied';
  classification_note: string;
  range: string;
  window: { since: string; until: string };
  evaluated_signals_count: number;
  insufficient_history_signals_count: number;
  anomalies: ObservabilityAnomalyDto[];
  correlated_active_incident_ids: string[];
}

export interface ServiceObservabilityWorkspaceDto {
  range: string;
  window: { since: string; until: string };
  service: {
    id: string;
    name: string;
    slug: string;
    service_type: string;
    criticality: string;
    lifecycle_status: string;
    health_status: string;
    health_reasons: string[];
    has_monitoring_data: boolean;
  };
  environments: Array<{
    id: string;
    name: string;
    slug: string;
    environment_type: string;
    is_restricted: boolean;
  }>;
  selected_environment_id: string | null;
  permissions: {
    metrics_visible: boolean;
    logs_visible: boolean;
    dependencies_visible: boolean;
  };
  golden_signals: Omit<GoldenSignalsResponseDto, 'range' | 'scope'>;
  anomalies: Omit<ObservabilityAnomaliesResponseDto, 'range' | 'window'> & {
    classification_note?: string;
    correlated_active_incident_ids?: string[];
  };
  integrations: Array<{
    id: string;
    name: string;
    environment_slug: string;
    status: string;
    health_state: string;
    last_success_at: string | null;
    last_failure_at: string | null;
  }>;
  correlated_alerts: Array<{
    id: string;
    title: string;
    severity: string;
    status: string;
    occurrence_count: number;
    environment_slug: string | null;
    first_detected_at: string;
    last_detected_at: string;
  }>;
  correlated_incidents: Array<{
    id: string;
    title: string;
    severity: string;
    priority: string;
    status: string;
    environment_slug: string | null;
    first_detected_at: string;
  }>;
  slos: Array<{
    id: string;
    name: string;
    sli_type: string;
    target_pct: number;
    environment_slug: string | null;
    data_status: string;
    sli_value: number | null;
    burn_rate: number | null;
    remaining_budget_share_pct: number | null;
    forecast: {
      status?: string;
      hours_until_exhaustion?: number | null;
      summary?: string;
    } | null;
    evaluated_at: string | null;
  }>;
  dependencies: {
    visible: boolean;
    upstream: Array<{
      dependency_id: string;
      service_id: string;
      service_name: string;
      service_slug: string;
      dependency_type: string;
      protocol: string;
      source_mode: string;
      health_status: string;
    }>;
    downstream: Array<{
      dependency_id: string;
      service_id: string;
      service_name: string;
      service_slug: string;
      dependency_type: string;
      protocol: string;
      source_mode: string;
      health_status: string;
    }>;
    recent_changes: Array<{
      id: string;
      action: string;
      summary: string;
      created_at: string;
    }>;
  };
  health_history: Array<{
    id: string;
    event_kind: string;
    timestamp: string;
    severity: string;
    title: string;
    status: string;
    related_id: string;
  }>;
}

export async function getObservabilityGoldenSignals(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    range?: ObservabilityRange;
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<GoldenSignalsResponseDto> {
  const query = buildQuery({
    environment_id: filters.environment_id,
    range: filters.range,
  });
  const base = `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability`;
  const path = filters.service_id
    ? `${base}/services/${encodeURIComponent(filters.service_id)}/golden-signals/${query}`
    : `${base}/golden-signals/${query}`;
  return requestJson<GoldenSignalsResponseDto>(path, options);
}

export async function getServiceObservabilityWorkspace(
  orgSlug: string,
  serviceId: string,
  filters: {
    environment_id?: string;
    range?: ObservabilityRange;
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<ServiceObservabilityWorkspaceDto> {
  const query = buildQuery({
    environment_id: filters.environment_id,
    range: filters.range,
  });
  return requestJson<ServiceObservabilityWorkspaceDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/services/${encodeURIComponent(serviceId)}/workspace/${query}`,
    options
  );
}

export async function exploreObservabilityMetrics(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    series_id?: string;
    metric_name?: string;
    aggregation?: MetricAggregation;
    group_by?: string;
    range?: ObservabilityRange;
    compare?: 'previous_period' | '';
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<MetricsExplorerResponseDto> {
  const query = buildQuery({
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    series_id: filters.series_id,
    metric_name: filters.metric_name,
    aggregation: filters.aggregation,
    group_by: filters.group_by,
    range: filters.range,
    compare: filters.compare || undefined,
  });
  return requestJson<MetricsExplorerResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/metrics/explorer/${query}`,
    options
  );
}

export async function getObservabilityLogIntelligence(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    severity?: string;
    event_type?: string;
    source?: string;
    trace_id?: string;
    search?: string;
    range?: ObservabilityRange;
    limit?: number;
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<LogIntelligenceResponseDto> {
  const query = buildQuery(filters);
  return requestJson<LogIntelligenceResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/logs/intelligence/${query}`,
    options
  );
}

export async function listObservabilityTraces(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    status?: 'error' | 'ok' | '';
    min_duration_ms?: number;
    search?: string;
    range?: ObservabilityRange;
    limit?: number;
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<{
  range: string;
  window: { since: string; until: string };
  traces: TraceSummaryDto[];
}> {
  const query = buildQuery({
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    status: filters.status || undefined,
    min_duration_ms: filters.min_duration_ms,
    search: filters.search,
    range: filters.range,
    limit: filters.limit,
  });
  return requestJson(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/traces/${query}`,
    options
  );
}

export async function getObservabilityTraceDetail(
  orgSlug: string,
  traceId: string,
  options: ObservabilityClientOptions = {},
  context: {
    service_id?: string;
    environment_id?: string;
    request_id?: string;
    since?: string;
    until?: string;
  } = {}
): Promise<TraceDetailResponseDto> {
  const query = buildQuery({
    service_id: context.service_id,
    environment_id: context.environment_id,
    request_id: context.request_id,
    since: context.since,
    until: context.until,
  });
  return requestJson<TraceDetailResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/traces/${encodeURIComponent(traceId)}/${query}`,
    options
  );
}

export async function getObservabilityAnomalies(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    range?: ObservabilityRange;
  } = {},
  options: ObservabilityClientOptions = {}
): Promise<ObservabilityAnomaliesResponseDto> {
  const query = buildQuery({
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    range: filters.range,
  });
  return requestJson<ObservabilityAnomaliesResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/observability/anomalies/${query}`,
    options
  );
}
