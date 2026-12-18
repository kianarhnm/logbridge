"""DRF serializers for Phase 5.7 OpenTelemetry Integrations, Credentials, and Health Checks."""

from __future__ import annotations

from rest_framework import serializers

from apps.integrations.models import (
    IntegrationCheckRun,
    IntegrationCredential,
    IntegrationDefinition,
    ServiceIntegration,
)


class IntegrationDefinitionSerializer(serializers.ModelSerializer):
    """Read serializer for supported integration definitions."""

    class Meta:
        model = IntegrationDefinition
        fields = [
            "id",
            "code",
            "name",
            "monitoring_module",
            "protocol",
            "supported_signals",
            "is_active",
            "description",
        ]
        read_only_fields = fields


class ServiceIntegrationSerializer(serializers.ModelSerializer):
    """Read serializer for tenant/service/environment-scoped OpenTelemetry integrations."""

    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True)
    definition_code = serializers.CharField(source="definition.code", read_only=True)
    protocol = serializers.CharField(source="definition.protocol", read_only=True)
    supported_signals = serializers.ListField(
        source="definition.supported_signals",
        read_only=True,
    )
    otlp_logs_path = serializers.SerializerMethodField()
    otlp_metrics_path = serializers.SerializerMethodField()
    otlp_traces_path = serializers.SerializerMethodField()
    health_state = serializers.SerializerMethodField()

    class Meta:
        model = ServiceIntegration
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "definition",
            "definition_code",
            "protocol",
            "supported_signals",
            "monitoring_module",
            "name",
            "status",
            "health_state",
            "config",
            "config_version",
            "last_success_at",
            "last_failure_at",
            "last_error_code",
            "last_error_summary",
            "otlp_logs_path",
            "otlp_metrics_path",
            "otlp_traces_path",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_otlp_logs_path(self, obj: ServiceIntegration) -> str:
        return "/api/v1/otlp/v1/logs"

    def get_otlp_metrics_path(self, obj: ServiceIntegration) -> str:
        return "/api/v1/otlp/v1/metrics"

    def get_otlp_traces_path(self, obj: ServiceIntegration) -> str:
        return "/api/v1/otlp/v1/traces"

    def get_health_state(self, obj: ServiceIntegration) -> str:
        return obj.get_health_state()


class OpenTelemetryIntegrationCreateSerializer(serializers.Serializer):
    """Validated request body to register an OpenTelemetry OTLP/HTTP integration."""

    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField()
    name = serializers.CharField(
        max_length=120,
        default="OpenTelemetry OTLP/HTTP",
        required=False,
    )
    config = serializers.DictField(default=dict, required=False)
    create_credential = serializers.BooleanField(default=False, required=False)
    credential_name = serializers.CharField(
        max_length=120,
        default="default-otlp-key",
        required=False,
    )
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class OpenTelemetryIntegrationUpdateSerializer(serializers.Serializer):
    """Validated PATCH payload for an existing OpenTelemetry integration."""

    name = serializers.CharField(max_length=120, required=False)
    status = serializers.ChoiceField(
        choices=[
            (ServiceIntegration.Status.ACTIVE, "Active"),
            (ServiceIntegration.Status.DISABLED, "Disabled"),
        ],
        required=False,
    )
    config = serializers.DictField(required=False)


class OpenTelemetryIntegrationRestoreSerializer(serializers.Serializer):
    """Validated POST payload to restore an archived OpenTelemetry integration."""

    status = serializers.ChoiceField(
        choices=[
            (ServiceIntegration.Status.DISABLED, "Disabled"),
            (ServiceIntegration.Status.ACTIVE, "Active"),
        ],
        default=ServiceIntegration.Status.DISABLED,
        required=False,
    )


class IntegrationCredentialSerializer(serializers.ModelSerializer):
    """Read serializer for IntegrationCredential metadata (never discloses secrets)."""

    is_active = serializers.BooleanField(read_only=True)
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = IntegrationCredential
        fields = [
            "id",
            "organization",
            "integration",
            "service",
            "environment",
            "name",
            "key_id",
            "status",
            "is_active",
            "is_expired",
            "expires_at",
            "created_by",
            "revoked_at",
            "revoked_by",
            "rotated_from",
            "last_used_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class IntegrationCredentialCreateSerializer(serializers.Serializer):
    """Validated payload to issue a new OpenTelemetry ingestion credential."""

    name = serializers.CharField(max_length=120)
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class IntegrationCredentialRotateSerializer(serializers.Serializer):
    """Optional expiration override when rotating an OTLP credential."""

    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class IntegrationCredentialSecretEnvelopeSerializer(serializers.Serializer):
    """One-time credential creation or rotation response envelope."""

    credential = IntegrationCredentialSerializer()
    secret = serializers.CharField()
    bearer_token = serializers.CharField()
    warning = serializers.CharField()


class IntegrationCheckRunSerializer(serializers.ModelSerializer):
    """Read serializer for diagnostic connection checks."""

    class Meta:
        model = IntegrationCheckRun
        fields = [
            "id",
            "organization",
            "integration",
            "triggered_by",
            "check_type",
            "started_at",
            "completed_at",
            "status",
            "failure_code",
            "diagnostic_summary",
            "details",
            "created_at",
        ]
        read_only_fields = fields
