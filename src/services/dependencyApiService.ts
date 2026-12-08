/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  type BackendApiClientOptions,
} from './authApiService';

export type DependencyType = 'hard' | 'soft' | 'async';

export type DependencyProtocol =
  | 'unspecified'
  | 'http'
  | 'https'
  | 'grpc'
  | 'sql'
  | 'redis'
  | 'kafka'
  | 'amqp'
  | 'dns'
  | 'webhook'
  | 'other';

export type DependencyStatus = 'active' | 'inactive' | 'archived';

export type DependencySourceMode = 'manual' | 'observed';

export type ServiceHealthStatus =
  | 'healthy'
  | 'warning'
  | 'degraded'
  | 'maintenance'
  | 'archived'
  | 'unknown';

export interface ServiceDependencyDto {
  id: string;
  source_service: string;
  source_service_name: string;
  source_service_slug: string;
  target_service: string;
  target_service_name: string;
  target_service_slug: string;
  dependency_type: DependencyType;
  protocol: DependencyProtocol;
  status: DependencyStatus;
  source_mode: DependencySourceMode;
  description: string;
  metadata: Record<string, unknown>;
  evidence_summary: Record<string, unknown>;
  observed_confidence: number | null;
  last_observed_at: string | null;
  created_by: string;
  updated_by: string | null;
  archived_at: string | null;
  archived_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ServiceDependencyHistoryDto {
  id: string;
  organization: string;
  dependency: string | null;
  dependency_uuid: string;
  source_service: string;
  source_service_name: string;
  source_service_slug: string;
  target_service: string;
  target_service_name: string;
  target_service_slug: string;
  action:
    | 'created'
    | 'updated'
    | 'activated'
    | 'deactivated'
    | 'archived'
    | 'observed_refreshed'
    | 'deleted';
  actor: string | null;
  actor_email: string | null;
  summary: string;
  previous_state: Record<string, unknown>;
  new_state: Record<string, unknown>;
  created_at: string;
}

export interface TopologyNodeDto {
  service_id: string;
  name: string;
  slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
  owner_team_name: string | null;
  health_status: ServiceHealthStatus;
  has_monitoring_data: boolean;
  health_reasons: string[];
  active_incidents_count: number;
  active_alerts_count: number;
  slo_count: number;
  breaching_slo_count: number;
  upstream_count: number;
  downstream_count: number;
}

export interface TopologyEdgeDto {
  id: string;
  source_service_id: string;
  source_service_name: string;
  source_service_slug: string;
  target_service_id: string;
  target_service_name: string;
  target_service_slug: string;
  dependency_type: DependencyType;
  protocol: DependencyProtocol;
  status: DependencyStatus;
  source_mode: DependencySourceMode;
  description: string;
  observed_confidence: number | null;
  last_observed_at: string | null;
}

export interface DependencyTopologyDto {
  focus_service_id: string | null;
  nodes: TopologyNodeDto[];
  edges: TopologyEdgeDto[];
  summary: {
    total_services: number;
    total_edges: number;
    active_edges: number;
    inactive_edges: number;
    manual_edges: number;
    observed_edges: number;
    degraded_services: number;
    unknown_health_services: number;
  };
}

export interface ObservedCandidateDto {
  source_service_id: string;
  source_service_name: string;
  source_service_slug: string;
  target_service_id: string;
  target_service_name: string;
  target_service_slug: string;
  sample_count: number;
  confidence: number;
  inferred_protocol: DependencyProtocol;
  matched_attribute_keys: string[];
  sample_event_ids: string[];
  first_seen_at: string;
  last_seen_at: string;
  existing_dependency_id: string | null;
  existing_source_mode: DependencySourceMode | null;
  existing_status: DependencyStatus | null;
  would_create_cycle: boolean;
}

export interface ObservedScanResultDto {
  telemetry_events_scanned: number;
  lookback_days: number;
  min_evidence_count: number;
  candidates: ObservedCandidateDto[];
  insufficient_evidence: ObservedCandidateDto[];
}

export interface ObservedSyncResultDto {
  telemetry_events_scanned: number;
  created: ServiceDependencyDto[];
  refreshed: ServiceDependencyDto[];
  skipped_manual: Array<{
    source_service_id: string;
    target_service_id: string;
    reason: string;
  }>;
  skipped_cycle: Array<{
    source_service_id: string;
    target_service_id: string;
    reason: string;
  }>;
}

export interface ImpactPathNodeDto {
  service_id: string;
  service_name: string;
  service_slug: string;
}

export interface DownstreamImpactItemDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
  impact_classification: 'direct_dependent' | 'inferred_potential';
  hop_distance: number;
  dependency_type: DependencyType;
  protocol: DependencyProtocol;
  source_mode: DependencySourceMode | null;
  observed_health_status: ServiceHealthStatus;
  has_monitoring_data: boolean;
  confirmed_degraded: boolean;
  health_reasons: string[];
  potential_impact_reason: string;
  paths: ImpactPathNodeDto[][];
}

export interface UpstreamImpactItemDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
  relationship_tier: 'direct_upstream' | 'transitive_upstream';
  hop_distance: number;
  dependency_type: DependencyType;
  protocol: DependencyProtocol;
  source_mode: DependencySourceMode | null;
  observed_health_status: ServiceHealthStatus;
  has_monitoring_data: boolean;
  confirmed_degraded: boolean;
  health_reasons: string[];
  paths: ImpactPathNodeDto[][];
}

export interface ImpactIncidentDto {
  id: string;
  title: string;
  status: string;
  severity: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_slug: string | null;
  impact_role: string;
  is_context_incident: boolean;
  created_at: string;
}

export interface ImpactAlertDto {
  id: string;
  title: string;
  status: string;
  severity: string;
  occurrence_count: number;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_slug: string | null;
  impact_role: string;
  last_detected_at: string;
}

export interface ImpactSloDto {
  id: string;
  name: string;
  sli_type: string;
  target_pct: number;
  window_days: number;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_slug: string | null;
  impact_role: string;
  current_data_status: string;
  current_sli_value: number | null;
  remaining_budget_share_pct: number | null;
  potentially_at_risk: boolean;
}

export interface DependencyImpactSummaryDto {
  direct_dependent_count: number;
  inferred_potential_count: number;
  confirmed_degraded_downstream_count: number;
  upstream_count: number;
  degraded_upstream_count: number;
  related_active_incidents_count: number;
  related_active_alerts_count: number;
  associated_slos_count: number;
  potentially_at_risk_slos_count: number;
}

export interface DependencyImpactAnalysisDto {
  target_service: {
    service_id: string;
    service_name: string;
    service_slug: string;
    service_type: string;
    criticality: string;
    lifecycle_status: string;
    observed_health_status: ServiceHealthStatus;
    has_monitoring_data: boolean;
    health_reasons: string[];
  };
  context_incident: {
    id: string;
    title: string;
    status: string;
    severity: string;
  } | null;
  max_depth: number;
  direct_dependents: DownstreamImpactItemDto[];
  inferred_potential_downstream: DownstreamImpactItemDto[];
  upstream_dependencies: UpstreamImpactItemDto[];
  related_incidents: ImpactIncidentDto[];
  related_alerts: ImpactAlertDto[];
  associated_slos: ImpactSloDto[];
  summary: DependencyImpactSummaryDto;
}

export interface OrgDependencyFilters {
  service_id?: string;
  direction?: 'all' | 'outgoing' | 'incoming';
  status?: DependencyStatus | '';
  dependency_type?: DependencyType | '';
  protocol?: DependencyProtocol | '';
  source_mode?: DependencySourceMode | '';
  include_archived?: boolean;
}

export interface OrgDependencyCreatePayload {
  source_service_id: string;
  target_service_id: string;
  dependency_type?: DependencyType;
  protocol?: DependencyProtocol;
  status?: 'active' | 'inactive';
  description?: string;
  metadata?: Record<string, unknown>;
}

export interface OrgDependencyUpdatePayload {
  dependency_type?: DependencyType;
  protocol?: DependencyProtocol;
  status?: 'active' | 'inactive';
  description?: string;
  metadata?: Record<string, unknown>;
}

export class DependencyApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'DependencyApiError';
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
    throw new DependencyApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export async function getDependencyTopology(
  orgSlug: string,
  params: { include_archived?: boolean; service_id?: string; search?: string } = {},
  options: BackendApiClientOptions = {}
): Promise<DependencyTopologyDto> {
  const sp = new URLSearchParams();
  if (params.include_archived) sp.set('include_archived', 'true');
  if (params.service_id) sp.set('service_id', params.service_id);
  if (params.search?.trim()) sp.set('search', params.search.trim());
  const q = sp.toString();
  return requestJson<DependencyTopologyDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/topology/${q ? `?${q}` : ''}`,
    options
  );
}

export async function listOrgDependencies(
  orgSlug: string,
  filters: OrgDependencyFilters = {},
  options: BackendApiClientOptions = {}
): Promise<ServiceDependencyDto[]> {
  const sp = new URLSearchParams();
  if (filters.service_id) sp.set('service_id', filters.service_id);
  if (filters.direction && filters.direction !== 'all') sp.set('direction', filters.direction);
  if (filters.status) sp.set('status', filters.status);
  if (filters.dependency_type) sp.set('dependency_type', filters.dependency_type);
  if (filters.protocol) sp.set('protocol', filters.protocol);
  if (filters.source_mode) sp.set('source_mode', filters.source_mode);
  if (filters.include_archived) sp.set('include_archived', 'true');
  const q = sp.toString();
  const data = await requestJson<{ results?: ServiceDependencyDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/${q ? `?${q}` : ''}`,
    options
  );
  return Array.isArray(data.results) ? data.results : [];
}

export async function createOrgDependency(
  orgSlug: string,
  payload: OrgDependencyCreatePayload,
  options: BackendApiClientOptions = {}
): Promise<ServiceDependencyDto> {
  const data = await requestJson<{ dependency: ServiceDependencyDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/`,
    options,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return data.dependency;
}

export async function updateOrgDependency(
  orgSlug: string,
  dependencyId: string,
  payload: OrgDependencyUpdatePayload,
  options: BackendApiClientOptions = {}
): Promise<ServiceDependencyDto> {
  const data = await requestJson<{ dependency: ServiceDependencyDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/${encodeURIComponent(dependencyId)}/`,
    options,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return data.dependency;
}

export async function archiveOrgDependency(
  orgSlug: string,
  dependencyId: string,
  options: BackendApiClientOptions = {}
): Promise<ServiceDependencyDto> {
  const data = await requestJson<{ dependency: ServiceDependencyDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/${encodeURIComponent(dependencyId)}/archive/`,
    options,
    {
      method: 'POST',
    }
  );
  return data.dependency;
}

export async function listDependencyHistory(
  orgSlug: string,
  dependencyId: string,
  options: BackendApiClientOptions = {}
): Promise<ServiceDependencyHistoryDto[]> {
  const data = await requestJson<{ results?: ServiceDependencyHistoryDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/${encodeURIComponent(dependencyId)}/history/`,
    options
  );
  return Array.isArray(data.results) ? data.results : [];
}

export async function inspectObservedDependencies(
  orgSlug: string,
  params: { lookback_days?: number; min_evidence_count?: number } = {},
  options: BackendApiClientOptions = {}
): Promise<ObservedScanResultDto> {
  const sp = new URLSearchParams();
  if (params.lookback_days) sp.set('lookback_days', String(params.lookback_days));
  if (params.min_evidence_count) sp.set('min_evidence_count', String(params.min_evidence_count));
  const q = sp.toString();
  return requestJson<ObservedScanResultDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/observed/${q ? `?${q}` : ''}`,
    options
  );
}

export async function syncObservedDependencies(
  orgSlug: string,
  payload: {
    lookback_days?: number;
    min_evidence_count?: number;
    pairs?: Array<{ source_service_id: string; target_service_id: string }> | null;
  } = {},
  options: BackendApiClientOptions = {}
): Promise<ObservedSyncResultDto> {
  return requestJson<ObservedSyncResultDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/observed/`,
    options,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
}

export async function runDependencyImpactAnalysis(
  orgSlug: string,
  params: { service_id?: string; incident_id?: string; max_depth?: number },
  options: BackendApiClientOptions = {}
): Promise<DependencyImpactAnalysisDto> {
  const sp = new URLSearchParams();
  if (params.service_id) sp.set('service_id', params.service_id);
  if (params.incident_id) sp.set('incident_id', params.incident_id);
  if (params.max_depth) sp.set('max_depth', String(params.max_depth));
  return requestJson<DependencyImpactAnalysisDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/dependencies/impact-analysis/?${sp.toString()}`,
    options
  );
}
