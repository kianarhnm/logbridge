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
import { LiveIncidentRelatedChangesPanel } from '../components/changes/LiveIncidentRelatedChangesPanel';
import { PostIncidentReviewChangesSection } from '../components/changes/PostIncidentReviewChangesSection';
import type {
  ChangeImpactAnalysisDto,
  ChangeSummaryDto,
  IncidentRelatedChangeDto,
  IncidentRelatedChangesResponseDto,
} from '../services/changeImpactApiService';

const ORG_SLUG = 'live-acme-prod';
const INCIDENT_ID = '11111111-1111-4111-8111-111111111111';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderWithProviders(ui: React.ReactElement, lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[`/org/${ORG_SLUG}/incidents/${INCIDENT_ID}`]}>
            <Routes>
              <Route path="/org/:orgSlug/incidents/:incidentId" element={ui} />
              <Route path="/org/:orgSlug/changes/:changeId" element={<div>Change Detail Route</div>} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

function buildChange(overrides: Partial<IncidentRelatedChangeDto> = {}): IncidentRelatedChangeDto {
  return {
    id: '22222222-2222-4222-8222-222222222221',
    title: 'Payments API v2.14.0 rollout',
    change_type: 'deployment',
    status: 'completed',
    environment_type: 'production',
    started_at: '2026-12-18T10:00:00Z',
    completed_at: '2026-12-18T10:05:00Z',
    rolled_back_at: null,
    release_identifier: 'v2.14.0',
    initiator: { id: 'usr-1', email: 'release@acme.example' },
    initiator_label: 'release@acme.example',
    affected_services: [
      {
        id: 'cs-1',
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
    association_source: 'explicit_link',
    link_id: 'lnk-1',
    relationship_label: 'potentially_related',
    rationale: 'Deployed shortly before latency alert fired.',
    linked_by: { id: 'usr-2', email: 'sre@acme.example' },
    linked_at: '2026-12-18T10:25:00Z',
    temporal_position: 'before',
    temporal_offset_minutes: -18,
    overlapped_incident_start: false,
    analyses_count: 1,
    latest_analysis: {
      id: 'ana-1',
      created_at: '2026-12-18T10:20:00Z',
      association_level: 'potentially_related',
      confidence_score: 0.64,
      redacted_for_scope: false,
      has_sufficient_telemetry: true,
      alerts_count: 1,
      incidents_count: 1,
      slo_regressions_count: 0,
      dependent_services_count: 1,
    },
    latest_analysis_detail: null,
    can_link: false,
    can_unlink: true,
    ...overrides,
  };
}

function buildAnalysisDetail(
  overrides: Partial<ChangeImpactAnalysisDto> = {}
): ChangeImpactAnalysisDto {
  return {
    id: 'ana-1',
    change_event_id: '22222222-2222-4222-8222-222222222221',
    created_at: '2026-12-18T10:20:00Z',
    analyzed_by: { id: 'usr-2', email: 'sre@acme.example' },
    baseline_window_minutes: 60,
    post_window_minutes: 60,
    baseline_start: '2026-12-18T09:00:00Z',
    baseline_end: '2026-12-18T10:00:00Z',
    post_start: '2026-12-18T10:00:00Z',
    post_end: '2026-12-18T11:05:00Z',
    association_level: 'strongly_associated',
    confidence_score: 0.78,
    summary:
      'Strongly associated (non-causal): error rate and SLO status degraded after the change started. Manual verification is still required.',
    has_sufficient_telemetry: true,
    redacted_for_scope: false,
    direct_services_count: 1,
    dependent_services_count: 1,
    alerts_count: 1,
    incidents_count: 1,
    slo_regressions_count: 1,
    degraded_dimensions: ['error_rate', 'slos'],
    direct_services: [],
    dependent_services: [],
    upstream_services: [],
    dependency_edges: [],
    telemetry_comparison: {
      status: 'evaluated',
      analyzed_environment_count: 1,
      error_rate_pct: {
        status: 'comparable',
        unit: '%',
        baseline: 0.4,
        post: 6.2,
        delta: 5.8,
        delta_pct: 1450,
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
        baseline: 99.6,
        post: 93.8,
        delta: -5.8,
        delta_pct: -5.82,
        direction: 'degraded',
        baseline_status: 'available',
        post_status: 'available',
        baseline_source: 'derived',
        post_source: 'derived',
        note: 'Derived as 100% - error_rate_pct',
      },
      latency_p95_ms: {
        status: 'unavailable',
        unit: 'ms',
        baseline: null,
        post: null,
        delta: null,
        delta_pct: null,
        direction: 'unavailable',
        baseline_status: 'unavailable',
        post_status: 'unavailable',
        baseline_source: 'none',
        post_source: 'none',
        note: '',
      },
      traffic_count: {
        status: 'partial',
        unit: 'req',
        baseline: 1200,
        post: null,
        delta: null,
        delta_pct: null,
        direction: 'unavailable',
        baseline_status: 'available',
        post_status: 'unavailable',
        baseline_source: 'metrics',
        post_source: 'none',
        note: '',
      },
    },
    alerts: [],
    incidents: [],
    slo_impacts: [
      {
        slo_id: 'slo-1',
        slo_name: 'Payments Availability',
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
        post_sli_value: 94.1,
        sli_delta: -5.85,
        baseline_consumed_budget_pct: 5,
        post_consumed_budget_pct: 48,
        budget_consumed_delta_pct: 43,
        post_evaluated_at: '2026-12-18T10:19:00Z',
        regressed: true,
      },
    ],
    concurrent_changes: [],
    timeline: [],
    observed_facts: [
      {
        code: 'error_rate_observed',
        message: 'Observed error rate moved from 0.4% to 6.2% (+5.80 pp).',
        source: 'telemetry',
        service_id: 'svc-1',
        service_slug: 'payments-api',
        environment_id: 'env-prod',
        required_permission: 'telemetry',
        timestamp: null,
      },
    ],
    temporal_correlations: [
      {
        code: 'error_rate_increase_post_change',
        message: 'Error rate increased within the 60m post-change window.',
        source: 'telemetry',
        service_id: 'svc-1',
        service_slug: 'payments-api',
        environment_id: 'env-prod',
        required_permission: 'telemetry',
        timestamp: null,
      },
    ],
    potential_relationships: [
      {
        code: 'slo_budget_regression',
        message: '1 SLO experienced accelerated error-budget consumption after the change started.',
        source: 'slos',
        service_id: 'svc-1',
        service_slug: 'payments-api',
        environment_id: 'env-prod',
        required_permission: 'slo.view',
        timestamp: null,
      },
    ],
    unverified_hypotheses: [
      {
        code: 'correlation_not_causation',
        message: 'Confirm with release diffs, deployment logs, or a controlled rollback test.',
        source: 'methodology',
        service_id: null,
        service_slug: null,
        environment_id: null,
        required_permission: null,
        timestamp: null,
      },
    ],
    limitations: ['Deterministic rule-based comparison only; no automated causal inference.'],
    ...overrides,
  };
}

function buildResponse(
  overrides: Partial<IncidentRelatedChangesResponseDto> = {}
): IncidentRelatedChangesResponseDto {
  return {
    incident_id: INCIDENT_ID,
    incident_detected_at: '2026-12-18T10:18:00Z',
    incident_ended_at: '2026-12-18T11:00:00Z',
    window_hours: 24,
    window_start: '2026-12-17T10:18:00Z',
    window_end: '2026-12-19T11:00:00Z',
    count: 0,
    next: null,
    previous: null,
    results: [],
    candidate_changes: [],
    capabilities: {
      can_link_any_change: true,
      can_edit_incident: true,
      org_is_operational: true,
      org_status: 'active',
    },
    non_causal_notice: 'Temporal proximity or explicit linking does not prove causation.',
    ...overrides,
  };
}

function assertNoCausalOverclaim(text: string) {
  expect(text).not.toMatch(/\bcaused by this change\b/i);
  expect(text).not.toMatch(/\bconfirmed root cause\b/i);
  expect(text).not.toMatch(/\bproven root cause\b/i);
}

describe('Related Changes Integration (Incident Details & Post-Incident Review)', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.dir = 'ltr';
  });

  afterEach(() => {
    cleanup();
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('renders empty state when incident has no linked or candidate changes and performs only one GET', async () => {
    let getCount = 0;
    let registryCount = 0;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes(`/incidents/${INCIDENT_ID}/changes/`)) {
        getCount += 1;
        return makeJsonResponse(buildResponse());
      }
      if (url.includes(`/organizations/${ORG_SLUG}/changes/`)) {
        registryCount += 1;
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      }
      return makeJsonResponse({}, 404);
    }) as typeof fetch;

    const { container } = renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(screen.getByText(/Loading related changes/i)).toBeTruthy();
    expect(await screen.findByText(/No related changes linked or detected/i)).toBeTruthy();
    expect(getCount).toBe(1);
    expect(registryCount).toBe(0);
    expect(container.textContent || '').not.toContain('Demo Sandbox');
  });

  it('renders a single linked change with metadata, temporal offset, analysis status, and inspect link', async () => {
    const item = buildChange();
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(buildResponse({ count: 1, results: [item] }))
    ) as typeof fetch;

    const { container } = renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    const titleLink = await screen.findByRole('link', { name: /Payments API v2\.14\.0 rollout/i });
    expect(titleLink.getAttribute('href')).toBe(
      `/org/${ORG_SLUG}/changes/${item.id}`
    );
    expect(screen.getByText('Before incident')).toBeTruthy();
    expect(screen.getByText('(-18m)')).toBeTruthy();
    expect(screen.getByText('Deployment')).toBeTruthy();
    expect(screen.getByText('Completed')).toBeTruthy();
    expect(screen.getByText('v2.14.0')).toBeTruthy();
    expect(screen.getByText(/Payments API \/ Production/)).toBeTruthy();
    expect(screen.getByText(/Potentially Related · 64%/)).toBeTruthy();
    expect(screen.getByText(/Deployed shortly before latency alert fired/i)).toBeTruthy();
    expect(screen.getByText(/does not prove causation/i)).toBeTruthy();
    expect(screen.getByRole('link', { name: /Inspect Change/i })).toBeTruthy();
    assertNoCausalOverclaim(container.textContent || '');
  });

  it('renders multiple linked changes (before, during, after), overlap badge, hidden targets, and unlinked candidates', async () => {
    const beforeItem = buildChange({
      id: 'chg-before',
      title: 'Schema migration #42',
      change_type: 'database_migration',
      temporal_position: 'before',
      temporal_offset_minutes: -25,
      overlapped_incident_start: true,
      hidden_services_count: 2,
      latest_analysis: null,
    });
    const duringItem = buildChange({
      id: 'chg-during',
      title: 'Emergency config rollback',
      change_type: 'configuration',
      status: 'rolled_back',
      temporal_position: 'during',
      temporal_offset_minutes: 14,
      latest_analysis: {
        id: 'ana-red',
        created_at: '2026-12-18T10:40:00Z',
        association_level: 'insufficient_evidence',
        confidence_score: null,
        redacted_for_scope: true,
        alerts_count: 0,
        incidents_count: 0,
        slo_regressions_count: 0,
        dependent_services_count: 0,
      },
    });
    const afterItem = buildChange({
      id: 'chg-after',
      title: 'Post-incident pool tuning',
      temporal_position: 'after',
      temporal_offset_minutes: 95,
    });
    const candidateItem = buildChange({
      id: 'chg-cand',
      title: 'Unlinked gateway TLS update',
      association_source: 'temporal_window',
      link_id: null,
      relationship_label: 'temporally_correlated',
      rationale: '',
      temporal_position: 'before',
      temporal_offset_minutes: -8,
      can_link: true,
      can_unlink: false,
    });

    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(
        buildResponse({
          count: 3,
          results: [afterItem, duringItem, beforeItem],
          candidate_changes: [candidateItem],
        })
      )
    ) as typeof fetch;

    const { container } = renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText('Schema migration #42')).toBeTruthy();
    expect(screen.getByText('Emergency config rollback')).toBeTruthy();
    expect(screen.getByText('Post-incident pool tuning')).toBeTruthy();
    expect(screen.getByText('Unlinked gateway TLS update')).toBeTruthy();
    expect(screen.getAllByText('Before incident').length).toBe(2);
    expect(screen.getByText('During incident')).toBeTruthy();
    expect(screen.getByText('After incident')).toBeTruthy();
    expect(screen.getByText('Overlapped start')).toBeTruthy();
    expect(screen.getByText('+2 restricted target(s)')).toBeTruthy();
    expect(screen.getByText('No analysis snapshot')).toBeTruthy();
    expect(screen.getByText('Redacted for scope')).toBeTruthy();
    expect(screen.getByText(/Window-Detected Candidates/i)).toBeTruthy();
    expect(screen.getByText(/Temporal overlap only — not linked or verified/i)).toBeTruthy();
    assertNoCausalOverclaim(container.textContent || '');
  });

  it('shows API error state with Retry recovery and never silently falls back to demo fixtures', async () => {
    let attempts = 0;
    globalThis.fetch = vi.fn(async () => {
      attempts += 1;
      if (attempts === 1) {
        return makeJsonResponse({ detail: 'Upstream database unavailable.' }, 500);
      }
      return makeJsonResponse(buildResponse({ count: 1, results: [buildChange()] }));
    }) as typeof fetch;

    const { container } = renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText(/Failed to load related changes/i)).toBeTruthy();
    expect(screen.getByText(/Upstream database unavailable/i)).toBeTruthy();
    expect(container.textContent || '').not.toContain('HyperShop');
    expect(container.textContent || '').not.toContain('Demo Sandbox');

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    expect(await screen.findByText('Payments API v2.14.0 rollout')).toBeTruthy();
    expect(attempts).toBe(2);
  });

  it('renders inline permission-denied (403) state without crashing or hiding the rest of the page', async () => {
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse({ detail: "Missing required permission 'change.view'." }, 403)
    ) as typeof fetch;

    renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText(/Permission denied for related changes/i)).toBeTruthy();
    expect(screen.getByText(/requires change\.view permission/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Retry/i })).toBeNull();
  });

  it('lazy-loads change picker, links a change, quick-links a candidate, and unlinks a change with onChanged callback', async () => {
    const linked = buildChange({ id: 'chg-1', title: 'Initial deploy' });
    const registryOnly: ChangeSummaryDto = {
      id: 'chg-2',
      title: 'Cache TTL bump',
      change_type: 'configuration',
      status: 'completed',
      environment_type: 'production',
      started_at: '2026-12-18T09:50:00Z',
      completed_at: '2026-12-18T09:51:00Z',
      rolled_back_at: null,
      initiator: null,
      initiator_membership_id: null,
      initiator_label: '',
      release_identifier: '',
      affected_services: [],
      hidden_services_count: 0,
      linked_incidents_count: 0,
      analyses_count: 0,
      latest_analysis: null,
      created_at: '2026-12-18T09:50:00Z',
      updated_at: '2026-12-18T09:50:00Z',
    };
    const candidate = buildChange({
      id: 'chg-3',
      title: 'Proxy timeout patch',
      association_source: 'temporal_window',
      link_id: null,
      can_link: true,
      can_unlink: false,
    });

    let linkedState = [linked];
    let candidateState = [candidate];
    let registryFetched = 0;
    const postCalls: Array<{ url: string; body: Record<string, unknown> }> = [];
    const deleteCalls: string[] = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/auth/csrf/')) {
        return makeJsonResponse({ csrfToken: 'csrf-tok-1' });
      }
      if (url.includes(`/incidents/${INCIDENT_ID}/changes/`) && method === 'GET') {
        return makeJsonResponse(
          buildResponse({
            count: linkedState.length,
            results: linkedState,
            candidate_changes: candidateState,
          })
        );
      }
      if (url.includes(`/organizations/${ORG_SLUG}/changes/?page_size=50`) && method === 'GET') {
        registryFetched += 1;
        return makeJsonResponse({
          count: 2,
          next: null,
          previous: null,
          results: [{ ...registryOnly, id: 'chg-1', title: 'Initial deploy' }, registryOnly],
        });
      }
      if (url.includes(`/changes/chg-2/incidents/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        postCalls.push({ url, body });
        linkedState = [
          ...linkedState,
          buildChange({
            id: 'chg-2',
            title: 'Cache TTL bump',
            relationship_label: body.relationship_label,
            rationale: body.rationale,
          }),
        ];
        return makeJsonResponse({ id: 'lnk-2' }, 201);
      }
      if (url.includes(`/changes/chg-3/incidents/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        postCalls.push({ url, body });
        candidateState = [];
        linkedState = [
          ...linkedState,
          buildChange({ id: 'chg-3', title: 'Proxy timeout patch', relationship_label: 'temporally_correlated' }),
        ];
        return makeJsonResponse({ id: 'lnk-3' }, 201);
      }
      if (url.includes(`/changes/chg-2/incidents/${INCIDENT_ID}/`) && method === 'DELETE') {
        deleteCalls.push(url);
        linkedState = linkedState.filter((c) => c.id !== 'chg-2');
        return new Response(null, { status: 204 });
      }
      return makeJsonResponse({}, 404);
    }) as typeof fetch;

    const onChanged = vi.fn();
    renderWithProviders(
      <LiveIncidentRelatedChangesPanel
        orgSlug={ORG_SLUG}
        incidentId={INCIDENT_ID}
        onChanged={onChanged}
      />
    );

    expect(await screen.findByText('Initial deploy')).toBeTruthy();
    expect(registryFetched).toBe(0);

    // Open picker -> lazy loads change registry and excludes chg-1
    fireEvent.click(screen.getByRole('button', { name: /Link Existing Change/i }));
    const select = await screen.findByLabelText(/Select change to link/i);
    await waitFor(() => expect(registryFetched).toBe(1));
    expect(select.textContent || '').not.toContain('Initial deploy');
    expect(select.textContent || '').toContain('Cache TTL bump');

    fireEvent.change(select, { target: { value: 'chg-2' } });
    fireEvent.change(screen.getByLabelText(/Relationship label/i), {
      target: { value: 'strongly_associated' },
    });
    fireEvent.change(screen.getByPlaceholderText(/Investigation rationale/i), {
      target: { value: 'Cache miss rate jumped immediately after rollout.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Link/i }));

    await waitFor(() => expect(screen.getByText('Cache TTL bump')).toBeTruthy());
    expect(postCalls[0].body).toEqual({
      incident_id: INCIDENT_ID,
      relationship_label: 'strongly_associated',
      rationale: 'Cache miss rate jumped immediately after rollout.',
    });

    // Quick-link candidate
    fireEvent.click(screen.getByLabelText(/Link change Proxy timeout patch/i));
    await waitFor(() => expect(postCalls.length).toBe(2));
    expect(postCalls[1].body).toEqual({
      incident_id: INCIDENT_ID,
      relationship_label: 'temporally_correlated',
      rationale: '',
    });

    // Unlink chg-2
    fireEvent.click(screen.getByLabelText(/Unlink change Cache TTL bump/i));
    await waitFor(() => expect(deleteCalls.length).toBe(1));
    await waitFor(() => expect(screen.queryByText('Cache TTL bump')).toBeNull());
    expect(onChanged).toHaveBeenCalledTimes(3);
  });

  it('hides link/unlink mutations and displays read-only notice for non-operational (suspended) org', async () => {
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(
        buildResponse({
          count: 1,
          results: [buildChange({ can_unlink: false })],
          candidate_changes: [
            buildChange({
              id: 'chg-cand-ro',
              title: 'Candidate change',
              association_source: 'temporal_window',
              can_link: false,
              can_unlink: false,
            }),
          ],
          capabilities: {
            can_link_any_change: false,
            can_edit_incident: false,
            org_is_operational: false,
            org_status: 'suspended',
          },
        })
      )
    ) as typeof fetch;

    renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText(/suspended \(read-only\)/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Link Existing Change/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Unlink/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Link Change/i })).toBeNull();
  });

  it('supports pagination controls when backend returns a next page', async () => {
    const seenUrls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      seenUrls.push(url);
      if (url.includes('page=2')) {
        return makeJsonResponse(
          buildResponse({
            count: 2,
            next: null,
            previous: 'http://test/page=1',
            results: [buildChange({ id: 'chg-p2', title: 'Page Two Change' })],
          })
        );
      }
      return makeJsonResponse(
        buildResponse({
          count: 2,
          next: 'http://test/page=2',
          previous: null,
          results: [buildChange({ id: 'chg-p1', title: 'Page One Change' })],
        })
      );
    }) as typeof fetch;

    renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText('Page One Change')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Next$/i }));
    expect(await screen.findByText('Page Two Change')).toBeTruthy();
    expect(seenUrls.some((u) => u.includes('page=2'))).toBe(true);
  });

  it('renders Post-Incident Review context with 4 epistemic buckets, telemetry deltas, SLOs, missing & redacted snapshots, and candidates', async () => {
    const linkedFull = buildChange({
      id: 'chg-full',
      title: 'Payments API v2.14.0 rollout',
      temporal_position: 'before',
      latest_analysis_detail: buildAnalysisDetail(),
    });
    const linkedNoSnap = buildChange({
      id: 'chg-nosnap',
      title: 'DNS weight tweak',
      temporal_position: 'during',
      temporal_offset_minutes: 5,
      latest_analysis: null,
      latest_analysis_detail: null,
    });
    const linkedRedacted = buildChange({
      id: 'chg-redacted',
      title: 'Cross-env secret rotation',
      temporal_position: 'before',
      temporal_offset_minutes: -40,
      latest_analysis: {
        id: 'ana-red',
        created_at: '2026-12-18T10:00:00Z',
        association_level: 'insufficient_evidence',
        confidence_score: null,
        redacted_for_scope: true,
        alerts_count: 0,
        incidents_count: 0,
        slo_regressions_count: 0,
        dependent_services_count: 0,
      },
      latest_analysis_detail: buildAnalysisDetail({
        redacted_for_scope: true,
        association_level: 'insufficient_evidence',
        confidence_score: null,
        telemetry_comparison: { status: 'redacted', analyzed_environment_count: 0 },
      }),
    });
    const candidate = buildChange({
      id: 'chg-cand-pir',
      title: 'Queue consumer image bump',
      association_source: 'temporal_window',
      link_id: null,
      temporal_position: 'before',
      temporal_offset_minutes: -12,
      latest_analysis: null,
      latest_analysis_detail: null,
    });

    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(
        buildResponse({
          count: 3,
          results: [linkedFull, linkedNoSnap, linkedRedacted],
          candidate_changes: [candidate],
        })
      )
    ) as typeof fetch;

    const { container } = renderWithProviders(
      <PostIncidentReviewChangesSection orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText('Related Changes & Impact Context')).toBeTruthy();
    expect(screen.getByText(/No change is automatically labeled as the root cause/i)).toBeTruthy();

    // 4 strictly separated epistemic buckets
    expect(screen.getByText('Observed Facts')).toBeTruthy();
    expect(screen.getByText('Temporal Correlations')).toBeTruthy();
    expect(screen.getByText('Potential Relationships')).toBeTruthy();
    expect(screen.getByText('Unverified Hypotheses')).toBeTruthy();
    expect(screen.getByText('Limitations & Uncertainty')).toBeTruthy();

    // Telemetry deltas & honest missing/partial labeling
    expect(screen.getByText('0.4 % → 6.2 %')).toBeTruthy();
    expect(screen.getByText('99.6 % → 93.8 %')).toBeTruthy();
    expect(screen.getByText('Unavailable')).toBeTruthy();
    expect(screen.getByText(/Partial \(one-sided window\)/i)).toBeTruthy();

    // SLO regression
    expect(screen.getByText('Payments Availability')).toBeTruthy();
    expect(screen.getByText('Regressed')).toBeTruthy();

    // Missing & redacted snapshots
    expect(screen.getAllByText(/No Change Impact Analysis snapshot is available/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Analysis snapshot redacted for current RBAC scope/i)).toBeTruthy();

    // Candidate to investigate further
    expect(screen.getByText(/Changes to Investigate Further/i)).toBeTruthy();
    expect(screen.getByText('Queue consumer image bump')).toBeTruthy();
    assertNoCausalOverclaim(container.textContent || '');
  });

  it('renders Post-Incident Review 403 permission-denied state cleanly', async () => {
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse({ detail: 'Forbidden' }, 403)
    ) as typeof fetch;

    renderWithProviders(
      <PostIncidentReviewChangesSection orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
    );

    expect(await screen.findByText(/Permission denied for related change context/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Retry/i })).toBeNull();
  });

  it('renders Persian RTL and English LTR layouts accurately', async () => {
    const linked = buildChange({
      latest_analysis_detail: buildAnalysisDetail(),
    });
    globalThis.fetch = vi.fn(async () =>
      makeJsonResponse(buildResponse({ count: 1, results: [linked] }))
    ) as typeof fetch;

    renderWithProviders(
      <>
        <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
        <PostIncidentReviewChangesSection orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />
      </>,
      'fa'
    );

    await waitFor(() => expect(document.documentElement.dir).toBe('rtl'));
    expect(await screen.findByText(/تغییرات مرتبط \(Related Changes\)/)).toBeTruthy();
    expect(screen.getAllByText('پیش از رخداد').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('واقعیت‌های مشاهده‌شده (Observed Facts)')).toBeTruthy();
    expect(screen.getByText('همبستگی‌های زمانی (Temporal Correlations)')).toBeTruthy();
    expect(screen.getByText('روابط احتمالی (Potential Relationships)')).toBeTruthy();
    expect(screen.getByText('فرضیه‌های تاییدنشده (Unverified Hypotheses)')).toBeTruthy();

    cleanup();
    renderWithProviders(
      <LiveIncidentRelatedChangesPanel orgSlug={ORG_SLUG} incidentId={INCIDENT_ID} />,
      'en'
    );
    await waitFor(() => expect(document.documentElement.dir).toBe('ltr'));
    expect(await screen.findByText('Related Changes')).toBeTruthy();
  });
});
