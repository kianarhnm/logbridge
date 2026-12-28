"""Authoritative LogBridge permission catalog, canonical modules, and default roles."""

from __future__ import annotations

from dataclasses import dataclass

from django.db import models


class CanonicalModule(models.TextChoices):
    """Six canonical LogBridge monitoring modules (Hardware belongs inside Infrastructure)."""

    SOFTWARE = "software", "Software"
    INFRASTRUCTURE = "infrastructure", "Infrastructure"
    DATABASE = "database", "Database"
    NETWORK = "network", "Network"
    SECURITY = "security", "Security"
    STORAGE_BACKUP = "storage_backup", "Storage & Backup"


class ScopeType(models.TextChoices):
    """Role and permission architectural scopes."""

    PLATFORM = "platform", "Platform"
    ORGANIZATION = "organization", "Organization"
    SERVICE = "service", "Service"
    ENVIRONMENT = "environment", "Environment"


@dataclass(frozen=True, slots=True)
class PermissionSpec:
    """Immutable source-of-truth definition for a LogBridge permission."""

    code: str
    name: str
    description: str
    category: str
    scope_type: str = ScopeType.ORGANIZATION
    module_code: str | None = None
    is_implemented: bool = False


# Permissions reserved strictly for organization owner (never delegated to Org Admin).
OWNER_ONLY_PERMISSION_CODES: frozenset[str] = frozenset({"organization.close"})

# Explicit, narrowly scoped bootstrap invariant: permissions that activate or
# assign monitoring modules must NEVER carry a module_code gate themselves,
# preventing circular authorization when an organization has 0 active modules or
# a service has 0 module mappings. Actual module-specific operations remain gated.
MODULE_BOOTSTRAP_PERMISSION_CODES: frozenset[str] = frozenset(
    {
        "monitoring.modules.view",
        "monitoring.modules.manage",
        "service.monitoring.manage",
    }
)

# Read-only inspection permissions that remain available when an organization is
# suspended or closed so historical records and audit trails can still be viewed.
NON_OPERATIONAL_READ_PERMISSION_CODES: frozenset[str] = frozenset(
    {
        "organization.view",
        "organization.members.view",
        "organization.roles.view",
        "organization.teams.view",
        "organization.departments.view",
        "monitoring.modules.view",
        "service.view",
        "environment.view",
        "telemetry.credentials.view",
        "telemetry.logs.view",
        "telemetry.metrics.view",
        "integration.view",
        "alert_rules.view",
        "alerts.view",
        "incident.view",
        "incident.timeline.view",
        "evidence.view",
        "expert_request.view",
        "knowledge.view",
        "analytics.view",
        "slo.view",
        "dependency.view",
        "dependency.analyze",
        "change.view",
        "audit.view",
        "asset.view",
        "technical_case.view",
        "compliance.view",
        "remediation.view",
    }
)

# Compatibility mapping: which role scopes can hold permissions of a given scope_type.
ROLE_SCOPE_COMPATIBLE_PERMISSION_SCOPES: dict[str, frozenset[str]] = {
    ScopeType.PLATFORM: frozenset({ScopeType.PLATFORM}),
    ScopeType.ORGANIZATION: frozenset(
        {ScopeType.ORGANIZATION, ScopeType.SERVICE, ScopeType.ENVIRONMENT}
    ),
    ScopeType.SERVICE: frozenset({ScopeType.SERVICE, ScopeType.ENVIRONMENT}),
    ScopeType.ENVIRONMENT: frozenset({ScopeType.ENVIRONMENT}),
}


PERMISSION_CATALOG: tuple[PermissionSpec, ...] = (
    # Platform-reserved permissions (never assignable to organization roles)
    PermissionSpec(
        code="platform.organizations.manage",
        name="Manage Platform Organizations",
        description="Platform-level administration across tenant organizations.",
        category="platform",
        scope_type=ScopeType.PLATFORM,
        is_implemented=True,
    ),
    PermissionSpec(
        code="platform.audit.view",
        name="View Platform Audit Logs",
        description="Inspect platform-wide compliance and security audit streams.",
        category="platform",
        scope_type=ScopeType.PLATFORM,
        is_implemented=True,
    ),
    # Organization
    PermissionSpec(
        code="organization.view",
        name="View Organization",
        description="View organization profile and status.",
        category="organization",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.update",
        name="Update Organization",
        description="Update permitted organization profile metadata.",
        category="organization",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.settings.manage",
        name="Manage Organization Settings",
        description="Configure organization-wide operational preferences.",
        category="organization",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.close",
        name="Close Organization",
        description="Close the organization while preserving historical records (owner only).",
        category="organization",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # Membership
    PermissionSpec(
        code="organization.members.view",
        name="View Organization Members",
        description="List members and membership status within the organization.",
        category="membership",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.members.invite",
        name="Invite Organization Members",
        description="Issue and revoke organization invitations.",
        category="membership",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.members.manage",
        name="Manage Organization Members",
        description="Update organization member status and lifecycle records.",
        category="membership",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.members.suspend",
        name="Suspend Organization Members",
        description="Suspend active non-owner organization memberships.",
        category="membership",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.members.remove",
        name="Remove Organization Members",
        description="Remove non-owner memberships from active tenant access.",
        category="membership",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # Roles and permissions
    PermissionSpec(
        code="organization.roles.view",
        name="View Organization Roles",
        description="Inspect organization roles, permissions, and member role assignments.",
        category="roles",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.roles.create",
        name="Create Custom Organization Roles",
        description="Create custom organization roles from catalog permissions.",
        category="roles",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.roles.update",
        name="Update Custom Organization Roles",
        description="Modify custom organization role metadata and permissions.",
        category="roles",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.roles.delete",
        name="Delete Custom Organization Roles",
        description="Delete unused custom organization roles.",
        category="roles",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.roles.assign",
        name="Assign Organization Roles",
        description="Assign or revoke organization roles on active memberships.",
        category="roles",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # Teams and departments
    PermissionSpec(
        code="organization.teams.view",
        name="View Teams",
        description="List teams and team memberships within the organization.",
        category="structure",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.teams.manage",
        name="Manage Teams",
        description="Create teams and assign organization members to teams.",
        category="structure",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.departments.view",
        name="View Departments",
        description="List departments within the organization.",
        category="structure",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        code="organization.departments.manage",
        name="Manage Departments",
        description="Create and manage departments within the organization.",
        category="structure",
        scope_type=ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # Services (Phase 5.1 & 5.2 implemented)
    PermissionSpec("service.view", "View Services", "View permitted technical services.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("service.create", "Create Services", "Register new technical services.", "services", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("service.update", "Update Services", "Update technical service definitions.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("service.delete", "Delete Services", "Archive or remove technical services.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("service.access.manage", "Manage Service Access", "Grant or revoke service-level access grants.", "services", ScopeType.SERVICE, is_implemented=True),
    # Service Dependencies & Impact Analysis
    PermissionSpec("dependency.view", "View Service Dependencies", "View service dependency topology, upstream/downstream maps, and history.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("dependency.create", "Create Service Dependencies", "Configure manual service dependencies or promote observed telemetry dependencies.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("dependency.update", "Update Service Dependencies", "Edit service dependency metadata, protocol, type, or active state.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("dependency.archive", "Archive Service Dependencies", "Archive historical service dependencies without losing audit trail.", "services", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("dependency.analyze", "Analyze Dependency Impact", "Run blast-radius and upstream/downstream impact analysis across services, incidents, and SLOs.", "services", ScopeType.SERVICE, is_implemented=True),
    # Environments (Phase 5.1 & 5.2 implemented)
    PermissionSpec("environment.view", "View Environments", "View permitted service environments.", "environments", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("environment.create", "Create Environments", "Create service environments.", "environments", ScopeType.SERVICE, is_implemented=True),
    PermissionSpec("environment.update", "Update Environments", "Update environment settings.", "environments", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("environment.delete", "Delete Environments", "Decommission service environments.", "environments", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("environment.access.manage", "Manage Environment Access", "Grant or revoke environment access restrictions.", "environments", ScopeType.ENVIRONMENT, is_implemented=True),
    # Monitoring modules (Phase 5.3 implemented; telemetry/integrations stay future)
    PermissionSpec(
        "monitoring.modules.view",
        "View Monitoring Modules",
        "View canonical monitoring modules and organization module activation status.",
        "monitoring",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "monitoring.modules.manage",
        "Manage Monitoring Modules",
        "Activate or deactivate canonical monitoring modules for an organization.",
        "monitoring",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "service.monitoring.manage",
        "Manage Service Monitoring Modules",
        "Assign or deactivate active organization monitoring modules on a technical service.",
        "monitoring",
        ScopeType.SERVICE,
        is_implemented=True,
    ),
    # Telemetry ingestion credentials (Phase 5.4 implemented)
    PermissionSpec(
        "telemetry.credentials.view",
        "View Ingestion Credentials",
        "View ingestion credential metadata (without secrets) for permitted services and environments.",
        "telemetry",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "telemetry.credentials.manage",
        "Manage Ingestion Credentials",
        "Create, rotate, and revoke ingestion credentials for permitted services and environments.",
        "telemetry",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "telemetry.logs.view",
        "View Telemetry Logs",
        "View normalized software log events (without raw payloads) for permitted services and environments.",
        "telemetry",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "telemetry.metrics.view",
        "View Telemetry Metrics",
        "View ingested software metric series and metric points for permitted services and environments.",
        "telemetry",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # Alert Engine & Rules (Phase 5.5 implemented)
    PermissionSpec(
        "alert_rules.view",
        "View Alert Rules",
        "View configured alert rules for permitted services and environments.",
        "alerts",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "alert_rules.manage",
        "Manage Alert Rules",
        "Create, update, enable, disable, and archive alert rules for permitted services and environments.",
        "alerts",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "alerts.view",
        "View Alerts",
        "View detected alerts for permitted services and environments.",
        "alerts",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "alerts.manage",
        "Manage Alerts",
        "Acknowledge, resolve, and reopen alerts for permitted services and environments.",
        "alerts",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # Monitoring and integrations (Phase 5.7 OpenTelemetry implemented; future monitoring.view/configure kept unimplemented)
    PermissionSpec("monitoring.view", "View Monitoring", "View telemetry and monitoring summaries.", "monitoring", ScopeType.ENVIRONMENT),
    PermissionSpec("monitoring.configure", "Configure Monitoring", "Configure alerts, rules, and monitoring thresholds.", "monitoring", ScopeType.ENVIRONMENT),
    PermissionSpec(
        "integration.view",
        "View Integrations",
        "View connected operational tool integrations and health status for permitted services and environments.",
        "monitoring",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "integration.create",
        "Create Integrations",
        "Connect external monitoring integrations for permitted services and environments.",
        "monitoring",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "integration.update",
        "Update Integrations",
        "Update tool integration configuration and run connection checks for permitted services and environments.",
        "monitoring",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "integration.delete",
        "Delete Integrations",
        "Disconnect tool integrations.",
        "monitoring",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "integration.secret.manage",
        "Manage Integration Secrets",
        "Create, rotate, and revoke integration ingestion credentials for permitted services and environments.",
        "monitoring",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # Incidents (Phase 2 Incident Management implemented including reopen on regression)
    PermissionSpec("incident.view", "View Incidents", "View incidents for granted services/environments.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.create", "Create Incidents", "Open new operational incidents.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.update", "Update Incidents", "Update incident metadata and severity.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.assign", "Assign Incidents", "Assign incident owners and responders.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.acknowledge", "Acknowledge Incidents", "Acknowledge active incidents.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.investigate", "Investigate Incidents", "Analyze telemetry and log evidence during investigation.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.resolve", "Resolve Incidents", "Mark incidents resolved with root-cause summary.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.close", "Close Incidents", "Close verified resolved incidents.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.reopen", "Reopen Incidents", "Reopen resolved or closed incidents on regression.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.timeline.view", "View Incident Timeline", "Inspect chronological incident audit and investigation events.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("incident.timeline.create", "Add Incident Notes", "Append investigation notes to active or resolved incident timelines.", "incidents", ScopeType.ENVIRONMENT, is_implemented=True),
    # Privacy and expert collaboration (Phase 2.2 + 3.1 open marketplace proposals implemented)
    PermissionSpec("evidence.view", "View Evidence", "Inspect collected incident evidence.", "collaboration", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("evidence.sanitize", "Sanitize Evidence", "Redact sensitive secrets and PII in evidence artifacts.", "collaboration", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("evidence.approve", "Approve Evidence", "Approve sanitized evidence artifacts for external expert sharing.", "collaboration", ScopeType.ENVIRONMENT, is_implemented=True),
    PermissionSpec("expert_request.view", "View Expert Requests", "View expert collaboration requests.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("expert_request.create", "Create Expert Requests", "Create scoped expert collaboration requests.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("expert_request.manage", "Manage Expert Requests", "Update or cancel expert collaboration requests.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("expert_proposal.review", "Review Expert Proposals", "Review and select external specialist proposals.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("collaboration.manage", "Manage Collaboration", "Manage active collaboration rooms and sessions.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("resolution_report.review", "Review Resolution Reports", "Review and approve expert resolution reports.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("knowledge.view", "View Knowledge Base", "Read approved organizational incident resolutions.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("knowledge.manage", "Manage Knowledge Base", "Create, approve, and curate organizational resolution articles.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    PermissionSpec("knowledge.publish", "Publish Public Knowledge", "Publish sanitized resolution articles with public visibility.", "collaboration", ScopeType.ORGANIZATION, is_implemented=True),
    # Analytics and audit
    PermissionSpec(
        "analytics.view",
        "View Analytics",
        "View organization operational analytics.",
        "analytics",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "analytics.export",
        "Export Analytics",
        "Export organization analytics reports.",
        "analytics",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # Service Level Objectives & Error Budgets
    PermissionSpec(
        "slo.view",
        "View SLOs",
        "View Service Level Objectives, error budget status, and evaluations.",
        "slos",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "slo.create",
        "Create SLOs",
        "Create Service Level Objectives for permitted services and environments.",
        "slos",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "slo.update",
        "Update SLOs",
        "Update and evaluate Service Level Objectives for permitted services and environments.",
        "slos",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "slo.archive",
        "Archive SLOs",
        "Archive Service Level Objectives for permitted services and environments.",
        "slos",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # Change Impact Analysis
    PermissionSpec(
        "change.view",
        "View Change Events",
        "View registered operational changes, metadata, and retained impact analysis snapshots.",
        "changes",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "change.create",
        "Create Change Events",
        "Register new operational change events for permitted services and environments.",
        "changes",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "change.update",
        "Update Change Events",
        "Update change event metadata, lifecycle status, rollback details, and affected services.",
        "changes",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "change.analyze",
        "Run Change Impact Analysis",
        "Execute and persist deterministic change impact analysis snapshots across permitted scopes.",
        "changes",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "change.link_incident",
        "Link Incidents to Changes",
        "Associate or disassociate operational incidents with change events.",
        "changes",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "audit.view",
        "View Organization Audit Logs",
        "Inspect authorization and security audit events for the organization.",
        "audit",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # --- SOC Responsibility Tiers (orthogonal to Action Authorization Tiers) ---
    PermissionSpec(
        "soc.tier.l1",
        "SOC Tier L1 Responsibility",
        "Perform L1 detection validation, alert triage, classification, and initial evidence collection.",
        "soc",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "soc.tier.l2",
        "SOC Tier L2 Responsibility",
        "Perform L2 investigation, cross-system correlation, approved containment, and technical case prep.",
        "soc",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "soc.tier.l3",
        "SOC Tier L3 Responsibility",
        "Perform L3 advanced analysis, policy exception review, and high-risk incident oversight.",
        "soc",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "soc.escalate",
        "Escalate Incident SOC Tier",
        "Escalate incidents across SOC L1/L2/L3 responsibility queues with documented rationale.",
        "soc",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "incident.verify_closure",
        "Independently Verify Incident Closure",
        "Verify closure of critical, security, privacy, or compliance incidents with SoD enforcement.",
        "incidents",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # --- Action Authorization Tiers (independent of SOC tiers; Tier 5 has NO permission) ---
    PermissionSpec(
        "action.tier.propose",
        "Propose Tier 1 Recommended Actions",
        "Generate or attach recommendation-only actions without execution authority.",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "action.tier.auto_execute",
        "Execute Tier 2 Auto-Authorized Actions",
        "Trigger explicitly pre-authorized low-risk actions strictly within active policy scope.",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "action.tier.approve",
        "Approve Tier 3 Human-Approved Actions",
        "Independently approve Tier 3 remediation actions subject to separation of duties.",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "action.tier.l3_execute",
        "Execute Tier 4 L3-Only Actions",
        "Explicitly execute Tier 4 high-risk actions (requires SOC L3 role AND independent approval).",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # --- Policy Exceptions ---
    PermissionSpec(
        "policy.exception.request",
        "Request Policy Exception",
        "Request time-bounded exception or waiver for non-mandatory policies with compensating controls.",
        "policies",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "policy.exception.approve",
        "Approve Policy Exception",
        "Independently approve time-bounded policy exceptions (never bypasses mandatory regulatory rules).",
        "policies",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # --- Asset / ConfigurationItem Inventory ---
    PermissionSpec(
        "asset.view",
        "View Assets",
        "View organizational asset and configuration item inventory.",
        "assets",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "asset.manage",
        "Manage Assets",
        "Create, update, relate, and retire organizational assets within tenant boundaries.",
        "assets",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "asset.classify",
        "Classify Asset Sensitivity",
        "Assign data classification and personal-data indicators to assets.",
        "assets",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # --- TechnicalCase Workflow ---
    PermissionSpec(
        "technical_case.view",
        "View Technical Cases",
        "Inspect internal sanitized TechnicalCase records bridging incidents and collaboration.",
        "collaboration",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "technical_case.manage",
        "Manage Technical Cases",
        "Create, frame, sanitize, and resolve TechnicalCase records linked to incidents.",
        "collaboration",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "technical_case.approve_sanitization",
        "Approve Technical Case Sanitization",
        "Independently approve sanitized TechnicalCase payloads before expert matching.",
        "collaboration",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    # --- Compliance, Risk, SoA, Verified Regulatory Sources, GDPR Breach Register ---
    PermissionSpec(
        "compliance.view",
        "View Compliance Governance",
        "Read compliance frameworks, SoA entries, risks, RTPs, and breach records.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "compliance.risk.manage",
        "Manage Risks & RTPs",
        "Create and maintain ISO 27001 risk assessments and Risk Treatment Plans.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "compliance.soa.manage",
        "Manage Statement of Applicability",
        "Maintain control applicability, non-applicability justifications, and control ownership.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "compliance.review",
        "Perform Periodic Control Reviews",
        "Record evidence-based compliance assessments and periodic control review verdicts.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "compliance.source.verify",
        "Verify Regulatory Sources",
        "Review and verify official regulatory documents (e.g., AFTA) before activation.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "compliance.breach.manage",
        "Manage Breach Assessments",
        "Maintain conditional personal-data breach assessments and GDPR Art. 33(5) register entries.",
        "compliance",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    # --- Evidence Governance & Remediation ---
    PermissionSpec(
        "evidence.legal_hold",
        "Manage Evidence Legal Hold",
        "Place or release legal holds on incident evidence artifacts.",
        "incidents",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "evidence.export",
        "Export Evidence & Audit Manifests",
        "Generate audited evidence manifests with SHA-256 checksums.",
        "audit",
        ScopeType.ORGANIZATION,
        is_implemented=True,
    ),
    PermissionSpec(
        "remediation.view",
        "View Remediation Actions",
        "Inspect remediation action definitions and execution history.",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
    PermissionSpec(
        "remediation.execute",
        "Execute Authorized Remediation",
        "Trigger execution of authorized remediation records (subject to tier & SoD gates).",
        "remediation",
        ScopeType.ENVIRONMENT,
        is_implemented=True,
    ),
)

PERMISSION_CATALOG_BY_CODE: dict[str, PermissionSpec] = {
    spec.code: spec for spec in PERMISSION_CATALOG
}


# Default roles ONLY seed implemented capabilities (never unimplemented future codes or organization.close).
DEFAULT_ORG_ADMIN_PERMISSIONS: tuple[str, ...] = (
    "organization.view",
    "organization.update",
    "organization.settings.manage",
    "organization.members.view",
    "organization.members.invite",
    "organization.members.manage",
    "organization.members.suspend",
    "organization.members.remove",
    "organization.roles.view",
    "organization.roles.create",
    "organization.roles.update",
    "organization.roles.delete",
    "organization.roles.assign",
    "organization.teams.view",
    "organization.teams.manage",
    "organization.departments.view",
    "organization.departments.manage",
    "monitoring.modules.view",
    "monitoring.modules.manage",
    "expert_request.view",
    "expert_request.create",
    "expert_request.manage",
    "expert_proposal.review",
    "collaboration.manage",
    "resolution_report.review",
    "knowledge.view",
    "knowledge.manage",
    "knowledge.publish",
    "analytics.view",
    "analytics.export",
    "slo.view",
    "slo.create",
    "slo.update",
    "slo.archive",
    "dependency.view",
    "dependency.create",
    "dependency.update",
    "dependency.archive",
    "dependency.analyze",
    "change.view",
    "change.create",
    "change.update",
    "change.analyze",
    "change.link_incident",
    "audit.view",
)

DEFAULT_OPERATOR_PERMISSIONS: tuple[str, ...] = (
    "organization.view",
    "organization.members.view",
    "organization.teams.view",
    "organization.departments.view",
)

DEFAULT_VIEWER_PERMISSIONS: tuple[str, ...] = (
    "organization.view",
    "organization.members.view",
    "organization.teams.view",
    "organization.departments.view",
)

# Documented future capabilities reserved for Phase 5+ when those modules are implemented.
PLANNED_ORG_ADMIN_PERMISSIONS: tuple[str, ...] = ()

PLANNED_OPERATOR_PERMISSIONS: tuple[str, ...] = (
    "service.view",
    "environment.view",
    "monitoring.view",
    "incident.view",
    "incident.acknowledge",
    "incident.investigate",
    "incident.update",
    "incident.resolve",
    "evidence.view",
    "knowledge.view",
)

PLANNED_VIEWER_PERMISSIONS: tuple[str, ...] = (
    "service.view",
    "environment.view",
    "incident.view",
    "knowledge.view",
)


@dataclass(frozen=True, slots=True)
class DefaultRoleSpec:
    slug: str
    name: str
    description: str
    permission_codes: tuple[str, ...]


DEFAULT_ORGANIZATION_ROLES: tuple[DefaultRoleSpec, ...] = (
    DefaultRoleSpec(
        slug="organization-admin",
        name="Organization Admin",
        description=(
            "Administers organization profile, members, structure, and custom roles "
            "without owner-only capabilities."
        ),
        permission_codes=DEFAULT_ORG_ADMIN_PERMISSIONS,
    ),
    DefaultRoleSpec(
        slug="operator",
        name="Operator",
        description="Operational responder role for permitted services, environments, and incidents.",
        permission_codes=DEFAULT_OPERATOR_PERMISSIONS,
    ),
    DefaultRoleSpec(
        slug="viewer",
        name="Viewer",
        description="Read-only role for permitted organization information and granted resources.",
        permission_codes=DEFAULT_VIEWER_PERMISSIONS,
    ),
)
