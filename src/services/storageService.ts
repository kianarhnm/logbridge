/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

export const STORAGE_KEYS = {
  LANG: 'logbridge_v3_lang',
  THEME: 'logbridge_v3_theme',
  SESSION_ACCOUNT_ID: 'logbridge_v3_account_id',
  ACTIVE_ORG_SLUG: 'logbridge_v3_active_org_slug',
  STORE_SNAPSHOT: 'logbridge_v3_store_snapshot',
  BACKEND_SESSION_HINT: 'logbridge_v3_backend_hint',
} as const;

export function loadFromStorage<T>(key: string, fallback: T): T {
  try {
    if (typeof window === 'undefined') return fallback;
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch (err) {
    console.warn(`[LogBridge Storage] Failed to parse key ${key}:`, err);
    return fallback;
  }
}

export function saveToStorage<T>(key: string, data: T): void {
  try {
    if (typeof window === 'undefined') return;
    localStorage.setItem(key, JSON.stringify(data));
  } catch (err) {
    console.error(`[LogBridge Storage] Failed to save key ${key}:`, err);
  }
}

export function clearLogBridgeStorage(): void {
  try {
    if (typeof window === 'undefined') return;
    Object.values(STORAGE_KEYS).forEach((k) => {
      localStorage.removeItem(k);
    });
  } catch (err) {
    console.error('[LogBridge Storage] Failed to clear storage:', err);
  }
}
