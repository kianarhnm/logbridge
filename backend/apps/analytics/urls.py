"""Organization-scoped analytics URL patterns mounted under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.analytics.views import (
    OrganizationAnalyticsExportView,
    OrganizationAnalyticsOverviewView,
)

urlpatterns = [
    path(
        "analytics/overview/",
        OrganizationAnalyticsOverviewView.as_view(),
        name="org-analytics-overview",
    ),
    path(
        "analytics/export/",
        OrganizationAnalyticsExportView.as_view(),
        name="org-analytics-export",
    ),
]
