# Product Walkthrough — LogBridge

This walkthrough maps every major route discovered in `src/app/router.tsx` to its actual purpose and environment boundary.

## 1. Environment A — Public Website (`PublicLayout`)
- **`/` (Landing Page):** Value proposition, workflow pipeline, Four Product Pillars, 6 canonical modules, conceptual architecture, 9-stage traceability chain, canonical framework registry, and honest capability status table.
- **`/security-demo`:** Public, isolated 14-step HyperShop Security Operations Demo (`SIMULATED LIVE`).
- **`/features`, `/how-it-works`, `/domains`, `/experts`, `/pricing`:** Marketing & taxonomy overview pages (linked via footer & mobile navigation).
- **`/dossier` & `/dossier/:phaseSlug`:** 4-Phase academic Business Dossier (71 components) + isolated Scenario Lab runner.
- **`/docs` & `/docs/:docId`:** In-app technical documentation viewer.
- **`/login`, `/signup`, `/register-organization`, `/experts/apply`:** Authentication & role-isolated onboarding routes.

## 2. Environment B — Organization Console (`OrganizationLayout`)
Guarded by `RequireOrgGuard`. Supports `Demo Sandbox` and `Live Backend API` modes depending on auth/org context.
- **Core Workspace:** `overview`, `monitoring` (`logs`, `alerts`, `observability`), `incidents` (`incidents/:incidentId`), `security-ops` (`Sim`), `expert-requests` (`sanitization`, `collaboration`), `knowledge-base`.
- **Organization Management:** `action-items`, `reliability`, `services`, `assets`, `technical-cases`, `dependencies`, `changes`, `teams`, `members`, `roles`.
- **Integrations & Policies:** `integrations`, `observability`, `slos`, `policies`, `compliance` *(GDPR nullable tri-state breach register, SoA, risks, RTPs, registry)*, `remediation` *(Tier 1–5, dry-run default)*, `onboarding`.
- **Administration:** `analytics` (`Demo`), `notifications`, `settings`, `billing` *(Usage & Governance 7/30/90d)*, `audit-logs`.

## 3. Environment C — Expert Workspace (`ExpertLayout`)
Guarded by `RequireExpertGuard`.
- `profile`, `skills`, `employment`, `credentials`, `opportunities`, `requests/:requestId`, `proposals`, `projects`, `collaboration/:projectId`, `messages`, `reports`, `reviews`, `earnings` *(simulated)*.

## 4. Environment D — Platform Admin (`PlatformAdminLayout`)
Guarded by `RequireAdminGuard`.
- `organizations`, `experts`, `marketplace`, `disputes`, `analytics`, `audit`, `support-access` *(time-limited, audited read-only consent banner)*, `config`, `observability`.
