"""Django technical admin registration for accounts models."""

from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import EmailVerificationToken, PasswordResetToken, User


class LogBridgeUserAdminChangeForm(UserChangeForm):
    """Admin form enforcing verification state consistency before saving."""

    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"

    def clean(self) -> dict[str, Any]:
        cleaned_data = super().clean()
        candidate = User(
            email=cleaned_data.get("email") or self.instance.email,
            account_status=cleaned_data.get("account_status") or self.instance.account_status,
            is_email_verified=bool(cleaned_data.get("is_email_verified")),
            email_verified_at=cleaned_data.get("email_verified_at"),
        )
        candidate.validate_verification_consistency()
        return cleaned_data


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin configuration for email-based User model."""

    form = LogBridgeUserAdminChangeForm
    ordering = ("-created_at",)
    list_display = (
        "email",
        "account_status",
        "is_email_verified",
        "is_active",
        "is_staff",
        "email_verified_at",
        "created_at",
    )
    list_filter = (
        "account_status",
        "is_email_verified",
        "is_active",
        "is_staff",
        "is_superuser",
    )
    search_fields = ("email",)
    readonly_fields = (
        "id",
        "auth_token_version",
        "last_login",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (None, {"fields": ("id", "email", "password")}),
        (
            _("Status & Verification"),
            {
                "fields": (
                    "account_status",
                    "is_email_verified",
                    "email_verified_at",
                    "auth_token_version",
                )
            },
        ),
        (
            _("Technical Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        (_("Timestamps"), {"fields": ("last_login", "created_at", "updated_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "password1",
                    "password2",
                    "account_status",
                    "is_email_verified",
                    "email_verified_at",
                    "is_staff",
                ),
            },
        ),
    )


@admin.register(EmailVerificationToken)
class EmailVerificationTokenAdmin(admin.ModelAdmin):
    """Read-only technical audit view for email verification tokens."""

    list_display = ("id", "user", "expires_at", "used_at", "revoked_at", "created_at")
    list_filter = ("used_at", "revoked_at")
    search_fields = ("user__email",)
    readonly_fields = (
        "id",
        "user",
        "token_hash",
        "expires_at",
        "used_at",
        "revoked_at",
        "created_at",
        "updated_at",
    )


@admin.register(PasswordResetToken)
class PasswordResetTokenAdmin(admin.ModelAdmin):
    """Read-only technical audit view for password reset tokens."""

    list_display = ("id", "user", "expires_at", "used_at", "revoked_at", "created_at")
    list_filter = ("used_at", "revoked_at")
    search_fields = ("user__email",)
    readonly_fields = (
        "id",
        "user",
        "token_hash",
        "expires_at",
        "used_at",
        "revoked_at",
        "created_at",
        "updated_at",
    )
