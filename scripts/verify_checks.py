#!/usr/bin/env python3
"""Deterministic CLI entrypoint for FinDet verification checks.

Subcommands:
  duplicates     - exact and near-duplicate invoices/payments (lookalike-aware)
  match          - invoice-to-payment matching (credit/TDS/PG netted & subset-sum)
  vendors        - beneficiary mismatches, approved changes, shared bank/tax/PAN IDs
  completeness   - sequence gaps, calendar gaps, missing GRNs, split approvals
  discrepancies  - line math, footing, unit-rate and quantity-vs-delivery checks
  gst-itc        - GSTR-2B (JSON/XLSX/CSV) vs purchase register ITC reconciliation (+ Sec 17(5) & Rule 37)
  spend-summary  - monthly burn/spend spikes, AR/AP ageing (43B(h)), cash limits
  cfo-cashflow   - historical burn/runway metrics and 13-week rolling CFO cash forecast
  custom-rules   - deterministic execution of saved declarative JSON recipes
  forensics      - 2024-2026 forensic fraud patterns, SoD/GL journal & 2-digit Benford checks

All outputs are deterministic JSON (sort_keys=True) and can optionally append a
structured run entry to <case-dir>/investigation-log.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure scripts/ is on sys.path whether invoked as `python scripts/verify_checks.py` or imported
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, check_safe_private_dir
from checks.completeness import check_completeness_and_controls
from checks.discrepancies import check_amount_qty_rate
from checks.duplicates import check_duplicates
from checks.finance_ops import check_cfo_cashflow_forecast, check_declarative_rules, check_finance_ops_summary
from checks.forensics import check_forensic_red_flags
from checks.gst_reconcile import check_gst_itc_reconciliation, load_gstr2b_records
from checks.matching import check_invoice_payment_matching
from checks.vendors import check_vendor_beneficiaries
from finmath import FinDataError, atomic_write_text, load_json_object, load_records, parse_decimal
from profile_manager import load_profile


def _add_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--out", default="", help="Optional path to write deterministic JSON output.")
    p.add_argument("--case-dir", default="", help="Optional FinDet case dir to log tool run.")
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

    p_gst = sub.add_parser("gst-itc", help="Reconcile purchase register against GSTR-2B (CSV/JSON).")
    p_gst.add_argument("--books", required=True)
    p_gst.add_argument("--gstr2b", required=True)
    p_gst.add_argument("--tolerance", default="1.00")
    p_gst.add_argument("--payments", default="", help="Optional vendor payments CSV/JSON for CGST Rule 37 180-day unpaid ITC check.")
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
    if args.command == "duplicates":
        records = load_records(args.input)
        return check_duplicates(
            records,
            date_window_days=args.date_window,
            amount_tolerance=parse_decimal(args.tolerance, "tolerance"),
            id_similarity_threshold=args.id_similarity,
            exclude_cash=not args.include_cash,
            default_currency=default_cur,
            date_format=date_fmt,
        )
    if args.command == "match":
        rates = (
            [parse_decimal(x, "deduction_rate") for x in args.deduction_rates.split(",") if x.strip()]
            if args.deduction_rates.strip()
            else None
        )
        return check_invoice_payment_matching(
            load_records(args.invoices),
            load_records(args.payments),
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
        return check_gst_itc_reconciliation(
            load_records(args.books),
            load_gstr2b_records(args.gstr2b),
            tolerance=parse_decimal(args.tolerance, "tolerance"),
            default_currency=default_cur or "INR",
            payments=load_records(args.payments) if args.payments else None,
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
    raise ValueError(f"Unsupported command: {args.command}")


def _collect_input_paths(args: argparse.Namespace) -> list[str]:
    path_attrs = (
        "input", "invoices", "payments", "vendors", "vendor_changes", "employees",
        "inflows", "journals", "purchase_orders", "goods_receipts", "invoice_lines", "po_lines",
        "rate_cards", "books", "gstr2b", "open_invoices",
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
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = _run_command(args)
        serialized = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if args.out:
            out_path = Path(args.out).expanduser()
            check_safe_private_dir(out_path.parent, allow_non_private=args.allow_non_private_dir)
            atomic_write_text(out_path, serialized)
        if args.case_dir:
            case_dir = Path(args.case_dir).expanduser()
            append_journal_entry(
                case_dir,
                {
                    "action": f"verify_{args.command}",
                    "tool": f"verify_checks.py {args.command}",
                    "inputs": _collect_input_paths(args),
                    "parameters": result.get("parameters", {}),
                    "outputs": {
                        "findings_count": len(result.get("findings", [])),
                        "lookalikes_filtered_count": len(result.get("lookalikes_filtered", [])),
                        "coverage_limitations_count": len(result.get("coverage_limitations", [])),
                        "untrusted_text_warnings_count": len(result.get("untrusted_text_warnings", [])),
                        "out_file": args.out or None,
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
        compact["full_output_file"] = str(Path(args.out).expanduser().resolve()) if args.out else None
        print(json.dumps(compact, indent=2, sort_keys=True, ensure_ascii=False) + "\n", end="")
    else:
        print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
