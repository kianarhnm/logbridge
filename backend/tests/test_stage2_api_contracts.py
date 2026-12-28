"""Stage 2 static & contract verification suite (pure Python stdlib — runnable without Django/PG16).

Verifies:
1. All internal `from apps... import ...` symbols across Stage 2 API and URL files exist in target modules.
2. Zero `Service.Criticality.TIER_2` (non-`_CORE`) references across backend/apps/.
3. Zero positional `resolve_organization_for_user(...)` calls across backend/apps/.
4. Zero `AuthorizationAuditLog.Decision` references and exact keyword signature compliance
   for `record_authorization_audit` and `_record_denied_if_active_member`.
5. Zero deprecated Django 5.x `CheckConstraint(check=...)` kwargs.
6. All permission codes referenced in Stage 2 APIs exist in `PERMISSION_CATALOG`.
7. All Stage 2 models define `clean()` and invoke `self.clean()` from `save()`.
8. No duplicate `db_table`, constraint, or index names across backend/apps/*/models.py.
9. All `urls.py` files for Stage 2 domains import valid view classes and mount expected routes.
"""

from __future__ import annotations

import ast
import pathlib
import re
import unittest

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
APPS_DIR = BACKEND_DIR / "apps"

STAGE2_API_AND_URL_FILES = (
    APPS_DIR / "services" / "asset_api.py",
    APPS_DIR / "services" / "urls.py",
    APPS_DIR / "collaboration" / "technical_case_api.py",
    APPS_DIR / "collaboration" / "org_urls.py",
    APPS_DIR / "policies" / "exception_api.py",
    APPS_DIR / "policies" / "urls.py",
    APPS_DIR / "compliance" / "api.py",
    APPS_DIR / "compliance" / "urls.py",
    APPS_DIR / "remediation" / "api.py",
    APPS_DIR / "remediation" / "urls.py",
    APPS_DIR / "organizations" / "urls.py",
)


def _parse(path: pathlib.Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _top_level_defs(module_path: pathlib.Path) -> set[str]:
    tree = _parse(module_path)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
    return names


def _resolve_module_file(module_name: str) -> pathlib.Path | None:
    rel = module_name.split(".")
    candidate_py = BACKEND_DIR.joinpath(*rel).with_suffix(".py")
    if candidate_py.is_file():
        return candidate_py
    candidate_pkg = BACKEND_DIR.joinpath(*rel, "__init__.py")
    if candidate_pkg.is_file():
        return candidate_pkg
    return None


class Stage2ContractTests(unittest.TestCase):
    def test_stage2_internal_imports_resolve_to_real_symbols(self) -> None:
        missing: list[str] = []
        for path in STAGE2_API_AND_URL_FILES:
            tree = _parse(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("apps."):
                    target_file = _resolve_module_file(node.module)
                    if target_file is None:
                        missing.append(f"{path.name}: module '{node.module}' not found")
                        continue
                    defined = _top_level_defs(target_file)
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        if alias.name not in defined:
                            missing.append(
                                f"{path.relative_to(BACKEND_DIR)}:{node.lineno}: "
                                f"'{alias.name}' not found in '{node.module}'"
                            )
        self.assertEqual(missing, [], f"Unresolved internal imports:\n" + "\n".join(missing))

    def test_no_legacy_service_criticality_tier2(self) -> None:
        pattern = re.compile(r"Criticality\.TIER_2\b(?!_CORE)")
        hits: list[str] = []
        for py in APPS_DIR.rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            for m in pattern.finditer(text):
                line = text[: m.start()].count("\n") + 1
                hits.append(f"{py.relative_to(BACKEND_DIR)}:{line}")
        self.assertEqual(hits, [], f"Found invalid Criticality.TIER_2 refs: {hits}")

    def test_resolve_organization_for_user_uses_keyword_args(self) -> None:
        bad_calls: list[str] = []
        for py in APPS_DIR.rglob("*.py"):
            if py.name == "tenancy.py":
                continue
            tree = _parse(py)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "resolve_organization_for_user"
                    and node.args
                ):
                    bad_calls.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}")
        self.assertEqual(bad_calls, [], f"Positional resolve_organization_for_user calls: {bad_calls}")

    def test_audit_helpers_signatures_and_no_decision_enum(self) -> None:
        allowed_record = {
            "organization",
            "actor",
            "action",
            "target_type",
            "target_id",
            "outcome",
            "correlation_id",
            "metadata",
        }
        allowed_denied = {
            "organization",
            "actor",
            "action",
            "target_type",
            "target_id",
            "exc",
            "correlation_id",
            "extra_metadata",
        }
        issues: list[str] = []
        for py in APPS_DIR.rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            if "AuthorizationAuditLog.Decision" in text:
                issues.append(f"{py.relative_to(BACKEND_DIR)}: uses nonexistent AuthorizationAuditLog.Decision")
            tree = _parse(py)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                if node.func.id == "record_authorization_audit":
                    if node.args:
                        issues.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}: positional arg to record_authorization_audit")
                    kw = {k.arg for k in node.keywords if k.arg is not None}
                    extra = kw - allowed_record
                    if extra:
                        issues.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}: bad kwargs {extra}")
                elif node.func.id == "_record_denied_if_active_member":
                    if node.args:
                        issues.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}: positional arg to _record_denied_if_active_member")
                    kw = {k.arg for k in node.keywords if k.arg is not None}
                    extra = kw - allowed_denied
                    if extra:
                        issues.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}: bad kwargs {extra}")
        self.assertEqual(issues, [], "\n".join(issues))

    def test_no_deprecated_check_constraint_check_kwarg(self) -> None:
        hits: list[str] = []
        for py in APPS_DIR.rglob("*.py"):
            tree = _parse(py)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "CheckConstraint":
                    for kw in node.keywords:
                        if kw.arg == "check":
                            hits.append(f"{py.relative_to(BACKEND_DIR)}:{node.lineno}")
        self.assertEqual(hits, [], f"Deprecated CheckConstraint(check=...) found: {hits}")

    def test_stage2_permission_codes_exist_in_catalog(self) -> None:
        catalog_text = (APPS_DIR / "rbac" / "catalog.py").read_text(encoding="utf-8")
        catalog_codes = set(re.findall(r'PermissionSpec\(\s*"([^"]+)"', catalog_text))
        used_codes: list[tuple[str, int, str]] = []
        for path in STAGE2_API_AND_URL_FILES:
            if not path.name.endswith("api.py"):
                continue
            tree = _parse(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in {"require_permission", "_require_asset_perm"} and len(node.args) >= 2:
                        arg = node.args[1]
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            used_codes.append((str(path.relative_to(BACKEND_DIR)), node.lineno, arg.value))
        self.assertGreater(len(used_codes), 15)
        missing = [f"{f}:{ln} -> '{c}'" for f, ln, c in used_codes if c not in catalog_codes]
        self.assertEqual(missing, [], f"Unknown permission codes in Stage 2 APIs: {missing}")

    def test_stage2_models_invoke_clean_in_save(self) -> None:
        expected = {
            APPS_DIR / "services" / "models.py": {"Asset", "AssetRelationship"},
            APPS_DIR / "collaboration" / "models.py": {"TechnicalCase"},
            APPS_DIR / "policies" / "models.py": {"OperationalPolicy", "PolicyException"},
            APPS_DIR / "incidents" / "models.py": {"Incident"},
            APPS_DIR / "compliance" / "models.py": {
                "RegulatorySource",
                "Control",
                "OrganizationControlApplicability",
                "RiskAssessment",
                "RiskTreatmentPlan",
                "ControlEvidenceLink",
                "ControlReviewRecord",
                "PersonalDataBreachRecord",
            },
            APPS_DIR / "remediation" / "models.py": {
                "RemediationActionDefinition",
                "RemediationExecution",
            },
        }
        missing: list[str] = []
        for path, classes in expected.items():
            tree = _parse(path)
            class_map = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
            for cls_name in sorted(classes):
                cls = class_map.get(cls_name)
                if cls is None:
                    missing.append(f"{path.name}: missing class {cls_name}")
                    continue
                methods = {m.name: m for m in cls.body if isinstance(m, ast.FunctionDef)}
                if "clean" not in methods:
                    missing.append(f"{path.name}.{cls_name}: missing clean()")
                if "save" not in methods:
                    missing.append(f"{path.name}.{cls_name}: missing save()")
                else:
                    save_src = ast.unparse(methods["save"])
                    if "self.clean()" not in save_src:
                        missing.append(f"{path.name}.{cls_name}: save() does not call self.clean()")
        self.assertEqual(missing, [], "\n".join(missing))

    def test_no_duplicate_db_tables_or_constraint_names(self) -> None:
        db_tables: dict[str, list[str]] = {}
        constraint_names: dict[str, list[str]] = {}
        for py in APPS_DIR.rglob("models.py"):
            text = py.read_text(encoding="utf-8")
            rel = str(py.relative_to(BACKEND_DIR))
            for tbl in re.findall(r'db_table\s*=\s*"([^"]+)"', text):
                db_tables.setdefault(tbl, []).append(rel)
            for cname in re.findall(r'name\s*=\s*"((?:chk_|uq_|uniq_|idx_)[^"]+)"', text):
                constraint_names.setdefault(cname, []).append(rel)
        dup_tables = {k: v for k, v in db_tables.items() if len(v) > 1}
        dup_constraints = {k: v for k, v in constraint_names.items() if len(v) > 1}
        self.assertEqual(dup_tables, {}, f"Duplicate db_table names: {dup_tables}")
        self.assertEqual(dup_constraints, {}, f"Duplicate constraint/index names: {dup_constraints}")

    def test_url_mounts_and_route_ordering(self) -> None:
        org_urls = (APPS_DIR / "organizations" / "urls.py").read_text(encoding="utf-8")
        self.assertIn('include("apps.compliance.urls")', org_urls)
        self.assertIn('include("apps.remediation.urls")', org_urls)

        pol_urls = (APPS_DIR / "policies" / "urls.py").read_text(encoding="utf-8")
        self.assertLess(
            pol_urls.index("policies/exceptions/"),
            pol_urls.index("policies/<uuid:policy_id>/"),
            "Literal policies/exceptions/ route must precede policies/<uuid:policy_id>/",
        )

        svc_urls = (APPS_DIR / "services" / "urls.py").read_text(encoding="utf-8")
        for expected in ("assets/", "assets/<uuid:asset_id>/", "incidents/<uuid:incident_id>/assets/"):
            self.assertIn(expected, svc_urls)

        collab_urls = (APPS_DIR / "collaboration" / "org_urls.py").read_text(encoding="utf-8")
        for expected in (
            "technical-cases/",
            "technical-cases/<uuid:case_id>/approve-sanitization/",
            "technical-cases/<uuid:case_id>/create-collaboration/",
            "technical-cases/<uuid:case_id>/resolve/",
        ):
            self.assertIn(expected, collab_urls)


if __name__ == "__main__":
    unittest.main()
