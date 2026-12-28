#!/usr/bin/env python3
"""Deterministic CLI entrypoint for FinDet verification checks.

Subcommands:
  bank-activity  - posted cash movements and statement balance checks
  bank-close     - explain the close between bank postings and the cash book
  bank-patterns  - missing returns, recurring debit increases and internal transfers
  bank-register  - consolidate posted bank and card activity
  cross-border-transfers - tie both bank legs to ownership and FX settlement evidence
  bank-review    - compare bills to terms and review recurring charges
  duplicates     - exact and near-duplicate invoices/payments (lookalike-aware)
  match          - invoice-to-payment matching (credit/TDS/PG netted & subset-sum)
  vendors        - beneficiary mismatches, approved changes, shared bank/tax/PAN IDs
  completeness   - sequence gaps, calendar gaps, missing GRNs, split approvals
  discrepancies  - line math, footing, unit-rate, supplier price rises and quantity-vs-delivery checks
  procurement    - shared bid submission identities and repeated award rotation
  register       - POS, books, settlement, and refund evidence checks
  gst-itc        - GSTR-2B (JSON/XLSX/CSV) vs purchase register ITC reconciliation (+ Sec 17(5) & Rule 37)
  spend-summary  - monthly burn/spend spikes, AR/AP ageing (43B(h)), cash limits
  cfo-cashflow   - historical burn/runway metrics and 13-week rolling CFO cash forecast
  custom-rules   - deterministic execution of saved declarative JSON recipes
  forensics      - 2024-2026 forensic fraud patterns, SoD/GL journal & 2-digit Benford checks
  controller     - Trial Balance, P&L & Balance Sheet audit, contra-natural & flux checks
  invoice-forensics - AI/PDF/image document metadata tampering & tabular invoice forensics
  payroll        - HR payroll vs bank, joiners, leavers and pay changes, EPF/ESIC/PT/TDS challans & F&F recovery
  india-payroll  - PF and ESI deducted for the right people and amounts, and the share of basic pay
  tax-crossfile  - GSTR-1/3B vs Sales, e-invoice IRN, 26AS/AIS vs Books TDS & Sec 201(1A)
  ar-close       - receipts used against another customer's bill, credit notes, sales reversed after month end, depreciation & accruals
  fpa-audit      - budget price/volume bridge, SaaS deferred revenue cutoff & marketplace tie-out
  statutory-audit - RPT arm's-length, Sec 269SS/269T, MSMED Sec 16 interest & Drawing Power
  treasury-audit - BRS stale items, FX revaluation, slow/NRV inventory & T&E double-dip
  check-delta    - month-over-month master & sensitive field change watchlist
  in-discover, us-discover, uk-discover, uae-discover - inventory country evidence and route the next bounded check

All outputs are deterministic JSON (sort_keys=True) and can optionally append a
structured run entry to <case-dir>/investigation-log.jsonl.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

# Ensure scripts/ is on sys.path whether invoked as `python scripts/verify_checks.py` or imported
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, _read_jsonl, append_journal_entry, check_safe_private_dir, investigation_binding, read_check_receipt, read_json, require_case_task, resolve_case_store_settings, resolve_prior_finance_case
from finmath import FINDET_VERSION, FinDataError, atomic_write_text, first_supplied, load_json_object, load_records, make_check_result, make_citation, normalize_id, parse_date, parse_decimal, protect_inputs, sha256_file, vendor_key, workspace_output_path
from founder_report import latest_bank_close_runs
from incidents import evidence_source_index
from jurisdictions import DISCOVERY_FOCUSES, build_country_discovery_plan, normalize_jurisdiction, normalize_review_scope, recorded_scope_values, resolve_active_jurisdictions, review_jurisdiction_match, review_scope_match
from profile_manager import load_profile


def _add_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--out", default="", help="Optional path to write deterministic JSON output.")
    p.add_argument("--case-dir", default="", help="Optional FinDet case dir to log tool run.")
    p.add_argument("--task-id", default="", help="Associate the run with an existing task in --case-dir.")
    p.add_argument("--profile-dir", default="", help="Optional company profile dir to inherit currency/limits/recipes.")
    p.add_argument("--default-currency", default="", help="Fallback ISO currency when rows omit currency.")
    p.add_argument("--scope-json", default="", help="Restrict mapped rows to an explicit entity, jurisdiction, currency and period before checking.")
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
    p.add_argument("--store-dir", default="", help="Optional FinDet local SQLite state directory for check caching.")
    p.add_argument("--company-id", default="", help="Optional company identifier in the SQLite state store.")
    p.add_argument("--force-rerun", action="store_true", help="Bypass SQLite check cache and recompute deterministically.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet deterministic financial verification checks.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_bank = sub.add_parser("bank-activity", help="Summarize posted cash movements from one mapped bank statement.")
    p_bank.add_argument("--input", required=True)
    p_bank.add_argument("--positive-means", choices=("inflow", "outflow"), required=True)
    p_bank.add_argument("--movement-id-field", default="", help="Column with a confirmed unique ID per posted movement in this account.")
    p_bank.add_argument("--opening-balance", default="", help="Printed opening balance for this statement and currency.")
    p_bank.add_argument("--closing-balance", default="", help="Printed closing balance for this statement and currency.")
    p_bank.add_argument("--opening-row", default="", help="Original source locator for the printed opening balance.")
    p_bank.add_argument("--closing-row", default="", help="Original source locator for the printed closing balance.")
    p_bank.add_argument("--running-balance-field", default="", help="Column with the printed balance after each posting.")
    p_bank.add_argument("--statement-order", choices=("oldest-first", "newest-first"), default="")
    p_bank.add_argument("--printed-debits", default="", help="Printed gross debit total for the same statement scope.")
    p_bank.add_argument("--printed-credits", default="", help="Printed gross credit total for the same statement scope.")
    p_bank.add_argument("--totals-row", default="", help="Original source locator of the printed totals.")
    _add_common_flags(p_bank)

    p_close = sub.add_parser("bank-close", help="Reconcile an account's posted statement against its cash book for one period.")
    p_close.add_argument("--bank-statement", required=True)
    p_close.add_argument("--cash-book", required=True)
    p_close.add_argument("--vouchers", default="", help="Posted supporting vouchers for this cash book and period.")
    p_close.add_argument("--close-balances", required=True, help="One scope row with source opening and closing balances.")
    p_close.add_argument("--timing-items", default="", help="Supported deposits in transit and outstanding cheques.")
    p_close.add_argument("--previous-close", default="", help="Saved bank-close receipt for the preceding period.")
    p_close.add_argument("--previous-case-dir", default="", help="Company case that recorded the preceding close.")
    _add_common_flags(p_close)

    p_patterns = sub.add_parser("bank-patterns", help="Review posted bank returns, recurring debits and transfers between company accounts.")
    p_patterns.add_argument("--bank-statements", action="append", required=True, help="Mapped posted statement. Repeat for another account or period.")
    p_patterns.add_argument("--positive-means", choices=("inflow", "outflow"), required=True)
    p_patterns.add_argument("--as-of-date", required=True)
    p_patterns.add_argument("--return-expectations", default="", help="Confirmed refund or failed-transfer notices mapped to the original debit.")
    p_patterns.add_argument("--bank-coverage", default="", help="Verified account, currency, original statement and posted date coverage.")
    p_patterns.add_argument("--owned-accounts", default="", help="Confirmed legal entity and bank account identifiers.")
    p_patterns.add_argument("--transfer-days", type=int, default=7, help="Maximum posting separation for an exactly referenced transfer.")
    _add_common_flags(p_patterns)

    p_register_cash = sub.add_parser("bank-register", help="Consolidate posted bank and card exports for one owner.")
    p_register_cash.add_argument("--bank-statements", action="append", required=True)
    p_register_cash.add_argument("--owned-accounts", required=True)
    p_register_cash.add_argument("--statement-controls", default="")
    p_register_cash.add_argument("--positive-means", choices=("inflow", "outflow"), required=True)
    p_register_cash.add_argument("--as-of-date", required=True)
    p_register_cash.add_argument("--transfer-days", type=int, default=7)
    _add_common_flags(p_register_cash)

    p_cross_border = sub.add_parser("cross-border-transfers", help="Verify cross-entity and FX transfers from both posted bank legs.")
    p_cross_border.add_argument("--bank-statements", action="append", required=True)
    p_cross_border.add_argument("--owned-accounts", required=True)
    p_cross_border.add_argument("--settlements", required=True)
    p_cross_border.add_argument("--as-of-date", required=True)
    p_cross_border.add_argument("--positive-means", choices=("inflow", "outflow"), required=True)
    p_cross_border.add_argument("--transfer-days", type=int, default=7)
    _add_common_flags(p_cross_border)

    p_review_cash = sub.add_parser("bank-review", help="Check paid bills and recurring purchases against supplied evidence.")
    p_review_cash.add_argument("--cash-register", default="")
    p_review_cash.add_argument("--invoice-summaries", default="", help="Printed bill summaries for arithmetic checks before a payment can be linked.")
    p_review_cash.add_argument("--as-of-date", default="", help="Review date for invoice summaries. Required for an invoice-only review.")
    p_review_cash.add_argument("--bill-lines", default="")
    p_review_cash.add_argument("--rates", default="")
    p_review_cash.add_argument("--renewals", default="")
    _add_common_flags(p_review_cash)

    p_dup = sub.add_parser("duplicates", help="Check duplicate and near-duplicate records.")
    p_dup.add_argument("--input", required=True)
    p_dup.add_argument("--date-window", type=int, default=14)
    p_dup.add_argument("--tolerance", default="0.00")
    p_dup.add_argument("--id-similarity", type=float, default=0.80)
    p_dup.add_argument("--include-cash", action="store_true")
    _add_common_flags(p_dup)

    p_match = sub.add_parser("match", help="Reconcile invoices against payments.")
    p_match.add_argument("--invoices", help="Invoice records. Supply whichever side is available for a coverage result.")
    p_match.add_argument("--payments", help="Payment records. Both sides are needed to reconcile amounts.")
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
    p_vnd.add_argument("--payments", help="Payment records for beneficiary verification. Vendor master checks can run without them.")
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
    p_cmp.add_argument("--coa-map", default="", help="Optional JSON string/file mapping category/type labels to roles.")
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
    operational_source = p_oper.add_mutually_exclusive_group(required=True)
    operational_source.add_argument("--reviews")
    operational_source.add_argument("--evidence-packet", default="", help="Agent-prepared observations linked to registered original documents.")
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
    p_ops.add_argument("--review-expense-heads", action="store_true", help="Roll up every observed expense head from a single accounting basis.")
    p_ops.add_argument("--expense-heads", default="", help="Optional scoped account register for showing expense heads with no supplied postings.")
    p_ops.add_argument("--open-invoices", default="")
    p_ops.add_argument("--as-of-date", default="")
    p_ops.add_argument("--spike-pct", default=None)
    p_ops.add_argument("--min-spike-amount", default=None)
    p_ops.add_argument("--cash-daily-limit", default="")
    p_ops.add_argument(
        "--cash-receipt-daily-limit",
        default="",
        help="Company cash receipt limit in the review currency. The Indian statutory screen requires confirmed Indian scope and INR.",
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
    cfo_history = p_cfo.add_mutually_exclusive_group()
    cfo_history.add_argument("--input", default="", help="Historical cash/bank transactions CSV/JSON.")
    cfo_history.add_argument("--cash-register", default="", help="Saved bank-register result, with bank-to-bank transfers excluded.")
    p_cfo.add_argument("--open-invoices", default="", help="Map ledger_side AR/AP, amount, currency, invoice date (date) "
                       "or commitment evidence date (known_on), payment due_date and optional AR earliest_receipt_date.")
    p_cfo.add_argument("--paid-invoices", default="", help="Customer invoices already paid, with due_date and payment_date. "
                       "Adds a scenario with each customer's usual delay.")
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
    p_frd.add_argument("--min-round-amount", help="Minimum amount in the review currency for round-sum and related checks.")
    p_frd.add_argument("--large-amount", help="Large amount in the review currency.")
    p_frd.add_argument("--weekend-min-total", help="Minimum weekend payment total in the review currency.")
    p_frd.add_argument("--round-trip-window-days", type=int, default=None, help="Window in days to match outbound and inbound round-trip flows (default 14).")
    p_frd.add_argument("--benford-min-sample-size", type=int, default=None, help="Minimum eligible payment count required to run Benford tests (default 50).")
    p_frd.add_argument("--rsf-threshold", default=None, help="Nigrini Relative Size Factor (RSF) threshold (default 10.0).")
    p_frd.add_argument("--coa-map", default="", help="Optional JSON string/file mapping account/category names to roles.")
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
    p_ctl.add_argument("--flux-pct", default=None, help="MoM/YoY account flux variance threshold %% (inherits profile or default 25).")
    p_ctl.add_argument("--flux-min-amount", default=None, help="Minimum monetary delta for flux & CapEx alerts in the review currency (INR default 50000).")
    p_ctl.add_argument("--capex-jump-pct", default=None, help="CapEx-vs-OpEx share jump threshold in percentage points (inherits profile or default 30).")
    p_ctl.add_argument("--suspense-min-amount", default="1.00", help="Minimum balance to flag suspense/clearing accounts (default 1.00).")
    p_ctl.add_argument("--coa-map", default="", help="Optional JSON string/file mapping normalized account names to roles (overrides regexes).")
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
    p_pay.add_argument("--mom-spike-pct", default=None)
    p_pay.add_argument("--mom-min-amount", default=None, help="Minimum salary movement in the review currency (INR default 5000).")
    _add_common_flags(p_pay)

    p_ipay = sub.add_parser("india-payroll", help="Compare PF, ESI and the share of basic pay on a register with the dated India rules.")
    p_ipay.add_argument("--payroll-register", required=True)
    p_ipay.add_argument("--period", default="", help="Pay month (YYYY-MM) for rows that do not state one.")
    p_ipay.add_argument("--tolerance", default="2.00")
    _add_common_flags(p_ipay)

    p_tax = sub.add_parser("tax-crossfile", help="Cross-reconcile GSTR-1/3B vs Sales, IRN gaps, 26AS vs Books TDS, and 201(1A).")
    p_tax.add_argument("--sales-register", default="")
    p_tax.add_argument("--gstr1", default="")
    p_tax.add_argument("--gstr3b", default="")
    p_tax.add_argument("--books-tds", default="")
    p_tax.add_argument("--portal-26as", default="")
    p_tax.add_argument("--tds-challans", default="")
    p_einvoice = p_tax.add_mutually_exclusive_group()
    p_einvoice.add_argument("--einvoice", choices=("yes", "no", "unknown"), default="unknown",
                            help="Whether e-invoice numbers are required for this business. Unknown gives one question.")
    p_einvoice.add_argument("--no-einvoice", action="store_const", const="no", dest="einvoice", help="Same as --einvoice no.")
    p_tax.add_argument("--highest-yearly-turnover", default="", help="Highest yearly turnover so far. Decides an unknown --einvoice.")
    p_tax.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_tax)

    p_arc = sub.add_parser("ar-close", help="Check receipts used against another customer's bill, credit notes, sales reversed after month end, depreciation and accruals.")
    p_arc.add_argument("--ar-receipts", default="")
    p_arc.add_argument("--ar-credit-notes", default="")
    p_arc.add_argument("--ar-invoices", default="")
    p_arc.add_argument("--journals", default="")
    p_arc.add_argument("--fixed-assets", default="")
    p_arc.add_argument("--approval-threshold", default="")
    p_arc.add_argument("--tolerance", default="1.00")
    p_arc.add_argument("--coa-map", default="", help="Optional JSON string/file mapping account/narration names to journal roles (depreciation/accrual/reversal).")
    _add_common_flags(p_arc)

    p_col = sub.add_parser("collections-close", help="Tie customer invoice allocations and receipts to posted bank credits.")
    for name in ("ar-invoices", "ar-receipts", "receipt-allocations", "bank-credits"):
        p_col.add_argument("--" + name, required=True)
    p_col.add_argument("--as-of-date", default="", help="Date to count time limits from. Defaults to the latest date in the files.")
    _add_common_flags(p_col)

    p_profit = sub.add_parser("profitability", help="Tie business-line profit and approved shared costs to company totals.")
    p_profit.add_argument("--profitability-entries", required=True)
    p_profit.add_argument("--profitability-controls", required=True)
    p_profit.add_argument("--shared-allocations", default="")
    _add_common_flags(p_profit)

    p_dashboard = sub.add_parser("dashboard-review", help="Check dashboard metric definitions, date coverage and values.")
    p_dashboard.add_argument("--reported-metrics", required=True)
    p_dashboard.add_argument("--metric-controls", required=True)
    _add_common_flags(p_dashboard)

    p_working = sub.add_parser("working-capital", help="Compare receivables, inventory, payables and evidence for collections follow-up.")
    p_working.add_argument("--working-capital", required=True)
    p_working.add_argument("--prior-working-capital", default="")
    p_working.add_argument("--ar-ageing", default="")
    _add_common_flags(p_working)

    p_fpa = sub.add_parser("fpa-audit", help="Run a budget price/volume bridge, deferred revenue cutoff, and marketplace tie-out.")
    p_fpa.add_argument("--budget", default="")
    p_fpa.add_argument("--actual", default="")
    p_fpa.add_argument("--contracts", default="")
    p_fpa.add_argument("--orders", default="")
    p_fpa.add_argument("--settlements", default="")
    p_fpa.add_argument("--as-of-date", default="")
    p_fpa.add_argument("--variance-pct", default=None)
    p_fpa.add_argument("--min-variance-amount", default=None)
    p_fpa.add_argument("--require-paired-budget", action="store_true",
                       help="Require mapped budget and actual amounts for each category before reporting a variance.")
    p_fpa.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_fpa)

    p_stat = sub.add_parser("statutory-audit", help="Run RPT arm's-length, Sec 269SS/269T, MSMED Sec 16, and DP checks.")
    p_stat.add_argument("--transactions", default="")
    p_stat.add_argument("--relationship-register", default="")
    p_stat.add_argument("--rpt-approvals", default="")
    p_stat.add_argument("--msme-payables", default="")
    p_stat.add_argument("--dp-inputs", default="")
    p_stat.add_argument("--as-of-date", default="")
    p_stat.add_argument("--rpt-rate-dev-pct", default=None)
    p_stat.add_argument("--rbi-bank-rate-pct", default=None)
    p_stat.add_argument("--dp-margin-pct", default=None)
    p_stat.add_argument("--dp-stock-margin-pct", default=None, help="Bank margin on stock, when it differs from the margin on debtors.")
    p_stat.add_argument("--dp-debtor-margin-pct", default=None, help="Bank margin on debtors, when it differs from the margin on stock.")
    p_stat.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_stat)

    p_trs = sub.add_parser("treasury-audit", help="Run BRS stale items, FX revaluation, slow/NRV inventory, and T&E double-dip.")
    p_trs.add_argument("--brs-items", default="")
    p_trs.add_argument("--fx-open-items", default="")
    p_trs.add_argument("--inventory", default="")
    p_trs.add_argument("--card-txns", default="")
    p_trs.add_argument("--reimbursements", default="")
    p_trs.add_argument("--petty-cash", default="", help="Dated petty cash float and physical count snapshots.")
    p_trs.add_argument("--bank-charges", default="", help="Bank statement fees, with applicable tariff amounts when confirmed.")
    p_trs.add_argument("--expense-samples", type=int, default=0, help="Return repeated-amount samples for investigation without flagging them as findings.")
    p_trs.add_argument("--as-of-date", default="")
    p_trs.add_argument("--stale-cheque-days", type=int, default=90)
    p_trs.add_argument("--stale-deposit-days", type=int, default=15)
    p_trs.add_argument("--slow-inventory-days", type=int, default=180)
    p_trs.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_trs)

    p_dlt = sub.add_parser("check-delta", help="Diff current vs prior month master exports for new/changed risk fields.")
    p_dlt.add_argument("--current", required=True)
    p_dlt.add_argument("--prior", required=True)
    p_dlt.add_argument("--key-col", default="")
    p_dlt.add_argument("--watch-cols", default="")
    _add_common_flags(p_dlt)

    p_uk = sub.add_parser("uk-audit", help="Run UK VAT, VAT registration, Corporation Tax, PAYE, wage, pension and dormant-company checks (GBP).")
    p_uk.add_argument("--vat-books", default="")
    p_uk.add_argument("--vat-return", default="")
    p_uk.add_argument("--payroll-register", default="")
    p_uk.add_argument("--rti-remittances", default="")
    p_uk.add_argument("--dormant-entities", default="")
    p_uk.add_argument("--revenue", default="", help="Monthly sales by VAT treatment, ideally 12 months or more.")
    p_uk.add_argument("--tax-summary", default="", help="Accounting periods with taxable profits and the Corporation Tax provision.")
    p_uk.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_uk)

    p_uae = sub.add_parser("uae-audit", help="Run UAE VAT, VAT registration, Corporate Tax and WPS checks (AED).")
    p_uae.add_argument("--vat-books", default="")
    p_uae.add_argument("--vat-return", default="")
    p_uae.add_argument("--tax-summary", default="")
    p_uae.add_argument("--payroll-register", default="")
    p_uae.add_argument("--wps-transfers", default="")
    p_uae.add_argument("--revenue", default="", help="Monthly supplies for an unregistered entity, ideally 12 months or more.")
    p_uae.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_uae)

    p_us = sub.add_parser("us-audit", help="Run US EIN, 1099-NEC, payroll tax, Form 941, federal corporate tax, mileage and state sales tax tie-out checks (USD).")
    p_us.add_argument("--vendors", default="")
    p_us.add_argument("--vendor-payments", default="")
    p_us.add_argument("--sales-tax-books", default="")
    p_us.add_argument("--sales-tax-returns", default="")
    p_us.add_argument("--payroll-register", default="")
    p_us.add_argument("--form-941-payments", default="")
    p_us.add_argument("--form-941-returns", default="", help="Filed Form 941 totals by quarter, with filed_date.")
    p_us.add_argument("--tax-summary", default="", help="Federal taxable income by entity and tax year.")
    p_us.add_argument("--mileage", default="", help="Business trips with trip_date and miles.")
    p_us.add_argument("--tolerance", default="1.00")
    _add_common_flags(p_us)

    for label, jurisdiction in (("IN", "IN"), ("US", "US"), ("UK", "UK"), ("UAE", "AE")):
        discovery = sub.add_parser(
            f"{label.lower()}-discover", help=f"Inventory supplied {label} evidence and select the next bounded screening check.",
        )
        discovery.add_argument("--input", action="append", default=[], help="Authorized CSV/JSON/JSONL records to inventory. Repeat per export.")
        discovery.add_argument("--focus", choices=DISCOVERY_FOCUSES[jurisdiction], default="general", help="Use the specific review requested when known.")
        discovery.set_defaults(discovery_jurisdiction=jurisdiction)
        _add_common_flags(discovery)

    p_jplan = sub.add_parser("jurisdiction-plan", help="Resolve active jurisdictions from profile or explicit record proofs.")
    p_jplan.add_argument("--jurisdictions", default="", help="Comma-separated jurisdictions (IN, UK, AE, US).")
    p_jplan.add_argument("--input", action="append", default=[], help="Optional mapped CSV/JSON records to inspect for jurisdiction proof.")
    _add_common_flags(p_jplan)

    p_pg = sub.add_parser("process-gaps", help="Reconstruct expenditure process chains and detect control/SOP gaps without double counting.")
    p_pg.add_argument("--payments", default="")
    p_pg.add_argument("--invoices", default="")
    p_pg.add_argument("--purchase-orders", default="")
    p_pg.add_argument("--receipts", default="")
    p_pg.add_argument("--approvals", default="")
    p_pg.add_argument("--approval-evidence", default="", help="Mapped, sourced approval-policy and coverage evidence by payment ID.")
    p_pg.add_argument("--compensating-controls", default="")
    p_pg.add_argument("--approval-threshold", default="")
    _add_common_flags(p_pg)

    for p in (p_match, p_vnd, p_cmp, p_ops, p_frd, p_invf, p_pay):
        p.add_argument("--jurisdiction", dest="review_jurisdiction", type=normalize_jurisdiction,
                       help="Confirmed review jurisdiction for prepared records with no row-level jurisdiction.")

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


def _stated_threshold(raw_val: str | None, profile: dict[str, Any] | None, key: str) -> Decimal | None:
    """The threshold given on the command line or in the profile, or None when nobody has set one."""
    if raw_val not in (None, ""):
        return parse_decimal(raw_val, key)
    th = (profile.get("investigation_thresholds") or {}) if profile else {}
    return parse_decimal(str(th[key]), key) if th.get(key) not in (None, "") else None


def _resolve_threshold(raw_val: str | None, profile: dict[str, Any] | None, key: str, fallback: str) -> Decimal:
    """Resolve a threshold from CLI -> profile investigation_thresholds -> fallback default."""
    stated = _stated_threshold(raw_val, profile, key)
    return parse_decimal(fallback, key) if stated is None else stated


def _resolve_monetary_threshold(
    raw_val: str | None, profile: dict[str, Any] | None, key: str,
) -> tuple[Decimal | None, str | None]:
    if raw_val not in (None, ""):
        return parse_decimal(raw_val, key), None
    if profile:
        thresholds = profile.get("investigation_thresholds") or {}
        currency = str(profile.get("currency") or "").strip().upper()
        value = first_supplied(thresholds, key)
        if value is None:
            value = first_supplied(profile, key)
        if currency and value is not None:
            return parse_decimal(str(value), key), currency
    return None, None


def _owner_variance_limit(raw_val: str | None, profile: dict[str, Any] | None) -> Decimal | None:
    """The variance size the owner chose. It applies even when the profile names no currency. None lets the records decide."""
    limits = (profile or {}).get("investigation_thresholds") or {}
    value = first_supplied({"value": raw_val, "limit": limits.get("min_variance_amount"),
                            "plain": (profile or {}).get("min_variance_amount")}, "value", "limit", "plain")
    return None if value is None else parse_decimal(str(value), "min_variance_amount")


def _resolve_coa_roles(args: argparse.Namespace, profile: dict[str, Any] | None) -> dict[str, str] | None:
    """Merge company COA/category roles from profile, SQLite semantic state, and explicit --coa-map."""
    coa_roles: dict[str, str] = {}
    if profile:
        for k, v in (profile.get("coa_roles") or {}).items():
            norm = " ".join(str(k).strip().lower().split())
            if norm:
                coa_roles[norm] = str(v).strip().lower()
    manifest: dict[str, Any] = {}
    if getattr(args, "case_dir", ""):
        manifest_path = Path(args.case_dir).expanduser() / "evidence-manifest.json"
        if manifest_path.is_file():
            manifest = read_json(manifest_path)
    resolved_store, resolved_company = resolve_case_store_settings(
        manifest,
        store_dir=getattr(args, "store_dir", ""),
        company_id=getattr(args, "company_id", ""),
    )
    if resolved_store and resolved_company:
        from state_store import FinDetStateStore  # noqa: E402

        for k, v in FinDetStateStore(resolved_store).get_coa_roles(resolved_company, confirmed_only=True).items():
            coa_roles[k] = v
    if getattr(args, "coa_map", ""):
        raw_map = load_json_object(args.coa_map)
        if isinstance(raw_map, dict):
            for k, v in raw_map.items():
                norm = " ".join(str(k).strip().lower().split())
                if norm:
                    coa_roles[norm] = str(v).strip().lower()
    return coa_roles or None


def _require_statutory_country(rows: list[dict[str, Any]], path: str | Path, country: str) -> list[dict[str, Any]]:
    if any(review_jurisdiction_match(row, country, declared=country) != "included" for row in rows):
        raise FinDataError(f"{Path(path).name} includes foreign or conflicting jurisdiction fields for the {country} statutory check. "
                           "Confirm the source scope and select the records for this filing.")
    return rows


_Needs = list[tuple[tuple[str, ...], str]]
_WHO_PAID: tuple[tuple[str, ...], str] = (("vendor_name", "vendor_id"), "telling suppliers apart")
_AMOUNT: tuple[tuple[str, ...], str] = (("amount",), "every amount")
_DATE: tuple[tuple[str, ...], str] = (("date",), "every date")
_PERSON: tuple[tuple[str, ...], str] = (
    ("employee_id", "employee_name", "emp_id", "staff_id", "name", "full_name", "beneficiary_name", "bank_account", "salary_account", "beneficiary_account"),
    "telling people apart")
_NET_PAY = ("net_pay", "net_salary", "payable_amount", "amount", "paid_amount")
_GROSS_PAY = ("gross_pay", "gross_salary", "gross_earnings", "total_earnings", "ctc", "salary")
_BILL_REFS = ("invoice_no", "invoice_id", "invoice_number")
_CUSTOMER: tuple[tuple[str, ...], str] = (("customer_name", "customer_id", "party_name", "party_id", "payer_name"), "telling customers apart")
# What each check reads from each input. A check stops when no row has a needed amount or date, and reports the other gaps.
_KEY_COLUMNS: dict[str, dict[str, _Needs]] = {
    "duplicates": {"input": [_AMOUNT, _DATE, _WHO_PAID, (("invoice_no", "invoice_number", "invoice_ref"), "matching bill numbers")]},
    "vendors": {
        "vendors": [_WHO_PAID, (("bank_account",), "shared and changed bank accounts")],
        "payments": [_AMOUNT, _DATE, _WHO_PAID, (("beneficiary_account",), "checking which account was paid")],
        "vendor_changes": [(("vendor_id",), "linking a change to its supplier"), (("field",), "finding bank account changes"),
                           (("new_value",), "checking the new account"), (("approved_by",), "checking who approved the change")],
        "employees": [(("bank_account",), "accounts shared by a supplier and an employee")],
    },
    "forensics": {
        "payments": [_AMOUNT, _DATE, _WHO_PAID],
        "vendors": [_WHO_PAID, (("bank_account",), "accounts shared between suppliers and employees")],
        "employees": [(("employee_id", "emp_id", "employee_name", "name", "full_name"), "telling people apart"),
                      (("bank_account", "salary_account"), "accounts shared between people")],
        "inflows": [_AMOUNT, _DATE],
        "journals": [(("account", "account_name", "account_code", "ledger", "gl_account", "gl_code"), "checking each account"),
                     (("debit", "credit", "amount", "debit_amount", "credit_amount", "dr", "cr"), "every journal amount"),
                     (("date", "posting_date", "entry_date"), "period-end and weekend checks")],
    },
    "completeness": {
        "invoices": [_AMOUNT, _DATE, (_BILL_REFS, "gaps in bill numbers")],
        "payments": [_AMOUNT, _DATE, (("payment_id",), "gaps in payment numbers")],
        "purchase_orders": [_AMOUNT, _DATE, (("po_id",), "gaps in order numbers")],
        "goods_receipts": [(("po_id", "invoice_id"), "linking a delivery to its bill")],
    },
    "discrepancies": {"invoice_lines": [
        (("qty",), "quantities"), (("line_total",), "line totals"), (("item_code", "item_name", "description"), "telling items apart")]},
    "payroll": {
        "payroll_register": [_PERSON, (_NET_PAY, "net pay")],
        "bank_payments": [_PERSON, (_NET_PAY, "salary payments")],
        "prior_payroll": [_PERSON, (_GROSS_PAY + _NET_PAY, "comparing pay with the earlier register")],
    },
    "ar-close": {
        "ar_receipts": [_CUSTOMER, (("amount", "receipt_amount"), "receipt amounts"), ((*_BILL_REFS, "applied_invoice_id"), "linking a receipt to its bill")],
        "ar_invoices": [_CUSTOMER, (_BILL_REFS, "linking receipts and credit notes to a bill")],
        "ar_credit_notes": [(("amount", "credit_amount"), "credit note amounts")],
    },
}
_STOP_WITHOUT = {
    "duplicates": {"input": {"amount", "date"}}, "vendors": {"payments": {"amount", "date"}},
    "forensics": {"payments": {"amount", "date"}, "inflows": {"amount", "date"}}, "discrepancies": {"invoice_lines": {"qty", "line_total"}},
}


def _column_gaps(args: argparse.Namespace, loaded: dict[str, list[dict[str, Any]]]) -> list[tuple[str, dict[str, Any]]]:
    gaps = []
    for source, needs in _KEY_COLUMNS.get(args.command, {}).items():
        path = getattr(args, source, "") or ""
        if loaded.get(path):
            from map_table import missing_columns  # noqa: E402

            if gap := missing_columns(path, loaded[path], needs):
                gaps.append((source, gap))
    return gaps


def _run_command(args: argparse.Namespace, *, load_records: Callable[..., list[dict[str, Any]]] = load_records) -> dict[str, Any]:
    """Run a check, and say which of its key columns no row holds, so an empty result is not read as a clean one."""
    loaded: dict[str, list[dict[str, Any]]] = {}

    def load_and_keep(path: str | Path, **kwargs: Any) -> list[dict[str, Any]]:
        rows = load_records(path, **kwargs)
        loaded[str(path)] = rows
        for source, gap in _column_gaps(args, {str(path): rows}):
            if _STOP_WITHOUT.get(args.command, {}).get(source, set()) & set(gap["missing_columns"]):
                raise FinDataError(gap["detail"])
        return rows

    try:
        result = _run_check(args, load_records=load_and_keep)
    except FinDataError as error:
        gaps = [gap for _, gap in _column_gaps(args, loaded) if set(gap["missing_columns"]) & {"amount", "date"}]
        if gaps and gaps[0]["detail"] not in str(error):
            raise FinDataError(f"{error} {gaps[0]['detail']}") from error
        raise
    for _, gap in _column_gaps(args, loaded):
        result["coverage_limitations"].append(gap)
    return result


def _run_check(args: argparse.Namespace, *, load_records: Callable[..., list[dict[str, Any]]]) -> dict[str, Any]:
    statutory_country = _CHECK_JURISDICTIONS.get(args.command)
    if statutory_country:
        source_loader = load_records

        def load_statutory_records(path: str | Path, **kwargs: Any) -> list[dict[str, Any]]:
            return _require_statutory_country(source_loader(path, **kwargs), path, statutory_country)

        load_records = load_statutory_records
    profile: dict[str, Any] | None = load_profile(Path(args.profile_dir)) if getattr(args, "profile_dir", "") else None
    default_cur = (
        (args.default_currency or "").strip()
        or (str(profile.get("currency") or "").strip() if profile else "")
        or None
    )
    date_fmt = args.date_format
    review_jurisdiction = getattr(args, "review_jurisdiction", None) or ""
    if args.command == "bank-activity":
        from checks.bank_activity import check_bank_activity

        return check_bank_activity(
            load_records(args.input), positive_means=args.positive_means, movement_id_field=args.movement_id_field,
            default_currency=str(default_cur or ""), date_format=date_fmt,
            opening_balance=args.opening_balance, closing_balance=args.closing_balance,
            opening_row=args.opening_row, closing_row=args.closing_row,
            running_balance_field=args.running_balance_field, statement_order=args.statement_order,
            printed_debits=args.printed_debits, printed_credits=args.printed_credits, totals_row=args.totals_row,
        )
    if args.command == "bank-patterns":
        from checks.bank_patterns import check_bank_patterns

        _require_distinct_inputs(*args.bank_statements, args.return_expectations, args.bank_coverage, args.owned_accounts)
        return check_bank_patterns(
            [row for path in args.bank_statements for row in load_records(path)],
            as_of=parse_date(args.as_of_date), positive_means=args.positive_means, transfer_days=args.transfer_days,
            comparison_month=getattr(args, "comparison_month", ""),
            expectations=load_records(args.return_expectations) if args.return_expectations else None,
            coverage=load_records(args.bank_coverage) if args.bank_coverage else None,
            owners=load_records(args.owned_accounts) if args.owned_accounts else None,
            default_currency=str(default_cur or ""), date_format=date_fmt,
        )
    if args.command == "bank-close":
        from checks.bank_close import check_bank_close

        _require_distinct_inputs(args.bank_statement, args.cash_book, args.close_balances, args.timing_items, args.previous_close, args.vouchers)
        balances = load_records(args.close_balances)
        timing = load_records(args.timing_items) if args.timing_items else []
        vouchers = load_records(args.vouchers) if args.vouchers else None
        originals, source_problems = _bank_close_evidence(args.case_dir, balances, timing, vouchers, args.vouchers)
        previous, previous_sha256 = _previous_bank_close(args.previous_close, args.case_dir, args.previous_case_dir)
        result = check_bank_close(
            load_records(args.bank_statement), load_records(args.cash_book), balances,
            timing_rows=timing, date_format=date_fmt, source_problems=source_problems,
            previous_receipt=previous, voucher_rows=vouchers,
        )
        if result["bank_close_review"]["previous_close_verified"]:
            result["bank_close_review"]["previous_close_receipt"] = {
                "path": str(Path(args.previous_close).expanduser().resolve()), "sha256": previous_sha256,
                **({"case_dir": str(Path(args.previous_case_dir).expanduser().resolve())} if args.previous_case_dir else {}),
            }
        return {**result, "original_evidence_files": originals}
    if args.command == "bank-register":
        from checks.bank_register import check_bank_register

        _require_distinct_inputs(*args.bank_statements, args.owned_accounts, args.statement_controls)
        return check_bank_register(
            [row for path in args.bank_statements for row in load_records(path)], load_records(args.owned_accounts),
            load_records(args.statement_controls) if args.statement_controls else [],
            as_of=parse_date(args.as_of_date), positive_means=args.positive_means, date_format=date_fmt, transfer_days=args.transfer_days,
            supplied_files={Path(path).name for path in args.bank_statements},
        )
    if args.command == "cross-border-transfers":
        from checks.bank_register import check_cross_border_transfers

        _require_distinct_inputs(*args.bank_statements, args.owned_accounts, args.settlements)
        return check_cross_border_transfers(
            [row for path in args.bank_statements for row in load_records(path, include_input_identity=True)],
            load_records(args.owned_accounts, include_input_identity=True),
            load_records(args.settlements, include_input_identity=True),
            as_of=parse_date(args.as_of_date, fmt=date_fmt), positive_means=args.positive_means,
            date_format=date_fmt, transfer_days=args.transfer_days,
        )
    if args.command == "bank-review":
        from checks.bank_review import check_bank_review

        _require_distinct_inputs(args.cash_register, args.bill_lines, args.rates, args.renewals, args.invoice_summaries)
        document, receipt = _read_cash_register(args.cash_register, args.case_dir) if args.cash_register else (None, None)
        review = check_bank_review(
            document,
            load_records(args.bill_lines) if args.bill_lines else [],
            load_records(args.rates) if args.rates else [],
            load_records(args.renewals) if args.renewals else [],
            load_records(args.invoice_summaries) if args.invoice_summaries else [],
            review_date=parse_date(args.as_of_date) if args.as_of_date else None,
        )
        return {**review, "cash_register_source": receipt} if receipt is not None else review
    if args.command == "procurement":
        from checks.procurement import check_procurement_bids

        _require_distinct_inputs(args.bids, args.awards)
        return check_procurement_bids(
            load_records(args.bids), awards=load_records(args.awards) if args.awards else None, date_format=date_fmt,
        )
    if args.command == "operational-review":
        from checks.operational_intake import load_operational_packet
        from checks.operational_review import check_operational_review

        if args.evidence_packet:
            if not args.case_dir or args.operational_proof:
                raise FinDataError("Use --case-dir with --evidence-packet and include any proof inside the packet.")
            claims, proofs, limitations, sources = load_operational_packet(
                Path(args.evidence_packet).expanduser(), Path(args.case_dir).expanduser(), date_format=date_fmt,
            )
            as_of = parse_date(args.as_of_date, fmt=date_fmt)
            result = check_operational_review(claims, proofs, as_of=as_of, date_format=date_fmt, allow_empty=True)
            result["coverage_limitations"].extend(limitations)
            result["original_evidence_files"] = sources
            return result
        _require_distinct_inputs(args.reviews, args.operational_proof)
        return check_operational_review(
            load_records(args.reviews),
            load_records(args.operational_proof) if args.operational_proof else [],
            as_of=parse_date(args.as_of_date, fmt=date_fmt), date_format=date_fmt,
        )
    if args.command == "asset-continuity":
        from checks.asset_continuity import CONTINUITY_WINDOWS, check_asset_continuity, parse_continuity_window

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
        from checks.register import check_register_reconciliation

        _require_distinct_inputs(args.pos_events, args.bookings, args.settlements, args.return_evidence)
        return check_register_reconciliation(
            load_records(args.pos_events),
            bookings=load_records(args.bookings) if args.bookings else None,
            settlements=load_records(args.settlements) if args.settlements else None,
            return_evidence=load_records(args.return_evidence) if args.return_evidence else None,
            scope_start=parse_date(args.scope_start, "scope_start", fmt=date_fmt),
            as_of=parse_date(args.as_of_date, "as_of_date", fmt=date_fmt),
            lag_days=args.lag_days, tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=str(default_cur or ""), date_format=date_fmt,
        )
    if args.command == "duplicates":
        from checks.duplicates import check_duplicates

        duplicate_input: dict[str, str] = {}
        records = load_records(args.input, input_snapshot=duplicate_input)
        result = check_duplicates(
            records,
            date_window_days=args.date_window,
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            id_similarity_threshold=args.id_similarity,
            exclude_cash=not args.include_cash,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
        result["comparison_source"] = duplicate_input
        return result
    if args.command == "match":
        from checks.matching import check_invoice_payment_matching

        if not (args.invoices or args.payments):
            raise FinDataError("Supply --invoices, --payments, or both for invoice-to-payment matching.")
        rates = (
            [parse_decimal(x, "deduction_rate") for x in args.deduction_rates.split(",") if x.strip()]
            if args.deduction_rates.strip()
            else None
        )
        payment_input: dict[str, str] = {}
        result = check_invoice_payment_matching(
            load_records(args.invoices) if args.invoices else [],
            load_records(args.payments, input_snapshot=payment_input) if args.payments else [],
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            min_days_before_invoice=args.min_days_before,
            max_days_after_invoice=args.max_days_after,
            max_subset_candidates=args.max_subset_candidates,
            max_subset_size=args.max_subset_size,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
            deduction_rates=rates,
            deduction_tolerance=parse_decimal(args.deduction_tolerance, "deduction_tolerance"),
            as_of_date=args.as_of_date or None,
            jurisdiction=review_jurisdiction,
        )
        result["comparison_source"] = payment_input
        return result
    if args.command == "vendors":
        from checks.vendors import check_vendor_beneficiaries

        return check_vendor_beneficiaries(
            load_records(args.vendors),
            load_records(args.payments) if args.payments else [],
            vendor_changes=load_records(args.vendor_changes) if args.vendor_changes else None,
            employees=load_records(args.employees) if args.employees else None,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
            jurisdiction=review_jurisdiction,
        )
    if args.command == "completeness":
        from checks.completeness import check_completeness_and_controls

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
            coa_roles=_resolve_coa_roles(args, profile),
            approval_threshold=thresh,
            split_window_days=args.split_window_days,
            split_lower_ratio=parse_decimal(args.split_lower_ratio, "split_lower_ratio"),
            expected_start=args.expected_start or None,
            expected_end=args.expected_end or None,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
            jurisdiction=review_jurisdiction,
        )
    if args.command == "discrepancies":
        from checks.discrepancies import check_amount_qty_rate

        return check_amount_qty_rate(
            load_records(args.invoice_lines),
            invoices=load_records(args.invoices) if args.invoices else None,
            po_lines=load_records(args.po_lines) if args.po_lines else None,
            goods_receipts=load_records(args.goods_receipts) if args.goods_receipts else None,
            rate_cards=load_records(args.rate_cards) if args.rate_cards else None,
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            flag_underpricing=args.flag_underpricing,
            flag_underbilled_delivery=args.flag_underbilled_delivery,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "gst-itc":
        from checks.gst_reconcile import check_gst_itc_reconciliation, load_gstr2b_records

        if args.receipt_evidence:
            _require_distinct_inputs(args.books, args.gstr2b, args.receipt_evidence)
        return check_gst_itc_reconciliation(
            load_records(args.books),
            _require_statutory_country(load_gstr2b_records(args.gstr2b), args.gstr2b, "IN"),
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
        from checks.finance_ops import check_finance_ops_summary

        th = (profile.get("investigation_thresholds") or {}) if profile else {}
        cash_lim, cash_cur = _resolve_monetary_threshold(args.cash_daily_limit, profile, "cash_daily_limit")
        cash_receipt_lim, cash_receipt_cur = _resolve_monetary_threshold(args.cash_receipt_daily_limit, profile, "cash_receipt_daily_limit")

        raw_spike_pct = args.spike_pct
        if raw_spike_pct is None:
            raw_spike_pct = str(th.get("spend_spike_pct") or "30")

        spike_amt, spike_cur = _resolve_monetary_threshold(args.min_spike_amount, profile, "min_spike_amount")

        raw_conc_pct = args.concentration_alert_pct
        if (not raw_conc_pct) and th.get("concentration_alert_pct") not in (None, ""):
            raw_conc_pct = str(th["concentration_alert_pct"])
        conc_pct = parse_decimal(raw_conc_pct, "concentration_alert_pct") if raw_conc_pct else None

        overdue_days = args.overdue_alert_days
        if overdue_days is None:
            overdue_days = int(th.get("overdue_alert_days") or 60)

        return check_finance_ops_summary(
            load_records(args.input),
            review_expense_heads=args.review_expense_heads,
            expense_heads=load_records(args.expense_heads) if args.expense_heads else None,
            open_invoices=load_records(args.open_invoices) if args.open_invoices else None,
            as_of_date=args.as_of_date or None,
            spike_pct=parse_decimal(raw_spike_pct, "spike_pct"),
            min_spike_amount=spike_amt,
            cash_daily_limit=cash_lim,
            cash_receipt_daily_limit=cash_receipt_lim,
            min_spike_currency=spike_cur or (default_cur or None if spike_amt is not None else None),
            cash_daily_currency=cash_cur or (default_cur or None if cash_lim is not None else None),
            cash_receipt_currency=cash_receipt_cur or (default_cur or None if cash_receipt_lim is not None else None),
            overdue_alert_days=overdue_days,
            ageing_basis=args.ageing_basis,
            concentration_alert_pct=conc_pct,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
            jurisdiction=review_jurisdiction,
        )
    if args.command == "cfo-cashflow":
        from checks.bank_register import forecast_movements
        from checks.finance_ops import check_cfo_cashflow_forecast

        if not any((args.input, args.cash_register, args.open_invoices)):
            raise FinDataError(
                "Supply at least one input (--input, --cash-register or --open-invoices) for cfo-cashflow forecast."
            )
        register, forecast_receipt = _read_cash_register(args.cash_register, args.case_dir) if args.cash_register else (None, None)
        invoices = load_records(args.open_invoices) if args.open_invoices else None
        paid_invoices = load_records(args.paid_invoices) if args.paid_invoices else None
        history = forecast_movements(register) if register is not None else (load_records(args.input) if args.input else [])
        register_cutoff = forecast_cutoff = None
        if register is not None:
            review_scope = register["cash_register_review"]
            register_cutoff = parse_date(review_scope["as_of"])
            forecast_cutoff = register_cutoff
            if args.as_of_date:
                try:
                    forecast_cutoff = parse_date(args.as_of_date, fmt=date_fmt)
                except (FinDataError, ValueError):
                    forecast_cutoff = parse_date(args.as_of_date)
            if forecast_cutoff < register_cutoff:
                raise FinDataError("Rebuild the cash register at the older forecast cutoff so later transfer legs cannot alter that date's history.")
            if any(str(row.get("entity_id") or "").strip() not in {"", review_scope["entity_id"]} for row in [*(invoices or []), *(paid_invoices or [])]):
                raise FinDataError("Use forecast open items for the same entity as the cash register.")
            history = [{**row, "date": parse_date(row["date"]).strftime(date_fmt)} for row in history]
        raw_cash_bal = args.cash_balance
        raw_cash_bal_date = args.cash_balance_date
        opening_cash_from_register = False
        if register is not None and not raw_cash_bal and not raw_cash_bal_date:
            register_summary = register["cash_register_review"]
            balances = register_summary["bank_closing_by_currency"]
            chosen_currency = default_cur or (next(iter(balances)) if len(balances) == 1 else None)
            if (chosen_currency in balances and forecast_cutoff == register_cutoff
                    and register_summary.get("verified_statements") and not register["coverage_limitations"]):
                raw_cash_bal, raw_cash_bal_date = f"{chosen_currency} {balances[chosen_currency]}", register_summary["as_of"]
                opening_cash_from_register = True
        if (not raw_cash_bal) and profile and profile.get("cash_balance") not in (None, ""):
            raw_cash_bal = str(profile["cash_balance"])
        raw_buf = args.min_cash_buffer
        if raw_buf == "" and profile and profile.get("min_cash_buffer") not in (None, ""):
            raw_buf = str(profile["min_cash_buffer"])
        result = check_cfo_cashflow_forecast(
            history,
            open_invoices=invoices,
            paid_invoices=paid_invoices,
            cash_balance=raw_cash_bal or None,
            cash_balance_date=raw_cash_bal_date or None,
            as_of_date=args.as_of_date or (register["cash_register_review"]["as_of"] if register is not None else None),
            horizon_weeks=args.horizon_weeks,
            min_runway_weeks=parse_decimal(args.min_runway_weeks, "min_runway_weeks"),
            min_cash_buffer=raw_buf or "0",
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
        if register is not None:
            result["coverage_limitations"].extend(register["coverage_limitations"])
            if parse_date(result["parameters"]["as_of_date"]) > parse_date(register["cash_register_review"]["as_of"]):
                result["coverage_limitations"].append({"kind": "cash_register_forecast_history_gap",
                                                       "detail": "Get the posted bank movements through the forecast as-of date."})
            result["input_summary"]["cash_history_basis"] = "Bank-account postings after removing proved internal bank transfers. Bank payments to cards remain cash outflows."
            result["input_summary"]["cash_history_status"] = "provisional" if result["coverage_limitations"] else "checked"
            if opening_cash_from_register and args.case_dir:
                result["input_summary"]["opening_cash_basis"] = "case_bank_register"
                opening_unit = result["parameters"]["opening_cash_currency"]
                accounts = register["cash_register_review"].get("bank_accounts_by_currency") or {}
                result["input_summary"]["opening_cash_bank_accounts"] = accounts.get(opening_unit, [])
            result["cash_register_source"] = forecast_receipt
        return result
    if args.command == "custom-rules":
        from checks.finance_ops import check_declarative_rules

        recipe_path = _resolve_recipe_path(args.recipe, getattr(args, "profile_dir", ""))
        return check_declarative_rules(
            load_records(args.input),
            load_json_object(recipe_path),
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "forensics":
        from checks.forensics import check_forensic_red_flags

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
            coa_roles=_resolve_coa_roles(args, profile),
            min_round_amount=parse_decimal(args.min_round_amount, "min_round_amount") if args.min_round_amount is not None else None,
            large_amount=parse_decimal(args.large_amount, "large_amount") if args.large_amount is not None else None,
            weekend_min_total=parse_decimal(args.weekend_min_total, "weekend_min_total") if args.weekend_min_total is not None else None,
            round_trip_window_days=rt_days,
            benford_min_sample_size=benford_n,
            rsf_threshold=rsf_th,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
            jurisdiction=review_jurisdiction,
        )
    if args.command == "controller":
        from checks.controller import check_controller_audit

        if not any((args.trial_balance, args.pnl, args.balance_sheet)):
            raise FinDataError(
                "Supply at least one input (--trial-balance, --pnl, or --balance-sheet) for controller check."
            )
        flux_min_amount, flux_min_currency = _resolve_monetary_threshold(args.flux_min_amount, profile, "flux_min_amount")
        return check_controller_audit(
            load_records(args.trial_balance) if args.trial_balance else [],
            prior_trial_balance=load_records(args.prior_trial_balance) if args.prior_trial_balance else None,
            pnl_rows=load_records(args.pnl) if args.pnl else None,
            balance_sheet_rows=load_records(args.balance_sheet) if args.balance_sheet else None,
            coa_roles=_resolve_coa_roles(args, profile),
            bank_closing_cash=parse_decimal(args.bank_closing_cash, "bank_closing_cash") if args.bank_closing_cash else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            flux_pct=_resolve_threshold(args.flux_pct, profile, "flux_pct", "25"),
            flux_min_amount=flux_min_amount,
            flux_min_currency=flux_min_currency,
            capex_jump_pct=_resolve_threshold(args.capex_jump_pct, profile, "capex_jump_pct", "30"),
            suspense_min_amount=parse_decimal(args.suspense_min_amount, "suspense_min_amount"),
            default_currency=str(default_cur or ""),
        )
    if args.command == "invoice-forensics":
        from checks.invoice_forensics import check_invoice_forensics

        return check_invoice_forensics(
            invoices=load_records(args.invoices) if args.invoices else None,
            doc_paths=_invoice_doc_paths(args),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            mod_delay_days=args.mod_delay_days,
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "payroll":
        from checks.payroll import check_payroll_reconciliation

        _require_distinct_inputs(args.payroll_register, args.bank_payments)
        if args.payroll_register and args.bank_payments and sha256_file(Path(args.payroll_register).expanduser()) == sha256_file(Path(args.bank_payments).expanduser()):
            raise FinDataError("The bank export is a copy of the payroll register. Supply separate payout records.")
        mom_min_amount, mom_min_currency = _resolve_monetary_threshold(args.mom_min_amount, profile, "mom_min_amount")
        return check_payroll_reconciliation(
            load_records(args.payroll_register) if args.payroll_register else [],
            bank_payments=load_records(args.bank_payments) if args.bank_payments else None,
            prior_payroll=load_records(args.prior_payroll) if args.prior_payroll else None,
            statutory_challans=load_records(args.challans) if args.challans else None,
            fnf_settlements=load_records(args.fnf) if args.fnf else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            mom_spike_pct=_resolve_threshold(args.mom_spike_pct, profile, "mom_spike_pct", "25"),
            mom_min_amount=mom_min_amount,
            mom_min_currency=mom_min_currency,
            default_currency=str(default_cur or ""),
            jurisdiction=review_jurisdiction,
        )
    if args.command == "india-payroll":
        from checks.india_payroll import check_india_payroll

        return check_india_payroll(
            load_records(args.payroll_register), period=args.period,
            tolerance=parse_decimal(args.tolerance, "tolerance"), default_currency=str(default_cur or "INR"),
        )
    if args.command == "tax-crossfile":
        from checks.tax_crossfile import check_tax_crossfile_reconciliation

        return check_tax_crossfile_reconciliation(
            sales_register=load_records(args.sales_register) if args.sales_register else None,
            gstr1_rows=load_records(args.gstr1) if args.gstr1 else None,
            gstr3b_rows=load_records(args.gstr3b) if args.gstr3b else None,
            books_tds=load_records(args.books_tds) if args.books_tds else None,
            portal_26as_rows=load_records(args.portal_26as) if args.portal_26as else None,
            tds_challans=load_records(args.tds_challans) if args.tds_challans else None,
            einvoice_applicable={"yes": True, "no": False}.get(args.einvoice),
            highest_yearly_turnover=parse_decimal(args.highest_yearly_turnover, "highest_yearly_turnover") if args.highest_yearly_turnover else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "ar-close":
        from checks.ar_close import check_ar_close_controls

        return check_ar_close_controls(
            ar_receipts=load_records(args.ar_receipts) if args.ar_receipts else None,
            ar_credit_notes=load_records(args.ar_credit_notes) if args.ar_credit_notes else None,
            ar_invoices=load_records(args.ar_invoices) if args.ar_invoices else None,
            journals=load_records(args.journals) if args.journals else None,
            fixed_assets=load_records(args.fixed_assets) if args.fixed_assets else None,
            coa_roles=_resolve_coa_roles(args, profile),
            approval_threshold=parse_decimal(args.approval_threshold, "approval_threshold") if args.approval_threshold else None,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "fpa-audit":
        from checks.fpa_marketplace import check_fpa_and_marketplace

        if args.require_paired_budget:
            if not args.budget or not args.actual:
                raise FinDataError("Supply both the scoped budget and the actuals for a paired comparison.")
            _require_distinct_inputs(args.budget, args.actual)
        return check_fpa_and_marketplace(
            budget=load_records(args.budget) if args.budget else None,
            actual=load_records(args.actual) if args.actual else None,
            contracts=load_records(args.contracts) if args.contracts else None,
            marketplace_orders=load_records(args.orders) if args.orders else None,
            marketplace_settlements=load_records(args.settlements) if args.settlements else None,
            as_of_date=args.as_of_date or None,
            variance_pct=_resolve_threshold(args.variance_pct, profile, "variance_pct", "15"),
            min_variance_amount=_owner_variance_limit(args.min_variance_amount, profile),
            require_paired_budget=args.require_paired_budget,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "collections-close":
        from checks.collections import check_customer_collections

        if not args.scope_json:
            raise FinDataError("Confirm the entity, period, jurisdiction and currency for customer collections using --scope-json.")
        _require_distinct_inputs(args.ar_invoices, args.ar_receipts, args.receipt_allocations, args.bank_credits)
        return check_customer_collections(
            load_records(args.ar_invoices, include_input_identity=True), load_records(args.ar_receipts, include_input_identity=True),
            load_records(args.receipt_allocations, include_input_identity=True), load_records(args.bank_credits, include_input_identity=True),
            default_currency=str(default_cur or ""), jurisdiction=review_jurisdiction, as_of_date=args.as_of_date, date_format=date_fmt,
        )
    if args.command == "working-capital":
        from checks.working_capital import check_working_capital

        if not args.scope_json:
            raise FinDataError("Confirm the entity, currency, jurisdiction and month for working-capital review using --scope-json.")
        config = load_json_object(args.scope_json)
        _require_distinct_inputs(args.working_capital, args.prior_working_capital, args.ar_ageing)
        return check_working_capital(
            load_records(args.working_capital), load_records(args.prior_working_capital) if args.prior_working_capital else [],
            load_records(args.ar_ageing) if args.ar_ageing else [], period=config["period"], prior_period=config.get("prior_period"),
            currency=str(default_cur or ""),
        )
    if args.command == "dashboard-review":
        from checks.dashboard_review import check_dashboard_review

        if not args.scope_json:
            raise FinDataError("Confirm the review scope for dashboard metrics using --scope-json.")
        _require_distinct_inputs(args.reported_metrics, args.metric_controls)
        return check_dashboard_review(load_records(args.reported_metrics, include_input_identity=True),
                                      load_records(args.metric_controls, include_input_identity=True))
    if args.command == "profitability":
        from checks.profitability import check_profitability

        if not args.scope_json:
            raise FinDataError("Confirm entity, period, jurisdiction and currency for profitability using --scope-json.")
        _require_distinct_inputs(args.profitability_entries, args.profitability_controls, args.shared_allocations)
        return check_profitability(
            load_records(args.profitability_entries, include_input_identity=True),
            load_records(args.profitability_controls, include_input_identity=True),
            load_records(args.shared_allocations) if args.shared_allocations else [], currency=str(default_cur or ""),
        )
    if args.command == "statutory-audit":
        from checks.statutory_caro import check_statutory_caro_audit

        _require_distinct_inputs(args.transactions, args.relationship_register, args.rpt_approvals)
        return check_statutory_caro_audit(
            transactions=load_records(args.transactions) if args.transactions else None,
            relationships=load_records(args.relationship_register) if args.relationship_register else None,
            rpt_approvals=load_records(args.rpt_approvals) if args.rpt_approvals else None,
            msme_payables=load_records(args.msme_payables) if args.msme_payables else None,
            dp_inputs=load_records(args.dp_inputs) if args.dp_inputs else None,
            as_of_date=args.as_of_date or None,
            rpt_rate_dev_pct=_resolve_threshold(args.rpt_rate_dev_pct, profile, "rpt_rate_dev_pct", "15"),
            rbi_bank_rate_pct=_stated_threshold(args.rbi_bank_rate_pct, profile, "rbi_bank_rate_pct"),
            dp_margin_pct=_resolve_threshold(args.dp_margin_pct, profile, "dp_margin_pct", "25"),
            dp_stock_margin_pct=_stated_threshold(args.dp_stock_margin_pct, profile, "dp_stock_margin_pct"),
            dp_debtor_margin_pct=_stated_threshold(args.dp_debtor_margin_pct, profile, "dp_debtor_margin_pct"),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=str(default_cur or ""),
            date_format=date_fmt,
        )
    if args.command == "treasury-audit":
        from checks.treasury_inventory import check_treasury_and_inventory

        return check_treasury_and_inventory(
            brs_items=load_records(args.brs_items) if args.brs_items else None,
            fx_open_items=load_records(args.fx_open_items) if args.fx_open_items else None,
            inventory_items=load_records(args.inventory) if args.inventory else None,
            card_txns=load_records(args.card_txns) if args.card_txns else None,
            reimbursements=load_records(args.reimbursements) if args.reimbursements else None,
            petty_cash=load_records(args.petty_cash) if args.petty_cash else None,
            bank_charges=load_records(args.bank_charges) if args.bank_charges else None,
            expense_samples=args.expense_samples,
            as_of_date=args.as_of_date or None,
            home_currency=str(default_cur or ""),
            stale_cheque_days=args.stale_cheque_days,
            stale_deposit_days=args.stale_deposit_days,
            slow_inventory_days=args.slow_inventory_days,
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            date_format=date_fmt,
        )
    if args.command == "check-delta":
        from checks.delta_watch import check_delta_watchlist

        wcols = [c.strip() for c in args.watch_cols.split(",") if c.strip()] if args.watch_cols else None
        return check_delta_watchlist(
            load_records(args.current),
            load_records(args.prior),
            key_col=args.key_col,
            watch_cols=wcols,
        )
    if args.command == "uk-audit":
        from checks.uk_statutory import check_uk_statutory_audit

        return check_uk_statutory_audit(
            vat_books=load_records(args.vat_books) if args.vat_books else None,
            vat_return=load_records(args.vat_return) if args.vat_return else None,
            payroll_register=load_records(args.payroll_register) if args.payroll_register else None,
            rti_remittances=load_records(args.rti_remittances) if args.rti_remittances else None,
            dormant_entities=load_records(args.dormant_entities) if args.dormant_entities else None,
            revenue=load_records(args.revenue) if args.revenue else None,
            tax_summary=load_records(args.tax_summary) if args.tax_summary else None,
            default_currency=default_cur or "GBP",
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            date_format=date_fmt,
        )
    if args.command == "uae-audit":
        from checks.uae_statutory import check_uae_statutory_audit

        return check_uae_statutory_audit(
            vat_books=load_records(args.vat_books) if args.vat_books else None,
            vat_return=load_records(args.vat_return) if args.vat_return else None,
            tax_summary=load_records(args.tax_summary) if args.tax_summary else None,
            payroll_register=load_records(args.payroll_register) if args.payroll_register else None,
            wps_transfers=load_records(args.wps_transfers) if args.wps_transfers else None,
            revenue=load_records(args.revenue) if args.revenue else None,
            default_currency=default_cur or "AED",
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            date_format=date_fmt,
        )
    if args.command == "us-audit":
        from checks.us_statutory import check_us_statutory_audit

        _require_distinct_inputs(args.vendors, args.vendor_payments)
        _require_distinct_inputs(args.sales_tax_books, args.sales_tax_returns)
        _require_distinct_inputs(args.payroll_register, args.form_941_payments, args.form_941_returns)
        return check_us_statutory_audit(
            vendors=load_records(args.vendors) if args.vendors else None,
            vendor_payments=load_records(args.vendor_payments) if args.vendor_payments else None,
            sales_tax_books=load_records(args.sales_tax_books) if args.sales_tax_books else None,
            sales_tax_returns=load_records(args.sales_tax_returns) if args.sales_tax_returns else None,
            payroll_register=load_records(args.payroll_register) if args.payroll_register else None,
            form_941_payments=load_records(args.form_941_payments) if args.form_941_payments else None,
            form_941_returns=load_records(args.form_941_returns) if args.form_941_returns else None,
            tax_summary=load_records(args.tax_summary) if args.tax_summary else None,
            mileage=load_records(args.mileage) if args.mileage else None,
            default_currency=default_cur or "USD",
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            date_format=date_fmt,
        )
    if getattr(args, "discovery_jurisdiction", None):
        return _discover_country_inputs(args.input, jurisdiction=args.discovery_jurisdiction, focus=args.focus)
    if args.command == "jurisdiction-plan":
        sample_rows: list[dict[str, Any]] = []
        for path in args.input or []:
            sample_rows.extend(load_records(path))
        return resolve_active_jurisdictions(
            profile=profile,
            explicit=args.jurisdictions,
            records=sample_rows,
        )
    if args.command == "process-gaps":
        from checks.process_gaps import check_process_gaps

        return check_process_gaps(
            payments=load_records(args.payments) if args.payments else None,
            invoices=load_records(args.invoices) if args.invoices else None,
            purchase_orders=load_records(args.purchase_orders) if args.purchase_orders else None,
            receipts=load_records(args.receipts) if args.receipts else None,
            approvals=load_records(args.approvals) if args.approvals else None,
            approval_evidence=load_records(args.approval_evidence) if args.approval_evidence else None,
            compensating_controls=load_records(args.compensating_controls) if args.compensating_controls else None,
            approval_threshold=args.approval_threshold or None,
            default_currency=str(default_cur or ""),
        )
    raise ValueError(f"Unsupported command: {args.command}")


_ROW_SCOPED_CHECKS = frozenset({
    "bank-activity", "bank-patterns", "duplicates", "match", "vendors", "completeness", "discrepancies",
    "procurement", "operational-review", "asset-continuity", "register", "spend-summary", "cfo-cashflow", "custom-rules",
    "forensics", "controller", "invoice-forensics", "payroll", "india-payroll", "ar-close", "fpa-audit", "tax-crossfile", "statutory-audit",
    "treasury-audit", "check-delta", "process-gaps", "collections-close", "profitability", "dashboard-review", "working-capital",
    "uk-audit", "uae-audit", "us-audit",
})
_CHECK_JURISDICTIONS = {
    "uk-audit": "UK", "uae-audit": "AE", "us-audit": "US", "gst-itc": "IN", "tax-crossfile": "IN", "statutory-audit": "IN",
    "india-payroll": "IN",
}
_PRIOR_SCOPE_INPUTS = {"controller": "prior_trial_balance", "payroll": "prior_payroll", "check-delta": "prior",
                       "working-capital": "prior_working_capital"}
_HISTORY_SCOPE_CHECKS = frozenset({"spend-summary", "cfo-cashflow", "duplicates"})
# The files a check is about. The first group with a file supplied is what is under review, and any other file only supports it.
# A check that is not listed needs rows from every file that is supplied.
_MAIN_INPUTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "match": (("payments",), ("invoices",)),
    "vendors": (("vendors", "payments"),),
    "process-gaps": (("payments",), ("invoices",)),
    "completeness": (("invoices", "payments"), ("purchase_orders",), ("goods_receipts",)),
    "discrepancies": (("invoice_lines",),),
    "payroll": (("payroll_register", "bank_payments"), ("fnf",)),
    "tax-crossfile": (("sales_register", "gstr1", "gstr3b", "books_tds"), ("portal_26as", "tds_challans")),
    "ar-close": (("ar_receipts",), ("ar_credit_notes",), ("ar_invoices",), ("journals", "fixed_assets")),
    "forensics": (("payments",), ("journals",), ("vendors", "employees"), ("inflows",)),
    "statutory-audit": (("transactions", "msme_payables", "dp_inputs"),),
    "spend-summary": (("input",),),
    "cfo-cashflow": (("input", "open_invoices"),),
    "register": (("pos_events",),),
    "bank-patterns": (("bank_statements",),),
    "uk-audit": (("vat_books", "vat_return", "payroll_register", "dormant_entities", "revenue", "tax_summary"), ("rti_remittances",)),
    "uae-audit": (("vat_books", "vat_return", "payroll_register", "revenue", "tax_summary"), ("wps_transfers",)),
}
# Supporting records that are often dated before the transaction they support. Later months never count as earlier evidence.
_EARLIER_MONTH_INPUTS: dict[str, set[str]] = {
    "match": {"invoices", "payments"},
    "vendors": {"vendor_changes"},
    "process-gaps": {"invoices", "purchase_orders", "receipts", "approvals", "approval_evidence", "compensating_controls"},
    "completeness": {"purchase_orders", "goods_receipts"},
    "ar-close": {"ar_invoices"},
    "cfo-cashflow": {"paid_invoices"},
}
_MONTH = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")


class _ScopeInputMissing(Exception):
    """A supplied input has no records in the requested comparison scope."""


class _SupportingInputUnused(Exception):
    """An optional file has no rows that this review can use."""

    def __init__(self, source: Path, gap: dict[str, Any], counts: dict[str, Any]) -> None:
        super().__init__(gap["detail"])
        self.source, self.gap, self.counts = source, gap, counts


def _is_earlier_month(row: dict[str, Any], scope: dict[str, str]) -> bool:
    """The same company, country and currency, in one stated month before the month under review."""
    if review_scope_match(row, {field: value for field, value in scope.items() if field != "period"}) != "included":
        return False
    try:
        periods = recorded_scope_values(row, "period")
    except ValueError:
        return False
    return len(periods) == 1 and all(_MONTH.fullmatch(period) and period < scope["period"] for period in periods)


def _row_key(row: dict[str, Any]) -> tuple[str, str]:
    cite = make_citation(row)
    return str(cite["file"]), str(cite["row"])


def _document_key(row: dict[str, Any]) -> tuple[str, str]:
    return vendor_key(row), normalize_id(first_supplied(row, "payment_id", "invoice_no", "invoice_id") or _row_key(row))


def _keep_to_the_month(result: dict[str, Any], earlier: set[tuple[str, str]], month: set[tuple[str, str]], period: str) -> None:
    """Leave out findings whose every record is from an earlier month. Those records were read only to explain this month."""
    older = earlier - month
    for field in ("findings", "lookalikes_filtered"):
        result[field] = [item for item in result[field] if not (cites := item.get("citations") or [])
                         or any((str(cite.get("file")), str(cite.get("row"))) not in older for cite in cites)]
    result["earlier_months"] = {"rows": len(older), "note": (
        f"Records from months before {period} were read only to explain that month. "
        "Findings about earlier months alone are left out. Row and match totals include those records.")}
    if "join_diagnostics" in result:
        from checks.matching import _PAYMENT_LINK_EVIDENCE

        reasons = Counter(finding["join_issue"] for finding in result["findings"] if finding.get("join_issue"))
        result["input_summary"]["unmatched_payments"] = sum(reasons.values())
        result["join_diagnostics"]["unresolved_payment_rows_by_reason"] = dict(sorted(reasons.items()))
        result["coverage_limitations"] = [gap for gap in result["coverage_limitations"] if gap["kind"] not in _PAYMENT_LINK_EVIDENCE] + [
            {"kind": reason, "detail": f"{count} payment row(s) could not be reconciled. {_PAYMENT_LINK_EVIDENCE[reason]}"}
            for reason, count in sorted(reasons.items())]


def _run_scoped_command(args: argparse.Namespace) -> dict[str, Any]:
    scope_config = load_json_object(args.scope_json)
    prior_period = scope_config.pop("prior_period", None)
    history_periods = scope_config.pop("history_periods", None)
    scope = normalize_review_scope(scope_config)
    if (
        args.command not in _ROW_SCOPED_CHECKS
        or (args.command == "operational-review" and args.evidence_packet)
        or (args.command == "cfo-cashflow" and args.cash_register)
    ):
        raise FinDataError("For this workflow, prepare and register its scope-specific inputs before running the check.")
    country = _CHECK_JURISDICTIONS.get(args.command)
    if (country and country != scope["jurisdiction"]) or (
        args.command == "payroll" and args.challans and scope["jurisdiction"] != "IN"
    ):
        raise FinDataError("This statutory check or input does not apply to the selected jurisdiction.")
    if args.default_currency and args.default_currency.strip().upper() != scope["currency"]:
        raise FinDataError("Default currency must agree with the review scope currency.")
    if getattr(args, "review_jurisdiction", None) not in {None, scope["jurisdiction"]}:
        raise FinDataError("The declared jurisdiction must agree with the review scope.")
    args = argparse.Namespace(**{**vars(args), "default_currency": scope["currency"], "review_jurisdiction": scope["jurisdiction"]})
    prior_path = getattr(args, _PRIOR_SCOPE_INPUTS.get(args.command, ""), None)
    prior_scope = None
    if prior_path or prior_period is not None:
        prior_scope = normalize_review_scope({**scope, "period": prior_period})
        if not prior_path or prior_scope == scope:
            raise FinDataError("Provide a prior input and a distinct prior_period together for a scoped comparison.")
        resolved_prior = Path(prior_path).expanduser().resolve()
        if _collect_input_paths(args).count(str(resolved_prior)) > 1:
            raise FinDataError("Prepare separate current and prior inputs before comparing the periods.")
    else:
        resolved_prior = None

    history_scopes: list[dict[str, str]] = []
    history_source = None
    if history_periods is not None:
        if not isinstance(history_periods, list) or not history_periods:
            raise FinDataError("Provide a nonempty history_periods list with the transaction history input.")
        if args.command == "bank-patterns":
            if len(args.bank_statements) != 1 or any(
                not isinstance(p, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", p) or p >= scope["period"]
                for p in history_periods
            ):
                raise FinDataError("Use one combined statement and earlier calendar months for bank pattern history.")
            if parse_date(args.as_of_date).isoformat()[:7] != scope["period"]:
                raise FinDataError("Use a bank review date within the current month.")
            args.comparison_month = scope["period"]
            history_input = args.bank_statements[0]
        elif args.command in _HISTORY_SCOPE_CHECKS and args.input:
            history_input = args.input
        else:
            raise FinDataError("History periods require a transaction history input for bank patterns, spend or cash forecasting.")
        history_source = Path(history_input).expanduser().resolve()
        if _collect_input_paths(args).count(str(history_source)) != 1:
            raise FinDataError("Provide a separate transaction history file for the multi-period review.")
        history_scopes = [
            normalize_review_scope({**scope, "period": period}) for period in history_periods
        ]
        if len({entry["period"] for entry in history_scopes}) != len(history_scopes) or scope in history_scopes:
            raise FinDataError("List each historical period once. The current period is included automatically.")

    if args.command == "india-payroll" and not args.period:
        args.period = scope["period"]

    attributes: dict[Path, set[str]] = defaultdict(set)
    supplied: list[str] = []
    _collect_input_paths(args, supplied)
    for attribute in supplied:
        value = getattr(args, attribute)
        for item in value if isinstance(value, (list, tuple)) else [value]:
            attributes[Path(item).expanduser().resolve()].add(attribute)
    main = next((set(group) for group in _MAIN_INPUTS.get(args.command, ()) if set(group) & set(supplied)), set(supplied))
    may_be_earlier = _EARLIER_MONTH_INPUTS.get(args.command, set())

    input_coverage: list[dict[str, Any]] = []
    limitations: list[dict[str, Any]] = []
    unused: list[_SupportingInputUnused] = []
    earlier_rows: set[tuple[str, str]] = set()
    month_rows: set[tuple[str, str]] = set()

    def load_scoped(path: str | Path, **kwargs: Any) -> list[dict[str, Any]]:
        records = load_records(path, **kwargs)
        source = Path(path).expanduser().resolve()
        wanted = prior_scope if source == resolved_prior and prior_scope else scope
        allowed = [wanted, *history_scopes] if source == history_source else [wanted]
        counts = dict.fromkeys(("included", "outside_scope", "scope_unverified"), 0)
        used_as = attributes[source]
        supporting = bool(used_as) and not used_as & main
        # In a match the payments under review are also read for earlier months, so a bill they already settled is not used twice.
        reads_earlier = used_as and used_as <= may_be_earlier and (supporting or args.command == "match")
        selected: list[dict[str, Any]] = []
        older: list[dict[str, Any]] = []
        covered_periods: set[str] = set()
        unknown: list[dict[str, Any]] = []
        for row in records:
            if reads_earlier and _is_earlier_month(row, scope):
                older.append(row)
                counts["outside_scope"] += 1
                continue
            matches = {entry["period"]: review_scope_match(row, entry) for entry in allowed}
            included_periods = {period for period, state in matches.items() if state == "included"}
            state = "included" if included_periods else ("scope_unverified" if "scope_unverified" in matches.values() else "outside_scope")
            counts[state] += 1
            if state == "included":
                if args.command == "bank-patterns" and source == history_source:
                    posted = parse_date(row.get("date"), fmt=args.date_format).isoformat()
                    if posted[:7] not in included_periods:
                        raise _ScopeInputMissing("Confirm that bank posting dates match the supplied periods.")
                (older if args.command == "duplicates" and scope["period"] not in included_periods else selected).append(row)
                covered_periods.update(included_periods)
            elif state == "scope_unverified" and len(unknown) < 5:
                unknown.append(make_citation(row))
        if older and args.command == "match":
            # The same number in both months is one document. This month's copy counts.
            held = {_document_key(row) for row in selected}
            older = [row for row in older if _document_key(row) not in held]
        using_history = source == history_source
        coverage = {"file": str(source), "period": wanted["period"], **counts}
        if supporting and not selected and not older:
            reason = (f"Its {counts['outside_scope']} row(s) are for other months or another company." if counts["outside_scope"] else
                      f"Its {counts['scope_unverified']} row(s) do not all state the company, country, currency and month." if records else "It is empty.")
            raise _SupportingInputUnused(source, {
                "kind": "supporting_file_not_used", "file": source.name, "used_for": sorted(used_as), "citations": unknown,
                "detail": f"{source.name} has no usable rows for {wanted['period']}, so what it supports was not checked. {reason}",
            }, coverage)
        earlier_rows.update(map(_row_key, older))
        month_rows.update(map(_row_key, selected))
        input_coverage.append({
            **coverage, **({"earlier_months": len(older)} if older else {}),
            **({"history_periods": [entry["period"] for entry in history_scopes]} if using_history else {}),
        })
        if using_history:
            if args.command == "bank-patterns" and scope["period"] not in covered_periods:
                raise _ScopeInputMissing("Supply current-period bank rows alongside the history.")
            missing_periods = sorted({entry["period"] for entry in history_scopes} - covered_periods)
            if missing_periods:
                limitations.append({"kind": "check_history_scope_missing",
                                    "detail": f"{source.name} has no usable history for {', '.join(missing_periods)}.",
                                    "periods": missing_periods})
        if counts["scope_unverified"]:
            limitations.append({
                "kind": "check_input_scope_unverified",
                "detail": f"{source.name} has {counts['scope_unverified']} row(s) with missing or conflicting scope. Confirm the original scope fields.",
                "citations": unknown,
            })
        if not selected and not (supporting and older):
            raise _ScopeInputMissing(f"{source.name} has no usable rows in the selected scope for {wanted['period']}.")
        return [*older, *selected]

    try:
        while True:
            try:
                result = _run_command(args, load_records=load_scoped)
                break
            except _SupportingInputUnused as exc:
                if args.command == "match":  # Payments cannot be matched with no bills at all.
                    raise _ScopeInputMissing(str(exc)) from exc
                # Run again as if the file had not been supplied. Its gap is stated below.
                unused.append(exc)
                for attribute in attributes[exc.source]:
                    setattr(args, attribute, "")
                input_coverage.clear()
                limitations.clear()
        state = "checked"
    except _ScopeInputMissing as exc:
        result = make_check_result(check_name=args.command, parameters={}, input_summary={}, findings=[],
                                   lookalikes_filtered=[], coverage_limitations=[], untrusted_text_warnings=[])
        limitations.append({"kind": "check_scope_blocked", "detail": str(exc)})
        state = "blocked"
    if earlier_rows:
        _keep_to_the_month(result, earlier_rows, month_rows, scope["period"])
    result["parameters"]["review_scope"] = scope
    if not limitations and args.command == "payroll" and args.payroll_register:
        result["parameters"]["register_sha256"] = sha256_file(Path(args.payroll_register).expanduser())
    if limitations and args.command == "fpa-audit" and args.require_paired_budget:
        result["findings"] = [finding for finding in result["findings"] if finding["kind"] != "bva_variance_outlier"]
    if limitations and (working := result.get("working_capital")):
        result["working_capital"] = {"status": "evidence_needed", "currency": working["currency"], "basis": working["basis"],
                                     "rank_collections_review": False}
    if limitations and (profitability := result.get("profitability")):
        profitability["status"] = "evidence_needed"
        profitability["company_operating_profit"] = None
        profitability["allocation_basis"] = None
        for gap in result["coverage_limitations"]:
            gap.pop("allocation_basis", None)
        for line in profitability["lines"]:
            for metric in ("gross_profit", "direct_contribution", "allocated_shared_cost", "operating_profit", "operating_margin_pct"):
                line[metric] = None
            line["loss_making"] = False
    if prior_scope and resolved_prior not in {exc.source for exc in unused}:
        result["parameters"]["prior_period"] = prior_scope["period"]
    if history_scopes:
        result["parameters"]["history_periods"] = [entry["period"] for entry in history_scopes]
    result["review_scope"] = scope
    result["scope_state"] = state
    result["scope_inputs"] = input_coverage + [{**exc.counts, "used": False} for exc in unused]
    for finding in result["findings"]:
        finding["review_scope"] = scope
    result["coverage_limitations"].extend({**limitation, "review_scope": scope} for limitation in [*limitations, *(exc.gap for exc in unused)])
    return result


def _discover_country_inputs(paths: list[str], *, jurisdiction: str, focus: str) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []

    def read_inputs() -> Iterator[dict[str, Any]]:
        loaded: set[tuple[int, int]] = set()
        for value in paths:
            path = Path(value).expanduser()
            try:
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino)
                if identity in loaded:
                    continue
                records = load_records(path, include_input_identity=True)
            except (OSError, ValueError, csv.Error):
                sources.append({"file": str(path), "status": "could_not_read"})
                continue
            loaded.add(identity)
            sources.append({"file": str(path), "status": "inventoried", "row_count": len(records)})
            yield from records
            del records

    plan = build_country_discovery_plan(read_inputs(), jurisdiction=jurisdiction, focus=focus)
    plan["inputs"] = sources
    if any(source["status"] == "could_not_read" for source in sources):
        plan["coverage_limitations"].append(
            "Some exports could not be read. Check their format or map the originals before relying on coverage."
        )
    return plan


def _invoice_doc_paths(args: argparse.Namespace) -> list[str | Path]:
    paths: list[str | Path] = [Path(p).expanduser().resolve() for p in (args.doc_files or [])]
    if args.doc_dir:
        directory = Path(args.doc_dir).expanduser().resolve()
        if not directory.is_dir():
            raise FinDataError(f"--doc-dir is not a directory: {directory}")
        paths.extend(sorted(path.resolve() for path in directory.iterdir() if path.is_file()))
    return list(dict.fromkeys(paths))


def _read_cash_register(path: str, case_dir: str) -> tuple[dict[str, Any], dict[str, str]]:
    return read_check_receipt(path, case_dir, "bank-register")


def _previous_bank_close(path: str, case_dir: str, previous_case_dir: str = "") -> tuple[dict[str, Any] | None, str]:
    if previous_case_dir and not (path and case_dir):
        raise FinDataError("Supply the preceding receipt and the current case when using --previous-case-dir.")
    if not path:
        return None, ""
    receipt = Path(path).expanduser().resolve()
    source_case = resolve_prior_finance_case(case_dir, previous_case_dir, receipt) if previous_case_dir else Path(case_dir).expanduser()
    if not receipt.is_file():
        return {}, ""
    raw = receipt.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if case_dir:
        journal = _read_jsonl(source_case / "investigation-log.jsonl")
        if not any(run.get("out_file") == str(receipt) and run.get("out_sha256") == digest
                   for run in latest_bank_close_runs(journal)):
            return {}, ""
    try:
        parsed = json.loads(raw)
    except (UnicodeError, ValueError):
        return {}, ""
    return (parsed, digest) if isinstance(parsed, dict) else ({}, "")


def _bank_close_evidence(
    case_dir: str, balances: list[dict[str, Any]], timing: list[dict[str, Any]],
    vouchers: list[dict[str, Any]] | None, voucher_path: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    if not case_dir or len(balances) != 1:
        return [], []
    evidence = read_json(Path(case_dir).expanduser() / "evidence-manifest.json").get("evidence", [])
    aliases = evidence_source_index(evidence)
    by_path = {Path(item["resolved_path"]): item for item in evidence}
    originals: set[str] = set()
    owners: dict[str, str] = {}
    book_path: Path | None = None
    problems = []
    control = balances[0]
    requests = [
        ("bank statement", str(control.get("bank_source_file") or ""), "independent_financial", "Treasury", control),
        ("cash book", str(control.get("book_source_file") or ""), "internal_accounting", "Accounting", control),
    ]
    schedules = {str(row.get("_source_file") or ""): row for row in timing}
    requests.extend(("approved timing schedule", source, "internal_accounting", "Treasury", row)
                    for source, row in schedules.items())
    if vouchers is not None:
        sources = {str(row.get("_source_file") or ""): row for row in vouchers} or {
            Path(voucher_path).expanduser().resolve().as_posix(): control,
        }
        requests.extend(("voucher export", source, "internal_accounting", "Accounting", row)
                        for source, row in sources.items())
    for label, source, expected, owner, row in requests:
        token = source.replace("\\", "/").strip().casefold()
        paths = aliases.get(token) or aliases.get(token.rpartition("#")[0], set())
        if len(paths) == 1:
            path = next(iter(paths))
            entry = by_path[path]
            source_owner = str(entry.get("source_owner") or "").strip().casefold()
            distinct = label != "voucher export" or path != book_path
            if (distinct and source_owner and entry.get("independence") == expected and not entry.get("coverage_gaps")
                    and path.is_file() and sha256_file(path) == entry.get("sha256")):
                originals.add(str(path))
                owners[label] = source_owner
                if label == "cash book":
                    book_path = path
                continue
        kind = "bank_close_voucher_source_unverified" if label == "voucher export" else "bank_close_source_unverified"
        problems.append({"kind": kind, "owner": owner,
                         "detail": f"Register the complete original {label} with its source owner, then rerun the close.",
                         "citations": [make_citation(row)]})
    if owners.get("bank statement") and owners.get("bank statement") == owners.get("cash book"):
        problems.append({"kind": "bank_close_source_unverified", "owner": "Treasury",
                         "detail": "Get the bank-issued statement and register its bank as the source owner, separately from the cash book.",
                         "citations": [make_citation(control)]})
    return sorted(originals), problems


def _require_distinct_inputs(*inputs: str) -> None:
    prior: list[Path] = []
    for value in inputs:
        if value:
            path = Path(value).expanduser().resolve()
            if any(path == other or (path.exists() and other.exists() and path.samefile(other)) for other in prior):
                raise FinDataError("Provide a separate input file for each evidence source.")
            prior.append(path)


def _collect_input_paths(args: argparse.Namespace, fields: list[str] | None = None) -> list[str]:
    path_attrs = (
        "input", "invoices", "payments", "vendors", "vendor_changes", "employees",
        "inflows", "journals", "purchase_orders", "goods_receipts", "invoice_lines", "po_lines",
        "rate_cards", "books", "gstr2b", "open_invoices", "paid_invoices",
        "bids", "awards", "pos_events", "bookings", "return_evidence", "receipt_evidence",
        "trial_balance", "prior_trial_balance", "pnl", "balance_sheet",
        "payroll_register", "bank_payments", "prior_payroll", "challans", "fnf",
        "sales_register", "gstr1", "gstr3b", "books_tds", "portal_26as", "tds_challans",
        "vendor_payments", "sales_tax_books", "sales_tax_returns", "form_941_payments", "form_941_returns", "mileage",
        "vat_books", "vat_return", "rti_remittances", "dormant_entities", "tax_summary", "wps_transfers", "revenue",
        "ar_receipts", "ar_credit_notes", "ar_invoices", "receipt_allocations", "bank_credits", "fixed_assets",
        "budget", "actual", "contracts", "orders", "settlements",
        "transactions", "relationship_register", "rpt_approvals", "msme_payables", "dp_inputs",
        "brs_items", "fx_open_items", "inventory", "card_txns", "reimbursements", "petty_cash", "bank_charges", "expense_heads",
        "current", "prior", "reviews", "operational_proof",
        "evidence_packet",
        "asset_purchases", "asset_register", "asset_usage", "open_payables", "operating_dependencies",
        "return_expectations", "bank_coverage", "owned_accounts", "bank_statements",
        "bank_statement", "cash_book", "close_balances", "timing_items", "previous_close", "vouchers",
        "cash_register", "statement_controls", "bill_lines", "rates", "renewals", "invoice_summaries",
        "receipts", "approvals", "approval_evidence", "compensating_controls",
        "profitability_entries", "profitability_controls", "shared_allocations", "reported_metrics", "metric_controls",
        "working_capital", "prior_working_capital", "ar_ageing",
    )
    resolved: list[str] = []
    for attr in path_attrs:
        val = getattr(args, attr, "")
        if val:
            if fields is not None:
                fields.append(attr)
            values = val if isinstance(val, (list, tuple)) else [val]
            resolved.extend(str(Path(path).expanduser().resolve()) for path in values)
    recipe_val = getattr(args, "recipe", "")
    if recipe_val:
        resolved_recipe = _resolve_recipe_path(recipe_val, getattr(args, "profile_dir", ""))
        resolved.append(str(Path(resolved_recipe).expanduser().resolve()))
    scope_input = getattr(args, "scope_json", "")
    if scope_input.startswith("@"):
        resolved.append(str(Path(scope_input[1:]).expanduser().resolve()))
    if args.command == "invoice-forensics":
        resolved.extend(map(str, _invoice_doc_paths(args)))
    if args.command == "operational-review" and args.evidence_packet and args.case_dir:
        resolved.append(str((Path(args.case_dir).expanduser() / "evidence-manifest.json").resolve()))
    return resolved


def _json_safe_param(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe_param(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe_param(v) for k, v in value.items()}
    return str(value)


def _resolve_check_cache_context(
    args: argparse.Namespace, input_paths: list[str],
) -> tuple[Any, str, str, dict[str, str], dict[str, Any], dict[str, Any]] | None:
    """Resolve optional SQLite check-cache store and deterministic cache key components."""
    manifest: dict[str, Any] = {}
    case_dir_path: Path | None = None
    if args.case_dir:
        case_dir_path = Path(args.case_dir).expanduser()
        manifest_path = case_dir_path / "evidence-manifest.json"
        if manifest_path.is_file():
            manifest = read_json(manifest_path)
    resolved_store, resolved_company = resolve_case_store_settings(
        manifest,
        store_dir=getattr(args, "store_dir", ""),
        company_id=getattr(args, "company_id", ""),
    )
    if not resolved_store:
        return None
    from state_store import FinDetStateStore  # noqa: E402

    store = FinDetStateStore(resolved_store)
    company_id = resolved_company or "default"
    case_id = str(manifest.get("case_id") or f"standalone:{company_id}")

    candidate_paths = list(input_paths)
    if case_dir_path is not None and args.command in {"bank-close", "operational-review"}:
        manifest_path = case_dir_path / "evidence-manifest.json"
        if manifest_path.is_file():
            candidate_paths.append(str(manifest_path.resolve()))
        for ev in manifest.get("evidence", []):
            ev_path = str(ev.get("resolved_path") or "").strip()
            if ev_path:
                candidate_paths.append(str(Path(ev_path).expanduser().resolve()))

    input_hashes: dict[str, str] = {}
    for raw_path in sorted(set(candidate_paths)):
        p = Path(raw_path)
        if p.is_file():
            input_hashes[str(p.resolve())] = sha256_file(p)

    ignored_flags = {
        "out", "case_dir", "task_id", "store_dir", "company_id",
        "force_rerun", "max_stdout_findings", "allow_non_private_dir",
    }
    params = {
        str(k): _json_safe_param(v)
        for k, v in vars(args).items()
        if str(k) not in ignored_flags and not callable(v)
    }
    profile_rules: dict[str, Any] = {}
    if getattr(args, "profile_dir", ""):
        profile_rules = load_profile(args.profile_dir) or {}
    coa_roles_policy = _resolve_coa_roles(args, profile_rules) if args.command in {"completeness", "controller", "ar-close", "forensics"} else None
    if args.command == "cfo-cashflow":
        from checks import CASH_TIMING_REVISION
    policy_rules = {
        "findet_version": FINDET_VERSION,
        **({"budget_driver_revision": 2} if args.command == "fpa-audit" else {}),
        **({"open_items_revision": 2} if args.command in {"cfo-cashflow", "spend-summary"} else {}),
        **({"cash_timing_revision": CASH_TIMING_REVISION} if args.command == "cfo-cashflow" else {}),
        **({"profitability_revision": 2} if args.command == "profitability" else {}),
        **({"scope_revision": 2} if getattr(args, "scope_json", "") else {}),
        **({"department_revision": 2} if args.command in {*_KEY_COLUMNS, "fpa-audit", "statutory-audit"} else {}),
        **({"register_revision": 3} if args.command in {"payroll", "gst-itc", "duplicates", "treasury-audit"} else {}),
        "profile": _json_safe_param(profile_rules),
        **({"coa_roles": coa_roles_policy} if coa_roles_policy else {}),
    }
    return store, company_id, case_id, input_hashes, params, policy_rules


def _emit_stdout_result(
    result: dict[str, Any],
    *,
    serialized: str | None,
    out_path: Path | None,
    max_stdout_findings: int,
) -> None:
    if max_stdout_findings > 0 and len(result.get("findings", [])) > max_stdout_findings:
        compact = dict(result)
        compact["findings"] = result["findings"][:max_stdout_findings]
        compact["stdout_truncated"] = True
        compact["total_findings"] = len(result["findings"])
        compact["full_output_file"] = str(out_path) if out_path is not None else None
        print(json.dumps(compact, indent=2, sort_keys=True, ensure_ascii=False) + "\n", end="")
    elif serialized is not None:
        print(serialized, end="")
    else:
        print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n", end="")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if hasattr(args, "tolerance") and parse_decimal(args.tolerance, "tolerance") < 0:
            raise FinDataError("Tolerance must be nonnegative.")
        task_id = require_case_task(args.case_dir, args.task_id)
        fields: list[str] = []
        input_paths = _collect_input_paths(args, fields)
        out_path = workspace_output_path(args.out, args.case_dir) if args.out else None
        if out_path is not None:
            protect_inputs(out_path, input_paths)
            check_safe_private_dir(out_path.parent, allow_non_private=args.allow_non_private_dir)
        cache_ctx = _resolve_check_cache_context(args, input_paths)
        if cache_ctx is not None and out_path is not None and not args.force_rerun:
            store, company_id, case_id, input_hashes, params, policy_rules = cache_ctx
            cached = store.lookup_reusable_check(
                company_id=company_id,
                case_id=case_id,
                check_name=args.command,
                check_version=FINDET_VERSION,
                input_hashes=input_hashes,
                params=params,
                policy_version_or_rules=policy_rules,
            )
            if cached and cached.get("output_path"):
                cached_file = Path(str(cached["output_path"]))
                if cached_file.is_file():
                    try:
                        cached_text = cached_file.read_text(encoding="utf-8")
                        cached_obj = json.loads(cached_text)
                    except (OSError, json.JSONDecodeError, ValueError):
                        cached_text = ""
                        cached_obj = None
                    if isinstance(cached_obj, dict):
                        if out_path.resolve() != cached_file.resolve():
                            atomic_write_text(out_path, cached_text)
                        stdout_obj = dict(cached_obj)
                        stdout_obj["cache_hit"] = True
                        _emit_stdout_result(
                            stdout_obj,
                            serialized=None,
                            out_path=out_path,
                            max_stdout_findings=args.max_stdout_findings,
                        )
                        return 0
        # A plain folder has no check cache. Keep the input versions alongside the output receipt.
        versions: dict[str, str] = {}
        binding = ""
        if args.case_dir and out_path is not None:
            manifest = read_json(Path(args.case_dir).expanduser() / "evidence-manifest.json")
            binding = investigation_binding(manifest)
            versions = cache_ctx[3] if cache_ctx else {p: sha256_file(Path(p)) for p in input_paths if Path(p).is_file()}
        result = _run_scoped_command(args) if args.scope_json else _run_command(args)
        if args.command == "bank-close" or (args.command == "operational-review" and args.evidence_packet):
            original_inputs = result["original_evidence_files"]
            if out_path is not None:
                protect_inputs(out_path, original_inputs)
            input_paths.extend(original_inputs)
        serialized = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        out_sha256 = hashlib.sha256(serialized.encode("utf-8")).hexdigest() if out_path is not None else ""
        if out_path is not None:
            atomic_write_text(out_path, serialized)
        if cache_ctx is not None and out_path is not None:
            store, company_id, case_id, input_hashes, params, policy_rules = cache_ctx
            try:
                store.load_control_context(company_id)
            except FinDataError:
                store.upsert_company(
                    company_id=company_id,
                    name=company_id,
                    default_currency=str(getattr(args, "default_currency", "") or "").upper(),
                )
            store.record_check_run(
                company_id=company_id,
                case_id=case_id,
                check_name=args.command,
                check_version=FINDET_VERSION,
                input_hashes=input_hashes,
                params=params,
                policy_version_or_rules=policy_rules,
                output_path=str(out_path.resolve()),
                output_sha256=out_sha256,
            )
        if args.case_dir:
            case_dir = Path(args.case_dir).expanduser()
            transfer_examples: dict[str, dict[str, Any]] = {}
            if args.command == "cross-border-transfers" and out_path is not None:
                for gap in result["coverage_limitations"]:
                    transfer_examples.setdefault(gap["kind"], gap)
                    if len(transfer_examples) == 3:
                        break
            append_journal_entry(
                case_dir,
                {
                    "action": f"verify_{args.command}",
                    **({"task_id": task_id} if task_id else {}),
                    "tool": f"verify_checks.py {args.command}",
                    "inputs": input_paths,
                    "input_fields": fields,
                    **({"input_sha256": [versions.get(p) for p in input_paths], "case_binding": binding}
                       if binding else {}),
                    "parameters": result.get("parameters", {}),
                    "outputs": {
                        "findings_count": len(result.get("findings", [])),
                        "lookalikes_filtered_count": len(result.get("lookalikes_filtered", [])),
                        "coverage_limitations_count": len(result.get("coverage_limitations", [])),
                        **({"scope_state": result["scope_state"], "scope_inputs": result["scope_inputs"]}
                           if "scope_state" in result else {}),
                        "scope_counts": {
                            name: value for name, value in result.get("input_summary", {}).items()
                            if type(value) is int and value >= 0
                        },
                        **({"contract_payment_timing": result["contract_payment_timing"]}
                           if args.command == "match" and "contract_payment_timing" in result else {}),
                        **({key: result[key] for key in ("statement_activity", "statement_balances", "next_evidence")}
                           if args.command == "bank-activity" and out_path is not None else {}),
                        **({"bank_pattern_review": result["bank_pattern_review"]}
                           if args.command == "bank-patterns" and out_path is not None else {}),
                        **({"cross_border_pairs": result["cross_border_pairs"],
                            "cross_border_limit_examples": list(transfer_examples.values())}
                           if args.command == "cross-border-transfers" and out_path is not None else {}),
                        **({key: result[key] for key in ("cash_register_review", "bank_review_summary") if key in result}
                           if args.command in {"bank-register", "bank-review"} and out_path is not None else {}),
                        **({"cash_register_source": result["cash_register_source"]} if "cash_register_source" in result else {}),
                        **({"bank_close_review": result["bank_close_review"]}
                           if args.command == "bank-close" and out_path is not None else {}),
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

    _emit_stdout_result(
        result,
        serialized=serialized,
        out_path=out_path,
        max_stdout_findings=args.max_stdout_findings,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
