#!/usr/bin/env python3
"""Run FinDet's numerical checks and inventory fixed-precision review candidates."""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FOCUSED_TESTS = (
    "tests/test_math_properties.py",
    "tests/test_financial_integrity_regressions.py",
    "tests/test_full_audit_regressions.py",
    "tests/test_controller_audit.py",
    "tests/test_audit_fpa.py",
    "tests/test_failure_isolation.py",
)


def find_fixed_precision_calls(root: Path) -> dict[Path, list[tuple[int, str]]]:
    candidates: dict[Path, list[tuple[int, str]]] = {}
    for path in sorted((root / "scripts" / "checks").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            name = node.func.id
            implicit_places = len(node.args) < 2 and all(kw.arg != "currency" for kw in node.keywords)
            if name == "fmt_money" or (name == "quantize_money" and implicit_places):
                candidates.setdefault(path.relative_to(root), []).append((node.lineno, name))
    return candidates


def print_precision_advisories(root: Path, *, details: bool) -> None:
    candidates = find_fixed_precision_calls(root)
    count = sum(len(calls) for calls in candidates.values())
    print(f"\nPrecision review (advisory): {count} fixed two-decimal calls across {len(candidates)} modules.", flush=True)
    if candidates:
        print("Review calls that handle multiple currencies or feed a decision. Rates, display and INR-only rules may use two decimals.")
    for path, calls in candidates.items():
        if details:
            for line, name in sorted(calls):
                print(f"  {path.as_posix()}:{line} {name}")
        else:
            print(f"  {path.as_posix()} ({len(calls)})")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="Run the focused financial tests and skip the synthetic benchmark.")
    parser.add_argument("--details", action="store_true", help="Print the source line of each precision advisory.")
    args = parser.parse_args(argv)

    failures = []
    try:
        print_precision_advisories(ROOT, details=args.details)
    except (OSError, SyntaxError, UnicodeError) as exc:
        print(f"Could not complete the precision scan: {exc}", file=sys.stderr)
        failures.append("Precision scan")

    steps: list[tuple[str, tuple[str, ...]]] = [
        ("Static safety checks", ("tools/check_code_safety.py", "--all")),
        ("Financial tests", ("-m", "pytest", "-q", "--benchmark-disable", *(FOCUSED_TESTS if args.quick else ()))),
    ]
    if not args.quick:
        steps.append(("Synthetic benchmark", ("eval/run_blind_eval.py", "--seed", "20261123")))

    for label, command in steps:
        print(f"\n{label}", flush=True)
        result = subprocess.run([sys.executable, "-B", *command], cwd=ROOT, check=False)
        if result.returncode:
            failures.append(f"{label} (exit {result.returncode})")

    if failures:
        print(f"\nMath audit failed: {', '.join(failures)}.", file=sys.stderr)
        return 1
    print("\nMath audit passed. Precision advisories are available for review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
