/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { LogBridgeLogo } from '../components/common/LogBridgeLogo';
import { ThemeLangControls } from '../components/common/ThemeLangControls';
import { useUiPreferences } from '../context/UiPreferencesContext';
import { useAuthSession } from '../context/AuthSessionContext';
import { useResolvedExpert } from '../hooks/useResolvedWorkspace';
import { StatusBadge, toneFromSeverity } from '../components/ui/StatusBadge';
import {
  Activity,
  Award,
  Briefcase,
  CheckSquare,
  ChevronDown,
  DollarSign,
  FileCheck2,
  FolderKanban,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  MessageSquare,
  Search,
  Send,
  Star,
  UserCheck,
  X,
} from 'lucide-react';

export const ExpertLayout: React.FC = () => {
  const { t } = useUiPreferences();
  const { currentAccount, backendOrgs, workspaceMode, logout } = useAuthSession();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [secondaryOpen, setSecondaryOpen] = useState(false);

  const { expert: currentExpert, isDemoExpert } = useResolvedExpert();

  // 5 Focused Primary Expert Workspace Destinations
  const primaryItems = [
    { to: '/expert', icon: LayoutDashboard, label: t('نمای کلی', 'Overview'), end: true },
    { to: '/expert/opportunities', icon: Search, label: t('فرصت‌های باز', 'Opportunities') },
    { to: '/expert/proposals', icon: Send, label: t('پروپوزال‌های من', 'My Proposals'), tag: !isDemoExpert ? t('دمو', 'Demo') : undefined },
    {
      to: '/expert/projects',
      icon: FolderKanban,
      label: t('پروژه‌های من', 'My Projects'),
      matchPrefixes: ['/expert/projects', '/expert/collaboration'],
    },
    {
      to: '/expert/profile',
      icon: UserCheck,
      label: t('پروفایل و احراز هویت', 'Profile & Verification'),
      matchPrefixes: ['/expert/profile', '/expert/skills', '/expert/employment', '/expert/credentials'],
    },
  ];

  // Secondary Expert Tools & Demo/Supporting Records
  const demoOnlyTag = !isDemoExpert ? t('دمو', 'Demo') : undefined;
  const secondaryItems = [
    { to: '/expert/collaboration', icon: CheckSquare, label: t('اتاق همکاری فعال', 'Collaboration Room') },
    { to: '/expert/messages', icon: MessageSquare, label: t('پیام‌ها و فایل‌ها', 'Messages & Files'), tag: demoOnlyTag },
    { to: '/expert/reports', icon: FileCheck2, label: t('گزارش‌های حل نهایی', 'Resolution Reports') },
    { to: '/expert/skills', icon: Award, label: t('مهارت‌ها و تجربه', 'Skills & Experience'), tag: demoOnlyTag },
    { to: '/expert/employment', icon: Briefcase, label: t('سوابق شغلی', 'Employment History'), tag: demoOnlyTag },
    { to: '/expert/credentials', icon: ShieldIconFallback, label: t('مدارک و تایید هویت', 'Credentials'), tag: demoOnlyTag },
    { to: '/expert/reviews', icon: Star, label: t('بازخورد سازمان‌ها', 'Activity & Reviews'), tag: demoOnlyTag },
    { to: '/expert/earnings', icon: DollarSign, label: t('سوابق مالی', 'Earnings'), tag: t('دمو', 'Demo') },
  ];

  useEffect(() => {
    if (secondaryItems.some((item) => location.pathname.startsWith(item.to))) {
      setSecondaryOpen(true);
    }
  }, [location.pathname]);

  const orgDestination =
    backendOrgs.length > 0
      ? `/org/${backendOrgs[0].organization.slug}/overview`
      : currentAccount && currentAccount.orgMemberships.length > 0
      ? `/org/${currentAccount.orgMemberships[0].organizationSlug}/overview`
      : null;

  const modeBadge = !isDemoExpert
    ? {
        label: t('بکند زنده', 'Live Backend'),
        classes: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30',
      }
    : workspaceMode === 'hybrid'
    ? {
        label: t('ترکیبی: دمو + API زنده', 'Hybrid: Demo + Live API'),
        classes: 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30',
      }
    : {
        label: t('محیط دمو', 'Demo Sandbox'),
        classes: 'bg-amber-500/12 text-amber-800 dark:text-amber-300 border-amber-500/30',
      };

  const SidebarBody = (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
        <Link to="/">
          <LogBridgeLogo size="sm" />
        </Link>
        <span className="px-2 py-0.5 rounded-md bg-sky-500/15 text-sky-700 dark:text-sky-300 font-mono text-[10px] font-bold">
          EXPERT
        </span>
      </div>

      <div className="p-3.5 border-b border-[var(--border-subtle)] space-y-2">
        <div className="flex items-center gap-2.5">
          <span className="w-9 h-9 rounded-xl bg-emerald-600 text-white font-mono font-bold text-xs flex items-center justify-center shrink-0">
            {currentExpert.avatar}
          </span>
          <div className="min-w-0">
            <p className="text-xs font-extrabold truncate">{currentExpert.name}</p>
            <p className="text-[10px] text-[var(--text-muted)] truncate">{currentExpert.hourlyRate}</p>
          </div>
        </div>
        <StatusBadge
          label={
            currentExpert.verificationStatus === 'verified'
              ? t('احراز هویت تاییدشده', 'Verified Expert')
              : currentExpert.verificationStatus === 'pending'
              ? t('در انتظار تایید مدارک', 'Verification Pending')
              : currentExpert.verificationStatus.toUpperCase()
          }
          tone={toneFromSeverity(currentExpert.verificationStatus)}
          dot
        />
      </div>

      <nav className="flex-1 overflow-y-auto p-3 space-y-4">
        <div className="space-y-1">
          <div className="px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
            {t('مسیر اصلی متخصص', 'Primary Workflow')}
          </div>
          {primaryItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) => {
                  const active =
                    isActive ||
                    (item.matchPrefixes
                      ? item.matchPrefixes.some((p) => location.pathname.startsWith(p))
                      : false);
                  return `flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs font-semibold transition ${
                    active
                      ? 'bg-emerald-600 text-white shadow-xs'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)]'
                  }`;
                }}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <Icon className="w-4 h-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </div>
                {item.tag && <span className="text-[10px] opacity-75">{item.tag}</span>}
              </NavLink>
            );
          })}
        </div>

        <div className="border-t border-[var(--border-subtle)] pt-3 space-y-1">
          <button
            type="button"
            onClick={() => setSecondaryOpen(!secondaryOpen)}
            className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)] transition cursor-pointer"
          >
            <span>{t('ابزارها و سوابق تکمیلی', 'Supporting & Records')}</span>
            <ChevronDown className={`w-3.5 h-3.5 transition-transform ${secondaryOpen ? 'rotate-180' : ''}`} />
          </button>

          {secondaryOpen && (
            <div className="space-y-0.5 ps-1">
              {secondaryItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-xs font-medium transition ${
                        isActive
                          ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-bold'
                          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)]'
                      }`
                    }
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <Icon className="w-3.5 h-3.5 shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </div>
                    {item.tag && <span className="text-[10px] text-[var(--text-muted)]">{item.tag}</span>}
                  </NavLink>
                );
              })}
            </div>
          )}
        </div>
      </nav>
    </div>
  );

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex">
      <aside className="hidden lg:block w-66 shrink-0 border-e border-[var(--border-subtle)] bg-[var(--bg-card)] sticky top-0 h-screen">
        {SidebarBody}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
          <aside className="relative w-72 max-w-[85vw] bg-[var(--bg-card)] h-full border-e border-[var(--border-strong)] z-10">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute top-3 end-3 p-1.5 rounded-lg bg-[var(--bg-surface)] cursor-pointer"
              aria-label="Close Navigation"
            >
              <X className="w-4 h-4" />
            </button>
            {SidebarBody}
          </aside>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 h-15 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur-md px-4 sm:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
              aria-label="Open Navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/12 border border-emerald-500/30 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300 whitespace-nowrap">
              <Lock className="w-3 h-3 shrink-0" />
              <span>{t('مرز دسترسی: فقط شواهد پالایش‌شده', 'Sanitized Evidence Boundary')}</span>
            </span>
            <span
              className={`hidden sm:inline-flex items-center px-2 py-0.5 rounded-md border font-mono text-[10px] font-bold whitespace-nowrap ${modeBadge.classes}`}
            >
              {modeBadge.label}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {orgDestination && (
              <button
                type="button"
                onClick={() => navigate(orgDestination)}
                className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs font-bold whitespace-nowrap hover:bg-emerald-500/20 transition cursor-pointer"
              >
                <Activity className="w-3.5 h-3.5" />
                <span>{t('کنسول سازمان من', 'My Organization Console')}</span>
              </button>
            )}

            <ThemeLangControls />

            <button
              type="button"
              onClick={() => {
                logout();
                navigate('/login');
              }}
              className="p-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-rose-500/60 text-rose-600 dark:text-rose-400 transition cursor-pointer"
              title={t('خروج', 'Sign Out')}
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
};

const ShieldIconFallback: React.FC<{ className?: string }> = ({ className }) => (
  <UserCheck className={className} />
);
