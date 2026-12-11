/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Building2,
  CheckCircle2,
  Eye,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  XCircle,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  PlatformApiError,
  PlatformAuditLogDto,
  PlatformExpertDto,
  PlatformMarketplaceOpsDto,
  PlatformObservabilityDto,
  PlatformOrganizationSummaryDto,
  PlatformOverviewDto,
  SupportAccessSessionDto,
  SupportSessionInspectDto,
  approveOrgSupportSession,
  denyOrgSupportSession,
  getPlatformObservability,
  getPlatformOverview,
  inspectSupportSessionOrg,
  listOrgSupportSessions,
  listPlatformAuditLogs,
  listPlatformExperts,
  listPlatformMarketplaceOps,
  listPlatformOrganizations,
  listPlatformSupportSessions,
  reactivatePlatformOrganization,
  requestSupportAccessSession,
  revokeOrgSupportSession,
  revokePlatformSupportSession,
  suspendPlatformExpert,
  suspendPlatformOrganization,
  verifyPlatformExpert,
} from '../../services/platformApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { DataTable } from '../ui/DataTable';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { Modal } from '../ui/Modal';
import { StatusBadge, toneFromSeverity } from '../ui/StatusBadge';

interface LiveAdminPanelProps {
  onSwitchToDemo?: () => void;
}

function handlePlatformError(
  err: unknown,
  setStatus: (s: number | null) => void,
  setMsg: (m: string | null) => void
) {
  if (err instanceof PlatformApiError) {
    setStatus(err.status);
    setMsg(err.message);
    return;
  }
  setStatus(null);
  setMsg(err instanceof Error ? err.message : String(err));
}

export const LiveAdminOverviewPanel: React.FC<LiveAdminPanelProps> = ({ onSwitchToDemo }) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [overview, setOverview] = useState<PlatformOverviewDto | null>(null);
  const [recentAudits, setRecentAudits] = useState<PlatformAuditLogDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [ov, audits] = await Promise.all([
        getPlatformOverview(clientOptions),
        listPlatformAuditLogs({ limit: 8 }, clientOptions).catch(() => []),
      ]);
      setOverview(ov);
      setRecentAudits(audits);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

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

  if (loading || !overview) {
    return <div className="h-44 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />;
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('سازمان‌ها (کل / تعلیق)', 'Organizations (Total / Suspended)')}</span>
            <Building2 className="w-4 h-4 text-violet-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {overview.total_organizations} / {overview.suspended_organizations}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {overview.active_organizations} {t('فعال', 'active')}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('متخصصان تاییدشده', 'Verified Experts')}</span>
            <UserCheck className="w-4 h-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {overview.verified_experts} / {overview.total_experts}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {overview.total_experts - overview.verified_experts} {t('در انتظار یا تعلیق', 'pending or suspended')}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('رخدادهای باز پلتفرم', 'Open Incidents')}</span>
            <Activity className="w-4 h-4 text-amber-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">{overview.open_incidents}</p>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {t('شمارش فراداده‌ای بدون مشاهده لاگ خام', 'Aggregate metadata count only')}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-muted)]">
            <span>{t('سشن‌های پشتیبانی', 'Support Sessions')}</span>
            <ShieldAlert className="w-4 h-4 text-rose-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {overview.active_support_sessions} / {overview.requested_support_sessions}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {t('فعال / در انتظار رضایت سازمان', 'Active / awaiting consent')}
          </p>
        </div>
      </div>

      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold">
            {t('آخرین رویدادهای ممیزی پلتفرم', 'Recent Platform Audit Events')}
          </h2>
          <button
            type="button"
            onClick={() => void fetchAll()}
            className="inline-flex items-center gap-1 text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>

        {recentAudits.length === 0 ? (
          <EmptyState
            title={t('رویدادی ثبت نشده است', 'No audit events recorded yet')}
            description={t('رویدادهای ممیزی حاکمیت پلتفرم پس از انجام عملیات اینجا نمایش داده می‌شوند.', 'Platform governance audit events appear here once actions occur.')}
          />
        ) : (
          <div className="space-y-2 text-xs">
            {recentAudits.map((ev) => (
              <div
                key={ev.id}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <span className="font-mono font-bold text-violet-600 dark:text-violet-400">
                    {ev.action}
                  </span>
                  <span className="mx-2 text-[var(--text-muted)]">·</span>
                  <span className="font-mono text-[11px]">
                    {ev.actor_email || 'system'} → {ev.organization_slug || 'platform'} ({ev.target_type})
                  </span>
                </div>
                <StatusBadge
                  label={ev.outcome.toUpperCase()}
                  tone={ev.outcome === 'success' ? 'success' : 'critical'}
                />
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const LiveAdminOrganizationsPanel: React.FC<LiveAdminPanelProps> = ({ onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [rows, setRows] = useState<PlatformOrganizationSummaryDto[]>([]);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [targetOrg, setTargetOrg] = useState<PlatformOrganizationSummaryDto | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const list = await listPlatformOrganizations(
        { status: statusFilter || undefined, search: search.trim() || undefined },
        clientOptions
      );
      setRows(list);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, search, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleConfirmStatusChange = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetOrg || reason.trim().length < 3) return;
    setBusy(true);
    try {
      const updated =
        targetOrg.status === 'suspended'
          ? await reactivatePlatformOrganization(targetOrg.id, reason.trim(), clientOptions)
          : await suspendPlatformOrganization(targetOrg.id, reason.trim(), clientOptions);
      setRows((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      pushToast(
        updated.status === 'suspended'
          ? t(`سازمان ${updated.name} تعلیق شد.`, `Organization ${updated.name} suspended.`)
          : t(`سازمان ${updated.name} فعال شد.`, `Organization ${updated.name} reactivated.`),
        'info'
      );
      setTargetOrg(null);
      setReason('');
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
    <div className="space-y-4">
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو نام یا شناسه سازمان...', 'Search organization name or slug...')}
      >
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
          <option value="active">ACTIVE</option>
          <option value="onboarding">ONBOARDING</option>
          <option value="suspended">SUSPENDED</option>
          <option value="closed">CLOSED</option>
        </select>
      </FilterBar>

      {loading ? (
        <div className="h-36 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : (
        <DataTable
          rows={rows}
          keyExtractor={(o) => o.id}
          emptyState={
            <EmptyState
              title={t('سازمانی یافت نشد', 'No organizations matched')}
              description={t('فیلترهای جستجو یا وضعیت را تغییر دهید.', 'Adjust search or status filters to inspect organizations.')}
            />
          }
          columns={[
            {
              key: 'org',
              header: t('سازمان', 'Organization'),
              render: (o) => (
                <div>
                  <p className="font-extrabold">{o.name}</p>
                  <p className="text-[11px] font-mono text-[var(--text-muted)]">
                    /{o.slug} {o.industry ? `· ${o.industry}` : ''}
                  </p>
                </div>
              ),
            },
            {
              key: 'counts',
              header: t('اعضا / سرویس / رخداد', 'Members / Services / Incidents'),
              render: (o) => (
                <span className="font-mono text-xs tabular-nums">
                  {o.member_count} / {o.service_count} / {o.open_incident_count}
                </span>
              ),
            },
            {
              key: 'collab',
              header: t('همکاری فعال', 'Collaborations'),
              render: (o) => <span className="font-mono text-xs tabular-nums">{o.collaboration_count}</span>,
            },
            {
              key: 'status',
              header: t('وضعیت', 'Status'),
              render: (o) => (
                <StatusBadge
                  label={o.status.toUpperCase()}
                  tone={o.status === 'active' || o.status === 'onboarding' ? 'success' : 'critical'}
                  dot
                />
              ),
            },
            {
              key: 'action',
              header: t('عملیات', 'Action'),
              render: (o) =>
                o.status !== 'closed' ? (
                  <button
                    type="button"
                    onClick={() => {
                      setTargetOrg(o);
                      setReason('');
                    }}
                    className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer hover:border-violet-500"
                  >
                    {o.status === 'suspended' ? t('فعال‌سازی', 'Reactivate') : t('تعلیق', 'Suspend')}
                  </button>
                ) : (
                  <span className="text-[11px] text-[var(--text-muted)]">Closed</span>
                ),
            },
          ]}
        />
      )}

      <Modal
        open={!!targetOrg}
        onClose={() => setTargetOrg(null)}
        title={
          targetOrg?.status === 'suspended'
            ? t('فعال‌سازی مجدد سازمان', 'Reactivate Organization')
            : t('تعلیق موقت سازمان', 'Suspend Organization')
        }
      >
        <form onSubmit={handleConfirmStatusChange} className="space-y-3 text-xs">
          <p className="text-[var(--text-secondary)]">
            {targetOrg?.name} (<code>{targetOrg?.slug}</code>)
          </p>
          <label className="block space-y-1">
            <span className="font-bold">{t('علت ثبت‌شده در Audit Log', 'Mandatory Audit Reason')}</span>
            <input
              required
              minLength={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={t('مثال: بررسی نقض سیاست یا رفع مشکل صورتحساب', 'e.g. Compliance review or billing resolution')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setTargetOrg(null)}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={busy || reason.trim().length < 3}
              className="px-4 py-1.5 rounded-lg bg-violet-600 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {busy
                ? t('در حال ثبت...', 'Applying...')
                : targetOrg?.status === 'suspended'
                  ? t('تایید فعال‌سازی', 'Confirm Reactivate')
                  : t('تایید تعلیق', 'Confirm Suspend')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export const LiveAdminExpertsPanel: React.FC<LiveAdminPanelProps> = ({ onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [experts, setExperts] = useState<PlatformExpertDto[]>([]);
  const [search, setSearch] = useState('');
  const [permittedFilter, setPermittedFilter] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const list = await listPlatformExperts(
        { search: search.trim() || undefined, permitted: permittedFilter || undefined },
        clientOptions
      );
      setExperts(list);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [search, permittedFilter, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleModerate = async (expert: PlatformExpertDto, verify: boolean) => {
    setBusyId(expert.id);
    try {
      const updated = verify
        ? await verifyPlatformExpert(expert.id, 'Verified by platform administrator', clientOptions)
        : await suspendPlatformExpert(expert.id, 'Suspended by platform administrator', clientOptions);
      setExperts((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
      pushToast(
        verify
          ? t(`صلاحیت ${updated.full_name} تایید شد.`, `Expert ${updated.full_name} verified.`)
          : t(`حساب ${updated.full_name} تعلیق شد.`, `Expert ${updated.full_name} suspended.`),
        verify ? 'success' : 'warning'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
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
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو متخصص...', 'Search experts by name, email, or headline...')}
      >
        <select
          value={permittedFilter}
          onChange={(e) => setPermittedFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه متخصصان', 'All Experts')}</option>
          <option value="true">{t('تاییدشده', 'Verified / Permitted')}</option>
          <option value="false">{t('تاییدنشده / تعلیق', 'Unverified / Suspended')}</option>
        </select>
      </FilterBar>

      {loading ? (
        <div className="h-36 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : experts.length === 0 ? (
        <EmptyState
          title={t('متخصصی یافت نشد', 'No experts registered matching this filter')}
          description={t('فیلتر جستجو را تغییر دهید یا منتظر ثبت‌نام متخصص جدید بمانید.', 'Modify filters or wait for new expert registrations.')}
        />
      ) : (
        <div className="space-y-3">
          {experts.map((exp) => (
            <div
              key={exp.id}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs"
            >
              <div className="space-y-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm font-extrabold">{exp.full_name}</span>
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">{exp.user_email}</span>
                  <StatusBadge
                    label={exp.is_collaboration_permitted ? 'VERIFIED' : 'SUSPENDED / UNVERIFIED'}
                    tone={exp.is_collaboration_permitted ? 'success' : 'warning'}
                    dot
                  />
                </div>
                <p className="text-[var(--text-secondary)]">{exp.headline}</p>
                {exp.skill_names.length > 0 && (
                  <p className="font-mono text-[11px] text-[var(--text-muted)]">
                    Skills: {exp.skill_names.join(', ')}
                  </p>
                )}
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {!exp.is_collaboration_permitted && (
                  <button
                    type="button"
                    disabled={busyId === exp.id}
                    onClick={() => void handleModerate(exp, true)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>{t('تایید صلاحیت', 'Verify')}</span>
                  </button>
                )}
                {exp.is_collaboration_permitted && (
                  <button
                    type="button"
                    disabled={busyId === exp.id}
                    onClick={() => void handleModerate(exp, false)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-bold cursor-pointer disabled:opacity-50"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>{t('تعلیق صلاحیت', 'Suspend')}</span>
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const LiveAdminAuditLogsPanel: React.FC<LiveAdminPanelProps> = ({ onSwitchToDemo }) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [logs, setLogs] = useState<PlatformAuditLogDto[]>([]);
  const [search, setSearch] = useState('');
  const [outcome, setOutcome] = useState('');
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const rows = await listPlatformAuditLogs(
        { search: search.trim() || undefined, outcome: outcome || undefined, limit: 100 },
        clientOptions
      );
      setLogs(rows);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [search, outcome, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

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
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('فیلتر اقدام، ایمیل یا شناسه...', 'Filter action, actor email, org slug, or target...')}
      >
        <select
          value={outcome}
          onChange={(e) => setOutcome(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه نتایج', 'All Outcomes')}</option>
          <option value="success">SUCCESS</option>
          <option value="denied">DENIED</option>
        </select>
      </FilterBar>

      {loading ? (
        <div className="h-36 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : (
        <DataTable
          rows={logs}
          keyExtractor={(l) => l.id}
          emptyState={
            <EmptyState
              title={t('گزارشی یافت نشد', 'No audit events recorded')}
              description={t('رویدادهای امنیتی متناسب با این فیلتر یافت نشد.', 'No audit events match the active filter criteria.')}
            />
          }
          columns={[
            {
              key: 'ts',
              header: t('زمان', 'Timestamp'),
              render: (l) => (
                <span className="font-mono text-[11px] tabular-nums">
                  {new Date(l.created_at).toLocaleString()}
                </span>
              ),
            },
            {
              key: 'outcome',
              header: t('نتیجه', 'Outcome'),
              render: (l) => (
                <StatusBadge
                  label={l.outcome.toUpperCase()}
                  tone={l.outcome === 'success' ? 'success' : 'critical'}
                />
              ),
            },
            {
              key: 'action',
              header: t('عملیات', 'Action'),
              render: (l) => <span className="font-mono font-bold text-xs">{l.action}</span>,
            },
            {
              key: 'org',
              header: t('دامنه / سازمان', 'Scope'),
              render: (l) => (
                <span className="font-mono text-xs">{l.organization_slug || 'platform'}</span>
              ),
            },
            {
              key: 'actor',
              header: t('کاربر', 'Actor'),
              render: (l) => (
                <span className="font-mono text-[11px]">{l.actor_email || 'system'}</span>
              ),
            },
            {
              key: 'target',
              header: t('هدف', 'Target'),
              render: (l) => (
                <span className="font-mono text-[11px]">
                  {l.target_type}:{l.target_id.slice(0, 8)}
                </span>
              ),
            },
          ]}
        />
      )}
    </div>
  );
};

export const LiveAdminSupportSessionsPanel: React.FC<LiveAdminPanelProps> = ({
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [orgs, setOrgs] = useState<PlatformOrganizationSummaryDto[]>([]);
  const [sessions, setSessions] = useState<SupportAccessSessionDto[]>([]);
  const [orgId, setOrgId] = useState('');
  const [reason, setReason] = useState('');
  const [durationHours, setDurationHours] = useState('4');
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [inspectOpen, setInspectOpen] = useState(false);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectSnapshot, setInspectSnapshot] = useState<SupportSessionInspectDto | null>(null);
  const [inspectError, setInspectError] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [orgList, sessionList] = await Promise.all([
        listPlatformOrganizations({}, clientOptions),
        listPlatformSupportSessions({}, clientOptions),
      ]);
      setOrgs(orgList);
      setSessions(sessionList);
      if (orgList.length > 0) {
        setOrgId((prev) => prev || orgList[0].id);
      }
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleRequestSession = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!orgId || reason.trim().length < 5) return;
    setSubmitting(true);
    try {
      const created = await requestSupportAccessSession(
        {
          organization_id: orgId,
          reason: reason.trim(),
          scope_summary: 'read_only_operational_metadata',
          duration_hours: Math.max(1, Math.min(72, Number(durationHours) || 4)),
        },
        clientOptions
      );
      setSessions((prev) => [created, ...prev]);
      setReason('');
      pushToast(
        t(
          'درخواست سشن پشتیبانی ثبت شد و تا تایید ادمین سازمان غیرفعال می‌ماند.',
          'Support access requested — remains inactive until an Organization Admin approves it.'
        ),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevoke = async (sessionId: string) => {
    try {
      const updated = await revokePlatformSupportSession(sessionId, clientOptions);
      setSessions((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      pushToast(t('سشن پشتیبانی لغو شد.', 'Support session revoked.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    }
  };

  const handleInspectOrg = async (session: SupportAccessSessionDto) => {
    setInspectOpen(true);
    setInspectBusy(true);
    setInspectSnapshot(null);
    setInspectError(null);
    try {
      const snap = await inspectSupportSessionOrg(session.id, clientOptions);
      setInspectSnapshot(snap);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setInspectError(msg);
      pushToast(msg, 'error');
    } finally {
      setInspectBusy(false);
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
      <form
        onSubmit={handleRequestSession}
        className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 md:grid-cols-5 gap-3 text-xs items-end"
      >
        <label className="space-y-1 block">
          <span className="font-bold">{t('سازمان مقصد', 'Organization')}</span>
          <select
            value={orgId}
            onChange={(e) => setOrgId(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
          >
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name} ({o.slug})
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1 md:col-span-2 block">
          <span className="font-bold">{t('علت درخواست پشتیبانی', 'Justification Reason')}</span>
          <input
            required
            minLength={5}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t('مثال: بررسی تنظیمات OTLP با تایید سازمان', 'e.g. Inspect stuck OTLP exporter metadata')}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </label>

        <label className="space-y-1 block">
          <span className="font-bold">{t('مدت (ساعت)', 'Duration (hrs)')}</span>
          <input
            type="number"
            min={1}
            max={72}
            value={durationHours}
            onChange={(e) => setDurationHours(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
          />
        </label>

        <button
          type="submit"
          disabled={submitting || !orgId || reason.trim().length < 5}
          className="py-2 px-4 rounded-lg bg-violet-600 text-white font-bold cursor-pointer disabled:opacity-50"
        >
          {submitting
            ? t('در حال ارسال...', 'Requesting...')
            : t('ثبت درخواست دسترسی', 'Request Support Access')}
        </button>
      </form>

      {loading ? (
        <div className="h-36 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : sessions.length === 0 ? (
        <EmptyState
          title={t('هیچ سشن پشتیبانی ثبت نشده است', 'No support access sessions yet')}
          description={t('از فرم بالا برای ثبت درخواست دسترسی پشتیبانی با رضایت سازمان استفاده کنید.', 'Use the form above to request a consent-bound support access session.')}
        />
      ) : (
        <div className="space-y-3">
          {sessions.map((s) => (
            <div
              key={s.id}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm font-extrabold">
                    {s.organization_name} ({s.organization_slug})
                  </span>
                  <StatusBadge
                    label={s.status.toUpperCase()}
                    tone={
                      s.is_currently_effective
                        ? 'success'
                        : s.status === 'requested'
                          ? 'warning'
                          : toneFromSeverity(s.status)
                    }
                    dot
                  />
                </div>
                <p className="text-[var(--text-secondary)]">{s.reason}</p>
                <p className="text-[11px] font-mono text-[var(--text-muted)]">
                  Scope: {s.scope_summary} · Requested: {s.requested_duration_hours}h
                  {s.approved_by_email ? ` · Approved by ${s.approved_by_email}` : ''}
                  {s.expires_at ? ` · Expires ${new Date(s.expires_at).toLocaleString()}` : ''}
                </p>
              </div>

              <div className="flex items-center gap-2 shrink-0 flex-wrap">
                {s.is_currently_effective && (
                  <button
                    type="button"
                    onClick={() => void handleInspectOrg(s)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-white font-bold cursor-pointer"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>{t('بازرسی فراداده‌ای (فقط خواندنی)', 'Inspect Org (Read-Only)')}</span>
                  </button>
                )}
                {(s.status === 'requested' || s.status === 'active' || s.status === 'approved') && (
                  <button
                    type="button"
                    onClick={() => void handleRevoke(s.id)}
                    className="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-600 dark:text-rose-400 font-bold cursor-pointer"
                  >
                    {t('لغو سشن', 'Revoke')}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={inspectOpen}
        onClose={() => setInspectOpen(false)}
        title={t('بازرسی فراداده‌ای سازمان با رضایت فعال', 'Consented Read-Only Organization Snapshot')}
        maxWidth="lg"
      >
        {inspectBusy ? (
          <div className="h-32 rounded-xl bg-[var(--bg-surface)] animate-pulse" />
        ) : inspectError ? (
          <div role="alert" className="p-4 rounded-xl border border-rose-500/40 bg-rose-500/10 text-xs text-rose-700 dark:text-rose-300">
            {inspectError}
          </div>
        ) : inspectSnapshot ? (
          <div className="space-y-4 text-xs">
            <div className="p-3 rounded-xl bg-violet-500/10 border border-violet-500/30 flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-extrabold text-sm">
                  {inspectSnapshot.organization.name} ({inspectSnapshot.organization.slug})
                </p>
                <p className="text-[11px] text-[var(--text-secondary)]">
                  {inspectSnapshot.organization.industry || '—'} · Status: {inspectSnapshot.organization.status.toUpperCase()}
                </p>
              </div>
              <span className="font-mono text-[11px] text-violet-700 dark:text-violet-300">
                {t('بدون دسترسی به لاگ خام یا محرمانه‌ها', 'Sanitized metadata only — raw payloads excluded')}
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[10px] text-[var(--text-muted)] block">{t('اعضای فعال', 'Members')}</span>
                <span className="font-mono font-extrabold text-base tabular-nums">{inspectSnapshot.counts.active_members}</span>
              </div>
              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[10px] text-[var(--text-muted)] block">{t('سرویس‌ها', 'Services')}</span>
                <span className="font-mono font-extrabold text-base tabular-nums">{inspectSnapshot.counts.services_total}</span>
              </div>
              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[10px] text-[var(--text-muted)] block">{t('هشدارهای فعال', 'Active Alerts')}</span>
                <span className="font-mono font-extrabold text-base tabular-nums">{inspectSnapshot.counts.active_alerts}</span>
              </div>
              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[10px] text-[var(--text-muted)] block">{t('رخدادهای باز', 'Open Incidents')}</span>
                <span className="font-mono font-extrabold text-base tabular-nums">{inspectSnapshot.counts.open_incidents}</span>
              </div>
              <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="text-[10px] text-[var(--text-muted)] block">{t('همکاری‌ها', 'Collaborations')}</span>
                <span className="font-mono font-extrabold text-base tabular-nums">{inspectSnapshot.counts.active_collaborations}</span>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
                <h4 className="font-extrabold">{t('سرویس‌های سازمان', 'Registered Services')} ({inspectSnapshot.services.length})</h4>
                {inspectSnapshot.services.length === 0 ? (
                  <p className="text-[var(--text-muted)]">—</p>
                ) : (
                  <div className="space-y-1.5 max-h-44 overflow-y-auto">
                    {inspectSnapshot.services.map((svc) => (
                      <div key={svc.id} className="flex items-center justify-between font-mono text-[11px]">
                        <span className="font-bold">{svc.slug} ({svc.service_type})</span>
                        <span className="text-[var(--text-muted)]">
                          {svc.environment_count} env · {svc.active_integration_count} otlp
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
                <h4 className="font-extrabold">{t('آخرین رخدادهای فراداده‌ای', 'Recent Incidents (Metadata)')} ({inspectSnapshot.recent_incidents.length})</h4>
                {inspectSnapshot.recent_incidents.length === 0 ? (
                  <p className="text-[var(--text-muted)]">—</p>
                ) : (
                  <div className="space-y-1.5 max-h-44 overflow-y-auto">
                    {inspectSnapshot.recent_incidents.map((inc) => (
                      <div key={inc.id} className="flex items-center justify-between gap-2 text-[11px]">
                        <span className="truncate font-semibold">{inc.title}</span>
                        <span className="font-mono shrink-0 text-[var(--text-muted)]">
                          {inc.severity.toUpperCase()} · {inc.status.toUpperCase()}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
};

export const LiveAdminMarketplaceOpsPanel: React.FC<LiveAdminPanelProps> = ({
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [rows, setRows] = useState<PlatformMarketplaceOpsDto[]>([]);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [marketplaceOnly, setMarketplaceOnly] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const data = await listPlatformMarketplaceOps(
        {
          search: search.trim() || undefined,
          status: statusFilter || undefined,
          marketplace_only:
            marketplaceOnly === 'true'
              ? true
              : marketplaceOnly === 'false'
              ? false
              : undefined,
        },
        clientOptions
      );
      setRows(data);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, marketplaceOnly, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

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
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو عنوان پرونده، سازمان یا رخداد...', 'Search collaboration request, org, or incident...')}
      >
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
          <option value="requested">REQUESTED</option>
          <option value="accepted">ACCEPTED</option>
          <option value="active">ACTIVE</option>
          <option value="resolved">RESOLVED</option>
          <option value="closed">CLOSED</option>
        </select>
        <select
          value={marketplaceOnly}
          onChange={(e) => setMarketplaceOnly(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('کل درخواست‌ها', 'All Requests')}</option>
          <option value="true">{t('بازارگاه عمومی', 'Open Marketplace Only')}</option>
          <option value="false">{t('دعوت مستقیم', 'Direct / Scoped Only')}</option>
        </select>
      </FilterBar>

      {loading ? (
        <div className="h-36 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : (
        <DataTable
          rows={rows}
          keyExtractor={(r) => r.id}
          emptyState={
            <EmptyState
              title={t('پرونده همکاری در بازارگاه یافت نشد', 'No Marketplace Requests Found')}
              description={t('فیلترها را تغییر دهید یا منتظر انتشار درخواست‌های جدید بمانید.', 'Adjust filters or wait for organizations to publish collaboration requests.')}
            />
          }
          columns={[
            {
              key: 'req',
              header: t('پرونده و رخداد', 'Request & Incident'),
              render: (r) => (
                <div>
                  <p className="font-extrabold">{r.title}</p>
                  <p className="text-[11px] font-mono text-[var(--text-muted)]">
                    {r.organization_name} (/{r.organization_slug}) · {r.service_slug} · {r.incident_severity.toUpperCase()}
                  </p>
                </div>
              ),
            },
            {
              key: 'gate',
              header: t('بسته‌های شواهد پالایش‌شده', 'Sanitized Shares'),
              render: (r) => (
                <StatusBadge
                  label={r.approved_share_count > 0 ? `${r.approved_share_count} SHARED` : 'PENDING'}
                  tone={r.approved_share_count > 0 ? 'success' : 'warning'}
                  mono
                />
              ),
            },
            {
              key: 'funnel',
              header: t('پیشنهاد / دسترسی فعال', 'Proposals / Active Grants'),
              render: (r) => (
                <span className="font-mono text-xs tabular-nums">
                  {r.submitted_proposal_count} / {r.proposal_count} bids · {r.active_grant_count} grant(s)
                </span>
              ),
            },
            {
              key: 'expert',
              header: t('متخصص منتخب', 'Selected Expert'),
              render: (r) => (
                <span className="font-mono text-[11px]">
                  {r.selected_expert_email || (r.is_open_marketplace ? t('باز برای پیشنهاد', 'Open Marketplace') : '—')}
                </span>
              ),
            },
            {
              key: 'status',
              header: t('وضعیت', 'Lifecycle'),
              render: (r) => (
                <StatusBadge
                  label={`${r.status.toUpperCase()}${r.resolution_status && r.resolution_status !== 'none' ? ` · ${r.resolution_status.toUpperCase()}` : ''}`}
                  tone={r.status === 'active' || r.status === 'resolved' ? 'success' : toneFromSeverity(r.status)}
                />
              ),
            },
          ]}
        />
      )}
    </div>
  );
};

export const LiveOrgSupportConsentPanel: React.FC<{ orgSlug: string }> = ({ orgSlug }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [sessions, setSessions] = useState<SupportAccessSessionDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadSessions = useCallback(async () => {
    setLoading(true);
    setForbidden(false);
    try {
      const list = await listOrgSupportSessions(orgSlug, clientOptions);
      setSessions(list);
    } catch (err) {
      if (err instanceof PlatformApiError && (err.status === 401 || err.status === 403)) {
        setForbidden(true);
      }
      setSessions([]);
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const handleApprove = async (s: SupportAccessSessionDto) => {
    setBusyId(s.id);
    try {
      const updated = await approveOrgSupportSession(
        orgSlug,
        s.id,
        s.requested_duration_hours,
        clientOptions
      );
      setSessions((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      pushToast(t('سشن پشتیبانی با زمان محدود تایید شد.', 'Support access session approved.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleDeny = async (s: SupportAccessSessionDto) => {
    setBusyId(s.id);
    try {
      const updated = await denyOrgSupportSession(
        orgSlug,
        s.id,
        'Declined by organization administrator',
        clientOptions
      );
      setSessions((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      pushToast(t('درخواست پشتیبانی رد شد.', 'Support access request denied.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleRevoke = async (s: SupportAccessSessionDto) => {
    setBusyId(s.id);
    try {
      const updated = await revokeOrgSupportSession(orgSlug, s.id, clientOptions);
      setSessions((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      pushToast(t('دسترسی پشتیبانی لغو شد.', 'Support access session revoked.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  if (loading || forbidden) return null;

  return (
    <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 max-w-xl text-xs">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-extrabold">
            {t('رضایت و دسترسی پشتیبانی پلتفرم', 'Consented Platform Support Access')}
          </h3>
          <p className="text-[11px] text-[var(--text-secondary)]">
            {t(
              'درخواست‌های پشتیبانی فقط پس از تایید صریح مدیر سازمان برای بازه زمانی محدود فعال می‌شوند.',
              'Support requests remain inactive until explicitly approved for a bounded window.'
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSessions()}
          className="inline-flex items-center gap-1 text-[11px] font-bold text-[var(--text-secondary)] cursor-pointer"
        >
          <RefreshCw className="w-3 h-3" />
          <span>{t('بازخوانی', 'Reload')}</span>
        </button>
      </div>

      {sessions.length === 0 ? (
        <p className="text-[var(--text-muted)]">
          {t('هیچ درخواست پشتیبانی فعالی برای این سازمان ثبت نشده است.', 'No support access requests recorded for this organization.')}
        </p>
      ) : (
        <div className="space-y-2">
          {sessions.map((s) => (
            <div
              key={s.id}
              className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="font-mono font-bold">{s.requested_by_email}</span>
                <StatusBadge
                  label={s.status.toUpperCase()}
                  tone={s.is_currently_effective ? 'success' : s.status === 'requested' ? 'warning' : 'neutral'}
                  dot
                />
              </div>
              <p className="text-[var(--text-secondary)]">{s.reason}</p>
              <p className="font-mono text-[10px] text-[var(--text-muted)]">
                Duration: {s.requested_duration_hours}h · Scope: {s.scope_summary}
              </p>

              <div className="flex items-center gap-2">
                {s.status === 'requested' && (
                  <>
                    <button
                      type="button"
                      disabled={busyId === s.id}
                      onClick={() => void handleApprove(s)}
                      className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
                    >
                      {t('تایید دسترسی', 'Approve Access')}
                    </button>
                    <button
                      type="button"
                      disabled={busyId === s.id}
                      onClick={() => void handleDeny(s)}
                      className="px-3 py-1 rounded-lg border border-rose-500/40 text-rose-600 font-bold cursor-pointer disabled:opacity-50"
                    >
                      {t('رد درخواست', 'Deny')}
                    </button>
                  </>
                )}
                {(s.status === 'active' || s.status === 'approved') && (
                  <button
                    type="button"
                    disabled={busyId === s.id}
                    onClick={() => void handleRevoke(s)}
                    className="px-3 py-1 rounded-lg border border-rose-500/40 text-rose-600 font-bold cursor-pointer disabled:opacity-50"
                  >
                    {t('لغو فوری', 'Revoke Session')}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const LiveAdminObservabilityPanel: React.FC<LiveAdminPanelProps> = ({
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [data, setData] = useState<PlatformObservabilityDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadObservability = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const obs = await getPlatformObservability(clientOptions);
      setData(obs);
    } catch (err) {
      handlePlatformError(err, setErrorStatus, setErrorMessage);
    } finally {
      setLoading(false);
    }
  }, [clientOptions]);

  useEffect(() => {
    void loadObservability();
  }, [loadObservability]);

  if (loading && !data) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4" aria-busy="true">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className="h-28 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
          />
        ))}
      </div>
    );
  }

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={() => void loadObservability()}
        onRetry={() => void loadObservability()}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  if (!data) {
    return (
      <EmptyState
        title={t('داده رصدپذیری موجود نیست', 'No Observability Snapshot Available')}
        description={t(
          'امکان دریافت شاخص‌های زنده پلتفرم وجود نداشت.',
          'Unable to retrieve live platform diagnostics.'
        )}
      />
    );
  }

  const overdueSweepTotal =
    data.access_governance.overdue_grants_pending_sweep +
    data.access_governance.overdue_invitations_pending_sweep +
    data.access_governance.overdue_support_sessions_pending_sweep;

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <p className="text-xs text-[var(--text-secondary)]">
          {t(
            'سلامت زنده پایگاه‌داده، زمان پاسخ API و صف‌های عملیاتی (کاملاً ایزوله از داده‌های مشتریان).',
            'Live database connectivity, API latency distribution, and governance backlog (tenant-isolated).'
          )}
        </p>
        <button
          type="button"
          onClick={() => void loadObservability()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold hover:bg-[var(--bg-surface)] cursor-pointer disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('به‌روزرسانی', 'Refresh')}</span>
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('پایگاه‌داده PostgreSQL', 'PostgreSQL Database')}
            </span>
            <StatusBadge
              label={data.database.status.toUpperCase()}
              tone={data.database.status === 'connected' ? 'success' : 'critical'}
              dot
            />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {data.database.ping_latency_ms.toFixed(2)} ms
          </p>
          <p className="text-[11px] text-[var(--text-secondary)] tabular-nums">
            {t('مایگریشن‌های اعمال‌شده:', 'Applied migrations:')} {data.database.applied_migrations}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('تاخیر API (P95)', 'HTTP Runtime (P95)')}
            </span>
            <StatusBadge
              label={`${data.http_runtime.server_error_rate_pct}% 5xx`}
              tone={data.http_runtime.server_error_requests > 0 ? 'warning' : 'success'}
            />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {data.http_runtime.p95_latency_ms.toFixed(1)} ms
          </p>
          <p className="text-[11px] text-[var(--text-secondary)] tabular-nums">
            {t('کل درخواست‌ها:', 'Requests:')} {data.http_runtime.total_requests} ·{' '}
            {t('میانگین:', 'Avg:')} {data.http_runtime.avg_latency_ms.toFixed(1)} ms
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('پایپ‌لاین تله‌متری (۲۴ ساعت)', 'Telemetry Pipeline (24h)')}
            </span>
            <StatusBadge
              label={
                data.telemetry_pipeline_24h.failed_records > 0
                  ? `${data.telemetry_pipeline_24h.failed_records} FAILED`
                  : 'HEALTHY'
              }
              tone={data.telemetry_pipeline_24h.failed_records > 0 ? 'warning' : 'success'}
            />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {data.telemetry_pipeline_24h.processed_records} / {data.telemetry_pipeline_24h.total_records}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)] tabular-nums">
            {t('قابل تلاش مجدد:', 'Retryable:')} {data.telemetry_pipeline_24h.retryable_failed_records} ·{' '}
            {t('ادغام‌های فعال:', 'Active integrations:')} {data.integrations.active}/{data.integrations.total}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold text-[var(--text-muted)]">
              {t('صف پاکسازی دسترسی‌ها', 'Access Governance Sweep')}
            </span>
            <StatusBadge
              label={overdueSweepTotal > 0 ? `${overdueSweepTotal} OVERDUE` : 'CLEAN'}
              tone={overdueSweepTotal > 0 ? 'warning' : 'success'}
            />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">
            {data.access_governance.active_collaboration_grants}
          </p>
          <p className="text-[11px] text-[var(--text-secondary)] tabular-nums">
            {t('مجوز فعال · رد دسترسی ۲۴س:', 'Active grants · 24h denials:')}{' '}
            {data.access_governance.denied_authorization_events_24h}
          </p>
        </div>
      </div>

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-extrabold uppercase tracking-wider text-[var(--text-muted)]">
            {t(
              'رخدادهای اخیر تاخیر یا خطای ۵xx در سرور',
              'Recent Slow Requests & Server Errors (Sanitized Route Groups)'
            )}
          </h3>
          <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {t('نمونه پنجره:', 'Sample size:')} {data.http_runtime.window_sample_size}
          </span>
        </div>

        {data.http_runtime.recent_anomalies.length === 0 ? (
          <EmptyState
            title={t('هیچ خطای سرور یا درخواست کندی ثبت نشده است', 'No Slow Requests or Server Errors Recorded')}
            description={t(
              'همه مسیرهای API در پنجره جاری با تاخیر عادی و بدون خطای 5xx پاسخ داده‌اند.',
              'All observed API route groups responded within latency thresholds with zero 5xx errors.'
            )}
          />
        ) : (
          <DataTable
            rows={data.http_runtime.recent_anomalies}
            keyExtractor={(row) => `${row.timestamp}-${row.correlation_id}-${row.path_group}`}
            columns={[
              {
                key: 'kind',
                header: t('نوع', 'Kind'),
                render: (row) => (
                  <StatusBadge
                    label={row.kind === 'server_error' ? '5XX ERROR' : 'SLOW'}
                    tone={row.kind === 'server_error' ? 'critical' : 'warning'}
                  />
                ),
              },
              {
                key: 'route',
                header: t('مسیر', 'Route Group'),
                render: (row) => (
                  <span className="font-mono font-semibold">
                    {row.method} {row.path_group}
                  </span>
                ),
              },
              {
                key: 'status',
                header: t('کد وضعیت', 'Status'),
                render: (row) => <span className="font-mono tabular-nums">{row.status_code}</span>,
              },
              {
                key: 'duration',
                header: t('زمان پاسخ', 'Latency'),
                render: (row) => (
                  <span className="font-mono tabular-nums">{row.duration_ms.toFixed(1)} ms</span>
                ),
              },
              {
                key: 'corr',
                header: 'Correlation ID',
                render: (row) => (
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                    {row.correlation_id}
                  </span>
                ),
              },
            ]}
          />
        )}
      </div>
    </div>
  );
};

