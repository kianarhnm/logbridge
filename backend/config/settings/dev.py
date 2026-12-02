"""Local development settings for LogBridge backend (PostgreSQL required)."""

from .base import *  # noqa: F403
from .base import (
    REST_FRAMEWORK,
    build_postgres_database_config,
    get_required_env,
    split_csv_env,
)

DEBUG = True

SECRET_KEY = get_required_env("DJANGO_SECRET_KEY")

ALLOWED_HOSTS = split_csv_env("ALLOWED_HOSTS", ["localhost", "127.0.0.1"])

CORS_ALLOWED_ORIGINS = split_csv_env(
    "CORS_ALLOWED_ORIGINS",
    ["http://localhost:3000", "http://127.0.0.1:3000"],
)

CSRF_TRUSTED_ORIGINS = split_csv_env(
    "CSRF_TRUSTED_ORIGINS",
    [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
)

DATABASES = {
    "default": build_postgres_database_config(),
}

REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
}
