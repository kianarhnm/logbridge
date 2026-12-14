# LogBridge RBAC & Resource Access Architecture (Phase 5.2 Resource Grants)

## 1. Core Design Principles

1. **Central Identity Separation (`accounts.User`)**:
   - `accounts.User` holds authentication identity only (`email`, password hash, verification state, `auth_token_version`).
   - No global `organization_role` or `expert_role` exists on `User`.
   - All organization authorization is scoped per `OrganizationMembership`.

2. **Multi-Tenant Isolation & 403 vs 404 Policy**:
   - Organization scope is ALWAYS resolved from the URL `slug` combined with the authenticated caller's `ACTIVE` `OrganizationMembership`.
   - Client-supplied `organization_id` payloads are never trusted for tenant access.
   - **404 Not Found** is returned whenever:
     - the target `Organization` slug does not exist, OR
     - the authenticated caller has no `ACTIVE` `OrganizationMembership` in that organization (non-member, `suspended`, `removed`), OR
     - a sub-resource ID (`role_id`, `membership_id`, `invitation_id`, `team_id`, `service_id`, `environment_id`, `grant_id`) does not exist within that resolved organization.
   - **403 Forbidden** is returned whenever an `ACTIVE` member of the resolved organization lacks the required permission, lacks required `is_owner` authority, lacks an effective resource access grant, attempts privilege escalation or self-role/grant modification, attempts to mutate a system role, requests an unimplemented/module-inactive capability, or attempts operational mutations on a `suspended`/`closed` organization.

---

## 2. Owner Authorization Policy (`OrganizationMembership.is_owner`)

1. **Independent of Ordinary Role Assignments**:
   - An active `is_owner=True` membership does not require an assigned `Organization Admin` role.
   - Assigning or revoking RBAC roles does not strip ownership.
2. **Strict Security Boundaries (No Blanket Bypass)**:
   - Owner **never** receives `ScopeType.PLATFORM` permissions.
   - Owner **never** bypasses account eligibility (`account_status` / `is_active`), email verification (`is_email_verified` & `email_verified_at`), or active membership status.
   - Owner **never** receives permissions with `is_active=False` or `is_implemented=False`.
   - Owner **never** receives module-bound permissions unless `module_active_checker(organization, module_code)` returns `True`.
   - Owner **never** gains cross-tenant access (`resource.organization_id == organization.id` and `environment.service_id == resource.id` are enforced).
   - Owner **never** bypasses organization lifecycle restrictions: when `organization.status` is `suspended` or `closed`, operational/mutating permissions are denied (`organization_not_operational`), while read-only inspection (`NON_OPERATIONAL_READ_PERMISSION_CODES`) remains permitted.
3. **Engine & API Parity**:
   - `evaluate_permission()`, `has_permission()`, `require_permission()`, `get_effective_permissions()`, and `GET .../authorization/me/` evaluate the exact same conditions and cannot disagree.

---

## 3. Ownership Invariants & Database Constraints

1. **Schema & Model Invariants**:
   - `uniq_active_owner_per_organization`: partial `UniqueConstraint` enforcing at most one `OrganizationMembership` with `(is_owner=True, status="active")` per organization.
   - `org_membership_owner_requires_active`: `CheckConstraint` (`Q(is_owner=False) | Q(status="active")`) guaranteeing `invited`, `suspended`, and `removed` memberships cannot hold `is_owner=True`.
   - `OrganizationMembership.clean()` and `.delete()` prevent non-active owners and direct deletion of owner memberships.
2. **PostgreSQL Limitation & Transactional Safeguards**:
   - A standard relational `UNIQUE` or `CHECK` constraint enforces *at most one* active owner (`<= 1`), whereas enforcing *at least one* active owner (`>= 1`) across parent/child tables during creation would require deferrable constraint triggers.
   - Therefore, **exactly one** active owner per operational/onboarding organization is guaranteed transactionally:
     - `create_organization()` creates the `Organization` and initial active `is_owner=True` membership atomically.
     - `transfer_organization_ownership()` acquires `select_for_update()` row locks on the `Organization`, current owner membership, and target membership inside `transaction.atomic()`, verifies operational organization + active verified target in the same org, demotes the old owner before promoting the new owner, and rolls back atomically on any failure.
     - `update_membership_lifecycle_status()` forbids suspending or removing an `is_owner=True` membership.

---

## 4. Privilege Delegation Policy

Every mutating RBAC and resource-grant service enforces `require_permission(..., require_operational=True)` transactionally at the service layer across organization role operations (**role create**, **role update**, **permission add**, **permission remove**, **role assign**, **role revoke**, **role delete**) and resource-grant operations (**grant create**, **grant revoke**, **resource role assign**, **resource role remove**):

- Non-owners cannot create `platform` roles or add `platform` permissions.
- Non-owners and owners cannot attach `is_active=False` or `is_implemented=False` permissions to roles.
- System roles (`is_system=True`) cannot be modified or deleted via organization endpoints/services.
- Non-owners cannot grant `organization.close`, cannot grant ownership, and cannot assign/revoke roles or modify grants on their own membership (`self_privilege_modification_denied`).
- Non-owners cannot create, modify, delete, add/remove permissions on, assign, or revoke any organization role containing permissions outside their own `get_effective_permissions(actor, organization)`, nor issue/modify resource grants or resource roles exceeding their own `get_effective_permissions(actor, organization, resource=..., environment=...)`.
- Non-owners cannot revoke roles from the organization owner.

---

## 5. Default Organization Roles (`ensure_default_organization_roles`)

- Provisioned idempotently inside `create_organization()`'s `transaction.atomic()` block.
- **Provisioned, NOT auto-assigned:** Default roles are created in the organization without automatically assigning them to memberships (the creator relies on `is_owner=True`; invited members start with zero RBAC permissions until explicitly assigned a role).
- Default roles seed **implemented, active** permissions only and never overwrite custom organization roles:
  - **Organization Admin (`organization-admin`)**: `organization.view`, `organization.update`, `organization.settings.manage`, `organization.members.view`, `organization.members.invite`, `organization.members.manage`, `organization.members.suspend`, `organization.members.remove`, `organization.roles.view`, `organization.roles.create`, `organization.roles.update`, `organization.roles.delete`, `organization.roles.assign`, `organization.teams.view`, `organization.teams.manage`, `organization.departments.view`, `organization.departments.manage`, `audit.view` (never `organization.close`, never implicit restricted Production access, and never unimplemented `analytics.*`).
  - **Operator (`operator`)**: `organization.view`, `organization.members.view`, `organization.teams.view`, `organization.departments.view` (planned Phase 5.3+ `monitoring.*`/`incident.*`/`evidence.*`/`knowledge.*` remain registered in catalog with `is_implemented=False` until implemented).
  - **Viewer (`viewer`)**: `organization.view`, `organization.members.view`, `organization.teams.view`, `organization.departments.view` (planned Phase 5.3+ read capabilities remain `is_implemented=False` until implemented).

---

## 6. Authorization Audit Log Integrity

- `AuthorizationAuditLog` is strictly **append-only**: model `.save()` on existing records, model `.delete()`, `QuerySet.update()`, `QuerySet.delete()`, and Django Admin add/change/delete operations are blocked.
- API access (`GET /api/v1/organizations/{slug}/audit-logs/` and `GET /api/v1/organizations/{slug}/audit-logs/export/`) is read-only, gated by `audit.view`, and strictly tenant-scoped. Query filters support `outcome`, `action`, `actor`, `target_type`, `target_id`, `start_date`, `end_date`, `search` (including `correlation_id`), and `ordering`.
- The export endpoint supports `export_format=csv|json` (capped at `MAX_AUDIT_EXPORT_ROWS = 1000`), neutralizes spreadsheet formula prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`) via `_csv_safe()` in CSV output, and appends an `audit.exported` entry for compliance traceability.
- Audit metadata passes through `_sanitize_audit_metadata()` so keys containing `password`, `token`, `secret`, `credential`, `authorization`, `cookie`, or `private_key` are never persisted.
- `SUCCESS` events commit inside the mutating `transaction.atomic()` block (so rolled-back transactions never emit false success events); `DENIED` events for active-member privileged rejections are written outside rolled-back blocks with actor, organization, action, target, outcome, and correlation ID.
- Phase 5.2 audit actions: `service_access.granted`, `service_access.revoked`, `environment_access.granted`, `environment_access.revoked`, `resource_role.assigned`, `resource_role.removed` (plus corresponding `*_denied` actions).

---

## 7. Roles, Phase 5.2 Resource Access Grants & 6-Module Architecture

- **Role** answers *"What actions can this membership perform?"*; **`ServiceAccessGrant` / `EnvironmentAccessGrant`** answer *"On which `Service` or `Environment`?"*; **`ResourceMembershipRole`** links a resource grant to compatible `SERVICE` or `ENVIRONMENT` roles; **`TeamMembership`** and **`Service.owner_team`** remain structural metadata only and never grant permissions.
- **Database Grant Models (`apps/rbac/models.py`)**:
  - `ServiceAccessGrant`: links active `OrganizationMembership` + same-org `Service`, with `granted_by`, optional `expires_at`, `revoked_at`, `revoked_by`, partial uniqueness for active unrevoked grants (`uniq_active_service_access_grant`) preserving historical revocations, and hard-deletion blocked.
  - `EnvironmentAccessGrant`: links active `OrganizationMembership` + `Environment`, requires an active unexpired parent `ServiceAccessGrant`, preserves revocation history (`uniq_active_environment_access_grant`), and blocks hard deletion.
  - `ResourceMembershipRole`: XOR FK (`chk_resource_role_single_grant`) referencing either `service_access_grant` (`SERVICE`-scoped roles only) or `environment_access_grant` (`ENVIRONMENT`-scoped roles only).
  - **Expired Grant Replacement Lifecycle**: Because PostgreSQL partial unique constraints (`revoked_at IS NULL`) cannot evaluate `NOW()`, `grant_service_access()` and `grant_environment_access()` lock existing unrevoked rows under `select_for_update()`, archive expired unrevoked rows (`expires_at <= now`) by transitioning `revoked_at=now, revoked_by=actor` with an audit log (`reason="expired_grant_replaced"`), preserve historical `ResourceMembershipRole` rows on the archived grant without migrating them to the replacement grant, and reject replacement if an unexpired grant already exists.
  - **Canonical Lock Ordering, Validation & Constraint Savepoints**: All mutating grant/role services invoke `full_clean()` explicitly prior to saving and acquire row locks strictly in the canonical hierarchy `Service -> Environment -> OrganizationMembership -> ServiceAccessGrant -> EnvironmentAccessGrant -> ResourceMembershipRole` inside `transaction.atomic()`. Because `select_for_update()` cannot lock a non-existent row on first-time grant issuance, existing parent rows (`Service` / `Environment` / `OrganizationMembership`) serialize concurrent writers while partial DB unique constraints (`uniq_active_service_access_grant`, `uniq_active_environment_access_grant`, `uniq_resource_role_*`) act as the final backstop, with inner `transaction.atomic()` savepoints around inserts converting any `IntegrityError` cleanly into a controlled `400 ValidationError` and rolling back the outer mutation atomically.
- **Policy Evaluation (`DatabaseResourceAccessPolicy` & `apps/rbac/engine.py`)**:
  - Active Organization Owners retain centralized implicit same-org access to all `Service` and `Environment` resources (including restricted `Production` and `service.access.manage` / `environment.access.manage`) subject to account, email verification, active membership, tenant, lifecycle, implementation, and module checks.
  - For non-owners (including `Organization Admin`), resource access evaluates `DatabaseResourceAccessPolicy` + `ResourceMembershipRole` on active/unexpired grants:
    - All environment checks require an active, unexpired parent `ServiceAccessGrant`.
    - Unrestricted environments (`is_restricted=False`, e.g., `Development`/`Staging`) inherit from effective `SERVICE`-scoped roles on the parent grant and/or explicit `ENVIRONMENT`-scoped roles on an active `EnvironmentAccessGrant`, while strictly filtering evaluated permissions to `ENVIRONMENT`-compatible scopes (`environment is not None` never exposes `SERVICE`-scoped permissions).
    - Restricted environments (`is_restricted=True`, default for `Production`) require all 4 gates: valid parent `ServiceAccessGrant` + explicit active/unexpired `EnvironmentAccessGrant` + compatible `ENVIRONMENT`-scoped role assigned to that grant + active/implemented permission.
    - Revoked (`revoked_at IS NOT NULL`) or expired (`expires_at <= now`) grants drop effective access immediately at evaluation time without relying on background jobs.
  - `DefaultResourceAccessPolicy` remains fail-closed when instantiated or tested standalone.
- **Permission Activation (`apps/rbac/catalog.py`)**: Phase 5.2 marks `service.access.manage` (`SERVICE`) and `environment.access.manage` (`ENVIRONMENT`) as `is_implemented=True`; unrelated monitoring/incident/marketplace/billing permissions remain `is_implemented=False`.
- Six canonical modules (`CanonicalModule`): `software`, `infrastructure`, `database`, `network`, `security`, `storage_backup`. Module-bound permissions fail closed via `default_module_active_checker` until Phase 5.3 implements module activation.
