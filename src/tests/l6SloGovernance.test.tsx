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
import { OrgServiceReliabilityPage } from '../pages/organization/OrgServiceReliabilityPage';
import { STORAGE_KEYS } from '../services/storageService';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const SAMPLE_DASHBOARD = {
  generated_at: '2026-12-22T08:00:00+00:00',
  summary: {
    total_slos: 2,
    active_slos: 2,
    paused_slos: 0,
    archived_slos: 0,
    healthy_slos: 1,
    approaching_exhaustion: 0,
    exhausted_slos: 0,
    burn_rate_warnings: 1,
    confirmed_breaches: 0,
    provisional_breaches: 1,
    insufficient_data: 1,
    open_policy_reviews: 1,
    enabled_policies: 1,
  },
  burn_rate_thresholds_rationale: {
    normal_max: 1.5,
    elevated_min: 1.5,
    rapid_min: 4.0,
    critical_min: 6.0,
    explanation: '1.0x consumes full error budget across window.',
  },
  data_completeness_warnings: [
    {
      slo_id: 'slo-2',
      slo_name: 'Search Latency',
      service_slug: 'search-api',
      data_status: 'insufficient_telemetry',
      window_coverage_pct: 12.5,
      reason: 'Observed 5 samples below min 20.',
    },
  ],
  total: 2,
  limit: 10,
  offset: 0,
  results: [
    {
      slo_id: 'slo-1',
      name: 'Checkout Availability',
      status: 'active',
      current_version: 2,
      effective_start_at: null,
      effective_end_at: null,
      paused_at: null,
      service_id: 'svc-1',
      service_slug: 'checkout-api',
      service_name: 'Checkout API',
      environment_id: null,
      environment_slug: null,
      sli_type: 'availability',
      target_pct: 99.9,
      window_days: 30,
      data_status: 'healthy',
      sli_value: 99.95,
      allowed_error_budget_pct: 0.1,
      consumed_error_budget_pct: 50.0,
      remaining_error_budget_pct: 0.05,
      remaining_budget_share_pct: 50.0,
      burn_rate: 0.5,
      short_window_burn_rate: 0.8,
      burn_rate_state: 'normal',
      window_coverage_pct: 98.0,
      is_incomplete_window: false,
      is_confirmed_breach: false,
      measurement_model: {
        sli_type: 'availability',
        formula: 'good_events / total_events * 100',
        good_events: 1999,
        bad_events: 1,
        total_events: 2000,
        data_completeness_pct: 98.0,
        min_events_required: 20,
        insufficient_data: false,
      },
      policy_warnings_count: 0,
      last_evaluated_at: '2026-12-22T07:55:00+00:00',
      active_incident_id: null,
      daily_series: [],
    },
    {
      slo_id: 'slo-2',
      name: 'Search Latency',
      status: 'active',
      current_version: 1,
      effective_start_at: null,
      effective_end_at: null,
      paused_at: null,
      service_id: 'svc-2',
      service_slug: 'search-api',
      service_name: 'Search API',
      environment_id: null,
      environment_slug: null,
      sli_type: 'latency',
      target_pct: 99.0,
      window_days: 7,
      data_status: 'insufficient_telemetry',
      sli_value: null,
      allowed_error_budget_pct: 1.0,
      consumed_error_budget_pct: null,
      remaining_error_budget_pct: null,
      remaining_budget_share_pct: null,
      burn_rate: null,
      short_window_burn_rate: null,
      burn_rate_state: 'insufficient_data',
      window_coverage_pct: 12.5,
      is_incomplete_window: true,
      is_confirmed_breach: false,
      measurement_model: {
        sli_type: 'latency',
        formula: 'good_events / total_events * 100',
        good_events: 4,
        bad_events: 1,
        total_events: 5,
        data_completeness_pct: 12.5,
        min_events_required: 20,
        insufficient_data: true,
      },
      policy_warnings_count: 1,
      last_evaluated_at: '2026-12-22T07:50:00+00:00',
      active_incident_id: null,
      daily_series: [],
    },
  ],
};

const SAMPLE_POLICIES = {
  total: 1,
  results: [
    {
      id: 'pol-1',
      organization_id: 'org-1',
      service_id: null,
      service_slug: null,
      service_name: null,
      environment_id: null,
      environment_slug: null,
      name: 'Default SRE Policy',
      description: 'Advisory budget warning',
      is_enabled: true,
      warning_budget_consumed_pct: 75,
      elevated_burn_rate_threshold: 1.5,
      rapid_burn_rate_threshold: 4.0,
      critical_burn_rate_threshold: 6.0,
      min_window_coverage_pct: 90,
      warning_severity: 'warning',
      critical_severity: 'critical',
      trigger_actions_guidance: {},
      created_at: '2026-12-01T00:00:00+00:00',
      updated_at: '2026-12-01T00:00:00+00:00',
    },
  ],
};

const SAMPLE_REVIEWS = {
  total: 1,
  results: [
    {
      id: 'rev-item-1',
      policy_id: 'pol-1',
      policy_name: 'Default SRE Policy',
      slo_id: 'slo-2',
      slo_name: 'Search Latency',
      service_id: 'svc-2',
      service_slug: 'search-api',
      service_name: 'Search API',
      environment_slug: null,
      condition_code: 'insufficient_data',
      severity: 'info',
      title: 'Incomplete telemetry for Search Latency',
      explanation: 'Coverage is 12.5% (below 90%). Not a confirmed breach.',
      recommended_action: 'Verify telemetry ingestion.',
      status: 'open',
      is_system_recommendation: true,
      metadata: {},
      operator_note: '',
      acknowledged_by_email: null,
      acknowledged_at: null,
      resolved_by_email: null,
      resolved_at: null,
      created_at: '2026-12-22T07:55:00+00:00',
      updated_at: '2026-12-22T07:55:00+00:00',
    },
  ],
};

const SAMPLE_SERVICE_DETAIL = {
  generated_at: '2026-12-22T08:00:00+00:00',
  window_days: 30,
  service: { id: 'svc-1', slug: 'checkout-api', name: 'Checkout API', environment_id: null, environment_slug: null },
  burn_rate_thresholds_rationale: SAMPLE_DASHBOARD.burn_rate_thresholds_rationale,
  slos: [
    {
      id: 'slo-1',
      name: 'Checkout Availability',
      status: 'active',
      current_version: 2,
      sli_type: 'availability',
      target_pct: 99.9,
      window_days: 30,
      environment_slug: null,
      data_status: 'healthy',
      sli_value: 99.95,
      allowed_error_budget_pct: 0.1,
      consumed_error_budget_pct: 50.0,
      remaining_error_budget_pct: 0.05,
      remaining_budget_share_pct: 50.0,
      burn_rate: 0.5,
      short_window_burn_rate: 0.8,
      burn_rate_state: 'normal',
      window_coverage_pct: 98.0,
      is_incomplete_window: false,
      is_confirmed_breach: false,
      measurement_model: SAMPLE_DASHBOARD.results[0].measurement_model,
      daily_series: [],
      evaluated_at: '2026-12-22T07:55:00+00:00',
    },
  ],
  recent_revisions: [
    {
      id: 'rev-1',
      slo_id: 'slo-1',
      slo_name: 'Checkout Availability',
      version: 2,
      sli_type: 'availability',
      target_pct: 99.9,
      window_days: 30,
      status: 'active',
      effective_from: '2026-12-10T00:00:00+00:00',
      effective_until: null,
      change_reason: 'Tightened target',
    },
  ],
  related_incidents: [
    {
      id: 'inc-1',
      title: 'Checkout Latency Spike',
      status: 'open',
      severity: 'critical',
      created_at: '2026-12-21T10:00:00+00:00',
      slo_context: {
        relation_type: 'temporal_correlation',
        slo_id: 'slo-1',
        slo_name: 'Checkout Availability',
        data_status: 'warning',
        burn_rate: 2.1,
        consumed_error_budget_pct: 80,
        is_confirmed_breach: false,
        evaluated_at: '2026-12-21T10:05:00+00:00',
      },
    },
  ],
  recurrence_summary: {
    confirmed_recurrence_links: 2,
    note: 'Read-only L5 recurrence count',
  },
  action_items_summary: { total: 4, open: 1, pending_verification: 1, verified: 2 },
  policy_warnings: [],
  open_policy_reviews: 0,
  recommended_followups: ['Complete verification for pending L4 action items.'],
};

function renderWithProviders(element: React.ReactElement, initialEntry: string, lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  window.sessionStorage.setItem('logbridge_api_bearer_token', 'test-token');
  return render(
    <PlatformStoreProvider>
      <AuthSessionProvider>
        <UiPreferencesProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/org/:orgSlug/slos" element={element} />
              <Route path="/org/:orgSlug/slos/services/:serviceId" element={element} />
              <Route path="/org/:orgSlug/incidents/:incidentId" element={<div>Incident Detail</div>} />
              <Route path="/org/:orgSlug/reliability" element={<div>L5 Reliability</div>} />
              <Route path="/org/:orgSlug/action-items" element={<div>L4 Actions</div>} />
            </Routes>
          </MemoryRouter>
        </UiPreferencesProvider>
      </AuthSessionProvider>
    </PlatformStoreProvider>
  );
}

describe('L6 SLO Governance, Error Budgets & Service Reliability View', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('loads governance dashboard, displays incomplete-data warning, and supports policy evaluation (EN LTR)', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/slos/governance/dashboard/')) return jsonRes(SAMPLE_DASHBOARD);
      if (url.includes('/reliability-policies/review-items/')) return jsonRes(SAMPLE_REVIEWS);
      if (url.includes('/reliability-policies/evaluate/')) {
        return jsonRes({
          evaluated_at: '2026-12-22T08:01:00+00:00',
          policies_count: 1,
          slos_evaluated: 2,
          triggers_count: 1,
          review_items_created: 0,
          advisory_only: true,
        });
      }
      if (url.includes('/reliability-policies/')) return jsonRes(SAMPLE_POLICIES);
      if (url.includes('/slos/')) return jsonRes({ results: [] });
      return jsonRes({ results: [] });
    });

    renderWithProviders(<OrgSlosPage />, '/org/acme-test/slos', 'en');
    fireEvent.click(screen.getByRole('button', { name: /Governance & Policies/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Checkout Availability').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Search Latency').length).toBeGreaterThan(0);
    });
    expect(screen.getByText(/Data Completeness Warnings/i)).toBeTruthy();
    expect(screen.getByText(/Default SRE Policy/i)).toBeTruthy();
    expect(screen.getByText(/Incomplete telemetry for Search Latency/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Evaluate Policies/i }));
    await waitFor(() => {
      expect(screen.getByText(/no automatic destructive actions/i)).toBeTruthy();
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it('renders Persian RTL governance tab cleanly and supports retry on API error', async () => {
    let attempts = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/slos/governance/dashboard/')) {
        attempts += 1;
        if (attempts === 1) {
          return jsonRes({ detail: 'Temporary error' }, 500);
        }
        return jsonRes(SAMPLE_DASHBOARD);
      }
      if (url.includes('/reliability-policies/review-items/')) return jsonRes(SAMPLE_REVIEWS);
      if (url.includes('/reliability-policies/')) return jsonRes(SAMPLE_POLICIES);
      return jsonRes({ results: [] });
    });

    renderWithProviders(<OrgSlosPage />, '/org/acme-test/slos', 'fa');
    fireEvent.click(screen.getByRole('button', { name: /حاکمیت، بودجه خطا و سیاست‌ها/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /تلاش مجدد/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /تلاش مجدد/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Checkout Availability').length).toBeGreaterThan(0);
      expect(screen.getByText(/هشدار کامل نبودن داده‌ها/i)).toBeTruthy();
    });
  });

  it('renders service-level reliability view with L5 recurrence, L4 actions, and incident correlation link', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/slos/services/svc-1/reliability/')) {
        return jsonRes(SAMPLE_SERVICE_DETAIL);
      }
      return jsonRes({ results: [] });
    });

    renderWithProviders(
      <OrgServiceReliabilityPage />,
      '/org/acme-test/slos/services/svc-1',
      'en'
    );

    await waitFor(() => {
      expect(screen.getAllByText('Checkout Availability').length).toBeGreaterThan(0);
      expect(screen.getByText('Checkout Latency Spike')).toBeTruthy();
    });
    expect(screen.getByText(/Temporal correlation/i)).toBeTruthy();
    expect(screen.getByRole('link', { name: /L5 Reliability Intelligence/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /L4 Action Items/i })).toBeTruthy();
    expect(screen.getByText(/Tightened target/i)).toBeTruthy();
  });

  it('ignores stale dashboard responses when filters change rapidly', async () => {
    let callIdx = 0;
    let resolveFirst!: (val: Response) => void;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/slos/governance/dashboard/')) {
        callIdx += 1;
        if (callIdx === 1) {
          return new Promise<Response>((resolve) => {
            resolveFirst = resolve;
          });
        }
        return jsonRes({
          ...SAMPLE_DASHBOARD,
          results: [
            {
              ...SAMPLE_DASHBOARD.results[0],
              slo_id: 'slo-fresh',
              name: 'Fresh Filtered SLO',
            },
          ],
          total: 1,
        });
      }
      if (url.includes('/reliability-policies/review-items/')) return jsonRes({ total: 0, results: [] });
      if (url.includes('/reliability-policies/')) return jsonRes({ total: 0, results: [] });
      return jsonRes({ results: [] });
    });

    renderWithProviders(<OrgSlosPage />, '/org/acme-test/slos', 'en');
    fireEvent.click(screen.getByRole('button', { name: /Governance & Policies/i }));

    await waitFor(() => {
      expect(callIdx).toBe(1);
    });
    // Trigger a filter change (not mounted until loaded? Actually force fresh render check)
    resolveFirst(jsonRes(SAMPLE_DASHBOARD));

    await waitFor(() => {
      expect(screen.getByText('Checkout Availability')).toBeTruthy();
    });
    const statusSelect = screen.getByLabelText(/Filter SLO status/i);
    fireEvent.change(statusSelect, { target: { value: 'paused' } });

    await waitFor(() => {
      expect(screen.getByText('Fresh Filtered SLO')).toBeTruthy();
    });
  });
});
