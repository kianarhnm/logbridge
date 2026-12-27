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
  initialTraceId?: string;
  initialRequestId?: string;
  initialTimeRange?: LogTimeRangeKey;
  hideIntelligenceLink?: boolean;
}

interface TraceLinkMeta {
  id: string;
  source: 'otel.trace_id' | 'trace_id' | 'correlation_id';
}

function extractTraceLinkMeta(attributes: Record<string, unknown> | undefined): TraceLinkMeta | null {
  if (!attributes) return null;
  for (const key of ['otel.trace_id', 'trace_id', 'correlation_id'] as const) {
    const val = attributes[key];
    if (typeof val === 'string' && val.trim()) {
      return { id: val.trim(), source: key };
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

function mapLogRangeToObservabilityRange(key: LogTimeRangeKey): string {
  if (key === '15m' || key === '1h') return '1h';
  if (key === '6h' || key === '24h' || key === '7d') return key;
  return '24h';
}

export const LiveOrgLogsPanel: React.FC<LiveOrgLogsPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
  enabled = true,
  paused,
  onPausedChange,
  initialServiceId = '',
  initialEnvironmentId = '',
  initialTraceId = '',
  initialRequestId = '',
  initialTimeRange = '24h',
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
  const [traceIdFilter, setTraceIdFilter] = useState(initialTraceId);
  const [requestIdFilter, setRequestIdFilter] = useState(initialRequestId);
  const [timeRange, setTimeRange] = useState<LogTimeRangeKey>(initialTimeRange);
  const [inspectedLog, setInspectedLog] = useState<LogEventDto | null>(null);

  useEffect(() => {
    setTraceIdFilter(initialTraceId);
  }, [initialTraceId]);

  useEffect(() => {
    setRequestIdFilter(initialRequestId);
  }, [initialRequestId]);

  useEffect(() => {
    setServiceFilter(initialServiceId);
  }, [initialServiceId]);

  useEffect(() => {
    setEnvironmentFilter(initialEnvironmentId);
  }, [initialEnvironmentId]);

  useEffect(() => {
    setTimeRange(initialTimeRange);
  }, [initialTimeRange]);

  const buildTraceLink = useCallback(
    (traceId: string, logServiceId?: string, logEnvironmentId?: string, reqId?: string | null) => {
      const sp = new URLSearchParams();
      sp.set('tab', 'traces');
      sp.set('traceId', traceId);
      sp.set('from', 'logs');
      sp.set('range', mapLogRangeToObservabilityRange(timeRange));
      const svc = serviceFilter || logServiceId || '';
      const env = environmentFilter || logEnvironmentId || '';
      const req = requestIdFilter.trim() || reqId || '';
      if (svc) sp.set('serviceId', svc);
      if (env) sp.set('environmentId', env);
      if (req) sp.set('requestId', req);
      return `/org/${orgSlug}/observability?${sp.toString()}`;
    },
    [orgSlug, serviceFilter, environmentFilter, requestIdFilter, timeRange]
  );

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
    truncated,
    tailTruncated,
    tailState,
    backlogRemaining,
    scanBudgetExhausted,
    cursorExpiredReset,
    scanLimit,
    dataCompleteness,
    retrievalWindow,
    requestId,
    isStale,
    currentPollIntervalMs,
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

  const handleManualRefresh = useCallback(() => {
    if (timeRange !== 'all') {
      // Updating rangeAnchorMs changes filtersKey and triggers a single history fetch.
      setRangeAnchorMs(Date.now());
      return;
    }
    void refresh();
  }, [timeRange, refresh]);

  const hasActiveFilters = Boolean(
    search.trim() ||
      serviceFilter ||
      environmentFilter ||
      severityFilter ||
      eventTypeFilter.trim() ||
      traceIdFilter.trim() ||
      requestIdFilter.trim()
  );

  const handleClearFilters = useCallback(() => {
    setSearch('');
    setServiceFilter('');
    setEnvironmentFilter('');
    setSeverityFilter('');
    setEventTypeFilter('');
    setTraceIdFilter('');
    setRequestIdFilter('');
  }, []);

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

  const inspectedTraceMeta = inspectedLog ? extractTraceLinkMeta(inspectedLog.attributes) : null;
  const inspectedReqId = inspectedLog ? extractCorrelationOrRequestId(inspectedLog.attributes) : null;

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
        truncated={truncated}
        tailTruncated={tailTruncated}
        tailState={tailState}
        backlogRemaining={backlogRemaining}
        scanBudgetExhausted={scanBudgetExhausted}
        cursorExpiredReset={cursorExpiredReset}
        scanLimit={scanLimit}
        dataCompleteness={dataCompleteness}
        retrievalWindow={retrievalWindow}
        requestId={requestId}
        isStale={isStale}
        currentPollIntervalMs={currentPollIntervalMs}
        onTogglePause={handleTogglePause}
        onRefresh={handleManualRefresh}
      />

      {errorMessage && logs.length > 0 && !isAuthError && errorStatus !== 404 && (
        <div
          role="alert"
          className="px-3.5 py-2.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs flex flex-wrap items-center justify-between gap-2"
        >
          <span>
            {t(
              `بروزرسانی زنده با خطا مواجه شد؛ رویدادهای قبلی نمایش داده می‌شوند (${errorStatus ?? 'شبکه'}): ${errorMessage}`,
              `Live update failed; showing cached events (${errorStatus ?? 'network'}): ${errorMessage}`
            )}
          </span>
          <button
            type="button"
            onClick={handleManualRefresh}
            className="px-2.5 py-1 rounded-lg border border-rose-500/40 bg-[var(--bg-card)] text-xs font-bold cursor-pointer hover:border-rose-500 whitespace-nowrap"
          >
            {t('تلاش مجدد', 'Retry now')}
          </button>
        </div>
      )}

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

        {hasActiveFilters && (
          <button
            type="button"
            onClick={handleClearFilters}
            className="px-2.5 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer hover:border-emerald-500 whitespace-nowrap shrink-0"
          >
            {t('پاک کردن فیلترها', 'Clear Filters')}
          </button>
        )}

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
            const traceMeta = extractTraceLinkMeta(l.attributes);
            const reqId = extractCorrelationOrRequestId(l.attributes);
            const isExactTrace = traceMeta && traceMeta.source !== 'correlation_id';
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
                    {traceMeta && (
                      <Link
                        to={buildTraceLink(traceMeta.id, l.service, l.environment, reqId)}
                        onClick={(e) => e.stopPropagation()}
                        title={
                          isExactTrace
                            ? t('مشاهده Trace مرتبط', 'View correlated trace waterfall')
                            : t('جستجو بر اساس شناسه همبستگی', 'Open correlation_id in traces')
                        }
                        className="px-1.5 py-0.5 rounded border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 text-[10px] font-bold hover:underline"
                      >
                        {isExactTrace ? 'trace' : 'corr'}:{traceMeta.id.slice(0, 12)}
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
          inspectedTraceMeta && inspectedLog ? (
            <Link
              to={buildTraceLink(
                inspectedTraceMeta.id,
                inspectedLog.service,
                inspectedLog.environment,
                inspectedReqId
              )}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
            >
              {inspectedTraceMeta.source === 'correlation_id'
                ? t('باز کردن بر اساس correlation_id در Traces', 'Open Correlation ID in Traces')
                : t('باز کردن آبشار Trace', 'Open Trace Waterfall')}
            </Link>
          ) : undefined
        }
      >
        {inspectedLog && (
          <div className="space-y-3">
            {!inspectedTraceMeta ? (
              <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
                {t(
                  'شناسه trace_id برای این لاگ ثبت نشده است؛ امکان پرش مستقیم به آبشار Trace وجود ندارد.',
                  'No trace_id attached to this log event. Direct trace waterfall navigation is unavailable.'
                )}
              </div>
            ) : inspectedTraceMeta.source === 'correlation_id' ? (
              <div className="p-2.5 rounded-lg bg-sky-500/10 border border-sky-500/30 text-xs text-sky-800 dark:text-sky-200">
                {t(
                  'این رویداد trace_id ندارد و از شناسه جایگزین correlation_id برای همبستگی استفاده می‌شود.',
                  'No exact trace_id attached; falling back to correlation_id for trace lookup.'
                )}
              </div>
            ) : null}
            <pre
              dir="ltr"
              className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] overflow-x-auto whitespace-pre-wrap text-left"
            >
              {JSON.stringify(inspectedLog, null, 2)}
            </pre>
          </div>
        )}
      </Modal>
    </div>
  );
};
