/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  HelpCircle,
  History,
  Info,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import type { IncidentDto } from '../../services/incidentApiService';
import {
  ActionEffectivenessAssessmentDto,
  ActionEffectivenessStatus,
  IncidentRecurrenceDetailDto,
  RecurrenceClassification,
  RecurrenceDecisionClassification,
  RecurrenceMatchDto,
  ReliabilityApiError,
  getIncidentRecurrence,
  recordRecurrenceDecision,
} from '../../services/reliabilityApiService';

interface LiveIncidentRecurrenceTabProps {
  orgSlug: string;
  incident: IncidentDto;
  onUpdated?: () => Promise<void> | void;
}

function formatDuration(seconds: number | null): string {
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

function classificationTone(cls: RecurrenceClassification): string {
  switch (cls) {
    case 'confirmed_relationship':
      return 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30';
    case 'potential_match':
      return 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/30';
    case 'insufficient_data':
      return 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30';
    default:
      return 'bg-[var(--bg-surface)] text-[var(--text-secondary)] border-[var(--border-subtle)]';
  }
}

function effectivenessTone(status: ActionEffectivenessStatus): string {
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

export const LiveIncidentRecurrenceTab: React.FC<LiveIncidentRecurrenceTabProps> = ({
  orgSlug,
  incident,
  onUpdated,
}) => {
  const { t, lang, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({
      bearerToken: apiBearerToken.trim() || undefined,
    }),
    [apiBearerToken]
  );

  const [obsWindowDays, setObsWindowDays] = useState<number>(30);
  const [data, setData] = useState<IncidentRecurrenceDetailDto | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [activeDecisionTarget, setActiveDecisionTarget] = useState<string | null>(null);
  const [decisionClass, setDecisionClass] =
    useState<RecurrenceDecisionClassification>('confirmed_relationship');
  const [decisionRationale, setDecisionRationale] = useState<string>('');
  const [submitting, setSubmitting] = useState<boolean>(false);

  const loadSeqRef = useRef<number>(0);

  const loadData = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const result = await getIncidentRecurrence(orgSlug, incident.id, obsWindowDays, clientOptions);
      if (seq !== loadSeqRef.current) return;
      setData(result);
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
  }, [orgSlug, incident.id, obsWindowDays, clientOptions]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const classLabel = (cls: RecurrenceClassification): string => {
    switch (cls) {
      case 'confirmed_relationship':
        return t('ارتباط تأییدشده (اپراتور)', 'Confirmed Relationship');
      case 'potential_match':
        return t('تطابق احتمالی (سیستمی)', 'Potential Match');
      case 'insufficient_data':
        return t('داده ناکافی', 'Insufficient Data');
      default:
        return t('تأییدنشده', 'Unconfirmed');
    }
  };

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

  const handleOpenDecision = (match: RecurrenceMatchDto) => {
    setActiveDecisionTarget(match.incident_id);
    setDecisionClass(
      match.classification === 'confirmed_relationship' ? 'unconfirmed' : 'confirmed_relationship'
    );
    setDecisionRationale('');
  };

  const handleSubmitDecision = async (e: React.FormEvent, relatedIncidentId: string) => {
    e.preventDefault();
    if (decisionRationale.trim().length < 3) {
      setError(
        t('ارائه دلیل مختصر (حداقل ۳ کاراکتر) الزامی است.', 'Please provide a brief rationale (at least 3 characters).')
      );
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await recordRecurrenceDecision(
        orgSlug,
        incident.id,
        {
          related_incident_id: relatedIncidentId,
          classification: decisionClass,
          rationale: decisionRationale.trim(),
        },
        clientOptions
      );
      setActiveDecisionTarget(null);
      setDecisionRationale('');
      pushToast(t('تصمیم تکرار با موفقیت ثبت شد.', 'Recurrence decision recorded.'), 'success');
      await loadData();
      if (onUpdated) await onUpdated();
    } catch (err) {
      setError(
        err instanceof ReliabilityApiError
          ? err.message
          : err instanceof Error
          ? err.message
          : String(err)
      );
    } finally {
      setSubmitting(false);
    }
  };

  const confirmedMatches = useMemo(() => {
    if (!data) return [];
    return [...data.prior_incidents, ...data.subsequent_incidents].filter(
      (m) => m.classification === 'confirmed_relationship'
    );
  }, [data]);

  const candidateMatches = useMemo(() => {
    if (!data) return [];
    return [...data.prior_incidents, ...data.subsequent_incidents].filter(
      (m) => m.classification !== 'confirmed_relationship'
    );
  }, [data]);

  const renderMatchCard = (match: RecurrenceMatchDto, direction: 'prior' | 'subsequent') => {
    const isEditing = activeDecisionTarget === match.incident_id;
    return (
      <div
        key={`${direction}-${match.incident_id}`}
        className="p-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] space-y-3"
        data-testid={`recurrence-match-${match.incident_id}`}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`px-2 py-0.5 rounded-md border text-[10px] font-bold ${classificationTone(
                  match.classification
                )}`}
              >
                {classLabel(match.classification)}
              </span>
              <span className="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[10px] font-semibold">
                {direction === 'prior' ? t('رخداد قبلی', 'Prior Incident') : t('رخداد بعدی', 'Subsequent Incident')}
              </span>
              <span className="px-2 py-0.5 rounded-md bg-[var(--bg-surface)] text-[10px] font-mono uppercase">
                {match.severity}
              </span>
              {match.is_human_confirmed && (
                <span className="inline-flex items-center gap-1 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                  <ShieldCheck className="w-3.5 h-3.5" />
                  {t('تصمیم انسانی', 'Operator Reviewed')}
                </span>
              )}
            </div>
            <h4 className="font-bold text-sm truncate">{match.title}</h4>
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-muted)]">
              <span>{match.service_name}</span>
              <span dir="ltr" className="font-mono">
                {formatTs(match.first_detected_at)}
              </span>
              <span dir="ltr" className="font-mono">
                {formatDuration(match.time_delta_seconds)}
              </span>
              <span dir="ltr" className="font-mono text-[10px]">
                {match.incident_id}
              </span>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Link
              to={match.investigation_url}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-semibold hover:bg-[var(--bg-panel)]"
            >
              <span>{t('شواهد', 'Evidence')}</span>
              <ExternalLink className="w-3 h-3" />
            </Link>
            <Link
              to={match.action_items_url}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-semibold hover:bg-[var(--bg-panel)]"
            >
              <span>{t('اقدامات', 'Action Items')}</span>
              <ExternalLink className="w-3 h-3" />
            </Link>
            {data?.can_decide && (
              <button
                type="button"
                onClick={() => (isEditing ? setActiveDecisionTarget(null) : handleOpenDecision(match))}
                className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-bold cursor-pointer"
              >
                {isEditing ? t('بستن', 'Close') : t('ثبت تصمیم', 'Review')}
              </button>
            )}
          </div>
        </div>

        {/* Explainable signals & reasons */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px]">
          <div className="space-y-1">
            <div className="font-bold text-[var(--text-secondary)]">
              {t('دلایل و شواهد پشتیبان', 'Reasons & Supporting Signals')}
            </div>
            <ul className="list-disc ps-4 space-y-0.5 text-[var(--text-secondary)]">
              {match.reasons.map((r, idx) => (
                <li key={idx}>{r}</li>
              ))}
            </ul>
            {match.supporting_signals.length > 0 && (
              <div className="flex flex-wrap gap-1 pt-1">
                {match.supporting_signals.map((sig) => (
                  <span
                    key={sig}
                    dir="ltr"
                    className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[10px]"
                  >
                    {sig}
                  </span>
                ))}
              </div>
            )}
          </div>
          <div className="space-y-1">
            <div className="font-bold text-[var(--text-secondary)]">
              {t('اطلاعات ناقص یا ناموجود', 'Missing Information')}
            </div>
            {match.missing_information.length > 0 ? (
              <div className="flex flex-wrap gap-1">
                {match.missing_information.map((m) => (
                  <span
                    key={m}
                    dir="ltr"
                    className="px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/25 text-amber-800 dark:text-amber-300 font-mono text-[10px]"
                  >
                    {m}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-[var(--text-muted)]">
                {t('هیچ نقص ساختاریافته‌ای گزارش نشده است.', 'No missing structured signals reported.')}
              </p>
            )}
            {match.decided_by_email && (
              <p className="text-[10px] text-[var(--text-muted)] pt-1">
                {t('بررسی‌شده توسط', 'Reviewed by')}{' '}
                <span dir="ltr" className="font-mono">
                  {match.decided_by_email}
                </span>{' '}
                ·{' '}
                <span dir="ltr" className="font-mono">
                  {formatTs(match.decided_at)}
                </span>
              </p>
            )}
          </div>
        </div>

        {/* Inline Operator Decision Form (no window.prompt) */}
        {isEditing && (
          <form
            onSubmit={(e) => void handleSubmitDecision(e, match.incident_id)}
            className="p-3 rounded-lg bg-[var(--bg-surface)] border border-emerald-500/30 space-y-2.5 text-xs"
            data-testid={`recurrence-decision-form-${match.incident_id}`}
          >
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <label className="space-y-1">
                <span className="font-semibold text-[11px]">{t('طبقه‌بندی', 'Classification')}</span>
                <select
                  value={decisionClass}
                  onChange={(e) => setDecisionClass(e.target.value as RecurrenceDecisionClassification)}
                  className="w-full px-2 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
                >
                  <option value="confirmed_relationship">
                    {t('ارتباط تأییدشده', 'Confirmed Relationship')}
                  </option>
                  <option value="unconfirmed">{t('تأییدنشده / غیرمرتبط', 'Unconfirmed / Unrelated')}</option>
                  <option value="insufficient_data">{t('داده ناکافی', 'Insufficient Data')}</option>
                </select>
              </label>
              <label className="sm:col-span-2 space-y-1">
                <span className="font-semibold text-[11px]">{t('دلیل تصمیم اپراتور *', 'Operator Rationale *')}</span>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={decisionRationale}
                  onChange={(e) => setDecisionRationale(e.target.value)}
                  placeholder={t(
                    'مثلاً خطای مشترک در همان سرویس و همان قانون هشدار',
                    'e.g., Same root trace and alert rule verified by on-call'
                  )}
                  className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
                />
              </label>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setActiveDecisionTarget(null)}
                className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] text-[11px] font-semibold cursor-pointer"
              >
                {t('انصراف', 'Cancel')}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-bold cursor-pointer disabled:opacity-60"
              >
                {submitting ? t('در حال ثبت...', 'Saving...') : t('ثبت تصمیم در خط زمانی', 'Save Decision')}
              </button>
            </div>
          </form>
        )}
      </div>
    );
  };

  const renderEffectivenessCard = (eff: ActionEffectivenessAssessmentDto) => (
    <div
      key={eff.action_item_id}
      className="p-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] space-y-2.5"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded-md border text-[10px] font-bold ${effectivenessTone(
                eff.effectiveness_status
              )}`}
            >
              {effLabel(eff.effectiveness_status)}
            </span>
            <span className="px-2 py-0.5 rounded-md bg-[var(--bg-surface)] text-[10px] font-mono">
              {eff.status} / {eff.verification_status}
            </span>
          </div>
          <h4 className="font-bold text-sm">{eff.title}</h4>
        </div>
        <Link
          to={`/org/${orgSlug}/incidents/${incident.id}?tab=action_items`}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-semibold"
        >
          <span>{t('مشاهده اقدام', 'Open Action')}</span>
          <ExternalLink className="w-3 h-3" />
        </Link>
      </div>
      <ul className="list-disc ps-4 text-[11px] text-[var(--text-secondary)] space-y-0.5">
        {eff.supporting_evidence.map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>
      <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)] space-y-1">
        <div className="font-bold text-[var(--text-secondary)] flex items-center gap-1">
          <Info className="w-3.5 h-3.5" />
          <span>{t('محدودیت‌ها و عدم اثبات علیت', 'Limitations & Non-Causal Disclaimer')}</span>
        </div>
        <ul className="list-disc ps-4 space-y-0.5">
          {eff.limitations.map((lim, i) => (
            <li key={i}>{lim}</li>
          ))}
        </ul>
      </div>
    </div>
  );

  return (
    <div dir={lang === 'fa' ? 'rtl' : 'ltr'} className="space-y-5 text-xs">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <div className="space-y-1">
          <h3 className="text-sm font-extrabold flex items-center gap-2">
            <History className="w-4 h-4 text-emerald-600" />
            <span>{t('تحلیل تکرار رخداد و اثربخشی اقدامات', 'Recurrence Analysis & Action Effectiveness')}</span>
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            {t(
              'تشابه عنوان به‌تنهایی هرگز معیار تکرار تأییدشده نیست؛ تنها تصمیم ثبت‌شده اپراتور ارتباط را تأیید می‌کند.',
              'Title similarity alone never confirms recurrence; only explicit operator decisions create confirmed relationships.'
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('بازه مشاهده اثربخشی', 'Observation window')}
            value={obsWindowDays}
            onChange={(e) => setObsWindowDays(Number(e.target.value))}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold"
          >
            <option value={7}>{t('مشاهده ۷ روز', '7d Observation')}</option>
            <option value={14}>{t('مشاهده ۱۴ روز', '14d Observation')}</option>
            <option value={30}>{t('مشاهده ۳۰ روز', '30d Observation')}</option>
            <option value={60}>{t('مشاهده ۶۰ روز', '60d Observation')}</option>
            <option value={90}>{t('مشاهده ۹۰ روز', '90d Observation')}</option>
          </select>
          <Link
            to={`/org/${orgSlug}/reliability`}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold"
          >
            <span>{t('داشبورد قابلیت اطمینان', 'Reliability Dashboard')}</span>
            <ExternalLink className="w-3.5 h-3.5" />
          </Link>
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {/* Error */}
      {error && (
        <div
          role="alert"
          className="p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 flex flex-wrap items-center justify-between gap-2"
        >
          <span className="font-semibold">{error}</span>
          <button
            type="button"
            onClick={() => void loadData()}
            className="px-2.5 py-1 rounded-lg border border-rose-500/40 font-bold cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        </div>
      )}

      {/* Loading */}
      {loading && !data && (
        <div className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-center text-[var(--text-muted)]">
          {t('در حال تحلیل تاریخچه تکرار...', 'Analyzing recurrence history...')}
        </div>
      )}

      {data && (
        <>
          {/* Summary strip */}
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[10px] text-[var(--text-muted)]">{t('کل رخدادهای مرتبط', 'Total Occurrences')}</div>
              <div className="text-lg font-extrabold font-mono mt-0.5">{data.summary.total_occurrences_including_focal}</div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-emerald-500/25">
              <div className="text-[10px] text-[var(--text-muted)]">{t('تأییدشده توسط اپراتور', 'Confirmed Related')}</div>
              <div className="text-lg font-extrabold font-mono text-emerald-700 dark:text-emerald-300 mt-0.5">
                {data.summary.confirmed_related_count}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-amber-500/25">
              <div className="text-[10px] text-[var(--text-muted)]">{t('تطابق احتمالی', 'Potential Matches')}</div>
              <div className="text-lg font-extrabold font-mono text-amber-700 dark:text-amber-300 mt-0.5">
                {data.summary.potential_match_count}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[10px] text-[var(--text-muted)] flex items-center gap-1">
                <Clock className="w-3 h-3" />
                {t('میانگین فاصله', 'Avg Interval')}
              </div>
              <div dir="ltr" className="text-base font-extrabold font-mono mt-0.5">
                {formatDuration(data.summary.avg_time_between_seconds)}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <div className="text-[10px] text-[var(--text-muted)]">{t('میانه فاصله', 'Median Interval')}</div>
              <div dir="ltr" className="text-base font-extrabold font-mono mt-0.5">
                {formatDuration(data.summary.median_time_between_seconds)}
              </div>
            </div>
          </div>

          {/* First / Latest occurrence timestamps */}
          <div className="flex flex-wrap gap-4 px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
            <span>
              {t('اولین رخداد:', 'First Occurrence:')}{' '}
              <strong dir="ltr" className="font-mono text-[var(--text-primary)]">
                {formatTs(data.summary.first_occurrence_at)}
              </strong>
            </span>
            <span>
              {t('آخرین رخداد:', 'Latest Occurrence:')}{' '}
              <strong dir="ltr" className="font-mono text-[var(--text-primary)]">
                {formatTs(data.summary.latest_occurrence_at)}
              </strong>
            </span>
          </div>

          {/* Confirmed Relationships */}
          <section className="space-y-2.5">
            <h4 className="text-xs font-extrabold uppercase tracking-wide flex items-center gap-1.5 text-emerald-700 dark:text-emerald-300">
              <CheckCircle2 className="w-4 h-4" />
              <span>
                {t('ارتباط‌های تأییدشده توسط اپراتور', 'Confirmed Relationships')} ({confirmedMatches.length})
              </span>
            </h4>
            {confirmedMatches.length === 0 ? (
              <div className="p-4 rounded-xl border border-dashed border-[var(--border-subtle)] text-[var(--text-muted)]">
                {t(
                  'هنوز هیچ ارتباط تکراری توسط اپراتور تأیید نشده است.',
                  'No operator-confirmed recurrence relationships yet.'
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                {confirmedMatches.map((m) =>
                  renderMatchCard(
                    m,
                    data.prior_incidents.some((p) => p.incident_id === m.incident_id) ? 'prior' : 'subsequent'
                  )
                )}
              </div>
            )}
          </section>

          {/* Potential / Unconfirmed / Insufficient Candidates */}
          <section className="space-y-2.5">
            <h4 className="text-xs font-extrabold uppercase tracking-wide flex items-center gap-1.5 text-amber-700 dark:text-amber-300">
              <HelpCircle className="w-4 h-4" />
              <span>
                {t('کاندیداهای احتمالی و موارد نیازمند بررسی', 'Potential Matches & Unconfirmed Candidates')} (
                {candidateMatches.length})
              </span>
            </h4>
            {candidateMatches.length === 0 ? (
              <div className="p-4 rounded-xl border border-dashed border-[var(--border-subtle)] text-[var(--text-muted)]">
                {t(
                  'هیچ رخداد هم‌سرویس یا کاندیدای تکراری دیگری در محدوده فعلی یافت نشد.',
                  'No other same-service or candidate recurrence incidents found.'
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                {candidateMatches.map((m) =>
                  renderMatchCard(
                    m,
                    data.prior_incidents.some((p) => p.incident_id === m.incident_id) ? 'prior' : 'subsequent'
                  )
                )}
              </div>
            )}
          </section>

          {/* Corrective Action Effectiveness */}
          <section className="space-y-2.5">
            <h4 className="text-xs font-extrabold uppercase tracking-wide flex items-center gap-1.5">
              <AlertTriangle className="w-4 h-4 text-sky-600" />
              <span>
                {t('مشاهدات اثربخشی اقدامات اصلاحی این رخداد', 'Action Item Effectiveness Observations')} (
                {data.action_effectiveness.length})
              </span>
            </h4>
            {data.action_effectiveness.length === 0 ? (
              <div className="p-4 rounded-xl border border-dashed border-[var(--border-subtle)] text-[var(--text-muted)]">
                {t(
                  'هیچ اقدام اصلاحی برای این رخداد ثبت نشده است.',
                  'No corrective action items are recorded for this incident.'
                )}
              </div>
            ) : (
              <div className="space-y-2.5">{data.action_effectiveness.map(renderEffectivenessCard)}</div>
            )}
          </section>
        </>
      )}
    </div>
  );
};
