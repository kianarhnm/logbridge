"""Verify that Django backend CI/test commands target a disposable local database.

Standard-library only so it runs before Django initializes or connects to PostgreSQL.
Never prints passwords, full connection URIs, or secret keys.
"""

from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import unquote, urlparse

ALLOWED_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})
FORBIDDEN_DB_NAMES = frozenset(
    {
        "postgres",
        "template0",
        "template1",
        "logbridge",
        "logbridge_db",
        "logbridge_prod",
        "prod",
        "production",
    }
)
FORBIDDEN_DB_SUBSTRINGS = ("prod", "production", "staging", "live")


def _is_disposable_db_name(name: str) -> bool:
    lowered = name.lower()
    if not lowered or lowered in FORBIDDEN_DB_NAMES:
        return False
    if any(token in lowered for token in FORBIDDEN_DB_SUBSTRINGS):
        return False
    return (
        lowered.endswith(("_ci", "_test"))
        or lowered.startswith(("ci_", "test_"))
        or "_ci_" in lowered
        or "_test_" in lowered
    )


def validate_environment(expected_db: str | None = None) -> tuple[str, str, str]:
    """Validate that env vars point exclusively to a disposable local PostgreSQL DB."""
    settings_module = os.environ.get("DJANGO_SETTINGS_MODULE", "").strip()
    if settings_module != "config.settings.test":
        raise SystemExit(
            "Refusing to run: DJANGO_SETTINGS_MODULE must be 'config.settings.test' "
            f"(got {settings_module or '<unset>'})."
        )

    use_postgres = os.environ.get("TEST_USE_POSTGRES", "").strip().lower()
    if use_postgres != "true":
        raise SystemExit(
            "Refusing to run: TEST_USE_POSTGRES must be 'true' for PostgreSQL verification."
        )

    database_url = os.environ.get("DATABASE_URL", "").strip()
    pg_db = os.environ.get("POSTGRES_DB", "").strip()
    pg_user = os.environ.get("POSTGRES_USER", "").strip()
    pg_password = os.environ.get("POSTGRES_PASSWORD", "").strip()
    pg_host = os.environ.get("POSTGRES_HOST", "").strip()
    pg_port = os.environ.get("POSTGRES_PORT", "").strip()

    if database_url:
        parsed = urlparse(database_url)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise SystemExit("Refusing to run: DATABASE_URL must use postgres:// or postgresql://.")
        url_db = unquote(parsed.path.lstrip("/"))
        url_host = (parsed.hostname or "").strip().lower()
        url_port = str(parsed.port or 5432)
        url_user = unquote(parsed.username or "")
        url_password = unquote(parsed.password or "")

        if not url_db or not url_user:
            raise SystemExit("Refusing to run: DATABASE_URL must include database name and user.")

        if pg_db and pg_db != url_db:
            raise SystemExit("Refusing to run: POSTGRES_DB does not match DATABASE_URL database.")
        if pg_host and pg_host.lower() != url_host:
            raise SystemExit("Refusing to run: POSTGRES_HOST does not match DATABASE_URL host.")
        if pg_port and pg_port != url_port:
            raise SystemExit("Refusing to run: POSTGRES_PORT does not match DATABASE_URL port.")
        if pg_user and pg_user != url_user:
            raise SystemExit("Refusing to run: POSTGRES_USER does not match DATABASE_URL user.")
        if pg_password and url_password and pg_password != url_password:
            raise SystemExit("Refusing to run: POSTGRES_PASSWORD disagrees with DATABASE_URL.")

        host, port, db_name = url_host, url_port, url_db
    else:
        if not (pg_db and pg_user and pg_password):
            raise SystemExit(
                "Refusing to run: set DATABASE_URL or POSTGRES_DB, POSTGRES_USER, "
                "and POSTGRES_PASSWORD."
            )
        host = (pg_host or "localhost").lower()
        port = pg_port or "5432"
        db_name = pg_db

    if host not in ALLOWED_LOCAL_HOSTS:
        raise SystemExit(
            f"Refusing to run against non-local database host '{host}'. "
            "Only localhost / 127.0.0.1 disposable databases are permitted."
        )

    if not _is_disposable_db_name(db_name):
        raise SystemExit(
            f"Refusing to run against non-disposable database name '{db_name}'. "
            "Use an explicitly named CI/test database (e.g. logbridge_ci)."
        )

    if expected_db and db_name != expected_db:
        raise SystemExit(
            f"Refusing to run: expected database '{expected_db}', got '{db_name}'."
        )

    return host, port, db_name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify that backend verification targets a disposable local PostgreSQL DB."
    )
    parser.add_argument(
        "--expected-db",
        default=None,
        help="Optional exact database name required by the caller.",
    )
    args = parser.parse_args(argv)
    host, port, db_name = validate_environment(expected_db=args.expected_db)
    print(f"Database safety check passed: target={host}:{port}/{db_name} (disposable test config).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
