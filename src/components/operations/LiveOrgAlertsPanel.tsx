/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertTriangle, Plus, RefreshCw, ShieldAlert } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  acknowledgeAlert,
  AlertDto,
  listAlerts,
  OperationsApiError,
  reopenAlert,
  resolveAlert,
} from '../../services/operationsApiService';
import { ApiServiceSummary, listOrganizationServices } from '../../services/otelApiService';
import {
  AuthorizationMeDto,
  createIncident,
  getAuthorizationMe,
  IncidentPriority,
} from '../../services/incidentApiService';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { Modal } from '../ui/Modal';
import { StatusBadge } from '../ui/StatusBadge';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgAlertsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

type AlertGroupingMode = 'flat' | 'rule' | 'service';

const PRIORITY_OPTIONS: IncidentPriority[] = ['P1', 'P2', 'P3', 'P4'];

function defaultPriorityForSeverity(severity: string): IncidentPriority {
  const s = severity.toLowerCase();
  if (s === 'critical') return 'P1';
  if (s === 'error') return 'P2';
  if (s === 'warning') return 'P3';
  return 'P4';
}

function severityTextTone(severity: string): string {
  if (severity === 'critical' || severity === 'error') return 'text-rose-600 dark:text-rose-400';
  if (severity === 'warning') return 'text-amber-600 dark:text-amber-400';
  return 'text-slate-600 dark:text-slate-300';
}

export const LiveOrgAlertsPanel: React.FC<LiveOrgAlertsPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const navigate = useNavigate();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [alerts, setAlerts] = useState<AlertDto[]>([]);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);
  const [statusFilter, setStatusFilter] = useState('');
  const [serviceFilter, setServiceFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [groupBy, setGroupBy] = useState<AlertGroupingMode>('flat');
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Open Incident from Alert modal state
  const [incidentAlert, setIncidentAlert] = useState<AlertDto | null>(null);
  const [incidentTitle, setIncidentTitle] = useState('');
  const [incidentDescription, setIncidentDescription] = useState('');
  const [incidentPriority, setIncidentPriority] = useState<IncidentPriority>('P2');
  const [creatingIncident, setCreatingIncident] = useState(false);

  const canManageAlerts = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        (authMe.effective_permissions.includes('alerts.manage') ||
          authMe.effective_permissions.includes('alert.acknowledge') ||
          authMe.effective_permissions.includes('alert.resolve')))
    : true;

  const canCreateIncident = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        authMe.effective_permissions.includes('incident.create'))
    : true;

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [alertList, svcRes, meRes] = await Promise.all([
        listAlerts(
          orgSlug,
          {
            status: statusFilter || undefined,
            service_id: serviceFilter || undefined,
            severity: severityFilter || undefined,
          },
          clientOptions
        ),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      ]);
      setAlerts(alertList);
      setServices(svcRes);
      setAuthMe(meRes);
    } catch (err) {
      setAlerts([]);
      if (err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, statusFilter, serviceFilter, severityFilter, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleTransition = async (
    alertId: string,
    action: 'acknowledge' | 'resolve' | 'reopen'
  ) => {
    setBusyId(alertId);
    try {
      const updated =
        action === 'acknowledge'
          ? await acknowledgeAlert(orgSlug, alertId, clientOptions)
          : action === 'resolve'
          ? await resolveAlert(orgSlug, alertId, clientOptions)
          : await reopenAlert(orgSlug, alertId, clientOptions);
      setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
      pushToast(
        t(`وضعیت هشدار به ${updated.status} تغییر یافت.`, `Alert updated to ${updated.status}.`),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyId(null);
    }
  };

  const openCreateIncidentModal = (alt: AlertDto) => {
    setIncidentAlert(alt);
    setIncidentTitle(alt.title);
    setIncidentDescription(
      alt.description ||
        `Created from alert ${alt.rule_name} on ${alt.service_slug} (occurrences: ${alt.occurrence_count}).`
    );
    setIncidentPriority(defaultPriorityForSeverity(alt.severity));
  };

  const handleCreateIncidentFromAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incidentAlert) return;
    if (incidentTitle.trim().length < 3) {
      pushToast(
        t('عنوان رخداد باید حداقل ۳ کاراکتر باشد.', 'Incident title must be at least 3 characters.'),
        'error'
      );
      return;
    }
    setCreatingIncident(true);
    try {
      const created = await createIncident(
        orgSlug,
        {
          service_id: incidentAlert.service,
          environment_id: incidentAlert.environment,
          monitoring_module: incidentAlert.monitoring_module,
          title: incidentTitle.trim(),
          description: incidentDescription.trim(),
          severity: incidentAlert.severity,
          priority: incidentPriority,
          source_alert_id: incidentAlert.id,
        },
        clientOptions
      );
      setIncidentAlert(null);
      pushToast(
        t('رخداد از روی هشدار ایجاد و متصل شد.', 'Incident created and linked to alert.'),
        'success'
      );
      navigate(`/org/${orgSlug}/incidents/${created.id}`);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setCreatingIncident(false);
    }
  };

  const groupedAlerts = useMemo(() => {
    if (groupBy === 'flat') {
      return [{ key: 'all', title: '', items: alerts }];
    }
    const groups = new Map<string, { key: string; title: string; items: AlertDto[] }>();
    for (const alt of alerts) {
      const key = groupBy === 'rule' ? alt.rule : alt.service;
      const title =
        groupBy === 'rule'
          ? `${alt.rule_name} (${alt.rule_type})`
          : `${alt.service_slug}${alt.environment_slug ? ` / ${alt.environment_slug}` : ''}`;
      const existing = groups.get(key);
      if (existing) {
        existing.items.push(alt);
      } else {
        groups.set(key, { key, title, items: [alt] });
      }
    }
    return Array.from(groups.values());
  }, [alerts, groupBy]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const renderAlertCard = (alt: AlertDto) => {
    const correlated = alt.correlated_incidents ?? [];
    return (
      <div
        key={alt.id}
        className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-4"
      >
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className={`font-mono font-bold uppercase ${severityTextTone(alt.severity)}`}>
              {alt.severity}
            </span>
            <span aria-hidden="true">·</span>
            <span className="font-mono font-semibold text-[var(--text-primary)]">{alt.status}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono text-[var(--text-muted)] tabular-nums">
              {alt.service_slug} · {alt.monitoring_module} · ×{alt.occurrence_count}
            </span>
          </div>
          <h3 className="text-sm font-extrabold truncate">{alt.title}</h3>
          {alt.description && (
            <p className="text-xs text-[var(--text-secondary)]">{alt.description}</p>
          )}
          <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
            {alt.rule_name} · Last detected: {alt.last_detected_at}
          </p>
          {correlated.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {correlated.map((inc) => (
                <Link
                  key={inc.link_id}
                  to={`/org/${orgSlug}/incidents/${inc.id}`}
                  className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-lg bg-emerald-500/10 border border-emerald-500/35 text-emerald-700 dark:text-emerald-300 font-mono text-[11px] font-bold hover:border-emerald-500"
                >
                  <AlertTriangle className="w-3 h-3 shrink-0" />
                  <span>
                    {inc.priority} · {inc.title} ({inc.status})
                  </span>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {canCreateIncident && (
            <button
              type="button"
              disabled={busyId === alt.id}
              onClick={() => openCreateIncidentModal(alt)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('ثبت رخداد', 'Open Incident')}</span>
            </button>
          )}
          {canManageAlerts && (
            <>
              {(alt.status === 'open' || alt.status === 'reopened') && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'acknowledge')}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('تایید (Ack)', 'Acknowledge')}
                </button>
              )}
              {alt.status !== 'resolved' && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'resolve')}
                  className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('حل‌شده', 'Resolve')}
                </button>
              )}
              {alt.status === 'resolved' && (
                <button
                  type="button"
                  disabled={busyId === alt.id}
                  onClick={() => void handleTransition(alt.id, 'reopen')}
                  className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {t('بازگشایی', 'Reopen')}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <FilterBar>
        <select
          aria-label={t('فیلتر وضعیت هشدار', 'Filter by alert status')}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه وضعیت‌ها', 'All Statuses')}</option>
          <option value="open">open</option>
          <option value="acknowledged">acknowledged</option>
          <option value="reopened">reopened</option>
          <option value="resolved">resolved</option>
        </select>

        <select
          aria-label={t('فیلتر شدت هشدار', 'Filter by alert severity')}
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه سطوح شدت', 'All Severities')}</option>
          <option value="critical">critical</option>
          <option value="error">error</option>
          <option value="warning">warning</option>
          <option value="info">info</option>
        </select>

        <select
          aria-label={t('فیلتر سرویس', 'Filter by service')}
          value={serviceFilter}
          onChange={(e) => setServiceFilter(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه سرویس‌ها', 'All Services')}</option>
          {services.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>

        <select
          aria-label={t('نحوه گروه‌بندی هشدارها', 'Group alerts by')}
          value={groupBy}
          onChange={(e) => setGroupBy(e.target.value as AlertGroupingMode)}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="flat">{t('نمایش خطی', 'Flat List')}</option>
          <option value="rule">{t('گروه‌بندی بر اساس قانون', 'Group by Rule')}</option>
          <option value="service">{t('گروه‌بندی بر اساس سرویس', 'Group by Service')}</option>
        </select>

        <button
          type="button"
          onClick={() => void fetchAll()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </FilterBar>

      {loading ? (
        <div className="space-y-2.5">
          {[1, 2, 3].map((idx) => (
            <div
              key={idx}
              className="h-20 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : alerts.length === 0 ? (
        <EmptyState
          icon={ShieldAlert}
          title={t('هشدار زنده فعالی با این فیلتر نیست', 'No Live Alerts Match Filter')}
          description={t(
            'هشدارهای واقعی بکند بر اساس قوانین AlertRule و جریان تله‌متری ایجاد می‌شوند.',
            'Live backend alerts appear here as AlertRules trigger on ingested telemetry.'
          )}
        />
      ) : groupBy === 'flat' ? (
        <div className="space-y-3">{alerts.map(renderAlertCard)}</div>
      ) : (
        <div className="space-y-5">
          {groupedAlerts.map((grp) => (
            <div key={grp.key} className="space-y-2.5">
              <div className="flex items-center justify-between gap-2 px-1">
                <h2 className="text-xs font-extrabold font-mono text-[var(--text-primary)]">
                  {grp.title}
                </h2>
                <StatusBadge label={`${grp.items.length} alerts`} tone="neutral" mono />
              </div>
              <div className="space-y-2.5">{grp.items.map(renderAlertCard)}</div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(incidentAlert)}
        onClose={() => setIncidentAlert(null)}
        title={t('ایجاد رخداد از روی هشدار', 'Create Incident from Alert')}
        maxWidth="md"
      >
        <form onSubmit={handleCreateIncidentFromAlert} className="space-y-3 text-xs">
          {incidentAlert && (
            <p className="font-mono text-[11px] text-[var(--text-muted)]">
              {incidentAlert.service_slug} · {incidentAlert.rule_name} · {incidentAlert.severity}
            </p>
          )}
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان رخداد *', 'Incident Title *')}</span>
            <input
              value={incidentTitle}
              onChange={(e) => setIncidentTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('اولویت عملیاتی', 'Priority')}</span>
            <select
              aria-label={t('اولویت رخداد جدید', 'New incident priority')}
              value={incidentPriority}
              onChange={(e) => setIncidentPriority(e.target.value as IncidentPriority)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono font-bold"
            >
              {PRIORITY_OPTIONS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('شرح رخداد', 'Description')}</span>
            <textarea
              rows={3}
              value={incidentDescription}
              onChange={(e) => setIncidentDescription(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setIncidentAlert(null)}
              className="px-4 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={creatingIncident}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {creatingIncident
                ? t('در حال ثبت...', 'Creating...')
                : t('ایجاد و اتصال رخداد', 'Create Linked Incident')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
