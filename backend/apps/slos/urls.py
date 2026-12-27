"""Organization-scoped SLO routes under /api/v1/organizations/<slug>/slos/."""

from django.urls import path

from apps.slos.views import (
    ReliabilityPolicyDetailView,
    ReliabilityPolicyEvaluateView,
    ReliabilityPolicyListCreateView,
    ReliabilityPolicyReviewDecisionView,
    ReliabilityPolicyReviewListView,
    ServiceReliabilityDetailView,
    SLOArchiveView,
    SLOBulkEvaluateView,
    SLODetailView,
    SLOEvaluateView,
    SLOExportView,
    SLOGovernanceDashboardView,
    SLOIntelligenceOverviewView,
    SLOListCreateView,
    SLOPauseView,
    SLOResumeView,
    SLORevisionsView,
    SLOTelemetryCapabilitiesView,
)

urlpatterns = [
    path("slos/", SLOListCreateView.as_view(), name="slo-list-create"),
    path(
        "slos/intelligence/",
        SLOIntelligenceOverviewView.as_view(),
        name="slo-intelligence",
    ),
    path(
        "slos/governance/dashboard/",
        SLOGovernanceDashboardView.as_view(),
        name="slo-governance-dashboard",
    ),
    path(
        "slos/services/<uuid:service_id>/reliability/",
        ServiceReliabilityDetailView.as_view(),
        name="slo-service-reliability",
    ),
    path(
        "slos/evaluate-all/",
        SLOBulkEvaluateView.as_view(),
        name="slo-evaluate-all",
    ),
    path(
        "slos/telemetry-capabilities/",
        SLOTelemetryCapabilitiesView.as_view(),
        name="slo-telemetry-capabilities",
    ),
    path("slos/<uuid:slo_id>/", SLODetailView.as_view(), name="slo-detail"),
    path("slos/<uuid:slo_id>/archive/", SLOArchiveView.as_view(), name="slo-archive"),
    path("slos/<uuid:slo_id>/pause/", SLOPauseView.as_view(), name="slo-pause"),
    path("slos/<uuid:slo_id>/resume/", SLOResumeView.as_view(), name="slo-resume"),
    path("slos/<uuid:slo_id>/revisions/", SLORevisionsView.as_view(), name="slo-revisions"),
    path("slos/<uuid:slo_id>/evaluate/", SLOEvaluateView.as_view(), name="slo-evaluate"),
    path("slos/<uuid:slo_id>/export/", SLOExportView.as_view(), name="slo-export"),
    path(
        "reliability-policies/",
        ReliabilityPolicyListCreateView.as_view(),
        name="reliability-policy-list-create",
    ),
    path(
        "reliability-policies/evaluate/",
        ReliabilityPolicyEvaluateView.as_view(),
        name="reliability-policy-evaluate",
    ),
    path(
        "reliability-policies/review-items/",
        ReliabilityPolicyReviewListView.as_view(),
        name="reliability-policy-review-list",
    ),
    path(
        "reliability-policies/review-items/<uuid:item_id>/decide/",
        ReliabilityPolicyReviewDecisionView.as_view(),
        name="reliability-policy-review-decide",
    ),
    path(
        "reliability-policies/<uuid:policy_id>/",
        ReliabilityPolicyDetailView.as_view(),
        name="reliability-policy-detail",
    ),
]
