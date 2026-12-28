/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type { BackendApiClientOptions } from './authApiService';
import {
  buildQueryString,
  enterpriseRequestJson,
  orgApiPrefix,
  type PaginatedResponse,
} from './enterpriseApiClient';

export type IncidentCategory =
  | 'operational'
  | 'security'
  | 'privacy'
  | 'policy_violation'
  | 'compliance'
  | 'hybrid';

export type IncidentSocTier = 'unassigned' | 'l1' | 'l2' | 'l3';

export type IncidentImpactLevel = '' | 'none' | 'low' | 'medium' | 'high' | 'critical';

export type IncidentBreachAssessmentStatus =
  | 'not_applicable'
  | 'pending_assessment'
  | 'notifiable'
  | 'non_notifiable';

export interface IncidentGovernanceDto {
  id: string;
  organization: string;
  status: string;
  priority: string;
  severity: string;
  incident_category: IncidentCategory;
  secondary_categories: IncidentCategory[];
  soc_tier: IncidentSocTier;
  assigned_team_name: string;
  confidentiality_impact: IncidentImpactLevel;
  integrity_impact: IncidentImpactLevel;
  availability_impact: IncidentImpactLevel;
  business_impact_summary: string;
  affected_stakeholders: string;
  financial_impact_band: string;
  regulatory_scope_flags: string[];
  threat_category: string;
  attack_vector: string;
  ioc_summary: string;
  likelihood_score: number | null;
  risk_score: number | null;
  closure_verified_at: string | null;
  closure_verified_by: string | null;
  closure_verified_by_email: string | null;
  closure_verification_rationale: string;
  resolved_by: string | null;
  resolved_by_email: string | null;
  breach_assessment_status: IncidentBreachAssessmentStatus;
  applicable_regulatory_regime: string;
  breach_awareness_at: string | null;
  statutory_deadline_at: string | null;
  escalation_count: number;
  requires_independent_closure_verification: boolean;
  soc_tier_authority_note: string;
  updated_at: string;
}

export interface IncidentGovernanceUpdatePayload {
  incident_category?: IncidentCategory;
  secondary_categories?: IncidentCategory[];
  assigned_team_name?: string;
  confidentiality_impact?: IncidentImpactLevel;
  integrity_impact?: IncidentImpactLevel;
  availability_impact?: IncidentImpactLevel;
  business_impact_summary?: string;
  affected_stakeholders?: string;
  financial_impact_band?: string;
  regulatory_scope_flags?: string[];
  threat_category?: string;
  attack_vector?: string;
  ioc_summary?: string;
  likelihood_score?: number | null;
  risk_score?: number | null;
  breach_assessment_status?: IncidentBreachAssessmentStatus;
  applicable_regulatory_regime?: string;
  breach_awareness_at?: string | null;
  statutory_deadline_at?: string | null;
  reason?: string;
}

export interface IncidentEscalationHistoryDto {
  id: string;
  organization: string;
  incident: string;
  from_soc_tier: IncidentSocTier;
  to_soc_tier: IncidentSocTier;
  reason: string;
  escalated_by: string;
  escalated_by_email: string;
  escalated_at: string;
  created_at: string;
}

export interface IncidentEscalationCreateResponse {
  escalation: IncidentEscalationHistoryDto;
  incident_governance: IncidentGovernanceDto;
}

export async function getIncidentGovernance(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions
): Promise<IncidentGovernanceDto> {
  return enterpriseRequestJson<IncidentGovernanceDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/governance/`,
    options
  );
}

export async function updateIncidentGovernance(
  orgSlug: string,
  incidentId: string,
  payload: IncidentGovernanceUpdatePayload,
  options: BackendApiClientOptions
): Promise<IncidentGovernanceDto> {
  return enterpriseRequestJson<IncidentGovernanceDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/governance/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
}

export async function listIncidentEscalations(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions,
  page = 1
): Promise<PaginatedResponse<IncidentEscalationHistoryDto>> {
  const qs = buildQueryString({ page, page_size: 20 });
  return enterpriseRequestJson<PaginatedResponse<IncidentEscalationHistoryDto>>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/escalations/${qs}`,
    options
  );
}

export async function createIncidentEscalation(
  orgSlug: string,
  incidentId: string,
  payload: { to_soc_tier: 'l1' | 'l2' | 'l3'; reason: string },
  options: BackendApiClientOptions
): Promise<IncidentEscalationCreateResponse> {
  return enterpriseRequestJson<IncidentEscalationCreateResponse>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/escalations/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function verifyIncidentClosure(
  orgSlug: string,
  incidentId: string,
  rationale: string,
  options: BackendApiClientOptions
): Promise<IncidentGovernanceDto> {
  return enterpriseRequestJson<IncidentGovernanceDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/verify-closure/`,
    options,
    { method: 'POST', body: JSON.stringify({ rationale }) }
  );
}

export type ThreeStatePolicyOutcome = 'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA';

export interface SocResponsibilityEntry {
  tier: IncidentSocTier;
  label: string;
  operational_responsibility: string;
  never_grants: string;
}

export interface SocPolicyEvaluationDto {
  id: string;
  policy_id: string;
  policy_name: string;
  policy_domain: string;
  is_mandatory: boolean;
  source_verified: boolean;
  enforcement_mode: string;
  evaluation_status: string;
  three_state: ThreeStatePolicyOutcome;
  evaluated_at: string;
}

export interface SocPolicyExceptionDto {
  id: string;
  policy_id: string;
  policy_name: string;
  policy_domain: string;
  policy_is_mandatory: boolean;
  status: string;
  expires_at: string;
  is_expired: boolean;
  mandatory_override_blocked: boolean;
  compensating_controls: string;
}

export interface SocControlledActionDto {
  id: string;
  action_definition_id: string;
  action_code: string;
  action_name: string;
  action_tier: number;
  action_tier_label: string;
  actor_soc_tier_snapshot: string;
  status: string;
  is_dry_run: boolean;
  is_executed: boolean;
  is_simulated: boolean;
  authorization_reason_code: string;
  requested_by_email: string;
  approved_by_email: string | null;
}

export interface SocAssessmentDto {
  incident: IncidentGovernanceDto;
  soc_responsibility_matrix: SocResponsibilityEntry[];
  actor_context: {
    soc_tier: IncidentSocTier;
    effective_action_permissions: string[];
  };
  linked_assets: Array<{
    id: string;
    asset_id: string;
    asset_name: string;
    asset_type: string;
    canonical_module: string;
    impact_role: string;
  }>;
  canonical_modules: string[];
  policy_evaluations: SocPolicyEvaluationDto[];
  policy_exceptions: SocPolicyExceptionDto[];
  controlled_actions: SocControlledActionDto[];
  collaboration_evidence: {
    technical_case_count: number;
    technical_cases: Array<{
      id: string;
      title: string;
      status: string;
      nda_required: boolean;
      sanitization_approved_at: string | null;
      sanitized_artifact_sha256: string;
    }>;
    evidence_share_count: number;
    evidence_shares: Array<{
      id: string;
      version: number;
      is_active: boolean;
      content_digest: string;
      approved_at: string;
    }>;
  };
  escalation_count: number;
  executed_action_count: number;
  closure_verification: {
    required_sod: boolean;
    verified: boolean;
    verified_by_email: string | null;
    verified_at: string | null;
    rationale: string;
  };
  invariants: {
    soc_tier_grants_action_tier: boolean;
    tier_5_always_prohibited: boolean;
    mandatory_regulatory_bypassable: boolean;
    simulated_is_executed: boolean;
  };
}

export interface ActionAuthorizationEvaluationPayload {
  action_definition_id: string;
  target_asset_id?: string | null;
  policy_evaluation_id?: string | null;
  exception_id?: string | null;
  is_emergency?: boolean;
  dry_run?: boolean;
}

export interface ActionAuthorizationResultDto {
  decision_allowed: boolean;
  reason_code: string;
  message: string;
  action_definition_id: string;
  action_code: string;
  action_tier: number;
  action_tier_label: string;
  target_asset_id: string | null;
  actor_soc_tier: IncidentSocTier;
  requires_human_approval: boolean;
  requires_l3_tier: boolean;
  requires_sod: boolean;
  violates_mandatory_regulatory: boolean;
  emergency_requested: boolean;
  emergency_override_blocked: boolean;
  policy_state: ThreeStatePolicyOutcome | null;
  exception_check: {
    id?: string;
    status: string;
    valid: boolean;
  } | null;
  dry_run: boolean;
  is_simulated: boolean;
  executed: boolean;
}

export async function getIncidentSocAssessment(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions
): Promise<SocAssessmentDto> {
  return enterpriseRequestJson<SocAssessmentDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/soc-assessment/`,
    options
  );
}

export async function evaluateIncidentActionAuthorization(
  orgSlug: string,
  incidentId: string,
  payload: ActionAuthorizationEvaluationPayload,
  options: BackendApiClientOptions
): Promise<ActionAuthorizationResultDto> {
  return enterpriseRequestJson<ActionAuthorizationResultDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/evaluate-action-authorization/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}
