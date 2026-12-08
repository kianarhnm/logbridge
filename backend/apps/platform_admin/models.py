"""Platform governance models including consented support access sessions."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import UUIDTimestampedModel


class SupportAccessSession(UUIDTimestampedModel):
    """Explicit, organization-consented, time-bounded platform support access session."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"
        EXPIRED = "expired", "Expired"
        DENIED = "denied", "Denied"

    organization = models.ForeignKey(
        "organizations.Organization",
        on_delete=models.PROTECT,
        related_name="support_access_sessions",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_support_sessions",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_support_sessions",
    )
    approved_by_membership = models.ForeignKey(
        "organizations.OrganizationMembership",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_support_sessions",
    )
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="revoked_support_sessions",
    )
    reason = models.TextField()
    scope_summary = models.CharField(
        max_length=240,
        default="read_only_operational_metadata",
    )
    requested_duration_hours = models.PositiveIntegerField(default=4)
    denial_reason = models.CharField(max_length=300, blank=True, default="")
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.REQUESTED,
        db_index=True,
    )

    class Meta:
        db_table = "platform_admin_support_session"
        ordering = ["-created_at"]
        verbose_name = "Support Access Session"
        verbose_name_plural = "Support Access Sessions"
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"],
                name="idx_support_sess_org_st",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "requested",
                        "approved",
                        "active",
                        "revoked",
                        "expired",
                        "denied",
                    ]
                ),
                name="chk_support_session_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__isnull=True)
                | Q(starts_at__isnull=True)
                | Q(expires_at__gt=F("starts_at")),
                name="chk_support_session_exp_after_start",
            ),
            models.CheckConstraint(
                condition=Q(requested_duration_hours__gte=1)
                & Q(requested_duration_hours__lte=72),
                name="chk_support_session_duration_bounds",
            ),
        ]

    @property
    def is_currently_effective(self) -> bool:
        now = timezone.now()
        return bool(
            self.status == self.Status.ACTIVE
            and self.revoked_at is None
            and (self.expires_at is None or self.expires_at > now)
        )

    def clean(self) -> None:
        super().clean()
        self.reason = (self.reason or "").strip()
        if not self.reason:
            raise ValidationError({"reason": "Support session reason cannot be blank."})
        self.scope_summary = (
            self.scope_summary or "read_only_operational_metadata"
        ).strip()
        self.denial_reason = (self.denial_reason or "").strip()

        if self.requested_duration_hours < 1 or self.requested_duration_hours > 72:
            raise ValidationError(
                {
                    "requested_duration_hours": (
                        "Support access duration must be between 1 and 72 hours."
                    )
                }
            )
        if self.status not in self.Status.values:
            raise ValidationError({"status": f"Unsupported session status '{self.status}'."})
        if (
            self.starts_at is not None
            and self.expires_at is not None
            and self.expires_at <= self.starts_at
        ):
            raise ValidationError(
                {"expires_at": "Session expiration must be strictly after start time."}
            )
        if self.approved_by_membership is not None:
            if (
                self.organization_id is not None
                and self.approved_by_membership.organization_id != self.organization_id
            ):
                raise ValidationError(
                    {
                        "approved_by_membership": (
                            "Approver membership must belong to the target organization."
                        )
                    }
                )
            if (
                self.approved_by_id is not None
                and self.approved_by_membership.user_id != self.approved_by_id
            ):
                raise ValidationError(
                    {
                        "approved_by_membership": (
                            "Approver membership must belong to the approving user."
                        )
                    }
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError(
            "SupportAccessSession records are immutable audit records and cannot be hard-deleted."
        )

    def __str__(self) -> str:
        return f"SupportSession({self.organization_id} [{self.status}])"
