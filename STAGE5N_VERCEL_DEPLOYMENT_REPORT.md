# LogBridge — Stage 5N Vercel Deployment Report

**Audit Timestamp (UTC):** `2026-12-30T11:52:42Z`–`2026-12-30T12:07:29Z`
**Evaluated Commit SHA:** `267d8134070b3e7340fe86305092d3c8e2338c4b` (`main`)
**Vercel CLI Access:** `MISSING` in sandbox (inspected via live HTTP probes, headless Chromium, and public GitHub commit statuses)

---

## 1. Frontend Deployment (`logbridge`) — `VERIFIED`

| Field | Observed Value |
| --- | --- |
| Project | `Vercel – logbridge` |
| Production Domain | `https://logbridge-six.vercel.app` |
| Commit Status on `267d813407` | `success` — `Deployment has completed` |
| Deployment Reference | `https://vercel.com/kianarahnamapour-7128/logbridge/BtVS5Ga5fysiU3tyCG4LhSU5M46o` |
| HTTP Response | `HTTP/2 200`, `server: Vercel`, `etag: "e85c4888afe16291048514b2f5158812"`, `last-modified: Wed, 30 Dec 2026 11:58:06 GMT` |
| SPA Rewrite (`/features`) | `HTTP/2 200` (`vercel.json` catch-all to `/index.html`) |
| Live Bundle Assets | `/assets/index-DTJlG4Je.js`, `/assets/createLucideIcon-C5irh514.js`, `/assets/index-pAPlA6Ex.css` |
| Stage 5M Features Live | Confirmed: `Plus Jakarta Sans` on EN, `Vazirmatn` on FA, `JetBrains Mono` on technical badges, `letter-spacing: 0` (`normal`), 4 audience entry paths, 6-platform comparison on `/features`, `DEMO_ONLY` commercial hypotheses on `/pricing`, 0 console errors |

---

## 2. Backend Deployments — `FAILED` (Critical Finding: 5 Duplicate Projects)

GitHub commit statuses for `267d813407`, `9831ec7986`, and `4aab9acf01` all show **five separate Vercel backend projects** linked to `kianarhnm/logbridge`, **every one failing** on push:

| Vercel Status Context | State on `267d813407` | Deployment Inspection ID |
| --- | --- | --- |
| `Vercel – backend` | `failure` | `dpl_ESKdNhEe9LnzcMQfa7z5Jdjxd8kH` |
| `Vercel – backend-vgo6` | `failure` | `dpl_3VkQPh5FwQhnpmdAA3vSoPx1BeTf` |
| `Vercel – backend-p5gf` | `failure` | `dpl_4L1EBbfMdv1Ce3Y8mcXvQW7K4N5V` |
| `Vercel – backend-sfh9` | `failure` | `dpl_FpK6e6e2ARMefRMsSG7oRCrLy8in` |
| `Vercel – backend-xaka` | `failure` | `dpl_8F8DFv1N88DALDQ8oCkXGWMv4wuQ` |

Probing `https://backend-kianarahnamapour-7128.vercel.app/` returned `HTTP/2 404` (`DEPLOYMENT_NOT_FOUND` class). Build logs require Vercel CLI login (`npx vercel inspect <id> --logs`), which is unavailable in this sandbox.

**Observed Configuration Cause:** `backend/config/settings/prod.py` enforces fail-closed environment checks for `DJANGO_SECRET_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`, `DATABASE_URL`, and `REDIS_URL` (previously observed as `DJANGO_SETTINGS_FAILED` when unset). Do not weaken these checks or commit real secrets.
