#!/usr/bin/env python3
"""Run a scoped monthly finance close from an agent's confirmed evidence plan."""

from __future__ import annotations

import argparse
import calendar
import contextlib
import hashlib
import io
import json
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path
from typing import Any
from uuid import uuid4

from case_manager import (
    CaseError, _read_jsonl, append_journal_entry, build_parser as case_parser, check_safe_private_dir, cmd_add_evidence,
    forecast_bank_receipt, read_check_receipt, read_json, resolve_case_store_settings,
)
from checks.statutory_common import TAX_REVIEW_NOTE, tax_review_scope
from finance_decisions import FinanceDecisions, cash_review_key
from finmath import FinDataError, atomic_write_text, fmt_report_amount, load_records, parse_decimal, sha256_file, workspace_output_path
from founder_report import render_founder_overview
from incidents import active_finding
from jurisdictions import normalize_review_scope, recorded_scope_values, review_scope_match


@dataclass(frozen=True)
class Module:
    command: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    scoped: bool = True
    min_one_input: bool = False
    use_month_end: bool = False
    use_month_start: bool = False
    one_of: tuple[str, ...] = ()


MODULES = {
    "bank_to_books": Module("bank-close", ("bank_statement", "cash_book", "close_balances"),
                            ("vouchers", "timing_items", "previous_close"), scoped=False),
    "cash": Module("bank-register", ("bank_statements", "owned_accounts", "statement_controls"),
                   options=("positive_means",), scoped=False, use_month_end=True),
    "supplier_payments": Module("match", ("invoices", "payments")),
    "supplier_controls": Module("process-gaps", ("payments", "invoices", "approvals"),
                               ("purchase_orders", "receipts", "approval_evidence", "compensating_controls")),
    "collections": Module("collections-close", ("ar_invoices", "ar_receipts", "receipt_allocations", "bank_credits")),
    "customer_controls": Module("ar-close", ("ar_invoices", "ar_receipts"), ("ar_credit_notes",)),
    "working_capital": Module("working-capital", ("working_capital",), ("prior_working_capital", "ar_ageing")),
    "payroll": Module("payroll", ("payroll_register", "bank_payments"), ("prior_payroll", "challans", "fnf")),
    "inventory": Module("treasury-audit", ("inventory",), use_month_end=True),
    "controller": Module("controller", ("trial_balance", "pnl", "balance_sheet"), ("prior_trial_balance",)),
    "purchase_gst": Module("gst-itc", ("books", "gstr2b"), ("receipt_evidence",), scoped=False, use_month_end=True),
    "sales_gst": Module("tax-crossfile", ("sales_register", "gstr1", "gstr3b")),
    "tds": Module("tax-crossfile", ("books_tds",), ("portal_26as", "tds_challans"), one_of=("portal_26as", "tds_challans")),
    "budget": Module("fpa-audit", ("budget", "actual"), options=("variance_pct", "min_variance_amount")),
    "profitability": Module("profitability", ("profitability_entries", "profitability_controls"), ("shared_allocations",)),
    "forecast": Module("cfo-cashflow", (), ("input", "open_invoices"), options=("min_cash_buffer",), use_month_end=True),
}
TAX_COUNTRIES = {"purchase_gst": "IN", "sales_gst": "IN", "tds": "IN",
                 "uk_statutory": "UK", "uae_statutory": "AE", "us_statutory": "US"}
# New checks must be selected explicitly in recurring approvals.
EXPLICIT_MODULES = {
    "bank_patterns": Module("bank-patterns", ("bank_statements",), ("bank_coverage", "return_expectations", "owned_accounts"),
                            options=("positive_means", "transfer_days"), use_month_end=True),
    "marketplace": Module("fpa-audit", ("orders", "settlements")),
    "delivery_billing": Module("discrepancies", ("invoice_lines", "goods_receipts"), ("invoices", "rate_cards", "po_lines")),
}
ON_DEMAND = {
    **EXPLICIT_MODULES,
    "uk_statutory": Module("uk-audit", (), ("vat_books", "vat_return", "payroll_register", "rti_remittances",
                                           "dormant_entities", "revenue", "tax_summary"), min_one_input=True),
    "uae_statutory": Module("uae-audit", (), ("vat_books", "vat_return", "tax_summary", "payroll_register",
                                             "wps_transfers", "revenue"), min_one_input=True),
    "us_statutory": Module("us-audit", (), ("vendors", "vendor_payments", "sales_tax_books", "sales_tax_returns",
                                           "payroll_register", "form_941_payments", "form_941_returns",
                                           "tax_summary", "mileage"), min_one_input=True),
    "duplicate_payments": Module("duplicates", ("input",), options=("date_window", "tolerance")),
    "vendor_controls": Module("vendors", ("vendors",), ("payments", "vendor_changes")),
    "procurement": Module("procurement", ("bids",), ("awards",)),
    "expense_channels": Module("treasury-audit", (), ("card_txns", "reimbursements", "petty_cash", "bank_charges"),
                               min_one_input=True, use_month_end=True),
    "operational_controls": Module("operational-review", ("reviews",), ("operational_proof",), use_month_end=True),
    "asset_continuity": Module("asset-continuity", (), ("asset_purchases", "asset_register", "asset_usage", "open_payables", "operating_dependencies"),
                               options=("idle_days", "horizon_days"), min_one_input=True, use_month_end=True),
    "forensics": Module("forensics", (), ("payments", "vendors", "employees", "inflows", "journals"), min_one_input=True),
    "dashboard_review": Module("dashboard-review", ("reported_metrics", "metric_controls")),
    "register": Module("register", ("pos_events",), ("bookings", "settlements", "return_evidence"), options=("lag_days", "tolerance"),
                       use_month_start=True, use_month_end=True),
    "discrepancies": Module("discrepancies", ("invoice_lines",), ("invoices", "po_lines", "goods_receipts", "rate_cards"),
                            options=("tolerance",)),
    "completeness": Module("completeness", (), ("invoices", "payments", "purchase_orders", "goods_receipts"),
                           options=("approval_threshold", "split_window_days", "split_lower_ratio"), min_one_input=True),
}
WORKSTREAMS = {**MODULES, **ON_DEMAND}
# A role run includes these only when the plan has their records, so a review without them can still finish.
RUN_WHEN_SUPPLIED = frozenset({"register", "discrepancies", "completeness"})
_INAPPLICABLE = {"payroll", "inventory", "purchase_gst", "sales_gst", "tds", "budget", "supplier_controls", "profitability"}
_BRIEF_INPUTS = ("pnl", "ar_ap")
_REPEATED_WORKSTREAMS = {"bank_to_books", "purchase_gst", "sales_gst", "tds"}

# Counts come from the check receipts. Never treat the number of rows as proof of settlement.
_REVIEW_COUNTS = {
    "bank_patterns": {"posted_bank_movements": "posted movements", "return_cases_reviewed": "return cases",
                      "recurring_comparisons": "recurring debit comparisons", "transfer_refs_checked": "transfer references"},
    "marketplace": {"marketplace_orders_rows": "order rows", "marketplace_settlements_rows": "settlement rows"},
    "delivery_billing": {"invoice_lines": "invoice lines", "goods_receipts": "delivery rows"},
    **{name: {field: field.replace("_", " ") + " rows" for field in ON_DEMAND[name].optional}
       for name in TAX_COUNTRIES if name in ON_DEMAND},
    "bank_to_books": {"matched_postings": "matched postings", "outstanding_timing_items": "timing items"},
    "cash": {"posted_movements": "posted movements", "paired_transfers": "paired transfers"},
    "supplier_payments": {"matched_exact": "exact matches", "matched_split_or_batch": "split or batch matches",
                          "matched_net_of_deduction": "net matches", "partial_open_invoices": "partly paid invoices",
                          "unmatched_open_invoices": "unmatched invoices", "unmatched_payments": "unmatched payments"},
    "supplier_controls": {"payments": "payments", "approvals": "approval records"},
    "collections": {"matched_settlements": "matched bank settlements", "receipts": "customer receipts"},
    "customer_controls": {"ar_invoices_rows": "invoices", "ar_receipts_rows": "receipts"},
    "working_capital": {"current": "current records", "ageing_bands": "ageing bands"},
    "payroll": {"payroll_register_rows": "payroll entries", "gross_to_net_checked": "gross-to-net checks",
                "bank_payments_rows": "bank payout rows"},
    "inventory": {"inventory_rows": "inventory rows", "inventory_values_compared": "cost and resale value comparisons"},
    "controller": {"trial_balance_rows": "trial balance rows", "balance_sheet_rows": "balance sheet rows"},
    "purchase_gst": {"exact_matches": "exact matches", "books_rows": "purchase rows", "gstr2b_rows": "GSTR-2B rows",
                     "supplier_registration_questions": "supplier GSTIN questions", "mismatches_count": "value or tax differences",
                     "in_books_missing_in_gstr2b_count": "only in books", "in_gstr2b_missing_in_books_count": "only in GSTR-2B"},
    "sales_gst": {"sales_register_rows": "sales rows", "gstr1_rows": "GSTR-1 rows", "gstr3b_rows": "GSTR-3B rows"},
    "tds": {"books_tds_rows": "TDS rows", "portal_26as_rows": "Form 26AS rows"},
    "budget": {"budget_rows": "budget rows", "actual_rows": "actual rows"},
    "profitability": {"lines": "business lines", "entries": "entries"},
    "forecast": {"transactions_total": "cash movements"},
    "duplicate_payments": {"total_records": "payment rows", "repeated_export_rows_excluded": "repeated copies excluded"},
    "vendor_controls": {"vendors_total": "suppliers", "paid_vendors_missing_bank": "paid suppliers missing bank details"},
    "procurement": {"bids": "bids", "awards": "awards"},
    "expense_channels": {"card_rows": "card rows", "reimbursement_rows": "reimbursements", "petty_cash_rows": "cash entries", "bank_fee_rows": "fee rows"},
    "operational_controls": {"reviews": "reviews", "proof_rows": "supporting rows"},
    "asset_continuity": {"registered_assets": "registered assets", "in_scope_payables": "payables"},
    "forensics": {"payments_total": "payments", "vendors_total": "suppliers", "inflows_total": "inflows", "journals_total": "journal rows", "employees_total": "employees"},
    "dashboard_review": {"report_rows": "reported metrics", "control_rows": "comparison rows"},
    "register": {"register": "till entries", "books": "sales book rows", "settlements": "banked or settled rows",
                 "return evidence": "return records"},
    "discrepancies": {"invoice_lines": "bill lines", "po_lines": "order lines", "goods_receipts": "receipt lines", "rate_cards": "agreed rates"},
    "completeness": {"invoices": "bills", "payments": "payments", "purchase_orders": "orders", "goods_receipts": "receipts"},
}


def _checked_answer(name: str, result: dict[str, Any], currency: str) -> str:
    summary = result["input_summary"]
    parts = [f"{summary[key]} {label}" for key, label in _REVIEW_COUNTS[name].items() if summary.get(key) is not None]
    if any(gap.get("kind") == "check_input_scope_unverified" for gap in result["coverage_limitations"]):
        return "Confirm the company, period and currency before using these figures."
    if name == "cash" and not result["coverage_limitations"]:
        closing = result["cash_register_review"]["bank_closing_by_currency"].get(currency)
        if closing is not None:
            parts.insert(0, f"Closing cash {currency} {closing}")
        from checks.bank_register import credit_line_text
        parts.extend(credit_line_text(line) for line in result["cash_register_review"].get("credit_lines") or [] if line["currency"] == currency)
    elif name == "bank_to_books":
        parts.insert(0, result["bank_close_review"]["state"].replace("_", " ").capitalize())
    elif name == "collections" and (settled := result.get("customer_settlements")):
        if all(row["currency"] == currency for row in settled):
            total = sum((parse_decimal(row["amount"], "matched credit") for row in settled), Decimal(0))
            parts.insert(0, f"Matched bank credits {currency} {fmt_report_amount(total, currency)}")
    elif name == "payroll":
        if summary.get("net_pay_total") is not None:
            parts.insert(0, f"Register net pay {currency} {summary['net_pay_total']}")
        if not summary.get("bank_payments_rows"):
            parts.append("payment unverified")
        differences = [row for row in result.get("findings", []) if row["kind"] == "payroll_bank_net_pay_mismatch"
                       and row.get("currency") == currency and row.get("excess_amount") is not None]
        if differences:
            largest = max(parse_decimal(row["excess_amount"], "pay difference") for row in differences)
            parts.append(f"largest bank-to-register difference {currency} {fmt_report_amount(largest, currency)}")
    elif name == "working_capital" and (capital := result.get("working_capital")):
        if capital.get("operating_working_capital") is not None:
            parts.insert(0, f"Operating working capital {currency} {capital['operating_working_capital']}")
        for key, label in (("dso", "Receivables"), ("dio", "Inventory"), ("dpo", "Payables"), ("cash_conversion_cycle", "Cash cycle")):
            measure = capital.get(key, {})
            if measure.get("days") is not None:
                qualifier = " estimated" if measure["status"] == "estimate" else ""
                parts.append(f"{label} {measure['days']}{qualifier} days")
    elif name == "dashboard_review":
        metrics = result.get("dashboard_metrics", [])
        parts.append(f"{sum(row['status'] == 'agrees' for row in metrics)} agree")
        if different := next((row for row in metrics if row["status"] == "differs"), None):
            parts.insert(0, f"{different['metric_key']} shows {different['reported_value']} against "
                            f"{different['control_value']} {different['unit']} in the comparison records")
    elif name == "controller":
        for key, label in (("total_debit", "Debits"), ("total_credit", "credits")):
            if summary.get(key) is not None:
                parts.append(f"{label} {currency} {summary[key]}")
    elif name == "profitability" and (profit := result.get("profitability")):
        if profit.get("company_operating_profit") is not None:
            complete = profit["status"] == "reconciled"
            metric = "operating_profit" if complete else "direct_contribution"
            label = "operating profit" if complete else "contribution before shared costs"
            lowest = min(profit["lines"], key=lambda row: parse_decimal(row[metric], metric))
            parts.insert(0, f"Company operating profit {currency} {profit['company_operating_profit']}")
            parts.append(f"lowest {label} for {lowest['business_line']} at {currency} {lowest[metric]}")
            if complete:
                # A cost assigned to a line may remain after exit. Show one material example.
                exposed = (row for row in profit["lines"] if row["loss_making"]
                           and parse_decimal(row["direct_contribution"], "direct contribution") > 0)
                example = min(exposed, key=lambda row: parse_decimal(row["operating_profit"], "operating profit"), default=None)
                if example:
                    parts.append(f"{example['business_line']} contributes {currency} {example['direct_contribution']} "
                                 f"before shared costs and reports {currency} {example['operating_profit']} after allocation. "
                                 "Check which costs would actually stop before deciding to exit")
    elif name == "forecast":
        weeks = summary.get("rolling_13_week_forecast", {}).get(currency, [])
        outlook = summary.get("currency_summary", {}).get(currency, {}).get("cash_outlook")
        if outlook:
            parts.insert(0, f"Projected low {currency} {outlook['trough_cash']} in week {outlook['trough_week']}")
            if outlook["first_below_start"]:
                parts.insert(0, f"First below the minimum in the week starting {outlook['first_below_start']}")
                if outlook.get("first_below_date"):
                    parts.insert(0, f"Check available funds before {outlook['first_below_date']}")
                parts.append(f"largest projected gap {currency} {outlook['projected_gap']}")
        elif weeks and weeks[-1].get("cumulative_net_movement") is not None:
            parts.insert(0, f"Projected net movement through {weeks[-1]['week_end']} is {currency} "
                            f"{weeks[-1]['cumulative_net_movement']}, available cash unknown")
    if findings := result.get("findings"):
        parts.append(f"{len(findings)} flagged for review")
    return ", ".join(parts)


_FOLLOW_UP = {
    "projected_cash_crunch": "Check cleared funds before the first shortfall. Exclude later receipts and confirm a funding option in time.",
    "cash_buffer_breach": "Check which commitments would consume the reserve and what remains available before each due date.",
    "payroll_bank_net_pay_mismatch": "Check the pay run, split transfers, adjustments and reversals for the affected employee.",
    "repeated_payroll_register_entry": "Compare the repeated rows with the approved pay run and each bank payment before asking for money back.",
    "payroll_gross_to_net_difference": "Compare earnings, deductions and adjustments with the approved payslip.",
    "payroll_bank_unregistered_disbursement": "Check the beneficiary privately against the approved register and any separate settlement before seeking recovery.",
    "payroll_statutory_deduction_challan_mismatch": "Compare deductions with remittance receipts for the same period and head. Keep employee settlement separate.",
    "unresolved_ar_receipt_allocation": "Trace the bank credit and remittance to the invoice before asking the customer to pay.",
    "customer_receipt_lapping": "Compare customer remittance, posting dates and later reversals before treating a receipt as missing.",
    "reported_pnl_profit_footing_mismatch": "Rebuild reported profit from signed source lines before using it to decide spending.",
    "cash_balance_tieout_mismatch": "Reconcile the statement date, accounts and transfers before using the cash balance.",
    "persistent_suspense_or_clearing_balance": "Trace unmatched postings to their original entries and subsequent clearing before proposing an adjustment.",
    "uncleared_intercompany_balance": "Compare both entities' postings, currency and cutoff before eliminating the balance.",
    "bva_variance_outlier": "Separate price, volume, mix and timing using the approved plan and actual records. Preserve any unexplained difference.",
    "gst_supplier_registration_difference": "Check the GSTIN on the original invoice against the supplier branch and GSTR-2B.",
    "slow_moving_or_obsolete_inventory": "Check recent sales, selling costs and stock movement before changing the valuation.",
    "procurement_shared_submission_account": "Confirm who submitted each bid and whether the shared login was authorized.",
    "bank_fee_above_supplied_rate": "Check the debit against the effective tariff, taxes and any refunds.",
    "round_sum_high_value_anomalies": "Compare the round payments with their invoices and approvals.",
}


def _next_check(item: dict[str, Any]) -> str:
    if item.get("next_check"):
        return str(item["next_check"])
    if item.get("reason"):
        return str(item["reason"])
    for key, prefix in (("missing", "Get "), ("any_of", "Start with one of ")):
        if item.get(key):
            return prefix + ", ".join(field.replace("_", " ") for field in item[key]) + "."
    if item.get("coverage"):
        return str(item["coverage"][0].get("detail") or "Check the missing evidence in the case report.")
    if item.get("findings"):
        return "Review the flagged records in the case report."
    return ""


def _month_list(months: list[str]) -> str:
    """Name the months, with a run of months as "first to last"."""
    runs: list[list[str]] = []
    for month in months:
        year, number = (int(part) for part in month.split("-"))
        before = f"{year - (number == 1):04d}-{(number - 2) % 12 + 1:02d}"
        if runs and runs[-1][-1] == before:
            runs[-1].append(month)
        else:
            runs.append([month])
    return ", ".join(run[0] if len(run) == 1 else f"{run[0]} to {run[-1]}" for run in runs)


def _months_held(rows: list[dict[str, Any]], scope: dict[str, str]) -> list[str]:
    """The months this company's rows in a file belong to."""
    company = {key: value for key, value in scope.items() if key != "period"}
    months: set[str] = set()
    for row in rows:
        if review_scope_match(row, company) == "outside_scope":
            continue
        with contextlib.suppress(ValueError, KeyError):
            months |= {value for value in recorded_scope_values(row, "period") if re.fullmatch(r"\d{4}-\d{2}", value)}
    return sorted(months)


def _other_months(path: Path, rows: list[dict[str, Any]], scope: dict[str, str]) -> str:
    months = _months_held(rows, scope)
    if not months or scope["period"] in months:
        return ""
    return (f"{path.name} has no rows for {scope['period']}. It holds {_month_list(months)}. "
            f"Supply {scope['period']}, or review one of the months it holds.")


def _portal_return(path: Path) -> tuple[str, str] | None:
    """The registration and month (YYYY-MM) that a tax portal's own GSTR-2B JSON states for the whole file."""
    if path.suffix.lower() != ".json":
        return None
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    body = document.get("data", document) if isinstance(document, dict) else None
    if not isinstance(body, dict):
        return None
    month = re.fullmatch(r"(0[1-9]|1[0-2])(\d{4})", str(body.get("rtnprd") or ""))
    registration = str(body.get("gstin") or "").strip().upper()
    return (registration, f"{month[2]}-{month[1]}") if month and registration else None


class CaseInputMissing(FinDataError):
    """The declared path is authorized but currently unavailable."""


def _plain(name: str) -> str:
    return name.replace("_", " ").replace("-", " ")


def _family(name: str | None) -> str:
    return (name or "").replace("-", "_")


def _withhold(module: dict[str, Any], finding_ids: list[str]) -> None:
    """Take this check's figures out of the reports until the source of its finding is repaired."""
    for field in ("answer", "material_variances", "profitability", "dashboard_metrics", "working_capital", "liquidity", "credit_lines"):
        module.pop(field, None)
    module["withheld"] = finding_ids
    module["status"] = "needs_review"
    module["next_check"] = f"Figures withheld. Repair the source reference of {', '.join(finding_ids)}, then run this check again."


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FinDataError(f"{label} must be an object.")
    return value


def _only_keys(value: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    if extra := value.keys() - set(keys):
        raise FinDataError(f"Unknown {label} field(s): {', '.join(sorted(extra))}.")


def authorized_case_file(case: Path, roots: list[Path], raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    path = (path if path.is_absolute() else case / path).resolve()
    if not any(path.is_relative_to(root) for root in roots):
        raise FinDataError(f"Use a file in the authorized source roots or case working directory: {path.name}.")
    if not path.is_file():
        raise CaseInputMissing(f"Get the declared source or update the plan with its current path: {path.name}.")
    return path


def _period_bounds(period: str) -> tuple[date, date]:
    try:
        beginning = date.fromisoformat(f"{period}-01")
    except ValueError as exc:
        raise FinDataError("Use a calendar month (YYYY-MM) as the case reporting period.") from exc
    return beginning, beginning.replace(day=calendar.monthrange(beginning.year, beginning.month)[1])


def _in_process_main(script: str) -> Callable[[list[str] | None], int] | None:
    """Resolve sibling CLI entrypoints in-process to avoid redundant Python startup."""
    target = Path(__file__).resolve().with_name(script)
    mod_file: str | None
    entry: Callable[[list[str] | None], int]
    if script == "case_manager.py":
        import case_manager

        mod_file, entry = getattr(case_manager, "__file__", None), case_manager.main
    elif script == "verify_checks.py":
        import verify_checks

        mod_file, entry = getattr(verify_checks, "__file__", None), verify_checks.main
    elif script == "triage.py":
        import triage

        mod_file, entry = getattr(triage, "__file__", None), triage.main
    elif script == "cfo_brief.py":
        import cfo_brief

        mod_file, entry = getattr(cfo_brief, "__file__", None), cfo_brief.main
    elif script == "review_report.py":
        import review_report

        mod_file, entry = getattr(review_report, "__file__", None), review_report.main
    elif script == "finance_plan.py":
        import finance_plan

        mod_file, entry = getattr(finance_plan, "__file__", None), finance_plan.main
    else:
        return None
    return entry if mod_file and Path(mod_file).resolve() == target else None


# Catch specialist import, invocation and result-shape failures only at tool boundaries.
_TOOL_FAILURES = (ImportError, SyntaxError, OSError, subprocess.SubprocessError, sqlite3.Error,
                  RuntimeError, TypeError, ValueError, LookupError, AttributeError, ArithmeticError)


def _run(script: str, *args: str | Path) -> tuple[dict[str, Any], int]:
    try:
        return _invoke(script, *args)
    except _TOOL_FAILURES as exc:
        # A specialist may be missing or broken on this host. Never echo raw records.
        return {"tool_defect": True, "error": f"{script} failed ({type(exc).__name__}). Repair and rerun."}, 2


def _invoke(script: str, *args: str | Path) -> tuple[dict[str, Any], int]:
    argv = [str(arg) for arg in args]
    entry = _in_process_main(script)
    if entry is not None:
        stdout, stderr = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = entry(argv)
        except SystemExit as exc:
            raw_code = exc.code
            code = 0 if raw_code is None else raw_code if isinstance(raw_code, int) else 2
        messages: tuple[str, str] = (stdout.getvalue(), stderr.getvalue())
    else:
        result = subprocess.run(  # nosec B603 - executable and script are fixed local tools
            [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve().with_name(script)), *argv],
            capture_output=True, encoding="utf-8", check=False,
        )
        code = result.returncode
        messages = (result.stdout, result.stderr)
    for message in messages:
        try:
            obj = json.loads(message)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj, code
    return {"tool_defect": True, "error": f"{script} exited with code {code} without a structured result."}, code or 2


def open_repairs(case: Path) -> dict[str, dict[str, Any]]:
    """Only a verified rerun referencing the current defect can release a hold."""
    holds: dict[str, dict[str, Any]] = {}
    for entry in _read_jsonl(workspace_output_path("investigation-log.jsonl", case)):
        if entry.get("tool") != "finance_department.py":
            continue
        for issue in entry.get("defects", []):
            holds[issue["workstream"]] = issue
        if ref := entry.get("verified_repair"):
            name = next((k for k, v in holds.items() if v["ref"] == ref), None)
            if name and _intact_repair(case, entry, name):
                del holds[name]
    return holds


def _intact_repair(case: Path, entry: dict[str, Any], name: str) -> bool:
    """A missing or altered repair receipt puts the check back on hold."""
    try:
        outputs = entry["outputs"]
        path = Path(outputs["out_file"]).resolve()
        if not path.is_relative_to(workspace_output_path("working/finance-close", case)) or sha256_file(path) != outputs["out_sha256"]:
            return False
        result = read_json(path)
        if result["verified_repair"] != entry["verified_repair"] or result["report"]["review"]["passed"] is not True:
            return False
        item = result["workstreams"][name]
        checks = item.get("accounts", [item])
        for check in checks:
            receipt = check["receipt"]
            source = Path(receipt["path"]).resolve()
            if not source.is_relative_to(path.parent) or sha256_file(source) != receipt["sha256"]:
                return False
        return bool(checks)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


class FinanceClose:
    def __init__(self, case: Path, plan_path: Path | None = None, *, run_key: str | None = None) -> None:
        self.case = workspace_output_path(case)
        manifest = read_json(self.case / "evidence-manifest.json")
        meta = manifest.get("case_meta") or {}
        self.scope = normalize_review_scope(meta.get("review_scope"))
        if self.scope["period"] != meta.get("period"):
            raise FinDataError("Initialize this case with an explicit review scope and the same case month.")
        self.beginning, self.ending = _period_bounds(self.scope["period"])
        self.store, self.company = resolve_case_store_settings(manifest)
        if not self.store:
            raise FinDataError("Use the company's shared local store when initializing the case for recurring closes.")
        self.roots = [Path(root).expanduser().resolve() for root in manifest.get("authorized_roots", [])]
        self.working = workspace_output_path("working", self.case)
        self.roots.append(self.working)
        self.plan = _object(read_json(self._input(plan_path)), "Close plan") if plan_path is not None else {}
        _only_keys(self.plan, ("modules", "brief", "draft_outlook"), "close plan")
        self.modules = _object(self.plan.get("modules", {}), "Close modules")
        _only_keys(self.modules, tuple(WORKSTREAMS), "module")
        if run_key is not None and not re.fullmatch(r"[a-f0-9]{64}", run_key):
            raise FinDataError("Use the approved workflow's exact revision key.")
        self.directory = workspace_output_path(f"working/finance-close/{run_key or uuid4().hex}", self.case)
        self.allow_non_private = bool(meta.get("allow_non_private_dir"))
        self.case_args = ["--case-dir", str(self.case)]
        self.write_args = ["--allow-non-private-dir"] if meta.get("allow_non_private_dir") else []
        self.holds = open_repairs(self.case)
        self.repair_ref: str | None = None
        self.receipts: dict[str, Path] = {}
        self.completed: dict[str, Path] = {}
        self.review_keys: dict[str, list[str]] | None = None

    def draft_outlook(self, snapshot: str | None) -> dict[str, Any]:
        if not snapshot:
            return {"status": "waiting_for_evidence", "next_evidence": "Confirm this month's revenue and operating costs to draft the next outlook."}
        config = _object(self.plan["draft_outlook"], "Draft outlook")
        _only_keys(config, ("assumptions",), "draft outlook")
        flags: list[str | Path] = []
        if "assumptions" in config:
            flags.extend(("--assumptions", self._input(config["assumptions"])))
        result, code = _run("finance_plan.py", *self.case_args, "--next-month", "--source-snapshot-version", snapshot, *flags)
        if code:
            return {"status": "error", "reason": result.get("error", "Could not draft the next-month outlook.")}
        return result

    def brief_files(self) -> tuple[dict[str, list[Path]], list[str]]:
        inputs = _object(self.plan.get("brief", {}), "Brief inputs")
        files: dict[str, list[Path]] = {}
        pending = []
        for key, value in inputs.items():
            try:
                files.update(self._files({key: value}, _BRIEF_INPUTS))
            except CaseInputMissing as exc:
                pending.append(str(exc))
        return files, pending

    def workstreams(self, selected: list[str]) -> list[str]:
        requested = set(selected) if selected else MODULES.keys() | self.modules.keys()
        return [name for name in WORKSTREAMS if name in requested]

    def _input(self, raw: str | Path) -> Path:
        return authorized_case_file(self.case, self.roots, raw)

    def _files(self, files: dict[str, Any], keys: tuple[str, ...]) -> dict[str, list[Path]]:
        _only_keys(files, keys, "input")
        result = {}
        for key, value in files.items():
            values = value if key == "bank_statements" and isinstance(value, list) else [value]
            if not values or any(not isinstance(path, str) or not path.strip() for path in values):
                raise FinDataError(f"Supply a valid path for {key}.")
            result[key] = [self._input(path) for path in values]
        return result

    def _require_rows(self, path: Path, scope: dict[str, str] | None = None, *, gst_portal: bool = False) -> None:
        if gst_portal:
            from checks.gst_reconcile import load_gstr2b_records
            rows = load_gstr2b_records(path)
        else:
            rows = load_records(path)
        wanted = scope if scope is not None else self.scope
        if gst_portal and (filed := _portal_return(path)):
            if filed != (wanted["registration_id"].upper(), wanted["period"]):
                raise FinDataError(f"{path.name} is the return of {filed[0]} for {filed[1]}. "
                                   f"This review needs {wanted['registration_id']} for {wanted['period']}.")
            if not rows:
                raise FinDataError(f"{path.name} lists no supplier documents. Confirm that the download is complete.")
            return
        if other := _other_months(path, rows, wanted):
            raise FinDataError(other)
        if not rows or any(review_scope_match(row, wanted) != "included" for row in rows):
            raise FinDataError(f"Prepare {path.name} with confirmed rows for this exact review scope.")

    def _track_inputs(self, files: dict[str, list[Path]]) -> None:
        """Retain locators for selected authorized inputs without upgrading their source authority."""
        for field, paths in files.items():
            for path in paths:
                if field == "previous_close" or path.is_relative_to(self.working):
                    continue
                args = case_parser().parse_args([
                    "add-evidence", *self.case_args, "--file", str(path), "--period", self.scope["period"],
                    "--source-owner", "Unconfirmed close input", "--independence", "unverified",
                    "--description", "Selected for this review. Confirm original ownership and reporting coverage separately.",
                ])
                cmd_add_evidence(args, preserve_existing=True)

    def _verify_special_scope(self, command: str, files: dict[str, list[Path]], scope: dict[str, str]) -> None:
        if command == "bank-close":
            controls = load_records(files["close_balances"][0])
            if len(controls) != 1 or any(str(controls[0].get(field) or "") != value for field, value in {
                "entity_id": self.scope["entity_id"], "currency": self.scope["currency"],
                "period_from": self.beginning.isoformat(), "period_through": self.ending.isoformat(),
            }.items()):
                raise FinDataError("Bank close controls must match this entity, currency and full calendar month.")
        elif command == "bank-register":
            for key, paths in files.items():
                for path in paths:
                    rows = load_records(path)
                    if not rows or any(row.get("entity_id") != self.scope["entity_id"] or (
                        key != "owned_accounts" and row.get("currency") != self.scope["currency"]
                    ) for row in rows):
                        raise FinDataError(f"Confirm the bank entity and currency in {path.name}.")
        elif command == "gst-itc":
            for key, paths in files.items():
                self._require_rows(paths[0], scope, gst_portal=key == "gstr2b")

    def checked_cash(self) -> str | None:
        if "cash" not in self.completed:
            return None
        result = read_json(self.completed["cash"])
        if result["coverage_limitations"] or not result["cash_register_review"].get("verified_statements"):
            return None
        closing = result["cash_register_review"]["bank_closing_by_currency"].get(self.scope["currency"])
        if closing is not None and not isinstance(closing, str):
            raise FinDataError("Recheck the bank closing balance in the selected currency.")
        return closing

    def credit_lines(self) -> list[dict[str, Any]]:
        """Overdraft accounts at this close, which the cash figures leave out."""
        lines: list[dict[str, Any]] = read_json(self.completed["cash"])["cash_register_review"].get("credit_lines") or []
        return [line for line in lines if line["currency"] == self.scope["currency"]]

    def _blocked_by_month(self, files: dict[str, list[Path]], gaps: list[dict[str, Any]], scope: dict[str, str]) -> str:
        blocked = " ".join(str(gap.get("detail")) for gap in gaps if gap.get("kind") == "check_scope_blocked")
        return next((other for path in (path for paths in files.values() for path in paths)
                     if path.name in blocked and (other := _other_months(path, load_records(path), scope))), "")

    def bank_liquidity(self, result: dict[str, Any]) -> dict[str, Any] | None:
        """Link a forecast to the same checked bank accounts at this close."""
        inputs, params = result["input_summary"], result["parameters"]
        currency = self.scope["currency"]
        if params["as_of_date"] != self.ending.isoformat() or not forecast_bank_receipt(self.case, result, self.scope):
            return None
        floor = parse_decimal(params["min_cash_buffer"], "cash minimum")
        balance = parse_decimal(params["opening_cash"], "bank balance")
        return {
            "key": cash_review_key(inputs["opening_cash_bank_accounts"]),
            "currency": currency, "as_of": params["as_of_date"], "checked_cash": params["opening_cash"],
            "minimum": params["min_cash_buffer"],
            "current_gap": fmt_report_amount(max(Decimal("0"), floor - balance), currency),
            # A history too short to project still leaves the current gap to review.
            **(inputs["currency_summary"][currency].get("cash_outlook") or {"first_below_start": None}),
        }

    def run_module(self, name: str, spec: Module, raw: Any, index: int = 0, *, preview: bool = False,
                   planned_cash: bool = False) -> dict[str, Any]:
        config = _object(raw, name)
        metadata = ("budget_series",) if name == "budget" else ()
        _only_keys(config, ("inputs", "options", "prior_period", "history_periods", "not_applicable", "registration_id", "previous_case_dir", *metadata), name)
        if "not_applicable" in config:
            reason = config["not_applicable"]
            if name not in _INAPPLICABLE | ON_DEMAND.keys() or len(config) != 1 or not isinstance(reason, str) or not reason.strip():
                raise FinDataError(f"Supply a reason for inapplicability for an optional module ({name}).")
            return {"status": "not_applicable", "reason": reason.strip()}
        raw_files = _object(config.get("inputs", {}), f"{name} inputs")
        if name == "payroll" and "challans" in raw_files and self.scope["jurisdiction"] != "IN":
            raise FinDataError("Use an India case for payroll challans.")
        if spec.min_one_input and not raw_files:
            return {"status": "waiting_for_evidence", "any_of": list(spec.optional)}
        # A register alone supports salary arithmetic. The payroll check keeps disbursement open.
        missing = [key for key in spec.required if key not in raw_files]
        register_only = name == "payroll" and missing == ["bank_payments"]
        if missing and (not register_only or (preview and self.review_keys is None)):
            return {"status": "waiting_for_evidence", "missing": missing}
        if spec.one_of and not any(key in raw_files for key in spec.one_of):
            return {"status": "waiting_for_evidence", "any_of": list(spec.one_of)}
        files = self._files(raw_files, spec.required + spec.optional)
        options = _object(config.get("options", {}), f"{name} options")
        _only_keys(options, spec.options, "option")
        flags = [flag for key, paths in files.items() for path in paths for flag in ("--" + key.replace("_", "-"), str(path))]
        budget_series = ""
        if name == "budget":
            budget_series = config.get("budget_series", "monthly-operating-budget")
            if (not isinstance(budget_series, str) or not budget_series.strip()
                    or len(budget_series) > 100 or "/" in budget_series):
                raise FinDataError("Supply a stable budget series name without a slash.")
            flags.append("--require-paired-budget")
        for key, value in options.items():
            if not isinstance(value, str) or not value or value.startswith("--"):
                raise FinDataError(f"Supply a string value for {key}.")
            flags.append(f"--{key.replace('_', '-')}={value}")
        if name == "delivery_billing":
            flags.extend(("--flag-underpricing", "--flag-underbilled-delivery"))
        if spec.use_month_start:
            flags.extend(("--scope-start", self.beginning.isoformat()))
        if spec.use_month_end:
            flags.extend(("--as-of-date", self.ending.isoformat()))
        if name in {"cash", "bank_patterns"} and "positive_means" not in options:
            return {"status": "waiting_for_evidence", "missing": ["positive_means"]}
        if not preview and name == "controller" and (cash := self.checked_cash()) is not None:
            flags.extend(("--bank-closing-cash", cash))
        if "previous_case_dir" in config:
            previous_case = config["previous_case_dir"]
            if name != "bank_to_books" or not isinstance(previous_case, str) or not previous_case.strip() or "previous_close" not in files:
                raise FinDataError("Use previous_case_dir with a saved previous_close for bank-to-books.")
            flags.extend(("--previous-case-dir", str(workspace_output_path(previous_case))))
        scope = dict(self.scope)
        if name in TAX_COUNTRIES:
            registration = config.get("registration_id", self.scope.get("registration_id") if name != "tds" else None)
            if not registration:
                return {"status": "waiting_for_evidence", "missing": ["confirmed filing registration"]}
            if self.scope.get("registration_id") and registration != self.scope["registration_id"]:
                raise FinDataError("This filing registration differs from the case. Use the matching case for that registration.")
            scope = normalize_review_scope({**scope, "registration_id": registration})
        elif "registration_id" in config:
            raise FinDataError("Specify a filing registration for a tax module only.")
        periods = {key: config[key] for key in ("prior_period", "history_periods") if key in config}
        use_scoped_command = spec.scoped
        using_register = name == "forecast" and "cash" in self.completed and "input" not in files
        if using_register:
            if "open_invoices" in files:
                self._require_rows(files["open_invoices"][0])
            flags.extend(("--cash-register", str(self.completed["cash"])))
            use_scoped_command = False
        depends_on_cash = preview and planned_cash and name == "forecast" and "input" not in files
        if name == "forecast" and not using_register and not files and not depends_on_cash:
            return {"status": "waiting_for_evidence", "any_of": ["cash", "input", "open_invoices"]}
        if self.review_keys is not None:
            # Bind each account's settings and authorized source bytes before execution.
            sources = {field: [(str(path), sha256_file(path)) for path in paths] for field, paths in files.items()}
            binding: list[Any] = [config, sources]
            if name == "controller" or (name == "forecast" and "input" not in files):
                binding.append(self.review_keys.get("cash", []))
            digest = hashlib.sha256(json.dumps(binding, sort_keys=True, default=str).encode()).hexdigest()
            self.review_keys.setdefault(name, []).append(digest)
        if preview:
            if depends_on_cash:
                return {"status": "depends_on", "workstream": "cash"}
            if register_only:
                return {"status": "waiting_for_evidence", "missing": missing, "partial_check": "payroll_register"}
            return {"status": "inputs_present"}
        if use_scoped_command:
            flags.extend(("--scope-json", json.dumps({**scope, **periods})))
        else:
            if periods:
                raise FinDataError(f"History-period options are unavailable for this {name} evidence path.")
            self._verify_special_scope(spec.command, files, scope)
        self._track_inputs(files)
        key = f"{name}-{index}" if index else name
        output = self.directory / f"{key}.json"
        result, code = _run("verify_checks.py", spec.command, *self.case_args, *self.write_args, *flags,
                            "--default-currency", self.scope["currency"], "--out", output, "--force-rerun",
                            "--max-stdout-findings", "1")
        if code:
            return {"status": "error", "reason": result.get("error", f"{spec.command} exited with code {code}."),
                    **({"tool_defect": True} if result.get("tool_defect") else {})}
        try:
            result, receipt = read_check_receipt(str(output), str(self.case), spec.command)
        except (CaseError, FinDataError, OSError, ValueError):
            return {"status": "error", "reason": "Check output could not be verified. Repair and rerun.", "tool_defect": True}
        gaps = result.get("coverage_limitations", [])
        if (not isinstance(result.get("findings"), list) or not isinstance(gaps, list)
                or any(not isinstance(row, dict) or not row.get("kind") for row in result["findings"])
                or any(not isinstance(gap, dict) or not (gap.get("kind") or gap.get("detail")) for gap in gaps)
                or not receipt.get("path") or not receipt.get("sha256")):
            return {"status": "error", "reason": "Invalid check output. Repair and rerun.", "tool_defect": True}


        if name == "tds" and "portal_26as" not in files:
            gaps = [*gaps, {"kind": "tds_customer_credits_not_compared",
                            "detail": "Tax that customers deducted from this company was not compared. Supply Form 26AS for that part."}]
        status = "waiting_for_evidence" if result.get("scope_state") == "blocked" else "needs_review" if gaps else "checked"
        module = {"status": status, "receipt": receipt, "findings": len(result.get("findings", [])),
                  "coverage": [{"kind": gap.get("kind"), "detail": gap.get("detail")} for gap in gaps]}
        if status == "waiting_for_evidence" and (other := self._blocked_by_month(files, gaps, scope)):
            module["next_check"] = other
        if module["findings"] and status != "waiting_for_evidence":
            module["exception_set"] = hashlib.sha256(json.dumps(result["findings"], sort_keys=True).encode()).hexdigest()
        if status != "waiting_for_evidence":
            module["answer"] = _checked_answer(name, result, self.scope["currency"])
            if not any(gap.get("kind") == "check_input_scope_unverified" for gap in gaps):
                for finding in result.get("findings", []):
                    if step := _FOLLOW_UP.get(finding["kind"]):
                        module["next_check"] = step
                        break
            if using_register and (lines := self.credit_lines()):
                module["credit_lines"] = lines
                from checks.bank_register import credit_line_text
                module["answer"] = f"{module['answer']}. Apart from this cash, " + ", ".join(credit_line_text(line) for line in lines)
            if using_register and (liquidity := self.bank_liquidity(result)):
                module["liquidity"] = liquidity
        if "profitability" in result:
            module["profitability"] = result["profitability"]
        if "dashboard_metrics" in result:
            module["dashboard_metrics"] = result["dashboard_metrics"]
        if "working_capital" in result:
            module["working_capital"] = result["working_capital"]
        if name == "budget":
            module["budget_series"] = budget_series.strip()
            module["material_variances"] = [
                {field: finding[field] for field in ("category", "currency", "budget_amount", "actual_amount",
                                                      "variance_amount", "citations")}
                for finding in result["findings"] if finding["kind"] == "bva_variance_outlier"
            ]
        # Publish only after all fields consumed by the close have been validated.
        self.receipts[key] = output
        if status != "waiting_for_evidence":
            self.completed[key] = output
        return module

    def assess_workstream(self, name: str, *, preview: bool = False, planned_cash: bool = False) -> dict[str, Any]:
        if name in self.holds and self.holds[name]["ref"] != self.repair_ref:
            return {"status": "error", "tool_defect": True, "repair_ref": self.holds[name]["ref"],
                    "reason": "Resolve the reported FinDet defect and verify this check before using it."}
        raw = self.modules.get(name, {})
        if name in TAX_COUNTRIES and TAX_COUNTRIES[name] != self.scope["jurisdiction"]:
            return {"status": "error" if name in self.modules else "not_applicable",
                    "reason": f"{name} requires a {TAX_COUNTRIES[name]} case."}

        def assess(config: Any, index: int = 0) -> dict[str, Any]:
            try:
                item = self.run_module(name, WORKSTREAMS[name], config, index, preview=preview, planned_cash=planned_cash)
                if item.get("status") not in {"checked", "needs_review", "inputs_present", "depends_on",
                                               "waiting_for_evidence", "not_applicable", "error"}:
                    raise TypeError("Missing or invalid check status.")
                return item
            except CaseInputMissing as exc:
                return {"status": "waiting_for_evidence", "reason": str(exc)}
            except (CaseError, FinDataError, OSError, ValueError) as exc:
                return {"status": "error", "reason": str(exc)}
            except _TOOL_FAILURES as exc:
                return {"status": "error", "tool_defect": True,
                        "reason": f"{name} failed ({type(exc).__name__}). Repair and rerun."}

        if name in _REPEATED_WORKSTREAMS and isinstance(raw, list) and raw:
            accounts = [assess(control, index) for index, control in enumerate(raw, 1)]
            state = next((status for status in ("error", "waiting_for_evidence", "needs_review")
                          if any(account["status"] == status for account in accounts)), "inputs_present" if preview else "checked")
            return {"status": state, "accounts": accounts}
        return assess(raw)

    def isolate_failed_findings(self, review: dict[str, Any], findings: list[dict[str, Any]],
                                modules: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Tie each review error to its finding and the checks of this run that reported it. None means the whole report is in doubt."""
        errors = review.get("errors") or []
        known = {finding["id"]: finding for finding in findings}
        if not errors or len(errors) != review.get("error_count") or any(error.get("finding_id") not in known for error in errors):
            return None
        reported = {}
        for key, path in self.receipts.items():
            document = read_json(path)
            reported[key] = (_family(document["check"]), {row.get("kind") for row in [*document["findings"], *document["coverage_limitations"]]})
        withheld = []
        for finding_id in dict.fromkeys(error["finding_id"] for error in errors):
            finding = known[finding_id]
            family = _family(finding.get("check_family"))
            keys = [key for key, (check, kinds) in reported.items()
                    if finding.get("check_kind") in kinds and (not family or family == check)]
            withheld.append({"finding_id": finding_id, "check": _plain(finding.get("check_family") or finding.get("check_kind") or "saved finding"),
                             "receipts": keys, "reason": next(error["detail"] for error in errors if error["finding_id"] == finding_id)})
        # Forecast and controller figures rest on the checked cash balance when the run has one.
        affected = {key for item in withheld for key in item["receipts"]}
        dependent = {"forecast", "controller"} & self.receipts.keys() if "cash" in affected else set()
        for key in affected | dependent:
            name, _, index = key.partition("-")
            module = modules[name]["accounts"][int(index) - 1] if index else modules[name]
            sources = [item["finding_id"] for item in withheld if key in item["receipts"] or (key in dependent and "cash" in item["receipts"])]
            _withhold(module, sources)
        return withheld

    def record_module_task(self, name: str, result: dict[str, Any]) -> dict[str, Any]:
        title = f"Review {name.replace('_', ' ')} for {self.scope['period']}"
        runs = result.get("accounts", [result])
        needs_review = result["status"] not in {"checked", "not_applicable"} or any(item.get("findings") for item in runs)
        detail = next((step for item in runs if item["status"] != "not_applicable" and (step := _next_check(item))),
                      "Review the findings and evidence in the monthly finance pack.")
        flags: tuple[str, ...] = (("--status", "blocked", "--blocker", detail) if needs_review else
                                  ("--status", "done", "--outcome", "Check completed for the supplied scope."))
        exceptions = [item["exception_set"] for item in runs if item.get("exception_set")]
        if exceptions:
            flags += ("--review-ref", hashlib.sha256(json.dumps(exceptions).encode()).hexdigest())
        data, code = _run("case_manager.py", "upsert-task", *self.case_args, "--id", f"finance-close-{name}", "--title", title, *flags)
        return {"status": "error", "reason": data.get("error", "Could not save close task.")} if code else {}

    def build_brief(self) -> dict[str, Any]:
        brief_inputs, pending = self.brief_files()
        flags: list[str] = []
        for name, paths in brief_inputs.items():
            self._require_rows(paths[0])
            flags.extend(("--" + name.replace("_", "-"), str(paths[0])))
        if self.checked_cash() is not None:
            flags.extend(("--bank-register", str(self.completed["cash"])))
        if "forecast" in self.completed:
            flags.extend(("--cashflow-json", str(self.completed["forecast"])))
        output = self.directory / "cfo.json"
        if not flags:
            if pending:
                return {"status": "waiting_for_evidence", "reason": pending[0]}
            return {"status": "waiting_for_evidence", "missing": ["mapped P&L, working capital, or checked cash"]}
        self._track_inputs(brief_inputs)
        result, code = _run("cfo_brief.py", *self.case_args, *flags, "--company-id", self.company,
                            "--entity", self.scope["entity_id"], "--period", self.scope["period"],
                            "--currency", self.scope["currency"], "--period-days", str(self.ending.day), "--out", output)
        if code:
            return {"status": "error", "reason": result.get("error", "The CFO brief could not be built.")}
        if (not isinstance(result.get("markdown"), str) or not isinstance(result.get("actions"), list)
                or "snapshot_version" not in result or "limitations" not in result or "next_smallest_input" not in result
                or any(not isinstance(row, dict) or not {"title", "impact", "confidence", "action"} <= row.keys()
                       for row in result["actions"])):
            return {"status": "error", "reason": "Repair the incomplete CFO briefing output."}
        brief = self.directory / "cfo-brief.md"
        atomic_write_text(brief, result["markdown"])
        append_journal_entry(self.case, {"action": "analysis", "tool": "cfo_brief.py",
                                        "status": "needs_review" if result["limitations"] else "checked",
                                        "summary": "Prepared the monthly CFO briefing and its financial snapshot.",
                                        "markdown": str(brief),
                                        "inputs": [str(path) for paths in brief_inputs.values() for path in paths],
                                        "outputs": {"out_file": str(output), "snapshot_version": result["snapshot_version"]}})
        return {"status": "needs_review" if pending or result["limitations"] or result["actions"] else "checked",
                "file": str(output), "markdown": str(brief), "actions": result["actions"][:3],
                "snapshot_version": result["snapshot_version"], "next_input": pending[0] if pending else result["next_smallest_input"]}

    def run(self, selected: list[str], *, include_brief: bool = True) -> dict[str, Any]:
        check_safe_private_dir(self.directory, allow_non_private=self.allow_non_private)
        output = self.directory / "close.json"
        requested = self.workstreams(selected)
        pack: dict[str, Any] = {"status": "running", "scope": self.scope, "company_id": self.company,
                               "file": str(output), "modules": {}, "task_errors": {}, "pending_workstreams": requested.copy()}

        if any(name in TAX_COUNTRIES for name in requested):
            pack["tax_review"] = tax_review_scope()

        def checkpoint() -> None:
            atomic_write_text(output, json.dumps(pack, ensure_ascii=False, indent=2) + "\n")

        checkpoint()
        for name in requested:
            module = self.assess_workstream(name)
            pack["modules"][name] = module
            if (selected and name == "forecast" and "cash" not in requested
                    and module.get("any_of") == ["cash", "input", "open_invoices"]):
                # Missing access in this view says nothing about the prior Treasury result.
                module["dependency"] = "cash"
                module["next_check"] = "Review the Treasury cash check or supply a scoped forecast input."
            elif task_error := self.record_module_task(name, module):
                pack["task_errors"][name] = task_error
            pack["pending_workstreams"].remove(name)
            checkpoint()

        @contextlib.contextmanager
        def propose(name: str) -> Iterator[None]:
            try:
                yield
            except _TOOL_FAILURES as exc:
                pack["task_errors"][f"decision_{name}"] = {
                    "status": "error", "reason": f"Repair the {name} decision step ({type(exc).__name__})."}

        try:
            followthrough = FinanceDecisions(self.case)
            business_lines = pack["modules"].get("profitability", {})
            with propose("profitability"):
                if business_lines.get("status") == "checked":
                    followthrough.propose_profitability_reviews(business_lines["profitability"], business_lines["receipt"])
            dashboard = pack["modules"].get("dashboard_review", {})
            with propose("dashboard_review"):
                if (dashboard.get("status") == "needs_review" and dashboard.get("dashboard_metrics")
                        and not any(gap["kind"] == "check_input_scope_unverified" for gap in dashboard["coverage"])):
                    followthrough.propose_dashboard_reviews(dashboard["dashboard_metrics"], dashboard["receipt"])
            budget = pack["modules"].get("budget", {})
            with propose("budget"):
                for variance in budget.get("material_variances", []):
                    variance["decision_id"] = followthrough.propose_budget_review(variance, budget["budget_series"], budget["receipt"])
            capital = pack["modules"].get("working_capital", {})
            with propose("working_capital"):
                if (capital.get("working_capital") and capital["working_capital"]["rank_collections_review"]
                        and not any(gap["kind"] == "check_input_scope_unverified" for gap in capital["coverage"])):
                    capital["collections_decision_id"] = followthrough.propose_collections_review(capital["working_capital"], capital["receipt"])
            forecast = pack["modules"].get("forecast", {})
            liquidity = forecast.get("liquidity")
            with propose("forecast"):
                if liquidity and (parse_decimal(liquidity["current_gap"], "current gap") > 0
                                  or (liquidity["first_below_start"] and forecast["status"] == "checked")):
                    forecast["decision_id"] = followthrough.propose_cash_review(
                        liquidity, pack["modules"]["cash"]["receipt"], forecast["receipt"])
            decisions = followthrough.snapshot()
            if liquidity and not forecast.get("decision_id"):
                continuing = next((item for item in decisions if item["key"] == liquidity["key"]
                                   and item["status"] in {"proposed", "accepted"}), None)
                if continuing:
                    forecast["decision_id"] = continuing["decision_id"]
            if capital.get("working_capital", {}).get("status") == "reviewed" and not capital.get("collections_decision_id"):
                key = "working-capital/receivables/" + capital["working_capital"]["basis"]
                continuing = next((item for item in decisions if item["key"] == key and item["status"] in {"proposed", "accepted"}), None)
                if continuing:
                    capital["collections_decision_id"] = continuing["decision_id"]
            pack["decision_followthrough"] = {"status": "checked", "items": decisions}
            impact = followthrough.store.value_ledger_summary(self.company, scope=self.scope)
            if impact["entry_count"]:
                pack["impact"] = impact
        except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
            decisions = []
            pack["task_errors"]["decision_followthrough"] = {"status": "error", "reason": str(exc)}
            pack["decision_followthrough"] = {"status": "error", "items": decisions}

        triage_failure: dict[str, Any] | None = None
        if self.receipts:
            triage_flags = [arg for path in self.receipts.values() for arg in ("--input", str(path))]
            result, code = _run("triage.py", *self.case_args, *triage_flags, "--playbook", "monthly-founder-review")
            if code or not isinstance(result.get("findings"), list):
                triage_failure = result if code else {"error": "Repair the incomplete triage output."}
        resume, code = _run("case_manager.py", "resume", *self.case_args, "--json")
        if code:
            pack["task_errors"]["resume"] = resume.get("error", "Could not synchronize the close with company memory.")
        try:
            pack["cfo_brief"] = self.build_brief() if include_brief else {"status": "not_requested"}
        except CaseInputMissing as exc:
            pack["cfo_brief"] = {"status": "waiting_for_evidence", "reason": str(exc)}
        except (CaseError, FinDataError, OSError, ValueError) as exc:
            pack["cfo_brief"] = {"status": "error", "reason": str(exc)}
        except _TOOL_FAILURES as exc:
            pack["cfo_brief"] = {"status": "error", "reason": f"Repair the CFO briefing tool ({type(exc).__name__})."}
        if "draft_outlook" in self.plan and (not selected or "budget" in requested):
            try:
                pack["draft_outlook"] = self.draft_outlook(pack["cfo_brief"].get("snapshot_version"))
            except (CaseError, FinDataError, TypeError, OSError, ValueError) as exc:
                pack["draft_outlook"] = {"status": "error", "reason": str(exc)}
            if pack["draft_outlook"]["status"] == "error":
                pack["task_errors"]["draft_outlook"] = pack["draft_outlook"]
        if triage_failure is not None:
            pack["report"] = {"status": "failed", "review": triage_failure}
        elif self.receipts:
            report = self.directory / "case-report.md"
            result, code = _run("case_manager.py", "report", *self.case_args, *self.write_args, "--out", report)
            if not code:
                result, code = _run("review_report.py", *self.case_args, "--report", report, "--markdown-only", "--allow-open-tasks")
            if result.get("passed") is not True or not isinstance(result.get("warnings", []), list):
                code = 2
            withheld = None
            if code and report.is_file():
                withheld = self.isolate_failed_findings(result, read_json(self.case / "findings.json").get("findings", []), pack["modules"])
            pack["report"] = {"status": "reviewed_in_part" if withheld else "failed" if code else "reviewed",
                              "file": str(report) if report.is_file() else None, "review": result,
                              **({"withheld": withheld} if withheld else {})}
            if any("cash" in item["receipts"] or "forecast" in item["receipts"] for item in withheld or []):
                pack["cfo_brief"] = {"status": "needs_review", "actions": [],
                                     "reason": "The owner's brief uses a figure that is withheld. Repair its source reference and run it again."}
        report_result = pack.get("report", {})
        report_review = report_result.get("review")
        report_passed = (report_result.get("status") == "reviewed" and isinstance(report_review, dict)
                         and report_review.get("passed") is True)
        all_modules_checked = not selected and all(m["status"] in {"checked", "not_applicable"} for m in pack["modules"].values())
        findings = read_json(self.case / "findings.json").get("findings", [])
        pack["open_findings"] = sum(1 for finding in findings if active_finding(finding))
        pack["status"] = "ready_for_finance_review" if (
            report_passed and not report_review.get("warnings") and not pack["task_errors"]
            and pack.get("draft_outlook", {"status": "draft"})["status"] == "draft"
            and not any(item.get("compare_with") for item in decisions)
            and all_modules_checked and not pack["open_findings"] and pack["cfo_brief"]["status"] == "checked"
        ) else "open"
        management = self.directory / "management-pack.md"
        pack["management_pack"] = str(management)
        overview = render_founder_overview(findings, {}, limit=3) if report_passed and pack["open_findings"] else ""
        if withheld := report_result.get("withheld"):
            ids = {item["finding_id"] for item in withheld}
            overview = render_founder_overview([finding for finding in findings if finding["id"] not in ids], {}, limit=3)
        try:
            rendered = render_management_pack(pack, overview)
        except (AttributeError, KeyError, TypeError, ValueError, IndexError, ArithmeticError) as exc:
            pack["status"] = "open"
            pack["task_errors"]["management_pack"] = {"status": "error", "reason": f"Check report inputs ({type(exc).__name__})."}
            rendered = "# Review incomplete\n\nRepair report inputs before using figures. See [individual checks](close.json).\n"
        atomic_write_text(management, rendered)
        checkpoint()
        append_journal_entry(self.case, {
            "action": "analysis", "tool": "finance_close.py", "status": pack["status"],
            "summary": f"Prepared the monthly close across {len(requested)} workstreams. "
                       f"{pack['open_findings']} findings remain open.",
            "outputs": {"close_receipt": str(output), "management_pack": str(management)},
        })
        return pack


def render_management_pack(pack: dict[str, Any], overview: str = "") -> str:
    def cell(value: str | None) -> str:
        return escape(" ".join(value.split())).replace("|", "&#124;").replace("[", "&#91;").replace("`", "&#96;") if value else "—"

    labels = {"waiting_for_evidence": "Waiting for evidence", "needs_review": "Needs review", "checked": "Checked",
              "not_applicable": "Not applicable", "error": "Could not run"}
    lines = [f"# Monthly finance review for {pack['scope']['period']}", "",
             f"{cell(pack['scope']['entity_id'])} · {cell(pack['scope']['currency'])}", "",
             "Ready for finance review." if pack["status"] == "ready_for_finance_review" else "The close has open work.", ""]
    brief = pack["cfo_brief"]
    if pack.get("tax_review") or any(name in TAX_COUNTRIES for name in pack["modules"]):
        lines.extend([TAX_REVIEW_NOTE, ""])
    if pack["scope"].get("registration_id"):
        lines.extend([f"Filing registration · {cell(pack['scope']['registration_id'])}", ""])
    for name, item in pack["modules"].items():
        if any(c.get("tool_defect") for c in item.get("accounts", [item])):
            lines.extend([f"**Repair {name.replace('_', ' ')} before using its result.**", ""])
    if any(item.get("compare_with") for item in pack["decision_followthrough"]["items"]):
        lines.extend(["**Competing recommendations need a decision.** Compare the options and their deadlines "
                      "in Decision follow-through. Record the owner's choice before acting.", ""])
    if pack.get("report", {}).get("status") == "failed":
        lines.extend(["**Case review failed. Resolve the review errors before relying on this report.**", "",
                      "Figures and recommendations are withheld until review passes.",
                      "[Review errors and open work](close.json)"])
        return "\n".join(lines) + "\n"
    else:
        if withheld := pack.get("report", {}).get("withheld"):
            names = "; ".join(f"{item['finding_id']} ({item['check']})" for item in withheld)
            lines.extend([f"**Left out until its source reference is repaired: {cell(names)}.** The other results do not depend on it.", ""])
            lines.extend(f"- {cell(item['reason'])}" for item in withheld)
            lines.append("")
        for action in brief.get("actions", []):
            lines.append(f"- **{cell(action['title'])}** ({cell(action['impact'])}, {cell(action['confidence'])}). {cell(action['action'])}")
        if overview:
            lines.extend(["", overview, ""])
    if next_input := brief.get("next_input") or _next_check(brief):
        lines.extend(["", f"Next input · {cell(next_input)}", ""])
    lines.extend(["| Check | Status | Findings | Evidence and next step |", "| --- | --- | ---: | --- |"])
    for name, module in pack["modules"].items():
        for index, item in enumerate(module.get("accounts", [module]), 1):
            label = name.replace("_", " ").capitalize()
            if "accounts" in module:
                label += f" ({index})"
            if "receipt" in item:
                label = f"[{label}]({Path(item['receipt']['path']).name})"
            detail = " · ".join(part for part in (item.get("answer"), _next_check(item)) if part)
            lines.append(f"| {label} | {labels[item['status']]} | {item.get('findings', '—')} | {cell(detail)} |")
    profitability = pack["modules"].get("profitability", {}).get("profitability")
    budget = pack["modules"].get("budget", {})
    if variances := budget.get("material_variances"):
        lines.extend(("", f"## Budget differences ({cell(budget['budget_series'])})", "",
                      "| Category | Currency | Budget | Actual | Difference |",
                      "| --- | --- | ---: | ---: | ---: |"))
        ranked = sorted(variances, key=lambda row: abs(parse_decimal(row["variance_amount"], "budget variance")), reverse=True)
        for row in ranked[:5]:
            keys = ("category", "currency", "budget_amount", "actual_amount", "variance_amount")
            lines.append("| " + " | ".join(cell(row[key]) for key in keys) + " |")
        if len(ranked) > 5:
            lines.append(f"See the module evidence for the other {len(ranked) - 5} differences.")
    if outlook := pack.get("draft_outlook"):
        lines.extend(("", "## Next-month outlook", ""))
        if outlook["status"] == "draft":
            link = Path(outlook["markdown"]).relative_to(Path(pack["file"]).parent.parent.parent)
            lines.append(f"Draft for {outlook['scope']['period']} using the latest comparable close. "
                         f"See the [assumptions and scenarios](../../{link.as_posix()}). The approved budget remains the comparison baseline.")
        else:
            lines.append(cell(outlook.get("next_evidence") or outlook.get("reason")))
    if profitability:
        lines.extend(("", f"## Business-line profit ({profitability['currency']})", ""))
        if profitability["status"] == "reconciled":
            lines.extend(("| Business line | Revenue | Direct contribution | Allocated costs | Operating profit | Margin (%) |",
                          "| --- | ---: | ---: | ---: | ---: | ---: |"))
            for line in profitability["lines"]:
                values = [line["business_line"], line["observed_entries"]["revenue"], line["direct_contribution"],
                          line["allocated_shared_cost"], line["operating_profit"], line["operating_margin_pct"]]
                lines.append("| " + " | ".join(cell(value) for value in values) + " |")
        elif profitability.get("company_operating_profit") is not None:
            lines.extend(("These figures show contribution before shared costs. Line profit and margins need an approved split.", "",
                          "| Business line | Revenue | Gross profit | Direct contribution |",
                          "| --- | ---: | ---: | ---: |"))
            for line in profitability["lines"]:
                values = [line["business_line"], line["observed_entries"]["revenue"], line["gross_profit"], line["direct_contribution"]]
                lines.append("| " + " | ".join(cell(value) for value in values) + " |")
            for pool, amount in profitability["unallocated_pools"].items():
                lines.append(f"\nAwaiting an approved split for {cell(pool)} · {cell(profitability['currency'])} {cell(amount)}.")
        else:
            lines.append("Confirm the company totals, line assignments and approved shared expenses before using line margins.")
    capital = pack["modules"].get("working_capital", {}).get("working_capital", {})
    if capital.get("status") == "reviewed":
        lines.extend(("", "## Working capital", "",
                      "| Balance | Current | Earlier | Change |", "| --- | ---: | ---: | ---: |"))
        for key, amount in capital["balances"].items():
            values = [key.replace("_", " ").capitalize(), amount["current"], amount["prior"], amount["change"]]
            lines.append("| " + " | ".join(cell(value) for value in values) + " |")
        older = capital["ageing"].get("aged_12_months_or_more")
        if older is not None:
            lines.extend(("", f"Reported receivables aged 12 months or more total {capital['currency']} {older}."))
        for key, label in (("dso", "Receivables days"), ("dio", "Inventory days"), ("dpo", "Payables days"),
                           ("cash_conversion_cycle", "Cash conversion cycle")):
            metric = capital[key]
            lines.append(f"- {label} {metric['days']} days ({metric['status']})" if "days" in metric else f"- {label} unknown")
        if capital["receivables_cashflow_bridge"]["status"] in {"exact", "within_display_rounding"}:
            lines.extend(("", "The receivables movement agrees with the reported cash-flow adjustment at the source precision. Invoice collection still requires allocations and posted bank credits."))
        trade_cashflow = capital["reported_trade_cashflow_adjustments"]
        if trade_cashflow is not None:
            lines.extend(("", f"Reported receivables, inventory and payables cash-flow adjustments total {capital['currency']} {trade_cashflow}."))
    report_usable = pack.get("report", {}).get("status") in {"reviewed", "reviewed_in_part"}
    if pack.get("impact") and report_usable:
        lines.extend(("", "## Owner-confirmed outcomes for this month", ""))
        for currency, values in pack["impact"]["totals_by_currency"].items():
            for key, title in (("actual_realized", "Realized benefit"), ("verified_prevented", "Prevented exposure")):
                if key in values:
                    lines.append(f"- {title} · {cell(currency)} {cell(values[key])}")
        if pack["impact"]["excluded_from_totals"]:
            lines.append("- Reversed benefits and outcomes needing fresh evidence are excluded. Check the value ledger.")
        lines.append("A credit may reduce a bill without bringing cash into the bank.")
    followthrough = pack["decision_followthrough"]
    lines.extend(("", "## Decision follow-through", ""))
    if followthrough["status"] == "error":
        lines.append("The decision register could not be read. See the open work for details.")
    elif followthrough["items"]:
        lines.extend(("| Decision | Owner role | Due | Status | Next step or outcome |", "| --- | --- | --- | --- | --- |"))
        for item in followthrough["items"]:
            status = item["status"].capitalize() + (" (overdue)" if item["overdue"] else "")
            detail = item["action"] if item["status"] == "proposed" else item["outcome"]
            if item.get("compare_with"):
                status += " (compare alternatives)"
            elif item["status"] == "accepted":
                detail += " · Verify the outcome before closing."
            values = [item["title"], item["owner_role"], item["due_date"], status, detail]
            lines.append("| " + " | ".join(cell(value) for value in values) + " |")
    else:
        lines.append("There are no open decisions or outcomes recorded for this month.")
    lines.extend(("", "[Module evidence and open work](close.json)"))
    if report_usable:
        lines.append("[Reviewed case findings and tasks](case-report.md)" + (
            ". Do not use the items left out above." if pack["report"].get("withheld") else ""))
    if pack["cfo_brief"].get("file"):
        lines.append("[CFO brief, scoped figures and next action](cfo-brief.md)")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path, help="Confirmed close evidence plan, relative to the case or absolute.")
    parser.add_argument("--module", action="append", choices=tuple(WORKSTREAMS), default=[], help="Run selected modules for an interim close.")
    args = parser.parse_args(argv)
    try:
        result = FinanceClose(args.case_dir, args.plan).run(args.module)
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
