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
import { LiveReliabilityDashboard } from '../components/reliability/LiveReliabilityDashboard';
import { LiveIncidentRecurrenceTab } from '../components/incidents/LiveIncidentRecurrenceTab';
import type { IncidentDto } from '../services/incidentApiService';
import type {
  ActionEffectivenessPageDto,
  IncidentRecurrenceDetailDto,
  OrgReliabilityOverviewDto,
  ReliabilityReviewDto,
} from '../services/reliabilityApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const BASE_INCIDENT: IncidentDto = {
  id: '22222222-2222-2222-2222-222222222222',
  organization: 'org-1',
  service: 'svc-pay',
  service_name: 'Payments API',
  service_slug: 'payments-api',
  environment: 'env-prod',
  environment_name: 'Production',
  environment_slug: 'production',
  monitoring_module: 'software',
  title: 'Payments DB Pool Timeout',
  description: 'Timeout spikes on checkout.',
  severity: 'error',
  priority: 'P1',
  status: 'investigating',
  source_alert: null,
  source_rule: null,
  source_rule_name: null,
  correlation_key: 'k-pay-1',
  occurrence_count: 2,
  linked_alert_count: 1,
  affected_services: [],
  post_incident_review: null,
  first_detected_at: '2026-12-20T06:50:00Z',
  last_alert_at: '2026-12-20T07:00:00Z',
  created_by: 'u-1',
  created_by_membership: 'm-1',
  assigned_to: null,
  assigned_to_email: null,
  assigned_membership: null,
  acknowledged_at: null,
  acknowledged_by: null,
  acknowledged_by_membership: null,
  investigating_started_at: '2026-12-20T06:55:00Z',
  investigating_started_by: null,
  investigating_started_by_membership: null,
  resolved_at: null,
  resolved_by: null,
  resolved_by_membership: null,
  resolution_summary: '',
  closed_at: null,
  closed_by: null,
  closed_by_membership: null,
  created_at: '2026-12-20T06:50:00Z',
  updated_at: '2026-12-20T07:00:00Z',
};

const EMPTY_OVERVIEW: OrgReliabilityOverviewDto = {
  window_days: 30,
  observation_window_days: 30,
  window_start: '2026-11-22T00:00:00Z',
  window_end: '2026-12-22T00:00:00Z',
  sample_size: 0,
  truncated: false,
  max_analyzed_incidents: 200,
  is_statistically_reliable: false,
  reliability_warning: 'Limited sample size (0 incidents) or short window (30 days); interpret percentages cautiously.',
  metrics: {
    total_incidents: 0,
    confirmed_recurring_count: 0,
    potential_recurring_count: 0,
    recurrence_rate_pct: null,
    potential_recurrence_rate_pct: null,
    avg_time_between_recurrences_seconds: null,
    median_time_between_recurrences_seconds: null,
    completed_actions_count: 0,
    verified_actions_count: 0,
    actions_followed_by_recurrence: 0,
    verified_actions_no_observed_recurrence: 0,
  },
  action_effectiveness_summary: {
    recurrence_after_verification: 0,
    recurrence_after_completion: 0,
    no_observed_recurrence_after_verification: 0,
    insufficient_observation_period: 0,
    effectiveness_unknown: 0,
  },
  most_frequently_affected_services: [],
  repeated_categories: [],
  slo_context: { available: false, summary: null, note: 'Unavailable' },
  metric_definitions: {},
};

const POPULATED_OVERVIEW: OrgReliabilityOverviewDto = {
  ...EMPTY_OVERVIEW,
  sample_size: 12,
  is_statistically_reliable: true,
  reliability_warning: null,
  metrics: {
    total_incidents: 12,
    confirmed_recurring_count: 3,
    potential_recurring_count: 2,
    recurrence_rate_pct: 25.0,
    potential_recurrence_rate_pct: 16.7,
    avg_time_between_recurrences_seconds: 86400,
    median_time_between_recurrences_seconds: 43200,
    completed_actions_count: 4,
    verified_actions_count: 3,
    actions_followed_by_recurrence: 1,
    verified_actions_no_observed_recurrence: 2,
  },
  most_frequently_affected_services: [
    {
      service_id: 'svc-pay',
      service_name: 'Payments API',
      incident_count: 7,
      confirmed_recurring_count: 2,
      potential_recurring_count: 1,
      first_occurrence_at: '2026-11-25T00:00:00Z',
      latest_occurrence_at: '2026-12-20T00:00:00Z',
    },
  ],
  repeated_categories: [
    {
      monitoring_module: 'software',
      severity: 'error',
      incident_count: 8,
      recurring_or_candidate_count: 4,
    },
  ],
};

const EFF_PAGE: ActionEffectivenessPageDto = {
  results: [
    {
      action_item_id: 'act-1',
      title: 'Tune PgBouncer pool size',
      status: 'completed',
      priority: 'high',
      category: 'infrastructure',
      verification_status: 'verified',
      assignee_email: 'owner@acme.test',
      incident_id: BASE_INCIDENT.id,
      incident_title: BASE_INCIDENT.title,
      service_id: 'svc-pay',
      service_name: 'Payments API',
      completed_at: '2026-11-28T10:00:00Z',
      verified_at: '2026-11-29T10:00:00Z',
      observation_window_days: 30,
      observation_end_at: '2026-12-29T10:00:00Z',
      observation_elapsed: false,
      effectiveness_status: 'recurrence_after_verification',
      is_human_confirmed_conclusion: false,
      confidence_quality: 'medium',
      subsequent_related_incidents: [
        {
          incident_id: '33333333-3333-3333-3333-333333333333',
          title: 'Subsequent Pool Timeout',
          service_name: 'Payments API',
          severity: 'error',
          status: 'open',
          first_detected_at: '2026-12-10T10:00:00Z',
          classification: 'confirmed_relationship',
          is_human_confirmed: true,
          seconds_after_anchor: 950400,
        },
      ],
      supporting_evidence: ['Observed 1 subsequent related incident(s) after independent verification.'],
      limitations: ['Chronological recurrence is an observation, not automatic proof that the action failed or succeeded.'],
    },
  ],
  count: 1,
  limit: 10,
  offset: 0,
  has_more: false,
  window_days: 30,
  observation_window_days: 30,
  truncated: false,
};

const REVIEW_DATA: ReliabilityReviewDto = {
  generated_at: '2026-12-22T08:00:00Z',
  is_system_assessment: true,
  overview: POPULATED_OVERVIEW,
  review_sections: {
    recurring_incidents: [
      {
        incident_id: BASE_INCIDENT.id,
        title: BASE_INCIDENT.title,
        service_name: 'Payments API',
        severity: 'error',
        first_detected_at: BASE_INCIDENT.first_detected_at,
        classification: 'potential_match',
        is_human_confirmed: false,
        reasons: ['Both incidents affected the same primary service.'],
        missing_information: ['rca_assessment_missing'],
        recurrence_url: `/org/acme/incidents/${BASE_INCIDENT.id}?tab=recurrence`,
        investigation_url: `/org/acme/incidents/${BASE_INCIDENT.id}?tab=evidence`,
        action_items_url: `/org/acme/incidents/${BASE_INCIDENT.id}?tab=action_items`,
      },
    ],
    repeated_services: POPULATED_OVERVIEW.most_frequently_affected_services,
    sufficient_evidence_patterns: [],
    completed_actions: EFF_PAGE.results,
    verified_actions: EFF_PAGE.results,
    recurred_after_action: EFF_PAGE.results,
    needs_investigation: [],
  },
  disclaimer: 'System-generated observations are distinguished from operator-confirmed relationships.',
};

const RECURRENCE_DETAIL: IncidentRecurrenceDetailDto = {
  incident_id: BASE_INCIDENT.id,
  incident_title: BASE_INCIDENT.title,
  service_id: 'svc-pay',
  service_name: 'Payments API',
  environment_id: 'env-prod',
  observation_window_days: 30,
  summary: {
    total_occurrences_including_focal: 3,
    confirmed_related_count: 1,
    potential_match_count: 1,
    first_occurrence_at: '2026-12-01T00:00:00Z',
    latest_occurrence_at: '2026-12-20T06:50:00Z',
    avg_time_between_seconds: 86400,
    median_time_between_seconds: 86400,
  },
  prior_incidents: [
    {
      incident_id: '11111111-1111-1111-1111-111111111111',
      title: 'Earlier Confirmed Pool Incident',
      status: 'resolved',
      severity: 'error',
      priority: 'P1',
      service_id: 'svc-pay',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_name: 'Production',
      first_detected_at: '2026-12-01T00:00:00Z',
      investigation_url: '/org/acme/incidents/11111111-1111-1111-1111-111111111111?tab=evidence',
      action_items_url: '/org/acme/incidents/11111111-1111-1111-1111-111111111111?tab=action_items',
      classification: 'confirmed_relationship',
      is_human_confirmed: true,
      confidence_quality: 'high',
      reasons: ['Operator decision: Verified shared trace.'],
      supporting_signals: ['same_service', 'shared_correlation_key'],
      missing_information: [],
      shared_evidence_count: 1,
      shared_trace_or_request_count: 1,
      time_delta_seconds: 1666200,
      decided_by_email: 'owner@acme.test',
      decided_at: '2026-12-20T08:00:00Z',
      operator_rationale: 'Verified shared trace.',
    },
    {
      incident_id: '44444444-4444-4444-4444-444444444444',
      title: 'Candidate Match Without Confirmation',
      status: 'resolved',
      severity: 'error',
      priority: 'P2',
      service_id: 'svc-pay',
      service_name: 'Payments API',
      environment_id: 'env-prod',
      environment_name: 'Production',
      first_detected_at: '2026-12-10T00:00:00Z',
      investigation_url: '/org/acme/incidents/44444444-4444-4444-4444-444444444444?tab=evidence',
      action_items_url: '/org/acme/incidents/44444444-4444-4444-4444-444444444444?tab=action_items',
      classification: 'potential_match',
      is_human_confirmed: false,
      confidence_quality: 'medium',
      reasons: ['Both incidents affected the same primary service.'],
      supporting_signals: ['same_service', 'same_environment'],
      missing_information: ['rca_assessment_missing'],
      shared_evidence_count: 0,
      shared_trace_or_request_count: 0,
      time_delta_seconds: 888600,
      decided_by_email: null,
      decided_at: null,
      operator_rationale: '',
    },
  ],
  subsequent_incidents: [],
  action_effectiveness: EFF_PAGE.results,
  can_decide: true,
};

function renderWithProviders(ui: React.ReactElement, initialPath = '/org/acme/reliability', lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <Routes>
              <Route path="/org/:orgSlug/reliability" element={ui} />
              <Route path="/org/:orgSlug/incidents/:incidentId" element={ui} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('L5 Reliability Intelligence & Recurrence', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('renders empty reliability dashboard with warning banner and dash for zero-denominator rates', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/reliability/overview/')) return makeJsonResponse(EMPTY_OVERVIEW);
      if (url.includes('/reliability/action-effectiveness/')) {
        return makeJsonResponse({ ...EFF_PAGE, results: [], count: 0 });
      }
      return makeJsonResponse({});
    });

    renderWithProviders(<LiveReliabilityDashboard orgSlug="acme" />);

    expect(await screen.findByTestId('reliability-warning-banner')).toBeTruthy();
    expect(screen.getAllByText(/—/).length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/NaN%/)).toBeNull();
  });

  it('renders metrics, filters, and switches to 7-question Reliability Review tab', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/services/')) {
        return makeJsonResponse({ results: [{ id: 'svc-pay', name: 'Payments API', slug: 'payments-api' }] });
      }
      if (url.includes('/reliability/overview/')) return makeJsonResponse(POPULATED_OVERVIEW);
      if (url.includes('/reliability/action-effectiveness/')) return makeJsonResponse(EFF_PAGE);
      if (url.includes('/reliability/review/')) return makeJsonResponse(REVIEW_DATA);
      return makeJsonResponse({});
    });

    renderWithProviders(<LiveReliabilityDashboard orgSlug="acme" />);

    expect(await screen.findByText(/25\.0%/)).toBeTruthy();
    expect(screen.getByText(/16\.7%/)).toBeTruthy();
    expect(screen.getByText('Tune PgBouncer pool size')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Reliability Review/i }));

    expect(await screen.findByText(/1\. Which incidents are recurring/i)).toBeTruthy();
    expect(screen.getByText(/7\. Which areas still require human investigation/i)).toBeTruthy();
    expect(screen.getByText(/System-Generated Evidence Assessment/i)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalled();
  });

  it('renders API error state with working retry button', async () => {
    let calls = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      calls += 1;
      if (calls <= 2) return makeJsonResponse({ detail: 'Backend unavailable' }, 500);
      if (url.includes('/reliability/overview/')) return makeJsonResponse(POPULATED_OVERVIEW);
      return makeJsonResponse(EFF_PAGE);
    });

    renderWithProviders(<LiveReliabilityDashboard orgSlug="acme" />);

    expect(await screen.findByRole('alert')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/25\.0%/)).toBeTruthy();
  });

  it('distinguishes confirmed vs candidate matches and submits inline operator decision', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes('/recurrence/decisions/') && init?.method === 'POST') {
        return makeJsonResponse({
          decision: {
            id: 'dec-1',
            incident_id: BASE_INCIDENT.id,
            related_incident_id: '44444444-4444-4444-4444-444444444444',
            classification: 'confirmed_relationship',
            origin: 'operator_confirmed',
            rationale: 'Shared alert rule verified',
            decided_by_email: 'owner@acme.test',
            decided_at: '2026-12-22T08:10:00Z',
            created: true,
          },
        });
      }
      if (url.includes('/recurrence/')) return makeJsonResponse(RECURRENCE_DETAIL);
      return makeJsonResponse({});
    });

    renderWithProviders(
      <LiveIncidentRecurrenceTab orgSlug="acme" incident={BASE_INCIDENT} />,
      `/org/acme/incidents/${BASE_INCIDENT.id}`
    );

    expect(await screen.findByText('Earlier Confirmed Pool Incident')).toBeTruthy();
    expect(screen.getByText('Candidate Match Without Confirmation')).toBeTruthy();
    expect(screen.getByText('rca_assessment_missing')).toBeTruthy();

    const candidateCard = screen.getByTestId('recurrence-match-44444444-4444-4444-4444-444444444444');
    const reviewBtn = candidateCard.querySelector('button');
    expect(reviewBtn).toBeTruthy();
    fireEvent.click(reviewBtn!);

    const form = await screen.findByTestId('recurrence-decision-form-44444444-4444-4444-4444-444444444444');
    const inputEl = form.querySelector('input')!;
    fireEvent.change(inputEl, { target: { value: 'Shared alert rule verified' } });
    fireEvent.submit(form);

    await waitFor(() => {
      const postCall = fetchMock.mock.calls.find(
        ([u, init]) => String(u).includes('/recurrence/decisions/') && init?.method === 'POST'
      );
      expect(postCall).toBeTruthy();
    });
  });

  it('supports Persian RTL layout with dir="ltr" preserved on UUIDs and timestamps', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/recurrence/')) return makeJsonResponse(RECURRENCE_DETAIL);
      return makeJsonResponse({});
    });

    const { container } = renderWithProviders(
      <LiveIncidentRecurrenceTab orgSlug="acme" incident={BASE_INCIDENT} />,
      `/org/acme/incidents/${BASE_INCIDENT.id}`,
      'fa'
    );

    expect(await screen.findByText('تحلیل تکرار رخداد و اثربخشی اقدامات')).toBeTruthy();
    expect(container.querySelector('[dir="rtl"]')).toBeTruthy();
    expect(container.querySelector('[dir="ltr"]')).toBeTruthy();
  });

  it('ignores stale responses when switching organizations quickly', async () => {
    let resolveOrgA!: (v: Response) => void;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/org-a/reliability/overview/') || url.includes('/organizations/org-a/reliability/overview/')) {
        return new Promise<Response>((resolve) => {
          resolveOrgA = resolve;
        });
      }
      if (url.includes('/organizations/org-b/reliability/overview/')) {
        return makeJsonResponse({
          ...POPULATED_OVERVIEW,
          metrics: { ...POPULATED_OVERVIEW.metrics, total_incidents: 99 },
        });
      }
      return makeJsonResponse({ ...EFF_PAGE, results: [], count: 0 });
    });

    const { rerender } = render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/org-a/reliability']}>
              <LiveReliabilityDashboard orgSlug="org-a" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    rerender(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/org-b/reliability']}>
              <LiveReliabilityDashboard orgSlug="org-b" />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    expect(await screen.findByText('99')).toBeTruthy();

    // Resolve stale org-a response late — must NOT overwrite org-b's 99
    resolveOrgA(
      makeJsonResponse({
        ...POPULATED_OVERVIEW,
        metrics: { ...POPULATED_OVERVIEW.metrics, total_incidents: 12 },
      })
    );
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByText('99')).toBeTruthy();
    expect(screen.queryByText('12')).toBeNull();
  });
});
