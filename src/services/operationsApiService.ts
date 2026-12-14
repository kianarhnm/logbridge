/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { executeApiRequest, extractApiErrorMessage } from './authApiService';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  OtelClientOptions,
} from './otelApiService';

export type ApiClientOptions = OtelClientOptions;

export type ApiRuleType =
  | 'log_count'
  | 'event_match'
  | 'event_threshold'
  | 'error_rate'
  | 'metric_threshold'
  | 'slo_burn_rate';
export type ApiAlertStatus = 'open' | 'acknowledged' | 'resolved' | 'reopened';
export type ApiSeverity = 'debug' | 'info' | 'warning' | 'error' | 'critical';

export interface AlertRuleDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string | null;
  environment_slug: string | null;
  monitoring_module: string;
  name: string;
  description: string;
  rule_type: ApiRuleType;
  condition_config: Record<string, unknown>;
  severity: ApiSeverity;
  is_enabled: boolean;
  evaluation_window_seconds: number;
  cooldown_seconds: number;
  reopen_on_recurrence: boolean;
  is_archived: boolean;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AlertDto {
  id: string;
  organization: string;
  service: string;
  service_slug: string;
  environment: string | null;
  environment_slug: string | null;
  rule: string;
  rule_name: string;
  rule_type: ApiRuleType;
  monitoring_module: string;
  title: string;
  description: string;
  severity: ApiSeverity;
  status: ApiAlertStatus;
  first_detected_at: string;
  last_detected_at: string;
  last_notified_at: string | null;
  occurrence_count: number;
  fingerprint: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  reopened_at: string | null;
  last_log_event_summary: {
    id: string;
    source: string;
    source_event_id: string;
    event_type: string;
    severity: string;
    occurred_at: string;
  } | null;
  last_metric_point_summary: {
    id: string;
    series_id: string;
    metric_name: string;
    metric_type: string;
    unit: string;
    value: number;
    timestamp: string;
  } | null;
  correlated_incidents?: Array<{
    id: string;
    link_id: string;
    title: string;
    status: string;
    severity: string;
    priority: string;
    service_id: string;
    is_primary: boolean;
  }>;
  created_at: string;
  updated_at: string;
}

export interface ServiceDependencyDto {
  id: string;
  source_service: string;
  source_service_slug: string;
  target_service: string;
  target_service_slug: string;
  dependency_type: 'hard' | 'soft' | 'async';
  description: string;
  created_at: string;
  updated_at: string;
}

export interface CanonicalModuleStatusDto {
  module_code: string;
  display_name: string;
  description: string;
  is_active: boolean;
  has_history: boolean;
  organization_module_id: string | null;
  activated_at: string | null;
  deactivated_at: string | null;
  active_service_count: number;
  total_service_mapping_count: number;
}

export interface ServiceCapabilityEntryDto {
  module_code: string;
  display_name: string;
  description: string;
  organization_module_active: boolean;
  service_mapping_assigned: boolean;
  service_mapping_active: boolean;
  is_effective: boolean;
  effective_reason: string;
}

export interface ServiceMonitoringCapabilitiesDto {
  service_id: string;
  service_slug: string;
  service_name: string;
  service_lifecycle_status: string;
  service_is_archived: boolean;
  effective_modules: string[];
  modules: ServiceCapabilityEntryDto[];
}

export class OperationsApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'OperationsApiError';
    this.status = status;
    this.payload = payload;
  }
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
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
  options: ApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new OperationsApiError(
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

// --- Alerts ---

export async function listAlerts(
  orgSlug: string,
  filters: {
    service_id?: string;
    environment_id?: string;
    monitoring_module?: string;
    status?: string;
    severity?: string;
  } = {},
  options: ApiClientOptions = {}
): Promise<AlertDto[]> {
  const query = buildQuery(filters);
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${query}`,
    options
  );
  return extractResults<AlertDto>(data);
}

export async function acknowledgeAlert(
  orgSlug: string,
  alertId: string,
  options: ApiClientOptions = {}
): Promise<AlertDto> {
  const data = await requestJson<{ alert: AlertDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(alertId)}/acknowledge/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert;
}

export async function resolveAlert(
  orgSlug: string,
  alertId: string,
  options: ApiClientOptions = {}
): Promise<AlertDto> {
  const data = await requestJson<{ alert: AlertDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(alertId)}/resolve/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert;
}

export async function reopenAlert(
  orgSlug: string,
  alertId: string,
  options: ApiClientOptions = {}
): Promise<AlertDto> {
  const data = await requestJson<{ alert: AlertDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alerts/${encodeURIComponent(alertId)}/reopen/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert;
}

// --- Alert Rules / Policies ---

export async function listAlertRules(
  orgSlug: string,
  filters: {
    service_id?: string;
    monitoring_module?: string;
    is_enabled?: boolean;
    include_archived?: boolean;
  } = {},
  options: ApiClientOptions = {}
): Promise<AlertRuleDto[]> {
  const query = buildQuery({
    ...filters,
    is_enabled: filters.is_enabled === undefined ? undefined : String(filters.is_enabled),
    include_archived: filters.include_archived ? 'true' : undefined,
  });
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/${query}`,
    options
  );
  return extractResults<AlertRuleDto>(data);
}

export async function createAlertRule(
  orgSlug: string,
  payload: {
    service_id: string;
    environment_id?: string | null;
    monitoring_module: string;
    name: string;
    description?: string;
    rule_type: ApiRuleType;
    condition_config: Record<string, unknown>;
    severity?: ApiSeverity;
    is_enabled?: boolean;
    evaluation_window_seconds?: number;
    cooldown_seconds?: number;
    reopen_on_recurrence?: boolean;
  },
  options: ApiClientOptions = {}
): Promise<AlertRuleDto> {
  const data = await requestJson<{ alert_rule: AlertRuleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.alert_rule;
}

export async function updateAlertRule(
  orgSlug: string,
  ruleId: string,
  payload: {
    name?: string;
    description?: string;
    severity?: ApiSeverity;
    is_enabled?: boolean;
    evaluation_window_seconds?: number;
    cooldown_seconds?: number;
    condition_config?: Record<string, unknown>;
  },
  options: ApiClientOptions = {}
): Promise<AlertRuleDto> {
  const data = await requestJson<{ alert_rule: AlertRuleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/${encodeURIComponent(ruleId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
  return data.alert_rule;
}

export async function enableAlertRule(
  orgSlug: string,
  ruleId: string,
  options: ApiClientOptions = {}
): Promise<AlertRuleDto> {
  const data = await requestJson<{ alert_rule: AlertRuleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/${encodeURIComponent(ruleId)}/enable/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert_rule;
}

export async function disableAlertRule(
  orgSlug: string,
  ruleId: string,
  options: ApiClientOptions = {}
): Promise<AlertRuleDto> {
  const data = await requestJson<{ alert_rule: AlertRuleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/${encodeURIComponent(ruleId)}/disable/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert_rule;
}

export async function archiveAlertRule(
  orgSlug: string,
  ruleId: string,
  options: ApiClientOptions = {}
): Promise<AlertRuleDto> {
  const data = await requestJson<{ alert_rule: AlertRuleDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/alert-rules/${encodeURIComponent(ruleId)}/archive/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.alert_rule;
}

// --- Services, Environments, Dependencies & Monitoring Modules ---

export async function createService(
  orgSlug: string,
  payload: {
    name: string;
    slug?: string;
    description?: string;
    service_type?: string;
    criticality?: string;
  },
  options: ApiClientOptions = {}
): Promise<ApiServiceSummary> {
  const data = await requestJson<{ service: ApiServiceSummary }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.service;
}

export async function updateService(
  orgSlug: string,
  serviceId: string,
  payload: {
    name?: string;
    description?: string;
    service_type?: string;
    criticality?: string;
    lifecycle_status?: string;
  },
  options: ApiClientOptions = {}
): Promise<ApiServiceSummary> {
  const data = await requestJson<{ service: ApiServiceSummary }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
  return data.service;
}

export async function archiveService(
  orgSlug: string,
  serviceId: string,
  options: ApiClientOptions = {}
): Promise<ApiServiceSummary> {
  const data = await requestJson<{ service: ApiServiceSummary }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/archive/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.service;
}

export async function createEnvironment(
  orgSlug: string,
  serviceId: string,
  payload: {
    name: string;
    slug?: string;
    environment_type?: string;
    is_restricted?: boolean | null;
  },
  options: ApiClientOptions = {}
): Promise<ApiEnvironmentSummary> {
  const data = await requestJson<{ environment: ApiEnvironmentSummary }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/environments/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.environment;
}

export async function archiveEnvironment(
  orgSlug: string,
  serviceId: string,
  environmentId: string,
  options: ApiClientOptions = {}
): Promise<ApiEnvironmentSummary> {
  const data = await requestJson<{ environment: ApiEnvironmentSummary }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/environments/${encodeURIComponent(environmentId)}/archive/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
  return data.environment;
}

export async function listServiceDependencies(
  orgSlug: string,
  serviceId: string,
  options: ApiClientOptions = {}
): Promise<ServiceDependencyDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/dependencies/`,
    options
  );
  return extractResults<ServiceDependencyDto>(data);
}

export async function createServiceDependency(
  orgSlug: string,
  serviceId: string,
  payload: { target_service_id: string; dependency_type?: 'hard' | 'soft' | 'async'; description?: string },
  options: ApiClientOptions = {}
): Promise<ServiceDependencyDto> {
  const data = await requestJson<{ dependency: ServiceDependencyDto }>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/dependencies/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
  return data.dependency;
}

export async function deleteServiceDependency(
  orgSlug: string,
  serviceId: string,
  dependencyId: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/dependencies/${encodeURIComponent(dependencyId)}/`,
    options,
    { method: 'DELETE' }
  );
}

export async function listOrgMonitoringModules(
  orgSlug: string,
  options: ApiClientOptions = {}
): Promise<CanonicalModuleStatusDto[]> {
  const data = await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/monitoring-modules/`,
    options
  );
  return extractResults<CanonicalModuleStatusDto>(data);
}

export async function activateOrgMonitoringModule(
  orgSlug: string,
  moduleCode: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/monitoring-modules/${encodeURIComponent(moduleCode)}/activate/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}

export async function deactivateOrgMonitoringModule(
  orgSlug: string,
  moduleCode: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/monitoring-modules/${encodeURIComponent(moduleCode)}/deactivate/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}

export async function getServiceMonitoringCapabilities(
  orgSlug: string,
  serviceId: string,
  options: ApiClientOptions = {}
): Promise<ServiceMonitoringCapabilitiesDto> {
  return requestJson<ServiceMonitoringCapabilitiesDto>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/monitoring-capabilities/`,
    options
  );
}

export async function assignServiceMonitoringModule(
  orgSlug: string,
  serviceId: string,
  moduleCode: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/monitoring-modules/`,
    options,
    { method: 'POST', body: JSON.stringify({ module_code: moduleCode }) }
  );
}

export async function deactivateServiceMonitoringModule(
  orgSlug: string,
  serviceId: string,
  moduleCode: string,
  options: ApiClientOptions = {}
): Promise<void> {
  await requestJson<unknown>(
    `/api/v1/organizations/${encodeURIComponent(orgSlug)}/services/${encodeURIComponent(serviceId)}/monitoring-modules/${encodeURIComponent(moduleCode)}/deactivate/`,
    options,
    { method: 'POST', body: JSON.stringify({}) }
  );
}
