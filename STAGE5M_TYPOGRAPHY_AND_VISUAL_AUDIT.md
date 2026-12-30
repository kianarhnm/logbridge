# LogBridge — Stage 5M Typography and Visual Audit

**Date:** `2026-12-30`  
**Live Production Audited:** `https://logbridge-six.vercel.app`  
**Local Built App Audited:** `dist/` served on `127.0.0.1` via Chromium Headless Shell (`/usr/local/bin/playwright-cli`).

---

## 1. Smoking-Gun Root Cause Found on Live Production

Before Stage 5M, `src/index.css` declared:
```css
--font-sans: 'Vazirmatn', 'Plus Jakarta Sans', system-ui, -apple-system, sans-serif;
```
Because `Vazirmatn` includes Latin glyphs, Chromium resolved English text with `Vazirmatn` and **never loaded `Plus Jakarta Sans`**.

**Empirical Chromium Proof (`document.fonts` & `getComputedStyle`):**

| Environment / Locale | `loadedFonts` | Computed `h1` & `body` `fontFamily` |
|---|---|---|
| **Live Vercel · FA (`rtl`)** | `["JetBrains Mono", "Vazirmatn"]` | `Vazirmatn, "Plus Jakarta Sans", ...` |
| **Live Vercel · EN (`ltr`)** | `["JetBrains Mono", "Vazirmatn"]` *(Plus Jakarta Sans skipped!)* | `Vazirmatn, "Plus Jakarta Sans", ...` |
| **Stage 5M Local `dist/` · FA (`rtl`)** | `["JetBrains Mono", "Plus Jakarta Sans", "Vazirmatn"]` | `Vazirmatn, "Plus Jakarta Sans", ...` |
| **Stage 5M Local `dist/` · EN (`ltr`)** | `["JetBrains Mono", "Plus Jakarta Sans", "Vazirmatn"]` | `"Plus Jakarta Sans", Vazirmatn, ...` |
| **Stage 5M `.bidi-code` tokens** | `JetBrains Mono` active | `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace` |

---

## 2. Canonical Language-Aware Typography Specification (`src/index.css`)

- **Persian / RTL (`html[lang="fa"]`, `html[dir="rtl"]`):**
  - Primary sans: `'Vazirmatn', 'Plus Jakarta Sans', system-ui, -apple-system, sans-serif`
  - Body line-height: `1.78`, letter-spacing: `0`
  - H1/H2 line-height: `1.38`, letter-spacing: `0`
- **English / LTR (`html[lang="en"]`, `html[dir="ltr"]`):**
  - Primary sans: `'Plus Jakarta Sans', 'Vazirmatn', system-ui, -apple-system, sans-serif`
  - Body line-height: `1.62`, letter-spacing: `0` *(negative `-0.005em` body tracking removed after visual screenshot QA revealed tight word spacing in Chromium)*
  - H1/H2 line-height: `1.22`, letter-spacing: `-0.015em`
- **Technical / Code / IDs / Hashes / Timestamps:**
  - `--lb-font-mono: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace`
  - `.bidi-tech`: isolates Latin brand/product names inside RTL prose (`unicode-bidi: isolate; direction: ltr; font-size: 0.94em`)
  - `.bidi-code`: isolates technical tokens/status enums inside prose (`font-family: var(--lb-font-mono); font-size: 0.88em`)

### Typography Scale Tokens
| Token | Value | Primary Use |
|---|---|---|
| `--type-display` | `clamp(2.125rem, 3.6vw, 2.75rem)` | Hero display headlines |
| `--type-h1` | `clamp(1.75rem, 2.6vw, 2.25rem)` | Page headers |
| `--type-h2` | `clamp(1.375rem, 1.8vw, 1.75rem)` | Section headings |
| `--type-h3` | `1.0625rem` (`17px`) | Card / subsection headings |
| `--type-body-lg` | `1.0625rem` (`17px`) | Hero lead / positioning line |
| `--type-body` | `0.9375rem` (`15px`) | Default body prose (`max-width: 68ch` via `.editorial-prose`) |
| `--type-body-sm` | `0.875rem` (`14px`) | Feature cards, tables, descriptions |
| `--type-label` | `0.75rem` (`12px`) | Eyebrows, form labels, nav links |
| `--type-caption` | `0.75rem` (`12px`) | Helper/boundary notes |
| `--type-code` | `0.8125rem` (`13px`) | IDs, digests, paths, timestamps |

---

## 3. Contrast, Motion & Visual Polish Audit

- **Brand identity preserved:** `#0F7F56` / `#169B6A` emerald accent, `#F1F4F2` / `#FFFFFF` light palette, `#111312` / `#1A1E1C` dark palette.
- **WCAG 2.2 AA Contrast checks:** Primary/muted text pairs (`#56625B` on `#FFFFFF`, `#909B95` on `#1A1E1C`) exceed 4.5:1 AA thresholds; `:focus-visible` outline uses `2px solid var(--color-primary-green)`.
- **Reduced motion:** Emulating `prefers-reduced-motion: reduce` switches `HeroPipelineAnimation` to static mode automatically and disables animations via CSS media query.
- **Visual refinements verified in Stage 5M:**
  - Removed tight `-0.005em` body letter-spacing in LTR after inspecting `landing-1440-en.png` and `features-1440-en-full.png`.
  - Upgraded feature/capability/workflow card prose away from cramped `text-xs` to readable `13.5px`–`15px`.
  - Retained Stage 5L fixes (`dir="ltr"` on `LogBridgeLogo` wordmark in RTL, opaque active hero pipeline cards above SVG rail, zero horizontal overflow at `768×1024`).
