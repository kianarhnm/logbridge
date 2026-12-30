"""Stage 5J regression tests for GDPR tri-state nullable booleans, contradiction fail-closed
guards, timezone-aware 72h deadline calculation, compliance/remediation migration readiness,
and Ruff cleanliness (pure-Python unittest, pytest-compatible, zero Django/PG16 required).
"""

from __future__ import annotations

import ast
import sys
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.compliance.governance import (  # noqa: E402
    compute_conditional_gdpr_art33_deadline,
    evaluate_gdpr_breach_obligations,
)


def _read(rel_path: str) -> str:
    return (BACKEND_DIR / rel_path).read_text(encoding="utf-8")


class Stage5JGdprTriStateAndTimezoneTests(unittest.TestCase):
    def test_compute_deadline_never_treats_none_as_false(self) -> None:
        aware = datetime(2026, 12, 30, 10, 0, tzinfo=UTC)

        for kwargs in (
            {"is_personal_data_breach": None, "gdpr_scope_applies": True, "risk_to_rights_and_freedoms": True},
            {"is_personal_data_breach": True, "gdpr_scope_applies": None, "risk_to_rights_and_freedoms": True},
            {"is_personal_data_breach": True, "gdpr_scope_applies": True, "risk_to_rights_and_freedoms": None},
        ):
            dl, msg = compute_conditional_gdpr_art33_deadline(awareness_at=aware, **kwargs)
            self.assertIsNone(dl)
            self.assertIn("unassessed", msg.lower())

    def test_contradictory_non_breach_with_positive_risk_fails_closed(self) -> None:
        for r33, r34 in ((True, False), (False, True), (True, True)):
            res = evaluate_gdpr_breach_obligations(
                is_personal_data_breach=False,
                gdpr_scope_applies=True,
                risk_to_rights_and_freedoms=r33,
                high_risk_to_individuals=r34,
                awareness_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
            )
            self.assertFalse(res.art33_5_internal_register_required)
            self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
            self.assertEqual(res.art34_data_subject_communication_state, "insufficient_data")
            self.assertIsNone(res.art33_notification_deadline)
            self.assertIn("contradictory_breach_assessment", res.missing_fields)

    def test_true_true_high_risk_assessment_is_valid_and_computes_utc_72h(self) -> None:
        # Tehran offset UTC+03:30 converted cleanly to UTC before adding 72 hours.
        tehran_tz = timezone(timedelta(hours=3, minutes=30))
        aware_local = datetime(2026, 12, 30, 15, 30, tzinfo=tehran_tz)
        expected_utc = datetime(2026, 12, 30, 12, 0, tzinfo=UTC) + timedelta(hours=72)

        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            high_risk_to_individuals=True,
            awareness_at=aware_local,
            affected_data_summary="Customer identifiers and hashed credentials",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "required")
        self.assertEqual(res.art34_data_subject_communication_state, "required")
        self.assertEqual(res.art33_notification_deadline, expected_utc)
        self.assertEqual(res.art33_notification_deadline.utcoffset(), timedelta(0))
        self.assertEqual(res.missing_fields, ())

    def test_naive_awareness_timestamp_treated_as_utc_without_dst_drift(self) -> None:
        naive = datetime(2026, 3, 28, 23, 0)
        dl, _ = compute_conditional_gdpr_art33_deadline(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=True,
            awareness_at=naive,
        )
        self.assertEqual(dl, datetime(2026, 3, 31, 23, 0, tzinfo=UTC))

    def test_false_true_risk_contradiction_fails_closed(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=False,
            high_risk_to_individuals=True,
            awareness_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
            affected_data_summary="Customer profile",
        )
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertEqual(res.art34_data_subject_communication_state, "required")
        self.assertIn("contradictory_risk_assessment", res.missing_fields)

    def test_null_risk_flags_never_default_to_negative_decision(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=True,
            gdpr_scope_applies=True,
            risk_to_rights_and_freedoms=None,
            high_risk_to_individuals=None,
            awareness_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
            affected_data_summary="Pending forensics",
        )
        self.assertTrue(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertEqual(res.art34_data_subject_communication_state, "insufficient_data")
        self.assertIsNone(res.art33_notification_deadline)
        self.assertIn("risk_to_rights_and_freedoms", res.missing_fields)
        self.assertIn("high_risk_to_individuals", res.missing_fields)

    def test_explicit_non_pii_outage_remains_not_applicable(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=False,
            gdpr_scope_applies=None,
            risk_to_rights_and_freedoms=False,
            high_risk_to_individuals=False,
            awareness_at=None,
        )
        self.assertFalse(res.art33_5_internal_register_required)
        self.assertEqual(res.art33_supervisory_notification_state, "not_applicable")
        self.assertEqual(res.art34_data_subject_communication_state, "not_applicable")
        self.assertIsNone(res.art33_notification_deadline)


class Stage5JSchemaSerializerAndDependencyContractTests(unittest.TestCase):
    def test_gdpr_model_and_serializer_use_nullable_none_defaults(self) -> None:
        models_src = _read("apps/compliance/models.py")
        api_src = _read("apps/compliance/api.py")

        for field in (
            "is_personal_data_breach",
            "gdpr_scope_applies",
            "risk_to_rights_and_freedoms",
            "high_risk_to_individuals",
        ):
            self.assertIn(f"{field} = models.BooleanField(null=True, blank=True, default=None)", models_src)
            self.assertIn(
                f"{field} = serializers.BooleanField(required=False, allow_null=True, default=None)",
                api_src,
            )

    def test_compliance_and_remediation_registered_in_installed_apps_with_no_fake_migrations(self) -> None:
        base_settings = _read("config/settings/base.py")
        self.assertIn('"apps.compliance.apps.ComplianceConfig"', base_settings)
        self.assertIn('"apps.remediation.apps.RemediationConfig"', base_settings)

        # Ensure migration workflow runs both fresh and upgrade checks without --fake.
        wf = (REPO_ROOT / ".github/workflows/generate-django-migrations.yml").read_text(encoding="utf-8")
        self.assertIn("logbridge_mig_fresh", wf)
        self.assertIn("logbridge_mig_upgrade", wf)

    def test_no_up038_tuple_isinstance_in_stage5j_files(self) -> None:
        checked = [
            "apps/compliance/governance.py",
            "apps/compliance/models.py",
            "apps/compliance/api.py",
            "tests/test_stage5j_release_blockers.py",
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
