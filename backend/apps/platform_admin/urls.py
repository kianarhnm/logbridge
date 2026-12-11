"""Platform administration routing under /api/v1/platform/."""

from django.urls import path

from apps.platform_admin.views import (
    PlatformAuditLogListView,
    PlatformExpertListView,
    PlatformExpertSuspendView,
    PlatformExpertVerifySkillsView,
    PlatformExpertVerifyView,
    PlatformMarketplaceOpsListView,
    PlatformObservabilityView,
    PlatformOrganizationListView,
    PlatformOrganizationReactivateView,
    PlatformOrganizationSuspendView,
    PlatformOverviewView,
    PlatformSupportSessionInspectView,
    PlatformSupportSessionListCreateView,
    PlatformSupportSessionRevokeView,
)

urlpatterns = [
    path("overview/", PlatformOverviewView.as_view(), name="platform-overview"),
    path("observability/", PlatformObservabilityView.as_view(), name="platform-observability"),
    path("organizations/", PlatformOrganizationListView.as_view(), name="platform-org-list"),
    path(
        "organizations/<uuid:org_id>/suspend/",
        PlatformOrganizationSuspendView.as_view(),
        name="platform-org-suspend",
    ),
    path(
        "organizations/<uuid:org_id>/reactivate/",
        PlatformOrganizationReactivateView.as_view(),
        name="platform-org-reactivate",
    ),
    path("experts/", PlatformExpertListView.as_view(), name="platform-expert-list"),
    path(
        "experts/<uuid:expert_id>/verify/",
        PlatformExpertVerifyView.as_view(),
        name="platform-expert-verify",
    ),
    path(
        "experts/<uuid:expert_id>/verify-skills/",
        PlatformExpertVerifySkillsView.as_view(),
        name="platform-expert-verify-skills",
    ),
    path(
        "experts/<uuid:expert_id>/suspend/",
        PlatformExpertSuspendView.as_view(),
        name="platform-expert-suspend",
    ),
    path("audit-logs/", PlatformAuditLogListView.as_view(), name="platform-audit-log-list"),
    path(
        "support-sessions/",
        PlatformSupportSessionListCreateView.as_view(),
        name="platform-support-session-list-create",
    ),
    path(
        "support-sessions/<uuid:session_id>/revoke/",
        PlatformSupportSessionRevokeView.as_view(),
        name="platform-support-session-revoke",
    ),
    path(
        "support-sessions/<uuid:session_id>/inspect/",
        PlatformSupportSessionInspectView.as_view(),
        name="platform-support-session-inspect",
    ),
    path(
        "marketplace/",
        PlatformMarketplaceOpsListView.as_view(),
        name="platform-marketplace-list",
    ),
]
