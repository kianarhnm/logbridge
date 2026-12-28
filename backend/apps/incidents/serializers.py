"""DRF serializers for Incident Management APIs (never exposing raw payloads or secrets)."""

from __future__ import annotations

from rest_framework import serializers

from apps.incidents.models import (
    Incident,
    IncidentActionItem,
    IncidentAffectedService,
    IncidentEvidenceItem,
    IncidentTimelineEvent,
    PostIncidentReview,
)
from apps.rbac.catalog import CanonicalModule
from apps.rbac.engine import has_permission
from apps.telemetry.models import LogEvent


class IncidentAffectedServiceSerializer(serializers.ModelSerializer):
    """Read serializer for secondary affected services linked to an Incident."""

    service_id = serializers.UUIDField(source="service.id", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    service_slug = serializers.CharField(source="service.slug", read_only=True)

    class Meta:
        model = IncidentAffectedService
        fields = [
            "id",
            "service_id",
            "service_name",
            "service_slug",
            "impact_role",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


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
    closure_verified_by_email = serializers.EmailField(
        source="closure_verified_by.email",
        read_only=True,
        allow_null=True,
    )
    linked_alert_count = serializers.SerializerMethodField()
    affected_services = serializers.SerializerMethodField()
    post_incident_review = serializers.SerializerMethodField()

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
            "priority",
            "status",
            "source_alert",
            "source_rule",
            "source_rule_name",
            "correlation_key",
            "occurrence_count",
            "linked_alert_count",
            "affected_services",
            "post_incident_review",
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
            "incident_category",
            "secondary_categories",
            "soc_tier",
            "assigned_team_name",
            "confidentiality_impact",
            "integrity_impact",
            "availability_impact",
            "business_impact_summary",
            "affected_stakeholders",
            "financial_impact_band",
            "regulatory_scope_flags",
            "threat_category",
            "attack_vector",
            "ioc_summary",
            "likelihood_score",
            "risk_score",
            "closure_verified_at",
            "closure_verified_by",
            "closure_verified_by_email",
            "closure_verification_rationale",
            "breach_assessment_status",
            "applicable_regulatory_regime",
            "breach_awareness_at",
            "statutory_deadline_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_linked_alert_count(self, obj: Incident) -> int:
        annotated = getattr(obj, "_linked_alert_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.alert_links.count()

    def get_affected_services(self, obj: Incident) -> list[dict[str, object]]:
        actor = self.context.get("actor")
        policy = self.context.get("resource_access_policy")
        cache = getattr(self, "_affected_svc_perm_cache", None)
        if cache is None:
            cache = {}
            self._affected_svc_perm_cache = cache

        visible_links: list[IncidentAffectedService] = []
        for link in obj.affected_services.all():
            if actor is not None:
                key = (obj.organization_id, link.service_id)
                allowed = cache.get(key)
                if allowed is None:
                    allowed = has_permission(
                        actor,
                        "service.view",
                        obj.organization,
                        resource=link.service,
                        resource_access_policy=policy,
                    ) or has_permission(
                        actor,
                        "incident.view",
                        obj.organization,
                        resource=link.service,
                        resource_access_policy=policy,
                    )
                    cache[key] = allowed
                if not allowed:
                    continue
            visible_links.append(link)
        return IncidentAffectedServiceSerializer(visible_links, many=True).data

    def get_post_incident_review(self, obj: Incident) -> dict[str, object] | None:
        try:
            review = obj.post_incident_review
        except PostIncidentReview.DoesNotExist:
            return None
        return {
            "id": str(review.id),
            "status": review.status,
            "updated_at": review.updated_at.isoformat(),
            "published_at": review.published_at.isoformat() if review.published_at else None,
        }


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
    priority = serializers.ChoiceField(
        choices=Incident.Priority.choices,
        required=False,
        allow_null=True,
        default=None,
    )
    source_alert_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    assigned_membership_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class IncidentUpdateSerializer(serializers.Serializer):
    """Validated partial metadata update payload."""

    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=Incident.Priority.choices, required=False)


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


class IncidentPrioritySerializer(serializers.Serializer):
    """Validated operational priority update payload (P1-P4)."""

    priority = serializers.ChoiceField(choices=Incident.Priority.choices)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class IncidentAffectedServiceAddSerializer(serializers.Serializer):
    """Validated payload for linking a secondary affected service to an Incident."""

    service_id = serializers.UUIDField()
    impact_role = serializers.ChoiceField(
        choices=[
            IncidentAffectedService.ImpactRole.UPSTREAM,
            IncidentAffectedService.ImpactRole.DOWNSTREAM,
            IncidentAffectedService.ImpactRole.IMPACTED,
        ],
        required=False,
        default=IncidentAffectedService.ImpactRole.IMPACTED,
    )
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class IncidentAlertLinkSerializer(serializers.Serializer):
    """Validated payload for manually linking an existing Alert into an Incident."""

    alert_id = serializers.UUIDField()


class PostIncidentReviewSerializer(serializers.ModelSerializer):
    """Read serializer for structured Post-Incident Reviews."""

    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
        allow_null=True,
    )
    updated_by_email = serializers.EmailField(
        source="updated_by.email",
        read_only=True,
        allow_null=True,
    )
    published_by_email = serializers.EmailField(
        source="published_by.email",
        read_only=True,
        allow_null=True,
    )
    affected_services = serializers.SerializerMethodField()

    class Meta:
        model = PostIncidentReview
        fields = [
            "id",
            "organization",
            "incident",
            "status",
            "summary",
            "root_cause",
            "contributing_factors",
            "customer_and_service_impact",
            "detection_and_response_timeline",
            "resolution_actions",
            "lessons_learned",
            "follow_up_tasks",
            "affected_services",
            "created_by",
            "created_by_email",
            "updated_by",
            "updated_by_email",
            "published_by",
            "published_by_email",
            "published_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_affected_services(self, obj: PostIncidentReview) -> list[dict[str, str]]:
        actor = self.context.get("actor")
        policy = self.context.get("resource_access_policy")
        cache = getattr(self, "_pir_affected_svc_perm_cache", None)
        if cache is None:
            cache = {}
            self._pir_affected_svc_perm_cache = cache

        visible_services = []
        primary_service_id = obj.incident.service_id if obj.incident_id else None
        for svc in obj.affected_services.all():
            if actor is not None and svc.id != primary_service_id:
                key = (obj.organization_id, svc.id)
                allowed = cache.get(key)
                if allowed is None:
                    allowed = has_permission(
                        actor,
                        "service.view",
                        obj.organization,
                        resource=svc,
                        resource_access_policy=policy,
                    ) or has_permission(
                        actor,
                        "incident.view",
                        obj.organization,
                        resource=svc,
                        resource_access_policy=policy,
                    )
                    cache[key] = allowed
                if not allowed:
                    continue
            visible_services.append(svc)
        return [
            {
                "id": str(svc.id),
                "name": svc.name,
                "slug": svc.slug,
            }
            for svc in visible_services
        ]


class PostIncidentReviewUpsertSerializer(serializers.Serializer):
    """Validated payload for creating or updating a Post-Incident Review draft."""

    status = serializers.ChoiceField(
        choices=[PostIncidentReview.Status.DRAFT, PostIncidentReview.Status.IN_REVIEW],
        required=False,
    )
    summary = serializers.CharField(required=False, allow_blank=True)
    root_cause = serializers.CharField(required=False, allow_blank=True)
    contributing_factors = serializers.ListField(
        child=serializers.CharField(max_length=500, allow_blank=True),
        required=False,
    )
    customer_and_service_impact = serializers.CharField(required=False, allow_blank=True)
    detection_and_response_timeline = serializers.ListField(
        child=serializers.DictField(),
        required=False,
    )
    resolution_actions = serializers.CharField(required=False, allow_blank=True)
    lessons_learned = serializers.CharField(required=False, allow_blank=True)
    follow_up_tasks = serializers.ListField(
        child=serializers.DictField(),
        required=False,
    )
    affected_service_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
    )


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
    actor_kind = serializers.SerializerMethodField()

    class Meta:
        model = IncidentTimelineEvent
        fields = [
            "id",
            "organization",
            "incident",
            "actor",
            "actor_email",
            "actor_kind",
            "actor_membership",
            "event_type",
            "summary",
            "metadata",
            "occurred_at",
            "created_at",
        ]
        read_only_fields = fields

    def get_actor_kind(self, obj: IncidentTimelineEvent) -> str:
        if obj.actor_id is not None:
            return "user"
        meta = obj.metadata if isinstance(obj.metadata, dict) else {}
        if str(meta.get("actor_kind") or "").strip().lower() == "external":
            return "external"
        return "system"


class IncidentEvidenceAttachSerializer(serializers.Serializer):
    """Validated payload for attaching an existing record as confirmed Incident evidence."""

    source_type = serializers.ChoiceField(choices=IncidentEvidenceItem.SourceType.choices)
    source_identifier = serializers.CharField(min_length=1, max_length=128)
    evidence_note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class IncidentEvidenceRemoveSerializer(serializers.Serializer):
    """Validated optional reason payload for soft-removing confirmed Incident evidence."""

    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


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


class IncidentActionItemCreateSerializer(serializers.Serializer):
    """Validated payload for creating a structured corrective action item."""

    title = serializers.CharField(min_length=1, max_length=240)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    priority = serializers.ChoiceField(
        choices=IncidentActionItem.Priority.choices,
        required=False,
        default=IncidentActionItem.Priority.MEDIUM,
    )
    category = serializers.ChoiceField(
        choices=IncidentActionItem.Category.choices,
        required=False,
        default=IncidentActionItem.Category.RELIABILITY,
    )
    assignee_membership_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    due_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    linked_evidence_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
        max_length=50,
    )
    requires_verification = serializers.BooleanField(required=False, default=True)
    attach_to_pir = serializers.BooleanField(required=False, default=False)
    legacy_task_id = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")


class IncidentActionItemUpdateSerializer(serializers.Serializer):
    """Validated partial update payload for editable action item fields."""

    title = serializers.CharField(min_length=1, max_length=240, required=False)
    description = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=IncidentActionItem.Priority.choices, required=False)
    category = serializers.ChoiceField(choices=IncidentActionItem.Category.choices, required=False)
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    linked_evidence_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        max_length=50,
    )
    requires_verification = serializers.BooleanField(required=False)


class IncidentActionItemAssignSerializer(serializers.Serializer):
    """Validated assignment payload for assigning or unassigning an action item."""

    assignee_membership_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class IncidentActionItemStatusSerializer(serializers.Serializer):
    """Validated status transition payload (in_progress, blocked, cancelled)."""

    status = serializers.ChoiceField(
        choices=[
            IncidentActionItem.Status.IN_PROGRESS,
            IncidentActionItem.Status.BLOCKED,
            IncidentActionItem.Status.CANCELLED,
        ]
    )
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class IncidentActionItemCompleteSerializer(serializers.Serializer):
    """Validated completion payload requiring a completion summary."""

    completion_summary = serializers.CharField(min_length=3, max_length=2000)


class IncidentActionItemVerifySerializer(serializers.Serializer):
    """Validated independent follow-up verification payload."""

    decision = serializers.ChoiceField(choices=["verified", "failed"])
    verification_notes = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        default="",
    )


class IncidentActionItemReopenSerializer(serializers.Serializer):
    """Validated reopen payload requiring an explicit audit reason."""

    reason = serializers.CharField(min_length=3, max_length=500)


class IncidentRecurrenceDecisionSerializer(serializers.Serializer):
    """Validated explicit human-reviewed recurrence decision payload (L5)."""

    related_incident_id = serializers.UUIDField()
    classification = serializers.ChoiceField(
        choices=[
            "confirmed_relationship",
            "unconfirmed",
            "insufficient_data",
        ]
    )
    rationale = serializers.CharField(min_length=3, max_length=500)


