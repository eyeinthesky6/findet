#!/usr/bin/env python3
"""One-command FinDet skill installer for Claude Code and OpenAI Codex.

Installs FinDet's runtime skill files (SKILL.md, agents/, playbooks/, scripts/,
docs/, README.md) into user skill directories with zero external dependencies,
runs a fast CLI self-check, and prints ready-to-use prompts.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_FILES = ("SKILL.md", "README.md", "requirements-optional.txt")
RUNTIME_DIRS = ("agents", "playbooks", "references", "scripts", "docs")


def _verify_runtime_source() -> None:
    if sys.version_info < (3, 9):
        raise RuntimeError(f"Python 3.9+ is required; detected {sys.version.split()[0]}.")
    for fname in RUNTIME_FILES:
        if not (REPO_ROOT / fname).exists():
            raise RuntimeError(f"Missing required skill file: {REPO_ROOT / fname}")
    for dname in RUNTIME_DIRS:
        if not (REPO_ROOT / dname).is_dir():
            raise RuntimeError(f"Missing required skill directory: {REPO_ROOT / dname}")


def _resolve_targets(
    target: str,
    claude_dir: str,
    codex_dir: str,
) -> list[tuple[str, Path]]:
    home = Path.home()
    c_base = Path(claude_dir).expanduser() if claude_dir else (home / ".claude" / "skills")
    x_base = Path(codex_dir).expanduser() if codex_dir else (home / ".agents" / "skills")

    if target == "claude":
        return [("claude", c_base / "findet")]
    if target == "codex":
        return [("codex", x_base / "findet")]
    if target == "all":
        return [("claude", c_base / "findet"), ("codex", x_base / "findet")]

    # auto: detect existing .claude / .agents homes, defaulting to both if neither exists yet
    selected: list[tuple[str, Path]] = []
    if c_base.parent.exists():
        selected.append(("claude", c_base / "findet"))
    if x_base.parent.exists():
        selected.append(("codex", x_base / "findet"))
    if not selected:
        selected = [("claude", c_base / "findet"), ("codex", x_base / "findet")]
    return selected


def _ignore_pycache(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n == "__pycache__" or n.endswith(".pyc")}


def _remove_existing(dest: Path) -> None:
    is_junc = getattr(dest, "is_junction", lambda: False)()
    if dest.is_symlink() or is_junc:
        dest.unlink()
    elif dest.exists():
        shutil.rmtree(dest)


def _install_copy(dest: Path) -> None:
    _remove_existing(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for fname in RUNTIME_FILES:
        shutil.copy2(REPO_ROOT / fname, dest / fname)
    for dname in RUNTIME_DIRS:
        shutil.copytree(REPO_ROOT / dname, dest / dname, ignore=_ignore_pycache)


def _install_link_or_copy(dest: Path, force_copy: bool) -> str:
    if force_copy:
        _install_copy(dest)
        return "copied"
    dest.parent.mkdir(parents=True, exist_ok=True)
    _remove_existing(dest)
    try:
        os.symlink(REPO_ROOT, dest, target_is_directory=True)
        return "symlinked"
    except OSError:
        _install_copy(dest)
        return "copied"


def _self_check(skill_dir: Path) -> None:
    for script_name in (
        "case_manager.py",
        "profile_manager.py",
        "verify_checks.py",
        "map_table.py",
        "triage.py",
        "export_excel.py",
        "extract_optional.py",
    ):
        proc = subprocess.run(
            [sys.executable, str(skill_dir / "scripts" / script_name), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Self-check failed for {skill_dir / 'scripts' / script_name}: {proc.stderr}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Install FinDet skill into Claude Code and/or Codex.")
    parser.add_argument("--target", choices=("auto", "claude", "codex", "all"), default="auto")
    parser.add_argument("--copy", action="store_true", help="Copy runtime files instead of attempting symlinks.")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved destinations without modifying disk.")
    parser.add_argument("--claude-dir", default="", help="Override Claude skills directory (default: ~/.claude/skills).")
    parser.add_argument("--codex-dir", default="", help="Override Codex skills directory (default: ~/.agents/skills).")
    parser.add_argument(
        "--with-doc-libs",
        action="store_true",
        help="Also install optional document libraries (xlrd for binary .xls, pdfplumber for digital .pdf) via pip.",
    )
    return parser


def _doc_readiness() -> dict[str, Any]:
    has_xlrd = importlib.util.find_spec("xlrd") is not None
    has_pdf = importlib.util.find_spec("pdfplumber") is not None
    req_file = (REPO_ROOT / "requirements-optional.txt").resolve()
    return {
        "native_stdlib": ["csv", "tsv", "json", "jsonl", "xlsx", "xlsm", "ods", "html_xls", "xml2003_xls"],
        "xlrd_binary_xls": has_xlrd,
        "pdfplumber_digital_pdf": has_pdf,
        "enable_doc_libs_command": f'python "{(REPO_ROOT / "scripts" / "install_skill.py").resolve()}" --with-doc-libs',
        "pip_requirements_file": str(req_file),
    }


def _install_doc_libs() -> dict[str, Any]:
    req_file = (REPO_ROOT / "requirements-optional.txt").resolve()
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pip install failed (rc={proc.returncode}): {proc.stderr or proc.stdout}")
    return {"status": "installed", "requirements": str(req_file)}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        _verify_runtime_source()
        doc_install: dict[str, Any] | None = None
        if args.with_doc_libs and not args.dry_run:
            doc_install = _install_doc_libs()
        targets = _resolve_targets(args.target, args.claude_dir, args.codex_dir)
        installed: list[dict[str, Any]] = []
        for harness, dest in targets:
            if args.dry_run:
                installed.append({"harness": harness, "path": str(dest), "mode": "dry_run"})
                continue
            # Copy by default on Windows unless symlinks requested via omission of --copy and supported
            mode = _install_link_or_copy(dest, force_copy=args.copy)
            _self_check(dest)
            installed.append({"harness": harness, "path": str(dest), "mode": mode, "self_check": "ok"})
    except (RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    home = Path.home()
    output = {
        "status": "dry_run" if args.dry_run else "installed",
        "source": str(REPO_ROOT),
        "targets": installed,
        "document_format_readiness": _doc_readiness(),
        "default_save_locations": {
            "recommended_cases_dir": str(home / "findet-cases"),
            "recommended_profiles_dir": str(home / "findet-profiles"),
            "note": "Always keep cases and profiles in a private local folder outside Git and cloud sync (OneDrive/Dropbox/Drive).",
        },
        "example_prompts": [
            "Quick finance check: Check C:\\exports\\invoices.csv and C:\\exports\\payments.csv for duplicate bills or unmatched payments.",
            "Pre-audit review: Use $findet to screen our Q1-Q2 vendor invoices, POs, and bank exports for overbilling or control gaps.",
            "Deep forensic audit: Use $findet to investigate suspected vendor leakage across C:\\private\\records and store the case in C:\\private\\findet-cases.",
        ],
    }
    if doc_install is not None:
        output["doc_libs_install"] = doc_install
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
