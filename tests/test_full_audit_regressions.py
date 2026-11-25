from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _invoke(tmp_path: Path, command: str, *, extra: tuple[str, ...] = (), **tables: list[dict]) -> subprocess.CompletedProcess[str]:
    args = [sys.executable, "-B", str(SCRIPTS / "verify_checks.py"), command, "--default-currency", "INR", *extra]
    for name, rows in tables.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        args.extend((f"--{name.replace('_', '-')}", str(path)))
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8")


def _check(tmp_path: Path, command: str, *, extra: tuple[str, ...] = (), **tables: list[dict]) -> dict:
    result = _invoke(tmp_path, command, extra=extra, **tables)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_zero_nrv_is_a_value_but_missing_nrv_is_a_coverage_gap(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", inventory=[
        {"sku": "worthless", "carrying_cost": "8000", "nrv": 0, "net_realizable_value": "9000", "currency": "INR"},
        {"sku": "unvalued", "carrying_cost": "2000", "currency": "INR"},
    ])
    assert {(finding["sku"], finding["excess_amount"]) for finding in result["findings"]} == {("worthless", "8000.00")}
    assert any(gap["kind"] == "inventory_nrv_missing" for gap in result["coverage_limitations"])


def test_payroll_does_not_give_one_employee_the_shared_account_payment(tmp_path: Path) -> None:
    staff = [
        {"employee_id": "E1", "employee_name": "One", "bank_account": "SHARED", "net_pay": "10000"},
        {"employee_id": "E2", "employee_name": "Two", "bank_account": "SHARED", "net_pay": "20000"},
        {"employee_id": "E3", "employee_name": "Three", "bank_account": "UNIQUE", "net_pay": "30000"},
    ]
    bank = [
        {"bank_account": "SHARED", "amount": "10000"},
        {"employee_id": "OTHER", "bank_account": "SHARED", "amount": "20000"},
        {"employee_id": "E3", "bank_account": "UNIQUE", "amount": "29000"},
    ]
    for register in (staff, list(reversed(staff))):
        result = _check(tmp_path, "payroll", payroll_register=register, bank_payments=bank)
        amounts = {(row["employee_key"], row["excess_amount"]) for row in result["findings"] if row["kind"] == "payroll_bank_net_pay_mismatch"}
        assert amounts == {("ID:E3", "1000.00")}
        assert any(gap["kind"] == "payroll_bank_identity_unresolved" and gap["count"] == 2 for gap in result["coverage_limitations"])


def test_outward_gst_totals_cannot_offset_across_return_periods(tmp_path: Path) -> None:
    periods = ("2026-01", "2026-02")
    sales = [{"return_period": period, "taxable_value": "1000"} for period in periods]
    gstr1 = [{"return_period": period, "taxable_value": amount} for period, amount in zip(periods, ("600", "1400"))]
    result = _check(tmp_path, "tax-crossfile", sales_register=sales, gstr1=gstr1)
    findings = [f for f in result["findings"] if f["kind"] == "gst_outward_sales_gstr1_3b_mismatch"]
    assert {(f["return_period"], f["excess_amount"]) for f in findings} == {("2026-01", "400.00"), ("2026-02", "400.00")}
    assert all(len(f["citations"]) == 2 for f in findings)
    mixed = _check(tmp_path, "tax-crossfile", sales_register=sales, gstr1=[{"taxable_value": "2000"}])
    assert any(gap["kind"] == "gst_outward_scope_unresolved" for gap in mixed["coverage_limitations"])


def test_outward_gst_retains_negative_tax_heads_and_explicit_zero(tmp_path: Path) -> None:
    result = _check(tmp_path, "tax-crossfile", gstr1=[{"igst": -180, "tax_amount": 0}], gstr3b=[{"outward_tax": 0, "gst_amount": "999"}])
    assert result["findings"][0]["excess_amount"] == "180.00"
    assert "-180.00" in result["findings"][0]["calculation"]


def test_match_as_of_excludes_both_legs_and_late_reversals(tmp_path: Path) -> None:
    invoice = {"invoice_id": "I-1", "date": "2026-08-01", "amount": "100", "vendor_id": "V"}
    payment = {"payment_id": "P-1", "date": "2026-01-01", "amount": "100", "invoice_ref": "I-1", "vendor_id": "V"}
    result = _check(
        tmp_path, "match", extra=("--as-of-date", "2026-07-01"),
        invoices=[{**invoice, "invoice_id": "I-0", "date": "2026-01-01", "amount": "200"}, invoice],
        payments=[payment, {**payment, "payment_id": "R-1", "date": "2026-08-02", "amount": "-100", "record_type": "reversal"}],
    )
    assert result["input_summary"]["matched_exact"] == 0
    assert result["input_summary"]["unmatched_payments"] == 1
    assert any(gap["kind"] == "post_cutoff_match_rows_excluded" and gap["count"] == 2 for gap in result["coverage_limitations"])


def test_cash_forecast_refuses_an_opening_balance_in_a_different_currency(tmp_path: Path) -> None:
    result = _invoke(tmp_path, "cfo-cashflow", extra=("--cash-balance", "75000", "--as-of-date", "2026-04-01"),
                     input=[{"date": "2026-04-01", "amount": "-100", "currency": "USD"}])
    assert result.returncode == 2 and "Opening cash currency INR" in result.stderr


def test_purchase_order_rates_follow_the_referenced_line(tmp_path: Path) -> None:
    items = [
        {"po_id": "PO-1", "po_line_no": str(i), "item_code": "ITEM", "vendor_id": "V", "qty": "1", "unit_price": price}
        for i, price in enumerate(("100", "200"), start=1)
    ]
    billed = [{**item, "invoice_id": "INV-1", "line_total": item["unit_price"]} for item in items]
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert not result["findings"]
    billed[1].update(unit_price="220", line_total="220")
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert [(f["kind"], f["excess_amount"]) for f in result["findings"]] == [("rate_overbilling", "20.00")]
    billed[1].pop("po_line_no")
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert not result["findings"]
    assert any(gap["kind"] == "purchase_order_rate_scope_unresolved" for gap in result["coverage_limitations"])


def test_tiered_purchase_quantities_use_the_evidence_available_for_each_comparison(tmp_path: Path) -> None:
    order = {"po_id": "PO-1", "item_code": "ITEM", "vendor_id": "V"}
    items = [
        {**order, "po_line_id": ref, "qty": 10, "unit_price": price}
        for ref, price in (("L1", 100), ("L2", 200))
    ]
    invoices = [
        {**item, "invoice_id": "INV", "qty": qty, "line_total": qty * price}
        for item, (qty, price) in zip(items, ((8, 100), (12, 200)))
    ]
    receipts = [{**order, "po_line_id": ref, "received_qty": 10} for ref in ("L1", "L2")]
    result = _check(
        tmp_path, "discrepancies", extra=("--flag-underbilled-delivery",),
        invoice_lines=invoices, po_lines=items, goods_receipts=receipts,
    )
    assert {(f["kind"], f["po_line_id"], f["excess_amount"]) for f in result["findings"]} == {
        ("quantity_overbilling_vs_delivery", "L2", "400.00"),
        ("quantity_overbilling_vs_po", "L2", "400.00"),
        ("unbilled_delivered_quantity", "L1", "200.00"),
    }
    delivery = next(f for f in result["findings"] if f["kind"] == "quantity_overbilling_vs_delivery")
    assert {(c["file"], c["row"]) for c in delivery["citations"]} == {
        ("invoice_lines.json", 2), ("goods_receipts.json", 2), ("po_lines.json", 2),
    }
    unresolved = _check(
        tmp_path, "discrepancies",
        invoice_lines=invoices, po_lines=items, goods_receipts=[{**order, "received_qty": 18}],
    )
    assert {(f["kind"], f["excess_amount"]) for f in unresolved["findings"]} == {
        ("quantity_overbilling_vs_delivery", None), ("quantity_overbilling_vs_po", "400.00"),
    }
    assert any(g["kind"] == "purchase_delivery_line_scope_unresolved" for g in unresolved["coverage_limitations"])


def test_tds_credit_aggregates_both_sides_per_deductor(tmp_path: Path) -> None:
    tan = {"deductor_tan": "ABCD12345E", "tax_period": "2025-26"}
    result = _check(tmp_path, "tax-crossfile", books_tds=[{**tan, "tds_receivable": 1000}],
                    portal_26as=[{**tan, "tds_deposited": 600}, {**tan, "tds_deposited": 600}])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["excess_amount"], len(finding["citations"])) == ("tds_26as_ais_unbooked_credit", "200.00", 3)
    missing = _check(tmp_path, "tax-crossfile", portal_26as=[{**tan, "tds_deposited": 600}])
    assert not missing["findings"]
    assert any(gap["kind"] == "tds_credit_books_missing" for gap in missing["coverage_limitations"])


def test_msme_interest_screen_uses_outstanding_balance_and_labels_estimate(tmp_path: Path) -> None:
    row = {"msme_category": "micro", "date": "2026-01-01", "amount": 100000, "interest_provided": 0}
    result = _check(tmp_path, "statutory-audit", extra=("--as-of-date", "2026-04-01"), msme_payables=[{**row, "outstanding_amount": 0}])
    assert not result["findings"]
    result = _check(tmp_path, "statutory-audit", extra=("--as-of-date", "2026-04-01"), msme_payables=[{**row, "outstanding_amount": 1000}])
    (finding,) = result["findings"]
    assert finding["status"] == "unexplained_anomaly"
    assert "outstanding amount 1000.00" in finding["calculation"]


def test_financial_checks_reject_a_negative_tolerance(tmp_path: Path) -> None:
    for command in ("duplicates", "tax-crossfile", "treasury-audit"):
        tables = {"input": [{"amount": "100"}]} if command == "duplicates" else {}
        result = _invoke(tmp_path, command, extra=("--tolerance", "-1"), **tables)
        assert result.returncode == 2 and "Tolerance must be nonnegative" in result.stderr


def test_fx_distinguishes_zero_booked_value_from_absent_input(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", fx_open_items=[
        {"fc_amount": 100, "closing_rate": 75, "booked_home_amount": 0, "home_amount": 7500},
        {"fc_amount": 100, "closing_rate": 75},
    ])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["excess_amount"]) == ("fx_revaluation_missing_or_mismatch", "7500.00")
    assert any(gap["kind"] == "fx_revaluation_inputs_missing" for gap in result["coverage_limitations"])


def test_tds_rate_screen_respects_negative_certificate_flags_and_unmapped_sections(tmp_path: Path) -> None:
    result = _check(tmp_path, "tax-crossfile", books_tds=[
        {"tds_section": "194C", "gross_amount": 100000, "tds_deducted": 0, "cert_197": "no"},
        {"tds_section": "393", "gross_amount": 100000, "tds_deducted": 0},
    ])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["status"], finding["excess_amount"]) == ("tds_short_deduction_by_section", "unexplained_anomaly", "1000.00")
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in result["coverage_limitations"])
