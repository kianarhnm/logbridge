/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Lock, Compass, ArrowLeft, Loader2 } from 'lucide-react';
import { useAuthSession } from '../../context/AuthSessionContext';
import { useUiPreferences } from '../../context/UiPreferencesContext';
import { usePlatformStore } from '../../context/PlatformStoreContext';
import { ThemeLangControls } from './ThemeLangControls';
import { LogBridgeLogo } from './LogBridgeLogo';

export const UnauthorizedView: React.FC<{ reason?: string }> = ({ reason }) => {
  const { t } = useUiPreferences();
  const { currentAccount, backendUser, backendOrgs, isBackendAuthenticated, logout } = useAuthSession();
  const navigate = useNavigate();

  const homePath = currentAccount
    ? currentAccount.isPlatformAdmin
      ? '/admin'
      : currentAccount.orgMemberships.length > 0
      ? `/org/${currentAccount.orgMemberships[0].organizationSlug}/overview`
      : currentAccount.expertProfileId
      ? '/expert'
      : '/'
    : isBackendAuthenticated && backendUser?.is_platform_admin
    ? '/admin'
    : backendOrgs.length > 0
    ? `/org/${backendOrgs[0].organization.slug}/overview`
    : isBackendAuthenticated
    ? '/expert'
    : '/';

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex flex-col items-center justify-center p-6">
      <div className="max-w-md w-full rounded-3xl bg-[var(--bg-card)] border border-[var(--border-strong)] p-7 shadow-xl space-y-5 text-center">
        <div className="flex justify-between items-center">
          <LogBridgeLogo size="sm" />
          <ThemeLangControls />
        </div>
        <div className="w-14 h-14 mx-auto rounded-2xl bg-rose-500/15 border border-rose-500/30 text-rose-600 dark:text-rose-400 flex items-center justify-center">
          <Lock className="w-7 h-7" />
        </div>
        <div className="space-y-1.5">
          <span className="font-mono text-xs font-bold text-rose-600 dark:text-rose-400">403 // ACCESS RESTRICTED</span>
          <h1 className="text-xl font-extrabold">{t('دسترسی به این محیط مجاز نیست', 'Environment Access Denied')}</h1>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            {reason ||
              t(
                'حساب کاربری فعلی شما مجوز ورود به این سازمان یا محیط عملیاتی را ندارد. محیط‌ها و سازمان‌ها کاملاً ایزوله هستند.',
                'Your active session does not hold membership or role authorization for this isolated environment or tenant.'
              )}
          </p>
        </div>
        <div className="flex items-center justify-center gap-2 pt-2">
          <button
            onClick={() => navigate(homePath)}
            className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition cursor-pointer"
          >
            {t('بازگشت به محیط مجاز', 'Return to Permitted Workspace')}
          </button>
          <button
            onClick={() => {
              logout();
              navigate('/login');
            }}
            className="px-4 py-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-bold hover:border-emerald-500 transition cursor-pointer"
          >
            {t('تغییر حساب', 'Switch Account')}
          </button>
        </div>
      </div>
    </div>
  );
};

export const NotFoundView: React.FC = () => {
  const { t } = useUiPreferences();
  const navigate = useNavigate();

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex flex-col items-center justify-center p-6">
      <div className="max-w-md w-full rounded-3xl bg-[var(--bg-card)] border border-[var(--border-strong)] p-7 shadow-xl space-y-5 text-center">
        <div className="w-14 h-14 mx-auto rounded-2xl bg-[var(--bg-panel)] text-[var(--text-secondary)] flex items-center justify-center">
          <Compass className="w-7 h-7" />
        </div>
        <div className="space-y-1.5">
          <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">404 // ROUTE NOT FOUND</span>
          <h1 className="text-xl font-extrabold">{t('صفحه مورد نظر یافت نشد', 'Page Not Found')}</h1>
          <p className="text-xs text-[var(--text-secondary)]">
            {t('مسیر واردشده در ساختار LogBridge وجود ندارد.', 'The requested route does not exist in LogBridge.')}
          </p>
        </div>
        <button
          onClick={() => navigate('/')}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
        >
          <ArrowLeft className="w-4 h-4 rtl:rotate-180" />
          <span>{t('صفحه اصلی', 'Back to Home')}</span>
        </button>
      </div>
    </div>
  );
};

const SessionLoadingView: React.FC = () => {
  const { t } = useUiPreferences();
  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex items-center justify-center p-6">
      <div className="max-w-sm w-full rounded-2xl bg-[var(--bg-card)] border border-[var(--border-subtle)] p-6 text-center space-y-3">
        <Loader2 className="w-6 h-6 animate-spin text-emerald-600 mx-auto" />
        <p className="text-xs font-bold text-[var(--text-secondary)]">
          {t('در حال بازیابی نشست بکند...', 'Restoring backend workspace session...')}
        </p>
      </div>
    </div>
  );
};

export const RequireOrgGuard: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { orgSlug } = useParams<{ orgSlug: string }>();
  const location = useLocation();
  const { organizations } = usePlatformStore();
  const {
    currentAccount,
    backendOrgs,
    isAuthenticated,
    isBackendAuthenticated,
    backendRefreshing,
    canEnterOrganization,
    activeOrgSlug,
    setActiveOrgSlug,
  } = useAuthSession();
  const { t } = useUiPreferences();

  const backendEntry = backendOrgs.find((e) => e.organization.slug === orgSlug);
  const demoOrg = organizations.find((o) => o.slug === orgSlug);

  const permitted = Boolean(
    (isBackendAuthenticated && backendEntry) ||
      (currentAccount && demoOrg && canEnterOrganization(demoOrg.id))
  );

  React.useEffect(() => {
    if (permitted && orgSlug && activeOrgSlug !== orgSlug) {
      setActiveOrgSlug(orgSlug);
    }
  }, [permitted, orgSlug, activeOrgSlug, setActiveOrgSlug]);

  if (backendRefreshing && !currentAccount && !backendEntry) {
    return <SessionLoadingView />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }

  // Pure backend authenticated user (not using demo persona): enforce strict tenant membership check
  if (!currentAccount && isBackendAuthenticated) {
    if (!backendEntry) {
      return (
        <UnauthorizedView
          reason={t(
            'حساب بکند شما عضویت فعالی در این سازمان ندارد و دسترسی مستاجر مسدود است.',
            'Your backend account does not hold an active membership in this organization.'
          )}
        />
      );
    }
    return <>{children}</>;
  }

  if (!demoOrg && !backendEntry) {
    return <NotFoundView />;
  }

  if (!permitted) {
    return (
      <UnauthorizedView
        reason={t(
          'شما عضو این سازمان نیستید یا سشن پشتیبانی فعالی برای آن ندارید.',
          'You are not a member of this organization and do not hold an active support consent session.'
        )}
      />
    );
  }

  return <>{children}</>;
};

export const RequireExpertGuard: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const {
    currentAccount,
    isAuthenticated,
    isBackendAuthenticated,
    backendRefreshing,
  } = useAuthSession();
  const { t } = useUiPreferences();

  if (backendRefreshing && !isAuthenticated) {
    return <SessionLoadingView />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }

  // Verified backend users can enter /expert to create or manage their Live Backend Expert Profile
  if (!currentAccount && isBackendAuthenticated) {
    return <>{children}</>;
  }

  if (
    currentAccount &&
    (!currentAccount.environments.includes('expert') || !currentAccount.expertProfileId) &&
    !isBackendAuthenticated
  ) {
    return (
      <UnauthorizedView
        reason={t(
          'این حساب کاربری پروفایل متخصص فعال در شبکه خبرگان LogBridge ندارد.',
          'This account does not hold an active Expert profile in the LogBridge network.'
        )}
      />
    );
  }

  return <>{children}</>;
};

export const RequireAdminGuard: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const {
    currentAccount,
    backendUser,
    isAuthenticated,
    isBackendAuthenticated,
    backendRefreshing,
  } = useAuthSession();
  const { t } = useUiPreferences();

  const isBackendPlatformAdmin = Boolean(isBackendAuthenticated && backendUser?.is_platform_admin);

  if (backendRefreshing && !currentAccount && !isBackendPlatformAdmin) {
    return <SessionLoadingView />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }

  if (!currentAccount?.isPlatformAdmin && !isBackendPlatformAdmin) {
    return (
      <UnauthorizedView
        reason={t(
          'ورود به پنل حاکمیت پلتفرم منحصراً در اختیار مدیر کل پلتفرم (Platform Admin) است.',
          'Platform Administration console is strictly restricted to Platform Admin accounts.'
        )}
      />
    );
  }

  return <>{children}</>;
};
