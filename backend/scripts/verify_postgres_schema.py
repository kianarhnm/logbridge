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
    "accounts_user_groups",
    "accounts_user_user_permissions",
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
    "services_dependency_history",
    "monitoring_organization_module",
    "monitoring_service_module",
    "telemetry_ingestion_credential",
    "telemetry_raw_record",
    "telemetry_log_event",
    "telemetry_metric_series",
    "telemetry_metric_point",
    "telemetry_trace_span",
    "integrations_definition",
    "integrations_service_integration",
    "integrations_credential",
    "integrations_check_run",
    "alerts_rule",
    "alerts_alert",
    "alerts_suppression_rule",
    "alerts_rule_evaluation",
    "incidents_incident",
    "incidents_incident_alert",
    "incidents_correlation_link",
    "incidents_rca_assessment",
    "incidents_correlation_decision",
    "incidents_timeline_event",
    "incidents_affected_service",
    "incidents_post_incident_review",
    "incidents_post_incident_review_affected_services",
    "collaboration_skill",
    "collaboration_expert_profile",
    "collaboration_expert_profile_skills",
    "collaboration_expert_skill",
    "collaboration_request",
    "collaboration_request_required_skills",
    "collaboration_access_grant",
    "collaboration_evidence_share",
    "collaboration_message",
    "collaboration_knowledge_article",
    "collaboration_proposal",
    "slos_slo",
    "slos_evaluation_snapshot",
    "changes_change_event",
    "changes_change_event_service",
    "changes_change_incident_link",
    "changes_impact_analysis",
    "changes_ingestion_credential",
    "platform_admin_support_session",
    "token_blacklist_outstandingtoken",
    "token_blacklist_blacklistedtoken",
)

# All 174 CheckConstraint + UniqueConstraint names across committed migrations.
# Note: in PostgreSQL, conditional UniqueConstraint instances materialize as partial unique
# indexes in pg_indexes rather than rows in pg_constraint, so both catalogs are checked.
EXPECTED_CONSTRAINTS: tuple[str, ...] = (
    "accounts_user_email_verification_sync",
    "accounts_user_pending_not_verified",
    "chk_alert_canonical_mod",
    "chk_alert_escalation_level_bounds",
    "chk_alert_eval_valid_outcome",
    "chk_alert_eval_valid_source",
    "chk_alert_occurrence_gte_1",
    "chk_alert_rule_canonical_mod",
    "chk_alert_rule_cooldown",
    "chk_alert_rule_eval_window",
    "chk_alert_rule_valid_severity",
    "chk_alert_rule_valid_type",
    "chk_alert_snoozed_requires_until",
    "chk_alert_supp_crit_guard",
    "chk_alert_supp_max_sev",
    "chk_alert_supp_mod_valid",
    "chk_alert_supp_window",
    "chk_alert_valid_severity",
    "chk_alert_valid_status",
    "chk_chg_ana_conf_bounds",
    "chk_chg_ana_valid_level",
    "chk_chg_ana_window_bounds",
    "chk_chg_ana_window_order",
    "chk_chg_cred_env_req_svc",
    "chk_chg_cred_valid_status",
    "chk_chg_event_completed_after_start",
    "chk_chg_event_rollback_after_start",
    "chk_chg_event_valid_env_type",
    "chk_chg_event_valid_ing_src",
    "chk_chg_event_valid_status",
    "chk_chg_event_valid_type",
    "chk_chg_event_webhook_ids",
    "chk_chg_inc_valid_label",
    "chk_collab_grant_exp_after_start",
    "chk_collab_grant_valid_status",
    "chk_collab_msg_valid_role",
    "chk_collab_msg_valid_type",
    "chk_collab_prop_valid_status",
    "chk_collab_req_min_exp_bounds",
    "chk_collab_req_valid_res_status",
    "chk_collab_req_valid_status",
    "chk_env_grant_revoked_by",
    "chk_evidence_share_ver_gte_1",
    "chk_expert_skill_proficiency",
    "chk_expert_skill_years_bounds",
    "chk_expert_valid_availability",
    "chk_expert_years_exp_bounds",
    "chk_inc_alert_occ_gte_1",
    "chk_inc_aff_svc_valid_role",
    "chk_inc_corr_eval_ver_gte_1",
    "chk_inc_corr_no_self_inc",
    "chk_inc_corr_score_bounds",
    "chk_inc_corr_target_present",
    "chk_inc_corr_valid_category",
    "chk_inc_corr_valid_cls",
    "chk_inc_corr_valid_conf",
    "chk_inc_corr_valid_dir",
    "chk_inc_corr_valid_status",
    "chk_inc_dec_has_target",
    "chk_inc_dec_valid_target",
    "chk_inc_dec_valid_type",
    "chk_inc_rca_conf_bounds",
    "chk_inc_rca_valid_conf_lvl",
    "chk_inc_rca_ver_gte_1",
    "chk_inc_rca_window_bounds",
    "chk_inc_timeline_valid_type",
    "chk_incident_assignee_pair",
    "chk_incident_canonical_mod",
    "chk_incident_closed_ts",
    "chk_incident_occurrence_gte_1",
    "chk_incident_resolved_ts",
    "chk_incident_valid_priority",
    "chk_incident_valid_severity",
    "chk_incident_valid_status",
    "chk_ingestion_cred_software_only",
    "chk_ingestion_cred_source_type",
    "chk_ingestion_cred_valid_status",
    "chk_int_check_valid_status",
    "chk_int_cred_valid_status",
    "chk_int_def_software_only",
    "chk_int_def_valid_protocol",
    "chk_kb_valid_status",
    "chk_kb_valid_visibility",
    "chk_log_event_valid_severity",
    "chk_metric_point_valid_val_type",
    "chk_metric_series_software_only",
    "chk_metric_series_valid_temp",
    "chk_metric_series_valid_type",
    "chk_org_module_canonical_code",
    "chk_pir_published_ts",
    "chk_pir_valid_status",
    "chk_resource_role_single_grant",
    "chk_service_dep_valid_protocol",
    "chk_service_dep_valid_source",
    "chk_service_dep_valid_status",
    "chk_service_dep_valid_type",
    "chk_service_dependency_no_self",
    "chk_slo_canonical_mod",
    "chk_slo_snap_counts_non_neg",
    "chk_slo_snap_data_status",
    "chk_slo_target_pct_bounds",
    "chk_slo_valid_sli_type",
    "chk_slo_valid_status",
    "chk_slo_valid_window_days",
    "chk_support_session_duration_bounds",
    "chk_support_session_exp_after_start",
    "chk_support_session_valid_status",
    "chk_svc_dep_hist_valid_action",
    "chk_svc_grant_revoked_by",
    "chk_svc_int_software_only",
    "chk_svc_int_valid_status",
    "chk_svc_module_canonical_code",
    "chk_trace_span_non_neg_dur",
    "chk_trace_span_software_only",
    "chk_trace_span_valid_kind",
    "chk_trace_span_valid_status",
    "org_membership_active_requires_joined_at",
    "org_membership_owner_requires_active",
    "rbac_role_scope_organization_match",
    "uniq_active_alert_correlation_fp",
    "uniq_active_alert_rule_svc_name",
    "uniq_active_chg_cred_org_name",
    "uniq_active_collab_grant_per_req",
    "uniq_active_collab_per_incident",
    "uniq_active_collab_proposal_req_exp",
    "uniq_active_environment_access_grant",
    "uniq_active_evidence_share_per_req",
    "uniq_active_incident_correlation_key",
    "uniq_active_ingestion_cred_org_name",
    "uniq_active_int_cred_name",
    "uniq_active_owner_per_organization",
    "uniq_active_service_access_grant",
    "uniq_active_service_dep_pair",
    "uniq_active_slo_org_svc_name",
    "uniq_alert_eval_rule_event",
    "uniq_alert_eval_rule_metric_pt",
    "uniq_chg_event_webhook_ext_id",
    "uniq_chg_inc_link",
    "uniq_chg_svc_no_env",
    "uniq_chg_svc_with_env",
    "uniq_department_org_name",
    "uniq_department_org_slug",
    "uniq_environment_service_name",
    "uniq_environment_service_slug",
    "uniq_evidence_share_req_ver",
    "uniq_expert_skill_qualification",
    "uniq_inc_affected_service",
    "uniq_inc_corr_inc_alert",
    "uniq_inc_corr_inc_rel_inc",
    "uniq_inc_rca_inc_ver",
    "uniq_inc_rca_latest",
    "uniq_incident_alert_link",
    "uniq_log_event_dedup_fingerprint",
    "uniq_metric_point_series_fp",
    "uniq_org_membership_org_user",
    "uniq_org_monitoring_module",
    "uniq_org_scoped_role_name",
    "uniq_org_scoped_role_slug",
    "uniq_pending_org_invitation_email",
    "uniq_platform_role_name",
    "uniq_platform_role_slug",
    "uniq_rbac_membership_role",
    "uniq_rbac_role_permission",
    "uniq_resource_role_env_grant",
    "uniq_resource_role_service_grant",
    "uniq_service_env_integration_def",
    "uniq_service_monitoring_module",
    "uniq_service_org_name",
    "uniq_service_org_slug",
    "uniq_team_membership_team_org_member",
    "uniq_team_org_name",
    "uniq_team_org_slug",
    "uniq_telemetry_metric_series_fp",
    "uniq_telemetry_trace_span_fp",
)

# All 70 explicit Meta.indexes names across committed migrations.
EXPECTED_INDEXES: tuple[str, ...] = (
    "idx_alert_eval_alert_ts",
    "idx_alert_eval_rule_ts",
    "idx_alert_org_asgn_st",
    "idx_alert_org_group_st",
    "idx_alert_org_status_det",
    "idx_alert_rule_eval_scope",
    "idx_alert_rule_mod_scope",
    "idx_alert_scope_status_det",
    "idx_alert_supp_org_win",
    "idx_alert_supp_svc_win",
    "idx_chg_ana_chg_created",
    "idx_chg_ana_org_level",
    "idx_chg_cred_org_status",
    "idx_chg_event_org_ing_src",
    "idx_chg_event_org_rel",
    "idx_chg_event_org_start",
    "idx_chg_event_org_type_st",
    "idx_chg_inc_org_inc",
    "idx_chg_svc_org_env",
    "idx_chg_svc_org_svc",
    "idx_collab_grant_exp_st",
    "idx_collab_grant_org_inc",
    "idx_collab_msg_req_ts",
    "idx_collab_prop_exp_st_ts",
    "idx_collab_prop_req_st_ts",
    "idx_collab_req_exp_st_ts",
    "idx_collab_req_inc_ts",
    "idx_collab_req_org_st_ts",
    "idx_env_grant_lookup",
    "idx_env_grant_member_lookup",
    "idx_ev_share_req_act_ver",
    "idx_expert_skill_ver",
    "idx_inc_aff_svc_org_svc",
    "idx_inc_alert_alert_ts",
    "idx_inc_alert_inc_ts",
    "idx_inc_corr_inc_st_score",
    "idx_inc_corr_org_det",
    "idx_inc_dec_inc_ts",
    "idx_inc_dec_org_ts",
    "idx_inc_rca_inc_eval",
    "idx_inc_rca_org_eval",
    "idx_inc_timeline_inc_ts",
    "idx_incident_org_asgn_st",
    "idx_incident_org_pri_st",
    "idx_incident_org_sev_st",
    "idx_incident_org_status_ts",
    "idx_incident_org_svc_ts",
    "idx_kb_org_st_ts",
    "idx_kb_vis_st_ts",
    "idx_log_event_scope_occ",
    "idx_metric_point_scope_ts",
    "idx_metric_point_series_ts",
    "idx_metric_series_scope_name",
    "idx_pir_org_status_ts",
    "idx_raw_tel_org_status_recv",
    "idx_raw_tel_scope_recv",
    "idx_slo_org_status_ts",
    "idx_slo_org_svc_status",
    "idx_slo_snap_slo_eval_ts",
    "idx_slo_snap_status_ts",
    "idx_support_sess_org_st",
    "idx_svc_dep_hist_dep_ts",
    "idx_svc_dep_hist_org_ts",
    "idx_svc_dep_src_status",
    "idx_svc_dep_tgt_status",
    "idx_svc_grant_lookup",
    "idx_svc_grant_member_lookup",
    "idx_svc_int_scope_status",
    "idx_trace_span_org_trace_ts",
    "idx_trace_span_scope_ts",
)

EXPECTED_CONSTRAINTS_OR_INDEXES: tuple[str, ...] = EXPECTED_CONSTRAINTS + EXPECTED_INDEXES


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
    missing_constraints = [
        name for name in EXPECTED_CONSTRAINTS if name not in materialized
    ]
    if missing_constraints:
        raise SystemExit(
            f"Missing expected PostgreSQL constraints: {missing_constraints}"
        )

    missing_indexes = [name for name in EXPECTED_INDEXES if name not in indexes]
    if missing_indexes:
        raise SystemExit(f"Missing expected PostgreSQL indexes: {missing_indexes}")

    sync_stats = sync_permission_catalog()
    active_perm_count = Permission.objects.filter(is_active=True).count()
    definition = ensure_opentelemetry_definition()

    print(
        "PostgreSQL schema verification passed: "
        f"{len(EXPECTED_TABLES)} tables, "
        f"{len(EXPECTED_CONSTRAINTS)} constraints, "
        f"{len(EXPECTED_INDEXES)} indexes, "
        f"{active_perm_count} active RBAC permissions ({sync_stats}), "
        f"integration definition '{definition.code}' ready."
    )


if __name__ == "__main__":
    main()
