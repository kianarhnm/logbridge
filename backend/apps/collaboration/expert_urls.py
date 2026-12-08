"""External Expert Workspace URL routing under /api/v1/expert/."""

from __future__ import annotations

from django.urls import path

from apps.collaboration.views import (
    ExpertCollaborationAcceptView,
    ExpertCollaborationDetailView,
    ExpertCollaborationEvidenceView,
    ExpertCollaborationListView,
    ExpertCollaborationMessagesView,
    ExpertCollaborationRejectView,
    ExpertCollaborationSubmitResolutionView,
    ExpertInvitationListView,
    ExpertMarketplaceOpportunityDetailView,
    ExpertMarketplaceOpportunityListView,
    ExpertOpportunityProposalSubmitView,
    ExpertOwnProposalListView,
    ExpertOwnProposalWithdrawView,
    ExpertProfileView,
    SkillCatalogListView,
)

urlpatterns = [
    path("skills/", SkillCatalogListView.as_view(), name="expert-skill-list"),
    path("profile/", ExpertProfileView.as_view(), name="expert-profile"),
    path("invitations/", ExpertInvitationListView.as_view(), name="expert-invitation-list"),
    path(
        "opportunities/",
        ExpertMarketplaceOpportunityListView.as_view(),
        name="expert-opportunity-list",
    ),
    path(
        "opportunities/<uuid:collab_id>/",
        ExpertMarketplaceOpportunityDetailView.as_view(),
        name="expert-opportunity-detail",
    ),
    path(
        "opportunities/<uuid:collab_id>/proposals/",
        ExpertOpportunityProposalSubmitView.as_view(),
        name="expert-opportunity-proposal-submit",
    ),
    path("proposals/", ExpertOwnProposalListView.as_view(), name="expert-proposal-list"),
    path(
        "proposals/<uuid:proposal_id>/withdraw/",
        ExpertOwnProposalWithdrawView.as_view(),
        name="expert-proposal-withdraw",
    ),
    path("collaborations/", ExpertCollaborationListView.as_view(), name="expert-collab-list"),
    path(
        "collaborations/<uuid:collab_id>/",
        ExpertCollaborationDetailView.as_view(),
        name="expert-collab-detail",
    ),
    path(
        "collaborations/<uuid:collab_id>/accept/",
        ExpertCollaborationAcceptView.as_view(),
        name="expert-collab-accept",
    ),
    path(
        "collaborations/<uuid:collab_id>/reject/",
        ExpertCollaborationRejectView.as_view(),
        name="expert-collab-reject",
    ),
    path(
        "collaborations/<uuid:collab_id>/evidence/",
        ExpertCollaborationEvidenceView.as_view(),
        name="expert-collab-evidence",
    ),
    path(
        "collaborations/<uuid:collab_id>/messages/",
        ExpertCollaborationMessagesView.as_view(),
        name="expert-collab-messages",
    ),
    path(
        "collaborations/<uuid:collab_id>/submit-resolution/",
        ExpertCollaborationSubmitResolutionView.as_view(),
        name="expert-collab-submit-resolution",
    ),
]
