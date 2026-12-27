# Generated manually matching Django 5.1.15 schema for apps.incidents L3 Investigation Workspace

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("incidents", "0003_phase4_3_incident_intelligence_and_reviews"),
        ("organizations", "0001_initial"),
        ("services", "0002_service_dependency_mapping_and_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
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
                    ("evidence_attached", "Evidence Attached"),
                    ("evidence_removed", "Evidence Removed"),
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
                        "evidence_attached",
                        "evidence_removed",
                        "note_added",
                        "resolution_recorded",
                        "incident_closed",
                    ]
                ),
                name="chk_inc_timeline_valid_type",
            ),
        ),
        migrations.AlterModelOptions(
            name="incidenttimelineevent",
            options={
                "ordering": ["occurred_at", "created_at", "id"],
                "verbose_name": "Incident Timeline Event",
                "verbose_name_plural": "Incident Timeline Events",
            },
        ),
        migrations.CreateModel(
            name="IncidentEvidenceItem",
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
                    "source_type",
                    models.CharField(
                        choices=[
                            ("log_event", "Log Event"),
                            ("trace", "Distributed Trace"),
                            ("trace_span", "Trace Span"),
                            ("alert", "Alert"),
                            ("metric_series", "Metric Series"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("source_identifier", models.CharField(db_index=True, max_length=128)),
                (
                    "source_label",
                    models.CharField(blank=True, default="", max_length=255),
                ),
                (
                    "confidence_class",
                    models.CharField(
                        choices=[("explicit_confirmed", "Explicitly Confirmed")],
                        default="explicit_confirmed",
                        max_length=24,
                    ),
                ),
                (
                    "evidence_note",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("snapshot_summary", models.JSONField(blank=True, default=dict)),
                (
                    "removed_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                (
                    "removed_reason",
                    models.CharField(blank=True, default="", max_length=300),
                ),
                (
                    "attached_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attached_incident_evidence_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "attached_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="attached_incident_evidence_items",
                        to="organizations.OrganizationMembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evidence_items",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_evidence_items",
                        to="organizations.Organization",
                    ),
                ),
                (
                    "removed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="removed_incident_evidence_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "source_environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_evidence_items",
                        to="services.environment",
                    ),
                ),
                (
                    "source_service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_evidence_items",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Evidence Item",
                "verbose_name_plural": "Incident Evidence Items",
                "db_table": "incidents_evidence_item",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="incidentevidenceitem",
            index=models.Index(
                fields=["incident", "removed_at", "-created_at"],
                name="idx_inc_evid_inc_rm_ts",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentevidenceitem",
            index=models.Index(
                fields=["organization", "source_type", "source_identifier"],
                name="idx_inc_evid_org_ref",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentevidenceitem",
            constraint=models.UniqueConstraint(
                condition=models.Q(removed_at__isnull=True),
                fields=("incident", "source_type", "source_identifier"),
                name="uniq_active_incident_evidence_ref",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentevidenceitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    source_type__in=[
                        "log_event",
                        "trace",
                        "trace_span",
                        "alert",
                        "metric_series",
                    ]
                ),
                name="chk_inc_evidence_valid_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentevidenceitem",
            constraint=models.CheckConstraint(
                condition=models.Q(confidence_class__in=["explicit_confirmed"]),
                name="chk_inc_evidence_valid_conf",
            ),
        ),
    ]
