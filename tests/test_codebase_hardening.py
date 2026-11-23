#!/usr/bin/env python3
"""Regression tests for codebase hardening: fallback elimination, side inference, and strict error handling."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import case_manager  # noqa: E402
import map_table  # noqa: E402
import review_report  # noqa: E402
from checks.finance_ops import (  # noqa: E402
    _resolve_open_item_side,
    check_cfo_cashflow_forecast,
    check_finance_ops_summary,
)
from checks.gst_reconcile import check_gst_itc_reconciliation  # noqa: E402
from finmath import FinDataError  # noqa: E402


class TestCodebaseHardening(unittest.TestCase):
    def test_open_item_side_resolution_and_msme_detection(self) -> None:
        self.assertEqual(_resolve_open_item_side({"record_type": "ap"}), ("AP", False))
        self.assertEqual(_resolve_open_item_side({"doc_type": "payable"}), ("AP", False))
        self.assertEqual(_resolve_open_item_side({"ledger_side": "vendor_bill"}), ("AP", False))
        self.assertEqual(_resolve_open_item_side({"side": "receivable"}), ("AR", False))
        self.assertEqual(_resolve_open_item_side({"msme_category": "micro"}), ("AP", True))
        self.assertEqual(
            _resolve_open_item_side({"msme_category": "micro", "customer_name": "Acme Buyers"}),
            ("AR", True),
        )

        # Explicit doc_type="payable" (e.g. debt/MSME obligation) must report Open AP item with zero inferred_side warning
        open_ap = [
            {
                "invoice_id": "AP-001",
                "vendor_name": "Precision Components LLP",
                "doc_type": "payable",
                "msme_category": "micro",
                "date": "2026-04-01",
                "due_date": "2026-05-16",
                "amount": "250000.00",
                "currency": "INR",
                "_source_file": "ap.csv",
                "_source_row": 2,
            }
        ]
        ops_explicit = check_finance_ops_summary(
            transactions=[],
            open_invoices=open_ap,
            as_of_date="2026-06-15",
            ageing_basis="invoice_date",
            overdue_alert_days=45,
            default_currency="INR",
        )
        self.assertEqual(len(ops_explicit["findings"]), 1)
        f0 = ops_explicit["findings"][0]
        self.assertEqual(f0["ledger_side"], "AP")
        self.assertTrue(f0["calculation"].startswith("Open AP item AP-001"))
        self.assertFalse(any(c["kind"] == "open_items_ledger_side_inferred" for c in ops_explicit["coverage_limitations"]))

        # Omitted ledger_side/record_type with MSME hint infers AP and records explicit coverage limitation
        open_msme_inferred = [
            {
                "invoice_id": "AP-002",
                "vendor_name": "Small Foundry Works",
                "msme_category": "small",
                "date": "2026-04-01",
                "amount": "120000.00",
                "currency": "INR",
                "_source_file": "ap.csv",
                "_source_row": 3,
            },
            {
                "invoice_id": "AP-CUR",
                "vendor_name": "Current Utility Vendor",
                "doc_type": "payable",
                "date": "2026-06-15",
                "due_date": "2026-07-15",
                "amount": "5000.00",
                "currency": "INR",
                "_source_file": "ap.csv",
                "_source_row": 4,
            },
        ]
        ops_inf = check_finance_ops_summary(
            transactions=[],
            open_invoices=open_msme_inferred,
            ageing_basis="invoice_date",
            overdue_alert_days=45,
            default_currency="INR",
        )
        self.assertEqual(ops_inf["findings"][0]["ledger_side"], "AP")
        self.assertIn("Open AP item AP-002", ops_inf["findings"][0]["calculation"])
        cov_kinds = {c["kind"] for c in ops_inf["coverage_limitations"]}
        self.assertIn("open_items_ledger_side_inferred", cov_kinds)
        self.assertIn("open_items_due_date_assumed_30d", cov_kinds)
        self.assertIn("as_of_date_inferred", cov_kinds)

    def test_cfo_cashflow_ap_outflows_and_no_hardcoded_inr(self) -> None:
        # AP obligation via record_type="ap" must reduce closing cash in week 1, AR must increase it
        cf_mixed = check_cfo_cashflow_forecast(
            transactions=[
                {
                    "date": "2026-05-01",
                    "direction": "outflow",
                    "amount": "500.00",
                    "currency": "USD",
                    "_source_file": "bank.csv",
                    "_source_row": 2,
                }
            ],
            open_invoices=[
                {
                    "invoice_id": "LOAN-1",
                    "vendor_name": "Term Lender",
                    "record_type": "ap",
                    "date": "2026-05-15",
                    "due_date": "2026-05-20",
                    "amount": "8000.00",
                    "currency": "USD",
                    "_source_file": "debt.csv",
                    "_source_row": 2,
                },
                {
                    "invoice_id": "CUST-1",
                    "customer_name": "Enterprise Client",
                    "record_type": "ar",
                    "date": "2026-05-15",
                    "due_date": "2026-06-03",
                    "amount": "3000.00",
                    "currency": "USD",
                    "_source_file": "ar.csv",
                    "_source_row": 2,
                },
            ],
            cash_balance="10000.00",
            as_of_date="2026-06-01",
            horizon_weeks=2,
            default_currency="USD",
        )
        sched = cf_mixed["input_summary"]["rolling_13_week_forecast"]["USD"]
        # Overdue AP item goes into week 1 outflow; AR dated 2026-06-03 goes into week 1 inflow
        self.assertEqual(Decimal(sched[0]["projected_outflows"]), Decimal("8000.00"))
        self.assertEqual(Decimal(sched[0]["projected_inflows"]), Decimal("3000.00"))
        self.assertEqual(Decimal(sched[0]["closing_cash"]), Decimal("5000.00"))

        # Missing cash balance on USD dataset must NOT mention INR anywhere in coverage_limitations
        cf_no_cash = check_cfo_cashflow_forecast(
            transactions=[
                {
                    "date": "2026-05-01",
                    "direction": "outflow",
                    "amount": "1000.00",
                    "currency": "USD",
                    "_source_file": "bank.csv",
                    "_source_row": 2,
                }
            ],
            cash_balance=None,
        )
        missing_cov = next(
            c for c in cf_no_cash["coverage_limitations"] if c["kind"] == "opening_cash_balance_missing"
        )
        self.assertIn("USD 0", missing_cov["detail"])
        self.assertNotIn("INR", missing_cov["detail"])
        self.assertTrue(any(c["kind"] == "as_of_date_inferred" for c in cf_no_cash["coverage_limitations"]))

    def test_gst_rule37_none_amount_and_inferred_as_of_date(self) -> None:
        gres = check_gst_itc_reconciliation(
            books=[
                {
                    "invoice_no": "INV-R37-1",
                    "supplier_gstin": "29AABCS1234E1ZP",
                    "vendor_name": "Supplier Co",
                    "date": "2025-01-01",
                    "taxable_value": "10000.00",
                    "igst": "1800.00",
                    "currency": "INR",
                    "_source_file": "books.csv",
                    "_source_row": 2,
                }
            ],
            gstr2b=[
                {
                    "gstin": "29AABCS1234E1ZP",
                    "vendor_name": "Supplier Co",
                    "invoice_no": "INV-R37-1",
                    "date": "2025-01-01",
                    "doc_type": "invoice",
                    "itcavl": "Y",
                    "taxable_value": "10000.00",
                    "igst": "1800.00",
                    "cgst": "0.00",
                    "sgst": "0.00",
                    "cess": "0.00",
                    "total_tax": "1800.00",
                    "invoice_value": "11800.00",
                    "currency": "INR",
                    "is_rcm": False,
                    "_source_file": "gstr2b.json",
                    "_source_row": "b2b[0].inv[0]",
                }
            ],
            payments=[
                {
                    "payment_id": "P-BLANK",
                    "vendor_name": "Supplier Co",
                    "supplier_gstin": "29AABCS1234E1ZP",
                    "invoice_ref": "INV-R37-1",
                    "date": "2025-02-01",
                    "amount": "",
                    "_source_file": "pays.csv",
                    "_source_row": 2,
                },
                {
                    "payment_id": "P-VALID",
                    "vendor_name": "Supplier Co",
                    "supplier_gstin": "29AABCS1234E1ZP",
                    "invoice_ref": "INV-R37-1",
                    "date": "2025-02-15",
                    "amount": "11800.00",
                    "_source_file": "pays.csv",
                    "_source_row": 3,
                },
            ],
            as_of_date=None,
        )
        self.assertTrue(any(c["kind"] == "as_of_date_inferred" for c in gres["coverage_limitations"]))
        self.assertFalse(any(f["kind"] == "gst_rule37_unpaid_180d_itc_risk" for f in gres["findings"]))

    def test_map_table_security_error_not_swallowed_by_date1904_or_calamine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            xlsx_path = tpath / "large.xlsx"
            # Build valid minimal uncompressed XLSX (>2 MB) so security checks pass and calamine branch triggers
            with zipfile.ZipFile(xlsx_path, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr(
                    "[Content_Types].xml",
                    b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>',
                )
                zf.writestr(
                    "xl/workbook.xml",
                    b'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets><sheet name="S1" sheetId="1"/></sheets></workbook>',
                )
                zf.writestr("xl/pad.bin", b"0" * (2 * 1024 * 1024 + 4096))

            with (
                patch.object(map_table, "_safe_read_zip_member", side_effect=FinDataError("zip bomb blocked")),
                self.assertRaises(FinDataError),
            ):
                map_table._read_xlsx_date1904_flag(xlsx_path)

            orig_find_spec = importlib.util.find_spec

            def _fake_find_spec(name: str, package: str | None = None) -> Any:
                if name == "python_calamine":
                    return object()
                return orig_find_spec(name, package)

            with (
                patch.object(importlib.util, "find_spec", side_effect=_fake_find_spec),
                patch.object(map_table, "_read_calamine_rows", side_effect=FinDataError("calamine security reject")),
                self.assertRaises(FinDataError),
            ):
                map_table._read_raw_table(xlsx_path)

    def test_review_report_flags_corrupt_working_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            auth = tpath / "auth"
            auth.mkdir()
            ev_file = auth / "ledger.csv"
            ev_file.write_text("id,amount\n1,100.00\n", encoding="utf-8")
            cdir = tpath / "case_corrupt"
            parser = case_manager.build_parser()
            case_manager.cmd_init(
                parser.parse_args(
                    [
                        "init",
                        "--case-dir",
                        str(cdir),
                        "--case-id",
                        "HARD-01",
                        "--title",
                        "Corrupt Working JSON Test",
                        "--concern",
                        "Integrity",
                        "--period",
                        "2026-06",
                        "--business",
                        "Ops",
                        "--objective",
                        "Ensure corrupt working json surfaces warning",
                        "--authorized-root",
                        str(auth),
                        "--cloud-disclosure-acked",
                        "--allow-non-private-dir",
                    ]
                )
            )
            case_manager.cmd_add_evidence(
                parser.parse_args(
                    [
                        "add-evidence",
                        "--case-dir",
                        str(cdir),
                        "--file",
                        str(ev_file),
                        "--source-owner",
                        "Finance",
                        "--period",
                        "2026-06",
                        "--independence",
                        "internal_accounting",
                    ]
                )
            )
            case_manager.cmd_log(
                parser.parse_args(
                    [
                        "log",
                        "--case-dir",
                        str(cdir),
                        "--action",
                        "map_table",
                        "--inputs-json",
                        json.dumps([str(ev_file.resolve())]),
                        "--summary",
                        "Mapped ledger",
                    ]
                )
            )
            case_manager.upsert_finding_record(
                cdir,
                {
                    "id": "F-001",
                    "rank": 1,
                    "title": "Sample test finding",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "financial_impact": "100.00",
                    "currency": "INR",
                    "summary": "Verified item on row 2",
                    "citations": [{"file": "ledger.csv", "row": 2}],
                    "calculations": ["INR 100.00"],
                    "alternative_explanations": ["Timing difference"],
                },
            )
            (cdir / "working" / "broken.json").write_text("{bad json", encoding="utf-8")
            rep = case_manager.cmd_report(
                parser.parse_args(["report", "--case-dir", str(cdir), "--allow-non-private-dir"])
            )
            rev = review_report.review_case_deliverables(
                case_dir=cdir,
                report_path=rep["report_path"],
                xlsx_path=None,
                log_review=False,
            )
            self.assertTrue(any(w["kind"] == "corrupt_working_json" for w in rev["warnings"]), rev)


if __name__ == "__main__":
    unittest.main()
