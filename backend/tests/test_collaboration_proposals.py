"""Phase 3.1 comprehensive PostgreSQL tests for Expert Marketplace Proposals & Selection."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User as AccountUser
from apps.accounts.tokens import issue_token_pair_for_user
from apps.collaboration.models import (
    CollaborationAccessGrant,
    CollaborationProposal,
    CollaborationRequest,
)
from apps.incidents.services import create_incident
from apps.monitoring.services import activate_organization_module, assign_service_monitoring_module
from apps.organizations.models import Organization, OrganizationMembership
from apps.rbac.catalog import CanonicalModule
from apps.rbac.services import (
    assign_role_to_membership,
    create_custom_role,
    sync_permission_catalog,
)
from apps.services.models import Environment
from apps.services.services import create_environment, create_service
from apps.telemetry.models import LogEvent

User = get_user_model()


def _create_verified_user(*, email: str, password: str = "StrongMarketPass!2026") -> AccountUser:
    return User.objects.create_user(
        email=email,
        password=password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )


def _auth_client(user: AccountUser) -> APIClient:
    access_token, _, _ = issue_token_pair_for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    return client


def _setup_marketplace_env(*, prefix: str = "mkt"):
    sync_permission_catalog()
    owner = _create_verified_user(email=f"{prefix}.owner@northstar.dev")
    owner_client = _auth_client(owner)
    org_resp = owner_client.post(
        "/api/v1/organizations/",
        {"name": "Northstar Marketplace", "slug": f"{prefix}-northstar"},
        format="json",
    )
    assert org_resp.status_code == 201
    org = Organization.objects.get(slug=f"{prefix}-northstar")

    activate_organization_module(
        organization=org,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    svc = create_service(organization=org, actor=owner, name="Checkout API", slug="checkout-api")
    assign_service_monitoring_module(
        organization=org,
        service_id=svc.id,
        actor=owner,
        module_code=CanonicalModule.SOFTWARE,
    )
    staging = create_environment(
        organization=org,
        actor=owner,
        service_id=svc.id,
        name="Staging",
        slug="staging",
        environment_type=Environment.EnvironmentType.STAGING,
    )
    incident = create_incident(
        organization=org,
        actor=owner,
        service_id=svc.id,
        environment_id=staging.id,
        title="Checkout deadlock on order confirmation",
        description="Intermittent lock contention spikes on checkout worker pool.",
        severity=LogEvent.Severity.ERROR,
    )

    expert_one = _create_verified_user(email=f"{prefix}.exp1@experts.dev")
    expert_two = _create_verified_user(email=f"{prefix}.exp2@experts.dev")
    exp1_client = _auth_client(expert_one)
    exp2_client = _auth_client(expert_two)

    for client, headline in (
        (exp1_client, "Principal PostgreSQL Lock & Deadlock Specialist"),
        (exp2_client, "Staff Distributed Systems & Checkout Latency Specialist"),
    ):
        resp = client.post(
            "/api/v1/expert/profile/",
            {
                "headline": headline,
                "professional_summary": "10+ years resolving production reliability incidents.",
                "availability_status": "available",
                "skill_slugs": ["postgresql", "opentelemetry"],
            },
            format="json",
        )
        assert resp.status_code == 201

    return {
        "owner": owner,
        "owner_client": owner_client,
        "org": org,
        "svc": svc,
        "staging": staging,
        "incident": incident,
        "expert_one": expert_one,
        "expert_two": expert_two,
        "exp1_client": exp1_client,
        "exp2_client": exp2_client,
    }


@pytest.mark.django_db
def test_marketplace_end_to_end_publish_proposal_and_winner_selection() -> None:
    """Publish requires approved evidence; winner selection activates grant and declines competing bids."""
    ctx = _setup_marketplace_env(prefix="e2e")
    owner_client = ctx["owner_client"]
    exp1_client = ctx["exp1_client"]
    exp2_client = ctx["exp2_client"]
    slug = ctx["org"].slug

    # 1) Create draft collaboration request
    create_resp = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/",
        {
            "incident_id": str(ctx["incident"].id),
            "title": "Checkout deadlock root-cause investigation",
            "problem_description": "Checkout transactions contend on lock order under load.",
            "required_skill_slugs": ["postgresql", "opentelemetry"],
        },
        format="json",
    )
    assert create_resp.status_code == 201
    collab_id = create_resp.json()["collaboration"]["id"]

    # 2) Publishing to marketplace BEFORE approving sanitized EvidenceShare MUST fail (409)
    pre_pub = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/{collab_id}/publish-marketplace/",
        {"budget_summary": "$120/hr", "invitation_expires_hours": 48},
        format="json",
    )
    assert pre_pub.status_code == 409

    # Hidden from marketplace opportunities before publish + approval
    assert exp1_client.get("/api/v1/expert/opportunities/").json()["results"] == []

    # 3) Approve sanitized evidence share
    share_resp = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/{collab_id}/evidence-shares/",
        {"shared_scope": {"categories": ["incident_summary", "service_health"]}},
        format="json",
    )
    assert share_resp.status_code == 201

    # 4) Publish to open marketplace succeeds
    pub_resp = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/{collab_id}/publish-marketplace/",
        {"budget_summary": "$110 - $140 / hr", "invitation_expires_hours": 48},
        format="json",
    )
    assert pub_resp.status_code == 200
    assert pub_resp.json()["collaboration"]["is_open_marketplace"] is True
    assert pub_resp.json()["collaboration"]["status"] == CollaborationRequest.Status.REQUESTED

    # 5) Experts list & inspect sanitized opportunity detail
    opp_list = exp1_client.get("/api/v1/expert/opportunities/")
    assert opp_list.status_code == 200
    assert len(opp_list.json()["results"]) == 1
    assert opp_list.json()["results"][0]["id"] == collab_id

    opp_detail = exp1_client.get(f"/api/v1/expert/opportunities/{collab_id}/")
    assert opp_detail.status_code == 200
    assert opp_detail.json()["evidence_share"]["is_active"] is True

    # 6) Both experts submit proposals; secret pattern is rejected cleanly
    bad_prop = exp1_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "cover_note": "Use api_key=sk_live_secret_123456789 to bypass",
            "proposed_approach": "Inspect lock graph.",
        },
        format="json",
    )
    assert bad_prop.status_code == 400

    p1_resp = exp1_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "proposed_rate": "$125/hr",
            "estimated_hours": "6 hrs",
            "cover_note": "Resolved similar PG deadlock patterns across high-volume checkouts.",
            "proposed_approach": "Analyze lock wait telemetry and reorder row locking.",
        },
        format="json",
    )
    assert p1_resp.status_code == 201
    p1_id = p1_resp.json()["proposal"]["id"]

    # Duplicate active proposal by same expert is rejected (409)
    dup_resp = exp1_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "cover_note": "Duplicate bid attempt",
            "proposed_approach": "Second approach",
        },
        format="json",
    )
    assert dup_resp.status_code == 409

    p2_resp = exp2_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "proposed_rate": "$115/hr",
            "estimated_hours": "8 hrs",
            "cover_note": "Deep experience profiling distributed checkout spans.",
            "proposed_approach": "Correlate span latencies with transaction isolation.",
        },
        format="json",
    )
    assert p2_resp.status_code == 201
    p2_id = p2_resp.json()["proposal"]["id"]

    # 7) Org lists proposals and accepts Expert 1's proposal
    list_org_props = owner_client.get(
        f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/"
    )
    assert list_org_props.status_code == 200
    assert len(list_org_props.json()["results"]) == 2

    accept_resp = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/{p1_id}/accept/",
        {"comment": "Selected based on PG lock expertise.", "grant_duration_hours": 48},
        format="json",
    )
    assert accept_resp.status_code == 200
    assert accept_resp.json()["collaboration"]["status"] == CollaborationRequest.Status.ACTIVE
    assert accept_resp.json()["proposal"]["status"] == CollaborationProposal.Status.ACCEPTED
    assert accept_resp.json()["grant"]["status"] == CollaborationAccessGrant.Status.ACTIVE

    # Competing proposal automatically declined
    p2_refreshed = CollaborationProposal.objects.get(pk=p2_id)
    assert p2_refreshed.status == CollaborationProposal.Status.DECLINED

    # Winner expert immediately accesses Collaboration Room and messages
    room_msg = exp1_client.post(
        f"/api/v1/expert/collaborations/{collab_id}/messages/",
        {"content": "Initial lock graph inspection ready.", "message_type": "finding"},
        format="json",
    )
    assert room_msg.status_code == 201

    # Non-selected expert receives 404 when trying to enter the granted collaboration room
    assert (
        exp2_client.get(f"/api/v1/expert/collaborations/{collab_id}/evidence/").status_code
        == 404
    )


@pytest.mark.django_db
def test_proposal_withdrawal_rebid_and_rbac_permission_enforcement() -> None:
    """Experts can withdraw own proposals; org members without expert_proposal.review are denied (403)."""
    ctx = _setup_marketplace_env(prefix="rbac")
    owner_client = ctx["owner_client"]
    exp1_client = ctx["exp1_client"]
    exp2_client = ctx["exp2_client"]
    slug = ctx["org"].slug

    member = _create_verified_user(email="rbac.member@northstar.dev")
    member_rel = OrganizationMembership.objects.create(
        organization=ctx["org"],
        user=member,
        status=OrganizationMembership.Status.ACTIVE,
        is_owner=False,
        joined_at=timezone.now(),
    )
    viewer_role = create_custom_role(
        organization=ctx["org"],
        actor=ctx["owner"],
        name="Collab Observer",
        permission_codes=["incident.view", "expert_request.view"],
    )
    assign_role_to_membership(
        organization=ctx["org"],
        actor=ctx["owner"],
        membership_id=member_rel.id,
        role_id=viewer_role.id,
    )
    member_client = _auth_client(member)

    collab_id = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/",
        {
            "incident_id": str(ctx["incident"].id),
            "title": "RBAC Proposal Check",
            "problem_description": "Verify expert_proposal.review RBAC boundary.",
        },
        format="json",
    ).json()["collaboration"]["id"]
    assert (
        owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 201
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/publish-marketplace/",
            {},
            format="json",
        ).status_code
        == 200
    )

    prop_id = exp1_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "cover_note": "Initial cover note",
            "proposed_approach": "Initial diagnostic plan",
        },
        format="json",
    ).json()["proposal"]["id"]

    # Member lacking expert_proposal.review cannot list or accept proposals
    assert (
        member_client.get(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/"
        ).status_code
        == 403
    )
    assert (
        member_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/{prop_id}/accept/",
            {},
            format="json",
        ).status_code
        == 403
    )

    # Another expert cannot withdraw Expert 1's proposal (anti-enumeration 404)
    assert (
        exp2_client.post(f"/api/v1/expert/proposals/{prop_id}/withdraw/", {}, format="json").status_code
        == 404
    )

    # Expert 1 withdraws and can submit a fresh revised proposal cleanly
    wd = exp1_client.post(f"/api/v1/expert/proposals/{prop_id}/withdraw/", {}, format="json")
    assert wd.status_code == 200
    assert wd.json()["proposal"]["status"] == CollaborationProposal.Status.WITHDRAWN

    resubmit = exp1_client.post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {
            "cover_note": "Updated cover note",
            "proposed_approach": "Updated diagnostic plan",
        },
        format="json",
    )
    assert resubmit.status_code == 201


@pytest.mark.django_db(transaction=True)
def test_concurrent_proposal_acceptance_allows_only_one_winner() -> None:
    """Concurrent proposal accept requests must award strictly one grant and decline competitors."""
    ctx = _setup_marketplace_env(prefix="concprop")
    owner_client = ctx["owner_client"]
    slug = ctx["org"].slug

    collab_id = owner_client.post(
        f"/api/v1/organizations/{slug}/collaborations/",
        {
            "incident_id": str(ctx["incident"].id),
            "title": "Concurrent Winner Test",
            "problem_description": "Verify atomic proposal acceptance.",
        },
        format="json",
    ).json()["collaboration"]["id"]
    assert (
        owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/evidence-shares/",
            {"shared_scope": {"categories": ["incident_summary"]}},
            format="json",
        ).status_code
        == 201
    )
    assert (
        owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/publish-marketplace/",
            {},
            format="json",
        ).status_code
        == 200
    )

    p1_id = ctx["exp1_client"].post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {"cover_note": "Bid 1", "proposed_approach": "Plan 1"},
        format="json",
    ).json()["proposal"]["id"]
    p2_id = ctx["exp2_client"].post(
        f"/api/v1/expert/opportunities/{collab_id}/proposals/",
        {"cover_note": "Bid 2", "proposed_approach": "Plan 2"},
        format="json",
    ).json()["proposal"]["id"]

    if connection.vendor == "postgresql":
        barrier = Barrier(2)

        def _accept(prop_id: str) -> int:
            close_old_connections()
            barrier.wait(timeout=5)
            try:
                resp = _auth_client(ctx["owner"]).post(
                    f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/{prop_id}/accept/",
                    {},
                    format="json",
                )
                return resp.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(_accept, [p1_id, p2_id]))
        assert sorted(statuses) == [200, 409]
    else:
        r1 = owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/{p1_id}/accept/",
            {},
            format="json",
        )
        r2 = owner_client.post(
            f"/api/v1/organizations/{slug}/collaborations/{collab_id}/proposals/{p2_id}/accept/",
            {},
            format="json",
        )
        assert r1.status_code == 200
        assert r2.status_code == 409

    assert (
        CollaborationAccessGrant.objects.filter(
            collaboration_request_id=collab_id,
            status=CollaborationAccessGrant.Status.ACTIVE,
        ).count()
        == 1
    )
    assert (
        CollaborationProposal.objects.filter(
            collaboration_request_id=collab_id,
            status=CollaborationProposal.Status.ACCEPTED,
        ).count()
        == 1
    )
