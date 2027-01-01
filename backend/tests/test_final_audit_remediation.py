"""Pure-Python regression tests for the Final Audit & Remediation stage.

Runnable with Python stdlib unittest (no Django/PostgreSQL required).
Tests actual source logic from matching.py, escrow_contract.py, policies/governance.py,
compliance/governance.py, compliance/api.py, and CI workflow definitions.
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from apps.collaboration import escrow_contract
from apps.compliance.governance import (
    CANONICAL_FRAMEWORK_CATALOG,
    evaluate_gdpr_breach_obligations,
)
from apps.policies.governance import (
    DOMAIN_PRECEDENCE,
    ThreeStateResult,
    normalize_condition_state,
)


def _load_matching_budget_helpers() -> dict[str, Any]:
    """Load real budget helper AST definitions from matching.py without Django imports."""
    source_path = BACKEND_ROOT / "apps" / "collaboration" / "matching.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    target_names = {
        "_ISO_CURRENCY_RE",
        "_AMOUNT_RE",
        "_NEGOTIABLE_HINTS",
        "parse_monetary_summary",
        "evaluate_budget_compatibility",
    }
    selected_nodes: list[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in target_names:
            selected_nodes.append(node)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id in target_names:
                    selected_nodes.append(node)
                    break

    module = ast.Module(body=selected_nodes, type_ignores=[])
    ns: dict[str, Any] = {
        "re": re,
        "Decimal": Decimal,
        "InvalidOperation": InvalidOperation,
        "Any": Any,
    }
    exec(compile(module, str(source_path), "exec"), ns)
    return ns


_MATCHING = _load_matching_budget_helpers()
parse_monetary_summary = _MATCHING["parse_monetary_summary"]
evaluate_budget_compatibility = _MATCHING["evaluate_budget_compatibility"]


class TestBudgetCompatibilityAndMatching(unittest.TestCase):
    def test_parse_monetary_summary_currencies_and_ranges(self) -> None:
        usd = parse_monetary_summary("$120 - $180/hr")
        self.assertEqual(usd["currency"], "USD")
        self.assertEqual(usd["min_amount"], "120")
        self.assertEqual(usd["max_amount"], "180")
        self.assertFalse(usd["is_negotiable"])

        irt = parse_monetary_summary("2,500,000 تومان توافقی")
        self.assertEqual(irt["currency"], "IRT")
        self.assertEqual(irt["min_amount"], "2500000")
        self.assertTrue(irt["is_negotiable"])

        irr = parse_monetary_summary("50,000,000 ریال")
        self.assertEqual(irr["currency"], "IRR")
        self.assertEqual(irr["max_amount"], "50000000")

        eur = parse_monetary_summary("€95.50/hr")
        self.assertEqual(eur["currency"], "EUR")
        self.assertEqual(eur["min_amount"], "95.50")

    def test_negotiable_and_unspecified_candidates_are_never_excluded(self) -> None:
        neg = evaluate_budget_compatibility(
            org_budget_summary="USD 150/hr",
            expert_rate_summary="Negotiable",
        )
        self.assertEqual(neg["status"], "negotiable")
        self.assertFalse(neg["excluded"])
        self.assertFalse(neg["comparable"])

        unspec = evaluate_budget_compatibility(
            org_budget_summary="USD 150/hr",
            expert_rate_summary="",
        )
        self.assertEqual(unspec["status"], "unspecified")
        self.assertFalse(unspec["excluded"])
        self.assertFalse(unspec["comparable"])

    def test_same_currency_decimal_precision_and_retention(self) -> None:
        fit = evaluate_budget_compatibility(
            org_budget_summary="USD 100.30",
            expert_rate_summary="USD 100.30",
        )
        self.assertEqual(fit["status"], "compatible")
        self.assertTrue(fit["comparable"])
        self.assertFalse(fit["excluded"])

        above = evaluate_budget_compatibility(
            org_budget_summary="USD 100.00",
            expert_rate_summary="USD 100.01",
        )
        self.assertEqual(above["status"], "above_budget")
        self.assertTrue(above["comparable"])
        self.assertFalse(above["excluded"])

    def test_cross_currency_requires_explicit_fx_source_and_timestamp(self) -> None:
        blocked_no_fx = evaluate_budget_compatibility(
            org_budget_summary="USD 200",
            expert_rate_summary="EUR 150",
        )
        self.assertEqual(blocked_no_fx["status"], "currency_mismatch")
        self.assertFalse(blocked_no_fx["comparable"])
        self.assertFalse(blocked_no_fx["excluded"])

        blocked_no_source = evaluate_budget_compatibility(
            org_budget_summary="USD 200",
            expert_rate_summary="EUR 150",
            exchange_rate_to_org_currency="1.10",
            exchange_rate_timestamp="2026-12-31T10:00:00Z",
        )
        self.assertEqual(blocked_no_source["status"], "currency_mismatch")

        blocked_no_timestamp = evaluate_budget_compatibility(
            org_budget_summary="USD 200",
            expert_rate_summary="EUR 150",
            exchange_rate_to_org_currency="1.10",
            exchange_rate_source="ECB",
        )
        self.assertEqual(blocked_no_timestamp["status"], "currency_mismatch")

        allowed = evaluate_budget_compatibility(
            org_budget_summary="USD 200",
            expert_rate_summary="EUR 150",
            exchange_rate_to_org_currency="1.10",
            exchange_rate_source="ECB",
            exchange_rate_timestamp="2026-12-31T10:00:00Z",
        )
        self.assertEqual(allowed["status"], "compatible")
        self.assertTrue(allowed["comparable"])
        self.assertEqual(allowed["fx_applied"]["from_currency"], "EUR")
        self.assertEqual(allowed["fx_applied"]["to_currency"], "USD")
        self.assertEqual(allowed["fx_applied"]["source"], "ECB")

    def test_invalid_fx_rate_rejected_safely(self) -> None:
        for bad_fx in ("0", "-1.2", "NaN", "Infinity", "not-a-number"):
            res = evaluate_budget_compatibility(
                org_budget_summary="USD 200",
                expert_rate_summary="EUR 150",
                exchange_rate_to_org_currency=bad_fx,
                exchange_rate_source="ECB",
                exchange_rate_timestamp="2026-12-31T10:00:00Z",
            )
            self.assertEqual(res["status"], "currency_mismatch", msg=f"bad_fx={bad_fx}")
            self.assertFalse(res["comparable"])
            self.assertFalse(res["excluded"])

    def test_missing_currency_does_not_compare(self) -> None:
        res = evaluate_budget_compatibility(
            org_budget_summary="150",
            expert_rate_summary="100",
        )
        self.assertEqual(res["status"], "currency_missing")
        self.assertFalse(res["comparable"])
        self.assertFalse(res["excluded"])


class TestGovernanceAndSecurityInvariants(unittest.TestCase):
    def test_live_settlement_remains_disabled(self) -> None:
        self.assertIs(escrow_contract.LIVE_SETTLEMENT_ENABLED, False)

    def test_policy_domain_precedence_order(self) -> None:
        self.assertGreater(DOMAIN_PRECEDENCE["regulatory"], DOMAIN_PRECEDENCE["security"])
        self.assertGreater(DOMAIN_PRECEDENCE["security"], DOMAIN_PRECEDENCE["emergency"])
        self.assertGreater(DOMAIN_PRECEDENCE["emergency"], DOMAIN_PRECEDENCE["operational"])

    def test_missing_condition_never_evaluates_as_met(self) -> None:
        self.assertEqual(normalize_condition_state("ok", None), ThreeStateResult.INSUFFICIENT_DATA)
        self.assertEqual(normalize_condition_state("insufficient_data", True), ThreeStateResult.INSUFFICIENT_DATA)

    def test_afta_remains_unverified_and_no_certification_allowed(self) -> None:
        by_code = {entry.framework_code: entry for entry in CANONICAL_FRAMEWORK_CATALOG}
        self.assertIn("AFTA_IRAN_UNVERIFIED", by_code)
        self.assertEqual(by_code["AFTA_IRAN_UNVERIFIED"].verification_status, "unverified")
        for entry in CANONICAL_FRAMEWORK_CATALOG:
            self.assertIs(entry.certification_claim_allowed, False)

    def test_gdpr_nullable_tristate_never_fabricates_compliance(self) -> None:
        res = evaluate_gdpr_breach_obligations(
            is_personal_data_breach=None,
            gdpr_scope_applies=None,
            risk_to_rights_and_freedoms=None,
            high_risk_to_individuals=None,
            awareness_at=None,
        )
        self.assertEqual(res.art33_supervisory_notification_state, "insufficient_data")
        self.assertEqual(res.art34_data_subject_communication_state, "insufficient_data")
        self.assertIsNone(res.art33_notification_deadline)

    def test_regulatory_verify_api_rejects_hash_only_self_attestation(self) -> None:
        api_text = (BACKEND_ROOT / "apps" / "compliance" / "api.py").read_text(encoding="utf-8")
        self.assertIn('startswith("https://")', api_text)
        self.assertIn("Cannot verify a regulatory source with a checksum alone.", api_text)

    def test_ci_workflows_enforce_strict_ruff_on_migrations(self) -> None:
        gen_wf = (REPO_ROOT / ".github" / "workflows" / "generate-django-migrations.yml").read_text(encoding="utf-8")
        ci_wf = (REPO_ROOT / ".github" / "workflows" / "backend-postgres-ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("ruff check apps/*/migrations/ 2>&1 | tee migration-artifacts/ruff-migrations.log || true", gen_wf)
        self.assertIn("--exclude .venv,venv --select F,B,DJ,UP apps/*/migrations/", gen_wf)
        self.assertIn("8b. Run Ruff static checks on Django migrations", ci_wf)
        self.assertIn("--exclude .venv,venv --select F,B,DJ,UP --output-format=full apps/*/migrations/", ci_wf)


if __name__ == "__main__":
    unittest.main()
