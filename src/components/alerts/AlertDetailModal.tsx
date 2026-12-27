/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  AlertDto,
  AlertRuleEvaluationDto,
  ApiClientOptions,
  listAlertEvaluations,
} from '../../services/operationsApiService';
import {
  AlertCorrelationCandidateDto,
  AlertEscalationStateDto,
  AlertTimelineEntryDto,
  getAlertHistoryTimeline,
  listAlertCorrelationCandidates,
} from '../../services/alertIntelligenceApiService';
import { Modal } from '../ui/Modal';

interface AlertDetailModalProps {
  orgSlug: string;
  alert: AlertDto | null;
  clientOptions: ApiClientOptions;
  onClose: () => void;
}

function outcomeTone(outcome: string): string {
  if (outcome === 'created_alert' || outcome === 'reopened_alert' || outcome === 'updated_alert') {
    return 'text-rose-600 dark:text-rose-400';
  }
  if (outcome === 'auto_resolved') {
    return 'text-emerald-600 dark:text-emerald-400';
  }
  if (
    outcome === 'maintenance_suppressed' ||
    outcome === 'snooze_suppressed' ||
    outcome === 'cooldown_suppressed' ||
    outcome === 'insufficient_telemetry'
  ) {
    return 'text-amber-600 dark:text-amber-400';
  }
  return 'text-[var(--text-secondary)]';
}

export const AlertDetailModal: React.FC<AlertDetailModalProps> = ({
  orgSlug,
  alert,
  clientOptions,
  onClose,
}) => {
  const { t } = useUiPreferences();
  const [evaluations, setEvaluations] = useState<AlertRuleEvaluationDto[]>([]);
  const [loadingEvals, setLoadingEvals] = useState(false);
  const [evalError, setEvalError] = useState<string | null>(null);
  const [escalation, setEscalation] = useState<AlertEscalationStateDto | null>(null);
  const [timeline, setTimeline] = useState<AlertTimelineEntryDto[]>([]);
  const [candidates, setCandidates] = useState<AlertCorrelationCandidateDto[]>([]);

  useEffect(() => {
    if (!alert) {
      setEvaluations([]);
      setEvalError(null);
      setEscalation(null);
      setTimeline([]);
      setCandidates([]);
      return;
    }
    let cancelled = false;
    setLoadingEvals(true);
    setEvalError(null);
    listAlertEvaluations(orgSlug, alert.id, 25, clientOptions)
      .then((rows) => {
        if (!cancelled) setEvaluations(rows);
      })
      .catch((err) => {
        if (!cancelled) setEvalError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoadingEvals(false);
      });
    getAlertHistoryTimeline(orgSlug, alert.id, 40, clientOptions)
      .then((res) => {
        if (!cancelled) {
          setEscalation(res.escalation);
          setTimeline(Array.isArray(res.timeline) ? res.timeline : []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setTimeline([]);
        }
      });
    listAlertCorrelationCandidates(orgSlug, alert.id, 10, clientOptions)
      .then((res) => {
        if (!cancelled) {
          if (res.escalation) setEscalation(res.escalation);
          setCandidates(Array.isArray(res.candidates) ? res.candidates : []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCandidates([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, alert, clientOptions]);

  return (
    <Modal
      open={Boolean(alert)}
      onClose={onClose}
      title={alert ? alert.title : t('جزئیات هشدار', 'Alert Details')}
      maxWidth="lg"
    >
      {alert && (
        <div className="space-y-5 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pb-4 border-b border-[var(--border-subtle)]">
            <div className="space-y-1">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('سرویس و قانون', 'Service & Rule')}
              </div>
              <div className="font-mono font-bold text-[var(--text-primary)]">
                {alert.service_slug}
                {alert.environment_slug ? ` / ${alert.environment_slug}` : ''} · {alert.monitoring_module}
              </div>
              <div className="font-mono text-[11px] text-[var(--text-secondary)]">
                {alert.rule_name} ({alert.rule_type})
              </div>
            </div>

            <div className="space-y-1">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('مسیر‌دهی و ارجاع', 'Routing & Escalation')}
              </div>
              <div className="font-mono text-[var(--text-primary)] tabular-nums">
                {t('تیم:', 'Team:')} {alert.assigned_team_name || t('تخصیص نیافته', 'Unassigned')} ·{' '}
                {t('سطح ارجاع:', 'Escalation:')} L{alert.escalation_level ?? 0}
              </div>
              <div className="font-mono text-[11px] text-[var(--text-secondary)]">
                {t('مسئول:', 'Assignee:')} {alert.assigned_membership_email || t('نامشخص', 'None')}
              </div>
            </div>

            <div className="space-y-1">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('چرخه عمر و رخدادها', 'Lifecycle & Occurrences')}
              </div>
              <div className="font-mono tabular-nums text-[var(--text-primary)]">
                {alert.severity.toUpperCase()} · {alert.status} · ×{alert.occurrence_count}
              </div>
              {alert.group_key && (
                <div className="font-mono text-[11px] text-[var(--text-muted)] break-all">
                  {t('کلید گروه:', 'Group key:')} {alert.group_key}
                </div>
              )}
            </div>

            <div className="space-y-1">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('بازه تعویق و زمان‌بندی', 'Snooze & Timing')}
              </div>
              <div className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                {t('اولین:', 'First:')} {alert.first_detected_at}
              </div>
              <div className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                {t('آخرین:', 'Last:')} {alert.last_detected_at}
              </div>
              {alert.status === 'snoozed' && alert.snoozed_until && (
                <div className="font-mono text-[11px] text-amber-600 dark:text-amber-400 tabular-nums">
                  {t('تعویق تا:', 'Snoozed until:')} {alert.snoozed_until}
                  {alert.snooze_reason ? ` — ${alert.snooze_reason}` : ''}
                </div>
              )}
            </div>
          </div>

          {alert.description && (
            <div className="space-y-1">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('توضیح هشدار', 'Description')}
              </div>
              <p className="text-[var(--text-secondary)] leading-relaxed">{alert.description}</p>
            </div>
          )}

          {alert.correlated_incidents && alert.correlated_incidents.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold text-[var(--text-muted)]">
                {t('رخدادهای همبسته', 'Correlated Incidents')}
              </div>
              <div className="flex flex-col gap-1.5">
                {alert.correlated_incidents.map((inc) => (
                  <Link
                    key={inc.link_id}
                    to={`/org/${orgSlug}/incidents/${inc.id}`}
                    className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500/50 transition-colors"
                  >
                    <span className="font-semibold text-[var(--text-primary)] truncate">
                      {inc.priority} · {inc.title}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] shrink-0">
                      {inc.status}
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="font-bold text-[var(--text-primary)]">
                {t('تاریخچه ارزیابی‌های قانون', 'Rule Evaluation Snapshots')}
              </h4>
              <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                {evaluations.length} {t('رکورد', 'records')}
              </span>
            </div>

            {loadingEvals ? (
              <div className="h-20 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] animate-pulse" />
            ) : evalError ? (
              <div className="p-3 rounded-lg border border-rose-500/30 text-rose-600 dark:text-rose-400">
                {evalError}
              </div>
            ) : evaluations.length === 0 ? (
              <div className="p-3 rounded-lg border border-[var(--border-subtle)] text-[var(--text-muted)]">
                {t('هنوز ارزیابی ثبت‌شده‌ای برای این هشدار موجود نیست.', 'No evaluation snapshots recorded for this alert yet.')}
              </div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)] border border-[var(--border-subtle)] rounded-lg overflow-hidden">
                {evaluations.map((ev) => (
                  <div key={ev.id} className="p-2.5 bg-[var(--bg-surface)] space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className={`font-mono font-bold ${outcomeTone(ev.outcome)}`}>
                        {ev.outcome}
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        {ev.evaluation_source} · {ev.created_at}
                      </span>
                    </div>
                    {ev.suppression_rule_name && (
                      <div className="font-mono text-[11px] text-amber-600 dark:text-amber-400">
                        {t('پنجره سرکوب:', 'Suppression:')} {ev.suppression_rule_name}
                      </div>
                    )}
                    <div className="font-mono text-[11px] text-[var(--text-secondary)] break-all tabular-nums">
                      {JSON.stringify(ev.metric_snapshot)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {escalation && (
            <div className="p-3 rounded-lg border border-amber-500/30 bg-amber-500/5 space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-bold text-[var(--text-primary)]">
                  {t('وضعیت ارجاع و SLA (محاسبه درخواستی)', 'On-Demand Escalation & Ack SLA')}
                </h4>
                <span className="font-mono text-[10px] text-amber-700 dark:text-amber-300" dir="ltr">
                  SLA {escalation.ack_sla_minutes}m · L{escalation.current_escalation_level}/{escalation.max_escalation_level}
                  {escalation.is_ack_overdue ? ` · +${escalation.overdue_minutes}m overdue` : ' · on-track'}
                </span>
              </div>
              <p className="text-[11px] text-[var(--text-secondary)]">{escalation.recommendation}</p>
              <p className="text-[10px] text-[var(--text-muted)]">
                {t(
                  'بدون اعلان خارجی (SMS/Slack/PagerDuty)؛ صرفاً ارزیابی درخواستی.',
                  'Calculated on demand; no external notification delivery is performed.'
                )}
              </p>
            </div>
          )}

          {timeline.length > 0 && (
            <div className="space-y-2">
              <h4 className="font-bold text-[var(--text-primary)]">
                {t('تاریخچه تغییرات و ممیزی هشدار', 'Lifecycle Transition & Audit Timeline')}
              </h4>
              <div className="divide-y divide-[var(--border-subtle)] border border-[var(--border-subtle)] rounded-lg overflow-hidden max-h-52 overflow-y-auto">
                {timeline.map((item) => (
                  <div key={item.id} className="p-2.5 bg-[var(--bg-surface)] space-y-0.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-bold text-[var(--text-primary)]" dir="ltr">
                        {item.action}
                        {item.from_status || item.to_status
                          ? ` (${item.from_status || '—'} → ${item.to_status || '—'})`
                          : ''}
                      </span>
                      <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums" dir="ltr">
                        {item.occurred_at}
                      </span>
                    </div>
                    {(item.actor_email || item.reason) && (
                      <div className="text-[11px] text-[var(--text-secondary)]">
                        {item.actor_email ? `${item.actor_email} — ` : ''}
                        {item.reason}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {candidates.length > 0 && (
            <div className="space-y-2">
              <h4 className="font-bold text-[var(--text-primary)]">
                {t('هشدارهای همبسته و تکراری پیشنهادی', 'Explainable Correlation & Duplicate Candidates')}
              </h4>
              <div className="space-y-2">
                {candidates.map((cand) => (
                  <div
                    key={cand.alert_id}
                    className="p-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-1"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-[var(--text-primary)]">{cand.title}</span>
                      <span className="font-mono text-[10px] uppercase px-1.5 py-0.5 rounded border border-[var(--border-subtle)]" dir="ltr">
                        {cand.correlation_classification}
                      </span>
                    </div>
                    <p className="text-[11px] text-[var(--text-secondary)]">{cand.explanation}</p>
                    <div className="font-mono text-[10px] text-[var(--text-muted)]" dir="ltr">
                      dup: {cand.duplicate_classification} · origin: {cand.decision_origin}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
};
