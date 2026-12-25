"""What a department run records, offers next, leaves out and says about months, overdrafts and unclosed profit."""
from __future__ import annotations

import csv
import json
import shlex
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest
from test_finance_close import SCRIPTS, _case, _profitability_inputs, _run, _scope, _write

sys.path.insert(0, str(SCRIPTS))

from cfo_brief import build_cfo_brief  # noqa: E402
from checks.bank_register import check_bank_register, forecast_movements  # noqa: E402
from checks.controller import check_controller_audit  # noqa: E402
from checks.process_gaps import check_process_gaps  # noqa: E402
from finance_close import _month_list  # noqa: E402
from finance_review import in_words  # noqa: E402

GSTIN = "29AABCT1332L1ZT"


@pytest.fixture
def case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    return _case(tmp_path, "2026-04")


def _department(case: Path, plan: dict[str, Any] | None, *flags: str, command: str = "run") -> dict[str, Any]:
    supplied = ("--plan", _write(case.parent / "plan.json", plan)) if plan is not None else ()
    return _run("finance_department.py", command, "--case-dir", case, *supplied, *flags)


def _journal(case: Path) -> dict[str, Any]:
    rows = [json.loads(line) for line in (case / "investigation-log.jsonl").read_text(encoding="utf-8").splitlines()]
    entry = next(row for row in reversed(rows) if row.get("tool") == "finance_department.py")
    assert isinstance(entry, dict)
    return entry


def _table(path: Path, rows: list[dict[str, Any]]) -> str:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def _payments(period: str = "2026-04") -> list[dict[str, Any]]:
    return [{**_scope(period), "payment_id": key, "date": f"{period}-{day}", "vendor_id": "V1", "vendor_name": "Sun Print",
             "invoice_no": "SP-375", "amount": "66198"} for key, day in (("P1", "03"), ("P2", "19"))]


# --- the journal line and the next command

def test_only_departments_with_a_result_count_as_run(case: Path) -> None:
    _department(case, {"modules": {"profitability": {"inputs": _profitability_inputs(case.parent, "2026-04")}}},
                "--role", "analytics", "--role", "payroll")
    entry = _journal(case)
    assert list(entry["roles"]) == ["analytics", "payroll"]
    assert entry["roles_run"] == ["analytics"]
    assert entry["check_status"]["profitability"] == "checked" and entry["check_status"]["payroll"] == "waiting_for_evidence"
    assert "payroll" in entry["workstreams"]


def test_mapped_payments_bring_the_command_that_checks_them(case: Path) -> None:
    _table(case / "working" / "paid.csv", _payments("2026-03") + _payments("2026-04")[:1])
    result = _department(case, None, "--module", "supplier_payments", "--role", "payables")
    step = next(item for item in result["run_next"] if item["check"] == "duplicate_payments")
    assert "duplicate_payments" in result["roles"]["payables"]["available_on_demand"]
    command = [sys.executable, "-B", "-X", "utf8", *shlex.split(step["command"])[1:]]
    found = json.loads(subprocess.run(command, capture_output=True, encoding="utf-8", check=True).stdout)
    assert found["findings"]
    again = _department(case, None, "--module", "supplier_payments", "--role", "payables")
    assert "duplicate_payments" not in [item["check"] for item in again.get("run_next", [])]


def test_a_plan_entry_left_out_of_the_run_is_offered_by_name(case: Path) -> None:
    paid = _write(case.parent / "paid.json", _payments())
    plan = {"modules": {"duplicate_payments": {"inputs": {"input": paid}}}}
    result = _department(case, plan, "--module", "supplier_payments", "--role", "payables", command="plan")
    step = next(item for item in result["run_next"] if item["check"] == "duplicate_payments")
    assert step["command"].endswith("--module duplicate_payments") and "finance_department.py" in step["command"]


def test_no_mapped_records_means_no_next_command(case: Path) -> None:
    _table(case / "working" / "stock.csv", [{"item": "A", "date": "2026-04-01", "amount": "3"}])
    assert "run_next" not in _department(case, None, "--module", "supplier_payments", "--role", "payables", command="plan")


# --- inputs and months

def test_supplier_controls_take_the_bank_change_log(case: Path) -> None:
    scope = _scope("2026-04")
    vendor = {**scope, "vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": "222"}
    change = {**scope, "vendor_id": "V1", "field": "bank_account", "old_value": "111", "new_value": "222",
              "change_date": "2026-04-02", "approved_by": "Owner", "approval_status": "approved"}
    files = {"vendors": _write(case.parent / "v.json", [vendor]), "vendor_changes": _write(case.parent / "c.json", [change])}
    result = _department(case, {"modules": {"vendor_controls": {"inputs": files}}}, "--module", "vendor_controls")
    assert result["workstreams"]["vendor_controls"]["status"] in {"checked", "needs_review"}


def _portal(path: Path, month: str) -> str:
    invoice = {"inum": "A1", "dt": "03-04-2026", "val": 118, "items": [{"num": 1, "rt": 18, "txval": 100, "cgst": 9, "sgst": 9}]}
    return _write(path, {"data": {"gstin": GSTIN, "rtnprd": month, "docdata": {"b2b": [
        {"ctin": "27AAPFU0939F1ZV", "trdnm": "Supplier", "inv": [invoice]}]}}})


def test_the_portal_return_is_its_own_scope(case: Path) -> None:
    books = _write(case.parent / "books.json", [{**_scope("2026-04"), "registration_id": GSTIN, "supplier_gstin": "27AAPFU0939F1ZV",
                                                 "invoice_no": "A1", "date": "2026-04-03", "taxable_value": "100", "cgst": "9", "sgst": "9"}])

    def run(month: str) -> dict[str, Any]:
        config = {"inputs": {"books": books, "gstr2b": _portal(case.parent / f"2b-{month}.json", month)}, "registration_id": GSTIN}
        module: dict[str, Any] = _department(case, {"modules": {"purchase_gst": config}}, "--module", "purchase_gst")["workstreams"]["purchase_gst"]
        return module

    assert run("042026")["status"] in {"checked", "needs_review"}
    other = run("032026")
    assert other["status"] == "error" and "for 2026-03" in other["reason"]


def test_supplier_tax_can_be_checked_from_the_register_and_its_payments(case: Path) -> None:
    scope = {**_scope("2026-04"), "registration_id": "BLRA12345B"}
    register = _write(case.parent / "tds.json", [{**scope, "date": "2026-04-10", "vendor_name": "Rent", "tds_section": "194I",
                                                  "base_amount": "60000", "tds_amount": "6000"}])
    paid = _write(case.parent / "paid.json", [{**scope, "deduction_date": "2026-04-10", "deposit_date": "2026-05-20", "amount": "6000"}])

    def run(inputs: dict[str, str]) -> dict[str, Any]:
        module: dict[str, Any] = _department(case, {"modules": {"tds": {"inputs": inputs, "registration_id": "BLRA12345B"}}},
                                             "--module", "tds")["workstreams"]["tds"]
        return module

    checked = run({"books_tds": register, "tds_challans": paid})
    assert checked["findings"] and any(gap["kind"] == "tds_customer_credits_not_compared" for gap in checked["coverage"])
    assert run({"books_tds": register}) == {"status": "waiting_for_evidence", "any_of": ["portal_26as", "tds_challans"]}


def test_an_empty_month_names_the_months_the_file_holds(case: Path) -> None:
    rows = [row for period in ("2026-01", "2026-02") for row in _payments(period)]

    def run(records: list[dict[str, Any]]) -> dict[str, Any]:
        module: dict[str, Any] = _department(case, {"modules": {"duplicate_payments": {"inputs": {
            "input": _write(case.parent / "paid.json", records)}}}}, "--module", "duplicate_payments")["workstreams"]["duplicate_payments"]
        return module

    assert "It holds 2026-01 to 2026-02." in run(rows)["next_check"]
    assert "It holds" not in run([*rows, *_payments()]).get("next_check", "")
    assert _month_list(["2025-12", "2026-01", "2026-03"]) == "2025-12 to 2026-01, 2026-03"


def test_new_checks_run_only_when_their_records_are_supplied(case: Path) -> None:
    scope = _scope("2026-04")
    sale = {**scope, "location_id": "S1", "event_id": "E1", "event_type": "sale", "date": "2026-04-05", "amount": "900"}
    plan = {"modules": {
        "register": {"inputs": {"pos_events": _write(case.parent / "till.json", [sale]),
                                "settlements": _write(case.parent / "banked.json", [{**sale, "amount": "700"}])}},
        "discrepancies": {"inputs": {
            "invoice_lines": _write(case.parent / "lines.json", [{**scope, "invoice_id": "B1", "item_code": "W", "po_id": "O1", "vendor_id": "V1",
                                                                  "qty": "10", "unit_price": "28", "line_total": "280"}]),
            "po_lines": _write(case.parent / "order.json", [{**scope, "po_id": "O1", "item_code": "W", "vendor_id": "V1", "qty": "10", "unit_price": "27"}])}},
        "completeness": {"inputs": {"payments": _write(case.parent / "paid.json", _payments())}},
    }}
    ran = _department(case, plan, "--role", "controls")["workstreams"]
    assert ran["register"]["findings"] and ran["discrepancies"]["findings"]
    assert ran["completeness"]["status"] in {"checked", "needs_review"}
    without = _department(case, None, "--role", "receivables", command="plan")
    assert "register" not in without["workstreams"] and "register" in without["roles"]["receivables"]["available_on_demand"]


# --- one bad source reference

def _budget(case: Path, row: int) -> dict[str, Any]:
    scope = _scope("2026-04")
    source = case.parent / "ledger.csv"
    source.write_text("category,amount\nTravel,900\n", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--period", "2026-04", "--source-owner", "Finance",
         "--independence", "internal_accounting", "--description", "Ledger")
    line = {**scope, "category": "Travel", "account_type": "expense", "source_file": "ledger.csv"}
    return {"budget": {"inputs": {"budget": _write(case.parent / "budget.json", [{**line, "amount": "100", "source_row": 2}]),
                                  "actual": _write(case.parent / "actual.json", [{**line, "amount": "900", "source_row": row}])}}}


@pytest.mark.parametrize("row,status", [(99, "reviewed_in_part"), (2, "reviewed")])
def test_one_bad_reference_holds_back_only_its_own_check(case: Path, row: int, status: str) -> None:
    modules = {**_budget(case, row), "profitability": {"inputs": _profitability_inputs(case.parent, "2026-04")}}
    result = _department(case, {"modules": modules}, "--role", "analytics")
    assert result["report"]["status"] == status, result["report"]["review"]["errors"]
    budget, profit = result["workstreams"]["budget"], result["workstreams"]["profitability"]
    pack = Path(result["management_pack"]).read_text(encoding="utf-8")
    assert "Operating profit" in pack and profit["answer"] in pack.replace("&#x27;", "'")
    if status == "reviewed":
        assert "answer" in budget and "Left out" not in pack
        return
    finding = result["report"]["withheld"][0]["finding_id"]
    assert budget["withheld"] == [finding] and "answer" not in budget
    assert finding in pack and "800.00" not in pack
    later = _department(case, {"modules": {"profitability": modules["profitability"]}}, "--module", "profitability")
    assert later["report"]["status"] == "reviewed_in_part" and later["workstreams"]["profitability"]["answer"]


# --- overdraft accounts

def _register(kind: str, limit: str | None, closing: str = "-300") -> dict[str, Any]:
    scope = {"entity_id": "E", "currency": "USD"}
    rows: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []
    for account, opening, end in (("MAIN", "100", "150"), ("LINE", "-250", closing)):
        rows.append({**scope, "bank_account_id": account, "movement_id": f"M-{account}", "date": "2026-04-10",
                     "amount": str(Decimal(end) - Decimal(opening)), "_source_file": f"{account}.csv", "_source_row": 2})
        controls.append({**scope, "bank_account_id": account, "statement_file": f"{account}.csv", "period_from": "2026-04-01",
                         "period_through": "2026-04-30", "opening_balance": opening, "closing_balance": end, "posting_count": "1"})
    owners: list[dict[str, Any]] = [{**scope, "bank_account_id": "MAIN", "account_type": "bank"},
                                    {**scope, "bank_account_id": "LINE", "account_type": kind, "credit_limit": limit}]
    return check_bank_register(rows, owners, controls, as_of=date(2026, 4, 30), positive_means="inflow")


def _brief(register: dict[str, Any]) -> dict[str, Any]:
    return build_cfo_brief(company_id="C", entity="E", period="2026-04", currency="USD",
                           bank_register=(register, {"path": "cash.json", "sha256": "x"}))


@pytest.mark.parametrize("kind", ["overdraft", "Cash credit"])
def test_an_overdraft_is_borrowing_with_a_limit_not_negative_cash(kind: str) -> None:
    result = _register(kind, "1000")
    summary = result["cash_register_review"]
    assert not result["coverage_limitations"]
    assert summary["bank_closing_by_currency"] == {"USD": "150.00"}
    assert (summary["credit_lines"][0]["amount_owed"], summary["credit_lines"][0]["unused_limit"]) == ("300.00", "700.00")
    assert len(forecast_movements(result)) == 2
    brief = _brief(result)
    assert not any("shortfall" in action["title"] for action in brief["actions"])
    assert "not counted as cash: LINE owes USD 300.00 and has USD 700.00" in brief["markdown"]


def test_an_overdraft_above_or_without_a_limit_says_so() -> None:
    over = _brief(_register("overdraft", "200"))["actions"][0]
    assert "above its overdraft limit" in over["title"] and over["impact"] == "100.00"
    assert "limit was not supplied" in _brief(_register("overdraft", None))["markdown"]


def test_an_ordinary_account_below_zero_is_still_a_shortfall() -> None:
    result = _register("bank", None)
    assert result["cash_register_review"]["bank_closing_by_currency"] == {"USD": "-150.00"}
    action = _brief(result)["actions"][0]
    assert "cash shortfall" in action["title"] and "If LINE is an overdraft" in action["action"]


# --- the year's profit and the balance sheet

def _account(name: str, kind: str, debit: str = "0", credit: str = "0") -> dict[str, Any]:
    return {"account_name": name, "account_type": kind, "debit": debit, "credit": credit, "_source_file": "tb.csv", "_source_row": 2}


def _balance(assets: str, *, with_profit: bool = True) -> dict[str, Any]:
    sheet = [_account("Plant", "asset", debit=assets), _account("Share Capital", "equity", credit="1000")]
    pnl = [_account("Sales", "revenue", credit="500"), _account("Rent", "expense", debit="200")]
    return check_controller_audit([*sheet, *(pnl if with_profit else [])], pnl_rows=pnl if with_profit else None,
                                  balance_sheet_rows=sheet, default_currency="USD")


def test_profit_not_yet_moved_to_equity_is_not_an_imbalance() -> None:
    result = _balance("1300")
    assert "balance_sheet_out_of_balance" not in {row["kind"] for row in result["findings"]}
    assert "current_year_profit_not_closed" in {row["kind"] for row in result["lookalikes_filtered"]}


def test_a_real_balance_sheet_difference_is_still_reported() -> None:
    finding = next(row for row in _balance("1340")["findings"] if row["kind"] == "balance_sheet_out_of_balance")
    assert finding["excess_amount"] == "40.00" and finding["status"] == "verified_discrepancy"
    unknown = next(row for row in _balance("1300", with_profit=False)["findings"] if row["kind"] == "balance_sheet_out_of_balance")
    assert unknown["status"] == "unexplained_anomaly" and "No profit and loss was supplied" in unknown["calculation"]


# --- documents from an earlier month

def _gap_kinds(document_period: str) -> set[str]:
    base = {"vendor_id": "V1", "currency": "USD", "period": document_period}
    day = f"{document_period}-05"
    result = check_process_gaps(
        payments=[{"payment_id": "P1", "invoice_ref": "B1", "vendor_id": "V1", "currency": "USD", "period": "2026-04",
                   "date": "2026-04-20", "amount": "500", "released_by": "Ann"}],
        invoices=[{**base, "invoice_id": "B1", "po_id": "O1", "amount": "500"}],
        purchase_orders=[{**base, "po_id": "O1", "amount": "500"}],
        receipts=[{**base, "po_id": "O1", "grn_id": "G1", "accepted_by": "Bo"}],
        approvals=[{**base, "invoice_id": "B1", "approved_by": "Cy", "approved_date": day}])
    return {row["kind"] for row in result["findings"]}


def test_paying_an_earlier_months_bill_is_not_a_control_gap() -> None:
    assert _gap_kinds("2026-02") == set() == _gap_kinds("2026-04")
    # The same numbers on a later month's documents cannot support this payment.
    assert _gap_kinds("2026-05") == {"process_gap_missing_independent_receipt", "process_gap_unapproved_disbursement"}


# --- plain words

def test_saved_leads_read_as_sentences() -> None:
    lead = in_words({"workstream": "payroll", "status": "needs_review", "findings": 2, "coverage": [{"kind": "x", "detail": "Get the bank export."}]})
    assert lead == "Payroll needs a review, 2 flagged. Get the bank export."
    assert in_words({"signal": {"group_by": "store", "repeated_rows": 3}, "query": {"sum": ["x"]}}) == "Group by: store. Repeated rows: 3"
    assert in_words("USD 50 compared with USD 52") == "USD 50 compared with USD 52"
    assert not set("{}[]") & set(in_words({"workstream": "tds", "status": "waiting_for_evidence", "any_of": ["books_tds"]}))
