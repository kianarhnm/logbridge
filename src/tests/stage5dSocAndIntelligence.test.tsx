// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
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
          <MemoryRouter initialEntries={['/org/acme-live/incidents/inc-5d-1']}>
            <Routes>
              <Route
                path="/org/:orgSlug/incidents/:incidentId"
                element={
                  <IncidentOperationalIntelligencePanel
                    orgSlug="acme-live"
                    incidentId="inc-5d-1"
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

describe('Stage 5D — SOC Operational Workflow & Operational Intelligence Panel', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('renders 14-stage SOC workflow, 7-gate closure readiness, GDPR separation, and intelligence without auto-authorization', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/soc-workflow/')) {
          return makeJsonResponse({
            incident_id: 'inc-5d-1',
            workflow: {
              stages: [
                { stage: 'detection', status: 'completed' },
                { stage: 'classification', status: 'completed' },
                { stage: 'controlled_execution', status: 'simulated_only' },
                { stage: 'closure', status: 'blocked' },
              ],
              ownership_status: {
                soc_tier: 'l2',
                assigned_team_name: 'Core SOC',
                has_responsible_owner: true,
                escalation_count: 1,
                acknowledged_escalation_count: 0,
                unresolved_escalation_count: 1,
                ownership_gaps: ['1 SOC escalation(s) pending acknowledgement.'],
              },
              linked_asset_count: 1,
              technical_case_count: 1,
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
              formula: 'documented formula',
              limitations: 'advisory',
              missing_evidence: [],
              evidence_confidence: 'HIGH',
            },
            action_lifecycle: [],
            policy_traceability: [],
            gdpr_assessment: {
              is_privacy_relevant: true,
              internal_breach_record_art33_5: { recorded: true, status: 'recorded', note: 'internal' },
              art_33_notification_assessment: {
                breach_assessment_status: 'pending_assessment',
                applicable_regulatory_regime: 'GDPR',
                awareness_at: null,
                statutory_deadline_at: null,
                supervisory_notice_status: 'pending',
                clock_active: false,
              },
              art_34_communication_assessment: { status: 'pending', note: 'separate' },
              unverified_clauses_excluded: true,
              note: 'No AFTA or unverified statutory clauses are fabricated automatically.',
            },
            closure_readiness: {
              ready_to_close: false,
              checks: [
                { key: 'resolution_recorded', label: 'Resolution recorded', passed: true, detail: 'ok' },
                { key: 'required_evidence_available', label: 'Required evidence available', passed: false, detail: 'missing' },
              ],
              blockers: ['required_evidence_available'],
              note: 'RESOLVED does not imply compliance.',
            },
          });
        }
        if (url.endsWith('/operational-intelligence/')) {
          return makeJsonResponse({
            incident_id: 'inc-5d-1',
            incident_risk: {
              incident_severity: 'CRITICAL',
              risk_level: 'HIGH',
              numeric_score: 15,
              max_score: 25,
              formula: 'documented formula',
              limitations: 'advisory',
              missing_evidence: [],
              evidence_confidence: 'HIGH',
            },
            prioritization: {
              current_priority: 'p2',
              recommended_priority: 'p1',
              priority_score: 78,
              risk_level: 'HIGH',
              evidence_confidence: 'MEDIUM',
              contributing_factors: [{ factor: 'severity', tag: 'FACT', detail: 'Critical severity.' }],
              missing_information: ['CMDB dependency graph edges are missing.'],
              recommended_next_steps: [],
              l3_review_recommended: true,
              can_authorize_actions: false,
              reasoning: 'Derived priority P1 (score 78/100) from observed signals.',
            },
            related_incidents: [
              {
                incident_id: 'inc-2',
                title: 'Shared Asset Auth Spike',
                status: 'open',
                priority: 'p2',
                severity: 'error',
                incident_category: 'security',
                service_name: 'auth-api',
                correlation_score: 0.72,
                reasons: [{ type: 'shared_asset', tag: 'CORRELATION', detail: 'Shares 1 asset.' }],
                is_causation_asserted: false,
                knowledge_tag: 'CORRELATION',
              },
            ],
            dependency_impact: {
              status: 'INSUFFICIENT_DATA',
              knowledge_tag: 'MISSING_DATA',
              target_service_id: 'svc-auth',
              target_service_name: 'auth-api',
              upstream_count: 0,
              downstream_count: 0,
              blast_radius_band: 'UNKNOWN',
              missing_data_warning: 'No verified dependency graph edges exist in CMDB.',
            },
            recurrence_summary: {
              count: 1,
              reopened_count: 0,
              items: [],
              note: 'Recurrence does not prove root cause.',
              knowledge_tag: 'CORRELATION',
            },
            change_correlation: {
              count: 1,
              items: [],
              note: 'Temporal correlation is a hypothesis only.',
              knowledge_tag: 'HYPOTHESIS',
            },
            policy_exposure: { not_met_count: 1, insufficient_data_count: 0, knowledge_tag: 'FACT' },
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
      expect(screen.getByText('Closure Blocked')).toBeTruthy();
    });
    expect(screen.getByText('1 SOC escalation(s) pending acknowledgement.')).toBeTruthy();
    expect(screen.getByText('Art. 33(5) Internal Record')).toBeTruthy();
    expect(screen.getByText('Art. 33 Supervisory Notice')).toBeTruthy();
    expect(screen.getByText('Art. 34 Data-Subject Notice')).toBeTruthy();
    expect(screen.getByText('Intelligence ≠ Authorization')).toBeTruthy();
    expect(screen.getByText('CORRELATION ≠ CAUSATION')).toBeTruthy();
    expect(screen.getByText('INSUFFICIENT_DATA')).toBeTruthy();
    expect(screen.getByText('Shared Asset Auth Spike')).toBeTruthy();
    expect(screen.getByText(/L3 Review Recommended/i)).toBeTruthy();
    expect(screen.getByText('CMDB dependency graph edges are missing.')).toBeTruthy();
  });

  it('surfaces explicit 403 Forbidden alerts without substituting Demo Sandbox intelligence', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => makeJsonResponse({ detail: 'Missing scoped incident.view permission.' }, 403))
    );

    renderPanel();

    await waitFor(() => {
      const alerts = screen.getAllByRole('alert');
      expect(alerts.length).toBe(2);
      expect(alerts[0].textContent).toMatch(/403 Forbidden/i);
      expect(alerts[1].textContent).toMatch(/403 Forbidden/i);
    });
    expect(screen.queryByText('Shared Asset Auth Spike')).toBeNull();
  });
});
