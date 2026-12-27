/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  DemoAccount,
  MonitoringModuleId,
  Organization,
  OrgMembership,
  SupportAccessSession,
  UserRole,
} from '../types';

export type PermissionAction =
  | 'org:view'
  | 'org:onboarding'
  | 'org:manage_members'
  | 'org:manage_roles'
  | 'org:manage_teams'
  | 'org:manage_services'
  | 'org:manage_integrations'
  | 'org:manage_policies'
  | 'org:triage_incidents'
  | 'org:approve_sanitization'
  | 'org:request_expert'
  | 'org:hire_expert'
  | 'org:collaborate'
  | 'org:approve_resolution'
  | 'org:manage_kb'
  | 'org:manage_billing'
  | 'org:manage_settings'
  | 'expert:workspace'
  | 'expert:submit_proposals'
  | 'expert:collaborate'
  | 'admin:platform';

const ROLE_MODULE_DEFAULTS: Record<UserRole, MonitoringModuleId[]> = {
  org_owner: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
  org_admin: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
  it_operator: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
  software_operator: ['software'],
  infra_operator: ['infrastructure'],
  database_operator: ['database', 'storage_backup'],
  network_operator: ['network'],
  security_operator: ['security'],
  storage_operator: ['storage_backup'],
  privacy_reviewer: ['security'],
  viewer: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
  expert: [],
  platform_admin: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
};

export function getDefaultModulesForRole(role: UserRole): MonitoringModuleId[] {
  return ROLE_MODULE_DEFAULTS[role] || [];
}

export function getMembershipForOrg(
  account: DemoAccount | null,
  orgId: string
): OrgMembership | undefined {
  if (!account) return undefined;
  return account.orgMemberships.find((m) => m.organizationId === orgId);
}

export function isSupportSessionActive(
  session: SupportAccessSession | null | undefined,
  orgId?: string,
  nowMs: number = Date.now()
): boolean {
  if (!session || !session.active) return false;
  if (orgId && session.targetOrganizationId !== orgId) return false;
  const raw = session.expiresAt?.trim();
  if (!raw) return false;

  const isoCandidate = raw.includes('T') ? raw : raw.replace(' ', 'T');
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(isoCandidate);
  const expiresMs = Date.parse(hasTz ? isoCandidate : `${isoCandidate}Z`);
  if (!Number.isFinite(expiresMs)) return false;

  return expiresMs > nowMs;
}

export function canAccessOrganization(
  account: DemoAccount | null,
  orgId: string,
  activeSupportSession?: SupportAccessSession | null
): boolean {
  if (!account) return false;
  if (getMembershipForOrg(account, orgId)) return true;
  if (account.isPlatformAdmin && isSupportSessionActive(activeSupportSession, orgId)) {
    return true;
  }
  return false;
}

export function canAccessModule(
  account: DemoAccount | null,
  orgId: string,
  moduleId: MonitoringModuleId,
  activeSupportSession?: SupportAccessSession | null
): boolean {
  if (!account) return false;
  if (account.isPlatformAdmin && isSupportSessionActive(activeSupportSession, orgId)) {
    return true;
  }
  const membership = getMembershipForOrg(account, orgId);
  if (!membership) return false;
  if (membership.role === 'org_owner' || membership.role === 'org_admin') return true;
  return membership.allowedModules.includes(moduleId);
}

export function hasOrgPermission(
  account: DemoAccount | null,
  org: Organization | undefined,
  action: PermissionAction,
  activeSupportSession?: SupportAccessSession | null
): boolean {
  if (!account) return false;

  if (action === 'admin:platform') {
    return !!account.isPlatformAdmin;
  }

  if (action.startsWith('expert:')) {
    return !!account.expertProfileId && account.environments.includes('expert');
  }

  if (!org) return false;

  // Support session grants read/diagnostic visibility only, never billing or signing privacy approvals
  if (account.isPlatformAdmin && isSupportSessionActive(activeSupportSession, org.id)) {
    return action === 'org:view' || action === 'org:triage_incidents';
  }

  const membership = getMembershipForOrg(account, org.id);
  if (!membership) return false;

  const role = membership.role;

  // Subscription entitlement check (e.g., dual approval and advanced analytics on growth/enterprise)
  if (role === 'viewer') {
    return action === 'org:view';
  }

  if (role === 'org_owner' || role === 'org_admin') {
    return true;
  }

  if (role === 'privacy_reviewer') {
    return [
      'org:view',
      'org:approve_sanitization',
      'org:manage_kb',
      'org:collaborate',
    ].includes(action);
  }

  if (role === 'it_operator') {
    return [
      'org:view',
      'org:manage_integrations',
      'org:manage_policies',
      'org:triage_incidents',
      'org:request_expert',
      'org:collaborate',
      'org:manage_kb',
    ].includes(action);
  }

  // Domain-scoped operators (software_operator, infra_operator, database_operator, network_operator, security_operator, storage_operator)
  return [
    'org:view',
    'org:manage_policies',
    'org:triage_incidents',
    'org:request_expert',
    'org:collaborate',
    'org:manage_kb',
  ].includes(action);
}

export function checkPlanEntitlement(
  org: Organization | undefined,
  feature: 'unlimited_services' | 'advanced_analytics' | 'dual_approval' | 'expert_marketplace'
): boolean {
  if (!org) return false;
  switch (feature) {
    case 'unlimited_services':
      return org.planTier === 'enterprise' || org.planTier === 'growth';
    case 'advanced_analytics':
      return org.planTier === 'enterprise' || org.planTier === 'growth';
    case 'dual_approval':
      return org.planTier === 'enterprise';
    case 'expert_marketplace':
      return true;
    default:
      return false;
  }
}
