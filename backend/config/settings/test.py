"""Automated test settings for LogBridge backend.

Uses explicit in-memory SQLite by default for isolated pytest execution when
PostgreSQL is not running, or PostgreSQL when TEST_USE_POSTGRES=true is set.
"""

import os

from .base import *  # noqa: F403
from .base import STATIC_ROOT, build_postgres_database_config, build_redis_cache_config

try:
    STATIC_ROOT.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

DEBUG = False

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "test-only-logbridge-ephemeral-key-not-for-prod",
)

ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
CORS_ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]

if os.environ.get("TEST_USE_POSTGRES", "").lower() == "true":
    _pg_test_db = build_postgres_database_config()
    _pg_test_db["CONN_MAX_AGE"] = 0
    DATABASES = {
        "default": _pg_test_db,
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
AUTH_REFRESH_COOKIE_SECURE = False
AUTH_REFRESH_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_SAMESITE = "Lax"

_redis_url = os.environ.get("REDIS_URL", "").strip()
if _redis_url:
    CACHES = build_redis_cache_config(_redis_url)
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "logbridge-test-cache",
        }
    }
