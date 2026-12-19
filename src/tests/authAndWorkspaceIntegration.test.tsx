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
import {
  clearTokenRefreshHandler,
  executeApiRequest,
  registerTokenRefreshHandler,
  resolveApiBaseUrl,
} from '../services/authApiService';
import {
  createOpenTelemetryIntegration,
  updateServiceIntegration,
} from '../services/otelApiService';
import { investigateIncident } from '../services/incidentApiService';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderAppAt(initialRoute: string, lang: 'fa' | 'en' = 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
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

describe('Live Backend Auth, API Hardening & Non-Demo Workspace Routing', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    clearTokenRefreshHandler();
    if (typeof document !== 'undefined') {
      document.cookie = 'csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    }
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    clearTokenRefreshHandler();
    cleanup();
    vi.restoreAllMocks();
  });

  it('normalizes explicit API base URL and injects X-CSRFToken on unsafe requests without Bearer token', async () => {
    expect(resolveApiBaseUrl('https://api.logbridge.example///')).toBe(
      'https://api.logbridge.example'
    );

    const calls: Array<{ url: string; method: string; csrf: string | null }> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();
      const headers = new Headers(init?.headers);
      calls.push({ url, method, csrf: headers.get('X-CSRFToken') });

      if (url.endsWith('/api/v1/auth/csrf/')) {
        return jsonResponse({ csrfToken: 'csrf-token-xyz' });
      }
      if (url.endsWith('/api/v1/organizations/acme-prod/integrations/opentelemetry/')) {
        return jsonResponse({ integration: { id: 'int-1' } }, 201);
      }
      if (url.endsWith('/api/v1/organizations/acme-prod/integrations/int-1/')) {
        return jsonResponse({ integration: { id: 'int-1', status: 'disabled' } }, 200);
      }
      if (url.endsWith('/api/v1/organizations/acme-prod/incidents/inc-1/investigate/')) {
        return jsonResponse({ incident: { id: 'inc-1', status: 'investigating' } });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    await createOpenTelemetryIntegration(
      'acme-prod',
      {
        service_id: 'svc-1',
        environment_id: 'env-1',
        name: 'OTLP',
        config: {
          expected_service_name: 'edge-gateway',
          enable_logs: true,
          enable_metrics: true,
        },
        create_credential: true,
      },
      { apiBaseUrl: 'https://api.logbridge.example/' }
    );

    await updateServiceIntegration(
      'acme-prod',
      'int-1',
      { status: 'disabled' },
      { apiBaseUrl: 'https://api.logbridge.example' }
    );

    await investigateIncident(
      'acme-prod',
      'inc-1',
      'Triaging root cause',
      { apiBaseUrl: 'https://api.logbridge.example' }
    );

    const postCall = calls.find((c) =>
      c.url.endsWith('/api/v1/organizations/acme-prod/integrations/opentelemetry/')
    );
    const patchCall = calls.find((c) =>
      c.url.endsWith('/api/v1/organizations/acme-prod/integrations/int-1/')
    );
    const investigateCall = calls.find((c) =>
      c.url.endsWith('/api/v1/organizations/acme-prod/incidents/inc-1/investigate/')
    );

    expect(postCall?.url).toBe(
      'https://api.logbridge.example/api/v1/organizations/acme-prod/integrations/opentelemetry/'
    );
    expect(postCall?.csrf).toBe('csrf-token-xyz');
    expect(patchCall?.method).toBe('PATCH');
    expect(patchCall?.csrf).toBe('csrf-token-xyz');
    expect(investigateCall?.method).toBe('POST');
    expect(investigateCall?.csrf).toBe('csrf-token-xyz');
  });

  it('retries once with refreshed access token on 401 when refresh handler is registered', async () => {
    let attempt = 0;
    globalThis.fetch = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      attempt += 1;
      const headers = new Headers(init?.headers);
      if (attempt === 1) {
        expect(headers.get('Authorization')).toBe('Bearer expired-jwt');
        return jsonResponse({ detail: 'Token expired' }, 401);
      }
      expect(headers.get('Authorization')).toBe('Bearer fresh-jwt');
      return jsonResponse({ email: 'ops@acme.io' }, 200);
    }) as typeof fetch;

    registerTokenRefreshHandler(async () => 'fresh-jwt');

    const res = await executeApiRequest('/api/v1/auth/me/', {
      bearerToken: 'expired-jwt',
    });

    expect(res.response.status).toBe(200);
    expect(res.parsed).toEqual({ email: 'ops@acme.io' });
    expect(attempt).toBe(2);
  });

  it('signs into Live Backend and renders real non-demo organization workspace without falling back to HyperShop', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();

      if (url.endsWith('/api/v1/auth/csrf/')) {
        return jsonResponse({ csrfToken: 'csrf-login-token' });
      }
      if (url.endsWith('/api/v1/auth/login/')) {
        return jsonResponse({
          access: 'live-access-jwt',
          token_type: 'Bearer',
          expires_in: 900,
          user: {
            id: 'usr-acme-1',
            email: 'ops@acme.io',
            account_status: 'active',
            email_verified: true,
          },
        });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: {
            id: 'usr-acme-1',
            email: 'ops@acme.io',
            account_status: 'active',
            email_verified: true,
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({
          results: [
            {
              organization: {
                id: 'org-acme-live',
                name: 'Acme Prod',
                slug: 'acme-prod',
                status: 'active',
                industry: 'FinTech Infrastructure',
              },
              membership: {
                id: 'mem-1',
                user_id: 'usr-acme-1',
                email: 'ops@acme.io',
                status: 'active',
                is_owner: true,
                joined_at: '2026-12-01T00:00:00Z',
                created_at: '2026-12-01T00:00:00Z',
              },
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/expert/profile/')) {
        return jsonResponse({ detail: 'Not found' }, 404);
      }
      if (url.includes('/api/v1/organizations/acme-prod/operations/overview/')) {
        return jsonResponse({
          overview: {
            generated_at: '2026-12-04T10:00:00Z',
            range: '24h',
            window_start: '2026-12-03T10:00:00Z',
            window_end: '2026-12-04T10:00:00Z',
            organization: {
              id: 'org-acme-live',
              slug: 'acme-prod',
              name: 'Acme Prod',
              status: 'active',
              is_operational: true,
            },
            overall_health: {
              status: 'critical',
              total_services: 1,
              archived_services: 0,
              healthy_services: 0,
              warning_services: 0,
              degraded_services: 1,
              maintenance_services: 0,
              unknown_services: 0,
              critical_services_total: 1,
              critical_services_degraded: 1,
            },
            alerts: {
              total_active: 1,
              active_unacknowledged: 1,
              acknowledged: 0,
              critical_active: 1,
              resolved_in_window: 0,
              recent_active: [],
            },
            incidents: {
              total_active: 1,
              open: 1,
              acknowledged: 0,
              investigating: 0,
              critical_open: 1,
              resolved_or_closed_in_window: 0,
              recent_active: [
                {
                  id: '11111111-1111-4111-8111-111111111111',
                  title: 'Live API Gateway 502 Spike',
                  severity: 'critical',
                  status: 'open',
                  service_id: 'svc-edge',
                  service_name: 'edge-gateway',
                  service_slug: 'edge-gateway',
                  environment_id: 'env-prod',
                  environment_slug: 'production',
                  occurrence_count: 3,
                  first_detected_at: '2026-12-04T09:50:00Z',
                  last_alert_at: '2026-12-04T10:00:00Z',
                  updated_at: '2026-12-04T10:00:00Z',
                },
              ],
            },
            telemetry: {
              log_events_count: 100,
              error_log_events_count: 12,
              error_rate_pct: 12.0,
              metric_points_count: 40,
              latency_avg_ms: 210.0,
              latency_p95_ms: 520.0,
              latency_sample_count: 40,
              latency_source: 'metrics',
            },
            slos: {
              availability_pct: 98.5,
              availability_source: 'slos',
              total_active: 1,
              healthy: 0,
              warning: 0,
              breaching: 1,
              no_data: 0,
            },
            dependencies: {
              total_active: 0,
              healthy_edges: 0,
              impacted_edges: 0,
              edges: [],
            },
            services: [
              {
                id: 'svc-edge',
                name: 'edge-gateway',
                slug: 'edge-gateway',
                service_type: 'gateway',
                criticality: 'tier_1_critical',
                lifecycle_status: 'active',
                owner_team_name: null,
                health_status: 'degraded',
                has_monitoring_data: true,
                health_reasons: ['1 critical open incident'],
                active_incidents_count: 1,
                active_alerts_count: 1,
                slo_count: 1,
                breaching_slo_count: 1,
                error_rate_pct: 12.0,
                log_events_window: 100,
              },
            ],
            recent_events: [],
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
          },
        });
      }
      if (url.includes('/api/v1/organizations/acme-prod/incidents/')) {
        return jsonResponse({
          results: [
            {
              id: '11111111-1111-4111-8111-111111111111',
              title: 'Live API Gateway 502 Spike',
              status: 'open',
              severity: 'critical',
              priority: 'P1',
              service_name: 'edge-gateway',
              environment_name: 'production',
              updated_at: '2026-12-04T10:00:00Z',
            },
          ],
          count: 1,
        });
      }
      if (url.endsWith('/api/v1/organizations/acme-prod/services/')) {
        return jsonResponse({ results: [{ id: 'svc-edge', name: 'edge-gateway', slug: 'edge-gateway' }] });
      }
      if (url.includes('/api/v1/organizations/acme-prod/integrations/')) {
        return jsonResponse({ results: [{ id: 'int-edge', status: 'active' }] });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderAppAt('/login', 'en');

    const emailInput = await screen.findByLabelText(/Account Email/i);
    fireEvent.change(emailInput, {
      target: { value: 'ops@acme.io' },
    });
    fireEvent.change(screen.getByLabelText(/^Password$/i), {
      target: { value: 'StrongPass123!' },
    });
    fireEvent.submit(emailInput.closest('form')!);

    await waitFor(() => {
      const alertEl = screen.queryByRole('alert');
      if (alertEl) {
        throw new Error(`Login error alert rendered: ${alertEl.textContent}`);
      }
      expect(screen.getAllByText('Acme Prod').length).toBeGreaterThan(0);
      expect(screen.getByText(/Live API Gateway 502 Spike/i)).toBeTruthy();
    }, { timeout: 4500 });

    // Must clearly reflect Live Backend session & live KPIs, NOT Demo Sandbox or HyperShop
    expect(screen.getAllByText(/Live Backend/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/HyperShop E-Commerce/i)).toBeNull();
    // JWT must never be leaked to localStorage
    expect(localStorage.getItem(STORAGE_KEYS.BACKEND_SESSION_HINT)).toBe('1');
    expect(JSON.stringify(localStorage)).not.toContain('live-access-jwt');
  });

  it('enforces strict 403 tenant isolation when a live backend user visits an unpermitted organization slug', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-tok' });
      if (url.endsWith('/api/v1/auth/refresh/')) {
        return jsonResponse({ access: 'restored-jwt', token_type: 'Bearer', expires_in: 900 });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: {
            id: 'usr-acme-1',
            email: 'ops@acme.io',
            account_status: 'active',
          },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({
          results: [
            {
              organization: { id: 'org-acme-live', name: 'Acme Prod', slug: 'acme-prod', status: 'active' },
              membership: { id: 'm1', user_id: 'usr-acme-1', email: 'ops@acme.io', status: 'active', is_owner: true, joined_at: null, created_at: '' },
            },
          ],
        });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    localStorage.setItem(STORAGE_KEYS.BACKEND_SESSION_HINT, '1');

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/other-tenant/overview']}>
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

  it('allows pure backend expert user into /expert and displays live backend user identity', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-tok' });
      if (url.endsWith('/api/v1/auth/login/')) {
        return jsonResponse({
          access: 'expert-jwt',
          token_type: 'Bearer',
          expires_in: 900,
          user: { id: 'usr-exp-1', email: 'expert@acme.io', account_status: 'active', email_verified: true },
        });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: { id: 'usr-exp-1', email: 'expert@acme.io', account_status: 'active' },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/expert/profile/')) {
        return jsonResponse({
          expert_profile: {
            id: 'exp-live-1',
            email: 'expert@acme.io',
            headline: 'Principal Kubernetes & Postgres Specialist',
            professional_summary: 'Incident triage specialist',
            availability_status: 'available',
            is_active: true,
            is_collaboration_permitted: true,
            is_eligible_for_collaboration: true,
            skills: [{ id: 'sk-1', name: 'PostgreSQL', slug: 'postgresql', description: 'PostgreSQL' }],
            created_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
          },
        });
      }
      if (url.endsWith('/api/v1/expert/skills/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/expert/invitations/')) {
        return jsonResponse({ results: [] });
      }
      if (url.endsWith('/api/v1/expert/collaborations/')) {
        return jsonResponse({ results: [] });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderAppAt('/login', 'en');

    const emailInput = await screen.findByLabelText(/Account Email/i);
    fireEvent.change(emailInput, {
      target: { value: 'expert@acme.io' },
    });
    fireEvent.change(screen.getByLabelText(/^Password$/i), {
      target: { value: 'ExpertPass123!' },
    });
    fireEvent.submit(emailInput.closest('form')!);

    await waitFor(
      () => {
        const alertEl = screen.queryByRole('alert');
        if (alertEl) {
          throw new Error(`Login error alert rendered: ${alertEl.textContent}`);
        }
        expect(screen.getByText(/Expert Workspace: expert@acme.io/i)).toBeTruthy();
      },
      { timeout: 4500 }
    );

    expect(screen.getByText(/Principal Kubernetes & Postgres Specialist/i)).toBeTruthy();
    expect(screen.queryByText(/Sina Rahimi/i)).toBeNull();
  });

  it('uses shared session Authorization Bearer token on OrgIntegrationsPage when signed into Live Backend', async () => {
    const authHeadersSeen: Array<string | null> = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const headers = new Headers(init?.headers);
      if (url.includes('/api/v1/organizations/acme-prod/')) {
        authHeadersSeen.push(headers.get('Authorization'));
      }
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-tok' });
      if (url.endsWith('/api/v1/auth/refresh/')) {
        return jsonResponse({ access: 'shared-session-jwt', token_type: 'Bearer', expires_in: 900 });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: { id: 'usr-acme-1', email: 'ops@acme.io', account_status: 'active' },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({
          results: [
            {
              organization: { id: 'org-acme-live', name: 'Acme Prod', slug: 'acme-prod', status: 'active' },
              membership: { id: 'm1', user_id: 'usr-acme-1', email: 'ops@acme.io', status: 'active', is_owner: true, joined_at: null, created_at: '' },
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/expert/profile/')) {
        return jsonResponse({ detail: 'Not found' }, 404);
      }
      if (url.endsWith('/api/v1/organizations/acme-prod/services/')) {
        return jsonResponse({ results: [] });
      }
      if (url.includes('/api/v1/organizations/acme-prod/integrations/')) {
        return jsonResponse({ results: [] });
      }
      return jsonResponse({}, 404);
    }) as typeof fetch;

    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    localStorage.setItem(STORAGE_KEYS.BACKEND_SESSION_HINT, '1');

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/acme-prod/integrations']}>
              <AppRoutes />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(
      () => {
        expect(screen.getByText(/Monitoring & Alerting Integrations/i)).toBeTruthy();
        expect(authHeadersSeen).toContain('Bearer shared-session-jwt');
      },
      { timeout: 4500 }
    );
  });

  it('preserves permitted deep-link route across unauthenticated redirect to /login and blocks cross-tenant or open redirects', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-tok' });
      if (url.endsWith('/api/v1/auth/login/')) {
        return jsonResponse({
          access: 'deep-jwt',
          token_type: 'Bearer',
          expires_in: 900,
          user: { id: 'usr-acme-1', email: 'ops@acme.io', account_status: 'active', email_verified: true },
        });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({
          user: { id: 'usr-acme-1', email: 'ops@acme.io', account_status: 'active', email_verified: true },
        });
      }
      if (url.endsWith('/api/v1/organizations/')) {
        return jsonResponse({
          results: [
            {
              organization: { id: 'org-acme-live', name: 'Acme Prod', slug: 'acme-prod', status: 'active' },
              membership: { id: 'm1', user_id: 'usr-acme-1', email: 'ops@acme.io', status: 'active', is_owner: true, joined_at: null, created_at: '' },
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/expert/profile/')) return jsonResponse({ detail: 'Not found' }, 404);
      if (url.endsWith('/api/v1/organizations/acme-prod/services/')) return jsonResponse({ results: [] });
      if (url.includes('/api/v1/organizations/acme-prod/integrations/')) return jsonResponse({ results: [] });
      return jsonResponse({}, 404);
    }) as typeof fetch;

    renderAppAt('/org/acme-prod/integrations', 'en');

    const emailInput = await screen.findByLabelText(/Account Email/i);
    fireEvent.change(emailInput, { target: { value: 'ops@acme.io' } });
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'StrongPass123!' } });
    fireEvent.submit(emailInput.closest('form')!);

    await waitFor(
      () => {
        expect(screen.getByText(/Monitoring & Alerting Integrations/i)).toBeTruthy();
      },
      { timeout: 4500 }
    );
    cleanup();

    // Unpermitted cross-tenant redirect and protocol-relative open redirect must fall back safely
    for (const unsafeFrom of ['/org/other-tenant/overview', '//evil.example/phish']) {
      localStorage.clear();
      localStorage.setItem(STORAGE_KEYS.LANG, 'en');
      render(
        <UiPreferencesProvider>
          <PlatformStoreProvider>
            <AuthSessionProvider>
              <MemoryRouter initialEntries={[{ pathname: '/login', state: { from: unsafeFrom } }]}>
                <AppRoutes />
              </MemoryRouter>
            </AuthSessionProvider>
          </PlatformStoreProvider>
        </UiPreferencesProvider>
      );
      const emailEl = await screen.findByLabelText(/Account Email/i);
      fireEvent.change(emailEl, { target: { value: 'ops@acme.io' } });
      fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'StrongPass123!' } });
      fireEvent.submit(emailEl.closest('form')!);
      await waitFor(
        () => {
          expect(screen.getAllByText(/Acme Prod/i).length).toBeGreaterThan(0);
          expect(screen.queryByText(/403 \/\/ ACCESS RESTRICTED/i)).toBeNull();
        },
        { timeout: 4500 }
      );
      cleanup();
    }
  });

  it('clears stale backend session hint and auth state when /auth/me rejects with 401', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/auth/csrf/')) return jsonResponse({ csrfToken: 'csrf-tok' });
      if (url.endsWith('/api/v1/auth/refresh/')) {
        return jsonResponse({ access: 'revoked-jwt', token_type: 'Bearer', expires_in: 900 });
      }
      if (url.endsWith('/api/v1/auth/me/')) {
        return jsonResponse({ detail: 'Token revoked' }, 401);
      }
      if (url.endsWith('/api/v1/organizations/')) return jsonResponse({ results: [] });
      if (url.endsWith('/api/v1/expert/profile/')) return jsonResponse({ detail: 'Not found' }, 404);
      return jsonResponse({}, 404);
    }) as typeof fetch;

    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    localStorage.setItem(STORAGE_KEYS.BACKEND_SESSION_HINT, '1');

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/acme-prod/overview']}>
              <AppRoutes />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    await waitFor(
      () => {
        expect(screen.getByLabelText(/Account Email/i)).toBeTruthy();
        expect(localStorage.getItem(STORAGE_KEYS.BACKEND_SESSION_HINT)).toBeNull();
      },
      { timeout: 4500 }
    );
  });
});
