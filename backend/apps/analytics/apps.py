"""AppConfig for LogBridge Operational Intelligence & Incident Analytics."""

from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    """Django application configuration for apps.analytics."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.analytics"
    verbose_name = "Operational Intelligence & Analytics"
