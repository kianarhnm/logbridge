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
import { OrgChangesPage } from '../pages/organization/OrgChangesPage';
import type {
  ChangeDetailDto,
  ChangeImpactAnalysisDto,
  ChangeIncidentLinkDto,
  ChangeSummaryDto,
} from '../services/changeImpactApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderChanges(initialEntry = '/org/live-acme-prod/changes', lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/org/:orgSlug/changes" element={<OrgChangesPage />} />
              <Route path="/org/:orgSlug/changes/:changeId" element={<OrgChangesPage />} />
              <Route path="/org/:orgSlug/incidents/:incidentId" element={<div>Incident Page</div>} />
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
    organization: 'org-live-1',
    name: 'Payments API',
    slug: 'payments-api',
    service_type: 'api',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
  },
];

const SAMPLE_ENVS = [
  {
    id: 'env-prod',
    organization: 'org-live-1',
    service: 'svc-1',
    name: 'Production',
    slug: 'production',
    environment_type: 'production',
    is_restricted: false,
    lifecycle_status: 'active',
  },
];

const SAMPLE_MEMBERS = [
  {
    id: 'mem-1',
    user_id: 'usr-1',
    email: 'owner@acme.example',
    status: 'active',
    is_owner: true,
    joined_at: '2026-01-01T00:00:00Z',
    created_at: '2026-01-01T00:00:00Z',
  },
];

const SAMPLE_INCIDENTS = [
  {
    id: 'inc-1',
    organization: 'org-live-1',
    service: 'svc-1',
    service_name: 'Payments API',
    service_slug: 'payments-api',
    environment: 'env-prod',
    environment_name: 'Production',
    environment_slug: 'production',
    monitoring_module: 'software',
    title: 'Checkout 5xx Surge',
    description: 'Elevated 500 responses',
    severity: 'critical',
    priority: 'P1',
    status: 'investigating',
    first_detected_at: '2026-12-16T10:08:00Z',
    last_alert_at: '2026-12-16T10:09:00Z',
  },
  {
    id: 'inc-2',
    organization: 'org-live-1',
    service: 'svc-1',
    service_name: 'Payments API',
    service_slug: 'payments-api',
    environment: 'env-prod',
    environment_name: 'Production',
    environment_slug: 'production',
    monitoring_module: 'software',
    title: 'Webhook Timeout Spike',
    description: 'Delayed partner callbacks',
    severity: 'warning',
    priority: 'P3',
    status: 'open',
    first_detected_at: '2026-12-16T10:12:00Z',
    last_alert_at: '2026-12-16T10:12:00Z',
  },
];

const SAMPLE_ANALYSIS: ChangeImpactAnalysisDto = {
  id: 'ana-1',
  change_event_id: 'chg-1',
  created_at: '2026-12-16T11:05:00Z',
  analyzed_by: { id: 'usr-1', email: 'owner@acme.example' },
  baseline_window_minutes: 60,
  post_window_minutes: 60,
  baseline_start: '2026-12-16T09:00:00Z',
  baseline_end: '2026-12-16T10:00:00Z',
  post_start: '2026-12-16T10:00:00Z',
  post_end: '2026-12-16T11:05:00Z',
  association_level: 'strongly_associated',
  confidence_score: 0.84,
  summary: 'Strongly associated (non-causal): 3 signal dimensions degraded after the change started.',
  has_sufficient_telemetry: true,
  redacted_for_scope: false,
  direct_services_count: 1,
  dependent_services_count: 1,
  alerts_count: 1,
  incidents_count: 1,
  slo_regressions_count: 1,
  degraded_dimensions: ['alerts', 'error_rate', 'incidents', 'slos'],
  direct_services: [
    {
      service_id: 'svc-1',
      name: 'Payments API',
      slug: 'payments-api',
      service_type: 'api',
      criticality: 'tier_1_critical',
      health_status: 'warning',
      has_monitoring_data: true,
      relationship: 'direct',
      hop_depth: 0,
    },
  ],
  dependent_services: [
    {
      service_id: 'svc-2',
      name: 'Orders Frontend',
      slug: 'orders-frontend',
      service_type: 'web',
      criticality: 'tier_1_critical',
      health_status: 'warning',
      has_monitoring_data: true,
      relationship: 'direct_dependent',
      hop_depth: 1,
      dependency_type: 'hard',
      protocol: 'https',
      via_service_id: 'svc-1',
    },
  ],
  upstream_services: [],
  dependency_edges: [
    {
      id: 'edge-1',
      source_service_id: 'svc-2',
      source_service_slug: 'orders-frontend',
      source_service_name: 'Orders Frontend',
      target_service_id: 'svc-1',
      target_service_slug: 'payments-api',
      target_service_name: 'Payments API',
      dependency_type: 'hard',
      protocol: 'https',
      direction: 'dependent',
      hop_depth: 1,
    },
  ],
  telemetry_comparison: {
    status: 'evaluated',
    analyzed_environment_count: 1,
    error_rate_pct: {
      status: 'comparable',
      unit: '%',
      baseline: 0.2,
      post: 7.4,
      delta: 7.2,
      delta_pct: 3600,
      direction: 'degraded',
      baseline_status: 'available',
      post_status: 'available',
      baseline_source: 'logs',
      post_source: 'logs',
      note: '',
    },
    availability_pct: {
      status: 'comparable',
      unit: '%',
      baseline: 99.8,
      post: 92.6,
      delta: -7.2,
      delta_pct: -7.21,
      direction: 'degraded',
      baseline_status: 'available',
      post_status: 'available',
      baseline_source: 'derived_from_logs',
      post_source: 'derived_from_logs',
      note: 'Derived as 100% minus observed error rate when error rate is available.',
    },
    latency_p95_ms: {
      status: 'comparable',
      unit: 'ms',
      baseline: 120,
      post: 140,
      delta: 20,
      delta_pct: 16.67,
      direction: 'degraded',
      baseline_status: 'available',
      post_status: 'available',
      baseline_source: 'metrics',
      post_source: 'metrics',
      note: '',
    },
    traffic_count: {
      status: 'comparable',
      unit: 'events',
      baseline: 5000,
      post: 5100,
      delta: 100,
      delta_pct: 2,
      direction: 'increased',
      baseline_status: 'available',
      post_status: 'available',
      baseline_source: 'metrics',
      post_source: 'metrics',
      note: '',
    },
  },
  alerts: [
    {
      id: 'alt-1',
      title: 'Payments 5xx Critical',
      severity: 'critical',
      status: 'open',
      service_id: 'svc-1',
      service_slug: 'payments-api',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_slug: 'production',
      occurrence_count: 9,
      detected_at: '2026-12-16T10:06:00Z',
      last_detected_at: '2026-12-16T10:09:00Z',
      impact_scope: 'direct',
      hop_depth: 0,
    },
  ],
  incidents: [
    {
      id: 'inc-1',
      title: 'Checkout 5xx Surge',
      severity: 'critical',
      priority: 'P1',
      status: 'investigating',
      service_id: 'svc-1',
      service_slug: 'payments-api',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_slug: 'production',
      first_detected_at: '2026-12-16T10:08:00Z',
      impact_scope: 'direct',
      hop_depth: 0,
      explicitly_linked: true,
      relationship_label: 'strongly_associated',
      rationale: 'Started right after deploy.',
    },
  ],
  slo_impacts: [
    {
      slo_id: 'slo-1',
      slo_name: 'Payments Availability 99.9%',
      sli_type: 'availability',
      target_pct: 99.9,
      service_id: 'svc-1',
      service_slug: 'payments-api',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_slug: 'production',
      impact_scope: 'direct',
      baseline_status: 'healthy',
      post_status: 'breaching',
      baseline_sli_value: 99.95,
      post_sli_value: 98.4,
      sli_delta: -1.55,
      baseline_consumed_budget_pct: 10,
      post_consumed_budget_pct: 48,
      budget_consumed_delta_pct: 38,
      post_evaluated_at: '2026-12-16T10:15:00Z',
      regressed: true,
    },
  ],
  concurrent_changes: [],
  timeline: [
    {
      kind: 'change_started',
      timestamp: '2026-12-16T10:00:00Z',
      title: 'Change started: Deploy Payments API v4.2.0',
      detail: 'deployment (completed)',
      service_id: null,
      environment_id: null,
      required_permission: null,
      entity_id: 'chg-1',
    },
  ],
  observed_facts: [
    {
      code: 'error_rate_observed',
      message: 'Observed error rate moved from 0.2% to 7.4%.',
      source: 'telemetry',
      service_id: null,
      service_slug: null,
      environment_id: null,
      required_permission: 'telemetry',
      timestamp: null,
    },
  ],
  temporal_correlations: [
    {
      code: 'error_rate_increase_post_change',
      message: 'Error rate increased by +7.20 pp within post-change window.',
      source: 'telemetry',
      service_id: null,
      service_slug: null,
      environment_id: null,
      required_permission: 'telemetry',
      timestamp: null,
    },
  ],
  potential_relationships: [
    {
      code: 'hard_dependency_exposure',
      message: '1 downstream service declares a hard dependency.',
      source: 'dependencies',
      service_id: null,
      service_slug: null,
      environment_id: null,
      required_permission: null,
      timestamp: null,
    },
  ],
  unverified_hypotheses: [
    {
      code: 'correlation_not_causation',
      message: 'Temporal overlap does not prove causation.',
      source: 'methodology',
      service_id: null,
      service_slug: null,
      environment_id: null,
      required_permission: null,
      timestamp: null,
    },
  ],
  limitations: ['Deterministic rule-based comparison only.'],
};

const SAMPLE_LINK: ChangeIncidentLinkDto = {
  id: 'lnk-1',
  change_event_id: 'chg-1',
  incident_id: 'inc-1',
  incident_title: 'Checkout 5xx Surge',
  incident_status: 'investigating',
  incident_severity: 'critical',
  incident_priority: 'P1',
  service_id: 'svc-1',
  service_slug: 'payments-api',
  service_name: 'Payments API',
  environment_id: 'env-prod',
  environment_slug: 'production',
  first_detected_at: '2026-12-16T10:08:00Z',
  relationship_label: 'strongly_associated',
  rationale: 'Started right after deploy.',
  linked_by: { id: 'usr-1', email: 'owner@acme.example' },
  linked_at: '2026-12-16T10:10:00Z',
};

const SAMPLE_SUMMARY: ChangeSummaryDto = {
  id: 'chg-1',
  title: 'Deploy Payments API v4.2.0',
  change_type: 'deployment',
  status: 'completed',
  environment_type: 'production',
  started_at: '2026-12-16T10:00:00Z',
  completed_at: '2026-12-16T10:05:00Z',
  rolled_back_at: null,
  initiator: { id: 'usr-1', email: 'owner@acme.example' },
  initiator_membership_id: 'mem-1',
  initiator_label: '',
  release_identifier: 'v4.2.0',
  affected_services: [
    {
      id: 'as-1',
      service_id: 'svc-1',
      service_name: 'Payments API',
      service_slug: 'payments-api',
      environment_id: 'env-prod',
      environment_name: 'Production',
      environment_slug: 'production',
      environment_type: 'production',
    },
  ],
  hidden_services_count: 0,
  linked_incidents_count: 1,
  analyses_count: 1,
  latest_analysis: {
    id: 'ana-1',
    created_at: '2026-12-16T11:05:00Z',
    association_level: 'strongly_associated',
    confidence_score: 0.84,
    redacted_for_scope: false,
    alerts_count: 1,
    incidents_count: 1,
    slo_regressions_count: 1,
    dependent_services_count: 1,
  },
  created_at: '2026-12-16T10:00:00Z',
  updated_at: '2026-12-16T10:05:00Z',
};

const SAMPLE_DETAIL: ChangeDetailDto = {
  ...SAMPLE_SUMMARY,
  description: 'Roll out payment retry logic.',
  rollback_plan: 'Helm rollback payments-api 41',
  rollback_reference: 'v4.1.9',
  metadata: {},
  created_by: { id: 'usr-1', email: 'owner@acme.example' },
  updated_by: { id: 'usr-1', email: 'owner@acme.example' },
  linked_incidents: [SAMPLE_LINK],
  latest_analysis: SAMPLE_ANALYSIS,
  analysis_history: [
    {
      id: 'ana-1',
      created_at: '2026-12-16T11:05:00Z',
      analyzed_by: { id: 'usr-1', email: 'owner@acme.example' },
      baseline_window_minutes: 60,
      post_window_minutes: 60,
      association_level: 'strongly_associated',
      confidence_score: 0.84,
      redacted_for_scope: false,
      alerts_count: 1,
      incidents_count: 1,
      slo_regressions_count: 1,
    },
  ],
  capabilities: {
    can_update: true,
    can_analyze: true,
    can_link_incident: true,
  },
};

const OWNER_AUTH_ME = {
  organization: { id: 'org-live-1', slug: 'live-acme-prod', name: 'Acme Prod', status: 'active' },
  membership: { id: 'mem-1', status: 'active', is_owner: true },
  is_owner: true,
  effective_permissions: [
    'change.view',
    'change.create',
    'change.update',
    'change.analyze',
    'change.link_incident',
  ],
};

function installStandardFetch(overrides?: {
  authMe?: unknown;
  detail?: ChangeDetailDto;
  listResponse?: (url: string) => Response;
  onPostChange?: (body: unknown) => Response;
  onAnalyze?: (body: unknown) => Response;
  onLinkIncident?: (body: unknown) => Response;
  onUnlinkIncident?: (url: string) => Response;
}) {
  const calls: Array<{ url: string; method: string; body: string | null }> = [];
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init?.method || 'GET').toUpperCase();
    const body = typeof init?.body === 'string' ? init.body : null;
    calls.push({ url, method, body });

    if (url.includes('/api/v1/auth/csrf/')) {
      return makeJsonResponse({ csrfToken: 'test-csrf-token' });
    }
    if (url.includes('/authorization/me/')) {
      return makeJsonResponse(overrides?.authMe ?? OWNER_AUTH_ME);
    }
    if (url.includes('/services/svc-1/environments/')) {
      return makeJsonResponse({ results: SAMPLE_ENVS });
    }
    if (url.includes('/services/')) {
      return makeJsonResponse({ results: SAMPLE_SERVICES });
    }
    if (url.includes('/members/')) {
      return makeJsonResponse({ results: SAMPLE_MEMBERS });
    }
    if (url.includes('/changes/chg-1/incidents/inc-1/') && method === 'DELETE') {
      return overrides?.onUnlinkIncident
        ? overrides.onUnlinkIncident(url)
        : new Response(null, { status: 204 });
    }
    if (url.includes('/changes/chg-1/incidents/') && method === 'POST') {
      const parsed = body ? JSON.parse(body) : {};
      return overrides?.onLinkIncident
        ? overrides.onLinkIncident(parsed)
        : makeJsonResponse(
            {
              ...SAMPLE_LINK,
              id: 'lnk-2',
              incident_id: 'inc-2',
              incident_title: 'Webhook Timeout Spike',
              incident_priority: 'P3',
              incident_severity: 'warning',
              incident_status: 'open',
              relationship_label: parsed.relationship_label || 'potentially_related',
              rationale: parsed.rationale || '',
            },
            201
          );
    }
    if (url.includes('/changes/chg-1/analyze/') && method === 'POST') {
      const parsed = body ? JSON.parse(body) : {};
      return overrides?.onAnalyze
        ? overrides.onAnalyze(parsed)
        : makeJsonResponse({ ...SAMPLE_ANALYSIS, id: 'ana-2' }, 201);
    }
    if (url.includes('/changes/chg-1/')) {
      return makeJsonResponse(overrides?.detail ?? SAMPLE_DETAIL);
    }
    if (url.includes('/changes/') && method === 'POST') {
      const parsed = body ? JSON.parse(body) : {};
      return overrides?.onPostChange
        ? overrides.onPostChange(parsed)
        : makeJsonResponse({ ...SAMPLE_DETAIL, id: 'chg-new', title: parsed.title }, 201);
    }
    if (url.includes('/changes/')) {
      return overrides?.listResponse
        ? overrides.listResponse(url)
        : makeJsonResponse({ count: 1, next: null, previous: null, results: [SAMPLE_SUMMARY] });
    }
    if (url.includes('/incidents/')) {
      return makeJsonResponse({ count: SAMPLE_INCIDENTS.length, next: null, previous: null, results: SAMPLE_INCIDENTS });
    }
    return makeJsonResponse({});
  });
  return { spy, calls };
}

describe('Change Impact Analysis UI', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders registry from Live API, forwards filters, and paginates', async () => {
    const { calls } = installStandardFetch({
      listResponse: () =>
        makeJsonResponse({
          count: 25,
          next: 'http://localhost/api/v1/organizations/live-acme-prod/changes/?page=2',
          previous: null,
          results: [SAMPLE_SUMMARY],
        }),
    });

    renderChanges('/org/live-acme-prod/changes');

    await waitFor(() => {
      expect(screen.getAllByText('Deploy Payments API v4.2.0').length).toBeGreaterThan(0);
    });

    fireEvent.change(screen.getByLabelText('Search changes'), { target: { value: 'v4.2' } });
    fireEvent.change(screen.getByLabelText('Filter by change type'), { target: { value: 'deployment' } });
    fireEvent.change(screen.getByLabelText('Filter by status'), { target: { value: 'completed' } });
    fireEvent.change(screen.getByLabelText('Filter by environment type'), { target: { value: 'production' } });
    fireEvent.change(screen.getByLabelText('Filter by time range'), { target: { value: '7d' } });

    await waitFor(() => {
      expect(
        calls.some(
          (c) =>
            c.url.includes('/changes/') &&
            c.url.includes('search=v4.2') &&
            c.url.includes('change_type=deployment') &&
            c.url.includes('status=completed') &&
            c.url.includes('environment_type=production') &&
            c.url.includes('range=7d')
        )
      ).toBe(true);
    });

    fireEvent.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes('/changes/') && c.url.includes('page=2'))).toBe(true);
    });
  });

  it('displays loading state, 500 error with retry, 401 sign-in gate, and 403 RBAC denied gate without demo fallback', async () => {
    let statusToReturn = 500;
    const { calls } = installStandardFetch({
      listResponse: () => makeJsonResponse({ detail: `Error ${statusToReturn}` }, statusToReturn),
    });

    renderChanges('/org/live-acme-prod/changes');

    expect(screen.getByText(/Loading change events/i)).toBeTruthy();

    await waitFor(() => {
      expect(screen.getByText(/Live Backend Request Failed/i)).toBeTruthy();
    });
    // Strict Live/Demo separation: no Demo Sandbox button on live non-demo org
    expect(screen.queryByText(/Demo Sandbox/i)).toBeNull();

    const prevCount = calls.filter((c) => c.url.includes('/changes/')).length;
    statusToReturn = 401;
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(calls.filter((c) => c.url.includes('/changes/')).length).toBeGreaterThan(prevCount);
      expect(screen.getByText(/Backend Sign-In Required/i)).toBeTruthy();
    });
    expect(screen.queryByText(/Demo Sandbox/i)).toBeNull();

    cleanup();
    statusToReturn = 403;
    renderChanges('/org/live-acme-prod/changes');
    await waitFor(() => {
      expect(screen.getByText(/Access Denied by Organization RBAC/i)).toBeTruthy();
    });
    expect(screen.queryByText(/Demo Sandbox/i)).toBeNull();
  });

  it('displays EmptyState when backend returns no results', async () => {
    installStandardFetch({
      listResponse: () => makeJsonResponse({ count: 0, next: null, previous: null, results: [] }),
    });

    renderChanges('/org/live-acme-prod/changes');

    await waitFor(() => {
      expect(screen.getByText('No Change Events Found')).toBeTruthy();
    });
  });

  it('enforces read-only RBAC hiding mutating buttons and displays redacted-scope notice', async () => {
    installStandardFetch({
      authMe: {
        ...OWNER_AUTH_ME,
        is_owner: false,
        effective_permissions: ['change.view'],
      },
      detail: {
        ...SAMPLE_DETAIL,
        capabilities: { can_update: false, can_analyze: false, can_link_incident: false },
        latest_analysis: {
          ...SAMPLE_ANALYSIS,
          redacted_for_scope: true,
          association_level: 'insufficient_evidence',
          confidence_score: null,
          summary: 'Historical snapshot summary redacted.',
          telemetry_comparison: {
            status: 'redacted',
            analyzed_environment_count: 0,
            reason: 'Telemetry comparison is redacted.',
          },
        },
      },
    });

    renderChanges('/org/live-acme-prod/changes/chg-1');

    await waitFor(() => {
      expect(screen.getByText('Read-Only Viewer')).toBeTruthy();
      expect(screen.getByText(/Snapshot Partially Redacted for Your RBAC Scope/i)).toBeTruthy();
    });

    expect(screen.queryByRole('button', { name: /Register Change/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Edit$/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Re-analyze/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Link Incident/i })).toBeNull();
  });

  it('renders full detail: metadata, rollback, dependency graph, alerts, linked incidents, SLO table, and 4 epistemic buckets', async () => {
    installStandardFetch();

    renderChanges('/org/live-acme-prod/changes/chg-1');

    await waitFor(() => {
      expect(screen.getByText('Helm rollback payments-api 41')).toBeTruthy();
    });

    expect(screen.getByText('Orders Frontend')).toBeTruthy();
    expect(screen.getByText('Payments 5xx Critical')).toBeTruthy();
    expect(screen.getByText('Checkout 5xx Surge')).toBeTruthy();
    expect(screen.getByText('Payments Availability 99.9%')).toBeTruthy();
    expect(screen.getByText('Observed Facts')).toBeTruthy();
    expect(screen.getByText('Temporal Correlations')).toBeTruthy();
    expect(screen.getByText('Potential Relationships')).toBeTruthy();
    expect(screen.getByText('Unverified Hypotheses')).toBeTruthy();
  });

  it('triggers Register Change modal, Re-analyze, Link Incident, and Unlink Incident API calls', async () => {
    let postedChange: Record<string, unknown> | null = null;
    let postedAnalyze: Record<string, unknown> | null = null;
    let postedLink: Record<string, unknown> | null = null;
    let unlinkedUrl: string | null = null;
    const currentDetail: ChangeDetailDto = {
      ...SAMPLE_DETAIL,
      linked_incidents: [SAMPLE_LINK],
    };

    installStandardFetch({
      detail: currentDetail,
      onPostChange: (b) => {
        postedChange = b as Record<string, unknown>;
        currentDetail.title = String(postedChange.title);
        return makeJsonResponse({ ...currentDetail, id: 'chg-1' }, 201);
      },
      onAnalyze: (b) => {
        postedAnalyze = b as Record<string, unknown>;
        return makeJsonResponse({ ...SAMPLE_ANALYSIS, id: 'ana-2', baseline_window_minutes: 120 }, 201);
      },
      onLinkIncident: (b) => {
        postedLink = b as Record<string, unknown>;
        const added: ChangeIncidentLinkDto = {
          ...SAMPLE_LINK,
          id: 'lnk-2',
          incident_id: 'inc-2',
          incident_title: 'Webhook Timeout Spike',
          relationship_label: 'potentially_related',
          rationale: 'Correlated timeout',
        };
        currentDetail.linked_incidents = [added, SAMPLE_LINK];
        currentDetail.linked_incidents_count = 2;
        return makeJsonResponse(added, 201);
      },
      onUnlinkIncident: (url) => {
        unlinkedUrl = url;
        currentDetail.linked_incidents = currentDetail.linked_incidents.filter(
          (l) => !url.includes(`/incidents/${l.incident_id}/`)
        );
        currentDetail.linked_incidents_count = currentDetail.linked_incidents.length;
        return new Response(null, { status: 204 });
      },
    });

    renderChanges('/org/live-acme-prod/changes/chg-1');

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Register Change/i })).toBeTruthy();
    });

    // 1. Register Change
    fireEvent.click(screen.getByRole('button', { name: /Register Change/i }));
    const titleInput = await screen.findByPlaceholderText(/Deploy Checkout API/i);
    fireEvent.change(titleInput, { target: { value: 'Upgrade Redis Cache 7.2' } });
    fireEvent.click(screen.getAllByRole('button', { name: /Register Change/i }).slice(-1)[0]);

    await waitFor(() => {
      expect(postedChange).not.toBeNull();
      expect(postedChange?.title).toBe('Upgrade Redis Cache 7.2');
      expect(screen.queryByPlaceholderText(/Deploy Checkout API/i)).toBeNull();
    });

    // Wait for post-registration refresh to settle before editing the Re-analyze form
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Refresh/i }).querySelector('.animate-spin')).toBeNull();
    });

    // 2. Re-analyze
    const baselineSelect = (await screen.findByLabelText('Baseline window minutes')) as HTMLSelectElement;
    fireEvent.change(baselineSelect, { target: { value: '120' } });
    await waitFor(() => {
      expect(baselineSelect.value).toBe('120');
    });
    fireEvent.click(screen.getByRole('button', { name: /Re-analyze/i }));
    await waitFor(() => {
      expect(postedAnalyze).not.toBeNull();
      expect(postedAnalyze?.baseline_window_minutes).toBe(120);
    });

    // 3. Link Incident
    const incidentSelect = await screen.findByLabelText('Select incident to link');
    fireEvent.change(incidentSelect, { target: { value: 'inc-2' } });
    const evidenceNoteInput = await screen.findByPlaceholderText(/Evidence note/i);
    fireEvent.change(evidenceNoteInput, { target: { value: 'Correlated timeout' } });
    fireEvent.click(screen.getByRole('button', { name: /Link Incident/i }));
    await waitFor(() => {
      expect(postedLink).not.toBeNull();
      expect(postedLink?.incident_id).toBe('inc-2');
    });

    // 4. Unlink Incident (index 1 is inc-1 since inc-2 was prepended)
    const unlinkButtons = await waitFor(() => {
      const btns = screen.getAllByRole('button', { name: /Unlink/i });
      expect(btns.length).toBe(2);
      return btns;
    });
    fireEvent.click(unlinkButtons[1]);
    await waitFor(() => {
      expect(unlinkedUrl).toContain('/changes/chg-1/incidents/inc-1/');
    });
  });

  it('enforces strict Live/Demo separation: locks non-demo org to API, shows isolated demo on known demo org without token', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      makeJsonResponse({ detail: 'Server error' }, 500)
    );

    // Known demo org without bearer token -> isolated demo sandbox, zero API calls
    renderChanges('/org/hypershop/changes');
    await waitFor(() => {
      expect(screen.getByText(/Isolated Demo Sandbox/i)).toBeTruthy();
      expect(screen.getAllByText(/\[Demo Sandbox\] Checkout API v2\.14\.0 Deployment/i).length).toBeGreaterThan(0);
    });
    expect(screen.getByRole('button', { name: /Live Backend API/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Demo Sandbox' })).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();

    // Non-demo org -> strictly Live API, no Demo Sandbox toggle
    cleanup();
    renderChanges('/org/live-acme-prod/changes');
    await waitFor(() => {
      expect(screen.getByText(/Live Backend Request Failed/i)).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: /Demo Sandbox/i })).toBeNull();
    expect(screen.queryByText(/Isolated Demo Sandbox/i)).toBeNull();
  });

  it('supports Persian RTL layout when STORAGE_KEYS.LANG is fa', async () => {
    installStandardFetch();
    renderChanges('/org/live-acme-prod/changes', 'fa');

    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
      expect(screen.getByText('تحلیل اثر تغییرات و همبستگی غیرعلّی')).toBeTruthy();
    });
  });
});
