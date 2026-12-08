"""DRF serializers for Service, Environment, and ServiceDependency APIs."""

from __future__ import annotations

from rest_framework import serializers

from apps.services.models import (
    Environment,
    Service,
    ServiceDependency,
    ServiceDependencyHistory,
)


class ServiceSerializer(serializers.ModelSerializer):
    """Read serializer for Service Registry entities."""

    owner_team_name = serializers.CharField(
        source="owner_team.name",
        read_only=True,
        default=None,
    )

    class Meta:
        model = Service
        fields = [
            "id",
            "organization",
            "name",
            "slug",
            "description",
            "service_type",
            "criticality",
            "lifecycle_status",
            "owner_team",
            "owner_team_name",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ServiceCreateSerializer(serializers.Serializer):
    """Validated input payload for registering a new Service."""

    name = serializers.CharField(max_length=160)
    slug = serializers.SlugField(max_length=120, required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")
    service_type = serializers.ChoiceField(
        choices=Service.ServiceType.choices,
        required=False,
        default=Service.ServiceType.APPLICATION,
    )
    criticality = serializers.ChoiceField(
        choices=Service.Criticality.choices,
        required=False,
        default=Service.Criticality.TIER_2_CORE,
    )
    lifecycle_status = serializers.ChoiceField(
        choices=Service.LifecycleStatus.choices,
        required=False,
        default=Service.LifecycleStatus.ACTIVE,
    )
    owner_team_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class ServiceUpdateSerializer(serializers.Serializer):
    """Validated partial payload for updating a non-archived Service."""

    name = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    service_type = serializers.ChoiceField(
        choices=Service.ServiceType.choices,
        required=False,
    )
    criticality = serializers.ChoiceField(
        choices=Service.Criticality.choices,
        required=False,
    )
    lifecycle_status = serializers.ChoiceField(
        choices=Service.LifecycleStatus.choices,
        required=False,
    )
    owner_team_id = serializers.UUIDField(required=False, allow_null=True)


class EnvironmentSerializer(serializers.ModelSerializer):
    """Read serializer for Service Environment entities."""

    organization = serializers.UUIDField(source="service.organization_id", read_only=True)

    class Meta:
        model = Environment
        fields = [
            "id",
            "organization",
            "service",
            "name",
            "slug",
            "environment_type",
            "description",
            "is_restricted",
            "lifecycle_status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class EnvironmentCreateSerializer(serializers.Serializer):
    """Validated input payload for adding an Environment to a Service."""

    name = serializers.CharField(max_length=120)
    slug = serializers.SlugField(max_length=120, required=False, allow_blank=True, default="")
    environment_type = serializers.ChoiceField(
        choices=Environment.EnvironmentType.choices,
        required=False,
        default=Environment.EnvironmentType.DEVELOPMENT,
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_restricted = serializers.BooleanField(required=False, allow_null=True, default=None)
    lifecycle_status = serializers.ChoiceField(
        choices=Environment.LifecycleStatus.choices,
        required=False,
        default=Environment.LifecycleStatus.ACTIVE,
    )


class EnvironmentUpdateSerializer(serializers.Serializer):
    """Validated partial payload for updating a non-archived Environment."""

    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    environment_type = serializers.ChoiceField(
        choices=Environment.EnvironmentType.choices,
        required=False,
    )
    is_restricted = serializers.BooleanField(required=False)
    lifecycle_status = serializers.ChoiceField(
        choices=Environment.LifecycleStatus.choices,
        required=False,
    )


class ServiceDependencySerializer(serializers.ModelSerializer):
    """Read serializer for directed ServiceDependency edges (source depends on target)."""

    source_service_name = serializers.CharField(source="source_service.name", read_only=True)
    source_service_slug = serializers.CharField(source="source_service.slug", read_only=True)
    target_service_name = serializers.CharField(source="target_service.name", read_only=True)
    target_service_slug = serializers.CharField(source="target_service.slug", read_only=True)

    class Meta:
        model = ServiceDependency
        fields = [
            "id",
            "source_service",
            "source_service_name",
            "source_service_slug",
            "target_service",
            "target_service_name",
            "target_service_slug",
            "dependency_type",
            "protocol",
            "status",
            "source_mode",
            "description",
            "metadata",
            "evidence_summary",
            "observed_confidence",
            "last_observed_at",
            "created_by",
            "updated_by",
            "archived_at",
            "archived_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ServiceDependencyCreateSerializer(serializers.Serializer):
    """Validated input payload for creating a directed ServiceDependency under a source service."""

    target_service_id = serializers.UUIDField()
    dependency_type = serializers.ChoiceField(
        choices=ServiceDependency.DependencyType.choices,
        required=False,
        default=ServiceDependency.DependencyType.HARD,
    )
    protocol = serializers.ChoiceField(
        choices=ServiceDependency.Protocol.choices,
        required=False,
        default=ServiceDependency.Protocol.UNSPECIFIED,
    )
    status = serializers.ChoiceField(
        choices=[
            ServiceDependency.Status.ACTIVE,
            ServiceDependency.Status.INACTIVE,
        ],
        required=False,
        default=ServiceDependency.Status.ACTIVE,
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    metadata = serializers.JSONField(required=False, default=dict)


class OrgDependencyCreateSerializer(serializers.Serializer):
    """Validated input payload for organization-level ServiceDependency creation."""

    source_service_id = serializers.UUIDField()
    target_service_id = serializers.UUIDField()
    dependency_type = serializers.ChoiceField(
        choices=ServiceDependency.DependencyType.choices,
        required=False,
        default=ServiceDependency.DependencyType.HARD,
    )
    protocol = serializers.ChoiceField(
        choices=ServiceDependency.Protocol.choices,
        required=False,
        default=ServiceDependency.Protocol.UNSPECIFIED,
    )
    status = serializers.ChoiceField(
        choices=[
            ServiceDependency.Status.ACTIVE,
            ServiceDependency.Status.INACTIVE,
        ],
        required=False,
        default=ServiceDependency.Status.ACTIVE,
    )
    description = serializers.CharField(required=False, allow_blank=True, default="")
    metadata = serializers.JSONField(required=False, default=dict)


class OrgDependencyUpdateSerializer(serializers.Serializer):
    """Validated partial update payload for a non-archived ServiceDependency."""

    dependency_type = serializers.ChoiceField(
        choices=ServiceDependency.DependencyType.choices,
        required=False,
    )
    protocol = serializers.ChoiceField(
        choices=ServiceDependency.Protocol.choices,
        required=False,
    )
    status = serializers.ChoiceField(
        choices=[
            ServiceDependency.Status.ACTIVE,
            ServiceDependency.Status.INACTIVE,
        ],
        required=False,
    )
    description = serializers.CharField(required=False, allow_blank=True)
    metadata = serializers.JSONField(required=False)


class ObservedPairSerializer(serializers.Serializer):
    source_service_id = serializers.UUIDField()
    target_service_id = serializers.UUIDField()


class ObservedSyncRequestSerializer(serializers.Serializer):
    lookback_days = serializers.IntegerField(min_value=1, max_value=30, required=False, default=7)
    min_evidence_count = serializers.IntegerField(min_value=1, max_value=100, required=False, default=3)
    pairs = ObservedPairSerializer(many=True, required=False, allow_null=True, default=None)


class ServiceDependencyHistorySerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True, default=None)
    source_service_name = serializers.CharField(source="source_service.name", read_only=True)
    source_service_slug = serializers.CharField(source="source_service.slug", read_only=True)
    target_service_name = serializers.CharField(source="target_service.name", read_only=True)
    target_service_slug = serializers.CharField(source="target_service.slug", read_only=True)

    class Meta:
        model = ServiceDependencyHistory
        fields = [
            "id",
            "organization",
            "dependency",
            "dependency_uuid",
            "source_service",
            "source_service_name",
            "source_service_slug",
            "target_service",
            "target_service_name",
            "target_service_slug",
            "action",
            "actor",
            "actor_email",
            "summary",
            "previous_state",
            "new_state",
            "created_at",
        ]
        read_only_fields = fields

