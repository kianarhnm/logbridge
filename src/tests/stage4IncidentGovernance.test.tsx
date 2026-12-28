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
import { IncidentGovernancePanel } from '../components/incidents/IncidentGovernancePanel';
import { OrganizationLayout } from '../layouts/OrganizationLayout';
import { useResolvedOrg } from '../hooks/useResolvedWorkspace';
import type {
  IncidentEscalationHistoryDto,
  IncidentGovernanceDto,
} from '../services/incidentGovernanceApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeGovernanceDto(overrides: Partial<IncidentGovernanceDto> = {}): IncidentGovernanceDto {
  return {
    id: 'inc-gov-1',
    organization: 'org-1',
    status: 'open',
    priority: 'p1',
    severity: 'critical',
    incident_category: 'security',
    secondary_categories: [],
    soc_tier: 'l1',
    assigned_team_name: 'Core SOC',
    confidentiality_impact: 'high',
    integrity_impact: 'medium',
    availability_impact: 'low',
    business_impact_summary: 'Elevated auth failures',
    affected_stakeholders: 'Payments Ops',
    financial_impact_band: 'medium',
    regulatory_scope_flags: [],
    threat_category: 'credential_abuse',
    attack_vector: 'api',
    ioc_summary: '',
    likelihood_score: 4,
    risk_score: 16,
    closure_verified_at: null,
    closure_verified_by: null,
    closure_verified_by_email: null,
    closure_verification_rationale: '',
    resolved_by: null,
    resolved_by_email: null,
    breach_assessment_status: 'not_applicable',
    applicable_regulatory_regime: '',
    breach_awareness_at: null,
    statutory_deadline_at: null,
    escalation_count: 0,
    requires_independent_closure_verification: true,
    soc_tier_authority_note: 'SOC responsibility tier only.',
    updated_at: '2026-12-28T00:00:00Z',
    ...overrides,
  };
}

function renderWithProviders(initialPath: string, routePath: string, element: React.ReactElement) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <Routes>
              <Route path={routePath} element={element} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Stage 4 — IncidentGovernancePanel live API integration & SoD', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('loads P1 governance metadata, patches allowed fields without soc_tier, and escalates SOC tier', async () => {
    let govState = makeGovernanceDto();
    let escalations: IncidentEscalationHistoryDto[] = [];
    const requests: Array<{ url: string; method: string; body?: Record<string, unknown> }> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined;
        requests.push({ url, method, body });

        if (url.endsWith('/governance/') && method === 'GET') {
          return makeJsonResponse(govState);
        }
        if (url.endsWith('/governance/') && method === 'PATCH') {
          govState = { ...govState, ...(body as Partial<IncidentGovernanceDto>) };
          return makeJsonResponse(govState);
        }
        if (url.includes('/escalations/') && method === 'GET') {
          return makeJsonResponse({ count: escalations.length, next: null, previous: null, results: escalations });
        }
        if (url.endsWith('/escalations/') && method === 'POST') {
          const esc: IncidentEscalationHistoryDto = {
            id: 'esc-1',
            organization: 'org-1',
            incident: 'inc-gov-1',
            from_soc_tier: govState.soc_tier,
            to_soc_tier: body?.to_soc_tier as 'l1' | 'l2' | 'l3',
            reason: String(body?.reason || ''),
            escalated_by: 'u-1',
            escalated_by_email: 'lead@acme.example',
            escalated_at: '2026-12-28T01:00:00Z',
            created_at: '2026-12-28T01:00:00Z',
          };
          escalations = [esc, ...escalations];
          govState = { ...govState, soc_tier: esc.to_soc_tier, escalation_count: escalations.length };
          return makeJsonResponse({ escalation: esc, incident_governance: govState }, 201);
        }
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-gov-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-gov-1" isLiveMode={true} />
    );

    await waitFor(() => {
      expect(screen.getByText('SOC L1')).toBeTruthy();
    });
    expect(screen.getByText('SOC L1/L2/L3 ≠ Action Tier 1–5')).toBeTruthy();
    expect(screen.queryByLabelText('Statutory Deadline')).toBeNull();

    // Update risk score and breach assessment without sending soc_tier or closure fields
    fireEvent.change(screen.getByLabelText('Risk Score'), { target: { value: '20' } });
    fireEvent.change(screen.getByLabelText('Breach Assessment Status'), { target: { value: 'notifiable' } });
    await waitFor(() => {
      expect(screen.getByLabelText('Statutory Deadline')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Governance/i }));

    await waitFor(() => {
      const patchCall = requests.find((r) => r.method === 'PATCH' && r.url.endsWith('/governance/'));
      expect(patchCall).toBeTruthy();
      expect(patchCall?.body?.risk_score).toBe(20);
      expect(patchCall?.body?.soc_tier).toBeUndefined();
      expect(patchCall?.body?.closure_verified_by).toBeUndefined();
      expect(patchCall?.body?.closure_verified_at).toBeUndefined();
    });

    // Escalate SOC tier to L3 via dedicated endpoint
    fireEvent.change(screen.getByLabelText('Target SOC Tier'), { target: { value: 'l3' } });
    fireEvent.change(screen.getByLabelText('Escalation Reason'), {
      target: { value: 'Need L3 threat containment lead' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Escalate SOC/i }));

    await waitFor(() => {
      expect(screen.getByText('SOC L3')).toBeTruthy();
      expect(screen.getByText(/Need L3 threat containment lead/i)).toBeTruthy();
    });
  });

  it('enforces independent closure verification UI and surfaces 403 SoD denials without mock fallback', async () => {
    const resolvedGov = makeGovernanceDto({
      status: 'resolved',
      resolved_by: 'u-resolver',
      resolved_by_email: 'resolver@acme.example',
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (url.endsWith('/governance/') && method === 'GET') {
          return makeJsonResponse(resolvedGov);
        }
        if (url.endsWith('/verify-closure/') && method === 'POST') {
          return makeJsonResponse(
            { detail: 'Separation of duties violation: resolver cannot verify own closure.' },
            403
          );
        }
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-gov-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-gov-1" isLiveMode={true} />
    );

    await waitFor(() => {
      expect(screen.getByLabelText('Closure Verification Rationale')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText('Closure Verification Rationale'), {
      target: { value: 'Attempted self verification' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Verify Closure/i }));

    await waitFor(() => {
      const alertBox = screen.getByRole('alert');
      expect(alertBox.textContent).toMatch(/403 Forbidden/i);
      expect(alertBox.textContent).toMatch(/Separation of duties violation/i);
    });
    expect(screen.queryByText('Verified')).toBeNull();
  });

  it('surfaces 401/403 governance load errors explicitly without substituting Demo Sandbox data', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/governance/') || url.includes('/escalations/')) {
          return makeJsonResponse({ detail: 'Authentication credentials were not provided.' }, 401);
        }
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-gov-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-gov-1" isLiveMode={true} />
    );

    await waitFor(() => {
      expect(screen.getByText(/401 Unauthorized/i)).toBeTruthy();
    });
    expect(screen.queryByLabelText('Incident Category')).toBeNull();
  });

  it('renders Stage 5C SOC traceability matrix, 3-state policy badges, exception warnings, non-executed Tier labels, and evidence counts', async () => {
    const gov = makeGovernanceDto({ soc_tier: 'l2' });
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/governance/')) {
          return makeJsonResponse(gov);
        }
        if (url.endsWith('/soc-assessment/')) {
          return makeJsonResponse({
            incident: gov,
            soc_responsibility_matrix: [
              {
                tier: 'l1',
                label: 'SOC L1 — Triage & First Response',
                operational_responsibility: 'Alert triage and handoff.',
                never_grants: 'Never grants Action Tier 3/4 execution.',
              },
              {
                tier: 'l2',
                label: 'SOC L2 — Investigation',
                operational_responsibility: 'Correlation and coordination.',
                never_grants: 'Never grants Action Tier 4 execution.',
              },
              {
                tier: 'l3',
                label: 'SOC L3 — Incident Commander',
                operational_responsibility: 'Advanced containment leadership.',
                never_grants: "Never auto-grants Tier 4 ('action.tier.l3_execute' required).",
              },
            ],
            actor_context: { soc_tier: 'l2', effective_action_permissions: ['action.tier.propose'] },
            linked_assets: [],
            canonical_modules: ['security'],
            policy_evaluations: [
              {
                id: 'pe-1',
                policy_id: 'pol-1',
                policy_name: 'TLS Minimum',
                policy_domain: 'security',
                is_mandatory: false,
                source_verified: true,
                enforcement_mode: 'enforce_block',
                evaluation_status: 'matched',
                three_state: 'MET',
                evaluated_at: '2026-12-28T00:00:00Z',
              },
              {
                id: 'pe-2',
                policy_id: 'pol-2',
                policy_name: 'MFA Enforcement',
                policy_domain: 'security',
                is_mandatory: true,
                source_verified: true,
                enforcement_mode: 'enforce_block',
                evaluation_status: 'not_matched',
                three_state: 'NOT_MET',
                evaluated_at: '2026-12-28T00:00:00Z',
              },
              {
                id: 'pe-3',
                policy_id: 'pol-3',
                policy_name: 'GDPR Log Integrity',
                policy_domain: 'regulatory',
                is_mandatory: true,
                source_verified: true,
                enforcement_mode: 'enforce_block',
                evaluation_status: 'insufficient_data',
                three_state: 'INSUFFICIENT_DATA',
                evaluated_at: '2026-12-28T00:00:00Z',
              },
            ],
            policy_exceptions: [
              {
                id: 'exc-1',
                policy_id: 'pol-1',
                policy_name: 'TLS Minimum',
                policy_domain: 'security',
                policy_is_mandatory: false,
                status: 'approved',
                expires_at: '2026-01-01T00:00:00Z',
                is_expired: true,
                mandatory_override_blocked: false,
                compensating_controls: 'Manual SOC monitoring',
              },
              {
                id: 'exc-2',
                policy_id: 'pol-3',
                policy_name: 'GDPR Log Integrity',
                policy_domain: 'regulatory',
                policy_is_mandatory: true,
                status: 'rejected',
                expires_at: '2027-01-01T00:00:00Z',
                is_expired: false,
                mandatory_override_blocked: true,
                compensating_controls: 'None allowed',
              },
            ],
            controlled_actions: [
              {
                id: 'act-1',
                action_definition_id: 'def-1',
                action_code: 'suggest_ip_block',
                action_name: 'Suggest IP Block',
                action_tier: 1,
                action_tier_label: 'Recommended Only',
                actor_soc_tier_snapshot: 'l2',
                status: 'proposed',
                is_dry_run: true,
                is_executed: false,
                is_simulated: false,
                authorization_reason_code: 'action_recommended_only',
                requested_by_email: 'l2@acme.example',
                approved_by_email: null,
              },
              {
                id: 'act-2',
                action_definition_id: 'def-2',
                action_code: 'disable_audit',
                action_name: 'Disable Audit Logs',
                action_tier: 5,
                action_tier_label: 'Prohibited',
                actor_soc_tier_snapshot: 'l3',
                status: 'blocked',
                is_dry_run: true,
                is_executed: false,
                is_simulated: false,
                authorization_reason_code: 'action_tier_prohibited',
                requested_by_email: 'l3@acme.example',
                approved_by_email: null,
              },
            ],
            collaboration_evidence: {
              technical_case_count: 2,
              technical_cases: [],
              evidence_share_count: 1,
              evidence_shares: [],
            },
            escalation_count: 1,
            executed_action_count: 0,
            closure_verification: {
              required_sod: true,
              verified: false,
              verified_by_email: null,
              verified_at: null,
              rationale: '',
            },
            invariants: {
              soc_tier_grants_action_tier: false,
              tier_5_always_prohibited: true,
              mandatory_regulatory_bypassable: false,
              simulated_is_executed: false,
            },
          });
        }
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-gov-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-gov-1" isLiveMode={true} />
    );

    await waitFor(() => {
      expect(screen.getByText('MET')).toBeTruthy();
    });
    expect(screen.getByText('NOT_MET')).toBeTruthy();
    expect(screen.getByText('INSUFFICIENT_DATA')).toBeTruthy();
    expect(screen.getByText('Expired')).toBeTruthy();
    expect(screen.getByText('Mandatory Non-Waivable')).toBeTruthy();
    expect(screen.getByText('Recommended Only (Not Executed)')).toBeTruthy();
    expect(screen.getByText('Prohibited (Blocked)')).toBeTruthy();
    expect(screen.getByText('Executed: 0')).toBeTruthy();
    expect(screen.getByText('Technical Cases')).toBeTruthy();
    expect(screen.getByText('Sanitized Evidence Shares')).toBeTruthy();
  });

  it('surfaces 403 Forbidden explicitly when SOC assessment endpoint denies access', async () => {
    const gov = makeGovernanceDto();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.endsWith('/governance/')) {
          return makeJsonResponse(gov);
        }
        if (url.endsWith('/soc-assessment/')) {
          return makeJsonResponse({ detail: 'Missing scoped incident.view permission.' }, 403);
        }
        return makeJsonResponse({ count: 0, next: null, previous: null, results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-gov-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-gov-1" isLiveMode={true} />
    );

    await waitFor(() => {
      const alertBox = screen.getByRole('alert');
      expect(alertBox.textContent).toMatch(/403 Forbidden/i);
      expect(alertBox.textContent).toMatch(/Missing scoped incident\.view/i);
    });
  });
});

describe('Stage 4 — Unresolved tenant slug never falls back silently to hypershop', () => {
  afterEach(() => {
    cleanup();
  });

  const Probe: React.FC<{ slug: string }> = ({ slug }) => {
    const ctx = useResolvedOrg(slug);
    return (
      <div>
        <span data-testid="unresolved">{String(ctx.isUnresolved)}</span>
        <span data-testid="isDemo">{String(ctx.isDemoOrg)}</span>
        <span data-testid="requested">{ctx.requestedSlug}</span>
      </div>
    );
  };

  it('marks unknown slugs as unresolved and preserves requestedSlug in OrganizationLayout links', () => {
    renderWithProviders(
      '/org/nonexistent-tenant/dashboard',
      '/org/:orgSlug/*',
      <Probe slug="nonexistent-tenant" />
    );

    expect(screen.getByTestId('unresolved').textContent).toBe('true');
    expect(screen.getByTestId('isDemo').textContent).toBe('false');
    expect(screen.getByTestId('requested').textContent).toBe('nonexistent-tenant');

    cleanup();

    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/nonexistent-tenant/dashboard']}>
              <Routes>
                <Route path="/org/:orgSlug/*" element={<OrganizationLayout />} />
              </Routes>
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    fireEvent.click(screen.getByRole('button', { name: /Organization Management/i }));
    const assetsLink = screen.getByRole('link', { name: /Assets & CMDB/i });
    expect(assetsLink.getAttribute('href')).toBe('/org/nonexistent-tenant/assets');
    expect(assetsLink.getAttribute('href')).not.toContain('/hypershop/');
  });
});
