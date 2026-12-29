// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PlatformStoreProvider, usePlatformStore } from '../context/PlatformStoreContext';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import {
  ASSESSMENT_CHECKLIST_71,
  EXECUTABLE_SCENARIOS,
  PHASE2_BMC_BLOCKS,
  PHASE2_COMPETITORS,
  PHASE2_INTERMEDIARY_FUNCTIONS,
  PHASE3_AIDA_FUNNEL,
  PHASE3_PERSONAS,
  getRubricCounts,
} from '../data/ecommerceDossierData';
import { PublicLayout } from '../layouts/PublicLayout';
import { BusinessDossierPage } from '../pages/public/BusinessDossierPage';
import { LandingPage } from '../pages/public/LandingPage';
import { STORAGE_KEYS } from '../services/storageService';

function renderAt(initialEntry: string) {
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route element={<PublicLayout />}>
                <Route path="/" element={<LandingPage />} />
                <Route path="/dossier" element={<BusinessDossierPage />} />
                <Route path="/dossier/:phaseSlug" element={<BusinessDossierPage />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('University of Yazd 4-Phase E-Commerce Project (71 Assessment Components)', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  });

  afterEach(() => {
    cleanup();
  });

  it('maintains exact 71 unique assessment components (16 + 19 + 18 + 18) with valid statuses', () => {
    const counts = getRubricCounts(ASSESSMENT_CHECKLIST_71);
    expect(counts.total).toBe(71);
    expect(counts.byPhase[1].total).toBe(16);
    expect(counts.byPhase[2].total).toBe(19);
    expect(counts.byPhase[3].total).toBe(18);
    expect(counts.byPhase[4].total).toBe(18);

    const ids = ASSESSMENT_CHECKLIST_71.map((i) => i.id);
    expect(new Set(ids).size).toBe(71);

    const validStatuses = new Set([
      'implemented_verified',
      'implemented_pending',
      'partial',
      'not_implemented',
      'blocked_external',
    ]);
    for (const item of ASSESSMENT_CHECKLIST_71) {
      expect(validStatuses.has(item.status)).toBe(true);
      expect(item.title.en.trim().length).toBeGreaterThan(3);
      expect(item.title.fa.trim().length).toBeGreaterThan(3);
    }

    // Core structural completeness assertions
    expect(PHASE2_INTERMEDIARY_FUNCTIONS).toHaveLength(4);
    expect(PHASE2_BMC_BLOCKS).toHaveLength(9);
    expect(PHASE2_COMPETITORS.length).toBeGreaterThanOrEqual(7);
    expect(PHASE2_COMPETITORS.every((c) => !c.name.includes(' / '))).toBe(true);
    const classifications = new Set(PHASE2_COMPETITORS.map((c) => c.classification));
    expect(classifications.has('direct')).toBe(true);
    expect(classifications.has('indirect')).toBe(true);
    expect(classifications.has('substitute')).toBe(true);
    expect(PHASE3_PERSONAS.length).toBeGreaterThanOrEqual(2);
    expect(PHASE3_AIDA_FUNNEL).toHaveLength(4);
    expect(EXECUTABLE_SCENARIOS).toHaveLength(10);
  });

  it('exposes dual navigation paths (Business Dossier & MVP) from Landing Page and Public Header', () => {
    renderAt('/');
    expect(screen.getAllByRole('link', { name: /Business Dossier/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('link', { name: /Explore Security Operations Demo/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Open Interactive Demo/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /4-Phase Dossier & Rubric/i })).toBeTruthy();
  });

  it('renders Phase 1, Phase 2 (with live calculator), Phase 3 (with live sanitization), and Phase 4 directly', () => {
    const p1 = renderAt('/dossier/phase-1');
    expect(screen.getByText(/1\. Problem Discovery & Market Gap/i)).toBeTruthy();
    expect(screen.getByText(/All 8 Questions/i)).toBeTruthy();
    expect(screen.getByText(/Online Activities/i)).toBeTruthy();
    expect(screen.getByText(/Offline Activities/i)).toBeTruthy();
    p1.unmount();

    const p2 = renderAt('/dossier/phase-2');
    expect(screen.getByText(/Four Intermediary Functions/i)).toBeTruthy();
    expect(screen.getByText(/Nine-Block Business Model Canvas/i)).toBeTruthy();
    expect(screen.getByText(/Competitor Analysis Matrix/i)).toBeTruthy();
    expect(screen.getByText(/Live 4-Factor Expert Matching Engine/i)).toBeTruthy();
    const orgInput = screen.getByLabelText(/Active Orgs/i) as HTMLInputElement;
    fireEvent.change(orgInput, { target: { value: '10' } });
    expect(screen.getByText('$1,900')).toBeTruthy();
    p2.unmount();

    const p3 = renderAt('/dossier/phase-3');
    expect(screen.getByText(/Multichannel Presence/i)).toBeTruthy();
    expect(screen.getByText(/Customer Personas/i)).toBeTruthy();
    expect(screen.getByText(/AIDA Funnel/i)).toBeTruthy();
    expect(screen.getByText(/Live Trust & Privacy Sanitization Sandbox/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Test Approval Invalidation on Edit/i }));
    expect(screen.getByText(/Prior approval automatically invalidated/i)).toBeTruthy();
    p3.unmount();

    const p4 = renderAt('/dossier/phase-4');
    expect(screen.getByRole('heading', { name: /Cross-Phase Alignment Matrix/i })).toBeTruthy();
    expect(screen.getByRole('heading', { name: /Uncertainty Narrative/i })).toBeTruthy();
    expect(screen.getByRole('heading', { name: /Evaluator Walkthrough/i })).toBeTruthy();
    p4.unmount();
  });

  it('executes all 10 scenarios reproducibly in Scenario Lab without duplicating persisted records', async () => {
    renderAt('/dossier/scenarios');
    const runAllBtn = screen.getByRole('button', { name: /Run All 10 Scenarios/i });
    fireEvent.click(runAllBtn);

    await waitFor(() => {
      const passedBadges = screen.getAllByText(/^PASSED$/);
      expect(passedBadges.length).toBe(10);
    });

    // Run a second time to verify idempotency (zero duplicate records in sandbox storage)
    fireEvent.click(runAllBtn);
    await waitFor(() => {
      expect(screen.getAllByText(/^PASSED$/).length).toBe(10);
    });

    const persisted = window.localStorage.getItem('logbridge_v3_dossier_scenario_runs');
    expect(persisted).toBeTruthy();
    const parsed = JSON.parse(persisted || '{}') as Record<string, { status: string }>;
    expect(Object.keys(parsed)).toHaveLength(10);
    expect(Object.values(parsed).every((r) => r.status === 'passed')).toBe(true);

    const sandbox = JSON.parse(
      window.localStorage.getItem('logbridge_v3_dossier_scenario_sandbox') || '{}'
    ) as { sc01?: unknown[] };
    expect(sandbox.sc01).toHaveLength(1);
  });

  it('filters the 71-item rubric tracker accurately by phase and status', () => {
    renderAt('/dossier/rubric');
    expect(screen.getByText('P1-01')).toBeTruthy();
    expect(screen.getByText('P4-18')).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/Filter rubric by status/i), {
      target: { value: 'blocked_external' },
    });
    expect(screen.getByText('P1-16')).toBeTruthy();
    expect(screen.getByText('P2-19')).toBeTruthy();
    expect(screen.queryByText('P1-01')).toBeNull();
  });

  it('completes full end-to-end transaction journey (incident -> sanitize -> reject unapproved -> approve -> proposal -> report -> Runbook KB)', async () => {
    let summary = '';

    function TransactionDriver() {
      const store = usePlatformStore();
      const [step, setStep] = React.useState(0);
      const [ids, setIds] = React.useState<{
        incId?: string;
        artId?: string;
        artText?: string;
        reqId?: string;
        propId?: string;
        projId?: string;
        reportId?: string;
        expertId?: string;
        expertName?: string;
        blockedUnapproved?: boolean;
        publishedOk?: boolean;
        kbCreated?: boolean;
      }>({});

      React.useEffect(() => {
        if (step === 1) {
          const org = store.organizations.find((o) => o.slug === 'hypershop') || store.organizations[0];
          const svc = store.services.find((s) => s.organizationId === org.id) || store.services[0];
          const verifiedExpert = store.experts.find((e) => e.verificationStatus === 'verified')!;
          const inc = store.createIncident({
            organizationId: org.id,
            serviceId: svc.id,
            environment: 'production',
            moduleId: 'database',
            title: 'E2E Yazd Transaction: PG Deadlock',
            severity: 'critical',
            priority: 'P1',
            affectedSystem: svc.name,
            description: 'Full lifecycle verification.',
            rawLogs: 'postgres://admin:SecretDbPass!@10.0.1.9:5432/prod',
            actorName: 'Amir',
          });
          setIds({ incId: inc.id, expertId: verifiedExpert.id, expertName: verifiedExpert.name });
          setStep(2);
        } else if (step === 2 && ids.incId) {
          const art = store.createOrUpdateArtifactFromIncident(
            ids.incId,
            'postgres://admin:SecretDbPass!@10.0.1.9:5432/prod',
            'matched_experts'
          );
          if (!art || art.sanitizedText.includes('SecretDbPass!') || art.sanitizedText.includes('10.0.1.9')) {
            summary = 'SANITIZATION_LEAK';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, artId: art.id, artText: art.sanitizedText }));
          setStep(3);
        } else if (step === 3 && ids.artId && ids.artText) {
          // Approve first, then manually edit to trigger dirtySinceApproval invalidation
          store.approveSanitizedArtifact(ids.artId, 'Neda', 'matched_experts');
          setStep(4);
        } else if (step === 4 && ids.artId && ids.artText) {
          const edited = store.editSanitizedArtifactText(ids.artId, `${ids.artText}\n[note: redacted host]`, 'Neda');
          if (!edited || edited.approvalStatus !== 'invalidated' || !edited.dirtySinceApproval) {
            summary = 'INVALIDATION_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, artId: edited.id }));
          setStep(5);
        } else if (step === 5 && ids.incId && ids.artId) {
          const reqRes = store.createExpertRequest({
            incidentId: ids.incId,
            artifactId: ids.artId,
            requiredSkills: ['PostgreSQL'],
            expectedOutcome: 'Eliminate deadlock',
            budgetPreference: '$350',
            actorName: 'Amir',
          });
          if (!reqRes.ok || !reqRes.request || reqRes.request.sanitizationApproved) {
            summary = 'REQUEST_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, reqId: reqRes.request!.id }));
          setStep(6);
        } else if (step === 6 && ids.reqId && ids.artId) {
          const blockedPub = store.publishApprovedExpertRequest(ids.reqId, 'Amir');
          if (blockedPub.ok) {
            summary = 'UNAPPROVED_PUBLISH_ALLOWED';
            setStep(99);
            return;
          }
          store.approveSanitizedArtifact(ids.artId, 'Neda', 'matched_experts');
          setIds((prev) => ({ ...prev, blockedUnapproved: true }));
          setStep(7);
        } else if (step === 7 && ids.reqId) {
          const pub = store.publishApprovedExpertRequest(ids.reqId, 'Neda');
          if (!pub.ok) {
            summary = 'PUBLISH_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, publishedOk: true }));
          setStep(8);
        } else if (step === 8 && ids.reqId && ids.expertId) {
          const prop = store.submitExpertProposal({
            requestId: ids.reqId,
            expertId: ids.expertId,
            proposedRate: '$300',
            estimatedHours: '3h',
            coverNote: 'Resolved similar PG deadlocks.',
            proposedApproach: 'Fix lock ordering and index FK.',
          });
          if (!prop) {
            summary = 'PROPOSAL_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, propId: prop.id }));
          setStep(9);
        } else if (step === 9 && ids.propId) {
          const proj = store.acceptExpertProposal(ids.propId, 'Amir');
          if (!proj) {
            summary = 'ACCEPT_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, projId: proj.id }));
          setStep(10);
        } else if (step === 10 && ids.projId && ids.expertId && ids.expertName) {
          const report = store.submitResolutionReport({
            projectId: ids.projId,
            expertId: ids.expertId,
            expertName: ids.expertName,
            rootCauseSummary: 'Out-of-order row locking during checkout.',
            remediationSteps: 'Enforce deterministic lock acquisition order.',
            verificationEvidence: '0 deadlocks across 500 concurrent requests.',
            preventionRecommendations: 'Add deadlock alert policy.',
          });
          if (!report) {
            summary = 'REPORT_FAILED';
            setStep(99);
            return;
          }
          setIds((prev) => ({ ...prev, reportId: report.id }));
          setStep(11);
        } else if (step === 11 && ids.reportId) {
          const kb = store.reviewResolutionReport(ids.reportId, 'approved', 'Amir', 'Verified.');
          summary = ids.blockedUnapproved && ids.publishedOk && kb ? 'E2E_OK' : 'E2E_INCOMPLETE';
          setStep(99);
        }
      }, [step, ids, store]);

      return (
        <div>
          <button type="button" onClick={() => setStep(1)}>
            run-e2e
          </button>
          {step === 99 && <span data-testid="e2e-result">{summary}</span>}
        </div>
      );
    }

    render(
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <TransactionDriver />
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    );

    fireEvent.click(screen.getByRole('button', { name: 'run-e2e' }));
    await waitFor(() => {
      expect(screen.getByTestId('e2e-result').textContent).toBe('E2E_OK');
    });
  });

  it('renders cleanly in Persian (RTL) mode', () => {
    window.localStorage.setItem(STORAGE_KEYS.LANG, 'fa');
    renderAt('/dossier');
    expect(screen.getByText(/پرونده جامع کسب‌وکار و ارزیابی LogBridge/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /چک‌لیست ۷۱ مؤلفه/i })).toBeTruthy();
  });
});
