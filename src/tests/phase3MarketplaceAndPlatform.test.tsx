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
import { LiveIncidentCollaborationTab } from '../components/collaboration/LiveIncidentCollaborationTab';
import { LiveExpertWorkspacePanel } from '../components/collaboration/LiveExpertWorkspacePanel';
import {
  AdminOrgsAndUsersPage,
} from '../pages/admin/AdminGovernancePages';
import {
  LiveAdminExpertsPanel,
  LiveAdminOrganizationsPanel,
  LiveAdminSupportSessionsPanel,
} from '../components/admin/LivePlatformGovernancePanels';
import { LiveOrgSettingsPanel } from '../components/governance/LiveOrgGovernancePanels';
import { OtelIntegrationPanel } from '../components/integrations/OtelIntegrationPanel';
import type { IncidentDto } from '../services/incidentApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderWithProviders(ui: React.ReactElement, route = '/', routePath = '/') {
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

const SAMPLE_INCIDENT: IncidentDto = {
  id: 'inc-31',
  organization: 'org-1',
  service: 'svc-1',
  service_name: 'Checkout API',
  service_slug: 'checkout-api',
  environment: 'env-1',
  environment_name: 'production',
  environment_slug: 'production',
  monitoring_module: 'software',
  title: 'PostgreSQL connection pool exhaustion',
  description: 'Checkout latency > 4s under peak load',
  severity: 'critical',
  status: 'investigating',
  source_alert: null,
  source_rule: null,
  source_rule_name: null,
  correlation_key: 'corr-inc-31',
  occurrence_count: 3,
  linked_alert_count: 2,
  first_detected_at: '2026-12-01T10:00:00Z',
  last_alert_at: '2026-12-01T10:02:00Z',
  created_by: 'u-org',
  created_by_membership: 'mem-1',
  assigned_to: null,
  assigned_to_email: null,
  assigned_membership: null,
  acknowledged_at: '2026-12-01T10:02:00Z',
  acknowledged_by: 'u-org',
  acknowledged_by_membership: 'mem-1',
  investigating_started_at: '2026-12-01T10:03:00Z',
  investigating_started_by: 'u-org',
  investigating_started_by_membership: 'mem-1',
  resolved_at: null,
  resolved_by: null,
  resolved_by_membership: null,
  resolution_summary: '',
  closed_at: null,
  closed_by: null,
  closed_by_membership: null,
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:03:00Z',
};

describe('Phase 3 Marketplace, Platform Governance, Support Access & Integration Delete', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('publishes an incident collaboration to the open marketplace and accepts a winning expert proposal', async () => {
    let collabState = {
      id: 'col-1',
      organization_id: 'org-1',
      organization_name: 'Acme Cloud',
      organization_slug: 'acme-cloud',
      incident_id: 'inc-31',
      incident_title: SAMPLE_INCIDENT.title,
      incident_severity: 'critical',
      incident_status: 'investigating',
      service_name: 'Checkout API',
      environment_name: 'production',
      monitoring_module: 'software',
      title: 'External DB Pool Audit',
      problem_description: 'Investigate checkout pool saturation',
      status: 'draft',
      is_open_marketplace: false,
      marketplace_published_at: null as string | null,
      budget_summary: '',
      submitted_proposal_count: 1,
      required_skills: [{ id: 'sk-1', slug: 'postgresql', name: 'PostgreSQL', category: 'database' }],
      selected_expert: null as null | {
        id: string;
        expert_handle: string;
        headline: string;
        availability_status: 'available';
        is_eligible_for_collaboration: boolean;
        skills: [];
      },
      invited_at: null,
      invitation_expires_at: null,
      responded_at: null,
      rejection_reason: '',
      resolution_status: 'not_submitted',
      proposed_resolution_summary: '',
      proposed_root_cause: '',
      proposed_remediation_steps: '',
      resolution_review_comment: '',
      completed_at: null,
      cancelled_at: null,
      active_grant: null as null | {
        id: string;
        status: 'active';
        starts_at: string;
        expires_at: string;
        revoked_at: null;
        is_currently_effective: boolean;
        scope: { allowed_actions: string[] };
      },
      active_evidence_share: {
        id: 'sh-1',
        version: 1,
        is_active: true,
        shared_scope: { categories: ['incident_summary', 'log_events'] },
        redaction_summary: { redacted_key_count: 2, triggered_rules: ['jwt_token'] },
        content_digest: 'abcdef1234567890abcdef1234567890',
        approved_by_email: 'owner@acme.io',
        approved_at: '2026-12-01T10:05:00Z',
        superseded_at: null,
        created_at: '2026-12-01T10:05:00Z',
      },
      created_at: '2026-12-01T10:04:00Z',
      updated_at: '2026-12-01T10:05:00Z',
    };

    let proposalRows = [
      {
        id: 'prop-1',
        collaboration_request_id: 'col-1',
        status: 'submitted',
        proposed_rate: '$130/hr',
        estimated_hours: '5 hrs',
        cover_note: '10 years tuning PgBouncer and Django connection pools',
        proposed_approach: 'Audit pool saturation telemetry and max_connections thresholds',
        review_comment: '',
        reviewed_at: null as string | null,
        withdrawn_at: null,
        expert: {
          id: 'exp-1',
          expert_handle: 'expert-db-pro',
          headline: 'Principal PostgreSQL SRE',
          availability_status: 'available',
          is_eligible_for_collaboration: true,
          skills: [],
        },
        created_at: '2026-12-01T10:10:00Z',
        updated_at: '2026-12-01T10:10:00Z',
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/collaborations/col-1/publish-marketplace/') && method === 'POST') {
        collabState = {
          ...collabState,
          status: 'requested',
          is_open_marketplace: true,
          marketplace_published_at: '2026-12-01T10:08:00Z',
          budget_summary: '$120/hr max',
        };
        return makeJsonResponse({ collaboration: collabState });
      }
      if (url.includes('/collaborations/col-1/proposals/prop-1/accept/') && method === 'POST') {
        const grantObj = {
          id: 'grant-1',
          status: 'active' as const,
          starts_at: '2026-12-01T10:15:00Z',
          expires_at: '2026-12-04T10:15:00Z',
          revoked_at: null,
          is_currently_effective: true,
          scope: { allowed_actions: ['read_sanitized_evidence', 'post_message'] },
        };
        collabState = {
          ...collabState,
          status: 'active',
          selected_expert: {
            id: 'exp-1',
            expert_handle: 'expert-db-pro',
            headline: 'Principal PostgreSQL SRE',
            availability_status: 'available',
            is_eligible_for_collaboration: true,
            skills: [],
          },
          active_grant: grantObj,
        };
        proposalRows = [
          {
            ...proposalRows[0],
            status: 'accepted',
            reviewed_at: '2026-12-01T10:15:00Z',
          },
        ];
        return makeJsonResponse({
          collaboration: collabState,
          proposal: proposalRows[0],
          grant: grantObj,
        });
      }
      if (url.includes('/collaborations/col-1/proposals/')) {
        return makeJsonResponse({ results: proposalRows });
      }
      if (url.includes('/collaborations/col-1/evidence-shares/')) {
        return makeJsonResponse({ results: [collabState.active_evidence_share] });
      }
      if (url.includes('/collaborations/col-1/messages/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/collaborations/col-1/')) {
        return makeJsonResponse({ collaboration: collabState });
      }
      if (url.includes('/collaborations/')) {
        return makeJsonResponse({ results: [collabState] });
      }
      if (url.includes('/experts/discover/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/knowledge-articles/')) {
        return makeJsonResponse({ results: [] });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders(
      <LiveIncidentCollaborationTab orgSlug="acme-cloud" incident={SAMPLE_INCIDENT} />
    );

    const budgetInput = await screen.findByLabelText(/Marketplace budget summary/i);
    fireEvent.change(budgetInput, { target: { value: '$120/hr max' } });
    fireEvent.click(screen.getByRole('button', { name: /Publish to Marketplace/i }));

    await waitFor(() => {
      expect(screen.getByText(/MARKETPLACE LIVE/i)).toBeTruthy();
    });

    expect(screen.getByText(/expert-db-pro/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Accept Proposal & Activate Grant/i }));

    await waitFor(() => {
      expect(screen.getByText(/STATE: ACTIVE/i)).toBeTruthy();
      expect(screen.getByText(/GRANT: ACTIVE/i)).toBeTruthy();
    });
  });

  it('allows an eligible expert to inspect sanitized marketplace opportunities, submit a proposal, and withdraw it', async () => {
    let submittedProposals: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/expert/profile/')) {
        return makeJsonResponse({
          expert_profile: {
            id: 'exp-1',
            email: 'expert@example.com',
            full_name: 'Elena SRE',
            headline: 'Distributed Tracing & DB Reliability Expert',
            professional_summary: '12 years experience',
            availability_status: 'available',
            is_verified: true,
            is_suspended: false,
            is_eligible_for_collaboration: true,
            skills: [{ id: 'sk-1', slug: 'postgresql', name: 'PostgreSQL', category: 'db' }],
          },
        });
      }
      if (url.includes('/expert/opportunities/opp-1/proposals/') && method === 'POST') {
        const created = {
          id: 'prop-99',
          collaboration_request_id: 'opp-1',
          collaboration_title: 'Open DB Latency Investigation',
          organization_name: 'Acme Cloud',
          service_name: 'Checkout API',
          status: 'submitted',
          proposed_rate: '$140/hr',
          estimated_hours: '6 hrs',
          cover_note: 'Deep PostgreSQL lock & pgbouncer triage',
          proposed_approach: 'Inspect wait events and query plans',
          review_comment: '',
          reviewed_at: null,
          withdrawn_at: null,
          created_at: '2026-12-01T11:00:00Z',
          updated_at: '2026-12-01T11:00:00Z',
        };
        submittedProposals = [created];
        return makeJsonResponse({ proposal: created }, 201);
      }
      if (url.includes('/expert/opportunities/opp-1/')) {
        return makeJsonResponse({
          opportunity: {
            id: 'opp-1',
            organization_name: 'Acme Cloud',
            organization_slug: 'acme-cloud',
            service_name: 'Checkout API',
            environment_name: 'production',
            monitoring_module: 'software',
            incident_severity: 'critical',
            title: 'Open DB Latency Investigation',
            problem_description: 'Sanitized summary of connection stalls',
            budget_summary: '$120 - $150/hr',
            marketplace_published_at: '2026-12-01T10:30:00Z',
            submitted_proposal_count: 0,
            required_skills: [{ id: 'sk-1', slug: 'postgresql', name: 'PostgreSQL', category: 'db' }],
          },
          evidence_share: {
            id: 'sh-1',
            version: 1,
            is_active: true,
            shared_scope: { categories: ['incident_summary'] },
            redaction_summary: { redacted_key_count: 1, triggered_rules: ['bearer_token'] },
            content_digest: '99887766554433221100',
            approved_at: '2026-12-01T10:25:00Z',
            shared_payload: { incident_summary: { severity: 'critical', redacted: true } },
          },
          own_proposal: null,
        });
      }
      if (url.includes('/expert/opportunities/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'opp-1',
              organization_name: 'Acme Cloud',
              organization_slug: 'acme-cloud',
              service_name: 'Checkout API',
              environment_name: 'production',
              monitoring_module: 'software',
              incident_severity: 'critical',
              title: 'Open DB Latency Investigation',
              problem_description: 'Sanitized summary of connection stalls',
              budget_summary: '$120 - $150/hr',
              marketplace_published_at: '2026-12-01T10:30:00Z',
              submitted_proposal_count: 0,
              required_skills: [],
            },
          ],
        });
      }
      if (url.includes('/expert/proposals/prop-99/withdraw/') && method === 'POST') {
        submittedProposals = [
          {
            ...submittedProposals[0],
            status: 'withdrawn',
            withdrawn_at: '2026-12-01T11:05:00Z',
          },
        ];
        return makeJsonResponse({ proposal: submittedProposals[0] });
      }
      if (url.includes('/expert/proposals/')) {
        return makeJsonResponse({ results: submittedProposals });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders(<LiveExpertWorkspacePanel defaultFocus="opportunities" />);

    const inspectBtn = await screen.findByRole('button', { name: /Inspect & Propose/i });
    fireEvent.click(inspectBtn);

    await waitFor(() => {
      expect(screen.getByText(/998877665544/i)).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Proposal cover note/i), {
      target: { value: 'Deep PostgreSQL lock & pgbouncer triage' },
    });
    fireEvent.change(screen.getByLabelText(/Proposed approach/i), {
      target: { value: 'Inspect wait events and query plans' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Submit Proposal/i }));

    const withdrawBtn = await screen.findByRole('button', { name: /Withdraw Proposal/i });
    fireEvent.click(withdrawBtn);

    await waitFor(() => {
      expect(screen.getByText('WITHDRAWN')).toBeTruthy();
    });
  });

  it('enforces superuser gate with LiveBackendErrorGate on 403 and supports org & expert moderation', async () => {
    const forbiddenFetch = vi.fn(async () =>
      makeJsonResponse({ detail: 'Platform governance endpoints require superuser privileges.' }, 403)
    );
    vi.stubGlobal('fetch', forbiddenFetch);

    renderWithProviders(<AdminOrgsAndUsersPage />);

    await waitFor(() => {
      expect(screen.getByText(/superuser privileges/i)).toBeTruthy();
    });

    cleanup();

    let orgStatus = 'active';
    let expertPermitted = false;

    const adminFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/api/v1/platform/organizations/org-1/suspend/') && method === 'POST') {
        orgStatus = 'suspended';
        return makeJsonResponse({
          organization: {
            id: 'org-1',
            name: 'Acme Cloud',
            slug: 'acme-cloud',
            status: orgStatus,
            industry: 'FinTech',
            primary_contact_email: 'ops@acme.io',
            member_count: 6,
            service_count: 3,
            open_incident_count: 1,
            collaboration_count: 1,
            created_at: '2026-12-01T00:00:00Z',
          },
        });
      }
      if (url.includes('/api/v1/platform/organizations/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'org-1',
              name: 'Acme Cloud',
              slug: 'acme-cloud',
              status: orgStatus,
              industry: 'FinTech',
              primary_contact_email: 'ops@acme.io',
              member_count: 6,
              service_count: 3,
              open_incident_count: 1,
              collaboration_count: 1,
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/api/v1/platform/experts/exp-1/verify/') && method === 'POST') {
        expertPermitted = true;
        return makeJsonResponse({
          expert: {
            id: 'exp-1',
            user_id: 'u-exp-1',
            user_email: 'elena@experts.dev',
            full_name: 'Elena SRE',
            headline: 'OTel Specialist',
            availability_status: 'available',
            is_verified: true,
            is_suspended: false,
            is_collaboration_permitted: true,
            skill_names: ['opentelemetry'],
            created_at: '2026-12-01T00:00:00Z',
          },
        });
      }
      if (url.includes('/api/v1/platform/experts/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'exp-1',
              user_id: 'u-exp-1',
              user_email: 'elena@experts.dev',
              full_name: 'Elena SRE',
              headline: 'OTel Specialist',
              availability_status: 'available',
              is_verified: expertPermitted,
              is_suspended: false,
              is_collaboration_permitted: expertPermitted,
              skill_names: ['opentelemetry'],
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', adminFetch);

    renderWithProviders(<LiveAdminOrganizationsPanel />);

    const suspendBtn = await screen.findByRole('button', { name: 'Suspend' });
    fireEvent.click(suspendBtn);

    const reasonInput = await screen.findByPlaceholderText(/Compliance review or billing resolution/i);
    fireEvent.change(reasonInput, { target: { value: 'Security policy hold pending review' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm Suspend/i }));

    await waitFor(() => {
      expect(screen.getByText('SUSPENDED')).toBeTruthy();
    });

    cleanup();

    renderWithProviders(<LiveAdminExpertsPanel />);
    const verifyBtn = await screen.findByRole('button', { name: 'Verify' });
    fireEvent.click(verifyBtn);

    await waitFor(() => {
      expect(screen.getByText('VERIFIED')).toBeTruthy();
    });
  });

  it('completes the consented support session lifecycle across Platform request and Organization approval/revocation', async () => {
    let supportSession = {
      id: 'sess-1',
      organization_id: 'org-1',
      organization_name: 'Acme Cloud',
      organization_slug: 'acme-cloud',
      requested_by_email: 'platform-admin@logbridge.io',
      approved_by_email: null as string | null,
      status: 'requested',
      reason: 'Inspect OTLP exporter queue metadata',
      scope_summary: 'read_only_operational_metadata',
      requested_duration_hours: 4,
      denial_reason: '',
      starts_at: null as string | null,
      expires_at: null as string | null,
      revoked_at: null as string | null,
      is_currently_effective: false,
      created_at: '2026-12-01T12:00:00Z',
    };
    let sessions: Array<typeof supportSession> = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/api/v1/platform/organizations/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'org-1',
              name: 'Acme Cloud',
              slug: 'acme-cloud',
              status: 'active',
              industry: 'FinTech',
              primary_contact_email: 'ops@acme.io',
              member_count: 6,
              service_count: 3,
              open_incident_count: 1,
              collaboration_count: 1,
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/api/v1/platform/support-sessions/') && method === 'POST') {
        sessions = [supportSession];
        return makeJsonResponse({ support_session: supportSession }, 201);
      }
      if (url.includes('/api/v1/platform/support-sessions/')) {
        return makeJsonResponse({ results: sessions });
      }
      if (url.includes('/api/v1/organizations/acme-cloud/support-sessions/sess-1/approve/') && method === 'POST') {
        supportSession = {
          ...supportSession,
          status: 'active',
          approved_by_email: 'owner@acme.io',
          starts_at: '2026-12-01T12:05:00Z',
          expires_at: '2026-12-01T16:05:00Z',
          is_currently_effective: true,
        };
        sessions = [supportSession];
        return makeJsonResponse({ support_session: supportSession });
      }
      if (url.includes('/api/v1/organizations/acme-cloud/support-sessions/sess-1/revoke/') && method === 'POST') {
        supportSession = {
          ...supportSession,
          status: 'revoked',
          revoked_at: '2026-12-01T12:10:00Z',
          is_currently_effective: false,
        };
        sessions = [supportSession];
        return makeJsonResponse({ support_session: supportSession });
      }
      if (url.includes('/api/v1/organizations/acme-cloud/support-sessions/')) {
        return makeJsonResponse({ results: sessions });
      }
      if (url.includes('/api/v1/organizations/acme-cloud/')) {
        return makeJsonResponse({
          organization: {
            id: 'org-1',
            name: 'Acme Cloud',
            slug: 'acme-cloud',
            legal_name: 'Acme Cloud Inc.',
            industry: 'FinTech',
            website: 'https://acme.io',
            primary_contact_email: 'ops@acme.io',
            country_code: 'US',
            timezone_name: 'UTC',
            status: 'active',
          },
        });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders(<LiveAdminSupportSessionsPanel />);

    const justificationInput = await screen.findByPlaceholderText(/Inspect stuck OTLP exporter metadata/i);
    fireEvent.change(justificationInput, {
      target: { value: 'Inspect OTLP exporter queue metadata' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Request Support Access/i }));

    await waitFor(() => {
      expect(screen.getByText('REQUESTED')).toBeTruthy();
    });

    cleanup();

    renderWithProviders(<LiveOrgSettingsPanel orgSlug="acme-cloud" />);

    const approveBtn = await screen.findByRole('button', { name: /Approve Access/i });
    fireEvent.click(approveBtn);

    const revokeBtn = await screen.findByRole('button', { name: /Revoke Session/i });
    expect(screen.getByText('ACTIVE')).toBeTruthy();
    fireEvent.click(revokeBtn);

    await waitFor(() => {
      expect(screen.getByText('REVOKED')).toBeTruthy();
    });
  });

  it('archives an OpenTelemetry integration via DELETE confirmation dialog and surfaces 403 errors cleanly', async () => {
    let archived = false;
    let denyDelete = true;

    const integrationObj = {
      id: 'int-1',
      organization: 'org-1',
      service: 'svc-1',
      service_slug: 'checkout-api',
      environment: 'env-1',
      environment_slug: 'production',
      monitoring_module: 'software',
      definition: 'def-otel',
      definition_code: 'opentelemetry_otlp',
      name: 'Checkout Prod OTLP',
      status: 'active',
      health_state: 'healthy',
      config: { enable_logs: true, enable_metrics: true },
      config_version: 1,
      otlp_logs_path: '/api/v1/otlp/v1/logs',
      otlp_metrics_path: '/api/v1/otlp/v1/metrics',
      last_success_at: '2026-12-01T10:00:00Z',
      last_failure_at: null,
      last_error_code: '',
      last_error_summary: '',
      created_at: '2026-12-01T09:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/integrations/int-1/') && method === 'DELETE') {
        if (denyDelete) {
          return makeJsonResponse({ detail: 'Missing integration.delete permission.' }, 403);
        }
        archived = true;
        return makeJsonResponse({
          integration: { ...integrationObj, status: 'archived', health_state: 'archived' },
          revoked_credentials_count: 1,
        });
      }
      if (url.includes('/integrations/int-1/credentials/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/integrations/')) {
        return makeJsonResponse({ results: archived ? [] : [integrationObj] });
      }
      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: [{ id: 'env-1', name: 'Production', slug: 'production' }] });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: [{ id: 'svc-1', name: 'Checkout API', slug: 'checkout-api' }] });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders(
      <OtelIntegrationPanel
        orgSlug="acme-cloud"
        canManage={true}
        canDelete={true}
        clientOptions={{}}
        onBearerTokenChange={() => {}}
      />
    );

    const disconnectBtn = await screen.findByRole('button', { name: 'Disconnect' });
    fireEvent.click(disconnectBtn);
    fireEvent.click(await screen.findByRole('button', { name: /Disconnect & Archive/i }));

    await waitFor(() => {
      expect(screen.getByText(/Missing integration\.delete permission/i)).toBeTruthy();
    });
    expect(screen.getAllByText('Checkout Prod OTLP').length).toBeGreaterThan(0);

    denyDelete = false;
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    fireEvent.click(await screen.findByRole('button', { name: /Disconnect & Archive/i }));

    await waitFor(() => {
      expect(screen.getByText(/No OpenTelemetry Integrations Configured/i)).toBeTruthy();
    });
  });
});
