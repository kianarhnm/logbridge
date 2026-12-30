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

export interface ComplianceFrameworkDto {
  id: string;
  code: string;
  name: string;
  version: string;
  category: 'isms' | 'guidance' | 'regulation' | 'national_directive';
  description: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ComplianceControlDto {
  id: string;
  framework: string;
  framework_code: string;
  regulatory_source: string | null;
  regulatory_source_status: string | null;
  control_code: string;
  title: string;
  description: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export type RegulatoryVerificationStatus =
  | 'unverified'
  | 'under_review'
  | 'verified'
  | 'superseded'
  | 'rejected';

export interface RegulatorySourceDto {
  id: string;
  organization: string;
  framework: string | null;
  framework_code: string | null;
  document_title: string;
  issuing_authority: string;
  document_identifier: string;
  version: string;
  publication_date: string | null;
  effective_date: string | null;
  jurisdiction: string;
  applicable_sectors: string[];
  exact_clause: string;
  requirement_text: string;
  source_reference: string;
  document_checksum_sha256: string;
  mandate_type: 'mandatory' | 'advisory' | 'conditional';
  verification_status: RegulatoryVerificationStatus;
  verified_by: string | null;
  verified_by_email: string | null;
  verified_at: string | null;
  created_at: string;
  updated_at: string;
}

export type SoAImplementationStatus =
  | 'not_started'
  | 'planned'
  | 'in_progress'
  | 'implemented'
  | 'partial'
  | 'not_applicable';

export interface SoAEntryDto {
  id: string;
  organization: string;
  control: string;
  control_code: string;
  control_title: string;
  framework_code: string;
  is_applicable: boolean;
  justification: string;
  implementation_status: SoAImplementationStatus;
  control_owner: string | null;
  control_owner_email: string | null;
  next_review_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RiskAssessmentDto {
  id: string;
  organization: string;
  title: string;
  description: string;
  asset: string | null;
  asset_name: string | null;
  likelihood: number;
  impact: number;
  inherent_risk_score: number;
  residual_risk_score: number | null;
  risk_owner: string | null;
  risk_owner_email: string | null;
  status: 'identified' | 'analyzing' | 'treating' | 'accepted' | 'closed';
  created_at: string;
  updated_at: string;
}

export interface RiskTreatmentPlanDto {
  id: string;
  organization: string;
  risk: string;
  risk_title: string;
  strategy: 'mitigate' | 'avoid' | 'transfer' | 'accept';
  treatment_actions: string;
  owner: string | null;
  owner_email: string | null;
  target_date: string | null;
  status: 'draft' | 'approved' | 'in_progress' | 'completed';
  linked_control_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface ControlEvidenceLinkDto {
  id: string;
  organization: string;
  soa_entry: string;
  evidence_type: string;
  evidence_ref_id: string;
  evidence_sha256: string;
  summary: string;
  collected_at: string;
  expires_at: string | null;
  is_expired: boolean;
  created_at: string;
  updated_at: string;
}

export interface ControlReviewRecordDto {
  id: string;
  organization: string;
  soa_entry: string;
  reviewer: string;
  reviewer_email: string;
  verdict: 'effective' | 'partially_effective' | 'ineffective' | 'insufficient_evidence';
  notes: string;
  reviewed_at: string;
  created_at: string;
  updated_at: string;
}

export interface PersonalDataBreachRecordDto {
  id: string;
  organization: string;
  incident: string;
  incident_title: string;
  is_personal_data_breach: boolean | null;
  gdpr_scope_applies: boolean | null;
  risk_to_rights_and_freedoms: boolean | null;
  high_risk_to_individuals: boolean | null;
  awareness_at: string | null;
  art33_notification_deadline: string | null;
  art33_decision_rationale: string;
  supervisory_notice_status: 'not_required' | 'pending' | 'draft' | 'submitted';
  art34_data_subject_notice_status: 'not_required' | 'pending' | 'planned' | 'sent';
  affected_data_summary: string;
  containment_and_remediation: string;
  obligation_assessment?: {
    art33_5_internal_register_required: boolean;
    art33_supervisory_notification_state: 'not_applicable' | 'not_required' | 'required' | 'insufficient_data';
    art34_data_subject_communication_state: 'not_applicable' | 'not_required' | 'required' | 'insufficient_data';
    missing_fields: string[];
    rationale: string;
  };
  assessed_by: string;
  assessed_by_email: string;
  created_at: string;
  updated_at: string;
}

export interface ComplianceRegistryCatalogEntryDto {
  framework_code: string;
  framework_name: string;
  official_document_title: string;
  issuing_authority: string;
  version: string;
  publication_date: string;
  official_source_url: string;
  category: 'isms' | 'guidance' | 'regulation' | 'national_directive';
  mandate_type: string;
  verification_status: 'verified' | 'unverified';
  last_reviewed_date: string;
  applicability_conditions: string;
  certification_claim_allowed: boolean;
  evidence_requirements: string[];
  limitations: string;
}

export interface ComplianceRegistryCatalogDto {
  organization: string;
  certification_disclaimer: string;
  frameworks: ComplianceRegistryCatalogEntryDto[];
}

export const listComplianceFrameworks = (
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
) =>
  enterpriseRequestJson<PaginatedResponse<ComplianceFrameworkDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/frameworks/${buildQueryString({ page })}`,
    options
  );

export const getComplianceRegistryCatalog = (
  orgSlug: string,
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<ComplianceRegistryCatalogDto>(
    `${orgApiPrefix(orgSlug)}/compliance/registry-catalog/`,
    options
  );

export const listComplianceControls = (
  orgSlug: string,
  filters: { framework_code?: string; page?: number },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<PaginatedResponse<ComplianceControlDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/controls/${buildQueryString(filters)}`,
    options
  );

export const listRegulatorySources = (
  orgSlug: string,
  filters: { verification_status?: string; page?: number },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<PaginatedResponse<RegulatorySourceDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/sources/${buildQueryString(filters)}`,
    options
  );

export const createRegulatorySource = (
  orgSlug: string,
  payload: {
    framework_id?: string | null;
    document_title: string;
    issuing_authority: string;
    document_identifier?: string;
    version?: string;
    jurisdiction?: string;
    exact_clause?: string;
    requirement_text?: string;
    source_reference?: string;
    document_checksum_sha256?: string;
    mandate_type?: 'mandatory' | 'advisory' | 'conditional';
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<RegulatorySourceDto>(
    `${orgApiPrefix(orgSlug)}/compliance/sources/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const verifyRegulatorySource = (
  orgSlug: string,
  sourceId: string,
  payload: {
    document_checksum_sha256: string;
    exact_clause?: string;
    source_reference?: string;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<RegulatorySourceDto>(
    `${orgApiPrefix(orgSlug)}/compliance/sources/${encodeURIComponent(sourceId)}/verify/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const listSoAEntries = (
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
) =>
  enterpriseRequestJson<PaginatedResponse<SoAEntryDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${buildQueryString({ page })}`,
    options
  );

export const createSoAEntry = (
  orgSlug: string,
  payload: {
    control_id: string;
    is_applicable: boolean;
    justification?: string;
    implementation_status?: SoAImplementationStatus;
    next_review_at?: string | null;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<SoAEntryDto>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const updateSoAEntry = (
  orgSlug: string,
  soaId: string,
  payload: {
    is_applicable?: boolean;
    justification?: string;
    implementation_status?: SoAImplementationStatus;
    next_review_at?: string | null;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<SoAEntryDto>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${encodeURIComponent(soaId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );

export const listSoAEvidenceLinks = (
  orgSlug: string,
  soaId: string,
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<PaginatedResponse<ControlEvidenceLinkDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${encodeURIComponent(soaId)}/evidence/`,
    options
  );

export const createSoAEvidenceLink = (
  orgSlug: string,
  soaId: string,
  payload: {
    evidence_type: string;
    evidence_ref_id: string;
    evidence_sha256?: string;
    summary?: string;
    expires_at?: string | null;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<ControlEvidenceLinkDto>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${encodeURIComponent(soaId)}/evidence/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const listSoAReviews = (
  orgSlug: string,
  soaId: string,
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<PaginatedResponse<ControlReviewRecordDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${encodeURIComponent(soaId)}/reviews/`,
    options
  );

export const createSoAReview = (
  orgSlug: string,
  soaId: string,
  payload: {
    verdict: 'effective' | 'partially_effective' | 'ineffective' | 'insufficient_evidence';
    notes: string;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<ControlReviewRecordDto>(
    `${orgApiPrefix(orgSlug)}/compliance/soa/${encodeURIComponent(soaId)}/reviews/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const listRiskAssessments = (
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
) =>
  enterpriseRequestJson<PaginatedResponse<RiskAssessmentDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/risks/${buildQueryString({ page })}`,
    options
  );

export const createRiskAssessment = (
  orgSlug: string,
  payload: {
    title: string;
    description?: string;
    asset_id?: string | null;
    likelihood: number;
    impact: number;
    residual_risk_score?: number | null;
    status?: 'identified' | 'analyzing' | 'treating' | 'accepted' | 'closed';
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<RiskAssessmentDto>(
    `${orgApiPrefix(orgSlug)}/compliance/risks/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const listRiskTreatmentPlans = (
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
) =>
  enterpriseRequestJson<PaginatedResponse<RiskTreatmentPlanDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/rtps/${buildQueryString({ page })}`,
    options
  );

export const createRiskTreatmentPlan = (
  orgSlug: string,
  payload: {
    risk_id: string;
    strategy: 'mitigate' | 'avoid' | 'transfer' | 'accept';
    treatment_actions: string;
    target_date?: string | null;
    status?: 'draft' | 'approved' | 'in_progress' | 'completed';
    linked_control_ids?: string[];
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<RiskTreatmentPlanDto>(
    `${orgApiPrefix(orgSlug)}/compliance/rtps/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );

export const listBreachRecords = (
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
) =>
  enterpriseRequestJson<PaginatedResponse<PersonalDataBreachRecordDto>>(
    `${orgApiPrefix(orgSlug)}/compliance/breach-records/${buildQueryString({ page })}`,
    options
  );

export const createBreachRecord = (
  orgSlug: string,
  payload: {
    incident_id: string;
    is_personal_data_breach?: boolean | null;
    gdpr_scope_applies?: boolean | null;
    risk_to_rights_and_freedoms?: boolean | null;
    high_risk_to_individuals?: boolean | null;
    awareness_at?: string | null;
    art33_decision_rationale?: string;
    supervisory_notice_status?: 'not_required' | 'pending' | 'draft' | 'submitted';
    art34_data_subject_notice_status?: 'not_required' | 'pending' | 'planned' | 'sent';
    affected_data_summary?: string;
    containment_and_remediation?: string;
  },
  options: BackendApiClientOptions
) =>
  enterpriseRequestJson<PersonalDataBreachRecordDto>(
    `${orgApiPrefix(orgSlug)}/compliance/breach-records/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
