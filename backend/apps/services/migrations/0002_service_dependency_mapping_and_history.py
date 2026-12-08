# Generated manually matching Django 5.1.15 schema for apps.services

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("organizations", "0001_initial"),
        ("services", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="servicedependency",
            name="uniq_service_dependency_pair",
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="archived_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="archived_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="archived_service_dependencies",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="evidence_summary",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="last_observed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="observed_confidence",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="protocol",
            field=models.CharField(
                choices=[
                    ("unspecified", "Unspecified"),
                    ("http", "HTTP"),
                    ("https", "HTTPS"),
                    ("grpc", "gRPC"),
                    ("sql", "SQL / Database"),
                    ("redis", "Redis / Cache"),
                    ("kafka", "Kafka"),
                    ("amqp", "AMQP / Queue"),
                    ("dns", "DNS"),
                    ("webhook", "Webhook"),
                    ("other", "Other"),
                ],
                db_index=True,
                default="unspecified",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="source_mode",
            field=models.CharField(
                choices=[("manual", "Manual"), ("observed", "Observed Telemetry")],
                db_index=True,
                default="manual",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("inactive", "Inactive"), ("archived", "Archived")],
                db_index=True,
                default="active",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="servicedependency",
            name="updated_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="updated_service_dependencies",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="ServiceDependencyHistory",
            fields=[
                (
                    "id",
                    models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("dependency_uuid", models.UUIDField(db_index=True)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("created", "Created"),
                            ("updated", "Updated"),
                            ("activated", "Activated"),
                            ("deactivated", "Deactivated"),
                            ("archived", "Archived"),
                            ("observed_refreshed", "Observed Refreshed"),
                            ("deleted", "Deleted"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                ("summary", models.TextField(blank=True, default="")),
                ("previous_state", models.JSONField(blank=True, default=dict)),
                ("new_state", models.JSONField(blank=True, default=dict)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="service_dependency_history_events",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "dependency",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="history_entries",
                        to="services.servicedependency",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="service_dependency_history",
                        to="organizations.organization",
                    ),
                ),
                (
                    "source_service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="outgoing_dependency_history",
                        to="services.service",
                    ),
                ),
                (
                    "target_service",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incoming_dependency_history",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Service Dependency History",
                "verbose_name_plural": "Service Dependency History",
                "db_table": "services_dependency_history",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="servicedependency",
            index=models.Index(fields=["source_service", "status"], name="idx_svc_dep_src_status"),
        ),
        migrations.AddIndex(
            model_name="servicedependency",
            index=models.Index(fields=["target_service", "status"], name="idx_svc_dep_tgt_status"),
        ),
        migrations.AddConstraint(
            model_name="servicedependency",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status__in", ["active", "inactive"])),
                fields=("source_service", "target_service"),
                name="uniq_active_service_dep_pair",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedependency",
            constraint=models.CheckConstraint(
                condition=models.Q(("dependency_type__in", ["hard", "soft", "async"])),
                name="chk_service_dep_valid_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedependency",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "protocol__in",
                        [
                            "unspecified",
                            "http",
                            "https",
                            "grpc",
                            "sql",
                            "redis",
                            "kafka",
                            "amqp",
                            "dns",
                            "webhook",
                            "other",
                        ],
                    )
                ),
                name="chk_service_dep_valid_protocol",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedependency",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "inactive", "archived"])),
                name="chk_service_dep_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="servicedependency",
            constraint=models.CheckConstraint(
                condition=models.Q(("source_mode__in", ["manual", "observed"])),
                name="chk_service_dep_valid_source",
            ),
        ),
        migrations.AddIndex(
            model_name="servicedependencyhistory",
            index=models.Index(fields=["dependency_uuid", "-created_at"], name="idx_svc_dep_hist_dep_ts"),
        ),
        migrations.AddIndex(
            model_name="servicedependencyhistory",
            index=models.Index(fields=["organization", "-created_at"], name="idx_svc_dep_hist_org_ts"),
        ),
        migrations.AddConstraint(
            model_name="servicedependencyhistory",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "action__in",
                        [
                            "created",
                            "updated",
                            "activated",
                            "deactivated",
                            "archived",
                            "observed_refreshed",
                            "deleted",
                        ],
                    )
                ),
                name="chk_svc_dep_hist_valid_action",
            ),
        ),
    ]
