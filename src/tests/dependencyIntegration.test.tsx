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
import { OrgDependenciesPage } from '../pages/organization/OrgDependenciesPage';
import { STORAGE_KEYS } from '../services/storageService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const TOPOLOGY_PAYLOAD = {
  focus_service_id: null,
  nodes: [
    {
      service_id: 'svc-pay',
      name: 'Payment Gateway',
      slug: 'payment-gateway',
      service_type: 'application',
      criticality: 'tier_1_critical',
      lifecycle_status: 'active',
      owner_team_name: 'Payments',
      health_status: 'degraded',
      has_monitoring_data: true,
      health_reasons: ['1 active incident(s)'],
      active_incidents_count: 1,
      active_alerts_count: 1,
      slo_count: 1,
      breaching_slo_count: 1,
      upstream_count: 0,
      downstream_count: 1,
    },
    {
      service_id: 'svc-chk',
      name: 'Checkout API',
      slug: 'checkout-api',
      service_type: 'application',
      criticality: 'tier_1_critical',
      lifecycle_status: 'active',
      owner_team_name: 'Checkout',
      health_status: 'healthy',
      has_monitoring_data: true,
      health_reasons: ['Recent telemetry ingested with zero active incidents/alerts'],
      active_incidents_count: 0,
      active_alerts_count: 0,
      slo_count: 1,
      breaching_slo_count: 0,
      upstream_count: 1,
      downstream_count: 1,
    },
    {
      service_id: 'svc-web',
      name: 'Web Storefront',
      slug: 'web-storefront',
      service_type: 'frontend',
      criticality: 'tier_2_core',
      lifecycle_status: 'active',
      owner_team_name: null,
      health_status: 'unknown',
      has_monitoring_data: false,
      health_reasons: ['No recent telemetry, evaluated SLOs, or active monitoring integrations available'],
      active_incidents_count: 0,
      active_alerts_count: 0,
      slo_count: 0,
      breaching_slo_count: 0,
      upstream_count: 1,
      downstream_count: 0,
    },
  ],
  edges: [
    {
      id: 'dep-1',
      source_service_id: 'svc-chk',
      source_service_name: 'Checkout API',
      source_service_slug: 'checkout-api',
      target_service_id: 'svc-pay',
      target_service_name: 'Payment Gateway',
      target_service_slug: 'payment-gateway',
      dependency_type: 'hard',
      protocol: 'grpc',
      status: 'active',
      source_mode: 'manual',
      description: 'Payment authorization RPC',
      observed_confidence: null,
      last_observed_at: null,
    },
    {
      id: 'dep-2',
      source_service_id: 'svc-web',
      source_service_name: 'Web Storefront',
      source_service_slug: 'web-storefront',
      target_service_id: 'svc-chk',
      target_service_name: 'Checkout API',
      target_service_slug: 'checkout-api',
      dependency_type: 'hard',
      protocol: 'https',
      status: 'active',
      source_mode: 'observed',
      description: 'Observed from ingested telemetry attributes.',
      observed_confidence: 0.89,
      last_observed_at: '2026-12-01T12:00:00Z',
    },
  ],
  summary: {
    total_services: 3,
    total_edges: 2,
    active_edges: 2,
    inactive_edges: 0,
    manual_edges: 1,
    observed_edges: 1,
    degraded_services: 1,
    unknown_health_services: 1,
  },
};

const DEPENDENCIES_LIST = [
  {
    id: 'dep-1',
    source_service: 'svc-chk',
    source_service_name: 'Checkout API',
    source_service_slug: 'checkout-api',
    target_service: 'svc-pay',
    target_service_name: 'Payment Gateway',
    target_service_slug: 'payment-gateway',
    dependency_type: 'hard',
    protocol: 'grpc',
    status: 'active',
    source_mode: 'manual',
    description: 'Payment authorization RPC',
    metadata: {},
    evidence_summary: {},
    observed_confidence: null,
    last_observed_at: null,
    created_by: 'u-1',
    updated_by: null,
    archived_at: null,
    archived_by: null,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
  },
];

const IMPACT_PAYLOAD = {
  target_service: {
    service_id: 'svc-pay',
    service_name: 'Payment Gateway',
    service_slug: 'payment-gateway',
    service_type: 'application',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
    observed_health_status: 'degraded',
    has_monitoring_data: true,
    health_reasons: ['1 active incident(s)'],
  },
  context_incident: null,
  max_depth: 8,
  direct_dependents: [
    {
      service_id: 'svc-chk',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      service_type: 'application',
      criticality: 'tier_1_critical',
      lifecycle_status: 'active',
      impact_classification: 'direct_dependent',
      hop_distance: 1,
      dependency_type: 'hard',
      protocol: 'grpc',
      source_mode: 'manual',
      observed_health_status: 'healthy',
      has_monitoring_data: true,
      confirmed_degraded: false,
      health_reasons: ['Recent telemetry ingested with zero active incidents/alerts'],
      potential_impact_reason: 'Direct hard dependent of Payment Gateway',
      paths: [
        [
          { service_id: 'svc-chk', service_name: 'Checkout API', service_slug: 'checkout-api' },
          { service_id: 'svc-pay', service_name: 'Payment Gateway', service_slug: 'payment-gateway' },
        ],
      ],
    },
  ],
  inferred_potential_downstream: [
    {
      service_id: 'svc-web',
      service_name: 'Web Storefront',
      service_slug: 'web-storefront',
      service_type: 'frontend',
      criticality: 'tier_2_core',
      lifecycle_status: 'active',
      impact_classification: 'inferred_potential',
      hop_distance: 2,
      dependency_type: 'hard',
      protocol: 'unspecified',
      source_mode: null,
      observed_health_status: 'unknown',
      has_monitoring_data: false,
      confirmed_degraded: false,
      health_reasons: ['No recent telemetry, evaluated SLOs, or active monitoring integrations available'],
      potential_impact_reason: 'Inferred transitive dependent (2 hops) of Payment Gateway',
      paths: [
        [
          { service_id: 'svc-web', service_name: 'Web Storefront', service_slug: 'web-storefront' },
          { service_id: 'svc-chk', service_name: 'Checkout API', service_slug: 'checkout-api' },
          { service_id: 'svc-pay', service_name: 'Payment Gateway', service_slug: 'payment-gateway' },
        ],
      ],
    },
  ],
  upstream_dependencies: [],
  related_incidents: [
    {
      id: 'inc-99',
      title: 'Payment Timeout Spike',
      status: 'open',
      severity: 'critical',
      service_id: 'svc-pay',
      service_name: 'Payment Gateway',
      service_slug: 'payment-gateway',
      environment_slug: 'prod',
      impact_role: 'target_service',
      is_context_incident: false,
      created_at: '2026-12-01T10:00:00Z',
    },
  ],
  related_alerts: [],
  associated_slos: [
    {
      id: 'slo-1',
      name: 'Checkout Availability SLO',
      sli_type: 'availability',
      target_pct: 99.9,
      window_days: 30,
      service_id: 'svc-chk',
      service_name: 'Checkout API',
      service_slug: 'checkout-api',
      environment_slug: 'prod',
      impact_role: 'direct_dependent',
      current_data_status: 'healthy',
      current_sli_value: 99.95,
      remaining_budget_share_pct: 50,
      potentially_at_risk: true,
    },
  ],
  summary: {
    direct_dependent_count: 1,
    inferred_potential_count: 1,
    confirmed_degraded_downstream_count: 0,
    upstream_count: 0,
    degraded_upstream_count: 0,
    related_active_incidents_count: 1,
    related_active_alerts_count: 0,
    associated_slos_count: 1,
    potentially_at_risk_slos_count: 1,
  },
};

function renderDependenciesRoute(orgSlug = 'acme-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <MemoryRouter initialEntries={[`/org/${orgSlug}/dependencies`]}>
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <Routes>
              <Route path="/org/:orgSlug/dependencies" element={<OrgDependenciesPage />} />
            </Routes>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    </MemoryRouter>
  );
}

describe('Service Dependency Mapping & Impact Analysis UI Integration', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('renders topology, honest direct vs inferred impact, and dependency creation/observed flows', async () => {
    let createdCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme Cloud', status: 'active' },
          is_owner: true,
          effective_permissions: [
            'dependency.view',
            'dependency.create',
            'dependency.update',
            'dependency.archive',
            'dependency.analyze',
          ],
        });
      }
      if (url.includes('/dependencies/topology/')) {
        return makeJsonResponse(TOPOLOGY_PAYLOAD);
      }
      if (url.includes('/dependencies/observed/')) {
        return makeJsonResponse({
          telemetry_events_scanned: 12,
          lookback_days: 7,
          min_evidence_count: 3,
          candidates: [
            {
              source_service_id: 'svc-web',
              source_service_name: 'Web Storefront',
              source_service_slug: 'web-storefront',
              target_service_id: 'svc-pay',
              target_service_name: 'Payment Gateway',
              target_service_slug: 'payment-gateway',
              sample_count: 4,
              confidence: 0.85,
              inferred_protocol: 'http',
              matched_attribute_keys: ['peer.service'],
              sample_event_ids: ['e1', 'e2', 'e3', 'e4'],
              first_seen_at: '2026-12-01T10:00:00Z',
              last_seen_at: '2026-12-01T12:00:00Z',
              existing_dependency_id: null,
              existing_source_mode: null,
              existing_status: null,
              would_create_cycle: false,
            },
          ],
          insufficient_evidence: [],
        });
      }
      if (url.includes('/dependencies/impact-analysis/')) {
        return makeJsonResponse(IMPACT_PAYLOAD);
      }
      if (url.endsWith('/dependencies/') && init?.method === 'POST') {
        createdCount += 1;
        return makeJsonResponse({ dependency: DEPENDENCIES_LIST[0] }, 201);
      }
      if (url.includes('/dependencies/')) {
        return makeJsonResponse({ results: DEPENDENCIES_LIST });
      }
      if (url.endsWith('/services/')) {
        return makeJsonResponse({
          results: TOPOLOGY_PAYLOAD.nodes.map((n) => ({
            id: n.service_id,
            name: n.name,
            slug: n.slug,
            lifecycle_status: 'active',
          })),
        });
      }
      return makeJsonResponse({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderDependenciesRoute();

    await waitFor(() => {
      expect(screen.getByLabelText('Service Dependency Topology Graph')).toBeTruthy();
    });

    // Verifies honest health & direct vs inferred downstream separation
    await waitFor(() => {
      expect(screen.getByText('Payment Timeout Spike')).toBeTruthy();
      expect(screen.getByText(/Web Storefront \(2 hops\)/)).toBeTruthy();
      expect(screen.getByText(/Checkout Availability SLO/)).toBeTruthy();
    });

    // Create dependency modal works
    fireEvent.click(screen.getByRole('button', { name: /Add Dependency/i }));
    fireEvent.submit(screen.getByRole('button', { name: /Create Dependency/i }).closest('form')!);
    await waitFor(() => {
      expect(createdCount).toBe(1);
    });

    // Switch to Observed Telemetry tab
    fireEvent.click(screen.getByRole('button', { name: /Observed Telemetry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Events Scanned: 12/)).toBeTruthy();
      expect(screen.getByText(/Promote Edge/)).toBeTruthy();
    });
  });

  it('enforces read-only RBAC hiding mutation buttons and isolates Demo Sandbox mode', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-cloud', name: 'Acme Cloud', status: 'active' },
          is_owner: false,
          effective_permissions: ['dependency.view', 'dependency.analyze'],
        });
      }
      if (url.includes('/dependencies/topology/')) {
        return makeJsonResponse(TOPOLOGY_PAYLOAD);
      }
      if (url.includes('/dependencies/impact-analysis/')) {
        return makeJsonResponse(IMPACT_PAYLOAD);
      }
      if (url.includes('/dependencies/')) {
        return makeJsonResponse({ results: DEPENDENCIES_LIST });
      }
      if (url.endsWith('/services/')) {
        return makeJsonResponse({ results: [] });
      }
      return makeJsonResponse({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderDependenciesRoute();

    await waitFor(() => {
      expect(screen.getByLabelText('Service Dependency Topology Graph')).toBeTruthy();
    });

    expect(screen.queryByRole('button', { name: /Add Dependency/i })).toBeNull();

    // Switch to Demo Sandbox mode
    fireEvent.click(screen.getByRole('button', { name: /Demo Sandbox/i }));
    await waitFor(() => {
      expect(screen.getByText(/Sandbox Focus Service:/i)).toBeTruthy();
    });
  });
});
