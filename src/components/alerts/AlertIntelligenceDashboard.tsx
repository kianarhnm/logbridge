/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Layers,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  AlertIntelligenceApiError,
  AlertIntelligenceDashboardDto,
  decideAlertGroupMember,
  getAlertIntelligenceDashboard,
  listPersistedAlertGroups,
  PersistedAlertGroupDto,
  RelationshipClassification,
} from '../../services/alertIntelligenceApiService';
import { ApiClientOptions } from '../../services/operationsApiService';
import { EmptyState } from '../ui/EmptyState';

interface AlertIntelligenceDashboardProps {
  orgSlug: string;
  clientOptions: ApiClientOptions;
  canManageAlerts: boolean;
}

function formatDurationSeconds(val: number | null): string {
  if (val === null || !Number.isFinite(val)) return '—';
  if (val < 60) return `${Math.round(val)}s`;
  if (val < 3600) return `${(val / 60).toFixed(1)}m`;
  return `${(val / 3600).toFixed(1)}h`;
}

function formatConversionRate(val: number | null): string {
  if (val === null || !Number.isFinite(val)) return '—';
  return `${(val * 100).toFixed(1)}%`;
}

function relationshipBadgeClass(cls: RelationshipClassification): string {
  switch (cls) {
    case 'confirmed_relationship':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
    case 'potential_relationship':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300';
    case 'insufficient_data':
      return 'border-slate-500/40 bg-slate-500/10 text-slate-600 dark:text-slate-300';
    default:
      return 'border-zinc-500/40 bg-zinc-500/10 text-zinc-700 dark:text-zinc-300';
  }
}

export const AlertIntelligenceDashboard: React.FC<AlertIntelligenceDashboardProps> = ({
  orgSlug,
  clientOptions,
  canManageAlerts,
}) => {
  const { t, pushToast } = useUiPreferences();
  const [windowDays, setWindowDays] = useState<number>(30);
  const [dashboard, setDashboard] = useState<AlertIntelligenceDashboardDto | null>(null);
  const [groups, setGroups] = useState<PersistedAlertGroupDto[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);

  const [decisionNote, setDecisionNote] = useState<Record<string, string>>({});
  const [decisionBusyKey, setDecisionBusyKey] = useState<string | null>(null);

  // Stale-response guard across org/filter switches
  const loadSeqRef = useRef<number>(0);

  const loadData = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setErrorMessage(null);
    setErrorStatus(null);
    try {
      const [dashRes, groupsRes] = await Promise.all([
        getAlertIntelligenceDashboard(orgSlug, { window_days: windowDays, limit: 20 }, clientOptions),
        listPersistedAlertGroups(orgSlug, { limit: 30 }, clientOptions),
      ]);
      if (seq !== loadSeqRef.current) return;
      setDashboard(dashRes);
      setGroups(groupsRes);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setDashboard(null);
      setGroups([]);
      if (err instanceof AlertIntelligenceApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [orgSlug, windowDays, clientOptions]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleGroupDecision = async (
    groupId: string,
    alertId: string,
    decision: 'confirm' | 'reject',
    nextClassification: RelationshipClassification
  ) => {
    const key = `${groupId}:${alertId}`;
    const note = (decisionNote[key] || '').trim();
    if (note.length < 5) {
      pushToast(
        t(
          'برای ثبت تصمیم اپراتور حداقل ۵ کاراکتر توضیح لازم است.',
          'Please enter at least 5 characters of rationale before saving your decision.'
        ),
        'error'
      );
      return;
    }
    setDecisionBusyKey(key);
    try {
      const updated = await decideAlertGroupMember(
        orgSlug,
        groupId,
        {
          alert_id: alertId,
          relationship_classification: nextClassification,
          decision,
          operator_note: note,
        },
        clientOptions
      );
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setDecisionNote((prev) => ({ ...prev, [key]: '' }));
      pushToast(
        t('تصمیم اپراتور روی عضو گروه ثبت شد.', 'Operator decision recorded for group member.'),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setDecisionBusyKey(null);
    }
  };

  if (loading) {
    return (
      <div className="space-y-4" aria-busy="true">
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[1, 2, 3, 4].map((i) => (
            <div
              key={i}
              className="h-24 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
        <div className="h-44 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      </div>
    );
  }

  if (errorMessage) {
    return (
      <div
        role="alert"
        className="p-5 rounded-xl bg-[var(--bg-card)] border border-rose-500/40 space-y-3 text-xs"
      >
        <div className="flex items-center gap-2 font-bold text-rose-600 dark:text-rose-400">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>
            {t('خطا در بارگذاری هوش هشدار', 'Failed to load Alert Intelligence')}
            {errorStatus ? ` (${errorStatus})` : ''}
          </span>
        </div>
        <p className="text-[var(--text-secondary)]">{errorMessage}</p>
        <button
          type="button"
          onClick={() => void loadData()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('تلاش مجدد', 'Retry')}</span>
        </button>
      </div>
    );
  }

  const summary = dashboard?.summary;

  return (
    <div className="space-y-6 text-xs">
      {/* Controls & Transparent On-Demand Calculation Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <div className="space-y-1 max-w-2xl">
          <div className="flex items-center gap-2 font-extrabold text-sm text-[var(--text-primary)]">
            <Activity className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>{t('داشبورد هوش هشدار و کاهش نویز (L7)', 'Alert Intelligence & Noise Reduction (L7)')}</span>
          </div>
          <p className="text-[11px] text-[var(--text-secondary)] leading-relaxed">
            {t(
              'محاسبه وضعیت تاخیر و ارجاع به‌صورت درخواستی (on-demand) انجام می‌شود؛ هیچ زمان‌بند پس‌زمینه یا اعلان خارجی (SMS/Slack/PagerDuty) ارسال نمی‌شود. حل شدن هشدار هرگز رخداد مرتبط را به‌صورت خودکار نمی‌بندد.',
              'Overdue and escalation-due states are calculated on demand. No background scheduler or external notification delivery is active. Resolving an alert never auto-resolves linked incidents.'
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('بازه تحلیل هوش هشدار', 'Alert analytics window')}
            value={windowDays}
            onChange={(e) => setWindowDays(Number(e.target.value) || 30)}
            className="px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
          >
            <option value={7}>{t('۷ روز اخیر', 'Last 7 days')}</option>
            <option value={30}>{t('۳۰ روز اخیر', 'Last 30 days')}</option>
            <option value={90}>{t('۹۰ روز اخیر', 'Last 90 days')}</option>
          </select>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
          <Link
            to={`/org/${orgSlug}/slos`}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] font-semibold hover:border-emerald-500/40"
          >
            {t('حاکمیت SLO', 'SLO Governance')}
          </Link>
          <Link
            to={`/org/${orgSlug}/reliability`}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] font-semibold hover:border-emerald-500/40"
          >
            {t('تحلیل پایداری', 'Reliability Intelligence')}
          </Link>
          <Link
            to={`/org/${orgSlug}/policies?tab=engine`}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] font-semibold hover:border-emerald-500/40"
          >
            {t('موتور سیاست', 'Policy Engine')}
          </Link>
        </div>
      </div>

      {/* KPI Grid */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
            <div className="text-[11px] text-[var(--text-muted)] font-semibold">
              {t('کل هشدارها / بدون تایید', 'Total / Unacknowledged')}
            </div>
            <div className="text-xl font-black font-mono tabular-nums text-[var(--text-primary)]">
              {summary.total_alerts} <span className="text-sm text-rose-600 dark:text-rose-400">/ {summary.unacknowledged_count}</span>
            </div>
            <div className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
              {t('بازگشایی‌شده:', 'Reopened:')} {summary.reopened_count} · {t('تعویق:', 'Snoozed:')} {summary.snoozed_count}
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
            <div className="text-[11px] text-[var(--text-muted)] font-semibold">
              {t('تبدیل هشدار به رخداد', 'Alert → Incident Rate')}
            </div>
            <div className="text-xl font-black font-mono tabular-nums text-[var(--text-primary)]">
              {formatConversionRate(summary.alert_to_incident_conversion_rate)}
            </div>
            <div className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
              {summary.alerts_with_incident_count} / {summary.total_alerts} · {t('تایید بدون رخداد:', 'Acked no-inc:')} {summary.acked_without_incident_count}
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
            <div className="text-[11px] text-[var(--text-muted)] font-semibold">
              {t('میانگین / میانه زمان تایید', 'Ack Time (Mean / Median)')}
            </div>
            <div className="text-xl font-black font-mono tabular-nums text-[var(--text-primary)]">
              {formatDurationSeconds(summary.mean_ack_seconds)}{' '}
              <span className="text-sm text-[var(--text-secondary)]">
                / {formatDurationSeconds(summary.median_ack_seconds)}
              </span>
            </div>
            <div className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
              {t('حل:', 'Resolve:')} {formatDurationSeconds(summary.mean_resolution_seconds)} / {formatDurationSeconds(summary.median_resolution_seconds)}
            </div>
          </div>

          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
            <div className="text-[11px] text-[var(--text-muted)] font-semibold">
              {t('سرکوب‌شده / گروه‌ها / تاخیر', 'Suppressed / Groups / Overdue')}
            </div>
            <div className="text-xl font-black font-mono tabular-nums text-[var(--text-primary)]">
              {summary.suppressed_evaluations_count}{' '}
              <span className="text-sm text-emerald-600 dark:text-emerald-400">/ {summary.alert_groups_count}</span>{' '}
              <span className="text-sm text-amber-600 dark:text-amber-400">/ {summary.overdue_ack_count}</span>
            </div>
            <div className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
              {t('مثبت کاذب تاییدشده:', 'Confirmed FP:')} {summary.confirmed_false_positive_count}
            </div>
          </div>
        </div>
      )}

      {/* Overdue Ack & On-Demand Escalation */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-extrabold text-sm flex items-center gap-2">
            <Clock className="w-4 h-4 text-amber-600 dark:text-amber-400" />
            <span>{t('هشدارهای دارای تاخیر در تایید و نیازمند ارجاع', 'Overdue Ack & Escalation-Due Alerts')}</span>
          </h3>
          <span className="font-mono text-[11px] text-[var(--text-muted)]">
            {t('محاسبه درخواستی · بدون اعلان خارجی', 'On-demand · no external paging')}
          </span>
        </div>

        {!dashboard || dashboard.overdue_alerts.length === 0 ? (
          <div className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)] flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>{t('هیچ هشداری از مهلت SLA تایید عبور نکرده است.', 'No active alerts have exceeded their ack SLA window.')}</span>
          </div>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)] border border-[var(--border-subtle)] rounded-lg overflow-hidden">
            {dashboard.overdue_alerts.map((item) => (
              <div key={item.alert_id} className="p-3 bg-[var(--bg-surface)] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="space-y-0.5 min-w-0">
                  <div className="font-bold text-[var(--text-primary)] truncate">{item.title}</div>
                  <div className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums" dir="ltr">
                    {item.service_slug} · {item.severity.toUpperCase()} · {item.status} · L{item.escalation.current_escalation_level} · +{item.escalation.overdue_minutes}m overdue (SLA {item.escalation.ack_sla_minutes}m)
                  </div>
                  <div className="text-[11px] text-amber-700 dark:text-amber-300">
                    {item.escalation.recommendation}
                  </div>
                </div>
                <span className="font-mono text-[10px] text-[var(--text-muted)] shrink-0" dir="ltr">
                  {item.alert_id.slice(0, 8)}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Noise Analytics: Rules & Sources */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="font-extrabold text-sm flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-rose-600 dark:text-rose-400" />
            <span>{t('قوانین پرنویز و پرتکرار', 'High-Noise Rules')}</span>
          </h3>
          {!dashboard || dashboard.high_noise_rules.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('در این بازه هشداری برای تحلیل نویز ثبت نشده است.', 'No alert rules triggered during this window.')}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-start border-collapse">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
                    <th className="py-1.5 text-start font-semibold">{t('قانون', 'Rule')}</th>
                    <th className="py-1.5 text-end font-semibold">{t('تکرار', 'Hits')}</th>
                    <th className="py-1.5 text-end font-semibold">{t('بازگشایی', 'Reopen')}</th>
                    <th className="py-1.5 text-end font-semibold">{t('رخداد', 'Inc')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono text-[11px] tabular-nums">
                  {dashboard.high_noise_rules.map((r) => (
                    <tr key={r.rule_id}>
                      <td className="py-2 pr-2 font-sans font-semibold text-[var(--text-primary)]">
                        {r.rule_name}
                        <span className="block font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                          {r.service_slug} · ack-no-inc: {r.acked_without_incident_count}
                        </span>
                      </td>
                      <td className="py-2 text-end">{r.total_occurrences}</td>
                      <td className="py-2 text-end">{r.reopened_count}</td>
                      <td className="py-2 text-end">{r.incident_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="font-extrabold text-sm">
            {t('منابع پرتکرار (سرویس / ماژول)', 'High-Frequency Sources')}
          </h3>
          {!dashboard || dashboard.high_frequency_sources.length === 0 ? (
            <p className="text-[var(--text-muted)]">
              {t('منبع پرتکراری در این بازه یافت نشد.', 'No high-frequency alert sources in this window.')}
            </p>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)]">
              {dashboard.high_frequency_sources.map((src) => (
                <div key={src.source_key} className="py-2 flex items-center justify-between gap-2">
                  <span className="font-mono font-bold text-[var(--text-primary)]" dir="ltr">
                    {src.service_slug} / {src.monitoring_module}
                  </span>
                  <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums" dir="ltr">
                    {src.alert_count} alerts · ×{src.total_occurrences} hits
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Persisted Explainable Alert Groups */}
      <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-extrabold text-sm flex items-center gap-2">
            <Layers className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <span>{t('گروه‌های هشدار ثبت‌شده و همبستگی قابل توضیح', 'Persisted Explainable Alert Groups')}</span>
          </h3>
          <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {groups.length} {t('گروه', 'groups')}
          </span>
        </div>

        {groups.length === 0 ? (
          <EmptyState
            icon={Layers}
            title={t('هنوز گروه هشداری ثبت نشده است', 'No Persisted Alert Groups Yet')}
            description={t(
              'گروه‌های پایدار هشدار، ارتباطات تاییدشده و احتمالی را بدون حذف تاریخچه هشدارهای اصلی نگهداری می‌کنند.',
              'Persisted alert groups preserve original alerts and explicitly separate confirmed vs potential relationships.'
            )}
          />
        ) : (
          <div className="space-y-4">
            {groups.map((grp) => (
              <div
                key={grp.id}
                className="p-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="font-bold text-sm text-[var(--text-primary)]">{grp.title}</div>
                    <div className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums" dir="ltr">
                      {grp.group_key} · {grp.status} · {grp.highest_severity.toUpperCase()} · {grp.confirmed_count} confirmed / {grp.potential_count} potential
                    </div>
                  </div>
                  {grp.incident && (
                    <Link
                      to={`/org/${orgSlug}/incidents/${grp.incident.id}`}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-bold text-[11px]"
                    >
                      <span>{grp.incident.priority} · {grp.incident.title}</span>
                    </Link>
                  )}
                </div>

                <div className="space-y-2">
                  {grp.members.map((mem) => {
                    const key = `${grp.id}:${mem.alert_id}`;
                    const busy = decisionBusyKey === key;
                    return (
                      <div
                        key={mem.id}
                        className="p-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="space-y-0.5 min-w-0">
                            <div className="font-bold text-[var(--text-primary)]">{mem.alert_title}</div>
                            <div className="font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                              {mem.service_slug} · {mem.rule_name} · {mem.status} · {mem.origin}
                            </div>
                          </div>
                          <span
                            className={`px-2 py-0.5 rounded border font-mono text-[10px] font-bold uppercase ${relationshipBadgeClass(
                              mem.relationship_classification
                            )}`}
                          >
                            {mem.relationship_classification === 'confirmed_relationship'
                              ? t('رابطه تاییدشده', 'CONFIRMED_RELATIONSHIP')
                              : mem.relationship_classification === 'potential_relationship'
                              ? t('رابطه احتمالی', 'POTENTIAL_RELATIONSHIP')
                              : mem.relationship_classification === 'insufficient_data'
                              ? t('داده ناکافی', 'INSUFFICIENT_DATA')
                              : t('تاییدنشده', 'UNCONFIRMED')}
                          </span>
                        </div>

                        {mem.explanation && (
                          <p className="text-[11px] text-[var(--text-secondary)]">{mem.explanation}</p>
                        )}
                        {mem.missing_information.length > 0 && (
                          <div className="font-mono text-[10px] text-amber-700 dark:text-amber-300" dir="ltr">
                            Missing: {mem.missing_information.join(', ')}
                          </div>
                        )}
                        {mem.operator_note && (
                          <div className="text-[11px] text-emerald-700 dark:text-emerald-300">
                            {t('یادداشت اپراتور:', 'Operator note:')} {mem.operator_note}
                          </div>
                        )}

                        {canManageAlerts && (
                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            <input
                              type="text"
                              value={decisionNote[key] || ''}
                              onChange={(e) =>
                                setDecisionNote((prev) => ({ ...prev, [key]: e.target.value }))
                              }
                              placeholder={t('دلیل تصمیم (حداقل ۵ کاراکتر)...', 'Decision rationale (min 5 chars)...')}
                              aria-label={t('دلیل تصمیم عضو گروه', 'Group membership decision rationale')}
                              className="flex-1 min-w-[200px] px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]"
                            />
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void handleGroupDecision(
                                  grp.id,
                                  mem.alert_id,
                                  'confirm',
                                  'confirmed_relationship'
                                )
                              }
                              className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] cursor-pointer disabled:opacity-50"
                            >
                              {t('تایید رابطه', 'Confirm')}
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void handleGroupDecision(grp.id, mem.alert_id, 'reject', 'unconfirmed')
                              }
                              className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] font-bold text-[11px] cursor-pointer disabled:opacity-50"
                            >
                              {t('رد رابطه', 'Reject')}
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
