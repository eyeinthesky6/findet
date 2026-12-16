"""Offline public and synthetic checks. See docs/DEPARTMENT-REPLAY.md."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from checks.bank_activity import check_bank_activity
from checks.duplicates import check_duplicates
from checks.fpa_marketplace import check_fpa_and_marketplace
from checks.gst_reconcile import check_gst_itc_reconciliation, load_gstr2b_records
from checks.payroll import check_payroll_reconciliation
from checks.vendors import check_vendor_beneficiaries
from checks.working_capital import check_working_capital
from finmath import load_records, sha256_file

# AnujSureshkumar/synthetic-finance-data, 4d55e53a3a7bd1e20799052aa8ef3deaa68a08b5
HASHES = {
    "gl_extract.csv": "4a1376c33305f5f9cf95c1a41c17467ff359b5069f2a58f29bdbe49197c8a9e1",
    "gstr2b_062026.json": "5fbc340818b0457d666b83f894d6495c8a5457d203729e9700d2ec2de96c5209",
    "gstr2b_recon_truth.csv": "0c1e7ad388259aa52946f0d95eff85a4fa19eecd46eaa0d769862f396ec99e03",
    "purchase_register_books.csv": "e0fb09508cab13f32df5e08574b271a7639c8816c2cf54f797d5fa23e12c35fa",
    "purchase_register.csv": "4fa5cc5982a4ddf9f5251fc93e7bef482cd99f232988a07026f9774c553eab42",
    "salary_register_202606.csv": "109d8eeb0dcaa8665fa7c0d18a2b7c222bc76de7b86af824047cd26eea84c8c9",
    "vendor_master.csv": "f1fcaab5d8475fabbe8c48680101fbd7a788236fd19db8bd7a31bfe1f52f6c2b",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def public_statements() -> dict[str, Any]:
    # SEBI, Sawaca order, para 4. Signed postings in millions of INR, printed balances in INR.
    exhibit = [
        (4, "4011911.05"), (-4, "11911.05"), (4, "4011911.05"), (-4, "11911.05"),
        (3, "3011911.05"), (-3, "11911.05"), (3, "3011911.05"), (-3, "11911.05"),
        (1, "1011911.05"), (-1, "11911.05"), (4, "4011911.05"), (-4, "11911.05"),
        (4, "4011911.05"), (-4, "11911.05"), (4, "4011911.05"), (-4, "11911.05"),
        (4, "4011911.05"), (-4, "11911.05"), (4, "4011911.05"), (-4, "11911.05"),
        (4, "4011911.05"), (-4, "11911.05"), (40, "4011911.05"), (-3, "1011911.05"),
        (4, "5011911.05"), (-4, "1011911.05"), (1, "2011911.05"), (-1, "1011911.05"),
        (-1, "11911.05"),
    ]
    bank = [{"date": "2000-01-05", "bank_account_id": "Exhibit", "amount": str(amount * 1_000_000),
             "balance": balance, "_source_file": "SEBI Sawaca order para 4", "_source_row": i}
            for i, (amount, balance) in enumerate(exhibit, 1)]
    activity = check_bank_activity(bank, positive_means="inflow", default_currency="INR",
                                   running_balance_field="balance", statement_order="oldest-first")
    balance, = activity["statement_balances"]
    error = balance["first_difference"]
    require((balance["running_rows_checked"], error["source"]["row"], error["difference_amount"])
            == (28, 23, "-36000000.00"), "The printed balance conflict was missed.")

    # Infosys consolidated statements FY2024-25. Whole crore display precision.
    def line(year: int, key: str, amount: int, page: int, **extra: str) -> dict[str, Any]:
        return {"basis": "consolidated", "as_of": f"{year}-03-31", "metric": key,
                "amount": str(amount * 10_000_000), "display_quantum": "10000000",
                "_source_file": "Infosys FY25 consolidated", "_source_row": f"PDF p{page} {key} {year}", **extra}

    wc = check_working_capital(
        [line(2025, "trade_receivables", 31158, 11), line(2025, "trade_payables", 4164, 12),
         line(2025, "sales_proxy", 162990, 13, from_date="2024-04-01"),
         line(2025, "cashflow_ap_movement", 176, 20, from_date="2024-04-01")],
        [line(2024, "trade_receivables", 30193, 11), line(2024, "trade_payables", 3956, 12)], [],
        period="2025-03", prior_period="2024-03", currency="INR")["working_capital"]
    require(wc["dso"]["status"] == "estimate" and wc["dso"]["days"] == "68.69", "Revenue proxy or period changed.")
    require(wc["cash_conversion_cycle"]["status"] == "unknown" and wc["operating_working_capital"] is None,
            "Do not replace missing inventory with zero.")
    bridge = wc["cashflow_bridges"]["trade_payables"]
    require(bridge["difference"] == "320000000.00", "The reported flow differs from the balance change.")
    return {"sawaca": error, "infosys": {"receivables_days_estimate": wc["dso"]["days"],
            "payables_bridge_difference_inr": bridge["difference"], "cycle": "unknown"}}


def external(root: Path) -> dict[str, Any]:
    for name, digest in HASHES.items():
        require(sha256_file(root / name) == digest, f"Unexpected version of {name}")
    books = load_records(root / "purchase_register_books.csv")
    portal = load_gstr2b_records(root / "gstr2b_062026.json")
    gst = check_gst_itc_reconciliation(books, portal, as_of_date="2026-06-30", date_format="%d-%m-%Y")
    labels = {"gst_value_or_tax_mismatch": "VALUE_MISMATCH", "in_books_missing_in_gstr2b": "ONLY_IN_BOOKS",
              "in_gstr2b_missing_in_books": "ONLY_IN_2B", "gst_supplier_registration_difference": "GSTIN_MISMATCH"}
    predicted: dict[str, str] = {}
    for issue in gst["findings"]:
        invoice = issue["invoice_no"]
        require(invoice not in predicted, f"Double-counted {invoice}")
        predicted[invoice] = labels[issue["kind"]]
    for invoice in {row["invoice_no"] for row in books} & {row["invoice_no"] for row in portal}:
        predicted.setdefault(invoice, "MATCHED")
    expected = {row["invoice_no"]: row["expected_status"] for row in load_records(root / "gstr2b_recon_truth.csv")}
    require(not gst["coverage_limitations"] and predicted == expected and
            gst["input_summary"]["exact_matches"] == Counter(predicted.values())["MATCHED"], "Invoice classification drift")

    staff = load_records(root / "salary_register_202606.csv")
    payroll = check_payroll_reconciliation(staff, default_currency="INR")
    summary = payroll["input_summary"]
    require(not payroll["findings"] and summary["gross_to_net_checked"] == 50 and summary["net_pay_total"] == "6427897.00"
            and any(g["kind"] == "bank_payments_missing" for g in payroll["coverage_limitations"]), "Register-only payroll changed")

    vendors = load_records(root / "vendor_master.csv")
    purchases = load_records(root / "purchase_register.csv")
    vendor_ids = {r["vendor_id"]: r["gstin"] for r in vendors}
    for row in purchases:
        total = sum(Decimal(row[key]) for key in ("taxable_value", "igst", "cgst", "sgst"))
        require(total == Decimal(row["invoice_total"]) and total - Decimal(row["tds_amount"]) == Decimal(row["net_payable"])
                and row["vendor_gstin"] == vendor_ids[row["vendor_id"]], "Invoice arithmetic or vendor identity changed")
    vendor_result = check_vendor_beneficiaries(vendors, [], default_currency="INR")
    duplicate = check_duplicates([{**row, "date": row["invoice_date"], "amount": row["invoice_total"]}
                                  for row in purchases], default_currency="INR")
    require(vendor_result["input_summary"]["vendors_total"] == 12, "Vendor intake changed")
    require(duplicate["input_summary"]["active_positive_records"] == 60 and len(duplicate["findings"]) == 4,
            "Invoice intake or duplicate review groups changed")
    for lead in duplicate["findings"]:
        require(lead["record_ids"] == lead["invoice_numbers"], "Supplier ID used in place of invoice references")

    periods: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in load_records(root / "gl_extract.csv"):
        periods[row["month"]].append(row)
    def side(entries: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
        return [{**r, "account_name": f"{r['bu']} {r['account_code']}", "amount": r[field]} for r in entries]

    count = 0
    for month, entries in periods.items():
        budget = check_fpa_and_marketplace(budget=side(entries, "budget"), actual=side(entries, "actual"), default_currency="INR",
                                            min_variance_amount=Decimal("0"), variance_pct=Decimal("0"), require_paired_budget=True)
        observed = {r["citations"][0]["row"]: Decimal(r["variance_amount"]) for r in budget["findings"]}
        require(not budget["coverage_limitations"] and all(observed.get(r["_source_row"], 0) == Decimal(r["variance"])
                                                           for r in entries), f"Budget variance drift for {month}")
        count += len(entries)
    require(len(periods) == 24 and count == 4320, "Ledger scope changed")
    return {"gst": dict(Counter(predicted.values())), "payroll": summary, "supplier_count": vendor_result["input_summary"]["vendors_total"],
            "invoice_count": len(purchases), "duplicate_review_groups": len(duplicate["findings"]),
            "ledger_periods": len(periods), "budget_rows_compared": count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Pinned output directory of the Indian synthetic dataset")
    args = parser.parse_args()
    report = {"public_statements": public_statements()}
    if args.data_dir:
        report["synthetic_india"] = external(args.data_dir)
    print(json.dumps(report, indent=2))
