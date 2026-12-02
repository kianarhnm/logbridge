"""App configuration for apps.core."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Django AppConfig for LogBridge core foundation app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "LogBridge Core"
