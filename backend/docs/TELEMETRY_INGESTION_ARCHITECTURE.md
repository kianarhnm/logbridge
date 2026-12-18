# LogBridge Backend — Phase 5.4: Telemetry Ingestion Foundation Architecture

## 1. Scope & Architectural Boundaries

Phase 5.4 establishes the foundational telemetry ingestion pipeline in `apps.telemetry` for LogBridge while strictly preserving all Phase 1–5.3.1 guarantees:

- **Initial Ingestion Source:** Authenticated **Generic Webhook** only (`POST /api/v1/telemetry/webhooks/generic/`).
- **Initial Monitoring Domain:** `CanonicalModule.SOFTWARE` only.
- **Explicitly Deferred:** External connectors (e.g., Sentry), alert rules, incidents, evidence sanitization, expert collaboration, billing, and frontend UI changes.

## 2. Domain Models (`backend/apps/telemetry/models.py`)

1. **`IngestionCredential`** (`telemetry_ingestion_credential`)
   - Scoped strictly to `(organization, service, environment)` with `source_type="generic_webhook"` and `monitoring_module="software"` enforced by `clean()` and database `CheckConstraint`s.
   - Public non-secret `key_id` (`lbi_<24 hex>`) and one-way SHA-256 `secret_hash` of a 256-bit random secret verified in constant time (`hmac.compare_digest`).
   - Plaintext secret is returned **only once** upon creation or rotation and is never persisted, returned on read endpoints, or written to audit metadata.
   - Lifecycle statuses: `ACTIVE`, `REVOKED`, `ROTATED` with partial uniqueness `uniq_active_ingestion_cred_org_name` on `(organization, name)` where `status="active"`. Hard deletion is blocked.

2. **`RawTelemetryRecord`** (`telemetry_raw_record`)
   - Private audit and staging record created once a webhook request passes authentication, header/content-type checks, byte-size bounds (`<= 65,536` bytes), and structural JSON depth/key limits.
   - Stores validated JSON `payload`, `payload_bytes`, `payload_hash` (SHA-256), `received_at`, `attempt_count`, and lifecycle `processing_status` (`RECEIVED`, `PROCESSED`, `DUPLICATE`, `FAILED`), plus `failure_reason_code` and `failure_detail` on failure.
   - Never stores `Authorization`, `X-LogBridge-Secret`, or other authentication headers, and is never exposed via unauthenticated or unrestricted org endpoints. Hard deletion is blocked.

3. **`LogEvent`** (`telemetry_log_event`)
   - Normalized, deduplicated, tenant-isolated structured software event linked to `(organization, service, environment, raw_record)`.
   - Fields: `source`, `source_event_id`, `event_type`, `severity` (`debug`, `info`, `warning`, `error`, `critical`), `message`, `occurred_at`, `received_at`, sanitized `attributes`, and 64-character SHA-256 `fingerprint`.
   - Protected by `UniqueConstraint(fields=["organization", "service", "environment", "fingerprint"], name="uniq_log_event_dedup_fingerprint")` and hard-delete protection.

## 3. Dual Authorization Model: Human RBAC vs. Machine Ingestion Policy

- **Human Credential Management:** Managed under `/api/v1/organizations/<slug>/ingestion-credentials/` using centralized RBAC (`telemetry.credentials.view` and `telemetry.credentials.manage` at `ScopeType.ENVIRONMENT`), preserving strict tenant isolation, Owner implicit access, explicit `ServiceAccessGrant` / `EnvironmentAccessGrant` rules (including restricted Production environments), and `Organization Admin` non-escalation.
- **Machine Telemetry Ingestion:** Evaluated explicitly via `evaluate_machine_ingestion_policy(credential)` — separate from `OrganizationMembership` RBAC. Ingestion succeeds **only** when:
  1. `IngestionCredential` is `ACTIVE` (`revoked_at is None`), `source_type == "generic_webhook"`, and `monitoring_module == "software"`.
  2. `Organization.is_operational` is `True` (`ACTIVE`).
  3. Target `Service` and `Environment` belong to the credential's tenant and neither is `ARCHIVED`.
  4. `OrganizationModule(organization, "software", is_active=True)` is active.
  5. `ServiceMonitoringModule(service, "software", is_active=True)` is assigned and active.

Tenant, `Service`, and `Environment` routing for `RawTelemetryRecord` and `LogEvent` is resolved **exclusively** from the authenticated `IngestionCredential`; any tenant/service/environment identifiers sent in the webhook JSON body are ignored for routing and stripped from `LogEvent.attributes`.

## 4. Pipeline & Deduplication Mechanics

1. **Credential Auth:** Header-only extraction (`Authorization: Bearer <key_id>.<secret>` or `X-LogBridge-Key-Id` + `X-LogBridge-Secret` / `Bearer <secret>`). Query-string credentials fail immediately (`401`).
2. **Request Validation:** Enforces `application/json` (`415`), non-empty body `<= 64 KiB` (`413`), optional `X-LogBridge-Timestamp` skew window (`-30d` to `+300s`), strict UTF-8 JSON without `NaN`/`Infinity`, object root, depth `<= 16`, and total keys `<= 256` (`400`).
3. **Raw Record Persistence (Commit Boundary 1):** Persists `RawTelemetryRecord(RECEIVED)` and updates `credential.last_used_at` so downstream failures are always preserved diagnostically.
4. **Policy & Normalization:** Evaluates `evaluate_machine_ingestion_policy`, normalizes fields, validates `occurred_at` within `[-30d, +300s]`, and strips reserved routing keys and secret-bearing keys from `attributes`. Failures mark `RawTelemetryRecord` as `FAILED` with no `LogEvent` created. Retryable causes (`module_inactive`, `service_module_inactive`, `organization_not_operational`) can be replayed via `reprocess_raw_telemetry_record`; malformed payload errors cannot.
5. **Deterministic Deduplication (Commit Boundary 2):** Uses `source_event_id` when present (or normalized content digest otherwise) scoped to `(organization_id, service_id, environment_id, source)` inside an inner savepoint (`transaction.atomic()`) guarded by `uniq_log_event_dedup_fingerprint`. Sequential or concurrent duplicates transition the new `RawTelemetryRecord` to `DUPLICATE` and return `200 OK` referencing the existing `LogEvent`.

## 5. Phase 4.6 Extension — OTLP Traces (`TraceSpan`) & Observability Queries

- **OTLP Traces Ingestion (`POST /api/v1/otlp/v1/traces`):** Accepts Protobuf (`ExportTraceServiceRequest`) and JSON (`resourceSpans`) up to `MAX_OTLP_SPANS_PER_BATCH = 500`, validates credential scope and `integration.config.enable_traces`, normalizes spans into immutable `TraceSpan` (`telemetry_trace_span`), and enforces idempotency via `uniq_telemetry_trace_span_fp`.
- **SQL-Level RBAC Enforcement:** `list_log_events`, `list_metric_series`, and all `/observability/*` analytical services (`observability.py`) compute permitted `environment_id` lists from `(Service, Environment)` RBAC before query slicing or aggregation, ensuring hidden restricted environments never leak or truncate visible rows.

