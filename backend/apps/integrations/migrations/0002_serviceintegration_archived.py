# Generated manually to support ServiceIntegration.Status.ARCHIVED and reconnectable unique constraint.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("integrations", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="serviceintegration",
            name="status",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("disabled", "Disabled"),
                    ("error", "Error"),
                    ("archived", "Archived"),
                ],
                db_index=True,
                default="active",
                max_length=24,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="serviceintegration",
            name="chk_svc_int_valid_status",
        ),
        migrations.AddConstraint(
            model_name="serviceintegration",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["active", "disabled", "error", "archived"])),
                name="chk_svc_int_valid_status",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="serviceintegration",
            name="uniq_service_env_integration_def",
        ),
        migrations.AddConstraint(
            model_name="serviceintegration",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "archived"), _negated=True),
                fields=("organization", "service", "environment", "definition"),
                name="uniq_service_env_integration_def",
            ),
        ),
    ]
