/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bell,
  Clock,
  FileText,
  GitBranch,
  Layers,
  Lock,
  Plug,
  RefreshCw,
  Server,
  ShieldCheck,
  Target,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  getUnifiedOperationsOverview,
  OperationsOverviewApiError,
  type OperationsOverviewRange,
  type UnifiedOperationsOverviewDto,
} from '../../services/operationsOverviewApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { EmptyState } from '../ui/EmptyState';
import { StatusBadge, toneFromSeverity, type BadgeTone } from '../ui/StatusBadge';

interface LiveUnifiedOperationsDashboardProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

const RANGE_OPTIONS: OperationsOverviewRange[] = ['1h', '24h', '7d', '30d'];

function toneForHealthStatus(status: string): BadgeTone {
  switch (status) {
    case 'healthy':
      return 'success';
    case 'warning':
      return 'warning';
    case 'critical':
    case 'degraded':
      return 'critical';
    case 'maintenance':
      return 'info';
    default:
      return 'neutral';
  }
}

export const LiveUnifiedOperationsDashboard: React.FC<LiveUnifiedOperationsDashboardProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [range, setRange] = useState<OperationsOverviewRange>('24h');
  const [overview, setOverview] = useState<UnifiedOperationsOverviewDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchOverview = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const data = await getUnifiedOperationsOverview(orgSlug, range, clientOptions);
      setOverview(data);
    } catch (err) {
      if (err instanceof OperationsOverviewApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(null);
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, range, clientOptions]);

  useEffect(() => {
    void fetchOverview();
  }, [fetchOverview]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchOverview}
        onRetry={fetchOverview}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  if (loading && !overview) {
    return (
      <div className="space-y-4">
        <div className="h-20 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-28 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
        <div className="h-56 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      </div>
    );
  }

  if (!overview) {
    return null;
  }

  const base = `/org/${orgSlug}`;
  const {
    overall_health: health,
    alerts,
    incidents,
    telemetry,
    slos,
    dependencies,
    services,
    recent_events: recentEvents,
    permissions,
  } = overview;

  const overallBannerLabel =
    health.status === 'critical'
      ? t('وضعیت بحرانی عملیات', 'OPERATIONAL CRITICAL')
      : health.status === 'warning'
      ? t('وضعیت هشدار عملیاتی', 'OPERATIONAL WARNING')
      : health.status === 'healthy'
      ? t('تمامی سرویس‌های پایش‌شده سالم', 'ALL MONITORED SYSTEMS HEALTHY')
      : t('بدون داده پایش کافی', 'AWAITING TELEMETRY & SERVICES');

  const showOnboardingBanner =
    permissions.services_visible &&
    (!permissions.software_module_active || health.total_services === 0);

  return (
    <div className="space-y-5 text-xs">
      {/* Control Strip: Time Range Selector + Overall Health Banner */}
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge
              label={overallBannerLabel}
              tone={toneForHealthStatus(health.status)}
              dot
              mono
            />
            {permissions.services_visible && (
              <span className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                {health.healthy_services}/{health.total_services} {t('سرویس سالم', 'services healthy')}
                {health.critical_services_total > 0 &&
                  ` · Tier-1: ${health.critical_services_total - health.critical_services_degraded}/${health.critical_services_total}`}
              </span>
            )}
          </div>
          <p className="text-[11px] text-[var(--text-muted)] font-mono tabular-nums">
            {t('بازه انتخاب‌شده:', 'Window:')} {overview.range} · {t('بروزرسانی:', 'Snapshot:')}{' '}
            {overview.generated_at}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <div
            role="group"
            aria-label={t('انتخاب بازه زمانی', 'Operations time range')}
            className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            {RANGE_OPTIONS.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setRange(option)}
                className={`px-2.5 py-1 rounded-md font-mono font-bold whitespace-nowrap cursor-pointer ${
                  range === option
                    ? 'bg-emerald-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {option}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void fetchOverview()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold whitespace-nowrap cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {/* Onboarding / Empty Setup Guidance (honest state, zero fabricated metrics) */}
      {showOnboardingBanner && (
        <div className="p-4 rounded-2xl border border-emerald-500/35 bg-emerald-500/8 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-1">
            <p className="font-extrabold text-emerald-700 dark:text-emerald-300">
              {!permissions.software_module_active
                ? t(
                    'ماژول پایش نرم‌افزار هنوز برای این سازمان فعال نشده است',
                    'Software Monitoring Module Not Yet Activated'
                  )
                : t(
                    'هنوز سرویسی برای پایش ثبت نشده است',
                    'No Services Registered for Operations Monitoring Yet'
                  )}
            </p>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t(
                'برای مشاهده سلامت سرویس‌ها، نرخ خطا، تاخیر، هشدارها و SLOها، سرویس ثبت کنید و اتصال OpenTelemetry را پیکربندی نمایید.',
                'Register your first technical service, activate Software Monitoring, and connect OpenTelemetry ingestion to populate live reliability metrics.'
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Link
              to={`${base}/services`}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold"
            >
              <Server className="w-3.5 h-3.5 text-emerald-500" />
              <span>{t('مدیریت سرویس‌ها', 'Register Service')}</span>
            </Link>
            <Link
              to={`${base}/integrations`}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 text-white font-bold"
            >
              <Plug className="w-3.5 h-3.5" />
              <span>{t('اتصال OpenTelemetry', 'Connect Telemetry')}</span>
            </Link>
          </div>
        </div>
      )}

      {/* 4 Core Operational KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Link
          to={`${base}/incidents`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2"
        >
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
            <span>{t('رخدادهای فعال', 'Open Incidents')}</span>
            <AlertTriangle className="w-3.5 h-3.5 text-rose-500" />
          </div>
          {permissions.incidents_visible || !permissions.software_module_active ? (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span
                  className={`text-2xl font-mono font-extrabold tabular-nums ${
                    incidents.total_active > 0
                      ? 'text-rose-600 dark:text-rose-400'
                      : 'text-emerald-600'
                  }`}
                >
                  {incidents.total_active}
                </span>
                <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                  {incidents.critical_open} {t('بحرانی', 'critical')}
                </span>
              </div>
              <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                open {incidents.open} · ack {incidents.acknowledged} · inv {incidents.investigating} · resolved{' '}
                {incidents.resolved_or_closed_in_window} ({overview.range})
              </p>
            </>
          ) : (
            <p className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] pt-1">
              <Lock className="w-3.5 h-3.5" />
              <span>{t('نیازمند مجوز incident.view', 'Requires incident.view permission')}</span>
            </p>
          )}
        </Link>

        <Link
          to={`${base}/alerts`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2"
        >
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
            <span>{t('هشدارهای فعال', 'Active Alerts')}</span>
            <Bell className="w-3.5 h-3.5 text-amber-500" />
          </div>
          {permissions.alerts_visible || !permissions.software_module_active ? (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span
                  className={`text-2xl font-mono font-extrabold tabular-nums ${
                    alerts.active_unacknowledged > 0
                      ? 'text-amber-600 dark:text-amber-400'
                      : 'text-emerald-600'
                  }`}
                >
                  {alerts.total_active}
                </span>
                <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                  {alerts.active_unacknowledged} {t('تایید نشده', 'unack')}
                </span>
              </div>
              <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                ack {alerts.acknowledged} · critical {alerts.critical_active} · resolved{' '}
                {alerts.resolved_in_window} ({overview.range})
              </p>
            </>
          ) : (
            <p className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] pt-1">
              <Lock className="w-3.5 h-3.5" />
              <span>{t('نیازمند مجوز alerts.view', 'Requires alerts.view permission')}</span>
            </p>
          )}
        </Link>

        <Link
          to={`${base}/integrations`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2"
        >
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
            <span>{t('نرخ خطا و تاخیر', 'Error Rate & Latency')}</span>
            <Activity className="w-3.5 h-3.5 text-sky-500" />
          </div>
          {permissions.telemetry_logs_visible ||
          permissions.telemetry_metrics_visible ||
          !permissions.software_module_active ? (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-2xl font-mono font-extrabold tabular-nums">
                  {telemetry.error_rate_pct !== null ? `${telemetry.error_rate_pct}%` : '—'}
                </span>
                <span className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                  {telemetry.latency_avg_ms !== null
                    ? `avg ${telemetry.latency_avg_ms}ms · p95 ${telemetry.latency_p95_ms ?? '—'}ms`
                    : t('تاخیر: —', 'latency: —')}
                </span>
              </div>
              <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                {telemetry.log_events_count} logs ({telemetry.error_log_events_count} err) ·{' '}
                {telemetry.metric_points_count} metric pts · src:{telemetry.latency_source}
              </p>
            </>
          ) : (
            <p className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] pt-1">
              <Lock className="w-3.5 h-3.5" />
              <span>{t('نیازمند مجوز تله‌متری', 'Requires telemetry view permission')}</span>
            </p>
          )}
        </Link>

        <Link
          to={`${base}/slos`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2"
        >
          <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
            <span>{t('دسترس‌پذیری و SLO', 'Availability & SLOs')}</span>
            <Target className="w-3.5 h-3.5 text-emerald-500" />
          </div>
          {permissions.slos_visible || !permissions.software_module_active ? (
            <>
              <div className="flex items-baseline justify-between gap-2">
                <span
                  className={`text-2xl font-mono font-extrabold tabular-nums ${
                    slos.breaching > 0
                      ? 'text-rose-600 dark:text-rose-400'
                      : slos.availability_pct !== null
                      ? 'text-emerald-600'
                      : ''
                  }`}
                >
                  {slos.availability_pct !== null ? `${slos.availability_pct}%` : '—'}
                </span>
                <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                  {slos.total_active} {t('SLO فعال', 'active SLOs')}
                </span>
              </div>
              <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                ok {slos.healthy} · warn {slos.warning} · breach {slos.breaching} · no-data {slos.no_data}
                {slos.compliance_pct !== null && slos.compliance_pct !== undefined
                  ? ` · ${slos.compliance_pct}% pass`
                  : ''}
                {slos.highest_burn_rate !== null &&
                slos.highest_burn_rate !== undefined &&
                slos.highest_burn_rate > 0
                  ? ` · max ${slos.highest_burn_rate.toFixed(2)}x`
                  : ''}
              </p>
            </>
          ) : (
            <p className="flex items-center gap-1.5 text-[11px] text-[var(--text-muted)] pt-1">
              <Lock className="w-3.5 h-3.5" />
              <span>{t('نیازمند مجوز slo.view', 'Requires slo.view permission')}</span>
            </p>
          )}
        </Link>
      </div>

      {/* Phase 4.3: Incident Intelligence & Response Strip */}
      {(permissions.incidents_visible || !permissions.software_module_active) && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* MTTA / MTTR / Unacknowledged + Severity Distribution */}
          <div className="lg:col-span-5 p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-extrabold flex items-center gap-1.5 text-[var(--text-primary)]">
                <Clock className="w-3.5 h-3.5 text-sky-500" />
                <span>{t('شاخص‌های پاسخگویی رخداد', 'Incident Response Velocity')}</span>
              </h2>
              {incidents.unacknowledged_incidents !== undefined && (
                <span className="font-mono text-[10px] font-bold text-amber-700 dark:text-amber-300 tabular-nums">
                  {incidents.unacknowledged_incidents} {t('تاییدنشده', 'unacked')}
                </span>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1">
                <span className="block text-[10px] text-[var(--text-muted)] font-bold">
                  {t('میانگین زمان تایید (MTTA)', 'MTTA')} ({overview.range})
                </span>
                <span className="block text-lg font-mono font-extrabold tabular-nums">
                  {incidents.mtta_minutes !== null && incidents.mtta_minutes !== undefined
                    ? `${incidents.mtta_minutes}m`
                    : '—'}
                </span>
                <span className="block font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                  {incidents.mtta_sample_count ?? 0} {t('نمونه تایید', 'acked samples')}
                </span>
              </div>

              <div className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1">
                <span className="block text-[10px] text-[var(--text-muted)] font-bold">
                  {t('میانگین زمان رفع (MTTR)', 'MTTR')} ({overview.range})
                </span>
                <span className="block text-lg font-mono font-extrabold tabular-nums">
                  {incidents.mttr_minutes !== null && incidents.mttr_minutes !== undefined
                    ? `${incidents.mttr_minutes}m`
                    : '—'}
                </span>
                <span className="block font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                  {incidents.mttr_sample_count ?? 0} {t('نمونه رفع', 'resolved samples')}
                </span>
              </div>
            </div>

            {incidents.severity_distribution && (
              <div className="pt-1 space-y-1">
                <span className="text-[10px] font-bold text-[var(--text-muted)] block">
                  {t('توزیع شدت رخدادهای فعال', 'Active Incident Severity Distribution')}
                </span>
                <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
                  {(['critical', 'error', 'warning', 'info', 'debug'] as const).map((sev) => (
                    <span
                      key={sev}
                      className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] tabular-nums"
                    >
                      {sev}: {incidents.severity_distribution?.[sev] ?? 0}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {incidents.postmortem_summary && (
              <div className="pt-1 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 text-[10px]">
                <span className="font-bold text-[var(--text-secondary)] flex items-center gap-1">
                  <FileText className="w-3 h-3 text-emerald-500" />
                  <span>{t('وضعیت مرور پس از رخداد:', 'Post-Incident Reviews:')}</span>
                </span>
                <span className="font-mono text-[var(--text-muted)] tabular-nums">
                  pub {incidents.postmortem_summary.published} · rev {incidents.postmortem_summary.in_review} · draft{' '}
                  {incidents.postmortem_summary.draft}
                </span>
              </div>
            )}
          </div>

          {/* Incident Trends Over Window & Most Affected Services */}
          <div className="lg:col-span-7 p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-extrabold flex items-center gap-1.5 text-[var(--text-primary)]">
                <BarChart3 className="w-3.5 h-3.5 text-emerald-500" />
                <span>
                  {t('روند ایجاد و رفع رخدادها و سرویس‌های متاثر', 'Incident Trends & Affected Services')} (
                  {overview.range})
                </span>
              </h2>
              <Link
                to={`${base}/incidents`}
                className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
              >
                {t('تحلیل کامل →', 'Incidents Console →')}
              </Link>
            </div>

            {incidents.trends && incidents.trends.length > 0 ? (
              <div className="space-y-1.5">
                {(() => {
                  const maxBucket = Math.max(
                    1,
                    ...incidents.trends.map((b) => Math.max(b.created_count, b.resolved_count))
                  );
                  return (
                    <div className="grid grid-cols-6 sm:grid-cols-12 gap-1.5 items-end h-20 pt-2">
                      {incidents.trends.slice(-12).map((bucket) => (
                        <div
                          key={bucket.bucket_start}
                          title={`${bucket.label}: created ${bucket.created_count}, resolved ${bucket.resolved_count}`}
                          className="flex flex-col items-center gap-1 h-full justify-end"
                        >
                          <div className="w-full flex items-end justify-center gap-0.5 flex-1">
                            <div
                              className="w-2 rounded-t bg-rose-500/75"
                              style={{
                                height: `${Math.max(
                                  bucket.created_count > 0 ? 18 : 4,
                                  Math.round((bucket.created_count / maxBucket) * 100)
                                )}%`,
                              }}
                            />
                            <div
                              className="w-2 rounded-t bg-emerald-500/80"
                              style={{
                                height: `${Math.max(
                                  bucket.resolved_count > 0 ? 18 : 4,
                                  Math.round((bucket.resolved_count / maxBucket) * 100)
                                )}%`,
                              }}
                            />
                          </div>
                          <span className="font-mono text-[9px] text-[var(--text-muted)] truncate max-w-full">
                            {bucket.label}
                          </span>
                        </div>
                      ))}
                    </div>
                  );
                })()}
                <div className="flex items-center gap-4 text-[10px] font-mono text-[var(--text-muted)]">
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 rounded-sm bg-rose-500/75 inline-block" />
                    {t('ایجادشده', 'Created')}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 rounded-sm bg-emerald-500/80 inline-block" />
                    {t('رفع‌شده', 'Resolved')}
                  </span>
                </div>
              </div>
            ) : (
              <p className="text-[11px] text-[var(--text-muted)]">
                {t('داده‌ای برای روند این بازه زمانی موجود نیست.', 'No incident trend activity recorded in this window.')}
              </p>
            )}

            {incidents.affected_services_summary && incidents.affected_services_summary.length > 0 && (
              <div className="pt-2 border-t border-[var(--border-subtle)] space-y-1.5">
                <span className="text-[10px] font-bold text-[var(--text-muted)] flex items-center gap-1">
                  <Layers className="w-3 h-3 text-sky-500" />
                  <span>{t('سرویس‌های با بیشترین درگیری در رخدادها', 'Services Affected During Incidents')}</span>
                </span>
                <div className="flex flex-wrap gap-2">
                  {incidents.affected_services_summary.slice(0, 6).map((svcItem) => (
                    <span
                      key={svcItem.service_id}
                      className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[10px] tabular-nums"
                    >
                      <strong>{svcItem.service_name}</strong> · active {svcItem.active_incidents_count} · total{' '}
                      {svcItem.impacted_incidents_count}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Service Health Matrix + Dependency Impact Summary */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-extrabold flex items-center gap-2">
              <Server className="w-4 h-4 text-emerald-500" />
              <span>{t('وضعیت سلامت سرویس‌ها', 'Per-Service Operational Health')}</span>
            </h2>
            <Link
              to={`${base}/services`}
              className="inline-flex items-center gap-1 font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap"
            >
              <span>{t('همه سرویس‌ها', 'All Services')}</span>
              <ArrowRight className="w-3.5 h-3.5 rtl:rotate-180" />
            </Link>
          </div>

          {!permissions.services_visible ? (
            <EmptyState
              icon={Lock}
              title={t('دسترسی سرویس‌ها محدود است', 'Service Visibility Restricted')}
              description={t(
                'مجوز service.view برای مشاهده سرویس‌های این سازمان به شما اختصاص داده نشده است.',
                'You do not currently hold service.view access for services in this organization.'
              )}
            />
          ) : services.length === 0 ? (
            <EmptyState
              icon={Server}
              title={t('هیچ سرویس فعالی یافت نشد', 'No Active Services')}
              description={t(
                'برای شروع رصد سلامت و همبستگی رخدادها، اولین سرویس فنی را ثبت کنید.',
                'Register your first service to track telemetry health, alerts, and SLO burn.'
              )}
            />
          ) : (
            <div className="space-y-2.5">
              {services.map((svc) => (
                <div
                  key={svc.id}
                  className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2.5"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-extrabold text-[var(--text-primary)]">{svc.name}</span>
                      <span className="font-mono text-[10px] text-[var(--text-muted)]">
                        {svc.slug}
                      </span>
                      <StatusBadge
                        label={svc.criticality.replace('_', ' ').toUpperCase()}
                        tone={svc.criticality === 'tier_1_critical' ? 'purple' : 'neutral'}
                        mono
                      />
                    </div>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {svc.health_reasons[0] ||
                        t('بدون سیگنال پایش اخیر', 'No recent telemetry signals')}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                      inc:{svc.active_incidents_count} · alt:{svc.active_alerts_count} · err:
                      {svc.error_rate_pct !== null ? `${svc.error_rate_pct}%` : '—'}
                    </span>
                    <Link
                      to={`${base}/observability/${svc.id}`}
                      className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] font-mono text-[10px] font-bold hover:border-emerald-500"
                    >
                      {t('مشاهده‌پذیری', 'Observe')}
                    </Link>
                    <StatusBadge
                      label={svc.health_status.toUpperCase()}
                      tone={toneForHealthStatus(svc.health_status)}
                      dot
                      mono
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Service Dependency Topology Status */}
        <div className="lg:col-span-5 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-extrabold flex items-center gap-2">
              <GitBranch className="w-4 h-4 text-sky-500" />
              <span>{t('وضعیت وابستگی سرویس‌ها', 'Service Dependencies Status')}</span>
            </h2>
            <Link
              to={`${base}/dependencies`}
              className="inline-flex items-center gap-1 font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap"
            >
              <span>{t('گراف وابستگی', 'Dependency Map')}</span>
              <ArrowRight className="w-3.5 h-3.5 rtl:rotate-180" />
            </Link>
          </div>

          {!permissions.dependencies_visible ? (
            <EmptyState
              icon={Lock}
              title={t('دسترسی وابستگی‌ها محدود است', 'Dependencies Restricted')}
              description={t(
                'مجوز dependency.view برای مشاهده یال‌های وابستگی سرویس نیاز است.',
                'You need dependency.view access on services to inspect dependency health.'
              )}
            />
          ) : (
            <>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="block text-[10px] text-[var(--text-muted)]">
                    {t('کل فعال', 'Active Edges')}
                  </span>
                  <span className="font-mono font-extrabold text-sm tabular-nums">
                    {dependencies.total_active}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="block text-[10px] text-[var(--text-muted)]">
                    {t('سالم', 'Healthy')}
                  </span>
                  <span className="font-mono font-extrabold text-sm text-emerald-600 tabular-nums">
                    {dependencies.healthy_edges}
                  </span>
                </div>
                <div className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <span className="block text-[10px] text-[var(--text-muted)]">
                    {t('متاثر از اختلال', 'Impacted')}
                  </span>
                  <span
                    className={`font-mono font-extrabold text-sm tabular-nums ${
                      dependencies.impacted_edges > 0 ? 'text-rose-600 dark:text-rose-400' : ''
                    }`}
                  >
                    {dependencies.impacted_edges}
                  </span>
                </div>
              </div>

              {dependencies.edges.length === 0 ? (
                <p className="text-[11px] text-[var(--text-muted)] py-3">
                  {t(
                    'هنوز یال وابستگی فعالی بین سرویس‌ها ثبت نشده است.',
                    'No active service dependency edges configured yet.'
                  )}
                </p>
              ) : (
                <div className="space-y-2 max-h-64 overflow-y-auto pe-1">
                  {dependencies.edges.map((edge) => (
                    <div
                      key={edge.id}
                      className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0 font-mono text-[11px] truncate">
                        <span className="font-bold">{edge.source_service_name}</span>
                        <span className="text-[var(--text-muted)]"> → </span>
                        <span className="font-bold">{edge.target_service_name}</span>
                        <span className="text-[10px] text-[var(--text-muted)] block">
                          {edge.dependency_type.toUpperCase()} · {edge.protocol.toUpperCase()}
                        </span>
                      </div>
                      <StatusBadge
                        label={edge.is_impacted ? 'IMPACTED' : 'NOMINAL'}
                        tone={edge.is_impacted ? 'warning' : 'success'}
                        mono
                      />
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Active Incidents Queue & Active Alerts Queue */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-rose-500" />
              <span>{t('صف رخدادهای فعال', 'Active Incidents Queue')}</span>
            </h2>
            <Link
              to={`${base}/incidents`}
              className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
            >
              {t('کنسول رخدادها →', 'Incidents Console →')}
            </Link>
          </div>
          {incidents.recent_active.length === 0 ? (
            <p className="text-[11px] text-[var(--text-muted)] py-3">
              {t('هیچ رخداد فعالی وجود ندارد.', 'Zero active incidents in permitted scope.')}
            </p>
          ) : (
            <div className="space-y-2">
              {incidents.recent_active.map((inc) => (
                <div
                  key={inc.id}
                  className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <Link
                      to={`${base}/incidents/${inc.id}`}
                      className="font-bold text-[var(--text-primary)] hover:underline truncate"
                    >
                      {inc.title}
                    </Link>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {inc.priority && (
                        <StatusBadge label={inc.priority} tone="info" mono />
                      )}
                      <StatusBadge
                        label={inc.severity.toUpperCase()}
                        tone={toneFromSeverity(inc.severity)}
                        mono
                      />
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-[var(--text-muted)]">
                    <span>
                      {inc.service_name}
                      {inc.environment_slug ? ` / ${inc.environment_slug}` : ''} · {inc.status}
                    </span>
                    <div className="flex items-center gap-2">
                      {inc.postmortem_status && (
                        <Link
                          to={`${base}/incidents/${inc.id}?tab=postmortem`}
                          className="text-emerald-700 dark:text-emerald-300 underline font-bold"
                        >
                          PIR:{inc.postmortem_status}
                        </Link>
                      )}
                      <span>×{inc.occurrence_count}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold flex items-center gap-2">
              <Bell className="w-4 h-4 text-amber-500" />
              <span>{t('صف هشدارهای فعال', 'Active Alerts Queue')}</span>
            </h2>
            <Link
              to={`${base}/alerts`}
              className="font-bold text-emerald-600 dark:text-emerald-400 hover:underline"
            >
              {t('کنسول هشدارها →', 'Alerts Console →')}
            </Link>
          </div>
          {alerts.recent_active.length === 0 ? (
            <p className="text-[11px] text-[var(--text-muted)] py-3">
              {t('هیچ هشدار فعالی وجود ندارد.', 'Zero active alerts in permitted scope.')}
            </p>
          ) : (
            <div className="space-y-2">
              {alerts.recent_active.map((al) => (
                <div
                  key={al.id}
                  className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <Link
                      to={`${base}/alerts`}
                      className="font-bold text-[var(--text-primary)] hover:underline truncate"
                    >
                      {al.title}
                    </Link>
                    <StatusBadge
                      label={`${al.status.toUpperCase()} · ${al.severity.toUpperCase()}`}
                      tone={toneFromSeverity(al.severity)}
                      mono
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-[var(--text-muted)]">
                    <span>
                      {al.service_name}
                      {al.environment_slug ? ` / ${al.environment_slug}` : ''}
                    </span>
                    <div className="flex items-center gap-2">
                      {al.linked_incident_id && (
                        <Link
                          to={`${base}/incidents/${al.linked_incident_id}`}
                          className="text-emerald-700 dark:text-emerald-300 underline font-bold"
                        >
                          {al.linked_incident_title || t('مشاهده رخداد', 'Linked Incident')}
                        </Link>
                      )}
                      <span>×{al.occurrence_count}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Recent Operational Events Feed */}
      <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold flex items-center gap-2">
            <Clock className="w-4 h-4 text-emerald-500" />
            <span>
              {t(
                `رویدادهای عملیاتی اخیر (${overview.range})`,
                `Recent Operational Events (${overview.range})`
              )}
            </span>
          </h2>
          <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {recentEvents.length} {t('رویداد', 'events')}
          </span>
        </div>

        {recentEvents.length === 0 ? (
          <p className="text-[11px] text-[var(--text-muted)] py-2">
            {t(
              'در این بازه زمانی رویداد رخداد یا هشداری ثبت نشده است.',
              'No incident timeline transitions or alert detections recorded in this window.'
            )}
          </p>
        ) : (
          <div className="space-y-2">
            {recentEvents.map((ev) => (
              <div
                key={ev.id}
                className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
              >
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                  <StatusBadge
                    label={ev.event_type}
                    tone={toneFromSeverity(ev.severity)}
                    mono
                  />
                  <span className="font-semibold text-[var(--text-primary)] truncate">
                    {ev.summary}
                  </span>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">
                    {ev.service_name}
                    {ev.environment_slug ? `/${ev.environment_slug}` : ''}
                  </span>
                </div>
                <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums shrink-0">
                  {ev.occurred_at}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
