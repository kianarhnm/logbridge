"""Pure-Python compliance governance helpers (verified sources, framework catalog, GDPR Art. 33(5)/33/34).

Key invariants:
- Unverified regulatory sources (including unverified AFTA drafts) can NEVER become active
  mandatory controls or be claimed as established legal obligations.
- GDPR Art. 33 72-hour notification deadline is CONDITIONAL on confirmed personal-data breach
  obligation and territorial scope. Non-PII operational outages return deadline=None.
- Art. 33(5) internal breach recordkeeping is distinct from Art. 33 supervisory notification
  and Art. 34 data-subject communication.
- LogBridge supports organizational ISMS governance; it does NOT claim ISO 27001 certification,
  NIST certification, or AFTA compliance.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

ACTIVATABLE_SOURCE_STATUSES: frozenset[str] = frozenset({"verified"})
NON_ACTIVATABLE_SOURCE_STATUSES: frozenset[str] = frozenset(
    {"unverified", "under_review", "superseded", "rejected"}
)


@dataclass(frozen=True, slots=True)
class FrameworkRegistryEntry:
    """Authoritative metadata record for a security, incident, or regulatory framework."""

    framework_code: str
    framework_name: str
    official_document_title: str
    issuing_authority: str
    version: str
    publication_date: str
    official_source_url: str
    category: str  # "isms" | "guidance" | "regulation" | "national_directive"
    mandate_type: str  # "voluntary_standard" | "guidance" | "regulation" | "national_directive"
    verification_status: str  # "verified" | "unverified"
    last_reviewed_date: str
    applicability_conditions: str
    certification_claim_allowed: bool
    evidence_requirements: tuple[str, ...]
    limitations: str


CANONICAL_FRAMEWORK_CATALOG: tuple[FrameworkRegistryEntry, ...] = (
    FrameworkRegistryEntry(
        framework_code="ISO_27001_2022",
        framework_name="ISO/IEC 27001:2022",
        official_document_title=(
            "Information security, cybersecurity and privacy protection — "
            "Information security management systems — Requirements"
        ),
        issuing_authority="ISO/IEC JTC 1/SC 27",
        version="Third edition (2022)",
        publication_date="2022-10-25",
        official_source_url="https://www.iso.org/standard/27001",
        category="isms",
        mandate_type="voluntary_standard",
        verification_status="verified",
        last_reviewed_date="2026-12-29",
        applicability_conditions=(
            "Applies to organizations choosing to establish, implement, maintain, and continually "
            "improve an Information Security Management System (ISMS). Annex A contains 93 controls "
            "grouped into 4 themes: Organizational (37), People (8), Physical (14), Technological (34)."
        ),
        certification_claim_allowed=False,
        evidence_requirements=(
            "Documented ISMS scope and context",
            "Risk assessment and Risk Treatment Plan (RTP) records",
            "Statement of Applicability (SoA) with written exclusion justifications",
            "Control implementation evidence with SHA-256 digests and review timestamps",
            "Internal audit and management review logs",
        ),
        limitations=(
            "LogBridge provides software workflows that support an organization's ISMS evidence and "
            "SoA processes. LogBridge itself is NOT ISO/IEC 27001 certified."
        ),
    ),
    FrameworkRegistryEntry(
        framework_code="ISO_27035_SERIES",
        framework_name="ISO/IEC 27035 Series",
        official_document_title=(
            "Information technology — Information security incident management "
            "(Part 1: 2023, Part 2: 2023, Part 3: 2020; Part 4: 2024 coordination)"
        ),
        issuing_authority="ISO/IEC JTC 1/SC 27",
        version="27035-1:2023 (2nd ed.), 27035-2:2023 (2nd ed.), 27035-3:2020 (1st ed.), 27035-4:2024",
        publication_date="2023-02",
        official_source_url="https://www.iso.org/standard/78973.html",
        category="guidance",
        mandate_type="guidance",
        verification_status="verified",
        last_reviewed_date="2026-12-29",
        applicability_conditions=(
            "Operational guidance for incident management lifecycle: Plan and Prepare, Detection and "
            "Reporting, Assessment and Decision, Responses, and Lessons Learnt. No certification claim applies."
        ),
        certification_claim_allowed=False,
        evidence_requirements=(
            "Incident response plans, roles, and escalation procedures",
            "Structured detection, alert correlation, and incident timelines",
            "Assessment and decision records with immutable audit history",
            "Controlled response approvals, execution outputs, and independent verification",
            "Post-incident lessons learned archived in Knowledge Base",
        ),
        limitations=(
            "Concept-level alignment across lifecycle phases only. Clause-by-clause mapping is not "
            "asserted without licensed full-text verification inside the tenant's RegulatorySource registry."
        ),
    ),
    FrameworkRegistryEntry(
        framework_code="NIST_SP_800_61_R3",
        framework_name="NIST SP 800-61 Rev. 3",
        official_document_title=(
            "Incident Response Recommendations and Considerations for Cybersecurity Risk Management: "
            "A CSF 2.0 Community Profile"
        ),
        issuing_authority="National Institute of Standards and Technology (NIST)",
        version="Revision 3 (Final)",
        publication_date="2025-04-03",
        official_source_url="https://csrc.nist.gov/pubs/sp/800/61/r3/final",
        category="guidance",
        mandate_type="guidance",
        verification_status="verified",
        last_reviewed_date="2026-12-29",
        applicability_conditions=(
            "Voluntary guidance organizing incident response within NIST Cybersecurity Framework (CSF) 2.0 "
            "functions: Govern, Identify, Protect, Detect, Respond, Recover."
        ),
        certification_claim_allowed=False,
        evidence_requirements=(
            "Governance policies and authorization tiers (Govern)",
            "Service inventory, assets, and dependency graph (Identify)",
            "Sanitization gates, RBAC, and separation of duties (Protect)",
            "Telemetry, alert rules, and event correlation logs (Detect)",
            "Prioritization, human approval, containment/remediation audit trail (Respond)",
            "Independent verification, recovery confirmation, and lessons learned (Recover)",
        ),
        limitations=(
            "NIST SP 800-61 Rev. 3 is voluntary risk-management guidance, NOT a certification scheme. "
            "Correlation and operational priority indicators are heuristics, not calibrated breach probabilities."
        ),
    ),
    FrameworkRegistryEntry(
        framework_code="GDPR_2016_679",
        framework_name="EU GDPR (Reg. 2016/679)",
        official_document_title=(
            "Regulation (EU) 2016/679 — Articles 33(5), 33, and 34 (Personal Data Breach Obligations)"
        ),
        issuing_authority="European Parliament and Council of the European Union",
        version="Regulation (EU) 2016/679 (Consolidated)",
        publication_date="2016-04-27",
        official_source_url="https://eur-lex.europa.eu/eli/reg/2016/679/oj",
        category="regulation",
        mandate_type="regulation",
        verification_status="verified",
        last_reviewed_date="2026-12-29",
        applicability_conditions=(
            "Conditional legal obligation when processing falls within GDPR territorial/material scope "
            "and an incident involves a personal data breach. Art. 33(5) internal documentation, "
            "Art. 33 supervisory authority notification (72h clock), and Art. 34 data-subject "
            "communication are legally distinct assessments."
        ),
        certification_claim_allowed=False,
        evidence_requirements=(
            "Awareness timestamp (UTC) and incident reference",
            "Personal data categories and estimated affected data subjects",
            "Risk-to-rights-and-freedoms and high-risk assessment rationale",
            "Documented decision for notification or non-notification",
            "Approver identity, containment actions, and statutory deadline record",
        ),
        limitations=(
            "Software supports workflow documentation and conditional deadline math only; final legal "
            "applicability and notification filings require qualified legal counsel / DPO approval."
        ),
    ),
    FrameworkRegistryEntry(
        framework_code="AFTA_IRAN_UNVERIFIED",
        framework_name="Iranian AFTA Framework",
        official_document_title="Center for Strategic Research of AFTA Directives & Criteria (Unverified Baseline)",
        issuing_authority="Center for Strategic Research of AFTA (مرکز مدیریت راهبردی افتا)",
        version="UNVERIFIED",
        publication_date="",
        official_source_url="https://www.afta.gov.ir",
        category="national_directive",
        mandate_type="national_directive",
        verification_status="unverified",
        last_reviewed_date="2026-12-29",
        applicability_conditions=(
            "Applies only to organizations and vendors inside the legal scope of Iranian AFTA directives "
            "(such as critical national infrastructure and public-sector suppliers). Exact control IDs, "
            "clauses, and mandatory obligations MUST be imported from an official, checksummed document "
            "and independently verified before activation."
        ),
        certification_claim_allowed=False,
        evidence_requirements=(
            "Official published directive PDF/reference from afta.gov.ir",
            "Verified SHA-256 document checksum (64 hex chars)",
            "Recorded independent verifier identity and review timestamp",
        ),
        limitations=(
            "UNVERIFIED: No official AFTA clause catalog or control IDs are hardcoded in LogBridge. "
            "Unverified entries CANNOT be marked mandatory or used to claim AFTA compliance or certification."
        ),
    ),
)


def serialize_framework_catalog() -> list[dict[str, Any]]:
    """Return JSON-serializable copies of the canonical regulatory framework catalog."""
    return [
        {
            **asdict(entry),
            "evidence_requirements": list(entry.evidence_requirements),
        }
        for entry in CANONICAL_FRAMEWORK_CATALOG
    ]


def validate_regulatory_registry_entry(
    *,
    verification_status: str,
    mandate_type: str,
    document_checksum: str,
    verified_by_id: object | None,
) -> tuple[bool, str]:
    """Prevent unverified entries (e.g., AFTA drafts) from acting as mandatory legal obligations."""
    status = (verification_status or "").strip().lower()
    mandate = (mandate_type or "").strip().lower()
    if mandate == "mandatory" and status != "verified":
        return (
            False,
            f"Mandatory regulatory obligation requires verification_status='verified' (got '{status or 'missing'}').",
        )
    if status == "verified":
        return can_activate_regulatory_control(
            verification_status=status,
            document_checksum=document_checksum,
            verified_by_id=verified_by_id,
        )
    return (True, f"Regulatory entry remains non-active ('{status or 'unverified'}') until verified.")


def can_activate_regulatory_control(
    *,
    verification_status: str,
    document_checksum: str,
    verified_by_id: object | None,
) -> tuple[bool, str]:
    """Ensure only independently verified official documents can activate as mandatory controls."""
    status = (verification_status or "").strip().lower()
    if status != "verified":
        return (
            False,
            f"Regulatory source status '{status or 'missing'}' cannot be activated; only 'verified' sources are permitted.",
        )
    cleaned_checksum = (document_checksum or "").strip()
    if not cleaned_checksum or len(cleaned_checksum) < 32:
        return (False, "Verified regulatory source requires a valid SHA-256 document checksum.")
    if verified_by_id is None:
        return (False, "Verified regulatory source requires a recorded verifier identity.")
    return (True, "Verified regulatory source is eligible for activation.")


def compute_conditional_gdpr_art33_deadline(
    *,
    is_personal_data_breach: bool | None,
    gdpr_scope_applies: bool | None,
    risk_to_rights_and_freedoms: bool | None,
    awareness_at: datetime | None,
) -> tuple[datetime | None, str]:
    """Compute conditional GDPR Art. 33(1) 72-hour deadline ONLY when legally applicable.

    Returns (deadline_utc_or_None, rationale).
    Never treats None (unassessed/unknown) as False.
    """
    if is_personal_data_breach is None:
        return (
            None,
            "Personal-data breach status is unassessed (INSUFFICIENT_DATA); no deadline computed.",
        )
    if not is_personal_data_breach:
        return (
            None,
            "No personal-data breach confirmed; GDPR Art. 33 72-hour clock does not apply.",
        )
    if gdpr_scope_applies is None:
        return (
            None,
            "GDPR territorial/processing scope is unassessed (INSUFFICIENT_DATA); no deadline computed.",
        )
    if not gdpr_scope_applies:
        return (
            None,
            "GDPR territorial/processing scope not applicable; record rationale in internal register if needed.",
        )
    if risk_to_rights_and_freedoms is None:
        return (
            None,
            "Risk to rights and freedoms is unassessed (INSUFFICIENT_DATA); no deadline computed.",
        )
    if not risk_to_rights_and_freedoms:
        return (
            None,
            "Breach assessed unlikely to result in risk to rights/freedoms; supervisory notification not triggered (still log in Art. 33(5) internal register).",
        )
    if awareness_at is None:
        return (
            None,
            "Personal-data breach is assessable, but awareness timestamp is not yet recorded.",
        )
    utc_aware = (
        awareness_at.replace(tzinfo=UTC)
        if awareness_at.tzinfo is None
        else awareness_at.astimezone(UTC)
    )
    return (
        utc_aware + timedelta(hours=72),
        "Conditional GDPR Art. 33(1) 72-hour supervisory notification deadline computed from awareness timestamp.",
    )


@dataclass(frozen=True, slots=True)
class GdprBreachObligationAssessment:
    """Distinct evaluation for GDPR Articles 33(5), 33, and 34 with fail-closed insufficient data."""

    art33_5_internal_register_required: bool
    art33_supervisory_notification_state: str  # "not_applicable" | "not_required" | "required" | "insufficient_data"
    art33_notification_deadline: datetime | None
    art34_data_subject_communication_state: str  # "not_applicable" | "not_required" | "required" | "insufficient_data"
    missing_fields: tuple[str, ...]
    rationale: str


def evaluate_gdpr_breach_obligations(
    *,
    is_personal_data_breach: bool | None,
    gdpr_scope_applies: bool | None,
    risk_to_rights_and_freedoms: bool | None,
    high_risk_to_individuals: bool | None,
    awareness_at: datetime | None,
    affected_data_summary: str = "",
    art33_decision_rationale: str = "",
) -> GdprBreachObligationAssessment:
    """Evaluate Art. 33(5), Art. 33, and Art. 34 obligations separately without assuming breach."""
    missing: list[str] = []

    if is_personal_data_breach is None:
        missing.append("is_personal_data_breach")
        return GdprBreachObligationAssessment(
            art33_5_internal_register_required=False,
            art33_supervisory_notification_state="insufficient_data",
            art33_notification_deadline=None,
            art34_data_subject_communication_state="insufficient_data",
            missing_fields=tuple(missing),
            rationale="Personal data breach determination is missing; failing closed as INSUFFICIENT_DATA.",
        )

    if not is_personal_data_breach:
        if risk_to_rights_and_freedoms is True or high_risk_to_individuals is True:
            missing.append("contradictory_breach_assessment")
            return GdprBreachObligationAssessment(
                art33_5_internal_register_required=False,
                art33_supervisory_notification_state="insufficient_data",
                art33_notification_deadline=None,
                art34_data_subject_communication_state="insufficient_data",
                missing_fields=tuple(missing),
                rationale=(
                    "Contradictory assessment: is_personal_data_breach=False conflicts with positive "
                    "risk flags; failing closed as INSUFFICIENT_DATA."
                ),
            )
        return GdprBreachObligationAssessment(
            art33_5_internal_register_required=False,
            art33_supervisory_notification_state="not_applicable",
            art33_notification_deadline=None,
            art34_data_subject_communication_state="not_applicable",
            missing_fields=(),
            rationale="Not a personal data breach; GDPR Art. 33(5), Art. 33, and Art. 34 do not trigger.",
        )

    if gdpr_scope_applies is None:
        missing.append("gdpr_scope_applies")
        return GdprBreachObligationAssessment(
            art33_5_internal_register_required=True,
            art33_supervisory_notification_state="insufficient_data",
            art33_notification_deadline=None,
            art34_data_subject_communication_state="insufficient_data",
            missing_fields=tuple(missing),
            rationale="Personal data breach confirmed but GDPR scope is unassessed; log internally and fail closed.",
        )

    if not gdpr_scope_applies:
        return GdprBreachObligationAssessment(
            art33_5_internal_register_required=True,
            art33_supervisory_notification_state="not_applicable",
            art33_notification_deadline=None,
            art34_data_subject_communication_state="not_applicable",
            missing_fields=(),
            rationale="GDPR scope does not apply; retain internal breach record and legal rationale.",
        )

    # Personal data breach IS in GDPR scope -> Art. 33(5) internal documentation always applies.
    if not (affected_data_summary or "").strip():
        missing.append("affected_data_summary")
    if risk_to_rights_and_freedoms is None:
        missing.append("risk_to_rights_and_freedoms")
        art33_state = "insufficient_data"
        deadline = None
    elif not risk_to_rights_and_freedoms:
        art33_state = "not_required"
        deadline = None
        if not (art33_decision_rationale or "").strip():
            missing.append("art33_decision_rationale")
    else:
        deadline, _ = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            awareness_at=awareness_at,
        )
        if deadline is None:
            missing.append("awareness_at")
            art33_state = "insufficient_data"
        else:
            art33_state = "required"

    if high_risk_to_individuals is None:
        missing.append("high_risk_to_individuals")
        art34_state = "insufficient_data"
    elif high_risk_to_individuals:
        art34_state = "required"
        if risk_to_rights_and_freedoms is False:
            missing.append("contradictory_risk_assessment")
            art33_state = "insufficient_data"
            deadline = None
    else:
        art34_state = "not_required"

    rationale = (
        "Art. 33(5) internal documentation is required. "
        f"Art. 33 supervisory assessment: {art33_state}. "
        f"Art. 34 data-subject communication: {art34_state}."
    )
    if missing:
        rationale += f" Missing assessment data: {', '.join(missing)}."

    return GdprBreachObligationAssessment(
        art33_5_internal_register_required=True,
        art33_supervisory_notification_state=art33_state,
        art33_notification_deadline=deadline,
        art34_data_subject_communication_state=art34_state,
        missing_fields=tuple(missing),
        rationale=rationale,
    )
