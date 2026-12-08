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
import { usePlatformStore } from '../context/PlatformStoreContext';
import {
  Activity,
  BarChart3,
  Building2,
  ChevronDown,
  Eye,
  FileWarning,
  Gavel,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings,
  ShieldAlert,
  UserCheck,
  X,
} from 'lucide-react';

export const PlatformAdminLayout: React.FC = () => {
  const { t } = useUiPreferences();
  const { currentAccount, logout, activeSupportSession } = useAuthSession();
  const { organizations } = usePlatformStore();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [secondaryOpen, setSecondaryOpen] = useState(false);

  const primaryItems = [
    { to: '/admin', icon: LayoutDashboard, label: t('نمای کلی پلتفرم', 'Platform Overview'), end: true },
    { to: '/admin/organizations', icon: Building2, label: t('مدیریت سازمان‌ها', 'Organizations') },
    { to: '/admin/experts', icon: UserCheck, label: t('تایید صلاحیت متخصصان', 'Expert Verification') },
    { to: '/admin/marketplace', icon: Activity, label: t('عملیات بازارگاه', 'Marketplace Operations') },
    { to: '/admin/audit', icon: ShieldAlert, label: t('رویدادهای امنیتی و ممیزی', 'Security & Audit') },
  ];

  const secondaryItems = [
    { to: '/admin/disputes', icon: Gavel, label: t('اختلاف‌ها و گزارش‌ها', 'Disputes & Reports') },
    { to: '/admin/support-access', icon: Eye, label: t('دسترسی پشتیبانی با رضایت', 'Support Access') },
    { to: '/admin/config', icon: Settings, label: t('پیکربندی پلتفرم', 'Platform Configuration') },
    { to: '/admin/analytics', icon: BarChart3, label: t('تحلیل درآمد و اشتراک', 'Revenue & Subscriptions'), tag: t('دمو', 'Demo') },
    { to: '/admin/observability', icon: FileWarning, label: t('سلامت فنی پلتفرم', 'Observability'), tag: t('دمو', 'Demo') },
  ];

  useEffect(() => {
    if (secondaryItems.some((item) => location.pathname.startsWith(item.to))) {
      setSecondaryOpen(true);
    }
  }, [location.pathname]);

  const SidebarBody = (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
        <Link to="/">
          <LogBridgeLogo size="sm" />
        </Link>
        <span className="px-2 py-0.5 rounded-md bg-violet-500/15 text-violet-700 dark:text-violet-300 font-mono text-[10px] font-bold">
          ADMIN
        </span>
      </div>

      <div className="p-3.5 border-b border-[var(--border-subtle)] space-y-1">
        <p className="text-xs font-extrabold">{currentAccount?.name}</p>
        <p className="text-[11px] text-[var(--text-muted)]">{t('حاکمیت کل پلتفرم', 'Platform Governance')}</p>
      </div>

      <nav className="flex-1 overflow-y-auto p-3 space-y-4">
        <div className="space-y-1">
          <div className="px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
            {t('حاکمیت اصلی', 'Primary Governance')}
          </div>
          {primaryItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-semibold transition ${
                    isActive
                      ? 'bg-violet-600 text-white shadow-xs'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)]'
                  }`
                }
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{item.label}</span>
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
            <span>{t('عملیات و گزارش‌های تکمیلی', 'Secondary Operations')}</span>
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
                          ? 'bg-violet-500/15 text-violet-700 dark:text-violet-300 font-bold'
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
            <span className="text-xs font-bold text-violet-700 dark:text-violet-300 truncate">
              {t('پنل حاکمیت پلتفرم LogBridge', 'LogBridge Platform Governance')}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {activeSupportSession && (
              <button
                type="button"
                onClick={() => {
                  const targetSlug =
                    organizations.find((o) => o.id === activeSupportSession.targetOrganizationId)?.slug ||
                    organizations[0]?.slug ||
                    'hypershop';
                  navigate(`/org/${targetSlug}/overview`);
                }}
                className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-violet-600 text-white text-xs font-bold whitespace-nowrap cursor-pointer"
              >
                <Eye className="w-3.5 h-3.5" />
                <span>{t('ورود با رضایت به سازمان', 'Open Support View')}</span>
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
