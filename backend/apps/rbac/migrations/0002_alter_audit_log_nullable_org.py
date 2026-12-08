# Generated manually to allow platform-wide AuthorizationAuditLog entries with organization=None.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("organizations", "0001_initial"),
        ("rbac", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="authorizationauditlog",
            name="organization",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="authorization_audit_logs",
                to="organizations.organization",
            ),
        ),
    ]
