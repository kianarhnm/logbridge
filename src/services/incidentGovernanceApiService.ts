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

export type KnowledgeTag = 'FACT' | 'CORRELATION' | 'RECOMMENDATION' | 'MISSING_DATA' | 'HYPOTHESIS';

export interface SocWorkflowStageDto {
  stage: string;
  status: string;
}

export interface ClosureReadinessCheckDto {
  key: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface SocIncidentRiskDto {
  incident_severity: string;
  risk_level: string;
  numeric_score: number | null;
  max_score: number;
  is_calibrated?: boolean;
  calibration_status?: string;
  formula: string;
  limitations: string;
  missing_evidence: string[];
  validation_errors?: string[];
  evidence_confidence: string;
}

export interface SocWorkflowDto {
  incident_id: string;
  workflow: {
    stages: SocWorkflowStageDto[];
    ownership_status: {
      soc_tier: IncidentSocTier;
      assigned_team_name: string;
      has_responsible_owner: boolean;
      escalation_count: number;
      acknowledged_escalation_count: number;
      unresolved_escalation_count: number;
      ownership_gaps: string[];
    };
    linked_asset_count: number;
    technical_case_count: number;
    invariants: {
      soc_tier_grants_action_tier: boolean;
      tier_5_always_prohibited: boolean;
      simulated_is_executed: boolean;
    };
  };
  incident_risk: SocIncidentRiskDto;
  action_lifecycle: Array<{
    id: string;
    action_code: string;
    action_name: string;
    action_tier: number;
    action_tier_label: string;
    raw_status: string;
    lifecycle_state: string;
    is_executed: boolean;
    is_simulated: boolean;
    note: string;
    verification?: {
      verified: boolean;
      timeline_event_id?: string;
      verified_by_id?: string | null;
      verified_by_email?: string | null;
      verified_at?: string;
      evidence_reference?: string;
      rationale?: string;
    } | null;
  }>;
  policy_traceability: Array<{
    framework: string;
    requirement: string;
    control: string;
    policy_id: string;
    policy_domain: string;
    is_mandatory: boolean;
    incident_id: string;
    three_state: ThreeStatePolicyOutcome;
    evaluated_at: string;
  }>;
  gdpr_assessment: {
    is_privacy_relevant: boolean;
    internal_breach_record_art33_5: { recorded: boolean; status: string; note: string };
    art_33_notification_assessment: {
      breach_assessment_status: string;
      applicable_regulatory_regime: string;
      awareness_at: string | null;
      statutory_deadline_at: string | null;
      supervisory_notice_status: string;
      clock_active: boolean;
    };
    art_34_communication_assessment: { status: string; note: string };
    unverified_clauses_excluded: boolean;
    note: string;
  };
  closure_readiness: {
    ready_to_close: boolean;
    checks: ClosureReadinessCheckDto[];
    blockers: string[];
    note: string;
  };
}

export interface OperationalIntelligenceDto {
  incident_id: string;
  incident_risk: SocIncidentRiskDto;
  prioritization: {
    current_priority: string;
    recommended_priority: string;
    priority_score: number;
    risk_level: string;
    evidence_confidence: string;
    confidence_is_probability?: boolean;
    confidence_note?: string;
    contributing_factors: Array<{ factor: string; tag: KnowledgeTag; detail: string }>;
    missing_information: string[];
    recommended_next_steps: Array<{ action: string; tag: KnowledgeTag; rationale: string }>;
    l3_review_recommended: boolean;
    can_authorize_actions: boolean;
    reasoning: string;
  };
  related_incidents: Array<{
    incident_id: string;
    title: string;
    status: string;
    priority: string;
    severity: string;
    incident_category: string;
    service_name: string;
    correlation_score: number;
    score_is_probability?: boolean;
    reasons: Array<{ type: string; tag: KnowledgeTag; detail: string }>;
    is_causation_asserted: boolean;
    knowledge_tag: KnowledgeTag;
  }>;
  dependency_impact: {
    status: 'COMPUTED' | 'INSUFFICIENT_DATA';
    knowledge_tag: KnowledgeTag;
    target_service_id: string | null;
    target_service_name: string;
    upstream_count: number;
    downstream_count: number;
    blast_radius_band: string;
    cycle_detected?: boolean;
    max_depth_reached?: number;
    missing_data_warning: string | null;
  };
  recurrence_summary: {
    count: number;
    reopened_count: number;
    items: Array<{
      id: string;
      related_incident_id: string;
      related_incident_title: string;
      classification: string;
    }>;
    note: string;
    knowledge_tag: KnowledgeTag;
  };
  change_correlation: {
    count: number;
    items: Array<{
      change_event_id: string;
      title: string;
      change_type: string;
      status: string;
      started_at: string;
      is_causation_asserted: boolean;
    }>;
    note: string;
    knowledge_tag: KnowledgeTag;
  };
  policy_exposure: {
    not_met_count: number;
    insufficient_data_count: number;
    knowledge_tag: KnowledgeTag;
  };
  invariants: {
    can_authorize_actions: boolean;
    is_causation_asserted: boolean;
    simulated_is_executed: boolean;
    fabricates_dependencies: boolean;
  };
}

export async function getIncidentSocWorkflow(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions
): Promise<SocWorkflowDto> {
  return enterpriseRequestJson<SocWorkflowDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/soc-workflow/`,
    options
  );
}

export async function acknowledgeIncidentEscalation(
  orgSlug: string,
  incidentId: string,
  payload: { escalation_id: string; notes?: string },
  options: BackendApiClientOptions
): Promise<{
  escalation_id: string;
  timeline_event_id: string;
  acknowledged_by: string;
  acknowledged_at: string;
  action_tier_granted: boolean;
}> {
  return enterpriseRequestJson(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/escalations/acknowledge/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function getIncidentOperationalIntelligence(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions
): Promise<OperationalIntelligenceDto> {
  return enterpriseRequestJson<OperationalIntelligenceDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/operational-intelligence/`,
    options
  );
}

export interface ActionVerificationResultDto {
  execution_id: string;
  incident_id: string;
  verified: boolean;
  timeline_event_id: string;
  verified_by_id: string;
  verified_by_email: string;
  verified_at: string;
  evidence_reference: string;
  rationale: string;
  lifecycle_state: string;
  action_tier_granted: boolean;
}

export async function verifyIncidentAction(
  orgSlug: string,
  incidentId: string,
  executionId: string,
  payload: { rationale: string; evidence_reference?: string },
  options: BackendApiClientOptions
): Promise<ActionVerificationResultDto> {
  return enterpriseRequestJson<ActionVerificationResultDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/actions/${encodeURIComponent(executionId)}/verify/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}
