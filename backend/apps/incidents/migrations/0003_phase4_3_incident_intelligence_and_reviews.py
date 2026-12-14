# Generated manually matching Django 5.1.15 schema for apps.incidents Phase 4.3

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("incidents", "0002_incident_correlation_and_rca"),
        ("organizations", "0001_initial"),
        ("services", "0002_service_dependency_mapping_and_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="incident",
            name="priority",
            field=models.CharField(
                choices=[
                    ("P1", "P1 - Critical"),
                    ("P2", "P2 - High"),
                    ("P3", "P3 - Medium"),
                    ("P4", "P4 - Low"),
                ],
                db_index=True,
                default="P2",
                max_length=8,
            ),
        ),
        migrations.AddIndex(
            model_name="incident",
            index=models.Index(
                fields=["organization", "priority", "status"],
                name="idx_incident_org_pri_st",
            ),
        ),
        migrations.AddConstraint(
            model_name="incident",
            constraint=models.CheckConstraint(
                condition=models.Q(priority__in=["P1", "P2", "P3", "P4"]),
                name="chk_incident_valid_priority",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="incidenttimelineevent",
            name="chk_inc_timeline_valid_type",
        ),
        migrations.AlterField(
            model_name="incidenttimelineevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("incident_created", "Incident Created"),
                    ("status_changed", "Status Changed"),
                    ("severity_changed", "Severity Changed"),
                    ("priority_changed", "Priority Changed"),
                    ("assignment_changed", "Assignment Changed"),
                    ("alert_correlated", "Alert Correlated"),
                    ("correlation_updated", "Correlation Updated"),
                    ("root_cause_decision", "Root Cause Decision"),
                    ("affected_service_updated", "Affected Service Updated"),
                    ("postmortem_updated", "Post-Incident Review Updated"),
                    ("note_added", "Note Added"),
                    ("resolution_recorded", "Resolution Recorded"),
                    ("incident_closed", "Incident Closed"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="incidenttimelineevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    event_type__in=[
                        "incident_created",
                        "status_changed",
                        "severity_changed",
                        "priority_changed",
                        "assignment_changed",
                        "alert_correlated",
                        "correlation_updated",
                        "root_cause_decision",
                        "affected_service_updated",
                        "postmortem_updated",
                        "note_added",
                        "resolution_recorded",
                        "incident_closed",
                    ]
                ),
                name="chk_inc_timeline_valid_type",
            ),
        ),
        migrations.CreateModel(
            name="IncidentAffectedService",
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
                    "impact_role",
                    models.CharField(
                        choices=[
                            ("primary", "Primary"),
                            ("upstream", "Upstream"),
                            ("downstream", "Downstream"),
                            ("impacted", "Impacted"),
                        ],
                        db_index=True,
                        default="impacted",
                        max_length=24,
                    ),
                ),
                ("notes", models.CharField(blank=True, default="", max_length=300)),
                (
                    "added_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="added_incident_affected_services",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "added_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="added_incident_affected_services",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="affected_services",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_affected_services",
                        to="organizations.organization",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_affections",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Affected Service",
                "verbose_name_plural": "Incident Affected Services",
                "db_table": "incidents_affected_service",
                "ordering": ["impact_role", "created_at"],
            },
        ),
        migrations.CreateModel(
            name="PostIncidentReview",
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
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Draft"),
                            ("in_review", "In Review"),
                            ("published", "Published"),
                        ],
                        db_index=True,
                        default="draft",
                        max_length=24,
                    ),
                ),
                ("summary", models.TextField(blank=True, default="")),
                ("root_cause", models.TextField(blank=True, default="")),
                ("contributing_factors", models.JSONField(blank=True, default=list)),
                ("customer_and_service_impact", models.TextField(blank=True, default="")),
                ("detection_and_response_timeline", models.JSONField(blank=True, default=list)),
                ("resolution_actions", models.TextField(blank=True, default="")),
                ("lessons_learned", models.TextField(blank=True, default="")),
                ("follow_up_tasks", models.JSONField(blank=True, default=list)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                (
                    "affected_services",
                    models.ManyToManyField(
                        blank=True,
                        related_name="post_incident_reviews",
                        to="services.service",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_post_incident_reviews",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "incident",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="post_incident_review",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="post_incident_reviews",
                        to="organizations.organization",
                    ),
                ),
                (
                    "published_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="published_post_incident_reviews",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="updated_post_incident_reviews",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Post-Incident Review",
                "verbose_name_plural": "Post-Incident Reviews",
                "db_table": "incidents_post_incident_review",
                "ordering": ["-updated_at", "-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="incidentaffectedservice",
            index=models.Index(
                fields=["organization", "service", "incident"],
                name="idx_inc_aff_svc_org_svc",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentaffectedservice",
            constraint=models.UniqueConstraint(
                fields=("incident", "service"),
                name="uniq_inc_affected_service",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentaffectedservice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    impact_role__in=["primary", "upstream", "downstream", "impacted"]
                ),
                name="chk_inc_aff_svc_valid_role",
            ),
        ),
        migrations.AddIndex(
            model_name="postincidentreview",
            index=models.Index(
                fields=["organization", "status", "-updated_at"],
                name="idx_pir_org_status_ts",
            ),
        ),
        migrations.AddConstraint(
            model_name="postincidentreview",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["draft", "in_review", "published"]),
                name="chk_pir_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="postincidentreview",
            constraint=models.CheckConstraint(
                condition=~models.Q(status="published", published_at__isnull=True),
                name="chk_pir_published_ts",
            ),
        ),
    ]
