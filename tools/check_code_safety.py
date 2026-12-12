#!/usr/bin/env python3
"""Stdlib AST safety and repository/staged hygiene guard for FinDet.

Distills high-signal defensive guards (exception suppression, boolean fail-open,
direct float arithmetic in financial checks, vacuous test assertions, syntax/config
validation, merge conflict markers, case collisions, oversized files, and sensitive
financial evidence leakage) using Python 3.9+ stdlib (+ optional PyYAML).
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

_BROAD_EXCEPTION_NAMES = frozenset({"Exception", "BaseException"})
_ALLOWED_SILENT_PASS_EXCEPTIONS = frozenset(
    {"OSError", "FileExistsError", "zipfile.BadZipFile", "BadZipFile", "InvalidOperation"}
)
_MAX_TRACKED_FILE_BYTES = 500 * 1024  # 512,000 bytes (matches repo size limit)

_SENSITIVE_EXTENSIONS = frozenset(
    {
        ".csv",
        ".tsv",
        ".xlsx",
        ".xls",
        ".xlsm",
        ".ods",
        ".pdf",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".jsonl",
        ".log",
    }
)
_SENSITIVE_TOP_DIRS = frozenset(
    {
        "cases",
        "findet-cases",
        "findet-profiles",
        "profiles",
        "evidence",
        "working",
        "outputs",
        "reports",
        "scratch",
    }
)
_CONFLICT_PREFIXES = ("<" * 7 + " ", "=" * 7, ">" * 7 + " ")
_TEXT_EXTENSIONS = frozenset(
    {
        ".py",
        ".md",
        ".txt",
        ".json",
        ".toml",
        ".yml",
        ".yaml",
        ".ini",
        ".cfg",
        ".sh",
        ".ps1",
        ".bat",
    }
)
_SKIP_DIR_PARTS = frozenset({".git", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache", ".pytest_cache"})


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _caught_exception_names(exc_type: ast.expr | None) -> list[str]:
    if exc_type is None:
        return []
    if isinstance(exc_type, ast.Tuple):
        out: list[str] = []
        for elt in exc_type.elts:
            out.extend(_caught_exception_names(elt))
        return out
    name = _dotted_name(exc_type)
    return [name] if name else []


def _handler_has_raise(handler: ast.ExceptHandler) -> bool:
    for stmt in handler.body:
        for child in ast.walk(stmt):
            if isinstance(child, ast.Raise):
                return True
    return False


def _handler_is_bool_true_return(handler: ast.ExceptHandler) -> bool:
    if len(handler.body) != 1:
        return False
    stmt = handler.body[0]
    return (
        isinstance(stmt, ast.Return)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is True
    )


def _contains_true(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return node.value is True
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.Or):
            return any(_contains_true(v) for v in node.values)
        if isinstance(node.op, ast.And):
            return all(_contains_true(v) for v in node.values)
    return False


def _is_len_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"


def _is_vacuous_len_compare(node: ast.AST) -> bool:
    if not isinstance(node, ast.Compare) or len(node.ops) != 1 or len(node.comparators) != 1:
        return False
    left = node.left
    op = node.ops[0]
    comp = node.comparators[0]
    if not _is_len_call(left):
        return False
    if isinstance(op, ast.GtE) and isinstance(comp, ast.Constant) and type(comp.value) is int and comp.value == 0:
        return True
    return bool(
        isinstance(op, ast.Gt)
        and isinstance(comp, ast.UnaryOp)
        and isinstance(comp.op, ast.USub)
        and isinstance(comp.operand, ast.Constant)
        and type(comp.operand.value) is int
        and comp.operand.value >= 1
    )


def _rel_str(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def audit_script_ast(root: Path, path: Path) -> list[dict[str, Any]]:
    """Audit a runtime Python module under scripts/ for exception/boolean/float anti-patterns."""
    findings: list[dict[str, Any]] = []
    rel = _rel_str(root, path)
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    is_checks_module = rel == "scripts/checks" or rel.startswith("scripts/checks/")

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            caught = _caught_exception_names(node.type)
            if node.type is None:
                findings.append(
                    {
                        "kind": "bare_except",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Bare `except:` handler is forbidden; catch explicit exception types.",
                    }
                )
            elif any(c in _BROAD_EXCEPTION_NAMES for c in caught) and not _handler_has_raise(node):
                findings.append(
                    {
                        "kind": "broad_exception_without_raise",
                        "file": rel,
                        "line": node.lineno,
                        "detail": f"Broad exception handler ({', '.join(caught)}) does not re-raise.",
                    }
                )
            if (
                node.type is not None
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass)
                and not (caught and all(c in _ALLOWED_SILENT_PASS_EXCEPTIONS for c in caught))
            ):
                findings.append(
                    {
                        "kind": "silent_except_pass",
                        "file": rel,
                        "line": node.lineno,
                        "detail": f"Silent `except {', '.join(caught) or '...'}: pass` outside allowlist.",
                    }
                )
            if _handler_is_bool_true_return(node):
                findings.append(
                    {
                        "kind": "boolean_fail_open",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Exception handler immediately returns `True` (fail-open pattern).",
                    }
                )

        if (
            is_checks_module
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "float"
        ):
            findings.append(
                {
                    "kind": "float_in_financial_check",
                    "file": rel,
                    "line": node.lineno,
                    "detail": "Direct `float(...)` call is forbidden inside scripts/checks/; use `Decimal`.",
                }
            )
    return findings


def audit_test_ast(root: Path, path: Path) -> list[dict[str, Any]]:
    """Audit a test file under tests/ for vacuous assertions."""
    findings: list[dict[str, Any]] = []
    rel = _rel_str(root, path)
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))

    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            if _contains_true(node.test):
                findings.append(
                    {
                        "kind": "vacuous_assert_true",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Vacuous `assert True` / `or True` statement in test.",
                    }
                )
            elif _is_vacuous_len_compare(node.test):
                findings.append(
                    {
                        "kind": "vacuous_len_assertion",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Vacuous `assert len(...) >= 0` or `> -1` assertion in test.",
                    }
                )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            attr = node.func.attr
            arg0 = node.args[0]
            if attr == "assertTrue" and _contains_true(arg0):
                findings.append(
                    {
                        "kind": "vacuous_unittest_assert_true",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Vacuous `assertTrue(True)` call in test.",
                    }
                )
            elif attr == "assertFalse" and isinstance(arg0, ast.Constant) and arg0.value is False:
                findings.append(
                    {
                        "kind": "vacuous_unittest_assert_false",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Vacuous `assertFalse(False)` call in test.",
                    }
                )
            elif (
                attr == "assertGreaterEqual"
                and len(node.args) >= 2
                and _is_len_call(arg0)
                and isinstance(node.args[1], ast.Constant)
                and type(node.args[1].value) is int
                and node.args[1].value == 0
            ):
                findings.append(
                    {
                        "kind": "vacuous_unittest_len_assertion",
                        "file": rel,
                        "line": node.lineno,
                        "detail": "Vacuous `assertGreaterEqual(len(...), 0)` call in test.",
                    }
                )
    return findings


def _git_lines(root: Path, args: list[str]) -> list[str] | None:
    if not (root / ".git").exists():
        return None
    proc = subprocess.run(
        ["git", *args],
        cwd=str(root),
        # Windows can omit empty native values after Python restores the environment.
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return None
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _collect_hygiene_paths(root: Path, *, all_files: bool, staged: bool) -> tuple[list[str], list[str]]:
    """Return (paths_to_validate, all_known_paths_for_case_collision)."""
    tracked = _git_lines(root, ["ls-files"])
    staged_list = _git_lines(root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR"]) if staged else None
    if tracked is not None:
        known = list(dict.fromkeys(tracked + (staged_list or [])))
        if staged and not all_files:
            return sorted(set(staged_list or [])), sorted(set(known))
        if all_files:
            return sorted(set(known)), sorted(set(known))
        return sorted(set(tracked)), sorted(set(tracked))

    fallback: list[str] = []
    for p in root.rglob("*"):
        if any(part in _SKIP_DIR_PARTS for part in p.parts):
            continue
        if p.is_file():
            fallback.append(p.relative_to(root).as_posix())
    fallback.sort()
    return fallback, fallback


def _is_sensitive_path(rel_posix: str) -> str | None:
    p = Path(rel_posix)
    parts = [part.lower() for part in p.parts]
    if parts and parts[0] in _SENSITIVE_TOP_DIRS:
        return f"Path inside sensitive local directory '{parts[0]}/' must never be committed."
    name_lower = p.name.lower()
    if (name_lower == ".env" or name_lower.startswith(".env.")) and name_lower != ".env.example":
        return f"Environment secret file '{rel_posix}' must never be committed."
    ext = p.suffix.lower()
    if ext in _SENSITIVE_EXTENSIONS:
        return f"Sensitive financial/log/database artifact '{rel_posix}' ({ext}) must never be committed."
    return None


def _load_tomllib() -> Any | None:
    for mod_name in ("tomllib", "tomli"):
        try:
            return importlib.import_module(mod_name)
        except ImportError:
            continue
    return None


def _load_yaml_module() -> Any | None:
    try:
        return importlib.import_module("yaml")
    except ImportError:
        return None


def audit_hygiene(root: Path, *, all_files: bool, staged: bool) -> tuple[list[dict[str, Any]], int]:
    """Run syntax, structured config, conflict-marker, case, size, and privacy hygiene checks."""
    findings: list[dict[str, Any]] = []
    target_rels, known_rels = _collect_hygiene_paths(root, all_files=all_files, staged=staged)
    tomllib_mod = _load_tomllib()
    yaml_mod = _load_yaml_module()

    seen_lower: dict[str, str] = {}
    for rel in known_rels:
        lo = rel.lower()
        prev = seen_lower.get(lo)
        if prev is not None and prev != rel:
            findings.append(
                {
                    "kind": "case_conflict",
                    "file": rel,
                    "line": 1,
                    "detail": f"Case-insensitive path collision between '{prev}' and '{rel}'.",
                }
            )
        seen_lower[lo] = rel

    scanned = 0
    for rel in target_rels:
        rel_posix = rel.replace("\\", "/")
        fpath = root / rel_posix
        if not fpath.is_file():
            continue
        scanned += 1

        sens_reason = _is_sensitive_path(rel_posix)
        if sens_reason:
            findings.append({"kind": "forbidden_sensitive_path", "file": rel_posix, "line": 1, "detail": sens_reason})

        size_bytes = fpath.stat().st_size
        if size_bytes > _MAX_TRACKED_FILE_BYTES:
            findings.append(
                {
                    "kind": "oversized_file",
                    "file": rel_posix,
                    "line": 1,
                    "detail": f"File size {size_bytes} bytes exceeds limit {_MAX_TRACKED_FILE_BYTES} bytes.",
                }
            )

        suffix = fpath.suffix.lower()
        try:
            raw_text = fpath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        if suffix in _TEXT_EXTENSIONS or fpath.name in {".gitignore", ".pre-commit-config.yaml", "CODEOWNERS"}:
            for idx, ln in enumerate(raw_text.splitlines(), start=1):
                if any(ln.startswith(prefix) for prefix in _CONFLICT_PREFIXES):
                    findings.append(
                        {
                            "kind": "merge_conflict_marker",
                            "file": rel_posix,
                            "line": idx,
                            "detail": "Unresolved Git merge conflict marker detected.",
                        }
                    )

        if suffix == ".py":
            try:
                ast.parse(raw_text, filename=rel_posix)
            except SyntaxError as exc:
                findings.append(
                    {
                        "kind": "python_syntax_error",
                        "file": rel_posix,
                        "line": exc.lineno or 1,
                        "detail": f"SyntaxError: {exc.msg}",
                    }
                )
        elif suffix == ".json":
            try:
                json.loads(raw_text)
            except json.JSONDecodeError as exc:
                findings.append(
                    {
                        "kind": "invalid_json",
                        "file": rel_posix,
                        "line": exc.lineno,
                        "detail": f"JSONDecodeError: {exc.msg}",
                    }
                )
        elif suffix == ".toml" and tomllib_mod is not None:
            try:
                tomllib_mod.loads(raw_text)
            except Exception as exc:
                findings.append(
                    {
                        "kind": "invalid_toml",
                        "file": rel_posix,
                        "line": 1,
                        "detail": f"Invalid TOML: {exc}",
                    }
                )
        elif suffix in {".yml", ".yaml"} and yaml_mod is not None:
            try:
                yaml_mod.safe_load(raw_text)
            except Exception as exc:
                findings.append(
                    {
                        "kind": "invalid_yaml",
                        "file": rel_posix,
                        "line": 1,
                        "detail": f"Invalid YAML: {exc}",
                    }
                )

    return findings, scanned


def run_checks(
    root: Path,
    *,
    run_ast: bool = True,
    run_hygiene: bool = True,
    all_files: bool = False,
    staged: bool = False,
) -> dict[str, Any]:
    """Run selected AST safety and repo/staged hygiene checks."""
    resolved_root = root.resolve()
    findings: list[dict[str, Any]] = []
    scripts_scanned = 0
    tests_scanned = 0
    hygiene_scanned = 0

    if run_ast:
        scripts_dir = resolved_root / "scripts"
        if scripts_dir.is_dir():
            for py_path in sorted(scripts_dir.rglob("*.py")):
                if any(part in _SKIP_DIR_PARTS for part in py_path.parts):
                    continue
                scripts_scanned += 1
                findings.extend(audit_script_ast(resolved_root, py_path))

        tests_dir = resolved_root / "tests"
        if tests_dir.is_dir():
            for py_path in sorted(tests_dir.rglob("*.py")):
                if any(part in _SKIP_DIR_PARTS for part in py_path.parts):
                    continue
                tests_scanned += 1
                findings.extend(audit_test_ast(resolved_root, py_path))

    if run_hygiene:
        h_findings, hygiene_scanned = audit_hygiene(
            resolved_root,
            all_files=all_files,
            staged=staged,
        )
        findings.extend(h_findings)

    passed = len(findings) == 0
    return {
        "status": "passed" if passed else "failed",
        "passed": passed,
        "repo_root": str(resolved_root),
        "scripts_scanned": scripts_scanned,
        "tests_scanned": tests_scanned,
        "hygiene_files_scanned": hygiene_scanned,
        "finding_count": len(findings),
        "findings": findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet AST safety and repo hygiene audit.")
    parser.add_argument("--ast", action="store_true", help="Run AST safety checks on scripts/ and tests/.")
    parser.add_argument("--hygiene", action="store_true", help="Run repo/staged file hygiene checks.")
    parser.add_argument("--staged", action="store_true", help="Inspect git staged changes for hygiene checks.")
    parser.add_argument("--all", action="store_true", help="Inspect all tracked/staged repo files (default when no scope flag).")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run_ast = args.ast or args.all or (not args.ast and not args.hygiene and not args.staged)
    run_hygiene = args.hygiene or args.all or args.staged or (not args.ast and not args.hygiene and not args.staged)
    all_files = args.all or (not args.staged)
    res = run_checks(
        Path(args.root),
        run_ast=run_ast,
        run_hygiene=run_hygiene,
        all_files=all_files,
        staged=args.staged,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
