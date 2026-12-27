"""The Claude plugin holds the same FinDet as the skill package, without its updater."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_plugin  # noqa: E402
import build_skill_release  # noqa: E402

VERSION = "1.6.1"


@pytest.fixture(scope="module")
def files() -> dict[str, bytes]:
    return build_plugin.plugin_files(VERSION, "HEAD")


def test_the_plugin_is_the_skill_without_its_updater(files: dict[str, bytes]) -> None:
    skill = build_skill_release.release_files("HEAD", VERSION)
    inside = {name.removeprefix("skills/findet/"): data for name, data in files.items() if name.startswith("skills/findet/")}
    assert set(skill) - set(inside) == build_plugin.OMITTED
    assert all(inside[name] == skill[name] for name in inside if name != "SKILL.md")
    text = inside["SKILL.md"].decode()
    assert "self_update" not in text and "${CLAUDE_SKILL_DIR}" in text and "maker_feedback.py" not in text
    assert "## Start of a session" in text and "Get consent before any new disclosure" in text
    assert b"maker_feedback.py" in inside["references/checked-work.md"]
    manifest = json.loads(files[".claude-plugin/plugin.json"])
    assert manifest["name"] == "findet" and manifest["version"] == VERSION


def test_the_listing_meets_the_directory_limits(files: dict[str, bytes]) -> None:
    assert len(files) <= 512 and max(map(len, files.values())) < 256 * 1024
    for name, data in files.items():
        data.decode("utf-8")
        assert not re.search(r"\.(pyc|zip|xlsx|pdf)$", name)
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entry, = marketplace["plugins"]
    assert entry["name"] == "findet" and entry["source"] == {"source": "github", "repo": "eyeinthesky6/findet", "ref": "plugin"}


def test_the_unpacked_plugin_runs_its_checks(files: dict[str, bytes], tmp_path: Path) -> None:
    for name, data in files.items():
        path = tmp_path / "findet plugin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    skill = tmp_path / "findet plugin" / "skills" / "findet"
    env = {**os.environ, "PYTHONUTF8": "1", "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    env.pop("FINDET_WORKSPACE", None)

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", *args], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", check=False)

    audit = run(str(skill / "scripts" / "security_guard.py"), "--self-audit")
    assert audit.returncode == 0, audit.stdout + audit.stderr
    checked = run(str(skill / "scripts" / "verify_checks.py"), "duplicates", "--input", str(skill / "references" / "sample-invoices.json"))
    assert checked.returncode == 0 and len(json.loads(checked.stdout)["findings"]) == 1, checked.stderr
    asked = run(str(skill / "scripts" / "maker_feedback.py"), "tell", "--outcome", "worked", "--area", "cash")
    assert json.loads(asked.stdout)["status"] == "not_chosen", asked.stderr
    # Adding a document reader uses the installer file, which must not need the updater.
    assert run(str(skill / "scripts" / "install_skill.py"), "--help").returncode == 0
    assert not list(tmp_path.glob(".findet*"))
