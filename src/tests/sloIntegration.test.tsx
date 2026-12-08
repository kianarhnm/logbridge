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
});
