// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { STORAGE_KEYS } from '../services/storageService';
import { HYPERSHOP_REMEDIATION_ACTIONS } from '../data/socDemoScenarioData';
import {
  INITIAL_SOC_DEMO_STATE,
  TOTAL_SOC_DEMO_STEPS,
  advanceSocStep,
  approveDemoAction,
  jumpToSocStep,
  resetSocDemoState,
  runSimulatedRemediation,
  stepBackSoc,
  verifySimulatedAction,
} from '../services/socDemoRunnerService';
import { PublicSecurityDemoPage } from '../pages/organization/OrgSecurityOperationsPage';
import { LandingPage } from '../pages/public/LandingPage';

function renderWithRouter(ui: React.ReactElement, route = '/') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </UiPreferencesProvider>
  );
}

describe('Stage 5H — SOC Demo Runner Deterministic State Machine', () => {
  it('advances, steps back, jumps, clamps, and resets deterministically', () => {
    let state = resetSocDemoState();
    expect(state.currentStep).toBe(1);
    expect(TOTAL_SOC_DEMO_STEPS).toBe(14);

    state = advanceSocStep(state);
    expect(state.currentStep).toBe(2);

    state = stepBackSoc(state);
    expect(state.currentStep).toBe(1);
    expect(stepBackSoc(state).currentStep).toBe(1);

    state = jumpToSocStep(state, 99);
    expect(state.currentStep).toBe(14);

    state = jumpToSocStep(state, 0);
    expect(state.currentStep).toBe(1);

    state = resetSocDemoState();
    expect(state.currentStep).toBe(1);
    expect(state.approvedActionIds).toEqual([]);
    expect(state.simulatedActionIds).toEqual([]);
    expect(state.verifiedActionIds).toEqual([]);
  });

  it('enforces SoD, unconditional Tier 5 block, dry-run only simulation, and verification', () => {
    const tier3 = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.actionTier === 3)!;
    const tier5 = HYPERSHOP_REMEDIATION_ACTIONS.find((a) => a.actionTier === 5)!;
    expect(tier3).toBeDefined();
    expect(tier5).toBeDefined();

    let state = resetSocDemoState();

    // Tier 5 cannot be approved or simulated even by independent actor.
    const t5Approve = approveDemoAction(state, tier5, 'usr-independent-l3', 'Independent L3');
    expect(t5Approve.ok).toBe(false);
    expect(t5Approve.message.toLowerCase()).toContain('tier 5');
    expect(runSimulatedRemediation(t5Approve.state, tier5, 'Independent L3').ok).toBe(false);

    // Self-approval fails SoD.
    const selfApprove = approveDemoAction(t5Approve.state, tier3, tier3.requesterId, 'Self Requester');
    expect(selfApprove.ok).toBe(false);
    expect(selfApprove.message.toLowerCase()).toContain('separation of duties');

    // Tier 3 simulation blocked before independent approval.
    expect(runSimulatedRemediation(selfApprove.state, tier3, 'Operator').ok).toBe(false);

    // Independent approval succeeds and unlocks dry-run simulation.
    const approved = approveDemoAction(selfApprove.state, tier3, 'usr-independent-approver', 'Sara Rahimi');
    expect(approved.ok).toBe(true);
    expect(approved.state.approvedActionIds).toContain(tier3.id);

    const sim = runSimulatedRemediation(approved.state, tier3, 'Operator');
    expect(sim.ok).toBe(true);
    expect(sim.message).toContain('dry_run_completed');
    expect(sim.state.simulatedActionIds).toContain(tier3.id);

    // Verification requires simulation first and records verifier.
    expect(verifySimulatedAction(INITIAL_SOC_DEMO_STATE, tier3, 'Verifier').ok).toBe(false);
    const verified = verifySimulatedAction(sim.state, tier3, 'Neda Shams');
    expect(verified.ok).toBe(true);
    expect(verified.state.verifiedActionIds).toContain(tier3.id);
  });
});

describe('Stage 5H — Public Security Operations Demo UI', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
  });

  it('renders SIMULATED LIVE notice and switches across all operational tabs', () => {
    renderWithRouter(<PublicSecurityDemoPage />, '/security-demo');

    expect(screen.getAllByText(/SIMULATED LIVE/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/HyperShop E-Commerce Cloud/i)).toBeTruthy();

    // Event Explorer
    fireEvent.click(screen.getByRole('button', { name: 'Event Explorer' }));
    const searchInput = screen.getByRole('searchbox', { name: 'Search events' });
    fireEvent.change(searchInput, { target: { value: 'non-matching-token-xyz' } });
    fireEvent.change(searchInput, { target: { value: '' } });

    // Investigation disclaimers
    fireEvent.click(screen.getByRole('button', { name: 'Investigation' }));
    expect(screen.getByText(/NOT proven causation/i)).toBeTruthy();
    expect(screen.getByText(/grants zero action authorization/i)).toBeTruthy();

    // Policy & Compliance Center
    fireEvent.click(screen.getByRole('button', { name: 'Policy & Compliance' }));
    expect(screen.getAllByText(/ISO\/IEC 27001:2022/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/ISO\/IEC 27035/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/NIST SP 800-61 Rev\. 3/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/EU GDPR/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/UNVERIFIED/i).length).toBeGreaterThanOrEqual(1);

    // Response Governance (SoD + Tier 5 block)
    fireEvent.click(screen.getByRole('button', { name: 'Response Governance' }));
    expect(screen.getAllByText(/Tier 5/i).length).toBeGreaterThanOrEqual(1);

    // Expert Collaboration
    fireEvent.click(screen.getByRole('button', { name: 'Expert Collaboration' }));
    expect(screen.getAllByText(/Expert/i).length).toBeGreaterThanOrEqual(1);
  });
});

describe('Stage 5H — Public Landing Page Honesty & CTA', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
  });

  it('links primary hero CTA to /security-demo and displays honest framework & capability statuses', () => {
    renderWithRouter(<LandingPage />, '/');

    const cta = screen.getByRole('link', { name: /Explore Security Operations Demo/i });
    expect(cta.getAttribute('href')).toBe('/security-demo');

    expect(screen.getByText('Canonical Framework Registry')).toBeTruthy();
    expect(screen.getByText('Product Capability Status')).toBeTruthy();
    expect(screen.getAllByText(/UNVERIFIED/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/NOT certified by ISO, NIST, or AFTA/i).length).toBeGreaterThanOrEqual(1);
  });
});
