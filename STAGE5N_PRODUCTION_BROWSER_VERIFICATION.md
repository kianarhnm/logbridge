# LogBridge — Stage 5N Production Browser Verification

**Audit Timestamp (UTC):** `2026-12-30T11:55:56Z`–`2026-12-30T12:07:29Z`
**Browser Engine:** Real headless Chromium via `/usr/local/bin/playwright-cli` (`0.1.22`)
**Live Production URL:** `https://logbridge-six.vercel.app` (matches commit `267d8134070b3e7340fe86305092d3c8e2338c4b`)
**Status:** `VERIFIED_WITH_LIMITATIONS` (all DOM/typography/layout/console/route checks passed on both production and local `dist/`; landing screenshot capture timed out waiting for continuous animation/font idle while `/features` and `/pricing` production screenshots were captured and visually inspected)

---

## 1. Live Production HTTP & Font Check

- `GET https://logbridge-six.vercel.app` → `HTTP/2 200`, `server: Vercel`, `etag: "e85c4888afe16291048514b2f5158812"`, `last-modified: Wed, 30 Dec 2026 11:58:06 GMT` (earlier `11:52:42 GMT` on first probe right after push).
- `GET https://logbridge-six.vercel.app/features` → `HTTP/2 200` (SPA rewrite active).
- Live HTML loads `Plus Jakarta Sans`, `Vazirmatn`, and `JetBrains Mono` from Google Fonts and serves `assets/index-DTJlG4Je.js` + `assets/index-pAPlA6Ex.css`. *(Local `dist/` built with npm/node produces `index-mSAKraRx.js` + `index-DOSsjgWU.css` from identical source.)*

---

## 2. Five-Viewport Responsive & Typography Matrix (Live Production)

| Target & Locale | Viewport | `scrollW / innerW` | Overflow | Nav Overflow | Body Font | `h1` Font | Code Font | Body `letter-spacing` | Broken `<img>` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PROD FA (`rtl`) | `1440×900` | `1440 / 1440` | `false` | `false` | `Vazirmatn` | `Vazirmatn` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD FA (`rtl`) | `768×1024` | `768 / 768` | `false` | `false` | `Vazirmatn` | `Vazirmatn` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD FA (`rtl`) | `390×844` | `390 / 390` | `false` | `false` | `Vazirmatn` | `Vazirmatn` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD EN (`ltr`) | `1440×900` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD EN (`ltr`) | `1280×720` | `1280 / 1280` | `false` | `false` | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD EN (`ltr`) | `1024×768` | `1024 / 1024` | `false` | `false` | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD EN (`ltr`) | `768×1024` | `768 / 768` | `false` | `false` | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `JetBrains Mono` | `normal` (`0`) | `0` |
| PROD EN (`ltr`) | `390×844` | `390 / 390` | `false` | `false` | `Plus Jakarta Sans` | `Plus Jakarta Sans` | `JetBrains Mono` | `normal` (`0`) | `0` |

**Local `dist/` re-verification (post final CSS edit):**
- FA (`rtl`) `1440×900`, `768×1024`, `390×844`: `ovf: false`, `navOvf: false`, `Vazirmatn` / `JetBrains Mono`, `bodyLS: normal`, `imgsBroken: 0`.
- EN (`ltr`) `1440×900`, `1280×720`, `1024×768`, `768×1024`, `390×844`: `ovf: false`, `navOvf: false`, `Plus Jakarta Sans` / `JetBrains Mono`, `bodyLS: normal`, `imgsBroken: 0`.
- *(Note: On local `dist/`, the subsequent `document.fonts.ready` `eval` timed out after 45s following the 8 viewport checks, so route checks were verified directly on production below.)*

---

## 3. Production Route, Audience Content & Console Checks (`1440×900` EN)

| Route | `scrollW / innerW` | Overflow | Nav Overflow | Body Font | `imgsBroken` | Key Content Check |
| --- | --- | --- | --- | --- | --- | --- |
| `/` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | Positioning line present; all 4 audience signals (`Executive`, `DevOps/SRE/SOC`, `Academic`, `Investor`) present in FA & EN |
| `/features` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | Standardized Capability Specifications present; all 6 platforms (`Sentry`, `Datadog`, `Better Stack`, `PagerDuty`, `Upwork`, `Freelancer.com`) present |
| `/pricing` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | Commercial Hypotheses label, `DEMO_ONLY`, and `PLANNED` all present |
| `/security-demo` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | `h1`: "Security Operations & Regulatory Governance" |
| `/docs` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | `h1`: "LogBridge Documentation & Architecture Center" |
| `/dossier` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | `h1`: "LogBridge Business Dossier & Assessment Hub" |
| `/org/hypershop/security-ops` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | Rendered cleanly |
| `/org/hypershop/compliance` | `1440 / 1440` | `false` | `false` | `Plus Jakarta Sans` | `0` | Rendered cleanly |

**Production Console:** `Total messages: 0 (Errors: 0, Warnings: 0)`.

---

## 4. Saved & Visually Inspected Production Screenshots

- `qa-screenshots/stage5n/prod/features-1440.png` (`111,938` bytes) — **Visually inspected**: crisp `Plus Jakarta Sans` hierarchy, balanced 2×2 cards, readable body spacing, monospace `VERIFIED_WITH_LIMITATIONS` badges, clean top navigation.
- `qa-screenshots/stage5n/prod/pricing-1440.png` (`104,799` bytes) — **Visually inspected**: explicit `COMMERCIAL HYPOTHESES · DEMO_ONLY` header and warning banner, 3 clean tiers with monospace pricing, balanced multi-column footer visible.
- **Limitation:** `playwright-cli screenshot` on `/` timed out (`20000ms`, `waiting for fonts to load...`) due to the continuous SVG animation / font idle check in headless Chromium; prior Stage 5M local polished landing captures remain saved in `qa-screenshots/stage5m/`.
