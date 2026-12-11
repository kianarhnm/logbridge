/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage } from './authApiService';
import { ApiClientOptions } from './operationsApiService';

export interface PlatformOverviewDto {
  total_organizations: number;
  active_organizations: number;
  suspended_organizations: number;
  total_experts: number;
  verified_experts: number;
  open_incidents: number;
  active_support_sessions: number;
  requested_support_sessions: number;
}

export interface PlatformOrganizationSummaryDto {
  id: string;
  name: string;
  slug: string;
  status: 'onboarding' | 'active' | 'suspended' | 'closed' | string;
  industry: string;
  country_code: string;
  timezone_name: string;
  member_count: number;
  service_count: number;
  open_incident_count: number;
  collaboration_count: number;
  created_at: string;
  updated_at: string;
}

export interface PlatformExpertDto {
  id: string;
  user_id: string;
  user_email: string;
  full_name: string;
  headline: string;
  professional_summary: string;
  availability_status: 'available' | 'busy' | 'unavailable' | string;
  is_active: boolean;
  is_collaboration_permitted: boolean;
  is_eligible_for_collaboration: boolean;
  skill_names: string[];
  created_at: string;
  updated_at: string;
}

export interface PlatformAuditLogDto {
  id: string;
  organization: string | null;
  organization_slug: string | null;
  organization_name: string | null;
  actor: string | null;
  actor_email: string | null;
  action: string;
  target_type: string;
  target_id: string;
  outcome: 'success' | 'denied' | string;
  correlation_id: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export type SupportSessionStatus =
  | 'requested'
  | 'approved'
  | 'active'
  | 'revoked'
  | 'expired'
  | 'denied';

export interface SupportAccessSessionDto {
  id: string;
  organization: string;
  organization_slug: string;
  organization_name: string;
  requested_by: string;
  requested_by_email: string;
  approved_by: string | null;
  approved_by_email: string | null;
  revoked_by: string | null;
  revoked_by_email: string | null;
  reason: string;
  scope_summary: string;
  requested_duration_hours: number;
  denial_reason: string;
  starts_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  status: SupportSessionStatus;
  is_currently_effective: boolean;
  created_at: string;
  updated_at: string;
}

export interface SupportSessionInspectDto {
  support_session: SupportAccessSessionDto;
  organization: {
    id: string;
    name: string;
    slug: string;
    status: string;
    industry: string;
    country_code: string;
    timezone_name: string;
  };
  counts: {
    active_members: number;
    services_total: number;
    active_alerts: number;
    open_incidents: number;
    active_collaborations: number;
  };
  services: Array<{
    id: string;
    name: string;
    slug: string;
    service_type: string;
    criticality: string;
    lifecycle_status: string;
    environment_count: number;
    active_integration_count: number;
  }>;
  active_alerts: Array<{
    id: string;
    title: string;
    severity: string;
    status: string;
    monitoring_module: string;
    service_slug: string;
    environment_slug: string | null;
    occurrence_count: number;
    last_detected_at: string;
  }>;
  recent_incidents: Array<{
    id: string;
    title: string;
    severity: string;
    status: string;
    monitoring_module: string;
    service_slug: string;
    environment_slug: string | null;
    occurrence_count: number;
    first_detected_at: string;
    created_at: string;
  }>;
}

export interface PlatformMarketplaceOpsDto {
  id: string;
  title: string;
  organization: string;
  organization_slug: string;
  organization_name: string;
  incident: string;
  incident_title: string;
  incident_severity: string;
  service_slug: string;
  status: string;
  resolution_status: string;
  is_open_marketplace: boolean;
  budget_summary: string;
  selected_expert: string | null;
  selected_expert_email: string | null;
  proposal_count: number;
  submitted_proposal_count: number;
  approved_share_count: number;
  active_grant_count: number;
  published_to_marketplace_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PlatformObservabilityDto {
  generated_at: string;
  database: {
    status: 'connected' | 'unavailable' | string;
    ping_latency_ms: number;
    applied_migrations: number;
  };
  http_runtime: {
    process_started_at: string;
    window_sample_size: number;
    total_requests: number;
    client_error_requests: number;
    server_error_requests: number;
    server_error_rate_pct: number;
    slow_requests: number;
    avg_latency_ms: number;
    p95_latency_ms: number;
    max_latency_ms: number;
    recent_anomalies: Array<{
      timestamp: string;
      method: string;
      path_group: string;
      status_code: number;
      duration_ms: number;
      correlation_id: string;
      kind: 'server_error' | 'slow_request' | string;
    }>;
  };
  telemetry_pipeline_24h: {
    total_records: number;
    processed_records: number;
    duplicate_records: number;
    failed_records: number;
    retryable_failed_records: number;
  };
  integrations: {
    total: number;
    active: number;
    error: number;
  };
  access_governance: {
    active_collaboration_grants: number;
    overdue_grants_pending_sweep: number;
    overdue_invitations_pending_sweep: number;
    overdue_support_sessions_pending_sweep: number;
    denied_authorization_events_24h: number;
  };
}

export class PlatformApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'PlatformApiError';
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
  options: ApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new PlatformApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

function extractResults<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (payload && typeof payload === 'object') {
    const obj = payload as { results?: unknown };
    if (Array.isArray(obj.results)) {
      return obj.results as T[];
    }
  }
  return [];
}

export async function getPlatformOverview(
  options: ApiClientOptions = {}
): Promise<PlatformOverviewDto> {
  const data = await requestJson<{ overview: PlatformOverviewDto }>(
    '/api/v1/platform/overview/',
    options
  );
  return data.overview;
}

export async function getPlatformObservability(
  options: ApiClientOptions = {}
): Promise<PlatformObservabilityDto> {
  const data = await requestJson<{ observability: PlatformObservabilityDto }>(
    '/api/v1/platform/observability/',
    options
  );
  return data.observability;
}

export async function listPlatformOrganizations(
  filters: { status?: string; search?: string } = {},
  options: ApiClientOptions = {}
): Promise<PlatformOrganizationSummaryDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(`/api/v1/platform/organizations/${query}`, options);
  return extractResults<PlatformOrganizationSummaryDto>(data);
}

export async function suspendPlatformOrganization(
  orgId: string,
  reason: string,
  options: ApiClientOptions = {}
): Promise<PlatformOrganizationSummaryDto> {
  const data = await requestJson<{ organization: PlatformOrganizationSummaryDto }>(
    `/api/v1/platform/organizations/${encodeURIComponent(orgId)}/suspend/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.organization;
}

export async function reactivatePlatformOrganization(
  orgId: string,
  reason: string,
  options: ApiClientOptions = {}
): Promise<PlatformOrganizationSummaryDto> {
  const data = await requestJson<{ organization: PlatformOrganizationSummaryDto }>(
    `/api/v1/platform/organizations/${encodeURIComponent(orgId)}/reactivate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.organization;
}

export async function listPlatformExperts(
  filters: { search?: string; permitted?: string } = {},
  options: ApiClientOptions = {}
): Promise<PlatformExpertDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(`/api/v1/platform/experts/${query}`, options);
  return extractResults<PlatformExpertDto>(data);
}

export async function verifyPlatformExpert(
  expertId: string,
  reason = 'Credentials verified by platform governance',
  options: ApiClientOptions = {}
): Promise<PlatformExpertDto> {
  const data = await requestJson<{ expert: PlatformExpertDto }>(
    `/api/v1/platform/experts/${encodeURIComponent(expertId)}/verify/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.expert;
}

export async function suspendPlatformExpert(
  expertId: string,
  reason = 'Suspended by platform governance review',
  options: ApiClientOptions = {}
): Promise<PlatformExpertDto> {
  const data = await requestJson<{ expert: PlatformExpertDto }>(
    `/api/v1/platform/experts/${encodeURIComponent(expertId)}/suspend/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.expert;
}

export async function listPlatformAuditLogs(
  filters: {
    organization_id?: string;
    outcome?: string;
    action?: string;
    search?: string;
    limit?: number;
  } = {},
  options: ApiClientOptions = {}
): Promise<PlatformAuditLogDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(`/api/v1/platform/audit-logs/${query}`, options);
  return extractResults<PlatformAuditLogDto>(data);
}

export async function listPlatformSupportSessions(
  filters: { organization_id?: string; status?: string } = {},
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(`/api/v1/platform/support-sessions/${query}`, options);
  return extractResults<SupportAccessSessionDto>(data);
}

export async function requestSupportAccessSession(
  payload: {
    organization_id: string;
    reason: string;
    scope_summary?: string;
    duration_hours?: number;
  },
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto> {
  const data = await requestJson<{ support_session: SupportAccessSessionDto }>(
    '/api/v1/platform/support-sessions/',
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.support_session;
}

export async function revokePlatformSupportSession(
  sessionId: string,
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto> {
  const data = await requestJson<{ support_session: SupportAccessSessionDto }>(
    `/api/v1/platform/support-sessions/${encodeURIComponent(sessionId)}/revoke/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
  return data.support_session;
}

export async function listOrgSupportSessions(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/support-sessions/`,
    options
  );
  return extractResults<SupportAccessSessionDto>(data);
}

export async function approveOrgSupportSession(
  orgSlug: string,
  sessionId: string,
  durationHours?: number,
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto> {
  const data = await requestJson<{ support_session: SupportAccessSessionDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/support-sessions/${encodeURIComponent(sessionId)}/approve/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(durationHours !== undefined ? { duration_hours: durationHours } : {}),
    }
  );
  return data.support_session;
}

export async function denyOrgSupportSession(
  orgSlug: string,
  sessionId: string,
  denialReason = '',
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto> {
  const data = await requestJson<{ support_session: SupportAccessSessionDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/support-sessions/${encodeURIComponent(sessionId)}/deny/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ denial_reason: denialReason }),
    }
  );
  return data.support_session;
}

export async function revokeOrgSupportSession(
  orgSlug: string,
  sessionId: string,
  options: ApiClientOptions = {}
): Promise<SupportAccessSessionDto> {
  const data = await requestJson<{ support_session: SupportAccessSessionDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/support-sessions/${encodeURIComponent(sessionId)}/revoke/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
  return data.support_session;
}

export async function inspectSupportSessionOrg(
  sessionId: string,
  options: ApiClientOptions = {}
): Promise<SupportSessionInspectDto> {
  return requestJson<SupportSessionInspectDto>(
    `/api/v1/platform/support-sessions/${encodeURIComponent(sessionId)}/inspect/`,
    options
  );
}

export async function listPlatformMarketplaceOps(
  filters: { status?: string; marketplace_only?: boolean; search?: string } = {},
  options: ApiClientOptions = {}
): Promise<PlatformMarketplaceOpsDto[]> {
  const query = buildQuery({
    status: filters.status,
    marketplace_only:
      typeof filters.marketplace_only === 'boolean'
        ? String(filters.marketplace_only)
        : undefined,
    search: filters.search,
  });
  const data = await requestJson<unknown>(`/api/v1/platform/marketplace/${query}`, options);
  return extractResults<PlatformMarketplaceOpsDto>(data);
}
