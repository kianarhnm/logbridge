/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import {
  NotFoundView,
  RequireAdminGuard,
  RequireExpertGuard,
  RequireOrgGuard,
} from '../components/common/EnvironmentGuards';
import { PublicLayout } from '../layouts/PublicLayout';
import { LandingPage } from '../pages/public/LandingPage';

const CHUNK_RELOAD_KEY = 'logbridge_chunk_reload_at';
const CHUNK_RELOAD_WINDOW_MS = 10_000;

function isDynamicImportError(error: unknown): boolean {
  const message =
    error instanceof Error
      ? `${error.name} ${error.message}`
      : typeof error === 'string'
      ? error
      : '';
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|ChunkLoadError|Loading chunk .* failed/i.test(
    message
  );
}

export function lazyWithRetry<T extends React.ComponentType<any>>(
  importer: () => Promise<{ default: T }>,
  retries = 2
): React.LazyExoticComponent<T> {
  return React.lazy(async () => {
    let lastError: unknown;
    for (let attempt = 0; attempt <= retries; attempt += 1) {
      try {
        return await importer();
      } catch (err) {
        lastError = err;
        if (!isDynamicImportError(err) || attempt === retries) {
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, 250 * (attempt + 1)));
      }
    }

    if (
      typeof window !== 'undefined' &&
      isDynamicImportError(lastError) &&
      typeof window.location?.reload === 'function'
    ) {
      try {
        const now = Date.now();
        const prev = Number(window.sessionStorage.getItem(CHUNK_RELOAD_KEY) || '0');
        if (!prev || now - prev > CHUNK_RELOAD_WINDOW_MS) {
          window.sessionStorage.setItem(CHUNK_RELOAD_KEY, String(now));
          window.location.reload();
          return new Promise<{ default: T }>(() => {});
        }
      } catch {
        // Ignore storage errors and surface to ErrorBoundary
      }
    }

    throw lastError;
  });
}

// Layouts (PublicLayout is eager so `/` never depends on a secondary dynamic import)
const OrganizationLayout = lazyWithRetry(() =>
  import('../layouts/OrganizationLayout').then((m) => ({ default: m.OrganizationLayout }))
);
const ExpertLayout = lazyWithRetry(() =>
  import('../layouts/ExpertLayout').then((m) => ({ default: m.ExpertLayout }))
);
const PlatformAdminLayout = lazyWithRetry(() =>
  import('../layouts/PlatformAdminLayout').then((m) => ({ default: m.PlatformAdminLayout }))
);

// Public pages (LandingPage is eager)
const FeaturesPage = lazyWithRetry(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.FeaturesPage }))
);
const HowItWorksPage = lazyWithRetry(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.HowItWorksPage }))
);
const DomainsOverviewPage = lazyWithRetry(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.DomainsOverviewPage }))
);
const ExpertNetworkPage = lazyWithRetry(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.ExpertNetworkPage }))
);
const PricingPage = lazyWithRetry(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.PricingPage }))
);
const PublicDocsPage = lazyWithRetry(() =>
  import('../pages/public/PublicDocsPage').then((m) => ({ default: m.PublicDocsPage }))
);
const BusinessDossierPage = lazyWithRetry(() =>
  import('../pages/public/BusinessDossierPage').then((m) => ({ default: m.BusinessDossierPage }))
);
const LoginPage = lazyWithRetry(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.LoginPage }))
);
const SignupChoicePage = lazyWithRetry(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.SignupChoicePage }))
);
const RegisterOrganizationPage = lazyWithRetry(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.RegisterOrganizationPage }))
);
const ApplyAsExpertPage = lazyWithRetry(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.ApplyAsExpertPage }))
);

// Organization pages
const OrgOverviewPage = lazyWithRetry(() =>
  import('../pages/organization/OrgOverviewAndOnboardingPages').then((m) => ({ default: m.OrgOverviewPage }))
);
const OrgOnboardingWizardPage = lazyWithRetry(() =>
  import('../pages/organization/OrgOverviewAndOnboardingPages').then((m) => ({ default: m.OrgOnboardingWizardPage }))
);
const OrgMonitoringHubPage = lazyWithRetry(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgMonitoringHubPage }))
);
const OrgModuleDetailPage = lazyWithRetry(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgModuleDetailPage }))
);
const OrgLogsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgLogsPage }))
);
const OrgAlertsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgAlertsPage }))
);
const OrgObservabilityPage = lazyWithRetry(() =>
  import('../pages/organization/OrgObservabilityPage').then((m) => ({ default: m.OrgObservabilityPage }))
);
const OrgIncidentsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgIncidentsPage }))
);
const OrgIncidentDetailPage = lazyWithRetry(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgIncidentDetailPage }))
);
const OrgPoliciesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgPoliciesPage }))
);
const OrgSlosPage = lazyWithRetry(() =>
  import('../pages/organization/OrgSlosPage').then((m) => ({ default: m.OrgSlosPage }))
);
const OrgServiceReliabilityPage = lazyWithRetry(() =>
  import('../pages/organization/OrgServiceReliabilityPage').then((m) => ({
    default: m.OrgServiceReliabilityPage,
  }))
);
const OrgSanitizationPage = lazyWithRetry(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgSanitizationPage }))
);
const OrgExpertRequestsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgExpertRequestsPage }))
);
const OrgCollaborationPage = lazyWithRetry(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgCollaborationPage }))
);
const OrgKnowledgeBasePage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgKnowledgeBasePage }))
);
const OrgServicesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgServicesPage }))
);
const OrgAssetsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgAssetsPage').then((m) => ({ default: m.OrgAssetsPage }))
);
const OrgTechnicalCasesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgTechnicalCasesPage').then((m) => ({ default: m.OrgTechnicalCasesPage }))
);
const OrgCompliancePage = lazyWithRetry(() =>
  import('../pages/organization/OrgCompliancePage').then((m) => ({ default: m.OrgCompliancePage }))
);
const OrgSecurityOperationsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgSecurityOperationsPage').then((m) => ({
    default: m.OrgSecurityOperationsPage,
  }))
);
const PublicSecurityDemoPage = lazyWithRetry(() =>
  import('../pages/organization/OrgSecurityOperationsPage').then((m) => ({
    default: m.PublicSecurityDemoPage,
  }))
);
const OrgRemediationPage = lazyWithRetry(() =>
  import('../pages/organization/OrgRemediationPage').then((m) => ({ default: m.OrgRemediationPage }))
);
const OrgDependenciesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgDependenciesPage').then((m) => ({ default: m.OrgDependenciesPage }))
);
const OrgChangesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgChangesPage').then((m) => ({ default: m.OrgChangesPage }))
);
const OrgActionItemsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgActionItemsPage').then((m) => ({ default: m.OrgActionItemsPage }))
);
const OrgReliabilityPage = lazyWithRetry(() =>
  import('../pages/organization/OrgReliabilityPage').then((m) => ({ default: m.OrgReliabilityPage }))
);
const OrgIntegrationsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgIntegrationsPage }))
);
const OrgTeamsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgTeamsPage }))
);
const OrgMembersPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgMembersPage }))
);
const OrgRolesPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgRolesPage }))
);
const OrgAnalyticsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgAnalyticsPage }))
);
const OrgNotificationsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgNotificationsPage }))
);
const OrgSettingsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgSettingsPage }))
);
const OrgBillingPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgBillingPage }))
);
const OrgAuditLogsPage = lazyWithRetry(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgAuditLogsPage }))
);

// Expert pages
const ExpertOverviewPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertOverviewPage }))
);
const ExpertProfilePage = lazyWithRetry(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertProfilePage }))
);
const ExpertSkillsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertSkillsPage }))
);
const ExpertEmploymentPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertEmploymentPage }))
);
const ExpertCredentialsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertCredentialsPage }))
);
const ExpertOpportunitiesPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertOpportunitiesPage }))
);
const ExpertRequestDetailPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertRequestDetailPage }))
);
const ExpertProposalsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertProposalsPage }))
);
const ExpertProjectsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertProjectsPage }))
);
const ExpertCollaborationPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertCollaborationPage }))
);
const ExpertMessagesPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertMessagesPage }))
);
const ExpertResolutionReportsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertResolutionReportsPage }))
);
const ExpertReviewsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertReviewsPage }))
);
const ExpertEarningsPage = lazyWithRetry(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertEarningsPage }))
);

// Admin pages
const PlatformOverviewPage = lazyWithRetry(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.PlatformOverviewPage }))
);
const AdminOrgsAndUsersPage = lazyWithRetry(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminOrgsAndUsersPage }))
);
const AdminExpertVerificationPage = lazyWithRetry(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminExpertVerificationPage }))
);
const AdminMarketplaceOpsPage = lazyWithRetry(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminMarketplaceOpsPage }))
);
const AdminDisputesPage = lazyWithRetry(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminDisputesPage }))
);
const AdminRevenueAnalyticsPage = lazyWithRetry(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminRevenueAnalyticsPage }))
);
const AdminAuditEventsPage = lazyWithRetry(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminAuditEventsPage }))
);
const AdminSupportAccessPage = lazyWithRetry(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminSupportAccessPage }))
);
const AdminConfigPage = lazyWithRetry(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminConfigPage }))
);
const AdminObservabilityPage = lazyWithRetry(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminObservabilityPage }))
);

const RouteLoadingFallback: React.FC = () => (
  <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-secondary)] flex items-center justify-center font-mono text-xs">
    Loading LogBridge Environment...
  </div>
);

interface RouteErrorBoundaryState {
  hasError: boolean;
}

class RouteErrorBoundary extends React.Component<
  { children: React.ReactNode },
  RouteErrorBoundaryState
> {
  state: RouteErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): RouteErrorBoundaryState {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)] flex items-center justify-center p-6">
          <div className="max-w-md w-full rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-card)] p-6 text-center space-y-4">
            <h1 className="text-base font-bold">
              خطا در بارگذاری صفحه / Unable to load view
            </h1>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              ممکن است نسخه برنامه به‌روزرسانی شده یا اتصال موقتاً قطع شده باشد. لطفاً صفحه را مجدداً بارگذاری کنید.
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="inline-flex items-center justify-center px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer transition"
            >
              بارگذاری مجدد / Reload Page
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export const AppRoutes: React.FC = () => (
  <RouteErrorBoundary>
    <Suspense fallback={<RouteLoadingFallback />}>
      <Routes>
      {/* Environment A: Public Website */}
      <Route element={<PublicLayout />}>
        <Route path="/" element={<LandingPage />} />
        <Route path="/features" element={<FeaturesPage />} />
        <Route path="/how-it-works" element={<HowItWorksPage />} />
        <Route path="/domains" element={<DomainsOverviewPage />} />
        <Route path="/experts" element={<ExpertNetworkPage />} />
        <Route path="/docs" element={<PublicDocsPage />} />
        <Route path="/docs/:docId" element={<PublicDocsPage />} />
        <Route path="/security-demo" element={<PublicSecurityDemoPage />} />
        <Route path="/dossier" element={<BusinessDossierPage />} />
        <Route path="/dossier/:phaseSlug" element={<BusinessDossierPage />} />
        <Route path="/pricing" element={<PricingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/signup" element={<SignupChoicePage />} />
        <Route path="/register-organization" element={<RegisterOrganizationPage />} />
        <Route path="/experts/apply" element={<ApplyAsExpertPage />} />
      </Route>

      {/* Environment B: Organization Console */}
      <Route
        path="/org/:orgSlug"
        element={
          <RequireOrgGuard>
            <OrganizationLayout />
          </RequireOrgGuard>
        }
      >
        <Route index element={<Navigate to="overview" replace />} />
        <Route path="overview" element={<OrgOverviewPage />} />
        <Route path="onboarding" element={<OrgOnboardingWizardPage />} />
        <Route path="monitoring" element={<OrgMonitoringHubPage />} />
        <Route path="monitoring/:moduleId" element={<OrgModuleDetailPage />} />
        <Route path="logs" element={<OrgLogsPage />} />
        <Route path="alerts" element={<OrgAlertsPage />} />
        <Route path="observability" element={<OrgObservabilityPage />} />
        <Route path="observability/:serviceId" element={<OrgObservabilityPage />} />
        <Route path="incidents" element={<OrgIncidentsPage />} />
        <Route path="incidents/:incidentId" element={<OrgIncidentDetailPage />} />
        <Route path="action-items" element={<OrgActionItemsPage />} />
        <Route path="reliability" element={<OrgReliabilityPage />} />
        <Route path="policies" element={<OrgPoliciesPage />} />
        <Route path="slos" element={<OrgSlosPage />} />
        <Route path="slos/services/:serviceId" element={<OrgServiceReliabilityPage />} />
        <Route path="sanitization" element={<OrgSanitizationPage />} />
        <Route path="expert-requests" element={<OrgExpertRequestsPage />} />
        <Route path="collaboration" element={<OrgCollaborationPage />} />
        <Route path="collaboration/:projectId" element={<OrgCollaborationPage />} />
        <Route path="knowledge-base" element={<OrgKnowledgeBasePage />} />
        <Route path="services" element={<OrgServicesPage />} />
        <Route path="assets" element={<OrgAssetsPage />} />
        <Route path="technical-cases" element={<OrgTechnicalCasesPage />} />
        <Route path="compliance" element={<OrgCompliancePage />} />
        <Route path="security-ops" element={<OrgSecurityOperationsPage />} />
        <Route path="remediation" element={<OrgRemediationPage />} />
        <Route path="dependencies" element={<OrgDependenciesPage />} />
        <Route path="changes" element={<OrgChangesPage />} />
        <Route path="changes/:changeId" element={<OrgChangesPage />} />
        <Route path="integrations" element={<OrgIntegrationsPage />} />
        <Route path="teams" element={<OrgTeamsPage />} />
        <Route path="members" element={<OrgMembersPage />} />
        <Route path="roles" element={<OrgRolesPage />} />
        <Route path="analytics" element={<OrgAnalyticsPage />} />
        <Route path="notifications" element={<OrgNotificationsPage />} />
        <Route path="settings" element={<OrgSettingsPage />} />
        <Route path="billing" element={<OrgBillingPage />} />
        <Route path="audit-logs" element={<OrgAuditLogsPage />} />
      </Route>

      {/* Environment C: Expert Workspace */}
      <Route
        path="/expert"
        element={
          <RequireExpertGuard>
            <ExpertLayout />
          </RequireExpertGuard>
        }
      >
        <Route index element={<ExpertOverviewPage />} />
        <Route path="profile" element={<ExpertProfilePage />} />
        <Route path="skills" element={<ExpertSkillsPage />} />
        <Route path="employment" element={<ExpertEmploymentPage />} />
        <Route path="credentials" element={<ExpertCredentialsPage />} />
        <Route path="opportunities" element={<ExpertOpportunitiesPage />} />
        <Route path="requests/:requestId" element={<ExpertRequestDetailPage />} />
        <Route path="proposals" element={<ExpertProposalsPage />} />
        <Route path="projects" element={<ExpertProjectsPage />} />
        <Route path="collaboration" element={<ExpertCollaborationPage />} />
        <Route path="collaboration/:projectId" element={<ExpertCollaborationPage />} />
        <Route path="messages" element={<ExpertMessagesPage />} />
        <Route path="reports" element={<ExpertResolutionReportsPage />} />
        <Route path="reviews" element={<ExpertReviewsPage />} />
        <Route path="earnings" element={<ExpertEarningsPage />} />
      </Route>

      {/* Environment D: Platform Admin */}
      <Route
        path="/admin"
        element={
          <RequireAdminGuard>
            <PlatformAdminLayout />
          </RequireAdminGuard>
        }
      >
        <Route index element={<PlatformOverviewPage />} />
        <Route path="organizations" element={<AdminOrgsAndUsersPage />} />
        <Route path="experts" element={<AdminExpertVerificationPage />} />
        <Route path="marketplace" element={<AdminMarketplaceOpsPage />} />
        <Route path="disputes" element={<AdminDisputesPage />} />
        <Route path="analytics" element={<AdminRevenueAnalyticsPage />} />
        <Route path="audit" element={<AdminAuditEventsPage />} />
        <Route path="support-access" element={<AdminSupportAccessPage />} />
        <Route path="config" element={<AdminConfigPage />} />
        <Route path="observability" element={<AdminObservabilityPage />} />
      </Route>

        <Route path="*" element={<NotFoundView />} />
      </Routes>
    </Suspense>
  </RouteErrorBoundary>
);

export const AppRouter: React.FC = () => (
  <BrowserRouter>
    <AppRoutes />
  </BrowserRouter>
);
