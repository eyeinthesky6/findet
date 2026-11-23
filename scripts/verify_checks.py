#!/usr/bin/env python3
"""Deterministic CLI entrypoint for FinDet verification checks.

Subcommands:
  duplicates     - exact and near-duplicate invoices/payments (lookalike-aware)
  match          - invoice-to-payment matching (credit-netted & bounded subset-sum)
  vendors        - beneficiary mismatches, approved changes, shared bank/tax IDs
  completeness   - sequence gaps, calendar gaps, missing GRNs, split approvals
  discrepancies  - line math, footing, unit-rate and quantity-vs-delivery checks

All outputs are deterministic JSON (sort_keys=True) and can optionally append a
structured run entry to <case-dir>/investigation-log.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

# Ensure scripts/ is on sys.path whether invoked as `python scripts/verify_checks.py` or imported
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry
from checks.completeness import check_completeness_and_controls
from checks.discrepancies import check_amount_qty_rate
from checks.duplicates import check_duplicates
from checks.matching import check_invoice_payment_matching
from checks.vendors import check_vendor_beneficiaries
from finmath import FinDataError, load_records, parse_decimal


def _add_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--out", default="", help="Optional path to write deterministic JSON output.")
    p.add_argument("--case-dir", default="", help="Optional FinDet case dir to log tool run.")
    p.add_argument("--default-currency", default="", help="Fallback ISO currency when rows omit currency.")
    p.add_argument("--date-format", default="%Y-%m-%d", help="Expected strptime date format (default: %%Y-%%m-%%d).")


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
    p_cmp.add_argument("--split-lower-ratio", default="0.65")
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

    return parser


def _run_command(args: argparse.Namespace) -> dict[str, Any]:
    default_cur = args.default_currency.strip() or None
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
        thresh = parse_decimal(args.approval_threshold, "approval_threshold") if args.approval_threshold else None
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
    raise ValueError(f"Unsupported command: {args.command}")


def _collect_input_paths(args: argparse.Namespace) -> list[str]:
    path_attrs = (
        "input", "invoices", "payments", "vendors", "vendor_changes", "employees",
        "purchase_orders", "goods_receipts", "invoice_lines", "po_lines", "rate_cards",
        "books", "gstr2b", "open_invoices", "recipe",
    )
    resolved: list[str] = []
    for attr in path_attrs:
        val = getattr(args, attr, "")
        if val:
            resolved.append(str(Path(val).expanduser().resolve()))
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = _run_command(args)
        serialized = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if args.out:
            out_path = Path(args.out).expanduser()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(serialized, encoding="utf-8", newline="\n")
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
    except (FinDataError, CaseError, FileNotFoundError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
