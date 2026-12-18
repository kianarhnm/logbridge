/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  type BackendApiClientOptions,
} from './authApiService';

export type OperationsOverviewRange = '1h' | '24h' | '7d' | '30d';

export interface UnifiedOperationsAlertItemDto {
  id: string;
  title: string;
  severity: string;
  status: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_slug: string | null;
  occurrence_count: number;
  linked_incident_id?: string | null;
  linked_incident_title?: string | null;
  first_detected_at: string;
  last_detected_at: string;
}

export interface UnifiedOperationsIncidentItemDto {
  id: string;
  title: string;
  severity: string;
  priority?: string;
  status: string;
  postmortem_status?: 'draft' | 'in_review' | 'published' | null;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_id: string | null;
  environment_slug: string | null;
  occurrence_count: number;
  first_detected_at: string;
  last_alert_at: string | null;
  updated_at: string;
}

export interface UnifiedOperationsIncidentTrendBucketDto {
  bucket_start: string;
  bucket_end: string;
  label: string;
  created_count: number;
  resolved_count: number;
}

export interface UnifiedOperationsAffectedServiceSummaryDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  active_incidents_count: number;
  impacted_incidents_count: number;
  critical_incidents_count: number;
}

export interface UnifiedOperationsPostmortemSummaryDto {
  total_reviews: number;
  draft: number;
  in_review: number;
  published: number;
}

export interface UnifiedOperationsServiceItemDto {
  id: string;
  name: string;
  slug: string;
  service_type: string;
  criticality: string;
  lifecycle_status: string;
  owner_team_name: string | null;
  health_status: 'healthy' | 'warning' | 'degraded' | 'maintenance' | 'archived' | 'unknown';
  has_monitoring_data: boolean;
  health_reasons: string[];
  active_incidents_count: number;
  active_alerts_count: number;
  slo_count: number;
  breaching_slo_count: number;
  error_rate_pct: number | null;
  log_events_window: number;
}

export interface UnifiedOperationsDependencyEdgeDto {
  id: string;
  source_service_id: string;
  source_service_name: string;
  source_service_slug: string;
  source_health_status: string;
  target_service_id: string;
  target_service_name: string;
  target_service_slug: string;
  target_health_status: string;
  dependency_type: string;
  protocol: string;
  is_impacted: boolean;
}

export interface UnifiedOperationsRecentEventDto {
  id: string;
  source: 'incident_timeline' | 'alert';
  event_type: string;
  severity: string;
  summary: string;
  service_id: string;
  service_name: string;
  service_slug: string;
  environment_slug: string | null;
  related_incident_id: string | null;
  related_alert_id: string | null;
  occurred_at: string;
}

export interface UnifiedOperationsOverviewDto {
  generated_at: string;
  range: OperationsOverviewRange;
  window_start: string;
  window_end: string;
  organization: {
    id: string;
    slug: string;
    name: string;
    status: string;
    is_operational: boolean;
  };
  overall_health: {
    status: 'healthy' | 'warning' | 'critical' | 'no_data';
    total_services: number;
    archived_services: number;
    healthy_services: number;
    warning_services: number;
    degraded_services: number;
    maintenance_services: number;
    unknown_services: number;
    critical_services_total: number;
    critical_services_degraded: number;
  };
  alerts: {
    total_active: number;
    active_unacknowledged: number;
    acknowledged: number;
    critical_active: number;
    resolved_in_window: number;
    recent_active: UnifiedOperationsAlertItemDto[];
  };
  incidents: {
    total_active: number;
    open: number;
    acknowledged: number;
    investigating: number;
    unacknowledged_incidents?: number;
    critical_open: number;
    resolved_or_closed_in_window: number;
    mtta_minutes?: number | null;
    mtta_sample_count?: number;
    mttr_minutes?: number | null;
    mttr_sample_count?: number;
    severity_distribution?: Record<string, number>;
    window_severity_distribution?: Record<string, number>;
    trends?: UnifiedOperationsIncidentTrendBucketDto[];
    affected_services_summary?: UnifiedOperationsAffectedServiceSummaryDto[];
    postmortem_summary?: UnifiedOperationsPostmortemSummaryDto;
    recent_active: UnifiedOperationsIncidentItemDto[];
  };
  telemetry: {
    log_events_count: number;
    error_log_events_count: number;
    error_rate_pct: number | null;
    metric_points_count: number;
    latency_avg_ms: number | null;
    latency_p95_ms: number | null;
    latency_sample_count: number;
    latency_source: 'metrics' | 'logs' | 'none';
  };
  slos: {
    availability_pct: number | null;
    availability_source: 'slos' | 'none';
    total_active: number;
    healthy: number;
    warning: number;
    breaching: number;
    exhausted?: number;
    no_data: number;
    insufficient_data?: number;
    compliance_pct?: number | null;
    highest_burn_rate?: number | null;
  };
  dependencies: {
    total_active: number;
    healthy_edges: number;
    impacted_edges: number;
    edges: UnifiedOperationsDependencyEdgeDto[];
  };
  services: UnifiedOperationsServiceItemDto[];
  recent_events: UnifiedOperationsRecentEventDto[];
  permissions: {
    software_module_active: boolean;
    services_visible: boolean;
    alerts_visible: boolean;
    incidents_visible: boolean;
    telemetry_logs_visible: boolean;
    telemetry_metrics_visible: boolean;
    slos_visible: boolean;
    dependencies_visible: boolean;
  };
}

export class OperationsOverviewApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'OperationsOverviewApiError';
    this.status = status;
    this.payload = payload;
  }
}

export async function getUnifiedOperationsOverview(
  orgSlug: string,
  range: OperationsOverviewRange = '24h',
  options: BackendApiClientOptions = {}
): Promise<UnifiedOperationsOverviewDto> {
  const sp = new URLSearchParams();
  sp.set('range', range);
  const { response, parsed } = await executeApiRequest(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/operations/overview/?${sp.toString()}`,
    options,
    { method: 'GET' }
  );

  if (!response.ok) {
    throw new OperationsOverviewApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }

  const obj = parsed as { overview?: UnifiedOperationsOverviewDto };
  if (!obj || !obj.overview) {
    throw new OperationsOverviewApiError(
      response.status,
      'Invalid operations overview payload returned by backend.',
      parsed
    );
  }
  return obj.overview;
}
