"""Real department runs with broken tools, distinct scopes and independent work."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pytest_support import pytest

from test_finance_close import SCRIPTS, _case, _collection_inputs, _run, _scope, _write


def test_unavailable_specialist_does_not_disable_dispatcher() -> None:
    # A clean interpreter prevents earlier imports from hiding the broken dependency.
    result = subprocess.run([sys.executable, "-B", "-c",
        "import sys; sys.modules.update(dict.fromkeys(['checks.forensics','checks.process_gaps',"
        "'checks.supplier_credit','checks.payout_reassessment','checks.vendors','checks.finance_ops'])); "
        "import verify_checks, finance_operations; print('ready')"],
        cwd=SCRIPTS, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("fault", ["crash", "invalid_output"])
def test_bad_check_isolated_and_handed_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import finance_close
    import finance_department
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    files = _collection_inputs(tmp_path, "2026-04")
    scope = _scope("2026-04")
    invoice = _write(tmp_path / "ap.json", [{**scope, "invoice_id": "I1", "vendor_id": "V1", "date": "2026-04-01", "amount": "100"}])
    payment = _write(tmp_path / "pay.json", [{**scope, "payment_id": "P1", "invoice_ref": "I1", "vendor_id": "V1", "date": "2026-04-02", "amount": "100"}])
    plan = _write(tmp_path / "plan.json", {"modules": {
        "supplier_payments": {"inputs": {"invoices": invoice, "payments": payment}},
        "collections": {"inputs": files}}})
    from case_manager import read_check_receipt as original

    def broken(path: str, directory: str, command: str) -> tuple[dict[str, Any], dict[str, str]]:
        if command == "match":
            if fault == "crash":
                raise RuntimeError("private raw row")
            return {}, {"path": path, "sha256": "wrong"}
        return original(path, directory, command)

    monkeypatch.setattr(finance_close, "read_check_receipt", broken)
    close = finance_close.FinanceClose(case, Path(plan))
    result = finance_department.department(close, ["payables", "receivables"],
                                          ["supplier_payments", "collections"], preview=False)
    assert result["workstreams"]["supplier_payments"]["status"] == "error"
    assert result["workstreams"]["collections"]["status"] == "checked"
    assert "supplier_payments" not in close.receipts and "supplier_payments" not in close.completed
    assert "private raw row" not in json.dumps(result)
    assert result["status"] == "open"
    assert result["repair_first"][0]["workstream"] == "supplier_payments"
    assert result["roles"]["payables"]["handover"]["repair_first"]
    assert not result["roles"]["receivables"]["handover"]["repair_first"]
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["department_history"]["repair_first"]


@pytest.mark.parametrize(("country", "currency", "local"), [("US", "USD", "us_statutory"),
    ("UK", "GBP", "uk_statutory"), ("AE", "AED", "uae_statutory")])
def test_local_department_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                   country: str, currency: str, local: str) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = tmp_path / period
    scope = {"entity_id": "Shop", "period": period, "currency": currency, "jurisdiction": country}
    _run("case_manager.py", "init", "--case-dir", case, "--case-id", "shop-04", "--title", "Review",
         "--concern", "Review the month", "--period", period, "--business", "Shop", "--objective", "Review",
         "--authorized-root", tmp_path, "--scope-json", json.dumps(scope), "--department-month",
         "--company-id", "Shop", "--store-dir", tmp_path / "state")
    payments = _write(tmp_path / "payments.json", [{**scope, "payment_id": "P1", "vendor_id": "V1",
                                                      "date": "2026-04-02", "amount": "100"}])
    plan = _write(tmp_path / "plan.json", {"modules": {"forensics": {"inputs": {"payments": payments}},
            "purchase_gst": {"inputs": {"books": payments, "gstr2b": payments}}}})
    scan = _run("finance_department.py", "coverage", "--case-dir", case, "--plan", plan, "--run-due")
    assert scan["run_modules"] == ["forensics"]
    assert scan["workstreams"]["purchase_gst"]["status"] == "error"
    assert scan["workstreams"]["tds"]["state"] == "not_applicable"
    assert scan["workstreams"][local]["state"] == "unmapped"
    assert scan["run"]["workstreams"]["forensics"] in {"checked", "needs_review"}, scan["run"]
    history = _run("finance_operations.py", "next", "--brief")["handoff"]["department_history"]
    assert history["roles"]["controls"]["last_checked_at"]
    registration = "R1"
    field = "mileage" if country == "US" else "vat_books"
    data = _write(tmp_path / "local.json", [{**scope, "registration_id": registration,
        "trip_date": "2026-04-01", "miles": "12", "trip_type": "business", "invoice_id": "V1", "side": "output",
        "vat_number": "GB123456789", "trn": "200123456789012", "net_amount": "1000", "vat_amount": "200"}])
    tax_plan = _write(tmp_path / "tax.json", {"modules": {local: {"registration_id": registration, "inputs": {field: data}}}})
    tax = _run("finance_department.py", "run", "--case-dir", case, "--plan", tax_plan, "--role", "tax")
    assert list(tax["workstreams"]) == [local]
    assert tax["workstreams"][local]["status"] in {"checked", "needs_review"}, tax["workstreams"]


def test_approved_time_refresh_is_selective(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_finance_operations import _approve, _dashboard
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import finance_operations as ops
    from finmath import FinDataError
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    folder = inbox / "2026-04"
    _dashboard(folder, folder.name)
    plan = json.loads((folder / "plan.json").read_text())
    _write(folder / "p.json", [{**_scope(folder.name), "payment_id": "P1", "vendor_id": "V1",
                                "date": "2026-04-02", "amount": "100"}])
    plan["modules"]["forensics"] = {"inputs": {"payments": "p.json"}}
    _write(folder / "plan.json", plan)
    policy, approval = _approve(case, inbox, "--role", "finance-systems", "--role", "controls",
                                "--review-every", "controls=7", "--review-every", "dashboard_review=90")
    assert policy["review_days"]["forensics"] == 7
    _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", approval)
    first = _run("finance_operations.py", "tick")["work"][0]
    assert first["status"] == "advanced", first
    assert _run("finance_operations.py", "tick", "--check-now")["work"] == []
    start = first["review_attempts"]["forensics"]
    monkeypatch.setattr(time, "time", lambda: start + 7 * 86400)
    second = ops.FinanceOperations(tmp_path).tick(check_now=True)["work"][0]
    assert second["due_modules"] == ["forensics"], second
    assert second["receipt"] != first["receipt"]
    assert list(json.loads(Path(second["receipt"]).read_text(encoding="utf-8"))["workstreams"]) == ["forensics"]
    assert ops.FinanceOperations(tmp_path).tick(check_now=True)["work"] == []
    assert second["review_attempts"]["dashboard_review"] == start
    with pytest.raises(FinDataError):
        ops._review_days({"controls": 7}, ["payables"], [], "IN")


def test_reported_defect_is_held_until_targeted_recheck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    plan = _write(tmp_path / "plan.json", {"modules": {"collections": {"inputs": _collection_inputs(tmp_path, "2026-04")}}})
    report = _run("finance_department.py", "flag-defect", "--case-dir", case, "--role", "controls",
                  "--module", "collections", "--reason", "Incorrect allocation on split payment")
    ref = report["repair_first"][0]["ref"]
    history = ("finance_department.py", "history", "--case-dir", case, "--role", "receivables")
    assert _run(*history)["repair_first"][0]["reported_by"] == "controls"
    scan = _run("finance_department.py", "coverage", "--case-dir", case, "--plan", plan, "--run-due")
    assert "run" not in scan and scan["repair_first"] == ["collections"]
    run = ("finance_department.py", "run", "--case-dir", case, "--plan", plan, "--module", "collections")
    assert _run(*run)["workstreams"]["collections"]["status"] == "error"
    _run(*run, "--repair-ref", "wrong", expected=2)
    verified = _run(*run, "--repair-ref", ref)
    assert verified["verified_repair"] == ref, verified
    assert _run(*history)["repair_first"] == []
    Path(verified["workstreams"]["collections"]["receipt"]["path"]).write_text("{}", encoding="utf-8")
    assert _run(*history)["repair_first"][0]["ref"] == ref


def test_broken_decision_or_role_does_not_cancel_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_finance_close import _profitability_inputs
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import finance_close
    import finance_department
    from finance_decisions import FinanceDecisions
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    plan = _write(tmp_path / "plan.json", {"modules": {
        "collections": {"inputs": _collection_inputs(tmp_path, "2026-04")},
        "profitability": {"inputs": _profitability_inputs(tmp_path, "2026-04")}}})
    from case_manager import read_json as original

    def broken(path: Path) -> Any:
        data = original(path)
        if path.name == "role-questions.json":
            data["planning"] = {}
        return data

    def fail(*args: Any) -> None:
        raise RuntimeError("private row")

    monkeypatch.setattr(finance_department, "read_json", broken)
    monkeypatch.setattr(FinanceDecisions, "propose_profitability_reviews", fail)
    result = finance_department.department(finance_close.FinanceClose(case, Path(plan)), ["planning", "receivables"],
                                           ["collections", "profitability"], preview=False)
    assert "decision_profitability" in result["task_errors"]
    assert result["roles"]["planning"]["handover"]["repair_first"]
    assert result["roles"]["receivables"]["owner_review"]
    assert result["workstreams"]["collections"]["status"] == "checked"
    assert "private row" not in json.dumps(result)
    assert result["status"] == "open"


def test_optional_presets_cannot_disable_unrelated_commands() -> None:
    result = subprocess.run([sys.executable, "-B", "-c",
        "import case_manager; case_manager.read_json = lambda path: None; "
        "import finance_operations, finance_department; assert not finance_department.OBJECTIVES"],
        cwd=SCRIPTS, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
