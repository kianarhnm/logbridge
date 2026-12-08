# Generated manually matching Django 5.1.15 schema for AlertRule.RuleType.SLO_BURN_RATE

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("alerts", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="alertrule",
            name="chk_alert_rule_valid_type",
        ),
        migrations.AlterField(
            model_name="alertrule",
            name="rule_type",
            field=models.CharField(
                choices=[
                    ("event_match", "Event Match"),
                    ("event_threshold", "Event Threshold"),
                    ("error_rate", "Error Rate"),
                    ("metric_threshold", "Metric Threshold"),
                    ("slo_burn_rate", "SLO Burn Rate"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="alertrule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "rule_type__in",
                        [
                            "event_match",
                            "event_threshold",
                            "error_rate",
                            "metric_threshold",
                            "slo_burn_rate",
                        ],
                    )
                ),
                name="chk_alert_rule_valid_type",
            ),
        ),
    ]
