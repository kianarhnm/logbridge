"""Base Django settings shared across LogBridge backend environments."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / "subdir"
BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _load_dotenv_if_present(env_path: Path) -> None:
    """Load key=value pairs from backend/.env into os.environ if not already set."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv_if_present(BASE_DIR / ".env")


def get_required_env(name: str) -> str:
    """Return a non-empty environment variable or raise ImproperlyConfigured."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(
            f"Required environment variable '{name}' is not configured."
        )
    return value


def get_bool_env(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable safely."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def get_int_env(name: str, default: int) -> int:
    """Parse an integer environment variable or raise ImproperlyConfigured."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"Environment variable '{name}' must be a valid integer."
        ) from exc


def split_csv_env(name: str, default: list[str] | None = None) -> list[str]:
    """Parse a comma-separated environment variable into a stripped list."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


def build_postgres_database_config(
    default_sslmode: str | None = None,
) -> dict[str, Any]:
    """Build PostgreSQL DATABASES['default'] from DATABASE_URL or POSTGRES_* env vars.

    Never falls back silently to SQLite.
    """
    default_conn_max_age = 0 if os.environ.get("VERCEL") else 60
    conn_max_age = get_int_env("DB_CONN_MAX_AGE", default_conn_max_age)
    env_sslmode = os.environ.get("POSTGRES_SSLMODE", "").strip()

    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        parsed = urlparse(database_url)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise ImproperlyConfigured(
                "DATABASE_URL must use a 'postgres://' or 'postgresql://' scheme."
            )
        db_name = parsed.path.lstrip("/")
        if not db_name or not parsed.username:
            raise ImproperlyConfigured(
                "DATABASE_URL must include database name and username."
            )
        options: dict[str, str] = {}
        query_params = parse_qs(parsed.query)
        if "sslmode" in query_params and query_params["sslmode"]:
            options["sslmode"] = query_params["sslmode"][0]
        elif env_sslmode:
            options["sslmode"] = env_sslmode
        elif default_sslmode:
            options["sslmode"] = default_sslmode

        config: dict[str, Any] = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(db_name),
            "USER": unquote(parsed.username),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "localhost",
            "PORT": str(parsed.port or 5432),
            "CONN_MAX_AGE": conn_max_age,
            "CONN_HEALTH_CHECKS": True,
        }
        if options:
            config["OPTIONS"] = options
        return config

    db_name = os.environ.get("POSTGRES_DB", "").strip()
    db_user = os.environ.get("POSTGRES_USER", "").strip()
    db_password = os.environ.get("POSTGRES_PASSWORD", "").strip()
    if not (db_name and db_user and db_password):
        raise ImproperlyConfigured(
            "PostgreSQL credentials missing. Set DATABASE_URL or "
            "POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD."
        )

    config = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": db_name,
        "USER": db_user,
        "PASSWORD": db_password,
        "HOST": os.environ.get("POSTGRES_HOST", "localhost").strip() or "localhost",
        "PORT": os.environ.get("POSTGRES_PORT", "5432").strip() or "5432",
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": True,
    }
    resolved_sslmode = env_sslmode or default_sslmode
    if resolved_sslmode:
        config["OPTIONS"] = {"sslmode": resolved_sslmode}
    return config


def build_redis_cache_config(redis_url: str | None = None) -> dict[str, Any]:
    """Build Django RedisCache configuration from a validated REDIS_URL."""
    raw_url = (
        os.environ.get("REDIS_URL", "") if redis_url is None else redis_url
    ).strip()
    if not raw_url:
        raise ImproperlyConfigured(
            "Required environment variable 'REDIS_URL' is not configured."
        )
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
        raise ImproperlyConfigured(
            "REDIS_URL must use a 'redis://' or 'rediss://' scheme with a valid hostname."
        )
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": raw_url,
        }
    }


# Custom User Model MUST be set before first migrations
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.LogBridgeModelBackend",
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party apps
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
    # LogBridge modular monolith apps
    "apps.core.apps.CoreConfig",
    "apps.accounts.apps.AccountsConfig",
    "apps.organizations.apps.OrganizationsConfig",
    "apps.rbac.apps.RbacConfig",
    "apps.services.apps.ServicesConfig",
    "apps.monitoring.apps.MonitoringConfig",
    "apps.telemetry.apps.TelemetryConfig",
    "apps.integrations.apps.IntegrationsConfig",
    "apps.alerts.apps.AlertsConfig",
    "apps.incidents.apps.IncidentsConfig",
    "apps.collaboration.apps.CollaborationConfig",
    "apps.analytics.apps.AnalyticsConfig",
    "apps.slos.apps.SlosConfig",
    "apps.changes.apps.ChangesConfig",
    "apps.policies.apps.PoliciesConfig",
    "apps.compliance.apps.ComplianceConfig",
    "apps.remediation.apps.RemediationConfig",
    "apps.platform_admin.apps.PlatformAdminConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.core.middleware.RequestObservabilityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardResultsSetPagination",
    "PAGE_SIZE": 25,
    "EXCEPTION_HANDLER": "apps.core.exceptions.logbridge_exception_handler",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.LogBridgeJWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": os.environ.get("AUTH_LOGIN_THROTTLE_RATE", "10/minute"),
        "auth_register": os.environ.get("AUTH_REGISTER_THROTTLE_RATE", "5/minute"),
        "auth_refresh": os.environ.get("AUTH_REFRESH_THROTTLE_RATE", "30/minute"),
        "auth_password_reset": os.environ.get("AUTH_PASSWORD_RESET_THROTTLE_RATE", "5/minute"),
        "auth_email_verification": os.environ.get("AUTH_EMAIL_VERIFICATION_THROTTLE_RATE", "5/minute"),
        "telemetry_webhook": os.environ.get("TELEMETRY_WEBHOOK_THROTTLE_RATE", "120/minute"),
        "telemetry_otlp": os.environ.get("TELEMETRY_OTLP_THROTTLE_RATE", "300/minute"),
        "telemetry_logs_read": os.environ.get("TELEMETRY_LOGS_READ_THROTTLE_RATE", "60/minute"),
        "change_webhook": os.environ.get("CHANGE_WEBHOOK_THROTTLE_RATE", "120/minute"),
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=get_int_env("JWT_ACCESS_TOKEN_LIFETIME_MINUTES", 15)
    ),
    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=get_int_env("JWT_REFRESH_TOKEN_LIFETIME_DAYS", 7)
    ),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
    "USER_AUTHENTICATION_RULE": "apps.accounts.tokens.logbridge_user_authentication_rule",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "LogBridge API",
    "DESCRIPTION": "Incident-Centric IT Operations & Expert Collaboration Platform API",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
}

CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [
    "accept",
    "authorization",
    "content-type",
    "origin",
    "user-agent",
    "x-correlation-id",
    "x-csrftoken",
    "x-request-id",
    "x-requested-with",
]
CORS_EXPOSE_HEADERS = [
    "Retry-After",
    "X-Correlation-ID",
    "X-Response-Time-Ms",
]
CSRF_TRUSTED_ORIGINS = split_csv_env("CSRF_TRUSTED_ORIGINS")

# Refresh cookie & CSRF settings (hardened strictly in config.settings.prod)
AUTH_REFRESH_COOKIE_NAME = os.environ.get("AUTH_REFRESH_COOKIE_NAME", "logbridge_refresh")
AUTH_REFRESH_COOKIE_PATH = "/api/v1/auth/"
AUTH_REFRESH_COOKIE_DOMAIN = os.environ.get("AUTH_REFRESH_COOKIE_DOMAIN", "").strip() or None
AUTH_REFRESH_COOKIE_SECURE = get_bool_env("AUTH_REFRESH_COOKIE_SECURE", default=False)
AUTH_REFRESH_COOKIE_SAMESITE = os.environ.get("AUTH_REFRESH_COOKIE_SAMESITE", "Lax").strip() or "Lax"

CSRF_COOKIE_NAME = "csrftoken"
CSRF_HEADER_NAME = "HTTP_X_CSRFTOKEN"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_DOMAIN = os.environ.get("CSRF_COOKIE_DOMAIN", "").strip() or None
CSRF_COOKIE_SAMESITE = os.environ.get("CSRF_COOKIE_SAMESITE", "Lax").strip() or "Lax"

# One-time email verification & password reset token TTLs
EMAIL_VERIFICATION_TOKEN_TTL_SECONDS = get_int_env(
    "EMAIL_VERIFICATION_TOKEN_TTL_SECONDS", 86400
)
PASSWORD_RESET_TOKEN_TTL_SECONDS = get_int_env(
    "PASSWORD_RESET_TOKEN_TTL_SECONDS", 1800
)
ORGANIZATION_INVITATION_TTL_SECONDS = get_int_env(
    "ORGANIZATION_INVITATION_TTL_SECONDS", 604800
)

FRONTEND_APP_URL = os.environ.get("FRONTEND_APP_URL", "http://localhost:3000").strip().rstrip("/")

# Configurable Email Backend (console in dev; SMTP configurable in prod)
EMAIL_BACKEND = os.environ.get(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend",
)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@logbridge.local")

# Redis / Celery & S3-compatible storage configuration
REDIS_URL = os.environ.get("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = build_redis_cache_config(REDIS_URL)
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "")
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "")

# CI/CD Change Event Webhook Ingestion (Phase 4.8)
# Leave blank to derive signing secrets via domain-separated HKDF-SHA256 from DJANGO_SECRET_KEY.
CHANGE_WEBHOOK_SIGNING_KEY = os.environ.get("CHANGE_WEBHOOK_SIGNING_KEY", "").strip()
CHANGE_WEBHOOK_MAX_SKEW_SECONDS = get_int_env("CHANGE_WEBHOOK_MAX_SKEW_SECONDS", 300)
