"""Reusable account eligibility and email verification DRF permission classes."""

from __future__ import annotations

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class IsEligibleAccount(BasePermission):
    """Allow authenticated users whose account_status permits authentication."""

    message = "Your account is currently suspended or deactivated."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and getattr(user, "can_authenticate", False)
        )


class IsVerifiedAccount(BasePermission):
    """Allow only active, email-verified accounts on operational endpoints.

    Unverified ('pending_verification') users remain blocked from privileged
    workspace actions until email verification is completed.
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if not (user and user.is_authenticated and getattr(user, "can_authenticate", False)):
            return False
        if not (
            getattr(user, "is_email_verified", False)
            and getattr(user, "email_verified_at", None) is not None
            and getattr(user, "account_status", None) == "active"
        ):
            raise PermissionDenied(
                detail="Email verification is required before performing this action.",
                code="email_verification_required",
            )
        return True
