"""Machine-facing CI/CD change event ingestion webhook URLs under /api/v1/changes/."""

from django.urls import path

from apps.changes.views import ChangeWebhookIngestView

urlpatterns = [
    path(
        "webhooks/ingest/",
        ChangeWebhookIngestView.as_view(),
        name="change-webhook-ingest",
    ),
]
