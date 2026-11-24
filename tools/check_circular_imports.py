#!/usr/bin/env python3
"""Stdlib AST circular-import detector for FinDet Python modules."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
_SKIP_PARTS = frozenset({".git", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache", ".pytest_cache"})


def _is_type_checking_test(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _discover_modules(root: Path, roots: tuple[str, ...]) -> dict[str, Path]:
    """Map importable dotted module names across search roots to file paths."""
    modules: dict[str, Path] = {}
    resolved_root = root.resolve()
    for base_name in roots:
        base_dir = resolved_root / base_name
        if not base_dir.is_dir():
            continue
        for py_path in sorted(base_dir.rglob("*.py")):
            if any(part in _SKIP_PARTS for part in py_path.parts):
                continue
            rel_inside = py_path.relative_to(base_dir)
            parts = list(rel_inside.parts)
            mod_parts = parts[:-1] if parts[-1] == "__init__.py" else [*parts[:-1], py_path.stem]
            if mod_parts:
                mod_name = ".".join(mod_parts)
                modules.setdefault(mod_name, py_path)
            prefixed = ".".join([base_name, *mod_parts]) if mod_parts else base_name
            modules.setdefault(prefixed, py_path)
    return modules


def _extract_top_level_imports(path: Path) -> set[str]:
    """Extract module-level imports excluding TYPE_CHECKING and function/class lazy imports."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    imports: set[str] = set()

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self._in_tc = False

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            return

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            return

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            return

        def visit_If(self, node: ast.If) -> None:
            if _is_type_checking_test(node.test):
                prev = self._in_tc
                self._in_tc = True
                for child in node.orelse:
                    self.visit(child)
                self._in_tc = prev
                return
            self.generic_visit(node)

        def visit_Import(self, node: ast.Import) -> None:
            if self._in_tc:
                return
            for alias in node.names:
                imports.add(alias.name)

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            if self._in_tc:
                return
            if node.module:
                imports.add(node.module)
                for alias in node.names:
                    if alias.name != "*":
                        imports.add(f"{node.module}.{alias.name}")

    _Visitor().visit(tree)
    return imports


def find_import_cycles(
    root: Path,
    *,
    roots: tuple[str, ...] = ("scripts", "eval", "tools"),
) -> dict[str, Any]:
    """Analyze internal module import edges and return canonical cycle diagnostics."""
    resolved_root = root.resolve()
    mod_map = _discover_modules(resolved_root, roots)
    # Deduplicate by resolved path so prefixed/unprefixed aliases collapse onto one canonical key per file
    canonical_by_path: dict[Path, str] = {}
    for mod_name in sorted(mod_map, key=lambda m: (len(m), m)):
        p = mod_map[mod_name].resolve()
        if p not in canonical_by_path:
            canonical_by_path[p] = mod_name

    adj: dict[str, set[str]] = {c: set() for c in canonical_by_path.values()}
    for mod_path, src_canon in canonical_by_path.items():
        for raw_imp in _extract_top_level_imports(mod_path):
            target_path = mod_map.get(raw_imp)
            if target_path is not None:
                dst_canon = canonical_by_path[target_path.resolve()]
                if dst_canon != src_canon:
                    adj[src_canon].add(dst_canon)

    cycles_seen: set[tuple[str, ...]] = set()
    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=done
    stack: list[str] = []

    def _dfs(u: str) -> None:
        state[u] = 1
        stack.append(u)
        for v in sorted(adj.get(u, ())):
            st = state.get(v, 0)
            if st == 1:
                idx = stack.index(v)
                cyc = stack[idx:]
                min_pos = min(range(len(cyc)), key=lambda i: cyc[i])
                rotated = (*cyc[min_pos:], *cyc[:min_pos])
                cycles_seen.add(rotated)
            elif st == 0:
                _dfs(v)
        stack.pop()
        state[u] = 2

    for node in sorted(adj):
        if state.get(node, 0) == 0:
            _dfs(node)

    cycles = [[*c, c[0]] for c in sorted(cycles_seen)]
    passed = len(cycles) == 0
    return {
        "status": "passed" if passed else "failed",
        "passed": passed,
        "repo_root": str(resolved_root),
        "modules_scanned": len(canonical_by_path),
        "cycle_count": len(cycles),
        "cycles": cycles,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Detect circular module imports via stdlib AST analysis.")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = find_import_cycles(Path(args.root))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
