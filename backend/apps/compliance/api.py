"""Organization-scoped REST API for Compliance, Risk, SoA, Verified Regulatory Sources, and GDPR Breach Register.

Important invariants:
- LogBridge supports organizational ISMS governance; it does NOT claim ISO 27001 certification.
- Unverified regulatory sources (including unverified AFTA drafts) CANNOT be activated.
- Verification requires a valid SHA-256 checksum (>= 32 hex chars) and a distinct verifier identity.
- Non-applicable SoA entries require written justification (>= 10 characters).
- GDPR Art. 33 72-hour notification deadline is computed conditionally (None for non-PII outages).
- Art. 33(5) internal breach recordkeeping is distinct from Art. 33 supervisory notification
  and Art. 34 data-subject communication.
- Cross-tenant access always fails closed.
"""

from __future__ import annotations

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
from apps.compliance.governance import (
    can_activate_regulatory_control,
    evaluate_gdpr_breach_obligations,
    serialize_framework_catalog,
)
from apps.compliance.models import (
    ComplianceFramework,
    Control,
    ControlEvidenceLink,
    ControlReviewRecord,
    OrganizationControlApplicability,
    PersonalDataBreachRecord,
    RegulatorySource,
    RiskAssessment,
    RiskTreatmentPlan,
)
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import Incident
from apps.organizations.models import Organization
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.engine import require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit
from apps.services.models import Asset


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _get_source(org: Organization, source_id: uuid.UUID) -> RegulatorySource:
    obj = RegulatorySource.objects.select_related("framework", "verified_by").filter(
        organization=org, pk=source_id
    ).first()
    if obj is None:
        raise Http404("Regulatory source not found.")
    return obj


def _get_soa(org: Organization, soa_id: uuid.UUID) -> OrganizationControlApplicability:
    obj = (
        OrganizationControlApplicability.objects.select_related("control", "control__framework", "control_owner")
        .filter(organization=org, pk=soa_id)
        .first()
    )
    if obj is None:
        raise Http404("SoA entry not found.")
    return obj


def _get_risk(org: Organization, risk_id: uuid.UUID) -> RiskAssessment:
    obj = RiskAssessment.objects.select_related("asset", "risk_owner").filter(
        organization=org, pk=risk_id
    ).first()
    if obj is None:
        raise Http404("Risk assessment not found.")
    return obj


def _get_breach(org: Organization, breach_id: uuid.UUID) -> PersonalDataBreachRecord:
    obj = PersonalDataBreachRecord.objects.select_related("incident", "assessed_by").filter(
        organization=org, pk=breach_id
    ).first()
    if obj is None:
        raise Http404("Breach record not found.")
    return obj


# --- Serializers ---


class ComplianceFrameworkSerializer(serializers.ModelSerializer):
    class Meta:
        model = ComplianceFramework
        fields = ["id", "code", "name", "version", "category", "description", "is_active", "created_at", "updated_at"]
        read_only_fields = fields


class ControlSerializer(serializers.ModelSerializer):
    framework_code = serializers.CharField(source="framework.code", read_only=True)
    regulatory_source_status = serializers.CharField(
        source="regulatory_source.verification_status", read_only=True, default=None
    )

    class Meta:
        model = Control
        fields = [
            "id",
            "framework",
            "framework_code",
            "regulatory_source",
            "regulatory_source_status",
            "control_code",
            "title",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RegulatorySourceSerializer(serializers.ModelSerializer):
    framework_code = serializers.CharField(source="framework.code", read_only=True, default=None)
    verified_by_email = serializers.EmailField(source="verified_by.email", read_only=True, default=None)

    class Meta:
        model = RegulatorySource
        fields = [
            "id",
            "organization",
            "framework",
            "framework_code",
            "document_title",
            "issuing_authority",
            "document_identifier",
            "version",
            "publication_date",
            "effective_date",
            "jurisdiction",
            "applicable_sectors",
            "exact_clause",
            "requirement_text",
            "source_reference",
            "document_checksum_sha256",
            "mandate_type",
            "verification_status",
            "verified_by",
            "verified_by_email",
            "verified_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RegulatorySourceCreateSerializer(serializers.Serializer):
    framework_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    document_title = serializers.CharField(max_length=255)
    issuing_authority = serializers.CharField(max_length=200)
    document_identifier = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    version = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    publication_date = serializers.DateField(required=False, allow_null=True, default=None)
    effective_date = serializers.DateField(required=False, allow_null=True, default=None)
    jurisdiction = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    applicable_sectors = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False, default=list
    )
    exact_clause = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    requirement_text = serializers.CharField(required=False, allow_blank=True, default="")
    source_reference = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    document_checksum_sha256 = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    mandate_type = serializers.ChoiceField(
        choices=RegulatorySource.MandateType.choices,
        default=RegulatorySource.MandateType.CONDITIONAL,
    )


class RegulatorySourceVerifySerializer(serializers.Serializer):
    document_checksum_sha256 = serializers.RegexField(
        regex=r"^[0-9a-fA-F]{64}$",
        help_text="Exact 64-character SHA-256 hex digest of the official document.",
    )
    exact_clause = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    source_reference = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class SoASerializer(serializers.ModelSerializer):
    control_code = serializers.CharField(source="control.control_code", read_only=True)
    control_title = serializers.CharField(source="control.title", read_only=True)
    framework_code = serializers.CharField(source="control.framework.code", read_only=True)
    control_owner_email = serializers.EmailField(source="control_owner.email", read_only=True, default=None)

    class Meta:
        model = OrganizationControlApplicability
        fields = [
            "id",
            "organization",
            "control",
            "control_code",
            "control_title",
            "framework_code",
            "is_applicable",
            "justification",
            "implementation_status",
            "control_owner",
            "control_owner_email",
            "next_review_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class SoACreateUpdateSerializer(serializers.Serializer):
    control_id = serializers.UUIDField(required=False)
    is_applicable = serializers.BooleanField(default=True)
    justification = serializers.CharField(required=False, allow_blank=True, default="")
    implementation_status = serializers.ChoiceField(
        choices=OrganizationControlApplicability.ImplementationStatus.choices,
        default=OrganizationControlApplicability.ImplementationStatus.NOT_STARTED,
    )
    next_review_at = serializers.DateField(required=False, allow_null=True, default=None)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs.get("is_applicable", True) and len((attrs.get("justification") or "").strip()) < 10:
            raise serializers.ValidationError(
                {"justification": "Non-applicable SoA controls require a written justification (at least 10 characters)."}
            )
        return attrs


class RiskAssessmentSerializer(serializers.ModelSerializer):
    asset_name = serializers.CharField(source="asset.name", read_only=True, default=None)
    risk_owner_email = serializers.EmailField(source="risk_owner.email", read_only=True, default=None)

    class Meta:
        model = RiskAssessment
        fields = [
            "id",
            "organization",
            "title",
            "description",
            "asset",
            "asset_name",
            "likelihood",
            "impact",
            "inherent_risk_score",
            "residual_risk_score",
            "risk_owner",
            "risk_owner_email",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class RiskAssessmentWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    asset_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    likelihood = serializers.IntegerField(min_value=1, max_value=5, default=3)
    impact = serializers.IntegerField(min_value=1, max_value=5, default=3)
    residual_risk_score = serializers.IntegerField(min_value=1, max_value=25, required=False, allow_null=True, default=None)
    status = serializers.ChoiceField(
        choices=[
            ("identified", "Identified"),
            ("analyzing", "Analyzing"),
            ("treating", "Treating"),
            ("accepted", "Accepted"),
            ("closed", "Closed"),
        ],
        default="identified",
    )


class RiskTreatmentPlanSerializer(serializers.ModelSerializer):
    risk_title = serializers.CharField(source="risk.title", read_only=True)
    owner_email = serializers.EmailField(source="owner.email", read_only=True, default=None)
    linked_control_ids = serializers.SerializerMethodField()

    class Meta:
        model = RiskTreatmentPlan
        fields = [
            "id",
            "organization",
            "risk",
            "risk_title",
            "strategy",
            "treatment_actions",
            "owner",
            "owner_email",
            "target_date",
            "status",
            "linked_control_ids",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_linked_control_ids(self, obj: RiskTreatmentPlan) -> list[str]:
        return [str(cid) for cid in obj.linked_controls.values_list("id", flat=True)]


class RiskTreatmentPlanCreateSerializer(serializers.Serializer):
    risk_id = serializers.UUIDField()
    strategy = serializers.ChoiceField(
        choices=[
            ("mitigate", "Mitigate"),
            ("avoid", "Avoid"),
            ("transfer", "Transfer"),
            ("accept", "Accept"),
        ],
        default="mitigate",
    )
    treatment_actions = serializers.CharField(min_length=5, max_length=4000)
    target_date = serializers.DateField(required=False, allow_null=True, default=None)
    status = serializers.ChoiceField(
        choices=[
            ("draft", "Draft"),
            ("approved", "Approved"),
            ("in_progress", "In Progress"),
            ("completed", "Completed"),
        ],
        default="draft",
    )
    linked_control_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list
    )


class ControlEvidenceLinkSerializer(serializers.ModelSerializer):
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = ControlEvidenceLink
        fields = [
            "id",
            "organization",
            "soa_entry",
            "evidence_type",
            "evidence_ref_id",
            "evidence_sha256",
            "summary",
            "collected_at",
            "expires_at",
            "is_expired",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ControlEvidenceLinkCreateSerializer(serializers.Serializer):
    evidence_type = serializers.CharField(max_length=64)
    evidence_ref_id = serializers.CharField(max_length=128)
    evidence_sha256 = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    summary = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class ControlReviewSerializer(serializers.ModelSerializer):
    reviewer_email = serializers.EmailField(source="reviewer.email", read_only=True)

    class Meta:
        model = ControlReviewRecord
        fields = [
            "id",
            "organization",
            "soa_entry",
            "reviewer",
            "reviewer_email",
            "verdict",
            "notes",
            "reviewed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ControlReviewCreateSerializer(serializers.Serializer):
    verdict = serializers.ChoiceField(
        choices=[
            ("effective", "Effective"),
            ("partially_effective", "Partially Effective"),
            ("ineffective", "Ineffective"),
            ("insufficient_evidence", "Insufficient Evidence"),
        ]
    )
    notes = serializers.CharField(min_length=5, max_length=4000)


class PersonalDataBreachSerializer(serializers.ModelSerializer):
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    assessed_by_email = serializers.EmailField(source="assessed_by.email", read_only=True)
    obligation_assessment = serializers.SerializerMethodField()

    class Meta:
        model = PersonalDataBreachRecord
        fields = [
            "id",
            "organization",
            "incident",
            "incident_title",
            "is_personal_data_breach",
            "gdpr_scope_applies",
            "risk_to_rights_and_freedoms",
            "high_risk_to_individuals",
            "awareness_at",
            "art33_notification_deadline",
            "art33_decision_rationale",
            "supervisory_notice_status",
            "art34_data_subject_notice_status",
            "affected_data_summary",
            "containment_and_remediation",
            "obligation_assessment",
            "assessed_by",
            "assessed_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_obligation_assessment(self, obj: PersonalDataBreachRecord) -> dict[str, Any]:
        assessment = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=obj.is_personal_data_breach,
            gdpr_scope_applies=obj.gdpr_scope_applies,
            risk_to_rights_and_freedoms=obj.risk_to_rights_and_freedoms,
            high_risk_to_individuals=obj.high_risk_to_individuals,
            awareness_at=obj.awareness_at,
            affected_data_summary=obj.affected_data_summary,
            art33_decision_rationale=obj.art33_decision_rationale,
        )
        return {
            "art33_5_internal_register_required": assessment.art33_5_internal_register_required,
            "art33_supervisory_notification_state": assessment.art33_supervisory_notification_state,
            "art34_data_subject_communication_state": assessment.art34_data_subject_communication_state,
            "missing_fields": list(assessment.missing_fields),
            "rationale": assessment.rationale,
        }


class PersonalDataBreachWriteSerializer(serializers.Serializer):
    incident_id = serializers.UUIDField(required=False)
    is_personal_data_breach = serializers.BooleanField(required=False, allow_null=True, default=None)
    gdpr_scope_applies = serializers.BooleanField(required=False, allow_null=True, default=None)
    risk_to_rights_and_freedoms = serializers.BooleanField(required=False, allow_null=True, default=None)
    high_risk_to_individuals = serializers.BooleanField(required=False, allow_null=True, default=None)
    awareness_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    art33_decision_rationale = serializers.CharField(required=False, allow_blank=True, default="")
    supervisory_notice_status = serializers.ChoiceField(
        choices=[
            ("not_required", "Not Required"),
            ("pending", "Pending Decision"),
            ("draft", "Draft"),
            ("submitted", "Submitted"),
        ],
        default="pending",
    )
    art34_data_subject_notice_status = serializers.ChoiceField(
        choices=[
            ("not_required", "Not Required"),
            ("pending", "Pending Decision"),
            ("planned", "Planned"),
            ("sent", "Sent"),
        ],
        default="pending",
    )
    affected_data_summary = serializers.CharField(required=False, allow_blank=True, default="")
    containment_and_remediation = serializers.CharField(required=False, allow_blank=True, default="")


# --- Views ---


class ComplianceFrameworkListView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List compliance frameworks",
        responses={200: ComplianceFrameworkSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = ComplianceFramework.objects.filter(is_active=True)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ComplianceFrameworkSerializer(page, many=True).data)


class ComplianceRegistryCatalogView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="Read-only canonical regulatory source registry metadata (no certification claims)",
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        return Response(
            {
                "organization": org.slug,
                "certification_disclaimer": (
                    "LogBridge supports organizational governance workflows and evidence traceability. "
                    "It does NOT claim ISO/IEC 27001 certification, NIST certification, or AFTA compliance."
                ),
                "frameworks": serialize_framework_catalog(),
            }
        )


class ComplianceControlListView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List framework controls (only org-visible regulatory sources)",
        responses={200: ControlSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        from django.db.models import Q

        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = Control.objects.select_related("framework", "regulatory_source").filter(
            Q(regulatory_source__isnull=True) | Q(regulatory_source__organization=org)
        )
        fw_code = (request.query_params.get("framework_code") or "").strip()
        if fw_code:
            qs = qs.filter(framework__code=fw_code)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ControlSerializer(page, many=True).data)


class RegulatorySourceListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List organization regulatory sources (unverified drafts clearly flagged)",
        responses={200: RegulatorySourceSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = RegulatorySource.objects.select_related("framework", "verified_by").filter(organization=org)
        st = (request.query_params.get("verification_status") or "").strip()
        if st:
            if st not in RegulatorySource.VerificationStatus.values:
                raise ValidationError({"verification_status": [f"Unsupported status '{st}'."]})
            qs = qs.filter(verification_status=st)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(RegulatorySourceSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Register a regulatory source (always starts as 'unverified')",
        request=RegulatorySourceCreateSerializer,
        responses={201: RegulatorySourceSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.source.verify", org, require_operational=True)
        serializer = RegulatorySourceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        fw = None
        if data["framework_id"] is not None:
            fw = ComplianceFramework.objects.filter(pk=data["framework_id"]).first()
            if fw is None:
                raise ValidationError({"framework_id": ["Compliance framework not found."]})
        with transaction.atomic():
            src = RegulatorySource.objects.create(
                organization=org,
                framework=fw,
                document_title=data["document_title"].strip(),
                issuing_authority=data["issuing_authority"].strip(),
                document_identifier=data["document_identifier"].strip(),
                version=data["version"].strip(),
                publication_date=data["publication_date"],
                effective_date=data["effective_date"],
                jurisdiction=data["jurisdiction"].strip(),
                applicable_sectors=data["applicable_sectors"],
                exact_clause=data["exact_clause"].strip(),
                requirement_text=data["requirement_text"].strip(),
                source_reference=data["source_reference"].strip(),
                document_checksum_sha256=data["document_checksum_sha256"].strip().lower(),
                mandate_type=data["mandate_type"],
                verification_status=RegulatorySource.VerificationStatus.UNVERIFIED,
            )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.regulatory_source.created",
            target_type="regulatory_source",
            target_id=src.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"verification_status": src.verification_status},
        )
        return Response(RegulatorySourceSerializer(src).data, status=status.HTTP_201_CREATED)


class RegulatorySourceVerifyView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="Verify an official regulatory source with SHA-256 checksum",
        request=RegulatorySourceVerifySerializer,
        responses={200: RegulatorySourceSerializer},
    )
    def post(self, request: Request, slug: str, source_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.source.verify", org, require_operational=True)
        src = _get_source(org, source_id)
        if src.verification_status in {
            RegulatorySource.VerificationStatus.SUPERSEDED,
            RegulatorySource.VerificationStatus.REJECTED,
        }:
            raise ValidationError(
                {"verification_status": [f"Cannot verify a '{src.verification_status}' source."]}
            )
        serializer = RegulatorySourceVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        checksum = serializer.validated_data["document_checksum_sha256"].strip().lower()
        incoming_clause = serializer.validated_data.get("exact_clause", "").strip()
        incoming_reference = serializer.validated_data.get("source_reference", "").strip()
        resolved_clause = incoming_clause or (src.exact_clause or "").strip()
        resolved_reference = incoming_reference or (src.source_reference or "").strip()
        resolved_version = (src.version or "").strip()

        if len(checksum) != 64 or any(ch not in "0123456789abcdef" for ch in checksum):
            raise ValidationError(
                {"document_checksum_sha256": ["SHA-256 checksum must be exactly 64 hexadecimal characters."]}
            )
        if not resolved_reference.lower().startswith("https://"):
            raise ValidationError(
                {
                    "source_reference": [
                        "Cannot verify a regulatory source with a checksum alone. "
                        "Provide an official https:// source reference URL."
                    ]
                }
            )
        if not resolved_clause and not resolved_version:
            raise ValidationError(
                {
                    "exact_clause": [
                        "Cannot verify a regulatory source with a checksum alone. "
                        "Provide an exact clause reference or official document version."
                    ]
                }
            )

        ok, msg = can_activate_regulatory_control(
            verification_status="verified",
            document_checksum=checksum,
            verified_by_id=request.user.id,
        )
        if not ok:
            raise ValidationError({"verification_status": [msg]})
        with transaction.atomic():
            src.document_checksum_sha256 = checksum
            src.exact_clause = resolved_clause
            src.source_reference = resolved_reference
            src.verification_status = RegulatorySource.VerificationStatus.VERIFIED
            src.verified_by = request.user
            src.verified_at = timezone.now()
            src.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.regulatory_source.verified",
            target_type="regulatory_source",
            target_id=src.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={
                "document_checksum_sha256": checksum,
                "source_reference": resolved_reference,
                "exact_clause": resolved_clause,
            },
        )
        return Response(RegulatorySourceSerializer(src).data)


class SoAListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List Statement of Applicability (SoA) entries",
        responses={200: SoASerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = OrganizationControlApplicability.objects.select_related(
            "control", "control__framework", "control_owner"
        ).filter(organization=org)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(SoASerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Create an SoA entry (requires justification when not applicable)",
        request=SoACreateUpdateSerializer,
        responses={201: SoASerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.soa.manage", org, require_operational=True)
        serializer = SoACreateUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        control_id = data.get("control_id")
        if control_id is None:
            raise ValidationError({"control_id": ["control_id is required."]})
        control = Control.objects.select_related("regulatory_source").filter(pk=control_id).first()
        if control is None:
            raise ValidationError({"control_id": ["Control not found."]})
        if (
            control.regulatory_source_id is not None
            and control.regulatory_source.organization_id != org.id
        ):
            raise PermissionDenied("Cross-tenant regulatory control denied.", code="cross_tenant_denied")
        if (
            control.regulatory_source_id is not None
            and control.regulatory_source.verification_status != RegulatorySource.VerificationStatus.VERIFIED
        ):
            raise ValidationError(
                {"control_id": ["Cannot activate SoA entry for an unverified regulatory source."]}
            )
        if OrganizationControlApplicability.objects.filter(organization=org, control=control).exists():
            raise ValidationError({"control_id": ["SoA entry already exists for this control."]})
        with transaction.atomic():
            entry = OrganizationControlApplicability.objects.create(
                organization=org,
                control=control,
                is_applicable=data["is_applicable"],
                justification=data["justification"].strip(),
                implementation_status=data["implementation_status"],
                control_owner=request.user,
                next_review_at=data["next_review_at"],
            )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.soa.created",
            target_type="soa_entry",
            target_id=entry.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"control_code": control.control_code, "is_applicable": entry.is_applicable},
        )
        return Response(SoASerializer(entry).data, status=status.HTTP_201_CREATED)


class SoADetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Compliance"], summary="Get SoA entry", responses={200: SoASerializer})
    def get(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        return Response(SoASerializer(_get_soa(org, soa_id)).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Update SoA entry",
        request=SoACreateUpdateSerializer,
        responses={200: SoASerializer},
    )
    def patch(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.soa.manage", org, require_operational=True)
        entry = _get_soa(org, soa_id)
        serializer = SoACreateUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        for field in ("is_applicable", "justification", "implementation_status", "next_review_at"):
            if field in data:
                setattr(entry, field, data[field].strip() if field == "justification" else data[field])
        entry.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.soa.updated",
            target_type="soa_entry",
            target_id=entry.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"is_applicable": entry.is_applicable, "implementation_status": entry.implementation_status},
        )
        return Response(SoASerializer(entry).data)


class SoAEvidenceLinkListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List evidence links for an SoA control",
        responses={200: ControlEvidenceLinkSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        entry = _get_soa(org, soa_id)
        qs = ControlEvidenceLink.objects.filter(organization=org, soa_entry=entry)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ControlEvidenceLinkSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Link evidence artifact to an SoA control",
        request=ControlEvidenceLinkCreateSerializer,
        responses={201: ControlEvidenceLinkSerializer},
    )
    def post(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.soa.manage", org, require_operational=True)
        entry = _get_soa(org, soa_id)
        serializer = ControlEvidenceLinkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        link = ControlEvidenceLink.objects.create(
            organization=org,
            soa_entry=entry,
            evidence_type=data["evidence_type"].strip(),
            evidence_ref_id=data["evidence_ref_id"].strip(),
            evidence_sha256=data["evidence_sha256"].strip().lower(),
            summary=data["summary"].strip(),
            expires_at=data["expires_at"],
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.evidence_link.created",
            target_type="control_evidence_link",
            target_id=link.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"soa_entry_id": str(entry.id), "evidence_type": link.evidence_type},
        )
        return Response(ControlEvidenceLinkSerializer(link).data, status=status.HTTP_201_CREATED)


class SoAReviewListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List periodic review records for an SoA control",
        responses={200: ControlReviewSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        entry = _get_soa(org, soa_id)
        qs = ControlReviewRecord.objects.select_related("reviewer").filter(organization=org, soa_entry=entry)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(ControlReviewSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Record a periodic control review verdict",
        request=ControlReviewCreateSerializer,
        responses={201: ControlReviewSerializer},
    )
    def post(self, request: Request, slug: str, soa_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.review", org, require_operational=True)
        entry = _get_soa(org, soa_id)
        serializer = ControlReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        review = ControlReviewRecord.objects.create(
            organization=org,
            soa_entry=entry,
            reviewer=request.user,
            verdict=data["verdict"],
            notes=data["notes"].strip(),
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.control_review.recorded",
            target_type="control_review",
            target_id=review.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"soa_entry_id": str(entry.id), "verdict": review.verdict},
        )
        return Response(ControlReviewSerializer(review).data, status=status.HTTP_201_CREATED)


class RiskAssessmentListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List organizational risk assessments",
        responses={200: RiskAssessmentSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = RiskAssessment.objects.select_related("asset", "risk_owner").filter(organization=org)
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(RiskAssessmentSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Create a risk assessment",
        request=RiskAssessmentWriteSerializer,
        responses={201: RiskAssessmentSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.risk.manage", org, require_operational=True)
        serializer = RiskAssessmentWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        asset = None
        if data["asset_id"] is not None:
            asset = Asset.objects.filter(organization=org, pk=data["asset_id"]).first()
            if asset is None:
                raise ValidationError({"asset_id": ["Asset not found in this organization."]})
        risk = RiskAssessment.objects.create(
            organization=org,
            title=data["title"].strip(),
            description=data["description"].strip(),
            asset=asset,
            likelihood=data["likelihood"],
            impact=data["impact"],
            residual_risk_score=data["residual_risk_score"],
            risk_owner=request.user,
            status=data["status"],
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.risk.created",
            target_type="risk_assessment",
            target_id=risk.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"inherent_risk_score": risk.inherent_risk_score},
        )
        return Response(RiskAssessmentSerializer(risk).data, status=status.HTTP_201_CREATED)


class RiskAssessmentDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Compliance"], summary="Get risk assessment", responses={200: RiskAssessmentSerializer})
    def get(self, request: Request, slug: str, risk_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        return Response(RiskAssessmentSerializer(_get_risk(org, risk_id)).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Update risk assessment",
        request=RiskAssessmentWriteSerializer,
        responses={200: RiskAssessmentSerializer},
    )
    def patch(self, request: Request, slug: str, risk_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.risk.manage", org, require_operational=True)
        risk = _get_risk(org, risk_id)
        serializer = RiskAssessmentWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "asset_id" in data:
            if data["asset_id"] is None:
                risk.asset = None
            else:
                asset = Asset.objects.filter(organization=org, pk=data["asset_id"]).first()
                if asset is None:
                    raise ValidationError({"asset_id": ["Asset not found in this organization."]})
                risk.asset = asset
        for field in ("title", "description", "likelihood", "impact", "residual_risk_score", "status"):
            if field in data:
                val = data[field].strip() if field in {"title", "description"} else data[field]
                setattr(risk, field, val)
        risk.save()
        return Response(RiskAssessmentSerializer(risk).data)


class RiskTreatmentPlanListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List Risk Treatment Plans (RTPs)",
        responses={200: RiskTreatmentPlanSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = (
            RiskTreatmentPlan.objects.select_related("risk", "owner")
            .prefetch_related("linked_controls")
            .filter(organization=org)
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(RiskTreatmentPlanSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Create a Risk Treatment Plan",
        request=RiskTreatmentPlanCreateSerializer,
        responses={201: RiskTreatmentPlanSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.risk.manage", org, require_operational=True)
        serializer = RiskTreatmentPlanCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        risk = _get_risk(org, data["risk_id"])
        controls = list(Control.objects.filter(pk__in=data["linked_control_ids"]))
        if len(controls) != len(set(data["linked_control_ids"])):
            raise ValidationError({"linked_control_ids": ["One or more controls were not found."]})
        with transaction.atomic():
            rtp = RiskTreatmentPlan.objects.create(
                organization=org,
                risk=risk,
                strategy=data["strategy"],
                treatment_actions=data["treatment_actions"].strip(),
                owner=request.user,
                target_date=data["target_date"],
                status=data["status"],
            )
            if controls:
                rtp.linked_controls.set(controls)
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.rtp.created",
            target_type="risk_treatment_plan",
            target_id=rtp.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"risk_id": str(risk.id), "strategy": rtp.strategy},
        )
        return Response(RiskTreatmentPlanSerializer(rtp).data, status=status.HTTP_201_CREATED)


class PersonalDataBreachListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="List GDPR Art. 33(5) internal breach register records",
        responses={200: PersonalDataBreachSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        qs = PersonalDataBreachRecord.objects.select_related("incident", "assessed_by").filter(
            organization=org
        )
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(PersonalDataBreachSerializer(page, many=True).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Create a conditional personal-data breach assessment (72h clock applies conditionally)",
        request=PersonalDataBreachWriteSerializer,
        responses={201: PersonalDataBreachSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.breach.manage", org, require_operational=True)
        serializer = PersonalDataBreachWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        incident_id = data.get("incident_id")
        if incident_id is None:
            raise ValidationError({"incident_id": ["incident_id is required."]})
        incident = Incident.objects.filter(organization=org, pk=incident_id).first()
        if incident is None:
            raise ValidationError({"incident_id": ["Incident not found in this organization."]})
        record = PersonalDataBreachRecord.objects.create(
            organization=org,
            incident=incident,
            is_personal_data_breach=data.get("is_personal_data_breach"),
            gdpr_scope_applies=data.get("gdpr_scope_applies"),
            risk_to_rights_and_freedoms=data.get("risk_to_rights_and_freedoms"),
            high_risk_to_individuals=data.get("high_risk_to_individuals"),
            awareness_at=data["awareness_at"],
            art33_decision_rationale=data["art33_decision_rationale"].strip(),
            supervisory_notice_status=data["supervisory_notice_status"],
            art34_data_subject_notice_status=data["art34_data_subject_notice_status"],
            affected_data_summary=data["affected_data_summary"].strip(),
            containment_and_remediation=data["containment_and_remediation"].strip(),
            assessed_by=request.user,
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.breach_record.created",
            target_type="personal_data_breach_record",
            target_id=record.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={
                "incident_id": str(incident.id),
                "art33_deadline_populated": record.art33_notification_deadline is not None,
            },
        )
        return Response(PersonalDataBreachSerializer(record).data, status=status.HTTP_201_CREATED)


class PersonalDataBreachDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Compliance"],
        summary="Retrieve a breach register record",
        responses={200: PersonalDataBreachSerializer},
    )
    def get(self, request: Request, slug: str, breach_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.view", org, require_operational=False)
        return Response(PersonalDataBreachSerializer(_get_breach(org, breach_id)).data)

    @extend_schema(
        tags=["Compliance"],
        summary="Update breach assessment (recomputes conditional Art. 33 deadline)",
        request=PersonalDataBreachWriteSerializer,
        responses={200: PersonalDataBreachSerializer},
    )
    def patch(self, request: Request, slug: str, breach_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        require_permission(request.user, "compliance.breach.manage", org, require_operational=True)
        record = _get_breach(org, breach_id)
        serializer = PersonalDataBreachWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        for field in (
            "is_personal_data_breach",
            "gdpr_scope_applies",
            "risk_to_rights_and_freedoms",
            "high_risk_to_individuals",
            "awareness_at",
            "art33_decision_rationale",
            "supervisory_notice_status",
            "art34_data_subject_notice_status",
            "affected_data_summary",
            "containment_and_remediation",
        ):
            if field in data:
                val = data[field].strip() if isinstance(data[field], str) else data[field]
                setattr(record, field, val)
        record.assessed_by = request.user
        record.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="compliance.breach_record.updated",
            target_type="personal_data_breach_record",
            target_id=record.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"art33_deadline_populated": record.art33_notification_deadline is not None},
        )
        return Response(PersonalDataBreachSerializer(record).data)
