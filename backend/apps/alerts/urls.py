"""Organization-scoped Alert Rule and Alert URL routing under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.alerts.views import (
    AlertAcknowledgeView,
    AlertDetailView,
    AlertListView,
    AlertReopenView,
    AlertResolveView,
    AlertRuleArchiveView,
    AlertRuleDetailView,
    AlertRuleDisableView,
    AlertRuleEnableView,
    AlertRuleListCreateView,
)

urlpatterns = [
    path(
        "alert-rules/",
        AlertRuleListCreateView.as_view(),
        name="org-alert-rule-list-create",
    ),
    path(
        "alert-rules/<uuid:rule_id>/",
        AlertRuleDetailView.as_view(),
        name="org-alert-rule-detail",
    ),
    path(
        "alert-rules/<uuid:rule_id>/enable/",
        AlertRuleEnableView.as_view(),
        name="org-alert-rule-enable",
    ),
    path(
        "alert-rules/<uuid:rule_id>/disable/",
        AlertRuleDisableView.as_view(),
        name="org-alert-rule-disable",
    ),
    path(
        "alert-rules/<uuid:rule_id>/archive/",
        AlertRuleArchiveView.as_view(),
        name="org-alert-rule-archive",
    ),
    path(
        "alerts/",
        AlertListView.as_view(),
        name="org-alert-list",
    ),
    path(
        "alerts/<uuid:alert_id>/",
        AlertDetailView.as_view(),
        name="org-alert-detail",
    ),
    path(
        "alerts/<uuid:alert_id>/acknowledge/",
        AlertAcknowledgeView.as_view(),
        name="org-alert-acknowledge",
    ),
    path(
        "alerts/<uuid:alert_id>/resolve/",
        AlertResolveView.as_view(),
        name="org-alert-resolve",
    ),
    path(
        "alerts/<uuid:alert_id>/reopen/",
        AlertReopenView.as_view(),
        name="org-alert-reopen",
    ),
]
