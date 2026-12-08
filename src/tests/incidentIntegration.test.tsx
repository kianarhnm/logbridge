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
const CREATED_INCIDENT_ID = '55555555-5555-5555-5555-555555555555';
const MEMBER_1_ID = '66666666-6666-6666-6666-666666666666';
const MEMBER_2_ID = '77777777-7777-7777-7777-777777777777';
const ALERT_ID = '88888888-8888-8888-8888-888888888888';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderIncidentRoute(route: string, lang: 'en' | 'fa' = 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
  localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, 'acc-dual-owner');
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

function buildBaseIncident(overrides: Record<string, unknown> = {}) {
  return {
    id: INCIDENT_ID,
    organization: ORG_ID,
    service: SERVICE_ID,
    service_name: 'Checkout API',
    service_slug: 'checkout-api',
    environment: ENV_ID,
    environment_name: 'Production',
    environment_slug: 'prod',
    monitoring_module: 'SOFTWARE',
    title: 'Checkout HTTP 5xx Spike',
    description: 'Elevated gateway timeout rate on checkout endpoint.',
    severity: 'critical',
    status: 'open',
    source_alert: ALERT_ID,
    source_rule: '99999999-9999-9999-9999-999999999999',
    source_rule_name: 'High OTLP Error Rate',
    correlation_key: 'rule:99999999',
    occurrence_count: 4,
    linked_alert_count: 1,
    first_detected_at: '2026-12-01T10:00:00Z',
    last_alert_at: '2026-12-01T10:04:00Z',
    created_by: null,
    created_by_membership: MEMBER_1_ID,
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
    updated_at: '2026-12-01T10:04:00Z',
    ...overrides,
  };
}

describe('Phase 5.6 Incident Management Frontend Integration (Mocked Fetch)', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('lists incidents, applies server-side filters, and creates a manual incident navigating to detail view', async () => {
    const requestedIncidentUrls: string[] = [];
    const createdState: { incident: ReturnType<typeof buildBaseIncident> | null } = {
      incident: null,
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/services/') && !url.includes('/environments/')) {
        return jsonResponse({
          results: [
            {
              id: SERVICE_ID,
              organization: ORG_ID,
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'application',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes(`/services/${SERVICE_ID}/environments/`)) {
        return jsonResponse({
          results: [
            {
              id: ENV_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              name: 'Production',
              slug: 'prod',
              environment_type: 'production',
              is_restricted: true,
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes('/members/')) {
        return jsonResponse({
          results: [
            {
              id: MEMBER_1_ID,
              user_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
              email: 'owner@hypershop.io',
              status: 'active',
              is_owner: true,
              joined_at: '2026-11-01T00:00:00Z',
              created_at: '2026-11-01T00:00:00Z',
            },
          ],
        });
      }

      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization: { id: ORG_ID, slug: 'hypershop', name: 'HyperShop', status: 'active' },
          membership: {
            id: MEMBER_1_ID,
            user_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            email: 'owner@hypershop.io',
            status: 'active',
            is_owner: true,
            joined_at: '2026-11-01T00:00:00Z',
            created_at: '2026-11-01T00:00:00Z',
          },
          is_owner: true,
          effective_permissions: [
            'incident.view',
            'incident.create',
            'incident.update',
            'incident.assign',
            'incident.acknowledge',
            'incident.investigate',
            'incident.resolve',
            'incident.close',
            'incident.timeline.view',
            'incident.timeline.create',
          ],
        });
      }

      if (url.includes(`/incidents/${CREATED_INCIDENT_ID}/timeline/`)) {
        return jsonResponse({ results: [] });
      }
      if (url.includes(`/incidents/${CREATED_INCIDENT_ID}/alerts/`)) {
        return jsonResponse({ results: [] });
      }
      if (url.includes(`/incidents/${CREATED_INCIDENT_ID}/evidence/`)) {
        return jsonResponse({
          incident_id: CREATED_INCIDENT_ID,
          log_events: [],
          metric_series: [],
          service_health: {
            service_id: SERVICE_ID,
            service_name: 'Checkout API',
            service_slug: 'checkout-api',
            service_type: 'application',
            criticality: 'tier_1_critical',
            lifecycle_status: 'active',
            owner_team_name: 'Platform Core',
            environment: null,
            active_alerts_count: 0,
            active_incidents_count: 1,
            integrations: [],
            dependencies: { depends_on: [], depended_on_by: [] },
          },
        });
      }
      if (url.includes(`/incidents/${CREATED_INCIDENT_ID}/`) && method === 'GET') {
        return jsonResponse({ incident: createdState.incident });
      }

      if (url.includes('/incidents/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as Record<string, string>;
        createdState.incident = buildBaseIncident({
          id: CREATED_INCIDENT_ID,
          title: body.title,
          description: body.description || '',
          severity: body.severity || 'error',
          environment: body.environment_id || null,
          environment_name: body.environment_id ? 'Production' : null,
          environment_slug: body.environment_id ? 'prod' : null,
        });
        return jsonResponse({ incident: createdState.incident }, 201);
      }

      if (url.includes('/incidents/')) {
        requestedIncidentUrls.push(url);
        return jsonResponse({
          count: 1,
          next: null,
          previous: null,
          results: [buildBaseIncident()],
        });
      }

      return jsonResponse({ detail: `Unhandled URL: ${url}` }, 404);
    });

    renderIncidentRoute('/org/hypershop/incidents', 'en');

    await waitFor(() => {
      expect(screen.getByText(/Checkout HTTP 5xx Spike/i)).toBeTruthy();
    });

    // Apply server-side filters
    fireEvent.change(screen.getByLabelText('Search incidents'), {
      target: { value: 'timeout' },
    });
    fireEvent.change(screen.getByLabelText('Filter by status'), {
      target: { value: 'open' },
    });
    fireEvent.change(screen.getByLabelText('Filter by severity'), {
      target: { value: 'critical' },
    });
    fireEvent.change(screen.getByLabelText('Filter by service'), {
      target: { value: SERVICE_ID },
    });
    await waitFor(() => {
      expect(screen.getByLabelText('Filter by environment').hasAttribute('disabled')).toBe(false);
    });
    fireEvent.change(screen.getByLabelText('Filter by environment'), {
      target: { value: ENV_ID },
    });
    fireEvent.change(screen.getByLabelText('Filter by assignee'), {
      target: { value: MEMBER_1_ID },
    });
    fireEvent.change(screen.getByLabelText('Ordering'), {
      target: { value: 'open_first' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Apply Filters/i }));

    await waitFor(() => {
      const last = requestedIncidentUrls[requestedIncidentUrls.length - 1] || '';
      expect(last).toContain('search=timeout');
      expect(last).toContain('status=open');
      expect(last).toContain('severity=critical');
      expect(last).toContain(`service_id=${SERVICE_ID}`);
      expect(last).toContain(`environment_id=${ENV_ID}`);
      expect(last).toContain(`assignee_membership_id=${MEMBER_1_ID}`);
      expect(last).toContain('ordering=open_first');
    });

    // Open Create Incident modal & submit
    fireEvent.click(screen.getByRole('button', { name: /New Incident/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Checkout API elevated 5xx timeout rate/i)).toBeTruthy();
    });
    fireEvent.change(screen.getByPlaceholderText(/Checkout API elevated 5xx timeout rate/i), {
      target: { value: 'Redis Pool Latency Degradation' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Submit Incident/i }));

    await waitFor(() => {
      expect(screen.getByText(/Redis Pool Latency Degradation/i)).toBeTruthy();
    });
  });

  it('handles full lifecycle transitions, timeline note, safe evidence/service health, and assignment validation errors', async () => {
    let currentIncident = buildBaseIncident();
    const timelineEvents = [
      {
        id: 't1111111-1111-1111-1111-111111111111',
        organization: ORG_ID,
        incident: INCIDENT_ID,
        actor: null,
        actor_email: 'owner@hypershop.io',
        actor_membership: MEMBER_1_ID,
        event_type: 'created',
        summary: 'Incident opened automatically from High OTLP Error Rate.',
        metadata: {},
        occurred_at: '2026-12-01T10:00:00Z',
        created_at: '2026-12-01T10:00:00Z',
      },
    ];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization: { id: ORG_ID, slug: 'hypershop', name: 'HyperShop', status: 'active' },
          membership: {
            id: MEMBER_1_ID,
            user_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            email: 'owner@hypershop.io',
            status: 'active',
            is_owner: true,
            joined_at: null,
            created_at: '2026-11-01T00:00:00Z',
          },
          is_owner: true,
          effective_permissions: [
            'incident.view',
            'incident.update',
            'incident.assign',
            'incident.acknowledge',
            'incident.investigate',
            'incident.resolve',
            'incident.close',
            'incident.timeline.view',
            'incident.timeline.create',
          ],
        });
      }

      if (url.includes('/members/')) {
        return jsonResponse({
          results: [
            {
              id: MEMBER_1_ID,
              user_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
              email: 'owner@hypershop.io',
              status: 'active',
              is_owner: true,
              joined_at: null,
              created_at: '2026-11-01T00:00:00Z',
            },
            {
              id: MEMBER_2_ID,
              user_id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
              email: 'no-prod-access@hypershop.io',
              status: 'active',
              is_owner: false,
              joined_at: null,
              created_at: '2026-11-01T00:00:00Z',
            },
          ],
        });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/alerts/`)) {
        return jsonResponse({
          results: [
            {
              id: ALERT_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'prod',
              rule: '99999999-9999-9999-9999-999999999999',
              rule_name: 'High OTLP Error Rate',
              rule_type: 'metric_threshold',
              monitoring_module: 'SOFTWARE',
              title: '5xx ratio exceeded 0.05',
              description: 'Metric threshold breached',
              severity: 'critical',
              status: 'open',
              first_detected_at: '2026-12-01T10:00:00Z',
              last_detected_at: '2026-12-01T10:04:00Z',
              last_notified_at: null,
              occurrence_count: 4,
              fingerprint: 'fp-alert-1',
              acknowledged_at: null,
              resolved_at: null,
              last_log_event: null,
              last_log_event_summary: null,
              last_metric_point: null,
              last_metric_point_summary: {
                id: 'm1111111-1111-1111-1111-111111111111',
                series_id: 's1111111-1111-1111-1111-111111111111',
                metric_name: 'http.server.error_rate',
                metric_type: 'gauge',
                unit: 'ratio',
                value: 0.12,
                timestamp: '2026-12-01T10:04:00Z',
              },
              created_at: '2026-12-01T10:00:00Z',
              updated_at: '2026-12-01T10:04:00Z',
            },
          ],
        });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/evidence/`)) {
        return jsonResponse({
          incident_id: INCIDENT_ID,
          log_events: [
            {
              id: 'l1111111-1111-1111-1111-111111111111',
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'prod',
              integration: null,
              monitoring_module: 'SOFTWARE',
              source: 'opentelemetry_otlp',
              source_event_id: 'otel-1',
              event_type: 'otel.log',
              severity: 'error',
              message: 'Gateway upstream timeout on /checkout',
              occurred_at: '2026-12-01T10:02:00Z',
              received_at: '2026-12-01T10:02:01Z',
              attributes: { route: '/checkout' },
              fingerprint: 'fp-log-1',
              created_at: '2026-12-01T10:02:01Z',
            },
          ],
          metric_series: [
            {
              series: {
                id: 's1111111-1111-1111-1111-111111111111',
                organization: ORG_ID,
                service: SERVICE_ID,
                service_slug: 'checkout-api',
                environment: ENV_ID,
                environment_slug: 'prod',
                integration: null,
                monitoring_module: 'SOFTWARE',
                source: 'opentelemetry_otlp',
                name: 'http.server.error_rate',
                description: '5xx ratio',
                unit: 'ratio',
                metric_type: 'gauge',
                temporality: 'unspecified',
                is_monotonic: null,
                instrumentation_scope: {},
                resource_attributes: {},
                attributes: {},
                series_fingerprint: 'sfp-1',
                last_point_at: '2026-12-01T10:04:00Z',
                last_value: 0.12,
                created_at: '2026-12-01T10:00:00Z',
                updated_at: '2026-12-01T10:04:00Z',
              },
              recent_points: [
                {
                  id: 'p1111111-1111-1111-1111-111111111111',
                  series: 's1111111-1111-1111-1111-111111111111',
                  timestamp: '2026-12-01T10:04:00Z',
                  start_timestamp: null,
                  value: 0.12,
                  value_type: 'double',
                  point_fingerprint: 'pfp-1',
                  created_at: '2026-12-01T10:04:00Z',
                },
              ],
            },
          ],
          service_health: {
            service_id: SERVICE_ID,
            service_name: 'Checkout API',
            service_slug: 'checkout-api',
            service_type: 'application',
            criticality: 'tier_1_critical',
            lifecycle_status: 'active',
            owner_team_name: 'Checkout Team',
            environment: {
              id: ENV_ID,
              name: 'Production',
              slug: 'prod',
              environment_type: 'production',
              is_restricted: true,
              lifecycle_status: 'active',
            },
            active_alerts_count: 1,
            active_incidents_count: 1,
            integrations: [
              {
                id: 'i1111111-1111-1111-1111-111111111111',
                name: 'OTLP Checkout Prod',
                definition_code: 'opentelemetry_otlp',
                environment_slug: 'prod',
                status: 'active',
                health_state: 'healthy',
                last_success_at: '2026-12-01T10:04:00Z',
                last_failure_at: null,
                last_error_code: '',
                last_error_summary: '',
              },
              {
                id: 'i2222222-2222-2222-2222-222222222222',
                name: 'OTLP Checkout Staging',
                definition_code: 'opentelemetry_otlp',
                environment_slug: 'staging',
                status: 'active',
                health_state: 'configured_no_telemetry',
                last_success_at: null,
                last_failure_at: null,
                last_error_code: '',
                last_error_summary: '',
              },
              {
                id: 'i3333333-3333-3333-3333-333333333333',
                name: 'OTLP Checkout Canary',
                definition_code: 'opentelemetry_otlp',
                environment_slug: 'canary',
                status: 'error',
                health_state: 'failing',
                last_success_at: null,
                last_failure_at: '2026-12-01T10:03:00Z',
                last_error_code: 'credential_revoked',
                last_error_summary: 'Active OTLP credential was revoked.',
              },
              {
                id: 'i4444444-4444-4444-4444-444444444444',
                name: 'OTLP Legacy Webhook',
                definition_code: 'opentelemetry_otlp',
                environment_slug: 'legacy',
                status: 'disabled',
                health_state: 'disabled',
                last_success_at: null,
                last_failure_at: null,
                last_error_code: '',
                last_error_summary: '',
              },
            ],
            dependencies: {
              depends_on: [
                {
                  service_id: 'd1111111-1111-1111-1111-111111111111',
                  service_name: 'Payments DB',
                  service_slug: 'payments-db',
                  lifecycle_status: 'active',
                  dependency_type: 'hard',
                },
              ],
              depended_on_by: [],
            },
          },
        });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/timeline/`)) {
        return jsonResponse({ results: timelineEvents });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/notes/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { note: string };
        const noteEvent = {
          id: 't2222222-2222-2222-2222-222222222222',
          organization: ORG_ID,
          incident: INCIDENT_ID,
          actor: null,
          actor_email: 'owner@hypershop.io',
          actor_membership: MEMBER_1_ID,
          event_type: 'note_added',
          summary: body.note,
          metadata: {},
          occurred_at: '2026-12-01T10:05:00Z',
          created_at: '2026-12-01T10:05:00Z',
        };
        timelineEvents.push(noteEvent);
        return jsonResponse({ timeline_event: noteEvent }, 201);
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/assign/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { assigned_membership_id: string | null };
        if (body.assigned_membership_id === MEMBER_2_ID) {
          return jsonResponse(
            { assigned_membership_id: ['Target member lacks incident.view permission for this restricted scope.'] },
            400
          );
        }
        currentIncident = buildBaseIncident({
          ...currentIncident,
          assigned_membership: MEMBER_1_ID,
          assigned_to_email: 'owner@hypershop.io',
        });
        return jsonResponse({ incident: currentIncident });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/acknowledge/`) && method === 'POST') {
        currentIncident = buildBaseIncident({ ...currentIncident, status: 'acknowledged' });
        return jsonResponse({ incident: currentIncident });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/investigate/`) && method === 'POST') {
        currentIncident = buildBaseIncident({ ...currentIncident, status: 'investigating' });
        return jsonResponse({ incident: currentIncident });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/resolve/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { resolution_summary: string };
        currentIncident = buildBaseIncident({
          ...currentIncident,
          status: 'resolved',
          resolution_summary: body.resolution_summary,
          resolved_at: '2026-12-01T10:15:00Z',
        });
        return jsonResponse({ incident: currentIncident });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/close/`) && method === 'POST') {
        currentIncident = buildBaseIncident({
          ...currentIncident,
          status: 'closed',
          closed_at: '2026-12-01T10:20:00Z',
        });
        return jsonResponse({ incident: currentIncident });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/`) && method === 'GET') {
        return jsonResponse({ incident: currentIncident });
      }

      return jsonResponse({ detail: `Unhandled URL ${url}` }, 404);
    });

    renderIncidentRoute(`/org/hypershop/incidents/${INCIDENT_ID}`, 'en');

    await waitFor(() => {
      expect(screen.getByText(/Checkout HTTP 5xx Spike/i)).toBeTruthy();
      expect(screen.getByText(/Elevated gateway timeout rate/i)).toBeTruthy();
    });

    // Attempting to assign a member lacking restricted production access surfaces 400 validation error cleanly
    fireEvent.change(screen.getByLabelText('Select incident assignee'), {
      target: { value: MEMBER_2_ID },
    });
    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toMatch(/lacks incident\.view permission/i);
    });

    // Valid assignment succeeds
    fireEvent.change(screen.getByLabelText('Select incident assignee'), {
      target: { value: MEMBER_1_ID },
    });
    await waitFor(() => {
      expect(screen.getByText(/Assignee: owner@hypershop\.io/i)).toBeTruthy();
    });

    // Correlated Alerts tab
    fireEvent.click(screen.getByRole('button', { name: /Correlated Alerts/i }));
    await waitFor(() => {
      expect(screen.getByText(/5xx ratio exceeded 0\.05/i)).toBeTruthy();
      expect(screen.getByText(/High OTLP Error Rate/i)).toBeTruthy();
    });

    // Evidence & Service Health tab
    fireEvent.click(screen.getByRole('button', { name: /Evidence & Service Health/i }));
    await waitFor(() => {
      expect(screen.getByText(/Payments DB \(hard\)/i)).toBeTruthy();
      expect(screen.getByText(/Gateway upstream timeout on \/checkout/i)).toBeTruthy();
      expect(screen.getByText(/http\.server\.error_rate/i)).toBeTruthy();
      expect(screen.getByText('HEALTHY')).toBeTruthy();
      expect(screen.getByText('CONFIGURED_NO_TELEMETRY')).toBeTruthy();
      expect(screen.getByText('FAILING')).toBeTruthy();
      expect(screen.getByText('DISABLED')).toBeTruthy();
      expect(screen.getByText(/Active OTLP credential was revoked\./i)).toBeTruthy();
    });

    // Timeline & Notes tab -> add investigation note
    fireEvent.click(screen.getByRole('button', { name: /Timeline & Notes/i }));
    await waitFor(() => {
      expect(screen.getByText(/Incident opened automatically/i)).toBeTruthy();
    });
    fireEvent.change(screen.getByPlaceholderText(/Record triage findings/i), {
      target: { value: 'Increased upstream connection pool size and monitoring recovery.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Post Note/i }));
    await waitFor(() => {
      expect(screen.getByText(/Increased upstream connection pool size/i)).toBeTruthy();
    });

    // Return to Overview & drive full lifecycle: Acknowledge -> Investigate -> Resolve -> Close
    fireEvent.click(screen.getByRole('button', { name: /Overview & Lifecycle/i }));
    fireEvent.click(screen.getByRole('button', { name: /Acknowledge/i }));
    await waitFor(() => {
      expect(screen.getByText('ACKNOWLEDGED')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Start Investigation/i }));
    await waitFor(() => {
      expect(screen.getByText('INVESTIGATING')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Resolve Incident/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Rolled back faulty timeout config/i)).toBeTruthy();
    });
    fireEvent.change(screen.getByPlaceholderText(/Rolled back faulty timeout config/i), {
      target: { value: 'Reverted upstream timeout override and verified 5xx recovered.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Confirm Resolve/i }));
    await waitFor(() => {
      expect(screen.getByText('RESOLVED')).toBeTruthy();
      expect(screen.getByText(/Reverted upstream timeout override/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Close Incident/i }));
    await waitFor(() => {
      expect(screen.getByText(/This incident is CLOSED; direct metadata edits and notes are locked\./i)).toBeTruthy();
    });
  });

  it('displays API error banner on 403 and renders Persian RTL view cleanly', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/incidents/')) {
        return jsonResponse({ detail: 'Missing incident.view permission.' }, 403);
      }
      return jsonResponse({ results: [] });
    });

    renderIncidentRoute('/org/hypershop/incidents', 'fa');

    await waitFor(() => {
      expect(screen.getByText(/Missing incident\.view permission\./i)).toBeTruthy();
    });
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(screen.getByText(/دسترسی توسط RBAC سازمان رد شد/i)).toBeTruthy();
  });

  it('signs into backend with CSRF bootstrap + JWT held in memory only (no localStorage token)', async () => {
    let seenAuthHeader = '';
    let seenCsrfHeader = '';

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const headers = new Headers(init?.headers);
      if (url.includes('/api/v1/auth/csrf/')) {
        return jsonResponse({ csrfToken: 'csrf-bootstrap-token-xyz' });
      }
      if (url.includes('/api/v1/auth/login/')) {
        seenCsrfHeader = headers.get('X-CSRFToken') || '';
        return jsonResponse({
          access: 'jwt-memory-only-token-999',
          token_type: 'Bearer',
          expires_in: 900,
          user: {
            id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            email: 'operator@northstar.dev',
            account_status: 'active',
            is_email_verified: true,
          },
        });
      }
      if (url.includes('/incidents/')) {
        seenAuthHeader = headers.get('Authorization') || '';
        if (!seenAuthHeader) {
          return jsonResponse({ detail: 'Authentication credentials were not provided.' }, 401);
        }
        return jsonResponse({
          count: 1,
          next: null,
          previous: null,
          results: [buildBaseIncident({ title: 'Northstar Order Failure' })],
        });
      }
      return jsonResponse({ results: [] });
    });

    renderIncidentRoute('/org/hypershop/incidents', 'en');

    await waitFor(() => {
      expect(screen.getByText(/Authentication required/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /API Bearer Token/i }));
    fireEvent.change(screen.getByLabelText('Backend account email'), {
      target: { value: 'operator@northstar.dev' },
    });
    fireEvent.change(screen.getByLabelText('Backend account password'), {
      target: { value: 'StrongNorthstar!2026' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Sign in to Backend/i }));

    await waitFor(() => {
      expect(screen.getByText(/Northstar Order Failure/i)).toBeTruthy();
    });
    expect(seenCsrfHeader).toBe('csrf-bootstrap-token-xyz');
    expect(seenAuthHeader).toBe('Bearer jwt-memory-only-token-999');
    expect(localStorage.getItem('jwt-memory-only-token-999')).toBeNull();
    expect(JSON.stringify(localStorage)).not.toContain('jwt-memory-only-token-999');
  });
});
