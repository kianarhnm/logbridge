# LogBridge — Stage 5M Browser QA Report

**Date:** `2026-12-30`  
**Browser Engine:** Chromium Headless Shell via `/usr/local/bin/playwright-cli`  
**Targets Checked:**
1. **Production (`https://logbridge-six.vercel.app`)** — audited live font loading (`document.fonts` + `getComputedStyle`) and `1024×768` overflow. *(Note: Stage 5L & 5M edits are NOT yet deployed to Vercel.)*
2. **Local Built `dist/` (`127.0.0.1`)** — verified Stage 5M typography, layout, all 5 viewports, `/features`, `/pricing`, and word-spacing polish.

---

## 1. Live Production vs. Stage 5M Local `dist/` Comparison

| Check | Live Vercel (`2026-12-30`) | Stage 5M Local `dist/` (`2026-12-30`) |
|---|---|---|
| EN (`ltr`) `loadedFonts` | `["JetBrains Mono", "Vazirmatn"]` (**`Plus Jakarta Sans` missing!**) | **`["JetBrains Mono", "Plus Jakarta Sans", "Vazirmatn"]`** |
| EN (`ltr`) `h1` / `body` computed font | `Vazirmatn, "Plus Jakarta Sans", ...` | **`"Plus Jakarta Sans", Vazirmatn, ...`** |
| FA (`rtl`) `h1` / `body` computed font | `Vazirmatn, "Plus Jakarta Sans", ...` | **`Vazirmatn, "Plus Jakarta Sans", ...`** |
| Technical badge `.bidi-code` font | N/A (not used before 5M) | **`"JetBrains Mono", ui-monospace, ...`** |
| `1440×900` `/` overflow | `false` (`1440 / 1440`) | **`false` (`1440 / 1440`)** |
| `1280×720` `/` overflow | `false` (`1280 / 1280`) | **`false` (`1280 / 1280`)** |
| `1024×768` `/` overflow | `false` (`1024 / 1024`) | **`false` (`1024 / 1024`)** |
| `768×1024` `/` overflow | `true` (`975 / 768`, `+207px`, fixed in 5L local) | **`false` (`768 / 768`)** |
| `390×844` `/` overflow | `false` (`390 / 390`) | **`false` (`390 / 390`)** |
| `/features` overflow (`1440`) | `false` | **`false`** (includes 6 competitors: Sentry, Datadog, Better Stack, PagerDuty, Upwork, Freelancer.com) |
| `/pricing` overflow (`1440`) | `false` | **`false`** (displays `Commercial Hypotheses`) |
| Browser console errors/warnings | `0` errors, `0` warnings | **`0` errors, `0` warnings** |

---

## 2. Visual Defect Caught & Fixed During Stage 5M QA

- **Defect:** After switching EN (`ltr`) to `Plus Jakarta Sans`, inspecting `landing-1440-en.png` and `features-1440-en-full.png` revealed slightly tight word spacing in body/table text caused by `letter-spacing: -0.005em` on `[dir="ltr"] body`.
- **Fix:** Set `letter-spacing: 0` and `line-height: 1.62` on `[dir="ltr"] body`, and softened `[dir="ltr"] h1, h2` tracking to `-0.015em` in `src/index.css`.
- **Re-Verification:** Rebuilt (`vite build` + `tsc --noEmit`) and captured `landing-1440-en-polished.png` and `features-1440-en-polished.png`.

---

## 3. Screenshots Captured (`qa-screenshots/stage5m/`)

- `landing-1440-fa.png` (Vazirmatn RTL + `LogBridge` wordmark + positioning line)
- `landing-1440-en.png` & `landing-1440-en-full.png` (Plus Jakarta Sans LTR + 4 audience entry paths + canonical 6-label status badges)
- `landing-768-en.png` & `landing-390-en.png` (responsive tablet & mobile, zero overflow)
- `features-1440-en-full.png` (standardized capability spec matrix + 6-competitor table)
- `pricing-1440-en.png` (commercial hypotheses & `DEMO_ONLY` disclosure)
- `landing-1440-en-polished.png` & `features-1440-en-polished.png` (post letter-spacing refinement)

*(Production deployment note: Stage 5L & 5M fixes are verified on local `dist/` and are **NOT yet live** on `https://logbridge-six.vercel.app`.)*
