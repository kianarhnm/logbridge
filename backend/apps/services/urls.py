"""Organization-scoped URL patterns for Service Registry (/api/v1/organizations/<slug>/)."""

from django.urls import path

from apps.services.views import (
    EnvironmentArchiveView,
    EnvironmentDetailView,
    EnvironmentListCreateView,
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
]
