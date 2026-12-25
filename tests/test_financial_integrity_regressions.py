from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from checks.discrepancies import check_amount_qty_rate
from checks.finance_ops import check_cfo_cashflow_forecast, check_finance_ops_summary
from checks.forensics import check_forensic_red_flags
from checks.gst_reconcile import check_gst_itc_reconciliation
from checks.matching import check_invoice_payment_matching
from finmath import FinDataError, load_records, parse_decimal, resolve_currency


def run_cli(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO / "scripts" / f"{script}.py"), *map(str, args)],
        check=False, capture_output=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def run_json(script: str, *args: str | Path) -> dict[str, Any]:
    result = run_cli(script, *args)
    assert result.stdout, result.stderr
    response = json.loads(result.stdout)
    assert isinstance(response, dict)
    return response

class TestFinancialIntegrityRegressions(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    def test_discrepancies_scope_reused_po_and_item_to_vendor(self) -> None:
        invoices = self.tmp_path / "lines.csv"
        orders = self.tmp_path / "orders.csv"
        receipts = self.tmp_path / "receipts.csv"
        invoice_header = "invoice_id,po_id,item_code,vendor_id,qty,unit_price,line_total,currency\n"
        invoice_b = "INV-B,PO-1,ITEM-1,B,10,120,1200,INR\n"
        receipt_header = "po_id,item_code,vendor_id,received_qty,currency\n"
        invoices.write_text(invoice_header + "INV-A,PO-1,ITEM-1,A,10,120,1200,INR\n" + invoice_b, encoding="utf-8")
        orders.write_text(
            "po_id,item_code,vendor_id,qty,unit_price,currency\n"
            "PO-1,ITEM-1,A,5,100,INR\nPO-1,ITEM-1,B,15,120,INR\n", encoding="utf-8",
        )
        receipts.write_text(receipt_header + "PO-1,ITEM-1,A,5,INR\nPO-1,ITEM-1,B,15,INR\n", encoding="utf-8")
        args = ("discrepancies", "--invoice-lines", invoices, "--po-lines", orders, "--goods-receipts", receipts)

        result = run_json("verify_checks", *args)
        assert {finding["kind"]: finding["excess_amount"] for finding in result["findings"]} == {
            "rate_overbilling": "200.00",
            "quantity_overbilling_vs_delivery": "500.00",
            "quantity_overbilling_vs_po": "500.00",
        }
        expected_sources = {
            "rate_overbilling": {(invoices.name, 2), (orders.name, 2)},
            "quantity_overbilling_vs_delivery": {(invoices.name, 2), (orders.name, 2), (receipts.name, 2)},
            "quantity_overbilling_vs_po": {(invoices.name, 2), (orders.name, 2)},
        }
        for finding in result["findings"]:
            assert finding["vendor_key"] == "ID:A"
            assert {(Path(source["file"]).name, source["row"]) for source in finding["citations"]} == expected_sources[finding["kind"]]
        assert not result["lookalikes_filtered"]

        invoices.write_text(invoice_header + "INV-A,PO-1,ITEM-1,A,5,100,500,INR\n" + invoice_b, encoding="utf-8")
        assert not run_json("verify_checks", *args)["findings"]

        invoices.write_text(invoice_header + "INV-A,PO-1,ITEM-1,A,10,120,1200,INR\n" + invoice_b, encoding="utf-8")
        receipts.write_text(
            receipt_header + "PO-1,ITEM-1,A,5,INR\nPO-1,ITEM-1,B,15,INR\nPO-1,ITEM-1,,5,INR\n", encoding="utf-8",
        )
        incomplete = run_json("verify_checks", *args)
        assert {finding["kind"] for finding in incomplete["findings"]} == {"rate_overbilling", "quantity_overbilling_vs_po"}
        assert any(limit["kind"] == "ambiguous_purchase_item_ownership" for limit in incomplete["coverage_limitations"])

        # The same two scoped trades remain valid when vendor B uses a different currency.
        for path in (invoices, orders, receipts):
            content = path.read_text(encoding="utf-8")
            path.write_text(
                "".join(line.replace("INR", "USD") if ",B," in line else line for line in content.splitlines(keepends=True)),
                encoding="utf-8",
            )
        assert run_json("verify_checks", *args)["findings"] == incomplete["findings"]

    def test_ar_receipt_does_not_assign_a_reused_invoice_number_to_last_customer(self) -> None:
        receipts = self.tmp_path / "ar_receipts.csv"
        invoices = self.tmp_path / "ar_invoices.csv"
        receipts.write_text("customer_id,invoice_id,amount,posted_by,currency\nA,INV-1,25000,CLERK1,INR\n", encoding="utf-8")
        header = "invoice_id,customer_id,currency\n"
        first = "INV-1,A,INR\n"
        second = "INV-1,B,INR\n"
        args = ("ar-close", "--ar-receipts", receipts, "--ar-invoices", invoices)

        for rows in (first + second, second + first):
            invoices.write_text(header + rows, encoding="utf-8")
            result = run_json("verify_checks", *args)
            assert not result["findings"]
            assert any(limit["kind"] == "unresolved_ar_receipt_allocation" for limit in result["coverage_limitations"])

        invoices.write_text(header + second, encoding="utf-8")
        findings = run_json("verify_checks", *args)["findings"]
        assert len(findings) == 1
        finding = findings[0]
        assert (finding["kind"], finding["excess_amount"], finding["currency"]) == ("customer_receipt_lapping", "25000.00", "INR")
        assert {(Path(source["file"]).name, source["row"]) for source in finding["citations"]} == {
            (receipts.name, 2), (invoices.name, 2),
        }

        invoices.write_text(header + first, encoding="utf-8")
        clean = run_json("verify_checks", *args)
        assert not clean["findings"]
        assert not clean["coverage_limitations"]

    def test_original_file_and_physical_csv_rows(self) -> None:
        tmp_path = self.tmp_path
        source = tmp_path / "bank.csv"
        contents = 'date,amount,memo\n2026-01-01,10,"first\nline"\n2026-01-02,20,last\n'
        source.write_text(contents, encoding="utf-8")
        result = run_cli("map_table", "map", "--input", source, "--out", source, "--columns-json", '{"amount":"amount"}')
        assert result.returncode == 2
        assert source.read_text(encoding="utf-8") == contents
        assert [row["_source_row"] for row in load_records(source)] == [2, 4]
        output = tmp_path / "mapped.csv"
        run_json("map_table", "map", "--input", source, "--out", output, "--columns-json", '{"amount":"amount"}')
        assert [row["_source_row"] for row in load_records(output)] == [2, 4]
        source.write_text("Date,Amount,Amount\n2026-01-01,10000,10\n", encoding="utf-8")
        with self.assertRaisesRegex(FinDataError, "Duplicate column"):
            load_records(source)
        assert run_cli("map_table", "map", "--input", source, "--out", output, "--columns-json", '{"amount":"Amount"}').returncode == 2


    def test_amount_grouping_and_currency(self) -> None:
        assert parse_decimal("₹1,23,456.78") == Decimal("123456.78")
        for value in ("12,34", "1.23,45", "EUR 1.234,56"):
            with self.assertRaisesRegex(FinDataError, "digit grouping"):
                parse_decimal(value)
        with self.assertRaisesRegex(FinDataError, "conflicts"):
            resolve_currency({"amount": "USD 100", "currency": "INR"})

    def test_map_retains_amount_currency_before_sign_normalization(self) -> None:
        source = self.tmp_path / "bank.csv"
        output = self.tmp_path / "mapped.csv"
        source.write_text("Value,Mode,Ccy\nUSD 100,DR,INR\n", encoding="utf-8")
        flags = ("map", "--input", source, "--out", output, "--amount-col", "Value", "--dr-cr-col", "Mode")
        conflict = run_cli("map_table", *flags, "--columns-json", '{"currency":"Ccy"}')
        assert conflict.returncode == 2 and "Conflicting amount currencies" in conflict.stderr
        run_json("map_table", *flags, "--columns-json", '{"record_type":"Mode"}', "--default-currency", "INR")
        assert load_records(output)[0]["currency"] == "USD"
        source.write_text("Debit,Credit\nUSD 100,INR 100\n", encoding="utf-8")
        result = run_cli("map_table", "map", "--input", source, "--out", output, "--debit-col", "Debit", "--credit-col", "Credit",
                         "--columns-json", '{"label":"Debit"}')
        assert result.returncode == 2 and "Conflicting amount currencies" in result.stderr


    def test_forecast_ignores_post_cutoff_bank_and_invoice_records(self) -> None:
        bank = [
            {"date": "2025-12-25", "amount": "100", "currency": "INR"},
            {"date": "2026-01-01", "amount": "100", "currency": "INR"},
            {"date": "2026-01-08", "direction": "outflow", "amount": "900", "currency": "INR"},
        ]
        invoices = [
            {"date": "2026-01-01", "due_date": "2026-01-10", "amount": "50", "ledger_side": "AP", "currency": "INR"},
            {"date": "2026-01-02", "due_date": "2026-01-10", "amount": "500", "ledger_side": "AP", "currency": "INR"},
        ]
        result = check_cfo_cashflow_forecast(bank, open_invoices=invoices, cash_balance=Decimal("1000"), as_of_date="2026-01-01")
        inr = result["input_summary"]["currency_summary"]["INR"]
        assert inr["runway_weeks"] == "10.0"
        assert inr["open_ap_upcoming"] == "50.00"

        multi_currency = [*bank[:2], {"date": "2026-01-01", "amount": "9999", "currency": "USD"}]
        with self.assertRaisesRegex(FinDataError, "explicit currency"):
            check_cfo_cashflow_forecast(multi_currency, cash_balance=Decimal("1000"), as_of_date="2026-01-01")
        balances = check_cfo_cashflow_forecast(
            multi_currency, cash_balance=Decimal("1000"), as_of_date="2026-01-01", default_currency="INR",
        )["input_summary"]["currency_summary"]
        assert balances["INR"]["runway_weeks"] == "10.0"
        assert balances["USD"]["runway_weeks"] is None
        with self.assertRaisesRegex(FinDataError, "Opening cash must be dated"):
            check_cfo_cashflow_forecast(bank, cash_balance="1000", cash_balance_date="2025-12-31", as_of_date="2026-01-01")


    def test_gst_reused_invoice_dates_do_not_collapse_or_cross_match(self) -> None:
        row = {"supplier_gstin": "29AABCS1234E1ZP", "invoice_no": "INV-001", "date": "2026-03-20",
               "taxable_value": "100", "igst": "18", "invoice_value": "118"}
        earlier = {**row, "date": "2025-03-20"}
        combined = {**row, "taxable_value": "200", "igst": "36", "invoice_value": "236"}
        for portal in ([earlier, row], [row, earlier]):
            result = check_gst_itc_reconciliation([combined], portal)
            self.assertEqual(result["input_summary"]["exact_matches"], 0)
            self.assertEqual(result["input_summary"]["mismatches_count"], 1)
            self.assertEqual(result["input_summary"]["in_gstr2b_missing_in_books_count"], 1)
            ambiguous = check_gst_itc_reconciliation([{**row, "date": ""}], portal)
            self.assertEqual(ambiguous["input_summary"]["exact_matches"], 0)
            self.assertIn("gst_invoice_date_ambiguous", {g["kind"] for g in ambiguous["coverage_limitations"]})
            self.assertFalse(ambiguous["findings"])
        paired = check_gst_itc_reconciliation([combined, earlier], [earlier, row, row])
        self.assertEqual(paired["input_summary"]["exact_matches"], 2)
        self.assertFalse(paired["findings"])
        different_dates = check_gst_itc_reconciliation([row], [{**row, "date": "2026-03-21"}])
        self.assertFalse(different_dates["findings"])
        self.assertIn("gst_invoice_date_ambiguous", {g["kind"] for g in different_dates["coverage_limitations"]})

    def test_rule37_requires_evidence_of_full_settlement(self) -> None:
        invoice = {
            "gstin": "27ABCDE1234F1Z5", "invoice_no": "I1", "date": "2025-01-01", "currency": "INR",
            "taxable_value": "900", "igst": "100", "invoice_value": "1000", "vendor_name": "Acme Supplies",
        }
        pay = {
            "date": "2025-03-01", "amount": "900", "currency": "INR", "gstin": invoice["gstin"],
            "invoice_no": "I1", "vendor_name": invoice["vendor_name"],
        }
        for tds, expected in (("0", "10.00"), ("100", "0.00")):
            result = check_gst_itc_reconciliation(
                [invoice], [invoice], payments=[{**pay, "tds_amount": tds}], as_of_date="2025-08-01",
                default_currency="INR", verify_gstin_checksum=False,
            )
            assert result["input_summary"]["total_rule37_180d_itc_risk"] == expected


    def test_net_reversal_of_reference_linked_installments(self) -> None:
        invoice = {"invoice_id": "I1", "vendor_id": "V1", "date": "2026-01-01", "amount": "100", "currency": "INR"}
        payments = [
            {"payment_id": f"P{i}", "invoice_ref": "I1", "vendor_id": "V1", "date": f"2026-01-0{i + 1}", "amount": amount, "currency": "INR"}
            for i, amount in enumerate(["60", "40", "-100"], 1)
        ]
        summary = check_invoice_payment_matching([invoice], payments)["input_summary"]
        assert summary["unmatched_open_invoices"] == 1
        assert summary["unapplied_payment_reversals"] == 0


    def test_spend_receipts_cashless_and_currency_isolation(self) -> None:
        rows = [
            {"vendor_name": "Supplier", "date": "2026-01-01", "amount": "12500", "currency": "INR", "payment_mode": "Cashless UPI"},
            {"customer_name": "Buyer", "date": "2026-01-02", "amount": "200000", "currency": "USD", "payment_mode": "Cash", "dr_cr": "CR"},
        ]
        result = check_finance_ops_summary(rows, cash_daily_limit=Decimal("10000"), default_currency="INR")
        assert result["input_summary"]["monthly_totals"] == {"INR": {"2026-01": "12500.00"}}
        assert not result["findings"]


    def test_invoice_footing_scopes_vendor_identity(self) -> None:
        lines = [
            {"invoice_id": "I1", "vendor_id": vendor, "qty": "1", "unit_price": amount, "line_total": amount, "currency": "INR"}
            for vendor, amount in (("V1", "100"), ("V2", "200"))
        ]
        headers = [{**line, "amount": line["line_total"]} for line in lines]
        result = check_amount_qty_rate(lines, invoices=headers)
        assert not result["findings"]


    def test_journal_reversal_requires_inverse_postings_and_separate_dates(self) -> None:
        def row(journal: str, day: str, account: str, debit: str = "0", credit: str = "0") -> dict[str, str]:
            return {"journal_id": journal, "date": day, "account": account, "debit": debit, "credit": credit, "currency": "INR"}

        rows = [
            row("J1", "2026-01-31", "Accrued wages", debit="100000"),
            row("J1", "2026-01-31", "Cash", credit="100000"),
            row("J2", "2026-02-01", "Office equipment", debit="100000"),
            row("J2", "2026-02-01", "Accrued wages", credit="100000"),
            row("J3", "2026-01-01", "Supplies", debit="100"),
            row("J3", "2026-01-02", "Cash", credit="100"),
        ]
        findings = check_forensic_red_flags(journals=rows)["findings"]
        assert sum(item["kind"] == "unbalanced_journal_entry" for item in findings) == 2
        assert not any(item["kind"] == "period_end_reversing_journal" for item in findings)
        rows[2]["account"] = "Cash"
        findings = check_forensic_red_flags(journals=rows)["findings"]
        assert sum(item["kind"] == "period_end_reversing_journal" for item in findings) == 1


    def test_duckdb_profile_groups_by_actual_currency_and_date(self) -> None:
        tmp_path = self.tmp_path
        if importlib.util.find_spec("duckdb") is None:
            self.skipTest("Optional DuckDB dependency is unavailable")
        source = tmp_path / "bank.csv"
        source.write_text(
            "date,vendor,invoice,amount,Currency\n"
            "2026-01-01,Acme,I1,100,INR\n2026-01-02,Acme,I1,100,USD\n"
            '21.01.2026,Acme,I2,10,INR\n2026-01-03,Acme,I3,"12,34",INR\n', encoding="utf-8",
        )
        profile = run_json("extract_optional", "duckdb-profile", "--input", source, "--date-col", "date",
                           "--vendor-col", "vendor", "--invoice-col", "invoice", "--amount-col", "amount")
        assert profile["unparseable_date_rows"] == 1
        assert profile["unparseable_amount_rows"] == 1
        assert [(r["currency"], r["total_amount"]) for r in profile["monthly_summary"]] == [("INR", "100.00"), ("USD", "100.00")]
        assert profile["exact_duplicate_candidate_groups"] == 0


    def test_case_checks_exact_input_scope_and_review_grounding(self) -> None:
        tmp_path = self.tmp_path
        case = tmp_path / "case"
        src = tmp_path / "source#literal"
        src.mkdir()
        evidence = src / "payments.csv"
        evidence.write_text("record_id,date,amount,currency,vendor_id\nP1,2026-01-01,10,INR,V1\n", encoding="utf-8")
        run_json("case_manager", "init", "--case-dir", case, "--case-id", "audit", "--title", "Regression",
                 "--concern", "Check payments", "--period", "2026-01", "--business", "Synthetic",
                 "--objective", "Confirm results", "--authorized-root", src)
        run_json("case_manager", "add-evidence", "--case-dir", case, "--file", evidence, "--source-owner", "Finance",
                 "--period", "2026-01", "--independence", "internal_accounting")
        run_json("case_manager", "log", "--case-dir", case, "--action", "analysis", "--summary", "Different file",
                 "--inputs-json", json.dumps([str(tmp_path / "elsewhere" / evidence.name)]))
        run_json("case_manager", "log", "--case-dir", case, "--action", "map_table", "--summary", "A path appeared in parameters",
                 "--inputs-json", json.dumps({"input_file": str(tmp_path / "elsewhere" / evidence.name), "column_map": {"note": str(evidence)}}))
        recorded = run_json("case_manager", "record-input", "--case-dir", case, "--kind", "follow_up", "--text", "Reconcile bank.")
        gaps = run_json("case_manager", "check-gaps", "--case-dir", case, "--json")
        assert {g["kind"] for g in gaps["gaps"]} == {"untracked_follow_up", "uninspected_evidence"}
        run_json("verify_checks", "duplicates", "--case-dir", case, "--input", evidence)
        run_json("case_manager", "upsert-task", "--case-dir", case, "--id", "T-1", "--title", "Reconcile bank",
                 "--status", "done", "--request-ref", recorded["id"])
        assert run_json("case_manager", "check-gaps", "--case-dir", case, "--json")["gap_count"] == 0
        run_json("case_manager", "upsert-finding", "--case-dir", case, "--id", "F-1", "--title", "Discrepancy",
                 "--status", "verified_discrepancy", "--summary", "Test variance", "--confidence", "high",
                 "--impact", "25000", "--currency", "INR", "--alternatives-json", '["Timing"]',
                 "--hypothesis-ids-json", '["H-missing"]', "--citations-json", '[{"file":"payments.csv","row":9999}]')
        run_json("case_manager", "report", "--case-dir", case, "--xlsx")
        draft = tmp_path / "draft.md"
        draft.write_text("USD 25,000 was overpaid. Source payments.csv:9999", encoding="utf-8")
        review = run_json("review_report", "--case-dir", case, "--summary-file", draft)
        assert {e["kind"] for e in review["errors"]} >= {
            "unknown_hypothesis", "invalid_citation_row", "ungrounded_summary_amount", "ungrounded_summary_citation",
        }

    def test_native_gst_locators_claim_binding_and_independent_corroboration(self) -> None:
        case = self.tmp_path / "case"
        portal = self.tmp_path / "Portal Statement.json"
        portal.write_text(json.dumps({"data": {"docdata": {"b2b": [{
            "ctin": "27ABCDE1234F1Z5", "inv": [{"inum": "I-1", "idt": "01-01-2026", "val": 120, "itms": []}],
        }]}}}), encoding="utf-8")
        bank = self.tmp_path / "bank.csv"
        bank.write_text('id,amount,memo\nB-1,100,"first\ncontinuation"\nB-10,200,last\n', encoding="utf-8")
        run_json("case_manager", "init", "--case-dir", case, "--case-id", "audit", "--title", "Regression",
                 "--concern", "Check payments", "--period", "2026-01", "--business", "Synthetic",
                 "--objective", "Confirm results", "--authorized-root", self.tmp_path)
        for source, owner, independence in ((portal, "Finance", "internal_accounting"), (bank, "Bank", "independent_financial")):
            run_json("case_manager", "add-evidence", "--case-dir", case, "--file", source, "--source-owner", owner,
                     "--period", "2026-01", "--independence", independence)
        run_json("case_manager", "log", "--case-dir", case, "--action", "analysis", "--summary", "Review exports",
                 "--inputs-json", json.dumps([str(portal), str(bank)]))
        run_json("case_manager", "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "A mismatch exists",
                 "--alternative", "Different reporting dates", "--required-evidence", "Portal and bank", "--status", "supported")

        def save(fid: str, value: str, citations: list[dict[str, Any]], *, hypothesis: bool = True) -> None:
            run_json("case_manager", "upsert-finding", "--case-dir", case, "--id", fid, "--title", "Difference",
                     "--status", "corroborated_suspicion" if fid == "F-1" else "unexplained_anomaly",
                     "--summary", "Difference in supplied evidence", "--confidence", "high", "--impact", value,
                     "--currency", "INR", "--alternatives-json", '["Timing"]', "--citations-json", json.dumps(citations),
                     "--hypothesis-ids-json", '["H-1"]' if hypothesis else "[]")

        native = {"file": portal.name, "row": "b2b[0].inv[0]", "record_id": "I-1"}
        save("F-1", "20", [native], hypothesis=False)
        save("F-2", "200", [{"file": "bank.csv", "row": 4, "record_id": "B-1"}])
        run_json("case_manager", "report", "--case-dir", case, "--xlsx")
        draft = self.tmp_path / "draft.md"
        draft.write_text(f"F-1 reflects INR 200. Sources `{portal.name}:b2b[0].inv[0]` and bank.csv:3.", encoding="utf-8")
        flags = ("--case-dir", case, "--strict-evidence", "--summary-file", draft)
        review = run_json("review_report", *flags)
        assert {e["kind"] for e in review["errors"]} == {
            "missing_hypothesis_link", "corroboration_not_independent", "citation_record_mismatch",
            "ungrounded_summary_amount", "ungrounded_summary_citation",
        }
        save("F-1", "20", [native, {"file": "bank.csv", "row": 2, "record_id": "B-1"}])
        save("F-2", "200", [{"file": "bank.csv", "row": 4, "record_id": "B-10"}])
        run_json("case_manager", "report", "--case-dir", case, "--xlsx")
        draft.write_text(f"F-1 reflects INR 20. Source `{portal.name}:b2b[0].inv[0]`.", encoding="utf-8")
        assert run_json("review_report", *flags)["passed"]

    def test_deep_review_requires_journaled_amount_from_the_cited_records(self) -> None:
        case = self.tmp_path / "case"
        source = self.tmp_path / "payments.csv"
        source.write_text(
            "record_id,date,amount,currency,vendor_id,invoice_no\n"
            "P1,2026-01-01,100,INR,V1,I1\nP2,2026-01-01,100,INR,V1,I1\n", encoding="utf-8",
        )
        run_json("case_manager", "init", "--case-dir", case, "--case-id", "audit", "--title", "Regression",
                 "--concern", "Duplicate payments", "--period", "2026-01", "--business", "Synthetic",
                 "--objective", "Confirm results", "--authorized-root", self.tmp_path)
        run_json("case_manager", "add-evidence", "--case-dir", case, "--file", source, "--source-owner", "Bank",
                 "--period", "2026-01", "--independence", "independent_financial")
        run_json("case_manager", "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "Duplicate settlement",
                 "--alternative", "Timing difference", "--required-evidence", "Payment records", "--status", "supported")
        output = case / "working" / "duplicate-check.json"
        run_json("verify_checks", "duplicates", "--case-dir", case, "--input", source, "--out", output)
        result = run_json("triage", "--input", output, "--case-dir", case)
        finding = result["findings"][0]
        assert finding["status"] == "verified_discrepancy" and finding["financial_impact"] == "100.00"
        finding["hypothesis_ids"] = ["H-1"]
        item = self.tmp_path / "finding.json"
        item.write_text(json.dumps(finding), encoding="utf-8")
        run_json("case_manager", "upsert-finding", "--case-dir", case, "--json-file", item)
        run_json("triage", "--input", output, "--case-dir", case)
        run_json("case_manager", "report", "--case-dir", case, "--xlsx")
        flags = ("--case-dir", case, "--strict-evidence")
        assert run_json("review_report", *flags)["passed"]

        output.write_text(output.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        assert {e["kind"] for e in run_json("review_report", *flags)["errors"]} == {"unverified_finding_amount"}


    def test_reranking_keeps_feedback_with_the_same_finding(self) -> None:
        tmp_path = self.tmp_path
        case = tmp_path / "case"
        run_json("case_manager", "init", "--case-dir", case, "--case-id", "audit", "--title", "Regression",
                 "--concern", "Check duplicates", "--period", "2026-01", "--business", "Synthetic",
                 "--objective", "Confirm results", "--authorized-root", tmp_path)
        check_output = tmp_path / "check.json"

        def hit(record_id: str, row: int, amount: str) -> dict[str, Any]:
            return {
                "kind": "exact_duplicate_invoice_or_payment", "status": "verified_discrepancy", "currency": "INR",
                "vendor_key": "ID:V1", "invoice_numbers": [record_id], "excess_amount": amount,
                "calculation": record_id, "citations": [{"file": "payments.csv", "row": row, "record_id": record_id}],
                "alternative_explanations": ["Possible timing difference."],
            }

        original = hit("ORIGINAL", 2, "100")
        check_output.write_text(json.dumps({"check": "duplicates", "findings": [original]}), encoding="utf-8")
        first = run_json("triage", "--input", check_output, "--case-dir", case)["findings"][0]
        run_json("case_manager", "feedback", "--case-dir", case, "--finding-id", first["id"], "--outcome", "dismissed",
                 "--explanation", "Confirmed timing.", "--verification-basis", "Synthetic receipt")
        check_output.write_text(
            json.dumps({"check": "duplicates", "findings": [original, hit("NEW", 4, "200")]}), encoding="utf-8",
        )
        run_json("triage", "--input", check_output, "--case-dir", case)
        saved = {f["summary"]: f for f in json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]}
        assert saved["ORIGINAL"]["id"] == first["id"]
        assert saved["ORIGINAL"]["feedback_outcome"] == "dismissed"
        assert saved["NEW"]["id"] != first["id"]
        assert "feedback_outcome" not in saved["NEW"]
