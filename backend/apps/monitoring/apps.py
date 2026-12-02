"""App configuration for LogBridge monitoring modules and service capabilities."""

from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    """Django AppConfig for apps.monitoring."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.monitoring"
    verbose_name = "Monitoring Modules & Capabilities"
