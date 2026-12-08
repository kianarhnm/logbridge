"""Organization-side support consent routing under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.platform_admin.views import (
    OrgSupportSessionApproveView,
    OrgSupportSessionDenyView,
    OrgSupportSessionListView,
    OrgSupportSessionRevokeView,
)

urlpatterns = [
    path(
        "support-sessions/",
        OrgSupportSessionListView.as_view(),
        name="org-support-session-list",
    ),
    path(
        "support-sessions/<uuid:session_id>/approve/",
        OrgSupportSessionApproveView.as_view(),
        name="org-support-session-approve",
    ),
    path(
        "support-sessions/<uuid:session_id>/deny/",
        OrgSupportSessionDenyView.as_view(),
        name="org-support-session-deny",
    ),
    path(
        "support-sessions/<uuid:session_id>/revoke/",
        OrgSupportSessionRevokeView.as_view(),
        name="org-support-session-revoke",
    ),
]
