# Generated manually matching Django 5.1.15 schema for L6 SLO Governance & Reliability Policies

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("slos", "0002_alter_servicelevelobjective_evaluation_config"),
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="servicelevelobjective",
            name="effective_start_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicelevelobjective",
            name="effective_end_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicelevelobjective",
            name="current_version",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="servicelevelobjective",
            name="paused_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicelevelobjective",
            name="paused_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="paused_slos",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="servicelevelobjective",
            name="paused_by_membership",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="paused_slos",
                to="organizations.organizationmembership",
            ),
        ),
        migrations.AlterField(
            model_name="servicelevelobjective",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("paused", "Paused"), ("archived", "Archived")],
                db_index=True,
                default="active",
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="servicelevelobjective",
            name="uniq_active_slo_org_svc_name",
        ),
        migrations.RemoveConstraint(
            model_name="servicelevelobjective",
            name="chk_slo_valid_status",
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ["active", "paused"])),
                fields=("organization", "service", "name"),
                name="uniq_active_slo_org_svc_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "paused", "archived"])),
                name="chk_slo_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("current_version__gte", 1)),
                name="chk_slo_current_version_pos",
            ),
        ),
        migrations.CreateModel(
            name="SLOPolicyRevision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("version", models.PositiveIntegerField()),
                (
                    "sli_type",
                    models.CharField(
                        choices=[
                            ("availability", "Availability"),
                            ("error_rate", "Error Rate"),
                            ("latency", "Latency"),
                        ],
                        max_length=24,
                    ),
                ),
                ("target_pct", models.FloatField()),
                ("window_days", models.PositiveIntegerField()),
                ("evaluation_config", models.JSONField(blank=True, default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("paused", "Paused"), ("archived", "Archived")],
                        max_length=16,
                    ),
                ),
                ("effective_from", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("effective_until", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("change_reason", models.CharField(blank=True, default="", max_length=500)),
                (
                    "changed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_policy_revisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "changed_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_policy_revisions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_policy_revisions",
                        to="organizations.organization",
                    ),
                ),
                (
                    "slo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revisions",
                        to="slos.servicelevelobjective",
                    ),
                ),
            ],
            options={
                "verbose_name": "SLO Policy Revision",
                "verbose_name_plural": "SLO Policy Revisions",
                "db_table": "slos_policy_revision",
                "ordering": ["-version", "-effective_from"],
                "indexes": [
                    models.Index(
                        fields=["organization", "slo", "-version"],
                        name="idx_slo_rev_org_slo_ver",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("slo", "version"),
                        name="uniq_slo_policy_revision_version",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("version__gte", 1)),
                        name="chk_slo_rev_version_pos",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("target_pct__gt", 0.0), ("target_pct__lt", 100.0)),
                        name="chk_slo_rev_target_bounds",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("window_days__in", [7, 30, 90])),
                        name="chk_slo_rev_window_days",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("status__in", ["active", "paused", "archived"])),
                        name="chk_slo_rev_valid_status",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ReliabilityPolicy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                ("is_enabled", models.BooleanField(db_index=True, default=True)),
                ("warning_budget_consumed_pct", models.FloatField(default=75.0)),
                ("elevated_burn_rate_threshold", models.FloatField(default=1.5)),
                ("rapid_burn_rate_threshold", models.FloatField(default=4.0)),
                ("critical_burn_rate_threshold", models.FloatField(default=6.0)),
                ("min_window_coverage_pct", models.FloatField(default=90.0)),
                (
                    "warning_severity",
                    models.CharField(
                        choices=[
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                            ("critical", "Critical"),
                        ],
                        default="warning",
                        max_length=16,
                    ),
                ),
                (
                    "critical_severity",
                    models.CharField(
                        choices=[
                            ("info", "Info"),
                            ("warning", "Warning"),
                            ("error", "Error"),
                            ("critical", "Critical"),
                        ],
                        default="critical",
                        max_length=16,
                    ),
                ),
                ("trigger_actions_guidance", models.JSONField(blank=True, default=dict)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_reliability_policies",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_reliability_policies",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reliability_policies",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reliability_policies",
                        to="organizations.organization",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reliability_policies",
                        to="services.service",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_reliability_policies",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_reliability_policies",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Reliability Policy",
                "verbose_name_plural": "Reliability Policies",
                "db_table": "slos_reliability_policy",
                "ordering": ["name", "-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "service", "is_enabled"],
                        name="idx_rel_pol_org_svc_en",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("archived_at__isnull", True)),
                        fields=("organization", "name"),
                        name="uniq_active_rel_policy_org_name",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("warning_budget_consumed_pct__gt", 0.0),
                            ("warning_budget_consumed_pct__lt", 100.0),
                        ),
                        name="chk_rel_pol_warn_budget_bounds",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("elevated_burn_rate_threshold__gt", 0.0)),
                        name="chk_rel_pol_elev_burn_pos",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("rapid_burn_rate_threshold__gt", 0.0)),
                        name="chk_rel_pol_rapid_burn_pos",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("critical_burn_rate_threshold__gt", 0.0)),
                        name="chk_rel_pol_crit_burn_pos",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("min_window_coverage_pct__gt", 0.0),
                            ("min_window_coverage_pct__lte", 100.0),
                        ),
                        name="chk_rel_pol_min_cov_bounds",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ReliabilityPolicyReviewItem",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "condition_code",
                    models.CharField(
                        choices=[
                            ("budget_warning", "Error Budget Warning"),
                            ("critical_burn_rate", "Critical Burn Rate"),
                            ("slo_breach", "SLO Breach"),
                            ("budget_exhausted", "Error Budget Exhausted"),
                            ("insufficient_data", "Insufficient Data"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "severity",
                    models.CharField(
                        choices=[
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
                ("title", models.CharField(max_length=240)),
                ("explanation", models.TextField()),
                ("recommended_action", models.TextField(blank=True, default="")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("acknowledged", "Acknowledged"),
                            ("dismissed", "Dismissed"),
                            ("resolved", "Resolved"),
                        ],
                        db_index=True,
                        default="open",
                        max_length=20,
                    ),
                ),
                ("is_system_recommendation", models.BooleanField(default=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("acknowledged_at", models.DateTimeField(blank=True, null=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("operator_note", models.TextField(blank=True, default="")),
                (
                    "acknowledged_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="acknowledged_policy_review_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "acknowledged_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="acknowledged_policy_review_items",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="policy_review_items",
                        to="services.environment",
                    ),
                ),
                (
                    "evaluation_snapshot",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="policy_review_items",
                        to="slos.sloevaluationsnapshot",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reliability_policy_review_items",
                        to="organizations.organization",
                    ),
                ),
                (
                    "policy",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="review_items",
                        to="slos.reliabilitypolicy",
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resolved_policy_review_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "resolved_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resolved_policy_review_items",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="policy_review_items",
                        to="services.service",
                    ),
                ),
                (
                    "slo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="policy_review_items",
                        to="slos.servicelevelobjective",
                    ),
                ),
            ],
            options={
                "verbose_name": "Reliability Policy Review Item",
                "verbose_name_plural": "Reliability Policy Review Items",
                "db_table": "slos_reliability_policy_review_item",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "status", "-created_at"],
                        name="idx_rel_rev_org_status_ts",
                    ),
                    models.Index(
                        fields=["organization", "slo", "policy", "condition_code"],
                        name="idx_rel_rev_lookup",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("condition_code__in", ["budget_warning", "critical_burn_rate", "slo_breach", "budget_exhausted", "insufficient_data"])
                        ),
                        name="chk_rel_rev_condition_code",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("status__in", ["open", "acknowledged", "dismissed", "resolved"])),
                        name="chk_rel_rev_valid_status",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("severity__in", ["info", "warning", "error", "critical"])),
                        name="chk_rel_rev_valid_severity",
                    ),
                ],
            },
        ),
    ]
