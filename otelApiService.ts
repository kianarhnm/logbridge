/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { getDefaultApiBaseUrl } from './apiConfig';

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
}

export type IntegrationHealthState =
  | 'healthy'
  | 'configured_no_telemetry'
  | 'failing'
  | 'disabled';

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
  status: 'active' | 'disabled' | 'error';
  health_state?: IntegrationHealthState;
  config: OpenTelemetryConfigDto;
  config_version: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_error_code: string;
  last_error_summary: string;
  otlp_logs_path: string;
  otlp_metrics_path: string;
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

export class OtelApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'OtelApiError';
    this.status = status;
    this.payload = payload;
  }
}

function normalizeBaseUrl(baseUrl?: string): string {
  if (!baseUrl || !baseUrl.trim()) return getDefaultApiBaseUrl();
  return baseUrl.trim().replace(/\/+$/, '');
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

function extractErrorMessage(status: number, payload: unknown): string {
  if (typeof payload === 'string' && payload.trim()) {
    return payload.trim();
  }
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>;
    if (typeof obj.detail === 'string' && obj.detail.trim()) {
      return obj.detail.trim();
    }
    const messages: string[] = [];
    for (const [key, val] of Object.entries(obj)) {
      if (Array.isArray(val) && val.length > 0) {
        messages.push(`${key}: ${val.map(String).join(', ')}`);
      } else if (typeof val === 'string' && val.trim()) {
        messages.push(`${key}: ${val.trim()}`);
      }
    }
    if (messages.length > 0) {
      return messages.join(' | ');
    }
  }
  return `HTTP ${status}`;
}

async function requestJson<T>(
  path: string,
  options: OtelClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const base = normalizeBaseUrl(options.apiBaseUrl);
  const url = `${base}${path}`;
  const headers = new Headers(init.headers);
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (options.bearerToken && options.bearerToken.trim()) {
    headers.set('Authorization', `Bearer ${options.bearerToken.trim()}`);
  }

  const response = await fetch(url, {
    credentials: 'include',
    ...init,
    headers,
  });

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!response.ok) {
    throw new OtelApiError(
      response.status,
      extractErrorMessage(response.status, parsed),
      parsed
    );
  }

  return parsed as T;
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
  } = {},
  options: OtelClientOptions = {}
): Promise<ServiceIntegrationDto[]> {
  const query = buildQuery(filters);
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
    source?: string;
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
