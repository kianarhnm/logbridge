"""Organization-scoped REST API (serializers, services, views) for Asset Management.

Endpoints mounted under /api/v1/organizations/<slug>/:
- GET/POST   assets/
- GET/PATCH  assets/<uuid:asset_id>/
- POST       assets/<uuid:asset_id>/lifecycle/
- GET/POST   assets/<uuid:asset_id>/relationships/
- GET/POST   incidents/<uuid:incident_id>/assets/
- DELETE     incidents/<uuid:incident_id>/assets/<uuid:asset_id>/
"""

from __future__ import annotations

import uuid
from typing import Any

from django.db import transaction
from django.http import Http404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.core.pagination import StandardResultsSetPagination
from apps.incidents.models import Incident, IncidentAssetLink
from apps.organizations.models import Organization
from apps.organizations.tenancy import resolve_organization_for_user
from apps.rbac.engine import has_permission, require_permission
from apps.rbac.models import AuthorizationAuditLog
from apps.rbac.services import record_authorization_audit
from apps.services.models import Asset, AssetRelationship, Environment, Service


def _corr_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _require_asset_perm(actor: Any, perm_code: str, org: Organization, *, operational: bool = False) -> None:
    require_permission(actor, perm_code, org, require_operational=operational)


def _get_asset_for_org(org: Organization, asset_id: uuid.UUID) -> Asset:
    asset = (
        Asset.objects.select_related("service", "environment", "business_owner", "technical_owner")
        .filter(organization=org, pk=asset_id)
        .first()
    )
    if asset is None:
        raise Http404("Asset not found.")
    return asset


class AssetSerializer(serializers.ModelSerializer):
    service_slug = serializers.CharField(source="service.slug", read_only=True, default=None)
    environment_slug = serializers.CharField(source="environment.slug", read_only=True, default=None)
    business_owner_email = serializers.EmailField(source="business_owner.email", read_only=True, default=None)
    technical_owner_email = serializers.EmailField(source="technical_owner.email", read_only=True, default=None)

    class Meta:
        model = Asset
        fields = [
            "id",
            "organization",
            "service",
            "service_slug",
            "environment",
            "environment_slug",
            "canonical_module",
            "name",
            "asset_type",
            "hostname",
            "primary_ip",
            "mac_address",
            "asset_tag",
            "serial_number",
            "location_rack",
            "operating_system",
            "os_version",
            "db_engine",
            "db_version",
            "vendor",
            "criticality",
            "data_classification",
            "contains_personal_data",
            "business_owner",
            "business_owner_email",
            "technical_owner",
            "technical_owner_email",
            "lifecycle_status",
            "warranty_expires_at",
            "eol_date",
            "attributes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class AssetCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    asset_type = serializers.ChoiceField(choices=Asset.AssetType.choices)
    canonical_module = serializers.ChoiceField(
        choices=[
            ("software", "Software"),
            ("infrastructure", "Infrastructure"),
            ("database", "Database"),
            ("network", "Network"),
            ("security", "Security"),
            ("storage_backup", "Storage & Backup"),
        ]
    )
    service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    environment_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    hostname = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    primary_ip = serializers.IPAddressField(required=False, allow_null=True, default=None)
    mac_address = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    asset_tag = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    serial_number = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    location_rack = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    operating_system = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    os_version = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    db_engine = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    db_version = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    vendor = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    criticality = serializers.ChoiceField(
        choices=Service.Criticality.choices,
        required=False,
        default=Service.Criticality.TIER_2_CORE,
    )
    data_classification = serializers.ChoiceField(
        choices=Asset.DataClassification.choices,
        required=False,
        default=Asset.DataClassification.INTERNAL,
    )
    contains_personal_data = serializers.BooleanField(required=False, default=False)
    warranty_expires_at = serializers.DateField(required=False, allow_null=True, default=None)
    eol_date = serializers.DateField(required=False, allow_null=True, default=None)
    attributes = serializers.DictField(required=False, default=dict)


class AssetUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)
    hostname = serializers.CharField(max_length=255, required=False, allow_blank=True)
    primary_ip = serializers.IPAddressField(required=False, allow_null=True)
    mac_address = serializers.CharField(max_length=32, required=False, allow_blank=True)
    location_rack = serializers.CharField(max_length=128, required=False, allow_blank=True)
    operating_system = serializers.CharField(max_length=128, required=False, allow_blank=True)
    os_version = serializers.CharField(max_length=64, required=False, allow_blank=True)
    db_engine = serializers.CharField(max_length=64, required=False, allow_blank=True)
    db_version = serializers.CharField(max_length=64, required=False, allow_blank=True)
    vendor = serializers.CharField(max_length=128, required=False, allow_blank=True)
    criticality = serializers.ChoiceField(choices=Service.Criticality.choices, required=False)
    data_classification = serializers.ChoiceField(choices=Asset.DataClassification.choices, required=False)
    contains_personal_data = serializers.BooleanField(required=False)
    warranty_expires_at = serializers.DateField(required=False, allow_null=True)
    eol_date = serializers.DateField(required=False, allow_null=True)
    attributes = serializers.DictField(required=False)


class AssetLifecycleSerializer(serializers.Serializer):
    lifecycle_status = serializers.ChoiceField(choices=Asset.LifecycleStatus.choices)


class AssetRelationshipSerializer(serializers.ModelSerializer):
    source_asset_name = serializers.CharField(source="source_asset.name", read_only=True)
    target_asset_name = serializers.CharField(source="target_asset.name", read_only=True)

    class Meta:
        model = AssetRelationship
        fields = [
            "id",
            "organization",
            "source_asset",
            "source_asset_name",
            "target_asset",
            "target_asset_name",
            "relation_type",
            "notes",
            "created_at",
        ]
        read_only_fields = fields


class AssetRelationshipCreateSerializer(serializers.Serializer):
    target_asset_id = serializers.UUIDField()
    relation_type = serializers.ChoiceField(choices=AssetRelationship.RelationType.choices)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class IncidentAssetLinkSerializer(serializers.ModelSerializer):
    asset_name = serializers.CharField(source="asset.name", read_only=True)
    asset_type = serializers.CharField(source="asset.asset_type", read_only=True)
    canonical_module = serializers.CharField(source="asset.canonical_module", read_only=True)

    class Meta:
        model = IncidentAssetLink
        fields = [
            "id",
            "organization",
            "incident",
            "asset",
            "asset_name",
            "asset_type",
            "canonical_module",
            "impact_role",
            "notes",
            "created_at",
        ]
        read_only_fields = fields


class IncidentAssetLinkCreateSerializer(serializers.Serializer):
    asset_id = serializers.UUIDField()
    impact_role = serializers.CharField(max_length=32, required=False, default="affected")
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


def _resolve_optional_service_env(
    org: Organization,
    service_id: uuid.UUID | None,
    environment_id: uuid.UUID | None,
) -> tuple[Service | None, Environment | None]:
    service = None
    environment = None
    if service_id is not None:
        service = Service.objects.filter(organization=org, pk=service_id).first()
        if service is None:
            raise ValidationError({"service_id": ["Service not found in this organization."]})
    if environment_id is not None:
        if service is None:
            raise ValidationError({"environment_id": ["environment_id requires service_id."]})
        environment = Environment.objects.filter(service=service, pk=environment_id).first()
        if environment is None:
            raise ValidationError({"environment_id": ["Environment not found for the specified service."]})
    return service, environment


class AssetListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Assets"], summary="List organization assets", responses={200: AssetSerializer(many=True)})
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.view", org)
        qs = Asset.objects.select_related(
            "service", "environment", "business_owner", "technical_owner"
        ).filter(organization=org)
        for param, field in (
            ("asset_type", "asset_type"),
            ("canonical_module", "canonical_module"),
            ("data_classification", "data_classification"),
            ("lifecycle_status", "lifecycle_status"),
            ("service_id", "service_id"),
            ("environment_id", "environment_id"),
        ):
            val = request.query_params.get(param)
            if val:
                qs = qs.filter(**{field: val.strip()})
        # Filter restricted-environment assets for callers without service/env access.
        items = [
            a
            for a in qs.order_by("name", "-created_at")[:500]
            if a.environment_id is None
            or not a.environment.is_restricted
            or has_permission(
                request.user,
                "service.view",
                org,
                resource=a.service,
                environment=a.environment,
                require_operational=False,
            )
        ]
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(items, request, view=self)
        data = AssetSerializer(page if page is not None else items, many=True).data
        return paginator.get_paginated_response(data) if page is not None else Response({"results": data})

    @extend_schema(
        tags=["Assets"],
        summary="Create an organization asset",
        request=AssetCreateSerializer,
        responses={201: AssetSerializer},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.manage", org, operational=True)
        serializer = AssetCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("data_classification") in {
            Asset.DataClassification.CONFIDENTIAL,
            Asset.DataClassification.RESTRICTED,
        } or data.get("contains_personal_data"):
            _require_asset_perm(request.user, "asset.classify", org, operational=True)
        service, env = _resolve_optional_service_env(org, data.get("service_id"), data.get("environment_id"))
        asset = Asset.objects.create(
            organization=org,
            service=service,
            environment=env,
            canonical_module=data["canonical_module"],
            name=data["name"],
            asset_type=data["asset_type"],
            hostname=data["hostname"],
            primary_ip=data["primary_ip"],
            mac_address=data["mac_address"],
            asset_tag=data["asset_tag"],
            serial_number=data["serial_number"],
            location_rack=data["location_rack"],
            operating_system=data["operating_system"],
            os_version=data["os_version"],
            db_engine=data["db_engine"],
            db_version=data["db_version"],
            vendor=data["vendor"],
            criticality=data["criticality"],
            data_classification=data["data_classification"],
            contains_personal_data=data["contains_personal_data"],
            warranty_expires_at=data["warranty_expires_at"],
            eol_date=data["eol_date"],
            attributes=data["attributes"],
        )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="asset.created",
            target_type="asset",
            target_id=asset.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={
                "asset_type": asset.asset_type,
                "canonical_module": asset.canonical_module,
                "data_classification": asset.data_classification,
            },
        )
        return Response(AssetSerializer(asset).data, status=status.HTTP_201_CREATED)


class AssetDetailView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Assets"], summary="Get asset detail", responses={200: AssetSerializer})
    def get(self, request: Request, slug: str, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.view", org)
        asset = _get_asset_for_org(org, asset_id)
        if asset.environment_id is not None and asset.environment.is_restricted:
            if not has_permission(
                request.user,
                "service.view",
                org,
                resource=asset.service,
                environment=asset.environment,
                require_operational=False,
            ):
                raise PermissionDenied("You do not have access to this restricted environment asset.")
        return Response(AssetSerializer(asset).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Assets"],
        summary="Update asset metadata",
        request=AssetUpdateSerializer,
        responses={200: AssetSerializer},
    )
    def patch(self, request: Request, slug: str, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.manage", org, operational=True)
        asset = _get_asset_for_org(org, asset_id)
        serializer = AssetUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "data_classification" in data or "contains_personal_data" in data:
            _require_asset_perm(request.user, "asset.classify", org, operational=True)
        for field, value in data.items():
            setattr(asset, field, value)
        asset.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="asset.updated",
            target_type="asset",
            target_id=asset.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"fields": sorted(data.keys())},
        )
        return Response(AssetSerializer(asset).data, status=status.HTTP_200_OK)


class AssetLifecycleView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Assets"],
        summary="Transition asset lifecycle status (no hard delete)",
        request=AssetLifecycleSerializer,
        responses={200: AssetSerializer},
    )
    def post(self, request: Request, slug: str, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.manage", org, operational=True)
        asset = _get_asset_for_org(org, asset_id)
        serializer = AssetLifecycleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        old_status = asset.lifecycle_status
        asset.lifecycle_status = serializer.validated_data["lifecycle_status"]
        asset.save()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="asset.lifecycle_changed",
            target_type="asset",
            target_id=asset.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"from": old_status, "to": asset.lifecycle_status},
        )
        return Response(AssetSerializer(asset).data, status=status.HTTP_200_OK)


class AssetRelationshipListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Assets"],
        summary="List relationships for an asset",
        responses={200: AssetRelationshipSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.view", org)
        _get_asset_for_org(org, asset_id)
        rels = list(
            AssetRelationship.objects.select_related("source_asset", "target_asset")
            .filter(organization=org, source_asset_id=asset_id)
            .order_by("-created_at")
        )
        return Response({"results": AssetRelationshipSerializer(rels, many=True).data})

    @extend_schema(
        tags=["Assets"],
        summary="Create a directed asset relationship",
        request=AssetRelationshipCreateSerializer,
        responses={201: AssetRelationshipSerializer},
    )
    def post(self, request: Request, slug: str, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "asset.manage", org, operational=True)
        source = _get_asset_for_org(org, asset_id)
        serializer = AssetRelationshipCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = Asset.objects.filter(
            organization=org, pk=serializer.validated_data["target_asset_id"]
        ).first()
        if target is None:
            raise ValidationError({"target_asset_id": ["Target asset not found in this organization."]})
        rel = AssetRelationship.objects.create(
            organization=org,
            source_asset=source,
            target_asset=target,
            relation_type=serializer.validated_data["relation_type"],
            notes=serializer.validated_data["notes"],
        )
        return Response(AssetRelationshipSerializer(rel).data, status=status.HTTP_201_CREATED)


class IncidentAssetLinkListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Assets"],
        summary="List assets linked to an incident",
        responses={200: IncidentAssetLinkSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "incident.view", org)
        incident = Incident.objects.filter(organization=org, pk=incident_id).first()
        if incident is None:
            raise Http404("Incident not found.")
        links = list(
            IncidentAssetLink.objects.select_related("asset")
            .filter(organization=org, incident=incident)
            .order_by("-created_at")
        )
        return Response({"results": IncidentAssetLinkSerializer(links, many=True).data})

    @extend_schema(
        tags=["Assets"],
        summary="Link an org-scoped asset to an incident",
        request=IncidentAssetLinkCreateSerializer,
        responses={201: IncidentAssetLinkSerializer},
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "incident.update", org, operational=True)
        incident = Incident.objects.filter(organization=org, pk=incident_id).first()
        if incident is None:
            raise Http404("Incident not found.")
        serializer = IncidentAssetLinkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        asset = Asset.objects.filter(organization=org, pk=serializer.validated_data["asset_id"]).first()
        if asset is None:
            raise ValidationError({"asset_id": ["Asset not found in this organization."]})
        with transaction.atomic():
            link, _ = IncidentAssetLink.objects.get_or_create(
                organization=org,
                incident=incident,
                asset=asset,
                defaults={
                    "impact_role": serializer.validated_data["impact_role"],
                    "notes": serializer.validated_data["notes"],
                },
            )
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="incident.asset_linked",
            target_type="incident_asset_link",
            target_id=link.id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"incident_id": str(incident.id), "asset_id": str(asset.id)},
        )
        return Response(IncidentAssetLinkSerializer(link).data, status=status.HTTP_201_CREATED)


class IncidentAssetLinkDeleteView(APIView):
    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Assets"],
        summary="Unlink an asset from an incident",
        responses={204: OpenApiResponse(description="Asset unlinked.")},
    )
    def delete(self, request: Request, slug: str, incident_id: uuid.UUID, asset_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        _require_asset_perm(request.user, "incident.update", org, operational=True)
        link = IncidentAssetLink.objects.filter(
            organization=org, incident_id=incident_id, asset_id=asset_id
        ).first()
        if link is None:
            raise Http404("Incident-asset link not found.")
        link_id = link.id
        link.delete()
        record_authorization_audit(
            organization=org,
            actor=request.user,
            action="incident.asset_unlinked",
            target_type="incident_asset_link",
            target_id=link_id,
            outcome=AuthorizationAuditLog.Outcome.SUCCESS,
            correlation_id=_corr_id(request),
            metadata={"incident_id": str(incident_id), "asset_id": str(asset_id)},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
