"""Organization-scoped SLO routes under /api/v1/organizations/<slug>/slos/."""

from django.urls import path

from apps.slos.views import (
    SLOArchiveView,
    SLODetailView,
    SLOEvaluateView,
    SLOExportView,
    SLOListCreateView,
    SLOTelemetryCapabilitiesView,
)

urlpatterns = [
    path("slos/", SLOListCreateView.as_view(), name="slo-list-create"),
    path(
        "slos/telemetry-capabilities/",
        SLOTelemetryCapabilitiesView.as_view(),
        name="slo-telemetry-capabilities",
    ),
    path("slos/<uuid:slo_id>/", SLODetailView.as_view(), name="slo-detail"),
    path("slos/<uuid:slo_id>/archive/", SLOArchiveView.as_view(), name="slo-archive"),
    path("slos/<uuid:slo_id>/evaluate/", SLOEvaluateView.as_view(), name="slo-evaluate"),
    path("slos/<uuid:slo_id>/export/", SLOExportView.as_view(), name="slo-export"),
]
