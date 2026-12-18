/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowUpRight,
  Clock,
  EyeOff,
  GitCommitHorizontal,
  HelpCircle,
  Info,
  Lock,
  RefreshCw,
  SearchCheck,
  ShieldAlert,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ChangeImpactApiError,
  EvidenceEntryDto,
  IncidentRelatedChangeDto,
  IncidentRelatedChangesResponseDto,
  MetricDeltaDto,
  associationTone,
  formatTemporalOffset,
  formatUtcTimestamp,
  getAssociationLabel,
  getChangeStatusLabel,
  getChangeTypeLabel,
  getTemporalPositionLabel,
  listIncidentRelatedChanges,
  statusTone,
  temporalPositionTone,
} from '../../services/changeImpactApiService';
import { StatusBadge } from '../ui/StatusBadge';

interface PostIncidentReviewChangesSectionProps {
  orgSlug: string;
  incidentId: string;
  refreshNonce?: number;
}

const DEFAULT_WINDOW_HOURS = 24;

function formatMetricSummary(
  metric: MetricDeltaDto | undefined,
  t: (fa: string, en: string) => string
): { headline: string; detail: string; toneClass: string } {
  if (!metric || metric.status === 'unavailable') {
    return {
      headline: t('موجود نیست', 'Unavailable'),
      detail: t('داده مشاهده‌شده کافی نیست', 'No observed samples'),
      toneClass: 'text-[var(--text-muted)]',
    };
  }
  const unit = metric.unit ? ` ${metric.unit}` : '';
  if (metric.status === 'partial') {
    const baseStr = metric.baseline !== null ? `${metric.baseline}${unit}` : '—';
    const postStr = metric.post !== null ? `${metric.post}${unit}` : '—';
    return {
      headline: `${baseStr} → ${postStr}`,
      detail: t('داده ناقص (فقط یک طرف بازه)', 'Partial (one-sided window)'),
      toneClass: 'text-amber-700 dark:text-amber-300',
    };
  }
  const sign = metric.delta !== null && metric.delta > 0 ? '+' : '';
  const deltaStr = metric.delta !== null ? `${sign}${metric.delta}${unit}` : '—';
  const pctStr =
    metric.delta_pct !== null
      ? ` (${metric.delta_pct > 0 ? '+' : ''}${metric.delta_pct}%)`
      : '';
  const toneClass =
    metric.direction === 'degraded'
      ? 'text-rose-700 dark:text-rose-300'
      : metric.direction === 'improved'
      ? 'text-emerald-700 dark:text-emerald-300'
      : 'text-[var(--text-primary)]';
  return {
    headline: `${metric.baseline}${unit} → ${metric.post}${unit}`,
    detail: `${deltaStr}${pctStr}`,
    toneClass,
  };
}

export const PostIncidentReviewChangesSection: React.FC<
  PostIncidentReviewChangesSectionProps
> = ({ orgSlug, incidentId, refreshNonce = 0 }) => {
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const tRef = useRef(t);
  tRef.current = t;

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const reqSeqRef = useRef(0);
  const [data, setData] = useState<IncidentRelatedChangesResponseDto | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadContext = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const res = await listIncidentRelatedChanges(
        orgSlug,
        incidentId,
        {
          include_candidates: true,
          include_analysis: true,
          window_hours: DEFAULT_WINDOW_HOURS,
          page_size: 25,
        },
        clientOptions
      );
      if (seq !== reqSeqRef.current) return;
      setData(res);
    } catch (err) {
      if (seq !== reqSeqRef.current) return;
      setData(null);
      if (err instanceof ChangeImpactApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorStatus(null);
        setErrorMessage(
          err instanceof Error
            ? err.message
            : tRef.current(
                'خطا در دریافت زمینه تغییرات برای مرور پس از رخداد.',
                'Failed to load change context for post-incident review.'
              )
        );
      }
    } finally {
      if (seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [orgSlug, incidentId, clientOptions]);

  useEffect(() => {
    void loadContext();
  }, [loadContext, refreshNonce]);

  const summaryCounts = useMemo(() => {
    const linked = data?.results ?? [];
    const candidates = data?.candidate_changes ?? [];
    const allVisible = [...linked, ...candidates];
    const beforeCount = allVisible.filter((c) => c.temporal_position === 'before').length;
    const withAnalysisCount = allVisible.filter((c) => c.latest_analysis !== null).length;
    return {
      linkedCount: data?.count ?? linked.length,
      beforeCount,
      withAnalysisCount,
      candidateCount: candidates.length,
    };
  }, [data]);

  const sortedCandidates = useMemo(() => {
    const rank: Record<string, number> = { before: 0, during: 1, after: 2 };
    return [...(data?.candidate_changes ?? [])].sort(
      (a, b) => (rank[a.temporal_position] ?? 3) - (rank[b.temporal_position] ?? 3)
    );
  }, [data]);

  const renderBucket = (
    title: string,
    items: EvidenceEntryDto[],
    borderTone: string,
    headingTone: string,
    emptyText: string
  ) => (
    <div className={`p-3 rounded-lg bg-[var(--bg-card)] border ${borderTone} space-y-1.5`}>
      <div className="flex items-center justify-between gap-2">
        <h5 className={`text-[11px] font-extrabold ${headingTone}`}>{title}</h5>
        <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
          {items.length}
        </span>
      </div>
      {items.length === 0 ? (
        <p className="text-[11px] text-[var(--text-muted)]">{emptyText}</p>
      ) : (
        <ul className="space-y-1.5 text-[11px] text-[var(--text-secondary)]">
          {items.map((entry, idx) => (
            <li
              key={`${entry.code}-${entry.timestamp || idx}-${idx}`}
              className="leading-relaxed border-s-2 border-[var(--border-strong)] ps-2 text-start"
            >
              <span>{entry.message}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );

  const renderChangeEvidenceCard = (
    item: IncidentRelatedChangeDto,
    sourceKind: 'linked' | 'candidate'
  ) => {
    const detailUrl = `/org/${encodeURIComponent(orgSlug)}/changes/${encodeURIComponent(item.id)}`;
    const analysis = item.latest_analysis_detail;
    const offsetLabel = formatTemporalOffset(item.temporal_offset_minutes, t);

    return (
      <article
        key={`${sourceKind}-${item.id}`}
        className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3"
      >
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <StatusBadge
                label={getTemporalPositionLabel(item.temporal_position, t)}
                tone={temporalPositionTone(item.temporal_position)}
              />
              {offsetLabel && (
                <span
                  dir="ltr"
                  className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums"
                >
                  ({offsetLabel})
                </span>
              )}
              <StatusBadge
                label={
                  sourceKind === 'linked'
                    ? t('متصل‌شده به رخداد', 'Explicitly linked')
                    : t('کاندیدای هم‌پوشان (نیازمند بررسی)', 'Unlinked candidate')
                }
                tone={sourceKind === 'linked' ? 'success' : 'warning'}
              />
              <StatusBadge label={getChangeTypeLabel(item.change_type, t)} tone="neutral" />
              <StatusBadge label={getChangeStatusLabel(item.status, t)} tone={statusTone(item.status)} />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Link
                to={detailUrl}
                className="text-sm font-extrabold text-[var(--text-primary)] hover:text-emerald-600 dark:hover:text-emerald-400 hover:underline inline-flex items-center gap-1"
              >
                <span>{item.title}</span>
                <ArrowUpRight className="w-3.5 h-3.5 shrink-0" />
              </Link>
              {item.release_identifier && (
                <span
                  dir="ltr"
                  className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)]"
                >
                  {item.release_identifier}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--text-muted)]">
              <span className="inline-flex items-center gap-1 font-mono tabular-nums" dir="ltr">
                <Clock className="w-3 h-3 shrink-0" />
                {formatUtcTimestamp(item.started_at, lang)}
              </span>
              {sourceKind === 'linked' && (
                <span className="text-[var(--text-secondary)]">
                  {t('برچسب ثبت‌شده اپراتور:', 'Operator label:')}{' '}
                  <strong className="font-semibold">
                    {getAssociationLabel(item.relationship_label, t)}
                  </strong>
                </span>
              )}
            </div>
          </div>

          <Link
            to={detailUrl}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 font-bold text-[11px] whitespace-nowrap shrink-0 self-start"
          >
            {t('بازکردن صفحه تغییر', 'Inspect Full Analysis')}
          </Link>
        </div>

        {/* Affected Services & Environments */}
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold text-[var(--text-muted)]">
            {t('سرویس‌ها و محیط‌ها:', 'Services & environments:')}
          </span>
          {item.affected_services.map((svc) => (
            <span
              key={svc.id}
              dir="ltr"
              className="px-2 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-secondary)]"
            >
              {svc.service_name}
              {svc.environment_name ? ` / ${svc.environment_name}` : ''}
            </span>
          ))}
          {item.hidden_services_count > 0 && (
            <span className="px-2 py-0.5 rounded bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 font-mono text-[10px]">
              {t(
                `+${item.hidden_services_count} هدف محدودشده`,
                `+${item.hidden_services_count} restricted target(s)`
              )}
            </span>
          )}
        </div>

        {sourceKind === 'linked' && item.rationale && (
          <p className="text-[11px] text-[var(--text-secondary)] bg-[var(--bg-card)] border border-[var(--border-subtle)] rounded-lg px-3 py-2 text-start">
            <strong className="font-bold text-[var(--text-primary)]">
              {t('یادداشت اتصال:', 'Link rationale:')}{' '}
            </strong>
            {item.rationale}
          </p>
        )}

        {/* Analysis snapshot body */}
        {!analysis ? (
          <div className="flex items-start gap-2 p-3 rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-card)] text-[11px] text-[var(--text-muted)]">
            <HelpCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
            <span>
              {t(
                'برای این تغییر هنوز اسنپ‌شات تحلیل اثر (Change Impact Analysis) ثبت نشده است. نبود تحلیل به معنای بی‌خطر بودن یا پرخطر بودن تغییر نیست و هیچ امتیاز ساختگی تولید نمی‌شود.',
                'No Change Impact Analysis snapshot is available for this change. Missing snapshots are not treated as safe or risky, and no synthetic score is fabricated.'
              )}
            </span>
          </div>
        ) : analysis.redacted_for_scope ? (
          <div className="flex items-start gap-2 p-3 rounded-lg border border-amber-500/35 bg-amber-500/10 text-[11px] text-amber-800 dark:text-amber-200">
            <EyeOff className="w-4 h-4 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <p className="font-bold">
                {t(
                  'اسنپ‌شات تحلیل برای سطح دسترسی فعلی سانسور/محدود شده است',
                  'Analysis snapshot redacted for current RBAC scope'
                )}
              </p>
              <p>
                {t(
                  'به دلیل محدودیت دسترسی به بخشی از سرویس‌ها، محیط‌ها یا تله‌متری تجمیعی، امتیاز اطمینان و جمع‌بندی تجمیعی نمایش داده نمی‌شود تا نشت اطلاعات بین محدوده‌ها رخ ندهد.',
                  'Because one or more targeted services, environments, or aggregated telemetry signals are outside your current permissions, aggregate verdicts, confidence scores, and restricted telemetry are withheld.'
                )}
              </p>
            </div>
          </div>
        ) : (
          <div className="space-y-3 pt-1">
            {/* Non-causal verdict header */}
            <div className="p-3 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] font-bold text-[var(--text-muted)]">
                    {t('سطح ارتباط (غیرعلّی):', 'Association level (non-causal):')}
                  </span>
                  <StatusBadge
                    label={getAssociationLabel(analysis.association_level, t)}
                    tone={associationTone(analysis.association_level)}
                  />
                  {analysis.confidence_score !== null && (
                    <span
                      dir="ltr"
                      className="font-mono text-[11px] font-bold text-[var(--text-primary)] tabular-nums"
                    >
                      {Math.round(analysis.confidence_score * 100)}%
                    </span>
                  )}
                </div>
                <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums" dir="ltr">
                  {analysis.baseline_window_minutes}m / {analysis.post_window_minutes}m ·{' '}
                  {formatUtcTimestamp(analysis.created_at, lang)}
                </span>
              </div>
              {analysis.summary && (
                <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed text-start">
                  {analysis.summary}
                </p>
              )}
            </div>

            {/* Observed telemetry evidence */}
            <div className="space-y-1.5">
              <h5 className="text-[11px] font-extrabold text-[var(--text-secondary)]">
                {t('شواهد تله‌متری مشاهده‌شده (پایه در برابر پس از تغییر)', 'Observed Telemetry Evidence (Baseline vs. Post-Change)')}
              </h5>
              {analysis.telemetry_comparison?.status !== 'evaluated' ? (
                <p className="text-[11px] text-[var(--text-muted)] px-3 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  {analysis.telemetry_comparison?.status === 'redacted'
                    ? t('مقایسه تله‌متری برای سطح دسترسی فعلی محدود شده است.', 'Telemetry comparison redacted for current scope.')
                    : analysis.telemetry_comparison?.status === 'permission_denied'
                    ? t('مجوز مشاهده تله‌متری برای محیط‌های هدف موجود نیست.', 'Telemetry read permission unavailable for target environments.')
                    : t('مقایسه تله‌متری برای این اسنپ‌شات موجود نیست.', 'No evaluated telemetry comparison available.')}
                </p>
              ) : (
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
                  {[
                    {
                      key: 'err',
                      label: t('نرخ خطا', 'Error Rate'),
                      metric: analysis.telemetry_comparison.error_rate_pct,
                    },
                    {
                      key: 'avail',
                      label: t('دسترس‌پذیری (مشتق)', 'Availability (derived)'),
                      metric: analysis.telemetry_comparison.availability_pct,
                    },
                    {
                      key: 'lat',
                      label: t('تاخیر P95', 'Latency P95'),
                      metric: analysis.telemetry_comparison.latency_p95_ms,
                    },
                    {
                      key: 'traf',
                      label: t('حجم ترافیک', 'Traffic'),
                      metric: analysis.telemetry_comparison.traffic_count,
                    },
                  ].map((entry) => {
                    const fmt = formatMetricSummary(entry.metric, t);
                    return (
                      <div
                        key={entry.key}
                        className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-0.5"
                      >
                        <span className="text-[10px] font-semibold text-[var(--text-muted)] block">
                          {entry.label}
                        </span>
                        <span
                          dir="ltr"
                          className={`font-mono text-[11px] font-bold tabular-nums block ${fmt.toneClass}`}
                        >
                          {fmt.headline}
                        </span>
                        <span
                          dir="ltr"
                          className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums block"
                        >
                          {fmt.detail}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* SLO regressions if any */}
            {Array.isArray(analysis.slo_impacts) && analysis.slo_impacts.length > 0 && (
              <div className="space-y-1.5">
                <h5 className="text-[11px] font-extrabold text-[var(--text-secondary)]">
                  {t('وضعیت SLOها در بازه تغییر', 'SLO Status Across Change Window')}
                </h5>
                <div className="flex flex-wrap gap-2">
                  {analysis.slo_impacts.map((slo) => (
                    <div
                      key={slo.slo_id}
                      className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center gap-2 text-[11px]"
                    >
                      <span className="font-bold text-[var(--text-primary)]">{slo.slo_name}</span>
                      <span dir="ltr" className="font-mono text-[10px] text-[var(--text-muted)]">
                        {slo.baseline_status || 'none'} → {slo.post_status || 'none'}
                      </span>
                      {slo.regressed && (
                        <StatusBadge label={t('افت وضعیت', 'Regressed')} tone="critical" />
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Strictly separated 4 epistemic buckets */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {renderBucket(
                t('واقعیت‌های مشاهده‌شده (Observed Facts)', 'Observed Facts'),
                analysis.observed_facts || [],
                'border-emerald-500/25',
                'text-emerald-700 dark:text-emerald-300',
                t('موردی ثبت نشده است.', 'No observed facts recorded.')
              )}
              {renderBucket(
                t('همبستگی‌های زمانی (Temporal Correlations)', 'Temporal Correlations'),
                analysis.temporal_correlations || [],
                'border-sky-500/25',
                'text-sky-700 dark:text-sky-300',
                t('همبستگی زمانی ثبت نشده است.', 'No temporal correlations recorded.')
              )}
              {renderBucket(
                t('روابط احتمالی (Potential Relationships)', 'Potential Relationships'),
                analysis.potential_relationships || [],
                'border-amber-500/25',
                'text-amber-700 dark:text-amber-300',
                t('رابطه احتمالی ثبت نشده است.', 'No potential relationships recorded.')
              )}
              {renderBucket(
                t('فرضیه‌های تاییدنشده (Unverified Hypotheses)', 'Unverified Hypotheses'),
                analysis.unverified_hypotheses || [],
                'border-purple-500/25',
                'text-purple-700 dark:text-purple-300',
                t('فرضیه تاییدنشده‌ای ثبت نشده است.', 'No unverified hypotheses recorded.')
              )}
            </div>

            {Array.isArray(analysis.limitations) && analysis.limitations.length > 0 && (
              <div className="px-3 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)] space-y-1">
                <span className="font-bold block text-[var(--text-secondary)]">
                  {t('محدودیت‌ها و عدم قطعیت‌ها', 'Limitations & Uncertainty')}
                </span>
                <ul className="list-disc ps-4 space-y-0.5 text-start">
                  {analysis.limitations.map((lim, idx) => (
                    <li key={idx}>{lim}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </article>
    );
  };

  return (
    <section
      aria-label={t('زمینه تغییرات در مرور پس از رخداد', 'Related Changes & Impact Context')}
      className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <GitCommitHorizontal className="w-4 h-4 text-emerald-500 shrink-0" />
          <h3 className="text-sm font-extrabold">
            {t(
              'زمینه تغییرات و تحلیل اثر (Related Changes Context)',
              'Related Changes & Impact Context'
            )}
          </h3>
        </div>
        <button
          type="button"
          onClick={() => void loadContext()}
          disabled={loading}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer disabled:opacity-50"
        >
          <RefreshCw className={`w-3 h-3 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بازخوانی', 'Refresh')}</span>
        </button>
      </div>

      {/* Epistemic safeguard banner */}
      <div className="flex items-start gap-2.5 p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
        <Info className="w-4 h-4 text-sky-500 shrink-0 mt-0.5" />
        <p className="leading-relaxed text-start">
          {t(
            'این بخش برای کمک به مرور پس از رخداد، واقعیت‌های مشاهده‌شده، همبستگی‌های زمانی، روابط احتمالی و فرضیه‌های تاییدنشده را به‌صورت جداگانه نمایش می‌دهد. هیچ تغییری به‌طور خودکار به عنوان علت ریشه‌ای برچسب‌گذاری نمی‌شود؛ تایید نهایی نیازمند شواهد فنی مستقل است.',
            'To support disciplined post-incident review, this section separates observed facts, temporal correlations, potential relationships, and unverified hypotheses. No change is automatically labeled as the root cause; final attribution requires independent technical verification.'
          )}
        </p>
      </div>

      {loading && (
        <div aria-busy="true" className="space-y-2.5">
          <p className="text-[11px] text-[var(--text-muted)]">
            {t('در حال بارگذاری زمینه تغییرات...', 'Loading change context...')}
          </p>
          <div className="h-24 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] animate-pulse" />
        </div>
      )}

      {!loading && errorMessage && (
        <div
          role={errorStatus === 403 ? 'status' : 'alert'}
          className={`p-3.5 rounded-lg border space-y-2 ${
            errorStatus === 403
              ? 'border-amber-500/35 bg-amber-500/10 text-amber-800 dark:text-amber-200'
              : 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300'
          }`}
        >
          <div className="flex items-start gap-2">
            {errorStatus === 403 ? (
              <Lock className="w-4 h-4 shrink-0 mt-0.5" />
            ) : (
              <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
            )}
            <div className="space-y-0.5">
              <p className="font-bold">
                {errorStatus === 403
                  ? t(
                      'دسترسی به زمینه تغییرات این رخداد محدود است',
                      'Permission denied for related change context'
                    )
                  : errorStatus === 404
                  ? t(
                      'زمینه تغییرات برای این رخداد در دسترس نیست',
                      'Related change context is unavailable'
                    )
                  : t(
                      'خطا در دریافت زمینه تغییرات',
                      'Failed to load related change context'
                    )}
              </p>
              <p className="text-[11px] opacity-90">
                {errorStatus === 403
                  ? t(
                      'برای مشاهده تغییرات مرتبط در مرور پس از رخداد مجوز change.view لازم است.',
                      'Viewing related change context in the post-incident review requires change.view permission.'
                    )
                  : errorMessage}
              </p>
            </div>
          </div>
          {errorStatus !== 403 && (
            <button
              type="button"
              onClick={() => void loadContext()}
              className="px-3 py-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-primary)] font-bold cursor-pointer"
            >
              {t('تلاش مجدد', 'Retry')}
            </button>
          )}
        </div>
      )}

      {!loading && data && (
        <div className="space-y-4">
          {/* Summary metrics strip */}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]">
            <div>
              <span className="text-[var(--text-muted)]">{t('تغییرات متصل‌شده:', 'Linked changes:')}</span>{' '}
              <strong className="font-mono tabular-nums text-[var(--text-primary)]">
                {summaryCounts.linkedCount}
              </strong>
            </div>
            <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
            <div>
              <span className="text-[var(--text-muted)]">{t('رخ‌داده پیش از حادثه:', 'Occurred before incident:')}</span>{' '}
              <strong className="font-mono tabular-nums text-[var(--text-primary)]">
                {summaryCounts.beforeCount}
              </strong>
            </div>
            <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
            <div>
              <span className="text-[var(--text-muted)]">{t('دارای تحلیل اثر:', 'With impact analysis:')}</span>{' '}
              <strong className="font-mono tabular-nums text-[var(--text-primary)]">
                {summaryCounts.withAnalysisCount}
              </strong>
            </div>
            <span aria-hidden="true" className="text-[var(--text-muted)]">·</span>
            <div>
              <span className="text-[var(--text-muted)]">{t('نیازمند بررسی بیشتر:', 'Unlinked candidates to review:')}</span>{' '}
              <strong className="font-mono tabular-nums text-[var(--text-primary)]">
                {summaryCounts.candidateCount}
              </strong>
            </div>
          </div>

          {data.results.length === 0 && sortedCandidates.length === 0 ? (
            <div className="p-5 rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] text-center space-y-1">
              <p className="font-bold text-[var(--text-primary)]">
                {t('تغییر مرتبطی برای این مرور یافت نشد', 'No related changes recorded for this review')}
              </p>
              <p className="text-[11px] text-[var(--text-muted)]">
                {t(
                  `هیچ تغییر متصل‌شده یا هم‌پوشانی در بازه ±${data.window_hours} ساعته مشاهده نشد.`,
                  `No linked changes or overlapping window candidates were observed within ±${data.window_hours}h.`
                )}
              </p>
            </div>
          ) : (
            <>
              {/* Linked changes */}
              {data.results.length > 0 && (
                <div className="space-y-3">
                  <h4 className="font-extrabold text-[var(--text-secondary)]">
                    {t(
                      `تغییرات متصل‌شده به رخداد (${data.results.length})`,
                      `Explicitly Linked Changes (${data.results.length})`
                    )}
                  </h4>
                  {data.results.map((item) => renderChangeEvidenceCard(item, 'linked'))}
                </div>
              )}

              {/* Unlinked candidates to investigate further */}
              {sortedCandidates.length > 0 && (
                <div className="space-y-3 pt-2 border-t border-[var(--border-subtle)]">
                  <div className="flex flex-wrap items-center gap-2">
                    <SearchCheck className="w-4 h-4 text-amber-500 shrink-0" />
                    <h4 className="font-extrabold text-[var(--text-secondary)]">
                      {t(
                        `تغییرات نیازمند بررسی بیشتر (کاندیداهای متصل‌نشده در بازه ±${data.window_hours}h)`,
                        `Changes to Investigate Further (Unlinked Candidates, ±${data.window_hours}h)`
                      )}
                    </h4>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-amber-800 dark:text-amber-200">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                    <span>
                      {t(
                        'موارد زیر صرفاً بر اساس هم‌پوشانی زمانی با سرویس‌های متاثر شناسایی شده‌اند و تا زمان بررسی اپراتور صرفاً فرضیه محسوب می‌شوند.',
                        'The items below were surfaced solely by temporal overlap on affected services and remain unverified hypotheses until investigated.'
                      )}
                    </span>
                  </div>
                  {sortedCandidates.map((item) => renderChangeEvidenceCard(item, 'candidate'))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
};
