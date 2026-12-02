"""Organization-scoped collaboration & knowledge URL routing under /api/v1/organizations/<slug>/."""

from __future__ import annotations

from django.urls import path

from apps.collaboration.views import (
    OrganizationCollaborationCancelView,
    OrganizationCollaborationCompleteView,
    OrganizationCollaborationDetailView,
    OrganizationCollaborationInviteView,
    OrganizationCollaborationListCreateView,
    OrganizationCollaborationMessagesView,
    OrganizationCollaborationReviewResolutionView,
    OrganizationCollaborationRevokeAccessView,
    OrganizationEvidencePreviewView,
    OrganizationEvidenceShareView,
    OrganizationExpertDiscoveryView,
    OrganizationKnowledgeArticleApproveView,
    OrganizationKnowledgeArticleDetailView,
    OrganizationKnowledgeArticleListCreateView,
    OrganizationKnowledgeArticlePublishView,
)

urlpatterns = [
    path("experts/", OrganizationExpertDiscoveryView.as_view(), name="org-expert-discovery"),
    path(
        "collaborations/",
        OrganizationCollaborationListCreateView.as_view(),
        name="org-collab-list-create",
    ),
    path(
        "collaborations/<uuid:collab_id>/",
        OrganizationCollaborationDetailView.as_view(),
        name="org-collab-detail",
    ),
    path(
        "collaborations/<uuid:collab_id>/invite/",
        OrganizationCollaborationInviteView.as_view(),
        name="org-collab-invite",
    ),
    path(
        "collaborations/<uuid:collab_id>/evidence-preview/",
        OrganizationEvidencePreviewView.as_view(),
        name="org-collab-evidence-preview",
    ),
    path(
        "collaborations/<uuid:collab_id>/evidence-shares/",
        OrganizationEvidenceShareView.as_view(),
        name="org-collab-evidence-shares",
    ),
    path(
        "collaborations/<uuid:collab_id>/messages/",
        OrganizationCollaborationMessagesView.as_view(),
        name="org-collab-messages",
    ),
    path(
        "collaborations/<uuid:collab_id>/review-resolution/",
        OrganizationCollaborationReviewResolutionView.as_view(),
        name="org-collab-review-resolution",
    ),
    path(
        "collaborations/<uuid:collab_id>/revoke-access/",
        OrganizationCollaborationRevokeAccessView.as_view(),
        name="org-collab-revoke-access",
    ),
    path(
        "collaborations/<uuid:collab_id>/cancel/",
        OrganizationCollaborationCancelView.as_view(),
        name="org-collab-cancel",
    ),
    path(
        "collaborations/<uuid:collab_id>/complete/",
        OrganizationCollaborationCompleteView.as_view(),
        name="org-collab-complete",
    ),
    path(
        "knowledge-articles/",
        OrganizationKnowledgeArticleListCreateView.as_view(),
        name="org-kb-list-create",
    ),
    path(
        "knowledge-articles/<uuid:article_id>/",
        OrganizationKnowledgeArticleDetailView.as_view(),
        name="org-kb-detail",
    ),
    path(
        "knowledge-articles/<uuid:article_id>/approve/",
        OrganizationKnowledgeArticleApproveView.as_view(),
        name="org-kb-approve",
    ),
    path(
        "knowledge-articles/<uuid:article_id>/publish/",
        OrganizationKnowledgeArticlePublishView.as_view(),
        name="org-kb-publish",
    ),
]
