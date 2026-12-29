# Security Operations Demo (`HyperShop E-Commerce Cloud`)

**Status:** `Demonstration Only` (isolated synthetic Demo Sandbox — zero production database writes).

## Routes
- **Public Zero-Login Entry:** `/security-demo` (`PublicSecurityDemoPage` in `src/pages/organization/OrgSecurityOperationsPage.tsx`)
- **Organization Console Entry:** `/org/:orgSlug/security-ops` (`OrgSecurityOperationsPage`)
- **Landing Page CTA:** `Explore Security Operations Demo` (`src/pages/public/LandingPage.tsx`)

## Source Files & Tests
- Scenario Dataset: `src/data/socDemoScenarioData.ts`
- Regulatory Registry Data: `src/data/socRegulatoryRegistryData.ts`
- Deterministic Runner: `src/services/socDemoRunnerService.ts`
- UI Console: `src/pages/organization/OrgSecurityOperationsPage.tsx`
- Tests: `src/tests/stage5hSecurityOpsDemo.test.tsx`

## Fictional Enterprise Topology (7 Services)
| Service | Canonical Module | Tier | Owner | Dependencies |
|---|---|---|---|---|
| Customer Web Application | `software` | Tier 1 | Web Platform Team | API Gateway, Authentication Service |
| Authentication Service | `security` | Tier 1 | IAM & SecOps Team | Database Cluster, Cloud Infrastructure |
| API Gateway | `network` | Tier 1 | Edge & Network Team | Authentication Service, Payment Service |
| Payment Service | `software` | Tier 1 | Checkout Core Team | Database Cluster |
| Database Cluster | `database` | Tier 1 | Data Reliability Team | Cloud Infrastructure |
| Cloud Infrastructure | `infrastructure` | Tier 1 | SRE & Platform Team | None (root compute/hardware/backup) |
| Administrative Portal | `security` | Tier 2 | Governance & Ops Team | Authentication Service, API Gateway |

## Deterministic 14-Step Presenter Walkthrough
1. Unusual authentication activity (`EVT-HS-0001`, SOC L1)
2. Suspicious API access (`EVT-HS-0002`, SOC L1)
3. Abnormal database read pattern (`EVT-HS-0003`, escalated L1 → L2)
4. Deterministic alert raised (`ALT-HS-091`, rule `SEC-RULE-14`)
5. Related-event correlation across Auth/Gateway/DB (**correlation ≠ causation**)
6. Single `Incident` opened (`INC-2026-SOC-0412`, no parallel `SecurityIncident`)
7. `TechnicalCase` (`TC-HS-0412`) & sanitized immutable `EvidenceShare` (`EVS-HS-0412-V2`)
8. 7-stage policy evaluation across ISO 27001, ISO 27035, NIST SP 800-61 Rev. 3, GDPR, and unverified AFTA
9. Tier 3 containment recommended; Tier 5 destructive log wipe blocked unconditionally
10. Human approval & Separation-of-Duties gate (self-approval test denied; independent approval succeeds)
11. Authorized remediation simulation (`dry_run_completed`, live connectors disabled)
12. Independent post-action verification with SHA-256 baseline check
13. Incident resolution after closure gates pass
14. Immutable audit trail sealed & post-incident runbook archived

## Playback Controls
Presenters can **Play**, **Pause**, **Resume**, **Replay**, **Step Back**, **Step Forward**, **Jump to Any Step (1–14)**, and **Reset** deterministically. Every event displays `Event ID`, `Timestamp (UTC)`, `Source`, `Affected Service`, `Severity`, `Event Type`, `Processing State`, `Related Alert`, `Related Incident`, and **`SIMULATED LIVE`**.

## Non-Claims & Boundaries
- Never connects to production databases or live telemetry.
- Never silently falls back between Demo Sandbox and Live Backend.
- Never executes real firewall, EDR, IAM, SSH, or SQL mutations.
