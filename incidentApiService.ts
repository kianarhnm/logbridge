/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type {
  LogEventDto,
  MetricPointDto,
  MetricSeriesDto,
} from './otelApiService';
import { getDefaultApiBaseUrl } from './apiConfig';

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

export type IncidentTimelineEventType =
  | 'created'
  | 'alert_linked'
  | 'status_changed'
  | 'severity_changed'
  | 'assignment_changed'
  | 'note_added'
  | 'resolved'
  | 'closed';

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
  status: IncidentStatus;
  source_alert: string | null;
  source_rule: string | null;
  source_rule_name: string | null;
  correlation_key: string;
  occurrence_count: number;
  linked_alert_count: number;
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
  actor_membership: string | null;
  event_type: IncidentTimelineEventType;
  summary: string;
  metadata: Record<string, unknown>;
  occurred_at: string;
  created_at: string;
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
    }>;
    depended_on_by: Array<{
      service_id: string;
      service_name: string;
      service_slug: string;
      lifecycle_status: string;
      dependency_type: string;
    }>;
  };
}

export interface IncidentEvidenceResponseDto {
  incident_id: string;
  log_events: LogEventDto[];
  metric_series: Array<{
    series: MetricSeriesDto;
    recent_points: MetricPointDto[];
  }>;
  service_health: IncidentServiceHealthDto;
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
  assigned_membership_id?: string | null;
}

export interface IncidentUpdatePayload {
  title?: string;
  description?: string;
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

function normalizeBaseUrl(baseUrl?: string): string {
  if (!baseUrl || !baseUrl.trim()) return getDefaultApiBaseUrl();
  return baseUrl.trim().replace(/\/+$/, '');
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
  options: IncidentClientOptions = {},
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
    throw new IncidentApiError(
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

export async function listIncidentTimeline(
  orgSlug: string,
  incidentId: string,
  options: IncidentClientOptions = {}
): Promise<IncidentTimelineEventDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/timeline/`,
    options
  );
  return extractResults<IncidentTimelineEventDto>(data);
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

export interface BackendLoginResponseDto {
  access: string;
  token_type: string;
  expires_in: number;
  user: {
    id: string;
    email: string;
    account_status: string;
    is_email_verified: boolean;
  };
}

function readCookieValue(name: string): string {
  if (typeof document === 'undefined' || !document.cookie) return '';
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return '';
}

export async function fetchCsrfToken(
  options: IncidentClientOptions = {}
): Promise<string> {
  const data = await requestJson<{ csrfToken?: string }>(
    '/api/v1/auth/csrf/',
    options,
    { method: 'GET' }
  );
  return (data?.csrfToken || readCookieValue('csrftoken') || '').trim();
}

export async function loginWithBackendCredentials(
  credentials: { email: string; password: string },
  options: IncidentClientOptions = {}
): Promise<BackendLoginResponseDto> {
  const csrfToken = await fetchCsrfToken(options);
  return requestJson<BackendLoginResponseDto>(
    '/api/v1/auth/login/',
    options,
    {
      method: 'POST',
      headers: csrfToken ? { 'X-CSRFToken': csrfToken } : undefined,
      body: JSON.stringify({
        email: credentials.email.trim(),
        password: credentials.password,
      }),
    }
  );
}

export async function logoutBackendSession(
  options: IncidentClientOptions = {}
): Promise<void> {
  const csrfToken = await fetchCsrfToken(options);
  await requestJson<{ detail: string }>(
    '/api/v1/auth/logout/',
    options,
    {
      method: 'POST',
      headers: csrfToken ? { 'X-CSRFToken': csrfToken } : undefined,
    }
  );
}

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
