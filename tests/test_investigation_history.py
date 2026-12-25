"""Investigation memory across separate processes and ordinary folder reviews."""
from __future__ import annotations

import json
from pathlib import Path

from pytest_support import pytest

from test_finance_close import _case, _run, _scope, _write


def test_folder_investigations_are_source_specific(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "private"
    root.mkdir()
    records = tmp_path / "records"
    records.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    sales = records / "sales.csv"
    sales.write_text("Date,Customer,Amount_INR\n2026-04-05,A,1200\n", encoding="utf-8")
    request = _write(tmp_path / "request.json", {
        "question": "What were April sales?", "business": "Cedar Trading", "period": "2026-04",
        "currency": "INR", "records": str(records),
        "figures": [{"label": "Sales", "from": "sales.csv", "sum": "Amount_INR"}],
        "answer": "April sales were {Sales}."})
    assert _run("quick_answer.py", "--file", request)["passed"]
    case = root / "findet-cases" / "cedar-trading-2026-04"
    history = ("finance_department.py", "history", "--case-dir", case)
    before = _run(*history)["investigations"]
    assert before["calculations"][0]["state"] == "calculated", before
    assert before["calculations"][0]["question"] == "What were April sales?"
    assert "forensics" in before["no_recorded_check"]
    payments = records / "payments.json"
    _write(payments, [{"payment_id": "P1", "date": "2026-04-02", "amount": "100", "currency": "INR"}])
    inventory = (*history, "--records", records)
    nested = records / "later"
    nested.mkdir()
    for i in range(6):
        (nested / f"order{i}.csv").write_text("unread data", encoding="utf-8")
    assert "unregistered" not in _run(*history)
    listing = _run(*inventory, "--brief")["unregistered"]
    assert listing["count"] == 7 and len(listing["candidates"]) == 5
    assert "payments.json" in _run(*inventory)["unregistered"]["candidates"]
    assert "error" in _run(*history, "--records", tmp_path, expected=2)
    assert "error" in _run(*history, "--records", case, expected=2)
    ev = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", payments,
              "--source-owner", "Finance", "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    assert "payments.json" not in _run(*inventory)["unregistered"]["candidates"]
    updated = _run(*history)["investigations"]
    assert ev in updated["without_verified_use"] and updated["updates_since_last_check"] == {ev: "registered"}
    out = case / "working" / "payments-check.json"
    verify = ("verify_checks.py", "forensics", "--case-dir", case, "--payments", payments, "--out", out)
    _run(*verify)
    _run("case_manager.py", "add-hypothesis", "--case-dir", case, "--id", "H-1",
         "--statement", "Check the recipient change", "--alternative", "Approved replacement account",
         "--required-evidence", "Independent bank confirmation")
    log = case / "investigation-log.jsonl"
    contents = log.read_bytes()
    first = _run("finance_operations.py", "next", "--brief")["handoff"]["department_history"]
    assert first["status"] == "not_tracked" and first["roles"] == {}
    work = first["investigations"]
    assert work["checks"][0]["state"] in {"checked", "follow_up"}, work
    assert work["checks"][0]["evidence_ids"] == [ev]
    assert work["open"]["hypotheses"] == ["H-1"]
    assert work["update_count"] == 0
    assert "receipt" not in work["checks"][0]
    detailed = _run(*history)["investigations"]["checks"][0]
    assert case / detailed["receipt"] == out and len(detailed["sha256"]) == 64
    assert "forensics" not in work["no_recorded_check"] and "bank_patterns" in work["no_recorded_check"]
    original = payments.read_bytes()
    payments.write_text("[]", encoding="utf-8")
    changed = _run(*history)["investigations"]
    assert changed["changed_or_unavailable"] == [ev]
    assert changed["needs_review"][0]["state"] == "recheck_sources"
    assert changed["calculations"][0]["state"] == "calculated"
    payments.write_bytes(original)
    out.write_text("{}", encoding="utf-8")
    assert _run(*history)["investigations"]["checks"][0]["state"] == "recheck_output"
    assert contents == log.read_bytes()
    other = json.loads(Path(request).read_text(encoding="utf-8"))
    other["business"] = "Amber Trading"
    assert _run("quick_answer.py", "--file", _write(tmp_path / "other.json", other))["passed"]
    second = root / "findet-cases" / "amber-trading-2026-04"
    assert _run("finance_department.py", "history", "--case-dir", second)["investigations"]["checks"] == []
    assert _run("finance_operations.py", "next", "--brief")["status"] == "select_case"


def test_scoped_history_checks_current_files_without_a_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    source = tmp_path / "payments.json"
    path = _write(source, [{**_scope("2026-04"), "date": "2026-04-03", "amount": "500", "payment_id": "P1"}])
    plan = _write(tmp_path / "plan.json", {"modules": {"forensics": {"inputs": {"payments": path}}}})
    _run("finance_department.py", "coverage", "--case-dir", case, "--plan", plan, "--run-due")
    history = ("finance_department.py", "history", "--case-dir", case)
    result = _run(*history)
    assert result["roles"]["controls"]["last_checked_at"]
    assert result["investigations"]["checks"][0]["state"] in {"checked", "follow_up"}, result["investigations"]
    source.write_text("[]", encoding="utf-8")
    assert _run(*history)["investigations"]["checks"][0]["state"] == "recheck_sources"
    may = _case(tmp_path, "2026-05")
    fresh = _run("finance_department.py", "history", "--case-dir", may)["investigations"]
    assert fresh["checks"] == [] and "forensics" in fresh["no_recorded_check"]


def test_old_or_malformed_receipts_do_not_certify_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    journal = case / "investigation-log.jsonl"
    old = {"timestamp": "2026-04-15T12:00:00Z", "action": "verify_forensics",
           "tool": "verify_checks.py forensics", "inputs": ["legacy.csv"], "outputs": {}}
    with journal.open("a", encoding="utf-8") as out:
        print(json.dumps(old), file=out)
        print(json.dumps({**old, "action": "verify_bank-patterns", "timestamp": "bad"}), file=out)
    result = _run("finance_department.py", "history", "--case-dir", case)["investigations"]
    assert result["status"] == "partial" and result["unreadable_entries"] == 1
    assert result["checks"][0]["state"] == "unverified"
    assert result["needs_review_count"] == 1 and "forensics" in result["no_recorded_check"]
