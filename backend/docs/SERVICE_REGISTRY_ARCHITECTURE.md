# LogBridge Service Registry & Environment Architecture (Phase 5.2)

## 1. Domain Scope & Boundaries

`apps.services` introduces the technical asset foundation for LogBridge:

- **`Service`**: Technical component registered within exactly one `Organization`.
- **`Environment`**: Deployment context belonging strictly to one `Service` and deriving its `Organization` through `service.organization`.
- **`ServiceDependency`**: Directed dependency edge (`source_service` depends on `target_service`) within a single `Organization`.

Phase 5.2 extends `apps.rbac` to authorize member access on those resources:

- **`ServiceAccessGrant`**, **`EnvironmentAccessGrant`**, **`ResourceMembershipRole`**, and **`DatabaseResourceAccessPolicy`**.

Deferred to later phases:

- **Phase 5.3+**: Monitoring module activation (`OrganizationModule`, `ServiceMonitoringModule`), alert ingestion, incidents, and expert collaboration.

---

## 2. Core Data Models & Invariants

### `Service` (`services_service`)
- **Tenancy**: `organization` (`PROTECT`, required). All queries resolve the tenant from the URL `slug` + caller's `ACTIVE` `OrganizationMembership`.
- **Uniqueness**: `(organization, slug)` and `(organization, name)` are unique at both model validation and database constraint layers.
- **Metadata Only (`owner_team`)**: `owner_team` references an `organizations.Team` validated to share `organization_id`. Membership in `owner_team` **never** grants RBAC or resource permissions.
- **Archival Lifecycle**: Services cannot be hard-deleted (`Service.delete()` raises `ValidationError`); decommissioned services transition to `lifecycle_status="archived"`, which prevents edits, new environments, or new dependencies.

### `Environment` (`services_environment`)
- **Parent Derivation**: `Environment` holds a `PROTECT` foreign key to `Service` and exposes `organization` / `organization_id` properties derived directly from `service.organization` (avoiding redundant organization denormalization).
- **Uniqueness**: `(service, slug)` and `(service, name)` are unique.
- **Production Restriction Default**: Creating a `production` environment sets `is_restricted=True` by default unless explicitly overridden (`development`, `staging`, and `custom` default to `is_restricted=False`).
- **Archival Lifecycle**: Hard deletion is blocked; `lifecycle_status="archived"` prevents further modifications or duplicate archival.

### `ServiceDependency` (`services_service_dependency`)
- **Direction Semantics**: `source_service` **depends on** `target_service` (`source_service -> target_service`).
- **Graph Invariants**:
  - Self-dependencies are blocked by `chk_service_dependency_no_self` and model `clean()`.
  - Duplicate `(source_service, target_service)` edges are blocked by `uniq_service_dependency_pair`.
  - Both services must belong to the same `Organization` and neither may be `archived` when creating an edge.
  - Transitive cycles (`target_service` can already reach `source_service`) are rejected before insert.
  - **Concurrency Safety**: `create_service_dependency()` locks the `Organization` row (`select_for_update()`) plus both `Service` rows in deterministic PK order inside `transaction.atomic()` before running BFS reachability (`dependency_path_exists()`).

---

## 3. RBAC Catalog & Phase 5.2 Resource Grant Authorization

All ten Service Registry & Access Grant permissions are marked `is_implemented=True` in `apps/rbac/catalog.py`:

- `service.create` (`organization`)
- `service.view`, `service.update`, `service.delete`, `service.access.manage` (`service`)
- `environment.create` (`service`)
- `environment.view`, `environment.update`, `environment.delete`, `environment.access.manage` (`environment`)

`service.view` and `environment.view` remain in `NON_OPERATIONAL_READ_PERMISSION_CODES` so read-only visibility remains consistent on suspended/closed organizations. Monitoring/incident/marketplace/billing permissions remain `is_implemented=False`.

### Phase 5.2 Authorization Behavior (`DatabaseResourceAccessPolicy` & `apps/rbac/engine.py`)

`apps/services/views.py` and `apps/rbac/views.py` evaluate all requests through the centralized RBAC engine backed by `DatabaseResourceAccessPolicy`:

1. **Active Organization Owner**: Holds centralized implicit access to all `Service` and `Environment` resources (including `is_restricted=True` Production environments and access-grant management) belonging to their own organization—while enforcing account eligibility, email verification, active membership, tenant boundaries, organization lifecycle limits (`suspended`/`closed` blocks operational mutations), implemented permissions, and module activation gates. Cross-tenant resources fail closed.
2. **Organization Admin & Non-Owner Members**: Organization-level administrative roles do **not** grant automatic access to restricted Production environments or resource-scoped endpoints:
   - Non-owner Service access requires an active, unexpired `ServiceAccessGrant` **and** at least one `ResourceMembershipRole` holding an active, compatible `SERVICE`-scoped role that grants the requested permission.
   - Unrestricted environments (`is_restricted=False`, e.g., `Development`/`Staging`) require a valid parent `ServiceAccessGrant` and authorize via inherited `SERVICE`-scoped roles on the parent grant and/or explicit `ENVIRONMENT`-scoped roles on an active `EnvironmentAccessGrant`, strictly filtering evaluated permissions to `ENVIRONMENT`-compatible scopes (`environment is not None` never exposes `SERVICE`-scoped permissions).
   - Restricted environments (`is_restricted=True`, default for `Production`) require all 4 conditions: (a) valid parent `ServiceAccessGrant`, (b) explicit active unexpired `EnvironmentAccessGrant`, (c) compatible `ENVIRONMENT`-scoped role assigned via `ResourceMembershipRole`, and (d) active, implemented permission.
   - Revoked (`revoked_at IS NOT NULL`) or expired (`expires_at <= now`) grants fail closed immediately without background jobs; replacing an expired grant atomically archives the expired grant out of `revoked_at IS NULL` while preserving history and never carries over old role assignments.
   - `GET /api/v1/organizations/{slug}/services/` and `.../environments/` allow callers authorized either at org/parent level OR via active resource grants, returning strictly the resources they have permission to view (or `403` when unauthorized for all).
3. **Access Grant Endpoints (`/api/v1/organizations/{slug}/`)**:
   - `GET/POST /services/{service_id}/access-grants/`, `GET /services/{service_id}/access-grants/{grant_id}/`, `POST .../revoke/`, `POST .../roles/`, `DELETE .../roles/{role_id}/`
   - `GET/POST /environments/{environment_id}/access-grants/`, `GET /environments/{environment_id}/access-grants/{grant_id}/`, `POST .../revoke/`, `POST .../roles/`, `DELETE .../roles/{role_id}/`
   - Non-owners holding `service.access.manage` or `environment.access.manage` remain bound by delegation ceilings and cannot modify their own grants.
4. **Dual-Endpoint Dependency Authorization**: Listing, creating, and deleting a `ServiceDependency` validate access to **both** `source_service` and `target_service`; dependencies targeting an ungranted service are hidden from `list_service_dependencies()` and rejected (`403`) on create/delete.
5. **Tenant Isolation (`404`)**: Non-members, suspended/removed memberships, unknown slugs, and cross-tenant IDs always return `404 Not Found`.

---

## 4. Audit Logging

All mutating service and resource-grant operations write `AuthorizationAuditLog` entries inside the same `transaction.atomic()` block:

- `service.created`, `service.updated`, `service.archived`
- `environment.created`, `environment.updated`, `environment.archived`
- `service_dependency.created`, `service_dependency.deleted`
- `service_access.granted`, `service_access.revoked`
- `environment_access.granted`, `environment_access.revoked`
- `resource_role.assigned`, `resource_role.removed`
