// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { STORAGE_KEYS } from '../services/storageService';
import { OrgObservabilityPage } from '../pages/organization/OrgObservabilityPage';
import { LiveOrgLogsPanel } from '../components/operations/LiveOrgLogsPanel';
import { LiveIncidentDetailView } from '../components/incidents/LiveIncidentDetailView';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const LocationProbe: React.FC = () => {
  const loc = useLocation();
  return (
    <div data-testid="location-probe">
      {loc.pathname}
      {loc.search}
    </div>
  );
};

function renderWithProviders(
  ui: React.ReactElement,
  {
    initialEntry = '/org/acme-obs/observability',
    lang = 'en',
  }: { initialEntry?: string; lang?: 'en' | 'fa' } = {}
) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <LocationProbe />
            {ui}
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SERVICES = [
  {
    id: 'svc-pay',
    organization: 'org-1',
    name: 'Payments API',
    slug: 'payments-api',
    service_type: 'api',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
  },
];

const ENVIRONMENTS = [
  {
    id: 'env-prod',
    name: 'Production',
    slug: 'production',
    environment_type: 'production',
    is_restricted: true,
  },
];

const TRACE_ID_A = 'aaaa1111bbbb2222cccc3333dddd4444';
const TRACE_ID_B = 'bbbb2222cccc3333dddd4444eeee5555';

const TRACE_DETAIL_A = {
  trace_id: TRACE_ID_A,
  correlation_source: 'mixed',
  started_at: '2026-12-20T10:00:00Z',
  ended_at: '2026-12-20T10:00:01Z',
  duration_ms: 1000,
  slow_threshold_ms: 500,
  span_count: 3,
  span_limit: 500,
  spans_truncated: false,
  slow_span_count: 1,
  error_span_count: 1,
  has_missing_parents: true,
  orphan_span_count: 1,
  log_count: 2,
  log_limit: 300,
  logs_truncated: false,
  error_log_count: 1,
  error_count: 2,
  shared_request_ids: ['req-checkout-99'],
  services_involved: [
    { service_id: 'svc-pay', service_slug: 'payments-api', service_name: 'Payments API' },
    { service_id: 'svc-db', service_slug: 'ledger-db', service_name: 'Ledger DB' },
  ],
  service_hops: [
    {
      source_service_id: 'svc-pay',
      source_service_slug: 'payments-api',
      target_service_id: 'svc-db',
      target_service_slug: 'ledger-db',
      call_count: 1,
      error_count: 1,
      max_duration_ms: 720,
    },
  ],
  spans: [
    {
      id: 's1',
      trace_id: TRACE_ID_A,
      span_id: 'span-root',
      parent_span_id: null,
      is_missing_parent: false,
      name: 'POST /checkout',
      kind: 'server',
      status_code: 'ok',
      status_message: '',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_slug: 'production',
      started_at: '2026-12-20T10:00:00Z',
      ended_at: '2026-12-20T10:00:01Z',
      offset_ms: 0,
      duration_ms: 1000,
      depth: 0,
      is_slow: true,
      attributes: { 'http.method': 'POST' },
    },
    {
      id: 's2',
      trace_id: TRACE_ID_A,
      span_id: 'span-db',
      parent_span_id: 'span-root',
      is_missing_parent: false,
      name: 'INSERT payments',
      kind: 'client',
      status_code: 'error',
      status_message: 'deadlock detected',
      service_id: 'svc-db',
      service_slug: 'ledger-db',
      service_name: 'Ledger DB',
      environment_id: 'env-prod',
      environment_slug: 'production',
      started_at: '2026-12-20T10:00:00.1Z',
      ended_at: '2026-12-20T10:00:00.82Z',
      offset_ms: 100,
      duration_ms: 720,
      depth: 1,
      is_slow: true,
      attributes: { 'db.system': 'postgresql' },
    },
    {
      id: 's3',
      trace_id: TRACE_ID_A,
      span_id: 'span-orphan',
      parent_span_id: 'span-missing-parent',
      is_missing_parent: true,
      name: 'worker.notify',
      kind: 'consumer',
      status_code: 'ok',
      status_message: '',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_slug: 'production',
      started_at: '2026-12-20T10:00:00.2Z',
      ended_at: '2026-12-20T10:00:00.4Z',
      offset_ms: 200,
      duration_ms: 200,
      depth: 0,
      is_slow: false,
      attributes: {},
    },
  ],
  logs: [
    {
      id: 'l1',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      environment_id: 'env-prod',
      environment_slug: 'production',
      severity: 'error',
      event_type: 'db.deadlock',
      message: 'Deadlock on payments row 42',
      span_id: 'span-db',
      request_id: 'req-checkout-99',
      correlation_key_source: 'otel.trace_id',
      occurred_at: '2026-12-20T10:00:00.5Z',
      attributes: { 'otel.trace_id': TRACE_ID_A, 'otel.span_id': 'span-db' },
    },
    {
      id: 'l2',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      environment_id: 'env-prod',
      environment_slug: 'production',
      severity: 'info',
      event_type: 'retry.scheduled',
      message: 'Scheduled retry attempt 1',
      span_id: null,
      request_id: null,
      correlation_key_source: 'correlation_id',
      occurred_at: '2026-12-20T10:00:00.7Z',
      attributes: { correlation_id: TRACE_ID_A },
    },
  ],
  correlated_alerts: [
    {
      id: 'alert-1',
      title: 'High DB error rate',
      severity: 'critical',
      status: 'firing',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      environment_slug: 'production',
      last_detected_at: '2026-12-20T10:01:00Z',
      correlation_reason: 'time_window_service_overlap',
    },
  ],
  correlated_incidents: [
    {
      id: 'inc-999',
      title: 'Checkout outage P1',
      severity: 'critical',
      priority: 'P1',
      status: 'investigating',
      service_id: 'svc-pay',
      service_slug: 'payments-api',
      environment_id: 'env-prod',
      environment_slug: 'production',
      first_detected_at: '2026-12-20T09:58:00Z',
      correlation_reason: 'time_window_service_overlap',
    },
  ],
};

function makeEmptyWorkspace(serviceId = 'svc-pay') {
  return {
    range: '24h',
    window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z' },
    service: {
      id: serviceId,
      name: 'Payments API',
      slug: 'payments-api',
      service_type: 'api',
      criticality: 'tier_1_critical',
      lifecycle_status: 'active',
      health_status: 'healthy',
      health_reasons: [],
      has_monitoring_data: true,
    },
    environments: ENVIRONMENTS,
    selected_environment_id: null,
    permissions: { metrics_visible: true, logs_visible: true, dependencies_visible: true },
    golden_signals: {
      window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
      signals: {
        latency: { status: 'available', source: 'metrics', sample_count: 10, avg_ms: 100, p50_ms: 90, p95_ms: 200, p99_ms: 300, max_ms: 350 },
        traffic: { status: 'available', source: 'traces', total_requests_or_events: 100, rate_per_minute: 1 },
        error_rate: { status: 'available', source: 'logs', error_rate_pct: 1, error_count: 1, total_observed: 100 },
        saturation: { status: 'unavailable', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
      },
      timeline: [],
    },
    anomalies: {
      analysis_status: 'evaluated',
      classification_note: '',
      evaluated_signals_count: 0,
      insufficient_history_signals_count: 0,
      anomalies: [],
      correlated_active_incident_ids: [],
    },
    integrations: [],
    correlated_alerts: [],
    correlated_incidents: [],
    slos: [],
    dependencies: { visible: true, upstream: [], downstream: [], recent_changes: [] },
    health_history: [],
  };
}

describe('L2 Interactive Observability Correlation (Logs ↔ Traces ↔ Incidents)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('preserves context on Log -> Trace links, distinguishes correlation_id vs trace_id, and displays honest missing-trace notice', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/svc-pay/environments/')) {
          return makeJsonResponse({ results: ENVIRONMENTS });
        }
        if (url.includes('/services/')) {
          return makeJsonResponse({ results: SERVICES });
        }
        if (url.includes('/observability/logs/intelligence/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z' },
            total_matching: 0,
            severity_breakdown: {},
            event_type_breakdown: [],
            error_signatures: [],
            histogram: [],
            logs: [],
            correlated_alerts: [],
            correlated_incidents: [],
          });
        }
        if (url.includes('/telemetry/logs/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'ev-exact',
                organization: 'org-1',
                service: 'svc-pay',
                service_slug: 'payments-api',
                environment: 'env-prod',
                environment_slug: 'production',
                integration: null,
                monitoring_module: 'software',
                source: 'opentelemetry',
                source_event_id: 'src-exact',
                event_type: 'http.request',
                severity: 'error',
                message: 'Exact trace log event',
                occurred_at: '2026-12-20T10:00:00Z',
                received_at: '2026-12-20T10:00:01Z',
                attributes: { 'otel.trace_id': TRACE_ID_A, request_id: 'req-42' },
                fingerprint: 'fp-1',
              },
              {
                id: 'ev-corr',
                organization: 'org-1',
                service: 'svc-pay',
                service_slug: 'payments-api',
                environment: 'env-prod',
                environment_slug: 'production',
                integration: null,
                monitoring_module: 'software',
                source: 'opentelemetry',
                source_event_id: 'src-corr',
                event_type: 'job.retry',
                severity: 'warning',
                message: 'Correlation only event',
                occurred_at: '2026-12-20T10:00:02Z',
                received_at: '2026-12-20T10:00:03Z',
                attributes: { correlation_id: 'corr-only-999' },
                fingerprint: 'fp-2',
              },
              {
                id: 'ev-none',
                organization: 'org-1',
                service: 'svc-pay',
                service_slug: 'payments-api',
                environment: 'env-prod',
                environment_slug: 'production',
                integration: null,
                monitoring_module: 'software',
                source: 'opentelemetry',
                source_event_id: 'src-none',
                event_type: 'app.boot',
                severity: 'info',
                message: 'Log without trace identifier',
                occurred_at: '2026-12-20T10:00:03Z',
                received_at: '2026-12-20T10:00:04Z',
                attributes: {},
                fingerprint: 'fp-3',
              },
            ],
            next: null,
            previous: null,
            has_more: false,
          });
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    renderWithProviders(
      <LiveOrgLogsPanel
        orgSlug="acme-obs"
        initialServiceId="svc-pay"
        initialEnvironmentId="env-prod"
      />,
      { initialEntry: '/org/acme-obs/logs', lang: 'en' }
    );

    const exactLink = await screen.findByRole('link', { name: `trace:${TRACE_ID_A.slice(0, 12)}` });
    const href = exactLink.getAttribute('href') || '';
    expect(href).toContain('tab=traces');
    expect(href).toContain(`traceId=${TRACE_ID_A}`);
    expect(href).toContain('serviceId=svc-pay');
    expect(href).toContain('environmentId=env-prod');
    expect(href).toContain('requestId=req-42');
    expect(href).toContain('from=logs');

    expect(screen.getByRole('link', { name: /corr:corr-only-99/i })).toBeTruthy();

    fireEvent.click(screen.getByText('Log without trace identifier'));
    await waitFor(() => {
      expect(screen.getByText(/No trace_id attached to this log event/i)).toBeTruthy();
    });
  });

  it('renders orphan/slow/error waterfall, span highlight from logs, Trace -> Logs navigation, overlap label, and Back to Logs', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/observability/services/svc-pay/workspace/')) {
          return makeJsonResponse(makeEmptyWorkspace());
        }
        if (url.includes('/services/svc-pay/environments/')) {
          return makeJsonResponse({ results: ENVIRONMENTS });
        }
        if (url.includes('/services/')) {
          return makeJsonResponse({ results: SERVICES });
        }
        if (url.includes('/observability/golden-signals/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
            scope: { service_id: 'svc-pay', service_slug: 'payments-api', environment_id: 'env-prod', environment_slug: 'production' },
            signals: {
              latency: { status: 'unavailable', source: 'none', sample_count: 0, avg_ms: null, p50_ms: null, p95_ms: null, p99_ms: null, max_ms: null },
              traffic: { status: 'unavailable', source: 'none', total_requests_or_events: null, rate_per_minute: null },
              error_rate: { status: 'unavailable', source: 'none', error_rate_pct: null, error_count: null, total_observed: 0 },
              saturation: { status: 'unavailable', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
            },
            timeline: [],
          });
        }
        if (url.includes('/observability/anomalies/')) {
          return makeJsonResponse({ analysis_status: 'insufficient_history', classification_note: '', range: '24h', window: { since: '', until: '' }, evaluated_signals_count: 0, insufficient_history_signals_count: 0, anomalies: [], correlated_active_incident_ids: [] });
        }
        if (url.includes(`/observability/traces/${TRACE_ID_A}/`)) {
          return makeJsonResponse(TRACE_DETAIL_A);
        }
        if (url.includes('/observability/traces/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z' },
            traces: [],
          });
        }
        if (url.includes('/observability/logs/intelligence/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z' },
            total_matching: 0,
            severity_breakdown: {},
            event_type_breakdown: [],
            error_signatures: [],
            histogram: [],
            logs: [],
            correlated_alerts: [],
            correlated_incidents: [],
          });
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    renderWithProviders(
      <Routes>
        <Route path="/org/:orgSlug/observability" element={<OrgObservabilityPage />} />
      </Routes>,
      {
        initialEntry: `/org/acme-obs/observability?tab=traces&traceId=${TRACE_ID_A}&serviceId=svc-pay&environmentId=env-prod&from=logs`,
        lang: 'en',
      }
    );

    await waitFor(() => {
      expect(screen.getByText('INSERT payments')).toBeTruthy();
    });
    expect(screen.getByText('ORPHAN')).toBeTruthy();
    expect(screen.getByText(/orphan span\(s\) reference a missing parent_span_id/i)).toBeTruthy();
    expect(screen.getByText('req-checkout-99')).toBeTruthy();
    expect(screen.getByText('via correlation_id')).toBeTruthy();
    expect(screen.getByText(/service and time-window overlap/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Back to Logs/i })).toBeTruthy();

    // Clicking correlated log span badge highlights the matching waterfall span row
    fireEvent.click(screen.getByRole('button', { name: /span:span-db/i }));
    const spanRow = document.querySelector('[data-span-id="span-db"]');
    expect(spanRow?.className).toContain('border-sky-500');

    // Incident link carries back-reference trace context
    const incLink = screen.getByRole('link', { name: /INC \(P1\): Checkout outage P1/i });
    expect(incLink.getAttribute('href')).toBe(
      `/org/acme-obs/incidents/inc-999?from=trace&traceId=${TRACE_ID_A}`
    );

    // Clicking View Trace Logs navigates to logs tab with trace_id preserved in URL
    fireEvent.click(screen.getByRole('button', { name: /View Trace Logs/i }));
    await waitFor(() => {
      const probe = screen.getByTestId('location-probe').textContent || '';
      expect(probe).toContain('tab=logs');
      expect(probe).toContain(`trace_id=${TRACE_ID_A}`);
      expect(probe).toContain('serviceId=svc-pay');
      expect(probe).toContain('environmentId=env-prod');
    });
  });

  it('shows honest log-only notice and correlated logs empty state, plus distinct error/retry, 404, and 403 states', async () => {
    let attempt = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) return makeJsonResponse({ results: SERVICES });
        if (url.includes('/observability/golden-signals/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
            scope: { service_id: null, service_slug: null, environment_id: null, environment_slug: null },
            signals: {
              latency: { status: 'unavailable', source: 'none', sample_count: 0, avg_ms: null, p50_ms: null, p95_ms: null, p99_ms: null, max_ms: null },
              traffic: { status: 'unavailable', source: 'none', total_requests_or_events: null, rate_per_minute: null },
              error_rate: { status: 'unavailable', source: 'none', error_rate_pct: null, error_count: null, total_observed: 0 },
              saturation: { status: 'unavailable', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
            },
            timeline: [],
          });
        }
        if (url.includes('/observability/anomalies/')) {
          return makeJsonResponse({ analysis_status: 'insufficient_history', classification_note: '', range: '24h', window: { since: '', until: '' }, evaluated_signals_count: 0, insufficient_history_signals_count: 0, anomalies: [], correlated_active_incident_ids: [] });
        }
        if (url.includes(`/observability/traces/flaky-trace/`)) {
          attempt += 1;
          if (attempt === 1) return makeJsonResponse({ detail: 'Internal error' }, 500);
          return makeJsonResponse({
            trace_id: 'flaky-trace',
            correlation_source: 'log_correlation',
            started_at: '2026-12-20T10:00:00Z',
            ended_at: '2026-12-20T10:00:00Z',
            duration_ms: 0,
            slow_threshold_ms: 500,
            span_count: 0,
            log_count: 0,
            error_count: 0,
            services_involved: [],
            service_hops: [],
            spans: [],
            logs: [],
            correlated_alerts: [],
            correlated_incidents: [],
          });
        }
        if (url.includes('/observability/traces/')) {
          return makeJsonResponse({ range: '24h', window: { since: '', until: '' }, traces: [] });
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    renderWithProviders(
      <Routes>
        <Route path="/org/:orgSlug/observability" element={<OrgObservabilityPage />} />
      </Routes>,
      { initialEntry: '/org/acme-obs/observability?tab=traces&traceId=flaky-trace', lang: 'en' }
    );

    await waitFor(() => {
      expect(screen.getByText(/Unable to Load Trace Details/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/No OTLP spans recorded for this trace/i)).toBeTruthy();
      expect(screen.getByText(/No correlated logs recorded for this trace/i)).toBeTruthy();
    });
  });

  it('guards against stale trace responses and keeps RTL waterfall timeline dir=ltr', async () => {
    let resolveFirst!: (resp: Response) => void;
    const firstPromise = new Promise<Response>((res) => {
      resolveFirst = res;
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) return makeJsonResponse({ results: SERVICES });
        if (url.includes('/observability/golden-signals/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '2026-12-19T10:00:00Z', until: '2026-12-20T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
            scope: { service_id: null, service_slug: null, environment_id: null, environment_slug: null },
            signals: {
              latency: { status: 'unavailable', source: 'none', sample_count: 0, avg_ms: null, p50_ms: null, p95_ms: null, p99_ms: null, max_ms: null },
              traffic: { status: 'unavailable', source: 'none', total_requests_or_events: null, rate_per_minute: null },
              error_rate: { status: 'unavailable', source: 'none', error_rate_pct: null, error_count: null, total_observed: 0 },
              saturation: { status: 'unavailable', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
            },
            timeline: [],
          });
        }
        if (url.includes('/observability/anomalies/')) {
          return makeJsonResponse({ analysis_status: 'insufficient_history', classification_note: '', range: '24h', window: { since: '', until: '' }, evaluated_signals_count: 0, insufficient_history_signals_count: 0, anomalies: [], correlated_active_incident_ids: [] });
        }
        if (url.includes(`/observability/traces/${TRACE_ID_A}/`)) {
          return firstPromise;
        }
        if (url.includes(`/observability/traces/${TRACE_ID_B}/`)) {
          return makeJsonResponse({
            ...TRACE_DETAIL_A,
            trace_id: TRACE_ID_B,
            spans: [{ ...TRACE_DETAIL_A.spans[0], id: 'sb-1', trace_id: TRACE_ID_B, name: 'FRESH_TRACE_B_SPAN' }],
            logs: [],
          });
        }
        if (url.includes('/observability/traces/')) {
          return makeJsonResponse({
            range: '24h',
            window: { since: '', until: '' },
            traces: [
              {
                trace_id: TRACE_ID_A,
                root_operation: 'OLD_TRACE_A',
                root_service_id: 'svc-pay',
                root_service_slug: 'payments-api',
                started_at: '2026-12-20T10:00:00Z',
                ended_at: '2026-12-20T10:00:01Z',
                duration_ms: 1000,
                span_count: 1,
                log_count: 0,
                error_count: 0,
                status: 'ok',
                source: 'otlp_traces',
                services_involved: [],
              },
              {
                trace_id: TRACE_ID_B,
                root_operation: 'NEW_TRACE_B',
                root_service_id: 'svc-pay',
                root_service_slug: 'payments-api',
                started_at: '2026-12-20T10:01:00Z',
                ended_at: '2026-12-20T10:01:01Z',
                duration_ms: 500,
                span_count: 1,
                log_count: 0,
                error_count: 0,
                status: 'ok',
                source: 'otlp_traces',
                services_involved: [],
              },
            ],
          });
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    renderWithProviders(
      <Routes>
        <Route path="/org/:orgSlug/observability" element={<OrgObservabilityPage />} />
      </Routes>,
      { initialEntry: `/org/acme-obs/observability?tab=traces&traceId=${TRACE_ID_A}`, lang: 'fa' }
    );

    // Wait for list, switch quickly to TRACE_ID_B while TRACE_ID_A is still pending
    const btnB = await screen.findByRole('button', { name: /NEW_TRACE_B/i });
    fireEvent.click(btnB);

    await waitFor(() => {
      expect(screen.getByText('FRESH_TRACE_B_SPAN')).toBeTruthy();
    });

    // Resolve the stale first request and verify it does NOT overwrite TRACE_ID_B
    resolveFirst(makeJsonResponse({
      ...TRACE_DETAIL_A,
      spans: [{ ...TRACE_DETAIL_A.spans[0], id: 'sa-1', name: 'STALE_TRACE_A_SPAN' }],
    }));
    await Promise.resolve();
    expect(screen.queryByText('STALE_TRACE_A_SPAN')).toBeNull();
    expect(screen.getByText('FRESH_TRACE_B_SPAN')).toBeTruthy();

    // Persian RTL mode keeps the waterfall bar container dir="ltr"
    const spanWrapper = document.querySelector('[data-span-id="span-root"]')?.parentElement;
    expect(spanWrapper?.getAttribute('dir')).toBe('ltr');
  });

  it('wires Incident -> Logs, Live Tail, Traces, and real evidence trace_id links cleanly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/incidents/inc-42/')) {
          return makeJsonResponse({
            incident: {
              id: 'inc-42',
              organization: 'org-1',
              service: 'svc-pay',
              service_slug: 'payments-api',
              environment: 'env-prod',
              environment_slug: 'production',
              monitoring_module: 'software',
              title: 'Checkout Latency Spike',
              description: 'Elevated p95',
              severity: 'error',
              priority: 'P1',
              status: 'investigating',
              source_rule: null,
              source_rule_name: null,
              correlation_key: 'ck-42',
              first_detected_at: '2026-12-20T09:50:00Z',
              last_alert_at: '2026-12-20T09:59:00Z',
              acknowledged_at: null,
              resolved_at: null,
              closed_at: null,
              resolution_summary: '',
              created_at: '2026-12-20T09:50:00Z',
              updated_at: '2026-12-20T09:59:00Z',
            },
          });
        }
        if (url.includes('/evidence/')) {
          return makeJsonResponse({
            incident_id: 'inc-42',
            log_events: [
              {
                id: 'ev-1',
                organization: 'org-1',
                service: 'svc-pay',
                service_slug: 'payments-api',
                environment: 'env-prod',
                environment_slug: 'production',
                integration: null,
                monitoring_module: 'software',
                source: 'opentelemetry',
                source_event_id: 's1',
                event_type: 'db.timeout',
                severity: 'error',
                message: 'timeout on checkout',
                occurred_at: '2026-12-20T09:55:00Z',
                received_at: '2026-12-20T09:55:01Z',
                attributes: { 'otel.trace_id': TRACE_ID_A },
                fingerprint: 'fp-inc-1',
              },
            ],
            metric_series: [],
            service_health: {
              service_id: 'svc-pay',
              service_name: 'Payments API',
              service_slug: 'payments-api',
              service_type: 'api',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
              owner_team_name: null,
              environment: ENVIRONMENTS[0],
              integrations: [],
              dependencies: { depends_on: [], depended_on_by: [] },
            },
          });
        }
        if (url.includes('/authorization/me/')) {
          return makeJsonResponse({
            organization: { id: 'org-1', slug: 'acme-obs', name: 'Acme', status: 'active' },
            membership: { id: 'm1', user_id: 'u1', email: 'a@b.com', status: 'active', is_owner: true, joined_at: null, created_at: '' },
            is_owner: true,
            effective_permissions: ['incident.view', 'telemetry.logs.view'],
          });
        }
        if (url.includes('/timeline/') || url.includes('/alerts/') || url.includes('/members/') || url.includes('/services/') || url.includes('/audit-logs/')) {
          return makeJsonResponse({ results: [] });
        }
        return makeJsonResponse({ detail: 'Not found' }, 404);
      })
    );

    renderWithProviders(
      <LiveIncidentDetailView orgSlug="acme-obs" incidentId="inc-42" />,
      { initialEntry: `/org/acme-obs/incidents/inc-42?from=trace&traceId=${TRACE_ID_A}`, lang: 'en' }
    );

    const logsLink = await screen.findByRole('link', { name: /Related Logs/i });
    expect(logsLink.getAttribute('href')).toContain('tab=logs');
    expect(logsLink.getAttribute('href')).toContain('serviceId=svc-pay');
    expect(logsLink.getAttribute('href')).toContain('environmentId=env-prod');
    expect(logsLink.getAttribute('href')).toContain('incidentId=inc-42');

    const liveTailLink = screen.getByRole('link', { name: /Live Log Tail/i });
    expect(liveTailLink.getAttribute('href')).toContain('logsView=live_tail');

    const backToTraceLink = screen.getByRole('link', { name: /Back to Trace:/i });
    expect(backToTraceLink.getAttribute('href')).toContain(`traceId=${TRACE_ID_A}`);

    const evidenceTraceChip = screen.getByRole('link', { name: `trace:${TRACE_ID_A.slice(0, 12)}` });
    expect(evidenceTraceChip.getAttribute('href')).toContain(`traceId=${TRACE_ID_A}`);
  });
});
