"""Organization-scoped URL routing for monitoring modules under /api/v1/organizations/{slug}/."""

from django.urls import path

from apps.monitoring.views import (
    OrganizationModuleActivateView,
    OrganizationModuleDeactivateView,
    OrganizationMonitoringModuleListView,
    ServiceMonitoringCapabilitiesView,
    ServiceMonitoringModuleDeactivateView,
    ServiceMonitoringModuleListCreateView,
)

urlpatterns = [
    path(
        "monitoring-modules/",
        OrganizationMonitoringModuleListView.as_view(),
        name="org-monitoring-module-list",
    ),
    path(
        "monitoring-modules/<str:module_code>/activate/",
        OrganizationModuleActivateView.as_view(),
        name="org-monitoring-module-activate",
    ),
    path(
        "monitoring-modules/<str:module_code>/deactivate/",
        OrganizationModuleDeactivateView.as_view(),
        name="org-monitoring-module-deactivate",
    ),
    path(
        "services/<uuid:service_id>/monitoring-modules/",
        ServiceMonitoringModuleListCreateView.as_view(),
        name="service-monitoring-module-list-create",
    ),
    path(
        "services/<uuid:service_id>/monitoring-modules/<str:module_code>/",
        ServiceMonitoringModuleDeactivateView.as_view(),
        name="service-monitoring-module-delete",
    ),
    path(
        "services/<uuid:service_id>/monitoring-modules/<str:module_code>/deactivate/",
        ServiceMonitoringModuleDeactivateView.as_view(),
        name="service-monitoring-module-deactivate",
    ),
    path(
        "services/<uuid:service_id>/monitoring-capabilities/",
        ServiceMonitoringCapabilitiesView.as_view(),
        name="service-monitoring-capabilities",
    ),
]
