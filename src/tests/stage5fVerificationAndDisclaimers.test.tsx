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
import { IncidentOperationalIntelligencePanel } from '../components/incidents/IncidentOperationalIntelligencePanel';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderPanel() {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={['/org/acme-live/incidents/inc-5f-1']}>
            <Routes>
              <Route
                path="/org/:orgSlug/incidents/:incidentId"
                element={
                  <IncidentOperationalIntelligencePanel
                    orgSlug="acme-live"
                    incidentId="inc-5f-1"
                    isLiveMode={true}
                  />
                }
              />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Stage 5F — Persisted Verification Status & Non-Calibrated Disclaimers', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('distinguishes VERIFIED live, PENDING VERIFICATION live, and SIMULATED ONLY actions plus heuristic disclaimers', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/soc-workflow/')) {
          return makeJsonResponse({
            incident_id: 'inc-5f-1',
            workflow: {
              stages: [{ stage: 'verification', status: 'completed' }],
              ownership_status: {
                soc_tier: 'l3',
                assigned_team_name: 'Core SOC',
                has_responsible_owner: true,
                escalation_count: 1,
                acknowledged_escalation_count: 1,
                unresolved_escalation_count: 0,
                ownership_gaps: [],
              },
              linked_asset_count: 1,
              technical_case_count: 0,
              invariants: {
                soc_tier_grants_action_tier: false,
                tier_5_always_prohibited: true,
                simulated_is_executed: false,
              },
            },
            incident_risk: {
              incident_severity: 'CRITICAL',
              risk_level: 'HIGH',
              numeric_score: 15,
              max_score: 25,
              is_calibrated: false,
              calibration_status: 'UNVALIDATED_HEURISTIC',
              formula: 'documented formula',
              limitations: 'Uncalibrated advisory heuristic only.',
              missing_evidence: [],
              evidence_confidence: 'HIGH',
            },
            action_lifecycle: [
              {
                id: 'exec-live-verified',
                action_code: 'restrict_port',
                action_name: 'Restrict Ingress Port',
                action_tier: 3,
                action_tier_label: 'Human-Approved',
                raw_status: 'executed_live',
                lifecycle_state: 'VERIFIED',
                is_executed: true,
                is_simulated: false,
                note: 'Live execution independently verified.',
                verification: {
                  verified: true,
                  verified_by_email: 'verifier@acme.example',
                },
              },
              {
                id: 'exec-live-pending',
                action_code: 'isolate_host',
                action_name: 'Isolate Single Host',
                action_tier: 4,
                action_tier_label: 'L3-Only',
                raw_status: 'executed_live',
                lifecycle_state: 'EXECUTED',
                is_executed: true,
                is_simulated: false,
                note: 'Executed via approved live connector.',
                verification: null,
              },
              {
                id: 'exec-dry-run',
                action_code: 'block_ip',
                action_name: 'Block Source IP',
                action_tier: 3,
                action_tier_label: 'Human-Approved',
                raw_status: 'dry_run_completed',
                lifecycle_state: 'EXECUTION_PENDING',
                is_executed: false,
                is_simulated: true,
                note: 'Simulated dry-run completed only.',
                verification: { verified: true },
              },
            ],
            policy_traceability: [],
            gdpr_assessment: {
              is_privacy_relevant: false,
              internal_breach_record_art33_5: { recorded: false, status: 'not_applicable', note: 'n/a' },
              art_33_notification_assessment: {
                breach_assessment_status: 'not_applicable',
                applicable_regulatory_regime: '',
                awareness_at: null,
                statutory_deadline_at: null,
                supervisory_notice_status: 'not_required',
                clock_active: false,
              },
              art_34_communication_assessment: { status: 'not_required', note: 'n/a' },
              unverified_clauses_excluded: true,
              note: 'No AFTA clauses fabricated.',
            },
            closure_readiness: {
              ready_to_close: false,
              checks: [
                { key: 'resolution_recorded', label: 'Resolution recorded', passed: true, detail: 'ok' },
              ],
              blockers: [],
              note: 'RESOLVED does not imply compliance.',
            },
          });
        }
        if (url.endsWith('/operational-intelligence/')) {
          return makeJsonResponse({
            incident_id: 'inc-5f-1',
            incident_risk: {
              incident_severity: 'CRITICAL',
              risk_level: 'HIGH',
              numeric_score: 15,
              max_score: 25,
              is_calibrated: false,
              calibration_status: 'UNVALIDATED_HEURISTIC',
              formula: 'documented formula',
              limitations: 'Uncalibrated advisory heuristic only.',
              missing_evidence: [],
              evidence_confidence: 'HIGH',
            },
            prioritization: {
              current_priority: 'p1',
              recommended_priority: 'p1',
              priority_score: 82,
              risk_level: 'HIGH',
              evidence_confidence: 'MEDIUM',
              confidence_is_probability: false,
              confidence_note: 'Confidence reflects structured data completeness, not statistical probability.',
              contributing_factors: [],
              missing_information: [],
              recommended_next_steps: [],
              l3_review_recommended: false,
              can_authorize_actions: false,
              reasoning: 'Derived priority P1 (score 82/100).',
            },
            related_incidents: [],
            dependency_impact: {
              status: 'COMPUTED',
              knowledge_tag: 'FACT',
              target_service_id: 'svc-1',
              target_service_name: 'edge-gw',
              upstream_count: 1,
              downstream_count: 2,
              blast_radius_band: 'MEDIUM',
              cycle_detected: true,
              max_depth_reached: 2,
              missing_data_warning: null,
            },
            recurrence_summary: { count: 0, reopened_count: 0, items: [], note: 'n/a', knowledge_tag: 'CORRELATION' },
            change_correlation: { count: 0, items: [], note: 'n/a', knowledge_tag: 'HYPOTHESIS' },
            policy_exposure: { not_met_count: 0, insufficient_data_count: 0, knowledge_tag: 'FACT' },
            invariants: {
              can_authorize_actions: false,
              is_causation_asserted: false,
              simulated_is_executed: false,
              fabricates_dependencies: false,
            },
          });
        }
        return makeJsonResponse({}, 404);
      })
    );

    renderPanel();

    await waitFor(() => {
      expect(screen.getByText('Restrict Ingress Port')).toBeTruthy();
    });
    expect(screen.getByText('VERIFIED')).toBeTruthy();
    expect(screen.getByText('Verified by verifier@acme.example')).toBeTruthy();
    expect(screen.getByText('PENDING VERIFICATION')).toBeTruthy();
    expect(screen.getByText('SIMULATED ONLY')).toBeTruthy();
    expect(screen.getByText(/UNVALIDATED_HEURISTIC/)).toBeTruthy();
    expect(screen.getByText(/not statistical probability/i)).toBeTruthy();
    expect(screen.getByText(/Dependency cycle detected/)).toBeTruthy();

    // Verify Action button must appear ONLY for the live, unverified, non-simulated, non-Tier-5 action.
    const verifyButtons = screen.getAllByRole('button', { name: 'Verify Action' });
    expect(verifyButtons).toHaveLength(1);
  });

  it('submits authorized verification to POST /actions/<id>/verify/ and surfaces 403 SoD denials honestly', async () => {
    let verifyAttempts = 0;
    const verifiedBodies: Array<Record<string, unknown>> = [];

    const makeWorkflowBody = (liveVerified: boolean) => ({
      incident_id: 'inc-5f-1',
      workflow: {
        stages: [{ stage: 'verification', status: liveVerified ? 'completed' : 'in_progress' }],
        ownership_status: {
          soc_tier: 'l3',
          assigned_team_name: 'Core SOC',
          has_responsible_owner: true,
          escalation_count: 1,
          acknowledged_escalation_count: 1,
          unresolved_escalation_count: 0,
          ownership_gaps: [],
        },
        linked_asset_count: 1,
        technical_case_count: 0,
        invariants: {
          soc_tier_grants_action_tier: false,
          tier_5_always_prohibited: true,
          simulated_is_executed: false,
        },
      },
      incident_risk: {
        incident_severity: 'CRITICAL',
        risk_level: 'HIGH',
        numeric_score: 15,
        max_score: 25,
        is_calibrated: false,
        calibration_status: 'UNVALIDATED_HEURISTIC',
        formula: 'documented formula',
        limitations: 'Uncalibrated advisory heuristic only.',
        missing_evidence: [],
        evidence_confidence: 'HIGH',
      },
      action_lifecycle: [
        {
          id: 'exec-live-pending',
          action_code: 'isolate_host',
          action_name: 'Isolate Single Host',
          action_tier: 4,
          action_tier_label: 'L3-Only',
          raw_status: 'executed_live',
          lifecycle_state: liveVerified ? 'VERIFIED' : 'EXECUTED',
          is_executed: true,
          is_simulated: false,
          note: 'Executed via approved live connector.',
          verification: liveVerified
            ? { verified: true, verified_by_email: 'independent@acme.example' }
            : null,
        },
      ],
      policy_traceability: [],
      gdpr_assessment: {
        is_privacy_relevant: false,
        internal_breach_record_art33_5: { recorded: false, status: 'not_applicable', note: 'n/a' },
        art_33_notification_assessment: {
          breach_assessment_status: 'not_applicable',
          applicable_regulatory_regime: '',
          awareness_at: null,
          statutory_deadline_at: null,
          supervisory_notice_status: 'not_required',
          clock_active: false,
        },
        art_34_communication_assessment: { status: 'not_required', note: 'n/a' },
        unverified_clauses_excluded: true,
        note: 'No AFTA clauses fabricated.',
      },
      closure_readiness: {
        ready_to_close: liveVerified,
        checks: [
          { key: 'resolution_recorded', label: 'Resolution recorded', passed: true, detail: 'ok' },
        ],
        blockers: liveVerified ? [] : ['required_verification_complete'],
        note: 'RESOLVED does not imply compliance.',
      },
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/actions/exec-live-pending/verify/') && init?.method === 'POST') {
          verifyAttempts += 1;
          verifiedBodies.push(JSON.parse(String(init.body ?? '{}')) as Record<string, unknown>);
          if (verifyAttempts === 1) {
            return makeJsonResponse(
              { detail: 'Separation of duties violation: requester cannot verify execution.' },
              403
            );
          }
          return makeJsonResponse({
            execution_id: 'exec-live-pending',
            incident_id: 'inc-5f-1',
            verified: true,
            timeline_event_id: 'evt-1',
            verified_by_id: 'u-indep',
            verified_by_email: 'independent@acme.example',
            verified_at: '2026-12-29T00:00:00Z',
            evidence_reference: 'ev-900',
            rationale: 'Confirmed host telemetry stopped egress.',
            lifecycle_state: 'VERIFIED',
            action_tier_granted: false,
          });
        }
        if (url.endsWith('/soc-workflow/')) {
          return makeJsonResponse(makeWorkflowBody(verifyAttempts >= 2));
        }
        return makeJsonResponse({}, 404);
      })
    );

    renderPanel();

    const trigger = await screen.findByRole('button', { name: 'Verify Action' });
    fireEvent.click(trigger);

    const rationaleInput = screen.getByLabelText('Verification rationale for Isolate Single Host');
    const evidenceInput = screen.getByLabelText('Evidence reference for Isolate Single Host');
    fireEvent.change(rationaleInput, { target: { value: 'Confirmed host telemetry stopped egress.' } });
    fireEvent.change(evidenceInput, { target: { value: 'ev-900' } });

    // First attempt returns 403 SoD denial and surfaces the error cleanly.
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Verification' }));
    await waitFor(() => {
      expect(screen.getByText(/403 Forbidden/)).toBeTruthy();
    });

    // Second attempt succeeds and refreshes workflow to VERIFIED state.
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Verification' }));
    await waitFor(() => {
      expect(screen.getByText('VERIFIED')).toBeTruthy();
    });
    expect(screen.getByText('Verified by independent@acme.example')).toBeTruthy();
    expect(verifiedBodies[0]).toEqual({
      rationale: 'Confirmed host telemetry stopped egress.',
      evidence_reference: 'ev-900',
    });
    expect(screen.queryByRole('button', { name: 'Verify Action' })).toBeNull();
  });
});
