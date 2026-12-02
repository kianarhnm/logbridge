# LogBridge Phase 5.3 — Organization Monitoring Module Activation & Service Mapping

## 1. Domain Separation

LogBridge strictly separates three concepts so registering infrastructure or enabling an organization-level capability never creates unintended operational or access side effects:

1. **Service (`apps.services.models.Service`)** — A registered technical asset (for example `PostgreSQL`, `Payments API`, or `Edge Firewall`) belonging to one `Organization`. Registering a `Service` never activates any organization monitoring module or service mapping automatically.
2. **OrganizationModule (`apps.monitoring.models.OrganizationModule`)** — Tracks whether one of the six canonical monitoring modules is activated for an `Organization`. Creating an `Organization` never auto-activates any module.
3. **ServiceMonitoringModule (`apps.monitoring.models.ServiceMonitoringModule`)** — Explicitly assigns an active `OrganizationModule` to an individual `Service`. A single `Service` may have multiple canonical modules mapped simultaneously. Mapping a module never grants `Service` or `Environment` RBAC permissions or resource access grants.

---

## 2. Canonical Monitoring Modules

Defined once in `apps.rbac.catalog.CanonicalModule` and enriched in `apps.monitoring.models.CANONICAL_MONITORING_MODULES`:

| Code | Display Name | Scope Coverage |
| --- | --- | --- |
| `software` | Software | Application runtimes, APIs, services, dependencies |
| `infrastructure` | Infrastructure | Compute, hosts, containers, clusters, and hardware (no separate `hardware` module exists) |
| `database` | Database | Relational and distributed database engines and query health |
| `network` | Network | Ingress, load balancers, DNS, routing, and connectivity |
| `security` | Security | Authentication telemetry, access anomalies, vulnerability posture |
| `storage_backup` | Storage & Backup | Block/object storage capacity, I/O, snapshots, backups |

Both `OrganizationModule` and `ServiceMonitoringModule` normalize `module_code` to lowercase, reject non-canonical codes (explicitly rejecting `"hardware"` in favor of `"infrastructure"`), and enforce `CheckConstraint(module_code__in=CanonicalModule.values)` plus `UniqueConstraint` per `(organization, module_code)` and `(service, module_code)` respectively.

---

## 3. Lifecycle, History Preservation & Concurrency

- **Soft deactivation only:** Hard deletion via `.delete()` raises `ValidationError` on both `OrganizationModule` and `ServiceMonitoringModule` (and `has_delete_permission` is `False` in Django Admin).
- **Org deactivation preserves service mappings:** Deactivating an `OrganizationModule` preserves the `OrganizationModule` row and all child `ServiceMonitoringModule` rows in the database while immediately making `default_module_active_checker()`, `default_service_module_active_checker()`, `require_effective_service_module()`, and `ServiceMonitoringModule.is_effective` return inactive/denied.
- **Clean reactivation:** Reactivating a previously deactivated `OrganizationModule` or `ServiceMonitoringModule` reuses the original record (`id`, `created_at`) and restores availability without violating uniqueness constraints.
- **Canonical lock hierarchy:** All mutating domain services lock rows in deterministic order inside `transaction.atomic()` with savepoints around `IntegrityError`-sensitive writes:
  `Organization` -> `OrganizationModule` -> `Service` -> `ServiceMonitoringModule` -> `Environment` -> `OrganizationMembership` -> `ServiceAccessGrant` -> `EnvironmentAccessGrant` -> `ResourceMembershipRole`.

---

## 4. Authorization & RBAC Engine Integration

- **Minimum new implemented permissions (`apps.rbac.catalog`):**
  - `monitoring.modules.view` (`ScopeType.ORGANIZATION`, also in `NON_OPERATIONAL_READ_PERMISSION_CODES`)
  - `monitoring.modules.manage` (`ScopeType.ORGANIZATION`, seeded into `DEFAULT_ORG_ADMIN_PERMISSIONS`)
  - `service.monitoring.manage` (`ScopeType.SERVICE`)
- **Non-circular bootstrap invariant (`MODULE_BOOTSTRAP_PERMISSION_CODES`):**
  - `monitoring.modules.view`, `monitoring.modules.manage`, and `service.monitoring.manage` explicitly carry `module_code=None` and are protected in `Permission.clean()` so they can never be circularly gated by an inactive `OrganizationModule` or missing `ServiceMonitoringModule`.
  - Actual module-specific operations enforce both `OrganizationModule` (`default_module_active_checker`) and `ServiceMonitoringModule` (`default_service_module_active_checker`).
  - `POST /services/<service_id>/monitoring-modules/` checks tenant `Service` existence and `service.monitoring.manage` resource access before request-body validation.
- **Future permissions unchanged:** `monitoring.view`, `monitoring.configure`, `integration.*`, `incident.*`, and `analytics.*` remain `is_implemented=False`.
- **RBAC engine integration (`apps.rbac.resource_access` & `apps.rbac.engine`):**
  - `default_module_active_checker(organization, module_code)` queries active `OrganizationModule` records (`is_active=True`).
  - `default_service_module_active_checker(service, module_code)` verifies `not service.is_archived`, active `OrganizationModule`, and active `ServiceMonitoringModule`.
  - Both `evaluate_permission()` and `get_effective_permissions()` enforce org-level and service-level module activation gates before `membership.is_owner`, ensuring Owners, Org Admins, and granted members cannot bypass module gates.
- **Authority boundaries:**
  - Active Organization Owners have implicit access to own-org modules and service mappings while respecting org operational status, email verification, account eligibility, and module gates.
  - `Organization Admin` receives org-level `monitoring.modules.view` and `monitoring.modules.manage`, and zero automatic `Service` or `Environment` access.
  - Non-owners require explicit `ServiceAccessGrant` + compatible `SERVICE` role (`service.view` / `service.monitoring.manage`) on the specific `Service`.
  - Non-members, suspended/removed members, and cross-organization references receive `404` / `ValidationError`.

---

## 5. Organization-Scoped APIs (`/api/v1/organizations/<slug>/`)

| Method & Path | Permission | Purpose |
| --- | --- | --- |
| `GET monitoring-modules/` | `monitoring.modules.view` (`ORG`) | List all 6 canonical modules with org activation state & mapping counts |
| `POST monitoring-modules/<module_code>/activate/` | `monitoring.modules.manage` (`ORG`, operational) | Activate or reactivate canonical module for org |
| `POST monitoring-modules/<module_code>/deactivate/` | `monitoring.modules.manage` (`ORG`, operational) | Soft-deactivate org module while preserving history & mappings |
| `GET services/<service_id>/monitoring-modules/` | `service.view` (`SERVICE`, resource-scoped) | List `ServiceMonitoringModule` rows (`?include_inactive=true` supported) |
| `POST services/<service_id>/monitoring-modules/` | `service.monitoring.manage` (`SERVICE`, operational, resource-scoped) | Assign/reactivate an active org module on `Service` |
| `POST services/<service_id>/monitoring-modules/<module_code>/deactivate/` & `DELETE services/<service_id>/monitoring-modules/<module_code>/` | `service.monitoring.manage` (`SERVICE`, operational, resource-scoped) | Soft-deactivate `ServiceMonitoringModule` preserving history |
| `GET services/<service_id>/monitoring-capabilities/` | `service.view` (`SERVICE`, resource-scoped) | Inspect effective capabilities (`org_active and service_active and not archived`) |
