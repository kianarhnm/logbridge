"""DRF serializers for Phase 5.3 monitoring module activation and service mapping APIs."""

from __future__ import annotations

from rest_framework import serializers

from apps.monitoring.models import OrganizationModule, ServiceMonitoringModule
from apps.rbac.catalog import CanonicalModule


class CanonicalMonitoringModuleStatusSerializer(serializers.Serializer):
    """Read serializer for each canonical monitoring module and its org activation state."""

    module_code = serializers.ChoiceField(choices=CanonicalModule.choices)
    display_name = serializers.CharField()
    description = serializers.CharField()
    is_active = serializers.BooleanField()
    has_history = serializers.BooleanField()
    organization_module_id = serializers.UUIDField(allow_null=True)
    activated_at = serializers.DateTimeField(allow_null=True)
    deactivated_at = serializers.DateTimeField(allow_null=True)
    activated_by = serializers.UUIDField(allow_null=True)
    activated_by_membership = serializers.UUIDField(allow_null=True)
    deactivated_by = serializers.UUIDField(allow_null=True)
    deactivated_by_membership = serializers.UUIDField(allow_null=True)
    active_service_count = serializers.IntegerField()
    total_service_mapping_count = serializers.IntegerField()


class OrganizationModuleSerializer(serializers.ModelSerializer):
    """Read serializer for OrganizationModule state and audit references."""

    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = OrganizationModule
        fields = [
            "id",
            "organization",
            "module_code",
            "display_name",
            "is_active",
            "activated_at",
            "deactivated_at",
            "activated_by",
            "activated_by_membership",
            "deactivated_by",
            "deactivated_by_membership",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ServiceMonitoringModuleSerializer(serializers.ModelSerializer):
    """Read serializer for ServiceMonitoringModule mapping and effective status."""

    organization = serializers.UUIDField(source="service.organization_id", read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True)
    organization_module_active = serializers.BooleanField(
        source="organization_module.is_active",
        read_only=True,
    )
    is_effective = serializers.BooleanField(read_only=True)
    effective_reason = serializers.CharField(read_only=True)

    class Meta:
        model = ServiceMonitoringModule
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "organization_module",
            "module_code",
            "is_active",
            "organization_module_active",
            "is_effective",
            "effective_reason",
            "assigned_at",
            "deactivated_at",
            "assigned_by",
            "assigned_by_membership",
            "deactivated_by",
            "deactivated_by_membership",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ServiceMonitoringModuleAssignSerializer(serializers.Serializer):
    """Validated request body for assigning a canonical monitoring module to a Service."""

    module_code = serializers.CharField(max_length=64)


class ServiceCapabilityEntrySerializer(serializers.Serializer):
    """Per-module effective capability summary for a Service."""

    module_code = serializers.ChoiceField(choices=CanonicalModule.choices)
    display_name = serializers.CharField()
    description = serializers.CharField()
    organization_module_active = serializers.BooleanField()
    service_mapping_assigned = serializers.BooleanField()
    service_mapping_active = serializers.BooleanField()
    is_effective = serializers.BooleanField()
    effective_reason = serializers.CharField()
    organization_module_id = serializers.UUIDField(allow_null=True)
    service_monitoring_module_id = serializers.UUIDField(allow_null=True)
    assigned_at = serializers.DateTimeField(allow_null=True)
    deactivated_at = serializers.DateTimeField(allow_null=True)


class ServiceMonitoringCapabilitiesSerializer(serializers.Serializer):
    """Full effective monitoring capabilities payload for a Service."""

    service_id = serializers.UUIDField()
    service_slug = serializers.CharField()
    service_name = serializers.CharField()
    service_lifecycle_status = serializers.CharField()
    service_is_archived = serializers.BooleanField()
    effective_modules = serializers.ListField(child=serializers.ChoiceField(choices=CanonicalModule.choices))
    modules = ServiceCapabilityEntrySerializer(many=True)
