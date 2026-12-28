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
