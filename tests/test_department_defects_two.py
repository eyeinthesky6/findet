"""Defects found in the department trial. Each has the case that should be raised and the ordinary one that should not."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import case_manager  # noqa: E402
import extract_optional  # noqa: E402
import incidents  # noqa: E402
import pdf_access  # noqa: E402
import triage  # noqa: E402
import verify_checks  # noqa: E402
from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.forensics import check_forensic_red_flags  # noqa: E402
from checks.payroll import check_payroll_reconciliation  # noqa: E402
from checks.tax_crossfile import check_tax_crossfile_reconciliation  # noqa: E402
from checks.vendors import check_vendor_beneficiaries  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402
from test_pdf_batch_and_install import _build_minimal_pdf  # noqa: E402

Row = dict[str, Any]


def _rows(source: str, *rows: Row, currency: str = "GBP") -> list[Row]:
    return [{"currency": currency, **row, "_source_file": source, "_source_row": n} for n, row in enumerate(rows, 2)]


def _of(result: Row, kind: str, field: str = "findings") -> list[Row]:
    return [item for item in result[field] if item["kind"] == kind]


# --- supplier bank changes

CHANGE = {"vendor_id": "V1", "field": "bank_account", "old_value": "111", "new_value": "222", "change_date": "2026-04-05",
          "changed_by": "Clerk", "approved_by": ""}


def _paid(number: str, day: str, account: str, amount: str) -> Row:
    return {"payment_id": number, "vendor_id": "V1", "vendor_name": "Sun Print", "date": day, "beneficiary_account": account, "amount": amount}


def _supplier(changes: list[Row], *payments: Row, master: str = "222") -> Row:
    vendors = _rows("v.csv", {"vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": master})
    return check_vendor_beneficiaries(vendors, _rows("p.csv", *payments), vendor_changes=_rows("c.csv", *changes))


@pytest.mark.parametrize("master", ["222", "111", ""])
def test_payments_to_an_unapproved_account_are_reported_and_the_earlier_ones_are_not(master: str) -> None:
    result = _supplier([CHANGE], _paid("P1", "2026-03-01", "111", "100"), _paid("P2", "2026-04-10", "222", "900"), master=master)
    (found,) = _of(result, "beneficiary_account_mismatch")
    assert found["excess_amount"] == "900.00" and "no approval" in found["calculation"]
    assert {(cite["file"], cite["row"]) for cite in found["citations"]} >= {("p.csv", 3), ("c.csv", 2)}


def test_an_approved_change_is_left_alone_however_old_it_is() -> None:
    approved = {**CHANGE, "change_date": "2023-02-01", "approved_by": "Owner"}
    pays = [_paid("P1", "2023-01-10", "111", "100"), _paid("P2", "2026-04-10", "222", "900")]
    assert not _of(_supplier([approved], *pays), "beneficiary_account_mismatch")
    # A later change that nobody approved does not touch payments that still go to the approved account.
    third = {**CHANGE, "old_value": "222", "new_value": "333", "change_date": "2026-04-05"}
    later = _supplier([approved, third], *pays, _paid("P3", "2026-04-12", "333", "70"), master="333")
    assert [item["excess_amount"] for item in _of(later, "beneficiary_account_mismatch")] == ["70.00"]


def test_a_change_log_with_no_approver_column_is_one_note() -> None:
    bare = {key: value for key, value in CHANGE.items() if key != "approved_by"}
    result = _supplier([bare, {**bare, "vendor_id": "V2"}], _paid("P2", "2026-04-10", "222", "900"))
    assert not result["findings"]
    assert len(_of(result, "bank_change_approver_column_missing", "coverage_limitations")) == 1


# --- credit notes

def _notes(*rows: Row, limit: str | None = None) -> Row:
    return check_ar_close_controls(ar_credit_notes=_rows("cn.csv", *rows), approval_threshold=Decimal(limit) if limit else None)


def test_a_large_credit_note_with_a_blank_approver_is_reported() -> None:
    blank, small, signed = ({"credit_note_no": no, "customer_name": "Delta", "amount": amount, "approved_by": who}
                            for no, amount, who in (("CN-6", "91875", ""), ("CN-7", "40", ""), ("CN-8", "60000", "Owner")))
    for result in (_notes(blank, small, signed, limit="50000"), _notes(blank, small, signed)):
        (found,) = _of(result, "ar_credit_note_without_approver")
        assert found["excess_amount"] == "91875.00" and "CN-6" in found["calculation"]
    assert not _of(_notes(signed, small, limit="50000"), "ar_credit_note_without_approver")


def test_a_missing_or_unused_approver_column_is_one_note() -> None:
    bare = [{"credit_note_no": f"CN-{n}", "customer_name": "Delta", "amount": "90000"} for n in range(3)]
    for rows in (bare, [{**row, "approved_by": ""} for row in bare]):
        result = _notes(*rows)
        assert not _of(result, "ar_credit_note_without_approver")
        assert len(_of(result, "credit_note_approver_not_shown", "coverage_limitations")) == 1


# --- money out and back

def _flows(out: Row, back: Row, **more: Any) -> Row:
    return check_forensic_red_flags(
        payments=_rows("p.csv", {"payment_id": "P1", "vendor_name": "Harbour Timber", "date": "2026-04-01", "amount": "70000", **out}),
        inflows=_rows("i.csv", {"inflow_id": "I1", "party_name": "Miller Stores", "date": "2026-04-04", "amount": "70000", **back}),
        min_round_amount=Decimal("5000"), **more)


@pytest.mark.parametrize("out, back", [
    ({}, {}), ({}, {"amount": "70010"}), ({"vendor_name": ""}, {"party_name": ""}),
    ({"memo": "April timber"}, {"memo": "Payment for bill 41"}),
    ({"gstin": "NA", "phone": "0"}, {"gstin": "NA", "phone": "0"}),
])
def test_unrelated_parties_are_not_paired_on_amount_alone(out: Row, back: Row) -> None:
    assert not _of(_flows(out, back), "potential_round_trip_flow")


@pytest.mark.parametrize("out, back", [
    ({}, {"party_name": "Harbour Timber Ltd"}),
    ({"beneficiary_account": "998877"}, {"bank_account": "998877"}),
    ({"tax_id": "GB123456789"}, {"tax_id": "GB123456789"}),
    ({"email": "accounts@harbour.example"}, {"email": "Accounts@Harbour.example"}),
    ({"memo": "Transfer for Miller Stores"}, {}),
])
def test_the_same_party_a_related_one_or_a_clear_link_is_paired(out: Row, back: Row) -> None:
    (found,) = _of(_flows(out, back), "potential_round_trip_flow")
    assert found["pair_basis"]


def test_the_supplier_list_can_show_that_the_payer_is_related() -> None:
    vendors = _rows("v.csv", {"vendor_id": "V1", "vendor_name": "Harbour Timber", "tax_id": "GB123456789"})
    assert _of(_flows({"vendor_id": "V1"}, {"tax_id": "GB123456789"}, vendors=vendors), "potential_round_trip_flow")


def test_a_regular_supplier_paid_soon_after_a_receipt_is_ordinary() -> None:
    pays = [{"payment_id": f"P{month}", "vendor_name": "Harbour Timber", "date": f"2026-{month:02}-10", "amount": "68000"} for month in range(1, 8)]
    receipt = _rows("i.csv", {"inflow_id": "I1", "party_name": "Miller Stores", "date": "2026-04-09", "amount": "70000"})

    def run(rows: list[Row], receipts: list[Row]) -> Row:
        return check_forensic_red_flags(payments=_rows("p.csv", *rows), inflows=receipts, min_round_amount=Decimal("5000"))

    ordinary = run(pays, receipt)
    assert not _of(ordinary, "pass_through_layering_siphoning") and _of(ordinary, "regular_supplier_paid_after_receipt", "lookalikes_filtered")
    (found,) = _of(run(pays[3:4], receipt), "pass_through_layering_siphoning")
    assert "drain" not in found["calculation"] and "siphon" not in found["calculation"]
    # A payee whose payments keep following receipts is still reported.
    every = _rows("i.csv", *({"inflow_id": f"I{m}", "party_name": f"Buyer {m}", "date": f"2026-{m:02}-09", "amount": "70000"} for m in range(1, 8)))
    assert len(_of(run(pays, every), "pass_through_layering_siphoning")) == 7


# --- columns that are not there

SALES = [{"invoice_no": f"S{n}", "date": "2026-04-05", "buyer_gstin": "29AAACB1234C1Z5", "taxable_value": "1000"} for n in range(4)]


def _irn(rows: list[Row], **more: Any) -> Row:
    return check_tax_crossfile_reconciliation(sales_register=_rows("s.csv", *rows, currency="INR"), einvoice_applicable=True, **more)


def test_no_e_invoice_column_is_one_note_and_a_blank_number_is_a_finding() -> None:
    absent = _irn(SALES)
    assert not _of(absent, "gst_einvoice_irn_gap")
    assert len(_of(absent, "einvoice_number_column_missing", "coverage_limitations")) == 1
    blank = _irn([{**SALES[0], "irn": "abc"}, {**SALES[1], "irn": ""}])
    assert len(_of(blank, "gst_einvoice_irn_gap")) == 1


def _overtime(*rows: Row) -> list[Row]:
    result = check_payroll_reconciliation(_rows("pay.csv", *({"employee_id": "E1", "net_pay": "1000", "overtime": "50", **row} for row in rows)))
    return _of(result, "duplicate_payroll_overtime_or_allowance")


def test_overtime_is_compared_within_one_month() -> None:
    assert not _overtime({"period": "2026-04"}, {"period": "2026-05"}, {"period": "2026-06"})
    assert not _overtime({"pay_date": "2026-04-30"}, {"pay_date": "2026-05-31"})
    (found,) = _overtime({"period": "2026-04"}, {"period": "2026-05"}, {"period": "2026-05", "net_pay": "900"})
    assert [cite["row"] for cite in found["citations"]] == [3, 4]
    assert len(_overtime({}, {"net_pay": "900"})) == 1


# --- one month under review, with records from other months

SCOPE = {"entity_id": "E1", "jurisdiction": "UK", "currency": "GBP", "period": "2026-04"}


def _file(folder: Path, name: str, *rows: Row, **scope: str) -> str:
    path = folder / f"{name}.json"
    path.write_text(json.dumps([{**SCOPE, **scope, **row} for row in rows]), encoding="utf-8")
    return str(path)


def _run(capsys: Any, command: str, *flags: str, scope: Row = SCOPE, code: int = 0, **files: Any) -> Row:
    inputs = [part for name, path in files.items() for part in (f"--{name.replace('_', '-')}", path)]
    chosen = ["--scope-json", json.dumps(scope)] if scope else []
    assert verify_checks.main([command, *inputs, *chosen, *flags]) == code
    shown = capsys.readouterr()
    result: Row = json.loads(shown.out or shown.err)
    return result


def test_earlier_orders_receipts_and_approvals_support_this_months_payment(tmp_path: Path, capsys: Any) -> None:
    pay = {"supplier_id": "S1", "amount": "900", "released_by": "Ann"}
    paid = _file(tmp_path, "pay", {**pay, "payment_id": "P1", "payment_date": "2026-04-10", "invoice_ref": "B1", "po_id": "O1"},
                 {**pay, "payment_id": "P0", "payment_date": "2026-03-10", "invoice_ref": "B0", "period": "2026-03"})

    def support(month: str) -> Row:
        return _run(capsys, "process-gaps", payments=paid,
                    invoices=_file(tmp_path, "inv", {"invoice_id": "B1", "supplier_id": "S1", "po_id": "O1", "amount": "900"}, period=month),
                    purchase_orders=_file(tmp_path, "po", {"po_id": "O1", "supplier_id": "S1", "amount": "900"}, period=month),
                    receipts=_file(tmp_path, "grn", {"po_id": "O1", "invoice_id": "B1", "supplier_id": "S1", "accepted_by": "Stores", "accepted": "true",
                                                     "receipt_date": f"{month}-20"}, period=month),
                    approvals=_file(tmp_path, "ok", {"invoice_id": "B1", "supplier_id": "S1", "approved_by": "Owner", "approval_date": f"{month}-22",
                                                     "status": "approved", "approval_id": "A1"}, period=month))

    earlier = support("2026-03")
    assert earlier["scope_state"] == "checked"
    assert not _of(earlier, "process_gap_missing_independent_receipt") and not _of(earlier, "process_gap_unapproved_disbursement")
    assert earlier["scope_inputs"][0]["included"] == 1 and earlier["scope_inputs"][1]["earlier_months"] == 1
    # Records of a later month did not exist when the payment was made.
    later = support("2026-05")
    assert later["scope_state"] == "checked" and len(_of(later, "supporting_file_not_used", "coverage_limitations")) == 4


def test_a_change_from_an_earlier_month_is_read_for_this_months_payment(tmp_path: Path, capsys: Any) -> None:
    files: Row = {"vendors": _file(tmp_path, "v", {"vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": "222"}),
             "payments": _file(tmp_path, "p", _paid("P2", "2026-04-10", "222", "900"), {**_paid("P0", "2026-03-20", "222", "70"), "period": "2026-03"})}

    def change(month: str, who: str) -> Row:
        log = _file(tmp_path, "c", {**CHANGE, "change_date": f"{month}-05", "approved_by": who}, period=month)
        return _run(capsys, "vendors", vendor_changes=log, **files)

    (found,) = _of(change("2026-02", ""), "beneficiary_account_mismatch")
    assert found["excess_amount"] == "900.00"
    assert not change("2026-02", "Owner")["findings"]
    assert not change("2026-05", "")["findings"]


def test_an_earlier_bill_explains_a_payment_and_an_earlier_payment_uses_up_its_bill(tmp_path: Path, capsys: Any) -> None:
    def bill(number: str, month: str, amount: str) -> Row:
        return {"invoice_id": number, "invoice_no": number, "vendor_id": "V1", "date": f"{month}-08", "amount": amount, "period": month}

    def pay(number: str, month: str, amount: str) -> Row:
        return {"payment_id": number, "vendor_id": "V1", "date": f"{month}-20", "amount": amount, "period": month}

    bills = [bill("B1", "2026-03", "500"), bill("B2", "2026-04", "80")]
    one = _run(capsys, "match", invoices=_file(tmp_path, "i", *bills), payments=_file(tmp_path, "p", pay("P1", "2026-04", "500"), pay("P2", "2026-04", "80")))
    assert not one["findings"] and one["input_summary"]["unmatched_payments"] == 0
    # The March bill was already paid in March, so the April payment of the same amount has no bill. March's own open payment is not April's.
    two = _run(capsys, "match", invoices=_file(tmp_path, "i2", *bills),
               payments=_file(tmp_path, "p2", pay("P0", "2026-03", "500"), pay("P9", "2026-03", "33"), pay("P1", "2026-04", "500")))
    assert [item["payment_id"] for item in two["findings"]] == ["P1"]
    assert two["input_summary"]["unmatched_payments"] == 1 and sum(two["join_diagnostics"]["unresolved_payment_rows_by_reason"].values()) == 1
    assert two["earlier_months"]["rows"] == 3
    # A bill of a later month does not explain it.
    three = _run(capsys, "match", invoices=_file(tmp_path, "i3", bill("B2", "2026-04", "80"), bill("B3", "2026-05", "500")),
                 payments=_file(tmp_path, "p3", pay("P1", "2026-04", "500")))
    assert [item["payment_id"] for item in three["findings"]] == ["P1"]


def test_an_earlier_order_covers_a_bill_of_this_month(tmp_path: Path, capsys: Any) -> None:
    bill = _file(tmp_path, "i", {"invoice_id": "B1", "invoice_no": "B1", "vendor_id": "V1", "po_id": "O1", "date": "2026-04-08", "amount": "500"})

    def run(month: str) -> Row:
        return _run(capsys, "completeness", invoices=bill,
                    goods_receipts=_file(tmp_path, "g", {"grn_id": "G1", "po_id": "O1", "vendor_id": "V1", "date": f"{month}-20"}, period=month))

    assert not _of(run("2026-03"), "missing_independent_delivery_proof")
    assert _of(run("2026-05"), "supporting_file_not_used", "coverage_limitations")


def test_history_months_show_a_bill_paid_again(tmp_path: Path, capsys: Any) -> None:
    def pay(number: str, month: str, bill: str, amount: str) -> Row:
        return {"payment_id": number, "vendor_id": "V1", "vendor_name": "Sun Print", "invoice_no": bill, "date": f"{month}-08", "amount": amount, "period": month}

    paid = _file(tmp_path, "d", pay("P1", "2026-03", "B7", "660"), pay("P2", "2026-04", "B7", "660"), pay("P3", "2026-02", "B1", "50"), pay("P4", "2026-03", "B1", "50"))
    result = _run(capsys, "duplicates", input=paid, scope={**SCOPE, "history_periods": ["2026-02", "2026-03"]})
    assert result["findings"] and all("P2" in item["record_ids"] for item in result["findings"])


# --- optional files

@pytest.mark.parametrize("rows", [[{"period": "2026-03"}], [{"period": ""}], []])
def test_an_optional_file_with_no_rows_for_the_month_is_a_gap(tmp_path: Path, capsys: Any, rows: list[Row]) -> None:
    files: Row = {"vendors": _file(tmp_path, "v", {"vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": "222"}),
             "payments": _file(tmp_path, "p", _paid("P2", "2026-04-10", "999", "900"))}
    people = _file(tmp_path, "e", *({"employee_id": "E9", "bank_account": "222", **row} for row in rows))
    result = _run(capsys, "vendors", employees=people, **files)
    assert result["scope_state"] == "checked" and _of(result, "beneficiary_account_mismatch")
    (gap,) = _of(result, "supporting_file_not_used", "coverage_limitations")
    assert "e.json" in gap["detail"] and "2026-04" in gap["detail"]


def test_tax_payments_not_made_yet_do_not_stop_the_payroll_check(tmp_path: Path, capsys: Any) -> None:
    scope = {**SCOPE, "jurisdiction": "IN", "currency": "INR"}
    register = _file(tmp_path, "r", {"employee_id": "E1", "gross_pay": "1000", "total_deductions": "100", "net_pay": "800", "pf": "50"}, **scope)
    early = _file(tmp_path, "c", {"head": "epf", "amount": "50"}, **{**scope, "period": "2026-03"})
    result = _run(capsys, "payroll", scope=scope, payroll_register=register, challans=early)
    assert result["scope_state"] == "checked" and _of(result, "payroll_gross_to_net_difference")
    assert _of(result, "supporting_file_not_used", "coverage_limitations")


def test_a_main_file_with_no_rows_for_the_month_still_stops(tmp_path: Path, capsys: Any) -> None:
    vendors = _file(tmp_path, "v", {"vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": "222"})
    payments = _file(tmp_path, "p", {**_paid("P2", "2026-03-10", "999", "900"), "period": "2026-03"})
    result = _run(capsys, "vendors", vendors=vendors, payments=payments)
    assert result["scope_state"] == "blocked" and not result["findings"]


# --- settings that reach the checks

def test_the_e_invoice_answer_is_yes_no_or_unknown(tmp_path: Path, capsys: Any) -> None:
    sales = _file(tmp_path, "s", *({**row, "irn": ""} for row in SALES), jurisdiction="IN", currency="INR")

    def gaps(*flags: str) -> list[Row]:
        return _of(_run(capsys, "tax-crossfile", *flags, scope={}, sales_register=sales), "gst_einvoice_irn_gap")

    (question,) = gaps()
    assert question["applicability"] == "unknown"
    assert len(gaps("--einvoice", "yes")) == len(gaps("--highest-yearly-turnover", "900000000")) == 4
    assert not gaps("--einvoice", "no") and not gaps("--no-einvoice") and not gaps("--highest-yearly-turnover", "100")
    with pytest.raises(SystemExit):
        verify_checks.main(["tax-crossfile", "--sales-register", sales, "--no-einvoice", "--einvoice", "yes"])


def test_collections_get_the_country_and_the_review_date(tmp_path: Path, capsys: Any) -> None:
    scope = {**SCOPE, "jurisdiction": "IN", "currency": "INR"}
    sale = {"invoice_id": "X1", "customer_id": "C1", "customer_name": "Overseas Ltd", "invoice_date": "2026-04-01", "date": "2026-04-01", "amount": "5000",
            "available_to_allocate": "5000", "customer_country": "US"}
    files: Row = {"ar_invoices": _file(tmp_path, "i", sale, {**sale, "invoice_id": "X2"}, **scope),
             "ar_receipts": _file(tmp_path, "r", {"receipt_id": "R1", "customer_id": "C1", "receipt_date": "2026-04-02", "gross_receipt": "5000", "expected_bank_amount": "5000",
                                                  "bank_account_id": "B", "bank_reference": "X"}, **scope),
             "receipt_allocations": _file(tmp_path, "a", {"receipt_id": "R1", "invoice_id": "X2", "customer_id": "C1", "allocated_amount": "5000"}, **scope),
             "bank_credits": _file(tmp_path, "b", {"movement_id": "M1", "bank_account_id": "B", "bank_reference": "X", "posting_date": "2026-04-02", "amount": "5000"}, **scope)}

    def leads(*flags: str) -> list[Row]:
        return _of(_run(capsys, "collections-close", *flags, scope=scope, **files), "collections_export_receipt_time_limit")

    assert leads("--as-of-date", "2027-08-01")
    assert not leads("--as-of-date", "2026-10-20")


def test_paid_bills_margins_and_the_payroll_screen_are_reachable(tmp_path: Path, capsys: Any) -> None:
    cash = _file(tmp_path, "t", {"date": "2026-04-01", "direction": "inflow", "amount": "900"}, {"date": "2026-04-20", "direction": "outflow", "amount": "100"})
    due = _file(tmp_path, "o", {"ledger_side": "AR", "party_name": "Delta", "date": "2026-04-05", "due_date": "2026-05-10", "amount": "400", "invoice_id": "N"})
    old = _file(tmp_path, "h", *({"ledger_side": "AR", "party_name": "Delta", "invoice_id": f"H{n}", "date": "2026-01-01", "due_date": f"2026-0{n}-01",
                                  "payment_date": f"2026-0{n}-21", "amount": "10", "period": f"2026-0{n}"} for n in (1, 2, 3)))
    forecast = _run(capsys, "cfo-cashflow", "--cash-balance", "500", "--as-of-date", "2026-04-30", input=cash, open_invoices=due, paid_invoices=old)
    assert "usual_payment_timing" in json.dumps(forecast) and forecast["earlier_months"]["rows"] == 3

    scope = {**SCOPE, "jurisdiction": "IN", "currency": "INR"}
    limit = _file(tmp_path, "dp", {"stock_value": "1000", "eligible_ar": "1000", "creditors": "0", "cc_utilized": "1500"}, **scope)

    def shown(*flags: str) -> str:
        return json.dumps(_run(capsys, "statutory-audit", *flags, scope=scope, dp_inputs=limit)["findings"])

    assert shown("--dp-stock-margin-pct", "25", "--dp-debtor-margin-pct", "50") != shown()

    pay = _file(tmp_path, "pay", {"employee_id": "E1", "basic": "10000", "pf": "100"}, **scope)
    screen = _run(capsys, "india-payroll", scope=scope, payroll_register=pay)
    assert screen["scope_state"] == "checked" and [item["kind"] for item in screen["findings"]][0].startswith("payroll_pf_")
    assert _run(capsys, "india-payroll", scope=SCOPE, code=2, payroll_register=pay)["error"]


# --- bank details on bills

@pytest.mark.parametrize("reader", ["installed", "known_lines"])
def test_a_bill_with_another_bank_account_is_flagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir(mode=0o700)
    folder = tmp_path / "bills"
    folder.mkdir()
    texts = {"a": ["Oak Supplies Ltd", "Invoice 1", "Account No: 1234567890"], "b": ["Oak Supplies Ltd", "Invoice 2", "Account No: 1234567890"],
             "c": ["Oak Supplies Ltd", "Invoice 3", "Account No: 9999888877"], "d": ["Elm Works Ltd", "Invoice 4", "Account No: 5555666677"],
             "e": ["Town Bank Ltd", "Bank statement", "Account No: 1111222233"], "f": ["Town Bank Ltd", "Bank statement", "Account No: 4444555566"]}
    if reader == "known_lines":
        # Exercise indexing, matching and restart even on hosts without an optional PDF decoder.
        def extract(path: Path, **kwargs: Any) -> dict[str, Any]:
            rows = texts[path.stem]
            return {"engine": "fixture", "page_count": 1, "text_pages": 1, "table_pages": 0, "security_warnings": [],
                    "line_rows": [(1, i, line) for i, line in enumerate(rows, 1)], "table_rows": [], "total_text_chars": sum(map(len, rows))}

        monkeypatch.setattr(extract_optional, "pdf_reader_status", lambda: {"digital_pdf_ready": True})
        monkeypatch.setattr(extract_optional, "extract_digital_pdf_content", extract)

    for name, lines in texts.items():
        (folder / f"{name}.pdf").write_bytes(_build_minimal_pdf(lines))
    out = tmp_path / "ws" / "index.json"
    for _ in range(2):  # The second run reads the saved progress and must give the same flags.
        args = extract_optional.build_parser().parse_args(["pdf-batch", "--input", str(folder), "--index-only", "--out", str(out)])
        code, result = extract_optional.cmd_pdf_batch(args)
        if reader == "installed" and not pdf_access.pdf_reader_status()["digital_pdf_ready"]:
            assert code == 2 and result["missing_package"] == "pdfplumber" and not out.exists()
            return
        assert code == 0, result
        assert result["bills_with_another_bank_account"] == ["c.pdf"]
        flagged = [doc["source_file"] for doc in json.loads(out.read_text(encoding="utf-8"))["documents"] if "bank_account_differs" in doc["signal_flags"]]
        assert flagged == ["c.pdf"]


# --- findings that a later run leaves out

@pytest.fixture
def case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    folder = tmp_path / "findet-cases" / "a"
    assert case_manager.main(["init", "--case-dir", str(folder), "--case-id", "a", "--title", "April", "--business", "Shop", "--period", "2026-04",
                              "--objective", "Review", "--concern", "Payments", "--authorized-root", str(tmp_path),
                              "--store-dir", str(tmp_path / "store"), "--company-id", "SHOP"]) == 0
    capsys.readouterr()
    return folder


def _review(case: Path, capsys: Any, *rows: Row, name: str = "p", flags: tuple[str, ...] = (), out: str = "check.json") -> list[Row]:
    vendors = _file(case.parent, "v", {"vendor_id": "V1", "vendor_name": "Sun Print", "bank_account": "222"})
    _run(capsys, "vendors", "--case-dir", str(case), "--out", f"working/{out}", *flags, vendors=vendors, payments=_file(case.parent, name, *rows))
    return _triage(case, capsys, out)


def _triage(case: Path, capsys: Any, out: str = "check.json") -> list[Row]:
    assert triage.main(["--case-dir", str(case), "--input", str(case / "working" / out)]) == 0
    capsys.readouterr()
    return [item for item in json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
            if item["check_kind"] == "beneficiary_account_mismatch"]


WRONG, RIGHT = _paid("P1", "2026-04-02", "999", "900"), _paid("P1", "2026-04-02", "222", "900")


def test_a_finding_the_latest_run_leaves_out_is_kept_but_no_longer_open(case: Path, capsys: Any) -> None:
    (first,) = _review(case, capsys, WRONG)
    assert incidents.active_finding(first) and first["reported_by"]["out_file"] == "check.json"
    (later,) = _review(case, capsys, RIGHT, out="second.json")
    assert later["id"] == first["id"] and not incidents.active_finding(later)
    assert later["not_reported_since"]["out_file"] == "second.json" and later["not_reported_since"]["last_reported_file"] == "check.json"
    assert case_manager.main(["report", "--case-dir", str(case)]) == 0
    report = Path(json.loads(capsys.readouterr().out)["report_path"]).read_text(encoding="utf-8")
    assert "No longer reported by the latest run" in report and "Largest active flagged amount" not in report
    case_manager.sync_case_to_state_store(case)
    assert not [item for item in FinDetStateStore(case.parents[1] / "store").load_control_context("SHOP")["open_decisions"] if item["title"] == later["title"]]
    # An older result that is read again does not bring it back. A new run that reports it does.
    assert not incidents.active_finding(_triage(case, capsys)[0])
    (back,) = _review(case, capsys, WRONG, out="third.json")
    assert incidents.active_finding(back) and "not_reported_since" not in back
    assert not incidents.active_finding(_review(case, capsys, RIGHT, out="fourth.json")[0])


def test_other_files_scope_or_settings_do_not_clear_a_finding(case: Path, capsys: Any) -> None:
    _review(case, capsys, WRONG)
    for number, more in enumerate(({"name": "other"}, {"flags": ("--jurisdiction", "UK")})):
        kept = _review(case, capsys, RIGHT, out=f"n{number}.json", **more)  # type: ignore[arg-type]
        assert incidents.active_finding(kept[0]) == (number == 0)


def test_a_reviewed_finding_stays_open_with_a_note(case: Path, capsys: Any) -> None:
    (first,) = _review(case, capsys, WRONG)
    assert case_manager.main(["feedback", "--case-dir", str(case), "--finding-id", first["id"], "--outcome", "confirmed", "--explanation", "Owner checked it", "--verification-basis", "Bank letter"]) == 0
    capsys.readouterr()
    (later,) = _review(case, capsys, RIGHT, out="second.json")
    assert later["not_reported_since"] and later["feedback_outcome"] == "confirmed" and incidents.active_finding(later)
