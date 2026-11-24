#!/usr/bin/env python3
"""Run Bandit static security analysis over FinDet runtime scripts and dev tools."""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_bandit_check(repo_root: Path | None = None, *, require_bandit: bool = False) -> int:
    root = (repo_root or REPO_ROOT).resolve()
    if importlib.util.find_spec("bandit") is None:
        msg = "bandit package not installed; skipping Bandit static security check."
        if require_bandit:
            print(f"ERROR: {msg}", file=sys.stderr)
            return 1
        print(msg, file=sys.stderr)
        return 0

    targets = [d for d in ("scripts", "tools") if (root / d).is_dir()]
    if not targets:
        return 0

    proc = subprocess.run(
        [sys.executable, "-m", "bandit", "-c", "pyproject.toml", "-q", "-r", *targets],
        cwd=str(root),
        check=False,
    )
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Bandit static security checks using pyproject.toml.")
    parser.add_argument(
        "--require-bandit",
        action="store_true",
        help="Fail closed with exit code 1 if Bandit is not installed.",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_bandit_check(Path(args.root), require_bandit=args.require_bandit)


if __name__ == "__main__":
    raise SystemExit(main())
