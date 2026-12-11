/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type { IncidentClientOptions } from './incidentApiService';
import { executeApiRequest, extractApiErrorMessage } from './authApiService';

export type ExpertAvailabilityStatus = 'available' | 'busy' | 'unavailable';

export type CollaborationRequestStatus =
  | 'draft'
  | 'requested'
  | 'invited'
  | 'accepted'
  | 'active'
  | 'rejected'
  | 'cancelled'
  | 'completed'
  | 'expired';

export type CollaborationResolutionStatus =
  | 'none'
  | 'submitted'
  | 'changes_requested'
  | 'approved';

export type KnowledgeArticleVisibility = 'private_organization' | 'public';
export type KnowledgeArticleStatus = 'draft' | 'approved' | 'published';

export type EvidenceCategory =
  | 'incident_summary'
  | 'timeline_events'
  | 'alerts'
  | 'log_events'
  | 'metric_series'
  | 'service_health';

export interface SkillDto {
  id: string;
  name: string;
  slug: string;
  description: string;
}

export interface ExpertSkillQualificationDto {
  id: string | null;
  skill_id: string;
  skill_name: string;
  skill_slug: string;
  is_verified: boolean;
  verified_at: string | null;
  verification_note: string;
  years_experience: number;
  proficiency_level: 'foundational' | 'proficient' | 'specialist' | 'principal';
}

export interface ExpertDiscoveryDto {
  id: string;
  expert_handle: string;
  headline: string;
  professional_summary: string;
  availability_status: ExpertAvailabilityStatus;
  years_of_experience?: number;
  specialty_modules?: string[];
  service_domains?: string[];
  skills: SkillDto[];
  skill_qualifications?: ExpertSkillQualificationDto[];
  verified_skill_count?: number;
  is_collaboration_permitted: boolean;
}

export interface ExpertOwnProfileDto {
  id: string;
  email: string;
  headline: string;
  professional_summary: string;
  availability_status: ExpertAvailabilityStatus;
  years_of_experience?: number;
  specialty_modules?: string[];
  service_domains?: string[];
  skills: SkillDto[];
  skill_qualifications?: ExpertSkillQualificationDto[];
  is_active: boolean;
  is_collaboration_permitted: boolean;
  is_eligible_for_collaboration: boolean;
  created_at: string;
  updated_at: string;
}

export interface ExpertMatchScoreBreakdownDto {
  skills: number;
  category: number;
  service_context: number;
  experience: number;
  availability: number;
}

export interface MissingOrUnverifiedQualificationDto {
  skill_slug: string;
  status: 'missing' | 'unverified';
  detail: string;
}

export interface ExpertMatchRecommendationDto {
  expert: ExpertDiscoveryDto;
  match_score: number;
  recommendation_tier: 'strong_match' | 'partial_match' | 'low_match' | 'ineligible' | 'unavailable';
  is_selectable: boolean;
  meets_org_requirements: boolean;
  score_breakdown: ExpertMatchScoreBreakdownDto;
  matched_verified_skills: string[];
  matched_unverified_skills: string[];
  missing_skills: string[];
  missing_or_unverified_qualifications: MissingOrUnverifiedQualificationDto[];
  unmet_requirements: string[];
  reasons: string[];
  warnings: string[];
  completed_collaborations_count: number;
}

export interface ExpertMatchCriteriaPayload {
  required_skill_slugs?: string[];
  required_technologies?: string[];
  minimum_experience_years?: number;
  require_verified_skills?: boolean;
  availability_status?: ExpertAvailabilityStatus | '';
  include_unavailable?: boolean;
  include_weak?: boolean;
  limit?: number;
}

export interface ExpertMatchResponseDto {
  incident_id: string;
  collaboration_request_id: string | null;
  has_matches: boolean;
  total_candidates_evaluated: number;
  auto_access_granted: boolean;
  no_match_reason: string;
  criteria_summary: {
    monitoring_module: string;
    affected_service: {
      id: string;
      slug: string;
      name: string;
      service_type: string;
      criticality: string;
    };
    upstream_services: Array<{ id: string; slug: string; name: string; service_type: string; dependency_type: string }>;
    downstream_services: Array<{ id: string; slug: string; name: string; service_type: string; dependency_type: string }>;
    rca_suspect_service: { id: string; slug: string; name: string; service_type: string } | null;
    required_skills: string[];
    minimum_experience_years: number;
    require_verified_skills: boolean;
    availability_filter: string | null;
  };
  results: ExpertMatchRecommendationDto[];
}

export interface CollaborationAccessGrantDto {
  id: string;
  expert_id?: string;
  incident_id?: string;
  approved_scope: Record<string, unknown>;
  starts_at: string;
  expires_at: string;
  revoked_at: string | null;
  revocation_reason?: string;
  status: 'active' | 'revoked' | 'expired';
  created_at?: string;
}

export interface EvidenceShareSummaryDto {
  id: string;
  version: number;
  shared_scope: {
    categories?: string[];
  } & Record<string, unknown>;
  redaction_summary?: {
    redacted_key_count?: number;
    redacted_keys?: string[];
    triggered_rules?: string[];
    categories?: string[];
  };
  content_digest: string;
  approved_by_email?: string;
  approved_at: string;
  is_active?: boolean;
}

export interface EvidenceShareDetailDto extends EvidenceShareSummaryDto {
  collaboration_request_id: string;
  incident_id: string;
  shared_payload: Record<string, unknown>;
}

export interface EvidencePreviewDto {
  collaboration_request_id: string;
  incident_id: string;
  shared_scope: {
    categories: EvidenceCategory[];
  };
  shared_payload: Record<string, unknown>;
  redaction_summary: {
    redacted_key_count: number;
    redacted_keys: string[];
    triggered_rules: string[];
    categories: string[];
  };
  content_digest: string;
}

export interface CollaborationRequestOrgDto {
  id: string;
  organization_id: string;
  incident_id: string;
  incident_title: string;
  incident_status: string;
  incident_severity: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_name: string | null;
  environment_slug: string | null;
  title: string;
  problem_description: string;
  is_open_marketplace?: boolean;
  published_to_marketplace_at?: string | null;
  budget_summary?: string;
  minimum_experience_years?: number;
  require_verified_skills?: boolean;
  required_technologies?: string[];
  status: CollaborationRequestStatus;
  required_skills: SkillDto[];
  selected_expert: ExpertDiscoveryDto | null;
  requested_by_email: string;
  invited_at: string | null;
  invitation_expires_at: string | null;
  accepted_at: string | null;
  activated_at: string | null;
  rejected_at: string | null;
  rejection_reason: string;
  cancelled_at: string | null;
  completed_at: string | null;
  resolution_status: CollaborationResolutionStatus;
  proposed_resolution_summary: string;
  proposed_root_cause: string;
  proposed_remediation_steps: string;
  resolution_submitted_at: string | null;
  resolution_reviewed_at: string | null;
  resolution_review_comment: string;
  active_grant: CollaborationAccessGrantDto | null;
  active_evidence_share: EvidenceShareSummaryDto | null;
  proposal_count?: number;
  created_at: string;
  updated_at: string;
}

export interface ExpertCollaborationDto {
  id: string;
  organization_name: string;
  incident_id: string;
  incident_title: string;
  incident_severity: string;
  incident_status: string;
  service_name: string;
  environment_name: string | null;
  environment_type: string | null;
  title: string;
  problem_description: string;
  is_open_marketplace?: boolean;
  published_to_marketplace_at?: string | null;
  budget_summary?: string;
  minimum_experience_years?: number;
  require_verified_skills?: boolean;
  required_technologies?: string[];
  status: CollaborationRequestStatus;
  required_skills: SkillDto[];
  invited_at: string | null;
  invitation_expires_at: string | null;
  accepted_at: string | null;
  activated_at: string | null;
  completed_at: string | null;
  resolution_status: CollaborationResolutionStatus;
  proposed_resolution_summary: string;
  proposed_root_cause: string;
  proposed_remediation_steps: string;
  resolution_submitted_at: string | null;
  resolution_reviewed_at: string | null;
  resolution_review_comment: string;
  grant: CollaborationAccessGrantDto | null;
  active_evidence_summary: EvidenceShareSummaryDto | null;
  created_at: string;
}

export type ProposalStatus = 'submitted' | 'accepted' | 'declined' | 'withdrawn';

export interface CollaborationProposalOrgDto {
  id: string;
  collaboration_request_id: string;
  expert: ExpertDiscoveryDto;
  proposed_rate: string;
  estimated_hours: string;
  cover_note: string;
  proposed_approach: string;
  status: ProposalStatus;
  reviewed_at: string | null;
  reviewed_by_email: string | null;
  review_comment: string;
  created_at: string;
  updated_at: string;
}

export interface MarketplaceOpportunityDto {
  id: string;
  organization_name: string;
  incident_severity: string;
  monitoring_module: string;
  service_name: string;
  environment_type: string | null;
  title: string;
  problem_description: string;
  budget_summary: string;
  required_skills: SkillDto[];
  published_to_marketplace_at: string | null;
  invitation_expires_at: string | null;
  active_evidence_summary: EvidenceShareSummaryDto | null;
  submitted_proposal_count: number;
}

export interface ExpertProposalOwnDto {
  id: string;
  collaboration_request_id: string;
  organization_name: string;
  collaboration_title: string;
  collaboration_status: string;
  incident_severity: string;
  service_name: string;
  proposed_rate: string;
  estimated_hours: string;
  cover_note: string;
  proposed_approach: string;
  status: ProposalStatus;
  reviewed_at: string | null;
  review_comment: string;
  created_at: string;
  updated_at: string;
}

export interface CollaborationMessageDto {
  id: string;
  collaboration_request_id: string;
  sender_role: 'organization' | 'expert' | 'system';
  sender_label: string;
  message_type: 'note' | 'question' | 'finding' | 'system';
  content: string;
  created_at: string;
}

export interface KnowledgeArticleOrgDto {
  id: string;
  organization_id: string;
  title: string;
  problem_summary: string;
  symptoms: string;
  root_cause: string;
  resolution_steps: string;
  applicable_modules: string[];
  source_incident_id: string | null;
  source_collaboration_id: string | null;
  visibility: KnowledgeArticleVisibility;
  status: KnowledgeArticleStatus;
  created_by_email: string;
  approved_by_email: string | null;
  approved_at: string | null;
  published_by_email: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PublicKnowledgeArticleDto {
  id: string;
  title: string;
  problem_summary: string;
  symptoms: string;
  root_cause: string;
  resolution_steps: string;
  applicable_modules: string[];
  published_at: string | null;
}

export class CollaborationApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'CollaborationApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildQuery(
  params: Record<string, string | number | boolean | undefined | null>
): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      sp.set(key, String(value));
    }
  });
  const encoded = sp.toString();
  return encoded ? `?${encoded}` : '';
}

async function requestJson<T>(
  path: string,
  options: IncidentClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);

  if (!response.ok) {
    throw new CollaborationApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }

  return parsed as T;
}

function extractResults<T>(payload: unknown): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (payload && typeof payload === 'object') {
    const obj = payload as { results?: unknown };
    if (Array.isArray(obj.results)) return obj.results as T[];
  }
  return [];
}

// ---------------------------------------------------------------------------
// Organization-Scoped Collaboration Endpoints
// ---------------------------------------------------------------------------

export async function discoverOrganizationExperts(
  orgSlug: string,
  filters: {
    skills?: string;
    availability_status?: string;
    incident_id?: string;
    search?: string;
  } = {},
  options: IncidentClientOptions = {}
): Promise<ExpertDiscoveryDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/experts/${query}`,
    options
  );
  return extractResults<ExpertDiscoveryDto>(data);
}

export async function matchExpertsForIncident(
  orgSlug: string,
  incidentId: string,
  criteria: ExpertMatchCriteriaPayload = {},
  options: IncidentClientOptions = {}
): Promise<ExpertMatchResponseDto> {
  return requestJson<ExpertMatchResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/match-experts/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(criteria),
    }
  );
}

export async function matchExpertsForCollaboration(
  orgSlug: string,
  collabId: string,
  criteria: ExpertMatchCriteriaPayload = {},
  options: IncidentClientOptions = {}
): Promise<ExpertMatchResponseDto> {
  return requestJson<ExpertMatchResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/match-experts/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(criteria),
    }
  );
}

export async function listOrganizationCollaborations(
  orgSlug: string,
  filters: { incident_id?: string; status?: string } = {},
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${query}`,
    options
  );
  return extractResults<CollaborationRequestOrgDto>(data);
}

export async function createOrganizationCollaboration(
  orgSlug: string,
  payload: {
    incident_id: string;
    title: string;
    problem_description: string;
    required_skill_slugs?: string[];
    required_technologies?: string[];
    minimum_experience_years?: number;
    require_verified_skills?: boolean;
    selected_expert_id?: string | null;
    send_invite?: boolean;
    invitation_expires_hours?: number;
  },
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.collaboration;
}

export async function getOrganizationCollaboration(
  orgSlug: string,
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/`,
    options
  );
  return data.collaboration;
}

export async function inviteExpertToCollaboration(
  orgSlug: string,
  collabId: string,
  payload: { selected_expert_id: string; invitation_expires_hours?: number },
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/invite/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.collaboration;
}

export async function previewCollaborationEvidence(
  orgSlug: string,
  collabId: string,
  categories: EvidenceCategory[],
  options: IncidentClientOptions = {}
): Promise<EvidencePreviewDto> {
  const data = await requestJson<{ preview: EvidencePreviewDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/evidence-preview/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ shared_scope: { categories } }),
    }
  );
  return data.preview;
}

export async function listCollaborationEvidenceShares(
  orgSlug: string,
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<EvidenceShareSummaryDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/evidence-shares/`,
    options
  );
  return extractResults<EvidenceShareSummaryDto>(data);
}

export async function approveCollaborationEvidenceShare(
  orgSlug: string,
  collabId: string,
  categories: EvidenceCategory[],
  options: IncidentClientOptions = {}
): Promise<EvidenceShareDetailDto> {
  const data = await requestJson<{ evidence_share: EvidenceShareDetailDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/evidence-shares/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ shared_scope: { categories } }),
    }
  );
  return data.evidence_share;
}

export async function listOrgCollaborationMessages(
  orgSlug: string,
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<CollaborationMessageDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/messages/`,
    options
  );
  return extractResults<CollaborationMessageDto>(data);
}

export async function postOrgCollaborationMessage(
  orgSlug: string,
  collabId: string,
  payload: { content: string; message_type?: 'note' | 'question' | 'finding' },
  options: IncidentClientOptions = {}
): Promise<CollaborationMessageDto> {
  const data = await requestJson<{ message: CollaborationMessageDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/messages/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.message;
}

export async function reviewCollaborationResolution(
  orgSlug: string,
  collabId: string,
  payload: {
    decision: 'approve' | 'request_changes';
    comment?: string;
    complete_collaboration?: boolean;
  },
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/review-resolution/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.collaboration;
}

export async function revokeCollaborationAccess(
  orgSlug: string,
  collabId: string,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/revoke-access/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.collaboration;
}

export async function cancelCollaborationRequest(
  orgSlug: string,
  collabId: string,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/cancel/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }
  );
  return data.collaboration;
}

export async function completeCollaborationRequest(
  orgSlug: string,
  collabId: string,
  note = '',
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/complete/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ note }),
    }
  );
  return data.collaboration;
}

// ---------------------------------------------------------------------------
// Knowledge Base Endpoints (Organization + Public Sanitized KB)
// ---------------------------------------------------------------------------

export async function listOrgKnowledgeArticles(
  orgSlug: string,
  filters: {
    status?: string;
    visibility?: string;
    source_incident_id?: string;
    search?: string;
  } = {},
  options: IncidentClientOptions = {}
): Promise<KnowledgeArticleOrgDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/knowledge-articles/${query}`,
    options
  );
  return extractResults<KnowledgeArticleOrgDto>(data);
}

export async function createOrgKnowledgeArticle(
  orgSlug: string,
  payload: {
    title: string;
    problem_summary: string;
    symptoms?: string;
    root_cause: string;
    resolution_steps: string;
    applicable_modules?: string[];
    source_incident_id?: string | null;
    source_collaboration_id?: string | null;
  },
  options: IncidentClientOptions = {}
): Promise<KnowledgeArticleOrgDto> {
  const data = await requestJson<{ article: KnowledgeArticleOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/knowledge-articles/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.article;
}

export async function approveOrgKnowledgeArticle(
  orgSlug: string,
  articleId: string,
  options: IncidentClientOptions = {}
): Promise<KnowledgeArticleOrgDto> {
  const data = await requestJson<{ article: KnowledgeArticleOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/knowledge-articles/${encodeURIComponent(articleId)}/approve/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.article;
}

export async function publishOrgKnowledgeArticle(
  orgSlug: string,
  articleId: string,
  visibility: KnowledgeArticleVisibility,
  options: IncidentClientOptions = {}
): Promise<KnowledgeArticleOrgDto> {
  const data = await requestJson<{ article: KnowledgeArticleOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/knowledge-articles/${encodeURIComponent(articleId)}/publish/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ visibility }),
    }
  );
  return data.article;
}

export async function listPublicKnowledgeArticles(
  filters: { search?: string; module?: string } = {},
  options: IncidentClientOptions = {}
): Promise<PublicKnowledgeArticleDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/knowledge/public/${query}`,
    options
  );
  return extractResults<PublicKnowledgeArticleDto>(data);
}

export async function getPublicKnowledgeArticle(
  articleId: string,
  options: IncidentClientOptions = {}
): Promise<PublicKnowledgeArticleDto> {
  const data = await requestJson<{ article: PublicKnowledgeArticleDto }>(
    `/api/v1/knowledge/public/${encodeURIComponent(articleId)}/`,
    options
  );
  return data.article;
}

// ---------------------------------------------------------------------------
// External Expert Workspace Endpoints
// ---------------------------------------------------------------------------

export async function listExpertSkillCatalog(
  search = '',
  options: IncidentClientOptions = {}
): Promise<SkillDto[]> {
  const query = buildQuery({ search });
  const data = await requestJson<unknown>(
    `/api/v1/expert/skills/${query}`,
    options
  );
  return extractResults<SkillDto>(data);
}

export async function getOwnExpertProfile(
  options: IncidentClientOptions = {}
): Promise<ExpertOwnProfileDto> {
  const data = await requestJson<{ expert_profile: ExpertOwnProfileDto }>(
    '/api/v1/expert/profile/',
    options
  );
  return data.expert_profile;
}

export async function saveOwnExpertProfile(
  payload: {
    headline?: string;
    professional_summary?: string;
    availability_status?: ExpertAvailabilityStatus;
    years_of_experience?: number;
    specialty_modules?: string[];
    service_domains?: string[];
    skill_slugs?: string[];
    skill_qualifications?: Array<{
      slug: string;
      name?: string;
      years_experience?: number;
      proficiency_level?: 'foundational' | 'proficient' | 'specialist' | 'principal';
    }>;
  },
  options: IncidentClientOptions = {},
  method: 'POST' | 'PATCH' = 'POST'
): Promise<ExpertOwnProfileDto> {
  const data = await requestJson<{ expert_profile: ExpertOwnProfileDto }>(
    '/api/v1/expert/profile/',
    options,
    {
      method,
      body: JSON.stringify(payload),
    }
  );
  return data.expert_profile;
}

export async function listExpertInvitations(
  options: IncidentClientOptions = {}
): Promise<ExpertCollaborationDto[]> {
  const data = await requestJson<unknown>('/api/v1/expert/invitations/', options);
  return extractResults<ExpertCollaborationDto>(data);
}

export async function listExpertCollaborations(
  options: IncidentClientOptions = {}
): Promise<ExpertCollaborationDto[]> {
  const data = await requestJson<unknown>('/api/v1/expert/collaborations/', options);
  return extractResults<ExpertCollaborationDto>(data);
}

export async function getExpertCollaborationDetail(
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<{
  collaboration: ExpertCollaborationDto;
  grant: CollaborationAccessGrantDto | null;
}> {
  return requestJson<{
    collaboration: ExpertCollaborationDto;
    grant: CollaborationAccessGrantDto | null;
  }>(`/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/`, options);
}

export async function acceptExpertInvitation(
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<{
  collaboration: ExpertCollaborationDto;
  grant: CollaborationAccessGrantDto;
}> {
  return requestJson<{
    collaboration: ExpertCollaborationDto;
    grant: CollaborationAccessGrantDto;
  }>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/accept/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}

export async function rejectExpertInvitation(
  collabId: string,
  reason = '',
  options: IncidentClientOptions = {}
): Promise<ExpertCollaborationDto> {
  const data = await requestJson<{ collaboration: ExpertCollaborationDto }>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/reject/`,
    options,
    { method: 'POST', body: JSON.stringify({ reason }) }
  );
  return data.collaboration;
}

export async function getExpertApprovedEvidence(
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<EvidenceShareDetailDto | null> {
  const data = await requestJson<{ evidence_share: EvidenceShareDetailDto | null }>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/evidence/`,
    options
  );
  return data.evidence_share;
}

export async function listExpertCollaborationMessages(
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<CollaborationMessageDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/messages/`,
    options
  );
  return extractResults<CollaborationMessageDto>(data);
}

export async function postExpertCollaborationMessage(
  collabId: string,
  payload: { content: string; message_type?: 'note' | 'question' | 'finding' },
  options: IncidentClientOptions = {}
): Promise<CollaborationMessageDto> {
  const data = await requestJson<{ message: CollaborationMessageDto }>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/messages/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.message;
}

export async function submitExpertResolution(
  collabId: string,
  payload: {
    proposed_resolution_summary: string;
    proposed_root_cause: string;
    proposed_remediation_steps: string;
  },
  options: IncidentClientOptions = {}
): Promise<ExpertCollaborationDto> {
  const data = await requestJson<{ collaboration: ExpertCollaborationDto }>(
    `/api/v1/expert/collaborations/${encodeURIComponent(collabId)}/submit-resolution/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.collaboration;
}

// ---------------------------------------------------------------------------
// Phase 3.1 — Expert Marketplace & Proposal Workflow Endpoints
// ---------------------------------------------------------------------------

export async function publishCollaborationToMarketplace(
  orgSlug: string,
  collabId: string,
  payload: { budget_summary?: string; invitation_expires_hours?: number } = {},
  options: IncidentClientOptions = {}
): Promise<CollaborationRequestOrgDto> {
  const data = await requestJson<{ collaboration: CollaborationRequestOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/publish-marketplace/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.collaboration;
}

export async function listCollaborationProposals(
  orgSlug: string,
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<CollaborationProposalOrgDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/proposals/`,
    options
  );
  return extractResults<CollaborationProposalOrgDto>(data);
}

export async function acceptCollaborationProposal(
  orgSlug: string,
  collabId: string,
  proposalId: string,
  payload: { comment?: string; grant_duration_hours?: number } = {},
  options: IncidentClientOptions = {}
): Promise<{
  collaboration: CollaborationRequestOrgDto;
  proposal: CollaborationProposalOrgDto;
  grant: CollaborationAccessGrantDto;
}> {
  return requestJson<{
    collaboration: CollaborationRequestOrgDto;
    proposal: CollaborationProposalOrgDto;
    grant: CollaborationAccessGrantDto;
  }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/proposals/${encodeURIComponent(proposalId)}/accept/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function declineCollaborationProposal(
  orgSlug: string,
  collabId: string,
  proposalId: string,
  comment = '',
  options: IncidentClientOptions = {}
): Promise<CollaborationProposalOrgDto> {
  const data = await requestJson<{ proposal: CollaborationProposalOrgDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/collaborations/${encodeURIComponent(collabId)}/proposals/${encodeURIComponent(proposalId)}/decline/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ comment }),
    }
  );
  return data.proposal;
}

export async function listExpertOpportunities(
  filters: { module?: string; skill?: string; search?: string } = {},
  options: IncidentClientOptions = {}
): Promise<MarketplaceOpportunityDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(`/api/v1/expert/opportunities/${query}`, options);
  return extractResults<MarketplaceOpportunityDto>(data);
}

export async function getExpertOpportunityDetail(
  collabId: string,
  options: IncidentClientOptions = {}
): Promise<{
  opportunity: MarketplaceOpportunityDto;
  evidence_share: EvidenceShareDetailDto;
  own_proposal: ExpertProposalOwnDto | null;
}> {
  return requestJson<{
    opportunity: MarketplaceOpportunityDto;
    evidence_share: EvidenceShareDetailDto;
    own_proposal: ExpertProposalOwnDto | null;
  }>(`/api/v1/expert/opportunities/${encodeURIComponent(collabId)}/`, options);
}

export async function submitExpertOpportunityProposal(
  collabId: string,
  payload: {
    proposed_rate?: string;
    estimated_hours?: string;
    cover_note: string;
    proposed_approach: string;
  },
  options: IncidentClientOptions = {}
): Promise<ExpertProposalOwnDto> {
  const data = await requestJson<{ proposal: ExpertProposalOwnDto }>(
    `/api/v1/expert/opportunities/${encodeURIComponent(collabId)}/proposals/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.proposal;
}

export async function listOwnExpertProposals(
  options: IncidentClientOptions = {}
): Promise<ExpertProposalOwnDto[]> {
  const data = await requestJson<unknown>('/api/v1/expert/proposals/', options);
  return extractResults<ExpertProposalOwnDto>(data);
}

export async function withdrawExpertProposal(
  proposalId: string,
  options: IncidentClientOptions = {}
): Promise<ExpertProposalOwnDto> {
  const data = await requestJson<{ proposal: ExpertProposalOwnDto }>(
    `/api/v1/expert/proposals/${encodeURIComponent(proposalId)}/withdraw/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.proposal;
}
