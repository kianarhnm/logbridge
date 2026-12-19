# Generated for L0 Live Logs & Real-Time Telemetry Foundation

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("telemetry", "0002_tracespan"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="logevent",
            index=models.Index(
                fields=["organization", "-occurred_at", "-id"],
                name="idx_log_event_org_occ_id",
            ),
        ),
        migrations.AddIndex(
            model_name="logevent",
            index=models.Index(
                fields=["organization", "created_at", "id"],
                name="idx_log_event_org_crt_id",
            ),
        ),
        migrations.AddIndex(
            model_name="logevent",
            index=models.Index(
                fields=["organization", "environment", "created_at", "id"],
                name="idx_log_event_scope_crt_id",
            ),
        ),
    ]
