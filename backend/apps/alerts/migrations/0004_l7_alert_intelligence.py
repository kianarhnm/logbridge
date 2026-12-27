# Generated manually matching Django 5.1.15 schema for L7 Alert Intelligence

import uuid
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q


class Migration(migrations.Migration):

    dependencies = [
        ("alerts", "0003_phase45_advanced_alerting"),
        ("incidents", "0001_initial"),
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AlertStateTransition",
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
                ("from_status", models.CharField(blank=True, default="", max_length=24)),
                ("to_status", models.CharField(blank=True, default="", max_length=24)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("created", "Alert Created"),
                            ("acknowledged", "Acknowledged"),
                            ("resolved", "Resolved"),
                            ("auto_resolved", "Auto Resolved"),
                            ("reopened", "Reopened"),
                            ("snoozed", "Snoozed"),
                            ("unsnoozed", "Unsnoozed"),
                            ("assigned", "Assigned"),
                            ("escalated", "Escalated"),
                            ("incident_created", "Incident Created"),
                            ("incident_linked", "Incident Linked"),
                            ("group_updated", "Group Updated"),
                            ("duplicate_decided", "Duplicate Decision Recorded"),
                            (
                                "false_positive_decided",
                                "False Positive Decision Recorded",
                            ),
                        ],
                        db_index=True,
                        max_length=32,
                    ),
                ),
                ("reason", models.TextField(blank=True, default="")),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "occurred_at",
                    models.DateTimeField(
                        db_index=True,
                        default=django.utils.timezone.now,
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_state_transitions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "actor_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_state_transitions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "alert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="state_transitions",
                        to="alerts.alert",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_state_transitions",
                        to="organizations.organization",
                    ),
                ),
            ],
            options={
                "verbose_name": "Alert State Transition",
                "verbose_name_plural": "Alert State Transitions",
                "db_table": "alerts_state_transition",
                "ordering": ["-occurred_at", "-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "alert", "-occurred_at"],
                        name="idx_alert_trans_alert_ts",
                    ),
                    models.Index(
                        fields=["organization", "action", "-occurred_at"],
                        name="idx_alert_trans_action_ts",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=Q(
                            action__in=[
                                "created",
                                "acknowledged",
                                "resolved",
                                "auto_resolved",
                                "reopened",
                                "snoozed",
                                "unsnoozed",
                                "assigned",
                                "escalated",
                                "incident_created",
                                "incident_linked",
                                "group_updated",
                                "duplicate_decided",
                                "false_positive_decided",
                            ]
                        ),
                        name="chk_alert_transition_action",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="AlertGroup",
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
                ("group_key", models.CharField(db_index=True, max_length=255)),
                ("title", models.CharField(max_length=240)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("acknowledged", "Acknowledged"),
                            ("resolved", "Resolved"),
                        ],
                        db_index=True,
                        default="open",
                        max_length=24,
                    ),
                ),
                (
                    "correlation_basis",
                    models.CharField(default="structured_signals", max_length=64),
                ),
                (
                    "highest_severity",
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
                ("summary_notes", models.TextField(blank=True, default="")),
                (
                    "assigned_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assigned_alert_groups",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_alert_groups",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_alert_groups",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_groups",
                        to="services.environment",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="linked_alert_groups",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_groups",
                        to="organizations.organization",
                    ),
                ),
                (
                    "owner_team",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="owned_alert_groups",
                        to="organizations.team",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_groups",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Alert Group",
                "verbose_name_plural": "Alert Groups",
                "db_table": "alerts_group",
                "ordering": ["-updated_at", "-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "status", "-updated_at"],
                        name="idx_alert_group_org_status",
                    ),
                    models.Index(
                        fields=["organization", "incident"],
                        name="idx_alert_group_org_inc",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=["organization", "group_key"],
                        name="uniq_alert_group_org_key",
                    ),
                    models.CheckConstraint(
                        condition=Q(status__in=["open", "acknowledged", "resolved"]),
                        name="chk_alert_group_valid_status",
                    ),
                    models.CheckConstraint(
                        condition=Q(
                            highest_severity__in=[
                                "debug",
                                "info",
                                "warning",
                                "error",
                                "critical",
                            ]
                        ),
                        name="chk_alert_group_valid_severity",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="AlertGroupMembership",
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
                    "relationship_classification",
                    models.CharField(
                        choices=[
                            ("confirmed_relationship", "Confirmed Relationship"),
                            ("potential_relationship", "Potential Relationship"),
                            ("unconfirmed", "Unconfirmed"),
                            ("insufficient_data", "Insufficient Data"),
                        ],
                        db_index=True,
                        default="potential_relationship",
                        max_length=32,
                    ),
                ),
                (
                    "origin",
                    models.CharField(
                        choices=[
                            ("system_proposed", "System Proposed"),
                            ("operator_confirmed", "Operator Confirmed"),
                            ("operator_rejected", "Operator Rejected"),
                        ],
                        db_index=True,
                        default="system_proposed",
                        max_length=24,
                    ),
                ),
                ("supporting_signals", models.JSONField(blank=True, default=list)),
                ("missing_information", models.JSONField(blank=True, default=list)),
                ("explanation", models.TextField(blank=True, default="")),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("operator_note", models.TextField(blank=True, default="")),
                (
                    "alert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="group_memberships",
                        to="alerts.alert",
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_group_decisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_group_decisions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="memberships",
                        to="alerts.alertgroup",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_group_memberships",
                        to="organizations.organization",
                    ),
                ),
            ],
            options={
                "verbose_name": "Alert Group Membership",
                "verbose_name_plural": "Alert Group Memberships",
                "db_table": "alerts_group_membership",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "group", "relationship_classification"],
                        name="idx_alert_grp_mem_cls",
                    ),
                    models.Index(
                        fields=["organization", "alert"],
                        name="idx_alert_grp_mem_alert",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=["group", "alert"],
                        name="uniq_alert_group_membership",
                    ),
                    models.CheckConstraint(
                        condition=Q(
                            relationship_classification__in=[
                                "confirmed_relationship",
                                "potential_relationship",
                                "unconfirmed",
                                "insufficient_data",
                            ]
                        ),
                        name="chk_alert_grp_mem_cls",
                    ),
                    models.CheckConstraint(
                        condition=Q(
                            origin__in=[
                                "system_proposed",
                                "operator_confirmed",
                                "operator_rejected",
                            ]
                        ),
                        name="chk_alert_grp_mem_origin",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="AlertDuplicateLink",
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
                            ("exact_duplicate", "Exact Duplicate"),
                            ("repeated_alert", "Repeated Alert"),
                            ("related_distinct", "Related Distinct"),
                            ("potential_duplicate", "Potential Duplicate"),
                            ("insufficient_evidence", "Insufficient Evidence"),
                        ],
                        db_index=True,
                        default="insufficient_evidence",
                        max_length=32,
                    ),
                ),
                (
                    "origin",
                    models.CharField(
                        choices=[
                            ("system_proposed", "System Proposed"),
                            ("operator_confirmed", "Operator Confirmed"),
                            ("operator_rejected", "Operator Rejected"),
                        ],
                        db_index=True,
                        default="system_proposed",
                        max_length=24,
                    ),
                ),
                (
                    "is_false_positive_confirmed",
                    models.BooleanField(db_index=True, default=False),
                ),
                ("supporting_signals", models.JSONField(blank=True, default=list)),
                ("missing_information", models.JSONField(blank=True, default=list)),
                ("explanation", models.TextField(blank=True, default="")),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("operator_note", models.TextField(blank=True, default="")),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_duplicate_decisions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "decided_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_duplicate_decisions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_duplicate_links",
                        to="organizations.organization",
                    ),
                ),
                (
                    "source_alert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="duplicate_links_as_source",
                        to="alerts.alert",
                    ),
                ),
                (
                    "target_alert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="duplicate_links_as_target",
                        to="alerts.alert",
                    ),
                ),
            ],
            options={
                "verbose_name": "Alert Duplicate Link",
                "verbose_name_plural": "Alert Duplicate Links",
                "db_table": "alerts_duplicate_link",
                "ordering": ["-updated_at", "-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "classification"],
                        name="idx_alert_dup_org_cls",
                    ),
                    models.Index(
                        fields=["organization", "source_alert"],
                        name="idx_alert_dup_org_src",
                    ),
                    models.Index(
                        fields=["organization", "target_alert"],
                        name="idx_alert_dup_org_tgt",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=["source_alert", "target_alert"],
                        name="uniq_alert_dup_link_pair",
                    ),
                    models.CheckConstraint(
                        condition=~Q(source_alert=F("target_alert")),
                        name="chk_alert_dup_not_self",
                    ),
                    models.CheckConstraint(
                        condition=Q(
                            classification__in=[
                                "exact_duplicate",
                                "repeated_alert",
                                "related_distinct",
                                "potential_duplicate",
                                "insufficient_evidence",
                            ]
                        ),
                        name="chk_alert_dup_valid_cls",
                    ),
                    models.CheckConstraint(
                        condition=Q(
                            origin__in=[
                                "system_proposed",
                                "operator_confirmed",
                                "operator_rejected",
                            ]
                        ),
                        name="chk_alert_dup_valid_origin",
                    ),
                ],
            },
        ),
    ]
