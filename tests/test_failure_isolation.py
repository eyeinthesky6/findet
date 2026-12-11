from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

try:
    import pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("The failure isolation tests use pytest fixtures.") from exc

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8",
    )


def _case(tmp_path: Path) -> Path:
    case = tmp_path / "case"
    result = _run(
        "case_manager.py", "init", "--case-dir", case, "--case-id", "isolation", "--title", "Local failure test",
        "--concern", "Check independent paths", "--period", "2026-04", "--business", "Synthetic company",
        "--objective", "Exercise recovery", "--authorized-root", tmp_path,
    )
    assert result.returncode == 0, result.stderr
    return case


def _input(case: Path, name: str, rows: list[dict[str, Any]] | dict[str, Any]) -> Path:
    path = case / "working" / f"{name}.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def test_founder_queue_shows_the_named_evidence_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from founder_report import render_founder_overview

    findings: list[dict[str, Any]] = [
        {
            "id": "F-001", "status": "unexplained_anomaly", "title": "Order value differs from the payment",
            "playbook": "revenue-receivables",
            "citations": [{"file": "receivables.xlsx#Settlement", "row": 12}],
            "missing_evidence": ["Get the itemized processor settlement for the cited order."],
        },
        {
            "id": "F-002", "status": "insufficient_evidence", "coverage_gap": True,
            "missing_evidence": ["Get the itemized processor settlement for the cited order.",
                                 "Get the bank <credit> and refund records."],
        },
        {
            "id": "F-003", "status": "insufficient_evidence", "coverage_gap": True,
            "feedback_outcome": "dismissed", "missing_evidence": ["Obsolete request."],
        },
    ]
    overview = render_founder_overview(findings, {})
    assert "## Review queue" in overview
    assert "Order value differs from the payment" in overview
    assert "Sales · Receivables" in overview
    assert "receivables.xlsx#Settlement:12" in overview
    assert overview.count("Get the itemized processor settlement") == 1
    assert "### Evidence needed to finish" in overview
    assert "Get the bank &lt;credit&gt; and refund records." in overview
    assert "Obsolete request." not in overview


@pytest.mark.parametrize("second_date", ["2026-04-22", "2026-04-24"])
def test_duplicate_screen_with_no_invoice_reference_does_not_claim_a_loss(
    monkeypatch: pytest.MonkeyPatch, second_date: str,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks.duplicates import check_duplicates

    common = {"date": "2026-04-22", "amount": "1200", "vendor_id": "V-1", "currency": "USD"}
    result = check_duplicates([dict(common, record_id="P-1"), dict(common, record_id="P-2", date=second_date)])
    finding, = result["findings"]
    assert finding["kind"] == "possible_duplicate_without_invoice_reference"
    assert finding["status"] == "unexplained_anomaly"
    assert finding["record_ids"] == ["P-1", "P-2"]
    assert not finding.get("excess_amount")
    assert "invoice references" in finding["missing_evidence"][0]


@pytest.mark.parametrize("same_payment_id", [True, False])
def test_matching_counts_replayed_export_row_once(
    monkeypatch: pytest.MonkeyPatch, same_payment_id: bool,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks.matching import check_invoice_payment_matching

    common = {"vendor_id": "V1", "currency": "INR", "amount": "1000"}
    invoice = dict(common, invoice_id="I-501", date="2026-10-01")
    payment = dict(common, payment_id="P-501", invoice_ref="I-501", date="2026-10-02",
                   _source_file="bank.csv", _source_row=2)
    second = dict(payment, _source_row=3, payment_id="P-501" if same_payment_id else "P-502")
    result = check_invoice_payment_matching([invoice], [payment, second])
    assert result["input_summary"]["payments_total"] == 2
    if same_payment_id:
        assert result["input_summary"]["matched_exact"] == 1
        assert result["input_summary"]["repeated_payment_rows_excluded"] == 1
        assert result["findings"] == []
        replay, = result["lookalikes_filtered"]
        assert replay["kind"] == "repeated_payment_export_row"
        assert [cit["row"] for cit in replay["citations"]] == [2, 3]
        same_object = check_invoice_payment_matching([invoice], [payment, payment])
        assert same_object["input_summary"]["repeated_payment_rows_excluded"] == 1
    else:
        assert result["input_summary"]["repeated_payment_rows_excluded"] == 0
        finding, = result["findings"]
        assert finding["kind"] == "overpayment"
        assert finding["excess_amount"] == "1000.00"


def test_duplicate_screen_and_matching_count_each_exported_event_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks.duplicates import check_duplicates
    from checks.matching import check_invoice_payment_matching

    invoice = {"invoice_id": "I1", "invoice_no": "BILL-1", "vendor_id": "V1", "currency": "INR",
               "date": "2026-09-03", "amount": "1000.01", "_source_file": "ap-september.csv", "_source_row": 2}
    invoice_copy = dict(invoice, _source_file="ap-october.csv", _source_row=9)
    first_debit = {"payment_id": "P1", "invoice_ref": "BILL-1", "vendor_id": "V1", "currency": "INR",
                   "date": "2026-09-04", "amount": "1000.01", "_source_file": "bank.csv", "_source_row": 2}
    debit_copy = dict(first_debit, _source_row=3)
    second_debit = dict(first_debit, payment_id="P2", _source_row=4)

    assert check_duplicates([invoice, invoice_copy])["findings"] == []
    assert check_duplicates([first_debit, debit_copy])["findings"] == []
    duplicate, = check_duplicates([first_debit, debit_copy, second_debit])["findings"]
    assert duplicate["record_ids"] == ["P1", "P2"]
    assert duplicate["excess_amount"] == "1000.01"
    result = check_invoice_payment_matching([invoice, invoice_copy], [first_debit, debit_copy, second_debit])
    assert result["input_summary"]["repeated_invoice_rows_excluded"] == 1
    assert result["input_summary"]["repeated_payment_rows_excluded"] == 1
    overpayment, = result["findings"]
    assert overpayment["kind"] == "overpayment"
    assert overpayment["excess_amount"] == "1000.01"


def test_receipt_explicitly_linked_to_one_invoice_does_not_cover_another(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks.completeness import check_completeness_and_controls

    common = {"po_id": "PO-1", "vendor_id": "V1", "currency": "INR", "date": "2026-09-03"}
    invoices = [dict(common, invoice_id="I1", amount="100"), dict(common, invoice_id="I2", amount="300")]
    receipts = [dict(common, grn_id="G1", invoice_id="I1", received_qty="1")]
    result = check_completeness_and_controls(invoices=invoices, goods_receipts=receipts)

    gap, = [item for item in result["findings"] if item["kind"] == "missing_independent_delivery_proof"]
    assert gap["invoice_id"] == "I2"
    assert gap["status"] == "insufficient_evidence"
    assert gap["invoice_amount"] == "300.00"
    assert "excess_amount" not in gap


def test_report_summary_cannot_use_a_check_parameter_as_an_amount(tmp_path: Path) -> None:
    case = _case(tmp_path)
    _input(case, "check-output", {
        "check": "example", "parameters": {"currency": "INR", "amount_tolerance": "34719.00"},
        "input_summary": {"currency": "INR", "total_amount": "4537.00"},
    })
    report = _run("case_manager.py", "report", "--case-dir", case)
    assert report.returncode == 0, report.stderr
    summary = case / "working" / "draft.md"
    summary.write_text("The reviewed total is INR 4537.00.\n", encoding="utf-8")
    args = ("--case-dir", case, "--markdown-only", "--summary-file", summary)
    assert _run("review_report.py", *args).returncode == 0
    summary.write_text("The reviewed total is INR 34719.00.\n", encoding="utf-8")
    rejected = _run("review_report.py", *args)
    assert rejected.returncode == 1, rejected.stdout + rejected.stderr
    assert "ungrounded_summary_amount" in rejected.stdout


def test_payment_join_gaps_show_the_fix_before_any_loss_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks.matching import check_invoice_payment_matching

    invoice = {"vendor_id": "V1", "currency": "INR", "amount": "1000", "date": "2026-10-01"}
    payment = dict(invoice, date="2026-10-02")
    result = check_invoice_payment_matching(
        [dict(invoice, invoice_id="INV-1"), dict(invoice, record_id="no-reference")],
        [dict(payment, payment_id="wrong-ref", invoice_ref="NOT-IN-BOOKS"),
         dict(payment, payment_id="wrong-currency", invoice_ref="INV-1", currency="USD"),
         dict(payment, payment_id="wrong-vendor", invoice_ref="INV-1", vendor_id="V2")],
    )
    assert result["input_summary"]["matched_exact"] == 0
    expected = {
        "wrong-ref": "invoice_reference_outside_extract",
        "wrong-currency": "invoice_currency_disagrees",
        "wrong-vendor": "invoice_supplier_disagrees",
    }
    assert {f["payment_id"]: f["join_issue"] for f in result["findings"]} == expected
    assert result["join_diagnostics"]["unresolved_payment_rows_by_reason"] == dict.fromkeys(expected.values(), 1)
    for finding in result["findings"]:
        assert finding["status"] == "unexplained_anomaly"
        assert finding["payment_amount"] == "1000.00"
        assert "excess_amount" not in finding
        assert finding["recommended_corroboration"]
    coverage = {g["kind"] for g in result["coverage_limitations"]}
    assert set(expected.values()) <= coverage


def _check(case: Path, command: str, *args: str | Path) -> dict[str, Any]:
    result = _run("verify_checks.py", command, "--case-dir", case, "--default-currency", "INR", *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_audit_report_distinguishes_early_cash_from_loss_and_checks_its_proof(tmp_path: Path) -> None:
    case = _case(tmp_path)
    invoices, payments = tmp_path / "invoice-terms.csv", tmp_path / "bank-debits.csv"
    invoices.write_text(
        "invoice_id,vendor_id,currency,date,amount,contract_due_date\n"
        "I-1,V1,INR,2026-04-01,12000,2026-04-30\n"
        "I-2,V1,INR,2026-04-01,100,2026-04-10\n"
        "I-3,V1,INR,2026-04-01,500,invalid\n",
        encoding="utf-8",
    )
    payments.write_text(
        "payment_id,invoice_ref,vendor_id,currency,date,amount\n"
        "P-1,I-1,V1,INR,2026-04-10,12000\n"
        "P-2,I-2,V1,INR,2026-04-10,100\n"
        "P-3,I-3,V1,INR,2026-04-10,500\n",
        encoding="utf-8",
    )
    for path, owner, independence in (
        (invoices, "Purchasing", "internal_accounting"),
        (payments, "Bank", "independent_financial"),
    ):
        added = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path,
                     "--source-owner", owner, "--independence", independence, "--period", "2026-04")
        assert added.returncode == 0, added.stderr

    receipt = case / "working" / "payments-match.json"
    checks = _check(case, "match", "--invoices", invoices, "--payments", payments, "--out", receipt)
    assert checks["input_summary"]["matched_exact"] == 3
    assert checks["contract_payment_timing"] == {
        "exact_pairs_checked": 2, "early_payments": 1, "invoice_rows_unchecked": 1,
    }
    finding, = checks["findings"]
    assert (finding["payment_amount"], finding["days_before_due"]) == ("12000.00", 20)
    assert "excess_amount" not in finding

    triage = _run("triage.py", "--case-dir", case, "--input", receipt)
    assert triage.returncode == 0, triage.stderr
    record, = [item for item in json.loads(triage.stdout)["findings"] if item.get("check_kind") == finding["kind"]]
    assert record["financial_impact"] is None
    hypothesis = _run("case_manager.py", "add-hypothesis", "--case-dir", case, "--id", "H-1",
                      "--statement", "Check if the disbursement was earlier than agreed",
                      "--alternative", "An approved early-payment discount",
                      "--status", "supported",
                      "--notes", "Compare invoice-terms.csv:2 and bank-debits.csv:2. April 10 is 20 days before April 30.",
                      "--required-evidence", "Purchasing approval and discounts earned")
    assert hypothesis.returncode == 0, hypothesis.stderr
    record["hypothesis_ids"] = ["H-1"]
    record_path = tmp_path / "timing-finding.json"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    saved = _run("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", record_path)
    assert saved.returncode == 0, saved.stderr

    report = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert report.returncode == 0, report.stderr
    report_path = Path(json.loads(report.stdout)["report_path"])
    content = report_path.read_text(encoding="utf-8")
    assert "## Audit coverage" in content
    assert "3 invoice amounts matched" in content
    assert "2 exact invoice and payment pairs" in content
    assert "No built-in check recorded for this area." in content
    assert "### Procurement · Payables" in content
    assert "20 calendar day(s) before the agreed due date" in content
    assert "April 10 is 20 days before April 30." in content

    summary_path = case / "working" / "summary.md"
    summary = "INR 12,000.00 left 20 days early. See invoice-terms.csv:2 and bank-debits.csv:2.\n"
    summary_path.write_text(summary, encoding="utf-8")
    review_args = ("--case-dir", case, "--strict-evidence", "--summary-file", summary_path)
    passed = _run("review_report.py", *review_args)
    assert passed.returncode == 0, passed.stdout + passed.stderr
    summary_path.write_text(summary.replace("12,000.00", "54,321.00"), encoding="utf-8")
    rejected = _run("review_report.py", *review_args)
    assert rejected.returncode == 1 and "ungrounded_summary_amount" in rejected.stdout
    summary_path.write_text(summary, encoding="utf-8")
    report_path.write_text(content.replace("1 paid early", "2 paid early"), encoding="utf-8")
    rejected = _run("review_report.py", *review_args)
    assert rejected.returncode == 1 and "audit_coverage_drift" in rejected.stdout
    report_path.write_text(content, encoding="utf-8")

    receipt.write_text(receipt.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    rejected = _run("review_report.py", *review_args)
    assert rejected.returncode == 1 and "unverified_payment_timing" in rejected.stdout


def test_missing_employee_identity_leaves_only_affected_amounts_unresolved(tmp_path: Path) -> None:
    case = _case(tmp_path)
    register = _input(case, "payroll", [
        {"employee_id": "E1", "bank_account": "SHARED", "net_pay": 10000},
        {"employee_id": "E2", "bank_account": "SHARED", "net_pay": 20000},
        {"employee_id": "E3", "bank_account": "EXACT", "net_pay": 30000},
    ])
    bank = _input(case, "bank", [{"bank_account": "SHARED", "amount": 30000}, {"employee_id": "E3", "amount": 29000}])
    result = _check(case, "payroll", "--payroll-register", register, "--bank-payments", bank)
    assert any(gap["kind"] == "payroll_bank_identity_unresolved" for gap in result["coverage_limitations"])
    assert {(f["employee_key"], f["excess_amount"]) for f in result["findings"]} == {("ID:E3", "1000.00")}


def test_unmapped_tax_section_leaves_gst_and_bank_matching_running(tmp_path: Path) -> None:
    case = _case(tmp_path)
    sales = _input(case, "sales", [{"return_period": "2026-04", "taxable_value": 1000}])
    gstr1 = _input(case, "gstr1", [{"return_period": "2026-04", "taxable_value": 900}])
    tds = _input(case, "tds", [{"tds_section": "UNMAPPED", "gross_amount": 100000, "tds_deducted": 0}])
    tax = _check(case, "tax-crossfile", "--sales-register", sales, "--gstr1", gstr1, "--books-tds", tds)
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in tax["coverage_limitations"])
    assert [(f["kind"], f["excess_amount"]) for f in tax["findings"]] == [("gst_outward_sales_gstr1_3b_mismatch", "100.00")]

    invoice = _input(case, "invoice", [{"invoice_id": "A-1", "vendor_id": "V1", "date": "2026-04-01", "amount": 500}])
    payment = _input(case, "payment", [{"payment_id": "P-1", "invoice_ref": "A-1", "vendor_id": "V1", "date": "2026-04-02", "amount": 500}])
    assert _check(case, "match", "--invoices", invoice, "--payments", payment)["input_summary"]["matched_exact"] == 1


def test_tds_rate_uses_the_earlier_event_at_the_october_2024_boundary(tmp_path: Path) -> None:
    case = _case(tmp_path)
    tds = _input(case, "commissions", [
        {
            "tds_section": "194H", "gross_amount": 100000, "tds_deducted": 2000,
            "credit_date": "2024-09-30", "payment_date": "2024-10-01", "deduction_date": "2024-10-02",
        },
        {"tds_section": "194H", "gross_amount": 100000, "tds_deducted": 2000, "credit_date": "2024-10-01"},
        {"tds_section": "194H", "gross_amount": 100000, "tds_deducted": 0, "payment_date": "2024-10-01"},
    ])
    result = _check(case, "tax-crossfile", "--books-tds", tds)
    assert sorted(Decimal(f["excess_amount"]) for f in result["findings"]) == [Decimal("2000"), Decimal("3000")]


def test_missing_or_invalid_tds_dates_leave_gst_challan_and_credit_checks_running(tmp_path: Path) -> None:
    case = _case(tmp_path)
    tds = _input(case, "tds-dates", [
        {"tds_section": "194H", "gross_amount": 100000, "tds_deducted": 0},
        {"tds_section": "194H", "gross_amount": 100000, "tds_deducted": 0, "credit_date": "invalid"},
        {"tds_section": "194Q", "gross_amount": 500000, "tds_deducted": 0, "payment_date": "2021-06-30"},
        {"tds_section": "194Q", "gross_amount": 500000, "tds_deducted": 0, "payment_date": "2021-07-01"},
        {"tds_section": "194J", "gross_amount": 100000, "tds_deducted": 1000,
         "deductor_tan": "BLRA12345B", "tds_receivable": 1000},
    ])
    sales = _input(case, "sales", [{"return_period": "2026-04", "taxable_value": 1000}])
    gstr1 = _input(case, "gstr1", [{"return_period": "2026-04", "taxable_value": 900}])
    challans = _input(case, "challans", [
        {"deduction_date": "2026-04-01", "deposit_date": "2026-05-08", "due_date": "2026-05-07", "amount": 750},
    ])
    portal = _input(case, "credits", [{"deductor_tan": "BLRA12345B", "tds_deposited": 1200}])
    result = _check(
        case, "tax-crossfile", "--books-tds", tds, "--sales-register", sales, "--gstr1", gstr1,
        "--tds-challans", challans, "--portal-26as", portal,
    )
    assert sorted((f["kind"], Decimal(f["excess_amount"])) for f in result["findings"]) == [
        ("gst_outward_sales_gstr1_3b_mismatch", Decimal("100")),
        ("tds_26as_ais_unbooked_credit", Decimal("200")),
        ("tds_late_challan_deposit_201_1a", Decimal("750")),
        ("tds_short_deduction_by_section", Decimal("500")),
        ("tds_short_deduction_by_section", Decimal("1000")),
    ]
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in result["coverage_limitations"])


@pytest.mark.parametrize("failure", ["missing", "invalid", "overlapping"])
def test_bad_contractor_rule_leaves_other_rates_and_matches_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks import india_tds, tax_crossfile
    from checks.matching import check_invoice_payment_matching

    document = json.loads(india_tds._RULES_PATH.read_text(encoding="utf-8"))
    sections = document["tds_rates"]["sections"]
    contractor = next(section for section in sections if section["section"] == "194C")
    if failure == "invalid":
        contractor["rates"]["company_firm_other_pan"] = "NaN"
    elif failure == "missing":
        sections.remove(contractor)
    else:
        contractor["previous_rate_periods"] = [{
            "effective_from": "2024-04-01", "effective_to": "2026-04-01", "rates": contractor["rates"],
        }]
    rules_path = tmp_path / "policy.json"
    rules_path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(india_tds, "_RULES_PATH", rules_path)
    tax = tax_crossfile.check_tax_crossfile_reconciliation(
        books_tds=[
            {"tds_section": "194C", "deduction_date": "2025-05-01", "gross_amount": 100000, "tds_deducted": 0},
            {"tds_section": "194J", "deduction_date": "2025-05-01", "gross_amount": 100000, "tds_deducted": 1000},
        ],
        default_currency="INR",
    )
    assert [(f["tds_section"], Decimal(f["excess_amount"])) for f in tax["findings"]] == [("194J", Decimal("1000"))]
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in tax["coverage_limitations"])

    match = check_invoice_payment_matching(
        [
            {"invoice_id": "A1", "vendor_id": "V1", "date": "2025-05-01", "amount": 100000,
             "pan": "AABCS1234E", "tds_section": "194C"},
            {"invoice_id": "A2", "vendor_id": "V2", "date": "2025-05-01", "amount": 500},
        ],
        [
            {"payment_id": "P1", "invoice_ref": "A1", "vendor_id": "V1", "date": "2025-05-02", "amount": 99000},
            {"payment_id": "P2", "invoice_ref": "A2", "vendor_id": "V2", "date": "2025-05-02", "amount": 500},
        ],
        deduction_rates=[Decimal("0.01")], default_currency="INR", jurisdiction="IN",
    )
    assert not match["findings"]
    assert match["input_summary"]["matched_exact"] == match["input_summary"]["matched_net_of_deduction"] == 1
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in match["coverage_limitations"])


def test_tds_rate_refactor_preserves_all_six_supported_sections(tmp_path: Path) -> None:
    case = _case(tmp_path)
    expected_rates = [
        ("194A", "", "0.10"),
        ("194C", "ABCPD1234F", "0.01"),
        ("194C", "AABCS1234E", "0.02"),
        ("194H", "", "0.02"),
        ("194I", "", "0.02"),
        ("194J", "", "0.02"),
        ("194Q", "", "0.001"),
    ]
    base = Decimal("100003.18")
    books = _input(case, "rate-parity", [
        {"tds_section": section, "pan": pan, "deduction_date": "2026-04-01",
         "base_amount": str(base), "tds_deducted": 0}
        for section, pan, _ in expected_rates
    ])
    result = _check(case, "tax-crossfile", "--books-tds", books)
    expected = [(section, round(base * Decimal(rate), 2)) for section, _, rate in expected_rates]
    assert [(f["tds_section"], Decimal(f["excess_amount"])) for f in result["findings"]] == expected
    assert not result["coverage_limitations"]


@pytest.mark.parametrize("malformed", [False, True], ids=["missing-period", "invalid-old-rate"])
def test_bad_historical_commission_rule_leaves_current_commission_screen_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, malformed: bool,
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from checks import india_tds, tax_crossfile

    document = json.loads(india_tds._RULES_PATH.read_text(encoding="utf-8"))
    commission = next(row for row in document["tds_rates"]["sections"] if row["section"] == "194H")
    if malformed:
        commission["previous_rate_periods"][0]["rates"]["standard_rate"] = "-0.05"
    else:
        del commission["previous_rate_periods"]
    rules_path = tmp_path / "policy.json"
    rules_path.write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(india_tds, "_RULES_PATH", rules_path)

    result = tax_crossfile.check_tax_crossfile_reconciliation(
        books_tds=[
            {"tds_section": "194H", "credit_date": day, "gross_amount": 100000, "tds_deducted": 0}
            for day in ("2024-09-30", "2024-10-01")
        ],
        default_currency="INR",
    )
    assert [(finding["tds_screen_date"], finding["excess_amount"]) for finding in result["findings"]] == [
        ("2024-10-01", "2000.00"),
    ]
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in result["coverage_limitations"])


def test_journal_movement_and_trial_balance_do_not_make_conflicting_balance_claims(tmp_path: Path) -> None:
    case = _case(tmp_path)
    journals = _input(case, "journals", [
        {"journal_id": "J-1", "date": "2026-04-30", "account": "HDFC Current Account", "credit": 250000},
        {"journal_id": "J-1", "date": "2026-04-30", "account": "Office Expense", "debit": 250000},
        {"journal_id": "J-2", "date": "2026-04-30", "account": "Office Expense", "debit": 500},
    ])
    trial = _input(case, "closing-trial-balance", [
        {"account_name": "HDFC Current Account", "account_type": "asset", "debit": 50000},
        {"account_name": "Capital", "account_type": "equity", "credit": 50000},
    ])
    forensic = _check(case, "forensics", "--journals", journals)
    controller = _check(case, "controller", "--trial-balance", trial)
    movement = next(f for f in forensic["findings"] if f["kind"] == "contra_natural_account_balance")
    assert movement["status"] == "unexplained_anomaly"
    assert movement["net_journal_movement"] == "-250000.00"
    assert movement.get("excess_amount") is None
    assert "closing balance" in movement["missing_evidence"][0].lower()
    assert any(f["kind"] == "unbalanced_journal_entry" for f in forensic["findings"])
    assert not any(f["kind"] == "contra_natural_account_balance" for f in controller["findings"])

    outputs = [
        _input(case, "forensic-result", forensic),
        _input(case, "controller-result", controller),
    ]
    result = _run("triage.py", "--case-dir", case, "--input", outputs[0], "--input", outputs[1])
    assert result.returncode == 0, result.stderr
    saved = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    lead = next(f for f in saved if f["check_kind"] == "contra_natural_account_balance")
    assert lead["financial_impact"] is None
    assert "Journal movement" in lead["title"]
    assert "250,000.00" in lead["summary"] or "250000.00" in lead["summary"]


def test_controller_checks_the_net_closing_balance_per_account_scope(tmp_path: Path) -> None:
    case = _case(tmp_path)
    trial = _input(case, "split-trial-balance", [
        {"entity_id": "E1", "account_code": "1001", "account_name": "Cash at Bank", "account_type": "asset", "debit": 300000},
        {"entity_id": "E1", "account_code": "1001", "account_name": "Cash at Bank", "account_type": "asset", "credit": 250000},
        {"entity_id": "E2", "account_code": "1001", "account_name": "Cash at Bank", "account_type": "asset", "debit": 5000},
        {"entity_id": "E2", "account_code": "1001", "account_name": "Cash at Bank", "account_type": "asset", "credit": 15000},
        {"entity_id": "E1", "account_code": "1100", "account_name": "Inventory", "account_type": "asset", "debit": 100000},
        {"entity_id": "E1", "account_code": "1100", "account_name": "Inventory", "account_type": "asset", "credit": 90000},
    ])
    result = _check(case, "controller", "--trial-balance", trial)
    contra = [f for f in result["findings"] if f["kind"] == "contra_natural_account_balance"]
    assert [(f["excess_amount"], {c["row"] for c in f["citations"]}) for f in contra] == [("10000.00", {3, 4})]
    assert not any(f["kind"] == "negative_inventory_balance" for f in result["findings"])
    assert any(f["kind"] == "trial_balance_out_of_balance" for f in result["findings"])


def test_conflicting_account_types_do_not_block_other_closing_checks(tmp_path: Path) -> None:
    case = _case(tmp_path)
    trial = _input(case, "type-conflict", [
        {"account_name": "Account with conflicting labels", "account_type": "asset", "credit": 50000},
        {"account_name": "Account with conflicting labels", "account_type": "liability", "credit": 2000},
        {"account_name": "Cash at Bank", "account_type": "asset", "credit": 5000},
    ])
    result = _check(case, "controller", "--trial-balance", trial)
    contra = [f for f in result["findings"] if f["kind"] == "contra_natural_account_balance"]
    assert [(f["account_name"], f["excess_amount"]) for f in contra] == [("Cash at Bank", "5000.00")]
    assert any(g["kind"] == "account_type_conflict" for g in result["coverage_limitations"])


def test_controller_nets_operating_expenses_from_a_separate_pnl_export(tmp_path: Path) -> None:
    case = _case(tmp_path)
    asset = {"account_name": "Computer Equipment", "account_type": "asset"}
    expense = {"account_name": "Operating Expense", "account_type": "expense"}
    current = _input(case, "current", [{**asset, "debit": 150000}])
    prior = _input(case, "prior", [{**asset, "debit": 50000}, {**expense, "debit": 100000}])
    pnl = _input(case, "pnl", [{**expense, "debit": 300000}, {**expense, "credit": 200000}])
    result = _check(
        case, "controller", "--trial-balance", current, "--prior-trial-balance", prior, "--pnl", pnl,
        "--flux-min-amount", "10000", "--capex-jump-pct", "10",
    )
    lead = next(f for f in result["findings"] if f["kind"] == "capex_opex_ratio_jump")
    assert lead["excess_amount"] == "100000.00"
    assert "26.67 pp" in lead["calculation"]
    assert {c["file"] for c in lead["citations"]} == {current.name, prior.name, pnl.name}


def test_incomplete_trial_balance_scope_leaves_independent_checks_running(tmp_path: Path) -> None:
    case = _case(tmp_path)
    trial = _input(case, "missing-book", [
        {"entity_id": "E1", "ledger_id": "A", "account_name": "Suspense", "account_type": "asset", "debit": 1500},
        {"entity_id": "E1", "account_name": "Capital", "account_type": "equity", "credit": 1000},
    ])
    result = _check(case, "controller", "--trial-balance", trial)
    assert any(gap["kind"] == "trial_balance_scope_unresolved" for gap in result["coverage_limitations"])
    assert not any(f["kind"] == "trial_balance_out_of_balance" for f in result["findings"])
    assert any(f["kind"] == "persistent_suspense_or_clearing_balance" for f in result["findings"])


def test_opposite_journal_movements_in_separate_entities_do_not_cancel(tmp_path: Path) -> None:
    case = _case(tmp_path)
    journal = _input(case, "separate-books", [
        {"entity_id": "E1", "ledger_id": "book", "journal_id": "1", "date": "2026-04-30",
         "account": "HDFC Current Account", "credit": 100000},
        {"entity_id": "E2", "ledger_id": "book", "journal_id": "1", "date": "2026-04-30",
         "account": "HDFC Current Account", "debit": 100000},
    ])
    result = _check(case, "forensics", "--journals", journal)
    leads = [f for f in result["findings"] if f["kind"] == "contra_natural_account_balance"]
    assert [(f["net_journal_movement"], [c["row"] for c in f["citations"]]) for f in leads] == [
        ("-100000.00", [1]),
    ]


@pytest.mark.parametrize("overlap", ["same-reference-only", "same-bank-rows", "changed-snapshot"])
def test_triage_merges_overpayment_only_when_duplicate_proves_the_same_payment(
    tmp_path: Path, overlap: str,
) -> None:
    case = _case(tmp_path)
    invoice = {"invoice_id": "A1", "invoice_no": "A1", "vendor_id": "V1", "amount": 500, "date": "2026-04-01"}
    invoices = _input(case, "billed", [invoice])
    payment = {"invoice_ref": "A1", "invoice_no": "A1", "vendor_id": "V1", "amount": 500, "date": "2026-04-02"}
    paid_rows = [{**payment, "payment_id": "P1"}, {**payment, "payment_id": "P2"}]
    payments = _input(case, "paid", paid_rows)
    duplicate_input = _input(case, "books", [invoice, {**invoice, "invoice_id": "A2"}]) if overlap == "same-reference-only" else payments
    duplicate = _check(case, "duplicates", "--input", duplicate_input)
    if overlap == "changed-snapshot":
        paid_rows[0]["note"] = "Updated export"
        _input(case, "paid", paid_rows)
    match = _check(case, "match", "--invoices", invoices, "--payments", payments)
    assert duplicate["findings"][0]["excess_amount"] == match["findings"][0]["excess_amount"] == "500.00"
    duplicate_result = _input(case, "duplicate-result", duplicate)
    result = _run(
        "triage.py", "--case-dir", case, "--input", duplicate_result, "--input", duplicate_result,
        "--input", _input(case, "match-result", match),
    )
    assert result.returncode == 0, result.stderr
    findings = json.loads(result.stdout)["findings"]
    substantive = [f for f in findings if f["status"] != "insufficient_evidence"]
    assert sorted(f["check_kind"] for f in substantive) == (
        ["exact_duplicate_invoice_or_payment"] if overlap == "same-bank-rows" else ["exact_duplicate_invoice_or_payment", "overpayment"]
    )
    if overlap == "same-bank-rows":
        assert {c["file"] for c in substantive[0]["citations"]} == {invoices.name, payments.name}
        assert "overpayment =" in substantive[0]["summary"]


@pytest.mark.parametrize("interrupted", [False, True], ids=["locked", "interrupted"])
def test_excel_write_failure_leaves_reviewable_markdown_and_blocks_stale_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], interrupted: bool,
) -> None:
    case = _case(tmp_path)
    args = ["report", "--case-dir", str(case), "--xlsx"]
    generated = _run("case_manager.py", *args)
    assert generated.returncode == 0, generated.stderr
    report_file = case / "reports" / "isolation-report.md"
    excel_file = report_file.with_suffix(".xlsx")
    old_excel = excel_file.read_bytes()
    saved_findings = (case / "findings.json").read_bytes()

    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager
    import export_excel

    def locked_workbook(*args: Any, **kwargs: Any) -> None:
        if interrupted:
            raise KeyboardInterrupt
        raise PermissionError("workbook is locked")

    with monkeypatch.context() as patch:
        patch.setattr(export_excel, "write_multi_sheet_xlsx", locked_workbook)
        if interrupted:
            with pytest.raises(KeyboardInterrupt):
                case_manager.main(args)
        else:
            assert case_manager.main(args) == 2
    if not interrupted:
        output = capsys.readouterr()
        assert output.out, output.err
        partial = json.loads(output.out)
        assert partial["status"] == "partial_report"
        assert partial["xlsx_status"] == "failed" and "workbook is locked" in partial["xlsx_error"]
        assert Path(partial["report_path"]) == report_file and "xlsx_path" not in partial
    assert report_file.is_file() and excel_file.read_bytes() == old_excel
    assert (case / "findings.json").read_bytes() == saved_findings

    automatic = _run("review_report.py", "--case-dir", case)
    issue = "xlsx_export_incomplete" if interrupted else "xlsx_export_failed"
    assert automatic.returncode == 1 and issue in automatic.stdout
    if interrupted:
        explicit = _run("review_report.py", "--case-dir", case, "--xlsx", excel_file)
        assert explicit.returncode == 1 and issue in explicit.stdout
    markdown = _run("review_report.py", "--case-dir", case, "--markdown-only")
    assert markdown.returncode == 0, markdown.stdout or markdown.stderr
    markdown_result = json.loads(markdown.stdout)
    assert markdown_result["passed"] and markdown_result["xlsx_path"] is None

    retry = _run("case_manager.py", *args)
    assert retry.returncode == 0 and json.loads(retry.stdout)["status"] == "reported"
    assert _run("review_report.py", "--case-dir", case).returncode == 0


def test_case_lock_excludes_live_writer_and_recovers_after_process_exit(tmp_path: Path) -> None:
    case = _case(tmp_path)
    holder = subprocess.Popen(
        [sys.executable, "-B", "-c",
         "import sys; from pathlib import Path; from case_manager import dir_lock\n"
         "with dir_lock(Path(sys.argv[1])):\n"
         "    with dir_lock(Path(sys.argv[1])):\n"
         "        print('locked', flush=True); sys.stdin.read()\n", str(case)],
        cwd=SCRIPTS, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    contender = [
        sys.executable, "-B", "-c",
        "import sys; from pathlib import Path; from case_manager import dir_lock\n"
        "with dir_lock(Path(sys.argv[1]), timeout_sec=0.25): print('entered')\n", str(case),
    ]
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "locked"
        lock_path = case / ".findet.lock"
        aged = time.time() - 61
        os.utime(lock_path, (aged, aged))
        busy = subprocess.run(contender, cwd=SCRIPTS, timeout=5, capture_output=True, text=True)
        assert busy.returncode != 0 and "Timed out waiting for workspace lock" in busy.stderr
        # A dead owner must release the lock even while the file is fresh.
        os.utime(lock_path, None)
    finally:
        holder.kill()
        holder.communicate(timeout=5)
    recovered = subprocess.run(contender, cwd=SCRIPTS, timeout=5, capture_output=True, text=True)
    assert recovered.returncode == 0 and recovered.stdout.strip() == "entered"


@pytest.mark.parametrize("journal_committed", [False, True], ids=["before-journal", "after-journal"])
def test_retrying_interrupted_follow_up_keeps_one_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, journal_committed: bool,
) -> None:
    case = _case(tmp_path)
    command = ("record-input", "--case-dir", case, "--kind", "follow_up", "--text", "Review the payment evidence")
    retry_command = (*command, "--request-key", "chat-message-123") if journal_committed else command
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager

    append = case_manager._append_jsonl

    def interrupt(path: Path, record: dict[str, Any]) -> None:
        if record.get("action") == "record_input":
            if journal_committed:
                append(path, record)
            raise KeyboardInterrupt
        append(path, record)

    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "_append_jsonl", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, retry_command)))
    retry = _run("case_manager.py", *retry_command)
    assert retry.returncode == 0 and json.loads(retry.stdout)["id"] == "INP-002"
    gaps = _run("case_manager.py", "check-gaps", "--case-dir", case, "--json")
    assert [gap["id"] for gap in json.loads(gaps.stdout)["gaps"] if gap["kind"] == "untracked_follow_up"] == ["INP-002"]
    journal = [json.loads(line) for line in (case / "investigation-log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["input_id"] for row in journal if row.get("action") == "record_input"] == ["INP-002"]
    if journal_committed:
        conflict = _run("case_manager.py", *retry_command, "--text", "Different user message")
        assert conflict.returncode != 0 and "request key" in conflict.stderr.lower()
    separate_message = _run("case_manager.py", *command)
    assert separate_message.returncode == 0 and json.loads(separate_message.stdout)["id"] == "INP-003"


def test_evidence_registration_records_only_committed_root_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = _case(tmp_path / "private")
    local = _input(case, "local", [])
    external = tmp_path / "external.json"
    external.write_text("[]", encoding="utf-8")
    command = ("add-evidence", "--case-dir", case, "--source-owner", "Accounts", "--period", "2026-04",
               "--independence", "internal_accounting")
    assert _run("case_manager.py", *command, "--file", local, "--evidence-id", "EV-001").returncode == 0
    journal = case / "investigation-log.jsonl"
    manifest = case / "evidence-manifest.json"
    before = (journal.read_bytes(), manifest.read_bytes())
    rejected = _run("case_manager.py", *command, "--file", external, "--authorize-root", "--evidence-id", "EV-001")
    assert rejected.returncode != 0 and "Duplicate evidence_id" in rejected.stderr
    assert (journal.read_bytes(), manifest.read_bytes()) == before

    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager

    append = case_manager._append_jsonl

    def interrupt(path: Path, record: dict[str, Any]) -> None:
        if record.get("action") == "add_evidence":
            raise KeyboardInterrupt
        append(path, record)

    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "_append_jsonl", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, (*command, "--file", external, "--authorize-root"))))
    saved = json.loads(manifest.read_bytes())
    assert len(saved["evidence"]) == 2 and len(saved["authorized_roots"]) == 2
    assert journal.read_bytes() == before[0]

    accepted = _run("case_manager.py", *command, "--file", external, "--authorize-root")
    assert accepted.returncode == 0, accepted.stderr
    registered = json.loads(accepted.stdout)
    assert registered["evidence_id"] == saved["evidence"][1]["evidence_id"]
    assert json.loads(manifest.read_bytes())["authorized_roots"] == saved["authorized_roots"]
    entry = json.loads(journal.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["action"] == "add_evidence" and entry["evidence_id"] == registered["evidence_id"]
    assert entry["authorized_root"] in json.loads(manifest.read_bytes())["authorized_roots"]


def test_jsonl_unicode_separators_preserve_user_text_and_source_row(tmp_path: Path) -> None:
    case = _case(tmp_path)
    note = "First paragraph\u2028next line\u2029last paragraph\u0085end"
    source = tmp_path / "invoices.ndjson"
    rows = [{"invoice_id": "INV-001", "date": "2026-04-01", "amount": "100", "memo": note},
            {"invoice_id": "INV-002", "date": "2026-04-02", "amount": "200", "memo": "Second invoice"}]
    source.write_bytes(("\r\n\r\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\r\n").encode("utf-8"))
    command = ("--case-dir", case)
    recorded = _run("case_manager.py", "record-input", *command, "--kind", "constraint", "--text", note)
    assert recorded.returncode == 0
    resume = _run("case_manager.py", "resume", *command, "--json")
    assert resume.returncode == 0, resume.stderr
    assert json.loads(resume.stdout)["active_constraints"][0]["text"] == note
    registered = _run("case_manager.py", "add-evidence", *command, "--file", source, "--source-owner", "Accounts",
                      "--period", "2026-04", "--independence", "internal_accounting")
    assert registered.returncode == 0 and json.loads(registered.stdout)["row_count"] == 2
    mapped = _run("map_table.py", "inspect", "--input", source)
    assert mapped.returncode == 0 and json.loads(mapped.stdout)["total_rows"] == 2
    assert _check(case, "duplicates", "--input", source)["input_summary"]["total_records"] == 2
    finding = _input(case, "finding", {
        "id": "F-001", "title": "Follow up on second invoice", "status": "unexplained_anomaly",
        "evidence_confidence": "low", "summary": "The second invoice needs a payment reference.",
        "alternative_explanations": ["The reference may be in a different export."],
        "citations": [{"file": str(source), "row": 3, "record_id": "INV-002"}],
    })
    assert _run("case_manager.py", "upsert-finding", *command, "--json-file", finding).returncode == 0
    assert _run("case_manager.py", "report", *command).returncode == 0
    reviewed = _run("review_report.py", *command, "--markdown-only")
    assert reviewed.returncode == 0, reviewed.stdout or reviewed.stderr


def test_interrupted_journal_update_preserves_previous_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = _case(tmp_path)
    path = case / "investigation-log.jsonl"
    before = path.read_bytes()
    command = ("log", "--case-dir", case, "--action", "analysis", "--summary", "Review intake")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager
    import finmath

    replace = finmath._os_replace_with_retry

    def interrupt(staged: Path, target: Path) -> None:
        if target == path.resolve():
            assert staged.read_bytes().startswith(before)
            raise KeyboardInterrupt
        replace(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(finmath, "_os_replace_with_retry", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, command)))
    assert path.read_bytes() == before
    assert not list(case.glob(".investigation-log.jsonl.*.tmp"))
    assert _run("case_manager.py", *command).returncode == 0
    history = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert [row["action"] for row in history] == ["init", "analysis"]


@pytest.mark.parametrize("filename", ["findings.json", "evidence-manifest.json"])
def test_interrupted_initialization_retries_without_duplicate_case_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str,
) -> None:
    case = tmp_path / "case"
    command = ("init", "--case-dir", case, "--case-id", "interrupted", "--title", "Interrupted setup",
               "--concern", "Payment proof", "--period", "2026-04", "--business", "Synthetic company",
               "--objective", "Exercise case creation", "--authorized-root", tmp_path)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager

    write = case_manager._atomic_write_json

    def interrupt(path: Path, document: dict[str, Any]) -> None:
        if path.name == filename:
            raise KeyboardInterrupt
        write(path, document)

    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "_atomic_write_json", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, command)))
    assert _run("case_manager.py", "resume", "--case-dir", case).returncode != 0
    different = _run("case_manager.py", *command, "--concern", "Different investigation")
    assert different.returncode != 0
    retried = _run("case_manager.py", *command)
    assert retried.returncode == 0, retried.stderr
    assert _run("case_manager.py", *command).returncode != 0
    resume = _run("case_manager.py", "resume", "--case-dir", case, "--json")
    state = json.loads(resume.stdout)
    assert state["journal_entries"] == state["user_inputs_count"] == 1
    assert state["gap_summary"]["ready_for_checkpoint"]


@pytest.mark.parametrize("committed", [False, True], ids=["before-replace", "after-replace"])
def test_feedback_history_and_finding_share_the_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, committed: bool,
) -> None:
    case = _case(tmp_path)
    finding = _input(case, "finding", {
        "id": "F-001", "title": "Payment receipt needed", "status": "insufficient_evidence",
        "evidence_confidence": "low", "summary": "The payment record is incomplete.",
        "alternative_explanations": ["The payment receipt may be filed separately."],
    })
    command = ("--case-dir", case)
    assert _run("case_manager.py", "upsert-finding", *command, "--json-file", finding).returncode == 0
    legacy = case / "feedback.jsonl"
    legacy_history = json.dumps({
        "finding_id": "F-001", "outcome": "dismissed", "timestamp": "2026-04-01T00:00:00Z",
        "explanation": "Earlier review", "verification_basis": "Archived source",
    }) + "\n"
    legacy.write_text(legacy_history, encoding="utf-8")
    assert _run("case_manager.py", "report", *command, "--xlsx").returncode == 0
    assert _run("review_report.py", *command).returncode == 0

    monkeypatch.syspath_prepend(str(SCRIPTS))
    import case_manager

    write = case_manager._atomic_write_json

    def interrupt(path: Path, document: dict[str, Any]) -> None:
        if path.name == "findings.json":
            if committed:
                write(path, document)
            raise KeyboardInterrupt
        write(path, document)

    feedback = ("feedback", *command, "--finding-id", "F-001", "--outcome", "confirmed",
                "--explanation", "Receipt still needed\n## File search result", "--verification-basis", "Reviewed current file index")
    with monkeypatch.context() as patch:
        patch.setattr(case_manager, "_atomic_write_json", interrupt)
        with pytest.raises(KeyboardInterrupt):
            case_manager.main(list(map(str, feedback)))

    state = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"][0]
    assert state.get("feedback_outcome") == ("confirmed" if committed else None)
    resume = _run("case_manager.py", "resume", *command, "--json")
    assert json.loads(resume.stdout)["feedback_entries"] == 1 + committed
    if committed:
        stale = _run("review_report.py", *command, "--markdown-only", "--allow-open-tasks")
        assert stale.returncode == 1 and "feedback_report_drift" in stale.stdout

    first = _run("case_manager.py", *feedback)
    second = _run("case_manager.py", *feedback)
    assert first.returncode == second.returncode == 0 and first.stdout == second.stdout
    assert json.loads(first.stdout)["explanation"] == "Receipt still needed\n## File search result"
    assert legacy.read_text(encoding="utf-8") == legacy_history
    resume = _run("case_manager.py", "resume", *command, "--json")
    assert json.loads(resume.stdout)["feedback_entries"] == 2
    assert _run("case_manager.py", "report", *command, "--xlsx").returncode == 0
    assert _run("review_report.py", *command).returncode == 0


@pytest.mark.parametrize("contents", [None, "{", "{}"], ids=["missing", "broken-json", "missing-record-list"])
def test_invalid_case_state_blocks_both_report_formats(tmp_path: Path, contents: str | None) -> None:
    case = _case(tmp_path)
    findings = case / "findings.json"
    if contents is None:
        findings.unlink()
    else:
        findings.write_text(contents, encoding="utf-8")
    for script, extra in (("case_manager.py", ("report", "--xlsx")), ("export_excel.py", ())):
        finished = _run(script, *extra, "--case-dir", case)
        assert finished.returncode == 2
    assert not any((case / "reports").iterdir())


def test_markdown_and_excel_cannot_share_an_output_file(tmp_path: Path) -> None:
    case = _case(tmp_path)
    path = case / "reports" / "same-file.xlsx"
    result = _run("case_manager.py", "report", "--case-dir", case, "--out", path, "--xlsx")
    assert result.returncode == 2
    assert not path.exists()


def test_three_decimal_fx_impact_survives_paired_report_and_review(tmp_path: Path) -> None:
    case = _case(tmp_path)
    source = tmp_path / "fx.csv"
    source.write_text("record_id,fc_amount,closing_rate,booked_home_amount\nF1,1,1.2345,KWD 1.234\n", encoding="utf-8")
    scope = ("--case-dir", case)
    commands: tuple[tuple[str | Path, ...], ...] = (
        ("case_manager.py", "add-evidence", *scope, "--file", source, "--source-owner", "Accounts",
         "--period", "2026-04", "--independence", "internal_accounting"),
        ("verify_checks.py", "treasury-audit", *scope, "--fx-open-items", source, "--default-currency", "KWD",
         "--tolerance", "0", "--out", case / "working" / "fx.json"),
        ("triage.py", *scope, "--input", case / "working" / "fx.json"),
        ("case_manager.py", "report", *scope, "--xlsx"),
    )
    for script, *arguments in commands:
        run = _run(str(script), *arguments)
        assert run.returncode == 0, run.stdout + run.stderr
    report = case / "reports" / "isolation-report.md"
    assert report.read_text(encoding="utf-8").count("KWD 0.001") >= 2
    summary = case / "working" / "fx-summary.md"
    summary.write_text("The flagged impact is KWD 0.001.\nTry 2 files and review the top 5 rows.\n", encoding="utf-8")
    approved = _run("review_report.py", *scope, "--summary-file", summary)
    assert approved.returncode == 0, approved.stdout + approved.stderr

    for incorrect in ("KWD 0.00", "KWD 0.001e3", "BRL 987654321.89", "25,148.13 UAH"):
        summary.write_text(f"The flagged impact is {incorrect}.\n", encoding="utf-8")
        rejected = _run("review_report.py", *scope, "--summary-file", summary)
        assert rejected.returncode == 1, rejected.stdout + rejected.stderr
        assert "ungrounded_summary_amount" in rejected.stdout

    original_report = report.read_text(encoding="utf-8")
    for incorrect in ("KWD 0.00", "KWD 0.001e3"):
        report.write_text(original_report.replace("KWD 0.001", incorrect), encoding="utf-8")
        rejected = _run("review_report.py", *scope)
        assert rejected.returncode == 1, rejected.stdout + rejected.stderr
        assert "report_impact_mismatch" in rejected.stdout


def test_tampered_evidence_blocks_both_review_modes(tmp_path: Path) -> None:
    case = _case(tmp_path)
    source = tmp_path / "payments.csv"
    source.write_text("record_id,date,amount,currency\nP1,2026-04-01,500,INR\n", encoding="utf-8")
    registered = _run(
        "case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
        "--source-owner", "Bank", "--period", "2026-04", "--independence", "independent_financial",
    )
    assert registered.returncode == 0, registered.stderr
    _check(case, "duplicates", "--input", source)
    assert _run("case_manager.py", "report", "--case-dir", case, "--xlsx").returncode == 0
    assert _run("review_report.py", "--case-dir", case).returncode == 0

    source.write_text("record_id,date,amount,currency\nP1,2026-04-01,5,INR\n", encoding="utf-8")
    for extra in ((), ("--markdown-only",)):
        result = _run("review_report.py", "--case-dir", case, *extra)
        assert result.returncode == 1
        assert any(issue["kind"] == "evidence_integrity" for issue in json.loads(result.stdout)["errors"])


@pytest.mark.parametrize(("script", "extra"), [("case_manager.py", ("report",)), ("export_excel.py", ())])
def test_report_output_cannot_replace_live_case_state(tmp_path: Path, script: str, extra: tuple[str, ...]) -> None:
    case = _case(tmp_path)
    findings = case / "findings.json"
    original = findings.read_bytes()
    result = _run(script, *extra, "--case-dir", case, "--out", findings)
    assert result.returncode == 2
    assert findings.read_bytes() == original
    assert _run("case_manager.py", "report", "--case-dir", case, "--xlsx").returncode == 0


def test_damaged_workbook_input_leaves_markdown_reviewable(tmp_path: Path) -> None:
    case = _case(tmp_path)
    broken = case / "working" / "gst-export.json"
    broken.write_text("{", encoding="utf-8")
    result = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "partial_report"
    assert _run("review_report.py", "--case-dir", case, "--markdown-only").returncode == 0
    assert _run("review_report.py", "--case-dir", case).returncode == 1


def test_missing_companion_after_success_blocks_paired_review(tmp_path: Path) -> None:
    case = _case(tmp_path)
    result = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert result.returncode == 0, result.stderr
    Path(json.loads(result.stdout)["xlsx_path"]).unlink()
    paired = _run("review_report.py", "--case-dir", case)
    assert paired.returncode == 1 and "missing_xlsx" in paired.stdout
    assert _run("review_report.py", "--case-dir", case, "--markdown-only").returncode == 0
