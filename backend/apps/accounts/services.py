"""Domain services for LogBridge authentication, verification, and password lifecycle."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from apps.accounts.managers import UserManager
from apps.accounts.models import EmailVerificationToken, PasswordResetToken, User
from apps.accounts.tokens import (
    generate_raw_security_token,
    hash_security_token,
    is_account_eligible_for_auth,
    issue_token_pair_for_user,
    revoke_all_user_refresh_tokens,
)

logger = logging.getLogger(__name__)


def _send_security_email(*, recipient_email: str, subject: str, body: str) -> None:
    """Dispatch transactional security email via configured Django EMAIL_BACKEND."""
    send_mail(
        subject=subject,
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient_email],
        fail_silently=False,
    )


def register_user(*, email: str, password: str) -> User:
    """Create a pending_verification user account and dispatch email verification."""
    normalized_email = UserManager.normalize_email_address(email)
    if User.objects.filter(email=normalized_email).exists():
        raise ValidationError({"email": ["An account with this email already exists."]})

    candidate = User(email=normalized_email)
    try:
        validate_password(password, user=candidate)
    except DjangoValidationError as exc:
        raise ValidationError({"password": list(exc.messages)}) from exc

    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=normalized_email,
                password=password,
                account_status=User.AccountStatus.PENDING_VERIFICATION,
                is_email_verified=False,
                email_verified_at=None,
            )
            issue_and_send_email_verification(user=user)
    except IntegrityError as exc:
        raise ValidationError({"email": ["An account with this email already exists."]}) from exc

    logger.info("Registered new LogBridge account user_id=%s", user.id)
    return user


def authenticate_with_credentials(
    *,
    request: HttpRequest,
    email: str,
    password: str,
) -> tuple[User, str, str, int]:
    """Authenticate credentials and issue short-lived access + tracked refresh tokens."""
    normalized_email = UserManager.normalize_email_address(email)
    user = authenticate(request=request, username=normalized_email, password=password)
    if user is None or not is_account_eligible_for_auth(user):
        logger.info("Authentication rejected for login attempt.")
        raise AuthenticationFailed(
            "Invalid email or password.",
            code="invalid_credentials",
        )

    access_token, refresh_token, expires_in = issue_token_pair_for_user(user)
    logger.info("Issued session tokens for user_id=%s", user.id)
    return user, access_token, refresh_token, expires_in


def issue_and_send_email_verification(*, user: User) -> None:
    """Issue a single-use expiring verification token for a pending_verification account."""
    if not user.is_active or user.account_status != User.AccountStatus.PENDING_VERIFICATION:
        return

    now = timezone.now()
    ttl = settings.EMAIL_VERIFICATION_TOKEN_TTL_SECONDS
    raw_token = generate_raw_security_token()
    token_hash = hash_security_token(raw_token)

    with transaction.atomic():
        EmailVerificationToken.objects.filter(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).update(revoked_at=now, updated_at=now)
        EmailVerificationToken.objects.create(
            user=user,
            token_hash=token_hash,
            expires_at=now + timedelta(seconds=ttl),
        )

    verification_url = f"{settings.FRONTEND_APP_URL}/verify-email?token={raw_token}"
    _send_security_email(
        recipient_email=user.email,
        subject="Verify your LogBridge email address",
        body=(
            "Welcome to LogBridge.\n\n"
            "Verify your email address using the link below:\n"
            f"{verification_url}\n\n"
            "If you did not create this account, you may ignore this email."
        ),
    )
    logger.info("Dispatched email verification notice for user_id=%s", user.id)


def request_email_verification(*, authenticated_user: User | None, email: str | None) -> None:
    """Handle resend email verification without disclosing account existence."""
    target_user: User | None = None
    if authenticated_user is not None and authenticated_user.is_authenticated:
        target_user = authenticated_user
    elif email:
        normalized_email = UserManager.normalize_email_address(email)
        target_user = User.objects.filter(email=normalized_email).first()

    if target_user is None:
        return

    issue_and_send_email_verification(user=target_user)


def confirm_email_verification(*, raw_token: str) -> User:
    """Atomically verify an expiring single-use token (pending_verification -> active)."""
    token_hash = hash_security_token(raw_token.strip())
    now = timezone.now()

    with transaction.atomic():
        token_obj = (
            EmailVerificationToken.objects.select_for_update()
            .select_related("user")
            .filter(token_hash=token_hash)
            .first()
        )
        if token_obj is None or not token_obj.is_consumable:
            raise ValidationError(
                {"token": ["Verification token is invalid or has expired."]},
                code="invalid_or_expired_token",
            )

        user = User.objects.select_for_update().get(pk=token_obj.user_id)
        if (
            not user.is_active
            or user.account_status != User.AccountStatus.PENDING_VERIFICATION
        ):
            raise ValidationError(
                {"token": ["Verification token is invalid or has expired."]},
                code="invalid_or_expired_token",
            )

        user.mark_email_verified(verified_at=now)
        user.save(
            update_fields=[
                "account_status",
                "is_email_verified",
                "email_verified_at",
                "updated_at",
            ]
        )

        token_obj.used_at = now
        token_obj.save(update_fields=["used_at", "updated_at"])
        EmailVerificationToken.objects.filter(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).exclude(pk=token_obj.pk).update(revoked_at=now, updated_at=now)

    logger.info("Completed email verification for user_id=%s", user.id)
    return user


def request_password_reset(*, email: str) -> None:
    """Issue a single-use password-reset token if an eligible account exists (no enumeration)."""
    normalized_email = UserManager.normalize_email_address(email)
    user = User.objects.filter(email=normalized_email).first()
    if user is None or not is_account_eligible_for_auth(user):
        return

    now = timezone.now()
    ttl = settings.PASSWORD_RESET_TOKEN_TTL_SECONDS
    raw_token = generate_raw_security_token()
    token_hash = hash_security_token(raw_token)

    with transaction.atomic():
        PasswordResetToken.objects.filter(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).update(revoked_at=now, updated_at=now)
        PasswordResetToken.objects.create(
            user=user,
            token_hash=token_hash,
            expires_at=now + timedelta(seconds=ttl),
        )

    reset_url = f"{settings.FRONTEND_APP_URL}/reset-password?token={raw_token}"
    _send_security_email(
        recipient_email=user.email,
        subject="Reset your LogBridge password",
        body=(
            "A password reset was requested for your LogBridge account.\n\n"
            "Set a new password using the link below:\n"
            f"{reset_url}\n\n"
            "If you did not request a password reset, you can safely ignore this message."
        ),
    )
    logger.info("Dispatched password reset notice for user_id=%s", user.id)


def confirm_password_reset(*, raw_token: str, new_password: str) -> User:
    """Validate reset token, update password, mark token used, and revoke all sessions."""
    token_hash = hash_security_token(raw_token.strip())
    now = timezone.now()

    with transaction.atomic():
        token_obj = (
            PasswordResetToken.objects.select_for_update()
            .select_related("user")
            .filter(token_hash=token_hash)
            .first()
        )
        if (
            token_obj is None
            or not token_obj.is_consumable
            or not is_account_eligible_for_auth(token_obj.user)
        ):
            raise ValidationError(
                {"token": ["Password reset token is invalid or has expired."]},
                code="invalid_or_expired_token",
            )

        user = token_obj.user
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            raise ValidationError({"new_password": list(exc.messages)}) from exc

        user.set_password(new_password)
        user.save(update_fields=["password", "updated_at"])

        token_obj.used_at = now
        token_obj.save(update_fields=["used_at", "updated_at"])
        PasswordResetToken.objects.filter(
            user=user,
            used_at__isnull=True,
            revoked_at__isnull=True,
        ).exclude(pk=token_obj.pk).update(revoked_at=now, updated_at=now)

        revoke_all_user_refresh_tokens(user)

    logger.info("Completed password reset and revoked sessions for user_id=%s", user.id)
    return user


def change_user_password(
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    """Change authenticated user's password and revoke all existing refresh sessions."""
    if not is_account_eligible_for_auth(user):
        raise AuthenticationFailed("Account is not eligible for authentication.")

    if not user.check_password(current_password):
        raise ValidationError({"current_password": ["Current password is incorrect."]})

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        raise ValidationError({"new_password": list(exc.messages)}) from exc

    with transaction.atomic():
        user.set_password(new_password)
        user.save(update_fields=["password", "updated_at"])
        revoke_all_user_refresh_tokens(user)

    logger.info("Changed password and revoked sessions for user_id=%s", user.id)
