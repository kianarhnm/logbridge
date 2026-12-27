"""AppConfig for LogBridge Operational Policy Engine (L8)."""

from django.apps import AppConfig


class PoliciesConfig(AppConfig):
    """Django application configuration for apps.policies."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.policies"
    verbose_name = "Operational Policy Engine"
