/**
 * @vitest-environment jsdom
 */
import React from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { AppRoutes } from '../app/router';
import { STORAGE_KEYS } from '../services/storageService';

const ORG_ID = '11111111-1111-1111-1111-111111111111';
const SERVICE_ID = '22222222-2222-2222-2222-222222222222';
const ENV_ID = '33333333-3333-3333-3333-333333333333';
const INTEGRATION_ID = '44444444-4444-4444-4444-444444444444';
const CRED_1_ID = '55555555-5555-5555-5555-555555555555';
const CRED_2_ID = '66666666-6666-6666-6666-666666666666';
const SERIES_ID = '77777777-7777-7777-7777-777777777777';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderIntegrationsPage(lang: 'en' | 'fa' = 'en') {
  localStorage.clear();
  localStorage.setItem(STORAGE_KEYS.LANG, lang);
  localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, 'acc-dual-owner');
  return render(
    <UiPreferencesProvider>
      <PlatformStoreProvider>
        <AuthSessionProvider>
          <MemoryRouter initialEntries={['/org/hypershop/integrations']}>
            <AppRoutes />
          </MemoryRouter>
        </AuthSessionProvider>
      </PlatformStoreProvider>
    </UiPreferencesProvider>
  );
}

describe('Phase 5.7 OpenTelemetry Integration & Telemetry Console', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  afterEach(() => {
    vi.restoreAllMocks();
    cleanup();
  });

  it('connects OpenTelemetry, displays one-time secret once, rotates/revokes credentials, runs health check, and explores logs & metrics', async () => {
    let created = false;
    let rotated = false;
    let revoked = false;

    const baseIntegration = {
      id: INTEGRATION_ID,
      organization: ORG_ID,
      service: SERVICE_ID,
      service_slug: 'checkout-api',
      environment: ENV_ID,
      environment_slug: 'staging',
      definition: '88888888-8888-8888-8888-888888888888',
      definition_code: 'opentelemetry_otlp',
      protocol: 'otlp_http',
      supported_signals: ['logs', 'metrics'],
      monitoring_module: 'SOFTWARE',
      name: 'Checkout OTLP HTTP',
      status: 'active',
      config: { enable_logs: true, enable_metrics: true, strict_resource_match: false },
      config_version: 1,
      last_success_at: null,
      last_failure_at: null,
      last_error_code: '',
      last_error_summary: '',
      otlp_logs_path: '/api/v1/otlp/v1/logs',
      otlp_metrics_path: '/api/v1/otlp/v1/metrics',
      created_by: null,
      updated_by: null,
      created_at: '2026-11-29T10:00:00Z',
      updated_at: '2026-11-29T10:00:00Z',
    };

    const cred1 = {
      id: CRED_1_ID,
      organization: ORG_ID,
      integration: INTEGRATION_ID,
      service: SERVICE_ID,
      environment: ENV_ID,
      name: 'otel-collector-primary',
      key_id: 'lb_otel_primary_1',
      status: 'active',
      is_active: true,
      is_expired: false,
      expires_at: null,
      created_by: null,
      revoked_at: null,
      revoked_by: null,
      rotated_from: null,
      last_used_at: null,
      created_at: '2026-11-29T10:00:00Z',
      updated_at: '2026-11-29T10:00:00Z',
    };

    const cred2 = {
      ...cred1,
      id: CRED_2_ID,
      name: 'otel-collector-primary',
      key_id: 'lb_otel_rotated_2',
      rotated_from: CRED_1_ID,
    };

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/services/') && !url.includes('/environments/')) {
        return jsonResponse({
          results: [
            {
              id: SERVICE_ID,
              organization: ORG_ID,
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'application',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes(`/services/${SERVICE_ID}/environments/`)) {
        return jsonResponse({
          results: [
            {
              id: ENV_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              name: 'Staging',
              slug: 'staging',
              environment_type: 'staging',
              is_restricted: false,
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes('/integrations/opentelemetry/') && method === 'POST') {
        created = true;
        return jsonResponse(
          {
            integration: baseIntegration,
            otlp_endpoints: {
              logs: '/api/v1/otlp/v1/logs',
              metrics: '/api/v1/otlp/v1/metrics',
            },
            credential: cred1,
            secret: 'otlp_once_secret_xyz',
            bearer_token: 'lb_otel_primary_1.otlp_once_secret_xyz',
            warning: 'Store this OpenTelemetry OTLP secret securely now; it cannot be retrieved again.',
          },
          201
        );
      }

      if (url.includes('/credentials/') && url.includes('/rotate/') && method === 'POST') {
        rotated = true;
        return jsonResponse(
          {
            credential: cred2,
            secret: 'otlp_rotated_secret_abc',
            bearer_token: 'lb_otel_rotated_2.otlp_rotated_secret_abc',
            warning: 'Store this rotated OpenTelemetry secret securely now; the previous credential is inactive.',
          },
          201
        );
      }

      if (url.includes('/credentials/') && url.includes('/revoke/') && method === 'POST') {
        revoked = true;
        return jsonResponse({
          credential: {
            ...cred2,
            status: 'revoked',
            is_active: false,
            revoked_at: '2026-11-29T10:05:00Z',
          },
        });
      }

      if (url.includes('/credentials/') && method === 'GET') {
        if (!created) return jsonResponse({ results: [] });
        if (revoked) {
          return jsonResponse({
            results: [{ ...cred2, status: 'revoked', is_active: false }],
          });
        }
        if (rotated) {
          return jsonResponse({
            results: [
              cred2,
              { ...cred1, status: 'revoked', is_active: false },
            ],
          });
        }
        return jsonResponse({ results: [cred1] });
      }

      if (url.includes('/check/') && method === 'POST') {
        return jsonResponse(
          {
            check_run: {
              id: '99999999-9999-9999-9999-999999999999',
              organization: ORG_ID,
              integration: INTEGRATION_ID,
              triggered_by: null,
              check_type: 'self_check',
              started_at: '2026-11-29T10:01:00Z',
              completed_at: '2026-11-29T10:01:01Z',
              status: 'success',
              failure_code: '',
              diagnostic_summary: 'OTLP configuration is ready, but no telemetry has been received yet.',
              details: {
                health_state: 'configured_no_telemetry',
                telemetry_received: false,
                checks: {
                  definition_active: true,
                  integration_active: true,
                  service_active: true,
                  environment_active: true,
                  organization_software_module: true,
                  service_software_module: true,
                  active_credential_present: true,
                  no_recent_ingestion_failure: true,
                },
              },
              created_at: '2026-11-29T10:01:01Z',
            },
          },
          201
        );
      }

      if (url.includes('/integrations/') && method === 'GET') {
        return jsonResponse({ results: created ? [baseIntegration] : [] });
      }

      if (url.includes('/telemetry/logs/')) {
        return jsonResponse({
          results: [
            {
              id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'staging',
              integration: INTEGRATION_ID,
              monitoring_module: 'SOFTWARE',
              source: 'otlp_http',
              source_event_id: 'log-1',
              event_type: 'otel.log',
              severity: 'ERROR',
              message: 'Payment gateway timeout during checkout',
              occurred_at: '2026-11-29T10:02:00Z',
              received_at: '2026-11-29T10:02:01Z',
              attributes: {
                trace_id: '0123456789abcdef0123456789abcdef',
                http_route: '/v1/checkout',
              },
              fingerprint: 'fp-1',
              created_at: '2026-11-29T10:02:01Z',
            },
          ],
        });
      }

      if (url.includes(`/telemetry/metrics/series/${SERIES_ID}/points/`)) {
        return jsonResponse({
          series: {
            id: SERIES_ID,
            organization: ORG_ID,
            service: SERVICE_ID,
            service_slug: 'checkout-api',
            environment: ENV_ID,
            environment_slug: 'staging',
            integration: INTEGRATION_ID,
            monitoring_module: 'SOFTWARE',
            source: 'otlp_http',
            name: 'http.server.error_rate',
            description: 'HTTP 5xx ratio',
            unit: 'ratio',
            metric_type: 'gauge',
            temporality: 'unspecified',
            is_monotonic: null,
            instrumentation_scope: { name: 'checkout-meter' },
            resource_attributes: { 'service.name': 'checkout-api' },
            attributes: { route: '/v1/checkout' },
            series_fingerprint: 'sfp-1',
            last_point_at: '2026-11-29T10:03:00Z',
            last_value: 0.14,
            created_at: '2026-11-29T10:00:00Z',
            updated_at: '2026-11-29T10:03:00Z',
          },
          results: [
            {
              id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
              series: SERIES_ID,
              timestamp: '2026-11-29T10:02:00Z',
              start_timestamp: null,
              value: 0.04,
              value_type: 'double',
              point_fingerprint: 'pfp-1',
              created_at: '2026-11-29T10:02:00Z',
            },
            {
              id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
              series: SERIES_ID,
              timestamp: '2026-11-29T10:03:00Z',
              start_timestamp: null,
              value: 0.14,
              value_type: 'double',
              point_fingerprint: 'pfp-2',
              created_at: '2026-11-29T10:03:00Z',
            },
          ],
        });
      }

      if (url.includes('/telemetry/metrics/series/')) {
        return jsonResponse({
          results: [
            {
              id: SERIES_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'staging',
              integration: INTEGRATION_ID,
              monitoring_module: 'SOFTWARE',
              source: 'otlp_http',
              name: 'http.server.error_rate',
              description: 'HTTP 5xx ratio',
              unit: 'ratio',
              metric_type: 'gauge',
              temporality: 'unspecified',
              is_monotonic: null,
              instrumentation_scope: { name: 'checkout-meter' },
              resource_attributes: { 'service.name': 'checkout-api' },
              attributes: { route: '/v1/checkout' },
              series_fingerprint: 'sfp-1',
              last_point_at: '2026-11-29T10:03:00Z',
              last_value: 0.14,
              created_at: '2026-11-29T10:00:00Z',
              updated_at: '2026-11-29T10:03:00Z',
            },
          ],
        });
      }

      return jsonResponse({ detail: `Unhandled test route ${url}` }, 404);
    });

    renderIntegrationsPage('en');

    // Initial live logs and integrations empty state finish loading
    await waitFor(() => {
      expect(screen.getByText(/Payment gateway timeout during checkout/i)).toBeTruthy();
      expect(screen.getByText(/No OpenTelemetry Integrations Configured/i)).toBeTruthy();
    });
    expect(screen.getByText(/trace_id=0123456789abcdef0123456789abcdef/i)).toBeTruthy();

    // Open Connect OpenTelemetry form, wait for service & environment options, and submit
    fireEvent.click(screen.getByRole('button', { name: /Connect OpenTelemetry/i }));
    await waitFor(() => {
      expect(screen.getByText(/Staging \(staging\)/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Save OpenTelemetry Integration/i }));

    await waitFor(() => {
      expect(screen.getByText('otlp_once_secret_xyz')).toBeTruthy();
      expect(screen.getByText('lb_otel_primary_1.otlp_once_secret_xyz')).toBeTruthy();
    });
    expect(screen.getByText('/api/v1/otlp/v1/logs')).toBeTruthy();
    expect(screen.getByText('/api/v1/otlp/v1/metrics')).toBeTruthy();

    // Dismiss one-time secret and confirm it disappears from DOM
    fireEvent.click(screen.getByRole('button', { name: /Dismiss secret/i }));
    expect(screen.queryByText(/otlp_once_secret_xyz/i)).toBeNull();

    // Run readiness health check -> renders dict checks & configured_no_telemetry state without crashing
    fireEvent.click(screen.getByRole('button', { name: /Run Check/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/OTLP configuration is ready, but no telemetry has been received yet/i)
      ).toBeTruthy();
      expect(screen.getByText(/definition_active: OK/i)).toBeTruthy();
    });

    // Rotate credential -> new one-time secret renders
    fireEvent.click(screen.getByRole('button', { name: /Rotate/i }));
    await waitFor(() => {
      expect(screen.getByText('otlp_rotated_secret_abc')).toBeTruthy();
      expect(screen.getByText('lb_otel_rotated_2.otlp_rotated_secret_abc')).toBeTruthy();
      expect(screen.getByText('lb_otel_rotated_2')).toBeTruthy();
    });

    // Revoke rotated credential -> REVOKED status shown
    fireEvent.click(screen.getByRole('button', { name: /Revoke/i }));
    await waitFor(() => {
      expect(screen.getByText('REVOKED')).toBeTruthy();
    });

    // Switch to Application Metrics tab & verify chart + points
    fireEvent.click(screen.getByRole('button', { name: /Application Metrics/i }));
    await waitFor(() => {
      expect(screen.getByLabelText(/Metric trend chart/i)).toBeTruthy();
      expect(screen.getByText(/HTTP 5xx ratio/i)).toBeTruthy();
    });

    expect(fetchMock).toHaveBeenCalled();
  });

  it('displays API error banner on 403/400 response and renders Persian RTL view cleanly', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/integrations/')) {
        return jsonResponse({ detail: 'Missing integration.view permission.' }, 403);
      }
      if (url.includes('/telemetry/logs/')) {
        return jsonResponse({ results: [] });
      }
      return jsonResponse({ results: [] });
    });

    renderIntegrationsPage('fa');

    await waitFor(() => {
      expect(screen.getByText(/Missing integration\.view permission\./i)).toBeTruthy();
    });
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    expect(screen.getByText(/اتصال‌دهنده استاندارد OpenTelemetry/i)).toBeTruthy();
  });

  it('renders failing health badge and passes lowercase severity, environment_id, since, and until filters', async () => {
    const requestedLogUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();

      if (url.includes('/services/') && !url.includes('/environments/')) {
        return jsonResponse({
          results: [
            {
              id: SERVICE_ID,
              organization: ORG_ID,
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'application',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes(`/services/${SERVICE_ID}/environments/`)) {
        return jsonResponse({
          results: [
            {
              id: ENV_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              name: 'Staging',
              slug: 'staging',
              environment_type: 'staging',
              is_restricted: false,
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes('/credentials/')) {
        return jsonResponse({ results: [] });
      }

      if (url.includes('/integrations/')) {
        return jsonResponse({
          results: [
            {
              id: INTEGRATION_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'staging',
              definition: '88888888-8888-8888-8888-888888888888',
              definition_code: 'opentelemetry_otlp',
              protocol: 'otlp_http',
              supported_signals: ['logs', 'metrics'],
              monitoring_module: 'SOFTWARE',
              name: 'Checkout OTLP HTTP',
              status: 'active',
              health_state: 'failing',
              config: { enable_logs: true, enable_metrics: true },
              config_version: 1,
              last_success_at: null,
              last_failure_at: '2026-11-29T10:15:00Z',
              last_error_code: 'malformed_otlp_json',
              last_error_summary: 'Malformed OTLP JSON payload.',
              otlp_logs_path: '/api/v1/otlp/v1/logs',
              otlp_metrics_path: '/api/v1/otlp/v1/metrics',
              created_by: null,
              updated_by: null,
              created_at: '2026-11-29T10:00:00Z',
              updated_at: '2026-11-29T10:15:00Z',
            },
          ],
        });
      }

      if (url.includes('/telemetry/logs/')) {
        requestedLogUrls.push(url);
        return jsonResponse({ results: [] });
      }

      return jsonResponse({ results: [] });
    });

    renderIntegrationsPage('en');

    await waitFor(() => {
      expect(screen.getByText('FAILING')).toBeTruthy();
      expect(screen.getByText(/Malformed OTLP JSON payload\./i)).toBeTruthy();
    });

    // Filter Explorer by Service -> loads Environments -> select environment, lowercase warning, since/until
    fireEvent.change(screen.getByLabelText('Filter by service'), {
      target: { value: SERVICE_ID },
    });
    await waitFor(() => {
      expect(screen.getByLabelText('Filter by environment')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText('Filter by environment'), {
      target: { value: ENV_ID },
    });
    fireEvent.change(screen.getByLabelText('Filter by severity'), {
      target: { value: 'warning' },
    });
    fireEvent.change(screen.getByLabelText('Since'), {
      target: { value: '2026-11-29T09:00' },
    });
    fireEvent.change(screen.getByLabelText('Until'), {
      target: { value: '2026-11-29T11:00' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Apply/i }));

    await waitFor(() => {
      const lastUrl = requestedLogUrls[requestedLogUrls.length - 1] || '';
      expect(lastUrl).toContain(`service_id=${SERVICE_ID}`);
      expect(lastUrl).toContain(`environment_id=${ENV_ID}`);
      expect(lastUrl).toContain('severity=warning');
      expect(lastUrl).toContain('since=');
      expect(lastUrl).toContain('until=');
    });
  });

  it('edits OTel integration config, filters archived integrations, restores cleanly, and enforces live authorization/me RBAC', async () => {
    let archived = false;
    let integrationState = {
      id: INTEGRATION_ID,
      organization: ORG_ID,
      service: SERVICE_ID,
      service_slug: 'checkout-api',
      environment: ENV_ID,
      environment_slug: 'staging',
      definition: '88888888-8888-8888-8888-888888888888',
      definition_code: 'opentelemetry_otlp',
      protocol: 'otlp_http',
      supported_signals: ['logs', 'metrics'],
      monitoring_module: 'SOFTWARE',
      name: 'Checkout OTLP HTTP',
      status: 'active',
      config: {
        expected_service_name: 'checkout-api',
        expected_deployment_environment: 'staging',
        enable_logs: true,
        enable_metrics: true,
        strict_resource_match: false,
      },
      config_version: 1,
      last_success_at: null,
      last_failure_at: null,
      last_error_code: '',
      last_error_summary: '',
      otlp_logs_path: '/api/v1/otlp/v1/logs',
      otlp_metrics_path: '/api/v1/otlp/v1/metrics',
      created_by: null,
      updated_by: null,
      created_at: '2026-11-29T10:00:00Z',
      updated_at: '2026-11-29T10:00:00Z',
    };

    const requestedIntegrationUrls: string[] = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization_id: ORG_ID,
          organization_slug: 'hypershop',
          is_owner: false,
          effective_permissions: [
            'integration.view',
            'integration.update',
            'integration.delete',
            'integration.secret.manage',
            'telemetry.logs.view',
            'telemetry.metrics.view',
          ],
          roles: ['editor'],
        });
      }

      if (url.includes('/services/') && !url.includes('/environments/')) {
        return jsonResponse({
          results: [
            {
              id: SERVICE_ID,
              organization: ORG_ID,
              name: 'Checkout API',
              slug: 'checkout-api',
              service_type: 'application',
              criticality: 'tier_1_critical',
              lifecycle_status: 'active',
            },
          ],
        });
      }

      if (url.includes(`/services/${SERVICE_ID}/environments/`)) {
        return jsonResponse({ results: [] });
      }

      if (url.includes(`/integrations/${INTEGRATION_ID}/restore/`) && method === 'POST') {
        archived = false;
        integrationState = { ...integrationState, status: 'disabled' };
        return jsonResponse({ integration: integrationState });
      }

      if (url.includes(`/integrations/${INTEGRATION_ID}/`) && method === 'PATCH') {
        const body = JSON.parse(String(init?.body || '{}')) as {
          name?: string;
          config?: Record<string, unknown>;
        };
        integrationState = {
          ...integrationState,
          name: body.name || integrationState.name,
          config: { ...integrationState.config, ...(body.config || {}) } as typeof integrationState.config,
          config_version: integrationState.config_version + 1,
        };
        return jsonResponse({ integration: integrationState });
      }

      if (url.includes(`/integrations/${INTEGRATION_ID}/`) && method === 'DELETE') {
        archived = true;
        integrationState = { ...integrationState, status: 'archived' };
        return jsonResponse({ integration: integrationState });
      }

      if (url.includes('/credentials/')) {
        return jsonResponse({ results: [] });
      }

      if (url.includes('/integrations/') && method === 'GET') {
        requestedIntegrationUrls.push(url);
        const includeArchived = url.includes('include_archived=true');
        if (archived && !includeArchived) {
          return jsonResponse({ results: [] });
        }
        return jsonResponse({ results: [integrationState] });
      }

      return jsonResponse({ results: [] });
    });

    renderIntegrationsPage('en');

    await waitFor(() => {
      expect(screen.getAllByText('Checkout OTLP HTTP').length).toBeGreaterThan(0);
    });
    // Viewer lacks integration.create so Connect OpenTelemetry is hidden via /authorization/me/
    expect(screen.queryByRole('button', { name: /Connect OpenTelemetry/i })).toBeNull();

    // Edit integration configuration via PATCH
    fireEvent.click(screen.getByRole('button', { name: /^Edit$/i }));
    fireEvent.change(screen.getByLabelText(/Edit integration name/i), {
      target: { value: 'Checkout OTLP Primary v2' },
    });
    fireEvent.change(screen.getByLabelText(/Edit expected service\.name/i), {
      target: { value: 'checkout-service-v2' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Checkout OTLP Primary v2').length).toBeGreaterThan(0);
      expect(screen.getByText('v2')).toBeTruthy();
    });

    const otelSection = screen.getByRole('region', {
      name: /OpenTelemetry \(OTLP\/HTTP\) Integration/i,
    });

    // Disconnect (archive) integration -> disappears until Show Archived is toggled
    fireEvent.click(within(otelSection).getByRole('button', { name: /^Disconnect$/i }));
    fireEvent.click(screen.getByRole('button', { name: /Disconnect & Archive/i }));

    await waitFor(() => {
      expect(screen.getByText(/No OpenTelemetry Integrations Configured/i)).toBeTruthy();
    });

    fireEvent.click(within(otelSection).getByRole('checkbox', { name: /Show Archived/i }));
    await waitFor(() => {
      expect(within(otelSection).getByText('ARCHIVED')).toBeTruthy();
      expect(within(otelSection).getByRole('button', { name: /^Restore$/i })).toBeTruthy();
    });
    expect(requestedIntegrationUrls.some((u) => u.includes('include_archived=true'))).toBe(true);

    // Run Check must be disabled while archived
    const runCheckBtn = within(otelSection).getByRole('button', {
      name: /Run Check/i,
    }) as HTMLButtonElement;
    expect(runCheckBtn.disabled).toBe(true);

    // Restore archived integration -> transitions to disabled state
    fireEvent.click(within(otelSection).getByRole('button', { name: /^Restore$/i }));
    await waitFor(() => {
      expect(within(otelSection).getByText('DISABLED')).toBeTruthy();
    });
  });

  it('hides OTel management controls for read-only live RBAC users', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/authorization/me/')) {
        return jsonResponse({
          organization_id: ORG_ID,
          organization_slug: 'hypershop',
          is_owner: false,
          effective_permissions: ['integration.view', 'telemetry.logs.view'],
          roles: ['viewer'],
        });
      }
      if (url.includes('/integrations/')) {
        return jsonResponse({
          results: [
            {
              id: INTEGRATION_ID,
              organization: ORG_ID,
              service: SERVICE_ID,
              service_slug: 'checkout-api',
              environment: ENV_ID,
              environment_slug: 'staging',
              definition: '88888888-8888-8888-8888-888888888888',
              definition_code: 'opentelemetry_otlp',
              protocol: 'otlp_http',
              supported_signals: ['logs', 'metrics'],
              monitoring_module: 'SOFTWARE',
              name: 'Readonly OTLP',
              status: 'active',
              config: { enable_logs: true, enable_metrics: true },
              config_version: 1,
              last_success_at: null,
              last_failure_at: null,
              last_error_code: '',
              last_error_summary: '',
              otlp_logs_path: '/api/v1/otlp/v1/logs',
              otlp_metrics_path: '/api/v1/otlp/v1/metrics',
              created_by: null,
              updated_by: null,
              created_at: '2026-11-29T10:00:00Z',
              updated_at: '2026-11-29T10:00:00Z',
            },
          ],
        });
      }
      return jsonResponse({ results: [] });
    });

    renderIntegrationsPage('en');

    await waitFor(() => {
      expect(screen.getAllByText('Readonly OTLP').length).toBeGreaterThan(0);
    });
    const otelSection = screen.getByRole('region', {
      name: /OpenTelemetry \(OTLP\/HTTP\) Integration/i,
    });
    expect(within(otelSection).queryByRole('button', { name: /Connect OpenTelemetry/i })).toBeNull();
    expect(within(otelSection).queryByRole('button', { name: /^Edit$/i })).toBeNull();
    expect(within(otelSection).queryByRole('button', { name: /^Disable$/i })).toBeNull();
    expect(within(otelSection).queryByRole('button', { name: /^Disconnect$/i })).toBeNull();
    expect(within(otelSection).queryByRole('button', { name: /Issue Key/i })).toBeNull();
  });
});

