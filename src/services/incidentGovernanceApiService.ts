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
