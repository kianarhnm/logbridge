"""Idempotent management command to synchronize the RBAC permission catalog."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.rbac.services import sync_permission_catalog


class Command(BaseCommand):
    """Synchronize source-code PERMISSION_CATALOG into database Permission records."""

    help = "Idempotently synchronize LogBridge central RBAC permissions from code catalog."

    def handle(self, *args: object, **options: object) -> None:
        stats = sync_permission_catalog()
        self.stdout.write(
            self.style.SUCCESS(
                "Synchronized RBAC catalog: "
                f"created={stats['created']}, updated={stats['updated']}, "
                f"deactivated={stats['deactivated']}"
            )
        )
