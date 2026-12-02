"""Custom Django authentication backend enforcing LogBridge account status."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.http import HttpRequest

from apps.accounts.managers import UserManager


class LogBridgeModelBackend(ModelBackend):
    """Authenticate by normalized email and reject suspended/deactivated users."""

    def user_can_authenticate(self, user: Any) -> bool:
        """Enforce both is_active and account_status policy."""
        return bool(getattr(user, "can_authenticate", False))

    def authenticate(
        self,
        request: HttpRequest | None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> Any | None:
        user_model = get_user_model()
        raw_email = username if username is not None else kwargs.get(user_model.USERNAME_FIELD)
        normalized_email = UserManager.normalize_email_address(raw_email or "")
        if not normalized_email or password is None:
            return None

        try:
            user = user_model.objects.get(email=normalized_email)
        except user_model.DoesNotExist:
            # Mitigate user enumeration timing side-channel.
            user_model().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
