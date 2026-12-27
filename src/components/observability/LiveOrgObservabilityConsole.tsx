/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  BarChart3,
  Clock,
  GitBranch,
  Layers,
  Lock,
  Radar,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  Target,
  Terminal,
} from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import {
  listOrganizationServices,
  listServiceEnvironments,
  type ApiEnvironmentSummary,
  type ApiServiceSummary,
} from '../../services/otelApiService';
import {
  exploreObservabilityMetrics,
  getObservabilityAnomalies,
  getObservabilityGoldenSignals,
  getObservabilityLogIntelligence,
  getObservabilityTraceDetail,
  getServiceObservabilityWorkspace,
  listObservabilityTraces,
  ObservabilityApiError,
  type GoldenSignalsResponseDto,
  type LogIntelligenceItemDto,
  type LogIntelligenceResponseDto,
  type MetricAggregation,
  type MetricsExplorerResponseDto,
  type ObservabilityAnomaliesResponseDto,
  type ObservabilityRange,
  type ServiceObservabilityWorkspaceDto,
  type TraceDetailResponseDto,
  type TraceSummaryDto,
} from '../../services/observabilityApiService';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';
import { LiveOrgLogsPanel } from '../operations/LiveOrgLogsPanel';
import { EmptyState } from '../ui/EmptyState';
import { Modal } from '../ui/Modal';

export type ObservabilityTabId =
  | 'golden'
  | 'metrics'
  | 'logs'
  | 'traces'
  | 'topology_history';

interface LiveOrgObservabilityConsoleProps {
  orgSlug: string;
  initialServiceId?: string;
  onSwitchToDemo?: () => void;
}

const RANGE_OPTIONS: ObservabilityRange[] = ['1h', '6h', '24h', '7d', '30d'];
const AGGREGATION_OPTIONS: MetricAggregation[] = ['avg', 'min', 'max', 'sum', 'count', 'last'];

function normalizeInitialTab(raw: string | null): ObservabilityTabId {
  if (
    raw === 'golden' ||
    raw === 'metrics' ||
    raw === 'logs' ||
    raw === 'traces' ||
    raw === 'topology_history'
  ) {
    return raw;
  }
  return 'golden';
}

function normalizeInitialRange(raw: string | null): ObservabilityRange {
  if (raw === '1h' || raw === '6h' || raw === '24h' || raw === '7d' || raw === '30d') {
    return raw;
  }
  return '24h';
}

function mapObservabilityRangeToLogRange(range: ObservabilityRange): '1h' | '6h' | '24h' | '7d' {
  if (range === '1h' || range === '6h' || range === '24h' || range === '7d') {
    return range;
  }
  return '7d';
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  );
}

function formatNumber(val: number | null | undefined, suffix = ''): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—';
  return `${val}${suffix}`;
}

export const LiveOrgObservabilityConsole: React.FC<LiveOrgObservabilityConsoleProps> = ({
  orgSlug,
  initialServiceId = '',
  onSwitchToDemo,
}) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const [searchParams, setSearchParams] = useSearchParams();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [activeTab, setActiveTab] = useState<ObservabilityTabId>(() =>
    normalizeInitialTab(searchParams.get('tab'))
  );
  const [range, setRange] = useState<ObservabilityRange>(() =>
    normalizeInitialRange(searchParams.get('range'))
  );
  const [selectedServiceId, setSelectedServiceId] = useState<string>(
    initialServiceId || searchParams.get('serviceId') || ''
  );
  const [selectedEnvironmentId, setSelectedEnvironmentId] = useState<string>(
    searchParams.get('environmentId') || ''
  );

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [environments, setEnvironments] = useState<ApiEnvironmentSummary[]>([]);

  // Tab 1 & 5: Golden signals / Service workspace / Anomalies
  const [goldenSignals, setGoldenSignals] = useState<GoldenSignalsResponseDto | null>(null);
  const [anomaliesData, setAnomaliesData] = useState<ObservabilityAnomaliesResponseDto | null>(null);
  const [workspace, setWorkspace] = useState<ServiceObservabilityWorkspaceDto | null>(null);

  // Tab 2: Metrics Explorer
  const [selectedSeriesId, setSelectedSeriesId] = useState<string>('');
  const [metricNameFilter, setMetricNameFilter] = useState<string>('');
  const [aggregation, setAggregation] = useState<MetricAggregation>('avg');
  const [groupBy, setGroupBy] = useState<string>('series');
  const [attrGroupKey, setAttrGroupKey] = useState<string>('');
  const [comparePrevious, setComparePrevious] = useState<boolean>(true);
  const [metricsResult, setMetricsResult] = useState<MetricsExplorerResponseDto | null>(null);

  // Tab 3: Log Intelligence
  const [logSeverity, setLogSeverity] = useState<string>('');
  const [logEventType, setLogEventType] = useState<string>('');
  const [logTraceFilter, setLogTraceFilter] = useState<string>(
    searchParams.get('trace_id') || ''
  );
  const [logSearch, setLogSearch] = useState<string>('');
  const [logIntel, setLogIntel] = useState<LogIntelligenceResponseDto | null>(null);
  const [inspectedLog, setInspectedLog] = useState<LogIntelligenceItemDto | null>(null);
  const [logsViewMode, setLogsViewMode] = useState<'intelligence' | 'live_tail'>(() =>
    searchParams.get('logsView') === 'live_tail' ? 'live_tail' : 'intelligence'
  );

  // Tab 4: Distributed Traces
  const [traceStatusFilter, setTraceStatusFilter] = useState<'error' | 'ok' | ''>('');
  const [traceMinDurMs, setTraceMinDurMs] = useState<string>('');
  const [traceSearch, setTraceSearch] = useState<string>('');
  const [tracesList, setTracesList] = useState<TraceSummaryDto[]>([]);
  const [selectedTraceId, setSelectedTraceId] = useState<string>(
    searchParams.get('traceId') || ''
  );
  const [traceDetail, setTraceDetail] = useState<TraceDetailResponseDto | null>(null);
  const [traceLoading, setTraceLoading] = useState<boolean>(false);
  const [traceError, setTraceError] = useState<{ status: number | null; message: string } | null>(null);
  const [highlightedSpanId, setHighlightedSpanId] = useState<string>('');

  const traceDetailAbortRef = React.useRef<AbortController | null>(null);
  const traceDetailSeqRef = React.useRef<number>(0);
  const tracesListAbortRef = React.useRef<AbortController | null>(null);
  const tracesListSeqRef = React.useRef<number>(0);

  const [loading, setLoading] = useState<boolean>(true);
  const [tabLoading, setTabLoading] = useState<boolean>(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [tabError, setTabError] = useState<{ status: number | null; message: string } | null>(null);
  const [anomaliesLoadFailed, setAnomaliesLoadFailed] = useState<boolean>(false);

  const originFrom = searchParams.get('from');
  const originIncidentId = searchParams.get('incidentId');
  const contextRequestId = searchParams.get('requestId') || '';

  useEffect(() => {
    return () => {
      traceDetailAbortRef.current?.abort();
      tracesListAbortRef.current?.abort();
    };
  }, []);

  const handleSelectService = useCallback((nextServiceId: string) => {
    setSelectedServiceId(nextServiceId);
    setSelectedEnvironmentId('');
    setSelectedSeriesId('');
    setTabError(null);
  }, []);

  const prevOrgSlugRef = React.useRef(orgSlug);
  useEffect(() => {
    if (prevOrgSlugRef.current !== orgSlug) {
      prevOrgSlugRef.current = orgSlug;
      traceDetailAbortRef.current?.abort();
      tracesListAbortRef.current?.abort();
      traceDetailSeqRef.current += 1;
      tracesListSeqRef.current += 1;
      setSelectedServiceId(initialServiceId || '');
      setSelectedEnvironmentId('');
      setSelectedSeriesId('');
      setSelectedTraceId('');
      setTraceDetail(null);
      setTraceError(null);
      setTraceLoading(false);
      setHighlightedSpanId('');
      setLogTraceFilter('');
      setTabError(null);
    }
  }, [orgSlug, initialServiceId]);

  const prevInitialServiceIdRef = React.useRef(initialServiceId);
  useEffect(() => {
    if (prevInitialServiceIdRef.current !== initialServiceId) {
      prevInitialServiceIdRef.current = initialServiceId;
      setSelectedServiceId(initialServiceId || searchParams.get('serviceId') || '');
      setSelectedEnvironmentId(searchParams.get('environmentId') || '');
      setSelectedSeriesId('');
      setTabError(null);
    }
  }, [initialServiceId, searchParams]);

  useEffect(() => {
    const paramTrace = searchParams.get('traceId');
    const paramLogTrace = searchParams.get('trace_id');
    const paramTab = searchParams.get('tab');
    const paramLogsView = searchParams.get('logsView');
    const paramEnv = searchParams.get('environmentId');
    const paramRange = searchParams.get('range');
    if (paramRange) {
      setRange(normalizeInitialRange(paramRange));
    }
    if (paramEnv !== null && paramEnv !== '') {
      setSelectedEnvironmentId(paramEnv);
    }
    if (paramLogTrace !== null) {
      setLogTraceFilter(paramLogTrace);
    }
    if (paramLogsView === 'live_tail' || paramLogsView === 'intelligence') {
      setLogsViewMode(paramLogsView);
    }
    if (paramTab && paramTab !== 'traces') {
      setActiveTab(normalizeInitialTab(paramTab));
    } else if (paramTrace) {
      setSelectedTraceId(paramTrace);
      setActiveTab('traces');
    } else if (paramTab) {
      setActiveTab(normalizeInitialTab(paramTab));
    }
  }, [searchParams]);

  const loadServicesCatalog = useCallback(async () => {
    try {
      const svcs = await listOrganizationServices(orgSlug, clientOptions);
      setServices(svcs);
    } catch {
      setServices([]);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void loadServicesCatalog();
  }, [loadServicesCatalog]);

  useEffect(() => {
    if (!selectedServiceId) {
      setEnvironments([]);
      setSelectedEnvironmentId('');
      return;
    }
    let cancelled = false;
    void listServiceEnvironments(orgSlug, selectedServiceId, clientOptions)
      .then((envs) => {
        if (!cancelled) {
          setEnvironments(envs);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setEnvironments([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, selectedServiceId, clientOptions]);

  const loadOverviewAndSignals = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    setAnomaliesLoadFailed(false);
    try {
      if (selectedServiceId) {
        const ws = await getServiceObservabilityWorkspace(
          orgSlug,
          selectedServiceId,
          {
            environment_id: selectedEnvironmentId || undefined,
            range,
          },
          clientOptions
        );
        setWorkspace(ws);
        setGoldenSignals({
          range: ws.range,
          window: {
            since: ws.window.since,
            until: ws.window.until,
            bucket_count: ws.golden_signals.window.bucket_count,
            bucket_seconds: ws.golden_signals.window.bucket_seconds,
          },
          scope: {
            service_id: ws.service.id,
            service_slug: ws.service.slug,
            environment_id: ws.selected_environment_id,
            environment_slug:
              ws.environments.find((e) => e.id === ws.selected_environment_id)?.slug ?? null,
          },
          signals: ws.golden_signals.signals,
          timeline: ws.golden_signals.timeline,
        });
        setAnomaliesData({
          analysis_status: ws.anomalies.analysis_status,
          classification_note:
            ws.anomalies.classification_note ||
            'Statistical anomalies are analytical deviation signals and NOT automatically confirmed incidents.',
          range: ws.range,
          window: ws.window,
          evaluated_signals_count: ws.anomalies.evaluated_signals_count,
          insufficient_history_signals_count: ws.anomalies.insufficient_history_signals_count,
          anomalies: ws.anomalies.anomalies,
          correlated_active_incident_ids: ws.anomalies.correlated_active_incident_ids || [],
        });
      } else {
        setWorkspace(null);
        let anomFailed = false;
        const [gs, anom] = await Promise.all([
          getObservabilityGoldenSignals(
            orgSlug,
            {
              environment_id: selectedEnvironmentId || undefined,
              range,
            },
            clientOptions
          ),
          getObservabilityAnomalies(
            orgSlug,
            {
              environment_id: selectedEnvironmentId || undefined,
              range,
            },
            clientOptions
          ).catch(() => {
            anomFailed = true;
            return null;
          }),
        ]);
        setGoldenSignals(gs);
        setAnomaliesData(anom);
        setAnomaliesLoadFailed(anomFailed);
      }
    } catch (err) {
      if (err instanceof ObservabilityApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, selectedServiceId, selectedEnvironmentId, range, clientOptions]);

  useEffect(() => {
    void loadOverviewAndSignals();
  }, [loadOverviewAndSignals]);

  const effectiveGroupBy =
    groupBy === 'attribute'
      ? attrGroupKey.trim()
        ? `attribute:${attrGroupKey.trim()}`
        : 'series'
      : groupBy;

  const loadMetricsExplorer = useCallback(async () => {
    setTabLoading(true);
    setTabError(null);
    try {
      const res = await exploreObservabilityMetrics(
        orgSlug,
        {
          service_id: selectedServiceId || undefined,
          environment_id: selectedEnvironmentId || undefined,
          series_id: selectedSeriesId || undefined,
          metric_name: metricNameFilter.trim() || undefined,
          aggregation,
          group_by: effectiveGroupBy,
          range,
          compare: comparePrevious ? 'previous_period' : '',
        },
        clientOptions
      );
      setMetricsResult(res);
    } catch (err) {
      setMetricsResult(null);
      if (err instanceof ObservabilityApiError && err.status === 401) {
        setErrorStatus(401);
        setErrorMessage(err.message);
      } else if (err instanceof ObservabilityApiError) {
        setTabError({ status: err.status, message: err.message });
      } else {
        setTabError({ status: null, message: err instanceof Error ? err.message : String(err) });
      }
    } finally {
      setTabLoading(false);
    }
  }, [
    orgSlug,
    selectedServiceId,
    selectedEnvironmentId,
    selectedSeriesId,
    metricNameFilter,
    aggregation,
    effectiveGroupBy,
    range,
    comparePrevious,
    clientOptions,
  ]);

  const loadLogIntelligence = useCallback(async () => {
    setTabLoading(true);
    setTabError(null);
    try {
      const res = await getObservabilityLogIntelligence(
        orgSlug,
        {
          service_id: selectedServiceId || undefined,
          environment_id: selectedEnvironmentId || undefined,
          severity: logSeverity || undefined,
          event_type: logEventType.trim() || undefined,
          trace_id: logTraceFilter.trim() || undefined,
          search: logSearch.trim() || undefined,
          range,
          limit: 100,
        },
        clientOptions
      );
      setLogIntel(res);
    } catch (err) {
      setLogIntel(null);
      if (err instanceof ObservabilityApiError && err.status === 401) {
        setErrorStatus(401);
        setErrorMessage(err.message);
      } else if (err instanceof ObservabilityApiError) {
        setTabError({ status: err.status, message: err.message });
      } else {
        setTabError({ status: null, message: err instanceof Error ? err.message : String(err) });
      }
    } finally {
      setTabLoading(false);
    }
  }, [
    orgSlug,
    selectedServiceId,
    selectedEnvironmentId,
    logSeverity,
    logEventType,
    logTraceFilter,
    logSearch,
    range,
    clientOptions,
  ]);

  const loadTraces = useCallback(async () => {
    tracesListAbortRef.current?.abort();
    const controller = new AbortController();
    tracesListAbortRef.current = controller;
    const seq = ++tracesListSeqRef.current;

    setTabLoading(true);
    setTabError(null);
    try {
      const parsedMin = traceMinDurMs.trim() ? Number(traceMinDurMs.trim()) : undefined;
      const res = await listObservabilityTraces(
        orgSlug,
        {
          service_id: selectedServiceId || undefined,
          environment_id: selectedEnvironmentId || undefined,
          status: traceStatusFilter,
          min_duration_ms:
            parsedMin !== undefined && Number.isFinite(parsedMin) && parsedMin >= 0
              ? parsedMin
              : undefined,
          search: traceSearch.trim() || undefined,
          range,
          limit: 50,
        },
        { ...clientOptions, signal: controller.signal }
      );
      if (seq !== tracesListSeqRef.current) return;
      setTracesList(res.traces);
    } catch (err) {
      if (isAbortError(err) || seq !== tracesListSeqRef.current) return;
      setTracesList([]);
      if (err instanceof ObservabilityApiError && err.status === 401) {
        setErrorStatus(401);
        setErrorMessage(err.message);
      } else if (err instanceof ObservabilityApiError) {
        setTabError({ status: err.status, message: err.message });
      } else {
        setTabError({ status: null, message: err instanceof Error ? err.message : String(err) });
      }
    } finally {
      if (seq === tracesListSeqRef.current) {
        setTabLoading(false);
      }
    }
  }, [
    orgSlug,
    selectedServiceId,
    selectedEnvironmentId,
    traceStatusFilter,
    traceMinDurMs,
    traceSearch,
    range,
    clientOptions,
  ]);

  const loadTraceWaterfall = useCallback(
    async (traceId: string) => {
      traceDetailAbortRef.current?.abort();
      const cleaned = traceId.trim();
      if (!cleaned) {
        traceDetailSeqRef.current += 1;
        setTraceDetail(null);
        setTraceError(null);
        setTraceLoading(false);
        return;
      }
      const controller = new AbortController();
      traceDetailAbortRef.current = controller;
      const seq = ++traceDetailSeqRef.current;

      setTraceLoading(true);
      setTraceError(null);
      setHighlightedSpanId('');
      try {
        const detail = await getObservabilityTraceDetail(
          orgSlug,
          cleaned,
          { ...clientOptions, signal: controller.signal },
          {
            service_id: selectedServiceId || undefined,
            environment_id: selectedEnvironmentId || undefined,
            request_id: contextRequestId || undefined,
          }
        );
        if (seq !== traceDetailSeqRef.current) return;
        setTraceDetail(detail);
        setTraceError(null);
      } catch (err) {
        if (isAbortError(err) || seq !== traceDetailSeqRef.current) return;
        setTraceDetail(null);
        if (err instanceof ObservabilityApiError && err.status === 401) {
          setErrorStatus(401);
          setErrorMessage(err.message);
          return;
        }
        if (err instanceof ObservabilityApiError) {
          setTraceError({ status: err.status, message: err.message });
        } else {
          setTraceError({
            status: null,
            message: err instanceof Error ? err.message : String(err),
          });
        }
      } finally {
        if (seq === traceDetailSeqRef.current) {
          setTraceLoading(false);
        }
      }
    },
    [orgSlug, clientOptions, selectedServiceId, selectedEnvironmentId, contextRequestId]
  );

  useEffect(() => {
    if (activeTab === 'metrics') {
      void loadMetricsExplorer();
    } else if (activeTab === 'logs') {
      void loadLogIntelligence();
    } else if (activeTab === 'traces') {
      void loadTraces();
    } else {
      setTabError(null);
    }
  }, [activeTab, loadMetricsExplorer, loadLogIntelligence, loadTraces]);

  useEffect(() => {
    if (activeTab === 'traces' && selectedTraceId) {
      void loadTraceWaterfall(selectedTraceId);
    }
  }, [activeTab, selectedTraceId, loadTraceWaterfall]);

  const handleRefreshAll = useCallback(() => {
    void loadOverviewAndSignals();
    if (activeTab === 'metrics') void loadMetricsExplorer();
    if (activeTab === 'logs') void loadLogIntelligence();
    if (activeTab === 'traces') {
      void loadTraces();
      if (selectedTraceId) void loadTraceWaterfall(selectedTraceId);
    }
  }, [
    activeTab,
    loadOverviewAndSignals,
    loadMetricsExplorer,
    loadLogIntelligence,
    loadTraces,
    loadTraceWaterfall,
    selectedTraceId,
  ]);

  const handleSelectTrace = useCallback(
    (traceId: string) => {
      setSelectedTraceId(traceId);
      setTraceError(null);
      setHighlightedSpanId('');
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set('tab', 'traces');
        next.set('traceId', traceId);
        next.set('range', range);
        if (selectedServiceId) next.set('serviceId', selectedServiceId);
        if (selectedEnvironmentId) next.set('environmentId', selectedEnvironmentId);
        return next;
      });
    },
    [range, selectedServiceId, selectedEnvironmentId, setSearchParams]
  );

  const handleOpenTraceFromElsewhere = useCallback(
    (traceId: string, source: 'logs' | 'incident' = 'logs') => {
      setSelectedTraceId(traceId);
      setTabError(null);
      setTraceError(null);
      setHighlightedSpanId('');
      setActiveTab('traces');
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set('tab', 'traces');
        next.set('traceId', traceId);
        next.set('from', source);
        next.set('range', range);
        if (selectedServiceId) next.set('serviceId', selectedServiceId);
        if (selectedEnvironmentId) next.set('environmentId', selectedEnvironmentId);
        return next;
      });
    },
    [range, selectedServiceId, selectedEnvironmentId, setSearchParams]
  );

  const handleOpenLogsForTrace = useCallback(
    (traceId: string, mode: 'intelligence' | 'live_tail' = 'intelligence') => {
      setLogTraceFilter(traceId);
      setLogsViewMode(mode);
      setTabError(null);
      setActiveTab('logs');
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set('tab', 'logs');
        next.set('trace_id', traceId);
        next.set('logsView', mode);
        next.set('from', 'trace');
        next.set('traceId', traceId);
        next.set('range', range);
        if (selectedServiceId) next.set('serviceId', selectedServiceId);
        if (selectedEnvironmentId) next.set('environmentId', selectedEnvironmentId);
        return next;
      });
    },
    [range, selectedServiceId, selectedEnvironmentId, setSearchParams]
  );

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={handleRefreshAll}
        onRetry={handleRefreshAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const base = `/org/${orgSlug}`;
  const latency = goldenSignals?.signals.latency;
  const traffic = goldenSignals?.signals.traffic;
  const errorRate = goldenSignals?.signals.error_rate;
  const saturation = goldenSignals?.signals.saturation;
  const timeline = goldenSignals?.timeline || [];

  const availableEnvs = workspace?.environments?.length
    ? workspace.environments
    : environments.map((e) => ({
        id: e.id,
        name: e.name,
        slug: e.slug,
        environment_type: e.environment_type,
        is_restricted: e.is_restricted,
      }));

  const tabs: Array<{ id: ObservabilityTabId; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { id: 'golden', label: t('سیگنال‌های طلایی و ناهنجاری‌ها', 'Golden Signals & Anomalies'), icon: Activity },
    { id: 'metrics', label: t('کاوشگر متریک‌ها', 'Metrics Explorer'), icon: BarChart3 },
    { id: 'logs', label: t('هوشمندی لاگ‌ها', 'Log Intelligence'), icon: Terminal },
    { id: 'traces', label: t('ردیابی توزیع‌شده (Traces)', 'Distributed Tracing'), icon: Radar },
    {
      id: 'topology_history',
      label: t('توپولوژی، SLO و تاریخچه سلامت', 'Topology, SLOs & History'),
      icon: Layers,
    },
  ];

  return (
    <div className="space-y-5 text-xs">
      {/* Scope & Time Window Bar */}
      <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-1.5">
            <span className="font-bold text-[var(--text-secondary)]">{t('سرویس:', 'Service:')}</span>
            <select
              aria-label={t('انتخاب سرویس مشاهده‌پذیری', 'Select service scope')}
              value={selectedServiceId}
              onChange={(e) => handleSelectService(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold text-xs"
            >
              <option value="">{t('کل سازمان (تمامی سرویس‌های مجاز)', 'Organization Scope (All Permitted)')}</option>
              {services.map((svc) => (
                <option key={svc.id} value={svc.id}>
                  {svc.name} ({svc.slug})
                </option>
              ))}
            </select>
          </label>

          {selectedServiceId && (
            <label className="flex items-center gap-1.5">
              <span className="font-bold text-[var(--text-secondary)]">{t('محیط:', 'Env:')}</span>
              <select
                aria-label={t('انتخاب محیط سرویس', 'Select environment scope')}
                value={selectedEnvironmentId}
                onChange={(e) => setSelectedEnvironmentId(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-semibold text-xs"
              >
                <option value="">{t('همه محیط‌های مجاز', 'All Permitted Environments')}</option>
                {availableEnvs.map((env) => (
                  <option key={env.id} value={env.id}>
                    {env.name} ({env.slug})
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label={t('بازه زمانی مشاهده‌پذیری', 'Observability time range')}
            className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            {RANGE_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setRange(opt)}
                className={`px-2.5 py-1 rounded-md font-mono font-bold whitespace-nowrap cursor-pointer ${
                  range === opt
                    ? 'bg-emerald-600 text-white'
                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                }`}
              >
                {opt}
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={loading || tabLoading}
            onClick={handleRefreshAll}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold cursor-pointer whitespace-nowrap disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading || tabLoading ? 'animate-spin' : ''}`} />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
        </div>
      </div>

      {/* Selected Service Summary Strip (when inspecting a single service) */}
      {workspace && (
        <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Server className="w-4 h-4 text-emerald-500" />
              <span className="text-sm font-extrabold text-[var(--text-primary)]">
                {workspace.service.name}
              </span>
              <span className="font-mono text-[11px] text-[var(--text-muted)]">
                {workspace.service.slug} · {workspace.service.criticality}
              </span>
              <span
                className={`px-2 py-0.5 rounded-md border font-mono text-[10px] font-bold uppercase ${
                  workspace.service.health_status === 'degraded'
                    ? 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                    : workspace.service.health_status === 'warning'
                    ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                    : workspace.service.health_status === 'healthy'
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]'
                }`}
              >
                {workspace.service.health_status}
              </span>
            </div>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {workspace.service.health_reasons[0] ||
                t('وضعیت سلامت از تله‌متری، هشدارها، رخدادها و SLO استخراج شده است.', 'Health derived from real telemetry, alerts, incidents, and SLO evaluations.')}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
            <Link
              to={`${base}/incidents`}
              className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500"
            >
              {t('رخدادهای فعال:', 'Active Incidents:')} {workspace.correlated_incidents.length}
            </Link>
            <Link
              to={`${base}/alerts`}
              className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500"
            >
              {t('هشدارهای فعال:', 'Active Alerts:')} {workspace.correlated_alerts.length}
            </Link>
            <Link
              to={`${base}/slos`}
              className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500"
            >
              SLOs: {workspace.slos.length}
            </Link>
            <Link
              to={`${base}/dependencies?serviceId=${workspace.service.id}`}
              className="px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500"
            >
              {t('وابستگی‌ها →', 'Dependencies →')}
            </Link>
          </div>
        </div>
      )}

      {/* Navigation Sub-tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border-subtle)] pb-2.5">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setTabError(null);
                setActiveTab(tab.id);
                setSearchParams((prev) => {
                  const next = new URLSearchParams(prev);
                  next.set('tab', tab.id);
                  if (tab.id !== 'traces') {
                    next.delete('traceId');
                  }
                  return next;
                });
              }}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-bold cursor-pointer whitespace-nowrap shrink-0 transition ${
                active
                  ? 'bg-emerald-600 text-white'
                  : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: GOLDEN SIGNALS & STATISTICAL ANOMALIES */}
      {activeTab === 'golden' && (
        <div className="space-y-5">
          {/* 4 Golden Signals Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {/* Latency */}
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
                <span>{t('تاخیر (Latency)', 'Golden · Latency')}</span>
                <span className="font-mono text-[10px] text-[var(--text-muted)] uppercase">
                  {latency?.status === 'available'
                    ? latency.source
                    : latency?.status === 'permission_denied'
                    ? 'PERMISSION DENIED'
                    : 'UNAVAILABLE'}
                </span>
              </div>
              {latency?.status === 'available' ? (
                <>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-2xl font-mono font-extrabold tabular-nums">
                      {formatNumber(latency.p95_ms, ' ms')}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      p95
                    </span>
                  </div>
                  <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                    avg {formatNumber(latency.avg_ms, 'ms')} · p50 {formatNumber(latency.p50_ms, 'ms')} · p99{' '}
                    {formatNumber(latency.p99_ms, 'ms')} · n={latency.sample_count}
                  </p>
                </>
              ) : (
                <p className="text-[11px] text-[var(--text-muted)] pt-1">
                  {latency?.status === 'permission_denied'
                    ? t('بدون مجوز مشاهده متریک/لاگ', 'Permission required to read latency telemetry.')
                    : t('تله‌متری تاخیر در این بازه دریافت نشده است.', 'No latency telemetry observed in window.')}
                </p>
              )}
            </div>

            {/* Traffic */}
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
                <span>{t('ترافیک (Traffic)', 'Golden · Traffic')}</span>
                <span className="font-mono text-[10px] text-[var(--text-muted)] uppercase">
                  {traffic?.status === 'available'
                    ? traffic.source
                    : traffic?.status === 'permission_denied'
                    ? 'PERMISSION DENIED'
                    : 'UNAVAILABLE'}
                </span>
              </div>
              {traffic?.status === 'available' ? (
                <>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-2xl font-mono font-extrabold tabular-nums">
                      {formatNumber(traffic.total_requests_or_events)}
                    </span>
                    <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400 tabular-nums">
                      {formatNumber(traffic.rate_per_minute, '/min')}
                    </span>
                  </div>
                  <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                    {t('مجموع درخواست/رویداد مشاهده‌شده', 'Observed requests/events')} · {range}
                  </p>
                </>
              ) : (
                <p className="text-[11px] text-[var(--text-muted)] pt-1">
                  {traffic?.status === 'permission_denied'
                    ? t('بدون مجوز مشاهده متریک/لاگ ترافیک', 'Permission required to read traffic telemetry.')
                    : t('داده ترافیک در این بازه موجود نیست.', 'No traffic signal observed in window.')}
                </p>
              )}
            </div>

            {/* Error Rate */}
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
                <span>{t('نرخ خطا (Error Rate)', 'Golden · Error Rate')}</span>
                <span className="font-mono text-[10px] text-[var(--text-muted)] uppercase">
                  {errorRate?.status === 'available'
                    ? errorRate.source
                    : errorRate?.status === 'permission_denied'
                    ? 'PERMISSION DENIED'
                    : 'UNAVAILABLE'}
                </span>
              </div>
              {errorRate?.status === 'available' && errorRate.error_rate_pct !== null ? (
                <>
                  <div className="flex items-baseline justify-between gap-2">
                    <span
                      className={`text-2xl font-mono font-extrabold tabular-nums ${
                        errorRate.error_rate_pct >= 5
                          ? 'text-rose-600 dark:text-rose-400'
                          : errorRate.error_rate_pct > 0
                          ? 'text-amber-600 dark:text-amber-400'
                          : 'text-emerald-600 dark:text-emerald-400'
                      }`}
                    >
                      {errorRate.error_rate_pct}%
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      {errorRate.error_count}/{errorRate.total_observed}
                    </span>
                  </div>
                  <p className="font-mono text-[10px] text-[var(--text-muted)]">
                    {errorRate.error_rate_pct === 0
                      ? t('سالم: صفر خطا از ترافیک مشاهده‌شده', 'Healthy: 0 errors over observed volume')
                      : t('نسبت خطا به کل رویدادهای مشاهده‌شده', 'Error share of observed volume')}
                  </p>
                </>
              ) : (
                <p className="text-[11px] text-[var(--text-muted)] pt-1">
                  {errorRate?.status === 'permission_denied'
                    ? t('بدون مجوز مشاهده متریک/لاگ نرخ خطا', 'Permission required to read error-rate telemetry.')
                    : t(
                        'داده‌ای برای محاسبه نرخ خطا دریافت نشده (نامشخص، نه صفر).',
                        'Telemetry unavailable (distinct from 0% healthy error rate).'
                      )}
                </p>
              )}
            </div>

            {/* Saturation */}
            <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
              <div className="flex items-center justify-between text-[11px] font-bold text-[var(--text-secondary)]">
                <span>{t('اشباع منابع (Saturation)', 'Golden · Saturation')}</span>
                <span className="font-mono text-[10px] text-[var(--text-muted)] uppercase">
                  {saturation?.status === 'available'
                    ? `${saturation.series_count} series`
                    : saturation?.status === 'permission_denied'
                    ? 'PERMISSION DENIED'
                    : 'UNAVAILABLE'}
                </span>
              </div>
              {saturation?.status === 'available' ? (
                <>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-2xl font-mono font-extrabold tabular-nums">
                      {formatNumber(saturation.avg_value)}
                    </span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                      peak {formatNumber(saturation.peak_value)}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5 font-mono text-[10px] text-[var(--text-muted)]">
                    {Object.entries(saturation.dimensions).map(([dim, stat]) => (
                      <span
                        key={dim}
                        className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] tabular-nums"
                      >
                        {dim}: {stat.avg}
                        {stat.unit}
                      </span>
                    ))}
                  </div>
                </>
              ) : (
                <p className="text-[11px] text-[var(--text-muted)] pt-1">
                  {saturation?.status === 'permission_denied'
                    ? t('بدون مجوز مشاهده متریک‌های اشباع منابع', 'Permission required to read saturation metrics.')
                    : t('متریک CPU/Memory/Pool در این بازه دریافت نشده است.', 'No saturation gauges observed in window.')}
                </p>
              )}
            </div>
          </div>

          {/* Golden Signals Time-Bucket Trend Bar/Sparkline Chart */}
          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-extrabold flex items-center gap-2">
                <Clock className="w-4 h-4 text-emerald-500" />
                <span>{t('روند زمانی سیگنال‌های طلایی', 'Golden Signals Time-Series Trend')}</span>
              </h2>
              <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                {timeline.length} buckets · {range}
              </span>
            </div>

            {timeline.every((b) => !b.has_telemetry) ? (
              <p className="text-xs text-[var(--text-muted)] py-4">
                {t(
                  'در این بازه زمانی تله‌متری فعالی برای رسم نمودار وجود ندارد.',
                  'No telemetry samples recorded in this window to render trend buckets.'
                )}
              </p>
            ) : (
              <div className="space-y-3">
                {(() => {
                  const maxLat = Math.max(
                    1,
                    ...timeline.map((b) => b.latency_p95_ms ?? b.latency_avg_ms ?? 0)
                  );
                  const maxTraffic = Math.max(1, ...timeline.map((b) => b.traffic_count ?? 0));
                  return (
                    <div className="grid grid-cols-12 sm:grid-cols-24 gap-1 items-end h-28 pt-2">
                      {timeline.slice(-24).map((b) => {
                        const latVal = b.latency_p95_ms ?? b.latency_avg_ms;
                        const latPct = latVal !== null ? Math.max(10, Math.round((latVal / maxLat) * 100)) : 4;
                        const trfPct =
                          b.traffic_count !== null && b.traffic_count > 0
                            ? Math.max(10, Math.round((b.traffic_count / maxTraffic) * 100))
                            : 4;
                        const hasErr = (b.error_rate_pct ?? 0) > 0;
                        return (
                          <div
                            key={b.bucket_start}
                            title={`${b.label}: p95=${latVal ?? '—'}ms, traffic=${b.traffic_count ?? '—'}, err=${b.error_rate_pct ?? '—'}%`}
                            className="flex flex-col items-center justify-end gap-1 h-full"
                          >
                            <div className="w-full flex items-end justify-center gap-0.5 flex-1">
                              <div
                                className={`w-1.5 rounded-t ${hasErr ? 'bg-rose-500/85' : 'bg-emerald-500/75'}`}
                                style={{ height: `${trfPct}%` }}
                              />
                              <div
                                className="w-1.5 rounded-t bg-sky-500/80"
                                style={{ height: `${latPct}%` }}
                              />
                            </div>
                            <span className="font-mono text-[9px] text-[var(--text-muted)] truncate max-w-full">
                              {b.label.slice(-5)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  );
                })()}
                <div className="flex flex-wrap items-center gap-4 text-[10px] font-mono text-[var(--text-muted)]">
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 bg-emerald-500/75 inline-block" />
                    {t('ترافیک (نرمال)', 'Traffic volume')}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 bg-rose-500/85 inline-block" />
                    {t('باکت دارای خطا', 'Bucket with errors')}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 bg-sky-500/80 inline-block" />
                    {t('تاخیر p95/avg', 'Latency p95/avg')}
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Deterministic Statistical Anomalies */}
          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-0.5">
                <h2 className="text-sm font-extrabold flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-500" />
                  <span>{t('تشخیص ناهنجاری آماری قطعی', 'Deterministic Statistical Anomaly Detection')}</span>
                </h2>
                <p className="text-[11px] text-[var(--text-muted)]">
                  {t(
                    'ناهنجاری آماری صرفاً انحراف Z-Score / میانگین متحرک از پایه تاریخی است و به معنای رخداد (Incident) تاییدشده نیست.',
                    anomaliesData?.classification_note ||
                      'Statistical anomalies reflect deterministic deviation from observed baseline buckets and are NOT automatically confirmed incidents.'
                  )}
                </p>
              </div>
              <span className="px-2 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-mono text-[10px] font-bold uppercase tabular-nums">
                {anomaliesLoadFailed ? 'unavailable' : anomaliesData?.analysis_status || 'pending'} ·{' '}
                {anomaliesData?.evaluated_signals_count ?? 0} {t('سیگنال ارزیابی‌شده', 'signals')}
              </span>
            </div>

            {anomaliesData?.analysis_status === 'permission_denied' ? (
              <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)] flex items-center gap-2">
                <Lock className="w-3.5 h-3.5 shrink-0 text-[var(--text-muted)]" />
                <span>
                  {t(
                    'دسترسی مشاهده تله‌متری برای اجرای تشخیص ناهنجاری آماری در این محدوده وجود ندارد.',
                    'Permission required to read telemetry and run statistical anomaly detection in this scope.'
                  )}
                </span>
              </div>
            ) : loading && !anomaliesData ? (
              <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
                {t('در حال بارگذاری تحلیل ناهنجاری آماری...', 'Loading statistical anomaly analysis...')}
              </div>
            ) : anomaliesLoadFailed || !anomaliesData ? (
              <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)] flex flex-wrap items-center justify-between gap-2">
                <span>
                  {t(
                    'امکان دریافت گزارش تشخیص ناهنجاری در حال حاضر وجود ندارد.',
                    'Anomaly detection data is currently unavailable.'
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => void loadOverviewAndSignals()}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-[var(--bg-card)] border border-[var(--border-subtle)] font-bold cursor-pointer hover:border-emerald-500"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>{t('تلاش مجدد', 'Retry')}</span>
                </button>
              </div>
            ) : anomaliesData.analysis_status === 'insufficient_history' ? (
              <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
                {t(
                  'تاریخچه کافی برای محاسبه خط پایه آماری وجود ندارد (حداقل ۵ باکت زمانی با داده واقعی نیاز است).',
                  'Insufficient telemetry history to compute baseline mean/stddev (requires at least 5 populated time buckets).'
                )}
              </div>
            ) : anomaliesData.anomalies.length === 0 ? (
              <div className="p-4 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-emerald-700 dark:text-emerald-300">
                {t(
                  'در بین سیگنال‌های ارزیابی‌شده، انحراف آماری معناداری (|z| >= 2.2) مشاهده نشد.',
                  'No statistically significant baseline deviations (|z| >= 2.2) detected across evaluated signals.'
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                {anomaliesData.anomalies.map((anom) => (
                  <div
                    key={anom.id}
                    className="p-3.5 rounded-lg bg-[var(--bg-surface)] border border-amber-500/40 flex flex-col md:flex-row md:items-center justify-between gap-3"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="px-2 py-0.5 rounded-md border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 font-mono text-[10px] font-bold uppercase">
                          {t('ناهنجاری آماری · نه رخداد تاییدشده', 'Statistical Anomaly · Not Incident')}
                        </span>
                        <span className="font-mono font-bold text-[var(--text-primary)]">
                          {anom.signal_name}
                        </span>
                        {anom.service_slug && (
                          <span className="font-mono text-[10px] text-[var(--text-muted)]">
                            {anom.service_slug}
                            {anom.environment_slug ? `/${anom.environment_slug}` : ''}
                          </span>
                        )}
                      </div>
                      <p className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                        observed={anom.observed_value}
                        {anom.unit} · baseline_mean={anom.baseline_mean}
                        {anom.unit} · stddev={anom.baseline_stddev} · ma3={anom.moving_average_3}
                        {anom.seasonal_24h_baseline !== null
                          ? ` · 24h_seasonal=${anom.seasonal_24h_baseline}`
                          : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-3 shrink-0 font-mono tabular-nums">
                      <span
                        className={`text-sm font-extrabold ${
                          anom.severity === 'high'
                            ? 'text-rose-600 dark:text-rose-400'
                            : 'text-amber-600 dark:text-amber-400'
                        }`}
                      >
                        z={anom.z_score} ({anom.deviation_pct > 0 ? '+' : ''}
                        {anom.deviation_pct}%)
                      </span>
                      <span className="text-[10px] uppercase px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-card)]">
                        {anom.direction} · {anom.severity}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {anomaliesData && anomaliesData.correlated_active_incident_ids.length > 0 && (
              <div className="pt-2 border-t border-[var(--border-subtle)] flex flex-wrap items-center gap-2 text-[11px]">
                <span className="font-bold text-[var(--text-secondary)]">
                  {t('رخدادهای فعال هم‌زمان در این محدوده:', 'Correlated Active Incidents:')}
                </span>
                {anomaliesData.correlated_active_incident_ids.map((incId) => (
                  <Link
                    key={incId}
                    to={`${base}/incidents/${incId}`}
                    className="font-mono px-2 py-0.5 rounded border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 hover:underline"
                  >
                    {incId.slice(0, 8)}
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: INTERACTIVE METRICS EXPLORER */}
      {activeTab === 'metrics' && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
            <label className="space-y-1 block">
              <span className="font-bold text-[11px] text-[var(--text-secondary)]">
                {t('سری متریک', 'Metric Series')}
              </span>
              <select
                aria-label={t('انتخاب سری متریک', 'Select metric series')}
                value={selectedSeriesId}
                onChange={(e) => setSelectedSeriesId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
              >
                <option value="">{t('همه سری‌های مجاز', 'All Matching Series')}</option>
                {(metricsResult?.matched_series || []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.service_slug}/{s.environment_slug})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold text-[11px] text-[var(--text-secondary)]">
                {t('نام متریک (اختیاری)', 'Metric Name Filter')}
              </span>
              <input
                type="text"
                dir="ltr"
                value={metricNameFilter}
                onChange={(e) => setMetricNameFilter(e.target.value)}
                placeholder="http.server.duration"
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
              />
            </label>

            <label className="space-y-1 block">
              <span className="font-bold text-[11px] text-[var(--text-secondary)]">
                {t('تجمیع (Aggregation)', 'Aggregation')}
              </span>
              <select
                aria-label={t('تابع تجمیع متریک', 'Metric aggregation')}
                value={aggregation}
                onChange={(e) => setAggregation(e.target.value as MetricAggregation)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
              >
                {AGGREGATION_OPTIONS.map((agg) => (
                  <option key={agg} value={agg}>
                    {agg.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 block">
              <span className="font-bold text-[11px] text-[var(--text-secondary)]">
                {t('گروه‌بندی (Group By)', 'Group By Dimension')}
              </span>
              <select
                aria-label={t('گروه‌بندی متریک', 'Group metrics by')}
                value={groupBy}
                onChange={(e) => setGroupBy(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
              >
                <option value="series">series</option>
                <option value="service">service</option>
                <option value="environment">environment</option>
                <option value="none">none (combined)</option>
                <option value="attribute">attribute:&lt;key&gt;</option>
              </select>
            </label>

            <div className="flex flex-col justify-end gap-2">
              {groupBy === 'attribute' && (
                <input
                  type="text"
                  dir="ltr"
                  value={attrGroupKey}
                  onChange={(e) => setAttrGroupKey(e.target.value)}
                  placeholder="http.route"
                  className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
                />
              )}
              <label className="inline-flex items-center gap-1.5 cursor-pointer py-1.5">
                <input
                  type="checkbox"
                  checked={comparePrevious}
                  onChange={(e) => setComparePrevious(e.target.checked)}
                />
                <span className="font-semibold">{t('مقایسه با بازه قبلی', 'Compare previous period')}</span>
              </label>
            </div>
          </div>

          {tabError ? (
            <EmptyState
              icon={tabError.status === 403 ? Lock : AlertTriangle}
              title={
                tabError.status === 403
                  ? t('عدم دسترسی به کاوشگر متریک‌ها', 'Permission Required for Metrics Explorer')
                  : t('خطا در دریافت داده‌های متریک', 'Unable to Load Metrics Explorer')
              }
              description={tabError.message}
              action={
                tabError.status !== 403 ? (
                  <button
                    type="button"
                    onClick={() => void loadMetricsExplorer()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold cursor-pointer hover:border-emerald-500"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>{t('تلاش مجدد', 'Retry')}</span>
                  </button>
                ) : undefined
              }
            />
          ) : !metricsResult || metricsResult.status === 'unavailable' ? (
            <EmptyState
              icon={BarChart3}
              title={t('داده متریک برای این فیلتر موجود نیست', 'No Metric Points for Current Filter')}
              description={t(
                'پس از ارسال متریک‌های OTLP یا تغییر بازه زمانی، نمودارهای تجمیعی و مقایسه تاریخی نمایش داده می‌شوند.',
                'Adjust filters or ingest OTLP metrics to inspect time-bucketed aggregations and period comparisons.'
              )}
            />
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
                {[
                  { label: t('تعداد نمونه', 'Points'), val: metricsResult.summary.point_count },
                  { label: 'MIN', val: metricsResult.summary.min ?? '—' },
                  { label: 'AVG', val: metricsResult.summary.avg ?? '—' },
                  { label: 'MAX', val: metricsResult.summary.max ?? '—' },
                  { label: 'LATEST', val: metricsResult.summary.latest ?? '—' },
                  {
                    label: t('مقایسه بازه قبل', 'Prev Period Δ'),
                    val:
                      metricsResult.comparison.status === 'available' &&
                      metricsResult.comparison.delta_pct !== null
                        ? `${metricsResult.comparison.delta_pct > 0 ? '+' : ''}${metricsResult.comparison.delta_pct}%`
                        : t('داده قبلی ناکافی', 'N/A'),
                  },
                ].map((stat) => (
                  <div
                    key={stat.label}
                    className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1"
                  >
                    <span className="block text-[10px] font-bold text-[var(--text-muted)] uppercase">
                      {stat.label}
                    </span>
                    <span className="block font-mono text-base font-extrabold tabular-nums">
                      {stat.val}
                    </span>
                  </div>
                ))}
              </div>

              <div className="space-y-3">
                {metricsResult.groups.map((grp) => {
                  const maxBucketVal = Math.max(
                    1,
                    ...grp.buckets.map((b) => Math.abs(b.value ?? 0))
                  );
                  return (
                    <div
                      key={grp.group_key}
                      className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="font-mono text-xs font-extrabold">{grp.group_key}</p>
                          <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                            n={grp.sample_count} · min={grp.min ?? '—'} · avg={grp.avg ?? '—'} · max=
                            {grp.max ?? '—'} · latest={grp.latest ?? '—'} {grp.unit}
                          </p>
                        </div>
                        <span className="font-mono text-[10px] px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] uppercase">
                          {aggregation}
                        </span>
                      </div>

                      <div className="grid grid-cols-12 sm:grid-cols-24 gap-1 items-end h-20 pt-1">
                        {grp.buckets.slice(-24).map((b) => {
                          const pct =
                            b.value !== null
                              ? Math.max(10, Math.round((Math.abs(b.value) / maxBucketVal) * 100))
                              : 4;
                          return (
                            <div
                              key={b.bucket_start}
                              title={`${b.label}: ${b.value ?? '—'} (${b.sample_count} pts)`}
                              className="flex flex-col items-center justify-end gap-1 h-full"
                            >
                              <div
                                className={`w-2 rounded-t ${
                                  b.value !== null ? 'bg-emerald-500/80' : 'bg-[var(--border-subtle)]'
                                }`}
                                style={{ height: `${pct}%` }}
                              />
                              <span className="font-mono text-[9px] text-[var(--text-muted)] truncate max-w-full">
                                {b.label.slice(-5)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 3: ENHANCED LOG INTELLIGENCE & LIVE TAIL */}
      {activeTab === 'logs' && (
        <div className="space-y-4">
          <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]" role="tablist" aria-label={t('حالت نمایش لاگ', 'Log view mode')}>
            <button
              type="button"
              role="tab"
              aria-selected={logsViewMode === 'intelligence'}
              onClick={() => setLogsViewMode('intelligence')}
              className={`px-3 py-1 rounded-md text-xs font-bold cursor-pointer ${
                logsViewMode === 'intelligence'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {t('تحلیل هوشمند', 'Intelligence Summary')}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={logsViewMode === 'live_tail'}
              onClick={() => setLogsViewMode('live_tail')}
              className={`px-3 py-1 rounded-md text-xs font-bold cursor-pointer ${
                logsViewMode === 'live_tail'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {t('جریان زنده (Live Tail)', 'Live Tail')}
            </button>
          </div>

          {logsViewMode === 'live_tail' ? (
            <LiveOrgLogsPanel
              orgSlug={orgSlug}
              enabled={activeTab === 'logs' && logsViewMode === 'live_tail'}
              initialServiceId={selectedServiceId}
              initialEnvironmentId={selectedEnvironmentId}
              initialTraceId={logTraceFilter}
              initialRequestId={contextRequestId}
              initialTimeRange={mapObservabilityRangeToLogRange(range)}
              hideIntelligenceLink
              onSwitchToDemo={onSwitchToDemo}
            />
          ) : (
          <>
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute top-2.5 start-2.5 text-[var(--text-muted)]" />
              <input
                type="text"
                value={logSearch}
                onChange={(e) => setLogSearch(e.target.value)}
                placeholder={t('جستجو در پیام، event_type، trace...', 'Search message, event_type, trace...')}
                className="w-full ps-8 pe-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
              />
            </div>

            <select
              aria-label={t('شدت لاگ', 'Log severity filter')}
              value={logSeverity}
              onChange={(e) => setLogSeverity(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-semibold"
            >
              <option value="">{t('همه سطوح شدت', 'All Severities')}</option>
              <option value="critical">critical</option>
              <option value="error">error</option>
              <option value="warning">warning</option>
              <option value="info">info</option>
              <option value="debug">debug</option>
            </select>

            <input
              type="text"
              dir="ltr"
              value={logEventType}
              onChange={(e) => setLogEventType(e.target.value)}
              placeholder={t('نوع رویداد (مثلا otlp.log)', 'event_type filter')}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
            />

            <input
              type="text"
              dir="ltr"
              value={logTraceFilter}
              onChange={(e) => setLogTraceFilter(e.target.value)}
              placeholder={t('فیلتر trace_id', 'trace_id filter')}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
            />
          </div>

          {tabError ? (
            <EmptyState
              icon={tabError.status === 403 ? Lock : AlertTriangle}
              title={
                tabError.status === 403
                  ? t('عدم دسترسی به هوشمندی لاگ‌ها', 'Permission Required for Log Intelligence')
                  : t('خطا در دریافت داده‌های لاگ', 'Unable to Load Log Intelligence')
              }
              description={tabError.message}
              action={
                tabError.status !== 403 ? (
                  <button
                    type="button"
                    onClick={() => void loadLogIntelligence()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold cursor-pointer hover:border-emerald-500"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>{t('تلاش مجدد', 'Retry')}</span>
                  </button>
                ) : undefined
              }
            />
          ) : !logIntel || logIntel.total_matching === 0 ? (
            <EmptyState
              icon={Terminal}
              title={t('رویداد لاگی با این فیلتر یافت نشد', 'No Matching Log Intelligence Events')}
              description={t(
                'فیلترها را تغییر دهید یا تله‌متری OTLP/Webhook برای سرویس‌های مجاز ارسال کنید.',
                'No sanitized log events matched the selected scope and window.'
              )}
            />
          ) : (
            <div className="space-y-4">
              {/* Severity Distribution + Spike Histogram */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
                <div className="lg:col-span-5 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-extrabold text-xs">
                      {t('توزیع شدت و نوع رویدادها', 'Severity & Event Type Breakdown')}
                    </h3>
                    <span className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                      {logIntel.total_matching} {t('رویداد', 'events')}
                    </span>
                  </div>
                  <div className="grid grid-cols-5 gap-1.5 font-mono text-center">
                    {(['critical', 'error', 'warning', 'info', 'debug'] as const).map((sev) => (
                      <div
                        key={sev}
                        className="p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                      >
                        <span className="block text-[9px] uppercase text-[var(--text-muted)]">
                          {sev}
                        </span>
                        <span
                          className={`font-extrabold text-sm tabular-nums ${
                            (sev === 'critical' || sev === 'error') &&
                            (logIntel.severity_breakdown[sev] || 0) > 0
                              ? 'text-rose-600 dark:text-rose-400'
                              : ''
                          }`}
                        >
                          {logIntel.severity_breakdown[sev] || 0}
                        </span>
                      </div>
                    ))}
                  </div>
                  {logIntel.error_signatures.length > 0 && (
                    <div className="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
                      <span className="block text-[11px] font-bold text-[var(--text-secondary)]">
                        {t('الگوهای خطای تکراری (Error Signatures)', 'Top Normalized Error Clusters')}
                      </span>
                      {logIntel.error_signatures.slice(0, 4).map((sig) => (
                        <div
                          key={`${sig.service_slug}-${sig.signature}`}
                          className="p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2 font-mono text-[10px]"
                        >
                          <span className="truncate text-rose-700 dark:text-rose-300">
                            {sig.service_slug}: {sig.signature}
                          </span>
                          <span className="font-extrabold shrink-0 tabular-nums">×{sig.count}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="lg:col-span-7 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <h3 className="font-extrabold text-xs">
                    {t('هیستوگرام جهش خطا و حجم لاگ', 'Log Volume & Error Spike Histogram')}
                  </h3>
                  {(() => {
                    const maxBucket = Math.max(
                      1,
                      ...logIntel.histogram.map((h) => h.total_count)
                    );
                    return (
                      <div className="grid grid-cols-12 sm:grid-cols-24 gap-1 items-end h-28 pt-1">
                        {logIntel.histogram.slice(-24).map((h) => {
                          const totalPct =
                            h.total_count > 0
                              ? Math.max(10, Math.round((h.total_count / maxBucket) * 100))
                              : 4;
                          const errPct =
                            h.error_count > 0
                              ? Math.max(10, Math.round((h.error_count / maxBucket) * 100))
                              : 0;
                          return (
                            <div
                              key={h.bucket_start}
                              title={`${h.label}: total=${h.total_count}, error=${h.error_count}, warn=${h.warning_count}`}
                              className="flex flex-col items-center justify-end gap-1 h-full"
                            >
                              <div className="w-full flex items-end justify-center gap-0.5 flex-1">
                                <div
                                  className="w-1.5 rounded-t bg-sky-500/70"
                                  style={{ height: `${totalPct}%` }}
                                />
                                {errPct > 0 && (
                                  <div
                                    className="w-1.5 rounded-t bg-rose-500/85"
                                    style={{ height: `${errPct}%` }}
                                  />
                                )}
                              </div>
                              <span className="font-mono text-[9px] text-[var(--text-muted)] truncate max-w-full">
                                {h.label.slice(-5)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })()}

                  {(logIntel.correlated_alerts.length > 0 ||
                    logIntel.correlated_incidents.length > 0) && (
                    <div className="pt-2 border-t border-[var(--border-subtle)] flex flex-wrap gap-2 text-[10px] font-mono">
                      {logIntel.correlated_incidents.slice(0, 3).map((inc) => (
                        <Link
                          key={inc.id}
                          to={`${base}/incidents/${inc.id}`}
                          className="px-2 py-1 rounded border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 hover:underline"
                        >
                          INC: {inc.service_slug} · {inc.title}
                        </Link>
                      ))}
                      {logIntel.correlated_alerts.slice(0, 3).map((al) => (
                        <Link
                          key={al.id}
                          to={`${base}/alerts`}
                          className="px-2 py-1 rounded border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 hover:underline"
                        >
                          ALT: {al.service_slug} · {al.title}
                        </Link>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Log Stream */}
              <div className="space-y-2 font-mono text-xs">
                {logIntel.logs.map((ev) => (
                  <div
                    key={ev.id}
                    className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`font-bold uppercase ${
                            ev.severity === 'critical' || ev.severity === 'error'
                              ? 'text-rose-600 dark:text-rose-400'
                              : ev.severity === 'warning'
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-emerald-600 dark:text-emerald-400'
                          }`}
                        >
                          {ev.severity}
                        </span>
                        <span>·</span>
                        <span>
                          {ev.service_slug}/{ev.environment_slug}
                        </span>
                        <span>·</span>
                        <span className="text-[var(--text-muted)]">{ev.event_type}</span>
                        {ev.trace_id && (
                          <button
                            type="button"
                            onClick={() => handleOpenTraceFromElsewhere(ev.trace_id!)}
                            className="px-1.5 py-0.5 rounded border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 text-[10px] font-bold cursor-pointer hover:underline"
                          >
                            trace:{ev.trace_id.slice(0, 12)}
                          </button>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-[var(--text-muted)] tabular-nums">{ev.occurred_at}</span>
                        <button
                          type="button"
                          onClick={() => setInspectedLog(ev)}
                          className="font-sans px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[10px] font-bold cursor-pointer"
                        >
                          {t('جزئیات', 'Inspect')}
                        </button>
                      </div>
                    </div>
                    <p className="text-[var(--text-primary)] break-all">{ev.message}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
          </>
          )}
        </div>
      )}

      {/* TAB 4: DISTRIBUTED TRACING & WATERFALL */}
      {activeTab === 'traces' && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute top-2.5 start-2.5 text-[var(--text-muted)]" />
              <input
                type="text"
                value={traceSearch}
                onChange={(e) => setTraceSearch(e.target.value)}
                placeholder={t('جستجو trace_id، نام span یا سرویس...', 'Search trace_id, operation, service...')}
                className="w-full ps-8 pe-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
              />
            </div>

            <select
              aria-label={t('فیلتر وضعیت Trace', 'Trace status filter')}
              value={traceStatusFilter}
              onChange={(e) => setTraceStatusFilter(e.target.value as 'error' | 'ok' | '')}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-semibold"
            >
              <option value="">{t('همه وضعیت‌ها', 'All Traces')}</option>
              <option value="error">{t('فقط دارای خطا (Error)', 'Error Traces Only')}</option>
              <option value="ok">{t('موفق (OK)', 'OK Traces Only')}</option>
            </select>

            <input
              type="number"
              min="0"
              dir="ltr"
              value={traceMinDurMs}
              onChange={(e) => setTraceMinDurMs(e.target.value)}
              placeholder={t('حداقل مدت (ms)', 'Min duration (ms)')}
              className="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono"
            />
          </div>

          {tabError ? (
            <EmptyState
              icon={tabError.status === 403 ? Lock : AlertTriangle}
              title={
                tabError.status === 403
                  ? t('عدم دسترسی به ردیابی توزیع‌شده', 'Permission Required for Distributed Tracing')
                  : t('خطا در دریافت فهرست Traceها', 'Unable to Load Distributed Traces')
              }
              description={tabError.message}
              action={
                tabError.status !== 403 ? (
                  <button
                    type="button"
                    onClick={() => void loadTraces()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold cursor-pointer hover:border-emerald-500"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>{t('تلاش مجدد', 'Retry')}</span>
                  </button>
                ) : undefined
              }
            />
          ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            {/* Trace list */}
            <div className="lg:col-span-5 space-y-2">
              {tracesList.length === 0 ? (
                <EmptyState
                  icon={Radar}
                  title={t('تراکنشی (Trace) در این بازه یافت نشد', 'No Distributed Traces Found')}
                  description={t(
                    'اسپن‌های OTLP دریافت‌شده در /api/v1/otlp/v1/traces یا لاگ‌های دارای trace_id اینجا نمایش داده می‌شوند.',
                    'OTLP trace spans from /api/v1/otlp/v1/traces and trace-correlated logs appear here.'
                  )}
                />
              ) : (
                tracesList.map((tr) => {
                  const selected = tr.trace_id === selectedTraceId;
                  return (
                    <button
                      key={tr.trace_id}
                      type="button"
                      onClick={() => handleSelectTrace(tr.trace_id)}
                      className={`w-full text-start p-3.5 rounded-xl border transition space-y-1.5 cursor-pointer ${
                        selected
                          ? 'bg-emerald-500/8 border-emerald-500'
                          : 'bg-[var(--bg-card)] border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-extrabold truncate">
                          {tr.root_operation}
                        </span>
                        <span
                          className={`px-1.5 py-0.5 rounded font-mono text-[10px] font-bold uppercase ${
                            tr.status === 'error'
                              ? 'bg-rose-500/15 text-rose-700 dark:text-rose-300'
                              : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                          }`}
                        >
                          {tr.status}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                        <span>
                          {tr.root_service_slug} · {tr.span_count} spans · {tr.log_count} logs
                        </span>
                        <span className="font-bold text-[var(--text-primary)]">{tr.duration_ms} ms</span>
                      </div>
                      <div className="font-mono text-[10px] text-[var(--text-muted)] truncate">
                        {tr.trace_id} · {tr.source}
                      </div>
                    </button>
                  );
                })
              )}
            </div>

            {/* Trace Waterfall Inspector */}
            <div className="lg:col-span-7 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
              {(originFrom === 'logs' || (originFrom === 'incident' && originIncidentId)) && (
                <div className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px]">
                  <span className="text-[var(--text-secondary)]">
                    {originFrom === 'incident'
                      ? t('بازشده از صفحه بررسی رخداد', 'Opened from Incident Investigation')
                      : t('بازشده از جریان یا هوشمندی لاگ‌ها', 'Opened from Log Investigation')}
                  </span>
                  {originFrom === 'incident' && originIncidentId ? (
                    <Link
                      to={`${base}/incidents/${encodeURIComponent(originIncidentId)}`}
                      className="inline-flex items-center gap-1 font-bold text-emerald-700 dark:text-emerald-300 hover:underline"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>{t('بازگشت به رخداد', 'Back to Incident')}</span>
                    </Link>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleOpenLogsForTrace(selectedTraceId || '', logsViewMode)}
                      className="inline-flex items-center gap-1 font-bold text-emerald-700 dark:text-emerald-300 hover:underline cursor-pointer"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>{t('بازگشت به لاگ‌ها', 'Back to Logs')}</span>
                    </button>
                  )}
                </div>
              )}

              {!selectedTraceId ? (
                <EmptyState
                  icon={Radar}
                  title={t('یک Trace را برای مشاهده Waterfall انتخاب کنید', 'Select a Trace to Inspect Span Waterfall')}
                  description={t(
                    'سلسله‌مراتب اسپن‌ها، اسپن‌های کند، تماس بین سرویس‌ها و لاگ‌های هم‌بسته اینجا نمایش داده می‌شود.',
                    'Inspect parent/child span hierarchy, slow spans, service hops, correlated logs, and incidents.'
                  )}
                />
              ) : traceLoading ? (
                <div
                  className="p-8 text-center text-xs text-[var(--text-muted)]"
                  role="status"
                  aria-live="polite"
                >
                  {t('در حال بارگذاری آبشار Trace...', 'Loading trace span waterfall...')}
                </div>
              ) : traceError && traceError.status === 403 ? (
                <EmptyState
                  icon={Lock}
                  title={t('دسترسی به این Trace مجاز نیست', 'Trace Access Restricted')}
                  description={t(
                    'این Trace در سرویس یا محیطی قرار دارد که خارج از مجوزهای RBAC شماست.',
                    'This trace belongs to a service or environment outside your RBAC permissions.'
                  )}
                />
              ) : traceError && traceError.status === 404 ? (
                <EmptyState
                  icon={Radar}
                  title={t('این Trace یافت نشد', 'Trace Not Found')}
                  description={t(
                    'هیچ اسپن یا لاگ هم‌بسته‌ای برای این شناسه در این سازمان ثبت نشده است.',
                    'No OTLP spans or correlated logs were found for this trace_id in this organization.'
                  )}
                />
              ) : traceError ? (
                <EmptyState
                  icon={AlertTriangle}
                  title={t('خطا در بارگذاری جزئیات Trace', 'Unable to Load Trace Details')}
                  description={traceError.message}
                  action={
                    <button
                      type="button"
                      onClick={() => void loadTraceWaterfall(selectedTraceId)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold cursor-pointer hover:border-emerald-500"
                    >
                      <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>{t('تلاش مجدد', 'Retry')}</span>
                    </button>
                  }
                />
              ) : !traceDetail ? (
                <EmptyState
                  icon={Radar}
                  title={t('جزئیات این Trace در دسترس نیست', 'Trace Details Unavailable')}
                  description={t(
                    'ممکن است این Trace وجود نداشته باشد یا در محیطی باشد که دسترسی مشاهده آن را ندارید.',
                    'Trace not found or restricted to an environment outside your RBAC permissions.'
                  )}
                />
              ) : (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-[var(--border-subtle)]">
                    <div className="space-y-1 min-w-0">
                      <p dir="ltr" className="font-mono text-xs font-extrabold break-all text-left">
                        {traceDetail.trace_id}
                      </p>
                      <p className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                        total {traceDetail.duration_ms} ms · {traceDetail.span_count} spans ·{' '}
                        {traceDetail.log_count} logs · slow ≥ {traceDetail.slow_threshold_ms} ms
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                        {traceDetail.correlation_source && (
                          <span className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
                            {traceDetail.correlation_source}
                          </span>
                        )}
                        <span className="text-[var(--text-muted)]">
                          {traceDetail.services_involved.map((s) => s.service_slug).join(' → ')}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleOpenLogsForTrace(traceDetail.trace_id, 'intelligence')}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-[11px] font-bold cursor-pointer"
                      >
                        <Terminal className="w-3.5 h-3.5 text-emerald-600" aria-hidden="true" />
                        <span>{t('مشاهده لاگ‌های این Trace', 'View Trace Logs')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleOpenLogsForTrace(traceDetail.trace_id, 'live_tail')}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer hover:bg-emerald-700"
                      >
                        <Activity className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>{t('باز کردن در Live Tail', 'Open in Live Tail')}</span>
                      </button>
                    </div>
                  </div>

                  {/* Shared Request IDs */}
                  {traceDetail.shared_request_ids && traceDetail.shared_request_ids.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                      <span className="font-sans font-bold text-[var(--text-secondary)]">
                        {t('شناسه‌های درخواست مشترک:', 'Shared request_id:')}
                      </span>
                      {traceDetail.shared_request_ids.map((rid) => (
                        <span
                          key={rid}
                          dir="ltr"
                          className="px-2 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-primary)]"
                        >
                          {rid}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Honest Data Integrity / Truncation / Missing-Parent Notices */}
                  {(traceDetail.has_missing_parents ||
                    traceDetail.spans_truncated ||
                    traceDetail.logs_truncated) && (
                    <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/35 text-[11px] text-amber-800 dark:text-amber-200 space-y-1">
                      {traceDetail.has_missing_parents && (
                        <p>
                          {t(
                            `${traceDetail.orphan_span_count ?? 1} اسپن والد ناموجود دارد (Missing Parent Span) و به‌عنوان ریشه موقت نمایش داده شده است.`,
                            `${traceDetail.orphan_span_count ?? 1} orphan span(s) reference a missing parent_span_id and are shown at root depth.`
                          )}
                        </p>
                      )}
                      {traceDetail.spans_truncated && (
                        <p>
                          {t(
                            `تعداد اسپن‌ها به سقف ${traceDetail.span_limit ?? 500} محدود شده است.`,
                            `Span waterfall truncated at ${traceDetail.span_limit ?? 500} spans.`
                          )}
                        </p>
                      )}
                      {traceDetail.logs_truncated && (
                        <p>
                          {t(
                            `تعداد لاگ‌های هم‌بسته به سقف ${traceDetail.log_limit ?? 300} محدود شده است.`,
                            `Correlated logs truncated at ${traceDetail.log_limit ?? 300} events.`
                          )}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Service Hops */}
                  {traceDetail.service_hops.length > 0 && (
                    <div className="space-y-1.5">
                      <h4 className="font-bold text-[11px] text-[var(--text-secondary)]">
                        {t('مسیر فراخوانی بین سرویس‌ها (Service Hops)', 'Cross-Service Span Hops')}
                      </h4>
                      <div dir="ltr" className="flex flex-wrap gap-2 font-mono text-[10px]">
                        {traceDetail.service_hops.map((hop, idx) => (
                          <span
                            key={`${hop.source_service_id}-${hop.target_service_id}-${idx}`}
                            className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] tabular-nums"
                          >
                            {hop.source_service_slug} → {hop.target_service_slug} · ×{hop.call_count} ·
                            max {hop.max_duration_ms}ms
                            {hop.error_count > 0 ? ` · ${hop.error_count} err` : ''}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Span Waterfall Bars */}
                  {traceDetail.spans.length === 0 ? (
                    <div className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
                      {t(
                        'اسپن OTLP برای این Trace ثبت نشده است؛ تنها لاگ‌های هم‌بسته نمایش داده می‌شوند.',
                        'No OTLP spans recorded for this trace; displaying correlated log events only.'
                      )}
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      <h4 className="font-bold text-[11px] text-[var(--text-secondary)]">
                        {t('نمودار آبشاری اسپن‌ها (Span Waterfall)', 'Span Timing Waterfall')}
                      </h4>
                      <div dir="ltr" className="space-y-1.5 text-left">
                        {traceDetail.spans.map((sp) => {
                          const total = Math.max(traceDetail.duration_ms, 1);
                          const leftPct = Math.min(92, (sp.offset_ms / total) * 100);
                          const widthPct = Math.max(4, Math.min(100 - leftPct, (sp.duration_ms / total) * 100));
                          const isHighlighted = highlightedSpanId === sp.span_id;
                          const hasAttrs = sp.attributes && Object.keys(sp.attributes).length > 0;
                          return (
                            <div
                              key={sp.id}
                              data-span-id={sp.span_id}
                              className={`p-2 rounded-lg border space-y-1 transition ${
                                isHighlighted
                                  ? 'bg-sky-500/10 border-sky-500'
                                  : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                              }`}
                            >
                              <div
                                className="flex items-center justify-between gap-2 font-mono text-[11px]"
                                style={{ paddingLeft: `${Math.min(sp.depth, 5) * 14}px` }}
                              >
                                <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                                  <span className="font-bold truncate">{sp.name}</span>
                                  <span className="text-[10px] text-[var(--text-muted)]">
                                    ({sp.service_slug})
                                  </span>
                                  {sp.status_code === 'error' && (
                                    <span className="px-1 py-0.2 rounded bg-rose-500/15 text-rose-700 dark:text-rose-300 text-[9px] font-bold">
                                      ERROR
                                    </span>
                                  )}
                                  {sp.is_slow && (
                                    <span className="px-1 py-0.2 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 text-[9px] font-bold">
                                      SLOW
                                    </span>
                                  )}
                                  {sp.is_missing_parent && (
                                    <span className="px-1 py-0.2 rounded bg-purple-500/15 text-purple-700 dark:text-purple-300 text-[9px] font-bold">
                                      ORPHAN
                                    </span>
                                  )}
                                </div>
                                <span className="tabular-nums shrink-0 font-bold">
                                  {sp.duration_ms} ms
                                </span>
                              </div>
                              <div className="relative h-2 rounded bg-[var(--bg-card)] overflow-hidden">
                                <div
                                  className={`absolute top-0 bottom-0 rounded ${
                                    sp.status_code === 'error'
                                      ? 'bg-rose-500'
                                      : sp.is_slow
                                      ? 'bg-amber-500'
                                      : 'bg-emerald-500'
                                  }`}
                                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                                />
                              </div>
                              {(sp.status_message || hasAttrs) && (
                                <details className="text-[10px] text-[var(--text-muted)] font-mono">
                                  <summary className="cursor-pointer select-none hover:text-[var(--text-primary)]">
                                    span:{sp.span_id.slice(0, 12)}
                                    {sp.parent_span_id ? ` · parent:${sp.parent_span_id.slice(0, 12)}` : ' · root'}
                                    {sp.status_message ? ` · ${sp.status_message}` : ''}
                                  </summary>
                                  {hasAttrs && (
                                    <pre className="mt-1 p-2 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] overflow-x-auto whitespace-pre-wrap">
                                      {JSON.stringify(sp.attributes, null, 2)}
                                    </pre>
                                  )}
                                </details>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Correlated Trace Logs */}
                  <div className="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
                    <h4 className="font-bold text-[11px] text-[var(--text-secondary)]">
                      {t('لاگ‌های هم‌بسته با این Trace', 'Correlated Trace Logs')} ({traceDetail.logs.length})
                    </h4>
                    {traceDetail.logs.length === 0 ? (
                      <p className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
                        {t(
                          'هیچ لاگ هم‌بسته‌ای برای این Trace در محدوده مجاز شما ثبت نشده است.',
                          'No correlated logs recorded for this trace in your permitted scope.'
                        )}
                      </p>
                    ) : (
                      <div className="space-y-1.5 font-mono text-[11px]">
                        {traceDetail.logs.map((lg) => (
                          <div
                            key={lg.id}
                            className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-[var(--text-muted)]">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span
                                  className={`font-bold uppercase ${
                                    lg.severity === 'critical' || lg.severity === 'error'
                                      ? 'text-rose-600 dark:text-rose-400'
                                      : lg.severity === 'warning'
                                      ? 'text-amber-600 dark:text-amber-400'
                                      : 'text-emerald-600 dark:text-emerald-400'
                                  }`}
                                >
                                  {lg.severity}
                                </span>
                                <span>
                                  · {lg.service_slug}/{lg.environment_slug}
                                </span>
                                {lg.span_id && (
                                  <button
                                    type="button"
                                    onClick={() => setHighlightedSpanId(lg.span_id!)}
                                    className="px-1.5 py-0.5 rounded bg-sky-500/10 border border-sky-500/35 text-sky-700 dark:text-sky-300 cursor-pointer hover:underline"
                                  >
                                    span:{lg.span_id.slice(0, 12)}
                                  </button>
                                )}
                                {lg.correlation_key_source === 'correlation_id' && (
                                  <span className="px-1.5 py-0.5 rounded bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[9px]">
                                    via correlation_id
                                  </span>
                                )}
                              </div>
                              <span className="tabular-nums">{lg.occurred_at}</span>
                            </div>
                            <p className="text-[var(--text-primary)] break-all">{lg.message}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Correlated Alerts & Incidents */}
                  {(traceDetail.correlated_incidents.length > 0 ||
                    traceDetail.correlated_alerts.length > 0) && (
                    <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
                      <p className="text-[10px] text-[var(--text-muted)]">
                        {t(
                          'هم‌بستگی رخدادها و هشدارها بر اساس هم‌پوشانی سرویس و بازه زمانی (±۳۰ دقیقه) است:',
                          'Incidents and alerts correlated by service and time-window overlap (±30m):'
                        )}
                      </p>
                      <div className="flex flex-wrap gap-2 text-[10px] font-mono">
                        {traceDetail.correlated_incidents.map((inc) => (
                          <Link
                            key={inc.id}
                            to={`${base}/incidents/${inc.id}?from=trace&traceId=${encodeURIComponent(traceDetail.trace_id)}`}
                            className="px-2 py-1 rounded border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 hover:underline"
                          >
                            INC ({inc.priority}): {inc.title}
                          </Link>
                        ))}
                        {traceDetail.correlated_alerts.map((al) => (
                          <Link
                            key={al.id}
                            to={`${base}/alerts`}
                            className="px-2 py-1 rounded border border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300 hover:underline"
                          >
                            ALERT: {al.title}
                          </Link>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
          )}
        </div>
      )}

      {/* TAB 5: TOPOLOGY, SLOS & SERVICE HEALTH HISTORY */}
      {activeTab === 'topology_history' && (
        <div className="space-y-4">
          {!workspace ? (
            <EmptyState
              icon={Server}
              title={t('برای مشاهده توپولوژی و تاریخچه یک سرویس را انتخاب کنید', 'Select a Service for Topology & Health History')}
              description={t(
                'از منوی کشویی بالای صفحه یک سرویس انتخاب کنید تا وابستگی‌های بالادست/پایین‌دست، وضعیت SLO و تاریخچه سلامت واقعی آن نمایش داده شود.',
                'Choose a specific service above to inspect its upstream/downstream dependencies, active SLO burn/forecasts, and real chronological health history.'
              )}
            />
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              {/* Upstream & Downstream + SLOs */}
              <div className="lg:col-span-6 space-y-4">
                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-extrabold text-xs flex items-center gap-1.5">
                      <GitBranch className="w-4 h-4 text-sky-500" />
                      <span>{t('وابستگی‌های سرویس', 'Service Dependency Context')}</span>
                    </h3>
                    <Link
                      to={`${base}/dependencies?serviceId=${workspace.service.id}`}
                      className="text-emerald-600 dark:text-emerald-400 font-bold hover:underline"
                    >
                      {t('گراف کامل →', 'Topology Map →')}
                    </Link>
                  </div>
                  {!workspace.dependencies.visible ? (
                    <p className="text-xs text-[var(--text-muted)]">
                      {t('دسترسی dependency.view محدود شده است.', 'Dependency view permission required.')}
                    </p>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[11px]">
                      <div className="space-y-1.5">
                        <span className="font-bold text-[var(--text-muted)] block">
                          {t('بالادستی (Dependencies)', 'Upstream')} ({workspace.dependencies.upstream.length})
                        </span>
                        {workspace.dependencies.upstream.length === 0 ? (
                          <p className="text-[var(--text-muted)]">—</p>
                        ) : (
                          workspace.dependencies.upstream.map((d) => (
                            <button
                              key={d.dependency_id}
                              type="button"
                              onClick={() => handleSelectService(d.service_id)}
                              className="w-full text-start p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 flex items-center justify-between gap-2 cursor-pointer"
                            >
                              <span className="font-bold truncate">{d.service_name}</span>
                              <span className="font-mono text-[10px] uppercase">{d.health_status}</span>
                            </button>
                          ))
                        )}
                      </div>
                      <div className="space-y-1.5">
                        <span className="font-bold text-[var(--text-muted)] block">
                          {t('مصرف‌کنندگان (Downstream)', 'Downstream')} ({workspace.dependencies.downstream.length})
                        </span>
                        {workspace.dependencies.downstream.length === 0 ? (
                          <p className="text-[var(--text-muted)]">—</p>
                        ) : (
                          workspace.dependencies.downstream.map((d) => (
                            <button
                              key={d.dependency_id}
                              type="button"
                              onClick={() => handleSelectService(d.service_id)}
                              className="w-full text-start p-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 flex items-center justify-between gap-2 cursor-pointer"
                            >
                              <span className="font-bold truncate">{d.service_name}</span>
                              <span className="font-mono text-[10px] uppercase">{d.health_status}</span>
                            </button>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-extrabold text-xs flex items-center gap-1.5">
                      <Target className="w-4 h-4 text-emerald-500" />
                      <span>{t('وضعیت SLO و بودجه خطا', 'Service SLOs & Error Budgets')}</span>
                    </h3>
                    <Link
                      to={`${base}/slos`}
                      className="text-emerald-600 dark:text-emerald-400 font-bold hover:underline"
                    >
                      {t('مدیریت SLO →', 'SLOs Console →')}
                    </Link>
                  </div>
                  {workspace.slos.length === 0 ? (
                    <p className="text-xs text-[var(--text-muted)]">
                      {t('هنوز SLO فعالی برای این سرویس ثبت نشده است.', 'No active SLOs configured for this service.')}
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {workspace.slos.map((slo) => (
                        <div
                          key={slo.id}
                          className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold">{slo.name}</span>
                            <span className="font-mono text-[10px] uppercase px-2 py-0.5 rounded border border-[var(--border-subtle)]">
                              {slo.data_status}
                            </span>
                          </div>
                          <p className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                            target={slo.target_pct}% · current={formatNumber(slo.sli_value, '%')} · burn=
                            {slo.burn_rate !== null ? `${slo.burn_rate}x` : '—'} · remaining=
                            {formatNumber(slo.remaining_budget_share_pct, '%')}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Service Health History */}
              <div className="lg:col-span-6 p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="font-extrabold text-xs flex items-center gap-1.5">
                    <ShieldAlert className="w-4 h-4 text-amber-500" />
                    <span>{t('تاریخچه سلامت واقعی سرویس', 'Chronological Service Health History')}</span>
                  </h3>
                  <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">
                    {workspace.health_history.length} {t('رویداد', 'events')}
                  </span>
                </div>
                {workspace.health_history.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)] py-4">
                    {t(
                      'در این بازه زمانی رویداد تغییر سلامت (هشدار، رخداد، تخطی SLO یا تغییر وابستگی) ثبت نشده است.',
                      'No alerts, incidents, SLO degradations, or dependency mutations recorded in this window.'
                    )}
                  </p>
                ) : (
                  <div className="space-y-2 max-h-[420px] overflow-y-auto pe-1">
                    {workspace.health_history.map((item) => (
                      <div
                        key={item.id}
                        className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                      >
                        <div className="flex items-center justify-between gap-2 font-mono text-[10px]">
                          <span
                            className={`uppercase font-bold ${
                              item.severity === 'critical' || item.severity === 'error'
                                ? 'text-rose-600 dark:text-rose-400'
                                : item.severity === 'warning'
                                ? 'text-amber-600 dark:text-amber-400'
                                : 'text-emerald-600 dark:text-emerald-400'
                            }`}
                          >
                            {item.event_kind}
                          </span>
                          <span className="text-[var(--text-muted)] tabular-nums">
                            {item.timestamp}
                          </span>
                        </div>
                        <p className="text-xs font-semibold text-[var(--text-primary)]">
                          {item.title}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Correlated Log Detail Modal */}
      <Modal
        open={Boolean(inspectedLog)}
        onClose={() => setInspectedLog(null)}
        title={inspectedLog ? `${inspectedLog.service_slug} · ${inspectedLog.event_type}` : ''}
        footer={
          inspectedLog?.trace_id ? (
            <button
              type="button"
              onClick={() => {
                const tid = inspectedLog.trace_id!;
                setInspectedLog(null);
                handleOpenTraceFromElsewhere(tid);
              }}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              {t('باز کردن آبشار Trace مرتبط', 'Open Trace Waterfall')}
            </button>
          ) : undefined
        }
      >
        {inspectedLog && (
          <div className="space-y-3">
            {!inspectedLog.trace_id && (
              <div className="p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
                {t(
                  'شناسه trace_id برای این لاگ ثبت نشده است؛ امکان پرش مستقیم به آبشار Trace وجود ندارد.',
                  'No trace_id attached to this log event. Direct trace waterfall navigation is unavailable.'
                )}
              </div>
            )}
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
