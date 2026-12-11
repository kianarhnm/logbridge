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
import { LiveIncidentCollaborationTab } from '../components/collaboration/LiveIncidentCollaborationTab';
import { LiveExpertWorkspacePanel } from '../components/collaboration/LiveExpertWorkspacePanel';
import { STORAGE_KEYS } from '../services/storageService';
import type { IncidentDto } from '../services/incidentApiService';

const ORG_ID = '11111111-1111-1111-1111-111111111111';
const SERVICE_ID = '22222222-2222-2222-2222-222222222222';
const ENV_ID = '33333333-3333-3333-3333-333333333333';
const INCIDENT_ID = '44444444-4444-4444-4444-444444444444';
const COLLAB_ID = '55555555-5555-5555-5555-555555555555';
const EXP_UNVERIFIED_ID = '66666666-6666-6666-6666-666666666661';
const EXP_VERIFIED_ID = '66666666-6666-6666-6666-666666666662';

const SAMPLE_INCIDENT: IncidentDto = {
  id: INCIDENT_ID,
  organization: ORG_ID,
  service: SERVICE_ID,
  service_name: 'Order API',
  service_slug: 'order-api',
  environment: ENV_ID,
  environment_name: 'Staging',
  environment_slug: 'staging',
  monitoring_module: 'software',
  title: 'Checkout Pool Timeout',
  description: 'High latency and pool saturation on order-api',
  severity: 'critical',
  status: 'investigating',
  source_alert: null,
  source_rule: null,
  source_rule_name: 'Order Latency',
  correlation_key: 'rule:order-latency',
  occurrence_count: 4,
  linked_alert_count: 1,
  first_detected_at: '2026-12-01T10:00:00Z',
  last_alert_at: '2026-12-01T10:15:00Z',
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
  updated_at: '2026-12-01T10:15:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderWithProviders(ui: React.ReactElement) {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, 'acc-dual-owner');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 3 Intelligent Expert Matching & E2E Collaboration UI', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('displays explainable expert match scores, verified vs unverified warnings, honest empty state, and re-selection after rejection', async () => {
    let collabRecord: Record<string, unknown> = {
      id: COLLAB_ID,
      organization_id: ORG_ID,
      incident_id: INCIDENT_ID,
      incident_title: SAMPLE_INCIDENT.title,
      incident_status: 'investigating',
      incident_severity: 'critical',
      service_id: SERVICE_ID,
      service_name: 'Order API',
      service_slug: 'order-api',
      environment_id: ENV_ID,
      environment_name: 'Staging',
      environment_slug: 'staging',
      title: 'Diagnose SQL Pool Saturation',
      problem_description: 'Need OTel and PostgreSQL investigation',
      minimum_experience_years: 5,
      require_verified_skills: false,
      required_technologies: ['postgresql'],
      status: 'rejected',
      rejection_reason: 'Currently in another incident bridge',
      required_skills: [
        { id: 's1', name: 'OpenTelemetry', slug: 'opentelemetry', description: '' },
        { id: 's2', name: 'PostgreSQL', slug: 'postgresql', description: '' },
      ],
      selected_expert: {
        id: EXP_UNVERIFIED_ID,
        expert_handle: '@alex_unver',
        headline: 'Self-declared OTel Specialist',
        professional_summary: 'Self declared skills',
        availability_status: 'available',
        skills: [],
        is_collaboration_permitted: true,
      },
      requested_by_email: 'owner@northstar.dev',
      invited_at: '2026-12-01T10:15:00Z',
      invitation_expires_at: null,
      accepted_at: null,
      activated_at: null,
      rejected_at: '2026-12-01T10:20:00Z',
      cancelled_at: null,
      completed_at: null,
      resolution_status: 'none',
      proposed_resolution_summary: '',
      proposed_root_cause: '',
      proposed_remediation_steps: '',
      resolution_submitted_at: null,
      resolution_reviewed_at: null,
      resolution_review_comment: '',
      active_grant: null,
      active_evidence_share: null,
      created_at: '2026-12-01T10:10:00Z',
      updated_at: '2026-12-01T10:20:00Z',
    };

    const matchResponse = {
      incident_id: INCIDENT_ID,
      collaboration_request_id: COLLAB_ID,
      has_matches: true,
      total_candidates_evaluated: 2,
      auto_access_granted: false,
      no_match_reason: '',
      criteria_summary: {
        monitoring_module: 'software',
        affected_service: {
          id: SERVICE_ID,
          slug: 'order-api',
          name: 'Order API',
          service_type: 'application',
          criticality: 'tier_1_critical',
        },
        upstream_services: [
          {
            id: 'db-1',
            slug: 'orders-postgres',
            name: 'Orders PostgreSQL',
            service_type: 'database',
            dependency_type: 'hard',
          },
        ],
        downstream_services: [],
        rca_suspect_service: null,
        required_skills: ['opentelemetry', 'postgresql'],
        minimum_experience_years: 5,
        require_verified_skills: false,
        availability_filter: null,
      },
      results: [
        {
          expert: {
            id: EXP_VERIFIED_ID,
            expert_handle: '@priya_verified',
            headline: 'Principal PostgreSQL & OTel Reliability Expert',
            professional_summary: 'Verified database and software reliability lead.',
            availability_status: 'available',
            years_of_experience: 9,
            specialty_modules: ['software', 'database'],
            service_domains: ['order-api', 'orders-postgres'],
            skills: [
              { id: 's1', name: 'OpenTelemetry', slug: 'opentelemetry', description: '' },
              { id: 's2', name: 'PostgreSQL', slug: 'postgresql', description: '' },
            ],
            skill_qualifications: [
              {
                id: 'q1',
                skill_id: 's1',
                skill_name: 'OpenTelemetry',
                skill_slug: 'opentelemetry',
                is_verified: true,
                verified_at: '2026-11-01T00:00:00Z',
                verification_note: 'Verified',
                years_experience: 6,
                proficiency_level: 'principal',
              },
              {
                id: 'q2',
                skill_id: 's2',
                skill_name: 'PostgreSQL',
                skill_slug: 'postgresql',
                is_verified: true,
                verified_at: '2026-11-01T00:00:00Z',
                verification_note: 'Verified',
                years_experience: 9,
                proficiency_level: 'specialist',
              },
            ],
            verified_skill_count: 2,
            is_collaboration_permitted: true,
          },
          match_score: 96,
          recommendation_tier: 'strong_match',
          is_selectable: true,
          meets_org_requirements: true,
          score_breakdown: {
            skills: 35,
            category: 20,
            service_context: 20,
            experience: 11,
            availability: 10,
          },
          matched_verified_skills: ['opentelemetry', 'postgresql'],
          matched_unverified_skills: [],
          missing_skills: [],
          missing_or_unverified_qualifications: [],
          unmet_requirements: [],
          reasons: [
            'Verified skills match requirements: opentelemetry, postgresql.',
            'Covers connected dependency/RCA domain: orders-postgres.',
          ],
          warnings: [],
          completed_collaborations_count: 2,
        },
        {
          expert: {
            id: EXP_UNVERIFIED_ID,
            expert_handle: '@alex_unver',
            headline: 'Self-declared OTel Specialist',
            professional_summary: '',
            availability_status: 'busy',
            years_of_experience: 3,
            specialty_modules: ['software'],
            service_domains: [],
            skills: [{ id: 's1', name: 'OpenTelemetry', slug: 'opentelemetry', description: '' }],
            skill_qualifications: [
              {
                id: 'q3',
                skill_id: 's1',
                skill_name: 'OpenTelemetry',
                skill_slug: 'opentelemetry',
                is_verified: false,
                verified_at: null,
                verification_note: '',
                years_experience: 3,
                proficiency_level: 'proficient',
              },
            ],
            verified_skill_count: 0,
            is_collaboration_permitted: true,
          },
          match_score: 41,
          recommendation_tier: 'partial_match',
          is_selectable: true,
          meets_org_requirements: false,
          score_breakdown: {
            skills: 10,
            category: 20,
            service_context: 0,
            experience: 7,
            availability: 4,
          },
          matched_verified_skills: [],
          matched_unverified_skills: ['opentelemetry'],
          missing_skills: ['postgresql'],
          missing_or_unverified_qualifications: [
            {
              skill_slug: 'opentelemetry',
              status: 'unverified',
              detail: "Skill 'opentelemetry' is self-declared and awaiting platform verification.",
            },
            {
              skill_slug: 'postgresql',
              status: 'missing',
              detail: "Required skill/technology 'postgresql' is not present on this expert profile.",
            },
          ],
          unmet_requirements: ['Missing required skills/technologies: postgresql.'],
          reasons: ["Specializes in 'software' incidents."],
          warnings: ['Below requested 5y minimum experience (3y).'],
          completed_collaborations_count: 0,
        },
      ],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/match-experts/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { required_skill_slugs?: string[] };
        if (body.required_skill_slugs?.includes('nonexistent-tech')) {
          return jsonResponse({
            incident_id: INCIDENT_ID,
            collaboration_request_id: COLLAB_ID,
            has_matches: false,
            total_candidates_evaluated: 2,
            auto_access_granted: false,
            no_match_reason:
              "No eligible available experts matched required skills/technologies (nonexistent-tech), incident category 'software'.",
            criteria_summary: {
              ...matchResponse.criteria_summary,
              required_skills: ['nonexistent-tech'],
            },
            results: [],
          });
        }
        return jsonResponse(matchResponse);
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/invite/`) && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}')) as { selected_expert_id: string };
        expect(body.selected_expert_id).toBe(EXP_VERIFIED_ID);
        collabRecord = {
          ...collabRecord,
          status: 'requested',
          rejection_reason: '',
          selected_expert: matchResponse.results[0].expert,
        };
        return jsonResponse({ collaboration: collabRecord });
      }

      if (url.includes(`/collaborations/${COLLAB_ID}/`) && method === 'GET') {
        return jsonResponse({ collaboration: collabRecord });
      }
      if (url.includes('/collaborations/') && method === 'GET') {
        return jsonResponse({ results: [collabRecord] });
      }
      if (url.includes('/evidence-shares/')) return jsonResponse({ results: [] });
      if (url.includes('/messages/')) return jsonResponse({ results: [] });
      if (url.includes('/proposals/')) return jsonResponse({ results: [] });
      if (url.includes('/knowledge-articles/')) return jsonResponse({ results: [] });
      return jsonResponse({ results: [] });
    });

    renderWithProviders(
      <LiveIncidentCollaborationTab orgSlug="northstar" incident={SAMPLE_INCIDENT} />
    );

    // 1. Shows rejection banner + explainable matching cards with verified & unverified distinctions
    await waitFor(() => {
      expect(screen.getByText(/Previous invitation was rejected/i)).toBeTruthy();
      expect(screen.getByText(/@priya_verified/i)).toBeTruthy();
      expect(screen.getByText(/SCORE 96\/100/i)).toBeTruthy();
      expect(screen.getByText(/Covers connected dependency\/RCA domain: orders-postgres/i)).toBeTruthy();
      expect(screen.getByText(/\[UNVERIFIED\] Skill 'opentelemetry' is self-declared/i)).toBeTruthy();
      expect(screen.getByText(/\[MISSING\] Required skill\/technology 'postgresql'/i)).toBeTruthy();
    });

    // 2. Re-select & invite verified replacement expert
    const inviteButtons = screen.getAllByRole('button', { name: /Invite Expert/i });
    fireEvent.click(inviteButtons[0]);
    await waitFor(() => {
      expect(screen.getByText(/STATE: REQUESTED/i)).toBeTruthy();
    });

    // 3. Search nonexistent skill -> honest No Matching Experts Found state
    fireEvent.change(screen.getByLabelText(/Filter experts by skill slug/i), {
      target: { value: 'nonexistent-tech' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Match$/i }));
    await waitFor(() => {
      expect(screen.getByText(/No Matching Experts Found/i)).toBeTruthy();
      expect(screen.getByText(/No eligible available experts matched required skills/i)).toBeTruthy();
    });
  });

  it('shows self-declared vs verified skill badges and blocks access cleanly on 403 revoked grant in Expert Workspace', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();

      if (url.includes('/api/v1/expert/profile/')) {
        return jsonResponse({
          expert_profile: {
            id: EXP_VERIFIED_ID,
            email: 'expert@logbridge.dev',
            headline: 'PostgreSQL Specialist',
            professional_summary: 'DB SRE',
            availability_status: 'available',
            years_of_experience: 7,
            specialty_modules: ['software', 'database'],
            service_domains: ['orders-postgres'],
            skills: [
              { id: 's1', name: 'PostgreSQL', slug: 'postgresql', description: '' },
              { id: 's2', name: 'Redis', slug: 'redis', description: '' },
            ],
            skill_qualifications: [
              {
                id: 'q1',
                skill_id: 's1',
                skill_name: 'PostgreSQL',
                skill_slug: 'postgresql',
                is_verified: true,
                verified_at: '2026-12-01T00:00:00Z',
                verification_note: 'Verified',
                years_experience: 7,
                proficiency_level: 'specialist',
              },
              {
                id: 'q2',
                skill_id: 's2',
                skill_name: 'Redis',
                skill_slug: 'redis',
                is_verified: false,
                verified_at: null,
                verification_note: '',
                years_experience: 2,
                proficiency_level: 'proficient',
              },
            ],
            is_active: true,
            is_collaboration_permitted: true,
            is_eligible_for_collaboration: true,
            created_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
          },
        });
      }
      if (url.includes('/api/v1/expert/invitations/')) return jsonResponse({ results: [] });
      if (url.includes('/api/v1/expert/opportunities/')) return jsonResponse({ results: [] });
      if (url.includes('/api/v1/expert/proposals/')) return jsonResponse({ results: [] });
      if (url.includes('/api/v1/knowledge/public/')) return jsonResponse({ results: [] });
      if (url.endsWith('/api/v1/expert/collaborations/')) {
        return jsonResponse({
          results: [
            {
              id: COLLAB_ID,
              organization_name: 'Northstar Commerce',
              incident_id: INCIDENT_ID,
              incident_title: 'Checkout Pool Timeout',
              incident_severity: 'critical',
              incident_status: 'investigating',
              service_name: 'Order API',
              environment_name: 'Staging',
              environment_type: 'staging',
              title: 'Revoked Collaboration Check',
              problem_description: 'Check 403 block',
              status: 'completed',
              required_skills: [],
              invited_at: null,
              invitation_expires_at: null,
              accepted_at: null,
              activated_at: null,
              completed_at: null,
              resolution_status: 'approved',
              proposed_resolution_summary: '',
              proposed_root_cause: '',
              proposed_remediation_steps: '',
              resolution_submitted_at: null,
              resolution_reviewed_at: null,
              resolution_review_comment: '',
              grant: {
                id: 'g1',
                status: 'revoked',
                starts_at: '2026-12-01T10:00:00Z',
                expires_at: '2026-12-02T10:00:00Z',
                revoked_at: '2026-12-01T11:00:00Z',
                approved_scope: {},
              },
              active_evidence_summary: null,
              created_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      if (url.includes(`/api/v1/expert/collaborations/${COLLAB_ID}`)) {
        return jsonResponse({ detail: 'Collaboration access grant has been revoked.' }, 403);
      }
      return jsonResponse({ results: [] });
    });

    renderWithProviders(<LiveExpertWorkspacePanel defaultFocus="profile" />);

    await waitFor(() => {
      expect(screen.getByText(/postgresql · VERIFIED/i)).toBeTruthy();
      expect(screen.getByText(/redis · UNVERIFIED \(self-declared\)/i)).toBeTruthy();
      expect(screen.getByText(/Collaboration access grant revoked or expired \(403\)/i)).toBeTruthy();
    });
  });
});
