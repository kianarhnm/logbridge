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
import { LiveIncidentActionItemsTab } from '../components/incidents/LiveIncidentActionItemsTab';
import { LiveOrgActionItemsDashboard } from '../components/incidents/LiveOrgActionItemsDashboard';
import { LiveIncidentPostmortemTab } from '../components/incidents/LiveIncidentPostmortemTab';
import type {
  IncidentActionItemDto,
  IncidentDto,
  OrgMemberSummaryDto,
} from '../services/incidentApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const BASE_INCIDENT: IncidentDto = {
  id: 'inc-101',
  organization: 'org-1',
  service: 'svc-pay',
  service_name: 'Payments API',
  service_slug: 'payments-api',
  environment: 'env-prod',
  environment_name: 'Production',
  environment_slug: 'production',
  monitoring_module: 'software',
  title: 'Payments Timeout Spike',
  description: 'Timeout spikes after gateway deploy.',
  severity: 'error',
  priority: 'P1',
  status: 'investigating',
  source_alert: null,
  source_rule: null,
  source_rule_name: null,
  correlation_key: 'k-101',
  occurrence_count: 2,
  linked_alert_count: 1,
  affected_services: [],
  post_incident_review: {
    id: 'pir-101',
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
  investigating_started_by: null,
  investigating_started_by_membership: null,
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

const MEMBERS: OrgMemberSummaryDto[] = [
  {
    id: 'mem-1',
    user_id: 'u-1',
    email: 'owner@acme.test',
    status: 'active',
    is_owner: true,
    joined_at: '2026-12-01T00:00:00Z',
    created_at: '2026-12-01T00:00:00Z',
  },
  {
    id: 'mem-2',
    user_id: 'u-2',
    email: 'reviewer@acme.test',
    status: 'active',
    is_owner: false,
    joined_at: '2026-12-01T00:00:00Z',
    created_at: '2026-12-01T00:00:00Z',
  },
];

function makeActionItem(overrides: Partial<IncidentActionItemDto> = {}): IncidentActionItemDto {
  return {
    id: 'act-1',
    organization: 'org-1',
    incident: 'inc-101',
    incident_title: 'Payments Timeout Spike',
    incident_status: 'investigating',
    service_id: 'svc-pay',
    service_name: 'Payments API',
    environment_id: 'env-prod',
    environment_name: 'Production',
    post_incident_review: 'pir-101',
    legacy_task_id: null,
    title: 'Add circuit breaker to gateway client',
    description: 'Prevent cascading timeouts.',
    status: 'open',
    priority: 'high',
    category: 'reliability',
    assignee_id: 'u-1',
    assignee_membership_id: 'mem-1',
    assignee_email: 'owner@acme.test',
    due_at: '2026-12-01T12:00:00Z',
    is_overdue: true,
    due_timing: 'overdue',
    started_at: null,
    completed_at: null,
    completed_by_id: null,
    completed_by_email: null,
    completion_summary: '',
    cancelled_at: null,
    cancelled_by_email: null,
    cancellation_reason: '',
    requires_verification: true,
    verification_status: 'pending',
    verified_at: null,
    verified_by_id: null,
    verified_by_email: null,
    verification_notes: '',
    reopened_at: null,
    reopen_reason: '',
    last_completion_snapshot: {},
    linked_evidence: [
      {
        id: 'ev-1',
        source_type: 'log_event',
        source_identifier: 'log-abc',
        source_label: 'Gateway timeout log',
        redacted: false,
      },
    ],
    allowed_transitions: ['in_progress', 'blocked', 'cancelled'],
    can_verify: false,
    created_by_email: 'owner@acme.test',
    created_at: '2026-12-22T07:00:00Z',
    updated_at: '2026-12-22T07:00:00Z',
    ...overrides,
  };
}

function renderWithProviders(ui: React.ReactElement, initialEntry = '/org/acme/incidents/inc-101?tab=action_items', lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="*" element={ui} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('L4 Action Items Tracking & Follow-up Verification', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('loads incident action items, displays overdue & evidence links, creates and transitions items', async () => {
    const initialItem = makeActionItem();
    const createdItem = makeActionItem({
      id: 'act-2',
      title: 'Expand timeout alert threshold',
      is_overdue: false,
      due_timing: 'on_track',
      linked_evidence: [],
    });
    const inProgressItem = makeActionItem({
      status: 'in_progress',
      allowed_transitions: ['blocked', 'completed', 'cancelled'],
    });
    const completedItem = makeActionItem({
      status: 'completed',
      completed_at: '2026-12-22T08:00:00Z',
      completed_by_email: 'owner@acme.test',
      completion_summary: 'Deployed circuit breaker in prod.',
      verification_status: 'pending',
      is_overdue: false,
      due_timing: 'completed_late',
      allowed_transitions: [],
      can_verify: true,
    });
    const verifiedItem = makeActionItem({
      ...completedItem,
      verification_status: 'verified',
      verified_at: '2026-12-22T08:10:00Z',
      verified_by_email: 'reviewer@acme.test',
      verification_notes: 'Confirmed zero timeouts over 2h.',
      can_verify: false,
    });

    const onUpdated = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.endsWith('/incidents/inc-101/action-items/') && method === 'GET') {
        return makeJsonResponse({ results: [initialItem], count: 1 });
      }
      if (url.endsWith('/incidents/inc-101/evidence/items/') && method === 'GET') {
        return makeJsonResponse({
          results: [
            {
              id: 'ev-1',
              incident: 'inc-101',
              source_type: 'log_event',
              source_identifier: 'log-abc',
              source_label: 'Gateway timeout log',
              confidence_class: 'explicit_confirmed',
              is_confirmed: true,
              source_status: 'available',
              source_service_id: 'svc-pay',
              source_service_name: 'Payments API',
              source_environment_id: 'env-prod',
              source_environment_name: 'Production',
              evidence_note: 'Timeout stack trace',
              snapshot_summary: {},
              attached_by_email: 'owner@acme.test',
              created_at: '2026-12-22T07:00:00Z',
              redacted: false,
            },
          ],
        });
      }
      if (url.endsWith('/incidents/inc-101/action-items/') && method === 'POST') {
        return makeJsonResponse({ action_item: createdItem, created: true }, 201);
      }
      if (url.endsWith('/action-items/act-1/status/') && method === 'POST') {
        return makeJsonResponse({ action_item: inProgressItem });
      }
      if (url.endsWith('/action-items/act-1/complete/') && method === 'POST') {
        return makeJsonResponse({ action_item: completedItem });
      }
      if (url.endsWith('/action-items/act-1/verify/') && method === 'POST') {
        return makeJsonResponse({ action_item: verifiedItem });
      }
      return makeJsonResponse({});
    });

    renderWithProviders(
      <LiveIncidentActionItemsTab
        orgSlug="acme"
        incident={BASE_INCIDENT}
        members={MEMBERS}
        canEdit={true}
        canVerify={true}
        currentUserEmail="reviewer@acme.test"
        onUpdated={onUpdated}
      />
    );

    expect(await screen.findByText('Add circuit breaker to gateway client')).toBeTruthy();
    expect(screen.getByText('Overdue')).toBeTruthy();
    expect(screen.getByText('Gateway timeout log')).toBeTruthy();

    // Create new item
    fireEvent.click(screen.getByRole('button', { name: /New Action Item/i }));
    fireEvent.change(screen.getByPlaceholderText(/Add retry backoff/i), {
      target: { value: 'Expand timeout alert threshold' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Create Action Item/i }));
    expect(await screen.findByText('Expand timeout alert threshold')).toBeTruthy();

    // Transition act-1 -> in_progress -> complete -> independent verify
    const startButtons = screen.getAllByRole('button', { name: /Start/i });
    fireEvent.click(startButtons[1]); // act-1 is second card after creating act-2
    await waitFor(() => expect(screen.getByRole('button', { name: /^Complete$/i })).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: /^Complete$/i }));
    const summaryInput = screen.getByLabelText(/Completion summary/i);
    fireEvent.change(summaryInput, { target: { value: 'Deployed circuit breaker in prod.' } });
    fireEvent.click(screen.getByRole('button', { name: /^Submit$/i }));
    expect(await screen.findByText('Deployed circuit breaker in prod.')).toBeTruthy();

    // Independent verifier clicks Verify
    fireEvent.click(await screen.findByRole('button', { name: /^Verify$/i }));
    fireEvent.change(screen.getByLabelText(/Verification notes/i), {
      target: { value: 'Confirmed zero timeouts over 2h.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Submit$/i }));
    expect(await screen.findByText('Confirmed zero timeouts over 2h.')).toBeTruthy();
    expect(onUpdated).toHaveBeenCalled();
  });

  it('enforces self-verification notice in UI and supports failed verification + reopen', async () => {
    const failedItem = makeActionItem({
      id: 'act-fail',
      status: 'completed',
      is_overdue: false,
      due_timing: 'completed_on_time',
      completed_at: '2026-12-22T07:30:00Z',
      completed_by_email: 'owner@acme.test',
      completion_summary: 'First attempt deployed.',
      verification_status: 'failed',
      verified_by_email: 'reviewer@acme.test',
      verification_notes: 'Error budget still burning.',
      allowed_transitions: [],
      can_verify: false,
    });
    const reopenedItem = makeActionItem({
      ...failedItem,
      status: 'in_progress',
      verification_status: 'reopened',
      reopen_reason: 'Need rollback retry policy.',
      allowed_transitions: ['blocked', 'completed', 'cancelled'],
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.endsWith('/incidents/inc-101/action-items/') && method === 'GET') {
        return makeJsonResponse({ results: [failedItem], count: 1 });
      }
      if (url.endsWith('/incidents/inc-101/evidence/items/')) {
        return makeJsonResponse({ results: [] });
      }
      if (url.endsWith('/action-items/act-fail/reopen/') && method === 'POST') {
        return makeJsonResponse({ action_item: reopenedItem });
      }
      return makeJsonResponse({});
    });

    renderWithProviders(
      <LiveIncidentActionItemsTab
        orgSlug="acme"
        incident={BASE_INCIDENT}
        members={MEMBERS}
        canEdit={true}
        canVerify={true}
        currentUserEmail="owner@acme.test"
      />
    );

    expect(await screen.findByText('Error budget still burning.')).toBeTruthy();
    expect(
      screen.getByText(/Independent verification required: completer cannot verify their own work/i)
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Verify$/i })).toBeNull();

    // Reopen flow
    fireEvent.click(screen.getByRole('button', { name: /Reopen/i }));
    fireEvent.change(screen.getByLabelText(/Reopen reason/i), {
      target: { value: 'Need rollback retry policy.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Submit$/i }));
    expect(await screen.findByText(/Need rollback retry policy\./i)).toBeTruthy();
  });

  it('shows API error banner with retry button on failure and supports Persian RTL', async () => {
    let attempts = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/incidents/inc-101/action-items/')) {
        attempts += 1;
        if (attempts === 1) {
          return makeJsonResponse({ detail: 'Server temporarily unavailable' }, 503);
        }
        return makeJsonResponse({ results: [], count: 0 });
      }
      return makeJsonResponse({ results: [] });
    });

    renderWithProviders(
      <LiveIncidentActionItemsTab
        orgSlug="acme"
        incident={BASE_INCIDENT}
        members={MEMBERS}
        canEdit={true}
      />,
      '/org/acme/incidents/inc-101?tab=action_items',
      'fa'
    );

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('Server temporarily unavailable');
    expect(screen.getByTestId('incident-action-items-tab').getAttribute('dir')).toBe('rtl');

    fireEvent.click(screen.getByRole('button', { name: /تلاش مجدد/i }));
    expect(await screen.findByText(/هنوز اقدام اصلاحی ساختاریافته‌ای/i)).toBeTruthy();
  });

  it('renders org dashboard summary, filters, pagination, and handles org switching without stale data', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/org-a/') || url.includes('/organizations/org-a/')) {
        if (url.includes('/action-items/summary/')) {
          return makeJsonResponse({
            summary: {
              total_active: 3,
              open: 1,
              in_progress: 1,
              blocked: 1,
              overdue: 1,
              completed: 2,
              cancelled: 0,
              awaiting_verification: 1,
              failed_verification: 0,
            },
          });
        }
        if (url.includes('/action-items/')) {
          return makeJsonResponse({
            results: [makeActionItem({ id: 'a-1', title: 'Org A Remediation' })],
            count: 20,
            limit: 15,
            offset: url.includes('offset=15') ? 15 : 0,
            has_more: !url.includes('offset=15'),
          });
        }
        return makeJsonResponse({ results: [] });
      }
      if (url.includes('/organizations/org-b/')) {
        if (url.includes('/action-items/summary/')) {
          return makeJsonResponse({
            summary: {
              total_active: 1,
              open: 1,
              in_progress: 0,
              blocked: 0,
              overdue: 0,
              completed: 0,
              cancelled: 0,
              awaiting_verification: 0,
              failed_verification: 0,
            },
          });
        }
        if (url.includes('/action-items/')) {
          return makeJsonResponse({
            results: [makeActionItem({ id: 'b-1', title: 'Org B Remediation', is_overdue: false, due_timing: 'on_track' })],
            count: 1,
            limit: 15,
            offset: 0,
            has_more: false,
          });
        }
        return makeJsonResponse({ results: [] });
      }
      return makeJsonResponse({ results: [] });
    });

    const { rerender } = renderWithProviders(<LiveOrgActionItemsDashboard orgSlug="org-a" />);

    expect(await screen.findByText('Org A Remediation')).toBeTruthy();
    expect(screen.getByTestId('summary-total_active').textContent).toContain('3');
    expect(screen.getByTestId('summary-overdue').textContent).toContain('1');

    // Pagination Next
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => {
      expect(fetchSpy.mock.calls.some(([u]) => String(u).includes('offset=15'))).toBe(true);
    });

    // Org switch
    rerender(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter>
              <LiveOrgActionItemsDashboard orgSlug="org-b" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );
    expect(await screen.findByText('Org B Remediation')).toBeTruthy();
    expect(screen.queryByText('Org A Remediation')).toBeNull();
  });

  it('displays structured action items in Post-Incident Review alongside legacy tasks without duplication', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/postmortem/')) {
        return makeJsonResponse({
          review: {
            id: 'pir-101',
            organization: 'org-1',
            incident: 'inc-101',
            status: 'draft',
            summary: 'Payments timeout summary',
            root_cause: 'Missing circuit breaker',
            contributing_factors: [],
            customer_and_service_impact: '',
            detection_and_response_timeline: [],
            resolution_actions: '',
            lessons_learned: '',
            follow_up_tasks: [
              {
                id: 'leg-1',
                title: 'Legacy PIR task preserved',
                status: 'open',
                priority: 'P2',
              },
            ],
            affected_services: [],
            created_at: '2026-12-22T07:00:00Z',
            updated_at: '2026-12-22T07:00:00Z',
            published_at: null,
          },
          incident_facts: {
            incident_id: 'inc-101',
            incident_status: 'investigating',
            resolution_summary: '',
            detected_at: '2026-12-22T06:50:00Z',
            acknowledged_at: null,
            resolved_at: null,
            closed_at: null,
            suggested_timeline: [],
          },
          confirmed_evidence: [],
          action_items: [makeActionItem({ title: 'Structured L4 Action Item' })],
          investigation_url_path: '/org/acme/incidents/inc-101?tab=evidence',
        });
      }
      return makeJsonResponse({ results: [] });
    });

    renderWithProviders(
      <LiveIncidentPostmortemTab
        orgSlug="acme"
        incident={BASE_INCIDENT}
        services={[]}
        members={MEMBERS}
        canEdit={true}
      />
    );

    expect(await screen.findByTestId('pir-structured-action-items')).toBeTruthy();
    expect(screen.getByText('Structured L4 Action Item')).toBeTruthy();
    expect(screen.getByDisplayValue('Legacy PIR task preserved')).toBeTruthy();
  });
});
