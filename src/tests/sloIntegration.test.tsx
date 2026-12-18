// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { OrgSlosPage } from '../pages/organization/OrgSlosPage';
import { STORAGE_KEYS } from '../services/storageService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeCsvResponse(body: string): Response {
  return new Response(body, {
    status: 200,
    headers: { 'Content-Type': 'text/csv; charset=utf-8' },
  });
}

const SAMPLE_BUNDLE = {
  slo: {
    id: '11111111-1111-4111-8111-111111111111',
    organization_id: 'org-1',
    service_id: 'svc-1',
    service_slug: 'checkout-api',
    service_name: 'Checkout API',
    environment_id: 'env-1',
    environment_slug: 'prod',
    environment_name: 'Production',
    monitoring_module: 'software',
    name: 'Checkout API Availability',
    description: '99.9% successful checkout responses',
    sli_type: 'availability',
    target_pct: 99.9,
    allowed_error_budget_pct: 0.1,
    window_days: 30,
    evaluation_config: {
      telemetry_source: 'logs',
      min_events: 20,
      burn_rate_threshold: 2.0,
    },
    status: 'active',
    alert_rule_id: 'rule-1',
    last_evaluated_at: '2026-12-01T12:00:00+00:00',
    archived_at: null,
    created_at: '2026-11-01T00:00:00+00:00',
    updated_at: '2026-12-01T12:00:00+00:00',
  },
  latest_evaluation: {
    id: 'snap-1',
    slo_id: '11111111-1111-4111-8111-111111111111',
    window_start: '2026-11-01T12:00:00+00:00',
    window_end: '2026-12-01T12:00:00+00:00',
    evaluated_at: '2026-12-01T12:00:00+00:00',
    data_status: 'breaching',
    status_reason: 'SLO breaching threshold (burn_rate=2.50x).',
    telemetry_source_used: 'logs',
    good_events: 997,
    bad_events: 3,
    total_events: 1000,
    sli_value: 99.7,
    target_pct: 99.9,
    allowed_error_budget_pct: 0.1,
    consumed_error_budget_pct: 300.0,
    remaining_error_budget_pct: -0.2,
    remaining_budget_share_pct: -200.0,
    burn_rate: 3.0,
    short_window_burn_rate: 4.5,
    window_coverage_pct: 45.0,
    is_incomplete_window: true,
    is_meeting_target: false,
    is_exhausted: true,
    breaching_burn_rate: true,
    alert_id: 'alert-1',
    incident_id: 'inc-1',
    daily_series: [
      {
        date: '2026-11-30',
        good_events: 500,
        bad_events: 0,
        total_events: 500,
        sli_value: 100.0,
        consumed_error_budget_pct: 0.0,
      },
      {
        date: '2026-12-01',
        good_events: 497,
        bad_events: 3,
        total_events: 500,
        sli_value: 99.4,
        consumed_error_budget_pct: 600.0,
      },
    ],
    evaluation_metadata: {},
  },
  active_alert: {
    id: 'alert-1',
    title: 'SLO Breach: Checkout API Availability',
    status: 'open',
    severity: 'critical',
    occurrence_count: 2,
    first_detected_at: '2026-12-01T11:30:00+00:00',
    last_detected_at: '2026-12-01T12:00:00+00:00',
  },
  active_incident: {
    id: 'inc-1',
    title: 'SLO Breach: Checkout API Availability',
    status: 'open',
    severity: 'critical',
    occurrence_count: 2,
    created_at: '2026-12-01T11:30:00+00:00',
  },
  recent_evaluations: [],
  intelligence: {
    risk_tier: 'critical',
    risk_score: 92,
    burn_velocity: 'critical_dual_window',
    is_stale: false,
    evaluation_age_minutes: 4.5,
    forecast: {
      forecast_status: 'fast_depletion',
      exhaustion_risk: 'critical',
      estimated_hours_to_exhaustion: 16.0,
      sustained_hours_to_exhaustion: 48.0,
      projected_exhaustion_at: '2026-12-02T04:00:00+00:00',
      effective_burn_rate: 4.5,
    },
    trend: {
      direction: 'worsening',
      populated_days_count: 2,
      total_days_count: 30,
      recent_avg_consumed_pct: 600.0,
      prior_avg_consumed_pct: 0.0,
    },
    degraded_upstream_count: 1,
    degraded_upstream_services: ['Payment Gateway'],
    downstream_impacted_count: 2,
    drivers: [
      'Dual-window burn detected (short 4.50x, window 3.00x).',
      'Degraded upstream dependencies detected: Payment Gateway.',
    ],
    recommended_actions: [
      'Prioritize triage on the correlated active incident.',
      'Check upstream dependency health (Payment Gateway) for cascading failures.',
    ],
  },
};

const SAMPLE_INTELLIGENCE_OVERVIEW = {
  generated_at: '2026-12-01T12:00:00+00:00',
  stale_after_minutes: 60,
  summary: {
    total_slos: 2,
    active_slos: 2,
    archived_slos: 0,
    evaluated_qualified_count: 2,
    unverified_count: 0,
    meeting_objective_count: 1,
    at_risk_count: 1,
    reliability_attainment_pct: 50.0,
    average_availability_sli_pct: 99.7,
    average_consumed_budget_pct: 175.0,
    highest_burn_rate: 4.5,
    stale_evaluations_count: 1,
    linked_open_alerts_count: 1,
    linked_open_incidents_count: 1,
    status_counts: {
      healthy: 1,
      warning: 0,
      breaching: 1,
      exhausted: 0,
      no_data: 0,
      insufficient_telemetry: 0,
      unsupported_telemetry: 0,
      unevaluated: 0,
    },
  },
  sli_type_breakdown: {
    availability: { total: 2, meeting_objective: 1, at_risk: 1, unverified: 0 },
    error_rate: { total: 0, meeting_objective: 0, at_risk: 0, unverified: 0 },
    latency: { total: 0, meeting_objective: 0, at_risk: 0, unverified: 0 },
  },
  risk_queue: [
    {
      slo_id: '11111111-1111-4111-8111-111111111111',
      slo_name: 'Checkout API Availability',
      service_id: 'svc-1',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      environment_id: 'env-1',
      environment_slug: 'prod',
      sli_type: 'availability',
      target_pct: 99.9,
      window_days: 30,
      data_status: 'breaching',
      sli_value: 99.7,
      consumed_error_budget_pct: 300.0,
      remaining_budget_share_pct: -200.0,
      burn_rate: 3.0,
      short_window_burn_rate: 4.5,
      active_alert_id: 'alert-1',
      active_incident_id: 'inc-1',
      intelligence: SAMPLE_BUNDLE.intelligence,
    },
  ],
  service_reliability_rollup: [
    {
      service_id: 'svc-1',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      health_status: 'degraded',
      total_slos: 1,
      healthy: 0,
      warning: 0,
      breaching: 1,
      exhausted: 0,
      unverified: 0,
      worst_burn_rate: 4.5,
      min_remaining_budget_share_pct: -200.0,
      active_incidents_count: 1,
      degraded_upstream_count: 1,
    },
  ],
  trend_series: [
    {
      date: '2026-11-30',
      slos_reporting: 1,
      avg_consumed_error_budget_pct: 0.0,
      breaching_count: 0,
    },
    {
      date: '2026-12-01',
      slos_reporting: 1,
      avg_consumed_error_budget_pct: 600.0,
      breaching_count: 1,
    },
  ],
};

function renderSlosRoute(orgSlug = 'acme-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <MemoryRouter initialEntries={[`/org/${orgSlug}/slos`]}>
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <Routes>
              <Route path="/org/:orgSlug/slos" element={<OrgSlosPage />} />
            </Routes>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    </MemoryRouter>
  );
}

describe('Service Level Objectives (SLO) & Error Budget UI Integration', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('renders live SLO metrics, error budget, burn rate, chart, alert/incident links, and exports', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({
          results: [{ id: 'env-1', name: 'Production', slug: 'prod', lifecycle_status: 'active' }],
        });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [{ id: 'svc-1', name: 'Checkout API', slug: 'checkout-api', lifecycle_status: 'active' }],
        });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
          membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: true },
          is_owner: true,
          effective_permissions: ['slo.view', 'slo.create', 'slo.update', 'slo.archive'],
        });
      }
      if (url.includes('/slos/telemetry-capabilities/')) {
        return makeJsonResponse({
          service_id: 'svc-1',
          service_slug: 'checkout-api',
          service_name: 'Checkout API',
          environment_id: null,
          environment_slug: null,
          has_metrics: false,
          has_logs: true,
          available_metrics: [],
          available_log_event_types: ['http.request'],
          available_log_sources: ['generic_webhook'],
          numeric_log_attributes: ['duration_ms'],
          warnings: ['No OpenTelemetry metrics detected yet.'],
        });
      }
      if (url.includes('/export/?export_format=csv')) {
        return makeCsvResponse('section,field,value,extra\nslo,name,Checkout API Availability,\n');
      }
      if (url.includes('/export/?export_format=json')) {
        return makeJsonResponse(SAMPLE_BUNDLE);
      }
      if (url.includes('/evaluate/') && init?.method === 'POST') {
        return makeJsonResponse(SAMPLE_BUNDLE);
      }
      if (url.includes('/slos/intelligence/')) {
        return makeJsonResponse(SAMPLE_INTELLIGENCE_OVERVIEW);
      }
      if (url.includes('/slos/evaluate-all/') && init?.method === 'POST') {
        return makeJsonResponse({
          evaluated_at: '2026-12-01T12:05:00+00:00',
          evaluated_count: 1,
          skipped_count: 0,
          results: [SAMPLE_BUNDLE],
          skipped: [],
        });
      }
      if (url.includes('/slos/11111111-1111-4111-8111-111111111111/')) {
        return makeJsonResponse(SAMPLE_BUNDLE);
      }
      if (url.includes('/slos/')) {
        return makeJsonResponse({ results: [SAMPLE_BUNDLE] });
      }
      return makeJsonResponse({}, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const createObjectUrlSpy = vi.fn(() => 'blob:slo-export');
    const revokeObjectUrlSpy = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjectUrlSpy,
      revokeObjectURL: revokeObjectUrlSpy,
    });

    renderSlosRoute('acme-cloud');

    await waitFor(() => {
      expect(screen.getAllByText('Checkout API Availability').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('99.700%')).toBeTruthy();
      expect(screen.getByText('3.00x')).toBeTruthy();
      expect(screen.getByText('4.50x')).toBeTruthy();
      expect(screen.getByLabelText('Daily SLO Error Budget Consumption Chart')).toBeTruthy();
      expect(screen.getByText(/Coverage: 45.0% \(Incomplete Window\)/)).toBeTruthy();
      expect(screen.getByRole('link', { name: 'Open Incident' })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: 'CSV' }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes('/export/?export_format=csv'))
      ).toBe(true);
      expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('hides write controls when user only holds slo.view permission', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) return makeJsonResponse({ results: [] });
        if (url.includes('/authorization/me/')) {
          return makeJsonResponse({
            organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
            membership: { id: 'mem-1', user_id: 'u-1', email: 'viewer@acme.io', status: 'active', is_owner: false },
            is_owner: false,
            effective_permissions: ['slo.view'],
          });
        }
        if (url.includes('/slos/11111111-1111-4111-8111-111111111111/')) {
          return makeJsonResponse(SAMPLE_BUNDLE);
        }
        if (url.includes('/slos/')) {
          return makeJsonResponse({ results: [SAMPLE_BUNDLE] });
        }
        return makeJsonResponse({}, 404);
      })
    );

    renderSlosRoute('acme-cloud');

    await waitFor(() => {
      expect(screen.getAllByText('Checkout API Availability').length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.queryByRole('button', { name: /Create SLO/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Evaluate Now/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Evaluate All/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Archive/i })).toBeNull();
  });

  it('shows RBAC 403 error gate and NEVER silently falls back to Demo Sandbox', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/slos/')) {
          return makeJsonResponse({ detail: "Missing required permission 'slo.view'." }, 403);
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderSlosRoute('acme-cloud');

    await waitFor(() => {
      const alert = screen.getByRole('alert');
      expect(alert.textContent).toContain('Access Denied by Organization RBAC (403)');
    });
    expect(screen.queryByText(/Interactive Demo Sandbox SLO preview/i)).toBeNull();
  });

  it('supports isolated Demo Sandbox mode for seeded demo org hypershop', async () => {
    renderSlosRoute('hypershop');
    await waitFor(() => {
      expect(screen.getByText(/Interactive Demo Sandbox SLO preview/i)).toBeTruthy();
      expect(screen.getByText('Checkout API Availability')).toBeTruthy();
    });
  });

  it('renders Phase 4.4 reliability intelligence forecast, risk triage queue, service rollup, and bulk evaluation', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [{ id: 'svc-1', name: 'Checkout API', slug: 'checkout-api', lifecycle_status: 'active' }],
        });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
          membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: true },
          is_owner: true,
          effective_permissions: ['slo.view', 'slo.create', 'slo.update', 'slo.archive'],
        });
      }
      if (url.includes('/slos/intelligence/')) {
        return makeJsonResponse(SAMPLE_INTELLIGENCE_OVERVIEW);
      }
      if (url.includes('/slos/evaluate-all/') && init?.method === 'POST') {
        return makeJsonResponse({
          evaluated_at: '2026-12-01T12:05:00+00:00',
          evaluated_count: 2,
          skipped_count: 0,
          results: [SAMPLE_BUNDLE],
          skipped: [],
        });
      }
      if (url.includes('/slos/11111111-1111-4111-8111-111111111111/')) {
        return makeJsonResponse(SAMPLE_BUNDLE);
      }
      if (url.includes('/slos/')) {
        return makeJsonResponse({ results: [SAMPLE_BUNDLE] });
      }
      return makeJsonResponse({}, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    renderSlosRoute('acme-cloud');

    await waitFor(() => {
      expect(screen.getByText('50.0%')).toBeTruthy();
      expect(screen.getAllByText(/~16.0h left/).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Dual-Window Burn/)).toBeTruthy();
      expect(
        screen.getByText(/Prioritize triage on the correlated active incident\./)
      ).toBeTruthy();
    });

    // Trigger bulk evaluation
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate All' }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([u, req]) => String(u).includes('/slos/evaluate-all/') && req?.method === 'POST'
        )
      ).toBe(true);
    });

    // Switch to Reliability Intelligence tab and verify trend chart, triage queue & service rollup
    fireEvent.click(screen.getByRole('tab', { name: 'Reliability Intelligence' }));
    await waitFor(() => {
      expect(
        screen.getByLabelText('Organization Error Budget Reliability Trend Chart')
      ).toBeTruthy();
      expect(screen.getByText('Reliability Risk & Budget Exhaustion Queue')).toBeTruthy();
      expect(screen.getByText('Service Reliability Rollup')).toBeTruthy();
      expect(screen.getByText('Payment Gateway')).toBeTruthy();
    });

    // Clicking Inspect switches back to Objectives & Inspector view
    fireEvent.click(screen.getByRole('button', { name: 'Inspect' }));
    await waitFor(() => {
      expect(screen.getByLabelText('Daily SLO Error Budget Consumption Chart')).toBeTruthy();
    });
  });

  it('syncs risk filters in Reliability Intelligence, triggers Evaluate Stale, renders correlated incident link, and separates latency form inputs', async () => {
    const overviewWithIncidentTitle = {
      ...SAMPLE_INTELLIGENCE_OVERVIEW,
      risk_queue: [
        {
          ...SAMPLE_INTELLIGENCE_OVERVIEW.risk_queue[0],
          active_incident_title: 'Checkout Latency Spike Incident',
          active_incident_status: 'open',
          intelligence: {
            ...SAMPLE_BUNDLE.intelligence,
            is_stale: true,
            evaluation_age_minutes: 95,
          },
        },
        {
          slo_id: '22222222-2222-4222-8222-222222222222',
          slo_name: 'Auth Healthy Baseline',
          service_id: 'svc-1',
          service_name: 'Checkout API',
          service_slug: 'checkout-api',
          environment_id: 'env-1',
          environment_slug: 'prod',
          sli_type: 'availability',
          target_pct: 99.0,
          window_days: 30,
          data_status: 'healthy',
          sli_value: 99.98,
          consumed_error_budget_pct: 2.0,
          remaining_budget_share_pct: 98.0,
          burn_rate: 0.02,
          short_window_burn_rate: 0.0,
          active_alert_id: null,
          active_incident_id: null,
          intelligence: {
            ...SAMPLE_BUNDLE.intelligence,
            risk_tier: 'healthy',
            risk_score: 0,
            burn_velocity: 'normal',
            is_stale: false,
            evaluation_age_minutes: 5,
            degraded_upstream_count: 0,
            degraded_upstream_services: [],
            drivers: ['SLI is meeting target with sustainable error budget burn.'],
            recommended_actions: [],
          },
        },
      ],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({
          results: [{ id: 'env-1', name: 'Production', slug: 'prod', lifecycle_status: 'active' }],
        });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [{ id: 'svc-1', name: 'Checkout API', slug: 'checkout-api', lifecycle_status: 'active' }],
        });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
          membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: true },
          is_owner: true,
          effective_permissions: ['slo.view', 'slo.create', 'slo.update', 'slo.archive'],
        });
      }
      if (url.includes('/slos/telemetry-capabilities/')) {
        return makeJsonResponse({
          service_id: 'svc-1',
          service_slug: 'checkout-api',
          service_name: 'Checkout API',
          environment_id: null,
          environment_slug: null,
          has_metrics: true,
          has_logs: true,
          available_metrics: [],
          available_log_event_types: [],
          available_log_sources: [],
          numeric_log_attributes: ['duration_ms'],
          warnings: [],
        });
      }
      if (url.includes('/slos/intelligence/')) {
        return makeJsonResponse(overviewWithIncidentTitle);
      }
      if (url.includes('/slos/evaluate-all/') && init?.method === 'POST') {
        return makeJsonResponse({
          evaluated_at: '2026-12-01T12:05:00+00:00',
          evaluated_count: 1,
          skipped_count: 1,
          results: [SAMPLE_BUNDLE],
          skipped: [{ slo_id: '22222222-2222-4222-8222-222222222222', slo_name: 'Auth Healthy Baseline', reason: 'fresh_evaluation' }],
        });
      }
      if (url.includes('/slos/11111111-1111-4111-8111-111111111111/')) {
        return makeJsonResponse(SAMPLE_BUNDLE);
      }
      if (url.includes('/slos/')) {
        return makeJsonResponse({ results: [SAMPLE_BUNDLE] });
      }
      return makeJsonResponse({}, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    renderSlosRoute('acme-cloud');

    // Wait for initial load and verify Evaluate Stale triggers stale_only=true
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Evaluate Stale' })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate Stale' }));
    await waitFor(() => {
      const bulkCall = fetchMock.mock.calls.find(
        ([u, req]) => String(u).includes('/slos/evaluate-all/') && req?.method === 'POST'
      );
      expect(bulkCall).toBeTruthy();
      expect(JSON.parse(String(bulkCall?.[1]?.body))).toMatchObject({ stale_only: true });
    });

    // Switch to Intelligence tab, verify stale badge & direct incident link
    fireEvent.click(screen.getByRole('tab', { name: 'Reliability Intelligence' }));
    await waitFor(() => {
      expect(screen.getByText(/Stale · 95m/)).toBeTruthy();
      expect(screen.getByRole('link', { name: /Checkout Latency Spike Incident/ })).toBeTruthy();
      expect(screen.getByText('Auth Healthy Baseline')).toBeTruthy();
    });

    // Filter by 'At Risk / Breaching' -> hides healthy baseline in Intelligence queue
    fireEvent.change(screen.getByLabelText('Filter by Risk Status'), {
      target: { value: 'at_risk' },
    });
    await waitFor(() => {
      expect(screen.queryByText('Auth Healthy Baseline')).toBeNull();
      expect(screen.getByText(/1 \/ 2 prioritized SLO\(s\)/)).toBeTruthy();
    });

    // Open Create SLO form and verify latency metric input is separated from duration_ms log attribute
    fireEvent.click(screen.getByRole('button', { name: 'Create SLO' }));
    await waitFor(() => {
      expect(screen.getByText('Create Service Level Objective')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText('SLI Type'), { target: { value: 'latency' } });
    fireEvent.change(screen.getByLabelText('Telemetry Source'), { target: { value: 'metrics' } });
    const metricInput = screen.getByPlaceholderText('http.server.duration') as HTMLInputElement;
    expect(metricInput.value).toBe('');
    expect(screen.queryByPlaceholderText('duration_ms')).toBeNull();
  });

  it('renders Phase 4.4.2 risk breakdown, observed vs projected facts, prioritized P1/P2 actions, dependency blast radius, and snapshot state transitions', async () => {
    const p442Bundle = {
      ...SAMPLE_BUNDLE,
      recent_evaluations: [
        SAMPLE_BUNDLE.latest_evaluation,
        {
          ...SAMPLE_BUNDLE.latest_evaluation,
          id: 'snap-0',
          evaluated_at: '2026-12-01T11:00:00+00:00',
          data_status: 'healthy',
          sli_value: 99.95,
          burn_rate: 0.5,
          short_window_burn_rate: 0.5,
          total_events: 900,
        },
      ],
      intelligence: {
        ...SAMPLE_BUNDLE.intelligence,
        forecast: {
          ...SAMPLE_BUNDLE.intelligence.forecast,
          is_projection: true,
          projection_basis: 'observed_burn_rate_extrapolation',
          projection_disclaimer:
            'Projected linear depletion at effective burn rate 4.50x over remaining 25.0% budget share; not an observed failure count.',
        },
        risk_explanation: {
          risk_tier: 'critical',
          risk_score: 92,
          is_verified_telemetry: true,
          summary: "Risk tier 'critical' (score 92/100) driven by Dual-window burn detected.",
          score_breakdown: [
            {
              factor: 'slo_status',
              label: 'SLO Breaching Threshold',
              points: 42,
              evidence: 'SLI 99.700% vs target 99.9%',
              kind: 'observed',
            },
            {
              factor: 'burn_velocity',
              label: 'Burn Velocity (critical_dual_window)',
              points: 20,
              evidence: 'short=4.50x, window=3.00x',
              kind: 'observed',
            },
          ],
          observed_facts: [
            {
              key: 'sli_value',
              label: 'Observed SLI',
              value: '99.7000% (target 99.9%)',
              is_projection: false,
            },
          ],
          projected_estimates: [
            {
              key: 'projected_exhaustion',
              label: 'Projected Budget Exhaustion',
              value: '~16.0h at 4.5x burn',
              is_projection: true,
            },
          ],
        },
        dependency_impact: {
          degraded_upstream_count: 1,
          degraded_upstream_services: [
            {
              service_id: 'svc-up',
              service_name: 'Payment Gateway',
              service_slug: 'payment-gateway',
              health_status: 'degraded',
              reasons: ['1 open incident(s)'],
            },
          ],
          downstream_impacted_count: 2,
          downstream_impacted_services: [
            {
              service_id: 'svc-web',
              service_name: 'Web Storefront',
              service_slug: 'web-storefront',
              health_status: 'healthy',
              hop_distance: 1,
            },
          ],
          blast_radius_level: 'moderate',
          upstream_impact_explanation:
            '1 visible upstream dependency service(s) show active degradation/warning (Payment Gateway), which may cascade into this SLO.',
          downstream_blast_explanation:
            '2 visible downstream dependent service(s) (Web Storefront) depend on this service in the topology and face potential blast-radius risk.',
        },
        reliability_history: {
          snapshot_count: 2,
          previous_data_status: 'healthy',
          previous_evaluated_at: '2026-12-01T11:00:00+00:00',
          status_transition: 'healthy->breaching',
          status_changed: true,
          sli_delta: -0.25,
          burn_rate_delta: 2.5,
          consumed_budget_delta_pct: 250.0,
          trajectory_summary:
            "State transitioned from 'healthy' to 'breaching' (SLI -0.2500%, burn +2.50x).",
          transitions: [
            {
              snapshot_id: 'snap-1',
              evaluated_at: '2026-12-01T12:00:00+00:00',
              data_status: 'breaching',
              previous_status: 'healthy',
              status_changed: true,
              sli_value: 99.7,
              sli_delta: -0.25,
              burn_rate: 3.0,
              burn_rate_delta: 2.5,
              total_events: 1000,
            },
          ],
        },
        prioritized_actions: [
          {
            action_id: 'triage_correlated_incident',
            priority: 'P1',
            rule_code: 'SLO_ACT_INCIDENT_P1',
            title: 'Triage correlated active incident',
            detail: 'Prioritize triage on the correlated active incident.',
            evidence: "incident='SLO Breach: Checkout API Availability' (open)",
          },
          {
            action_id: 'check_degraded_upstream',
            priority: 'P2',
            rule_code: 'SLO_ACT_UPSTREAM_DEGRADED_P2',
            title: 'Inspect degraded upstream dependencies',
            detail: 'Check upstream dependency health (Payment Gateway) for cascading failures.',
            evidence: 'degraded_upstream=Payment Gateway',
          },
        ],
      },
    };

    const watchBundle = {
      ...SAMPLE_BUNDLE,
      slo: { ...SAMPLE_BUNDLE.slo, id: '33333333-3333-4333-8333-333333333333', name: 'Watch Tier SLO' },
      latest_evaluation: {
        ...SAMPLE_BUNDLE.latest_evaluation,
        id: 'snap-w',
        data_status: 'healthy',
        is_exhausted: false,
        breaching_burn_rate: false,
      },
      intelligence: {
        ...SAMPLE_BUNDLE.intelligence,
        risk_tier: 'watch',
        risk_score: 12,
      },
    };

    const overviewP442 = {
      ...SAMPLE_INTELLIGENCE_OVERVIEW,
      summary: {
        ...SAMPLE_INTELLIGENCE_OVERVIEW.summary,
        status_transitions_detected: 1,
      },
      risk_queue: [
        {
          ...SAMPLE_INTELLIGENCE_OVERVIEW.risk_queue[0],
          intelligence: p442Bundle.intelligence,
        },
      ],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/services/')) {
          return makeJsonResponse({
            results: [{ id: 'svc-1', name: 'Checkout API', slug: 'checkout-api', lifecycle_status: 'active' }],
          });
        }
        if (url.includes('/authorization/me/')) {
          return makeJsonResponse({
            organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
            membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: true },
            is_owner: true,
            effective_permissions: ['slo.view'],
          });
        }
        if (url.includes('/slos/intelligence/')) return makeJsonResponse(overviewP442);
        if (url.includes('/slos/11111111-1111-4111-8111-111111111111/')) {
          return makeJsonResponse(p442Bundle);
        }
        if (url.includes('/slos/')) return makeJsonResponse({ results: [p442Bundle, watchBundle] });
        return makeJsonResponse({}, 404);
      })
    );

    renderSlosRoute('acme-cloud');

    await waitFor(() => {
      expect(screen.getByText('Projected Estimate')).toBeTruthy();
      expect(screen.getByText(/Projected linear depletion at effective burn rate 4.50x/)).toBeTruthy();
      expect(screen.getByText('Risk Score Breakdown & Evidence')).toBeTruthy();
      expect(screen.getByText('SLO Breaching Threshold')).toBeTruthy();
      expect(screen.getByText('+42')).toBeTruthy();
      expect(screen.getByText('Observed Facts')).toBeTruthy();
      expect(screen.getByText('Projected Estimates')).toBeTruthy();
      expect(screen.getByText('SLO_ACT_INCIDENT_P1')).toBeTruthy();
      expect(screen.getByText(/Blast Radius: moderate/)).toBeTruthy();
      expect(screen.getByText(/Web Storefront \(hop 1, healthy\)/)).toBeTruthy();
      expect(screen.getByText(/healthy->breaching/)).toBeTruthy();
      expect(screen.getByText(/-0\.250%/)).toBeTruthy();
    });

    // Filtering by 'Healthy' excludes 'Watch Tier SLO' (which is healthy snapshot + watch risk tier)
    fireEvent.change(screen.getByLabelText('Filter by Risk Status'), {
      target: { value: 'healthy' },
    });
    await waitFor(() => {
      expect(screen.queryByText('Watch Tier SLO')).toBeNull();
    });

    // Reset filter and switch to Intelligence tab to check Transitions count + Projected tag
    fireEvent.change(screen.getByLabelText('Filter by Risk Status'), {
      target: { value: '' },
    });
    fireEvent.click(screen.getByRole('tab', { name: 'Reliability Intelligence' }));
    await waitFor(() => {
      expect(screen.getByText(/Transitions: 1/)).toBeTruthy();
      expect(screen.getByText('Projected')).toBeTruthy();
      expect(screen.getByText('[SLO_ACT_INCIDENT_P1]')).toBeTruthy();
    });
  });
});

