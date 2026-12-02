/**
 * @vitest-environment jsdom
 */
import React from 'react';
import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { AppRoutes } from '../app/router';
import { STORAGE_KEYS } from '../services/storageService';

function renderAtRoute(initialRoute: string, accountId?: string, lang: 'fa' | 'en' = 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
  if (accountId) {
    localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, accountId);
  }
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialRoute]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('LogBridge Phase 2 Multi-Environment Integration', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  afterEach(() => {
    cleanup();
  });

  it('renders LandingPage with 6 canonical modules and sets LTR for EN', async () => {
    renderAtRoute('/', undefined, 'en');
    await waitFor(() => {
      expect(screen.getByText(/Six Canonical Monitoring Modules/i)).toBeTruthy();
    });
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    expect(screen.getAllByText(/Security/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Storage & Backup/i).length).toBeGreaterThan(0);
  });

  it('sets RTL attribute on html when language is Persian (FA)', async () => {
    renderAtRoute('/features', undefined, 'fa');
    await waitFor(() => {
      expect(screen.getByText(/ویژگی‌های هسته/i)).toBeTruthy();
    });
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(document.documentElement.getAttribute('lang')).toBe('fa');
  });

  it('blocks a pure Expert account from entering Organization Console or Platform Admin (403)', async () => {
    renderAtRoute('/org/hypershop/overview', 'acc-expert-pure', 'en');
    await waitFor(() => {
      expect(screen.getByText(/403 \/\/ ACCESS RESTRICTED/i)).toBeTruthy();
    });

    cleanup();
    renderAtRoute('/admin', 'acc-expert-pure', 'en');
    await waitFor(() => {
      expect(screen.getByText(/403 \/\/ ACCESS RESTRICTED/i)).toBeTruthy();
    });
  });

  it('blocks Platform Admin from Organization Console when no active Support Session exists', async () => {
    renderAtRoute('/org/hypershop/overview', 'acc-platform-admin', 'en');
    await waitFor(() => {
      expect(screen.getByText(/403 \/\/ ACCESS RESTRICTED/i)).toBeTruthy();
    });
  });

  it('enforces module-level access inside Organization Console for Security Operator', async () => {
    renderAtRoute('/org/hypershop/monitoring/database', 'acc-sec-op', 'en');
    await waitFor(() => {
      expect(screen.getByText(/Module Access Restricted by Organization RBAC/i)).toBeTruthy();
    });
  });

  it('invalidates prior approval when an Organization edits a sanitized artifact', async () => {
    renderAtRoute('/org/hypershop/sanitization', 'acc-dual-owner', 'en');
    await waitFor(() => {
      expect(screen.getByText(/Privacy & Sanitization Approval Center/i)).toBeTruthy();
    });

    const editBtn = screen.getByRole('button', { name: /Save Edit \(Invalidates Approval\)/i });
    fireEvent.click(editBtn);

    await waitFor(() => {
      expect(screen.getByText(/INVALIDATED \(NEEDS RE-APPROVAL\)/i)).toBeTruthy();
    });
  });

  it('shows Verification Pending lock for pending expert acc-expert-pending', async () => {
    renderAtRoute('/expert', 'acc-expert-pending', 'en');
    await waitFor(() => {
      expect(screen.getByText(/Proposal submission locked/i)).toBeTruthy();
    });
  });

  it('toggles Light/Dark theme class on html root cleanly', async () => {
    renderAtRoute('/', undefined, 'en');
    await waitFor(() => {
      expect(screen.getByText(/Six Canonical Monitoring Modules/i)).toBeTruthy();
    });
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    const themeToggle = screen.getByRole('button', { name: /Dark Mode|Light Mode|تاریک|روشن/i });
    fireEvent.click(themeToggle);
    await waitFor(() => {
      expect(document.documentElement.classList.contains('dark')).toBe(true);
    });
  });

  it('renders 6 progressive-disclosure tabs on OrgIncidentDetailPage and allows inline Privacy & Approval inspection', async () => {
    renderAtRoute('/org/hypershop/incidents/inc-ecom-101', 'acc-dual-owner', 'en');
    await waitFor(() => {
      expect(screen.getByText(/PostgreSQL Connection Pool Exhaustion/i)).toBeTruthy();
    });

    const privacyTab = screen.getByRole('button', { name: /Privacy & Approval/i });
    const collabTab = screen.getByRole('button', { name: /Expert Collaboration/i });
    expect(privacyTab).toBeTruthy();
    expect(collabTab).toBeTruthy();

    fireEvent.click(privacyTab);
    await waitFor(() => {
      expect(screen.getByText(/Open Full Sanitization Center/i)).toBeTruthy();
    });

    fireEvent.click(collabTab);
    await waitFor(() => {
      expect(screen.getByText(/Recommended Verified Experts/i)).toBeTruthy();
    });
  });

  it('excludes already-assigned requests (selectedProposalId) from ExpertOpportunitiesPage', async () => {
    renderAtRoute('/expert/opportunities', 'acc-expert-pure', 'en');
    await waitFor(() => {
      expect(screen.getByText(/Approved Sanitized Opportunities/i)).toBeTruthy();
    });
    expect(screen.queryByText(/REQ-8821/i)).toBeNull();
    expect(screen.getByText(/REQ-8819/i)).toBeTruthy();
  });
});
