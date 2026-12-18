/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Radar, RefreshCw, Terminal } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  getObservabilityLogIntelligence,
  type LogIntelligenceResponseDto,
} from '../../services/observabilityApiService';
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

function extractTraceId(attributes: Record<string, unknown> | undefined): string | null {
  if (!attributes) return null;
  for (const key of ['otel.trace_id', 'trace_id', 'correlation_id']) {
    const val = attributes[key];
    if (typeof val === 'string' && val.trim()) {
      return val.trim();
    }
  }
  return null;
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
  const [intelligence, setIntelligence] = useState<LogIntelligenceResponseDto | null>(null);
  const [search, setSearch] = useState('');
  const [serviceFilter, setServiceFilter] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [eventTypeFilter, setEventTypeFilter] = useState('');
  const [traceIdFilter, setTraceIdFilter] = useState('');
  const [inspectedLog, setInspectedLog] = useState<LogEventDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const filters = {
        service_id: serviceFilter || undefined,
        severity: severityFilter || undefined,
        event_type: eventTypeFilter.trim() || undefined,
        trace_id: traceIdFilter.trim() || undefined,
        search: search.trim() || undefined,
        limit: 100,
      };
      const [logItems, svcRes, intelRes] = await Promise.all([
        listTelemetryLogs(orgSlug, filters, clientOptions),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
        getObservabilityLogIntelligence(
          orgSlug,
          { ...filters, range: '24h' },
          clientOptions
        ).catch(() => null),
      ]);
      setLogs(logItems);
      setServices(svcRes);
      setIntelligence(intelRes);
    } catch (err) {
      setLogs([]);
      setIntelligence(null);
      if (err instanceof OtelApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [
    orgSlug,
    serviceFilter,
    severityFilter,
    eventTypeFilter,
    traceIdFilter,
    search,
    clientOptions,
  ]);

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

  const inspectedTraceId = inspectedLog ? extractTraceId(inspectedLog.attributes) : null;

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

        <input
          type="text"
          dir="ltr"
          aria-label={t('فیلتر event_type', 'Filter by event_type')}
          value={eventTypeFilter}
          onChange={(e) => setEventTypeFilter(e.target.value)}
          placeholder="event_type"
          className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono w-32"
        />

        <input
          type="text"
          dir="ltr"
          aria-label={t('فیلتر trace_id', 'Filter by trace_id')}
          value={traceIdFilter}
          onChange={(e) => setTraceIdFilter(e.target.value)}
          placeholder="trace_id"
          className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono w-36"
        />

        <button
          type="button"
          onClick={() => void fetchLogs()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>

        <Link
          to={`/org/${orgSlug}/observability?tab=logs`}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0"
        >
          <Radar className="w-3.5 h-3.5" />
          <span>{t('تحلیل هوشمند لاگ', 'Log Intelligence')}</span>
        </Link>
      </FilterBar>

      {/* Optional Phase 4.6 Log Intelligence Summary Strip */}
      {intelligence && intelligence.total_matching > 0 && (
        <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] tabular-nums">
              <span className="font-bold text-[var(--text-primary)]">
                {intelligence.total_matching} {t('رویداد در ۲۴ ساعت اخیر', 'events in 24h')}:
              </span>
              {(['critical', 'error', 'warning', 'info'] as const).map((sev) => (
                <span
                  key={sev}
                  className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {sev}: {intelligence.severity_breakdown[sev] || 0}
                </span>
              ))}
            </div>
            {intelligence.correlated_incidents.length > 0 && (
              <Link
                to={`/org/${orgSlug}/incidents/${intelligence.correlated_incidents[0].id}`}
                className="font-mono text-[11px] font-bold text-rose-600 dark:text-rose-400 underline"
              >
                {t('رخداد مرتبط:', 'Correlated Incident:')} {intelligence.correlated_incidents[0].title}
              </Link>
            )}
          </div>
          {intelligence.error_signatures.length > 0 && (
            <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
              {intelligence.error_signatures.slice(0, 3).map((sig) => (
                <span
                  key={`${sig.service_slug}-${sig.signature}`}
                  className="px-2 py-1 rounded bg-rose-500/8 border border-rose-500/30 text-rose-700 dark:text-rose-300 truncate max-w-md"
                >
                  ×{sig.count} · {sig.service_slug}: {sig.signature}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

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
          {logs.map((l) => {
            const traceId = extractTraceId(l.attributes);
            return (
              <div
                key={l.id}
                onClick={() => setInspectedLog(l)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    setInspectedLog(l);
                  }
                }}
                className="w-full text-start p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1 cursor-pointer"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex flex-wrap items-center gap-2">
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
                    <span>
                      {l.service_slug} / {l.environment_slug}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="text-[var(--text-muted)]">{l.event_type}</span>
                    {traceId && (
                      <Link
                        to={`/org/${orgSlug}/observability?tab=traces&traceId=${encodeURIComponent(traceId)}`}
                        onClick={(e) => e.stopPropagation()}
                        className="px-1.5 py-0.5 rounded border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 text-[10px] font-bold hover:underline"
                      >
                        trace:{traceId.slice(0, 12)}
                      </Link>
                    )}
                  </div>
                  <span className="text-[var(--text-muted)] tabular-nums">{l.occurred_at}</span>
                </div>
                <p className="text-[var(--text-primary)] break-all">{l.message}</p>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={Boolean(inspectedLog)}
        onClose={() => setInspectedLog(null)}
        title={inspectedLog ? `${inspectedLog.source_event_id} · Log Event` : ''}
        footer={
          inspectedTraceId ? (
            <Link
              to={`/org/${orgSlug}/observability?tab=traces&traceId=${encodeURIComponent(inspectedTraceId)}`}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
            >
              {t('باز کردن آبشار Trace', 'Open Trace Waterfall')}
            </Link>
          ) : undefined
        }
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
