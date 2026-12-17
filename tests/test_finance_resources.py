"""Exercise a private resource directory across real CLI restarts and scoped cases."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from state_store import FinDetStateStore  # noqa: E402


def _directory(case: Path, command: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
    return _run("finance_resources.py", command, "--case-dir", case, *args, expected=expected)


def _source(case: Path, text: str, source: str = "user") -> str:
    value = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "clarification",
                "--source", source, "--text", text)["id"]
    assert isinstance(value, str)
    return value


def _save(case: Path, key: str, location: str, revision: int = 0) -> tuple[str, ...]:
    source = _source(case, f"We use {location} for signed receipts.")
    return ("--key", key, "--title", "Goods received", "--owner", "Stores",
            "--purpose", "Check delivery before paying <supplier>", "--location", location,
            "--input-ref", source, "--topic", "supplier/acceptance", "--revision", str(revision))


def test_remember_move_and_retire_without_resurrecting_old_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    initial = _save(april, "receiving", "https://inside.example/old") + ("--review-on", "2020-04-01")
    assert _directory(april, "save", *initial)["revision"] == 1
    assert _directory(april, "save", *initial)["revision"] == 1
    may = _case(tmp_path, "2026-05")
    summary = _run("finance_operations.py", "next", "--company-id", "IN-MAKER")["workspace_memory"]["resource_directory"]
    assert summary["count"] == 1 and "inside.example" not in str(summary)
    assert _run("case_manager.py", "resume", "--case-dir", may, "--json")["resource_directory"] == summary
    discovery = _directory(may, "find", "--search", "dELivery")
    assert discovery["items"][0]["status"] == "review_due" and "location" not in discovery["items"][0]
    assert not discovery["access_authorized"] and not discovery["execution_authorized"]
    updated = _save(may, "receiving", "ERP / Warehouse / Signed", 1)
    assert _directory(may, "save", *updated)["revision"] == 2
    assert "error" in _directory(april, "save", *initial, expected=2)
    assert not _directory(may, "find", "--search", "inside.example")["items"]
    current = _directory(may, "find", "--key", "receiving")["items"][0]
    assert current["topic"] == "supplier/acceptance" and current["location"] == "ERP / Warehouse / Signed"
    assert _directory(may, "retire", "--key", "receiving", "--revision", "2", "--reason", "Team moved")["retired"]
    assert not _directory(may, "find")["items"]
    history = _directory(may, "find", "--key", "receiving", "--history")
    assert [item["revision"] for item in history["items"]] == [3, 2, 1]
    assert history["items"][0]["status"] == "retired" and "location" not in history["items"][0]
    assert all(row["status"] == "superseded" for row in history["items"][1:])
    store = FinDetStateStore(tmp_path / "state")
    store.backup_state(tmp_path / "backup")
    FinDetStateStore.restore_state(tmp_path / "backup", tmp_path / "restored")
    restored = FinDetStateStore(tmp_path / "restored", read_only=True)
    rows = restored.resources("IN-MAKER", "close-2026-05", _scope("2026-05"), key="receiving", history=True)
    assert [row["revision"] for row in rows] == [3, 2, 1] and rows[0]["retired"]


def test_private_view_pagination_and_separation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    for key in ("warehouse", "returns"):
        _directory(case, "save", *_save(case, key, "Hub / " + key))
    first = _directory(case, "find", "--limit", "1")
    assert first["next_offset"] == 1
    second = _directory(case, "find", "--limit", "1", "--offset", "1")
    assert first["items"][0]["key"] != second["items"][0]["key"] and "next_offset" not in second
    report = _directory(case, "dashboard")
    assert report["count"] == 2
    page = Path(report["file"])
    assert page.parent == case / "reports"
    text = page.read_text(encoding="utf-8")
    assert "&lt;supplier&gt;" in text and "<supplier>" not in text and "Hub / warehouse" in text
    assert "default-src 'none'" in text and "<script" not in text and "href=" not in text
    for name, company, entity in (("other", "OTHER", "IN-MAKER"), ("branch", "IN-MAKER", "BRANCH")):
        other = tmp_path / name
        _run("case_manager.py", "init", "--case-dir", other, "--case-id", name, "--title", "Other",
             "--concern", "Compare branches", "--period", "2026-04", "--business", "Test",
             "--objective", "Look up receipts", "--authorized-root", tmp_path, "--company-id", company,
             "--store-dir", tmp_path / "state", "--scope-json", json.dumps({**_scope("2026-04"), "entity_id": entity}))
        assert _directory(other, "find", "--key", "warehouse", "--history")["items"] == []


def test_only_use_traceable_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    args = ("--key", "intranet", "--title", "Directory", "--purpose", "Find policies")
    for location in ("https://inside.example/page?token=fake", "https://fake@inside.example", "file:///outside"):
        ref = _source(case, location)
        assert "error" in _directory(case, "save", *args, "--input-ref", ref, "--location", location, expected=2)
    ref = _source(case, "Private hub", source="assistant")
    assert "error" in _directory(case, "save", *args, "--input-ref", ref, "--location", "Private hub", expected=2)
    assert not _directory(case, "find")["items"]
    doc = tmp_path / "received.csv"
    doc.write_text("id,received\nA,yes\n", encoding="utf-8")
    meta = _write(tmp_path / "meta.json", {"mode": "user_export", "system": "ERP", "workspace": "Plant",
                  "source_locator": "Purchasing / Receipts", "scope": "April", "coverage": "complete",
                  "retrieved_at": "2026-04-30T12:00:00+05:30"})
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", doc, "--source-owner", "Stores",
                    "--period", "2026-04", "--independence", "independent_operational", "--retrieval-json-file", meta)
    _directory(case, "save", *args, "--evidence-id", evidence["evidence_id"])
    found = _directory(case, "find", "--key", "intranet")["items"][0]
    assert found["location"] == "Purchasing / Receipts" and found["workspace"] == "Plant"
    assert found["sha256"] and "approval_ref" not in found
    doc.write_text("changed", encoding="utf-8")
    assert "error" in _directory(case, "save", *args, "--evidence-id", evidence["evidence_id"], expected=2)


def test_directory_upgrade_preserves_existing_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    store = FinDetStateStore(tmp_path / "state")
    with store._connect() as conn:
        conn.execute("DROP TABLE resource_directory")
        conn.execute("ALTER TABLE decisions DROP COLUMN followup_goal_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN registration_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN jurisdiction")
        conn.execute("DELETE FROM schema_migrations WHERE version>=9")
    assert "resume" in _directory(case, "find", expected=2)["error"]
    assert store.schema_version() == 8
    _run("case_manager.py", "resume", "--case-dir", case, "--json")
    assert store.schema_version() == 11
    assert store.load_control_context("IN-MAKER")["company"]["name"] == "Test maker"
    assert _directory(case, "find")["items"] == []
