/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedOrg } from '../../hooks/useResolvedWorkspace';
import { listIncidents, type IncidentDto } from '../../services/incidentApiService';
import {
  createOpenTelemetryIntegration,
  listOrganizationServices,
  listServiceEnvironments,
  listServiceIntegrations,
  type ApiEnvironmentSummary,
  type ApiServiceSummary,
  type IntegrationCredentialSecretEnvelopeDto,
  type ServiceIntegrationDto,
} from '../../services/otelApiService';
import {
  activateOrgMonitoringModule,
  assignServiceMonitoringModule,
  createAlertRule,
  createEnvironment,
  createService,
  listAlertRules,
  listAlerts,
  listOrgMonitoringModules,
  OperationsApiError,
  type AlertDto,
  type AlertRuleDto,
  type CanonicalModuleStatusDto,
} from '../../services/operationsApiService';
import {
  listOrganizationCollaborations,
  type CollaborationRequestOrgDto,
} from '../../services/collaborationApiService';
import {
  getOrganizationAnalyticsOverview,
  type AnalyticsOverviewDto,
} from '../../services/analyticsApiService';
import {
  createDepartment,
  createTeam,
  getOrganizationDetail,
  GovernanceApiError,
  listOrganizationMembers,
  listTeams,
  updateOrganizationProfile,
  type OrganizationDetailDto,
  type TeamDto,
} from '../../services/governanceApiService';
import { DataModeToggle, LiveBackendErrorGate } from '../../components/common/LiveBackendControls';
import { CANONICAL_MODULES, getModuleMeta } from '../../demo/modulesMeta';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { StepWizard } from '../../components/ui/StepWizard';
import { MonitoringModuleId } from '../../types';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Copy,
  Plug,
  Server,
  ShieldCheck,
  UserPlus,
} from 'lucide-react';

export const OrgOverviewPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t } = useUiPreferences();
  const { canEnterModule, apiBearerToken } = useAuthSession();
  const {
    services,
    incidents,
    alerts,
    artifacts,
    expertRequests,
    proposals,
    resolutionReports,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const base = `/org/${org.slug}`;

  const [liveIncidents, setLiveIncidents] = useState<IncidentDto[]>([]);
  const [liveServices, setLiveServices] = useState<ApiServiceSummary[]>([]);
  const [liveIntegrations, setLiveIntegrations] = useState<ServiceIntegrationDto[]>([]);
  const [liveAlerts, setLiveAlerts] = useState<AlertDto[]>([]);
  const [liveCollabs, setLiveCollabs] = useState<CollaborationRequestOrgDto[]>([]);
  const [liveAnalytics, setLiveAnalytics] = useState<AnalyticsOverviewDto | null>(null);
  const [liveLoading, setLiveLoading] = useState<boolean>(!isDemoOrg);
  const [liveErrorStatus, setLiveErrorStatus] = useState<number | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [liveReloadSeq, setLiveReloadSeq] = useState<number>(0);

  useEffect(() => {
    if (isDemoOrg) return;
    let cancelled = false;
    setLiveLoading(true);
    setLiveErrorStatus(null);
    setLiveError(null);
    const opts = { bearerToken: apiBearerToken.trim() || undefined };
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
    const ignoreOptionalWidgetError = <T,>(fallback: T) => (err: unknown): T => {
      const status =
        typeof err === 'object' &&
        err !== null &&
        'status' in err &&
        typeof (err as { status: unknown }).status === 'number'
          ? (err as { status: number }).status
          : null;
      if (status === 401) throw err;
      return fallback;
    };

    Promise.all([
      listIncidents(org.slug, { page_size: 10 }, opts).catch(
        ignoreForbidden({ count: 0, next: null, previous: null, results: [] })
      ),
      listOrganizationServices(org.slug, opts).catch(ignoreForbidden<ApiServiceSummary[]>([])),
      listServiceIntegrations(org.slug, {}, opts).catch(
        ignoreForbidden<ServiceIntegrationDto[]>([])
      ),
      listAlerts(org.slug, {}, opts).catch(ignoreOptionalWidgetError<AlertDto[]>([])),
      listOrganizationCollaborations(org.slug, {}, opts).catch(
        ignoreOptionalWidgetError<CollaborationRequestOrgDto[]>([])
      ),
      getOrganizationAnalyticsOverview(org.slug, { range: '30d' }, opts).catch(
        ignoreOptionalWidgetError<AnalyticsOverviewDto | null>(null)
      ),
    ])
      .then(([incRes, svcRes, intRes, alertRes, collabRes, analyticsRes]) => {
        if (cancelled) return;
        setLiveIncidents(incRes.results);
        setLiveServices(svcRes);
        setLiveIntegrations(intRes);
        setLiveAlerts(alertRes);
        setLiveCollabs(collabRes);
        setLiveAnalytics(analyticsRes);
      })
      .catch((err) => {
        if (!cancelled) {
          const status =
            typeof err === 'object' &&
            err !== null &&
            'status' in err &&
            typeof (err as { status: unknown }).status === 'number'
              ? (err as { status: number }).status
              : null;
          setLiveErrorStatus(status);
          setLiveError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLiveLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isDemoOrg, org.slug, apiBearerToken, liveReloadSeq]);

  if (!isDemoOrg) {
    const activeLiveIncidents = liveIncidents.filter(
      (i) => i.status !== 'resolved' && i.status !== 'closed'
    );
    const criticalLiveIncidents = activeLiveIncidents.filter((i) => i.severity === 'critical');
    const openLiveAlerts = liveAlerts.filter((a) => a.status === 'open' || a.status === 'reopened');
    const activeLiveCollabs = liveCollabs.filter(
      (c) => !['completed', 'cancelled', 'rejected', 'expired'].includes(c.status)
    );
    const mttrLabel =
      liveAnalytics?.summary?.mttr_seconds != null
        ? liveAnalytics.summary.mttr_seconds >= 3600
          ? `${(liveAnalytics.summary.mttr_seconds / 3600).toFixed(1)}h`
          : `${Math.round(liveAnalytics.summary.mttr_seconds / 60)}m`
        : '—';

    return (
      <div className="space-y-6">
        <PageHeader
          eyebrow={`${org.industry[lang]} · LIVE BACKEND`}
          title={org.name[lang]}
          subtitle={t(
            'نمای کلی زنده سازمان متصل به API بکند: رخدادهای فعال، هشدارها، همکاری متخصصان و شاخص‌های تحلیلی.',
            'Live Backend operational overview: active incidents, open alerts, collaborations, and resolution analytics.'
          )}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <Link
                to={`${base}/onboarding`}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-xs font-bold"
              >
                <span>{t('ویزارد راه‌اندازی', 'Setup Wizard')}</span>
              </Link>
              <Link
                to={`${base}/incidents`}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold"
              >
                <AlertTriangle className="w-3.5 h-3.5" />
                <span>{t('کنسول زنده رخدادها', 'Live Incidents Console')}</span>
              </Link>
            </div>
          }
        />

        {liveError && (
          <LiveBackendErrorGate
            errorStatus={liveErrorStatus}
            errorMessage={liveError}
            onAuthenticated={() => setLiveReloadSeq((n) => n + 1)}
            onRetry={() => setLiveReloadSeq((n) => n + 1)}
          />
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <Link
            to={`${base}/incidents`}
            className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
          >
            <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
              {t('رخدادهای فعال بکند', 'Live Active Incidents')}
            </span>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-2xl font-mono font-extrabold tabular-nums text-emerald-600">
                {liveLoading ? '...' : activeLiveIncidents.length}
              </span>
              <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                {criticalLiveIncidents.length} {t('بحرانی', 'critical')}
              </span>
            </div>
          </Link>

          <Link
            to={`${base}/alerts`}
            className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
          >
            <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
              {t('هشدارهای باز', 'Open Live Alerts')}
            </span>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-2xl font-mono font-extrabold tabular-nums">
                {liveLoading ? '...' : openLiveAlerts.length}
              </span>
              <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
                {liveAlerts.length} {t('کل هشدارها', 'total')}
              </span>
            </div>
          </Link>

          <Link
            to={`${base}/analytics`}
            className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
          >
            <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
              {t('نرخ حل و MTTR (۳۰ روز)', 'Resolution & MTTR (30d)')}
            </span>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-2xl font-mono font-extrabold tabular-nums">
                {liveLoading
                  ? '...'
                  : liveAnalytics
                  ? `${Math.round(liveAnalytics.summary.resolution_rate_pct)}%`
                  : '—'}
              </span>
              <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                MTTR {mttrLabel}
              </span>
            </div>
          </Link>

          <Link
            to={`${base}/expert-requests`}
            className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
          >
            <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
              {t('همکاری متخصص و سرویس‌ها', 'Collaborations & Services')}
            </span>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-2xl font-mono font-extrabold tabular-nums">
                {liveLoading ? '...' : activeLiveCollabs.length}
              </span>
              <span className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                {liveServices.length} svc · {liveIntegrations.length} OTel
              </span>
            </div>
          </Link>
        </div>

        <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold">{t('آخرین رخدادهای زنده بکند', 'Recent Live Incidents')}</h2>
            <Link to={`${base}/incidents`} className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
              {t('مدیریت رخدادها →', 'Open Incidents →')}
            </Link>
          </div>
          {liveLoading ? (
            <p className="text-xs text-[var(--text-muted)]">{t('در حال بارگذاری...', 'Loading live telemetry summary...')}</p>
          ) : liveIncidents.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)]">
              {t('هنوز رخدادی در بکند برای این سازمان ثبت نشده است.', 'No live incidents recorded for this organization yet.')}
            </p>
          ) : (
            <div className="space-y-2">
              {liveIncidents.slice(0, 5).map((inc) => (
                <Link
                  key={inc.id}
                  to={`${base}/incidents/${inc.id}`}
                  className="block p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-extrabold">{inc.title}</span>
                    <StatusBadge label={inc.status.toUpperCase()} tone={toneFromSeverity(inc.severity)} />
                  </div>
                  <p className="text-[11px] text-[var(--text-secondary)] mt-1">
                    {inc.service_name} · {inc.monitoring_module} · {inc.severity.toUpperCase()}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  const orgServices = services.filter((s) => s.organizationId === org.id);
  const orgIncidents = incidents.filter((i) => i.organizationId === org.id);
  const openIncidents = orgIncidents.filter((i) => !['RESOLVED', 'CLOSED'].includes(i.status));
  const criticalIncidents = openIncidents.filter((i) => i.severity === 'critical' || i.priority === 'P1');
  const servicesNeedingAttention = orgServices.filter((s) => s.health !== 'healthy');
  const orgAlerts = alerts.filter((a) => a.organizationId === org.id && !a.acknowledged);
  const pendingArtifacts = artifacts.filter(
    (a) => a.organizationId === org.id && a.approvalStatus !== 'approved'
  );
  const orgRequests = expertRequests.filter((r) => r.organizationId === org.id);
  const awaitingSelectionRequests = orgRequests.filter(
    (r) =>
      !r.selectedProposalId &&
      proposals.some((p) => p.requestId === r.id && p.status === 'submitted')
  );
  const pendingResolutionReports = resolutionReports.filter(
    (r) => r.status === 'submitted' && orgIncidents.some((i) => i.id === r.incidentId)
  );
  const totalPendingApprovals =
    pendingArtifacts.length + awaitingSelectionRequests.length + pendingResolutionReports.length;

  const getNextActionLabel = (inc: typeof orgIncidents[number]) => {
    const req = orgRequests.find((r) => r.incidentId === inc.id);
    const art = artifacts.find((a) => a.incidentId === inc.id);
    const rep = resolutionReports.find((r) => r.incidentId === inc.id && r.status === 'submitted');
    if (rep) return t('تایید گزارش حل نهایی', 'Review Resolution Report');
    if (req && !req.selectedProposalId && proposals.some((p) => p.requestId === req.id && p.status === 'submitted')) {
      return t('انتخاب پیشنهاد متخصص', 'Select Expert Proposal');
    }
    if (art && art.approvalStatus !== 'approved') return t('تایید پالایش اسرار', 'Approve Sanitization');
    if (inc.status === 'AWAITING_EXTERNAL') return t('همکاری در جریان', 'In Collaboration');
    if (inc.status === 'OPEN') return t('تایید و شروع بررسی', 'Acknowledge & Triage');
    return t('ادامه بررسی / پالایش', 'Investigate or Sanitize');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={org.industry[lang]}
        title={org.name[lang]}
        subtitle={t(
          'مرکز فرماندهی عملیات: رخدادهای فعال، سرویس‌های نیازمند توجه، موارد منتظر تایید و اقدام‌های فوری.',
          'Operational command view: active incidents, services needing attention, pending approvals, and immediate next actions.'
        )}
        actions={
          <Link
            to={`${base}/incidents`}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold"
          >
            <AlertTriangle className="w-3.5 h-3.5" />
            <span>{t('مشاهده رخدادهای فعال', 'View Active Incidents')}</span>
          </Link>
        }
      />

      {/* Resumable Onboarding Banner */}
      {!org.onboardingCompleted && (
        <div className="p-4 rounded-2xl border border-emerald-500/40 bg-emerald-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-0.5">
            <p className="text-xs font-extrabold text-emerald-800 dark:text-emerald-300">
              {t(
                `راه‌اندازی اولیه سازمان ناتمام است (گام ${org.onboardingStep} از ۶)`,
                `Organization Setup Incomplete (Step ${org.onboardingStep} of 6)`
              )}
            </p>
            <p className="text-[11px] text-[var(--text-secondary)]">
              {t('سرویس‌ها، ابزارهای پایش و قوانین حریم خصوصی را دقیقاً از همین گام ادامه دهید.', 'Resume registering services, connectors, and privacy rules right where you left off.')}
            </p>
          </div>
          <Link
            to={`${base}/onboarding`}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold whitespace-nowrap shrink-0"
          >
            <span>{t('ادامه ویزارد راه‌اندازی', 'Resume Setup')}</span>
            <ArrowRight className="w-3.5 h-3.5 rtl:rotate-180" />
          </Link>
        </div>
      )}

      {/* 4 Key Operational Questions */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <Link
          to={`${base}/incidents`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
        >
          <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
            {t('رخدادهای فعال', 'Active Incidents')}
          </span>
          <div className="flex items-baseline justify-between gap-2">
            <span className={`text-2xl font-mono font-extrabold tabular-nums ${openIncidents.length > 0 ? 'text-rose-600 dark:text-rose-400' : 'text-emerald-600'}`}>
              {openIncidents.length}
            </span>
            <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
              {criticalIncidents.length} {t('بحرانی', 'critical')}
            </span>
          </div>
        </Link>

        <Link
          to={`${base}/services`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
        >
          <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
            {t('سرویس‌های نیازمند توجه', 'Services Needing Attention')}
          </span>
          <div className="flex items-baseline justify-between gap-2">
            <span className={`text-2xl font-mono font-extrabold tabular-nums ${servicesNeedingAttention.length > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-emerald-600'}`}>
              {servicesNeedingAttention.length}
            </span>
            <span className="text-[11px] text-[var(--text-muted)] tabular-nums">
              {t('از', 'of')} {orgServices.length}
            </span>
          </div>
        </Link>

        <Link
          to={`${base}/alerts`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
        >
          <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
            {t('هشدارهای باز', 'Unacknowledged Alerts')}
          </span>
          <div className="flex items-baseline justify-between gap-2">
            <span className={`text-2xl font-mono font-extrabold tabular-nums ${orgAlerts.length > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-emerald-600'}`}>
              {orgAlerts.length}
            </span>
            <span className="text-[11px] text-[var(--text-muted)]">
              {t('نیازمند بررسی', 'needs triage')}
            </span>
          </div>
        </Link>

        <Link
          to={`${base}/expert-requests`}
          className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
        >
          <span className="text-[11px] font-semibold text-[var(--text-secondary)] block">
            {t('در انتظار تایید / انتخاب', 'Awaiting Approval / Help')}
          </span>
          <div className="flex items-baseline justify-between gap-2">
            <span className={`text-2xl font-mono font-extrabold tabular-nums ${totalPendingApprovals > 0 ? 'text-sky-600 dark:text-sky-400' : 'text-emerald-600'}`}>
              {totalPendingApprovals}
            </span>
            <span className="text-[11px] text-[var(--text-muted)]">
              {t('اقدام انسانی', 'items pending')}
            </span>
          </div>
        </Link>
      </div>

      {/* Clear Next Actions Strip */}
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs font-extrabold text-[var(--text-primary)]">
          {t('دسترسی سریع به اقدامات بعدی:', 'Recommended Next Actions')}
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to={`${base}/incidents`}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-xs font-bold whitespace-nowrap"
          >
            <AlertTriangle className="w-3.5 h-3.5 text-rose-500" />
            <span>{t('بررسی رخدادها', 'View Active Incidents')}</span>
          </Link>
          <Link
            to={`${base}/integrations`}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-xs font-bold whitespace-nowrap"
          >
            <Plug className="w-3.5 h-3.5 text-emerald-500" />
            <span>{t('اتصال ابزار پایش', 'Connect an Integration')}</span>
          </Link>
          <Link
            to={`${base}/services`}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 text-xs font-bold whitespace-nowrap"
          >
            <Building2 className="w-3.5 h-3.5 text-sky-500" />
            <span>{t('ثبت سرویس جدید', 'Register a Service')}</span>
          </Link>
          <Link
            to={`${base}/expert-requests`}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap"
          >
            <UserPlus className="w-3.5 h-3.5" />
            <span>{t('درخواست متخصص', 'Request an Expert')}</span>
          </Link>
        </div>
      </div>

      {/* Main Split: Active Incidents Requiring Action + Approvals & Attention Queue */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-7 p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-500" />
              <span>{t('رخدادهای فعال و اقدام بعدی', 'Active Incidents & Next Actions')}</span>
            </h2>
            <Link to={`${base}/incidents`} className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
              {t('همه رخدادها →', 'All Incidents →')}
            </Link>
          </div>
          <div className="space-y-2">
            {openIncidents.length === 0 ? (
              <p className="text-xs text-[var(--text-muted)] py-4">
                {t('هیچ رخداد بازی وجود ندارد.', 'No open incidents at the moment.')}
              </p>
            ) : (
              openIncidents.slice(0, 4).map((inc) => (
                <Link
                  key={inc.id}
                  to={`${base}/incidents/${inc.id}`}
                  className="block p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                      {inc.ticketNumber} · {inc.priority} · {inc.severity}
                    </span>
                    <StatusBadge label={inc.status} tone={toneFromSeverity(inc.status)} dot />
                  </div>
                  <p className="text-xs font-bold text-[var(--text-primary)]">{inc.title}</p>
                  <div className="flex items-center justify-between gap-2 text-[11px] pt-1">
                    <span className="text-[var(--text-muted)] font-mono">
                      {inc.serviceName} · {inc.environment}
                    </span>
                    <span className="font-semibold text-emerald-700 dark:text-emerald-400">
                      {t('گام بعدی:', 'Next:')} {getNextActionLabel(inc)}
                    </span>
                  </div>
                </Link>
              ))
            )}
          </div>
        </div>

        <div className="lg:col-span-5 space-y-5">
          {/* Pending Approvals & Collaboration Gate */}
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-extrabold flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-500" />
                <span>{t('در انتظار تایید و همکاری', 'Approvals & Expert Queue')}</span>
              </h2>
              <Link to={`${base}/sanitization`} className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
                {t('مرکز پالایش →', 'Sanitization →')}
              </Link>
            </div>
            <div className="space-y-2 text-xs">
              {pendingArtifacts.slice(0, 2).map((art) => (
                <Link
                  key={art.id}
                  to={`${base}/sanitization?incidentId=${art.incidentId}`}
                  className="flex items-center justify-between gap-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition"
                >
                  <div className="min-w-0">
                    <p className="font-bold truncate">Artifact v{art.version}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {t('نیازمند تایید اشتراک شواهد', 'Awaiting privacy sign-off')}
                    </p>
                  </div>
                  <StatusBadge label={art.approvalStatus.toUpperCase()} tone="warning" />
                </Link>
              ))}
              {awaitingSelectionRequests.slice(0, 2).map((req) => (
                <Link
                  key={req.id}
                  to={`${base}/expert-requests`}
                  className="flex items-center justify-between gap-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition"
                >
                  <div className="min-w-0">
                    <p className="font-bold truncate">{req.incidentTicket} · {req.proposalsCount} {t('پیشنهاد', 'proposals')}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {t('آماده انتخاب متخصص', 'Ready for proposal selection')}
                    </p>
                  </div>
                  <StatusBadge label={t('انتخاب', 'Select')} tone="info" />
                </Link>
              ))}
              {pendingResolutionReports.slice(0, 2).map((rep) => (
                <Link
                  key={rep.id}
                  to={`${base}/collaboration/${rep.projectId}`}
                  className="flex items-center justify-between gap-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-emerald-500 transition"
                >
                  <div className="min-w-0">
                    <p className="font-bold truncate">{rep.submittedByExpertName}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {t('گزارش حل نهایی آماده بررسی است', 'Resolution report awaits your approval')}
                    </p>
                  </div>
                  <StatusBadge label={t('بررسی', 'Review')} tone="success" />
                </Link>
              ))}
              {totalPendingApprovals === 0 && (
                <p className="text-xs text-[var(--text-muted)]">
                  {t('همه موارد اشتراک‌گذاری و پیشنهادها بررسی شده‌اند.', 'All privacy reviews and expert proposals are up to date.')}
                </p>
              )}
            </div>
          </div>

          {/* Services Needing Attention */}
          <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-extrabold flex items-center gap-2">
                <Server className="w-4 h-4 text-amber-500" />
                <span>{t('وضعیت سرویس‌های کلیدی', 'Key Service Health')}</span>
              </h2>
              <Link to={`${base}/services`} className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
                {t('سرویس‌ها →', 'All Services →')}
              </Link>
            </div>
            <div className="space-y-2">
              {orgServices.slice(0, 3).map((svc) => (
                <div
                  key={svc.id}
                  className="flex items-center justify-between gap-2 p-3 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs"
                >
                  <div className="min-w-0">
                    <p className="font-mono font-bold truncate">{svc.name}</p>
                    <p className="text-[11px] text-[var(--text-muted)]">{svc.environments.join(' · ')}</p>
                  </div>
                  <StatusBadge label={svc.health.toUpperCase()} tone={toneFromSeverity(svc.health)} dot />
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Compact 6 Monitoring Modules Health Strip */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-extrabold flex items-center gap-2">
            <Activity className="w-4 h-4 text-emerald-500" />
            <span>{t('سلامت ۶ ماژول پایش', '6 Monitoring Modules Health')}</span>
          </h2>
          <Link to={`${base}/monitoring`} className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline whitespace-nowrap">
            {t('باز کردن مرکز پایش →', 'Open Monitoring Hub →')}
          </Link>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
          {CANONICAL_MODULES.map((m) => {
            const modInc = openIncidents.filter((i) => i.moduleId === m.id);
            const modAlerts = orgAlerts.filter((a) => a.moduleId === m.id);
            const permitted = canEnterModule(org.id, m.id);
            const health = modInc.some((i) => i.severity === 'critical')
              ? 'critical'
              : modInc.length > 0 || modAlerts.length > 0
              ? 'warning'
              : 'healthy';

            return (
              <button
                key={m.id}
                type="button"
                onClick={() => navigate(`${base}/monitoring/${m.id}`)}
                className="p-3.5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 text-start transition space-y-2 cursor-pointer"
              >
                <div className="flex items-center justify-between gap-1.5">
                  <span className="text-xs font-extrabold truncate">{m.shortTitle[lang]}</span>
                  <StatusBadge label={permitted ? health.toUpperCase() : 'LOCKED'} tone={permitted ? toneFromSeverity(health) : 'neutral'} />
                </div>
                <p className="text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
                  {modInc.length} {t('رخداد', 'inc')} · {modAlerts.length} {t('هشدار', 'alt')}
                </p>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
};

const LiveOrgOnboardingWizard: React.FC<{
  orgSlug: string;
  onSwitchToDemo: () => void;
}> = ({ orgSlug, onSwitchToDemo }) => {
  const { t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const navigate = useNavigate();

  const clientOptions = React.useMemo(
    () => ({ bearerToken: apiBearerToken.trim() || undefined }),
    [apiBearerToken]
  );

  const [step, setStep] = useState(1);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [orgDetail, setOrgDetail] = useState<OrganizationDetailDto | null>(null);
  const [memberCount, setMemberCount] = useState(0);
  const [teams, setTeams] = useState<TeamDto[]>([]);
  const [services, setServices] = useState<ApiServiceSummary[]>([]);
  const [modules, setModules] = useState<CanonicalModuleStatusDto[]>([]);
  const [integrations, setIntegrations] = useState<ServiceIntegrationDto[]>([]);
  const [rules, setRules] = useState<AlertRuleDto[]>([]);

  // Step 1 form
  const [industry, setIndustry] = useState('');
  const [website, setWebsite] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [timezoneName, setTimezoneName] = useState('UTC');

  // Step 2 form
  const [deptName, setDeptName] = useState('Core Engineering');
  const [teamName, setTeamName] = useState('Platform SRE');

  // Step 3 form
  const [svcName, setSvcName] = useState('');
  const [svcType, setSvcType] = useState('api');
  const [svcCriticality, setSvcCriticality] = useState('high');
  const [envName, setEnvName] = useState('production');

  // Step 4 form
  const [assignServiceId, setAssignServiceId] = useState('');

  // Step 5 form
  const [otelServiceId, setOtelServiceId] = useState('');
  const [otelEnvs, setOtelEnvs] = useState<ApiEnvironmentSummary[]>([]);
  const [otelEnvId, setOtelEnvId] = useState('');
  const [otelName, setOtelName] = useState('OpenTelemetry Primary');
  const [createdCredential, setCreatedCredential] =
    useState<IntegrationCredentialSecretEnvelopeDto | null>(null);

  // Step 6 form
  const [ruleServiceId, setRuleServiceId] = useState('');
  const [ruleModule, setRuleModule] = useState('software');
  const [ruleName, setRuleName] = useState('High Error Burst Baseline');

  const steps = [
    { number: 1, title: t('۱. پروفایل سازمان', '1. Org Profile') },
    { number: 2, title: t('۲. دپارتمان و تیم', '2. Dept & Teams') },
    { number: 3, title: t('۳. ثبت سرویس و محیط', '3. Services & Envs') },
    { number: 4, title: t('۴. فعال‌سازی ۶ ماژول', '4. Enable Modules') },
    { number: 5, title: t('۵. اتصال OpenTelemetry', '5. OTLP Integration') },
    { number: 6, title: t('۶. قانون هشدار و تکمیل', '6. Alert Rules & Finish') },
  ];

  const loadWizardState = React.useCallback(async () => {
    setLoading(true);
    setErrorStatus(null);
    setErrorMessage(null);
    try {
      const [detailRes, memberList, teamList, svcList, modList, intList, ruleList] = await Promise.all([
        getOrganizationDetail(orgSlug, clientOptions),
        listOrganizationMembers(orgSlug, clientOptions).catch(() => []),
        listTeams(orgSlug, clientOptions).catch(() => []),
        listOrganizationServices(orgSlug, clientOptions).catch(() => []),
        listOrgMonitoringModules(orgSlug, clientOptions).catch(() => []),
        listServiceIntegrations(orgSlug, {}, clientOptions).catch(() => []),
        listAlertRules(orgSlug, {}, clientOptions).catch(() => []),
      ]);
      setOrgDetail(detailRes.organization);
      setIndustry(detailRes.organization.industry || '');
      setWebsite(detailRes.organization.website || '');
      setContactEmail(detailRes.organization.primary_contact_email || '');
      setTimezoneName(detailRes.organization.timezone_name || 'UTC');
      setMemberCount(memberList.length);
      setTeams(teamList);
      setServices(svcList);
      setModules(modList);
      setIntegrations(intList);
      setRules(ruleList);
      if (svcList.length > 0) {
        const firstId = svcList[0].id;
        setAssignServiceId((prev) => prev || firstId);
        setOtelServiceId((prev) => prev || firstId);
        setRuleServiceId((prev) => prev || firstId);
      }
    } catch (err) {
      if (err instanceof GovernanceApiError || err instanceof OperationsApiError) {
        setErrorStatus(err.status);
        setErrorMessage(err.message);
      } else {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setLoading(false);
    }
  }, [orgSlug, clientOptions]);

  useEffect(() => {
    void loadWizardState();
  }, [loadWizardState]);

  useEffect(() => {
    if (!otelServiceId) {
      setOtelEnvs([]);
      setOtelEnvId('');
      return;
    }
    let cancelled = false;
    listServiceEnvironments(orgSlug, otelServiceId, clientOptions)
      .then((envs) => {
        if (cancelled) return;
        setOtelEnvs(envs);
        if (envs.length > 0) {
          setOtelEnvId((prev) => (envs.some((e) => e.id === prev) ? prev : envs[0].id));
        } else {
          setOtelEnvId('');
        }
      })
      .catch(() => {
        if (!cancelled) {
          setOtelEnvs([]);
          setOtelEnvId('');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [orgSlug, otelServiceId, clientOptions]);

  if (errorMessage) {
    return (
      <LiveBackendErrorGate
        errorStatus={errorStatus}
        errorMessage={errorMessage}
        onAuthenticated={loadWizardState}
        onRetry={loadWizardState}
        onSwitchToDemo={onSwitchToDemo}
      />
    );
  }

  if (loading) {
    return (
      <div className="p-6 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)] text-xs text-[var(--text-secondary)]">
        {t('در حال بارگذاری وضعیت راه‌اندازی بکند...', 'Loading live backend setup progress...')}
      </div>
    );
  }

  const handleSaveOrgProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const updated = await updateOrganizationProfile(
        orgSlug,
        {
          industry: industry.trim(),
          website: website.trim(),
          primary_contact_email: contactEmail.trim(),
          timezone_name: timezoneName.trim() || 'UTC',
        },
        clientOptions
      );
      setOrgDetail(updated);
      pushToast(t('مشخصات سازمان ذخیره شد.', 'Organization profile updated.'), 'success');
      setStep(2);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateDeptAndTeam = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!teamName.trim()) return;
    setBusy(true);
    try {
      let deptId: string | undefined;
      if (deptName.trim()) {
        const dept = await createDepartment(orgSlug, { name: deptName.trim() }, clientOptions);
        deptId = dept.id;
      }
      const createdTeam = await createTeam(
        orgSlug,
        {
          name: teamName.trim(),
          department_id: deptId,
          description: 'Created during live backend onboarding',
        },
        clientOptions
      );
      setTeams((prev) => [createdTeam, ...prev]);
      pushToast(t('تیم عملیاتی در بکند ثبت شد.', 'Operational team created in backend.'), 'success');
      setStep(3);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateServiceAndEnv = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!svcName.trim()) return;
    setBusy(true);
    try {
      const createdSvc = await createService(
        orgSlug,
        {
          name: svcName.trim(),
          service_type: svcType,
          criticality: svcCriticality,
        },
        clientOptions
      );
      if (envName.trim()) {
        await createEnvironment(
          orgSlug,
          createdSvc.id,
          { name: envName.trim(), environment_type: envName.trim() },
          clientOptions
        );
      }
      setServices((prev) => [createdSvc, ...prev]);
      setAssignServiceId(createdSvc.id);
      setOtelServiceId(createdSvc.id);
      setRuleServiceId(createdSvc.id);
      setSvcName('');
      pushToast(t('سرویس و محیط در بکند ثبت شدند.', 'Backend service and environment registered.'), 'success');
      setStep(4);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleToggleModule = async (mod: CanonicalModuleStatusDto) => {
    setBusy(true);
    try {
      await activateOrgMonitoringModule(orgSlug, mod.module_code, clientOptions);
      if (assignServiceId) {
        await assignServiceMonitoringModule(orgSlug, assignServiceId, mod.module_code, clientOptions);
      }
      const refreshed = await listOrgMonitoringModules(orgSlug, clientOptions);
      setModules(refreshed);
      pushToast(t(`ماژول ${mod.display_name} فعال شد.`, `Activated ${mod.display_name}.`), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateOtel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!otelServiceId || !otelEnvId || !otelName.trim()) return;
    setBusy(true);
    try {
      const envObj = otelEnvs.find((ev) => ev.id === otelEnvId);
      const svcObj = services.find((sv) => sv.id === otelServiceId);
      const envelope = await createOpenTelemetryIntegration(
        orgSlug,
        {
          service_id: otelServiceId,
          environment_id: otelEnvId,
          name: otelName.trim(),
          config: {
            expected_service_name: svcObj?.slug || undefined,
            expected_deployment_environment: envObj?.slug || undefined,
            enable_logs: true,
            enable_metrics: true,
          },
          create_credential: true,
          credential_name: `${otelName.trim()} Token`,
        },
        clientOptions
      );
      setCreatedCredential(envelope);
      if (envelope.integration) {
        setIntegrations((prev) => [envelope.integration!, ...prev]);
      }
      pushToast(t('اتصال OpenTelemetry با توکن اختصاصی ساخته شد.', 'OpenTelemetry integration and ingest credential created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateBaselineRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ruleServiceId || !ruleName.trim()) return;
    setBusy(true);
    try {
      const created = await createAlertRule(
        orgSlug,
        {
          service_id: ruleServiceId,
          monitoring_module: ruleModule,
          name: ruleName.trim(),
          description: 'Baseline error threshold rule created during onboarding',
          rule_type: 'log_count',
          condition_config: { severity_in: ['error', 'critical'], threshold: 5 },
          severity: 'error',
          is_enabled: true,
          evaluation_window_seconds: 300,
          cooldown_seconds: 600,
        },
        clientOptions
      );
      setRules((prev) => [created, ...prev]);
      pushToast(t('قانون هشدار پایه فعال شد.', 'Baseline alert rule created.'), 'success');
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[var(--text-muted)] block">{t('اعضای سازمان', 'Members')}</span>
          <span className="font-mono font-extrabold text-base tabular-nums">{memberCount}</span>
        </div>
        <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[var(--text-muted)] block">{t('سرویس‌ها', 'Services')}</span>
          <span className="font-mono font-extrabold text-base tabular-nums">{services.length}</span>
        </div>
        <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[var(--text-muted)] block">{t('اتصال‌های OTel', 'OTLP Connectors')}</span>
          <span className="font-mono font-extrabold text-base tabular-nums">{integrations.length}</span>
        </div>
        <div className="p-3 rounded-xl bg-[var(--bg-card)] border border-[var(--border-subtle)]">
          <span className="text-[var(--text-muted)] block">{t('قوانین هشدار', 'Alert Rules')}</span>
          <span className="font-mono font-extrabold text-base tabular-nums">{rules.length}</span>
        </div>
      </div>

      <StepWizard steps={steps} activeStep={step} onStepSelect={setStep} />

      <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-5">
        {step === 1 && (
          <form onSubmit={handleSaveOrgProfile} className="space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h2 className="text-base font-extrabold">
                {t('گام ۱: تایید پروفایل سازمان در بکند', 'Step 1: Backend Organization Profile')}
              </h2>
              {orgDetail && <StatusBadge label={orgDetail.status.toUpperCase()} tone="success" />}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs max-w-2xl">
              <label className="space-y-1 block">
                <span className="font-bold">{t('صنعت', 'Industry')}</span>
                <input
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('وب‌سایت', 'Website')}</span>
                <input
                  value={website}
                  onChange={(e) => setWebsite(e.target.value)}
                  placeholder="https://example.com"
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('ایمیل تماس اصلی', 'Primary Contact Email')}</span>
                <input
                  type="email"
                  value={contactEmail}
                  onChange={(e) => setContactEmail(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('منطقه زمانی', 'Timezone')}</span>
                <input
                  value={timezoneName}
                  onChange={(e) => setTimezoneName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
            </div>
            <button
              type="submit"
              disabled={busy}
              className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
            >
              {busy ? t('در حال ذخیره...', 'Saving...') : t('ذخیره و ادامه به گام ۲', 'Save & Continue to Step 2')}
            </button>
          </form>
        )}

        {step === 2 && (
          <form onSubmit={handleCreateDeptAndTeam} className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۲: دپارتمان و تیم‌های عملیاتی', 'Step 2: Department & On-Call Teams')}</h2>
            <p className="text-xs text-[var(--text-secondary)]">
              {t(`تعداد تیم‌های ثبت‌شده: ${teams.length}`, `Registered backend teams: ${teams.length}`)}
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs max-w-2xl">
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام دپارتمان', 'Department Name')}</span>
                <input
                  value={deptName}
                  onChange={(e) => setDeptName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام تیم جدید', 'Team Name')}</span>
                <input
                  required
                  value={teamName}
                  onChange={(e) => setTeamName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => setStep(1)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('مرحله قبل', 'Back')}
              </button>
              <button type="submit" disabled={busy} className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50">
                {busy ? t('در حال ثبت...', 'Creating...') : t('ثبت تیم و ادامه به گام ۳', 'Create Team & Next')}
              </button>
              {teams.length > 0 && (
                <button type="button" onClick={() => setStep(3)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                  {t('ادامه بدون تغییر', 'Skip to Step 3')}
                </button>
              )}
            </div>
          </form>
        )}

        {step === 3 && (
          <form onSubmit={handleCreateServiceAndEnv} className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۳: ثبت سرویس و محیط در بکند', 'Step 3: Register Service & Environment')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs max-w-2xl">
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام سرویس', 'Service Name *')}</span>
                <input
                  required
                  value={svcName}
                  onChange={(e) => setSvcName(e.target.value)}
                  placeholder="checkout-api"
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('محیط اولیه', 'Initial Environment')}</span>
                <input
                  value={envName}
                  onChange={(e) => setEnvName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('نوع سرویس', 'Service Type')}</span>
                <select value={svcType} onChange={(e) => setSvcType(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <option value="api">api</option>
                  <option value="worker">worker</option>
                  <option value="database">database</option>
                  <option value="gateway">gateway</option>
                  <option value="other">other</option>
                </select>
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('حساسیت', 'Criticality')}</span>
                <select value={svcCriticality} onChange={(e) => setSvcCriticality(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                  <option value="critical">critical</option>
                  <option value="high">high</option>
                  <option value="medium">medium</option>
                  <option value="low">low</option>
                </select>
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => setStep(2)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('مرحله قبل', 'Back')}
              </button>
              <button type="submit" disabled={busy} className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50">
                {busy ? t('در حال ثبت...', 'Registering...') : t('ثبت سرویس و ادامه به گام ۴', 'Register Service & Next')}
              </button>
              {services.length > 0 && (
                <button type="button" onClick={() => setStep(4)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                  {t('ادامه با سرویس‌های موجود', 'Continue to Step 4')}
                </button>
              )}
            </div>
          </form>
        )}

        {step === 4 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۴: فعال‌سازی ماژول‌های پایش استاندارد', 'Step 4: Enable Canonical Monitoring Modules')}</h2>
            {services.length > 0 && (
              <label className="block max-w-sm text-xs space-y-1">
                <span className="font-bold">{t('تخصیص خودکار به سرویس:', 'Also assign enabled modules to service:')}</span>
                <select
                  value={assignServiceId}
                  onChange={(e) => setAssignServiceId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                >
                  {services.map((sv) => (
                    <option key={sv.id} value={sv.id}>
                      {sv.name} ({sv.slug})
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
              {modules.map((mod) => (
                <div key={mod.module_code} className="p-4 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-2">
                  <div>
                    <p className="font-extrabold">{mod.display_name}</p>
                    <p className="font-mono text-[11px] text-[var(--text-muted)]">
                      {mod.active_service_count} {t('سرویس فعال', 'active services')}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleToggleModule(mod)}
                    className={`px-3 py-1.5 rounded-lg font-bold cursor-pointer ${
                      mod.is_active
                        ? 'bg-emerald-600 text-white'
                        : 'border border-[var(--border-subtle)] bg-[var(--bg-card)]'
                    }`}
                  >
                    {mod.is_active ? t('فعال', 'Active') : t('فعال‌سازی', 'Activate')}
                  </button>
                </div>
              ))}
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={() => setStep(3)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('مرحله قبل', 'Back')}
              </button>
              <button type="button" onClick={() => setStep(5)} className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer">
                {t('ادامه به گام ۵', 'Continue to Step 5')}
              </button>
            </div>
          </div>
        )}

        {step === 5 && (
          <form onSubmit={handleCreateOtel} className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۵: ایجاد اتصال OpenTelemetry و توکن تزریق', 'Step 5: Connect OpenTelemetry & Ingest Credential')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <label className="space-y-1 block">
                <span className="font-bold">{t('سرویس', 'Service')}</span>
                <select
                  value={otelServiceId}
                  onChange={(e) => setOtelServiceId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {services.map((sv) => (
                    <option key={sv.id} value={sv.id}>{sv.name}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('محیط', 'Environment')}</span>
                <select
                  value={otelEnvId}
                  onChange={(e) => setOtelEnvId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {otelEnvs.map((ev) => (
                    <option key={ev.id} value={ev.id}>{ev.name}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام اتصال', 'Connector Name')}</span>
                <input
                  value={otelName}
                  onChange={(e) => setOtelName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
            </div>
            {createdCredential?.secret && (
              <div className="p-4 rounded-xl border border-amber-500/40 bg-amber-500/10 space-y-2 text-xs">
                <p className="font-extrabold text-amber-800 dark:text-amber-200">
                  {t('توکن یک‌بارمصرف تزریق OTLP (هم‌اکنون کپی کنید):', 'One-Time OTLP Ingest Secret (copy now — hidden after closing):')}
                </p>
                <div className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono break-all">
                  <span>{createdCredential.secret}</span>
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard?.writeText(createdCredential.secret || '');
                      pushToast(t('توکن کپی شد.', 'Secret copied.'), 'info');
                    }}
                    className="p-1.5 rounded-lg border border-[var(--border-subtle)] shrink-0 cursor-pointer"
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => setStep(4)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="submit"
                disabled={busy || !otelServiceId || !otelEnvId}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                {busy ? t('در حال ساخت...', 'Creating...') : t('ساخت اتصال OTLP و توکن', 'Create OTLP Connector')}
              </button>
              <button type="button" onClick={() => setStep(6)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('ادامه به گام ۶', 'Continue to Step 6')}
              </button>
            </div>
          </form>
        )}

        {step === 6 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۶: تنظیم قانون هشدار پایه و تکمیل راه‌اندازی', 'Step 6: Baseline Alert Rule & Finish')}</h2>
            <form onSubmit={handleCreateBaselineRule} className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs items-end">
              <label className="space-y-1 block">
                <span className="font-bold">{t('سرویس هدف', 'Target Service')}</span>
                <select
                  value={ruleServiceId}
                  onChange={(e) => setRuleServiceId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {services.map((sv) => (
                    <option key={sv.id} value={sv.id}>{sv.name}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('ماژول', 'Module')}</span>
                <select
                  value={ruleModule}
                  onChange={(e) => setRuleModule(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                >
                  {CANONICAL_MODULES.map((m) => (
                    <option key={m.id} value={m.id}>{m.shortTitle.en}</option>
                  ))}
                </select>
              </label>
              <div className="flex gap-2">
                <input
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  className="flex-1 px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
                <button
                  type="submit"
                  disabled={busy || !ruleServiceId}
                  className="px-4 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] font-bold whitespace-nowrap cursor-pointer disabled:opacity-50"
                >
                  {t('ثبت قانون', 'Add Rule')}
                </button>
              </div>
            </form>
            <div className="flex flex-wrap gap-2 pt-2">
              <button type="button" onClick={() => setStep(5)} className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer">
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => {
                  pushToast(t('راه‌اندازی زنده سازمان آماده است.', 'Live organization setup completed.'), 'success');
                  navigate(`/org/${orgSlug}/overview`);
                }}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>{t('تکمیل راه‌اندازی و ورود به داشبورد', 'Finish Onboarding & Open Overview')}</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export const OrgOnboardingWizardPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const {
    organizations,
    services,
    integrations,
    policies,
    updateOnboardingProgress,
    updateOrganizationSettings,
    createDepartment: createDemoDepartment,
    createTeam: createDemoTeam,
    createService: createDemoService,
    toggleServiceModule,
    toggleIntegrationStatus,
  } = usePlatformStore();
  const navigate = useNavigate();

  const { org, isDemoOrg } = useResolvedOrg(orgSlug);
  const matchesKnownDemoOrg = Boolean(orgSlug && organizations.some((o) => o.slug === orgSlug));
  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !matchesKnownDemoOrg || !isDemoOrg || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [step, setStep] = useState(org.onboardingStep || 1);

  const [industryFa, setIndustryFa] = useState(org.industry.fa);
  const [industryEn, setIndustryEn] = useState(org.industry.en);
  const [deptName, setDeptName] = useState('Core Operations');
  const [teamName, setTeamName] = useState('On-Call SRE');
  const [svcName, setSvcName] = useState('payments-worker');
  const [svcModules, setSvcModules] = useState<MonitoringModuleId[]>(['software', 'database']);

  const orgServices = services.filter((s) => s.organizationId === org.id);
  const orgIntegrations = integrations.filter((i) => i.organizationId === org.id);
  const orgPolicies = policies.filter((p) => p.organizationId === org.id);

  const steps = [
    { number: 1, title: t('۱. پروفایل سازمان', '1. Org Profile') },
    { number: 2, title: t('۲. دپارتمان و تیم', '2. Dept & Teams') },
    { number: 3, title: t('۳. ثبت سرویس و محیط', '3. Services & Envs') },
    { number: 4, title: t('۴. فعال‌سازی ۶ ماژول', '4. Enable Modules') },
    { number: 5, title: t('۵. اتصال ابزار پایش', '5. Integrations') },
    { number: 6, title: t('۶. قوانین حریم خصوصی', '6. Privacy & Rules') },
  ];

  const handleSaveStep = (nextStep: number, complete = false) => {
    updateOnboardingProgress(org.id, nextStep, complete);
    setStep(nextStep);
    if (complete) {
      pushToast(t('راه‌اندازی سازمان تکمیل شد!', 'Organization onboarding completed!'), 'success');
      navigate(`/org/${org.slug}/overview`);
    } else {
      pushToast(t(`پیشرفت تا گام ${nextStep} ذخیره شد.`, `Progress saved at step ${nextStep}.`), 'info');
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('راه‌اندازی سازمان', 'Organization Setup')}
        title={t('ویزارد ۶ مرحله‌ای راه‌اندازی فضای کار', '6-Step Organization Onboarding')}
        subtitle={t(
          'در هر مرحله می‌توانید پیشرفت خود را ذخیره کنید و بعداً ادامه دهید.',
          'Configure services, monitoring modules, connectors, and privacy rules at your own pace. Progress persists across sessions.'
        )}
      />

      <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />

      {dataSourceMode === 'api' ? (
        <LiveOrgOnboardingWizard
          orgSlug={orgSlug || org.slug}
          onSwitchToDemo={() => setDataSourceMode('demo')}
        />
      ) : (
        <>
      <StepWizard steps={steps} activeStep={step} onStepSelect={setStep} />

      <div className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-5">
        {step === 1 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۱: مشخصات و سیاست پایه سازمان', 'Step 1: Organization Profile')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs max-w-2xl">
              <label className="space-y-1 block">
                <span className="font-bold">{t('صنعت (EN)', 'Industry (EN)')}</span>
                <input
                  value={industryEn}
                  onChange={(e) => setIndustryEn(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('صنعت (FA)', 'Industry (FA)')}</span>
                <input
                  value={industryFa}
                  onChange={(e) => setIndustryFa(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
            </div>
            <button
              type="button"
              onClick={() => {
                updateOrganizationSettings(org.id, { industry: { fa: industryFa, en: industryEn } });
                handleSaveStep(2);
              }}
              className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              {t('ذخیره و ادامه به گام ۲', 'Save & Continue to Step 2')}
            </button>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۲: تعریف دپارتمان و تیم کشیک', 'Step 2: Create Department & On-Call Team')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs max-w-2xl">
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام دپارتمان', 'Department Name')}</span>
                <input
                  value={deptName}
                  onChange={(e) => setDeptName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
              <label className="space-y-1 block">
                <span className="font-bold">{t('نام تیم عملیاتی', 'Team Name')}</span>
                <input
                  value={teamName}
                  onChange={(e) => setTeamName(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                />
              </label>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
              >
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => {
                  createDemoDepartment({
                    organizationId: org.id,
                    name: { fa: deptName, en: deptName },
                    leadName: 'Org Owner',
                    description: { fa: 'ایجادشده در ویزارد راه‌اندازی', en: 'Created via Onboarding Wizard' },
                  });
                  createDemoTeam({
                    organizationId: org.id,
                    departmentId: 'dept-eng',
                    name: { fa: teamName, en: teamName },
                    allowedModules: ['software', 'infrastructure', 'database', 'network', 'security', 'storage_backup'],
                    memberIds: [],
                    onCallSchedule: 'Primary Rotation',
                  });
                  handleSaveStep(3);
                }}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                {t('ایجاد و ادامه به گام ۳', 'Create & Next')}
              </button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۳: ثبت سرویس و محیط‌ها', 'Step 3: Register Service & Environments')}</h2>
            <div className="text-xs space-y-2.5">
              <label className="font-bold block">{t('نام سرویس فنی جدید', 'Service Identifier')}</label>
              <input
                value={svcName}
                onChange={(e) => setSvcName(e.target.value)}
                className="w-full max-w-md px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
              <div className="flex flex-wrap gap-2 pt-1">
                {CANONICAL_MODULES.map((m) => (
                  <button
                    type="button"
                    key={m.id}
                    onClick={() =>
                      setSvcModules((prev) =>
                        prev.includes(m.id) ? prev.filter((x) => x !== m.id) : [...prev, m.id]
                      )
                    }
                    className={`px-3 py-1.5 rounded-xl border text-xs font-bold cursor-pointer ${
                      svcModules.includes(m.id)
                        ? 'bg-emerald-600 text-white border-emerald-600'
                        : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                    }`}
                  >
                    {m.shortTitle[lang]}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setStep(2)}
                className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
              >
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => {
                  if (svcName.trim()) {
                    createDemoService({
                      organizationId: org.id,
                      name: svcName.trim(),
                      ownerTeamId: 'team-checkout',
                      description: { fa: 'سرویس افزوده‌شده در راه‌اندازی', en: 'Onboarded via setup wizard' },
                      environments: ['production', 'staging'],
                      enabledModules: svcModules.length > 0 ? svcModules : ['software'],
                      tier: 'tier_1_critical',
                    });
                  }
                  handleSaveStep(4);
                }}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                {t('ثبت سرویس و ادامه به گام ۴', 'Register Service & Next')}
              </button>
            </div>
          </div>
        )}

        {step === 4 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۴: پیکربندی ۶ ماژول برای هر سرویس', 'Step 4: Per-Service Monitoring Modules')}</h2>
            <div className="space-y-3">
              {orgServices.map((srv) => (
                <div key={srv.id} className="p-4 rounded-2xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-bold">{srv.name}</span>
                    <span className="text-[11px] text-[var(--text-muted)]">{srv.environments.join(', ')}</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {CANONICAL_MODULES.map((m) => {
                      const active = srv.enabledModules.includes(m.id);
                      return (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => toggleServiceModule(srv.id, m.id)}
                          className={`px-2.5 py-1 rounded-lg border text-[11px] font-bold cursor-pointer ${
                            active
                              ? 'bg-emerald-600 text-white border-emerald-600'
                              : 'bg-[var(--bg-card)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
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
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setStep(3)}
                className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
              >
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => handleSaveStep(5)}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                {t('تایید ماژول‌ها و ادامه به گام ۵', 'Confirm Modules & Next')}
              </button>
            </div>
          </div>
        )}

        {step === 5 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۵: اتصال ابزارهای پایش موجود (نمایشی)', 'Step 5: Connect Monitoring Sources (Demo Adapters)')}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {orgIntegrations.map((it) => (
                <div key={it.id} className="p-4 rounded-2xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] flex items-center justify-between gap-3">
                  <div>
                    <p className="text-xs font-bold flex items-center gap-1.5">
                      <Plug className="w-3.5 h-3.5 text-emerald-500" />
                      <span>{it.name}</span>
                    </p>
                    <p className="text-[11px] font-mono text-[var(--text-muted)]">{it.provider} · {it.moduleId}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => toggleIntegrationStatus(it.id)}
                    className={`px-3 py-1.5 rounded-xl text-[11px] font-bold cursor-pointer ${
                      it.status === 'connected_demo'
                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30'
                        : 'bg-[var(--bg-card)] border border-[var(--border-subtle)]'
                    }`}
                  >
                    {it.status === 'connected_demo' ? t('متصل (دمو)', 'Connected (Demo)') : t('اتصال', 'Connect')}
                  </button>
                </div>
              ))}
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setStep(4)}
                className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
              >
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => handleSaveStep(6)}
                className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                {t('ادامه به گام ۶', 'Continue to Step 6')}
              </button>
            </div>
          </div>
        )}

        {step === 6 && (
          <div className="space-y-4">
            <h2 className="text-base font-extrabold">{t('گام ۶: تنظیمات حریم خصوصی و تایید سیاست‌ها', 'Step 6: Privacy Guardrails & Policy Summary')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
              <label className="flex items-center gap-2.5 p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] cursor-pointer">
                <input
                  type="checkbox"
                  checked={org.requireDualApprovalForSharing}
                  onChange={(e) =>
                    updateOrganizationSettings(org.id, { requireDualApprovalForSharing: e.target.checked })
                  }
                />
                <span>{t('الزام تایید مدیر/بازبین پیش از انتشار پرونده به متخصص', 'Require explicit privacy sign-off before external expert sharing')}</span>
              </label>
              <div className="p-3.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                <span className="font-bold block">{t('قوانین آماده سازمان:', 'Configured Org Policies:')}</span>
                <span className="font-mono text-emerald-600 dark:text-emerald-400 font-bold tabular-nums">
                  {orgPolicies.length} {t('سیاست پایش', 'monitoring rules active')}
                </span>
              </div>
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setStep(5)}
                className="px-4 py-2.5 rounded-xl border border-[var(--border-subtle)] text-xs font-bold cursor-pointer"
              >
                {t('مرحله قبل', 'Back')}
              </button>
              <button
                type="button"
                onClick={() => handleSaveStep(6, true)}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>{t('تکمیل راه‌اندازی و ورود به داشبورد', 'Finish Onboarding & Open Overview')}</span>
              </button>
            </div>
          </div>
        )}
      </div>
        </>
      )}
    </div>
  );
};
