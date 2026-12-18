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
import { clearTokenRefreshHandler } from '../services/authApiService';
import { LiveOrgAlertsPanel } from '../components/operations/LiveOrgAlertsPanel';
import { LiveIncidentsConsole } from '../components/incidents/LiveIncidentsConsole';
import { LiveIncidentDetailView } from '../components/incidents/LiveIncidentDetailView';
import type { IncidentDto, PostIncidentReviewDto } from '../services/incidentApiService';
import type { AlertDto } from '../services/operationsApiService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderAt(ui: React.ReactElement, route: string, routePath: string, extraRoutes?: React.ReactNode) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[route]}>
            <Routes>
              <Route path={routePath} element={ui} />
              {extraRoutes}
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SAMPLE_ALERTS: AlertDto[] = [
  {
    id: 'alt-100',
    organization: 'org-1',
    service: 'svc-1',
    service_slug: 'payments-api',
    environment: 'env-1',
    environment_slug: 'prod',
    rule: 'rule-1',
    rule_name: 'High Checkout 5xx',
    rule_type: 'event_threshold',
    monitoring_module: 'SOFTWARE',
    title: 'Checkout 5xx burst > 5%',
    description: 'HTTP 502/504 spike in eu-west',
    severity: 'critical',
    status: 'open',
    first_detected_at: '2026-12-12T10:00:00Z',
    last_detected_at: '2026-12-12T10:05:00Z',
    last_notified_at: null,
    occurrence_count: 11,
    fingerprint: 'fp-100',
    acknowledged_at: null,
    resolved_at: null,
    reopened_at: null,
    last_log_event_summary: null,
    last_metric_point_summary: null,
    correlated_incidents: [
      {
        id: 'inc-100',
        link_id: 'lnk-1',
        title: 'Checkout Outage',
        status: 'investigating',
        severity: 'critical',
        priority: 'P1',
        service_id: 'svc-1',
        is_primary: true,
      },
    ],
    created_at: '2026-12-12T10:00:00Z',
    updated_at: '2026-12-12T10:05:00Z',
  },
  {
    id: 'alt-200',
    organization: 'org-1',
    service: 'svc-2',
    service_slug: 'billing-worker',
    environment: 'env-2',
    environment_slug: 'prod',
    rule: 'rule-2',
    rule_name: 'Queue Consumer Lag',
    rule_type: 'metric_threshold',
    monitoring_module: 'QUEUES',
    title: 'Billing queue backlog > 2000',
    description: 'Worker lag exceeds threshold',
    severity: 'warning',
    status: 'open',
    first_detected_at: '2026-12-12T10:02:00Z',
    last_detected_at: '2026-12-12T10:06:00Z',
    last_notified_at: null,
    occurrence_count: 3,
    fingerprint: 'fp-200',
    acknowledged_at: null,
    resolved_at: null,
    reopened_at: null,
    last_log_event_summary: null,
    last_metric_point_summary: null,
    correlated_incidents: [],
    created_at: '2026-12-12T10:02:00Z',
    updated_at: '2026-12-12T10:06:00Z',
  },
];

const SAMPLE_SERVICES = [
  { id: 'svc-1', name: 'Payments API', slug: 'payments-api', service_type: 'api' },
  { id: 'svc-2', name: 'Billing Worker', slug: 'billing-worker', service_type: 'worker' },
];

describe('Phase 4.3 Incident Intelligence & Response UI', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    window.localStorage.clear();
    clearTokenRefreshHandler();
    if (typeof document !== 'undefined') {
      document.cookie = 'csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    }
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    clearTokenRefreshHandler();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('enforces alerts.manage RBAC, renders correlated incidents, groups alerts, and opens incident from alert', async () => {
    let createdIncidentPayload: Record<string, unknown> | null = null;
    let viewerPermissions = ['alerts.view'];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-1' });
      if (url.includes('/api/v1/organizations/acme/alerts/')) {
        return jsonResponse({ results: SAMPLE_ALERTS });
      }
      if (url.endsWith('/api/v1/organizations/acme/services/')) {
        return jsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.endsWith('/api/v1/organizations/acme/authorization/me/')) {
        return jsonResponse({
          organization: { id: 'org-1', slug: 'acme', name: 'Acme', status: 'active' },
          membership: {
            id: 'mem-1',
            user_id: 'usr-1',
            email: 'ops@acme.io',
            status: 'active',
            is_owner: false,
            joined_at: null,
            created_at: '',
          },
          is_owner: false,
          effective_permissions: viewerPermissions,
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/') && init?.method === 'POST') {
        createdIncidentPayload = JSON.parse(String(init.body || '{}'));
        return jsonResponse(
          {
            incident: {
              id: 'inc-new-9',
              title: String(createdIncidentPayload?.title || 'Incident'),
              severity: 'critical',
              priority: String(createdIncidentPayload?.priority || 'P1'),
              status: 'open',
            },
          },
          201
        );
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    // 1. Viewer with alerts.view only -> Acknowledge / Resolve / Open Incident hidden
    renderAt(
      <LiveOrgAlertsPanel orgSlug="acme" />,
      '/org/acme/alerts',
      '/org/:orgSlug/alerts',
      <Route path="/org/:orgSlug/incidents/:incidentId" element={<div>Navigated Incident Detail</div>} />
    );

    await waitFor(() => {
      expect(screen.getByText('Checkout 5xx burst > 5%')).toBeTruthy();
      expect(screen.getByText(/P1 · Checkout Outage \(investigating\)/i)).toBeTruthy();
    });

    expect(screen.queryByRole('button', { name: /Acknowledge/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Open Incident/i })).toBeNull();

    // Switch grouping modes (Group by Rule / Group by Service)
    const groupSelect = screen.getByLabelText(/Group alerts by/i);
    fireEvent.change(groupSelect, { target: { value: 'rule' } });
    await waitFor(() => {
      expect(screen.getByText('High Checkout 5xx (event_threshold)')).toBeTruthy();
      expect(screen.getByText('Queue Consumer Lag (metric_threshold)')).toBeTruthy();
    });

    fireEvent.change(groupSelect, { target: { value: 'service' } });
    await waitFor(() => {
      expect(screen.getByText('payments-api / prod')).toBeTruthy();
      expect(screen.getByText('billing-worker / prod')).toBeTruthy();
    });

    cleanup();

    // 2. Responder with alerts.manage + incident.create -> actions visible and Open Incident creates linked incident
    viewerPermissions = ['alerts.view', 'alerts.manage', 'incident.create'];

    renderAt(
      <LiveOrgAlertsPanel orgSlug="acme" />,
      '/org/acme/alerts',
      '/org/:orgSlug/alerts',
      <Route path="/org/:orgSlug/incidents/:incidentId" element={<div>Navigated Incident Detail</div>} />
    );

    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /Acknowledge/i }).length).toBe(2);
      expect(screen.getAllByRole('button', { name: /Open Incident/i }).length).toBe(2);
    });

    fireEvent.click(screen.getAllByRole('button', { name: /Open Incident/i })[1]);

    const priSelect = await screen.findByLabelText(/New incident priority/i);
    fireEvent.change(priSelect, { target: { value: 'P2' } });
    fireEvent.click(screen.getByRole('button', { name: /Create Linked Incident/i }));

    await waitFor(() => {
      expect(createdIncidentPayload).toMatchObject({
        service_id: 'svc-2',
        environment_id: 'env-2',
        monitoring_module: 'QUEUES',
        priority: 'P2',
        source_alert_id: 'alt-200',
      });
      expect(screen.getByText('Navigated Incident Detail')).toBeTruthy();
    });
  });

  it('filters and orders LiveIncidentsConsole by priority and renders priority + PIR status badges', async () => {
    const requestedUrls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes('/api/v1/organizations/acme/incidents/correlation-overview/')) {
        return jsonResponse({
          window_minutes: 60,
          summary: {
            total_incidents: 1,
            incidents_with_confirmed_root_cause: 0,
            duplicate_cluster_count: 0,
            cascade_cluster_count: 0,
            top_suspected_services: [],
          },
          duplicate_clusters: [],
          cascade_clusters: [],
          incident_assessments: [],
        });
      }
      if (url.includes('/api/v1/organizations/acme/incidents/')) {
        return jsonResponse({
          count: 1,
          next: null,
          previous: null,
          results: [
            {
              id: 'inc-p1',
              organization: 'org-1',
              service: 'svc-1',
              service_name: 'Payments API',
              service_slug: 'payments-api',
              environment: 'env-1',
              environment_name: 'prod',
              environment_slug: 'prod',
              monitoring_module: 'SOFTWARE',
              title: 'Primary Checkout Stall',
              description: 'Timeout cascade',
              severity: 'critical',
              priority: 'P1',
              status: 'resolved',
              source_alert: null,
              source_rule: null,
              source_rule_name: null,
              correlation_key: 'k1',
              occurrence_count: 5,
              linked_alert_count: 2,
              post_incident_review: {
                id: 'pir-1',
                status: 'in_review',
                updated_at: '2026-12-12T11:00:00Z',
                published_at: null,
              },
              first_detected_at: '2026-12-12T10:00:00Z',
              last_alert_at: '2026-12-12T10:15:00Z',
              created_by: null,
              created_by_membership: null,
              assigned_to: null,
              assigned_to_email: 'oncall@acme.io',
              assigned_membership: null,
              acknowledged_at: null,
              acknowledged_by: null,
              acknowledged_by_membership: null,
              investigating_started_at: null,
              investigating_started_by: null,
              investigating_started_by_membership: null,
              resolved_at: '2026-12-12T10:40:00Z',
              resolved_by: null,
              resolved_by_membership: null,
              resolution_summary: 'Rolled back config',
              closed_at: null,
              closed_by: null,
              closed_by_membership: null,
              created_at: '2026-12-12T10:00:00Z',
              updated_at: '2026-12-12T10:40:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/services/')) {
        return jsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.endsWith('/api/v1/organizations/acme/members/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/organizations/acme/authorization/me/')) {
        return jsonResponse({
          organization: { id: 'org-1', slug: 'acme', name: 'Acme', status: 'active' },
          membership: {
            id: 'mem-1',
            user_id: 'usr-1',
            email: 'oncall@acme.io',
            status: 'active',
            is_owner: true,
            joined_at: null,
            created_at: '',
          },
          is_owner: true,
          effective_permissions: ['incident.view', 'incident.create'],
        });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderAt(<LiveIncidentsConsole orgSlug="acme" />, '/org/acme/incidents', '/org/:orgSlug/incidents');

    await waitFor(() => {
      expect(screen.getByText('Primary Checkout Stall')).toBeTruthy();
      expect(screen.getByText('PIR: IN_REVIEW')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Filter by priority/i), { target: { value: 'P1' } });
    fireEvent.change(screen.getByLabelText(/Ordering/i), { target: { value: 'priority' } });
    fireEvent.click(screen.getByRole('button', { name: /Apply Filters/i }));

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (u) =>
            u.includes('/api/v1/organizations/acme/incidents/?') &&
            u.includes('priority=P1') &&
            u.includes('ordering=priority')
        )
      ).toBe(true);
    });
  });

  it('supports priority updates, affected services, manual alert linking, audit logs, and post-incident review workflow', async () => {
    let incidentState: IncidentDto = {
      id: 'inc-intel-1',
      organization: 'org-1',
      service: 'svc-1',
      service_name: 'Payments API',
      service_slug: 'payments-api',
      environment: 'env-1',
      environment_name: 'prod',
      environment_slug: 'prod',
      monitoring_module: 'SOFTWARE',
      title: 'Checkout Latency Cascade',
      description: 'Upstream DB connection starvation',
      severity: 'critical',
      priority: 'P2',
      status: 'investigating',
      source_alert: null,
      source_rule: null,
      source_rule_name: 'High HTTP Latency',
      correlation_key: 'corr-1',
      occurrence_count: 4,
      linked_alert_count: 0,
      affected_services: [
        {
          id: 'aff-primary',
          service_id: 'svc-1',
          service_name: 'Payments API',
          service_slug: 'payments-api',
          impact_role: 'primary',
          notes: '',
          created_at: '2026-12-12T10:00:00Z',
          updated_at: '2026-12-12T10:00:00Z',
        },
      ],
      post_incident_review: null,
      first_detected_at: '2026-12-12T10:00:00Z',
      last_alert_at: '2026-12-12T10:12:00Z',
      created_by: 'u1',
      created_by_membership: 'mem-1',
      assigned_to: null,
      assigned_to_email: null,
      assigned_membership: null,
      acknowledged_at: '2026-12-12T10:03:00Z',
      acknowledged_by: 'u1',
      acknowledged_by_membership: 'mem-1',
      investigating_started_at: '2026-12-12T10:05:00Z',
      investigating_started_by: 'u1',
      investigating_started_by_membership: 'mem-1',
      resolved_at: null,
      resolved_by: null,
      resolved_by_membership: null,
      resolution_summary: '',
      closed_at: null,
      closed_by: null,
      closed_by_membership: null,
      created_at: '2026-12-12T10:00:00Z',
      updated_at: '2026-12-12T10:12:00Z',
    };

    let linkedAlerts: AlertDto[] = [];
    let auditLogsStatus = 200;
    let savedPir: PostIncidentReviewDto | null = null;
    let putPirPayload: Record<string, unknown> | null = null;
    let publishCalled = false;
    let pirGetCount = 0;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = init?.method || 'GET';

      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-intel' });
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/')) {
        return jsonResponse({ incident: incidentState });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/priority/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        incidentState = { ...incidentState, priority: body.priority };
        return jsonResponse({ incident: incidentState });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/affected-services/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        const added = {
          id: 'aff-sec-1',
          service_id: body.service_id,
          service_name: 'Billing Worker',
          service_slug: 'billing-worker',
          impact_role: body.impact_role || 'impacted',
          notes: body.notes || '',
          created_at: '2026-12-12T10:15:00Z',
          updated_at: '2026-12-12T10:15:00Z',
        };
        incidentState = {
          ...incidentState,
          affected_services: [...(incidentState.affected_services || []), added],
        };
        return jsonResponse({ affected_service: added }, 201);
      }
      if (
        url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/affected-services/svc-2/') &&
        method === 'DELETE'
      ) {
        incidentState = {
          ...incidentState,
          affected_services: (incidentState.affected_services || []).filter((s) => s.service_id !== 'svc-2'),
        };
        return jsonResponse({ removed: true });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/alerts/') && method === 'GET') {
        return jsonResponse({ results: linkedAlerts });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/alerts/link/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        const found = SAMPLE_ALERTS.find((a) => a.id === body.alert_id);
        if (found) {
          linkedAlerts = [found];
          incidentState = { ...incidentState, linked_alert_count: 1 };
        }
        return jsonResponse({ incident: incidentState, linked: true, created: true });
      }
      if (url.includes('/api/v1/organizations/acme/alerts/')) {
        return jsonResponse({ results: [SAMPLE_ALERTS[0]] });
      }
      if (url.endsWith('/api/v1/organizations/acme/services/')) {
        return jsonResponse({ results: SAMPLE_SERVICES });
      }
      if (url.endsWith('/api/v1/organizations/acme/members/')) {
        return jsonResponse({
          results: [
            {
              id: 'mem-1',
              user_id: 'u1',
              email: 'lead@acme.io',
              status: 'active',
              is_owner: true,
              joined_at: '2026-12-01T00:00:00Z',
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/authorization/me/')) {
        return jsonResponse({
          organization: { id: 'org-1', slug: 'acme', name: 'Acme', status: 'active' },
          membership: {
            id: 'mem-1',
            user_id: 'u1',
            email: 'lead@acme.io',
            status: 'active',
            is_owner: true,
            joined_at: null,
            created_at: '',
          },
          is_owner: true,
          effective_permissions: [
            'incident.view',
            'incident.update',
            'incident.resolve',
            'incident.timeline.create',
            'audit.view',
          ],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/timeline/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/evidence/')) {
        return jsonResponse({
          incident_id: 'inc-intel-1',
          log_events: [],
          metric_series: [],
          service_health: {
            service_id: 'svc-1',
            service_name: 'Payments API',
            service_slug: 'payments-api',
            service_type: 'api',
            criticality: 'tier_1_critical',
            lifecycle_status: 'active',
            owner_team_name: 'Core',
            environment: null,
            active_alerts_count: 1,
            active_incidents_count: 1,
            integrations: [],
            dependencies: { depends_on: [], depended_on_by: [] },
          },
        });
      }
      if (url.includes('/api/v1/organizations/acme/incidents/inc-intel-1/correlation/')) {
        return jsonResponse({ detail: 'not configured' }, 404);
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/audit-logs/')) {
        if (auditLogsStatus === 403) {
          return jsonResponse({ detail: 'Permission audit.view is required.' }, 403);
        }
        return jsonResponse({
          results: [
            {
              id: 'aud-1',
              organization: 'org-1',
              actor: 'u1',
              actor_email: 'lead@acme.io',
              action: 'incident.priority_updated',
              target_type: 'incident',
              target_id: 'inc-intel-1',
              outcome: 'allowed',
              correlation_id: 'corr-xyz',
              metadata: { to_priority: 'P1' },
              created_at: '2026-12-12T10:14:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/postmortem/') && method === 'GET') {
        pirGetCount += 1;
        return jsonResponse({
          review: savedPir,
          incident_facts: {
            incident_id: 'inc-intel-1',
            incident_status: 'investigating',
            resolution_summary: '',
            detected_at: '2026-12-12T10:00:00Z',
            acknowledged_at: '2026-12-12T10:03:00Z',
            resolved_at: null,
            closed_at: null,
            suggested_timeline: [
              {
                timestamp: '2026-12-12T10:00:00Z',
                event_type: 'created',
                summary: 'Incident detected via High HTTP Latency',
              },
            ],
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/postmortem/') && method === 'PUT') {
        putPirPayload = JSON.parse(String(init?.body || '{}'));
        savedPir = {
          id: 'pir-99',
          organization: 'org-1',
          incident: 'inc-intel-1',
          status: (putPirPayload?.status as 'draft' | 'in_review') || 'draft',
          summary: String(putPirPayload?.summary || ''),
          root_cause: String(putPirPayload?.root_cause || ''),
          contributing_factors: (putPirPayload?.contributing_factors as string[]) || [],
          customer_and_service_impact: String(putPirPayload?.customer_and_service_impact || ''),
          detection_and_response_timeline: (putPirPayload?.detection_and_response_timeline as []) || [],
          resolution_actions: String(putPirPayload?.resolution_actions || ''),
          lessons_learned: String(putPirPayload?.lessons_learned || ''),
          follow_up_tasks: (putPirPayload?.follow_up_tasks as []) || [],
          affected_services: [{ id: 'svc-1', name: 'Payments API', slug: 'payments-api' }],
          created_by: 'u1',
          created_by_email: 'lead@acme.io',
          updated_by: 'u1',
          updated_by_email: 'lead@acme.io',
          published_by: null,
          published_by_email: null,
          published_at: null,
          created_at: '2026-12-12T11:00:00Z',
          updated_at: '2026-12-12T11:05:00Z',
        };
        return jsonResponse({ review: savedPir });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-intel-1/postmortem/publish/') && method === 'POST') {
        publishCalled = true;
        savedPir = {
          ...(savedPir as PostIncidentReviewDto),
          status: 'published',
          published_by: 'u1',
          published_by_email: 'lead@acme.io',
          published_at: '2026-12-12T11:10:00Z',
        };
        return jsonResponse({ review: savedPir });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderAt(
      <LiveIncidentDetailView orgSlug="acme" incidentId="inc-intel-1" />,
      '/org/acme/incidents/inc-intel-1',
      '/org/:orgSlug/incidents/:incidentId'
    );

    // 1. Update Priority on Overview
    const priSelector = await screen.findByLabelText(/Incident priority selector/i);
    fireEvent.change(priSelector, { target: { value: 'P1' } });
    fireEvent.click(screen.getByRole('button', { name: /Apply Priority/i }));

    await waitFor(() => {
      expect(incidentState.priority).toBe('P1');
      expect(
        (screen.getByRole('button', { name: /Apply Priority/i }) as HTMLButtonElement).disabled
      ).toBe(false);
    });

    // 2. Link secondary affected service & remove it
    fireEvent.change(screen.getByLabelText(/Select affected service/i), { target: { value: 'svc-2' } });
    fireEvent.change(screen.getByLabelText(/Impact role/i), { target: { value: 'downstream' } });
    const linkServiceBtn = screen.getByRole('button', { name: /^Link$/i }) as HTMLButtonElement;
    await waitFor(() => expect(linkServiceBtn.disabled).toBe(false));
    fireEvent.click(linkServiceBtn);

    await waitFor(() => {
      expect(screen.getByText('Billing Worker')).toBeTruthy();
      expect(screen.getByLabelText(/Remove affected service Billing Worker/i)).toBeTruthy();
    });

    const removeSvcBtn = screen.getByLabelText(/Remove affected service Billing Worker/i) as HTMLButtonElement;
    await waitFor(() => expect(removeSvcBtn.disabled).toBe(false));
    fireEvent.click(removeSvcBtn);
    await waitFor(() => {
      expect(screen.queryByLabelText(/Remove affected service Billing Worker/i)).toBeNull();
    });

    // 3. Switch to Alerts tab and link an existing alert
    fireEvent.click(screen.getByRole('button', { name: /Correlated Alerts/i }));
    const alertSelect = await screen.findByLabelText(/Select alert to link/i);
    fireEvent.change(alertSelect, { target: { value: 'alt-100' } });
    const linkAlertBtn = screen.getByRole('button', { name: /Link Alert/i }) as HTMLButtonElement;
    await waitFor(() => expect(linkAlertBtn.disabled).toBe(false));
    fireEvent.click(linkAlertBtn);

    await waitFor(() => {
      expect(screen.getByText('Checkout 5xx burst > 5%')).toBeTruthy();
    });

    // 4. Switch to Timeline & Notes / Audit tab and verify audit log entries
    fireEvent.click(screen.getByRole('button', { name: /Timeline & Notes/i }));
    await waitFor(() => {
      expect(screen.getByText('Incident Operational & Authorization Audit Logs')).toBeTruthy();
      expect(screen.getByText('incident.priority_updated')).toBeTruthy();
    });

    // Verify 403 audit log lock handling on deep-linked timeline view
    cleanup();
    auditLogsStatus = 403;
    renderAt(
      <LiveIncidentDetailView orgSlug="acme" incidentId="inc-intel-1" />,
      '/org/acme/incidents/inc-intel-1?tab=timeline',
      '/org/:orgSlug/incidents/:incidentId'
    );
    await waitFor(() => {
      expect(screen.getByText(/Viewing security audit logs requires audit\.view permission/i)).toBeTruthy();
    });

    // 5. Deep-link directly to ?tab=postmortem, edit, save draft, and publish
    cleanup();
    auditLogsStatus = 200;
    renderAt(
      <LiveIncidentDetailView orgSlug="acme" incidentId="inc-intel-1" />,
      '/org/acme/incidents/inc-intel-1?tab=postmortem',
      '/org/:orgSlug/incidents/:incidentId'
    );

    await waitFor(() => {
      expect(screen.getByText('Structured Post-Incident Review')).toBeTruthy();
      expect(screen.getByText('Incident detected via High HTTP Latency')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Executive Summary/i), {
      target: { value: 'Checkout latency spiked due to connection pool exhaustion.' },
    });
    fireEvent.change(screen.getByLabelText(/Root Cause Analysis/i), {
      target: { value: 'PgBouncer max_client_conn limit saturated after traffic shift.' },
    });

    // Add a follow-up action item with description
    fireEvent.click(screen.getByRole('button', { name: /Add Action Item/i }));
    fireEvent.change(screen.getByLabelText(/Action item title/i), {
      target: { value: 'Increase PgBouncer pool reserve' },
    });
    fireEvent.change(screen.getByPlaceholderText(/Implementation notes or acceptance criteria/i), {
      target: { value: 'Verify saturation alert at 70%' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Save Draft/i }));
    await waitFor(() => {
      expect(putPirPayload).toMatchObject({
        status: 'draft',
        summary: 'Checkout latency spiked due to connection pool exhaustion.',
        root_cause: 'PgBouncer max_client_conn limit saturated after traffic shift.',
      });
    });

    fireEvent.click(screen.getByRole('button', { name: /Publish Review/i }));
    await waitFor(() => {
      expect(publishCalled).toBe(true);
      expect(screen.getByText(/Published by lead@acme\.io/i)).toBeTruthy();
    });
    expect(pirGetCount).toBe(1);
    expect(
      (screen.getByLabelText(/Action item title/i) as HTMLInputElement).value
    ).toBe('Increase PgBouncer pool reserve');
  });
});
