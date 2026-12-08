/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Pencil, RefreshCw, Server } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import {
  activateOrgMonitoringModule,
  archiveEnvironment,
  archiveService,
  assignServiceMonitoringModule,
  CanonicalModuleStatusDto,
  createEnvironment,
  createService,
  deactivateServiceMonitoringModule,
  getServiceMonitoringCapabilities,
  listOrgMonitoringModules,
  OperationsApiError,
  ServiceMonitoringCapabilitiesDto,
  updateService,
} from '../../services/operationsApiService';
import {
  ApiEnvironmentSummary,
  ApiServiceSummary,
  listOrganizationServices,
  listServiceEnvironments,
} from '../../services/otelApiService';
import { EmptyState } from '../ui/EmptyState';
import { LiveBackendErrorGate } from '../common/LiveBackendControls';

interface LiveOrgServicesPanelProps {
  orgSlug: string;
  onSwitchToDemo?: () => void;
}

export const LiveOrgServicesPanel: React.FC<LiveOrgServicesPanelProps> = ({
  orgSlug,
  onSwitchToDemo,
}) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [orgModules, setOrgModules] = useState<CanonicalModuleStatusDto[]>([]);
  const [envsByService, setEnvsByService] = useState<Record<string, ApiEnvironmentSummary[]>>({});
  const [capsByService, setCapsByService] = useState<Record<string, ServiceMonitoringCapabilitiesDto>>({});
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [newName, setNewName] = useState('');
  const [newEnvNameBySvc, setNewEnvNameBySvc] = useState<Record<string, string>>({});
  const [editingServiceId, setEditingServiceId] = useState<string | null>(null);
  const [editSvcName, setEditSvcName] = useState('');
  const [editSvcType, setEditSvcType] = useState('application');
  const [editSvcCriticality, setEditSvcCriticality] = useState('tier_2_core');

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [svcList, modStatuses] = await Promise.all([
        listOrganizationServices(orgSlug, clientOptions),
        listOrgMonitoringModules(orgSlug, clientOptions).catch(() => []),
      ]);
      setServices(svcList);
      setOrgModules(modStatuses);

      const envPairs = await Promise.all(
        svcList.map(async (s) => {
          const [envs, caps] = await Promise.all([
            listServiceEnvironments(orgSlug, s.id, clientOptions).catch(() => []),
            getServiceMonitoringCapabilities(orgSlug, s.id, clientOptions).catch(() => null),
          ]);
          return { id: s.id, envs, caps };
        })
      );

      const nextEnvs: Record<string, ApiEnvironmentSummary[]> = {};
      const nextCaps: Record<string, ServiceMonitoringCapabilitiesDto> = {};
      envPairs.forEach((p) => {
        nextEnvs[p.id] = p.envs;
        if (p.caps) nextCaps[p.id] = p.caps;
      });
      setEnvsByService(nextEnvs);
      setCapsByService(nextCaps);
    } catch (err) {
      setServices([]);
      if (err instanceof OperationsApiError || (err instanceof Error && 'status' in err)) {
        const status = (err as { status?: number }).status ?? null;
        setErrorStatus(status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  const handleAddService = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setBusyKey('create-service');
    try {
      const created = await createService(orgSlug, { name: newName.trim() }, clientOptions);
      setServices((prev) => [created, ...prev]);
      setNewName('');
      pushToast(t('سرویس جدید در بکند ثبت شد.', 'Service registered in backend.'), 'success');
      void fetchAll();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleToggleModule = async (serviceId: string, moduleCode: string, active: boolean) => {
    setBusyKey(`${serviceId}:${moduleCode}`);
    try {
      if (!active) {
        const orgMod = orgModules.find((m) => m.module_code === moduleCode);
        if (orgMod && !orgMod.is_active) {
          await activateOrgMonitoringModule(orgSlug, moduleCode, clientOptions);
        }
        await assignServiceMonitoringModule(orgSlug, serviceId, moduleCode, clientOptions);
      } else {
        await deactivateServiceMonitoringModule(orgSlug, serviceId, moduleCode, clientOptions);
      }
      const updatedCaps = await getServiceMonitoringCapabilities(orgSlug, serviceId, clientOptions);
      setCapsByService((prev) => ({ ...prev, [serviceId]: updatedCaps }));
      pushToast(
        active
          ? t('ماژول از سرویس غیرفعال شد.', 'Module deactivated on service.')
          : t('ماژول به سرویس متصل شد.', 'Module assigned to service.'),
        'success'
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleAddEnv = async (serviceId: string) => {
    const envName = (newEnvNameBySvc[serviceId] || '').trim();
    if (!envName) return;
    setBusyKey(`env:${serviceId}`);
    try {
      const created = await createEnvironment(orgSlug, serviceId, { name: envName }, clientOptions);
      setEnvsByService((prev) => ({
        ...prev,
        [serviceId]: [...(prev[serviceId] || []), created],
      }));
      setNewEnvNameBySvc((prev) => ({ ...prev, [serviceId]: '' }));
      pushToast(t('محیط جدید اضافه شد.', 'Environment added.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleArchiveService = async (serviceId: string) => {
    setBusyKey(`arch:${serviceId}`);
    try {
      const updated = await archiveService(orgSlug, serviceId, clientOptions);
      setServices((prev) => prev.map((s) => (s.id === serviceId ? updated : s)));
      if (editingServiceId === serviceId) setEditingServiceId(null);
      pushToast(t('سرویس بایگانی شد.', 'Service archived.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const openEditService = (svc: ApiServiceSummary) => {
    setEditingServiceId(svc.id);
    setEditSvcName(svc.name);
    setEditSvcType(svc.service_type || 'application');
    setEditSvcCriticality(svc.criticality || 'tier_2_core');
  };

  const handleSaveServiceEdit = async (e: React.FormEvent, serviceId: string) => {
    e.preventDefault();
    if (!editSvcName.trim()) return;
    setBusyKey(`edit:${serviceId}`);
    try {
      const updated = await updateService(
        orgSlug,
        serviceId,
        {
          name: editSvcName.trim(),
          service_type: editSvcType,
          criticality: editSvcCriticality,
        },
        clientOptions
      );
      setServices((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      setEditingServiceId(null);
      pushToast(t('مشخصات سرویس بروزرسانی شد.', 'Service updated.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleArchiveEnvironment = async (serviceId: string, environmentId: string) => {
    setBusyKey(`arch-env:${environmentId}`);
    try {
      const updatedEnv = await archiveEnvironment(orgSlug, serviceId, environmentId, clientOptions);
      setEnvsByService((prev) => ({
        ...prev,
        [serviceId]: (prev[serviceId] || []).map((env) =>
          env.id === updatedEnv.id ? updatedEnv : env
        ),
      }));
      pushToast(t('محیط بایگانی شد.', 'Environment archived.'), 'info');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusyKey(null);
    }
  };

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchAll}
        onRetry={fetchAll}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <form onSubmit={handleAddService} className="flex flex-1 min-w-[260px] gap-2">
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder={t('نام سرویس جدید (مثال: Billing API)', 'New service name (e.g. Billing API)')}
            className="flex-1 max-w-sm px-3 py-2 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs"
          />
          <button
            type="submit"
            disabled={busyKey === 'create-service'}
            className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
          >
            {t('افزودن سرویس', 'Add Service')}
          </button>
        </form>

        <button
          type="button"
          onClick={() => void fetchAll()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </div>

      {loading ? (
        <div className="space-y-2.5">
          {[1, 2].map((i) => (
            <div
              key={i}
              className="h-28 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse"
            />
          ))}
        </div>
      ) : services.length === 0 ? (
        <EmptyState
          icon={Server}
          title={t('سرویسی در بکند ثبت نشده است', 'No Services Registered Yet')}
          description={t(
            'اولین سرویس سازمان را ثبت کنید تا محیط‌ها و ماژول‌های پایش به آن متصل شوند.',
            'Register a service above to configure its environments and canonical monitoring modules.'
          )}
        />
      ) : (
        <div className="space-y-3">
          {services.map((svc) => {
            const envs = envsByService[svc.id] || [];
            const caps = capsByService[svc.id];
            const effective = caps?.effective_modules || [];

            return (
              <div
                key={svc.id}
                className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3"
              >
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div>
                    <h3 className="text-sm font-extrabold">
                      {svc.name}{' '}
                      <span className="font-mono text-xs text-[var(--text-muted)]">({svc.slug})</span>
                    </h3>
                    <p className="text-xs text-[var(--text-secondary)]">
                      {svc.service_type} · {svc.criticality} · {svc.lifecycle_status}
                    </p>
                  </div>
                  {svc.lifecycle_status !== 'archived' && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={busyKey === `edit:${svc.id}`}
                        onClick={() =>
                          editingServiceId === svc.id
                            ? setEditingServiceId(null)
                            : openEditService(svc)
                        }
                        className="inline-flex items-center gap-1 px-3 py-1 rounded-lg border border-[var(--border-subtle)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                      >
                        <Pencil className="w-3 h-3" />
                        <span>{t('ویرایش', 'Edit')}</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `arch:${svc.id}`}
                        onClick={() => void handleArchiveService(svc.id)}
                        className="px-3 py-1 rounded-lg border border-[var(--border-subtle)] text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer disabled:opacity-50"
                      >
                        {t('بایگانی', 'Archive')}
                      </button>
                    </div>
                  )}
                </div>

                {editingServiceId === svc.id && (
                  <form
                    onSubmit={(e) => void handleSaveServiceEdit(e, svc.id)}
                    className="p-3 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] grid grid-cols-1 md:grid-cols-4 gap-2 items-end text-xs"
                  >
                    <label className="block space-y-1">
                      <span className="font-semibold">{t('نام سرویس', 'Service Name')}</span>
                      <input
                        aria-label={t(`نام سرویس ${svc.slug}`, `Edit service name ${svc.slug}`)}
                        value={editSvcName}
                        onChange={(e) => setEditSvcName(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                      />
                    </label>
                    <label className="block space-y-1">
                      <span className="font-semibold">{t('نوع سرویس', 'Service Type')}</span>
                      <select
                        aria-label={t(`نوع سرویس ${svc.slug}`, `Edit service type ${svc.slug}`)}
                        value={editSvcType}
                        onChange={(e) => setEditSvcType(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                      >
                        <option value="application">application</option>
                        <option value="api">api</option>
                        <option value="database">database</option>
                        <option value="infrastructure">infrastructure</option>
                        <option value="network">network</option>
                        <option value="security">security</option>
                        <option value="storage">storage</option>
                        <option value="platform_component">platform_component</option>
                        <option value="other">other</option>
                      </select>
                    </label>
                    <label className="block space-y-1">
                      <span className="font-semibold">{t('اهمیت', 'Criticality')}</span>
                      <select
                        aria-label={t(`اهمیت سرویس ${svc.slug}`, `Edit service criticality ${svc.slug}`)}
                        value={editSvcCriticality}
                        onChange={(e) => setEditSvcCriticality(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]"
                      >
                        <option value="tier_1_critical">tier_1_critical</option>
                        <option value="tier_2_core">tier_2_core</option>
                        <option value="tier_3_supporting">tier_3_supporting</option>
                      </select>
                    </label>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="submit"
                        disabled={busyKey === `edit:${svc.id}`}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50"
                      >
                        {t('ذخیره', 'Save Service')}
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingServiceId(null)}
                        className="px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] cursor-pointer"
                      >
                        {t('لغو', 'Cancel')}
                      </button>
                    </div>
                  </form>
                )}

                <div className="space-y-1.5">
                  <span className="text-[11px] font-bold text-[var(--text-muted)] block">
                    {t('ماژول‌های پایش متصل', 'Assigned Monitoring Modules')}
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {CANONICAL_MODULES.map((m) => {
                      const entry = caps?.modules.find((cm) => cm.module_code === m.id);
                      const active = entry ? entry.service_mapping_active : effective.includes(m.id);
                      return (
                        <button
                          key={m.id}
                          type="button"
                          disabled={busyKey === `${svc.id}:${m.id}`}
                          onClick={() => void handleToggleModule(svc.id, m.id, active)}
                          className={`px-2.5 py-1 rounded-lg border text-[11px] font-bold whitespace-nowrap cursor-pointer ${
                            active
                              ? 'bg-emerald-600 text-white border-emerald-600'
                              : 'bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--text-muted)]'
                          }`}
                        >
                          {m.shortTitle[lang]}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="pt-2 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                    <span className="font-bold">{t('محیط‌ها:', 'Environments:')}</span>
                    {envs.length === 0 ? (
                      <span>{t('هیچ محیطی ثبت نشده', 'None')}</span>
                    ) : (
                      envs.map((env) => (
                        <span
                          key={env.id}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                        >
                          <span>
                            {env.slug}
                            {env.lifecycle_status === 'archived' ? ' (archived)' : ''}
                          </span>
                          {env.lifecycle_status !== 'archived' && svc.lifecycle_status !== 'archived' && (
                            <button
                              type="button"
                              aria-label={t(`بایگانی محیط ${env.slug}`, `Archive environment ${env.slug}`)}
                              disabled={busyKey === `arch-env:${env.id}`}
                              onClick={() => void handleArchiveEnvironment(svc.id, env.id)}
                              className="text-rose-500 hover:text-rose-400 font-bold cursor-pointer disabled:opacity-50"
                            >
                              ×
                            </button>
                          )}
                        </span>
                      ))
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <input
                      value={newEnvNameBySvc[svc.id] || ''}
                      onChange={(e) =>
                        setNewEnvNameBySvc((prev) => ({ ...prev, [svc.id]: e.target.value }))
                      }
                      placeholder={t('محیط جدید (production)', 'New env (production)')}
                      className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] font-mono"
                    />
                    <button
                      type="button"
                      disabled={busyKey === `env:${svc.id}`}
                      onClick={() => void handleAddEnv(svc.id)}
                      className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold whitespace-nowrap cursor-pointer"
                    >
                      {t('+ محیط', '+ Env')}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
