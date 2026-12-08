# Generated manually for Phase 3.1 Expert Marketplace Proposals

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("collaboration", "0002_alter_expertprofile_user"),
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="collaborationrequest",
            name="budget_summary",
            field=models.CharField(blank=True, default="", max_length=120),
        ),
        migrations.AddField(
            model_name="collaborationrequest",
            name="is_open_marketplace",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="collaborationrequest",
            name="published_to_marketplace_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="CollaborationProposal",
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
                ("proposed_rate", models.CharField(blank=True, default="", max_length=80)),
                ("estimated_hours", models.CharField(blank=True, default="", max_length=60)),
                ("cover_note", models.TextField()),
                ("proposed_approach", models.TextField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("submitted", "Submitted"),
                            ("accepted", "Accepted"),
                            ("declined", "Declined"),
                            ("withdrawn", "Withdrawn"),
                        ],
                        db_index=True,
                        default="submitted",
                        max_length=24,
                    ),
                ),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_comment", models.CharField(blank=True, default="", max_length=500)),
                (
                    "collaboration_request",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="proposals",
                        to="collaboration.collaborationrequest",
                    ),
                ),
                (
                    "expert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="proposals",
                        to="collaboration.expertprofile",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="collaboration_proposals",
                        to="organizations.organization",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reviewed_collaboration_proposals",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reviewed_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reviewed_collaboration_proposals",
                        to="organizations.organizationmembership",
                    ),
                ),
            ],
            options={
                "verbose_name": "Collaboration Proposal",
                "verbose_name_plural": "Collaboration Proposals",
                "db_table": "collaboration_proposal",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["collaboration_request", "status", "-created_at"],
                        name="idx_collab_prop_req_st_ts",
                    ),
                    models.Index(
                        fields=["expert", "status", "-created_at"],
                        name="idx_collab_prop_exp_st_ts",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("status__in", ["submitted", "accepted", "declined", "withdrawn"])
                        ),
                        name="chk_collab_prop_valid_status",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("status", "submitted")),
                        fields=("collaboration_request", "expert"),
                        name="uniq_active_collab_proposal_req_exp",
                    ),
                ],
            },
        ),
    ]
