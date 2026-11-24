#!/usr/bin/env python3
"""Optional pytest-benchmark performance regression suite for multi-thousand-row FinDet checks."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.duplicates import check_duplicates  # noqa: E402
from checks.finance_ops import check_finance_ops_summary  # noqa: E402
from checks.forensics import check_forensic_red_flags  # noqa: E402
from checks.matching import check_invoice_payment_matching  # noqa: E402


def _make_duplicate_rows(count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(count):
        rows.append(
            {
                "record_id": f"REC-{i}",
                "vendor_id": f"V{i % 150}",
                "vendor_name": f"Vendor {i % 150} Pvt Ltd",
                "invoice_no": f"INV-{10000 + i}",
                "date": f"2026-0{(i % 6) + 1}-{(i % 27) + 1:02d}",
                "amount": f"{1000 + (i * 37 % 50000)}.00",
                "currency": "INR",
                "_source_file": "dup.csv",
                "_source_row": i + 2,
            }
        )
    return rows


def test_bench_duplicates_3k(benchmark: Any) -> None:
    rows = _make_duplicate_rows(3000)
    res = benchmark(check_duplicates, rows, default_currency="INR")
    assert res["input_summary"]["total_records"] == 3000


def test_bench_matching_2k(benchmark: Any) -> None:
    invoices = [
        {
            "invoice_id": f"I-{i}",
            "invoice_no": f"INV-{1000 + i}",
            "vendor_id": f"V{i % 100}",
            "vendor_name": f"Vendor {i % 100}",
            "date": f"2026-0{(i % 5) + 1}-{(i % 25) + 1:02d}",
            "amount": f"{5000 + i}.00",
            "currency": "INR",
            "_source_file": "invs.csv",
            "_source_row": i + 2,
        }
        for i in range(2000)
    ]
    payments = [
        {
            "payment_id": f"P-{i}",
            "vendor_id": f"V{i % 100}",
            "vendor_name": f"Vendor {i % 100}",
            "invoice_ref": f"INV-{1000 + i}",
            "date": f"2026-0{(i % 5) + 1}-{(i % 25) + 2:02d}",
            "amount": f"{5000 + i}.00",
            "currency": "INR",
            "_source_file": "pays.csv",
            "_source_row": i + 2,
        }
        for i in range(2000)
    ]
    res = benchmark(check_invoice_payment_matching, invoices, payments, default_currency="INR")
    assert res["findings"] == []


def test_bench_forensics_2k(benchmark: Any) -> None:
    payments = [
        {
            "payment_id": f"FP-{i}",
            "vendor_id": f"FV{i % 120}",
            "vendor_name": f"Vendor {i % 120} Services",
            "po_id": f"PO-{i}",
            "date": f"2026-0{(i % 6) + 1}-{(i % 27) + 1:02d}",
            "amount": f"{1234 + (i * 7919 % 90000)}.{(i % 89) + 10}",
            "currency": "INR",
            "_source_file": "fpay.csv",
            "_source_row": i + 2,
        }
        for i in range(2000)
    ]
    vendors = [
        {
            "vendor_id": f"FV{i}",
            "vendor_name": f"Vendor {i} Services",
            "bank_account": f"ACCT-{100000 + i}",
            "tax_id": f"29AABCV{1000 + i}A1Z5",
            "_source_file": "vendors.csv",
            "_source_row": i + 2,
        }
        for i in range(120)
    ]
    res = benchmark(check_forensic_red_flags, payments=payments, vendors=vendors, default_currency="INR")
    assert res["check"] == "forensics"


def test_bench_finance_ops_3k(benchmark: Any) -> None:
    txns = [
        {
            "record_id": f"OPS-{i}",
            "vendor_id": f"OV{i % 80}",
            "vendor_name": f"Ops Supplier {i % 80}",
            "date": f"2026-0{(i % 6) + 1}-{(i % 27) + 1:02d}",
            "amount": f"{15000 + (i % 5000)}.00",
            "currency": "INR",
            "_source_file": "ops.csv",
            "_source_row": i + 2,
        }
        for i in range(3000)
    ]
    res = benchmark(check_finance_ops_summary, txns, as_of_date="2026-06-30", default_currency="INR")
    assert res["check"] == "spend_summary"
