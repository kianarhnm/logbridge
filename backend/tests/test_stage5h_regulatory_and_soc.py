"""Stage 5H pure-Python verification tests for regulatory catalog, GDPR Art. 33(5)/33/34,
policy obligation fail-closed semantics, and API/URL wiring (zero Django/PG16 required).
"""

from __future__ import annotations

import ast
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.compliance.governance import (  # noqa: E402
    CANONICAL_FRAMEWORK_CATALOG,
    evaluate_gdpr_breach_obligations,
    serialize_framework_catalog,
    validate_regulatory_registry_entry,
)
from apps.policies.governance import (  # noqa: E402
    ThreeStateResult,
    evaluate_incident_policy_obligations,
)


def _read(rel_path: str) -> str:
    return (BACKEND_DIR / rel_path).read_text(encoding="utf-8")


class Stage5HRegulatoryCatalogTests(unittest.TestCase):
    def test_canonical_catalog_contains_five_frameworks_with_verified_dates_and_no_cert_claims(self) -> None:
        by_code = {entry.framework_code: entry for entry in CANONICAL_FRAMEWORK_CATALOG}
        expected_codes = {
            "ISO_27001_2022",
            "ISO_27035_SERIES",
            "NIST_SP_800_61_R3",
            "GDPR_2016_679",
            "AFTA_IRAN_UNVERIFIED",
        }
        self.assertEqual(set(by_code.keys()), expected_codes)

        # Verified publication dates (ISO 27001:2022 & NIST SP 800-61 Rev. 3)
        self.assertEqual(by_code["ISO_27001_2022"].publication_date, "2022-10-25")
        self.assertEqual(by_code["ISO_27001_2022"].verification_status, "verified")
        self.assertEqual(by_code["NIST_SP_800_61_R3"].publication_date, "2025-04-03")
        self.assertEqual(by_code["NIST_SP_800_61_R3"].verification_status, "verified")
        self.assertEqual(by_code["ISO_27035_SERIES"].verification_status, "verified")
        self.assertEqual(by_code["GDPR_2016_679"].verification_status, "verified")

        # Iranian AFTA MUST stay strictly unverified with zero fabricated publication date/clauses.
        afta = by_code["AFTA_IRAN_UNVERIFIED"]
        self.assertEqual(afta.verification_status, "unverified")
        self.assertEqual(afta.version, "UNVERIFIED")
        self.assertEqual(afta.publication_date, "")
        self.assertEqual(afta.official_source_url, "https://www.afta.gov.ir")
        self.assertIn("no official afta clause catalog", afta.limitations.lower())

        # None of the catalog entries may assert certification.
        for entry in CANONICAL_FRAMEWORK_CATALOG:
            self.assertFalse(
                entry.certification_claim_allowed,
                f"Framework {entry.framework_code} must never allow certification claims.",
            )

        serialized = serialize_framework_catalog()
        self.assertEqual(len(serialized), 5)
        self.assertIsInstance(serialized[0]["evidence_requirements"], list)

    def test_validate_regulatory_registry_entry_blocks_unverified_mandatory(self) -> None:
        ok, msg = validate_regulatory_registry_entry(
            verification_status="unverified",
            mandate_type="mandatory",
            document_checksum="",
            verified_by_id=None,
        )
        self.assertFalse(ok)
        self.assertIn("verified", msg.lower())

        ok_missing_checksum, _ = validate_regulatory_registry_entry(
            verification_status="verified",
            mandate_type="mandatory",
            document_checksum="short",
            verified_by_id="usr-verifier-1",
        )
        self.assertFalse(ok_missing_checksum)

        ok_missing_verifier, _ = validate_regulatory_registry_entry(
            verification_status="verified",
            mandate_type="mandatory",
            document_checksum="a" * 64,
            verified_by_id=None,
        )
        self.assertFalse(ok_missing_verifier)

        ok_valid, _ = validate_regulatory_registry_entry(
            verification_status="verified",
            mandate_type="mandatory",
            document_checksum="a" * 64,
            verified_by_id="usr-verifier-1",
        )
        self.assertTrue(ok_valid)

        # Unverified non-mandatory draft may remain stored in inactive state.
        ok_inactive, inactive_msg = validate_regulatory_registry_entry(
            verification_status="unverified",
            mandate_type="national_directive",
            document_checksum="",
            verified_by_id=None,
        )
        self.assertTrue(ok_inactive)
        self.assertIn("non-active", inactive_msg.lower())


class Stage5HGdprObligationTests(unittest.TestCase):
    def test_non_pii_outage_does_not_trigger_gdpr(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=False,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=False,
            high_risk_to_individuals=False,
            awareness_at=datetime(2026, 12, 29, 8, 0, tzinfo=UTC),
        )
        self.assertFalse(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "not_applicable")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertEqual(res.art34_data_subject_communication_state, "not_applicable")

    def test_missing_breach_determination_fails_closed(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=None,
            gdpr_scope_applies=None,
            risk_to_rights_and_freedoms=None,
            high_risk_to_individuals=None,
            awareness_at=None,
        )
        self.assertFalse(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertEqual(res.art34_data_subject_communication_state, "insufficient_data")
        self.assertIn("is_personal_data_breach", res.missing_fields)

    def test_out_of_scope_breach_retains_internal_record_only(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=False,
            risk_to_rights_and_freedoms=True,
            high_risk_to_individuals=True,
            awareness_at=datetime(2026, 12, 29, 8, 0, tzinfo=UTC),
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "not_applicable")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertEqual(res.art34_data_subject_communication_state, "not_applicable")

    def test_low_risk_in_scope_breach_requires_art33_5_not_art33_or_34(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=False,
            high_risk_to_individuals=False,
            awareness_at=datetime(2026, 12, 29, 8, 0, tzinfo=UTC),
            affected_data_summary="Encrypted test backups only",
            art33_decision_rationale="Keys unaffected; no risk to rights and freedoms.",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "not_required")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertEqual(res.art34_data_subject_communication_state, "not_required")
        self.assertEqual(res.missing_fields, ())

    def test_risk_breach_without_awareness_timestamp_returns_insufficient_data(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            high_risk_to_individuals=False,
            awareness_at=None,
            affected_data_summary="Customer emails",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertIn("awareness_at", res.missing_fields)

    def test_high_risk_in_scope_breach_triggers_72h_clock_and_art34(self) -> None:
        aware = datetime(2026, 12, 29, 8, 15, tzinfo=UTC)
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            high_risk_to_individuals=True,
            awareness_at=aware,
            affected_data_summary="EU customer account metadata",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "required")
        self.assertEqual(res.art33_notification_deadline, aware + timedelta(hours=72))
        self.assertEqual(res.art34_data_subject_communication_state, "required")
        self.assertEqual(res.missing_fields, ())

    def test_contradictory_high_risk_without_art33_risk_fails_closed(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=False,
            high_risk_to_individuals=True,
            awareness_at=datetime(2026, 12, 29, 8, 15, tzinfo=UTC),
            affected_data_summary="EU customer payment profile metadata",
            art33_decision_rationale="Contradictory flag test",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertEqual(res.art34_data_subject_communication_state, "required")
        self.assertIn("contradictory_risk_assessment", res.missing_fields)


class Stage5HPolicyObligationTests(unittest.TestCase):
    def _base_kwargs(self) -> dict[str, object]:
        return {
            "framework_code": "NIST_SP_800_61_R3",
            "requirement_ref": "RS.MI-01",
            "control_code": "A.5.24",
            "policy_id": "POL-SEC-01",
            "policy_domain": "security",
            "is_mandatory": True,
            "regulatory_source_verified": True,
            "enforcement_mode": "require_approval",
            "policy_condition_state": ThreeStateResult.MET,
            "incident_id": "INC-HS-2026-0412",
            "incident_category": "security",
            "incident_priority": "P1",
            "incident_service_id": "srv-auth-service",
            "incident_environment_id": "env-prod",
            "policy_service_id": "srv-auth-service",
            "policy_environment_id": "env-prod",
            "target_asset_id": "asset-waf-edge-01",
            "target_asset_service_id": "srv-auth-service",
            "target_asset_environment_id": "env-prod",
            "soc_tier": "L3",
            "action_code": "block_source_ip_edge",
            "action_tier": 3,
            "has_independent_approval": True,
            "requester_id": "usr-l2",
            "approver_id": "usr-l3",
            "evidence_count": 2,
        }

    def test_missing_evidence_never_evaluates_met(self) -> None:
        kwargs = self._base_kwargs()
        kwargs["evidence_count"] = 0
        res = evaluate_incident_policy_obligations(**kwargs)  # type: ignore[arg-type]
        self.assertEqual(res.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertEqual(res.decision, "insufficient_data")
        self.assertTrue(res.fail_closed)

    def test_unverified_mandatory_regulatory_fails_closed_even_in_emergency(self) -> None:
        kwargs = self._base_kwargs()
        kwargs.update(
            {
                "framework_code": "AFTA_IRAN_UNVERIFIED",
                "policy_domain": "regulatory",
                "is_mandatory": True,
                "regulatory_source_verified": False,
                "is_emergency": True,
            }
        )
        res = evaluate_incident_policy_obligations(**kwargs)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "block")
        self.assertEqual(res.compliance_state, ThreeStateResult.INSUFFICIENT_DATA)
        self.assertTrue(res.emergency_override_blocked)
        self.assertIn("mandatory_regulatory_source_unverified", res.blockers)

    def test_tier5_blocked_even_in_emergency(self) -> None:
        kwargs = self._base_kwargs()
        kwargs.update({"action_tier": 5, "is_emergency": True})
        res = evaluate_incident_policy_obligations(**kwargs)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "block")
        self.assertTrue(res.emergency_override_blocked)
        self.assertIn("action_tier_prohibited", res.blockers)

    def test_sod_violation_blocked_and_soc_tier_never_grants_action_tier(self) -> None:
        kwargs = self._base_kwargs()
        kwargs.update({"requester_id": "usr-same", "approver_id": "usr-same", "has_independent_approval": False})
        res = evaluate_incident_policy_obligations(**kwargs)  # type: ignore[arg-type]
        self.assertEqual(res.decision, "block")
        self.assertIn("sod_violation", res.blockers)
        self.assertIn("independent_approval_required", res.blockers)
        self.assertFalse(res.traceability_chain["incident"]["soc_tier_grants_action_tier"])


class Stage5HStaticWiringAndRuffHygieneTests(unittest.TestCase):
    def test_compliance_urls_and_api_wiring(self) -> None:
        urls_src = _read("apps/compliance/urls.py")
        api_src = _read("apps/compliance/api.py")
        gov_src = _read("apps/compliance/governance.py")

        self.assertIn('path("compliance/registry-catalog/"', urls_src)
        self.assertIn("ComplianceRegistryCatalogView", urls_src)
        self.assertIn("class ComplianceRegistryCatalogView", api_src)
        self.assertIn("def get_obligation_assessment", api_src)
        self.assertIn("serialize_framework_catalog", api_src)
        self.assertIn("evaluate_gdpr_breach_obligations", api_src)

        # Ensure zero invented AFTA clause identifiers appear in governance catalog.
        self.assertNotIn("AFTA-CLAUSE-", gov_src)
        self.assertNotIn("AFTA-CTRL-", gov_src)
        self.assertNotIn("AFTA-1.", gov_src)

    def test_no_up038_tuple_isinstance_in_stage5h_python_files(self) -> None:
        checked = [
            "apps/compliance/governance.py",
            "apps/compliance/api.py",
            "apps/compliance/urls.py",
            "tests/test_stage5h_regulatory_and_soc.py",
        ]
        hits: list[str] = []
        for rel in checked:
            tree = ast.parse(_read(rel), filename=rel)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "isinstance"
                    and len(node.args) == 2
                    and isinstance(node.args[1], ast.Tuple)
                ):
                    hits.append(f"{rel}:{node.lineno}")
        self.assertEqual(hits, [], f"UP038 tuple isinstance found: {hits}")


if __name__ == "__main__":
    unittest.main()
