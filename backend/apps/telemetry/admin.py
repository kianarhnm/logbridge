"""Django technical admin registration for Phase 5.4 telemetry models."""

from django.contrib import admin

from apps.telemetry.models import (
    IngestionCredential,
    LogEvent,
    MetricPoint,
    MetricSeries,
    RawTelemetryRecord,
)


@admin.register(IngestionCredential)
class IngestionCredentialAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "name",
        "key_id",
        "source_type",
        "monitoring_module",
        "status",
        "last_used_at",
        "created_at",
    )
    list_filter = ("source_type", "monitoring_module", "status")
    search_fields = (
        "organization__slug",
        "service__slug",
        "environment__slug",
        "name",
        "key_id",
    )
    exclude = ("secret_hash",)
    readonly_fields = ("id", "key_id", "last_used_at", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(RawTelemetryRecord)
class RawTelemetryRecordAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "service",
        "environment",
        "source_identifier",
        "processing_status",
        "payload_bytes",
        "attempt_count",
        "received_at",
    )
    list_filter = ("source_identifier", "processing_status")
    search_fields = (
        "organization__slug",
        "service__slug",
        "environment__slug",
        "payload_hash",
        "failure_reason_code",
    )
    readonly_fields = (
        "id",
        "organization",
        "credential",
        "integration",
        "integration_credential",
        "monitoring_module",
        "service",
        "environment",
        "payload_hash",
        "payload_bytes",
        "received_at",
        "processed_at",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(LogEvent)
class LogEventAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "organization",
        "service",
        "environment",
        "severity",
        "event_type",
        "source",
        "occurred_at",
        "received_at",
    )
    list_filter = ("severity", "source")
    search_fields = (
        "organization__slug",
        "service__slug",
        "environment__slug",
        "event_type",
        "source_event_id",
        "fingerprint",
    )
    readonly_fields = (
        "id",
        "organization",
        "service",
        "environment",
        "raw_record",
        "fingerprint",
        "occurred_at",
        "received_at",
        "created_at",
        "updated_at",
    )

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(MetricSeries)
class MetricSeriesAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "service",
        "environment",
        "name",
        "metric_type",
        "temporality",
        "unit",
        "last_point_at",
        "last_value",
    )
    list_filter = ("metric_type", "temporality", "monitoring_module")
    search_fields = ("organization__slug", "service__slug", "environment__slug", "name")
    readonly_fields = ("id", "series_fingerprint", "last_point_at", "last_value", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(MetricPoint)
class MetricPointAdmin(admin.ModelAdmin):
    list_display = (
        "series",
        "timestamp",
        "value",
        "value_type",
        "created_at",
    )
    list_filter = ("value_type",)
    search_fields = ("series__name", "point_fingerprint")
    readonly_fields = ("id", "point_fingerprint", "timestamp", "value", "value_type", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
