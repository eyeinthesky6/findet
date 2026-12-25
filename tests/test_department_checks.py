"""Payroll, receivables, purchasing and marketplace checks: each case that should be raised, and the ordinary one that should not."""

from __future__ import annotations

import csv
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import invoice_match  # noqa: E402
import verify_checks  # noqa: E402
from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.discrepancies import check_amount_qty_rate  # noqa: E402
from checks.duplicates import check_duplicates  # noqa: E402
from checks.fpa_marketplace import check_fpa_and_marketplace  # noqa: E402
from checks.payroll import check_payroll_reconciliation, month_of_source  # noqa: E402
from map_table import _suggest_column_mapping  # noqa: E402

Row = dict[str, Any]


def _rows(source: str, rows: list[Row]) -> list[Row]:
    return [{"currency": "GBP", **row, "_source_file": source, "_source_row": n} for n, row in enumerate(rows, 2)]


def _kinds(result: Row, field: str = "findings") -> list[str]:
    return [item["kind"] for item in result[field]]


def _one(result: Row, kind: str) -> Row:
    found: list[Row] = [item for item in result["findings"] if item["kind"] == kind]
    assert len(found) == 1, _kinds(result)
    return found[0]


def _csv(path: Path, rows: list[Row]) -> str:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


def _run(capsys: Any, *args: str) -> tuple[int, Row]:
    code = verify_checks.main([*args, "--default-currency", "GBP"])
    shown = capsys.readouterr()
    return code, json.loads(shown.out if code == 0 else shown.err)


# 1. Columns that were not recognised

RAW_SUPPLIERS = [{"Supplier": "Alpha Ltd", "Bank A/c No.": "111"}, {"Supplier": "Beta Ltd", "Bank A/c No.": "111"}]


@pytest.mark.parametrize("command, option, rows, missing", [
    ("vendors", "--vendors", RAW_SUPPLIERS, ["vendor_name", "bank_account"]),
    ("forensics", "--vendors", RAW_SUPPLIERS, ["vendor_name", "bank_account"]),
    ("forensics", "--employees", [{"Emp Code": "1", "Bank A/c No.": "9"}], ["employee_id", "bank_account"]),
    ("forensics", "--journals", [{"Vch": "1", "Head": "Rent", "Value Date": "2026-04-01"}], ["account", "debit", "date"]),
])
def test_an_empty_result_names_the_columns_it_could_not_read(
    tmp_path: Path, capsys: Any, command: str, option: str, rows: list[Row], missing: list[str],
) -> None:
    code, result = _run(capsys, command, option, _csv(tmp_path / "raw.csv", rows))
    assert code == 0 and result["findings"] == []
    gap = next(item for item in result["coverage_limitations"] if item["kind"] == "columns_not_recognised")
    assert gap["missing_columns"] == missing
    assert gap["headers_seen"] == list(rows[0])
    assert "map_table.py" in gap["map_command"] and "raw.csv" in gap["map_command"]
    assert "does not mean it is clear" in gap["detail"]
    if "bank_account" in missing:
        assert gap["likely_columns"]["bank_account"] == "Bank A/c No."


@pytest.mark.parametrize("command, option", [("duplicates", "--input"), ("completeness", "--payments")])
def test_a_missing_amount_names_the_column_to_map(tmp_path: Path, capsys: Any, command: str, option: str) -> None:
    source = _csv(tmp_path / "raw.csv", [{"Payee": "Alpha", "Net Amount": "10", "payment_id": f"P-{n}", "date": "2026-04-01"} for n in range(3)])
    code, result = _run(capsys, command, option, source)
    text = result["error"] if code else next(c["detail"] for c in result["coverage_limitations"] if c["kind"] == "columns_not_recognised")
    assert "amount" in text and "Net Amount" in text and "map_table.py" in text
    assert code == (2 if command == "duplicates" else 0)


def test_completeness_that_stops_on_amount_names_the_column(tmp_path: Path, capsys: Any) -> None:
    source = _csv(tmp_path / "raw.csv", [{"invoice_no": "1", "Total Amount": "10", "date": "2026-04-01"}])
    code, result = _run(capsys, "completeness", "--invoices", source, "--approval-threshold", "100")
    assert code == 2 and "Total Amount" in result["error"] and "map_table.py" in result["error"]


def test_mapped_files_raise_no_column_warning(tmp_path: Path, capsys: Any) -> None:
    source = _csv(tmp_path / "ok.csv", [{"vendor_name": "Alpha", "bank_account": "111"}, {"vendor_name": "Beta", "bank_account": ""}])
    code, result = _run(capsys, "vendors", "--vendors", source)
    assert code == 0 and "columns_not_recognised" not in _kinds(result, "coverage_limitations")


# 2. Headings

@pytest.mark.parametrize("headers, expected", [
    (["Emp Code", "Employee Name", "Bank A/c No.", "Net Payable", "Gross Salary", "Date of Leaving", "Approved By"],
     ["employee_id", "employee_name", "bank_account", "net_pay", "gross_pay", "exit_date", "approved_by"]),
    (["Staff No", "Name", "Account Number", "Net Pay (£)", "Gross Pay", "Leaving Date", "Authorised By"],
     ["employee_id", "employee_name", "bank_account", "net_pay", "gross_pay", "exit_date", "approved_by"]),
    (["Personalnummer", "Mitarbeiter Name", "IBAN", "Nettolohn", "Bruttolohn", "Austrittsdatum"],
     ["employee_id", "employee_name", "bank_account", "net_pay", "gross_pay", "exit_date"]),
    (["Número de empleado", "Nombre del empleado", "Cuenta bancaria", "Salario neto", "Salario bruto", "Fecha de salida"],
     ["employee_id", "employee_name", "bank_account", "net_pay", "gross_pay", "exit_date"]),
    (["EmployeeID", "EmployeeName", "BankAccount", "NetPay", "GrossPay", "LastWorkingDay"],
     ["employee_id", "employee_name", "bank_account", "net_pay", "gross_pay", "exit_date"]),
])
def test_payroll_headings_are_suggested(headers: list[str], expected: list[str]) -> None:
    mapped, _ = _suggest_column_mapping(headers)
    assert {field: mapped.get(field) for field in expected} == dict(zip(expected, headers))


def test_look_alike_headings_are_left_alone() -> None:
    payroll = {"bank_account", "beneficiary_account", "employee_id", "employee_name", "net_pay", "gross_pay", "exit_date", "approved_by"}
    for headers in (["Invoice No", "Date", "Net Payable", "Bank Name", "Account Code", "Approved", "Approval Date"],
                    ["Employee PF No", "Net Pay YTD", "Employee Count", "Leave Date", "Bank Code"],
                    ["Date", "Account No", "Debit", "Credit", "Bank Charges", "Staff Welfare"]):
        assert not payroll & _suggest_column_mapping(headers)[0].keys(), headers


# 3. Payroll against an earlier register

def _person(number: str, gross: str, **extra: str) -> Row:
    return {"employee_id": number, "employee_name": f"Person {number}", "gross_pay": gross, "net_pay": gross, **extra}


def test_payroll_reports_joiners_leavers_decreases_and_fixed_pay_changes() -> None:
    earlier = _rows("april.csv", [_person("1", "1000", basic_pay="800"), _person("2", "2000"), _person("3", "3000", hourly_rate="20")])
    now = _rows("may.csv", [_person("1", "1020", basic_pay="820"), _person("3", "1500", hourly_rate="20"), _person("4", "4000")])
    result = check_payroll_reconciliation(now, prior_payroll=earlier, mom_min_amount=Decimal("100"))
    joined, left = _one(result, "payroll_person_added"), _one(result, "payroll_person_missing")
    assert "Person 4 (4)" in joined["calculation"] and "4000.00" in joined["calculation"] and joined["citations"][0]["file"] == "may.csv"
    assert "Person 2 (2)" in left["calculation"] and "2000.00" in left["calculation"] and left["citations"][0]["file"] == "april.csv"
    raised = _one(result, "payroll_fixed_pay_changed")
    assert "base pay 800.00 before, 820.00 now" in raised["calculation"]
    assert {c["file"] for c in raised["citations"]} == {"april.csv", "may.csv"}
    lower = _one(result, "payroll_pay_decrease")
    assert "3000.00" in lower["calculation"] and "1500.00" in lower["calculation"] and len(lower["citations"]) == 2
    for item in (joined, left, raised, lower):
        assert item["calculation"].startswith("Confirm") and item["status"] == "unexplained_anomaly"


def test_ordinary_payroll_changes_are_not_raised() -> None:
    earlier = _rows("april.csv", [
        _person("1", "1000", basic_pay="900", paid_days="30"), {"employee_name": "Asha Rao", "gross_pay": "1000", "net_pay": "900", "bank_account": "77"}, _person("5", "500")])
    now = _rows("may.csv", [
        # Fifteen unpaid days, overtime below the limit, and a register that now also carries employee numbers.
        _person("1", "1100", basic_pay="465", paid_days="15.5"), {"employee_id": "2", "employee_name": "Asha Rao", "gross_pay": "1000", "net_pay": "900", "bank_account": "77"}])
    result = check_payroll_reconciliation(now, prior_payroll=earlier, mom_min_amount=Decimal("100"),
                                          fnf_settlements=_rows("fnf.csv", [{"employee_id": "5", "fnf_payout": "100"}]))
    assert result["findings"] == []
    assert "leaver_with_final_settlement" in _kinds(result, "lookalikes_filtered")


def test_joiners_are_reported_without_a_stated_amount_limit() -> None:
    result = check_payroll_reconciliation(_rows("may.csv", [_person("1", "1000"), _person("2", "9")]), prior_payroll=_rows("april.csv", [_person("1", "1000")]))
    assert "payroll_person_added" in _kinds(result)
    assert "payroll_variance_threshold_missing" in _kinds(result, "coverage_limitations")


def test_registers_with_nobody_in_common_are_not_read_as_mass_joining() -> None:
    result = check_payroll_reconciliation(_rows("may.csv", [_person("1", "1000")]), prior_payroll=_rows("april.csv", [_person("9", "1000")]))
    assert result["findings"] == [] and "payroll_registers_not_comparable" in _kinds(result, "coverage_limitations")


def test_the_sheet_or_file_name_gives_the_pay_month() -> None:
    names = {"pay.xlsx#Apr 2026": "2026-04", "Salary_May-26.csv": "2026-05", "payroll-2026-05.csv": "2026-05", "payroll 20260531.csv": "2026-05",
             "05-2026 wages.csv": "2026-05", "Payroll 2026.xlsx#June": "Jun", "payroll 2025-26.csv": "", "Apr 2026 to May 2026.csv": "", "register.csv": ""}
    assert {name: month_of_source({"_source_file": name}) for name in names} == names
    two_months = _rows("pay.xlsx#Apr 2026", [_person("1", "1000")]) + _rows("pay.xlsx#May 2026", [_person("1", "1000")])
    assert "repeated_payroll_register_entry" not in _kinds(check_payroll_reconciliation(two_months))
    one_month = _rows("pay.xlsx#Apr 2026", [_person("1", "1000"), _person("1", "1000")])
    assert "repeated_payroll_register_entry" in _kinds(check_payroll_reconciliation(one_month))


# 4. Customer receipts and sales reversed after month end

@pytest.mark.parametrize("field", ["invoice_no", "invoice_number"])
def test_a_receipt_on_another_customers_bill_is_found_by_bill_number(field: str) -> None:
    bills = _rows("bills.csv", [{"invoice_no": "B-1", "customer_name": "Alpha", "amount": "500"}])
    wrong = check_ar_close_controls(ar_invoices=bills, ar_receipts=_rows("r.csv", [{field: "B-1", "customer_name": "Beta", "amount": "500"}]))
    found = _one(wrong, "customer_receipt_lapping")
    assert found["calculation"].startswith("One customer's money was used against another customer's bill") and "lapping" not in found["calculation"]
    right = check_ar_close_controls(ar_invoices=bills, ar_receipts=_rows("r.csv", [{field: "B-1", "customer_name": "Alpha", "amount": "500"}]))
    assert right["findings"] == [] and right["coverage_limitations"] == []


def _credit(sold: str, credited: str, amount: str, *more_bills: Row) -> Row:
    bills = _rows("bills.csv", [{"invoice_no": "B-9", "customer_name": "Alpha", "amount": "1000", "date": sold}, *more_bills])
    return check_ar_close_controls(ar_invoices=bills, ar_credit_notes=_rows(
        "notes.csv", [{"invoice_no": "CN-1", "invoice_ref": "B-9", "customer_name": "Alpha", "amount": amount, "date": credited}]))


def test_a_month_end_sale_cancelled_next_month_is_raised() -> None:
    found = _one(_credit("2026-03-30", "2026-04-12", "-950"), "sale_reversed_after_period_end")
    assert found["excess_amount"] == "950.00" and [c["file"] for c in found["citations"]] == ["bills.csv", "notes.csv"]


@pytest.mark.parametrize("sold, credited, amount", [
    ("2026-03-15", "2026-04-02", "1000"),  # not a month-end sale
    ("2026-03-30", "2026-03-31", "1000"),  # same month
    ("2026-03-30", "2026-04-12", "200"),   # part return
    ("2026-03-30", "2026-05-20", "1000"),  # more than 45 days
])
def test_ordinary_credit_notes_are_not_raised(sold: str, credited: str, amount: str) -> None:
    assert _credit(sold, credited, amount)["findings"] == []


def test_a_bill_issued_again_is_not_a_reversed_sale_and_an_unlinked_note_is_said() -> None:
    again = _credit("2026-03-30", "2026-04-02", "1000", {"invoice_no": "B-10", "customer_name": "Alpha", "amount": "1000", "date": "2026-04-02"})
    assert again["findings"] == [] and _kinds(again, "lookalikes_filtered") == ["cancelled_bill_issued_again"]
    unlinked = check_ar_close_controls(ar_invoices=_rows("b.csv", [{"invoice_no": "B-1", "customer_name": "Alpha", "amount": "5", "date": "2026-03-30"}]),
                                       ar_credit_notes=_rows("n.csv", [{"customer_name": "Alpha", "amount": "5", "date": "2026-04-02"}]))
    assert "credit_note_invoice_unresolved" in _kinds(unlinked, "coverage_limitations")


# 5. One bill number in two styles

def _bills(*bills: tuple[str, str]) -> Row:
    return check_duplicates(_rows("bills.csv", [
        {"record_id": f"R{n}", "vendor_name": "Shore Paper", "invoice_no": ref, "date": day, "amount": "5000"} for n, (ref, day) in enumerate(bills)]))


@pytest.mark.parametrize("second", ["SPP/26-27/0375", "SPP/2026/375", "0375"])
def test_one_running_number_in_two_styles_is_a_strong_possible_duplicate(second: str) -> None:
    found = _one(_bills(("SPP-375", "2026-05-01"), (second, "2026-06-10")), "near_duplicate_invoice_variant")
    assert found["evidence_confidence"] == "high" and found["excess_amount"] == "5000.00" and len(found["citations"]) == 2


@pytest.mark.parametrize("first, second", [
    ("SPP-375", "SPP/26-27/0376"), ("SPP-375", "KLM/26-27/0375"), ("2026/12", "SPP-12"),
])
def test_two_running_numbers_are_two_bills(first: str, second: str) -> None:
    assert _bills((first, "2026-05-01"), (second, "2026-05-12"))["findings"] == []
    assert not [f for f in _bills((first, "2026-05-01"), (second, "2026-05-02"))["findings"] if f["evidence_confidence"] == "high"]


def test_one_number_in_two_years_is_not_a_strong_match() -> None:
    assert _bills(("SPP/25-26/0375", "2026-03-20"), ("SPP/26-27/0375", "2026-05-20"))["findings"] == []


# 6. Money a marketplace is holding

def _payout(settled: str, **holds: str) -> Row:
    return check_fpa_and_marketplace(
        marketplace_orders=_rows("orders.csv", [{"batch_id": "P1", "gmv": "1000", "commission": "100"}]),
        marketplace_settlements=_rows("payout.csv", [{"batch_id": "P1", "net_settlement": settled, **holds}]))


def test_held_money_is_shown_apart_from_unexplained_money() -> None:
    result = _payout("700", chargebacks="50", reserve_held="90")
    found = _one(result, "marketplace_settlement_leakage")
    assert found["excess_amount"] == "60.00" and found["held_expected_later"] == "90.00"
    assert result["marketplace_reserves"][0]["held_expected_later"] == "90.00" and result["marketplace_reserves"][0]["unexplained"] == "60.00"


def test_a_payout_short_only_by_its_reserve_is_not_raised() -> None:
    for sign in ("", "-"):
        result = _payout("830", reserve_held=f"{sign}90", reserve_released="20")
        assert result["findings"] == [] and result["marketplace_reserves"][0]["held_expected_later"] == "90.00"
    plain = _payout("810")
    assert _one(plain, "marketplace_settlement_leakage")["excess_amount"] == "90.00" and "marketplace_reserves" not in plain


# 7. A supplier's price against its own earlier price

def _purchases(*prices: str, **extra: str) -> Row:
    return check_amount_qty_rate(_rows("lines.csv", [
        {"invoice_id": f"I{n}", "vendor_name": "Shore Paper", "item_code": "BOX-1", "unit": "each", "qty": "10", "unit_price": price,
         "line_total": str(Decimal(price) * 10), "date": f"2026-{n:02d}-05", **extra} for n, price in enumerate(prices, 1)]))


def test_a_price_rise_over_the_usual_price_is_raised_once() -> None:
    found = _one(_purchases("100", "100", "101", "100", "115", "115"), "unit_price_rise")
    assert found["usual_unit_price"] == "100.00" and found["new_unit_price"] == "115.00" and found["excess_amount"] == "300.00"
    assert len(found["citations"]) == 6 and "agreed the new price" in found["calculation"]


@pytest.mark.parametrize("prices", [
    ("40", "55", "38", "60", "72"),       # a market price
    ("100", "104", "108", "113", "118"),  # drifts a little each time
    ("100", "100", "100", "115"),         # too few earlier purchases
    ("100", "100", "100", "100", "109"),  # within a tenth
])
def test_ordinary_price_moves_are_not_raised(prices: tuple[str, ...]) -> None:
    assert "unit_price_rise" not in _kinds(_purchases(*prices))


def test_an_agreed_rate_card_decides_instead_of_earlier_prices() -> None:
    lines = _rows("lines.csv", [{"invoice_id": f"I{n}", "vendor_name": "S", "item_code": "B", "qty": "1", "unit_price": p, "line_total": p, "date": f"2026-0{n}-05"}
                                for n, p in enumerate(("100", "100", "100", "100", "120"), 1)])
    cards = _rows("card.csv", [{"vendor_name": "S", "item_code": "B", "unit_price": "120"}])
    assert check_amount_qty_rate(lines, rate_cards=cards)["findings"] == []


# 8. The supplier's own statement

STATEMENT = [
    {"date": "2026-04-01", "description": "Opening balance", "debit": "100"},
    {"date": "2026-04-03", "invoice_no": "SPP/26-27/0375", "debit": "500"},
    {"date": "2026-04-05", "invoice_no": "SPP/26-27/0376", "debit": "200"},
    {"date": "2026-04-08", "invoice_no": "CN-7", "description": "Credit note", "credit": "60"},
    {"date": "2026-04-10", "description": "Payment received", "credit": "500"},
]
BOOKS = [
    {"date": "2026-04-01", "description": "Opening balance", "credit": "100"},
    {"date": "2026-04-03", "invoice_no": "SPP-375", "credit": "500"},
    {"date": "2026-04-09", "description": "Bank payment", "debit": "500"},
]


def test_a_supplier_statement_is_compared_both_ways() -> None:
    books = [*BOOKS, {"date": "2026-04-06", "invoice_no": "SPP-380", "credit": "75"}]
    books[1] = {**books[1], "credit": "540"}
    result = invoice_match.match_supplier_statement(_rows("statement.csv", STATEMENT), _rows("books.csv", books))
    assert _kinds(result) == ["only_on_statement", "credit_not_used", "only_in_books", "different_amount", "balance_difference"]
    assert [f["excess_amount"] for f in result["findings"]] == ["200.00", "60.00", "75.00", "40.00", "25.00"]
    assert result["input_summary"]["not_explained"] == "0.00" and result["input_summary"]["statement_balance"] == "240.00"
    assert {c["file"] for c in _one(result, "different_amount")["citations"]} == {"statement.csv", "books.csv"}


def test_a_statement_that_agrees_raises_nothing() -> None:
    statement = [STATEMENT[0], STATEMENT[1], STATEMENT[4]]
    assert invoice_match.match_supplier_statement(_rows("s.csv", statement), _rows("b.csv", BOOKS))["findings"] == []


def test_a_statement_with_one_signed_amount_column_and_an_open_credit() -> None:
    statement = [{"date": "2026-04-03", "invoice_no": "A1", "type": "Invoice", "amount": "500"},
                 {"date": "2026-04-04", "invoice_no": "C1", "type": "Credit Note", "amount": "50", "open_amount": "50"}]
    books = [{"date": "2026-04-03", "invoice_no": "A1", "record_type": "invoice", "amount": "500", "description": "Goods receipt 7"},
             {"date": "2026-04-04", "invoice_no": "C1", "record_type": "credit_note", "amount": "-50"}]
    assert _kinds(invoice_match.match_supplier_statement(_rows("s.csv", statement), _rows("b.csv", books))) == ["credit_not_used"]


def test_supplier_statement_command(tmp_path: Path, capsys: Any) -> None:
    out = tmp_path / "compared.json"
    args = ["--supplier-statement", _csv(tmp_path / "s.csv", STATEMENT), "--supplier-ledger", _csv(tmp_path / "b.csv", BOOKS), "--default-currency", "GBP"]
    assert invoice_match.main([*args, "--out", str(out)]) == 0
    assert "balance_difference" in _kinds(json.loads(out.read_text(encoding="utf-8")))
    capsys.readouterr()
    two = [{**row, "vendor_name": name} for name in ("Alpha", "Beta") for row in BOOKS]
    with pytest.raises(ValueError, match="--supplier"):
        invoice_match.main([*args[:3], _csv(tmp_path / "two.csv", two), "--default-currency", "GBP"])
    with pytest.raises(SystemExit):
        invoice_match.main(args[:2])


# 9. The bank rate comes from the dated country rules

def test_no_bank_rate_is_assumed(monkeypatch: Any, tmp_path: Path, capsys: Any) -> None:
    seen: list[Any] = []

    def stand_in(**kwargs: Any) -> Row:
        seen.append(kwargs["rbi_bank_rate_pct"])
        return {"check": "x", "parameters": {}, "input_summary": {}, "findings": [], "coverage_limitations": []}

    monkeypatch.setattr("checks.statutory_caro.check_statutory_caro_audit", stand_in)
    source = _csv(tmp_path / "msme.csv", [{"amount": "1"}])
    for extra in ((), ("--rbi-bank-rate-pct", "5.75")):
        assert verify_checks.main(["statutory-audit", "--msme-payables", source, *extra]) == 0
    capsys.readouterr()
    assert seen == [None, Decimal("5.75")]
