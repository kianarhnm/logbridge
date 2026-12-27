/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type {
  LogEventDto,
  MetricPointDto,
  MetricSeriesDto,
} from './otelApiService';
import type { DependencyImpactAnalysisDto } from './dependencyApiService';
import {
  executeApiRequest,
  extractApiErrorMessage,
  fetchCsrfToken,
  loginWithBackendCredentials,
  logoutBackendSession,
  type BackendLoginResponseDto,
} from './authApiService';

export type IncidentStatus =
  | 'open'
  | 'acknowledged'
  | 'investigating'
  | 'resolved'
  | 'closed';

export type IncidentSeverity =
  | 'debug'
  | 'info'
  | 'warning'
  | 'error'
  | 'critical';

export type IncidentPriority = 'P1' | 'P2' | 'P3' | 'P4';

export type IncidentTimelineEventType =
  | 'created'
  | 'incident_created'
  | 'alert_linked'
  | 'alert_correlated'
  | 'status_changed'
  | 'severity_changed'
  | 'priority_changed'
  | 'assignment_changed'
  | 'affected_service_updated'
  | 'postmortem_updated'
  | 'evidence_attached'
  | 'evidence_removed'
  | 'note_added'
  | 'resolved'
  | 'resolution_recorded'
  | 'closed'
  | 'incident_closed'
  | 'correlation_updated'
  | 'root_cause_decision';

export interface IncidentAffectedServiceDto {
  id: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  impact_role: 'primary' | 'upstream' | 'downstream' | 'impacted';
  notes: string;
  created_at: string;
  updated_at: string;
}

export type PostIncidentReviewStatus = 'draft' | 'in_review' | 'published';

export interface IncidentPostmortemSummaryDto {
  id: string;
  status: PostIncidentReviewStatus;
  updated_at: string;
  published_at: string | null;
}

export interface IncidentDto {
  id: string;
  organization: string;
  service: string;
  service_name: string;
  service_slug: string;
  environment: string | null;
  environment_name: string | null;
  environment_slug: string | null;
  monitoring_module: string;
  title: string;
  description: string;
  severity: IncidentSeverity;
  priority?: IncidentPriority;
  status: IncidentStatus;
  source_alert: string | null;
  source_rule: string | null;
  source_rule_name: string | null;
  correlation_key: string;
  occurrence_count: number;
  linked_alert_count: number;
  affected_services?: IncidentAffectedServiceDto[];
  post_incident_review?: IncidentPostmortemSummaryDto | null;
  first_detected_at: string;
  last_alert_at: string;
  created_by: string | null;
  created_by_membership: string | null;
  assigned_to: string | null;
  assigned_to_email: string | null;
  assigned_membership: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  acknowledged_by_membership: string | null;
  investigating_started_at: string | null;
  investigating_started_by: string | null;
  investigating_started_by_membership: string | null;
  resolved_at: string | null;
  resolved_by: string | null;
  resolved_by_membership: string | null;
  resolution_summary: string;
  closed_at: string | null;
  closed_by: string | null;
  closed_by_membership: string | null;
  created_at: string;
  updated_at: string;
}

export interface IncidentTimelineEventDto {
  id: string;
  organization: string;
  incident: string;
  actor: string | null;
  actor_email: string | null;
  actor_kind?: 'system' | 'user' | 'external';
  actor_membership: string | null;
  event_type: IncidentTimelineEventType;
  summary: string;
  metadata: Record<string, unknown>;
  occurred_at: string;
  created_at: string;
}

export interface IncidentTimelinePageDto {
  results: IncidentTimelineEventDto[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export type IncidentEvidenceSourceType =
  | 'log_event'
  | 'trace'
  | 'trace_span'
  | 'alert'
  | 'metric_series';

export interface IncidentEvidenceItemDto {
  id: string;
  incident: string;
  source_type: IncidentEvidenceSourceType;
  source_identifier: string | null;
  source_label: string;
  confidence_class: 'explicit_confirmed';
  is_confirmed: boolean;
  source_status: 'available' | 'unavailable' | 'restricted';
  source_service_id: string | null;
  source_service_name: string | null;
  source_environment_id: string | null;
  source_environment_name: string | null;
  evidence_note: string;
  snapshot_summary: Record<string, unknown>;
  attached_by_email: string | null;
  created_at: string;
  redacted: boolean;
}

export interface IncidentCandidateClassificationDto {
  confidence_class: 'identifier_correlation' | 'time_window_service_overlap';
  is_confirmed: false;
  reason: string;
  trace_id: string | null;
  request_id: string | null;
  correlation_id: string | null;
}

export interface AttachIncidentEvidencePayload {
  source_type: IncidentEvidenceSourceType;
  source_identifier: string;
  evidence_note?: string;
}

export interface IncidentInvestigationContextIssueDto {
  param: string;
  code: 'invalid_format' | 'unavailable' | 'unauthorized';
  message: string;
}

export interface IncidentInvestigationContextDto {
  incident_id: string;
  validated_context: {
    trace_id: string | null;
    request_id: string | null;
    correlation_id: string | null;
    service_id: string | null;
    environment_id: string | null;
    evidence_id: string | null;
    range: string | null;
  };
  issues: IncidentInvestigationContextIssueDto[];
  is_complete: boolean;
}

export interface IncidentAuditLogDto {
  id: string;
  organization: string;
  actor: string | null;
  actor_email: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  outcome: 'allowed' | 'denied';
  correlation_id: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface PostIncidentFollowUpTaskDto {
  id: string;
  title: string;
  description?: string;
  owner_membership_id?: string | null;
  owner_email?: string | null;
  status: 'open' | 'in_progress' | 'done';
  priority: IncidentPriority;
  due_date?: string | null;
}

export interface PostIncidentTimelineFactDto {
  timestamp: string;
  event_type?: string;
  summary: string;
}

export interface PostIncidentReviewDto {
  id: string;
  organization: string;
  incident: string;
  status: PostIncidentReviewStatus;
  summary: string;
  root_cause: string;
  contributing_factors: string[];
  customer_and_service_impact: string;
  detection_and_response_timeline: PostIncidentTimelineFactDto[];
  resolution_actions: string;
  lessons_learned: string;
  follow_up_tasks: PostIncidentFollowUpTaskDto[];
  affected_services: Array<{ id: string; name: string; slug: string }>;
  created_by: string | null;
  created_by_email: string | null;
  updated_by: string | null;
  updated_by_email: string | null;
  published_by: string | null;
  published_by_email: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PostIncidentReviewResponseDto {
  review: PostIncidentReviewDto | null;
  incident_facts: {
    incident_id: string;
    incident_status: string;
    resolution_summary: string;
    detected_at: string;
    acknowledged_at: string | null;
    resolved_at: string | null;
    closed_at: string | null;
    suggested_timeline: PostIncidentTimelineFactDto[];
  };
  confirmed_evidence?: IncidentEvidenceItemDto[];
  action_items?: IncidentActionItemDto[];
  investigation_url_path?: string;
}

export interface PostIncidentReviewUpsertPayload {
  status?: 'draft' | 'in_review';
  summary?: string;
  root_cause?: string;
  contributing_factors?: string[];
  customer_and_service_impact?: string;
  detection_and_response_timeline?: PostIncidentTimelineFactDto[];
  resolution_actions?: string;
  lessons_learned?: string;
  follow_up_tasks?: PostIncidentFollowUpTaskDto[];
  affected_service_ids?: string[];
}

export interface IncidentAlertDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string | null;
  environment_slug: string | null;
  rule: string;
  rule_name: string;
  rule_type: string;
  monitoring_module: string;
  title: string;
  description: string;
  severity: IncidentSeverity;
  status: string;
  first_detected_at: string;
  last_detected_at: string;
  last_notified_at: string | null;
  occurrence_count: number;
  fingerprint: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  last_log_event: string | null;
  last_log_event_summary: {
    id: string;
    source: string;
    source_event_id: string;
    event_type: string;
    severity: string;
    occurred_at: string;
    received_at: string;
    fingerprint: string;
  } | null;
  last_metric_point: string | null;
  last_metric_point_summary: {
    id: string;
    series_id: string;
    metric_name: string;
    metric_type: string;
    unit: string;
    value: number;
    timestamp: string;
  } | null;
  created_at: string;
  updated_at: string;
}

export type IntegrationHealthState =
  | 'healthy'
  | 'configured_no_telemetry'
  | 'failing'
  | 'disabled';

export interface IncidentServiceHealthDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
  owner_team_name: string | null;
  environment: {
    id: string;
    name: string;
    slug: string;
    environment_type: string;
    is_restricted: boolean;
    lifecycle_status: string;
  } | null;
  active_alerts_count: number;
  active_incidents_count: number;
  integrations: Array<{
    id: string;
    name: string;
    definition_code: string;
    environment_slug: string;
    status: string;
    health_state?: IntegrationHealthState;
    last_success_at: string | null;
    last_failure_at: string | null;
    last_error_code: string;
    last_error_summary?: string;
  }>;
  dependencies: {
    depends_on: Array<{
      service_id: string;
      service_name: string;
      service_slug: string;
      lifecycle_status: string;
      dependency_type: string;
      protocol?: string;
      source_mode?: string;
    }>;
    depended_on_by: Array<{
      service_id: string;
      service_name: string;
      service_slug: string;
      lifecycle_status: string;
      dependency_type: string;
      protocol?: string;
      source_mode?: string;
    }>;
  };
  dependency_impact?: DependencyImpactAnalysisDto;
}

export interface IncidentEvidenceResponseDto {
  incident_id: string;
  log_events: LogEventDto[];
  metric_series: Array<{
    series: MetricSeriesDto;
    recent_points: MetricPointDto[];
  }>;
  service_health: IncidentServiceHealthDto;
  confirmed_evidence?: IncidentEvidenceItemDto[];
  candidate_classifications?: Record<string, IncidentCandidateClassificationDto>;
}

export interface OrgMemberSummaryDto {
  id: string;
  user_id: string;
  email: string;
  status: string;
  is_owner: boolean;
  joined_at: string | null;
  created_at: string;
}

export interface AuthorizationMeDto {
  organization: {
    id: string;
    slug: string;
    name: string;
    status: string;
  };
  membership: OrgMemberSummaryDto;
  is_owner: boolean;
  effective_permissions: string[];
}

export interface PaginatedIncidentsDto {
  count: number;
  next: string | null;
  previous: string | null;
  results: IncidentDto[];
}

export interface IncidentListFilters {
  service_id?: string;
  environment_id?: string;
  monitoring_module?: string;
  status?: IncidentStatus | '';
  severity?: IncidentSeverity | '';
  priority?: IncidentPriority | '';
  assignee_membership_id?: string;
  search?: string;
  since?: string;
  until?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export interface IncidentCreatePayload {
  service_id: string;
  environment_id?: string | null;
  monitoring_module?: string;
  title: string;
  description?: string;
  severity?: IncidentSeverity;
  priority?: IncidentPriority;
  source_alert_id?: string | null;
  assigned_membership_id?: string | null;
}

export interface IncidentUpdatePayload {
  title?: string;
  description?: string;
  priority?: IncidentPriority;
}

export interface IncidentClientOptions {
  apiBaseUrl?: string;
  bearerToken?: string;
}

export class IncidentApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'IncidentApiError';
    this.status = status;
    this.payload = payload;
  }
}

const UUID_REGEX =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isUuid(value?: string | null): boolean {
  if (!value) return false;
  return UUID_REGEX.test(value.trim());
}

function buildQuery(
  params: Record<string, string | number | boolean | undefined | null>
): string {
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
  options: IncidentClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);

  if (!response.ok) {
    throw new IncidentApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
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

export async function listIncidents(
  orgSlug: string,
  filters: IncidentListFilters = {},
  options: IncidentClientOptions = {}
): Promise<PaginatedIncidentsDto> {
  const query = buildQuery({
    service_id: filters.service_id,
    environment_id: filters.environment_id,
    monitoring_module: filters.monitoring_module,
    status: filters.status,
    severity: filters.severity,
    priority: filters.priority,
    assignee_membership_id: filters.assignee_membership_id,
    search: filters.search,
    since: filters.since,
    until: filters.until,
    ordering: filters.ordering,
    page: filters.page,
    page_size: filters.page_size,
  });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${query}`,
    options
  );
  if (Array.isArray(data)) {
    return { count: data.length, next: null, previous: null, results: data as IncidentDto[] };
  }
  const obj = (data || {}) as Partial<PaginatedIncidentsDto>;
  const results = Array.isArray(obj.results) ? obj.results : [];
  return {
    count: typeof obj.count === 'number' ? obj.count : results.length,
    next: typeof obj.next === 'string' ? obj.next : null,
    previous: typeof obj.previous === 'string' ? obj.previous : null,
    results,
  };
}

export async function createIncident(
  orgSlug: string,
  payload: IncidentCreatePayload,
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.incident;
}

export async function getIncident(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/`,
    options
  );
  return data.incident;
}

export async function updateIncident(
  orgSlug: string,
  incidentId: string,
  payload: IncidentUpdatePayload,
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/`,
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
  return data.incident;
}

export async function acknowledgeIncident(
  orgSlug: string,
  incidentId: string,
  note = '',
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/acknowledge/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(note.trim() ? { note: note.trim() } : {}),
    }
  );
  return data.incident;
}

export async function investigateIncident(
  orgSlug: string,
  incidentId: string,
  note = '',
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/investigate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(note.trim() ? { note: note.trim() } : {}),
    }
  );
  return data.incident;
}

export async function resolveIncident(
  orgSlug: string,
  incidentId: string,
  resolutionSummary: string,
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/resolve/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ resolution_summary: resolutionSummary }),
    }
  );
  return data.incident;
}

export async function closeIncident(
  orgSlug: string,
  incidentId: string,
  note = '',
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/close/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(note.trim() ? { note: note.trim() } : {}),
    }
  );
  return data.incident;
}

export async function reopenIncident(
  orgSlug: string,
  incidentId: string,
  payload: { reason: string; target_status?: 'open' | 'investigating' },
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/reopen/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({
        reason: payload.reason.trim(),
        target_status: payload.target_status || 'open',
      }),
    }
  );
  return data.incident;
}

export async function assignIncident(
  orgSlug: string,
  incidentId: string,
  assignedMembershipId: string | null,
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/assign/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ assigned_membership_id: assignedMembershipId }),
    }
  );
  return data.incident;
}

export async function changeIncidentSeverity(
  orgSlug: string,
  incidentId: string,
  severity: IncidentSeverity,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/severity/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({
        severity,
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      }),
    }
  );
  return data.incident;
}

export async function changeIncidentPriority(
  orgSlug: string,
  incidentId: string,
  priority: IncidentPriority,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<IncidentDto> {
  const data = await requestJson<{ incident: IncidentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/priority/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({
        priority,
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      }),
    }
  );
  return data.incident;
}

export async function addIncidentAffectedService(
  orgSlug: string,
  incidentId: string,
  payload: {
    service_id: string;
    impact_role?: 'upstream' | 'downstream' | 'impacted';
    notes?: string;
  },
  options: IncidentClientOptions = {}
): Promise<IncidentAffectedServiceDto> {
  const data = await requestJson<{ affected_service: IncidentAffectedServiceDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/affected-services/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.affected_service;
}

export async function removeIncidentAffectedService(
  orgSlug: string,
  incidentId: string,
  serviceId: string,
  options: IncidentClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/affected-services/${encodeURIComponent(serviceId)}/`,
    options,
    { method: 'DELETE' }
  );
}

export async function linkAlertToIncident(
  orgSlug: string,
  incidentId: string,
  alertId: string,
  options: IncidentClientOptions = {}
): Promise<{ incident: IncidentDto; linked: boolean; created: boolean }> {
  return requestJson<{ incident: IncidentDto; linked: boolean; created: boolean }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/alerts/link/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ alert_id: alertId }),
    }
  );
}

export async function listIncidentAuditLogs(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentAuditLogDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/audit-logs/`,
    options
  );
  return extractResults<IncidentAuditLogDto>(data);
}

export async function getPostIncidentReview(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<PostIncidentReviewResponseDto> {
  return requestJson<PostIncidentReviewResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/postmortem/`,
    options
  );
}

export async function savePostIncidentReview(
  orgSlug: string,
  incidentId: string,
  payload: PostIncidentReviewUpsertPayload,
  options: IncidentClientOptions = {}
): Promise<PostIncidentReviewDto> {
  const data = await requestJson<{ review: PostIncidentReviewDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/postmortem/`,
    options,
    {
      method: 'PUT',
      body: JSON.stringify(payload),
    }
  );
  return data.review;
}

export async function publishPostIncidentReview(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<PostIncidentReviewDto> {
  const data = await requestJson<{ review: PostIncidentReviewDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/postmortem/publish/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
  return data.review;
}

export async function listIncidentTimelinePage(
  orgSlug: string,
  incidentId: string,
  params: {
    limit?: number;
    offset?: number;
    event_type?: string;
    event_group?: 'all' | 'notes' | 'evidence' | 'system' | 'user';
    actor_kind?: 'system' | 'user' | 'external';
  } = {},
  options: IncidentClientOptions = {}
): Promise<IncidentTimelinePageDto> {
  const query = buildQuery({
    limit: params.limit ?? 50,
    offset: params.offset ?? 0,
    event_type: params.event_type,
    event_group: params.event_group && params.event_group !== 'all' ? params.event_group : undefined,
    actor_kind: params.actor_kind,
  });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/timeline/${query}`,
    options
  );
  if (Array.isArray(data)) {
    return {
      results: data as IncidentTimelineEventDto[],
      total: data.length,
      limit: params.limit ?? 50,
      offset: params.offset ?? 0,
      has_more: false,
    };
  }
  const obj = (data || {}) as Partial<IncidentTimelinePageDto>;
  const results = Array.isArray(obj.results) ? obj.results : [];
  return {
    results,
    total: typeof obj.total === 'number' ? obj.total : results.length,
    limit: typeof obj.limit === 'number' ? obj.limit : params.limit ?? 50,
    offset: typeof obj.offset === 'number' ? obj.offset : params.offset ?? 0,
    has_more: Boolean(obj.has_more),
  };
}

export async function listIncidentTimeline(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentTimelineEventDto[]> {
  const page = await listIncidentTimelinePage(orgSlug, incidentId, { limit: 100, offset: 0 }, options);
  return page.results;
}

export async function addIncidentNote(
  orgSlug: string,
  incidentId: string,
  note: string,
  options: IncidentClientOptions = {}
): Promise<IncidentTimelineEventDto> {
  const data = await requestJson<{ timeline_event: IncidentTimelineEventDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/notes/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ note }),
    }
  );
  return data.timeline_event;
}

export async function listIncidentAlerts(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentAlertDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/alerts/`,
    options
  );
  return extractResults<IncidentAlertDto>(data);
}

export async function getIncidentEvidence(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentEvidenceResponseDto> {
  return requestJson<IncidentEvidenceResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/evidence/`,
    options
  );
}

export async function listIncidentEvidenceItems(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentEvidenceItemDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/evidence/items/`,
    options
  );
  return extractResults<IncidentEvidenceItemDto>(data);
}

export async function attachIncidentEvidence(
  orgSlug: string,
  incidentId: string,
  payload: AttachIncidentEvidencePayload,
  options: IncidentClientOptions = {}
): Promise<{ evidence_item: IncidentEvidenceItemDto; created: boolean }> {
  return requestJson<{ evidence_item: IncidentEvidenceItemDto; created: boolean }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/evidence/items/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function removeIncidentEvidence(
  orgSlug: string,
  incidentId: string,
  evidenceId: string,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<{ id: string; removed: boolean; removed_at: string; removed_reason: string }> {
  return requestJson<{ id: string; removed: boolean; removed_at: string; removed_reason: string }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/evidence/items/${encodeURIComponent(evidenceId)}/`,
    options,
    {
      method: 'DELETE',
      body: JSON.stringify({ reason }),
    }
  );
}

export async function getIncidentInvestigationContext(
  orgSlug: string,
  incidentId: string,
  params: {
    traceId?: string | null;
    requestId?: string | null;
    correlationId?: string | null;
    serviceId?: string | null;
    environmentId?: string | null;
    evidenceId?: string | null;
    range?: string | null;
  },
  options: IncidentClientOptions = {}
): Promise<IncidentInvestigationContextDto> {
  const query = buildQuery({
    traceId: params.traceId,
    requestId: params.requestId,
    correlationId: params.correlationId,
    serviceId: params.serviceId,
    environmentId: params.environmentId,
    evidenceId: params.evidenceId,
    range: params.range,
  });
  return requestJson<IncidentInvestigationContextDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/investigation-context/${query}`,
    options
  );
}

export async function listOrganizationMembers(
  orgSlug: string,
  options: IncidentClientOptions = {}
): Promise<OrgMemberSummaryDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/`,
    options
  );
  return extractResults<OrgMemberSummaryDto>(data);
}

export {
  fetchCsrfToken,
  loginWithBackendCredentials,
  logoutBackendSession,
  type BackendLoginResponseDto,
};

export async function getAuthorizationMe(
  orgSlug: string,
  options: IncidentClientOptions = {}
): Promise<AuthorizationMeDto | null> {
  const data = await requestJson<Partial<AuthorizationMeDto>>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/authorization/me/`,
    options
  );
  if (!data || !Array.isArray(data.effective_permissions)) {
    return null;
  }
  return {
    organization: data.organization as AuthorizationMeDto['organization'],
    membership: data.membership as AuthorizationMeDto['membership'],
    is_owner: Boolean(data.is_owner),
    effective_permissions: data.effective_permissions,
  };
}

export type CorrelationConfidenceLevel = 'low' | 'medium' | 'high' | 'insufficient';

export type RootCauseCandidateClassification =
  | 'potential_cause'
  | 'confirmed_root_cause'
  | 'rejected_by_operator';

export type CorrelationDecisionTargetType =
  | 'root_cause_candidate'
  | 'correlation_link'
  | 'duplicate_incident';

export type CorrelationDecisionType =
  | 'confirmed'
  | 'rejected'
  | 'accepted'
  | 'dismissed';

export interface IncidentCorrelationLinkDto {
  id: string;
  link_category: string;
  relationship_direction: 'upstream' | 'downstream' | 'same_service' | 'peer' | 'duplicate';
  correlation_rule_key: string;
  correlation_score: number;
  confidence_level: CorrelationConfidenceLevel;
  evidence_classification: string;
  status: 'active' | 'accepted' | 'rejected' | 'superseded';
  evidence_summary: {
    rule_key?: string;
    window_minutes?: number;
    time_delta_seconds?: number;
    environment_match?: string;
    topology_path?: Array<{ service_id: string; service_name: string; service_slug: string }>;
    shared_trace_ids?: string[];
    supporting_evidence?: string[];
    contradicting_evidence?: string[];
    alert_severity?: string;
    alert_occurrence_count?: number;
    related_incident_status?: string;
    related_incident_severity?: string;
  };
  detected_at: string;
  last_evaluated_at: string;
  evaluation_version: number;
  related_alert: {
    id: string;
    title: string;
    severity: string;
    status: string;
    service_id: string;
    service_name: string;
    service_slug: string;
    environment_id: string | null;
    environment_slug: string | null;
    first_detected_at: string;
    last_detected_at: string;
    occurrence_count: number;
  } | null;
  related_incident: {
    id: string;
    title: string;
    severity: string;
    status: string;
    service_id: string;
    service_name: string;
    service_slug: string;
    environment_id: string | null;
    environment_slug: string | null;
    first_detected_at: string;
  } | null;
}

export interface RootCauseCandidateDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  service_type: string;
  criticality: string;
  observed_health_status: string;
  score: number;
  confidence_level: CorrelationConfidenceLevel;
  classification: RootCauseCandidateClassification;
  operator_decision: CorrelationDecisionType | null;
  operator_decision_by: string | null;
  operator_decision_at: string | null;
  operator_decision_reason: string;
  confidence_explanation: string;
  supporting_evidence: string[];
  contradicting_evidence: string[];
  related_alert_ids: string[];
  related_incident_ids: string[];
  affected_downstream_services: Array<{
    service_id: string;
    service_name: string;
    service_slug: string;
    hop_distance: number;
    impact_type: 'direct' | 'indirect';
    observed_health_status: string;
    has_window_fault: boolean;
  }>;
  topology_paths: Array<Array<{ service_id: string; service_name: string; service_slug: string }>>;
}

export interface DuplicateIncidentCandidateDto {
  incident_id: string;
  title: string;
  status: string;
  severity: string;
  service_id: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  score: number;
  confidence_level: CorrelationConfidenceLevel;
  reasons: string[];
  operator_decision: CorrelationDecisionType | null;
}

export interface AffectedSloImpactDto {
  slo_id: string;
  name: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_slug: string | null;
  sli_type: string;
  target_pct: number;
  impact_type: 'direct' | 'upstream_dependency' | 'indirect_dependency';
  current_data_status: string;
  current_sli_value: number | null;
  remaining_budget_share_pct: number | null;
  burn_rate: number | null;
}

export interface IncidentRcaAssessmentSummaryDto {
  id: string;
  assessment_version: number;
  trigger_reason: string;
  window_minutes: number;
  top_candidate_service_id: string | null;
  top_candidate_service_name: string | null;
  top_confidence_score: number | null;
  top_confidence_level: CorrelationConfidenceLevel;
  is_latest: boolean;
  evaluated_by_email: string | null;
  evaluated_at: string;
}

export interface IncidentCorrelationDecisionDto {
  id: string;
  target_type: CorrelationDecisionTargetType;
  decision: CorrelationDecisionType;
  candidate_service_id: string | null;
  candidate_service_name: string | null;
  correlation_link_id: string | null;
  related_incident_id: string | null;
  related_incident_title: string | null;
  reason: string;
  evidence_snapshot: Record<string, unknown>;
  decided_by_email: string;
  decided_at: string;
}

export interface IncidentCorrelationResponseDto {
  incident_id: string;
  assessment: IncidentRcaAssessmentSummaryDto;
  window_minutes: number;
  window_start: string;
  window_end: string;
  focal_service: {
    service_id: string;
    service_name: string;
    service_slug: string;
    observed_health_status: string;
  } | null;
  observed_facts: Array<{
    fact_type: string;
    alert_id?: string;
    service_id: string;
    service_name: string;
    environment_id: string | null;
    timestamp: string;
    summary: string;
  }>;
  inferred_relationships: Array<{
    relationship_type: string;
    from_service: string;
    to_service: string;
    hop_distance: number;
    dependency_type: string;
    protocol: string;
    path: Array<{ service_id: string; service_name: string; service_slug: string }>;
  }>;
  candidates: RootCauseCandidateDto[];
  confirmed_root_cause: RootCauseCandidateDto | null;
  system_top_candidate_service_id: string | null;
  evidence_shift_detected: boolean;
  duplicate_incident_candidates: DuplicateIncidentCandidateDto[];
  affected_slos: AffectedSloImpactDto[];
  telemetry_gaps: string[];
  correlation_links: IncidentCorrelationLinkDto[];
  assessment_history: IncidentRcaAssessmentSummaryDto[];
  operator_decisions: IncidentCorrelationDecisionDto[];
}

export interface OrganizationCorrelationOverviewDto {
  window_minutes: number;
  summary: {
    total_incidents: number;
    incidents_with_confirmed_root_cause: number;
    duplicate_cluster_count: number;
    cascade_cluster_count: number;
    top_suspected_services: Array<{
      service_id: string;
      service_name: string;
      service_slug: string;
      incident_count: number;
      confirmed_count: number;
    }>;
  };
  duplicate_clusters: Array<{
    primary_incident_id: string;
    primary_incident_title: string;
    duplicate_incident_id: string;
    duplicate_incident_title: string;
    service_id: string;
    service_name: string;
    score: number;
    confidence_level: CorrelationConfidenceLevel;
    reasons: string[];
  }>;
  cascade_clusters: Array<{
    incident_id: string;
    incident_title: string;
    incident_service_id: string;
    incident_service_name: string;
    suspected_root_cause_service_id: string;
    suspected_root_cause_service_name: string;
    score: number;
    confidence_level: CorrelationConfidenceLevel;
    classification: RootCauseCandidateClassification;
  }>;
  incident_assessments: Array<{
    incident_id: string;
    title: string;
    status: string;
    severity: string;
    service_id: string;
    service_name: string;
    environment_slug: string | null;
    assessment_version: number;
    top_candidate_service_id: string | null;
    top_candidate_service_name: string | null;
    top_confidence_score: number | null;
    top_confidence_level: CorrelationConfidenceLevel;
    is_confirmed: boolean;
    duplicate_candidates_count: number;
    correlated_links_count: number;
  }>;
}

export interface RecordCorrelationDecisionPayload {
  target_type: CorrelationDecisionTargetType;
  decision: CorrelationDecisionType;
  candidate_service_id?: string | null;
  correlation_link_id?: string | null;
  related_incident_id?: string | null;
  reason?: string;
}

export async function getIncidentCorrelation(
  orgSlug: string,
  incidentId: string,
  windowMinutes?: number,
  options: IncidentClientOptions = {}
): Promise<IncidentCorrelationResponseDto> {
  const query = buildQuery({ window_minutes: windowMinutes });
  const data = await requestJson<Partial<IncidentCorrelationResponseDto>>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/correlation/${query}`,
    options
  );
  if (!data || !data.assessment || !Array.isArray(data.candidates)) {
    throw new IncidentApiError(
      502,
      'Invalid correlation assessment response payload.',
      data
    );
  }
  return data as IncidentCorrelationResponseDto;
}

export async function reevaluateIncidentCorrelation(
  orgSlug: string,
  incidentId: string,
  windowMinutes?: number,
  options: IncidentClientOptions = {}
): Promise<IncidentCorrelationResponseDto> {
  return requestJson<IncidentCorrelationResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/correlation/reevaluate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(windowMinutes !== undefined ? { window_minutes: windowMinutes } : {}),
    }
  );
}

export async function recordIncidentCorrelationDecision(
  orgSlug: string,
  incidentId: string,
  payload: RecordCorrelationDecisionPayload,
  options: IncidentClientOptions = {}
): Promise<IncidentCorrelationResponseDto> {
  return requestJson<IncidentCorrelationResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/correlation/decisions/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function getOrganizationCorrelationOverview(
  orgSlug: string,
  params: { window_minutes?: number; include_resolved?: boolean } = {},
  options: IncidentClientOptions = {}
): Promise<OrganizationCorrelationOverviewDto | null> {
  const query = buildQuery({
    window_minutes: params.window_minutes,
    include_resolved: params.include_resolved ? 'true' : undefined,
  });
  const data = await requestJson<Partial<OrganizationCorrelationOverviewDto>>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/correlation-overview/${query}`,
    options
  );
  if (
    !data ||
    !data.summary ||
    !Array.isArray(data.cascade_clusters) ||
    !Array.isArray(data.duplicate_clusters)
  ) {
    return null;
  }
  return data as OrganizationCorrelationOverviewDto;
}

// ---------------------------------------------------------------------------
// L4 Action Items Tracking, Ownership, Due Dates & Follow-up Verification
// ---------------------------------------------------------------------------

export type ActionItemStatus =
  | 'open'
  | 'in_progress'
  | 'blocked'
  | 'completed'
  | 'cancelled';

export type ActionItemPriority = 'low' | 'medium' | 'high' | 'critical';

export type ActionItemCategory =
  | 'reliability'
  | 'performance'
  | 'security'
  | 'infrastructure'
  | 'observability'
  | 'process_improvement';

export type ActionItemVerificationStatus =
  | 'not_required'
  | 'pending'
  | 'verified'
  | 'failed'
  | 'reopened';

export type ActionItemDueTiming =
  | 'overdue'
  | 'due_today'
  | 'due_soon'
  | 'on_track'
  | 'completed_on_time'
  | 'completed_late'
  | 'none';

export interface ActionItemLinkedEvidenceDto {
  id: string;
  source_type: string;
  source_identifier: string | null;
  source_label: string;
  redacted: boolean;
}

export interface IncidentActionItemDto {
  id: string;
  organization: string;
  incident: string;
  incident_title: string;
  incident_status: string;
  service_id: string;
  service_name: string;
  environment_id: string | null;
  environment_name: string | null;
  post_incident_review: string | null;
  legacy_task_id: string | null;
  title: string;
  description: string;
  status: ActionItemStatus;
  priority: ActionItemPriority;
  category: ActionItemCategory;
  assignee_id: string | null;
  assignee_membership_id: string | null;
  assignee_email: string | null;
  due_at: string | null;
  is_overdue: boolean;
  due_timing: ActionItemDueTiming;
  started_at: string | null;
  completed_at: string | null;
  completed_by_id: string | null;
  completed_by_email: string | null;
  completion_summary: string;
  cancelled_at: string | null;
  cancelled_by_email: string | null;
  cancellation_reason: string;
  requires_verification: boolean;
  verification_status: ActionItemVerificationStatus;
  verified_at: string | null;
  verified_by_id: string | null;
  verified_by_email: string | null;
  verification_notes: string;
  reopened_at: string | null;
  reopen_reason: string;
  last_completion_snapshot: Record<string, unknown>;
  linked_evidence: ActionItemLinkedEvidenceDto[];
  allowed_transitions: ActionItemStatus[];
  can_verify: boolean;
  created_by_email: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrgActionItemsSummaryDto {
  total_active: number;
  open: number;
  in_progress: number;
  blocked: number;
  overdue: number;
  completed: number;
  cancelled: number;
  awaiting_verification: number;
  failed_verification: number;
}

export interface OrgActionItemsListResponseDto {
  results: IncidentActionItemDto[];
  count: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface OrgActionItemsQueryParams {
  status?: ActionItemStatus | '';
  priority?: ActionItemPriority | '';
  category?: ActionItemCategory | '';
  verification_status?: ActionItemVerificationStatus | '';
  assignee_membership_id?: string;
  incident_id?: string;
  overdue?: boolean;
  due_before?: string;
  due_after?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface CreateActionItemPayload {
  title: string;
  description?: string;
  priority?: ActionItemPriority;
  category?: ActionItemCategory;
  assignee_membership_id?: string | null;
  due_at?: string | null;
  linked_evidence_ids?: string[];
  requires_verification?: boolean;
  attach_to_pir?: boolean;
}

export interface UpdateActionItemPayload {
  title?: string;
  description?: string;
  priority?: ActionItemPriority;
  category?: ActionItemCategory;
  due_at?: string | null;
  linked_evidence_ids?: string[];
  requires_verification?: boolean;
}

export async function listOrgActionItems(
  orgSlug: string,
  params: OrgActionItemsQueryParams = {},
  options: IncidentClientOptions = {}
): Promise<OrgActionItemsListResponseDto> {
  const query = buildQuery({
    status: params.status || undefined,
    priority: params.priority || undefined,
    category: params.category || undefined,
    verification_status: params.verification_status || undefined,
    assignee_membership_id: params.assignee_membership_id || undefined,
    incident_id: params.incident_id || undefined,
    overdue: typeof params.overdue === 'boolean' ? String(params.overdue) : undefined,
    due_before: params.due_before || undefined,
    due_after: params.due_after || undefined,
    search: params.search?.trim() || undefined,
    limit: params.limit ?? 25,
    offset: params.offset ?? 0,
  });
  const data = await requestJson<Partial<OrgActionItemsListResponseDto>>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${query}`,
    options
  );
  const results = Array.isArray(data?.results) ? data.results : [];
  return {
    results,
    count: typeof data?.count === 'number' ? data.count : results.length,
    limit: typeof data?.limit === 'number' ? data.limit : params.limit ?? 25,
    offset: typeof data?.offset === 'number' ? data.offset : params.offset ?? 0,
    has_more: Boolean(data?.has_more),
  };
}

export async function getOrgActionItemsSummary(
  orgSlug: string,
  params: Pick<
    OrgActionItemsQueryParams,
    'incident_id' | 'assignee_membership_id' | 'priority' | 'category' | 'due_before' | 'due_after' | 'search'
  > = {},
  options: IncidentClientOptions = {}
): Promise<OrgActionItemsSummaryDto> {
  const query = buildQuery({
    incident_id: params.incident_id || undefined,
    assignee_membership_id: params.assignee_membership_id || undefined,
    priority: params.priority || undefined,
    category: params.category || undefined,
    due_before: params.due_before || undefined,
    due_after: params.due_after || undefined,
    search: params.search?.trim() || undefined,
  });
  const data = await requestJson<{ summary: OrgActionItemsSummaryDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/summary/${query}`,
    options
  );
  return data.summary;
}

export async function listIncidentActionItems(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/action-items/`,
    options
  );
  return extractResults<IncidentActionItemDto>(data);
}

export async function createIncidentActionItem(
  orgSlug: string,
  incidentId: string,
  payload: CreateActionItemPayload,
  options: IncidentClientOptions = {}
): Promise<{ action_item: IncidentActionItemDto; created: boolean }> {
  return requestJson<{ action_item: IncidentActionItemDto; created: boolean }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/action-items/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function getActionItem(
  orgSlug: string,
  actionItemId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/`,
    options
  );
  return data.action_item;
}

export async function updateActionItem(
  orgSlug: string,
  actionItemId: string,
  payload: UpdateActionItemPayload,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/`,
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
  return data.action_item;
}

export async function assignActionItem(
  orgSlug: string,
  actionItemId: string,
  assigneeMembershipId: string | null,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/assign/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ assignee_membership_id: assigneeMembershipId }),
    }
  );
  return data.action_item;
}

export async function transitionActionItemStatus(
  orgSlug: string,
  actionItemId: string,
  status: 'in_progress' | 'blocked' | 'cancelled',
  reason = '',
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/status/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ status, ...(reason.trim() ? { reason: reason.trim() } : {}) }),
    }
  );
  return data.action_item;
}

export async function completeActionItem(
  orgSlug: string,
  actionItemId: string,
  completionSummary: string,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/complete/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ completion_summary: completionSummary.trim() }),
    }
  );
  return data.action_item;
}

export async function verifyActionItem(
  orgSlug: string,
  actionItemId: string,
  decision: 'verified' | 'failed',
  verificationNotes = '',
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/verify/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({
        decision,
        ...(verificationNotes.trim() ? { verification_notes: verificationNotes.trim() } : {}),
      }),
    }
  );
  return data.action_item;
}

export async function reopenActionItem(
  orgSlug: string,
  actionItemId: string,
  reason: string,
  options: IncidentClientOptions = {}
): Promise<IncidentActionItemDto> {
  const data = await requestJson<{ action_item: IncidentActionItemDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/action-items/${encodeURIComponent(actionItemId)}/reopen/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason: reason.trim() }),
    }
  );
  return data.action_item;
}

