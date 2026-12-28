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

export type PolicyExceptionStatus = 'requested' | 'approved' | 'rejected' | 'expired' | 'revoked';

export interface PolicyExceptionDto {
  id: string;
  organization: string;
  policy: string;
  policy_name: string;
  policy_domain: 'operational' | 'security' | 'regulatory' | 'emergency';
  policy_is_mandatory: boolean;
  reason: string;
  compensating_controls: string;
  status: PolicyExceptionStatus;
  requested_by: string;
  requested_by_email: string;
  approved_by: string | null;
  approved_by_email: string | null;
  approved_at: string | null;
  expires_at: string;
  created_at: string;
  updated_at: string;
}

export async function listPolicyExceptions(
  orgSlug: string,
  filters: { page?: number; page_size?: number; status?: string; policy_id?: string },
  options: BackendApiClientOptions
): Promise<PaginatedResponse<PolicyExceptionDto>> {
  const qs = buildQueryString(filters);
  return enterpriseRequestJson<PaginatedResponse<PolicyExceptionDto>>(
    `${orgApiPrefix(orgSlug)}/policies/exceptions/${qs}`,
    options
  );
}

export async function createPolicyException(
  orgSlug: string,
  payload: {
    policy_id: string;
    reason: string;
    compensating_controls: string;
    expires_at: string;
  },
  options: BackendApiClientOptions
): Promise<PolicyExceptionDto> {
  return enterpriseRequestJson<PolicyExceptionDto>(
    `${orgApiPrefix(orgSlug)}/policies/exceptions/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function decidePolicyException(
  orgSlug: string,
  exceptionId: string,
  payload: { decision: 'approve' | 'reject'; notes?: string },
  options: BackendApiClientOptions
): Promise<PolicyExceptionDto> {
  return enterpriseRequestJson<PolicyExceptionDto>(
    `${orgApiPrefix(orgSlug)}/policies/exceptions/${encodeURIComponent(exceptionId)}/decide/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function revokePolicyException(
  orgSlug: string,
  exceptionId: string,
  reason: string,
  options: BackendApiClientOptions
): Promise<PolicyExceptionDto> {
  return enterpriseRequestJson<PolicyExceptionDto>(
    `${orgApiPrefix(orgSlug)}/policies/exceptions/${encodeURIComponent(exceptionId)}/revoke/`,
    options,
    { method: 'POST', body: JSON.stringify({ reason }) }
  );
}
