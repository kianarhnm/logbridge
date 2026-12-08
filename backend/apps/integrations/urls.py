"""Organization-scoped integration URLs under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.integrations.views import (
    IntegrationCheckView,
    IntegrationCredentialListCreateView,
    IntegrationCredentialRevokeView,
    IntegrationCredentialRotateView,
    OpenTelemetryIntegrationCreateView,
    ServiceIntegrationDetailView,
    ServiceIntegrationListView,
    ServiceIntegrationRestoreView,
)

urlpatterns = [
    path(
        "integrations/",
        ServiceIntegrationListView.as_view(),
        name="org-integration-list",
    ),
    path(
        "integrations/opentelemetry/",
        OpenTelemetryIntegrationCreateView.as_view(),
        name="org-integration-otel-create",
    ),
    path(
        "integrations/<uuid:integration_id>/",
        ServiceIntegrationDetailView.as_view(),
        name="org-integration-detail",
    ),
    path(
        "integrations/<uuid:integration_id>/restore/",
        ServiceIntegrationRestoreView.as_view(),
        name="org-integration-restore",
    ),
    path(
        "integrations/<uuid:integration_id>/credentials/",
        IntegrationCredentialListCreateView.as_view(),
        name="org-integration-credential-list-create",
    ),
    path(
        "integrations/<uuid:integration_id>/credentials/<uuid:credential_id>/rotate/",
        IntegrationCredentialRotateView.as_view(),
        name="org-integration-credential-rotate",
    ),
    path(
        "integrations/<uuid:integration_id>/credentials/<uuid:credential_id>/revoke/",
        IntegrationCredentialRevokeView.as_view(),
        name="org-integration-credential-revoke",
    ),
    path(
        "integrations/<uuid:integration_id>/check/",
        IntegrationCheckView.as_view(),
        name="org-integration-check",
    ),
]
