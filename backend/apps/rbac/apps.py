"""App configuration for apps.rbac."""

from django.apps import AppConfig


class RbacConfig(AppConfig):
    """Django AppConfig for LogBridge RBAC and authorization engine."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.rbac"
    verbose_name = "LogBridge RBAC"
