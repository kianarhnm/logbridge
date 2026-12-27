/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  BackendApiClientOptions,
  executeApiRequest,
  extractApiErrorMessage,
} from './authApiService';

export class PolicyEngineApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = 'PolicyEngineApiError';
    this.status = status;
  }
}

export type PolicyCategoryValue =
  | 'availability'
  | 'error_rate'
  | 'latency'
  | 'resource_utilization'
  | 'alert_management'
  | 'incident_response'
  | 'reliability_slo';

export type PolicyStatusValue = 'enabled' | 'disabled' | 'archived';

export type PolicySeverityValue = 'debug' | 'info' | 'warning' | 'error' | 'critical';

export type PolicyEvaluationStatusValue =
  | 'matched'
  | 'not_matched'
  | 'insufficient_data'
  | 'unsupported'
  | 'evaluation_error';

export type PolicyExecutionStatusValue =
  | 'recommended'
  | 'pending_approval'
  | 'approved'
  | 'rejected'
  | 'executed'
  | 'failed'
  | 'skipped';

export type PolicyActionTypeValue =
  | 'create_alert'
  | 'create_incident_from_alert'
  | 'link_existing_incident'
  | 'recommend_action_item'
  | 'create_action_item'
  | 'require_human_review'
  | 'record_operational_recommendation';

export interface PolicyConditionSpecDto {
  condition_type: string;
  categories: PolicyCategoryValue[];
  label_en: string;
  label_fa: string;
  description_en: string;
  threshold_key: string;
  threshold_unit: string;
  default_threshold: number;
  min_threshold: number;
  max_threshold: number;
  data_source: string;
}

export interface PolicyActionSpecDto {
  action_type: PolicyActionTypeValue;
  label_en: string;
  label_fa: string;
  description_en: string;
  consequential: boolean;
  requires_approval_default: boolean;
  advisory_only: boolean;
}

export interface PolicyCatalogDto {
  execution_mode: 'on_demand';
  scheduler_enabled: boolean;
  scheduled_evaluation_note: string;
  categories: Array<{ value: PolicyCategoryValue; label: string }>;
  conditions: PolicyConditionSpecDto[];
  actions: PolicyActionSpecDto[];
  forbidden_actions: string[];
}

export interface PolicyOverviewDto {
  execution_mode: 'on_demand';
  scheduler_enabled: boolean;
  policies: {
    total: number;
    enabled: number;
    disabled: number;
    archived: number;
  };
  evaluations: {
    total: number;
    matched: number;
    insufficient_data: number;
    unsupported: number;
  };
  executions: {
    pending_approval: number;
    executed: number;
    recommended: number;
    failed: number;
  };
}

export interface OperationalPolicyDto {
  id: string;
  organization: string;
  service: string | null;
  service_slug: string | null;
  service_name: string | null;
  environment: string | null;
  environment_slug: string | null;
  name: string;
  description: string;
  category: PolicyCategoryValue;
  status: PolicyStatusValue;
  is_enabled: boolean;
  is_archived: boolean;
  severity: PolicySeverityValue;
  condition_config: Record<string, unknown>;
  evaluation_config: Record<string, unknown>;
  response_config: {
    actions?: Array<Record<string, unknown>>;
    require_approval?: boolean;
  };
  current_version: number;
  last_evaluated_at: string | null;
  archived_at: string | null;
  created_by: string;
  created_by_email: string | null;
  updated_by: string | null;
  updated_by_email: string | null;
  created_at: string;
  updated_at: string;
}

export interface PolicyRevisionDto {
  id: string;
  policy: string;
  version: number;
  name: string;
  description: string;
  category: PolicyCategoryValue;
  status: PolicyStatusValue;
  severity: PolicySeverityValue;
  condition_config: Record<string, unknown>;
  evaluation_config: Record<string, unknown>;
  response_config: Record<string, unknown>;
  change_summary: string;
  created_by: string;
  created_by_email: string | null;
  created_at: string;
}

export interface PolicyEvaluationDto {
  id: string;
  policy: string;
  policy_name: string;
  policy_category: PolicyCategoryValue;
  policy_revision: string;
  policy_version: number;
  service: string | null;
  service_slug: string | null;
  environment: string | null;
  environment_slug: string | null;
  condition_result: boolean | null;
  evaluation_status: PolicyEvaluationStatusValue;
  evaluated_at: string;
  execution_mode: 'on_demand';
  source_references: Record<string, unknown>;
  data_completeness: Record<string, unknown>;
  explanation: string;
  triggered_by: string | null;
  triggered_by_email: string | null;
  created_at: string;
}

export interface PolicyExecutionDto {
  id: string;
  policy: string;
  policy_name: string;
  policy_revision: string;
  policy_version: number;
  evaluation: string;
  evaluation_status: PolicyEvaluationStatusValue;
  action_type: PolicyActionTypeValue;
  action_config: Record<string, unknown>;
  status: PolicyExecutionStatusValue;
  requires_approval: boolean;
  target_type: string;
  target_id: string;
  result_summary: string;
  error_message: string;
  attempt_count: number;
  max_attempts: number;
  can_retry: boolean;
  decided_by: string | null;
  decided_by_email: string | null;
  decided_at: string | null;
  decision_note: string;
  executed_at: string | null;
  executed_by: string | null;
  executed_by_email: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreatePolicyPayload {
  name: string;
  description?: string;
  category: PolicyCategoryValue;
  severity: PolicySeverityValue;
  service_id?: string | null;
  environment_id?: string | null;
  condition_config: Record<string, unknown>;
  evaluation_config?: Record<string, unknown>;
  response_config?: Record<string, unknown>;
  enabled?: boolean;
  change_summary?: string;
}

export interface UpdatePolicyPayload {
  name?: string;
  description?: string;
  category?: PolicyCategoryValue;
  severity?: PolicySeverityValue;
  condition_config?: Record<string, unknown>;
  evaluation_config?: Record<string, unknown>;
  response_config?: Record<string, unknown>;
  change_summary?: string;
}

function buildQuery(params: Record<string, string | boolean | undefined>): string {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === '' || v === false) return;
    qs.set(k, String(v));
  });
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : '';
}

async function requestJson<T>(
  path: string,
  options: BackendApiClientOptions,
  init?: RequestInit
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new PolicyEngineApiError(response.status, extractApiErrorMessage(response.status, parsed));
  }
  return parsed as T;
}

export async function fetchPolicyCatalog(
  orgSlug: string,
  options: BackendApiClientOptions
): Promise<PolicyCatalogDto> {
  return requestJson<PolicyCatalogDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/catalog/`,
    options
  );
}

export async function fetchPolicyOverview(
  orgSlug: string,
  options: BackendApiClientOptions
): Promise<PolicyOverviewDto> {
  return requestJson<PolicyOverviewDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/overview/`,
    options
  );
}

export async function listOperationalPolicies(
  orgSlug: string,
  filters: { category?: string; status?: string; include_archived?: boolean },
  options: BackendApiClientOptions
): Promise<{ execution_mode: 'on_demand'; scheduler_enabled: boolean; results: OperationalPolicyDto[] }> {
  const q = buildQuery({
    category: filters.category,
    status: filters.status,
    include_archived: filters.include_archived,
  });
  return requestJson(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/${q}`,
    options
  );
}

export async function createOperationalPolicy(
  orgSlug: string,
  payload: CreatePolicyPayload,
  options: BackendApiClientOptions
): Promise<OperationalPolicyDto> {
  return requestJson<OperationalPolicyDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function updateOperationalPolicy(
  orgSlug: string,
  policyId: string,
  payload: UpdatePolicyPayload,
  options: BackendApiClientOptions
): Promise<OperationalPolicyDto> {
  return requestJson<OperationalPolicyDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/${encodeURIComponent(policyId)}/`,
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export async function setOperationalPolicyStatus(
  orgSlug: string,
  policyId: string,
  action: 'enable' | 'disable' | 'archive',
  changeSummary: string,
  options: BackendApiClientOptions
): Promise<OperationalPolicyDto> {
  return requestJson<OperationalPolicyDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/${encodeURIComponent(policyId)}/${action}/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ change_summary: changeSummary }),
    }
  );
}

export async function listPolicyRevisions(
  orgSlug: string,
  policyId: string,
  options: BackendApiClientOptions
): Promise<PolicyRevisionDto[]> {
  const data = await requestJson<{ results: PolicyRevisionDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/${encodeURIComponent(policyId)}/revisions/`,
    options
  );
  return data.results || [];
}

export async function evaluateOperationalPolicy(
  orgSlug: string,
  policyId: string,
  idempotencyKey: string | undefined,
  options: BackendApiClientOptions
): Promise<{
  created_new: boolean;
  execution_mode: 'on_demand';
  scheduler_enabled: boolean;
  evaluation: PolicyEvaluationDto;
  executions: PolicyExecutionDto[];
}> {
  return requestJson(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/${encodeURIComponent(policyId)}/evaluate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(idempotencyKey ? { idempotency_key: idempotencyKey } : {}),
    }
  );
}

export async function evaluateAllApplicablePolicies(
  orgSlug: string,
  category: string | undefined,
  options: BackendApiClientOptions
): Promise<{
  execution_mode: 'on_demand';
  scheduler_enabled: boolean;
  evaluated_count: number;
  results: Array<{
    policy_id: string;
    policy_name: string;
    evaluation_id: string;
    evaluation_status: PolicyEvaluationStatusValue;
    condition_result: boolean | null;
    explanation: string;
    executions_created: number;
    created_new: boolean;
  }>;
}> {
  return requestJson(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/evaluate/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(category ? { category } : {}),
    }
  );
}

export async function listPolicyEvaluations(
  orgSlug: string,
  filters: { policy_id?: string; evaluation_status?: string },
  options: BackendApiClientOptions
): Promise<PolicyEvaluationDto[]> {
  const q = buildQuery({
    policy_id: filters.policy_id,
    evaluation_status: filters.evaluation_status,
  });
  const data = await requestJson<{ results: PolicyEvaluationDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/evaluations/${q}`,
    options
  );
  return data.results || [];
}

export async function listPolicyExecutions(
  orgSlug: string,
  filters: { policy_id?: string; status?: string },
  options: BackendApiClientOptions
): Promise<PolicyExecutionDto[]> {
  const q = buildQuery({
    policy_id: filters.policy_id,
    status: filters.status,
  });
  const data = await requestJson<{ results: PolicyExecutionDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/executions/${q}`,
    options
  );
  return data.results || [];
}

export async function decidePolicyExecution(
  orgSlug: string,
  executionId: string,
  decision: 'approve' | 'reject',
  decisionNote: string,
  options: BackendApiClientOptions
): Promise<PolicyExecutionDto> {
  return requestJson<PolicyExecutionDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/executions/${encodeURIComponent(executionId)}/decide/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify({ decision, decision_note: decisionNote }),
    }
  );
}

export async function retryPolicyExecution(
  orgSlug: string,
  executionId: string,
  options: BackendApiClientOptions
): Promise<PolicyExecutionDto> {
  return requestJson<PolicyExecutionDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/policies/executions/${encodeURIComponent(executionId)}/retry/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}
