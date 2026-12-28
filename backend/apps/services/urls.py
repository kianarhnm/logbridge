"""Organization-scoped URL patterns for Service Registry (/api/v1/organizations/<slug>/)."""

from django.urls import path

from apps.services.asset_api import (
    AssetDetailView,
    AssetLifecycleView,
    AssetListCreateView,
    AssetRelationshipListCreateView,
    IncidentAssetLinkDeleteView,
    IncidentAssetLinkListCreateView,
)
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
    # --- Assets / Configuration Items ---
    path("assets/", AssetListCreateView.as_view(), name="asset-list-create"),
    path("assets/<uuid:asset_id>/", AssetDetailView.as_view(), name="asset-detail"),
    path("assets/<uuid:asset_id>/lifecycle/", AssetLifecycleView.as_view(), name="asset-lifecycle"),
    path(
        "assets/<uuid:asset_id>/relationships/",
        AssetRelationshipListCreateView.as_view(),
        name="asset-relationship-list-create",
    ),
    path(
        "incidents/<uuid:incident_id>/assets/",
        IncidentAssetLinkListCreateView.as_view(),
        name="incident-asset-list-create",
    ),
    path(
        "incidents/<uuid:incident_id>/assets/<uuid:asset_id>/",
        IncidentAssetLinkDeleteView.as_view(),
        name="incident-asset-delete",
    ),
]


