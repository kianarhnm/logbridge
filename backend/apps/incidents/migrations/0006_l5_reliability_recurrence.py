# Generated manually matching Django 5.1.15 schema for apps.incidents L5 Reliability Intelligence

import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("incidents", "0005_l4_incident_action_items"),
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="IncidentRecurrenceLink",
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
                    "classification",
                    models.CharField(
                        choices=[
                            ("confirmed_relationship", "Confirmed Relationship"),
                            ("potential_match", "Potential Match"),
                            ("unconfirmed", "Unconfirmed"),
                            ("insufficient_data", "Insufficient Data"),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                (
                    "origin",
                    models.CharField(
                        choices=[
                            ("operator_confirmed", "Operator Confirmed"),
                            ("operator_rejected", "Operator Rejected"),
                        ],
                        default="operator_confirmed",
                        max_length=32,
                    ),
                ),
                ("rationale", models.CharField(blank=True, default="", max_length=500)),
                ("evidence_summary", models.JSONField(blank=True, default=dict)),
                (
                    "decided_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_recurrence_decisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_recurrence_decisions",
                        to="organizations.OrganizationMembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recurrence_links",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_recurrence_links",
                        to="organizations.Organization",
                    ),
                ),
                (
                    "related_incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="subsequent_recurrence_links",
                        to="incidents.incident",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Recurrence Link",
                "verbose_name_plural": "Incident Recurrence Links",
                "db_table": "incidents_recurrence_link",
                "ordering": ["-decided_at", "-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="incidentrecurrencelink",
            index=models.Index(
                fields=["organization", "classification", "-decided_at"],
                name="idx_inc_rec_org_class_ts",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentrecurrencelink",
            index=models.Index(
                fields=["incident", "classification"],
                name="idx_inc_rec_inc_class",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentrecurrencelink",
            index=models.Index(
                fields=["related_incident", "classification"],
                name="idx_inc_rec_rel_class",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrecurrencelink",
            constraint=models.UniqueConstraint(
                fields=("incident", "related_incident"),
                name="uniq_inc_recurrence_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrecurrencelink",
            constraint=models.CheckConstraint(
                condition=models.Q(("incident", models.F("related_incident")), _negated=True),
                name="chk_inc_rec_not_self",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrecurrencelink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    classification__in=[
                        "confirmed_relationship",
                        "potential_match",
                        "unconfirmed",
                        "insufficient_data",
                    ]
                ),
                name="chk_inc_rec_valid_class",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentrecurrencelink",
            constraint=models.CheckConstraint(
                condition=models.Q(origin__in=["operator_confirmed", "operator_rejected"]),
                name="chk_inc_rec_valid_origin",
            ),
        ),
    ]
