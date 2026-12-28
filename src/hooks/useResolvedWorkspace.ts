/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { useAuthSession, type ResolvedOrgContext } from '../context/AuthSessionContext';
import { usePlatformStore } from '../context/PlatformStoreContext';
import type { Expert } from '../types';

export interface ExtendedResolvedOrgContext extends ResolvedOrgContext {
  isUnresolved: boolean;
  requestedSlug: string;
}

export function useResolvedOrg(orgSlug?: string): ExtendedResolvedOrgContext {
  const { resolveOrganizationBySlug } = useAuthSession();
  const { organizations } = usePlatformStore();

  const resolved = resolveOrganizationBySlug(orgSlug);
  if (resolved) {
    return {
      ...resolved,
      isUnresolved: false,
      requestedSlug: orgSlug || resolved.org.slug,
    };
  }

  const trimmedSlug = (orgSlug || '').trim();
  const isUnresolved = Boolean(trimmedSlug);

  return {
    org: organizations[0],
    isDemoOrg: !isUnresolved,
    isBackendOrg: false,
    isUnresolved,
    requestedSlug: trimmedSlug || organizations[0].slug,
  };
}

export interface ResolvedExpertContext {
  expert: Expert;
  isDemoExpert: boolean;
  isBackendExpert: boolean;
}

export function useResolvedExpert(): ResolvedExpertContext {
  const { currentAccount, backendExpertProfile, backendUser, isBackendAuthenticated } =
    useAuthSession();
  const { experts } = usePlatformStore();

  if (currentAccount?.expertProfileId) {
    const matched = experts.find((e) => e.id === currentAccount.expertProfileId);
    if (matched) {
      return {
        expert: matched,
        isDemoExpert: true,
        isBackendExpert: Boolean(backendExpertProfile),
      };
    }
  }

  if (!currentAccount && isBackendAuthenticated) {
    const emailLabel = backendUser?.email || backendExpertProfile?.email || 'Expert Account';
    const initials = emailLabel.slice(0, 2).toUpperCase();
    const headline =
      backendExpertProfile?.headline?.trim() || 'Live Backend Specialist';
    const summary =
      backendExpertProfile?.professional_summary?.trim() ||
      'Live backend expert profile synchronized via Django API.';
    const verified = Boolean(
      backendExpertProfile?.is_collaboration_permitted ||
        backendExpertProfile?.is_eligible_for_collaboration
    );

    const synthetic: Expert = {
      id: backendExpertProfile?.id || backendUser?.id || 'backend-expert',
      accountId: backendUser?.id || 'backend-expert',
      name: emailLabel,
      avatar: initials,
      title: { fa: headline, en: headline },
      bio: { fa: summary, en: summary },
      domains: ['software'],
      modules: ['software'],
      skills: backendExpertProfile?.skills?.map((s) => s.name) || [],
      skillEntries: [],
      employmentHistory: [],
      credentialEntries: [],
      rating: 5,
      reviewCount: 0,
      completedCases: 0,
      hourlyRate: 'Live Backend Profile',
      availableNow: backendExpertProfile?.availability_status === 'available',
      availability: {
        fa: backendExpertProfile?.availability_status || 'available',
        en: backendExpertProfile?.availability_status || 'available',
      },
      certifications: [],
      verificationStatus: verified ? 'verified' : 'pending',
      verified,
      ndaAccepted: true,
      joinedAt: backendExpertProfile?.created_at?.slice(0, 10) || '',
    };

    return {
      expert: synthetic,
      isDemoExpert: false,
      isBackendExpert: true,
    };
  }

  return {
    expert: experts[0],
    isDemoExpert: true,
    isBackendExpert: Boolean(backendExpertProfile),
  };
}
