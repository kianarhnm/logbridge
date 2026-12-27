# Generated manually for LogBridge L8 Operational Policy Engine

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="OperationalPolicy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("availability", "Availability"),
                            ("error_rate", "Error Rate"),
                            ("latency", "Latency"),
                            ("resource_utilization", "Resource Utilization"),
                            ("alert_management", "Alert Management"),
                            ("incident_response", "Incident Response"),
                            ("reliability_slo", "Reliability / SLO"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("enabled", "Enabled"),
                            ("disabled", "Disabled"),
                            ("archived", "Archived"),
                        ],
                        db_index=True,
                        default="enabled",
                        max_length=16,
                    ),
                ),
                (
                    "severity",
                    models.CharField(
                        choices=[
                            ("debug", "Debug"),
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                            ("critical", "Critical"),
                        ],
                        db_index=True,
                        default="warning",
                        max_length=16,
                    ),
                ),
                ("condition_config", models.JSONField(blank=True, default=dict)),
                ("evaluation_config", models.JSONField(blank=True, default=dict)),
                ("response_config", models.JSONField(blank=True, default=dict)),
                ("current_version", models.PositiveIntegerField(default=1)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("last_evaluated_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                (
                    "archived_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="archived_operational_policies",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "archived_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="archived_operational_policies",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_operational_policies",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_operational_policies",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policies",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policies",
                        to="organizations.organization",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policies",
                        to="services.service",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_operational_policies",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_operational_policies",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Operational Policy",
                "verbose_name_plural": "Operational Policies",
                "db_table": "policies_operational_policy",
                "ordering": ["-updated_at", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="PolicyRevision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("version", models.PositiveIntegerField()),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("availability", "Availability"),
                            ("error_rate", "Error Rate"),
                            ("latency", "Latency"),
                            ("resource_utilization", "Resource Utilization"),
                            ("alert_management", "Alert Management"),
                            ("incident_response", "Incident Response"),
                            ("reliability_slo", "Reliability / SLO"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("enabled", "Enabled"),
                            ("disabled", "Disabled"),
                            ("archived", "Archived"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "severity",
                    models.CharField(
                        choices=[
                            ("debug", "Debug"),
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                            ("critical", "Critical"),
                        ],
                        max_length=16,
                    ),
                ),
                ("condition_config", models.JSONField(blank=True, default=dict)),
                ("evaluation_config", models.JSONField(blank=True, default=dict)),
                ("response_config", models.JSONField(blank=True, default=dict)),
                ("change_summary", models.CharField(blank=True, default="", max_length=500)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_policy_revisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_policy_revisions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policy_revisions",
                        to="organizations.organization",
                    ),
                ),
                (
                    "policy",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revisions",
                        to="policies.operationalpolicy",
                    ),
                ),
            ],
            options={
                "verbose_name": "Policy Revision",
                "verbose_name_plural": "Policy Revisions",
                "db_table": "policies_policy_revision",
                "ordering": ["-version", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="PolicyEvaluation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("idempotency_key", models.CharField(blank=True, db_index=True, default="", max_length=160)),
                ("condition_result", models.BooleanField(blank=True, null=True)),
                (
                    "evaluation_status",
                    models.CharField(
                        choices=[
                            ("matched", "Matched"),
                            ("not_matched", "Not Matched"),
                            ("insufficient_data", "Insufficient Data"),
                            ("unsupported", "Unsupported"),
                            ("evaluation_error", "Evaluation Error"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("evaluated_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("execution_mode", models.CharField(default="on_demand", max_length=24)),
                ("source_references", models.JSONField(blank=True, default=dict)),
                ("data_completeness", models.JSONField(blank=True, default=dict)),
                ("explanation", models.TextField(blank=True, default="")),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policy_evaluations",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policy_evaluations",
                        to="organizations.organization",
                    ),
                ),
                (
                    "policy",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluations",
                        to="policies.operationalpolicy",
                    ),
                ),
                (
                    "policy_revision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluations",
                        to="policies.policyrevision",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policy_evaluations",
                        to="services.service",
                    ),
                ),
                (
                    "triggered_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="triggered_policy_evaluations",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "triggered_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="triggered_policy_evaluations",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Policy Evaluation",
                "verbose_name_plural": "Policy Evaluations",
                "db_table": "policies_policy_evaluation",
                "ordering": ["-evaluated_at", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="PolicyExecution",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "action_type",
                    models.CharField(
                        choices=[
                            ("create_alert", "Create Alert"),
                            ("create_incident_from_alert", "Create Incident from Alert"),
                            ("link_existing_incident", "Link Existing Incident"),
                            ("recommend_action_item", "Recommend Action Item"),
                            ("create_action_item", "Create Action Item"),
                            ("require_human_review", "Require Human Review"),
                            ("record_operational_recommendation", "Record Operational Recommendation"),
                        ],
                        db_index=True,
                        max_length=48,
                    ),
                ),
                ("action_config", models.JSONField(blank=True, default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("recommended", "Recommended"),
                            ("pending_approval", "Pending Approval"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                            ("executed", "Executed"),
                            ("failed", "Failed"),
                            ("skipped", "Skipped"),
                        ],
                        db_index=True,
                        default="recommended",
                        max_length=24,
                    ),
                ),
                ("requires_approval", models.BooleanField(default=True)),
                ("idempotency_key", models.CharField(db_index=True, max_length=180)),
                ("target_type", models.CharField(blank=True, default="", max_length=48)),
                ("target_id", models.CharField(blank=True, default="", max_length=64)),
                ("result_summary", models.TextField(blank=True, default="")),
                ("error_message", models.TextField(blank=True, default="")),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("max_attempts", models.PositiveIntegerField(default=3)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("decision_note", models.CharField(blank=True, default="", max_length=500)),
                ("executed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="decided_policy_executions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="decided_policy_executions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "evaluation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="executions",
                        to="policies.policyevaluation",
                    ),
                ),
                (
                    "executed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="executed_policy_executions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operational_policy_executions",
                        to="organizations.organization",
                    ),
                ),
                (
                    "policy",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="executions",
                        to="policies.operationalpolicy",
                    ),
                ),
                (
                    "policy_revision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="executions",
                        to="policies.policyrevision",
                    ),
                ),
            ],
            options={
                "verbose_name": "Policy Execution",
                "verbose_name_plural": "Policy Executions",
                "db_table": "policies_policy_execution",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="operationalpolicy",
            index=models.Index(fields=["organization", "status", "category"], name="idx_op_pol_org_st_cat"),
        ),
        migrations.AddIndex(
            model_name="operationalpolicy",
            index=models.Index(fields=["organization", "service", "status"], name="idx_op_pol_org_svc_st"),
        ),
        migrations.AddConstraint(
            model_name="operationalpolicy",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ["enabled", "disabled"])),
                fields=("organization", "name"),
                name="uniq_active_op_policy_org_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="operationalpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "category__in",
                        [
                            "availability",
                            "error_rate",
                            "latency",
                            "resource_utilization",
                            "alert_management",
                            "incident_response",
                            "reliability_slo",
                        ],
                    )
                ),
                name="chk_op_policy_valid_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="operationalpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["enabled", "disabled", "archived"])),
                name="chk_op_policy_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="operationalpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(("severity__in", ["debug", "info", "warning", "error", "critical"])),
                name="chk_op_policy_valid_severity",
            ),
        ),
        migrations.AddConstraint(
            model_name="operationalpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(("current_version__gte", 1)),
                name="chk_op_policy_version_pos",
            ),
        ),
        migrations.AddIndex(
            model_name="policyrevision",
            index=models.Index(fields=["organization", "policy", "-version"], name="idx_op_pol_rev_org_pol_ver"),
        ),
        migrations.AddConstraint(
            model_name="policyrevision",
            constraint=models.UniqueConstraint(
                fields=("policy", "version"),
                name="uniq_op_policy_revision_version",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyrevision",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)),
                name="chk_op_pol_rev_version_pos",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyrevision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "category__in",
                        [
                            "availability",
                            "error_rate",
                            "latency",
                            "resource_utilization",
                            "alert_management",
                            "incident_response",
                            "reliability_slo",
                        ],
                    )
                ),
                name="chk_op_pol_rev_valid_cat",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyrevision",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["enabled", "disabled", "archived"])),
                name="chk_op_pol_rev_valid_status",
            ),
        ),
        migrations.AddIndex(
            model_name="policyevaluation",
            index=models.Index(fields=["organization", "policy", "-evaluated_at"], name="idx_op_pol_eval_pol_ts"),
        ),
        migrations.AddIndex(
            model_name="policyevaluation",
            index=models.Index(fields=["organization", "evaluation_status", "-evaluated_at"], name="idx_op_pol_eval_st_ts"),
        ),
        migrations.AddConstraint(
            model_name="policyevaluation",
            constraint=models.UniqueConstraint(
                condition=models.Q(("idempotency_key", ""), _negated=True),
                fields=("policy", "idempotency_key"),
                name="uniq_op_pol_eval_idempotency",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyevaluation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "evaluation_status__in",
                        [
                            "matched",
                            "not_matched",
                            "insufficient_data",
                            "unsupported",
                            "evaluation_error",
                        ],
                    )
                ),
                name="chk_op_pol_eval_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyevaluation",
            constraint=models.CheckConstraint(
                condition=models.Q(("execution_mode", "on_demand")),
                name="chk_op_pol_eval_on_demand_only",
            ),
        ),
        migrations.AddIndex(
            model_name="policyexecution",
            index=models.Index(fields=["organization", "status", "-created_at"], name="idx_op_pol_exec_org_st_ts"),
        ),
        migrations.AddIndex(
            model_name="policyexecution",
            index=models.Index(fields=["organization", "policy", "-created_at"], name="idx_op_pol_exec_pol_ts"),
        ),
        migrations.AddConstraint(
            model_name="policyexecution",
            constraint=models.UniqueConstraint(
                fields=("organization", "idempotency_key"),
                name="uniq_op_pol_exec_org_idemp",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyexecution",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "action_type__in",
                        [
                            "create_alert",
                            "create_incident_from_alert",
                            "link_existing_incident",
                            "recommend_action_item",
                            "create_action_item",
                            "require_human_review",
                            "record_operational_recommendation",
                        ],
                    )
                ),
                name="chk_op_pol_exec_valid_action",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyexecution",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        [
                            "recommended",
                            "pending_approval",
                            "approved",
                            "rejected",
                            "executed",
                            "failed",
                            "skipped",
                        ],
                    )
                ),
                name="chk_op_pol_exec_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="policyexecution",
            constraint=models.CheckConstraint(
                condition=models.Q(("max_attempts__gte", 1), ("max_attempts__lte", 10)),
                name="chk_op_pol_exec_max_att",
            ),
        ),
    ]
