"""Upgrade-impact changelog: schema, ordering, and the release gate."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))

import build_skill_release  # noqa: E402
from finmath import ENGINE_REVISION  # noqa: E402

TEXT = (ROOT / "references" / "upgrade-impact.md").read_text(encoding="utf-8")
_MATCH = re.search(r"```json\n(.*?)```", TEXT, re.S)
assert _MATCH is not None
ENTRIES = json.loads(_MATCH.group(1))


def test_entries_are_well_formed_and_ordered() -> None:
    assert ENTRIES
    assert [e["order"] for e in ENTRIES] == list(range(1, len(ENTRIES) + 1))
    for entry in ENTRIES:
        assert set(entry) == {
            "date", "change", "affects", "action", "order",
            "release", "detect", "engine_revision",
        }, f"Entry {entry.get('order')} has unexpected fields: {set(entry)}"
        assert entry["action"] in {"redo", "verify"}
        assert entry["release"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["date"])
        assert isinstance(entry["engine_revision"], int) and entry["engine_revision"] >= 1
    # Entries are priority-ordered (order field), not chronological.
    assert [e["order"] for e in ENTRIES] == sorted(e["order"] for e in ENTRIES)


def test_engine_revision_max_matches_engine_revision() -> None:
    """max(engine_revision) must equal ENGINE_REVISION.

    Adding a new impact entry for a future change that changes algorithm
    behaviour forces a bump to ENGINE_REVISION, ensuring no case journal
    entry can silently match the new engine tag without being re-verified.
    """
    max_rev = max(e["engine_revision"] for e in ENTRIES)
    assert max_rev == ENGINE_REVISION, (
        f"max engine_revision in upgrade-impact.md is {max_rev} "
        f"but ENGINE_REVISION in finmath.py is {ENGINE_REVISION}. "
        "Bump ENGINE_REVISION to match, or lower the entry's engine_revision."
    )


def test_release_gate_requires_entry_for_built_version(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {"references/upgrade-impact.md": TEXT.encode("utf-8")}
    build_skill_release.require_changelog_entry(files, "1.6.0-rc.6")
    build_skill_release.require_changelog_entry(files, "1.6.0-rc.7")
    with pytest.raises(ValueError, match="No references/upgrade-impact.md entry"):
        build_skill_release.require_changelog_entry(files, "9.9.9")
    monkeypatch.setenv("FINDET_SKIP_CHANGELOG_GATE", "1")
    build_skill_release.require_changelog_entry(files, "9.9.9")  # emergency bypass


def test_skill_points_agents_at_changelog() -> None:
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "references/upgrade-impact.md" in skill


def test_workflow_default_is_current_rc() -> None:
    """The package-lifecycle workflow default should match the current RC."""
    wf_text = (ROOT / ".github" / "workflows" / "package-lifecycle.yml").read_text(
        encoding="utf-8"
    )
    # Find the default version for the workflow_dispatch input.
    m = re.search(r"default:\s*([\d.]+(?:-rc\.\d+)?)", wf_text)
    assert m is not None, "Could not find default version in package-lifecycle.yml"
    default_ver = m.group(1)
    # The default must be an entry in the changelog (not an arbitrary rc).
    releases = {e["release"] for e in ENTRIES}
    assert default_ver in releases, (
        f"workflow default '{default_ver}' has no upgrade-impact entry. "
        "Either update the workflow default to match the latest rc entry, "
        "or add an entry for it."
    )
