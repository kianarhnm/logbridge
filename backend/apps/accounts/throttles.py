"""Rate-limiting throttles for LogBridge authentication endpoints."""

from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured
from rest_framework.request import Request
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView


class BaseAuthRateThrottle(SimpleRateThrottle):
    """Per-IP (or per-user when authenticated) rate throttle using configured scope rates."""

    def get_rate(self) -> str | None:
        if not getattr(self, "scope", None):
            msg = f"You must set either `.scope` or `.rate` for '{self.__class__.__name__}' throttle"
            raise ImproperlyConfigured(msg)
        try:
            return api_settings.DEFAULT_THROTTLE_RATES[self.scope]
        except KeyError as exc:
            msg = f"No default throttle rate set for '{self.scope}' scope"
            raise ImproperlyConfigured(msg) from exc

    def get_cache_key(self, request: Request, view: APIView) -> str:
        ident = (
            f"user:{request.user.pk}"
            if request.user and request.user.is_authenticated
            else f"ip:{self.get_ident(request)}"
        )
        return self.cache_format % {
            "scope": self.scope,
            "ident": f"{view.__class__.__name__}:{ident}",
        }


class LoginRateThrottle(BaseAuthRateThrottle):
    scope = "auth_login"


class RegisterRateThrottle(BaseAuthRateThrottle):
    scope = "auth_register"


class RefreshRateThrottle(BaseAuthRateThrottle):
    scope = "auth_refresh"


class PasswordResetRateThrottle(BaseAuthRateThrottle):
    scope = "auth_password_reset"


class EmailVerificationRateThrottle(BaseAuthRateThrottle):
    scope = "auth_email_verification"
