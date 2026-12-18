"""Organization-scoped URL routes for Change Impact Analysis."""

from django.urls import path

from apps.changes.views import (
    ChangeEventDetailView,
    ChangeEventListCreateView,
    ChangeImpactAnalysisDetailView,
    ChangeImpactAnalysisListView,
    ChangeImpactAnalyzeView,
    ChangeIncidentLinkDeleteView,
    ChangeIncidentLinkListCreateView,
    ChangeIngestionCredentialListCreateView,
    ChangeIngestionCredentialRevokeView,
    ChangeIngestionCredentialRotateView,
    IncidentRelatedChangesListView,
)

urlpatterns = [
    path("changes/", ChangeEventListCreateView.as_view(), name="change-list-create"),
    path(
        "changes/ingestion-credentials/",
        ChangeIngestionCredentialListCreateView.as_view(),
        name="change-ingestion-credential-list-create",
    ),
    path(
        "changes/ingestion-credentials/<uuid:credential_id>/rotate/",
        ChangeIngestionCredentialRotateView.as_view(),
        name="change-ingestion-credential-rotate",
    ),
    path(
        "changes/ingestion-credentials/<uuid:credential_id>/revoke/",
        ChangeIngestionCredentialRevokeView.as_view(),
        name="change-ingestion-credential-revoke",
    ),
    path("changes/<uuid:change_id>/", ChangeEventDetailView.as_view(), name="change-detail"),
    path(
        "changes/<uuid:change_id>/analyze/",
        ChangeImpactAnalyzeView.as_view(),
        name="change-analyze",
    ),
    path(
        "changes/<uuid:change_id>/analyses/",
        ChangeImpactAnalysisListView.as_view(),
        name="change-analysis-list",
    ),
    path(
        "changes/<uuid:change_id>/analyses/<uuid:analysis_id>/",
        ChangeImpactAnalysisDetailView.as_view(),
        name="change-analysis-detail",
    ),
    path(
        "changes/<uuid:change_id>/incidents/",
        ChangeIncidentLinkListCreateView.as_view(),
        name="change-incident-list-create",
    ),
    path(
        "changes/<uuid:change_id>/incidents/<uuid:incident_id>/",
        ChangeIncidentLinkDeleteView.as_view(),
        name="change-incident-delete",
    ),
    path(
        "incidents/<uuid:incident_id>/changes/",
        IncidentRelatedChangesListView.as_view(),
        name="incident-related-changes-list",
    ),
]
