/**
 * @vitest-environment jsdom
 */
import React from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { AppRoutes } from '../app/router';
import { STORAGE_KEYS } from '../services/storageService';

const ORG_ID = '11111111-1111-1111-1111-111111111111';
const SERVICE_ID = '22222222-2222-2222-2222-222222222222';
const ENV_ID = '33333333-3333-3333-3333-333333333333';
const INCIDENT_ID = '44444444-4444-4444-4444-444444444444';
const COLLAB_ID = '55555555-5555-5555-5555-555555555555';
const EXPERT_ID = '66666666-6666-6666-6666-666666666666';
const SHARE_ID = '77777777-7777-7777-7777-777777777777';
const KB_ID = '88888888-8888-8888-8888-888888888888';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderCollabRoute(route: string, accountId: string, lang: 'en' | 'fa' = 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
  localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, accountId);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[route]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 2.2 Secure Expert Collaboration Frontend Integration (Mocked Fetch)', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('drives organization incident collaboration workflow: request -> discover -> invite -> sanitize preview -> approve snapshot -> room -> review -> KB publish', async () => {
    let collabRecord: Record<string, unknown> | null = null;
    const shares: Array<Record<string, unknown>> = [];
    const roomMessages: Array<Record<string, unknown>> = [];
    const kbList: Array<Record<string, unknown>> = [];

    const expertSummary = {
      id: EXPERT_ID,
      expert_handle: '@priya_sre',
      headline: 'Principal OpenTelemetry & PostgreSQL Reliability Expert',
      professional_summary: 'Specializes in high-throughput order-api failures.',
      availability_status: 'available',
      skills: [{ id: 's1', name: 'OpenTelemetry', slug: 'opentelemetry', description: '' }],
      is_collaboration_permitted: true,
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/api/v1/auth/csrf/')) {
        return jsonResponse({ csrfToken: 'csrf-collab-1' });
      }
      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization: { id: ORG_ID, slug: 'hypershop', name: 'HyperShop', status: 'active' },
          membership: {
            id: 'm1',
            user_id: 'u1',
            email: 'owner@hypershop.io',
            status: 'active',
            is_owner: true,
            joined_at: null,
            created_at: '2026-12-01T00:00:00Z',
          },
          is_owner: true,
          effective_permissions: [
            'incident.view',
            'expert_request.view',
            'expert_request.create',
            'expert_request.invite',
            'evidence.view',
            'evidence.sanitize',
            'evidence.approve',
            'collaboration.manage',
            'resolution_report.review',
            'knowledge.view',
            'knowledge.create',
            'knowledge.approve',
            'knowledge.publish',
          ],
        });
      }
      if (url.includes('/members/')) return jsonResponse({ results: [] });
      if (url.includes(`/incidents/${INCIDENT_ID}/timeline/`)) return jsonResponse({ results: [] });
      if (url.includes(`/incidents/${INCIDENT_ID}/alerts/`)) return jsonResponse({ results: [] });
      if (url.includes(`/incidents/${INCIDENT_ID}/evidence/`)) {
        return jsonResponse({
          incident_id: INCIDENT_ID,
          log_events: [],
          metric_series: [],
          service_health: {
            service_id: SERVICE_ID,
            service_name: 'Order API',
            service_slug: 'order-api',
            service_type: 'application',
            criticality: 'tier_1_critical',
            lifecycle_status: 'active',
            owner_team_name: 'Commerce Core',
            environment: null,
            active_alerts_count: 1,
            active_incidents_count: 1,
            integrations: [],
            dependencies: { depends_on: [], depended_on_by: [] },
          },
        });
      }
      if (url.includes(`/incidents/${INCIDENT_ID}/`) && method === 'GET') {
        return jsonResponse({
          incident: {
            id: INCIDENT_ID,
            organization: ORG_ID,
            service: SERVICE_ID,
            service_name: 'Order API',
            service_slug: 'order-api',
            environment: ENV_ID,
            environment_name: 'Staging',
            environment_slug: 'staging',
            monitoring_module: 'SOFTWARE',
            title: 'ORDER_PROCESSING_FAILURE',
            description: 'High 5xx failure rate on order-api checkout path.',
            severity: 'critical',
            status: 'investigating',
            source_alert: null,
            source_rule: null,
            source_rule_name: 'Order Error Rate',
            correlation_key: 'rule:1',
            occurrence_count: 3,
            linked_alert_count: 1,
            first_detected_at: '2026-12-01T10:00:00Z',
            last_alert_at: '2026-12-01T10:05:00Z',
            created_by: null,
            created_by_membership: null,
            assigned_to: null,
            assigned_to_email: null,
            assigned_membership: null,
            acknowledged_at: null,
            acknowledged_by: null,
            acknowledged_by_membership: null,
            investigating_started_at: null,
            investigating_started_by: null,
            investigating_started_by_membership: null,
            resolved_at: null,
            resolved_by: null,
            resolved_by_membership: null,
            resolution_summary: '',
            closed_at: null,
            closed_by: null,
            closed_by_membership: null,
            created_at: '2026-12-01T10:00:00Z',
            updated_at: '2026-12-01T10:05:00Z',
          },
        });
      }

      if (url.includes('/experts/')) {
        return jsonResponse({ results: [expertSummary] });
      }
      if (url.includes('/collaborations/') && method === 'POST' && !url.includes('/invite/') && !url.includes('/evidence-') && !url.includes('/messages/') && !url.includes('/review-resolution/')) {
        const body = JSON.parse(String(init?.body || '{}')) as { title: string; problem_description: string };
        collabRecord = {
          id: COLLAB_ID,
          organization_id: ORG_ID,
          incident_id: INCIDENT_ID,
          incident_title: 'ORDER_PROCESSING_FAILURE',
          incident_status: 'investigating',
          incident_severity: 'critical',
          service_id: SERVICE_ID,
          service_name: 'Order API',
          service_slug: 'order-api',
          environment_id: ENV_ID,
          environment_name: 'Staging',
          environment_slug: 'staging',
          title: body.title,
          problem_description: body.problem_description,
          status: 'requested',
          required_skills: expertSummary.skills,
          selected_expert: null,
          requested_by_email: 'owner@hypershop.io',
          invited_at: null,
          invitation_expires_at: null,
          accepted_at: null,
          activated_at: null,
          rejected_at: null,
          rejection_reason: '',
          cancelled_at: null,
          completed_at: null,
          resolution_status: 'submitted',
          proposed_resolution_summary: 'Fix PgBouncer pool starvation and idle timeout.',
          proposed_root_cause: 'Connection pool saturation during order burst.',
          proposed_remediation_steps: 'Increase pool_size=60 and enable statement timeout.',
          resolution_submitted_at: '2026-12-01T11:00:00Z',
          resolution_reviewed_at: null,
          resolution_review_comment: '',
          active_grant: null,
          active_evidence_share: null,
          created_at: '2026-12-01T10:10:00Z',
          updated_at: '2026-12-01T10:10:00Z',
        };
        return jsonResponse({ collaboration: collabRecord }, 201);
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/invite/`) && method === 'POST') {
        collabRecord = {
          ...collabRecord!,
          status: 'invited',
          selected_expert: expertSummary,
          invited_at: '2026-12-01T10:15:00Z',
        };
        return jsonResponse({ collaboration: collabRecord });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/evidence-preview/`) && method === 'POST') {
        return jsonResponse({
          preview: {
            collaboration_request_id: COLLAB_ID,
            incident_id: INCIDENT_ID,
            shared_scope: { categories: ['incident_summary', 'alerts', 'log_events'] },
            shared_payload: {
              log_events: [{ message: 'Connecting with [REDACTED_CREDENTIAL]' }],
            },
            redaction_summary: {
              redacted_key_count: 1,
              redacted_keys: ['db_dsn'],
              triggered_rules: ['credential_assignment', 'rfc1918_ip'],
              categories: ['incident_summary', 'alerts', 'log_events'],
            },
            content_digest: 'abcdef1234567890abcdef1234567890',
          },
        });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/evidence-shares/`) && method === 'POST') {
        const share = {
          id: SHARE_ID,
          collaboration_request_id: COLLAB_ID,
          incident_id: INCIDENT_ID,
          version: 1,
          shared_scope: { categories: ['incident_summary', 'alerts', 'log_events'] },
          shared_payload: { log_events: [{ message: '[REDACTED_CREDENTIAL]' }] },
          redaction_summary: { redacted_key_count: 1, triggered_rules: ['credential_assignment'] },
          content_digest: 'abcdef1234567890abcdef1234567890',
          approved_at: '2026-12-01T10:20:00Z',
          is_active: true,
        };
        shares.push(share);
        collabRecord = { ...collabRecord!, active_evidence_share: share };
        return jsonResponse({ evidence_share: share }, 201);
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/evidence-shares/`) && method === 'GET') {
        return jsonResponse({ results: shares });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/messages/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { content: string };
        const msg = {
          id: 'm111',
          collaboration_request_id: COLLAB_ID,
          sender_role: 'organization',
          sender_label: 'owner@hypershop.io',
          message_type: 'note',
          content: body.content,
          created_at: '2026-12-01T10:25:00Z',
        };
        roomMessages.push(msg);
        return jsonResponse({ message: msg }, 201);
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/messages/`) && method === 'GET') {
        return jsonResponse({ results: roomMessages });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/review-resolution/`) && method === 'POST') {
        collabRecord = {
          ...collabRecord!,
          status: 'completed',
          resolution_status: 'approved',
          completed_at: '2026-12-01T11:30:00Z',
        };
        return jsonResponse({ collaboration: collabRecord });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/`) && method === 'GET') {
        return jsonResponse({ collaboration: collabRecord });
      }

      if (url.includes('/collaborations/') && method === 'GET') {
        return jsonResponse({ results: collabRecord ? [collabRecord] : [] });
      }

      if (url.includes(`/knowledge-articles/${KB_ID}/approve/`) && method === 'POST') {
        kbList[0] = { ...kbList[0], status: 'approved' };
        return jsonResponse({ article: kbList[0] });
      }

      if (url.includes(`/knowledge-articles/${KB_ID}/publish/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { visibility: string };
        if (body.visibility === 'public') {
          return jsonResponse(
            { visibility: ['Public knowledge articles cannot contain organization or tenant identifiers.'] },
            400
          );
        }
        kbList[0] = { ...kbList[0], status: 'published', visibility: 'private_organization' };
        return jsonResponse({ article: kbList[0] });
      }

      if (url.includes('/knowledge-articles/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
        const art = {
          id: KB_ID,
          organization_id: ORG_ID,
          title: body.title,
          problem_summary: body.problem_summary,
          symptoms: '',
          root_cause: body.root_cause,
          resolution_steps: body.resolution_steps,
          applicable_modules: ['SOFTWARE'],
          source_incident_id: INCIDENT_ID,
          source_collaboration_id: COLLAB_ID,
          visibility: 'private_organization',
          status: 'draft',
          created_by_email: 'owner@hypershop.io',
          approved_by_email: null,
          approved_at: null,
          published_by_email: null,
          published_at: null,
          created_at: '2026-12-01T11:35:00Z',
          updated_at: '2026-12-01T11:35:00Z',
        };
        kbList.push(art);
        return jsonResponse({ article: art }, 201);
      }

      if (url.includes('/knowledge-articles/') && method === 'GET') {
        return jsonResponse({ results: kbList });
      }

      return jsonResponse({ results: [] });
    });

    renderCollabRoute(`/org/hypershop/incidents/${INCIDENT_ID}`, 'acc-dual-owner', 'en');

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Expert Collaboration/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Expert Collaboration/i }));

    await waitFor(() => {
      expect(screen.getByLabelText('Collaboration request title')).toBeTruthy();
    });

    // 1. Create Collaboration Request
    fireEvent.click(screen.getByRole('button', { name: /Create Collaboration Request/i }));
    await waitFor(() => {
      expect(screen.getByText(/@priya_sre/i)).toBeTruthy();
    });

    // 2. Invite eligible expert
    fireEvent.click(screen.getByRole('button', { name: /Invite Expert/i }));
    await waitFor(() => {
      expect(screen.getByText(/STATE: INVITED/i)).toBeTruthy();
    });

    // 3. Preview sanitized evidence & approve immutable snapshot
    fireEvent.click(screen.getByRole('button', { name: /Preview Sanitized Evidence/i }));
    await waitFor(() => {
      expect(screen.getByText(/Redacted keys: 1/i)).toBeTruthy();
      expect(screen.getByText(/\[REDACTED_CREDENTIAL\]/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Approve & Freeze Snapshot/i }));
    await waitFor(() => {
      expect(screen.getByText(/Active Snapshot v1/i)).toBeTruthy();
    });

    // 4. Send room message
    fireEvent.change(screen.getByLabelText('Sanitized collaboration message'), {
      target: { value: 'Please inspect sanitized snapshot v1 log events.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Send$/i }));
    await waitFor(() => {
      expect(screen.getByText(/Please inspect sanitized snapshot v1 log events/i)).toBeTruthy();
    });

    // 5. Approve resolution proposal & complete collaboration
    fireEvent.click(screen.getByRole('button', { name: /Approve & Complete Collaboration/i }));
    await waitFor(() => {
      expect(screen.getByText(/STATE: COMPLETED/i)).toBeTruthy();
      expect(screen.getByText(/RESOLUTION: APPROVED/i)).toBeTruthy();
    });

    // 6. Save KB Draft -> Approve -> verify Public leak validation error banner -> Publish Private
    fireEvent.click(screen.getByRole('button', { name: /Save KB Draft/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Approve Article/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Approve Article/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Publish Article/i })).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText('Publish visibility'), {
      target: { value: 'public' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Publish Article/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toMatch(/Public knowledge articles cannot contain organization/i);
    });

    fireEvent.change(screen.getByLabelText('Publish visibility'), {
      target: { value: 'private_organization' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Publish Article/i }));
    await waitFor(() => {
      expect(screen.getByText(/PUBLISHED · private_organization/i)).toBeTruthy();
    });
  });

  it('supports External Expert invitation accept, approved evidence viewing, resolution submission, 403 revocation state, and FA RTL rendering', async () => {
    let accepted = false;
    let revoked = false;

    const invitationDto = {
      id: COLLAB_ID,
      organization_name: 'Northstar Commerce',
      incident_id: INCIDENT_ID,
      incident_title: 'ORDER_PROCESSING_FAILURE',
      incident_severity: 'critical',
      incident_status: 'investigating',
      service_name: 'order-api',
      environment_name: 'Staging',
      environment_type: 'staging',
      title: 'Order API Latency Triage',
      problem_description: 'Investigate sanitized staging latency spike.',
      status: 'invited',
      required_skills: [{ id: 's1', name: 'OpenTelemetry', slug: 'opentelemetry', description: '' }],
      invited_at: '2026-12-01T10:00:00Z',
      invitation_expires_at: '2026-12-03T10:00:00Z',
      accepted_at: null,
      activated_at: null,
      completed_at: null,
      resolution_status: 'none',
      proposed_resolution_summary: '',
      proposed_root_cause: '',
      proposed_remediation_steps: '',
      resolution_submitted_at: null,
      resolution_reviewed_at: null,
      resolution_review_comment: '',
      grant: null,
      active_evidence_summary: null,
      created_at: '2026-12-01T10:00:00Z',
    };

    const grantDto = {
      id: 'g111',
      status: 'active',
      starts_at: '2026-12-01T10:15:00Z',
      expires_at: '2026-12-03T10:15:00Z',
      revoked_at: null,
      approved_scope: { incident_id: INCIDENT_ID },
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/api/v1/auth/csrf/')) {
        return jsonResponse({ csrfToken: 'csrf-exp-1' });
      }
      if (url.includes('/api/v1/expert/profile/')) {
        return jsonResponse({ detail: 'Expert profile not found.' }, 404);
      }
      if (url.includes('/api/v1/expert/invitations/')) {
        return jsonResponse({ results: accepted ? [] : [invitationDto] });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}/accept/`) && method === 'POST') {
        accepted = true;
        return jsonResponse({
          collaboration: { ...invitationDto, status: 'active', grant: grantDto },
          grant: grantDto,
        });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}/evidence/`)) {
        if (revoked) {
          return jsonResponse({ detail: 'Collaboration access grant has been revoked.' }, 403);
        }
        return jsonResponse({
          evidence_share: {
            id: SHARE_ID,
            collaboration_request_id: COLLAB_ID,
            incident_id: INCIDENT_ID,
            version: 1,
            shared_scope: { categories: ['log_events'] },
            shared_payload: { log_events: [{ message: 'Pool exhausted [REDACTED_IP]' }] },
            redaction_summary: { redacted_key_count: 1 },
            content_digest: 'feedface1234567890',
            approved_at: '2026-12-01T10:16:00Z',
          },
        });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}/messages/`)) {
        if (revoked) {
          return jsonResponse({ detail: 'Collaboration access grant has been revoked.' }, 403);
        }
        return jsonResponse({ results: [] });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}/submit-resolution/`) && method === 'POST') {
        return jsonResponse({
          collaboration: {
            ...invitationDto,
            status: 'active',
            resolution_status: 'submitted',
            grant: grantDto,
          },
        });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}/`)) {
        if (revoked) {
          return jsonResponse({ detail: 'Collaboration access grant has been revoked.' }, 403);
        }
        return jsonResponse({
          collaboration: { ...invitationDto, status: 'active', grant: grantDto },
          grant: grantDto,
        });
      }
      if (url.includes('/api/v1/expert/collaborations/')) {
        return jsonResponse({
          results: accepted ? [{ ...invitationDto, status: 'active', grant: grantDto }] : [],
        });
      }
      if (url.includes('/api/v1/knowledge/public/')) {
        return jsonResponse({
          results: [
            {
              id: KB_ID,
              title: 'Sanitized Connection Pool Playbook',
              problem_summary: 'Connection pool saturation mitigation',
              symptoms: 'HTTP 503',
              root_cause: 'Exhausted DB connections',
              resolution_steps: 'Tune max_connections and pooling',
              applicable_modules: ['SOFTWARE'],
              published_at: '2026-12-01T12:00:00Z',
            },
          ],
        });
      }
      return jsonResponse({ results: [] });
    });

    renderCollabRoute('/expert/opportunities', 'acc-expert-pure', 'fa');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');

    // Switch to Live Backend API mode after lazy route chunk loads
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /API زنده بکند/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /API زنده بکند/i }));

    await waitFor(() => {
      expect(screen.getByText(/Order API Latency Triage/i)).toBeTruthy();
    });

    // Accept pending invitation -> loads granted collaboration room & approved snapshot
    fireEvent.click(screen.getByRole('button', { name: /پذیرش دعوت و ورود/i }));
    await waitFor(() => {
      expect(screen.getByText(/Pool exhausted \[REDACTED_IP\]/i)).toBeTruthy();
      expect(screen.getByText(/Sanitized Connection Pool Playbook/i)).toBeTruthy();
    });

    // Submit Resolution Proposal
    fireEvent.change(screen.getByLabelText('خلاصه راه‌حل پیشنهادی'), {
      target: { value: 'Adjusted connection pool limits' },
    });
    fireEvent.change(screen.getByLabelText('علت ریشه‌ای پیشنهادی'), {
      target: { value: 'Stuck idle transactions exhausting pool' },
    });
    fireEvent.change(screen.getByLabelText('گام‌های اصلاح پیشنهادی'), {
      target: { value: 'Apply idle_in_transaction_session_timeout=5000ms' },
    });
    fireEvent.click(screen.getByRole('button', { name: /ارسال پیشنهاد راه‌حل/i }));
    await waitFor(() => {
      expect(screen.getByText(/RESOLUTION: SUBMITTED/i)).toBeTruthy();
    });

    // Simulate revocation by org -> refresh triggers explicit 403 revoked access banner
    revoked = true;
    fireEvent.click(screen.getByRole('button', { name: /بازخوانی/i }));
    await waitFor(() => {
      expect(screen.getByText(/مجوز دسترسی این همکاری لغو یا منقضی شده است \(403\)/i)).toBeTruthy();
    });
  });
});
