"""Organization-scoped URL patterns for Compliance Governance (/api/v1/organizations/<slug>/)."""

from django.urls import path

from apps.compliance.api import (
    ComplianceControlListView,
    ComplianceFrameworkListView,
    ComplianceRegistryCatalogView,
    PersonalDataBreachDetailView,
    PersonalDataBreachListCreateView,
    RegulatorySourceListCreateView,
    RegulatorySourceVerifyView,
    RiskAssessmentDetailView,
    RiskAssessmentListCreateView,
    RiskTreatmentPlanListCreateView,
    SoADetailView,
    SoAEvidenceLinkListCreateView,
    SoAListCreateView,
    SoAReviewListCreateView,
)

urlpatterns = [
    path("compliance/frameworks/", ComplianceFrameworkListView.as_view(), name="compliance-framework-list"),
    path("compliance/registry-catalog/", ComplianceRegistryCatalogView.as_view(), name="compliance-registry-catalog"),
    path("compliance/controls/", ComplianceControlListView.as_view(), name="compliance-control-list"),
    path("compliance/sources/", RegulatorySourceListCreateView.as_view(), name="compliance-source-list-create"),
    path(
        "compliance/sources/<uuid:source_id>/verify/",
        RegulatorySourceVerifyView.as_view(),
        name="compliance-source-verify",
    ),
    path("compliance/soa/", SoAListCreateView.as_view(), name="compliance-soa-list-create"),
    path("compliance/soa/<uuid:soa_id>/", SoADetailView.as_view(), name="compliance-soa-detail"),
    path(
        "compliance/soa/<uuid:soa_id>/evidence/",
        SoAEvidenceLinkListCreateView.as_view(),
        name="compliance-soa-evidence-list-create",
    ),
    path(
        "compliance/soa/<uuid:soa_id>/reviews/",
        SoAReviewListCreateView.as_view(),
        name="compliance-soa-review-list-create",
    ),
    path("compliance/risks/", RiskAssessmentListCreateView.as_view(), name="compliance-risk-list-create"),
    path("compliance/risks/<uuid:risk_id>/", RiskAssessmentDetailView.as_view(), name="compliance-risk-detail"),
    path("compliance/rtps/", RiskTreatmentPlanListCreateView.as_view(), name="compliance-rtp-list-create"),
    path(
        "compliance/breach-records/",
        PersonalDataBreachListCreateView.as_view(),
        name="compliance-breach-list-create",
    ),
    path(
        "compliance/breach-records/<uuid:breach_id>/",
        PersonalDataBreachDetailView.as_view(),
        name="compliance-breach-detail",
    ),
]
