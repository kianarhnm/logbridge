// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { STORAGE_KEYS } from '../services/storageService';
import { OrgObservabilityPage } from '../pages/organization/OrgObservabilityPage';
import { LiveOrgLogsPanel } from '../components/operations/LiveOrgLogsPanel';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderObservability(initialEntry = '/org/meridian-cloud/observability/svc-1') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/org/:orgSlug/observability" element={<OrgObservabilityPage />} />
              <Route path="/org/:orgSlug/observability/:serviceId" element={<OrgObservabilityPage />} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SAMPLE_SERVICES = [
  {
    id: 'svc-1',
    organization: 'org-1',
    name: 'Payments API',
    slug: 'payments-api',
    service_type: 'api',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
  },
];

const SAMPLE_WORKSPACE = {
  range: '24h',
  window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z' },
  service: {
    id: 'svc-1',
    name: 'Payments API',
    slug: 'payments-api',
    service_type: 'api',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
    health_status: 'warning',
    health_reasons: ['Statistical latency spike observed'],
    has_monitoring_data: true,
  },
  environments: [
    { id: 'env-1', name: 'Production', slug: 'production', environment_type: 'production', is_restricted: true },
  ],
  selected_environment_id: null,
  permissions: {
    metrics_visible: true,
    logs_visible: true,
    dependencies_visible: true,
  },
  golden_signals: {
    window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
    signals: {
      latency: { status: 'available', source: 'metrics', sample_count: 120, avg_ms: 145.2, p50_ms: 112.0, p95_ms: 480.5, p99_ms: 710.0, max_ms: 820.0 },
      traffic: { status: 'available', source: 'traces', total_requests_or_events: 4800, rate_per_minute: 3.33 },
      error_rate: { status: 'available', source: 'logs', error_rate_pct: 0.0, error_count: 0, total_observed: 4800 },
      saturation: { status: 'unavailable', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
    },
    timeline: [
      {
        bucket_start: '2026-12-15T08:00:00Z',
        bucket_end: '2026-12-15T10:00:00Z',
        label: '08:00',
        has_telemetry: true,
        latency_avg_ms: 145.2,
        latency_p95_ms: 480.5,
        traffic_count: 420,
        error_count: 0,
        error_rate_pct: 0.0,
        saturation_avg: null,
      },
    ],
  },
  anomalies: {
    analysis_status: 'evaluated',
    classification_note: 'Statistical anomalies are analytical deviation signals and NOT automatically confirmed incidents.',
    evaluated_signals_count: 2,
    insufficient_history_signals_count: 0,
    anomalies: [
      {
        id: 'anom-1',
        classification: 'statistical_anomaly',
        is_confirmed_incident: false,
        signal_name: 'golden.latency.p95_ms',
        signal_category: 'latency',
        unit: 'ms',
        severity: 'high',
        direction: 'spike',
        detection_method: 'z_score_and_moving_average',
        observed_at: '2026-12-15T09:00:00Z',
        observed_value: 480.5,
        baseline_mean: 115.0,
        baseline_stddev: 22.0,
        moving_average_3: 120.0,
        seasonal_24h_baseline: null,
        z_score: 4.12,
        deviation_pct: 317.8,
        sample_buckets: 8,
        service_id: 'svc-1',
        service_slug: 'payments-api',
        environment_id: null,
        environment_slug: null,
        series_id: null,
      },
    ],
    correlated_active_incident_ids: ['inc-abc12345'],
  },
  integrations: [],
  correlated_alerts: [],
  correlated_incidents: [],
  slos: [
    {
      id: 'slo-1',
      name: 'Payments Availability',
      sli_type: 'availability',
      target_pct: 99.9,
      environment_slug: 'production',
      data_status: 'healthy',
      sli_value: 99.98,
      burn_rate: 0.2,
      remaining_budget_share_pct: 94.0,
      forecast: { status: 'sustainable', hours_until_exhaustion: null, summary: 'Sustainable' },
      evaluated_at: '2026-12-15T09:50:00Z',
    },
  ],
  dependencies: {
    visible: true,
    upstream: [
      {
        dependency_id: 'dep-1',
        service_id: 'svc-2',
        service_name: 'Ledger DB',
        service_slug: 'ledger-db',
        dependency_type: 'hard',
        protocol: 'sql',
        source_mode: 'manual',
        health_status: 'healthy',
      },
    ],
    downstream: [],
    recent_changes: [],
  },
  health_history: [
    {
      id: 'hist-1',
      event_kind: 'incident_opened',
      timestamp: '2026-12-15T08:30:00Z',
      severity: 'error',
      title: 'Incident opened (P2): Elevated checkout latency',
      status: 'investigating',
      related_id: 'inc-abc12345',
    },
  ],
};

describe('Phase 4.6 Observability Console & Log Intelligence', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders Golden Signals distinguishing real 0% error rate vs unavailable saturation, statistical anomaly badge, Metrics Explorer, Log Intelligence, Trace Waterfall, and Health History', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/observability/services/svc-1/workspace/')) {
        return makeJsonResponse(SAMPLE_WORKSPACE);
      }
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: SAMPLE_WORKSPACE.environments });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.includes('/observability/metrics/explorer/')) {
        return makeJsonResponse({
          status: 'available',
          range: '24h',
          window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z', bucket_count: 12, bucket_seconds: 7200 },
          aggregation: 'max',
          group_by: 'service',
          matched_series: [],
          groups: [
            {
              group_key: 'payments-api',
              unit: 'ms',
              sample_count: 6,
              min: 98,
              max: 480.5,
              avg: 162.4,
              latest: 480.5,
              buckets: [
                { bucket_start: '2026-12-15T08:00:00Z', bucket_end: '2026-12-15T10:00:00Z', label: '08:00', value: 480.5, sample_count: 3 },
              ],
            },
          ],
          summary: { point_count: 6, min: 98, max: 480.5, avg: 162.4, sum: 974.4, latest: 480.5 },
          comparison: { enabled: true, status: 'available', previous_avg: 120.0, delta_pct: 35.33 },
        });
      }
      if (url.includes('/observability/logs/intelligence/')) {
        return makeJsonResponse({
          range: '24h',
          window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z' },
          total_matching: 4,
          severity_breakdown: { critical: 0, error: 2, warning: 0, info: 2, debug: 0 },
          event_type_breakdown: [{ event_type: 'db.timeout', count: 2 }],
          error_signatures: [
            { signature: 'Timeout waiting on shard <n>', count: 2, severity: 'error', service_slug: 'payments-api', event_type: 'db.timeout', latest_at: '2026-12-15T09:40:00Z', sample_event_id: 'log-1' },
          ],
          histogram: [{ bucket_start: '2026-12-15T08:00:00Z', bucket_end: '2026-12-15T10:00:00Z', label: '08:00', total_count: 4, error_count: 2, warning_count: 0 }],
          logs: [
            {
              id: 'log-1',
              service: 'svc-1',
              service_slug: 'payments-api',
              environment: 'env-1',
              environment_slug: 'production',
              source: 'opentelemetry',
              event_type: 'db.timeout',
              severity: 'error',
              message: 'Timeout waiting on shard 2',
              occurred_at: '2026-12-15T09:40:00Z',
              received_at: '2026-12-15T09:40:01Z',
              trace_id: '0102030405060708090a0b0c0d0e0f10',
              attributes: { 'otel.trace_id': '0102030405060708090a0b0c0d0e0f10' },
              fingerprint: 'fp-1',
            },
          ],
          correlated_alerts: [],
          correlated_incidents: [],
        });
      }
      if (url.includes('/observability/traces/0102030405060708090a0b0c0d0e0f10/')) {
        return makeJsonResponse({
          trace_id: '0102030405060708090a0b0c0d0e0f10',
          started_at: '2026-12-15T09:39:59Z',
          ended_at: '2026-12-15T09:40:00Z',
          duration_ms: 820,
          slow_threshold_ms: 500,
          span_count: 2,
          log_count: 1,
          error_count: 1,
          services_involved: [
            { service_id: 'svc-1', service_slug: 'payments-api', service_name: 'Payments API' },
            { service_id: 'svc-2', service_slug: 'ledger-db', service_name: 'Ledger DB' },
          ],
          service_hops: [
            { source_service_id: 'svc-1', source_service_slug: 'payments-api', target_service_id: 'svc-2', target_service_slug: 'ledger-db', call_count: 1, error_count: 1, max_duration_ms: 680 },
          ],
          spans: [
            {
              id: 'sp-1',
              trace_id: '0102030405060708090a0b0c0d0e0f10',
              span_id: '1111',
              parent_span_id: null,
              name: 'POST /v1/checkout',
              kind: 'server',
              status_code: 'ok',
              status_message: '',
              service_id: 'svc-1',
              service_slug: 'payments-api',
              service_name: 'Payments API',
              environment_id: 'env-1',
              environment_slug: 'production',
              started_at: '2026-12-15T09:39:59Z',
              ended_at: '2026-12-15T09:40:00Z',
              offset_ms: 0,
              duration_ms: 820,
              depth: 0,
              is_slow: true,
              attributes: {},
            },
            {
              id: 'sp-2',
              trace_id: '0102030405060708090a0b0c0d0e0f10',
              span_id: '2222',
              parent_span_id: '1111',
              name: 'SELECT ledger_entries',
              kind: 'client',
              status_code: 'error',
              status_message: 'timeout',
              service_id: 'svc-2',
              service_slug: 'ledger-db',
              service_name: 'Ledger DB',
              environment_id: 'env-1',
              environment_slug: 'production',
              started_at: '2026-12-15T09:39:59Z',
              ended_at: '2026-12-15T09:40:00Z',
              offset_ms: 20,
              duration_ms: 680,
              depth: 1,
              is_slow: true,
              attributes: {},
            },
          ],
          logs: [
            {
              id: 'log-1',
              service_id: 'svc-1',
              service_slug: 'payments-api',
              environment_slug: 'production',
              severity: 'error',
              event_type: 'db.timeout',
              message: 'Timeout waiting on shard 2',
              span_id: '2222',
              occurred_at: '2026-12-15T09:40:00Z',
              attributes: {},
            },
          ],
          correlated_alerts: [],
          correlated_incidents: [],
        });
      }
      if (url.includes('/observability/traces/')) {
        return makeJsonResponse({
          range: '24h',
          window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z' },
          traces: [
            {
              trace_id: '0102030405060708090a0b0c0d0e0f10',
              root_operation: 'POST /v1/checkout',
              root_service_id: 'svc-1',
              root_service_slug: 'payments-api',
              started_at: '2026-12-15T09:39:59Z',
              ended_at: '2026-12-15T09:40:00Z',
              duration_ms: 820,
              span_count: 2,
              log_count: 1,
              error_count: 1,
              status: 'error',
              source: 'otlp_traces',
              services_involved: [],
            },
          ],
        });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderObservability('/org/acme-prod/observability/svc-1');

    // Tab 1: Golden Signals & Anomalies
    await waitFor(() => {
      expect(screen.getByText('480.5 ms')).toBeTruthy();
    });
    expect(screen.getByText('0%')).toBeTruthy();
    expect(screen.getByText(/Healthy: 0 errors over observed volume/i)).toBeTruthy();
    expect(screen.getByText(/No saturation gauges observed in window/i)).toBeTruthy();
    expect(screen.getByText(/Statistical Anomaly · Not Incident/i)).toBeTruthy();
    expect(screen.getByText(/z=4\.12/)).toBeTruthy();

    // Switch to Metrics Explorer
    fireEvent.click(screen.getByRole('button', { name: /Metrics Explorer/i }));
    await waitFor(() => {
      expect(screen.getByText('+35.33%')).toBeTruthy();
    });

    // Switch to Log Intelligence & jump directly into Distributed Trace Waterfall via trace pill
    fireEvent.click(screen.getByRole('button', { name: /Log Intelligence/i }));
    await waitFor(() => {
      expect(screen.getByText(/Timeout waiting on shard <n>/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /trace:010203040506/i }));

    await waitFor(() => {
      expect(screen.getByText('SELECT ledger_entries')).toBeTruthy();
      expect(screen.getByText(/payments-api → ledger-db · ×1/)).toBeTruthy();
    });

    // Switch to Topology, SLOs & History
    fireEvent.click(screen.getByRole('button', { name: /Topology, SLOs & History/i }));
    await waitFor(() => {
      expect(screen.getByText('Payments Availability')).toBeTruthy();
      expect(screen.getByText(/Incident opened \(P2\): Elevated checkout latency/i)).toBeTruthy();
    });
  });

  it('upgrades LiveOrgLogsPanel with trace_id filter and intelligence summary without breaking legacy callers', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.includes('/observability/logs/intelligence/')) {
        return makeJsonResponse({
          range: '24h',
          window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z' },
          total_matching: 1,
          severity_breakdown: { critical: 0, error: 1, warning: 0, info: 0, debug: 0 },
          event_type_breakdown: [{ event_type: 'otlp.log', count: 1 }],
          error_signatures: [
            { signature: 'Gateway upstream reset', count: 1, severity: 'error', service_slug: 'payments-api', event_type: 'otlp.log', latest_at: '2026-12-15T09:00:00Z', sample_event_id: 'l-1' },
          ],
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
              id: 'l-1',
              organization: 'org-1',
              service: 'svc-1',
              service_slug: 'payments-api',
              environment: 'env-1',
              environment_slug: 'production',
              integration: null,
              monitoring_module: 'software',
              source: 'opentelemetry',
              source_event_id: 'ev-1',
              event_type: 'otlp.log',
              severity: 'error',
              message: 'Gateway upstream reset',
              occurred_at: '2026-12-15T09:00:00Z',
              received_at: '2026-12-15T09:00:01Z',
              attributes: { 'otel.trace_id': 'aaaa1111bbbb2222' },
              fingerprint: 'fp',
              created_at: '2026-12-15T09:00:01Z',
            },
          ],
        });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');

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
      expect(screen.getByText('Gateway upstream reset')).toBeTruthy();
      expect(screen.getByText(/trace:aaaa1111bbbb/i)).toBeTruthy();
    });
  });

  it('keeps Demo Sandbox cleanly separated when switching mode on OrgObservabilityPage', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => makeJsonResponse({ detail: 'Authentication credentials were not provided.' }, 401))
    );
    renderObservability('/org/acme-prod/observability');

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /^Demo Sandbox$/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /^Demo Sandbox$/i }));
    await waitFor(() => {
      expect(screen.getByText(/Viewing Demo Sandbox summary/i)).toBeTruthy();
    });
  });

  it('keeps tab navigation usable when Metrics Explorer returns 403 so a logs-only user can return to Logs', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/observability/services/svc-1/workspace/')) {
        return makeJsonResponse(SAMPLE_WORKSPACE);
      }
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: SAMPLE_WORKSPACE.environments });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.includes('/observability/metrics/explorer/')) {
        return makeJsonResponse({ detail: "Missing required permission 'telemetry.metrics.view'." }, 403);
      }
      if (url.includes('/observability/logs/intelligence/')) {
        return makeJsonResponse({
          range: '24h',
          window: { since: '2026-12-14T10:00:00Z', until: '2026-12-15T10:00:00Z' },
          total_matching: 1,
          severity_breakdown: { critical: 0, error: 0, warning: 0, info: 1, debug: 0 },
          event_type_breakdown: [{ event_type: 'http.log', count: 1 }],
          error_signatures: [],
          histogram: [],
          logs: [
            {
              id: 'log-ok-1',
              service: 'svc-1',
              service_slug: 'payments-api',
              environment: 'env-1',
              environment_slug: 'production',
              source: 'opentelemetry_otlp',
              event_type: 'http.log',
              severity: 'info',
              message: 'Still reachable after metrics 403',
              occurred_at: '2026-12-15T09:40:00Z',
              received_at: '2026-12-15T09:40:01Z',
              trace_id: null,
              attributes: {},
              fingerprint: 'a'.repeat(64),
            },
          ],
          correlated_alerts: [],
          correlated_incidents: [],
        });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderObservability('/org/acme-prod/observability/svc-1');

    await waitFor(() => {
      expect(screen.getByText('480.5 ms')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Metrics Explorer/i }));
    await waitFor(() => {
      expect(screen.getByText(/Permission Required for Metrics Explorer/i)).toBeTruthy();
    });

    // Tab bar remains mounted and interactive; user can switch to Log Intelligence
    fireEvent.click(screen.getByRole('button', { name: /Log Intelligence/i }));
    await waitFor(() => {
      expect(screen.getByText('Still reachable after metrics 403')).toBeTruthy();
    });
  });

  it('renders a neutral permission notice instead of a green no-anomalies banner when anomalies analysis_status is permission_denied', async () => {
    const restrictedWorkspace = {
      ...SAMPLE_WORKSPACE,
      golden_signals: {
        ...SAMPLE_WORKSPACE.golden_signals,
        signals: {
          latency: { status: 'permission_denied', source: 'none', sample_count: 0, avg_ms: null, p50_ms: null, p95_ms: null, p99_ms: null, max_ms: null },
          traffic: { status: 'permission_denied', source: 'none', total_requests_or_events: null, rate_per_minute: null },
          error_rate: { status: 'permission_denied', source: 'none', error_rate_pct: null, error_count: null, total_observed: 0 },
          saturation: { status: 'permission_denied', source: 'none', series_count: 0, sample_count: 0, avg_value: null, peak_value: null, dimensions: {} },
        },
        timeline: [],
      },
      anomalies: {
        analysis_status: 'permission_denied',
        classification_note: '',
        evaluated_signals_count: 0,
        insufficient_history_signals_count: 0,
        anomalies: [],
        correlated_active_incident_ids: [],
      },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/observability/services/svc-1/workspace/')) {
        return makeJsonResponse(restrictedWorkspace);
      }
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: restrictedWorkspace.environments });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: SAMPLE_SERVICES });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderObservability('/org/acme-prod/observability/svc-1');

    await waitFor(() => {
      expect(
        screen.getByText(/Permission required to read telemetry and run statistical anomaly detection/i)
      ).toBeTruthy();
    });
    expect(screen.queryByText(/No statistically significant baseline deviations/i)).toBeNull();
    expect(screen.getAllByText('PERMISSION DENIED').length).toBe(4);
  });

  it('clears the selected environment filter when navigating to an upstream dependency service', async () => {
    const requestedUrls: string[] = [];
    const svc2Workspace = {
      ...SAMPLE_WORKSPACE,
      service: { ...SAMPLE_WORKSPACE.service, id: 'svc-2', name: 'Ledger DB', slug: 'ledger-db' },
      environments: [
        { id: 'env-2', name: 'Production', slug: 'production', environment_type: 'production', is_restricted: false },
      ],
      dependencies: { visible: true, upstream: [], downstream: [], recent_changes: [] },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes('/observability/services/svc-2/workspace/')) {
        return makeJsonResponse(svc2Workspace);
      }
      if (url.includes('/observability/services/svc-1/workspace/')) {
        return makeJsonResponse(SAMPLE_WORKSPACE);
      }
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: SAMPLE_WORKSPACE.environments });
      }
      if (url.includes('/services/svc-2/environments/')) {
        return makeJsonResponse({ results: svc2Workspace.environments });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: SAMPLE_SERVICES });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderObservability('/org/acme-prod/observability/svc-1');

    await waitFor(() => {
      expect(screen.getByText('480.5 ms')).toBeTruthy();
    });

    // Select env-1 on svc-1
    fireEvent.change(screen.getByLabelText('Select environment scope'), { target: { value: 'env-1' } });
    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes('/observability/services/svc-1/workspace/') && u.includes('environment_id=env-1'))
      ).toBe(true);
    });

    // Switch to Topology tab and click upstream dependency Ledger DB (svc-2)
    fireEvent.click(screen.getByRole('button', { name: /Topology, SLOs & History/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Ledger DB/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Ledger DB/i }));

    await waitFor(() => {
      const svc2Calls = requestedUrls.filter((u) => u.includes('/observability/services/svc-2/workspace/'));
      expect(svc2Calls.length).toBeGreaterThan(0);
      expect(svc2Calls.every((u) => !u.includes('environment_id=env-1'))).toBe(true);
    });
  });
});
