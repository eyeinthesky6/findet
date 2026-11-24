#!/usr/bin/env python3
"""Scan FinDet optional dependency manifests using OSV-Scanner."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCKFILES = (
    "requirements-optional.txt",
    "requirements-scale.txt",
    "requirements-ocr-trial.txt",
)


def run_osv_scan(repo_root: Path | None = None, *, require_osv: bool = False) -> int:
    root = (repo_root or REPO_ROOT).resolve()
    osv_bin = shutil.which("osv-scanner")
    if not osv_bin:
        msg = "osv-scanner not found on PATH; skipping optional-requirements CVE scan."
        if require_osv:
            print(f"ERROR: {msg}", file=sys.stderr)
            return 1
        print(msg, file=sys.stderr)
        return 0

    lockfile_flags = [f"--lockfile={lf}" for lf in LOCKFILES if (root / lf).is_file()]
    if not lockfile_flags:
        print("No requirements manifests found to scan.", file=sys.stderr)
        return 0

    proc = subprocess.run(
        [osv_bin, "scan", "source", *lockfile_flags],
        cwd=str(root),
        check=False,
    )
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run osv-scanner across optional FinDet requirements.")
    parser.add_argument(
        "--require-osv",
        action="store_true",
        help="Fail closed with exit code 1 if `osv-scanner` is unavailable.",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_osv_scan(Path(args.root), require_osv=args.require_osv)


if __name__ == "__main__":
    raise SystemExit(main())
