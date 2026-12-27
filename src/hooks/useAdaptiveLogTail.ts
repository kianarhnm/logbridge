/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  OtelApiError,
  streamTelemetryLogs,
  type LogEventDto,
  type LogStreamCursorStateDto,
  type LogStreamDataCompleteness,
  type LogStreamFreshnessDto,
  type LogStreamRetrievalWindowDto,
  type LogStreamTailState,
  type OtelClientOptions,
} from '../services/otelApiService';

export type TelemetryStreamStatus =
  | 'live'
  | 'delayed'
  | 'no_data'
  | 'disconnected'
  | 'paused';

export const DEFAULT_LOG_POLL_INTERVAL_MS = 5000;
export const MAX_IDLE_POLL_INTERVAL_MS = 20000;
export const MAX_FAST_EMPTY_POLLS = 6;
export const BACKLOG_CONTINUATION_DELAY_MS = 150;
export const SCAN_LIMIT_COOLDOWN_MS = 1500;
export const MAX_CLIENT_BACKLOG_CONTINUATIONS = 20;
export const MAX_LOG_BACKOFF_MS = 60000;
export const MAX_VISIBLE_LOG_EVENTS = 500;
export const DEFAULT_LOG_PAGE_SIZE = 50;

export interface AdaptiveLogTailFilters {
  service_id?: string;
  environment_id?: string;
  severity?: string;
  event_type?: string;
  source?: string;
  trace_id?: string;
  request_id?: string;
  correlation_id?: string;
  attr_key?: string;
  attr_value?: string;
  search?: string;
  since?: string;
  until?: string;
}

export interface UseAdaptiveLogTailOptions {
  orgSlug: string;
  filters: AdaptiveLogTailFilters;
  clientOptions: OtelClientOptions;
  enabled?: boolean;
  paused?: boolean;
  pollIntervalMs?: number;
  pageSize?: number;
  maxEvents?: number;
}

export interface UseAdaptiveLogTailResult {
  logs: LogEventDto[];
  streamStatus: TelemetryStreamStatus;
  freshness: LogStreamFreshnessDto | null;
  deliveryNote: string;
  loading: boolean;
  loadingOlder: boolean;
  hasMore: boolean;
  truncated: boolean;
  tailTruncated: boolean;
  tailState: LogStreamTailState | null;
  backlogRemaining: boolean;
  scanBudgetExhausted: boolean;
  backlogContinuations: number;
  cursorExpiredReset: boolean;
  scanLimit: number | null;
  dataCompleteness: LogStreamDataCompleteness | null;
  retrievalWindow: LogStreamRetrievalWindowDto | null;
  cursorState: LogStreamCursorStateDto | null;
  requestId: string | null;
  isStale: boolean;
  emptyTailPolls: number;
  currentPollIntervalMs: number;
  errorStatus: number | null;
  errorMessage: string | null;
  isAuthError: boolean;
  isPaused: boolean;
  isHidden: boolean;
  lastUpdatedAt: string | null;
  retryInSeconds: number | null;
  newEventsDropped: number;
  setPaused: (paused: boolean) => void;
  togglePaused: () => void;
  refresh: () => Promise<void>;
  loadOlder: () => Promise<void>;
}

function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  return (err as { name?: string }).name === 'AbortError';
}

function sortAndDedupeLogs(
  existing: LogEventDto[],
  incoming: LogEventDto[],
  maxEvents: number
): { merged: LogEventDto[]; dropped: number } {
  const byId = new Map<string, LogEventDto>();
  for (const item of existing) {
    byId.set(item.id, item);
  }
  for (const item of incoming) {
    byId.set(item.id, item);
  }
  const ordered = Array.from(byId.values()).sort((a, b) => {
    const occA = Date.parse(a.occurred_at) || 0;
    const occB = Date.parse(b.occurred_at) || 0;
    if (occB !== occA) return occB - occA;
    return b.id.localeCompare(a.id);
  });
  if (ordered.length > maxEvents) {
    return { merged: ordered.slice(0, maxEvents), dropped: ordered.length - maxEvents };
  }
  return { merged: ordered, dropped: 0 };
}

export function useAdaptiveLogTail({
  orgSlug,
  filters,
  clientOptions,
  enabled = true,
  paused: externalPaused,
  pollIntervalMs = DEFAULT_LOG_POLL_INTERVAL_MS,
  pageSize = DEFAULT_LOG_PAGE_SIZE,
  maxEvents = MAX_VISIBLE_LOG_EVENTS,
}: UseAdaptiveLogTailOptions): UseAdaptiveLogTailResult {
  const [internalPaused, setInternalPaused] = useState(false);
  const isPaused = externalPaused ?? internalPaused;

  const [isHidden, setIsHidden] = useState<boolean>(() =>
    typeof document !== 'undefined' ? Boolean(document.hidden) : false
  );
  const [logs, setLogs] = useState<LogEventDto[]>([]);
  const [freshness, setFreshness] = useState<LogStreamFreshnessDto | null>(null);
  const [deliveryNote, setDeliveryNote] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(Boolean(enabled));
  const [loadingOlder, setLoadingOlder] = useState<boolean>(false);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [truncated, setTruncated] = useState<boolean>(false);
  const [tailTruncated, setTailTruncated] = useState<boolean>(false);
  const [tailState, setTailState] = useState<LogStreamTailState | null>(null);
  const [backlogRemaining, setBacklogRemaining] = useState<boolean>(false);
  const [scanBudgetExhausted, setScanBudgetExhausted] = useState<boolean>(false);
  const [backlogContinuations, setBacklogContinuations] = useState<number>(0);
  const [cursorExpiredReset, setCursorExpiredReset] = useState<boolean>(false);
  const [scanLimit, setScanLimit] = useState<number | null>(null);
  const [dataCompleteness, setDataCompleteness] = useState<LogStreamDataCompleteness | null>(null);
  const [retrievalWindow, setRetrievalWindow] = useState<LogStreamRetrievalWindowDto | null>(null);
  const [cursorState, setCursorState] = useState<LogStreamCursorStateDto | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [emptyTailPolls, setEmptyTailPolls] = useState<number>(0);
  const [currentPollIntervalMs, setCurrentPollIntervalMs] = useState<number>(pollIntervalMs);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [retryInSeconds, setRetryInSeconds] = useState<number | null>(null);
  const [droppedCount, setDroppedCount] = useState<number>(0);
  const [pollEpoch, setPollEpoch] = useState<number>(0);

  const nextCursorRef = useRef<string | null>(null);
  const tailCursorRef = useRef<string | null>(null);
  const failureCountRef = useRef<number>(0);
  const emptyTailPollCountRef = useRef<number>(0);
  const backlogContinuationCountRef = useRef<number>(0);
  const tailInFlightRef = useRef<boolean>(false);
  const activeAbortRef = useRef<AbortController | null>(null);
  const loadOlderAbortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const generationRef = useRef<number>(0);
  const stoppedForAuthRef = useRef<boolean>(false);
  const cursorResetCountRef = useRef<number>(0);
  const initialRetryDelayRef = useRef<number | null>(null);

  const filtersKey = useMemo(
    () =>
      JSON.stringify({
        orgSlug,
        service_id: filters.service_id || '',
        environment_id: filters.environment_id || '',
        severity: filters.severity || '',
        event_type: filters.event_type || '',
        source: filters.source || '',
        trace_id: filters.trace_id || '',
        request_id: filters.request_id || '',
        correlation_id: filters.correlation_id || '',
        attr_key: filters.attr_key || '',
        attr_value: filters.attr_value || '',
        search: filters.search || '',
        since: filters.since || '',
        until: filters.until || '',
        bearerToken: clientOptions.bearerToken || '',
        apiBaseUrl: clientOptions.apiBaseUrl || '',
      }),
    [orgSlug, filters, clientOptions.bearerToken, clientOptions.apiBaseUrl]
  );

  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const clientOptionsRef = useRef(clientOptions);
  clientOptionsRef.current = clientOptions;

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const cancelInFlight = useCallback(() => {
    clearTimer();
    tailInFlightRef.current = false;
    if (activeAbortRef.current) {
      activeAbortRef.current.abort();
      activeAbortRef.current = null;
    }
    if (loadOlderAbortRef.current) {
      loadOlderAbortRef.current.abort();
      loadOlderAbortRef.current = null;
    }
  }, [clearTimer]);

  // Listen to browser tab visibility to pause polling while hidden
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onVisibility = () => {
      const hidden = Boolean(document.hidden);
      if (hidden) {
        cancelInFlight();
      }
      setIsHidden(hidden);
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [cancelInFlight]);

  const runInitialHistory = useCallback(
    async ({ resetCursorRecovery }: { resetCursorRecovery: boolean }) => {
      if (!enabled) return;
      cancelInFlight();
      const myGen = ++generationRef.current;
      stoppedForAuthRef.current = false;
      failureCountRef.current = 0;
      emptyTailPollCountRef.current = 0;
      backlogContinuationCountRef.current = 0;
      tailInFlightRef.current = false;
      initialRetryDelayRef.current = null;
      if (resetCursorRecovery) {
        cursorResetCountRef.current = 0;
        setCursorExpiredReset(false);
      }
      nextCursorRef.current = null;
      tailCursorRef.current = null;

      const controller = new AbortController();
      activeAbortRef.current = controller;

      setLoading(true);
      setLoadingOlder(false);
      setTailTruncated(false);
      setTailState(null);
      setBacklogRemaining(false);
      setScanBudgetExhausted(false);
      setBacklogContinuations(0);
      setEmptyTailPolls(0);
      setCurrentPollIntervalMs(pollIntervalMs);
      setErrorStatus(null);
      setErrorMessage(null);
      setRetryInSeconds(null);
      setDroppedCount(0);

      try {
        const resp = await streamTelemetryLogs(
          orgSlug,
          {
            ...filtersRef.current,
            mode: 'history',
            limit: Math.min(pageSize, maxEvents),
          },
          clientOptionsRef.current,
          controller.signal
        );
        if (myGen !== generationRef.current) return;

        const { merged, dropped } = sortAndDedupeLogs([], resp.results, maxEvents);
        setLogs(merged);
        setDroppedCount(dropped);
        setFreshness(resp.freshness);
        setDeliveryNote(resp.delivery_note);
        setHasMore(resp.has_more);
        setTruncated(Boolean(resp.truncated ?? resp.has_more));
        setScanLimit(resp.scan_limit ?? null);
        setDataCompleteness(resp.data_completeness ?? null);
        setRetrievalWindow(resp.retrieval_window ?? null);
        setCursorState(resp.cursor_state ?? null);
        setRequestId(resp.request_id ?? null);
        nextCursorRef.current = resp.next_cursor;
        tailCursorRef.current = resp.tail_cursor;
        setLastUpdatedAt(new Date().toISOString());
      } catch (err) {
        if (myGen !== generationRef.current || isAbortError(err)) return;
        setLogs([]);
        setHasMore(false);
        setTruncated(false);
        if (err instanceof OtelApiError) {
          setErrorStatus(err.status);
          setErrorMessage(err.message);
          if (err.status === 401 || err.status === 403 || err.status === 404) {
            stoppedForAuthRef.current = true;
          } else {
            failureCountRef.current += 1;
            const retryAfterMs =
              err.retryAfterSeconds !== null ? Math.max(1000, err.retryAfterSeconds * 1000) : null;
            const expBackoffMs = Math.min(
              MAX_LOG_BACKOFF_MS,
              pollIntervalMs * 2 ** Math.min(failureCountRef.current, 4)
            );
            const delayMs =
              retryAfterMs !== null ? Math.min(MAX_LOG_BACKOFF_MS, retryAfterMs) : expBackoffMs;
            initialRetryDelayRef.current = delayMs;
            setRetryInSeconds(Math.ceil(delayMs / 1000));
          }
        } else {
          failureCountRef.current += 1;
          const delayMs = Math.min(
            MAX_LOG_BACKOFF_MS,
            pollIntervalMs * 2 ** Math.min(failureCountRef.current, 4)
          );
          initialRetryDelayRef.current = delayMs;
          setErrorStatus(null);
          setErrorMessage(err instanceof Error ? err.message : String(err));
          setRetryInSeconds(Math.ceil(delayMs / 1000));
        }
      } finally {
        if (myGen === generationRef.current) {
          activeAbortRef.current = null;
          setLoading(false);
          setPollEpoch((e) => e + 1);
        }
      }
    },
    [enabled, orgSlug, pageSize, maxEvents, pollIntervalMs, cancelInFlight]
  );

  const fetchInitialHistory = useCallback(async () => {
    await runInitialHistory({ resetCursorRecovery: true });
  }, [runInitialHistory]);

  const loadOlder = useCallback(async () => {
    if (!enabled || !nextCursorRef.current || loadingOlder) return;
    if (loadOlderAbortRef.current) {
      loadOlderAbortRef.current.abort();
    }
    const myGen = generationRef.current;
    const controller = new AbortController();
    loadOlderAbortRef.current = controller;
    setLoadingOlder(true);

    try {
      const resp = await streamTelemetryLogs(
        orgSlug,
        {
          ...filtersRef.current,
          mode: 'history',
          cursor: nextCursorRef.current,
          limit: Math.min(pageSize, maxEvents),
        },
        clientOptionsRef.current,
        controller.signal
      );
      if (myGen !== generationRef.current) return;
      setLogs((prev) => {
        const { merged, dropped } = sortAndDedupeLogs(prev, resp.results, maxEvents);
        if (dropped > 0) setDroppedCount((c) => c + dropped);
        return merged;
      });
      nextCursorRef.current = resp.next_cursor;
      setHasMore(resp.has_more);
      setTruncated(Boolean(resp.truncated ?? resp.has_more));
      if (resp.scan_limit !== undefined) setScanLimit(resp.scan_limit);
      if (resp.data_completeness) setDataCompleteness(resp.data_completeness);
      if (resp.retrieval_window !== undefined) setRetrievalWindow(resp.retrieval_window);
      if (resp.cursor_state !== undefined) setCursorState(resp.cursor_state);
      if (resp.request_id !== undefined) setRequestId(resp.request_id);
      setFreshness(resp.freshness);
      setLastUpdatedAt(new Date().toISOString());
    } catch (err) {
      if (myGen !== generationRef.current || isAbortError(err)) return;
      if (err instanceof OtelApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
        if (err.status === 401 || err.status === 403 || err.status === 404) {
          stoppedForAuthRef.current = true;
        }
      }
    } finally {
      if (loadOlderAbortRef.current === controller) {
        loadOlderAbortRef.current = null;
      }
      if (myGen === generationRef.current) {
        setLoadingOlder(false);
      }
    }
  }, [enabled, orgSlug, pageSize, maxEvents, loadingOlder]);

  // Initial snapshot when enabled or filters/org change
  useEffect(() => {
    if (!enabled) {
      cancelInFlight();
      return;
    }
    void fetchInitialHistory();
    return () => {
      cancelInFlight();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, filtersKey, fetchInitialHistory]);

  // Adaptive live-tail polling loop (~5s interval, backoff + Retry-After, stops when paused/hidden/auth-error)
  useEffect(() => {
    if (!enabled || isPaused || isHidden || loading || stoppedForAuthRef.current) {
      clearTimer();
      return;
    }

    let cancelled = false;
    const myGen = generationRef.current;

    const scheduleNext = (delayMs: number) => {
      if (cancelled || myGen !== generationRef.current || stoppedForAuthRef.current) return;
      clearTimer();
      timerRef.current = setTimeout(() => {
        void runTailPoll();
      }, delayMs);
    };

    const runTailPoll = async () => {
      if (
        cancelled ||
        myGen !== generationRef.current ||
        stoppedForAuthRef.current ||
        tailInFlightRef.current ||
        (typeof document !== 'undefined' && document.hidden)
      ) {
        return;
      }
      const controller = new AbortController();
      activeAbortRef.current = controller;
      tailInFlightRef.current = true;

      try {
        const resp = await streamTelemetryLogs(
          orgSlug,
          {
            ...filtersRef.current,
            mode: tailCursorRef.current ? 'tail' : 'history',
            cursor: tailCursorRef.current || undefined,
            limit: Math.min(pageSize, maxEvents),
          },
          clientOptionsRef.current,
          controller.signal
        );
        if (cancelled || myGen !== generationRef.current) return;

        failureCountRef.current = 0;
        cursorResetCountRef.current = 0;
        setCursorExpiredReset(false);
        setRetryInSeconds(null);
        setErrorStatus(null);
        setErrorMessage(null);
        setFreshness(resp.freshness);
        setDeliveryNote(resp.delivery_note);
        const batchTruncated = Boolean(resp.truncated ?? resp.has_more);
        const isTailResponse = resp.mode === 'tail';
        const isTailTruncated = isTailResponse ? Boolean(resp.tail_truncated ?? batchTruncated) : false;
        const hasBacklog = isTailResponse
          ? Boolean(resp.backlog_remaining ?? isTailTruncated)
          : false;
        const hitScanBudget = isTailResponse
          ? Boolean(resp.scan_budget_exhausted || resp.tail_state === 'scan_limit_reached')
          : false;

        setTruncated(batchTruncated);
        setTailTruncated(isTailTruncated);
        setTailState(isTailResponse ? (resp.tail_state ?? null) : null);
        setBacklogRemaining(hasBacklog);
        setScanBudgetExhausted(hitScanBudget);
        if (resp.scan_limit !== undefined) setScanLimit(resp.scan_limit);
        if (resp.data_completeness) setDataCompleteness(resp.data_completeness);
        if (resp.retrieval_window !== undefined) setRetrievalWindow(resp.retrieval_window);
        if (resp.cursor_state !== undefined) setCursorState(resp.cursor_state);
        if (resp.request_id !== undefined) setRequestId(resp.request_id);
        if (resp.tail_cursor) {
          tailCursorRef.current = resp.tail_cursor;
        }
        if (resp.results.length > 0) {
          emptyTailPollCountRef.current = 0;
          setEmptyTailPolls(0);
          setLogs((prev) => {
            const { merged, dropped } = sortAndDedupeLogs(prev, resp.results, maxEvents);
            if (dropped > 0) setDroppedCount((c) => c + dropped);
            return merged;
          });
        } else if (resp.freshness.status !== 'live' && !hasBacklog) {
          emptyTailPollCountRef.current += 1;
          setEmptyTailPolls(emptyTailPollCountRef.current);
        } else {
          emptyTailPollCountRef.current = 0;
          setEmptyTailPolls(0);
        }

        let nextDelayMs: number;
        if (hasBacklog && resp.tail_cursor) {
          if (hitScanBudget) {
            backlogContinuationCountRef.current = 0;
            setBacklogContinuations(0);
            nextDelayMs = Math.min(SCAN_LIMIT_COOLDOWN_MS, pollIntervalMs);
          } else if (backlogContinuationCountRef.current < MAX_CLIENT_BACKLOG_CONTINUATIONS) {
            backlogContinuationCountRef.current += 1;
            setBacklogContinuations(backlogContinuationCountRef.current);
            nextDelayMs = BACKLOG_CONTINUATION_DELAY_MS;
          } else {
            // Safety cap reached: yield back to normal poll interval to prevent runaway loops.
            nextDelayMs = pollIntervalMs;
          }
        } else {
          backlogContinuationCountRef.current = 0;
          setBacklogContinuations(0);
          // Gentle adaptive slowdown only after sustained empty delayed/no_data polls.
          const idleStep = Math.max(0, emptyTailPollCountRef.current - MAX_FAST_EMPTY_POLLS);
          nextDelayMs =
            idleStep > 0 && resp.freshness.status !== 'live'
              ? Math.min(MAX_IDLE_POLL_INTERVAL_MS, pollIntervalMs * 2 ** Math.min(idleStep, 2))
              : pollIntervalMs;
        }
        setCurrentPollIntervalMs(nextDelayMs);
        setLastUpdatedAt(new Date().toISOString());
        scheduleNext(nextDelayMs);
      } catch (err) {
        if (cancelled || myGen !== generationRef.current || isAbortError(err)) return;

        if (err instanceof OtelApiError) {
          // Stop immediately on auth/tenant denial (no retry storm)
          if (err.status === 401 || err.status === 403 || err.status === 404) {
            stoppedForAuthRef.current = true;
            setErrorStatus(err.status);
            setErrorMessage(err.message);
            return;
          }
          // If cursor expired on backend, reset cleanly at most once per healthy cycle
          if (err.status === 400 && /cursor/i.test(err.message) && cursorResetCountRef.current < 1) {
            cursorResetCountRef.current += 1;
            setCursorExpiredReset(true);
            tailCursorRef.current = null;
            void runInitialHistory({ resetCursorRecovery: false });
            return;
          }

          failureCountRef.current += 1;
          const retryAfterMs =
            err.retryAfterSeconds !== null ? Math.max(1000, err.retryAfterSeconds * 1000) : null;
          const expBackoffMs = Math.min(
            MAX_LOG_BACKOFF_MS,
            pollIntervalMs * 2 ** Math.min(failureCountRef.current, 4)
          );
          const delayMs = retryAfterMs !== null ? Math.min(MAX_LOG_BACKOFF_MS, retryAfterMs) : expBackoffMs;
          setErrorStatus(err.status);
          setErrorMessage(err.message);
          setRetryInSeconds(Math.ceil(delayMs / 1000));
          scheduleNext(delayMs);
          return;
        }

        failureCountRef.current += 1;
        const delayMs = Math.min(
          MAX_LOG_BACKOFF_MS,
          pollIntervalMs * 2 ** Math.min(failureCountRef.current, 4)
        );
        setErrorStatus(null);
        setErrorMessage(err instanceof Error ? err.message : String(err));
        setRetryInSeconds(Math.ceil(delayMs / 1000));
        scheduleNext(delayMs);
      } finally {
        if (activeAbortRef.current === controller) {
          activeAbortRef.current = null;
          tailInFlightRef.current = false;
        }
      }
    };

    const initialDelay = initialRetryDelayRef.current ?? pollIntervalMs;
    initialRetryDelayRef.current = null;
    scheduleNext(initialDelay);

    return () => {
      cancelled = true;
      tailInFlightRef.current = false;
      clearTimer();
      if (activeAbortRef.current) {
        activeAbortRef.current.abort();
        activeAbortRef.current = null;
      }
    };
  }, [
    enabled,
    isPaused,
    isHidden,
    loading,
    pollEpoch,
    orgSlug,
    pollIntervalMs,
    pageSize,
    maxEvents,
    clearTimer,
    runInitialHistory,
  ]);

  const isAuthError = errorStatus === 401 || errorStatus === 403;

  const streamStatus: TelemetryStreamStatus = useMemo(() => {
    if (isPaused) return 'paused';
    if (errorMessage !== null && !isAuthError) return 'disconnected';
    if (freshness?.status === 'live') return 'live';
    if (freshness?.status === 'delayed') return 'delayed';
    return 'no_data';
  }, [isPaused, errorMessage, isAuthError, freshness]);

  const setPaused = useCallback((next: boolean) => {
    setInternalPaused(next);
  }, []);

  const togglePaused = useCallback(() => {
    setInternalPaused((prev) => !prev);
  }, []);

  const isStale =
    (errorMessage !== null && !isAuthError && logs.length > 0) ||
    freshness?.status === 'delayed';

  return {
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
    backlogContinuations,
    cursorExpiredReset,
    scanLimit,
    dataCompleteness,
    retrievalWindow,
    cursorState,
    requestId,
    isStale,
    emptyTailPolls,
    currentPollIntervalMs,
    errorStatus,
    errorMessage,
    isAuthError,
    isPaused,
    isHidden,
    lastUpdatedAt,
    retryInSeconds,
    newEventsDropped: droppedCount,
    setPaused,
    togglePaused,
    refresh: fetchInitialHistory,
    loadOlder,
  };
}
