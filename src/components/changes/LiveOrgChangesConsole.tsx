/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  ChevronLeft,
  ChevronRight,
  Clock,
  Edit3,
  ExternalLink,
  GitCommitHorizontal,
  Link2,
  Lock,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Unlink,
  Webhook,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { EmptyState } from '../ui/EmptyState';
import { StatusBadge, type BadgeTone } from '../ui/StatusBadge';
import {
  listOrganizationServices,
  listServiceEnvironments,
  type ApiEnvironmentSummary,
  type ApiServiceSummary,
} from '../../services/otelApiService';
import {
  getAuthorizationMe,
  listIncidents,
  listOrganizationMembers,
  type AuthorizationMeDto,
  type IncidentDto,
  type OrgMemberSummaryDto,
} from '../../services/incidentApiService';
import {
  ASSOCIATION_LEVELS,
  CHANGE_STATUSES,
  CHANGE_TYPES,
  ChangeImpactApiError,
  ENVIRONMENT_TYPES,
  INGESTION_SOURCES,
  analyzeChange,
  associationTone,
  formatUtcTimestamp,
  getAssociationLabel,
  getChange,
  getChangeAnalysis,
  getChangeStatusLabel,
  getChangeTypeLabel,
  getIngestionSourceLabel,
  ingestionSourceTone,
  linkIncidentToChange,
  listChanges,
  safeExternalHttpUrl,
  statusTone,
  unlinkIncidentFromChange,
  type AssociationLevel,
  type ChangeAnalyzePayload,
  type ChangeDetailDto,
  type ChangeImpactAnalysisDto,
  type ChangeIngestionSource,
  type ChangeStatus,
  type ChangeSummaryDto,
  type ChangeTimeRange,
  type ChangeType,
  type EnvironmentTypeOption,
} from '../../services/changeImpactApiService';
import { ChangeDependencyGraph } from './ChangeDependencyGraph';
import { ChangeFormModal } from './ChangeFormModal';
import { ChangeImpactPanel } from './ChangeImpactPanel';

interface LiveOrgChangesConsoleProps {
  orgSlug: string;
  initialChangeId?: string;
  onSwitchToDemo?: () => void;
}

const PAGE_SIZE = 20;

const RANGE_OPTIONS: Array<{ value: ChangeTimeRange; fa: string; en: string }> = [
  { value: '', fa: 'همه زمان‌ها', en: 'All time' },
  { value: '1h', fa: '۱ ساعت اخیر', en: 'Last 1h' },
  { value: '6h', fa: '۶ ساعت اخیر', en: 'Last 6h' },
  { value: '24h', fa: '۲۴ ساعت اخیر', en: 'Last 24h' },
  { value: '7d', fa: '۷ روز اخیر', en: 'Last 7d' },
  { value: '30d', fa: '۳۰ روز اخیر', en: 'Last 30d' },
  { value: '90d', fa: '۹۰ روز اخیر', en: 'Last 90d' },
];

function severityTone(sev: string): BadgeTone {
  switch (sev) {
    case 'critical':
      return 'critical';
    case 'error':
      return 'critical';
    case 'warning':
      return 'warning';
    case 'info':
      return 'info';
    default:
      return 'neutral';
  }
}

export const LiveOrgChangesConsole: React.FC<LiveOrgChangesConsoleProps> = ({
  orgSlug,
  initialChangeId = '',
  onSwitchToDemo,
}) => {
  const navigate = useNavigate();
  const { apiBearerToken } = useAuthSession();
  const { lang, t, pushToast } = useUiPreferences();
  const tRef = useRef(t);
  tRef.current = t;

  const clientOptions = useMemo(
    () => (apiBearerToken.trim() ? { bearerToken: apiBearerToken.trim() } : {}),
    [apiBearerToken]
  );

  // Filters & pagination
  const [search, setSearch] = useState('');
  const [changeType, setChangeType] = useState<ChangeType | ''>('');
  const [status, setStatus] = useState<ChangeStatus | ''>('');
  const [environmentType, setEnvironmentType] = useState<EnvironmentTypeOption>('');
  const [ingestionSource, setIngestionSource] = useState<ChangeIngestionSource | ''>('');
  const [serviceId, setServiceId] = useState('');
  const [environmentId, setEnvironmentId] = useState('');
  const [range, setRange] = useState<ChangeTimeRange>('');
  const [page, setPage] = useState(1);
  const [refreshNonce, setRefreshNonce] = useState(0);

  // Reference metadata
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [filterEnvs, setFilterEnvs] = useState<ApiEnvironmentSummary[]>([]);
  const [members, setMembers] = useState<OrgMemberSummaryDto[]>([]);
  const [orgIncidents, setOrgIncidents] = useState<IncidentDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);

  // Registry state
  const [changes, setChanges] = useState<ChangeSummaryDto[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<{ status: number | null; message: string } | null>(null);

  // Detail state
  const [selectedChangeId, setSelectedChangeId] = useState<string>(initialChangeId);
  const [selectedChange, setSelectedChange] = useState<ChangeDetailDto | null>(null);
  const [activeAnalysis, setActiveAnalysis] = useState<ChangeImpactAnalysisDto | null>(null);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<{ status: number | null; message: string } | null>(null);
  const [mobileShowDetail, setMobileShowDetail] = useState(Boolean(initialChangeId));

  // Action states
  const [formOpen, setFormOpen] = useState(false);
  const [editingChange, setEditingChange] = useState<ChangeDetailDto | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [loadingSnapshot, setLoadingSnapshot] = useState(false);
  const [linkIncidentId, setLinkIncidentId] = useState('');
  const [linkLabel, setLinkLabel] = useState<AssociationLevel>('potentially_related');
  const [linkRationale, setLinkRationale] = useState('');
  const [linking, setLinking] = useState(false);
  const [unlinkingId, setUnlinkingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const listReqRef = useRef(0);
  const detailReqRef = useRef(0);
  const prevOrgRef = useRef(orgSlug);

  // Reset state when switching orgs
  useEffect(() => {
    if (prevOrgRef.current !== orgSlug) {
      prevOrgRef.current = orgSlug;
      setSelectedChangeId(initialChangeId);
      setSelectedChange(null);
      setActiveAnalysis(null);
      setSelectedAnalysisId(null);
      setPage(1);
      setServiceId('');
      setEnvironmentId('');
      setAuthMe(null);
      setServices([]);
      setMembers([]);
      setOrgIncidents([]);
    }
  }, [orgSlug, initialChangeId]);

  useEffect(() => {
    if (initialChangeId) {
      setSelectedChangeId(initialChangeId);
      setMobileShowDetail(true);
    }
  }, [initialChangeId]);

  // Load org reference data (services, authMe, members, incidents)
  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      listOrganizationServices(orgSlug, clientOptions).catch(() => [] as ApiServiceSummary[]),
      getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      listOrganizationMembers(orgSlug, clientOptions).catch(() => [] as OrgMemberSummaryDto[]),
      listIncidents(orgSlug, { page_size: 50 }, clientOptions).catch(() => ({
        count: 0,
        next: null,
        previous: null,
        results: [] as IncidentDto[],
      })),
    ]).then(([svcs, me, mems, incs]) => {
      if (cancelled) return;
      setServices(svcs);
      setAuthMe(me);
      setMembers(mems);
      setOrgIncidents(incs.results);
    });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, clientOptions, refreshNonce]);

  // Load filter environments when service filter changes
  useEffect(() => {
    setEnvironmentId('');
    if (!serviceId) {
      setFilterEnvs([]);
      return;
    }
    let cancelled = false;
    void listServiceEnvironments(orgSlug, serviceId, clientOptions)
      .then((list) => {
        if (!cancelled) setFilterEnvs(list);
      })
      .catch(() => {
        if (!cancelled) setFilterEnvs([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, serviceId, clientOptions]);

  // Load paginated change registry
  useEffect(() => {
    const reqId = ++listReqRef.current;
    setListLoading(true);
    setListError(null);
    void listChanges(
      orgSlug,
      {
        search: search.trim() || undefined,
        change_type: changeType || undefined,
        status: status || undefined,
        environment_type: environmentType || undefined,
        ingestion_source: ingestionSource || undefined,
        service_id: serviceId || undefined,
        environment_id: environmentId || undefined,
        range: range || undefined,
        page,
        page_size: PAGE_SIZE,
      },
      clientOptions
    )
      .then((data) => {
        if (reqId !== listReqRef.current) return;
        setChanges(data.results);
        setTotalCount(data.count);
        setHasNext(Boolean(data.next));
        setHasPrev(Boolean(data.previous));
        setSelectedChangeId((prev) => {
          if (prev) return prev;
          return data.results[0]?.id || '';
        });
      })
      .catch((err) => {
        if (reqId !== listReqRef.current) return;
        if (err instanceof ChangeImpactApiError) {
          setListError({ status: err.status, message: err.message });
        } else {
          setListError({
            status: null,
            message: err instanceof Error ? err.message : tRef.current('خطا در دریافت فهرست تغییرات.', 'Failed to load change events.'),
          });
        }
        setChanges([]);
        setTotalCount(0);
      })
      .finally(() => {
        if (reqId === listReqRef.current) setListLoading(false);
      });
  }, [
    orgSlug,
    search,
    changeType,
    status,
    environmentType,
    ingestionSource,
    serviceId,
    environmentId,
    range,
    page,
    clientOptions,
    refreshNonce,
  ]);

  // Load selected change detail
  const loadDetail = useCallback(
    (changeIdToLoad: string) => {
      if (!changeIdToLoad) {
        setSelectedChange(null);
        setActiveAnalysis(null);
        setSelectedAnalysisId(null);
        setDetailError(null);
        setDetailLoading(false);
        return;
      }
      const reqId = ++detailReqRef.current;
      setDetailLoading(true);
      setDetailError(null);
      setActionError(null);
      void getChange(orgSlug, changeIdToLoad, clientOptions)
        .then((detail) => {
          if (reqId !== detailReqRef.current) return;
          setSelectedChange(detail);
          setActiveAnalysis(detail.latest_analysis);
          setSelectedAnalysisId(detail.latest_analysis?.id || null);
        })
        .catch((err) => {
          if (reqId !== detailReqRef.current) return;
          if (err instanceof ChangeImpactApiError) {
            setDetailError({ status: err.status, message: err.message });
          } else {
            setDetailError({
              status: null,
              message: err instanceof Error ? err.message : tRef.current('خطا در دریافت جزئیات تغییر.', 'Failed to load change detail.'),
            });
          }
          setSelectedChange(null);
          setActiveAnalysis(null);
        })
        .finally(() => {
          if (reqId === detailReqRef.current) setDetailLoading(false);
        });
    },
    [orgSlug, clientOptions]
  );

  useEffect(() => {
    loadDetail(selectedChangeId);
  }, [selectedChangeId, loadDetail, refreshNonce]);

  const canCreate = Boolean(
    authMe && (authMe.is_owner || authMe.effective_permissions.includes('change.create'))
  );

  const handleSelectChange = (id: string) => {
    setSelectedChangeId(id);
    setMobileShowDetail(true);
    navigate(`/org/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(id)}`, {
      replace: false,
    });
  };

  const handleResetFilters = () => {
    setSearch('');
    setChangeType('');
    setStatus('');
    setEnvironmentType('');
    setIngestionSource('');
    setServiceId('');
    setEnvironmentId('');
    setRange('');
    setPage(1);
  };

  const handleRefresh = () => setRefreshNonce((n) => n + 1);

  const handleSavedChange = (saved: ChangeDetailDto, isEdit: boolean) => {
    setSelectedChangeId(saved.id);
    setSelectedChange(saved);
    setActiveAnalysis(saved.latest_analysis);
    setSelectedAnalysisId(saved.latest_analysis?.id || null);
    setMobileShowDetail(true);
    setRefreshNonce((n) => n + 1);
    pushToast(
      isEdit ? t('رویداد تغییر به‌روزرسانی شد.', 'Change event updated.') : t('رویداد تغییر ثبت شد.', 'Change event registered.'),
      'success'
    );
    navigate(`/org/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(saved.id)}`);
  };

  const handleRunAnalysis = async (payload: ChangeAnalyzePayload) => {
    if (!selectedChange) return;
    setAnalyzing(true);
    setActionError(null);
    try {
      const snapshot = await analyzeChange(orgSlug, selectedChange.id, payload, clientOptions);
      setActiveAnalysis(snapshot);
      setSelectedAnalysisId(snapshot.id);
      const refreshed = await getChange(orgSlug, selectedChange.id, clientOptions).catch(() => null);
      if (refreshed) {
        setSelectedChange(refreshed);
        setActiveAnalysis(refreshed.latest_analysis || snapshot);
        setSelectedAnalysisId((refreshed.latest_analysis || snapshot).id);
      }
      setRefreshNonce((n) => n + 1);
      pushToast(t('اسنپ‌شات جدید تحلیل اثر ایجاد شد.', 'New impact analysis snapshot created.'), 'success');
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : t('اجرای تحلیل ناموفق بود.', 'Impact analysis failed.')
      );
    } finally {
      setAnalyzing(false);
    }
  };

  const handleSelectAnalysis = async (analysisId: string) => {
    if (!selectedChange || !analysisId) return;
    if (selectedChange.latest_analysis?.id === analysisId) {
      setActiveAnalysis(selectedChange.latest_analysis);
      setSelectedAnalysisId(analysisId);
      return;
    }
    setLoadingSnapshot(true);
    setActionError(null);
    try {
      const snap = await getChangeAnalysis(orgSlug, selectedChange.id, analysisId, clientOptions);
      setActiveAnalysis(snap);
      setSelectedAnalysisId(snap.id);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : t('بارگذاری اسنپ‌شات ناموفق بود.', 'Failed to load analysis snapshot.')
      );
    } finally {
      setLoadingSnapshot(false);
    }
  };

  const handleLinkIncident = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedChange || !linkIncidentId) return;
    setLinking(true);
    setActionError(null);
    try {
      const createdLink = await linkIncidentToChange(
        orgSlug,
        selectedChange.id,
        {
          incident_id: linkIncidentId,
          relationship_label: linkLabel,
          rationale: linkRationale.trim(),
        },
        clientOptions
      );
      setSelectedChange((prev) =>
        prev
          ? {
              ...prev,
              linked_incidents_count: prev.linked_incidents_count + 1,
              linked_incidents: [createdLink, ...prev.linked_incidents],
            }
          : prev
      );
      setLinkIncidentId('');
      setLinkRationale('');
      setRefreshNonce((n) => n + 1);
      pushToast(t('رخداد به تغییر متصل شد.', 'Incident linked to change.'), 'success');
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : t('اتصال رخداد ناموفق بود.', 'Failed to link incident.')
      );
    } finally {
      setLinking(false);
    }
  };

  const handleUnlinkIncident = async (incidentId: string) => {
    if (!selectedChange) return;
    setUnlinkingId(incidentId);
    setActionError(null);
    try {
      await unlinkIncidentFromChange(orgSlug, selectedChange.id, incidentId, clientOptions);
      setSelectedChange((prev) =>
        prev
          ? {
              ...prev,
              linked_incidents_count: Math.max(0, prev.linked_incidents_count - 1),
              linked_incidents: prev.linked_incidents.filter((l) => l.incident_id !== incidentId),
            }
          : prev
      );
      setRefreshNonce((n) => n + 1);
      pushToast(t('اتصال رخداد حذف شد.', 'Incident unlinked from change.'), 'info');
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : t('حذف اتصال رخداد ناموفق بود.', 'Failed to unlink incident.')
      );
    } finally {
      setUnlinkingId(null);
    }
  };

  const linkedIncidentIds = useMemo(
    () => new Set((selectedChange?.linked_incidents || []).map((l) => l.incident_id)),
    [selectedChange]
  );

  const linkableIncidents = useMemo(
    () => orgIncidents.filter((inc) => !linkedIncidentIds.has(inc.id)),
    [orgIncidents, linkedIncidentIds]
  );

  const unlinkedWindowIncidents = useMemo(
    () => (activeAnalysis?.incidents || []).filter((inc) => !linkedIncidentIds.has(inc.id)),
    [activeAnalysis, linkedIncidentIds]
  );

  const totalPages = Math.max(1, Math.ceil(totalCount / PAGE_SIZE));
  const safeSelectedDeploymentUrl = useMemo(
    () => safeExternalHttpUrl(selectedChange?.deployment_url),
    [selectedChange?.deployment_url]
  );

  // If the primary registry call failed with 401/403/404/500, show the explicit LiveBackendErrorGate
  if (listError) {
    return (
      <LiveBackendErrorGate
        errorStatus={listError.status}
        errorMessage={listError.message}
        onAuthenticated={handleRefresh}
        onRetry={handleRefresh}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-4">
      {/* Toolbar & Filters */}
      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-sm font-extrabold text-[var(--text-primary)]">
              {t('ثبت تغییرات سازمان', 'Change Registry')}
            </h2>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)]">
              {totalCount}
            </span>
            {authMe !== null && !canCreate && (
              <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2.5 py-0.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                <Lock className="w-3 h-3" />
                {t('حالت فقط‌خواندنی (بدون مجوز change.create)', 'Read-Only Viewer')}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={handleResetFilters}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
            >
              {t('پاک‌سازی فیلترها', 'Reset Filters')}
            </button>
            <button
              type="button"
              onClick={handleRefresh}
              aria-label={t('بارگذاری مجدد', 'Refresh')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${listLoading ? 'animate-spin' : ''}`} />
              {t('بروزرسانی', 'Refresh')}
            </button>
            {canCreate && (
              <button
                type="button"
                onClick={() => {
                  setEditingChange(null);
                  setFormOpen(true);
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                {t('ثبت تغییر جدید', 'Register Change')}
              </button>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8 gap-2 text-xs">
          <div className="relative xl:col-span-2">
            <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute top-1/2 -translate-y-1/2 start-2.5 pointer-events-none" />
            <input
              type="search"
              aria-label={t('جستجوی تغییر', 'Search changes')}
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={t(
                'جستجو در عنوان، انتشار، شناسه رویداد یا کمیت...',
                'Search title, release, event ID, or commit...'
              )}
              className="w-full ps-8 pe-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </div>

          <select
            aria-label={t('فیلتر نوع تغییر', 'Filter by change type')}
            value={changeType}
            onChange={(e) => {
              setChangeType(e.target.value as ChangeType | '');
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            <option value="">{t('همه انواع تغییر', 'All types')}</option>
            {CHANGE_TYPES.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {t(opt.fa, opt.en)}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر وضعیت تغییر', 'Filter by status')}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as ChangeStatus | '');
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            <option value="">{t('همه وضعیت‌ها', 'All statuses')}</option>
            {CHANGE_STATUSES.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {t(opt.fa, opt.en)}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر نوع محیط', 'Filter by environment type')}
            value={environmentType}
            onChange={(e) => {
              setEnvironmentType(e.target.value as EnvironmentTypeOption);
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            <option value="">{t('همه انواع محیط', 'All env types')}</option>
            {ENVIRONMENT_TYPES.filter((o) => o.value !== '').map((opt) => (
              <option key={opt.value} value={opt.value}>
                {t(opt.fa, opt.en)}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر منبع ثبت', 'Filter by ingestion source')}
            value={ingestionSource}
            onChange={(e) => {
              setIngestionSource(e.target.value as ChangeIngestionSource | '');
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            <option value="">{t('همه منابع ثبت', 'All sources')}</option>
            {INGESTION_SOURCES.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {t(opt.fa, opt.en)}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر سرویس', 'Filter by service')}
            value={serviceId}
            onChange={(e) => {
              setServiceId(e.target.value);
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            <option value="">{t('همه سرویس‌ها', 'All services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر بازه زمانی', 'Filter by time range')}
            value={range}
            onChange={(e) => {
              setRange(e.target.value as ChangeTimeRange);
              setPage(1);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            {RANGE_OPTIONS.map((opt) => (
              <option key={opt.value || 'all'} value={opt.value}>
                {t(opt.fa, opt.en)}
              </option>
            ))}
          </select>
        </div>

        {serviceId && filterEnvs.length > 0 && (
          <div className="flex items-center gap-2 text-xs">
            <span className="text-[11px] font-bold text-[var(--text-secondary)]">
              {t('محیط سرویس:', 'Environment:')}
            </span>
            <select
              aria-label={t('فیلتر محیط سرویس', 'Filter by service environment')}
              value={environmentId}
              onChange={(e) => {
                setEnvironmentId(e.target.value);
                setPage(1);
              }}
              className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
            >
              <option value="">{t('همه محیط‌ها', 'All environments')}</option>
              {filterEnvs.map((env) => (
                <option key={env.id} value={env.id}>
                  {env.name} ({env.environment_type})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Main 2-Pane Workspace */}
      {listLoading && changes.length === 0 ? (
        <div
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-8 text-center text-xs text-[var(--text-muted)]"
        >
          {t('در حال بارگذاری تغییرات سازمان...', 'Loading change events...')}
        </div>
      ) : changes.length === 0 && !selectedChange ? (
        <EmptyState
          icon={GitCommitHorizontal}
          title={t('هیچ رویداد تغییری یافت نشد', 'No Change Events Found')}
          description={t(
            'با فیلترهای فعلی تغییری ثبت نشده است یا در محدوده دسترسی شما قرار ندارد.',
            'No change events match the active filters within your current RBAC scope.'
          )}
          action={
            canCreate ? (
              <button
                type="button"
                onClick={() => {
                  setEditingChange(null);
                  setFormOpen(true);
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                {t('ثبت اولین تغییر', 'Register First Change')}
              </button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Start column: Registry List */}
          <aside
            aria-label={t('فهرست تغییرات', 'Change events list')}
            className={`xl:col-span-4 space-y-2.5 ${mobileShowDetail ? 'hidden xl:block' : 'block'}`}
          >
            <ul className="space-y-2">
              {changes.map((item) => {
                const isSelected = item.id === selectedChangeId;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => handleSelectChange(item.id)}
                      className={`w-full text-start p-3.5 rounded-xl border transition cursor-pointer space-y-2 ${
                        isSelected
                          ? 'border-emerald-500 bg-emerald-500/5'
                          : 'border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-[var(--border-strong)]'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-extrabold text-[var(--text-primary)] leading-snug">
                          {item.title}
                        </p>
                        <StatusBadge
                          label={getChangeStatusLabel(item.status, t)}
                          tone={statusTone(item.status)}
                        />
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                        <span className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)] font-semibold">
                          {getChangeTypeLabel(item.change_type, t)}
                        </span>
                        <StatusBadge
                          label={getIngestionSourceLabel(
                            item.ingestion_source,
                            t,
                            item.verification_status
                          )}
                          tone={ingestionSourceTone(
                            item.ingestion_source,
                            item.verification_status
                          )}
                        />
                        {item.provider && (
                          <span
                            className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)] font-mono"
                            dir="ltr"
                          >
                            {item.provider}
                          </span>
                        )}
                        {item.environment_type && (
                          <span className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)] font-mono">
                            {item.environment_type}
                          </span>
                        )}
                        {item.release_identifier && (
                          <span className="font-mono text-[var(--text-muted)]" dir="ltr">
                            {item.release_identifier}
                          </span>
                        )}
                        {item.commit_sha && (
                          <span
                            className="px-1.5 py-0.5 rounded bg-[var(--bg-panel)] font-mono text-[var(--text-muted)]"
                            dir="ltr"
                          >
                            {item.commit_sha.slice(0, 7)}
                          </span>
                        )}
                        {item.latest_analysis && (
                          <StatusBadge
                            label={getAssociationLabel(item.latest_analysis.association_level, t)}
                            tone={associationTone(item.latest_analysis.association_level)}
                          />
                        )}
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-[var(--text-muted)]">
                        <span className="truncate">
                          {item.affected_services.map((s) => s.service_slug).join(', ') || '—'}
                          {item.hidden_services_count > 0 &&
                            ` (+${item.hidden_services_count} ${t('پنهان', 'hidden')})`}
                        </span>
                        <span className="font-mono shrink-0" dir="ltr">
                          {formatUtcTimestamp(item.started_at, lang)}
                        </span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs">
                <button
                  type="button"
                  disabled={!hasPrev || page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] font-bold disabled:opacity-40 cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  {t('قبلی', 'Previous')}
                </button>
                <span className="text-[11px] font-mono text-[var(--text-secondary)]">
                  {page} / {totalPages}
                </span>
                <button
                  type="button"
                  disabled={!hasNext}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] font-bold disabled:opacity-40 cursor-pointer"
                >
                  {t('بعدی', 'Next')}
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
          </aside>

          {/* Main column: Detail Inspector */}
          <div className={`xl:col-span-8 space-y-4 ${mobileShowDetail ? 'block' : 'hidden xl:block'}`}>
            <button
              type="button"
              onClick={() => setMobileShowDetail(false)}
              className="xl:hidden inline-flex items-center gap-1.5 text-xs font-bold text-[var(--text-secondary)] cursor-pointer"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              {t('بازگشت به فهرست تغییرات', 'Back to Change Registry')}
            </button>

            {actionError && (
              <div
                role="alert"
                className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/35 text-xs text-rose-700 dark:text-rose-300 font-semibold"
              >
                {actionError}
              </div>
            )}

            {detailLoading ? (
              <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-8 text-center text-xs text-[var(--text-muted)]">
                {t('در حال بارگذاری جزئیات تغییر...', 'Loading change details...')}
              </div>
            ) : detailError ? (
              <LiveBackendErrorGate
                errorStatus={detailError.status}
                errorMessage={detailError.message}
                onAuthenticated={handleRefresh}
                onRetry={() => loadDetail(selectedChangeId)}
              />
            ) : !selectedChange ? (
              <EmptyState
                icon={GitCommitHorizontal}
                title={t('یک تغییر را انتخاب کنید', 'Select a Change Event')}
                description={t(
                  'برای مشاهده مقایسه تله‌متری، گراف وابستگی، اسنپ‌شات‌ها و رخدادهای مرتبط، یک ردیف از فهرست انتخاب کنید.',
                  'Choose an entry from the Change Registry to inspect telemetry comparison, dependency graph, snapshots, and related incidents.'
                )}
              />
            ) : (
              <div className="space-y-4">
                {/* Metadata Header Card */}
                <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                    <div className="space-y-1.5 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge
                          label={getChangeStatusLabel(selectedChange.status, t)}
                          tone={statusTone(selectedChange.status)}
                          dot
                        />
                        <StatusBadge
                          label={getChangeTypeLabel(selectedChange.change_type, t)}
                          tone="info"
                        />
                        <StatusBadge
                          label={getIngestionSourceLabel(
                            selectedChange.ingestion_source,
                            t,
                            selectedChange.verification_status
                          )}
                          tone={ingestionSourceTone(
                            selectedChange.ingestion_source,
                            selectedChange.verification_status
                          )}
                        />
                        {selectedChange.environment_type && (
                          <StatusBadge label={selectedChange.environment_type} tone="neutral" mono />
                        )}
                        {selectedChange.release_identifier && (
                          <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)]" dir="ltr">
                            {selectedChange.release_identifier}
                          </span>
                        )}
                      </div>
                      <h2 className="text-base sm:text-lg font-extrabold text-[var(--text-primary)] leading-snug">
                        {selectedChange.title}
                      </h2>
                      {selectedChange.description && (
                        <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                          {selectedChange.description}
                        </p>
                      )}
                    </div>

                    {selectedChange.capabilities.can_update && (
                      <button
                        type="button"
                        onClick={() => {
                          setEditingChange(selectedChange);
                          setFormOpen(true);
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold shrink-0 cursor-pointer"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                        {t('ویرایش', 'Edit')}
                      </button>
                    )}
                  </div>

                  <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs pt-2 border-t border-[var(--border-subtle)]">
                    <div>
                      <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                        {t('آغازگر', 'Initiator')}
                      </dt>
                      <dd className="font-semibold text-[var(--text-primary)] truncate">
                        {selectedChange.initiator?.email || selectedChange.initiator_label || '—'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                        {t('زمان شروع', 'Started At')}
                      </dt>
                      <dd className="font-mono text-[11px]" dir="ltr">
                        {formatUtcTimestamp(selectedChange.started_at, lang)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                        {t('زمان پایان', 'Completed At')}
                      </dt>
                      <dd className="font-mono text-[11px]" dir="ltr">
                        {formatUtcTimestamp(selectedChange.completed_at, lang)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                        {t('زمان بازگردانی', 'Rolled Back At')}
                      </dt>
                      <dd className="font-mono text-[11px]" dir="ltr">
                        {formatUtcTimestamp(selectedChange.rolled_back_at, lang)}
                      </dd>
                    </div>
                  </dl>

                  {/* Affected Services Chips */}
                  <div className="space-y-1.5">
                    <p className="text-[11px] font-bold text-[var(--text-secondary)]">
                      {t('سرویس‌ها و محیط‌های هدف', 'Affected Services & Environments')}
                    </p>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {selectedChange.affected_services.map((link) => (
                        <span
                          key={link.id}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]"
                        >
                          <span className="font-bold text-[var(--text-primary)]">{link.service_name}</span>
                          <span className="font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                            {link.environment_slug ? `@${link.environment_slug}` : '@all'}
                          </span>
                        </span>
                      ))}
                      {selectedChange.hidden_services_count > 0 && (
                        <span className="px-2.5 py-1 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-800 dark:text-amber-300 font-semibold">
                          +{selectedChange.hidden_services_count} {t('سرویس پنهان (خارج از RBAC)', 'hidden service(s)')}
                        </span>
                      )}
                    </div>
                  </div>
                </section>

                {/* CI/CD Ingestion & Provenance Card */}
                {(selectedChange.ingestion_source === 'webhook' ||
                  Boolean(selectedChange.provider) ||
                  Boolean(selectedChange.external_event_id) ||
                  Boolean(selectedChange.commit_sha) ||
                  Boolean(safeSelectedDeploymentUrl)) && (
                  <section
                    aria-label={t('منبع و اصالت رویداد CI/CD', 'Ingestion & Provenance')}
                    className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-extrabold text-[var(--text-primary)]">
                        <Webhook className="w-4 h-4 text-emerald-600 shrink-0" />
                        <h3>{t('منبع و اصالت رویداد CI/CD', 'Ingestion & Provenance')}</h3>
                      </div>
                      <StatusBadge
                        label={getIngestionSourceLabel(
                          selectedChange.ingestion_source,
                          t,
                          selectedChange.verification_status
                        )}
                        tone={ingestionSourceTone(
                          selectedChange.ingestion_source,
                          selectedChange.verification_status
                        )}
                        dot
                      />
                    </div>

                    <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 pt-2 border-t border-[var(--border-subtle)]">
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('ارائه‌دهنده / منبع', 'Provider')}
                        </dt>
                        <dd className="font-mono text-[11px] text-[var(--text-primary)] break-all" dir="ltr">
                          {selectedChange.provider || '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('شناسه رویداد / استقرار', 'External Event ID')}
                        </dt>
                        <dd className="font-mono text-[11px] text-[var(--text-primary)] break-all" dir="ltr">
                          {selectedChange.external_event_id || '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('شناسه کمیت / نسخه', 'Commit / Revision')}
                        </dt>
                        <dd className="font-mono text-[11px] text-[var(--text-primary)] break-all" dir="ltr">
                          {selectedChange.commit_sha || '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('وضعیت استقرار', 'Deployment Status')}
                        </dt>
                        <dd className="font-semibold text-[var(--text-primary)]">
                          {getChangeStatusLabel(selectedChange.status, t)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('زمان رویداد', 'Event Timestamp')}
                        </dt>
                        <dd className="font-mono text-[11px]" dir="ltr">
                          {formatUtcTimestamp(selectedChange.event_timestamp, lang)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] font-bold uppercase text-[var(--text-muted)]">
                          {t('زمان دریافت (Ingested)', 'Ingested At')}
                        </dt>
                        <dd className="font-mono text-[11px]" dir="ltr">
                          {formatUtcTimestamp(selectedChange.ingested_at, lang)}
                        </dd>
                      </div>
                    </dl>

                    {safeSelectedDeploymentUrl && (
                      <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center gap-2 min-w-0">
                        <span className="text-[10px] font-bold uppercase text-[var(--text-muted)] shrink-0">
                          {t('پیوند استقرار', 'Deployment URL')}
                        </span>
                        <a
                          href={safeSelectedDeploymentUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          dir="ltr"
                          className="inline-flex items-center gap-1 font-mono text-[11px] text-emerald-700 dark:text-emerald-300 hover:underline truncate"
                        >
                          <span className="truncate">{safeSelectedDeploymentUrl}</span>
                          <ExternalLink className="w-3 h-3 shrink-0" />
                        </a>
                      </div>
                    )}
                  </section>
                )}

                {/* Rollback Info Card */}
                {(selectedChange.rollback_plan ||
                  selectedChange.rollback_reference ||
                  selectedChange.rolled_back_at) && (
                  <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 space-y-2 text-xs">
                    <div className="flex items-center gap-2 font-extrabold text-[var(--text-primary)]">
                      <RotateCcw className="w-4 h-4 text-amber-600 shrink-0" />
                      <h3>{t('اطلاعات بازگردانی (Rollback)', 'Rollback Information')}</h3>
                      {selectedChange.rollback_reference && (
                        <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)]" dir="ltr">
                          {selectedChange.rollback_reference}
                        </span>
                      )}
                    </div>
                    {selectedChange.rollback_plan && (
                      <p className="text-[var(--text-secondary)] leading-relaxed">
                        {selectedChange.rollback_plan}
                      </p>
                    )}
                  </section>
                )}

                {/* Impact Analysis Panel */}
                <ChangeImpactPanel
                  analysis={activeAnalysis}
                  analysisHistory={selectedChange.analysis_history}
                  selectedAnalysisId={selectedAnalysisId}
                  canAnalyze={selectedChange.capabilities.can_analyze}
                  analyzing={analyzing}
                  loadingSnapshot={loadingSnapshot}
                  onRunAnalysis={handleRunAnalysis}
                  onSelectAnalysis={handleSelectAnalysis}
                />

                {/* Dependency Graph */}
                {activeAnalysis && (
                  <ChangeDependencyGraph
                    directServices={activeAnalysis.direct_services}
                    dependentServices={activeAnalysis.dependent_services}
                    upstreamServices={activeAnalysis.upstream_services}
                    edges={activeAnalysis.dependency_edges}
                  />
                )}

                {/* Related Alerts */}
                {activeAnalysis && (
                  <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Bell className="w-4 h-4 text-emerald-600 shrink-0" />
                        <h3 className="text-sm font-extrabold">
                          {t('هشدارهای بازه پساتغییر', 'Related Alerts in Post-Change Window')}
                        </h3>
                      </div>
                      <span className="text-[11px] font-mono text-[var(--text-muted)]">
                        {activeAnalysis.alerts.length}
                      </span>
                    </div>
                    {activeAnalysis.alerts.length === 0 ? (
                      <p className="text-xs text-[var(--text-muted)]">
                        {t('هشداری در بازه ارزیابی یافت نشد.', 'No alerts detected in the evaluated window.')}
                      </p>
                    ) : (
                      <ul className="space-y-2 text-xs">
                        {activeAnalysis.alerts.map((alert) => (
                          <li
                            key={alert.id}
                            className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2"
                          >
                            <div className="space-y-0.5 min-w-0">
                              <p className="font-bold text-[var(--text-primary)]">{alert.title}</p>
                              <p className="text-[11px] font-mono text-[var(--text-muted)]" dir="ltr">
                                {alert.service_slug}
                                {alert.environment_slug ? ` @${alert.environment_slug}` : ''} · ×{alert.occurrence_count}
                              </p>
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <StatusBadge label={alert.severity} tone={severityTone(alert.severity)} mono />
                              <StatusBadge
                                label={alert.impact_scope === 'direct' ? t('مستقیم', 'Direct') : t('وابسته', 'Dependent')}
                                tone={alert.impact_scope === 'direct' ? 'info' : 'neutral'}
                              />
                              <span className="text-[10px] font-mono text-[var(--text-muted)]" dir="ltr">
                                {formatUtcTimestamp(alert.detected_at, lang)}
                              </span>
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                )}

                {/* Linked & Window-Detected Incidents */}
                <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-4">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 text-emerald-600 shrink-0" />
                      <h3 className="text-sm font-extrabold">
                        {t('رخدادهای مرتبط و متصل‌شده', 'Linked & Window-Detected Incidents')}
                      </h3>
                    </div>
                    <span className="text-[11px] font-mono text-[var(--text-muted)]">
                      {selectedChange.linked_incidents.length}
                    </span>
                  </div>

                  {/* Link Incident Form */}
                  {selectedChange.capabilities.can_link_incident && (
                    <form
                      onSubmit={handleLinkIncident}
                      className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] grid grid-cols-1 md:grid-cols-12 gap-2 text-xs items-end"
                    >
                      <label className="md:col-span-4 space-y-1">
                        <span className="block text-[11px] font-bold">
                          {t('انتخاب رخداد', 'Select Incident')}
                        </span>
                        <select
                          aria-label={t('انتخاب رخداد برای اتصال', 'Select incident to link')}
                          value={linkIncidentId}
                          onChange={(e) => setLinkIncidentId(e.target.value)}
                          className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                        >
                          <option value="">{t('انتخاب کنید...', 'Choose incident...')}</option>
                          {linkableIncidents.map((inc) => (
                            <option key={inc.id} value={inc.id}>
                              [{inc.priority || inc.severity}] {inc.title} ({inc.service_slug})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="md:col-span-3 space-y-1">
                        <span className="block text-[11px] font-bold">
                          {t('سطح ارتباط', 'Relationship Label')}
                        </span>
                        <select
                          aria-label={t('سطح ارتباط رخداد', 'Incident relationship label')}
                          value={linkLabel}
                          onChange={(e) => setLinkLabel(e.target.value as AssociationLevel)}
                          className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                        >
                          {ASSOCIATION_LEVELS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {t(opt.fa, opt.en)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="md:col-span-3 space-y-1">
                        <span className="block text-[11px] font-bold">
                          {t('توضیح (اختیاری)', 'Rationale')}
                        </span>
                        <input
                          type="text"
                          value={linkRationale}
                          onChange={(e) => setLinkRationale(e.target.value)}
                          placeholder={t('شواهد یا یادداشت...', 'Evidence note...')}
                          className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                        />
                      </label>
                      <div className="md:col-span-2">
                        <button
                          type="submit"
                          disabled={!linkIncidentId || linking}
                          className="w-full inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                        >
                          <Link2 className="w-3.5 h-3.5" />
                          {linking ? t('در حال اتصال...', 'Linking...') : t('اتصال رخداد', 'Link Incident')}
                        </button>
                      </div>
                    </form>
                  )}

                  {selectedChange.linked_incidents.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">
                      {t('هنوز رخدادی به صورت دستی به این تغییر متصل نشده است.', 'No incidents are explicitly linked to this change.')}
                    </p>
                  ) : (
                    <ul className="space-y-2 text-xs">
                      {selectedChange.linked_incidents.map((link) => (
                        <li
                          key={link.id}
                          className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-start justify-between gap-2"
                        >
                          <div className="space-y-1 min-w-0">
                            <Link
                              to={`/org/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(link.incident_id)}`}
                              className="font-bold text-[var(--text-primary)] hover:text-emerald-600 transition"
                            >
                              {link.incident_title}
                            </Link>
                            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                              <StatusBadge label={link.incident_priority} tone={severityTone(link.incident_severity)} mono />
                              <StatusBadge label={link.incident_status} tone="neutral" mono />
                              <StatusBadge
                                label={getAssociationLabel(link.relationship_label, t)}
                                tone={associationTone(link.relationship_label)}
                              />
                              <span className="font-mono text-[var(--text-muted)]" dir="ltr">
                                {link.service_slug}
                              </span>
                            </div>
                            {link.rationale && (
                              <p className="text-[11px] text-[var(--text-secondary)]">{link.rationale}</p>
                            )}
                          </div>
                          {selectedChange.capabilities.can_link_incident && (
                            <button
                              type="button"
                              disabled={unlinkingId === link.incident_id}
                              onClick={() => handleUnlinkIncident(link.incident_id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-500/35 text-rose-700 dark:text-rose-300 text-[11px] font-bold cursor-pointer disabled:opacity-50"
                            >
                              <Unlink className="w-3 h-3" />
                              {t('حذف اتصال', 'Unlink')}
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}

                  {unlinkedWindowIncidents.length > 0 && (
                    <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
                      <p className="text-[11px] font-bold text-[var(--text-secondary)]">
                        {t('رخدادهای هم‌پوشان در بازه زمانی (متصل‌نشده)', 'Window-Detected Incidents (Not Explicitly Linked)')}
                      </p>
                      <ul className="space-y-1.5 text-xs">
                        {unlinkedWindowIncidents.map((inc) => (
                          <li
                            key={inc.id}
                            className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2"
                          >
                            <Link
                              to={`/org/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(inc.id)}`}
                              className="font-semibold text-[var(--text-primary)] hover:text-emerald-600"
                            >
                              {inc.title}
                            </Link>
                            <div className="flex items-center gap-1.5">
                              <StatusBadge label={inc.priority} tone={severityTone(inc.severity)} mono />
                              <span className="font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                                {inc.service_slug} · {formatUtcTimestamp(inc.first_detected_at, lang)}
                              </span>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>

                {/* Chronological Timeline */}
                {activeAnalysis && (
                  <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-3">
                    <div className="flex items-center gap-2">
                      <Clock className="w-4 h-4 text-emerald-600 shrink-0" />
                      <h3 className="text-sm font-extrabold">
                        {t('خط زمانی رویدادها', 'Chronological Event Timeline')}
                      </h3>
                    </div>
                    {activeAnalysis.timeline.length === 0 ? (
                      <p className="text-xs text-[var(--text-muted)]">
                        {t('رویدادی در خط زمانی ثبت نشده است.', 'No timeline entries available.')}
                      </p>
                    ) : (
                      <ol className="space-y-2 border-s-2 border-[var(--border-subtle)] ps-4 ms-1.5">
                        {activeAnalysis.timeline.map((entry, idx) => (
                          <li key={`${entry.kind}-${entry.entity_id}-${idx}`} className="relative text-xs">
                            <span
                              aria-hidden="true"
                              className={`w-2.5 h-2.5 rounded-full absolute -start-[21px] top-1.5 ${
                                entry.kind === 'incident' || entry.kind === 'slo_regression'
                                  ? 'bg-rose-500'
                                  : entry.kind === 'alert' || entry.kind === 'change_rolled_back'
                                  ? 'bg-amber-500'
                                  : entry.kind === 'concurrent_change'
                                  ? 'bg-violet-500'
                                  : 'bg-emerald-500'
                              }`}
                            />
                            <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-start justify-between gap-2">
                              <div className="space-y-0.5 min-w-0">
                                <p className="font-bold text-[var(--text-primary)]">{entry.title}</p>
                                {entry.detail && (
                                  <p className="text-[11px] font-mono text-[var(--text-secondary)]">
                                    {entry.detail}
                                  </p>
                                )}
                              </div>
                              <span className="text-[10px] font-mono text-[var(--text-muted)] shrink-0" dir="ltr">
                                {formatUtcTimestamp(entry.timestamp, lang)}
                              </span>
                            </div>
                          </li>
                        ))}
                      </ol>
                    )}
                  </section>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      <ChangeFormModal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        orgSlug={orgSlug}
        clientOptions={clientOptions}
        services={services}
        members={members}
        initialChange={editingChange}
        onSaved={handleSavedChange}
      />
    </div>
  );
};
