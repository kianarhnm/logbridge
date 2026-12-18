# Change Impact Analysis (`apps.changes`)

## 1. Overview & Architectural Reuse

**Change Impact Analysis** is a modular Django + React vertical slice that tracks operational changes (deployments, releases, configuration edits, infrastructure updates, database migrations, network modifications, security policy updates, and scheduled maintenance) and evaluates their **deterministic, non-causal** association with downstream and direct operational signals.

It reuses existing LogBridge modules rather than duplicating models or telemetry pipelines:

| Existing Module | Reused Component | Role in Change Impact Analysis |
| --- | --- | --- |
| `apps.services` | `Service`, `Environment`, `ServiceDependency` | Multi-service + optional environment target relationships and active dependency traversal (BFS). |
| `apps.services.dependency_engine` | `compute_services_health_map` | RBAC-scoped own-health snapshot per visible direct, dependent, and upstream service node. |
| `apps.telemetry.observability` | `_compute_golden_signals_for_env_scope`, `_build_permitted_scope_q` | Baseline vs. post-change Golden Signals (error rate, P95 latency, traffic) and SQL-level RBAC scoping. |
| `apps.alerts` | `Alert` | Post-change alert detection across direct and downstream dependent services. |
| `apps.incidents` | `Incident`, `IncidentTimelineEvent` | Window-overlapping incident detection, explicit link/unlink persistence, and `CORRELATION_UPDATED` timeline auditing. |
| `apps.slos` | `ServiceLevelObjective`, `SLOEvaluationSnapshot`, `ensure_utc_aware` | Baseline vs. post-change SLO status and error-budget consumption deltas; UTC normalization. |
| `apps.rbac` | `has_permission`, `ResourceAccessPolicy`, `record_authorization_audit` | Per-`(Service, Environment)` enforcement, restricted-environment isolation, and `SUCCESS` / `DENIED` audit logging. |
| `apps.core` | `StandardResultsSetPagination` | Consistent paginated registry and analysis snapshot endpoints. |

---

## 2. Database Schema & Migration (`apps.changes`)

Migration: `backend/apps/changes/migrations/0001_initial.py` (Django 5.1, `initial = True`).
Dependencies:
- `("incidents", "0003_phase4_3_incident_intelligence_and_reviews")`
- `("organizations", "0001_initial")`
- `("services", "0002_service_dependency_mapping_and_history")`
- `settings.AUTH_USER_MODEL`

Registered in `backend/scripts/verify_postgres_schema.py` (totals updated to `69` tables, `174` constraints, and `70` indexes including Phase 4.8 migration `0002_phase4_8_change_ingestion`).

### Tables (4)
1. **`changes_change_event`** (`ChangeEvent`): Core operational change record with 8 `change_type` values (`deployment`, `release`, `configuration`, `infrastructure`, `database_migration`, `network`, `security_policy`, `maintenance`), 6 `status` values (`planned`, `in_progress`, `completed`, `rolled_back`, `failed`, `cancelled`), optional `environment_type`, UTC timestamps (`started_at`, `completed_at`, `rolled_back_at`), initiator membership / external `initiator_label`, `release_identifier`, `rollback_plan`, `rollback_reference`, sanitized `metadata` (capped at 32 keys), and `created_by` / `updated_by`.
2. **`changes_change_event_service`** (`ChangeEventService`): Join table linking a `ChangeEvent` to one or more `(service, environment?)` targets in the same organization.
3. **`changes_change_incident_link`** (`ChangeIncidentLink`): Explicit operator-maintained association between a `ChangeEvent` and an `Incident` with `relationship_label` (`AssociationLevel`), `rationale`, and `linked_by`.
4. **`changes_impact_analysis`** (`ChangeImpactAnalysis`): Retained historical analysis snapshot capturing `baseline_window_minutes`, `post_window_minutes`, UTC window bounds, `association_level`, `confidence_score`, `summary`, `has_sufficient_telemetry`, summary counts, and full `result_payload` JSON.

### Constraints (13) & Indexes (8)
- **Check constraints**: `chk_chg_event_valid_type`, `chk_chg_event_valid_status`, `chk_chg_event_valid_env_type`, `chk_chg_event_completed_after_start`, `chk_chg_event_rollback_after_start`, `chk_chg_inc_valid_label`, `chk_chg_ana_valid_level`, `chk_chg_ana_conf_bounds`, `chk_chg_ana_window_bounds`, `chk_chg_ana_window_order`.
- **Unique constraints**: `uniq_chg_svc_with_env`, `uniq_chg_svc_no_env`, `uniq_chg_inc_link`.
- **Indexes**: `idx_chg_event_org_start`, `idx_chg_event_org_type_st`, `idx_chg_event_org_rel`, `idx_chg_svc_org_svc`, `idx_chg_svc_org_env`, `idx_chg_inc_org_inc`, `idx_chg_ana_chg_created`, `idx_chg_ana_org_level`.

### Immutability & Bounds
- Hard deletion (`delete()`) is blocked at both instance and `QuerySet` level for `ChangeEvent` and `ChangeImpactAnalysis` (and disabled in Django admin) to preserve audit history.
- Window bounds: `MIN_ANALYSIS_WINDOW_MINUTES = 5`, `MAX_ANALYSIS_WINDOW_MINUTES = 10080` (7 days), `DEFAULT_ANALYSIS_WINDOW_MINUTES = 60`.
- Dependency traversal bounds: `DEFAULT_MAX_DEPENDENCY_DEPTH = 3`, `MAX_DEPENDENCY_DEPTH = 5` (upstream context capped at `min(2, max_depth)`).
- `metadata` is sanitized with secret-redaction helpers and capped at 32 keys.

---

## 3. Deterministic Non-Causal Engine (`scoring.py` & `engine.py`)

`backend/apps/changes/scoring.py` is pure Python (zero Django imports) so mathematical comparisons and classification rules are independently executable and deterministic.

### Window Geometry & Boundary Guard
- `baseline_start = started_at - baseline_window_minutes`, `baseline_end = started_at`.
- `post_start = started_at`, `post_end = (completed_at or started_at) + post_window_minutes`.
- Because `_compute_golden_signals_for_env_scope` queries inclusively (`timestamp__lte`), `engine.py` subtracts `1 microsecond` from `baseline_end` so samples at the exact `started_at` instant are not double-counted across both windows.
- `availability_pct` is explicitly derived as `100.0 - error_rate_pct` **only** when `error_rate` is `available` (never fabricated when missing).

### Degradation Thresholds
- **Error rate**: `delta >= +1.0 pp` (`ERROR_RATE_ABS_DEGRADE_PP`), OR (`delta >= +0.5 pp` AND `delta_pct >= +50.0%`). Strong direct signal when `delta >= +5.0 pp`.
- **Latency P95**: `delta >= +50.0 ms` (`LATENCY_P95_ABS_DEGRADE_MS`) AND `delta_pct >= +25.0%` (`LATENCY_P95_REL_DEGRADE_PCT`). Strong direct signal when `delta >= +200.0 ms` AND `delta_pct >= +100.0%`.
- **Alerts**: Any visible alert overlapping `[post_start, post_end]`. Strong direct signal when an `error` or `critical` alert fired on a directly affected service.
- **Incidents**: Any visible incident starting in `[post_start, post_end]` or explicitly linked. Strong direct signal when `severity == "critical"` or `priority in {"P1", "P2"}` on a directly affected service.
- **SLOs**: Latest snapshot before `post_start` (within 24h prior to `baseline_start`) vs. latest in `[post_start, post_end]`. Regressed when status rank worsens (`healthy < warning < breaching < exhausted`), when `base_status is None` and `post_status in {"breaching", "exhausted"}`, or when consumed error budget jumps `>= +5.0 pp` (`SLO_BUDGET_JUMP_PP`).
- **Traffic (confounder only)**: Not counted as a direct fault; `|delta_pct| >= 50.0%` emits a `traffic_shift_confounder` hypothesis.
- **Concurrent changes (confounder)**: Non-cancelled changes in the same org touching overlapping services whose `started_at` or `completed_at` falls within `[baseline_start, post_end]` emit `concurrent_changes_confounder` and lower the bounded confidence score.

### Association Levels & Confidence Bounds
1. `strongly_associated` (`0.65–0.92`, `0.72 + (dims - 2) * 0.06 + min(strong, 3) * 0.04`, `-0.10` with concurrent changes): `dims >= 3 and strong >= 1`, OR `dims >= 2 and (severe_direct_incident or (direct_slo_regression and strong >= 2))`.
2. `potentially_related` (`0.35–0.70`, `0.48 + (dims - 1) * 0.10 + min(strong, 2) * 0.06`, `-0.08` with concurrent changes): `dims >= 2 or strong >= 1`.
3. `temporally_correlated` (`0.18–0.42`, `0.25 + min(weak, 3) * 0.05`, `-0.05` with concurrent changes): single degraded dimension without a strong direct signal.
4. `insufficient_evidence` (`confidence_score = null`): no signals observed, or zero degraded dimensions (stable/improved signals are reported honestly as no degradation observed rather than negative impact).

### Four Strictly Separated Epistemic Buckets
Every analysis payload separates:
1. `observed_facts` — directly recorded events and metric values.
2. `temporal_correlations` — time-window overlap without causal claim.
3. `potential_relationships` — co-occurring signals across mapped dependencies or SLOs.
4. `unverified_hypotheses` — confounders and manual verification prompts.

---

## 4. Security, Tenant Isolation & RBAC

- **Permissions (5, `ScopeType.ENVIRONMENT`, category `"changes"`)**: `change.view`, `change.create`, `change.update`, `change.analyze`, `change.link_incident` (granted to `DEFAULT_ORG_ADMIN_PERMISSIONS`).
- **Suspended/Closed Organizations**: Only `change.view` is in `NON_OPERATIONAL_READ_PERMISSION_CODES`. `change.analyze` is excluded because `POST /analyze/` persists a new snapshot and requires an operational organization.
- **Tenant Isolation**: Every route resolves the caller's membership in `<slug>` via `resolve_organization_for_user` (returning `404` on cross-tenant lookups) and validates that all referenced `service_id`, `environment_id`, `initiator_membership_id`, and `incident_id` records belong to the same organization.
- **Resource-Scoped Authorization**: Mutations require the relevant permission on **every** affected `(service, environment)` target (and linking/unlinking an incident also requires `incident.view` plus `incident.update` or `incident.investigate` on the target incident's `(service, environment)`). Denied requests record `DENIED` audit entries via `AuthorizationAuditLog`.
- **Snapshot Redaction (`filter_analysis_for_actor`)**: Reading any retained snapshot re-evaluates the caller's **current** RBAC permissions across nodes, edges, alerts, incidents, SLOs, timeline entries, and concurrent changes. Aggregate telemetry is redacted unless the caller holds telemetry read permission on **all** aggregated environments. Whenever any element is redacted (`redacted_for_scope=true`), aggregate summary evidence codes are stripped, `summary` is replaced with neutral redacted text, `degraded_dimensions` is cleared, `confidence_score` is set to `null`, and `association_level` is downgraded to `insufficient_evidence` to prevent cross-scope oracle leaks.

---

## 5. REST API Endpoints

All endpoints sit under `/api/v1/organizations/<slug>/` and require `IsAuthenticated`, `IsEligibleAccount`, and `IsVerifiedAccount`.

| Method | Path | Purpose | Status |
| --- | --- | --- | --- |
| `GET` | `changes/` | Paginated registry with `search` (includes `external_event_id`, `commit_sha`, `provider`), `change_type`, `status`, `service_id`, `environment_id`, `environment_type`, `ingestion_source` (`manual`/`webhook`), `provider`, `range`, `since`, `until`, `page`, `page_size`. | `200` |
| `POST` | `changes/` | Register a change event (optional `auto_analyze=true`). | `201` |
| `GET` | `changes/<uuid:change_id>/` | Full detail, `linked_incidents`, `latest_analysis`, `analysis_history`, `capabilities`. | `200` |
| `PATCH` | `changes/<uuid:change_id>/` | Partial update of change fields and/or affected services. | `200` |
| `POST` | `changes/<uuid:change_id>/analyze/` | Execute and persist a new deterministic snapshot (`baseline_window_minutes`, `post_window_minutes`, `max_depth`). | `201` |
| `GET` | `changes/<uuid:change_id>/analyses/` | Paginated list of retained snapshots (projected to caller RBAC). | `200` |
| `GET` | `changes/<uuid:change_id>/analyses/<uuid:analysis_id>/` | Inspect a single retained snapshot (projected to caller RBAC). | `200` |
| `GET` | `changes/<uuid:change_id>/incidents/` | List visible explicitly linked incidents. | `200` |
| `POST` | `changes/<uuid:change_id>/incidents/` | Link an incident (`incident_id`, `relationship_label`, `rationale`) and append `IncidentTimelineEvent(CORRELATION_UPDATED)`. | `201` |
| `DELETE` | `changes/<uuid:change_id>/incidents/<uuid:incident_id>/` | Unlink an incident and append `IncidentTimelineEvent(CORRELATION_UPDATED)`. | `204` |
| `GET` | `incidents/<uuid:incident_id>/changes/` | Reverse paginated query for Incident Details and Post-Incident Review (`include_candidates`, `include_analysis`, `window_hours` `1–168`, default `24`). Returns linked changes, optional bounded (`<= 15`) window-detected candidates, `temporal_position` (`before`/`during`/`after`), RBAC-projected compact/full latest analysis, and per-item/endpoint `capabilities`. | `200` |

> **Why `GET incidents/<uuid:incident_id>/changes/` was added**: Previously only change-centric endpoints (`GET/POST/DELETE changes/<change_id>/incidents/`) existed, and `GET changes/` did not support reverse lookup by `incident_id`. Mounting this single read-only route in `apps.changes.urls` avoids circular imports between `apps.incidents` and `apps.changes`, requires **zero** new models or migrations, prevents N+1 lookups via batched prefetching and memoized RBAC checks, and reuses the existing `POST/DELETE changes/<change_id>/incidents/` endpoints for all link/unlink mutations.

---

## 6. Frontend Routes, Components & Live/Demo Separation

- **Routes**: `/org/:orgSlug/changes` and `/org/:orgSlug/changes/:changeId` (lazy-loaded `OrgChangesPage`, linked from `OrganizationLayout` sidebar under Organization Management).
- **Components**:
  - `src/pages/organization/OrgChangesPage.tsx` — page wrapper, cross-links, strict Live/Demo boundary.
  - `src/components/changes/LiveOrgChangesConsole.tsx` — registry filters, pagination, responsive 2-pane workspace, detail view, rollback card, alerts, incident linking, chronological timeline, RBAC gating, and error gates (`401`/`403`/`404`/`500`).
  - `src/components/changes/ChangeImpactPanel.tsx` — association badge, non-causal disclaimer, configurable re-analyze bar, historical snapshot selector, telemetry delta cards, SLO comparison table, 4 epistemic buckets, concurrent changes callout, redaction notice, and limitations.
  - `src/components/changes/ChangeDependencyGraph.tsx` — 3-column layered visualizer (upstream / direct target / downstream dependents grouped by hop) plus directional edge list.
  - `src/components/changes/ChangeFormModal.tsx` — accessible register/edit modal with dynamic `(service, environment)` builder and client-side validation.
  - `src/components/changes/LiveIncidentRelatedChangesPanel.tsx` — embedded inside `LiveIncidentDetailView` (Overview tab) to show linked and window-detected candidate changes with `before`/`during`/`after` temporal badges, compact analysis status, lazy-loaded link picker, unlink controls, non-causal disclaimer, read-only non-operational org notice, and isolated loading/empty/`403`/error states.
  - `src/components/changes/PostIncidentReviewChangesSection.tsx` — embedded inside `LiveIncidentPostmortemTab` to summarize pre-incident changes, analysis availability, observed telemetry deltas, SLO regressions, RBAC-redacted snapshot notices, the 4 strictly separated epistemic buckets, and unlinked candidates to investigate further.
  - `src/services/changeImpactApiService.ts` — typed API client (including `listIncidentRelatedChanges`) and bilingual label/temporal helpers.
  - `src/demo/changeImpactDemoData.ts` — isolated synthetic sandbox fixtures.
- **Strict Live/Demo Separation**: `allowDemo` is `true` **only** when `isDemoOrg && matchesKnownDemoOrg && !isBackendOrg`. Non-demo and backend-backed organizations are locked strictly to `'api'` with no `Demo Sandbox` toggle and no silent fallback on error. `OrgIncidentDetailPage` routes UUID incident records strictly to `LiveIncidentDetailView`, and the embedded related-changes panels never fall back to demo fixtures on error.
- **Localization & RTL**: Full English/Persian (`t(fa, en)`) copy with logical CSS utilities (`ps-`, `pe-`, `ms-`, `me-`, `start-`, `text-start`) and `dir="ltr"` on technical identifiers and numeric deltas.

---

## 7. Limitations & Uncertainty

- Uses deterministic rule-based comparison only; **does not** perform causal inference or prove root cause.
- Cannot observe external dependencies, third-party outages, client-side shifts, or unmonitored infrastructure not ingested into LogBridge.
- Absence of degradation in the evaluated window does not rule out latent defects (e.g., slow memory leaks, scheduled batch jobs, or cached paths).
- Missing or one-sided telemetry is marked `unavailable` or `partial` and is never converted to `0%` error rate or assumed healthy.
- Overlapping concurrent changes and large traffic shifts (`>= 50%`) reduce attribution specificity and require operator investigation.
- `availability_pct` is a derived proxy (`100% - error_rate_pct`) rather than an independent synthetic probe.

---

## 8. Academic Phase Mapping (Phases 1–4)

### Phase 1 — Problem, Target Users & Value Proposition
- **Problem**: During incidents, operators waste critical triage time switching between CI/CD deployment logs, service dependency maps, telemetry dashboards, alerts, and SLO views—and often jump to premature causal blame when a deployment coincides with an outage.
- **Target Users**: Site Reliability Engineers (SREs), DevOps/Release Engineers, On-Call Incident Responders, Engineering Managers, and Read-Only Auditors/Stakeholders operating inside multi-tenant organizations with strict RBAC.
- **Value Proposition**: Unifies change records with existing telemetry, dependency topology, alerts, incidents, and SLO snapshots into a single RBAC-safe, auditable, epistemically disciplined workspace that distinguishes observed facts from temporal correlations and unverified hypotheses.

### Phase 2 — Business Value, Differentiation & Operational Justification
- **Business Value**: Preserves institutional operational context across releases, accelerates structured change-vs-incident triage, supports post-incident reviews with immutable snapshots, and prevents unauthorized cross-environment visibility leaks during investigations.
- **Differentiation**: Unlike black-box "AI root cause" claims or disconnected deployment markers, LogBridge combines tenant-isolated environment-scoped RBAC, read-time snapshot redaction against oracle leaks, explicit non-causal epistemic separation, and reuse of the existing OpenTelemetry/SLO/dependency data plane.
- **Operational Justification**: High-criticality organizations require defensible evidence trails (immutable `ChangeEvent` and `ChangeImpactAnalysis` rows plus `AuthorizationAuditLog` entries) before executing risky rollbacks or attributing SLO breaches to a specific release.

### Phase 3 — Formal Scenario Specifications (`CHG-01` – `CHG-08`)
> **Scenario ID audit**: Across the repository prior to Change Impact Analysis, only `SC-01` existed. `CHG-01`–`CHG-05` cover the standalone Change Impact Analysis workspace; `CHG-06`–`CHG-08` cover Related Changes Integration in Incident Details and Post-Incident Review, with zero ID conflicts.

#### `CHG-01` — Register Change & Generate Initial Impact Snapshot
- **Role**: Release Engineer / Org Admin with `change.create` and `change.analyze` on target `(service, environment)`.
- **Goal**: Record a production deployment and immediately compare baseline vs. post-change signals.
- **Preconditions**: Authenticated, verified user in an active organization with at least one permitted service.
- **Main Flow**: Open `/org/:slug/changes` → click **Register Change** → enter title, type `deployment`, target service/environment, `started_at`, rollback plan, and keep `auto_analyze` enabled → submit → backend persists `ChangeEvent`, `ChangeEventService`, and `ChangeImpactAnalysis` → UI opens detail view.
- **Alternate Flows**: Disable `auto_analyze` to register a planned change without running analysis; add multiple `(service, environment)` rows for coordinated releases.
- **Edge Cases**: `completed_at < started_at` rejected (`400`); duplicate `(service, environment)` rejected (`400`); missing telemetry yields `unavailable` cards and `insufficient_evidence` (`confidence_score = null`).
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a verified user with `change.create` on `payments-api@production`, **When** they submit a valid deployment with `auto_analyze=true`, **Then** `POST /changes/` returns `201` with a linked `latest_analysis` snapshot and no fabricated zeros for absent metrics.

#### `CHG-02` — Inspect Multi-Signal Degradation & Epistemic Separation
- **Role**: On-Call SRE with `change.view` and domain read permissions (`telemetry.*`, `alerts.view`, `incident.view`, `slo.view`).
- **Goal**: Evaluate whether post-change degradation is corroborated across independent dimensions while avoiding causal overclaiming.
- **Preconditions**: A `ChangeEvent` with persisted post-change telemetry, alert, incident, and SLO regression.
- **Main Flow**: Select the change → inspect association badge, non-causal disclaimer, telemetry delta cards, SLO table, 3-column dependency graph, alerts, timeline, and 4 epistemic buckets.
- **Alternate Flows**: Re-run analysis with wider baseline/post windows (`POST /analyze/`); switch between retained historical snapshots via the snapshot dropdown.
- **Edge Cases**: Concurrent change or `>= 50%` traffic shift adds a confounder entry under `unverified_hypotheses` and lowers `confidence_score`; exact-`started_at` telemetry is assigned strictly to the post window (`1µs` baseline guard).
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a change followed by degraded error rate, a direct `P1` incident, and a regressed SLO, **When** analyzed, **Then** the classification is `strongly_associated` (never "caused by") and evidence is partitioned across `observed_facts`, `temporal_correlations`, `potential_relationships`, and `unverified_hypotheses`.

#### `CHG-03` — Link & Unlink Incident with Timeline Audit
- **Role**: Incident Commander with `change.link_incident` on the change and `incident.view` on the incident.
- **Goal**: Associate an active incident with a candidate change (and remove the link if ruled out).
- **Preconditions**: Both `ChangeEvent` and `Incident` exist in the same organization.
- **Main Flow**: In the Linked Incidents section, select an incident, pick a non-causal `relationship_label`, add optional rationale, click **Link Incident** → backend creates `ChangeIncidentLink` and appends `IncidentTimelineEvent(CORRELATION_UPDATED)` → click **Unlink** to remove and append an unlink timeline event.
- **Alternate Flows**: Inspect window-detected unlinked incidents shown separately.
- **Edge Cases**: Cross-tenant incident returns `404`; duplicate link returns `400`; caller without `incident.view` on a restricted-environment incident is denied (`403`/`404`) and logged.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a user with `change.link_incident` and `incident.view`, **When** they link then unlink an incident, **Then** `POST` returns `201`, `DELETE` returns `204`, and two `CORRELATION_UPDATED` entries exist on the incident timeline.

#### `CHG-04` — Enforce RBAC, Read-Only Gating & Snapshot Redaction
- **Role**: Scoped Viewer holding `change.view` only (no mutating permissions, no access to a restricted production environment).
- **Goal**: Inspect permitted change metadata without seeing restricted telemetry, hidden services, or out-of-scope aggregate verdicts.
- **Preconditions**: An owner previously generated a snapshot spanning both a visible staging service and a restricted production environment.
- **Main Flow**: Viewer loads `/org/:slug/changes/:id` → `filter_analysis_for_actor` strips restricted items, redacts aggregate telemetry, clears `degraded_dimensions`, neutralizes `summary`, sets `association_level = insufficient_evidence`, `confidence_score = null`, and `redacted_for_scope = true` → UI renders the amber redaction banner and hides Register/Edit/Re-analyze/Link controls.
- **Alternate Flows**: Viewer attempts direct `POST`/`PATCH`/`DELETE` via API → backend rejects with `403` and writes a `DENIED` `AuthorizationAuditLog` record.
- **Edge Cases**: Suspended organization permits `GET` (`change.view`) but rejects `POST /analyze/`.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a snapshot aggregating a restricted environment, **When** read by a user without access to that environment, **Then** `redacted_for_scope` is `true`, `telemetry_comparison.status` is `"redacted"`, and no restricted counts or titles appear in the payload.

#### `CHG-05` — Strict Live/Demo Isolation & Resilient Error Handling
- **Role**: Organization Operator accessing either a live backend organization or an explicit demo sandbox organization.
- **Goal**: Ensure backend outages never silently substitute synthetic data for live operational truth.
- **Preconditions**: User navigates to `/org/live-acme-prod/changes` (non-demo) or `/org/hypershop/changes` (known demo org without bearer token).
- **Main Flow**: On a non-demo org, mode is locked to Live API; `401` renders sign-in gate, `403` renders RBAC denied gate, `500` renders retryable error banner with **no** Demo Sandbox button. On a known demo org without a token, isolated synthetic fixtures from `src/demo/changeImpactDemoData.ts` render beneath a prominent `DemoNotice` with an explicit toggle to switch to Live Backend API.
- **Alternate Flows**: Authenticated backend user reloads after `401` via the inline sign-in form.
- **Edge Cases**: Empty registry (`results: []`) renders `EmptyState`; switching language to Persian (`fa`) sets `dir="rtl"` and renders Persian copy.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a non-demo organization returning HTTP `500`, **When** the page loads, **Then** `LiveBackendRequestFailed` is shown with a Retry button and zero synthetic demo records or Demo Sandbox toggles are rendered.

#### `CHG-06` — Inspect Related Changes & Temporal Position Inside Incident Details
- **Role**: On-Call Responder with `incident.view` on the incident scope and `change.view` on the relevant `(service, environment)` scope.
- **Goal**: Review explicitly linked changes and unlinked window-detected candidates directly inside Incident Details while distinguishing `before`, `during`, and `after` timing without assuming causation.
- **Preconditions**: A live UUID `Incident` exists; zero or more `ChangeEvent` records are linked or fall within `±24h` of the incident window on its primary/secondary affected services.
- **Main Flow**: Open `/org/:slug/incidents/:incidentId` (Overview tab) → `LiveIncidentRelatedChangesPanel` issues a single `GET .../incidents/:incidentId/changes/?include_candidates=true&include_analysis=false&window_hours=24` → renders non-causal notice, linked changes with `before`/`during`/`after` badges, relative offset, change type/status, visible services/environments, compact analysis status, and deep links to `/org/:slug/changes/:changeId`, followed by a clearly separated **Window-Detected Candidates** subsection.
- **Alternate Flows**: Paginate when linked changes exceed `page_size`; click **Refresh** to reload without reloading the full incident view.
- **Edge Cases**: Zero linked/candidate changes render an honest empty state; `403` (missing `change.view`) renders an inline permission-denied card while leaving the rest of the incident accessible; `500`/network error renders a retryable alert with zero fallback to demo data; cross-tenant incident returns `404`; restricted-environment-only changes are omitted completely.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a verified user with `incident.view` and `change.view` viewing a resolved incident with linked changes before, during, and after the incident, **When** Incident Details loads, **Then** each change displays its exact `before`/`during`/`after` badge and non-causal disclaimer, and changes limited to restricted environments outside the user's grants do not appear in the response.

#### `CHG-07` — Link & Unlink Changes From Incident Details With Dual RBAC & Audit Trail
- **Role**: Incident Investigator holding `incident.view` + (`incident.update` or `incident.investigate`) on the incident and `change.link_incident` on every `(service, environment)` target of the change.
- **Goal**: Attach an existing change (or quick-link a window-detected candidate) and remove an association directly from Incident Details while preserving immutable audit history.
- **Preconditions**: Active/onboarding (operational) organization and authorized caller.
- **Main Flow**: Click **Link Existing Change** → panel lazily fetches `GET .../changes/?page_size=50` excluding already-linked IDs → user picks a change, selects a non-causal `relationship_label`, enters optional rationale, and submits → frontend calls `POST .../changes/:changeId/incidents/` (`201`) → backend appends `IncidentTimelineEvent(CORRELATION_UPDATED)` and `AuthorizationAuditLog(change.incident_linked)` → panel reloads and triggers timeline/audit refresh. Clicking **Unlink** calls `DELETE .../changes/:changeId/incidents/:incidentId/` (`204`) and records `change.incident_unlinked` + timeline event.
- **Alternate Flows**: Click **Link Change** on an unlinked candidate card to link it directly with label `temporally_correlated`.
- **Edge Cases**: Multi-target change spanning an unauthorized restricted environment renders `can_unlink=false` and rejects direct API `DELETE` with `403` + `DENIED` audit; `suspended` and `closed` organizations allow read-only `GET` with `org_is_operational=false` and reject `POST`/`DELETE` with `403`.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a user lacking `change.link_incident` on a change's restricted production target, **When** they view the incident's related changes or attempt `DELETE`, **Then** `can_unlink` is `false`, the API returns `403`, and an `AuthorizationAuditLog` `DENIED` entry is persisted.

#### `CHG-08` — Review Change Context & Epistemic Evidence in Post-Incident Review
- **Role**: Postmortem Author / Reviewer with `incident.view` and `change.view` (plus domain read permissions as granted).
- **Goal**: Examine which changes occurred before the incident, affected services/environments, snapshot availability, observed telemetry deltas, SLO regressions, remaining hypotheses, and unlinked candidates to investigate further—without auto-assigning root cause.
- **Preconditions**: Operator opens the **Post-Incident Review** tab of a live incident (`?tab=postmortem`).
- **Main Flow**: `PostIncidentReviewChangesSection` fetches `GET .../incidents/:incidentId/changes/?include_candidates=true&include_analysis=true&window_hours=24` → renders summary counts (linked, occurred before, with impact analysis, unlinked candidates), epistemic safeguard notice, observed telemetry delta cards (marking missing/one-sided metrics `Unavailable` or `Partial`), SLO regressions, and four strictly separated buckets (`Observed Facts`, `Temporal Correlations`, `Potential Relationships`, `Unverified Hypotheses`) plus `Limitations & Uncertainty`.
- **Alternate Flows**: Changes without a retained snapshot display an explicit "No Change Impact Analysis snapshot is available" notice with no fabricated score; unlinked candidates are ordered with `before` changes first under **Changes to Investigate Further**.
- **Edge Cases**: Snapshots aggregating unauthorized/restricted targets return `redacted_for_scope=true`, `telemetry_comparison.status="redacted"`, `confidence_score=null`, and `association_level="insufficient_evidence"`, rendering the amber redaction notice with no leaked counts or names; `403` renders an inline notice without blocking the rest of the postmortem editor.
- **Acceptance Criteria (Given-When-Then)**:
  - **Given** a linked change whose retained snapshot spans a restricted environment outside the reviewer's scope, **When** the reviewer opens the Post-Incident Review tab, **Then** the UI renders the redacted-scope notice with no restricted service identifiers or aggregate confidence score, and never automatically labels any change as root cause.

### Phase 4 — Workflow Integration, Evaluation Criteria & Roadmap
- **Workflow Integration**: Accessible from the Organization sidebar (`Change Impact Analysis`), cross-linked with Overview, Dependencies, Observability, Incidents, and SLOs, and embedded directly inside **Incident Details** (`LiveIncidentRelatedChangesPanel` on Overview) and **Post-Incident Review** (`PostIncidentReviewChangesSection` on the Postmortem tab) with reverse lookup, temporal ordering, and `CORRELATION_UPDATED` timeline synchronization.
- **Reproducible Backend Verification Infrastructure (Phase 4.7.1 — QA & Evaluation)**:
  - Automated in `.github/workflows/backend-postgres-ci.yml` (two isolated jobs against ephemeral `postgres:16-alpine` containers: `backend-postgres-verify` executing Python compilation, Django `check`, `makemigrations --check --dry-run`, `migrate --noinput` + `migrate --check`, `verify_postgres_schema.py`, focused `tests/test_changes.py`, 8 related incident/observability/RBAC/tenant-isolation test modules, and `ruff check --output-format=full .`; plus `backend-full-regression` executing all 25 backend test files).
  - Pre-migration disposable-database guard added in `backend/scripts/check_ci_database_target.py` (stdlib-only; enforces `config.settings.test`, `TEST_USE_POSTGRES=true`, `localhost`/`127.0.0.1` host, and a disposable CI/test database name before running migrations).
  - **Verification status**: Workflow configuration is **implemented and statically verified only**; live PostgreSQL 16 execution, `pytest`, and `ruff` have **not** run inside the sandboxed container, so **Phase 4.7 remains NOT READY** until a GitHub Actions run passes. See `backend/docs/DEPLOYMENT_AND_OPERATIONS.md` (Section 4) for execution instructions.
- **Measurable Evaluation Criteria (Planned — Not Yet Collected)**:
  > **Honest measurement notice**: Zero before/after operational timings, MTTR reductions, or user-study results have been collected or fabricated in this phase. In addition, no standalone 71-requirement traceability checklist file exists inside the active workspace; traceability below reflects only files present in the repository.
  1. Time from incident open to identifying candidate overlapping changes (measured in controlled drills vs. baseline manual cross-tool lookup).
  2. Snapshot reproducibility (100% identical classification/evidence for identical persisted inputs and window parameters).
  3. RBAC non-leakage (0 out-of-scope service slugs, alert titles, incident titles, or aggregate telemetry figures leaked in scoped read tests, including reverse incident-to-change queries).
  4. Epistemic compliance (0 causal assertions in generated verdicts or Incident/Post-Incident Review UI labels; 100% of degraded outcomes accompanied by explicit verification hypotheses and limitations).
  5. API latency and query count bounds (no N+1 query regression on `/changes/`, `/changes/:id/`, and `/incidents/:id/changes/` under PostgreSQL 16).
- **3-Month Roadmap**:
  - Run full PostgreSQL 16 migration, `verify_postgres_schema.py`, `pytest`, and `ruff` verification in CI/staging.
  - Add webhook/CI-CD ingestion endpoint (e.g., GitHub Actions / GitLab CI / ArgoCD) using existing integration credential patterns.
  - ~~Add reverse "Related Changes" panel inside `OrgIncidentDetailPage` and `PostIncidentReview`.~~ *(Implemented in code & frontend Vitest; pending PostgreSQL 16 backend runtime verification.)*
  - Add per-service telemetry breakdown cards alongside aggregate target telemetry.
- **6-Month Roadmap**:
  - Change-freeze and high-risk-window advisory indicators (reusing `AlertSuppressionRule` maintenance schedules and active SLO burn status).
  - Cross-change trend analytics (change failure/rollback rate by service, strictly from observed status transitions).
  - Optional operator feedback loop on linked incidents (mirroring `IncidentCorrelationDecision`) to calibrate deterministic threshold defaults empirically.

---

## Phase 4.8 — CI/CD Change Event Ingestion

Phase 4.8 adds a provider-neutral, authenticated webhook ingestion path feeding directly into the existing `ChangeEvent` registry, deterministic `ChangeImpactAnalysis` snapshots, Incident reverse lookup, and Post-Incident Review workflows without introducing a parallel change store.

### Architecture & Data Model Reuse

- Migration: `backend/apps/changes/migrations/0002_phase4_8_change_ingestion.py` (registered in `backend/scripts/verify_postgres_schema.py`: `69` tables, `174` constraints, `70` indexes).
- **`ChangeIngestionCredential`** (`changes_ingestion_credential`): Dedicated, hard-delete-blocked, revocable, rotatable webhook credential scoped to an `Organization` and optionally pinned to `service`, `environment`, and/or `provider`. Kept separate from telemetry `IngestionCredential` for least privilege. Stores only a per-credential random 32-byte `secret_salt` and SHA-256 `secret_hash`; no plaintext signing secret is persisted.
- **`ChangeEvent` additive columns**: `ingestion_source` (`manual` | `webhook`), `provider`, `external_event_id`, `commit_sha`, `deployment_url` (validated strictly as `http://` or `https://` without embedded credentials), `event_timestamp`, `ingested_at`, and optional `ingestion_credential`.
- **Database-enforced idempotency**: Partial `UniqueConstraint` `uniq_chg_event_webhook_ext_id` on `(organization, provider, external_event_id)` where `ingestion_source="webhook"` and `external_event_id != ""`. Concurrent identical deliveries resolve safely via nested savepoint `IntegrityError` handling and return `200 OK` with `"idempotent_replay": true`; reusing an `external_event_id` with conflicting targets or attributes is rejected with `409 Conflict` and logged as `change.ingestion_denied` (`idempotency_conflict`).
- **Pure-Python core**: `backend/apps/changes/ingestion_core.py` (zero Django imports) handles RFC 5869 HKDF-SHA256 secret derivation, HMAC-SHA256 verification, replay-window validation, strict URL validation, bounded UTF-8 JSON parsing (max `65,536` bytes, max depth `16`, rejecting `NaN`/`Infinity`), recursive metadata scrubbing (stripping secret-like/reserved keys), and provider/type/status alias normalization.

### API Endpoints

| Method | Path | Auth / RBAC | Status |
| --- | --- | --- | --- |
| `POST` | `/api/v1/changes/webhooks/ingest/` | `X-LogBridge-Key-Id`, `X-LogBridge-Timestamp`, `X-LogBridge-Signature: sha256=<hex>` (query-param credentials rejected with `401`) | `201` created, `200` identical replay, `409` conflict |
| `GET` | `/api/v1/organizations/<slug>/changes/ingestion-credentials/` | JWT + `change.view` + (`integration.view` or `integration.secret.manage`); metadata only (never returns secret, salt, or hash) | `200` |
| `POST` | `/api/v1/organizations/<slug>/changes/ingestion-credentials/` | JWT + operational org + `change.create` + `integration.secret.manage`; returns one-time `signing_secret` | `201` |
| `POST` | `/api/v1/organizations/<slug>/changes/ingestion-credentials/<uuid:credential_id>/rotate/` | JWT + operational org + `change.create` + `integration.secret.manage`; marks previous credential `rotated` and returns new one-time `signing_secret` | `201` |
| `POST` | `/api/v1/organizations/<slug>/changes/ingestion-credentials/<uuid:credential_id>/revoke/` | JWT + operational org + `change.create` + `integration.secret.manage`; immediately disables credential | `200` |

### Signing Formula, Replay Protection & Key Lifecycle

```text
signature = "sha256=" + hex(HMAC-SHA256(signing_secret, f"{timestamp}.{raw_body}"))
```

- `X-LogBridge-Timestamp` accepts Unix epoch seconds or timezone-aware ISO-8601 UTC/offset timestamps and must fall within `±300` seconds (configurable via `CHANGE_WEBHOOK_MAX_SKEW_SECONDS`).
- Signing secrets are derived from `CHANGE_WEBHOOK_SIGNING_KEY` (optional; falls back to domain-separated HKDF-SHA256 from `DJANGO_SECRET_KEY`). Verification checks `secret_hash` before HMAC comparison so an unexpected master-key change fails closed with `401` (`signing_key_mismatch`).
- Rate limiting uses DRF throttle scope `change_webhook` (`CHANGE_WEBHOOK_THROTTLE_RATE`, default `120/minute`), keyed by `key_id:ip` only for active `ChangeIngestionCredential` records and falling back to a shared `unverified:ip` bucket so unknown/revoked `key_id` rotation cannot bypass IP limits.
- When `auto_analyze` is `true` (default), a `ChangeImpactAnalysis` snapshot runs only if the credential issuer still holds an active account, active membership, and `change.analyze` on all affected targets. If the credential creator's membership is later removed or suspended, org-scoped webhooks continue recording `ChangeEvent` rows (`created_by_membership=None`) while `auto_analyze` is safely skipped (`analysis_id=None`) until an active admin rotates or revokes the credential.
- **Recoverable Master Signing Key Rotation Procedure**: Because `ChangeIngestionCredential` stores only `secret_salt` and SHA-256 `secret_hash` (never plaintext secrets) and derives secrets via HKDF-SHA256 from `CHANGE_WEBHOOK_SIGNING_KEY` (or `DJANGO_SECRET_KEY` fallback):
  1. Schedule a maintenance window and deploy the new `CHANGE_WEBHOOK_SIGNING_KEY` value across all backend API workers (existing credentials intentionally fail closed with `401 signing_key_mismatch` until rotated).
  2. For each active `ChangeIngestionCredential`, an authorized org admin (`change.create` + `integration.secret.manage`) calls `POST /api/v1/organizations/<slug>/changes/ingestion-credentials/<credential_id>/rotate/` to atomically mark the old credential `rotated` and derive a fresh `key_id` + one-time `signing_secret` under the new master key.
  3. Distribute the new `X-LogBridge-Key-Id` and `signing_secret` to each CI/CD runner secret store and verify delivery returns `201` (or `200` on replay).

### Example `curl` Delivery

```bash
TS=$(date -u +%s)
BODY='{"provider":"github_actions","event_id":"gha-run-9001","change_type":"deploy","status":"success","service":"billing-api","environment":"production","release":"v2.4.0","commit_sha":"a1b2c3d4e5f6","deployment_url":"https://github.com/acme/billing/actions/runs/9001","started_at":"2026-12-18T12:00:00Z"}'
SIG="sha256=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$LOGBRIDGE_SIGNING_SECRET" -hex | awk '{print $NF}')"

curl -sS -X POST "https://api.example.com/api/v1/changes/webhooks/ingest/" \
  -H "Content-Type: application/json" \
  -H "X-LogBridge-Key-Id: $LOGBRIDGE_KEY_ID" \
  -H "X-LogBridge-Timestamp: $TS" \
  -H "X-LogBridge-Signature: $SIG" \
  --data-binary "$BODY"
```

### Verification Status (Honest Reporting)

- **Implemented & Statically Checked**: Backend models, migration `0002_phase4_8_change_ingestion`, schema script updates, ingestion services, views, URLs, `backend/tests/test_change_ingestion.py`, frontend provenance UI, and `src/tests/changeIngestion.test.tsx`.
- **Runtime Tested**: Pure-Python `ingestion_core` checks and frontend Vitest/build/lint checks.
- **CI Verified**: **Pending (NOT READY)** — Django system checks, `makemigrations --check --dry-run`, PostgreSQL 16 migrations, `verify_postgres_schema.py`, `pytest`, and `ruff` require execution in GitHub Actions or a provisioned Python/PostgreSQL 16 environment.
