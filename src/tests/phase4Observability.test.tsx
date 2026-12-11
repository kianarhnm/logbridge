// @vitest-environment jsdom
/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { STORAGE_KEYS } from '../services/storageService';
import { AdminObservabilityPage } from '../pages/admin/AdminOperationsPages';
import { getPlatformObservability } from '../services/platformApiService';

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderWithProviders(ui: React.ReactElement) {
  window.localStorage.setItem(STORAGE_KEYS.LANG, 'en');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 4 Platform Observability Integration', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('fetches /api/v1/platform/observability/ cleanly and renders live diagnostics on AdminObservabilityPage', async () => {
    const sampleObservability = {
      generated_at: '2026-12-10T12:00:00Z',
      database: {
        status: 'connected',
        ping_latency_ms: 1.42,
        applied_migrations: 34,
      },
      http_runtime: {
        process_started_at: '2026-12-10T10:00:00Z',
        window_sample_size: 48,
        total_requests: 120,
        client_error_requests: 2,
        server_error_requests: 1,
        server_error_rate_pct: 0.83,
        slow_requests: 1,
        avg_latency_ms: 18.4,
        p95_latency_ms: 42.7,
        max_latency_ms: 1240.2,
        recent_anomalies: [
          {
            timestamp: '2026-12-10T11:58:00Z',
            method: 'GET',
            path_group: '/api/v1/organizations/meridian/incidents/:id/correlation/',
            status_code: 200,
            duration_ms: 1240.2,
            correlation_id: 'corr-slow-99',
            kind: 'slow_request',
          },
        ],
      },
      telemetry_pipeline_24h: {
        total_records: 500,
        processed_records: 492,
        duplicate_records: 6,
        failed_records: 2,
        retryable_failed_records: 1,
      },
      integrations: {
        total: 12,
        active: 11,
        error: 1,
      },
      access_governance: {
        active_collaboration_grants: 3,
        overdue_grants_pending_sweep: 0,
        overdue_invitations_pending_sweep: 1,
        overdue_support_sessions_pending_sweep: 0,
        denied_authorization_events_24h: 4,
      },
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.endsWith('/api/v1/platform/observability/')) {
        return makeJsonResponse({ observability: sampleObservability });
      }
      return makeJsonResponse({ detail: 'Unexpected endpoint' }, 404);
    });

    const directResult = await getPlatformObservability({
      apiBaseUrl: 'https://api.example.test',
      bearerToken: 'admin-token-123',
    });
    expect(directResult.database.status).toBe('connected');
    expect(directResult.http_runtime.p95_latency_ms).toBe(42.7);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    renderWithProviders(<AdminObservabilityPage />);

    await waitFor(() => {
      expect(screen.getByText('1.42 ms')).toBeTruthy();
      expect(screen.getByText('42.7 ms')).toBeTruthy();
      expect(screen.getByText('492 / 500')).toBeTruthy();
      expect(screen.getByText('corr-slow-99')).toBeTruthy();
    });

    // Can switch cleanly to Demo preview mode and back
    fireEvent.click(screen.getByRole('button', { name: /Demo Sandbox/i }));
    await waitFor(() => {
      expect(screen.getByText(/RBAC Tenant & Module Guard/i)).toBeTruthy();
    });
  });

  it('displays retry gate and empty anomaly state cleanly when API returns 503 then recovers', async () => {
    let attempt = 0;
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => {
      attempt += 1;
      if (attempt === 1) {
        return makeJsonResponse(
          { detail: 'Backend offline' },
          503
        );
      }
      return makeJsonResponse({
        observability: {
          generated_at: '2026-12-10T12:00:00Z',
          database: { status: 'connected', ping_latency_ms: 0.95, applied_migrations: 34 },
          http_runtime: {
            process_started_at: '2026-12-10T10:00:00Z',
            window_sample_size: 10,
            total_requests: 10,
            client_error_requests: 0,
            server_error_requests: 0,
            server_error_rate_pct: 0,
            slow_requests: 0,
            avg_latency_ms: 9.2,
            p95_latency_ms: 14.0,
            max_latency_ms: 15.1,
            recent_anomalies: [],
          },
          telemetry_pipeline_24h: {
            total_records: 0,
            processed_records: 0,
            duplicate_records: 0,
            failed_records: 0,
            retryable_failed_records: 0,
          },
          integrations: { total: 0, active: 0, error: 0 },
          access_governance: {
            active_collaboration_grants: 0,
            overdue_grants_pending_sweep: 0,
            overdue_invitations_pending_sweep: 0,
            overdue_support_sessions_pending_sweep: 0,
            denied_authorization_events_24h: 0,
          },
        },
      });
    });

    renderWithProviders(<AdminObservabilityPage />);

    await waitFor(() => {
      expect(screen.getByText(/Backend offline/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(screen.getByText('0.95 ms')).toBeTruthy();
      expect(screen.getByText(/No Slow Requests or Server Errors Recorded/i)).toBeTruthy();
    });
  });
});
