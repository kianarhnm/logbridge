# AI Usage and Development Disclosure — LogBridge

> **Companion file:** Preserves and extends [`AI_DISCLOSURE.md`](./AI_DISCLOSURE.md) (University of Yazd E-Commerce Course disclosure).  
> **Integrity Rule:** Exact model names, versions, usage dates, and subscription tiers are recorded **only where verifiable from workspace artifacts or active session metadata**. Unverifiable historical details are explicitly marked **`NOT VERIFIED`**.

---

## 1. Google AI Studio (Primary Workspace Development Environment)

| Attribute | Recorded Value | Verification Status |
|---|---|---|
| Provider | Google | `VERIFIED` (active workspace metadata) |
| Product | Google AI Studio Build (in-workspace coding agent) | `VERIFIED` |
| Active Model Identifier (Stage 5K) | `models/gemini-helium` | `VERIFIED` (provided in Stage 5K session metadata, `2026-12-30`) |
| Earlier Session Model Identifiers (Stages L0–5J) | Not recorded inside repository files | **`NOT VERIFIED`** — confirm from personal AI Studio history |
| Usage Period | Observed artifacts span `2026-12-27` through `2026-12-30`; earlier L0–L8 dates outside workspace logs | `PARTIAL` (`2026-12-27`–`2026-12-30` observed; earlier dates **`NOT VERIFIED`**) |
| Access Tier (Free vs Paid) | Not visible to repository/workspace agent | **`NOT VERIFIED`** — owner must confirm billing tier |

### Tasks Assisted in Google AI Studio
- **Codebase auditing & static inspection:** Cross-app Django/DRF model checks, React/TypeScript contract audits, security invariants, dependency auditing (`bun audit`).
- **Implementation & bug fixing:** FIPS 180-4 SHA-256 sanitization digests, fail-closed publish gates, three-state Policy Engine (`MET`/`NOT_MET`/`INSUFFICIENT_DATA`), nullable tri-state GDPR breach model (`True`/`False`/`None`), `ws` dependency upgrade (`8.22.2` → `8.23.4`), `HyperShop` 14-step Security Operations Demo, and Stage 5K visual/accessibility refinements.
- **Testing & regression verification:** Vitest suites (`39` files), `npm test` (`12` checkpoints), `tsc --noEmit`, `vite build`, Python `compileall`, and pure-Python `unittest` suites.
- **CI workflow & documentation drafting:** GitHub Actions workflows (`.github/workflows/frontend-ci.yml`, `backend-postgres-ci.yml`, `generate-django-migrations.yml`), Stage 5H–5K reports, competitive research synthesis, and project dossier.

---

## 2. ChatGPT (External Planning & Advisory Tool)

| Attribute | Recorded Value | Verification Status |
|---|---|---|
| Provider | OpenAI | Reported by project owner |
| Product | ChatGPT | Reported by project owner (external to this repository) |
| Exact Model Names & Versions | No session transcripts or model logs stored inside this repository | **`NOT VERIFIED`** — do not assume current model was used historically |
| Access Tier (Free vs Paid) | Not visible inside workspace | **`NOT VERIFIED`** |

### Reported Advisory Roles (External — Confirm Against Personal Chat History)
- Product architecture discussions and modular-monolith boundary framing.
- Requirements analysis, prompt engineering, and structured Stage 5C–5K execution framing.
- Security governance and regulatory reasoning (ISO/IEC 27001/27035, NIST SP 800-61r3, GDPR, Iranian AFTA caution).
- Code-review / debugging guidance, competitive analysis planning, and documentation structure.

---

## 3. Human Responsibility & Acceptance Boundary
AI-assisted development **does not transfer accountability**. The human project owner (`kianarhnm` / submitting student) retains sole responsibility for:
- Final architecture and technology decisions.
- Reviewing, editing, accepting, or rejecting every AI-generated code or documentation diff.
- Security audits, threat modeling, and secret/credential management.
- Regulatory interpretation, legal filings (e.g., GDPR Art. 33/34), and formal compliance claims.
- External infrastructure execution (GitHub commits/PRs, Django 5.1 PostgreSQL 16 migrations, Ruff, Vercel env vars).
- Academic integrity disclosure and oral defense.

**Important:** No claim is made that AI autonomously designed, verified, deployed, or certified LogBridge.

---

## 4. Verification Status of External Claims
- Live historical `.git` commits, author timestamps, and earlier AI chat transcripts are **unavailable in this sandbox** (`.git` directory is absent).
- Owner sign-off checklist (complete before academic or stakeholder submission):
  - `[ ]` Confirm exact Google AI Studio model(s) used for Stages L0–5J.
  - `[ ]` Confirm ChatGPT model(s) and subscription tier(s) used externally.
  - `[ ]` Confirm student/author full name(s), ID(s), and course submission date.
  - `[ ]` Review all AI-generated code, tests, docs, and Stage 5K visual diffs prior to pushing to GitHub.
