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
export type SloStatus = 'active' | 'paused' | 'archived';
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

export type SloRiskTier =
  | 'critical'
  | 'high'
  | 'elevated'
  | 'watch'
  | 'unverified'
  | 'healthy'
  | 'archived';

export type SloBurnVelocity =
  | 'critical_dual_window'
  | 'fast_spike'
  | 'slow_sustained'
  | 'normal'
  | 'zero_burn'
  | 'none';

export interface SloForecastDto {
  forecast_status:
    | 'exhausted'
    | 'fast_depletion'
    | 'accelerating'
    | 'depleting_within_window'
    | 'sustainable'
    | 'stable'
    | 'unavailable';
  exhaustion_risk: 'critical' | 'high' | 'elevated' | 'low' | 'unknown';
  estimated_hours_to_exhaustion: number | null;
  sustained_hours_to_exhaustion: number | null;
  projected_exhaustion_at: string | null;
  effective_burn_rate: number | null;
  is_projection?: boolean;
  projection_basis?: string;
  projection_disclaimer?: string;
}

export interface SloTrendDeltaDto {
  direction: 'worsening' | 'improving' | 'stable' | 'insufficient_history';
  populated_days_count: number;
  total_days_count: number;
  recent_avg_consumed_pct: number | null;
  prior_avg_consumed_pct: number | null;
}

export interface SloScoreFactorDto {
  factor: string;
  label: string;
  points: number;
  evidence: string;
  kind: 'observed' | 'freshness' | 'posture' | string;
}

export interface SloEvidenceFactDto {
  key: string;
  label: string;
  value: string;
  is_projection: boolean;
}

export interface SloRiskExplanationDto {
  risk_tier: SloRiskTier;
  risk_score: number;
  is_verified_telemetry: boolean;
  summary: string;
  score_breakdown: SloScoreFactorDto[];
  observed_facts: SloEvidenceFactDto[];
  projected_estimates: SloEvidenceFactDto[];
}

export interface SloDependencyUpstreamDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  health_status: string;
  reasons: string[];
}

export interface SloDependencyDownstreamDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  health_status: string;
  hop_distance: number;
}

export interface SloDependencyImpactDto {
  degraded_upstream_count: number;
  degraded_upstream_services: SloDependencyUpstreamDto[];
  downstream_impacted_count: number;
  downstream_impacted_services: SloDependencyDownstreamDto[];
  blast_radius_level: 'none' | 'moderate' | 'high' | string;
  upstream_impact_explanation: string;
  downstream_blast_explanation: string;
}

export interface SloReliabilityTransitionDto {
  snapshot_id: string;
  evaluated_at: string;
  data_status: SloDataStatus;
  previous_status: SloDataStatus | null;
  status_changed: boolean;
  sli_value: number | null;
  sli_delta: number | null;
  burn_rate: number | null;
  burn_rate_delta: number | null;
  total_events: number;
}

export interface SloReliabilityHistoryDto {
  snapshot_count: number;
  previous_data_status: SloDataStatus | null;
  previous_evaluated_at: string | null;
  status_transition: string | null;
  status_changed: boolean;
  sli_delta: number | null;
  burn_rate_delta: number | null;
  consumed_budget_delta_pct: number | null;
  trajectory_summary: string;
  transitions: SloReliabilityTransitionDto[];
}

export interface SloPrioritizedActionDto {
  action_id: string;
  priority: 'P1' | 'P2' | 'P3' | string;
  rule_code: string;
  title: string;
  detail: string;
  evidence: string;
}

export interface SloIntelligenceDto {
  risk_tier: SloRiskTier;
  risk_score: number;
  burn_velocity: SloBurnVelocity;
  is_stale: boolean;
  evaluation_age_minutes: number | null;
  forecast: SloForecastDto;
  trend: SloTrendDeltaDto;
  degraded_upstream_count: number;
  degraded_upstream_services: string[];
  downstream_impacted_count: number;
  drivers: string[];
  recommended_actions: string[];
  prioritized_actions?: SloPrioritizedActionDto[];
  risk_explanation?: SloRiskExplanationDto;
  dependency_impact?: SloDependencyImpactDto;
  reliability_history?: SloReliabilityHistoryDto;
}

export interface SloBundleDto {
  slo: SloDto;
  latest_evaluation: SloEvaluationSnapshotDto | null;
  active_alert: SloLinkedAlertDto | null;
  active_incident: SloLinkedIncidentDto | null;
  recent_evaluations?: SloEvaluationSnapshotDto[];
  dependency_context?: SloDependencyContextDto;
  intelligence?: SloIntelligenceDto;
}

export interface SloIntelligenceRiskItemDto {
  slo_id: string;
  slo_name: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_slug: string | null;
  sli_type: SloType;
  target_pct: number;
  window_days: 7 | 30 | 90;
  data_status: SloDataStatus | 'unevaluated';
  sli_value: number | null;
  consumed_error_budget_pct: number | null;
  remaining_budget_share_pct: number | null;
  burn_rate: number | null;
  short_window_burn_rate: number | null;
  active_alert_id: string | null;
  active_alert_title?: string | null;
  active_incident_id: string | null;
  active_incident_title?: string | null;
  active_incident_status?: string | null;
  intelligence: SloIntelligenceDto;
}

export interface SloServiceRollupDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  health_status: string;
  total_slos: number;
  healthy: number;
  warning: number;
  breaching: number;
  exhausted: number;
  unverified: number;
  worst_burn_rate: number | null;
  min_remaining_budget_share_pct: number | null;
  active_incidents_count: number;
  degraded_upstream_count: number;
}

export interface SloOrgTrendPointDto {
  date: string;
  slos_reporting: number;
  avg_consumed_error_budget_pct: number | null;
  breaching_count: number;
}

export interface SloIntelligenceOverviewDto {
  generated_at: string;
  stale_after_minutes: number;
  summary: {
    total_slos: number;
    active_slos: number;
    archived_slos: number;
    evaluated_qualified_count: number;
    unverified_count: number;
    meeting_objective_count: number;
    at_risk_count: number;
    reliability_attainment_pct: number | null;
    average_availability_sli_pct: number | null;
    average_consumed_budget_pct: number | null;
    highest_burn_rate: number | null;
    stale_evaluations_count: number;
    linked_open_alerts_count: number;
    linked_open_incidents_count: number;
    critical_risk_count?: number;
    high_risk_count?: number;
    status_transitions_detected?: number;
    degraded_upstream_impacted_slos?: number;
    status_counts: Record<string, number>;
  };
  sli_type_breakdown: Record<
    string,
    {
      total: number;
      meeting_objective: number;
      at_risk: number;
      unverified: number;
    }
  >;
  risk_queue: SloIntelligenceRiskItemDto[];
  service_reliability_rollup: SloServiceRollupDto[];
  trend_series: SloOrgTrendPointDto[];
}

export interface SloBulkEvaluatePayload {
  service_id?: string | null;
  environment_id?: string | null;
  stale_only?: boolean;
  stale_minutes?: number;
}

export interface SloBulkEvaluateResponseDto {
  evaluated_at: string;
  evaluated_count: number;
  skipped_count: number;
  results: SloBundleDto[];
  skipped: Array<{ slo_id: string; slo_name: string; reason: string }>;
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

export async function getSloIntelligenceOverview(
  orgSlug: string,
  filters: SloListFilters & { stale_minutes?: number } = {},
  options: BackendApiClientOptions = {}
): Promise<SloIntelligenceOverviewDto | null> {
  const sp = new URLSearchParams();
  if (filters.service_id) sp.set('service_id', filters.service_id);
  if (filters.environment_id) sp.set('environment_id', filters.environment_id);
  if (filters.sli_type) sp.set('sli_type', filters.sli_type);
  if (filters.include_archived) sp.set('include_archived', 'true');
  if (filters.stale_minutes) sp.set('stale_minutes', String(filters.stale_minutes));
  const q = sp.toString();
  const parsed = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/intelligence/${q ? `?${q}` : ''}`,
    options
  );
  if (
    parsed &&
    typeof parsed === 'object' &&
    'summary' in parsed &&
    Array.isArray((parsed as SloIntelligenceOverviewDto).risk_queue)
  ) {
    return parsed as SloIntelligenceOverviewDto;
  }
  return null;
}

export async function bulkEvaluateSlos(
  orgSlug: string,
  payload: SloBulkEvaluatePayload = {},
  options: BackendApiClientOptions = {}
): Promise<SloBulkEvaluateResponseDto> {
  return requestJson<SloBulkEvaluateResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/slos/evaluate-all/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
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
