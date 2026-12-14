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
import { OrgOverviewPage } from '../pages/organization/OrgOverviewAndOnboardingPages';
import type { UnifiedOperationsOverviewDto } from '../services/operationsOverviewApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderOrgOverview(slug = 'meridian-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[`/org/${slug}/overview`]}>
            <Routes>
              <Route path="/org/:orgSlug/overview" element={<OrgOverviewPage />} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SAMPLE_OVERVIEW_24H: UnifiedOperationsOverviewDto = {
  generated_at: '2026-12-12T12:00:00Z',
  range: '24h',
  window_start: '2026-12-11T12:00:00Z',
  window_end: '2026-12-12T12:00:00Z',
  organization: {
    id: '11111111-1111-1111-1111-111111111111',
    slug: 'meridian-cloud',
    name: 'Meridian Cloud',
    status: 'active',
    is_operational: true,
  },
  overall_health: {
    status: 'warning',
    total_services: 3,
    archived_services: 0,
    healthy_services: 2,
    warning_services: 1,
    degraded_services: 0,
    maintenance_services: 0,
    unknown_services: 0,
    critical_services_total: 2,
    critical_services_degraded: 1,
  },
  alerts: {
    total_active: 4,
    active_unacknowledged: 3,
    acknowledged: 1,
    critical_active: 1,
    resolved_in_window: 5,
    recent_active: [
      {
        id: 'alt-1',
        title: 'Checkout latency spike > 400ms',
        severity: 'high',
        status: 'open',
        service_id: 'svc-1',
        service_name: 'Payments API',
        service_slug: 'payments-api',
        environment_id: 'env-1',
        environment_slug: 'prod',
        occurrence_count: 7,
        first_detected_at: '2026-12-12T11:20:00Z',
        last_detected_at: '2026-12-12T11:55:00Z',
      },
    ],
  },
  incidents: {
    total_active: 2,
    open: 1,
    acknowledged: 1,
    investigating: 0,
    critical_open: 1,
    resolved_or_closed_in_window: 3,
    recent_active: [
      {
        id: 'inc-1',
        title: 'Elevated timeout errors in eu-west checkout',
        severity: 'critical',
        status: 'open',
        service_id: 'svc-1',
        service_name: 'Payments API',
        service_slug: 'payments-api',
        environment_id: 'env-1',
        environment_slug: 'prod',
        occurrence_count: 14,
        first_detected_at: '2026-12-12T11:15:00Z',
        last_alert_at: '2026-12-12T11:55:00Z',
        updated_at: '2026-12-12T11:56:00Z',
      },
    ],
  },
  telemetry: {
    log_events_count: 1200,
    error_log_events_count: 51,
    error_rate_pct: 4.25,
    metric_points_count: 840,
    latency_avg_ms: 124.5,
    latency_p95_ms: 410.0,
    latency_sample_count: 320,
    latency_source: 'metrics',
  },
  slos: {
    availability_pct: 99.4,
    availability_source: 'slos',
    total_active: 2,
    healthy: 1,
    warning: 1,
    breaching: 0,
    no_data: 0,
  },
  dependencies: {
    total_active: 1,
    healthy_edges: 0,
    impacted_edges: 1,
    edges: [
      {
        id: 'dep-1',
        source_service_id: 'svc-1',
        source_service_name: 'Payments API',
        source_service_slug: 'payments-api',
        source_health_status: 'warning',
        target_service_id: 'svc-2',
        target_service_name: 'Billing Worker',
        target_service_slug: 'billing-worker',
        target_health_status: 'healthy',
        dependency_type: 'runtime',
        protocol: 'grpc',
        is_impacted: true,
      },
    ],
  },
  services: [
    {
      id: 'svc-1',
      name: 'Payments API',
      slug: 'payments-api',
      service_type: 'api',
      criticality: 'tier_1_critical',
      lifecycle_status: 'active',
      owner_team_name: 'Core Checkout',
      health_status: 'warning',
      has_monitoring_data: true,
      health_reasons: ['1 open critical incident affecting prod'],
      active_incidents_count: 2,
      active_alerts_count: 3,
      slo_count: 1,
      breaching_slo_count: 0,
      error_rate_pct: 4.25,
      log_events_window: 950,
    },
    {
      id: 'svc-2',
      name: 'Billing Worker',
      slug: 'billing-worker',
      service_type: 'worker',
      criticality: 'tier_2_important',
      lifecycle_status: 'active',
      owner_team_name: 'Ledger',
      health_status: 'healthy',
      has_monitoring_data: true,
      health_reasons: ['Telemetry within thresholds'],
      active_incidents_count: 0,
      active_alerts_count: 1,
      slo_count: 1,
      breaching_slo_count: 0,
      error_rate_pct: 0.0,
      log_events_window: 250,
    },
  ],
  recent_events: [
    {
      id: 'ev-1',
      source: 'incident_timeline',
      event_type: 'incident.opened',
      severity: 'critical',
      summary: 'Elevated timeout errors in eu-west checkout triggered from rule payments-p95',
      service_id: 'svc-1',
      service_name: 'Payments API',
      service_slug: 'payments-api',
      environment_slug: 'prod',
      related_incident_id: 'inc-1',
      related_alert_id: 'alt-1',
      occurred_at: '2026-12-12T11:15:00Z',
    },
  ],
  permissions: {
    software_module_active: true,
    services_visible: true,
    alerts_visible: true,
    incidents_visible: true,
    telemetry_logs_visible: true,
    telemetry_metrics_visible: true,
    slos_visible: true,
    dependencies_visible: true,
  },
};

describe('Phase 4 Unified Operations Dashboard', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('renders real unified operations KPIs, queues, dependencies, and refetches on range switch', async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes('range=7d')) {
        return makeJsonResponse({
          overview: {
            ...SAMPLE_OVERVIEW_24H,
            range: '7d',
            telemetry: {
              ...SAMPLE_OVERVIEW_24H.telemetry,
              error_rate_pct: 2.1,
              latency_avg_ms: 98.2,
              latency_p95_ms: 280.0,
            },
          },
        });
      }
      return makeJsonResponse({ overview: SAMPLE_OVERVIEW_24H });
    });

    renderOrgOverview('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText('OPERATIONAL WARNING')).toBeTruthy();
      expect(screen.getByText(/2\/3 services healthy/i)).toBeTruthy();
      expect(screen.getByText('4.25%')).toBeTruthy();
      expect(screen.getByText(/avg 124\.5ms · p95 410ms/i)).toBeTruthy();
      expect(screen.getByText('99.4%')).toBeTruthy();
      expect(screen.getByText('Elevated timeout errors in eu-west checkout')).toBeTruthy();
      expect(screen.getByText('Checkout latency spike > 400ms')).toBeTruthy();
      expect(screen.getByText('IMPACTED')).toBeTruthy();
      expect(screen.getByText('incident.opened')).toBeTruthy();
    });

    expect(
      requestedUrls.some((u) => u.includes('/api/v1/organizations/meridian-cloud/operations/overview/?range=24h'))
    ).toBe(true);

    // Switch time range to 7d
    fireEvent.click(screen.getByRole('button', { name: '7d' }));

    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes('/api/v1/organizations/meridian-cloud/operations/overview/?range=7d'))
      ).toBe(true);
      expect(screen.getByText('2.1%')).toBeTruthy();
      expect(screen.getByText(/avg 98\.2ms · p95 280ms/i)).toBeTruthy();
    });
  });

  it('renders honest null dashes on empty telemetry and explicit RBAC permission lock notices when restricted', async () => {
    const restrictedOverview: UnifiedOperationsOverviewDto = {
      ...SAMPLE_OVERVIEW_24H,
      overall_health: {
        status: 'no_data',
        total_services: 0,
        archived_services: 0,
        healthy_services: 0,
        warning_services: 0,
        degraded_services: 0,
        maintenance_services: 0,
        unknown_services: 0,
        critical_services_total: 0,
        critical_services_degraded: 0,
      },
      alerts: {
        total_active: 0,
        active_unacknowledged: 0,
        acknowledged: 0,
        critical_active: 0,
        resolved_in_window: 0,
        recent_active: [],
      },
      incidents: {
        total_active: 0,
        open: 0,
        acknowledged: 0,
        investigating: 0,
        critical_open: 0,
        resolved_or_closed_in_window: 0,
        recent_active: [],
      },
      telemetry: {
        log_events_count: 0,
        error_log_events_count: 0,
        error_rate_pct: null,
        metric_points_count: 0,
        latency_avg_ms: null,
        latency_p95_ms: null,
        latency_sample_count: 0,
        latency_source: 'none',
      },
      slos: {
        availability_pct: null,
        availability_source: 'none',
        total_active: 0,
        healthy: 0,
        warning: 0,
        breaching: 0,
        no_data: 0,
      },
      dependencies: {
        total_active: 0,
        healthy_edges: 0,
        impacted_edges: 0,
        edges: [],
      },
      services: [],
      recent_events: [],
      permissions: {
        software_module_active: false,
        services_visible: true,
        alerts_visible: false,
        incidents_visible: false,
        telemetry_logs_visible: false,
        telemetry_metrics_visible: false,
        slos_visible: false,
        dependencies_visible: false,
      },
    };

    const maskedActiveOrgOverview: UnifiedOperationsOverviewDto = {
      ...restrictedOverview,
      permissions: {
        software_module_active: true,
        services_visible: false,
        alerts_visible: false,
        incidents_visible: false,
        telemetry_logs_visible: false,
        telemetry_metrics_visible: false,
        slos_visible: false,
        dependencies_visible: false,
      },
    };

    let callCount = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      callCount += 1;
      if (callCount === 1) {
        return makeJsonResponse({ overview: restrictedOverview });
      }
      return makeJsonResponse({ overview: maskedActiveOrgOverview });
    });

    renderOrgOverview('meridian-cloud');

    // First render: software module inactive -> honest null dashes + onboarding banner
    await waitFor(() => {
      expect(screen.getByText('AWAITING TELEMETRY & SERVICES')).toBeTruthy();
      expect(screen.getByText('Software Monitoring Module Not Yet Activated')).toBeTruthy();
      expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
      expect(screen.getByText(/latency: —/i)).toBeTruthy();
    });

    // Second render: module active, viewer lacks resource permissions -> explicit lock cards
    fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));

    await waitFor(() => {
      expect(screen.getByText('Requires incident.view permission')).toBeTruthy();
      expect(screen.getByText('Requires alerts.view permission')).toBeTruthy();
      expect(screen.getByText('Requires slo.view permission')).toBeTruthy();
      expect(screen.getByText('Service Visibility Restricted')).toBeTruthy();
      expect(screen.getByText('Dependencies Restricted')).toBeTruthy();
    });
  });

  it('surfaces backend 403/401 errors via LiveBackendErrorGate without silent Demo Sandbox fallback', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      makeJsonResponse({ detail: 'Permission organization.view is required.' }, 403)
    );

    renderOrgOverview('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText(/Permission organization\.view is required/i)).toBeTruthy();
      expect(screen.queryByText(/Operational command view \(Demo Sandbox\)/i)).toBeNull();
    });

    // Explicit switch to Demo Sandbox works when chosen by operator
    fireEvent.click(screen.getAllByRole('button', { name: /Demo Sandbox/i })[0]);

    await waitFor(() => {
      expect(screen.getByText(/Operational command view \(Demo Sandbox\)/i)).toBeTruthy();
    });
  });

  it('renders Phase 4.3 incident intelligence velocity, trends, affected services, postmortem counts, and linked alert/postmortem links', async () => {
    const phase43Overview: UnifiedOperationsOverviewDto = {
      ...SAMPLE_OVERVIEW_24H,
      alerts: {
        ...SAMPLE_OVERVIEW_24H.alerts,
        recent_active: [
          {
            ...SAMPLE_OVERVIEW_24H.alerts.recent_active[0],
            linked_incident_id: 'inc-1',
            linked_incident_title: 'Elevated timeout errors in eu-west checkout',
          },
        ],
      },
      incidents: {
        ...SAMPLE_OVERVIEW_24H.incidents,
        unacknowledged_incidents: 1,
        mtta_minutes: 4.5,
        mtta_sample_count: 6,
        mttr_minutes: 32.25,
        mttr_sample_count: 4,
        severity_distribution: {
          critical: 1,
          error: 1,
          warning: 0,
          info: 0,
          debug: 0,
        },
        trends: [
          {
            bucket_start: '2026-12-12T10:00:00Z',
            bucket_end: '2026-12-12T11:00:00Z',
            label: '10:00',
            created_count: 2,
            resolved_count: 1,
          },
          {
            bucket_start: '2026-12-12T11:00:00Z',
            bucket_end: '2026-12-12T12:00:00Z',
            label: '11:00',
            created_count: 1,
            resolved_count: 2,
          },
        ],
        affected_services_summary: [
          {
            service_id: 'svc-1',
            service_name: 'Payments API',
            service_slug: 'payments-api',
            active_incidents_count: 2,
            impacted_incidents_count: 3,
            critical_incidents_count: 1,
          },
        ],
        postmortem_summary: {
          total_reviews: 4,
          draft: 1,
          in_review: 1,
          published: 2,
        },
        recent_active: [
          {
            ...SAMPLE_OVERVIEW_24H.incidents.recent_active[0],
            priority: 'P1',
            postmortem_status: 'in_review',
          },
        ],
      },
    };

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      makeJsonResponse({ overview: phase43Overview })
    );

    renderOrgOverview('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText('Incident Response Velocity')).toBeTruthy();
      expect(screen.getByText('4.5m')).toBeTruthy();
      expect(screen.getByText('6 acked samples')).toBeTruthy();
      expect(screen.getByText('32.25m')).toBeTruthy();
      expect(screen.getByText('4 resolved samples')).toBeTruthy();
      expect(screen.getByText('1 unacked')).toBeTruthy();
      expect(screen.getByText('pub 2 · rev 1 · draft 1')).toBeTruthy();
      expect(screen.getByText('P1')).toBeTruthy();
      expect(screen.getByText('PIR:in_review')).toBeTruthy();
      expect(screen.getByText('10:00')).toBeTruthy();
      expect(screen.getByText('11:00')).toBeTruthy();
    });

    const pirLink = screen.getByRole('link', { name: 'PIR:in_review' });
    expect(pirLink.getAttribute('href')).toBe('/org/meridian-cloud/incidents/inc-1?tab=postmortem');

    const alertIncidentLink = screen.getAllByRole('link', {
      name: 'Elevated timeout errors in eu-west checkout',
    });
    expect(alertIncidentLink.length).toBe(2);
  });
});
