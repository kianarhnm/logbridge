"""Versioned organization URL routing under /api/v1/organizations/."""

from django.urls import include, path

from apps.organizations.views import (
    DepartmentListCreateView,
    OrganizationDetailView,
    OrganizationInvitationAcceptView,
    OrganizationInvitationListCreateView,
    OrganizationInvitationRevokeView,
    OrganizationListCreateView,
    OrganizationMemberListView,
    OrganizationOperationsOverviewView,
    OrganizationUsageView,
    TeamListCreateView,
    TeamMemberAddView,
)

urlpatterns = [
    path("", OrganizationListCreateView.as_view(), name="org-list-create"),
    path("invitations/accept/", OrganizationInvitationAcceptView.as_view(), name="org-invitation-accept"),
    path("<slug:slug>/", OrganizationDetailView.as_view(), name="org-detail"),
    path("<slug:slug>/usage/", OrganizationUsageView.as_view(), name="org-usage"),
    path(
        "<slug:slug>/operations/overview/",
        OrganizationOperationsOverviewView.as_view(),
        name="org-operations-overview",
    ),
    path("<slug:slug>/members/", OrganizationMemberListView.as_view(), name="org-member-list"),
    path("<slug:slug>/invitations/", OrganizationInvitationListCreateView.as_view(), name="org-invitation-list-create"),
    path(
        "<slug:slug>/invitations/<uuid:invitation_id>/revoke/",
        OrganizationInvitationRevokeView.as_view(),
        name="org-invitation-revoke",
    ),
    path("<slug:slug>/departments/", DepartmentListCreateView.as_view(), name="org-department-list-create"),
    path("<slug:slug>/teams/", TeamListCreateView.as_view(), name="org-team-list-create"),
    path("<slug:slug>/teams/<uuid:team_id>/members/", TeamMemberAddView.as_view(), name="org-team-member-add"),
    path("<slug:slug>/", include("apps.rbac.urls")),
    path("<slug:slug>/", include("apps.services.urls")),
    path("<slug:slug>/", include("apps.monitoring.urls")),
    path("<slug:slug>/", include("apps.telemetry.urls")),
    path("<slug:slug>/", include("apps.integrations.urls")),
    path("<slug:slug>/", include("apps.alerts.urls")),
    path("<slug:slug>/", include("apps.incidents.urls")),
    path("<slug:slug>/", include("apps.collaboration.org_urls")),
    path("<slug:slug>/", include("apps.analytics.urls")),
    path("<slug:slug>/", include("apps.slos.urls")),
    path("<slug:slug>/", include("apps.changes.urls")),
    path("<slug:slug>/", include("apps.policies.urls")),
    path("<slug:slug>/", include("apps.compliance.urls")),
    path("<slug:slug>/", include("apps.remediation.urls")),
    path("<slug:slug>/", include("apps.platform_admin.org_urls")),
]
