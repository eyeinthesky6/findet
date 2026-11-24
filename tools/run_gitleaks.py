#!/usr/bin/env python3
"""Pre-commit staged secret scanner wrapper using gitleaks (with security_guard fallback)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_staged_secret_scan(
    repo_root: Path | None = None,
    *,
    require_gitleaks: bool = False,
) -> int:
    """Scan staged changes using gitleaks when available, else fail/fallback cleanly."""
    root = (repo_root or REPO_ROOT).resolve()
    gitleaks_bin = shutil.which("gitleaks")
    if gitleaks_bin:
        proc = subprocess.run(
            [gitleaks_bin, "git", "--staged", "--redact"],
            cwd=str(root),
            check=False,
        )
        return proc.returncode

    if require_gitleaks:
        print(
            "ERROR: `gitleaks` is required (--require-gitleaks) but was not found on PATH.",
            file=sys.stderr,
        )
        return 1

    print(
        "gitleaks not found on PATH; falling back to scripts/security_guard.py --self-audit",
        file=sys.stderr,
    )
    guard_script = root / "scripts" / "security_guard.py"
    proc = subprocess.run(
        [sys.executable, str(guard_script), "--self-audit", "--root", str(root)],
        cwd=str(root),
        check=False,
    )
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan staged git diff with gitleaks.")
    parser.add_argument(
        "--require-gitleaks",
        action="store_true",
        help="Fail closed with exit code 1 if `gitleaks` executable is missing from PATH.",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_staged_secret_scan(Path(args.root), require_gitleaks=args.require_gitleaks)


if __name__ == "__main__":
    raise SystemExit(main())
