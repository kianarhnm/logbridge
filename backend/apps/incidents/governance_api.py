"""Organization-scoped REST API for P1 Incident Governance & SOC Escalations.

Security & governance invariants:
- Never creates a parallel Incident model; operates directly on apps.incidents.models.Incident
  and apps.incidents.models.IncidentEscalationHistory.
- Tenant isolation: always resolves organization from URL slug + active membership via
  resolve_organization_for_user(user=..., slug=...). Never trusts client-supplied org IDs.
- Resource scoping: enforces RBAC permissions (incident.view, incident.update, soc.escalate,
  incident.verify_closure) scoped to the incident's (service, environment).
- Separation of concerns:
  - SOC L1/L2/L3 represents operational responsibility and escalation ownership ONLY.
  - Action Authorization Tiers (1-5) are strictly independent; escalating to SOC L3 NEVER
    grants Action Tier 4 execution permission, and Tier 5 remains unconditionally prohibited.
- Direct mutation of soc_tier is rejected on PATCH /governance/ — SOC tier transitions must
  go through POST /escalations/ so an immutable IncidentEscalationHistory record is written.
- Direct mutation of closure_verified_by / closure_verified_at is rejected on PATCH /governance/
  — closure verification must go through POST /verify-closure/ with independent SoD checks.
- GDPR Art. 33 72-hour notification clock is strictly conditional; operational/non-privacy
  incidents never receive an automatic statutory deadline.
- Every sensitive governance mutation and denied SoD attempt records an immutable
  AuthorizationAuditLog entry without secrets or raw payloads.

Endpoints mounted under /api/v1/organizations/<slug>/:
- GET/PATCH  incidents/<uuid:incident_id>/governance/
- GET/POST   incidents/<uuid:incident_id>/escalations/
- POST       incidents/<uuid:incident_id>/verify-closure/
- GET        incidents/<uuid:incident_id>/soc-assessment/
- POST       incidents/<uuid:incident_id>/evaluate-action-authorization/
"""

from __future__ import annotations

import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.collaboration.models import EvidenceShare, TechnicalCase
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import (
    Incident,
    IncidentAssetLink,
    IncidentEscalationHistory,
    IncidentTimelineEvent,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.governance import ThreeStateResult, normalize_condition_state
from apps.policies.models import (
    PolicyDomain,
    PolicyEnforcementMode,
    PolicyEvaluation,
    PolicyException,
)
from apps.rbac.engine import get_effective_permissions, has_permission
from apps.rbac.governance import (
    ActionAuthorizationTier,
    SOCTier,
    evaluate_action_authorization,
)
from apps.rbac.models import AuthorizationAuditLog, MembershipRole
from apps.rbac.services import (
    _record_denied_if_active_member,
    record_authorization_audit,
)
from apps.remediation.models import RemediationActionDefinition, RemediationExecution
from apps.services.models import Asset

# Fields that MUST NEVER be directly mutated through PATCH /governance/
_PROTECTED_GOVERNANCE_FIELDS: frozenset[str] = frozenset(
    {
        "soc_tier",
        "closure_verified_by",
        "closure_verified_at",
        "closure_verification_rationale",
        "organization",
        "organization_id",
        "status",
    }
)

# Allowed breach assessment status transitions (prevents silently clearing a notifiable determination)
_ALLOWED_BREACH_TRANSITIONS: dict[str, frozenset[str]] = {
    Incident.BreachAssessmentStatus.NOT_APPLICABLE: frozenset(
        {
            Incident.BreachAssessmentStatus.NOT_APPLICABLE,
            Incident.BreachAssessmentStatus.PENDING_ASSESSMENT,
            Incident.BreachAssessmentStatus.NON_NOTIFIABLE,
            Incident.BreachAssessmentStatus.NOTIFIABLE,
        }
    ),
    Incident.BreachAssessmentStatus.PENDING_ASSESSMENT: frozenset(
        {
            Incident.BreachAssessmentStatus.PENDING_ASSESSMENT,
            Incident.BreachAssessmentStatus.NON_NOTIFIABLE,
            Incident.BreachAssessmentStatus.NOTIFIABLE,
            Incident.BreachAssessmentStatus.NOT_APPLICABLE,
        }
    ),
    Incident.BreachAssessmentStatus.NON_NOTIFIABLE: frozenset(
        {
            Incident.BreachAssessmentStatus.NON_NOTIFIABLE,
            Incident.BreachAssessmentStatus.PENDING_ASSESSMENT,
            Incident.BreachAssessmentStatus.NOTIFIABLE,
        }
    ),
    Incident.BreachAssessmentStatus.NOTIFIABLE: frozenset(
        {
            Incident.BreachAssessmentStatus.NOTIFIABLE,
            Incident.BreachAssessmentStatus.NON_NOTIFIABLE,
        }
    ),
}

_SENSITIVE_CATEGORIES: frozenset[str] = frozenset(
    {
        Incident.Category.SECURITY,
        Incident.Category.PRIVACY,
        Incident.Category.COMPLIANCE,
        Incident.Category.HYBRID,
    }
)

_ALLOWED_ESCALATION_TARGETS: frozenset[str] = frozenset(
    {
        Incident.SOCTier.L1,
        Incident.SOCTier.L2,
        Incident.SOCTier.L3,
    }
)


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _get_incident_for_org(
    org: Organization,
    incident_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Incident:
    qs = Incident.objects.select_related(
        "organization",
        "service",
        "environment",
        "closure_verified_by",
        "resolved_by",
    ).filter(organization=org, pk=incident_id)
    if for_update:
        qs = qs.select_for_update()
    incident = qs.first()
    if incident is None:
        raise Http404("Incident not found.")
    return incident


def _require_scoped_incident_perm(
    *,
    actor: Any,
    organization: Organization,
    incident: Incident,
    permission_code: str,
    action_label: str,
    correlation_id: str = "",
) -> None:
    allowed = has_permission(
        actor,
        permission_code,
        organization,
        resource=incident.service,
        environment=incident.environment,
    )
    if not allowed:
        exc = PermissionDenied(
            detail=f"Missing required permission '{permission_code}'.",
            code="permission_denied",
        )
        _record_denied_if_active_member(
            organization=organization,
            actor=actor,
            action=action_label,
            target_type="incident",
            target_id=incident.id,
            exc=exc,
            correlation_id=correlation_id,
            extra_metadata={"permission_code": permission_code},
        )
        raise exc


def _raise_from_django_validation(exc: DjangoValidationError) -> None:
    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict) from exc
    raise ValidationError({"detail": exc.messages}) from exc


class IncidentEscalationHistorySerializer(serializers.ModelSerializer):
    """Read-only serializer for immutable SOC tier escalation history."""

    escalated_by_email = serializers.EmailField(source="escalated_by.email", read_only=True)

    class Meta:
        model = IncidentEscalationHistory
        fields = [
            "id",
            "organization",
            "incident",
            "from_soc_tier",
            "to_soc_tier",
            "reason",
            "escalated_by",
            "escalated_by_email",
            "escalated_at",
            "created_at",
        ]
        read_only_fields = fields


class IncidentGovernanceReadSerializer(serializers.ModelSerializer):
    """Read serializer exposing P1 SOC, CIA, risk, breach, and closure verification fields."""

    closure_verified_by_email = serializers.EmailField(
        source="closure_verified_by.email",
        read_only=True,
        allow_null=True,
    )
    resolved_by_email = serializers.EmailField(
        source="resolved_by.email",
        read_only=True,
        allow_null=True,
    )
    escalation_count = serializers.SerializerMethodField()
    requires_independent_closure_verification = serializers.SerializerMethodField()
    soc_tier_authority_note = serializers.SerializerMethodField()

    class Meta:
        model = Incident
        fields = [
            "id",
            "organization",
            "status",
            "priority",
            "severity",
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
            "resolved_by",
            "resolved_by_email",
            "breach_assessment_status",
            "applicable_regulatory_regime",
            "breach_awareness_at",
            "statutory_deadline_at",
            "escalation_count",
            "requires_independent_closure_verification",
            "soc_tier_authority_note",
            "updated_at",
        ]
        read_only_fields = fields

    def get_escalation_count(self, obj: Incident) -> int:
        return obj.escalation_history.count()

    def get_requires_independent_closure_verification(self, obj: Incident) -> bool:
        return (
            obj.priority == Incident.Priority.P1
            or obj.incident_category in _SENSITIVE_CATEGORIES
        )

    def get_soc_tier_authority_note(self, obj: Incident) -> str:
        return (
            "SOC responsibility tier (L1/L2/L3) denotes operational ownership and escalation "
            "only. It never automatically grants Action Authorization Tier 1-5 permissions."
        )


class IncidentGovernanceUpdateSerializer(serializers.Serializer):
    """Validated input for updating mutable P1 Incident Governance metadata."""

    incident_category = serializers.ChoiceField(
        choices=Incident.Category.choices,
        required=False,
    )
    secondary_categories = serializers.ListField(
        child=serializers.ChoiceField(choices=Incident.Category.choices),
        required=False,
        max_length=6,
    )
    assigned_team_name = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
    )
    confidentiality_impact = serializers.ChoiceField(
        choices=Incident.ImpactLevel.choices,
        required=False,
        allow_blank=True,
    )
    integrity_impact = serializers.ChoiceField(
        choices=Incident.ImpactLevel.choices,
        required=False,
        allow_blank=True,
    )
    availability_impact = serializers.ChoiceField(
        choices=Incident.ImpactLevel.choices,
        required=False,
        allow_blank=True,
    )
    business_impact_summary = serializers.CharField(
        max_length=4000,
        required=False,
        allow_blank=True,
    )
    affected_stakeholders = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
    )
    financial_impact_band = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
    )
    regulatory_scope_flags = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
        max_length=20,
    )
    threat_category = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
    )
    attack_vector = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
    )
    ioc_summary = serializers.CharField(
        max_length=4000,
        required=False,
        allow_blank=True,
    )
    likelihood_score = serializers.IntegerField(
        min_value=1,
        max_value=5,
        required=False,
        allow_null=True,
    )
    risk_score = serializers.IntegerField(
        min_value=1,
        max_value=25,
        required=False,
        allow_null=True,
    )
    breach_assessment_status = serializers.ChoiceField(
        choices=Incident.BreachAssessmentStatus.choices,
        required=False,
    )
    applicable_regulatory_regime = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
    )
    breach_awareness_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
    )
    statutory_deadline_at = serializers.DateTimeField(
        required=False,
        allow_null=True,
    )
    reason = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        default="",
    )


class IncidentEscalationCreateSerializer(serializers.Serializer):
    """Validated payload for escalating an Incident across SOC responsibility tiers."""

    to_soc_tier = serializers.ChoiceField(
        choices=[
            (Incident.SOCTier.L1, Incident.SOCTier.L1.label),
            (Incident.SOCTier.L2, Incident.SOCTier.L2.label),
            (Incident.SOCTier.L3, Incident.SOCTier.L3.label),
        ]
    )
    reason = serializers.CharField(min_length=3, max_length=2000)


class IncidentVerifyClosureSerializer(serializers.Serializer):
    """Validated payload for independent incident closure verification (SoD enforced)."""

    rationale = serializers.CharField(min_length=5, max_length=2000)


class IncidentGovernanceView(APIView):
    """Read or update P1 SOC/CIA/Risk/Breach governance fields for a single Incident."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Get P1 incident governance metadata",
        responses={200: IncidentGovernanceReadSerializer()},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.governance.view_denied",
            correlation_id=_corr_id(request),
        )
        if incident.breach_assessment_status != Incident.BreachAssessmentStatus.NOT_APPLICABLE:
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="incident.governance.viewed",
                target_type="incident",
                target_id=incident.id,
                correlation_id=_corr_id(request),
                metadata={
                    "incident_category": incident.incident_category,
                    "breach_assessment_status": incident.breach_assessment_status,
                },
            )
        return Response(
            IncidentGovernanceReadSerializer(incident).data,
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Update P1 incident governance metadata (excludes soc_tier and closure verification)",
        request=IncidentGovernanceUpdateSerializer,
        responses={200: IncidentGovernanceReadSerializer()},
    )
    def patch(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
            require_operational=True,
        )
        raw_keys = set(request.data.keys()) if isinstance(request.data, dict) else set()
        blocked_keys = sorted(raw_keys & _PROTECTED_GOVERNANCE_FIELDS)
        if blocked_keys:
            raise ValidationError(
                {
                    key: [
                        f"Field '{key}' cannot be modified directly via /governance/; "
                        "use its dedicated transition endpoint."
                    ]
                    for key in blocked_keys
                },
                code="protected_governance_field",
            )

        serializer = IncidentGovernanceUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        reason = (data.pop("reason", "") or "").strip()

        with transaction.atomic():
            incident = _get_incident_for_org(org, incident_id, for_update=True)
            _require_scoped_incident_perm(
                actor=request.user,
                organization=org,
                incident=incident,
                permission_code="incident.update",
                action_label="incident.governance.update_denied",
                correlation_id=_corr_id(request),
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Closed incidents are terminal and governance fields are immutable."]},
                    code="incident_closed_immutable",
                )

            if "breach_assessment_status" in data:
                new_breach_status = data["breach_assessment_status"]
                allowed_targets = _ALLOWED_BREACH_TRANSITIONS.get(
                    incident.breach_assessment_status,
                    frozenset(),
                )
                if new_breach_status not in allowed_targets:
                    raise ValidationError(
                        {
                            "breach_assessment_status": [
                                f"Invalid breach_assessment_status transition from "
                                f"'{incident.breach_assessment_status}' to '{new_breach_status}'."
                            ]
                        },
                        code="invalid_breach_transition",
                    )
                if (
                    incident.breach_assessment_status == Incident.BreachAssessmentStatus.NOTIFIABLE
                    and new_breach_status != Incident.BreachAssessmentStatus.NOTIFIABLE
                    and len(reason) < 5
                ):
                    raise ValidationError(
                        {
                            "reason": [
                                "Changing a notifiable breach determination requires a written reason (min 5 chars)."
                            ]
                        },
                        code="rationale_required",
                    )

            # Reject setting a statutory deadline on non-privacy/non-notifiable incidents
            effective_breach_status = data.get(
                "breach_assessment_status",
                incident.breach_assessment_status,
            )
            if (
                data.get("statutory_deadline_at") is not None
                and effective_breach_status != Incident.BreachAssessmentStatus.NOTIFIABLE
            ):
                raise ValidationError(
                    {
                        "statutory_deadline_at": [
                            "A statutory notification deadline can only be recorded when "
                            "breach_assessment_status is 'notifiable'."
                        ]
                    },
                    code="conditional_deadline_violation",
                )

            changed_fields: list[str] = []
            previous_snapshot: dict[str, Any] = {}
            new_snapshot: dict[str, Any] = {}
            for field_name, value in data.items():
                old_val = getattr(incident, field_name)
                if old_val != value:
                    previous_snapshot[field_name] = (
                        old_val.isoformat() if hasattr(old_val, "isoformat") else old_val
                    )
                    new_snapshot[field_name] = (
                        value.isoformat() if hasattr(value, "isoformat") else value
                    )
                    setattr(incident, field_name, value)
                    changed_fields.append(field_name)

            if changed_fields:
                try:
                    incident.save()
                except DjangoValidationError as exc:
                    _raise_from_django_validation(exc)

                actor_membership = OrganizationMembership.objects.filter(
                    organization=org,
                    user=request.user,
                    status=OrganizationMembership.Status.ACTIVE,
                ).first()

                IncidentTimelineEvent.objects.create(
                    organization=org,
                    incident=incident,
                    actor=request.user,
                    actor_membership=actor_membership,
                    event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                    summary=f"Incident governance updated: {', '.join(changed_fields)}"[:500],
                    metadata={
                        "changed_fields": changed_fields,
                        "reason": reason[:300] if reason else "",
                    },
                )
                record_authorization_audit(
                    organization=org,
                    actor=request.user,
                    action="incident.governance.updated",
                    target_type="incident",
                    target_id=incident.id,
                    correlation_id=_corr_id(request),
                    metadata={
                        "changed_fields": changed_fields,
                        "previous_state": previous_snapshot,
                        "new_state": new_snapshot,
                        "soc_tier_unchanged": True,
                        "action_tier_granted": False,
                    },
                )

        return Response(
            IncidentGovernanceReadSerializer(incident).data,
            status=status.HTTP_200_OK,
        )


class IncidentEscalationsView(APIView):
    """List immutable SOC escalation history or escalate an Incident across L1/L2/L3."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="List immutable SOC tier escalation history for an incident",
        responses={200: IncidentEscalationHistorySerializer(many=True)},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.escalations.view_denied",
            correlation_id=_corr_id(request),
        )
        qs = (
            IncidentEscalationHistory.objects.select_related("escalated_by")
            .filter(organization=org, incident=incident)
            .order_by("-escalated_at", "-created_at")
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        data = IncidentEscalationHistorySerializer(page, many=True).data
        return paginator.get_paginated_response(data)

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Escalate incident SOC responsibility tier (never grants Action Authorization Tiers)",
        request=IncidentEscalationCreateSerializer,
        responses={
            201: OpenApiResponse(description="Escalation recorded in immutable history."),
        },
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
            require_operational=True,
        )
        serializer = IncidentEscalationCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        to_tier = serializer.validated_data["to_soc_tier"]
        reason = serializer.validated_data["reason"].strip()

        if to_tier not in _ALLOWED_ESCALATION_TARGETS:
            raise ValidationError(
                {"to_soc_tier": ["Target SOC tier must be one of: l1, l2, l3."]},
                code="invalid_soc_tier",
            )

        with transaction.atomic():
            incident = _get_incident_for_org(org, incident_id, for_update=True)
            _require_scoped_incident_perm(
                actor=request.user,
                organization=org,
                incident=incident,
                permission_code="soc.escalate",
                action_label="incident.soc_escalate_denied",
                correlation_id=_corr_id(request),
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Closed incidents cannot be escalated."]},
                    code="incident_closed_immutable",
                )
            previous_tier = incident.soc_tier
            if previous_tier == to_tier:
                raise ValidationError(
                    {"to_soc_tier": [f"Incident is already assigned to SOC tier '{to_tier}'."]},
                    code="no_op_escalation",
                )

            now = timezone.now()
            incident.soc_tier = to_tier
            try:
                incident.save()
                history = IncidentEscalationHistory.objects.create(
                    organization=org,
                    incident=incident,
                    from_soc_tier=previous_tier,
                    to_soc_tier=to_tier,
                    reason=reason,
                    escalated_by=request.user,
                    escalated_at=now,
                )
            except DjangoValidationError as exc:
                _raise_from_django_validation(exc)

            actor_membership = OrganizationMembership.objects.filter(
                organization=org,
                user=request.user,
                status=OrganizationMembership.Status.ACTIVE,
            ).first()
            IncidentTimelineEvent.objects.create(
                organization=org,
                incident=incident,
                actor=request.user,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.ASSIGNMENT_CHANGED,
                summary=f"SOC tier escalated from {previous_tier} to {to_tier}."[:500],
                metadata={
                    "from_soc_tier": previous_tier,
                    "to_soc_tier": to_tier,
                    "escalation_id": str(history.id),
                    "action_tier_granted": False,
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="incident.soc_escalated",
                target_type="incident",
                target_id=incident.id,
                correlation_id=_corr_id(request),
                metadata={
                    "escalation_id": str(history.id),
                    "from_soc_tier": previous_tier,
                    "to_soc_tier": to_tier,
                    "action_tier_granted": False,
                },
            )

        return Response(
            {
                "escalation": IncidentEscalationHistorySerializer(history).data,
                "incident_governance": IncidentGovernanceReadSerializer(incident).data,
            },
            status=status.HTTP_201_CREATED,
        )


class IncidentVerifyClosureView(APIView):
    """Independently verify resolution/closure of an Incident with strict SoD enforcement."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Independently verify incident closure (enforces SoD for critical/sensitive incidents)",
        request=IncidentVerifyClosureSerializer,
        responses={200: IncidentGovernanceReadSerializer()},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
            require_operational=True,
        )
        serializer = IncidentVerifyClosureSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        rationale = serializer.validated_data["rationale"].strip()

        with transaction.atomic():
            incident = _get_incident_for_org(org, incident_id, for_update=True)
            _require_scoped_incident_perm(
                actor=request.user,
                organization=org,
                incident=incident,
                permission_code="incident.verify_closure",
                action_label="incident.verify_closure_denied",
                correlation_id=_corr_id(request),
            )
            if incident.status not in {Incident.Status.RESOLVED, Incident.Status.CLOSED}:
                raise ValidationError(
                    {"status": ["Only RESOLVED or CLOSED incidents can undergo closure verification."]},
                    code="invalid_incident_state_for_verification",
                )
            if incident.closure_verified_at is not None:
                raise ValidationError(
                    {"closure_verified_at": ["Incident closure has already been verified."]},
                    code="already_verified",
                )

            requires_sod = (
                incident.priority == Incident.Priority.P1
                or incident.incident_category in _SENSITIVE_CATEGORIES
            )
            if requires_sod and incident.resolved_by_id == request.user.id:
                exc = PermissionDenied(
                    detail=(
                        "Separation of duties violation: the user who resolved this "
                        "critical/sensitive incident cannot verify its closure."
                    ),
                    code="sod_violation",
                )
                _record_denied_if_active_member(
                    organization=org,
                    actor=request.user,
                    action="incident.verify_closure_sod_denied",
                    target_type="incident",
                    target_id=incident.id,
                    exc=exc,
                    correlation_id=_corr_id(request),
                    extra_metadata={
                        "priority": incident.priority,
                        "incident_category": incident.incident_category,
                    },
                )
                raise exc

            now = timezone.now()
            incident.closure_verified_at = now
            incident.closure_verified_by = request.user
            incident.closure_verification_rationale = rationale
            try:
                incident.save()
            except DjangoValidationError as exc:
                _raise_from_django_validation(exc)

            actor_membership = OrganizationMembership.objects.filter(
                organization=org,
                user=request.user,
                status=OrganizationMembership.Status.ACTIVE,
            ).first()
            IncidentTimelineEvent.objects.create(
                organization=org,
                incident=incident,
                actor=request.user,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                summary="Incident closure independently verified."[:500],
                metadata={
                    "verified_by_id": str(request.user.id),
                    "sod_required": requires_sod,
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="incident.closure_verified",
                target_type="incident",
                target_id=incident.id,
                correlation_id=_corr_id(request),
                metadata={
                    "sod_required": requires_sod,
                    "resolved_by_id": str(incident.resolved_by_id) if incident.resolved_by_id else None,
                    "verified_by_id": str(request.user.id),
                },
            )

        return Response(
            IncidentGovernanceReadSerializer(incident).data,
            status=status.HTTP_200_OK,
        )


_ACTION_TIER_LABELS: dict[int, str] = {
    int(ActionAuthorizationTier.RECOMMENDED): "Recommended Only",
    int(ActionAuthorizationTier.AUTO_AUTHORIZED): "Auto-Authorized",
    int(ActionAuthorizationTier.HUMAN_APPROVED): "Human-Approved",
    int(ActionAuthorizationTier.L3_ONLY): "L3-Only",
    int(ActionAuthorizationTier.PROHIBITED): "Prohibited",
}

_FORBIDDEN_AUTHORITY_KEYS: frozenset[str] = frozenset(
    {
        "role",
        "soc_tier",
        "action_tier",
        "organization",
        "organization_id",
        "approved",
        "approved_by",
        "is_org_owner",
        "is_platform_admin",
        "permissions",
        "actor_permissions",
    }
)

_SOC_RESPONSIBILITY_MATRIX: tuple[dict[str, str], ...] = (
    {
        "tier": SOCTier.L1.value,
        "label": "SOC L1 — Triage & First Response",
        "operational_responsibility": "Alert triage, initial categorization, impact notes, and escalation handoff.",
        "never_grants": "Never grants Action Tier 3/4 execution or mandatory regulatory bypass.",
    },
    {
        "tier": SOCTier.L2.value,
        "label": "SOC L2 — Investigation & Containment Coordination",
        "operational_responsibility": "Deep investigation, policy/evidence correlation, and remediation proposal coordination.",
        "never_grants": "Never grants Action Tier 4 L3-only execution or independent self-approval.",
    },
    {
        "tier": SOCTier.L3.value,
        "label": "SOC L3 — Incident Commander & Advanced Threat Response",
        "operational_responsibility": "Senior containment leadership, escalation oversight, and post-incident review.",
        "never_grants": "Never auto-grants Action Tier 4 execution ('action.tier.l3_execute' required) or Tier 5.",
    },
)

_FAIL_CLOSED_EVAL_STATUSES: frozenset[str] = frozenset(
    {
        PolicyEvaluation.EvaluationStatus.MATCHED,
        PolicyEvaluation.EvaluationStatus.INSUFFICIENT_DATA,
        PolicyEvaluation.EvaluationStatus.UNSUPPORTED,
        PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR,
    }
)


def _resolve_actor_soc_tier(membership: OrganizationMembership) -> str:
    """Derive actor SOC tier conservatively from active MembershipRole slugs (never client input)."""
    role_slugs = {
        s.lower()
        for s in MembershipRole.objects.filter(
            organization_membership=membership,
            role__is_active=True,
        ).values_list("role__slug", flat=True)
    }
    if any("l3" in slug for slug in role_slugs):
        return SOCTier.L3.value
    if any("l2" in slug for slug in role_slugs):
        return SOCTier.L2.value
    if any("l1" in slug for slug in role_slugs):
        return SOCTier.L1.value
    return SOCTier.UNASSIGNED.value


def _eval_to_three_state(evaluation: PolicyEvaluation) -> str:
    if evaluation.evaluation_status == PolicyEvaluation.EvaluationStatus.EVALUATION_ERROR:
        return ThreeStateResult.INSUFFICIENT_DATA.value
    return normalize_condition_state(evaluation.evaluation_status, evaluation.condition_result).value


class IncidentEvaluateActionAuthorizationSerializer(serializers.Serializer):
    """Validated non-privileged input for server-side action authorization evaluation."""

    action_definition_id = serializers.UUIDField()
    target_asset_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    policy_evaluation_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    exception_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    is_emergency = serializers.BooleanField(required=False, default=False)
    dry_run = serializers.BooleanField(required=False, default=True)


class IncidentSocAssessmentView(APIView):
    """Return read-only end-to-end SOC traceability, risk, policy, exception, and control state."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Get SOC traceability, risk assessment, 3-state policy controls, and sanitized evidence summary",
        responses={200: OpenApiResponse(description="Structured SOC assessment payload")},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.soc_assessment.view_denied",
            correlation_id=_corr_id(request),
        )

        now = timezone.now()
        actor_soc_tier = _resolve_actor_soc_tier(membership)
        effective_perms = get_effective_permissions(
            request.user,
            org,
            resource=incident.service,
            environment=incident.environment,
        )
        scoped_action_perms = [
            p for p in effective_perms if p.startswith("action.tier.") or p.startswith("remediation.")
        ]

        asset_links = list(
            IncidentAssetLink.objects.select_related("asset")
            .filter(organization=org, incident=incident)
            .order_by("created_at")[:50]
        )
        canonical_modules = sorted(
            {lk.asset.canonical_module for lk in asset_links if lk.asset.canonical_module}
        )

        eval_qs = PolicyEvaluation.objects.select_related("policy").filter(organization=org)
        if incident.service_id is not None:
            eval_qs = eval_qs.filter(service_id=incident.service_id)
        if incident.environment_id is not None:
            eval_qs = eval_qs.filter(environment_id=incident.environment_id)
        evaluations = list(eval_qs.order_by("-evaluated_at")[:25])

        # PolicyException is org/policy-scoped (no incident FK exists).
        exceptions = list(
            PolicyException.objects.select_related("policy")
            .filter(organization=org)
            .order_by("-created_at")[:25]
        )

        executions = list(
            RemediationExecution.objects.select_related(
                "action_definition", "target_asset", "requested_by", "approved_by"
            )
            .filter(organization=org, incident=incident)
            .order_by("-created_at")[:50]
        )

        technical_cases = list(
            TechnicalCase.objects.filter(organization=org, incident=incident)
            .order_by("-created_at")[:20]
        )
        # Never serialize shared_payload in governance summaries.
        evidence_shares = list(
            EvidenceShare.objects.filter(organization=org, incident=incident)
            .only("id", "version", "is_active", "content_digest", "approved_at")
            .order_by("-version")[:20]
        )

        requires_sod = (
            incident.priority == Incident.Priority.P1
            or incident.incident_category in _SENSITIVE_CATEGORIES
        )

        return Response(
            {
                "incident": IncidentGovernanceReadSerializer(incident).data,
                "soc_responsibility_matrix": list(_SOC_RESPONSIBILITY_MATRIX),
                "actor_context": {
                    "soc_tier": actor_soc_tier,
                    "effective_action_permissions": scoped_action_perms,
                },
                "linked_assets": [
                    {
                        "id": str(lk.id),
                        "asset_id": str(lk.asset_id),
                        "asset_name": lk.asset.name,
                        "asset_type": lk.asset.asset_type,
                        "canonical_module": lk.asset.canonical_module,
                        "impact_role": lk.impact_role,
                    }
                    for lk in asset_links
                ],
                "canonical_modules": canonical_modules,
                "policy_evaluations": [
                    {
                        "id": str(ev.id),
                        "policy_id": str(ev.policy_id),
                        "policy_name": ev.policy.name,
                        "policy_domain": ev.policy.domain,
                        "is_mandatory": ev.policy.is_mandatory,
                        "source_verified": ev.policy.source_verified,
                        "enforcement_mode": ev.policy.enforcement_mode,
                        "evaluation_status": ev.evaluation_status,
                        "three_state": _eval_to_three_state(ev),
                        "evaluated_at": ev.evaluated_at.isoformat(),
                    }
                    for ev in evaluations
                ],
                "policy_exceptions": [
                    {
                        "id": str(exc.id),
                        "policy_id": str(exc.policy_id),
                        "policy_name": exc.policy.name,
                        "policy_domain": exc.policy.domain,
                        "policy_is_mandatory": exc.policy.is_mandatory,
                        "status": exc.status,
                        "expires_at": exc.expires_at.isoformat(),
                        "is_expired": (
                            exc.status == PolicyException.Status.EXPIRED or exc.expires_at <= now
                        ),
                        "mandatory_override_blocked": (
                            exc.policy.domain == PolicyDomain.REGULATORY
                            and exc.policy.is_mandatory
                        ),
                        "compensating_controls": exc.compensating_controls,
                    }
                    for exc in exceptions
                ],
                "controlled_actions": [
                    {
                        "id": str(ex.id),
                        "action_definition_id": str(ex.action_definition_id),
                        "action_code": ex.action_definition.code,
                        "action_name": ex.action_definition.name,
                        "action_tier": int(ex.action_tier_snapshot),
                        "action_tier_label": _ACTION_TIER_LABELS.get(
                            int(ex.action_tier_snapshot), "Unknown"
                        ),
                        "actor_soc_tier_snapshot": ex.actor_soc_tier_snapshot,
                        "status": ex.status,
                        "is_dry_run": ex.is_dry_run,
                        "is_executed": ex.status == RemediationExecution.Status.EXECUTED_LIVE,
                        "is_simulated": ex.status == RemediationExecution.Status.DRY_RUN_COMPLETED,
                        "authorization_reason_code": ex.authorization_reason_code,
                        "requested_by_email": ex.requested_by.email,
                        "approved_by_email": ex.approved_by.email if ex.approved_by_id else None,
                    }
                    for ex in executions
                ],
                "collaboration_evidence": {
                    "technical_case_count": TechnicalCase.objects.filter(
                        organization=org, incident=incident
                    ).count(),
                    "technical_cases": [
                        {
                            "id": str(tc.id),
                            "title": tc.title,
                            "status": tc.status,
                            "nda_required": tc.nda_required,
                            "sanitization_approved_at": (
                                tc.sanitization_approved_at.isoformat()
                                if tc.sanitization_approved_at
                                else None
                            ),
                            "sanitized_artifact_sha256": tc.sanitized_artifact_sha256,
                        }
                        for tc in technical_cases
                    ],
                    "evidence_share_count": EvidenceShare.objects.filter(
                        organization=org, incident=incident
                    ).count(),
                    "evidence_shares": [
                        {
                            "id": str(es.id),
                            "version": es.version,
                            "is_active": es.is_active,
                            "content_digest": es.content_digest,
                            "approved_at": es.approved_at.isoformat(),
                        }
                        for es in evidence_shares
                    ],
                },
                "escalation_count": incident.escalation_history.count(),
                "executed_action_count": sum(
                    1
                    for ex in executions
                    if ex.status == RemediationExecution.Status.EXECUTED_LIVE
                ),
                "closure_verification": {
                    "required_sod": requires_sod,
                    "verified": incident.closure_verified_at is not None,
                    "verified_by_email": (
                        incident.closure_verified_by.email
                        if incident.closure_verified_by_id
                        else None
                    ),
                    "verified_at": (
                        incident.closure_verified_at.isoformat()
                        if incident.closure_verified_at
                        else None
                    ),
                    "rationale": incident.closure_verification_rationale,
                },
                "invariants": {
                    "soc_tier_grants_action_tier": False,
                    "tier_5_always_prohibited": True,
                    "mandatory_regulatory_bypassable": False,
                    "simulated_is_executed": False,
                },
            },
            status=status.HTTP_200_OK,
        )


class IncidentEvaluateActionAuthorizationView(APIView):
    """Evaluate action authorization server-side without ever executing infrastructure actions."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Evaluate action authorization decision trace (read-only; never executes)",
        request=IncidentEvaluateActionAuthorizationSerializer,
        responses={200: OpenApiResponse(description="Explainable authorization decision trace")},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        if isinstance(request.data, dict):
            forged = sorted(_FORBIDDEN_AUTHORITY_KEYS.intersection(request.data.keys()))
            if forged:
                raise ValidationError(
                    {
                        key: [
                            f"Authority field '{key}' cannot be supplied by the client; "
                            "authorization is derived strictly server-side."
                        ]
                        for key in forged
                    },
                    code="client_supplied_authority_rejected",
                )

        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.action_authorization.denied",
            correlation_id=_corr_id(request),
        )

        serializer = IncidentEvaluateActionAuthorizationSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        action_def = RemediationActionDefinition.objects.filter(
            organization=org,
            pk=data["action_definition_id"],
        ).first()
        if action_def is None:
            raise Http404("Remediation action definition not found.")

        target_asset = None
        if data["target_asset_id"] is not None:
            target_asset = Asset.objects.filter(
                organization=org,
                pk=data["target_asset_id"],
            ).first()
            if target_asset is None:
                raise ValidationError({"target_asset_id": ["Asset not found in this organization."]})

        policy_eval = None
        policy_state: str | None = None
        violates_mandatory_regulatory = False
        if data["policy_evaluation_id"] is not None:
            policy_eval = (
                PolicyEvaluation.objects.select_related("policy")
                .filter(organization=org, pk=data["policy_evaluation_id"])
                .first()
            )
            if policy_eval is None:
                raise ValidationError(
                    {"policy_evaluation_id": ["PolicyEvaluation not found in this organization."]}
                )
            policy_state = _eval_to_three_state(policy_eval)
            pol = policy_eval.policy
            if (
                pol.domain == PolicyDomain.REGULATORY
                and pol.is_mandatory
                and pol.enforcement_mode == PolicyEnforcementMode.ENFORCE_BLOCK
                and policy_eval.evaluation_status in _FAIL_CLOSED_EVAL_STATUSES
            ):
                violates_mandatory_regulatory = True

        now = timezone.now()
        exception_check: dict[str, Any] | None = None
        if data["exception_id"] is not None:
            exc = (
                PolicyException.objects.select_related("policy")
                .filter(organization=org, pk=data["exception_id"])
                .first()
            )
            if exc is None:
                exception_check = {"status": "rejected_not_found", "valid": False}
            elif exc.policy.domain == PolicyDomain.REGULATORY and exc.policy.is_mandatory:
                exception_check = {
                    "id": str(exc.id),
                    "status": "rejected_mandatory_regulatory",
                    "valid": False,
                }
            elif policy_eval is not None and exc.policy_id != policy_eval.policy_id:
                exception_check = {
                    "id": str(exc.id),
                    "status": "rejected_policy_mismatch",
                    "valid": False,
                }
            elif exc.status != PolicyException.Status.APPROVED:
                exception_check = {
                    "id": str(exc.id),
                    "status": "rejected_unapproved",
                    "valid": False,
                }
            elif exc.expires_at <= now:
                exception_check = {
                    "id": str(exc.id),
                    "status": "rejected_expired",
                    "valid": False,
                }
            else:
                exception_check = {
                    "id": str(exc.id),
                    "status": "applied",
                    "valid": True,
                }

        actor_soc_tier = _resolve_actor_soc_tier(membership)
        actor_permissions = frozenset(
            get_effective_permissions(
                request.user,
                org,
                resource=incident.service,
                environment=incident.environment,
            )
        )
        is_emergency = bool(data["is_emergency"])
        dry_run = bool(data["dry_run"])

        decision = evaluate_action_authorization(
            action_tier=int(action_def.action_tier),
            actor_soc_tier=actor_soc_tier,
            actor_permissions=actor_permissions,
            actor_id=request.user.id,
            requester_id=request.user.id,
            has_explicit_approval=False,
            approver_id=None,
            is_within_policy_scope=bool(policy_eval is not None or action_def.is_enabled),
            policy_allows_auto_execution=False,
            is_emergency=is_emergency,
            violates_mandatory_regulatory=violates_mandatory_regulatory,
            is_platform_admin=bool(
                getattr(request.user, "is_superuser", False)
                or getattr(request.user, "is_staff", False)
            ),
            is_org_owner=bool(membership.is_owner),
        )

        outcome = (
            AuthorizationAuditLog.Outcome.SUCCESS
            if decision.allowed
            else AuthorizationAuditLog.Outcome.DENIED
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="incident.action_authorization.evaluated",
            target_type="incident",
            target_id=incident.id,
            outcome=outcome,
            correlation_id=_corr_id(request),
            metadata={
                "action_definition_id": str(action_def.id),
                "action_tier": int(decision.tier),
                "actor_soc_tier": actor_soc_tier,
                "reason_code": decision.reason_code,
                "violates_mandatory_regulatory": violates_mandatory_regulatory,
                "is_emergency": is_emergency,
                "executed": False,
            },
        )

        return Response(
            {
                "decision_allowed": decision.allowed,
                "reason_code": decision.reason_code,
                "message": decision.message,
                "action_definition_id": str(action_def.id),
                "action_code": action_def.code,
                "action_tier": int(decision.tier),
                "action_tier_label": _ACTION_TIER_LABELS.get(int(decision.tier), "Unknown"),
                "target_asset_id": str(target_asset.id) if target_asset is not None else None,
                "actor_soc_tier": actor_soc_tier,
                "requires_human_approval": decision.requires_human_approval,
                "requires_l3_tier": decision.requires_l3_tier,
                "requires_sod": decision.requires_sod,
                "violates_mandatory_regulatory": violates_mandatory_regulatory,
                "emergency_requested": is_emergency,
                "emergency_override_blocked": bool(
                    is_emergency
                    and (
                        violates_mandatory_regulatory
                        or int(decision.tier) == int(ActionAuthorizationTier.PROHIBITED)
                    )
                ),
                "policy_state": policy_state,
                "exception_check": exception_check,
                "dry_run": dry_run,
                "is_simulated": dry_run,
                "executed": False,
            },
            status=status.HTTP_200_OK,
        )

