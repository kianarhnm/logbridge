"""DRF API views for Organization Collaboration, External Expert Workspace, and Knowledge Base."""

from __future__ import annotations

import uuid

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount, IsVerifiedAccount
from apps.collaboration.serializers import (
    CollaborationAccessGrantSerializer,
    CollaborationCompleteSerializer,
    CollaborationCreateSerializer,
    CollaborationInviteSerializer,
    CollaborationMessageCreateSerializer,
    CollaborationMessageSerializer,
    CollaborationProposalOrgSerializer,
    CollaborationRejectSerializer,
    CollaborationRequestOrgSerializer,
    CollaborationRevokeCancelSerializer,
    EvidenceScopeActionSerializer,
    EvidenceShareDetailSerializer,
    EvidenceShareSummarySerializer,
    ExpertCollaborationSerializer,
    ExpertDiscoverySerializer,
    ExpertMatchCriteriaSerializer,
    ExpertOwnProfileSerializer,
    ExpertProfileWriteSerializer,
    ExpertProposalOwnSerializer,
    ExpertProposalSubmitSerializer,
    ExpertResolutionSubmitSerializer,
    KnowledgeArticleCreateSerializer,
    KnowledgeArticleOrgSerializer,
    KnowledgeArticlePublishSerializer,
    MarketplaceOpportunitySerializer,
    MarketplacePublishSerializer,
    OrganizationProposalDecisionSerializer,
    OrganizationResolutionReviewSerializer,
    PublicKnowledgeArticleSerializer,
    SkillSerializer,
    serialize_expert_match_response,
)
from apps.collaboration.services import (
    accept_collaboration_invitation,
    accept_collaboration_proposal,
    approve_evidence_share,
    approve_knowledge_article,
    cancel_collaboration_request,
    complete_collaboration_request,
    create_collaboration_request,
    create_knowledge_article,
    decline_collaboration_proposal,
    discover_experts_by_skill,
    get_collaboration_request_for_org,
    get_expert_approved_evidence_share,
    get_expert_collaboration_detail,
    get_expert_profile_for_user,
    get_marketplace_opportunity_detail_for_expert,
    get_org_knowledge_article,
    get_public_knowledge_article,
    invite_expert_to_collaboration,
    list_collaboration_messages_for_expert,
    list_collaboration_messages_for_org,
    list_collaboration_proposals_for_org,
    list_collaboration_requests,
    list_evidence_shares_for_org,
    list_expert_collaborations,
    list_expert_invitations,
    list_marketplace_opportunities_for_expert,
    list_org_knowledge_articles,
    list_own_expert_proposals,
    list_public_knowledge_articles,
    list_skill_catalog,
    post_collaboration_message_for_expert,
    post_collaboration_message_for_org,
    preview_evidence_for_collaboration,
    publish_collaboration_to_marketplace,
    publish_knowledge_article,
    recommend_experts_for_collaboration,
    recommend_experts_for_incident,
    register_or_update_expert_profile,
    reject_collaboration_invitation,
    review_expert_resolution,
    revoke_collaboration_access,
    submit_expert_proposal,
    submit_expert_resolution,
    withdraw_expert_proposal,
)
from apps.core.pagination import StandardResultsSetPagination
from apps.organizations.tenancy import resolve_organization_for_user


def _get_correlation_id(request: Request) -> str:
    return (
        request.headers.get("X-Correlation-ID")
        or request.headers.get("X-Request-ID")
        or ""
    ).strip()[:128]


def _parse_optional_uuid(raw_value: str | None, param_name: str) -> uuid.UUID | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return uuid.UUID(raw_value.strip())
    except ValueError as exc:
        raise ValidationError({param_name: [f"Query parameter '{param_name}' must be a valid UUID."]}) from exc


def _paginated_or_list_response(
    *,
    request: Request,
    items: list[object],
    serializer_cls: type,
) -> Response:
    if "page" in request.query_params or "page_size" in request.query_params:
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(items, request)
        if page is not None:
            return paginator.get_paginated_response(serializer_cls(page, many=True).data)
    return Response({"results": serializer_cls(items, many=True).data}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Organization-Scoped Collaboration Views (/api/v1/organizations/<slug>/...)
# ---------------------------------------------------------------------------


class OrganizationExpertDiscoveryView(APIView):
    """Discover eligible external experts by normalized skill tags inside an organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Discover eligible external experts by skills",
        parameters=[
            OpenApiParameter(name="skill", type=str, required=False),
            OpenApiParameter(name="skills", type=str, required=False),
            OpenApiParameter(name="availability_status", type=str, required=False),
            OpenApiParameter(name="incident_id", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: ExpertDiscoverySerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        skill_slugs: list[str] = []
        single_skill = request.query_params.get("skill")
        if single_skill:
            skill_slugs.append(single_skill)
        multi_skills = request.query_params.get("skills")
        if multi_skills:
            skill_slugs.extend([s for s in multi_skills.split(",") if s.strip()])

        experts = discover_experts_by_skill(
            organization=org,
            actor=request.user,
            skill_slugs=skill_slugs or None,
            availability_status=request.query_params.get("availability_status"),
            incident_id=_parse_optional_uuid(request.query_params.get("incident_id"), "incident_id"),
            search=request.query_params.get("search"),
        )
        return Response(
            {"results": ExpertDiscoverySerializer(experts, many=True).data},
            status=status.HTTP_200_OK,
        )


def _parse_match_query_params(request: Request) -> dict[str, object]:
    raw_skills = request.query_params.get("skills")
    skill_slugs: list[str] | None = None
    if raw_skills is not None:
        skill_slugs = [s.strip() for s in raw_skills.split(",") if s.strip()]

    raw_techs = request.query_params.get("technologies")
    techs: list[str] | None = None
    if raw_techs is not None:
        techs = [s.strip() for s in raw_techs.split(",") if s.strip()]

    payload: dict[str, object] = {}
    if skill_slugs is not None:
        payload["required_skill_slugs"] = skill_slugs
    if techs is not None:
        payload["required_technologies"] = techs
    if "min_experience_years" in request.query_params and request.query_params.get("min_experience_years", "").strip():
        payload["minimum_experience_years"] = request.query_params.get("min_experience_years")
    if "require_verified_skills" in request.query_params:
        raw_ver = (request.query_params.get("require_verified_skills") or "").strip().lower()
        if raw_ver in {"true", "1", "yes"}:
            payload["require_verified_skills"] = True
        elif raw_ver in {"false", "0", "no"}:
            payload["require_verified_skills"] = False
    if request.query_params.get("availability_status"):
        payload["availability_status"] = request.query_params.get("availability_status")
    if "include_unavailable" in request.query_params:
        payload["include_unavailable"] = (request.query_params.get("include_unavailable") or "").strip().lower() in {"true", "1", "yes"}
    if "limit" in request.query_params and request.query_params.get("limit", "").strip():
        payload["limit"] = request.query_params.get("limit")
    serializer = ExpertMatchCriteriaSerializer(data=payload)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


class OrganizationIncidentExpertMatchView(APIView):
    """Recommend & explain external experts for an incident without auto-granting access."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Collaboration"], summary="Recommend matched experts for an incident")
    def get(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        criteria = _parse_match_query_params(request)
        match_payload = recommend_experts_for_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            **criteria,
        )
        return Response(serialize_expert_match_response(match_payload), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Collaboration"],
        summary="Recommend matched experts for an incident using explicit criteria",
        request=ExpertMatchCriteriaSerializer,
    )
    def post(self, request: Request, slug: str, incident_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ExpertMatchCriteriaSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        match_payload = recommend_experts_for_incident(
            organization=org,
            actor=request.user,
            incident_id=incident_id,
            **serializer.validated_data,
        )
        return Response(serialize_expert_match_response(match_payload), status=status.HTTP_200_OK)


class OrganizationCollaborationExpertMatchView(APIView):
    """Recommend & explain external experts for a collaboration request without auto-granting access."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Collaboration"], summary="Recommend matched experts for a collaboration request")
    def get(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        criteria = _parse_match_query_params(request)
        match_payload = recommend_experts_for_collaboration(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            **criteria,
        )
        return Response(serialize_expert_match_response(match_payload), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Collaboration"],
        summary="Recommend matched experts for a collaboration request using explicit criteria",
        request=ExpertMatchCriteriaSerializer,
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = ExpertMatchCriteriaSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        match_payload = recommend_experts_for_collaboration(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            **serializer.validated_data,
        )
        return Response(serialize_expert_match_response(match_payload), status=status.HTTP_200_OK)


class OrganizationCollaborationListCreateView(APIView):
    """List incident-scoped collaboration requests or create a new request."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="List organization collaboration requests",
        parameters=[
            OpenApiParameter(name="incident_id", type=str, required=False),
            OpenApiParameter(name="status", type=str, required=False),
        ],
        responses={200: CollaborationRequestOrgSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        items = list_collaboration_requests(
            organization=org,
            actor=request.user,
            incident_id=_parse_optional_uuid(request.query_params.get("incident_id"), "incident_id"),
            status_filter=request.query_params.get("status"),
        )
        return _paginated_or_list_response(
            request=request,
            items=items,
            serializer_cls=CollaborationRequestOrgSerializer,
        )

    @extend_schema(
        tags=["Collaboration"],
        summary="Create incident collaboration request",
        request=CollaborationCreateSerializer,
        responses={201: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        collab = create_collaboration_request(
            organization=org,
            actor=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationCollaborationDetailView(APIView):
    """Retrieve a single collaboration request inside {slug}."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Retrieve organization collaboration detail",
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def get(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        collab = get_collaboration_request_for_org(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationInviteView(APIView):
    """Invite a selected eligible expert to a draft/requested collaboration."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Invite external expert to collaboration",
        request=CollaborationInviteSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        collab = invite_expert_to_collaboration(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationEvidencePreviewView(APIView):
    """Preview sanitized evidence snapshot before explicit sharing approval."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Preview sanitized evidence before sharing",
        request=EvidenceScopeActionSerializer,
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = EvidenceScopeActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        preview = preview_evidence_for_collaboration(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            shared_scope=serializer.validated_data.get("shared_scope"),
            correlation_id=_get_correlation_id(request),
        )
        return Response({"preview": preview}, status=status.HTTP_200_OK)


class OrganizationEvidenceShareView(APIView):
    """List approved evidence share versions or approve a new immutable snapshot."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="List approved evidence shares for collaboration",
        responses={200: EvidenceShareSummarySerializer(many=True)},
    )
    def get(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        shares = list_evidence_shares_for_org(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
        )
        return Response(
            {"results": EvidenceShareSummarySerializer(shares, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Collaboration"],
        summary="Approve and freeze immutable sanitized evidence snapshot",
        request=EvidenceScopeActionSerializer,
        responses={201: EvidenceShareDetailSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = EvidenceScopeActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        share = approve_evidence_share(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            shared_scope=serializer.validated_data.get("shared_scope"),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"evidence_share": EvidenceShareDetailSerializer(share).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationCollaborationMessagesView(APIView):
    """Read or post sanitized messages in an organization collaboration room."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="List collaboration room messages (organization)",
        responses={200: CollaborationMessageSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        messages = list_collaboration_messages_for_org(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
        )
        return Response(
            {"results": CollaborationMessageSerializer(messages, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Collaboration"],
        summary="Post collaboration room message (organization)",
        request=CollaborationMessageCreateSerializer,
        responses={201: CollaborationMessageSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationMessageCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        msg = post_collaboration_message_for_org(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"message": CollaborationMessageSerializer(msg).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationCollaborationReviewResolutionView(APIView):
    """Review an expert-submitted resolution proposal inside an organization."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Review expert resolution proposal",
        request=OrganizationResolutionReviewSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OrganizationResolutionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        collab = review_expert_resolution(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationRevokeAccessView(APIView):
    """Immediately revoke an external expert's active collaboration grant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Revoke external expert collaboration access immediately",
        request=CollaborationRevokeCancelSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationRevokeCancelSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab = revoke_collaboration_access(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationCancelView(APIView):
    """Cancel a collaboration request and revoke any active external grant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Cancel collaboration request",
        request=CollaborationRevokeCancelSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationRevokeCancelSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab = cancel_collaboration_request(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationCompleteView(APIView):
    """Complete a collaboration request cleanly and terminate active grants."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Complete collaboration and terminate external access",
        request=CollaborationCompleteSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = CollaborationCompleteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab = complete_collaboration_request(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            note=serializer.validated_data.get("note", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Controlled Knowledge Base Organization Views
# ---------------------------------------------------------------------------


class OrganizationKnowledgeArticleListCreateView(APIView):
    """List organization knowledge articles or create a new draft article."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="List organization knowledge articles",
        parameters=[
            OpenApiParameter(name="status", type=str, required=False),
            OpenApiParameter(name="visibility", type=str, required=False),
            OpenApiParameter(name="source_incident_id", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: KnowledgeArticleOrgSerializer(many=True)},
    )
    def get(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        articles = list_org_knowledge_articles(
            organization=org,
            actor=request.user,
            status_filter=request.query_params.get("status"),
            visibility_filter=request.query_params.get("visibility"),
            source_incident_id=_parse_optional_uuid(
                request.query_params.get("source_incident_id"),
                "source_incident_id",
            ),
            search=request.query_params.get("search"),
        )
        return _paginated_or_list_response(
            request=request,
            items=articles,
            serializer_cls=KnowledgeArticleOrgSerializer,
        )

    @extend_schema(
        tags=["Knowledge"],
        summary="Create organization knowledge article draft",
        request=KnowledgeArticleCreateSerializer,
        responses={201: KnowledgeArticleOrgSerializer()},
    )
    def post(self, request: Request, slug: str) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = KnowledgeArticleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        article = create_knowledge_article(
            organization=org,
            actor=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"article": KnowledgeArticleOrgSerializer(article).data},
            status=status.HTTP_201_CREATED,
        )


class OrganizationKnowledgeArticleDetailView(APIView):
    """Retrieve a single organization knowledge article."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="Retrieve organization knowledge article",
        responses={200: KnowledgeArticleOrgSerializer()},
    )
    def get(self, request: Request, slug: str, article_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        article = get_org_knowledge_article(
            organization=org,
            actor=request.user,
            article_id=article_id,
        )
        return Response(
            {"article": KnowledgeArticleOrgSerializer(article).data},
            status=status.HTTP_200_OK,
        )


class OrganizationKnowledgeArticleApproveView(APIView):
    """Approve a draft knowledge article for publication."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="Approve draft knowledge article",
        responses={200: KnowledgeArticleOrgSerializer()},
    )
    def post(self, request: Request, slug: str, article_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        article = approve_knowledge_article(
            organization=org,
            actor=request.user,
            article_id=article_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"article": KnowledgeArticleOrgSerializer(article).data},
            status=status.HTTP_200_OK,
        )


class OrganizationKnowledgeArticlePublishView(APIView):
    """Publish an approved knowledge article privately or publicly (with strict sanitization)."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="Publish approved knowledge article",
        request=KnowledgeArticlePublishSerializer,
        responses={200: KnowledgeArticleOrgSerializer()},
    )
    def post(self, request: Request, slug: str, article_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = KnowledgeArticlePublishSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        article = publish_knowledge_article(
            organization=org,
            actor=request.user,
            article_id=article_id,
            visibility=serializer.validated_data["visibility"],
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"article": KnowledgeArticleOrgSerializer(article).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# External Expert Workspace Views (/api/v1/expert/...)
# ---------------------------------------------------------------------------


class SkillCatalogListView(APIView):
    """List normalized Skill tags for authenticated users."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Expert"], summary="List skill tags", responses={200: SkillSerializer(many=True)})
    def get(self, request: Request) -> Response:
        skills = list_skill_catalog(search=request.query_params.get("search"))
        return Response({"results": SkillSerializer(skills, many=True).data}, status=status.HTTP_200_OK)


class ExpertProfileView(APIView):
    """Retrieve, register, or update caller's external ExpertProfile."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(tags=["Expert"], summary="Get own expert profile", responses={200: ExpertOwnProfileSerializer()})
    def get(self, request: Request) -> Response:
        profile = get_expert_profile_for_user(user=request.user)
        return Response(
            {"expert_profile": ExpertOwnProfileSerializer(profile).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Expert"],
        summary="Register or update own expert profile",
        request=ExpertProfileWriteSerializer,
        responses={200: ExpertOwnProfileSerializer(), 201: ExpertOwnProfileSerializer()},
    )
    def post(self, request: Request) -> Response:
        serializer = ExpertProfileWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile, created = register_or_update_expert_profile(
            user=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"expert_profile": ExpertOwnProfileSerializer(profile).data},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Expert"],
        summary="Update own expert profile",
        request=ExpertProfileWriteSerializer,
        responses={200: ExpertOwnProfileSerializer()},
    )
    def patch(self, request: Request) -> Response:
        serializer = ExpertProfileWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        profile, _ = register_or_update_expert_profile(
            user=request.user,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"expert_profile": ExpertOwnProfileSerializer(profile).data},
            status=status.HTTP_200_OK,
        )


class ExpertInvitationListView(APIView):
    """List pending collaboration invitations addressed to caller's ExpertProfile."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="List expert collaboration invitations",
        responses={200: ExpertCollaborationSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        items = list_expert_invitations(user=request.user)
        return Response(
            {"results": ExpertCollaborationSerializer(items, many=True).data},
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationListView(APIView):
    """List collaborations granted to caller's ExpertProfile."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="List granted collaborations for expert",
        responses={200: ExpertCollaborationSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        items = list_expert_collaborations(user=request.user)
        return Response(
            {"results": ExpertCollaborationSerializer(items, many=True).data},
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationDetailView(APIView):
    """Retrieve a granted or pending collaboration for the authenticated expert."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Get granted collaboration detail",
        responses={200: ExpertCollaborationSerializer()},
    )
    def get(self, request: Request, collab_id: uuid.UUID) -> Response:
        collab, grant = get_expert_collaboration_detail(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "collaboration": ExpertCollaborationSerializer(collab).data,
                "grant": CollaborationAccessGrantSerializer(grant).data if grant else None,
            },
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationAcceptView(APIView):
    """Accept a pending collaboration invitation and activate time-bounded grant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Accept collaboration invitation",
        responses={200: ExpertCollaborationSerializer()},
    )
    def post(self, request: Request, collab_id: uuid.UUID) -> Response:
        collab, grant = accept_collaboration_invitation(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {
                "collaboration": ExpertCollaborationSerializer(collab).data,
                "grant": CollaborationAccessGrantSerializer(grant).data,
            },
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationRejectView(APIView):
    """Reject a pending collaboration invitation."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Reject collaboration invitation",
        request=CollaborationRejectSerializer,
        responses={200: ExpertCollaborationSerializer()},
    )
    def post(self, request: Request, collab_id: uuid.UUID) -> Response:
        serializer = CollaborationRejectSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab = reject_collaboration_invitation(
            user=request.user,
            collab_id=collab_id,
            reason=serializer.validated_data.get("reason", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"collaboration": ExpertCollaborationSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationEvidenceView(APIView):
    """Retrieve ONLY the active explicitly approved sanitized EvidenceShare snapshot."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Retrieve approved sanitized evidence snapshot",
        responses={200: EvidenceShareDetailSerializer()},
    )
    def get(self, request: Request, collab_id: uuid.UUID) -> Response:
        share = get_expert_approved_evidence_share(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"evidence_share": EvidenceShareDetailSerializer(share).data if share else None},
            status=status.HTTP_200_OK,
        )


class ExpertCollaborationMessagesView(APIView):
    """Read or post sanitized messages inside an active granted collaboration room."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="List collaboration room messages (expert)",
        responses={200: CollaborationMessageSerializer(many=True)},
    )
    def get(self, request: Request, collab_id: uuid.UUID) -> Response:
        messages = list_collaboration_messages_for_expert(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"results": CollaborationMessageSerializer(messages, many=True).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=["Expert"],
        summary="Post collaboration room message (expert)",
        request=CollaborationMessageCreateSerializer,
        responses={201: CollaborationMessageSerializer()},
    )
    def post(self, request: Request, collab_id: uuid.UUID) -> Response:
        serializer = CollaborationMessageCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        msg = post_collaboration_message_for_expert(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"message": CollaborationMessageSerializer(msg).data},
            status=status.HTTP_201_CREATED,
        )


class ExpertCollaborationSubmitResolutionView(APIView):
    """Submit proposed root cause, remediation steps, and resolution summary."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Submit expert resolution proposal",
        request=ExpertResolutionSubmitSerializer,
        responses={200: ExpertCollaborationSerializer()},
    )
    def post(self, request: Request, collab_id: uuid.UUID) -> Response:
        serializer = ExpertResolutionSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        collab = submit_expert_resolution(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"collaboration": ExpertCollaborationSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Public Sanitized Knowledge Base Views (/api/v1/knowledge/...)
# ---------------------------------------------------------------------------


class PublicKnowledgeArticleListView(APIView):
    """Read-only list of published PUBLIC sanitized knowledge articles for authenticated users."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="List published public knowledge articles",
        parameters=[
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="module", type=str, required=False),
        ],
        responses={200: PublicKnowledgeArticleSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        articles = list_public_knowledge_articles(
            search=request.query_params.get("search"),
            module=request.query_params.get("module"),
        )
        return _paginated_or_list_response(
            request=request,
            items=articles,
            serializer_cls=PublicKnowledgeArticleSerializer,
        )


class PublicKnowledgeArticleDetailView(APIView):
    """Read-only retrieval of a single published PUBLIC sanitized knowledge article."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Knowledge"],
        summary="Get published public knowledge article",
        responses={200: PublicKnowledgeArticleSerializer()},
    )
    def get(self, request: Request, article_id: uuid.UUID) -> Response:
        article = get_public_knowledge_article(article_id=article_id)
        return Response(
            {"article": PublicKnowledgeArticleSerializer(article).data},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Phase 3.1 — Open Expert Marketplace & Proposal Selection Views
# ---------------------------------------------------------------------------


class OrganizationCollaborationPublishMarketplaceView(APIView):
    """Publish a sanitized collaboration request to verified marketplace experts."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Publish collaboration request to verified expert marketplace",
        request=MarketplacePublishSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = MarketplacePublishSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab = publish_collaboration_to_marketplace(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"collaboration": CollaborationRequestOrgSerializer(collab).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationProposalListView(APIView):
    """List submitted expert proposals on a collaboration request."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="List expert proposals for collaboration request",
        responses={200: CollaborationProposalOrgSerializer(many=True)},
    )
    def get(self, request: Request, slug: str, collab_id: uuid.UUID) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        proposals = list_collaboration_proposals_for_org(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
        )
        return Response(
            {"results": CollaborationProposalOrgSerializer(proposals, many=True).data},
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationProposalAcceptView(APIView):
    """Accept one winning proposal, decline competitors, and issue CollaborationAccessGrant."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Accept expert proposal and activate collaboration",
        request=OrganizationProposalDecisionSerializer,
        responses={200: CollaborationRequestOrgSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        collab_id: uuid.UUID,
        proposal_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OrganizationProposalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        collab, proposal, grant = accept_collaboration_proposal(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            proposal_id=proposal_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {
                "collaboration": CollaborationRequestOrgSerializer(collab).data,
                "proposal": CollaborationProposalOrgSerializer(proposal).data,
                "grant": CollaborationAccessGrantSerializer(grant).data,
            },
            status=status.HTTP_200_OK,
        )


class OrganizationCollaborationProposalDeclineView(APIView):
    """Decline a submitted expert proposal."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Collaboration"],
        summary="Decline expert proposal",
        request=OrganizationProposalDecisionSerializer,
        responses={200: CollaborationProposalOrgSerializer()},
    )
    def post(
        self,
        request: Request,
        slug: str,
        collab_id: uuid.UUID,
        proposal_id: uuid.UUID,
    ) -> Response:
        org, _ = resolve_organization_for_user(user=request.user, slug=slug)
        serializer = OrganizationProposalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        proposal = decline_collaboration_proposal(
            organization=org,
            actor=request.user,
            collab_id=collab_id,
            proposal_id=proposal_id,
            comment=serializer.validated_data.get("comment", ""),
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"proposal": CollaborationProposalOrgSerializer(proposal).data},
            status=status.HTTP_200_OK,
        )


class ExpertMarketplaceOpportunityListView(APIView):
    """List open marketplace opportunities with approved sanitized EvidenceShare snapshots."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="List open sanitized marketplace opportunities",
        parameters=[
            OpenApiParameter(name="module", type=str, required=False),
            OpenApiParameter(name="skill", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: MarketplaceOpportunitySerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        items = list_marketplace_opportunities_for_expert(
            user=request.user,
            module=request.query_params.get("module"),
            skill_slug=request.query_params.get("skill"),
            search=request.query_params.get("search"),
        )
        return _paginated_or_list_response(
            request=request,
            items=items,
            serializer_cls=MarketplaceOpportunitySerializer,
        )


class ExpertMarketplaceOpportunityDetailView(APIView):
    """Retrieve sanitized open opportunity detail + approved EvidenceShare snapshot."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Get sanitized marketplace opportunity detail",
        responses={200: MarketplaceOpportunitySerializer()},
    )
    def get(self, request: Request, collab_id: uuid.UUID) -> Response:
        collab, share, own_proposal = get_marketplace_opportunity_detail_for_expert(
            user=request.user,
            collab_id=collab_id,
        )
        return Response(
            {
                "opportunity": MarketplaceOpportunitySerializer(collab).data,
                "evidence_share": EvidenceShareDetailSerializer(share).data,
                "own_proposal": ExpertProposalOwnSerializer(own_proposal).data
                if own_proposal
                else None,
            },
            status=status.HTTP_200_OK,
        )


class ExpertOpportunityProposalSubmitView(APIView):
    """Submit a proposal on an open sanitized marketplace opportunity."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Submit expert proposal on open opportunity",
        request=ExpertProposalSubmitSerializer,
        responses={201: ExpertProposalOwnSerializer()},
    )
    def post(self, request: Request, collab_id: uuid.UUID) -> Response:
        serializer = ExpertProposalSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        proposal = submit_expert_proposal(
            user=request.user,
            collab_id=collab_id,
            correlation_id=_get_correlation_id(request),
            **serializer.validated_data,
        )
        return Response(
            {"proposal": ExpertProposalOwnSerializer(proposal).data},
            status=status.HTTP_201_CREATED,
        )


class ExpertOwnProposalListView(APIView):
    """List proposals submitted by caller's ExpertProfile."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="List own expert proposals",
        responses={200: ExpertProposalOwnSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        items = list_own_expert_proposals(user=request.user)
        return Response(
            {"results": ExpertProposalOwnSerializer(items, many=True).data},
            status=status.HTTP_200_OK,
        )


class ExpertOwnProposalWithdrawView(APIView):
    """Withdraw a pending submitted proposal owned by caller."""

    permission_classes = [IsAuthenticated, IsEligibleAccount, IsVerifiedAccount]

    @extend_schema(
        tags=["Expert"],
        summary="Withdraw own submitted expert proposal",
        responses={200: ExpertProposalOwnSerializer()},
    )
    def post(self, request: Request, proposal_id: uuid.UUID) -> Response:
        proposal = withdraw_expert_proposal(
            user=request.user,
            proposal_id=proposal_id,
            correlation_id=_get_correlation_id(request),
        )
        return Response(
            {"proposal": ExpertProposalOwnSerializer(proposal).data},
            status=status.HTTP_200_OK,
        )

