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
  DEFAULT_LOG_POLL_INTERVAL_MS,
  MAX_VISIBLE_LOG_EVENTS,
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
});
