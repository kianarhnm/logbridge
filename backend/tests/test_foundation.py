"""Phase 1 foundation tests for LogBridge Django + DRF backend."""

from __future__ import annotations

import importlib
import uuid
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, OperationalError, transaction
from django.urls import reverse
from rest_framework.test import APIClient

from config.settings.base import build_postgres_database_config, build_redis_cache_config

User = get_user_model()


def test_django_configuration_loads_cleanly() -> None:
    """Verify core Django, DRF, spectacular, and URL routing configuration."""
    assert settings.AUTH_USER_MODEL == "accounts.User"
    assert "rest_framework" in settings.INSTALLED_APPS
    assert "corsheaders" in settings.INSTALLED_APPS
    assert "drf_spectacular" in settings.INSTALLED_APPS
    assert settings.REST_FRAMEWORK["DEFAULT_SCHEMA_CLASS"] == "drf_spectacular.openapi.AutoSchema"
    assert reverse("admin:index").startswith("/internal-ops-admin/")


def test_static_files_and_whitenoise_middleware_configured() -> None:
    """Verify static URL/root and WhiteNoise middleware ordering for Vercel/Admin assets."""
    assert settings.STATIC_URL == "/static/"
    assert str(settings.STATIC_ROOT).endswith("staticfiles")
    security_idx = settings.MIDDLEWARE.index("django.middleware.security.SecurityMiddleware")
    whitenoise_idx = settings.MIDDLEWARE.index("whitenoise.middleware.WhiteNoiseMiddleware")
    session_idx = settings.MIDDLEWARE.index("django.contrib.sessions.middleware.SessionMiddleware")
    assert whitenoise_idx == security_idx + 1
    assert session_idx < settings.MIDDLEWARE.index("django.middleware.csrf.CsrfViewMiddleware")


def test_wsgi_and_asgi_export_application_and_app() -> None:
    """Verify WSGI and ASGI modules expose both application and app callables."""
    with patch("django.core.wsgi.get_wsgi_application", return_value="wsgi-sentinel"):
        import config.wsgi as wsgi_mod

        importlib.reload(wsgi_mod)
        assert wsgi_mod.application == "wsgi-sentinel"
        assert wsgi_mod.app is wsgi_mod.application

    with patch("django.core.asgi.get_asgi_application", return_value="asgi-sentinel"):
        import config.asgi as asgi_mod

        importlib.reload(asgi_mod)
        assert asgi_mod.application == "asgi-sentinel"
        assert asgi_mod.app is asgi_mod.application


def test_prod_postgres_config_defaults_to_ssl_require(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Postgres config applies default_sslmode='require' unless overridden."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com:5432/logbridge")
    monkeypatch.delenv("POSTGRES_SSLMODE", raising=False)
    cfg = build_postgres_database_config(default_sslmode="require")
    assert cfg["OPTIONS"]["sslmode"] == "require"

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com:5432/logbridge?sslmode=verify-full")
    cfg_url = build_postgres_database_config(default_sslmode="require")
    assert cfg_url["OPTIONS"]["sslmode"] == "verify-full"


def test_prod_settings_fail_fast_when_required_env_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify config.settings.prod refuses to boot when required secrets/hosts/origins are missing."""
    monkeypatch.setenv("DJANGO_SECRET_KEY", "test-production-secret-key-at-least-32-chars")
    monkeypatch.setenv("ALLOWED_HOSTS", "api.logbridge.example")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://app.logbridge.example")
    monkeypatch.delenv("CSRF_TRUSTED_ORIGINS", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com:5432/logbridge")

    with pytest.raises(ImproperlyConfigured, match="CSRF_TRUSTED_ORIGINS"):
        import config.settings.prod as prod_mod

        importlib.reload(prod_mod)


def test_prod_redis_cache_config_and_fail_closed_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify config.settings.prod uses shared RedisCache and fails closed on missing/invalid REDIS_URL."""
    cfg = build_redis_cache_config("rediss://cache.logbridge.example:6379/0")
    assert cfg["default"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
    assert cfg["default"]["LOCATION"] == "rediss://cache.logbridge.example:6379/0"

    with pytest.raises(ImproperlyConfigured, match="REDIS_URL"):
        build_redis_cache_config("http://cache.logbridge.example:6379/0")

    monkeypatch.setenv("DJANGO_SECRET_KEY", "test-production-secret-key-at-least-32-chars")
    monkeypatch.setenv("ALLOWED_HOSTS", "api.logbridge.example")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://app.logbridge.example")
    monkeypatch.setenv("CSRF_TRUSTED_ORIGINS", "https://app.logbridge.example")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.com:5432/logbridge")
    monkeypatch.delenv("REDIS_URL", raising=False)

    import config.settings.prod as prod_mod

    with pytest.raises(ImproperlyConfigured, match="REDIS_URL"):
        importlib.reload(prod_mod)

    monkeypatch.setenv("REDIS_URL", "redis://cache.logbridge.example:6379/0")
    importlib.reload(prod_mod)
    assert prod_mod.CACHES["default"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
    assert prod_mod.CACHES["default"]["LOCATION"] == "redis://cache.logbridge.example:6379/0"


@pytest.mark.django_db
def test_admin_route_never_mounted_at_slash_admin() -> None:
    """Ensure backend never claims /admin/ so React SPA owns /admin/* routes."""
    client = APIClient()
    response = client.get("/admin/")
    assert response.status_code == 404


@pytest.mark.django_db
def test_create_user_and_superuser_via_user_manager() -> None:
    """Verify UserManager creates regular users and technical superusers with UUID PKs."""
    user = User.objects.create_user(
        email="operator@hypershop.example",
        password="StrongPassword!123",
    )
    assert isinstance(user.id, uuid.UUID)
    assert user.email == "operator@hypershop.example"
    assert user.is_active is True
    assert user.is_staff is False
    assert user.is_superuser is False
    assert user.created_at is not None
    assert user.updated_at is not None
    assert user.account_status == User.AccountStatus.ACTIVE

    admin_user = User.objects.create_superuser(
        email="ops.admin@logbridge.example",
        password="SuperStrongPassword!456",
    )
    assert admin_user.is_staff is True
    assert admin_user.is_superuser is True
    assert admin_user.is_active is True


@pytest.mark.django_db
def test_email_normalization_and_uniqueness() -> None:
    """Verify email addresses are trimmed/lowercased and enforced unique."""
    user = User.objects.create_user(
        email="  Alice.Ops@Example.COM ",
        password="StrongPassword!123",
    )
    assert user.email == "alice.ops@example.com"

    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user(
            email="alice.ops@example.com",
            password="AnotherStrongPassword!123",
        )


@pytest.mark.django_db
def test_passwords_are_hashed_properly() -> None:
    """Verify passwords are never stored in plaintext and check_password validates."""
    raw_password = "VerySecurePassword!789"
    user = User.objects.create_user(
        email="security@hypershop.example",
        password=raw_password,
    )
    assert user.password != raw_password
    assert "$" in user.password
    assert user.check_password(raw_password) is True
    assert user.check_password("wrong-password") is False


def test_user_has_no_global_organization_or_expert_role() -> None:
    """Ensure User model does not carry global org or expert role fields."""
    field_names = {field.name for field in User._meta.get_fields()}
    forbidden_fields = {
        "role",
        "global_role",
        "org_role",
        "organization_role",
        "expert_role",
        "organization",
        "expert_profile",
    }
    assert forbidden_fields.isdisjoint(field_names)


@pytest.mark.django_db
def test_health_endpoint_returns_200_when_database_available() -> None:
    """Verify GET /api/health/ returns 200 and connected payload."""
    client = APIClient()
    response = client.get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


@pytest.mark.django_db
def test_health_endpoint_checks_database_connectivity_and_hides_internals() -> None:
    """Verify GET /api/health/ returns 503 on DB error without leaking secrets."""
    client = APIClient()
    with patch("apps.core.views.connections") as mock_connections:
        mock_connections.__getitem__.side_effect = OperationalError(
            "postgresql://secret_user:secret_pass@internal-db:5432/prod"
        )
        response = client.get("/api/health/")

    assert response.status_code == 503
    payload = response.json()
    assert payload == {"status": "error", "database": "unavailable"}
    assert "secret_pass" not in response.content.decode("utf-8")


@pytest.mark.django_db
def test_openapi_schema_endpoint_responds_successfully() -> None:
    """Verify GET /api/schema/ returns valid OpenAPI schema including health path."""
    client = APIClient()
    response = client.get("/api/schema/")
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "/api/health/" in body
