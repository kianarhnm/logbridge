/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Download, KeyRound, RefreshCw, ShieldAlert } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  AnalyticsApiError,
  AnalyticsOverviewDto,
  AnalyticsRangePreset,
  downloadOrganizationAnalyticsExport,
  getOrganizationAnalyticsOverview,
} from '../../services/analyticsApiService';
import { loginWithBackendCredentials } from '../../services/authApiService';
import { AuthorizationMeDto, getAuthorizationMe } from '../../services/incidentApiService';
import { ApiServiceSummary, listOrganizationServices } from '../../services/otelApiService';
import { EmptyState } from '../ui/EmptyState';

interface LiveOrgAnalyticsDashboardProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

const RANGE_OPTIONS: Array<{ value: AnalyticsRangePreset; fa: string; en: string }> = [
  { value: '7d', fa: '۷ روز اخیر', en: '7 days' },
  { value: '30d', fa: '۳۰ روز اخیر', en: '30 days' },
  { value: '90d', fa: '۹۰ روز اخیر', en: '90 days' },
  { value: '365d', fa: '۳۶۵ روز اخیر', en: '365 days' },
];

export function formatDurationSeconds(seconds: number | null): string {
  if (seconds === null || Number.isNaN(seconds)) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = seconds / 60;
  if (minutes < 60) return `${minutes.toFixed(1)}m`;
  const hours = minutes / 60;
  if (hours < 48) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

function insightBorderTone(severity: string): string {
  if (severity === 'critical') return 'border-rose-500/40 bg-rose-500/5';
  if (severity === 'warning') return 'border-amber-500/40 bg-amber-500/5';
  return 'border-emerald-500/30 bg-emerald-500/5';
}

function severityBarClass(severity: string): string {
  switch (severity) {
    case 'critical':
      return 'bg-rose-600';
    case 'error':
      return 'bg-rose-400';
    case 'warning':
      return 'bg-amber-500';
    case 'info':
      return 'bg-sky-500';
    default:
      return 'bg-slate-400';
  }
}

export const LiveOrgAnalyticsDashboard: React.FC<LiveOrgAnalyticsDashboardProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken, setApiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [range, setRange] = useState<AnalyticsRangePreset>('30d');
  const [moduleFilter, setModuleFilter] = useState<string>('');
  const [serviceFilter, setServiceFilter] = useState<string>('');

  const [overview, setOverview] = useState<AnalyticsOverviewDto | null>(null);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [exporting, setExporting] = useState<boolean>(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [loginEmail, setLoginEmail] = useState<string>('');
  const [loginPassword, setLoginPassword] = useState<string>('');
  const [loginBusy, setLoginBusy] = useState<boolean>(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  const canExport = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes('analytics.export'))
    : false;

  const loadMetadata = useCallback(async () => {
    const [svcRes, meRes] = await Promise.allSettled([
      listOrganizationServices(orgSlug, clientOptions),
      getAuthorizationMe(orgSlug, clientOptions),
    ]);
    setServices(svcRes.status === 'fulfilled' ? svcRes.value : []);
    setAuthMe(meRes.status === 'fulfilled' ? meRes.value : null);
  }, [orgSlug, clientOptions]);

  const fetchOverview = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const data = await getOrganizationAnalyticsOverview(
        orgSlug,
        {
          range,
          monitoring_module: moduleFilter || undefined,
          service_id: serviceFilter || undefined,
        },
        clientOptions
      );
      setOverview(data);
    } catch (err) {
      setOverview(null);
      if (err instanceof AnalyticsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, range, moduleFilter, serviceFilter, clientOptions]);

  useEffect(() => {
    void loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    void fetchOverview();
  }, [fetchOverview]);

  const handleBackendLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginEmail.trim() || !loginPassword) return;
    setLoginBusy(true);
    setLoginError(null);
    try {
      const res = await loginWithBackendCredentials({
        email: loginEmail.trim(),
        password: loginPassword,
      });
      setApiBearerToken(res.access);
      setLoginPassword('');
      pushToast(t('ورود به بکند با موفقیت انجام شد.', 'Signed in to live backend.'), 'success');
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoginBusy(false);
    }
  };

  const handleExport = async (exportFormat: 'csv' | 'json') => {
    setExporting(true);
    try {
      const file = await downloadOrganizationAnalyticsExport(
        orgSlug,
        {
          range,
          monitoring_module: moduleFilter || undefined,
          service_id: serviceFilter || undefined,
        },
        exportFormat,
        clientOptions
      );
      const blob = new Blob([file.content], { type: file.mimeType });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = file.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      pushToast(
        exportFormat === 'json'
          ? t('گزارش JSON دانلود شد.', 'Analytics JSON exported.')
          : t('گزارش CSV دانلود شد.', 'Analytics CSV exported.'),
        'success'
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      pushToast(msg, 'warning');
    } finally {
      setExporting(false);
    }
  };

  const trendMax = useMemo(() => {
    if (!overview?.trend.series.length) return 1;
    return Math.max(1, ...overview.trend.series.map((p) => p.total_count));
  }, [overview]);

  return (
    <div className="space-y-5">
      {/* Operational Intelligence Toolbar */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
            {RANGE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => setRange(opt.value)}
                className={`px-3 py-1.5 font-mono text-xs font-bold cursor-pointer transition-colors ${
                  range === opt.value
                    ? 'bg-emerald-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {lang === 'fa' ? opt.fa : opt.en}
              </button>
            ))}
          </div>

          <select
            aria-label={t('فیلتر ماژول', 'Module filter')}
            value={moduleFilter}
            onChange={(e) => setModuleFilter(e.target.value)}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
          >
            <option value="">{t('همه ۶ ماژول پایش', 'All 6 Monitoring Modules')}</option>
            {CANONICAL_MODULES.map((m) => (
              <option key={m.id} value={m.id}>
                {m.shortTitle[lang]}
              </option>
            ))}
          </select>

          <select
            aria-label={t('فیلتر سرویس', 'Service filter')}
            value={serviceFilter}
            onChange={(e) => setServiceFilter(e.target.value)}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
          >
            <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void fetchOverview()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>

          {canExport && (
            <>
              <button
                type="button"
                onClick={() => void handleExport('csv')}
                disabled={exporting || !overview}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{exporting ? t('در حال خروجی...', 'Exporting...') : t('خروجی CSV', 'Export CSV')}</span>
              </button>
              <button
                type="button"
                onClick={() => void handleExport('json')}
                disabled={exporting || !overview}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{t('خروجی JSON', 'Export JSON')}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Explicit Auth / Permission / Transport Error States (Zero Silent Demo Fallback) */}
      {errorMessage && (
        <div
          role="alert"
          className="p-5 rounded-xl border border-rose-500/40 bg-rose-500/5 space-y-4 text-xs"
        >
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="w-4 h-4 text-rose-500 mt-0.5 shrink-0" />
              <div className="space-y-1">
                <p className="font-bold text-rose-700 dark:text-rose-300">
                  {errorStatus === 401
                    ? t('احراز هویت برای مشاهده تحلیل زنده لازم است', 'Backend Authentication Required')
                    : errorStatus === 403
                      ? t('عدم مجوز analytics.view در این سازمان', 'Permission Denied (analytics.view required)')
                      : t('خطا در دریافت داده‌های تحلیل عملیاتی', 'Failed to Load Operational Intelligence')}
                </p>
                <p className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {errorStatus ? `HTTP ${errorStatus} · ` : ''}
                  {errorMessage}
                </p>
              </div>
            </div>
            {onSwitchToDemo && (
              <button
                type="button"
                onClick={onSwitchToDemo}
                className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
              >
                {t('نمایش محیط دمو', 'Open Demo Sandbox')}
              </button>
            )}
          </div>

          {errorStatus === 401 && (
            <form onSubmit={handleBackendLogin} className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-2 border-t border-rose-500/20">
              <input
                type="email"
                required
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                placeholder="email@company.com"
                className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-xs"
              />
              <input
                type="password"
                required
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder={t('رمز عبور حساب بکند', 'Backend account password')}
                className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-xs"
              />
              <button
                type="submit"
                disabled={loginBusy}
                className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
              >
                <KeyRound className="w-3.5 h-3.5" />
                <span>{loginBusy ? t('در حال ورود...', 'Signing in...') : t('ورود به بکند', 'Sign In')}</span>
              </button>
              {loginError && (
                <p className="sm:col-span-3 text-[11px] text-rose-600 font-mono">{loginError}</p>
              )}
            </form>
          )}
        </div>
      )}

      {/* Loading Skeleton */}
      {loading && !overview && (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {[0, 1, 2, 3, 4, 5].map((idx) => (
            <div
              key={idx}
              className="h-24 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      )}

      {/* Analytics Overview */}
      {overview && (
        <>
          {/* Primary KPI Strip (6 Metrics, 1px hairline borders, tabular-nums) */}
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                {t('کل رخدادها', 'Total Incidents')}
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums mt-1">
                {overview.summary.total_incidents}
              </p>
              <p className="text-[11px] font-mono tabular-nums text-[var(--text-secondary)] mt-1">
                {overview.summary.total_alert_occurrences} {t('وقوع هشدار', 'alert hits')}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                {t('رخدادهای باز', 'Active Backlog')}
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums text-rose-600 dark:text-rose-400 mt-1">
                {overview.summary.active_incidents}
              </p>
              <p className="text-[11px] font-mono tabular-nums text-[var(--text-secondary)] mt-1">
                {overview.summary.active_alerts_count} {t('هشدار فعال', 'active alerts')}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                MTTA
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums mt-1">
                {formatDurationSeconds(overview.summary.mtta_seconds)}
              </p>
              <p className="text-[11px] text-[var(--text-secondary)] mt-1">
                {t('میانگین تایید اولیه', 'Mean time to ack')}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                MTTR
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums text-emerald-600 dark:text-emerald-400 mt-1">
                {formatDurationSeconds(overview.summary.mttr_seconds)}
              </p>
              <p className="text-[11px] text-[var(--text-secondary)] mt-1">
                {t('میانگین رفع رخداد', 'Mean time to resolve')}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                {t('نرخ رفع', 'Resolution Rate')}
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums mt-1">
                {overview.summary.resolution_rate_pct}%
              </p>
              <p className="text-[11px] font-mono tabular-nums text-[var(--text-secondary)] mt-1">
                {overview.summary.resolved_incidents + overview.summary.closed_incidents}{' '}
                {t('رفع/بسته', 'resolved/closed')}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <p className="text-[11px] uppercase tracking-wider text-[var(--text-muted)] font-semibold">
                {t('پوشش دانش', 'Knowledge Reuse')}
              </p>
              <p className="text-2xl font-mono font-extrabold tabular-nums text-emerald-600 dark:text-emerald-400 mt-1">
                {overview.summary.knowledge_reuse_rate_pct}%
              </p>
              <p className="text-[11px] font-mono tabular-nums text-[var(--text-secondary)] mt-1">
                {overview.summary.knowledge_articles_count} {t('مقاله دانش', 'KB articles')} ·{' '}
                {overview.summary.escalated_collaborations_count} {t('همکاری', 'esc')}
              </p>
            </div>
          </div>

          {overview.summary.total_incidents === 0 ? (
            <EmptyState
              title={t('رخدادی در این بازه ثبت نشده است', 'No Incidents Recorded in Selected Window')}
              description={t(
                'در بازه زمانی و فیلترهای انتخاب‌شده رخداد فعالی وجود ندارد. بازه زمانی را گسترش دهید یا فیلتر ماژول/سرویس را پاک کنید.',
                'No operational incidents matched the active filters during this time window. Expand the date range or clear filters to inspect historical periods.'
              )}
            />
          ) : (
            <>
              {/* Incident Trend Chart + Severity/Status Distribution */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-7 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-extrabold">
                        {t('روند زمانی رخدادها', 'Incident Trend Series')}
                      </h3>
                      <p className="text-[11px] text-[var(--text-secondary)] font-mono">
                        {overview.trend.bucket.toUpperCase()} · {overview.trend.series.length}{' '}
                        {t('بازه', 'buckets')}
                      </p>
                    </div>
                    <div className="flex items-center gap-3 text-[11px] text-[var(--text-secondary)]">
                      <span className="inline-flex items-center gap-1.5">
                        <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" />
                        {t('کل رخداد', 'Total')}
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <span className="w-2.5 h-2.5 rounded-sm bg-rose-500 inline-block" />
                        {t('بحرانی/خطا', 'Critical/Error')}
                      </span>
                    </div>
                  </div>

                  <div className="h-44 flex items-end gap-1 pt-2 border-b border-[var(--border-subtle)] pb-2 overflow-x-auto">
                    {overview.trend.series.map((pt) => {
                      const totalH = Math.max(
                        pt.total_count > 0 ? 10 : 2,
                        Math.round((pt.total_count / trendMax) * 100)
                      );
                      const critH = Math.round((pt.critical_error_count / trendMax) * 100);
                      const labelDate = pt.period_start.slice(5, 10);
                      return (
                        <div
                          key={pt.period_start}
                          className="flex-1 min-w-[14px] h-full flex flex-col justify-end items-center gap-1 group"
                          title={`${pt.period_start.slice(0, 10)}: ${pt.total_count} total, ${pt.critical_error_count} critical/error, ${pt.resolved_count} resolved`}
                        >
                          <div className="w-full max-w-[20px] h-full flex flex-col justify-end relative bg-[var(--bg-surface)] rounded-t">
                            <div
                              className="w-full bg-emerald-500/80 rounded-t transition-all"
                              style={{ height: `${totalH}%` }}
                            />
                            {critH > 0 && (
                              <div
                                className="w-full bg-rose-500 absolute bottom-0 left-0 rounded-t"
                                style={{ height: `${critH}%` }}
                              />
                            )}
                          </div>
                          <span className="text-[9px] font-mono tabular-nums text-[var(--text-muted)]">
                            {labelDate}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="lg:col-span-5 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
                  <h3 className="text-sm font-extrabold">
                    {t('تفکیک شدت و وضعیت', 'Severity & Lifecycle Breakdown')}
                  </h3>
                  <div className="space-y-2.5 text-xs">
                    {overview.by_severity.map((sev) => (
                      <div key={sev.severity} className="space-y-1">
                        <div className="flex justify-between font-mono tabular-nums">
                          <span className="uppercase font-semibold">{sev.severity}</span>
                          <span>
                            {sev.count} · {sev.share_pct}%
                          </span>
                        </div>
                        <div className="h-1.5 rounded-full bg-[var(--bg-surface)] overflow-hidden">
                          <div
                            className={`h-full ${severityBarClass(sev.severity)}`}
                            style={{ width: `${sev.share_pct}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-mono tabular-nums text-[var(--text-secondary)]">
                    {overview.by_status.map((st) => (
                      <span key={st.status}>
                        {st.status}: <strong className="text-[var(--text-primary)]">{st.count}</strong>
                      </span>
                    ))}
                  </div>
                </div>
              </div>

              {/* 6-Module Distribution & Deterministic Operational Insights */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-6 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <h3 className="text-sm font-extrabold">
                    {t('تحلیل ۶ ماژول پایش', '6-Module Operational Distribution')}
                  </h3>
                  <div className="space-y-2.5 text-xs">
                    {overview.by_module.map((mod) => {
                      const meta = CANONICAL_MODULES.find((m) => m.id === mod.module);
                      return (
                        <div key={mod.module} className="space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold">
                              {meta ? meta.shortTitle[lang] : mod.module}
                            </span>
                            <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                              {mod.incident_count} ({mod.share_pct}%) · MTTR{' '}
                              {formatDurationSeconds(mod.avg_mttr_seconds)}
                            </span>
                          </div>
                          <div className="h-1.5 rounded-full bg-[var(--bg-surface)] overflow-hidden">
                            <div
                              className="h-full bg-emerald-500"
                              style={{ width: `${mod.share_pct}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="lg:col-span-6 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <h3 className="text-sm font-extrabold">
                    {t('بینش‌های عملیاتی قطعی', 'Deterministic Operational Insights')}
                  </h3>
                  <div className="space-y-2.5 text-xs">
                    {overview.insights.map((ins) => (
                      <div
                        key={ins.code}
                        className={`p-3.5 rounded-lg border space-y-1 ${insightBorderTone(ins.severity)}`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold">{ins.title}</span>
                          <span className="font-mono text-[11px] font-bold tabular-nums">
                            {ins.metric_value}
                          </span>
                        </div>
                        <p className="text-[var(--text-secondary)]">{ins.summary}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Top Impacted Services Table & Recurring Correlation Patterns */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-7 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3 overflow-x-auto">
                  <h3 className="text-sm font-extrabold">
                    {t('پراثرترین سرویس‌ها', 'Top Impacted Services')}
                  </h3>
                  {overview.top_services.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">
                      {t('سرویسی در این بازه ثبت نشده است.', 'No impacted services in window.')}
                    </p>
                  ) : (
                    <table className="w-full text-xs text-left border-collapse">
                      <thead>
                        <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] text-[11px]">
                          <th className="py-2 pe-3 font-semibold">{t('سرویس', 'Service')}</th>
                          <th className="py-2 pe-3 font-semibold">{t('رخداد', 'Incidents')}</th>
                          <th className="py-2 pe-3 font-semibold">{t('بحرانی', 'Critical')}</th>
                          <th className="py-2 pe-3 font-semibold">{t('وقوع', 'Hits')}</th>
                          <th className="py-2 font-semibold">MTTR</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                        {overview.top_services.map((svc) => (
                          <tr key={svc.service_id}>
                            <td className="py-2 pe-3 font-sans font-semibold">
                              {svc.service_name}{' '}
                              <span className="font-mono text-[11px] text-[var(--text-muted)]">
                                · {svc.service_slug}
                              </span>
                            </td>
                            <td className="py-2 pe-3 font-bold">{svc.incident_count}</td>
                            <td className="py-2 pe-3 text-rose-600 dark:text-rose-400">
                              {svc.critical_count}
                            </td>
                            <td className="py-2 pe-3">{svc.total_occurrences}</td>
                            <td className="py-2">{formatDurationSeconds(svc.avg_mttr_seconds)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                <div className="lg:col-span-5 p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <h3 className="text-sm font-extrabold">
                    {t('الگوهای تکرارشونده رخداد', 'Recurring Incident Patterns')}
                  </h3>
                  {overview.recurring_patterns.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">
                      {t(
                        'الگوی تکرارشونده‌ای در این بازه شناسایی نشد.',
                        'No recurring correlated patterns detected in this window.'
                      )}
                    </p>
                  ) : (
                    <div className="space-y-2.5 text-xs">
                      {overview.recurring_patterns.map((pat) => (
                        <div
                          key={`${pat.correlation_key}-${pat.service_slug}`}
                          className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold truncate">{pat.title}</span>
                            <span className="font-mono text-[11px] font-bold text-amber-600 dark:text-amber-400 shrink-0 tabular-nums">
                              {pat.total_occurrences} {t('وقوع', 'hits')}
                            </span>
                          </div>
                          <p className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                            {pat.service_name} · {pat.monitoring_module} · {pat.incident_count}{' '}
                            {t('رخداد', 'incidents')}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
};
