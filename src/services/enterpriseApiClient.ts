/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import {
  type BackendApiClientOptions,
  executeApiRequest,
  extractApiErrorMessage,
} from './authApiService';

export interface PaginatedResponse<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export class EnterpriseApiError extends Error {
  status: number;
  code?: string;
  payload?: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'EnterpriseApiError';
    this.status = status;
    this.payload = payload;
    if (payload && typeof payload === 'object' && 'code' in payload) {
      const raw = (payload as { code?: unknown }).code;
      if (typeof raw === 'string') {
        this.code = raw;
      }
    }
  }
}

export function buildQueryString(
  params: Record<string, string | number | boolean | undefined | null>
): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue;
    qs.set(k, String(v));
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : '';
}

export async function enterpriseRequestJson<T>(
  path: string,
  options: BackendApiClientOptions,
  init?: RequestInit
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init);
  if (!response.ok) {
    throw new EnterpriseApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export function orgApiPrefix(orgSlug: string): string {
  return `/api/v1/organizations/${encodeURIComponent(orgSlug)}`;
}

/** Canonical monitoring modules strictly limited to the 6 approved domains (hardware is inside infrastructure). */
export const CANONICAL_MODULES = [
  'software',
  'infrastructure',
  'database',
  'network',
  'security',
  'storage_backup',
] as const;

export type CanonicalModuleId = (typeof CANONICAL_MODULES)[number];

export const CANONICAL_MODULE_LABELS: Record<CanonicalModuleId, { fa: string; en: string }> = {
  software: { fa: 'نرم‌افزار', en: 'Software' },
  infrastructure: { fa: 'زیرساخت و سخت‌افزار', en: 'Infrastructure (incl. Hardware)' },
  database: { fa: 'پایگاه داده', en: 'Database' },
  network: { fa: 'شبکه', en: 'Network' },
  security: { fa: 'امنیت', en: 'Security' },
  storage_backup: { fa: 'ذخیره‌سازی و پشتیبان‌گیری', en: 'Storage & Backup' },
};

/** Exact 3-state policy evaluation semantics — missing data is NEVER success. */
export type ThreeStateEvaluation = 'MET' | 'NOT_MET' | 'INSUFFICIENT_DATA';

export function normalizePolicyEvalStatus(raw: string): ThreeStateEvaluation {
  const s = (raw || '').toLowerCase();
  if (s === 'matched' || s === 'met') return 'MET';
  if (s === 'not_matched' || s === 'not_met') return 'NOT_MET';
  return 'INSUFFICIENT_DATA';
}

export function isValidSha256Hex(value: string): boolean {
  return /^[0-9a-fA-F]{64}$/.test((value || '').trim());
}
