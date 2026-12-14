# LogBridge Platform Architecture (Phases 1–4)

## 1. Modular Monolith Overview
LogBridge is implemented as a Django 5 + DRF + PostgreSQL 16 modular monolith (`backend/apps/`) paired with a React + TypeScript SPA (`src/`).

| App | Domain Responsibility |
| --- | --- |
| `apps.core` | Health probes (`/api/health/`), request correlation & latency middleware (`RequestObservabilityMiddleware`), bounded runtime observability collector, pagination, sanitized error envelopes. |
| `apps.accounts` | Custom email-based `User`, JWT access tokens (short-lived + `tv` version revocation), rotated `HttpOnly` refresh cookies, CSRF protection, email verification & password reset flows. |
| `apps.organizations` | Multi-tenant `Organization` isolation, `OrganizationMembership`, member invitations, `404` anti-enumeration cross-tenant boundary enforcement, live usage/governance aggregation (`/usage/`), and unified operations overview (`/operations/overview/`). |
| `apps.rbac` | Centralized catalog-backed RBAC (`Permission`, `Role`, `MembershipRole`, `ResourceMembershipRole`, `ServiceAccessGrant`, `EnvironmentAccessGrant`, `AuthorizationAuditLog`). Supports global, organization, service, and restricted-environment scopes. |
| `apps.services` | `Service`, `Environment` (including `is_restricted` environments), `ServiceDependency` graph with DAG/cycle prevention, blast-radius & downstream/upstream impact analysis (`dependency_engine.py`), and dependency history auditing. |
| `apps.monitoring` | Canonical monitoring modules (`infrastructure`, `databases`, `queues`, `software`, `logs`, `cloud`), org-level activation, and per-service module assignment. |
| `apps.telemetry` | Authenticated ingestion credentials, SHA-256 payload deduplication, raw staging (`RawTelemetryRecord`), retryable failure classification, deterministic normalization (`LogEvent`, `MetricSeries`, `MetricPoint`). |
| `apps.integrations` | Native OpenTelemetry (OTLP JSON/Protobuf logs & metrics) ingestion, validation, status tracking (`ServiceIntegration`), and credential rotation. |
| `apps.alerts` | Deterministic `AlertRule` (`event_match`, `event_threshold`, `metric_threshold`) evaluation, cooldown deduplication, recurrence policy, and `Alert` lifecycle (`open`, `acknowledged`, `resolved`, `reopened`). |
| `apps.slos` | `ServiceLevelObjective` (availability & latency SLIs), rolling error budget burn rate evaluation (`BurnRateSnapshot`), burn alerts, and incident attribution. |
| `apps.incidents` | End-to-end `Incident` lifecycle (`open`, `acknowledged`, `investigating`, `resolved`, `closed`) with explicit priority (`P1`–`P4`), reopen-on-regression (`reopen_incident`), secondary `IncidentAffectedService` tracking, manual alert linking, correlation links (`IncidentCorrelationLink`), deterministic evidence-backed Root Cause Analysis (`IncidentRootCauseAssessment` via `correlation_engine.py`), timeline (`IncidentTimelineEvent`), structured `PostIncidentReview` (`draft`, `in_review`, `published`) with corrective action items, and evidence/health aggregation. |
| `apps.collaboration` | `ExpertProfile`, platform-verified `ExpertSkillQualification`, explainable expert matching (`matching.py`), `CollaborationRequest`, open marketplace `CollaborationProposal`, time-bounded scoped `CollaborationAccessGrant`, frozen sanitized `EvidenceShare` snapshots (`sanitization.py`), append-only `CollaborationMessage`, resolution review, and controlled `KnowledgeArticle` workflows. |
| `apps.platform_admin` | Strict `is_superuser` + verified-account governance: organization suspension/reactivation, expert verification/moderation, skill verification, consented `SupportAccessSession` workflows, marketplace monitoring, and `/api/v1/platform/observability/`. |

---

## 2. End-to-End Operational Flow
```text
Monitoring / OTLP / Webhook Ingestion
  -> RawTelemetryRecord (staged, hashed, audited)
  -> Normalized LogEvent & MetricSeries/MetricPoint
  -> AlertRule & SLO Burn Evaluation -> Alert (with correlated_incidents / Open Incident bridge)
  -> Incident Creation / Correlation + Priority & Secondary Affected Services + Deterministic RCA
  -> Organization Assistance Request (Direct Invite or Marketplace)
  -> Explainable Expert Matching (category, service, topology, RCA, verified skills, availability)
  -> Expert Acceptance / Proposal Selection -> Explicit Time-Bounded CollaborationAccessGrant
  -> Frozen & Sanitized EvidenceShare -> Collaboration Room & Resolution Review
  -> Incident Resolution & Closure -> Automatic Grant Revocation / Room Completion
  -> Structured PostIncidentReview (Draft -> In Review -> Published) & Action Items
  -> Sanitized KnowledgeArticle Capture (Org Internal -> Approved -> Private or Public KB)
```

---

## 3. Data & Security Boundaries
- **Tenant Isolation**: Organization-scoped APIs resolve membership via `resolve_organization_for_user` and return `404` on cross-tenant lookups to prevent enumeration.
- **No Raw Telemetry Leakage**: External experts and `SupportAccessSession` inspections never receive raw `RawTelemetryRecord` payloads or secrets.
- **Frozen Evidence Snapshots**: `EvidenceShare` computes deterministic redaction summaries and hashes (`content_digest`) at approval time; newly arriving telemetry never silently expands an active expert grant.
- **Deterministic Root Cause Analysis**: `correlation_engine.py` scores candidate services using alert timelines, dependency topology (`ServiceDependency`), SLO burn spikes, error/latency anomalies, and operator feedback (`IncidentCorrelationDecision`) without hidden/fabricated metrics.
- **Unified Operations Overview (`/operations/overview/?range=1h|24h|7d|30d`)**: Aggregates service health, alerts (including permitted `linked_incident_id`), incidents (including `MTTA`, `MTTR`, `unacknowledged_incidents`, severity distribution, time-bucketed trends, affected services summary, and postmortem summary), error rate, average/p95 latency, SLO availability, dependencies, and recent timeline events behind `organization.view` and per-domain resource RBAC checks (`service.view`, `alerts.view`, `incident.view`, `telemetry.logs.view`, `telemetry.metrics.view`, `slo.view`, `dependency.view`), returning `null` rather than fabricated zero metrics when no telemetry, incident timing samples, or SLO samples exist.
