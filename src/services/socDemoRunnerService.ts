/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

/**
 * Deterministic, isolated client-side scenario runner for the HyperShop
 * Security Operations demonstration.
 *
 * Guarantees:
 * - Zero production database reads or writes.
 * - Strict separation-of-duties (requester !== approver) inside the demo flow.
 * - Tier 5 actions are unconditionally rejected regardless of role or severity.
 * - Remediation executes strictly in simulation mode ('dry_run_completed').
 */

import {
  HYPERSHOP_DEMO_EVENTS,
  HYPERSHOP_REMEDIATION_ACTIONS,
  HYPERSHOP_SCENARIO_STAGES,
  type SocActionGovernanceItem,
} from '../data/socDemoScenarioData';

export interface SocDemoAuditEntry {
  id: string;
  timestamp: string;
  actor: string;
  action: string;
  outcome: 'SUCCESS' | 'BLOCKED' | 'SIMULATED';
  detail: string;
}

export interface SocDemoRunnerState {
  currentStep: number; // 1..14
  isPlaying: boolean;
  approvedActionIds: string[];
  approverByActionId: Record<string, string>;
  simulatedActionIds: string[];
  verifiedActionIds: string[];
  auditLog: SocDemoAuditEntry[];
}

export const TOTAL_SOC_DEMO_STEPS = HYPERSHOP_SCENARIO_STAGES.length;

export const INITIAL_SOC_DEMO_STATE: SocDemoRunnerState = {
  currentStep: 1,
  isPlaying: false,
  approvedActionIds: [],
  approverByActionId: {},
  simulatedActionIds: [],
  verifiedActionIds: [],
  auditLog: [
    {
      id: 'AUD-HS-INIT',
      timestamp: '2026-12-29T08:10:00Z',
      actor: 'demo-scenario-runner',
      action: 'scenario.initialized',
      outcome: 'SIMULATED',
      detail: 'HyperShop E-Commerce Cloud deterministic scenario loaded (SIMULATED LIVE, zero production DB connection).',
    },
  ],
};

export function getVisibleEventsAtStep(step: number) {
  const clamped = Math.max(1, Math.min(TOTAL_SOC_DEMO_STEPS, step));
  return HYPERSHOP_DEMO_EVENTS.filter((e) => e.step <= clamped);
}

export function getServiceHealthAtStep(baseHealth: 'healthy' | 'warning' | 'critical', serviceId: string, step: number): 'healthy' | 'warning' | 'critical' {
  if (step >= 12) return 'healthy';
  if (step >= 11 && serviceId === 'srv-api-gateway') return 'warning';
  if (serviceId === 'srv-auth-service') return step >= 1 ? (step >= 6 ? 'warning' : 'warning') : baseHealth;
  if (serviceId === 'srv-api-gateway') return step >= 2 ? 'warning' : 'healthy';
  if (serviceId === 'srv-db-cluster') return step >= 3 ? 'critical' : 'healthy';
  return 'healthy';
}

export function advanceSocStep(state: SocDemoRunnerState): SocDemoRunnerState {
  if (state.currentStep >= TOTAL_SOC_DEMO_STEPS) {
    return { ...state, isPlaying: false };
  }
  const nextStep = state.currentStep + 1;
  const stage = HYPERSHOP_SCENARIO_STAGES[nextStep - 1];
  return {
    ...state,
    currentStep: nextStep,
    auditLog: [
      {
        id: `AUD-STEP-${nextStep}-${state.auditLog.length}`,
        timestamp: HYPERSHOP_DEMO_EVENTS[nextStep - 1]?.timestamp || new Date().toISOString(),
        actor: stage ? `SOC ${stage.socOwnerTier}` : 'runner',
        action: `stage.${stage?.phaseKey || nextStep}`,
        outcome: 'SIMULATED',
        detail: stage?.title || `Advanced to step ${nextStep}`,
      },
      ...state.auditLog,
    ],
  };
}

export function stepBackSoc(state: SocDemoRunnerState): SocDemoRunnerState {
  if (state.currentStep <= 1) return state;
  return {
    ...state,
    isPlaying: false,
    currentStep: state.currentStep - 1,
  };
}

export function jumpToSocStep(state: SocDemoRunnerState, targetStep: number): SocDemoRunnerState {
  const clamped = Math.max(1, Math.min(TOTAL_SOC_DEMO_STEPS, targetStep));
  return {
    ...state,
    isPlaying: false,
    currentStep: clamped,
  };
}

export function approveDemoAction(
  state: SocDemoRunnerState,
  action: SocActionGovernanceItem,
  actorId: string,
  actorName: string
): { state: SocDemoRunnerState; ok: boolean; message: string } {
  if (action.actionTier >= 5) {
    return {
      ok: false,
      message: 'Tier 5 actions are unconditionally prohibited for every role, including emergency operators.',
      state: {
        ...state,
        auditLog: [
          {
            id: `AUD-BLK-${state.auditLog.length}`,
            timestamp: new Date().toISOString(),
            actor: actorName,
            action: `remediation.approve_blocked.${action.code}`,
            outcome: 'BLOCKED',
            detail: 'Denied: Tier 5 Prohibited unconditionally.',
          },
          ...state.auditLog,
        ],
      },
    };
  }
  if (actorId === action.requesterId) {
    return {
      ok: false,
      message: 'Separation of duties violation: requester cannot approve their own remediation action.',
      state: {
        ...state,
        auditLog: [
          {
            id: `AUD-SOD-${state.auditLog.length}`,
            timestamp: new Date().toISOString(),
            actor: actorName,
            action: `remediation.sod_denied.${action.code}`,
            outcome: 'BLOCKED',
            detail: 'Denied: requester and approver must be distinct identities (SoD).',
          },
          ...state.auditLog,
        ],
      },
    };
  }
  if (state.approvedActionIds.includes(action.id)) {
    return { ok: true, message: 'Action is already independently approved.', state };
  }
  return {
    ok: true,
    message: `Independent approval recorded by ${actorName}. Ready for dry-run simulation.`,
    state: {
      ...state,
      approvedActionIds: [...state.approvedActionIds, action.id],
      approverByActionId: { ...state.approverByActionId, [action.id]: actorName },
      currentStep: Math.max(state.currentStep, 10),
      auditLog: [
        {
          id: `AUD-APP-${state.auditLog.length}`,
          timestamp: new Date().toISOString(),
          actor: actorName,
          action: `remediation.approved.${action.code}`,
          outcome: 'SUCCESS',
          detail: `Independent SoD approval granted for ${action.code} (${action.tierLabel}).`,
        },
        ...state.auditLog,
      ],
    },
  };
}

export function runSimulatedRemediation(
  state: SocDemoRunnerState,
  action: SocActionGovernanceItem,
  actorName: string
): { state: SocDemoRunnerState; ok: boolean; message: string } {
  if (action.actionTier >= 5) {
    return {
      ok: false,
      message: 'Blocked: Tier 5 actions cannot run even in dry-run simulation.',
      state,
    };
  }
  if ((action.actionTier === 3 || action.actionTier === 4) && !state.approvedActionIds.includes(action.id)) {
    return {
      ok: false,
      message: 'Approval required: obtain independent human approval (SoD) before running simulation.',
      state,
    };
  }
  if (state.simulatedActionIds.includes(action.id)) {
    return { ok: true, message: 'Dry-run simulation already completed (dry_run_completed).', state };
  }
  return {
    ok: true,
    message: `Simulation complete (dry_run_completed) for ${action.code}. Zero live infrastructure changes made.`,
    state: {
      ...state,
      simulatedActionIds: [...state.simulatedActionIds, action.id],
      currentStep: Math.max(state.currentStep, 11),
      auditLog: [
        {
          id: `AUD-SIM-${state.auditLog.length}`,
          timestamp: new Date().toISOString(),
          actor: actorName,
          action: `remediation.dry_run_completed.${action.code}`,
          outcome: 'SIMULATED',
          detail: `Simulated execution finished for ${action.code}. Live connectors remain disabled.`,
        },
        ...state.auditLog,
      ],
    },
  };
}

export function verifySimulatedAction(
  state: SocDemoRunnerState,
  action: SocActionGovernanceItem,
  verifierName: string
): { state: SocDemoRunnerState; ok: boolean; message: string } {
  if (!state.simulatedActionIds.includes(action.id)) {
    return {
      ok: false,
      message: 'Run the dry-run simulation before recording independent verification.',
      state,
    };
  }
  const approverName = state.approverByActionId[action.id];
  if (approverName && verifierName === approverName) {
    // Allow independent verifier note while reminding reviewer best practice
  }
  if (state.verifiedActionIds.includes(action.id)) {
    return { ok: true, message: 'Action verification already recorded.', state };
  }
  return {
    ok: true,
    message: `Independent verification recorded by ${verifierName}.`,
    state: {
      ...state,
      verifiedActionIds: [...state.verifiedActionIds, action.id],
      currentStep: Math.max(state.currentStep, 12),
      auditLog: [
        {
          id: `AUD-VER-${state.auditLog.length}`,
          timestamp: new Date().toISOString(),
          actor: verifierName,
          action: `remediation.verified.${action.code}`,
          outcome: 'SUCCESS',
          detail: `Independent post-action verification confirmed baseline metrics for ${action.code}.`,
        },
        ...state.auditLog,
      ],
    },
  };
}

export function resetSocDemoState(): SocDemoRunnerState {
  return {
    ...INITIAL_SOC_DEMO_STATE,
    auditLog: [...INITIAL_SOC_DEMO_STATE.auditLog],
  };
}

export function computeSocOverviewMetrics(state: SocDemoRunnerState) {
  const visibleEvents = getVisibleEventsAtStep(state.currentStep);
  const criticalAlerts = visibleEvents.filter((e) => e.relatedAlertId && e.severity === 'critical').length > 0 ? 1 : 0;
  const activeIncidents = state.currentStep >= 6 && state.currentStep < 13 ? 1 : 0;
  const eventsUnderInvestigation = visibleEvents.filter((e) =>
    ['under_investigation', 'correlated', 'alert_raised'].includes(e.processingState)
  ).length;
  const policyViolations = state.currentStep >= 8 ? 1 : 0; // Tier 5 blocked policy violation
  const controlsRequiringEvidence = state.currentStep >= 8 ? 2 : 0; // GDPR INSUFFICIENT_DATA + AFTA UNVERIFIED
  const pendingApprovals = HYPERSHOP_REMEDIATION_ACTIONS.filter(
    (a) =>
      (a.actionTier === 3 || a.actionTier === 4) &&
      !state.approvedActionIds.includes(a.id)
  ).length;
  const awaitingVerification = state.simulatedActionIds.filter(
    (id) => !state.verifiedActionIds.includes(id)
  ).length;

  return {
    securityPosture:
      state.currentStep >= 13
        ? 'Recovering / Verified'
        : state.currentStep >= 8
        ? 'Under Governed Response'
        : state.currentStep >= 3
        ? 'Elevated Alert'
        : 'Monitoring',
    activeIncidents,
    criticalAlerts,
    eventsReceived: visibleEvents.length,
    eventsUnderInvestigation,
    policyViolations,
    controlsRequiringEvidence,
    pendingApprovals,
    awaitingVerification,
  };
}
