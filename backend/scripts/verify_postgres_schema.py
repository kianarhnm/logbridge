"""Verify migrated PostgreSQL database schema, constraints, indexes, and bootstrap state.

Executed in CI immediately after `python manage.py migrate --noinput` against a fresh
PostgreSQL database to verify that every LogBridge table, partial unique index,
check constraint, and reference catalog entry materialized cleanly.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

from apps.integrations.services import ensure_opentelemetry_definition  # noqa: E402
from apps.rbac.models import Permission  # noqa: E402
from apps.rbac.services import sync_permission_catalog  # noqa: E402

EXPECTED_TABLES: tuple[str, ...] = (
    "accounts_user",
    "accounts_email_verification_token",
    "accounts_password_reset_token",
    "organizations_organization",
    "organizations_membership",
    "organizations_invitation",
    "organizations_department",
    "organizations_team",
    "organizations_team_membership",
    "rbac_permission",
    "rbac_role",
    "rbac_role_permission",
    "rbac_membership_role",
    "rbac_authorization_audit_log",
    "rbac_service_access_grant",
    "rbac_environment_access_grant",
    "rbac_resource_membership_role",
    "services_service",
    "services_environment",
    "services_service_dependency",
    "monitoring_organization_module",
    "monitoring_service_module",
    "telemetry_ingestion_credential",
    "telemetry_raw_record",
    "telemetry_log_event",
    "telemetry_metric_series",
    "telemetry_metric_point",
    "integrations_definition",
    "integrations_service_integration",
    "integrations_credential",
    "integrations_check_run",
    "alerts_rule",
    "alerts_alert",
    "alerts_rule_evaluation",
    "incidents_incident",
    "incidents_incident_alert",
    "incidents_timeline_event",
    "collaboration_skill",
    "collaboration_expert_profile",
    "collaboration_expert_profile_skills",
    "collaboration_request",
    "collaboration_request_required_skills",
    "collaboration_access_grant",
    "collaboration_evidence_share",
    "collaboration_message",
    "collaboration_knowledge_article",
    "token_blacklist_outstandingtoken",
    "token_blacklist_blacklistedtoken",
)

EXPECTED_CONSTRAINTS_OR_INDEXES: tuple[str, ...] = (
    "accounts_user_email_verification_sync",
    "accounts_user_pending_not_verified",
    "uniq_org_membership_org_user",
    "uniq_active_owner_per_organization",
    "org_membership_active_requires_joined_at",
    "org_membership_owner_requires_active",
    "uniq_pending_org_invitation_email",
    "rbac_role_scope_organization_match",
    "uniq_active_service_access_grant",
    "uniq_active_environment_access_grant",
    "chk_resource_role_single_grant",
    "chk_service_dependency_no_self",
    "uniq_service_dependency_pair",
    "uniq_org_monitoring_module",
    "chk_org_module_canonical_code",
    "uniq_service_monitoring_module",
    "chk_svc_module_canonical_code",
    "uniq_active_ingestion_cred_org_name",
    "uniq_log_event_dedup_fingerprint",
    "chk_log_event_valid_severity",
    "uniq_telemetry_metric_series_fp",
    "chk_metric_series_valid_type",
    "uniq_metric_point_series_fp",
    "uniq_service_env_integration_def",
    "uniq_active_int_cred_name",
    "uniq_active_alert_rule_svc_name",
    "uniq_active_alert_correlation_fp",
    "chk_alert_occurrence_gte_1",
    "uniq_alert_eval_rule_event",
    "uniq_alert_eval_rule_metric_pt",
    "uniq_active_incident_correlation_key",
    "chk_incident_valid_status",
    "chk_incident_resolved_ts",
    "chk_incident_closed_ts",
    "chk_incident_assignee_pair",
    "uniq_incident_alert_link",
    "chk_inc_timeline_valid_type",
    "chk_expert_valid_availability",
    "chk_collab_req_valid_status",
    "chk_collab_req_valid_res_status",
    "uniq_active_collab_per_incident",
    "chk_collab_grant_valid_status",
    "chk_collab_grant_exp_after_start",
    "uniq_active_collab_grant_per_req",
    "uniq_evidence_share_req_ver",
    "uniq_active_evidence_share_per_req",
    "chk_evidence_share_ver_gte_1",
    "chk_collab_msg_valid_role",
    "chk_collab_msg_valid_type",
    "chk_kb_valid_visibility",
    "chk_kb_valid_status",
)


def main() -> None:
    if connection.vendor != "postgresql":
        raise SystemExit(
            f"Expected PostgreSQL database connection, got '{connection.vendor}'."
        )

    call_command("migrate", "--check", verbosity=0)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT tablename
            FROM pg_tables
            WHERE schemaname = 'public'
            """
        )
        tables = {row[0] for row in cursor.fetchall()}

        missing_tables = [table for table in EXPECTED_TABLES if table not in tables]
        if missing_tables:
            raise SystemExit(f"Missing expected PostgreSQL tables: {missing_tables}")

        cursor.execute(
            """
            SELECT conname
            FROM pg_constraint
            WHERE connamespace = 'public'::regnamespace
            """
        )
        constraints = {row[0] for row in cursor.fetchall()}

        cursor.execute(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public'
            """
        )
        indexes = {row[0] for row in cursor.fetchall()}

    materialized = constraints | indexes
    missing_objects = [
        name for name in EXPECTED_CONSTRAINTS_OR_INDEXES if name not in materialized
    ]
    if missing_objects:
        raise SystemExit(
            f"Missing expected PostgreSQL constraints/indexes: {missing_objects}"
        )

    sync_stats = sync_permission_catalog()
    active_perm_count = Permission.objects.filter(is_active=True).count()
    definition = ensure_opentelemetry_definition()

    print(
        "PostgreSQL schema verification passed: "
        f"{len(EXPECTED_TABLES)} tables, "
        f"{len(EXPECTED_CONSTRAINTS_OR_INDEXES)} constraints/indexes, "
        f"{active_perm_count} active RBAC permissions ({sync_stats}), "
        f"integration definition '{definition.code}' ready."
    )


if __name__ == "__main__":
    main()
