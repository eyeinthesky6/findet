#!/usr/bin/env python3
"""Unit and CLI tests for HR/Payroll, Tax Cross-Filing, and AR/Close Controls."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.payroll import check_payroll_reconciliation  # noqa: E402
from checks.tax_crossfile import check_tax_crossfile_reconciliation  # noqa: E402


class TestV16PayrollTaxArClose(unittest.TestCase):
    def test_incomplete_payouts_hold_only_the_affected_employee_and_head(self) -> None:
        with self.assertRaisesRegex(ValueError, "currency"):
            check_payroll_reconciliation([{"employee_id": "A", "net_pay": "USD 120", "currency": "INR"}],
                                         bank_payments=[{"employee_id": "A", "amount": "120", "currency": "INR"}])
        register = [{"employee_id": "A", "gross_pay": "120", "epf": "20", "tds": "15"},
                    {"employee_id": "B", "net_pay": "100"}, {"employee_id": "C", "net_pay": "100"}]
        for amount in ("", "-100"):
            result = check_payroll_reconciliation(register, jurisdiction="IN", default_currency="INR",
                bank_payments=[{"employee_id": "A", "amount": "100"}, {"employee_id": "B", "amount": amount},
                               {"employee_id": "C", "amount": "90"}],
                statutory_challans=[{"head": "epf", "amount": ""}, {"head": "other", "amount": "50"}])
            self.assertEqual([(f["kind"], f["excess_amount"]) for f in result["findings"]],
                             [("payroll_bank_net_pay_mismatch", "10.00")])
            self.assertEqual(result["findings"][0]["employee_key"], "ID:C")
            self.assertTrue({"payroll_amount_unconfirmed", "payroll_challan_unconfirmed"} <=
                            {g["kind"] for g in result["coverage_limitations"]})
        corrected = check_payroll_reconciliation([{**register[0], "net_pay": 0}], jurisdiction="IN", default_currency="INR",
            bank_payments=[{"employee_id": "A", "amount": "100"}],
            statutory_challans=[{"head": "epf", "amount": 0}, {"head": "tds", "amount": "15"}])
        self.assertEqual([f["excess_amount"] for f in corrected["findings"]], ["100.00", "20.00"])

    def test_payroll_reconciliation_bank_mom_challan_and_fnf(self) -> None:
        payroll = [
            {
                "employee_id": "E01",
                "employee_name": "Asha Rao",
                "bank_account": "1001",
                "gross_pay": "100000",
                "net_pay": "80000",
                "epf": "1800",
                "esic": "0",
                "pt": "200",
                "tds": "18000",
                "overtime": "2000",
                "currency": "INR",
                "_source_file": "payroll.csv",
                "_source_row": 2,
            },
            {
                "employee_id": "E01",
                "employee_name": "Asha Rao",
                "bank_account": "1001",
                "gross_pay": "5000",
                "net_pay": "5000",
                "overtime": "5000",
                "currency": "INR",
                "_source_file": "payroll.csv",
                "_source_row": 3,
            },
        ]
        bank = [
            {"employee_id": "E01", "employee_name": "Asha Rao", "bank_account": "1001", "amount": "90000", "currency": "INR", "_source_file": "bank.csv", "_source_row": 2},
            {"employee_id": "E99", "employee_name": "Ghost Staff", "bank_account": "9999", "amount": "45000", "currency": "INR", "_source_file": "bank.csv", "_source_row": 3},
        ]
        prior = [
            {"employee_id": "E01", "employee_name": "Asha Rao", "bank_account": "1001", "gross_pay": "70000", "net_pay": "60000", "currency": "INR", "_source_file": "prior.csv", "_source_row": 2},
        ]
        challans = [
            {"statutory_head": "epf", "amount": "1800", "currency": "INR", "_source_file": "chal.csv", "_source_row": 2},
            {"statutory_head": "tds", "amount": "10000", "currency": "INR", "_source_file": "chal.csv", "_source_row": 3},
        ]
        fnf = [
            {
                "employee_id": "E05",
                "employee_name": "Vikram Sen",
                "fnf_payout": "50000",
                "notice_shortfall_amount": "20000",
                "salary_advance_balance": "5000",
                "recovery_deducted": "0",
                "currency": "INR",
                "_source_file": "fnf.csv",
                "_source_row": 2,
            }
        ]
        res = check_payroll_reconciliation(
            payroll,
            bank_payments=bank,
            prior_payroll=prior,
            statutory_challans=challans,
            fnf_settlements=fnf,
            default_currency="INR",
            jurisdiction="IN",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("duplicate_payroll_overtime_or_allowance", kinds)
        self.assertIn("payroll_bank_unregistered_disbursement", kinds)
        self.assertIn("payroll_bank_net_pay_mismatch", kinds)
        self.assertIn("payroll_mom_variance_outlier", kinds)
        self.assertIn("payroll_statutory_deduction_challan_mismatch", kinds)
        self.assertIn("fnf_recovery_leakage", kinds)

    def test_tax_crossfile_gst_and_tds(self) -> None:
        sales = [
            {"invoice_id": "S-1", "buyer_gstin": "29ABCDE1234F1Z5", "taxable_value": "100000", "igst": "18000", "irn": "", "currency": "INR", "_source_file": "sales.csv", "_source_row": 2},
        ]
        gstr1 = [
            {"invoice_id": "S-1", "taxable_value": "80000", "igst": "14400", "currency": "INR", "_source_file": "g1.csv", "_source_row": 2},
        ]
        gstr3b = [
            {"taxable_value": "80000", "igst": "10000", "rcm_tax_paid": "5000", "rcm_itc_claimed": "12000", "currency": "INR", "_source_file": "g3b.csv", "_source_row": 2},
        ]
        books_tds = [
            {"tds_section": "194J", "pan": "ABCDE1234F", "gross_amount": "100000", "tds_deducted": "500", "deductor_tan": "BLRA12345B", "tds_receivable": "1000", "currency": "INR", "_source_file": "tds.csv", "_source_row": 2},
        ]
        portal_26as = [
            {"deductor_tan": "BLRA12345B", "tds_deposited": "5000", "currency": "INR", "_source_file": "26as.csv", "_source_row": 2},
        ]
        tds_challans = [
            {"deduction_date": "2026-04-15", "deposit_date": "2026-05-12", "amount": "5000", "currency": "INR", "_source_file": "tchal.csv", "_source_row": 2},
        ]
        res = check_tax_crossfile_reconciliation(
            sales_register=sales,
            gstr1_rows=gstr1,
            gstr3b_rows=gstr3b,
            books_tds=books_tds,
            portal_26as_rows=portal_26as,
            tds_challans=tds_challans,
            default_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("gst_outward_sales_gstr1_3b_mismatch", kinds)
        self.assertIn("gst_einvoice_irn_gap", kinds)
        self.assertIn("gst_rcm_3b_table_mismatch", kinds)
        self.assertIn("tds_short_deduction_by_section", kinds)
        self.assertIn("tds_late_challan_deposit_201_1a", kinds)
        self.assertIn("tds_26as_ais_unbooked_credit", kinds)

    def test_ar_close_controls_and_cli(self) -> None:
        ar_invoices = [
            {"invoice_id": "AR-100", "customer_id": "CUST-A", "currency": "INR", "_source_file": "ar.csv", "_source_row": 2},
        ]
        ar_receipts = [
            {"customer_id": "CUST-B", "invoice_id": "AR-100", "amount": "25000", "posted_by": "ar_clerk_1", "currency": "INR", "_source_file": "rec.csv", "_source_row": 2},
        ]
        ar_credit_notes = [
            {"customer_id": "CUST-A", "amount": "45000", "posted_by": "ar_clerk_1", "currency": "INR", "_source_file": "cn.csv", "_source_row": 2},
        ]
        fixed_assets = [
            {"asset_id": "FA-1", "net_block": "500000", "currency": "INR", "_source_file": "fa.csv", "_source_row": 2},
        ]
        journals = [
            {"date": "2026-04-30", "narration": "Month-end utility accrual", "debit": "18000", "currency": "INR", "_source_file": "je.csv", "_source_row": 2},
            {"date": "2026-05-05", "narration": "Routine office rent", "debit": "30000", "currency": "INR", "_source_file": "je.csv", "_source_row": 3},
        ]
        res = check_ar_close_controls(
            ar_receipts=ar_receipts,
            ar_credit_notes=ar_credit_notes,
            ar_invoices=ar_invoices,
            journals=journals,
            fixed_assets=fixed_assets,
            approval_threshold=Decimal("50000"),
            default_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("customer_receipt_lapping", kinds)
        self.assertIn("ar_credit_memo_sod_or_threshold", kinds)
        self.assertIn("missing_depreciation_or_amortization_run", kinds)
        self.assertIn("unreversed_prior_month_accrual", kinds)

        # CLI smoke check on payroll
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            p_csv = tdir / "payroll.csv"
            with p_csv.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["employee_id", "employee_name", "net_pay", "currency"])
                w.writeheader()
                w.writerow({"employee_id": "E1", "employee_name": "Test User", "net_pay": "50000", "currency": "INR"})
            out_json = tdir / "pay.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "verify_checks.py"), "payroll", "--payroll-register", str(p_csv), "--allow-non-private-dir", "--out", str(out_json)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(out_json.read_text(encoding="utf-8"))["check"], "payroll")


if __name__ == "__main__":
    unittest.main()
