"""Organization-scoped telemetry credential URLs under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.telemetry.views import (
    IngestionCredentialListCreateView,
    IngestionCredentialRevokeView,
    IngestionCredentialRotateView,
    LogEventListView,
    MetricPointListView,
    MetricSeriesListView,
)

urlpatterns = [
    path(
        "ingestion-credentials/",
        IngestionCredentialListCreateView.as_view(),
        name="org-ingestion-credential-list-create",
    ),
    path(
        "ingestion-credentials/<uuid:credential_id>/revoke/",
        IngestionCredentialRevokeView.as_view(),
        name="org-ingestion-credential-revoke",
    ),
    path(
        "ingestion-credentials/<uuid:credential_id>/rotate/",
        IngestionCredentialRotateView.as_view(),
        name="org-ingestion-credential-rotate",
    ),
    path(
        "telemetry/logs/",
        LogEventListView.as_view(),
        name="org-telemetry-log-list",
    ),
    path(
        "telemetry/metrics/series/",
        MetricSeriesListView.as_view(),
        name="org-telemetry-metric-series-list",
    ),
    path(
        "telemetry/metrics/series/<uuid:series_id>/points/",
        MetricPointListView.as_view(),
        name="org-telemetry-metric-point-list",
    ),
]
