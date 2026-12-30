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
import { useResolvedOrg } from '../hooks/useResolvedWorkspace';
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
  GitBranch,
  GitCommitHorizontal,
  HelpCircle,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Plug,
  Radar,
  RotateCcw,
  Scale,
  ScrollText,
  Server,
  Settings,
  Shield,
  ShieldCheck,
  Sliders,
  Target,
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
  const {
    currentAccount,
    backendOrgs,
    isBackendAuthenticated,
    workspaceMode,
    activeSupportSession,
    logout,
  } = useAuthSession();
  const {
    notifications,
    alerts,
    incidents,
    resetDemoSnapshot,
  } = usePlatformStore();

  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);

  const { org: currentOrg, isDemoOrg, backendEntry, isUnresolved, requestedSlug } = useResolvedOrg(orgSlug);
  const base = `/org/${isUnresolved ? requestedSlug : currentOrg.slug}`;

  const unreadOrgNotifs = isDemoOrg
    ? notifications.filter(
        (n) => n.recipientScope === 'organization' && n.organizationId === currentOrg.id && !n.read
      ).length
    : 0;
  const openAlertsCount = isDemoOrg
    ? alerts.filter((a) => a.organizationId === currentOrg.id && !a.acknowledged).length
    : 0;
  const openIncidentsCount = isDemoOrg
    ? incidents.filter(
        (i) => i.organizationId === currentOrg.id && !['RESOLVED', 'CLOSED'].includes(i.status)
      ).length
    : 0;

  const resolveHelpKey = () => {
    if (location.pathname.includes('/incidents') || location.pathname.includes('/changes')) return 'incident_management';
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
      matchPrefixes: [`${base}/monitoring`, `${base}/logs`, `${base}/alerts`, `${base}/observability`],
      badge: openAlertsCount > 0 ? String(openAlertsCount) : undefined,
      secondaryTag: !isDemoOrg ? t('دمو', 'Demo') : undefined,
    },
    {
      to: `${base}/incidents`,
      icon: AlertTriangle,
      label: t('رخدادها', 'Incidents'),
      matchPrefixes: [`${base}/incidents`],
      badge: openIncidentsCount > 0 ? String(openIncidentsCount) : undefined,
    },
    {
      to: `${base}/security-ops`,
      icon: Shield,
      label: t('عملیات امنیت', 'Security Operations'),
      matchPrefixes: [`${base}/security-ops`],
      secondaryTag: t('شبیه‌ساز', 'Sim'),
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
  const demoOnlyTag = !isDemoOrg ? t('دمو', 'Demo') : undefined;
  const secondaryGroups: Array<{ id: string; title: string; items: OrgNavItem[] }> = [
    {
      id: 'org_mgmt',
      title: t('مدیریت سازمان', 'Organization Management'),
      items: [
        { to: `${base}/action-items`, icon: CheckCircle2, label: t('اقدامات اصلاحی', 'Action Items') },
        { to: `${base}/reliability`, icon: BarChart3, label: t('هوش قابلیت اطمینان', 'Reliability Intelligence') },
        { to: `${base}/services`, icon: Building2, label: t('سرویس‌ها و محیط‌ها', 'Services & Environments'), secondaryTag: demoOnlyTag },
        { to: `${base}/assets`, icon: Server, label: t('دارایی‌ها و CMDB', 'Assets & CMDB') },
        { to: `${base}/technical-cases`, icon: ShieldCheck, label: t('پرونده‌های فنی', 'Technical Cases') },
        { to: `${base}/dependencies`, icon: GitBranch, label: t('وابستگی سرویس‌ها و اثرگذاری', 'Service Dependencies') },
        { to: `${base}/changes`, icon: GitCommitHorizontal, label: t('تحلیل اثر تغییرات', 'Change Impact Analysis') },
        { to: `${base}/teams`, icon: Users, label: t('دپارتمان‌ها و تیم‌ها', 'Teams & Departments'), secondaryTag: demoOnlyTag },
        { to: `${base}/members`, icon: UserPlus, label: t('اعضا و دعوت‌نامه‌ها', 'Members & Invites'), secondaryTag: demoOnlyTag },
        { to: `${base}/roles`, icon: KeyRound, label: t('نقش‌ها و مجوزها', 'Roles & Permissions'), secondaryTag: demoOnlyTag },
      ],
    },
    {
      id: 'integrations_policies',
      title: t('اتصال‌ها و قوانین', 'Integrations & Policies'),
      items: [
        { to: `${base}/integrations`, icon: Plug, label: t('اتصال‌دهنده‌ها', 'Integrations') },
        { to: `${base}/observability`, icon: Radar, label: t('مشاهده‌پذیری پیشرفته', 'Observability & Traces') },
        { to: `${base}/slos`, icon: Target, label: t('اهداف SLO و بودجه خطا', 'SLOs & Error Budgets') },
        { to: `${base}/policies`, icon: Sliders, label: t('قوانین هشدار', 'Alert Policies'), secondaryTag: demoOnlyTag },
        { to: `${base}/compliance`, icon: Scale, label: t('انطباق و ریسک', 'Compliance & Risk') },
        { to: `${base}/remediation`, icon: Shield, label: t('اصلاح کنترل‌شده', 'Controlled Remediation') },
        { to: `${base}/logs`, icon: ScrollText, label: t('لاگ‌های زنده', 'Live Logs'), secondaryTag: demoOnlyTag },
        { to: `${base}/alerts`, icon: Bell, label: t('مرکز هشدارها', 'Alerts Center'), secondaryTag: demoOnlyTag },
        {
          to: `${base}/onboarding`,
          icon: CheckCircle2,
          label: t('ویزارد راه‌اندازی', 'Setup Wizard'),
          badge: isDemoOrg && !currentOrg.onboardingCompleted ? `${currentOrg.onboardingStep}/6` : undefined,
          secondaryTag: demoOnlyTag,
        },
        { to: `${base}/sanitization`, icon: Shield, label: t('صف پالایش اسرار', 'Sanitization Gate'), secondaryTag: demoOnlyTag },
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
          secondaryTag: demoOnlyTag,
        },
        { to: `${base}/settings`, icon: Settings, label: t('تنظیمات سازمان', 'Settings'), secondaryTag: demoOnlyTag },
        { to: `${base}/billing`, icon: CreditCard, label: t('مصرف و حاکمیت', 'Usage & Governance') },
        { to: `${base}/audit-logs`, icon: FileSearch, label: t('گزارش ممیزی', 'Audit Logs') },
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

  const orgSwitcherOptions = [
    ...backendOrgs.map((entry) => ({
      slug: entry.organization.slug,
      name: entry.organization.name,
    })),
    ...(currentAccount?.orgMemberships || [])
      .filter((m) => !backendOrgs.some((b) => b.organization.slug === m.organizationSlug))
      .map((m) => ({
        slug: m.organizationSlug,
        name: m.organizationName[lang],
      })),
  ];

  const demoMembership = currentAccount?.orgMemberships.find(
    (m) => m.organizationId === currentOrg.id
  );
  const roleLabel = backendEntry
    ? backendEntry.membership.is_owner
      ? 'org_owner'
      : 'member'
    : demoMembership
    ? demoMembership.role
    : 'support_session';

  const modeBadge = !isDemoOrg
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

  const isPrimaryActive = (item: OrgNavItem, routerActive: boolean) => {
    if (routerActive) return true;
    if (!item.matchPrefixes) return false;
    return item.matchPrefixes.some((p) => location.pathname.startsWith(p));
  };

  const SidebarContent = (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
        <Link to="/" className="min-w-0">
          <LogBridgeLogo size="sm" />
        </Link>
      </div>

      {/* Org Selector */}
      <div className="p-3 border-b border-[var(--border-subtle)] space-y-2">
        <label htmlFor="org-workspace-switcher" className="text-[11px] font-semibold text-[var(--text-muted)] block">
          {t('سازمان فعال', 'Organization')}
        </label>
        {orgSwitcherOptions.length > 1 ? (
          <select
            id="org-workspace-switcher"
            value={currentOrg.slug}
            onChange={(e) => navigate(`/org/${e.target.value}/overview`)}
            className="w-full px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-semibold text-[var(--text-primary)]"
          >
            {orgSwitcherOptions.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name}
              </option>
            ))}
          </select>
        ) : (
          <div className="px-2.5 py-2 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs font-semibold text-[var(--text-primary)] truncate">
            {currentOrg.name[lang]}
          </div>
        )}
        <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)] font-mono">
          <span className="truncate">{roleLabel}</span>
          <span>{isDemoOrg ? currentOrg.planTier.toUpperCase() : 'LIVE'}</span>
        </div>
      </div>

      {/* Primary + Collapsible Secondary Navigation */}
      <nav aria-label="Organization workspace navigation" className="flex-1 overflow-y-auto p-3 space-y-4">
        <div className="space-y-1">
          <div className="px-2.5 text-[11px] font-semibold text-[var(--text-muted)] mb-1">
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
                  return `flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg text-xs font-semibold transition ${
                    active
                      ? 'bg-emerald-700 text-white'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)]'
                  }`;
                }}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <Icon className="w-4 h-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </div>
                {item.badge && (
                  <span className="font-mono text-[10px] tabular-nums opacity-90">
                    {item.badge}
                  </span>
                )}
                {!item.badge && item.secondaryTag && (
                  <span className="text-[10px] opacity-75">{item.secondaryTag}</span>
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
                  aria-expanded={isOpen}
                  onClick={() => toggleGroup(group.id)}
                  className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface)] transition cursor-pointer"
                >
                  <span className="truncate">{group.title}</span>
                  <ChevronDown
                    className={`w-3.5 h-3.5 shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`}
                    aria-hidden="true"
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
      {isDemoOrg && (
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
      )}
    </div>
  );

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:start-2 focus:z-50 focus:px-4 focus:py-2 focus:rounded-lg focus:bg-emerald-700 focus:text-white focus:text-xs focus:font-semibold"
      >
        {t('پرش به محتوای اصلی', 'Skip to main content')}
      </a>

      {/* Desktop Sidebar */}
      <aside className="hidden lg:block w-64 shrink-0 border-e border-[var(--border-subtle)] bg-[var(--bg-card)] sticky top-0 h-screen">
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
        <header className="sticky top-0 z-30 h-14 border-b border-[var(--border-subtle)] bg-[var(--bg-card)]/95 backdrop-blur-md px-4 sm:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0 text-xs">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="lg:hidden p-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] cursor-pointer"
              aria-label="Open Navigation"
              aria-expanded={mobileNavOpen}
            >
              <Menu className="w-4 h-4" />
            </button>
            <span className="font-bold truncate text-[var(--text-primary)]">
              {currentOrg.name[lang]}
            </span>
            <span aria-hidden="true" className="hidden sm:inline text-[var(--text-muted)]">·</span>
            <span className="hidden sm:inline text-[11px] font-medium text-[var(--text-secondary)] whitespace-nowrap">
              {modeBadge.label}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {((currentAccount && currentAccount.environments.includes('expert')) ||
              (!currentAccount && isBackendAuthenticated)) && (
              <button
                type="button"
                onClick={() => navigate('/expert')}
                className="hidden md:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)] text-xs font-semibold whitespace-nowrap hover:border-emerald-600 transition cursor-pointer"
              >
                <Briefcase className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" aria-hidden="true" />
                <span>{t('محیط متخصص', 'Expert View')}</span>
              </button>
            )}
            {currentAccount && currentAccount.isPlatformAdmin && (
              <button
                type="button"
                onClick={() => navigate('/admin')}
                className="hidden md:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)] text-xs font-semibold whitespace-nowrap hover:border-emerald-600 transition cursor-pointer"
              >
                <Shield className="w-3.5 h-3.5 text-violet-600 dark:text-violet-400" aria-hidden="true" />
                <span>{t('پنل پلتفرم', 'Platform Admin')}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => navigate(`${base}/notifications`)}
              className="relative p-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-600 transition cursor-pointer"
              title={t('اعلان‌ها', 'Notifications')}
              aria-label={t('اعلان‌ها', 'Notifications')}
            >
              <Bell className="w-4 h-4" aria-hidden="true" />
              {unreadOrgNotifs > 0 && (
                <span className="sr-only">{unreadOrgNotifs} unread notifications</span>
              )}
              {unreadOrgNotifs > 0 && (
                <span className="w-2 h-2 rounded-full bg-rose-600 absolute top-1.5 end-1.5" aria-hidden="true" />
              )}
            </button>

            <button
              type="button"
              onClick={() => setHelpOpen(true)}
              className="p-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-emerald-600 transition cursor-pointer"
              title={t('راهنمای صفحه', 'Contextual Help')}
              aria-label={t('راهنمای صفحه', 'Contextual Help')}
            >
              <HelpCircle className="w-4 h-4 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
            </button>

            <ThemeLangControls />

            <button
              type="button"
              onClick={() => {
                logout();
                navigate('/login');
              }}
              className="p-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-rose-500/60 text-rose-700 dark:text-rose-400 transition cursor-pointer"
              title={t('خروج', 'Sign Out')}
              aria-label={t('خروج', 'Sign Out')}
            >
              <LogOut className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </header>

        {/* Consented Support Banner */}
        {activeSupportSession && activeSupportSession.targetOrganizationId === currentOrg.id && (
          <div className="bg-violet-700 text-white px-4 py-2 text-xs font-semibold flex items-center justify-between gap-2">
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

        <main id="main-content" className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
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
