/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownCircle, Radar, Terminal } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  MAX_VISIBLE_LOG_EVENTS,
  useAdaptiveLogTail,
  type AdaptiveLogTailFilters,
} from '../../hooks/useAdaptiveLogTail';
import {
  getObservabilityLogIntelligence,
  type LogIntelligenceResponseDto,
} from '../../services/observabilityApiService';
import {
  listOrganizationServices,
  listServiceEnvironments,
  type ApiEnvironmentSummary,
  type ApiServiceSummary,
  type LogEventDto,
} from '../../services/otelApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { EmptyState } from '../ui/EmptyState';
import { FilterBar } from '../ui/FilterBar';
import { Modal } from '../ui/Modal';
import { TelemetryStreamStatusBar } from './TelemetryStreamStatusBar';

export type LogTimeRangeKey = '15m' | '1h' | '6h' | '24h' | '7d' | 'all';

const TIME_RANGE_MS: Record<Exclude<LogTimeRangeKey, 'all'>, number> = {
  '15m': 15 * 60 * 1000,
  '1h': 60 * 60 * 1000,
  '6h': 6 * 60 * 60 * 1000,
  '24h': 24 * 60 * 60 * 1000,
  '7d': 7 * 24 * 60 * 60 * 1000,
};

interface LiveOrgLogsPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
  enabled?: boolean;
  paused?: boolean;
  onPausedChange?: (paused: boolean) => void;
  initialServiceId?: string;
  initialEnvironmentId?: string;
  hideIntelligenceLink?: boolean;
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

function extractCorrelationOrRequestId(
  attributes: Record<string, unknown> | undefined
): string | null {
  if (!attributes) return null;
  for (const key of ['request_id', 'http.request_id', 'x_request_id', 'correlation_id']) {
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
  enabled = true,
  paused,
  onPausedChange,
  initialServiceId = '',
  initialEnvironmentId = '',
  hideIntelligenceLink = false,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [environments, setEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [intelligence, setIntelligence] = useState<LogIntelligenceResponseDto | null>(null);
  const [search, setSearch] = useState('');
  const [serviceFilter, setServiceFilter] = useState(initialServiceId);
  const [environmentFilter, setEnvironmentFilter] = useState(initialEnvironmentId);
  const [severityFilter, setSeverityFilter] = useState('');
  const [eventTypeFilter, setEventTypeFilter] = useState('');
  const [traceIdFilter, setTraceIdFilter] = useState('');
  const [requestIdFilter, setRequestIdFilter] = useState('');
  const [timeRange, setTimeRange] = useState<LogTimeRangeKey>('24h');
  const [inspectedLog, setInspectedLog] = useState<LogEventDto | null>(null);

  // Compute bounded `since` only when user selects a finite window (stabilized per range selection).
  const [rangeAnchorMs, setRangeAnchorMs] = useState<number>(() => Date.now());
  const handleTimeRangeChange = (next: LogTimeRangeKey) => {
    setRangeAnchorMs(Date.now());
    setTimeRange(next);
  };

  const tailFilters = useMemo<AdaptiveLogTailFilters>(() => {
    const since =
      timeRange !== 'all'
        ? new Date(rangeAnchorMs - TIME_RANGE_MS[timeRange]).toISOString()
        : undefined;
    return {
      service_id: serviceFilter || undefined,
      environment_id: environmentFilter || undefined,
      severity: severityFilter || undefined,
      event_type: eventTypeFilter.trim() || undefined,
      trace_id: traceIdFilter.trim() || undefined,
      request_id: requestIdFilter.trim() || undefined,
      search: search.trim() || undefined,
      since,
    };
  }, [
    serviceFilter,
    environmentFilter,
    severityFilter,
    eventTypeFilter,
    traceIdFilter,
    requestIdFilter,
    search,
    timeRange,
    rangeAnchorMs,
  ]);

  const {
    logs,
    streamStatus,
    freshness,
    deliveryNote,
    loading,
    loadingOlder,
    hasMore,
    errorStatus,
    errorMessage,
    isAuthError,
    isPaused,
    isHidden,
    lastUpdatedAt,
    retryInSeconds,
    newEventsDropped,
    togglePaused,
    refresh,
    loadOlder,
  } = useAdaptiveLogTail({
    orgSlug,
    filters: tailFilters,
    clientOptions,
    enabled,
    paused,
    maxEvents: MAX_VISIBLE_LOG_EVENTS,
  });

  const handleTogglePause = useCallback(() => {
    if (onPausedChange) {
      onPausedChange(!isPaused);
    } else {
      togglePaused();
    }
  }, [onPausedChange, isPaused, togglePaused]);

  // Load services catalog
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void listOrganizationServices(orgSlug, clientOptions)
      .then((svcs) => {
        if (!cancelled) setServices(svcs);
      })
      .catch(() => {
        if (!cancelled) setServices([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, clientOptions, enabled]);

  // Load environments scoped to selected service
  useEffect(() => {
    if (!enabled || !serviceFilter) {
      setEnvironments([]);
      if (!serviceFilter && environmentFilter) {
        setEnvironmentFilter('');
      }
      return;
    }
    let cancelled = false;
    void listServiceEnvironments(orgSlug, serviceFilter, clientOptions)
      .then((envs) => {
        if (!cancelled) setEnvironments(envs);
      })
      .catch(() => {
        if (!cancelled) setEnvironments([]);
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, serviceFilter, environmentFilter, clientOptions, enabled]);

  // Load optional Phase 4.6 Log Intelligence summary on filter changes (never blocks live tailing)
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void getObservabilityLogIntelligence(
      orgSlug,
      {
        service_id: serviceFilter || undefined,
        environment_id: environmentFilter || undefined,
        severity: severityFilter || undefined,
        event_type: eventTypeFilter.trim() || undefined,
        trace_id: traceIdFilter.trim() || undefined,
        search: search.trim() || undefined,
        range: timeRange === '1h' || timeRange === '6h' || timeRange === '24h' || timeRange === '7d' ? timeRange : '24h',
        limit: 100,
      },
      clientOptions
    )
      .then((res) => {
        if (!cancelled) setIntelligence(res);
      })
      .catch(() => {
        if (!cancelled) setIntelligence(null);
      });
    return () => {
      cancelled = true;
    };
  }, [
    orgSlug,
    serviceFilter,
    environmentFilter,
    severityFilter,
    eventTypeFilter,
    traceIdFilter,
    search,
    timeRange,
    clientOptions,
    enabled,
  ]);

  // Fail closed with auth/permission gate only on 401/403/404; transient disconnects keep cached rows visible.
  if (errorMessage && (isAuthError || errorStatus === 404 || (logs.length === 0 && !loading))) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={refresh}
        onRetry={refresh}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const inspectedTraceId = inspectedLog ? extractTraceId(inspectedLog.attributes) : null;

  return (
    <div className="space-y-4">
      <TelemetryStreamStatusBar
        status={streamStatus}
        freshness={freshness}
        visibleCount={logs.length}
        maxEvents={MAX_VISIBLE_LOG_EVENTS}
        lastUpdatedAt={lastUpdatedAt}
        retryInSeconds={retryInSeconds}
        isHidden={isHidden}
        isPaused={isPaused}
        loading={loading}
        deliveryNote={deliveryNote}
        onTogglePause={handleTogglePause}
        onRefresh={() => {
          setRangeAnchorMs(Date.now());
          void refresh();
        }}
      />

      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t(
          'جستجو در پیام لاگ، request_id یا source_event_id...',
          'Search message, request_id, or event ID...'
        )}
      >
        <select
          aria-label={t('فیلتر سرویس', 'Filter logs by service')}
          value={serviceFilter}
          onChange={(e) => {
            setServiceFilter(e.target.value);
            setEnvironmentFilter('');
          }}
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
          aria-label={t('فیلتر محیط', 'Filter logs by environment')}
          value={environmentFilter}
          onChange={(e) => setEnvironmentFilter(e.target.value)}
          disabled={!serviceFilter}
          className="px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold disabled:opacity-50"
        >
          <option value="">
            {serviceFilter
              ? t('همه محیط‌های مجاز', 'All Permitted Envs')
              : t('ابتدا سرویس را انتخاب کنید', 'Select Service for Env')}
          </option>
          {environments.map((env) => (
            <option key={env.id} value={env.id}>
              {env.name}
              {env.is_restricted ? ' (Restricted)' : ''}
            </option>
          ))}
        </select>

        <select
          aria-label={t('بازه زمانی لاگ', 'Filter logs by time range')}
          value={timeRange}
          onChange={(e) => handleTimeRangeChange(e.target.value as LogTimeRangeKey)}
          className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono font-bold"
        >
          <option value="15m">15m</option>
          <option value="1h">1h</option>
          <option value="6h">6h</option>
          <option value="24h">24h</option>
          <option value="7d">7d</option>
          <option value="all">{t('حداکثر ۳۰ روز', 'Last 30d')}</option>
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
          className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono w-32"
        />

        <input
          type="text"
          dir="ltr"
          aria-label={t('فیلتر request_id', 'Filter by request_id')}
          value={requestIdFilter}
          onChange={(e) => setRequestIdFilter(e.target.value)}
          placeholder="request_id"
          className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono w-32"
        />

        {!hideIntelligenceLink && (
          <Link
            to={`/org/${orgSlug}/observability?tab=logs`}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0"
          >
            <Radar className="w-3.5 h-3.5" aria-hidden="true" />
            <span>{t('تحلیل هوشمند لاگ', 'Log Intelligence')}</span>
          </Link>
        )}
      </FilterBar>

      {newEventsDropped > 0 && (
        <p className="text-[11px] font-mono text-[var(--text-muted)] px-1">
          {t(
            `بافر مرورگر به ${MAX_VISIBLE_LOG_EVENTS} رویداد محدود است؛ ${newEventsDropped} رویداد قدیمی‌تر از نمایش حذف شدند.`,
            `Display buffer capped at ${MAX_VISIBLE_LOG_EVENTS} events; ${newEventsDropped} older event(s) trimmed.`
          )}
        </p>
      )}

      {/* Optional Phase 4.6 Log Intelligence Summary Strip */}
      {intelligence && intelligence.total_matching > 0 && (
        <div className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] tabular-nums">
              <span className="font-bold text-[var(--text-primary)]">
                {intelligence.total_matching} {t('رویداد در بازه تحلیل', 'events in window')}:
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
            const reqId = extractCorrelationOrRequestId(l.attributes);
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
                    {reqId && (
                      <span className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] text-[10px]">
                        req:{reqId.slice(0, 12)}
                      </span>
                    )}
                  </div>
                  <span className="text-[var(--text-muted)] tabular-nums">{l.occurred_at}</span>
                </div>
                <p className="text-[var(--text-primary)] break-all">{l.message}</p>
              </div>
            );
          })}

          {hasMore && (
            <div className="pt-2 flex justify-center">
              <button
                type="button"
                onClick={() => void loadOlder()}
                disabled={loadingOlder}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-sans font-bold cursor-pointer hover:border-emerald-500 disabled:opacity-50"
              >
                <ArrowDownCircle className="w-3.5 h-3.5" aria-hidden="true" />
                <span>
                  {loadingOlder
                    ? t('در حال بارگذاری...', 'Loading older...')
                    : t('بارگذاری رویدادهای قدیمی‌تر', 'Load Older')}
                </span>
              </button>
            </div>
          )}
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
