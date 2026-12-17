"""Connected, synthetic April–March close. Run this file directly for all twelve months."""
from __future__ import annotations

import calendar
import json
import os
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write


def _plan(root: Path, case: Path, opening: int, sales: int, previous: str) -> str:
    period = case.name
    year, month = map(int, period.split("-"))
    end = f"{period}-{calendar.monthrange(year, month)[1]}"
    start = f"{period}-01"
    prior = f"{year - (month == 1)}-{month - 1 or 12:02}"
    gst = "GST-IN-MAKER"
    cost, wages, fee, inventory = 25_000_000, 5_000_000, 1000, 2_000_000
    sale_tax, purchase_tax = sales * 18 // 100, cost * 18 // 100
    collected, paid = sales + sale_tax, cost + purchase_tax
    closing = opening + sales - cost - wages - fee

    def table(name: str, *rows: dict[str, Any], filing: str = "") -> str:
        registration = {"registration_id": filing} if filing else {}
        return _write(root / f"{period}-{name}.json", [{**_scope(period), **registration, **row} for row in rows])

    movements = [{"movement_id": f"M{i}", "entry_id": f"M{i}", "bank_account_id": "A", "bank_ref": ref,
                  "bank_reference": ref, "date": f"{period}-{i + 10}", "amount": str(amount)}
                 for i, (ref, amount) in enumerate([("R1", collected), ("P1", -paid), ("W1", -wages),
                                                    ("F1", -fee), ("G1", purchase_tax - sale_tax)])]
    bank = table("bank", *movements)
    book = table("book", *[{**row, "entry_id": f"B{i}"} for i, row in enumerate(movements)])
    for source, owner, independence in ((bank, "Bank", "independent_financial"), (book, "Finance", "internal_accounting")):
        _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--source-owner", owner,
             "--period", period, "--independence", independence)
    dates = {"bank_account_id": "A", "period_from": start, "period_through": end}
    balances = table("balances", {**dates, "bank_source_file": Path(bank).name, "book_source_file": Path(book).name,
                                   "bank_opening": str(opening), "bank_closing": str(closing), "book_opening": str(opening),
                                   "book_closing": str(closing), "bank_balance_row": "totals", "book_balance_row": "totals"})
    ar = table("ar", {"invoice_id": "S1", "amount": str(collected), "customer_id": "C1", "date": start,
                      "available_to_allocate": str(collected)})
    receipts = table("receipts", {"invoice_id": "S1", "customer_id": "C1", "receipt_id": "R1", "amount": str(collected),
                                  "gross_receipt": str(collected), "expected_bank_amount": str(collected), "bank_account_id": "A",
                                  "date": movements[0]["date"], "bank_reference": "R1"})
    vendor = {"vendor_id": "V1", "vendor_name": "Example Metals", "bank_account": "B5"}
    suppliers = table("vendors", vendor)
    ap = table("ap", {**vendor, "invoice_id": "I1", "amount": str(paid), "date": start})
    payments = table("payments", {**vendor, "payment_id": "P1", "invoice_ref": "I1", "amount": str(paid),
                                  "date": movements[1]["date"], "bank_reference": "P1"})
    purchase = {"invoice_no": "I1", "vendor_gstin": "24KVECB9325F4ZB", "taxable_value": str(cost), "igst": str(purchase_tax)}
    sale = {"invoice_id": "S1", "taxable_value": str(sales), "igst": str(sale_tax)}
    pnl = [{"account_name": "Sales", "account_type": "revenue", "credit": str(sales)},
           {"account_name": "Materials", "account_type": "expense", "debit": str(cost)},
           {"account_name": "Payroll", "account_type": "expense", "debit": str(wages)},
           {"account_name": "Fees", "account_type": "expense", "debit": str(fee)}]
    metrics = {"basis": "Net sales excluding tax", "unit": "INR", "metric_key": "net_sales", "data_through": end}
    stock = [("trade_receivables", 0), ("inventory", inventory), ("trade_payables", 0)]
    flows = [("credit_sales", sales), ("cost_of_sales", cost), ("credit_purchases", cost)]
    wc = {"basis": "standalone", "display_quantum": "1"}
    prior_file = root / f"{prior}-capital.json"
    if not previous:
        _write(prior_file, [{**_scope(prior), **wc, "as_of": f"{prior}-31", "metric": k, "amount": str(v)} for k, v in stock])
    data = {
        "bank_to_books": {"bank_statement": bank, "cash_book": book, "close_balances": balances,
                          **({"previous_close": previous} if previous else {})},
        "cash": {"bank_statements": [bank], "owned_accounts": table("owners", {"bank_account_id": "A", "account_type": "bank"}),
                 "statement_controls": table("totals", {**dates, "statement_file": Path(bank).name,
                                                         "opening_balance": str(opening), "closing_balance": str(closing)})},
        "collections": {"ar_invoices": ar, "ar_receipts": receipts, "bank_credits": table("credits", movements[0]),
                        "receipt_allocations": table("alloc", {"allocation_id": "L1", "receipt_id": "R1", "invoice_id": "S1",
                                                              "allocated_amount": str(collected)})},
        "customer_controls": {"ar_invoices": ar, "ar_receipts": receipts},
        "supplier_payments": {"invoices": ap, "payments": payments},
        "supplier_controls": {"invoices": ap, "payments": payments, "approvals": table("approvals", {
            "payment_id": "P1", "approved_by": "reviewer", "approved_date": start})},
        "payroll": {"payroll_register": table("wages", {"employee_id": "E1", "gross_pay": str(wages),
                                                       "total_deductions": "0", "net_pay": str(wages)}),
                    "bank_payments": table("payout", {"employee_id": "E1", "amount": str(wages), "bank_reference": "W1"})},
        "inventory": {"inventory": table("stock", {"sku": "S1", "carrying_cost": str(inventory), "nrv": "1990000"})},
        "purchase_gst": {"books": table("purchase", purchase, filing=gst), "gstr2b": table("2b", purchase, filing=gst)},
        "sales_gst": {"sales_register": table("sales", sale, filing=gst), "gstr1": table("1", sale, filing=gst),
                      "gstr3b": table("3b", sale, filing=gst)},
        "tds": {"books_tds": table("tds", {"deductor_tan": "BLRA12345B", "tds_receivable": "0"}, filing="BLRA12345B"),
                "portal_26as": table("26as", {"deductor_tan": "BLRA12345B", "tds_deposited": "0"}, filing="BLRA12345B")},
        "working_capital": {"prior_working_capital": str(prior_file), "working_capital": table("capital",
            *[{**wc, "metric": k, "amount": str(v), "as_of": end, **({"from_date": start} if (k, v) in flows else {})}
              for k, v in stock + flows])},
        "controller": {"trial_balance": table("tb", *pnl,
            {"account_name": "Bank", "account_role": "cash_bank", "account_type": "asset", "debit": str(closing)},
            {"account_name": "Stock", "account_type": "asset", "debit": str(inventory)},
            {"account_name": "Equity", "account_type": "equity", "credit": str(opening + inventory)}),
            "pnl": table("pl", *pnl), "balance_sheet": table("bs",
                {"account_name": "Bank", "account_type": "asset", "amount": str(closing)},
                {"account_name": "Stock", "account_type": "asset", "amount": str(inventory)},
                {"account_name": "Equity", "account_type": "equity", "credit": str(closing + inventory)})},
        "budget": {"budget": table("budget", {"account_name": "Sales", "amount": "40000000"}),
                   "actual": table("actual", {"account_name": "Sales", "amount": str(sales)})},
        "profitability": {"profitability_entries": table("ledger",
            *[{"entry_id": f"L{i}", "business_line": line, "account_role": role, "amount": str(value)}
              for i, (line, role, value) in enumerate([("A", "revenue", sales - 10_000_000), ("B", "revenue", 10_000_000),
                                                       ("A", "cogs", 14_000_000), ("B", "cogs", 11_000_000)])],
            {"entry_id": "L4", "pool_id": "HQ", "account_role": "opex", "amount": str(wages + fee)}),
            "profitability_controls": table("company", *[{"account_role": key, "amount": str(value)} for key, value in
                [("revenue", sales), ("cogs", cost), ("opex", wages + fee)]]),
            "shared_allocations": table("splits", *[{"pool_id": "HQ", "business_line": line, "share_bps": "5000",
                "approval_status": "approved", "approval_ref": "Signed allocation A7"} for line in ("A", "B")])},
        "forecast": {},
        "duplicate_payments": {"input": payments}, "vendor_controls": {"vendors": suppliers, "payments": payments},
        "forensics": {"payments": payments, "vendors": suppliers},
        "procurement": {"bids": table("bids", *[{"buyer_id": "B", "tender_id": "T1", "lot_id": "01", "bidder_id": bidder,
                        "bid_status": "qualified", "submission_account": "same-login"} for bidder in ("V1", "V2")])},
        "expense_channels": {"bank_charges": table("fees", {"record_id": "F1", "account_id": "A", "fee_code": "TRANSFER",
            "tariff_ref": "T", "amount": str(fee), "allowed_amount": "900", "date": movements[3]["date"]})},
        "operational_controls": {"reviews": table("reviews", {"incident_type": "lease", "incident_id": "L1",
            "scenario": "lease_authority", "claimed_value": "approved", "decision_date": start})},
        "asset_continuity": {"asset_register": table("assets", {"asset_id": "1", "asset_state": "standby", "snapshot_date": end})},
        "dashboard_review": {"reported_metrics": table("dashboard", {**metrics, "value": str(sales + 500)}),
                             "metric_controls": table("verified", {**metrics, "required_through": end, "value": str(sales)})},
    }
    modules: dict[str, dict[str, Any]] = {key: {"inputs": files} for key, files in data.items()}
    if previous:
        modules["bank_to_books"]["previous_case_dir"] = str(root / prior)
    modules["working_capital"]["prior_period"] = prior
    modules["cash"]["options"] = {"positive_means": "inflow"}
    modules["forecast"]["options"] = {"min_cash_buffer": "1000000"}
    for name in ("purchase_gst", "sales_gst", "tds"):
        modules[name]["registration_id"] = "BLRA12345B" if name == "tds" else gst
    brief = {"pnl": table("summary", {"revenue": str(sales), "cogs": str(cost), "opex": str(wages + fee)})}
    return _write(root / f"{period}-plan.json", {"modules": modules, "brief": brief})


def _read(path: str) -> dict[str, Any]:
    response = json.loads(Path(path).read_text(encoding="utf-8"))
    assert isinstance(response, dict)
    return response


def _run_months(root: Path, months: int) -> None:
    previous = ""
    opening = 10_000_000
    total = Decimal(0)
    for i in range(months):
        period = f"{2025 + (i >= 9)}-{(i + 3) % 12 + 1:02}"
        sales = 60_000_000 if i == 11 else 40_000_000
        case = _case(root, period)
        plan = _plan(root, case, opening, sales, previous)
        result = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan)
        streams = result["workstreams"]
        assert not result["task_errors"], result["task_errors"]
        assert len(result["roles"]) == 14 and len(streams) == 24
        assert {"strategy", "ca-cs", "analytics", "commercial"} <= result["roles"].keys()
        for role in result["roles"].values():
            review = role["owner_review"]
            assert review["question"].endswith("?") and review["challenge"] and review["follow_up"]
            observed = review["needs_attention"] + review["checked"]
            assert {item["workstream"] for item in observed} >= set(role["workstreams"])
            assert all(Path(item["source"]).is_file() for item in observed if item["workstream"] != "cfo_brief")
            assert all(item.get("check") or item.get("actions") for item in review["needs_attention"])
        results = {}
        for name, item in streams.items():
            assert item.get("answer"), (name, item)
            receipt = _read(item["receipt"]["path"])
            results[name] = receipt
            assert not any(g["kind"] == "check_input_scope_unverified" for g in item["coverage"])
        assert not results["controller"]["findings"]
        assert f"Matched bank credits INR {sales * 118 // 100}.00" in streams["collections"]["answer"]
        assert "Operating working capital INR 2000000.00" in streams["working_capital"]["answer"]
        assert "shared login" in streams["procurement"]["next_check"]
        assert "net_sales shows" in streams["dashboard_review"]["answer"]
        assert not results["supplier_payments"]["findings"] and results["supplier_payments"]["input_summary"]["matched_exact"] == 1
        assert not any(results[key]["findings"] for key in ("collections", "customer_controls", "purchase_gst",
                       "sales_gst", "tds", "payroll", "duplicate_payments", "vendor_controls", "supplier_controls"))
        assert results["purchase_gst"]["input_summary"]["exact_matches"] == 1
        assert Decimal(results["collections"]["customer_settlements"][0]["amount"]) == sales * 118 // 100
        assert Decimal(results["payroll"]["input_summary"]["net_pay_total"]) == 5_000_000
        assert Decimal(results["working_capital"]["working_capital"]["operating_working_capital"]) == 2_000_000
        assert results["working_capital"]["working_capital"]["cash_conversion_cycle"]["status"] == "derived"
        assert Decimal(results["inventory"]["findings"][0]["excess_amount"]) == 10_000
        assert results["procurement"]["findings"][0]["kind"] == "procurement_shared_submission_account"
        assert results["expense_channels"]["findings"][0]["kind"] == "bank_fee_above_supplied_rate"
        assert results["operational_controls"]["findings"][0]["kind"] == "lease_authority"
        assert results["forensics"]["findings"][0]["kind"] == "round_sum_high_value_anomalies"
        assert results["asset_continuity"]["input_summary"]["registered_assets"] == 1
        metric, = results["dashboard_review"]["dashboard_metrics"]
        assert metric["status"] == "differs" and Decimal(metric["reported_value"]) - Decimal(metric["control_value"]) == 500
        profit = results["profitability"]["profitability"]
        assert profit["status"] == "reconciled" and Decimal(profit["company_operating_profit"]) == sales - 30_001_000
        assert min(Decimal(row["operating_profit"]) for row in profit["lines"]) == -3_500_500
        assert len(results["forecast"]["input_summary"]["rolling_13_week_forecast"]["INR"]) == 13
        assert bool(streams["budget"]["material_variances"]) == (i == 11)
        assert result["report"]["status"] == "reviewed"
        previous = streams["bank_to_books"]["receipt"]["path"]
        close = _read(previous)["bank_close_review"]
        assert close["state"] == "reconciled" and close["previous_close_verified"] == bool(i)
        brief = _read(result["cfo_brief"]["file"])
        opening += sales - 30_001_000
        assert Decimal(brief["kpis"]["cash_balance"]) == opening
        if i:
            assert Decimal(brief["prior_period_deltas"]["revenue"]) == sales - 40_000_000
        total += Decimal(brief["kpis"]["revenue"])
        print(period, opening, total, flush=True)
    if months == 12:
        assert total == 500_000_000 and opening == 149_988_000


def test_connected_indian_maker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    _run_months(tmp_path, 1)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        os.environ["FINDET_WORKSPACE"] = folder
        _run_months(Path(folder), 12)
