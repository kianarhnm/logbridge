/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage, resolveApiBaseUrl } from './authApiService';
import { ApiClientOptions } from './operationsApiService';

export interface OrganizationDetailDto {
  id: string;
  name: string;
  slug: string;
  legal_name: string;
  status: string;
  industry: string;
  website: string;
  primary_contact_email: string;
  country_code: string;
  timezone_name: string;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrganizationMembershipDto {
  id: string;
  user_id: string;
  email: string;
  status: string;
  is_owner: boolean;
  joined_at: string | null;
  created_at: string;
}

export interface OrganizationInvitationDto {
  id: string;
  organization: string;
  invited_email: string;
  invited_by: string;
  invited_by_email: string;
  status: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface DepartmentDto {
  id: string;
  organization: string;
  name: string;
  slug: string;
  description: string;
  created_at: string;
}

export interface TeamDto {
  id: string;
  organization: string;
  department: string | null;
  name: string;
  slug: string;
  description: string;
  created_at: string;
}

export interface TeamMembershipDto {
  id: string;
  organization: string;
  team: string;
  organization_membership: string;
  user_id: string;
  email: string;
  created_at: string;
}

export interface PermissionDto {
  id: string;
  code: string;
  name: string;
  description: string;
  category: string;
  scope_type: string;
  module_code: string | null;
  is_implemented: boolean;
  is_active: boolean;
}

export interface RoleDto {
  id: string;
  name: string;
  slug: string;
  description: string;
  scope_type: string;
  organization: string | null;
  is_system: boolean;
  is_assignable: boolean;
  is_active: boolean;
  permission_codes: string[];
  created_at: string;
}

export interface MembershipRoleDto {
  id: string;
  organization_membership: string;
  role: {
    id: string;
    name: string;
    slug: string;
    scope_type: string;
    is_system: boolean;
    is_active: boolean;
  };
  assigned_by: string | null;
  assigned_at: string;
}

export interface AuthorizationAuditLogDto {
  id: string;
  organization: string | null;
  actor: string | null;
  actor_email?: string | null;
  action: string;
  target_type: string;
  target_id: string;
  outcome: string;
  correlation_id: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export type AuditLogOrdering =
  | '-created_at'
  | 'created_at'
  | 'action'
  | '-action'
  | 'outcome'
  | '-outcome';

export interface AuthorizationAuditLogQuery {
  outcome?: 'success' | 'denied';
  action?: string;
  actor?: string;
  target_type?: string;
  target_id?: string;
  start_date?: string;
  end_date?: string;
  search?: string;
  ordering?: AuditLogOrdering;
  page?: number;
  page_size?: number;
}

export interface PaginatedAuthorizationAuditLogsDto {
  count: number;
  next: string | null;
  previous: string | null;
  results: AuthorizationAuditLogDto[];
}

export interface OrganizationUsageSummaryDto {
  generated_at: string;
  window_days: number;
  organization: {
    id: string;
    slug: string;
    name: string;
    status: string;
    is_operational: boolean;
  };
  workspace: {
    active_members: number;
    suspended_members: number;
    pending_invitations: number;
    departments: number;
    teams: number;
    custom_roles: number;
  };
  infrastructure: {
    active_services: number;
    archived_services: number;
    total_environments: number;
    restricted_environments: number;
    active_monitoring_modules: number;
    active_service_dependencies: number;
    active_integrations: number;
    failing_integrations: number;
    active_ingestion_credentials: number;
    active_otlp_credentials?: number;
  };
  telemetry_volume: {
    raw_records_24h: number;
    raw_records_window: number;
    processed_records_window: number;
    duplicate_records_window: number;
    failed_records_window: number;
    payload_bytes_24h: number;
    payload_bytes_window: number;
    log_events_window: number;
    metric_series_total: number;
    metric_points_window: number;
  };
  operations: {
    active_alert_rules: number;
    alerts_window: number;
    open_alerts: number;
    open_incidents: number;
    resolved_or_closed_incidents_window: number;
    active_slos: number;
  };
  collaboration_and_knowledge: {
    active_collaborations: number;
    completed_collaborations_window: number;
    active_expert_grants: number;
    overdue_expert_grants: number;
    approved_evidence_shares_window: number;
    published_knowledge_articles: number;
    public_knowledge_articles: number;
  };
  governance_and_audit: {
    active_service_access_grants: number;
    active_environment_access_grants: number;
    active_support_sessions: number;
    audit_access_granted: boolean;
    audit_events_24h: number | null;
    denied_events_24h: number | null;
    denied_events_window: number | null;
    recent_denied_actions: Array<{
      id: string;
      action: string;
      target_type: string;
      outcome: string;
      correlation_id: string;
      created_at: string;
    }>;
  };
}

export class GovernanceApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'GovernanceApiError';
    this.status = status;
    this.payload = payload;
  }
}

async function requestJson<T>(
  path: string,
  options: ApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new GovernanceApiError(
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
    if (Array.isArray(obj.results)) return obj.results as T[];
  }
  return [];
}

// --- Organization Settings ---

export async function getOrganizationDetail(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<{ organization: OrganizationDetailDto; membership: OrganizationMembershipDto }> {
  return requestJson<{ organization: OrganizationDetailDto; membership: OrganizationMembershipDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/`,
    options
  );
}

export async function updateOrganizationProfile(
  orgSlug: string,
  payload: Partial<{
    name: string;
    legal_name: string;
    industry: string;
    website: string;
    primary_contact_email: string;
    country_code: string;
    timezone_name: string;
  }>,
  options: ApiClientOptions = {}
): Promise<OrganizationDetailDto> {
  const data = await requestJson<{ organization: OrganizationDetailDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
  return data.organization;
}

// --- Members & Invitations ---

export async function listOrganizationMembers(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<OrganizationMembershipDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/`,
    options
  );
  return extractResults<OrganizationMembershipDto>(data);
}

export async function listOrganizationInvitations(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<OrganizationInvitationDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/invitations/`,
    options
  );
  return extractResults<OrganizationInvitationDto>(data);
}

export async function createOrganizationInvitation(
  orgSlug: string,
  invitedEmail: string,
  options: ApiClientOptions = {}
): Promise<OrganizationInvitationDto> {
  const data = await requestJson<{ invitation: OrganizationInvitationDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/invitations/`,
    options,
    { method: 'POST', body: JSON.stringify({ invited_email: invitedEmail }) }
  );
  return data.invitation;
}

export async function revokeOrganizationInvitation(
  orgSlug: string,
  invitationId: string,
  options: ApiClientOptions = {}
): Promise<OrganizationInvitationDto> {
  const data = await requestJson<{ invitation: OrganizationInvitationDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/invitations/${encodeURIComponent(invitationId)}/revoke/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.invitation;
}

export async function suspendMembership(
  orgSlug: string,
  membershipId: string,
  options: ApiClientOptions = {}
): Promise<OrganizationMembershipDto> {
  const data = await requestJson<{ membership: OrganizationMembershipDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/${encodeURIComponent(membershipId)}/suspend/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.membership;
}

export async function removeMembership(
  orgSlug: string,
  membershipId: string,
  options: ApiClientOptions = {}
): Promise<OrganizationMembershipDto> {
  const data = await requestJson<{ membership: OrganizationMembershipDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/${encodeURIComponent(membershipId)}/remove/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.membership;
}

// --- Departments & Teams ---

export async function listDepartments(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<DepartmentDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/departments/`,
    options
  );
  return extractResults<DepartmentDto>(data);
}

export async function createDepartment(
  orgSlug: string,
  payload: { name: string; description?: string },
  options: ApiClientOptions = {}
): Promise<DepartmentDto> {
  const data = await requestJson<{ department: DepartmentDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/departments/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.department;
}

export async function listTeams(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<TeamDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/teams/`,
    options
  );
  return extractResults<TeamDto>(data);
}

export async function createTeam(
  orgSlug: string,
  payload: { name: string; department_id?: string | null; description?: string },
  options: ApiClientOptions = {}
): Promise<TeamDto> {
  const data = await requestJson<{ team: TeamDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/teams/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.team;
}

export async function addTeamMember(
  orgSlug: string,
  teamId: string,
  membershipId: string,
  options: ApiClientOptions = {}
): Promise<TeamMembershipDto> {
  const data = await requestJson<{ team_membership: TeamMembershipDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/teams/${encodeURIComponent(teamId)}/members/`,
    options,
    { method: 'POST', body: JSON.stringify({ membership_id: membershipId }) }
  );
  return data.team_membership;
}

// --- RBAC Roles & Audit Logs ---

export async function listRoles(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<RoleDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/roles/`,
    options
  );
  return extractResults<RoleDto>(data);
}

export async function createCustomRole(
  orgSlug: string,
  payload: { name: string; description?: string; permission_codes: string[] },
  options: ApiClientOptions = {}
): Promise<RoleDto> {
  const data = await requestJson<{ role: RoleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/roles/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.role;
}

export async function updateCustomRole(
  orgSlug: string,
  roleId: string,
  payload: Partial<{ name: string; description: string; permission_codes: string[]; is_active: boolean }>,
  options: ApiClientOptions = {}
): Promise<RoleDto> {
  const data = await requestJson<{ role: RoleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/roles/${encodeURIComponent(roleId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
  return data.role;
}

export async function deleteCustomRole(
  orgSlug: string,
  roleId: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/roles/${encodeURIComponent(roleId)}/`,
    options,
    { method: 'DELETE' }
  );
}

export async function listPermissionCatalog(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<PermissionDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/permissions/`,
    options
  );
  return extractResults<PermissionDto>(data);
}

export async function listMembershipRoles(
  orgSlug: string,
  membershipId: string,
  options: ApiClientOptions = {}
): Promise<MembershipRoleDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/${encodeURIComponent(membershipId)}/roles/`,
    options
  );
  return extractResults<MembershipRoleDto>(data);
}

export async function assignRoleToMembership(
  orgSlug: string,
  membershipId: string,
  roleId: string,
  options: ApiClientOptions = {}
): Promise<MembershipRoleDto> {
  const data = await requestJson<{ membership_role: MembershipRoleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/${encodeURIComponent(membershipId)}/roles/`,
    options,
    { method: 'POST', body: JSON.stringify({ role_id: roleId }) }
  );
  return data.membership_role;
}

export async function revokeRoleFromMembership(
  orgSlug: string,
  membershipId: string,
  roleId: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/members/${encodeURIComponent(membershipId)}/roles/${encodeURIComponent(roleId)}/`,
    options,
    { method: 'DELETE' }
  );
}

function buildAuditLogQueryString(query: AuthorizationAuditLogQuery = {}): string {
  const params = new URLSearchParams();
  if (query.outcome) params.set('outcome', query.outcome);
  if (query.action?.trim()) params.set('action', query.action.trim());
  if (query.actor?.trim()) params.set('actor', query.actor.trim());
  if (query.target_type?.trim()) params.set('target_type', query.target_type.trim());
  if (query.target_id?.trim()) params.set('target_id', query.target_id.trim());
  if (query.start_date?.trim()) params.set('start_date', query.start_date.trim());
  if (query.end_date?.trim()) params.set('end_date', query.end_date.trim());
  if (query.search?.trim()) params.set('search', query.search.trim());
  if (query.ordering) params.set('ordering', query.ordering);
  if (typeof query.page === 'number' && query.page >= 1) params.set('page', String(query.page));
  if (typeof query.page_size === 'number' && query.page_size >= 1) {
    params.set('page_size', String(query.page_size));
  }
  return params.toString();
}

export async function queryAuthorizationAuditLogs(
  orgSlug: string,
  query: AuthorizationAuditLogQuery = {},
  options: ApiClientOptions = {}
): Promise<PaginatedAuthorizationAuditLogsDto> {
  const qs = buildAuditLogQueryString(query);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/audit-logs/${qs ? `?${qs}` : ''}`,
    options
  );
  const results = extractResults<AuthorizationAuditLogDto>(data);
  if (data && typeof data === 'object' && !Array.isArray(data)) {
    const obj = data as {
      count?: unknown;
      next?: unknown;
      previous?: unknown;
    };
    return {
      count: typeof obj.count === 'number' ? obj.count : results.length,
      next: typeof obj.next === 'string' ? obj.next : null,
      previous: typeof obj.previous === 'string' ? obj.previous : null,
      results,
    };
  }
  return {
    count: results.length,
    next: null,
    previous: null,
    results,
  };
}

export async function listAuthorizationAuditLogs(
  orgSlug: string,
  options: ApiClientOptions = {},
  filters?: { outcome?: 'success' | 'denied'; action?: string }
): Promise<AuthorizationAuditLogDto[]> {
  const res = await queryAuthorizationAuditLogs(orgSlug, filters ?? {}, options);
  return res.results;
}

export async function downloadAuthorizationAuditLogsExport(
  orgSlug: string,
  query: Omit<AuthorizationAuditLogQuery, 'page' | 'page_size'> = {},
  exportFormat: 'csv' | 'json' = 'csv',
  options: ApiClientOptions = {}
): Promise<{ filename: string; content: string; mimeType: string }> {
  const sp = new URLSearchParams();
  sp.set('export_format', exportFormat);
  if (query.outcome) sp.set('outcome', query.outcome);
  if (query.action?.trim()) sp.set('action', query.action.trim());
  if (query.actor?.trim()) sp.set('actor', query.actor.trim());
  if (query.target_type?.trim()) sp.set('target_type', query.target_type.trim());
  if (query.target_id?.trim()) sp.set('target_id', query.target_id.trim());
  if (query.start_date?.trim()) sp.set('start_date', query.start_date.trim());
  if (query.end_date?.trim()) sp.set('end_date', query.end_date.trim());
  if (query.search?.trim()) sp.set('search', query.search.trim());
  if (query.ordering) sp.set('ordering', query.ordering);

  const baseUrl = resolveApiBaseUrl(options.apiBaseUrl);
  const headers: Record<string, string> = {};
  if (options.bearerToken && options.bearerToken.trim()) {
    headers.Authorization = `Bearer ${options.bearerToken.trim()}`;
  }

  const response = await fetch(
    `${baseUrl}/api/v1/organizations/${encodeURIComponent(orgSlug)}/audit-logs/export/?${sp.toString()}`,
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
    throw new GovernanceApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }

  const ext = exportFormat === 'json' ? 'json' : 'csv';
  return {
    filename: `${orgSlug}-audit-logs.${ext}`,
    content,
    mimeType: exportFormat === 'json' ? 'application/json' : 'text/csv;charset=utf-8;',
  };
}

export async function getOrganizationUsage(
  orgSlug: string,
  windowDays: 7 | 30 | 90 = 30,
  options: ApiClientOptions = {}
): Promise<OrganizationUsageSummaryDto> {
  const data = await requestJson<{ usage: OrganizationUsageSummaryDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/usage/?window_days=${windowDays}`,
    options
  );
  return data.usage;
}
