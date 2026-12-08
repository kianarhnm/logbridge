# Generated manually for platform_admin SupportAccessSession model.

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SupportAccessSession",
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
                ("reason", models.TextField()),
                (
                    "scope_summary",
                    models.CharField(
                        default="read_only_operational_metadata", max_length=240
                    ),
                ),
                ("requested_duration_hours", models.PositiveIntegerField(default=4)),
                (
                    "denial_reason",
                    models.CharField(blank=True, default="", max_length=300),
                ),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
                (
                    "expires_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("requested", "Requested"),
                            ("approved", "Approved"),
                            ("active", "Active"),
                            ("revoked", "Revoked"),
                            ("expired", "Expired"),
                            ("denied", "Denied"),
                        ],
                        db_index=True,
                        default="requested",
                        max_length=24,
                    ),
                ),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="approved_support_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "approved_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="approved_support_sessions",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="support_access_sessions",
                        to="organizations.organization",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="requested_support_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revoked_support_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Support Access Session",
                "verbose_name_plural": "Support Access Sessions",
                "db_table": "platform_admin_support_session",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "status", "-created_at"],
                        name="idx_support_sess_org_st",
                    )
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "status__in",
                                [
                                    "requested",
                                    "approved",
                                    "active",
                                    "revoked",
                                    "expired",
                                    "denied",
                                ],
                            )
                        ),
                        name="chk_support_session_valid_status",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("expires_at__isnull", True),
                            ("starts_at__isnull", True),
                            ("expires_at__gt", models.F("starts_at")),
                            _connector="OR",
                        ),
                        name="chk_support_session_exp_after_start",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("requested_duration_hours__gte", 1),
                            ("requested_duration_hours__lte", 72),
                        ),
                        name="chk_support_session_duration_bounds",
                    ),
                ],
            },
        ),
    ]
