/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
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
  isSupportSessionActive,
  PermissionAction,
} from '../services/rbacService';
import {
  AuthApiError,
  clearTokenRefreshHandler,
  getBackendMe,
  listBackendOrganizations,
  loginWithBackendCredentials,
  logoutBackendSession,
  refreshBackendAccessToken,
  registerTokenRefreshHandler,
  type BackendOrgMembershipEntry,
  type BackendUserDto,
} from '../services/authApiService';
import {
  getOwnExpertProfile,
  type ExpertOwnProfileDto,
} from '../services/collaborationApiService';
import { usePlatformStore } from './PlatformStoreContext';

export type WorkspaceSessionMode = 'backend' | 'hybrid' | 'demo' | null;

export interface ResolvedOrgContext {
  org: Organization;
  isDemoOrg: boolean;
  isBackendOrg: boolean;
  backendEntry?: BackendOrgMembershipEntry;
}

interface BackendLoginOutcome {
  access: string;
  user: BackendUserDto;
  organizations: BackendOrgMembershipEntry[];
  expertProfile: ExpertOwnProfileDto | null;
  defaultRoute: string;
}

interface AuthSessionContextValue {
  currentAccount: DemoAccount | null;
  backendUser: BackendUserDto | null;
  backendOrgs: BackendOrgMembershipEntry[];
  backendExpertProfile: ExpertOwnProfileDto | null;
  backendRefreshing: boolean;
  isAuthenticated: boolean;
  isBackendAuthenticated: boolean;
  isPlatformAdmin: boolean;
  authMode: 'backend' | 'demo' | null;
  workspaceMode: WorkspaceSessionMode;
  activeOrgSlug: string;
  setActiveOrgSlug: (slug: string) => void;
  activeOrganization: Organization | undefined;
  activeSupportSession: SupportAccessSession | undefined;
  apiBearerToken: string;
  setApiBearerToken: (token: string) => void;
  syncBackendSession: (token: string, user?: BackendUserDto | null) => Promise<void>;
  refreshBackendWorkspaceContext: (tokenOverride?: string) => Promise<{
    user: BackendUserDto | null;
    organizations: BackendOrgMembershipEntry[];
    expertProfile: ExpertOwnProfileDto | null;
  }>;
  loginBackend: (email: string, password: string) => Promise<BackendLoginOutcome>;
  switchDemoAccount: (accountId: string, accountOverride?: DemoAccount) => DemoAccount | null;
  loginWithEmail: (email: string) => { ok: boolean; account?: DemoAccount; defaultRoute?: string };
  logout: () => void;
  resolveOrganizationBySlug: (slug?: string) => ResolvedOrgContext | null;
  can: (action: PermissionAction, org?: Organization) => boolean;
  canEnterOrganization: (orgIdOrSlug: string) => boolean;
  canEnterModule: (orgId: string, moduleId: MonitoringModuleId) => boolean;
}

const AuthSessionContext = createContext<AuthSessionContextValue | undefined>(undefined);

function mapBackendOrgToUiOrg(entry: BackendOrgMembershipEntry): Organization {
  const { organization } = entry;
  const industryLabel = organization.industry?.trim() || 'Cloud & Software Operations';
  return {
    id: organization.id,
    slug: organization.slug,
    name: {
      fa: organization.name,
      en: organization.name,
    },
    industry: {
      fa: industryLabel,
      en: industryLabel,
    },
    planTier: 'growth',
    health: 'healthy',
    onboardingCompleted: true,
    onboardingStep: 6,
    retentionDays: 30,
    defaultSanitizationMode: 'strict_redaction',
    requireDualApprovalForSharing: true,
    status: organization.status === 'suspended' ? 'suspended' : 'active',
    createdAt: organization.created_at || new Date().toISOString().slice(0, 10),
  };
}

function readBackendHint(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEYS.BACKEND_SESSION_HINT) === '1';
  } catch {
    return false;
  }
}

function setBackendHint(active: boolean): void {
  try {
    if (active) {
      localStorage.setItem(STORAGE_KEYS.BACKEND_SESSION_HINT, '1');
    } else {
      localStorage.removeItem(STORAGE_KEYS.BACKEND_SESSION_HINT);
    }
  } catch {
    // ignore storage failures
  }
}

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

  // Kept strictly in React state/ref (never persisted in localStorage).
  const [apiBearerToken, setApiBearerTokenState] = useState<string>('');
  const apiBearerTokenRef = useRef<string>('');
  const [backendUser, setBackendUser] = useState<BackendUserDto | null>(null);
  const [backendOrgs, setBackendOrgs] = useState<BackendOrgMembershipEntry[]>([]);
  const [backendExpertProfile, setBackendExpertProfile] = useState<ExpertOwnProfileDto | null>(null);
  const [backendRefreshing, setBackendRefreshing] = useState<boolean>(() => {
    try {
      return !localStorage.getItem(STORAGE_KEYS.SESSION_ACCOUNT_ID) && readBackendHint();
    } catch {
      return false;
    }
  });

  const currentAccount = accountId
    ? demoAccounts.find((a) => a.id === accountId) || null
    : null;

  const isBackendAuthenticated = Boolean(backendUser || apiBearerToken.trim());
  const isPlatformAdmin = Boolean(
    currentAccount?.isPlatformAdmin || (isBackendAuthenticated && backendUser?.is_platform_admin)
  );
  const isAuthenticated = Boolean(currentAccount || isBackendAuthenticated);
  const authMode: 'backend' | 'demo' | null = currentAccount
    ? 'demo'
    : isBackendAuthenticated
    ? 'backend'
    : null;
  const workspaceMode: WorkspaceSessionMode =
    currentAccount && isBackendAuthenticated
      ? 'hybrid'
      : isBackendAuthenticated
      ? 'backend'
      : currentAccount
      ? 'demo'
      : null;

  const setApiBearerToken = useCallback((token: string) => {
    apiBearerTokenRef.current = token;
    setApiBearerTokenState(token);
  }, []);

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

  const setActiveOrgSlug = useCallback((slug: string) => {
    setActiveOrgSlugState(slug);
    try {
      localStorage.setItem(STORAGE_KEYS.ACTIVE_ORG_SLUG, slug);
    } catch {
      // ignore
    }
  }, []);

  const clearBackendAuthState = useCallback(() => {
    setApiBearerToken('');
    setBackendUser(null);
    setBackendOrgs([]);
    setBackendExpertProfile(null);
    setBackendHint(false);
  }, [setApiBearerToken]);

  const refreshBackendWorkspaceContext = useCallback(
    async (tokenOverride?: string) => {
      const token = (tokenOverride ?? apiBearerTokenRef.current).trim();
      const opts = token ? { bearerToken: token } : {};

      let meAuthRejected = false;
      const [meRes, orgsRes, expertRes] = await Promise.all([
        getBackendMe(opts).catch((err) => {
          if (err instanceof AuthApiError && err.status === 401) {
            meAuthRejected = true;
          }
          return null;
        }),
        listBackendOrganizations(opts).catch(() => [] as BackendOrgMembershipEntry[]),
        getOwnExpertProfile(opts).catch(() => null),
      ]);

      if (meAuthRejected) {
        clearBackendAuthState();
        return {
          user: null,
          organizations: [] as BackendOrgMembershipEntry[],
          expertProfile: null,
        };
      }

      const validUser = meRes && typeof meRes.email === 'string' ? meRes : null;
      const validOrgs = Array.isArray(orgsRes)
        ? orgsRes.filter((item) => item && item.organization && item.organization.slug)
        : [];
      const validExpert = expertRes && typeof expertRes.id === 'string' ? expertRes : null;

      if (validUser) {
        setBackendUser(validUser);
      }
      setBackendOrgs(validOrgs);
      setBackendExpertProfile(validExpert);

      return {
        user: validUser,
        organizations: validOrgs,
        expertProfile: validExpert,
      };
    },
    [clearBackendAuthState]
  );

  // Register automatic 401 refresh handler ONLY while an explicit backend session is active.
  useEffect(() => {
    if (!isBackendAuthenticated) {
      clearTokenRefreshHandler();
      return;
    }

    registerTokenRefreshHandler(async () => {
      try {
        const refreshed = await refreshBackendAccessToken();
        if (refreshed?.access) {
          setApiBearerToken(refreshed.access);
          setBackendHint(true);
          return refreshed.access;
        }
        clearBackendAuthState();
      } catch (err) {
        // Clear stale auth state on definitive rejection (revoked/expired cookie); keep state on transient 5xx/offline.
        if (err instanceof AuthApiError && (err.status === 401 || err.status === 403)) {
          clearBackendAuthState();
        }
      }
      return null;
    });

    return () => {
      clearTokenRefreshHandler();
    };
  }, [clearBackendAuthState, isBackendAuthenticated, setApiBearerToken]);

  // On mount: if user previously logged into backend (non-secret hint), restore memory token via HttpOnly cookie.
  useEffect(() => {
    if (!readBackendHint() || apiBearerTokenRef.current.trim()) {
      setBackendRefreshing(false);
      return;
    }

    let cancelled = false;
    setBackendRefreshing(true);

    void (async () => {
      try {
        const refreshed = await refreshBackendAccessToken();
        if (cancelled) return;
        if (refreshed?.access) {
          setApiBearerToken(refreshed.access);
          await refreshBackendWorkspaceContext(refreshed.access);
        } else {
          setBackendHint(false);
        }
      } catch {
        if (!cancelled) {
          setBackendHint(false);
        }
      } finally {
        if (!cancelled) {
          setBackendRefreshing(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [refreshBackendWorkspaceContext, setApiBearerToken]);

  const syncBackendSession = useCallback(
    async (token: string, user?: BackendUserDto | null) => {
      setApiBearerToken(token);
      if (token.trim()) {
        setBackendHint(true);
      }
      if (user) {
        setBackendUser(user);
      }
      await refreshBackendWorkspaceContext(token);
    },
    [refreshBackendWorkspaceContext, setApiBearerToken]
  );

  const loginBackend = useCallback(
    async (email: string, password: string): Promise<BackendLoginOutcome> => {
      const res = await loginWithBackendCredentials({
        email: email.trim(),
        password,
      });
      setAccountId(null);
      setApiBearerToken(res.access);
      setBackendUser(res.user);
      setBackendHint(true);

      const hydrated = await refreshBackendWorkspaceContext(res.access);
      const effectiveUser = hydrated.user || res.user;
      const orgs = hydrated.organizations;
      const expertProfile = hydrated.expertProfile;

      let defaultRoute = '/signup';
      if (effectiveUser.is_platform_admin) {
        if (orgs.length > 0) {
          setActiveOrgSlug(orgs[0].organization.slug);
        }
        defaultRoute = '/admin';
      } else if (orgs.length > 0) {
        setActiveOrgSlug(orgs[0].organization.slug);
        defaultRoute = `/org/${orgs[0].organization.slug}/overview`;
      } else if (expertProfile) {
        defaultRoute = '/expert';
      }

      return {
        access: res.access,
        user: effectiveUser,
        organizations: orgs,
        expertProfile,
        defaultRoute,
      };
    },
    [refreshBackendWorkspaceContext, setActiveOrgSlug, setApiBearerToken]
  );

  const resolveOrganizationBySlug = useCallback(
    (slug?: string): ResolvedOrgContext | null => {
      if (!slug) return null;
      const demoOrg = organizations.find((o) => o.slug === slug);
      const backendEntry = backendOrgs.find((e) => e.organization.slug === slug);

      if (demoOrg) {
        return {
          org: demoOrg,
          isDemoOrg: true,
          isBackendOrg: Boolean(backendEntry),
          backendEntry,
        };
      }
      if (backendEntry) {
        return {
          org: mapBackendOrgToUiOrg(backendEntry),
          isDemoOrg: false,
          isBackendOrg: true,
          backendEntry,
        };
      }
      return null;
    },
    [organizations, backendOrgs]
  );

  const resolvedActive = resolveOrganizationBySlug(activeOrgSlug);
  const activeOrganization = resolvedActive?.org;

  const activeSupportSession = currentAccount?.isPlatformAdmin
    ? supportSessions.find((s) => isSupportSessionActive(s))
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
    const tokenSnapshot = apiBearerTokenRef.current.trim();
    const hadBackend = Boolean(backendUser || tokenSnapshot || readBackendHint());
    setAccountId(null);
    setApiBearerToken('');
    setBackendUser(null);
    setBackendOrgs([]);
    setBackendExpertProfile(null);
    setBackendHint(false);
    clearTokenRefreshHandler();
    if (hadBackend) {
      void logoutBackendSession({ bearerToken: tokenSnapshot || undefined }).catch(() => {
        // Ignore network errors when tearing down client session
      });
    }
  };

  const can = (action: PermissionAction, org?: Organization) => {
    const targetOrg = org || activeOrganization;
    if (
      isBackendAuthenticated &&
      targetOrg &&
      backendOrgs.some(
        (entry) =>
          entry.organization.id === targetOrg.id || entry.organization.slug === targetOrg.slug
      )
    ) {
      const entry = backendOrgs.find(
        (item) =>
          item.organization.id === targetOrg.id || item.organization.slug === targetOrg.slug
      );
      if (!currentAccount) {
        return entry?.membership.status === 'active';
      }
    }
    return hasOrgPermission(currentAccount, targetOrg, action, activeSupportSession);
  };

  const canEnterOrganization = (orgIdOrSlug: string) => {
    if (
      isBackendAuthenticated &&
      backendOrgs.some(
        (entry) =>
          entry.organization.id === orgIdOrSlug || entry.organization.slug === orgIdOrSlug
      )
    ) {
      return true;
    }
    return canAccessOrganization(currentAccount, orgIdOrSlug, activeSupportSession);
  };

  const canEnterModule = (orgId: string, moduleId: MonitoringModuleId) => {
    if (
      !currentAccount &&
      isBackendAuthenticated &&
      backendOrgs.some((entry) => entry.organization.id === orgId)
    ) {
      return true;
    }
    return canAccessModule(currentAccount, orgId, moduleId, activeSupportSession);
  };

  return (
    <AuthSessionContext.Provider
      value={{
        currentAccount,
        backendUser,
        backendOrgs,
        backendExpertProfile,
        backendRefreshing,
        isAuthenticated,
        isBackendAuthenticated,
        isPlatformAdmin,
        authMode,
        workspaceMode,
        activeOrgSlug,
        setActiveOrgSlug,
        activeOrganization,
        activeSupportSession,
        apiBearerToken,
        setApiBearerToken,
        syncBackendSession,
        refreshBackendWorkspaceContext,
        loginBackend,
        switchDemoAccount,
        loginWithEmail,
        logout,
        resolveOrganizationBySlug,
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
