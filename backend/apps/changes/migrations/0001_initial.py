# Generated for Django 5.1.15 — Change Impact Analysis

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("incidents", "0003_phase4_3_incident_intelligence_and_reviews"),
        ("organizations", "0001_initial"),
        ("services", "0002_service_dependency_mapping_and_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ChangeEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("title", models.CharField(max_length=200)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "change_type",
                    models.CharField(
                        choices=[
                            ("deployment", "Deployment"),
                            ("release", "Release"),
                            ("configuration", "Configuration"),
                            ("infrastructure", "Infrastructure"),
                            ("database_migration", "Database Migration"),
                            ("network", "Network"),
                            ("security_policy", "Security Policy"),
                            ("maintenance", "Maintenance"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("planned", "Planned"),
                            ("in_progress", "In Progress"),
                            ("completed", "Completed"),
                            ("rolled_back", "Rolled Back"),
                            ("failed", "Failed"),
                            ("cancelled", "Cancelled"),
                        ],
                        db_index=True,
                        default="completed",
                        max_length=24,
                    ),
                ),
                (
                    "environment_type",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("development", "Development"),
                            ("staging", "Staging"),
                            ("production", "Production"),
                            ("custom", "Custom"),
                        ],
                        db_index=True,
                        default="",
                        max_length=24,
                    ),
                ),
                ("started_at", models.DateTimeField(db_index=True)),
                ("completed_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("initiator_label", models.CharField(blank=True, default="", max_length=160)),
                (
                    "release_identifier",
                    models.CharField(blank=True, db_index=True, default="", max_length=128),
                ),
                ("rollback_plan", models.TextField(blank=True, default="")),
                ("rollback_reference", models.CharField(blank=True, default="", max_length=160)),
                ("rolled_back_at", models.DateTimeField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_change_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_change_events",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "initiator",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="initiated_change_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "initiator_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="initiated_change_events",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_events",
                        to="organizations.organization",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_change_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_change_events",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Change Event",
                "verbose_name_plural": "Change Events",
                "db_table": "changes_change_event",
                "ordering": ["-started_at", "-created_at"],
            },
        ),
        migrations.CreateModel(
            name="ChangeEventService",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "change_event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="affected_service_links",
                        to="changes.changeevent",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_event_links",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_event_services",
                        to="organizations.organization",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_event_links",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Change Event Service",
                "verbose_name_plural": "Change Event Services",
                "db_table": "changes_change_event_service",
                "ordering": ["created_at"],
            },
        ),
        migrations.CreateModel(
            name="ChangeImpactAnalysis",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("baseline_window_minutes", models.PositiveIntegerField(default=60)),
                ("post_window_minutes", models.PositiveIntegerField(default=60)),
                ("baseline_start", models.DateTimeField()),
                ("baseline_end", models.DateTimeField()),
                ("post_start", models.DateTimeField()),
                ("post_end", models.DateTimeField()),
                (
                    "association_level",
                    models.CharField(
                        choices=[
                            ("strongly_associated", "Strongly Associated"),
                            ("potentially_related", "Potentially Related"),
                            ("temporally_correlated", "Temporally Correlated"),
                            ("insufficient_evidence", "Insufficient Evidence"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                ("confidence_score", models.FloatField(blank=True, null=True)),
                ("summary", models.TextField(blank=True, default="")),
                ("has_sufficient_telemetry", models.BooleanField(default=False)),
                ("direct_services_count", models.PositiveIntegerField(default=0)),
                ("dependent_services_count", models.PositiveIntegerField(default=0)),
                ("alerts_count", models.PositiveIntegerField(default=0)),
                ("incidents_count", models.PositiveIntegerField(default=0)),
                ("slo_regressions_count", models.PositiveIntegerField(default=0)),
                ("result_payload", models.JSONField(blank=True, default=dict)),
                (
                    "analyzed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="run_change_impact_analyses",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "analyzed_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="run_change_impact_analyses",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "change_event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="impact_analyses",
                        to="changes.changeevent",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_impact_analyses",
                        to="organizations.organization",
                    ),
                ),
            ],
            options={
                "verbose_name": "Change Impact Analysis",
                "verbose_name_plural": "Change Impact Analyses",
                "db_table": "changes_impact_analysis",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="ChangeIncidentLink",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "relationship_label",
                    models.CharField(
                        choices=[
                            ("strongly_associated", "Strongly Associated"),
                            ("potentially_related", "Potentially Related"),
                            ("temporally_correlated", "Temporally Correlated"),
                            ("insufficient_evidence", "Insufficient Evidence"),
                        ],
                        default="potentially_related",
                        max_length=32,
                    ),
                ),
                ("rationale", models.TextField(blank=True, default="")),
                (
                    "change_event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_links",
                        to="changes.changeevent",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_links",
                        to="incidents.incident",
                    ),
                ),
                (
                    "linked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="linked_change_incidents",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "linked_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="linked_change_incidents",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_incident_links",
                        to="organizations.organization",
                    ),
                ),
            ],
            options={
                "verbose_name": "Change Incident Link",
                "verbose_name_plural": "Change Incident Links",
                "db_table": "changes_change_incident_link",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="changeevent",
            index=models.Index(
                fields=["organization", "-started_at", "-created_at"],
                name="idx_chg_event_org_start",
            ),
        ),
        migrations.AddIndex(
            model_name="changeevent",
            index=models.Index(
                fields=["organization", "change_type", "status"],
                name="idx_chg_event_org_type_st",
            ),
        ),
        migrations.AddIndex(
            model_name="changeevent",
            index=models.Index(
                fields=["organization", "release_identifier"],
                name="idx_chg_event_org_rel",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "change_type__in",
                        [
                            "deployment",
                            "release",
                            "configuration",
                            "infrastructure",
                            "database_migration",
                            "network",
                            "security_policy",
                            "maintenance",
                        ],
                    )
                ),
                name="chk_chg_event_valid_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "status__in",
                        [
                            "planned",
                            "in_progress",
                            "completed",
                            "rolled_back",
                            "failed",
                            "cancelled",
                        ],
                    )
                ),
                name="chk_chg_event_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "environment_type__in",
                        [
                            "",
                            "development",
                            "staging",
                            "production",
                            "custom",
                        ],
                    )
                ),
                name="chk_chg_event_valid_env_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("completed_at__isnull", True),
                    ("completed_at__gte", models.F("started_at")),
                    _connector="OR",
                ),
                name="chk_chg_event_completed_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("rolled_back_at__isnull", True),
                    ("rolled_back_at__gte", models.F("started_at")),
                    _connector="OR",
                ),
                name="chk_chg_event_rollback_after_start",
            ),
        ),
        migrations.AddIndex(
            model_name="changeeventservice",
            index=models.Index(
                fields=["organization", "service"],
                name="idx_chg_svc_org_svc",
            ),
        ),
        migrations.AddIndex(
            model_name="changeeventservice",
            index=models.Index(
                fields=["organization", "environment"],
                name="idx_chg_svc_org_env",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeeventservice",
            constraint=models.UniqueConstraint(
                condition=models.Q(("environment__isnull", False)),
                fields=("change_event", "service", "environment"),
                name="uniq_chg_svc_with_env",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeeventservice",
            constraint=models.UniqueConstraint(
                condition=models.Q(("environment__isnull", True)),
                fields=("change_event", "service"),
                name="uniq_chg_svc_no_env",
            ),
        ),
        migrations.AddIndex(
            model_name="changeimpactanalysis",
            index=models.Index(
                fields=["change_event", "-created_at"],
                name="idx_chg_ana_chg_created",
            ),
        ),
        migrations.AddIndex(
            model_name="changeimpactanalysis",
            index=models.Index(
                fields=["organization", "association_level"],
                name="idx_chg_ana_org_level",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeimpactanalysis",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "association_level__in",
                        [
                            "strongly_associated",
                            "potentially_related",
                            "temporally_correlated",
                            "insufficient_evidence",
                        ],
                    )
                ),
                name="chk_chg_ana_valid_level",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeimpactanalysis",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("baseline_window_minutes__gte", 5),
                    ("baseline_window_minutes__lte", 10080),
                    ("post_window_minutes__gte", 5),
                    ("post_window_minutes__lte", 10080),
                ),
                name="chk_chg_ana_window_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeimpactanalysis",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("baseline_start__lt", models.F("baseline_end")),
                    ("post_start__lt", models.F("post_end")),
                ),
                name="chk_chg_ana_window_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeimpactanalysis",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("confidence_score__isnull", True),
                    models.Q(("confidence_score__gte", 0.0), ("confidence_score__lte", 1.0)),
                    _connector="OR",
                ),
                name="chk_chg_ana_conf_bounds",
            ),
        ),
        migrations.AddIndex(
            model_name="changeincidentlink",
            index=models.Index(
                fields=["organization", "incident"],
                name="idx_chg_inc_org_inc",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeincidentlink",
            constraint=models.UniqueConstraint(
                fields=("change_event", "incident"),
                name="uniq_chg_inc_link",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeincidentlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "relationship_label__in",
                        [
                            "temporally_correlated",
                            "potentially_related",
                            "strongly_associated",
                            "insufficient_evidence",
                        ],
                    )
                ),
                name="chk_chg_inc_valid_label",
            ),
        ),
    ]
