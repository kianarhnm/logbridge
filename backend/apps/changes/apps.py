"""AppConfig for LogBridge Change Impact Analysis."""

from django.apps import AppConfig


class ChangesConfig(AppConfig):
    """Django application configuration for apps.changes."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.changes"
    verbose_name = "Change Impact Analysis"
