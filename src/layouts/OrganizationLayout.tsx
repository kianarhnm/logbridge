/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom';
import { LogBridgeLogo } from '../components/common/LogBridgeLogo';
import { ThemeLangControls } from '../components/common/ThemeLangControls';
import { ContextualHelpDrawer } from '../components/common/ContextualHelpDrawer';
import { ConfirmDialog } from '../components/ui/ConfirmDialog';
import { useUiPreferences } from '../context/UiPreferencesContext';
import { useAuthSession } from '../context/AuthSessionContext';
import { usePlatformStore } from '../context/PlatformStoreContext';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bell,
  BookOpen,
  Briefcase,
  Building2,
  CheckCircle2,
  ChevronDown,
  CreditCard,
  FileSearch,
  HelpCircle,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Plug,
  RotateCcw,
  ScrollText,
  Settings,
  Shield,
  ShieldCheck,
  Sliders,
  UserPlus,
  Users,
  X,
} from 'lucide-react';

interface OrgNavItem {
  to: string;
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  end?: boolean;
  badge?: string;
  matchPrefixes?: string[];
  secondaryTag?: string;
}

export const OrganizationLayout: React.FC = () => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { lang, t, pushToast } = useUiPreferences();
  const { currentAccount, activeSupportSession, logout } = useAuthSession();
  const {
    organizations,
    notifications,
    alerts,
    incidents,
    resetDemoSnapshot,
  } = usePlatformStore();

  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);

  const currentOrg = organizations.find((o) => o.slug === orgSlug) || organizations[0];
  const base = `/org/${currentOrg.slug}`;

  const unreadOrgNotifs = notifications.filter(
    (n) => n.recipientScope === 'organization' && n.organizationId === currentOrg.id && !n.read
  ).length;
  const openAlertsCount = alerts.filter(
    (a) => a.organizationId === currentOrg.id && !a.acknowledged
  ).length;
  const openIncidentsCount = incidents.filter(
    (i) => i.organizationId === currentOrg.id && !['RESOLVED', 'CLOSED'].includes(i.status)
  ).length;

  const resolveHelpKey = () => {
    if (location.pathname.includes('/incidents')) return 'incident_management';
    if (location.pathname.includes('/sanitization')) return 'sanitization';
    if (location.pathname.includes('/expert-requests') || location.pathname.includes('/collaboration')) {
      return 'expert_requests';
    }
    return 'monitoring_overview';
  };

  // Focused 5 Primary Navigation Items (Core MVP Workflow)
  const primaryNavItems: OrgNavItem[] = [
    {
      to: `${base}/overview`,
      icon: LayoutDashboard,
      label: t('نمای کلی', 'Overview'),
    },
    {
      to: `${base}/monitoring`,
      icon: Activity,
      label: t('پایش فنی', 'Monitoring'),
      matchPrefixes: [`${base}/monitoring`, `${base}/logs`, `${base}/alerts`],
      badge: openAlertsCount > 0 ? String(openAlertsCount) : undefined,
    },
    {
      to: `${base}/incidents`,
      icon: AlertTriangle,
      label: t('رخدادها', 'Incidents'),
      matchPrefixes: [`${base}/incidents`],
      badge: openIncidentsCount > 0 ? String(openIncidentsCount) : undefined,
    },
    {
      to: `${base}/expert-requests`,
      icon: ShieldCheck,
      label: t('همکاری با متخصصان', 'Expert Collaboration'),
      matchPrefixes: [`${base}/expert-requests`, `${base}/sanitization`, `${base}/collaboration`],
    },
    {
      to: `${base}/knowledge-base`,
      icon: BookOpen,
      label: t('پایگاه دانش', 'Knowledge Base'),
    },
  ];

  // Collapsible Secondary Navigation Groups (Supporting & Administration)
  const secondaryGroups: Array<{ id: string; title: string; items: OrgNavItem[] }> = [
    {
      id: 'org_mgmt',
      title: t('مدیریت سازمان', 'Organization Management'),
      items: [
        { to: `${base}/services`, icon: Building2, label: t('سرویس‌ها و محیط‌ها', 'Services & Environments') },
        { to: `${base}/teams`, icon: Users, label: t('دپارتمان‌ها و تیم‌ها', 'Teams & Departments') },
        { to: `${base}/members`, icon: UserPlus, label: t('اعضا و دعوت‌نامه‌ها', 'Members & Invites') },
        { to: `${base}/roles`, icon: KeyRound, label: t('نقش‌ها و مجوزها', 'Roles & Permissions') },
      ],
    },
    {
      id: 'integrations_policies',
      title: t('اتصال‌ها و قوانین', 'Integrations & Policies'),
      items: [
        { to: `${base}/integrations`, icon: Plug, label: t('اتصال‌دهنده‌ها', 'Integrations') },
        { to: `${base}/policies`, icon: Sliders, label: t('قوانین هشدار', 'Alert Policies') },
        { to: `${base}/logs`, icon: ScrollText, label: t('لاگ‌های زنده', 'Live Logs') },
        { to: `${base}/alerts`, icon: Bell, label: t('مرکز هشدارها', 'Alerts Center') },
        {
          to: `${base}/onboarding`,
          icon: CheckCircle2,
          label: t('ویزارد راه‌اندازی', 'Setup Wizard'),
          badge: !currentOrg.onboardingCompleted ? `${currentOrg.onboardingStep}/6` : undefined,
        },
        { to: `${base}/sanitization`, icon: Shield, label: t('صف پالایش اسرار', 'Sanitization Gate') },
        { to: `${base}/collaboration`, icon: MessageSquare, label: t('اتاق‌های همکاری', 'Collaboration Rooms') },
      ],
    },
    {
      id: 'org_admin',
      title: t('اداره و تنظیمات', 'Administration'),
      items: [
        { to: `${base}/analytics`, icon: BarChart3, label: t('تحلیل‌ها', 'Analytics'), secondaryTag: t('دمو', 'Demo') },
        {
          to: `${base}/notifications`,
          icon: Bell,
          label: t('اعلان‌ها', 'Notifications'),
          badge: unreadOrgNotifs > 0 ? String(unreadOrgNotifs) : undefined,
        },
        { to: `${base}/settings`, icon: Settings, label: t('تنظیمات سازمان', 'Settings') },
        { to: `${base}/billing`, icon: CreditCard, label: t('اشتراک و مصرف', 'Subscription & Usage'), secondaryTag: t('دمو', 'Demo') },
      ],
    },
  ];

  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({
    org_mgmt: false,
    integrations_policies: false,
    org_admin: false,
  });

  // Auto-open the secondary group containing the active route
  useEffect(() => {
    const activeGroup = secondaryGroups.find((g) =>
      g.items.some((item) => location.pathname.startsWith(item.to))
    );
    if (activeGroup) {
      setOpenGroups((prev) => (prev[activeGroup.id] ? prev : { ...prev, [activeGroup.id]: true }));
    }
  }, [location.pathname]);

  const toggleGroup = (id: string) => {
    setOpenGroups((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const permittedOrgs = currentAccount?.orgMemberships || [];
  const membership = permittedOrgs.find((m) => m.organizationId === currentOrg.id);

  const isPrimaryActive = (item: OrgNavItem, routerActive: boolean) => {
    if (routerActive) return true;
    if (!item.matchPrefixes) return false;
    return item.matchPrefixes.some((p) => location.pathname.startsWith(p));
  };

  const SidebarContent = (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
        <Link to="/">
          <LogBridgeLogo size="sm" />
        </Link>
        <span className="px-2 py-0.5 rounded-md bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-mono text-[10px] font-bold">
          ORG
        </span>
      </div>

      {/* Org Selector */}
      <div className="p-3 border-b border-[var(--border-subtle)] space-y-2">
        <label className="text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] block">
          {t('سازمان فعال', 'Organization')}
        </label>
        {permittedOrgs.length > 1 ? (
          <select
            value={currentOrg.slug}
            onChange={(e) => navigate(`/org/${e.target.value}/overview`)}
            className="w-full px-2.5 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold text-[var(--text-primary)] focus:outline-none focus:border-emerald-500"
          >
            {permittedOrgs.map((m) => (
              <option key={m.organizationId} value={m.organizationSlug}>
                {m.organizationName[lang]}
              </option>
            ))}
          </select>
        ) : (
          <div className="px-2.5 py-2 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-bold text-[var(--text-primary)] truncate">
            {currentOrg.name[lang]}
          </div>
        )}
        <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] font-mono">
          <span>{membership ? membership.role : 'support_session'}</span>
          <span className="uppercase">{currentOrg.planTier}</span>
        </div>
      </div>

      {/* Primary + Collapsible Secondary Navigation */}
      <nav className="flex-1 overflow-y-auto p-3 space-y-4">
        <div className="space-y-1">
          <div className="px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
            {t('جریان اصلی عملیات', 'Core Workspace')}
          </div>
          {primaryNavItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={() => setMobileNavOpen(false)}
                className={({ isActive }) => {
                  const active = isPrimaryActive(item, isActive);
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
                {item.badge && (
                  <span className="px-1.5 py-0.5 rounded-md bg-black/15 dark:bg-white/15 font-mono text-[10px] tabular-nums">
                    {item.badge}
                  </span>
                )}
              </NavLink>
            );
          })}
        </div>

        <div className="border-t border-[var(--border-subtle)] pt-3 space-y-2">
          {secondaryGroups.map((group) => {
            const isOpen = !!openGroups[group.id];
            return (
              <div key={group.id} className="space-y-1">
                <button
                  type="button"
                  onClick={() => toggleGroup(group.id)}
                  className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)] transition cursor-pointer"
                >
                  <span className="truncate">{group.title}</span>
                  <ChevronDown
                    className={`w-3.5 h-3.5 shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`}
                  />
                </button>

                {isOpen && (
                  <div className="space-y-0.5 ps-1">
                    {group.items.map((item) => {
                      const Icon = item.icon;
                      return (
                        <NavLink
                          key={item.to}
                          to={item.to}
                          onClick={() => setMobileNavOpen(false)}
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
                          {item.badge && (
                            <span className="px-1.5 py-0.5 rounded-md bg-[var(--bg-panel)] font-mono text-[10px] tabular-nums">
                              {item.badge}
                            </span>
                          )}
                          {!item.badge && item.secondaryTag && (
                            <span className="text-[10px] text-[var(--text-muted)]">{item.secondaryTag}</span>
                          )}
                        </NavLink>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </nav>

      {/* Bottom Footer Actions */}
      <div className="p-3 border-t border-[var(--border-subtle)] space-y-2">
        <button
          type="button"
          onClick={() => setConfirmResetOpen(true)}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-amber-500/60 text-xs font-bold text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition cursor-pointer"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span>{t('بازنشانی دمو', 'Reset Demo Data')}</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block w-68 shrink-0 border-e border-[var(--border-subtle)] bg-[var(--bg-card)] sticky top-0 h-screen">
        {SidebarContent}
      </aside>

      {/* Mobile Sidebar Overlay */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/60" onClick={() => setMobileNavOpen(false)} />
          <aside className="relative w-72 max-w-[85vw] bg-[var(--bg-card)] h-full border-e border-[var(--border-strong)] z-10">
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              className="absolute top-3 end-3 p-1.5 rounded-lg bg-[var(--bg-surface)] cursor-pointer"
              aria-label="Close Navigation"
            >
              <X className="w-4 h-4" />
            </button>
            {SidebarContent}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Utility Header */}
        <header className="sticky top-0 z-30 h-15 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur-md px-4 sm:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="lg:hidden p-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] cursor-pointer"
              aria-label="Open Navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <span className="text-xs font-bold truncate text-[var(--text-primary)]">
              {currentOrg.name[lang]}
            </span>
            <span className="hidden sm:inline text-[11px] text-[var(--text-muted)] whitespace-nowrap">
              · {t('حالت نمایشی دمو', 'Demo Workspace')}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {currentAccount && currentAccount.environments.includes('expert') && (
              <button
                type="button"
                onClick={() => navigate('/expert')}
                className="hidden md:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300 text-xs font-bold whitespace-nowrap hover:bg-sky-500/20 transition cursor-pointer"
              >
                <Briefcase className="w-3.5 h-3.5" />
                <span>{t('محیط متخصص', 'Expert View')}</span>
              </button>
            )}
            {currentAccount && currentAccount.isPlatformAdmin && (
              <button
                type="button"
                onClick={() => navigate('/admin')}
                className="hidden md:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-300 text-xs font-bold whitespace-nowrap hover:bg-violet-500/20 transition cursor-pointer"
              >
                <Shield className="w-3.5 h-3.5" />
                <span>{t('پنل پلتفرم', 'Platform Admin')}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => navigate(`${base}/notifications`)}
              className="relative p-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 transition cursor-pointer"
              title={t('اعلان‌ها', 'Notifications')}
            >
              <Bell className="w-4 h-4" />
              {unreadOrgNotifs > 0 && (
                <span className="w-2 h-2 rounded-full bg-rose-500 absolute top-1.5 end-1.5" />
              )}
            </button>

            <button
              type="button"
              onClick={() => setHelpOpen(true)}
              className="p-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-emerald-500 transition cursor-pointer"
              title={t('راهنمای صفحه', 'Contextual Help')}
            >
              <HelpCircle className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            </button>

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

        {/* Consented Support Banner */}
        {activeSupportSession && activeSupportSession.targetOrganizationId === currentOrg.id && (
          <div className="bg-violet-600 text-white px-4 py-2 text-xs font-bold flex items-center justify-between gap-2">
            <span>
              {t(
                `نشست پشتیبانی زمان‌دار فعال (فقط خواندنی) — دلیل: ${activeSupportSession.reason}`,
                `Audited Read-Only Support Session Active — Reason: ${activeSupportSession.reason} (Expires ${activeSupportSession.expiresAt})`
              )}
            </span>
            <Link to="/admin/support-access" className="underline font-mono text-[11px] whitespace-nowrap">
              {t('مدیریت دسترسی', 'Manage Session')}
            </Link>
          </div>
        )}

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          <Outlet />
        </main>
      </div>

      <ContextualHelpDrawer pageKey={resolveHelpKey()} isOpen={helpOpen} onClose={() => setHelpOpen(false)} />

      <ConfirmDialog
        open={confirmResetOpen}
        onClose={() => setConfirmResetOpen(false)}
        onConfirm={() => {
          resetDemoSnapshot();
          pushToast(t('داده‌های دمو به حالت اولیه بازنشانی شد.', 'Demo snapshot reset to initial seed state.'), 'info');
        }}
        tone="amber"
        title={t('بازنشانی داده‌های دمو', 'Reset Demo Workspace Data?')}
        description={t(
          'تمامی رخدادها، آرتیفکت‌ها، درخواست‌های متخصص و تغییرات فعلی شما به حالت اولیه دمو بازمی‌گردند.',
          'All incidents, sanitized artifacts, expert requests, and changes made in this browser session will revert to the initial demo state.'
        )}
        confirmLabel={t('بله، بازنشانی شود', 'Yes, Reset Demo Data')}
        cancelLabel={t('انصراف', 'Cancel')}
      />
    </div>
  );
};
