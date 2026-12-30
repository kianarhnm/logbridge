/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { LogBridgeLogo } from '../components/common/LogBridgeLogo';
import { ThemeLangControls } from '../components/common/ThemeLangControls';
import { useUiPreferences } from '../context/UiPreferencesContext';
import { useAuthSession } from '../context/AuthSessionContext';
import {
  Activity,
  Briefcase,
  ChevronDown,
  LogIn,
  LogOut,
  Menu,
  Shield,
  UserPlus,
  X,
} from 'lucide-react';

export const PublicLayout: React.FC = () => {
  const { t } = useUiPreferences();
  const {
    currentAccount,
    backendUser,
    backendOrgs,
    isAuthenticated,
    isBackendAuthenticated,
    logout,
  } = useAuthSession();
  const navigate = useNavigate();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [envMenuOpen, setEnvMenuOpen] = useState(false);

  const primaryNavLinks = [
    { to: '/features', label: t('ویژگی‌ها', 'Features') },
    { to: '/how-it-works', label: t('نحوه عملکرد', 'How It Works') },
    { to: '/security-demo', label: t('دموی امنیت', 'Security Demo') },
    { to: '/dossier', label: t('پرونده پروژه', 'Business Dossier') },
    { to: '/docs', label: t('مستندات', 'Docs') },
  ];

  const allNavLinks = [
    { to: '/', label: t('خانه', 'Home'), end: true },
    { to: '/how-it-works', label: t('نحوه عملکرد', 'How It Works') },
    { to: '/features', label: t('ویژگی‌ها', 'Features') },
    { to: '/domains', label: t('۶ ماژول', '6 Domains') },
    { to: '/security-demo', label: t('دموی امنیت', 'Security Demo') },
    { to: '/experts', label: t('متخصصان', 'Experts') },
    { to: '/pricing', label: t('تعرفه‌ها', 'Pricing') },
    { to: '/dossier', label: t('پرونده پروژه', 'Business Dossier') },
    { to: '/docs', label: t('مستندات', 'Docs') },
  ];

  const accountName =
    currentAccount?.name || backendUser?.email || (isBackendAuthenticated ? t('کاربر بکند', 'Backend User') : '');
  const accountEmail = currentAccount?.email || backendUser?.email || '';
  const accountAvatar =
    currentAccount?.avatar || (accountName ? accountName.slice(0, 2).toUpperCase() : 'LB');

  const orgLinks = [
    ...backendOrgs.map((entry) => ({
      id: entry.organization.id,
      slug: entry.organization.slug,
      name: entry.organization.name,
    })),
    ...(currentAccount?.orgMemberships || [])
      .filter((m) => !backendOrgs.some((b) => b.organization.slug === m.organizationSlug))
      .map((m) => ({
        id: m.organizationId,
        slug: m.organizationSlug,
        name: m.organizationName.en,
      })),
  ];

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex flex-col">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:start-2 focus:z-50 focus:px-4 focus:py-2 focus:rounded-lg focus:bg-emerald-700 focus:text-white focus:text-xs focus:font-semibold"
      >
        {t('پرش به محتوای اصلی', 'Skip to main content')}
      </a>

      {/* Public Top Navigation */}
      <header className="sticky top-0 z-40 border-b border-[var(--border-subtle)] bg-[var(--bg-card)]/95 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-6">
          <Link to="/" className="shrink-0">
            <LogBridgeLogo size="sm" showTagline={false} />
          </Link>

          {/* Desktop Public Nav — 5 concise single-line links */}
          <nav aria-label="Primary navigation" className="hidden lg:flex items-center gap-6">
            {primaryNavLinks.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `py-1 text-xs font-semibold whitespace-nowrap shrink-0 border-b-2 transition-colors ${
                    isActive
                      ? 'border-emerald-700 text-emerald-800 dark:border-emerald-400 dark:text-emerald-300'
                      : 'border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          {/* Right/End Auth & Preference Controls */}
          <div className="flex items-center gap-2 shrink-0">
            <ThemeLangControls />

            {!isAuthenticated ? (
              <div className="hidden sm:flex items-center gap-2">
                <Link
                  to="/login"
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 text-xs font-bold whitespace-nowrap transition"
                >
                  <LogIn className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span>{t('ورود', 'Sign In')}</span>
                </Link>
                <Link
                  to="/register-organization"
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold whitespace-nowrap transition shadow-xs"
                >
                  <UserPlus className="w-3.5 h-3.5" />
                  <span>{t('شروع سازمان', 'Start Org')}</span>
                </Link>
              </div>
            ) : (
              <div className="relative">
                <button
                  type="button"
                  aria-expanded={envMenuOpen}
                  aria-haspopup="menu"
                  onClick={() => setEnvMenuOpen(!envMenuOpen)}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-emerald-600/40 bg-emerald-500/10 text-xs font-semibold text-[var(--text-primary)] cursor-pointer"
                >
                  <span className="w-6 h-6 rounded-lg bg-emerald-600 text-white text-[10px] font-mono flex items-center justify-center">
                    {accountAvatar}
                  </span>
                  <span className="hidden md:inline max-w-[140px] truncate">{accountName}</span>
                  <ChevronDown className="w-3.5 h-3.5 opacity-70" />
                </button>

                {envMenuOpen && (
                  <div className="absolute end-0 mt-2 w-64 rounded-2xl bg-[var(--bg-card)] border border-[var(--border-strong)] shadow-xl p-2 z-50 space-y-1">
                    <div className="px-3 py-2 border-b border-[var(--border-subtle)]">
                      <p className="text-xs font-bold truncate">{accountName}</p>
                      <p className="text-[10px] text-[var(--text-muted)] font-mono truncate">{accountEmail}</p>
                    </div>
                    {orgLinks.map((m) => (
                      <button
                        key={m.id}
                        onClick={() => {
                          setEnvMenuOpen(false);
                          navigate(`/org/${m.slug}/overview`);
                        }}
                        className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-[var(--bg-surface)] text-xs font-bold text-start cursor-pointer"
                      >
                        <Activity className="w-4 h-4 text-emerald-500 shrink-0" />
                        <span className="truncate">{m.name}</span>
                      </button>
                    ))}
                    {(currentAccount?.environments.includes('expert') || (!currentAccount && isBackendAuthenticated)) && (
                      <button
                        onClick={() => {
                          setEnvMenuOpen(false);
                          navigate('/expert');
                        }}
                        className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-[var(--bg-surface)] text-xs font-bold text-start cursor-pointer"
                      >
                        <Briefcase className="w-4 h-4 text-sky-500 shrink-0" />
                        <span>{t('میزکار متخصص', 'Expert Workspace')}</span>
                      </button>
                    )}
                    {currentAccount?.isPlatformAdmin && (
                      <button
                        onClick={() => {
                          setEnvMenuOpen(false);
                          navigate('/admin');
                        }}
                        className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-[var(--bg-surface)] text-xs font-bold text-start cursor-pointer"
                      >
                        <Shield className="w-4 h-4 text-violet-500 shrink-0" />
                        <span>{t('پنل مدیر پلتفرم', 'Platform Admin')}</span>
                      </button>
                    )}
                    <div className="pt-1 border-t border-[var(--border-subtle)]">
                      <button
                        onClick={() => {
                          setEnvMenuOpen(false);
                          logout();
                        }}
                        className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-rose-500/10 text-rose-600 dark:text-rose-400 text-xs font-bold cursor-pointer"
                      >
                        <LogOut className="w-4 h-4" />
                        <span>{t('خروج از حساب', 'Sign Out')}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            <button
              type="button"
              onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
              className="lg:hidden p-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
              aria-label="Toggle Menu"
              aria-expanded={mobileMenuOpen}
            >
              {mobileMenuOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
            </button>
          </div>
        </div>

        {/* Mobile Drawer */}
        {mobileMenuOpen && (
          <div className="lg:hidden border-t border-[var(--border-subtle)] bg-[var(--bg-card)] px-4 py-3 space-y-2">
            <div className="grid grid-cols-2 gap-1.5">
              {allNavLinks.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={() => setMobileMenuOpen(false)}
                  className={({ isActive }) =>
                    `px-3 py-2 rounded-lg text-xs font-semibold ${
                      isActive ? 'bg-emerald-700 text-white' : 'bg-[var(--bg-surface)] text-[var(--text-primary)]'
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
            {!isAuthenticated && (
              <div className="flex gap-2 pt-2 border-t border-[var(--border-subtle)]">
                <Link
                  to="/login"
                  onClick={() => setMobileMenuOpen(false)}
                  className="flex-1 text-center py-2 rounded-lg border border-[var(--border-subtle)] text-xs font-semibold"
                >
                  {t('ورود', 'Sign In')}
                </Link>
                <Link
                  to="/register-organization"
                  onClick={() => setMobileMenuOpen(false)}
                  className="flex-1 text-center py-2 rounded-lg bg-emerald-700 text-white text-xs font-semibold"
                >
                  {t('ثبت‌نام سازمان', 'Register Org')}
                </Link>
              </div>
            )}
          </div>
        )}
      </header>

      {/* Main Content */}
      <main id="main-content" className="flex-1">
        <Outlet />
      </main>

      {/* Public Footer */}
      <footer className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] py-12 mt-12">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-8 text-sm">
          <div className="space-y-3 sm:col-span-2">
            <LogBridgeLogo size="sm" showTagline />
            <p className="text-[var(--text-secondary)] leading-relaxed max-w-md text-xs sm:text-[13px]">
              {t(
                'LogBridge پیوند میان تشخیص عملیاتی و رفع کنترل‌شده رخداد است: اتصال به ابزارهای پایش موجود، همبسته‌سازی رخدادها، پالایش اسرار با تأیید انسانی و حفظ دانش حل بحران.',
                'LogBridge bridges operational detection and governed resolution — connecting existing monitoring tools, sanitizing evidence under human approval, coordinating vetted specialists, and archiving runbooks.'
              )}
            </p>
            <p className="text-xs text-[var(--text-muted)]">
              {t(
                'API بکند زنده · محیط دموی ایزوله · بدون ادعای گواهینامه ISO/NIST/AFTA',
                'Live Backend API · Isolated Demo Sandbox · Not ISO/NIST/AFTA Certified'
              )}
            </p>
          </div>
          <div className="space-y-2.5">
            <h4 className="text-xs font-bold uppercase tracking-wide text-[var(--text-primary)]">{t('پلتفرم', 'Platform')}</h4>
            <div className="flex flex-col gap-2 text-xs sm:text-[13px] text-[var(--text-secondary)]">
              <Link to="/features" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('ویژگی‌ها و مقایسه', 'Features & Comparison')}</Link>
              <Link to="/how-it-works" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('فرآیند سرتاسری', 'How It Works')}</Link>
              <Link to="/domains" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('۶ ماژول پایش', '6 Monitoring Modules')}</Link>
              <Link to="/security-demo" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('دموی عملیات امنیت', 'Security Operations Demo')}</Link>
            </div>
          </div>
          <div className="space-y-2.5">
            <h4 className="text-xs font-bold uppercase tracking-wide text-[var(--text-primary)]">{t('ارزیابی و مستندات', 'Evaluation & Docs')}</h4>
            <div className="flex flex-col gap-2 text-xs sm:text-[13px] text-[var(--text-secondary)]">
              <Link to="/dossier" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('پرونده ۴ فاز (۷۱ مؤلفه)', '4-Phase Dossier (71 Items)')}</Link>
              <Link to="/docs" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('مستندات معماری', 'Architecture Docs')}</Link>
              <Link to="/pricing" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('طرح‌های نمایشی', 'Plans (Hypotheses)')}</Link>
              <Link to="/experts" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('شبکه متخصصان', 'Verified Experts')}</Link>
            </div>
          </div>
          <div className="space-y-2.5">
            <h4 className="text-xs font-bold uppercase tracking-wide text-[var(--text-primary)]">{t('شروع به کار', 'Get Started')}</h4>
            <div className="flex flex-col gap-2 text-xs sm:text-[13px] text-[var(--text-secondary)]">
              <Link to="/login" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('ورود / دموی تعاملی', 'Sign In / Demo Persona')}</Link>
              <Link to="/register-organization" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('ثبت‌نام سازمان جدید', 'Register Organization')}</Link>
              <Link to="/experts/apply" className="hover:text-emerald-700 dark:hover:text-emerald-400 transition-colors">{t('درخواست عضویت متخصصان', 'Apply as Expert')}</Link>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
};
