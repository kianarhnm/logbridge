"""Django AppConfig for LogBridge Service Registry."""

from django.apps import AppConfig


class ServicesConfig(AppConfig):
    """AppConfig for Service, Environment, and ServiceDependency models."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.services"
    verbose_name = "LogBridge Services"
