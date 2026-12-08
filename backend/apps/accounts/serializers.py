"""Serializers for LogBridge authentication and account session endpoints."""

from __future__ import annotations

from rest_framework import serializers

from apps.accounts.managers import UserManager
from apps.accounts.models import User


class UserPublicSerializer(serializers.ModelSerializer):
    """Safe user projection excluding password hashes and internal staff/superuser flags."""

    email_verified = serializers.BooleanField(source="is_email_verified", read_only=True)
    is_platform_admin = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "account_status",
            "email_verified",
            "email_verified_at",
            "is_platform_admin",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_is_platform_admin(self, obj: User) -> bool:
        return bool(
            getattr(obj, "is_superuser", False)
            and getattr(obj, "can_authenticate", False)
            and getattr(obj, "is_email_verified", False)
        )


class RegisterSerializer(serializers.Serializer):
    """Registration payload serializer."""

    email = serializers.EmailField(max_length=255)
    password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)

    def validate_email(self, value: str) -> str:
        normalized = UserManager.normalize_email_address(value)
        if not normalized:
            raise serializers.ValidationError("Enter a valid email address.")
        return normalized


class LoginSerializer(serializers.Serializer):
    """Credential login payload serializer."""

    email = serializers.EmailField(max_length=255)
    password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)

    def validate_email(self, value: str) -> str:
        return UserManager.normalize_email_address(value)


class PasswordChangeSerializer(serializers.Serializer):
    """Authenticated password change payload serializer."""

    current_password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)


class PasswordResetRequestSerializer(serializers.Serializer):
    """Password reset initiation payload serializer."""

    email = serializers.EmailField(max_length=255)

    def validate_email(self, value: str) -> str:
        return UserManager.normalize_email_address(value)


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Password reset confirmation payload serializer."""

    token = serializers.CharField(write_only=True, trim_whitespace=True, min_length=1)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False, min_length=1)


class EmailVerificationRequestSerializer(serializers.Serializer):
    """Optional email payload when requesting verification while unauthenticated."""

    email = serializers.EmailField(max_length=255, required=False, allow_blank=False)

    def validate_email(self, value: str) -> str:
        return UserManager.normalize_email_address(value)


class EmailVerificationConfirmSerializer(serializers.Serializer):
    """Email verification token confirmation payload serializer."""

    token = serializers.CharField(write_only=True, trim_whitespace=True, min_length=1)
