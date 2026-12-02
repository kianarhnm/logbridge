"""Custom User and security token models for LogBridge accounts.

Design invariants:
- UUID primary key & created_at/updated_at inherited from UUIDTimestampedModel.
- Email is the sole unique login identifier (no username field).
- No global Organization Role or Expert Role lives on User; those belong to
  OrganizationMembership and ExpertProfile in future phases.
- Verification state (is_email_verified, email_verified_at, account_status) is
  strictly validated on save/clean and enforced by DB constraints.
- Verification and password-reset tokens store only SHA-256 hashes (never plaintext).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.accounts.managers import UserManager
from apps.core.models import UUIDTimestampedModel


class User(UUIDTimestampedModel, AbstractBaseUser, PermissionsMixin):
    """Identity entity for LogBridge users across isolated workspaces."""

    class AccountStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        PENDING_VERIFICATION = "pending_verification", "Pending Verification"
        SUSPENDED = "suspended", "Suspended"
        DEACTIVATED = "deactivated", "Deactivated"

    email = models.EmailField(unique=True, max_length=255)
    account_status = models.CharField(
        max_length=32,
        choices=AccountStatus.choices,
        default=AccountStatus.ACTIVE,
        db_index=True,
    )
    is_email_verified = models.BooleanField(default=False, db_index=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    auth_token_version = models.PositiveIntegerField(
        default=1,
        help_text="Incremented on credential changes or full session revocation.",
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(
        default=False,
        help_text="Grants access to Django technical admin (/internal-ops-admin/) only.",
    )

    objects = UserManager()

    EMAIL_FIELD = "email"
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "accounts_user"
        ordering = ["-created_at"]
        verbose_name = "User"
        verbose_name_plural = "Users"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(is_email_verified=True, email_verified_at__isnull=False)
                    | Q(is_email_verified=False, email_verified_at__isnull=True)
                ),
                name="accounts_user_email_verification_sync",
            ),
            models.CheckConstraint(
                condition=~(
                    Q(account_status="pending_verification")
                    & (Q(is_email_verified=True) | Q(email_verified_at__isnull=False))
                ),
                name="accounts_user_pending_not_verified",
            ),
        ]

    @property
    def can_authenticate(self) -> bool:
        """Return True when the account is allowed to authenticate.

        Suspended, deactivated, and inactive accounts are always rejected.
        """
        return bool(self.is_active) and self.account_status in {
            self.AccountStatus.ACTIVE,
            self.AccountStatus.PENDING_VERIFICATION,
        }

    def validate_verification_consistency(self) -> None:
        """Enforce strict consistency between account_status, is_email_verified, and email_verified_at."""
        if self.is_email_verified and self.email_verified_at is None:
            raise ValidationError(
                {"email_verified_at": "email_verified_at must be set when is_email_verified is True."}
            )
        if not self.is_email_verified and self.email_verified_at is not None:
            raise ValidationError(
                {"is_email_verified": "is_email_verified must be True when email_verified_at is set."}
            )
        if self.account_status == self.AccountStatus.PENDING_VERIFICATION and (
            self.is_email_verified or self.email_verified_at is not None
        ):
            raise ValidationError(
                {
                    "account_status": (
                        "pending_verification accounts cannot have verified email state."
                    )
                }
            )

    def mark_email_verified(self, verified_at: datetime | None = None) -> None:
        """Transition a pending_verification account atomically to active and verified."""
        if not self.is_active or self.account_status != self.AccountStatus.PENDING_VERIFICATION:
            raise ValidationError(
                {"account_status": "Only activeable pending_verification accounts can be verified."}
            )
        timestamp = verified_at or timezone.now()
        self.account_status = self.AccountStatus.ACTIVE
        self.is_email_verified = True
        self.email_verified_at = timestamp

    def clean(self) -> None:
        super().clean()
        if self.email:
            self.email = UserManager.normalize_email_address(self.email)
        self.validate_verification_consistency()

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.email:
            self.email = UserManager.normalize_email_address(self.email)
        self.validate_verification_consistency()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.email


class OneTimeSecurityToken(UUIDTimestampedModel):
    """Abstract base for expiring, single-use, SHA-256-hashed security tokens."""

    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    @property
    def is_consumable(self) -> bool:
        """Return True when token has not been used, revoked, or expired."""
        now = timezone.now()
        return self.used_at is None and self.revoked_at is None and self.expires_at > now


class EmailVerificationToken(OneTimeSecurityToken):
    """Single-use expiring token for verifying a user's email address."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="email_verification_tokens",
    )

    class Meta:
        db_table = "accounts_email_verification_token"
        ordering = ["-created_at"]
        verbose_name = "Email Verification Token"
        verbose_name_plural = "Email Verification Tokens"

    def __str__(self) -> str:
        return f"EmailVerificationToken(user={self.user_id}, expires_at={self.expires_at})"


class PasswordResetToken(OneTimeSecurityToken):
    """Single-use expiring token for confirming a password reset."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="password_reset_tokens",
    )

    class Meta:
        db_table = "accounts_password_reset_token"
        ordering = ["-created_at"]
        verbose_name = "Password Reset Token"
        verbose_name_plural = "Password Reset Tokens"

    def __str__(self) -> str:
        return f"PasswordResetToken(user={self.user_id}, expires_at={self.expires_at})"
