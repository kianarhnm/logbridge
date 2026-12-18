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
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { STORAGE_KEYS } from '../services/storageService';
import { LiveOrgChangesConsole } from '../components/changes/LiveOrgChangesConsole';
import {
  getIngestionSourceLabel,
  safeExternalHttpUrl,
  type ChangeDetailDto,
  type ChangeSummaryDto,
} from '../services/changeImpactApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const WEBHOOK_SUMMARY: ChangeSummaryDto = {
  id: 'chg-wh-1',
  title: 'Deployment: billing-api (v2.4.0)',
  change_type: 'deployment',
  status: 'completed',
  environment_type: 'production',
  started_at: '2026-12-18T10:00:00Z',
  completed_at: '2026-12-18T10:02:00Z',
  rolled_back_at: null,
  initiator: null,
  initiator_membership_id: null,
  initiator_label: 'release-bot',
  release_identifier: 'v2.4.0',
  ingestion_source: 'webhook',
  verification_status: 'verified',
  provider: 'github_actions',
  external_event_id: 'gha-run-9001',
  commit_sha: 'a1b2c3d4e5f60718293a',
  deployment_url: 'https://github.com/acme/billing/actions/runs/9001',
  event_timestamp: '2026-12-18T10:00:05Z',
  ingested_at: '2026-12-18T10:00:07Z',
  affected_services: [
    {
      id: 'as-1',
      service_id: 'svc-1',
      service_name: 'Billing API',
      service_slug: 'billing-api',
      environment_id: 'env-1',
      environment_name: 'Production',
      environment_slug: 'production',
      environment_type: 'production',
    },
  ],
  hidden_services_count: 0,
  linked_incidents_count: 0,
  analyses_count: 0,
  latest_analysis: null,
  created_at: '2026-12-18T10:00:07Z',
  updated_at: '2026-12-18T10:00:07Z',
};

const MANUAL_SUMMARY: ChangeSummaryDto = {
  ...WEBHOOK_SUMMARY,
  id: 'chg-man-1',
  title: 'Manual flag update',
  change_type: 'configuration',
  ingestion_source: 'manual',
  verification_status: 'manual',
  provider: '',
  external_event_id: '',
  commit_sha: '',
  deployment_url: '',
  event_timestamp: null,
  ingested_at: null,
  release_identifier: '',
};

const WEBHOOK_DETAIL: ChangeDetailDto = {
  ...WEBHOOK_SUMMARY,
  description: 'Automated rollout triggered from main.',
  rollback_plan: '',
  rollback_reference: '',
  metadata: { workflow: 'prod-deploy' },
  created_by: { id: 'usr-1', email: 'owner@acme.example' },
  updated_by: null,
  linked_incidents: [],
  latest_analysis: null,
  analysis_history: [],
  capabilities: { can_update: true, can_analyze: true, can_link_incident: true },
};

const OWNER_AUTH_ME = {
  organization: { id: 'org-1', slug: 'acme-prod', name: 'Acme Prod', status: 'active' },
  membership: { id: 'mem-1', status: 'active', is_owner: true },
  is_owner: true,
  effective_permissions: ['change.view', 'change.create', 'change.update', 'change.analyze'],
};

function renderConsole(initialEntry = '/org/acme-prod/changes', lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/org/:orgSlug/changes" element={<LiveOrgChangesConsole orgSlug="acme-prod" />} />
              <Route
                path="/org/:orgSlug/changes/:changeId"
                element={<LiveOrgChangesConsole orgSlug="acme-prod" initialChangeId="chg-wh-1" />}
              />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 4.8 CI/CD Change Ingestion UI & helpers', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('validates external deployment URLs strictly', () => {
    expect(safeExternalHttpUrl('https://github.com/acme/repo/actions/runs/1')).toBe(
      'https://github.com/acme/repo/actions/runs/1'
    );
    expect(safeExternalHttpUrl('http://ci.internal.local/job/12')).toBe(
      'http://ci.internal.local/job/12'
    );
    expect(safeExternalHttpUrl('javascript:alert(1)')).toBeNull();
    expect(safeExternalHttpUrl('data:text/html,<script>alert(1)</script>')).toBeNull();
    expect(safeExternalHttpUrl('ftp://files.example.com/a')).toBeNull();
    expect(safeExternalHttpUrl('//evil.example/run')).toBeNull();
    expect(safeExternalHttpUrl('https://user:pass@example.com/run')).toBeNull();
    expect(safeExternalHttpUrl('')).toBeNull();
    expect(safeExternalHttpUrl(null)).toBeNull();
    expect(safeExternalHttpUrl('not a url')).toBeNull();
  });

  it('formats bilingual ingestion source labels', () => {
    const en = (_fa: string, text: string) => text;
    expect(getIngestionSourceLabel('webhook', en, 'verified')).toBe('Webhook (Verified)');
    expect(getIngestionSourceLabel('webhook', en)).toBe('CI/CD Webhook');
    expect(getIngestionSourceLabel('manual', en)).toBe('Manual');
    expect(getIngestionSourceLabel(undefined, en)).toBe('Manual');
  });

  it('renders provenance badges, metadata card, safe link, and forwards ingestion_source filter', async () => {
    const listUrls: string[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/authorization/me/')) return makeJsonResponse(OWNER_AUTH_ME);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/members/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/')) return makeJsonResponse({ count: 0, results: [] });
      if (url.includes('/changes/chg-wh-1/')) return makeJsonResponse(WEBHOOK_DETAIL);
      if (url.includes('/changes/')) {
        listUrls.push(url);
        if (url.includes('ingestion_source=webhook')) {
          return makeJsonResponse({ count: 1, next: null, previous: null, results: [WEBHOOK_SUMMARY] });
        }
        return makeJsonResponse({
          count: 2,
          next: null,
          previous: null,
          results: [WEBHOOK_SUMMARY, MANUAL_SUMMARY],
        });
      }
      return makeJsonResponse({});
    });

    renderConsole();

    const listAside = await screen.findByLabelText('Change events list');
    expect(within(listAside).getByText('Webhook (Verified)')).toBeTruthy();
    expect(within(listAside).getByText('Manual')).toBeTruthy();
    expect(within(listAside).getByText('github_actions')).toBeTruthy();
    expect(within(listAside).getByText('a1b2c3d')).toBeTruthy();

    const provenanceCard = await screen.findByLabelText('Ingestion & Provenance');
    expect(within(provenanceCard).getByText('github_actions')).toBeTruthy();
    expect(within(provenanceCard).getByText('gha-run-9001')).toBeTruthy();
    expect(within(provenanceCard).getByText('a1b2c3d4e5f60718293a')).toBeTruthy();
    expect(within(provenanceCard).getByText(/10:00:05 UTC/)).toBeTruthy();
    expect(within(provenanceCard).getByText(/10:00:07 UTC/)).toBeTruthy();

    const link = within(provenanceCard).getByRole('link');
    expect(link.getAttribute('href')).toBe('https://github.com/acme/billing/actions/runs/9001');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');

    // Filter by ingestion_source=webhook
    const sourceSelect = screen.getByLabelText('Filter by ingestion source');
    fireEvent.change(sourceSelect, { target: { value: 'webhook' } });
    await waitFor(() => {
      expect(listUrls.some((u) => u.includes('ingestion_source=webhook'))).toBe(true);
    });
  });

  it('suppresses clickable deployment link when deployment_url uses an unsafe scheme', async () => {
    const unsafeDetail: ChangeDetailDto = {
      ...WEBHOOK_DETAIL,
      deployment_url: 'javascript:alert(1)',
    };
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/authorization/me/')) return makeJsonResponse(OWNER_AUTH_ME);
      if (url.includes('/services/')) return makeJsonResponse({ results: [] });
      if (url.includes('/members/')) return makeJsonResponse({ results: [] });
      if (url.includes('/incidents/')) return makeJsonResponse({ count: 0, results: [] });
      if (url.includes('/changes/chg-wh-1/')) return makeJsonResponse(unsafeDetail);
      if (url.includes('/changes/')) {
        return makeJsonResponse({ count: 1, next: null, previous: null, results: [WEBHOOK_SUMMARY] });
      }
      return makeJsonResponse({});
    });

    renderConsole('/org/acme-prod/changes/chg-wh-1');

    const provenanceCard = await screen.findByLabelText('Ingestion & Provenance');
    expect(within(provenanceCard).queryByRole('link')).toBeNull();
    expect(provenanceCard.innerHTML).not.toContain('javascript:');
  });
});
