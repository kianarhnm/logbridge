// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { OrgCompliancePage } from '../pages/organization/OrgCompliancePage';
import { SecurityOperationsConsole } from '../pages/organization/OrgSecurityOperationsPage';
import { STORAGE_KEYS } from '../services/storageService';

function renderAt(initialEntry: string, path: string, element: React.ReactElement) {
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path={path} element={element} />
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Final Audit Remediation — Honest Simulation Labeling & Compliance Dimensions', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    cleanup();
  });

  it('displays exact synthetic simulation disclaimer alongside SIMULATED LIVE on SecurityOperationsConsole', () => {
    renderAt('/security-demo', '/security-demo', <SecurityOperationsConsole isPublicDemo />);

    expect(
      screen.getByText('HyperShop Interactive SOC Simulation — Synthetic Data / No Production Access')
    ).toBeTruthy();
    expect(screen.getAllByText('SIMULATED LIVE').length).toBeGreaterThanOrEqual(1);
  });

  it('displays five separate verification dimensions, keeps AFTA UNVERIFIED, and exposes Export Audit Package', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ results: [] }), { status: 200 }))
    );
    renderAt(
      '/org/hypershop-demo/compliance',
      '/org/:orgSlug/compliance',
      <OrgCompliancePage />
    );

    fireEvent.click(screen.getByRole('button', { name: /Demo Sandbox/i }));

    expect(screen.getByRole('button', { name: /Export Audit Package/i })).toBeTruthy();
    expect(screen.getAllByText('Reference Verified').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('Requirement Mapping Reviewed').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('Product Implementation Verified').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('Org Control Effectiveness').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('External Certification').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('NOT_CLAIMED').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('UNVERIFIED').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Iranian AFTA Framework')).toBeTruthy();
  });
});
