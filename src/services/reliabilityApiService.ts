/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage } from './authApiService';
import type { IncidentClientOptions } from './incidentApiService';

export type RecurrenceClassification =
  | 'confirmed_relationship'
  | 'potential_match'
  | 'unconfirmed'
  | 'insufficient_data';

export type RecurrenceDecisionClassification =
  | 'confirmed_relationship'
  | 'unconfirmed'
  | 'insufficient_data';

export type ActionEffectivenessStatus =
  | 'recurrence_after_verification'
  | 'recurrence_after_completion'
  | 'no_observed_recurrence_after_verification'
  | 'insufficient_observation_period'
  | 'effectiveness_unknown';

export type ConfidenceQuality = 'high' | 'medium' | 'low' | 'insufficient';

export interface SubsequentRelatedIncidentDto {
  incident_id: string;
  title: string;
  service_name: string;
  severity: string;
  status: string;
  first_detected_at: string;
  classification: RecurrenceClassification;
  is_human_confirmed: boolean;
  seconds_after_anchor: number;
}

export interface ActionEffectivenessAssessmentDto {
  action_item_id: string;
  title: string;
  status: string;
  priority: string;
  category: string;
  verification_status: string;
  assignee_email: string | null;
  incident_id: string;
  incident_title: string;
  service_id: string;
  service_name: string;
  completed_at: string | null;
  verified_at: string | null;
  observation_window_days: number;
  observation_end_at: string | null;
  observation_elapsed: boolean;
  effectiveness_status: ActionEffectivenessStatus;
  is_human_confirmed_conclusion: boolean;
  confidence_quality: ConfidenceQuality;
  subsequent_related_incidents: SubsequentRelatedIncidentDto[];
  supporting_evidence: string[];
  limitations: string[];
}

export interface RecurrenceMatchDto {
  incident_id: string;
  title: string;
  status: string;
  severity: string;
  priority: string;
  service_id: string;
  service_name: string;
  environment_id: string | null;
  environment_name: string | null;
  first_detected_at: string;
  investigation_url: string;
  action_items_url: string;
  classification: RecurrenceClassification;
  is_human_confirmed: boolean;
  confidence_quality: ConfidenceQuality;
  reasons: string[];
  supporting_signals: string[];
  missing_information: string[];
  shared_evidence_count: number;
  shared_trace_or_request_count: number;
  time_delta_seconds: number;
  decided_by_email: string | null;
  decided_at: string | null;
  operator_rationale: string;
}

export interface IncidentRecurrenceDetailDto {
  incident_id: string;
  incident_title: string;
  service_id: string;
  service_name: string;
  environment_id: string | null;
  observation_window_days: number;
  summary: {
    total_occurrences_including_focal: number;
    confirmed_related_count: number;
    potential_match_count: number;
    first_occurrence_at: string;
    latest_occurrence_at: string;
    avg_time_between_seconds: number | null;
    median_time_between_seconds: number | null;
  };
  prior_incidents: RecurrenceMatchDto[];
  subsequent_incidents: RecurrenceMatchDto[];
  action_effectiveness: ActionEffectivenessAssessmentDto[];
  can_decide: boolean;
}

export interface RecurrenceDecisionResultDto {
  id: string;
  incident_id: string;
  related_incident_id: string;
  classification: RecurrenceDecisionClassification;
  origin: string;
  rationale: string;
  decided_by_email: string;
  decided_at: string;
  created: boolean;
}

export interface AffectedServiceReliabilityDto {
  service_id: string;
  service_name: string;
  incident_count: number;
  confirmed_recurring_count: number;
  potential_recurring_count: number;
  first_occurrence_at: string;
  latest_occurrence_at: string;
}

export interface RepeatedCategoryDto {
  monitoring_module: string;
  severity: string;
  incident_count: number;
  recurring_or_candidate_count: number;
}

export interface SloContextDto {
  available: boolean;
  summary: Record<string, unknown> | null;
  note: string;
}

export interface OrgReliabilityOverviewDto {
  window_days: number;
  observation_window_days: number;
  window_start: string;
  window_end: string;
  sample_size: number;
  truncated: boolean;
  max_analyzed_incidents: number;
  is_statistically_reliable: boolean;
  reliability_warning: string | null;
  metrics: {
    total_incidents: number;
    confirmed_recurring_count: number;
    potential_recurring_count: number;
    recurrence_rate_pct: number | null;
    potential_recurrence_rate_pct: number | null;
    avg_time_between_recurrences_seconds: number | null;
    median_time_between_recurrences_seconds: number | null;
    completed_actions_count: number;
    verified_actions_count: number;
    actions_followed_by_recurrence: number;
    verified_actions_no_observed_recurrence: number;
  };
  action_effectiveness_summary: Record<ActionEffectivenessStatus, number>;
  most_frequently_affected_services: AffectedServiceReliabilityDto[];
  repeated_categories: RepeatedCategoryDto[];
  slo_context: SloContextDto;
  metric_definitions: Record<string, string>;
}

export interface ActionEffectivenessPageDto {
  results: ActionEffectivenessAssessmentDto[];
  count: number;
  limit: number;
  offset: number;
  has_more: boolean;
  window_days: number;
  observation_window_days: number;
  truncated: boolean;
}

export interface ReliabilityReviewEntryDto {
  incident_id: string;
  title: string;
  service_name: string;
  severity: string;
  first_detected_at: string;
  classification: RecurrenceClassification;
  is_human_confirmed: boolean;
  reasons: string[];
  missing_information: string[];
  recurrence_url: string;
  investigation_url: string;
  action_items_url: string;
}

export interface ReliabilityReviewDto {
  generated_at: string;
  is_system_assessment: boolean;
  overview: OrgReliabilityOverviewDto;
  review_sections: {
    recurring_incidents: ReliabilityReviewEntryDto[];
    repeated_services: AffectedServiceReliabilityDto[];
    sufficient_evidence_patterns: ReliabilityReviewEntryDto[];
    completed_actions: ActionEffectivenessAssessmentDto[];
    verified_actions: ActionEffectivenessAssessmentDto[];
    recurred_after_action: ActionEffectivenessAssessmentDto[];
    needs_investigation: ReliabilityReviewEntryDto[];
  };
  disclaimer: string;
}

export class ReliabilityApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'ReliabilityApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildQuery(params: Record<string, string | number | undefined | null>): string {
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
    throw new ReliabilityApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export interface ReliabilityFilterParams {
  window_days?: number;
  observation_window_days?: number;
  service_id?: string;
  environment_id?: string;
}

export async function getOrgReliabilityOverview(
  orgSlug: string,
  params: ReliabilityFilterParams = {},
  options: IncidentClientOptions = {}
): Promise<OrgReliabilityOverviewDto> {
  const q = buildQuery({
    window_days: params.window_days,
    observation_window_days: params.observation_window_days,
    service_id: params.service_id,
    environment_id: params.environment_id,
  });
  return requestJson<OrgReliabilityOverviewDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/reliability/overview/${q}`,
    options
  );
}

export async function getReliabilityReview(
  orgSlug: string,
  params: Omit<ReliabilityFilterParams, 'environment_id'> = {},
  options: IncidentClientOptions = {}
): Promise<ReliabilityReviewDto> {
  const q = buildQuery({
    window_days: params.window_days,
    observation_window_days: params.observation_window_days,
    service_id: params.service_id,
  });
  return requestJson<ReliabilityReviewDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/reliability/review/${q}`,
    options
  );
}

export async function listActionEffectiveness(
  orgSlug: string,
  params: {
    window_days?: number;
    observation_window_days?: number;
    service_id?: string;
    effectiveness_status?: ActionEffectivenessStatus | '';
    limit?: number;
    offset?: number;
  } = {},
  options: IncidentClientOptions = {}
): Promise<ActionEffectivenessPageDto> {
  const q = buildQuery({
    window_days: params.window_days,
    observation_window_days: params.observation_window_days,
    service_id: params.service_id,
    effectiveness_status: params.effectiveness_status || undefined,
    limit: params.limit,
    offset: params.offset,
  });
  return requestJson<ActionEffectivenessPageDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/reliability/action-effectiveness/${q}`,
    options
  );
}

export async function getIncidentRecurrence(
  orgSlug: string,
  incidentId: string,
  observationWindowDays?: number,
  options: IncidentClientOptions = {}
): Promise<IncidentRecurrenceDetailDto> {
  const q = buildQuery({ observation_window_days: observationWindowDays });
  return requestJson<IncidentRecurrenceDetailDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/recurrence/${q}`,
    options
  );
}

export async function recordRecurrenceDecision(
  orgSlug: string,
  incidentId: string,
  payload: {
    related_incident_id: string;
    classification: RecurrenceDecisionClassification;
    rationale: string;
  },
  options: IncidentClientOptions = {}
): Promise<RecurrenceDecisionResultDto> {
  const data = await requestJson<{ decision: RecurrenceDecisionResultDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/recurrence/decisions/`,
    options,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  return data.decision;
}
