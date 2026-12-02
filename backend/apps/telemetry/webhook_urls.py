"""Machine-facing telemetry ingestion webhook URLs under /api/v1/telemetry/."""

from django.urls import path

from apps.telemetry.views import GenericTelemetryWebhookView

urlpatterns = [
    path(
        "webhooks/generic/",
        GenericTelemetryWebhookView.as_view(),
        name="telemetry-generic-webhook",
    ),
]
