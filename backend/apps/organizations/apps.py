"""App configuration for apps.organizations."""

from django.apps import AppConfig


class OrganizationsConfig(AppConfig):
    """Django AppConfig for LogBridge organizations and tenant boundaries."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.organizations"
    verbose_name = "LogBridge Organizations"
