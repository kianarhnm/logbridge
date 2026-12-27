/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  INCIDENT_TRANSITIONS,
  IncidentLifecycleStatus,
  SanitizedArtifact,
} from '../types';

export interface IncidentInputValidationResult {
  ok: boolean;
  errors: string[];
}

export interface PublishEligibilityResult {
  ok: boolean;
  error?: string;
}

export interface IncidentTransitionCheckResult {
  ok: boolean;
  reason?: string;
}

/**
 * Shared validation guard for structured incident creation.
 * Used by both UI intake flows and executable verification scenarios.
 */
export function validateIncidentInput(input: {
  organizationId?: string;
  serviceId?: string;
  title?: string;
  description?: string;
}): IncidentInputValidationResult {
  const errors: string[] = [];
  if (!input.organizationId || !input.organizationId.trim()) {
    errors.push('Organization ID is required.');
  }
  if (!input.serviceId || !input.serviceId.trim()) {
    errors.push('Service ID is required.');
  }
  const trimmedTitle = (input.title ?? '').trim();
  if (trimmedTitle.length < 5) {
    errors.push('Incident title must be at least 5 non-whitespace characters.');
  }
  const trimmedDesc = (input.description ?? '').trim();
  if (trimmedDesc.length < 10) {
    errors.push('Incident description must be at least 10 non-whitespace characters.');
  }
  return { ok: errors.length === 0, errors };
}

/**
 * Fail-closed publication gate for external expert requests.
 * Requires an existing sanitized artifact that is explicitly `approved`
 * AND has not been modified (`dirtySinceApproval === false`) since sign-off.
 */
export function checkPublishEligibility(
  artifact: SanitizedArtifact | undefined
): PublishEligibilityResult {
  if (!artifact) {
    return { ok: false, error: 'Linked sanitized artifact missing.' };
  }
  if (artifact.dirtySinceApproval) {
    return {
      ok: false,
      error: 'Artifact edited after last approval — re-approve sanitization first.',
    };
  }
  if (artifact.approvalStatus !== 'approved') {
    return {
      ok: false,
      error: `Artifact status is "${artifact.approvalStatus}" — explicit human sanitization approval is required before publishing.`,
    };
  }
  return { ok: true };
}

/**
 * Shared lifecycle state-machine guard backed strictly by INCIDENT_TRANSITIONS.
 */
export function evaluateIncidentTransition(
  currentStatus: IncidentLifecycleStatus,
  nextStatus: IncidentLifecycleStatus
): IncidentTransitionCheckResult {
  const allowed = INCIDENT_TRANSITIONS[currentStatus] || [];
  if (!allowed.includes(nextStatus)) {
    return {
      ok: false,
      reason: `Transition ${currentStatus} -> ${nextStatus} is not permitted by lifecycle policy.`,
    };
  }
  return { ok: true };
}
