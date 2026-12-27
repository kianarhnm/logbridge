/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  BackendApiClientOptions,
  executeApiRequest,
  extractApiErrorMessage,
} from './authApiService';

export class AlertIntelligenceApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = 'AlertIntelligenceApiError';
    this.status = status;
  }
}

export interface AlertEscalationStateDto {
  ack_sla_minutes: number;
  expected_ack_by: string | null;
  is_ack_overdue: boolean;
  overdue_minutes: number;
  is_escalation_due: boolean;
  current_escalation_level: number;
  max_escalation_level: number;
  recommendation: string;
  on_demand_calculated: boolean;
  external_notification_delivered: boolean;
}

export interface AlertIntelligenceSummaryDto {
  total_alerts: number;
  open_count: number;
  unacknowledged_count: number;
  acknowledged_count: number;
  snoozed_count: number;
  resolved_count: number;
  reopened_count: number;
  alert_groups_count: number;
  suppressed_evaluations_count: number;
  alerts_with_incident_count: number;
  alerts_never_incident_count: number;
  acked_without_incident_count: number;
  confirmed_false_positive_count: number;
  alert_to_incident_conversion_rate: number | null;
  mean_ack_seconds: number | null;
  median_ack_seconds: number | null;
  mean_resolution_seconds: number | null;
  median_resolution_seconds: number | null;
  overdue_ack_count: number;
}

export interface HighNoiseRuleDto {
  rule_id: string;
  rule_name: string;
  service_slug: string;
  alert_count: number;
  total_occurrences: number;
  reopened_count: number;
  acked_without_incident_count: number;
  incident_count: number;
}

export interface HighFrequencySourceDto {
  source_key: string;
  service_slug: string;
  monitoring_module: string;
  alert_count: number;
  total_occurrences: number;
}

export interface OverdueAlertDto {
  alert_id: string;
  title: string;
  service_slug: string;
  severity: string;
  status: string;
  escalation: AlertEscalationStateDto;
}

export interface AlertIntelligenceDashboardDto {
  window_days: number;
  generated_at: string;
  truncated_to_max: boolean;
  on_demand_calculated: boolean;
  external_notification_delivered: boolean;
  summary: AlertIntelligenceSummaryDto;
  high_noise_rules: HighNoiseRuleDto[];
  high_frequency_sources: HighFrequencySourceDto[];
  overdue_alerts: OverdueAlertDto[];
  reopened_alerts: Array<{
    alert_id: string;
    title: string;
    service_slug: string;
    severity: string;
    status: string;
    reopened_at: string | null;
  }>;
}

export type RelationshipClassification =
  | 'confirmed_relationship'
  | 'potential_relationship'
  | 'unconfirmed'
  | 'insufficient_data';

export type DuplicateClassification =
  | 'exact_duplicate'
  | 'repeated_alert'
  | 'related_distinct'
  | 'potential_duplicate'
  | 'insufficient_evidence';

export interface AlertGroupMemberDto {
  id: string;
  alert_id: string;
  alert_title: string;
  service_slug: string;
  environment_slug: string | null;
  rule_name: string;
  severity: string;
  status: string;
  occurrence_count: number;
  last_detected_at: string;
  relationship_classification: RelationshipClassification;
  origin: 'system_proposed' | 'operator_confirmed' | 'operator_rejected';
  supporting_signals: Array<{ signal: string; value: unknown }>;
  missing_information: string[];
  explanation: string;
  operator_note: string;
  decided_at: string | null;
}

export interface PersistedAlertGroupDto {
  id: string;
  group_key: string;
  title: string;
  status: 'open' | 'acknowledged' | 'resolved';
  correlation_basis: string;
  highest_severity: string;
  service_slug: string | null;
  environment_slug: string | null;
  incident: {
    id: string;
    title: string;
    status: string;
    priority: string;
  } | null;
  summary_notes: string;
  total_members: number;
  confirmed_count: number;
  potential_count: number;
  members: AlertGroupMemberDto[];
  created_at: string;
  updated_at: string;
}

export interface AlertTimelineEntryDto {
  id: string;
  entry_type: 'transition' | 'evaluation';
  action: string;
  from_status: string;
  to_status: string;
  actor_email: string | null;
  reason: string;
  metadata: Record<string, unknown>;
  occurred_at: string;
}

export interface AlertHistoryResponseDto {
  alert_id: string;
  escalation: AlertEscalationStateDto;
  timeline: AlertTimelineEntryDto[];
  duplicate_links: Array<{
    id: string;
    target_alert_id: string;
    target_alert_title: string;
    classification: DuplicateClassification;
    origin: string;
    is_false_positive_confirmed: boolean;
    operator_note: string;
    decided_at: string | null;
  }>;
}

export interface AlertCorrelationCandidateDto {
  alert_id: string;
  title: string;
  service_slug: string;
  environment_slug: string | null;
  rule_name: string;
  severity: string;
  status: string;
  last_detected_at: string;
  correlation_classification: RelationshipClassification;
  duplicate_classification: DuplicateClassification;
  decision_origin: string;
  is_false_positive_confirmed: boolean;
  operator_note: string;
  supporting_signals: Array<{ signal: string; value: unknown }>;
  missing_information: string[];
  explanation: string;
}

export interface AlertCorrelationsResponseDto {
  alert_id: string;
  escalation: AlertEscalationStateDto;
  candidates: AlertCorrelationCandidateDto[];
}

async function requestJson<T>(
  path: string,
  options: BackendApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new AlertIntelligenceApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed)
    );
  }
  return parsed as T;
}

export async function getAlertIntelligenceDashboard(
  orgSlug: string,
  params: { service_id?: string; window_days?: number; limit?: number } = {},
  options: BackendApiClientOptions = {}
): Promise<AlertIntelligenceDashboardDto> {
  const qs = new URLSearchParams();
  if (params.service_id) qs.set('service_id', params.service_id);
  if (params.window_days) qs.set('window_days', String(params.window_days));
  if (params.limit) qs.set('limit', String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  return requestJson<AlertIntelligenceDashboardDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/intelligence/dashboard/${query}`,
    options
  );
}

export async function listPersistedAlertGroups(
  orgSlug: string,
  params: { status?: string; limit?: number } = {},
  options: BackendApiClientOptions = {}
): Promise<PersistedAlertGroupDto[]> {
  const qs = new URLSearchParams();
  if (params.status) qs.set('status', params.status);
  if (params.limit) qs.set('limit', String(params.limit));
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const data = await requestJson<{ results: PersistedAlertGroupDto[] }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/persisted-groups/${query}`,
    options
  );
  return Array.isArray(data.results) ? data.results : [];
}

export async function decideAlertGroupMember(
  orgSlug: string,
  groupId: string,
  payload: {
    alert_id: string;
    relationship_classification: RelationshipClassification;
    decision: 'confirm' | 'reject';
    operator_note: string;
  },
  options: BackendApiClientOptions = {}
): Promise<PersistedAlertGroupDto> {
  const data = await requestJson<{ alert_group: PersistedAlertGroupDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/persisted-groups/${encodeURIComponent(
      groupId
    )}/members/decide/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.alert_group;
}

export async function getAlertHistoryTimeline(
  orgSlug: string,
  alertId: string,
  limit = 50,
  options: BackendApiClientOptions = {}
): Promise<AlertHistoryResponseDto> {
  return requestJson<AlertHistoryResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(
      alertId
    )}/history/?limit=${encodeURIComponent(String(limit))}`,
    options
  );
}

export async function listAlertCorrelationCandidates(
  orgSlug: string,
  alertId: string,
  limit = 15,
  options: BackendApiClientOptions = {}
): Promise<AlertCorrelationsResponseDto> {
  return requestJson<AlertCorrelationsResponseDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(
      alertId
    )}/correlations/?limit=${encodeURIComponent(String(limit))}`,
    options
  );
}

export async function recordDuplicateDecision(
  orgSlug: string,
  alertId: string,
  payload: {
    target_alert_id: string;
    classification: DuplicateClassification;
    is_false_positive_confirmed: boolean;
    operator_note: string;
  },
  options: BackendApiClientOptions = {}
): Promise<unknown> {
  return requestJson(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(
      alertId
    )}/duplicate-decision/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}
