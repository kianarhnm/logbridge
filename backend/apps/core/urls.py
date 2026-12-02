"""API v1 URL routing for core foundation."""

from django.urls import path

from apps.core.views import ApiV1RootView

urlpatterns = [
    path("", ApiV1RootView.as_view(), name="api-v1-root"),
]
