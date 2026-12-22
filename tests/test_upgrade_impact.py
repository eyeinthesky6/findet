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

TEXT = (ROOT / "references" / "upgrade-impact.md").read_text(encoding="utf-8")
_MATCH = re.search(r"```json\n(.*?)```", TEXT, re.S)
assert _MATCH is not None
ENTRIES = json.loads(_MATCH.group(1))


def test_entries_are_well_formed_and_ordered() -> None:
    assert ENTRIES
    assert [e["order"] for e in ENTRIES] == list(range(1, len(ENTRIES) + 1))
    for entry in ENTRIES:
        assert set(entry) == {"date", "change", "affects", "action", "order", "release", "detect"}
        assert entry["action"] in {"redo", "verify"}
        assert entry["release"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["date"])
    # Entries are priority-ordered (order field), not chronological.
    assert [e["order"] for e in ENTRIES] == sorted(e["order"] for e in ENTRIES)


def test_release_gate_requires_entry_for_built_version(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {"references/upgrade-impact.md": TEXT.encode("utf-8")}
    build_skill_release.require_changelog_entry(files, "1.6.0-rc.6")
    with pytest.raises(ValueError, match="No references/upgrade-impact.md entry"):
        build_skill_release.require_changelog_entry(files, "9.9.9")
    monkeypatch.setenv("FINDET_SKIP_CHANGELOG_GATE", "1")
    build_skill_release.require_changelog_entry(files, "9.9.9")  # emergency bypass


def test_skill_points_agents_at_changelog() -> None:
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert "references/upgrade-impact.md" in skill
