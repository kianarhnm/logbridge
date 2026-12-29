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
import { OrgBillingPage } from '../pages/organization/OrgKnowledgeAndGovernancePages';
import {
  getOrganizationUsage,
  listAuthorizationAuditLogs,
} from '../services/governanceApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderBillingForOrg(slug = 'meridian-cloud') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[`/org/${slug}/billing`]}>
            <Routes>
              <Route path="/org/:orgSlug/billing" element={<OrgBillingPage />} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

const SAMPLE_USAGE_30D = {
  generated_at: '2026-12-11T09:00:00Z',
  window_days: 30,
  organization: {
    id: '11111111-1111-1111-1111-111111111111',
    slug: 'meridian-cloud',
    name: 'Meridian Cloud',
    status: 'active',
    is_operational: true,
  },
  workspace: {
    active_members: 14,
    suspended_members: 1,
    pending_invitations: 2,
    departments: 3,
    teams: 5,
    custom_roles: 2,
  },
  infrastructure: {
    active_services: 9,
    archived_services: 1,
    total_environments: 18,
    restricted_environments: 6,
    active_monitoring_modules: 4,
    active_service_dependencies: 11,
    active_integrations: 5,
    failing_integrations: 0,
    active_ingestion_credentials: 7,
    active_otlp_credentials: 3,
  },
  telemetry_volume: {
    raw_records_24h: 120,
    raw_records_window: 3450,
    processed_records_window: 3400,
    duplicate_records_window: 42,
    failed_records_window: 8,
    payload_bytes_24h: 204800,
    payload_bytes_window: 5242880,
    log_events_window: 3100,
    metric_series_total: 48,
    metric_points_window: 9600,
  },
  operations: {
    active_alert_rules: 16,
    alerts_window: 27,
    open_alerts: 3,
    open_incidents: 2,
    resolved_or_closed_incidents_window: 19,
    active_slos: 6,
  },
  collaboration_and_knowledge: {
    active_collaborations: 2,
    completed_collaborations_window: 7,
    active_expert_grants: 2,
    overdue_expert_grants: 0,
    approved_evidence_shares_window: 12,
    published_knowledge_articles: 15,
    public_knowledge_articles: 4,
  },
  governance_and_audit: {
    active_service_access_grants: 18,
    active_environment_access_grants: 9,
    active_support_sessions: 1,
    audit_access_granted: true,
    audit_events_24h: 34,
    denied_events_24h: 2,
    denied_events_window: 5,
    recent_denied_actions: [
      {
        id: 'audit-denied-1',
        action: 'incident.view_denied',
        target_type: 'incident',
        outcome: 'denied',
        correlation_id: 'corr-usage-99',
        created_at: '2026-12-11T08:45:00Z',
      },
    ],
  },
};

describe('Phase 4 Organization Usage Visibility & Governance Integration', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('calls /usage/?window_days=... and /audit-logs/?outcome=... cleanly and renders live usage metrics', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/v1/organizations/meridian-cloud/usage/?window_days=7')) {
        return makeJsonResponse({
          usage: {
            ...SAMPLE_USAGE_30D,
            window_days: 7,
            telemetry_volume: { ...SAMPLE_USAGE_30D.telemetry_volume, raw_records_window: 777 },
          },
        });
      }
      if (url.includes('/api/v1/organizations/meridian-cloud/usage/?window_days=90')) {
        return makeJsonResponse({
          usage: {
            ...SAMPLE_USAGE_30D,
            window_days: 90,
            telemetry_volume: { ...SAMPLE_USAGE_30D.telemetry_volume, raw_records_window: 9090 },
          },
        });
      }
      if (url.includes('/api/v1/organizations/meridian-cloud/usage/?window_days=30')) {
        return makeJsonResponse({ usage: SAMPLE_USAGE_30D });
      }
      if (url.includes('/api/v1/organizations/meridian-cloud/audit-logs/?outcome=denied&action=incident')) {
        return makeJsonResponse({ results: [] });
      }
      return makeJsonResponse({ detail: 'Not found' }, 404);
    });

    const usage30 = await getOrganizationUsage('meridian-cloud', 30, {
      apiBaseUrl: 'https://api.example.test',
      bearerToken: 'token-abc',
    });
    expect(usage30.telemetry_volume.raw_records_window).toBe(3450);

    await listAuthorizationAuditLogs(
      'meridian-cloud',
      { apiBaseUrl: 'https://api.example.test', bearerToken: 'token-abc' },
      { outcome: 'denied', action: 'incident' }
    );
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    renderBillingForOrg('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText('3450')).toBeTruthy();
      expect(screen.getByText(/5\.00 MB \(120 in 24h · 200\.0 KB\)/)).toBeTruthy();
      expect(screen.getByText(/1 suspended/i)).toBeTruthy();
      expect(screen.getByText(/1 archived/i)).toBeTruthy();
      expect(screen.getByText(/11 deps/i)).toBeTruthy();
      expect(screen.getByText(/3 OTLP/i)).toBeTruthy();
      expect(screen.getByText(/3400 processed/i)).toBeTruthy();
      expect(screen.getByText(/42 duplicates/i)).toBeTruthy();
      expect(screen.getByText(/48 metric series/i)).toBeTruthy();
      expect(screen.getByText(/19 resolved\/closed/i)).toBeTruthy();
      expect(screen.getByText(/16 rules/i)).toBeTruthy();
      expect(screen.getByText(/2 active collabs/i)).toBeTruthy();
      expect(screen.getByText(/7 completed/i)).toBeTruthy();
      expect(screen.getByText('15 / 4')).toBeTruthy();
      expect(screen.getByText(/5 denied \(30d\)/i)).toBeTruthy();
      expect(screen.getByRole('link', { name: /Full Audit Trail/i })).toBeTruthy();
      expect(screen.getByText(/incident\.view_denied/i)).toBeTruthy();
    });

    // Switch rolling window to 7d and 90d
    fireEvent.click(screen.getByRole('button', { name: '7d' }));
    await waitFor(() => {
      expect(screen.getByText('777')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '90d' }));
    await waitFor(() => {
      expect(screen.getByText('9090')).toBeTruthy();
    });

    // Explicitly switch to Demo Billing Sandbox
    fireEvent.click(screen.getByRole('button', { name: /Demo Sandbox/i }));
    await waitFor(() => {
      expect(screen.getByText(/Simulated subscription controls/i)).toBeTruthy();
    });
  });

  it('shows restricted audit notice when audit_access_granted=false and handles 403/404/500/503 errors without silent demo fallback', async () => {
    let attempt = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      attempt += 1;
      if (attempt === 1) {
        return makeJsonResponse({ detail: 'Permission organization.view is required.' }, 403);
      }
      if (attempt === 2) {
        return makeJsonResponse({ detail: 'Organization not found.' }, 404);
      }
      if (attempt === 3) {
        return makeJsonResponse({ detail: 'Internal server error' }, 500);
      }
      if (attempt === 4) {
        return makeJsonResponse({ detail: 'Backend temporarily unavailable' }, 503);
      }
      return makeJsonResponse({
        usage: {
          ...SAMPLE_USAGE_30D,
          governance_and_audit: {
            ...SAMPLE_USAGE_30D.governance_and_audit,
            audit_access_granted: false,
            audit_events_24h: null,
            denied_events_24h: null,
            denied_events_window: null,
            recent_denied_actions: [],
          },
        },
      });
    });

    renderBillingForOrg('meridian-cloud');

    await waitFor(() => {
      expect(screen.getByText(/Permission organization\.view is required/i)).toBeTruthy();
      expect(screen.queryByText(/Simulated subscription controls/i)).toBeNull();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Organization not found/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Internal server error/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Backend temporarily unavailable/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Audit Visibility Restricted/i)).toBeTruthy();
      expect(screen.queryByRole('link', { name: /Full Audit Trail/i })).toBeNull();
      expect(screen.queryByText(/Simulated subscription controls/i)).toBeNull();
    });
  });
});
