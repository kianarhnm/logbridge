"""URL routing for the L8 Operational Policy Engine under /api/v1/organizations/<slug>/."""

from django.urls import path

from apps.policies.views import (
    PolicyArchiveView,
    PolicyBatchEvaluateView,
    PolicyCatalogView,
    PolicyDetailView,
    PolicyDisableView,
    PolicyEnableView,
    PolicyEvaluateSingleView,
    PolicyEvaluationHistoryView,
    PolicyExecutionDecideView,
    PolicyExecutionHistoryView,
    PolicyExecutionRetryView,
    PolicyListCreateView,
    PolicyOverviewView,
    PolicyRevisionListView,
)

urlpatterns = [
    path("policies/catalog/", PolicyCatalogView.as_view(), name="policy-catalog"),
    path("policies/overview/", PolicyOverviewView.as_view(), name="policy-overview"),
    path("policies/evaluate/", PolicyBatchEvaluateView.as_view(), name="policy-batch-evaluate"),
    path("policies/evaluations/", PolicyEvaluationHistoryView.as_view(), name="policy-evaluation-list"),
    path("policies/executions/", PolicyExecutionHistoryView.as_view(), name="policy-execution-list"),
    path(
        "policies/executions/<uuid:execution_id>/decide/",
        PolicyExecutionDecideView.as_view(),
        name="policy-execution-decide",
    ),
    path(
        "policies/executions/<uuid:execution_id>/retry/",
        PolicyExecutionRetryView.as_view(),
        name="policy-execution-retry",
    ),
    path("policies/", PolicyListCreateView.as_view(), name="policy-list-create"),
    path("policies/<uuid:policy_id>/", PolicyDetailView.as_view(), name="policy-detail"),
    path("policies/<uuid:policy_id>/enable/", PolicyEnableView.as_view(), name="policy-enable"),
    path("policies/<uuid:policy_id>/disable/", PolicyDisableView.as_view(), name="policy-disable"),
    path("policies/<uuid:policy_id>/archive/", PolicyArchiveView.as_view(), name="policy-archive"),
    path("policies/<uuid:policy_id>/revisions/", PolicyRevisionListView.as_view(), name="policy-revisions"),
    path("policies/<uuid:policy_id>/evaluate/", PolicyEvaluateSingleView.as_view(), name="policy-evaluate-single"),
]
