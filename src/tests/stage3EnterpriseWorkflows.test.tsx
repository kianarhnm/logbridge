// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { STORAGE_KEYS } from '../services/storageService';
import {
  buildQueryString,
  CANONICAL_MODULES,
  isValidSha256Hex,
  normalizePolicyEvalStatus,
} from '../services/enterpriseApiClient';
import { OrgAssetsPage } from '../pages/organization/OrgAssetsPage';
import { OrgTechnicalCasesPage } from '../pages/organization/OrgTechnicalCasesPage';
import { OrgCompliancePage } from '../pages/organization/OrgCompliancePage';
import { OrgRemediationPage } from '../pages/organization/OrgRemediationPage';
import { PolicyExceptionsPanel } from '../components/policies/PolicyExceptionsPanel';
import { IncidentGovernancePanel } from '../components/incidents/IncidentGovernancePanel';
import { OrganizationLayout } from '../layouts/OrganizationLayout';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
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

const VALID_SHA256 = 'a'.repeat(64);
const VALID_SHA256_B = '0123456789abcdef'.repeat(4);

describe('Stage 3 Enterprise API Client Helpers & Governance Invariants', () => {
  it('defines strictly the 6 canonical monitoring modules with hardware inside infrastructure', () => {
    expect([...CANONICAL_MODULES]).toEqual([
      'software',
      'infrastructure',
      'database',
      'network',
      'security',
      'storage_backup',
    ]);
    expect(CANONICAL_MODULES).toHaveLength(6);
    expect((CANONICAL_MODULES as readonly string[]).includes('hardware')).toBe(false);
  });

  it('normalizes 3-state policy evaluations so missing/unknown states NEVER read as success', () => {
    expect(normalizePolicyEvalStatus('met')).toBe('MET');
    expect(normalizePolicyEvalStatus('matched')).toBe('MET');
    expect(normalizePolicyEvalStatus('not_met')).toBe('NOT_MET');
    expect(normalizePolicyEvalStatus('not_matched')).toBe('NOT_MET');
    expect(normalizePolicyEvalStatus('insufficient_data')).toBe('INSUFFICIENT_DATA');
    expect(normalizePolicyEvalStatus('')).toBe('INSUFFICIENT_DATA');
    expect(normalizePolicyEvalStatus('unknown_status')).toBe('INSUFFICIENT_DATA');
  });

  it('validates 64-character hexadecimal SHA-256 checksums and builds clean query strings', () => {
    expect(isValidSha256Hex(VALID_SHA256)).toBe(true);
    expect(isValidSha256Hex(VALID_SHA256_B.toUpperCase())).toBe(true);
    expect(isValidSha256Hex('abc123')).toBe(false);
    expect(isValidSha256Hex('z'.repeat(64))).toBe(false);

    expect(
      buildQueryString({
        page: 2,
        search: 'pg-prod',
        empty: '',
        nil: null,
        undef: undefined,
        contains_personal_data: true,
      })
    ).toBe('?page=2&search=pg-prod&contains_personal_data=true');
  });
});

describe('Stage 3 Workflow 1 — OrgAssetsPage (CMDB)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('loads live paginated assets, exposes strictly 6 canonical module options, and forwards filters', async () => {
    const requestedUrls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes('/assets/')) {
        return makeJsonResponse({
          count: 1,
          next: null,
          previous: null,
          results: [
            {
              id: 'asset-uuid-1',
              organization: 'org-1',
              service: null,
              service_slug: null,
              environment: null,
              environment_slug: null,
              name: 'edge-fw-01',
              asset_type: 'firewall',
              canonical_module: 'security',
              hostname: 'fw-01.prod.internal',
              primary_ip: '10.0.0.1',
              criticality: 'tier_1_critical',
              data_classification: 'confidential',
              contains_personal_data: true,
              lifecycle_status: 'active',
              owner_team: 'secops',
              metadata: {},
              created_at: '2026-12-01T10:00:00Z',
              updated_at: '2026-12-01T10:00:00Z',
            },
          ],
        });
      }
      return makeJsonResponse({ results: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithProviders('/org/acme-live/assets', '/org/:orgSlug/assets', <OrgAssetsPage />);

    await waitFor(() => {
      expect(screen.getByText('edge-fw-01')).toBeTruthy();
    });

    const moduleSelect = screen.getByLabelText('Filter canonical module') as HTMLSelectElement;
    const optionValues = Array.from(moduleSelect.options)
      .map((o) => o.value)
      .filter(Boolean);
    expect(optionValues).toEqual([...CANONICAL_MODULES]);

    fireEvent.change(moduleSelect, { target: { value: 'security' } });
    fireEvent.click(screen.getByRole('checkbox', { name: /Personal Data Only/i }));

    await waitFor(() => {
      expect(
        requestedUrls.some(
          (u) =>
            u.includes('/api/v1/organizations/acme-live/assets/') &&
            u.includes('canonical_module=security') &&
            u.includes('contains_personal_data=true')
        )
      ).toBe(true);
    });
  });

  it('shows LiveBackendErrorGate on 403 without silently falling back to demo assets', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => makeJsonResponse({ detail: 'Missing asset.view permission' }, 403))
    );

    renderWithProviders('/org/acme-live/assets', '/org/:orgSlug/assets', <OrgAssetsPage />);

    await waitFor(() => {
      expect(screen.getByText(/Access Denied by Organization RBAC/i)).toBeTruthy();
    });
    expect(screen.queryByText('payments-api-prod-01')).toBeNull();
  });
});

describe('Stage 3 Workflow 2 — OrgTechnicalCasesPage (Sanitization & Collaboration Bridge)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('gates CollaborationRequest behind independent sanitization approval and validates 64-hex SHA-256', async () => {
    let tcState = {
      id: 'tc-1',
      organization: 'org-1',
      incident: 'inc-1',
      incident_title: 'API Gateway Timeout',
      title: 'Gateway TLS Handshake Case',
      status: 'sanitizing' as const,
      diagnostic_summary: 'TLS timeouts on edge nodes.',
      technical_scope: 'nginx ingress',
      required_skill_slugs: ['tls', 'networking'],
      nda_required: true,
      approved_evidence_share: null as string | null,
      sanitized_artifact_sha256: '',
      sanitization_method_version: 'v1',
      sanitization_approved_at: null as string | null,
      sanitization_approved_by_email: null as string | null,
      collaboration_request: null as string | null,
      resolution_summary: '',
      created_at: '2026-12-01T10:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    };
    const postedPayloads: Array<{ url: string; body: unknown }> = [];

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (method === 'POST' && init?.body) {
          postedPayloads.push({ url, body: JSON.parse(String(init.body)) });
        }
        if (url.includes('/approve-sanitization/') && method === 'POST') {
          tcState = {
            ...tcState,
            status: 'sanitization_approved' as unknown as 'sanitizing',
            sanitized_artifact_sha256: VALID_SHA256,
            sanitization_approved_at: '2026-12-01T11:00:00Z',
            sanitization_approved_by_email: 'reviewer@acme.example',
          };
          return makeJsonResponse(tcState);
        }
        if (url.includes('/create-collaboration/') && method === 'POST') {
          return makeJsonResponse({ collaboration_request_id: 'collab-99' });
        }
        if (url.includes('/resolve/') && method === 'POST') {
          tcState = {
            ...tcState,
            status: 'resolved' as unknown as 'sanitizing',
            resolution_summary: 'Pinned TLS 1.3 session ticket rotation.',
          };
          return makeJsonResponse(tcState);
        }
        if (url.includes('/technical-cases/')) {
          return makeJsonResponse({ count: 1, next: null, previous: null, results: [tcState] });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/technical-cases',
      '/org/:orgSlug/technical-cases',
      <OrgTechnicalCasesPage />
    );

    await waitFor(() => {
      expect(screen.getByText('Gateway TLS Handshake Case')).toBeTruthy();
    });

    // Select the row
    fireEvent.click(screen.getByText('Gateway TLS Handshake Case'));

    // Collaboration button must be disabled before sanitization approval
    const collabBtn = screen.getByRole('button', {
      name: /Create CollaborationRequest/i,
    }) as HTMLButtonElement;
    expect(collabBtn.disabled).toBe(true);

    // Open Approve Sanitization modal and test invalid SHA-256 rejection
    fireEvent.click(screen.getByRole('button', { name: /Approve Sanitization \(SoD\)/i }));
    const shaInputs = screen.getAllByRole('textbox');
    const sanitizedInput = shaInputs[shaInputs.length - 1];
    fireEvent.change(sanitizedInput, { target: { value: 'too-short' } });
    fireEvent.click(screen.getByRole('button', { name: /^(Approve|Confirm|Save|Submit)$/i }));

    await waitFor(() => {
      expect(screen.getByText(/must be exactly 64 hexadecimal characters/i)).toBeTruthy();
    });

    // Submit valid 64-hex SHA-256
    fireEvent.change(sanitizedInput, { target: { value: VALID_SHA256 } });
    fireEvent.click(screen.getByRole('button', { name: /^(Approve|Confirm|Save|Submit)$/i }));

    await waitFor(() => {
      expect(screen.getByText(/reviewer@acme\.example/i)).toBeTruthy();
    });

    // Now Create CollaborationRequest is enabled
    const enabledCollabBtn = screen.getByRole('button', {
      name: /Create CollaborationRequest/i,
    }) as HTMLButtonElement;
    expect(enabledCollabBtn.disabled).toBe(false);

    expect(
      postedPayloads.some((p) => p.url.includes('/approve-sanitization/'))
    ).toBe(true);
  });
});

describe('Stage 3 Workflow 3 — PolicyExceptionsPanel (3-State & Non-Waivable Regulatory)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('displays 3-state legend, blocks Approve/Reject on mandatory regulatory policies, and allows independent action on non-regulatory policies', async () => {
    const decisionCalls: Array<{ url: string; body: unknown }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (url.includes('/decide/') && method === 'POST') {
          decisionCalls.push({ url, body: JSON.parse(String(init?.body || '{}')) });
          return makeJsonResponse({ id: 'exc-ops', status: 'approved' });
        }
        if (url.includes('/policies/exceptions/')) {
          return makeJsonResponse({
            count: 2,
            next: null,
            previous: null,
            results: [
              {
                id: 'exc-reg',
                organization: 'org-1',
                policy: 'pol-reg',
                policy_name: 'Mandatory Retention Law',
                policy_domain: 'regulatory',
                policy_is_mandatory: true,
                status: 'requested',
                reason: 'Temporary migration delay for log storage cluster.',
                compensating_controls: 'Offline cold backup retained.',
                requested_by_email: 'alice@acme.example',
                expires_at: '2027-01-15T00:00:00Z',
                created_at: '2026-12-01T10:00:00Z',
                updated_at: '2026-12-01T10:00:00Z',
              },
              {
                id: 'exc-ops',
                organization: 'org-1',
                policy: 'pol-ops',
                policy_name: 'Staging Auto-Sleep Policy',
                policy_domain: 'operational',
                policy_is_mandatory: false,
                status: 'requested',
                reason: 'Active load test overnight on staging cluster.',
                compensating_controls: 'Alert threshold lowered by ops lead.',
                requested_by_email: 'bob@acme.example',
                expires_at: '2027-01-10T00:00:00Z',
                created_at: '2026-12-01T10:00:00Z',
                updated_at: '2026-12-01T10:00:00Z',
              },
            ],
          });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/policies',
      '/org/:orgSlug/policies',
      <PolicyExceptionsPanel orgSlug="acme-live" />
    );

    await waitFor(() => {
      expect(screen.getByText('Mandatory Retention Law')).toBeTruthy();
      expect(screen.getByText('Staging Auto-Sleep Policy')).toBeTruthy();
    });

    // 3-state semantics legend must be visible
    expect(screen.getByText('MET')).toBeTruthy();
    expect(screen.getByText('NOT_MET')).toBeTruthy();
    expect(screen.getByText('INSUFFICIENT_DATA')).toBeTruthy();
    expect(screen.getByText('Mandatory — Non-Waivable')).toBeTruthy();

    // Only ONE Approve button should render (for the operational policy, NOT the mandatory regulatory one)
    const approveBtns = screen.getAllByRole('button', { name: /^Approve$/i });
    expect(approveBtns).toHaveLength(1);

    fireEvent.click(approveBtns[0]);
    fireEvent.click(screen.getByRole('button', { name: /^Confirm$/i }));

    await waitFor(() => {
      expect(decisionCalls).toHaveLength(1);
      expect(decisionCalls[0].url).toContain('/policies/exceptions/exc-ops/decide/');
      expect(decisionCalls[0].body).toEqual({ decision: 'approve' });
    });
  });

  it('rejects exception creation when reason/controls are too short or expiration is in the past', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => makeJsonResponse({ count: 0, next: null, previous: null, results: [] }))
    );

    renderWithProviders(
      '/org/acme-live/policies',
      '/org/:orgSlug/policies',
      <PolicyExceptionsPanel orgSlug="acme-live" />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Request Exception/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Request Exception/i }));
    const dialog = screen.getByRole('dialog');
    const textboxes = within(dialog).getAllByRole('textbox');
    fireEvent.change(textboxes[0], { target: { value: 'pol-123' } });
    fireEvent.change(textboxes[1], { target: { value: 'short' } });
    fireEvent.change(textboxes[2], { target: { value: 'short' } });
    const dtInput = dialog.querySelector('input[type="datetime-local"]') as HTMLInputElement;
    fireEvent.change(dtInput, { target: { value: '2020-01-01T00:00' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /^Submit$/i }));

    await waitFor(() => {
      expect(
        within(dialog).getByText(/Policy ID, reason \(min 10 chars\), compensating controls/i)
      ).toBeTruthy();
    });
  });
});

describe('Stage 3 Workflow 4 — OrgCompliancePage (Non-Certification, Unverified Sources, SoA & Conditional GDPR)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('renders non-certification disclaimer, unverified AFTA source verification check, SoA exclusion justification gate, and non-PII No 72h Clock', async () => {
    const verifyCalls: Array<{ url: string; body: unknown }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (url.includes('/verify/') && method === 'POST') {
          verifyCalls.push({ url, body: JSON.parse(String(init?.body || '{}')) });
          return makeJsonResponse({ id: 'src-1', verification_status: 'verified' });
        }
        if (url.includes('/frameworks/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'fw-1',
                code: 'ISO-27001',
                name: 'ISO/IEC 27001:2022',
                category: 'isms',
                version: '2022',
                description: 'ISMS readiness framework mapping.',
              },
            ],
          });
        }
        if (url.includes('/controls/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'ctrl-1',
                framework: 'fw-1',
                framework_code: 'ISO-27001',
                control_code: 'A.5.24',
                title: 'Incident Management Planning',
                regulatory_source_status: null,
              },
            ],
          });
        }
        if (url.includes('/compliance/sources/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'src-1',
                document_title: 'AFTA Draft Reference',
                issuing_authority: 'AFTA',
                exact_clause: '',
                mandate_type: 'advisory',
                verification_status: 'unverified',
                document_checksum_sha256: '',
              },
            ],
          });
        }
        if (url.includes('/breach-records/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'br-1',
                incident: 'inc-outage',
                incident_title: 'Redis Cache Outage (No PII)',
                is_personal_data_breach: false,
                gdpr_scope_applies: false,
                risk_to_rights_and_freedoms: false,
                high_risk_to_individuals: false,
                art33_notification_deadline: null,
                supervisory_notice_status: 'not_required',
                art34_data_subject_notice_status: 'not_required',
                art33_decision_rationale: 'Operational availability event only; no personal data affected.',
              },
            ],
          });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/compliance',
      '/org/:orgSlug/compliance',
      <OrgCompliancePage />
    );

    await waitFor(() => {
      expect(screen.getByText('ISO/IEC 27001:2022')).toBeTruthy();
    });
    expect(screen.getByText(/without claiming ISO 27001 certification or legal compliance/i)).toBeTruthy();

    // Regulatory Sources tab — verify SHA-256 enforcement
    fireEvent.click(screen.getByRole('button', { name: /Regulatory Sources/i }));
    await waitFor(() => {
      expect(screen.getByText('AFTA Draft Reference')).toBeTruthy();
      expect(screen.getByText('unverified')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Verify w\/ SHA-256/i }));
    const verifyDialog = screen.getByRole('dialog');
    const hashInput = within(verifyDialog).getByPlaceholderText(/64-character SHA-256/i);
    fireEvent.change(hashInput, { target: { value: 'invalid-hash' } });
    fireEvent.click(within(verifyDialog).getByRole('button', { name: /^Verify$/i }));
    await waitFor(() => {
      expect(within(verifyDialog).getByText(/exactly 64 hex chars/i)).toBeTruthy();
    });
    fireEvent.change(hashInput, { target: { value: VALID_SHA256_B } });
    fireEvent.click(within(verifyDialog).getByRole('button', { name: /^Verify$/i }));
    await waitFor(() => {
      expect(verifyCalls).toHaveLength(1);
      expect(verifyCalls[0].body).toEqual({
        document_checksum_sha256: VALID_SHA256_B.toLowerCase(),
      });
    });

    // SoA tab — non-applicable exclusion requires min 10-char justification
    fireEvent.click(screen.getByRole('button', { name: /SoA & Reviews/i }));
    fireEvent.click(screen.getByRole('button', { name: /Add SoA Entry/i }));
    const soaDialog = screen.getByRole('dialog');
    fireEvent.change(within(soaDialog).getAllByRole('combobox')[0], { target: { value: 'ctrl-1' } });
    fireEvent.click(within(soaDialog).getByRole('checkbox', { name: /Applicable to organization/i }));
    fireEvent.change(within(soaDialog).getByRole('textbox'), { target: { value: 'short' } });
    fireEvent.click(within(soaDialog).getByRole('button', { name: /^Save$/i }));
    await waitFor(() => {
      expect(within(soaDialog).getByText(/min 10 chars/i)).toBeTruthy();
    });
    fireEvent.click(within(soaDialog).getByRole('button', { name: /^Cancel$/i }));

    // Breach Register tab — conditional GDPR Art. 33 clock is null / No 72h Clock for non-PII outage
    fireEvent.click(screen.getByRole('button', { name: /Breach Register/i }));
    await waitFor(() => {
      expect(screen.getByText('Redis Cache Outage (No PII)')).toBeTruthy();
      expect(screen.getByText('No 72h Clock')).toBeTruthy();
      expect(screen.getByText('Art.33: not_required')).toBeTruthy();
      expect(screen.getByText('Art.34: not_required')).toBeTruthy();
    });
  });
});

describe('Stage 3 Workflow 5 — OrgRemediationPage (Tier 5 Prohibited & Dry-Run Locked)', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('disables Tier 5 unconditionally, locks remediation requests to dry_run=true, and executes simulation labeled DRY-RUN SIMULATION', async () => {
    const postCalls: Array<{ url: string; body: unknown }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (method === 'POST') {
          postCalls.push({
            url,
            body: init?.body ? JSON.parse(String(init.body)) : null,
          });
        }
        if (url.includes('/remediation/executions/exec-1/approve/') && method === 'POST') {
          return makeJsonResponse({ id: 'exec-1', status: 'approved' });
        }
        if (url.includes('/remediation/executions/exec-1/dry-run/') && method === 'POST') {
          return makeJsonResponse({ id: 'exec-1', status: 'dry_run_completed' });
        }
        if (url.includes('/remediation/executions/') && method === 'POST') {
          return makeJsonResponse({ id: 'exec-2', status: 'pending_approval' });
        }
        if (url.includes('/remediation/actions/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'act-t4',
                code: 'block_ip_edge',
                name: 'Block Malicious IP at Edge',
                description: 'Temporary containment block.',
                action_tier: 4,
                adapter_name: 'dry_run_firewall',
                live_connector_enabled: false,
                is_active: true,
              },
              {
                id: 'act-t5',
                code: 'wipe_prod_db',
                name: 'Destroy Production Database',
                description: 'Unconditionally prohibited destructive action.',
                action_tier: 5,
                adapter_name: 'none',
                live_connector_enabled: false,
                is_active: false,
              },
            ],
          });
        }
        if (url.includes('/remediation/executions/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'exec-1',
                incident: 'inc-1',
                incident_title: 'Credential Stuffing Surge',
                action_name: 'Block Malicious IP at Edge',
                action_tier_snapshot: 4,
                actor_soc_tier_snapshot: 'L3',
                is_dry_run: true,
                status: 'pending_approval',
                requested_by_email: 'soc-l3@acme.example',
                outcome_summary: '',
              },
            ],
          });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/remediation?incidentId=inc-1',
      '/org/:orgSlug/remediation',
      <OrgRemediationPage />
    );

    await waitFor(() => {
      expect(screen.getAllByText('Block Malicious IP at Edge').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('Destroy Production Database')).toBeTruthy();
    });

    // Tier 5 button is strictly disabled
    const tier5Btn = screen.getByRole('button', {
      name: /Prohibited \(Tier 5\)/i,
    }) as HTMLButtonElement;
    expect(tier5Btn.disabled).toBe(true);

    // Simulation badge explicitly labeled
    expect(screen.getByText('DRY-RUN SIMULATION')).toBeTruthy();
    expect(screen.getByText(/L3 role alone NEVER grants authority/i)).toBeTruthy();

    // Requesting a Tier 4 action MUST lock payload to dry_run: true
    fireEvent.click(screen.getByRole('button', { name: /Request \(Dry-Run\)/i }));
    const reqDialog = screen.getByRole('dialog');
    expect(within(reqDialog).getByText(/Locked to dry_run=true/i)).toBeTruthy();
    fireEvent.click(within(reqDialog).getByRole('button', { name: /^Submit$/i }));

    await waitFor(() => {
      const reqCall = postCalls.find((c) => c.url.endsWith('/remediation/executions/'));
      expect(reqCall).toBeTruthy();
      expect((reqCall?.body as { dry_run?: boolean }).dry_run).toBe(true);
    });

    // Run Dry-Run confirmation triggers dry-run endpoint
    fireEvent.click(screen.getByRole('button', { name: /Run Dry-Run/i }));
    fireEvent.click(screen.getByRole('button', { name: /Run Simulation/i }));
    await waitFor(() => {
      expect(
        postCalls.some((c) => c.url.includes('/remediation/executions/exec-1/dry-run/'))
      ).toBe(true);
    });
  });
});

describe('Stage 3 IncidentGovernancePanel & Organization Navigation Integration', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('displays SOC L1/L2/L3 != Action Tier 1-5 invariant and attaches/detaches CMDB assets in live mode', async () => {
    const mutateCalls: Array<{ url: string; method: string; body?: unknown }> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === 'string' ? input : input.toString();
        const method = (init?.method || 'GET').toUpperCase();
        if (method === 'POST' || method === 'DELETE') {
          mutateCalls.push({
            url,
            method,
            body: init?.body ? JSON.parse(String(init.body)) : undefined,
          });
          return makeJsonResponse({ ok: true });
        }
        if (url.includes('/incidents/inc-1/assets/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'link-1',
                incident: 'inc-1',
                asset: 'asset-1',
                asset_name: 'pg-primary-01',
                asset_type: 'database_instance',
                canonical_module: 'database',
                impact_role: 'root_cause',
              },
            ],
          });
        }
        if (url.includes('/assets/')) {
          return makeJsonResponse({
            results: [
              {
                id: 'asset-2',
                name: 'api-edge-02',
                asset_type: 'server',
                canonical_module: 'infrastructure',
              },
            ],
          });
        }
        return makeJsonResponse({ results: [] });
      })
    );

    renderWithProviders(
      '/org/acme-live/incidents/inc-1',
      '/org/:orgSlug/incidents/:incidentId',
      <IncidentGovernancePanel orgSlug="acme-live" incidentId="inc-1" isLiveMode={true} />
    );

    await waitFor(() => {
      expect(screen.getByText('pg-primary-01')).toBeTruthy();
    });

    expect(screen.getByText('SOC L1/L2/L3 ≠ Action Tier 1–5')).toBeTruthy();
    expect(screen.getByText('Tier 5 Blocked')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Select asset to link'), {
      target: { value: 'asset-2' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Attach$/i }));
    await waitFor(() => {
      expect(
        mutateCalls.some(
          (c) =>
            c.method === 'POST' &&
            c.url.includes('/incidents/inc-1/assets/') &&
            (c.body as { asset_id?: string })?.asset_id === 'asset-2'
        )
      ).toBe(true);
    });

    fireEvent.click(screen.getByRole('button', { name: /Detach asset/i }));
    await waitFor(() => {
      expect(
        mutateCalls.some(
          (c) => c.method === 'DELETE' && c.url.includes('/incidents/inc-1/assets/asset-1/')
        )
      ).toBe(true);
    });
  });

  it('exposes all four Stage 3 enterprise navigation entries inside OrganizationLayout', () => {
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/org/acme-cloud/dashboard']}>
              <Routes>
                <Route path="/org/:orgSlug/*" element={<OrganizationLayout />} />
              </Routes>
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    fireEvent.click(screen.getByRole('button', { name: /Organization Management/i }));
    fireEvent.click(screen.getByRole('button', { name: /Integrations & Policies/i }));

    expect(screen.getByRole('link', { name: /Assets & CMDB/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Technical Cases/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Compliance & Risk/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Controlled Remediation/i })).toBeTruthy();
  });
});
