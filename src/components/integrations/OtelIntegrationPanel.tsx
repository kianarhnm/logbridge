/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  ArchiveRestore,
  CheckCircle2,
  Copy,
  KeyRound,
  Pencil,
  Plus,
  RefreshCw,
  RotateCw,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { EmptyState } from '../ui/EmptyState';
import { StatusBadge, toneFromSeverity } from '../ui/StatusBadge';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  IntegrationCheckRunDto,
  IntegrationCredentialDto,
  IntegrationCredentialSecretEnvelopeDto,
  IntegrationHealthState,
  OtelClientOptions,
  ServiceIntegrationDto,
  createIntegrationCredential,
  createOpenTelemetryIntegration,
  deleteServiceIntegration,
  listIntegrationCredentials,
  listOrganizationServices,
  listServiceEnvironments,
  listServiceIntegrations,
  restoreServiceIntegration,
  revokeIntegrationCredential,
  rotateIntegrationCredential,
  runIntegrationCheck,
  updateServiceIntegration,
} from '../../services/otelApiService';

interface OtelIntegrationPanelProps {
  orgSlug: string;
  canManage: boolean;
  canCreate?: boolean;
  canUpdate?: boolean;
  canManageSecrets?: boolean;
  canDelete?: boolean;
  clientOptions: OtelClientOptions;
  onBearerTokenChange: (token: string) => void;
  onServicesLoaded?: (services: ApiServiceSummary[]) => void;
}

function statusBadgeTone(statusValue: string) {
  if (statusValue === 'active' || statusValue === 'success') return 'success' as const;
  if (statusValue === 'error' || statusValue === 'failure') return 'critical' as const;
  return toneFromSeverity(statusValue);
}

function deriveHealthState(it: ServiceIntegrationDto): IntegrationHealthState {
  if (it.health_state) return it.health_state;
  if (it.status === 'archived') return 'archived';
  if (it.status === 'disabled') return 'disabled';
  if (it.status === 'error') return 'failing';
  if (
    it.last_failure_at &&
    (!it.last_success_at || it.last_failure_at >= it.last_success_at)
  ) {
    return 'failing';
  }
  if (it.last_success_at) return 'healthy';
  return 'configured_no_telemetry';
}

function healthStateBadgeMeta(state: IntegrationHealthState) {
  if (state === 'healthy') {
    return { label: 'HEALTHY', tone: 'success' as const };
  }
  if (state === 'configured_no_telemetry') {
    return { label: 'NO TELEMETRY', tone: 'warning' as const };
  }
  if (state === 'failing') {
    return { label: 'FAILING', tone: 'critical' as const };
  }
  if (state === 'archived') {
    return { label: 'ARCHIVED', tone: 'neutral' as const };
  }
  return { label: 'DISABLED', tone: 'neutral' as const };
}

function normalizeHealthChecks(
  checks: IntegrationCheckRunDto['details']['checks']
): Array<{ name: string; ok: boolean }> {
  if (!checks) return [];
  if (Array.isArray(checks)) {
    return checks.map((item) => ({
      name: String(item.name || ''),
      ok: Boolean(item.ok),
    }));
  }
  if (typeof checks === 'object') {
    return Object.entries(checks).map(([name, ok]) => ({
      name,
      ok: Boolean(ok),
    }));
  }
  return [];
}

export const OtelIntegrationPanel: React.FC<OtelIntegrationPanelProps> = ({
  orgSlug,
  canManage,
  canCreate,
  canUpdate,
  canManageSecrets,
  canDelete,
  clientOptions,
  onBearerTokenChange,
  onServicesLoaded,
}) => {
  const { t, pushToast } = useUiPreferences();
  const effectiveCanCreate = canCreate ?? canManage;
  const effectiveCanUpdate = canUpdate ?? canManage;
  const effectiveCanManageSecrets = canManageSecrets ?? canManage;
  const effectiveCanDelete = canDelete ?? canManage;

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [environments, setEnvironments] = useState<ApiEnvironmentSummary[]>([]);
  const [integrations, setIntegrations] = useState<ServiceIntegrationDto[]>([]);
  const [selectedIntegrationId, setSelectedIntegrationId] = useState<string>('');
  const [credentials, setCredentials] = useState<IntegrationCredentialDto[]>([]);
  const [latestCheck, setLatestCheck] = useState<IntegrationCheckRunDto | null>(null);
  const [oneTimeSecret, setOneTimeSecret] = useState<IntegrationCredentialSecretEnvelopeDto | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [credActionLoading, setCredActionLoading] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [includeArchived, setIncludeArchived] = useState<boolean>(false);
  const [showCreateForm, setShowCreateForm] = useState<boolean>(false);
  const [editingIntegrationId, setEditingIntegrationId] = useState<string | null>(null);
  const [editName, setEditName] = useState<string>('');
  const [editExpectedServiceName, setEditExpectedServiceName] = useState<string>('');
  const [editExpectedDeploymentEnv, setEditExpectedDeploymentEnv] = useState<string>('');
  const [editStrictResourceMatch, setEditStrictResourceMatch] = useState<boolean>(false);
  const [editEnableLogs, setEditEnableLogs] = useState<boolean>(true);
  const [editEnableMetrics, setEditEnableMetrics] = useState<boolean>(true);
  const [editEnableTraces, setEditEnableTraces] = useState<boolean>(true);
  const [showTokenBar, setShowTokenBar] = useState<boolean>(false);
  const [pendingDeleteIntegration, setPendingDeleteIntegration] =
    useState<ServiceIntegrationDto | null>(null);

  // Create OpenTelemetry Integration form state
  const [serviceId, setServiceId] = useState<string>('');
  const [environmentId, setEnvironmentId] = useState<string>('');
  const [integrationName, setIntegrationName] = useState<string>('OpenTelemetry OTLP/HTTP');
  const [expectedServiceName, setExpectedServiceName] = useState<string>('');
  const [expectedDeploymentEnv, setExpectedDeploymentEnv] = useState<string>('');
  const [strictResourceMatch, setStrictResourceMatch] = useState<boolean>(false);
  const [enableLogs, setEnableLogs] = useState<boolean>(true);
  const [enableMetrics, setEnableMetrics] = useState<boolean>(true);
  const [enableTraces, setEnableTraces] = useState<boolean>(true);
  const [createCredentialNow, setCreateCredentialNow] = useState<boolean>(true);
  const [initialCredentialName, setInitialCredentialName] = useState<string>('otel-collector-primary');
  const [newCredentialName, setNewCredentialName] = useState<string>('otel-collector-key');

  const loadEnvironmentsForService = useCallback(
    async (svcId: string) => {
      if (!svcId) {
        setEnvironments([]);
        setEnvironmentId('');
        return;
      }
      try {
        const envRows = await listServiceEnvironments(orgSlug, svcId, clientOptions);
        setEnvironments(envRows);
        if (envRows.length > 0) {
          setEnvironmentId((prev) =>
            envRows.some((e) => e.id === prev) ? prev : envRows[0].id
          );
        } else {
          setEnvironmentId('');
        }
      } catch (err) {
        setEnvironments([]);
        setEnvironmentId('');
        if (err instanceof Error) {
          setErrorMessage(err.message);
        }
      }
    },
    [orgSlug, clientOptions]
  );

  const loadCredentialsForIntegration = useCallback(
    async (intId: string) => {
      if (!intId) {
        setCredentials([]);
        return;
      }
      try {
        const rows = await listIntegrationCredentials(orgSlug, intId, true, clientOptions);
        setCredentials(rows);
      } catch (err) {
        setCredentials([]);
        if (err instanceof Error) {
          setErrorMessage(err.message);
        }
      }
    },
    [orgSlug, clientOptions]
  );

  const refreshIntegrations = useCallback(async () => {
    setLoading(true);
    setErrorMessage(null);
    try {
      const [intRows, svcRows] = await Promise.all([
        listServiceIntegrations(
          orgSlug,
          {
            definition_code: 'opentelemetry_otlp',
            include_archived: includeArchived || undefined,
          },
          clientOptions
        ),
        listOrganizationServices(orgSlug, clientOptions).catch(() => [] as ApiServiceSummary[]),
      ]);
      setIntegrations(intRows);
      setServices(svcRows);
      onServicesLoaded?.(svcRows);

      if (svcRows.length > 0) {
        const chosenSvc = svcRows.some((s) => s.id === serviceId) ? serviceId : svcRows[0].id;
        setServiceId(chosenSvc);
        await loadEnvironmentsForService(chosenSvc);
      }

      if (intRows.length > 0) {
        const activeId = intRows.some((i) => i.id === selectedIntegrationId)
          ? selectedIntegrationId
          : intRows[0].id;
        setSelectedIntegrationId(activeId);
        await loadCredentialsForIntegration(activeId);
      } else {
        setSelectedIntegrationId('');
        setCredentials([]);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [
    orgSlug,
    clientOptions,
    includeArchived,
    serviceId,
    selectedIntegrationId,
    loadEnvironmentsForService,
    loadCredentialsForIntegration,
    onServicesLoaded,
  ]);

  useEffect(() => {
    void refreshIntegrations();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgSlug, clientOptions.bearerToken, includeArchived]);

  const selectedIntegration =
    integrations.find((item) => item.id === selectedIntegrationId) || null;

  const handleSelectIntegration = async (intId: string) => {
    setSelectedIntegrationId(intId);
    setEditingIntegrationId(null);
    setLatestCheck(null);
    await loadCredentialsForIntegration(intId);
  };

  const handleServiceChange = async (nextServiceId: string) => {
    setServiceId(nextServiceId);
    await loadEnvironmentsForService(nextServiceId);
  };

  const handleCreateIntegration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!serviceId.trim() || !environmentId.trim()) {
      setErrorMessage(
        t('انتخاب سرویس و محیط الزامی است.', 'Service and Environment IDs are required.')
      );
      return;
    }
    setSubmitting(true);
    setErrorMessage(null);
    try {
      const result = await createOpenTelemetryIntegration(
        orgSlug,
        {
          service_id: serviceId.trim(),
          environment_id: environmentId.trim(),
          name: integrationName.trim() || 'OpenTelemetry OTLP/HTTP',
          config: {
            expected_service_name: expectedServiceName.trim() || undefined,
            expected_deployment_environment: expectedDeploymentEnv.trim() || undefined,
            strict_resource_match: strictResourceMatch,
            enable_logs: enableLogs,
            enable_metrics: enableMetrics,
            enable_traces: enableTraces,
          },
          create_credential: createCredentialNow,
          credential_name: createCredentialNow
            ? initialCredentialName.trim() || 'otel-collector-primary'
            : undefined,
        },
        clientOptions
      );

      if (result.secret && result.bearer_token) {
        setOneTimeSecret(result);
      }
      if (result.integration?.id) {
        setSelectedIntegrationId(result.integration.id);
      }
      setShowCreateForm(false);
      pushToast(
        t('اتصال OpenTelemetry با موفقیت ثبت شد.', 'OpenTelemetry integration registered.'),
        'success'
      );
      await refreshIntegrations();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleIntegration = async (integration: ServiceIntegrationDto) => {
    const nextStatus = integration.status === 'active' ? 'disabled' : 'active';
    setErrorMessage(null);
    try {
      const updated = await updateServiceIntegration(
        orgSlug,
        integration.id,
        { status: nextStatus },
        clientOptions
      );
      setIntegrations((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
      pushToast(
        t('وضعیت اتصال OpenTelemetry به‌روزرسانی شد.', 'OpenTelemetry integration status updated.'),
        'info'
      );
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    }
  };

  const handleOpenEditForm = (integration: ServiceIntegrationDto) => {
    setEditingIntegrationId(integration.id);
    setEditName(integration.name);
    setEditExpectedServiceName(integration.config?.expected_service_name || '');
    setEditExpectedDeploymentEnv(integration.config?.expected_deployment_environment || '');
    setEditStrictResourceMatch(Boolean(integration.config?.strict_resource_match));
    setEditEnableLogs(integration.config?.enable_logs !== false);
    setEditEnableMetrics(integration.config?.enable_metrics !== false);
    setEditEnableTraces(integration.config?.enable_traces !== false);
    setErrorMessage(null);
  };

  const handleSaveIntegrationEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedIntegration || editingIntegrationId !== selectedIntegration.id) return;
    setSubmitting(true);
    setErrorMessage(null);
    try {
      const updated = await updateServiceIntegration(
        orgSlug,
        selectedIntegration.id,
        {
          name: editName.trim() || selectedIntegration.name,
          config: {
            expected_service_name: editExpectedServiceName.trim() || undefined,
            expected_deployment_environment: editExpectedDeploymentEnv.trim() || undefined,
            strict_resource_match: editStrictResourceMatch,
            enable_logs: editEnableLogs,
            enable_metrics: editEnableMetrics,
            enable_traces: editEnableTraces,
          },
        },
        clientOptions
      );
      setIntegrations((prev) => prev.map((it) => (it.id === updated.id ? updated : it)));
      setEditingIntegrationId(null);
      pushToast(
        t('پیکربندی اتصال OpenTelemetry ذخیره شد.', 'OpenTelemetry integration configuration updated.'),
        'success'
      );
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRestoreIntegration = async (integration: ServiceIntegrationDto) => {
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      await restoreServiceIntegration(orgSlug, integration.id, 'disabled', clientOptions);
      setOneTimeSecret(null);
      setLatestCheck(null);
      pushToast(
        t(
          'اتصال بازیابی شد (در وضعیت غیرفعال). برای ارسال تله‌متری یک کلید OTLP جدید صادر کرده و اتصال را فعال کنید.',
          'Integration restored in disabled state. Issue a new OTLP credential and enable it before resuming ingestion.'
        ),
        'info'
      );
      await refreshIntegrations();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleDeleteIntegration = async (integration: ServiceIntegrationDto) => {
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      await deleteServiceIntegration(orgSlug, integration.id, clientOptions);
      setLatestCheck(null);
      setOneTimeSecret(null);
      setEditingIntegrationId(null);
      pushToast(
        t(
          'اتصال OpenTelemetry بایگانی و تمام کلیدهای فعال آن باطل شدند.',
          'Integration archived and all active credentials revoked.'
        ),
        'info'
      );
      await refreshIntegrations();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleIssueCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedIntegration) return;
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      const envelope = await createIntegrationCredential(
        orgSlug,
        selectedIntegration.id,
        { name: newCredentialName.trim() || 'otel-collector-key' },
        clientOptions
      );
      setOneTimeSecret(envelope);
      pushToast(
        t('کلید OTLP جدید صادر شد.', 'New OTLP credential issued.'),
        'success'
      );
      await loadCredentialsForIntegration(selectedIntegration.id);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleRotateCredential = async (credId: string) => {
    if (!selectedIntegration) return;
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      const envelope = await rotateIntegrationCredential(
        orgSlug,
        selectedIntegration.id,
        credId,
        null,
        clientOptions
      );
      setOneTimeSecret(envelope);
      pushToast(
        t('چرخش کلید OTLP انجام شد و کلید قبلی باطل گردید.', 'OTLP credential rotated cleanly.'),
        'success'
      );
      await loadCredentialsForIntegration(selectedIntegration.id);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleRevokeCredential = async (credId: string) => {
    if (!selectedIntegration) return;
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      await revokeIntegrationCredential(
        orgSlug,
        selectedIntegration.id,
        credId,
        clientOptions
      );
      pushToast(
        t('کلید OTLP بلافاصله باطل شد.', 'OTLP credential revoked immediately.'),
        'info'
      );
      await loadCredentialsForIntegration(selectedIntegration.id);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleRunHealthCheck = async () => {
    if (!selectedIntegration) return;
    setCredActionLoading(true);
    setErrorMessage(null);
    try {
      const run = await runIntegrationCheck(orgSlug, selectedIntegration.id, clientOptions);
      setLatestCheck(run);
      pushToast(
        run.status === 'success'
          ? t('بررسی سلامت اتصال OpenTelemetry موفق بود.', 'OpenTelemetry readiness check passed.')
          : t('بررسی سلامت اتصال هشدار یا خطا دارد.', 'OpenTelemetry readiness check reported issues.'),
        run.status === 'success' ? 'success' : 'warning'
      );
      await refreshIntegrations();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setCredActionLoading(false);
    }
  };

  const handleCopyText = async (value: string, label: string) => {
    try {
      if (!navigator.clipboard?.writeText) {
        pushToast(t('امکان کپی خودکار وجود نداشت.', 'Clipboard copy unavailable.'), 'warning');
        return;
      }
      await navigator.clipboard.writeText(value);
      pushToast(t(`${label} کپی شد.`, `${label} copied.`), 'info');
    } catch {
      pushToast(t('امکان کپی خودکار وجود نداشت.', 'Clipboard copy unavailable.'), 'warning');
    }
  };

  const otelLogsUrl = selectedIntegration?.otlp_logs_path || '/api/v1/otlp/v1/logs';
  const otelMetricsUrl = selectedIntegration?.otlp_metrics_path || '/api/v1/otlp/v1/metrics';
  const otelTracesUrl = selectedIntegration?.otlp_traces_path || '/api/v1/otlp/v1/traces';

  const collectorYamlSnippet = `exporters:
  otlphttp/logbridge:
    logs_endpoint: https://YOUR_LOGBRIDGE_HOST${otelLogsUrl}
    metrics_endpoint: https://YOUR_LOGBRIDGE_HOST${otelMetricsUrl}
    traces_endpoint: https://YOUR_LOGBRIDGE_HOST${otelTracesUrl}
    headers:
      Authorization: "Bearer <OTLP_KEY_ID>.<OTLP_SECRET>"
service:
  pipelines:
    logs:
      exporters: [otlphttp/logbridge]
    metrics:
      exporters: [otlphttp/logbridge]
    traces:
      exporters: [otlphttp/logbridge]`;

  return (
    <section
      aria-label={t('اتصال OpenTelemetry (OTLP/HTTP)', 'OpenTelemetry (OTLP/HTTP) Integration')}
      className="space-y-5 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)]"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              OPENTELEMETRY · OTLP/HTTP · SOFTWARE
            </span>
            <StatusBadge
              label={t('زنده (فاز ۵.۷)', 'LIVE (PHASE 5.7)')}
              tone="info"
              dot
            />
          </div>
          <h2 className="text-base font-extrabold text-[var(--text-primary)]">
            {t('اتصال‌دهنده استاندارد OpenTelemetry (لاگ، متریک و Trace نرم‌افزاری)', 'OpenTelemetry Connector (Logs, Metrics & Distributed Traces)')}
          </h2>
          <p className="text-xs text-[var(--text-secondary)]">
            {t(
              'ثبت اتصال مجزا برای هر سرویس و محیط، صدور کلید Bearer یک‌بارنمایش و دریافت استاندارد OTLP/HTTP برای لاگ، متریک و اسپن‌های ردیابی.',
              'Bind OTLP/HTTP ingestion per Service and Environment for logs, metrics, and trace spans, manage one-time Bearer secrets, and inspect readiness diagnostics.'
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
            />
            <span>{t('نمایش بایگانی‌شده‌ها', 'Show Archived')}</span>
          </label>
          <button
            type="button"
            onClick={() => setShowTokenBar((v) => !v)}
            className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
          >
            {t('توکن نشست API', 'API Session JWT')}
          </button>
          <button
            type="button"
            onClick={() => void refreshIntegrations()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>{t('بروزرسانی', 'Refresh')}</span>
          </button>
          {effectiveCanCreate && (
            <button
              type="button"
              onClick={() => setShowCreateForm((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer hover:bg-emerald-500"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{t('اتصال OpenTelemetry جدید', 'Connect OpenTelemetry')}</span>
            </button>
          )}
        </div>
      </div>

      {showTokenBar && (
        <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
          <label className="block text-xs font-semibold text-[var(--text-secondary)]">
            {t(
              'توکن Bearer احراز هویت کاربر (فقط در حافظه موقت مرورگر نگهداری می‌شود و در localStorage ذخیره نمی‌شود):',
              'Optional API User Bearer JWT (kept in memory only; never persisted to localStorage):'
            )}
          </label>
          <div className="flex items-center gap-2">
            <input
              type="password"
              dir="ltr"
              value={clientOptions.bearerToken || ''}
              onChange={(e) => onBearerTokenChange(e.target.value)}
              placeholder="eyJhbGciOi..."
              className="flex-1 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono"
            />
            {clientOptions.bearerToken && (
              <button
                type="button"
                onClick={() => onBearerTokenChange('')}
                className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] text-xs font-semibold cursor-pointer"
              >
                {t('پاک کردن', 'Clear')}
              </button>
            )}
          </div>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2.5 p-3.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs"
        >
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <div className="flex-1">{errorMessage}</div>
        </div>
      )}

      {oneTimeSecret && oneTimeSecret.secret && (
        <div
          role="status"
          aria-label={t('کلید محرمانه یک‌بارنمایش', 'One-time OTLP Secret')}
          className="p-4 rounded-xl border border-amber-500/50 bg-amber-500/10 space-y-3"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="space-y-1">
              <div className="text-xs font-extrabold text-amber-800 dark:text-amber-300">
                {t(
                  'کلید OTLP فقط همین یک بار نمایش داده می‌شود — لطفاً اکنون ذخیره کنید',
                  'One-Time OTLP Secret — Save Now (Never Retrievable Again)'
                )}
              </div>
              <p className="text-[11px] text-[var(--text-secondary)]">
                {oneTimeSecret.warning}
              </p>
            </div>
            <button
              type="button"
              aria-label={t('بستن و پاک‌سازی کلید', 'Dismiss secret')}
              onClick={() => setOneTimeSecret(null)}
              className="p-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2" dir="ltr">
            <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[10px] text-[var(--text-muted)]">Secret</div>
                <code className="block truncate text-xs font-mono font-bold">
                  {oneTimeSecret.secret}
                </code>
              </div>
              <button
                type="button"
                onClick={() => void handleCopyText(oneTimeSecret.secret || '', 'Secret')}
                className="px-2 py-1 rounded border border-[var(--border-subtle)] text-[11px] cursor-pointer"
              >
                <Copy className="w-3 h-3" />
              </button>
            </div>
            {oneTimeSecret.bearer_token && (
              <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-[10px] text-[var(--text-muted)]">Authorization: Bearer</div>
                  <code className="block truncate text-xs font-mono font-bold">
                    {oneTimeSecret.bearer_token}
                  </code>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    void handleCopyText(oneTimeSecret.bearer_token || '', 'Bearer Token')
                  }
                  className="px-2 py-1 rounded border border-[var(--border-subtle)] text-[11px] cursor-pointer"
                >
                  <Copy className="w-3 h-3" />
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {showCreateForm && (
        <form
          onSubmit={handleCreateIntegration}
          className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-4"
        >
          <h3 className="text-sm font-bold">
            {t('ثبت اتصال OpenTelemetry برای سرویس و محیط', 'Register OpenTelemetry Integration')}
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('سرویس (Service)', 'Service')}
              </label>
              {services.length > 0 ? (
                <select
                  aria-label={t('انتخاب سرویس', 'Select Service')}
                  value={serviceId}
                  onChange={(e) => void handleServiceChange(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
                >
                  {services.map((svc) => (
                    <option key={svc.id} value={svc.id}>
                      {svc.name} ({svc.slug})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  dir="ltr"
                  aria-label={t('شناسه سرویس UUID', 'Service UUID')}
                  value={serviceId}
                  onChange={(e) => setServiceId(e.target.value)}
                  placeholder="Service UUID"
                  className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono"
                />
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('محیط (Environment)', 'Environment')}
              </label>
              {environments.length > 0 ? (
                <select
                  aria-label={t('انتخاب محیط', 'Select Environment')}
                  value={environmentId}
                  onChange={(e) => setEnvironmentId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
                >
                  {environments.map((env) => (
                    <option key={env.id} value={env.id}>
                      {env.name} ({env.slug})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  dir="ltr"
                  aria-label={t('شناسه محیط UUID', 'Environment UUID')}
                  value={environmentId}
                  onChange={(e) => setEnvironmentId(e.target.value)}
                  placeholder="Environment UUID"
                  className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono"
                />
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('نام اتصال', 'Integration Name')}
              </label>
              <input
                type="text"
                value={integrationName}
                onChange={(e) => setIntegrationName(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('نام مورد انتظار service.name (اختیاری)', 'Expected resource service.name (optional)')}
              </label>
              <input
                type="text"
                dir="ltr"
                value={expectedServiceName}
                onChange={(e) => setExpectedServiceName(e.target.value)}
                placeholder="checkout-api"
                className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('محیط مورد انتظار deployment.environment (اختیاری)', 'Expected deployment.environment (optional)')}
              </label>
              <input
                type="text"
                dir="ltr"
                value={expectedDeploymentEnv}
                onChange={(e) => setExpectedDeploymentEnv(e.target.value)}
                placeholder="staging"
                className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold mb-1">
                {t('نام کلید اولیه (در صورت صدور خودکار)', 'Initial Credential Name')}
              </label>
              <input
                type="text"
                dir="ltr"
                value={initialCredentialName}
                onChange={(e) => setInitialCredentialName(e.target.value)}
                disabled={!createCredentialNow}
                className="w-full px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono disabled:opacity-50"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={enableLogs}
                onChange={(e) => setEnableLogs(e.target.checked)}
              />
              <span>{t('دریافت لاگ (Logs)', 'Enable Logs')}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={enableMetrics}
                onChange={(e) => setEnableMetrics(e.target.checked)}
              />
              <span>{t('دریافت متریک (Metrics)', 'Enable Metrics')}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={enableTraces}
                onChange={(e) => setEnableTraces(e.target.checked)}
              />
              <span>{t('دریافت ردیابی (Traces)', 'Enable Traces')}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={strictResourceMatch}
                onChange={(e) => setStrictResourceMatch(e.target.checked)}
              />
              <span>{t('تطبیق سخت‌گیرانه Resource Attributes', 'Strict Resource Match')}</span>
            </label>
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={createCredentialNow}
                onChange={(e) => setCreateCredentialNow(e.target.checked)}
              />
              <span>{t('صدور کلید OTLP هم‌زمان', 'Issue OTLP Credential Now')}</span>
            </label>
          </div>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreateForm(false)}
              className="px-3.5 py-1.5 rounded-xl border border-[var(--border-subtle)] text-xs font-semibold cursor-pointer"
            >
              {t('انصراف', 'Cancel')}
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer disabled:opacity-60"
            >
              {submitting
                ? t('در حال ثبت...', 'Registering...')
                : t('ذخیره اتصال OpenTelemetry', 'Save OpenTelemetry Integration')}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="p-6 text-center text-xs text-[var(--text-secondary)]">
          {t('در حال دریافت اتصال‌های OpenTelemetry...', 'Loading OpenTelemetry integrations...')}
        </div>
      ) : integrations.length === 0 ? (
        <EmptyState
          title={t('هیچ اتصال OpenTelemetry فعال نشده است', 'No OpenTelemetry Integrations Configured')}
          description={t(
            'برای ارسال لاگ‌ها و متریک‌های نرم‌افزاری، یک اتصال OTLP/HTTP روی سرویس و محیط دارای ماژول SOFTWARE ایجاد کنید.',
            'Create an OTLP/HTTP integration for a Service and Environment with the SOFTWARE monitoring module enabled.'
          )}
          icon={Activity}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Left column: Integration selector cards */}
          <div className="lg:col-span-5 space-y-2.5">
            {integrations.map((it) => {
              const selected = it.id === selectedIntegration?.id;
              const health = deriveHealthState(it);
              const healthMeta = healthStateBadgeMeta(health);
              return (
                <div
                  key={it.id}
                  onClick={() => void handleSelectIntegration(it.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      void handleSelectIntegration(it.id);
                    }
                  }}
                  className={`p-4 rounded-xl border cursor-pointer transition space-y-2 ${
                    selected
                      ? 'border-emerald-500 bg-emerald-500/5'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400">
                      {it.service_slug} / {it.environment_slug}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <StatusBadge
                        label={healthMeta.label}
                        tone={healthMeta.tone}
                        dot
                      />
                    </div>
                  </div>
                  <div className="text-sm font-bold text-[var(--text-primary)]">{it.name}</div>
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-secondary)]">
                    <span>Logs: {it.config.enable_logs !== false ? 'ON' : 'OFF'}</span>
                    <span>Metrics: {it.config.enable_metrics !== false ? 'ON' : 'OFF'}</span>
                    <span>Traces: {it.config.enable_traces !== false ? 'ON' : 'OFF'}</span>
                    <span className="font-mono">v{it.config_version}</span>
                  </div>
                  {it.last_error_summary && (
                    <div className="text-[11px] text-rose-600 dark:text-rose-400 truncate">
                      {it.last_error_summary}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Right column: Detail, OTLP Endpoints, Credentials & Health Check */}
          {selectedIntegration && (
            <div className="lg:col-span-7 space-y-4 p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-extrabold">{selectedIntegration.name}</h3>
                  <p className="text-[11px] font-mono text-[var(--text-muted)]" dir="ltr">
                    {selectedIntegration.definition_code} · {selectedIntegration.monitoring_module} ·{' '}
                    {selectedIntegration.service_slug}/{selectedIntegration.environment_slug}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={credActionLoading || selectedIntegration.status === 'archived'}
                    onClick={() => void handleRunHealthCheck()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                    <span>{t('بررسی سلامت اتصال', 'Run Check')}</span>
                  </button>
                  {effectiveCanUpdate && selectedIntegration.status !== 'archived' && (
                    <>
                      <button
                        type="button"
                        onClick={() =>
                          editingIntegrationId === selectedIntegration.id
                            ? setEditingIntegrationId(null)
                            : handleOpenEditForm(selectedIntegration)
                        }
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                        <span>{t('ویرایش', 'Edit')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleToggleIntegration(selectedIntegration)}
                        className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
                      >
                        {selectedIntegration.status === 'active'
                          ? t('غیرفعال‌سازی', 'Disable')
                          : t('فعال‌سازی', 'Enable')}
                      </button>
                    </>
                  )}
                  {effectiveCanUpdate && selectedIntegration.status === 'archived' && (
                    <button
                      type="button"
                      disabled={credActionLoading}
                      onClick={() => void handleRestoreIntegration(selectedIntegration)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer hover:bg-emerald-500 disabled:opacity-50"
                    >
                      <ArchiveRestore className="w-3.5 h-3.5" />
                      <span>{t('بازیابی اتصال', 'Restore')}</span>
                    </button>
                  )}
                  {effectiveCanDelete && selectedIntegration.status !== 'archived' && (
                    <button
                      type="button"
                      disabled={credActionLoading}
                      onClick={() => setPendingDeleteIntegration(selectedIntegration)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>{t('قطع و بایگانی', 'Disconnect')}</span>
                    </button>
                  )}
                </div>
              </div>

              {selectedIntegration.status === 'archived' && (
                <div className="p-3 rounded-xl border border-amber-500/40 bg-amber-500/10 text-xs text-amber-800 dark:text-amber-300">
                  {t(
                    'این اتصال بایگانی شده و تمام کلیدهای قبلی آن باطل مانده‌اند. پس از بازیابی باید کلید OTLP جدید صادر کنید.',
                    'This integration is archived and prior keys remain revoked. Restore the integration and issue a new OTLP key before resuming ingestion.'
                  )}
                </div>
              )}

              {editingIntegrationId === selectedIntegration.id && (
                <form
                  onSubmit={handleSaveIntegrationEdit}
                  className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
                >
                  <div className="text-xs font-extrabold">
                    {t('ویرایش پیکربندی اتصال OpenTelemetry', 'Edit OpenTelemetry Integration')}
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                    <div>
                      <label className="block text-[11px] font-semibold mb-1">
                        {t('نام اتصال', 'Edit Integration Name')}
                      </label>
                      <input
                        type="text"
                        aria-label={t('نام اتصال (ویرایش)', 'Edit integration name')}
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold mb-1">
                        {t('نام مورد انتظار service.name', 'Expected service.name')}
                      </label>
                      <input
                        type="text"
                        dir="ltr"
                        aria-label={t('نام مورد انتظار سرویس (ویرایش)', 'Edit expected service.name')}
                        value={editExpectedServiceName}
                        onChange={(e) => setEditExpectedServiceName(e.target.value)}
                        placeholder="checkout-api"
                        className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold mb-1">
                        {t('محیط مورد انتظار deployment.environment', 'Expected deployment.environment')}
                      </label>
                      <input
                        type="text"
                        dir="ltr"
                        aria-label={t('محیط مورد انتظار (ویرایش)', 'Edit expected deployment.environment')}
                        value={editExpectedDeploymentEnv}
                        onChange={(e) => setEditExpectedDeploymentEnv(e.target.value)}
                        placeholder="staging"
                        className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-mono"
                      />
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-4 text-xs">
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editEnableLogs}
                        onChange={(e) => setEditEnableLogs(e.target.checked)}
                      />
                      <span>{t('دریافت لاگ', 'Enable Logs')}</span>
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editEnableMetrics}
                        onChange={(e) => setEditEnableMetrics(e.target.checked)}
                      />
                      <span>{t('دریافت متریک', 'Enable Metrics')}</span>
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editEnableTraces}
                        onChange={(e) => setEditEnableTraces(e.target.checked)}
                      />
                      <span>{t('دریافت Traces', 'Enable Traces')}</span>
                    </label>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editStrictResourceMatch}
                        onChange={(e) => setEditStrictResourceMatch(e.target.checked)}
                      />
                      <span>{t('تطبیق سخت‌گیرانه', 'Strict Resource Match')}</span>
                    </label>
                  </div>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setEditingIntegrationId(null)}
                      className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] text-xs font-semibold cursor-pointer"
                    >
                      {t('انصراف', 'Cancel Edit')}
                    </button>
                    <button
                      type="submit"
                      disabled={submitting}
                      className="px-3 py-1 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
                    >
                      {t('ذخیره تغییرات', 'Save Changes')}
                    </button>
                  </div>
                </form>
              )}

              {/* OTLP Endpoints & Collector snippet */}
              <div className="space-y-2">
                <div className="text-xs font-bold">
                  {t('نشانی‌های OTLP/HTTP (Protobuf و JSON)', 'Canonical OTLP/HTTP Ingestion Endpoints')}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2" dir="ltr">
                  <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[10px] text-[var(--text-muted)]">OTLP Logs</div>
                      <code className="block truncate text-xs font-mono">{otelLogsUrl}</code>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleCopyText(otelLogsUrl, 'Logs URL')}
                      className="p-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                    >
                      <Copy className="w-3 h-3" />
                    </button>
                  </div>
                  <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[10px] text-[var(--text-muted)]">OTLP Metrics</div>
                      <code className="block truncate text-xs font-mono">{otelMetricsUrl}</code>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleCopyText(otelMetricsUrl, 'Metrics URL')}
                      className="p-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                    >
                      <Copy className="w-3 h-3" />
                    </button>
                  </div>
                  <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[10px] text-[var(--text-muted)]">OTLP Traces</div>
                      <code className="block truncate text-xs font-mono">{otelTracesUrl}</code>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleCopyText(otelTracesUrl, 'Traces URL')}
                      className="p-1 rounded border border-[var(--border-subtle)] cursor-pointer"
                    >
                      <Copy className="w-3 h-3" />
                    </button>
                  </div>
                </div>
                <pre
                  dir="ltr"
                  className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[11px] font-mono overflow-x-auto text-[var(--text-secondary)]"
                >
                  {collectorYamlSnippet}
                </pre>
              </div>

              {/* Connection Health & Latest Check */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] text-[var(--text-secondary)]">
                <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  <span className="block text-[10px] text-[var(--text-muted)]">
                    {t('آخرین دریافت موفق تله‌متری', 'Last Telemetry Success')}
                  </span>
                  <span className="font-mono font-semibold text-[var(--text-primary)]" dir="ltr">
                    {selectedIntegration.last_success_at
                      ? new Date(selectedIntegration.last_success_at).toLocaleString()
                      : t('هنوز تله‌متری دریافت نشده', 'None yet')}
                  </span>
                </div>
                <div className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
                  <span className="block text-[10px] text-[var(--text-muted)]">
                    {t('آخرین خطا', 'Last Failure')}
                  </span>
                  <span className="font-mono font-semibold text-[var(--text-primary)]" dir="ltr">
                    {selectedIntegration.last_failure_at
                      ? `${selectedIntegration.last_error_code || 'error'} @ ${new Date(selectedIntegration.last_failure_at).toLocaleString()}`
                      : t('بدون خطا', 'None')}
                  </span>
                </div>
              </div>

              {latestCheck && (
                <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold">
                      {t('نتیجه آخرین بررسی سلامت', 'Latest Readiness Check')}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {latestCheck.details?.health_state && (
                        <StatusBadge
                          label={healthStateBadgeMeta(latestCheck.details.health_state).label}
                          tone={healthStateBadgeMeta(latestCheck.details.health_state).tone}
                          dot
                        />
                      )}
                      <StatusBadge
                        label={latestCheck.status.toUpperCase()}
                        tone={statusBadgeTone(latestCheck.status)}
                        dot
                      />
                    </div>
                  </div>
                  <p className="text-xs text-[var(--text-secondary)]">
                    {latestCheck.diagnostic_summary}
                  </p>
                  {(() => {
                    const normalizedChecks = normalizeHealthChecks(latestCheck.details?.checks);
                    if (normalizedChecks.length === 0) return null;
                    return (
                      <div className="flex flex-wrap gap-2">
                        {normalizedChecks.map((chk) => (
                          <StatusBadge
                            key={chk.name}
                            label={`${chk.name}: ${chk.ok ? 'OK' : 'FAIL'}`}
                            tone={chk.ok ? 'success' : 'critical'}
                            mono
                          />
                        ))}
                      </div>
                    );
                  })()}
                </div>
              )}

              {/* Credential Management */}
              <div className="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex items-center gap-1.5 text-xs font-bold">
                    <KeyRound className="w-3.5 h-3.5 text-emerald-500" />
                    <span>{t('کلیدهای احراز هویت OTLP (Bearer)', 'OTLP Ingestion Credentials')}</span>
                  </div>
                  {effectiveCanManageSecrets && selectedIntegration.status !== 'archived' && (
                    <form onSubmit={handleIssueCredential} className="flex items-center gap-2">
                      <input
                        type="text"
                        dir="ltr"
                        value={newCredentialName}
                        onChange={(e) => setNewCredentialName(e.target.value)}
                        placeholder="key-name"
                        className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-mono w-36"
                      />
                      <button
                        type="submit"
                        disabled={credActionLoading}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                      >
                        <Plus className="w-3 h-3" />
                        <span>{t('صدور کلید', 'Issue Key')}</span>
                      </button>
                    </form>
                  )}
                </div>

                {credentials.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">
                    {t('هنوز کلیدی برای این اتصال صادر نشده است.', 'No credentials issued for this integration yet.')}
                  </p>
                ) : (
                  <div className="space-y-2">
                    {credentials.map((cred) => (
                      <div
                        key={cred.id}
                        className="p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 text-xs"
                      >
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-2">
                            <span className="font-bold">{cred.name}</span>
                            <code dir="ltr" className="text-[11px] font-mono text-[var(--text-muted)]">
                              {cred.key_id}
                            </code>
                            <StatusBadge
                              label={
                                cred.is_expired
                                  ? 'EXPIRED'
                                  : cred.status.toUpperCase()
                              }
                              tone={
                                cred.is_active && !cred.is_expired
                                  ? 'success'
                                  : cred.is_expired
                                    ? 'warning'
                                    : 'neutral'
                              }
                              dot
                            />
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)]">
                            {cred.last_used_at
                              ? `${t('آخرین استفاده:', 'Last used:')} ${new Date(cred.last_used_at).toLocaleString()}`
                              : t('هنوز استفاده نشده', 'Never used')}
                          </div>
                        </div>

                        {effectiveCanManageSecrets &&
                          cred.status === 'active' &&
                          selectedIntegration.status !== 'archived' && (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={credActionLoading}
                              onClick={() => void handleRotateCredential(cred.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-semibold cursor-pointer"
                            >
                              <RotateCw className="w-3 h-3" />
                              <span>{t('چرخش', 'Rotate')}</span>
                            </button>
                            <button
                              type="button"
                              disabled={credActionLoading}
                              onClick={() => void handleRevokeCredential(cred.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-500/40 text-rose-600 dark:text-rose-400 text-[11px] font-semibold cursor-pointer"
                            >
                              <Trash2 className="w-3 h-3" />
                              <span>{t('ابطال', 'Revoke')}</span>
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={!!pendingDeleteIntegration}
        onClose={() => setPendingDeleteIntegration(null)}
        onConfirm={() => {
          if (!pendingDeleteIntegration) return;
          void handleDeleteIntegration(pendingDeleteIntegration);
        }}
        tone="danger"
        title={t('قطع اتصال و بایگانی OpenTelemetry', 'Disconnect & Archive Integration')}
        description={t(
          `با قطع اتصال "${pendingDeleteIntegration?.name || ''}" تمام کلیدهای OTLP فعال آن بلافاصله باطل می‌شوند و تاریخچه تله‌متری حفظ می‌گردد.`,
          `Disconnect "${pendingDeleteIntegration?.name || ''}"? All active OTLP credentials will be revoked immediately while preserving historical telemetry.`
        )}
        confirmLabel={t('قطع و بایگانی اتصال', 'Disconnect & Archive')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </section>
  );
};
