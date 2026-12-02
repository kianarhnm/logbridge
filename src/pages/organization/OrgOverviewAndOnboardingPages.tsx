/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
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
  Plug,
  Server,
  ShieldCheck,
  UserPlus,
} from 'lucide-react';

export const OrgOverviewPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t } = useUiPreferences();
  const { canEnterModule } = useAuthSession();
  const {
    organizations,
    services,
    incidents,
    alerts,
    artifacts,
    expertRequests,
    proposals,
    resolutionReports,
  } = usePlatformStore();
  const navigate = useNavigate();

  const org = organizations.find((o) => o.slug === orgSlug) || organizations[0];
  const base = `/org/${org.slug}`;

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

export const OrgOnboardingWizardPage: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const { lang, t, pushToast } = useUiPreferences();
  const {
    organizations,
    services,
    integrations,
    policies,
    updateOnboardingProgress,
    updateOrganizationSettings,
    createDepartment,
    createTeam,
    createService,
    toggleServiceModule,
    toggleIntegrationStatus,
  } = usePlatformStore();
  const navigate = useNavigate();

  const org = organizations.find((o) => o.slug === orgSlug) || organizations[0];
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
                  createDepartment({
                    organizationId: org.id,
                    name: { fa: deptName, en: deptName },
                    leadName: 'Org Owner',
                    description: { fa: 'ایجادشده در ویزارد راه‌اندازی', en: 'Created via Onboarding Wizard' },
                  });
                  createTeam({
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
                    createService({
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
    </div>
  );
};
