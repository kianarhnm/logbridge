# LogBridge Backend — Phase 5.5: Alert Engine, Rule Evaluation & Event Correlation

## 1. Domain Separation

Phase 5.5 keeps four operational concepts strictly distinct:

- **`LogEvent`** (`apps.telemetry`): Normalized, deduplicated telemetry signal ingested from external sources.
- **`AlertRule`** (`apps.alerts`): Scoped evaluation policy (`EVENT_MATCH`, `EVENT_THRESHOLD`, `ERROR_RATE`) with strict allowlisted `condition_config`.
- **`Alert`** (`apps.alerts`): Actionable, correlated signal (`OPEN`, `ACKNOWLEDGED`, `RESOLVED`, `REOPENED`) with atomic occurrence counts and cooldown state.
- **`AlertRuleEvaluation`** (`apps.alerts`): Idempotency and audit-evidence bridge linking `(AlertRule, LogEvent)` to `Alert` (or `NOT_MATCHED` / `COOLDOWN_SUPPRESSED` / `RESOLVED_RETAINED`).
- **`Incident`**: Explicitly deferred to later phases.

## 2. Rule Validation & Evaluation Semantics

- **Zero Arbitrary Expression Execution:** `apps/alerts/validators.py` validates every `condition_config` against exact allowlisted keys per `rule_type`, enforces strict types (rejecting booleans as integers and non-finite floats), and forbids reserved routing or sensitive attribute keys.
- **Deterministic Evaluation (`evaluate_alerts_for_log_event`):**
  1. Verifies operational organization, non-archived `Service` & `Environment`, and active `OrganizationModule` + `ServiceMonitoringModule` for the event's monitoring module.
  2. Selects matching active, enabled, unarchived rules (`environment=None` or `environment=log_event.environment`).
  3. Acquires canonical transaction locks (`Organization -> Service -> Environment -> AlertRule -> Alert`) and enforces per-`(rule, log_event)` idempotency via `uniq_alert_eval_rule_event`.
  4. Evaluates `EVENT_MATCH`, sliding-window `EVENT_THRESHOLD`, or sliding-window `ERROR_RATE`.

## 3. Correlation, Cooldown & Lifecycle

- **Environment Isolation:** `compute_alert_fingerprint` pins `organization_id`, `service_id`, `log_event.environment_id`, `rule_id`, `monitoring_module`, `rule_type`, and matcher dimensions. Staging and Production events never merge into a single Alert.
- **Concurrency Safety:** `Alert` enforces partial uniqueness `uniq_active_alert_correlation_fp` across `status IN ("open", "acknowledged", "reopened")`, paired with inner savepoint `IntegrityError` handling and atomic `F("occurrence_count") + 1` updates.
- **Cooldown & Reopen Policy:** Repeated signals during `cooldown_seconds` increment `occurrence_count`, update `last_detected_at` and `last_log_event`, and record `AlertRuleEvaluation(outcome="cooldown_suppressed")` without advancing `last_notified_at`. Resolved alerts remain `RESOLVED` unless `rule.reopen_on_recurrence` is explicitly `True` (creating a new `OPEN` alert once cooldown expires when `False`).
- **Explicit Lifecycle:** `OPEN`/`REOPENED -> {ACKNOWLEDGED, RESOLVED}`, `ACKNOWLEDGED -> {RESOLVED}`, `RESOLVED -> {REOPENED}`, with every mutation audited and underlying `LogEvent` records unchanged.
