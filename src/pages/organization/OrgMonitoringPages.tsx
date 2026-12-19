/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { CANONICAL_MODULES, getModuleMeta } from '../../demo/modulesMeta';
import { AlertStatus, MonitoringModuleId, TelemetryEvent } from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { FilterBar } from '../../components/ui/FilterBar';
import { EmptyState } from '../../components/ui/EmptyState';
import { Modal } from '../../components/ui/Modal';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { LiveOrgLogsPanel } from '../../components/operations/LiveOrgLogsPanel';
import { LiveOrgAlertsPanel } from '../../components/operations/LiveOrgAlertsPanel';
import {
  acknowledgeAlert,
  activateOrgMonitoringModule,
  deactivateOrgMonitoringModule,
  listAlertRules,
  listAlerts,
  listOrgMonitoringModules,
  OperationsApiError,
  resolveAlert,
  type AlertDto,
  type AlertRuleDto,
  type CanonicalModuleStatusDto,
} from '../../services/operationsApiService';
import {
  createIncident as createBackendIncident,
  getAuthorizationMe,
  listIncidents,
  type AuthorizationMeDto,
  type IncidentDto,
  type IncidentSeverity,
} from '../../services/incidentApiService';
import {
  listOrganizationServices,
  listTelemetryLogs,
  listTelemetryMetricSeries,
  type ApiServiceSummary,
  type LogEventDto,
  type MetricSeriesDto,
} from '../../services/otelApiService';
import { Lock, Pause, Play, PlusCircle, RefreshCw, ShieldAlert } from 'lucide-react';

const MonitoringSubNav: React.FC<{ orgSlug: string; active: 'hub' | 'logs' | 'alerts' }> = ({
  orgSlug,
  active,
}) => {
  const { t } = useUiPreferences();
  const base = `/org/${orgSlug}`;
  const tabs = [
    { id: 'hub', label: t('۶ ماژول پایش', '6 Monitoring Modules'), to: `${base}/monitoring` },
    { id: 'observability', label: t('مشاهده‌پذیری و Trace', 'Observability & Traces'), to: `${base}/observability` },
    { id: 'logs', label: t('لاگ‌ها و رویدادها', 'Logs & Events'), to: `${base}/logs` },
    { id: 'alerts', label: t('مرکز هشدارها', 'Alerts Center'), to: `${base}/alerts` },
  ] as const;

  return (
    <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
      {tabs.map((tab) => (
        <Link
          key={tab.id}
          to={tab.to}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap ${
            active === tab.id
              ? 'bg-emerald-600 text-white'
              : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {tab.label}
        </Link>
      ))}
    </div>
  );
};

export const OrgMonitoringHubPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { canEnterModule, apiBearerToken } = useAuthSession();
  const { organizations, services, metrics, alerts, incidents } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [liveModules, setLiveModules] = useState<CanonicalModuleStatusDto[]>([]);
  const [liveServices, setLiveServices] = useState<ApiServiceSummary[]>([]);
  const [liveAlerts, setLiveAlerts] = useState<AlertDto[]>([]);
  const [liveIncidents, setLiveIncidents] = useState<IncidentDto[]>([]);
  const [liveServiceFilter, setLiveServiceFilter] = useState<string>('all');
  const [liveLoading, setLiveLoading] = useState<boolean>(false);
  const [togglingModule, setTogglingModule] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchLiveHub = useCallback(async () => {
    setLiveLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [mods, svcs, alts, incs] = await Promise.all([
        listOrgMonitoringModules(effectiveOrgSlug, clientOptions),
        listOrganizationServices(effectiveOrgSlug, clientOptions).catch(() => []),
        listAlerts(effectiveOrgSlug, {}, clientOptions).catch(() => []),
        listIncidents(effectiveOrgSlug, { page_size: 100 }, clientOptions)
          .then((r) => r.results)
          .catch(() => []),
      ]);
      setLiveModules(mods);
      setLiveServices(svcs);
      setLiveAlerts(alts);
      setLiveIncidents(incs);
    } catch (err) {
      if (err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLiveLoading(false);
    }
  }, [effectiveOrgSlug, clientOptions]);

  useEffect(() => {
    if (dataSourceMode === 'api') {
      void fetchLiveHub();
    }
  }, [dataSourceMode, fetchLiveHub]);

  const handleToggleModuleActivation = async (
    e: React.MouseEvent,
    mod: CanonicalModuleStatusDto
  ) => {
    e.stopPropagation();
    setTogglingModule(mod.module_code);
    try {
      if (mod.is_active) {
        await deactivateOrgMonitoringModule(effectiveOrgSlug, mod.module_code, clientOptions);
        pushToast(t(`ماژول ${mod.display_name} غیرفعال شد.`, `${mod.display_name} deactivated.`), 'info');
      } else {
        await activateOrgMonitoringModule(effectiveOrgSlug, mod.module_code, clientOptions);
        pushToast(t(`ماژول ${mod.display_name} فعال شد.`, `${mod.display_name} activated.`), 'success');
      }
      await fetchLiveHub();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setTogglingModule(null);
    }
  };

  const orgServices = services.filter((s) => s.organizationId === org.id);
  const [selectedServiceId, setSelectedServiceId] = useState<string>('all');
  const [selectedEnv, setSelectedEnv] = useState<string>('production');

  const visibleModules =
    selectedServiceId === 'all'
      ? CANONICAL_MODULES
      : CANONICAL_MODULES.filter((m) =>
          orgServices.find((s) => s.id === selectedServiceId)?.enabledModules.includes(m.id)
        );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('پایش فنی سازمان', 'Organization Monitoring')}
        title={t('ماژول‌های پایش فنی سازمان', 'Organization Monitoring Modules')}
        subtitle={t(
          'تفکیک استاندارد رویدادها در ۶ ماژول اصلی؛ برای مشاهده سیگنال‌ها، لاگ‌ها و رخدادهای مرتبط، یک ماژول را باز کنید.',
          'Events, alerts, and policies grouped into 6 canonical modules. Select a module to inspect status, logs, policies, and related incidents.'
        )}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <MonitoringSubNav orgSlug={effectiveOrgSlug} active="hub" />
        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
      </div>

      {dataSourceMode === 'api' ? (
        errorMessage ? (
          <LiveBackendErrorGate
            errorStatus={errorStatus}
            errorMessage={errorMessage}
            onAuthenticated={fetchLiveHub}
            onRetry={fetchLiveHub}
            onSwitchToDemo={() => setDataSourceMode('demo')}
          />
        ) : (
          <div className="space-y-4">
            <FilterBar>
              <select
                value={liveServiceFilter}
                onChange={(e) => setLiveServiceFilter(e.target.value)}
                className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
              >
                <option value="all">{t('همه سرویس‌های بکند', 'All Backend Services')}</option>
                {liveServices.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void fetchLiveHub()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${liveLoading ? 'animate-spin' : ''}`} />
                <span>{t('بروزرسانی', 'Refresh')}</span>
              </button>
            </FilterBar>

            {liveLoading && liveModules.length === 0 ? (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <div key={n} className="h-44 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
                ))}
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {CANONICAL_MODULES.map((meta) => {
                  const statusRec = liveModules.find((m) => m.module_code === meta.id);
                  const isActive = statusRec?.is_active ?? false;
                  const openModAlerts = liveAlerts.filter(
                    (a) =>
                      a.monitoring_module === meta.id &&
                      (a.status === 'open' || a.status === 'reopened') &&
                      (liveServiceFilter === 'all' || a.service === liveServiceFilter)
                  );
                  const activeModIncidents = liveIncidents.filter(
                    (i) =>
                      i.monitoring_module === meta.id &&
                      i.status !== 'resolved' &&
                      i.status !== 'closed' &&
                      (liveServiceFilter === 'all' || i.service === liveServiceFilter)
                  );

                  return (
                    <div
                      key={meta.id}
                      onClick={() => navigate(`/org/${effectiveOrgSlug}/monitoring/${meta.id}`)}
                      className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition cursor-pointer flex flex-col justify-between gap-4 text-start"
                    >
                      <div className="space-y-2 w-full">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                            0{meta.order} · {meta.shortTitle[lang]}
                          </span>
                          <StatusBadge
                            label={
                              !isActive
                                ? t('غیرفعال', 'INACTIVE')
                                : activeModIncidents.length > 0
                                ? t('نیازمند توجه', 'Attention')
                                : t('فعال', 'ACTIVE')
                            }
                            tone={
                              !isActive
                                ? 'neutral'
                                : activeModIncidents.length > 0
                                ? 'warning'
                                : 'success'
                            }
                            dot={isActive}
                          />
                        </div>
                        <h3 className="text-sm font-extrabold">{statusRec?.display_name || meta.title[lang]}</h3>
                        <p className="text-xs text-[var(--text-secondary)]">
                          {statusRec?.description || meta.subtitle[lang]}
                        </p>
                      </div>

                      <div className="space-y-2.5 pt-3 border-t border-[var(--border-subtle)] w-full">
                        <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                          <span>{openModAlerts.length} {t('هشدار باز', 'open alerts')}</span>
                          <span>{activeModIncidents.length} {t('رخداد فعال', 'active incidents')}</span>
                        </div>
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
                            {statusRec?.active_service_count ?? 0} {t('سرویس متصل', 'services mapped')}
                          </span>
                          {statusRec && (
                            <button
                              type="button"
                              disabled={togglingModule === statusRec.module_code}
                              onClick={(e) => void handleToggleModuleActivation(e, statusRec)}
                              className={`px-2.5 py-1 rounded-lg text-[11px] font-bold cursor-pointer disabled:opacity-50 ${
                                isActive
                                  ? 'border border-[var(--border-subtle)] text-[var(--text-secondary)]'
                                  : 'bg-emerald-600 text-white'
                              }`}
                            >
                              {isActive ? t('غیرفعال کردن', 'Deactivate') : t('فعال‌سازی', 'Activate')}
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )
      ) : (
        <>
          <FilterBar>
            <select
              value={selectedServiceId}
              onChange={(e) => setSelectedServiceId(e.target.value)}
              className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="all">{t('همه سرویس‌های سازمان', 'All Organization Services')}</option>
              {orgServices.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>

            <select
              value={selectedEnv}
              onChange={(e) => setSelectedEnv(e.target.value)}
              className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
            >
              <option value="production">production</option>
              <option value="staging">staging</option>
              <option value="development">development</option>
              <option value="qa">qa</option>
            </select>
          </FilterBar>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {visibleModules.map((mod) => {
              const permitted = canEnterModule(org.id, mod.id);
              const modMetrics = metrics.filter((m) => m.moduleId === mod.id);
              const modAlerts = alerts.filter(
                (a) =>
                  a.organizationId === org.id &&
                  a.moduleId === mod.id &&
                  (selectedServiceId === 'all' || a.serviceId === selectedServiceId) &&
                  !a.acknowledged
              );
              const modIncidents = incidents.filter(
                (i) =>
                  i.organizationId === org.id &&
                  i.moduleId === mod.id &&
                  (selectedServiceId === 'all' || i.serviceId === selectedServiceId) &&
                  !['RESOLVED', 'CLOSED'].includes(i.status)
              );

              return (
                <button
                  key={mod.id}
                  type="button"
                  onClick={() => navigate(`/org/${org.slug}/monitoring/${mod.id}`)}
                  className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition cursor-pointer flex flex-col justify-between gap-4 text-start"
                >
                  <div className="space-y-2 w-full">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        0{mod.order} · {mod.shortTitle[lang]}
                      </span>
                      {permitted ? (
                        <StatusBadge
                          label={modIncidents.length > 0 ? t('نیازمند توجه', 'Attention') : t('پایدار', 'Nominal')}
                          tone={modIncidents.length > 0 ? 'warning' : 'success'}
                          dot
                        />
                      ) : (
                        <StatusBadge label={t('محدودیت RBAC', 'RBAC Restricted')} tone="neutral" />
                      )}
                    </div>
                    <h3 className="text-sm font-extrabold">{mod.title[lang]}</h3>
                    <p className="text-xs text-[var(--text-secondary)]">{mod.subtitle[lang]}</p>
                  </div>

                  <div className="space-y-2 pt-3 border-t border-[var(--border-subtle)] w-full">
                    {modMetrics.slice(0, 2).map((met) => (
                      <div key={met.id} className="flex items-center justify-between text-xs">
                        <span className="text-[var(--text-secondary)]">{met.label[lang]}</span>
                        <span className={`font-mono font-bold tabular-nums ${met.isCritical ? 'text-rose-600 dark:text-rose-400' : ''}`}>
                          {met.value} {met.unit}
                        </span>
                      </div>
                    ))}
                    <div className="flex items-center justify-between text-[11px] font-mono text-[var(--text-muted)] tabular-nums pt-1">
                      <span>{modAlerts.length} {t('هشدار باز', 'open alerts')}</span>
                      <span>{modIncidents.length} {t('رخداد فعال', 'active incidents')}</span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
};

const LiveOrgModuleDetailView: React.FC<{
  orgSlug: string;
  moduleId: string;
  onSwitchToDemo: () => void;
}> = ({ orgSlug, moduleId, onSwitchToDemo }) => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const navigate = useNavigate();
  const modMeta = getModuleMeta((moduleId as MonitoringModuleId) || 'software');

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [activeTab, setActiveTab] = useState<'signals' | 'logs' | 'alerts' | 'incidents'>('signals');
  const [serviceFilter, setServiceFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [alerts, setAlerts] = useState<AlertDto[]>([]);
  const [rules, setRules] = useState<AlertRuleDto[]>([]);
  const [incidents, setIncidents] = useState<IncidentDto[]>([]);
  const [logs, setLogs] = useState<LogEventDto[]>([]);
  const [metricSeries, setMetricSeries] = useState<MetricSeriesDto[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [newIncTitle, setNewIncTitle] = useState('');
  const [newIncSeverity, setNewIncSeverity] = useState<IncidentSeverity>('error');
  const [newIncServiceId, setNewIncServiceId] = useState('');
  const [newIncDesc, setNewIncDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const loadModuleData = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [svcList, alertList, ruleList, incRes, logList, seriesList, meRes] = await Promise.all([
        listOrganizationServices(orgSlug, clientOptions),
        listAlerts(orgSlug, { monitoring_module: modMeta.id }, clientOptions),
        listAlertRules(orgSlug, { monitoring_module: modMeta.id }, clientOptions).catch(() => []),
        listIncidents(orgSlug, { monitoring_module: modMeta.id, page_size: 50 }, clientOptions),
        listTelemetryLogs(orgSlug, { limit: 100 }, clientOptions).catch(() => []),
        listTelemetryMetricSeries(orgSlug, { limit: 100 }, clientOptions).catch(() => []),
        getAuthorizationMe(orgSlug, clientOptions).catch(() => null),
      ]);
      setServices(svcList);
      setAlerts(alertList);
      setRules(ruleList);
      setIncidents(incRes.results);
      setLogs(logList.filter((l) => l.monitoring_module === modMeta.id));
      setMetricSeries(seriesList.filter((s) => s.monitoring_module === modMeta.id));
      setAuthMe(meRes);
      if (svcList.length > 0) {
        setNewIncServiceId((prev) => prev || svcList[0].id);
      }
    } catch (err) {
      if (err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, modMeta.id, clientOptions]);

  useEffect(() => {
    void loadModuleData();
  }, [loadModuleData]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={loadModuleData}
        onRetry={loadModuleData}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const canCreateInc = authMe
    ? authMe.is_owner || Boolean(authMe.effective_permissions?.includes('incident.create'))
    : false;
  const canManageAlerts = authMe
    ? authMe.is_owner ||
      Boolean(
        authMe.effective_permissions?.includes('alert.acknowledge') ||
          authMe.effective_permissions?.includes('alert.resolve')
      )
    : false;

  const filteredLogs = logs.filter((l) => serviceFilter === 'all' || l.service === serviceFilter);
  const filteredSeries = metricSeries.filter(
    (s) => serviceFilter === 'all' || s.service === serviceFilter
  );
  const filteredAlerts = alerts.filter((a) => serviceFilter === 'all' || a.service === serviceFilter);
  const filteredRules = rules.filter((r) => serviceFilter === 'all' || r.service === serviceFilter);
  const filteredIncidents = incidents.filter(
    (i) => serviceFilter === 'all' || i.service === serviceFilter
  );

  const handleAlertTransition = async (alertId: string, action: 'ack' | 'resolve') => {
    try {
      const updated =
        action === 'ack'
          ? await acknowledgeAlert(orgSlug, alertId, clientOptions)
          : await resolveAlert(orgSlug, alertId, clientOptions);
      setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
      pushToast(t('وضعیت هشدار بروزرسانی شد.', 'Alert status updated.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    }
  };

  const handleCreateModuleIncident = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newIncTitle.trim() || !newIncServiceId) return;
    setCreating(true);
    try {
      const created = await createBackendIncident(
        orgSlug,
        {
          service_id: newIncServiceId,
          monitoring_module: modMeta.id,
          title: newIncTitle.trim(),
          severity: newIncSeverity,
          description: newIncDesc.trim(),
        },
        clientOptions
      );
      setCreateOpen(false);
      setNewIncTitle('');
      setNewIncDesc('');
      pushToast(t('رخداد زنده در این ماژول ایجاد شد.', 'Live incident created in module.'), 'success');
      navigate(`/org/${orgSlug}/incidents/${created.id}`);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setCreating(false);
    }
  };

  const tabs = [
    { id: 'signals', label: `${t('متریک‌ها و زیرلایه‌ها', 'Signals & Metrics')} (${filteredSeries.length})` },
    { id: 'logs', label: `${t('لاگ‌های ماژول', 'Module Logs')} (${filteredLogs.length})` },
    { id: 'alerts', label: `${t('هشدارها و قوانین', 'Alerts & Rules')} (${filteredAlerts.length})` },
    { id: 'incidents', label: `${t('رخدادهای مرتبط', 'Related Incidents')} (${filteredIncidents.length})` },
  ] as const;

  return (
    <div className="space-y-4">
      <FilterBar>
        <select
          value={serviceFilter}
          onChange={(e) => setServiceFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه سرویس‌ها', 'All Services')}</option>
          {services.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => void loadModuleData()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
        {canCreateInc && services.length > 0 && (
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
          >
            <PlusCircle className="w-3.5 h-3.5" />
            <span>{t('ثبت رخداد در این ماژول', 'Create Incident')}</span>
          </button>
        )}
      </FilterBar>

      <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
        {tabs.map((tb) => (
          <button
            key={tb.id}
            type="button"
            onClick={() => setActiveTab(tb.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap cursor-pointer ${
              activeTab === tb.id
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="h-32 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
      ) : (
        <>
          {activeTab === 'signals' && (
            <div className="space-y-4">
              {filteredSeries.length === 0 ? (
                <EmptyState
                  title={t('متریک فعالی برای این ماژول ثبت نشده است', 'No Metric Series in This Module Yet')}
                  description={t(
                    'سری‌های متریک OpenTelemetry مرتبط با این ماژول پس از دریافت تله‌متری نمایش داده می‌شوند.',
                    'OpenTelemetry metric series matching this module appear here once ingested.'
                  )}
                />
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {filteredSeries.map((ser) => (
                    <div key={ser.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                      <div>
                        <p className="font-mono text-xs font-extrabold">{ser.name}</p>
                        <p className="text-[11px] text-[var(--text-muted)]">
                          {ser.service_slug} · {ser.environment_slug}
                        </p>
                      </div>
                      <span className="font-mono text-sm font-extrabold tabular-nums text-emerald-600 dark:text-emerald-400">
                        {ser.last_value ?? '—'} {ser.unit}
                      </span>
                    </div>
                  ))}
                </div>
              )}

              <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
                <h3 className="text-xs font-extrabold">{t('زیرلایه‌های تحت پوشش این ماژول', 'Monitored Sub-Layers')}</h3>
                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs text-[var(--text-secondary)]">
                  {modMeta.subLayers[lang].map((sub, i) => (
                    <li key={i} className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                      {sub}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {activeTab === 'logs' && (
            <div className="space-y-2 font-mono text-[11px]">
              {filteredLogs.length === 0 ? (
                <EmptyState
                  title={t('رویداد لاگ زنده در این ماژول یافت نشد', 'No Live Telemetry Logs in Module')}
                  description={t('پس از ارسال رویداد OTLP با برچسب این ماژول، لاگ‌ها اینجا دیده می‌شوند.', 'Ingested OTLP logs classified to this module appear here.')}
                />
              ) : (
                filteredLogs.map((l) => (
                  <div key={l.id} className="p-3.5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="font-bold text-emerald-600 dark:text-emerald-400">
                        {l.severity.toUpperCase()} · {l.service_slug} / {l.environment_slug}
                      </span>
                      <span className="text-[var(--text-muted)] tabular-nums">{l.occurred_at}</span>
                    </div>
                    <p className="text-[var(--text-primary)] break-all">{l.message}</p>
                  </div>
                ))
              )}
            </div>
          )}

          {activeTab === 'alerts' && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                <h3 className="text-sm font-extrabold">{t('هشدارهای زنده ماژول', 'Live Module Alerts')} ({filteredAlerts.length})</h3>
                {filteredAlerts.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">{t('هشداری در این ماژول نیست.', 'No live alerts in this module.')}</p>
                ) : (
                  filteredAlerts.map((alt) => (
                    <div key={alt.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold">{alt.title}</span>
                        <StatusBadge label={alt.status} tone={toneFromSeverity(alt.severity)} />
                      </div>
                      <p className="text-[11px] text-[var(--text-secondary)]">{alt.description}</p>
                      {canManageAlerts && alt.status !== 'resolved' && (
                        <div className="flex gap-2">
                          {(alt.status === 'open' || alt.status === 'reopened') && (
                            <button
                              type="button"
                              onClick={() => void handleAlertTransition(alt.id, 'ack')}
                              className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                            >
                              {t('تایید (Ack)', 'Acknowledge')}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleAlertTransition(alt.id, 'resolve')}
                            className="px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] text-[11px] font-bold cursor-pointer"
                          >
                            {t('حل‌شده', 'Resolve')}
                          </button>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>

              <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
                <h3 className="text-sm font-extrabold">{t('قوانین AlertRule این ماژول', 'Module Alert Rules')} ({filteredRules.length})</h3>
                {filteredRules.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">{t('قانونی ثبت نشده است.', 'No alert rules configured for this module.')}</p>
                ) : (
                  filteredRules.map((rule) => (
                    <div key={rule.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold">{rule.name}</span>
                        <StatusBadge label={rule.is_enabled ? 'ENABLED' : 'DISABLED'} tone={rule.is_enabled ? 'success' : 'neutral'} />
                      </div>
                      <p className="font-mono text-[11px] text-[var(--text-muted)]">
                        {rule.service_slug} · {rule.rule_type} · {rule.severity}
                      </p>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {activeTab === 'incidents' && (
            <div className="space-y-3">
              {filteredIncidents.length === 0 ? (
                <EmptyState
                  title={t('رخدادی در این ماژول نیست', 'No Live Incidents in This Module')}
                  description={t('برای ثبت رخداد جدید در این ماژول از دکمه Create Incident استفاده کنید.', 'Use Create Incident above to report a live incident in this module.')}
                />
              ) : (
                filteredIncidents.map((inc) => (
                  <Link
                    key={inc.id}
                    to={`/org/${orgSlug}/incidents/${inc.id}`}
                    className="block p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        {inc.severity.toUpperCase()} · {inc.service_name}
                      </span>
                      <StatusBadge label={inc.status.toUpperCase()} tone={toneFromSeverity(inc.severity)} dot />
                    </div>
                    <p className="text-sm font-extrabold">{inc.title}</p>
                    <p className="text-xs text-[var(--text-secondary)]">
                      {inc.environment_name || 'all envs'} · {inc.updated_at}
                    </p>
                  </Link>
                ))
              )}
            </div>
          )}
        </>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={t(`ایجاد رخداد زنده در ${modMeta.shortTitle[lang]}`, `Create Live Incident · ${modMeta.shortTitle.en}`)}
      >
        <form onSubmit={handleCreateModuleIncident} className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="font-bold">{t('عنوان رخداد *', 'Incident Title *')}</span>
            <input
              required
              value={newIncTitle}
              onChange={(e) => setNewIncTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="font-bold">{t('سرویس', 'Service')}</span>
              <select
                value={newIncServiceId}
                onChange={(e) => setNewIncServiceId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                {services.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{t('شدت', 'Severity')}</span>
              <select
                value={newIncSeverity}
                onChange={(e) => setNewIncSeverity(e.target.value as IncidentSeverity)}
                className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
              >
                <option value="critical">critical</option>
                <option value="error">error</option>
                <option value="warning">warning</option>
                <option value="info">info</option>
              </select>
            </label>
          </div>
          <label className="block space-y-1">
            <span className="font-bold">{t('توضیحات', 'Description')}</span>
            <textarea
              rows={3}
              value={newIncDesc}
              onChange={(e) => setNewIncDesc(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setCreateOpen(false)} className="px-3 py-2 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer">
              {t('انصراف', 'Cancel')}
            </button>
            <button type="submit" disabled={creating} className="px-4 py-2 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer disabled:opacity-50">
              {creating ? t('در حال ثبت...', 'Creating...') : t('ثبت رخداد', 'Create Incident')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export const OrgModuleDetailPage: React.FC = () => {
  const { orgSlug, moduleId } = useParams<{ orgSlug: string; moduleId: MonitoringModuleId }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, canEnterModule, can, apiBearerToken } = useAuthSession();
  const { organizations, services, metrics, logs, alerts, policies, incidents, createIncident, updateAlertStatus } =
    usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const modMeta = getModuleMeta((moduleId as MonitoringModuleId) || 'software');
  const permitted = canEnterModule(org.id, modMeta.id);

  const [serviceFilter, setServiceFilter] = useState('all');
  const [envFilter, setEnvFilter] = useState('all');
  const [activeTab, setActiveTab] = useState<'signals' | 'logs' | 'alerts' | 'incidents'>('signals');

  if (dataSourceMode === 'api') {
    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={modMeta.shortTitle[lang]}
          title={modMeta.title[lang]}
          subtitle={modMeta.subtitle[lang]}
          breadcrumbs={[
            { label: t('پایش', 'Monitoring'), onClick: () => navigate(`/org/${effectiveOrgSlug}/monitoring`) },
            { label: modMeta.shortTitle[lang] },
          ]}
        />
        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
        <LiveOrgModuleDetailView
          orgSlug={effectiveOrgSlug}
          moduleId={modMeta.id}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      </div>
    );
  }

  if (!permitted) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={modMeta.title[lang]}
          breadcrumbs={[
            { label: t('پایش', 'Monitoring'), onClick: () => navigate(`/org/${org.slug}/monitoring`) },
            { label: modMeta.shortTitle[lang] },
          ]}
        />
        <EmptyState
          icon={Lock}
          title={t('دسترسی به این ماژول برای نقش فعلی محدود شده است', 'Module Access Restricted by Organization RBAC')}
          description={t(
            'حساب کاربری شما صرفاً به ماژول‌های مجاز تیم یا نقش خود دسترسی دارد.',
            'Your current operator role is scoped to specific monitoring modules and cannot view this module.'
          )}
          action={
            <Link
              to={`/org/${org.slug}/monitoring`}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold"
            >
              {t('بازگشت به ماژول‌های مجاز', 'Return to Permitted Modules')}
            </Link>
          }
        />
      </div>
    );
  }

  const orgServices = services.filter((s) => s.organizationId === org.id && s.enabledModules.includes(modMeta.id));
  const modMetrics = metrics.filter((m) => m.moduleId === modMeta.id);
  const modLogs = logs.filter(
    (l) =>
      l.organizationId === org.id &&
      l.moduleId === modMeta.id &&
      (serviceFilter === 'all' || l.serviceId === serviceFilter) &&
      (envFilter === 'all' || l.environment === envFilter)
  );
  const modAlerts = alerts.filter(
    (a) =>
      a.organizationId === org.id &&
      a.moduleId === modMeta.id &&
      (serviceFilter === 'all' || a.serviceId === serviceFilter)
  );
  const modPolicies = policies.filter((p) => p.organizationId === org.id && p.moduleId === modMeta.id);
  const modIncidents = incidents.filter(
    (i) =>
      i.organizationId === org.id &&
      i.moduleId === modMeta.id &&
      (serviceFilter === 'all' || i.serviceId === serviceFilter)
  );

  const handleEscalateToIncident = (seedLog?: TelemetryEvent) => {
    const firstSvc = orgServices[0] || services.find((s) => s.organizationId === org.id);
    const inc = createIncident({
      organizationId: org.id,
      serviceId: seedLog?.serviceId || firstSvc?.id || 'srv-core',
      environment: seedLog?.environment || 'production',
      moduleId: modMeta.id,
      title: seedLog
        ? `${modMeta.shortTitle.en}: ${seedLog.eventId} (${seedLog.subComponent})`
        : `${modMeta.shortTitle.en} Anomaly Triage (${firstSvc?.name || org.slug})`,
      severity: seedLog?.severity === 'CRITICAL' ? 'critical' : 'high',
      priority: seedLog?.severity === 'CRITICAL' ? 'P1' : 'P2',
      affectedSystem: firstSvc?.name || seedLog?.host || modMeta.id,
      description: seedLog ? seedLog.message : `Escalated from ${modMeta.title.en} monitoring view.`,
      rawLogs: seedLog
        ? `${seedLog.timestamp} [${seedLog.severity}] host=${seedLog.host}\n${seedLog.message}`
        : modLogs.slice(0, 2).map((l) => `${l.timestamp} ${l.severity} ${l.message}`).join('\n'),
      correlatedEventIds: seedLog ? [seedLog.id] : modLogs.slice(0, 2).map((l) => l.id),
      actorName: currentAccount?.name || 'Operator',
    });
    pushToast(t(`رخداد ${inc.ticketNumber} ایجاد شد.`, `Incident ${inc.ticketNumber} created.`), 'success');
    navigate(`/org/${org.slug}/incidents/${inc.id}`);
  };

  const tabs = [
    { id: 'signals', label: t('وضعیت و سیگنال‌ها', 'Status & Signals') },
    { id: 'logs', label: `${t('لاگ‌ها و رویدادها', 'Logs & Events')} (${modLogs.length})` },
    { id: 'alerts', label: `${t('هشدارها و سیاست‌ها', 'Alerts & Policies')} (${modAlerts.length})` },
    { id: 'incidents', label: `${t('رخدادهای مرتبط', 'Related Incidents')} (${modIncidents.length})` },
  ] as const;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={modMeta.shortTitle[lang]}
        title={modMeta.title[lang]}
        subtitle={modMeta.subtitle[lang]}
        breadcrumbs={[
          { label: t('پایش', 'Monitoring'), onClick: () => navigate(`/org/${org.slug}/monitoring`) },
          { label: modMeta.shortTitle[lang] },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
            {can('org:triage_incidents', org) && (
              <button
                type="button"
                onClick={() => handleEscalateToIncident()}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <PlusCircle className="w-4 h-4" />
                <span>{t('ایجاد رخداد از این ماژول', 'Create Incident from Module')}</span>
              </button>
            )}
          </div>
        }
      />

      <FilterBar>
        <select
          value={serviceFilter}
          onChange={(e) => setServiceFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه سرویس‌های مرتبط', 'All Services in Module')}</option>
          {orgServices.map((s) => (
            <option key={s.id} value={s.id}>{s.name}</option>
          ))}
        </select>
        <select
          value={envFilter}
          onChange={(e) => setEnvFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه محیط‌ها', 'All Environments')}</option>
          <option value="production">production</option>
          <option value="staging">staging</option>
          <option value="development">development</option>
        </select>
      </FilterBar>

      {/* Progressive Disclosure Module Tabs */}
      <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
        {tabs.map((tb) => (
          <button
            key={tb.id}
            type="button"
            onClick={() => setActiveTab(tb.id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap cursor-pointer ${
              activeTab === tb.id
                ? 'bg-emerald-600 text-white'
                : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {activeTab === 'signals' && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {modMetrics.map((m) => (
              <div key={m.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between">
                <div>
                  <p className="text-xs text-[var(--text-secondary)]">{m.label[lang]}</p>
                  <p className="text-xl font-mono font-extrabold tabular-nums mt-1">
                    {m.value} <span className="text-xs font-normal">{m.unit}</span>
                  </p>
                </div>
                <StatusBadge
                  label={m.isCritical ? 'CRITICAL' : m.isWarning ? 'WARNING' : 'NOMINAL'}
                  tone={m.isCritical ? 'critical' : m.isWarning ? 'warning' : 'success'}
                />
              </div>
            ))}
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2.5">
            <h3 className="text-xs font-extrabold">{t('زیرلایه‌های تحت پوشش این ماژول', 'Monitored Sub-Layers')}</h3>
            <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs text-[var(--text-secondary)]">
              {modMeta.subLayers[lang].map((sub, i) => (
                <li key={i} className="p-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  {sub}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {activeTab === 'logs' && (
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold">{t('رویدادهای تله‌متری اخیر ماژول', 'Recent Module Telemetry Events')}</h3>
            <Link to={`/org/${org.slug}/logs`} className="text-xs font-bold text-emerald-600 hover:underline">
              {t('جریان زنده کامل →', 'Full Live Stream →')}
            </Link>
          </div>
          {modLogs.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">{t('رویدادی برای این فیلتر یافت نشد.', 'No events match this filter.')}</p>
          ) : (
            <div className="space-y-2 font-mono text-[11px]">
              {modLogs.map((l) => (
                <div key={l.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1.5">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="font-bold text-emerald-600 dark:text-emerald-400">{l.eventId} · {l.sourceTool}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-[var(--text-muted)] tabular-nums">{l.timestamp} · {l.environment}</span>
                      {l.relatedIncidentId ? (
                        <Link to={`/org/${org.slug}/incidents/${l.relatedIncidentId}`} className="text-emerald-600 font-sans font-bold underline">
                          {t('مشاهده رخداد', 'View Incident')}
                        </Link>
                      ) : can('org:triage_incidents', org) ? (
                        <button
                          type="button"
                          onClick={() => handleEscalateToIncident(l)}
                          className="font-sans font-bold text-emerald-600 hover:underline cursor-pointer"
                        >
                          {t('+ ثبت رخداد', '+ Create Incident')}
                        </button>
                      ) : null}
                    </div>
                  </div>
                  <p className="text-[var(--text-primary)] break-all">{l.message}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'alerts' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold">{t('هشدارهای این ماژول', 'Module Alerts')} ({modAlerts.length})</h3>
            {modAlerts.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)]">{t('هشداری برای این فیلتر یافت نشد.', 'No alerts match this filter.')}</p>
            ) : (
              modAlerts.map((alt) => (
                <div key={alt.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold">{alt.title[lang]}</span>
                    <StatusBadge label={alt.status} tone={toneFromSeverity(alt.severity)} />
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)]">{alt.message[lang]}</p>
                  <div className="flex items-center gap-2">
                    {!alt.acknowledged && (
                      <button
                        type="button"
                        onClick={() => updateAlertStatus(alt.id, 'acknowledged')}
                        className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                      >
                        {t('تایید دریافت هشدار', 'Acknowledge')}
                      </button>
                    )}
                    {alt.incidentId && (
                      <Link
                        to={`/org/${org.slug}/incidents/${alt.incidentId}`}
                        className="text-[11px] font-bold text-emerald-600 hover:underline"
                      >
                        {t('باز کردن رخداد →', 'Open Incident →')}
                      </Link>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold">{t('سیاست‌های فعال این ماژول', 'Module Policies')} ({modPolicies.length})</h3>
              <Link to={`/org/${org.slug}/policies`} className="text-xs font-bold text-emerald-600 hover:underline">
                {t('مدیریت سیاست‌ها →', 'Manage Policies →')}
              </Link>
            </div>
            {modPolicies.map((pol) => (
              <div key={pol.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold">{pol.name[lang]}</span>
                  <StatusBadge label={pol.enabled ? 'ENABLED' : 'DISABLED'} tone={pol.enabled ? 'success' : 'neutral'} />
                </div>
                <p className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">{pol.triggerCondition}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {activeTab === 'incidents' && (
        <div className="space-y-3">
          {modIncidents.length === 0 ? (
            <EmptyState
              title={t('رخدادی در این ماژول نیست', 'No Incidents in This Module')}
              description={t('در صورت نیاز می‌توانید از دکمه بالا رخداد جدید بسازید.', 'Use Create Incident above to escalate an issue from this module.')}
            />
          ) : (
            modIncidents.map((inc) => (
              <Link
                key={inc.id}
                to={`/org/${org.slug}/incidents/${inc.id}`}
                className="block p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                    {inc.ticketNumber} · {inc.priority} · {inc.severity}
                  </span>
                  <StatusBadge label={inc.status} tone={toneFromSeverity(inc.status)} dot />
                </div>
                <p className="text-sm font-extrabold">{inc.title}</p>
                <p className="text-xs text-[var(--text-secondary)]">
                  {inc.serviceName} ({inc.environment}) · {inc.updatedAt}
                </p>
              </Link>
            ))
          )}
        </div>
      )}
    </div>
  );
};

export const OrgLogsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, canEnterModule, apiBearerToken } = useAuthSession();
  const { organizations, services, logs, isStreamPaused, setIsStreamPaused, createIncident } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [search, setSearch] = useState('');
  const [moduleFilter, setModuleFilter] = useState<string>('all');
  const [severityFilter, setSeverityFilter] = useState<string>('all');
  const [inspectedLog, setInspectedLog] = useState<TelemetryEvent | null>(null);

  const visibleLogs = logs.filter((l) => {
    if (l.organizationId !== org.id) return false;
    if (!canEnterModule(org.id, l.moduleId)) return false;
    if (moduleFilter !== 'all' && l.moduleId !== moduleFilter) return false;
    if (severityFilter !== 'all' && l.severity !== severityFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      return (
        l.message.toLowerCase().includes(q) ||
        l.eventId.toLowerCase().includes(q) ||
        l.host.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const handleCreateIncidentFromLog = (log: TelemetryEvent) => {
    const svc = services.find((s) => s.id === log.serviceId);
    const inc = createIncident({
      organizationId: org.id,
      serviceId: log.serviceId,
      environment: log.environment,
      moduleId: log.moduleId,
      title: `Incident from ${log.eventId} (${log.subComponent})`,
      severity: log.severity === 'CRITICAL' ? 'critical' : 'high',
      priority: log.severity === 'CRITICAL' ? 'P1' : 'P2',
      affectedSystem: svc?.name || log.host,
      description: log.message,
      rawLogs: `${log.timestamp} [${log.severity}] host=${log.host}\n${log.message}`,
      correlatedEventIds: [log.id],
      actorName: currentAccount?.name || 'Operator',
    });
    setInspectedLog(null);
    pushToast(t(`تیکت ${inc.ticketNumber} از رویداد ساخته شد.`, `Spawned incident ${inc.ticketNumber} from event.`), 'success');
    navigate(`/org/${org.slug}/incidents/${inc.id}`);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('جریان رویدادها', 'Telemetry Stream')}
        title={t('لاگ‌ها و رویدادهای زنده سازمان', 'Organization Logs & Correlated Events')}
        subtitle={t(
          'فقط رویدادهای سازمان فعال و ماژول‌های مجاز شما نمایش داده می‌شوند. از هر رویداد می‌توانید تیکت رخداد بسازید.',
          'Tenant-isolated event stream filtered strictly by your module permissions.'
        )}
        actions={
          <button
            type="button"
            onClick={() => setIsStreamPaused(!isStreamPaused)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
          >
            {isStreamPaused ? <Play className="w-3.5 h-3.5 text-emerald-500" /> : <Pause className="w-3.5 h-3.5 text-amber-500" />}
            <span>{isStreamPaused ? t('ادامه جریان زنده', 'Resume Stream') : t('توقف جریان زنده', 'Pause Stream')}</span>
          </button>
        }
      />

      <MonitoringSubNav orgSlug={orgSlug || org.slug} active="logs" />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgLogsPanel
          orgSlug={orgSlug || org.slug}
          paused={isStreamPaused}
          onPausedChange={setIsStreamPaused}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          {!isDemoOrg && (
            <DemoNotice
              text={t(
                'در این حالت داده‌های شبیه‌ساز مرورگر نمایش داده می‌شود.',
                'Showing browser Demo Sandbox logs. Switch to Live Backend API for real OpenTelemetry logs.'
              )}
            />
          )}
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder={t('جستجو در پیام لاگ، هاست یا شناسه...', 'Search log message, host, or event ID...')}
      >
        <select
          value={moduleFilter}
          onChange={(e) => setModuleFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه ماژول‌ها', 'All Permitted Modules')}</option>
          {CANONICAL_MODULES.filter((m) => canEnterModule(org.id, m.id)).map((m) => (
            <option key={m.id} value={m.id}>{m.shortTitle[lang]}</option>
          ))}
        </select>
        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه سطوح', 'All Severities')}</option>
          <option value="CRITICAL">CRITICAL</option>
          <option value="ERROR">ERROR</option>
          <option value="WARNING">WARNING</option>
          <option value="INFO">INFO</option>
        </select>
      </FilterBar>

      <div className="space-y-2 font-mono text-xs">
        {visibleLogs.map((l) => (
          <div
            key={l.id}
            onClick={() => setInspectedLog(l)}
            className="p-3.5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 cursor-pointer transition space-y-1.5"
          >
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2">
                <StatusBadge
                  label={l.severity}
                  tone={l.severity === 'CRITICAL' || l.severity === 'ERROR' ? 'critical' : l.severity === 'WARNING' ? 'warning' : 'neutral'}
                />
                <span className="font-bold text-emerald-600 dark:text-emerald-400">{l.eventId}</span>
                <span className="text-[11px] text-[var(--text-muted)]">{l.moduleId} · {l.subComponent}</span>
              </div>
              <div className="flex items-center gap-3">
                {l.relatedIncidentId && (
                  <Link
                    to={`/org/${org.slug}/incidents/${l.relatedIncidentId}`}
                    onClick={(e) => e.stopPropagation()}
                    className="font-sans text-[11px] font-bold text-emerald-600 hover:underline"
                  >
                    {t('رخداد مرتبط', 'Linked Incident')}
                  </Link>
                )}
                <span className="text-[11px] text-[var(--text-muted)] tabular-nums">{l.timestamp} · {l.host}</span>
              </div>
            </div>
            <p className="text-[11px] text-[var(--text-primary)] break-all">{l.message}</p>
          </div>
        ))}
      </div>

      <Modal
        open={!!inspectedLog}
        onClose={() => setInspectedLog(null)}
        title={inspectedLog ? `${inspectedLog.eventId} · Telemetry Event` : ''}
        footer={
          inspectedLog && (
            <button
              type="button"
              onClick={() => handleCreateIncidentFromLog(inspectedLog)}
              className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
            >
              {t('ایجاد رخداد از این لاگ', 'Create Incident from Event')}
            </button>
          )
        }
      >
        {inspectedLog && (
          <pre className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] overflow-x-auto whitespace-pre-wrap">
            {JSON.stringify(inspectedLog, null, 2)}
          </pre>
        )}
      </Modal>
        </>
      )}
    </div>
  );
};

export const OrgAlertsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { canEnterModule, apiBearerToken } = useAuthSession();
  const { organizations, alerts, updateAlertStatus } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [statusFilter, setStatusFilter] = useState<string>('all');

  const orgAlerts = alerts.filter(
    (a) =>
      a.organizationId === org.id &&
      canEnterModule(org.id, a.moduleId) &&
      (statusFilter === 'all' || a.status === statusFilter)
  );

  const changeStatus = (id: string, status: AlertStatus) => {
    updateAlertStatus(id, status);
    pushToast(t(`وضعیت هشدار به ${status} تغییر یافت.`, `Alert updated to ${status}.`), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('هشدارها', 'Alert Triage')}
        title={t('مرکز هشدارهای سازمان', 'Organization Alerts Center')}
        subtitle={t(
          'هشدارهای تولیدشده از ابزارهای متصل و قوانین سیاست؛ پس از تایید، از ایجاد هشدار تکراری جلوگیری می‌شود.',
          'Alerts routed from connected monitoring rules. Acknowledging suppresses duplicate alert storms.'
        )}
      />

      <MonitoringSubNav orgSlug={orgSlug || org.slug} active="alerts" />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgAlertsPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      <FilterBar>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold"
        >
          <option value="all">{t('همه وضعیت‌ها', 'All Statuses')}</option>
          <option value="new">new</option>
          <option value="acknowledged">acknowledged</option>
          <option value="resolved">resolved</option>
          <option value="dismissed">dismissed</option>
        </select>
      </FilterBar>

      {orgAlerts.length === 0 ? (
        <EmptyState
          icon={ShieldAlert}
          title={t('هشداری با این فیلتر یافت نشد', 'No Alerts Match This Filter')}
          description={t('سیستم در وضعیت عادی قرار دارد.', 'All permitted modules are clear.')}
        />
      ) : (
        <div className="space-y-3">
          {orgAlerts.map((alt) => (
            <div
              key={alt.id}
              className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <StatusBadge label={alt.severity.toUpperCase()} tone={toneFromSeverity(alt.severity)} dot />
                  <StatusBadge label={alt.status} tone={toneFromSeverity(alt.status)} />
                  <span className="font-mono text-[11px] text-[var(--text-muted)] tabular-nums">
                    {alt.moduleId} · {alt.service} · {alt.timestamp}
                  </span>
                </div>
                <h3 className="text-sm font-extrabold">{alt.title[lang]}</h3>
                <p className="text-xs text-[var(--text-secondary)]">{alt.message[lang]}</p>
                <p className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">
                  {t('اقدام پیشنهادی:', 'Suggested Action:')} {alt.suggestedAction[lang]}
                </p>
              </div>

              <div className="flex items-center gap-2 shrink-0 flex-wrap">
                {alt.incidentId && (
                  <button
                    type="button"
                    onClick={() => navigate(`/org/${org.slug}/incidents/${alt.incidentId}`)}
                    className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
                  >
                    {t('مشاهده رخداد', 'Open Incident')}
                  </button>
                )}
                {alt.status === 'new' && (
                  <button
                    type="button"
                    onClick={() => changeStatus(alt.id, 'acknowledged')}
                    className="px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                  >
                    {t('تایید (Ack)', 'Acknowledge')}
                  </button>
                )}
                {alt.status !== 'resolved' && (
                  <button
                    type="button"
                    onClick={() => changeStatus(alt.id, 'resolved')}
                    className="px-3 py-1.5 rounded-xl bg-[var(--bg-panel)] text-xs font-bold cursor-pointer"
                  >
                    {t('حل‌شده', 'Resolve')}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
        </>
      )}
    </div>
  );
};
