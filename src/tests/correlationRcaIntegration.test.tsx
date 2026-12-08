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
import type {
  IncidentCorrelationResponseDto,
  OrganizationCorrelationOverviewDto,
} from '../services/incidentApiService';

const ORG_ID = '11111111-1111-1111-1111-111111111111';
const FE_SVC_ID = '22222222-2222-2222-2222-222222222222';
const PG_SVC_ID = '22222222-2222-2222-2222-222222222299';
const ENV_ID = '33333333-3333-3333-3333-333333333333';
const INCIDENT_ID = '44444444-4444-4444-4444-444444444444';
const DUP_INCIDENT_ID = '55555555-5555-5555-5555-555555555555';
const MEMBER_ID = '66666666-6666-6666-6666-666666666666';
const CORR_LINK_ID = '77777777-7777-7777-7777-777777777777';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderRoute(route: string, lang: 'en' | 'fa' = 'en') {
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

function buildCorrelationPayload(
  overrides: Partial<IncidentCorrelationResponseDto> = {}
): IncidentCorrelationResponseDto {
  return {
    incident_id: INCIDENT_ID,
    assessment: {
      id: 'aaaa1111-1111-1111-1111-111111111111',
      assessment_version: 2,
      trigger_reason: 'alert_correlated',
      window_minutes: 30,
      top_candidate_service_id: PG_SVC_ID,
      top_candidate_service_name: 'Postgres DB',
      top_confidence_score: 0.89,
      top_confidence_level: 'high',
      is_latest: true,
      evaluated_by_email: null,
      evaluated_at: '2026-12-01T10:05:00Z',
    },
    window_minutes: 30,
    window_start: '2026-12-01T09:30:00Z',
    window_end: '2026-12-01T10:30:00Z',
    focal_service: {
      service_id: FE_SVC_ID,
      service_name: 'Web Frontend',
      service_slug: 'web-frontend',
      observed_health_status: 'critical',
    },
    observed_facts: [
      {
        fact_type: 'alert',
        service_id: PG_SVC_ID,
        service_name: 'Postgres DB',
        environment_id: ENV_ID,
        timestamp: '2026-12-01T09:58:00Z',
        summary: 'CRITICAL alert on Postgres DB: Lock wait timeout > 3000ms',
      },
    ],
    inferred_relationships: [
      {
        relationship_type: 'upstream_dependency_path',
        from_service: 'Web Frontend',
        to_service: 'Postgres DB',
        hop_distance: 2,
        dependency_type: 'hard',
        protocol: 'postgres',
        path: [
          { service_id: FE_SVC_ID, service_name: 'Web Frontend', service_slug: 'web-frontend' },
          { service_id: PG_SVC_ID, service_name: 'Postgres DB', service_slug: 'postgres-db' },
        ],
      },
    ],
    candidates: [
      {
        service_id: PG_SVC_ID,
        service_name: 'Postgres DB',
        service_slug: 'postgres-db',
        service_type: 'database',
        criticality: 'tier_1_critical',
        observed_health_status: 'critical',
        score: 0.89,
        confidence_level: 'high',
        classification: 'potential_cause',
        operator_decision: null,
        operator_decision_by: null,
        operator_decision_at: null,
        operator_decision_reason: '',
        confidence_explanation:
          "Candidate 'Postgres DB' scored 89% (high). Inferred hypothesis — requires human verification.",
        supporting_evidence: [
          'Upstream 2-hop hard dependency with earlier critical alert (-120s offset).',
        ],
        contradicting_evidence: [],
        related_alert_ids: ['88888888-8888-8888-8888-888888888888'],
        related_incident_ids: [],
        affected_downstream_services: [
          {
            service_id: FE_SVC_ID,
            service_name: 'Web Frontend',
            service_slug: 'web-frontend',
            hop_distance: 2,
            impact_type: 'indirect',
            observed_health_status: 'healthy',
            has_window_fault: false,
          },
        ],
        topology_paths: [],
      },
    ],
    confirmed_root_cause: null,
    system_top_candidate_service_id: PG_SVC_ID,
    evidence_shift_detected: false,
    duplicate_incident_candidates: [
      {
        incident_id: DUP_INCIDENT_ID,
        title: 'Web Frontend 502 Checkout Error Retry',
        status: 'open',
        severity: 'error',
        service_id: FE_SVC_ID,
        service_name: 'Web Frontend',
        environment_id: ENV_ID,
        environment_slug: 'prod',
        score: 0.84,
        confidence_level: 'high',
        reasons: ['Active incident on identical service/environment with overlapping signature.'],
        operator_decision: null,
      },
    ],
    affected_slos: [
      {
        slo_id: 'bbbb2222-2222-2222-2222-222222222222',
        name: 'Checkout Availability SLO',
        service_id: FE_SVC_ID,
        service_name: 'Web Frontend',
        service_slug: 'web-frontend',
        environment_id: ENV_ID,
        environment_slug: 'prod',
        sli_type: 'availability',
        target_pct: 99.9,
        impact_type: 'direct',
        current_data_status: 'warning',
        current_sli_value: 99.85,
        remaining_budget_share_pct: 42.5,
        burn_rate: 2.1,
      },
    ],
    telemetry_gaps: ['No trace_id attached to secondary gateway logs.'],
    correlation_links: [
      {
        id: CORR_LINK_ID,
        link_category: 'topology_cascade',
        relationship_direction: 'upstream',
        correlation_rule_key: 'upstream_dependency_cascade',
        correlation_score: 0.88,
        confidence_level: 'high',
        evidence_classification: 'inferred_relationship',
        status: 'active',
        evidence_summary: {
          supporting_evidence: ['Incident service depends on Postgres DB (2-hop hard dependency).'],
        },
        detected_at: '2026-12-01T09:58:00Z',
        last_evaluated_at: '2026-12-01T10:05:00Z',
        evaluation_version: 2,
        related_alert: null,
        related_incident: {
          id: 'cccc3333-3333-3333-3333-333333333333',
          title: 'Postgres Lock Saturation',
          severity: 'critical',
          status: 'open',
          service_id: PG_SVC_ID,
          service_name: 'Postgres DB',
          service_slug: 'postgres-db',
          environment_id: ENV_ID,
          environment_slug: 'prod',
          first_detected_at: '2026-12-01T09:58:00Z',
        },
      },
    ],
    assessment_history: [
      {
        id: 'aaaa1111-1111-1111-1111-111111111111',
        assessment_version: 2,
        trigger_reason: 'alert_correlated',
        window_minutes: 30,
        top_candidate_service_id: PG_SVC_ID,
        top_candidate_service_name: 'Postgres DB',
        top_confidence_score: 0.89,
        top_confidence_level: 'high',
        is_latest: true,
        evaluated_by_email: null,
        evaluated_at: '2026-12-01T10:05:00Z',
      },
    ],
    operator_decisions: [],
    ...overrides,
  };
}

describe('Advanced Incident Correlation & Root Cause Analysis Frontend Integration', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('displays duplicate warning, ranked potential vs operator-confirmed RCA candidates, SLO error budget, and re-evaluation', async () => {
    let correlationState = buildCorrelationPayload();
    const calls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();
      calls.push(`${method} ${url}`);

      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization: { id: ORG_ID, slug: 'hypershop', name: 'HyperShop', status: 'active' },
          membership: {
            id: MEMBER_ID,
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
            'incident.update',
            'incident.investigate',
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
            service_id: FE_SVC_ID,
            service_name: 'Web Frontend',
            service_slug: 'web-frontend',
            service_type: 'application',
            criticality: 'tier_1_critical',
            lifecycle_status: 'active',
            owner_team_name: 'Core',
            environment: null,
            active_alerts_count: 1,
            active_incidents_count: 1,
            integrations: [],
            dependencies: { depends_on: [], depended_on_by: [] },
          },
        });
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/correlation/decisions/`) && method === 'POST') {
        const payload = JSON.parse(String(init?.body || '{}')) as {
          target_type: string;
          decision: string;
          reason?: string;
        };
        if (payload.target_type === 'root_cause_candidate' && payload.decision === 'confirmed') {
          const updatedCand = {
            ...correlationState.candidates[0],
            classification: 'confirmed_root_cause' as const,
            operator_decision: 'confirmed' as const,
            operator_decision_by: 'owner@hypershop.io',
            operator_decision_at: '2026-12-01T10:07:00Z',
            operator_decision_reason: payload.reason || '',
          };
          correlationState = buildCorrelationPayload({
            candidates: [updatedCand],
            confirmed_root_cause: updatedCand,
            operator_decisions: [
              {
                id: 'dec-1',
                target_type: 'root_cause_candidate',
                decision: 'confirmed',
                candidate_service_id: PG_SVC_ID,
                candidate_service_name: 'Postgres DB',
                correlation_link_id: null,
                related_incident_id: null,
                related_incident_title: null,
                reason: payload.reason || '',
                evidence_snapshot: {},
                decided_by_email: 'owner@hypershop.io',
                decided_at: '2026-12-01T10:07:00Z',
              },
            ],
          });
        }
        return jsonResponse(correlationState, 201);
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/correlation/reevaluate/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { window_minutes?: number };
        correlationState = buildCorrelationPayload({
          window_minutes: body.window_minutes ?? 60,
          assessment: {
            ...correlationState.assessment,
            assessment_version: 3,
            trigger_reason: 'manual_evaluation',
            window_minutes: body.window_minutes ?? 60,
          },
        });
        return jsonResponse(correlationState);
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/correlation/`) && method === 'GET') {
        return jsonResponse(correlationState);
      }

      if (url.includes(`/incidents/${INCIDENT_ID}/`) && method === 'GET') {
        return jsonResponse({
          incident: {
            id: INCIDENT_ID,
            organization: ORG_ID,
            service: FE_SVC_ID,
            service_name: 'Web Frontend',
            service_slug: 'web-frontend',
            environment: ENV_ID,
            environment_name: 'Production',
            environment_slug: 'prod',
            monitoring_module: 'SOFTWARE',
            title: 'Web Frontend 502 Checkout Errors',
            description: 'Spike in 502s',
            severity: 'critical',
            status: 'open',
            source_alert: null,
            source_rule: null,
            source_rule_name: null,
            correlation_key: 'rule:fe',
            occurrence_count: 2,
            linked_alert_count: 1,
            first_detected_at: '2026-12-01T10:00:00Z',
            last_alert_at: '2026-12-01T10:04:00Z',
            created_by: null,
            created_by_membership: MEMBER_ID,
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
          },
        });
      }

      return jsonResponse({ detail: `Unhandled ${url}` }, 404);
    });

    renderRoute(`/org/hypershop/incidents/${INCIDENT_ID}`, 'en');

    // Duplicate banner appears immediately above tabs and lets operator jump straight to Correlation & RCA
    await waitFor(() => {
      expect(screen.getByText(/1 possible duplicate incident/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Inspect in Correlation & RCA/i }));

    await waitFor(() => {
      expect(screen.getByText('POTENTIAL CAUSE (HYPOTHESIS)')).toBeTruthy();
      expect(screen.getByText(/Checkout Availability SLO/i)).toBeTruthy();
      expect(screen.getByText(/remaining_budget=42\.5%/i)).toBeTruthy();
      expect(screen.getByText(/Postgres Lock Saturation/i)).toBeTruthy();
    });

    // Confirm root cause via human decision
    fireEvent.change(screen.getByLabelText(/Decision Reason/i), {
      target: { value: 'Verified pg_stat_activity lock contention' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Root Cause' }));

    await waitFor(() => {
      expect(screen.getByText('CONFIRMED ROOT CAUSE')).toBeTruthy();
      expect(screen.getByText(/Confirmed Root Cause: Postgres DB/i)).toBeTruthy();
    });

    // Change correlation window and re-evaluate
    fireEvent.change(screen.getByLabelText('Correlation window minutes'), {
      target: { value: '60' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Re-evaluate Correlation' }));

    await waitFor(() => {
      expect(calls.some((c) => c.includes('/correlation/reevaluate/'))).toBe(true);
      expect(screen.getByText('v3')).toBeTruthy();
    });
  });

  it('renders organization correlation overview cluster summary on LiveIncidentsConsole and bilingual Persian mode', async () => {
    const overviewPayload: OrganizationCorrelationOverviewDto = {
      window_minutes: 30,
      summary: {
        total_incidents: 2,
        incidents_with_confirmed_root_cause: 1,
        duplicate_cluster_count: 1,
        cascade_cluster_count: 1,
        top_suspected_services: [
          {
            service_id: PG_SVC_ID,
            service_name: 'Postgres DB',
            service_slug: 'postgres-db',
            incident_count: 2,
            confirmed_count: 1,
          },
        ],
      },
      duplicate_clusters: [
        {
          primary_incident_id: INCIDENT_ID,
          primary_incident_title: 'Checkout Timeout Primary',
          duplicate_incident_id: DUP_INCIDENT_ID,
          duplicate_incident_title: 'Checkout Timeout Secondary',
          service_id: FE_SVC_ID,
          service_name: 'Web Frontend',
          score: 0.85,
          confidence_level: 'high',
          reasons: ['Matching signature on Web Frontend.'],
        },
      ],
      cascade_clusters: [
        {
          incident_id: INCIDENT_ID,
          incident_title: 'Checkout Timeout Primary',
          incident_service_id: FE_SVC_ID,
          incident_service_name: 'Web Frontend',
          suspected_root_cause_service_id: PG_SVC_ID,
          suspected_root_cause_service_name: 'Postgres DB',
          score: 0.91,
          confidence_level: 'high',
          classification: 'confirmed_root_cause',
        },
      ],
      incident_assessments: [],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/services/') && !url.includes('/environments/')) return jsonResponse({ results: [] });
      if (url.includes('/members/')) return jsonResponse({ results: [] });
      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization: { id: ORG_ID, slug: 'hypershop', name: 'HyperShop', status: 'active' },
          membership: {
            id: MEMBER_ID,
            user_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
            email: 'owner@hypershop.io',
            status: 'active',
            is_owner: true,
            joined_at: '2026-11-01T00:00:00Z',
            created_at: '2026-11-01T00:00:00Z',
          },
          is_owner: true,
          effective_permissions: ['incident.view'],
        });
      }
      if (url.includes('/incidents/correlation-overview/')) {
        return jsonResponse(overviewPayload);
      }
      if (url.includes('/incidents/')) {
        return jsonResponse({ count: 0, next: null, previous: null, results: [] });
      }
      return jsonResponse({ detail: 'Unhandled' }, 404);
    });

    renderRoute('/org/hypershop/incidents', 'fa');

    await waitFor(() => {
      expect(screen.getByText('خوشه‌های همبستگی و علت ریشه‌ای سازمان')).toBeTruthy();
      expect(screen.getAllByText('Checkout Timeout Primary').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Web Frontend ← Postgres DB/)).toBeTruthy();
    });
  });
});
