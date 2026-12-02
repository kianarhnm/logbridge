"""DRF serializers for Phase 5.4 Telemetry Ingestion credentials and webhook results."""

from __future__ import annotations

from rest_framework import serializers

from apps.rbac.catalog import CanonicalModule
from apps.telemetry.models import IngestionCredential, LogEvent, MetricPoint, MetricSeries


class IngestionCredentialSerializer(serializers.ModelSerializer):
    """Read serializer for IngestionCredential metadata (never discloses secrets or hashes)."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True)

    class Meta:
        model = IngestionCredential
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "name",
            "key_id",
            "source_type",
            "monitoring_module",
            "status",
            "created_by",
            "created_by_membership",
            "revoked_at",
            "revoked_by",
            "revoked_by_membership",
            "rotated_from",
            "last_used_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class IngestionCredentialCreateSerializer(serializers.Serializer):
    """Validated request body for creating an environment-scoped ingestion credential."""

    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField()
    name = serializers.CharField(max_length=120)
    source_type = serializers.ChoiceField(
        choices=IngestionCredential.SourceType.choices,
        default=IngestionCredential.SourceType.GENERIC_WEBHOOK,
        required=False,
    )
    monitoring_module = serializers.ChoiceField(
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        required=False,
    )


class IngestionCredentialSecretEnvelopeSerializer(serializers.Serializer):
    """One-time credential creation/rotation response envelope."""

    credential = IngestionCredentialSerializer()
    secret = serializers.CharField()
    warning = serializers.CharField()


class GenericWebhookResponseSerializer(serializers.Serializer):
    """Structured telemetry webhook ingestion result (never exposes raw payload storage)."""

    status = serializers.ChoiceField(choices=["processed", "duplicate"])
    deduplicated = serializers.BooleanField()
    raw_record_id = serializers.UUIDField()
    log_event_id = serializers.UUIDField()
    fingerprint = serializers.CharField()
    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField()
    event_type = serializers.CharField()
    severity = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    received_at = serializers.DateTimeField()


class LogEventSerializer(serializers.ModelSerializer):
    """Read serializer for sanitized normalized LogEvents (never exposes raw payloads)."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True)

    class Meta:
        model = LogEvent
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "integration",
            "monitoring_module",
            "source",
            "source_event_id",
            "event_type",
            "severity",
            "message",
            "occurred_at",
            "received_at",
            "attributes",
            "fingerprint",
            "created_at",
        ]
        read_only_fields = fields


class MetricSeriesSerializer(serializers.ModelSerializer):
    """Read serializer for normalized MetricSeries metadata."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True)

    class Meta:
        model = MetricSeries
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "integration",
            "monitoring_module",
            "source",
            "name",
            "description",
            "unit",
            "metric_type",
            "temporality",
            "is_monotonic",
            "instrumentation_scope",
            "resource_attributes",
            "attributes",
            "series_fingerprint",
            "last_point_at",
            "last_value",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class MetricPointSerializer(serializers.ModelSerializer):
    """Read serializer for numeric MetricPoint samples."""

    class Meta:
        model = MetricPoint
        fields = [
            "id",
            "series",
            "timestamp",
            "start_timestamp",
            "value",
            "value_type",
            "point_fingerprint",
            "created_at",
        ]
        read_only_fields = fields
