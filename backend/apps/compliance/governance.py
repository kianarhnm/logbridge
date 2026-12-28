"""Pure-Python compliance governance helpers (verified sources + conditional GDPR Art. 33 clock).

Key invariants:
- Unverified regulatory sources (including unverified AFTA drafts) can NEVER become active
  mandatory controls.
- GDPR Art. 33 72-hour notification deadline is CONDITIONAL on confirmed personal-data breach
  obligation and territorial scope. Non-PII operational outages return deadline=None.
- Art. 33(5) internal breach recordkeeping is distinct from Art. 33 supervisory notification
  and Art. 34 data-subject communication.
- LogBridge supports organizational ISMS governance; it does NOT claim certification.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

ACTIVATABLE_SOURCE_STATUSES: frozenset[str] = frozenset({"verified"})
NON_ACTIVATABLE_SOURCE_STATUSES: frozenset[str] = frozenset(
    {"unverified", "under_review", "superseded", "rejected"}
)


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
    if not (document_checksum or "").strip() or len((document_checksum or "").strip()) < 32:
        return (False, "Verified regulatory source requires a valid SHA-256 document checksum.")
    if verified_by_id is None:
        return (False, "Verified regulatory source requires a recorded verifier identity.")
    return (True, "Verified regulatory source is eligible for activation.")


def compute_conditional_gdpr_art33_deadline(
    *,
    is_personal_data_breach: bool,
    gdpr_scope_applies: bool,
    risk_to_rights_and_freedoms: bool,
    awareness_at: datetime | None,
) -> tuple[datetime | None, str]:
    """Compute conditional GDPR Art. 33(1) 72-hour deadline ONLY when legally applicable.

    Returns (deadline_utc_or_None, rationale).
    """
    if not is_personal_data_breach:
        return (
            None,
            "No personal-data breach confirmed; GDPR Art. 33 72-hour clock does not apply.",
        )
    if not gdpr_scope_applies:
        return (
            None,
            "GDPR territorial/processing scope not applicable; record rationale in internal register if needed.",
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
        awareness_at.replace(tzinfo=timezone.utc)
        if awareness_at.tzinfo is None
        else awareness_at.astimezone(timezone.utc)
    )
    return (
        utc_aware + timedelta(hours=72),
        "Conditional GDPR Art. 33(1) 72-hour supervisory notification deadline computed from awareness timestamp.",
    )
