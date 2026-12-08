# Generated manually matching Django 5.1.15 schema for apps.incidents

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("alerts", "0001_initial"),
        ("incidents", "0001_initial"),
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
                    ("assignment_changed", "Assignment Changed"),
                    ("alert_correlated", "Alert Correlated"),
                    ("correlation_updated", "Correlation Updated"),
                    ("root_cause_decision", "Root Cause Decision"),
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
                        "assignment_changed",
                        "alert_correlated",
                        "correlation_updated",
                        "root_cause_decision",
                        "note_added",
                        "resolution_recorded",
                        "incident_closed",
                    ]
                ),
                name="chk_inc_timeline_valid_type",
            ),
        ),
        migrations.CreateModel(
            name="IncidentCorrelationLink",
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
                    "link_category",
                    models.CharField(
                        choices=[
                            ("topology_cascade", "Topology Cascade"),
                            ("duplicate_candidate", "Duplicate Incident Candidate"),
                            ("shared_root_cause", "Shared Root Cause"),
                            ("same_service_signal", "Same Service Signal"),
                            ("manual_link", "Manual Correlation Link"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "relationship_direction",
                    models.CharField(
                        choices=[
                            ("upstream", "Upstream"),
                            ("downstream", "Downstream"),
                            ("peer", "Peer"),
                            ("duplicate", "Duplicate"),
                            ("same_service", "Same Service"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("correlation_rule_key", models.CharField(db_index=True, max_length=64)),
                ("correlation_score", models.FloatField(default=0.5)),
                (
                    "confidence_level",
                    models.CharField(
                        choices=[("high", "High"), ("medium", "Medium"), ("low", "Low")],
                        db_index=True,
                        default="medium",
                        max_length=16,
                    ),
                ),
                (
                    "evidence_classification",
                    models.CharField(
                        choices=[
                            ("observed_fact", "Observed Fact"),
                            ("inferred_relationship", "Inferred Relationship"),
                            ("operator_confirmed", "Operator Confirmed"),
                        ],
                        default="inferred_relationship",
                        max_length=24,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("active", "Active"),
                            ("accepted", "Accepted"),
                            ("rejected", "Rejected"),
                            ("superseded", "Superseded"),
                        ],
                        db_index=True,
                        default="active",
                        max_length=16,
                    ),
                ),
                ("evidence_summary", models.JSONField(blank=True, default=dict)),
                (
                    "detected_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                (
                    "last_evaluated_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                ("evaluation_version", models.PositiveIntegerField(default=1)),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="correlation_links",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_correlation_links",
                        to="organizations.organization",
                    ),
                ),
                (
                    "related_alert",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_correlation_links",
                        to="alerts.alert",
                    ),
                ),
                (
                    "related_incident",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="inbound_correlation_links",
                        to="incidents.incident",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Correlation Link",
                "verbose_name_plural": "Incident Correlation Links",
                "db_table": "incidents_correlation_link",
                "ordering": ["-correlation_score", "-detected_at"],
            },
        ),
        migrations.CreateModel(
            name="IncidentRootCauseAssessment",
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
                ("assessment_version", models.PositiveIntegerField(default=1)),
                ("trigger_reason", models.CharField(default="manual_evaluation", max_length=64)),
                ("window_minutes", models.PositiveIntegerField(default=30)),
                ("top_confidence_score", models.FloatField(blank=True, null=True)),
                (
                    "top_confidence_level",
                    models.CharField(
                        choices=[
                            ("high", "High"),
                            ("medium", "Medium"),
                            ("low", "Low"),
                            ("insufficient", "Insufficient Telemetry"),
                        ],
                        db_index=True,
                        default="insufficient",
                        max_length=16,
                    ),
                ),
                ("is_latest", models.BooleanField(db_index=True, default=True)),
                ("assessment_payload", models.JSONField(blank=True, default=dict)),
                (
                    "evaluated_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                (
                    "evaluated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evaluated_rca_assessments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rca_assessments",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_rca_assessments",
                        to="organizations.organization",
                    ),
                ),
                (
                    "top_candidate_service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="top_rca_assessments",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Root Cause Assessment",
                "verbose_name_plural": "Incident Root Cause Assessments",
                "db_table": "incidents_rca_assessment",
                "ordering": ["-assessment_version", "-evaluated_at"],
            },
        ),
        migrations.CreateModel(
            name="IncidentCorrelationDecision",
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
                    "target_type",
                    models.CharField(
                        choices=[
                            ("root_cause_candidate", "Root Cause Candidate"),
                            ("correlation_link", "Correlation Link"),
                            ("duplicate_incident", "Duplicate Incident"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "decision",
                    models.CharField(
                        choices=[
                            ("confirmed", "Confirmed"),
                            ("rejected", "Rejected"),
                            ("accepted", "Accepted"),
                            ("dismissed", "Dismissed"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("reason", models.TextField(blank=True, default="")),
                ("evidence_snapshot", models.JSONField(blank=True, default=dict)),
                (
                    "decided_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                (
                    "candidate_service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_rca_decisions",
                        to="services.service",
                    ),
                ),
                (
                    "correlation_link",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="operator_decisions",
                        to="incidents.incidentcorrelationlink",
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_correlation_decisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_correlation_decisions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="correlation_decisions",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_correlation_decisions",
                        to="organizations.organization",
                    ),
                ),
                (
                    "related_incident",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="duplicate_operator_decisions",
                        to="incidents.incident",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Correlation Decision",
                "verbose_name_plural": "Incident Correlation Decisions",
                "db_table": "incidents_correlation_decision",
                "ordering": ["-decided_at", "-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="incidentcorrelationlink",
            index=models.Index(
                fields=["incident", "status", "-correlation_score"],
                name="idx_inc_corr_inc_st_score",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentcorrelationlink",
            index=models.Index(
                fields=["organization", "-detected_at"],
                name="idx_inc_corr_org_det",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.UniqueConstraint(
                condition=models.Q(related_alert__isnull=False),
                fields=("incident", "related_alert"),
                name="uniq_inc_corr_inc_alert",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.UniqueConstraint(
                condition=models.Q(related_incident__isnull=False),
                fields=("incident", "related_incident"),
                name="uniq_inc_corr_inc_rel_inc",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(related_alert__isnull=False)
                | models.Q(related_incident__isnull=False),
                name="chk_inc_corr_target_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(related_incident__isnull=True)
                | ~models.Q(incident=models.F("related_incident")),
                name="chk_inc_corr_no_self_inc",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(correlation_score__gte=0.0)
                & models.Q(correlation_score__lte=1.0),
                name="chk_inc_corr_score_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(evaluation_version__gte=1),
                name="chk_inc_corr_eval_ver_gte_1",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    link_category__in=[
                        "topology_cascade",
                        "duplicate_candidate",
                        "shared_root_cause",
                        "same_service_signal",
                        "manual_link",
                    ]
                ),
                name="chk_inc_corr_valid_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    relationship_direction__in=[
                        "upstream",
                        "downstream",
                        "peer",
                        "duplicate",
                        "same_service",
                    ]
                ),
                name="chk_inc_corr_valid_dir",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(confidence_level__in=["high", "medium", "low"]),
                name="chk_inc_corr_valid_conf",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    evidence_classification__in=[
                        "observed_fact",
                        "inferred_relationship",
                        "operator_confirmed",
                    ]
                ),
                name="chk_inc_corr_valid_cls",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["active", "accepted", "rejected", "superseded"]),
                name="chk_inc_corr_valid_status",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentrootcauseassessment",
            index=models.Index(
                fields=["incident", "-evaluated_at"],
                name="idx_inc_rca_inc_eval",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentrootcauseassessment",
            index=models.Index(
                fields=["organization", "-evaluated_at"],
                name="idx_inc_rca_org_eval",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.UniqueConstraint(
                fields=("incident", "assessment_version"),
                name="uniq_inc_rca_inc_ver",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.UniqueConstraint(
                condition=models.Q(is_latest=True),
                fields=("incident",),
                name="uniq_inc_rca_latest",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.CheckConstraint(
                condition=models.Q(assessment_version__gte=1),
                name="chk_inc_rca_ver_gte_1",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.CheckConstraint(
                condition=models.Q(window_minutes__gte=5) & models.Q(window_minutes__lte=240),
                name="chk_inc_rca_window_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.CheckConstraint(
                condition=models.Q(top_confidence_score__isnull=True)
                | (
                    models.Q(top_confidence_score__gte=0.0)
                    & models.Q(top_confidence_score__lte=1.0)
                ),
                name="chk_inc_rca_conf_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrootcauseassessment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    top_confidence_level__in=["high", "medium", "low", "insufficient"]
                ),
                name="chk_inc_rca_valid_conf_lvl",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentcorrelationdecision",
            index=models.Index(
                fields=["incident", "-decided_at", "-created_at"],
                name="idx_inc_dec_inc_ts",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentcorrelationdecision",
            index=models.Index(
                fields=["organization", "-decided_at"],
                name="idx_inc_dec_org_ts",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    target_type__in=[
                        "root_cause_candidate",
                        "correlation_link",
                        "duplicate_incident",
                    ]
                ),
                name="chk_inc_dec_valid_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(decision__in=["confirmed", "rejected", "accepted", "dismissed"]),
                name="chk_inc_dec_valid_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentcorrelationdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(candidate_service__isnull=False)
                | models.Q(correlation_link__isnull=False)
                | models.Q(related_incident__isnull=False),
                name="chk_inc_dec_has_target",
            ),
        ),
    ]
