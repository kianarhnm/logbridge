# Generated manually for Phase 3 Intelligent Expert Matching & Qualifications

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("collaboration", "0003_marketplace_proposals"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="collaborationrequest",
            name="minimum_experience_years",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="collaborationrequest",
            name="require_verified_skills",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="collaborationrequest",
            name="required_technologies",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="expertprofile",
            name="service_domains",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="expertprofile",
            name="specialty_modules",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="expertprofile",
            name="years_of_experience",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddConstraint(
            model_name="collaborationrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(("minimum_experience_years__lte", 60)),
                name="chk_collab_req_min_exp_bounds",
            ),
        ),
        migrations.AddConstraint(
            model_name="expertprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("years_of_experience__lte", 60)),
                name="chk_expert_years_exp_bounds",
            ),
        ),
        migrations.CreateModel(
            name="ExpertSkillQualification",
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
                ("is_verified", models.BooleanField(db_index=True, default=False)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                (
                    "verification_note",
                    models.CharField(blank=True, default="", max_length=240),
                ),
                ("years_experience", models.PositiveSmallIntegerField(default=0)),
                (
                    "proficiency_level",
                    models.CharField(
                        choices=[
                            ("foundational", "Foundational"),
                            ("proficient", "Proficient"),
                            ("specialist", "Specialist"),
                            ("principal", "Principal"),
                        ],
                        default="proficient",
                        max_length=24,
                    ),
                ),
                (
                    "expert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="skill_qualifications",
                        to="collaboration.expertprofile",
                    ),
                ),
                (
                    "skill",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="expert_qualifications",
                        to="collaboration.skill",
                    ),
                ),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="verified_expert_skills",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Expert Skill Qualification",
                "verbose_name_plural": "Expert Skill Qualifications",
                "db_table": "collaboration_expert_skill",
                "ordering": ["-is_verified", "-years_experience", "skill__name"],
                "indexes": [
                    models.Index(
                        fields=["expert", "is_verified"],
                        name="idx_expert_skill_ver",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("expert", "skill"),
                        name="uniq_expert_skill_qualification",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "proficiency_level__in",
                                [
                                    "foundational",
                                    "proficient",
                                    "specialist",
                                    "principal",
                                ],
                            )
                        ),
                        name="chk_expert_skill_proficiency",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("years_experience__lte", 60)),
                        name="chk_expert_skill_years_bounds",
                    ),
                ],
            },
        ),
    ]
