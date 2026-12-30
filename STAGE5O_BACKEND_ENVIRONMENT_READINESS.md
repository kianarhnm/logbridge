# LogBridge — Stage 5O Backend Environment Readiness Report

**Audit Timestamp (UTC):** `2026-12-30T12:14:06Z`–`2026-12-30T12:14:21Z`
**Scope:** Production environment readiness, fail-closed settings audit, cookie/CORS/CSRF boundaries, and health endpoint behavior in `backend/config/settings/prod.py`, `backend/config/urls.py`, and `backend/apps/core/views.py`.
**Secrets Exposed / Fabricated / Modified:** **NONE**

---

## 1. Mandatory Production Environment Variables (`backend/config/settings/prod.py`)

| Variable | State (External Prod) | Environment Scope | Validation Status | Service Reachability |
| --- | --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | **Unverified** (Vercel dashboard inaccessible) | Production | Fail-closed check verified in code (rejects missing & `.env.example` placeholder) | N/A |
| `ALLOWED_HOSTS` | **Unverified** | Production | Fail-closed CSV check verified in code | N/A |
| `CORS_ALLOWED_ORIGINS` | **Unverified** | Production | Fail-closed CSV check verified in code (must include `https://logbridge-six.vercel.app` or custom domain) | N/A |
| `CSRF_TRUSTED_ORIGINS` | **Unverified** | Production | Fail-closed CSV check verified in code | N/A |
| `DATABASE_URL` | **Unverified** | Production | Fail-closed check verified in code (accepts `DATABASE_URL` or full `POSTGRES_*` vars; SSL defaults to `require`) | **Unverified** (no live DB endpoint accessible) |
| `REDIS_URL` | **Unverified** | Production | Fail-closed check verified in code (`build_redis_cache_config(REDIS_URL)`) | **Unverified** (no live Redis endpoint accessible) |

*(Additional runtime flags required in Vercel production: `DJANGO_SETTINGS_MODULE=config.settings.prod`, `DJANGO_DEBUG=false`, and frontend `VITE_API_BASE_URL` pointing to the canonical backend HTTPS origin.)*

## 2. Production Security Settings & Endpoint Audit (Direct Code Inspection)

- **HTTPS & Proxy Headers (`prod.py` lines 82–113):** `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`, `SECURE_SSL_REDIRECT = True` (default), `SECURE_HSTS_SECONDS = 31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS = True`, `SECURE_CONTENT_TYPE_NOSNIFF = True`.
- **Cookies (`prod.py` lines 88–108):** `AUTH_REFRESH_COOKIE_SECURE = True`, `SESSION_COOKIE_SECURE = True`, `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, `CSRF_COOKIE_SECURE = True`. `AUTH_REFRESH_COOKIE_SAMESITE` defaults to `"None"` for cross-site `*.vercel.app` SPA/API hosting; `CSRF_COOKIE_SAMESITE` follows it unless overridden.
- **Health Endpoint (`backend/config/urls.py` → `backend/apps/core/views.py`):**
  - Route: `/api/health/` (`AllowAny`, no auth).
  - Behavior: Executes `SELECT 1` against `connections["default"]`; returns `200 {"status": "ok", "database": "connected"}` or `503 {"status": "error", "database": "unavailable"}`.
  - **Finding (Limitation):** `/api/health/` verifies **PostgreSQL connectivity only** — it does **not** probe Redis cache connectivity. Keep Redis health explicitly tracked during deployment smoke tests.
- **Django Admin Isolation:** Mounted at `/internal-ops-admin/` (never `/admin/`, preserving React SPA routing).

## 3. Commands Executed

- `grep -nE "SECURE_|SESSION_COOKIE|CSRF_COOKIE|AUTH_REFRESH_COOKIE|ALLOWED_HOSTS|CORS_|CSRF_TRUSTED" backend/config/settings/prod.py`
- `sed -n '50,96p' backend/apps/core/views.py`
- `cat backend/config/urls.py`
- Local `test_verify_deployment_config.py` (`7/7 OK` in Stage 5N pure-Python check; unchanged code).

## 4. Known Limitations & Remaining Blockers

- Zero access to Vercel production environment variable metadata, managed PostgreSQL 16 endpoint, or Redis 7 endpoint inside this sandbox.
- Backend production settings are **structurally fail-closed (`VERIFIED`)**, while actual deployed environment configuration and live service connectivity remain **`BLOCKED` / `Unverified`**.

## 5. Next Required Action

1. Inside the single approved canonical backend project (Vercel or dedicated PaaS), configure `DJANGO_SETTINGS_MODULE=config.settings.prod`, `DJANGO_DEBUG=false`, and all 6 mandatory environment variables using real managed PostgreSQL 16 and Redis 7 instances.
2. Run `backend/scripts/verify_deployment_config.py` against the deployment env before serving traffic.
3. Verify `/api/health/` returns `200` and separately test Redis cache read/write + CORS/cookie behavior from `https://logbridge-six.vercel.app`.
