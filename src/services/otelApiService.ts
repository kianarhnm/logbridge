/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage } from './authApiService';

export interface ApiServiceSummary {
  id: string;
  organization: string;
  name: string;
  slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
}

export interface ApiEnvironmentSummary {
  id: string;
  organization: string;
  service: string;
  name: string;
  slug: string;
  environment_type: string;
  is_restricted: boolean;
  lifecycle_status: string;
}

export interface OpenTelemetryConfigDto {
  expected_service_name?: string;
  expected_deployment_environment?: string;
  strict_resource_match?: boolean;
  enable_logs?: boolean;
  enable_metrics?: boolean;
  enable_traces?: boolean;
}

export type IntegrationHealthState =
  | 'healthy'
  | 'configured_no_telemetry'
  | 'failing'
  | 'disabled'
  | 'archived';

export interface ServiceIntegrationDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string;
  environment_slug: string;
  definition: string;
  definition_code: string;
  protocol: string;
  supported_signals: string[];
  monitoring_module: string;
  name: string;
  status: 'active' | 'disabled' | 'error' | 'archived';
  health_state?: IntegrationHealthState;
  config: OpenTelemetryConfigDto;
  config_version: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_error_code: string;
  last_error_summary: string;
  otlp_logs_path: string;
  otlp_metrics_path: string;
  otlp_traces_path?: string;
  created_by: string | null;
  updated_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface IntegrationCredentialDto {
  id: string;
  organization: string;
  integration: string;
  service: string;
  environment: string;
  name: string;
  key_id: string;
  status: 'active' | 'revoked';
  is_active: boolean;
  is_expired: boolean;
  expires_at: string | null;
  created_by: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
  rotated_from: string | null;
  last_used_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IntegrationCredentialSecretEnvelopeDto {
  integration?: ServiceIntegrationDto;
  otlp_endpoints?: {
    logs: string;
    metrics: string;
    traces?: string;
  };
  credential?: IntegrationCredentialDto;
  secret?: string;
  bearer_token?: string;
  warning?: string;
}

export interface IntegrationCheckRunDto {
  id: string;
  organization: string;
  integration: string;
  triggered_by: string | null;
  check_type: string;
  started_at: string;
  completed_at: string | null;
  status: 'success' | 'failure';
  failure_code: string;
  diagnostic_summary: string;
  details: {
    checks?:
      | Record<string, boolean>
      | Array<{
          name: string;
          ok: boolean;
          detail?: string;
        }>;
    health_state?: IntegrationHealthState;
    telemetry_received?: boolean;
    last_log_received_at?: string | null;
    last_metric_received_at?: string | null;
    [key: string]: unknown;
  };
  created_at: string;
}

export interface LogEventDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string;
  environment_slug: string;
  integration: string | null;
  monitoring_module: string;
  source: string;
  source_event_id: string;
  event_type: string;
  severity: string;
  message: string;
  occurred_at: string;
  received_at: string;
  attributes: Record<string, unknown>;
  fingerprint: string;
  created_at: string;
}

export interface MetricSeriesDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string;
  environment_slug: string;
  integration: string | null;
  monitoring_module: string;
  source: string;
  name: string;
  description: string;
  unit: string;
  metric_type: 'gauge' | 'sum';
  temporality: 'unspecified' | 'delta' | 'cumulative';
  is_monotonic: boolean | null;
  instrumentation_scope: Record<string, unknown>;
  resource_attributes: Record<string, unknown>;
  attributes: Record<string, unknown>;
  series_fingerprint: string;
  last_point_at: string | null;
  last_value: number | null;
  created_at: string;
  updated_at: string;
}

export interface MetricPointDto {
  id: string;
  series: string;
  timestamp: string;
  start_timestamp: string | null;
  value: number;
  value_type: 'int' | 'double';
  point_fingerprint: string;
  created_at: string;
}

export interface CreateOpenTelemetryIntegrationPayload {
  service_id: string;
  environment_id: string;
  name: string;
  config: OpenTelemetryConfigDto;
  create_credential: boolean;
  credential_name?: string;
  expires_at?: string | null;
}

export interface UpdateOpenTelemetryIntegrationPayload {
  name?: string;
  status?: 'active' | 'disabled';
  config?: OpenTelemetryConfigDto;
}

export interface OtelClientOptions {
  apiBaseUrl?: string;
  bearerToken?: string;
}

export interface LogStreamFreshnessDto {
  status: 'live' | 'delayed' | 'no_data';
  server_time: string;
  newest_occurred_at: string | null;
  newest_created_at: string | null;
  ingestion_lag_seconds: number | null;
}

export type LogStreamDataCompleteness =
  | 'complete'
  | 'best_effort_complete'
  | 'partial'
  | 'no_permitted_scope';

export type LogStreamTailState =
  | 'idle'
  | 'new_events_available'
  | 'backlog_detected'
  | 'backlog_paging'
  | 'backlog_drained'
  | 'late_arrival_recovery'
  | 'scan_limit_reached';

export type LogStreamTailPhase = 'steady' | 'backlog' | 'late_recovery';

export interface LogStreamRetrievalWindowDto {
  mode: 'history' | 'tail';
  strategy?: string;
  since: string | null;
  until: string | null;
  overlap_seconds: number;
  max_lookback_minutes: number | null;
  cursor_max_age_seconds: number;
}

export interface LogStreamCursorStateDto {
  used_cursor: boolean;
  next_cursor_present: boolean;
  tail_cursor_present: boolean;
  ttl_seconds: number;
  version?: number;
  phase?: LogStreamTailPhase | null;
  watermark?: string | null;
  burst_pages?: number;
  burst_rows?: number;
  max_burst_pages?: number;
  max_burst_rows?: number;
}

export interface LogStreamResponseDto {
  mode: 'history' | 'tail';
  results: LogEventDto[];
  next_cursor: string | null;
  tail_cursor: string | null;
  has_more: boolean;
  truncated?: boolean;
  tail_truncated?: boolean;
  tail_state?: LogStreamTailState | null;
  backlog_remaining?: boolean;
  backlog_pages_remaining?: number | null;
  scan_budget_exhausted?: boolean;
  scan_limit?: number;
  data_completeness?: LogStreamDataCompleteness;
  overlap_seconds: number;
  delivery_semantics: string;
  delivery_note: string;
  freshness: LogStreamFreshnessDto;
  retrieval_window?: LogStreamRetrievalWindowDto | null;
  cursor_state?: LogStreamCursorStateDto | null;
  request_id?: string | null;
  filters_applied?: Record<string, string>;
  scope?: {
    service_id: string | null;
    environment_id: string | null;
  };
}

export class OtelApiError extends Error {
  status: number;
  payload: unknown;
  retryAfterSeconds: number | null;

  constructor(
    status: number,
    message: string,
    payload?: unknown,
    retryAfterSeconds: number | null = null
  ) {
    super(message);
    this.name = 'OtelApiError';
    this.status = status;
    this.payload = payload;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function parseRetryAfterSeconds(headerValue: string | null | undefined): number | null {
  if (!headerValue) return null;
  const trimmed = headerValue.trim();
  if (!trimmed) return null;
  if (/^\d+(\.\d+)?$/.test(trimmed)) {
    const secs = Number(trimmed);
    return Number.isFinite(secs) && secs >= 0 ? Math.min(secs, 300) : null;
  }
  const dateMs = Date.parse(trimmed);
  if (Number.isNaN(dateMs)) return null;
  const deltaSecs = Math.ceil((dateMs - Date.now()) / 1000);
  return deltaSecs >= 0 ? Math.min(deltaSecs, 300) : 0;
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

async function requestJsonWithHeaders<T>(
  path: string,
  options: OtelClientOptions = {},
  init: RequestInit = {}
): Promise<{ data: T; headers: Headers | undefined }> {
  const { response, parsed } = await executeApiRequest(path, options, init);

  if (!response.ok) {
    const retryAfter = parseRetryAfterSeconds(response.headers?.get?.('Retry-After'));
    throw new OtelApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed,
      retryAfter
    );
  }

  return { data: parsed as T, headers: response.headers };
}

async function requestJson<T>(
  path: string,
  options: OtelClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { data } = await requestJsonWithHeaders<T>(path, options, init);
  return data;
}

function extractResults<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) {
    return payload as T[];
  }
  if (payload && typeof payload === 'object') {
    const obj = payload as { results?: unknown };
    if (Array.isArray(obj.results)) {
      return obj.results as T[];
    }
  }
  return [];
}

export async function listOrganizationServices(
  orgSlug: string,
  options: OtelClientOptions = {}
): Promise<ApiServiceSummary[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/`,
    options
  );
  return extractResults<ApiServiceSummary>(data);
}

export async function listServiceEnvironments(
  orgSlug: string,
  serviceId: string,
  options: OtelClientOptions = {}
): Promise<ApiEnvironmentSummary[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/environments/`,
    options
  );
  return extractResults<ApiEnvironmentSummary>(data);
}

export async function listServiceIntegrations(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    status?: string;
    definition_code?: string;
    include_archived?: boolean;
  } = {},
  options: OtelClientOptions = {}
): Promise<ServiceIntegrationDto[]> {
  const query = buildQuery({
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    status: filters.status,
    definition_code: filters.definition_code,
    include_archived: filters.include_archived ? 'true' : undefined,
  });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${query}`,
    options
  );
  return extractResults<ServiceIntegrationDto>(data);
}

export async function createOpenTelemetryIntegration(
  orgSlug: string,
  payload: CreateOpenTelemetryIntegrationPayload,
  options: OtelClientOptions = {}
): Promise<IntegrationCredentialSecretEnvelopeDto> {
  return requestJson<IntegrationCredentialSecretEnvelopeDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/opentelemetry/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function updateServiceIntegration(
  orgSlug: string,
  integrationId: string,
  payload: UpdateOpenTelemetryIntegrationPayload,
  options: OtelClientOptions = {}
): Promise<ServiceIntegrationDto> {
  const data = await requestJson<{ integration: ServiceIntegrationDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/`,
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
  return data.integration;
}

export async function deleteServiceIntegration(
  orgSlug: string,
  integrationId: string,
  options: OtelClientOptions = {}
): Promise<ServiceIntegrationDto> {
  const data = await requestJson<{ integration: ServiceIntegrationDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/`,
    options,
    {
      method: 'DELETE',
    }
  );
  return data.integration;
}

export async function restoreServiceIntegration(
  orgSlug: string,
  integrationId: string,
  statusTarget: 'disabled' | 'active' = 'disabled',
  options: OtelClientOptions = {}
): Promise<ServiceIntegrationDto> {
  const data = await requestJson<{ integration: ServiceIntegrationDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/restore/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ status: statusTarget }),
    }
  );
  return data.integration;
}

export async function listIntegrationCredentials(
  orgSlug: string,
  integrationId: string,
  includeInactive = false,
  options: OtelClientOptions = {}
): Promise<IntegrationCredentialDto[]> {
  const query = buildQuery({ include_inactive: includeInactive ? 'true' : undefined });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/credentials/${query}`,
    options
  );
  return extractResults<IntegrationCredentialDto>(data);
}

export async function createIntegrationCredential(
  orgSlug: string,
  integrationId: string,
  payload: { name: string; expires_at?: string | null },
  options: OtelClientOptions = {}
): Promise<IntegrationCredentialSecretEnvelopeDto> {
  return requestJson<IntegrationCredentialSecretEnvelopeDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/credentials/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function rotateIntegrationCredential(
  orgSlug: string,
  integrationId: string,
  credentialId: string,
  expiresAt?: string | null,
  options: OtelClientOptions = {}
): Promise<IntegrationCredentialSecretEnvelopeDto> {
  return requestJson<IntegrationCredentialSecretEnvelopeDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/credentials/${encodeURIComponent(credentialId)}/rotate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(expiresAt ? { expires_at: expiresAt } : {}),
    }
  );
}

export async function revokeIntegrationCredential(
  orgSlug: string,
  integrationId: string,
  credentialId: string,
  options: OtelClientOptions = {}
): Promise<IntegrationCredentialDto> {
  const data = await requestJson<{ credential: IntegrationCredentialDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/credentials/${encodeURIComponent(credentialId)}/revoke/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
  return data.credential;
}

export async function runIntegrationCheck(
  orgSlug: string,
  integrationId: string,
  options: OtelClientOptions = {}
): Promise<IntegrationCheckRunDto> {
  const data = await requestJson<{ check_run: IntegrationCheckRunDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/check/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
  return data.check_run;
}

export async function listIntegrationChecks(
  orgSlug: string,
  integrationId: string,
  options: OtelClientOptions = {}
): Promise<IntegrationCheckRunDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/integrations/${encodeURIComponent(integrationId)}/check/`,
    options
  );
  return extractResults<IntegrationCheckRunDto>(data);
}

export async function listTelemetryLogs(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    severity?: string;
    event_type?: string;
    source?: string;
    trace_id?: string;
    request_id?: string;
    correlation_id?: string;
    attr_key?: string;
    attr_value?: string;
    search?: string;
    since?: string;
    until?: string;
    limit?: number;
  } = {},
  options: OtelClientOptions = {}
): Promise<LogEventDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/telemetry/logs/${query}`,
    options
  );
  return extractResults<LogEventDto>(data);
}

export interface StreamTelemetryLogsFilters {
  mode?: 'history' | 'tail';
  cursor?: string;
  service_id?: string;
  environment_id?: string;
  severity?: string;
  event_type?: string;
  source?: string;
  trace_id?: string;
  request_id?: string;
  correlation_id?: string;
  attr_key?: string;
  attr_value?: string;
  search?: string;
  since?: string;
  until?: string;
  limit?: number;
}

export async function streamTelemetryLogs(
  orgSlug: string,
  filters: StreamTelemetryLogsFilters = {},
  options: OtelClientOptions = {},
  signal?: AbortSignal
): Promise<LogStreamResponseDto> {
  const query = buildQuery(filters as Record<string, string | number | boolean | undefined | null>);
  const { data, headers } = await requestJsonWithHeaders<
    Partial<LogStreamResponseDto> & { results?: LogEventDto[] }
  >(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/telemetry/logs/stream/${query}`,
    options,
    signal ? { signal } : undefined
  );
  const results = Array.isArray(data?.results) ? data.results : [];
  const mode: 'history' | 'tail' = data?.mode === 'tail' ? 'tail' : filters.mode || 'history';
  const hasMore = Boolean(data?.has_more);
  const truncated = typeof data?.truncated === 'boolean' ? data.truncated : hasMore;
  const scanLimit =
    typeof data?.scan_limit === 'number' && Number.isFinite(data.scan_limit)
      ? data.scan_limit
      : undefined;
  const validCompleteness: ReadonlySet<string> = new Set([
    'complete',
    'best_effort_complete',
    'partial',
    'no_permitted_scope',
  ]);
  const dataCompleteness =
    typeof data?.data_completeness === 'string' && validCompleteness.has(data.data_completeness)
      ? (data.data_completeness as LogStreamDataCompleteness)
      : undefined;
  const headerCorrelationId = headers?.get?.('X-Correlation-ID')?.trim() || '';
  const requestId =
    typeof data?.request_id === 'string' && data.request_id.trim()
      ? data.request_id.trim()
      : headerCorrelationId || null;

  let freshness: LogStreamFreshnessDto;
  if (data?.freshness && typeof data.freshness === 'object') {
    freshness = data.freshness;
  } else {
    // Graceful normalization for legacy `{ results: [...] }` payloads without fabricating timestamps.
    const newest = results[0] ?? null;
    const newestCreated = newest?.created_at ?? null;
    const lag =
      newestCreated !== null
        ? Math.max(0, Math.round((Date.now() - Date.parse(newestCreated)) / 100) / 10)
        : null;
    freshness = {
      status:
        newest === null
          ? 'no_data'
          : lag !== null && Number.isFinite(lag) && lag <= 60
          ? 'live'
          : 'delayed',
      server_time: new Date().toISOString(),
      newest_occurred_at: newest?.occurred_at ?? null,
      newest_created_at: newestCreated,
      ingestion_lag_seconds: lag !== null && Number.isFinite(lag) ? lag : null,
    };
  }

  const validTailStates: ReadonlySet<string> = new Set([
    'idle',
    'new_events_available',
    'backlog_detected',
    'backlog_paging',
    'backlog_drained',
    'late_arrival_recovery',
    'scan_limit_reached',
  ]);
  const tailState =
    typeof data?.tail_state === 'string' && validTailStates.has(data.tail_state)
      ? (data.tail_state as LogStreamTailState)
      : null;
  const tailTruncated =
    typeof data?.tail_truncated === 'boolean'
      ? data.tail_truncated
      : mode === 'tail'
      ? truncated
      : false;
  const backlogRemaining =
    typeof data?.backlog_remaining === 'boolean'
      ? data.backlog_remaining
      : mode === 'tail'
      ? tailTruncated
      : false;
  const backlogPagesRemaining =
    typeof data?.backlog_pages_remaining === 'number' &&
    Number.isFinite(data.backlog_pages_remaining) &&
    data.backlog_pages_remaining >= 0
      ? data.backlog_pages_remaining
      : null;
  const scanBudgetExhausted = Boolean(data?.scan_budget_exhausted);

  return {
    mode,
    results,
    next_cursor: typeof data?.next_cursor === 'string' ? data.next_cursor : null,
    tail_cursor: typeof data?.tail_cursor === 'string' ? data.tail_cursor : null,
    has_more: hasMore,
    truncated,
    tail_truncated: tailTruncated,
    tail_state: tailState,
    backlog_remaining: backlogRemaining,
    backlog_pages_remaining: backlogPagesRemaining,
    scan_budget_exhausted: scanBudgetExhausted,
    scan_limit: scanLimit,
    data_completeness: dataCompleteness,
    overlap_seconds: typeof data?.overlap_seconds === 'number' ? data.overlap_seconds : 0,
    delivery_semantics:
      typeof data?.delivery_semantics === 'string'
        ? data.delivery_semantics
        : 'best_effort_insertion_overlap',
    delivery_note: typeof data?.delivery_note === 'string' ? data.delivery_note : '',
    freshness,
    retrieval_window:
      data?.retrieval_window && typeof data.retrieval_window === 'object'
        ? data.retrieval_window
        : null,
    cursor_state:
      data?.cursor_state && typeof data.cursor_state === 'object' ? data.cursor_state : null,
    request_id: requestId,
    filters_applied: data?.filters_applied,
    scope: data?.scope,
  };
}

export async function listTelemetryMetricSeries(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    name?: string;
    metric_type?: string;
    search?: string;
    limit?: number;
  } = {},
  options: OtelClientOptions = {}
): Promise<MetricSeriesDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/telemetry/metrics/series/${query}`,
    options
  );
  return extractResults<MetricSeriesDto>(data);
}

export async function listTelemetryMetricPoints(
  orgSlug: string,
  seriesId: string,
  filters: {
    since?: string;
    until?: string;
    limit?: number;
  } = {},
  options: OtelClientOptions = {}
): Promise<{ series: MetricSeriesDto; points: MetricPointDto[] }> {
  const query = buildQuery(filters);
  const data = await requestJson<{ series: MetricSeriesDto; results: MetricPointDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/telemetry/metrics/series/${encodeURIComponent(seriesId)}/points/${query}`,
    options
  );
  return {
    series: data.series,
    points: Array.isArray(data.results) ? data.results : [],
  };
}
