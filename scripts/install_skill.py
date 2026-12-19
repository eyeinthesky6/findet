#!/usr/bin/env python3
"""One-command FinDet skill installer for Claude Code and OpenAI Codex.

Installs FinDet's runtime skill files (SKILL.md, agents/, playbooks/, scripts/,
docs/, README.md) into user skill directories with zero external dependencies,
runs a fast CLI self-check, and prints ready-to-use prompts.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from finmath import FINDET_VERSION, FinDataError, configured_workspace, workspace_write_path
from security_guard import INSTALL_RECEIPT, snapshot_files, verify_snapshot
from skill_package import (
    PACKAGED_README_SOURCE, RELEASE_DOCS, dependency_command, link_development_notes, local_names, runtime_fingerprint,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _verify_runtime_source() -> None:
    local_names(REPO_ROOT)
    if verify_snapshot(REPO_ROOT)["status"] not in {"matches_install_record", "no_install_record"}:
        raise RuntimeError("The source differs from its installation record. Use a verified package.")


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
    names = local_names(REPO_ROOT)
    for name in names:
        source = REPO_ROOT / name
        if not source.resolve().is_relative_to(REPO_ROOT):
            raise RuntimeError(f"Runtime path leaves the skill directory: {name}")
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target / name)
    shutil.copy2(target / PACKAGED_README_SOURCE, target / "README.md")
    # Published archives already carry revision-pinned links. Checkout copies
    # reference the repository rather than shipping pilot answers and private notes.
    guides = {name: (target / name).read_bytes() for name in names if name.endswith(".md")
              and (name in RELEASE_DOCS or name.startswith(("playbooks/", "references/")))}
    link_development_notes(guides, [p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "docs").glob("*.md")], "main")
    for name, data in guides.items():
        if data != (target / name).read_bytes():
            (target / name).write_bytes(data)
    metadata = _read_skill_metadata(target)
    record = {"source": {"kind": "package" if metadata["source_revision"] else "local_copy",
                         "revision": metadata["source_revision"] or None, "version": metadata["version"],
                         "version_basis": metadata["version_basis"]}, "files": snapshot_files(target)}
    (target / INSTALL_RECEIPT).write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf8")


_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
DEFAULT_RELEASE_REPO = "eyeinthesky6/findet"


def _parse_semver(raw: str) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]] | None:
    m = _SEMVER_RE.fullmatch(str(raw or "").strip())
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4) or ""
    if not pre:
        return (major, minor, patch, 1, ())
    pre_parts: list[tuple[int, int | str]] = []
    for tok in pre.split("."):
        if tok.isdigit():
            pre_parts.append((0, int(tok)))
        else:
            pre_parts.append((1, tok))
    return (major, minor, patch, 0, tuple(pre_parts))


def _read_skill_metadata(skill_dir: Path) -> dict[str, str]:
    skill_md = skill_dir / "SKILL.md"
    info = {"version": FINDET_VERSION, "version_basis": "engine_fallback", "source_revision": "", "skill_dir": str(skill_dir)}
    if not skill_md.is_file():
        return info
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return info
    parts = text.split("---\n", 2)
    if len(parts) < 3 or parts[0].strip():
        return info
    fm = parts[1]
    ver_m = re.search(r'^\s*version:\s*"?([^"\r\n]+)"?\s*$', fm, re.MULTILINE)
    rev_m = re.search(r'^\s*source-revision:\s*"?([^"\r\n]+)"?\s*$', fm, re.MULTILINE)
    if ver_m:
        info["version"] = ver_m.group(1).strip()
        info["version_basis"] = "package"
    if rev_m:
        info["source_revision"] = rev_m.group(1).strip()
    return info


def _rollback_dir_for(dest: Path) -> Path:
    return dest.parent / ".findet-rollback" / dest.name


def _check_existing_copy(path: Path) -> None:
    """Do not rotate unrelated data or follow directory links when making a backup."""
    if _is_reparse_or_junction(path):
        raise RuntimeError(f"Use a regular FinDet snapshot directory: {path}")
    if not path.exists():
        return
    if not path.is_dir():
        raise RuntimeError(f"Expected a FinDet skill directory: {path}")
    if not any(path.iterdir()):
        return
    markers = [path / name for name in ("SKILL.md", "SKILL.md.saved") if (path / name).is_file()]
    if (len(markers) != 1 or _is_reparse_or_junction(markers[0])
            or not re.search(r"(?m)^name:\s*findet\s*$", markers[0].read_text(encoding="utf8")[:2048])
            or not (path / "scripts" / "case_manager.py").is_file()):
        raise RuntimeError(f"Unrecognized contents at {path}. Preserve them and choose a separate skills directory.")
    for entry in path.rglob("*"):
        if _is_reparse_or_junction(entry) or entry.name in {
            "findet-cases", ".findet-cases", ".findet-memory", "findet-profiles", "findet_state.sqlite3",
            "evidence-manifest.json",
        }:
            raise RuntimeError(f"Separate linked files and private workspaces from the skill before updating {path}.")


def _swap_staged_into_dest(staged: Path, dest: Path, *, keep_rollback: bool = False) -> bool:
    backup: Path | None = None
    rollback_saved = False
    rollback_dir = _rollback_dir_for(dest)
    old_rollback: Path | None = None
    legacy_receipt = False
    try:
        if _is_reparse_or_junction(dest):
            _remove_existing(dest)
        elif dest.exists():
            _check_existing_copy(dest)
            if keep_rollback:
                if _is_reparse_or_junction(rollback_dir.parent):
                    raise RuntimeError("The rollback directory must not be redirected.")
                _check_existing_copy(rollback_dir)
                rollback_dir.parent.mkdir(parents=True, exist_ok=True)
                if rollback_dir.exists():
                    old_rollback = Path(
                        tempfile.mkdtemp(prefix=f".{dest.name}-oldrb-", dir=str(rollback_dir.parent))
                    )
                    os.rmdir(old_rollback)
                    os.rename(rollback_dir, old_rollback)
                os.rename(dest, rollback_dir)
                rollback_saved = True
                # Capture older copies before hiding the marker. Never replace an existing receipt.
                if (rollback_dir / "SKILL.md").is_file() and not (rollback_dir / INSTALL_RECEIPT).exists():
                    record = {"source": {"kind": "legacy_backup"}, "files": snapshot_files(rollback_dir)}
                    with (rollback_dir / INSTALL_RECEIPT).open("x", encoding="utf8") as stream:
                        legacy_receipt = True
                        json.dump(record, stream, sort_keys=True)
                # Recursive host discovery must not register the previous version too.
                if (rollback_dir / "SKILL.md").is_file():
                    os.rename(rollback_dir / "SKILL.md", rollback_dir / "SKILL.md.saved")
            else:
                backup = Path(tempfile.mkdtemp(prefix=f".{dest.name}-backup-", dir=str(dest.parent)))
                os.rmdir(backup)
                os.rename(dest, backup)
        os.rename(staged, dest)
    except Exception:
        if rollback_saved and rollback_dir.exists() and not dest.exists():
            if legacy_receipt:
                (rollback_dir / INSTALL_RECEIPT).unlink()
            if (rollback_dir / "SKILL.md.saved").exists():
                os.rename(rollback_dir / "SKILL.md.saved", rollback_dir / "SKILL.md")
            os.rename(rollback_dir, dest)
        if old_rollback is not None and old_rollback.exists() and not rollback_dir.exists():
            os.rename(old_rollback, rollback_dir)
        if backup is not None and backup.exists() and not dest.exists():
            os.rename(backup, dest)
        raise
    finally:
        if backup is not None and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        if old_rollback is not None and old_rollback.exists():
            shutil.rmtree(old_rollback, ignore_errors=True)
    return rollback_saved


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


def _runtime_stage(dest: Path) -> Path:
    """Stage only packaged code and guides under the host's trusted skills directory."""
    if os.name != "nt":
        return Path(tempfile.mkdtemp(prefix=f".{dest.name}-staging-", dir=str(dest.parent)))
    # On Windows mkdtemp's 0700 ACL survives rename and can lock out the host's
    # restricted reader. Inherit the skills directory policy without editing ACLs.
    # Keep the temporary name short. Windows can open a long script path yet
    # fail to import its sibling modules during the staged package self-check.
    stage = dest.parent / f".fd-{secrets.token_urlsafe(9)}"
    stage.mkdir(exist_ok=False)
    return stage


def _install_copy(dest: Path) -> bool:
    _assert_safe_dest(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = _runtime_stage(dest)
    try:
        _populate_copy(staging)
        if verify_snapshot(staging)["status"] != "matches_install_record":
            raise RuntimeError("The staged skill changed before its self-check.")
        _self_check(staging)
        if verify_snapshot(staging)["status"] != "matches_install_record":
            raise RuntimeError("The staged skill changed during its self-check.")
        return _swap_staged_into_dest(staging, dest, keep_rollback=True)
    finally:
        if staging.exists():
            _remove_existing(staging)


def _rollback_dest(dest: Path) -> dict[str, Any]:
    _assert_safe_dest(dest)
    rb_dir = _rollback_dir_for(dest)
    if not rb_dir.is_dir():
        raise RuntimeError(f"No rollback snapshot found for '{dest}' at '{rb_dir}'.")
    if _is_reparse_or_junction(rb_dir.parent):
        raise RuntimeError("The rollback directory must not be redirected.")
    _check_existing_copy(rb_dir)
    staging = _runtime_stage(dest)
    try:
        shutil.copytree(rb_dir, staging, dirs_exist_ok=True, ignore=_ignore_pycache)
        if (staging / "SKILL.md.saved").is_file():
            os.rename(staging / "SKILL.md.saved", staging / "SKILL.md")
        integrity = verify_snapshot(staging)
        if integrity["status"] != "matches_install_record":
            raise RuntimeError("Rollback copy differs from the install record or lacks one. Restore a trusted package instead.")
        _self_check(staging)
        if verify_snapshot(staging)["status"] != "matches_install_record":
            raise RuntimeError("The rollback copy changed during its self-check.")
        _swap_staged_into_dest(staging, dest, keep_rollback=False)
    finally:
        if staging.exists():
            _remove_existing(staging)
    meta = _read_skill_metadata(dest)
    return {"path": str(dest), "rolled_back_to_version": meta["version"], "source_revision": meta["source_revision"]}


def _install_link_or_copy(dest: Path, force_copy: bool) -> tuple[str, bool]:
    _assert_safe_dest(dest)
    if force_copy:
        rb = _install_copy(dest)
        return "copied", rb
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{dest.name}-linkdir-", dir=str(dest.parent)))
    tmp_link = tmp_dir / dest.name
    try:
        os.symlink(REPO_ROOT, tmp_link, target_is_directory=True)
        _self_check(tmp_link)
        rb = _swap_staged_into_dest(tmp_link, dest, keep_rollback=True)
        return "symlinked", rb
    except OSError:
        rb = _install_copy(dest)
        return "copied", rb
    finally:
        if _is_reparse_or_junction(tmp_link):
            _remove_existing(tmp_link)
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _self_check(skill_dir: Path) -> None:
    # Rollback snapshots can predate the department runner. Exercise the actual
    # catalog for versions that ship it, including its packaged role guidance.
    department = skill_dir / "scripts" / "finance_department.py"
    if department.exists() or (skill_dir / "references" / "role-questions.json").exists():
        proc = subprocess.run([sys.executable, "-B", str(department), "catalog"], capture_output=True,
                              text=True, encoding="utf-8")
        if proc.returncode != 0:
            raise RuntimeError(f"Finance department self-check failed: {proc.stderr or proc.stdout}")
    tasks = skill_dir / "scripts" / "finance_tasks.py"
    guide = skill_dir / "playbooks" / "tasks-and-workflows.md"
    if tasks.exists() != guide.exists():
        raise RuntimeError("The task runner and workflow playbook must be installed together.")
    memory = skill_dir / "scripts" / "finance_memory.py"
    if memory.exists() != (skill_dir / "playbooks" / "company-history.md").exists():
        raise RuntimeError("The finance memory runner and company history playbook must be installed together.")
    resources = skill_dir / "scripts" / "finance_resources.py"
    if resources.exists() != (skill_dir / "playbooks" / "company-resources.md").exists():
        raise RuntimeError("The resource directory and its playbook must be installed together.")
    for script_name in (
        *(("discover.py",) if (skill_dir / "scripts/discover.py").exists() else ()),
        *(("finance_operations.py",) if (skill_dir / "scripts/finance_operations.py").exists() else ()),
        *(("finance_resources.py",) if resources.exists() else ()),
        *(("finance_memory.py",) if memory.exists() else ()),
        *(("finance_tasks.py",) if tasks.exists() else ()),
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
            [sys.executable, "-B", str(skill_dir / "scripts" / script_name), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Self-check failed for {skill_dir / 'scripts' / script_name}: {proc.stderr}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Install FinDet skill into Claude Code and/or Codex.")
    parser.add_argument("--target", choices=("auto", "claude", "codex", "all"), default="auto")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--copy", action="store_true", help="Install the isolated runtime files (default).")
    mode.add_argument("--link", action="store_true", help="Developer mode. Follow this source tree, including future edits.")
    parser.add_argument("--dependencies-only", action="store_true",
                        help="Install selected optional packages without changing any skill installation.")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved destinations without modifying disk.")
    parser.add_argument("--claude-dir", default="", help="Override Claude skills directory (default: ~/.claude/skills).")
    parser.add_argument("--codex-dir", default="", help="Override Codex skills directory (default: ~/.agents/skills).")
    parser.add_argument(
        "--with-doc-libs",
        action="store_true",
        help="Also install optional document libraries (xlrd for binary .xls, pdfplumber for digital .pdf, python-calamine for .xlsb/fast Excel) via pip.",
    )
    parser.add_argument(
        "--confirm-in-session",
        action="store_true",
        help="Explicitly confirm installing `--with-doc-libs` with `--dependencies-only` during an authorized run.",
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
    parser.add_argument(
        "--check-update",
        action="store_true",
        help="Check local/host release metadata against installed FinDet version without modifying disk.",
    )
    parser.add_argument(
        "--release-file",
        default="",
        help="Optional path to a host-fetched release metadata JSON file for offline update verification.",
    )
    parser.add_argument(
        "--include-prerelease",
        action="store_true",
        help="Consider -rc prerelease versions when running --check-update.",
    )
    parser.add_argument(
        "--cache-file",
        default="",
        help="Optional local JSON cache path to avoid repeated noisy update notifications.",
    )
    parser.add_argument(
        "--cache-ttl-hours",
        type=int,
        default=24,
        help="Hours before cached update status is refreshed (default: 24).",
    )
    parser.add_argument("--force-check", action="store_true", help="Ignore cached update metadata.")
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Restore the previous copied FinDet skill snapshot after verifying self-check (preserves cases/profiles).",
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
        "pypdfium2_digital_pdf": has_pdfium,
        "digital_pdf_ready": has_pdf or has_pdfium,
        "calamine_xlsb_fast_excel": has_calamine,
        "ocr_trial_scanned_pdf": has_pdfium and has_rapidocr,
        "ocr_trial_images": has_rapidocr,
        "duckdb_scale_analytics": has_duckdb,
        "rapidfuzz_fast_matching": has_rapidfuzz,
        "enable_doc_libs_command": dependency_command("--with-doc-libs"),
        "enable_doc_libs_in_session_command": f'{dependency_command("--with-doc-libs")} --confirm-in-session',
        "pip_requirements_file": str(req_file),
        "enable_ocr_trial_command": dependency_command("--with-ocr-trial"),
        "ocr_trial_requirements_file": str(ocr_req_file),
        "enable_scale_libs_command": dependency_command("--with-scale-libs"),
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


def _check_updates(args: argparse.Namespace, targets: list[tuple[str, Path]]) -> dict[str, Any]:
    """Compare installed skill version against host-supplied or local repo release metadata without network calls."""
    raw_cache = getattr(args, "cache_file", "")
    cache_path = Path(raw_cache).expanduser().resolve() if raw_cache else None
    if cache_path is not None and configured_workspace() is not None:
        cache_path = workspace_write_path(cache_path)
    now_epoch = time.time()
    source_meta = _read_skill_metadata(REPO_ROOT)
    source_digest = runtime_fingerprint(REPO_ROOT)
    installed_targets: list[dict[str, Any]] = []
    for harness, dest in targets:
        present = (dest / "SKILL.md").is_file()
        meta = _read_skill_metadata(dest) if present else source_meta
        digest = None
        if present:
            # Older or incomplete installations may lack required package files.
            with suppress(OSError, ValueError):
                digest = runtime_fingerprint(dest)
        installed_targets.append({
            "harness": harness, "path": str(dest), "installed": present,
            "version": meta["version"], "source_revision": meta["source_revision"],
            "version_basis": meta["version_basis"] if present else "not_installed",
            "runtime_hash": digest,
            "runtime_status": ("not_installed" if not present else "incomplete" if not digest
                               else "matches_source" if digest == source_digest else "differs_from_source"),
            "rollback_available": _rollback_dir_for(dest).is_dir(),
        })
    active = [item for item in installed_targets if item["installed"]]
    installed_ver = active[0]["version"] if active else source_meta["version"]
    release_doc: dict[str, Any] | None = None
    release_file = str(getattr(args, "release_file", "") or "").strip()
    if release_file:
        rpath = Path(release_file).expanduser().resolve()
        if rpath.is_file():
            loaded = json.loads(rpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                release_doc = loaded
    cache_key = hashlib.sha256(json.dumps(
        [source_digest, installed_targets, release_doc, bool(args.include_prerelease)], sort_keys=True
    ).encode()).hexdigest()
    cache_invalid = False
    if cache_path and cache_path.is_file() and not getattr(args, "force_check", False):
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("cache_key") == cache_key:
                age = now_epoch - float(cached["checked_at_epoch"])
                if 0 <= age < max(1, int(args.cache_ttl_hours)) * 3600:
                    return {**cached, "from_cache": True}
        except (OSError, ValueError, TypeError, KeyError):
            cache_invalid = True

    if release_doc is None:
        result = {
            "status": "offline_unknown",
            "update_available": False,
            "installed_version": installed_ver,
            "latest_version": None,
            "requires_user_opt_in": True,
            "from_cache": False,
            "recommended_action": (
                f"Fetch latest stable metadata via host tools (`gh release view --repo {DEFAULT_RELEASE_REPO} --json tagName,prerelease,body,url`) "
                "and pass --release-file to check offline without risking air-gap invariants."
            ),
            "targets": installed_targets,
            "checked_at_epoch": now_epoch,
        }
    else:
        latest_raw = str(release_doc.get("tag_name") or release_doc.get("tagName") or release_doc.get("version") or "").strip().lstrip("v")
        is_pre = bool(release_doc.get("prerelease")) or ("-" in latest_raw)
        latest_parsed = _parse_semver(latest_raw)
        eligible = not is_pre or args.include_prerelease
        if latest_parsed is None:
            raise ValueError("Release metadata needs a valid version.")
        for item in installed_targets:
            parsed = _parse_semver(item["version"])
            item["update_available"] = bool(eligible and parsed and latest_parsed > parsed)
        newer = any(item["update_available"] for item in active or installed_targets)
        result = {
            "status": "update_available" if newer else "up_to_date",
            "update_available": newer,
            "installed_version": installed_ver,
            "latest_version": latest_raw or None,
            "is_prerelease": is_pre,
            "release_date": str(release_doc.get("published_at") or release_doc.get("publishedAt") or ""),
            "release_url": str(release_doc.get("html_url") or release_doc.get("url") or ""),
            "release_notes": str(release_doc.get("body") or ""),
            "migrations": release_doc.get("migrations") or [],
            "criticality": str(release_doc.get("criticality") or "normal"),
            "requires_user_opt_in": True,
            "from_cache": False,
            "recommended_action": (
                "Update explicitly when ready using `python scripts/install_skill.py --copy` (your cases and profiles will be preserved and a rollback snapshot saved)."
                if newer else "No newer eligible release found. Check each host’s runtime status separately."
            ),
            "targets": installed_targets,
            "checked_at_epoch": now_epoch,
        }

    result["source_runtime_hash"] = source_digest
    if cache_invalid:
        result["cache_warning"] = "Could not reuse the previous update check. Recomputed from local files."
    result["cache_key"] = cache_key
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        workspace = configured_workspace()
        allow_confirmed_doc_libs = (
            args.dependencies_only
            and args.with_doc_libs
            and args.confirm_in_session
            and not args.copy
            and not args.link
            and not args.rollback
            and not args.check_update
            and not args.with_ocr_trial
            and not args.with_scale_libs
        )
        if workspace is not None and not args.dry_run and not args.check_update and not allow_confirmed_doc_libs:
            raise RuntimeError("Install FinDet and its dependencies outside the workspace-bound investigation session.")
        if args.dry_run and (args.rollback or args.check_update):
            raise ValueError("Dry run previews installation only. Run rollback or update checks separately.")
        if args.dependencies_only:
            if args.copy or args.link or args.rollback or args.check_update or not (args.with_doc_libs or args.with_ocr_trial or args.with_scale_libs):
                raise ValueError("Choose at least one optional package group without copy, rollback or update checks.")
            targets = []
        else:
            targets = _resolve_targets(args.target, args.claude_dir, args.codex_dir)
        if args.check_update:
            update_out = _check_updates(args, targets)
            print(json.dumps(update_out, indent=2, ensure_ascii=False))
            return 0
        if args.rollback:
            rolled = [
                {"harness": harness, **_rollback_dest(dest)}
                for harness, dest in targets
            ]
            print(json.dumps({
                "status": "rolled_back",
                "targets": rolled,
                "note": "Case directories and company profiles were untouched.",
            }, indent=2, ensure_ascii=False))
            return 0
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
        installed: list[dict[str, Any]] = []
        for harness, dest in targets:
            if args.dry_run:
                installed.append({"harness": harness, "path": str(dest), "mode": "dry_run"})
                continue
            mode, rb_saved = _install_link_or_copy(dest, force_copy=not args.link)
            installed.append({
                "harness": harness,
                "path": str(dest),
                "mode": mode,
                "self_check": "ok",
                "rollback_snapshot_saved": rb_saved,
            })
    except (ValueError, FinDataError, RuntimeError, OSError) as exc:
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
