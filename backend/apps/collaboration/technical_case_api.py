"""Organization-scoped REST API for TechnicalCase workflow.

Workflow: Incident -> TechnicalCase -> Data Sanitization -> Expert Matching
          -> CollaborationRequest -> Resolution (fed back to Incident timeline).

Endpoints mounted under /api/v1/organizations/<slug>/:
- GET/POST  technical-cases/
- GET/PATCH technical-cases/<uuid:case_id>/
- POST      technical-cases/<uuid:case_id>/approve-sanitization/
- POST      technical-cases/<uuid:case_id>/attach-evidence-share/
- POST      technical-cases/<uuid:case_id>/create-collaboration/
- POST      technical-cases/<uuid:case_id>/resolve/
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.collaboration.models import CollaborationRequest, EvidenceShare, Skill, TechnicalCase
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import Incident, IncidentTimelineEvent
from apps.organizations.models import Organization
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.engine import require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _get_case(org: Organization, case_id: uuid.UUID) -> TechnicalCase:
    tc = (
        TechnicalCase.objects.select_related(
            "incident", "approved_evidence_share", "sanitization_approved_by", "created_by"
        )
        .prefetch_related("required_skills")
        .filter(organization=org, pk=case_id)
        .first()
    )
    if tc is None:
        raise Http404("TechnicalCase not found.")
    return tc


class TechnicalCaseSerializer(serializers.ModelSerializer):
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True)
    sanitization_approved_by_email = serializers.EmailField(
        source="sanitization_approved_by.email", read_only=True, default=None
    )
    required_skill_slugs = serializers.SerializerMethodField()

    class Meta:
        model = TechnicalCase
        fields = [
            "id",
            "organization",
            "incident",
            "incident_title",
            "title",
            "diagnostic_summary",
            "technical_scope",
            "required_skill_slugs",
            "status",
            "approved_evidence_share",
            "sanitization_method_version",
            "original_artifact_sha256",
            "sanitized_artifact_sha256",
            "sanitization_approved_by",
            "sanitization_approved_by_email",
            "sanitization_approved_at",
            "nda_required",
            "resolution_summary",
            "resolved_at",
            "created_by",
            "created_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_required_skill_slugs(self, obj: TechnicalCase) -> list[str]:
        return [s.slug for s in obj.required_skills.all()]


class TechnicalCaseCreateSerializer(serializers.Serializer):
    incident_id = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    diagnostic_summary = serializers.CharField(required=False, allow_blank=True, default="")
    technical_scope = serializers.CharField(required=False, allow_blank=True, default="")
    required_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80), required=False, default=list
    )
    nda_required = serializers.BooleanField(required=False, default=True)


class TechnicalCaseUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    diagnostic_summary = serializers.CharField(required=False, allow_blank=True)
    technical_scope = serializers.CharField(required=False, allow_blank=True)
    required_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80), required=False
    )
    status = serializers.ChoiceField(
        choices=[
            (TechnicalCase.Status.DRAFT, "Draft"),
            (TechnicalCase.Status.SANITIZING, "Sanitizing"),
            (TechnicalCase.Status.READY_FOR_MATCHING, "Ready for Matching"),
            (TechnicalCase.Status.CLOSED, "Closed"),
        ],
        required=False,
    )
    nda_required = serializers.BooleanField(required=False)


class TechnicalCaseSanitizationApprovalSerializer(serializers.Serializer):
    sanitization_method_version = serializers.CharField(max_length=64, required=False, default="v1")
    original_artifact_sha256 = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    sanitized_artifact_sha256 = serializers.CharField(max_length=64)


class TechnicalCaseAttachShareSerializer(serializers.Serializer):
    evidence_share_id = serializers.UUIDField()


class TechnicalCaseCreateCollabSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    problem_description = serializers.CharField(required=False, allow_blank=True, default="")
    is_open_marketplace = serializers.BooleanField(required=False, default=False)


class TechnicalCaseResolveSerializer(serializers.Serializer):
    resolution_summary = serializers.CharField(min_length=5, max_length=4000)


class TechnicalCaseListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="List TechnicalCases in organization",
        responses={200: TechnicalCaseSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.view", org, require_operational=False)
        qs = (
            TechnicalCase.objects.select_related(
                "incident", "approved_evidence_share", "sanitization_approved_by", "created_by"
            )
            .prefetch_related("required_skills")
            .filter(organization=org)
        )
        inc_id = request.query_params.get("incident_id")
        if inc_id:
            qs = qs.filter(incident_id=inc_id)
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)
        items = list(qs.order_by("-created_at")[:200])
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(items, request, view=self)
        data = TechnicalCaseSerializer(page if page is not None else items, many=True).data
        return paginator.get_paginated_response(data) if page is not None else Response({"results": data})

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Create a TechnicalCase from an Incident",
        request=TechnicalCaseCreateSerializer,
        responses={201: TechnicalCaseSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.manage", org, require_operational=True)
        serializer = TechnicalCaseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        incident = Incident.objects.filter(organization=org, pk=data["incident_id"]).first()
        if incident is None:
            raise ValidationError({"incident_id": ["Incident not found in this organization."]})
        with transaction.atomic():
            tc = TechnicalCase.objects.create(
                organization=org,
                incident=incident,
                title=data["title"],
                diagnostic_summary=data["diagnostic_summary"],
                technical_scope=data["technical_scope"],
                nda_required=data["nda_required"],
                created_by=request.user,
            )
            if data["required_skill_slugs"]:
                skills = list(Skill.objects.filter(slug__in=data["required_skill_slugs"]))
                tc.required_skills.set(skills)
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="technical_case.created",
            target_type="technical_case",
            target_id=tc.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"incident_id": str(incident.id)},
        )
        return Response(TechnicalCaseSerializer(tc).data, status=status.HTTP_201_CREATED)


class TechnicalCaseDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Get TechnicalCase detail",
        responses={200: TechnicalCaseSerializer},
    )
    def get(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.view", org, require_operational=False)
        return Response(TechnicalCaseSerializer(_get_case(org, case_id)).data)

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Update TechnicalCase framing",
        request=TechnicalCaseUpdateSerializer,
        responses={200: TechnicalCaseSerializer},
    )
    def patch(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.manage", org, require_operational=True)
        tc = _get_case(org, case_id)
        serializer = TechnicalCaseUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("status") in {
            TechnicalCase.Status.DRAFT,
            TechnicalCase.Status.SANITIZING,
            TechnicalCase.Status.READY_FOR_MATCHING,
        } and tc.status in {
            TechnicalCase.Status.RESOLVED,
            TechnicalCase.Status.CLOSED,
        }:
            raise ValidationError(
                {"status": [f"Cannot revert a '{tc.status}' TechnicalCase back to '{data['status']}'."]}
            )
        if data.get("status") == TechnicalCase.Status.READY_FOR_MATCHING and not tc.sanitization_approved_at:
            raise ValidationError(
                {"status": ["Sanitization must be independently approved before expert matching."]}
            )
        skill_slugs = data.pop("required_skill_slugs", None)
        for field, val in data.items():
            setattr(tc, field, val)
        tc.save()
        if skill_slugs is not None:
            tc.required_skills.set(list(Skill.objects.filter(slug__in=skill_slugs)))
        return Response(TechnicalCaseSerializer(tc).data)


class TechnicalCaseApproveSanitizationView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Independently approve sanitized TechnicalCase payload",
        request=TechnicalCaseSanitizationApprovalSerializer,
        responses={200: TechnicalCaseSerializer},
    )
    def post(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(
            request.user, "technical_case.approve_sanitization", org, require_operational=True
        )
        tc = _get_case(org, case_id)
        if tc.created_by_id == request.user.id:
            record_authorization_audit(
                organization=org,
                actor=request.user,
                action="technical_case.approve_sanitization.denied",
                target_type="technical_case",
                target_id=tc.id,
                outcome=AuthorizationAuditLog.Outcome.DENIED,
                correlation_id=_corr_id(request),
                metadata={"reason": "sod_self_approval_forbidden"},
            )
            raise PermissionDenied(
                "Independent sanitization review required: case creator cannot approve sanitization.",
                code="sod_self_approval_forbidden",
            )
        if tc.status in {TechnicalCase.Status.RESOLVED, TechnicalCase.Status.CLOSED}:
            raise ValidationError(
                {"status": [f"Cannot approve sanitization on a '{tc.status}' TechnicalCase."]}
            )
        serializer = TechnicalCaseSanitizationApprovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sanitized_sha = data["sanitized_artifact_sha256"].strip()
        if not _SHA256_HEX_RE.fullmatch(sanitized_sha):
            raise ValidationError(
                {"sanitized_artifact_sha256": ["A 64-character hexadecimal SHA-256 digest is required."]}
            )
        original_sha = (data["original_artifact_sha256"] or "").strip()
        if original_sha and not _SHA256_HEX_RE.fullmatch(original_sha):
            raise ValidationError(
                {"original_artifact_sha256": ["Must be a 64-character hexadecimal SHA-256 digest when provided."]}
            )
        tc.sanitization_method_version = data["sanitization_method_version"]
        tc.original_artifact_sha256 = original_sha.lower()
        tc.sanitized_artifact_sha256 = sanitized_sha.lower()
        tc.sanitization_approved_by = request.user
        tc.sanitization_approved_at = timezone.now()
        tc.status = TechnicalCase.Status.SANITIZATION_APPROVED
        tc.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="technical_case.sanitization_approved",
            target_type="technical_case",
            target_id=tc.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"sanitization_method_version": tc.sanitization_method_version},
        )
        return Response(TechnicalCaseSerializer(tc).data)


class TechnicalCaseAttachShareView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Attach an immutable approved EvidenceShare to a TechnicalCase",
        request=TechnicalCaseAttachShareSerializer,
        responses={200: TechnicalCaseSerializer},
    )
    def post(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.manage", org, require_operational=True)
        tc = _get_case(org, case_id)
        if tc.status == TechnicalCase.Status.CLOSED:
            raise ValidationError({"status": ["Cannot attach an EvidenceShare to a closed TechnicalCase."]})
        serializer = TechnicalCaseAttachShareSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        share = EvidenceShare.objects.filter(
            organization=org, pk=serializer.validated_data["evidence_share_id"]
        ).first()
        if share is None:
            raise ValidationError({"evidence_share_id": ["EvidenceShare not found in this organization."]})
        if share.incident_id != tc.incident_id:
            raise ValidationError(
                {"evidence_share_id": ["EvidenceShare must belong to the same Incident as this TechnicalCase."]},
                code="evidence_share_incident_mismatch",
            )
        if not share.is_active:
            raise ValidationError(
                {"evidence_share_id": ["Only an active immutable EvidenceShare snapshot can be attached."]},
                code="evidence_share_inactive",
            )
        tc.approved_evidence_share = share
        tc.save()
        return Response(TechnicalCaseSerializer(tc).data)


class TechnicalCaseCreateCollaborationView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Create a CollaborationRequest from an approved TechnicalCase",
        request=TechnicalCaseCreateCollabSerializer,
        responses={201: dict[str, Any]},
    )
    def post(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "expert_request.create", org, require_operational=True)
        tc = _get_case(org, case_id)
        if tc.status in {TechnicalCase.Status.RESOLVED, TechnicalCase.Status.CLOSED}:
            raise ValidationError(
                {"status": [f"Cannot start a collaboration from a '{tc.status}' TechnicalCase."]}
            )
        if tc.sanitization_approved_at is None:
            raise ValidationError(
                {"status": ["TechnicalCase sanitization must be approved before creating a collaboration request."]}
            )
        serializer = TechnicalCaseCreateCollabSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            collab = CollaborationRequest.objects.create(
                organization=org,
                incident=tc.incident,
                technical_case=tc,
                requested_by=request.user,
                requested_by_membership=membership,
                title=data["title"] or tc.title,
                problem_description=data["problem_description"] or tc.diagnostic_summary or tc.title,
                is_open_marketplace=data["is_open_marketplace"],
                status=CollaborationRequest.Status.DRAFT,
            )
            collab.required_skills.set(tc.required_skills.all())
            tc.status = TechnicalCase.Status.ACTIVE_COLLABORATION
            tc.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="technical_case.collaboration_created",
            target_type="collaboration_request",
            target_id=collab.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"technical_case_id": str(tc.id), "incident_id": str(tc.incident_id)},
        )
        return Response(
            {
                "collaboration_request_id": str(collab.id),
                "technical_case_id": str(tc.id),
                "incident_id": str(tc.incident_id),
                "status": collab.status,
            },
            status=status.HTTP_201_CREATED,
        )


class TechnicalCaseResolveView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["TechnicalCases"],
        summary="Resolve a TechnicalCase and feed outcome back to parent Incident timeline",
        request=TechnicalCaseResolveSerializer,
        responses={200: TechnicalCaseSerializer},
    )
    def post(self, request: Request, slug: str, case_id: uuid.UUID) -> Response:
        org, membership = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "technical_case.manage", org, require_operational=True)
        tc = _get_case(org, case_id)
        if tc.status == TechnicalCase.Status.CLOSED:
            raise ValidationError(
                {"status": ["Cannot resolve a TechnicalCase that is already closed."]}
            )
        serializer = TechnicalCaseResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        summary = serializer.validated_data["resolution_summary"].strip()
        now = timezone.now()
        with transaction.atomic():
            tc.resolution_summary = summary
            tc.resolved_at = now
            tc.status = TechnicalCase.Status.RESOLVED
            tc.save()
            IncidentTimelineEvent.objects.create(
                organization=org,
                incident=tc.incident,
                actor=request.user,
                actor_membership=membership,
                event_type=IncidentTimelineEvent.EventType.NOTE_ADDED,
                summary=f"TechnicalCase resolved: {tc.title}"[:500],
                metadata={
                    "technical_case_id": str(tc.id),
                    "resolution_summary": summary[:300],
                },
                occurred_at=now,
            )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="technical_case.resolved",
            target_type="technical_case",
            target_id=tc.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"incident_id": str(tc.incident_id)},
        )
        return Response(TechnicalCaseSerializer(tc).data)
