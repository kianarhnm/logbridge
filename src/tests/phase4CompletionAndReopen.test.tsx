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
import { AppRoutes } from '../app/router';
import { STORAGE_KEYS } from '../services/storageService';
import { clearTokenRefreshHandler } from '../services/authApiService';
import { LiveIncidentDetailView } from '../components/incidents/LiveIncidentDetailView';
import { LiveAdminSupportSessionsPanel } from '../components/admin/LivePlatformGovernancePanels';
import { AdminMarketplaceOpsPage } from '../pages/admin/AdminGovernancePages';
import { OrgSanitizationPage } from '../pages/organization/OrgPrivacyAndExpertPages';
import { ExpertRequestDetailPage } from '../pages/expert/ExpertCasesAndCollaborationPages';
import type { IncidentDto } from '../services/incidentApiService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderAppAt(initialRoute: string, lang: 'fa' | 'en' = 'en') {
  window.localStorage.clear();
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialRoute]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

function renderRouteElement(ui: React.ReactElement, route: string, routePath: string) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[route]}>
            <Routes>
              <Route path={routePath} element={ui} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 4 Backend-Frontend Completion, Incident Reopen & Platform Admin Routing', () => {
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

  it('redirects backend platform admin to /admin after login and blocks non-admin backend users', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-admin' });
      if (url.endsWith('/api/v1/auth/login/')) {
        return jsonResponse({
          access: 'platform-admin-jwt',
          token_type: 'Bearer',
          expires_in: 900,
          user: {
            id: 'usr-admin-1',
            email: 'root@logbridge.io',
            account_status: 'active',
            email_verified: true,
            is_platform_admin: true,
          },
        });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: {
            id: 'usr-admin-1',
            email: 'root@logbridge.io',
            account_status: 'active',
            is_platform_admin: true,
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) return jsonResponse({ results: [] });
      if (url.endsWith('/api/v1/expert/profile/')) return jsonResponse({}, 404);
      if (url.endsWith('/api/v1/platform/overview/')) {
        return jsonResponse({
          organizations_total: 4,
          organizations_active: 4,
          organizations_suspended: 0,
          experts_total: 9,
          experts_verified: 7,
          collaborations_active: 3,
          open_incidents_total: 6,
          support_sessions_active: 1,
        });
      }
      if (url.endsWith('/api/v1/platform/audit-logs/')) {
        return jsonResponse({ results: [] });
      }
      return jsonResponse({ results: [] });
    }) as typeof fetch;

    renderAppAt('/login', 'en');

    const emailInput = await screen.findByLabelText(/Account Email/i);
    fireEvent.change(emailInput, { target: { value: 'root@logbridge.io' } });
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'AdminPass123!' } });
    fireEvent.submit(emailInput.closest('form')!);

    await waitFor(() => {
      expect(screen.getByText(/LogBridge Platform Governance Overview/i)).toBeTruthy();
    });

    cleanup();

    // Verify RequireAdminGuard blocks non-admin backend sessions
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-user' });
      if (url.endsWith('/api/v1/auth/refresh/')) {
        return jsonResponse({ access: 'org-jwt', token_type: 'Bearer', expires_in: 900 });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: {
            id: 'usr-org-1',
            email: 'ops@acme.io',
            account_status: 'active',
            is_platform_admin: false,
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({
          results: [
            {
              organization: { id: 'org-1', name: 'Acme', slug: 'acme', status: 'active' },
              membership: { id: 'm1', user_id: 'usr-org-1', email: 'ops@acme.io', status: 'active', is_owner: true, joined_at: null, created_at: '' },
            },
          ],
        });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    window.localStorage.setItem(STORAGE_KEYS.BACKEND_SESSION_HINT, '1');
    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/admin']}>
              <AppRoutes />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/403 \/\/ ACCESS RESTRICTED/i)).toBeTruthy();
    });
  });

  it('reopens a resolved incident via LiveIncidentDetailView and records timeline audit event', async () => {
    let incidentState: IncidentDto = {
      id: 'inc-reopen-1',
      organization: 'org-1',
      service: 'svc-1',
      service_name: 'Payment API',
      service_slug: 'payment-api',
      environment: 'env-1',
      environment_name: 'production',
      environment_slug: 'production',
      monitoring_module: 'software',
      title: 'Gateway 504 Timeout Surge',
      description: 'Upstream timeout burst on checkout endpoint',
      severity: 'critical',
      status: 'resolved',
      source_alert: null,
      source_rule: null,
      source_rule_name: 'High HTTP 5xx Rate',
      correlation_key: 'payment-504',
      occurrence_count: 2,
      linked_alert_count: 1,
      first_detected_at: '2026-12-01T08:00:00Z',
      last_alert_at: '2026-12-01T08:15:00Z',
      created_by: 'u1',
      created_by_membership: 'm1',
      assigned_to: null,
      assigned_to_email: null,
      assigned_membership: null,
      acknowledged_at: '2026-12-01T08:03:00Z',
      acknowledged_by: 'u1',
      acknowledged_by_membership: 'm1',
      investigating_started_at: '2026-12-01T08:05:00Z',
      investigating_started_by: 'u1',
      investigating_started_by_membership: 'm1',
      resolved_at: '2026-12-01T08:45:00Z',
      resolved_by: 'u1',
      resolved_by_membership: 'm1',
      resolution_summary: 'Scaled upstream pool',
      closed_at: null,
      closed_by: null,
      closed_by_membership: null,
      created_at: '2026-12-01T08:00:00Z',
      updated_at: '2026-12-01T08:45:00Z',
    };

    let timelineEvents = [
      {
        id: 'ev-1',
        event_type: 'incident.resolved',
        summary: 'Resolved: Scaled upstream pool',
        actor_email: 'ops@acme.io',
        occurred_at: '2026-12-01T08:45:00Z',
        metadata: {},
      },
    ];

    let reopenPayload: Record<string, unknown> | null = null;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-1' });
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-reopen-1/')) {
        return jsonResponse({ incident: incidentState });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-reopen-1/timeline/')) {
        return jsonResponse({ results: timelineEvents });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-reopen-1/evidence/')) {
        return jsonResponse({
          incident_id: incidentState.id,
          linked_alerts: [],
          log_events: [],
          metric_series: [],
          service_health: {
            service_slug: 'payment-api',
            environment_slug: 'production',
            integrations: [],
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/authz/me/')) {
        return jsonResponse({
          is_owner: true,
          effective_permissions: ['incident.view', 'incident.reopen', 'incident.resolve', 'incident.close'],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme/members/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/organizations/acme/incidents/inc-reopen-1/reopen/') && init?.method === 'POST') {
        reopenPayload = JSON.parse(String(init.body || '{}'));
        incidentState = {
          ...incidentState,
          status: (reopenPayload?.target_status as 'open' | 'investigating') || 'investigating',
          resolved_at: null,
          resolved_by: null,
          closed_at: null,
          closed_by: null,
        };
        timelineEvents = [
          {
            id: 'ev-2',
            event_type: 'incident.reopened',
            summary: `Reopened (${incidentState.status}): ${String(reopenPayload?.reason || '')}`,
            actor_email: 'ops@acme.io',
            occurred_at: '2026-12-01T09:05:00Z',
            metadata: {},
          },
          ...timelineEvents,
        ];
        return jsonResponse({ incident: incidentState });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderRouteElement(
      <LiveIncidentDetailView orgSlug="acme" incidentId="inc-reopen-1" />,
      '/org/acme/incidents/inc-reopen-1',
      '/org/:orgSlug/incidents/:incidentId'
    );

    const reopenBtn = await screen.findByRole('button', { name: /Reopen Incident/i });
    fireEvent.click(reopenBtn);

    const targetSelect = await screen.findByLabelText(/Target Status/i);
    fireEvent.change(targetSelect, { target: { value: 'investigating' } });

    const reasonBox = screen.getByLabelText(/Reopen Reason/i);
    fireEvent.change(reasonBox, {
      target: { value: '504 timeouts returned immediately after canary shift' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Confirm Reopen/i }));

    await waitFor(() => {
      expect(reopenPayload).toEqual({
        reason: '504 timeouts returned immediately after canary shift',
        target_status: 'investigating',
      });
      expect(screen.getAllByText('INVESTIGATING').length).toBeGreaterThan(0);
    });
  });

  it('supports consented read-only org inspection in support sessions and filters live marketplace ops', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/platform/organizations/')) {
        return jsonResponse({
          results: [{ id: 'org-1', name: 'Acme Cloud', slug: 'acme-cloud', status: 'active' }],
        });
      }
      if (url.endsWith('/api/v1/platform/support-sessions/')) {
        return jsonResponse({
          results: [
            {
              id: 'sess-1',
              organization_id: 'org-1',
              organization_name: 'Acme Cloud',
              organization_slug: 'acme-cloud',
              requested_by_email: 'admin@logbridge.io',
              approved_by_email: 'owner@acme.io',
              reason: 'Inspect stuck OTLP exporter config',
              scope_summary: 'read-only metadata',
              status: 'active',
              is_currently_effective: true,
              requested_duration_hours: 4,
              approved_at: '2026-12-01T10:00:00Z',
              expires_at: '2026-12-01T14:00:00Z',
              created_at: '2026-12-01T09:50:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/platform/support-sessions/sess-1/inspect/')) {
        return jsonResponse({
          session: {
            id: 'sess-1',
            status: 'active',
            is_currently_effective: true,
          },
          organization: {
            id: 'org-1',
            name: 'Acme Cloud',
            slug: 'acme-cloud',
            industry: 'Fintech',
            status: 'active',
          },
          counts: {
            active_members: 12,
            services_total: 5,
            active_alerts: 2,
            open_incidents: 1,
            active_collaborations: 1,
          },
          services: [
            {
              id: 'svc-1',
              name: 'Checkout',
              slug: 'checkout',
              service_type: 'api',
              environment_count: 2,
              active_integration_count: 1,
            },
          ],
          recent_incidents: [
            {
              id: 'inc-1',
              title: 'Redis failover lag',
              severity: 'high',
              status: 'investigating',
              created_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/api/v1/platform/marketplace/')) {
        return jsonResponse({
          results: [
            {
              id: 'col-9',
              title: 'Kafka Consumer Lag Investigation',
              organization_id: 'org-1',
              organization_name: 'Acme Cloud',
              organization_slug: 'acme-cloud',
              service_slug: 'order-worker',
              incident_severity: 'high',
              status: 'active',
              is_open_marketplace: true,
              approved_share_count: 2,
              proposal_count: 3,
              submitted_proposal_count: 2,
              active_grant_count: 1,
              selected_expert_email: 'db.guru@logbridge.io',
              resolution_status: 'submitted',
            },
          ],
        });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderRouteElement(
      <LiveAdminSupportSessionsPanel onSwitchToDemo={() => undefined} />,
      '/admin/support',
      '/admin/support'
    );

    const inspectBtn = await screen.findByRole('button', { name: /Inspect Org \(Read-Only\)/i });
    fireEvent.click(inspectBtn);

    await waitFor(() => {
      expect(screen.getByText(/Sanitized metadata only — raw payloads excluded/i)).toBeTruthy();
      expect(screen.getByText(/Redis failover lag/i)).toBeTruthy();
      expect(screen.getByText(/checkout \(api\)/i)).toBeTruthy();
    });

    cleanup();

    renderRouteElement(<AdminMarketplaceOpsPage />, '/admin/marketplace', '/admin/marketplace');

    await waitFor(() => {
      expect(screen.getByText(/Kafka Consumer Lag Investigation/i)).toBeTruthy();
      expect(screen.getByText(/2 SHARED/i)).toBeTruthy();
      expect(screen.getByText(/db\.guru@logbridge\.io/i)).toBeTruthy();
    });
  });

  it('previews and approves sanitized evidence shares in OrgSanitizationPage and submits expert proposal in ExpertRequestDetailPage', async () => {
    const sharesList: Array<Record<string, unknown>> = [];
    let proposalSubmittedPayload: Record<string, unknown> | null = null;

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-collab' });
      if (url.endsWith('/api/v1/organizations/acme-live/collaborations/')) {
        return jsonResponse({
          results: [
            {
              id: '11111111-1111-4111-8111-111111111111',
              organization_id: 'org-live',
              organization_name: 'Acme Live',
              organization_slug: 'acme-live',
              incident_id: 'inc-live-1',
              incident_title: 'DB Pool Saturation',
              incident_severity: 'critical',
              incident_status: 'investigating',
              service_name: 'Billing API',
              environment_name: 'production',
              monitoring_module: 'software',
              title: 'Pool Exhaustion Triage',
              problem_description: 'Need external postgres pool diagnosis',
              status: 'draft',
              is_open_marketplace: false,
              marketplace_published_at: null,
              budget_summary: '$150/hr',
              submitted_proposal_count: 0,
              required_skills: [],
              selected_expert: null,
              invited_at: null,
              invitation_expires_at: null,
              responded_at: null,
              rejection_reason: '',
              resolution_status: 'none',
              proposed_resolution_summary: '',
              proposed_root_cause: '',
              proposed_remediation_steps: '',
              resolution_review_comment: '',
              completed_at: null,
              cancelled_at: null,
              active_grant: null,
              created_at: '2026-12-01T10:00:00Z',
              updated_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/organizations/acme-live/authz/me/')) {
        return jsonResponse({
          is_owner: true,
          effective_permissions: ['collaboration.evidence.approve', 'collaboration.evidence.share'],
        });
      }
      if (
        url.endsWith('/api/v1/organizations/acme-live/collaborations/11111111-1111-4111-8111-111111111111/evidence-shares/') &&
        (!init?.method || init.method === 'GET')
      ) {
        return jsonResponse({ results: sharesList });
      }
      if (
        url.endsWith('/api/v1/organizations/acme-live/collaborations/11111111-1111-4111-8111-111111111111/evidence-preview/') &&
        init?.method === 'POST'
      ) {
        return jsonResponse({
          preview: {
            shared_scope: { categories: ['incident_summary', 'alerts', 'log_events', 'service_health'] },
            redaction_summary: {
              redacted_key_count: 4,
              triggered_rules: ['jwt_bearer', 'pg_dsn_password'],
            },
            content_digest: 'sha256-abcdef1234567890',
            shared_payload: {
              incident_summary: { title: 'DB Pool Saturation' },
              log_events: [{ msg: 'connect timeout [REDACTED]' }],
            },
          },
        });
      }
      if (
        url.endsWith('/api/v1/organizations/acme-live/collaborations/11111111-1111-4111-8111-111111111111/evidence-shares/') &&
        init?.method === 'POST'
      ) {
        const share = {
          id: 'sh-1',
          version: 1,
          content_digest: 'sha256-abcdef1234567890',
          shared_scope: { categories: ['incident_summary', 'alerts', 'log_events', 'service_health'] },
          redaction_summary: { redacted_key_count: 4, triggered_rules: ['jwt_bearer'] },
          approved_by_email: 'owner@acme-live.io',
          approved_at: '2026-12-01T10:15:00Z',
        };
        sharesList.unshift(share);
        return jsonResponse({ evidence_share: share }, 201);
      }
      if (url.endsWith('/api/v1/expert/opportunities/22222222-2222-4222-8222-222222222222/')) {
        return jsonResponse({
          opportunity: {
            id: '22222222-2222-4222-8222-222222222222',
            organization_name: 'Acme Live',
            monitoring_module: 'software',
            service_name: 'Billing API',
            title: 'Pool Exhaustion Triage',
            problem_description: 'Diagnose connection starvation',
            incident_severity: 'critical',
            budget_summary: '$140/hr max',
            required_skills: [{ id: 'sk-1', slug: 'postgresql', name: 'PostgreSQL', category: 'db' }],
          },
          evidence_share: {
            id: 'sh-1',
            version: 2,
            content_digest: 'sha256-fedcba0987654321',
            redaction_summary: { redacted_key_count: 3 },
            shared_payload: { sanitized_note: 'No secrets included' },
          },
          own_proposal: null,
        });
      }
      if (
        url.endsWith('/api/v1/expert/opportunities/22222222-2222-4222-8222-222222222222/proposals/') &&
        init?.method === 'POST'
      ) {
        proposalSubmittedPayload = JSON.parse(String(init.body || '{}'));
        return jsonResponse({
          proposal: {
            id: 'prop-1',
            status: 'submitted',
            ...proposalSubmittedPayload,
          },
        }, 201);
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderRouteElement(
      <OrgSanitizationPage />,
      '/org/acme-live/sanitization',
      '/org/:orgSlug/sanitization'
    );

    const previewBtn = await screen.findByRole('button', { name: /Preview Sanitized Evidence/i });
    fireEvent.click(previewBtn);

    await waitFor(() => {
      expect(screen.getByText(/Redacted keys: 4/i)).toBeTruthy();
      expect(screen.getByText(/Triggered rules: jwt_bearer, pg_dsn_password/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Approve & Share Evidence Snapshot/i }));

    await waitFor(() => {
      expect(screen.getByText(/Approved Evidence Share History \(1\)/i)).toBeTruthy();
    });

    cleanup();

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/expert/requests/22222222-2222-4222-8222-222222222222']}>
              <Routes>
                <Route path="/expert/requests/:requestId" element={<ExpertRequestDetailPage />} />
                <Route path="/expert/proposals" element={<div>Proposals Submitted Route</div>} />
              </Routes>
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(() => {
      expect(screen.getByText(/Approved Sanitized Evidence Snapshot/i)).toBeTruthy();
      expect(screen.getByText(/Redacted keys: 3/i)).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Cover Note/i), {
      target: { value: '12 years optimizing PgBouncer and PostgreSQL pools.' },
    });
    fireEvent.change(screen.getByLabelText(/Proposed Diagnostic Approach/i), {
      target: { value: 'Inspect pg_stat_activity wait events and tune pool reserve.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Submit Proposal/i }));

    await waitFor(() => {
      expect(proposalSubmittedPayload).toEqual({
        proposed_rate: '$120/hr',
        estimated_hours: '4–6 hrs',
        cover_note: '12 years optimizing PgBouncer and PostgreSQL pools.',
        proposed_approach: 'Inspect pg_stat_activity wait events and tune pool reserve.',
      });
      expect(screen.getByText('Proposals Submitted Route')).toBeTruthy();
    });
  });
});
