/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import type { BackendApiClientOptions } from './authApiService';
import {
  buildQueryString,
  type CanonicalModuleId,
  enterpriseRequestJson,
  orgApiPrefix,
  type PaginatedResponse,
} from './enterpriseApiClient';

export type AssetCriticality = 'tier_1_critical' | 'tier_2_core' | 'tier_3_supporting';

export type AssetDataClassification = 'public' | 'internal' | 'confidential' | 'restricted';

export type AssetLifecycleStatus =
  | 'planned'
  | 'active'
  | 'maintenance'
  | 'deprecated'
  | 'retired'
  | 'decommissioned';

export type AssetType =
  | 'application'
  | 'service_component'
  | 'server'
  | 'vm'
  | 'container'
  | 'hardware'
  | 'database_instance'
  | 'network_device'
  | 'firewall'
  | 'load_balancer'
  | 'storage_array'
  | 'backup_system'
  | 'security_appliance'
  | 'endpoint'
  | 'other';

export interface AssetDto {
  id: string;
  organization: string;
  service: string | null;
  service_slug: string | null;
  environment: string | null;
  environment_slug: string | null;
  canonical_module: CanonicalModuleId;
  name: string;
  asset_type: string;
  hostname: string;
  primary_ip: string | null;
  mac_address: string;
  asset_tag: string;
  serial_number: string;
  location_rack: string;
  operating_system: string;
  os_version: string;
  db_engine: string;
  db_version: string;
  vendor: string;
  criticality: AssetCriticality;
  data_classification: AssetDataClassification;
  contains_personal_data: boolean;
  business_owner: string | null;
  business_owner_email: string | null;
  technical_owner: string | null;
  technical_owner_email: string | null;
  lifecycle_status: AssetLifecycleStatus;
  warranty_expires_at: string | null;
  eol_date: string | null;
  attributes: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AssetCreatePayload {
  name: string;
  asset_type: string;
  canonical_module: CanonicalModuleId;
  service_id?: string | null;
  environment_id?: string | null;
  hostname?: string;
  primary_ip?: string | null;
  mac_address?: string;
  asset_tag?: string;
  serial_number?: string;
  location_rack?: string;
  operating_system?: string;
  os_version?: string;
  db_engine?: string;
  db_version?: string;
  vendor?: string;
  criticality?: AssetCriticality;
  data_classification?: AssetDataClassification;
  contains_personal_data?: boolean;
  warranty_expires_at?: string | null;
  eol_date?: string | null;
  attributes?: Record<string, unknown>;
}

export type AssetUpdatePayload = Partial<Omit<AssetCreatePayload, 'asset_type' | 'canonical_module'>>;

export interface AssetRelationshipDto {
  id: string;
  organization: string;
  source_asset: string;
  source_asset_name: string;
  target_asset: string;
  target_asset_name: string;
  relation_type: string;
  notes: string;
  created_at: string;
}

export interface IncidentAssetLinkDto {
  id: string;
  organization: string;
  incident: string;
  asset: string;
  asset_name: string;
  asset_type: string;
  canonical_module: CanonicalModuleId;
  impact_role: string;
  notes: string;
  created_at: string;
}

export async function listAssets(
  orgSlug: string,
  filters: {
    page?: number;
    page_size?: number;
    search?: string;
    canonical_module?: string;
    asset_type?: string;
    lifecycle_status?: string;
    criticality?: string;
    data_classification?: string;
    contains_personal_data?: boolean;
  },
  options: BackendApiClientOptions
): Promise<PaginatedResponse<AssetDto>> {
  const qs = buildQueryString(filters);
  return enterpriseRequestJson<PaginatedResponse<AssetDto>>(
    `${orgApiPrefix(orgSlug)}/assets/${qs}`,
    options
  );
}

export async function getAsset(
  orgSlug: string,
  assetId: string,
  options: BackendApiClientOptions
): Promise<AssetDto> {
  return enterpriseRequestJson<AssetDto>(
    `${orgApiPrefix(orgSlug)}/assets/${encodeURIComponent(assetId)}/`,
    options
  );
}

export async function createAsset(
  orgSlug: string,
  payload: AssetCreatePayload,
  options: BackendApiClientOptions
): Promise<AssetDto> {
  return enterpriseRequestJson<AssetDto>(
    `${orgApiPrefix(orgSlug)}/assets/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function updateAsset(
  orgSlug: string,
  assetId: string,
  payload: AssetUpdatePayload,
  options: BackendApiClientOptions
): Promise<AssetDto> {
  return enterpriseRequestJson<AssetDto>(
    `${orgApiPrefix(orgSlug)}/assets/${encodeURIComponent(assetId)}/`,
    options,
    { method: 'PATCH', body: JSON.stringify(payload) }
  );
}

export async function transitionAssetLifecycle(
  orgSlug: string,
  assetId: string,
  lifecycleStatus: AssetLifecycleStatus,
  options: BackendApiClientOptions
): Promise<AssetDto> {
  return enterpriseRequestJson<AssetDto>(
    `${orgApiPrefix(orgSlug)}/assets/${encodeURIComponent(assetId)}/lifecycle/`,
    options,
    { method: 'POST', body: JSON.stringify({ lifecycle_status: lifecycleStatus }) }
  );
}

export async function listAssetRelationships(
  orgSlug: string,
  assetId: string,
  options: BackendApiClientOptions
): Promise<PaginatedResponse<AssetRelationshipDto>> {
  return enterpriseRequestJson<PaginatedResponse<AssetRelationshipDto>>(
    `${orgApiPrefix(orgSlug)}/assets/${encodeURIComponent(assetId)}/relationships/`,
    options
  );
}

export async function createAssetRelationship(
  orgSlug: string,
  assetId: string,
  payload: { target_asset_id: string; relation_type: string; notes?: string },
  options: BackendApiClientOptions
): Promise<AssetRelationshipDto> {
  return enterpriseRequestJson<AssetRelationshipDto>(
    `${orgApiPrefix(orgSlug)}/assets/${encodeURIComponent(assetId)}/relationships/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function listIncidentAssetLinks(
  orgSlug: string,
  incidentId: string,
  options: BackendApiClientOptions
): Promise<PaginatedResponse<IncidentAssetLinkDto>> {
  return enterpriseRequestJson<PaginatedResponse<IncidentAssetLinkDto>>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/assets/`,
    options
  );
}

export async function attachIncidentAsset(
  orgSlug: string,
  incidentId: string,
  payload: { asset_id: string; impact_role?: string; notes?: string },
  options: BackendApiClientOptions
): Promise<IncidentAssetLinkDto> {
  return enterpriseRequestJson<IncidentAssetLinkDto>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/assets/`,
    options,
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export async function detachIncidentAsset(
  orgSlug: string,
  incidentId: string,
  assetId: string,
  options: BackendApiClientOptions
): Promise<void> {
  await enterpriseRequestJson<unknown>(
    `${orgApiPrefix(orgSlug)}/incidents/${encodeURIComponent(incidentId)}/assets/${encodeURIComponent(assetId)}/`,
    options,
    { method: 'DELETE' }
  );
}
