/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import { MonitoringModuleId, Organization } from '../../types';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { DemoNotice } from '../../components/ui/DemoNotice';
import { Briefcase, Building2, LogIn, Shield, UserCheck } from 'lucide-react';

export const LoginPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { demoAccounts } = usePlatformStore();
  const { loginWithEmail, switchDemoAccount } = useAuthSession();
  const navigate = useNavigate();

  const [email, setEmail] = useState('amir@hypershop.demo');
  const [error, setError] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const res = loginWithEmail(email);
    if (!res.ok) {
      setError(t('ایمیل در فهرست حساب‌های دمو یافت نشد. یکی از حساب‌های زیر را انتخاب کنید.', 'Email not found in demo directory. Use one of the demo accounts below.'));
      return;
    }
    pushToast(t(`خوش آمدید، ${res.account?.name}`, `Signed in as ${res.account?.name}`), 'success');
    navigate(res.defaultRoute || '/');
  };

  const handleQuickLogin = (accountId: string) => {
    const acc = switchDemoAccount(accountId);
    if (!acc) return;
    pushToast(t(`ورود سریع به حساب ${acc.name}`, `Signed in as ${acc.name}`), 'success');
    if (acc.isPlatformAdmin) navigate('/admin');
    else if (acc.orgMemberships.length > 0) navigate(`/org/${acc.orgMemberships[0].organizationSlug}/overview`);
    else if (acc.expertProfileId) navigate('/expert');
  };

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-10 space-y-8">
      <DemoNotice
        text={t(
          'ورود در این نسخه از طریق آداپتر نشست آزمایشی (Demo Session) انجام می‌شود و هر حساب صرفاً به محیط‌های مجاز خود دسترسی دارد.',
          'Authentication uses an isolated Frontend Demo Session adapter. Each persona strictly enters only the environments and tenants it belongs to.'
        )}
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <form
          onSubmit={handleSubmit}
          className="lg:col-span-5 p-6 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4"
        >
          <div className="space-y-1">
            <h1 className="text-xl font-extrabold">{t('ورود به LogBridge', 'Sign In to LogBridge')}</h1>
            <p className="text-xs text-[var(--text-secondary)]">
              {t('ایمیل یکی از حساب‌های دمو را وارد کنید یا از کارت‌های روبرو استفاده نمایید.', 'Enter a demo account email or pick a persona card.')}
            </p>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-bold block">{t('ایمیل سازمانی یا تخصصی', 'Account Email')}</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                setError('');
              }}
              className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono focus:outline-none focus:border-emerald-500"
            />
          </div>

          {error && <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{error}</p>}

          <button
            type="submit"
            className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
          >
            <LogIn className="w-4 h-4" />
            <span>{t('ورود به حساب', 'Sign In')}</span>
          </button>

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs">
            <Link to="/register-organization" className="text-emerald-600 dark:text-emerald-400 font-bold hover:underline">
              {t('ثبت سازمان جدید', 'Register Organization')}
            </Link>
            <Link to="/experts/apply" className="text-sky-600 dark:text-sky-400 font-bold hover:underline">
              {t('عضویت متخصص', 'Apply as Expert')}
            </Link>
          </div>
        </form>

        <div className="lg:col-span-7 space-y-3">
          <h2 className="text-sm font-extrabold">{t('حساب‌های دموی آماده بر اساس نقش و محیط', 'Quick Demo Personas (Strict Workspace Boundaries)')}</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {demoAccounts.map((acc) => (
              <button
                key={acc.id}
                type="button"
                onClick={() => handleQuickLogin(acc.id)}
                className="p-4 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 text-start transition space-y-2 cursor-pointer"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="w-8 h-8 rounded-xl bg-emerald-600 text-white font-mono font-bold text-xs flex items-center justify-center shrink-0">
                      {acc.avatar}
                    </span>
                    <div className="min-w-0">
                      <p className="text-xs font-extrabold truncate">{acc.name}</p>
                      <p className="text-[10px] font-mono text-[var(--text-muted)] truncate">{acc.email}</p>
                    </div>
                  </div>
                </div>
                <p className="text-[11px] text-[var(--text-secondary)] leading-snug">{acc.tagline[lang]}</p>
                <div className="flex flex-wrap gap-1">
                  {acc.environments
                    .filter((e) => e !== 'public')
                    .map((env) => (
                      <StatusBadge
                        key={env}
                        label={env.toUpperCase()}
                        tone={env === 'admin' ? 'purple' : env === 'expert' ? 'info' : 'success'}
                      />
                    ))}
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};

export const SignupChoicePage: React.FC = () => {
  const { t } = useUiPreferences();
  return (
    <div className="max-w-4xl mx-auto px-4 py-12 space-y-6">
      <div className="text-center space-y-2">
        <h1 className="text-2xl font-extrabold">{t('ساخت حساب در LogBridge', 'Create Your LogBridge Account')}</h1>
        <p className="text-xs text-[var(--text-secondary)]">
          {t('مسیر ثبت‌نام را بر اساس نقش سازمانی یا تخصصی خود انتخاب کنید.', 'Choose your registration flow.')}
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <Link
          to="/register-organization"
          className="p-6 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-emerald-500 transition space-y-3"
        >
          <Building2 className="w-8 h-8 text-emerald-500" />
          <h2 className="text-base font-extrabold">{t('ثبت‌نام سازمان (Organization)', 'Register an Organization')}</h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            {t('راه‌اندازی کنسول عملیات، تعریف سرویس‌ها و اتصال ابزارهای پایش.', 'Provision an Organization Console, onboard services, and manage incidents.')}
          </p>
        </Link>
        <Link
          to="/experts/apply"
          className="p-6 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-sky-500 transition space-y-3"
        >
          <Briefcase className="w-8 h-8 text-sky-500" />
          <h2 className="text-base font-extrabold">{t('درخواست عضویت متخصص فنی', 'Apply as a Technical Expert')}</h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            {t('ارسال مدارک و مهارت‌ها جهت بررسی توسط مدیر پلتفرم و دریافت پرونده‌های پالایش‌شده.', 'Submit credentials for Platform Admin verification and respond to sanitized requests.')}
          </p>
        </Link>
      </div>
    </div>
  );
};

const orgRegisterSchema = z.object({
  orgNameEn: z.string().min(2),
  industryEn: z.string().min(2),
  ownerName: z.string().min(2),
  ownerEmail: z.string().email(),
  planTier: z.enum(['starter', 'growth', 'enterprise']),
});

export const RegisterOrganizationPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { registerNewOrganization } = usePlatformStore();
  const { switchDemoAccount } = useAuthSession();
  const navigate = useNavigate();

  const [orgNameEn, setOrgNameEn] = useState('');
  const [orgNameFa, setOrgNameFa] = useState('');
  const [industryEn, setIndustryEn] = useState('SaaS & Cloud Software');
  const [ownerName, setOwnerName] = useState('');
  const [ownerEmail, setOwnerEmail] = useState('');
  const [planTier, setPlanTier] = useState<Organization['planTier']>('growth');
  const [err, setErr] = useState('');

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = orgRegisterSchema.safeParse({ orgNameEn, industryEn, ownerName, ownerEmail, planTier });
    if (!parsed.success) {
      setErr(t('لطفاً تمام فیلدهای الزامی را با فرمت صحیح وارد کنید.', 'Please enter valid organization name, owner name, and email.'));
      return;
    }
    const { account, organization } = registerNewOrganization({
      orgNameEn,
      orgNameFa: orgNameFa || orgNameEn,
      industryEn,
      ownerName,
      ownerEmail,
      planTier,
    });
    switchDemoAccount(account.id, account);
    pushToast(t(`سازمان ${organization.name.fa} ایجاد شد.`, `Organization ${organization.name.en} provisioned.`), 'success');
    navigate(`/org/${organization.slug}/onboarding`);
  };

  return (
    <div className="max-w-xl mx-auto px-4 py-10">
      <form
        onSubmit={handleCreate}
        className="p-7 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4"
      >
        <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400">
          <Building2 className="w-5 h-5" />
          <span className="font-mono text-xs font-bold">ORGANIZATION ONBOARDING</span>
        </div>
        <h1 className="text-xl font-extrabold">{t('ثبت‌نام سازمان جدید', 'Register New Organization')}</h1>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('نام انگلیسی سازمان *', 'Organization Name (EN) *')}</span>
            <input
              value={orgNameEn}
              onChange={(e) => setOrgNameEn(e.target.value)}
              placeholder="Acme FinTech"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('نام فارسی سازمان', 'Organization Name (FA)')}</span>
            <input
              value={orgNameFa}
              onChange={(e) => setOrgNameFa(e.target.value)}
              placeholder="فین‌تک آکمه"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('حوزه صنعت', 'Industry')}</span>
            <input
              value={industryEn}
              onChange={(e) => setIndustryEn(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('طرح اشتراک دمو', 'Demo Plan Tier')}</span>
            <select
              value={planTier}
              onChange={(e) => setPlanTier(e.target.value as Organization['planTier'])}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            >
              <option value="starter">Starter</option>
              <option value="growth">Growth</option>
              <option value="enterprise">Enterprise</option>
            </select>
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('نام مالک حساب *', 'Owner Full Name *')}</span>
            <input
              value={ownerName}
              onChange={(e) => setOwnerName(e.target.value)}
              placeholder="Ali Rezaei"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('ایمیل مالک حساب *', 'Owner Email *')}</span>
            <input
              type="email"
              value={ownerEmail}
              onChange={(e) => setOwnerEmail(e.target.value)}
              placeholder="ali@acme.io"
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        {err && <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}

        <button
          type="submit"
          className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
        >
          {t('ساخت سازمان و ورود به ویزارد راه‌اندازی', 'Create Organization & Start Onboarding')}
        </button>
      </form>
    </div>
  );
};

export const ApplyAsExpertPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { registerNewExpertApplicant } = usePlatformStore();
  const { switchDemoAccount } = useAuthSession();
  const navigate = useNavigate();

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [titleEn, setTitleEn] = useState('Senior SRE & Database Consultant');
  const [hourlyRate, setHourlyRate] = useState('$90 / hr (Demo)');
  const [selectedModules, setSelectedModules] = useState<MonitoringModuleId[]>(['database']);
  const [skillsText, setSkillsText] = useState('PostgreSQL, Kubernetes, Linux');
  const [credentialTitle, setCredentialTitle] = useState('Certified Kubernetes Administrator');
  const [credentialCode, setCredentialCode] = useState('CKA-2026-1022');
  const [err, setErr] = useState('');

  const toggleMod = (id: MonitoringModuleId) => {
    setSelectedModules((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleApply = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !email.includes('@') || selectedModules.length === 0) {
      setErr(t('لطفاً نام، ایمیل معتبر و حداقل یک ماژول تخصصی را انتخاب کنید.', 'Enter valid name, email, and at least one module.'));
      return;
    }
    const { account } = registerNewExpertApplicant({
      name,
      email,
      titleEn,
      hourlyRate,
      modules: selectedModules,
      skills: skillsText.split(',').map((s) => s.trim()).filter(Boolean),
      credentialTitle,
      credentialCode,
    });
    switchDemoAccount(account.id, account);
    pushToast(
      t('درخواست شما ثبت و برای تایید به مدیر کل پلتفرم ارسال شد.', 'Application submitted to Platform Admin verification queue.'),
      'success'
    );
    navigate('/expert');
  };

  return (
    <div className="max-w-2xl mx-auto px-4 py-10">
      <form
        onSubmit={handleApply}
        className="p-7 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4"
      >
        <div className="flex items-center gap-2 text-sky-600 dark:text-sky-400">
          <UserCheck className="w-5 h-5" />
          <span className="font-mono text-xs font-bold">EXPERT VERIFICATION APPLICATION</span>
        </div>
        <h1 className="text-xl font-extrabold">{t('درخواست عضویت در شبکه متخصصان LogBridge', 'Apply to Join LogBridge Expert Network')}</h1>
        <p className="text-xs text-[var(--text-secondary)]">
          {t(
            'پس از ارسال فرم، وضعیت پروفایل شما «در انتظار تایید» خواهد بود تا مدیر کل پلتفرم مدارک شما را تایید کند.',
            'Upon submission, your profile stays Pending until reviewed and verified by a Platform Admin.'
          )}
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <label className="space-y-1 block">
            <span className="font-bold">{t('نام و نام خانوادگی *', 'Full Name *')}</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('ایمیل *', 'Email *')}</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان تخصصی', 'Headline Title')}</span>
            <input
              value={titleEn}
              onChange={(e) => setTitleEn(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('نرخ ساعتی پیشنهادی (دمو)', 'Proposed Rate (Demo)')}</span>
            <input
              value={hourlyRate}
              onChange={(e) => setHourlyRate(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('عنوان مدرک جهت احراز', 'Credential Title')}</span>
            <input
              value={credentialTitle}
              onChange={(e) => setCredentialTitle(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
            />
          </label>
          <label className="space-y-1 block">
            <span className="font-bold">{t('کد گواهینامه', 'Credential ID')}</span>
            <input
              value={credentialCode}
              onChange={(e) => setCredentialCode(e.target.value)}
              className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
            />
          </label>
        </div>

        <div className="space-y-2 text-xs">
          <span className="font-bold block">{t('ماژول‌های تخصصی', 'Specialized Modules')}</span>
          <div className="flex flex-wrap gap-2">
            {CANONICAL_MODULES.map((m) => (
              <button
                type="button"
                key={m.id}
                onClick={() => toggleMod(m.id)}
                className={`px-3 py-1.5 rounded-xl border text-xs font-bold cursor-pointer ${
                  selectedModules.includes(m.id)
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
                }`}
              >
                {m.shortTitle[lang]}
              </button>
            ))}
          </div>
        </div>

        <label className="space-y-1 block text-xs">
          <span className="font-bold">{t('مهارت‌ها (با کاما جدا کنید)', 'Skills (comma-separated)')}</span>
          <input
            value={skillsText}
            onChange={(e) => setSkillsText(e.target.value)}
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
          />
        </label>

        {err && <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}

        <button
          type="submit"
          className="w-full py-2.5 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-bold cursor-pointer flex items-center justify-center gap-2"
        >
          <Shield className="w-4 h-4" />
          <span>{t('ارسال درخواست تایید صلاحیت', 'Submit Application for Review')}</span>
        </button>
      </form>
    </div>
  );
};
