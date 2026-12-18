"""DRF request validation and response serialization for Change Impact Analysis."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from rest_framework import serializers

from apps.changes.engine import (
    DEFAULT_MAX_DEPENDENCY_DEPTH,
    MAX_DEPENDENCY_DEPTH,
    filter_analysis_for_actor,
)
from apps.changes.models import (
    DEFAULT_ANALYSIS_WINDOW_MINUTES,
    MAX_ANALYSIS_WINDOW_MINUTES,
    MIN_ANALYSIS_WINDOW_MINUTES,
    AssociationLevel,
    ChangeEvent,
    ChangeImpactAnalysis,
    ChangeIncidentLink,
    ChangeIngestionCredential,
)
from apps.changes.scoring import classify_change_temporal_position
from apps.organizations.models import Organization
from apps.rbac.engine import has_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.services.models import Environment
from apps.slos.engine import ensure_utc_aware


class AffectedServiceInputSerializer(serializers.Serializer):
    """Input target pairing a Service UUID with an optional Environment UUID."""

    service_id = serializers.UUIDField()
    environment_id = serializers.UUIDField(required=False, allow_null=True)


class ChangeEventCreateSerializer(serializers.Serializer):
    """Request serializer for registering a new ChangeEvent."""

    title = serializers.CharField(max_length=200, allow_blank=False, trim_whitespace=True)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    change_type = serializers.ChoiceField(choices=ChangeEvent.ChangeType.choices)
    status = serializers.ChoiceField(
        choices=ChangeEvent.Status.choices,
        required=False,
        default=ChangeEvent.Status.COMPLETED,
    )
    environment_type = serializers.ChoiceField(
        choices=[("", "Unspecified"), *Environment.EnvironmentType.choices],
        required=False,
        allow_blank=True,
        default="",
    )
    started_at = serializers.DateTimeField()
    completed_at = serializers.DateTimeField(required=False, allow_null=True)
    initiator_membership_id = serializers.UUIDField(required=False, allow_null=True)
    initiator_label = serializers.CharField(
        max_length=160,
        required=False,
        allow_blank=True,
        default="",
    )
    release_identifier = serializers.CharField(
        max_length=128,
        required=False,
        allow_blank=True,
        default="",
    )
    rollback_plan = serializers.CharField(required=False, allow_blank=True, default="")
    rollback_reference = serializers.CharField(
        max_length=160,
        required=False,
        allow_blank=True,
        default="",
    )
    rolled_back_at = serializers.DateTimeField(required=False, allow_null=True)
    metadata = serializers.JSONField(required=False, default=dict)
    affected_services = AffectedServiceInputSerializer(many=True, min_length=1, max_length=50)
    auto_analyze = serializers.BooleanField(required=False, default=True)
    baseline_window_minutes = serializers.IntegerField(
        required=False,
        default=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        min_value=MIN_ANALYSIS_WINDOW_MINUTES,
        max_value=MAX_ANALYSIS_WINDOW_MINUTES,
    )
    post_window_minutes = serializers.IntegerField(
        required=False,
        default=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        min_value=MIN_ANALYSIS_WINDOW_MINUTES,
        max_value=MAX_ANALYSIS_WINDOW_MINUTES,
    )

    def validate_metadata(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise serializers.ValidationError("metadata must be a JSON object.")
        return value


class ChangeEventUpdateSerializer(serializers.Serializer):
    """Request serializer for partially updating an existing ChangeEvent."""

    title = serializers.CharField(max_length=200, allow_blank=False, trim_whitespace=True, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    change_type = serializers.ChoiceField(choices=ChangeEvent.ChangeType.choices, required=False)
    status = serializers.ChoiceField(choices=ChangeEvent.Status.choices, required=False)
    environment_type = serializers.ChoiceField(
        choices=[("", "Unspecified"), *Environment.EnvironmentType.choices],
        required=False,
        allow_blank=True,
    )
    started_at = serializers.DateTimeField(required=False)
    completed_at = serializers.DateTimeField(required=False, allow_null=True)
    initiator_membership_id = serializers.UUIDField(required=False, allow_null=True)
    initiator_label = serializers.CharField(max_length=160, required=False, allow_blank=True)
    release_identifier = serializers.CharField(max_length=128, required=False, allow_blank=True)
    rollback_plan = serializers.CharField(required=False, allow_blank=True)
    rollback_reference = serializers.CharField(max_length=160, required=False, allow_blank=True)
    rolled_back_at = serializers.DateTimeField(required=False, allow_null=True)
    metadata = serializers.JSONField(required=False)
    affected_services = AffectedServiceInputSerializer(
        many=True,
        min_length=1,
        max_length=50,
        required=False,
    )

    def validate_metadata(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise serializers.ValidationError("metadata must be a JSON object.")
        return value


class ChangeImpactAnalyzeRequestSerializer(serializers.Serializer):
    """Request serializer for triggering a deterministic impact analysis run."""

    baseline_window_minutes = serializers.IntegerField(
        required=False,
        default=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        min_value=MIN_ANALYSIS_WINDOW_MINUTES,
        max_value=MAX_ANALYSIS_WINDOW_MINUTES,
    )
    post_window_minutes = serializers.IntegerField(
        required=False,
        default=DEFAULT_ANALYSIS_WINDOW_MINUTES,
        min_value=MIN_ANALYSIS_WINDOW_MINUTES,
        max_value=MAX_ANALYSIS_WINDOW_MINUTES,
    )
    max_depth = serializers.IntegerField(
        required=False,
        default=DEFAULT_MAX_DEPENDENCY_DEPTH,
        min_value=1,
        max_value=MAX_DEPENDENCY_DEPTH,
    )


class ChangeIncidentLinkCreateSerializer(serializers.Serializer):
    """Request serializer for associating an Incident with a ChangeEvent."""

    incident_id = serializers.UUIDField()
    relationship_label = serializers.ChoiceField(
        choices=AssociationLevel.choices,
        required=False,
        default=AssociationLevel.POTENTIALLY_RELATED,
    )
    rationale = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class ChangeIngestionCredentialCreateSerializer(serializers.Serializer):
    """Request serializer for issuing a CI/CD change webhook credential."""

    name = serializers.CharField(max_length=120, allow_blank=False, trim_whitespace=True)
    provider = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        default="",
        trim_whitespace=True,
    )
    service_id = serializers.UUIDField(required=False, allow_null=True)
    environment_id = serializers.UUIDField(required=False, allow_null=True)


def _serialize_user(user: Any) -> dict[str, str] | None:
    if user is None:
        return None
    return {"id": str(user.id), "email": user.email}


def _serialize_ingestion_fields(change: ChangeEvent) -> dict[str, Any]:
    """Serialize non-sensitive ingestion provenance fields for a ChangeEvent."""
    is_webhook = change.ingestion_source == ChangeEvent.IngestionSource.WEBHOOK
    return {
        "ingestion_source": change.ingestion_source,
        "verification_status": "verified" if is_webhook else "manual",
        "provider": change.provider,
        "external_event_id": change.external_event_id,
        "commit_sha": change.commit_sha,
        "deployment_url": change.deployment_url,
        "event_timestamp": (
            ensure_utc_aware(change.event_timestamp).isoformat()
            if change.event_timestamp is not None
            else None
        ),
        "ingested_at": (
            ensure_utc_aware(change.ingested_at).isoformat()
            if change.ingested_at is not None
            else None
        ),
    }


def serialize_change_ingestion_credential(
    credential: ChangeIngestionCredential,
) -> dict[str, Any]:
    """Serialize safe credential metadata (never exposes secret material, salt, or hash)."""
    return {
        "id": str(credential.id),
        "name": credential.name,
        "key_id": credential.key_id,
        "provider": credential.provider,
        "status": credential.status,
        "service_id": str(credential.service_id) if credential.service_id else None,
        "service_slug": credential.service.slug if credential.service else None,
        "service_name": credential.service.name if credential.service else None,
        "environment_id": str(credential.environment_id) if credential.environment_id else None,
        "environment_slug": credential.environment.slug if credential.environment else None,
        "environment_name": credential.environment.name if credential.environment else None,
        "rotated_from_id": str(credential.rotated_from_id) if credential.rotated_from_id else None,
        "created_by": _serialize_user(credential.created_by),
        "created_at": ensure_utc_aware(credential.created_at).isoformat(),
        "revoked_at": (
            ensure_utc_aware(credential.revoked_at).isoformat()
            if credential.revoked_at is not None
            else None
        ),
        "revoked_by": _serialize_user(credential.revoked_by),
        "last_used_at": (
            ensure_utc_aware(credential.last_used_at).isoformat()
            if credential.last_used_at is not None
            else None
        ),
    }


def serialize_analysis_summary(analysis: ChangeImpactAnalysis) -> dict[str, Any]:
    """Serialize compact header metadata for a retained ChangeImpactAnalysis."""
    return {
        "id": str(analysis.id),
        "change_event_id": str(analysis.change_event_id),
        "created_at": ensure_utc_aware(analysis.created_at).isoformat(),
        "analyzed_by": _serialize_user(analysis.analyzed_by),
        "baseline_window_minutes": analysis.baseline_window_minutes,
        "post_window_minutes": analysis.post_window_minutes,
        "baseline_start": ensure_utc_aware(analysis.baseline_start).isoformat(),
        "baseline_end": ensure_utc_aware(analysis.baseline_end).isoformat(),
        "post_start": ensure_utc_aware(analysis.post_start).isoformat(),
        "post_end": ensure_utc_aware(analysis.post_end).isoformat(),
        "association_level": analysis.association_level,
        "confidence_score": analysis.confidence_score,
        "summary": analysis.summary,
        "has_sufficient_telemetry": analysis.has_sufficient_telemetry,
        "direct_services_count": analysis.direct_services_count,
        "dependent_services_count": analysis.dependent_services_count,
        "alerts_count": analysis.alerts_count,
        "incidents_count": analysis.incidents_count,
        "slo_regressions_count": analysis.slo_regressions_count,
    }


def serialize_incident_link(link: ChangeIncidentLink) -> dict[str, Any]:
    """Serialize an explicit ChangeIncidentLink."""
    inc = link.incident
    return {
        "id": str(link.id),
        "change_event_id": str(link.change_event_id),
        "incident_id": str(inc.id),
        "incident_title": inc.title,
        "incident_status": inc.status,
        "incident_severity": inc.severity,
        "incident_priority": inc.priority,
        "service_id": str(inc.service_id),
        "service_slug": inc.service.slug,
        "service_name": inc.service.name,
        "environment_id": str(inc.environment_id) if inc.environment_id else None,
        "environment_slug": inc.environment.slug if inc.environment else None,
        "first_detected_at": ensure_utc_aware(inc.first_detected_at).isoformat(),
        "relationship_label": link.relationship_label,
        "rationale": link.rationale,
        "linked_by": _serialize_user(link.linked_by),
        "linked_at": ensure_utc_aware(link.created_at).isoformat(),
    }


def _visible_affected_services(
    *,
    change: ChangeEvent,
    organization: Organization,
    actor: Any,
    can_view_target: Callable[[Any, Any], bool] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    all_links = list(change.affected_service_links.all())
    visible: list[dict[str, Any]] = []
    for link in all_links:
        allowed = (
            can_view_target(link.service, link.environment)
            if can_view_target is not None
            else has_permission(
                actor,
                "change.view",
                organization,
                resource=link.service,
                environment=link.environment,
            )
        )
        if allowed:
            visible.append(
                {
                    "id": str(link.id),
                    "service_id": str(link.service_id),
                    "service_name": link.service.name,
                    "service_slug": link.service.slug,
                    "environment_id": str(link.environment_id) if link.environment_id else None,
                    "environment_name": link.environment.name if link.environment else None,
                    "environment_slug": link.environment.slug if link.environment else None,
                    "environment_type": link.environment.environment_type if link.environment else None,
                }
            )
    return visible, len(all_links) - len(visible)


def serialize_change_summary(
    *,
    change: ChangeEvent,
    organization: Organization,
    actor: Any,
) -> dict[str, Any]:
    """Serialize a ChangeEvent row for the registry listing."""
    visible_services, hidden_services_count = _visible_affected_services(
        change=change,
        organization=organization,
        actor=actor,
    )
    visible_incident_links = [
        link
        for link in change.incident_links.all()
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=link.incident.service,
            environment=link.incident.environment,
        )
    ]
    analyses = list(change.impact_analyses.all())
    latest_summary: dict[str, Any] | None = None
    if analyses:
        projected = filter_analysis_for_actor(
            analysis=analyses[0],
            organization=organization,
            actor=actor,
        )
        latest_summary = {
            "id": projected["id"],
            "created_at": projected["created_at"],
            "association_level": projected["association_level"],
            "confidence_score": projected["confidence_score"],
            "redacted_for_scope": projected["redacted_for_scope"],
            "alerts_count": projected["alerts_count"],
            "incidents_count": projected["incidents_count"],
            "slo_regressions_count": projected["slo_regressions_count"],
            "dependent_services_count": projected["dependent_services_count"],
        }

    return {
        "id": str(change.id),
        "title": change.title,
        "change_type": change.change_type,
        "status": change.status,
        "environment_type": change.environment_type,
        "started_at": ensure_utc_aware(change.started_at).isoformat(),
        "completed_at": ensure_utc_aware(change.completed_at).isoformat() if change.completed_at else None,
        "rolled_back_at": ensure_utc_aware(change.rolled_back_at).isoformat() if change.rolled_back_at else None,
        "initiator": _serialize_user(change.initiator),
        "initiator_membership_id": str(change.initiator_membership_id) if change.initiator_membership_id else None,
        "initiator_label": change.initiator_label,
        "release_identifier": change.release_identifier,
        **_serialize_ingestion_fields(change),
        "affected_services": visible_services,
        "hidden_services_count": hidden_services_count,
        "linked_incidents_count": len(visible_incident_links),
        "analyses_count": len(analyses),
        "latest_analysis": latest_summary,
        "created_at": ensure_utc_aware(change.created_at).isoformat(),
        "updated_at": ensure_utc_aware(change.updated_at).isoformat(),
    }


def serialize_change_detail(
    *,
    change: ChangeEvent,
    organization: Organization,
    actor: Any,
) -> dict[str, Any]:
    """Serialize full ChangeEvent detail including scoped latest analysis & history."""
    base = serialize_change_summary(change=change, organization=organization, actor=actor)
    visible_incident_links = [
        serialize_incident_link(link)
        for link in change.incident_links.all()
        if has_permission(
            actor,
            "incident.view",
            organization,
            resource=link.incident.service,
            environment=link.incident.environment,
        )
    ]
    analyses = list(change.impact_analyses.all())
    latest_detail = (
        filter_analysis_for_actor(
            analysis=analyses[0],
            organization=organization,
            actor=actor,
        )
        if analyses
        else None
    )
    history = []
    for snap in analyses[:25]:
        proj = filter_analysis_for_actor(
            analysis=snap,
            organization=organization,
            actor=actor,
        )
        history.append(
            {
                "id": proj["id"],
                "created_at": proj["created_at"],
                "analyzed_by": proj["analyzed_by"],
                "baseline_window_minutes": proj["baseline_window_minutes"],
                "post_window_minutes": proj["post_window_minutes"],
                "association_level": proj["association_level"],
                "confidence_score": proj["confidence_score"],
                "redacted_for_scope": proj["redacted_for_scope"],
                "alerts_count": proj["alerts_count"],
                "incidents_count": proj["incidents_count"],
                "slo_regressions_count": proj["slo_regressions_count"],
            }
        )

    # Actor capabilities for this specific change (used by UI for honest gating)
    all_links = list(change.affected_service_links.all())
    can_update = bool(all_links) and all(
        has_permission(
            actor,
            "change.update",
            organization,
            resource=link.service,
            environment=link.environment,
        )
        for link in all_links
    )
    can_analyze = bool(all_links) and all(
        has_permission(
            actor,
            "change.analyze",
            organization,
            resource=link.service,
            environment=link.environment,
        )
        for link in all_links
    )
    can_link_incident = bool(all_links) and all(
        has_permission(
            actor,
            "change.link_incident",
            organization,
            resource=link.service,
            environment=link.environment,
        )
        for link in all_links
    )

    return {
        **base,
        "description": change.description,
        "rollback_plan": change.rollback_plan,
        "rollback_reference": change.rollback_reference,
        "metadata": change.metadata or {},
        "created_by": _serialize_user(change.created_by),
        "updated_by": _serialize_user(change.updated_by),
        "linked_incidents": visible_incident_links,
        "latest_analysis": latest_detail,
        "analysis_history": history,
        "capabilities": {
            "can_update": can_update,
            "can_analyze": can_analyze,
            "can_link_incident": can_link_incident,
        },
    }


def serialize_incident_related_change(
    *,
    change: ChangeEvent,
    organization: Organization,
    actor: Any,
    incident_detected_at: datetime,
    incident_ended_at: datetime | None,
    association_source: str,
    link: ChangeIncidentLink | None = None,
    can_link: bool = False,
    can_unlink: bool = False,
    include_analysis: bool = False,
    can_view_target: Callable[[Any, Any], bool] | None = None,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Serialize a ChangeEvent viewed from an Incident or Post-Incident Review.

    Performs at most one RBAC-projected ``filter_analysis_for_actor`` call per
    change event and strictly avoids leaking hidden environments or unverified
    causal claims.
    """
    visible_services, hidden_services_count = _visible_affected_services(
        change=change,
        organization=organization,
        actor=actor,
        can_view_target=can_view_target,
    )
    temporal = classify_change_temporal_position(
        change_started_at=ensure_utc_aware(change.started_at),
        incident_detected_at=ensure_utc_aware(incident_detected_at),
        change_completed_at=(
            ensure_utc_aware(change.completed_at) if change.completed_at is not None else None
        ),
        incident_ended_at=(
            ensure_utc_aware(incident_ended_at) if incident_ended_at is not None else None
        ),
    )

    analyses = list(change.impact_analyses.all())
    latest_summary: dict[str, Any] | None = None
    latest_detail: dict[str, Any] | None = None
    if analyses:
        projected = filter_analysis_for_actor(
            analysis=analyses[0],
            organization=organization,
            actor=actor,
            resource_access_policy=resource_access_policy,
        )
        latest_summary = {
            "id": projected["id"],
            "created_at": projected["created_at"],
            "association_level": projected["association_level"],
            "confidence_score": projected["confidence_score"],
            "redacted_for_scope": projected["redacted_for_scope"],
            "has_sufficient_telemetry": projected["has_sufficient_telemetry"],
            "alerts_count": projected["alerts_count"],
            "incidents_count": projected["incidents_count"],
            "slo_regressions_count": projected["slo_regressions_count"],
            "dependent_services_count": projected["dependent_services_count"],
        }
        if include_analysis:
            latest_detail = projected

    return {
        "id": str(change.id),
        "title": change.title,
        "change_type": change.change_type,
        "status": change.status,
        "environment_type": change.environment_type,
        "started_at": ensure_utc_aware(change.started_at).isoformat(),
        "completed_at": (
            ensure_utc_aware(change.completed_at).isoformat() if change.completed_at else None
        ),
        "rolled_back_at": (
            ensure_utc_aware(change.rolled_back_at).isoformat() if change.rolled_back_at else None
        ),
        "release_identifier": change.release_identifier,
        **_serialize_ingestion_fields(change),
        "initiator": _serialize_user(change.initiator),
        "initiator_label": change.initiator_label,
        "affected_services": visible_services,
        "hidden_services_count": hidden_services_count,
        "association_source": association_source,
        "link_id": str(link.id) if link is not None else None,
        "relationship_label": (
            link.relationship_label if link is not None else AssociationLevel.TEMPORALLY_CORRELATED
        ),
        "rationale": link.rationale if link is not None else "",
        "linked_by": _serialize_user(link.linked_by) if link is not None else None,
        "linked_at": ensure_utc_aware(link.created_at).isoformat() if link is not None else None,
        "temporal_position": temporal["position"],
        "temporal_offset_minutes": temporal["offset_minutes"],
        "overlapped_incident_start": temporal["overlapped_incident_start"],
        "analyses_count": len(analyses),
        "latest_analysis": latest_summary,
        "latest_analysis_detail": latest_detail,
        "can_link": bool(can_link),
        "can_unlink": bool(can_unlink),
    }
