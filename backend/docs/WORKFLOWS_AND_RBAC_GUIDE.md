# LogBridge Workflows & RBAC Security Guide

## 1. Centralized RBAC Evaluation Model
All organization-scoped authorization passes through `apps.rbac.engine.has_permission` / `require_permission`:
1. **Identity & Account Security Gate**: Rejects unauthenticated, inactive/locked (`!can_authenticate`), or unverified (`!is_email_verified`) accounts.
2. **Active Organization Membership**: Requires `OrganizationMembership(status="active")`.
3. **Organization Operational State**: Mutations require `organization.is_operational` (`onboarding` or `active`); suspended organizations allow only designated read permissions.
4. **Scoped Permission Evaluation**:
   - Organization-wide roles (`MembershipRole`) grant permissions across all non-restricted scopes unless restricted by resource policy.
   - Resource roles (`ResourceMembershipRole`) and explicit time-bounded grants (`ServiceAccessGrant`, `EnvironmentAccessGrant`) scope authority down to specific `(Service, Environment)` targets.
   - Restricted environments (`Environment.is_restricted=True`) fail closed unless the member is an active Organization Owner or holds an explicit environment grant/resource assignment.
5. **List Performance Optimization**: Service-layer list queries (`list_incidents`, `list_alerts`, `list_alert_rules`, `list_slos`, `list_log_events`, `list_metric_series`, `list_collaboration_requests`, `list_org_knowledge_articles`) memoize `has_permission` outcomes per `(service_id, environment_id)` within each request/call to prevent N+1 RBAC query storms while keeping decisions identical.

---

## 2. Organization Incident & Expert Collaboration Workflow
1. **Incident Lifecycle, Priority, Alert Bridging & Correlation Analysis**:
   - **Priority & Affected Services**: Incidents track `priority` (`P1`–`P4`, updated via `POST .../incidents/<id>/priority/` with `incident.update`) and secondary cascade services (`POST .../incidents/<id>/affected-services/`, `DELETE .../affected-services/<service_id>/`, enforcing `service.view` / `incident.update` across added services).
   - **Bidirectional Alert ↔ Incident Workflow**: Alerts (`GET .../alerts/`) expose `correlated_incidents` only for incidents where the caller holds `incident.view`. Operators holding `incident.create` can create an incident directly from an alert (`source_alert_id`), or manually link/correlate an existing alert (`POST .../incidents/<id>/alerts/link/` with `incident.update` and `alerts.view` on the alert scope).
   - **Correlation & RCA**: Operators triage incidents using `GET /api/v1/organizations/<slug>/incidents/<id>/correlation-rca/`, inspect affected services via dependency impact analysis, and confirm or reject correlated links / root cause candidates.
   - **Incident-Scoped Security Audit Logs**: `GET .../incidents/<id>/audit-logs/` is strictly gated on **both** `incident.view` for the incident scope and `audit.view` at the organization level (returning `403` when `audit.view` is absent).
   - **Related Changes Integration (`apps.changes`)**: `GET .../incidents/<id>/changes/` (with optional `include_candidates`, `include_analysis`, `window_hours` `1–168`) enforces `incident.view` on the incident scope plus per-target `change.view` (omitting changes restricted to unauthorized environments and failing closed with `403` + `DENIED` audit when the caller lacks `change.view` on the incident scope). Linking/unlinking reuses `POST/DELETE .../changes/<change_id>/incidents/`, requiring an operational organization (`is_operational=True`), `change.link_incident` on **every** affected `(service, environment)` target, and `incident.view` plus `incident.update` or `incident.investigate` on the incident, logging both `AuthorizationAuditLog` and `IncidentTimelineEvent(CORRELATION_UPDATED)`. Temporal ordering (`before`/`during`/`after`) and association labels are strictly non-causal.
2. **Post-Incident Reviews (Postmortems)**:
   - Each incident supports a structured `PostIncidentReview` (`GET / PUT .../incidents/<id>/postmortem/`, `POST .../incidents/<id>/postmortem/publish/`) with server-derived `incident_facts` (`suggested_timeline`, timestamps, resolution summary).
   - Draft / In-Review updates require `incident.update` or `incident.resolve` (on an operational organization) and validate follow-up task assignees as active memberships in the same organization. Publishing requires executive summary + root cause and remains available after incident resolution or closure so teams can finalize retrospectives.
   - The Post-Incident Review view embeds read-only, RBAC-scoped change context from `GET .../incidents/<id>/changes/?include_candidates=true&include_analysis=true`, separating observed facts, temporal correlations, potential relationships, and unverified hypotheses without automatically labeling any change as the root cause. Snapshots spanning unauthorized environments are redacted on read (`redacted_for_scope=true`).
3. **Assistance Request & Explainable Matching**:
   - Creating a `CollaborationRequest` (`POST .../collaborations/`) requires both `incident.view` on the incident's `(service, environment)` and `expert_request.create`.
   - Matching (`GET/POST .../incidents/<id>/expert-matches/` or `.../collaborations/<id>/expert-matches/`) evaluates eligible, active, verified external experts against incident category/module, service domain, upstream/downstream dependency technologies, verified skills, minimum experience, and availability.
   - **Zero Auto-Grant**: Matching only ranks and explains candidates (`matched_skills`, `unverified_matched_skills`, `missing_required_skills`, `score_breakdown`). Inviting or granting access remains an explicit human action.
4. **Explicit Selection, Proposal Review & Evidence Approval**:
   - **Direct Invite**: Organization approves a sanitized `EvidenceShare` snapshot (`POST .../collaborations/<id>/evidence/approve/`), invites a chosen expert (`POST .../invite/`), and only upon expert acceptance (`POST /api/v1/expert/invitations/<id>/accept/`) is a time-bounded `CollaborationAccessGrant` issued.
   - **Marketplace Proposals**: Organizations can publish sanitized opportunities, review expert `CollaborationProposal` submissions, and accept a single winner (`POST .../proposals/<pid>/accept/`), atomically declining competing proposals.
   - If an invited expert declines or their invitation expires, the organization can immediately re-run matching and select a replacement expert on the request.
5. **Resolution, Closure & Automatic Access Termination**:
   - Experts submit proposed resolution findings via `POST /api/v1/expert/collaborations/<id>/submit-resolution/`.
   - Organizations explicitly accept (`approve`) or request revisions (`request_changes`) via `POST .../collaborations/<id>/resolution/review/`.
   - Closing an incident (`POST .../incidents/<id>/close/`) atomically marks open `ACCEPTED`/`ACTIVE` collaborations `completed`, cancels pending `DRAFT`/`REQUESTED` collaborations, revokes all `ACTIVE` `CollaborationAccessGrant` records (`revocation_reason="Incident closed."`), appends a system message, and audits `collaboration.access_revoked`.
   - Reopening a closed/resolved incident (`POST .../incidents/<id>/reopen/`) never resurrects previously revoked grants or completed collaborations.

---

## 3. External Expert & Verification Rules
- External experts are standard platform accounts with an `ExpertProfile` and **zero** organization memberships/RBAC roles.
- Experts can manage self-declared skills (`register_or_update_expert_profile`), which **always** default to `is_verified=False`. Self-verification is strictly blocked at both serializer and service layers.
- Only verified `PlatformAdmin` users can toggle `is_collaboration_permitted` or mark individual `ExpertSkillQualification` records verified via `/api/v1/platform/experts/<id>/verify-skills/` (recorded in `AuthorizationAuditLog`).
- Expert access fails closed (`403`) whenever a grant is missing, revoked, expired (`now >= expires_at`), scoped to another action, or attached to an archived service, suspended organization, or closed incident.

---

## 4. Sanitization & Knowledge Capture
- `apps.collaboration.sanitization` recursively redacts credential keys (`api_key`, `password`, `authorization`, `cookie`, `secret`, etc.) and regex patterns (Bearer tokens, `sk_live_...`, connection URIs, internal hostnames `.internal`/`.local`, RFC1918 private IPs, and email addresses) before `EvidenceShare` creation and `KnowledgeArticle` publication.
- Publishing a `KnowledgeArticle` with `visibility="public"` requires `knowledge.manage` + prior approval (`status="approved"`), scrubs sensitive strings deterministically, and preserves strict anti-enumeration boundaries for organization-private drafts.
