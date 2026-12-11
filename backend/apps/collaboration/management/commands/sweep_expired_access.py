"""Idempotent operational maintenance command to expire overdue external & support access."""

from __future__ import annotations

from argparse import ArgumentParser

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.collaboration.services import expire_stale_collaborations_and_grants
from apps.platform_admin.services import expire_stale_support_sessions


class Command(BaseCommand):
    """Expire overdue collaboration grants, pending expert invitations, and support access sessions."""

    help = (
        "Idempotently mark overdue CollaborationAccessGrants, expired CollaborationRequest "
        "invitations, and expired SupportAccessSessions as EXPIRED."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report overdue record counts without writing changes.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=500,
            help="Maximum batch size per collaboration table sweep (default: 500).",
        )

    def handle(self, *args: object, **options: object) -> None:
        dry_run = bool(options.get("dry_run", False))
        batch_limit = int(options.get("limit") or 500)
        now = timezone.now()

        collab_stats = expire_stale_collaborations_and_grants(
            now=now,
            batch_limit=batch_limit,
            dry_run=dry_run,
        )
        expired_support = expire_stale_support_sessions(
            now=now,
            dry_run=dry_run,
        )
        prefix = "[DRY-RUN] " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}Access expiration sweep completed: "
                f"grants={collab_stats['expired_grants']}, "
                f"invitations={collab_stats['expired_invitations']}, "
                f"support_sessions={expired_support}"
            )
        )
