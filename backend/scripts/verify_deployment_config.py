#!/usr/bin/env python3
"""Credential-independent preflight validator for LogBridge Vercel deployment.

This script checks local static deployment files and (with --check-env) process
environment variables. It does NOT verify live public hosting, DNS, TLS,
database connectivity, or external Redis availability.

Usage:
  python3 backend/scripts/verify_deployment_config.py
  python3 backend/scripts/verify_deployment_config.py --check-env
  python3 backend/scripts/verify_deployment_config.py --check-env --strict-warnings
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
PLACEHOLDER_SECRET = "replace-with-a-long-random-secret-key"
VALID_SAMESITE = {"Lax", "Strict", "None"}
_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")


def _parse_req_lines(path: Path) -> list[str]:
    lines: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-r "):
            continue
        lines.append(line)
    return lines


def _safe_origin_label(raw: str) -> str:
    """Return origin text stripped of any embedded userinfo credentials."""
    parsed = urlparse(raw)
    if parsed.username is not None or parsed.password is not None:
        host = parsed.hostname or "<redacted-host>"
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme or 'invalid'}://<redacted>@{host}{port}"
    return raw


def _registrable_site_key(host: str) -> str:
    """Approximate eTLD+1 for cookie cross-site warnings (handles *.vercel.app PSL)."""
    lowered = host.lower().strip(".")
    if lowered.endswith(".vercel.app"):
        return lowered
    parts = lowered.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return lowered


def check_repo_deployment_files(
    *, repo_root: Path = REPO_ROOT
) -> tuple[list[str], list[str]]:
    """Validate static deployment configs without requiring external credentials."""
    backend_dir = repo_root / "backend"
    errors: list[str] = []
    warnings: list[str] = []

    root_vercel = repo_root / "vercel.json"
    if not root_vercel.is_file():
        errors.append("Missing root vercel.json for frontend SPA hosting.")
    else:
        try:
            data = json.loads(root_vercel.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid JSON in root vercel.json: {exc.__class__.__name__}.")
        else:
            if not isinstance(data, dict):
                errors.append("Root vercel.json must be a JSON object.")
            else:
                rewrites = data.get("rewrites") or []
                has_spa_fallback = any(
                    isinstance(r, dict)
                    and r.get("source") == "/(.*)"
                    and r.get("destination") == "/index.html"
                    for r in rewrites
                )
                if not has_spa_fallback:
                    errors.append("Root vercel.json missing SPA catch-all rewrite to /index.html.")
                else:
                    warnings.append(
                        "Root vercel.json rewrites /(.*) -> /index.html; VITE_API_BASE_URL must "
                        "be set at Vite build time for decoupled SPA hosting."
                    )

    backend_vercel = backend_dir / "vercel.json"
    if not backend_vercel.is_file():
        errors.append("Missing backend/vercel.json for Django deployment.")
    else:
        try:
            bdata = json.loads(backend_vercel.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid JSON in backend/vercel.json: {exc.__class__.__name__}.")
        else:
            if not isinstance(bdata, dict) or bdata.get("framework") != "django":
                errors.append("backend/vercel.json must set framework to 'django'.")

    wsgi_path = backend_dir / "config" / "wsgi.py"
    if not wsgi_path.is_file():
        errors.append("Missing backend/config/wsgi.py.")
    else:
        wsgi_src = wsgi_path.read_text(encoding="utf-8")
        if "app = application" not in wsgi_src:
            errors.append("backend/config/wsgi.py must export `app = application` for Vercel.")
        if "config.settings.prod" not in wsgi_src:
            errors.append("backend/config/wsgi.py should default to config.settings.prod.")

    pyproject_path = backend_dir / "pyproject.toml"
    base_req_path = backend_dir / "requirements" / "base.txt"
    if not pyproject_path.is_file() or not base_req_path.is_file():
        errors.append("Missing backend/pyproject.toml or backend/requirements/base.txt.")
    else:
        try:
            pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"Invalid TOML in backend/pyproject.toml: {exc.__class__.__name__}.")
        else:
            py_deps = [
                str(d).strip() for d in pyproject.get("project", {}).get("dependencies", [])
            ]
            req_deps = _parse_req_lines(base_req_path)
            if py_deps != req_deps:
                errors.append(
                    "Dependency drift between backend/pyproject.toml and "
                    "backend/requirements/base.txt."
                )
            vercel_entry = pyproject.get("tool", {}).get("vercel", {}).get("entrypoint")
            if vercel_entry != "config.wsgi:application":
                errors.append(
                    "backend/pyproject.toml [tool.vercel].entrypoint must be "
                    "'config.wsgi:application'."
                )

    py_version_path = backend_dir / ".python-version"
    if not py_version_path.is_file():
        errors.append("Missing backend/.python-version.")
    else:
        ver = py_version_path.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"3\.(1[1-9]|[2-9]\d)(\.\d+)?", ver):
            errors.append(f"backend/.python-version must be Python 3.11+ (got '{ver}').")

    prod_settings_path = backend_dir / "config" / "settings" / "prod.py"
    if not prod_settings_path.is_file():
        errors.append("Missing backend/config/settings/prod.py.")
    else:
        prod_src = prod_settings_path.read_text(encoding="utf-8")
        for token in (
            "DEBUG = False",
            "CompressedManifestStaticFilesStorage",
            "AUTH_REFRESH_COOKIE_SECURE = True",
            "CSRF_COOKIE_SECURE = True",
            "SECURE_HSTS_SECONDS",
            "REDIS_URL",
            "DATABASE_URL",
        ):
            if token not in prod_src:
                errors.append(f"backend/config/settings/prod.py missing expected setting: {token}")

    return errors, warnings


def _validate_origin_list(name: str, raw: str, *, require_https: bool = True) -> list[str]:
    errors: list[str] = []
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    if not origins:
        errors.append(f"{name} must contain at least one explicit origin.")
        return errors
    for origin in origins:
        label = _safe_origin_label(origin)
        if origin == "*" or "*" in origin:
            errors.append(f"{name} must not contain wildcard '*'.")
            continue
        if any(ch.isspace() for ch in origin):
            errors.append(f"{name} entry '{label}' must not contain whitespace.")
            continue
        parsed = urlparse(origin)
        allowed_schemes = {"https"} if require_https else {"http", "https"}
        if parsed.scheme not in allowed_schemes or not parsed.netloc:
            errors.append(
                f"{name} entry '{label}' must use scheme {sorted(allowed_schemes)} "
                "with a valid host."
            )
            continue
        if parsed.username is not None or parsed.password is not None:
            errors.append(f"{name} entry '{label}' must not contain embedded credentials.")
        if origin.endswith("/"):
            errors.append(f"{name} entry '{label}' must not end with a trailing slash.")
        elif parsed.path:
            errors.append(f"{name} entry '{label}' must not include a URL path.")
        if parsed.params or parsed.query or parsed.fragment:
            errors.append(
                f"{name} entry '{label}' must not include params, query strings, or fragments."
            )
    return errors


def check_production_env(env: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """Validate production environment variables without ever printing secret values."""
    source = os.environ if env is None else env
    errors: list[str] = []
    warnings: list[str] = []

    secret = source.get("DJANGO_SECRET_KEY", "").strip()
    if not secret:
        errors.append("DJANGO_SECRET_KEY is missing.")
    elif secret == PLACEHOLDER_SECRET:
        errors.append("DJANGO_SECRET_KEY must not use the placeholder value.")
    elif len(secret) < 32:
        warnings.append("DJANGO_SECRET_KEY should be at least 32 characters long.")

    db_url = source.get("DATABASE_URL", "").strip()
    if db_url:
        parsed_db = urlparse(db_url)
        db_name = parsed_db.path.lstrip("/")
        if (
            parsed_db.scheme not in {"postgres", "postgresql"}
            or not parsed_db.hostname
            or not parsed_db.username
            or not db_name
        ):
            errors.append(
                "DATABASE_URL must use postgres:// or postgresql:// with username, host, "
                "and database name."
            )
    elif not all(
        source.get(k, "").strip() for k in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
    ):
        errors.append("Set DATABASE_URL or POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD.")

    redis_url = source.get("REDIS_URL", "").strip()
    if not redis_url:
        errors.append("REDIS_URL is missing.")
    else:
        parsed_redis = urlparse(redis_url)
        if parsed_redis.scheme not in {"redis", "rediss"} or not parsed_redis.hostname:
            errors.append("REDIS_URL must use redis:// or rediss:// (not an HTTPS REST URL).")

    allowed_hosts = [h.strip() for h in source.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
    if not allowed_hosts:
        errors.append("ALLOWED_HOSTS is missing.")
    else:
        for host in allowed_hosts:
            if "*" in host:
                errors.append("ALLOWED_HOSTS must not contain wildcard entries.")
            elif "://" in host or "/" in host or ":" in host or any(ch.isspace() for ch in host):
                errors.append(
                    f"ALLOWED_HOSTS entry '{host}' must be a bare hostname without scheme, "
                    "port, or path."
                )
            elif not _HOST_RE.fullmatch(host):
                errors.append(f"ALLOWED_HOSTS entry '{host}' is not a valid hostname.")

    cors_raw = source.get("CORS_ALLOWED_ORIGINS", "").strip()
    csrf_raw = source.get("CSRF_TRUSTED_ORIGINS", "").strip()
    errors.extend(_validate_origin_list("CORS_ALLOWED_ORIGINS", cors_raw))
    errors.extend(_validate_origin_list("CSRF_TRUSTED_ORIGINS", csrf_raw))

    if cors_raw and csrf_raw:
        cors_set = {o.strip() for o in cors_raw.split(",") if o.strip()}
        csrf_set = {o.strip() for o in csrf_raw.split(",") if o.strip()}
        missing_in_csrf = sorted(cors_set - csrf_set)
        if missing_in_csrf:
            warnings.append(
                "Origins present in CORS_ALLOWED_ORIGINS but missing from CSRF_TRUSTED_ORIGINS: "
                + ", ".join(_safe_origin_label(o) for o in missing_in_csrf)
            )

    samesite = source.get("AUTH_REFRESH_COOKIE_SAMESITE", "None").strip() or "None"
    if samesite not in VALID_SAMESITE:
        errors.append("AUTH_REFRESH_COOKIE_SAMESITE must be one of: Lax, Strict, None.")
    elif samesite == "Lax" and allowed_hosts and cors_raw:
        api_sites = {_registrable_site_key(h) for h in allowed_hosts if _HOST_RE.fullmatch(h)}
        cors_hosts = [
            urlparse(o.strip()).hostname or ""
            for o in cors_raw.split(",")
            if o.strip()
        ]
        cors_sites = {_registrable_site_key(h) for h in cors_hosts if h}
        if api_sites and cors_sites and api_sites.isdisjoint(cors_sites):
            warnings.append(
                "AUTH_REFRESH_COOKIE_SAMESITE=Lax across distinct site domains may block "
                "refresh cookies (including separate *.vercel.app origins)."
            )

    frontend_url = source.get("FRONTEND_APP_URL", "").strip()
    if frontend_url:
        errors.extend(_validate_origin_list("FRONTEND_APP_URL", frontend_url))

    vite_api = source.get("VITE_API_BASE_URL", "").strip()
    if not vite_api:
        warnings.append(
            "VITE_API_BASE_URL is empty; required at Vite build time for decoupled SPA "
            "deployments."
        )
    else:
        vite_errors = _validate_origin_list("VITE_API_BASE_URL", vite_api)
        errors.extend(vite_errors)
        if not vite_errors and allowed_hosts:
            vite_host = (urlparse(vite_api).hostname or "").lower()
            if vite_host and vite_host not in {h.lower() for h in allowed_hosts}:
                warnings.append(
                    f"VITE_API_BASE_URL host '{vite_host}' is not listed in ALLOWED_HOSTS."
                )

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate LogBridge deployment configuration.")
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Also validate production environment variables from the current process environment.",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Exit non-zero if any advisory warnings are emitted.",
    )
    args = parser.parse_args(argv)

    errors, warnings = check_repo_deployment_files()
    if args.check_env:
        env_errors, env_warnings = check_production_env()
        errors.extend(env_errors)
        warnings.extend(env_warnings)

    for warning in warnings:
        print(f"WARN: {warning}")
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)

    if errors:
        print(f"FAIL: {len(errors)} deployment configuration error(s) found.", file=sys.stderr)
        return 1
    if args.strict_warnings and warnings:
        print(
            f"FAIL: {len(warnings)} advisory warning(s) treated as errors (--strict-warnings).",
            file=sys.stderr,
        )
        return 1

    scope = "static config + environment" if args.check_env else "static config"
    print(
        f"OK: Local preflight ({scope}) passed with {len(warnings)} advisory warning(s). "
        "This does NOT verify live public deployment."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
