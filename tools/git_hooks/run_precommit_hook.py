#!/usr/bin/env python
"""Cross-platform Python Git hook launcher for FinDet.

Adapted from ProfitPilot's cross-platform launcher: invokes pre-commit directly
via Python (no bash dependency on Windows), blocks pre-commit's unstaged-edit
temporary autostash footgun, and runs scripts/security_guard.py from HEAD before
executing working-tree hooks.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

COMMITTED_SECURITY_GUARD_PATH = "scripts/security_guard.py"


def _repo_root_from_hook(script_path: Path) -> Path:
    cwd = Path.cwd()
    if (cwd / ".pre-commit-config.yaml").exists():
        return cwd
    candidate = script_path.parent.parent.parent
    if (candidate / ".pre-commit-config.yaml").exists():
        return candidate
    return cwd


def _unstaged_tracked_changes(repo_root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "--ignore-submodules"],
        cwd=str(repo_root),
        check=False,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _block_precommit_autostash(repo_root: Path) -> int:
    if os.environ.get("FINDET_ALLOW_PRECOMMIT_AUTOSTASH") == "1":
        return 0
    changed = _unstaged_tracked_changes(repo_root)
    if not changed:
        return 0

    print(
        "Refusing to run pre-commit with unstaged tracked changes.\n"
        "pre-commit would stash those edits temporarily while hooks run, which can\n"
        "cause failed commits on Windows to appear as if edits vanished.\n\n"
        "Stage your intended changes, stash manually first, or set\n"
        "FINDET_ALLOW_PRECOMMIT_AUTOSTASH=1 to override deliberately.\n\n"
        "Unstaged tracked files:"
    )
    print("\n".join(changed))
    return 1


def _run_committed_security_guard(repo_root: Path) -> int:
    """Run HEAD's security_guard.py so a staged commit cannot self-disable it."""
    exists = subprocess.run(
        ["git", "cat-file", "-e", f"HEAD:{COMMITTED_SECURITY_GUARD_PATH}"],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
    )
    if exists.returncode != 0:
        return 0

    source_res = subprocess.run(
        ["git", "show", f"HEAD:{COMMITTED_SECURITY_GUARD_PATH}"],
        cwd=str(repo_root),
        check=False,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if source_res.returncode != 0:
        print(
            f"Committed guard '{COMMITTED_SECURITY_GUARD_PATH}' unreadable: {source_res.stderr.strip()}",
            file=sys.stderr,
        )
        return 1

    with tempfile.TemporaryDirectory(prefix="findet_head_guard_") as tmp:
        guard_copy = Path(tmp) / "security_guard.py"
        guard_copy.write_text(source_res.stdout, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(guard_copy), "--self-audit", "--root", str(repo_root)],
            cwd=str(repo_root),
            check=False,
        )
        return proc.returncode


def main() -> int:
    script_path = Path(__file__).resolve()
    hook_dir = str(script_path.parent)
    repo_root = _repo_root_from_hook(script_path)
    config_path = repo_root / ".pre-commit-config.yaml"

    invoked_as = script_path.name.lower()
    if "pre-push" in invoked_as:
        hook_type = "pre-push"
    elif "commit-msg" in invoked_as:
        hook_type = "commit-msg"
    else:
        hook_type = "pre-commit"

    if hook_type == "pre-commit":
        if _block_precommit_autostash(repo_root) != 0:
            return 1
        if _run_committed_security_guard(repo_root) != 0:
            return 1

    cmd = [
        sys.executable,
        "-m",
        "pre_commit",
        "hook-impl",
        f"--config={config_path}",
        f"--hook-type={hook_type}",
        f"--hook-dir={hook_dir}",
        "--",
        *sys.argv[1:],
    ]

    env = os.environ.copy()
    # Tests and the blind evaluator read UTF-8 from nested Python commands.
    # Pass the mode through pre-commit to avoid the Windows legacy pipe encoding.
    env["PYTHONUTF8"] = "1"
    python_dir = os.path.dirname(sys.executable)
    scripts_dir = os.path.join(python_dir, "Scripts")
    env["PATH"] = os.pathsep.join(part for part in (python_dir, scripts_dir, env.get("PATH", "")) if part)

    return subprocess.call(cmd, cwd=str(repo_root), env=env)


if __name__ == "__main__":
    raise SystemExit(main())
