/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, Shield, Users } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  assignRoleToMembership,
  AuthorizationAuditLogDto,
  createCustomRole,
  createDepartment,
  createOrganizationInvitation,
  createTeam,
  deleteCustomRole,
  DepartmentDto,
  getOrganizationDetail,
  GovernanceApiError,
  listAuthorizationAuditLogs,
  listDepartments,
  listMembershipRoles,
  listOrganizationInvitations,
  listOrganizationMembers,
  listPermissionCatalog,
  listRoles,
  listTeams,
  MembershipRoleDto,
  OrganizationDetailDto,
  OrganizationInvitationDto,
  OrganizationMembershipDto,
  PermissionDto,
  removeMembership,
  revokeOrganizationInvitation,
  revokeRoleFromMembership,
  RoleDto,
  suspendMembership,
  TeamDto,
  updateOrganizationProfile,
} from '../../services/governanceApiService';
import { EmptyState } from '../ui/EmptyState';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { LiveOrgSupportConsentPanel } from '../admin/LivePlatformGovernancePanels';

interface LivePanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

function handleGovError(
  err: unknown,
  setErrorStatus: (s: number | null) => void,
  setErrorMessage: (m: string | null) => void
) {
  if (err instanceof GovernanceApiError) {
    setErrorStatus(err.status);
    setErrorMessage(err.message);
  } else {
    setErrorStatus(null);
    setErrorMessage(err instanceof Error ? err.message : String(err));
  }
}

export const LiveOrgTeamsPanel: React.FC<LivePanelProps> = ({ orgSlug, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [departments, setDepartments] = useState<DepartmentDto[]>([]);
  const [teams, setTeams] = useState<TeamDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [newDeptName, setNewDeptName] = useState('');
  const [newTeamName, setNewTeamName] = useState('');
  const [selectedDeptId, setSelectedDeptId] = useState('');
  const [busy, setBusy] = useState(false);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [deptList, teamList] = await Promise.all([
        listDepartments(orgSlug, clientOptions),
        listTeams(orgSlug, clientOptions),
      ]);
      setDepartments(deptList);
      setTeams(teamList);
    } catch (err) {
      handleGovError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleAddDepartment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDeptName.trim()) return;
    setBusy(true);
    try {
      const created = await createDepartment(orgSlug, { name: newDeptName.trim() }, clientOptions);
      setDepartments((prev) => [...prev, created]);
      setNewDeptName('');
      pushToast(t('دپارتمان ایجاد شد.', 'Department created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleAddTeam = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTeamName.trim()) return;
    setBusy(true);
    try {
      const created = await createTeam(
        orgSlug,
        { name: newTeamName.trim(), department_id: selectedDeptId || null },
        clientOptions
      );
      setTeams((prev) => [...prev, created]);
      setNewTeamName('');
      pushToast(t('تیم ایجاد شد.', 'Team created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-extrabold">{t('دپارتمان‌ها', 'Departments')}</h3>
        {loading ? (
          <div className="h-20 rounded-lg bg-[var(--bg-surface)] animate-pulse" />
        ) : departments.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">{t('دپارتمانی ثبت نشده است.', 'No departments yet.')}</p>
        ) : (
          <div className="space-y-2">
            {departments.map((d) => (
              <div key={d.id} className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs">
                <p className="font-bold">{d.name}</p>
                {d.description && <p className="text-[var(--text-secondary)]">{d.description}</p>}
              </div>
            ))}
          </div>
        )}
        <form onSubmit={handleAddDepartment} className="flex gap-2 pt-2">
          <input
            value={newDeptName}
            onChange={(e) => setNewDeptName(e.target.value)}
            placeholder={t('نام دپارتمان جدید...', 'New department name...')}
            className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
          />
          <button
            type="submit"
            disabled={busy}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            {t('افزودن', 'Add')}
          </button>
        </form>
      </div>

      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-extrabold">{t('تیم‌های عملیاتی', 'Teams')}</h3>
        {loading ? (
          <div className="h-20 rounded-lg bg-[var(--bg-surface)] animate-pulse" />
        ) : teams.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">{t('تیمی ثبت نشده است.', 'No teams yet.')}</p>
        ) : (
          <div className="space-y-2">
            {teams.map((tm) => (
              <div key={tm.id} className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs">
                <p className="font-bold">{tm.name}</p>
                <p className="font-mono text-[11px] text-[var(--text-muted)]">{tm.slug}</p>
              </div>
            ))}
          </div>
        )}
        <form onSubmit={handleAddTeam} className="space-y-2 pt-2">
          <select
            value={selectedDeptId}
            onChange={(e) => setSelectedDeptId(e.target.value)}
            className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
          >
            <option value="">{t('بدون دپارتمان', 'No department')}</option>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          <div className="flex gap-2">
            <input
              value={newTeamName}
              onChange={(e) => setNewTeamName(e.target.value)}
              placeholder={t('نام تیم جدید...', 'New team name...')}
              className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
            />
            <button
              type="submit"
              disabled={busy}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
            >
              {t('افزودن', 'Add')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export const LiveOrgMembersPanel: React.FC<LivePanelProps> = ({ orgSlug, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [members, setMembers] = useState<OrganizationMembershipDto[]>([]);
  const [invitations, setInvitations] = useState<OrganizationInvitationDto[]>([]);
  const [roles, setRoles] = useState<RoleDto[]>([]);
  const [memberRoles, setMemberRoles] = useState<Record<string, MembershipRoleDto[]>>({});
  const [selectedRoleByMember, setSelectedRoleByMember] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [inviteEmail, setInviteEmail] = useState('');
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [memList, invList, roleList] = await Promise.all([
        listOrganizationMembers(orgSlug, clientOptions),
        listOrganizationInvitations(orgSlug, clientOptions).catch(() => []),
        listRoles(orgSlug, clientOptions).catch(() => []),
      ]);
      setMembers(memList);
      setInvitations(invList);
      setRoles(roleList);

      const mrPairs = await Promise.all(
        memList.map(async (m) => ({
          id: m.id,
          assignments: await listMembershipRoles(orgSlug, m.id, clientOptions).catch(() => []),
        }))
      );
      const nextMap: Record<string, MembershipRoleDto[]> = {};
      mrPairs.forEach((p) => {
        nextMap[p.id] = p.assignments;
      });
      setMemberRoles(nextMap);
    } catch (err) {
      handleGovError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail.includes('@')) return;
    setBusyKey('invite');
    try {
      const created = await createOrganizationInvitation(orgSlug, inviteEmail.trim(), clientOptions);
      setInvitations((prev) => [created, ...prev]);
      setInviteEmail('');
      pushToast(t('دعوت‌نامه ثبت و ارسال شد.', 'Invitation created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleAssignRole = async (membershipId: string) => {
    const roleId = selectedRoleByMember[membershipId];
    if (!roleId) return;
    setBusyKey(`assign:${membershipId}`);
    try {
      const created = await assignRoleToMembership(orgSlug, membershipId, roleId, clientOptions);
      setMemberRoles((prev) => ({
        ...prev,
        [membershipId]: [...(prev[membershipId] || []), created],
      }));
      pushToast(t('نقش اختصاص یافت.', 'Role assigned.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleRevokeRole = async (membershipId: string, roleId: string) => {
    setBusyKey(`revoke:${membershipId}:${roleId}`);
    try {
      await revokeRoleFromMembership(orgSlug, membershipId, roleId, clientOptions);
      setMemberRoles((prev) => ({
        ...prev,
        [membershipId]: (prev[membershipId] || []).filter((mr) => mr.role.id !== roleId),
      }));
      pushToast(t('نقش لغو شد.', 'Role revoked.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleStatusAction = async (membershipId: string, action: 'suspend' | 'remove') => {
    setBusyKey(`${action}:${membershipId}`);
    try {
      const updated =
        action === 'suspend'
          ? await suspendMembership(orgSlug, membershipId, clientOptions)
          : await removeMembership(orgSlug, membershipId, clientOptions);
      setMembers((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      pushToast(
        action === 'suspend' ? t('عضویت تعلیق شد.', 'Member suspended.') : t('عضو حذف شد.', 'Member removed.'),
        'info'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleRevokeInvite = async (invitationId: string) => {
    setBusyKey(`rev-inv:${invitationId}`);
    try {
      const updated = await revokeOrganizationInvitation(orgSlug, invitationId, clientOptions);
      setInvitations((prev) => prev.map((i) => (i.id === updated.id ? updated : i)));
      pushToast(t('دعوت‌نامه لغو شد.', 'Invitation revoked.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-4">
      <form
        onSubmit={handleInvite}
        className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap gap-2 items-center text-xs"
      >
        <input
          type="email"
          required
          value={inviteEmail}
          onChange={(e) => setInviteEmail(e.target.value)}
          placeholder="engineer@company.com"
          className="flex-1 min-w-[220px] px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
        />
        <button
          type="submit"
          disabled={busyKey === 'invite'}
          className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
        >
          {t('دعوت عضو جدید', 'Send Invitation')}
        </button>
      </form>

      {loading ? (
        <div className="space-y-2.5">
          {[1, 2].map((i) => (
            <div key={i} className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
          ))}
        </div>
      ) : members.length === 0 ? (
        <EmptyState
          icon={Users}
          title={t('عضوی یافت نشد', 'No Members Listed')}
          description={t('اعضای سازمان پس از پذیرش دعوت‌نامه اینجا نمایش داده می‌شوند.', 'Organization members appear here.')}
        />
      ) : (
        <div className="space-y-2.5">
          {members.map((m) => {
            const assigned = memberRoles[m.id] || [];
            return (
              <div
                key={m.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5 text-xs"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <p className="font-bold font-mono">{m.email}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {m.status} · {m.is_owner ? 'Owner' : 'Member'} · Joined: {m.joined_at || m.created_at}
                    </p>
                  </div>
                  {!m.is_owner && m.status === 'active' && (
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={busyKey === `suspend:${m.id}`}
                        onClick={() => void handleStatusAction(m.id, 'suspend')}
                        className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] text-[11px] font-bold cursor-pointer"
                      >
                        {t('تعلیق', 'Suspend')}
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `remove:${m.id}`}
                        onClick={() => void handleStatusAction(m.id, 'remove')}
                        className="px-2.5 py-1 rounded-lg border border-rose-500/30 text-rose-600 text-[11px] font-bold cursor-pointer"
                      >
                        {t('حذف', 'Remove')}
                      </button>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-bold text-[var(--text-muted)]">{t('نقش‌ها:', 'Roles:')}</span>
                    {assigned.length === 0 ? (
                      <span className="text-[11px] text-[var(--text-muted)]">{t('بدون نقش اضافه', 'None')}</span>
                    ) : (
                      assigned.map((mr) => (
                        <button
                          key={mr.id}
                          type="button"
                          onClick={() => void handleRevokeRole(m.id, mr.role.id)}
                          title={t('کلیک برای لغو نقش', 'Click to revoke role')}
                          className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 underline cursor-pointer"
                        >
                          {mr.role.name} ×
                        </button>
                      ))
                    )}
                  </div>
                  {roles.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <select
                        value={selectedRoleByMember[m.id] || ''}
                        onChange={(e) =>
                          setSelectedRoleByMember((prev) => ({ ...prev, [m.id]: e.target.value }))
                        }
                        className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]"
                      >
                        <option value="">{t('انتخاب نقش...', 'Select role...')}</option>
                        {roles.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.name}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={busyKey === `assign:${m.id}` || !selectedRoleByMember[m.id]}
                        onClick={() => void handleAssignRole(m.id)}
                        className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer disabled:opacity-50"
                      >
                        {t('انتساب', 'Assign')}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {invitations.length > 0 && (
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <h3 className="font-extrabold">{t('دعوت‌نامه‌های سازمان', 'Organization Invitations')}</h3>
          {invitations.map((inv) => (
            <div key={inv.id} className="flex items-center justify-between gap-2 font-mono text-[11px]">
              <span>
                {inv.invited_email} · {inv.status}
              </span>
              {inv.status === 'pending' && (
                <button
                  type="button"
                  onClick={() => void handleRevokeInvite(inv.id)}
                  className="text-rose-600 hover:underline font-sans font-bold cursor-pointer"
                >
                  {t('لغو دعوت‌نامه', 'Revoke')}
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const LiveOrgRolesPanel: React.FC<LivePanelProps> = ({ orgSlug, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [roles, setRoles] = useState<RoleDto[]>([]);
  const [permissions, setPermissions] = useState<PermissionDto[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuthorizationAuditLogDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [roleName, setRoleName] = useState('');
  const [selectedCodes, setSelectedCodes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [roleList, permList, auditList] = await Promise.all([
        listRoles(orgSlug, clientOptions),
        listPermissionCatalog(orgSlug, clientOptions).catch(() => []),
        listAuthorizationAuditLogs(orgSlug, clientOptions).catch(() => []),
      ]);
      setRoles(roleList);
      setPermissions(permList);
      setAuditLogs(auditList);
    } catch (err) {
      handleGovError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const togglePerm = (code: string) => {
    setSelectedCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  };

  const handleCreateRole = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!roleName.trim() || selectedCodes.length === 0) return;
    setBusy(true);
    try {
      const created = await createCustomRole(
        orgSlug,
        { name: roleName.trim(), permission_codes: selectedCodes },
        clientOptions
      );
      setRoles((prev) => [...prev, created]);
      setRoleName('');
      setSelectedCodes([]);
      pushToast(t('نقش سفارشی ایجاد شد.', 'Custom role created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteRole = async (roleId: string) => {
    setBusy(true);
    try {
      await deleteCustomRole(orgSlug, roleId, clientOptions);
      setRoles((prev) => prev.filter((r) => r.id !== roleId));
      pushToast(t('نقش سفارشی حذف شد.', 'Custom role deleted.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-5">
      {loading ? (
        <div className="h-28 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {roles.map((r) => (
              <div
                key={r.id}
                className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="font-extrabold">{r.name}</p>
                    <p className="font-mono text-[11px] text-[var(--text-muted)]">
                      {r.slug} · {r.is_system ? 'System' : 'Custom'} · {r.scope_type}
                    </p>
                  </div>
                  {!r.is_system && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDeleteRole(r.id)}
                      className="text-rose-600 hover:underline text-[11px] font-bold cursor-pointer"
                    >
                      {t('حذف', 'Delete')}
                    </button>
                  )}
                </div>
                <p className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {r.permission_codes.length} permissions: {r.permission_codes.slice(0, 6).join(', ')}
                  {r.permission_codes.length > 6 ? ' ...' : ''}
                </p>
              </div>
            ))}
          </div>

          <form
            onSubmit={handleCreateRole}
            className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs"
          >
            <div className="flex items-center gap-2">
              <Shield className="w-4 h-4 text-emerald-600" />
              <h3 className="text-sm font-extrabold">{t('ساخت نقش سفارشی سازمان', 'Create Custom Organization Role')}</h3>
            </div>
            <input
              value={roleName}
              onChange={(e) => setRoleName(e.target.value)}
              placeholder={t('نام نقش (مثال: Incident Auditor)', 'Role name (e.g. Incident Auditor)')}
              className="w-full max-w-sm px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
            {permissions.length > 0 && (
              <div className="max-h-48 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-1.5 p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                {permissions.map((perm) => (
                  <label key={perm.code} className="flex items-center gap-1.5 cursor-pointer text-[11px] font-mono">
                    <input
                      type="checkbox"
                      checked={selectedCodes.includes(perm.code)}
                      onChange={() => togglePerm(perm.code)}
                    />
                    <span className="truncate">{perm.code}</span>
                  </label>
                ))}
              </div>
            )}
            <button
              type="submit"
              disabled={busy || !roleName.trim() || selectedCodes.length === 0}
              className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {t('ایجاد نقش', 'Create Role')}
            </button>
          </form>

          {auditLogs.length > 0 && (
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
              <h3 className="font-extrabold">{t('گزارش ممیزی دسترسی‌ها', 'Authorization Audit Stream')}</h3>
              <div className="space-y-1.5 max-h-56 overflow-y-auto font-mono text-[11px]">
                {auditLogs.slice(0, 15).map((log) => (
                  <div key={log.id} className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-1">
                    <span>
                      {log.action} · {log.outcome} · {log.target_type}
                    </span>
                    <span className="text-[var(--text-muted)] tabular-nums">{log.created_at}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};

export const LiveOrgSettingsPanel: React.FC<LivePanelProps> = ({ orgSlug, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [detail, setDetail] = useState<OrganizationDetailDto | null>(null);
  const [name, setName] = useState('');
  const [legalName, setLegalName] = useState('');
  const [industry, setIndustry] = useState('');
  const [website, setWebsite] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [countryCode, setCountryCode] = useState('');
  const [timezoneName, setTimezoneName] = useState('UTC');

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await getOrganizationDetail(orgSlug, clientOptions);
      setDetail(res.organization);
      setName(res.organization.name);
      setLegalName(res.organization.legal_name || '');
      setIndustry(res.organization.industry || '');
      setWebsite(res.organization.website || '');
      setContactEmail(res.organization.primary_contact_email || '');
      setCountryCode(res.organization.country_code || '');
      setTimezoneName(res.organization.timezone_name || 'UTC');
    } catch (err) {
      handleGovError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const updated = await updateOrganizationProfile(
        orgSlug,
        {
          name: name.trim(),
          legal_name: legalName.trim(),
          industry: industry.trim(),
          website: website.trim(),
          primary_contact_email: contactEmail.trim(),
          country_code: countryCode.trim().toUpperCase(),
          timezone_name: timezoneName.trim() || 'UTC',
        },
        clientOptions
      );
      setDetail(updated);
      pushToast(t('تنظیمات سازمان در بکند ذخیره شد.', 'Organization profile updated.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSaving(false);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  if (loading || !detail) {
    return <div className="h-44 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse max-w-xl" />;
  }

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleSave}
        className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 max-w-xl text-xs"
      >
        <div className="flex items-center justify-between">
          <span className="font-mono text-[11px] text-[var(--text-muted)]">
            {detail.slug} · {detail.status}
          </span>
          <button
            type="button"
            onClick={() => void fetchAll()}
            className="inline-flex items-center gap-1 text-[11px] font-bold text-[var(--text-secondary)] cursor-pointer"
          >
            <RefreshCw className="w-3 h-3" />
            <span>{t('بازخوانی', 'Reload')}</span>
          </button>
        </div>

        <label className="block space-y-1">
          <span className="font-bold">{t('نام سازمان', 'Organization Name')}</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('نام حقوقی', 'Legal Name')}</span>
            <input
              value={legalName}
              onChange={(e) => setLegalName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('صنعت', 'Industry')}</span>
            <input
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('ایمیل تماس اصلی', 'Primary Contact Email')}</span>
            <input
              type="email"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('وب‌سایت', 'Website')}</span>
            <input
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="block space-y-1">
            <span className="font-bold">{t('کد کشور', 'Country Code')}</span>
            <input
              maxLength={2}
              value={countryCode}
              onChange={(e) => setCountryCode(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-bold">{t('منطقه زمانی', 'Timezone')}</span>
            <input
              value={timezoneName}
              onChange={(e) => setTimezoneName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        <button
          type="submit"
          disabled={saving}
          className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
        >
          {saving ? t('در حال ذخیره...', 'Saving...') : t('ذخیره تنظیمات', 'Save Profile')}
        </button>
      </form>

      <LiveOrgSupportConsentPanel orgSlug={orgSlug} />
    </div>
  );
};
