# Stage 5K Visual Audit Report — LogBridge

**Audit Date:** 2026-12-30  
**Live URL Checked:** `https://logbridge-six.vercel.app`  
**Live Browser Screenshot Capture Status:** **`BLOCKED`** *(No Playwright/Chromium headless browser exists in this sandbox. HTTP/HTML inspection succeeded via `curl` (`HTTP/2 200`, Vercel edge `iad1`, HSTS enabled, matching `index.html` head & meta tags, serving compiled bundle `/assets/index-Bhk1qr8W.js` and `/assets/index-CSCiyKLv.css`). Zero fabricated screenshots are included.)*

---

## 1. Routes Inspected (Source Code & Live HTTP Baseline)
- **Live HTTP/HTML Baseline:** `GET https://logbridge-six.vercel.app` → `HTTP/2 200`, `strict-transport-security: max-age=63072000; includeSubDomains; preload`, `content-type: text/html; charset=utf-8`.
- **Source Code Audit (from `src/app/router.tsx`):**
  - Public: `/`, `/security-demo`, `/features`, `/how-it-works`, `/domains`, `/experts`, `/pricing`, `/dossier`, `/docs`, `/login`, `/signup`, `/register-organization`, `/experts/apply`.
  - Organization Console: `overview`, `monitoring`, `logs`, `alerts`, `observability`, `incidents`, `security-ops`, `compliance`, `remediation`, `billing` (Usage & Governance), `sanitization`, `technical-cases`, `collaboration`, `knowledge-base`, `services`, `assets`, `dependencies`, `changes`, `slos`, `policies`, `audit-logs`, `settings`.
  - Shared Primitives: `src/index.css`, `LogBridgeLogo.tsx`, `PublicLayout.tsx`, `OrganizationLayout.tsx`, `DataTable.tsx`, `Modal.tsx`, `FilterBar.tsx`, `PageHeader.tsx`.

---

## 2. Concrete Visual & Accessibility Defects Found and Fixed

| # | Area / File | Defect Found | Improvement Implemented (Code Diff Verified) |
|---|---|---|---|
| 1 | `src/components/common/LogBridgeLogo.tsx` | Right bracket SVG path typo (`M24 8H27V24H27` omitted bottom serif); decorative green dot beside wordmark; SVG lacked `aria-hidden="true"` | Fixed SVG path to `M24 8H27V24H24`, removed decorative dot, added `aria-hidden="true"`, cleaned tagline text |
| 2 | `src/layouts/PublicLayout.tsx` | Desktop header crowded with 9 nav links + auth buttons + theme/lang toggle (high risk of wrapping on 1024px–1280px); rounded green pill nav links; decorative footer badge pill; missing skip link & `aria-expanded` | Streamlined desktop header to 5 concise single-line links (`Features`, `How It Works`, `Security Demo`, `Business Dossier`, `Docs`), moved full route list cleanly to mobile drawer & footer, switched active nav to crisp underline indicator, added skip link + `aria-expanded` + `id="main-content"`, replaced footer pill with quiet unboxed metadata |
| 3 | `src/layouts/OrganizationLayout.tsx` | Decorative `ORG` pill beside sidebar logo; loud bordered mode pill next to org title; missing `aria-label` on Notifications/Help/Sign Out icon-only buttons; missing `aria-expanded` on collapsible groups; missing skip link | Removed decorative `ORG` pill, rendered workspace mode as clean inline `·` metadata, added `aria-label` on all icon-only buttons, `aria-expanded` on collapsible groups, `aria-label` on `<nav>`, `htmlFor` on org switcher, standardized `w-64` (256px) sidebar, added skip link & `id="main-content"` |
| 4 | `src/index.css` | Light-mode muted text contrast (`#66706A` on `#DDE1DC`) below crisp enterprise target; no global `:focus-visible` ring rule | Refined light/dark neutral tokens (`--bg-app: #F1F4F2`, `--bg-card: #FFFFFF`, `--text-muted: #56625B`, dark `--bg-app: #111312`), added global `:focus-visible` emerald outline preserving `prefers-reduced-motion` |
| 5 | `src/components/ui/DataTable.tsx` | Clickable `<tr>` rows lacked `tabIndex={0}` and `Enter`/`Space` keyboard handlers; missing `scope="col"` on `<th>` | Added keyboard activation, focus-visible ring, `scope="col"`, `tabular-nums`, and restrained hairline card surface |
| 6 | `src/components/ui/Modal.tsx` | Dialog lacked `Escape` key dismissal and `aria-labelledby` linked to heading | Added `Escape` key listener, `useId()` `aria-labelledby`, `type="button"` on close button |
| 7 | `src/components/ui/FilterBar.tsx` | Search input used `type="text"` without `aria-label` | Switched to `type="search"`, added `aria-label`, `aria-hidden` on decorative icon |
| 8 | `src/components/ui/PageHeader.tsx` | All-caps shouting eyebrow micro-label | Switched to clean sentence-case kicker and balanced heading weight |
| 9 | `src/pages/public/LandingPage.tsx` | Missing explicit Four Product Pillars overview and full 9-stage regulatory traceability chain | Added Four Product Pillars (`Monitor & Collect`, `Analyze & Manage`, `Protect & Collaborate`, `Connect & Resolve`) with honest status tags, plus full 9-stage traceability strip (`Framework → Requirement → Control → Organization Policy → Incident → Action → Evidence → Verification → Audit`) while preserving all existing CTAs |
| 10 | `src/pages/organization/OrgSecurityOperationsPage.tsx` | Clickable Event Explorer rows lacked keyboard selection; 14-step strip lacked `aria-pressed`; Policy tab showed 7-stage label | Added `tabIndex={0}`, `aria-selected`, `Enter`/`Space` handler, `aria-pressed` on 14-step strip, and full 9-stage traceability label |

---

## 3. Before / After Evidence & Remaining Browser QA
- **Code-level & Automated Verification:** Verified via `tsc --noEmit` (0 errors), `vite build` (success), `npm test` (12/12), and full Vitest suite (**39/39 files, 203/203 tests passed**).
- **Rendered Screenshot Capture:** **`BLOCKED`** externally because no Chromium/Playwright binary exists in this workspace. Run external Playwright desktop (`1440×900`) and mobile (`390×844`) captures across `/`, `/security-demo`, `/login`, `/org/:slug/overview`, `/org/:slug/security-ops`, `/org/:slug/compliance`, `/org/:slug/billing`, and `/org/:slug/incidents` after deploying the Stage 5K branch.
- **Accessibility Claim Boundary:** Targeted WCAG 2.2 AA patterns (contrast tokens, skip links, focus-visible rings, keyboard rows, Escape modal close, ARIA labels/expanded/pressed, `tabular-nums`, `prefers-reduced-motion`) were implemented; **no full accessibility certification is claimed** without an external assistive-technology & axe/Playwright audit.
