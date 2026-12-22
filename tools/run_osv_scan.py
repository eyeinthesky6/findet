#!/usr/bin/env python3
"""Scan FinDet optional dependency manifests using OSV-Scanner."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCKFILES = (
    "requirements-optional.txt",
    "requirements-scale.txt",
    "requirements-ocr-trial.txt",
)


def _pin(name: str, version: str) -> str:
    # PyPA name normalization. Some OSV parsers silently skip dotted names.
    return re.sub(r"[-_.]+", "-", name).lower() + "==" + version


def _resolved_requirements(manifest: Path, snapshot: Path) -> set[str]:
    report_path = snapshot.with_suffix(".json")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed",
         "--only-binary=:all:", "--quiet", "--report", str(report_path), "-r", str(manifest)],
        cwd=manifest.parent,
        check=True,
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("version") != "1" or not report.get("install"):
        raise ValueError(f"No usable pip resolution for {manifest.name}.")
    pins = sorted(
        _pin(item["metadata"]["name"], item["metadata"]["version"])
        for item in report["install"]
    )
    snapshot.write_text("\n".join(pins) + "\n", encoding="utf-8")
    print(f"Resolved {len(pins)} packages for {manifest.name}.", flush=True)
    return set(pins)


def _check_coverage(expected: dict[str, set[str]], output: bytes) -> None:
    seen: dict[str, set[str]] = {}
    for result in json.loads(output)["results"]:
        filename = Path(result["source"]["path"]).name
        for entry in result["packages"]:
            package = entry["package"]
            if package["ecosystem"] == "PyPI":
                seen.setdefault(filename, set()).add(_pin(package["name"], package["version"]))
    for filename, pins in expected.items():
        missing = pins - seen.get(filename, set())
        if missing:
            raise ValueError(f"OSV omitted packages in {filename}: {', '.join(sorted(missing))}")


def _copy_ignore_config(root: Path, snapshots: Path) -> None:
    """Copy the repo's osv-scanner.toml ignore list into the scan snapshot dir.

    Resolve mode scans a temporary directory, where osv-scanner would not
    discover the repo-root config on its own. Non-resolve mode scans the
    repo root directly and needs no copy.
    """
    config = root / "osv-scanner.toml"
    if config.is_file():
        shutil.copyfile(config, snapshots / "osv-scanner.toml")


def run_osv_scan(
    repo_root: Path | None = None, *, require_osv: bool = False, resolve: bool = False,
) -> int:
    root = (repo_root or REPO_ROOT).resolve()
    osv_bin = shutil.which("osv-scanner")
    if not osv_bin:
        msg = "osv-scanner not found on PATH; skipping optional-requirements CVE scan."
        if require_osv:
            print(f"ERROR: {msg}", file=sys.stderr)
            return 1
        print(msg, file=sys.stderr)
        return 0

    manifests = [root / name for name in LOCKFILES if (root / name).is_file()]
    if require_osv and len(manifests) != len(LOCKFILES):
        print("ERROR: One or more optional dependency manifests are missing.", file=sys.stderr)
        return 1
    if not manifests:
        print("No requirements manifests found to scan.", file=sys.stderr)
        return 0

    if not resolve:
        flags = [f"--lockfile={manifest.name}" for manifest in manifests]
        return subprocess.run([osv_bin, "scan", "source", *flags], cwd=root, check=False).returncode

    with tempfile.TemporaryDirectory(prefix="findet-osv-") as directory:
        snapshots = Path(directory)
        _copy_ignore_config(root, snapshots)
        flags = []
        expected = {}
        for manifest in manifests:
            snapshot = snapshots / manifest.name
            expected[manifest.name] = _resolved_requirements(manifest, snapshot)
            flags.append(f"--lockfile=requirements.txt:{snapshot.name}")
        scan = subprocess.run(
            [osv_bin, "scan", "source", "--no-resolve", "--format=json", "--all-packages", *flags],
            cwd=snapshots, check=False, stdout=subprocess.PIPE,
        )
        if scan.returncode:
            print(scan.stdout.decode("utf-8", errors="replace"))
            return scan.returncode
        _check_coverage(expected, scan.stdout)
        print("OSV checked all resolved packages. No issues found.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run osv-scanner across optional FinDet requirements.")
    parser.add_argument(
        "--require-osv",
        action="store_true",
        help="Fail closed with exit code 1 if `osv-scanner` is unavailable.",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory.")
    parser.add_argument("--resolve", action="store_true", help="Scan exact direct and transitive wheel versions selected by pip for this Python and platform.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run_osv_scan(Path(args.root), require_osv=args.require_osv, resolve=args.resolve)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: Dependency scan could not complete: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
