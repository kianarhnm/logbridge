/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Archive,
  Download,
  Edit3,
  Play,
  Plus,
  RefreshCw,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { AuthorizationMeDto, getAuthorizationMe } from '../../services/incidentApiService';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  listOrganizationServices,
  listServiceEnvironments,
} from '../../services/otelApiService';
import {
  archiveSlo,
  bulkEvaluateSlos,
  createSlo,
  downloadSloExport,
  evaluateSlo,
  getSloDetail,
  getSloIntelligenceOverview,
  getSloTelemetryCapabilities,
  listSlos,
  SloApiError,
  SloBundleDto,
  SloDailySeriesPointDto,
  SloDataStatus,
  SloIntelligenceOverviewDto,
  SloTelemetryCapabilitiesDto,
  SloType,
  updateSlo,
} from '../../services/sloApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { EmptyState } from '../ui/EmptyState';
import {
  formatBurnVelocityLabel,
  formatHoursToExhaustion,
  formatRiskTierLabel,
  SloIntelligenceSection,
} from './SloIntelligenceSection';

interface LiveOrgSlosPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

function triggerFileDownload(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function formatStatusLabel(status: SloDataStatus | undefined, t: (fa: string, en: string) => string): {
  label: string;
  toneClass: string;
} {
  switch (status) {
    case 'healthy':
      return {
        label: t('سالم', 'Healthy'),
        toneClass: 'text-emerald-700 dark:text-emerald-300',
      };
    case 'warning':
      return {
        label: t('هشدار بودجه', 'Budget Warning'),
        toneClass: 'text-amber-700 dark:text-amber-300',
      };
    case 'breaching':
      return {
        label: t('نقض هدف / نرخ سوخت بالا', 'Breaching'),
        toneClass: 'text-rose-700 dark:text-rose-300',
      };
    case 'exhausted':
      return {
        label: t('بودجه خطا تمام شد', 'Budget Exhausted'),
        toneClass: 'text-rose-700 dark:text-rose-300',
      };
    case 'insufficient_telemetry':
      return {
        label: t('نمونه ناکافی', 'Insufficient Telemetry'),
        toneClass: 'text-amber-700 dark:text-amber-300',
      };
    case 'unsupported_telemetry':
      return {
        label: t('تله‌متری ناسازگار', 'Unsupported Telemetry'),
        toneClass: 'text-rose-700 dark:text-rose-300',
      };
    case 'no_data':
    default:
      return {
        label: t('بدون داده', 'No Data'),
        toneClass: 'text-[var(--text-secondary)]',
      };
  }
}

function formatSliTypeLabel(sliType: SloType, t: (fa: string, en: string) => string): string {
  switch (sliType) {
    case 'availability':
      return t('دسترس‌پذیری', 'Availability');
    case 'error_rate':
      return t('نرخ خطا', 'Error Rate');
    case 'latency':
      return t('تاخیر', 'Latency');
  }
}

function DailyTrendSvgChart({
  series,
  targetPct,
  sliType,
}: {
  series: SloDailySeriesPointDto[];
  targetPct: number;
  sliType: SloType;
}) {
  const populated = series.filter((pt) => pt.sli_value !== null);
  const width = 560;
  const height = 140;
  const padX = 12;
  const padY = 14;
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;

  if (series.length === 0) {
    return null;
  }

  const maxConsumed = Math.max(
    100,
    ...populated.map((p) => p.consumed_error_budget_pct ?? 0)
  );

  const barW = Math.max(4, Math.floor(plotW / Math.max(series.length, 1)) - 2);

  return (
    <div className="space-y-2">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-36 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        role="img"
        aria-label="Daily SLO Error Budget Consumption Chart"
      >
        <line
          x1={padX}
          y1={padY + plotH * (1 - 100 / maxConsumed)}
          x2={width - padX}
          y2={padY + plotH * (1 - 100 / maxConsumed)}
          stroke="currentColor"
          strokeOpacity="0.28"
          strokeDasharray="4 4"
        />
        {series.map((pt, idx) => {
          const x = padX + (idx / Math.max(series.length, 1)) * plotW;
          const consumed = pt.consumed_error_budget_pct;
          if (consumed === null) {
            return (
              <rect
                key={pt.date}
                x={x}
                y={padY + plotH - 3}
                width={barW}
                height={3}
                rx={1}
                fill="currentColor"
                fillOpacity="0.15"
              />
            );
          }
          const clamped = Math.max(0, Math.min(maxConsumed, consumed));
          const barH = Math.max(4, (clamped / maxConsumed) * plotH);
          const y = padY + plotH - barH;
          const fill =
            consumed >= 100
              ? '#e11d48'
              : consumed >= 75
              ? '#d97706'
              : '#10b981';
          return (
            <rect
              key={pt.date}
              x={x}
              y={y}
              width={barW}
              height={barH}
              rx={2}
              fill={fill}
            >
              <title>
                {`${pt.date}: SLI=${pt.sli_value}% (${sliType === 'error_rate' ? `<= ${targetPct}%` : `>= ${targetPct}%`}), Budget Consumed=${consumed}%`}
              </title>
            </rect>
          );
        })}
      </svg>
      <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
        <span>{series[0]?.date}</span>
        <span>
          100% Daily Budget Line · {populated.length}/{series.length} days with telemetry
        </span>
        <span>{series[series.length - 1]?.date}</span>
      </div>
    </div>
  );
}

export const LiveOrgSlosPanel: React.FC<LiveOrgSlosPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [bundles, setBundles] = useState<SloBundleDto[]>([]);
  const [intelligenceOverview, setIntelligenceOverview] =
    useState<SloIntelligenceOverviewDto | null>(null);
  const [activeTab, setActiveTab] = useState<'objectives' | 'intelligence'>('objectives');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<SloBundleDto | null>(null);

  const [filterServiceId, setFilterServiceId] = useState<string>('');
  const [filterSliType, setFilterSliType] = useState<SloType | ''>('');
  const [filterRiskGroup, setFilterRiskGroup] = useState<'' | 'at_risk' | 'unverified' | 'healthy'>('');
  const [includeArchived, setIncludeArchived] = useState<boolean>(false);

  const [loading, setLoading] = useState<boolean>(true);
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Create / Edit Form state
  const [formOpen, setFormOpen] = useState<'create' | 'edit' | null>(null);
  const [formServiceId, setFormServiceId] = useState<string>('');
  const [formEnvironmentId, setFormEnvironmentId] = useState<string>('');
  const [formEnvs, setFormEnvs] = useState<ApiEnvironmentSummary[]>([]);
  const [formCapabilities, setFormCapabilities] = useState<SloTelemetryCapabilitiesDto | null>(null);
  const [formName, setFormName] = useState<string>('');
  const [formDescription, setFormDescription] = useState<string>('');
  const [formSliType, setFormSliType] = useState<SloType>('availability');
  const [formTargetPct, setFormTargetPct] = useState<string>('99.9');
  const [formWindowDays, setFormWindowDays] = useState<7 | 30 | 90>(30);
  const [formTelemetrySource, setFormTelemetrySource] = useState<'auto' | 'metrics' | 'logs'>('auto');
  const [formTotalMetric, setFormTotalMetric] = useState<string>('');
  const [formGoodMetric, setFormGoodMetric] = useState<string>('');
  const [formBadMetric, setFormBadMetric] = useState<string>('');
  const [formLatencyMetric, setFormLatencyMetric] = useState<string>('');
  const [formLatencyThresholdMs, setFormLatencyThresholdMs] = useState<string>('250');
  const [formLatencyAttribute, setFormLatencyAttribute] = useState<string>('duration_ms');
  const [formEventType, setFormEventType] = useState<string>('');
  const [formMinEvents, setFormMinEvents] = useState<string>('20');
  const [formBurnRateThreshold, setFormBurnRateThreshold] = useState<string>('2.0');
  const [formBurnWindowSeconds, setFormBurnWindowSeconds] = useState<string>('3600');
  const [formAlertSeverity, setFormAlertSeverity] = useState<'warning' | 'error' | 'critical'>('error');
  const [formAlertingEnabled, setFormAlertingEnabled] = useState<boolean>(true);
  const [formAutoIncident, setFormAutoIncident] = useState<boolean>(true);

  const [archiveConfirmId, setArchiveConfirmId] = useState<string | null>(null);

  const hasPerm = useCallback(
    (code: string) => {
      if (!authMe) return false;
      if (authMe.is_owner) return true;
      return (
        Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes(code)
      );
    },
    [authMe]
  );

  const canCreate = hasPerm('slo.create');
  const canUpdate = hasPerm('slo.update');
  const canArchive = hasPerm('slo.archive');

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const listFilters = {
        service_id: filterServiceId || undefined,
        sli_type: filterSliType || undefined,
        include_archived: includeArchived,
      };
      const [sloList, intelRes, svcRes, meRes] = await Promise.all([
        listSlos(orgSlug, listFilters, clientOptions),
        getSloIntelligenceOverview(orgSlug, listFilters, clientOptions).catch(() => null),
        listOrganizationServices(orgSlug, clientOptions).catch(() => [] as ApiServiceSummary[]),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      ]);
      setBundles(sloList);
      setIntelligenceOverview(intelRes);
      setServices(svcRes);
      setAuthMe(meRes);

      if (sloList.length > 0) {
        const nextId =
          selectedId && sloList.some((b) => b.slo.id === selectedId)
            ? selectedId
            : sloList[0].slo.id;
        setSelectedId(nextId);
        const detail = await getSloDetail(orgSlug, nextId, clientOptions).catch(
          () => sloList.find((b) => b.slo.id === nextId) || null
        );
        setSelectedDetail(detail);
      } else {
        setSelectedId(null);
        setSelectedDetail(null);
      }
    } catch (err) {
      setBundles([]);
      setIntelligenceOverview(null);
      setSelectedDetail(null);
      if (err instanceof SloApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, filterServiceId, filterSliType, includeArchived, clientOptions, selectedId]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleSelectSlo = async (sloId: string) => {
    setSelectedId(sloId);
    try {
      const detail = await getSloDetail(orgSlug, sloId, clientOptions);
      setSelectedDetail(detail);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to load SLO detail.', 'error');
    }
  };

  useEffect(() => {
    if (!formOpen || !formServiceId) {
      setFormEnvs([]);
      setFormCapabilities(null);
      return;
    }
    let cancelled = false;
    void (async () => {
      const [envsRes, capsRes] = await Promise.allSettled([
        listServiceEnvironments(orgSlug, formServiceId, clientOptions),
        getSloTelemetryCapabilities(
          orgSlug,
          formServiceId,
          formEnvironmentId || undefined,
          clientOptions
        ),
      ]);
      if (cancelled) return;
      if (envsRes.status === 'fulfilled') setFormEnvs(envsRes.value);
      if (capsRes.status === 'fulfilled') setFormCapabilities(capsRes.value);
    })();
    return () => {
      cancelled = true;
    };
  }, [orgSlug, formOpen, formServiceId, formEnvironmentId, clientOptions]);

  const openCreateForm = () => {
    const activeSvcs = services.filter((s) => s.lifecycle_status !== 'archived');
    setFormServiceId(activeSvcs[0]?.id || services[0]?.id || '');
    setFormEnvironmentId('');
    setFormName('');
    setFormDescription('');
    setFormSliType('availability');
    setFormTargetPct('99.9');
    setFormWindowDays(30);
    setFormTelemetrySource('auto');
    setFormTotalMetric('');
    setFormGoodMetric('');
    setFormBadMetric('');
    setFormLatencyMetric('');
    setFormLatencyThresholdMs('250');
    setFormLatencyAttribute('duration_ms');
    setFormEventType('');
    setFormMinEvents('20');
    setFormBurnRateThreshold('2.0');
    setFormBurnWindowSeconds('3600');
    setFormAlertSeverity('error');
    setFormAlertingEnabled(true);
    setFormAutoIncident(true);
    setFormOpen('create');
  };

  const openEditForm = (bundle: SloBundleDto) => {
    const cfg = bundle.slo.evaluation_config || {};
    setFormServiceId(bundle.slo.service_id);
    setFormEnvironmentId(bundle.slo.environment_id || '');
    setFormName(bundle.slo.name);
    setFormDescription(bundle.slo.description || '');
    setFormSliType(bundle.slo.sli_type);
    setFormTargetPct(String(bundle.slo.target_pct));
    setFormWindowDays(bundle.slo.window_days);
    setFormTelemetrySource(
      (cfg.telemetry_source as 'auto' | 'metrics' | 'logs') || 'auto'
    );
    setFormTotalMetric(String(cfg.total_metric_name || ''));
    setFormGoodMetric(String(cfg.good_metric_name || ''));
    setFormBadMetric(String(cfg.bad_metric_name || ''));
    setFormLatencyMetric(String(cfg.latency_metric_name || ''));
    setFormLatencyThresholdMs(String(cfg.latency_threshold_ms ?? '250'));
    setFormLatencyAttribute(String(cfg.latency_attribute || 'duration_ms'));
    setFormEventType(String(cfg.event_type || ''));
    setFormMinEvents(String(cfg.min_events ?? '20'));
    setFormBurnRateThreshold(String(cfg.burn_rate_threshold ?? '2.0'));
    setFormBurnWindowSeconds(String(cfg.burn_rate_window_seconds ?? '3600'));
    setFormAlertSeverity(
      (cfg.alert_severity as 'warning' | 'error' | 'critical') || 'error'
    );
    setFormAlertingEnabled(cfg.alerting_enabled !== false);
    setFormAutoIncident(cfg.auto_create_incident !== false);
    setFormOpen('edit');
  };

  const buildEvaluationConfig = (): Record<string, unknown> => {
    const cfg: Record<string, unknown> = {
      telemetry_source: formTelemetrySource,
      min_events: Number(formMinEvents) || 20,
      burn_rate_threshold: Number(formBurnRateThreshold) || 2.0,
      burn_rate_window_seconds: Number(formBurnWindowSeconds) || 3600,
      alerting_enabled: formAlertingEnabled,
      alert_severity: formAlertSeverity,
      auto_create_incident: formAutoIncident,
    };
    if (formEventType.trim()) cfg.event_type = formEventType.trim();
    if (formSliType === 'latency') {
      cfg.latency_threshold_ms = Number(formLatencyThresholdMs) || 250;
      if (formTelemetrySource !== 'logs' && formLatencyMetric.trim()) {
        cfg.latency_metric_name = formLatencyMetric.trim();
      }
      if (formTelemetrySource !== 'metrics' && formLatencyAttribute.trim()) {
        cfg.latency_attribute = formLatencyAttribute.trim();
      }
    } else {
      if (formTotalMetric.trim()) cfg.total_metric_name = formTotalMetric.trim();
      if (formGoodMetric.trim()) cfg.good_metric_name = formGoodMetric.trim();
      if (formBadMetric.trim()) cfg.bad_metric_name = formBadMetric.trim();
    }
    return cfg;
  };

  const handleSaveForm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim()) return;
    setBusyAction(true);
    try {
      const targetNum = Number(formTargetPct);
      const evalConfig = buildEvaluationConfig();
      if (formOpen === 'create') {
        const created = await createSlo(
          orgSlug,
          {
            service_id: formServiceId,
            environment_id: formEnvironmentId || null,
            name: formName.trim(),
            description: formDescription.trim(),
            sli_type: formSliType,
            target_pct: targetNum,
            window_days: formWindowDays,
            evaluation_config: evalConfig,
          },
          clientOptions
        );
        setSelectedId(created.slo.id);
        setFormOpen(null);
        pushToast(t('SLO با موفقیت ایجاد و ارزیابی شد.', 'SLO created and evaluated.'), 'success');
      } else if (formOpen === 'edit' && selectedDetail) {
        await updateSlo(
          orgSlug,
          selectedDetail.slo.id,
          {
            name: formName.trim(),
            description: formDescription.trim(),
            target_pct: targetNum,
            window_days: formWindowDays,
            evaluation_config: evalConfig,
          },
          clientOptions
        );
        setFormOpen(null);
        pushToast(t('تنظیمات SLO به‌روزرسانی شد.', 'SLO updated and re-evaluated.'), 'success');
      }
      await fetchAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to save SLO.', 'error');
    } finally {
      setBusyAction(false);
    }
  };

  const handleEvaluate = async (sloId: string) => {
    setBusyAction(true);
    try {
      const updated = await evaluateSlo(orgSlug, sloId, clientOptions);
      setSelectedDetail(updated);
      await fetchAll();
      pushToast(t('ارزیابی SLO انجام شد.', 'SLO evaluation completed.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to evaluate SLO.', 'error');
    } finally {
      setBusyAction(false);
    }
  };

  const handleBulkEvaluate = async (staleOnly = false) => {
    setBusyAction(true);
    try {
      const outcome = await bulkEvaluateSlos(
        orgSlug,
        { service_id: filterServiceId || null, stale_only: staleOnly },
        clientOptions
      );
      await fetchAll();
      pushToast(
        t(
          `${outcome.evaluated_count} هدف SLO با موفقیت ارزیابی شد (${outcome.skipped_count} مورد رد شد).`,
          `Evaluated ${outcome.evaluated_count} SLO(s) (${outcome.skipped_count} skipped).`
        ),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Bulk SLO evaluation failed.', 'error');
    } finally {
      setBusyAction(false);
    }
  };

  const handleArchive = async (sloId: string) => {
    setBusyAction(true);
    try {
      await archiveSlo(orgSlug, sloId, clientOptions);
      setArchiveConfirmId(null);
      await fetchAll();
      pushToast(t('SLO بایگانی شد.', 'SLO archived.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to archive SLO.', 'error');
    } finally {
      setBusyAction(false);
    }
  };

  const handleExport = async (sloId: string, format: 'csv' | 'json') => {
    setBusyAction(true);
    try {
      const file = await downloadSloExport(orgSlug, sloId, format, clientOptions);
      triggerFileDownload(file.filename, file.content, file.mimeType);
      pushToast(
        t(`گزارش ${format.toUpperCase()} آماده دانلود شد.`, `Downloaded SLO ${format.toUpperCase()} report.`),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Export failed.', 'error');
    } finally {
      setBusyAction(false);
    }
  };

  const filteredBundles = useMemo(() => {
    if (!filterRiskGroup) return bundles;
    return bundles.filter((b) => {
      const ds = b.latest_evaluation?.data_status || 'no_data';
      const tier = b.intelligence?.risk_tier;
      if (filterRiskGroup === 'at_risk') {
        return (
          tier === 'critical' ||
          tier === 'high' ||
          tier === 'elevated' ||
          tier === 'watch' ||
          ds === 'breaching' ||
          ds === 'exhausted' ||
          ds === 'warning'
        );
      }
      if (filterRiskGroup === 'unverified') {
        return (
          tier === 'unverified' ||
          ds === 'no_data' ||
          ds === 'insufficient_telemetry' ||
          ds === 'unsupported_telemetry'
        );
      }
      if (filterRiskGroup === 'healthy') {
        return tier ? tier === 'healthy' : ds === 'healthy';
      }
      return true;
    });
  }, [bundles, filterRiskGroup]);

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

  const activeBundles = bundles.filter((b) => b.slo.status === 'active');
  const meetingTargetCount =
    intelligenceOverview?.summary.meeting_objective_count ??
    activeBundles.filter(
      (b) => b.latest_evaluation?.data_status === 'healthy' || b.latest_evaluation?.data_status === 'warning'
    ).length;
  const breachingCount =
    intelligenceOverview !== null
      ? (intelligenceOverview.summary.status_counts.breaching ?? 0) +
        (intelligenceOverview.summary.status_counts.exhausted ?? 0)
      : activeBundles.filter(
          (b) =>
            b.latest_evaluation?.data_status === 'breaching' ||
            b.latest_evaluation?.data_status === 'exhausted'
        ).length;
  const missingDataCount =
    intelligenceOverview?.summary.unverified_count ??
    activeBundles.filter((b) =>
      ['no_data', 'insufficient_telemetry', 'unsupported_telemetry'].includes(
        b.latest_evaluation?.data_status || 'no_data'
      )
    ).length;

  const currentEval = selectedDetail?.latest_evaluation || null;
  const currentIntel = selectedDetail?.intelligence || null;
  const currentStatusMeta = formatStatusLabel(currentEval?.data_status, t);

  const summary = intelligenceOverview?.summary;
  const attainmentText =
    summary && summary.reliability_attainment_pct !== null
      ? `${summary.reliability_attainment_pct.toFixed(1)}%`
      : activeBundles.length > 0 && meetingTargetCount + breachingCount > 0
      ? `${((meetingTargetCount / (meetingTargetCount + breachingCount)) * 100).toFixed(1)}%`
      : '—';

  return (
    <div className="space-y-6">
      {/* KPI Reliability Intelligence Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <span className="text-xs text-[var(--text-secondary)]">
            {t('نرخ تحقق قابلیت اطمینان', 'Reliability Attainment')}
          </span>
          <p className="text-2xl font-mono font-bold tabular-nums">{attainmentText}</p>
          <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {meetingTargetCount} {t('در هدف', 'passing')} · {activeBundles.length}{' '}
            {t('SLO فعال', 'active')}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <span className="text-xs text-[var(--text-secondary)]">
            {t('نقض یا اتمام بودجه', 'Breaching / Exhausted')}
          </span>
          <p className="text-2xl font-mono font-bold text-rose-600 tabular-nums">
            {breachingCount}
          </p>
          <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {summary?.highest_burn_rate !== null && summary?.highest_burn_rate !== undefined
              ? `${t('بیشترین سوخت:', 'Max Burn:')} ${summary.highest_burn_rate.toFixed(2)}x`
              : `${summary?.linked_open_incidents_count ?? 0} ${t('رخداد مرتبط', 'incidents')}`}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <span className="text-xs text-[var(--text-secondary)]">
            {t('میانگین بودجه مصرفی', 'Avg Budget Consumed')}
          </span>
          <p className="text-2xl font-mono font-bold tabular-nums">
            {summary && summary.average_consumed_budget_pct !== null
              ? `${summary.average_consumed_budget_pct.toFixed(1)}%`
              : '—'}
          </p>
          <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {summary && summary.average_availability_sli_pct !== null
              ? `Avg Avail ${summary.average_availability_sli_pct.toFixed(3)}%`
              : `${t('در محدوده هدف:', 'Within Target:')} ${meetingTargetCount}`}
          </p>
        </div>

        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <span className="text-xs text-[var(--text-secondary)]">
            {t('داده ناکافی / منقضی', 'Unverified / Stale')}
          </span>
          <p className="text-2xl font-mono font-bold text-amber-600 tabular-nums">
            {missingDataCount}
          </p>
          <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {summary?.stale_evaluations_count ?? 0} {t('نیازمند ارزیابی مجدد', 'stale snapshots')}
          </p>
        </div>
      </div>

      {/* Filter, Mode Tabs & Action Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div
            role="tablist"
            aria-label="SLO Views"
            className="inline-flex items-center rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'objectives'}
              onClick={() => setActiveTab('objectives')}
              className={`px-3 py-1 rounded-md font-semibold cursor-pointer whitespace-nowrap ${
                activeTab === 'objectives'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {t('اهداف و بازرس SLO', 'Objectives & Inspector')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'intelligence'}
              onClick={() => setActiveTab('intelligence')}
              className={`px-3 py-1 rounded-md font-semibold cursor-pointer whitespace-nowrap ${
                activeTab === 'intelligence'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {t('هوشمندی قابلیت اطمینان', 'Reliability Intelligence')}
            </button>
          </div>

          <select
            aria-label="Filter by Service"
            value={filterServiceId}
            onChange={(e) => setFilterServiceId(e.target.value)}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-medium"
          >
            <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by SLI Type"
            value={filterSliType}
            onChange={(e) => setFilterSliType(e.target.value as SloType | '')}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-medium"
          >
            <option value="">{t('همه انواع SLI', 'All SLI Types')}</option>
            <option value="availability">{t('دسترس‌پذیری', 'Availability')}</option>
            <option value="error_rate">{t('نرخ خطا', 'Error Rate')}</option>
            <option value="latency">{t('تاخیر', 'Latency')}</option>
          </select>

          <select
            aria-label="Filter by Risk Status"
            value={filterRiskGroup}
            onChange={(e) =>
              setFilterRiskGroup(e.target.value as '' | 'at_risk' | 'unverified' | 'healthy')
            }
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-medium"
          >
            <option value="">{t('همه وضعیت‌های ریسک', 'All Risk States')}</option>
            <option value="at_risk">{t('در معرض ریسک / نقض', 'At Risk / Breaching')}</option>
            <option value="unverified">{t('تله‌متری ناکافی', 'Unverified Telemetry')}</option>
            <option value="healthy">{t('پایدار و سالم', 'Healthy')}</option>
          </select>

          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] cursor-pointer select-none">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
            />
            <span>{t('نمایش بایگانی‌ها', 'Show Archived')}</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void fetchAll()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>

          {canUpdate && activeBundles.length > 0 && (
            <>
              {(summary?.stale_evaluations_count ?? 0) > 0 && (
                <button
                  type="button"
                  onClick={() => void handleBulkEvaluate(true)}
                  disabled={busyAction}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-amber-500/40 bg-[var(--bg-surface)] text-xs font-semibold text-amber-700 dark:text-amber-300 whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  <Play className="w-3.5 h-3.5" />
                  <span>{t('ارزیابی موارد منقضی', 'Evaluate Stale')}</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => void handleBulkEvaluate(false)}
                disabled={busyAction}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                <span>{t('ارزیابی همه', 'Evaluate All')}</span>
              </button>
            </>
          )}

          {canCreate && (
            <button
              type="button"
              onClick={openCreateForm}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('ایجاد SLO', 'Create SLO')}</span>
            </button>
          )}
        </div>
      </div>

      {/* Create / Edit Form */}
      {formOpen && (
        <form
          onSubmit={handleSaveForm}
          className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs"
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold">
              {formOpen === 'create'
                ? t('تعریف SLO جدید', 'Create Service Level Objective')
                : t('ویرایش SLO', 'Edit Service Level Objective')}
            </h3>
            <button
              type="button"
              onClick={() => setFormOpen(null)}
              className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="space-y-1 block">
              <span className="font-semibold">{t('نام SLO', 'SLO Name')}</span>
              <input
                type="text"
                required
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="Checkout API Availability"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              />
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('سرویس', 'Service')}</span>
              <select
                required
                disabled={formOpen === 'edit'}
                value={formServiceId}
                onChange={(e) => {
                  setFormServiceId(e.target.value);
                  setFormEnvironmentId('');
                }}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
              >
                <option value="">{t('انتخاب سرویس', 'Select service')}</option>
                {services.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.lifecycle_status})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('محیط (اختیاری)', 'Environment (Optional)')}</span>
              <select
                disabled={formOpen === 'edit'}
                value={formEnvironmentId}
                onChange={(e) => setFormEnvironmentId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
              >
                <option value="">{t('تمام محیط‌های سرویس', 'All Service Environments')}</option>
                {formEnvs.map((env) => (
                  <option key={env.id} value={env.id}>
                    {env.name} ({env.slug})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('نوع SLI', 'SLI Type')}</span>
              <select
                disabled={formOpen === 'edit'}
                value={formSliType}
                onChange={(e) => {
                  const next = e.target.value as SloType;
                  setFormSliType(next);
                  if (formOpen === 'create') {
                    setFormTargetPct(next === 'error_rate' ? '1.0' : '99.9');
                  }
                }}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] disabled:opacity-60"
              >
                <option value="availability">{t('دسترس‌پذیری (%)', 'Availability (%)')}</option>
                <option value="error_rate">{t('حداکثر نرخ خطا (%)', 'Max Error Rate (%)')}</option>
                <option value="latency">{t('درصد تاخیر در حد مجاز (%)', 'Latency Attainment (%)')}</option>
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">
                {formSliType === 'error_rate'
                  ? t('حداکثر خطای مجاز (%)', 'Max Error Rate Target (%)')
                  : t('هدف (%)', 'Target (%)')}
              </span>
              <input
                type="number"
                step="0.001"
                min="0.001"
                max="99.999"
                required
                value={formTargetPct}
                onChange={(e) => setFormTargetPct(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('پنجره زمانی', 'Rolling Window')}</span>
              <select
                value={formWindowDays}
                onChange={(e) => setFormWindowDays(Number(e.target.value) as 7 | 30 | 90)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value={7}>7 days</option>
                <option value={30}>30 days</option>
                <option value={90}>90 days</option>
              </select>
            </label>
          </div>

          {formCapabilities && (
            <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5">
              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-[var(--text-secondary)]">
                <span>
                  {t('سیگنال‌های شناسایی‌شده:', 'Detected Telemetry:')}
                </span>
                <span>
                  {formCapabilities.has_metrics
                    ? `${formCapabilities.available_metrics.length} metric series`
                    : '0 metric series'}
                </span>
                <span aria-hidden="true">·</span>
                <span>
                  {formCapabilities.has_logs
                    ? `${formCapabilities.available_log_event_types.length} log event type(s)`
                    : '0 log event types'}
                </span>
              </div>
              {formCapabilities.warnings.map((w, idx) => (
                <p key={idx} className="text-[11px] text-amber-700 dark:text-amber-300">
                  {w}
                </p>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="space-y-1 block">
              <span className="font-semibold">{t('منبع تله‌متری', 'Telemetry Source')}</span>
              <select
                value={formTelemetrySource}
                onChange={(e) =>
                  setFormTelemetrySource(e.target.value as 'auto' | 'metrics' | 'logs')
                }
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="auto">Auto (Metrics first, fallback to Logs)</option>
                <option value="metrics">OpenTelemetry Metrics</option>
                <option value="logs">Structured Log Events</option>
              </select>
            </label>

            {formSliType === 'latency' ? (
              <>
                <label className="space-y-1 block">
                  <span className="font-semibold">{t('آستانه تاخیر (ms)', 'Latency Threshold (ms)')}</span>
                  <input
                    type="number"
                    min="1"
                    step="1"
                    required
                    value={formLatencyThresholdMs}
                    onChange={(e) => setFormLatencyThresholdMs(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
                  />
                </label>
                {formTelemetrySource !== 'logs' && (
                  <label className="space-y-1 block">
                    <span className="font-semibold">
                      {t('نام متریک تاخیر (Gauge)', 'Latency Gauge Metric Name')}
                    </span>
                    <input
                      type="text"
                      value={formLatencyMetric}
                      onChange={(e) => setFormLatencyMetric(e.target.value)}
                      placeholder="http.server.duration"
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    />
                  </label>
                )}
                {formTelemetrySource !== 'metrics' && (
                  <label className="space-y-1 block">
                    <span className="font-semibold">
                      {t('ویژگی مدت زمان در لاگ', 'Log Duration Attribute')}
                    </span>
                    <input
                      type="text"
                      value={formLatencyAttribute}
                      onChange={(e) => setFormLatencyAttribute(e.target.value)}
                      placeholder="duration_ms"
                      className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                    />
                  </label>
                )}
              </>
            ) : (
              <>
                <label className="space-y-1 block">
                  <span className="font-semibold">{t('نام متریک کل (اختیاری)', 'Total Metric Name (Optional)')}</span>
                  <input
                    type="text"
                    value={formTotalMetric}
                    onChange={(e) => setFormTotalMetric(e.target.value)}
                    placeholder="http.server.requests.total"
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                  />
                </label>
                <label className="space-y-1 block">
                  <span className="font-semibold">
                    {formSliType === 'error_rate'
                      ? t('نام متریک خطا (اختیاری)', 'Bad/Error Metric Name (Optional)')
                      : t('نام متریک موفق (اختیاری)', 'Good Metric Name (Optional)')}
                  </span>
                  <input
                    type="text"
                    value={formSliType === 'error_rate' ? formBadMetric : formGoodMetric}
                    onChange={(e) =>
                      formSliType === 'error_rate'
                        ? setFormBadMetric(e.target.value)
                        : setFormGoodMetric(e.target.value)
                    }
                    placeholder={
                      formSliType === 'error_rate'
                        ? 'http.server.requests.errors'
                        : 'http.server.requests.good'
                    }
                    className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                  />
                </label>
              </>
            )}

            <label className="space-y-1 block">
              <span className="font-semibold">{t('نوع رویداد لاگ (اختیاری)', 'Log Event Type Filter')}</span>
              <input
                type="text"
                value={formEventType}
                onChange={(e) => setFormEventType(e.target.value)}
                placeholder="http.request"
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('آستانه نرخ سوخت (Burn Rate)', 'Burn Rate Threshold')}</span>
              <input
                type="number"
                step="0.1"
                min="0.1"
                value={formBurnRateThreshold}
                onChange={(e) => setFormBurnRateThreshold(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>

            <label className="space-y-1 block">
              <span className="font-semibold">{t('حداقل نمونه ارزیابی', 'Min Events')}</span>
              <input
                type="number"
                min="1"
                value={formMinEvents}
                onChange={(e) => setFormMinEvents(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono tabular-nums"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-4 pt-1">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={formAlertingEnabled}
                onChange={(e) => setFormAlertingEnabled(e.target.checked)}
              />
              <span>{t('فعال‌سازی هشدار خودکار نرخ سوخت', 'Enable Burn-Rate Alerting')}</span>
            </label>
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={formAutoIncident}
                onChange={(e) => setFormAutoIncident(e.target.checked)}
              />
              <span>{t('ایجاد/همبستگی خودکار رخداد', 'Auto-Correlate Incident')}</span>
            </label>
            <select
              value={formAlertSeverity}
              onChange={(e) =>
                setFormAlertSeverity(e.target.value as 'warning' | 'error' | 'critical')
              }
              className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="warning">warning</option>
              <option value="error">error</option>
              <option value="critical">critical</option>
            </select>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={busyAction}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold cursor-pointer disabled:opacity-50"
            >
              {busyAction
                ? t('در حال ذخیره...', 'Saving...')
                : formOpen === 'create'
                ? t('ثبت و ارزیابی SLO', 'Save & Evaluate SLO')
                : t('ذخیره تغییرات', 'Save Changes')}
            </button>
          </div>
        </form>
      )}

      {/* Main Content */}
      {loading && bundles.length === 0 ? (
        <div className="p-8 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-xs text-[var(--text-secondary)]">
          {t('در حال بارگذاری اهداف سطح سرویس...', 'Loading Service Level Objectives...')}
        </div>
      ) : bundles.length === 0 ? (
        <EmptyState
          title={t('هنوز SLOای تعریف نشده است', 'No Service Level Objectives Configured')}
          description={t(
            'برای پایش بودجه خطا و نرخ سوخت سرویس‌های حیاتی، اولین SLO را تعریف کنید.',
            'Create an Availability, Error Rate, or Latency SLO bound to real service telemetry.'
          )}
          action={
            canCreate ? (
              <button
                type="button"
                onClick={openCreateForm}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
              >
                {t('ایجاد اولین SLO', 'Create First SLO')}
              </button>
            ) : undefined
          }
        />
      ) : activeTab === 'intelligence' ? (
        intelligenceOverview ? (
          <SloIntelligenceSection
            orgSlug={orgSlug}
            intelligence={intelligenceOverview}
            riskGroupFilter={filterRiskGroup}
            onInspectSlo={(sloId) => {
              setActiveTab('objectives');
              void handleSelectSlo(sloId);
            }}
            t={t}
          />
        ) : (
          <div className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-xs text-[var(--text-muted)]">
            {t(
              'گزارش هوشمندی SLO در دسترس نیست.',
              'SLO reliability intelligence overview is unavailable.'
            )}
          </div>
        )
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* SLO List Table */}
          <div className="lg:col-span-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between text-xs font-bold">
              <span>{t('فهرست SLOها', 'Service Level Objectives')}</span>
              <span className="font-mono text-[var(--text-muted)] tabular-nums">
                {filteredBundles.length}
              </span>
            </div>
            <div className="divide-y divide-[var(--border-subtle)]">
              {filteredBundles.length === 0 ? (
                <div className="p-6 text-center text-xs text-[var(--text-muted)]">
                  {t('موردی با این فیلتر یافت نشد.', 'No SLOs match this risk filter.')}
                </div>
              ) : (
                filteredBundles.map((bundle) => {
                  const ev = bundle.latest_evaluation;
                  const intel = bundle.intelligence;
                  const statusMeta = formatStatusLabel(ev?.data_status, t);
                  const etaText = intel
                    ? formatHoursToExhaustion(
                        intel.forecast.estimated_hours_to_exhaustion,
                        intel.forecast.forecast_status,
                        t
                      )
                    : null;
                  const isSelected = selectedDetail?.slo.id === bundle.slo.id;
                  return (
                    <button
                      key={bundle.slo.id}
                      type="button"
                      onClick={() => void handleSelectSlo(bundle.slo.id)}
                      className={`w-full text-start px-4 py-3 transition-colors cursor-pointer space-y-1.5 ${
                        isSelected
                          ? 'bg-emerald-500/8'
                          : 'hover:bg-[var(--bg-surface)]'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-xs font-bold truncate">
                            {bundle.slo.name}
                            {bundle.slo.status === 'archived' && ' (Archived)'}
                          </p>
                          <p className="text-[11px] text-[var(--text-muted)] truncate">
                            {bundle.slo.service_name}
                            {bundle.slo.environment_slug ? ` · ${bundle.slo.environment_slug}` : ' · all envs'}
                            {' · '}
                            {formatSliTypeLabel(bundle.slo.sli_type, t)}
                            {' · '}
                            {bundle.slo.window_days}d
                          </p>
                        </div>
                        <span className={`text-[11px] font-semibold whitespace-nowrap shrink-0 ${statusMeta.toneClass}`}>
                          {statusMeta.label}
                        </span>
                      </div>

                      <div className="flex items-center justify-between gap-2 text-[11px] font-mono tabular-nums text-[var(--text-secondary)]">
                        <span>
                          SLI:{' '}
                          {ev && ev.sli_value !== null ? `${ev.sli_value.toFixed(3)}%` : '—'}
                          {' / '}
                          {bundle.slo.target_pct}%
                        </span>
                        <span>
                          {ev && ev.burn_rate !== null ? `Burn ${ev.burn_rate.toFixed(2)}x` : 'No telemetry'}
                          {etaText ? ` · ${etaText}` : ''}
                        </span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {/* Selected SLO Inspector */}
          {selectedDetail && (
            <div className="lg:col-span-7 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <h2 className="text-base font-bold truncate">{selectedDetail.slo.name}</h2>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                    <span>{selectedDetail.slo.service_name}</span>
                    <span aria-hidden="true">·</span>
                    <span>{selectedDetail.slo.environment_slug || t('همه محیط‌ها', 'All Environments')}</span>
                    <span aria-hidden="true">·</span>
                    <span>{formatSliTypeLabel(selectedDetail.slo.sli_type, t)}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">{selectedDetail.slo.window_days}d window</span>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {canUpdate && selectedDetail.slo.status === 'active' && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => void handleEvaluate(selectedDetail.slo.id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      <Play className="w-3.5 h-3.5" />
                      <span>{t('ارزیابی', 'Evaluate Now')}</span>
                    </button>
                  )}
                  {canUpdate && selectedDetail.slo.status === 'active' && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => openEditForm(selectedDetail)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>{t('ویرایش', 'Edit')}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busyAction}
                    onClick={() => void handleExport(selectedDetail.slo.id, 'csv')}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>CSV</span>
                  </button>
                  <button
                    type="button"
                    disabled={busyAction}
                    onClick={() => void handleExport(selectedDetail.slo.id, 'json')}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>JSON</span>
                  </button>
                  {canArchive && selectedDetail.slo.status === 'active' && (
                    <button
                      type="button"
                      disabled={busyAction}
                      onClick={() => setArchiveConfirmId(selectedDetail.slo.id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-700 dark:text-rose-300 text-xs font-semibold whitespace-nowrap shrink-0 cursor-pointer"
                    >
                      <Archive className="w-3.5 h-3.5" />
                      <span>{t('بایگانی', 'Archive')}</span>
                    </button>
                  )}
                </div>
              </div>

              {/* Status & Incomplete / Missing Telemetry Notice */}
              {currentEval && (
                <div className="p-3.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className={`font-bold ${currentStatusMeta.toneClass}`}>
                      {currentStatusMeta.label}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      Coverage: {currentEval.window_coverage_pct.toFixed(1)}%
                      {currentEval.is_incomplete_window ? ' (Incomplete Window)' : ''}
                      {' · '}
                      Samples: {currentEval.total_events}
                    </span>
                  </div>
                  <p className="text-[var(--text-secondary)]">{currentEval.status_reason}</p>
                </div>
              )}

              {/* Metrics Grid */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('مقدار فعلی SLI', 'Current SLI')}</span>
                  <p className="text-lg font-mono font-bold mt-1 tabular-nums">
                    {currentEval && currentEval.sli_value !== null
                      ? `${currentEval.sli_value.toFixed(3)}%`
                      : '—'}
                  </p>
                  <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                    Target {selectedDetail.slo.target_pct}%
                  </span>
                </div>

                <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('مصرف بودجه خطا', 'Budget Consumed')}</span>
                  <p className="text-lg font-mono font-bold mt-1 tabular-nums">
                    {currentEval && currentEval.consumed_error_budget_pct !== null
                      ? `${currentEval.consumed_error_budget_pct.toFixed(1)}%`
                      : '—'}
                  </p>
                  <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                    Allowed {selectedDetail.slo.allowed_error_budget_pct}%
                  </span>
                </div>

                <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('نرخ سوخت پنجره', 'Window Burn Rate')}</span>
                  <p className="text-lg font-mono font-bold mt-1 tabular-nums">
                    {currentEval && currentEval.burn_rate !== null
                      ? `${currentEval.burn_rate.toFixed(2)}x`
                      : '—'}
                  </p>
                  <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                    Good {currentEval?.good_events ?? 0} / Bad {currentEval?.bad_events ?? 0}
                  </span>
                </div>

                <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="text-[var(--text-muted)]">{t('نرخ سوخت کوتاه‌مدت', 'Short Burn Rate')}</span>
                  <p className="text-lg font-mono font-bold mt-1 tabular-nums">
                    {currentEval && currentEval.short_window_burn_rate !== null
                      ? `${currentEval.short_window_burn_rate.toFixed(2)}x`
                      : '—'}
                  </p>
                  <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                    Source: {currentEval?.telemetry_source_used || 'none'}
                  </span>
                </div>
              </div>

              {/* Phase 4.4 / 4.4.2: Forecast, Traceable Risk Explanation & Prioritized Actions */}
              {currentIntel && (
                <div className="p-3.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold">
                      {t('پیش‌بینی بودجه و تحلیل سوخت', 'Error Budget Forecast & Burn Intelligence')}
                    </span>
                    <span
                      className={`text-[11px] font-semibold ${
                        formatRiskTierLabel(currentIntel.risk_tier, t).toneClass
                      }`}
                    >
                      {formatRiskTierLabel(currentIntel.risk_tier, t).label} · {currentIntel.risk_score}/100
                    </span>
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-[11px]">
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('پیش‌بینی اتمام بودجه', 'Est. Exhaustion')}
                      </span>
                      <span className="font-mono font-bold tabular-nums">
                        {formatHoursToExhaustion(
                          currentIntel.forecast.estimated_hours_to_exhaustion,
                          currentIntel.forecast.forecast_status,
                          t
                        )}
                      </span>
                      {currentIntel.forecast.is_projection !== undefined && (
                        <span
                          className={`block text-[10px] font-semibold ${
                            currentIntel.forecast.is_projection
                              ? 'text-amber-700 dark:text-amber-300'
                              : 'text-[var(--text-muted)]'
                          }`}
                        >
                          {currentIntel.forecast.is_projection
                            ? t('برآورد پیش‌بینی‌شده', 'Projected Estimate')
                            : t('مشاهده قطعی', 'Observed State')}
                        </span>
                      )}
                    </div>
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('الگوی نرخ سوخت', 'Burn Velocity')}
                      </span>
                      <span className="font-semibold">
                        {formatBurnVelocityLabel(currentIntel.burn_velocity, t)}
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('روند روزانه', 'Daily Trajectory')}
                      </span>
                      <span className="font-semibold capitalize">
                        {currentIntel.trend.direction.replace('_', ' ')}
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-muted)] block">
                        {t('تازگی ارزیابی', 'Snapshot Freshness')}
                      </span>
                      <span className="font-mono tabular-nums">
                        {currentIntel.evaluation_age_minutes !== null
                          ? `${currentIntel.evaluation_age_minutes}m ago${currentIntel.is_stale ? ' (Stale)' : ''}`
                          : '—'}
                      </span>
                    </div>
                  </div>

                  {currentIntel.forecast.projection_disclaimer && (
                    <p className="text-[11px] text-[var(--text-muted)] italic">
                      {currentIntel.forecast.projection_disclaimer}
                    </p>
                  )}

                  {currentIntel.risk_explanation && (
                    <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold text-[var(--text-primary)]">
                          {t('تفکیک امتیاز ریسک و شواهد', 'Risk Score Breakdown & Evidence')}
                        </span>
                        <span className="text-[10px] font-mono text-[var(--text-muted)]">
                          {currentIntel.risk_explanation.is_verified_telemetry
                            ? t('تله‌متری تاییدشده', 'Verified Telemetry')
                            : t('بدون تایید کامل تله‌متری', 'Unverified Telemetry')}
                        </span>
                      </div>
                      <p className="text-[11px] text-[var(--text-secondary)]">
                        {currentIntel.risk_explanation.summary}
                      </p>

                      {currentIntel.risk_explanation.score_breakdown.length > 0 && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                          {currentIntel.risk_explanation.score_breakdown.map((factor, idx) => (
                            <div
                              key={`${factor.factor}-${idx}`}
                              className="px-2.5 py-1.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2 text-[11px]"
                            >
                              <div className="min-w-0">
                                <p className="font-semibold truncate">{factor.label}</p>
                                <p className="text-[10px] text-[var(--text-muted)] truncate font-mono">
                                  {factor.evidence}
                                </p>
                              </div>
                              <span className="font-mono font-bold tabular-nums shrink-0">
                                +{factor.points}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {(currentIntel.risk_explanation.observed_facts.length > 0 ||
                        currentIntel.risk_explanation.projected_estimates.length > 0) && (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1 text-[11px]">
                          {currentIntel.risk_explanation.observed_facts.length > 0 && (
                            <div className="p-2 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
                              <span className="text-[10px] font-bold uppercase tracking-wide text-emerald-700 dark:text-emerald-300">
                                {t('شواهد مشاهده‌شده (قطعی)', 'Observed Facts')}
                              </span>
                              {currentIntel.risk_explanation.observed_facts.map((fact) => (
                                <div key={fact.key} className="flex items-center justify-between gap-2">
                                  <span className="text-[var(--text-muted)]">{fact.label}</span>
                                  <span className="font-mono text-end tabular-nums">{fact.value}</span>
                                </div>
                              ))}
                            </div>
                          )}
                          {currentIntel.risk_explanation.projected_estimates.length > 0 && (
                            <div className="p-2 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
                              <span className="text-[10px] font-bold uppercase tracking-wide text-amber-700 dark:text-amber-300">
                                {t('برآوردهای پیش‌بینی‌شده', 'Projected Estimates')}
                              </span>
                              {currentIntel.risk_explanation.projected_estimates.map((est) => (
                                <div key={est.key} className="flex items-center justify-between gap-2">
                                  <span className="text-[var(--text-muted)]">{est.label}</span>
                                  <span className="font-mono text-end tabular-nums">{est.value}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {currentIntel.drivers.length > 0 && (
                    <div className="space-y-1 pt-1 border-t border-[var(--border-subtle)]">
                      <span className="text-[11px] font-semibold text-[var(--text-secondary)]">
                        {t('عوامل مشاهده‌شده:', 'Observed Reliability Drivers:')}
                      </span>
                      <ul className="list-disc list-inside space-y-0.5 text-[11px] text-[var(--text-secondary)]">
                        {currentIntel.drivers.map((drv, idx) => (
                          <li key={idx}>{drv}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {currentIntel.prioritized_actions && currentIntel.prioritized_actions.length > 0 ? (
                    <div className="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
                      <span className="text-[11px] font-semibold text-[var(--text-primary)]">
                        {t('اقدامات اولویت‌بندی‌شده:', 'Prioritized Operational Actions:')}
                      </span>
                      <ul className="space-y-1.5 text-[11px]">
                        {currentIntel.prioritized_actions.map((act) => (
                          <li
                            key={act.action_id}
                            className="p-2 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-0.5"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <span className="font-semibold text-[var(--text-primary)]">
                                <span
                                  className={`font-mono me-1.5 ${
                                    act.priority === 'P1'
                                      ? 'text-rose-700 dark:text-rose-300'
                                      : act.priority === 'P2'
                                      ? 'text-amber-700 dark:text-amber-300'
                                      : 'text-[var(--text-secondary)]'
                                  }`}
                                >
                                  {act.priority}
                                </span>
                                {act.title}
                              </span>
                              <span className="text-[10px] font-mono text-[var(--text-muted)]">
                                {act.rule_code}
                              </span>
                            </div>
                            <p className="text-[var(--text-secondary)]">{act.detail}</p>
                            <p className="text-[10px] font-mono text-[var(--text-muted)]">
                              Evidence: {act.evidence}
                            </p>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    currentIntel.recommended_actions.length > 0 && (
                      <div className="space-y-1 pt-1 border-t border-[var(--border-subtle)]">
                        <span className="text-[11px] font-semibold text-[var(--text-primary)]">
                          {t('اقدامات پیشنهادی:', 'Recommended Next Actions:')}
                        </span>
                        <ul className="list-disc list-inside space-y-0.5 text-[11px] text-[var(--text-primary)]">
                          {currentIntel.recommended_actions.map((act, idx) => (
                            <li key={idx}>{act}</li>
                          ))}
                        </ul>
                      </div>
                    )
                  )}
                </div>
              )}

              {/* Error Budget Consumption Progress */}
              {currentEval && currentEval.consumed_error_budget_pct !== null && (
                <div className="space-y-1.5 text-xs">
                  <div className="flex justify-between font-mono tabular-nums">
                    <span>{t('پیشرفت مصرف بودجه خطا', 'Error Budget Consumption')}</span>
                    <span>
                      Remaining Share:{' '}
                      {currentEval.remaining_budget_share_pct !== null
                        ? `${currentEval.remaining_budget_share_pct.toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                  <div className="h-2.5 rounded-full bg-[var(--bg-surface)] overflow-hidden border border-[var(--border-subtle)]">
                    <div
                      className={`h-full ${
                        currentEval.is_exhausted
                          ? 'bg-rose-600'
                          : currentEval.consumed_error_budget_pct >= 75
                          ? 'bg-amber-500'
                          : 'bg-emerald-600'
                      }`}
                      style={{
                        width: `${Math.min(100, Math.max(0, currentEval.consumed_error_budget_pct))}%`,
                      }}
                    />
                  </div>
                </div>
              )}

              {/* Historical Daily Series Chart */}
              {currentEval && currentEval.daily_series.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold">
                    {t('روند روزانه بودجه خطا و SLI', 'Historical Daily Error Budget Trend')}
                  </h3>
                  <DailyTrendSvgChart
                    series={currentEval.daily_series}
                    targetPct={selectedDetail.slo.target_pct}
                    sliType={selectedDetail.slo.sli_type}
                  />
                </div>
              )}

              {/* Linked Alert & Incident */}
              {(selectedDetail.active_alert || selectedDetail.active_incident) && (
                <div className="p-3.5 rounded-lg border border-rose-500/35 bg-rose-500/5 space-y-2 text-xs">
                  <div className="flex items-center gap-2 font-bold text-rose-700 dark:text-rose-300">
                    <AlertTriangle className="w-4 h-4 shrink-0" />
                    <span>{t('هشدار و رخداد فعال مرتبط', 'Active Correlated Alert & Incident')}</span>
                  </div>
                  {selectedDetail.active_alert && (
                    <div className="flex items-center justify-between gap-2">
                      <span>
                        Alert: {selectedDetail.active_alert.title} ({selectedDetail.active_alert.status} · ×
                        {selectedDetail.active_alert.occurrence_count})
                      </span>
                      <Link
                        to={`/org/${orgSlug}/alerts`}
                        className="font-semibold underline whitespace-nowrap"
                      >
                        {t('مشاهده هشدارها', 'View Alerts')}
                      </Link>
                    </div>
                  )}
                  {selectedDetail.active_incident && (
                    <div className="flex items-center justify-between gap-2">
                      <span>
                        Incident: {selectedDetail.active_incident.title} ({selectedDetail.active_incident.status})
                      </span>
                      <Link
                        to={`/org/${orgSlug}/incidents/${selectedDetail.active_incident.id}`}
                        className="font-semibold underline whitespace-nowrap"
                      >
                        {t('باز کردن رخداد', 'Open Incident')}
                      </Link>
                    </div>
                  )}
                </div>
              )}

              {/* Service Dependency Context */}
              {(selectedDetail.dependency_context || currentIntel?.dependency_impact) && (
                <div className="p-3.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="font-bold">
                      {t('بستر وابستگی سرویس و اثرپذیری', 'Service Dependency Context & Blast Radius')}
                    </span>
                    <div className="flex items-center gap-3">
                      {currentIntel?.dependency_impact && (
                        <span className="text-[11px] font-mono text-[var(--text-secondary)]">
                          Blast Radius: {currentIntel.dependency_impact.blast_radius_level}
                        </span>
                      )}
                      <Link
                        to={`/org/${orgSlug}/dependencies?serviceId=${encodeURIComponent(selectedDetail.slo.service_id)}`}
                        className="text-[11px] font-semibold underline text-emerald-700 dark:text-emerald-300 whitespace-nowrap"
                      >
                        {t('مشاهده گراف وابستگی', 'Inspect Dependency Topology')}
                      </Link>
                    </div>
                  </div>
                  {selectedDetail.dependency_context && (
                    <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
                      <span>
                        Upstream: <strong className="text-[var(--text-primary)]">{selectedDetail.dependency_context.summary.upstream_count}</strong>
                        {selectedDetail.dependency_context.summary.degraded_upstream_count > 0 && (
                          <span className="text-rose-600"> ({selectedDetail.dependency_context.summary.degraded_upstream_count} degraded)</span>
                        )}
                      </span>
                      <span>
                        Direct Consumers: <strong className="text-[var(--text-primary)]">{selectedDetail.dependency_context.summary.direct_dependent_count}</strong>
                      </span>
                      <span>
                        Inferred Consumers: <strong className="text-[var(--text-primary)]">{selectedDetail.dependency_context.summary.inferred_potential_count}</strong>
                      </span>
                      <span>
                        Related Active Incidents: <strong className="text-[var(--text-primary)]">{selectedDetail.dependency_context.summary.related_active_incidents_count}</strong>
                      </span>
                    </div>
                  )}
                  {currentIntel?.dependency_impact && (
                    <div className="space-y-1 text-[11px] text-[var(--text-secondary)]">
                      <p>{currentIntel.dependency_impact.upstream_impact_explanation}</p>
                      <p>{currentIntel.dependency_impact.downstream_blast_explanation}</p>
                      {currentIntel.dependency_impact.downstream_impacted_services.length > 0 && (
                        <p className="font-mono text-[10px] text-[var(--text-muted)]">
                          {t('سرویس‌های پایین‌دست متاثر:', 'Downstream Impacted:')}{' '}
                          {currentIntel.dependency_impact.downstream_impacted_services
                            .map((d) => `${d.service_name} (hop ${d.hop_distance}, ${d.health_status})`)
                            .join(', ')}
                        </p>
                      )}
                    </div>
                  )}
                  {selectedDetail.dependency_context &&
                    selectedDetail.dependency_context.upstream_dependencies.length > 0 && (
                      <div className="text-[11px] text-[var(--text-secondary)]">
                        {t('وابستگی‌های بالادستی:', 'Upstream dependencies:')}{' '}
                        {selectedDetail.dependency_context.upstream_dependencies
                          .slice(0, 5)
                          .map((u) => `${u.service_name} (${u.observed_health_status.toUpperCase()})`)
                          .join(', ')}
                      </div>
                    )}
                </div>
              )}

              {/* Recent Evaluation Snapshots & State Transitions */}
              {selectedDetail.recent_evaluations && selectedDetail.recent_evaluations.length > 0 && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-xs font-bold">
                      {t('تاریخچه ارزیابی‌ها و گذار وضعیت', 'Recent Evaluation History & State Transitions')}
                    </h3>
                    {currentIntel?.reliability_history?.status_transition && (
                      <span className="text-[11px] font-mono text-amber-700 dark:text-amber-300 tabular-nums">
                        {currentIntel.reliability_history.status_transition}
                        {currentIntel.reliability_history.sli_delta !== null
                          ? ` · SLI ${currentIntel.reliability_history.sli_delta >= 0 ? '+' : ''}${currentIntel.reliability_history.sli_delta.toFixed(4)}%`
                          : ''}
                        {currentIntel.reliability_history.burn_rate_delta !== null
                          ? ` · Burn ${currentIntel.reliability_history.burn_rate_delta >= 0 ? '+' : ''}${currentIntel.reliability_history.burn_rate_delta.toFixed(2)}x`
                          : ''}
                      </span>
                    )}
                  </div>
                  {currentIntel?.reliability_history?.trajectory_summary && (
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {currentIntel.reliability_history.trajectory_summary}
                    </p>
                  )}
                  <div className="overflow-x-auto border border-[var(--border-subtle)] rounded-lg">
                    <table className="w-full text-xs">
                      <thead className="bg-[var(--bg-surface)] text-[var(--text-muted)] text-[11px]">
                        <tr>
                          <th className="text-start px-3 py-2 font-semibold">Evaluated At</th>
                          <th className="text-start px-3 py-2 font-semibold">Status</th>
                          <th className="text-end px-3 py-2 font-semibold">SLI (Delta)</th>
                          <th className="text-end px-3 py-2 font-semibold">Events</th>
                          <th className="text-end px-3 py-2 font-semibold">Burn Rate (Delta)</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                        {selectedDetail.recent_evaluations.slice(0, 6).map((snap, idx, arr) => {
                          const transitionRow = currentIntel?.reliability_history?.transitions.find(
                            (tr) => tr.snapshot_id === snap.id
                          );
                          const olderSnap = arr[idx + 1];
                          const sliDelta =
                            transitionRow?.sli_delta !== undefined
                              ? transitionRow.sli_delta
                              : snap.sli_value !== null && olderSnap && olderSnap.sli_value !== null
                              ? Number((snap.sli_value - olderSnap.sli_value).toFixed(4))
                              : null;
                          const burnDelta =
                            transitionRow?.burn_rate_delta !== undefined
                              ? transitionRow.burn_rate_delta
                              : snap.burn_rate !== null && olderSnap && olderSnap.burn_rate !== null
                              ? Number((snap.burn_rate - olderSnap.burn_rate).toFixed(4))
                              : null;
                          return (
                            <tr key={snap.id}>
                              <td className="px-3 py-2 text-[11px]">
                                {new Date(snap.evaluated_at).toLocaleString()}
                              </td>
                              <td className="px-3 py-2 font-sans">
                                {snap.data_status}
                                {transitionRow?.status_changed && transitionRow.previous_status && (
                                  <span className="block text-[10px] font-mono text-amber-700 dark:text-amber-300">
                                    from {transitionRow.previous_status}
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-end">
                                {snap.sli_value !== null ? `${snap.sli_value.toFixed(3)}%` : '—'}
                                {sliDelta !== null && (
                                  <span className="block text-[10px] text-[var(--text-muted)]">
                                    {sliDelta >= 0 ? `+${sliDelta.toFixed(3)}%` : `${sliDelta.toFixed(3)}%`}
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-end">{snap.total_events}</td>
                              <td className="px-3 py-2 text-end">
                                {snap.burn_rate !== null ? `${snap.burn_rate.toFixed(2)}x` : '—'}
                                {burnDelta !== null && (
                                  <span className="block text-[10px] text-[var(--text-muted)]">
                                    {burnDelta >= 0 ? `+${burnDelta.toFixed(2)}x` : `${burnDelta.toFixed(2)}x`}
                                  </span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={Boolean(archiveConfirmId)}
        onClose={() => setArchiveConfirmId(null)}
        onConfirm={() => {
          if (archiveConfirmId) {
            void handleArchive(archiveConfirmId);
          }
        }}
        tone="danger"
        title={t('بایگانی SLO', 'Archive Service Level Objective?')}
        description={t(
          'پس از بایگانی، این SLO غیرقابل ویرایش و غیرقابل ارزیابی مجدد می‌شود و قانون هشدار متصل به آن نیز غیرفعال خواهد شد.',
          'Archived SLOs remain visible in history but become read-only and their backing burn-rate alert rule is disabled.'
        )}
        confirmLabel={t('بایگانی SLO', 'Archive SLO')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
