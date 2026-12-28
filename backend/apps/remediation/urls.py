"""Organization-scoped URL patterns for Remediation Governance (/api/v1/organizations/<slug>/)."""

from django.urls import path

from apps.remediation.api import (
    RemediationActionDetailView,
    RemediationActionListView,
    RemediationExecutionApproveView,
    RemediationExecutionDetailView,
    RemediationExecutionDryRunView,
    RemediationExecutionListCreateView,
)

urlpatterns = [
    path("remediation/actions/", RemediationActionListView.as_view(), name="remediation-action-list"),
    path(
        "remediation/actions/<uuid:action_id>/",
        RemediationActionDetailView.as_view(),
        name="remediation-action-detail",
    ),
    path(
        "remediation/executions/",
        RemediationExecutionListCreateView.as_view(),
        name="remediation-execution-list-create",
    ),
    path(
        "remediation/executions/<uuid:execution_id>/",
        RemediationExecutionDetailView.as_view(),
        name="remediation-execution-detail",
    ),
    path(
        "remediation/executions/<uuid:execution_id>/approve/",
        RemediationExecutionApproveView.as_view(),
        name="remediation-execution-approve",
    ),
    path(
        "remediation/executions/<uuid:execution_id>/dry-run/",
        RemediationExecutionDryRunView.as_view(),
        name="remediation-execution-dry-run",
    ),
]
