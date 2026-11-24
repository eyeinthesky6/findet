#!/usr/bin/env python3
"""Install FinDet cross-platform pre-commit and pre-push Git hooks."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HOOK_NAMES = ("pre-commit", "pre-push")


def _install_precommit_environments(repo_root: Path) -> int:
    cmd = [
        sys.executable,
        "-m",
        "pre_commit",
        "install-hooks",
        "--config",
        str(repo_root / ".pre-commit-config.yaml"),
    ]
    result = subprocess.run(cmd, cwd=str(repo_root), check=False, text=True)
    return result.returncode


def _install_python_launchers(repo_root: Path) -> Path:
    hooks_dir = repo_root / ".git" / "hooks"
    linked_worktree = (repo_root / ".git").is_file()
    if linked_worktree:
        enabled = subprocess.check_output(
            ["git", "config", "--bool", "extensions.worktreeConfig"],
            cwd=str(repo_root),
            text=True,
            encoding="utf-8",
        ).strip()
        if enabled != "true":
            raise RuntimeError("Linked hook installation requires Git extensions.worktreeConfig=true")
        git_dir = subprocess.check_output(
            ["git", "rev-parse", "--absolute-git-dir"],
            cwd=str(repo_root),
            text=True,
            encoding="utf-8",
        ).strip()
        hooks_dir = Path(git_dir) / "hooks"

    hooks_dir.mkdir(parents=True, exist_ok=True)
    launcher = repo_root / "tools" / "git_hooks" / "run_precommit_hook.py"
    for hook_name in HOOK_NAMES:
        target = hooks_dir / hook_name
        shutil.copyfile(launcher, target)
        current_mode = target.stat().st_mode
        target.chmod(current_mode | 0o111)

    if linked_worktree:
        subprocess.run(
            ["git", "config", "--worktree", "core.hooksPath", str(hooks_dir)],
            cwd=str(repo_root),
            check=True,
        )
    return hooks_dir


def main() -> int:
    repo_root = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).resolve()
    if not (repo_root / ".git").exists():
        print(".git not found (not a git repo?)", file=sys.stderr)
        return 1

    try:
        rc = _install_precommit_environments(repo_root)
    except OSError as exc:
        print(f"Failed to install pre-commit environments: {exc}", file=sys.stderr)
        return 1
    if rc != 0:
        print("pre-commit environment installation failed.", file=sys.stderr)
        return rc

    hooks_dir = _install_python_launchers(repo_root)
    print(f"Installed FinDet Python Git hooks ({', '.join(HOOK_NAMES)}) in {hooks_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
