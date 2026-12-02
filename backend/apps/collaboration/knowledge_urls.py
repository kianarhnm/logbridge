"""Public sanitized Knowledge Base URL routing under /api/v1/knowledge/."""

from __future__ import annotations

from django.urls import path

from apps.collaboration.views import (
    PublicKnowledgeArticleDetailView,
    PublicKnowledgeArticleListView,
)

urlpatterns = [
    path("public/", PublicKnowledgeArticleListView.as_view(), name="public-kb-list"),
    path(
        "public/<uuid:article_id>/",
        PublicKnowledgeArticleDetailView.as_view(),
        name="public-kb-detail",
    ),
]
