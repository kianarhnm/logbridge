/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { createContext, useContext, useEffect, useState } from 'react';
import {
  DemoAccount,
  MonitoringModuleId,
  Organization,
  SupportAccessSession,
} from '../types';
import { STORAGE_KEYS } from '../services/storageService';
import {
  canAccessModule,
  canAccessOrganization,
  hasOrgPermission,
  PermissionAction,
} from '../services/rbacService';
import { usePlatformStore } from './PlatformStoreContext';

interface AuthSessionContextValue {
  currentAccount: DemoAccount | null;
  isAuthenticated: boolean;
  activeOrgSlug: string;
  setActiveOrgSlug: (slug: string) => void;
  activeOrganization: Organization | undefined;
  activeSupportSession: SupportAccessSession | undefined;
  apiBearerToken: string;
  setApiBearerToken: (token: string) => void;
  switchDemoAccount: (accountId: string, accountOverride?: DemoAccount) => DemoAccount | null;
  loginWithEmail: (email: string) => { ok: boolean; account?: DemoAccount; defaultRoute?: string };
  logout: () => void;
  can: (action: PermissionAction, org?: Organization) => boolean;
  canEnterOrganization: (orgId: string) => boolean;
  canEnterModule: (orgId: string, moduleId: MonitoringModuleId) => boolean;
}

const AuthSessionContext = createContext<AuthSessionContextValue | undefined>(undefined);

export const AuthSessionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demoAccounts, organizations, supportSessions } = usePlatformStore();

  const [accountId, setAccountId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(STORAGE_KEYS.SESSION_ACCOUNT_ID);
    } catch {
      return null;
    }
  });

  const [activeOrgSlug, setActiveOrgSlugState] = useState<string>(() => {
    try {
      return localStorage.getItem(STORAGE_KEYS.ACTIVE_ORG_SLUG) || 'hypershop';
    } catch {
      return 'hypershop';
    }
  });

  // Kept strictly in React state (never stored in localStorage).
  const [apiBearerToken, setApiBearerToken] = useState<string>('');

  const currentAccount = accountId
    ? demoAccounts.find((a) => a.id === accountId) || null
    : null;

  useEffect(() => {
    try {
      if (accountId) {
        localStorage.setItem(STORAGE_KEYS.SESSION_ACCOUNT_ID, accountId);
      } else {
        localStorage.removeItem(STORAGE_KEYS.SESSION_ACCOUNT_ID);
      }
    } catch {
      // ignore
    }
  }, [accountId]);

  const setActiveOrgSlug = (slug: string) => {
    setActiveOrgSlugState(slug);
    try {
      localStorage.setItem(STORAGE_KEYS.ACTIVE_ORG_SLUG, slug);
    } catch {
      // ignore
    }
  };

  const activeOrganization = organizations.find((o) => o.slug === activeOrgSlug);

  const activeSupportSession = currentAccount?.isPlatformAdmin
    ? supportSessions.find((s) => s.active)
    : undefined;

  const getDefaultRouteForAccount = (account: DemoAccount): string => {
    if (account.isPlatformAdmin) return '/admin';
    if (account.orgMemberships.length > 0) {
      return `/org/${account.orgMemberships[0].organizationSlug}/overview`;
    }
    if (account.expertProfileId) return '/expert';
    return '/';
  };

  const switchDemoAccount = (nextAccountId: string, accountOverride?: DemoAccount): DemoAccount | null => {
    const found = accountOverride || demoAccounts.find((a) => a.id === nextAccountId);
    if (!found) return null;
    setAccountId(found.id);
    if (found.orgMemberships.length > 0) {
      setActiveOrgSlug(found.orgMemberships[0].organizationSlug);
    }
    return found;
  };

  const loginWithEmail = (email: string) => {
    const normalized = email.trim().toLowerCase();
    const found = demoAccounts.find((a) => a.email.toLowerCase() === normalized);
    if (!found) return { ok: false };
    setAccountId(found.id);
    if (found.orgMemberships.length > 0) {
      setActiveOrgSlug(found.orgMemberships[0].organizationSlug);
    }
    return {
      ok: true,
      account: found,
      defaultRoute: getDefaultRouteForAccount(found),
    };
  };

  const logout = () => {
    setAccountId(null);
    setApiBearerToken('');
  };

  const can = (action: PermissionAction, org?: Organization) =>
    hasOrgPermission(currentAccount, org || activeOrganization, action, activeSupportSession);

  const canEnterOrganization = (orgId: string) =>
    canAccessOrganization(currentAccount, orgId, activeSupportSession);

  const canEnterModule = (orgId: string, moduleId: MonitoringModuleId) =>
    canAccessModule(currentAccount, orgId, moduleId, activeSupportSession);

  return (
    <AuthSessionContext.Provider
      value={{
        currentAccount,
        isAuthenticated: !!currentAccount,
        activeOrgSlug,
        setActiveOrgSlug,
        activeOrganization,
        activeSupportSession,
        apiBearerToken,
        setApiBearerToken,
        switchDemoAccount,
        loginWithEmail,
        logout,
        can,
        canEnterOrganization,
        canEnterModule,
      }}
    >
      {children}
    </AuthSessionContext.Provider>
  );
};

export function useAuthSession() {
  const ctx = useContext(AuthSessionContext);
  if (!ctx) throw new Error('useAuthSession must be used within AuthSessionProvider');
  return ctx;
}
