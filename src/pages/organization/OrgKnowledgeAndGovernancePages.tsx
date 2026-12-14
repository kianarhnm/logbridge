/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import { checkPlanEntitlement } from '../../services/rbacService';
import { MonitoringModuleId, UserRole } from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { FilterBar } from '../../components/ui/FilterBar';
import { Modal } from '../../components/ui/Modal';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { EmptyState } from '../../components/ui/EmptyState';
import { OtelIntegrationPanel } from '../../components/integrations/OtelIntegrationPanel';
import { OtelTelemetryExplorer } from '../../components/integrations/OtelTelemetryExplorer';
import type { ApiServiceSummary } from '../../services/otelApiService';
import { LiveOrgKnowledgeWorkspace } from '../../components/collaboration/LiveOrgKnowledgeWorkspace';
import { LiveOrgAnalyticsDashboard } from '../../components/analytics/LiveOrgAnalyticsDashboard';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { LiveOrgServicesPanel } from '../../components/operations/LiveOrgServicesPanel';
import {
  listAlerts,
  OperationsApiError,
  type AlertDto,
} from '../../services/operationsApiService';
import {
  getAuthorizationMe,
  IncidentApiError,
  listIncidents,
  type AuthorizationMeDto,
  type IncidentDto,
} from '../../services/incidentApiService';
import {
  listOrgSupportSessions,
  PlatformApiError,
  type SupportAccessSessionDto,
} from '../../services/platformApiService';
import {
  listOrganizationCollaborations,
  type CollaborationRequestOrgDto,
} from '../../services/collaborationApiService';
import {
  LiveOrgMembersPanel,
  LiveOrgRolesPanel,
  LiveOrgSettingsPanel,
  LiveOrgTeamsPanel,
  LiveOrgUsageGovernancePanel,
} from '../../components/governance/LiveOrgGovernancePanels';
import { LiveOrgAuditLogsPanel } from '../../components/governance/LiveOrgAuditLogsPanel';
import { Bell, BookOpen, CheckCircle2, Lock, Plus, RefreshCw, ShieldCheck } from 'lucide-react';

export const OrgKnowledgeBasePage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, apiBearerToken } = useAuthSession();
  const { knowledgeArticles, organizations, createKnowledgeArticle } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgArticles = knowledgeArticles.filter((a) => a.organizationId === org.id);
  const [search, setSearch] = useState('');
  const [openModal, setOpenModal] = useState(false);

  const [title, setTitle] = useState('');
  const [moduleId, setModuleId] = useState<MonitoringModuleId>('software');
  const [rootCause, setRootCause] = useState('');
  const [playbook, setPlaybook] = useState('');

  const filtered = orgArticles.filter((a) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      a.title[lang].toLowerCase().includes(q) ||
      a.rootCause.toLowerCase().includes(q) ||
      a.tags.some((tg) => tg.toLowerCase().includes(q))
    );
  });

  const handleAdd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !rootCause.trim()) return;
    createKnowledgeArticle({
      organizationId: org.id,
      moduleId,
      title: { fa: title, en: title },
      summary: { fa: rootCause, en: rootCause },
      rootCause,
      resolutionPlaybook: playbook,
      preventionChecklist: ['Add automated alert rule for recurring signature'],
      tags: [moduleId, 'internal-runbook'],
      authorName: currentAccount?.name || 'Org Engineer',
      sourceType: 'internal_postmortem',
      visibility: 'organization',
    });
    setOpenModal(false);
    setTitle('');
    setRootCause('');
    setPlaybook('');
    pushToast(t('مقاله پایگاه دانش ثبت شد.', 'Knowledge article archived.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('دانش سازمانی', 'Organizational Knowledge')}
        title={t('پایگاه دانش و پلی‌بوک‌های عملیاتی', 'Knowledge Base & Runbooks')}
        subtitle={t(
          'راه‌حل‌های تاییدشده توسط مدیران سازمان (از جمله گزارش‌های متخصصان) به صورت خودکار به دارایی دانشی ماندگار تبدیل می‌شوند.',
          'Searchable runbooks authored internally or automatically generated when Organization Admins approve an expert Resolution Report.'
        )}
        actions={
          dataSourceMode === 'demo' ? (
            <button
              type="button"
              onClick={() => setOpenModal(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer whitespace-nowrap shrink-0"
            >
              <Plus className="w-4 h-4" />
              <span>{t('ثبت پلی‌بوک جدید', 'New Runbook')}</span>
            </button>
          ) : undefined
        }
      />

      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setDataSourceMode('api')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'api'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('API زنده بکند', 'Live Backend API')}
        </button>
        <button
          type="button"
          onClick={() => setDataSourceMode('demo')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'demo'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('دموی تعاملی', 'Demo Sandbox')}
        </button>
      </div>

      {dataSourceMode === 'api' ? (
        <LiveOrgKnowledgeWorkspace orgSlug={orgSlug || org.slug} />
      ) : (
        <>
      <FilterBar searchValue={search} onSearchChange={setSearch} searchPlaceholder={t('جستجو در عنوان، علت ریشه‌ای و برچسب...', 'Search runbooks...')} />

      <div className="space-y-4">
        {filtered.map((art) => (
          <div key={art.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-emerald-500" />
                <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                  {art.moduleId} {art.incidentTicket ? `· ${art.incidentTicket}` : ''}
                </span>
              </div>
              <StatusBadge
                label={art.sourceType === 'expert_resolution' ? 'EXPERT RESOLUTION ARCHIVE' : 'INTERNAL POSTMORTEM'}
                tone={art.sourceType === 'expert_resolution' ? 'success' : 'info'}
              />
            </div>
            <h3 className="text-base font-extrabold">{art.title[lang]}</h3>
            <p className="text-xs text-[var(--text-secondary)]"><strong>{t('علت ریشه‌ای:', 'Root Cause:')}</strong> {art.rootCause}</p>
            <pre className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px] whitespace-pre-wrap">
              {art.resolutionPlaybook}
            </pre>
            <div className="flex flex-wrap gap-1.5">
              {art.tags.map((tg) => (
                <span key={tg} className="px-2 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[10px]">
                  #{tg}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>

      <Modal open={openModal} onClose={() => setOpenModal(false)} title={t('افزودن پلی‌بوک به پایگاه دانش', 'Author Knowledge Runbook')}>
        <form onSubmit={handleAdd} className="space-y-3 text-xs">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={t('عنوان پلی‌بوک', 'Runbook Title')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <select
            value={moduleId}
            onChange={(e) => setModuleId(e.target.value as MonitoringModuleId)}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          >
            {CANONICAL_MODULES.map((m) => (
              <option key={m.id} value={m.id}>{m.shortTitle[lang]}</option>
            ))}
          </select>
          <textarea
            rows={2}
            value={rootCause}
            onChange={(e) => setRootCause(e.target.value)}
            placeholder={t('خلاصه علت ریشه‌ای', 'Root cause summary')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
          <textarea
            rows={4}
            value={playbook}
            onChange={(e) => setPlaybook(e.target.value)}
            placeholder={t('گام‌های حل و پیشگیری', 'Resolution playbook steps')}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
          />
          <button type="submit" className="w-full py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
            {t('انتشار در پایگاه دانش', 'Publish Runbook')}
          </button>
        </form>
      </Modal>
        </>
      )}
    </div>
  );
};

export const OrgServicesPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { can, apiBearerToken } = useAuthSession();
  const { organizations, services, createService, toggleServiceModule } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgServices = services.filter((s) => s.organizationId === org.id);
  const [name, setName] = useState('');

  const unlimitedAllowed = checkPlanEntitlement(org, 'unlimited_services');

  const handleAdd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    if (!unlimitedAllowed && orgServices.length >= 5) {
      pushToast(t('سقف ۵ سرویس در طرح Starter پر شده است.', 'Starter plan 5-service cap reached.'), 'warning');
      return;
    }
    createService({
      organizationId: org.id,
      name: name.trim(),
      ownerTeamId: 'team-checkout',
      description: { fa: 'سرویس ثبت‌شده جدید', en: 'Newly registered production service' },
      environments: ['production', 'staging'],
      enabledModules: ['software', 'infrastructure'],
      tier: 'tier_2_core',
    });
    setName('');
    pushToast(t('سرویس ثبت شد.', 'Service added.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('توپولوژی سرویس‌ها', 'Service Topology')}
        title={t('سرویس‌ها، محیط‌ها و ماژول‌های هر سرویس', 'Services, Environments & Per-Service Modules')}
        subtitle={t(
          'هر سرویس محیط‌های استقرار (production/staging/dev) و ماژول‌های پایش اختصاصی خود را دارد.',
          'Configure which of the 6 canonical monitoring modules are active on each service.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgServicesPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      {!isDemoOrg && (
        <DemoNotice
          text={t(
            'کنترل‌های این تب مربوط به فضای دموی مرورگر هستند.',
            'Controls in this tab manage the isolated browser Demo Sandbox topology.'
          )}
        />
      )}

      {can('org:manage_services', org) && (
        <form onSubmit={handleAdd} className="flex gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('نام سرویس جدید (مثال: billing-api)', 'New service slug (e.g. billing-api)')}
            className="flex-1 max-w-sm px-3 py-2 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs font-mono"
          />
          <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer">
            {t('افزودن سرویس', 'Add Service')}
          </button>
        </form>
      )}

      <div className="space-y-3">
        {orgServices.map((svc) => (
          <div key={svc.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h3 className="text-sm font-mono font-extrabold">{svc.name}</h3>
                <p className="text-xs text-[var(--text-secondary)]">{svc.description[lang]}</p>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge label={svc.tier.toUpperCase()} tone="neutral" mono />
                <StatusBadge label={svc.health.toUpperCase()} tone={toneFromSeverity(svc.health)} dot />
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {CANONICAL_MODULES.map((m) => {
                const active = svc.enabledModules.includes(m.id);
                return (
                  <button
                    key={m.id}
                    type="button"
                    disabled={!can('org:manage_services', org)}
                    onClick={() => toggleServiceModule(svc.id, m.id)}
                    className={`px-2.5 py-1 rounded-lg border text-[11px] font-bold cursor-pointer ${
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
        ))}
      </div>
        </>
      )}
    </div>
  );
};

export const OrgIntegrationsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { can, apiBearerToken, setApiBearerToken } = useAuthSession();
  const { integrations, toggleIntegrationStatus } = usePlatformStore();

  const { org } = useResolvedOrg(orgSlug);
  const orgInts = integrations.filter((i) => i.organizationId === org.id);
  const fallbackManageIntegrations = can('org:manage_integrations', org);

  const [apiServices, setApiServices] = useState<ApiServiceSummary[]>([]);
  const [authMe, setAuthMe] = useState<AuthorizationMeDto | null>(null);

  const clientOptions = React.useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  useEffect(() => {
    let cancelled = false;
    getAuthorizationMe(org.slug, clientOptions)
      .then((data) => {
        if (!cancelled) setAuthMe(data);
      })
      .catch(() => {
        if (!cancelled) setAuthMe(null);
      });
    return () => {
      cancelled = true;
    };
  }, [org.slug, clientOptions]);

  const permissionSet = useMemo(
    () => new Set(authMe?.effective_permissions || []),
    [authMe]
  );
  const canCreateIntegrations = authMe
    ? authMe.is_owner || permissionSet.has('integration.create')
    : fallbackManageIntegrations;
  const canUpdateIntegrations = authMe
    ? authMe.is_owner || permissionSet.has('integration.update')
    : fallbackManageIntegrations;
  const canManageIntegrationSecrets = authMe
    ? authMe.is_owner || permissionSet.has('integration.secret.manage')
    : fallbackManageIntegrations;
  const canDeleteIntegrations = authMe
    ? authMe.is_owner || permissionSet.has('integration.delete')
    : fallbackManageIntegrations;
  const canManageIntegrations =
    canCreateIntegrations || canUpdateIntegrations || canManageIntegrationSecrets;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('اتصال‌دهنده‌های پایش و OpenTelemetry', 'Telemetry & OpenTelemetry Integrations')}
        title={t('اتصال‌دهنده‌های پایش و هشدار', 'Monitoring & Alerting Integrations')}
        subtitle={t(
          'اتصال استاندارد OpenTelemetry (OTLP/HTTP) برای لاگ و متریک نرم‌افزاری، در کنار شبیه‌سازهای نمایشی دمو.',
          'Configure real OpenTelemetry (OTLP/HTTP) logs and metrics connectors alongside isolated demo adapters.'
        )}
      />

      <OtelIntegrationPanel
        orgSlug={org.slug}
        canManage={canManageIntegrations}
        canCreate={canCreateIntegrations}
        canUpdate={canUpdateIntegrations}
        canManageSecrets={canManageIntegrationSecrets}
        canDelete={canDeleteIntegrations}
        clientOptions={clientOptions}
        onBearerTokenChange={setApiBearerToken}
        onServicesLoaded={setApiServices}
      />

      <OtelTelemetryExplorer
        orgSlug={org.slug}
        services={apiServices}
        clientOptions={clientOptions}
      />

      <div className="pt-2 space-y-4 border-t border-[var(--border-subtle)]">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold text-[var(--text-primary)]">
            {t('شبیه‌سازهای نمایشی (Demo Adapters)', 'Demo Telemetry Adapters (Simulated)')}
          </h2>
        </div>
        <DemoNotice
          text={t(
            'اتصال‌دهنده‌های این بخش صرفاً شبیه‌ساز نمایشی هستند (Demo Adapter) و از کلیدهای واقعی استفاده نمی‌شود؛ اتصال OpenTelemetry بخش بالا به API واقعی متصل است.',
            'Cards in this section operate as isolated Demo Adapters in the frontend — the OpenTelemetry section above targets the live backend OTLP API.'
          )}
        />
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {orgInts.map((it) => (
            <div key={it.id} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">{it.provider} · {it.moduleId}</span>
                <StatusBadge label={it.status.toUpperCase()} tone={toneFromSeverity(it.status)} dot />
              </div>
              <h3 className="text-sm font-extrabold">{it.name}</h3>
              <p className="text-xs text-[var(--text-secondary)]">{it.notes[lang]}</p>
              <p className="font-mono text-[10px] text-[var(--text-muted)]">{it.endpointMasked} · {it.eventsPerMin} evt/min</p>
              {canManageIntegrations && (
                <button
                  type="button"
                  onClick={() => {
                    toggleIntegrationStatus(it.id);
                    pushToast(t('وضعیت اتصال‌دهنده تغییر یافت.', 'Connector state toggled.'), 'info');
                  }}
                  className="px-3.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold cursor-pointer"
                >
                  {it.status === 'connected_demo' ? t('قطع اتصال دمو', 'Disconnect') : t('اتصال مجدد دمو', 'Reconnect')}
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

export const OrgTeamsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations, departments, teams, createTeam } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgDepts = departments.filter((d) => d.organizationId === org.id);
  const orgTeams = teams.filter((tm) => tm.organizationId === org.id);
  const [newTeam, setNewTeam] = useState('');

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('ساختار سازمانی', 'Organization Structure')}
        title={t('دپارتمان‌ها و تیم‌های عملیاتی', 'Departments & Teams')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgTeamsPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      {!isDemoOrg && (
        <DemoNotice
          text={t(
            'مدیریت تیم‌ها و دپارتمان‌ها در این تب برای ارزیابی دمو پیاده‌سازی شده است.',
            'Departments and teams management in this tab runs against the browser demo sandbox.'
          )}
        />
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">{t('دپارتمان‌ها', 'Departments')}</h3>
          {orgDepts.map((d) => (
            <div key={d.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs">
              <p className="font-bold">{d.name[lang]}</p>
              <p className="text-[var(--text-secondary)]">{d.description[lang]}</p>
            </div>
          ))}
        </div>

        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <h3 className="text-sm font-extrabold">{t('تیم‌ها و محدوده ماژول‌ها', 'Teams & Module Scopes')}</h3>
          {orgTeams.map((tm) => (
            <div key={tm.id} className="p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs space-y-1">
              <div className="flex justify-between font-bold">
                <span>{tm.name[lang]}</span>
                <span className="font-mono text-[10px] text-[var(--text-muted)]">{tm.onCallSchedule}</span>
              </div>
              <p className="font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                Modules: {tm.allowedModules.join(', ')}
              </p>
            </div>
          ))}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!newTeam.trim()) return;
              createTeam({
                organizationId: org.id,
                departmentId: orgDepts[0]?.id || 'dept-eng',
                name: { fa: newTeam, en: newTeam },
                allowedModules: ['software'],
                memberIds: [],
                onCallSchedule: 'Rotation TBD',
              });
              setNewTeam('');
              pushToast(t('تیم جدید ایجاد شد.', 'Team created.'), 'success');
            }}
            className="flex gap-2 pt-2"
          >
            <input
              value={newTeam}
              onChange={(e) => setNewTeam(e.target.value)}
              placeholder={t('نام تیم جدید...', 'New team name...')}
              className="flex-1 px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
            />
            <button type="submit" className="px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-bold cursor-pointer">
              {t('افزودن', 'Add')}
            </button>
          </form>
        </div>
      </div>
        </>
      )}
    </div>
  );
};

export const OrgMembersPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t, pushToast } = useUiPreferences();
  const { currentAccount, can, apiBearerToken } = useAuthSession();
  const { organizations, members, invitations, inviteMember, updateMemberRole } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgMembers = members.filter((m) => m.organizationId === org.id);
  const orgInvites = invitations.filter((i) => i.organizationId === org.id);

  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<UserRole>('software_operator');

  const handleInvite = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail.includes('@')) return;
    inviteMember(org.id, inviteEmail, inviteRole, undefined, currentAccount?.name || 'Org Admin');
    setInviteEmail('');
    pushToast(t('دعوت‌نامه ثبت شد.', 'Invitation created.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('هویت و اعضا', 'Identity & Access')}
        title={t('اعضای سازمان و دعوت‌نامه‌ها', 'Members & Invitations')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgMembersPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      {!isDemoOrg && (
        <DemoNotice
          text={t(
            'فهرست اعضا و دعوت‌نامه‌های این تب برای حالت دمو است.',
            'Member invitations in this tab run against the browser demo sandbox.'
          )}
        />
      )}

      {can('org:manage_members', org) && (
        <form onSubmit={handleInvite} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap gap-2 items-center text-xs">
          <input
            type="email"
            value={inviteEmail}
            onChange={(e) => setInviteEmail(e.target.value)}
            placeholder="engineer@company.demo"
            className="flex-1 min-w-[200px] px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
          />
          <select
            value={inviteRole}
            onChange={(e) => setInviteRole(e.target.value as UserRole)}
            className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-bold"
          >
            <option value="org_admin">org_admin</option>
            <option value="privacy_reviewer">privacy_reviewer</option>
            <option value="software_operator">software_operator</option>
            <option value="infra_operator">infra_operator</option>
            <option value="database_operator">database_operator</option>
            <option value="network_operator">network_operator</option>
            <option value="security_operator">security_operator</option>
            <option value="storage_operator">storage_operator</option>
            <option value="viewer">viewer</option>
          </select>
          <button type="submit" className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
            {t('ارسال دعوت‌نامه (دمو)', 'Invite Member')}
          </button>
        </form>
      )}

      <div className="space-y-2.5">
        {orgMembers.map((m) => (
          <div key={m.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-3">
              <span className="w-9 h-9 rounded-xl bg-emerald-600 text-white font-mono font-bold flex items-center justify-center">
                {m.avatar}
              </span>
              <div>
                <p className="font-bold">{m.name} <span className="font-mono text-[10px] text-[var(--text-muted)]">({m.email})</span></p>
                <p className="text-[11px] font-mono text-[var(--text-secondary)]">Modules: {m.allowedModules.join(', ')}</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <StatusBadge label={m.status.toUpperCase()} tone={toneFromSeverity(m.status)} />
              <select
                value={m.role}
                disabled={!can('org:manage_roles', org)}
                onChange={(e) => updateMemberRole(m.id, e.target.value as UserRole)}
                className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11px]"
              >
                <option value="org_owner">org_owner</option>
                <option value="org_admin">org_admin</option>
                <option value="privacy_reviewer">privacy_reviewer</option>
                <option value="software_operator">software_operator</option>
                <option value="infra_operator">infra_operator</option>
                <option value="database_operator">database_operator</option>
                <option value="network_operator">network_operator</option>
                <option value="security_operator">security_operator</option>
                <option value="storage_operator">storage_operator</option>
                <option value="viewer">viewer</option>
              </select>
            </div>
          </div>
        ))}
      </div>

      {orgInvites.length > 0 && (
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2 text-xs">
          <h3 className="font-extrabold">{t('دعوت‌نامه‌های در انتظار', 'Pending Invitations')}</h3>
          {orgInvites.map((inv) => (
            <div key={inv.id} className="flex justify-between font-mono text-[11px]">
              <span>{inv.email} ({inv.role})</span>
              <span className="text-amber-600">{inv.status}</span>
            </div>
          ))}
        </div>
      )}
        </>
      )}
    </div>
  );
};

export const OrgRolesPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations } = usePlatformStore();
  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const matrix = [
    { role: 'org_owner / org_admin', modules: 'All 6 Modules', approvePrivacy: true, billing: true },
    { role: 'privacy_reviewer', modules: 'security + Artifacts', approvePrivacy: true, billing: false },
    { role: 'security_operator', modules: 'security ONLY', approvePrivacy: false, billing: false },
    { role: 'infra_operator', modules: 'infrastructure ONLY', approvePrivacy: false, billing: false },
    { role: 'database_operator', modules: 'database, storage_backup', approvePrivacy: false, billing: false },
    { role: 'viewer', modules: 'Read-only Overview', approvePrivacy: false, billing: false },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('ماتریس دسترسی', 'RBAC Matrix')}
        title={t('نقش‌ها و ماتریس مجوزهای سازمان', 'Organization Roles & Permissions Matrix')}
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgRolesPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {matrix.map((row) => (
            <div key={row.role} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs space-y-2">
              <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">{row.role}</span>
              <p>{t('محدوده ماژول‌ها:', 'Module Scope:')} <span className="font-mono">{row.modules}</span></p>
              <div className="flex gap-2">
                <StatusBadge label={row.approvePrivacy ? 'CAN APPROVE SANITIZATION' : 'CANNOT APPROVE SANITIZATION'} tone={row.approvePrivacy ? 'success' : 'neutral'} />
                <StatusBadge label={row.billing ? 'BILLING ADMIN' : 'NO BILLING'} tone={row.billing ? 'info' : 'neutral'} />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export const OrgAnalyticsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { incidents, knowledgeArticles, organizations } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgIncidents = incidents.filter((i) => i.organizationId === org.id);
  const resolvedCount = orgIncidents.filter(
    (i) => i.status === 'RESOLVED' || i.status === 'CLOSED'
  ).length;
  const avgMttrMinutes = useMemo(() => {
    const samples = orgIncidents
      .filter((i) => i.status === 'RESOLVED' || i.status === 'CLOSED')
      .map((i) => {
        const start = Date.parse(i.createdAt);
        const end = Date.parse(i.updatedAt);
        return Number.isFinite(start) && Number.isFinite(end) && end >= start
          ? Math.round((end - start) / 60000)
          : null;
      })
      .filter((v): v is number => v !== null);
    if (samples.length === 0) return null;
    return Math.round(samples.reduce((acc, n) => acc + n, 0) / samples.length);
  }, [orgIncidents]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('هوش عملیاتی و تحلیل', 'Operational Intelligence')}
        title={t('تحلیل عملکرد و سلامت رخدادها', 'Incident Analytics & Operational Intelligence')}
        subtitle={t(
          'شاخص‌های قطعی MTTA/MTTR، روند رخدادها، سرویس‌های پراثر، الگوهای تکرارشونده و بهره‌گیری از پایگاه دانش.',
          'Deterministic MTTA/MTTR metrics, trend series, 6-module distribution, top impacted services, and incident learning coverage.'
        )}
      />

      <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)]">
        <button
          type="button"
          onClick={() => setDataSourceMode('api')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'api'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('API زنده بکند', 'Live Backend API')}
        </button>
        <button
          type="button"
          onClick={() => setDataSourceMode('demo')}
          className={`px-3 py-1 rounded-md text-xs font-bold whitespace-nowrap shrink-0 cursor-pointer ${
            dataSourceMode === 'demo'
              ? 'bg-emerald-600 text-white'
              : 'text-[var(--text-secondary)]'
          }`}
        >
          {t('دموی تعاملی', 'Demo Sandbox')}
        </button>
      </div>

      {dataSourceMode === 'api' ? (
        <LiveOrgAnalyticsDashboard
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          <DemoNotice
            text={t(
              'این نما از داده‌های دمو درون مرورگر محاسبه می‌شود. برای تحلیل واقعی از API زنده استفاده کنید.',
              'Interactive Demo Sandbox summary computed from in-browser sample incidents. Switch to Live Backend API for real organizational analytics.'
            )}
          />
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="text-xs text-[var(--text-secondary)]">{t('کل رخدادهای ثبت‌شده', 'Total Org Incidents')}</span>
              <p className="text-3xl font-mono font-extrabold mt-1 tabular-nums">{orgIncidents.length}</p>
            </div>
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="text-xs text-[var(--text-secondary)]">{t('میانگین MTTR', 'Mean MTTR')}</span>
              <p className="text-3xl font-mono font-extrabold text-emerald-600 mt-1 tabular-nums">
                {avgMttrMinutes !== null ? `${avgMttrMinutes}m` : '—'}
              </p>
            </div>
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="text-xs text-[var(--text-secondary)]">{t('نرخ رفع', 'Resolved Share')}</span>
              <p className="text-3xl font-mono font-extrabold mt-1 tabular-nums">
                {orgIncidents.length > 0 ? Math.round((resolvedCount / orgIncidents.length) * 100) : 0}%
              </p>
            </div>
            <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
              <span className="text-xs text-[var(--text-secondary)]">{t('مقالات دانش ذخیره‌شده', 'Runbooks Archived')}</span>
              <p className="text-3xl font-mono font-extrabold text-emerald-600 mt-1 tabular-nums">
                {knowledgeArticles.filter((k) => k.organizationId === org.id).length}
              </p>
            </div>
          </div>

          <div className="p-5 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <h3 className="text-sm font-extrabold">{t('توزیع رخدادها در ۶ ماژول', 'Incident Distribution by 6 Modules')}</h3>
            <div className="space-y-2">
              {CANONICAL_MODULES.map((m) => {
                const count = orgIncidents.filter((i) => i.moduleId === m.id).length;
                const pct = orgIncidents.length > 0 ? Math.round((count / orgIncidents.length) * 100) : 0;
                return (
                  <div key={m.id} className="space-y-1 text-xs">
                    <div className="flex justify-between">
                      <span>{m.shortTitle[lang]}</span>
                      <span className="font-mono tabular-nums">{count} ({pct}%)</span>
                    </div>
                    <div className="h-2 rounded-full bg-[var(--bg-surface)] overflow-hidden">
                      <div className="h-full bg-emerald-500" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </>
      )}
    </div>
  );
};

interface LiveInboxEntry {
  id: string;
  category: 'alert' | 'incident' | 'support' | 'collaboration';
  severity: string;
  title: string;
  body: string;
  timestamp: string;
  to: string;
}

const LiveOrgNotificationsInbox: React.FC<{
  orgSlug: string;
  onSwitchToDemo: () => void;
}> = ({ orgSlug, onSwitchToDemo }) => {
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();

  const clientOptions = useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [alerts, setAlerts] = useState<AlertDto[]>([]);
  const [incidents, setIncidents] = useState<IncidentDto[]>([]);
  const [supportSessions, setSupportSessions] = useState<SupportAccessSessionDto[]>([]);
  const [collaborations, setCollaborations] = useState<CollaborationRequestOrgDto[]>([]);
  const [dismissedIds, setDismissedIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const fetchInbox = useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    const ignoreForbidden = <T,>(fallback: T) => (err: unknown): T => {
      const status =
        typeof err === 'object' &&
        err !== null &&
        'status' in err &&
        typeof (err as { status: unknown }).status === 'number'
          ? (err as { status: number }).status
          : null;
      if (status === 401) throw err;
      if (status === 403) return fallback;
      throw err;
    };

    try {
      const [alertList, incRes, supportList, collabList] = await Promise.all([
        listAlerts(orgSlug, {}, clientOptions).catch(ignoreForbidden<AlertDto[]>([])),
        listIncidents(orgSlug, { page_size: 25 }, clientOptions).catch(
          ignoreForbidden({ count: 0, next: null, previous: null, results: [] })
        ),
        listOrgSupportSessions(orgSlug, clientOptions).catch(
          ignoreForbidden<SupportAccessSessionDto[]>([])
        ),
        listOrganizationCollaborations(orgSlug, {}, clientOptions).catch(
          ignoreForbidden<CollaborationRequestOrgDto[]>([])
        ),
      ]);
      setAlerts(alertList);
      setIncidents(incRes.results);
      setSupportSessions(supportList);
      setCollaborations(collabList);
    } catch (err) {
      const status =
        typeof err === 'object' &&
        err !== null &&
        'status' in err &&
        typeof (err as { status: unknown }).status === 'number'
          ? (err as { status: number }).status
          : null;
      setErrorStatus(status);
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void fetchInbox();
  }, [fetchInbox]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={fetchInbox}
        onRetry={fetchInbox}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  const entries: LiveInboxEntry[] = [];

  alerts
    .filter((a) => a.status === 'open' || a.status === 'reopened')
    .forEach((a) => {
      entries.push({
        id: `alert-${a.id}`,
        category: 'alert',
        severity: a.severity,
        title: `${a.title} (${a.status.toUpperCase()})`,
        body: `${a.service_slug} · ${a.monitoring_module} · ×${a.occurrence_count} occurrences`,
        timestamp: a.last_detected_at,
        to: `/org/${orgSlug}/alerts`,
      });
    });

  incidents
    .filter((i) => i.status !== 'resolved' && i.status !== 'closed')
    .forEach((i) => {
      entries.push({
        id: `inc-${i.id}`,
        category: 'incident',
        severity: i.severity,
        title: `${i.title} [${i.status.toUpperCase()}]`,
        body: `${i.service_name} · ${i.monitoring_module}${i.assigned_to_email ? ` · ${i.assigned_to_email}` : ' · Unassigned'}`,
        timestamp: i.updated_at,
        to: `/org/${orgSlug}/incidents/${i.id}`,
      });
    });

  supportSessions
    .filter((s) => s.status === 'requested')
    .forEach((s) => {
      entries.push({
        id: `sup-${s.id}`,
        category: 'support',
        severity: 'warning',
        title: `Platform Support Consent Request from ${s.requested_by_email}`,
        body: s.reason || s.scope_summary,
        timestamp: s.created_at,
        to: `/org/${orgSlug}/settings`,
      });
    });

  collaborations
    .filter(
      (c) =>
        c.resolution_status === 'submitted' ||
        ((c.proposal_count ?? 0) > 0 && !c.selected_expert)
    )
    .forEach((c) => {
      entries.push({
        id: `collab-${c.id}`,
        category: 'collaboration',
        severity: 'info',
        title:
          c.resolution_status === 'submitted'
            ? `Resolution awaiting review: ${c.title}`
            : `${c.proposal_count ?? 0} Expert Proposal(s) received: ${c.title}`,
        body: `${c.service_name} · ${c.status}`,
        timestamp: c.updated_at,
        to:
          c.resolution_status === 'submitted'
            ? `/org/${orgSlug}/collaboration`
            : `/org/${orgSlug}/expert-requests`,
      });
    });

  entries.sort((a, b) => (a.timestamp < b.timestamp ? 1 : -1));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-mono text-[var(--text-muted)] tabular-nums">
          {entries.length} {t('مورد نیازمند توجه عملیاتی', 'active operational inbox items')}
        </span>
        <button
          type="button"
          onClick={() => void fetchInbox()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>{t('بروزرسانی', 'Refresh')}</span>
        </button>
      </div>

      {loading ? (
        <div className="space-y-2">
          {[1, 2, 3].map((idx) => (
            <div key={idx} className="h-16 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] animate-pulse" />
          ))}
        </div>
      ) : entries.length === 0 ? (
        <EmptyState
          icon={Bell}
          title={t('صندوق عملیات سازمان پاک است', 'Operational Inbox Clear')}
          description={t(
            'هشدار باز، رخداد فعال، درخواست پشتیبانی معلق یا پروپوزال در انتظار بررسی وجود ندارد.',
            'No open alerts, active incidents, pending support consent requests, or expert actions require attention.'
          )}
        />
      ) : (
        <div className="space-y-2.5">
          {entries.map((entry) => {
            const acknowledged = dismissedIds.includes(entry.id);
            return (
              <div
                key={entry.id}
                className={`p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs ${
                  acknowledged ? 'opacity-60' : ''
                }`}
              >
                <div className="space-y-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge label={entry.category.toUpperCase()} tone={toneFromSeverity(entry.severity)} />
                    <span className="font-mono text-[10px] text-[var(--text-muted)] tabular-nums">{entry.timestamp}</span>
                  </div>
                  <Link to={entry.to} className="font-bold hover:text-emerald-600 dark:hover:text-emerald-400 block">
                    {entry.title}
                  </Link>
                  <p className="text-[var(--text-secondary)]">{entry.body}</p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Link
                    to={entry.to}
                    className="px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-[11px] font-bold"
                  >
                    {t('بررسی', 'Inspect')}
                  </Link>
                  {!acknowledged && (
                    <button
                      type="button"
                      onClick={() => setDismissedIds((prev) => [...prev, entry.id])}
                      className="px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] text-[11px] font-bold cursor-pointer"
                    >
                      {t('خوانده شد', 'Mark Read')}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export const OrgNotificationsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations, notifications, markNotificationRead } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const effectiveOrgSlug = orgSlug || org.slug;
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const list = notifications.filter((n) => n.recipientScope === 'organization' && n.organizationId === org.id);

  return (
    <div className="space-y-6">
      <PageHeader eyebrow="INBOX" title={t('مرکز اعلان‌های سازمان', 'Organization Notifications')} />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgNotificationsInbox
          orgSlug={effectiveOrgSlug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          {!isDemoOrg && (
            <DemoNotice
              text={t(
                'اعلان‌های این بخش از داده‌های شبیه‌سازی دمو خوانده می‌شوند.',
                'Notification inbox entries in this screen reflect isolated browser demo events.'
              )}
            />
          )}
          <div className="space-y-2.5">
            {list.map((n) => (
              <div key={n.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-center justify-between gap-3 text-xs">
                <div>
                  <p className="font-bold">{n.title[lang]}</p>
                  <p className="text-[var(--text-secondary)]">{n.body[lang]}</p>
                  <span className="font-mono text-[10px] text-[var(--text-muted)]">{n.createdAt}</span>
                </div>
                {!n.read && (
                  <button
                    type="button"
                    onClick={() => markNotificationRead(n.id)}
                    className="px-3 py-1.5 rounded-xl bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                  >
                    {t('خوانده شد', 'Mark Read')}
                  </button>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

export const OrgSettingsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t, pushToast } = useUiPreferences();
  const { can, apiBearerToken } = useAuthSession();
  const { organizations, updateOrganizationSettings } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [retention, setRetention] = useState(org.retentionDays);

  return (
    <div className="space-y-6">
      <PageHeader eyebrow="TENANT CONFIGURATION" title={t('تنظیمات سازمان و حریم خصوصی', 'Organization Settings')} />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgSettingsPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      {!isDemoOrg && (
        <DemoNotice
          text={t(
            'تغییر تنظیمات نگهداری و حریم خصوصی در این تب فقط در حالت دمو ذخیره می‌شود.',
            'Organization retention and sharing preferences in this tab are stored locally in demo mode.'
          )}
        />
      )}
      <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 max-w-xl text-xs">
        <label className="space-y-1 block">
          <span className="font-bold">{t('دوره نگهداری رویدادها (روز)', 'Telemetry Retention Days')}</span>
          <input
            type="number"
            value={retention}
            disabled={!can('org:manage_settings', org)}
            onChange={(e) => setRetention(Number(e.target.value))}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
          />
        </label>
        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={org.requireDualApprovalForSharing}
            disabled={!can('org:manage_settings', org)}
            onChange={(e) => updateOrganizationSettings(org.id, { requireDualApprovalForSharing: e.target.checked })}
          />
          <span>{t('الزام تایید مدیر یا بازبین حریم خصوصی پیش از اشتراک خارجی', 'Require explicit approval gate before external sharing')}</span>
        </label>
        {can('org:manage_settings', org) && (
          <button
            type="button"
            onClick={() => {
              updateOrganizationSettings(org.id, { retentionDays: retention });
              pushToast(t('تنظیمات سازمان ذخیره شد.', 'Settings saved.'), 'success');
            }}
            className="px-4 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer"
          >
            {t('ذخیره تنظیمات', 'Save Settings')}
          </button>
        )}
      </div>
        </>
      )}
    </div>
  );
};

export const OrgBillingPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t, pushToast } = useUiPreferences();
  const { can, apiBearerToken } = useAuthSession();
  const { organizations, invoices, updateOrganizationSettings } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const orgInvoices = invoices.filter((i) => i.organizationId === org.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="USAGE & GOVERNANCE"
        title={t('مصرف، سهمیه و حاکمیت سازمان', 'Organization Usage & Governance')}
        actions={
          dataSourceMode === 'demo' ? (
            <StatusBadge label={t('محیط دمو صورتحساب', 'Demo Billing Sandbox')} tone="neutral" />
          ) : undefined
        }
      />
      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgUsageGovernancePanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          <DemoNotice
            text={t(
              'مدل اشتراک و صورتحساب در این تب صرفاً نمایشی است و تغییر طرح فقط دسترسی قابلیت‌های محیط دمو را شبیه‌سازی می‌کند.',
              'Simulated subscription controls — changing plan tiers updates demo feature entitlements without real payments.'
            )}
          />
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-xs">
            <div>
              <span className="text-[var(--text-muted)]">{t('طرح فعلی سازمان:', 'Active Plan Tier:')}</span>
              <p className="text-xl font-mono font-extrabold uppercase text-emerald-600 dark:text-emerald-400">
                {org.planTier}
              </p>
            </div>
            {can('org:manage_billing', org) && (
              <div className="flex gap-2">
                {(['starter', 'growth', 'enterprise'] as const).map((tier) => (
                  <button
                    key={tier}
                    type="button"
                    onClick={() => {
                      updateOrganizationSettings(org.id, { planTier: tier });
                      pushToast(t(`طرح دمو به ${tier} تغییر یافت.`, `Switched demo tier to ${tier}.`), 'success');
                    }}
                    className={`px-3 py-1.5 rounded-xl border font-bold uppercase cursor-pointer ${
                      org.planTier === tier
                        ? 'bg-emerald-600 text-white border-emerald-600'
                        : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                    }`}
                  >
                    {tier}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-2 text-xs">
            {orgInvoices.map((inv) => (
              <div
                key={inv.id}
                className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex justify-between"
              >
                <span className="font-mono font-bold">
                  {inv.period} · {inv.planName}
                </span>
                <span className="font-mono text-emerald-600">
                  {inv.amount} · {inv.status}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

export const OrgAuditLogsPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { organizations, auditEvents } = usePlatformStore();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const demoOrgAuditEvents = auditEvents.filter(
    (ev) => ev.organizationId === org.id || (!ev.organizationId && ev.environment === 'organization')
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('امنیت و ممیزی', 'Security & Governance')}
        title={t('گزارش ممیزی و رویدادهای مجوز سازمان', 'Organization Audit Logs')}
        subtitle={t(
          'بررسی، فیلتر و جستجوی رویدادهای غیرقابل تغییر مجوز دسترسی، تغییرات نقش و سیاست‌های حاکمیتی سازمان.',
          'Inspect, filter, and search immutable authorization, role-assignment, and governance audit records for this organization.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgAuditLogsPanel
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
          <DemoNotice
            text={t(
              'رویدادهای این بخش از داده‌های شبیه‌سازی دمو خوانده می‌شوند و بازتاب‌دهنده لاگ واقعی سرور نیستند.',
              'Entries in this tab reflect isolated browser Demo Sandbox audit events.'
            )}
          />
          {demoOrgAuditEvents.length === 0 ? (
            <EmptyState
              title={t('رویداد دمویی ثبت نشده است', 'No Demo Audit Events')}
              description={t(
                'در حالت دمو رویداد ممیزی برای این سازمان ثبت نشده است.',
                'No simulated audit events exist for this demo organization yet.'
              )}
            />
          ) : (
            <div className="space-y-2 text-xs">
              {demoOrgAuditEvents.map((ev) => (
                <div
                  key={ev.id}
                  className="p-4 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={ev.severity.toUpperCase()}
                        tone={ev.severity === 'security' ? 'critical' : ev.severity === 'warning' ? 'warning' : 'info'}
                        mono
                      />
                      <span className="font-mono font-bold">{ev.action}</span>
                      <span className="font-mono text-[11px] text-[var(--text-muted)]">
                        · {ev.target}
                      </span>
                    </div>
                    <p className="text-[var(--text-secondary)]">{ev.detail}</p>
                  </div>
                  <div className="text-[11px] font-mono text-[var(--text-muted)] shrink-0">
                    {ev.actorName} · {ev.timestamp}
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

