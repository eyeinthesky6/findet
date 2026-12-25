"""End-to-end progress through department checks and improvement reviews."""
from __future__ import annotations

import json
from pathlib import Path

from pytest_support import pytest

from test_finance_close import _case, _collection_inputs, _profitability_inputs, _run, _scope, _write


def test_progress_across_sessions_includes_bank_patterns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    bank = _write(tmp_path / "bank.json", [
        {**_scope(f"2026-0{i}"), "bank_account_id": "A", "date": f"2026-0{i}-05",
         "movement_id": f"P{i}", "amount": value, "recurring_key": "software"}
        for i, value in enumerate(["-100", "-100", "-100", "-125"], 1)])
    modules = {
        "bank_patterns": {"inputs": {"bank_statements": bank}, "options": {"positive_means": "inflow"},
                          "history_periods": ["2026-01", "2026-02", "2026-03"]},
        "collections": {"inputs": _collection_inputs(tmp_path, period)},
        "profitability": {"inputs": _profitability_inputs(tmp_path, period)},
    }
    path = _write(tmp_path / "plan.json", {"modules": modules})
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", path, "--batch-size")
    first = _run(*args, "1")
    assert first["next_batch"] == ["bank_patterns"] and "run" not in first
    one = _run(*args, "1", "--run-due")
    receipt = json.loads(Path(one["run"]["receipt"]).read_text(encoding="utf-8"))
    assert sorted(receipt["roles"]) == ["controls", "treasury"]
    bank_result = receipt["workstreams"]["bank_patterns"]
    assert bank_result.get("findings") == 1, bank_result
    assert one["remaining"] == ["collections", "profitability"], one["run"]
    detail = json.loads(Path(bank_result["receipt"]["path"]).read_text(encoding="utf-8"))
    assert detail["findings"][0]["kind"] == "bank_recurring_charge_increased"
    assert detail["findings"][0]["increase_amount"] == "25.00"
    assert detail["input_summary"]["posted_bank_movements"] == 1
    assert receipt["roles"]["controls"]["handover"]["improvement_topic"] == "improvement/controls"
    assert one["next_batch"] == ["collections"]
    assert one["improvements"]["roles"]["controls"]["state"] == "explore"
    assert one["improvements"]["roles"]["payroll"]["state"] == "find_baseline"
    assert _run(*args, "1", "--run-due")["remaining"] == ["profitability"]
    assert not _run(*args, "1", "--run-due")["remaining"]
    assert "run" not in _run(*args, "1", "--run-due")
    assert "error" in _run(*args, "0", expected=2)


def test_trial_cards_and_company_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    catalog = ("finance_department.py", "catalog")
    roles = _run(*catalog, "--brief")["roles"]
    cards = _run(*catalog, *(arg for role in roles for arg in ("--role", role)))["roles"]
    assert len(cards) == 14
    for key, card in cards.items():
        example = card["example_hypothesis"]
        assert example["partner"] != key and example["partner"] in roles
        assert all(example[f] for f in ("baseline", "trial", "metric", "stop_if"))
    april = _case(tmp_path, "2026-04")
    doc = tmp_path / "sales.txt"
    doc.write_text("10 signed quotes, 3 wins", encoding="utf-8")
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", april, "--file", doc,
                    "--source-owner", "Sales", "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    topic = ("--topic", "improvement/commercial")
    proposal = ("finance_memory.py", "note", "--case-dir", april, *topic, "--kind", "proposal",
                "--basis", "case_evidence", "--text", "Replay a smaller discount", "--owner", "Sales",
                "--evidence-id", evidence, "--review-on", "2026-05-10", "--next-check", "Compare win rates",
                "--baseline", "Three wins from ten quotes", "--metric", "Contribution per quote")
    assert "error" in _run(*proposal, expected=2)
    assert not _run(*proposal, "--stop-if", "Contribution falls")["execution_authorized"]
    saved = _run("finance_memory.py", "recall", "--case-dir", april, *topic)["history"][0]["event"]
    assert saved["trial"]["metric"] == "Contribution per quote"
    history = ("finance_department.py", "history", "--role", "commercial", "--case-dir")
    assert _run(*history, april)["improvements"]["roles"]["commercial"]["state"] == "await_decision"
    may = _case(tmp_path, "2026-05")
    due = _run(*history, may)["improvements"]["roles"]["commercial"]
    assert due["state"] == "review_due" and due["period"] == "2026-04"
    handoff = _run("finance_operations.py", "next", "--brief", "--case-id", "close-2026-05")["handoff"]
    assert handoff["department_history"]["improvements"]["review_queue"] == ["commercial"]
    assert due["source_status"] == "unchanged" and due["next_check"] == "Compare win rates"
    doc.write_text("updated", encoding="utf-8")
    assert _run(*history, may, "--brief")["improvements"]["by_state"] == {"recheck_source": ["commercial"]}


def test_history_is_only_a_baseline_and_incomplete_checks_yield_to_other_roles(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-05")
    rows = [{**_scope(f"2026-0{i}"), "bank_account_id": "A", "date": f"2026-0{i}-05",
             "movement_id": f"P{i}", "amount": value, "recurring_key": "software"}
            for i, value in enumerate(["-100", "-100", "-100", "-125", "-125"], 1)]
    source = tmp_path / "transactions.json"
    bank = _write(source, rows[:4])
    config = {"inputs": {"bank_statements": bank}, "options": {"positive_means": "inflow"},
              "history_periods": [row["period"] for row in rows[:4]]}
    modules = {"bank_patterns": config, "collections": {"inputs": _collection_inputs(tmp_path, "2026-05")}}
    path = _write(tmp_path / "plan.json", {"modules": modules})
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", path, "--batch-size", "1", "--run-due")
    first = _run(*args)
    assert first["still_due"] == ["bank_patterns"] and first["next_batch"] == ["collections"], first["run"]
    assert _run(*args)["remaining"] == ["bank_patterns"]
    updated = {**config, "inputs": {"bank_statements": _write(tmp_path / "complete.json", rows)}}
    _write(Path(path), {"modules": {**modules, "bank_patterns": updated}})
    result = _run(*args)
    receipt = json.loads(Path(result["run"]["receipt"]).read_text(encoding="utf-8"))
    check = receipt["workstreams"]["bank_patterns"]
    assert check.get("findings") == 0, check
    assert result["remaining"] == []
    _run("finance_department.py", "flag-defect", "--case-dir", case, "--role", "controls",
         "--module", "bank_patterns", "--reason", "Check debit signs in comparison")
    held = _run(*args)["improvements"]
    assert set(held["by_state"]["repair_first"]) == {"controls", "treasury"}
    brief = _run("finance_department.py", "history", "--case-dir", case, "--brief")
    assert brief["improvements"]["by_state"]["repair_first"] == held["by_state"]["repair_first"]
    assert "receivables" in held["review_queue"] and "controls" not in held["review_queue"]


def test_copy_install_loads_cards_independently(tmp_path: Path) -> None:
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", tmp_path)
    skill = tmp_path / "findet"
    script = str(skill / "scripts" / "finance_department.py")
    file = skill / "references" / "role-improvements.json"
    ideas = json.loads(file.read_text(encoding="utf-8"))
    assert len(ideas) == 14
    ideas["treasury"]["metric"] = []
    _write(file, ideas)
    roles = _run(script, "catalog", "--role", "treasury", "--role", "planning")["roles"]
    assert roles["treasury"]["example_hypothesis"] is None
    assert roles["planning"]["example_hypothesis"] == ideas["planning"]


def test_company_intervals_are_selective_and_survive_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    plan = _write(tmp_path / "plan.json", {"modules": {
        "collections": {"inputs": _collection_inputs(tmp_path, period)},
        "profitability": {"inputs": _profitability_inputs(tmp_path, period)},
    }})
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", plan)
    mixed = ("--review-every", "collections=3", "--review-every", "profitability=90")
    preview = _run(*args, *mixed)
    assert preview["days"] is None and "financial health" in preview["interval_guidance"]
    assert _run(*args)["days"] == 30
    assert not _run(*args, *mixed, "--run-due")["remaining"]
    saved = {"collections": 3, "profitability": 90}
    assert _run(*args)["review_days"] == saved
    fast = _run(*args, "--review-every", "collections=1")
    assert fast["review_days"] == {**saved, "collections": 1}
    assert fast["workstreams"]["collections"]["next_due_at"] < _run(*args)["workstreams"]["collections"]["next_due_at"]
    assert _run(*args)["review_days"] == saved
    for bad in [("--days", "7"), ("--review-every", "payroll=5"), ("--review-every", "collections=1")]:
        assert "error" in _run(*args, *mixed, *bad, expected=2)


def test_single_snapshot_keeps_scope_and_bad_topics_separate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import finance_decisions as decisions
    import finance_department as department
    import sqlite3
    from contextlib import AbstractContextManager
    from finmath import sha256_file
    from state_store import FinDetStateStore

    april = _case(tmp_path, "2026-04")
    may = _case(tmp_path, "2026-05")
    current = decisions.FinanceDecisions(april)
    future = decisions.FinanceDecisions(may)
    doc = tmp_path / "sales.txt"
    doc.write_text("April", encoding="utf-8")
    event = {"kind": "lesson", "text": "Review", "evidence": [{"source_file": str(doc), "sha256": sha256_file(doc)}]}
    for key in ("commercial", "controls", "planning"):
        current.store.remember(current.company, current.case_id, current.scope, "improvement/" + key, event)
    future.store.remember(future.company, future.case_id, future.scope, "improvement/commercial", {"kind": "proposal"})
    with current.store._connect() as conn:
        conn.execute("UPDATE finance_history SET event_json='invalid' WHERE topic='improvement/planning'")
    assert not current.store.latest_topics("different", current.scope, ["improvement/controls"])
    assert not current.store.latest_topics(current.company, {**current.scope, "currency": "USD"}, ["improvement/controls"])
    calls: list[str] = []
    connect = FinDetStateStore._connect

    def counted_connect(store: FinDetStateStore) -> AbstractContextManager[sqlite3.Connection]:
        calls.append("read")
        return connect(store)

    def counted_hash(path: Path) -> str:
        calls.append("hash")
        return sha256_file(path)

    monkeypatch.setattr(FinDetStateStore, "_connect", counted_connect)
    monkeypatch.setattr(decisions, "sha256_file", counted_hash)

    def inspect() -> dict[str, list[str]]:
        history = department.department_history(april, current.company, current.scope, brief=False)
        states: dict[str, list[str]] = history["improvements"]["by_state"]
        return states

    groups = inspect()
    assert calls == ["read", "hash"]
    assert groups["memory_unavailable"] == ["planning"]
    assert set(groups["reviewed"]) == {"commercial", "controls"}
    doc.write_text("updated", encoding="utf-8")
    assert set(inspect()["recheck_source"]) == {"commercial", "controls"}
