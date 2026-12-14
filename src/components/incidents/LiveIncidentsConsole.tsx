/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  GitBranch,
  KeyRound,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  listOrganizationServices,
  listServiceEnvironments,
} from '../../services/otelApiService';
import {
  AuthorizationMeDto,
  IncidentApiError,
  IncidentDto,
  IncidentListFilters,
  IncidentPriority,
  IncidentSeverity,
  IncidentStatus,
  OrgMemberSummaryDto,
  OrganizationCorrelationOverviewDto,
  createIncident,
  getAuthorizationMe,
  getOrganizationCorrelationOverview,
  listIncidents,
  listOrganizationMembers,
  loginWithBackendCredentials,
  logoutBackendSession,
} from '../../services/incidentApiService';
import { DataTable, ColumnDef } from '../ui/DataTable';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';

interface LiveIncidentsConsoleProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

const STATUS_OPTIONS: IncidentStatus[] = [
  'open',
  'acknowledged',
  'investigating',
  'resolved',
  'closed',
];

const SEVERITY_OPTIONS: IncidentSeverity[] = [
  'critical',
  'error',
  'warning',
  'info',
  'debug',
];

const PRIORITY_OPTIONS: IncidentPriority[] = ['P1', 'P2', 'P3', 'P4'];

const ORDERING_OPTIONS: Array<{ value: string; fa: string; en: string }> = [
  { value: 'open_first', fa: 'بازها در ابتدا (اولویت عملیاتی)', en: 'Open first (operational priority)' },
  { value: 'priority', fa: 'اولویت بالاتر (P1 → P4)', en: 'Priority highest first (P1 → P4)' },
  { value: '-priority', fa: 'اولویت پایین‌تر (P4 → P1)', en: 'Priority lowest first (P4 → P1)' },
  { value: '-created_at', fa: 'جدیدترین ثبت', en: 'Newest created' },
  { value: 'created_at', fa: 'قدیمی‌ترین ثبت', en: 'Oldest created' },
  { value: '-last_alert_at', fa: 'آخرین هشدار', en: 'Latest alert' },
  { value: '-updated_at', fa: 'آخرین به‌روزرسانی', en: 'Recently updated' },
  { value: '-severity', fa: 'شدت نزولی', en: 'Severity descending' },
  { value: 'severity', fa: 'شدت صعودی', en: 'Severity ascending' },
];

function priorityBadgeClass(priority?: string): string {
  switch ((priority || '').toUpperCase()) {
    case 'P1':
      return 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/35';
    case 'P2':
      return 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35';
    case 'P3':
      return 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/35';
    default:
      return 'bg-[var(--bg-surface)] text-[var(--text-secondary)] border-[var(--border-subtle)]';
  }
}

function severityTextClass(severity: string): string {
  switch (severity.toLowerCase()) {
    case 'critical':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    case 'error':
      return 'text-rose-600 dark:text-rose-400 font-semibold';
    case 'warning':
      return 'text-amber-700 dark:text-amber-300 font-semibold';
    case 'info':
      return 'text-sky-700 dark:text-sky-300 font-medium';
    default:
      return 'text-[var(--text-secondary)] font-medium';
  }
}

function statusTextClass(status: string): string {
  switch (status.toLowerCase()) {
    case 'open':
      return 'text-rose-700 dark:text-rose-300 font-bold';
    case 'acknowledged':
    case 'investigating':
      return 'text-sky-700 dark:text-sky-300 font-semibold';
    case 'resolved':
      return 'text-emerald-700 dark:text-emerald-300 font-semibold';
    case 'closed':
      return 'text-[var(--text-muted)] font-medium';
    default:
      return 'text-[var(--text-secondary)] font-medium';
  }
}

function formatTimestamp(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

export const LiveIncidentsConsole: React.FC<LiveIncidentsConsoleProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken, setApiBearerToken } = useAuthSession();
  const navigate = useNavigate();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  // Reference metadata
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [filterEnvironments, setFilterEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [createEnvironments, setCreateEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [members, setMembers] = useState<OrgMemberSummaryDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [correlationOverview, setCorrelationOverview] =
    useState<OrganizationCorrelationOverviewDto | null>(null);
  const [clustersExpanded, setClustersExpanded] = useState<boolean>(true);

  // Incident list & pagination state
  const [incidents, setIncidents] = useState<IncidentDto[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [hasNext, setHasNext] = useState<boolean>(false);
  const [hasPrev, setHasPrev] = useState<boolean>(false);
  const [page, setPage] = useState<number>(1);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);

  // Server-side filters
  const [searchInput, setSearchInput] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<IncidentStatus | ''>('');
  const [severityFilter, setSeverityFilter] = useState<IncidentSeverity | ''>('');
  const [priorityFilter, setPriorityFilter] = useState<IncidentPriority | ''>('');
  const [serviceFilter, setServiceFilter] = useState<string>('');
  const [environmentFilter, setEnvironmentFilter] = useState<string>('');
  const [moduleFilter, setModuleFilter] = useState<string>('');
  const [assigneeFilter, setAssigneeFilter] = useState<string>('');
  const [ordering, setOrdering] = useState<string>('-created_at');
  const [sinceFilter, setSinceFilter] = useState<string>('');
  const [untilFilter, setUntilFilter] = useState<string>('');
  const [appliedFilters, setAppliedFilters] = useState<IncidentListFilters>({
    ordering: '-created_at',
    page: 1,
  });

  // Token bar, Backend Login & Create modal
  const [showTokenBar, setShowTokenBar] = useState<boolean>(false);
  const [loginEmail, setLoginEmail] = useState<string>('');
  const [loginPassword, setLoginPassword] = useState<string>('');
  const [loginBusy, setLoginBusy] = useState<boolean>(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState<boolean>(false);
  const [creating, setCreating] = useState<boolean>(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Create form fields
  const [newTitle, setNewTitle] = useState<string>('');
  const [newDescription, setNewDescription] = useState<string>('');
  const [newServiceId, setNewServiceId] = useState<string>('');
  const [newEnvironmentId, setNewEnvironmentId] = useState<string>('');
  const [newModule, setNewModule] = useState<string>('SOFTWARE');
  const [newSeverity, setNewSeverity] = useState<IncidentSeverity>('error');
  const [newPriority, setNewPriority] = useState<IncidentPriority | ''>('');
  const [newAssigneeMembershipId, setNewAssigneeMembershipId] = useState<string>('');

  const canCreateIncident = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes('incident.create'))
    : true;

  const loadMetadata = useCallback(async () => {
    const [svcRes, memRes, meRes, corrOvRes] = await Promise.allSettled([
      listOrganizationServices(orgSlug, clientOptions),
      listOrganizationMembers(orgSlug, clientOptions),
      getAuthorizationMe(orgSlug, clientOptions),
      getOrganizationCorrelationOverview(orgSlug, {}, clientOptions),
    ]);

    if (svcRes.status === 'fulfilled') {
      setServices(svcRes.value);
      if (svcRes.value.length > 0) {
        setNewServiceId((prev) =>
          svcRes.value.some((s) => s.id === prev) ? prev : svcRes.value[0].id
        );
      }
    } else {
      setServices([]);
    }

    if (memRes.status === 'fulfilled') {
      setMembers(memRes.value.filter((m) => m.status === 'active'));
    } else {
      setMembers([]);
    }

    if (meRes.status === 'fulfilled') {
      setAuthMe(meRes.value);
    } else {
      setAuthMe(null);
    }

    if (corrOvRes.status === 'fulfilled') {
      setCorrelationOverview(corrOvRes.value);
    } else {
      setCorrelationOverview(null);
    }
  }, [orgSlug, clientOptions]);

  const fetchIncidents = useCallback(
    async (filtersToApply: IncidentListFilters) => {
      setLoading(true);
      setErrorMessage(null);
      setErrorStatus(null);
      try {
        const res = await listIncidents(orgSlug, filtersToApply, clientOptions);
        setIncidents(res.results);
        setTotalCount(res.count);
        setHasNext(Boolean(res.next));
        setHasPrev(Boolean(res.previous));
      } catch (err) {
        setIncidents([]);
        setTotalCount(0);
        setHasNext(false);
        setHasPrev(false);
        if (err instanceof IncidentApiError) {
          setErrorStatus(err.status);
          setErrorMessage(err.message);
        } else {
          setErrorMessage(err instanceof Error ? err.message : String(err));
        }
      } finally {
        setLoading(false);
      }
    },
    [orgSlug, clientOptions]
  );

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    void fetchIncidents(appliedFilters);
  }, [fetchIncidents, appliedFilters]);

  useEffect(() => {
    if (!serviceFilter) {
      setFilterEnvironments([]);
      setEnvironmentFilter('');
      return;
    }
    let cancelled = false;
    void listServiceEnvironments(orgSlug, serviceFilter, clientOptions)
      .then((rows) => {
        if (!cancelled) setFilterEnvironments(rows);
      })
      .catch(() => {
        if (!cancelled) setFilterEnvironments([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, serviceFilter, clientOptions]);

  useEffect(() => {
    if (!newServiceId) {
      setCreateEnvironments([]);
      setNewEnvironmentId('');
      return;
    }
    let cancelled = false;
    void listServiceEnvironments(orgSlug, newServiceId, clientOptions)
      .then((rows) => {
        if (cancelled) return;
        setCreateEnvironments(rows);
        setNewEnvironmentId((prev) => (rows.some((e) => e.id === prev) ? prev : ''));
      })
      .catch(() => {
        if (!cancelled) setCreateEnvironments([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, newServiceId, clientOptions]);

  const handleApplyFilters = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setPage(1);
    setAppliedFilters({
      service_id: serviceFilter || undefined,
      environment_id: environmentFilter || undefined,
      monitoring_module: moduleFilter || undefined,
      status: statusFilter || undefined,
      severity: severityFilter || undefined,
      priority: priorityFilter || undefined,
      assignee_membership_id: assigneeFilter || undefined,
      search: searchInput.trim() || undefined,
      since: sinceFilter ? new Date(sinceFilter).toISOString() : undefined,
      until: untilFilter ? new Date(untilFilter).toISOString() : undefined,
      ordering: ordering || '-created_at',
      page: 1,
    });
  };

  const handleResetFilters = () => {
    setSearchInput('');
    setStatusFilter('');
    setSeverityFilter('');
    setPriorityFilter('');
    setServiceFilter('');
    setEnvironmentFilter('');
    setModuleFilter('');
    setAssigneeFilter('');
    setOrdering('-created_at');
    setSinceFilter('');
    setUntilFilter('');
    setPage(1);
    setAppliedFilters({ ordering: '-created_at', page: 1 });
  };

  const handleBackendLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError(null);
    if (!loginEmail.trim() || !loginPassword) {
      setLoginError(t('ایمیل و رمز عبور الزامی است.', 'Email and password are required.'));
      return;
    }
    setLoginBusy(true);
    try {
      const authRes = await loginWithBackendCredentials(
        { email: loginEmail.trim(), password: loginPassword },
        { bearerToken: undefined }
      );
      setApiBearerToken(authRes.access);
      setLoginPassword('');
      pushToast(t(`ورود به سرور با ${authRes.user.email} انجام شد.`, `Authenticated with backend as ${authRes.user.email}.`), 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setLoginError(msg);
      pushToast(msg, 'error');
    } finally {
      setLoginBusy(false);
    }
  };

  const handleBackendLogout = async () => {
    setLoginError(null);
    setLoginBusy(true);
    try {
      await logoutBackendSession();
    } catch {
      // Always clear in-memory access token even if refresh cookie was already cleared
    } finally {
      setApiBearerToken('');
      setLoginBusy(false);
      pushToast(t('نشست سرور پاک شد.', 'Backend session cleared from memory.'), 'info');
    }
  };

  const handlePageChange = (nextPage: number) => {
    if (nextPage < 1) return;
    setPage(nextPage);
    setAppliedFilters((prev) => ({ ...prev, page: nextPage }));
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateError(null);
    if (!newServiceId.trim()) {
      setCreateError(t('انتخاب سرویس الزامی است.', 'Selecting a service is required.'));
      return;
    }
    if (newTitle.trim().length < 3) {
      setCreateError(t('عنوان رخداد باید حداقل ۳ کاراکتر باشد.', 'Incident title must be at least 3 characters.'));
      return;
    }

    setCreating(true);
    try {
      const created = await createIncident(
        orgSlug,
        {
          service_id: newServiceId.trim(),
          environment_id: newEnvironmentId.trim() || null,
          monitoring_module: newModule,
          title: newTitle.trim(),
          description: newDescription.trim(),
          severity: newSeverity,
          ...(newPriority ? { priority: newPriority } : {}),
          assigned_membership_id: newAssigneeMembershipId.trim() || null,
        },
        clientOptions
      );
      setCreateOpen(false);
      setNewTitle('');
      setNewDescription('');
      setNewPriority('');
      setNewAssigneeMembershipId('');
      pushToast(t('رخداد جدید با موفقیت ثبت شد.', 'Incident created successfully.'), 'success');
      navigate(`/org/${orgSlug}/incidents/${created.id}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setCreateError(msg);
      pushToast(msg, 'error');
    } finally {
      setCreating(false);
    }
  };

  const columns: ColumnDef<IncidentDto>[] = [
    {
      key: 'incident',
      header: t('رخداد و محدوده', 'Incident & Scope'),
      render: (row) => (
        <div className="min-w-0 max-w-sm space-y-0.5">
          <p className="font-bold text-[var(--text-primary)] truncate">{row.title}</p>
          <div className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] font-mono truncate">
            <span>{row.service_name || row.service_slug}</span>
            <span aria-hidden="true">·</span>
            <span>{row.environment_name || row.environment_slug || t('سراسر سرویس', 'Service-wide')}</span>
            <span aria-hidden="true">·</span>
            <span>{row.monitoring_module}</span>
          </div>
        </div>
      ),
    },
    {
      key: 'severity_status',
      header: t('اولویت / شدت / وضعیت', 'Priority · Severity / Status'),
      render: (row) => (
        <div className="flex flex-wrap items-center gap-1.5 text-xs whitespace-nowrap">
          {row.priority && (
            <span
              className={`px-1.5 py-0.5 rounded border font-mono text-[10px] font-bold ${priorityBadgeClass(
                row.priority
              )}`}
            >
              {row.priority}
            </span>
          )}
          <span className={severityTextClass(row.severity)}>{row.severity.toUpperCase()}</span>
          <span aria-hidden="true" className="text-[var(--text-muted)]">/</span>
          <span className={statusTextClass(row.status)}>{row.status.toUpperCase()}</span>
          {row.post_incident_review?.status && (
            <span className="px-1.5 py-0.5 rounded border border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-mono text-[10px] font-bold">
              PIR: {row.post_incident_review.status.toUpperCase()}
            </span>
          )}
        </div>
      ),
    },
    {
      key: 'counts',
      header: t('همبستگی', 'Alerts / Events'),
      render: (row) => (
        <div className="font-mono text-[11px] tabular-nums text-[var(--text-secondary)] whitespace-nowrap">
          <span>{row.occurrence_count}</span>
          <span aria-hidden="true" className="mx-1 text-[var(--text-muted)]">·</span>
          <span>
            {row.linked_alert_count} {t('هشدار', 'alerts')}
          </span>
        </div>
      ),
    },
    {
      key: 'assignee',
      header: t('مسئول پیگیری', 'Assignee'),
      render: (row) => (
        <span className="text-xs text-[var(--text-secondary)] truncate block max-w-[180px]">
          {row.assigned_to_email || t('تخصیص‌نیافته', 'Unassigned')}
        </span>
      ),
    },
    {
      key: 'timestamps',
      header: t('آخرین رویداد', 'Last Alert / Updated'),
      render: (row) => (
        <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums whitespace-nowrap">
          {formatTimestamp(row.last_alert_at || row.updated_at)}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      {/* Action & API Connection Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <div className="flex items-center gap-3 text-xs text-[var(--text-secondary)] flex-wrap">
          <span className="font-bold text-[var(--text-primary)]">
            {t('مجموع رخدادها:', 'Total incidents:')}
          </span>
          <span className="font-mono tabular-nums font-bold text-[var(--text-primary)]">
            {totalCount}
          </span>
          {authMe?.membership?.email && (
            <>
              <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
              <span className="font-mono text-[11px] text-[var(--text-muted)]">
                {authMe.membership.email} ({authMe.is_owner ? t('مالک', 'Owner') : t('عضو فعال', 'Member')})
              </span>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => setShowTokenBar((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold hover:border-emerald-500 cursor-pointer whitespace-nowrap shrink-0"
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>{t('توکن دسترسی API', 'API Bearer Token')}</span>
          </button>

          <button
            type="button"
            onClick={() => void fetchIncidents(appliedFilters)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold hover:border-emerald-500 cursor-pointer disabled:opacity-50 whitespace-nowrap shrink-0"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('به‌روزرسانی', 'Refresh')}</span>
          </button>

          {canCreateIncident && (
            <button
              type="button"
              onClick={() => {
                setCreateError(null);
                setCreateOpen(true);
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer whitespace-nowrap shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('ثبت رخداد جدید', 'New Incident')}</span>
            </button>
          )}
        </div>
      </div>

      {showTokenBar && (
        <div className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3 text-xs">
          <form onSubmit={handleBackendLogin} className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 items-center">
            <input
              type="email"
              aria-label={t('ایمیل حساب سرور', 'Backend account email')}
              value={loginEmail}
              onChange={(e) => setLoginEmail(e.target.value)}
              placeholder={t('ایمیل حساب سرور (مثلاً operator@northstar.dev)', 'Backend user email')}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
            />
            <input
              type="password"
              aria-label={t('رمز عبور حساب سرور', 'Backend account password')}
              value={loginPassword}
              onChange={(e) => setLoginPassword(e.target.value)}
              placeholder={t('رمز عبور حساب سرور', 'Backend password')}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
            />
            <button
              type="submit"
              disabled={loginBusy}
              className="px-3 py-1.5 rounded-lg bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
            >
              {loginBusy ? t('در حال ورود...', 'Signing in...') : t('ورود واقعی به سرور (JWT)', 'Sign in to Backend')}
            </button>
            {apiBearerToken && (
              <button
                type="button"
                disabled={loginBusy}
                onClick={() => void handleBackendLogout()}
                className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold cursor-pointer whitespace-nowrap"
              >
                {t('خروج از نشست سرور', 'Clear Backend Session')}
              </button>
            )}
          </form>
          {loginError && (
            <p role="alert" className="text-rose-700 dark:text-rose-300 font-mono text-[11px]">
              {loginError}
            </p>
          )}
          <div className="flex flex-col sm:flex-row sm:items-center gap-3 pt-2 border-t border-[var(--border-subtle)]">
            <label className="flex-1 flex items-center gap-2 min-w-0">
              <span className="font-bold whitespace-nowrap">{t('توکن JWT:', 'Bearer Token:')}</span>
              <input
                type="password"
                value={apiBearerToken}
                onChange={(e) => setApiBearerToken(e.target.value)}
                placeholder={t('در صورت استفاده از احراز هویت JWT وارد کنید (فقط در حافظه موقت)', 'Optional JWT access token (held in memory only)')}
                className="flex-1 min-w-0 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-xs"
              />
            </label>
            <button
              type="button"
              onClick={() => {
                void loadMetadata();
                void fetchIncidents(appliedFilters);
              }}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer whitespace-nowrap shrink-0"
            >
              {t('اعمال و بارگذاری', 'Apply & Reload')}
            </button>
          </div>
        </div>
      )}

      {/* Server-side Filter Bar */}
      <form
        onSubmit={handleApplyFilters}
        className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs"
      >
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
          <div className="relative md:col-span-2">
            <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute top-2.5 start-3 pointer-events-none" />
            <input
              aria-label={t('جستجوی رخداد', 'Search incidents')}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder={t('جستجو در عنوان، شرح یا سرویس...', 'Search title, description, or service...')}
              className="w-full ps-8 pe-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
            />
          </div>

          <select
            aria-label={t('فیلتر وضعیت', 'Filter by status')}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as IncidentStatus | '')}
            className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
          >
            <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
            {STATUS_OPTIONS.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر شدت', 'Filter by severity')}
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value as IncidentSeverity | '')}
            className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
          >
            <option value="">{t('همه شدت‌ها', 'All Severities')}</option>
            {SEVERITY_OPTIONS.map((sev) => (
              <option key={sev} value={sev}>
                {sev}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر سرویس', 'Filter by service')}
            value={serviceFilter}
            onChange={(e) => {
              setServiceFilter(e.target.value);
              setEnvironmentFilter('');
            }}
            className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
          >
            <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر محیط', 'Filter by environment')}
            value={environmentFilter}
            disabled={!serviceFilter}
            onChange={(e) => setEnvironmentFilter(e.target.value)}
            className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold disabled:opacity-50"
          >
            <option value="">{t('همه محیط‌ها', 'All Environments')}</option>
            {filterEnvironments.map((env) => (
              <option key={env.id} value={env.id}>
                {env.name} ({env.slug})
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              aria-label={t('فیلتر ماژول', 'Filter by module')}
              value={moduleFilter}
              onChange={(e) => setModuleFilter(e.target.value)}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
            >
              <option value="">{t('همه ماژول‌ها', 'All Modules')}</option>
              {CANONICAL_MODULES.map((mod) => (
                <option key={mod.id} value={mod.id.toUpperCase()}>
                  {mod.shortTitle[lang]}
                </option>
              ))}
            </select>

            <select
              aria-label={t('فیلتر مسئول', 'Filter by assignee')}
              value={assigneeFilter}
              onChange={(e) => setAssigneeFilter(e.target.value)}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
            >
              <option value="">{t('همه مسئولین', 'All Assignees')}</option>
              {members.map((mem) => (
                <option key={mem.id} value={mem.id}>
                  {mem.email}
                </option>
              ))}
            </select>

            <select
              aria-label={t('فیلتر اولویت', 'Filter by priority')}
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value as IncidentPriority | '')}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-semibold"
            >
              <option value="">{t('همه اولویت‌ها', 'All Priorities')}</option>
              {PRIORITY_OPTIONS.map((pri) => (
                <option key={pri} value={pri}>
                  {pri}
                </option>
              ))}
            </select>

            <select
              aria-label={t('مرتب‌سازی', 'Ordering')}
              value={ordering}
              onChange={(e) => setOrdering(e.target.value)}
              className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold"
            >
              {ORDERING_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {t(opt.fa, opt.en)}
                </option>
              ))}
            </select>

            <input
              type="datetime-local"
              aria-label={t('از زمان', 'Since')}
              value={sinceFilter}
              onChange={(e) => setSinceFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
            />
            <input
              type="datetime-local"
              aria-label={t('تا زمان', 'Until')}
              value={untilFilter}
              onChange={(e) => setUntilFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
            />
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleResetFilters}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer whitespace-nowrap"
            >
              {t('پاک‌سازی', 'Clear')}
            </button>
            <button
              type="submit"
              className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer whitespace-nowrap"
            >
              {t('اعمال فیلتر', 'Apply Filters')}
            </button>
          </div>
        </div>
      </form>

      {/* Organization Correlation & Root Cause Cluster Summary */}
      {correlationOverview &&
        ((correlationOverview.cascade_clusters?.length ?? 0) > 0 ||
          (correlationOverview.duplicate_clusters?.length ?? 0) > 0 ||
          (correlationOverview.summary?.incidents_with_confirmed_root_cause ?? 0) > 0) && (
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <GitBranch className="w-4 h-4 text-emerald-600 shrink-0" />
                <span className="font-extrabold text-[var(--text-primary)]">
                  {t('خوشه‌های همبستگی و علت ریشه‌ای سازمان', 'Operational Correlation & Root Cause Clusters')}
                </span>
                <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                  {correlationOverview.summary.cascade_cluster_count} {t('آبشار بالادستی', 'cascade(s)')} ·{' '}
                  {correlationOverview.summary.duplicate_cluster_count} {t('تکراری احتمالی', 'duplicate(s)')} ·{' '}
                  {correlationOverview.summary.incidents_with_confirmed_root_cause} {t('ریشه تاییدشده', 'confirmed RCA')}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setClustersExpanded((prev) => !prev)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer whitespace-nowrap"
              >
                <span>{clustersExpanded ? t('جمع‌کردن', 'Collapse') : t('نمایش خوشه‌ها', 'Expand Clusters')}</span>
                {clustersExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
              </button>
            </div>

            {clustersExpanded && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 pt-1">
                {correlationOverview.cascade_clusters.length > 0 && (
                  <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
                    <span className="font-bold text-[var(--text-primary)] block">
                      {t('خوشه‌های اثر آبشاری بالادستی', 'Upstream Cascade Suspected Root Causes')}
                    </span>
                    <ul className="space-y-1.5">
                      {correlationOverview.cascade_clusters.slice(0, 5).map((cl) => (
                        <li
                          key={`${cl.incident_id}:${cl.suspected_root_cause_service_id}`}
                          className="flex flex-wrap items-center justify-between gap-2"
                        >
                          <div className="min-w-0">
                            <Link
                              to={`/org/${orgSlug}/incidents/${cl.incident_id}`}
                              className="font-bold text-emerald-700 dark:text-emerald-300 underline"
                            >
                              {cl.incident_title}
                            </Link>
                            <span className="block font-mono text-[11px] text-[var(--text-muted)]">
                              {cl.incident_service_name} ← {cl.suspected_root_cause_service_name}
                            </span>
                          </div>
                          <span className="font-mono text-[11px] font-bold tabular-nums text-[var(--text-secondary)]">
                            {Math.round(cl.score * 100)}% ({cl.classification === 'confirmed_root_cause' ? 'CONFIRMED' : 'POTENTIAL'})
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {correlationOverview.duplicate_clusters.length > 0 && (
                  <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-amber-500/35 space-y-2">
                    <span className="font-bold text-amber-800 dark:text-amber-200 block">
                      {t('خوشه‌های رخداد تکراری احتمالی', 'Possible Duplicate Incident Pairs')}
                    </span>
                    <ul className="space-y-1.5">
                      {correlationOverview.duplicate_clusters.slice(0, 5).map((dup) => (
                        <li
                          key={`${dup.primary_incident_id}:${dup.duplicate_incident_id}`}
                          className="flex flex-wrap items-center justify-between gap-2"
                        >
                          <div className="min-w-0">
                            <Link
                              to={`/org/${orgSlug}/incidents/${dup.primary_incident_id}`}
                              className="font-bold text-amber-800 dark:text-amber-200 underline"
                            >
                              {dup.primary_incident_title}
                            </Link>
                            <span className="block font-mono text-[11px] text-[var(--text-muted)]">
                              ↔ {dup.duplicate_incident_title} ({dup.service_name})
                            </span>
                          </div>
                          <span className="font-mono text-[11px] font-bold tabular-nums text-amber-700 dark:text-amber-300">
                            {Math.round(dup.score * 100)}%
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

      {/* API Error Banner */}
      {errorMessage && (
        <div
          role="alert"
          className="p-4 rounded-xl border border-rose-500/40 bg-rose-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <p className="font-bold text-rose-700 dark:text-rose-300">
                {errorStatus === 403
                  ? t('دسترسی توسط RBAC سازمان رد شد', 'Access denied by organization RBAC')
                  : errorStatus === 401
                  ? t('احراز هویت یا توکن Bearer نامعتبر است', 'Authentication required (provide session cookie or Bearer token)')
                  : t('خطا در دریافت فهرست رخدادها از سرور', 'Failed to load incidents from backend API')}
              </p>
              <p className="text-[var(--text-secondary)] font-mono text-[11px]">{errorMessage}</p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void fetchIncidents(appliedFilters)}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-bold cursor-pointer whitespace-nowrap"
            >
              {t('تلاش مجدد', 'Retry')}
            </button>
            {onSwitchToDemo && (
              <button
                type="button"
                onClick={onSwitchToDemo}
                className="px-3 py-1.5 rounded-lg bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-bold cursor-pointer whitespace-nowrap"
              >
                {t('حالت دمو', 'Demo Sandbox')}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Loading Skeleton */}
      {loading && (
        <div
          aria-label={t('در حال بارگذاری رخدادها', 'Loading incidents')}
          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] divide-y divide-[var(--border-subtle)]"
        >
          {[1, 2, 3].map((row) => (
            <div key={row} className="p-4 flex items-center justify-between gap-4 animate-pulse">
              <div className="space-y-2 flex-1">
                <div className="h-3.5 w-48 rounded bg-[var(--bg-panel)]" />
                <div className="h-3 w-32 rounded bg-[var(--bg-surface)]" />
              </div>
              <div className="h-3.5 w-24 rounded bg-[var(--bg-panel)]" />
            </div>
          ))}
        </div>
      )}

      {/* Populated DataTable or Empty State */}
      {!loading && !errorMessage && (
        <>
          <DataTable
            rows={incidents}
            columns={columns}
            keyExtractor={(row) => row.id}
            onRowClick={(row) => navigate(`/org/${orgSlug}/incidents/${row.id}`)}
            emptyState={
              <EmptyState
                icon={AlertTriangle}
                title={t('رخدادی یافت نشد', 'No Incidents Found')}
                description={t(
                  'هنوز رخدادی مطابق این فیلترها در سازمان ثبت نشده است. می‌توانید به‌صورت دستی رخداد ثبت کنید یا قوانین هشدار را بررسی نمایید.',
                  'No incidents matched your current filters. Create an incident manually or check correlated alert rules.'
                )}
                action={
                  canCreateIncident ? (
                    <button
                      type="button"
                      onClick={() => setCreateOpen(true)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>{t('ثبت اولین رخداد', 'Create First Incident')}</span>
                    </button>
                  ) : undefined
                }
              />
            }
          />

          {(hasPrev || hasNext) && (
            <div className="flex items-center justify-between text-xs text-[var(--text-secondary)] px-1">
              <span className="font-mono tabular-nums">
                {t(`صفحه ${page}`, `Page ${page}`)}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!hasPrev}
                  onClick={() => handlePageChange(page - 1)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold disabled:opacity-40 cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  <span>{t('قبلی', 'Previous')}</span>
                </button>
                <button
                  type="button"
                  disabled={!hasNext}
                  onClick={() => handlePageChange(page + 1)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold disabled:opacity-40 cursor-pointer"
                >
                  <span>{t('بعدی', 'Next')}</span>
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {/* Create Incident Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t('ثبت رخداد فنی جدید', 'Create Incident')}
        maxWidth="lg"
      >
        <form onSubmit={handleCreateSubmit} className="space-y-3 text-xs">
          {createError && (
            <div role="alert" className="p-3 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-semibold">
              {createError}
            </div>
          )}

          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان رخداد *', 'Incident Title *')}</span>
            <input
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Checkout API elevated 5xx timeout rate"
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('سرویس *', 'Service *')}</span>
              <select
                aria-label={t('سرویس رخداد', 'Incident service')}
                value={newServiceId}
                onChange={(e) => setNewServiceId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('انتخاب سرویس...', 'Select service...')}</option>
                {services.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.slug})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('محیط', 'Environment')}</span>
              <select
                aria-label={t('محیط رخداد', 'Incident environment')}
                value={newEnvironmentId}
                onChange={(e) => setNewEnvironmentId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('سراسر سرویس (بدون محیط مشخص)', 'Service-wide (no specific environment)')}</option>
                {createEnvironments.map((env) => (
                  <option key={env.id} value={env.id}>
                    {env.name} ({env.slug}){env.is_restricted ? ' [Restricted]' : ''}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold">{t('ماژول پایش', 'Monitoring Module')}</span>
              <select
                aria-label={t('ماژول رخداد', 'Incident module')}
                value={newModule}
                onChange={(e) => setNewModule(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {CANONICAL_MODULES.map((m) => (
                  <option key={m.id} value={m.id.toUpperCase()}>
                    {m.shortTitle[lang]}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('شدت فنی', 'Severity')}</span>
              <select
                aria-label={t('شدت رخداد', 'Incident severity')}
                value={newSeverity}
                onChange={(e) => setNewSeverity(e.target.value as IncidentSeverity)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {SEVERITY_OPTIONS.map((sev) => (
                  <option key={sev} value={sev}>
                    {sev}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('اولویت (اختیاری)', 'Priority')}</span>
              <select
                aria-label={t('اولویت رخداد', 'Incident priority')}
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value as IncidentPriority | '')}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              >
                <option value="">{t('خودکار از روی شدت', 'Auto from severity')}</option>
                {PRIORITY_OPTIONS.map((pri) => (
                  <option key={pri} value={pri}>
                    {pri}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold">{t('مسئول اولیه (اختیاری)', 'Initial Assignee (Optional)')}</span>
              <select
                aria-label={t('مسئول اولیه', 'Initial assignee')}
                value={newAssigneeMembershipId}
                onChange={(e) => setNewAssigneeMembershipId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="">{t('تخصیص‌نیافته', 'Unassigned')}</option>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.email}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <label className="space-y-1 block">
            <span className="font-bold">{t('شرح رخداد', 'Description')}</span>
            <textarea
              rows={3}
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              placeholder={t('خلاصه علائم و تاثیر روی سرویس...', 'Summarize impact, scope, and symptoms...')}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={creating}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {creating ? t('در حال ثبت...', 'Creating...') : t('ثبت رخداد', 'Submit Incident')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
