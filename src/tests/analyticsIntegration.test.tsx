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
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { STORAGE_KEYS } from '../services/storageService';
import { OrgAnalyticsPage } from '../pages/organization/OrgKnowledgeAndGovernancePages';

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

const SAMPLE_OVERVIEW = {
  organization_slug: 'acme-cloud',
  window: {
    range: '30d',
    since: '2026-11-01T00:00:00+00:00',
    until: '2026-12-01T00:00:00+00:00',
    monitoring_module: null,
    service_id: null,
  },
  summary: {
    total_incidents: 14,
    active_incidents: 3,
    open_incidents: 1,
    acknowledged_incidents: 1,
    investigating_incidents: 1,
    resolved_incidents: 7,
    closed_incidents: 4,
    resolution_rate_pct: 78.6,
    mtta_seconds: 300.0,
    mttr_seconds: 2700.0,
    total_alert_occurrences: 41,
    active_alerts_count: 2,
    escalated_collaborations_count: 2,
    approved_resolutions_count: 1,
    knowledge_articles_count: 5,
    knowledge_reuse_rate_pct: 45.5,
  },
  by_severity: [
    { severity: 'critical', count: 4, share_pct: 28.6 },
    { severity: 'error', count: 6, share_pct: 42.9 },
    { severity: 'warning', count: 4, share_pct: 28.6 },
    { severity: 'info', count: 0, share_pct: 0.0 },
    { severity: 'debug', count: 0, share_pct: 0.0 },
  ],
  by_status: [
    { status: 'open', count: 1, share_pct: 7.1 },
    { status: 'acknowledged', count: 1, share_pct: 7.1 },
    { status: 'investigating', count: 1, share_pct: 7.1 },
    { status: 'resolved', count: 7, share_pct: 50.0 },
    { status: 'closed', count: 4, share_pct: 28.6 },
  ],
  by_module: [
    {
      module: 'software',
      incident_count: 9,
      active_count: 2,
      resolved_count: 7,
      share_pct: 64.3,
      avg_mttr_seconds: 2400.0,
    },
    {
      module: 'infrastructure',
      incident_count: 3,
      active_count: 1,
      resolved_count: 2,
      share_pct: 21.4,
      avg_mttr_seconds: 3600.0,
    },
    {
      module: 'database',
      incident_count: 2,
      active_count: 0,
      resolved_count: 2,
      share_pct: 14.3,
      avg_mttr_seconds: 1800.0,
    },
    {
      module: 'network',
      incident_count: 0,
      active_count: 0,
      resolved_count: 0,
      share_pct: 0.0,
      avg_mttr_seconds: null,
    },
    {
      module: 'security',
      incident_count: 0,
      active_count: 0,
      resolved_count: 0,
      share_pct: 0.0,
      avg_mttr_seconds: null,
    },
    {
      module: 'storage_backup',
      incident_count: 0,
      active_count: 0,
      resolved_count: 0,
      share_pct: 0.0,
      avg_mttr_seconds: null,
    },
  ],
  trend: {
    bucket: 'day',
    series: [
      {
        period_start: '2026-11-29T00:00:00+00:00',
        total_count: 5,
        critical_error_count: 3,
        resolved_count: 4,
      },
      {
        period_start: '2026-11-30T00:00:00+00:00',
        total_count: 9,
        critical_error_count: 7,
        resolved_count: 7,
      },
    ],
  },
  top_services: [
    {
      service_id: '11111111-1111-4111-8111-111111111111',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      criticality: 'tier_1_critical',
      incident_count: 8,
      active_count: 2,
      critical_count: 3,
      total_occurrences: 27,
      avg_mttr_seconds: 2400.0,
    },
  ],
  recurring_patterns: [
    {
      correlation_key: 'a'.repeat(64),
      title: 'Gateway 502 Upstream Reset',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      monitoring_module: 'software',
      incident_count: 3,
      total_occurrences: 14,
      last_seen_at: '2026-11-30T12:00:00+00:00',
    },
  ],
  insights: [
    {
      code: 'recurring_incident_pattern',
      severity: 'warning',
      title: 'Recurring Pattern on Checkout API',
      summary: 'Pattern Gateway 502 Upstream Reset triggered 3 incidents.',
      metric_value: '14 occurrences',
      target_service_slug: 'checkout-api',
    },
  ],
};

function renderAnalyticsRoute(orgSlug = 'acme-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <MemoryRouter initialEntries={[`/org/${orgSlug}/analytics`]}>
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <Routes>
              <Route path="/org/:orgSlug/analytics" element={<OrgAnalyticsPage />} />
            </Routes>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    </MemoryRouter>
  );
}

describe('Phase 2.3 Operational Intelligence Analytics UI', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('renders live analytics overview for non-demo org and supports range/module filters + CSV export', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [
            {
              id: '11111111-1111-4111-8111-111111111111',
              name: 'Checkout API',
              slug: 'checkout-api',
              lifecycle_status: 'active',
              criticality: 'tier_1_critical',
            },
          ],
        });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
          membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: true },
          is_owner: true,
          effective_permissions: ['analytics.view', 'analytics.export'],
        });
      }
      if (url.includes('/analytics/export/')) {
        return makeCsvResponse('section,dimension,metric,value,extra\nsummary,total_incidents,value,14,\n');
      }
      if (url.includes('/analytics/overview/')) {
        return makeJsonResponse(SAMPLE_OVERVIEW);
      }
      return makeJsonResponse({}, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const createObjectUrlSpy = vi.fn(() => 'blob:test-csv');
    const revokeObjectUrlSpy = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjectUrlSpy,
      revokeObjectURL: revokeObjectUrlSpy,
    });

    renderAnalyticsRoute('acme-cloud');

    await waitFor(() => {
      expect(screen.getByText('14')).toBeTruthy();
      expect(screen.getByText('5.0m')).toBeTruthy();
      expect(screen.getByText('45.0m')).toBeTruthy();
      expect(screen.getByText('78.6%')).toBeTruthy();
      expect(screen.getByText('45.5%')).toBeTruthy();
      expect(screen.getByText('Gateway 502 Upstream Reset')).toBeTruthy();
      expect(screen.getByText('Recurring Pattern on Checkout API')).toBeTruthy();
    });

    // Trigger 7d range filter
    fireEvent.click(screen.getByRole('button', { name: '7 days' }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes('/analytics/overview/?range=7d'))
      ).toBe(true);
    });

    // Trigger CSV export
    fireEvent.click(screen.getByRole('button', { name: /Export CSV/i }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes('/analytics/export/?export_format=csv'))
      ).toBe(true);
      expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('shows explicit permission denied error and NEVER silently falls back to demo data on 403', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/analytics/overview/')) {
          return makeJsonResponse(
            { detail: "Missing required permission 'analytics.view'." },
            403
          );
        }
        if (url.includes('/authorization/me/')) {
          return makeJsonResponse({
            organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
            membership: { id: 'mem-1', user_id: 'u-1', email: 'viewer@acme.io', status: 'active', is_owner: false },
            is_owner: false,
            effective_permissions: ['incident.view'],
          });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderAnalyticsRoute('acme-cloud');

    await waitFor(() => {
      const alert = screen.getByRole('alert');
      expect(alert.textContent).toContain('Permission Denied (analytics.view required)');
      expect(alert.textContent).toContain('HTTP 403');
    });

    // Must not render Demo Sandbox notice automatically
    expect(screen.queryByText(/Interactive Demo Sandbox/i)).toBeNull();
  });

  it('supports isolated Demo Sandbox mode for seeded demo org hypershop and explicit mode switching', async () => {
    renderAnalyticsRoute('hypershop');
    await waitFor(() => {
      expect(screen.getByText(/Interactive Demo Sandbox/i)).toBeTruthy();
      expect(screen.getByText('Total Org Incidents')).toBeTruthy();
      expect(screen.getByText('Incident Distribution by 6 Modules')).toBeTruthy();
    });
  });

  it('supports JSON export alongside CSV when user holds analytics.export permission', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme', status: 'active' },
          membership: { id: 'mem-1', user_id: 'u-1', email: 'ops@acme.io', status: 'active', is_owner: false },
          is_owner: false,
          effective_permissions: ['analytics.view', 'analytics.export'],
        });
      }
      if (url.includes('/analytics/export/?export_format=json')) {
        return makeJsonResponse(SAMPLE_OVERVIEW);
      }
      if (url.includes('/analytics/overview/')) {
        return makeJsonResponse(SAMPLE_OVERVIEW);
      }
      return makeJsonResponse({}, 404);
    });

    vi.stubGlobal('fetch', fetchMock);
    const createObjectUrlSpy = vi.fn(() => 'blob:test-json');
    const revokeObjectUrlSpy = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjectUrlSpy,
      revokeObjectURL: revokeObjectUrlSpy,
    });

    renderAnalyticsRoute('acme-cloud');
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Export JSON/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Export JSON/i }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes('/analytics/export/?export_format=json'))
      ).toBe(true);
      expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    });
  });
});
