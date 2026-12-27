// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { STORAGE_KEYS } from '../services/storageService';
import { LiveOrgLogsPanel } from '../components/operations/LiveOrgLogsPanel';
import {
  BACKLOG_CONTINUATION_DELAY_MS,
  DEFAULT_LOG_POLL_INTERVAL_MS,
  MAX_CLIENT_BACKLOG_CONTINUATIONS,
  MAX_FAST_EMPTY_POLLS,
  MAX_VISIBLE_LOG_EVENTS,
  SCAN_LIMIT_COOLDOWN_MS,
  useAdaptiveLogTail,
} from '../hooks/useAdaptiveLogTail';
import { parseRetryAfterSeconds, type LogEventDto } from '../services/otelApiService';

function makeJsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

function makeLogEvent(id: string, overrides: Partial<LogEventDto> = {}): LogEventDto {
  return {
    id,
    organization: 'org-1',
    service: 'svc-1',
    service_slug: 'payments-api',
    environment: 'env-1',
    environment_slug: 'staging',
    integration: null,
    monitoring_module: 'software',
    source: 'generic_webhook',
    source_event_id: `src-${id}`,
    event_type: 'app.log',
    severity: 'info',
    message: `Event message ${id}`,
    occurred_at: '2026-12-19T10:00:00Z',
    received_at: '2026-12-19T10:00:01Z',
    attributes: {},
    fingerprint: 'a'.repeat(64),
    created_at: '2026-12-19T10:00:01Z',
    ...overrides,
  };
}

function makeStreamBody(
  mode: 'history' | 'tail',
  results: LogEventDto[],
  overrides: Record<string, unknown> = {}
) {
  const newest = results[0] ?? null;
  return {
    mode,
    results,
    next_cursor: null,
    tail_cursor: newest ? `tail-${newest.id}` : null,
    has_more: false,
    overlap_seconds: mode === 'tail' ? 5 : 0,
    delivery_semantics: 'best_effort_insertion_overlap',
    delivery_note: 'Best-effort overlap polling.',
    freshness: {
      status: newest ? 'live' : 'no_data',
      server_time: '2026-12-19T10:00:05Z',
      newest_occurred_at: newest ? newest.occurred_at : null,
      newest_created_at: newest ? newest.created_at : null,
      ingestion_lag_seconds: newest ? 4 : null,
    },
    ...overrides,
  };
}

function HookHarness({
  enabled = true,
  paused,
  maxEvents = MAX_VISIBLE_LOG_EVENTS,
}: {
  enabled?: boolean;
  paused?: boolean;
  maxEvents?: number;
}) {
  const state = useAdaptiveLogTail({
    orgSlug: 'acme',
    filters: {},
    clientOptions: {},
    enabled,
    paused,
    maxEvents,
  });
  return (
    <div>
      <span data-testid="status">{state.streamStatus}</span>
      <span data-testid="count">{state.logs.length}</span>
      <span data-testid="dropped">{state.newEventsDropped}</span>
      <span data-testid="retry">{state.retryInSeconds ?? ''}</span>
      <span data-testid="has-more">{String(state.hasMore)}</span>
      <span data-testid="truncated">{String(state.truncated)}</span>
      <span data-testid="tail-truncated">{String(state.tailTruncated)}</span>
      <span data-testid="tail-state">{state.tailState ?? ''}</span>
      <span data-testid="backlog-remaining">{String(state.backlogRemaining)}</span>
      <span data-testid="scan-budget">{String(state.scanBudgetExhausted)}</span>
      <span data-testid="backlog-cont">{state.backlogContinuations}</span>
      <span data-testid="scan-limit">{state.scanLimit ?? ''}</span>
      <span data-testid="completeness">{state.dataCompleteness ?? ''}</span>
      <span data-testid="request-id">{state.requestId ?? ''}</span>
      <span data-testid="empty-polls">{state.emptyTailPolls}</span>
      <span data-testid="poll-interval">{state.currentPollIntervalMs}</span>
      <span data-testid="is-stale">{String(state.isStale)}</span>
      <button type="button" onClick={state.togglePaused}>
        toggle
      </button>
      <button type="button" onClick={() => void state.loadOlder()}>
        older
      </button>
      <div data-testid="ids">{state.logs.map((l) => l.id).join(',')}</div>
    </div>
  );
}

describe('L0 Live Logs Foundation', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('parses Retry-After header delta-seconds and caps cleanly', () => {
    expect(parseRetryAfterSeconds('12')).toBe(12);
    expect(parseRetryAfterSeconds('999')).toBe(300);
    expect(parseRetryAfterSeconds('')).toBeNull();
    expect(parseRetryAfterSeconds('invalid')).toBeNull();
  });

  it('does not fetch or poll when enabled=false', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async () => makeJsonResponse(makeStreamBody('history', [])));
    vi.stubGlobal('fetch', fetchMock);

    render(<HookHarness enabled={false} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 3);
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('polls every ~5s, deduplicates by ID, and stops when paused or tab is hidden', async () => {
    vi.useFakeTimers();
    const calls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.includes('mode=history')) {
        return makeJsonResponse(
          makeStreamBody('history', [makeLogEvent('e1', { occurred_at: '2026-12-19T10:00:01Z' })])
        );
      }
      return makeJsonResponse(
        makeStreamBody('tail', [
          makeLogEvent('e1', { occurred_at: '2026-12-19T10:00:01Z' }),
          makeLogEvent('e2', { occurred_at: '2026-12-19T10:00:04Z' }),
        ])
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('status').textContent).toBe('live');
    expect(screen.getByTestId('ids').textContent).toBe('e1');
    expect(calls.length).toBe(1);

    // Advance one 5s polling interval -> e1 deduplicated, e2 prepended
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(calls.length).toBe(2);
    expect(calls[1]).toContain('mode=tail');
    expect(screen.getByTestId('ids').textContent).toBe('e2,e1');

    // Pause stops polling
    fireEvent.click(screen.getByRole('button', { name: 'toggle' }));
    expect(screen.getByTestId('status').textContent).toBe('paused');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 3);
    });
    expect(calls.length).toBe(2);

    // Resume + hide tab -> still stops polling
    fireEvent.click(screen.getByRole('button', { name: 'toggle' }));
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 3);
    });
    expect(calls.length).toBe(2);
  });

  it('respects Retry-After on HTTP 429 and enters disconnected state, stopping on 403', async () => {
    vi.useFakeTimers();
    let step = 0;
    const fetchMock = vi.fn(async () => {
      step += 1;
      if (step === 1) {
        return makeJsonResponse(makeStreamBody('history', [makeLogEvent('e1')]));
      }
      if (step === 2) {
        return makeJsonResponse({ detail: 'Throttled' }, 429, { 'Retry-After': '12' });
      }
      return makeJsonResponse({ detail: 'Forbidden' }, 403);
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('status').textContent).toBe('live');

    // First tail poll hits 429 with Retry-After: 12
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByTestId('status').textContent).toBe('disconnected');
    expect(screen.getByTestId('retry').textContent).toBe('12');

    // Should NOT retry before 12s elapse
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);

    // After 12s elapse, hits 403 and permanently stops polling
    await act(async () => {
      await vi.advanceTimersByTimeAsync(7000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 4);
    });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('caps visible events at maxEvents (500 default) by trimming oldest entries', async () => {
    vi.useFakeTimers();
    const initialBatch = Array.from({ length: 499 }, (_, i) =>
      makeLogEvent(`old-${String(i).padStart(4, '0')}`, {
        occurred_at: new Date(Date.UTC(2026, 11, 19, 9, 0, i)).toISOString(),
      })
    );
    const tailBatch = [
      makeLogEvent('new-1', { occurred_at: '2026-12-19T10:00:10Z' }),
      makeLogEvent('new-2', { occurred_at: '2026-12-19T10:00:11Z' }),
      makeLogEvent('new-3', { occurred_at: '2026-12-19T10:00:12Z' }),
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).includes('mode=history')) {
          return makeJsonResponse(makeStreamBody('history', initialBatch));
        }
        return makeJsonResponse(makeStreamBody('tail', tailBatch));
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('count').textContent).toBe('499');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByTestId('count').textContent).toBe(String(MAX_VISIBLE_LOG_EVENTS));
    expect(screen.getByTestId('dropped').textContent).toBe('2');
  });

  it('renders LiveOrgLogsPanel with TelemetryStreamStatusBar, env/request_id filters, and Load Older pagination', async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requestedUrls.push(url);
        if (url.includes('/services/svc-1/environments/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'env-prod',
                organization: 'org-1',
                service: 'svc-1',
                name: 'Production',
                slug: 'production',
                environment_type: 'production',
                is_restricted: true,
                lifecycle_status: 'active',
              },
            ],
          });
        }
        if (url.includes('/services/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'svc-1',
                organization: 'org-1',
                name: 'Payments API',
                slug: 'payments-api',
                service_type: 'application',
                criticality: 'tier_1_critical',
                lifecycle_status: 'active',
              },
            ],
          });
        }
        if (url.includes('/observability/logs/intelligence/')) {
          return makeJsonResponse({ detail: 'skip' }, 404);
        }
        if (url.includes('/telemetry/logs/stream/')) {
          if (url.includes('cursor=hist-page-2')) {
            return makeJsonResponse(
              makeStreamBody(
                'history',
                [
                  makeLogEvent('older-1', {
                    occurred_at: '2026-12-19T09:50:00Z',
                    message: 'Older historical entry',
                  }),
                ],
                { has_more: false, next_cursor: null }
              )
            );
          }
          return makeJsonResponse(
            makeStreamBody(
              'history',
              [
                makeLogEvent('latest-1', {
                  occurred_at: '2026-12-19T10:00:00Z',
                  message: 'Latest live entry',
                  attributes: { request_id: 'req-42' },
                }),
              ],
              { has_more: true, next_cursor: 'hist-page-2' }
            )
          );
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter>
              <LiveOrgLogsPanel orgSlug="acme-prod" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Latest live entry')).toBeTruthy();
      expect(screen.getByRole('status')).toBeTruthy();
      expect(screen.getByText(/^Live$/i)).toBeTruthy();
      expect(screen.getByRole('button', { name: /Load Older/i })).toBeTruthy();
    });

    // Click Load Older -> fetches next_cursor and keeps both rows
    fireEvent.click(screen.getByRole('button', { name: /Load Older/i }));
    await waitFor(() => {
      expect(screen.getByText('Older historical entry')).toBeTruthy();
      expect(screen.getByText('Latest live entry')).toBeTruthy();
    });

    // Select service -> loads environments -> select restricted Production + request_id filter
    fireEvent.change(screen.getByLabelText(/Filter logs by service/i), {
      target: { value: 'svc-1' },
    });
    await waitFor(() => {
      expect(screen.getByRole('option', { name: /Production \(Restricted\)/i })).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText(/Filter logs by environment/i), {
      target: { value: 'env-prod' },
    });
    fireEvent.change(screen.getByLabelText(/Filter by request_id/i), {
      target: { value: 'req-42' },
    });

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (u) =>
            u.includes('/telemetry/logs/stream/') &&
            u.includes('environment_id=env-prod') &&
            u.includes('request_id=req-42')
        )
      ).toBe(true);
    });
  });

  it('respects Retry-After on initial history 429 before starting tail polls', async () => {
    vi.useFakeTimers();
    let callCount = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        callCount += 1;
        if (callCount === 1) {
          return makeJsonResponse({ detail: 'Rate limited' }, 429, { 'Retry-After': '15' });
        }
        return makeJsonResponse(makeStreamBody('history', [makeLogEvent('recovered-1')]));
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(callCount).toBe(1);
    expect(screen.getByTestId('status').textContent).toBe('disconnected');
    expect(screen.getByTestId('retry').textContent).toBe('15');

    // Must not retry before 15s elapse
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(callCount).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(callCount).toBe(2);
    expect(screen.getByTestId('status').textContent).toBe('live');
  });

  it('caps automatic cursor_expired recovery resets to avoid infinite loops', async () => {
    vi.useFakeTimers();
    let historyCalls = 0;
    let tailCalls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          historyCalls += 1;
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent(`h-${historyCalls}`)], {
              tail_cursor: `tail-${historyCalls}`,
            })
          );
        }
        tailCalls += 1;
        return makeJsonResponse({ detail: 'Tail cursor has expired.' }, 400);
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(historyCalls).toBe(1);

    // First tail 400 triggers 1 automatic history reset; second tail 400 backs off instead of looping
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(historyCalls).toBe(2);
    expect(tailCalls).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(historyCalls).toBe(2);
    expect(tailCalls).toBe(2);
    expect(screen.getByTestId('status').textContent).toBe('disconnected');
  });

  it('aborts in-flight loadOlder request on unmount', async () => {
    let capturedSignal: AbortSignal | undefined;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes('cursor=page-2')) {
          capturedSignal = init?.signal ?? undefined;
          return new Promise<Response>(() => {
            // keep pending until aborted
          });
        }
        return makeJsonResponse(
          makeStreamBody('history', [makeLogEvent('p1')], {
            has_more: true,
            next_cursor: 'page-2',
          })
        );
      })
    );

    const { unmount } = render(<HookHarness />);
    await waitFor(() => {
      expect(screen.getByTestId('ids').textContent).toBe('p1');
    });

    fireEvent.click(screen.getByRole('button', { name: 'older' }));
    await waitFor(() => {
      expect(capturedSignal).toBeDefined();
      expect(capturedSignal?.aborted).toBe(false);
    });

    unmount();
    expect(capturedSignal?.aborted).toBe(true);
  });

  it('exposes X-Correlation-ID request_id and tailTruncated separately from history hasMore', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('mode=history')) {
        return makeJsonResponse(
          makeStreamBody('history', [makeLogEvent('h1')], {
            has_more: false,
            truncated: false,
            scan_limit: 50,
            data_completeness: 'best_effort_complete',
            retrieval_window: {
              mode: 'history',
              since: null,
              until: null,
              overlap_seconds: 0,
              max_lookback_minutes: 60,
              cursor_max_age_seconds: 3600,
            },
          }),
          200,
          { 'X-Correlation-ID': 'corr-header-abc123' }
        );
      }
      return makeJsonResponse(
        makeStreamBody('tail', [makeLogEvent('t1', { occurred_at: '2026-12-19T10:00:05Z' })], {
          has_more: true,
          truncated: true,
          scan_limit: 50,
          data_completeness: 'partial',
          request_id: 'req-body-xyz789',
          retrieval_window: {
            mode: 'tail',
            since: '2026-12-19T10:00:00Z',
            until: null,
            overlap_seconds: 5,
            max_lookback_minutes: 60,
            cursor_max_age_seconds: 3600,
          },
        })
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('request-id').textContent).toBe('corr-header-abc123');
    expect(screen.getByTestId('has-more').textContent).toBe('false');
    expect(screen.getByTestId('tail-truncated').textContent).toBe('false');
    expect(screen.getByTestId('completeness').textContent).toBe('best_effort_complete');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByTestId('request-id').textContent).toBe('req-body-xyz789');
    expect(screen.getByTestId('truncated').textContent).toBe('true');
    expect(screen.getByTestId('tail-truncated').textContent).toBe('true');
    expect(screen.getByTestId('has-more').textContent).toBe('false');
    expect(screen.getByTestId('scan-limit').textContent).toBe('50');
    expect(screen.getByTestId('completeness').textContent).toBe('partial');
  });

  it('keeps cached events and renders inline stale error banner with Retry now on transient 500', async () => {
    vi.useFakeTimers();
    let streamCalls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) {
          return makeJsonResponse({ results: [] });
        }
        if (url.includes('/observability/logs/intelligence/')) {
          return makeJsonResponse({ detail: 'skip' }, 404);
        }
        if (url.includes('/telemetry/logs/stream/')) {
          streamCalls += 1;
          if (streamCalls === 1) {
            return makeJsonResponse(
              makeStreamBody('history', [makeLogEvent('cached-1', { message: 'Cached event survives 500' })], {
                has_more: false,
                truncated: true,
                scan_limit: 50,
                data_completeness: 'partial',
                request_id: 'req-inline-01',
                retrieval_window: {
                  mode: 'history',
                  since: null,
                  until: null,
                  overlap_seconds: 5,
                  max_lookback_minutes: 60,
                  cursor_max_age_seconds: 3600,
                },
              })
            );
          }
          if (streamCalls === 2) {
            return makeJsonResponse({ detail: 'Upstream database timeout' }, 500);
          }
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('cached-1', { message: 'Cached event survives 500' })])
          );
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter>
              <LiveOrgLogsPanel orgSlug="acme-prod" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText('Cached event survives 500')).toBeTruthy();
    expect(screen.getByText(/req:req-inline-0/)).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByText('Cached event survives 500')).toBeTruthy();
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('Upstream database timeout');
    expect(screen.getByRole('button', { name: /Retry now/i })).toBeTruthy();
    expect(screen.getByText(/stale cached view/i)).toBeTruthy();
  });

  it('backs off empty delayed/no_data tail polling after MAX_FAST_EMPTY_POLLS and resets on new data', async () => {
    vi.useFakeTimers();
    let tailCalls = 0;
    let emitNewEvent = false;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [], {
              tail_cursor: 'tail-empty-0',
              freshness: {
                status: 'no_data',
                server_time: '2026-12-19T10:00:05Z',
                newest_occurred_at: null,
                newest_created_at: null,
                ingestion_lag_seconds: null,
              },
            })
          );
        }
        tailCalls += 1;
        if (emitNewEvent) {
          return makeJsonResponse(
            makeStreamBody('tail', [makeLogEvent('arrived-1', { occurred_at: '2026-12-19T10:01:00Z' })])
          );
        }
        return makeJsonResponse(
          makeStreamBody('tail', [], {
            tail_cursor: 'tail-empty-0',
            freshness: {
              status: 'no_data',
              server_time: '2026-12-19T10:00:10Z',
              newest_occurred_at: null,
              newest_created_at: null,
              ingestion_lag_seconds: null,
            },
          })
        );
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(DEFAULT_LOG_POLL_INTERVAL_MS));

    // Complete MAX_FAST_EMPTY_POLLS + 1 empty tail polls at 5s cadence -> backs off to 10s
    for (let i = 0; i < MAX_FAST_EMPTY_POLLS + 1; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
      });
    }
    expect(tailCalls).toBe(MAX_FAST_EMPTY_POLLS + 1);
    expect(screen.getByTestId('empty-polls').textContent).toBe(String(MAX_FAST_EMPTY_POLLS + 1));
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(DEFAULT_LOG_POLL_INTERVAL_MS * 2));

    // Next empty poll must wait 10s (not 5s)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(tailCalls).toBe(MAX_FAST_EMPTY_POLLS + 1);

    // Emit new event when 10s interval completes -> snaps back to 5s
    emitNewEvent = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(tailCalls).toBe(MAX_FAST_EMPTY_POLLS + 2);
    expect(screen.getByTestId('empty-polls').textContent).toBe('0');
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(DEFAULT_LOG_POLL_INTERVAL_MS));
  });

  it('triggers exactly one history fetch on manual Refresh with finite time range and resets filters with Clear Filters', async () => {
    const historyUrls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) {
          return makeJsonResponse({ results: [] });
        }
        if (url.includes('/observability/logs/intelligence/')) {
          return makeJsonResponse({ detail: 'skip' }, 404);
        }
        if (url.includes('/telemetry/logs/stream/')) {
          if (url.includes('mode=history')) {
            historyUrls.push(url);
          }
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('r1', { message: 'Initial row' })])
          );
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter>
              <LiveOrgLogsPanel orgSlug="acme-prod" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Initial row')).toBeTruthy();
      expect(historyUrls.length).toBe(1);
    });

    // Switch to finite 24h window -> 1 more history fetch
    fireEvent.change(screen.getByLabelText(/Filter logs by time range/i), {
      target: { value: '24h' },
    });
    await waitFor(() => {
      expect(historyUrls.length).toBe(2);
    });

    // Wait a tick and click manual Refresh -> must trigger exactly 1 history fetch (no double-fetch)
    const beforeRefresh = historyUrls.length;
    await new Promise((resolve) => setTimeout(resolve, 10));
    fireEvent.click(screen.getByRole('button', { name: /Refresh logs now/i }));
    await waitFor(() => {
      expect(historyUrls.length).toBe(beforeRefresh + 1);
    });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(historyUrls.length).toBe(beforeRefresh + 1);

    // Apply severity + request_id filters -> Clear Filters button appears and clears both
    fireEvent.change(screen.getByLabelText(/Filter logs by severity/i), {
      target: { value: 'error' },
    });
    fireEvent.change(screen.getByLabelText(/Filter by request_id/i), {
      target: { value: 'req-99' },
    });
    const clearBtn = screen.getByRole('button', { name: /Clear Filters/i });
    fireEvent.click(clearBtn);

    expect((screen.getByLabelText(/Filter logs by severity/i) as HTMLSelectElement).value).toBe('');
    expect((screen.getByLabelText(/Filter by request_id/i) as HTMLInputElement).value).toBe('');
    expect(screen.queryByRole('button', { name: /Clear Filters/i })).toBeNull();
  });

  it('continues draining backlog on bounded schedule without overlap and returns to normal polling when drained', async () => {
    vi.useFakeTimers();
    let tailStep = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('mode=history')) {
        return makeJsonResponse(
          makeStreamBody('history', [makeLogEvent('h0', { occurred_at: '2026-12-19T10:00:00Z' })], {
            tail_cursor: 'tail-v2-start',
          })
        );
      }
      tailStep += 1;
      if (tailStep === 1) {
        return makeJsonResponse(
          makeStreamBody(
            'tail',
            [
              makeLogEvent('b1', { occurred_at: '2026-12-19T10:00:01Z' }),
              makeLogEvent('b2', { occurred_at: '2026-12-19T10:00:02Z' }),
            ],
            {
              tail_cursor: 'tail-v2-p1',
              has_more: true,
              truncated: true,
              tail_truncated: true,
              backlog_remaining: true,
              tail_state: 'backlog_detected',
              data_completeness: 'partial',
            }
          )
        );
      }
      if (tailStep === 2) {
        return makeJsonResponse(
          makeStreamBody(
            'tail',
            [
              makeLogEvent('b2', { occurred_at: '2026-12-19T10:00:02Z' }),
              makeLogEvent('b3', { occurred_at: '2026-12-19T10:00:03Z' }),
            ],
            {
              tail_cursor: 'tail-v2-p2',
              has_more: false,
              truncated: false,
              tail_truncated: false,
              backlog_remaining: false,
              tail_state: 'backlog_drained',
              data_completeness: 'best_effort_complete',
            }
          )
        );
      }
      return makeJsonResponse(
        makeStreamBody('tail', [], {
          tail_cursor: 'tail-v2-p2',
          tail_state: 'late_arrival_recovery',
          backlog_remaining: false,
        })
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('ids').textContent).toBe('h0');

    // First scheduled tail poll triggers backlog_detected -> fast continuation (150ms, not 5000ms)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(tailStep).toBe(1);
    expect(screen.getByTestId('tail-state').textContent).toBe('backlog_detected');
    expect(screen.getByTestId('backlog-remaining').textContent).toBe('true');
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(BACKLOG_CONTINUATION_DELAY_MS));

    // After 150ms continuation drains remaining events with deduplication (b2 appears once)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS + 30);
    });
    expect(tailStep).toBe(2);
    expect(screen.getByTestId('tail-state').textContent).toBe('backlog_drained');
    expect(screen.getByTestId('backlog-remaining').textContent).toBe('false');
    expect(screen.getByTestId('backlog-cont').textContent).toBe('0');
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(DEFAULT_LOG_POLL_INTERVAL_MS));
    expect(screen.getByTestId('ids').textContent).toBe('b3,b2,b1,h0');

    // Must wait full 5s interval before next steady/late_arrival_recovery poll
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS * 3);
    });
    expect(tailStep).toBe(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS);
    });
    expect(tailStep).toBe(3);
    expect(screen.getByTestId('tail-state').textContent).toBe('late_arrival_recovery');
  });

  it('yields on scan_limit_reached cooldown and displays bilingual scan-budget indicator', async () => {
    vi.useFakeTimers();
    let tailCalls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) return makeJsonResponse({ results: [] });
        if (url.includes('/observability/logs/intelligence/')) return makeJsonResponse({ detail: 'skip' }, 404);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('seed-1', { message: 'Seed log entry' })], {
              tail_cursor: 'tail-v2-seed',
            })
          );
        }
        tailCalls += 1;
        return makeJsonResponse(
          makeStreamBody('tail', [makeLogEvent(`s-${tailCalls}`, { message: `Burst ${tailCalls}` })], {
            tail_cursor: `tail-v2-s-${tailCalls}`,
            has_more: true,
            truncated: true,
            tail_truncated: true,
            backlog_remaining: true,
            scan_budget_exhausted: true,
            tail_state: 'scan_limit_reached',
            data_completeness: 'partial',
          })
        );
      })
    );

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter>
              <LiveOrgLogsPanel orgSlug="acme-prod" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(tailCalls).toBe(1);
    expect(screen.getByText(/Scan budget reached — resuming/i)).toBeTruthy();

    // Must respect SCAN_LIMIT_COOLDOWN_MS (not tight 150ms loop)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS + 50);
    });
    expect(tailCalls).toBe(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SCAN_LIMIT_COOLDOWN_MS);
    });
    expect(tailCalls).toBe(2);
  });

  it('caps client backlog continuations at MAX_CLIENT_BACKLOG_CONTINUATIONS to prevent runaway loops', async () => {
    vi.useFakeTimers();
    let tailCalls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('c0')], { tail_cursor: 'tail-c0' })
          );
        }
        tailCalls += 1;
        return makeJsonResponse(
          makeStreamBody('tail', [makeLogEvent(`c-${tailCalls}`)], {
            tail_cursor: `tail-c-${tailCalls}`,
            has_more: true,
            truncated: true,
            tail_truncated: true,
            backlog_remaining: true,
            tail_state: 'backlog_paging',
          })
        );
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    for (let i = 0; i < MAX_CLIENT_BACKLOG_CONTINUATIONS; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS + 20);
      });
    }
    const callsAtCap = tailCalls;
    expect(callsAtCap).toBe(MAX_CLIENT_BACKLOG_CONTINUATIONS + 1);
    expect(screen.getByTestId('poll-interval').textContent).toBe(String(DEFAULT_LOG_POLL_INTERVAL_MS));

    // Must not fire another fast continuation right away
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS * 3);
    });
    expect(tailCalls).toBe(callsAtCap);
  });

  it('aborts in-flight backlog tail continuation on unmount cleanly', async () => {
    vi.useFakeTimers();
    let capturedSignal: AbortSignal | undefined;
    let tailCalls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('u0')], { tail_cursor: 'tail-u0' })
          );
        }
        tailCalls += 1;
        if (tailCalls === 1) {
          return makeJsonResponse(
            makeStreamBody('tail', [makeLogEvent('u1')], {
              tail_cursor: 'tail-u1',
              has_more: true,
              truncated: true,
              tail_truncated: true,
              backlog_remaining: true,
              tail_state: 'backlog_detected',
            })
          );
        }
        capturedSignal = init?.signal ?? undefined;
        return new Promise<Response>(() => {
          // pending until aborted on unmount
        });
      })
    );

    const { unmount } = render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS + 30);
    });
    expect(capturedSignal).toBeDefined();
    expect(capturedSignal?.aborted).toBe(false);

    unmount();
    expect(capturedSignal?.aborted).toBe(true);
  });

  it('prevents overlapping tail requests while a poll is still pending', async () => {
    vi.useFakeTimers();
    let tailCalls = 0;
    let resolveTail!: (resp: Response) => void;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('ov0')], { tail_cursor: 'tail-ov0' })
          );
        }
        tailCalls += 1;
        return new Promise<Response>((resolve) => {
          resolveTail = resolve;
        });
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    // Trigger first tail poll and leave it pending
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(tailCalls).toBe(1);

    // Advance multiple intervals while first tail request is unresolved -> MUST NOT overlap
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 3);
    });
    expect(tailCalls).toBe(1);

    // Resolving finishes cleanly and schedules next poll normally
    await act(async () => {
      resolveTail(
        makeJsonResponse(makeStreamBody('tail', [makeLogEvent('ov1')], { tail_cursor: 'tail-ov1' }))
      );
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('ids').textContent).toContain('ov1');
  });

  it('resets tail cursor on filter change and ignores late stale tail responses', async () => {
    vi.useFakeTimers();
    const requestUrls: string[] = [];
    let resolveOldTail!: (resp: Response) => void;

    const FilterHarness = () => {
      const [sev, setSev] = React.useState('');
      const state = useAdaptiveLogTail({
        orgSlug: 'acme',
        filters: sev ? { severity: sev } : {},
        clientOptions: {},
      });
      return (
        <div>
          <button type="button" onClick={() => setSev('error')}>
            filter-error
          </button>
          <div data-testid="f-ids">{state.logs.map((l) => l.id).join(',')}</div>
        </div>
      );
    };

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requestUrls.push(url);
        if (url.includes('mode=history') && !url.includes('severity=error')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('all-1')], { tail_cursor: 'tail-all-1' })
          );
        }
        if (url.includes('mode=tail') && url.includes('cursor=tail-all-1')) {
          return new Promise<Response>((resolve) => {
            resolveOldTail = resolve;
          });
        }
        if (url.includes('mode=history') && url.includes('severity=error')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('err-1', { severity: 'error' })], {
              tail_cursor: 'tail-err-1',
            })
          );
        }
        return makeJsonResponse(makeStreamBody('tail', []));
      })
    );

    render(<FilterHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('f-ids').textContent).toBe('all-1');

    // Start in-flight tail poll for unfiltered scope
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(resolveOldTail).toBeDefined();

    // Change filter -> must start fresh mode=history WITHOUT old cursor
    fireEvent.click(screen.getByRole('button', { name: 'filter-error' }));
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(
      requestUrls.some(
        (u) => u.includes('severity=error') && u.includes('mode=history') && !u.includes('cursor=')
      )
    ).toBe(true);
    expect(screen.getByTestId('f-ids').textContent).toBe('err-1');

    // Late resolution of stale unfiltered tail request MUST NOT overwrite filtered results
    await act(async () => {
      resolveOldTail(
        makeJsonResponse(makeStreamBody('tail', [makeLogEvent('stale-all-row')]))
      );
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByTestId('f-ids').textContent).toBe('err-1');
  });

  it('preserves cached events and backlog cursor across transient 500 during backlog recovery', async () => {
    vi.useFakeTimers();
    let tailCalls = 0;
    const seenCursors: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('mode=history')) {
          return makeJsonResponse(
            makeStreamBody('history', [makeLogEvent('bp-0')], { tail_cursor: 'tail-bp-0' })
          );
        }
        tailCalls += 1;
        const match = url.match(/cursor=([^&]+)/);
        if (match) seenCursors.push(decodeURIComponent(match[1]));
        if (tailCalls === 1) {
          return makeJsonResponse(
            makeStreamBody('tail', [makeLogEvent('bp-1')], {
              tail_cursor: 'tail-bp-1',
              has_more: true,
              truncated: true,
              tail_truncated: true,
              backlog_remaining: true,
              tail_state: 'backlog_detected',
            })
          );
        }
        if (tailCalls === 2) {
          return makeJsonResponse({ detail: 'Temporary 500 during drain' }, 500);
        }
        return makeJsonResponse(
          makeStreamBody('tail', [makeLogEvent('bp-2')], {
            tail_cursor: 'tail-bp-2',
            has_more: false,
            truncated: false,
            tail_truncated: false,
            backlog_remaining: false,
            tail_state: 'backlog_drained',
          })
        );
      })
    );

    render(<HookHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    // Poll 1 -> backlog_detected
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByTestId('ids').textContent).toContain('bp-1');

    // Poll 2 (150ms continuation) -> HTTP 500; cached events stay visible and cursor preserved
    await act(async () => {
      await vi.advanceTimersByTimeAsync(BACKLOG_CONTINUATION_DELAY_MS + 30);
    });
    expect(screen.getByTestId('status').textContent).toBe('disconnected');
    expect(screen.getByTestId('ids').textContent).toContain('bp-1');
    expect(screen.getByTestId('is-stale').textContent).toBe('true');

    // Backoff retry uses preserved tail-bp-1 cursor and drains bp-2 cleanly
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEFAULT_LOG_POLL_INTERVAL_MS * 2 + 100);
    });
    expect(seenCursors[1]).toBe('tail-bp-1');
    expect(seenCursors[2]).toBe('tail-bp-1');
    expect(screen.getByTestId('tail-state').textContent).toBe('backlog_drained');
    expect(screen.getByTestId('ids').textContent).toContain('bp-2');
    expect(screen.getByTestId('status').textContent).toBe('live');
  });
});
