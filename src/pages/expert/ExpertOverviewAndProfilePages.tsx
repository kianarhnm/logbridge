/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { useResolvedExpert } from '../../hooks/useResolvedWorkspace';
import { CANONICAL_MODULES, getModuleMeta } from '../../demo/modulesMeta';
import { calculateExpertMatch } from '../../services/expertService';
import {
  ExpertCredential,
  ExpertEmploymentEntry,
  ExpertSkillEntry,
  MonitoringModuleId,
} from '../../types';
import { PageHeader } from '../../components/ui/PageHeader';
import { StatusBadge, toneFromSeverity } from '../../components/ui/StatusBadge';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { EmptyState } from '../../components/ui/EmptyState';
import {
  AlertTriangle,
  Award,
  Briefcase,
  CheckCircle2,
  DollarSign,
  FolderKanban,
  Lock,
  Plus,
  Search,
  Send,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { LiveExpertWorkspacePanel } from '../../components/collaboration/LiveExpertWorkspacePanel';
import { DataModeToggle } from '../../components/common/LiveBackendControls';



const ExpertProfileSubNav: React.FC<{
  active: 'profile' | 'skills' | 'employment' | 'credentials';
}> = ({ active }) => {
  const { t } = useUiPreferences();
  const items = [
    { id: 'profile', label: t('۱. پروفایل و آمادگی', '1. Profile & Availability'), to: '/expert/profile' },
    { id: 'skills', label: t('۲. مهارت‌ها', '2. Skills & Experience'), to: '/expert/skills' },
    { id: 'employment', label: t('۳. سوابق شغلی', '3. Employment History'), to: '/expert/employment' },
    { id: 'credentials', label: t('۴. مدارک و تایید', '4. Credentials & Verification'), to: '/expert/credentials' },
  ] as const;

  return (
    <div className="flex flex-wrap gap-1.5 border-b border-[var(--border-subtle)] pb-3">
      {items.map((item) => (
        <Link
          key={item.id}
          to={item.to}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition whitespace-nowrap ${
            active === item.id
              ? 'bg-emerald-600 text-white'
              : 'bg-[var(--bg-card)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          {item.label}
        </Link>
      ))}
    </div>
  );
};

export const ExpertOverviewPage: React.FC = () => {
  const { lang, t } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { expertRequests, proposals, projects, expertEarnings } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();
  const navigate = useNavigate();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );

  const approvedOpportunities = expertRequests.filter(
    (r) =>
      r.sanitizationApproved &&
      !r.selectedProposalId &&
      (r.status === 'approved_for_sharing' || r.status === 'proposals_received')
  );
  const myProposals = proposals.filter((p) => p.expertId === currentExpert.id);
  const myProjects = projects.filter((p) => p.expertId === currentExpert.id);
  const activeCollabProjects = myProjects.filter((p) => p.status === 'in_collaboration');
  const myEarnings = expertEarnings.filter((e) => e.expertId === currentExpert.id);

  const topMatches = approvedOpportunities
    .map((req) => ({
      req,
      match: calculateExpertMatch(currentExpert, {
        moduleId: req.moduleId,
        technicalDomain: req.technicalDomain,
        requiredSkills: req.requiredSkills,
      }),
    }))
    .sort((a, b) => b.match.overallScore - a.match.overallScore)
    .slice(0, 3);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('فضای کاری متخصص', 'Expert Workspace')}
        title={t(`میزکار متخصص: ${currentExpert.name}`, `Expert Workspace: ${currentExpert.name}`)}
        subtitle={currentExpert.title[lang]}
        actions={
          <Link
            to="/expert/opportunities"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap"
          >
            <Search className="w-4 h-4" />
            <span>{t('مرور فرصت‌های پالایش‌شده', 'Browse Sanitized Opportunities')}</span>
          </Link>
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
        <LiveExpertWorkspacePanel defaultFocus="overview" />
      ) : (
        <>
      {/* Verification Gate Banner Synced With Platform Admin */}
      {currentExpert.verificationStatus !== 'verified' ? (
        <div className="p-4 rounded-2xl border border-amber-500/40 bg-amber-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <p className="text-xs font-extrabold text-amber-800 dark:text-amber-200">
                {t(
                  `وضعیت احراز صلاحیت شما: ${currentExpert.verificationStatus.toUpperCase()} — ارسال پروپوزال مسدود است`,
                  `Verification Status: ${currentExpert.verificationStatus.toUpperCase()} — Proposal submission locked`
                )}
              </p>
              <p className="text-[11px] text-amber-700 dark:text-amber-300 leading-relaxed">
                {t(
                  'تا زمان تایید مدارک توسط مدیر کل پلتفرم (Platform Admin)، امکان ارسال پروپوزال برای درخواست‌های سازمان‌ها فعال نمی‌شود.',
                  'You can inspect sanitized previews and update credentials, but submitting proposals requires Verified status from Platform Admin.'
                )}
              </p>
            </div>
          </div>
          <Link
            to="/expert/credentials"
            className="px-3.5 py-2 rounded-xl bg-amber-600 text-white text-xs font-bold shrink-0 whitespace-nowrap"
          >
            {t('مدیریت مدارک', 'View Credentials')}
          </Link>
        </div>
      ) : (
        <div className="p-4 rounded-2xl border border-emerald-500/35 bg-emerald-500/10 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-xs font-bold text-emerald-800 dark:text-emerald-200">
            <ShieldCheck className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>
              {t(
                'صلاحیت حرفه‌ای شما تایید شده است؛ دسترسی کامل به فرصت‌های تاییدشده سازمان‌ها و ثبت پروپوزال فعال است.',
                'Verified Expert standing active — cleared to bid on sanitized requests and collaborate in scoped project rooms.'
              )}
            </span>
          </div>
          <StatusBadge label="VERIFIED · NDA ACTIVE" tone="success" dot />
        </div>
      )}

      {/* Action-oriented Next Steps */}
      <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="space-y-0.5">
          <span className="text-[11px] font-bold text-[var(--text-muted)]">
            {t('گام پیشنهادی بعدی', 'Recommended Next Action')}
          </span>
          <p className="text-xs font-extrabold">
            {currentExpert.verificationStatus !== 'verified'
              ? t('مدارک خود را تکمیل کنید تا ارسال پروپوزال باز شود.', 'Keep credentials updated while Platform Admin completes verification.')
              : activeCollabProjects.length > 0
              ? t(
                  `${activeCollabProjects.length} پروژه فعال در اتاق همکاری دارید — پیشرفت را ثبت یا گزارش نهایی ارسال کنید.`,
                  `You have ${activeCollabProjects.length} active collaboration room(s) — post updates or submit a Resolution Report.`
                )
              : approvedOpportunities.length > 0
              ? t(
                  `${approvedOpportunities.length} فرصت پالایش‌شده باز آماده ارسال پروپوزال است.`,
                  `${approvedOpportunities.length} open sanitized request(s) ready for technical proposals.`
                )
              : t('پروفایل و مهارت‌های خود را برای درخواست‌های آتی به‌روز نگه دارید.', 'Keep your skills and availability updated for upcoming incidents.')}
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {activeCollabProjects.length > 0 && (
            <Link
              to={`/expert/collaboration/${activeCollabProjects[0].id}`}
              className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap"
            >
              {t('ورود به اتاق همکاری', 'Open Collaboration Room')}
            </Link>
          )}
          {approvedOpportunities.length > 0 && (
            <Link
              to="/expert/opportunities"
              className="px-3.5 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-500 text-xs font-bold whitespace-nowrap"
            >
              {t('مشاهده فرصت‌ها', 'Review Opportunities')}
            </Link>
          )}
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[var(--text-muted)] text-[11px] font-bold">
            <span>{t('فرصت‌های باز تاییدشده', 'Approved Open Requests')}</span>
            <Search className="w-4 h-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">{approvedOpportunities.length}</p>
        </div>
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[var(--text-muted)] text-[11px] font-bold">
            <span>{t('پروپوزال‌های ارسالی من', 'My Submitted Proposals')}</span>
            <Send className="w-4 h-4 text-sky-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">{myProposals.length}</p>
        </div>
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[var(--text-muted)] text-[11px] font-bold">
            <span>{t('پروژه‌های منتخب فعال', 'My Selected Projects')}</span>
            <FolderKanban className="w-4 h-4 text-violet-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">{myProjects.length}</p>
        </div>
        <div className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-1">
          <div className="flex items-center justify-between text-[var(--text-muted)] text-[11px] font-bold">
            <span>{t('رکوردهای مالی (دمو)', 'Demo Earnings Records')}</span>
            <DollarSign className="w-4 h-4 text-amber-500" />
          </div>
          <p className="text-2xl font-extrabold font-mono tabular-nums">{myEarnings.length}</p>
        </div>
      </div>

      {/* Matched Opportunities + Active Projects */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold">{t('بهترین تطابق‌ها برای تخصص شما', 'Best Matched Sanitized Opportunities')}</h2>
            <Link to="/expert/opportunities" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
              {t('مشاهده همه →', 'View All →')}
            </Link>
          </div>
          {topMatches.length === 0 ? (
            <EmptyState
              title={t('فرصت بازی وجود ندارد', 'No Open Opportunities')}
              description={t('در حال حاضر درخواست پالایش‌شده جدیدی منتشر نشده است.', 'No approved sanitized requests are currently open.')}
            />
          ) : (
            <div className="space-y-3">
              {topMatches.map(({ req, match }) => {
                const mod = getModuleMeta(req.moduleId);
                return (
                  <div
                    key={req.id}
                    onClick={() => navigate(`/expert/requests/${req.id}`)}
                    className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition cursor-pointer space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                          {req.requestId}
                        </span>
                        <StatusBadge label={mod.shortTitle[lang]} tone="info" />
                        <StatusBadge label={req.priority} tone={toneFromSeverity(req.severity)} />
                      </div>
                      <span className="font-mono text-xs font-extrabold text-emerald-600 dark:text-emerald-400">
                        {match.overallScore}% {t('تطابق', 'Match')}
                      </span>
                    </div>
                    <h3 className="text-sm font-extrabold">{req.incidentTitle}</h3>
                    <p className="text-xs text-[var(--text-secondary)] line-clamp-2">{req.problemDescription}</p>
                    <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] pt-1">
                      <span>{req.organizationIndustry} • {req.budgetPreference}</span>
                      <span className="inline-flex items-center gap-1 font-mono text-emerald-600 dark:text-emerald-400">
                        <Lock className="w-3 h-3" /> Sanitized v{req.sanitizedVersion}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="lg:col-span-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-extrabold">{t('پروژه‌های همکاری من', 'My Scoped Projects')}</h2>
            <Link to="/expert/projects" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:underline">
              {t('فهرست پروژه‌ها →', 'All Projects →')}
            </Link>
          </div>
          {myProjects.length === 0 ? (
            <EmptyState
              title={t('هنوز پروژه‌ای انتخاب نشده', 'No Selected Projects Yet')}
              description={t('پس از پذیرش پروپوزال توسط سازمان، اتاق همکاری اینجا نمایش داده می‌شود.', 'Accepted proposals create isolated collaboration workspaces here.')}
            />
          ) : (
            <div className="space-y-3">
              {myProjects.map((proj) => {
                const doneCount = proj.milestones.filter((m) => m.completed).length;
                return (
                  <Link
                    key={proj.id}
                    to={`/expert/collaboration/${proj.id}`}
                    className="block p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-2"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                        {proj.incidentTicket}
                      </span>
                      <StatusBadge label={proj.status.toUpperCase()} tone={toneFromSeverity(proj.status)} />
                    </div>
                    <p className="text-xs font-extrabold">{proj.title}</p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {proj.organizationName} • {proj.agreedRate}
                    </p>
                    <div className="text-[11px] font-mono text-[var(--text-muted)]">
                      Milestones: {doneCount}/{proj.milestones.length}
                    </div>
                  </Link>
                );
              })}
            </div>
          )}
        </div>
      </div>
        </>
      )}
    </div>
  );
};

export const ExpertProfilePage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { updateExpertProfile } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [titleEn, setTitleEn] = useState(currentExpert.title.en);
  const [titleFa, setTitleFa] = useState(currentExpert.title.fa);
  const [bioEn, setBioEn] = useState(currentExpert.bio.en);
  const [bioFa, setBioFa] = useState(currentExpert.bio.fa);
  const [hourlyRate, setHourlyRate] = useState(currentExpert.hourlyRate);
  const [availableNow, setAvailableNow] = useState(currentExpert.availableNow);
  const [modules, setModules] = useState<MonitoringModuleId[]>(currentExpert.modules);

  const toggleMod = (m: MonitoringModuleId) => {
    setModules((prev) => (prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]));
  };

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    if (modules.length === 0) return;
    updateExpertProfile(currentExpert.id, {
      title: { en: titleEn, fa: titleFa },
      bio: { en: bioEn, fa: bioFa },
      hourlyRate,
      availableNow,
      availability: availableNow
        ? { fa: 'آماده پذیرش فوری پرونده', en: 'Available Immediately' }
        : { fa: 'پاسخ‌گویی زمان‌بندی‌شده', en: 'Scheduled Availability' },
      modules,
      domains: modules,
    });
    pushToast(t('پروفایل متخصص ذخیره شد.', 'Expert profile updated.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('پروفایل متخصص', 'Expert Profile')}
        title={t('پروفایل حرفه‌ای و نرخ‌گذاری', 'Professional Profile & Availability')}
        subtitle={t('تنظیم عنوان تخصصی، ماژول‌های تحت پوشش، شرح تجربه و وضعیت آمادگی.', 'Configure your specialist headline, covered LogBridge modules, bio, and engagement availability.')}
      />

      <ExpertProfileSubNav active="profile" />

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
        <LiveExpertWorkspacePanel defaultFocus="profile" />
      ) : (
        <>
      <form onSubmit={handleSave} className="p-6 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4 max-w-3xl">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان تخصصی (EN)', 'Headline (EN)')}</span>
            <input value={titleEn} onChange={(e) => setTitleEn(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان تخصصی (FA)', 'Headline (FA)')}</span>
            <input value={titleFa} onChange={(e) => setTitleFa(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('نرخ ساعتی نمایشی', 'Display Rate (Demo)')}</span>
            <input value={hourlyRate} onChange={(e) => setHourlyRate(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          </label>
          <div className="flex items-end pb-1">
            <label className="inline-flex items-center gap-2 cursor-pointer text-xs font-bold">
              <input type="checkbox" checked={availableNow} onChange={(e) => setAvailableNow(e.target.checked)} className="w-4 h-4 accent-emerald-600" />
              <span>{t('آماده پذیرش فوری تریاژ بحران', 'Available immediately for P1/P2 escalation')}</span>
            </label>
          </div>
        </div>

        <div className="space-y-2 text-xs">
          <span className="font-bold block">{t('ماژول‌های پایش تخصصی', 'Covered Monitoring Modules')}</span>
          <div className="flex flex-wrap gap-2">
            {CANONICAL_MODULES.map((m) => (
              <button
                type="button"
                key={m.id}
                onClick={() => toggleMod(m.id)}
                className={`px-3 py-1.5 rounded-xl border text-xs font-bold cursor-pointer ${
                  modules.includes(m.id)
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                }`}
              >
                {m.shortTitle[lang]}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('بیوگرافی (EN)', 'Bio (EN)')}</span>
            <textarea rows={4} value={bioEn} onChange={(e) => setBioEn(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('بیوگرافی (FA)', 'Bio (FA)')}</span>
            <textarea rows={4} value={bioFa} onChange={(e) => setBioFa(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
          </label>
        </div>

        <button type="submit" className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer">
          {t('ذخیره تغییرات پروفایل', 'Save Profile Changes')}
        </button>
      </form>
        </>
      )}
    </div>
  );
};

export const ExpertSkillsPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { apiBearerToken } = useAuthSession();
  const { updateExpertProfile } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const [dataSourceMode, setDataSourceMode] = useState<'demo' | 'api'>(() =>
    !isDemoExpert || apiBearerToken.trim() ? 'api' : 'demo'
  );
  const [name, setName] = useState('');
  const [moduleId, setModuleId] = useState<MonitoringModuleId>(currentExpert.modules[0] || 'software');
  const [years, setYears] = useState(5);
  const [level, setLevel] = useState<ExpertSkillEntry['level']>('principal');

  const handleAdd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const entry: ExpertSkillEntry = {
      id: `sk-${Date.now()}`,
      name: name.trim(),
      moduleId,
      years: Number(years) || 1,
      level,
    };
    const nextEntries = [entry, ...currentExpert.skillEntries];
    updateExpertProfile(currentExpert.id, {
      skillEntries: nextEntries,
      skills: Array.from(new Set([entry.name, ...currentExpert.skills])),
    });
    setName('');
    pushToast(t('مهارت جدید اضافه شد.', 'Skill added to competency matrix.'), 'success');
  };

  const handleRemove = (id: string) => {
    const nextEntries = currentExpert.skillEntries.filter((s) => s.id !== id);
    updateExpertProfile(currentExpert.id, {
      skillEntries: nextEntries,
      skills: nextEntries.map((s) => s.name),
    });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('ماتریس توانمندی‌ها', 'Competency Matrix')}
        title={t('مهارت‌ها و عمق تجربه فنی', 'Skills & Technical Experience')}
        subtitle={t('مهارت‌های ساختاریافته مستقیماً در الگوریتم تطابق درخواست‌های سازمان استفاده می‌شوند.', 'Structured competencies power deterministic matching with organization incident requests.')}
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <ExpertProfileSubNav active="skills" />
        <DataModeToggle mode={dataSourceMode} onChange={setDataSourceMode} />
      </div>

      {dataSourceMode === 'api' ? (
        <LiveExpertWorkspacePanel defaultFocus="profile" />
      ) : (
        <>
      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'تغییرات این بخش در فضای دمو ذخیره می‌شود؛ برای مدیریت مهارت‌های واقعی از حالت API زنده بکند استفاده کنید.',
            'Entries below reflect the local demo sandbox. Switch to Live Backend API mode above to persist backend profile & skills.'
          )}
        />
      )}

      <form onSubmit={handleAdd} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-5 gap-3 items-end text-xs">
        <label className="space-y-1 sm:col-span-2 block">
          <span className="font-bold">{t('نام مهارت', 'Skill Name')}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="eBPF / PgBouncer / WAF" className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        </label>
        <label className="space-y-1 block">
          <span className="font-bold">{t('ماژول مرتبط', 'Module')}</span>
          <select value={moduleId} onChange={(e) => setModuleId(e.target.value as MonitoringModuleId)} className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
            {CANONICAL_MODULES.map((m) => (
              <option key={m.id} value={m.id}>{m.shortTitle[lang]}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1 block">
          <span className="font-bold">{t('سطح / سال', 'Years & Level')}</span>
          <div className="flex gap-1.5">
            <input type="number" min={1} max={30} value={years} onChange={(e) => setYears(Number(e.target.value))} className="w-16 px-2 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
            <select value={level} onChange={(e) => setLevel(e.target.value as ExpertSkillEntry['level'])} className="flex-1 px-2 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
              <option value="advanced">Advanced</option>
              <option value="principal">Principal</option>
              <option value="architect">Architect</option>
            </select>
          </div>
        </label>
        <button type="submit" className="py-2 px-4 rounded-xl bg-emerald-600 text-white font-bold flex items-center justify-center gap-1.5 cursor-pointer">
          <Plus className="w-4 h-4" />
          <span>{t('افزودن', 'Add Skill')}</span>
        </button>
      </form>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {currentExpert.skillEntries.map((sk) => {
          const mod = getModuleMeta(sk.moduleId);
          return (
            <div key={sk.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-start justify-between gap-3">
              <div className="space-y-1.5">
                <div className="flex items-center gap-2">
                  <Award className="w-4 h-4 text-emerald-500" />
                  <h3 className="text-sm font-extrabold">{sk.name}</h3>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <StatusBadge label={mod.shortTitle[lang]} tone="info" />
                  <StatusBadge label={`${sk.years}y • ${sk.level.toUpperCase()}`} tone="neutral" mono />
                </div>
              </div>
              <button
                type="button"
                onClick={() => handleRemove(sk.id)}
                className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-500/10 cursor-pointer"
                title={t('حذف', 'Remove')}
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          );
        })}
      </div>
        </>
      )}
    </div>
  );
};

export const ExpertEmploymentPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { updateExpertProfile } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const [company, setCompany] = useState('');
  const [role, setRole] = useState('');
  const [period, setPeriod] = useState('2023–Present');
  const [highlights, setHighlights] = useState('');

  const handleAdd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!company.trim() || !role.trim()) return;
    const item: ExpertEmploymentEntry = {
      id: `emp-${Date.now()}`,
      company: company.trim(),
      role: role.trim(),
      period,
      highlights: highlights.trim() || 'Production reliability & incident leadership.',
    };
    updateExpertProfile(currentExpert.id, {
      employmentHistory: [item, ...currentExpert.employmentHistory],
    });
    setCompany('');
    setRole('');
    setHighlights('');
    pushToast(t('سابقه شغلی اضافه شد.', 'Employment entry added.'), 'success');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('سوابق کاری', 'Employment Record')}
        title={t('سوابق شغلی و عملیاتی', 'Employment History')}
        subtitle={t('تجربه کاری عملیاتی در محیط‌های تولیدی به سازمان‌ها در انتخاب متخصص مطمئن کمک می‌کند.', 'Verified production engineering track record displayed on your public/organization profile.')}
      />

      <ExpertProfileSubNav active="employment" />

      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'سوابق شغلی این صفحه در فضای دمو ذخیره می‌شود و بخشی از پروفایل بکند شما نیست.',
            'Employment entries in this view belong to the browser demo sandbox.'
          )}
        />
      )}

      <form onSubmit={handleAdd} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <input value={company} onChange={(e) => setCompany(e.target.value)} placeholder={t('نام شرکت / سازمان', 'Company Name')} className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        <input value={role} onChange={(e) => setRole(e.target.value)} placeholder={t('سمت', 'Role / Title')} className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2021–2025" className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
        <input value={highlights} onChange={(e) => setHighlights(e.target.value)} placeholder={t('دستاورد کلیدی', 'Key production achievement')} className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        <button type="submit" className="sm:col-span-2 py-2 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
          {t('افزودن سابقه شغلی', 'Add Employment Entry')}
        </button>
      </form>

      <div className="space-y-3">
        {currentExpert.employmentHistory.length === 0 ? (
          <EmptyState title={t('سابقه‌ای ثبت نشده', 'No Employment History Yet')} description={t('اولین سابقه شغلی خود را از فرم بالا اضافه کنید.', 'Add your prior engineering roles above.')} />
        ) : (
          currentExpert.employmentHistory.map((item) => (
            <div key={item.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex items-start justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Briefcase className="w-4 h-4 text-emerald-500" />
                  <h3 className="text-sm font-extrabold">{item.role} — {item.company}</h3>
                </div>
                <p className="text-[11px] font-mono text-[var(--text-muted)]">{item.period}</p>
                <p className="text-xs text-[var(--text-secondary)]">{item.highlights}</p>
              </div>
              <button
                type="button"
                onClick={() =>
                  updateExpertProfile(currentExpert.id, {
                    employmentHistory: currentExpert.employmentHistory.filter((x) => x.id !== item.id),
                  })
                }
                className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-500/10 cursor-pointer"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
};

export const ExpertCredentialsPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { updateExpertProfile } = usePlatformStore();
  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  const [title, setTitle] = useState('');
  const [issuer, setIssuer] = useState('');
  const [year, setYear] = useState('2026');
  const [credentialCode, setCredentialCode] = useState('');

  const handleSubmitCred = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !credentialCode.trim()) return;
    const cred: ExpertCredential = {
      id: `cred-${Date.now()}`,
      title: title.trim(),
      issuer: issuer.trim() || 'Accredited Issuer',
      year,
      credentialCode: credentialCode.trim(),
      status: 'pending',
    };
    updateExpertProfile(currentExpert.id, {
      credentialEntries: [cred, ...currentExpert.credentialEntries],
      certifications: Array.from(new Set([cred.title, ...currentExpert.certifications])),
    });
    setTitle('');
    setIssuer('');
    setCredentialCode('');
    pushToast(t('مدرک جدید برای بررسی مدیر کل پلتفرم ثبت شد.', 'Credential queued for Platform Admin verification.'), 'info');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t('مدارک و احراز صلاحیت', 'Credentials & Verification')}
        title={t('مدارک حرفه‌ای و وضعیت احراز صلاحیت', 'Credentials & Verification Status')}
        subtitle={t(
          'وضعیت نهایی تایید صلاحیت منحصراً توسط مدیر کل پلتفرم (Platform Admin) کنترل می‌شود.',
          'Overall verification badge is governed strictly by Platform Admin credential review.'
        )}
      />

      <ExpertProfileSubNav active="credentials" />

      {!isDemoExpert && (
        <DemoNotice
          text={t(
            'بررسی وضعیت احراز صلاحیت زنده بکند در صفحه پروفایل (حالت API زنده بکند) نمایش داده می‌شود.',
            'Live backend verification standing is shown under Profile -> Live Backend API; credential form below updates the demo sandbox.'
          )}
        />
      )}

      <div className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <CheckCircle2 className={`w-6 h-6 ${currentExpert.verificationStatus === 'verified' ? 'text-emerald-500' : 'text-amber-500'}`} />
          <div>
            <p className="text-xs font-extrabold">{t('وضعیت فعلی در پلتفرم', 'Current Platform Standing')}</p>
            <p className="text-[11px] text-[var(--text-secondary)]">
              NDA Accepted: {currentExpert.ndaAccepted ? 'Yes' : 'No'} • Joined: {currentExpert.joinedAt}
            </p>
          </div>
        </div>
        <StatusBadge
          label={currentExpert.verificationStatus.toUpperCase()}
          tone={toneFromSeverity(currentExpert.verificationStatus)}
          dot
        />
      </div>

      <form onSubmit={handleSubmitCred} className="p-5 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-4 gap-3 text-xs">
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('عنوان گواهینامه', 'Certification Title')} className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        <input value={issuer} onChange={(e) => setIssuer(e.target.value)} placeholder={t('مرجع صادرکننده', 'Issuer (CNCF / AWS / ISC2)')} className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]" />
        <input value={credentialCode} onChange={(e) => setCredentialCode(e.target.value)} placeholder="ID / Code" className="px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
        <div className="flex gap-2">
          <input value={year} onChange={(e) => setYear(e.target.value)} placeholder="Year" className="w-20 px-2 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono" />
          <button type="submit" className="flex-1 py-2 px-3 rounded-xl bg-emerald-600 text-white font-bold cursor-pointer">
            {t('ثبت مدرک', 'Submit')}
          </button>
        </div>
      </form>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {currentExpert.credentialEntries.map((c) => (
          <div key={c.id} className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-extrabold">{c.title}</h3>
              <StatusBadge label={c.status.toUpperCase()} tone={toneFromSeverity(c.status)} />
            </div>
            <p className="text-xs text-[var(--text-secondary)]">
              {c.issuer} • {c.year}
            </p>
            <p className="text-[11px] font-mono text-[var(--text-muted)]">Credential ID: {c.credentialCode}</p>
          </div>
        ))}
      </div>
    </div>
  );
};
