/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, ArrowLeft, RefreshCw } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  fetchServiceReliabilityDetail,
  type ServiceReliabilityDetailDto,
} from '../../services/sloGovernanceApiService';

interface ServiceReliabilityDetailViewProps {
  orgSlug: string;
  serviceId: string;
}

export const ServiceReliabilityDetailView: React.FC<ServiceReliabilityDetailViewProps> = ({
  orgSlug,
  serviceId,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const [detail, setDetail] = useState<ServiceReliabilityDetailDto | null>(null);
  const [windowDays, setWindowDays] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const loadSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const data = await fetchServiceReliabilityDetail(
        { bearerToken: apiBearerToken },
        orgSlug,
        serviceId,
        windowDays
      );
      if (seq !== loadSeqRef.current) return;
      setDetail(data);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, [apiBearerToken, orgSlug, serviceId, windowDays]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading && !detail) {
    return (
      <div
        role="status"
        className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-sm text-[var(--text-muted)]"
      >
        {t('در حال بارگذاری وضعیت قابلیت اطمینان سرویس...', 'Loading service reliability view...')}
      </div>
    );
  }

  if (error && !detail) {
    return (
      <div className="p-6 rounded-xl bg-rose-500/10 border border-rose-500/30 space-y-3">
        <p className="text-sm font-semibold text-rose-700 dark:text-rose-300">{error}</p>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          {t('تلاش مجدد', 'Retry')}
        </button>
      </div>
    );
  }

  if (!detail) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to={`/org/${orgSlug}/slos`}
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-600 hover:underline"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          {t('بازگشت به SLOها', 'Back to SLOs')}
        </Link>
        <div className="flex items-center gap-2">
          <select
            aria-label={t('بازه زمانی', 'Time window')}
            value={windowDays}
            onChange={(e) => setWindowDays(Number(e.target.value))}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
          >
            <option value={7}>7d</option>
            <option value={30}>30d</option>
            <option value={90}>90d</option>
          </select>
          <Link
            to={`/org/${orgSlug}/reliability`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold hover:border-emerald-500"
          >
            {t('تحلیل تکرار (L5)', 'L5 Reliability Intelligence')}
          </Link>
          <Link
            to={`/org/${orgSlug}/action-items`}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold hover:border-emerald-500"
          >
            {t('اقدامات اصلاحی (L4)', 'L4 Action Items')}
          </Link>
        </div>
      </div>

      {/* Cross-Layer Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <div className="text-xs text-[var(--text-muted)]">{t('SLOهای سرویس', 'Service SLOs')}</div>
          <div className="text-2xl font-bold mt-1 tabular-nums" dir="ltr">
            {detail.slos.length}
          </div>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <div className="text-xs text-[var(--text-muted)]">
            {t('تکرارهای تاییدشده (L5)', 'Confirmed Recurrences (L5)')}
          </div>
          <div className="text-2xl font-bold mt-1 tabular-nums" dir="ltr">
            {detail.recurrence_summary.confirmed_recurrence_links}
          </div>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <div className="text-xs text-[var(--text-muted)]">
            {t('اقدامات باز (L4)', 'Open Action Items (L4)')}
          </div>
          <div className="text-2xl font-bold mt-1 tabular-nums" dir="ltr">
            {detail.action_items_summary.open}
          </div>
        </div>
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <div className="text-xs text-[var(--text-muted)]">
            {t('بازبینی‌های باز سیاست', 'Open Policy Reviews')}
          </div>
          <div className="text-2xl font-bold mt-1 tabular-nums" dir="ltr">
            {detail.open_policy_reviews}
          </div>
        </div>
      </div>

      {/* Burn-Rate Rationale */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
        <strong className="text-[var(--text-primary)]">
          {t('منطق آستانه‌های نرخ سوخت:', 'Burn-Rate Threshold Rationale:')}
        </strong>{' '}
        {detail.burn_rate_thresholds_rationale.explanation}
      </div>

      {/* Service SLOs & Measurement Models */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {detail.slos.map((slo) => (
          <div
            key={slo.id}
            className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold">{slo.name}</h3>
                <p className="text-[var(--text-muted)]">
                  {slo.sli_type} · {slo.window_days}d · v{slo.current_version} · {slo.status}
                </p>
              </div>
              <span className="font-semibold">
                {slo.is_confirmed_breach
                  ? t('نقض تاییدشده', 'Confirmed breach')
                  : slo.is_incomplete_window
                  ? t('ناقص / مقدماتی', 'Provisional')
                  : slo.burn_rate_state}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2 font-mono tabular-nums pt-1" dir="ltr">
              <div>
                SLI: {slo.sli_value != null ? `${slo.sli_value.toFixed(3)}%` : '—'} / {slo.target_pct}%
              </div>
              <div>
                Budget Used:{' '}
                {slo.consumed_error_budget_pct != null
                  ? `${slo.consumed_error_budget_pct.toFixed(1)}%`
                  : '—'}
              </div>
              <div>
                Burn: {slo.burn_rate != null ? `${slo.burn_rate.toFixed(2)}x` : '—'} (short:{' '}
                {slo.short_window_burn_rate != null ? `${slo.short_window_burn_rate.toFixed(2)}x` : '—'}
                )
              </div>
              <div>Coverage: {slo.window_coverage_pct.toFixed(1)}%</div>
            </div>
            <div className="text-[var(--text-muted)] pt-1 border-t border-[var(--border-subtle)]">
              <span dir="ltr" className="font-mono">
                {slo.measurement_model.formula}
              </span>{' '}
              — good={slo.measurement_model.good_events}, bad={slo.measurement_model.bad_events},
              total={slo.measurement_model.total_events}
            </div>
          </div>
        ))}
      </div>

      {/* Policy Warnings */}
      {detail.policy_warnings.length > 0 && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 space-y-2 text-xs">
          <div className="flex items-center gap-2 font-bold text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{t('هشدارهای سیاست قابلیت اطمینان', 'Reliability Policy Warnings')}</span>
          </div>
          {detail.policy_warnings.map((w, idx) => (
            <div key={`${w.policy_id}-${w.slo_id}-${idx}`}>
              <strong>{w.title}</strong>: {w.explanation} — <em>{w.recommended_action}</em>
            </div>
          ))}
        </div>
      )}

      {/* Correlated Incidents */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-bold">
          {t('رخدادهای مرتبط و وضعیت SLO', 'Correlated Incidents & SLO Context')}
        </h3>
        {detail.related_incidents.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">
            {t('رخدادی در این بازه زمانی یافت نشد.', 'No incidents found in this window.')}
          </p>
        ) : (
          <ul className="space-y-2 text-xs">
            {detail.related_incidents.map((inc) => (
              <li
                key={inc.id}
                className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2"
              >
                <div>
                  <Link
                    to={`/org/${orgSlug}/incidents/${inc.id}`}
                    className="font-bold text-emerald-600 hover:underline"
                  >
                    {inc.title}
                  </Link>
                  <div className="text-[var(--text-muted)]">
                    {inc.severity} · {inc.status} · <span dir="ltr">{inc.created_at}</span>
                  </div>
                </div>
                {inc.slo_context && (
                  <div className="text-end">
                    <div className="font-semibold">
                      {inc.slo_context.relation_type === 'confirmed_link'
                        ? t('پیوند تاییدشده', 'Confirmed link')
                        : t('همبستگی زمانی', 'Temporal correlation')}
                    </div>
                    <div className="text-[var(--text-muted)] font-mono" dir="ltr">
                      {inc.slo_context.slo_name} · {inc.slo_context.data_status}
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Recommended Follow-ups & Historical Revisions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <h3 className="text-sm font-bold">
            {t('اقدامات پیگیری پیشنهادی', 'Recommended Follow-Up Actions')}
          </h3>
          {detail.recommended_followups.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('اقدام فوری پیشنهادی وجود ندارد.', 'No urgent follow-ups suggested.')}
            </p>
          ) : (
            <ul className="list-disc ps-4 space-y-1">
              {detail.recommended_followups.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          )}
        </div>
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <h3 className="text-sm font-bold">
            {t('تاریخچه نسخه‌های تعریف SLO', 'Historical SLO Policy Revisions')}
          </h3>
          {detail.recent_revisions.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('تغییری ثبت نشده است.', 'No policy revisions recorded.')}
            </p>
          ) : (
            <ul className="space-y-1">
              {detail.recent_revisions.map((rev) => (
                <li key={rev.id} className="flex flex-wrap gap-2">
                  <span className="font-mono font-bold" dir="ltr">
                    v{rev.version}
                  </span>
                  <span>{rev.slo_name}</span>
                  <span className="font-mono text-[var(--text-muted)]" dir="ltr">
                    {rev.target_pct}% / {rev.window_days}d
                  </span>
                  <span className="text-[var(--text-muted)]">{rev.change_reason}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
};
