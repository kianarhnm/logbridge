"""JWT issuance, rotation, blacklisting, cookie helpers, and one-time token hashing."""

from __future__ import annotations

import hashlib
import logging
import secrets
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import AuthenticationFailed, TokenError
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)
from rest_framework_simplejwt.tokens import RefreshToken

if TYPE_CHECKING:
    from apps.accounts.models import User

logger = logging.getLogger(__name__)


def is_account_eligible_for_auth(user: Any) -> bool:
    """Return True if user exists and is allowed to authenticate."""
    return user is not None and bool(getattr(user, "can_authenticate", False))


def logbridge_user_authentication_rule(user: Any) -> bool:
    """SimpleJWT USER_AUTHENTICATION_RULE callback checking account_status."""
    return is_account_eligible_for_auth(user)


class LogBridgeRefreshToken(RefreshToken):
    """RefreshToken embedding auth_token_version ('tv') in refresh & access claims."""

    @classmethod
    def for_user(cls, user: User) -> LogBridgeRefreshToken:
        token = super().for_user(user)
        token["tv"] = user.auth_token_version
        return token


def get_access_token_lifetime_seconds() -> int:
    """Return configured access token lifetime in integer seconds."""
    return int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds())


def issue_token_pair_for_user(user: User) -> tuple[str, str, int]:
    """Issue a new short-lived access token and tracked refresh token for user."""
    refresh = LogBridgeRefreshToken.for_user(user)
    if settings.SIMPLE_JWT.get("UPDATE_LAST_LOGIN"):
        update_last_login(None, user)
    return (
        str(refresh.access_token),
        str(refresh),
        get_access_token_lifetime_seconds(),
    )


def rotate_refresh_token(raw_refresh_token: str) -> tuple[User, str, str, int]:
    """Validate and rotate an HttpOnly refresh token, checking live DB account status."""
    user_model = get_user_model()
    try:
        incoming_token = LogBridgeRefreshToken(raw_refresh_token)
    except TokenError as exc:
        raise AuthenticationFailed(
            "Invalid or expired refresh session.",
            code="invalid_refresh_token",
        ) from exc

    user_id = incoming_token.get(settings.SIMPLE_JWT["USER_ID_CLAIM"])
    token_version = incoming_token.get("tv")

    with transaction.atomic():
        user = user_model.objects.select_for_update().filter(pk=user_id).first()
        if not is_account_eligible_for_auth(user) or user is None:
            try:
                incoming_token.blacklist()
            except TokenError:
                pass
            raise AuthenticationFailed(
                "Account is not eligible for authentication.",
                code="account_ineligible",
            )

        if token_version != user.auth_token_version:
            try:
                incoming_token.blacklist()
            except TokenError:
                pass
            raise AuthenticationFailed(
                "Session has been revoked.",
                code="session_revoked",
            )

        if settings.SIMPLE_JWT.get("BLACKLIST_AFTER_ROTATION", True):
            try:
                incoming_token.blacklist()
            except TokenError as exc:
                raise AuthenticationFailed(
                    "Invalid or expired refresh session.",
                    code="invalid_refresh_token",
                ) from exc

        access_str, new_refresh_str, expires_in = issue_token_pair_for_user(user)

    return user, access_str, new_refresh_str, expires_in


def blacklist_refresh_token(raw_refresh_token: str | None) -> None:
    """Blacklist a single refresh token if present and valid."""
    if not raw_refresh_token:
        return
    try:
        token = LogBridgeRefreshToken(raw_refresh_token)
        token.blacklist()
    except TokenError:
        logger.debug("Logout received an invalid, expired, or already-blacklisted refresh token.")


def revoke_all_user_refresh_tokens(user: User) -> int:
    """Revoke all outstanding refresh tokens and bump auth_token_version atomically."""
    user_model = get_user_model()
    with transaction.atomic():
        user_model.objects.filter(pk=user.pk).update(
            auth_token_version=F("auth_token_version") + 1,
            updated_at=timezone.now(),
        )
        user.refresh_from_db(fields=["auth_token_version", "updated_at"])

        outstanding = list(OutstandingToken.objects.filter(user=user))
        if not outstanding:
            return 0
        BlacklistedToken.objects.bulk_create(
            [BlacklistedToken(token=token) for token in outstanding],
            ignore_conflicts=True,
        )
        return len(outstanding)


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    """Attach the HttpOnly refresh cookie using strict environment settings."""
    max_age = int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds())
    response.set_cookie(
        key=settings.AUTH_REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=max_age,
        path=settings.AUTH_REFRESH_COOKIE_PATH,
        domain=settings.AUTH_REFRESH_COOKIE_DOMAIN,
        secure=settings.AUTH_REFRESH_COOKIE_SECURE,
        httponly=True,
        samesite=settings.AUTH_REFRESH_COOKIE_SAMESITE,
    )


def clear_refresh_cookie(response: Response) -> None:
    """Clear the HttpOnly refresh cookie cleanly across matching cookie attributes."""
    response.delete_cookie(
        key=settings.AUTH_REFRESH_COOKIE_NAME,
        path=settings.AUTH_REFRESH_COOKIE_PATH,
        domain=settings.AUTH_REFRESH_COOKIE_DOMAIN,
        samesite=settings.AUTH_REFRESH_COOKIE_SAMESITE,
    )


def generate_raw_security_token() -> str:
    """Generate a high-entropy URL-safe single-use security token."""
    return secrets.token_urlsafe(32)


def hash_security_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw security token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
