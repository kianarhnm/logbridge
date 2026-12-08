"""AppConfig for LogBridge Service Level Objectives & Error Budget Management."""

from django.apps import AppConfig


class SlosConfig(AppConfig):
    """Django application configuration for apps.slos."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.slos"
    verbose_name = "Service Level Objectives & Error Budgets"
