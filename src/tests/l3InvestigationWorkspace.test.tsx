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

function renderIncidentView(
  initialEntry: string,
  lang: 'en' | 'fa' = 'en'
) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <LocationProbe />
            <Routes>
              <Route
                path="/org/:slug/incidents/:incidentId"
                element={
                  <IncidentRouteAdapter />
                }
              />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

import { useParams } from 'react-router-dom';

const IncidentRouteAdapter: React.FC = () => {
  const { slug = 'acme-obs', incidentId = 'inc-1' } = useParams();
  return <LiveIncidentDetailView orgSlug={slug} incidentId={incidentId} />;
};

const BASE_INCIDENT = {
  id: 'inc-1',
  organization: 'org-1',
  service: 'svc-pay',
  service_name: 'Payments API',
  service_slug: 'payments-api',
  environment: 'env-prod',
  environment_name: 'Production',
  environment_slug: 'production',
  monitoring_module: 'software',
  title: 'Checkout Latency Spike',
  description: 'Elevated p99 latency on checkout endpoint.',
  severity: 'error',
  priority: 'P1',
  status: 'investigating',
  source_alert: null,
  source_rule: null,
  source_rule_name: null,
  correlation_key: 'k-1',
  occurrence_count: 3,
  linked_alert_count: 1,
  affected_services: [],
  post_incident_review: {
    id: 'pir-1',
    status: 'draft',
    updated_at: '2026-12-22T07:00:00Z',
    published_at: null,
  },
  first_detected_at: '2026-12-22T06:50:00Z',
  last_alert_at: '2026-12-22T07:00:00Z',
  created_by: 'u-1',
  created_by_membership: 'm-1',
  assigned_to: null,
  assigned_to_email: null,
  assigned_membership: null,
  acknowledged_at: null,
  acknowledged_by: null,
  acknowledged_by_membership: null,
  investigating_started_at: '2026-12-22T06:55:00Z',
  investigating_started_by: 'u-1',
  investigating_started_by_membership: 'm-1',
  resolved_at: null,
  resolved_by: null,
  resolved_by_membership: null,
  resolution_summary: '',
  closed_at: null,
  closed_by: null,
  closed_by_membership: null,
  created_at: '2026-12-22T06:50:00Z',
  updated_at: '2026-12-22T07:00:00Z',
};

const BASE_EVIDENCE_RESPONSE = {
  incident_id: 'inc-1',
  confirmed_evidence: [] as Array<Record<string, unknown>>,
  candidate_classifications: {
    'log-corr-1': {
      confidence_class: 'identifier_correlation',
      is_confirmed: false,
      reason: 'explicit_identifier_present',
      trace_id: 'trace-alpha-0001',
      request_id: 'req-123',
      correlation_id: null,
    },
    'log-overlap-2': {
      confidence_class: 'time_window_service_overlap',
      is_confirmed: false,
      reason: 'time_window_service_overlap',
      trace_id: null,
      request_id: null,
      correlation_id: null,
    },
  },
  log_events: [
    {
      id: 'log-corr-1',
      organization: 'org-1',
      service: 'svc-pay',
      service_slug: 'payments-api',
      environment: 'env-prod',
      environment_slug: 'production',
      monitoring_module: 'software',
      source: 'opentelemetry_otlp',
      source_event_id: 'ev-1',
      event_type: 'checkout.timeout',
      severity: 'error',
      message: 'Gateway timeout during charge',
      occurred_at: '2026-12-22T06:52:00Z',
      received_at: '2026-12-22T06:52:01Z',
      attributes: { trace_id: 'trace-alpha-0001' },
      fingerprint: 'fp-1',
    },
    {
      id: 'log-overlap-2',
      organization: 'org-1',
      service: 'svc-pay',
      service_slug: 'payments-api',
      environment: 'env-prod',
      environment_slug: 'production',
      monitoring_module: 'software',
      source: 'generic_webhook',
      source_event_id: 'ev-2',
      event_type: 'cache.miss',
      severity: 'warning',
      message: 'Cache miss burst detected',
      occurred_at: '2026-12-22T06:53:00Z',
      received_at: '2026-12-22T06:53:01Z',
      attributes: {},
      fingerprint: 'fp-2',
    },
  ],
  metric_series: [
    {
      series: {
        id: 'met-1',
        name: 'http_server_duration_ms',
        metric_type: 'histogram',
        unit: 'ms',
        last_value: 1450,
        last_point_at: '2026-12-22T06:55:00Z',
      },
      recent_points: [],
    },
  ],
  service_health: {
    service_id: 'svc-pay',
    service_name: 'Payments API',
    service_slug: 'payments-api',
    service_type: 'api',
    criticality: 'tier_1_critical',
    lifecycle_status: 'active',
    owner_team_name: 'Payments',
    environment: {
      id: 'env-prod',
      name: 'Production',
      slug: 'production',
      environment_type: 'production',
      is_restricted: true,
      lifecycle_status: 'active',
    },
    active_alerts_count: 1,
    active_incidents_count: 1,
    integrations: [],
    dependencies: { depends_on: [], depended_on_by: [] },
  },
};

const CONFIRMED_ITEM = {
  id: 'ev-confirmed-1',
  incident: 'inc-1',
  source_type: 'log_event',
  source_identifier: 'log-corr-1',
  source_label: 'ERROR log: Gateway timeout during charge',
  confidence_class: 'explicit_confirmed',
  is_confirmed: true,
  source_status: 'available',
  source_service_id: 'svc-pay',
  source_service_name: 'Payments API',
  source_environment_id: 'env-prod',
  source_environment_name: 'Production',
  evidence_note: 'Confirmed primary failure signal',
  snapshot_summary: { trace_id: 'trace-alpha-0001' },
  attached_by_email: 'owner@acme.dev',
  created_at: '2026-12-22T06:56:00Z',
  redacted: false,
};

describe('L3 Investigation Workspace', () => {
  const originalClipboard = navigator.clipboard;

  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    Object.defineProperty(navigator, 'clipboard', {
      value: originalClipboard,
      configurable: true,
    });
  });

  it('distinguishes empty confirmed evidence from auto candidates and attaches/detaches evidence', async () => {
    let currentConfirmed: Array<Record<string, unknown>> = [];

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/evidence/items/ev-confirmed-1/') && method === 'DELETE') {
        currentConfirmed = [];
        return makeJsonResponse({
          id: 'ev-confirmed-1',
          removed: true,
          removed_at: '2026-12-22T07:05:00Z',
          removed_reason: 'No longer relevant',
        });
      }
      if (url.includes('/evidence/items/') && method === 'POST') {
        currentConfirmed = [CONFIRMED_ITEM];
        return makeJsonResponse({ evidence_item: CONFIRMED_ITEM, created: true }, 201);
      }
      if (url.includes('/evidence/')) {
        return makeJsonResponse({
          ...BASE_EVIDENCE_RESPONSE,
          confirmed_evidence: currentConfirmed,
        });
      }
      if (url.includes('/timeline/')) {
        return makeJsonResponse({ results: [], total: 0, limit: 50, offset: 0, has_more: false });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-obs', name: 'Acme', status: 'active' },
          membership: { id: 'm-1', user_id: 'u-1', email: 'owner@acme.dev', status: 'active', is_owner: true, joined_at: null, created_at: '' },
          is_owner: true,
          effective_permissions: ['incident.view', 'incident.update', 'incident.timeline.create', 'audit.view'],
        });
      }
      if (url.includes('/incidents/inc-1/alerts/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/audit-logs/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/correlation/')) {
        return makeJsonResponse({ candidates: [], links: [], duplicate_candidates: [], root_cause_candidates: [], decisions: [], summary: {} });
      }
      if (url.includes('/incidents/inc-1/')) return makeJsonResponse({ incident: BASE_INCIDENT });
      if (url.includes('/members/')) return makeJsonResponse({ results: [] });
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/alerts/')) return makeJsonResponse({ results: [] });
      return makeJsonResponse({});
    });

    renderIncidentView('/org/acme-obs/incidents/inc-1?tab=evidence', 'en');

    await waitFor(() => {
      expect(screen.getByText(/Confirmed Incident Evidence \(0\)/i)).toBeTruthy();
    });
    expect(screen.getByText(/Discovered Log Candidates \(Not Confirmed Evidence\)/i)).toBeTruthy();
    expect(screen.getByText('identifier_correlation')).toBeTruthy();
    expect(screen.getByText('time_window_service_overlap')).toBeTruthy();

    // Attach candidate log as confirmed evidence
    const attachBtns = screen.getAllByRole('button', { name: /Attach as Evidence/i });
    fireEvent.click(attachBtns[0]);

    await waitFor(() => {
      expect(screen.getByText(/Confirmed Incident Evidence \(1\)/i)).toBeTruthy();
    });
    expect(screen.getByText('ERROR log: Gateway timeout during charge')).toBeTruthy();

    // Detach with reason
    fireEvent.click(screen.getByRole('button', { name: /^Detach$/i }));
    const reasonInput = screen.getByPlaceholderText(/Reason for detaching/i);
    fireEvent.change(reasonInput, { target: { value: 'No longer relevant' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm Detach/i }));

    await waitFor(() => {
      expect(screen.getByText(/Confirmed Incident Evidence \(0\)/i)).toBeTruthy();
    });

    expect(fetchMock).toHaveBeenCalled();
  });

  it('shows timeline source badges, group filters, bounded pagination, and creates investigation notes', async () => {
    const timelineCalls: string[] = [];
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/notes/') && method === 'POST') {
        return makeJsonResponse(
          {
            timeline_event: {
              id: 'tl-new-note',
              organization: 'org-1',
              incident: 'inc-1',
              actor: 'u-1',
              actor_email: 'owner@acme.dev',
              actor_kind: 'user',
              actor_membership: 'm-1',
              event_type: 'note_added',
              summary: 'Checked DB connection pool saturation',
              metadata: {},
              occurred_at: '2026-12-22T07:02:00Z',
              created_at: '2026-12-22T07:02:00Z',
            },
          },
          201
        );
      }
      if (url.includes('/timeline/')) {
        timelineCalls.push(url);
        if (url.includes('event_group=notes')) {
          return makeJsonResponse({
            results: [
              {
                id: 'tl-note-1',
                organization: 'org-1',
                incident: 'inc-1',
                actor: 'u-1',
                actor_email: 'owner@acme.dev',
                actor_kind: 'user',
                actor_membership: 'm-1',
                event_type: 'note_added',
                summary: 'Initial triage note',
                metadata: {},
                occurred_at: '2026-12-22T06:58:00Z',
                created_at: '2026-12-22T06:58:00Z',
              },
            ],
            total: 1,
            limit: 50,
            offset: 0,
            has_more: false,
          });
        }
        if (url.includes('offset=2')) {
          return makeJsonResponse({
            results: [
              {
                id: 'tl-3',
                organization: 'org-1',
                incident: 'inc-1',
                actor: 'u-1',
                actor_email: 'owner@acme.dev',
                actor_kind: 'user',
                actor_membership: 'm-1',
                event_type: 'note_added',
                summary: 'Second page event',
                metadata: {},
                occurred_at: '2026-12-22T06:59:00Z',
                created_at: '2026-12-22T06:59:00Z',
              },
            ],
            total: 3,
            limit: 50,
            offset: 2,
            has_more: false,
          });
        }
        return makeJsonResponse({
          results: [
            {
              id: 'tl-1',
              organization: 'org-1',
              incident: 'inc-1',
              actor: null,
              actor_email: null,
              actor_kind: 'system',
              actor_membership: null,
              event_type: 'incident_created',
              summary: 'Incident opened automatically',
              metadata: {},
              occurred_at: '2026-12-22T06:50:00Z',
              created_at: '2026-12-22T06:50:00Z',
            },
            {
              id: 'tl-2',
              organization: 'org-1',
              incident: 'inc-1',
              actor: 'u-1',
              actor_email: 'owner@acme.dev',
              actor_kind: 'user',
              actor_membership: 'm-1',
              event_type: 'status_changed',
              summary: 'Moved to investigating',
              metadata: {},
              occurred_at: '2026-12-22T06:55:00Z',
              created_at: '2026-12-22T06:55:00Z',
            },
          ],
          total: 3,
          limit: 50,
          offset: 0,
          has_more: true,
        });
      }
      if (url.includes('/evidence/')) return makeJsonResponse(BASE_EVIDENCE_RESPONSE);
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          organization: { id: 'org-1', slug: 'acme-obs', name: 'Acme', status: 'active' },
          membership: { id: 'm-1', user_id: 'u-1', email: 'owner@acme.dev', status: 'active', is_owner: true, joined_at: null, created_at: '' },
          is_owner: true,
          effective_permissions: ['incident.view', 'incident.update', 'incident.timeline.create', 'audit.view'],
        });
      }
      if (url.includes('/incidents/inc-1/alerts/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/audit-logs/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/correlation/')) return makeJsonResponse({ candidates: [], links: [] });
      if (url.includes('/incidents/inc-1/')) return makeJsonResponse({ incident: BASE_INCIDENT });
      if (url.includes('/members/')) return makeJsonResponse({ results: [] });
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/alerts/')) return makeJsonResponse({ results: [] });
      return makeJsonResponse({});
    });

    renderIncidentView('/org/acme-obs/incidents/inc-1?tab=timeline', 'en');

    await waitFor(() => {
      expect(screen.getByText('Incident opened automatically')).toBeTruthy();
    });
    expect(screen.getByText('Moved to investigating')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Load More Events/i })).toBeTruthy();

    // Load more page
    fireEvent.click(screen.getByRole('button', { name: /Load More Events/i }));
    await waitFor(() => {
      expect(screen.getByText('Second page event')).toBeTruthy();
    });

    // Add investigation note
    const textarea = screen.getByPlaceholderText(/Record triage findings/i);
    fireEvent.change(textarea, { target: { value: 'Checked DB connection pool saturation' } });
    fireEvent.click(screen.getByRole('button', { name: /Post Note/i }));
    await waitFor(() => {
      expect(screen.getByText('Checked DB connection pool saturation')).toBeTruthy();
    });

    // Filter to Notes only
    fireEvent.click(screen.getByRole('button', { name: /^Notes$/i }));
    await waitFor(() => {
      expect(screen.getByText('Initial triage note')).toBeTruthy();
    });

    expect(timelineCalls.some((u) => u.includes('event_group=notes'))).toBe(true);
    expect(fetchMock).toHaveBeenCalled();
  });

  it('strips secret query params, copies clean shareable URL, and shows unavailable context banner', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/investigation-context/')) {
        return makeJsonResponse({
          incident_id: 'inc-1',
          validated_context: {},
          issues: [{ param: 'traceId', code: 'unavailable', message: 'Referenced trace is unavailable.' }],
          is_complete: false,
        });
      }
      if (url.includes('/evidence/')) {
        return makeJsonResponse({ ...BASE_EVIDENCE_RESPONSE, confirmed_evidence: [CONFIRMED_ITEM] });
      }
      if (url.includes('/timeline/')) {
        return makeJsonResponse({ results: [], total: 0, limit: 50, offset: 0, has_more: false });
      }
      if (url.includes('/incidents/inc-1/alerts/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/audit-logs/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/correlation/')) return makeJsonResponse({ candidates: [], links: [] });
      if (url.includes('/incidents/inc-1/')) return makeJsonResponse({ incident: BASE_INCIDENT });
      return makeJsonResponse({ results: [] });
    });

    renderIncidentView(
      '/org/acme-obs/incidents/inc-1?tab=evidence&traceId=missing-trace&token=SECRET123&evidenceId=ev-confirmed-1',
      'en'
    );

    await waitFor(() => {
      expect(screen.getByText(/Some shared investigation link parameters are unavailable/i)).toBeTruthy();
    });
    expect(screen.getByTestId('location-probe').textContent).not.toContain('SECRET123');
    expect(screen.getByTestId('location-probe').textContent).not.toContain('token=');

    fireEvent.click(screen.getByRole('button', { name: /Copy Investigation Link/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(1);
    });
    const copied = writeText.mock.calls[0][0] as string;
    expect(copied).toContain('tab=evidence');
    expect(copied).toContain('evidenceId=ev-confirmed-1');
    expect(copied).not.toContain('SECRET123');
    expect(copied).not.toContain('token=');
  });

  it('references confirmed evidence in Post-Incident Review and renders Persian RTL labels cleanly', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/postmortem/')) {
        return makeJsonResponse({
          review: null,
          incident_facts: {
            incident_id: 'inc-1',
            incident_status: 'investigating',
            resolution_summary: '',
            detected_at: '2026-12-22T06:50:00Z',
            acknowledged_at: null,
            resolved_at: null,
            closed_at: null,
            suggested_timeline: [],
          },
          confirmed_evidence: [CONFIRMED_ITEM],
          investigation_url_path: '/org/acme-obs/incidents/inc-1?tab=evidence',
        });
      }
      if (url.includes('/evidence/')) {
        return makeJsonResponse({ ...BASE_EVIDENCE_RESPONSE, confirmed_evidence: [CONFIRMED_ITEM] });
      }
      if (url.includes('/timeline/')) {
        return makeJsonResponse({ results: [], total: 0, limit: 50, offset: 0, has_more: false });
      }
      if (url.includes('/incidents/inc-1/alerts/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/audit-logs/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/inc-1/correlation/')) return makeJsonResponse({ candidates: [], links: [] });
      if (url.includes('/incidents/inc-1/')) return makeJsonResponse({ incident: BASE_INCIDENT });
      if (url.includes('/changes/')) return makeJsonResponse({ results: [] });
      return makeJsonResponse({ results: [] });
    });

    renderIncidentView('/org/acme-obs/incidents/inc-1?tab=postmortem', 'fa');

    await waitFor(() => {
      expect(screen.getByText(/شواهد تأییدشده بررسی/)).toBeTruthy();
    });
    expect(screen.getByText('ERROR log: Gateway timeout during charge')).toBeTruthy();
    expect(screen.getByRole('button', { name: /کپی لینک بررسی/ })).toBeTruthy();
    expect(screen.getByText(/مشاهده در بررسی/)).toBeTruthy();
  });

  it('guards against stale responses when switching incidentId rapidly and supports retry on attach error', async () => {
    let resolveInc1: (res: Response) => void = () => {};
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/incidents/inc-1/') && !url.includes('/alerts/') && !url.includes('/evidence/') && !url.includes('/timeline/') && !url.includes('/audit-logs/') && !url.includes('/correlation/')) {
        return new Promise<Response>((resolve) => {
          resolveInc1 = resolve;
        });
      }
      if (url.includes('/incidents/inc-2/') && !url.includes('/alerts/') && !url.includes('/evidence/') && !url.includes('/timeline/') && !url.includes('/audit-logs/') && !url.includes('/correlation/')) {
        return makeJsonResponse({ incident: { ...BASE_INCIDENT, id: 'inc-2', title: 'Fresh Incident Two' } });
      }
      if (url.includes('/evidence/items/') && method === 'POST') {
        return makeJsonResponse({ detail: 'Temporary backend error' }, 500);
      }
      if (url.includes('/evidence/')) return makeJsonResponse(BASE_EVIDENCE_RESPONSE);
      if (url.includes('/timeline/')) return makeJsonResponse({ results: [], total: 0, limit: 50, offset: 0, has_more: false });
      return makeJsonResponse({ results: [] });
    });

    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    const { rerender } = render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/acme-obs/incidents/inc-1?tab=evidence']}>
              <LiveIncidentDetailView orgSlug="acme-obs" incidentId="inc-1" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    rerender(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/acme-obs/incidents/inc-2?tab=evidence']}>
              <LiveIncidentDetailView orgSlug="acme-obs" incidentId="inc-2" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Fresh Incident Two')).toBeTruthy();
    });

    // Resolving stale inc-1 must NOT overwrite inc-2
    resolveInc1(makeJsonResponse({ incident: { ...BASE_INCIDENT, id: 'inc-1', title: 'Stale Incident One' } }));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByText('Fresh Incident Two')).toBeTruthy();
    expect(screen.queryByText('Stale Incident One')).toBeNull();

    // Attach failure shows error + Retry button
    const attachBtns = screen.getAllByRole('button', { name: /Attach as Evidence/i });
    fireEvent.click(attachBtns[0]);
    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toContain('Temporary backend error');
    });
    expect(screen.getByRole('button', { name: /Retry/i })).toBeTruthy();
  });
});
