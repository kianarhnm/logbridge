"""DRF serializers for Secure Expert Collaboration & Controlled Knowledge Base."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationMessage,
    CollaborationProposal,
    CollaborationRequest,
    EvidenceShare,
    ExpertProfile,
    ExpertSkillQualification,
    KnowledgeArticle,
    Skill,
)
from apps.rbac.catalog import CanonicalModule


class SkillSerializer(serializers.ModelSerializer):
    class Meta:
        model = Skill
        fields = ["id", "name", "slug", "description"]


def _serialize_expert_qualifications(obj: ExpertProfile) -> list[dict[str, Any]]:
    quals = list(obj.skill_qualifications.all())
    by_slug: dict[str, dict[str, Any]] = {}
    for q in quals:
        by_slug[q.skill.slug] = {
            "id": str(q.id),
            "skill_id": str(q.skill_id),
            "skill_name": q.skill.name,
            "skill_slug": q.skill.slug,
            "is_verified": bool(q.is_verified),
            "verified_at": q.verified_at.isoformat() if q.verified_at else None,
            "verification_note": q.verification_note,
            "years_experience": int(q.years_experience or 0),
            "proficiency_level": q.proficiency_level,
        }
    for skill in obj.skills.all():
        if skill.slug not in by_slug:
            by_slug[skill.slug] = {
                "id": None,
                "skill_id": str(skill.id),
                "skill_name": skill.name,
                "skill_slug": skill.slug,
                "is_verified": False,
                "verified_at": None,
                "verification_note": "",
                "years_experience": 0,
                "proficiency_level": ExpertSkillQualification.ProficiencyLevel.PROFICIENT,
            }
    items = list(by_slug.values())
    items.sort(key=lambda item: (0 if item["is_verified"] else 1, -item["years_experience"], item["skill_name"]))
    return items


class ExpertDiscoverySerializer(serializers.ModelSerializer):
    """Non-PII expert summary exposed to authorized organization discovery queries."""

    skills = SkillSerializer(many=True, read_only=True)
    skill_qualifications = serializers.SerializerMethodField()
    verified_skill_count = serializers.SerializerMethodField()
    expert_handle = serializers.SerializerMethodField()

    class Meta:
        model = ExpertProfile
        fields = [
            "id",
            "expert_handle",
            "headline",
            "professional_summary",
            "availability_status",
            "years_of_experience",
            "specialty_modules",
            "service_domains",
            "skills",
            "skill_qualifications",
            "verified_skill_count",
            "is_collaboration_permitted",
        ]

    def get_expert_handle(self, obj: ExpertProfile) -> str:
        local = (obj.user.email or "expert").split("@")[0]
        return f"@{local}"

    def get_skill_qualifications(self, obj: ExpertProfile) -> list[dict[str, Any]]:
        return _serialize_expert_qualifications(obj)

    def get_verified_skill_count(self, obj: ExpertProfile) -> int:
        return sum(1 for item in _serialize_expert_qualifications(obj) if item["is_verified"])


class ExpertOwnProfileSerializer(serializers.ModelSerializer):
    """Self-service profile serializer for the authenticated external expert."""

    skills = SkillSerializer(many=True, read_only=True)
    skill_qualifications = serializers.SerializerMethodField()
    email = serializers.EmailField(source="user.email", read_only=True)
    is_eligible_for_collaboration = serializers.BooleanField(read_only=True)

    class Meta:
        model = ExpertProfile
        fields = [
            "id",
            "email",
            "headline",
            "professional_summary",
            "availability_status",
            "years_of_experience",
            "specialty_modules",
            "service_domains",
            "skills",
            "skill_qualifications",
            "is_active",
            "is_collaboration_permitted",
            "is_eligible_for_collaboration",
            "created_at",
            "updated_at",
        ]

    def get_skill_qualifications(self, obj: ExpertProfile) -> list[dict[str, Any]]:
        return _serialize_expert_qualifications(obj)


class ExpertSkillQualificationWriteSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=80)
    name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    years_experience = serializers.IntegerField(min_value=0, max_value=60, required=False, default=0)
    proficiency_level = serializers.ChoiceField(
        choices=ExpertSkillQualification.ProficiencyLevel.choices,
        required=False,
        default=ExpertSkillQualification.ProficiencyLevel.PROFICIENT,
    )


class ExpertProfileWriteSerializer(serializers.Serializer):
    headline = serializers.CharField(max_length=160, required=False)
    professional_summary = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    availability_status = serializers.ChoiceField(
        choices=ExpertProfile.AvailabilityStatus.choices,
        required=False,
    )
    years_of_experience = serializers.IntegerField(min_value=0, max_value=60, required=False)
    specialty_modules = serializers.ListField(
        child=serializers.ChoiceField(choices=CanonicalModule.choices),
        required=False,
    )
    service_domains = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
    )
    skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
    )
    skill_qualifications = serializers.ListField(
        child=ExpertSkillQualificationWriteSerializer(),
        required=False,
    )


class CollaborationAccessGrantSerializer(serializers.ModelSerializer):
    expert_id = serializers.UUIDField(read_only=True)
    incident_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = CollaborationAccessGrant
        fields = [
            "id",
            "expert_id",
            "incident_id",
            "approved_scope",
            "starts_at",
            "expires_at",
            "revoked_at",
            "revocation_reason",
            "status",
            "created_at",
        ]


class EvidenceShareSummarySerializer(serializers.ModelSerializer):
    approved_by_email = serializers.EmailField(source="approved_by.email", read_only=True)

    class Meta:
        model = EvidenceShare
        fields = [
            "id",
            "version",
            "shared_scope",
            "redaction_summary",
            "content_digest",
            "approved_by_email",
            "approved_at",
            "is_active",
        ]


class EvidenceShareDetailSerializer(serializers.ModelSerializer):
    collaboration_request_id = serializers.UUIDField(read_only=True)
    incident_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = EvidenceShare
        fields = [
            "id",
            "collaboration_request_id",
            "incident_id",
            "version",
            "shared_scope",
            "shared_payload",
            "redaction_summary",
            "content_digest",
            "approved_at",
            "is_active",
        ]


class CollaborationRequestOrgSerializer(serializers.ModelSerializer):
    """Full collaboration request representation for authorized organization members."""

    organization_id = serializers.UUIDField(read_only=True)
    incident_id = serializers.UUIDField(read_only=True)
    required_skills = SkillSerializer(many=True, read_only=True)
    selected_expert = ExpertDiscoverySerializer(read_only=True)
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    incident_status = serializers.CharField(source="incident.status", read_only=True)
    incident_severity = serializers.CharField(source="incident.severity", read_only=True)
    service_id = serializers.UUIDField(source="incident.service_id", read_only=True)
    service_name = serializers.CharField(source="incident.service.name", read_only=True)
    service_slug = serializers.CharField(source="incident.service.slug", read_only=True)
    environment_id = serializers.UUIDField(source="incident.environment_id", read_only=True, allow_null=True)
    environment_name = serializers.SerializerMethodField()
    environment_slug = serializers.SerializerMethodField()
    requested_by_email = serializers.EmailField(source="requested_by.email", read_only=True)
    active_grant = serializers.SerializerMethodField()
    active_evidence_share = serializers.SerializerMethodField()
    proposal_count = serializers.SerializerMethodField()

    class Meta:
        model = CollaborationRequest
        fields = [
            "id",
            "organization_id",
            "incident_id",
            "incident_title",
            "incident_status",
            "incident_severity",
            "service_id",
            "service_name",
            "service_slug",
            "environment_id",
            "environment_name",
            "environment_slug",
            "title",
            "problem_description",
            "is_open_marketplace",
            "published_to_marketplace_at",
            "budget_summary",
            "minimum_experience_years",
            "require_verified_skills",
            "required_technologies",
            "status",
            "required_skills",
            "selected_expert",
            "requested_by_email",
            "invited_at",
            "invitation_expires_at",
            "accepted_at",
            "activated_at",
            "rejected_at",
            "rejection_reason",
            "cancelled_at",
            "completed_at",
            "resolution_status",
            "proposed_resolution_summary",
            "proposed_root_cause",
            "proposed_remediation_steps",
            "resolution_submitted_at",
            "resolution_reviewed_at",
            "resolution_review_comment",
            "active_grant",
            "active_evidence_share",
            "proposal_count",
            "created_at",
            "updated_at",
        ]

    def get_environment_name(self, obj: CollaborationRequest) -> str | None:
        return obj.incident.environment.name if obj.incident.environment_id else None

    def get_environment_slug(self, obj: CollaborationRequest) -> str | None:
        return obj.incident.environment.slug if obj.incident.environment_id else None

    def get_active_grant(self, obj: CollaborationRequest) -> dict[str, Any] | None:
        grants = sorted(obj.access_grants.all(), key=lambda g: g.created_at, reverse=True)
        latest = grants[0] if grants else None
        return CollaborationAccessGrantSerializer(latest).data if latest else None

    def get_active_evidence_share(self, obj: CollaborationRequest) -> dict[str, Any] | None:
        active = next((s for s in obj.evidence_shares.all() if s.is_active), None)
        return EvidenceShareSummarySerializer(active).data if active else None

    def get_proposal_count(self, obj: CollaborationRequest) -> int:
        return sum(1 for p in obj.proposals.all() if p.status == CollaborationProposal.Status.SUBMITTED)


class ExpertCollaborationSerializer(serializers.ModelSerializer):
    """Incident-scoped collaboration view for the invited/granted external expert (no tenant internals)."""

    incident_id = serializers.UUIDField(read_only=True)
    required_skills = SkillSerializer(many=True, read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    incident_title = serializers.CharField(source="incident.title", read_only=True)
    incident_severity = serializers.CharField(source="incident.severity", read_only=True)
    incident_status = serializers.CharField(source="incident.status", read_only=True)
    service_name = serializers.CharField(source="incident.service.name", read_only=True)
    environment_name = serializers.SerializerMethodField()
    environment_type = serializers.SerializerMethodField()
    grant = serializers.SerializerMethodField()
    active_evidence_summary = serializers.SerializerMethodField()

    class Meta:
        model = CollaborationRequest
        fields = [
            "id",
            "organization_name",
            "incident_id",
            "incident_title",
            "incident_severity",
            "incident_status",
            "service_name",
            "environment_name",
            "environment_type",
            "title",
            "problem_description",
            "is_open_marketplace",
            "published_to_marketplace_at",
            "budget_summary",
            "minimum_experience_years",
            "require_verified_skills",
            "required_technologies",
            "status",
            "required_skills",
            "invited_at",
            "invitation_expires_at",
            "accepted_at",
            "activated_at",
            "completed_at",
            "resolution_status",
            "proposed_resolution_summary",
            "proposed_root_cause",
            "proposed_remediation_steps",
            "resolution_submitted_at",
            "resolution_reviewed_at",
            "resolution_review_comment",
            "grant",
            "active_evidence_summary",
            "created_at",
        ]

    def get_environment_name(self, obj: CollaborationRequest) -> str | None:
        return obj.incident.environment.name if obj.incident.environment_id else None

    def get_environment_type(self, obj: CollaborationRequest) -> str | None:
        return obj.incident.environment.environment_type if obj.incident.environment_id else None

    def get_grant(self, obj: CollaborationRequest) -> dict[str, Any] | None:
        grants = sorted(obj.access_grants.all(), key=lambda g: g.created_at, reverse=True)
        latest = grants[0] if grants else None
        if latest is None:
            return None
        return {
            "id": str(latest.id),
            "status": latest.status,
            "starts_at": latest.starts_at,
            "expires_at": latest.expires_at,
            "revoked_at": latest.revoked_at,
            "approved_scope": latest.approved_scope,
        }

    def get_active_evidence_summary(self, obj: CollaborationRequest) -> dict[str, Any] | None:
        active = next((s for s in obj.evidence_shares.all() if s.is_active), None)
        if active is None:
            return None
        return {
            "id": str(active.id),
            "version": active.version,
            "shared_scope": active.shared_scope,
            "content_digest": active.content_digest,
            "approved_at": active.approved_at,
        }


class CollaborationCreateSerializer(serializers.Serializer):
    incident_id = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    problem_description = serializers.CharField(max_length=4000)
    required_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
        default=list,
    )
    required_technologies = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
        default=list,
    )
    minimum_experience_years = serializers.IntegerField(
        required=False,
        default=0,
        min_value=0,
        max_value=60,
    )
    require_verified_skills = serializers.BooleanField(required=False, default=False)
    selected_expert_id = serializers.UUIDField(required=False, allow_null=True)
    send_invite = serializers.BooleanField(required=False, default=False)
    invitation_expires_hours = serializers.IntegerField(
        required=False,
        default=48,
        min_value=1,
        max_value=168,
    )


class ExpertMatchCriteriaSerializer(serializers.Serializer):
    required_skill_slugs = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
    )
    required_technologies = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
    )
    minimum_experience_years = serializers.IntegerField(
        min_value=0,
        max_value=60,
        required=False,
    )
    require_verified_skills = serializers.BooleanField(required=False)
    availability_status = serializers.ChoiceField(
        choices=ExpertProfile.AvailabilityStatus.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    include_unavailable = serializers.BooleanField(required=False, default=False)
    include_weak = serializers.BooleanField(required=False, default=False)
    limit = serializers.IntegerField(min_value=1, max_value=50, required=False, default=25)


def serialize_expert_match_response(match_payload: dict[str, Any]) -> dict[str, Any]:
    serialized_results: list[dict[str, Any]] = []
    for item in match_payload.get("results", []):
        expert_obj = item["expert_obj"]
        serialized_results.append(
            {
                "expert": ExpertDiscoverySerializer(expert_obj).data,
                "match_score": item["match_score"],
                "recommendation_tier": item["recommendation_tier"],
                "is_selectable": item["is_selectable"],
                "meets_org_requirements": item["meets_org_requirements"],
                "score_breakdown": item["score_breakdown"],
                "matched_verified_skills": item["matched_verified_skills"],
                "matched_unverified_skills": item["matched_unverified_skills"],
                "missing_skills": item["missing_skills"],
                "missing_or_unverified_qualifications": item["missing_or_unverified_qualifications"],
                "unmet_requirements": item["unmet_requirements"],
                "reasons": item["reasons"],
                "warnings": item["warnings"],
                "completed_collaborations_count": item["completed_collaborations_count"],
            }
        )
    return {
        "incident_id": match_payload["incident_id"],
        "collaboration_request_id": match_payload["collaboration_request_id"],
        "has_matches": match_payload["has_matches"],
        "total_candidates_evaluated": match_payload["total_candidates_evaluated"],
        "auto_access_granted": match_payload["auto_access_granted"],
        "no_match_reason": match_payload["no_match_reason"],
        "criteria_summary": match_payload["criteria_summary"],
        "results": serialized_results,
    }


class CollaborationInviteSerializer(serializers.Serializer):
    selected_expert_id = serializers.UUIDField()
    invitation_expires_hours = serializers.IntegerField(
        required=False,
        default=48,
        min_value=1,
        max_value=168,
    )


class EvidenceScopeActionSerializer(serializers.Serializer):
    shared_scope = serializers.DictField(required=False, default=dict)


class CollaborationMessageSerializer(serializers.ModelSerializer):
    collaboration_request_id = serializers.UUIDField(read_only=True)
    sender_label = serializers.SerializerMethodField()

    class Meta:
        model = CollaborationMessage
        fields = [
            "id",
            "collaboration_request_id",
            "sender_role",
            "sender_label",
            "message_type",
            "content",
            "created_at",
        ]

    def get_sender_label(self, obj: CollaborationMessage) -> str:
        if obj.sender_role == CollaborationMessage.SenderRole.SYSTEM:
            return "LogBridge System"
        if obj.sender_role == CollaborationMessage.SenderRole.EXPERT:
            return "External Expert"
        if obj.sender is not None:
            return obj.sender.email
        return "Organization Member"


class CollaborationMessageCreateSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=4000)
    message_type = serializers.ChoiceField(
        choices=[
            CollaborationMessage.MessageType.NOTE,
            CollaborationMessage.MessageType.QUESTION,
            CollaborationMessage.MessageType.FINDING,
        ],
        required=False,
        default=CollaborationMessage.MessageType.NOTE,
    )


class CollaborationRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class CollaborationRevokeCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class CollaborationCompleteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ExpertResolutionSubmitSerializer(serializers.Serializer):
    proposed_resolution_summary = serializers.CharField(max_length=4000)
    proposed_root_cause = serializers.CharField(max_length=4000)
    proposed_remediation_steps = serializers.CharField(max_length=6000)


class OrganizationResolutionReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approve", "request_changes"])
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    complete_collaboration = serializers.BooleanField(required=False, default=False)


class KnowledgeArticleOrgSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(read_only=True)
    source_incident_id = serializers.UUIDField(read_only=True, allow_null=True)
    source_collaboration_id = serializers.UUIDField(read_only=True, allow_null=True)
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True)
    approved_by_email = serializers.EmailField(source="approved_by.email", read_only=True, allow_null=True)
    published_by_email = serializers.EmailField(source="published_by.email", read_only=True, allow_null=True)

    class Meta:
        model = KnowledgeArticle
        fields = [
            "id",
            "organization_id",
            "title",
            "problem_summary",
            "symptoms",
            "root_cause",
            "resolution_steps",
            "applicable_modules",
            "source_incident_id",
            "source_collaboration_id",
            "visibility",
            "status",
            "created_by_email",
            "approved_by_email",
            "approved_at",
            "published_by_email",
            "published_at",
            "created_at",
            "updated_at",
        ]


class PublicKnowledgeArticleSerializer(serializers.ModelSerializer):
    """Sanitized public knowledge article exposing ZERO tenant/incident identifiers."""

    class Meta:
        model = KnowledgeArticle
        fields = [
            "id",
            "title",
            "problem_summary",
            "symptoms",
            "root_cause",
            "resolution_steps",
            "applicable_modules",
            "published_at",
        ]


class KnowledgeArticleCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    problem_summary = serializers.CharField(max_length=4000)
    symptoms = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    root_cause = serializers.CharField(max_length=4000)
    resolution_steps = serializers.CharField(max_length=6000)
    applicable_modules = serializers.ListField(
        child=serializers.CharField(max_length=40),
        required=False,
        allow_null=True,
        default=None,
    )
    source_incident_id = serializers.UUIDField(required=False, allow_null=True)
    source_collaboration_id = serializers.UUIDField(required=False, allow_null=True)


class KnowledgeArticlePublishSerializer(serializers.Serializer):
    visibility = serializers.ChoiceField(
        choices=KnowledgeArticle.Visibility.choices,
        required=False,
        default=KnowledgeArticle.Visibility.PRIVATE_ORGANIZATION,
    )


class MarketplacePublishSerializer(serializers.Serializer):
    budget_summary = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    invitation_expires_hours = serializers.IntegerField(
        required=False,
        default=48,
        min_value=1,
        max_value=168,
    )


class MarketplaceOpportunitySerializer(serializers.ModelSerializer):
    """Sanitized open marketplace opportunity exposed to eligible verified external experts."""

    required_skills = SkillSerializer(many=True, read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    incident_severity = serializers.CharField(source="incident.severity", read_only=True)
    monitoring_module = serializers.CharField(source="incident.monitoring_module", read_only=True)
    service_name = serializers.CharField(source="incident.service.name", read_only=True)
    environment_type = serializers.SerializerMethodField()
    active_evidence_summary = serializers.SerializerMethodField()
    submitted_proposal_count = serializers.SerializerMethodField()

    class Meta:
        model = CollaborationRequest
        fields = [
            "id",
            "organization_name",
            "incident_severity",
            "monitoring_module",
            "service_name",
            "environment_type",
            "title",
            "problem_description",
            "budget_summary",
            "required_skills",
            "published_to_marketplace_at",
            "invitation_expires_at",
            "active_evidence_summary",
            "submitted_proposal_count",
        ]

    def get_environment_type(self, obj: CollaborationRequest) -> str | None:
        return obj.incident.environment.environment_type if obj.incident.environment_id else None

    def get_active_evidence_summary(self, obj: CollaborationRequest) -> dict[str, Any] | None:
        active = next((s for s in obj.evidence_shares.all() if s.is_active), None)
        if active is None:
            return None
        return {
            "id": str(active.id),
            "version": active.version,
            "shared_scope": active.shared_scope,
            "content_digest": active.content_digest,
            "approved_at": active.approved_at,
        }

    def get_submitted_proposal_count(self, obj: CollaborationRequest) -> int:
        return sum(1 for p in obj.proposals.all() if p.status == CollaborationProposal.Status.SUBMITTED)


class CollaborationProposalOrgSerializer(serializers.ModelSerializer):
    collaboration_request_id = serializers.UUIDField(read_only=True)
    expert = ExpertDiscoverySerializer(read_only=True)
    reviewed_by_email = serializers.EmailField(source="reviewed_by.email", read_only=True, allow_null=True)

    class Meta:
        model = CollaborationProposal
        fields = [
            "id",
            "collaboration_request_id",
            "expert",
            "proposed_rate",
            "estimated_hours",
            "cover_note",
            "proposed_approach",
            "status",
            "reviewed_at",
            "reviewed_by_email",
            "review_comment",
            "created_at",
            "updated_at",
        ]


class ExpertProposalSubmitSerializer(serializers.Serializer):
    proposed_rate = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    estimated_hours = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    cover_note = serializers.CharField(max_length=4000)
    proposed_approach = serializers.CharField(max_length=6000)


class ExpertProposalOwnSerializer(serializers.ModelSerializer):
    collaboration_request_id = serializers.UUIDField(read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)
    collaboration_title = serializers.CharField(source="collaboration_request.title", read_only=True)
    collaboration_status = serializers.CharField(source="collaboration_request.status", read_only=True)
    incident_severity = serializers.CharField(source="collaboration_request.incident.severity", read_only=True)
    service_name = serializers.CharField(source="collaboration_request.incident.service.name", read_only=True)

    class Meta:
        model = CollaborationProposal
        fields = [
            "id",
            "collaboration_request_id",
            "organization_name",
            "collaboration_title",
            "collaboration_status",
            "incident_severity",
            "service_name",
            "proposed_rate",
            "estimated_hours",
            "cover_note",
            "proposed_approach",
            "status",
            "reviewed_at",
            "review_comment",
            "created_at",
            "updated_at",
        ]


class OrganizationProposalDecisionSerializer(serializers.Serializer):
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    grant_duration_hours = serializers.IntegerField(
        required=False,
        default=48,
        min_value=1,
        max_value=168,
    )

