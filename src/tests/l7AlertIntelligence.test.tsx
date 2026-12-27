// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { STORAGE_KEYS } from '../services/storageService';
import { AlertIntelligenceDashboard } from '../components/alerts/AlertIntelligenceDashboard';

const mockDashboardPayload = {
  window_days: 30,
  generated_at: '2026-12-22T10:00:00Z',
  truncated_to_max: false,
  on_demand_calculated: true,
  external_notification_delivered: false,
  summary: {
    total_alerts: 4,
    open_count: 2,
    unacknowledged_count: 2,
    acknowledged_count: 1,
    snoozed_count: 0,
    resolved_count: 1,
    reopened_count: 0,
    alert_groups_count: 1,
    suppressed_evaluations_count: 3,
    alerts_with_incident_count: 1,
    alerts_never_incident_count: 3,
    acked_without_incident_count: 1,
    confirmed_false_positive_count: 0,
    alert_to_incident_conversion_rate: null,
    mean_ack_seconds: null,
    median_ack_seconds: null,
    mean_resolution_seconds: 180,
    median_resolution_seconds: 180,
    overdue_ack_count: 1,
  },
  high_noise_rules: [
    {
      rule_id: 'rule-1',
      rule_name: 'Payments 5xx Burst',
      service_slug: 'payments',
      alert_count: 3,
      total_occurrences: 42,
      reopened_count: 1,
      acked_without_incident_count: 1,
      incident_count: 1,
    },
  ],
  high_frequency_sources: [
    {
      source_key: 'payments:software',
      service_slug: 'payments',
      monitoring_module: 'software',
      alert_count: 3,
      total_occurrences: 42,
    },
  ],
  overdue_alerts: [
    {
      alert_id: '11111111-1111-1111-1111-111111111111',
      title: 'Critical gateway timeout',
      service_slug: 'payments',
      severity: 'critical',
      status: 'open',
      escalation: {
        ack_sla_minutes: 15,
        expected_ack_by: '2026-12-22T09:15:00Z',
        is_ack_overdue: true,
        overdue_minutes: 45,
        is_escalation_due: true,
        current_escalation_level: 0,
        max_escalation_level: 5,
        recommendation: 'Ack SLA (15m) exceeded by 45m; escalate from L0 to L1.',
        on_demand_calculated: true,
        external_notification_delivered: false,
      },
    },
  ],
  reopened_alerts: [],
};

const mockGroupPayload = {
  id: '22222222-2222-2222-2222-222222222222',
  group_key: 'payments:5xx-group',
  title: 'Payments 5xx Cluster',
  status: 'open',
  correlation_basis: 'structured_signals',
  highest_severity: 'critical',
  service_slug: 'payments',
  environment_slug: 'prod',
  incident: {
    id: '33333333-3333-3333-3333-333333333333',
    title: 'Payments Outage',
    status: 'open',
    priority: 'P1',
  },
  summary_notes: '',
  total_members: 2,
  confirmed_count: 1,
  potential_count: 1,
  created_at: '2026-12-22T09:00:00Z',
  updated_at: '2026-12-22T09:30:00Z',
  members: [
    {
      id: 'mem-1',
      alert_id: '11111111-1111-1111-1111-111111111111',
      alert_title: 'Critical gateway timeout',
      service_slug: 'payments',
      environment_slug: 'prod',
      rule_name: 'Payments 5xx Burst',
      severity: 'critical',
      status: 'open',
      occurrence_count: 20,
      last_detected_at: '2026-12-22T09:50:00Z',
      relationship_classification: 'confirmed_relationship',
      origin: 'operator_confirmed',
      supporting_signals: [{ signal: 'shared_incident', value: ['33333333-3333-3333-3333-333333333333'] }],
      missing_information: [],
      explanation: 'Confirmed by shared linked incident.',
      operator_note: 'Primary alert for outage',
      decided_at: '2026-12-22T09:55:00Z',
    },
    {
      id: 'mem-2',
      alert_id: '44444444-4444-4444-4444-444444444444',
      alert_title: 'Secondary retry spike',
      service_slug: 'payments',
      environment_slug: 'prod',
      rule_name: 'Retry warning',
      severity: 'warning',
      status: 'open',
      occurrence_count: 12,
      last_detected_at: '2026-12-22T09:52:00Z',
      relationship_classification: 'potential_relationship',
      origin: 'system_proposed',
      supporting_signals: [{ signal: 'same_service', value: 'payments' }],
      missing_information: ['trace_or_request_id'],
      explanation: 'Potential relationship based on shared service within 24h.',
      operator_note: '',
      decided_at: null,
    },
  ],
};

function renderWithProviders(ui: React.ReactElement, lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <MemoryRouter>
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>{ui}</AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    </MemoryRouter>
  );
}

describe('L7 AlertIntelligenceDashboard', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
  });

  it('renders KPI summary, zero-denominator safe dashes, confirmed vs potential badges, and incident link in EN', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/alerts/intelligence/dashboard/')) {
        return new Response(JSON.stringify(mockDashboardPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [mockGroupPayload] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', { status: 404 });
    });

    renderWithProviders(
      <AlertIntelligenceDashboard
        orgSlug="acme-cloud"
        clientOptions={{ bearerToken: 'test-token' }}
        canManageAlerts={true}
      />,
      'en'
    );

    await waitFor(() => {
      expect(screen.getByText(/Alert Intelligence & Noise Reduction/i)).toBeTruthy();
    });
    expect(screen.getByText(/No background scheduler or external notification delivery/i)).toBeTruthy();
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('CONFIRMED_RELATIONSHIP')).toBeTruthy();
    expect(screen.getByText('POTENTIAL_RELATIONSHIP')).toBeTruthy();
    expect(screen.getAllByText(/Payments 5xx Burst/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('link', { name: /P1 · Payments Outage/i }).getAttribute('href')).toBe(
      '/org/acme-cloud/incidents/33333333-3333-3333-3333-333333333333'
    );
  });

  it('renders Persian RTL labels cleanly', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/alerts/intelligence/dashboard/')) {
        return new Response(JSON.stringify(mockDashboardPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [mockGroupPayload] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', { status: 404 });
    });

    renderWithProviders(
      <AlertIntelligenceDashboard
        orgSlug="acme-cloud"
        clientOptions={{ bearerToken: 'test-token' }}
        canManageAlerts={true}
      />,
      'fa'
    );

    await waitFor(() => {
      expect(screen.getByText(/داشبورد هوش هشدار و کاهش نویز/)).toBeTruthy();
    });
    expect(screen.getByText('رابطه تاییدشده')).toBeTruthy();
    expect(screen.getByText('رابطه احتمالی')).toBeTruthy();
  });

  it('allows operator to confirm a group member relationship with rationale', async () => {
    const updatedGroup = {
      ...mockGroupPayload,
      confirmed_count: 2,
      potential_count: 0,
      members: mockGroupPayload.members.map((m) =>
        m.alert_id === '44444444-4444-4444-4444-444444444444'
          ? {
              ...m,
              relationship_classification: 'confirmed_relationship' as const,
              origin: 'operator_confirmed' as const,
              operator_note: 'Confirmed via shared retry storm',
            }
          : m
      ),
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('/members/decide/') && init?.method === 'POST') {
        return new Response(JSON.stringify({ alert_group: updatedGroup }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts/intelligence/dashboard/')) {
        return new Response(JSON.stringify(mockDashboardPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [mockGroupPayload] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', { status: 404 });
    });

    renderWithProviders(
      <AlertIntelligenceDashboard
        orgSlug="acme-cloud"
        clientOptions={{ bearerToken: 'test-token' }}
        canManageAlerts={true}
      />,
      'en'
    );

    await waitFor(() => {
      expect(screen.getByText('POTENTIAL_RELATIONSHIP')).toBeTruthy();
    });

    const inputs = screen.getAllByPlaceholderText(/Decision rationale/i);
    fireEvent.change(inputs[1], { target: { value: 'Confirmed via shared retry storm' } });
    const confirmBtns = screen.getAllByRole('button', { name: 'Confirm' });
    fireEvent.click(confirmBtns[1]);

    await waitFor(() => {
      expect(screen.getAllByText('CONFIRMED_RELATIONSHIP').length).toBe(2);
    });
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining('/members/decide/'),
      expect.objectContaining({ method: 'POST' })
    );
  });

  it('shows error banner and recovers cleanly on retry', async () => {
    let attempts = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/alerts/intelligence/dashboard/')) {
        attempts += 1;
        if (attempts === 1) {
          return new Response(JSON.stringify({ detail: 'Service unavailable' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          });
        }
        return new Response(JSON.stringify(mockDashboardPayload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', { status: 404 });
    });

    renderWithProviders(
      <AlertIntelligenceDashboard
        orgSlug="acme-cloud"
        clientOptions={{ bearerToken: 'test-token' }}
        canManageAlerts={true}
      />,
      'en'
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByText(/Alert Intelligence & Noise Reduction/i)).toBeTruthy();
    });
  });

  it('guards against stale responses when switching organizations', async () => {
    let resolveOrgA!: (res: Response) => void;
    const orgAPromise = new Promise<Response>((resolve) => {
      resolveOrgA = resolve;
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/org-a/alerts/intelligence/dashboard/')) {
        return orgAPromise;
      }
      if (url.includes('/org-a/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [] }), { status: 200 });
      }
      if (url.includes('/org-b/alerts/intelligence/dashboard/')) {
        return new Response(
          JSON.stringify({
            ...mockDashboardPayload,
            summary: { ...mockDashboardPayload.summary, total_alerts: 99 },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url.includes('/org-b/alerts/persisted-groups/')) {
        return new Response(JSON.stringify({ results: [] }), { status: 200 });
      }
      return new Response('{}', { status: 404 });
    });

    const { rerender } = renderWithProviders(
      <AlertIntelligenceDashboard
        orgSlug="org-a"
        clientOptions={{ bearerToken: 'test-token' }}
        canManageAlerts={true}
      />,
      'en'
    );

    rerender(
      <MemoryRouter>
        <UiPreferencesProvider>
          <PlatformStoreProvider>
            <AuthSessionProvider>
              <AlertIntelligenceDashboard
                orgSlug="org-b"
                clientOptions={{ bearerToken: 'test-token' }}
                canManageAlerts={true}
              />
            </AuthSessionProvider>
          </PlatformStoreProvider>
        </UiPreferencesProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('99')).toBeTruthy();
    });

    // Resolve stale org-a response later; org-b count MUST remain 99!
    resolveOrgA(
      new Response(
        JSON.stringify({
          ...mockDashboardPayload,
          summary: { ...mockDashboardPayload.summary, total_alerts: 12 },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    await new Promise((r) => setTimeout(r, 30));
    expect(screen.getByText('99')).toBeTruthy();
    expect(screen.queryByText('12')).toBeNull();
  });
});
