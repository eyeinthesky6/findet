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
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from finmath import FinDataError, configured_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_FILES = (
    "LICENSE",
    "SKILL.md",
    "README.md",
    "requirements-optional.txt",
    "requirements-ocr-trial.txt",
    "requirements-scale.txt",
)
RUNTIME_DIRS = ("agents", "playbooks", "references", "scripts", "docs")


def _verify_runtime_source() -> None:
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
        selected = [("claude", c_base / "findet")]
    elif target == "codex":
        selected = [("codex", x_base / "findet")]
    elif target == "all":
        selected = [("claude", c_base / "findet"), ("codex", x_base / "findet")]
    else:
        # auto: detect existing .claude / .agents homes, defaulting to both if neither exists yet
        selected = []
        if c_base.parent.exists():
            selected.append(("claude", c_base / "findet"))
        if x_base.parent.exists():
            selected.append(("codex", x_base / "findet"))
        if not selected:
            selected = [("claude", c_base / "findet"), ("codex", x_base / "findet")]

    deduped: list[tuple[str, Path]] = []
    seen_paths: set[str] = set()
    for harness, dest in selected:
        key = os.path.normcase(str(dest.resolve())) if os.name == "nt" else str(dest.resolve())
        if key not in seen_paths:
            seen_paths.add(key)
            deduped.append((harness, dest))
    return deduped


def _ignore_pycache(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n == "__pycache__" or n.endswith(".pyc")}


def _is_reparse_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    if getattr(path, "is_junction", lambda: False)():
        return True
    if os.name == "nt":
        try:
            st = os.lstat(path)
            reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if getattr(st, "st_file_attributes", 0) & reparse_flag:
                return True
        except OSError:
            return False
    return False


def _remove_existing(dest: Path) -> None:
    if _is_reparse_or_junction(dest):
        try:
            dest.unlink()
        except OSError:
            os.rmdir(dest)
    elif dest.exists():
        shutil.rmtree(dest)


def _populate_copy(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for fname in RUNTIME_FILES:
        shutil.copy2(REPO_ROOT / fname, target / fname)
    for dname in RUNTIME_DIRS:
        shutil.copytree(REPO_ROOT / dname, target / dname, ignore=_ignore_pycache)


def _swap_staged_into_dest(staged: Path, dest: Path) -> None:
    backup: Path | None = None
    try:
        if _is_reparse_or_junction(dest):
            _remove_existing(dest)
        elif dest.exists():
            backup = Path(tempfile.mkdtemp(prefix=f".{dest.name}-backup-", dir=str(dest.parent)))
            os.rmdir(backup)
            os.rename(dest, backup)
        os.rename(staged, dest)
    except Exception:
        if backup is not None and backup.exists() and not dest.exists():
            os.rename(backup, dest)
        raise
    finally:
        if backup is not None and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)


def _assert_safe_dest(dest: Path) -> None:
    if _is_reparse_or_junction(dest):
        return
    repo_real = REPO_ROOT.resolve()
    dest_real = dest.parent.resolve() / dest.name
    repo_key = os.path.normcase(str(repo_real))
    dest_key = os.path.normcase(str(dest_real))
    sep = os.sep
    if dest_key == repo_key or dest_key.startswith(repo_key + sep) or repo_key.startswith(dest_key + sep):
        raise RuntimeError(
            f"Refusing to overwrite or nest skill install destination '{dest}' intersecting source repo '{REPO_ROOT}'."
        )


def _install_copy(dest: Path) -> None:
    _assert_safe_dest(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}-staging-", dir=str(dest.parent)))
    try:
        _populate_copy(staging)
        _self_check(staging)
        _swap_staged_into_dest(staging, dest)
    finally:
        if staging.exists():
            _remove_existing(staging)


def _install_link_or_copy(dest: Path, force_copy: bool) -> str:
    _assert_safe_dest(dest)
    if force_copy:
        _install_copy(dest)
        return "copied"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{dest.name}-linkdir-", dir=str(dest.parent)))
    tmp_link = tmp_dir / dest.name
    try:
        os.symlink(REPO_ROOT, tmp_link, target_is_directory=True)
        _self_check(tmp_link)
        _swap_staged_into_dest(tmp_link, dest)
        return "symlinked"
    except OSError:
        _install_copy(dest)
        return "copied"
    finally:
        if _is_reparse_or_junction(tmp_link):
            _remove_existing(tmp_link)
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _self_check(skill_dir: Path) -> None:
    for script_name in (
        "security_guard.py",
        "case_manager.py",
        "profile_manager.py",
        "verify_checks.py",
        "propose_hypotheses.py",
        "money_map.py",
        "map_table.py",
        "triage.py",
        "export_excel.py",
        "extract_optional.py",
        "review_report.py",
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
        help="Also install optional document libraries (xlrd for binary .xls, pdfplumber for digital .pdf, python-calamine for .xlsb/fast Excel) via pip.",
    )
    parser.add_argument(
        "--with-ocr-trial",
        action="store_true",
        help="Also install experimental local CPU OCR libraries (pypdfium2, rapidocr-onnxruntime, pillow, numpy) for scanned PDFs and images after user confirmation.",
    )
    parser.add_argument(
        "--with-scale-libs",
        action="store_true",
        help="Also install optional high-volume SMB scale libraries (duckdb, rapidfuzz) via pip after user confirmation.",
    )
    return parser


def _doc_readiness() -> dict[str, Any]:
    has_xlrd = importlib.util.find_spec("xlrd") is not None
    has_pdf = importlib.util.find_spec("pdfplumber") is not None
    has_calamine = importlib.util.find_spec("python_calamine") is not None
    has_pdfium = importlib.util.find_spec("pypdfium2") is not None
    has_rapidocr = importlib.util.find_spec("rapidocr_onnxruntime") is not None
    has_duckdb = importlib.util.find_spec("duckdb") is not None
    has_rapidfuzz = importlib.util.find_spec("rapidfuzz") is not None
    req_file = (REPO_ROOT / "requirements-optional.txt").resolve()
    ocr_req_file = (REPO_ROOT / "requirements-ocr-trial.txt").resolve()
    scale_req_file = (REPO_ROOT / "requirements-scale.txt").resolve()
    script_abs = (REPO_ROOT / "scripts" / "install_skill.py").resolve()
    return {
        "native_stdlib": [
            "csv",
            "tsv",
            "json",
            "jsonl",
            "xlsx",
            "xlsm",
            "ods",
            "html_xls",
            "xml2003_xls",
            "docx",
            "docm",
            "doc",
            "txt",
            "md",
            "eml",
        ],
        "word_documents_stdlib": True,
        "xlrd_binary_xls": has_xlrd,
        "pdfplumber_digital_pdf": has_pdf,
        "calamine_xlsb_fast_excel": has_calamine,
        "ocr_trial_scanned_pdf": has_pdfium and has_rapidocr,
        "ocr_trial_images": has_rapidocr,
        "duckdb_scale_analytics": has_duckdb,
        "rapidfuzz_fast_matching": has_rapidfuzz,
        "enable_doc_libs_command": f'python "{script_abs}" --with-doc-libs',
        "pip_requirements_file": str(req_file),
        "enable_ocr_trial_command": f'python "{script_abs}" --with-ocr-trial',
        "ocr_trial_requirements_file": str(ocr_req_file),
        "enable_scale_libs_command": f'python "{script_abs}" --with-scale-libs',
        "scale_requirements_file": str(scale_req_file),
    }


def _install_req_file(req_file: Path) -> dict[str, Any]:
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
        workspace = configured_workspace()
        if workspace is not None and not args.dry_run:
            raise RuntimeError("Install FinDet and its dependencies outside the workspace-bound investigation session.")
        _verify_runtime_source()
        doc_install: dict[str, Any] | None = None
        ocr_install: dict[str, Any] | None = None
        scale_install: dict[str, Any] | None = None
        if args.with_doc_libs and not args.dry_run:
            doc_install = _install_req_file((REPO_ROOT / "requirements-optional.txt").resolve())
        if args.with_ocr_trial and not args.dry_run:
            ocr_install = _install_req_file((REPO_ROOT / "requirements-ocr-trial.txt").resolve())
        if args.with_scale_libs and not args.dry_run:
            scale_install = _install_req_file((REPO_ROOT / "requirements-scale.txt").resolve())
        targets = _resolve_targets(args.target, args.claude_dir, args.codex_dir)
        installed: list[dict[str, Any]] = []
        for harness, dest in targets:
            if args.dry_run:
                installed.append({"harness": harness, "path": str(dest), "mode": "dry_run"})
                continue
            # Attempt symlink unless --copy is passed or OS permissions fall back to staged copy
            mode = _install_link_or_copy(dest, force_copy=args.copy)
            installed.append({"harness": harness, "path": str(dest), "mode": mode, "self_check": "ok"})
    except (FinDataError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    workspace = workspace or Path.cwd().resolve()
    output = {
        "status": "dry_run" if args.dry_run else "installed",
        "source": str(REPO_ROOT),
        "targets": installed,
        "document_format_readiness": _doc_readiness(),
        "default_save_locations": {
            "workspace_dir": str(workspace),
            "recommended_cases_dir": str(workspace / "findet-cases"),
            "recommended_profiles_dir": str(workspace / "findet-profiles"),
            "note": "Use a host-authorized private workspace. Case artifacts stay within that workspace, which should be outside Git and cloud sync.",
        },
        "example_prompts": [
            "Quick finance check: Check C:\\exports\\invoices.csv and C:\\exports\\payments.csv for duplicate bills or unmatched payments.",
            "Pre-audit review: Use $findet to screen our Q1-Q2 vendor invoices, POs, and bank exports for overbilling or control gaps.",
            "Deep forensic audit: Use $findet to investigate suspected vendor leakage across C:\\private\\records and store the case in C:\\private\\findet-cases.",
        ],
    }
    if doc_install is not None:
        output["doc_libs_install"] = doc_install
    if ocr_install is not None:
        output["ocr_trial_install"] = ocr_install
    if scale_install is not None:
        output["scale_libs_install"] = scale_install
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
