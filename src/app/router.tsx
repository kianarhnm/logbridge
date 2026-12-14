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

// Layouts (lazy-split per environment for clean bundle sizing)
const PublicLayout = React.lazy(() =>
  import('../layouts/PublicLayout').then((m) => ({ default: m.PublicLayout }))
);
const OrganizationLayout = React.lazy(() =>
  import('../layouts/OrganizationLayout').then((m) => ({ default: m.OrganizationLayout }))
);
const ExpertLayout = React.lazy(() =>
  import('../layouts/ExpertLayout').then((m) => ({ default: m.ExpertLayout }))
);
const PlatformAdminLayout = React.lazy(() =>
  import('../layouts/PlatformAdminLayout').then((m) => ({ default: m.PlatformAdminLayout }))
);

// Public pages
const LandingPage = React.lazy(() =>
  import('../pages/public/LandingPage').then((m) => ({ default: m.LandingPage }))
);
const FeaturesPage = React.lazy(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.FeaturesPage }))
);
const HowItWorksPage = React.lazy(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.HowItWorksPage }))
);
const DomainsOverviewPage = React.lazy(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.DomainsOverviewPage }))
);
const ExpertNetworkPage = React.lazy(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.ExpertNetworkPage }))
);
const PricingPage = React.lazy(() =>
  import('../pages/public/MarketingPages').then((m) => ({ default: m.PricingPage }))
);
const PublicDocsPage = React.lazy(() =>
  import('../pages/public/PublicDocsPage').then((m) => ({ default: m.PublicDocsPage }))
);
const LoginPage = React.lazy(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.LoginPage }))
);
const SignupChoicePage = React.lazy(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.SignupChoicePage }))
);
const RegisterOrganizationPage = React.lazy(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.RegisterOrganizationPage }))
);
const ApplyAsExpertPage = React.lazy(() =>
  import('../pages/public/AuthPages').then((m) => ({ default: m.ApplyAsExpertPage }))
);

// Organization pages
const OrgOverviewPage = React.lazy(() =>
  import('../pages/organization/OrgOverviewAndOnboardingPages').then((m) => ({ default: m.OrgOverviewPage }))
);
const OrgOnboardingWizardPage = React.lazy(() =>
  import('../pages/organization/OrgOverviewAndOnboardingPages').then((m) => ({ default: m.OrgOnboardingWizardPage }))
);
const OrgMonitoringHubPage = React.lazy(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgMonitoringHubPage }))
);
const OrgModuleDetailPage = React.lazy(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgModuleDetailPage }))
);
const OrgLogsPage = React.lazy(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgLogsPage }))
);
const OrgAlertsPage = React.lazy(() =>
  import('../pages/organization/OrgMonitoringPages').then((m) => ({ default: m.OrgAlertsPage }))
);
const OrgIncidentsPage = React.lazy(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgIncidentsPage }))
);
const OrgIncidentDetailPage = React.lazy(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgIncidentDetailPage }))
);
const OrgPoliciesPage = React.lazy(() =>
  import('../pages/organization/OrgIncidentAndPolicyPages').then((m) => ({ default: m.OrgPoliciesPage }))
);
const OrgSlosPage = React.lazy(() =>
  import('../pages/organization/OrgSlosPage').then((m) => ({ default: m.OrgSlosPage }))
);
const OrgSanitizationPage = React.lazy(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgSanitizationPage }))
);
const OrgExpertRequestsPage = React.lazy(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgExpertRequestsPage }))
);
const OrgCollaborationPage = React.lazy(() =>
  import('../pages/organization/OrgPrivacyAndExpertPages').then((m) => ({ default: m.OrgCollaborationPage }))
);
const OrgKnowledgeBasePage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgKnowledgeBasePage }))
);
const OrgServicesPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgServicesPage }))
);
const OrgDependenciesPage = React.lazy(() =>
  import('../pages/organization/OrgDependenciesPage').then((m) => ({ default: m.OrgDependenciesPage }))
);
const OrgIntegrationsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgIntegrationsPage }))
);
const OrgTeamsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgTeamsPage }))
);
const OrgMembersPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgMembersPage }))
);
const OrgRolesPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgRolesPage }))
);
const OrgAnalyticsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgAnalyticsPage }))
);
const OrgNotificationsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgNotificationsPage }))
);
const OrgSettingsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgSettingsPage }))
);
const OrgBillingPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgBillingPage }))
);
const OrgAuditLogsPage = React.lazy(() =>
  import('../pages/organization/OrgKnowledgeAndGovernancePages').then((m) => ({ default: m.OrgAuditLogsPage }))
);

// Expert pages
const ExpertOverviewPage = React.lazy(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertOverviewPage }))
);
const ExpertProfilePage = React.lazy(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertProfilePage }))
);
const ExpertSkillsPage = React.lazy(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertSkillsPage }))
);
const ExpertEmploymentPage = React.lazy(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertEmploymentPage }))
);
const ExpertCredentialsPage = React.lazy(() =>
  import('../pages/expert/ExpertOverviewAndProfilePages').then((m) => ({ default: m.ExpertCredentialsPage }))
);
const ExpertOpportunitiesPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertOpportunitiesPage }))
);
const ExpertRequestDetailPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertRequestDetailPage }))
);
const ExpertProposalsPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertProposalsPage }))
);
const ExpertProjectsPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertProjectsPage }))
);
const ExpertCollaborationPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertCollaborationPage }))
);
const ExpertMessagesPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertMessagesPage }))
);
const ExpertResolutionReportsPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertResolutionReportsPage }))
);
const ExpertReviewsPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertReviewsPage }))
);
const ExpertEarningsPage = React.lazy(() =>
  import('../pages/expert/ExpertCasesAndCollaborationPages').then((m) => ({ default: m.ExpertEarningsPage }))
);

// Admin pages
const PlatformOverviewPage = React.lazy(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.PlatformOverviewPage }))
);
const AdminOrgsAndUsersPage = React.lazy(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminOrgsAndUsersPage }))
);
const AdminExpertVerificationPage = React.lazy(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminExpertVerificationPage }))
);
const AdminMarketplaceOpsPage = React.lazy(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminMarketplaceOpsPage }))
);
const AdminDisputesPage = React.lazy(() =>
  import('../pages/admin/AdminGovernancePages').then((m) => ({ default: m.AdminDisputesPage }))
);
const AdminRevenueAnalyticsPage = React.lazy(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminRevenueAnalyticsPage }))
);
const AdminAuditEventsPage = React.lazy(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminAuditEventsPage }))
);
const AdminSupportAccessPage = React.lazy(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminSupportAccessPage }))
);
const AdminConfigPage = React.lazy(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminConfigPage }))
);
const AdminObservabilityPage = React.lazy(() =>
  import('../pages/admin/AdminOperationsPages').then((m) => ({ default: m.AdminObservabilityPage }))
);

const RouteLoadingFallback: React.FC = () => (
  <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-secondary)] flex items-center justify-center font-mono text-xs">
    Loading LogBridge Environment...
  </div>
);

export const AppRoutes: React.FC = () => (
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
        <Route path="incidents" element={<OrgIncidentsPage />} />
        <Route path="incidents/:incidentId" element={<OrgIncidentDetailPage />} />
        <Route path="policies" element={<OrgPoliciesPage />} />
        <Route path="slos" element={<OrgSlosPage />} />
        <Route path="sanitization" element={<OrgSanitizationPage />} />
        <Route path="expert-requests" element={<OrgExpertRequestsPage />} />
        <Route path="collaboration" element={<OrgCollaborationPage />} />
        <Route path="collaboration/:projectId" element={<OrgCollaborationPage />} />
        <Route path="knowledge-base" element={<OrgKnowledgeBasePage />} />
        <Route path="services" element={<OrgServicesPage />} />
        <Route path="dependencies" element={<OrgDependenciesPage />} />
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
);

export const AppRouter: React.FC = () => (
  <BrowserRouter>
    <AppRoutes />
  </BrowserRouter>
);
