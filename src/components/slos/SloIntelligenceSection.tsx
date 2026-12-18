/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, Clock, ShieldAlert, TrendingUp } from 'lucide-react';
import type {
  SloBurnVelocity,
  SloIntelligenceOverviewDto,
  SloOrgTrendPointDto,
  SloRiskTier,
} from '../../services/sloApiService';

interface SloIntelligenceSectionProps {
  orgSlug: string;
  intelligence: SloIntelligenceOverviewDto;
  riskGroupFilter?: '' | 'at_risk' | 'unverified' | 'healthy';
  onInspectSlo: (sloId: string) => void;
  t: (fa: string, en: string) => string;
}

export function formatRiskTierLabel(
  tier: SloRiskTier | undefined,
  t: (fa: string, en: string) => string
): { label: string; toneClass: string } {
  switch (tier) {
    case 'critical':
      return {
        label: t('بحرانی', 'Critical'),
        toneClass: 'text-rose-700 dark:text-rose-300',
      };
    case 'high':
      return {
        label: t('ریسک بالا', 'High Risk'),
        toneClass: 'text-rose-600 dark:text-rose-400',
      };
    case 'elevated':
      return {
        label: t('رو به افزایش', 'Elevated'),
        toneClass: 'text-amber-700 dark:text-amber-300',
      };
    case 'watch':
      return {
        label: t('زیر نظر', 'Watch'),
        toneClass: 'text-amber-700 dark:text-amber-300',
      };
    case 'unverified':
      return {
        label: t('نیازمند داده', 'Unverified'),
        toneClass: 'text-[var(--text-secondary)]',
      };
    case 'archived':
      return {
        label: t('بایگانی', 'Archived'),
        toneClass: 'text-[var(--text-muted)]',
      };
    case 'healthy':
    default:
      return {
        label: t('پایدار', 'Healthy'),
        toneClass: 'text-emerald-700 dark:text-emerald-300',
      };
  }
}

export function formatBurnVelocityLabel(
  velocity: SloBurnVelocity | undefined,
  t: (fa: string, en: string) => string
): string {
  switch (velocity) {
    case 'critical_dual_window':
      return t('سوخت بحرانی دوپنجره‌ای', 'Dual-Window Burn');
    case 'fast_spike':
      return t('جهش سریع کوتاه‌مدت', 'Fast Short Spike');
    case 'slow_sustained':
      return t('سوخت پایدار پنجره', 'Sustained Window Burn');
    case 'normal':
      return t('مصرف طبیعی', 'Within Budget Pace');
    case 'zero_burn':
      return t('بدون خطا (0x)', 'Zero Burn');
    case 'none':
    default:
      return t('بدون داده کافی', 'Unavailable');
  }
}

export function formatHoursToExhaustion(
  hours: number | null | undefined,
  forecastStatus: string | undefined,
  t: (fa: string, en: string) => string
): string {
  if (forecastStatus === 'exhausted' || hours === 0) {
    return t('بودجه تمام شده', 'Exhausted');
  }
  if (hours === null || hours === undefined) {
    return forecastStatus === 'stable'
      ? t('پایدار', 'Stable')
      : '—';
  }
  if (hours < 24) {
    return t(`~${hours.toFixed(1)} ساعت`, `~${hours.toFixed(1)}h left`);
  }
  const days = hours / 24;
  return t(`~${days.toFixed(1)} روز`, `~${days.toFixed(1)}d left`);
}

function OrgReliabilityTrendChart({
  series,
  t,
}: {
  series: SloOrgTrendPointDto[];
  t: (fa: string, en: string) => string;
}) {
  if (series.length === 0) {
    return (
      <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
        {t(
          'هنوز سری روزانه کافی از ارزیابی SLOها برای نمایش روند سازمانی ثبت نشده است.',
          'No multi-day SLO evaluation telemetry is available yet for an organization trend.'
        )}
      </div>
    );
  }

  const width = 580;
  const height = 136;
  const padX = 12;
  const padY = 14;
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;
  const maxConsumed = Math.max(
    100,
    ...series.map((p) => p.avg_consumed_error_budget_pct ?? 0)
  );
  const barW = Math.max(6, Math.floor(plotW / Math.max(series.length, 1)) - 4);

  return (
    <div className="space-y-2">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-36 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
        role="img"
        aria-label="Organization Error Budget Reliability Trend Chart"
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
          const val = pt.avg_consumed_error_budget_pct;
          if (val === null) {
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
          const clamped = Math.max(0, Math.min(maxConsumed, val));
          const barH = Math.max(4, (clamped / maxConsumed) * plotH);
          const y = padY + plotH - barH;
          const fill =
            val >= 100 || pt.breaching_count > 0
              ? '#e11d48'
              : val >= 75
              ? '#d97706'
              : '#10b981';
          return (
            <rect key={pt.date} x={x} y={y} width={barW} height={barH} rx={2} fill={fill}>
              <title>
                {`${pt.date}: Avg Budget Consumed=${val}% across ${pt.slos_reporting} SLO(s) (${pt.breaching_count} breaching)`}
              </title>
            </rect>
          );
        })}
      </svg>
      <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
        <span>{series[0]?.date}</span>
        <span>
          {t(
            'میانگین مصرف روزانه بودجه خطا (خط‌چین = آستانه ۱۰۰٪)',
            'Avg Daily Error Budget Consumption (dashed = 100% pace)'
          )}
        </span>
        <span>{series[series.length - 1]?.date}</span>
      </div>
    </div>
  );
}

export const SloIntelligenceSection: React.FC<SloIntelligenceSectionProps> = ({
  orgSlug,
  intelligence,
  riskGroupFilter = '',
  onInspectSlo,
  t,
}) => {
  const { summary, sli_type_breakdown, risk_queue, service_reliability_rollup, trend_series } =
    intelligence;

  const filteredRiskQueue = React.useMemo(() => {
    if (!riskGroupFilter) return risk_queue;
    return risk_queue.filter((item) => {
      const ds = item.data_status;
      const tier = item.intelligence.risk_tier;
      if (riskGroupFilter === 'at_risk') {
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
      if (riskGroupFilter === 'unverified') {
        return (
          tier === 'unverified' ||
          ds === 'no_data' ||
          ds === 'insufficient_telemetry' ||
          ds === 'unsupported_telemetry' ||
          ds === 'unevaluated'
        );
      }
      if (riskGroupFilter === 'healthy') {
        return tier === 'healthy';
      }
      return true;
    });
  }, [risk_queue, riskGroupFilter]);

  return (
    <div className="space-y-5">
      {/* Trend & SLI Type Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div className="lg:col-span-7 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-bold flex items-center gap-1.5">
              <TrendingUp className="w-4 h-4 text-emerald-600" />
              <span>
                {t(
                  'روند ۱۴ روزه مصرف بودجه خطای سازمان',
                  '14-Day Cross-SLO Error Budget Trend'
                )}
              </span>
            </h3>
            <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
              {t('ارزیابی‌های منقضی:', 'Stale:')}{' '}
              {summary.stale_evaluations_count}
            </span>
          </div>
          <OrgReliabilityTrendChart series={trend_series} t={t} />
        </div>

        <div className="lg:col-span-5 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-xs font-bold">
            {t('تفکیک وضعیت بر اساس نوع SLI', 'Reliability by SLI Category')}
          </h3>
          <div className="divide-y divide-[var(--border-subtle)] text-xs">
            {(['availability', 'error_rate', 'latency'] as const).map((kind) => {
              const row = sli_type_breakdown[kind] || {
                total: 0,
                meeting_objective: 0,
                at_risk: 0,
                unverified: 0,
              };
              const label =
                kind === 'availability'
                  ? t('دسترس‌پذیری', 'Availability')
                  : kind === 'error_rate'
                  ? t('نرخ خطا', 'Error Rate')
                  : t('تاخیر', 'Latency');
              return (
                <div
                  key={kind}
                  className="py-2.5 flex items-center justify-between gap-3 font-mono tabular-nums"
                >
                  <span className="font-sans font-semibold text-[var(--text-primary)]">
                    {label}
                  </span>
                  <div className="flex items-center gap-3 text-[11px]">
                    <span className="text-[var(--text-muted)]">
                      {row.total} {t('کل', 'total')}
                    </span>
                    <span className="text-emerald-700 dark:text-emerald-300">
                      {row.meeting_objective} ok
                    </span>
                    <span className="text-rose-700 dark:text-rose-300">
                      {row.at_risk} risk
                    </span>
                    <span className="text-[var(--text-secondary)]">
                      {row.unverified} unverified
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
          <div className="pt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-[var(--text-muted)] tabular-nums border-t border-[var(--border-subtle)]">
            <span>
              {t('هشدارهای باز SLO:', 'Open SLO Alerts:')}{' '}
              {summary.linked_open_alerts_count}
            </span>
            <span>
              {t('رخدادهای باز مرتبط:', 'Open Correlated Incidents:')}{' '}
              {summary.linked_open_incidents_count}
            </span>
            {(summary.status_transitions_detected ?? 0) > 0 && (
              <span className="text-amber-700 dark:text-amber-300">
                {t('تغییر وضعیت اخیر:', 'Transitions:')}{' '}
                {summary.status_transitions_detected}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Priority Risk & Exhaustion Triage Queue */}
      <div className="rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden">
        <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold flex items-center gap-1.5">
            <ShieldAlert className="w-4 h-4 text-rose-600" />
            <span>
              {t(
                'صف اولویت‌بندی ریسک و پیش‌بینی اتمام بودجه',
                'Reliability Risk & Budget Exhaustion Queue'
              )}
            </span>
          </h3>
          <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {filteredRiskQueue.length}
            {riskGroupFilter ? ` / ${risk_queue.length}` : ''} {t('هدف فعال', 'prioritized SLO(s)')}
          </span>
        </div>

        {filteredRiskQueue.length === 0 ? (
          <div className="p-6 text-center text-xs text-[var(--text-muted)]">
            {t(
              'موردی با فیلترهای فعلی در صف اولویت‌بندی ریسک وجود ندارد.',
              'No SLOs match the active filters in the reliability risk queue.'
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-[var(--bg-surface)] text-[var(--text-muted)] text-[11px]">
                <tr>
                  <th className="text-start px-4 py-2.5 font-semibold">
                    {t('SLO / سرویس', 'SLO / Service')}
                  </th>
                  <th className="text-start px-3 py-2.5 font-semibold">
                    {t('سطح ریسک', 'Risk Tier')}
                  </th>
                  <th className="text-end px-3 py-2.5 font-semibold">SLI</th>
                  <th className="text-end px-3 py-2.5 font-semibold">
                    {t('نرخ سوخت', 'Burn Rate')}
                  </th>
                  <th className="text-end px-3 py-2.5 font-semibold">
                    {t('زمان تا اتمام بودجه', 'Time to Exhaustion')}
                  </th>
                  <th className="text-start px-3 py-2.5 font-semibold">
                    {t('علت / اثر وابستگی', 'Drivers & Triage')}
                  </th>
                  <th className="text-end px-4 py-2.5 font-semibold">
                    {t('اقدام', 'Action')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {filteredRiskQueue.map((item) => {
                  const tierMeta = formatRiskTierLabel(item.intelligence.risk_tier, t);
                  const etaText = formatHoursToExhaustion(
                    item.intelligence.forecast.estimated_hours_to_exhaustion,
                    item.intelligence.forecast.forecast_status,
                    t
                  );
                  return (
                    <tr key={item.slo_id} className="hover:bg-[var(--bg-surface)]">
                      <td className="px-4 py-2.5">
                        <p className="font-bold text-[var(--text-primary)]">{item.slo_name}</p>
                        <p className="text-[11px] text-[var(--text-muted)]">
                          {item.service_name}
                          {item.environment_slug ? ` · ${item.environment_slug}` : ''}
                          {' · '}
                          <span className="font-mono">{item.window_days}d</span>
                        </p>
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <span className={`font-semibold ${tierMeta.toneClass}`}>
                          {tierMeta.label}
                        </span>
                        <span className="block text-[10px] font-mono text-[var(--text-muted)] tabular-nums">
                          Score {item.intelligence.risk_score}/100
                        </span>
                        {item.intelligence.is_stale && (
                          <span className="block text-[10px] font-mono text-amber-700 dark:text-amber-300 tabular-nums">
                            {t('نیازمند ارزیابی مجدد', 'Stale')}
                            {item.intelligence.evaluation_age_minutes !== null
                              ? ` · ${Math.round(item.intelligence.evaluation_age_minutes)}m`
                              : ''}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono tabular-nums whitespace-nowrap">
                        {item.sli_value !== null ? `${item.sli_value.toFixed(3)}%` : '—'}
                        <span className="block text-[10px] text-[var(--text-muted)]">
                          Target {item.target_pct}%
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono tabular-nums whitespace-nowrap">
                        {item.short_window_burn_rate !== null
                          ? `${item.short_window_burn_rate.toFixed(2)}x`
                          : item.burn_rate !== null
                          ? `${item.burn_rate.toFixed(2)}x`
                          : '—'}
                        <span className="block text-[10px] font-sans text-[var(--text-muted)]">
                          {formatBurnVelocityLabel(item.intelligence.burn_velocity, t)}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono tabular-nums whitespace-nowrap">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3 h-3 text-[var(--text-muted)]" />
                          {etaText}
                        </span>
                        {item.intelligence.forecast.is_projection === true && (
                          <span className="block text-[10px] font-sans text-amber-700 dark:text-amber-300">
                            {t('برآورد خطی', 'Projected')}
                          </span>
                        )}
                        {item.intelligence.forecast.is_projection === false &&
                          (item.intelligence.forecast.forecast_status === 'exhausted' ||
                            item.intelligence.forecast.forecast_status === 'stable') && (
                            <span className="block text-[10px] font-sans text-[var(--text-muted)]">
                              {t('مشاهده قطعی', 'Observed')}
                            </span>
                          )}
                      </td>
                      <td className="px-3 py-2.5 max-w-xs space-y-0.5">
                        <p className="text-[11px] text-[var(--text-secondary)] truncate">
                          {item.intelligence.drivers[0] || '—'}
                        </p>
                        {item.intelligence.prioritized_actions &&
                        item.intelligence.prioritized_actions.length > 0 ? (
                          <p className="text-[10px] text-[var(--text-muted)] truncate">
                            <span className="font-mono font-bold text-[var(--text-primary)]">
                              {item.intelligence.prioritized_actions[0].priority}
                            </span>{' '}
                            <span className="font-mono">
                              [{item.intelligence.prioritized_actions[0].rule_code}]
                            </span>{' '}
                            {item.intelligence.prioritized_actions[0].detail}
                          </p>
                        ) : (
                          item.intelligence.recommended_actions[0] && (
                            <p className="text-[10px] text-[var(--text-muted)] truncate">
                              {item.intelligence.recommended_actions[0]}
                            </p>
                          )
                        )}
                        {item.intelligence.reliability_history?.status_changed &&
                          item.intelligence.reliability_history.status_transition && (
                            <p className="text-[10px] font-mono text-amber-700 dark:text-amber-300 truncate">
                              {item.intelligence.reliability_history.status_transition}
                              {item.intelligence.reliability_history.sli_delta !== null
                                ? ` (${item.intelligence.reliability_history.sli_delta >= 0 ? '+' : ''}${item.intelligence.reliability_history.sli_delta.toFixed(3)}%)`
                                : ''}
                            </p>
                          )}
                        {item.intelligence.degraded_upstream_count > 0 && (
                          <p className="text-[10px] text-rose-600 dark:text-rose-400 flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 shrink-0" />
                            <span>
                              {item.intelligence.degraded_upstream_services.join(', ')}
                            </span>
                          </p>
                        )}
                        {item.active_incident_id && (
                          <p className="text-[10px]">
                            <Link
                              to={`/org/${orgSlug}/incidents/${encodeURIComponent(item.active_incident_id)}`}
                              className="font-semibold underline text-rose-700 dark:text-rose-300"
                            >
                              {item.active_incident_title
                                ? `${t('رخداد:', 'Incident:')} ${item.active_incident_title}`
                                : t('مشاهده رخداد مرتبط', 'View Correlated Incident')}
                            </Link>
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-end whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => onInspectSlo(item.slo_id)}
                          className="text-xs font-semibold underline text-emerald-700 dark:text-emerald-300 cursor-pointer"
                        >
                          {t('بررسی جزئیات', 'Inspect')}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Service Reliability Rollup */}
      <div className="rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-hidden">
        <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <h3 className="text-xs font-bold">
            {t('خلاصه قابلیت اطمینان به تفکیک سرویس', 'Service Reliability Rollup')}
          </h3>
          <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
            {service_reliability_rollup.length} {t('سرویس', 'service(s)')}
          </span>
        </div>

        {service_reliability_rollup.length === 0 ? (
          <div className="p-6 text-center text-xs text-[var(--text-muted)]">
            {t('داده‌ای برای نمایش وجود ندارد.', 'No service reliability rollups available.')}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-[var(--bg-surface)] text-[var(--text-muted)] text-[11px]">
                <tr>
                  <th className="text-start px-4 py-2.5 font-semibold">
                    {t('سرویس', 'Service')}
                  </th>
                  <th className="text-start px-3 py-2.5 font-semibold">
                    {t('سلامت سرویس', 'Service Health')}
                  </th>
                  <th className="text-end px-3 py-2.5 font-semibold">
                    {t('وضعیت SLOها', 'SLO Breakdown')}
                  </th>
                  <th className="text-end px-3 py-2.5 font-semibold">
                    {t('بیشترین نرخ سوخت', 'Worst Burn')}
                  </th>
                  <th className="text-end px-3 py-2.5 font-semibold">
                    {t('کمترین بودجه باقیمانده', 'Min Budget Left')}
                  </th>
                  <th className="text-end px-4 py-2.5 font-semibold">
                    {t('رخداد فعال / بالادست', 'Incidents / Upstream')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                {service_reliability_rollup.map((svc) => (
                  <tr key={svc.service_id} className="hover:bg-[var(--bg-surface)]">
                    <td className="px-4 py-2.5 font-sans">
                      <Link
                        to={`/org/${orgSlug}/dependencies?serviceId=${encodeURIComponent(svc.service_id)}`}
                        className="font-bold hover:underline"
                      >
                        {svc.service_name}
                      </Link>
                      <span className="block text-[10px] font-mono text-[var(--text-muted)]">
                        {svc.service_slug}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 font-sans">
                      <span
                        className={
                          svc.health_status === 'degraded'
                            ? 'text-rose-700 dark:text-rose-300 font-semibold'
                            : svc.health_status === 'warning'
                            ? 'text-amber-700 dark:text-amber-300 font-semibold'
                            : svc.health_status === 'healthy'
                            ? 'text-emerald-700 dark:text-emerald-300 font-semibold'
                            : 'text-[var(--text-secondary)]'
                        }
                      >
                        {svc.health_status}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-end text-[11px]">
                      {svc.healthy} ok · {svc.warning} warn · {svc.breaching + svc.exhausted} risk ·{' '}
                      {svc.unverified} unv
                    </td>
                    <td className="px-3 py-2.5 text-end">
                      {svc.worst_burn_rate !== null ? `${svc.worst_burn_rate.toFixed(2)}x` : '—'}
                    </td>
                    <td className="px-3 py-2.5 text-end">
                      {svc.min_remaining_budget_share_pct !== null
                        ? `${svc.min_remaining_budget_share_pct.toFixed(1)}%`
                        : '—'}
                    </td>
                    <td className="px-4 py-2.5 text-end text-[11px]">
                      {svc.active_incidents_count} inc · {svc.degraded_upstream_count} deg up
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
