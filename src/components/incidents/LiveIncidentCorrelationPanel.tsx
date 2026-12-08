/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  GitBranch,
  History,
  Info,
  RefreshCw,
  ShieldAlert,
  Target,
  XCircle,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import type {
  CorrelationConfidenceLevel,
  IncidentCorrelationResponseDto,
  RecordCorrelationDecisionPayload,
  RootCauseCandidateClassification,
} from '../../services/incidentApiService';

interface LiveIncidentCorrelationPanelProps {
  orgSlug: string;
  correlation: IncidentCorrelationResponseDto | null;
  loading: boolean;
  error: string | null;
  errorStatus: number | null;
  isClosed: boolean;
  canReevaluate: boolean;
  canRecordDecision: boolean;
  actionBusy: boolean;
  windowMinutes: number;
  onWindowChange: (minutes: number) => void;
  onReevaluate: (minutes: number) => Promise<void>;
  onRecordDecision: (payload: RecordCorrelationDecisionPayload) => Promise<void>;
  onRetry: () => Promise<void>;
}

const WINDOW_CHOICES = [15, 30, 60, 120];

function formatTimestamp(iso?: string | null): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

function confidenceToneClass(level: CorrelationConfidenceLevel): string {
  switch (level) {
    case 'high':
      return 'text-emerald-700 dark:text-emerald-300 border-emerald-500/40 bg-emerald-500/10';
    case 'medium':
      return 'text-sky-700 dark:text-sky-300 border-sky-500/40 bg-sky-500/10';
    case 'low':
      return 'text-amber-700 dark:text-amber-300 border-amber-500/40 bg-amber-500/10';
    case 'insufficient':
    default:
      return 'text-[var(--text-muted)] border-[var(--border-subtle)] bg-[var(--bg-surface)]';
  }
}

function classificationToneClass(cls: RootCauseCandidateClassification): string {
  switch (cls) {
    case 'confirmed_root_cause':
      return 'text-emerald-700 dark:text-emerald-300 border-emerald-500/50 bg-emerald-500/15';
    case 'rejected_by_operator':
      return 'text-rose-700 dark:text-rose-300 border-rose-500/40 bg-rose-500/10';
    case 'potential_cause':
    default:
      return 'text-amber-700 dark:text-amber-300 border-amber-500/40 bg-amber-500/10';
  }
}

function classificationLabel(
  cls: RootCauseCandidateClassification,
  t: (fa: string, en: string) => string
): string {
  switch (cls) {
    case 'confirmed_root_cause':
      return t('علت ریشه‌ای تاییدشده توسط اپراتور', 'CONFIRMED ROOT CAUSE');
    case 'rejected_by_operator':
      return t('ردشده توسط اپراتور', 'REJECTED BY OPERATOR');
    case 'potential_cause':
    default:
      return t('علت احتمالی (نیازمند بررسی انسانی)', 'POTENTIAL CAUSE (HYPOTHESIS)');
  }
}

export const LiveIncidentCorrelationPanel: React.FC<LiveIncidentCorrelationPanelProps> = ({
  orgSlug,
  correlation,
  loading,
  error,
  errorStatus,
  isClosed,
  canReevaluate,
  canRecordDecision,
  actionBusy,
  windowMinutes,
  onWindowChange,
  onReevaluate,
  onRecordDecision,
  onRetry,
}) => {
  const { t } = useUiPreferences();
  const [decisionReason, setDecisionReason] = useState<string>('');

  if (loading && !correlation) {
    return (
      <div
        aria-label={t('در حال بارگذاری تحلیل همبستگی و علت ریشه‌ای', 'Loading correlation and root cause analysis')}
        className="space-y-4"
      >
        <div className="h-24 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
        <div className="h-56 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        className="p-5 rounded-xl border border-rose-500/40 bg-rose-500/10 space-y-3 text-xs"
      >
        <div className="flex items-start gap-2.5">
          <ShieldAlert className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0" />
          <div className="space-y-1">
            <p className="font-bold text-rose-700 dark:text-rose-300">
              {errorStatus === 403
                ? t('دسترسی به داده‌های همبستگی و علت ریشه‌ای مجاز نیست', 'Access denied to correlation & RCA data')
                : t('خطا در دریافت تحلیل همبستگی و علت ریشه‌ای', 'Failed to load correlation & root cause assessment')}
            </p>
            <p className="font-mono text-[var(--text-secondary)]">{error}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void onRetry()}
          className="px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold cursor-pointer"
        >
          {t('تلاش مجدد', 'Retry')}
        </button>
      </div>
    );
  }

  if (!correlation) {
    return (
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
        {t('ارزیابی همبستگی در دسترس نیست.', 'Correlation & root cause assessment is unavailable.')}
      </div>
    );
  }

  const confirmed = correlation.confirmed_root_cause;

  return (
    <div className="space-y-5 text-xs">
      {/* Controls & Assessment Summary Strip */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-extrabold text-sm text-[var(--text-primary)]">
              {t('موتور همبستگی قطعی و تحلیل علت ریشه‌ای', 'Deterministic Correlation & Root Cause Analysis')}
            </span>
            <span className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono text-[11px] font-bold">
              v{correlation.assessment.assessment_version}
            </span>
            <span
              className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold uppercase ${confidenceToneClass(
                correlation.assessment.top_confidence_level
              )}`}
            >
              {correlation.assessment.top_confidence_level}
            </span>
          </div>
          <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {t('پنجره همبستگی:', 'Window:')} +/-{correlation.window_minutes}m ·{' '}
            {formatTimestamp(correlation.window_start)} → {formatTimestamp(correlation.window_end)} ·{' '}
            {t('آخرین ارزیابی:', 'Evaluated:')} {formatTimestamp(correlation.assessment.evaluated_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('بازه زمانی همبستگی', 'Correlation window minutes')}
            value={windowMinutes}
            disabled={actionBusy}
            onChange={(e) => onWindowChange(Number(e.target.value))}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-semibold"
          >
            {WINDOW_CHOICES.map((w) => (
              <option key={w} value={w}>
                +/-{w} min
              </option>
            ))}
          </select>
          {canReevaluate && !isClosed && (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void onReevaluate(windowMinutes)}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${actionBusy ? 'animate-spin' : ''}`} />
              <span>{t('بازارزیابی همبستگی', 'Re-evaluate Correlation')}</span>
            </button>
          )}
        </div>
      </div>

      {/* Confirmed Root Cause vs Evidence Shift Banners */}
      {confirmed && (
        <div className="p-4 rounded-xl border border-emerald-500/45 bg-emerald-500/10 space-y-1">
          <div className="flex items-center gap-2 font-extrabold text-emerald-800 dark:text-emerald-200">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>
              {t('علت ریشه‌ای تاییدشده:', 'Confirmed Root Cause:')}{' '}
              {confirmed.service_name} ({confirmed.service_slug})
            </span>
          </div>
          <p className="text-[var(--text-secondary)]">
            {t('تاییدشده توسط:', 'Confirmed by:')} {confirmed.operator_decision_by || '—'} ·{' '}
            {formatTimestamp(confirmed.operator_decision_at)}
            {confirmed.operator_decision_reason ? ` — ${confirmed.operator_decision_reason}` : ''}
          </p>
        </div>
      )}

      {correlation.evidence_shift_detected && (
        <div className="p-4 rounded-xl border border-amber-500/45 bg-amber-500/10 flex items-start gap-2.5">
          <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-300 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <p className="font-bold text-amber-800 dark:text-amber-200">
              {t(
                'تغییر در شواهد پس از تایید قبلی شناسایی شد',
                'New evidence shifted top-ranked candidate after operator confirmation'
              )}
            </p>
            <p className="text-[var(--text-secondary)]">
              {t(
                'تصمیم تایید اپراتور حفظ شده است، اما شواهد جدید کاندیدای دیگری را در صدر رتبه‌بندی قرار داده‌اند.',
                'Your prior operator confirmation remains preserved, while incoming evidence ranks another service higher.'
              )}
            </p>
          </div>
        </div>
      )}

      {/* Duplicate Incident Candidates Warning */}
      {correlation.duplicate_incident_candidates.length > 0 && (
        <div className="p-4 rounded-xl border border-amber-500/45 bg-amber-500/10 space-y-3">
          <div className="flex items-center gap-2 font-extrabold text-amber-800 dark:text-amber-200">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>
              {t('هشدار رخداد تکراری احتمالی', 'Possible Duplicate Incident Candidates')} (
              {correlation.duplicate_incident_candidates.length})
            </span>
          </div>
          <div className="space-y-2">
            {correlation.duplicate_incident_candidates.map((dup) => (
              <div
                key={dup.incident_id}
                className="p-3 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3"
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      to={`/org/${orgSlug}/incidents/${dup.incident_id}`}
                      className="font-bold text-emerald-700 dark:text-emerald-300 underline"
                    >
                      {dup.title}
                    </Link>
                    <span className="font-mono text-[11px] text-[var(--text-muted)]">
                      {dup.service_name} · {dup.status.toUpperCase()} · {Math.round(dup.score * 100)}%
                    </span>
                  </div>
                  <ul className="text-[11px] text-[var(--text-secondary)] list-disc list-inside">
                    {dup.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
                {canRecordDecision && !isClosed && (
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() =>
                        void onRecordDecision({
                          target_type: 'duplicate_incident',
                          decision: 'accepted',
                          related_incident_id: dup.incident_id,
                          reason: decisionReason.trim(),
                        })
                      }
                      className="px-2.5 py-1 rounded border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-bold cursor-pointer disabled:opacity-50"
                    >
                      {t('تایید تکراری', 'Accept Duplicate')}
                    </button>
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() =>
                        void onRecordDecision({
                          target_type: 'duplicate_incident',
                          decision: 'dismissed',
                          related_incident_id: dup.incident_id,
                          reason: decisionReason.trim(),
                        })
                      }
                      className="px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer disabled:opacity-50"
                    >
                      {t('رد هشدار', 'Dismiss')}
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Optional Operator Decision Note Input */}
      {canRecordDecision && !isClosed && (
        <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
          <label className="font-bold whitespace-nowrap" htmlFor="corr-decision-reason">
            {t('یادداشت تصمیم اپراتور (اختیاری):', 'Decision Reason (optional):')}
          </label>
          <input
            id="corr-decision-reason"
            value={decisionReason}
            maxLength={500}
            onChange={(e) => setDecisionReason(e.target.value)}
            placeholder={t(
              'مثلاً: قفل جدول پرداخت پس از بازگشت تغییرات برطرف شد...',
              'e.g., Confirmed DB pool lock saturation triggered gateway 502s...'
            )}
            className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </div>
      )}

      {/* Ranked Root Cause Candidates */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <Target className="w-4 h-4 text-emerald-600" />
            <span>
              {t('کاندیداهای رتبه‌بندی‌شده علت ریشه‌ای', 'Ranked Root Cause Candidates')} (
              {correlation.candidates.length})
            </span>
          </h3>
          <span className="text-[11px] text-[var(--text-muted)]">
            {t(
              'فرضیه‌های سیستمی تا زمان تایید اپراتور «احتمالی» باقی می‌مانند.',
              'System hypotheses remain potential until explicitly confirmed by an operator.'
            )}
          </span>
        </div>

        {correlation.candidates.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('شواهد کافی برای رتبه‌بندی کاندیداها یافت نشد.', 'No root-cause candidates could be scored.')}
          </p>
        ) : (
          <div className="space-y-4">
            {correlation.candidates.map((cand, idx) => (
              <div
                key={cand.service_id}
                className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[11px] font-bold text-[var(--text-muted)]">
                        #{idx + 1}
                      </span>
                      <span className="text-sm font-extrabold text-[var(--text-primary)]">
                        {cand.service_name}
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        ({cand.service_slug} · {cand.observed_health_status.toUpperCase()})
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold ${classificationToneClass(
                          cand.classification
                        )}`}
                      >
                        {classificationLabel(cand.classification, t)}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded border font-mono text-[11px] font-bold uppercase tabular-nums ${confidenceToneClass(
                          cand.confidence_level
                        )}`}
                      >
                        {Math.round(cand.score * 100)}% · {cand.confidence_level}
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        {cand.related_alert_ids.length} {t('هشدار', 'alerts')} ·{' '}
                        {cand.related_incident_ids.length} {t('رخداد', 'incidents')}
                      </span>
                    </div>
                  </div>

                  {canRecordDecision && !isClosed && (
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={actionBusy || cand.classification === 'confirmed_root_cause'}
                        onClick={() =>
                          void onRecordDecision({
                            target_type: 'root_cause_candidate',
                            decision: 'confirmed',
                            candidate_service_id: cand.service_id,
                            reason: decisionReason.trim(),
                          })
                        }
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-40 whitespace-nowrap"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>{t('تایید علت ریشه‌ای', 'Confirm Root Cause')}</span>
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy || cand.classification === 'rejected_by_operator'}
                        onClick={() =>
                          void onRecordDecision({
                            target_type: 'root_cause_candidate',
                            decision: 'rejected',
                            candidate_service_id: cand.service_id,
                            reason: decisionReason.trim(),
                          })
                        }
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-bold cursor-pointer disabled:opacity-40 whitespace-nowrap"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>{t('رد کردن', 'Reject')}</span>
                      </button>
                    </div>
                  )}
                </div>

                <p className="text-[var(--text-secondary)]">{cand.confidence_explanation}</p>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-[var(--border-subtle)]">
                  <div className="space-y-1">
                    <span className="font-bold text-emerald-700 dark:text-emerald-300 block">
                      {t('شواهد موافق', 'Supporting Evidence')} ({cand.supporting_evidence.length})
                    </span>
                    {cand.supporting_evidence.length === 0 ? (
                      <p className="text-[var(--text-muted)]">—</p>
                    ) : (
                      <ul className="list-disc list-inside space-y-0.5 text-[var(--text-secondary)]">
                        {cand.supporting_evidence.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div className="space-y-1">
                    <span className="font-bold text-amber-700 dark:text-amber-300 block">
                      {t('شواهد مخالف / خلأ داده', 'Contradicting Evidence / Gaps')} (
                      {cand.contradicting_evidence.length})
                    </span>
                    {cand.contradicting_evidence.length === 0 ? (
                      <p className="text-[var(--text-muted)]">—</p>
                    ) : (
                      <ul className="list-disc list-inside space-y-0.5 text-[var(--text-secondary)]">
                        {cand.contradicting_evidence.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>

                {cand.affected_downstream_services.length > 0 && (
                  <div className="pt-2 border-t border-[var(--border-subtle)] space-y-1.5">
                    <span className="font-bold text-[var(--text-muted)] block">
                      {t(
                        'سرویس‌های مصرف‌کننده پایین‌دستی (با وضعیت واقعی سلامت خودشان)',
                        'Downstream Services (Preserving Each Service Own Observed Health)'
                      )}
                    </span>
                    <div className="flex flex-wrap gap-2">
                      {cand.affected_downstream_services.map((ds) => (
                        <span
                          key={ds.service_id}
                          className="px-2.5 py-1 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono text-[11px]"
                        >
                          {ds.service_name} ({ds.impact_type}, {ds.hop_distance}-hop) ·{' '}
                          {ds.observed_health_status.toUpperCase()}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Correlated Alerts & Incidents Links */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-extrabold flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-emerald-600" />
          <span>
            {t('روابط همبستگی کشف‌شده', 'Persisted Correlation Links')} (
            {correlation.correlation_links.length})
          </span>
        </h3>
        {correlation.correlation_links.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t(
              'رویداد یا رخداد همبسته‌ای خارج از محدوده مستقل یافت نشد (هم‌زمانی به‌تنهایی باعث همبستگی نمی‌شود).',
              'No cross-signal correlation links matched structural or telemetry evidence rules.'
            )}
          </p>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {correlation.correlation_links.map((lnk) => {
              const targetTitle = lnk.related_alert
                ? `${lnk.related_alert.service_name}: ${lnk.related_alert.title}`
                : lnk.related_incident
                ? `${lnk.related_incident.service_name}: ${lnk.related_incident.title}`
                : lnk.correlation_rule_key;
              return (
                <div key={lnk.id} className="py-3 first:pt-0 last:pb-0 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="space-y-0.5">
                      <span className="font-bold text-[var(--text-primary)]">{targetTitle}</span>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-[var(--text-muted)]">
                        <span>{lnk.relationship_direction.toUpperCase()}</span>
                        <span>·</span>
                        <span>{lnk.correlation_rule_key}</span>
                        <span>·</span>
                        <span>
                          {Math.round(lnk.correlation_score * 100)}% ({lnk.confidence_level})
                        </span>
                        <span>·</span>
                        <span>{lnk.status.toUpperCase()}</span>
                      </div>
                    </div>
                    {canRecordDecision && !isClosed && (
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          disabled={actionBusy || lnk.status === 'accepted'}
                          onClick={() =>
                            void onRecordDecision({
                              target_type: 'correlation_link',
                              decision: 'accepted',
                              correlation_link_id: lnk.id,
                              reason: decisionReason.trim(),
                            })
                          }
                          className="px-2.5 py-1 rounded border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-bold cursor-pointer disabled:opacity-40"
                        >
                          {t('پذیرش', 'Accept')}
                        </button>
                        <button
                          type="button"
                          disabled={actionBusy || lnk.status === 'rejected'}
                          onClick={() =>
                            void onRecordDecision({
                              target_type: 'correlation_link',
                              decision: 'rejected',
                              correlation_link_id: lnk.id,
                              reason: decisionReason.trim(),
                            })
                          }
                          className="px-2.5 py-1 rounded border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 font-bold cursor-pointer disabled:opacity-40"
                        >
                          {t('رد', 'Reject')}
                        </button>
                      </div>
                    )}
                  </div>
                  {lnk.evidence_summary.supporting_evidence &&
                    lnk.evidence_summary.supporting_evidence.length > 0 && (
                      <p className="text-[11px] text-[var(--text-secondary)]">
                        {lnk.evidence_summary.supporting_evidence.join(' ')}
                      </p>
                    )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Epistemic Separation: Observed Facts vs Inferred Relationships & Telemetry Gaps */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">
            {t('حقایق مشاهده‌شده (Observed Facts)', 'Observed Facts')} ({correlation.observed_facts.length})
          </h3>
          <div className="space-y-2">
            {correlation.observed_facts.map((fact, idx) => (
              <div
                key={idx}
                className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-0.5"
              >
                <div className="flex items-center justify-between gap-2 font-mono text-[11px] text-[var(--text-muted)]">
                  <span>
                    {fact.fact_type.toUpperCase()} · {fact.service_name}
                  </span>
                  <span className="tabular-nums">{formatTimestamp(fact.timestamp)}</span>
                </div>
                <p className="text-[var(--text-primary)]">{fact.summary}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
          <div className="space-y-2">
            <h3 className="text-sm font-extrabold">
              {t('روابط استنباط‌شده (Inferred Topology)', 'Inferred Topology Relationships')} (
              {correlation.inferred_relationships.length})
            </h3>
            {correlation.inferred_relationships.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('مسیر آبشاری بالادستی استنباط نشد.', 'No upstream dependency cascades inferred.')}
              </p>
            ) : (
              <ul className="space-y-1.5">
                {correlation.inferred_relationships.map((rel, idx) => (
                  <li
                    key={idx}
                    className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
                  >
                    {rel.from_service} → {rel.to_service} ({rel.hop_distance}-hop {rel.dependency_type}
                    {rel.protocol && rel.protocol !== 'unspecified' ? `/${rel.protocol}` : ''})
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
            <h4 className="font-bold flex items-center gap-1.5 text-[var(--text-secondary)]">
              <Info className="w-3.5 h-3.5" />
              <span>{t('خلأهای تله‌متری و محدودیت‌های شواهد', 'Telemetry & Evidence Gaps')}</span>
            </h4>
            {correlation.telemetry_gaps.length === 0 ? (
              <p className="text-[var(--text-muted)]">
                {t('خلأ قابل‌توجهی در شواهد گزارش نشد.', 'No significant telemetry coverage gaps noted.')}
              </p>
            ) : (
              <ul className="list-disc list-inside space-y-1 text-[var(--text-secondary)]">
                {correlation.telemetry_gaps.map((gap, i) => (
                  <li key={i}>{gap}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      {/* Potentially Impacted SLOs & Error Budgets */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-extrabold">
          {t('SLOها و بودجه خطای در معرض اثر', 'Potentially Impacted SLOs & Error Budgets')} (
          {correlation.affected_slos.length})
        </h3>
        {correlation.affected_slos.length === 0 ? (
          <p className="text-[var(--text-muted)]">
            {t('SLO فعالی در محدوده سرویس‌های مرتبط ثبت نشده است.', 'No active SLOs found in this service dependency scope.')}
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {correlation.affected_slos.map((slo) => (
              <div
                key={slo.slo_id}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold">{slo.name}</span>
                  <span className="font-mono text-[11px] text-[var(--text-muted)] uppercase">
                    {slo.impact_type}
                  </span>
                </div>
                <p className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                  {slo.service_name}
                  {slo.environment_slug ? ` (${slo.environment_slug})` : ''} · target={slo.target_pct}%
                  {slo.current_sli_value !== null ? ` · current=${slo.current_sli_value}%` : ''}
                  {slo.remaining_budget_share_pct !== null
                    ? ` · remaining_budget=${slo.remaining_budget_share_pct}%`
                    : ''}
                  {slo.burn_rate !== null ? ` · burn=${slo.burn_rate}x` : ''}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Assessment Version History & Operator Decisions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <History className="w-4 h-4 text-emerald-600" />
            <span>
              {t('تاریخچه نسخه‌های ارزیابی', 'Assessment Version History')} (
              {correlation.assessment_history.length})
            </span>
          </h3>
          <div className="space-y-2">
            {correlation.assessment_history.map((hist) => (
              <div
                key={hist.id}
                className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2 font-mono text-[11px]"
              >
                <span>
                  v{hist.assessment_version} ({hist.trigger_reason}) →{' '}
                  {hist.top_candidate_service_name || 'insufficient'}
                  {hist.is_latest ? ' [LATEST]' : ''}
                </span>
                <span className="text-[var(--text-muted)] tabular-nums">
                  {formatTimestamp(hist.evaluated_at)}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">
            {t('سابقه تصمیمات اپراتور (Append-only)', 'Operator Decision Audit History')} (
            {correlation.operator_decisions.length})
          </h3>
          {correlation.operator_decisions.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('هنوز تصمیمی توسط اپراتور ثبت نشده است.', 'No operator correlation or RCA decisions recorded yet.')}
            </p>
          ) : (
            <div className="space-y-2">
              {correlation.operator_decisions.map((dec) => (
                <div
                  key={dec.id}
                  className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-0.5"
                >
                  <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                    <span className="font-bold">
                      {dec.decision.toUpperCase()} ·{' '}
                      {dec.candidate_service_name || dec.related_incident_title || dec.target_type}
                    </span>
                    <span className="text-[var(--text-muted)] tabular-nums">
                      {formatTimestamp(dec.decided_at)}
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">
                    {dec.decided_by_email}
                    {dec.reason ? ` — ${dec.reason}` : ''}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
