"""Explainable, evidence-based Expert Matching Engine for LogBridge Phase 3.

Invariants:
- Strictly organization-scoped and RBAC-enforced (`expert_request.view` + `incident.view`).
- Evaluates only real, stored records (Incident, Service, ServiceDependency,
  IncidentRootCauseAssessment, ExpertProfile, ExpertSkillQualification, and completed
  CollaborationRequest counts). Never fabricates skills, verification, or availability.
- Explicitly distinguishes platform-verified skills (`is_verified=True`) from self-declared
  unverified skills (`is_verified=False`) and highlights missing/unverified requirements.
- Matching & selection NEVER auto-grant incident access or auto-start a collaboration.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db.models import Count, Q
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.collaboration.models import (
    CollaborationRequest,
    ExpertProfile,
    ExpertSkillQualification,
    _normalize_skill_slug,
)
from apps.incidents.models import Incident, IncidentRootCauseAssessment
from apps.organizations.models import Organization
from apps.rbac.engine import require_permission
from apps.rbac.resource_access import ResourceAccessPolicy
from apps.services.models import ServiceDependency

_MODULE_KEYWORD_HINTS: dict[str, set[str]] = {
    "software": {"api", "http", "rest", "grpc", "opentelemetry", "otel", "latency", "python", "django", "java", "node"},
    "infrastructure": {"linux", "kubernetes", "k8s", "docker", "terraform", "aws", "gcp", "cpu", "memory", "host"},
    "database": {"postgresql", "postgres", "mysql", "redis", "mongodb", "sql", "database", "db", "pgbouncer"},
    "network": {"dns", "tls", "envoy", "nginx", "proxy", "ingress", "bgp", "vpc", "latency", "timeout"},
    "security": {"tls", "iam", "rbac", "oauth", "jwt", "auth", "security", "waf", "kms"},
    "storage_backup": {"s3", "ebs", "nfs", "ceph", "backup", "snapshot", "storage", "disk", "replication"},
}


def _normalize_slugs(values: list[str] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        slug = _normalize_skill_slug(str(raw))
        if slug and slug not in seen:
            seen.add(slug)
            result.append(slug)
    return result


_ISO_CURRENCY_RE = re.compile(r"\b(USD|EUR|GBP|CAD|AUD|CHF|JPY|AED|TRY|IRR|IRT)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?")
_NEGOTIABLE_HINTS = ("negotiable", "flexible", "tbd", "open", "upon request", "توافقی")


def parse_monetary_summary(raw_value: str | None) -> dict[str, Any]:
    """Safely extract currency code and Decimal min/max bounds from free-text budget/rate strings."""
    cleaned = (raw_value or "").strip()
    if not cleaned:
        return {"raw": "", "currency": None, "min_amount": None, "max_amount": None, "is_negotiable": False}

    lowered = cleaned.lower()
    is_negotiable = any(token in lowered for token in _NEGOTIABLE_HINTS)

    currency: str | None = None
    iso_match = _ISO_CURRENCY_RE.search(cleaned)
    if iso_match:
        currency = iso_match.group(1).upper()
    elif "$" in cleaned:
        currency = "USD"
    elif "€" in cleaned:
        currency = "EUR"
    elif "£" in cleaned:
        currency = "GBP"
    elif "تومان" in cleaned:
        currency = "IRT"
    elif "ریال" in cleaned:
        currency = "IRR"

    amounts: list[Decimal] = []
    for token in _AMOUNT_RE.findall(cleaned):
        try:
            val = Decimal(token.replace(",", ""))
        except InvalidOperation:
            continue
        if val.is_finite() and val > 0:
            amounts.append(val)

    min_amount = min(amounts) if amounts else None
    max_amount = max(amounts) if amounts else None
    return {
        "raw": cleaned,
        "currency": currency,
        "min_amount": str(min_amount) if min_amount is not None else None,
        "max_amount": str(max_amount) if max_amount is not None else None,
        "is_negotiable": is_negotiable,
    }


def evaluate_budget_compatibility(
    *,
    org_budget_summary: str | None,
    expert_rate_summary: str | None,
    exchange_rate_to_org_currency: Decimal | str | None = None,
    exchange_rate_source: str = "",
    exchange_rate_timestamp: str = "",
) -> dict[str, Any]:
    """Evaluate explainable budget fit using Decimal arithmetic.

    Invariants:
    - Never silently excludes experts with negotiable or unspecified rates.
    - Never compares two different currencies unless an explicit FX rate, source,
      and timestamp are all provided.
    """
    org_parsed = parse_monetary_summary(org_budget_summary)
    exp_parsed = parse_monetary_summary(expert_rate_summary)

    if org_parsed["is_negotiable"] or exp_parsed["is_negotiable"]:
        return {
            "status": "negotiable",
            "comparable": False,
            "excluded": False,
            "org_budget": org_parsed,
            "expert_rate": exp_parsed,
            "fx_applied": None,
            "explanation": "Budget or rate is marked negotiable; candidate is retained for human review.",
        }

    if org_parsed["max_amount"] is None or exp_parsed["min_amount"] is None:
        return {
            "status": "unspecified",
            "comparable": False,
            "excluded": False,
            "org_budget": org_parsed,
            "expert_rate": exp_parsed,
            "fx_applied": None,
            "explanation": "Budget or rate amount is unspecified; candidate is retained without silent exclusion.",
        }

    org_cur = org_parsed["currency"]
    exp_cur = exp_parsed["currency"]
    if not org_cur or not exp_cur:
        return {
            "status": "currency_missing",
            "comparable": False,
            "excluded": False,
            "org_budget": org_parsed,
            "expert_rate": exp_parsed,
            "fx_applied": None,
            "explanation": "Currency code missing on budget or rate; amounts cannot be safely compared.",
        }

    org_max = Decimal(org_parsed["max_amount"])
    exp_min = Decimal(exp_parsed["min_amount"])
    fx_applied: dict[str, str] | None = None

    if org_cur != exp_cur:
        fx_src = (exchange_rate_source or "").strip()
        fx_ts = (exchange_rate_timestamp or "").strip()
        if exchange_rate_to_org_currency is None or not fx_src or not fx_ts:
            return {
                "status": "currency_mismatch",
                "comparable": False,
                "excluded": False,
                "org_budget": org_parsed,
                "expert_rate": exp_parsed,
                "fx_applied": None,
                "explanation": (
                    f"Cannot compare {exp_cur} against {org_cur} without an explicit exchange rate, source, and timestamp."
                ),
            }
        try:
            fx_rate = Decimal(str(exchange_rate_to_org_currency))
        except InvalidOperation:
            return {
                "status": "currency_mismatch",
                "comparable": False,
                "excluded": False,
                "org_budget": org_parsed,
                "expert_rate": exp_parsed,
                "fx_applied": None,
                "explanation": "Supplied exchange rate is invalid; cross-currency comparison skipped.",
            }
        if not fx_rate.is_finite() or fx_rate <= 0:
            return {
                "status": "currency_mismatch",
                "comparable": False,
                "excluded": False,
                "org_budget": org_parsed,
                "expert_rate": exp_parsed,
                "fx_applied": None,
                "explanation": "Supplied exchange rate must be finite and strictly positive.",
            }
        exp_min = exp_min * fx_rate
        fx_applied = {
            "from_currency": exp_cur,
            "to_currency": org_cur,
            "rate": str(fx_rate),
            "source": fx_src,
            "timestamp": fx_ts,
        }

    if exp_min <= org_max:
        return {
            "status": "compatible",
            "comparable": True,
            "excluded": False,
            "org_budget": org_parsed,
            "expert_rate": exp_parsed,
            "fx_applied": fx_applied,
            "explanation": f"Expected rate ({exp_min} {org_cur}) is within stated budget ceiling ({org_max} {org_cur}).",
        }
    return {
        "status": "above_budget",
        "comparable": True,
        "excluded": False,
        "org_budget": org_parsed,
        "expert_rate": exp_parsed,
        "fx_applied": fx_applied,
        "explanation": (
            f"Minimum expected rate ({exp_min} {org_cur}) exceeds stated budget ceiling ({org_max} {org_cur}); retained for negotiation."
        ),
    }


def _collect_incident_service_context(
    *,
    organization: Organization,
    incident: Incident,
) -> dict[str, Any]:
    """Gather affected service, dependency topology, and latest RCA suspect context."""
    affected_service = incident.service
    service_tokens: set[str] = set()

    def _add_service_tokens(svc: Any) -> None:
        for raw in (
            getattr(svc, "slug", ""),
            getattr(svc, "service_type", ""),
            getattr(svc, "name", ""),
        ):
            slug = _normalize_skill_slug(str(raw))
            if slug:
                service_tokens.add(slug)
                for part in slug.split("-"):
                    if len(part) >= 2:
                        service_tokens.add(part)

    _add_service_tokens(affected_service)

    dependencies = list(
        ServiceDependency.objects.filter(
            source_service__organization=organization,
            target_service__organization=organization,
            status=ServiceDependency.Status.ACTIVE,
        )
        .filter(Q(source_service=affected_service) | Q(target_service=affected_service))
        .select_related("source_service", "target_service")
    )

    upstream_services: list[dict[str, str]] = []
    downstream_services: list[dict[str, str]] = []
    for dep in dependencies:
        if dep.source_service_id == affected_service.id:
            target = dep.target_service
            _add_service_tokens(target)
            upstream_services.append(
                {
                    "id": str(target.id),
                    "slug": target.slug,
                    "name": target.name,
                    "service_type": target.service_type,
                    "dependency_type": dep.dependency_type,
                }
            )
        if dep.target_service_id == affected_service.id:
            source = dep.source_service
            _add_service_tokens(source)
            downstream_services.append(
                {
                    "id": str(source.id),
                    "slug": source.slug,
                    "name": source.name,
                    "service_type": source.service_type,
                    "dependency_type": dep.dependency_type,
                }
            )

    latest_rca = (
        IncidentRootCauseAssessment.objects.filter(incident=incident, is_latest=True)
        .select_related("top_candidate_service")
        .first()
    )
    rca_suspect_service: dict[str, str] | None = None
    if latest_rca and latest_rca.top_candidate_service is not None:
        _add_service_tokens(latest_rca.top_candidate_service)
        rca_suspect_service = {
            "id": str(latest_rca.top_candidate_service.id),
            "slug": latest_rca.top_candidate_service.slug,
            "name": latest_rca.top_candidate_service.name,
            "service_type": latest_rca.top_candidate_service.service_type,
        }

    return {
        "affected_service": {
            "id": str(affected_service.id),
            "slug": affected_service.slug,
            "name": affected_service.name,
            "service_type": affected_service.service_type,
            "criticality": affected_service.criticality,
        },
        "upstream_services": upstream_services,
        "downstream_services": downstream_services,
        "rca_suspect_service": rca_suspect_service,
        "service_tokens": service_tokens,
    }


def _extract_expert_qualifications(
    expert: ExpertProfile,
) -> dict[str, dict[str, Any]]:
    """Build normalized per-skill qualification map; legacy M2M skills without rows are unverified."""
    qual_map: dict[str, dict[str, Any]] = {}
    for qual in expert.skill_qualifications.all():
        slug = qual.skill.slug
        qual_map[slug] = {
            "id": str(qual.id),
            "skill_id": str(qual.skill_id),
            "skill_slug": slug,
            "skill_name": qual.skill.name,
            "is_verified": bool(qual.is_verified),
            "verified_at": qual.verified_at,
            "years_experience": int(qual.years_experience or 0),
            "proficiency_level": qual.proficiency_level,
        }

    for skill in expert.skills.all():
        if skill.slug not in qual_map:
            qual_map[skill.slug] = {
                "id": None,
                "skill_id": str(skill.id),
                "skill_slug": skill.slug,
                "skill_name": skill.name,
                "is_verified": False,
                "verified_at": None,
                "years_experience": 0,
                "proficiency_level": ExpertSkillQualification.ProficiencyLevel.PROFICIENT,
            }
    return qual_map


def match_experts_for_incident_or_collaboration(
    *,
    organization: Organization,
    actor: User,
    incident_id: uuid.UUID | None = None,
    collab_id: uuid.UUID | None = None,
    required_skill_slugs: list[str] | None = None,
    required_technologies: list[str] | None = None,
    minimum_experience_years: int | None = None,
    require_verified_skills: bool | None = None,
    availability_status: str | None = None,
    include_unavailable: bool = False,
    include_weak: bool = False,
    budget_summary: str | None = None,
    exchange_rate_to_org_currency: Decimal | str | None = None,
    exchange_rate_source: str = "",
    exchange_rate_timestamp: str = "",
    limit: int = 25,
    resource_access_policy: ResourceAccessPolicy | None = None,
) -> dict[str, Any]:
    """Recommend & explain external experts for an incident or collaboration request.

    Never auto-grants access, never modifies CollaborationRequest state, and never invents data.
    """
    require_permission(
        actor,
        "expert_request.view",
        organization,
        resource_access_policy=resource_access_policy,
    )

    collab: CollaborationRequest | None = None
    if collab_id is not None:
        collab = (
            CollaborationRequest.objects.select_related(
                "incident",
                "incident__service",
                "incident__environment",
            )
            .prefetch_related("required_skills")
            .filter(organization=organization, pk=collab_id)
            .first()
        )
        if collab is None:
            raise Http404("Collaboration request not found.")
        if incident_id is not None and collab.incident_id != incident_id:
            raise ValidationError(
                {"incident_id": ["Provided incident_id does not match the collaboration request."]}
            )
        incident = collab.incident
    else:
        if incident_id is None:
            raise ValidationError(
                {"incident_id": ["Either incident_id or collaboration_id is required."]}
            )
        incident = (
            Incident.objects.select_related("service", "environment")
            .filter(organization=organization, pk=incident_id)
            .first()
        )
        if incident is None:
            raise Http404("Incident not found.")

    require_permission(
        actor,
        "incident.view",
        organization,
        resource=incident.service,
        environment=incident.environment,
        resource_access_policy=resource_access_policy,
    )

    if availability_status:
        norm_avail = availability_status.strip().lower()
        if norm_avail not in ExpertProfile.AvailabilityStatus.values:
            raise ValidationError(
                {"availability_status": [f"Unsupported availability '{availability_status}'."]}
            )
    else:
        norm_avail = None

    effective_min_exp = (
        int(minimum_experience_years)
        if minimum_experience_years is not None
        else int(collab.minimum_experience_years if collab is not None else 0)
    )
    if effective_min_exp < 0 or effective_min_exp > 60:
        raise ValidationError(
            {"minimum_experience_years": ["Minimum experience years must be between 0 and 60."]}
        )

    effective_require_verified = (
        bool(require_verified_skills)
        if require_verified_skills is not None
        else bool(collab.require_verified_skills if collab is not None else False)
    )

    collab_skill_slugs = (
        [s.slug for s in collab.required_skills.all()] if collab is not None else []
    )
    collab_tech_slugs = list(collab.required_technologies or []) if collab is not None else []

    effective_required_skills = _normalize_slugs(
        [
            *(required_skill_slugs if required_skill_slugs is not None else collab_skill_slugs),
            *(required_technologies if required_technologies is not None else collab_tech_slugs),
        ]
    )

    service_ctx = _collect_incident_service_context(organization=organization, incident=incident)
    service_tokens: set[str] = service_ctx["service_tokens"]
    monitoring_module = incident.monitoring_module
    module_hints = _MODULE_KEYWORD_HINTS.get(monitoring_module, set())

    qs = (
        ExpertProfile.objects.select_related("user")
        .prefetch_related("skills", "skill_qualifications__skill")
        .filter(
            is_active=True,
            is_collaboration_permitted=True,
            user__is_active=True,
            user__account_status=User.AccountStatus.ACTIVE,
            user__is_email_verified=True,
        )
        .annotate(
            completed_collaborations_count=Count(
                "collaboration_requests",
                filter=Q(collaboration_requests__status=CollaborationRequest.Status.COMPLETED),
                distinct=True,
            )
        )
        .order_by("availability_status", "-years_of_experience", "-created_at")
    )
    if norm_avail is not None:
        qs = qs.filter(availability_status=norm_avail)

    candidates = list(qs[:200])
    evaluated_count = len(candidates)
    unavailable_relevant_count = 0
    unverified_only_count = 0
    results: list[dict[str, Any]] = []

    for expert in candidates:
        qual_map = _extract_expert_qualifications(expert)
        expert_skill_slugs = set(qual_map.keys())
        expert_domains = set(_normalize_slugs(list(expert.service_domains or [])))
        expert_modules = set(expert.specialty_modules or [])
        completed_count = int(getattr(expert, "completed_collaborations_count", 0) or 0)

        reasons: list[str] = []
        warnings: list[str] = []
        unmet_requirements: list[str] = []
        missing_or_unverified: list[dict[str, str]] = []

        # 1. Required skills & technologies (max 35)
        matched_verified: list[str] = []
        matched_unverified: list[str] = []
        missing_skills: list[str] = []
        max_matched_skill_years = 0

        if effective_required_skills:
            skill_weight_sum = 0.0
            unverified_weight = 0.25 if effective_require_verified else 0.55
            for req_slug in effective_required_skills:
                q_info = qual_map.get(req_slug)
                if q_info is not None:
                    max_matched_skill_years = max(max_matched_skill_years, q_info["years_experience"])
                    if q_info["is_verified"]:
                        matched_verified.append(req_slug)
                        skill_weight_sum += 1.0
                    else:
                        matched_unverified.append(req_slug)
                        skill_weight_sum += unverified_weight
                        missing_or_unverified.append(
                            {
                                "skill_slug": req_slug,
                                "status": "unverified",
                                "detail": f"Skill '{req_slug}' is self-declared and awaiting platform verification.",
                            }
                        )
                else:
                    missing_skills.append(req_slug)
                    missing_or_unverified.append(
                        {
                            "skill_slug": req_slug,
                            "status": "missing",
                            "detail": f"Required skill/technology '{req_slug}' is not present on this expert profile.",
                        }
                    )
            skills_score = round(35.0 * (skill_weight_sum / len(effective_required_skills)))

            if matched_verified:
                reasons.append(
                    f"Verified skills match requirements: {', '.join(matched_verified)}."
                )
            if matched_unverified:
                warnings.append(
                    f"Self-declared (unverified) skills matched: {', '.join(matched_unverified)}."
                )
                if effective_require_verified:
                    unmet_requirements.append(
                        f"Organization requires verified skills; unverified: {', '.join(matched_unverified)}."
                    )
            if missing_skills:
                unmet_requirements.append(
                    f"Missing required skills/technologies: {', '.join(missing_skills)}."
                )
                warnings.append(f"Missing required skills: {', '.join(missing_skills)}.")
        else:
            # Contextual matching against service + dependency + module tokens
            contextual_tokens = service_tokens | module_hints
            matched_ctx_verified = sorted(
                s for s in (expert_skill_slugs & contextual_tokens) if qual_map[s]["is_verified"]
            )
            matched_ctx_unverified = sorted(
                s for s in (expert_skill_slugs & contextual_tokens) if not qual_map[s]["is_verified"]
            )
            matched_verified = matched_ctx_verified
            matched_unverified = matched_ctx_unverified
            for s in matched_ctx_unverified:
                missing_or_unverified.append(
                    {
                        "skill_slug": s,
                        "status": "unverified",
                        "detail": f"Contextual skill '{s}' is self-declared (unverified).",
                    }
                )
            raw_ctx_score = min(
                35,
                len(matched_ctx_verified) * 14 + len(matched_ctx_unverified) * 7,
            )
            skills_score = int(raw_ctx_score)
            if matched_ctx_verified:
                reasons.append(
                    f"Verified technical skills align with incident stack: {', '.join(matched_ctx_verified)}."
                )
            elif matched_ctx_unverified:
                warnings.append(
                    f"Contextual technical skills are unverified: {', '.join(matched_ctx_unverified)}."
                )

        # 2. Incident category / monitoring module alignment (max 20)
        if monitoring_module in expert_modules:
            category_score = 20
            reasons.append(f"Specializes in '{monitoring_module}' incidents.")
        elif (expert_skill_slugs | expert_domains) & module_hints:
            category_score = 10
            overlap_hints = sorted((expert_skill_slugs | expert_domains) & module_hints)[:3]
            reasons.append(
                f"Related technical background for '{monitoring_module}': {', '.join(overlap_hints)}."
            )
        else:
            category_score = 0

        # 3. Affected service, dependency topology & RCA context (max 20)
        affected_slug = _normalize_skill_slug(incident.service.slug)
        affected_type = _normalize_skill_slug(incident.service.service_type)
        dep_and_rca_tokens = set(service_tokens)
        direct_tokens = {t for t in (affected_slug, affected_type) if t}
        expert_surface = expert_domains | expert_skill_slugs

        service_score = 0
        if expert_surface & direct_tokens:
            service_score += 12
            matched_direct = sorted(expert_surface & direct_tokens)
            reasons.append(
                f"Experience with affected service/type ({', '.join(matched_direct)})."
            )
        dep_only_tokens = dep_and_rca_tokens - direct_tokens
        if expert_surface & dep_only_tokens:
            service_score += 8
            matched_deps = sorted(expert_surface & dep_only_tokens)[:3]
            reasons.append(
                f"Covers connected dependency/RCA domain: {', '.join(matched_deps)}."
            )
        service_score = min(20, service_score)

        # 4. Relevant experience & completed collaborations (max 15)
        effective_years = max(int(expert.years_of_experience or 0), max_matched_skill_years)
        if effective_min_exp > 0:
            if effective_years >= effective_min_exp:
                exp_pts = min(10, 6 + min(4, effective_years - effective_min_exp))
                reasons.append(
                    f"Meets {effective_min_exp}y experience requirement ({effective_years}y total)."
                )
            else:
                exp_pts = round(5.0 * (effective_years / effective_min_exp))
                unmet_requirements.append(
                    f"Requires {effective_min_exp}+ years experience (expert lists {effective_years}y)."
                )
                warnings.append(
                    f"Below requested {effective_min_exp}y minimum experience ({effective_years}y)."
                )
        else:
            exp_pts = min(10, effective_years)
            if effective_years > 0:
                reasons.append(f"{effective_years} years of reported operational experience.")

        history_pts = min(5, completed_count * 2)
        if completed_count > 0:
            reasons.append(f"Completed {completed_count} LogBridge collaboration(s).")
        experience_score = min(15, exp_pts + history_pts)

        # 5. Availability (max 10)
        if expert.availability_status == ExpertProfile.AvailabilityStatus.AVAILABLE:
            availability_score = 10
            reasons.append("Currently available for immediate assignment.")
        elif expert.availability_status == ExpertProfile.AvailabilityStatus.BUSY:
            availability_score = 4
            warnings.append("Currently marked busy; response capacity may be limited.")
        else:
            availability_score = 0
            warnings.append("Currently marked unavailable for new collaborations.")
            unmet_requirements.append("Expert availability is currently unavailable.")

        total_score = int(
            max(
                0,
                min(
                    100,
                    skills_score
                    + category_score
                    + service_score
                    + experience_score
                    + availability_score,
                ),
            )
        )

        # Relevance check: prevent returning completely unrelated experts
        has_skill_overlap = bool(matched_verified or matched_unverified)
        has_domain_overlap = category_score > 0 or service_score > 0
        if effective_required_skills:
            is_relevant = has_skill_overlap or (category_score >= 20 and service_score >= 12)
        else:
            is_relevant = has_skill_overlap or has_domain_overlap

        if expert.availability_status == ExpertProfile.AvailabilityStatus.UNAVAILABLE and not include_unavailable and norm_avail != ExpertProfile.AvailabilityStatus.UNAVAILABLE:
            if is_relevant:
                unavailable_relevant_count += 1
            continue

        if not is_relevant and not include_weak:
            continue

        if effective_require_verified and effective_required_skills and not matched_verified:
            unverified_only_count += 1

        meets_org_requirements = (
            len(missing_skills) == 0
            and effective_years >= effective_min_exp
            and expert.availability_status != ExpertProfile.AvailabilityStatus.UNAVAILABLE
            and (
                not effective_require_verified
                or not effective_required_skills
                or (len(matched_unverified) == 0 and len(matched_verified) == len(effective_required_skills))
            )
        )

        is_selectable = bool(
            expert.is_eligible_for_collaboration
            and expert.availability_status != ExpertProfile.AvailabilityStatus.UNAVAILABLE
        )

        if not expert.is_eligible_for_collaboration:
            tier = "ineligible"
        elif expert.availability_status == ExpertProfile.AvailabilityStatus.UNAVAILABLE:
            tier = "unavailable"
        elif total_score >= 65 and meets_org_requirements:
            tier = "strong_match"
        elif total_score >= 30 and is_relevant:
            tier = "partial_match"
        else:
            tier = "low_match"

        # Annotate completion count onto instance for serializer consumption
        expert._completed_collaborations_count = completed_count  # type: ignore[attr-defined]

        effective_budget_summary = (
            budget_summary
            if budget_summary is not None
            else (collab.budget_summary if collab is not None else "")
        )
        budget_eval = evaluate_budget_compatibility(
            org_budget_summary=effective_budget_summary,
            expert_rate_summary=getattr(expert, "hourly_rate_summary", "")
            or getattr(expert, "rate_summary", ""),
            exchange_rate_to_org_currency=exchange_rate_to_org_currency,
            exchange_rate_source=exchange_rate_source,
            exchange_rate_timestamp=exchange_rate_timestamp,
        )
        if budget_eval["status"] == "compatible":
            reasons.append(budget_eval["explanation"])
        elif budget_eval["status"] in {"above_budget", "currency_mismatch", "currency_missing"}:
            warnings.append(budget_eval["explanation"])

        results.append(
            {
                "expert_obj": expert,
                "match_score": total_score,
                "recommendation_tier": tier,
                "is_selectable": is_selectable,
                "meets_org_requirements": meets_org_requirements,
                "score_breakdown": {
                    "skills": skills_score,
                    "category": category_score,
                    "service_context": service_score,
                    "experience": experience_score,
                    "availability": availability_score,
                },
                "budget_compatibility": budget_eval,
                "matched_verified_skills": matched_verified,
                "matched_unverified_skills": matched_unverified,
                "missing_skills": missing_skills,
                "missing_or_unverified_qualifications": missing_or_unverified,
                "unmet_requirements": unmet_requirements,
                "reasons": reasons,
                "warnings": warnings,
                "completed_collaborations_count": completed_count,
                "_sort_key": (
                    1 if meets_org_requirements else 0,
                    1 if is_selectable else 0,
                    total_score,
                    len(matched_verified),
                    effective_years,
                    completed_count,
                ),
            }
        )

    results.sort(key=lambda item: item["_sort_key"], reverse=True)
    bounded_limit = max(1, min(int(limit), 50))
    results = results[:bounded_limit]
    for item in results:
        item.pop("_sort_key", None)

    no_match_reason = ""
    if not results:
        reasons_parts: list[str] = []
        if effective_required_skills:
            reasons_parts.append(
                f"required skills/technologies ({', '.join(effective_required_skills)})"
            )
        reasons_parts.append(f"incident category '{monitoring_module}'")
        reasons_parts.append(f"service '{incident.service.slug}'")
        if effective_min_exp > 0:
            reasons_parts.append(f"minimum {effective_min_exp}y experience")
        no_match_reason = (
            f"No eligible available experts matched {', '.join(reasons_parts)}."
        )
        if unavailable_relevant_count > 0:
            no_match_reason += (
                f" {unavailable_relevant_count} relevant expert(s) are currently marked unavailable."
            )
    elif effective_require_verified and all(not r["meets_org_requirements"] for r in results):
        no_match_reason = (
            "No candidates satisfied all verified-skill or experience requirements; review unverified or partial matches below before deciding."
        )

    return {
        "incident_id": str(incident.id),
        "collaboration_request_id": str(collab.id) if collab is not None else None,
        "has_matches": len(results) > 0,
        "total_candidates_evaluated": evaluated_count,
        "auto_access_granted": False,
        "no_match_reason": no_match_reason,
        "criteria_summary": {
            "monitoring_module": monitoring_module,
            "affected_service": service_ctx["affected_service"],
            "upstream_services": service_ctx["upstream_services"],
            "downstream_services": service_ctx["downstream_services"],
            "rca_suspect_service": service_ctx["rca_suspect_service"],
            "required_skills": effective_required_skills,
            "minimum_experience_years": effective_min_exp,
            "require_verified_skills": effective_require_verified,
            "availability_filter": norm_avail,
            "budget_summary": (
                budget_summary
                if budget_summary is not None
                else (collab.budget_summary if collab is not None else "")
            ),
        },
        "results": results,
    }
