/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  type BackendApiClientOptions,
} from './authApiService';
import type { BadgeTone } from '../components/ui/StatusBadge';

export type ChangeType =
  | 'deployment'
  | 'release'
  | 'configuration'
  | 'infrastructure'
  | 'database_migration'
  | 'network'
  | 'security_policy'
  | 'maintenance';

export type ChangeStatus =
  | 'planned'
  | 'in_progress'
  | 'completed'
  | 'rolled_back'
  | 'failed'
  | 'cancelled';

export type AssociationLevel =
  | 'strongly_associated'
  | 'potentially_related'
  | 'temporally_correlated'
  | 'insufficient_evidence';

export type EnvironmentTypeOption =
  | ''
  | 'development'
  | 'staging'
  | 'production'
  | 'custom';

export type ChangeTimeRange = '' | '1h' | '6h' | '24h' | '7d' | '30d' | '90d';

export type ChangeIngestionSource = 'manual' | 'webhook';

export type ChangeVerificationStatus = 'manual' | 'verified';

export interface ChangeUserDto {
  id: string;
  email: string;
}

export interface ChangeAffectedServiceDto {
  id: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_name: string | null;
  environment_slug: string | null;
  environment_type: string | null;
}

export interface MetricDeltaDto {
  status: 'comparable' | 'partial' | 'unavailable' | string;
  unit: string;
  baseline: number | null;
  post: number | null;
  delta: number | null;
  delta_pct: number | null;
  direction: 'degraded' | 'improved' | 'unchanged' | 'increased' | 'decreased' | 'unavailable' | string;
  baseline_status: string;
  post_status: string;
  baseline_source: string;
  post_source: string;
  note: string;
}

export interface TelemetryComparisonDto {
  status: 'evaluated' | 'permission_denied' | 'no_permitted_environments' | 'redacted' | string;
  analyzed_environment_count: number;
  reason?: string;
  error_rate_pct?: MetricDeltaDto;
  availability_pct?: MetricDeltaDto;
  latency_p95_ms?: MetricDeltaDto;
  traffic_count?: MetricDeltaDto;
}

export interface DependencyNodeDto {
  service_id: string;
  name: string;
  slug: string;
  service_type: string;
  criticality: string;
  health_status: string;
  has_monitoring_data: boolean;
  relationship: 'direct' | 'direct_dependent' | 'transitive_dependent' | 'upstream' | string;
  hop_depth: number;
  dependency_type?: string;
  protocol?: string;
  via_service_id?: string;
}

export interface DependencyEdgeDto {
  id: string;
  source_service_id: string;
  source_service_slug: string;
  source_service_name: string;
  target_service_id: string;
  target_service_slug: string;
  target_service_name: string;
  dependency_type: string;
  protocol: string;
  direction: 'dependent' | 'upstream' | string;
  hop_depth: number;
}

export interface ChangeAlertDto {
  id: string;
  title: string;
  severity: string;
  status: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  occurrence_count: number;
  detected_at: string;
  last_detected_at: string;
  impact_scope: 'direct' | 'dependent' | string;
  hop_depth: number;
}

export interface ChangeIncidentDto {
  id: string;
  title: string;
  severity: string;
  priority: string;
  status: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  first_detected_at: string;
  impact_scope: 'direct' | 'dependent' | string;
  hop_depth: number;
  explicitly_linked: boolean;
  relationship_label: AssociationLevel | null;
  rationale: string;
}

export interface ChangeIncidentLinkDto {
  id: string;
  change_event_id: string;
  incident_id: string;
  incident_title: string;
  incident_status: string;
  incident_severity: string;
  incident_priority: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  first_detected_at: string;
  relationship_label: AssociationLevel;
  rationale: string;
  linked_by: ChangeUserDto | null;
  linked_at: string;
}

export interface ChangeSloImpactDto {
  slo_id: string;
  slo_name: string;
  sli_type: string;
  target_pct: number;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  impact_scope: 'direct' | 'dependent' | string;
  baseline_status: string | null;
  post_status: string | null;
  baseline_sli_value: number | null;
  post_sli_value: number | null;
  sli_delta: number | null;
  baseline_consumed_budget_pct: number | null;
  post_consumed_budget_pct: number | null;
  budget_consumed_delta_pct: number | null;
  post_evaluated_at: string | null;
  regressed: boolean;
}

export interface ConcurrentChangeDto {
  id: string;
  title: string;
  change_type: ChangeType | string;
  status: ChangeStatus | string;
  started_at: string;
  service_ids: string[];
}

export interface ChangeTimelineEntryDto {
  kind:
    | 'change_started'
    | 'change_completed'
    | 'change_rolled_back'
    | 'alert'
    | 'incident'
    | 'slo_regression'
    | 'concurrent_change'
    | string;
  timestamp: string;
  title: string;
  detail: string;
  service_id: string | null;
  environment_id: string | null;
  required_permission: string | null;
  entity_id: string;
}

export interface EvidenceEntryDto {
  code: string;
  message: string;
  source: string;
  service_id: string | null;
  service_slug: string | null;
  environment_id: string | null;
  required_permission: string | null;
  timestamp: string | null;
}

export interface ChangeImpactAnalysisDto {
  id: string;
  change_event_id: string;
  created_at: string;
  analyzed_by: ChangeUserDto | null;
  baseline_window_minutes: number;
  post_window_minutes: number;
  baseline_start: string;
  baseline_end: string;
  post_start: string;
  post_end: string;
  association_level: AssociationLevel;
  confidence_score: number | null;
  summary: string;
  has_sufficient_telemetry: boolean;
  redacted_for_scope: boolean;
  direct_services_count: number;
  dependent_services_count: number;
  alerts_count: number;
  incidents_count: number;
  slo_regressions_count: number;
  degraded_dimensions: string[];
  direct_services: DependencyNodeDto[];
  dependent_services: DependencyNodeDto[];
  upstream_services: DependencyNodeDto[];
  dependency_edges: DependencyEdgeDto[];
  telemetry_comparison: TelemetryComparisonDto;
  alerts: ChangeAlertDto[];
  incidents: ChangeIncidentDto[];
  slo_impacts: ChangeSloImpactDto[];
  concurrent_changes: ConcurrentChangeDto[];
  timeline: ChangeTimelineEntryDto[];
  observed_facts: EvidenceEntryDto[];
  temporal_correlations: EvidenceEntryDto[];
  potential_relationships: EvidenceEntryDto[];
  unverified_hypotheses: EvidenceEntryDto[];
  limitations: string[];
}

export interface ChangeLatestAnalysisCompactDto {
  id: string;
  created_at: string;
  association_level: AssociationLevel;
  confidence_score: number | null;
  redacted_for_scope: boolean;
  has_sufficient_telemetry?: boolean;
  alerts_count: number;
  incidents_count: number;
  slo_regressions_count: number;
  dependent_services_count: number;
}

export interface ChangeAnalysisHistoryItemDto {
  id: string;
  created_at: string;
  analyzed_by: ChangeUserDto | null;
  baseline_window_minutes: number;
  post_window_minutes: number;
  association_level: AssociationLevel;
  confidence_score: number | null;
  redacted_for_scope: boolean;
  alerts_count: number;
  incidents_count: number;
  slo_regressions_count: number;
}

export interface ChangeSummaryDto {
  id: string;
  title: string;
  change_type: ChangeType;
  status: ChangeStatus;
  environment_type: EnvironmentTypeOption;
  started_at: string;
  completed_at: string | null;
  rolled_back_at: string | null;
  initiator: ChangeUserDto | null;
  initiator_membership_id: string | null;
  initiator_label: string;
  release_identifier: string;
  ingestion_source?: ChangeIngestionSource;
  verification_status?: ChangeVerificationStatus;
  provider?: string;
  external_event_id?: string;
  commit_sha?: string;
  deployment_url?: string;
  event_timestamp?: string | null;
  ingested_at?: string | null;
  affected_services: ChangeAffectedServiceDto[];
  hidden_services_count: number;
  linked_incidents_count: number;
  analyses_count: number;
  latest_analysis: ChangeLatestAnalysisCompactDto | null;
  created_at: string;
  updated_at: string;
}

export interface ChangeCapabilitiesDto {
  can_update: boolean;
  can_analyze: boolean;
  can_link_incident: boolean;
}

export interface ChangeDetailDto extends Omit<ChangeSummaryDto, 'latest_analysis'> {
  description: string;
  rollback_plan: string;
  rollback_reference: string;
  metadata: Record<string, unknown>;
  created_by: ChangeUserDto | null;
  updated_by: ChangeUserDto | null;
  linked_incidents: ChangeIncidentLinkDto[];
  latest_analysis: ChangeImpactAnalysisDto | null;
  analysis_history: ChangeAnalysisHistoryItemDto[];
  capabilities: ChangeCapabilitiesDto;
}

export interface PaginatedChangesDto {
  count: number;
  next: string | null;
  previous: string | null;
  results: ChangeSummaryDto[];
}

export interface PaginatedAnalysesDto {
  count: number;
  next: string | null;
  previous: string | null;
  results: ChangeImpactAnalysisDto[];
}

export interface ChangeListFilters {
  search?: string;
  change_type?: ChangeType | '';
  status?: ChangeStatus | '';
  service_id?: string;
  environment_id?: string;
  environment_type?: EnvironmentTypeOption;
  ingestion_source?: ChangeIngestionSource | '';
  provider?: string;
  range?: ChangeTimeRange;
  since?: string;
  until?: string;
  page?: number;
  page_size?: number;
}

export interface ChangeAffectedServiceInput {
  service_id: string;
  environment_id?: string | null;
}

export interface ChangeCreatePayload {
  title: string;
  description?: string;
  change_type: ChangeType;
  status?: ChangeStatus;
  environment_type?: EnvironmentTypeOption;
  started_at: string;
  completed_at?: string | null;
  initiator_membership_id?: string | null;
  initiator_label?: string;
  release_identifier?: string;
  rollback_plan?: string;
  rollback_reference?: string;
  rolled_back_at?: string | null;
  metadata?: Record<string, unknown>;
  affected_services: ChangeAffectedServiceInput[];
  auto_analyze?: boolean;
  baseline_window_minutes?: number;
  post_window_minutes?: number;
}

export interface ChangeUpdatePayload {
  title?: string;
  description?: string;
  change_type?: ChangeType;
  status?: ChangeStatus;
  environment_type?: EnvironmentTypeOption;
  started_at?: string;
  completed_at?: string | null;
  initiator_membership_id?: string | null;
  initiator_label?: string;
  release_identifier?: string;
  rollback_plan?: string;
  rollback_reference?: string;
  rolled_back_at?: string | null;
  metadata?: Record<string, unknown>;
  affected_services?: ChangeAffectedServiceInput[];
}

export interface ChangeAnalyzePayload {
  baseline_window_minutes?: number;
  post_window_minutes?: number;
  max_depth?: number;
}

export interface ChangeIncidentLinkPayload {
  incident_id: string;
  relationship_label?: AssociationLevel;
  rationale?: string;
}

export type TemporalPosition = 'before' | 'during' | 'after';

export type RelatedChangeAssociationSource = 'explicit_link' | 'temporal_window';

export interface IncidentRelatedChangeDto {
  id: string;
  title: string;
  change_type: ChangeType;
  status: ChangeStatus;
  environment_type: EnvironmentTypeOption;
  started_at: string;
  completed_at: string | null;
  rolled_back_at: string | null;
  release_identifier: string;
  ingestion_source?: ChangeIngestionSource;
  verification_status?: ChangeVerificationStatus;
  provider?: string;
  external_event_id?: string;
  commit_sha?: string;
  deployment_url?: string;
  event_timestamp?: string | null;
  ingested_at?: string | null;
  initiator: ChangeUserDto | null;
  initiator_label: string;
  affected_services: ChangeAffectedServiceDto[];
  hidden_services_count: number;
  association_source: RelatedChangeAssociationSource;
  link_id: string | null;
  relationship_label: AssociationLevel;
  rationale: string;
  linked_by: ChangeUserDto | null;
  linked_at: string | null;
  temporal_position: TemporalPosition;
  temporal_offset_minutes: number;
  overlapped_incident_start: boolean;
  analyses_count: number;
  latest_analysis: ChangeLatestAnalysisCompactDto | null;
  latest_analysis_detail: ChangeImpactAnalysisDto | null;
  can_link: boolean;
  can_unlink: boolean;
}

export interface IncidentRelatedChangesCapabilitiesDto {
  can_link_any_change: boolean;
  can_edit_incident: boolean;
  org_is_operational: boolean;
  org_status: string;
}

export interface IncidentRelatedChangesResponseDto {
  incident_id: string;
  incident_detected_at: string;
  incident_ended_at: string | null;
  window_hours: number;
  window_start: string | null;
  window_end: string | null;
  count: number;
  next: string | null;
  previous: string | null;
  results: IncidentRelatedChangeDto[];
  candidate_changes: IncidentRelatedChangeDto[];
  capabilities: IncidentRelatedChangesCapabilitiesDto;
  non_causal_notice: string;
}

export interface IncidentRelatedChangesQuery {
  include_candidates?: boolean;
  include_analysis?: boolean;
  window_hours?: number;
  page?: number;
  page_size?: number;
}

export type ChangeIngestionCredentialStatus = 'active' | 'revoked' | 'rotated';

export interface ChangeIngestionCredentialDto {
  id: string;
  name: string;
  key_id: string;
  provider: string;
  status: ChangeIngestionCredentialStatus;
  service_id: string | null;
  service_slug: string | null;
  service_name: string | null;
  environment_id: string | null;
  environment_slug: string | null;
  environment_name: string | null;
  rotated_from_id: string | null;
  created_by: ChangeUserDto | null;
  created_at: string;
  revoked_at: string | null;
  revoked_by: ChangeUserDto | null;
  last_used_at: string | null;
}

export interface ChangeIngestionCredentialCreatePayload {
  name: string;
  provider?: string;
  service_id?: string | null;
  environment_id?: string | null;
}

export interface ChangeIngestionCredentialSecretEnvelopeDto {
  credential: ChangeIngestionCredentialDto;
  signing_secret: string;
  warning: string;
}

export type ChangeClientOptions = BackendApiClientOptions;

export class ChangeImpactApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'ChangeImpactApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildQuery(
  params: Record<string, string | number | boolean | undefined | null>
): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value).trim() !== '') {
      sp.set(key, String(value).trim());
    }
  });
  const encoded = sp.toString();
  return encoded ? `?${encoded}` : '';
}

async function requestJson<T>(
  path: string,
  options: ChangeClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new ChangeImpactApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export async function listChanges(
  orgSlug: string,
  filters: ChangeListFilters = {},
  options: ChangeClientOptions = {}
): Promise<PaginatedChangesDto> {
  const query = buildQuery({
    search: filters.search,
    change_type: filters.change_type,
    status: filters.status,
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    environment_type: filters.environment_type,
    ingestion_source: filters.ingestion_source,
    provider: filters.provider,
    range: filters.range,
    since: filters.since,
    until: filters.until,
    page: filters.page,
    page_size: filters.page_size,
  });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${query}`,
    options
  );
  if (Array.isArray(data)) {
    return {
      count: data.length,
      next: null,
      previous: null,
      results: data as ChangeSummaryDto[],
    };
  }
  const obj = (data || {}) as Partial<PaginatedChangesDto>;
  const results = Array.isArray(obj.results) ? obj.results : [];
  return {
    count: typeof obj.count === 'number' ? obj.count : results.length,
    next: typeof obj.next === 'string' ? obj.next : null,
    previous: typeof obj.previous === 'string' ? obj.previous : null,
    results,
  };
}

export async function createChange(
  orgSlug: string,
  payload: ChangeCreatePayload,
  options: ChangeClientOptions = {}
): Promise<ChangeDetailDto> {
  return requestJson<ChangeDetailDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function getChange(
  orgSlug: string,
  changeId: string,
  options: ChangeClientOptions = {}
): Promise<ChangeDetailDto> {
  return requestJson<ChangeDetailDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/`,
    options
  );
}

export async function updateChange(
  orgSlug: string,
  changeId: string,
  payload: ChangeUpdatePayload,
  options: ChangeClientOptions = {}
): Promise<ChangeDetailDto> {
  return requestJson<ChangeDetailDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/`,
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export async function analyzeChange(
  orgSlug: string,
  changeId: string,
  payload: ChangeAnalyzePayload = {},
  options: ChangeClientOptions = {}
): Promise<ChangeImpactAnalysisDto> {
  return requestJson<ChangeImpactAnalysisDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/analyze/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function listChangeAnalyses(
  orgSlug: string,
  changeId: string,
  params: { page?: number; page_size?: number } = {},
  options: ChangeClientOptions = {}
): Promise<PaginatedAnalysesDto> {
  const query = buildQuery({ page: params.page, page_size: params.page_size });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/analyses/${query}`,
    options
  );
  if (Array.isArray(data)) {
    return {
      count: data.length,
      next: null,
      previous: null,
      results: data as ChangeImpactAnalysisDto[],
    };
  }
  const obj = (data || {}) as Partial<PaginatedAnalysesDto>;
  const results = Array.isArray(obj.results) ? obj.results : [];
  return {
    count: typeof obj.count === 'number' ? obj.count : results.length,
    next: typeof obj.next === 'string' ? obj.next : null,
    previous: typeof obj.previous === 'string' ? obj.previous : null,
    results,
  };
}

export async function getChangeAnalysis(
  orgSlug: string,
  changeId: string,
  analysisId: string,
  options: ChangeClientOptions = {}
): Promise<ChangeImpactAnalysisDto> {
  return requestJson<ChangeImpactAnalysisDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/analyses/${encodeURIComponent(analysisId)}/`,
    options
  );
}

export async function listChangeIncidents(
  orgSlug: string,
  changeId: string,
  options: ChangeClientOptions = {}
): Promise<ChangeIncidentLinkDto[]> {
  const data = await requestJson<{ results?: ChangeIncidentLinkDto[] } | ChangeIncidentLinkDto[]>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/incidents/`,
    options
  );
  if (Array.isArray(data)) return data;
  return Array.isArray(data?.results) ? data.results : [];
}

export async function linkIncidentToChange(
  orgSlug: string,
  changeId: string,
  payload: ChangeIncidentLinkPayload,
  options: ChangeClientOptions = {}
): Promise<ChangeIncidentLinkDto> {
  return requestJson<ChangeIncidentLinkDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/incidents/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function unlinkIncidentFromChange(
  orgSlug: string,
  changeId: string,
  incidentId: string,
  options: ChangeClientOptions = {}
): Promise<void> {
  const { response, parsed } = await executeApiRequest(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(changeId)}/incidents/${encodeURIComponent(incidentId)}/`,
    options,
    { method: 'DELETE' }
  );
  if (response.status === 204 || response.ok) {
    return;
  }
  throw new ChangeImpactApiError(
    response.status,
    extractApiErrorMessage(response.status, parsed),
    parsed
  );
}

export async function listIncidentRelatedChanges(
  orgSlug: string,
  incidentId: string,
  params: IncidentRelatedChangesQuery = {},
  options: ChangeClientOptions = {}
): Promise<IncidentRelatedChangesResponseDto> {
  const query = buildQuery({
    include_candidates: params.include_candidates,
    include_analysis: params.include_analysis,
    window_hours: params.window_hours,
    page: params.page,
    page_size: params.page_size,
  });
  const data = await requestJson<Partial<IncidentRelatedChangesResponseDto>>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/changes/${query}`,
    options
  );
  const results = Array.isArray(data?.results) ? data.results : [];
  const candidates = Array.isArray(data?.candidate_changes) ? data.candidate_changes : [];
  const caps = data?.capabilities;
  return {
    incident_id: typeof data?.incident_id === 'string' ? data.incident_id : incidentId,
    incident_detected_at: typeof data?.incident_detected_at === 'string' ? data.incident_detected_at : '',
    incident_ended_at: typeof data?.incident_ended_at === 'string' ? data.incident_ended_at : null,
    window_hours: typeof data?.window_hours === 'number' ? data.window_hours : 24,
    window_start: typeof data?.window_start === 'string' ? data.window_start : null,
    window_end: typeof data?.window_end === 'string' ? data.window_end : null,
    count: typeof data?.count === 'number' ? data.count : results.length,
    next: typeof data?.next === 'string' ? data.next : null,
    previous: typeof data?.previous === 'string' ? data.previous : null,
    results,
    candidate_changes: candidates,
    capabilities: {
      can_link_any_change: Boolean(caps?.can_link_any_change),
      can_edit_incident: Boolean(caps?.can_edit_incident),
      org_is_operational: caps?.org_is_operational !== undefined ? Boolean(caps.org_is_operational) : true,
      org_status: typeof caps?.org_status === 'string' ? caps.org_status : 'active',
    },
    non_causal_notice:
      typeof data?.non_causal_notice === 'string' ? data.non_causal_notice : '',
  };
}

export async function listChangeIngestionCredentials(
  orgSlug: string,
  filters: {
    status?: ChangeIngestionCredentialStatus | '';
    service_id?: string;
    environment_id?: string;
    provider?: string;
  } = {},
  options: ChangeClientOptions = {}
): Promise<ChangeIngestionCredentialDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<{ results?: ChangeIngestionCredentialDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/ingestion-credentials/${query}`,
    options
  );
  return Array.isArray(data?.results) ? data.results : [];
}

export async function createChangeIngestionCredential(
  orgSlug: string,
  payload: ChangeIngestionCredentialCreatePayload,
  options: ChangeClientOptions = {}
): Promise<ChangeIngestionCredentialSecretEnvelopeDto> {
  return requestJson<ChangeIngestionCredentialSecretEnvelopeDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/ingestion-credentials/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function rotateChangeIngestionCredential(
  orgSlug: string,
  credentialId: string,
  options: ChangeClientOptions = {}
): Promise<ChangeIngestionCredentialSecretEnvelopeDto> {
  return requestJson<ChangeIngestionCredentialSecretEnvelopeDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/ingestion-credentials/${encodeURIComponent(credentialId)}/rotate/`,
    options,
    {
      method: 'POST',
    }
  );
}

export async function revokeChangeIngestionCredential(
  orgSlug: string,
  credentialId: string,
  options: ChangeClientOptions = {}
): Promise<ChangeIngestionCredentialDto> {
  return requestJson<ChangeIngestionCredentialDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/changes/ingestion-credentials/${encodeURIComponent(credentialId)}/revoke/`,
    options,
    {
      method: 'POST',
    }
  );
}

export const INGESTION_SOURCES: Array<{
  value: ChangeIngestionSource;
  fa: string;
  en: string;
}> = [
  { value: 'manual', fa: 'ثبت دستی', en: 'Manual' },
  { value: 'webhook', fa: 'وب‌هوک CI/CD', en: 'CI/CD Webhook' },
];

export const CHANGE_TYPES: Array<{ value: ChangeType; fa: string; en: string }> = [
  { value: 'deployment', fa: 'استقرار (Deployment)', en: 'Deployment' },
  { value: 'release', fa: 'انتشار نسخه (Release)', en: 'Release' },
  { value: 'configuration', fa: 'تغییر پیکربندی', en: 'Configuration' },
  { value: 'infrastructure', fa: 'تغییر زیرساخت', en: 'Infrastructure' },
  { value: 'database_migration', fa: 'مهاجرت پایگاه‌داده', en: 'Database Migration' },
  { value: 'network', fa: 'تغییر شبکه', en: 'Network' },
  { value: 'security_policy', fa: 'سیاست امنیتی', en: 'Security Policy' },
  { value: 'maintenance', fa: 'نگهداری برنامه‌ریزی‌شده', en: 'Maintenance' },
];

export const CHANGE_STATUSES: Array<{ value: ChangeStatus; fa: string; en: string }> = [
  { value: 'planned', fa: 'برنامه‌ریزی‌شده', en: 'Planned' },
  { value: 'in_progress', fa: 'در حال اجرا', en: 'In Progress' },
  { value: 'completed', fa: 'تکمیل‌شده', en: 'Completed' },
  { value: 'rolled_back', fa: 'بازگردانی‌شده', en: 'Rolled Back' },
  { value: 'failed', fa: 'ناموفق', en: 'Failed' },
  { value: 'cancelled', fa: 'لغوشده', en: 'Cancelled' },
];

export const ASSOCIATION_LEVELS: Array<{ value: AssociationLevel; fa: string; en: string }> = [
  { value: 'strongly_associated', fa: 'همبستگی قوی (غیرعلّی)', en: 'Strongly Associated' },
  { value: 'potentially_related', fa: 'احتمالاً مرتبط', en: 'Potentially Related' },
  { value: 'temporally_correlated', fa: 'همبستگی زمانی صرف', en: 'Temporally Correlated' },
  { value: 'insufficient_evidence', fa: 'شواهد ناکافی', en: 'Insufficient Evidence' },
];

export const ENVIRONMENT_TYPES: Array<{ value: EnvironmentTypeOption; fa: string; en: string }> = [
  { value: '', fa: 'نامشخص / همه', en: 'Unspecified' },
  { value: 'production', fa: 'تولید (Production)', en: 'Production' },
  { value: 'staging', fa: 'پیش‌تولید (Staging)', en: 'Staging' },
  { value: 'development', fa: 'توسعه (Development)', en: 'Development' },
  { value: 'custom', fa: 'سفارشی (Custom)', en: 'Custom' },
];

export function associationTone(level: AssociationLevel | string | null | undefined): BadgeTone {
  switch (level) {
    case 'strongly_associated':
      return 'critical';
    case 'potentially_related':
      return 'warning';
    case 'temporally_correlated':
      return 'info';
    case 'insufficient_evidence':
    default:
      return 'neutral';
  }
}

export function statusTone(status: ChangeStatus | string): BadgeTone {
  switch (status) {
    case 'completed':
      return 'success';
    case 'in_progress':
      return 'info';
    case 'rolled_back':
      return 'warning';
    case 'failed':
      return 'critical';
    case 'planned':
      return 'purple';
    case 'cancelled':
    default:
      return 'neutral';
  }
}

export function getChangeTypeLabel(
  value: ChangeType | string,
  t: (fa: string, en: string) => string
): string {
  const found = CHANGE_TYPES.find((item) => item.value === value);
  return found ? t(found.fa, found.en) : value;
}

export function getChangeStatusLabel(
  value: ChangeStatus | string,
  t: (fa: string, en: string) => string
): string {
  const found = CHANGE_STATUSES.find((item) => item.value === value);
  return found ? t(found.fa, found.en) : value;
}

export function getAssociationLabel(
  value: AssociationLevel | string,
  t: (fa: string, en: string) => string
): string {
  const found = ASSOCIATION_LEVELS.find((item) => item.value === value);
  return found ? t(found.fa, found.en) : value;
}

export function temporalPositionTone(position: TemporalPosition | string): BadgeTone {
  switch (position) {
    case 'before':
      return 'warning';
    case 'during':
      return 'info';
    case 'after':
    default:
      return 'neutral';
  }
}

export function getTemporalPositionLabel(
  position: TemporalPosition | string,
  t: (fa: string, en: string) => string
): string {
  switch (position) {
    case 'before':
      return t('پیش از رخداد', 'Before incident');
    case 'during':
      return t('حین رخداد', 'During incident');
    case 'after':
      return t('پس از رخداد', 'After incident');
    default:
      return position;
  }
}

export function formatTemporalOffset(
  offsetMinutes: number | null | undefined,
  t: (fa: string, en: string) => string
): string {
  if (offsetMinutes === null || offsetMinutes === undefined || !Number.isFinite(offsetMinutes)) {
    return '';
  }
  const abs = Math.abs(offsetMinutes);
  const rounded = abs >= 10 ? Math.round(abs) : Math.round(abs * 10) / 10;
  let magnitude: string;
  if (abs >= 60) {
    const hours = Math.floor(abs / 60);
    const remMin = Math.round(abs % 60);
    magnitude = remMin > 0 ? `${hours}h ${remMin}m` : `${hours}h`;
  } else {
    magnitude = `${rounded}m`;
  }
  if (offsetMinutes < 0) {
    return t(`${magnitude} پیش از تشخیص`, `-${magnitude}`);
  }
  if (offsetMinutes > 0) {
    return t(`${magnitude} پس از تشخیص`, `+${magnitude}`);
  }
  return t('هم‌زمان با تشخیص', '0m');
}

export function ingestionSourceTone(
  source: ChangeIngestionSource | string | null | undefined,
  verificationStatus?: ChangeVerificationStatus | string | null
): BadgeTone {
  if (source === 'webhook') {
    return verificationStatus === 'verified' ? 'success' : 'info';
  }
  return 'neutral';
}

export function getIngestionSourceLabel(
  source: ChangeIngestionSource | string | null | undefined,
  t: (fa: string, en: string) => string,
  verificationStatus?: ChangeVerificationStatus | string | null
): string {
  if (source === 'webhook') {
    return verificationStatus === 'verified'
      ? t('وب‌هوک (تأییدشده)', 'Webhook (Verified)')
      : t('وب‌هوک CI/CD', 'CI/CD Webhook');
  }
  return t('دستی', 'Manual');
}

export function safeExternalHttpUrl(raw?: string | null): string | null {
  if (!raw || typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed || trimmed.startsWith('//')) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    if (!parsed.hostname || parsed.username || parsed.password) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export function formatUtcTimestamp(iso: string | null | undefined, lang: 'fa' | 'en' = 'en'): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat(lang === 'fa' ? 'fa-IR' : 'en-US', {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
      timeZone: 'UTC',
    }).format(date) + ' UTC';
  } catch {
    return date.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
  }
}
