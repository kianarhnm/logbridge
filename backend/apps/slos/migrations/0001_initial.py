# Generated manually matching Django 5.1.15 schema for apps.slos

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("alerts", "0002_slo_burn_rate_rule_type"),
        ("incidents", "0001_initial"),
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ServiceLevelObjective",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "monitoring_module",
                    models.CharField(
                        choices=[
                            ("software", "Software"),
                            ("infrastructure", "Infrastructure"),
                            ("database", "Database"),
                            ("network", "Network"),
                            ("security", "Security"),
                            ("storage_backup", "Storage & Backup"),
                        ],
                        db_index=True,
                        default="software",
                        max_length=32,
                    ),
                ),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "sli_type",
                    models.CharField(
                        choices=[
                            ("availability", "Availability"),
                            ("error_rate", "Error Rate"),
                            ("latency", "Latency"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("target_pct", models.FloatField()),
                ("window_days", models.PositiveIntegerField(default=30)),
                ("evaluation_config", models.JSONField(default=dict)),
                (
                    "status",
                    models.CharField(
                        choices=[("active", "Active"), ("archived", "Archived")],
                        db_index=True,
                        default="active",
                        max_length=16,
                    ),
                ),
                ("last_evaluated_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                (
                    "alert_rule",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo",
                        to="alerts.alertrule",
                    ),
                ),
                (
                    "archived_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="archived_slos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "archived_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="archived_slos",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_slos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_slos",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slos",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slos",
                        to="organizations.organization",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slos",
                        to="services.service",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_slos",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_slos",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Service Level Objective",
                "verbose_name_plural": "Service Level Objectives",
                "db_table": "slos_slo",
                "ordering": ["name", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="SLOEvaluationSnapshot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("window_start", models.DateTimeField(db_index=True)),
                ("window_end", models.DateTimeField(db_index=True)),
                ("evaluated_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                (
                    "data_status",
                    models.CharField(
                        choices=[
                            ("healthy", "Healthy"),
                            ("warning", "Warning"),
                            ("breaching", "Breaching"),
                            ("exhausted", "Exhausted"),
                            ("no_data", "No Data"),
                            ("insufficient_telemetry", "Insufficient Telemetry"),
                            ("unsupported_telemetry", "Unsupported Telemetry"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                ("status_reason", models.TextField(blank=True, default="")),
                ("telemetry_source_used", models.CharField(blank=True, default="none", max_length=32)),
                ("good_events", models.PositiveBigIntegerField(default=0)),
                ("bad_events", models.PositiveBigIntegerField(default=0)),
                ("total_events", models.PositiveBigIntegerField(default=0)),
                ("sli_value", models.FloatField(blank=True, null=True)),
                ("target_pct", models.FloatField()),
                ("allowed_error_budget_pct", models.FloatField()),
                ("consumed_error_budget_pct", models.FloatField(blank=True, null=True)),
                ("remaining_error_budget_pct", models.FloatField(blank=True, null=True)),
                ("remaining_budget_share_pct", models.FloatField(blank=True, null=True)),
                ("burn_rate", models.FloatField(blank=True, null=True)),
                ("short_window_burn_rate", models.FloatField(blank=True, null=True)),
                ("window_coverage_pct", models.FloatField(default=0.0)),
                ("is_incomplete_window", models.BooleanField(default=True)),
                ("is_meeting_target", models.BooleanField(blank=True, null=True)),
                ("is_exhausted", models.BooleanField(default=False)),
                ("breaching_burn_rate", models.BooleanField(default=False)),
                ("daily_series", models.JSONField(blank=True, default=list)),
                ("evaluation_metadata", models.JSONField(blank=True, default=dict)),
                (
                    "alert",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_snapshots",
                        to="alerts.alert",
                    ),
                ),
                (
                    "evaluated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_evaluations",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "evaluated_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_evaluations",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_snapshots",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="slo_evaluations",
                        to="organizations.organization",
                    ),
                ),
                (
                    "slo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluations",
                        to="slos.servicelevelobjective",
                    ),
                ),
            ],
            options={
                "verbose_name": "SLO Evaluation Snapshot",
                "verbose_name_plural": "SLO Evaluation Snapshots",
                "db_table": "slos_evaluation_snapshot",
                "ordering": ["-evaluated_at", "-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="servicelevelobjective",
            index=models.Index(fields=["organization", "service", "status"], name="idx_slo_org_svc_status"),
        ),
        migrations.AddIndex(
            model_name="servicelevelobjective",
            index=models.Index(fields=["organization", "status", "-created_at"], name="idx_slo_org_status_ts"),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "active")),
                fields=("organization", "service", "name"),
                name="uniq_active_slo_org_svc_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("sli_type__in", ["availability", "error_rate", "latency"])),
                name="chk_slo_valid_sli_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "archived"])),
                name="chk_slo_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("target_pct__gt", 0.0), ("target_pct__lt", 100.0)),
                name="chk_slo_target_pct_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(("window_days__in", [7, 30, 90])),
                name="chk_slo_valid_window_days",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicelevelobjective",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "monitoring_module__in",
                        ["software", "infrastructure", "database", "network", "security", "storage_backup"],
                    )
                ),
                name="chk_slo_canonical_mod",
            ),
        ),
        migrations.AddIndex(
            model_name="sloevaluationsnapshot",
            index=models.Index(fields=["organization", "slo", "-evaluated_at"], name="idx_slo_snap_slo_eval_ts"),
        ),
        migrations.AddIndex(
            model_name="sloevaluationsnapshot",
            index=models.Index(fields=["organization", "data_status", "-evaluated_at"], name="idx_slo_snap_status_ts"),
        ),
        migrations.AddConstraint(
            model_name="sloevaluationsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "data_status__in",
                        [
                            "healthy",
                            "warning",
                            "breaching",
                            "exhausted",
                            "no_data",
                            "insufficient_telemetry",
                            "unsupported_telemetry",
                        ],
                    )
                ),
                name="chk_slo_snap_data_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="sloevaluationsnapshot",
            constraint=models.CheckConstraint(
                condition=models.Q(("good_events__gte", 0), ("bad_events__gte", 0), ("total_events__gte", 0)),
                name="chk_slo_snap_counts_non_neg",
            ),
        ),
    ]
