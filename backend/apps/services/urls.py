"""Organization-scoped URL patterns for Service Registry (/api/v1/organizations/<slug>/)."""

from django.urls import path

from apps.services.views import (
    DependencyImpactAnalysisView,
    DependencyTopologyView,
    EnvironmentArchiveView,
    EnvironmentDetailView,
    EnvironmentListCreateView,
    ObservedDependencyView,
    OrgDependencyArchiveView,
    OrgDependencyDetailView,
    OrgDependencyHistoryView,
    OrgDependencyListCreateView,
    ServiceArchiveView,
    ServiceDependencyDeleteView,
    ServiceDependencyListCreateView,
    ServiceDetailView,
    ServiceListCreateView,
)

urlpatterns = [
    path("services/", ServiceListCreateView.as_view(), name="service-list-create"),
    path("services/<uuid:service_id>/", ServiceDetailView.as_view(), name="service-detail"),
    path("services/<uuid:service_id>/archive/", ServiceArchiveView.as_view(), name="service-archive"),
    path(
        "services/<uuid:service_id>/environments/",
        EnvironmentListCreateView.as_view(),
        name="service-environment-list-create",
    ),
    path(
        "services/<uuid:service_id>/environments/<uuid:environment_id>/",
        EnvironmentDetailView.as_view(),
        name="service-environment-detail",
    ),
    path(
        "services/<uuid:service_id>/environments/<uuid:environment_id>/archive/",
        EnvironmentArchiveView.as_view(),
        name="service-environment-archive",
    ),
    path(
        "services/<uuid:service_id>/dependencies/",
        ServiceDependencyListCreateView.as_view(),
        name="service-dependency-list-create",
    ),
    path(
        "services/<uuid:service_id>/dependencies/<uuid:dependency_id>/",
        ServiceDependencyDeleteView.as_view(),
        name="service-dependency-delete",
    ),
    path(
        "dependencies/",
        OrgDependencyListCreateView.as_view(),
        name="org-dependency-list-create",
    ),
    path(
        "dependencies/topology/",
        DependencyTopologyView.as_view(),
        name="dependency-topology",
    ),
    path(
        "dependencies/observed/",
        ObservedDependencyView.as_view(),
        name="dependency-observed",
    ),
    path(
        "dependencies/impact-analysis/",
        DependencyImpactAnalysisView.as_view(),
        name="dependency-impact-analysis",
    ),
    path(
        "dependencies/<uuid:dependency_id>/",
        OrgDependencyDetailView.as_view(),
        name="org-dependency-detail",
    ),
    path(
        "dependencies/<uuid:dependency_id>/archive/",
        OrgDependencyArchiveView.as_view(),
        name="org-dependency-archive",
    ),
    path(
        "dependencies/<uuid:dependency_id>/history/",
        OrgDependencyHistoryView.as_view(),
        name="org-dependency-history",
    ),
]

