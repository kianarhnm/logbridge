/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  EyeOff,
  HelpCircle,
  Info,
  Link2,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { StatusBadge, type BadgeTone } from '../ui/StatusBadge';
import {
  associationTone,
  formatUtcTimestamp,
  getAssociationLabel,
  getChangeTypeLabel,
  type ChangeAnalysisHistoryItemDto,
  type ChangeAnalyzePayload,
  type ChangeImpactAnalysisDto,
  type EvidenceEntryDto,
  type MetricDeltaDto,
} from '../../services/changeImpactApiService';

interface ChangeImpactPanelProps {
  analysis: ChangeImpactAnalysisDto | null;
  analysisHistory: ChangeAnalysisHistoryItemDto[];
  selectedAnalysisId: string | null;
  canAnalyze: boolean;
  analyzing: boolean;
  loadingSnapshot: boolean;
  onRunAnalysis: (payload: ChangeAnalyzePayload) => void;
  onSelectAnalysis: (analysisId: string) => void;
  isDemoMode?: boolean;
}

const WINDOW_OPTIONS = [15, 30, 60, 120, 360, 720, 1440];

function formatNumber(val: number | null | undefined, unit: string): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  if (unit === 'events') return Math.round(val).toLocaleString('en-US');
  return `${val}${unit === '%' ? '%' : ` ${unit}`}`;
}

function formatDelta(metric: MetricDeltaDto): string {
  if (metric.delta === null || !Number.isFinite(metric.delta)) return '—';
  const sign = metric.delta > 0 ? '+' : '';
  const unitLabel = metric.unit === '%' ? ' pp' : metric.unit === 'events' ? '' : ` ${metric.unit}`;
  const pctPart =
    metric.delta_pct !== null && Number.isFinite(metric.delta_pct)
      ? ` (${metric.delta_pct > 0 ? '+' : ''}${metric.delta_pct}%)`
      : '';
  return `${sign}${metric.delta}${unitLabel}${pctPart}`;
}

function sloStatusTone(status: string | null | undefined): BadgeTone {
  switch (status) {
    case 'healthy':
      return 'success';
    case 'warning':
      return 'warning';
    case 'breaching':
    case 'exhausted':
      return 'critical';
    default:
      return 'neutral';
  }
}

const TelemetryMetricCard: React.FC<{
  label: string;
  metric?: MetricDeltaDto;
  derivedTag?: string;
  t: (fa: string, en: string) => string;
}> = ({ label, metric, derivedTag, t }) => {
  if (!metric) {
    return (
      <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5">
        <p className="text-[11px] font-bold text-[var(--text-secondary)]">{label}</p>
        <p className="text-xs text-[var(--text-muted)]">{t('داده در دسترس نیست', 'Unavailable')}</p>
      </div>
    );
  }

  const statusToneMap: Record<string, BadgeTone> = {
    comparable: metric.direction === 'degraded' ? 'critical' : metric.direction === 'improved' ? 'success' : 'info',
    partial: 'warning',
    unavailable: 'neutral',
  };

  const statusLabel =
    metric.baseline_status === 'permission_denied' || metric.post_status === 'permission_denied'
      ? t('بدون مجوز', 'Permission denied')
      : metric.status === 'comparable'
      ? t('قابل مقایسه', 'Comparable')
      : metric.status === 'partial'
      ? t('ناقص (یک بازه)', 'Partial')
      : t('ناموجود', 'Unavailable');

  return (
    <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="space-y-0.5 min-w-0">
          <p className="text-[11px] font-extrabold text-[var(--text-primary)] truncate">{label}</p>
          {derivedTag && (
            <p className="text-[10px] text-[var(--text-muted)] leading-tight">{derivedTag}</p>
          )}
        </div>
        <StatusBadge label={statusLabel} tone={statusToneMap[metric.status] || 'neutral'} />
      </div>

      {metric.status === 'unavailable' ? (
        <p className="text-xs text-[var(--text-muted)] py-1">
          {metric.baseline_status === 'permission_denied'
            ? t('دسترسی تله‌متری برای محیط هدف وجود ندارد.', 'Telemetry read access is not granted for target environments.')
            : t('نمونه‌ای در بازه مبنا و پساتغییر ثبت نشده است.', 'No samples observed in baseline or post-change windows.')}
        </p>
      ) : (
        <div className="space-y-1.5">
          <div className="grid grid-cols-2 gap-2 text-[11px]">
            <div className="p-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="block text-[10px] text-[var(--text-muted)]">{t('مبنا', 'Baseline')}</span>
              <span className="font-mono font-bold tabular-nums" dir="ltr">
                {formatNumber(metric.baseline, metric.unit)}
              </span>
            </div>
            <div className="p-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="block text-[10px] text-[var(--text-muted)]">{t('پساتغییر', 'Post-change')}</span>
              <span className="font-mono font-bold tabular-nums" dir="ltr">
                {formatNumber(metric.post, metric.unit)}
              </span>
            </div>
          </div>
          {metric.status === 'comparable' && (
            <div className="flex items-center gap-1 text-[11px] font-mono tabular-nums" dir="ltr">
              {metric.direction === 'degraded' && (
                <TrendingUp className="w-3.5 h-3.5 text-rose-600 shrink-0" />
              )}
              {metric.direction === 'improved' && (
                <TrendingDown className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
              )}
              <span
                className={
                  metric.direction === 'degraded'
                    ? 'font-bold text-rose-600 dark:text-rose-400'
                    : metric.direction === 'improved'
                    ? 'font-bold text-emerald-600 dark:text-emerald-400'
                    : 'text-[var(--text-secondary)]'
                }
              >
                {formatDelta(metric)}
              </span>
            </div>
          )}
          {metric.status === 'partial' && (
            <p className="text-[10px] text-amber-700 dark:text-amber-300">
              {t('فقط یکی از دو بازه دارای داده است؛ اختلاف قابل محاسبه نیست.', 'Only one window had samples; delta cannot be computed.')}
            </p>
          )}
        </div>
      )}
    </div>
  );
};

const EpistemicBucket: React.FC<{
  title: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
  accentClass: string;
  entries: EvidenceEntryDto[];
  emptyText: string;
}> = ({ title, subtitle, icon: Icon, accentClass, entries, emptyText }) => (
  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2.5">
    <div className="flex items-start justify-between gap-2">
      <div className="flex items-start gap-2 min-w-0">
        <Icon className={`w-4 h-4 shrink-0 mt-0.5 ${accentClass}`} />
        <div className="min-w-0">
          <h4 className="text-xs font-extrabold text-[var(--text-primary)]">{title}</h4>
          <p className="text-[10px] text-[var(--text-muted)] leading-snug">{subtitle}</p>
        </div>
      </div>
      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)] shrink-0">
        {entries.length}
      </span>
    </div>
    {entries.length === 0 ? (
      <p className="text-[11px] text-[var(--text-muted)]">{emptyText}</p>
    ) : (
      <ul className="space-y-1.5">
        {entries.map((entry, idx) => (
          <li
            key={`${entry.code}-${idx}`}
            className="text-[11px] text-[var(--text-primary)] leading-relaxed p-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1"
          >
            <p>{entry.message}</p>
            <div className="flex flex-wrap items-center gap-2 text-[10px] text-[var(--text-muted)] font-mono" dir="ltr">
              <span>{entry.source}</span>
              {entry.service_slug && <span>· {entry.service_slug}</span>}
              <span>· {entry.code}</span>
            </div>
          </li>
        ))}
      </ul>
    )}
  </div>
);

export const ChangeImpactPanel: React.FC<ChangeImpactPanelProps> = ({
  analysis,
  analysisHistory,
  selectedAnalysisId,
  canAnalyze,
  analyzing,
  loadingSnapshot,
  onRunAnalysis,
  onSelectAnalysis,
  isDemoMode = false,
}) => {
  const { lang, t } = useUiPreferences();
  const [baselineMinutes, setBaselineMinutes] = useState<number>(
    analysis?.baseline_window_minutes || 60
  );
  const [postMinutes, setPostMinutes] = useState<number>(
    analysis?.post_window_minutes || 60
  );
  const [maxDepth, setMaxDepth] = useState<number>(3);

  useEffect(() => {
    if (analysis) {
      setBaselineMinutes(analysis.baseline_window_minutes);
      setPostMinutes(analysis.post_window_minutes);
    }
  }, [analysis?.id, analysis?.baseline_window_minutes, analysis?.post_window_minutes]);

  const handleSubmitAnalyze = (e: React.FormEvent) => {
    e.preventDefault();
    onRunAnalysis({
      baseline_window_minutes: baselineMinutes,
      post_window_minutes: postMinutes,
      max_depth: maxDepth,
    });
  };

  const telemetry = analysis?.telemetry_comparison;
  const sloImpacts = analysis?.slo_impacts || [];
  const concurrentChanges = analysis?.concurrent_changes || [];

  return (
    <section
      aria-label={t('پنل تحلیل اثر تغییر', 'Change Impact Analysis Panel')}
      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-4 sm:p-5 space-y-5"
    >
      {/* Header + Snapshot selector */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-center gap-2 flex-wrap">
          <Activity className="w-4 h-4 text-emerald-600 shrink-0" />
          <h3 className="text-sm font-extrabold text-[var(--text-primary)]">
            {t('ارزیابی قطعی اثر تغییر', 'Deterministic Impact Analysis')}
          </h3>
          {analysis && (
            <StatusBadge
              label={getAssociationLabel(analysis.association_level, t)}
              tone={associationTone(analysis.association_level)}
              dot
            />
          )}
          {analysis && (
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[var(--bg-panel)] text-[var(--text-secondary)]">
              {analysis.confidence_score !== null
                ? t(
                    `امتیاز اطمینان: ${Math.round(analysis.confidence_score * 100)}٪`,
                    `Confidence: ${Math.round(analysis.confidence_score * 100)}%`
                  )
                : t('شواهد ناکافی', 'Insufficient Evidence')}
            </span>
          )}
        </div>

        {analysisHistory.length > 0 && (
          <label className="flex items-center gap-2 text-[11px]">
            <span className="text-[var(--text-muted)] font-semibold whitespace-nowrap">
              {t('اسنپ‌شات:', 'Snapshot:')}
            </span>
            <select
              aria-label={t('انتخاب اسنپ‌شات تحلیل تاریخی', 'Select historical analysis snapshot')}
              value={selectedAnalysisId || analysis?.id || ''}
              onChange={(e) => onSelectAnalysis(e.target.value)}
              disabled={loadingSnapshot}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] font-mono"
            >
              {analysisHistory.map((item) => (
                <option key={item.id} value={item.id}>
                  {formatUtcTimestamp(item.created_at, 'en')} · {item.baseline_window_minutes}m/{item.post_window_minutes}m · {item.association_level}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {/* Explicit non-causal epistemic banner */}
      <div className="rounded-xl border border-sky-500/30 bg-sky-500/8 px-3.5 py-2.5 flex items-start gap-2.5 text-xs text-sky-900 dark:text-sky-200">
        <Info className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0 mt-0.5" />
        <p className="leading-relaxed">
          {t(
            'توضیح غیرعلّی: این موتور با مقایسه قطعی و مبتنی بر قاعده روی رکوردهای ذخیره‌شده، همبستگی زمانی و نزدیکی وابستگی را گزارش می‌کند و هرگز ادعای علیت (علت ریشه‌ای قطعی) نمی‌کند.',
            'Non-causal methodology: This deterministic rule-based engine compares persisted LogBridge records to surface temporal correlation and dependency proximity. It never proves causation or replaces operator verification.'
          )}
        </p>
      </div>

      {/* Re-analyze configurable window controls (hidden/disabled in demo or without capability) */}
      {!isDemoMode && canAnalyze && (
        <form
          onSubmit={handleSubmitAnalyze}
          className="flex flex-wrap items-end gap-3 p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
        >
          <label className="space-y-1">
            <span className="block text-[11px] font-bold text-[var(--text-secondary)]">
              {t('بازه مبنا (دقیقه)', 'Baseline Window (min)')}
            </span>
            <select
              aria-label={t('بازه مبنا', 'Baseline window minutes')}
              value={baselineMinutes}
              onChange={(e) => setBaselineMinutes(Number(e.target.value))}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-xs"
            >
              {WINDOW_OPTIONS.map((m) => (
                <option key={m} value={m}>
                  {m}m
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="block text-[11px] font-bold text-[var(--text-secondary)]">
              {t('بازه پساتغییر (دقیقه)', 'Post-Change Window (min)')}
            </span>
            <select
              aria-label={t('بازه پساتغییر', 'Post-change window minutes')}
              value={postMinutes}
              onChange={(e) => setPostMinutes(Number(e.target.value))}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-xs"
            >
              {WINDOW_OPTIONS.map((m) => (
                <option key={m} value={m}>
                  {m}m
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="block text-[11px] font-bold text-[var(--text-secondary)]">
              {t('حداکثر عمق وابستگی', 'Max Dependency Depth')}
            </span>
            <select
              aria-label={t('حداکثر عمق وابستگی', 'Max dependency depth')}
              value={maxDepth}
              onChange={(e) => setMaxDepth(Number(e.target.value))}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-xs"
            >
              {[1, 2, 3, 4, 5].map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={analyzing}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${analyzing ? 'animate-spin' : ''}`} />
            {analyzing
              ? t('در حال تحلیل...', 'Analyzing...')
              : analysis
              ? t('تحلیل مجدد', 'Re-analyze')
              : t('اجرای تحلیل اولیه', 'Run Initial Analysis')}
          </button>
        </form>
      )}

      {loadingSnapshot ? (
        <div className="p-6 text-center text-xs text-[var(--text-muted)]">
          {t('در حال بارگذاری اسنپ‌شات تحلیل...', 'Loading analysis snapshot...')}
        </div>
      ) : !analysis ? (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] p-6 text-center space-y-2 text-xs text-[var(--text-secondary)]">
          <p className="font-bold text-[var(--text-primary)]">
            {t('هنوز تحلیلی برای این تغییر اجرا نشده است.', 'No impact analysis snapshot has been executed yet.')}
          </p>
          <p>
            {canAnalyze && !isDemoMode
              ? t('از دکمه «اجرای تحلیل اولیه» در بالا استفاده کنید.', 'Use the "Run Initial Analysis" button above to evaluate this change.')
              : t('مجوز change.analyze برای اجرای تحلیل جدید روی این تغییر لازم است.', 'The change.analyze permission is required to execute a new analysis snapshot.')}
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {/* RBAC redaction warning banner */}
          {analysis.redacted_for_scope && (
            <div
              role="status"
              className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 flex items-start gap-2.5 text-xs text-amber-900 dark:text-amber-200"
            >
              <EyeOff className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <p className="font-extrabold">
                  {t(
                    'بخشی از این اسنپ‌شات بر اساس محدوده دسترسی RBAC شما پنهان (Redacted) شده است',
                    'Snapshot Partially Redacted for Your RBAC Scope'
                  )}
                </p>
                <p className="leading-relaxed">
                  {t(
                    'یک یا چند سرویس، محیط یا سیگنال زیربنایی خارج از مجوز فعلی شما بوده است؛ بنابراین سطح همبستگی و خلاصه تجمعی به حالت خنثی تغییر یافته‌اند. در صورت داشتن مجوز، تحلیل را مجدداً فقط در محدوده منابع خود اجرا کنید.',
                    'One or more underlying services, environments, or signals exceed your current RBAC permissions. Aggregate association level and summary were neutralized to avoid leaking out-of-scope data.'
                  )}
                </p>
              </div>
            </div>
          )}

          {/* Summary & evaluated windows */}
          <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
            <p className="text-xs text-[var(--text-primary)] leading-relaxed">{analysis.summary}</p>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-[var(--text-muted)] font-mono" dir="ltr">
              <span>
                Baseline ({analysis.baseline_window_minutes}m): {formatUtcTimestamp(analysis.baseline_start, lang)} → {formatUtcTimestamp(analysis.baseline_end, lang)}
              </span>
              <span>
                Post ({analysis.post_window_minutes}m): {formatUtcTimestamp(analysis.post_start, lang)} → {formatUtcTimestamp(analysis.post_end, lang)}
              </span>
            </div>
          </div>

          {/* Concurrent changes confounder callout */}
          {concurrentChanges.length > 0 && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-3.5 space-y-2 text-xs">
              <div className="flex items-center gap-2 font-bold text-amber-800 dark:text-amber-300">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>
                  {t(
                    `${concurrentChanges.length} تغییر هم‌زمان در بازه ارزیابی (عامل مداخله‌گر)`,
                    `${concurrentChanges.length} Concurrent Change(s) Overlapping Evaluation Window (Confounder)`
                  )}
                </span>
              </div>
              <ul className="space-y-1 text-[11px] text-[var(--text-secondary)]">
                {concurrentChanges.map((cc) => (
                  <li key={cc.id} className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">{cc.title}</span>
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">
                      {getChangeTypeLabel(cc.change_type, t)} · {formatUtcTimestamp(cc.started_at, lang)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Baseline vs Post Telemetry Comparison */}
          <div className="space-y-2.5">
            <h4 className="text-xs font-extrabold text-[var(--text-primary)]">
              {t('مقایسه تله‌متری مبنا در برابر پساتغییر', 'Baseline vs. Post-Change Telemetry Comparison')}
            </h4>
            {telemetry?.status === 'redacted' ? (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/8 p-4 text-xs text-amber-900 dark:text-amber-200">
                {telemetry.reason ||
                  t(
                    'مقایسه تله‌متری به دلیل محدودیت دسترسی به همه محیط‌های تجمیع‌شده پنهان شده است.',
                    'Telemetry comparison is redacted because your current RBAC scope does not cover all aggregated environments.'
                  )}
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
                <TelemetryMetricCard
                  label={t('نرخ خطا', 'Error Rate')}
                  metric={telemetry?.error_rate_pct}
                  t={t}
                />
                <TelemetryMetricCard
                  label={t('دسترس‌پذیری', 'Availability')}
                  metric={telemetry?.availability_pct}
                  derivedTag={t('مشتق‌شده از نرخ خطا (100% − خطا)', 'Derived from error rate')}
                  t={t}
                />
                <TelemetryMetricCard
                  label={t('تأخیر P95', 'Latency P95')}
                  metric={telemetry?.latency_p95_ms}
                  t={t}
                />
                <TelemetryMetricCard
                  label={t('حجم ترافیک', 'Traffic Count')}
                  metric={telemetry?.traffic_count}
                  t={t}
                />
              </div>
            )}
          </div>

          {/* SLO Impact Comparison Table */}
          <div className="space-y-2.5">
            <h4 className="text-xs font-extrabold text-[var(--text-primary)]">
              {t('مقایسه اثر بر SLO و بودجه خطا', 'SLO & Error Budget Impact')}
            </h4>
            {sloImpacts.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">
                {t('هیچ اسنپ‌شات SLO فعالی برای مقایسه در این بازه یافت نشد.', 'No active SLO snapshots were available for comparison in this window.')}
              </p>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-[var(--border-subtle)]">
                <table className="w-full text-xs text-start">
                  <thead className="bg-[var(--bg-surface)] text-[11px] text-[var(--text-secondary)]">
                    <tr>
                      <th className="py-2 px-3 font-bold text-start">{t('هدف SLO', 'SLO')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('سرویس', 'Service')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('دامنه', 'Scope')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('مبنا → پساتغییر', 'Baseline → Post')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('تغییر SLI', 'SLI Delta')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('مصرف بودجه', 'Budget Delta')}</th>
                      <th className="py-2 px-3 font-bold text-start">{t('وضعیت', 'Status')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {sloImpacts.map((slo) => (
                      <tr key={slo.slo_id} className="bg-[var(--bg-card)]">
                        <td className="py-2 px-3 font-bold text-[var(--text-primary)]">{slo.slo_name}</td>
                        <td className="py-2 px-3 font-mono text-[11px]">{slo.service_slug}</td>
                        <td className="py-2 px-3">
                          <StatusBadge
                            label={slo.impact_scope === 'direct' ? t('مستقیم', 'Direct') : t('وابسته', 'Dependent')}
                            tone={slo.impact_scope === 'direct' ? 'info' : 'neutral'}
                          />
                        </td>
                        <td className="py-2 px-3">
                          <span className="inline-flex items-center gap-1.5 flex-wrap">
                            <StatusBadge label={slo.baseline_status || 'none'} tone={sloStatusTone(slo.baseline_status)} mono />
                            <span className="text-[var(--text-muted)]">→</span>
                            <StatusBadge label={slo.post_status || 'none'} tone={sloStatusTone(slo.post_status)} mono />
                          </span>
                        </td>
                        <td className="py-2 px-3 font-mono tabular-nums" dir="ltr">
                          {slo.sli_delta !== null ? `${slo.sli_delta > 0 ? '+' : ''}${slo.sli_delta}` : '—'}
                        </td>
                        <td className="py-2 px-3 font-mono tabular-nums" dir="ltr">
                          {slo.budget_consumed_delta_pct !== null
                            ? `${slo.budget_consumed_delta_pct > 0 ? '+' : ''}${slo.budget_consumed_delta_pct} pp`
                            : '—'}
                        </td>
                        <td className="py-2 px-3">
                          {slo.regressed ? (
                            <StatusBadge label={t('افت SLO', 'Regressed')} tone="critical" dot />
                          ) : (
                            <StatusBadge label={t('پایدار', 'Stable')} tone="success" />
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 4 Strictly Separated Epistemic Buckets */}
          <div className="space-y-2.5">
            <h4 className="text-xs font-extrabold text-[var(--text-primary)]">
              {t('تفکیک معرفتی شواهد (۴ دسته مستقل)', 'Epistemic Evidence Breakdown')}
            </h4>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <EpistemicBucket
                title={t('واقعیت‌های مشاهده‌شده (Observed Facts)', 'Observed Facts')}
                subtitle={t('مقادیر و رویدادهای مستقیماً ثبت‌شده بدون استنباط.', 'Directly recorded measurements and events without inference.')}
                icon={CheckCircle2}
                accentClass="text-emerald-600"
                entries={analysis.observed_facts}
                emptyText={t('موردی در این دسته ثبت نشد.', 'No observed facts recorded in this view.')}
              />
              <EpistemicBucket
                title={t('همبستگی‌های زمانی (Temporal Correlations)', 'Temporal Correlations')}
                subtitle={t('هم‌پوشانی زمانی سیگنال‌ها با بازه پساتغییر (غیرعلّی).', 'Time-window overlap with the post-change period (non-causal).')}
                icon={Clock}
                accentClass="text-sky-600"
                entries={analysis.temporal_correlations}
                emptyText={t('همبستگی زمانی معناداری ثبت نشد.', 'No temporal correlations flagged.')}
              />
              <EpistemicBucket
                title={t('روابط بالقوه (Potential Relationships)', 'Potential Relationships')}
                subtitle={t('هم‌زمانی سیگنال‌ها در مسیر وابستگی‌ها نیازمند بررسی.', 'Co-occurring signals across mapped dependencies requiring inspection.')}
                icon={Link2}
                accentClass="text-amber-600"
                entries={analysis.potential_relationships}
                emptyText={t('رابطه بالقوه بیشتری ثبت نشد.', 'No additional potential relationships flagged.')}
              />
              <EpistemicBucket
                title={t('فرضیه‌های تأییدنشده (Unverified Hypotheses)', 'Unverified Hypotheses')}
                subtitle={t('عوامل مداخله‌گر و گام‌های پیشنهادی برای راستی‌آزمایی دستی.', 'Confounders and verification prompts requiring operator confirmation.')}
                icon={HelpCircle}
                accentClass="text-violet-600"
                entries={analysis.unverified_hypotheses}
                emptyText={t('فرضیه‌ای ثبت نشد.', 'No hypotheses recorded.')}
              />
            </div>
          </div>

          {/* Methodological limitations */}
          {analysis.limitations.length > 0 && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2 text-xs">
              <div className="flex items-center gap-2 font-bold text-[var(--text-secondary)]">
                <ShieldAlert className="w-4 h-4 shrink-0" />
                <span>{t('محدودیت‌ها و عدم‌قطعیت‌ها', 'Methodological Limitations & Uncertainty')}</span>
              </div>
              <ul className="list-disc ps-5 space-y-1 text-[11px] text-[var(--text-secondary)]">
                {analysis.limitations.map((lim, idx) => (
                  <li key={idx}>{lim}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
