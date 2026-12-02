/**
 * Central API base URL for all backend services.
 *
 * - On Vercel, when the Django backend is a separate project/domain, set
 *   VITE_API_BASE_URL (e.g. https://logbridge-api.vercel.app) in the frontend
 *   project's Environment Variables.
 * - Leave it empty to use same-origin relative paths (/api/v1/...), which works
 *   with the Vite dev proxy or a Vercel rewrite that proxies /api to the backend.
 */
type ViteEnvShape = { env?: Record<string, string | undefined> };

export function getDefaultApiBaseUrl(): string {
  const raw = (import.meta as unknown as ViteEnvShape).env?.VITE_API_BASE_URL;
  return typeof raw === 'string' ? raw.trim().replace(/\/+$/, '') : '';
}
