/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { useAuthSession } from '../../context/AuthSessionContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { CANONICAL_MODULES } from '../../demo/modulesMeta';
import { MonitoringModuleId, Organization } from '../../types';
import {
  confirmEmailVerification,
  confirmPasswordReset,
  createBackendOrganization,
  registerBackendUser,
  requestEmailVerification,
  requestPasswordReset,
} from '../../services/authApiService';
import { saveOwnExpertProfile } from '../../services/collaborationApiService';
import { StatusBadge } from '../../components/ui/StatusBadge';
import { DemoNotice } from '../../components/ui/DemoNotice';
import {
  Briefcase,
  Building2,
  CheckCircle2,
  KeyRound,
  LogIn,
  MailCheck,
  Shield,
  UserCheck,
} from 'lucide-react';

function resolveSafeRedirectTarget(
  candidate: unknown,
  fallback: string,
  opts: { isPlatformAdmin: boolean; allowedOrgSlugs: string[]; allowExpert: boolean }
): string {
  if (typeof candidate !== 'string') return fallback;
  const trimmed = candidate.trim();
  // Block absolute URLs, protocol-relative URLs, backslashes, and auth loops.
  if (
    !trimmed.startsWith('/') ||
    trimmed.startsWith('//') ||
    trimmed.includes('\\') ||
    trimmed.startsWith('/login')
  ) {
    return fallback;
  }
  if (trimmed.startsWith('/admin')) {
    return opts.isPlatformAdmin ? trimmed : fallback;
  }
  if (trimmed.startsWith('/expert')) {
    return opts.allowExpert ? trimmed : fallback;
  }
  const orgMatch = trimmed.match(/^\/org\/([^/?#]+)/);
  if (orgMatch) {
    return opts.allowedOrgSlugs.includes(orgMatch[1]) ? trimmed : fallback;
  }
  return trimmed;
}

export const LoginPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { demoAccounts } = usePlatformStore();
  const { loginWithEmail, loginBackend, switchDemoAccount } = useAuthSession();
  const navigate = useNavigate();
  const location = useLocation();
  const requestedFrom = (location.state as { from?: unknown } | null)?.from;

  const [authTab, setAuthTab] = useState<'backend' | 'demo'>('backend');

  // Live backend sign-in state
  const [backendEmail, setBackendEmail] = useState('');
  const [backendPassword, setBackendPassword] = useState('');
  const [backendBusy, setBackendBusy] = useState(false);
  const [backendError, setBackendError] = useState('');

  // Inline verification & password reset utilities
  const [helperPanel, setHelperPanel] = useState<'none' | 'verify' | 'reset'>('none');
  const [verifyToken, setVerifyToken] = useState('');
  const [verifyMessage, setVerifyMessage] = useState('');
  const [resetEmail, setResetEmail] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [resetNewPassword, setResetNewPassword] = useState('');
  const [resetMessage, setResetMessage] = useState('');

  // Demo quick email login state
  const [demoEmail, setDemoEmail] = useState('amir@hypershop.demo');
  const [demoError, setDemoError] = useState('');

  const handleBackendSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBackendError('');
    if (!backendEmail.trim() || !backendPassword) {
      setBackendError(
        t('ایمیل و رمز عبور حساب بکند الزامی است.', 'Backend email and password are required.')
      );
      return;
    }
    setBackendBusy(true);
    try {
      const outcome = await loginBackend(backendEmail.trim(), backendPassword);
      setBackendPassword('');
      pushToast(
        t(`ورود بکند برای ${outcome.user.email} انجام شد.`, `Signed in to backend as ${outcome.user.email}.`),
        'success'
      );
      const targetRoute = resolveSafeRedirectTarget(requestedFrom, outcome.defaultRoute, {
        isPlatformAdmin: Boolean(outcome.user.is_platform_admin),
        allowedOrgSlugs: outcome.organizations.map((entry) => entry.organization.slug),
        allowExpert: true,
      });
      navigate(targetRoute, { replace: true });
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : String(err));
    } finally {
      setBackendBusy(false);
    }
  };

  const handleConfirmEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    setBackendError('');
    setVerifyMessage('');
    if (!verifyToken.trim()) {
      setBackendError(t('توکن تایید ایمیل را وارد کنید.', 'Enter the email verification token.'));
      return;
    }
    setBackendBusy(true);
    try {
      const res = await confirmEmailVerification(verifyToken.trim());
      setVerifyMessage(
        t(`ایمیل ${res.user.email} تایید شد. اکنون می‌توانید وارد شوید.`, `Email ${res.user.email} verified. You can now sign in.`)
      );
      setVerifyToken('');
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : String(err));
    } finally {
      setBackendBusy(false);
    }
  };

  const handleResendVerification = async () => {
    setBackendError('');
    setVerifyMessage('');
    if (!backendEmail.trim()) {
      setBackendError(t('ابتدا ایمیل خود را در فیلد بالا وارد کنید.', 'Enter your email address above first.'));
      return;
    }
    setBackendBusy(true);
    try {
      const res = await requestEmailVerification(backendEmail.trim());
      setVerifyMessage(res.detail);
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : String(err));
    } finally {
      setBackendBusy(false);
    }
  };

  const handleRequestReset = async () => {
    setBackendError('');
    setResetMessage('');
    if (!resetEmail.trim()) {
      setBackendError(t('ایمیل بازیابی رمز عبور را وارد کنید.', 'Enter the account email for password reset.'));
      return;
    }
    setBackendBusy(true);
    try {
      const res = await requestPasswordReset(resetEmail.trim());
      setResetMessage(res.detail);
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : String(err));
    } finally {
      setBackendBusy(false);
    }
  };

  const handleConfirmReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setBackendError('');
    setResetMessage('');
    if (!resetToken.trim() || !resetNewPassword) {
      setBackendError(t('توکن بازیابی و رمز عبور جدید را وارد کنید.', 'Provide reset token and new password.'));
      return;
    }
    setBackendBusy(true);
    try {
      const res = await confirmPasswordReset({
        token: resetToken.trim(),
        new_password: resetNewPassword,
      });
      setResetMessage(res.detail);
      setResetToken('');
      setResetNewPassword('');
    } catch (err) {
      setBackendError(err instanceof Error ? err.message : String(err));
    } finally {
      setBackendBusy(false);
    }
  };

  const handleDemoSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const res = loginWithEmail(demoEmail);
    if (!res.ok) {
      setDemoError(
        t(
          'ایمیل در فهرست حساب‌های دمو یافت نشد. یکی از کارت‌های روبرو را انتخاب کنید.',
          'Email not found in demo directory. Use one of the demo persona cards.'
        )
      );
      return;
    }
    pushToast(t(`خوش آمدید، ${res.account?.name}`, `Signed in as ${res.account?.name}`), 'success');
    const fallback = res.defaultRoute || '/';
    const targetRoute = resolveSafeRedirectTarget(requestedFrom, fallback, {
      isPlatformAdmin: Boolean(res.account?.isPlatformAdmin),
      allowedOrgSlugs: (res.account?.orgMemberships || []).map((m) => m.organizationSlug),
      allowExpert: Boolean(res.account?.environments.includes('expert') && res.account?.expertProfileId),
    });
    navigate(targetRoute, { replace: true });
  };

  const handleQuickLogin = (accountId: string) => {
    const acc = switchDemoAccount(accountId);
    if (!acc) return;
    pushToast(t(`ورود سریع به حساب ${acc.name}`, `Signed in as ${acc.name}`), 'success');
    const fallback = acc.isPlatformAdmin
      ? '/admin'
      : acc.orgMemberships.length > 0
      ? `/org/${acc.orgMemberships[0].organizationSlug}/overview`
      : acc.expertProfileId
      ? '/expert'
      : '/';
    const targetRoute = resolveSafeRedirectTarget(requestedFrom, fallback, {
      isPlatformAdmin: Boolean(acc.isPlatformAdmin),
      allowedOrgSlugs: acc.orgMemberships.map((m) => m.organizationSlug),
      allowExpert: Boolean(acc.environments.includes('expert') && acc.expertProfileId),
    });
    navigate(targetRoute, { replace: true });
  };

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-10 space-y-8">
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-5 p-6 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
          <div className="space-y-1">
            <h1 className="text-xl font-extrabold">{t('ورود به LogBridge', 'Sign In to LogBridge')}</h1>
            <p className="text-xs text-[var(--text-secondary)]">
              {t(
                'با حساب واقعی بکند (JWT در حافظه + کوکی HttpOnly) وارد شوید یا برای ارزیابی سریع یکی از حساب‌های دمو را برگزینید.',
                'Authenticate against the Live Backend API (memory-only JWT + HttpOnly refresh) or launch a Demo Persona.'
              )}
            </p>
          </div>

          <div className="inline-flex w-full items-center gap-1 p-1 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
            <button
              type="button"
              onClick={() => setAuthTab('backend')}
              className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer transition ${
                authTab === 'backend'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)]'
              }`}
            >
              {t('حساب بکند زنده', 'Live Backend')}
            </button>
            <button
              type="button"
              onClick={() => setAuthTab('demo')}
              className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer transition ${
                authTab === 'demo'
                  ? 'bg-emerald-600 text-white'
                  : 'text-[var(--text-secondary)]'
              }`}
            >
              {t('حساب دمو (آفلاین)', 'Demo Persona')}
            </button>
          </div>

          {authTab === 'backend' ? (
            <div className="space-y-4">
              <form onSubmit={handleBackendSubmit} className="space-y-3">
                <div className="space-y-1.5">
                  <label htmlFor="login-backend-email" className="text-xs font-bold block">
                    {t('ایمیل حساب بکند', 'Account Email')}
                  </label>
                  <input
                    id="login-backend-email"
                    type="email"
                    required
                    value={backendEmail}
                    onChange={(e) => {
                      setBackendEmail(e.target.value);
                      setBackendError('');
                    }}
                    placeholder="ops@company.com"
                    className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono focus:outline-none focus:border-emerald-500"
                  />
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="login-backend-password" className="text-xs font-bold block">
                    {t('رمز عبور', 'Password')}
                  </label>
                  <input
                    id="login-backend-password"
                    type="password"
                    required
                    value={backendPassword}
                    onChange={(e) => {
                      setBackendPassword(e.target.value);
                      setBackendError('');
                    }}
                    placeholder="••••••••••••"
                    className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono focus:outline-none focus:border-emerald-500"
                  />
                </div>

                {backendError && (
                  <p role="alert" className="text-xs text-rose-600 dark:text-rose-400 font-semibold">
                    {backendError}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={backendBusy}
                  className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-60"
                >
                  <LogIn className="w-4 h-4" />
                  <span>{backendBusy ? t('در حال ورود...', 'Signing in...') : t('ورود به بکند', 'Sign In to Backend')}</span>
                </button>
              </form>

              <div className="flex items-center justify-between gap-2 text-[11px] font-semibold">
                <button
                  type="button"
                  onClick={() => setHelperPanel((p) => (p === 'verify' ? 'none' : 'verify'))}
                  className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300 hover:underline cursor-pointer"
                >
                  <MailCheck className="w-3.5 h-3.5" />
                  <span>{t('تایید توکن ایمیل', 'Verify Email Token')}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setHelperPanel((p) => (p === 'reset' ? 'none' : 'reset'))}
                  className="inline-flex items-center gap-1 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:underline cursor-pointer"
                >
                  <KeyRound className="w-3.5 h-3.5" />
                  <span>{t('بازیابی رمز عبور', 'Reset Password')}</span>
                </button>
              </div>

              {helperPanel === 'verify' && (
                <form
                  onSubmit={handleConfirmEmail}
                  className="p-3.5 rounded-2xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2.5 text-xs"
                >
                  <p className="font-bold">{t('تایید ایمیل با توکن تک‌مصرف', 'Confirm Email Verification Token')}</p>
                  <input
                    aria-label={t('توکن تایید ایمیل', 'Verification token')}
                    value={verifyToken}
                    onChange={(e) => setVerifyToken(e.target.value)}
                    placeholder="Paste verification token"
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                  <div className="flex items-center gap-2">
                    <button
                      type="submit"
                      disabled={backendBusy}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                    >
                      {t('تایید ایمیل', 'Confirm Email')}
                    </button>
                    <button
                      type="button"
                      disabled={backendBusy}
                      onClick={() => void handleResendVerification()}
                      className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] font-semibold cursor-pointer"
                    >
                      {t('ارسال مجدد ایمیل', 'Resend Link')}
                    </button>
                  </div>
                  {verifyMessage && (
                    <p className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">{verifyMessage}</p>
                  )}
                </form>
              )}

              {helperPanel === 'reset' && (
                <form
                  onSubmit={handleConfirmReset}
                  className="p-3.5 rounded-2xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-2.5 text-xs"
                >
                  <p className="font-bold">{t('درخواست و تایید بازیابی رمز عبور', 'Request & Confirm Password Reset')}</p>
                  <div className="flex gap-2">
                    <input
                      type="email"
                      value={resetEmail}
                      onChange={(e) => setResetEmail(e.target.value)}
                      placeholder="Account email"
                      className="flex-1 px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                    />
                    <button
                      type="button"
                      disabled={backendBusy}
                      onClick={() => void handleRequestReset()}
                      className="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] font-bold cursor-pointer"
                    >
                      {t('ارسال لینک', 'Send Reset')}
                    </button>
                  </div>
                  <input
                    value={resetToken}
                    onChange={(e) => setResetToken(e.target.value)}
                    placeholder="Reset token"
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                  <input
                    type="password"
                    value={resetNewPassword}
                    onChange={(e) => setResetNewPassword(e.target.value)}
                    placeholder="New password"
                    className="w-full px-3 py-1.5 rounded-lg bg-[var(--bg-card)] border border-[var(--border-subtle)] font-mono"
                  />
                  <button
                    type="submit"
                    disabled={backendBusy}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold cursor-pointer"
                  >
                    {t('تغییر رمز عبور', 'Confirm Reset')}
                  </button>
                  {resetMessage && (
                    <p className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">{resetMessage}</p>
                  )}
                </form>
              )}
            </div>
          ) : (
            <form onSubmit={handleDemoSubmit} className="space-y-3">
              <div className="space-y-1.5">
                <label htmlFor="login-demo-email" className="text-xs font-bold block">
                  {t('ایمیل حساب دمو', 'Demo Account Email')}
                </label>
                <input
                  id="login-demo-email"
                  type="email"
                  required
                  value={demoEmail}
                  onChange={(e) => {
                    setDemoEmail(e.target.value);
                    setDemoError('');
                  }}
                  className="w-full px-3.5 py-2.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-mono focus:outline-none focus:border-emerald-500"
                />
              </div>

              {demoError && <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{demoError}</p>}

              <button
                type="submit"
                className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
              >
                <LogIn className="w-4 h-4" />
                <span>{t('ورود به حساب دمو', 'Sign In to Demo Persona')}</span>
              </button>
            </form>
          )}

          <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between text-xs">
            <Link to="/register-organization" className="text-emerald-600 dark:text-emerald-400 font-bold hover:underline">
              {t('ثبت سازمان جدید', 'Register Organization')}
            </Link>
            <Link to="/experts/apply" className="text-sky-600 dark:text-sky-400 font-bold hover:underline">
              {t('عضویت متخصص', 'Apply as Expert')}
            </Link>
          </div>
        </div>

        <div className="lg:col-span-7 space-y-3">
          <DemoNotice
            text={t(
              'کارت‌های روبرو حساب‌های دموی ایزوله هستند که داده‌های نمایشی مرورگر را با مرزهای دقیق نقش و محیط شبیه‌سازی می‌کنند.',
              'Quick Demo Personas run in an isolated browser sandbox with strict tenant/module boundaries—ideal for evaluating workflows without a live database.'
            )}
          />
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
  const { isBackendAuthenticated, backendUser } = useAuthSession();

  return (
    <div className="max-w-4xl mx-auto px-4 py-12 space-y-6">
      <div className="text-center space-y-2">
        <h1 className="text-2xl font-extrabold">
          {isBackendAuthenticated
            ? t('راه‌اندازی محیط کار بکند', 'Choose Your Backend Workspace')
            : t('ساخت حساب در LogBridge', 'Create Your LogBridge Account')}
        </h1>
        <p className="text-xs text-[var(--text-secondary)]">
          {isBackendAuthenticated && backendUser
            ? t(
                `حساب ${backendUser.email} متصل است اما هنوز سازمانی برای آن ثبت نشده است. سازمان بسازید یا به میزکار متخصصان بروید.`,
                `Signed in as ${backendUser.email}. Create an Organization or enter the Expert Workspace to publish your specialist profile.`
              )
            : t('مسیر ثبت‌نام را بر اساس نقش سازمانی یا تخصصی خود انتخاب کنید.', 'Choose your registration flow.')}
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
          to={isBackendAuthenticated ? '/expert/profile' : '/experts/apply'}
          className="p-6 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] hover:border-sky-500 transition space-y-3"
        >
          <Briefcase className="w-8 h-8 text-sky-500" />
          <h2 className="text-base font-extrabold">{t('درخواست عضویت متخصص فنی', 'Apply as a Technical Expert')}</h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            {t('ایجاد پروفایل متخصص و پاسخ‌گویی به پرونده‌های پالایش‌شده سازمان‌ها.', 'Create your specialist profile and respond to sanitized incident collaboration invitations.')}
          </p>
        </Link>
      </div>
    </div>
  );
};

const demoOrgRegisterSchema = z.object({
  orgNameEn: z.string().min(2),
  industryEn: z.string().min(2),
  ownerName: z.string().min(2),
  ownerEmail: z.string().email(),
  planTier: z.enum(['starter', 'growth', 'enterprise']),
});

export const RegisterOrganizationPage: React.FC = () => {
  const { t, pushToast } = useUiPreferences();
  const { registerNewOrganization } = usePlatformStore();
  const {
    switchDemoAccount,
    isBackendAuthenticated,
    apiBearerToken,
    backendUser,
    loginBackend,
    refreshBackendWorkspaceContext,
  } = useAuthSession();
  const navigate = useNavigate();

  const [mode, setMode] = useState<'backend' | 'demo'>('backend');

  // Shared org fields
  const [orgNameEn, setOrgNameEn] = useState('');
  const [orgNameFa, setOrgNameFa] = useState('');
  const [industryEn, setIndustryEn] = useState('SaaS & Cloud Software');
  const [ownerName, setOwnerName] = useState('');
  const [ownerEmail, setOwnerEmail] = useState('');
  const [password, setPassword] = useState('');
  const [planTier, setPlanTier] = useState<Organization['planTier']>('growth');

  // Backend email verification confirmation step state
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState('');
  const [verificationToken, setVerificationToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const handleBackendProvision = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    if (orgNameEn.trim().length < 2) {
      setErr(t('نام سازمان باید حداقل ۲ کاراکتر باشد.', 'Organization name must be at least 2 characters.'));
      return;
    }

    setBusy(true);
    try {
      if (isBackendAuthenticated) {
        const created = await createBackendOrganization(
          {
            name: orgNameEn.trim(),
            industry: industryEn.trim(),
            primary_contact_email: backendUser?.email || ownerEmail.trim() || undefined,
          },
          { bearerToken: apiBearerToken.trim() || undefined }
        );
        await refreshBackendWorkspaceContext(apiBearerToken.trim() || undefined);
        pushToast(
          t(`سازمان ${created.organization.name} در بکند ساخته شد.`, `Organization ${created.organization.name} created.`),
          'success'
        );
        navigate(`/org/${created.organization.slug}/overview`);
        return;
      }

      if (!ownerEmail.includes('@') || password.length < 8) {
        setErr(
          t(
            'برای ثبت حساب بکند، ایمیل معتبر و رمز عبور حداقل ۸ کاراکتری وارد کنید.',
            'Enter a valid owner email and password (minimum 8 characters).'
          )
        );
        return;
      }

      const reg = await registerBackendUser({
        email: ownerEmail.trim(),
        password,
      });
      setPendingVerifyEmail(reg.user.email);
      pushToast(
        t(
          'حساب ساخته شد. لطفاً توکن تایید ایمیل را وارد کنید تا سازمان شما ایجاد شود.',
          'Account created. Enter your email verification token to finalize organization setup.'
        ),
        'info'
      );
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyAndCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    if (!verificationToken.trim()) {
      setErr(t('توکن تایید ایمیل الزامی است.', 'Email verification token is required.'));
      return;
    }
    setBusy(true);
    try {
      await confirmEmailVerification(verificationToken.trim());
      const outcome = await loginBackend(pendingVerifyEmail || ownerEmail.trim(), password);
      const token = outcome.access.trim();
      const created = await createBackendOrganization(
        {
          name: orgNameEn.trim(),
          industry: industryEn.trim(),
          primary_contact_email: outcome.user.email,
        },
        token ? { bearerToken: token } : undefined
      );
      await refreshBackendWorkspaceContext(token || undefined);
      pushToast(
        t(`ایمیل تایید شد و سازمان ${created.organization.name} ساخته شد.`, `Verified and provisioned ${created.organization.name}.`),
        'success'
      );
      navigate(`/org/${created.organization.slug}/overview`);
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const handleDemoCreate = (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    const parsed = demoOrgRegisterSchema.safeParse({ orgNameEn, industryEn, ownerName, ownerEmail, planTier });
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
    <div className="max-w-xl mx-auto px-4 py-10 space-y-4">
      <div className="p-7 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400">
          <Building2 className="w-5 h-5" />
          <span className="font-mono text-xs font-bold">ORGANIZATION ONBOARDING</span>
        </div>
        <h1 className="text-xl font-extrabold">{t('ثبت‌نام سازمان جدید', 'Register New Organization')}</h1>

        <div className="inline-flex w-full items-center gap-1 p-1 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
          <button
            type="button"
            onClick={() => {
              setMode('backend');
              setErr('');
            }}
            className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer ${
              mode === 'backend' ? 'bg-emerald-600 text-white' : 'text-[var(--text-secondary)]'
            }`}
          >
            {t('سازمان بکند زنده', 'Live Backend API')}
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('demo');
              setErr('');
            }}
            className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer ${
              mode === 'demo' ? 'bg-emerald-600 text-white' : 'text-[var(--text-secondary)]'
            }`}
          >
            {t('ساخت فوری دمو', 'Demo Sandbox')}
          </button>
        </div>

        {mode === 'backend' ? (
          pendingVerifyEmail ? (
            <form onSubmit={handleVerifyAndCreateOrg} className="space-y-4 text-xs">
              <div className="p-3.5 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 space-y-1">
                <p className="font-bold text-emerald-800 dark:text-emerald-200 flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{t(`حساب ${pendingVerifyEmail} ثبت شد`, `Account created for ${pendingVerifyEmail}`)}</span>
                </p>
                <p className="text-[var(--text-secondary)]">
                  {t(
                    'توکن تایید ایمیل ارسال‌شده را وارد کنید تا بلافاصله وارد شده و سازمان شما ایجاد شود.',
                    'Paste your email verification token to verify, sign in, and create your organization.'
                  )}
                </p>
              </div>
              <label className="space-y-1 block">
                <span className="font-bold">{t('توکن تایید ایمیل *', 'Email Verification Token *')}</span>
                <input
                  value={verificationToken}
                  onChange={(e) => setVerificationToken(e.target.value)}
                  placeholder="Verification token"
                  className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                />
              </label>
              {err && <p role="alert" className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}
              <button
                type="submit"
                disabled={busy}
                className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-60"
              >
                {busy ? t('در حال تایید و ساخت سازمان...', 'Verifying & Creating...') : t('تایید ایمیل و ساخت سازمان', 'Verify & Create Organization')}
              </button>
            </form>
          ) : (
            <form onSubmit={handleBackendProvision} className="space-y-4 text-xs">
              {isBackendAuthenticated && backendUser && (
                <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 font-semibold text-emerald-800 dark:text-emerald-200">
                  {t(`ساخت سازمان با حساب فعال ${backendUser.email}`, `Creating organization for signed-in user ${backendUser.email}`)}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1 block">
                  <span className="font-bold">{t('نام سازمان *', 'Organization Name *')}</span>
                  <input
                    value={orgNameEn}
                    onChange={(e) => setOrgNameEn(e.target.value)}
                    placeholder="Acme FinTech"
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
                {!isBackendAuthenticated && (
                  <>
                    <label className="space-y-1 block">
                      <span className="font-bold">{t('ایمیل مالک سازمان *', 'Owner Email *')}</span>
                      <input
                        type="email"
                        value={ownerEmail}
                        onChange={(e) => setOwnerEmail(e.target.value)}
                        placeholder="ali@acme.io"
                        className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                      />
                    </label>
                    <label className="space-y-1 block">
                      <span className="font-bold">{t('رمز عبور (حداقل ۸ کاراکتر) *', 'Password (min 8 chars) *')}</span>
                      <input
                        type="password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="••••••••••••"
                        className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                      />
                    </label>
                  </>
                )}
              </div>

              {err && <p role="alert" className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}

              <button
                type="submit"
                disabled={busy}
                className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-60"
              >
                {isBackendAuthenticated
                  ? t('ایجاد سازمان در بکند', 'Create Live Organization')
                  : t('ثبت‌نام حساب و ایجاد سازمان', 'Register Account & Continue')}
              </button>
            </form>
          )
        ) : (
          <form onSubmit={handleDemoCreate} className="space-y-4">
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
              {t('ساخت سازمان دمو و ورود به ویزارد راه‌اندازی', 'Create Demo Organization & Start Onboarding')}
            </button>
          </form>
        )}
      </div>
    </div>
  );
};

export const ApplyAsExpertPage: React.FC = () => {
  const { lang, t, pushToast } = useUiPreferences();
  const { registerNewExpertApplicant } = usePlatformStore();
  const {
    switchDemoAccount,
    isBackendAuthenticated,
    apiBearerToken,
    loginBackend,
    refreshBackendWorkspaceContext,
  } = useAuthSession();
  const navigate = useNavigate();

  const [mode, setMode] = useState<'backend' | 'demo'>('backend');

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [titleEn, setTitleEn] = useState('Senior SRE & Database Consultant');
  const [summaryText, setSummaryText] = useState(
    'Experienced in incident triage, Kubernetes reliability, and database performance diagnostics.'
  );
  const [hourlyRate, setHourlyRate] = useState('$90 / hr (Demo)');
  const [selectedModules, setSelectedModules] = useState<MonitoringModuleId[]>(['database']);
  const [skillsText, setSkillsText] = useState('PostgreSQL, Kubernetes, Linux');
  const [credentialTitle, setCredentialTitle] = useState('Certified Kubernetes Administrator');
  const [credentialCode, setCredentialCode] = useState('CKA-2026-1022');
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState('');
  const [verificationToken, setVerificationToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const toggleMod = (id: MonitoringModuleId) => {
    setSelectedModules((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleBackendApply = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    if (!titleEn.trim()) {
      setErr(t('عنوان تخصصی الزامی است.', 'Headline title is required.'));
      return;
    }
    setBusy(true);
    try {
      if (isBackendAuthenticated) {
        await saveOwnExpertProfile(
          {
            headline: titleEn.trim(),
            professional_summary: summaryText.trim(),
            availability_status: 'available',
          },
          { bearerToken: apiBearerToken.trim() || undefined },
          'POST'
        );
        await refreshBackendWorkspaceContext(apiBearerToken.trim() || undefined);
        pushToast(t('پروفایل متخصص بکند ثبت شد.', 'Live backend expert profile saved.'), 'success');
        navigate('/expert');
        return;
      }

      if (!email.includes('@') || password.length < 8) {
        setErr(t('ایمیل معتبر و رمز عبور حداقل ۸ کاراکتری وارد کنید.', 'Enter valid email and password (min 8 chars).'));
        return;
      }
      const reg = await registerBackendUser({ email: email.trim(), password });
      setPendingVerifyEmail(reg.user.email);
      pushToast(
        t('حساب ثبت شد؛ توکن تایید ایمیل را برای تکمیل پروفایل متخصص وارد کنید.', 'Account created. Enter verification token to activate expert profile.'),
        'info'
      );
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const handleBackendVerifyAndCreateExpert = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    if (!verificationToken.trim()) {
      setErr(t('توکن تایید ایمیل الزامی است.', 'Verification token is required.'));
      return;
    }
    setBusy(true);
    try {
      await confirmEmailVerification(verificationToken.trim());
      const outcome = await loginBackend(pendingVerifyEmail || email.trim(), password);
      const token = outcome.access.trim();
      await saveOwnExpertProfile(
        {
          headline: titleEn.trim(),
          professional_summary: summaryText.trim(),
          availability_status: 'available',
        },
        token ? { bearerToken: token } : {},
        'POST'
      );
      await refreshBackendWorkspaceContext(token || undefined);
      pushToast(t('پروفایل متخصص در بکند ایجاد شد.', 'Backend expert profile activated.'), 'success');
      navigate('/expert');
    } catch (error) {
      setErr(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const handleDemoApply = (e: React.FormEvent) => {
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
      <div className="p-7 rounded-3xl bg-[var(--bg-card)] border border-[var(--border-subtle)] space-y-4">
        <div className="flex items-center gap-2 text-sky-600 dark:text-sky-400">
          <UserCheck className="w-5 h-5" />
          <span className="font-mono text-xs font-bold">EXPERT VERIFICATION APPLICATION</span>
        </div>
        <h1 className="text-xl font-extrabold">{t('درخواست عضویت در شبکه متخصصان LogBridge', 'Apply to Join LogBridge Expert Network')}</h1>

        <div className="inline-flex w-full items-center gap-1 p-1 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
          <button
            type="button"
            onClick={() => {
              setMode('backend');
              setErr('');
            }}
            className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer ${
              mode === 'backend' ? 'bg-sky-600 text-white' : 'text-[var(--text-secondary)]'
            }`}
          >
            {t('پروفایل بکند زنده', 'Live Backend API')}
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('demo');
              setErr('');
            }}
            className={`flex-1 py-1.5 px-3 rounded-lg text-xs font-bold cursor-pointer ${
              mode === 'demo' ? 'bg-sky-600 text-white' : 'text-[var(--text-secondary)]'
            }`}
          >
            {t('حساب دمو', 'Demo Sandbox')}
          </button>
        </div>

        {mode === 'backend' ? (
          pendingVerifyEmail ? (
            <form onSubmit={handleBackendVerifyAndCreateExpert} className="space-y-4 text-xs">
              <p className="text-[var(--text-secondary)]">
                {t(`توکن تایید ایمیل ارسال‌شده به ${pendingVerifyEmail} را وارد کنید.`, `Enter verification token for ${pendingVerifyEmail} to finalize your expert profile.`)}
              </p>
              <input
                value={verificationToken}
                onChange={(e) => setVerificationToken(e.target.value)}
                placeholder="Verification token"
                className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
              />
              {err && <p role="alert" className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}
              <button
                type="submit"
                disabled={busy}
                className="w-full py-2.5 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-bold cursor-pointer"
              >
                {busy ? t('در حال ثبت...', 'Activating...') : t('تایید ایمیل و ورود به میزکار متخصص', 'Verify & Open Expert Workspace')}
              </button>
            </form>
          ) : (
            <form onSubmit={handleBackendApply} className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {!isBackendAuthenticated && (
                  <>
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
                      <span className="font-bold">{t('رمز عبور (حداقل ۸ کاراکتر) *', 'Password *')}</span>
                      <input
                        type="password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono"
                      />
                    </label>
                  </>
                )}
                <label className="space-y-1 block sm:col-span-2">
                  <span className="font-bold">{t('عنوان تخصصی *', 'Headline Title *')}</span>
                  <input
                    value={titleEn}
                    onChange={(e) => setTitleEn(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                </label>
                <label className="space-y-1 block sm:col-span-2">
                  <span className="font-bold">{t('خلاصه سوابق تخصصی', 'Professional Summary')}</span>
                  <textarea
                    rows={3}
                    value={summaryText}
                    onChange={(e) => setSummaryText(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]"
                  />
                </label>
              </div>
              {err && <p role="alert" className="text-xs text-rose-600 dark:text-rose-400 font-semibold">{err}</p>}
              <button
                type="submit"
                disabled={busy}
                className="w-full py-2.5 rounded-xl bg-sky-600 hover:bg-sky-700 text-white text-xs font-bold cursor-pointer flex items-center justify-center gap-2"
              >
                <Shield className="w-4 h-4" />
                <span>
                  {isBackendAuthenticated
                    ? t('ثبت پروفایل متخصص در بکند', 'Save Live Expert Profile')
                    : t('ثبت‌نام و ادامه به تایید ایمیل', 'Register & Continue')}
                </span>
              </button>
            </form>
          )
        ) : (
          <form onSubmit={handleDemoApply} className="space-y-4">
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
              <span>{t('ارسال درخواست تایید صلاحیت (دمو)', 'Submit Demo Application for Review')}</span>
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
