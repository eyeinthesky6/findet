#!/usr/bin/env python3
"""Deterministic CLI entrypoint for FinDet verification checks.

Subcommands:
  duplicates     - exact and near-duplicate invoices/payments (lookalike-aware)
  match          - invoice-to-payment matching (credit/TDS/PG netted & subset-sum)
  vendors        - beneficiary mismatches, approved changes, shared bank/tax/PAN IDs
  completeness   - sequence gaps, calendar gaps, missing GRNs, split approvals
  discrepancies  - line math, footing, unit-rate and quantity-vs-delivery checks
  procurement    - shared bid submission identities and repeated award rotation
  register       - POS, books, settlement, and refund evidence checks
  gst-itc        - GSTR-2B (JSON/XLSX/CSV) vs purchase register ITC reconciliation (+ Sec 17(5) & Rule 37)
  spend-summary  - monthly burn/spend spikes, AR/AP ageing (43B(h)), cash limits
  cfo-cashflow   - historical burn/runway metrics and 13-week rolling CFO cash forecast
  custom-rules   - deterministic execution of saved declarative JSON recipes
  forensics      - 2024-2026 forensic fraud patterns, SoD/GL journal & 2-digit Benford checks
  controller     - Trial Balance, P&L & Balance Sheet audit, contra-natural & flux checks
  invoice-forensics - AI/PDF/image document metadata tampering & tabular invoice forensics
  payroll        - HR payroll vs bank, MoM variance, EPF/ESIC/PT/TDS challans & F&F recovery
  tax-crossfile  - GSTR-1/3B vs Sales, e-invoice IRN, 26AS/AIS vs Books TDS & Sec 201(1A)
  ar-close       - AR receipt lapping, credit-memo SoD, depreciation & accrual cutoffs
  fpa-audit      - budget price/volume bridge, SaaS deferred revenue cutoff & marketplace tie-out
  statutory-audit - RPT arm's-length, Sec 269SS/269T, MSMED Sec 16 interest & Drawing Power
  treasury-audit - BRS stale items, FX revaluation, slow/NRV inventory & T&E double-dip
  check-delta    - month-over-month master & sensitive field change watchlist

All outputs are deterministic JSON (sort_keys=True) and can optionally append a
structured run entry to <case-dir>/investigation-log.jsonl.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

# Ensure scripts/ is on sys.path whether invoked as `python scripts/verify_checks.py` or imported
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, require_case_task
from checks.ar_close import check_ar_close_controls
from checks.completeness import check_completeness_and_controls
from checks.controller import check_controller_audit
from checks.delta_watch import check_delta_watchlist
from checks.discrepancies import check_amount_qty_rate
from checks.duplicates import check_duplicates
from checks.asset_continuity import CONTINUITY_WINDOWS, check_asset_continuity, parse_continuity_window
from checks.finance_ops import check_cfo_cashflow_forecast, check_declarative_rules, check_finance_ops_summary
from checks.forensics import check_forensic_red_flags
from checks.fpa_marketplace import check_fpa_and_marketplace
from checks.gst_reconcile import check_gst_itc_reconciliation, load_gstr2b_records
from checks.invoice_forensics import check_invoice_forensics
from checks.matching import check_invoice_payment_matching
from checks.payroll import check_payroll_reconciliation
from checks.operational_review import check_operational_review
from checks.procurement import check_procurement_bids
from checks.register import check_register_reconciliation
from checks.statutory_caro import check_statutory_caro_audit
from checks.tax_crossfile import check_tax_crossfile_reconciliation
from checks.treasury_inventory import check_treasury_and_inventory
from checks.vendors import check_vendor_beneficiaries
from finmath import FinDataError, atomic_write_text, load_json_object, load_records, parse_date, parse_decimal, protect_inputs, workspace_output_path
from profile_manager import load_profile


def _add_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--out", default="", help="Optional path to write deterministic JSON output.")
    p.add_argument("--case-dir", default="", help="Optional FinDet case dir to log tool run.")
    p.add_argument("--task-id", default="", help="Associate the run with an existing task in --case-dir.")
    p.add_argument("--profile-dir", default="", help="Optional company profile dir to inherit currency/limits/recipes.")
    p.add_argument("--default-currency", default="", help="Fallback ISO currency when rows omit currency.")
    p.add_argument("--date-format", default="%Y-%m-%d", help="Expected strptime date format (default: %%Y-%%m-%%d).")
    p.add_argument(
        "--allow-non-private-dir",
        action="store_true",
        help="Allow --out paths inside git/cloud-synced folders after explicit user acknowledgement.",
    )
    p.add_argument(
        "--max-stdout-findings",
        type=int,
        default=0,
        help="Optional cap on findings printed to stdout while full JSON is still written to --out (0 = unlimited).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet deterministic financial verification checks.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_dup = sub.add_parser("duplicates", help="Check duplicate and near-duplicate records.")
    p_dup.add_argument("--input", required=True)
    p_dup.add_argument("--date-window", type=int, default=14)
    p_dup.add_argument("--tolerance", default="0.00")
    p_dup.add_argument("--id-similarity", type=float, default=0.80)
    p_dup.add_argument("--include-cash", action="store_true")
    _add_common_flags(p_dup)

    p_match = sub.add_parser("match", help="Reconcile invoices against payments.")
    p_match.add_argument("--invoices", required=True)
    p_match.add_argument("--payments", required=True)
    p_match.add_argument("--tolerance", default="0.00")
    p_match.add_argument("--min-days-before", type=int, default=5)
    p_match.add_argument("--max-days-after", type=int, default=120)
    p_match.add_argument("--max-subset-candidates", type=int, default=20)
    p_match.add_argument("--max-subset-size", type=int, default=4)
    p_match.add_argument("--deduction-rates", default="", help="Comma-separated deduction rates (e.g. 0.01,0.02,0.10,0.0236).")
    p_match.add_argument("--deduction-tolerance", default="1.00")
    p_match.add_argument("--as-of-date", default="", help="Reference date (YYYY-MM-DD) for aging unadjusted vendor advances.")
    _add_common_flags(p_match)

    p_vnd = sub.add_parser("vendors", help="Check vendor master, beneficiary accounts, and shared IDs.")
    p_vnd.add_argument("--vendors", required=True)
    p_vnd.add_argument("--payments", required=True)
    p_vnd.add_argument("--vendor-changes", default="")
    p_vnd.add_argument("--employees", default="")
    _add_common_flags(p_vnd)

    p_cmp = sub.add_parser("completeness", help="Check sequence gaps, missing periods, GRNs, and split approvals.")
    p_cmp.add_argument("--invoices", default="")
    p_cmp.add_argument("--payments", default="")
    p_cmp.add_argument("--purchase-orders", default="")
    p_cmp.add_argument("--goods-receipts", default="")
    p_cmp.add_argument("--approval-threshold", default="")
    p_cmp.add_argument("--split-window-days", type=int, default=7)
    p_cmp.add_argument("--split-lower-ratio", default="0.45")
    p_cmp.add_argument("--expected-start", default="")
    p_cmp.add_argument("--expected-end", default="")
    _add_common_flags(p_cmp)

    p_dsc = sub.add_parser("discrepancies", help="Check line math, footing, rates, and delivered quantities.")
    p_dsc.add_argument("--invoice-lines", required=True)
    p_dsc.add_argument("--invoices", default="")
    p_dsc.add_argument("--po-lines", default="")
    p_dsc.add_argument("--goods-receipts", default="")
    p_dsc.add_argument("--rate-cards", default="")
    p_dsc.add_argument("--tolerance", default="0.01")
    p_dsc.add_argument("--flag-underpricing", action="store_true")
    p_dsc.add_argument("--flag-underbilled-delivery", action="store_true")
    _add_common_flags(p_dsc)

    p_proc = sub.add_parser("procurement", help="Check bid submission overlap and competitive award rotation.")
    p_proc.add_argument("--bids", required=True)
    p_proc.add_argument("--awards", default="")
    _add_common_flags(p_proc)

    p_oper = sub.add_parser("operational-review", help="Verify commitments, operational use and payout eligibility.")
    p_oper.add_argument("--reviews", required=True)
    p_oper.add_argument("--operational-proof", default="")
    p_oper.add_argument("--as-of-date", required=True)
    _add_common_flags(p_oper)

    p_cont = sub.add_parser("asset-continuity", help="Check paid asset registration, asset usage and critical payables.")
    p_cont.add_argument("--asset-purchases", default="")
    p_cont.add_argument("--asset-register", default="")
    p_cont.add_argument("--asset-usage", default="")
    p_cont.add_argument("--open-payables", default="")
    p_cont.add_argument("--operating-dependencies", default="")
    p_cont.add_argument("--as-of-date", required=True)
    p_cont.add_argument("--idle-days", type=int, help="Override the profile's asset idle window (default 90).")
    p_cont.add_argument("--horizon-days", type=int, help="Override the profile's critical payable lookahead (default 14).")
    _add_common_flags(p_cont)

    p_reg = sub.add_parser("register", help="Compare POS events to books, settlements, and return evidence.")
    p_reg.add_argument("--pos-events", required=True)
    p_reg.add_argument("--bookings", default="")
    p_reg.add_argument("--settlements", default="")
    p_reg.add_argument("--return-evidence", default="")
    p_reg.add_argument("--scope-start", required=True)
    p_reg.add_argument("--as-of-date", required=True)
    p_reg.add_argument("--lag-days", type=int, default=3)
    p_reg.add_argument("--tolerance", default="0.01")
    _add_common_flags(p_reg)

    p_gst = sub.add_parser("gst-itc", help="Reconcile purchase register against GSTR-2B (CSV/JSON).")
    p_gst.add_argument("--books", required=True)
    p_gst.add_argument("--gstr2b", required=True)
    p_gst.add_argument("--tolerance", default="1.00")
    p_gst.add_argument("--payments", default="", help="Optional vendor payments CSV/JSON for CGST Rule 37 180-day unpaid ITC check.")
    p_gst.add_argument("--receipt-evidence", default="", help="Independent invoice receipt status for documented ITC claims.")
    p_gst.add_argument("--as-of-date", default="", help="Reference date (YYYY-MM-DD) for CGST Rule 37 180-day ITC checks.")
    p_gst.add_argument("--skip-gstin-checksum", action="store_true", help="Disable GSTN Mod-36 check-digit verification (regex syntax only).")
    p_gst.add_argument("--no-blocked-credit-screen", action="store_true", help="Disable CGST Sec 17(5) blocked-credit keyword screening.")
    _add_common_flags(p_gst)

    p_ops = sub.add_parser("spend-summary", help="Monthly spend/burn spikes, AR/AP ageing, and daily cash limits.")
    p_ops.add_argument("--input", required=True)
    p_ops.add_argument("--open-invoices", default="")
    p_ops.add_argument("--as-of-date", default="")
    p_ops.add_argument("--spike-pct", default=None)
    p_ops.add_argument("--min-spike-amount", default=None)
    p_ops.add_argument("--cash-daily-limit", default="")
    p_ops.add_argument(
        "--cash-receipt-daily-limit",
        default="",
        help="Optional daily cash receipt threshold for Income Tax Sec 269ST check (defaults to 200000 for INR).",
    )
    p_ops.add_argument("--overdue-alert-days", type=int, default=None)
    p_ops.add_argument(
        "--ageing-basis",
        choices=("due_date", "invoice_date"),
        default="due_date",
        help="Date basis for overdue AR/AP ageing checks (use invoice_date for MSME Sec 43B(h)).",
    )
    p_ops.add_argument(
        "--concentration-alert-pct",
        default="",
        help="Optional top vendor/AR customer share threshold pct (e.g. 40) to flag concentration risk when >=4 counterparties exist.",
    )
    _add_common_flags(p_ops)

    p_cfo = sub.add_parser("cfo-cashflow", help="Build historical burn/runway metrics and a 13-week rolling cash flow forecast.")
    p_cfo.add_argument("--input", default="", help="Historical cash/bank transactions CSV/JSON.")
    p_cfo.add_argument("--open-invoices", default="", help="Open AR/AP items CSV/JSON for 13-week cash timing.")
    p_cfo.add_argument("--cash-balance", default="", help="Opening cash balance in primary currency.")
    p_cfo.add_argument("--cash-balance-date", default="")
    p_cfo.add_argument("--as-of-date", default="")
    p_cfo.add_argument("--horizon-weeks", type=int, default=13)
    p_cfo.add_argument("--min-runway-weeks", default="12")
    p_cfo.add_argument("--min-cash-buffer", default="", help="Minimum operating safety cash buffer in primary currency.")
    _add_common_flags(p_cfo)

    p_rul = sub.add_parser("custom-rules", help="Run a saved declarative JSON rule recipe.")
    p_rul.add_argument("--input", required=True)
    p_rul.add_argument("--recipe", required=True)
    _add_common_flags(p_rul)

    p_frd = sub.add_parser(
        "forensics",
        help="Run 2024-2026 forensic fraud pattern checks with false-positive guardrails.",
    )
    p_frd.add_argument("--payments", default="")
    p_frd.add_argument("--vendors", default="")
    p_frd.add_argument("--employees", default="")
    p_frd.add_argument("--inflows", default="")
    p_frd.add_argument("--journals", default="", help="Optional GL/manual journal entries CSV/JSON for imbalance and period-end checks.")
    p_frd.add_argument("--min-round-amount", default="50000")
    p_frd.add_argument("--large-amount", default="100000")
    p_frd.add_argument("--weekend-min-total", default="25000")
    p_frd.add_argument("--round-trip-window-days", type=int, default=None, help="Window in days to match outbound and inbound round-trip flows (default 14).")
    p_frd.add_argument("--benford-min-sample-size", type=int, default=None, help="Minimum eligible payment count required to run Benford tests (default 50).")
    p_frd.add_argument("--rsf-threshold", default=None, help="Nigrini Relative Size Factor (RSF) threshold (default 10.0).")
    _add_common_flags(p_frd)

    p_ctl = sub.add_parser(
        "controller",
        help="Run V1.6-A Financial Controller audit on Trial Balance, P&L, and Balance Sheet.",
    )
    p_ctl.add_argument("--trial-balance", default="", help="Current-period Trial Balance CSV/XLSX/JSON.")
    p_ctl.add_argument("--prior-trial-balance", default="", help="Optional prior-period Trial Balance for flux & equity roll-forward.")
    p_ctl.add_argument("--pnl", default="", help="Optional separate P&L statement CSV/XLSX/JSON.")
    p_ctl.add_argument("--balance-sheet", default="", help="Optional separate Balance Sheet CSV/XLSX/JSON.")
    p_ctl.add_argument("--bank-closing-cash", default="", help="Optional bank statement closing cash balance for tie-out.")
    p_ctl.add_argument("--tolerance", default="1.00", help="Rounding tolerance for TB/BS/cash tie-outs (default 1.00).")
    p_ctl.add_argument("--flux-pct", default="25", help="MoM/YoY account flux variance threshold %% (default 25).")
    p_ctl.add_argument("--flux-min-amount", default="50000", help="Minimum monetary delta for flux & CapEx jump alerts (default 50000).")
    p_ctl.add_argument("--capex-jump-pct", default="30", help="CapEx-vs-OpEx share jump threshold in percentage points (default 30).")
    p_ctl.add_argument("--suspense-min-amount", default="1.00", help="Minimum balance to flag suspense/clearing accounts (default 1.00).")
    _add_common_flags(p_ctl)

    p_invf = sub.add_parser(
        "invoice-forensics",
        help="Inspect PDF/image invoice metadata for AI/editor tampering and tabular invoice fraud.",
    )
    p_invf.add_argument("--invoices", default="", help="Optional tabular invoices CSV/XLSX/JSON.")
    p_invf.add_argument("--doc-files", nargs="*", default=[], help="Optional PDF/PNG/JPG invoice files to fingerprint.")
    p_invf.add_argument("--doc-dir", default="", help="Optional directory of PDF/PNG/JPG invoice files to scan.")
    p_invf.add_argument("--tolerance", default="1.00")
    p_invf.add_argument("--mod-delay-days", type=int, default=7)
    _add_common_flags(p_invf)

    p_pay = sub.add_parser("payroll", help="Reconcile HR payroll register vs bank, MoM variance, statutory challans, and F&F.")
    p_pay.add_argument("--payroll-register", default="")
    p_pay.add_argument("--bank-payments", default="")
    p_pay.add_argument("--prior-payroll", default="")
    p_pay.add_argument("--challans", default="")
    p_pay.add_argument("--fnf", default="")
    p_pay.add_argument("--tolerance", default="1.00")
    p_pay.add_argument("--mom-spike-pct", default="25")
    p_pay.add_argument("--mom-min-amount", default="5000")
    _add_common_flags(p_pay)

    p_tax = sub.add_parser("tax-crossfile", help="Cross-reconcile GSTR-1/3B vs Sales, IRN gaps, 26AS vs Books TDS, and 201(1A).")
    p_tax.add_argument("--sales-register", default="")
    p_tax.add_argument("--gstr1", default="")
    p_tax.add_argument("--gstr3b", default="")
    p_tax.add_argument("--books-tds", default="")
    p_tax.add_argument("--portal-26as", default="")
    p_tax.add_argument("--tds-challans", default="")
    p_tax.add_argument("--no-einvoice", action="store_true")
    p_tax.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_tax)

    p_arc = sub.add_parser("ar-close", help="Check AR receipt lapping, credit-memo SoD, depreciation, and accrual cutoffs.")
    p_arc.add_argument("--ar-receipts", default="")
    p_arc.add_argument("--ar-credit-notes", default="")
    p_arc.add_argument("--ar-invoices", default="")
    p_arc.add_argument("--journals", default="")
    p_arc.add_argument("--fixed-assets", default="")
    p_arc.add_argument("--approval-threshold", default="")
    p_arc.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_arc)

    p_fpa = sub.add_parser("fpa-audit", help="Run a budget price/volume bridge, deferred revenue cutoff, and marketplace tie-out.")
    p_fpa.add_argument("--budget", default="")
    p_fpa.add_argument("--actual", default="")
    p_fpa.add_argument("--contracts", default="")
    p_fpa.add_argument("--orders", default="")
    p_fpa.add_argument("--settlements", default="")
    p_fpa.add_argument("--as-of-date", default="")
    p_fpa.add_argument("--variance-pct", default="15")
    p_fpa.add_argument("--min-variance-amount", default="25000")
    p_fpa.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_fpa)

    p_stat = sub.add_parser("statutory-audit", help="Run RPT arm's-length, Sec 269SS/269T, MSMED Sec 16, and DP checks.")
    p_stat.add_argument("--transactions", default="")
    p_stat.add_argument("--relationship-register", default="")
    p_stat.add_argument("--rpt-approvals", default="")
    p_stat.add_argument("--msme-payables", default="")
    p_stat.add_argument("--dp-inputs", default="")
    p_stat.add_argument("--as-of-date", default="")
    p_stat.add_argument("--rpt-rate-dev-pct", default="15")
    p_stat.add_argument("--rbi-bank-rate-pct", default="6.5")
    p_stat.add_argument("--dp-margin-pct", default="25")
    p_stat.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_stat)

    p_trs = sub.add_parser("treasury-audit", help="Run BRS stale items, FX revaluation, slow/NRV inventory, and T&E double-dip.")
    p_trs.add_argument("--brs-items", default="")
    p_trs.add_argument("--fx-open-items", default="")
    p_trs.add_argument("--inventory", default="")
    p_trs.add_argument("--card-txns", default="")
    p_trs.add_argument("--reimbursements", default="")
    p_trs.add_argument("--as-of-date", default="")
    p_trs.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_trs)

    p_dlt = sub.add_parser("check-delta", help="Diff current vs prior month master exports for new/changed risk fields.")
    p_dlt.add_argument("--current", required=True)
    p_dlt.add_argument("--prior", required=True)
    p_dlt.add_argument("--key-col", default="")
    p_dlt.add_argument("--watch-cols", default="")
    _add_common_flags(p_dlt)

    return parser


def _resolve_recipe_path(raw_recipe: str, profile_dir: str) -> str:
    recipe_arg = Path(raw_recipe).expanduser()
    if (not recipe_arg.exists()) and profile_dir:
        slug_name = raw_recipe.strip()
        if not slug_name.endswith(".json"):
            slug_name = f"{slug_name}.json"
        candidate = Path(profile_dir).expanduser() / "recipes" / slug_name
        if candidate.exists():
            return str(candidate)
    return raw_recipe


def _run_command(args: argparse.Namespace) -> dict[str, Any]:
    profile: dict[str, Any] | None = load_profile(Path(args.profile_dir)) if getattr(args, "profile_dir", "") else None
    default_cur = (
        (args.default_currency or "").strip()
        or (str(profile.get("currency") or "").strip() if profile else "")
        or None
    )
    date_fmt = args.date_format
    if args.command == "procurement":
        _require_distinct_inputs(args.bids, args.awards)
        return check_procurement_bids(
            load_records(args.bids), awards=load_records(args.awards) if args.awards else None, date_format=date_fmt,
        )
    if args.command == "operational-review":
        _require_distinct_inputs(args.reviews, args.operational_proof)
        return check_operational_review(
            load_records(args.reviews),
            load_records(args.operational_proof) if args.operational_proof else [],
            as_of=parse_date(args.as_of_date, fmt=date_fmt), date_format=date_fmt,
        )
    if args.command == "asset-continuity":
        paths = (args.asset_purchases, args.asset_register, args.asset_usage, args.open_payables, args.operating_dependencies)
        _require_distinct_inputs(*paths)
        purchases, assets, usage, payables, dependencies = [load_records(p) if p else [] for p in paths]
        thresholds = (profile or {}).get("investigation_thresholds") or {}
        idle_key, horizon_key = "asset_idle_days", "critical_payable_horizon_days"
        idle = args.idle_days if args.idle_days is not None else thresholds.get(idle_key, CONTINUITY_WINDOWS[idle_key][0])
        horizon = args.horizon_days if args.horizon_days is not None else thresholds.get(horizon_key, CONTINUITY_WINDOWS[horizon_key][0])
        return check_asset_continuity(
            purchases=purchases, assets=assets, usage=usage, payables=payables, dependencies=dependencies,
            as_of=parse_date(args.as_of_date, fmt=date_fmt),
            idle_days=parse_continuity_window(idle, idle_key), horizon_days=parse_continuity_window(horizon, horizon_key),
            date_format=date_fmt,
        )
    if args.command == "register":
        _require_distinct_inputs(args.pos_events, args.bookings, args.settlements, args.return_evidence)
        return check_register_reconciliation(
            load_records(args.pos_events),
            bookings=load_records(args.bookings) if args.bookings else None,
            settlements=load_records(args.settlements) if args.settlements else None,
            return_evidence=load_records(args.return_evidence) if args.return_evidence else None,
            scope_start=parse_date(args.scope_start, "scope_start", fmt=date_fmt),
            as_of=parse_date(args.as_of_date, "as_of_date", fmt=date_fmt),
            lag_days=args.lag_days, tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur, date_format=date_fmt,
        )
    if args.command == "duplicates":
        duplicate_input: dict[str, str] = {}
        records = load_records(args.input, input_snapshot=duplicate_input)
        result = check_duplicates(
            records,
            date_window_days=args.date_window,
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            id_similarity_threshold=args.id_similarity,
            exclude_cash=not args.include_cash,
            default_currency=default_cur,
            date_format=date_fmt,
        )
        result["comparison_source"] = duplicate_input
        return result
    if args.command == "match":
        rates = (
            [parse_decimal(x, "deduction_rate") for x in args.deduction_rates.split(",") if x.strip()]
            if args.deduction_rates.strip()
            else None
        )
        payment_input: dict[str, str] = {}
        result = check_invoice_payment_matching(
            load_records(args.invoices),
            load_records(args.payments, input_snapshot=payment_input),
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            min_days_before_invoice=args.min_days_before,
            max_days_after_invoice=args.max_days_after,
            max_subset_candidates=args.max_subset_candidates,
            max_subset_size=args.max_subset_size,
            default_currency=default_cur,
            date_format=date_fmt,
            deduction_rates=rates,
            deduction_tolerance=parse_decimal(args.deduction_tolerance, "deduction_tolerance"),
            as_of_date=args.as_of_date or None,
        )
        result["comparison_source"] = payment_input
        return result
    if args.command == "vendors":
        return check_vendor_beneficiaries(
            load_records(args.vendors),
            load_records(args.payments),
            vendor_changes=load_records(args.vendor_changes) if args.vendor_changes else None,
            employees=load_records(args.employees) if args.employees else None,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "completeness":
        if not any((args.invoices, args.payments, args.purchase_orders, args.goods_receipts)):
            raise FinDataError(
                "Supply at least one input (--invoices, --payments, --purchase-orders, or --goods-receipts) for completeness check."
            )
        raw_thresh = args.approval_threshold
        if (not raw_thresh) and profile and profile.get("approval_threshold") not in (None, ""):
            raw_thresh = str(profile["approval_threshold"])
        thresh = parse_decimal(raw_thresh, "approval_threshold") if raw_thresh else None
        return check_completeness_and_controls(
            invoices=load_records(args.invoices) if args.invoices else None,
            payments=load_records(args.payments) if args.payments else None,
            purchase_orders=load_records(args.purchase_orders) if args.purchase_orders else None,
            goods_receipts=load_records(args.goods_receipts) if args.goods_receipts else None,
            approval_threshold=thresh,
            split_window_days=args.split_window_days,
            split_lower_ratio=parse_decimal(args.split_lower_ratio, "split_lower_ratio"),
            expected_start=args.expected_start or None,
            expected_end=args.expected_end or None,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "discrepancies":
        return check_amount_qty_rate(
            load_records(args.invoice_lines),
            invoices=load_records(args.invoices) if args.invoices else None,
            po_lines=load_records(args.po_lines) if args.po_lines else None,
            goods_receipts=load_records(args.goods_receipts) if args.goods_receipts else None,
            rate_cards=load_records(args.rate_cards) if args.rate_cards else None,
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            flag_underpricing=args.flag_underpricing,
            flag_underbilled_delivery=args.flag_underbilled_delivery,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "gst-itc":
        if args.receipt_evidence:
            _require_distinct_inputs(args.books, args.gstr2b, args.receipt_evidence)
        return check_gst_itc_reconciliation(
            load_records(args.books),
            load_gstr2b_records(args.gstr2b),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur or "INR",
            payments=load_records(args.payments) if args.payments else None,
            receipt_evidence=load_records(args.receipt_evidence) if args.receipt_evidence else None,
            as_of_date=args.as_of_date or None,
            date_format=date_fmt,
            verify_gstin_checksum=not args.skip_gstin_checksum,
            screen_blocked_credits=not args.no_blocked_credit_screen,
        )
    if args.command == "spend-summary":
        th = (profile.get("investigation_thresholds") or {}) if profile else {}
        raw_cash_lim = args.cash_daily_limit
        if (not raw_cash_lim) and th.get("cash_daily_limit") not in (None, ""):
            raw_cash_lim = str(th["cash_daily_limit"])
        elif (not raw_cash_lim) and profile and profile.get("cash_daily_limit") not in (None, ""):
            raw_cash_lim = str(profile["cash_daily_limit"])
        cash_lim = parse_decimal(raw_cash_lim, "cash_daily_limit") if raw_cash_lim else None

        raw_receipt_lim = getattr(args, "cash_receipt_daily_limit", "")
        if (not raw_receipt_lim) and th.get("cash_receipt_daily_limit") not in (None, ""):
            raw_receipt_lim = str(th["cash_receipt_daily_limit"])
        cash_receipt_lim = parse_decimal(raw_receipt_lim, "cash_receipt_daily_limit") if raw_receipt_lim else None

        raw_spike_pct = args.spike_pct
        if raw_spike_pct is None:
            raw_spike_pct = str(th.get("spend_spike_pct") or "30")

        raw_spike_amt = args.min_spike_amount
        if raw_spike_amt is None:
            raw_spike_amt = str(th.get("min_spike_amount") or "10000")

        raw_conc_pct = args.concentration_alert_pct
        if (not raw_conc_pct) and th.get("concentration_alert_pct") not in (None, ""):
            raw_conc_pct = str(th["concentration_alert_pct"])
        conc_pct = parse_decimal(raw_conc_pct, "concentration_alert_pct") if raw_conc_pct else None

        overdue_days = args.overdue_alert_days
        if overdue_days is None:
            overdue_days = int(th.get("overdue_alert_days") or 60)

        return check_finance_ops_summary(
            load_records(args.input),
            open_invoices=load_records(args.open_invoices) if args.open_invoices else None,
            as_of_date=args.as_of_date or None,
            spike_pct=parse_decimal(raw_spike_pct, "spike_pct"),
            min_spike_amount=parse_decimal(raw_spike_amt, "min_spike_amount"),
            cash_daily_limit=cash_lim,
            cash_receipt_daily_limit=cash_receipt_lim,
            overdue_alert_days=overdue_days,
            ageing_basis=args.ageing_basis,
            concentration_alert_pct=conc_pct,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "cfo-cashflow":
        if not any((args.input, args.open_invoices)):
            raise FinDataError(
                "Supply at least one input (--input or --open-invoices) for cfo-cashflow forecast."
            )
        raw_cash_bal = args.cash_balance
        if (not raw_cash_bal) and profile and profile.get("cash_balance") not in (None, ""):
            raw_cash_bal = str(profile["cash_balance"])
        raw_buf = args.min_cash_buffer
        if raw_buf == "" and profile and profile.get("min_cash_buffer") not in (None, ""):
            raw_buf = str(profile["min_cash_buffer"])
        return check_cfo_cashflow_forecast(
            load_records(args.input) if args.input else [],
            open_invoices=load_records(args.open_invoices) if args.open_invoices else None,
            cash_balance=raw_cash_bal or None,
            cash_balance_date=args.cash_balance_date or None,
            as_of_date=args.as_of_date or None,
            horizon_weeks=args.horizon_weeks,
            min_runway_weeks=parse_decimal(args.min_runway_weeks, "min_runway_weeks"),
            min_cash_buffer=parse_decimal(raw_buf or "0", "min_cash_buffer"),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "custom-rules":
        recipe_path = _resolve_recipe_path(args.recipe, getattr(args, "profile_dir", ""))
        return check_declarative_rules(
            load_records(args.input),
            load_json_object(recipe_path),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "forensics":
        if not any((args.payments, args.vendors, args.employees, args.inflows, args.journals)):
            raise FinDataError(
                "Supply at least one input (--payments, --vendors, --employees, --inflows, or --journals) for forensics check."
            )
        th = (profile.get("investigation_thresholds") or {}) if profile else {}
        rt_days = args.round_trip_window_days if getattr(args, "round_trip_window_days", None) is not None else int(th.get("round_trip_window_days", 14))
        benford_n = args.benford_min_sample_size if getattr(args, "benford_min_sample_size", None) is not None else int(th.get("benford_min_sample_size", 50))
        raw_rsf = getattr(args, "rsf_threshold", None)
        if raw_rsf is None:
            raw_rsf = str(th.get("rsf_threshold", "10.0"))
        rsf_th = parse_decimal(raw_rsf, "rsf_threshold")
        return check_forensic_red_flags(
            payments=load_records(args.payments) if args.payments else None,
            vendors=load_records(args.vendors) if args.vendors else None,
            employees=load_records(args.employees) if args.employees else None,
            inflows=load_records(args.inflows) if args.inflows else None,
            journals=load_records(args.journals) if args.journals else None,
            min_round_amount=parse_decimal(args.min_round_amount, "min_round_amount"),
            large_amount=parse_decimal(args.large_amount, "large_amount"),
            weekend_min_total=parse_decimal(args.weekend_min_total, "weekend_min_total"),
            round_trip_window_days=rt_days,
            benford_min_sample_size=benford_n,
            rsf_threshold=rsf_th,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "controller":
        if not any((args.trial_balance, args.pnl, args.balance_sheet)):
            raise FinDataError(
                "Supply at least one input (--trial-balance, --pnl, or --balance-sheet) for controller check."
            )
        return check_controller_audit(
            load_records(args.trial_balance) if args.trial_balance else [],
            prior_trial_balance=load_records(args.prior_trial_balance) if args.prior_trial_balance else None,
            pnl_rows=load_records(args.pnl) if args.pnl else None,
            balance_sheet_rows=load_records(args.balance_sheet) if args.balance_sheet else None,
            bank_closing_cash=parse_decimal(args.bank_closing_cash, "bank_closing_cash") if args.bank_closing_cash else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            flux_pct=parse_decimal(args.flux_pct, "flux_pct"),
            flux_min_amount=parse_decimal(args.flux_min_amount, "flux_min_amount"),
            capex_jump_pct=parse_decimal(args.capex_jump_pct, "capex_jump_pct"),
            suspense_min_amount=parse_decimal(args.suspense_min_amount, "suspense_min_amount"),
            default_currency=default_cur,
        )
    if args.command == "invoice-forensics":
        return check_invoice_forensics(
            invoices=load_records(args.invoices) if args.invoices else None,
            doc_paths=_invoice_doc_paths(args),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            mod_delay_days=args.mod_delay_days,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "payroll":
        return check_payroll_reconciliation(
            load_records(args.payroll_register) if args.payroll_register else [],
            bank_payments=load_records(args.bank_payments) if args.bank_payments else None,
            prior_payroll=load_records(args.prior_payroll) if args.prior_payroll else None,
            statutory_challans=load_records(args.challans) if args.challans else None,
            fnf_settlements=load_records(args.fnf) if args.fnf else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            mom_spike_pct=parse_decimal(args.mom_spike_pct, "mom_spike_pct"),
            mom_min_amount=parse_decimal(args.mom_min_amount, "mom_min_amount"),
            default_currency=default_cur,
        )
    if args.command == "tax-crossfile":
        return check_tax_crossfile_reconciliation(
            sales_register=load_records(args.sales_register) if args.sales_register else None,
            gstr1_rows=load_records(args.gstr1) if args.gstr1 else None,
            gstr3b_rows=load_records(args.gstr3b) if args.gstr3b else None,
            books_tds=load_records(args.books_tds) if args.books_tds else None,
            portal_26as_rows=load_records(args.portal_26as) if args.portal_26as else None,
            tds_challans=load_records(args.tds_challans) if args.tds_challans else None,
            einvoice_applicable=not args.no_einvoice,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "ar-close":
        return check_ar_close_controls(
            ar_receipts=load_records(args.ar_receipts) if args.ar_receipts else None,
            ar_credit_notes=load_records(args.ar_credit_notes) if args.ar_credit_notes else None,
            ar_invoices=load_records(args.ar_invoices) if args.ar_invoices else None,
            journals=load_records(args.journals) if args.journals else None,
            fixed_assets=load_records(args.fixed_assets) if args.fixed_assets else None,
            approval_threshold=parse_decimal(args.approval_threshold, "approval_threshold") if args.approval_threshold else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "fpa-audit":
        return check_fpa_and_marketplace(
            budget=load_records(args.budget) if args.budget else None,
            actual=load_records(args.actual) if args.actual else None,
            contracts=load_records(args.contracts) if args.contracts else None,
            marketplace_orders=load_records(args.orders) if args.orders else None,
            marketplace_settlements=load_records(args.settlements) if args.settlements else None,
            as_of_date=args.as_of_date or None,
            variance_pct=parse_decimal(args.variance_pct, "variance_pct"),
            min_variance_amount=parse_decimal(args.min_variance_amount, "min_variance_amount"),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "statutory-audit":
        _require_distinct_inputs(args.transactions, args.relationship_register, args.rpt_approvals)
        return check_statutory_caro_audit(
            transactions=load_records(args.transactions) if args.transactions else None,
            relationships=load_records(args.relationship_register) if args.relationship_register else None,
            rpt_approvals=load_records(args.rpt_approvals) if args.rpt_approvals else None,
            msme_payables=load_records(args.msme_payables) if args.msme_payables else None,
            dp_inputs=load_records(args.dp_inputs) if args.dp_inputs else None,
            as_of_date=args.as_of_date or None,
            rpt_rate_dev_pct=parse_decimal(args.rpt_rate_dev_pct, "rpt_rate_dev_pct"),
            rbi_bank_rate_pct=parse_decimal(args.rbi_bank_rate_pct, "rbi_bank_rate_pct"),
            dp_margin_pct=parse_decimal(args.dp_margin_pct, "dp_margin_pct"),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "treasury-audit":
        return check_treasury_and_inventory(
            brs_items=load_records(args.brs_items) if args.brs_items else None,
            fx_open_items=load_records(args.fx_open_items) if args.fx_open_items else None,
            inventory_items=load_records(args.inventory) if args.inventory else None,
            card_txns=load_records(args.card_txns) if args.card_txns else None,
            reimbursements=load_records(args.reimbursements) if args.reimbursements else None,
            as_of_date=args.as_of_date or None,
            home_currency=default_cur or "INR",
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            date_format=date_fmt,
        )
    if args.command == "check-delta":
        wcols = [c.strip() for c in args.watch_cols.split(",") if c.strip()] if args.watch_cols else None
        return check_delta_watchlist(
            load_records(args.current),
            load_records(args.prior),
            key_col=args.key_col,
            watch_cols=wcols,
        )
    raise ValueError(f"Unsupported command: {args.command}")


def _invoice_doc_paths(args: argparse.Namespace) -> list[str | Path]:
    paths: list[str | Path] = [Path(p).expanduser().resolve() for p in (args.doc_files or [])]
    if args.doc_dir:
        directory = Path(args.doc_dir).expanduser().resolve()
        if not directory.is_dir():
            raise FinDataError(f"--doc-dir is not a directory: {directory}")
        paths.extend(sorted(path.resolve() for path in directory.iterdir() if path.is_file()))
    return list(dict.fromkeys(paths))


def _require_distinct_inputs(*inputs: str) -> None:
    prior: list[Path] = []
    for value in inputs:
        if value:
            path = Path(value).expanduser().resolve()
            if any(path == other or (path.exists() and other.exists() and path.samefile(other)) for other in prior):
                raise FinDataError("Provide a separate input file for each evidence source.")
            prior.append(path)


def _collect_input_paths(args: argparse.Namespace) -> list[str]:
    path_attrs = (
        "input", "invoices", "payments", "vendors", "vendor_changes", "employees",
        "inflows", "journals", "purchase_orders", "goods_receipts", "invoice_lines", "po_lines",
        "rate_cards", "books", "gstr2b", "open_invoices",
        "bids", "awards", "pos_events", "bookings", "return_evidence", "receipt_evidence",
        "trial_balance", "prior_trial_balance", "pnl", "balance_sheet",
        "payroll_register", "bank_payments", "prior_payroll", "challans", "fnf",
        "sales_register", "gstr1", "gstr3b", "books_tds", "portal_26as", "tds_challans",
        "ar_receipts", "ar_credit_notes", "ar_invoices", "fixed_assets",
        "budget", "actual", "contracts", "orders", "settlements",
        "transactions", "relationship_register", "rpt_approvals", "msme_payables", "dp_inputs",
        "brs_items", "fx_open_items", "inventory", "card_txns", "reimbursements",
        "current", "prior", "reviews", "operational_proof",
        "asset_purchases", "asset_register", "asset_usage", "open_payables", "operating_dependencies",
    )
    resolved: list[str] = []
    for attr in path_attrs:
        val = getattr(args, attr, "")
        if val:
            resolved.append(str(Path(val).expanduser().resolve()))
    recipe_val = getattr(args, "recipe", "")
    if recipe_val:
        resolved_recipe = _resolve_recipe_path(recipe_val, getattr(args, "profile_dir", ""))
        resolved.append(str(Path(resolved_recipe).expanduser().resolve()))
    if args.command == "invoice-forensics":
        resolved.extend(map(str, _invoice_doc_paths(args)))
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if hasattr(args, "tolerance") and parse_decimal(args.tolerance, "tolerance") < 0:
            raise FinDataError("Tolerance must be nonnegative.")
        task_id = require_case_task(args.case_dir, args.task_id, ready=True)
        input_paths = _collect_input_paths(args)
        out_path = workspace_output_path(args.out, args.case_dir) if args.out else None
        if out_path is not None:
            protect_inputs(out_path, input_paths)
            check_safe_private_dir(out_path.parent, allow_non_private=args.allow_non_private_dir)
        result = _run_command(args)
        serialized = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if out_path is not None:
            atomic_write_text(out_path, serialized)
        if args.case_dir:
            case_dir = Path(args.case_dir).expanduser()
            append_journal_entry(
                case_dir,
                {
                    "action": f"verify_{args.command}",
                    **({"task_id": task_id} if task_id else {}),
                    "tool": f"verify_checks.py {args.command}",
                    "inputs": input_paths,
                    "parameters": result.get("parameters", {}),
                    "outputs": {
                        "findings_count": len(result.get("findings", [])),
                        "lookalikes_filtered_count": len(result.get("lookalikes_filtered", [])),
                        "coverage_limitations_count": len(result.get("coverage_limitations", [])),
                        "untrusted_text_warnings_count": len(result.get("untrusted_text_warnings", [])),
                        "out_file": str(out_path) if out_path is not None else None,
                        "out_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest() if out_path is not None else None,
                    },
                    "summary": (
                        f"Ran verify_checks.py {args.command}: "
                        f"{len(result.get('findings', []))} finding(s), "
                        f"{len(result.get('lookalikes_filtered', []))} lookalike(s) filtered."
                    ),
                },
            )
    except (FinDataError, CaseError, FileNotFoundError, OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    if args.max_stdout_findings > 0 and len(result.get("findings", [])) > args.max_stdout_findings:
        compact = dict(result)
        compact["findings"] = result["findings"][: args.max_stdout_findings]
        compact["stdout_truncated"] = True
        compact["total_findings"] = len(result["findings"])
        compact["full_output_file"] = str(out_path) if out_path is not None else None
        print(json.dumps(compact, indent=2, sort_keys=True, ensure_ascii=False) + "\n", end="")
    else:
        print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
