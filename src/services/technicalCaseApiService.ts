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

export type TechnicalCaseStatus =
  | 'draft'
  | 'sanitizing'
  | 'sanitization_approved'
  | 'ready_for_matching'
  | 'active_collaboration'
  | 'resolved'
  | 'closed';

export interface TechnicalCaseDto {
  id: string;
  organization: string;
  incident: string;
  incident_title: string;
  title: string;
  diagnostic_summary: string;
  technical_scope: string;
  required_skill_slugs: string[];
  status: TechnicalCaseStatus;
  approved_evidence_share: string | null;
  sanitization_method_version: string;
  original_artifact_sha256: string;
  sanitized_artifact_sha256: string;
  sanitization_approved_by: string | null;
  sanitization_approved_by_email: string | null;
  sanitization_approved_at: string | null;
  nda_required: boolean;
  resolution_summary: string;
  resolved_at: string | null;
  created_by: string;
  created_by_email: string;
  created_at: string;
  updated_at: string;
}

export async function listTechnicalCases(
  orgSlug: string,
  filters: { page?: number; page_size?: number; incident_id?: string; status?: string },
  options: BackendApiClientOptions
): Promise<PaginatedResponse<TechnicalCaseDto>> {
  const qs = buildQueryString(filters);
  return enterpriseRequestJson<PaginatedResponse<TechnicalCaseDto>>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${qs}`,
    options
  );
}

export async function getTechnicalCase(
  orgSlug: string,
  caseId: string,
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/`,
    options
  );
}

export async function createTechnicalCase(
  orgSlug: string,
  payload: {
    incident_id: string;
    title: string;
    diagnostic_summary?: string;
    technical_scope?: string;
    required_skill_slugs?: string[];
    nda_required?: boolean;
  },
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function updateTechnicalCase(
  orgSlug: string,
  caseId: string,
  payload: {
    title?: string;
    diagnostic_summary?: string;
    technical_scope?: string;
    required_skill_slugs?: string[];
    status?: 'draft' | 'sanitizing' | 'ready_for_matching' | 'closed';
    nda_required?: boolean;
  },
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
}

export async function approveTechnicalCaseSanitization(
  orgSlug: string,
  caseId: string,
  payload: {
    sanitization_method_version?: string;
    original_artifact_sha256?: string;
    sanitized_artifact_sha256: string;
  },
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/approve-sanitization/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function attachTechnicalCaseEvidenceShare(
  orgSlug: string,
  caseId: string,
  evidenceShareId: string,
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/attach-evidence-share/`,
    options,
    { method: 'POST', body: JSON.stringify({ evidence_share_id: evidenceShareId }) }
  );
}

export async function createCollaborationFromTechnicalCase(
  orgSlug: string,
  caseId: string,
  payload: {
    title?: string;
    problem_description?: string;
    is_open_marketplace?: boolean;
  },
  options: BackendApiClientOptions
): Promise<{
  collaboration_request_id: string;
  technical_case_id: string;
  incident_id: string;
  status: string;
}> {
  return enterpriseRequestJson(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/create-collaboration/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function resolveTechnicalCase(
  orgSlug: string,
  caseId: string,
  resolutionSummary: string,
  options: BackendApiClientOptions
): Promise<TechnicalCaseDto> {
  return enterpriseRequestJson<TechnicalCaseDto>(
    `${orgApiPrefix(orgSlug)}/technical-cases/${encodeURIComponent(caseId)}/resolve/`,
    options,
    { method: 'POST', body: JSON.stringify({ resolution_summary: resolutionSummary }) }
  );
}
