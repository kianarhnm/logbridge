# LogBridge — Stage 5L Browser QA Report

**Date:** `2026-12-30`  
**Live Target Tested:** `https://logbridge-six.vercel.app` (HTTP/2 200, Vercel `iad1`, HSTS enabled, live bundle `/assets/index-DV69IfAj.js`)  
**Browser Engine:** Chromium Headless Shell via `/usr/local/bin/playwright-cli` (`/ms-playwright/chromium_headless_shell-1247/chrome-headless-shell-linux64/chrome-headless-shell`)  
**Local Fix Re-Verification:** Built `dist/` served over localhost (`127.0.0.1`) and re-checked in Chromium Headless Shell after Stage 5L fixes.  
**Correction to Stage 5K Report:** Stage 5K stated Playwright/Chromium was unavailable in this sandbox. Stage 5L located `/usr/local/bin/playwright-cli` and Chromium headless shell and executed real rendered Browser QA across desktop, laptop, tablet, and mobile viewports.

---

## 1. Environment & Compositor Observation

- Under default animation settings, `playwright-cli screenshot` timed out waiting for the compositor on the continuously animated hero SVG (`HeroPipelineAnimation`).
- Emulating `prefers-reduced-motion: reduce` caused `HeroPipelineAnimation` to enter static mode automatically (`button` disabled with `aria-pressed="true"`, label `Static (Reduced Motion)` / `حالت ایستا (کاهش حرکت)`), confirming accessibility compliance with reduced-motion preferences and enabling clean PNG screenshot capture.
- Console check against `https://logbridge-six.vercel.app`: **`Total messages: 0 (Errors: 0, Warnings: 0)`**.

---

## 2. Pages & Viewports Tested

| Route | Mode / Locale | Viewports | Overflow Result | Screenshot(s) |
|---|---|---|---|---|
| `/` | Live Vercel · FA (RTL) | `1440×900` | `false` (`1440 / 1440`) | `qa-screenshots/stage5l/test-reduced.png`, `qa-screenshots/stage5l/landing-desktop-1440-fa.png` |
| `/` | Live Vercel · EN (LTR) | `1440×900`, `1280×720`, `768×1024`, `390×844` | `1440`: `false` · `1280`: `false` · **`768`: `true` (`975 / 768`, `+207px`)** · `390`: `false` | `landing-desktop-1440-en.png`, `landing-desktop-1440-en-full.png`, `landing-laptop-1280-en.png`, `landing-tablet-768-en.png`, `landing-mobile-390-en.png` |
| `/security-demo` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `security-demo-1440.png`, `security-demo-390.png` |
| `/features` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `features-1440.png`, `features-390.png` |
| `/docs` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `docs-1440.png`, `docs-390.png` |
| `/dossier` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `dossier-1440.png`, `dossier-390.png` |
| `/login` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `login-1440.png`, `login-390.png` |
| `/signup` | Live Vercel · EN (LTR) | `1440×900`, `768×1024`, `390×844` | `false` | `signup-1440.png`, `signup-390.png` |
| `/org/hypershop/overview` | Demo Persona (`Amirhossein Kiani`) · Light & Dark | `1440×900`, `390×844` | `false` | `org-entry-1440.png`, `org-overview-1440-dark.png`, `org-overview-390.png` |
| `/org/hypershop/incidents` | Demo Persona · Live mode default | `1440×900` | `false` | `org-incidents-1440.png` |
| `/org/hypershop/security-ops` | Demo Persona · Simulated Live | `1440×900` | `false` | `org-security-ops-1440.png` |
| `/org/hypershop/compliance` | Demo Persona · Read-only registry | `1440×900` | `false` | `org-compliance-1440.png` |
| `/org/hypershop/sanitization` | Demo Persona · Demo Sandbox | `1440×900` | `false` | `org-sanitization-1440.png` |
| `/` (Local Fixed `dist/`) | FA (RTL) & EN (LTR) | `1440×900`, `768×1024` | **`false` across all tested sizes (`768 / 768`)** | `fixed-landing-1440-fa.png`, `fixed-landing-768-fa.png`, `fixed-landing-1440-en.png` |

*(All screenshot files are stored under `qa-screenshots/stage5l/`.)*

---

## 3. Defects Found & Resolution Status

| # | Severity | Surface | Defect Observed (Real Browser Evidence) | Fix Applied | Re-Verification |
|---|---|---|---|---|---|
| 1 | **P1 (Brand / RTL)** | `LogBridgeLogo` on `/` (FA RTL) | `test-reduced.png`: flex row reversed under `dir="rtl"`, rendering **`BridgeLog`** instead of **`LogBridge`**. | Added `dir="ltr"` on the wordmark container in `src/components/common/LogBridgeLogo.tsx`. | **FIXED** — confirmed visually in `fixed-landing-1440-fa.png` & `fixed-landing-768-fa.png` (`LogBridge`). |
| 2 | **P1 (Responsive)** | `/` bottom CTA strip at `768×1024` | Live DOM probe measured `scrollW: 975` vs `innerW: 768` (`+207px` horizontal overflow) due to `md:flex-row` + `shrink-0` on the 4-button CTA container (`LandingPage.tsx:500`). | Changed wrapper to `flex-col lg:flex-row lg:items-center` with `min-w-0` and removed `shrink-0` from the CTA button row in `src/pages/public/LandingPage.tsx`. | **FIXED** — local `dist/` check returned `{"vp":"768x1024-en","innerW":768,"scrollW":768,"overflow":false}`. |
| 3 | **P2 (Visual)** | Hero pipeline card `05` (`HeroPipelineAnimation.tsx`) | `landing-desktop-1440-en.png` & `landing-tablet-768-en.png`: translucent `bg-amber-500/12` on active card `05` let the orange SVG flow rail pass visibly behind the `"Human Review &"` / `"تأیید انسانی و"` title text. | Added `z-10` on the card grid and opaque tinted backgrounds (`bg-amber-50 dark:bg-[#2e2414]`, `bg-sky-50 dark:bg-[#142533]`, `bg-emerald-50 dark:bg-[#122b23]`) in `src/components/explanation/HeroPipelineAnimation.tsx`. | **FIXED** — confirmed visually in `fixed-landing-1440-fa.png` & `fixed-landing-768-fa.png`. |
| 4 | **P2 (Content Consistency)** | `/` capability table & `POLICY_ENGINE_EVALUATION_SPEC.md` | Live `/` table displayed `"Policy Engine (7-Stage Traceability & Fail-Closed)"` directly beneath `"Inspect 9-Stage Traceability →"`. | Clarified `src/data/socRegulatoryRegistryData.ts` to `'Policy Engine (Fail-Closed · 7-Stage Core Chain → 9-Stage Lifecycle)'` and aligned `POLICY_ENGINE_EVALUATION_SPEC.md` heading to explain how the 7-key backend dict extends with **Verification** and **Audit** into the 9-stage lifecycle. | **FIXED** — confirmed in `dist/assets/index-E1Co0JCv.js` and `POLICY_ENGINE_EVALUATION_SPEC.md`. |
| 5 | **P3 (Polish)** | `/features` card 04 | `features-1440.png` showed ASCII `"Scoped Collaboration -> Knowledge Base"` instead of typographic arrow. | Replaced `->` with `→` in `src/pages/public/MarketingPages.tsx`. | **FIXED** — compiled cleanly into `dist/`. |
| 6 | **P3 (Observation — Intentional Invariant)** | `/org/hypershop/incidents` | `org-incidents-1440.png`: sidebar badge showed `Incidents 3` (Demo Sandbox store) while page defaulted to `Live Backend API` (`Total incidents: 0`). | **Not altered** — existing integration tests enforce strict fail-closed Live default with zero silent Demo Sandbox substitution. Documented as a UX clarity note (switch toggle to `Demo Sandbox` to view seeded incidents). | **PRESERVED** (invariant verified). |

---

## 4. Lazy Chunk Verification (`UNASSESSED` GDPR Tri-State)

- Live main bundle grep (`/assets/index-DV69IfAj.js`) showed `0` hits for `'UNASSESSED'` because `OrgCompliancePage` is code-split.
- Verified in fresh Stage 5L build: `dist/assets/OrgCompliancePage-DlTrI3q9.js` contains the tri-state `'UNASSESSED'` rendering logic (`is_personal_data_breach === null ? "UNASSESSED" : ...`).

---

## 5. Remaining Browser QA Limitations

- Fixes `#1`–`#5` are verified in local built `dist/` and **not yet deployed** to `https://logbridge-six.vercel.app` (no Git push/Vercel deploy executed in this stage).
- Authenticated **Live Backend API** mode (with real PostgreSQL 16 data, non-demo JWT cookies, GDPR Breach Register mutation persistence) was **not** tested in the browser due to absence of backend credentials/environment in this sandbox.
