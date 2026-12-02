"""App configuration for apps.accounts."""

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Django AppConfig for LogBridge accounts and custom User model."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    verbose_name = "LogBridge Accounts"
