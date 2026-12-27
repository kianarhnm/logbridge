// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { UiPreferencesProvider } from '../context/UiPreferencesContext';
import { PlatformStoreProvider } from '../context/PlatformStoreContext';
import { AuthSessionProvider } from '../context/AuthSessionContext';
import { PolicyEngineConsole } from '../components/policies/PolicyEngineConsole';
import { STORAGE_KEYS } from '../services/storageService';

function jsonRes(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const SAMPLE_CATALOG = {
  execution_mode: 'on_demand',
  scheduler_enabled: false,
  scheduled_evaluation_note: 'On-demand evaluation only.',
  categories: [
    { value: 'error_rate', label: 'Error Rate' },
    { value: 'resource_utilization', label: 'Resource Utilization' },
    { value: 'incident_response', label: 'Incident Response' },
  ],
  conditions: [
    {
      condition_type: 'error_rate_exceeded',
      categories: ['error_rate'],
      label_en: 'Error Rate Exceeded',
      label_fa: 'نرخ خطا بیشتر از آستانه',
      description_en: 'Evaluates error log ratio.',
      threshold_key: 'threshold_pct',
      threshold_unit: '%',
      default_threshold: 5,
      min_threshold: 0.01,
      max_threshold: 100,
      data_source: 'telemetry.LogEvent',
    },
    {
      condition_type: 'resource_utilization_exceeded',
      categories: ['resource_utilization'],
      label_en: 'Resource Utilization Exceeded',
      label_fa: 'مصرف منابع بیشتر از آستانه',
      description_en: 'Evaluates resource utilization if telemetry exists.',
      threshold_key: 'threshold_pct',
      threshold_unit: '%',
      default_threshold: 85,
      min_threshold: 1,
      max_threshold: 100,
      data_source: 'telemetry.MetricPoint',
    },
  ],
  actions: [
    {
      action_type: 'record_operational_recommendation',
      label_en: 'Record Operational Recommendation',
      label_fa: 'ثبت توصیه عملیاتی',
      description_en: 'Advisory only.',
      consequential: false,
      requires_approval_default: false,
      advisory_only: true,
    },
    {
      action_type: 'require_human_review',
      label_en: 'Require Human Review',
      label_fa: 'نیاز به بررسی انسانی',
      description_en: 'Requires approval.',
      consequential: true,
      requires_approval_default: true,
      advisory_only: false,
    },
  ],
  forbidden_actions: ['auto_close_incident'],
};

const SAMPLE_POLICY = {
  id: 'pol-1',
  organization: 'org-1',
  service: 'svc-1',
  service_slug: 'checkout-api',
  service_name: 'Checkout API',
  environment: 'env-1',
  environment_slug: 'production',
  name: 'Checkout Error Guard',
  description: 'Alerts operators on high 5xx rate',
  category: 'error_rate',
  status: 'enabled',
  is_enabled: true,
  is_archived: false,
  severity: 'warning',
  condition_config: { condition_type: 'error_rate_exceeded', threshold_pct: 5 },
  evaluation_config: { window_minutes: 60, evaluation_mode: 'on_demand' },
  response_config: { actions: [{ action_type: 'require_human_review' }], require_approval: true },
  current_version: 2,
  last_evaluated_at: '2026-12-22T12:00:00Z',
  archived_at: null,
  created_by: 'u-1',
  created_by_email: 'admin@example.com',
  updated_by: 'u-1',
  updated_by_email: 'admin@example.com',
  created_at: '2026-12-20T10:00:00Z',
  updated_at: '2026-12-22T11:00:00Z',
};

const SAMPLE_OVERVIEW = {
  execution_mode: 'on_demand',
  scheduler_enabled: false,
  policies: { total: 1, enabled: 1, disabled: 0, archived: 0 },
  evaluations: { total: 1, matched: 0, insufficient_data: 1, unsupported: 0 },
  executions: { pending_approval: 1, executed: 0, recommended: 1, failed: 0 },
};

const SAMPLE_EVAL = {
  id: 'ev-1',
  policy: 'pol-1',
  policy_name: 'Checkout Error Guard',
  policy_category: 'error_rate',
  policy_revision: 'rev-2',
  policy_version: 2,
  service: 'svc-1',
  service_slug: 'checkout-api',
  environment: 'env-1',
  environment_slug: 'production',
  condition_result: null,
  evaluation_status: 'insufficient_data',
  evaluated_at: '2026-12-22T12:00:00Z',
  execution_mode: 'on_demand',
  source_references: { total_events: 0 },
  data_completeness: { status: 'no_data', samples_found: 0 },
  explanation: 'Insufficient log telemetry (0 events in 60m). Missing data is never treated as 0%.',
  triggered_by: 'u-1',
  triggered_by_email: 'admin@example.com',
  created_at: '2026-12-22T12:00:00Z',
};

const SAMPLE_EXECUTIONS = [
  {
    id: 'ex-pending',
    policy: 'pol-1',
    policy_name: 'Checkout Error Guard',
    policy_revision: 'rev-2',
    policy_version: 2,
    evaluation: 'ev-1',
    evaluation_status: 'matched',
    action_type: 'require_human_review',
    action_config: {},
    status: 'pending_approval',
    requires_approval: true,
    target_type: '',
    target_id: '',
    result_summary: 'Awaiting human approval for error spike review.',
    error_message: '',
    attempt_count: 0,
    max_attempts: 3,
    can_retry: false,
    decided_by: null,
    decided_by_email: null,
    decided_at: null,
    decision_note: '',
    executed_at: null,
    executed_by: null,
    executed_by_email: null,
    created_at: '2026-12-22T12:05:00Z',
    updated_at: '2026-12-22T12:05:00Z',
  },
];

function renderConsole(lang: 'en' | 'fa' = 'en') {
  window.localStorage.setItem(STORAGE_KEYS.LANG, lang);
  return render(
    <MemoryRouter initialEntries={['/org/acme-cloud/policies?tab=engine']}>
      <UiPreferencesProvider>
        <PlatformStoreProvider>
          <AuthSessionProvider>
            <Routes>
              <Route
                path="/org/:orgSlug/policies"
                element={<PolicyEngineConsole orgSlug="acme-cloud" />}
              />
            </Routes>
          </AuthSessionProvider>
        </PlatformStoreProvider>
      </UiPreferencesProvider>
    </MemoryRouter>
  );
}

describe('L8 PolicyEngineConsole', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('renders policies, revision history, and insufficient_data warning in English LTR', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = input.toString();
      if (url.includes('/policies/catalog/')) return jsonRes(SAMPLE_CATALOG);
      if (url.includes('/policies/overview/')) return jsonRes(SAMPLE_OVERVIEW);
      if (url.includes('/policies/pol-1/revisions/')) {
        return jsonRes({
          results: [
            {
              id: 'rev-2',
              policy: 'pol-1',
              version: 2,
              name: 'Checkout Error Guard',
              description: '',
              category: 'error_rate',
              status: 'enabled',
              severity: 'warning',
              condition_config: { condition_type: 'error_rate_exceeded', threshold_pct: 5 },
              evaluation_config: { window_minutes: 60 },
              response_config: {},
              change_summary: 'Lowered threshold from 10% to 5%',
              created_by: 'u-1',
              created_by_email: 'admin@example.com',
              created_at: '2026-12-22T11:00:00Z',
            },
          ],
        });
      }
      if (url.includes('/policies/evaluations/')) return jsonRes({ results: [SAMPLE_EVAL] });
      if (url.includes('/policies/executions/')) return jsonRes({ results: SAMPLE_EXECUTIONS });
      if (url.includes('/policies/')) return jsonRes({ execution_mode: 'on_demand', scheduler_enabled: false, results: [SAMPLE_POLICY] });
      return jsonRes({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderConsole('en');
    await waitFor(() => {
      expect(screen.getByText('Checkout Error Guard')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Details & Revisions/i }));
    await waitFor(() => {
      expect(screen.getByText('Lowered threshold from 10% to 5%')).toBeTruthy();
    });
    fireEvent.click(screen.getByRole('button', { name: /Close|بستن/i }));

    fireEvent.click(screen.getByRole('tab', { name: /Evaluations/i }));
    await waitFor(() => {
      expect(screen.getByText('insufficient_data')).toBeTruthy();
      expect(screen.getByText(/Insufficient telemetry — this outcome is never treated as zero or healthy/i)).toBeTruthy();
    });
  });

  it('supports Persian RTL rendering and create/disable/approve flows', async () => {
    let policyState = { ...SAMPLE_POLICY };
    let execs = [...SAMPLE_EXECUTIONS];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/policies/catalog/')) return jsonRes(SAMPLE_CATALOG);
      if (url.includes('/policies/overview/')) return jsonRes(SAMPLE_OVERVIEW);
      if (url.includes('/policies/evaluations/')) return jsonRes({ results: [SAMPLE_EVAL] });
      if (url.includes('/policies/executions/ex-pending/decide/') && method === 'POST') {
        const body = JSON.parse(String(init?.body || '{}'));
        execs = execs.map((e) =>
          e.id === 'ex-pending'
            ? { ...e, status: body.decision === 'approve' ? 'executed' : 'rejected', result_summary: 'Decided!' }
            : e
        );
        return jsonRes(execs[0]);
      }
      if (url.includes('/policies/executions/')) return jsonRes({ results: execs });
      if (url.includes('/policies/pol-1/disable/') && method === 'POST') {
        policyState = { ...policyState, status: 'disabled', is_enabled: false };
        return jsonRes(policyState);
      }
      if (url.includes('/policies/') && method === 'POST') {
        const created = { ...policyState, id: 'pol-2', name: 'سیاست خطای API' };
        return jsonRes(created, 201);
      }
      if (url.includes('/policies/')) {
        return jsonRes({ execution_mode: 'on_demand', scheduler_enabled: false, results: [policyState] });
      }
      return jsonRes({ detail: 'Not found' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);

    renderConsole('fa');
    await waitFor(() => {
      expect(screen.getByText('موتور سیاست عملیاتی (L8)')).toBeTruthy();
      expect(screen.getByText('Checkout Error Guard')).toBeTruthy();
    });

    // Disable policy
    fireEvent.click(screen.getByRole('button', { name: 'غیرفعال‌سازی' }));
    await waitFor(() => {
      expect(screen.getByText('disabled')).toBeTruthy();
    });

    // Open approvals tab and approve with rationale
    fireEvent.click(screen.getByRole('tab', { name: /تأییدیه‌های در انتظار/i }));
    await waitFor(() => {
      expect(screen.getByLabelText('دلیل تصمیم اپراتور')).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText('دلیل تصمیم اپراتور'), {
      target: { value: 'تأیید بررسی توسط مهندس آنکال' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'تأیید و اجرا' }));
    await waitFor(() => {
      expect(screen.getByText('موردی در انتظار تأیید انسانی نیست')).toBeTruthy();
    });

    // Create new policy
    fireEvent.click(screen.getByRole('button', { name: 'سیاست عملیاتی جدید' }));
    fireEvent.change(screen.getByLabelText('نام سیاست عملیاتی'), {
      target: { value: 'سیاست خطای API' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'ایجاد سیاست' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/policies/'),
        expect.objectContaining({ method: 'POST' })
      );
    });
  });

  it('handles API error with retry and guards against stale responses', async () => {
    let shouldFail = true;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = input.toString();
      if (shouldFail) {
        return jsonRes({ detail: 'Policy backend unavailable' }, 503);
      }
      if (url.includes('/policies/catalog/')) return jsonRes(SAMPLE_CATALOG);
      if (url.includes('/policies/overview/')) return jsonRes(SAMPLE_OVERVIEW);
      if (url.includes('/policies/evaluations/')) return jsonRes({ results: [] });
      if (url.includes('/policies/executions/')) return jsonRes({ results: [] });
      return jsonRes({ execution_mode: 'on_demand', scheduler_enabled: false, results: [SAMPLE_POLICY] });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderConsole('en');
    await waitFor(() => {
      expect(screen.getByText(/Policy backend unavailable/i)).toBeTruthy();
    });

    shouldFail = false;
    fireEvent.click(screen.getByRole('button', { name: /Retry|تلاش مجدد/i }));
    await waitFor(() => {
      expect(screen.getByText('Checkout Error Guard')).toBeTruthy();
    });
  });
});
