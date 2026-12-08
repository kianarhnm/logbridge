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
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { STORAGE_KEYS } from '../services/storageService';
import { OrgAlertsPage, OrgLogsPage } from '../pages/organization/OrgMonitoringPages';
import { OrgPoliciesPage } from '../pages/organization/OrgIncidentAndPolicyPages';
import {
  OrgMembersPage,
  OrgRolesPage,
  OrgServicesPage,
  OrgSettingsPage,
} from '../pages/organization/OrgKnowledgeAndGovernancePages';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderOrgRoute(path: string, routePath: string, element: React.ReactElement) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path={routePath} element={element} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 2 Remaining Organization Pages — Live Backend API Wiring', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('loads live backend alerts, acknowledges, and resolves them', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/alerts/alt-1/acknowledge/') && method === 'POST') {
        return makeJsonResponse({
          alert: {
            id: 'alt-1',
            organization: 'org-1',
            service: 'svc-1',
            service_slug: 'checkout-api',
            environment: null,
            environment_slug: null,
            rule: 'rule-1',
            rule_name: 'High 5xx',
            rule_type: 'log_count',
            monitoring_module: 'software',
            title: 'Checkout Latency Spike',
            description: 'Latency exceeded 1500ms',
            severity: 'critical',
            status: 'acknowledged',
            first_detected_at: '2026-12-01T10:00:00Z',
            last_detected_at: '2026-12-01T10:05:00Z',
            last_notified_at: null,
            occurrence_count: 3,
            fingerprint: 'fp-1',
            acknowledged_at: '2026-12-01T10:06:00Z',
            resolved_at: null,
            reopened_at: null,
            last_log_event_summary: null,
            last_metric_point_summary: null,
            created_at: '2026-12-01T10:00:00Z',
            updated_at: '2026-12-01T10:06:00Z',
          },
        });
      }
      if (url.includes('/alerts/alt-1/resolve/') && method === 'POST') {
        return makeJsonResponse({
          alert: {
            id: 'alt-1',
            organization: 'org-1',
            service: 'svc-1',
            service_slug: 'checkout-api',
            environment: null,
            environment_slug: null,
            rule: 'rule-1',
            rule_name: 'High 5xx',
            rule_type: 'log_count',
            monitoring_module: 'software',
            title: 'Checkout Latency Spike',
            description: 'Latency exceeded 1500ms',
            severity: 'critical',
            status: 'resolved',
            first_detected_at: '2026-12-01T10:00:00Z',
            last_detected_at: '2026-12-01T10:05:00Z',
            last_notified_at: null,
            occurrence_count: 3,
            fingerprint: 'fp-1',
            acknowledged_at: '2026-12-01T10:06:00Z',
            resolved_at: '2026-12-01T10:07:00Z',
            reopened_at: null,
            last_log_event_summary: null,
            last_metric_point_summary: null,
            created_at: '2026-12-01T10:00:00Z',
            updated_at: '2026-12-01T10:07:00Z',
          },
        });
      }
      if (url.includes('/alerts/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'alt-1',
              organization: 'org-1',
              service: 'svc-1',
              service_slug: 'checkout-api',
              environment: null,
              environment_slug: null,
              rule: 'rule-1',
              rule_name: 'High 5xx',
              rule_type: 'log_count',
              monitoring_module: 'software',
              title: 'Checkout Latency Spike',
              description: 'Latency exceeded 1500ms',
              severity: 'critical',
              status: 'open',
              first_detected_at: '2026-12-01T10:00:00Z',
              last_detected_at: '2026-12-01T10:05:00Z',
              last_notified_at: null,
              occurrence_count: 3,
              fingerprint: 'fp-1',
              acknowledged_at: null,
              resolved_at: null,
              reopened_at: null,
              last_log_event_summary: null,
              last_metric_point_summary: null,
              created_at: '2026-12-01T10:00:00Z',
              updated_at: '2026-12-01T10:05:00Z',
            },
          ],
        });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          is_owner: true,
          effective_permissions: ['alert.view', 'alert.acknowledge', 'alert.resolve'],
        });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/alerts', '/org/:orgSlug/alerts', <OrgAlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('Checkout Latency Spike')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
    await waitFor(() => {
      expect(screen.getByText('acknowledged')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Resolve' }));
    await waitFor(() => {
      expect(screen.getByText('resolved')).toBeTruthy();
    });
  });

  it('loads alert rules, disables an enabled rule, and renders telemetry logs', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/alert-rules/rule-1/disable/') && method === 'POST') {
        return makeJsonResponse({
          alert_rule: {
            id: 'rule-1',
            organization: 'org-1',
            service: 'svc-1',
            service_slug: 'payments-core',
            environment: null,
            environment_slug: null,
            monitoring_module: 'software',
            name: 'Payments Error Burst',
            description: '',
            rule_type: 'log_count',
            condition_config: { min_severity: 'error', threshold: 10 },
            severity: 'error',
            is_enabled: false,
            evaluation_window_seconds: 300,
            cooldown_seconds: 300,
            reopen_on_recurrence: false,
            is_archived: false,
            archived_at: null,
            created_at: '2026-12-01T10:00:00Z',
            updated_at: '2026-12-01T10:02:00Z',
          },
        });
      }
      if (url.includes('/alert-rules/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'rule-1',
              organization: 'org-1',
              service: 'svc-1',
              service_slug: 'payments-core',
              environment: null,
              environment_slug: null,
              monitoring_module: 'software',
              name: 'Payments Error Burst',
              description: '',
              rule_type: 'log_count',
              condition_config: { min_severity: 'error', threshold: 10 },
              severity: 'error',
              is_enabled: true,
              evaluation_window_seconds: 300,
              cooldown_seconds: 300,
              reopen_on_recurrence: false,
              is_archived: false,
              archived_at: null,
              created_at: '2026-12-01T10:00:00Z',
              updated_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/telemetry/logs/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'log-1',
              organization: 'org-1',
              service: 'svc-1',
              service_slug: 'payments-core',
              environment: 'env-1',
              environment_slug: 'production',
              integration: null,
              monitoring_module: 'software',
              source: 'otlp',
              source_event_id: 'evt-9001',
              event_type: 'http_error',
              severity: 'error',
              message: 'Upstream timeout on /v2/charge',
              occurred_at: '2026-12-01T10:00:00Z',
              received_at: '2026-12-01T10:00:01Z',
              attributes: {},
              fingerprint: 'fp-log-1',
              created_at: '2026-12-01T10:00:01Z',
            },
          ],
        });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'svc-1',
              organization: 'org-1',
              name: 'Payments Core',
              slug: 'payments-core',
              service_type: 'application',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/policies', '/org/:orgSlug/policies', <OrgPoliciesPage />);
    await waitFor(() => {
      expect(screen.getByText('Payments Error Burst')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: 'Disable' }));
    await waitFor(() => {
      expect(screen.getByText('DISABLED')).toBeTruthy();
    });

    cleanup();
    renderOrgRoute('/org/acme-cloud/logs', '/org/:orgSlug/logs', <OrgLogsPage />);
    await waitFor(() => {
      expect(screen.getByText('Upstream timeout on /v2/charge')).toBeTruthy();
    });
  });

  it('loads services, members, roles, settings and shows explicit 403 error without demo fallback', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();

      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'env-1',
              organization: 'org-1',
              service: 'svc-1',
              name: 'Production',
              slug: 'production',
              environment_type: 'production',
              is_restricted: false,
              lifecycle_status: 'active',
            },
          ],
        });
      }
      if (url.includes('/services/svc-1/monitoring-capabilities/')) {
        return makeJsonResponse({
          service_id: 'svc-1',
          service_slug: 'billing-api',
          service_name: 'Billing API',
          service_lifecycle_status: 'active',
          service_is_archived: false,
          effective_modules: ['software'],
          modules: [],
        });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'svc-1',
              organization: 'org-1',
              name: 'Billing API',
              slug: 'billing-api',
              service_type: 'application',
              criticality: 'tier_2_core',
              lifecycle_status: 'active',
            },
          ],
        });
      }
      if (url.includes('/monitoring-modules/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/members/') && !url.includes('/roles/')) {
        return makeJsonResponse({ detail: 'Missing organization.members.view permission' }, 403);
      }
      if (url.includes('/roles/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'role-1',
              name: 'Org Admin',
              slug: 'org-admin',
              description: '',
              scope_type: 'organization',
              organization: 'org-1',
              is_system: true,
              is_assignable: true,
              is_active: true,
              permission_codes: ['incident.view', 'analytics.view'],
              created_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      if (url.endsWith('/organizations/acme-cloud/')) {
        return makeJsonResponse({
          organization: {
            id: 'org-1',
            name: 'Acme Cloud Live',
            slug: 'acme-cloud',
            legal_name: 'Acme Cloud Inc.',
            status: 'active',
            industry: 'FinTech',
            website: 'https://acme.example',
            primary_contact_email: 'ops@acme.example',
            country_code: 'DE',
            timezone_name: 'Europe/Berlin',
            created_by: null,
            created_at: '2026-12-01T10:00:00Z',
            updated_at: '2026-12-01T10:00:00Z',
          },
          membership: {
            id: 'mem-1',
            user_id: 'u-1',
            email: 'owner@acme.example',
            status: 'active',
            is_owner: true,
            joined_at: null,
            created_at: '2026-12-01T10:00:00Z',
          },
        });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/services', '/org/:orgSlug/services', <OrgServicesPage />);
    await waitFor(() => {
      expect(screen.getByText('Billing API')).toBeTruthy();
    });

    cleanup();
    renderOrgRoute('/org/acme-cloud/members', '/org/:orgSlug/members', <OrgMembersPage />);
    await waitFor(() => {
      expect(screen.getByText(/Access Denied by Organization RBAC/i)).toBeTruthy();
    });
    expect(screen.queryByText(/HyperShop/i)).toBeNull();

    cleanup();
    renderOrgRoute('/org/acme-cloud/roles', '/org/:orgSlug/roles', <OrgRolesPage />);
    await waitFor(() => {
      expect(screen.getByText('Org Admin')).toBeTruthy();
    });

    cleanup();
    renderOrgRoute('/org/acme-cloud/settings', '/org/:orgSlug/settings', <OrgSettingsPage />);
    await waitFor(() => {
      expect(screen.getByDisplayValue('Acme Cloud Live')).toBeTruthy();
    });
  });

  it('edits alert rules, toggles archived alert rules, edits service metadata, and archives environments', async () => {
    const requestedRuleUrls: string[] = [];
    let ruleState = {
      id: 'rule-1',
      organization: 'org-1',
      service: 'svc-1',
      service_slug: 'payments-core',
      environment: null,
      environment_slug: null,
      monitoring_module: 'software',
      name: 'Payments Error Burst',
      description: '',
      rule_type: 'log_count' as const,
      condition_config: { min_severity: 'error', threshold: 10 },
      severity: 'error' as 'critical' | 'error' | 'warning' | 'info',
      is_enabled: true,
      evaluation_window_seconds: 300,
      cooldown_seconds: 300,
      reopen_on_recurrence: false,
      is_archived: false,
      archived_at: null,
      created_at: '2026-12-01T10:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    };
    const archivedRule = {
      ...ruleState,
      id: 'rule-2',
      name: 'Legacy Timeout Rule',
      is_enabled: false,
      is_archived: true,
      archived_at: '2026-12-01T11:00:00Z',
    };
    let svcState = {
      id: 'svc-1',
      organization: 'org-1',
      name: 'Billing API',
      slug: 'billing-api',
      service_type: 'application',
      criticality: 'tier_2_core',
      lifecycle_status: 'active',
    };
    let envState = {
      id: 'env-1',
      organization: 'org-1',
      service: 'svc-1',
      name: 'Production',
      slug: 'production',
      environment_type: 'production',
      is_restricted: true,
      lifecycle_status: 'active',
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/alert-rules/rule-1/') && method === 'PATCH') {
        const body = JSON.parse(String(init?.body || '{}')) as {
          name?: string;
          severity?: 'critical' | 'error' | 'warning' | 'info';
          evaluation_window_seconds?: number;
          condition_config?: Record<string, unknown>;
        };
        ruleState = {
          ...ruleState,
          name: body.name || ruleState.name,
          severity: body.severity || ruleState.severity,
          evaluation_window_seconds:
            body.evaluation_window_seconds ?? ruleState.evaluation_window_seconds,
          condition_config: { ...ruleState.condition_config, ...(body.condition_config || {}) },
        };
        return makeJsonResponse({ alert_rule: ruleState });
      }

      if (url.includes('/alert-rules/')) {
        requestedRuleUrls.push(url);
        const showArch = url.includes('include_archived=true');
        return makeJsonResponse({
          results: showArch ? [ruleState, archivedRule] : [ruleState],
        });
      }

      if (url.includes('/services/svc-1/environments/env-1/archive/') && method === 'POST') {
        envState = { ...envState, lifecycle_status: 'archived' };
        return makeJsonResponse({ environment: envState });
      }

      if (url.includes('/services/svc-1/environments/')) {
        return makeJsonResponse({ results: [envState] });
      }

      if (url.includes('/services/svc-1/monitoring-capabilities/')) {
        return makeJsonResponse({
          service_id: 'svc-1',
          service_slug: 'billing-api',
          service_name: svcState.name,
          service_lifecycle_status: 'active',
          service_is_archived: false,
          effective_modules: ['software'],
          modules: [],
        });
      }

      if (url.includes('/services/svc-1/') && method === 'PATCH') {
        const body = JSON.parse(String(init?.body || '{}')) as {
          name?: string;
          service_type?: string;
          criticality?: string;
        };
        svcState = {
          ...svcState,
          name: body.name || svcState.name,
          service_type: body.service_type || svcState.service_type,
          criticality: body.criticality || svcState.criticality,
        };
        return makeJsonResponse({ service: svcState });
      }

      if (url.includes('/services/')) {
        return makeJsonResponse({ results: [svcState] });
      }

      if (url.includes('/monitoring-modules/')) {
        return makeJsonResponse({ results: [] });
      }

      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/policies', '/org/:orgSlug/policies', <OrgPoliciesPage />);
    await waitFor(() => {
      expect(screen.getByText('Payments Error Burst')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /^Edit$/i }));
    fireEvent.change(screen.getByLabelText(/Edit rule name/i), {
      target: { value: 'Payments Critical Surge' },
    });
    fireEvent.change(screen.getByLabelText(/Edit rule threshold/i), {
      target: { value: '25' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Rule/i }));

    await waitFor(() => {
      expect(screen.getByText('Payments Critical Surge')).toBeTruthy();
      expect(screen.getByText(/"threshold":25/)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('checkbox', { name: /Show Archived/i }));
    await waitFor(() => {
      expect(screen.getByText('Legacy Timeout Rule')).toBeTruthy();
      expect(screen.getByText('ARCHIVED')).toBeTruthy();
    });
    expect(requestedRuleUrls.some((u) => u.includes('include_archived=true'))).toBe(true);

    cleanup();
    renderOrgRoute('/org/acme-cloud/services', '/org/:orgSlug/services', <OrgServicesPage />);
    await waitFor(() => {
      expect(screen.getByText('Billing API')).toBeTruthy();
      expect(screen.getByText('production')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /^Edit$/i }));
    fireEvent.change(screen.getByLabelText(/Edit service name billing-api/i), {
      target: { value: 'Billing Gateway v2' },
    });
    fireEvent.change(screen.getByLabelText(/Edit service criticality billing-api/i), {
      target: { value: 'tier_1_critical' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Service/i }));

    await waitFor(() => {
      expect(screen.getByText('Billing Gateway v2')).toBeTruthy();
      expect(screen.getByText(/tier_1_critical/)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Archive environment production/i }));
    await waitFor(() => {
      expect(screen.getByText('production (archived)')).toBeTruthy();
    });
  });
});

