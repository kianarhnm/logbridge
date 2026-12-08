/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

export interface BackendApiClientOptions {
  apiBaseUrl?: string;
  bearerToken?: string;
}

export interface BackendUserDto {
  id: string;
  email: string;
  account_status: string;
  email_verified?: boolean;
  is_email_verified?: boolean;
  email_verified_at?: string | null;
  is_platform_admin?: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface BackendOrganizationDto {
  id: string;
  name: string;
  slug: string;
  legal_name?: string;
  status: string;
  industry?: string;
  website?: string;
  primary_contact_email?: string;
  country_code?: string;
  timezone_name?: string;
  created_by?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface BackendMembershipDto {
  id: string;
  user_id: string;
  email: string;
  status: string;
  is_owner: boolean;
  joined_at: string | null;
  created_at: string;
}

export interface BackendOrgMembershipEntry {
  organization: BackendOrganizationDto;
  membership: BackendMembershipDto;
}

export interface BackendLoginResponseDto {
  access: string;
  token_type: string;
  expires_in: number;
  user: BackendUserDto;
}

export interface BackendRegisterResponseDto {
  user: BackendUserDto;
  verification_required: boolean;
  detail: string;
}

export interface BackendRefreshResponseDto {
  access: string;
  token_type: string;
  expires_in: number;
}

export class AuthApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.name = 'AuthApiError';
    this.status = status;
    this.payload = payload;
  }
}

export function resolveApiBaseUrl(explicitBaseUrl?: string): string {
  const fromArg = (explicitBaseUrl || '').trim().replace(/\/+$/, '');
  if (fromArg) return fromArg;

  try {
    const metaEnv = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
    const fromEnv = (metaEnv?.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '');
    if (fromEnv) return fromEnv;
  } catch {
    // Ignore when import.meta.env is unavailable
  }
  return '';
}

export function readCookieValue(name: string): string {
  if (typeof document === 'undefined' || !document.cookie) return '';
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return '';
}

export function extractApiErrorMessage(status: number, payload: unknown): string {
  if (typeof payload === 'string' && payload.trim()) {
    return payload.trim();
  }
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>;
    if (typeof obj.detail === 'string' && obj.detail.trim()) {
      return obj.detail.trim();
    }
    const messages: string[] = [];
    for (const [key, val] of Object.entries(obj)) {
      if (Array.isArray(val) && val.length > 0) {
        messages.push(`${key}: ${val.map(String).join(', ')}`);
      } else if (typeof val === 'string' && val.trim()) {
        messages.push(`${key}: ${val.trim()}`);
      }
    }
    if (messages.length > 0) {
      return messages.join(' | ');
    }
  }
  return `HTTP ${status}`;
}

// Opt-in in-memory refresh hook registered by AuthSessionContext only while a backend session is active.
type RefreshHandler = () => Promise<string | null>;
let activeRefreshHandler: RefreshHandler | null = null;
let inflightRefreshPromise: Promise<string | null> | null = null;

export function registerTokenRefreshHandler(handler: RefreshHandler): void {
  activeRefreshHandler = handler;
}

export function clearTokenRefreshHandler(): void {
  activeRefreshHandler = null;
  inflightRefreshPromise = null;
}

export async function attemptAccessTokenRefresh(): Promise<string | null> {
  if (!activeRefreshHandler) return null;
  if (!inflightRefreshPromise) {
    inflightRefreshPromise = activeRefreshHandler()
      .catch(() => null)
      .finally(() => {
        inflightRefreshPromise = null;
      });
  }
  return inflightRefreshPromise;
}

export async function fetchCsrfToken(options: BackendApiClientOptions = {}): Promise<string> {
  const base = resolveApiBaseUrl(options.apiBaseUrl);
  const response = await fetch(`${base}/api/v1/auth/csrf/`, {
    method: 'GET',
    credentials: 'include',
    headers: { Accept: 'application/json' },
  });
  const text = await response.text();
  let parsed: { csrfToken?: string } | null = null;
  if (text) {
    try {
      parsed = JSON.parse(text) as { csrfToken?: string };
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    throw new AuthApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed || text),
      parsed || text
    );
  }
  return (parsed?.csrfToken || readCookieValue('csrftoken') || '').trim();
}

export async function executeApiRequest(
  path: string,
  options: BackendApiClientOptions = {},
  init: RequestInit = {},
  allowRefreshRetry = true
): Promise<{ response: Response; parsed: unknown }> {
  const base = resolveApiBaseUrl(options.apiBaseUrl);
  const url = `${base}${path}`;
  const method = (init.method || 'GET').toUpperCase();
  const headers = new Headers(init.headers);

  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const trimmedToken = options.bearerToken?.trim() || '';
  if (trimmedToken) {
    headers.set('Authorization', `Bearer ${trimmedToken}`);
  } else if (method !== 'GET' && method !== 'HEAD' && !headers.has('X-CSRFToken')) {
    let csrf = readCookieValue('csrftoken');
    if (!csrf) {
      try {
        csrf = await fetchCsrfToken(options);
      } catch {
        csrf = '';
      }
    }
    if (csrf) {
      headers.set('X-CSRFToken', csrf);
    }
  }

  let response = await fetch(url, {
    credentials: 'include',
    ...init,
    headers,
  });

  if (
    response.status === 401 &&
    allowRefreshRetry &&
    !path.includes('/auth/login/') &&
    !path.includes('/auth/refresh/') &&
    !path.includes('/auth/logout/')
  ) {
    const nextToken = await attemptAccessTokenRefresh();
    if (nextToken && nextToken !== trimmedToken) {
      const retryHeaders = new Headers(headers);
      retryHeaders.set('Authorization', `Bearer ${nextToken}`);
      response = await fetch(url, {
        credentials: 'include',
        ...init,
        headers: retryHeaders,
      });
    }
  }

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  return { response, parsed };
}

async function requestAuthJson<T>(
  path: string,
  options: BackendApiClientOptions = {},
  init: RequestInit = {}
): Promise<T> {
  const { response, parsed } = await executeApiRequest(path, options, init, true);
  if (!response.ok) {
    throw new AuthApiError(
      response.status,
      extractApiErrorMessage(response.status, parsed),
      parsed
    );
  }
  return parsed as T;
}

export async function registerBackendUser(
  payload: { email: string; password: string },
  options: BackendApiClientOptions = {}
): Promise<BackendRegisterResponseDto> {
  return requestAuthJson<BackendRegisterResponseDto>('/api/v1/auth/register/', options, {
    method: 'POST',
    body: JSON.stringify({
      email: payload.email.trim(),
      password: payload.password,
    }),
  });
}

export async function loginWithBackendCredentials(
  credentials: { email: string; password: string },
  options: BackendApiClientOptions = {}
): Promise<BackendLoginResponseDto> {
  const csrfToken = await fetchCsrfToken(options);
  return requestAuthJson<BackendLoginResponseDto>('/api/v1/auth/login/', options, {
    method: 'POST',
    headers: csrfToken ? { 'X-CSRFToken': csrfToken } : undefined,
    body: JSON.stringify({
      email: credentials.email.trim(),
      password: credentials.password,
    }),
  });
}

export async function refreshBackendAccessToken(
  options: BackendApiClientOptions = {}
): Promise<BackendRefreshResponseDto> {
  let csrfToken = readCookieValue('csrftoken');
  if (!csrfToken) {
    try {
      csrfToken = await fetchCsrfToken(options);
    } catch {
      csrfToken = '';
    }
  }
  return requestAuthJson<BackendRefreshResponseDto>('/api/v1/auth/refresh/', options, {
    method: 'POST',
    headers: csrfToken ? { 'X-CSRFToken': csrfToken } : undefined,
  });
}

export async function logoutBackendSession(
  options: BackendApiClientOptions = {}
): Promise<void> {
  let csrfToken = '';
  try {
    csrfToken = await fetchCsrfToken(options);
  } catch {
    csrfToken = readCookieValue('csrftoken');
  }
  await requestAuthJson<{ detail: string }>('/api/v1/auth/logout/', options, {
    method: 'POST',
    headers: csrfToken ? { 'X-CSRFToken': csrfToken } : undefined,
  });
}

export async function getBackendMe(
  options: BackendApiClientOptions = {}
): Promise<BackendUserDto> {
  const data = await requestAuthJson<{ user: BackendUserDto }>('/api/v1/auth/me/', options, {
    method: 'GET',
  });
  return data.user;
}

export async function confirmEmailVerification(
  token: string,
  options: BackendApiClientOptions = {}
): Promise<{ detail: string; user: BackendUserDto }> {
  return requestAuthJson<{ detail: string; user: BackendUserDto }>(
    '/api/v1/auth/email/verification/confirm/',
    options,
    {
      method: 'POST',
      body: JSON.stringify({ token: token.trim() }),
    }
  );
}

export async function requestEmailVerification(
  email: string,
  options: BackendApiClientOptions = {}
): Promise<{ detail: string }> {
  return requestAuthJson<{ detail: string }>(
    '/api/v1/auth/email/verification/request/',
    options,
    {
      method: 'POST',
      body: JSON.stringify({ email: email.trim() }),
    }
  );
}

export async function requestPasswordReset(
  email: string,
  options: BackendApiClientOptions = {}
): Promise<{ detail: string }> {
  return requestAuthJson<{ detail: string }>(
    '/api/v1/auth/password/reset/request/',
    options,
    {
      method: 'POST',
      body: JSON.stringify({ email: email.trim() }),
    }
  );
}

export async function confirmPasswordReset(
  payload: { token: string; new_password: string },
  options: BackendApiClientOptions = {}
): Promise<{ detail: string }> {
  return requestAuthJson<{ detail: string }>(
    '/api/v1/auth/password/reset/confirm/',
    options,
    {
      method: 'POST',
      body: JSON.stringify({
        token: payload.token.trim(),
        new_password: payload.new_password,
      }),
    }
  );
}

export async function listBackendOrganizations(
  options: BackendApiClientOptions = {}
): Promise<BackendOrgMembershipEntry[]> {
  const data = await requestAuthJson<{ results?: BackendOrgMembershipEntry[] }>(
    '/api/v1/organizations/',
    options,
    { method: 'GET' }
  );
  return Array.isArray(data.results) ? data.results : [];
}

export async function createBackendOrganization(
  payload: {
    name: string;
    slug?: string;
    legal_name?: string;
    industry?: string;
    website?: string;
    primary_contact_email?: string;
    country_code?: string;
    timezone_name?: string;
  },
  options: BackendApiClientOptions = {}
): Promise<BackendOrgMembershipEntry> {
  return requestAuthJson<BackendOrgMembershipEntry>('/api/v1/organizations/', options, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}
