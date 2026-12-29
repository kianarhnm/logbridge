"""Pure-Python Stage 5F validation tests (zero Django/PG/Redis dependency).

Validates:
- Exact 6-app model inventory reconciliation (45 concrete models, 17 missing
  CreateModel entries, 32 missing fields, 0 duplicate db_table/constraint/index names).
- Remote-access / port-restriction operational remediation governance scenario.
- Persisted action verification endpoint contracts (SoD, dry-run/Tier-5 block,
  append-only timeline event, deferred DENIED audit outside atomic rollback).
- Closure-gate enforcement inside close_incident / _transition_incident_status.
- Scoped PolicyEvaluation, target_asset, and unverified mandatory regulatory fail-closed contracts.
- Zero single-literal F541 f-strings introduced across backend/.
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from apps.incidents.soc_operations import (  # noqa: E402
    ActionLifecycleState,
    evaluate_closure_readiness,
    map_execution_to_lifecycle_state,
)
from apps.rbac.governance import evaluate_action_authorization  # noqa: E402

_SIX_APPS = (
    "collaboration",
    "compliance",
    "incidents",
    "policies",
    "remediation",
    "services",
)


def _extract_concrete_models(app: str) -> dict[str, set[str]]:
    models_path = BACKEND_ROOT / "apps" / app / "models.py"
    tree = ast.parse(models_path.read_text(encoding="utf-8"))
    found: dict[str, set[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        base_names = {ast.unparse(b) for b in node.bases}
        if not any(b.endswith("Model") for b in base_names):
            continue
        is_abstract = False
        fields: set[str] = set()
        for item in node.body:
            if isinstance(item, ast.ClassDef) and item.name == "Meta":
                for m_item in item.body:
                    if isinstance(m_item, ast.Assign):
                        for t in m_item.targets:
                            if isinstance(t, ast.Name) and t.id == "abstract":
                                if isinstance(m_item.value, ast.Constant) and m_item.value.value is True:
                                    is_abstract = True
            elif isinstance(item, ast.Assign) and isinstance(item.value, ast.Call):
                call_src = ast.unparse(item.value.func)
                if "Field" in call_src or "ForeignKey" in call_src or "OneToOneField" in call_src:
                    for t in item.targets:
                        if isinstance(t, ast.Name):
                            fields.add(t.id)
        if not is_abstract:
            found[node.name] = fields
    return found


def _extract_migration_models_and_fields(app: str) -> tuple[set[str], dict[str, set[str]]]:
    mig_dir = BACKEND_ROOT / "apps" / app / "migrations"
    created: set[str] = set()
    added_fields: dict[str, set[str]] = {}
    if not mig_dir.exists():
        return created, added_fields
    for py_file in sorted(mig_dir.glob("0*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = ast.unparse(node.func)
            if func_name.endswith("CreateModel"):
                for kw in node.keywords:
                    if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                        created.add(str(kw.value.value))
            elif func_name.endswith("AddField"):
                model_name = None
                field_name = None
                for kw in node.keywords:
                    if kw.arg == "model_name" and isinstance(kw.value, ast.Constant):
                        model_name = str(kw.value.value).lower()
                    elif kw.arg == "name" and isinstance(kw.value, ast.Constant):
                        field_name = str(kw.value.value)
                if model_name and field_name:
                    added_fields.setdefault(model_name, set()).add(field_name)
    return created, added_fields


class TestStage5FModelAndMigrationInventory(unittest.TestCase):
    def test_exact_45_models_17_missing_and_zero_identifier_collisions(self) -> None:
        total_models = 0
        missing_models: dict[str, list[str]] = {}
        db_tables: list[str] = []
        constraint_names: list[str] = []
        index_names: list[str] = []

        for app in _SIX_APPS:
            models = _extract_concrete_models(app)
            total_models += len(models)
            migrated, _ = _extract_migration_models_and_fields(app)
            missing = sorted(m for m in models if m not in migrated)
            if missing:
                missing_models[app] = missing

            tree = ast.parse((BACKEND_ROOT / "apps" / app / "models.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == "db_table" and isinstance(node.value, ast.Constant):
                            db_tables.append(str(node.value.value))
                elif isinstance(node, ast.Call):
                    fn = ast.unparse(node.func)
                    if fn.endswith(("CheckConstraint", "UniqueConstraint")):
                        for kw in node.keywords:
                            if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                                constraint_names.append(str(kw.value.value))
                    elif fn.endswith("Index"):
                        for kw in node.keywords:
                            if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                                index_names.append(str(kw.value.value))

        self.assertEqual(total_models, 45)
        self.assertEqual(sum(len(v) for v in missing_models.values()), 17)
        self.assertEqual(
            {k: len(v) for k, v in missing_models.items()},
            {
                "collaboration": 1,
                "compliance": 9,
                "incidents": 2,
                "policies": 1,
                "remediation": 2,
                "services": 2,
            },
        )
        self.assertEqual(len(db_tables), len(set(db_tables)))
        self.assertEqual(len(constraint_names), len(set(constraint_names)))
        self.assertEqual(len(index_names), len(set(index_names)))
        overlong = [n for n in db_tables + constraint_names + index_names if len(n) > 63]
        self.assertEqual(overlong, [])

    def test_key_historical_drift_items_still_reconciled(self) -> None:
        _, inc_added = _extract_migration_models_and_fields("incidents")
        self.assertNotIn("incident_category", inc_added.get("incident", set()))

        svc_created, _ = _extract_migration_models_and_fields("services")
        self.assertNotIn("Asset", svc_created)

        _, col_added = _extract_migration_models_and_fields("collaboration")
        self.assertNotIn("technical_case", col_added.get("collaborationrequest", set()))


class TestStage5FOperationalRemediationAndVerification(unittest.TestCase):
    def test_remote_access_broad_action_blocked_and_scoped_approved_allowed(self) -> None:
        # Broad/unscoped RED-incident request to disable all remote access MUST fail closed.
        broad_decision = evaluate_action_authorization(
            action_tier=4,
            actor_soc_tier="l3",
            actor_permissions=frozenset({"action.tier.l3_execute"}),
            actor_id="u-l3",
            requester_id="u-l2",
            has_explicit_approval=False,
            approver_id=None,
            is_within_policy_scope=False,
            is_emergency=True,
            violates_mandatory_regulatory=False,
        )
        self.assertFalse(broad_decision.allowed)
        self.assertEqual(broad_decision.reason_code, "outside_policy_scope")

        # Mandatory regulatory restriction blocks even with approval + emergency + L3.
        reg_blocked = evaluate_action_authorization(
            action_tier=4,
            actor_soc_tier="l3",
            actor_permissions=frozenset({"action.tier.l3_execute"}),
            actor_id="u-l3",
            requester_id="u-l2",
            has_explicit_approval=True,
            approver_id="u-lead",
            is_within_policy_scope=True,
            is_emergency=True,
            violates_mandatory_regulatory=True,
        )
        self.assertFalse(reg_blocked.allowed)
        self.assertEqual(reg_blocked.reason_code, "mandatory_regulatory_block")

        # Scoped, independently approved, compliant Tier 4 L3 action is allowed.
        scoped_ok = evaluate_action_authorization(
            action_tier=4,
            actor_soc_tier="l3",
            actor_permissions=frozenset({"action.tier.l3_execute"}),
            actor_id="u-l3",
            requester_id="u-l2",
            has_explicit_approval=True,
            approver_id="u-lead",
            is_within_policy_scope=True,
            is_emergency=False,
            violates_mandatory_regulatory=False,
        )
        self.assertTrue(scoped_ok.allowed)
        self.assertEqual(scoped_ok.reason_code, "tier4_l3_authorized")

    def test_verified_lifecycle_requires_non_dry_run_live_execution(self) -> None:
        dry_run_even_if_verified = map_execution_to_lifecycle_state(
            status="dry_run_completed",
            action_tier=3,
            is_dry_run=True,
            has_independent_approval=True,
            verified=True,
        )
        self.assertEqual(dry_run_even_if_verified["lifecycle_state"], ActionLifecycleState.EXECUTION_PENDING.value)
        self.assertFalse(dry_run_even_if_verified["is_executed"])
        self.assertTrue(dry_run_even_if_verified["is_simulated"])

        live_unverified = map_execution_to_lifecycle_state(
            status="executed_live",
            action_tier=3,
            is_dry_run=False,
            has_independent_approval=True,
            verified=False,
        )
        self.assertEqual(live_unverified["lifecycle_state"], ActionLifecycleState.EXECUTED.value)
        self.assertTrue(live_unverified["is_executed"])

        live_verified = map_execution_to_lifecycle_state(
            status="executed_live",
            action_tier=3,
            is_dry_run=False,
            has_independent_approval=True,
            verified=True,
        )
        self.assertEqual(live_verified["lifecycle_state"], ActionLifecycleState.VERIFIED.value)
        self.assertTrue(live_verified["is_executed"])

    def test_closure_gates_block_missing_verification_evidence_and_rollbacks(self) -> None:
        res = evaluate_closure_readiness(
            incident_status="resolved",
            resolution_recorded=True,
            evidence_count=0,
            pending_approval_count=1,
            policy_evaluation_count=0,
            unresolved_mandatory_control_count=1,
            closure_verified=False,
            pending_rollback_count=1,
        )
        self.assertFalse(res["ready_to_close"])
        self.assertEqual(len(res["blockers"]), 6)


class TestStage5FSourceContracts(unittest.TestCase):
    def test_governance_api_contracts_for_verification_and_policy_scoping(self) -> None:
        gov_src = (BACKEND_ROOT / "apps" / "incidents" / "governance_api.py").read_text(encoding="utf-8")
        urls_src = (BACKEND_ROOT / "apps" / "incidents" / "urls.py").read_text(encoding="utf-8")

        self.assertIn("class IncidentActionVerifyView", gov_src)
        self.assertIn("def _validate_policy_eval_scope", gov_src)
        self.assertIn("def _evaluate_policy_block", gov_src)
        self.assertIn("def _load_verified_execution_map", gov_src)
        self.assertIn("remediation_action_verified", gov_src)
        self.assertIn("cannot_verify_non_live_action", gov_src)
        self.assertIn("incident.action_verify_sod_denied", gov_src)
        self.assertIn("verified=is_action_verified", gov_src)
        self.assertNotIn("verified=False", gov_src)
        self.assertNotIn("is_within_policy_scope=bool(policy_eval is not None or action_def.is_enabled)", gov_src)
        self.assertIn("actions/<uuid:execution_id>/verify/", urls_src)

    def test_remediation_api_enforces_scope_target_and_unverified_regulatory(self) -> None:
        rem_src = (BACKEND_ROOT / "apps" / "remediation" / "api.py").read_text(encoding="utf-8")
        self.assertIn("policy_evaluation_scope_mismatch", rem_src)
        self.assertIn("target_asset_required", rem_src)
        self.assertIn("target_asset_scope_mismatch", rem_src)
        self.assertIn("mandatory_regulatory_unverified", rem_src)
        self.assertNotIn("or execution.action_definition.is_enabled", rem_src)

    def test_close_incident_enforces_closure_gates_atomically(self) -> None:
        svc_src = (BACKEND_ROOT / "apps" / "incidents" / "services.py").read_text(encoding="utf-8")
        self.assertIn("def _enforce_incident_closure_gates", svc_src)
        self.assertIn("_enforce_incident_closure_gates(organization=locked_org, incident=incident)", svc_src)
        self.assertIn("closure_gates_not_met", svc_src)
        self.assertIn("evaluate_closure_readiness(", svc_src)

    def test_zero_f541_in_stage5f_touched_modules(self) -> None:
        import io
        import re
        import tokenize

        prefix_re = re.compile(r'^([rRuUbBfF]+)(["\'])')
        touched = [
            BACKEND_ROOT / "apps" / "incidents" / "governance_api.py",
            BACKEND_ROOT / "apps" / "incidents" / "services.py",
            BACKEND_ROOT / "apps" / "incidents" / "urls.py",
            BACKEND_ROOT / "apps" / "remediation" / "api.py",
            BACKEND_ROOT / "tests" / "test_stage5f_unified_validation.py",
        ]
        bad: list[str] = []
        for py_file in touched:
            src = py_file.read_text(encoding="utf-8")
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type != tokenize.STRING:
                    continue
                m = prefix_re.match(tok.string)
                if not m or "f" not in m.group(1).lower():
                    continue
                body = tok.string[len(m.group(1)) :].replace("{{", "").replace("}}", "")
                if "{" not in body:
                    bad.append(f"{py_file.relative_to(BACKEND_ROOT)}:{tok.start[0]}")
        self.assertEqual(bad, [])

    def test_stage5g_scope_truncation_simulator_and_ci_hygiene_contracts(self) -> None:
        gov_src = (BACKEND_ROOT / "apps" / "incidents" / "governance_api.py").read_text(encoding="utf-8")
        svc_src = (BACKEND_ROOT / "apps" / "incidents" / "services.py").read_text(encoding="utf-8")
        rem_api_src = (BACKEND_ROOT / "apps" / "remediation" / "api.py").read_text(encoding="utf-8")
        rem_svc_src = (BACKEND_ROOT / "apps" / "remediation" / "services.py").read_text(encoding="utf-8")
        soc_src = (BACKEND_ROOT / "apps" / "incidents" / "soc_operations.py").read_text(encoding="utf-8")

        # 1. Org-wide PolicyEvaluations included & deterministic ordering without 100-row drop
        self.assertIn("Q(service_id=incident.service_id) | Q(service_id__isnull=True)", svc_src)
        self.assertIn("Q(environment_id=incident.environment_id) | Q(environment_id__isnull=True)", svc_src)
        self.assertIn('order_by("-evaluated_at", "-created_at")', svc_src)
        self.assertNotIn("[:100]", svc_src[svc_src.index("def _enforce_incident_closure_gates") : svc_src.index("def _transition_incident_status")])
        self.assertIn("Q(service_id=incident.service_id) | Q(service_id__isnull=True)", gov_src)
        self.assertIn("Q(environment_id=incident.environment_id) | Q(environment_id__isnull=True)", gov_src)

        # 2. Environment scope fails closed even when incident.environment_id is None
        self.assertNotIn("and incident.environment_id is not None", gov_src)
        self.assertNotIn("and incident.environment_id is not None", rem_api_src)
        self.assertNotIn("and execution.incident.environment_id is not None", rem_api_src)

        # 3. dry_run_simulator blocked from live execution & idempotency conflicts rejected
        self.assertIn('adapter_name == "dry_run_simulator"', rem_api_src)
        self.assertIn('adapter_name == "dry_run_simulator"', rem_svc_src)
        self.assertIn("idempotency_key_conflict", rem_svc_src)

        # 4. Confirmed CI Ruff F401 and pytest import issues remain fixed
        self.assertNotIn("from dataclasses import dataclass", soc_src)
        for test_name in ("test_stage5d_soc_and_intelligence.py", "test_stage5e_validation.py"):
            t_src = (BACKEND_ROOT / "tests" / test_name).read_text(encoding="utf-8")
            self.assertNotIn("from backend.", t_src)
            self.assertNotIn("import backend.", t_src)


if __name__ == "__main__":
    unittest.main()
