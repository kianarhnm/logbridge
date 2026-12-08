"""DRF serializers for Incident Management APIs (never exposing raw payloads or secrets)."""

from __future__ import annotations

from rest_framework import serializers

from apps.incidents.models import Incident, IncidentTimelineEvent
from apps.rbac.catalog import CanonicalModule
from apps.telemetry.models import LogEvent


class IncidentSerializer(serializers.ModelSerializer):
    """Read serializer for Incident records and safe lifecycle metadata."""

    service_name = serializers.CharField(source="service.name", read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True)
    environment_name = serializers.CharField(
        source="environment.name",
        read_only=True,
        allow_null=True,
    )
    environment_slug = serializers.CharField(
        source="environment.slug",
        read_only=True,
        allow_null=True,
    )
    assigned_to_email = serializers.EmailField(
        source="assigned_to.email",
        read_only=True,
        allow_null=True,
    )
    source_rule_name = serializers.CharField(
        source="source_rule.name",
        read_only=True,
        allow_null=True,
    )
    linked_alert_count = serializers.SerializerMethodField()

    class Meta:
        model = Incident
        fields = [
            "id",
            "organization",
            "service",
            "service_name",
            "service_slug",
            "environment",
            "environment_name",
            "environment_slug",
            "monitoring_module",
            "title",
            "description",
            "severity",
            "status",
            "source_alert",
            "source_rule",
            "source_rule_name",
            "correlation_key",
            "occurrence_count",
            "linked_alert_count",
            "first_detected_at",
            "last_alert_at",
            "created_by",
            "created_by_membership",
            "assigned_to",
            "assigned_to_email",
            "assigned_membership",
            "acknowledged_at",
            "acknowledged_by",
            "acknowledged_by_membership",
            "investigating_started_at",
            "investigating_started_by",
            "investigating_started_by_membership",
            "resolved_at",
            "resolved_by",
            "resolved_by_membership",
            "resolution_summary",
            "closed_at",
            "closed_by",
            "closed_by_membership",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_linked_alert_count(self, obj: Incident) -> int:
        annotated = getattr(obj, "_linked_alert_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.alert_links.count()


class IncidentCreateSerializer(serializers.Serializer):
    """Validated input payload for manually opening an Incident."""

    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    monitoring_module = serializers.ChoiceField(
        choices=CanonicalModule.choices,
        default=CanonicalModule.SOFTWARE,
        required=False,
    )
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    severity = serializers.ChoiceField(
        choices=LogEvent.Severity.choices,
        default=LogEvent.Severity.ERROR,
        required=False,
    )
    source_alert_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    assigned_membership_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class IncidentUpdateSerializer(serializers.Serializer):
    """Validated partial metadata update payload (status/severity use dedicated action endpoints)."""

    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)


class IncidentNoteActionSerializer(serializers.Serializer):
    """Optional note payload for acknowledge / investigate / close endpoints."""

    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class IncidentResolveSerializer(serializers.Serializer):
    """Required resolution summary payload for resolving an Incident."""

    resolution_summary = serializers.CharField(min_length=3, max_length=4000)


class IncidentReopenSerializer(serializers.Serializer):
    """Validated payload for reopening a resolved or closed Incident on regression."""

    reason = serializers.CharField(min_length=3, max_length=500)
    target_status = serializers.ChoiceField(
        choices=[Incident.Status.OPEN, Incident.Status.INVESTIGATING],
        required=False,
        default=Incident.Status.OPEN,
    )


class IncidentAssignSerializer(serializers.Serializer):
    """Validated assignment payload accepting an active org membership UUID or null to unassign."""

    assigned_membership_id = serializers.UUIDField(allow_null=True)


class IncidentSeveritySerializer(serializers.Serializer):
    """Validated severity update payload."""

    severity = serializers.ChoiceField(choices=LogEvent.Severity.choices)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class IncidentTimelineNoteCreateSerializer(serializers.Serializer):
    """Validated note creation payload for Incident timeline."""

    note = serializers.CharField(min_length=1, max_length=500)


class IncidentTimelineEventSerializer(serializers.ModelSerializer):
    """Read serializer for append-only IncidentTimelineEvent records."""

    actor_email = serializers.EmailField(
        source="actor.email",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = IncidentTimelineEvent
        fields = [
            "id",
            "organization",
            "incident",
            "actor",
            "actor_email",
            "actor_membership",
            "event_type",
            "summary",
            "metadata",
            "occurred_at",
            "created_at",
        ]
        read_only_fields = fields


class IncidentCorrelationReevaluateSerializer(serializers.Serializer):
    """Validated payload for manually re-running incident correlation & RCA."""

    window_minutes = serializers.IntegerField(
        min_value=5,
        max_value=240,
        required=False,
        allow_null=True,
        default=None,
    )


class IncidentCorrelationDecisionSerializer(serializers.Serializer):
    """Validated payload for recording an append-only operator correlation/RCA decision."""

    target_type = serializers.ChoiceField(
        choices=[
            "root_cause_candidate",
            "correlation_link",
            "duplicate_incident",
        ]
    )
    decision = serializers.ChoiceField(
        choices=[
            "confirmed",
            "rejected",
            "accepted",
            "dismissed",
        ]
    )
    candidate_service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    correlation_link_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    related_incident_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

