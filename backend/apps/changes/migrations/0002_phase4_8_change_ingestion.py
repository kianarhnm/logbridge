# Generated for Django 5.1.15 — Phase 4.8 CI/CD Change Event Ingestion

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import apps.changes.models


class Migration(migrations.Migration):

    dependencies = [
        ("changes", "0001_initial"),
        ("organizations", "0001_initial"),
        ("services", "0002_service_dependency_mapping_and_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ChangeIngestionCredential",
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
                ("name", models.CharField(max_length=120)),
                ("provider", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                (
                    "key_id",
                    models.CharField(
                        default=apps.changes.models.generate_change_credential_key_id,
                        max_length=64,
                        unique=True,
                    ),
                ),
                ("secret_salt", models.CharField(max_length=64)),
                ("secret_hash", models.CharField(max_length=128)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("active", "Active"),
                            ("revoked", "Revoked"),
                            ("rotated", "Rotated"),
                        ],
                        db_index=True,
                        default="active",
                        max_length=16,
                    ),
                ),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("last_used_at", models.DateTimeField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_change_ingestion_credentials",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_change_ingestion_credentials",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "environment",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_ingestion_credentials",
                        to="services.environment",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_ingestion_credentials",
                        to="organizations.organization",
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revoked_change_ingestion_credentials",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "revoked_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revoked_change_ingestion_credentials",
                        to="organizations.organizationmembership",
                    ),
                ),
                (
                    "rotated_from",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rotated_to_credentials",
                        to="changes.changeingestioncredential",
                    ),
                ),
                (
                    "service",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="change_ingestion_credentials",
                        to="services.service",
                    ),
                ),
            ],
            options={
                "verbose_name": "Change Ingestion Credential",
                "verbose_name_plural": "Change Ingestion Credentials",
                "db_table": "changes_ingestion_credential",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddField(
            model_name="changeevent",
            name="commit_sha",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="deployment_url",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="event_timestamp",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="external_event_id",
            field=models.CharField(blank=True, default="", max_length=160),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="ingested_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="ingestion_credential",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="ingested_change_events",
                to="changes.changeingestioncredential",
            ),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="ingestion_source",
            field=models.CharField(
                choices=[("manual", "Manual"), ("webhook", "CI/CD Webhook")],
                db_index=True,
                default="manual",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="changeevent",
            name="provider",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64),
        ),
        migrations.AddIndex(
            model_name="changeingestioncredential",
            index=models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_chg_cred_org_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeingestioncredential",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["active", "revoked", "rotated"]),
                name="chk_chg_cred_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeingestioncredential",
            constraint=models.CheckConstraint(
                condition=models.Q(environment__isnull=True) | models.Q(service__isnull=False),
                name="chk_chg_cred_env_req_svc",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeingestioncredential",
            constraint=models.UniqueConstraint(
                condition=models.Q(status="active"),
                fields=("organization", "name"),
                name="uniq_active_chg_cred_org_name",
            ),
        ),
        migrations.AddIndex(
            model_name="changeevent",
            index=models.Index(
                fields=["organization", "ingestion_source", "-started_at"],
                name="idx_chg_event_org_ing_src",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(ingestion_source__in=["manual", "webhook"]),
                name="chk_chg_event_valid_ing_src",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.CheckConstraint(
                condition=models.Q(ingestion_source="manual")
                | (~models.Q(provider="") & ~models.Q(external_event_id="")),
                name="chk_chg_event_webhook_ids",
            ),
        ),
        migrations.AddConstraint(
            model_name="changeevent",
            constraint=models.UniqueConstraint(
                condition=models.Q(ingestion_source="webhook") & ~models.Q(external_event_id=""),
                fields=("organization", "provider", "external_event_id"),
                name="uniq_chg_event_webhook_ext_id",
            ),
        ),
    ]
