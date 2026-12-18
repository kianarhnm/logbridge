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
import { OrgAlertsPage } from '../pages/organization/OrgMonitoringPages';
import { OrgPoliciesPage } from '../pages/organization/OrgIncidentAndPolicyPages';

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

describe('Phase 4.5 Advanced Alerting & Intelligent Alert Management UI', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('supports dependency clustering, snooze/unsnooze, team assignment, escalation, rule evaluation, evaluation snapshots, and suppression windows', async () => {
    let alertState = {
      id: 'alt-45',
      organization: 'org-1',
      service: 'svc-1',
      service_slug: 'checkout-api',
      environment: 'env-1',
      environment_slug: 'production',
      rule: 'rule-45',
      rule_name: 'Checkout SLO Breach',
      rule_type: 'slo_compliance',
      monitoring_module: 'software',
      title: 'Checkout Availability Below 99%',
      description: 'SLO error budget burn accelerating',
      severity: 'critical',
      status: 'open',
      first_detected_at: '2026-12-10T10:00:00Z',
      last_detected_at: '2026-12-10T10:15:00Z',
      last_notified_at: '2026-12-10T10:15:00Z',
      occurrence_count: 4,
      fingerprint: 'fp-45',
      group_key: 'checkout-critical',
      assigned_team: null as string | null,
      assigned_team_name: null as string | null,
      assigned_membership: null as string | null,
      assigned_membership_email: null as string | null,
      escalation_level: 0,
      last_escalated_at: null as string | null,
      snoozed_until: null as string | null,
      snoozed_at: null as string | null,
      snooze_reason: '',
      acknowledged_at: null,
      resolved_at: null,
      reopened_at: null,
      last_log_event_summary: null,
      last_metric_point_summary: null,
      correlated_incidents: [],
      created_at: '2026-12-10T10:00:00Z',
      updated_at: '2026-12-10T10:15:00Z',
    };

    let suppressionsState = [
      {
        id: 'supp-1',
        organization: 'org-1',
        name: 'Staging Maintenance',
        description: '',
        service: 'svc-1',
        service_slug: 'checkout-api',
        environment: null,
        environment_slug: null,
        rule: null,
        rule_name: null,
        monitoring_module: 'software',
        max_severity: 'error',
        allow_critical_suppression: false,
        starts_at: '2026-12-10T09:00:00Z',
        ends_at: '2099-12-10T12:00:00Z',
        reason: 'Rolling deployment maintenance window',
        is_revoked: false,
        revoked_at: null,
        revoked_by: null,
        created_by: 'u-1',
        is_active_now: true,
        created_at: '2026-12-10T08:55:00Z',
        updated_at: '2026-12-10T08:55:00Z',
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/alerts/groups/') && method === 'GET') {
        return makeJsonResponse({
          group_by: 'dependency_cluster',
          results: [
            {
              group_key: 'cluster:checkout-api+payments-db',
              group_by: 'dependency_cluster',
              title: 'Dependency Cluster: checkout-api, payments-db',
              service_slugs: ['checkout-api', 'payments-db'],
              total_alerts: 1,
              open_count: 1,
              acknowledged_count: 0,
              snoozed_count: 0,
              resolved_count: 0,
              total_occurrences: 4,
              highest_severity: 'critical',
              latest_detected_at: '2026-12-10T10:15:00Z',
              correlated_incidents: [],
              alerts: [alertState],
            },
          ],
        });
      }

      if (url.includes('/alerts/alt-45/evaluations/') && method === 'GET') {
        return makeJsonResponse({
          results: [
            {
              id: 'eval-1',
              organization: 'org-1',
              rule: 'rule-45',
              rule_name: 'Checkout SLO Breach',
              rule_type: 'slo_compliance',
              evaluation_source: 'slo_evaluation',
              alert: 'alt-45',
              suppression_rule: null,
              suppression_rule_name: null,
              log_event: null,
              metric_point: null,
              matched: true,
              outcome: 'created_alert',
              metric_snapshot: { sli_value: 96.4, burn_rate: 4.5 },
              created_at: '2026-12-10T10:00:00Z',
            },
          ],
        });
      }

      if (url.includes('/alerts/alt-45/snooze/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { reason?: string };
        alertState = {
          ...alertState,
          status: 'snoozed',
          snoozed_until: '2099-12-10T11:15:00Z',
          snooze_reason: body.reason || '',
        };
        return makeJsonResponse({ alert: alertState });
      }

      if (url.includes('/alerts/alt-45/unsnooze/') && method === 'POST') {
        alertState = {
          ...alertState,
          status: 'reopened',
          snoozed_until: null,
        };
        return makeJsonResponse({ alert: alertState });
      }

      if (url.includes('/alerts/alt-45/assign/') && method === 'POST') {
        alertState = {
          ...alertState,
          assigned_team: 'team-1',
          assigned_team_name: 'Payments On-Call',
          assigned_membership: 'mem-1',
          assigned_membership_email: 'oncall@acme.example',
        };
        return makeJsonResponse({ alert: alertState });
      }

      if (url.includes('/alerts/alt-45/escalate/') && method === 'POST') {
        alertState = {
          ...alertState,
          escalation_level: (alertState.escalation_level || 0) + 1,
        };
        return makeJsonResponse({ alert: alertState });
      }

      if (url.includes('/alert-rules/evaluate/') && method === 'POST') {
        return makeJsonResponse({
          evaluated_at: '2026-12-10T10:20:00Z',
          rules_evaluated: 3,
          evaluations_count: 3,
          escalated_alerts_count: 1,
          outcome_counts: { updated_alert: 1 },
        });
      }

      if (url.includes('/alert-suppressions/supp-1/revoke/') && method === 'POST') {
        suppressionsState = suppressionsState.map((s) =>
          s.id === 'supp-1' ? { ...s, is_revoked: true, is_active_now: false } : s
        );
        return makeJsonResponse({ alert_suppression: suppressionsState[0] });
      }

      if (url.includes('/alert-suppressions/') && method === 'GET') {
        return makeJsonResponse({ results: suppressionsState });
      }

      if (url.includes('/teams/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'team-1',
              organization: 'org-1',
              department: null,
              name: 'Payments On-Call',
              slug: 'payments-on-call',
              description: '',
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }

      if (url.includes('/members/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'mem-1',
              user_id: 'u-2',
              email: 'oncall@acme.example',
              status: 'active',
              is_owner: false,
              joined_at: '2026-12-01T00:00:00Z',
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }

      if (url.includes('/alerts/')) {
        return makeJsonResponse({ results: [alertState] });
      }

      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'svc-1',
              organization: 'org-1',
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'api',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes('/authorization/me/')) {
        return makeJsonResponse({
          is_owner: true,
          effective_permissions: ['alerts.view', 'alerts.manage', 'alert_rules.view', 'alert_rules.manage'],
        });
      }

      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/alerts', '/org/:orgSlug/alerts', <OrgAlertsPage />);

    await waitFor(() => {
      expect(screen.getByText('Checkout Availability Below 99%')).toBeTruthy();
    });

    // Switch grouping to Dependency Clusters
    fireEvent.change(screen.getByLabelText(/Group alerts by/i), {
      target: { value: 'dependency_cluster' },
    });
    await waitFor(() => {
      expect(screen.getByText('Dependency Cluster: checkout-api, payments-db')).toBeTruthy();
    });

    // Snooze alert
    fireEvent.click(screen.getByRole('button', { name: /Snooze/i }));
    fireEvent.click(screen.getByRole('button', { name: /Confirm Snooze/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Unsnooze/i })).toBeTruthy();
    });

    // Unsnooze alert
    fireEvent.click(screen.getByRole('button', { name: /Unsnooze/i }));
    await waitFor(() => {
      expect(screen.getByText('reopened')).toBeTruthy();
    });

    // Assign alert
    fireEvent.click(screen.getByRole('button', { name: /^Assign$/i }));
    await waitFor(() => {
      expect(screen.getByText('Payments On-Call')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText(/Select assigned team/i), {
      target: { value: 'team-1' },
    });
    fireEvent.change(screen.getByLabelText(/Select assigned responder/i), {
      target: { value: 'mem-1' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Assignment/i }));
    await waitFor(() => {
      expect(screen.getByText(/Payments On-Call \/ oncall@acme\.example/i)).toBeTruthy();
    });

    // Escalate alert
    fireEvent.click(screen.getByRole('button', { name: /^Escalate$/i }));
    await waitFor(() => {
      expect(screen.getByText('L1')).toBeTruthy();
    });

    // Evaluate rules button
    fireEvent.click(screen.getByRole('button', { name: /Evaluate Rules/i }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([req]) => String(req).includes('/alert-rules/evaluate/'))
      ).toBe(true);
    });

    // Open Alert Detail Modal & check evaluation snapshot
    fireEvent.click(screen.getByRole('button', { name: /Details/i }));
    await waitFor(() => {
      expect(screen.getByText('created_alert')).toBeTruthy();
      expect(screen.getByText(/"burn_rate":4.5/)).toBeTruthy();
    });
    // Close detail modal (escape or close button)
    fireEvent.keyDown(window, { key: 'Escape' });

    // Switch to Maintenance Windows tab & revoke window
    fireEvent.click(screen.getByRole('button', { name: /Maintenance Windows/i }));
    await waitFor(() => {
      expect(screen.getByText('Staging Maintenance')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Revoke Window/i }));
    await waitFor(() => {
      expect(screen.queryByText('Staging Maintenance')).toBeNull();
    });
  });

  it('creates an advanced slo_compliance rule with noise reduction and team routing in LiveOrgPoliciesPanel', async () => {
    const capturedPayloads: Array<Record<string, unknown>> = [];
    const createdRule = {
      id: 'rule-slo-1',
      organization: 'org-1',
      service: 'svc-1',
      service_slug: 'checkout-api',
      environment: null,
      environment_slug: null,
      monitoring_module: 'software',
      name: 'Checkout SLO Breach Rule',
      description: '',
      rule_type: 'slo_compliance',
      condition_config: { breach_statuses: ['breaching', 'exhausted'], min_events: 10, consecutive_breaches: 2 },
      severity: 'critical',
      is_enabled: true,
      evaluation_window_seconds: 300,
      cooldown_seconds: 300,
      reopen_on_recurrence: false,
      owner_team: 'team-1',
      owner_team_name: 'SRE Core',
      is_archived: false,
      archived_at: null,
      created_at: '2026-12-10T10:00:00Z',
      updated_at: '2026-12-10T10:00:00Z',
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/alert-rules/') && method === 'POST') {
        capturedPayloads.push(JSON.parse(String(init?.body || '{}')) as Record<string, unknown>);
        return makeJsonResponse({ alert_rule: createdRule }, 201);
      }
      if (url.includes('/alert-rules/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/services/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'svc-1',
              organization: 'org-1',
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'api',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }
      if (url.includes('/teams/')) {
        return makeJsonResponse({
          results: [
            {
              id: 'team-1',
              organization: 'org-1',
              department: null,
              name: 'SRE Core',
              slug: 'sre-core',
              description: '',
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/slos/')) {
        return makeJsonResponse({ results: [] });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderOrgRoute('/org/acme-cloud/policies', '/org/:orgSlug/policies', <OrgPoliciesPage />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /New Alert Rule/i })).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /New Alert Rule/i }));

    fireEvent.change(screen.getByPlaceholderText('Checkout 5xx Surge'), {
      target: { value: 'Checkout SLO Breach Rule' },
    });
    fireEvent.change(screen.getByLabelText(/Rule Type/i), {
      target: { value: 'slo_compliance' },
    });
    fireEvent.change(screen.getByLabelText(/Consecutive Checks/i), {
      target: { value: '2' },
    });
    await waitFor(() => {
      expect(screen.getByText('SRE Core')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText(/Owner Team/i), {
      target: { value: 'team-1' },
    });
    fireEvent.change(screen.getByPlaceholderText('15'), {
      target: { value: '20' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create Alert Rule/i }));

    await waitFor(() => {
      expect(screen.getByText('Checkout SLO Breach Rule')).toBeTruthy();
      expect(screen.getByText(/Team: SRE Core/)).toBeTruthy();
    });

    expect(capturedPayloads).toHaveLength(1);
    const createdPayload = capturedPayloads[0];
    expect(createdPayload.rule_type).toBe('slo_compliance');
    expect(createdPayload.owner_team_id).toBe('team-1');
    expect(createdPayload.routing_config).toEqual({ escalate_after_minutes: 20 });
  });
});
