/**
 * @vitest-environment jsdom
 */
import React, { Suspense } from 'react';
import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { AppRoutes, lazyWithRetry } from '../app/router';
import { HeroPipelineAnimation } from '../components/explanation/HeroPipelineAnimation';
import { ConceptualArchitectureDiagram } from '../components/explanation/ConceptualArchitectureDiagram';
import { LandingPage } from '../pages/public/LandingPage';
import { STORAGE_KEYS } from '../services/storageService';

function renderLanding(lang: 'fa' | 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={['/']}>
            <LandingPage />
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Landing Page Operational Flow & Architecture Redesign', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  afterEach(() => {
    cleanup();
  });

  it('HeroPipelineAnimation displays all 6 ordered stages without fake telemetry overlays', () => {
    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    const { container } = render(
      <UiPreferencesProvider>
        <HeroPipelineAnimation />
      </UiPreferencesProvider>
    );

    const expectedStages = [
      'Data Sources',
      'Telemetry Ingestion',
      'Detection & Analysis',
      'Incident Correlation & RCA',
      'Human Review & Expert Collaboration',
      'Resolution & Knowledge Capture',
    ];
    for (const label of expectedStages) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }

    // Ensure removed fake metrics and overlays do not appear
    const fullText = container.textContent || '';
    expect(fullText).not.toMatch(/SIMULATED STREAM|EVT-9842|4\.8k logs\/s|NORMALIZED/i);

    // Interactive stage selection & Pause Flow toggle
    const pauseBtn = screen.getByRole('button', { name: /Pause Flow/i });
    fireEvent.click(pauseBtn);
    expect(screen.getByRole('button', { name: /Resume Flow/i })).toBeTruthy();

    const correlationBtn = screen.getByRole('button', { name: /Incident Correlation & RCA/i });
    fireEvent.click(correlationBtn);
    expect(screen.getByText(/dependency topology and root-cause candidates/i)).toBeTruthy();
  });

  it('HeroPipelineAnimation supports reduced-motion media query gracefully', () => {
    const originalMatchMedia = window.matchMedia;
    window.matchMedia = ((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    })) as typeof window.matchMedia;

    try {
      localStorage.setItem(STORAGE_KEYS.LANG, 'en');
      const { container } = render(
        <UiPreferencesProvider>
          <HeroPipelineAnimation />
        </UiPreferencesProvider>
      );
      expect(screen.getByRole('button', { name: /Static \(Reduced Motion\)/i })).toBeTruthy();
      expect(container.querySelectorAll('animateMotion').length).toBe(0);
    } finally {
      window.matchMedia = originalMatchMedia;
    }
  });

  it('ConceptualArchitectureDiagram renders 3 distinct zones, all 12 stages, and Stage 9 Decision Gate without animate-pulse', () => {
    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    const { container } = render(
      <UiPreferencesProvider>
        <ConceptualArchitectureDiagram />
      </UiPreferencesProvider>
    );

    expect(screen.getByText(/Zone A — Organization Private Zone/i)).toBeTruthy();
    expect(screen.getByText(/Zone B — Security & Approval Boundary/i)).toBeTruthy();
    expect(screen.getByText(/Zone C — Collaboration & Knowledge Zone/i)).toBeTruthy();

    const stages = [
      '1. Org Sources',
      '2. Log Ingestion',
      '3. Classification',
      '4. Event Analysis',
      '5. Policy Engine',
      '6. Incident Triage',
      '7. Alert Review',
      '8. Secure Preparation',
      '9. Org Approval',
      '10. Expert Matching',
      '11. Collaboration Room',
      '12. Resolution Archival',
    ];
    for (const st of stages) {
      expect(screen.getAllByText(st).length).toBeGreaterThan(0);
    }

    // Explicit Stage 9 Decision Gate semantics: Approver & Approved Artifact
    expect(screen.getByText(/Decision Gate/i)).toBeTruthy();
    expect(screen.getByText(/Organization Admin \/ Privacy Reviewer/i)).toBeTruthy();
    expect(screen.getByText(/Versioned Sanitized Evidence Digest/i)).toBeTruthy();

    // No decorative animate-pulse dot
    expect(container.querySelector('.animate-pulse')).toBeNull();

    // Selecting a stage updates the contextual inspector without opening a stacked box below
    const stage12Btn = screen.getByRole('button', { name: /12\. Resolution Archival/i });
    fireEvent.click(stage12Btn);
    expect(screen.getByText(/Stage 12 \/ 12/i)).toBeTruthy();
  });

  it('LandingPage renders bilingual EN (LTR) and FA (RTL) with precise Human Approval terminology and primary CTAs', async () => {
    renderLanding('fa');
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    expect(screen.getAllByText(/تأیید انسانی/).length).toBeGreaterThan(0);
    expect(screen.getByText(/منطقه A — منطقه خصوصی سازمان/)).toBeTruthy();

    cleanup();

    renderLanding('en');
    await waitFor(() => {
      expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    });
    expect(screen.getByRole('link', { name: /Explore Security Operations Demo/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Open Interactive Demo/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Create Org Workspace/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Apply as Expert/i })).toBeTruthy();
  });

  it('AppRoutes renders `/` LandingPage eagerly without a dynamic module fallback', () => {
    localStorage.setItem(STORAGE_KEYS.LANG, 'en');
    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <MemoryRouter initialEntries={['/']}>
              <AppRoutes />
            </MemoryRouter>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    expect(screen.queryByText(/Loading LogBridge Environment/i)).toBeNull();
    expect(screen.getByText(/Six Canonical Monitoring Modules/i)).toBeTruthy();
  });

  it('lazyWithRetry recovers after a transient dynamic module fetch error', async () => {
    let attempts = 0;
    const RecoveredView: React.FC = () => <div>Recovered Lazy Module</div>;
    const LazyComponent = lazyWithRetry(async () => {
      attempts += 1;
      if (attempts === 1) {
        throw new TypeError('Failed to fetch dynamically imported module: /src/pages/public/LandingPage.tsx');
      }
      return { default: RecoveredView };
    }, 2);

    render(
      <Suspense fallback={<div>Loading...</div>}>
        <LazyComponent />
      </Suspense>
    );

    await waitFor(() => {
      expect(screen.getByText('Recovered Lazy Module')).toBeTruthy();
    });
    expect(attempts).toBe(2);
  });
});
