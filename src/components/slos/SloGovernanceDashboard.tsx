/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  History,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  createReliabilityPolicyApi,
  decidePolicyReviewItemApi,
  evaluateReliabilityPoliciesApi,
  fetchPolicyReviewItems,
  fetchReliabilityPolicies,
  fetchSloGovernanceDashboard,
  fetchSloRevisions,
  pauseSloApi,
  resumeSloApi,
  updateReliabilityPolicyApi,
  type BurnRateState,
  type GovernanceDashboardItemDto,
  type ReliabilityPolicyDto,
  type ReliabilityPolicyReviewItemDto,
  type SloGovernanceDashboardDto,
  type SloPolicyRevisionDto,
} from '../../services/sloGovernanceApiService';

interface SloGovernanceDashboardProps {
  orgSlug: string;
}

const PAGE_SIZE = 10;

function burnBadgeStyle(state: BurnRateState): string {
  switch (state) {
    case 'exhausted':
      return 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30';
    case 'rapid':
      return 'bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30';
    case 'elevated':
      return 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30';
    case 'normal':
      return 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30';
    default:
      return 'bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30';
  }
}

export const SloGovernanceDashboard: React.FC<SloGovernanceDashboardProps> = ({ orgSlug }) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const [dashboard, setDashboard] = useState<SloGovernanceDashboardDto | null>(null);
  const [policies, setPolicies] = useState<ReliabilityPolicyDto[]>([]);
  const [reviewItems, setReviewItems] = useState<ReliabilityPolicyReviewItemDto[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<string>('');
  const [dataStatusFilter, setDataStatusFilter] = useState<string>('');
  const [offset, setOffset] = useState(0);

  const [revisionsOpenFor, setRevisionsOpenFor] = useState<string | null>(null);
  const [revisions, setRevisions] = useState<SloPolicyRevisionDto[]>([]);
  const [revisionsLoading, setRevisionsLoading] = useState(false);

  const [newPolicyName, setNewPolicyName] = useState('');
  const [newWarnBudget, setNewWarnBudget] = useState('75');
  const [newCritBurn, setNewCritBurn] = useState('6');
  const [newMinCoverage, setNewMinCoverage] = useState('90');
  const [creatingPolicy, setCreatingPolicy] = useState(false);
  const [evaluatingPolicies, setEvaluatingPolicies] = useState(false);

  const [decisionNotes, setDecisionNotes] = useState<Record<string, string>>({});

  const loadSeqRef = useRef(0);

  const loadAll = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const opts = { bearerToken: apiBearerToken };
      const [dashData, polData, revData] = await Promise.all([
        fetchSloGovernanceDashboard(opts, orgSlug, {
          status: statusFilter || undefined,
          data_status: dataStatusFilter || undefined,
          limit: PAGE_SIZE,
          offset,
        }),
        fetchReliabilityPolicies(opts, orgSlug),
        fetchPolicyReviewItems(opts, orgSlug),
      ]);
      if (seq !== loadSeqRef.current) return;
      setDashboard(dashData);
      setPolicies(polData.results);
      setReviewItems(revData.results);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [apiBearerToken, orgSlug, statusFilter, dataStatusFilter, offset]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handlePauseToggle = async (item: GovernanceDashboardItemDto) => {
    setBusyId(item.slo_id);
    setActionMessage(null);
    try {
      const opts = { bearerToken: apiBearerToken };
      if (item.status === 'paused') {
        await resumeSloApi(opts, orgSlug, item.slo_id, 'Resumed from governance dashboard');
        setActionMessage(t(`SLO «${item.name}» از سر گرفته شد.`, `Resumed SLO "${item.name}".`));
      } else {
        await pauseSloApi(opts, orgSlug, item.slo_id, 'Paused from governance dashboard');
        setActionMessage(t(`SLO «${item.name}» موقتاً متوقف شد.`, `Paused SLO "${item.name}".`));
      }
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleViewRevisions = async (sloId: string) => {
    if (revisionsOpenFor === sloId) {
      setRevisionsOpenFor(null);
      return;
    }
    setRevisionsOpenFor(sloId);
    setRevisionsLoading(true);
    try {
      const data = await fetchSloRevisions({ bearerToken: apiBearerToken }, orgSlug, sloId);
      setRevisions(data.results);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRevisionsLoading(false);
    }
  };

  const handleCreatePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPolicyName.trim()) return;
    setCreatingPolicy(true);
    setError(null);
    try {
      await createReliabilityPolicyApi({ bearerToken: apiBearerToken }, orgSlug, {
        name: newPolicyName.trim(),
        warning_budget_consumed_pct: Number(newWarnBudget) || 75,
        critical_burn_rate_threshold: Number(newCritBurn) || 6,
        min_window_coverage_pct: Number(newMinCoverage) || 90,
      });
      setNewPolicyName('');
      setActionMessage(
        t('سیاست قابلیت اطمینان با موفقیت ایجاد شد.', 'Reliability policy created.')
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreatingPolicy(false);
    }
  };

  const handleTogglePolicy = async (pol: ReliabilityPolicyDto) => {
    setBusyId(pol.id);
    try {
      await updateReliabilityPolicyApi({ bearerToken: apiBearerToken }, orgSlug, pol.id, {
        is_enabled: !pol.is_enabled,
      });
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const handleEvaluatePolicies = async () => {
    setEvaluatingPolicies(true);
    setError(null);
    try {
      const res = await evaluateReliabilityPoliciesApi(
        { bearerToken: apiBearerToken },
        orgSlug,
        true
      );
      setActionMessage(
        t(
          `ارزیابی انجام شد: ${res.triggers_count} هشدار مشاوره‌ای، ${res.review_items_created} مورد بازبینی جدید (بدون اقدام مخرب خودکار).`,
          `Evaluation complete: ${res.triggers_count} advisory warning(s), ${res.review_items_created} new review item(s) created (no automatic destructive actions).`
        )
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setEvaluatingPolicies(false);
    }
  };

  const handleReviewDecision = async (
    itemId: string,
    decision: 'acknowledged' | 'dismissed' | 'resolved'
  ) => {
    setBusyId(itemId);
    try {
      await decidePolicyReviewItemApi(
        { bearerToken: apiBearerToken },
        orgSlug,
        itemId,
        decision,
        decisionNotes[itemId] || ''
      );
      setActionMessage(
        t('تصمیم اپراتور با موفقیت ثبت شد.', 'Operator review decision recorded.')
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  if (loading && !dashboard) {
    return (
      <div
        role="status"
        className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-sm text-[var(--text-muted)]"
      >
        {t('در حال بارگذاری داشبورد حاکمیت SLO...', 'Loading SLO governance dashboard...')}
      </div>
    );
  }

  if (error && !dashboard) {
    return (
      <div className="p-6 rounded-xl bg-rose-500/10 border border-rose-500/30 space-y-3">
        <p className="text-sm font-semibold text-rose-700 dark:text-rose-300">{error}</p>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs font-semibold cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          {t('تلاش مجدد', 'Retry')}
        </button>
      </div>
    );
  }

  const summary = dashboard?.summary;
  const total = dashboard?.total ?? 0;

  return (
    <div className="space-y-6">
      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 flex items-center justify-between gap-3">
          <span className="text-xs text-rose-700 dark:text-rose-300">{error}</span>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="text-xs font-semibold underline cursor-pointer"
          >
            {t('تلاش مجدد', 'Retry')}
          </button>
        </div>
      )}

      {actionMessage && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{actionMessage}</span>
        </div>
      )}

      {/* Summary KPI Grid */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          {[
            { label: t('سالم', 'Healthy'), val: summary.healthy_slos, tone: 'text-emerald-600' },
            {
              label: t('نزدیک به اتمام', 'Approaching Exhaustion'),
              val: summary.approaching_exhaustion,
              tone: 'text-amber-600',
            },
            { label: t('اتمام بودجه', 'Exhausted'), val: summary.exhausted_slos, tone: 'text-rose-600' },
            {
              label: t('هشدار نرخ سوخت', 'Burn-Rate Warnings'),
              val: summary.burn_rate_warnings,
              tone: 'text-orange-600',
            },
            {
              label: t('نقض تاییدشده', 'Confirmed Breaches'),
              val: summary.confirmed_breaches,
              tone: 'text-rose-700',
            },
            {
              label: t('داده ناکافی', 'Insufficient Data'),
              val: summary.insufficient_data,
              tone: 'text-slate-600',
            },
          ].map((card) => (
            <div
              key={card.label}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]"
            >
              <div className="text-xs text-[var(--text-muted)]">{card.label}</div>
              <div className={`text-2xl font-bold mt-1 tabular-nums ${card.tone}`} dir="ltr">
                {card.val}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Advisory Guardrail Notice & Filters */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-2 max-w-2xl">
          <ShieldCheck className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
          <p className="text-xs text-[var(--text-secondary)]">
            {t(
              'سیاست‌های قابلیت اطمینان صرفاً مشاوره‌ای هستند: هیچ استقرار یا سرویسی به‌صورت خودکار مسدود یا بازآغاز نمی‌شود و تمام تصمیمات نیازمند تایید انسانی و ثبت تاریخچه هستند.',
              'Reliability policies are strictly advisory: deployments and services are never automatically blocked or restarted, and all decisions remain human-reviewed and auditable.'
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('فیلتر وضعیت SLO', 'Filter SLO status')}
            value={statusFilter}
            onChange={(e) => {
              setOffset(0);
              setStatusFilter(e.target.value);
            }}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه وضعیت‌ها', 'All statuses')}</option>
            <option value="active">{t('فعال', 'Active')}</option>
            <option value="paused">{t('متوقف‌شده', 'Paused')}</option>
            <option value="archived">{t('آرشیوشده', 'Archived')}</option>
          </select>
          <select
            aria-label={t('فیلتر وضعیت تله‌متری', 'Filter telemetry status')}
            value={dataStatusFilter}
            onChange={(e) => {
              setOffset(0);
              setDataStatusFilter(e.target.value);
            }}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          >
            <option value="">{t('همه وضعیت‌های داده', 'All data statuses')}</option>
            <option value="healthy">healthy</option>
            <option value="warning">warning</option>
            <option value="breaching">breaching</option>
            <option value="exhausted">exhausted</option>
            <option value="insufficient_telemetry">insufficient_telemetry</option>
            <option value="no_data">no_data</option>
          </select>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            {t('بروزرسانی', 'Refresh')}
          </button>
        </div>
      </div>

      {/* Data Completeness Warnings */}
      {dashboard && dashboard.data_completeness_warnings.length > 0 && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 space-y-2">
          <div className="flex items-center gap-2 text-xs font-bold text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>
              {t(
                'هشدار کامل نبودن داده‌ها (به‌عنوان نقض تاییدشده گزارش نمی‌شوند)',
                'Data Completeness Warnings (Never claimed as confirmed SLO breaches)'
              )}
            </span>
          </div>
          <ul className="space-y-1 text-xs text-amber-900/90 dark:text-amber-200/90">
            {dashboard.data_completeness_warnings.slice(0, 5).map((w) => (
              <li key={w.slo_id}>
                <span className="font-semibold">{w.slo_name}</span> ({w.service_slug}) —{' '}
                <span dir="ltr" className="font-mono">
                  {w.window_coverage_pct.toFixed(1)}%
                </span>{' '}
                · {w.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* SLO Governance Table */}
      <div className="rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
              <th className="p-3 text-start">{t('SLO / سرویس', 'SLO / Service')}</th>
              <th className="p-3 text-start">{t('وضعیت', 'Status')}</th>
              <th className="p-3 text-start">{t('SLI / هدف', 'SLI / Target')}</th>
              <th className="p-3 text-start">{t('بودجه مصرف‌شده', 'Budget Consumed')}</th>
              <th className="p-3 text-start">{t('نرخ سوخت', 'Burn Rate')}</th>
              <th className="p-3 text-start">{t('پوشش پنجره', 'Coverage')}</th>
              <th className="p-3 text-end">{t('اقدامات', 'Actions')}</th>
            </tr>
          </thead>
          <tbody>
            {dashboard && dashboard.results.length === 0 ? (
              <tr>
                <td colSpan={7} className="p-6 text-center text-[var(--text-muted)]">
                  {t('هیچ SLO مطابق فیلترها یافت نشد.', 'No SLOs match the active filters.')}
                </td>
              </tr>
            ) : (
              dashboard?.results.map((item) => (
                <React.Fragment key={item.slo_id}>
                  <tr className="border-b border-[var(--border-subtle)] last:border-b-0">
                    <td className="p-3">
                      <div className="font-bold">{item.name}</div>
                      <div className="text-[var(--text-muted)] flex items-center gap-2 mt-0.5">
                        <Link
                          to={`/org/${orgSlug}/slos/services/${item.service_id}`}
                          className="underline hover:text-emerald-600"
                        >
                          {item.service_name}
                        </Link>
                        <span dir="ltr" className="font-mono">
                          v{item.current_version}
                        </span>
                      </div>
                    </td>
                    <td className="p-3">
                      <div className="font-semibold">{item.status}</div>
                      <div className="text-[var(--text-muted)]">
                        {item.is_confirmed_breach
                          ? t('نقض تاییدشده', 'Confirmed breach')
                          : item.is_incomplete_window
                          ? t('ناقص / مقدماتی', 'Provisional')
                          : item.data_status}
                      </div>
                    </td>
                    <td className="p-3 font-mono tabular-nums" dir="ltr">
                      {item.sli_value != null ? `${item.sli_value.toFixed(3)}%` : '—'} /{' '}
                      {item.target_pct}%
                    </td>
                    <td className="p-3 font-mono tabular-nums" dir="ltr">
                      {item.consumed_error_budget_pct != null
                        ? `${item.consumed_error_budget_pct.toFixed(1)}%`
                        : '—'}
                    </td>
                    <td className="p-3">
                      <span
                        className={`inline-block px-2 py-0.5 rounded border text-[11px] font-semibold ${burnBadgeStyle(
                          item.burn_rate_state
                        )}`}
                      >
                        {item.burn_rate_state}
                        {item.burn_rate != null ? ` (${item.burn_rate.toFixed(2)}x)` : ''}
                      </span>
                    </td>
                    <td className="p-3 font-mono tabular-nums" dir="ltr">
                      {item.window_coverage_pct.toFixed(1)}%
                    </td>
                    <td className="p-3">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => void handleViewRevisions(item.slo_id)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] cursor-pointer"
                          title={t('تاریخچه نسخه‌ها', 'Revision history')}
                        >
                          <History className="w-3.5 h-3.5" />
                        </button>
                        {item.status !== 'archived' && (
                          <button
                            type="button"
                            disabled={busyId === item.slo_id}
                            onClick={() => void handlePauseToggle(item)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] cursor-pointer disabled:opacity-50"
                          >
                            {item.status === 'paused' ? (
                              <>
                                <PlayCircle className="w-3.5 h-3.5 text-emerald-600" />
                                {t('ادامه', 'Resume')}
                              </>
                            ) : (
                              <>
                                <PauseCircle className="w-3.5 h-3.5 text-amber-600" />
                                {t('توقف', 'Pause')}
                              </>
                            )}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                  {revisionsOpenFor === item.slo_id && (
                    <tr className="bg-[var(--bg-surface)] border-b border-[var(--border-subtle)]">
                      <td colSpan={7} className="p-4">
                        <div className="text-xs font-bold mb-2">
                          {t('تاریخچه تغییرات تعریف SLO', 'SLO Policy Revision History')}
                        </div>
                        {revisionsLoading ? (
                          <div className="text-xs text-[var(--text-muted)]">
                            {t('در حال بارگذاری...', 'Loading...')}
                          </div>
                        ) : (
                          <ul className="space-y-1.5 text-xs">
                            {revisions.map((rev) => (
                              <li key={rev.id} className="flex flex-wrap items-center gap-3">
                                <span dir="ltr" className="font-mono font-bold">
                                  v{rev.version}
                                </span>
                                <span>{rev.status}</span>
                                <span dir="ltr" className="font-mono">
                                  target={rev.target_pct}% · window={rev.window_days}d
                                </span>
                                <span className="text-[var(--text-muted)]">{rev.change_reason}</span>
                                <span dir="ltr" className="font-mono text-[var(--text-muted)]">
                                  {rev.effective_from}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Bounded Pagination */}
      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between text-xs">
          <span className="text-[var(--text-muted)]" dir="ltr">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} / {total}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              className="px-3 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
            >
              {t('قبلی', 'Previous')}
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
              className="px-3 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40 cursor-pointer"
            >
              {t('بعدی', 'Next')}
            </button>
          </div>
        </div>
      )}

      {/* Reliability Policies Section */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold">
              {t('سیاست‌های قابلیت اطمینان سازمان', 'Organization Reliability Policies')}
            </h3>
            <p className="text-xs text-[var(--text-muted)]">
              {t(
                'تعریف آستانه هشدار بودجه خطا، نرخ سوخت بحرانی و حداقل پوشش داده.',
                'Configure budget warning, critical burn-rate, and minimum coverage thresholds.'
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/org/${orgSlug}/policies?tab=engine`}
              className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] text-xs font-semibold hover:border-emerald-500/40"
            >
              {t('موتور سیاست عملیاتی', 'Policy Engine')}
            </Link>
            <button
              type="button"
              disabled={evaluatingPolicies}
              onClick={() => void handleEvaluatePolicies()}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              {evaluatingPolicies
                ? t('در حال ارزیابی...', 'Evaluating...')
                : t('ارزیابی سیاست‌ها', 'Evaluate Policies')}
            </button>
          </div>
        </div>

        <form onSubmit={(e) => void handleCreatePolicy(e)} className="grid grid-cols-1 md:grid-cols-5 gap-2">
          <input
            type="text"
            required
            placeholder={t('نام سیاست جدید', 'New policy name')}
            value={newPolicyName}
            onChange={(e) => setNewPolicyName(e.target.value)}
            className="md:col-span-2 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
          />
          <input
            type="number"
            aria-label={t('آستانه هشدار بودجه (%)', 'Warning budget threshold (%)')}
            value={newWarnBudget}
            onChange={(e) => setNewWarnBudget(e.target.value)}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
            placeholder="Warn %"
          />
          <input
            type="number"
            step="0.5"
            aria-label={t('نرخ سوخت بحرانی (x)', 'Critical burn rate (x)')}
            value={newCritBurn}
            onChange={(e) => setNewCritBurn(e.target.value)}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
            placeholder="Crit burn"
          />
          <button
            type="submit"
            disabled={creatingPolicy}
            className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
          >
            {t('ایجاد سیاست', 'Create Policy')}
          </button>
        </form>

        <div className="space-y-2">
          {policies.map((pol) => (
            <div
              key={pol.id}
              className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <div>
                <div className="font-bold">
                  {pol.name}{' '}
                  <span className="font-normal text-[var(--text-muted)]">
                    ({pol.service_slug ?? t('کل سازمان', 'Org-wide')})
                  </span>
                </div>
                <div className="text-[var(--text-muted)] font-mono" dir="ltr">
                  warn={pol.warning_budget_consumed_pct}% · elev={pol.elevated_burn_rate_threshold}x ·
                  rapid={pol.rapid_burn_rate_threshold}x · crit={pol.critical_burn_rate_threshold}x ·
                  min_cov={pol.min_window_coverage_pct}%
                </div>
              </div>
              <button
                type="button"
                disabled={busyId === pol.id}
                onClick={() => void handleTogglePolicy(pol)}
                className="px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-semibold cursor-pointer"
              >
                {pol.is_enabled ? t('غیرفعال کردن', 'Disable') : t('فعال کردن', 'Enable')}
              </button>
            </div>
          ))}
          {policies.length === 0 && (
            <p className="text-xs text-[var(--text-muted)]">
              {t('هنوز سیاستی تعریف نشده است.', 'No reliability policies configured yet.')}
            </p>
          )}
        </div>
      </div>

      {/* Review Items Queue */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <h3 className="text-sm font-bold">
          {t('صف بازبینی انسانی سیاست‌ها', 'Reliability Policy Review Queue')}
        </h3>
        {reviewItems.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">
            {t('مورد بازبینی بازی وجود ندارد.', 'No policy review items recorded yet.')}
          </p>
        ) : (
          <div className="space-y-3">
            {reviewItems.map((item) => (
              <div
                key={item.id}
                className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-bold">{item.title}</div>
                  <span className="font-mono text-[var(--text-muted)]">
                    {item.severity} · {item.status}
                  </span>
                </div>
                <p className="text-[var(--text-secondary)]">{item.explanation}</p>
                <p className="text-emerald-700 dark:text-emerald-300">
                  <strong>{t('توصیه:', 'Recommendation:')}</strong> {item.recommended_action}
                </p>
                {item.status === 'open' && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <input
                      type="text"
                      placeholder={t('یادداشت اپراتور', 'Operator rationale note')}
                      value={decisionNotes[item.id] || ''}
                      onChange={(e) =>
                        setDecisionNotes((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      className="flex-1 min-w-[180px] px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
                    />
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleReviewDecision(item.id, 'acknowledged')}
                      className="px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)] font-semibold cursor-pointer"
                    >
                      {t('تایید مشاهده', 'Acknowledge')}
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleReviewDecision(item.id, 'resolved')}
                      className="px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold cursor-pointer"
                    >
                      {t('حل‌شده', 'Resolve')}
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleReviewDecision(item.id, 'dismissed')}
                      className="px-2.5 py-1 rounded border border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold cursor-pointer"
                    >
                      {t('رد', 'Dismiss')}
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
