/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, Terminal } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  ApiServiceSummary,
  listOrganizationServices,
  listTelemetryLogs,
  LogEventDto,
  OtelApiError,
} from '../../services/otelApiService';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { Modal } from '../ui/Modal';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgLogsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

export const LiveOrgLogsPanel: React.FC<LiveOrgLogsPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [logs, setLogs] = useState<LogEventDto[]>([]);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [search, setSearch] = useState('');
  const [serviceFilter, setServiceFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [inspectedLog, setInspectedLog] = useState<LogEventDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [logItems, svcRes] = await Promise.all([
        listTelemetryLogs(
          orgSlug,
          {
            service_id: serviceFilter || undefined,
            severity: severityFilter || undefined,
            search: search.trim() || undefined,
            limit: 100,
          },
          clientOptions
        ),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
      ]);
      setLogs(logItems);
      setServices(svcRes);
    } catch (err) {
      setLogs([]);
      if (err instanceof OtelApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, serviceFilter, severityFilter, search, clientOptions]);

  useEffect(() => {
    void fetchLogs();
  }, [fetchLogs]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchLogs}
        onRetry={fetchLogs}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-4">
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو در پیام لاگ یا source_event_id...', 'Search log message or event ID...')}
      >
        <select
          aria-label={t('فیلتر سرویس', 'Filter logs by service')}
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
          aria-label={t('فیلتر شدت لاگ', 'Filter logs by severity')}
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="">{t('همه سطوح', 'All Severities')}</option>
          <option value="critical">critical</option>
          <option value="error">error</option>
          <option value="warning">warning</option>
          <option value="info">info</option>
          <option value="debug">debug</option>
        </select>

        <button
          type="button"
          onClick={() => void fetchLogs()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </FilterBar>

      {loading ? (
        <div className="space-y-2">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-16 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : logs.length === 0 ? (
        <EmptyState
          icon={Terminal}
          title={t('رویداد لاگ زنده یافت نشد', 'No Live Telemetry Logs Found')}
          description={t(
            'رویدادهای OpenTelemetry دریافت‌شده برای این سازمان در اینجا نمایش داده می‌شوند.',
            'Ingested OpenTelemetry logs for your authorized services will appear here.'
          )}
        />
      ) : (
        <div className="space-y-2 font-mono text-xs">
          {logs.map((l) => (
            <button
              key={l.id}
              type="button"
              onClick={() => setInspectedLog(l)}
              className="w-full text-start p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1 cursor-pointer"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <div className="flex items-center gap-2">
                  <span
                    className={`font-bold uppercase ${
                      l.severity === 'critical' || l.severity === 'error'
                        ? 'text-rose-600 dark:text-rose-400'
                        : l.severity === 'warning'
                        ? 'text-amber-600 dark:text-amber-400'
                        : 'text-emerald-600 dark:text-emerald-400'
                    }`}
                  >
                    {l.severity}
                  </span>
                  <span aria-hidden="true">·</span>
                  <span>{l.service_slug} / {l.environment_slug}</span>
                  <span aria-hidden="true">·</span>
                  <span className="text-[var(--text-muted)]">{l.monitoring_module}</span>
                </div>
                <span className="text-[var(--text-muted)] tabular-nums">{l.occurred_at}</span>
              </div>
              <p className="text-[var(--text-primary)] break-all">{l.message}</p>
            </button>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(inspectedLog)}
        onClose={() => setInspectedLog(null)}
        title={inspectedLog ? `${inspectedLog.source_event_id} · Log Event` : ''}
      >
        {inspectedLog && (
          <pre className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] overflow-x-auto whitespace-pre-wrap">
            {JSON.stringify(inspectedLog, null, 2)}
          </pre>
        )}
      </Modal>
    </div>
  );
};
