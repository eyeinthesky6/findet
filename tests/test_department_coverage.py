"""Exercise cross-session coverage through the installed entry point and real case receipts."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from test_finance_close import _case, _collection_inputs, _profitability_inputs, _run, _scope, _write

if TYPE_CHECKING:
    import pytest


def test_review_and_resume_with_suspicious_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    scope = _scope("2026-04")
    inflows = _write(tmp_path / "in.json", [
        {**scope, "inflow_id": "I1", "date": "2026-04-10", "amount": "1500000", "party_name": "Customer"},
        {**scope, "inflow_id": "I2", "date": "2026-04-20", "amount": "700000", "party_name": "Client",
         "record_type": "reversal"}])
    rows = [{**scope, "payment_id": "P1", "date": "2026-04-11", "amount": "1480000", "vendor_name": "Vendor A"},
            {**scope, "payment_id": "P2", "date": "2026-04-21", "amount": "695000", "vendor_name": "Vendor B"}]
    payments = _write(tmp_path / "out.json", rows)
    modules = {"forensics": {"inputs": {"inflows": inflows, "payments": payments}},
               "inventory": {"not_applicable": "Services only"},
               "payroll": {"inputs": {"payroll_register": str(tmp_path / "missing.csv")}}}
    plan = _write(tmp_path / "plan.json", {"modules": modules})
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", plan)
    journal = case / "investigation-log.jsonl"
    before = journal.read_bytes()
    preview = _run(*args)
    assert journal.read_bytes() == before
    assert len(preview["roles"]) == 14
    assert preview["roles"]["controls"]["due"] == ["forensics"]
    assert preview["roles"]["controller"]["not_applicable"] == ["inventory"]
    assert preview["roles"]["payroll"]["gaps"] == ["payroll"]
    assert preview["run_modules"] == ["forensics"]
    run = _run(*args, "--days", "7", "--run-due")["run"]
    receipt = json.loads(Path(run["receipt"]).read_text(encoding="utf-8"))
    module = receipt["workstreams"]["forensics"]
    assert module["status"] in {"checked", "needs_review"}, module
    check = Path(module["receipt"]["path"])
    findings = json.loads(check.read_text(encoding="utf-8"))["findings"]
    assert sum(f["kind"] == "pass_through_layering_siphoning" for f in findings) == 1, findings
    saved = journal.read_bytes()
    resumed = _run(*args, "--run-due")
    assert "run" not in resumed and saved == journal.read_bytes()
    assert resumed["roles"]["controls"]["follow_up"] == ["forensics"]
    assert resumed["workstreams"]["forensics"]["receipt"] == run["receipt"]
    assert resumed["review_days"]["forensics"] == 7
    history = ("finance_department.py", "history", "--case-dir", case, "--role", "controls")
    detail = _run(*history)["roles"]["controls"]
    checked = detail["checks"]["forensics"]
    assert checked["state"] == "follow_up" and checked["review_days"] == 7
    assert detail["checks"]["procurement"]["state"] == "never_run"
    assert datetime.fromisoformat(detail["next_due_at"].replace("Z", "+00:00")) == (
        datetime.fromisoformat(detail["last_checked_at"].replace("Z", "+00:00")) + timedelta(days=7))
    handoff = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert handoff["department_history"]["roles"]["controls"]["last_checked_at"] == checked["last_checked_at"]
    assert "payroll" in handoff["department_history"]["without_completed_checks"]
    assert saved == journal.read_bytes()
    _write(Path(payments), rows[:1])
    assert _run(*args)["workstreams"]["forensics"]["state"] == "changed"
    _write(Path(payments), rows)
    entries = [json.loads(line) for line in saved.splitlines()]
    for entry in entries:
        if entry.get("tool") == "finance_department.py":
            entry["timestamp"] = "2020-01-01T00:00:00Z"
    journal.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    assert _run(*args)["workstreams"]["forensics"]["state"] == "overdue"
    assert _run(*history)["roles"]["controls"]["attention"]["forensics"] == "overdue"
    journal.write_bytes(saved)
    check.write_text("{}", encoding="utf-8")
    assert _run(*args)["workstreams"]["forensics"]["state"] == "unverified"
    Path(run["receipt"]).write_text("{}", encoding="utf-8")
    assert _run(*args)["run_modules"] == ["forensics"]
    invalid = _run(*history)["roles"]["controls"]
    assert invalid["last_checked_at"] is None and invalid["attention"]["forensics"] == "unverified"


def test_installed_coverage_shares_checks_without_implying_role_signoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "skills"
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    script = str(target / "findet" / "scripts" / "finance_department.py")
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    args = ("--case-dir", case, "--plan", tmp_path / "plan.json")
    _write(tmp_path / "plan.json", {"modules": {"profitability": {"inputs": _profitability_inputs(tmp_path, "2026-04")}}})
    _run(script, "run", *args, "--role", "planning", "--module", "profitability")
    scan = _run(script, "coverage", *args, "--run-due")
    assert "due" not in scan["roles"]["planning"]
    assert scan["roles"]["analytics"]["due"] == ["profitability"]
    assert scan["run_modules"] == ["profitability"]
    receipt = json.loads(Path(scan["run"]["receipt"]).read_text(encoding="utf-8"))
    assert len({r["owner_review"]["pattern_test"] for r in receipt["roles"].values()}) >= 4
    assert _run(script, "coverage", *args, "--run-due")["run_modules"] == []
    _run(script, "run", *args, "--role", "planning", "--module", "profitability")
    assert _run(script, "coverage", *args)["run_modules"] == []
    _run(script, "run", "--case-dir", case, "--role", "planning", "--module", "profitability")
    history = _run(script, "history", "--case-dir", case)["roles"]
    prior = history["planning"]["checks"]["profitability"]
    assert prior["state"] == "incomplete" and prior["last_checked_at"] <= prior["attempted_at"]
    assert prior["last_checked_receipt"] != prior["receipt"]
    assert history["analytics"]["checks"]["profitability"]["receipt"] == scan["run"]["receipt"]
    _case(tmp_path, "2026-05")
    may = _run("finance_operations.py", "next", "--brief", "--case-id", "close-2026-05")["handoff"]["department_history"]
    assert may["period"] == "2026-05" and "planning" in may["without_completed_checks"]
    assert may["previous_case"]["period"] == "2026-04"
    assert may["previous_case"]["last_checked_at"]["planning"] == prior["last_checked_at"]
    april = _run("finance_operations.py", "next", "--brief", "--case-id", "close-2026-04")["handoff"]["department_history"]
    assert "previous_case" not in april
    assert "error" in _run(script, "coverage", *args, "--days", "0", expected=2)
    _write(tmp_path / "plan.json", {"modules": {}})
    empty = _run(script, "coverage", *args, "--run-due")
    assert empty["run_modules"] == [] and "run" not in empty
    assert "forensics" in empty["roles"]["controls"]["gaps"]


def test_forecast_refreshes_cash_and_suggests_but_does_not_assume_forensic_inputs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    credits = _collection_inputs(tmp_path, period)["bank_credits"]
    cash = {"inputs": {
        "bank_statements": [credits],
        "owned_accounts": _write(tmp_path / "accounts.json", [
            {"entity_id": "IN-MAKER", "bank_account_id": "A", "account_type": "bank"}]),
        "statement_controls": _write(tmp_path / "controls.json", [{
            **_scope(period), "bank_account_id": "A", "statement_file": Path(credits).name,
            "period_from": "2026-04-01", "period_through": "2026-04-30",
            "opening_balance": "1000", "closing_balance": "1250",
        }]),
    }, "options": {"positive_means": "inflow"}}
    plan = tmp_path / "plan.json"
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", plan)
    vendors = _write(tmp_path / "vendors.json", [{**_scope(period), "vendor_id": "V", "vendor_name": "Supplier"}])
    _write(plan, {"modules": {"vendor_controls": {"inputs": {"vendors": vendors}}}})
    preview = _run(*args)
    assert preview["run_modules"] == ["vendor_controls"]
    assert preview["workstreams"]["forensics"]["confirm_inputs_from"] == ["vendor_controls.vendors"]
    forecast = {"options": {"min_cash_buffer": "1000"}}
    _write(plan, {"modules": {"cash": cash, "forecast": forecast}})
    first = _run(*args, "--run-due")
    assert first["run_modules"] == ["cash", "forecast"]
    assert _run(*args)["run_modules"] == []
    forecast["options"]["min_cash_buffer"] = "1200"
    _write(plan, {"modules": {"cash": cash, "forecast": forecast}})
    again = _run(*args)
    assert again["workstreams"]["forecast"]["state"] == "changed"
    assert again["run_modules"] == ["cash", "forecast"]
    _write(plan, {"modules": {"payroll": {"inputs": {"payroll_register": str(tmp_path.parent / "outside.csv")}}}})
    blocked = _run(*args, "--run-due")
    assert "run" not in blocked and blocked["workstreams"]["payroll"]["state"] == "error"
