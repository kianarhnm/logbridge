/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  executeApiRequest,
  extractApiErrorMessage,
  resolveApiBaseUrl,
  type BackendApiClientOptions,
} from './authApiService';

export type AnalyticsRangePreset = '7d' | '30d' | '90d' | '365d';

export interface AnalyticsOverviewFilters {
  range?: AnalyticsRangePreset;
  since?: string;
  until?: string;
  monitoring_module?: string;
  service_id?: string;
}

export interface AnalyticsSummaryDto {
  total_incidents: number;
  active_incidents: number;
  open_incidents: number;
  acknowledged_incidents: number;
  investigating_incidents: number;
  resolved_incidents: number;
  closed_incidents: number;
  resolution_rate_pct: number;
  mtta_seconds: number | null;
  mttr_seconds: number | null;
  total_alert_occurrences: number;
  active_alerts_count: number;
  escalated_collaborations_count: number;
  approved_resolutions_count: number;
  knowledge_articles_count: number;
  knowledge_reuse_rate_pct: number;
}

export interface AnalyticsSeverityBucketDto {
  severity: string;
  count: number;
  share_pct: number;
}

export interface AnalyticsStatusBucketDto {
  status: string;
  count: number;
  share_pct: number;
}

export interface AnalyticsModuleBucketDto {
  module: string;
  incident_count: number;
  active_count: number;
  resolved_count: number;
  share_pct: number;
  avg_mttr_seconds: number | null;
}

export interface AnalyticsTrendPointDto {
  period_start: string;
  total_count: number;
  critical_error_count: number;
  resolved_count: number;
}

export interface AnalyticsTopServiceDto {
  service_id: string;
  service_name: string;
  service_slug: string;
  criticality: string;
  incident_count: number;
  active_count: number;
  critical_count: number;
  total_occurrences: number;
  avg_mttr_seconds: number | null;
}

export interface AnalyticsRecurringPatternDto {
  correlation_key: string;
  title: string;
  service_name: string;
  service_slug: string;
  monitoring_module: string;
  incident_count: number;
  total_occurrences: number;
  last_seen_at: string | null;
}

export interface AnalyticsInsightDto {
  code: string;
  severity: 'critical' | 'warning' | 'info' | string;
  title: string;
  summary: string;
  metric_value: string;
  target_service_slug: string | null;
}

export interface AnalyticsOverviewDto {
  organization_slug: string;
  window: {
    range: string;
    since: string;
    until: string;
    monitoring_module: string | null;
    service_id: string | null;
  };
  summary: AnalyticsSummaryDto;
  by_severity: AnalyticsSeverityBucketDto[];
  by_status: AnalyticsStatusBucketDto[];
  by_module: AnalyticsModuleBucketDto[];
  trend: {
    bucket: 'day' | 'week' | string;
    series: AnalyticsTrendPointDto[];
  };
  top_services: AnalyticsTopServiceDto[];
  recurring_patterns: AnalyticsRecurringPatternDto[];
  insights: AnalyticsInsightDto[];
}

export class AnalyticsApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'AnalyticsApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildAnalyticsQuery(filters: AnalyticsOverviewFilters = {}): string {
  const sp = new URLSearchParams();
  if (filters.range) sp.set('range', filters.range);
  if (filters.since) sp.set('since', filters.since);
  if (filters.until) sp.set('until', filters.until);
  if (filters.monitoring_module) sp.set('monitoring_module', filters.monitoring_module);
  if (filters.service_id) sp.set('service_id', filters.service_id);
  const encoded = sp.toString();
  return encoded ? `?${encoded}` : '';
}

export async function getOrganizationAnalyticsOverview(
  orgSlug: string,
  filters: AnalyticsOverviewFilters = {},
  options: BackendApiClientOptions = {}
): Promise<AnalyticsOverviewDto> {
  const query = buildAnalyticsQuery(filters);
  const { response, parsed } = await executeApiRequest(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/analytics/overview/${query}`,
    options,
    { method: 'GET' }
  );

  if (!response.ok) {
    throw new AnalyticsApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }

  return parsed as AnalyticsOverviewDto;
}

export async function downloadOrganizationAnalyticsExport(
  orgSlug: string,
  filters: AnalyticsOverviewFilters = {},
  exportFormat: 'csv' | 'json' = 'csv',
  options: BackendApiClientOptions = {}
): Promise<{ filename: string; content: string; mimeType: string }> {
  const sp = new URLSearchParams();
  sp.set('export_format', exportFormat);
  if (filters.range) sp.set('range', filters.range);
  if (filters.since) sp.set('since', filters.since);
  if (filters.until) sp.set('until', filters.until);
  if (filters.monitoring_module) sp.set('monitoring_module', filters.monitoring_module);
  if (filters.service_id) sp.set('service_id', filters.service_id);

  const baseUrl = resolveApiBaseUrl(options.apiBaseUrl);
  const headers: Record<string, string> = {};
  if (options.bearerToken && options.bearerToken.trim()) {
    headers.Authorization = `Bearer ${options.bearerToken.trim()}`;
  }

  const response = await fetch(
    `${baseUrl}/api/v1/organizations/${encodeURIComponent(orgSlug)}/analytics/export/?${sp.toString()}`,
    {
      method: 'GET',
      credentials: 'include',
      headers,
    }
  );

  const content = await response.text();
  if (!response.ok) {
    let parsed: unknown = content;
    try {
      parsed = JSON.parse(content);
    } catch {
      // keep raw text fallback
    }
    throw new AnalyticsApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }

  const ext = exportFormat === 'json' ? 'json' : 'csv';
  const rangePart = filters.range || '30d';
  return {
    filename: `${orgSlug}-analytics-${rangePart}.${ext}`,
    content,
    mimeType: exportFormat === 'json' ? 'application/json' : 'text/csv;charset=utf-8;',
  };
}
