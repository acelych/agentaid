"""Static AST gate enforcing that business tests remain strictly black-box.

Business tests under ``tests/`` must treat ``agentaid`` as a black box:
- no access to private attributes/methods (single or name-mangled underscore);
- no importing private ``agentaid`` submodules or symbols outside a package's
  declared ``__all__``;
- no ``monkeypatch`` / ``unittest.mock.patch`` targeting ``agentaid`` internals;
- no inspecting production source code (e.g., ``inspect.getsource``).

Meta-tests that validate repository rules or the ``docs/work`` tool itself are
excluded via ``EXCLUDED_FILES`` and ``EXCLUDED_DIRS``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
TESTS_ROOT = ROOT / "tests"
PACKAGE_NAME = "agentaid"
PACKAGE_ROOT = ROOT / PACKAGE_NAME

EXCLUDED_DIRS = frozenset({"__pycache__", "work"})
EXCLUDED_FILES = frozenset({
    "conftest.py",
    "class_model_relations.py",
    "test_design_rules.py",
    "test_class_model_parity.py",
    "test_blackbox_rules.py",
})

SOURCE_INSPECT_ATTRS = frozenset({"getsource", "getsourcelines", "getsourcefile", "getfile"})
PATCH_CALL_NAMES = frozenset({"patch", "setattr", "delattr"})


def is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


def is_private_name(name: str) -> bool:
    return name.startswith("_") and not is_dunder(name)


def business_test_files(tests_root: Path = TESTS_ROOT) -> list[Path]:
    if not tests_root.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(tests_root.rglob("*.py")):
        rel = path.relative_to(tests_root)
        if EXCLUDED_DIRS.intersection(rel.parts):
            continue
        if len(rel.parts) == 1 and rel.name in EXCLUDED_FILES:
            continue
        files.append(path)
    return files


def read_package_exports(package_root: Path) -> dict[str, set[str]]:
    """Map dotted package names (e.g., 'agentaid.utils') to their static __all__."""
    exports: dict[str, set[str]] = {}
    if not package_root.is_dir():
        return exports
    base_name = package_root.name
    for init_file in sorted(package_root.rglob("__init__.py")):
        if "__pycache__" in init_file.parts:
            continue
        rel_parent = init_file.parent.relative_to(package_root)
        dotted = base_name if not rel_parent.parts else ".".join((base_name, *rel_parent.parts))
        tree = ast.parse(init_file.read_text(encoding="utf-8"), filename=str(init_file))
        names: set[str] | None = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        names = _extract_str_sequence(node.value)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "__all__"
                and node.value is not None
            ):
                names = _extract_str_sequence(node.value)
        if names is not None:
            exports[dotted] = names
    return exports


def _extract_str_sequence(node: ast.AST) -> set[str]:
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        result: set[str] = set()
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                result.add(elt.value)
        return result
    return set()


def _string_constant(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_agentaid_module(module: str, package_name: str) -> bool:
    return module == package_name or module.startswith(f"{package_name}.")


def collect_blackbox_violations(
    test_files: list[Path],
    root: Path,
    package_exports: dict[str, set[str]],
    package_name: str = PACKAGE_NAME,
) -> set[tuple[str, int, str, str]]:
    violations: set[tuple[str, int, str, str]] = set()
    for path in test_files:
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        agentaid_aliases: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _is_agentaid_module(alias.name, package_name):
                        parts = alias.name.split(".")
                        if any(is_private_name(part) for part in parts):
                            violations.add((rel, node.lineno, "private-import", alias.name))
                        if alias.name not in package_exports and len(parts) > 1:
                            parent = ".".join(parts[:-1])
                            leaf = parts[-1]
                            if parent in package_exports and leaf not in package_exports[parent]:
                                violations.add((rel, node.lineno, "non-public-import", alias.name))
                        agentaid_aliases.add(alias.asname or parts[0])
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if not _is_agentaid_module(mod, package_name):
                    continue
                parts = mod.split(".")
                if any(is_private_name(part) for part in parts):
                    violations.add((rel, node.lineno, "private-import", mod))
                for alias in node.names:
                    if alias.name == "*":
                        violations.add((rel, node.lineno, "wildcard-import", mod))
                        continue
                    if is_private_name(alias.name):
                        violations.add((rel, node.lineno, "private-import", f"{mod}.{alias.name}"))
                    elif mod in package_exports and alias.name not in package_exports[mod]:
                        violations.add((rel, node.lineno, "non-public-import", f"{mod}.{alias.name}"))
                    elif mod not in package_exports and len(parts) > 1:
                        parent = ".".join(parts[:-1])
                        leaf = parts[-1]
                        if parent in package_exports and leaf not in package_exports[parent]:
                            violations.add((rel, node.lineno, "non-public-import", f"{mod}.{alias.name}"))
                    agentaid_aliases.add(alias.asname or alias.name)

            elif isinstance(node, ast.Attribute):
                if is_private_name(node.attr):
                    violations.add((rel, node.lineno, "private-attribute", node.attr))
                if (
                    node.attr in SOURCE_INSPECT_ATTRS
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "inspect"
                ):
                    violations.add((rel, node.lineno, "source-inspection", f"inspect.{node.attr}"))

            elif isinstance(node, ast.Call):
                _check_patch_call(node, rel, agentaid_aliases, package_name, violations)

    return violations


def _check_patch_call(
    node: ast.Call,
    rel: str,
    agentaid_aliases: set[str],
    package_name: str,
    violations: set[tuple[str, int, str, str]],
) -> None:
    func = node.func
    call_name = None
    is_patch_object = False
    if isinstance(func, ast.Name) and func.id in PATCH_CALL_NAMES:
        call_name = func.id
    elif isinstance(func, ast.Attribute):
        if func.attr in PATCH_CALL_NAMES:
            call_name = func.attr
        elif func.attr == "object" and isinstance(func.value, ast.Attribute) and func.value.attr == "patch":
            is_patch_object = True
        elif func.attr == "object" and isinstance(func.value, ast.Name) and func.value.id == "patch":
            is_patch_object = True

    if call_name == "patch" and node.args:
        target = _string_constant(node.args[0])
        if target and _is_agentaid_module(target, package_name):
            violations.add((rel, node.lineno, "internal-patch", target))
    elif is_patch_object and len(node.args) >= 2:
        attr = _string_constant(node.args[1])
        if attr and is_private_name(attr):
            violations.add((rel, node.lineno, "private-patch", attr))
        if isinstance(node.args[0], ast.Name) and node.args[0].id in agentaid_aliases:
            violations.add((rel, node.lineno, "internal-patch", f"{node.args[0].id}.{attr or '?'}"))
    elif call_name in {"setattr", "delattr"} and node.args:
        first_str = _string_constant(node.args[0])
        if first_str and _is_agentaid_module(first_str, package_name):
            violations.add((rel, node.lineno, "internal-patch", first_str))
        elif len(node.args) >= 2:
            attr = _string_constant(node.args[1])
            if attr and is_private_name(attr):
                violations.add((rel, node.lineno, "private-patch", attr))
            if isinstance(node.args[0], ast.Name) and node.args[0].id in agentaid_aliases:
                violations.add((rel, node.lineno, "internal-patch", f"{node.args[0].id}.{attr or '?'}"))


def test_business_tests_are_blackbox() -> None:
    exports = read_package_exports(PACKAGE_ROOT)
    violations = collect_blackbox_violations(business_test_files(), ROOT, exports, PACKAGE_NAME)
    formatted = "\n".join(
        f"{path}:{line} [{rule}] {symbol}" for path, line, rule, symbol in sorted(violations)
    )
    assert not violations, f"Black-box test rule violations:\n{formatted}"


def _scan_fixture(tmp_path: Path, test_source: str, exports: dict[str, set[str]] | None = None) -> set[tuple[str, int, str, str]]:
    test_file = tmp_path / "tests" / "test_sample.py"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(test_source, encoding="utf-8")
    return collect_blackbox_violations([test_file], tmp_path, exports or {"agentaid": {"Log"}, "agentaid.utils": {"Log"}})


def test_blackbox_gate_allows_public_api_usage(tmp_path: Path) -> None:
    violations = _scan_fixture(
        tmp_path,
        "from agentaid.utils import Log\n\n"
        "def test_ok(tmp_path):\n"
        "    Log.configure(tmp_path, level='INFO', max_bytes=1024, backup_count=1)\n"
        "    Log.info('boot.ok', details={'port': 8080})\n",
    )
    assert violations == set()


def test_blackbox_gate_rejects_private_attribute_access(tmp_path: Path) -> None:
    violations = _scan_fixture(
        tmp_path,
        "from agentaid.utils import Log\n\n"
        "def test_bad():\n"
        "    assert Log._path is not None\n",
    )
    assert any(rule == "private-attribute" and symbol == "_path" for _, _, rule, symbol in violations)


def test_blackbox_gate_rejects_internal_import_and_patch(tmp_path: Path) -> None:
    violations = _scan_fixture(
        tmp_path,
        "from unittest.mock import patch\n"
        "from agentaid.utils.log import _Helper\n\n"
        "def test_bad(monkeypatch):\n"
        "    monkeypatch.setattr('agentaid.utils.log.DiagnosticLog._moveFile', lambda *a: None)\n"
        "    with patch('agentaid.utils.log.DiagnosticLog'):\n"
        "        pass\n",
    )
    rules = {rule for _, _, rule, _ in violations}
    assert "private-import" in rules
    assert "internal-patch" in rules


def test_blackbox_gate_rejects_source_inspection(tmp_path: Path) -> None:
    violations = _scan_fixture(
        tmp_path,
        "import inspect\n"
        "from agentaid.utils import Log\n\n"
        "def test_bad():\n"
        "    assert 'mkstemp' in inspect.getsource(Log)\n",
    )
    assert any(rule == "source-inspection" for _, _, rule, _ in violations)
