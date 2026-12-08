/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, ShieldAlert } from 'lucide-react';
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
import { AuthorizationMeDto, getAuthorizationMe } from '../../services/incidentApiService';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgAlertsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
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
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const canManageAlerts = authMe
    ? authMe.is_owner ||
      (Array.isArray(authMe.effective_permissions) &&
        (authMe.effective_permissions.includes('alert.acknowledge') ||
          authMe.effective_permissions.includes('alert.resolve')))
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
      ) : (
        <div className="space-y-3">
          {alerts.map((alt) => (
            <div
              key={alt.id}
              className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1 min-w-0">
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
              </div>

              {canManageAlerts && (
                <div className="flex items-center gap-2 shrink-0">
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
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
