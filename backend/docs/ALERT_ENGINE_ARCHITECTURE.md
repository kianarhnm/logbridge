# LogBridge Backend — Phase 5.5: Alert Engine, Rule Evaluation & Event Correlation

## 1. Domain Separation

Phase 5.5 keeps four operational concepts strictly distinct:

- **`LogEvent`** (`apps.telemetry`): Normalized, deduplicated telemetry signal ingested from external sources.
- **`AlertRule`** (`apps.alerts`): Scoped evaluation policy (`event_match`, `event_threshold`, `error_rate`, `metric_threshold`, `slo_burn_rate`, `slo_compliance`, `service_health`) with strict allowlisted `condition_config`, `routing_config`, and `grouping_config`.
- **`AlertSuppressionRule`** (`apps.alerts`): Scheduled maintenance window scoped strictly by Organization, Service, Environment, Rule, or Module with critical/security guardrails and audit-only revocation.
- **`Alert`** (`apps.alerts`): Actionable, correlated signal (`OPEN`, `ACKNOWLEDGED`, `SNOOZED`, `RESOLVED`, `REOPENED`) with atomic occurrence counts, cooldown state, team/member routing, escalation level, and `group_key`.
- **`AlertRuleEvaluation`** (`apps.alerts`): Idempotency and audit-evidence bridge linking `(AlertRule, signal)` to `Alert` across outcomes (`not_matched`, `created_alert`, `updated_alert`, `cooldown_suppressed`, `maintenance_suppressed`, `snooze_suppressed`, `insufficient_telemetry`, `reopened_alert`, `resolved_retained`, `auto_resolved`) and sources (`telemetry`, `slo_evaluation`, `service_health`, `manual_evaluation`).

## 2. Rule Validation & Evaluation Semantics

- **Zero Arbitrary Expression Execution:** `apps/alerts/validators.py` validates every `condition_config`, `routing_config`, and `grouping_config` against exact allowlisted keys per `rule_type`, enforces strict types (rejecting booleans as integers and non-finite floats), and forbids reserved routing or sensitive attribute keys.
- **Deterministic Evaluation & Fail-Closed Guardrails:**
  1. Verifies operational organization, non-archived `Service` & `Environment`, and active `OrganizationModule` + `ServiceMonitoringModule` for the signal's monitoring module.
  2. Selects matching active, enabled, unarchived rules (`environment=None` or `environment=signal.environment`) and acquires canonical transaction locks (`Organization -> Service -> Environment -> AlertRule -> Alert`).
  3. Evaluates telemetry (`event_match`, `event_threshold`, `error_rate`, `metric_threshold`) and reliability/health signals (`slo_burn_rate`, `slo_compliance`, `service_health`), gating on `sustained_seconds` / `consecutive_breaches` and failing closed (`insufficient_telemetry`) on missing, non-finite, negative, or insufficient data.

## 3. Correlation, Suppression, Routing & Lifecycle

- **Environment & Dimension Isolation:** `compute_alert_fingerprint` pins `organization_id`, `service_id`, `environment_id`, `rule_id`, `monitoring_module`, `rule_type`, and matcher / `correlation_dimensions` keys. Staging and Production events never merge into a single Alert.
- **Concurrency Safety:** `Alert` enforces partial uniqueness `uniq_active_alert_correlation_fp` across `status IN ("open", "acknowledged", "snoozed", "reopened")`, paired with inner savepoint `IntegrityError` handling and atomic `F("occurrence_count") + 1` updates.
- **Suppression, Snooze & Escalation:** Active `AlertSuppressionRule` windows record `maintenance_suppressed` without paging (blocked for security signals and guarded for `critical` alerts), operator `snooze` records `snooze_suppressed` until `snoozed_until` expires (auto-reopening on active breach), and overdue/manual escalation advances `escalation_level` up to `MAX_ESCALATION_LEVEL=5`.
- **RBAC-Filtered Grouping & Lifecycle:** Explicit lifecycle transitions (`OPEN`/`REOPENED -> {ACKNOWLEDGED, SNOOZED, RESOLVED}`, `ACKNOWLEDGED -> {SNOOZED, RESOLVED}`, `SNOOZED -> {OPEN/REOPENED via unsnooze or expiry, RESOLVED}`, `RESOLVED -> {REOPENED}`) are audited alongside `assign` and `escalate`; `/alerts/groups/` aggregates by `service`, `dependency_cluster`, `incident`, `rule`, or `group_key` without leaking hidden services, environments, or incidents.

