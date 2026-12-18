"""Machine-facing OpenTelemetry OTLP/HTTP receiver URLs under /api/v1/otlp/."""

from django.urls import re_path

from apps.integrations.views import (
    OtlpLogsIngestionView,
    OtlpMetricsIngestionView,
    OtlpTracesIngestionView,
)

urlpatterns = [
    re_path(
        r"^v1/logs/?$",
        OtlpLogsIngestionView.as_view(),
        name="otlp-v1-logs-ingest",
    ),
    re_path(
        r"^v1/metrics/?$",
        OtlpMetricsIngestionView.as_view(),
        name="otlp-v1-metrics-ingest",
    ),
    re_path(
        r"^v1/traces/?$",
        OtlpTracesIngestionView.as_view(),
        name="otlp-v1-traces-ingest",
    ),
]
