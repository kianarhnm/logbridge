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
- GET        incidents/<uuid:incident_id>/soc-workflow/
- POST       incidents/<uuid:incident_id>/escalations/acknowledge/
- POST       incidents/<uuid:incident_id>/actions/<uuid:execution_id>/assess/
- POST       incidents/<uuid:incident_id>/actions/<uuid:execution_id>/verify/
"""

from __future__ import annotations

import uuid
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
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
from apps.compliance.models import (
    Control,
    OrganizationControlApplicability,
    PersonalDataBreachRecord,
    RegulatorySource,
)
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import (
    Incident,
    IncidentAssetLink,
    IncidentEscalationHistory,
    IncidentEvidenceItem,
    IncidentTimelineEvent,
)
from apps.incidents.soc_operations import (
    assess_action_risk,
    assess_incident_risk,
    build_gdpr_assessment_breakdown,
    evaluate_closure_readiness,
    evaluate_soc_workflow,
    map_execution_to_lifecycle_state,
)
from apps.organizations.models import Organization, OrganizationMembership
from apps.organizations.tenancy import resolve_organization_for_user
from apps.policies.governance import (
    ThreeStateResult,
    evaluate_incident_policy_obligations,
    normalize_condition_state,
)
from apps.policies.models import (
    OperationalPolicy,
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
from apps.services.models import Asset, ServiceDependency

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
                                "Invalid breach_assessment_status transition from "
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


def _validate_policy_eval_scope(policy_eval: PolicyEvaluation, incident: Incident) -> None:
    """Reject cross-service or cross-environment PolicyEvaluation mismatches."""
    if policy_eval.service_id is not None and policy_eval.service_id != incident.service_id:
        raise ValidationError(
            {
                "policy_evaluation_id": [
                    "PolicyEvaluation service scope does not match this incident's service."
                ]
            },
            code="policy_evaluation_scope_mismatch",
        )
    if (
        policy_eval.environment_id is not None
        and policy_eval.environment_id != incident.environment_id
    ):
        raise ValidationError(
            {
                "policy_evaluation_id": [
                    "PolicyEvaluation environment scope does not match this incident's environment."
                ]
            },
            code="policy_evaluation_scope_mismatch",
        )


def _evaluate_policy_block(policy_eval: PolicyEvaluation | None) -> tuple[str | None, bool, bool]:
    """Return (three_state, violates_mandatory_regulatory, unverified_mandatory_regulatory).

    Unverified mandatory regulatory policies always fail closed.
    """
    if policy_eval is None:
        return None, False, False
    policy_state = _eval_to_three_state(policy_eval)
    pol = policy_eval.policy
    if pol.domain == PolicyDomain.REGULATORY and pol.is_mandatory:
        if not pol.source_verified:
            return policy_state, True, True
        if (
            pol.enforcement_mode == PolicyEnforcementMode.ENFORCE_BLOCK
            and policy_eval.evaluation_status in _FAIL_CLOSED_EVAL_STATUSES
        ):
            return policy_state, True, False
    return policy_state, False, False


def _resolve_policy_control_mapping(
    org: Organization,
    policy: OperationalPolicy,
    *,
    cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Map an OperationalPolicy.source_reference to tenant-scoped Control/RegulatorySource/SoA records.

    Fails closed when a linked RegulatorySource is not verified, even if policy.source_verified is stale.
    """
    ref = (policy.source_reference or "").strip()
    cache_key = f"{policy.id}:{ref}"
    if cache is not None and cache_key in cache:
        return cache[cache_key]

    result: dict[str, Any] = {
        "framework_code": None,
        "framework_name": "Organization Policy",
        "requirement_ref": ref or None,
        "control_code": None,
        "control_title": None,
        "control_applicable": True,
        "control_not_applicable_justification": "",
        "regulatory_source_verified": bool(policy.source_verified),
        "regulatory_source_id": None,
    }
    if ref:
        reg_source = (
            RegulatorySource.objects.select_related("framework")
            .filter(organization=org)
            .exclude(verification_status=RegulatorySource.VerificationStatus.SUPERSEDED)
            .filter(Q(source_reference=ref) | Q(exact_clause=ref) | Q(document_identifier=ref))
            .order_by("-created_at")
            .first()
        )
        control = None
        if reg_source is not None:
            result["regulatory_source_id"] = str(reg_source.id)
            result["regulatory_source_verified"] = bool(
                policy.source_verified
                and reg_source.verification_status == RegulatorySource.VerificationStatus.VERIFIED
            )
            if reg_source.framework is not None:
                result["framework_code"] = reg_source.framework.code
                result["framework_name"] = reg_source.framework.name
            control = (
                Control.objects.select_related("framework")
                .filter(regulatory_source=reg_source)
                .order_by("control_code")
                .first()
            )
        if control is None:
            control = (
                Control.objects.select_related("framework", "regulatory_source")
                .filter(Q(regulatory_source__organization=org) | Q(regulatory_source__isnull=True))
                .filter(control_code__iexact=ref)
                .order_by("control_code")
                .first()
            )
            if control is not None and control.regulatory_source is not None:
                result["regulatory_source_id"] = str(control.regulatory_source.id)
                result["regulatory_source_verified"] = bool(
                    policy.source_verified
                    and control.regulatory_source.verification_status
                    == RegulatorySource.VerificationStatus.VERIFIED
                )
        if control is not None:
            result["control_code"] = control.control_code
            result["control_title"] = control.title
            if control.framework is not None and result["framework_code"] is None:
                result["framework_code"] = control.framework.code
                result["framework_name"] = control.framework.name
            soa = (
                OrganizationControlApplicability.objects.filter(organization=org, control=control)
                .first()
            )
            if soa is not None:
                result["control_applicable"] = bool(soa.is_applicable)
                result["control_not_applicable_justification"] = soa.justification or ""

    if cache is not None:
        cache[cache_key] = result
    return result


def _load_verified_execution_map(org: Organization, incident: Incident) -> dict[str, dict[str, Any]]:
    """Read authoritative append-only action verification events for an incident."""
    events = (
        IncidentTimelineEvent.objects.select_related("actor")
        .filter(
            organization=org,
            incident=incident,
            event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
            metadata__event_kind="remediation_action_verified",
        )
        .order_by("occurred_at", "created_at")
    )
    verified_map: dict[str, dict[str, Any]] = {}
    for ev in events:
        meta = ev.metadata if isinstance(ev.metadata, dict) else {}
        exec_id = meta.get("execution_id")
        if exec_id:
            verified_map[str(exec_id)] = {
                "verified": True,
                "timeline_event_id": str(ev.id),
                "verified_by_id": meta.get("verifier_id") or (str(ev.actor_id) if ev.actor_id else None),
                "verified_by_email": meta.get("verifier_email") or (ev.actor.email if ev.actor_id else None),
                "verified_at": meta.get("verified_at") or ev.occurred_at.isoformat(),
                "evidence_reference": meta.get("evidence_reference", ""),
                "rationale": meta.get("rationale", ""),
            }
    return verified_map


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
            .filter(organization=org, incident=incident, asset__organization=org)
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
            _validate_policy_eval_scope(policy_eval, incident)

        policy_state, violates_mandatory_regulatory, unverified_mandatory_regulatory = (
            _evaluate_policy_block(policy_eval)
        )
        evidence_count = (
            IncidentEvidenceItem.objects.filter(organization=org, incident=incident).count()
            + EvidenceShare.objects.filter(organization=org, incident=incident).count()
        )
        actor_soc_tier = _resolve_actor_soc_tier(membership)
        is_emergency = bool(data["is_emergency"])
        dry_run = bool(data["dry_run"])

        obligation_payload: dict[str, Any] | None = None
        if policy_eval is not None:
            control_map = _resolve_policy_control_mapping(org, policy_eval.policy)
            obligation_eval = evaluate_incident_policy_obligations(
                framework_code=control_map["framework_code"],
                requirement_ref=control_map["requirement_ref"],
                control_code=control_map["control_code"],
                control_applicable=control_map["control_applicable"],
                control_not_applicable_justification=control_map["control_not_applicable_justification"],
                policy_id=str(policy_eval.policy_id),
                policy_domain=policy_eval.policy.domain,
                is_mandatory=bool(policy_eval.policy.is_mandatory),
                regulatory_source_verified=control_map["regulatory_source_verified"],
                enforcement_mode=policy_eval.policy.enforcement_mode,
                policy_condition_state=policy_state or ThreeStateResult.INSUFFICIENT_DATA.value,
                incident_id=str(incident.id),
                incident_category=incident.incident_category,
                incident_priority=getattr(incident, "priority", "") or incident.severity,
                incident_service_id=str(incident.service_id) if incident.service_id else None,
                incident_environment_id=str(incident.environment_id) if incident.environment_id else None,
                policy_service_id=str(policy_eval.service_id) if policy_eval.service_id else None,
                policy_environment_id=str(policy_eval.environment_id) if policy_eval.environment_id else None,
                target_asset_id=str(target_asset.id) if target_asset is not None else None,
                target_asset_service_id=(
                    str(target_asset.service_id)
                    if target_asset is not None and target_asset.service_id is not None
                    else None
                ),
                target_asset_environment_id=(
                    str(target_asset.environment_id)
                    if target_asset is not None and target_asset.environment_id is not None
                    else None
                ),
                target_scope_type=action_def.target_scope_type,
                soc_tier=actor_soc_tier,
                action_code=action_def.code,
                action_tier=int(action_def.action_tier),
                is_destructive=bool(action_def.is_destructive),
                has_rollback_procedure=bool((action_def.rollback_procedure or "").strip()),
                has_independent_approval=False,
                requester_id=str(request.user.id),
                approver_id=None,
                evidence_count=evidence_count,
                is_emergency=is_emergency,
                audit_reference=_corr_id(request),
            )
            if "mandatory_regulatory_source_unverified" in obligation_eval.blockers:
                unverified_mandatory_regulatory = True
                violates_mandatory_regulatory = True
            elif "mandatory_regulatory_not_met" in obligation_eval.blockers:
                violates_mandatory_regulatory = True
            obligation_payload = {
                "decision": obligation_eval.decision,
                "compliance_state": obligation_eval.compliance_state.value,
                "fail_closed": obligation_eval.fail_closed,
                "emergency_override_blocked": obligation_eval.emergency_override_blocked,
                "blockers": list(obligation_eval.blockers),
                "traceability_chain": obligation_eval.traceability_chain,
                "rationale": obligation_eval.rationale,
            }

        has_required_target = (
            action_def.target_scope_type != "asset" or target_asset is not None
        )
        is_within_policy_scope = bool(
            has_required_target
            and policy_eval is not None
            and policy_state == ThreeStateResult.MET.value
        )
        if target_asset is not None and (
            (target_asset.service_id is not None and target_asset.service_id != incident.service_id)
            or (
                target_asset.environment_id is not None
                and target_asset.environment_id != incident.environment_id
            )
        ):
            is_within_policy_scope = False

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

        actor_permissions = frozenset(
            get_effective_permissions(
                request.user,
                org,
                resource=incident.service,
                environment=incident.environment,
            )
        )

        decision = evaluate_action_authorization(
            action_tier=int(action_def.action_tier),
            actor_soc_tier=actor_soc_tier,
            actor_permissions=actor_permissions,
            actor_id=request.user.id,
            requester_id=request.user.id,
            has_explicit_approval=False,
            approver_id=None,
            is_within_policy_scope=is_within_policy_scope,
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
                "policy_obligation_decision": (
                    obligation_payload["decision"] if obligation_payload is not None else None
                ),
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
                "unverified_mandatory_regulatory": unverified_mandatory_regulatory,
                "is_within_policy_scope": is_within_policy_scope,
                "target_scope_type": action_def.target_scope_type,
                "has_rollback_procedure": bool((action_def.rollback_procedure or "").strip()),
                "live_connector_enabled": bool(action_def.live_connector_enabled),
                "emergency_requested": is_emergency,
                "emergency_override_blocked": bool(
                    is_emergency
                    and (
                        violates_mandatory_regulatory
                        or int(decision.tier) == int(ActionAuthorizationTier.PROHIBITED)
                        or (
                            obligation_payload is not None
                            and obligation_payload["emergency_override_blocked"]
                        )
                    )
                ),
                "policy_state": policy_state,
                "policy_obligation_evaluation": obligation_payload,
                "exception_check": exception_check,
                "dry_run": dry_run,
                "is_simulated": dry_run,
                "executed": False,
            },
            status=status.HTTP_200_OK,
        )


class IncidentEscalationAcknowledgeSerializer(serializers.Serializer):
    """Validated input for acknowledging a SOC escalation handoff."""

    escalation_id = serializers.UUIDField()
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class IncidentSocWorkflowView(APIView):
    """Return full 14-stage SOC operational workflow, risk separation, GDPR breakdown, and 7-gate closure readiness."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Get 14-stage SOC workflow, action lifecycle states, GDPR breakdown, and 7-gate closure readiness",
        responses={200: OpenApiResponse(description="Complete SOC operational workflow state")},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.soc_workflow.view_denied",
            correlation_id=_corr_id(request),
        )

        asset_count = IncidentAssetLink.objects.filter(organization=org, incident=incident).count()
        technical_case_count = TechnicalCase.objects.filter(organization=org, incident=incident).count()
        evidence_count = (
            IncidentEvidenceItem.objects.filter(organization=org, incident=incident).count()
            + EvidenceShare.objects.filter(organization=org, incident=incident).count()
        )
        escalation_count = incident.escalation_history.count()
        acknowledged_ids = set(
            IncidentTimelineEvent.objects.filter(
                organization=org,
                incident=incident,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                metadata__event_kind="soc_escalation_acknowledged",
            ).values_list("metadata__escalation_id", flat=True)
        )
        acknowledged_ids.discard(None)

        eval_qs = PolicyEvaluation.objects.select_related("policy").filter(organization=org)
        if incident.service_id is not None:
            eval_qs = eval_qs.filter(Q(service_id=incident.service_id) | Q(service_id__isnull=True))
        else:
            eval_qs = eval_qs.filter(service_id__isnull=True)
        if incident.environment_id is not None:
            eval_qs = eval_qs.filter(
                Q(environment_id=incident.environment_id) | Q(environment_id__isnull=True)
            )
        else:
            eval_qs = eval_qs.filter(environment_id__isnull=True)
        eval_qs = eval_qs.order_by("-evaluated_at", "-created_at")
        evaluations = list(eval_qs[:50])
        policy_evaluation_count = 0
        unresolved_mandatory = 0
        for ev in eval_qs.iterator(chunk_size=100):
            policy_evaluation_count += 1
            if ev.policy.is_mandatory and _eval_to_three_state(ev) in {
                ThreeStateResult.NOT_MET.value,
                ThreeStateResult.INSUFFICIENT_DATA.value,
            }:
                unresolved_mandatory += 1

        exec_base_qs = RemediationExecution.objects.filter(organization=org, incident=incident)
        pending_approvals = exec_base_qs.filter(
            status=RemediationExecution.Status.PENDING_APPROVAL
        ).count()
        pending_rollbacks = exec_base_qs.filter(
            status=RemediationExecution.Status.FAILED,
            action_definition__is_destructive=True,
        ).count()
        executions = list(
            exec_base_qs.select_related("action_definition", "requested_by", "approved_by")
            .order_by("-created_at")[:50]
        )
        verified_map = _load_verified_execution_map(org, incident)
        action_lifecycles: list[dict[str, Any]] = []
        has_approved_action = False
        has_live_execution = False
        for ex in executions:
            has_indep_approval = bool(
                ex.approved_by_id is not None and ex.approved_by_id != ex.requested_by_id
            )
            verification_info = verified_map.get(str(ex.id))
            is_action_verified = bool(verification_info and verification_info.get("verified"))
            rollback_req = ex.status == RemediationExecution.Status.FAILED and ex.action_definition.is_destructive
            mapped = map_execution_to_lifecycle_state(
                status=ex.status,
                action_tier=int(ex.action_tier_snapshot),
                is_dry_run=ex.is_dry_run,
                has_independent_approval=has_indep_approval,
                rollback_required=rollback_req,
                verified=is_action_verified,
                closed=incident.status == Incident.Status.CLOSED,
            )
            if has_indep_approval:
                has_approved_action = True
            if mapped["is_executed"]:
                has_live_execution = True
            action_lifecycles.append(
                {
                    "id": str(ex.id),
                    "action_code": ex.action_definition.code,
                    "action_name": ex.action_definition.name,
                    "action_tier": int(ex.action_tier_snapshot),
                    "action_tier_label": _ACTION_TIER_LABELS.get(int(ex.action_tier_snapshot), "Unknown"),
                    "raw_status": ex.status,
                    "verification": verification_info,
                    **mapped,
                }
            )

        breach_record = (
            PersonalDataBreachRecord.objects.filter(organization=org, incident=incident)
            .order_by("-created_at")
            .first()
        )
        gdpr_breakdown = build_gdpr_assessment_breakdown(
            incident_category=incident.incident_category,
            breach_assessment_status=incident.breach_assessment_status,
            applicable_regulatory_regime=incident.applicable_regulatory_regime,
            breach_awareness_at=(
                incident.breach_awareness_at.isoformat() if incident.breach_awareness_at else None
            ),
            statutory_deadline_at=(
                incident.statutory_deadline_at.isoformat() if incident.statutory_deadline_at else None
            ),
            breach_record_present=breach_record is not None,
            supervisory_notice_status=breach_record.supervisory_notice_status if breach_record else None,
            art34_data_subject_notice_status=(
                breach_record.art34_data_subject_notice_status if breach_record else None
            ),
        )

        has_dependency_data = False
        downstream_impacted_count = 0
        if incident.service_id is not None:
            dep_base = ServiceDependency.objects.filter(
                organization=org,
                status=ServiceDependency.Status.ACTIVE,
                source_service__organization=org,
                target_service__organization=org,
            )
            downstream_impacted_count = dep_base.filter(target_service_id=incident.service_id).count()
            has_dependency_data = (
                downstream_impacted_count > 0
                or dep_base.filter(source_service_id=incident.service_id).exists()
            )

        incident_risk = assess_incident_risk(
            severity=incident.severity,
            incident_category=incident.incident_category,
            confidentiality_impact=incident.confidentiality_impact,
            integrity_impact=incident.integrity_impact,
            availability_impact=incident.availability_impact,
            likelihood_score=incident.likelihood_score,
            linked_asset_count=asset_count,
            has_dependency_data=has_dependency_data,
            downstream_impacted_count=downstream_impacted_count,
            mandatory_policy_issues=unresolved_mandatory,
            evidence_count=evidence_count,
            breach_assessment_status=incident.breach_assessment_status,
        )

        closure_readiness = evaluate_closure_readiness(
            incident_status=incident.status,
            resolution_recorded=bool((incident.resolution_summary or "").strip()),
            evidence_count=evidence_count,
            pending_approval_count=pending_approvals,
            policy_evaluation_count=policy_evaluation_count,
            unresolved_mandatory_control_count=unresolved_mandatory,
            closure_verified=incident.closure_verified_at is not None,
            pending_rollback_count=pending_rollbacks,
        )

        workflow = evaluate_soc_workflow(
            incident_status=incident.status,
            incident_category=incident.incident_category,
            soc_tier=incident.soc_tier,
            has_assignee=incident.assigned_to_id is not None,
            assigned_team_name=incident.assigned_team_name,
            has_risk_inputs=incident_risk["risk_level"] != "INSUFFICIENT_DATA",
            linked_asset_count=asset_count,
            technical_case_count=technical_case_count,
            policy_evaluation_count=policy_evaluation_count,
            action_states=[a["lifecycle_state"] for a in action_lifecycles],
            has_approved_action=has_approved_action,
            has_live_execution=has_live_execution,
            evidence_count=evidence_count,
            escalation_count=escalation_count,
            acknowledged_escalation_count=len(acknowledged_ids),
            closure_readiness=closure_readiness,
        )

        mapping_cache: dict[str, dict[str, Any]] = {}
        policy_traceability = []
        for ev in evaluations[:20]:
            cmap = _resolve_policy_control_mapping(org, ev.policy, cache=mapping_cache)
            policy_traceability.append(
                {
                    "framework": cmap["framework_name"],
                    "framework_code": cmap["framework_code"] or "UNMAPPED",
                    "requirement": cmap["requirement_ref"] or "Unmapped / internal control",
                    "control": cmap["control_title"] or ev.policy.name,
                    "control_code": cmap["control_code"] or "UNMAPPED",
                    "control_applicable": cmap["control_applicable"],
                    "source_verified": cmap["regulatory_source_verified"],
                    "policy_id": str(ev.policy_id),
                    "policy_domain": ev.policy.domain,
                    "is_mandatory": ev.policy.is_mandatory,
                    "incident_id": str(incident.id),
                    "three_state": _eval_to_three_state(ev),
                    "evaluated_at": ev.evaluated_at.isoformat(),
                }
            )

        return Response(
            {
                "incident_id": str(incident.id),
                "workflow": workflow,
                "incident_risk": incident_risk,
                "action_lifecycle": action_lifecycles,
                "policy_traceability": policy_traceability,
                "gdpr_assessment": gdpr_breakdown,
                "closure_readiness": closure_readiness,
            },
            status=status.HTTP_200_OK,
        )


class IncidentEscalationAcknowledgeView(APIView):
    """Record explicit SOC escalation acknowledgement without altering Action Authorization Tiers."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Acknowledge a SOC escalation record (immutable timeline + audit log)",
        request=IncidentEscalationAcknowledgeSerializer,
        responses={200: OpenApiResponse(description="Escalation acknowledgement recorded")},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
            require_operational=True,
        )
        serializer = IncidentEscalationAcknowledgeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        escalation_id = serializer.validated_data["escalation_id"]
        notes = serializer.validated_data["notes"].strip()

        with transaction.atomic():
            incident = _get_incident_for_org(org, incident_id, for_update=True)
            _require_scoped_incident_perm(
                actor=request.user,
                organization=org,
                incident=incident,
                permission_code="soc.escalate",
                action_label="incident.soc_escalation_ack_denied",
                correlation_id=_corr_id(request),
            )
            if incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Closed incidents are terminal and escalations cannot be acknowledged."]},
                    code="incident_closed_immutable",
                )
            esc = IncidentEscalationHistory.objects.filter(
                organization=org,
                incident=incident,
                pk=escalation_id,
            ).first()
            if esc is None:
                raise Http404("Escalation record not found for this incident.")

            already_ack = IncidentTimelineEvent.objects.filter(
                organization=org,
                incident=incident,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                metadata__event_kind="soc_escalation_acknowledged",
                metadata__escalation_id=str(esc.id),
            ).exists()
            if already_ack:
                raise ValidationError(
                    {"escalation_id": ["This escalation has already been acknowledged."]},
                    code="already_acknowledged",
                )

            now = timezone.now()
            actor_membership = OrganizationMembership.objects.filter(
                organization=org,
                user=request.user,
                status=OrganizationMembership.Status.ACTIVE,
            ).first()
            event = IncidentTimelineEvent.objects.create(
                organization=org,
                incident=incident,
                actor=request.user,
                actor_membership=actor_membership,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                summary=f"SOC escalation to {esc.to_soc_tier.upper()} acknowledged."[:500],
                metadata={
                    "event_kind": "soc_escalation_acknowledged",
                    "escalation_id": str(esc.id),
                    "to_soc_tier": esc.to_soc_tier,
                    "notes": notes[:500],
                    "action_tier_granted": False,
                },
                occurred_at=now,
            )
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="incident.soc_escalation_acknowledged",
                target_type="incident",
                target_id=incident.id,
                outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                correlation_id=_corr_id(request),
                metadata={
                    "escalation_id": str(esc.id),
                    "to_soc_tier": esc.to_soc_tier,
                    "action_tier_granted": False,
                },
            )

        return Response(
            {
                "escalation_id": str(esc.id),
                "timeline_event_id": str(event.id),
                "acknowledged_by": str(request.user.id),
                "acknowledged_at": now.isoformat(),
                "action_tier_granted": False,
            },
            status=status.HTTP_200_OK,
        )


class IncidentActionAssessmentView(APIView):
    """Evaluate separate action risk, 13-state lifecycle, and authorization decision (never executes)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Assess action risk, lifecycle state, and authorization eligibility (read-only; executed=False)",
        responses={200: OpenApiResponse(description="Action assessment trace")},
    )
    def post(
        self,
        request: Request,
        slug: str,
        incident_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        incident = _get_incident_for_org(org, incident_id)
        _require_scoped_incident_perm(
            actor=request.user,
            organization=org,
            incident=incident,
            permission_code="incident.view",
            action_label="incident.action_assessment.denied",
            correlation_id=_corr_id(request),
        )
        execution = (
            RemediationExecution.objects.select_related(
                "action_definition",
                "target_asset",
                "policy_evaluation",
                "policy_evaluation__policy",
                "requested_by",
                "approved_by",
            )
            .filter(organization=org, incident=incident, pk=execution_id)
            .first()
        )
        if execution is None:
            raise Http404("Remediation execution record not found for this incident.")

        policy_state, violates_mandatory, unverified_mandatory = _evaluate_policy_block(
            execution.policy_evaluation
        )
        if execution.policy_evaluation_id is not None:
            _validate_policy_eval_scope(execution.policy_evaluation, incident)

        has_required_target = (
            execution.action_definition.target_scope_type != "asset"
            or execution.target_asset_id is not None
        )
        is_within_policy_scope = bool(
            has_required_target
            and execution.policy_evaluation_id is not None
            and policy_state == ThreeStateResult.MET.value
        )
        if execution.target_asset_id is not None and (
            (
                execution.target_asset.service_id is not None
                and execution.target_asset.service_id != incident.service_id
            )
            or (
                execution.target_asset.environment_id is not None
                and execution.target_asset.environment_id != incident.environment_id
            )
        ):
            is_within_policy_scope = False

        action_risk = assess_action_risk(
            action_tier=int(execution.action_tier_snapshot),
            is_destructive=execution.action_definition.is_destructive,
            has_rollback_procedure=bool((execution.action_definition.rollback_procedure or "").strip()),
            has_target_asset=execution.target_asset_id is not None,
            target_scope_type=execution.action_definition.target_scope_type,
            violates_mandatory_regulatory=violates_mandatory,
            policy_state=policy_state,
        )
        has_indep_approval = bool(
            execution.approved_by_id is not None and execution.approved_by_id != execution.requested_by_id
        )
        verification_info = _load_verified_execution_map(org, incident).get(str(execution.id))
        is_action_verified = bool(verification_info and verification_info.get("verified"))
        lifecycle = map_execution_to_lifecycle_state(
            status=execution.status,
            action_tier=int(execution.action_tier_snapshot),
            is_dry_run=execution.is_dry_run,
            has_independent_approval=has_indep_approval,
            rollback_required=execution.status == RemediationExecution.Status.FAILED and execution.action_definition.is_destructive,
            verified=is_action_verified,
            closed=incident.status == Incident.Status.CLOSED,
        )
        actor_soc_tier = _resolve_actor_soc_tier(membership)
        actor_permissions = frozenset(
            get_effective_permissions(
                request.user,
                org,
                resource=incident.service,
                environment=incident.environment,
            )
        )
        decision = evaluate_action_authorization(
            action_tier=int(execution.action_tier_snapshot),
            actor_soc_tier=actor_soc_tier,
            actor_permissions=actor_permissions,
            actor_id=request.user.id,
            requester_id=execution.requested_by_id,
            has_explicit_approval=has_indep_approval,
            approver_id=execution.approved_by_id,
            is_within_policy_scope=is_within_policy_scope,
            policy_allows_auto_execution=False,
            is_emergency=False,
            violates_mandatory_regulatory=violates_mandatory,
            is_platform_admin=bool(getattr(request.user, "is_superuser", False) or getattr(request.user, "is_staff", False)),
            is_org_owner=bool(membership.is_owner),
        )
        return Response(
            {
                "execution_id": str(execution.id),
                "action_code": execution.action_definition.code,
                "action_tier": int(execution.action_tier_snapshot),
                "action_risk": action_risk,
                "lifecycle": lifecycle,
                "verification": verification_info,
                "authorization_decision": {
                    "allowed": decision.allowed,
                    "reason_code": decision.reason_code,
                    "message": decision.message,
                    "requires_human_approval": decision.requires_human_approval,
                    "requires_l3_tier": decision.requires_l3_tier,
                    "requires_sod": decision.requires_sod,
                },
                "policy_state": policy_state,
                "is_within_policy_scope": is_within_policy_scope,
                "violates_mandatory_regulatory": violates_mandatory,
                "unverified_mandatory_regulatory": unverified_mandatory,
                "executed": False,
            },
            status=status.HTTP_200_OK,
        )


class IncidentActionVerifySerializer(serializers.Serializer):
    """Validated input for independent post-execution verification of a live remediation action."""

    rationale = serializers.CharField(min_length=5, max_length=2000)
    evidence_reference = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        max_length=500,
    )


class IncidentActionVerifyView(APIView):
    """Independently verify a live RemediationExecution using append-only timeline + audit records.

    Avoids requiring unapplied schema migrations on RemediationExecution while ensuring
    authoritative server-side persistence, strict SoD, and rejection of dry-run or Tier 5 actions.
    """

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["IncidentGovernance"],
        summary="Independently verify a live executed remediation action (SoD enforced; rejects dry-run)",
        request=IncidentActionVerifySerializer,
        responses={200: OpenApiResponse(description="Persisted verification record")},
    )
    def post(
        self,
        request: Request,
        slug: str,
        incident_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(
            user=request.user,
            slug=slug,
            require_operational=True,
        )
        serializer = IncidentActionVerifySerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        rationale = serializer.validated_data["rationale"].strip()
        evidence_reference = serializer.validated_data["evidence_reference"].strip()

        denied_payload: tuple[str, str, uuid.UUID, str, str] | None = None
        verification_record: dict[str, Any] | None = None

        with transaction.atomic():
            incident = _get_incident_for_org(org, incident_id, for_update=True)
            if not has_permission(
                request.user,
                "incident.verify_closure",
                org,
                resource=incident.service,
                environment=incident.environment,
            ):
                denied_payload = (
                    "incident",
                    "incident.action_verify_denied",
                    incident.id,
                    "permission_denied",
                    "Missing required permission 'incident.verify_closure'.",
                )
            elif incident.status == Incident.Status.CLOSED:
                raise ValidationError(
                    {"status": ["Closed incidents are terminal and actions cannot be verified."]},
                    code="incident_closed_immutable",
                )
            else:
                execution = (
                    RemediationExecution.objects.select_for_update()
                    .select_related("action_definition", "requested_by", "approved_by")
                    .filter(organization=org, incident=incident, pk=execution_id)
                    .first()
                )
                if execution is None:
                    raise Http404("Remediation execution record not found for this incident.")
                if (
                    int(execution.action_tier_snapshot) == int(ActionAuthorizationTier.PROHIBITED)
                    or int(execution.action_definition.action_tier) == int(ActionAuthorizationTier.PROHIBITED)
                ):
                    denied_payload = (
                        "remediation_execution",
                        "incident.action_verify_denied",
                        execution.id,
                        "action_tier_prohibited",
                        "Blocked: Tier 5 actions are unconditionally prohibited and cannot be verified.",
                    )
                elif execution.is_dry_run or execution.status != RemediationExecution.Status.EXECUTED_LIVE:
                    raise ValidationError(
                        {
                            "status": [
                                "Only live executed actions (status='executed_live', is_dry_run=False) "
                                "can be verified; simulated dry-runs cannot be marked verified."
                            ]
                        },
                        code="cannot_verify_non_live_action",
                    )
                elif request.user.id in {execution.requested_by_id, execution.approved_by_id}:
                    denied_payload = (
                        "remediation_execution",
                        "incident.action_verify_sod_denied",
                        execution.id,
                        "sod_violation",
                        "Separation of duties violation: the action requester or approver cannot independently verify execution.",
                    )
                else:
                    existing_verified = _load_verified_execution_map(org, incident).get(str(execution.id))
                    if existing_verified is not None:
                        raise ValidationError(
                            {"execution_id": ["This remediation execution has already been verified."]},
                            code="already_verified",
                        )
                    now = timezone.now()
                    actor_membership = OrganizationMembership.objects.filter(
                        organization=org,
                        user=request.user,
                        status=OrganizationMembership.Status.ACTIVE,
                    ).first()
                    event = IncidentTimelineEvent.objects.create(
                        organization=org,
                        incident=incident,
                        actor=request.user,
                        actor_membership=actor_membership,
                        event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                        summary=f"Live remediation action '{execution.action_definition.code}' independently verified."[:500],
                        metadata={
                            "event_kind": "remediation_action_verified",
                            "execution_id": str(execution.id),
                            "action_code": execution.action_definition.code,
                            "action_tier": int(execution.action_tier_snapshot),
                            "verifier_id": str(request.user.id),
                            "verifier_email": request.user.email,
                            "verified_at": now.isoformat(),
                            "evidence_reference": evidence_reference[:500],
                            "rationale": rationale[:500],
                            "action_tier_granted": False,
                        },
                        occurred_at=now,
                    )
                    record_authorization_audit(
                        organization=org,
                        actor=request.user,
                        action="incident.action_verified",
                        target_type="remediation_execution",
                        target_id=execution.id,
                        outcome=AuthorizationAuditLog.Outcome.SUCCESS,
                        correlation_id=_corr_id(request),
                        metadata={
                            "incident_id": str(incident.id),
                            "execution_id": str(execution.id),
                            "action_code": execution.action_definition.code,
                            "timeline_event_id": str(event.id),
                            "action_tier_granted": False,
                        },
                    )
                    verification_record = {
                        "execution_id": str(execution.id),
                        "incident_id": str(incident.id),
                        "verified": True,
                        "timeline_event_id": str(event.id),
                        "verified_by_id": str(request.user.id),
                        "verified_by_email": request.user.email,
                        "verified_at": now.isoformat(),
                        "evidence_reference": evidence_reference,
                        "rationale": rationale,
                        "lifecycle_state": "VERIFIED",
                        "action_tier_granted": False,
                    }

        if denied_payload is not None:
            target_type, action_label, target_id, reason_code, message = denied_payload
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action=action_label,
                target_type=target_type,
                target_id=target_id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason_code": reason_code},
            )
            raise PermissionDenied(message, code=reason_code)

        return Response(verification_record, status=status.HTTP_200_OK)
