/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  resolveApiBaseUrl,
  type BackendApiClientOptions,
} from './authApiService';
import type {
  DependencyImpactSummaryDto,
  DownstreamImpactItemDto,
  ImpactIncidentDto,
  ImpactSloDto,
  UpstreamImpactItemDto,
} from './dependencyApiService';

export type SloType = 'availability' | 'error_rate' | 'latency';
export type SloStatus = 'active' | 'archived';
export type SloDataStatus =
  | 'healthy'
  | 'warning'
  | 'breaching'
  | 'exhausted'
  | 'no_data'
  | 'insufficient_telemetry'
  | 'unsupported_telemetry';

export interface SloDailySeriesPointDto {
  date: string;
  good_events: number;
  bad_events: number;
  total_events: number;
  sli_value: number | null;
  consumed_error_budget_pct: number | null;
}

export interface SloEvaluationSnapshotDto {
  id: string;
  slo_id: string;
  window_start: string;
  window_end: string;
  evaluated_at: string;
  data_status: SloDataStatus;
  status_reason: string;
  telemetry_source_used: string;
  good_events: number;
  bad_events: number;
  total_events: number;
  sli_value: number | null;
  target_pct: number;
  allowed_error_budget_pct: number;
  consumed_error_budget_pct: number | null;
  remaining_error_budget_pct: number | null;
  remaining_budget_share_pct: number | null;
  burn_rate: number | null;
  short_window_burn_rate: number | null;
  window_coverage_pct: number;
  is_incomplete_window: boolean;
  is_meeting_target: boolean | null;
  is_exhausted: boolean;
  breaching_burn_rate: boolean;
  alert_id: string | null;
  incident_id: string | null;
  daily_series: SloDailySeriesPointDto[];
  evaluation_metadata: Record<string, unknown>;
}

export interface SloLinkedAlertDto {
  id: string;
  title: string;
  status: string;
  severity: string;
  occurrence_count: number;
  first_detected_at: string;
  last_detected_at: string;
}

export interface SloLinkedIncidentDto {
  id: string;
  title: string;
  status: string;
  severity: string;
  occurrence_count: number;
  created_at: string;
}

export interface SloDto {
  id: string;
  organization_id: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  environment_name: string | null;
  monitoring_module: string;
  name: string;
  description: string;
  sli_type: SloType;
  target_pct: number;
  allowed_error_budget_pct: number;
  window_days: 7 | 30 | 90;
  evaluation_config: Record<string, unknown>;
  status: SloStatus;
  alert_rule_id: string | null;
  last_evaluated_at: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SloDependencyContextDto {
  upstream_dependencies: UpstreamImpactItemDto[];
  direct_dependents: DownstreamImpactItemDto[];
  inferred_potential_downstream: DownstreamImpactItemDto[];
  related_incidents: ImpactIncidentDto[];
  associated_slos: ImpactSloDto[];
  summary: DependencyImpactSummaryDto;
}

export interface SloBundleDto {
  slo: SloDto;
  latest_evaluation: SloEvaluationSnapshotDto | null;
  active_alert: SloLinkedAlertDto | null;
  active_incident: SloLinkedIncidentDto | null;
  recent_evaluations?: SloEvaluationSnapshotDto[];
  dependency_context?: SloDependencyContextDto;
}

export interface SloTelemetryCapabilitiesDto {
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  has_metrics: boolean;
  has_logs: boolean;
  available_metrics: Array<{
    name: string;
    metric_type: string;
    temporality: string;
    unit: string;
    last_point_at: string | null;
  }>;
  available_log_event_types: string[];
  available_log_sources: string[];
  numeric_log_attributes: string[];
  warnings: string[];
}

export interface SloListFilters {
  service_id?: string;
  environment_id?: string;
  sli_type?: SloType | '';
  include_archived?: boolean;
}

export interface SloCreatePayload {
  service_id: string;
  environment_id?: string | null;
  name: string;
  description?: string;
  sli_type: SloType;
  target_pct: number;
  window_days: 7 | 30 | 90;
  evaluation_config?: Record<string, unknown>;
}

export interface SloUpdatePayload {
  name?: string;
  description?: string;
  target_pct?: number;
  window_days?: 7 | 30 | 90;
  evaluation_config?: Record<string, unknown>;
}

export class SloApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'SloApiError';
    this.status = status;
    this.payload = payload;
  }
}

async function requestJson<T>(
  path: string,
  options: BackendApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new SloApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export async function listSlos(
  orgSlug: string,
  filters: SloListFilters = {},
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto[]> {
  const sp = new URLSearchParams();
  if (filters.service_id) sp.set('service_id', filters.service_id);
  if (filters.environment_id) sp.set('environment_id', filters.environment_id);
  if (filters.sli_type) sp.set('sli_type', filters.sli_type);
  if (filters.include_archived) sp.set('include_archived', 'true');
  const q = sp.toString();
  const data = await requestJson<{ results?: SloBundleDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${q ? `?${q}` : ''}`,
    options
  );
  return Array.isArray(data.results) ? data.results : [];
}

export async function getSloDetail(
  orgSlug: string,
  sloId: string,
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto> {
  return requestJson<SloBundleDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${encodeURIComponent(sloId)}/`,
    options
  );
}

export async function getSloTelemetryCapabilities(
  orgSlug: string,
  serviceId: string,
  environmentId?: string | null,
  options: BackendApiClientOptions = {}
): Promise<SloTelemetryCapabilitiesDto> {
  const sp = new URLSearchParams({ service_id: serviceId });
  if (environmentId) sp.set('environment_id', environmentId);
  return requestJson<SloTelemetryCapabilitiesDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/telemetry-capabilities/?${sp.toString()}`,
    options
  );
}

export async function createSlo(
  orgSlug: string,
  payload: SloCreatePayload,
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto> {
  return requestJson<SloBundleDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function updateSlo(
  orgSlug: string,
  sloId: string,
  payload: SloUpdatePayload,
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto> {
  return requestJson<SloBundleDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${encodeURIComponent(sloId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
}

export async function archiveSlo(
  orgSlug: string,
  sloId: string,
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto> {
  return requestJson<SloBundleDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${encodeURIComponent(sloId)}/archive/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}

export async function evaluateSlo(
  orgSlug: string,
  sloId: string,
  options: BackendApiClientOptions = {}
): Promise<SloBundleDto> {
  return requestJson<SloBundleDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${encodeURIComponent(sloId)}/evaluate/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}

export async function downloadSloExport(
  orgSlug: string,
  sloId: string,
  exportFormat: 'csv' | 'json' = 'csv',
  options: BackendApiClientOptions = {}
): Promise<{ filename: string; content: string; mimeType: string }> {
  const baseUrl = resolveApiBaseUrl(options.apiBaseUrl);
  const headers: Record<string, string> = {};
  if (options.bearerToken && options.bearerToken.trim()) {
    headers.Authorization = `Bearer ${options.bearerToken.trim()}`;
  }

  const response = await fetch(
    `${baseUrl}/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/${encodeURIComponent(sloId)}/export/?export_format=${encodeURIComponent(exportFormat)}`,
    {
      method: 'GET',
      credentials: 'include',
      headers,
    }
  );
  const content = await response.text();
  if (!response.ok) {
    let parsed: unknown = content;
    try {
      parsed = JSON.parse(content);
    } catch {
      // keep raw text fallback
    }
    throw new SloApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  const ext = exportFormat === 'json' ? 'json' : 'csv';
  return {
    filename: `${orgSlug}-slo-${sloId.slice(0, 8)}.${ext}`,
    content,
    mimeType: exportFormat === 'json' ? 'application/json' : 'text/csv;charset=utf-8;',
  };
}
