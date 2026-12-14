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
import { OrgAuditLogsPage } from '../pages/organization/OrgKnowledgeAndGovernancePages';
import { queryAuthorizationAuditLogs } from '../services/governanceApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderAuditLogsForOrg(slug = 'meridian-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[`/org/${slug}/audit-logs`]}>
            <Routes>
              <Route path="/org/:orgSlug/audit-logs" element={<OrgAuditLogsPage />} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SAMPLE_PAGE_1 = {
  count: 26,
  next: 'https://api.example.test/api/v1/organizations/meridian-cloud/audit-logs/?page=2',
  previous: null,
  results: [
    {
      id: 'audit-1',
      organization: '11111111-1111-1111-1111-111111111111',
      actor: '22222222-2222-2222-2222-222222222222',
      actor_email: 'owner@meridian.example',
      action: 'role.assigned',
      target_type: 'membership',
      target_id: '33333333-3333-3333-3333-333333333333',
      outcome: 'success',
      correlation_id: 'corr-role-1',
      metadata: { role_slug: 'incident-commander', safe_key: 'verified' },
      created_at: '2026-12-12T10:00:00Z',
    },
    {
      id: 'audit-2',
      organization: '11111111-1111-1111-1111-111111111111',
      actor: '44444444-4444-4444-4444-444444444444',
      actor_email: 'viewer@meridian.example',
      action: 'incident.view_denied',
      target_type: 'incident',
      target_id: '55555555-5555-5555-5555-555555555555',
      outcome: 'denied',
      correlation_id: 'corr-deny-2',
      metadata: { reason: 'missing_environment_grant' },
      created_at: '2026-12-12T09:50:00Z',
    },
  ],
};

const SAMPLE_PAGE_2 = {
  count: 26,
  next: null,
  previous: 'https://api.example.test/api/v1/organizations/meridian-cloud/audit-logs/?page=1',
  results: [
    {
      id: 'audit-26',
      organization: '11111111-1111-1111-1111-111111111111',
      actor: '22222222-2222-2222-2222-222222222222',
      actor_email: 'owner@meridian.example',
      action: 'organization.created',
      target_type: 'organization',
      target_id: '11111111-1111-1111-1111-111111111111',
      outcome: 'success',
      correlation_id: 'corr-org-26',
      metadata: {},
      created_at: '2026-12-11T08:00:00Z',
    },
  ],
};

describe('Phase 4 Organization Audit Logs API & Workspace Page', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('serializes multi-criteria audit query filters, renders paginated entries, inspects metadata, and paginates', async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes('page=2')) {
        return makeJsonResponse(SAMPLE_PAGE_2);
      }
      if (url.includes('outcome=denied')) {
        return makeJsonResponse({
          count: 1,
          next: null,
          previous: null,
          results: [SAMPLE_PAGE_1.results[1]],
        });
      }
      return makeJsonResponse(SAMPLE_PAGE_1);
    });

    const directRes = await queryAuthorizationAuditLogs(
      'meridian-cloud',
      {
        outcome: 'denied',
        action: 'incident',
        actor: 'viewer@meridian.example',
        target_type: 'incident',
        start_date: '2026-12-01',
        end_date: '2026-12-12',
        search: 'corr-deny',
        ordering: 'created_at',
        page: 1,
        page_size: 10,
      },
      { apiBaseUrl: 'https://api.example.test', bearerToken: 'tok-123' }
    );
    expect(directRes.count).toBe(1);
    expect(requestedUrls[0]).toContain('outcome=denied');
    expect(requestedUrls[0]).toContain('actor=viewer%40meridian.example');
    expect(requestedUrls[0]).toContain('target_type=incident');
    expect(requestedUrls[0]).toContain('start_date=2026-12-01');
    expect(requestedUrls[0]).toContain('end_date=2026-12-12');
    expect(requestedUrls[0]).toContain('ordering=created_at');
    expect(requestedUrls[0]).toContain('page_size=10');

    renderAuditLogsForOrg('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText('role.assigned')).toBeTruthy();
      expect(screen.getByText('incident.view_denied')).toBeTruthy();
      expect(screen.getByText('owner@meridian.example')).toBeTruthy();
      expect(screen.getByText('Showing 1-2 of 26 events')).toBeTruthy();
    });

    // Inspect metadata toggle for first entry
    const metadataButtons = screen.getAllByRole('button', { name: /Metadata/i });
    fireEvent.click(metadataButtons[0]);
    await waitFor(() => {
      expect(screen.getByText(/incident-commander/i)).toBeTruthy();
    });

    // Paginate to page 2
    fireEvent.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => {
      expect(screen.getByText('organization.created')).toBeTruthy();
      expect(screen.getByText('Page 2 of 2')).toBeTruthy();
    });

    // Apply outcome=denied filter (resets to page 1)
    fireEvent.change(screen.getByLabelText('Outcome'), { target: { value: 'denied' } });
    fireEvent.click(screen.getByRole('button', { name: /Apply Filters/i }));
    await waitFor(() => {
      expect(screen.getByText('incident.view_denied')).toBeTruthy();
      expect(screen.queryByText('role.assigned')).toBeNull();
    });
  });

  it('validates inverted date ranges locally and surfaces RBAC 403 errors without silent demo fallback', async () => {
    let attempt = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      attempt += 1;
      if (attempt === 1) {
        return makeJsonResponse(SAMPLE_PAGE_1);
      }
      return makeJsonResponse({ detail: 'Permission audit.view is required.' }, 403);
    });

    renderAuditLogsForOrg('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText('role.assigned')).toBeTruthy();
    });

    // Client-side date order check prevents broken API call
    fireEvent.change(screen.getByLabelText('Start Date'), { target: { value: '2026-12-12' } });
    fireEvent.change(screen.getByLabelText('End Date'), { target: { value: '2026-12-01' } });
    fireEvent.click(screen.getByRole('button', { name: /Apply Filters/i }));

    await waitFor(() => {
      expect(screen.getByText(/End date must be on or after start date/i)).toBeTruthy();
    });

    // Fix date order, refresh hits 403 -> shows LiveBackendErrorGate, never silent demo fallback
    fireEvent.click(screen.getByRole('button', { name: /Reset Filters/i }));
    fireEvent.click(screen.getByRole('button', { name: /Refresh/i }));

    await waitFor(() => {
      expect(screen.getByText(/Permission audit\.view is required/i)).toBeTruthy();
      expect(screen.queryByText(/Demo Sandbox audit events/i)).toBeNull();
    });

    // Explicit switch to Demo Sandbox renders demo notice
    fireEvent.click(screen.getAllByRole('button', { name: /Demo Sandbox/i })[0]);
    await waitFor(() => {
      expect(screen.getByText(/Demo Sandbox audit events/i)).toBeTruthy();
    });
  });

  it('supports target_id filtering, correlation trace quick-filter, and CSV/JSON audit export downloads', async () => {
    const requestedUrls: string[] = [];
    const originalCreateObjectURL = URL.createObjectURL;
    const originalRevokeObjectURL = URL.revokeObjectURL;
    const createObjectUrlMock = vi.fn(() => 'blob:mock-audit-export');
    const revokeObjectUrlMock = vi.fn();
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectUrlMock });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectUrlMock });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes('/audit-logs/export/') && url.includes('export_format=json')) {
        return makeJsonResponse({ count: 1, results: [SAMPLE_PAGE_1.results[1]] });
      }
      if (url.includes('/audit-logs/export/')) {
        return new Response('id,action\naudit-2,incident.view_denied\n', {
          status: 200,
          headers: { 'Content-Type': 'text/csv; charset=utf-8' },
        });
      }
      return makeJsonResponse(SAMPLE_PAGE_1);
    });

    try {
      renderAuditLogsForOrg('meridian-cloud');

      await waitFor(() => {
        expect(screen.getByText('role.assigned')).toBeTruthy();
      });

      // Filter by Target ID via form input
      fireEvent.change(screen.getByLabelText('Target ID'), {
        target: { value: '55555555-5555-5555-5555-555555555555' },
      });
      fireEvent.click(screen.getByRole('button', { name: /Apply Filters/i }));

      await waitFor(() => {
        expect(
          requestedUrls.some((u) =>
            u.includes('target_id=55555555-5555-5555-5555-555555555555')
          )
        ).toBe(true);
      });

      // Trigger CSV export with applied target_id filter
      fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }));
      await waitFor(() => {
        expect(
          requestedUrls.some(
            (u) =>
              u.includes('/audit-logs/export/') &&
              u.includes('export_format=csv') &&
              u.includes('target_id=55555555-5555-5555-5555-555555555555')
          )
        ).toBe(true);
        expect(createObjectUrlMock).toHaveBeenCalledTimes(1);
        expect(revokeObjectUrlMock).toHaveBeenCalledWith('blob:mock-audit-export');
      });

      // Quick-trace by correlation ID & trigger JSON export
      fireEvent.click(screen.getByText('corr:corr-deny-2'));
      await waitFor(() => {
        expect(requestedUrls.some((u) => u.includes('search=corr-deny-2'))).toBe(true);
      });

      fireEvent.click(screen.getByRole('button', { name: 'Export JSON' }));
      await waitFor(() => {
        expect(
          requestedUrls.some(
            (u) =>
              u.includes('/audit-logs/export/') &&
              u.includes('export_format=json') &&
              u.includes('search=corr-deny-2')
          )
        ).toBe(true);
        expect(createObjectUrlMock).toHaveBeenCalledTimes(2);
      });
    } finally {
      Object.defineProperty(URL, 'createObjectURL', {
        configurable: true,
        value: originalCreateObjectURL,
      });
      Object.defineProperty(URL, 'revokeObjectURL', {
        configurable: true,
        value: originalRevokeObjectURL,
      });
    }
  });
});
