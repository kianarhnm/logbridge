"""Unit tests for backend/scripts/verify_deployment_config.py.

Compatible with both ``python3 -m unittest`` and ``pytest``.
"""

from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import ModuleType


def _load_validator() -> ModuleType:
    script = Path(__file__).resolve().parent.parent / "scripts" / "verify_deployment_config.py"
    spec = importlib.util.spec_from_file_location("verify_deployment_config", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _base_valid_env() -> dict[str, str]:
    return {
        "DJANGO_SECRET_KEY": "s" * 48,
        "DATABASE_URL": "postgresql://app_user:supersecret@db.example.com:5432/logbridge",
        "REDIS_URL": "rediss://redis_user:redissecret@cache.example.com:6379/0",
        "ALLOWED_HOSTS": "api.example.com",
        "CORS_ALLOWED_ORIGINS": "https://app.example.com",
        "CSRF_TRUSTED_ORIGINS": "https://app.example.com,https://api.example.com",
        "AUTH_REFRESH_COOKIE_SAMESITE": "Lax",
        "FRONTEND_APP_URL": "https://app.example.com",
        "VITE_API_BASE_URL": "https://api.example.com",
    }


class VerifyDeploymentConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.vdc = _load_validator()

    def test_static_repo_config_passes_with_decoupled_spa_warning(self) -> None:
        errors, warnings = self.vdc.check_repo_deployment_files()
        self.assertEqual(errors, [])
        self.assertTrue(any("VITE_API_BASE_URL" in w for w in warnings))

    def test_synthetic_valid_env_has_zero_errors_or_warnings(self) -> None:
        errors, warnings = self.vdc.check_production_env(_base_valid_env())
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_rejects_origin_paths_queries_wildcards_and_redacts_credentials(self) -> None:
        env = _base_valid_env()
        env["CORS_ALLOWED_ORIGINS"] = "https://user:leakedpass@app.example.com/path?a=1"
        env["CSRF_TRUSTED_ORIGINS"] = "https://*.example.com"
        env["FRONTEND_APP_URL"] = "https://app.example.com/"
        errors, _ = self.vdc.check_production_env(env)
        joined = "\n".join(errors)
        self.assertNotIn("leakedpass", joined)
        self.assertIn("<redacted>", joined)
        self.assertIn("wildcard", joined)
        self.assertIn("trailing slash", joined)

    def test_rejects_invalid_allowed_hosts_db_url_and_redis_url_without_leaking_secrets(
        self,
    ) -> None:
        env = _base_valid_env()
        env["DJANGO_SECRET_KEY"] = "my-ultra-secret-value-never-print"
        env["DATABASE_URL"] = "postgresql://db.example.com:5432/onlyhost"
        env["REDIS_URL"] = "https://upstash-secret-token@rest.example.com"
        env["ALLOWED_HOSTS"] = "https://api.example.com:8000,*.vercel.app"
        errors, _ = self.vdc.check_production_env(env)
        joined = "\n".join(errors)
        self.assertNotIn("my-ultra-secret-value-never-print", joined)
        self.assertNotIn("upstash-secret-token", joined)
        self.assertIn("DATABASE_URL", joined)
        self.assertIn("REDIS_URL", joined)
        self.assertIn("ALLOWED_HOSTS", joined)

    def test_warns_on_cross_site_samesite_lax_and_mismatched_vite_host(self) -> None:
        env = _base_valid_env()
        env["ALLOWED_HOSTS"] = "logbridge-api.vercel.app"
        env["CORS_ALLOWED_ORIGINS"] = "https://logbridge-web.vercel.app"
        env["CSRF_TRUSTED_ORIGINS"] = "https://logbridge-web.vercel.app"
        env["VITE_API_BASE_URL"] = "https://other-api.example.com"
        errors, warnings = self.vdc.check_production_env(env)
        self.assertEqual(errors, [])
        joined = "\n".join(warnings)
        self.assertIn("SameSite=Lax".lower(), joined.lower())
        self.assertIn("other-api.example.com", joined)

    def test_malformed_json_and_toml_report_clean_errors_without_tracebacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend" / "config").mkdir(parents=True)
            (root / "backend" / "requirements").mkdir(parents=True)
            (root / "vercel.json").write_text("{not-json", encoding="utf-8")
            (root / "backend" / "vercel.json").write_text("[]", encoding="utf-8")
            (root / "backend" / "pyproject.toml").write_text("[broken", encoding="utf-8")
            (root / "backend" / "requirements" / "base.txt").write_text("", encoding="utf-8")
            errors, _ = self.vdc.check_repo_deployment_files(repo_root=root)
            joined = "\n".join(errors)
            self.assertIn("Invalid JSON in root vercel.json", joined)
            self.assertIn("backend/vercel.json must set framework to 'django'", joined)
            self.assertIn("Invalid TOML in backend/pyproject.toml", joined)

    def test_main_exit_codes_and_non_live_disclaimer(self) -> None:
        out_ok = io.StringIO()
        err_ok = io.StringIO()
        with redirect_stdout(out_ok), redirect_stderr(err_ok):
            code_ok = self.vdc.main([])
        self.assertEqual(code_ok, 0)
        self.assertIn("does NOT verify live public deployment", out_ok.getvalue())

        out_strict = io.StringIO()
        err_strict = io.StringIO()
        with redirect_stdout(out_strict), redirect_stderr(err_strict):
            code_strict = self.vdc.main(["--strict-warnings"])
        self.assertEqual(code_strict, 1)
        self.assertIn("--strict-warnings", err_strict.getvalue())


if __name__ == "__main__":
    unittest.main()
