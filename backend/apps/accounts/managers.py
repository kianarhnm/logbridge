"""Custom UserManager using normalized email as the unique identifier."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.contrib.auth.base_user import BaseUserManager
from django.utils import timezone

if TYPE_CHECKING:
    from apps.accounts.models import User


class UserManager(BaseUserManager["User"]):
    """Manager for LogBridge email-authenticated User model."""

    use_in_migrations = True

    @classmethod
    def normalize_email_address(cls, email: str) -> str:
        """Trim whitespace and fully lowercase normalized email address."""
        if not email or not isinstance(email, str):
            return ""
        normalized = cls.normalize_email(email).strip().lower()
        return normalized

    def _create_user(
        self,
        email: str,
        password: str | None,
        **extra_fields: Any,
    ) -> User:
        normalized_email = self.normalize_email_address(email)
        if not normalized_email:
            raise ValueError("Users must have a valid email address.")

        user = self.model(email=normalized_email, **extra_fields)
        if password is not None:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(
        self,
        email: str,
        password: str | None = None,
        **extra_fields: Any,
    ) -> User:
        """Create and save a regular LogBridge user with hashed password."""
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("is_active", True)
        return self._create_user(email=email, password=password, **extra_fields)

    def create_superuser(
        self,
        email: str,
        password: str | None = None,
        **extra_fields: Any,
    ) -> User:
        """Create and save a technical superuser for Django admin operations."""
        if not password:
            raise ValueError("Superusers must have a non-empty password.")

        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_email_verified", True)
        if extra_fields.get("is_email_verified") and not extra_fields.get("email_verified_at"):
            extra_fields["email_verified_at"] = timezone.now()

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email=email, password=password, **extra_fields)
