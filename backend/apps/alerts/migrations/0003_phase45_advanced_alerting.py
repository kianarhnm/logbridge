# Generated manually matching Django 5.1.15 schema for Phase 4.5 Advanced Alerting

import uuid
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):

    dependencies = [
        ("alerts", "0002_slo_burn_rate_rule_type"),
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # 1. AlertRule constraints + Phase 4.5 routing/grouping fields
        migrations.RemoveConstraint(
            model_name="alertrule",
            name="chk_alert_rule_valid_type",
        ),
        migrations.AlterField(
            model_name="alertrule",
            name="rule_type",
            field=models.CharField(
                choices=[
                    ("event_match", "Event Match"),
                    ("event_threshold", "Event Threshold"),
                    ("error_rate", "Error Rate"),
                    ("metric_threshold", "Metric Threshold"),
                    ("slo_burn_rate", "SLO Burn Rate"),
                    ("slo_compliance", "SLO Compliance"),
                    ("service_health", "Service Health"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="alertrule",
            name="owner_team",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="alert_rules",
                to="organizations.team",
            ),
        ),
        migrations.AddField(
            model_name="alertrule",
            name="assigned_membership",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assigned_alert_rules",
                to="organizations.organizationmembership",
            ),
        ),
        migrations.AddField(
            model_name="alertrule",
            name="routing_config",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="alertrule",
            name="grouping_config",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddConstraint(
            model_name="alertrule",
            constraint=models.CheckConstraint(
                condition=Q(
                    rule_type__in=[
                        "event_match",
                        "event_threshold",
                        "error_rate",
                        "metric_threshold",
                        "slo_burn_rate",
                        "slo_compliance",
                        "service_health",
                    ]
                ),
                name="chk_alert_rule_valid_type",
            ),
        ),
        # 2. Alert status, snooze, routing, escalation, and grouping fields
        migrations.RemoveConstraint(
            model_name="alert",
            name="uniq_active_alert_correlation_fp",
        ),
        migrations.RemoveConstraint(
            model_name="alert",
            name="chk_alert_valid_status",
        ),
        migrations.AlterField(
            model_name="alert",
            name="status",
            field=models.CharField(
                choices=[
                    ("open", "Open"),
                    ("acknowledged", "Acknowledged"),
                    ("snoozed", "Snoozed"),
                    ("resolved", "Resolved"),
                    ("reopened", "Reopened"),
                ],
                db_index=True,
                default="open",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="alert",
            name="group_key",
            field=models.CharField(blank=True, db_index=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="alert",
            name="assigned_team",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assigned_alerts",
                to="organizations.team",
            ),
        ),
        migrations.AddField(
            model_name="alert",
            name="assigned_membership",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="assigned_alerts",
                to="organizations.organizationmembership",
            ),
        ),
        migrations.AddField(
            model_name="alert",
            name="escalation_level",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="alert",
            name="last_escalated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="alert",
            name="snoozed_until",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="alert",
            name="snoozed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="alert",
            name="snoozed_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="snoozed_alerts",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="alert",
            name="snoozed_by_membership",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="snoozed_alerts",
                to="organizations.organizationmembership",
            ),
        ),
        migrations.AddField(
            model_name="alert",
            name="snooze_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.UniqueConstraint(
                condition=Q(status__in=["open", "acknowledged", "snoozed", "reopened"]),
                fields=("organization", "service", "fingerprint"),
                name="uniq_active_alert_correlation_fp",
            ),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=Q(
                    status__in=["open", "acknowledged", "snoozed", "resolved", "reopened"]
                ),
                name="chk_alert_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=~Q(status="snoozed") | Q(snoozed_until__isnull=False),
                name="chk_alert_snoozed_requires_until",
            ),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=Q(escalation_level__gte=0) & Q(escalation_level__lte=5),
                name="chk_alert_escalation_level_bounds",
            ),
        ),
        migrations.AddIndex(
            model_name="alert",
            index=models.Index(
                fields=["organization", "group_key", "status"],
                name="idx_alert_org_group_st",
            ),
        ),
        migrations.AddIndex(
            model_name="alert",
            index=models.Index(
                fields=["organization", "assigned_team", "status"],
                name="idx_alert_org_asgn_st",
            ),
        ),
        # 3. AlertSuppressionRule table
        migrations.CreateModel(
            name="AlertSuppressionRule",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=160)),
                ("description", models.TextField(blank=True, default="")),
                ("monitoring_module", models.CharField(blank=True, db_index=True, default="", max_length=32)),
                ("max_severity", models.CharField(choices=[("debug", "Debug"), ("info", "Info"), ("warning", "Warning"), ("error", "Error"), ("critical", "Critical")], default="error", max_length=16)),
                ("allow_critical_suppression", models.BooleanField(default=False)),
                ("starts_at", models.DateTimeField(db_index=True)),
                ("ends_at", models.DateTimeField(db_index=True)),
                ("reason", models.TextField(blank=True, default="")),
                ("is_revoked", models.BooleanField(db_index=True, default=False)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_alert_suppression_rules", to=settings.AUTH_USER_MODEL)),
                ("created_by_membership", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_alert_suppression_rules", to="organizations.organizationmembership")),
                ("environment", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="alert_suppression_rules", to="services.environment")),
                ("organization", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="alert_suppression_rules", to="organizations.organization")),
                ("revoked_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="revoked_alert_suppression_rules", to=settings.AUTH_USER_MODEL)),
                ("revoked_by_membership", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="revoked_alert_suppression_rules", to="organizations.organizationmembership")),
                ("rule", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="suppression_rules", to="alerts.alertrule")),
                ("service", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="alert_suppression_rules", to="services.service")),
            ],
            options={
                "verbose_name": "Alert Suppression Rule",
                "verbose_name_plural": "Alert Suppression Rules",
                "db_table": "alerts_suppression_rule",
                "ordering": ["-starts_at", "-created_at"],
            },
        ),
        migrations.AddConstraint(
            model_name="alertsuppressionrule",
            constraint=models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="chk_alert_supp_window",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsuppressionrule",
            constraint=models.CheckConstraint(
                condition=Q(max_severity__in=["debug", "info", "warning", "error", "critical"]),
                name="chk_alert_supp_max_sev",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsuppressionrule",
            constraint=models.CheckConstraint(
                condition=Q(allow_critical_suppression=True) | ~Q(max_severity="critical"),
                name="chk_alert_supp_crit_guard",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsuppressionrule",
            constraint=models.CheckConstraint(
                condition=Q(monitoring_module="")
                | Q(
                    monitoring_module__in=[
                        "software",
                        "infrastructure",
                        "database",
                        "network",
                        "security",
                        "storage_backup",
                    ]
                ),
                name="chk_alert_supp_mod_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="alertsuppressionrule",
            index=models.Index(
                fields=["organization", "is_revoked", "starts_at", "ends_at"],
                name="idx_alert_supp_org_win",
            ),
        ),
        migrations.AddIndex(
            model_name="alertsuppressionrule",
            index=models.Index(
                fields=["organization", "service", "is_revoked", "ends_at"],
                name="idx_alert_supp_svc_win",
            ),
        ),
        # 4. AlertRuleEvaluation outcome & source fields
        migrations.RemoveConstraint(
            model_name="alertruleevaluation",
            name="chk_alert_eval_valid_outcome",
        ),
        migrations.AlterField(
            model_name="alertruleevaluation",
            name="outcome",
            field=models.CharField(
                choices=[
                    ("not_matched", "Not Matched"),
                    ("created_alert", "Created Alert"),
                    ("updated_alert", "Updated Alert"),
                    ("cooldown_suppressed", "Cooldown Suppressed"),
                    ("maintenance_suppressed", "Maintenance Suppressed"),
                    ("snooze_suppressed", "Snooze Suppressed"),
                    ("insufficient_telemetry", "Insufficient Telemetry"),
                    ("reopened_alert", "Reopened Alert"),
                    ("resolved_retained", "Resolved Retained"),
                    ("auto_resolved", "Auto Resolved"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="alertruleevaluation",
            name="evaluation_source",
            field=models.CharField(
                choices=[
                    ("telemetry", "Telemetry"),
                    ("slo_evaluation", "SLO Evaluation"),
                    ("service_health", "Service Health"),
                    ("manual_evaluation", "Manual Evaluation"),
                ],
                db_index=True,
                default="telemetry",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="alertruleevaluation",
            name="suppression_rule",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="suppressed_evaluations",
                to="alerts.alertsuppressionrule",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertruleevaluation",
            constraint=models.CheckConstraint(
                condition=Q(
                    outcome__in=[
                        "not_matched",
                        "created_alert",
                        "updated_alert",
                        "cooldown_suppressed",
                        "maintenance_suppressed",
                        "snooze_suppressed",
                        "insufficient_telemetry",
                        "reopened_alert",
                        "resolved_retained",
                        "auto_resolved",
                    ]
                ),
                name="chk_alert_eval_valid_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertruleevaluation",
            constraint=models.CheckConstraint(
                condition=Q(
                    evaluation_source__in=[
                        "telemetry",
                        "slo_evaluation",
                        "service_health",
                        "manual_evaluation",
                    ]
                ),
                name="chk_alert_eval_valid_source",
            ),
        ),
    ]
