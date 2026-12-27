/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  type BackendApiClientOptions,
} from './authApiService';

export type BurnRateState = 'normal' | 'elevated' | 'rapid' | 'exhausted' | 'insufficient_data';
export type GovernanceSloStatus = 'active' | 'paused' | 'archived';
export type PolicySeverity = 'info' | 'warning' | 'error' | 'critical';
export type ReviewItemStatus = 'open' | 'acknowledged' | 'dismissed' | 'resolved';
export type PolicyConditionCode =
  | 'budget_warning'
  | 'critical_burn_rate'
  | 'slo_breach'
  | 'budget_exhausted'
  | 'insufficient_data';

export interface BurnRateThresholdsRationaleDto {
  normal_max: number;
  elevated_min: number;
  rapid_min: number;
  critical_min: number;
  explanation: string;
}

export interface SloMeasurementModelDto {
  sli_type: 'availability' | 'error_rate' | 'latency';
  formula: string;
  good_events: number;
  bad_events: number;
  total_events: number;
  data_completeness_pct: number;
  min_events_required: number;
  insufficient_data: boolean;
}

export interface GovernanceDashboardItemDto {
  slo_id: string;
  name: string;
  status: GovernanceSloStatus;
  current_version: number;
  effective_start_at: string | null;
  effective_end_at: string | null;
  paused_at: string | null;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_id: string | null;
  environment_slug: string | null;
  sli_type: 'availability' | 'error_rate' | 'latency';
  target_pct: number;
  window_days: number;
  data_status: string;
  sli_value: number | null;
  allowed_error_budget_pct: number;
  consumed_error_budget_pct: number | null;
  remaining_error_budget_pct: number | null;
  remaining_budget_share_pct: number | null;
  burn_rate: number | null;
  short_window_burn_rate: number | null;
  burn_rate_state: BurnRateState;
  window_coverage_pct: number;
  is_incomplete_window: boolean;
  is_confirmed_breach: boolean;
  measurement_model: SloMeasurementModelDto;
  policy_warnings_count: number;
  last_evaluated_at: string | null;
  active_incident_id: string | null;
  daily_series: Array<{
    date: string;
    sli_value: number | null;
    consumed_error_budget_pct: number | null;
    good_events: number;
    bad_events: number;
    total_events: number;
  }>;
}

export interface SloGovernanceDashboardDto {
  generated_at: string;
  summary: {
    total_slos: number;
    active_slos: number;
    paused_slos: number;
    archived_slos: number;
    healthy_slos: number;
    approaching_exhaustion: number;
    exhausted_slos: number;
    burn_rate_warnings: number;
    confirmed_breaches: number;
    provisional_breaches: number;
    insufficient_data: number;
    open_policy_reviews: number;
    enabled_policies: number;
  };
  burn_rate_thresholds_rationale: BurnRateThresholdsRationaleDto;
  data_completeness_warnings: Array<{
    slo_id: string;
    slo_name: string;
    service_slug: string;
    data_status: string;
    window_coverage_pct: number;
    reason: string;
  }>;
  total: number;
  limit: number;
  offset: number;
  results: GovernanceDashboardItemDto[];
}

export interface SloPolicyRevisionDto {
  id: string;
  slo_id: string;
  version: number;
  sli_type: string;
  target_pct: number;
  window_days: number;
  evaluation_config: Record<string, unknown>;
  status: GovernanceSloStatus;
  effective_from: string;
  effective_until: string | null;
  change_reason: string;
  changed_by_email: string | null;
  created_at: string;
}

export interface ReliabilityPolicyDto {
  id: string;
  organization_id: string;
  service_id: string | null;
  service_slug: string | null;
  service_name: string | null;
  environment_id: string | null;
  environment_slug: string | null;
  name: string;
  description: string;
  is_enabled: boolean;
  warning_budget_consumed_pct: number;
  elevated_burn_rate_threshold: number;
  rapid_burn_rate_threshold: number;
  critical_burn_rate_threshold: number;
  min_window_coverage_pct: number;
  warning_severity: PolicySeverity;
  critical_severity: PolicySeverity;
  trigger_actions_guidance: Record<string, string>;
  created_at: string;
  updated_at: string;
}

export interface ReliabilityPolicyReviewItemDto {
  id: string;
  policy_id: string;
  policy_name: string;
  slo_id: string;
  slo_name: string;
  service_id: string;
  service_slug: string;
  service_name: string;
  environment_slug: string | null;
  condition_code: PolicyConditionCode;
  severity: PolicySeverity;
  title: string;
  explanation: string;
  recommended_action: string;
  status: ReviewItemStatus;
  is_system_recommendation: boolean;
  metadata: Record<string, unknown>;
  operator_note: string;
  acknowledged_by_email: string | null;
  acknowledged_at: string | null;
  resolved_by_email: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface ServiceReliabilityDetailDto {
  generated_at: string;
  window_days: number;
  service: {
    id: string;
    slug: string;
    name: string;
    environment_id: string | null;
    environment_slug: string | null;
  };
  burn_rate_thresholds_rationale: BurnRateThresholdsRationaleDto;
  slos: Array<{
    id: string;
    name: string;
    status: GovernanceSloStatus;
    current_version: number;
    sli_type: 'availability' | 'error_rate' | 'latency';
    target_pct: number;
    window_days: number;
    environment_slug: string | null;
    data_status: string;
    sli_value: number | null;
    allowed_error_budget_pct: number;
    consumed_error_budget_pct: number | null;
    remaining_error_budget_pct: number | null;
    remaining_budget_share_pct: number | null;
    burn_rate: number | null;
    short_window_burn_rate: number | null;
    burn_rate_state: BurnRateState;
    window_coverage_pct: number;
    is_incomplete_window: boolean;
    is_confirmed_breach: boolean;
    measurement_model: SloMeasurementModelDto;
    daily_series: Array<{ date: string; sli_value: number | null; consumed_error_budget_pct: number | null }>;
    evaluated_at: string | null;
  }>;
  recent_revisions: Array<{
    id: string;
    slo_id: string;
    slo_name: string;
    version: number;
    sli_type: string;
    target_pct: number;
    window_days: number;
    status: GovernanceSloStatus;
    effective_from: string;
    effective_until: string | null;
    change_reason: string;
  }>;
  related_incidents: Array<{
    id: string;
    title: string;
    status: string;
    severity: string;
    created_at: string;
    slo_context: {
      relation_type: 'confirmed_link' | 'temporal_correlation';
      slo_id: string;
      slo_name: string;
      data_status: string;
      burn_rate: number | null;
      consumed_error_budget_pct: number | null;
      is_confirmed_breach: boolean;
      evaluated_at: string;
    } | null;
  }>;
  recurrence_summary: {
    confirmed_recurrence_links: number;
    note: string;
  };
  action_items_summary: {
    total: number;
    open: number;
    pending_verification: number;
    verified: number;
  };
  policy_warnings: Array<{
    policy_id: string;
    policy_name: string;
    slo_id: string;
    slo_name: string;
    condition_code: PolicyConditionCode;
    severity: PolicySeverity;
    title: string;
    explanation: string;
    recommended_action: string;
    confirmed_breach: boolean;
  }>;
  open_policy_reviews: number;
  recommended_followups: string[];
}

export class SloGovernanceApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'SloGovernanceApiError';
    this.status = status;
    this.payload = payload;
  }
}

function orgPath(orgSlug: string, suffix: string): string {
  return `/api/v1/organizations/${encodeURIComponent(orgSlug)}/${suffix}`;
}

async function requestJson<T>(
  path: string,
  options: BackendApiClientOptions,
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new SloGovernanceApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export async function fetchSloGovernanceDashboard(
  options: BackendApiClientOptions,
  orgSlug: string,
  params?: {
    service_id?: string;
    status?: string;
    data_status?: string;
    limit?: number;
    offset?: number;
  }
): Promise<SloGovernanceDashboardDto> {
  const qs = new URLSearchParams();
  if (params?.service_id) qs.set('service_id', params.service_id);
  if (params?.status) qs.set('status', params.status);
  if (params?.data_status) qs.set('data_status', params.data_status);
  if (params?.limit != null) qs.set('limit', String(params.limit));
  if (params?.offset != null) qs.set('offset', String(params.offset));
  const suffix = `slos/governance/dashboard/${qs.toString() ? `?${qs.toString()}` : ''}`;
  return requestJson<SloGovernanceDashboardDto>(orgPath(orgSlug, suffix), options, {
    method: 'GET',
  });
}

export async function fetchServiceReliabilityDetail(
  options: BackendApiClientOptions,
  orgSlug: string,
  serviceId: string,
  windowDays = 30
): Promise<ServiceReliabilityDetailDto> {
  return requestJson<ServiceReliabilityDetailDto>(
    orgPath(orgSlug, `slos/services/${encodeURIComponent(serviceId)}/reliability/?window_days=${windowDays}`),
    options,
    { method: 'GET' }
  );
}

export async function pauseSloApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  sloId: string,
  reason = ''
): Promise<unknown> {
  return requestJson(orgPath(orgSlug, `slos/${encodeURIComponent(sloId)}/pause/`), options, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function resumeSloApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  sloId: string,
  reason = ''
): Promise<unknown> {
  return requestJson(orgPath(orgSlug, `slos/${encodeURIComponent(sloId)}/resume/`), options, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function fetchSloRevisions(
  options: BackendApiClientOptions,
  orgSlug: string,
  sloId: string
): Promise<{ slo_id: string; current_version: number; total: number; results: SloPolicyRevisionDto[] }> {
  return requestJson(orgPath(orgSlug, `slos/${encodeURIComponent(sloId)}/revisions/`), options, {
    method: 'GET',
  });
}

export async function fetchReliabilityPolicies(
  options: BackendApiClientOptions,
  orgSlug: string
): Promise<{ total: number; results: ReliabilityPolicyDto[] }> {
  return requestJson(orgPath(orgSlug, 'reliability-policies/'), options, {
    method: 'GET',
  });
}

export async function createReliabilityPolicyApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  payload: {
    name: string;
    description?: string;
    warning_budget_consumed_pct?: number;
    elevated_burn_rate_threshold?: number;
    rapid_burn_rate_threshold?: number;
    critical_burn_rate_threshold?: number;
    min_window_coverage_pct?: number;
  }
): Promise<ReliabilityPolicyDto> {
  return requestJson<ReliabilityPolicyDto>(orgPath(orgSlug, 'reliability-policies/'), options, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateReliabilityPolicyApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  policyId: string,
  payload: Partial<{ is_enabled: boolean; archive: boolean; warning_budget_consumed_pct: number }>
): Promise<ReliabilityPolicyDto> {
  return requestJson<ReliabilityPolicyDto>(
    orgPath(orgSlug, `reliability-policies/${encodeURIComponent(policyId)}/`),
    options,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export async function evaluateReliabilityPoliciesApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  persistReviewItems = true
): Promise<{
  evaluated_at: string;
  policies_count: number;
  slos_evaluated: number;
  triggers_count: number;
  review_items_created: number;
  advisory_only: boolean;
}> {
  return requestJson(orgPath(orgSlug, 'reliability-policies/evaluate/'), options, {
    method: 'POST',
    body: JSON.stringify({ persist_review_items: persistReviewItems }),
  });
}

export async function fetchPolicyReviewItems(
  options: BackendApiClientOptions,
  orgSlug: string,
  status?: string
): Promise<{ total: number; results: ReliabilityPolicyReviewItemDto[] }> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : '';
  return requestJson(orgPath(orgSlug, `reliability-policies/review-items/${qs}`), options, {
    method: 'GET',
  });
}

export async function decidePolicyReviewItemApi(
  options: BackendApiClientOptions,
  orgSlug: string,
  itemId: string,
  decision: 'acknowledged' | 'dismissed' | 'resolved',
  note = ''
): Promise<ReliabilityPolicyReviewItemDto> {
  return requestJson<ReliabilityPolicyReviewItemDto>(
    orgPath(orgSlug, `reliability-policies/review-items/${encodeURIComponent(itemId)}/decide/`),
    options,
    {
      method: 'POST',
      body: JSON.stringify({ decision, note }),
    }
  );
}
