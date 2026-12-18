"""Root URL configuration for LogBridge backend.

Note: Django Admin is mounted at /internal-ops-admin/ (never /admin/)
because the React SPA owns /admin/* for Platform Admin UI routes.
"""

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from apps.core.views import HealthCheckView

urlpatterns = [
    path("internal-ops-admin/", admin.site.urls),
    path("api/health/", HealthCheckView.as_view(), name="api-health"),
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="api-schema"), name="api-redoc"),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/organizations/", include("apps.organizations.urls")),
    path("api/v1/telemetry/", include("apps.telemetry.webhook_urls")),
    path("api/v1/changes/", include("apps.changes.webhook_urls")),
    path("api/v1/otlp/", include("apps.integrations.otlp_urls")),
    path("api/v1/expert/", include("apps.collaboration.expert_urls")),
    path("api/v1/knowledge/", include("apps.collaboration.knowledge_urls")),
    path("api/v1/platform/", include("apps.platform_admin.urls")),
]
