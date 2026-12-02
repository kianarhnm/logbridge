"""DRF JWT authentication verifying live account status and token version."""

from __future__ import annotations

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.tokens import Token

from apps.accounts.models import User
from apps.accounts.tokens import is_account_eligible_for_auth


class LogBridgeJWTAuthentication(JWTAuthentication):
    """Bearer JWT authentication enforcing current DB account_status and auth_token_version."""

    def get_user(self, validated_token: Token) -> User:
        user = super().get_user(validated_token)
        if not is_account_eligible_for_auth(user):
            raise AuthenticationFailed(
                "Authentication credentials are invalid or account is disabled.",
                code="account_ineligible",
            )
        token_version = validated_token.get("tv")
        if token_version is None or token_version != user.auth_token_version:
            raise AuthenticationFailed(
                "Authentication session has been revoked.",
                code="session_revoked",
            )
        return user


class LogBridgeJWTScheme(OpenApiAuthenticationExtension):
    """Expose LogBridgeJWTAuthentication as Bearer JWT in OpenAPI schema."""

    target_class = "apps.accounts.authentication.LogBridgeJWTAuthentication"
    name = "bearerAuth"

    def get_security_definition(self, auto_schema: object) -> dict[str, str]:
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
