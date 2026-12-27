/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  Info,
  RefreshCw,
  ShieldCheck,
  Target,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { PageHeader } from '../ui/PageHeader';
import { listOrganizationServices, type ApiServiceSummary } from '../../services/otelApiService';
import {
  ActionEffectivenessPageDto,
  ActionEffectivenessStatus,
  OrgReliabilityOverviewDto,
  ReliabilityApiError,
  ReliabilityReviewDto,
  ReliabilityReviewEntryDto,
  getOrgReliabilityOverview,
  getReliabilityReview,
  listActionEffectiveness,
} from '../../services/reliabilityApiService';

interface LiveReliabilityDashboardProps {
  orgSlug: string;
}

type DashboardTab = 'overview' | 'review';
const PAGE_LIMIT = 10;

function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return `${value.toFixed(1)}%`;
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '—';
  if (seconds < 60) return `${seconds}s`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs}h ${mins % 60}m`;
  const days = Math.floor(hrs / 24);
  return `${days}d ${hrs % 24}h`;
}

function formatTs(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

function effBadgeTone(status: ActionEffectivenessStatus): string {
  switch (status) {
    case 'recurrence_after_verification':
      return 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30';
    case 'recurrence_after_completion':
      return 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/30';
    case 'no_observed_recurrence_after_verification':
      return 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30';
    default:
      return 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30';
  }
}

export const LiveReliabilityDashboard: React.FC<LiveReliabilityDashboardProps> = ({ orgSlug }) => {
  const { t, lang } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({
      bearerToken: apiBearerToken.trim() || undefined,
    }),
    [apiBearerToken]
  );

  const [activeTab, setActiveTab] = useState<DashboardTab>('overview');
  const [windowDays, setWindowDays] = useState<number>(30);
  const [obsWindowDays, setObsWindowDays] = useState<number>(30);
  const [serviceId, setServiceId] = useState<string>('');
  const [effFilter, setEffFilter] = useState<ActionEffectivenessStatus | ''>('');
  const [offset, setOffset] = useState<number>(0);

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [overview, setOverview] = useState<OrgReliabilityOverviewDto | null>(null);
  const [effPage, setEffPage] = useState<ActionEffectivenessPageDto | null>(null);
  const [review, setReview] = useState<ReliabilityReviewDto | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadSeqRef = useRef<number>(0);

  useEffect(() => {
    setOffset(0);
  }, [orgSlug, windowDays, obsWindowDays, serviceId, effFilter]);

  useEffect(() => {
    let active = true;
    listOrganizationServices(orgSlug, clientOptions)
      .then((res) => {
        if (active) setServices(Array.isArray(res) ? res : []);
      })
      .catch(() => {
        if (active) setServices([]);
      });
    return () => {
      active = false;
    };
  }, [orgSlug, clientOptions]);

  const loadAll = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      if (activeTab === 'overview') {
        const [ov, page] = await Promise.all([
          getOrgReliabilityOverview(
            orgSlug,
            {
              window_days: windowDays,
              observation_window_days: obsWindowDays,
              service_id: serviceId || undefined,
            },
            clientOptions
          ),
          listActionEffectiveness(
            orgSlug,
            {
              window_days: windowDays,
              observation_window_days: obsWindowDays,
              service_id: serviceId || undefined,
              effectiveness_status: effFilter || undefined,
              limit: PAGE_LIMIT,
              offset,
            },
            clientOptions
          ),
        ]);
        if (seq !== loadSeqRef.current) return;
        setOverview(ov);
        setEffPage(page);
      } else {
        const rev = await getReliabilityReview(
          orgSlug,
          {
            window_days: windowDays,
            observation_window_days: obsWindowDays,
            service_id: serviceId || undefined,
          },
          clientOptions
        );
        if (seq !== loadSeqRef.current) return;
        setReview(rev);
        setOverview(rev.overview);
      }
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(
        err instanceof ReliabilityApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : String(err)
      );
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [activeTab, orgSlug, windowDays, obsWindowDays, serviceId, effFilter, offset, clientOptions]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const effLabel = (status: ActionEffectivenessStatus): string => {
    switch (status) {
      case 'recurrence_after_verification':
        return t('تکرار پس از راستی‌آزمایی', 'Recurrence After Verification');
      case 'recurrence_after_completion':
        return t('تکرار پس از تکمیل', 'Recurrence After Completion');
      case 'no_observed_recurrence_after_verification':
        return t('عدم مشاهده تکرار پس از راستی‌آزمایی', 'No Observed Recurrence After Verification');
      case 'insufficient_observation_period':
        return t('دوره مشاهده ناکافی', 'Insufficient Observation Period');
      default:
        return t('اثربخشی نامشخص', 'Effectiveness Unknown');
    }
  };

  const renderReviewEntryList = (items: ReliabilityReviewEntryDto[], emptyText: string) => {
    if (items.length === 0) {
      return (
        <div className="p-3 rounded-lg border border-dashed border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
          {emptyText}
        </div>
      );
    }
    return (
      <div className="space-y-2">
        {items.map((entry) => (
          <div
            key={entry.incident_id}
            className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] flex flex-wrap items-start justify-between gap-2"
          >
            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-xs">{entry.title}</span>
                <span className="px-1.5 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[10px] font-semibold">
                  {entry.service_name}
                </span>
                <span
                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                    entry.is_human_confirmed
                      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                      : 'bg-amber-500/15 text-amber-800 dark:text-amber-300'
                  }`}
                >
                  {entry.is_human_confirmed
                    ? t('تأییدشده توسط اپراتور', 'Operator Confirmed')
                    : t('مشاهده سیستمی', 'System Observation')}
                </span>
              </div>
              {entry.reasons.length > 0 && (
                <p className="text-[11px] text-[var(--text-secondary)]">{entry.reasons[0]}</p>
              )}
              <div className="text-[10px] text-[var(--text-muted)] font-mono" dir="ltr">
                {formatTs(entry.first_detected_at)} · {entry.incident_id}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <Link
                to={entry.recurrence_url}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold"
              >
                <span>{t('تکرار', 'Recurrence')}</span>
                <ExternalLink className="w-3 h-3" />
              </Link>
              <Link
                to={entry.investigation_url}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold"
              >
                <span>{t('شواهد', 'Evidence')}</span>
                <ExternalLink className="w-3 h-3" />
              </Link>
              <Link
                to={entry.action_items_url}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold"
              >
                <span>{t('اقدامات', 'Actions')}</span>
                <ExternalLink className="w-3 h-3" />
              </Link>
            </div>
          </div>
        ))}
      </div>
    );
  };

  return (
    <div dir={lang === 'fa' ? 'rtl' : 'ltr'} className="space-y-5">
      <PageHeader
        title={t('هوش قابلیت اطمینان و تحلیل تکرار', 'Reliability Intelligence & Recurrence')}
        subtitle={t(
          'بررسی شواهد محور تکرار رخدادها و مشاهدات اثربخشی اقدامات اصلاحی در سطح سازمان و سرویس.',
          'Evidence-based incident recurrence patterns and corrective action effectiveness observations.'
        )}
        actions={
          <button
            type="button"
            onClick={() => void loadAll()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        }
      />

      {/* Tabs + Filters */}
      <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setActiveTab('overview')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold cursor-pointer ${
              activeTab === 'overview'
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-surface)] text-[var(--text-secondary)]'
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            <span>{t('نمای کلی و تحلیل‌ها', 'Overview & Analytics')}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('review')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold cursor-pointer ${
              activeTab === 'review'
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-surface)] text-[var(--text-secondary)]'
            }`}
          >
            <ClipboardCheck className="w-3.5 h-3.5" />
            <span>{t('مرور قابلیت اطمینان (۷ پرسش)', 'Reliability Review (7 Questions)')}</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('بازه زمانی', 'Time window')}
            value={windowDays}
            onChange={(e) => setWindowDays(Number(e.target.value))}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold"
          >
            <option value={7}>{t('۷ روز گذشته', 'Last 7 days')}</option>
            <option value={14}>{t('۱۴ روز گذشته', 'Last 14 days')}</option>
            <option value={30}>{t('۳۰ روز گذشته', 'Last 30 days')}</option>
            <option value={60}>{t('۶۰ روز گذشته', 'Last 60 days')}</option>
            <option value={90}>{t('۹۰ روز گذشته', 'Last 90 days')}</option>
            <option value={180}>{t('۱۸۰ روز گذشته', 'Last 180 days')}</option>
          </select>

          <select
            aria-label={t('بازه مشاهده اثربخشی', 'Observation window')}
            value={obsWindowDays}
            onChange={(e) => setObsWindowDays(Number(e.target.value))}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold"
          >
            <option value={7}>{t('مشاهده ۷ روز', '7d Observation')}</option>
            <option value={14}>{t('مشاهده ۱۴ روز', '14d Observation')}</option>
            <option value={30}>{t('مشاهده ۳۰ روز', '30d Observation')}</option>
            <option value={60}>{t('مشاهده ۶۰ روز', '60d Observation')}</option>
            <option value={90}>{t('مشاهده ۹۰ روز', '90d Observation')}</option>
          </select>

          <select
            aria-label={t('فیلتر سرویس', 'Service filter')}
            value={serviceId}
            onChange={(e) => setServiceId(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold"
          >
            <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
            {services.map((svc) => (
              <option key={svc.id} value={svc.id}>
                {svc.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Error */}
      {error && (
        <div
          role="alert"
          className="p-4 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 flex flex-wrap items-center justify-between gap-2 text-xs"
        >
          <span className="font-semibold">{error}</span>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="px-3 py-1.5 rounded-lg border border-rose-500/40 font-bold cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        </div>
      )}

      {/* Loading */}
      {loading && !overview && (
        <div className="p-8 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-xs text-[var(--text-muted)]">
          {t('در حال محاسبه شاخص‌های قابلیت اطمینان...', 'Loading reliability metrics...')}
        </div>
      )}

      {/* Statistical Reliability / Truncation Banner */}
      {overview && !overview.is_statistically_reliable && overview.reliability_warning && (
        <div
          data-testid="reliability-warning-banner"
          className="p-3 rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 flex items-start gap-2 text-xs"
        >
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">
              {t('هشدار اعتبار آماری', 'Statistical Reliability Notice')}
            </div>
            <p className="text-[11px]">{overview.reliability_warning}</p>
          </div>
        </div>
      )}

      {/* OVERVIEW TAB */}
      {activeTab === 'overview' && overview && (
        <div className="space-y-5 text-xs">
          {/* Metric Cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[11px] text-[var(--text-muted)]">{t('کل رخدادها', 'Total Incidents')}</div>
              <div className="text-2xl font-extrabold font-mono mt-1">{overview.metrics.total_incidents}</div>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-emerald-500/25">
              <div className="text-[11px] text-[var(--text-muted)]">{t('تکرار تأییدشده', 'Confirmed Recurring')}</div>
              <div className="text-2xl font-extrabold font-mono text-emerald-700 dark:text-emerald-300 mt-1">
                {overview.metrics.confirmed_recurring_count}
              </div>
              <div className="text-[11px] font-mono text-[var(--text-muted)]">
                {t('نرخ:', 'Rate:')} {formatPct(overview.metrics.recurrence_rate_pct)}
              </div>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-amber-500/25">
              <div className="text-[11px] text-[var(--text-muted)]">{t('کاندیدای احتمالی', 'Potential Candidates')}</div>
              <div className="text-2xl font-extrabold font-mono text-amber-700 dark:text-amber-300 mt-1">
                {overview.metrics.potential_recurring_count}
              </div>
              <div className="text-[11px] font-mono text-[var(--text-muted)]">
                {t('نرخ:', 'Rate:')} {formatPct(overview.metrics.potential_recurrence_rate_pct)}
              </div>
            </div>
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[11px] text-[var(--text-muted)]">{t('میانگین فاصله تکرار', 'Avg Recurrence Interval')}</div>
              <div dir="ltr" className="text-2xl font-extrabold font-mono mt-1">
                {formatDuration(overview.metrics.avg_time_between_recurrences_seconds)}
              </div>
              <div className="text-[11px] font-mono text-[var(--text-muted)]" dir="ltr">
                {t('میانه:', 'Median:')} {formatDuration(overview.metrics.median_time_between_recurrences_seconds)}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[11px] text-[var(--text-muted)]">{t('اقدامات تکمیل‌شده', 'Completed Actions')}</div>
              <div className="text-xl font-extrabold font-mono mt-1">{overview.metrics.completed_actions_count}</div>
            </div>
            <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[11px] text-[var(--text-muted)]">{t('اقدامات راستی‌آزمایی‌شده', 'Verified Actions')}</div>
              <div className="text-xl font-extrabold font-mono mt-1">{overview.metrics.verified_actions_count}</div>
            </div>
            <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-rose-500/25">
              <div className="text-[11px] text-[var(--text-muted)]">{t('تکرار پس از اقدام', 'Followed by Recurrence')}</div>
              <div className="text-xl font-extrabold font-mono text-rose-700 dark:text-rose-300 mt-1">
                {overview.metrics.actions_followed_by_recurrence}
              </div>
            </div>
            <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-emerald-500/25">
              <div className="text-[11px] text-[var(--text-muted)]">
                {t('راستی‌آزمایی‌شده بدون تکرار مشاهده‌شده', 'Verified w/ No Observed Recurrence')}
              </div>
              <div className="text-xl font-extrabold font-mono text-emerald-700 dark:text-emerald-300 mt-1">
                {overview.metrics.verified_actions_no_observed_recurrence}
              </div>
            </div>
          </div>

          {/* Most Frequently Affected Services + Repeated Categories */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-extrabold flex items-center gap-2">
                <Activity className="w-4 h-4 text-emerald-600" />
                <span>{t('سرویس‌های پرتکرار', 'Most Frequently Affected Services')}</span>
              </h3>
              {overview.most_frequently_affected_services.length === 0 ? (
                <p className="text-[var(--text-muted)]">
                  {t('هیچ رخدادی در این بازه زمانی یافت نشد.', 'No incidents found in this time window.')}
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[11px]">
                    <thead>
                      <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] text-start">
                        <th className="py-2 text-start font-semibold">{t('سرویس', 'Service')}</th>
                        <th className="py-2 text-end font-semibold">{t('کل', 'Total')}</th>
                        <th className="py-2 text-end font-semibold">{t('تأییدشده', 'Confirmed')}</th>
                        <th className="py-2 text-end font-semibold">{t('احتمالی', 'Potential')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.most_frequently_affected_services.map((svc) => (
                        <tr key={svc.service_id} className="border-b border-[var(--border-subtle)]/60">
                          <td className="py-2 font-bold">{svc.service_name}</td>
                          <td className="py-2 text-end font-mono">{svc.incident_count}</td>
                          <td className="py-2 text-end font-mono text-emerald-700 dark:text-emerald-300">
                            {svc.confirmed_recurring_count}
                          </td>
                          <td className="py-2 text-end font-mono text-amber-700 dark:text-amber-300">
                            {svc.potential_recurring_count}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <h3 className="text-sm font-extrabold flex items-center gap-2">
                <Target className="w-4 h-4 text-sky-600" />
                <span>{t('دسته‌بندی‌های تکراری', 'Repeated Categories')}</span>
              </h3>
              {overview.repeated_categories.length === 0 ? (
                <p className="text-[var(--text-muted)]">
                  {t('داده‌ای برای نمایش وجود ندارد.', 'No category data available.')}
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[11px]">
                    <thead>
                      <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                        <th className="py-2 text-start font-semibold">{t('ماژول / شدت', 'Module / Severity')}</th>
                        <th className="py-2 text-end font-semibold">{t('کل', 'Total')}</th>
                        <th className="py-2 text-end font-semibold">{t('تکراری / کاندیدا', 'Recurring / Candidate')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.repeated_categories.map((cat) => (
                        <tr
                          key={`${cat.monitoring_module}-${cat.severity}`}
                          className="border-b border-[var(--border-subtle)]/60"
                        >
                          <td className="py-2 font-mono" dir="ltr">
                            {cat.monitoring_module} · {cat.severity}
                          </td>
                          <td className="py-2 text-end font-mono">{cat.incident_count}</td>
                          <td className="py-2 text-end font-mono">{cat.recurring_or_candidate_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* Careful SLO Context (only when available) */}
          {overview.slo_context.available && (
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-sky-500/25 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-extrabold flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-sky-600" />
                  <span>{t('بافت SLO (برگرفته از ماژول SLO)', 'SLO Context (Reused from SLO Intelligence)')}</span>
                </h3>
                <Link
                  to={`/org/${orgSlug}/slos`}
                  className="inline-flex items-center gap-1 text-[11px] font-bold text-sky-700 dark:text-sky-300"
                >
                  <span>{t('مشاهده SLOها', 'Open SLOs')}</span>
                  <ExternalLink className="w-3 h-3" />
                </Link>
              </div>
              <p className="text-[11px] text-[var(--text-muted)]">{overview.slo_context.note}</p>
            </div>
          )}

          {/* Action Effectiveness Observations Table (paginated) */}
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-extrabold">
                  {t('مشاهدات اثربخشی اقدامات اصلاحی (L4)', 'Corrective Action Effectiveness Observations')}
                </h3>
                <p className="text-[11px] text-[var(--text-muted)]">
                  {t(
                    'هم‌زمانی یا توالی زمانی، اثبات علیت قطعی نیست و هرگز وضعیت راستی‌آزمایی تاریخی را تغییر نمی‌دهد.',
                    'Chronological recurrence is an observation, not causal proof, and never alters historical verification records.'
                  )}
                </p>
              </div>
              <select
                aria-label={t('فیلتر وضعیت اثربخشی', 'Effectiveness filter')}
                value={effFilter}
                onChange={(e) => setEffFilter(e.target.value as ActionEffectivenessStatus | '')}
                className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold"
              >
                <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
                <option value="recurrence_after_verification">
                  {t('تکرار پس از راستی‌آزمایی', 'Recurrence After Verification')}
                </option>
                <option value="recurrence_after_completion">
                  {t('تکرار پس از تکمیل', 'Recurrence After Completion')}
                </option>
                <option value="no_observed_recurrence_after_verification">
                  {t('عدم مشاهده تکرار پس از راستی‌آزمایی', 'No Observed Recurrence')}
                </option>
                <option value="insufficient_observation_period">
                  {t('دوره مشاهده ناکافی', 'Insufficient Observation')}
                </option>
                <option value="effectiveness_unknown">{t('نامشخص', 'Unknown')}</option>
              </select>
            </div>

            {!effPage || effPage.results.length === 0 ? (
              <div className="p-4 rounded-lg border border-dashed border-[var(--border-subtle)] text-[var(--text-muted)] text-center">
                {t('هیچ اقدام اصلاحی منطبق با فیلتر یافت نشد.', 'No corrective action items match the selected filter.')}
              </div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-[11px]">
                    <thead>
                      <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                        <th className="py-2 text-start font-semibold">{t('اقدام اصلاحی', 'Action Item')}</th>
                        <th className="py-2 text-start font-semibold">{t('سرویس', 'Service')}</th>
                        <th className="py-2 text-start font-semibold">{t('مشاهده اثربخشی', 'Observation')}</th>
                        <th className="py-2 text-end font-semibold">{t('رخدادهای بعدی', 'Subsequent')}</th>
                        <th className="py-2 text-end font-semibold">{t('لینک', 'Links')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {effPage.results.map((row) => (
                        <tr key={row.action_item_id} className="border-b border-[var(--border-subtle)]/60">
                          <td className="py-2.5 pe-2">
                            <div className="font-bold">{row.title}</div>
                            <div className="text-[10px] text-[var(--text-muted)] font-mono" dir="ltr">
                              {row.status} / {row.verification_status}
                            </div>
                          </td>
                          <td className="py-2.5">{row.service_name}</td>
                          <td className="py-2.5">
                            <span
                              className={`inline-flex px-2 py-0.5 rounded-md border text-[10px] font-bold ${effBadgeTone(
                                row.effectiveness_status
                              )}`}
                            >
                              {effLabel(row.effectiveness_status)}
                            </span>
                          </td>
                          <td className="py-2.5 text-end font-mono">{row.subsequent_related_incidents.length}</td>
                          <td className="py-2.5 text-end whitespace-nowrap">
                            <Link
                              to={`/org/${orgSlug}/incidents/${row.incident_id}?tab=recurrence`}
                              className="text-emerald-700 dark:text-emerald-300 font-bold hover:underline"
                            >
                              {t('تکرار', 'Recurrence')}
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Pagination */}
                <div className="flex items-center justify-between pt-2 text-[11px] text-[var(--text-muted)]">
                  <span>
                    {t('مجموع:', 'Total:')} <strong className="font-mono">{effPage.count}</strong>
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={offset === 0}
                      onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
                      className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                    >
                      {t('قبلی', 'Previous')}
                    </button>
                    <button
                      type="button"
                      disabled={!effPage.has_more}
                      onClick={() => setOffset((prev) => prev + PAGE_LIMIT)}
                      className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
                    >
                      {t('بعدی', 'Next')}
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* RELIABILITY REVIEW TAB (7 Questions) */}
      {activeTab === 'review' && review && (
        <div className="space-y-4 text-xs">
          <div className="p-3.5 rounded-xl bg-sky-500/10 border border-sky-500/30 text-sky-900 dark:text-sky-200 flex items-start gap-2">
            <Info className="w-4 h-4 shrink-0 mt-0.5" />
            <div>
              <div className="font-bold">
                {t('ارزیابی سیستمی مبتنی بر شواهد', 'System-Generated Evidence Assessment')}
              </div>
              <p className="text-[11px]">{review.disclaimer}</p>
            </div>
          </div>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="font-extrabold text-sm">
              {t('۱. کدام رخدادها در حال تکرار هستند؟', '1. Which incidents are recurring?')}
            </h3>
            {renderReviewEntryList(
              review.review_sections.recurring_incidents,
              t('رخداد تکراری یا کاندیدایی در این بازه ثبت نشده است.', 'No recurring or candidate incidents in this window.')
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="font-extrabold text-sm">
              {t('۲. کدام سرویس‌ها به‌صورت مکرر تحت تأثیر قرار گرفته‌اند؟', '2. Which services are repeatedly affected?')}
            </h3>
            {review.review_sections.repeated_services.length === 0 ? (
              <p className="text-[var(--text-muted)]">{t('موردی یافت نشد.', 'None found.')}</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                {review.review_sections.repeated_services.map((s) => (
                  <div key={s.service_id} className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <div className="font-bold">{s.service_name}</div>
                    <div className="text-[11px] text-[var(--text-muted)] font-mono mt-1">
                      total={s.incident_count} · confirmed={s.confirmed_recurring_count} · potential={s.potential_recurring_count}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="font-extrabold text-sm">
              {t('۳. کدام الگوها شواهد کافی پشتیبان دارند؟', '3. Which patterns have sufficient supporting evidence?')}
            </h3>
            {renderReviewEntryList(
              review.review_sections.sufficient_evidence_patterns,
              t('الگویی با شواهد کافی در این بازه شناسایی نشد.', 'No patterns with sufficient evidence found.')
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="font-extrabold text-sm">
              {t('۴. کدام اقدامات اصلاحی تکمیل شده‌اند؟', '4. Which corrective actions were completed?')}
            </h3>
            {review.review_sections.completed_actions.length === 0 ? (
              <p className="text-[var(--text-muted)]">{t('اقدام تکمیل‌شده‌ای یافت نشد.', 'No completed actions found.')}</p>
            ) : (
              <ul className="space-y-1.5">
                {review.review_sections.completed_actions.map((a) => (
                  <li key={a.action_item_id} className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <span className="font-semibold">{a.title}</span>
                    <Link
                      to={`/org/${orgSlug}/incidents/${a.incident_id}?tab=action_items`}
                      className="text-emerald-700 dark:text-emerald-300 font-bold"
                    >
                      {a.service_name} →
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="font-extrabold text-sm flex items-center gap-1.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              <span>{t('۵. کدام اقدامات به‌صورت مستقل راستی‌آزمایی شده‌اند؟', '5. Which actions were independently verified?')}</span>
            </h3>
            {review.review_sections.verified_actions.length === 0 ? (
              <p className="text-[var(--text-muted)]">{t('اقدام راستی‌آزمایی‌شده‌ای یافت نشد.', 'No verified actions found.')}</p>
            ) : (
              <ul className="space-y-1.5">
                {review.review_sections.verified_actions.map((a) => (
                  <li key={a.action_item_id} className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <span className="font-semibold">{a.title}</span>
                    <span dir="ltr" className="text-[10px] font-mono text-[var(--text-muted)]">
                      {formatTs(a.verified_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-rose-500/25 space-y-2.5">
            <h3 className="font-extrabold text-sm text-rose-700 dark:text-rose-300">
              {t(
                '۶. کدام مشکلات پس از اقدام اصلاحی مجدداً تکرار شده‌اند؟',
                '6. Which issues recurred after corrective actions?'
              )}
            </h3>
            {review.review_sections.recurred_after_action.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('تکراری پس از اقدامات اصلاحی مشاهده نشد.', 'No recurrence observed after corrective actions.')}
              </p>
            ) : (
              <ul className="space-y-1.5">
                {review.review_sections.recurred_after_action.map((a) => (
                  <li key={a.action_item_id} className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-rose-500/5 border border-rose-500/20">
                    <div>
                      <div className="font-bold">{a.title}</div>
                      <div className="text-[10px] text-[var(--text-muted)]">{effLabel(a.effectiveness_status)}</div>
                    </div>
                    <Link
                      to={`/org/${orgSlug}/incidents/${a.incident_id}?tab=recurrence`}
                      className="text-rose-700 dark:text-rose-300 font-bold"
                    >
                      {t('بررسی تکرار', 'Inspect Recurrence')} →
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="p-4 rounded-xl bg-[var(--bg-card)] border border-amber-500/25 space-y-2.5">
            <h3 className="font-extrabold text-sm text-amber-800 dark:text-amber-300">
              {t(
                '۷. کدام موارد همچنان نیازمند بررسی انسانی هستند؟',
                '7. Which areas still require human investigation?'
              )}
            </h3>
            {renderReviewEntryList(
              review.review_sections.needs_investigation,
              t('مورد باز نیازمند بررسی انسانی وجود ندارد.', 'No unreviewed items requiring investigation.')
            )}
          </section>
        </div>
      )}
    </div>
  );
};
