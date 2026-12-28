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

export type RemediationExecutionStatus =
  | 'proposed'
  | 'pending_approval'
  | 'approved'
  | 'blocked'
  | 'dry_run_completed'
  | 'executed_live'
  | 'failed'
  | 'rolled_back'
  | 'rejected';

export interface RemediationActionDefinitionDto {
  id: string;
  organization: string;
  code: string;
  name: string;
  description: string;
  action_tier: 1 | 2 | 3 | 4 | 5;
  target_scope_type: string;
  rollback_procedure: string;
  preconditions: Record<string, unknown>;
  adapter_name: string;
  live_connector_enabled: boolean;
  is_destructive: boolean;
  is_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface RemediationExecutionDto {
  id: string;
  organization: string;
  incident: string;
  incident_title: string;
  action_definition: string;
  action_code: string;
  action_name: string;
  target_asset: string | null;
  policy_evaluation: string | null;
  idempotency_key: string;
  action_tier_snapshot: number;
  actor_soc_tier_snapshot: string;
  is_dry_run: boolean;
  status: RemediationExecutionStatus;
  requested_by: string;
  requested_by_email: string;
  approved_by: string | null;
  approved_by_email: string | null;
  approval_rationale: string;
  approved_at: string | null;
  executed_at: string | null;
  expires_at: string | null;
  authorization_reason_code: string;
  outcome_summary: string;
  created_at: string;
  updated_at: string;
}

export async function listRemediationActions(
  orgSlug: string,
  options: BackendApiClientOptions,
  page = 1
): Promise<PaginatedResponse<RemediationActionDefinitionDto>> {
  return enterpriseRequestJson<PaginatedResponse<RemediationActionDefinitionDto>>(
    `${orgApiPrefix(orgSlug)}/remediation/actions/${buildQueryString({ page })}`,
    options
  );
}

export async function listRemediationExecutions(
  orgSlug: string,
  filters: { status?: string; page?: number },
  options: BackendApiClientOptions
): Promise<PaginatedResponse<RemediationExecutionDto>> {
  return enterpriseRequestJson<PaginatedResponse<RemediationExecutionDto>>(
    `${orgApiPrefix(orgSlug)}/remediation/executions/${buildQueryString(filters)}`,
    options
  );
}

export async function requestRemediationExecution(
  orgSlug: string,
  payload: {
    incident_id: string;
    action_definition_id: string;
    target_asset_id?: string | null;
    policy_evaluation_id?: string | null;
    idempotency_key: string;
    dry_run?: boolean;
    approval_rationale?: string;
  },
  options: BackendApiClientOptions
): Promise<RemediationExecutionDto> {
  return enterpriseRequestJson<RemediationExecutionDto>(
    `${orgApiPrefix(orgSlug)}/remediation/executions/`,
    options,
    { method: 'POST', body: JSON.stringify({ ...payload, dry_run: payload.dry_run ?? true }) }
  );
}

export async function approveRemediationExecution(
  orgSlug: string,
  executionId: string,
  rationale: string,
  options: BackendApiClientOptions
): Promise<RemediationExecutionDto> {
  return enterpriseRequestJson<RemediationExecutionDto>(
    `${orgApiPrefix(orgSlug)}/remediation/executions/${encodeURIComponent(executionId)}/approve/`,
    options,
    { method: 'POST', body: JSON.stringify({ rationale }) }
  );
}

export async function runRemediationDryRun(
  orgSlug: string,
  executionId: string,
  options: BackendApiClientOptions
): Promise<RemediationExecutionDto> {
  // Explicitly always dry_run: true — UI never attempts live connector overrides.
  return enterpriseRequestJson<RemediationExecutionDto>(
    `${orgApiPrefix(orgSlug)}/remediation/executions/${encodeURIComponent(executionId)}/dry-run/`,
    options,
    { method: 'POST', body: JSON.stringify({ dry_run: true }) }
  );
}

export const ACTION_TIER_META: Record<
  1 | 2 | 3 | 4 | 5,
  {
    code: string;
    labelFa: string;
    labelEn: string;
    tone: 'info' | 'success' | 'warning' | 'purple' | 'critical';
    noteFa: string;
    noteEn: string;
  }
> = {
  1: {
    code: 'TIER 1',
    labelFa: 'پیشنهاد فقط‌خواندنی',
    labelEn: 'Recommended Only',
    tone: 'info',
    noteFa: 'فقط توصیه ثبت می‌شود و هیچ اجرایی انجام نمی‌گردد.',
    noteEn: 'Recommendation only; never executes directly.',
  },
  2: {
    code: 'TIER 2',
    labelFa: 'مجاز در محدوده سیاست',
    labelEn: 'Auto-Authorized (Policy Scoped)',
    tone: 'success',
    noteFa: 'نیازمند قرارگیری در محدوده سیاست فعال و مجوز صریح است.',
    noteEn: 'Requires active policy scope and explicit pre-authorization.',
  },
  3: {
    code: 'TIER 3',
    labelFa: 'نیازمند تایید انسانی مستقل',
    labelEn: 'Human Approved (SoD)',
    tone: 'warning',
    noteFa: 'تاییدکننده نمی‌تواند درخواست‌دهنده باشد (تفکیک وظایف).',
    noteEn: 'Requires independent approver (approver ≠ requester).',
  },
  4: {
    code: 'TIER 4',
    labelFa: 'فقط SOC L3 + تایید مستقل',
    labelEn: 'L3 Only + Independent Approval',
    tone: 'purple',
    noteFa: 'داشتن نقش L3 به تنهایی مجوز اجرا نیست؛ مجوز صریح و تایید مستقل لازم است.',
    noteEn: 'SOC L3 role alone NEVER grants authority; requires explicit permission AND independent approval.',
  },
  5: {
    code: 'TIER 5',
    labelFa: 'ممنوع غیرقابل‌عبور',
    labelEn: 'Unconditionally Prohibited',
    tone: 'critical',
    noteFa: 'برای همه نقش‌ها (حتی مالک، ادمین و شرایط اضطراری) مسدود است.',
    noteEn: 'Blocked for ALL roles including org owners, platform admins, and emergencies.',
  },
};
