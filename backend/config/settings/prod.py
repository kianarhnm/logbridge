"""Production settings for LogBridge backend (Vercel & managed PostgreSQL)."""

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import (
    build_postgres_database_config,
    build_redis_cache_config,
    get_bool_env,
    get_int_env,
    get_required_env,
    split_csv_env,
)

DEBUG = False

# Report ALL missing required variables in ONE clear message (so a truncated build log
# on Vercel still shows exactly what to configure). Still fails closed: no defaults.
_missing_env = [
    name
    for name in (
        "DJANGO_SECRET_KEY",
        "ALLOWED_HOSTS",
        "CORS_ALLOWED_ORIGINS",
        "CSRF_TRUSTED_ORIGINS",
        "REDIS_URL",
    )
    if not os.environ.get(name, "").strip()
]
if not os.environ.get("DATABASE_URL", "").strip() and not all(
    os.environ.get(name, "").strip()
    for name in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
):
    _missing_env.append("DATABASE_URL")
if _missing_env:
    raise ImproperlyConfigured(
        "MISSING REQUIRED ENVIRONMENT VARIABLES: "
        + ", ".join(_missing_env)
        + ". Add them in Vercel > Project > Settings > Environment Variables, then redeploy."
    )

SECRET_KEY = get_required_env("DJANGO_SECRET_KEY")
if SECRET_KEY == "replace-with-a-long-random-secret-key":
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must not use the placeholder value from .env.example."
    )

ALLOWED_HOSTS = split_csv_env("ALLOWED_HOSTS")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must be explicitly set in production.")

CORS_ALLOWED_ORIGINS = split_csv_env("CORS_ALLOWED_ORIGINS")
if not CORS_ALLOWED_ORIGINS:
    raise ImproperlyConfigured(
        "CORS_ALLOWED_ORIGINS must be explicitly set in production."
    )

CSRF_TRUSTED_ORIGINS = split_csv_env("CSRF_TRUSTED_ORIGINS")
if not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured(
        "CSRF_TRUSTED_ORIGINS must be explicitly set in production."
    )

DATABASES = {
    "default": build_postgres_database_config(default_sslmode="require"),
}

REDIS_URL = get_required_env("REDIS_URL")
CACHES = build_redis_cache_config(REDIS_URL)

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = get_bool_env("DJANGO_SECURE_SSL_REDIRECT", default=True)

# Strict cookie security: never silently fall back to insecure cookies in production.
_VALID_SAMESITE = {"Lax", "Strict", "None"}

AUTH_REFRESH_COOKIE_SECURE = True
AUTH_REFRESH_COOKIE_SAMESITE = (
    os.environ.get("AUTH_REFRESH_COOKIE_SAMESITE", "None").strip() or "None"
)
if AUTH_REFRESH_COOKIE_SAMESITE not in _VALID_SAMESITE:
    raise ImproperlyConfigured(
        "AUTH_REFRESH_COOKIE_SAMESITE must be one of: Lax, Strict, None."
    )

SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SECURE = True
CSRF_COOKIE_SAMESITE = (
    os.environ.get("CSRF_COOKIE_SAMESITE", AUTH_REFRESH_COOKIE_SAMESITE).strip()
    or AUTH_REFRESH_COOKIE_SAMESITE
)
if CSRF_COOKIE_SAMESITE not in _VALID_SAMESITE:
    raise ImproperlyConfigured(
        "CSRF_COOKIE_SAMESITE must be one of: Lax, Strict, None."
    )

SECURE_HSTS_SECONDS = get_int_env("DJANGO_SECURE_HSTS_SECONDS", 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

FRONTEND_APP_URL = (
    os.environ.get("FRONTEND_APP_URL", CORS_ALLOWED_ORIGINS[0]).strip().rstrip("/")
)

EMAIL_BACKEND = os.environ.get(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = get_int_env("EMAIL_PORT", 587)
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = get_bool_env("EMAIL_USE_TLS", default=True)

# Restrict OpenAPI schema, Swagger UI, and ReDoc in production (base.py keeps AllowAny for dev).
SPECTACULAR_SETTINGS = {
    **SPECTACULAR_SETTINGS,  # noqa: F405
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
}

