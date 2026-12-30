# LogBridge — Stage 5O Vercel Project Architecture Audit

**Audit Timestamp (UTC):** `2026-12-30T12:14:06Z`–`2026-12-30T12:14:12Z`
**Evaluated Commit SHA:** `424304df41b5fc2977805f61dc2560c883e3de33` (`main`)
**Vercel CLI / Dashboard Auth:** `MISSING` in sandbox (audited via live GitHub commit statuses, repo config, and HTTP probes)
**Destructive Actions Taken:** **NONE** (no Vercel project deleted, archived, disconnected, or modified)

---

## 1. Scope

Individual inventory and risk assessment of all five failing Vercel backend projects connected to `kianarhnm/logbridge`, alongside the verified production frontend project `logbridge`.

## 2. Project Inventory (Observed on `424304df41`, `267d813407`, `9831ec7986`, `4aab9acf01`)

| Project Name (Status Context) | Git Repo & Branch | Observed Status (`424304df41`) | Latest Deployment Inspection URL | Candidate `/api/health/` HTTP Probe | Config / Root / Env Metadata |
| --- | --- | --- | --- | --- | --- |
| **`logbridge`** (Frontend) | `kianarhnm/logbridge` (`main`) | **`success`** (`VERIFIED`) | `https://vercel.com/kianarahnamapour-7128/logbridge/BeELyfRhBQt1a1eYGXhGspLAGEET` | `https://logbridge-six.vercel.app` → **`HTTP/2 200`** | Root `.`, root `vercel.json` SPA rewrite |
| **`backend`** | `kianarhnm/logbridge` (`main`) | **`failure`** | `https://vercel.com/kianarahnamapour-7128/backend/9B9oFzGWtPffhQ149kcVi2NKLz4P` | `https://backend.vercel.app/api/health/` → `HTTP 404` | **Unverified** (requires Vercel dashboard/CLI) |
| **`backend-vgo6`** | `kianarhnm/logbridge` (`main`) | **`failure`** | `https://vercel.com/kianarahnamapour-7128/backend-vgo6/2hUsYkDuFTTtcP985z5Ey6EuXiTV` | `https://backend-vgo6.vercel.app/api/health/` → `HTTP 404` | **Unverified** |
| **`backend-p5gf`** | `kianarhnm/logbridge` (`main`) | **`failure`** | `https://vercel.com/kianarahnamapour-7128/backend-p5gf/C1YD7PBwqnUvv93bRxVWCvqWBD28` | `https://backend-p5gf.vercel.app/api/health/` → `HTTP 404` | **Unverified** |
| **`backend-sfh9`** | `kianarhnm/logbridge` (`main`) | **`failure`** | `https://vercel.com/kianarahnamapour-7128/backend-sfh9/A5CMbBbdFweWXyUeXUDfgs5gW8mb` | `https://backend-sfh9.vercel.app/api/health/` → `HTTP 404` | **Unverified** |
| **`backend-xaka`** | `kianarhnm/logbridge` (`main`) | **`failure`** | `https://vercel.com/kianarahnamapour-7128/backend-xaka/4BD2ty5dD12VrYsSDieCMtJ2uozx` | `https://backend-xaka.vercel.app/api/health/` → `HTTP 404` | **Unverified** |

*(Additional probes: `https://backend-kianarahnamapour-7128.vercel.app/api/health/` → `HTTP 404`; `https://logbridge-api.vercel.app/api/health/` → `HTTP 404`. Repository config `backend/vercel.json` contains `{"$schema": "https://openapi.vercel.sh/vercel.json", "framework": "django"}`.)*

## 3. Commands Executed

- GitHub commit statuses API query for `424304df41b5fc2977805f61dc2560c883e3de33` (plus Stage 5N checks on `267d813407`, `9831ec7986`, `4aab9acf01`).
- `curl -sS -o /dev/null -w "%{http_code}"` probes against candidate `*.vercel.app` hostnames and `https://logbridge-six.vercel.app`.
- Repo grep for `backend-vgo6|backend-p5gf|backend-sfh9|backend-xaka|logbridge-api|vercel.app`.

## 4. Duplicate-Project Risk Assessment

- **Build-noise & combined-status corruption:** Every commit (even docs-only commit `424304df41`) triggers 5 failing deployments, making GitHub's combined commit status permanently `failure`.
- **Secret drift & accidental exposure:** Five separate projects risk conflicting `DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, and `ALLOWED_HOSTS` entries or stale preview URLs.
- **No evidence any duplicate serves real traffic:** All candidate hostnames return `HTTP 404`, and prior Stage 5G.2/5G.3 manifests already flagged `backend-sfh9`, `backend-xaka`, `backend-vgo6`, and `backend-p5gf` as duplicates.

## 5. Recommended Canonical Architecture (Proposed Change Plan — Requires Approval)

1. **Do NOT assume `backend` is configured properly without inspecting all 5 in Vercel Dashboard:** Check Project ID, Root Directory (`backend`), Framework (`Django`), assigned domains/aliases, and whether any env vars already exist on each project before deleting anything.
2. **Choose ONE canonical backend target:** Either retain the single clean Vercel project configured with Root Directory = `backend`, **or** host Django 5.1 + Celery/Redis workers on a persistent container/PaaS alongside managed PostgreSQL 16 + Redis 7 (recommended for long-running workers and DB pooling).
3. **Prefer same-site custom subdomains** (e.g., `app.<domain>` and `api.<domain>`) over separate `*.vercel.app` origins (Public Suffix List blocks cross-site `SameSite=Lax` refresh cookies; documented in `backend/docs/DEPLOYMENT_AND_OPERATIONS.md`).
4. **Disconnect/delete the 4 redundant projects only after explicit owner approval** and confirmation they hold no live domains or required env vars.

## 6. Known Limitations & Remaining Blockers

- Project IDs, build/install commands, Root Directory settings, env-var presence, and full Vercel build logs cannot be read without authenticated Vercel CLI (`vercel`) or dashboard access.
