"""Regression cases for historical recall across independent case processes."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from state_store import FinDetStateStore


def _finding(case: Path, period: str, reference: str) -> str:
    source = _write(case / "bank.json", [{**_scope(period), "payment_id": reference, "amount": "1000"}])
    eid = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
               "--source-owner", "Bank", "--period", period, "--independence", "independent_financial")["evidence_id"]
    _run("case_manager.py", "upsert-finding", "--case-dir", case, "--id", "F-001", "--rank", "1",
         "--title", f"Review {reference}", "--status", "verified_discrepancy", "--confidence", "high",
         "--impact", "1000.00", "--currency", "INR", "--summary", f"Duplicate {reference}",
         "--citations-json", json.dumps([{"file": source, "row": 1, "field": "payment_id", "value": reference}]),
         "--calculations-json", '["1000.00 * 1 = 1000.00"]', "--alternatives-json", '["Reversal or duplicate export."]')
    value = eid
    assert isinstance(value, str)
    return value


def test_same_finding_number_different_decades(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    old = _case(tmp_path, "2016-01")
    new = _case(tmp_path, "2025-12")
    _finding(old, old.name, "P1")
    _finding(new, new.name, "P2")
    store = FinDetStateStore(tmp_path / "state")
    for case in (old, new):
        _run("case_manager.py", "resume", "--case-dir", case, "--json")
        items = store.build_decision_inbox("IN-MAKER", mode="advanced")["items"]
        assert {(item["case_id"], item["title"]) for item in items} == {
            ("close-2016-01", "Review P1"), ("close-2025-12", "Review P2")}
        with store._connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM issues_continuity").fetchone()[0] == 2
    store.record_decision_outcome(company_id="IN-MAKER", outcome_id="review", decision_id=items[0]["source_id"],
                                  user_decision="completed", observed_outcome="Correction posted")
    for case in (old, new):
        _run("case_manager.py", "resume", "--case-dir", case, "--json")
    remaining, = store.build_decision_inbox("IN-MAKER", mode="advanced")["items"]
    assert remaining["source_id"] == items[1]["source_id"]


def test_sync_preserves_company_defaults_and_explicit_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2025-12")
    store = FinDetStateStore(tmp_path / "state")
    store.upsert_company(company_id="IN-MAKER", name="Maker Group", default_currency="USD",
                         entities=[{"entity_id": "IN-MAKER"}], jurisdictions=["IN"],
                         business_lines=["Components"], interaction_mode="advanced")
    def sync(*args: str) -> dict[str, Any]:
        _run("case_manager.py", "state-sync", "--case-dir", case, "--company-id", "IN-MAKER",
             "--store-dir", tmp_path / "state", *args)
        with store._connect() as conn:
            return dict(conn.execute("SELECT * FROM companies WHERE company_id='IN-MAKER'").fetchone())
    saved = sync()
    assert (saved["name"], saved["default_currency"], saved["interaction_mode"]) == ("Maker Group", "USD", "advanced")
    changed = sync("--company-name", "Maker", "--currency", "INR", "--interaction-mode", "guided")
    assert (changed["name"], changed["default_currency"], changed["interaction_mode"]) == ("Maker", "INR", "guided")
    assert json.loads(changed["entities_json"]) == [{"entity_id": "IN-MAKER"}]
    assert json.loads(changed["business_lines_json"]) == ["Components"]
    assert json.loads(changed["jurisdictions_json"]) == ["IN"]


def test_legacy_decision_keeps_its_case_and_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    old = _case(tmp_path, "2016-01")
    _finding(old, old.name, "P1")
    store = FinDetStateStore(tmp_path / "state")
    with store._connect() as conn:
        conn.execute("UPDATE decisions SET decision_id='DEC-F-001'")
        conn.execute("UPDATE issues_continuity SET issue_key='finding:F-001'")
    store.record_decision_outcome(company_id="IN-MAKER", outcome_id="proof", decision_id="DEC-F-001",
                                  user_decision="completed", observed_outcome="Matched reversal")
    new = _case(tmp_path, "2025-12")
    _finding(new, new.name, "P2")
    for case in (old, new, old):
        _run("case_manager.py", "resume", "--case-dir", case, "--json")
    with store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM issues_continuity").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 2
        row = conn.execute("""SELECT d.case_id, d.status, o.observed_outcome FROM decisions d
                              JOIN decision_outcomes o USING (company_id, decision_id)""").fetchone()
        assert tuple(row) == ("close-2016-01", "closed", "Matched reversal")
    active, = store.build_decision_inbox("IN-MAKER", mode="advanced")["items"]
    assert active["case_id"] == "close-2025-12"


def test_decade_of_history_selects_shared_source_without_crossing_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    old = _case(tmp_path, "2016-01")
    current = _case(tmp_path, "2025-12")
    store = FinDetStateStore(tmp_path / "state")
    for i in range(120):
        period = f"{2016 + i // 12}-{1 + i % 12:02}"
        case_id = "close-" + period
        if i not in {0, 119}:
            store.register_case(company_id="IN-MAKER", case_id=case_id, case_dir=tmp_path / period,
                                review_scope=_scope(period), period=period)
        store.remember("IN-MAKER", case_id, _scope(period), "reviews/monthly", {"kind": "lesson", "text": period})

    def note(case: Path, topic: str, content: str) -> Path:
        source = case / f"{topic}.txt"
        source.write_text(content, encoding="utf-8")
        eid = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
                   "--source-owner", "Finance", "--period", case.name, "--independence", "internal_accounting")["evidence_id"]
        _run("finance_memory.py", "note", "--case-dir", case, "--topic", topic, "--kind", "observation",
             "--text", "Supply review", "--evidence-id", eid)
        return source

    def related(case: Path, topic: str) -> list[dict[str, Any]]:
        value = _run("finance_memory.py", "recall", "--case-dir", case, "--topic", topic, "--related")["related_topics"]
        assert isinstance(value, list)
        return value

    original = note(old, "terms", "Contract 42, signed terms")
    note(current, "unrelated", "Contract 24, signed terms")
    note(current, "collections", "Contract 42, signed terms")
    assert not related(old, "terms")
    link, = related(current, "terms")
    assert link["topic"] == "collections" and link["source_status"] == "unchanged"
    assert link["from"]["evidence_id"] != link["to"]["evidence_id"]
    scope = _scope(current.name)
    assert not store.related_history("OTHER", scope, "terms", 10)
    for key, value in (("entity_id", "OTHER"), ("currency", "USD"), ("jurisdiction", "US"), ("registration_id", "ALT")):
        assert not store.related_history("IN-MAKER", {**scope, key: value}, "terms", 10)
    store.backup_state(tmp_path / "copy")
    original.rename(old / "moved.txt")
    assert related(current, "terms")[0]["source_status"] == "stale"
    FinDetStateStore.restore_state(tmp_path / "copy", tmp_path / "restored")
    restored = FinDetStateStore(tmp_path / "restored", read_only=True)
    oldest, = restored.recall("IN-MAKER", scope, topic="reviews/monthly", offset=119, limit=1)
    assert oldest["period"] == "2016-01"
    assert restored.check_state_health()["missing_source_files"]
    assert len(restored.related_history("IN-MAKER", scope, "terms", 10)) == 1


def test_recovery_rejects_unverified_or_live_targets_and_reports_case_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _finding(case, "2026-04", "B-10")
    root, target = tmp_path / "state", tmp_path / "fresh"
    backup = tmp_path / "backup"
    cli = "state_store.py"
    assert "existing company" in _run(cli, "backup", "--store-dir", tmp_path / "absent",
                                      "--backup-dir", backup, expected=2)["error"]
    saved = _run(cli, "backup", "--store-dir", root, "--backup-dir", backup)
    assert len(saved["case_dependencies"]) == 6
    assert all(item["sha256"] for item in saved["case_dependencies"])
    restore = ("restore", "--backup-dir", backup, "--target-store-dir")
    assert "fresh destination" in _run(cli, *restore, root, expected=2)["error"]
    assert "previous backup" in _run(cli, "backup", "--store-dir", root, "--backup-dir", backup, expected=2)["error"]
    manifest = backup / "backup-manifest.json"
    manifest.rename(backup / "moved.json")
    assert "manifest" in _run(cli, *restore, target, expected=2)["error"]
    _write(manifest, {**saved, "sha256": ""})
    assert "checksum" in _run(cli, *restore, target, expected=2)["error"]
    assert not target.exists()
    _write(manifest, saved)
    (case / "tasks.json").rename(case / "tasks-unavailable.json")
    (case / "bank.json").write_text("Changed export", encoding="utf-8")
    result = _run(cli, *restore, target)
    assert result["status"] == "restored" and result["execution_authorized"] is False
    assert [row["file"] for row in result["case_files_to_review"]] == ["tasks.json"]
    assert result["changed_source_files"][0]["file_path"] == str(case / "bank.json")


def test_previous_figures_and_settings_survive_upgrade_and_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    may = _case(tmp_path, "2026-05")
    store = FinDetStateStore(tmp_path / "state")
    params = {"company_id": "IN-MAKER", "fact_id": "contract-cost", "entity": "IN-MAKER", "period": "2026-04",
              "metric_key": "cost", "unit_currency": "INR", "definition": "Accepted work", "trust_status": "derived"}
    store.record_financial_fact(**params, value_decimal="90.00", source_locator="bill:1")
    # Restore the schema shape of a populated v7 store before the first correction.
    with store._connect() as conn:
        conn.execute("DROP TABLE IF EXISTS previous_values")
        conn.execute("DROP TABLE resource_directory")
        conn.execute("ALTER TABLE decisions DROP COLUMN followup_goal_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN registration_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN jurisdiction")
        conn.execute("DELETE FROM schema_migrations WHERE version>=8")
    store = FinDetStateStore(tmp_path / "state")
    store.upsert_company(company_id="IN-MAKER", name="New name", default_currency="INR")
    for _ in range(2):
        store.record_financial_fact(**params, value_decimal="80.00", source_locator="credit:2")
    params["trust_status"] = "verified"
    store.record_financial_fact(**params, value_decimal="80.00", source_locator="credit:2")
    def versions(case: Path, *args: str | Path) -> list[dict[str, Any]]:
        value = _run("finance_memory.py", "versions", "--case-dir", case, *args)["items"]
        assert isinstance(value, list)
        return value
    assert versions(april, "--metric", "cost") == []
    current, previous, first = versions(april, "--metric", "cost", "--unscoped")
    assert current["trust_status"] == "verified" and current["current"]
    assert previous["trust_status"] == "derived" and previous["value_decimal"] == "80.00"
    assert not first["current"] and first["value_decimal"] == "90.00" and first["source_locator"] == "bill:1"
    assert versions(may, "--metric", "cost") == []
    assert [v["name"] for v in versions(april, "--company-settings")] == ["New name", "Test maker"]
    assert len(versions(april, "--metric", "cost", "--unscoped", "--limit", "1")) == 1
