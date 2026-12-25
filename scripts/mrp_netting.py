"""Deterministic time-phased MRP netting (per need-date bucket).

Agents previously consolidated quantities across need dates and guessed
demand-netting rules. This tool performs the arithmetic exactly:

per SKU, walking need-date buckets in order:
    projected = on_hand + scheduled_receipts(by date) - demand(bucket)
    if projected < safety_stock:
        order_qty = max(
            ceil_to_multiple(safety_stock - projected, order_multiple),
            ceil_to_multiple(moq, order_multiple)   # MOQ is also rounded up
        )
        release_date = need_date - lead_time_days  (calendar days; convert
            vendor working-day quotes before supplying this field)
        expedite = release_date < as_of (already late to release)

lead_time_days is in calendar days.  Vendor lead-time quotes in working
days must be converted to calendar days before being entered; disclose
the conversion and its assumption (e.g. 25 working days ≈ 35 calendar
days using 5-day weeks and no holidays).

Demand inputs stay explicit: the caller states whether forecast and firm
orders are additive or max-per-period when building the --demand file
(sku,need_date,qty). Orders with need_date beyond the release window are
reported as planned_not_released, never silently dropped or consolidated.

Rows with unreadable or non-finite quantities, missing SKUs, or missing
dates are collected in rejected_rows in the output and never silently
dropped.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_manager import append_journal_entry  # noqa: E402
from finmath import atomic_write_text, read_text_auto  # noqa: E402


def _dec(value: Any) -> Decimal | None:
    """Return a finite Decimal, or None if the value is absent, invalid, or non-finite.

    Non-finite values (NaN, Infinity) are treated as unreadable: callers
    must add such rows to rejected_rows rather than silently skipping them.
    """
    if value is None:
        return None
    try:
        d = Decimal(str(value).replace(",", "").strip())
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def _is_finite_str(value: Any) -> bool:
    """Return True only if value would parse as a finite Decimal."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return False
    try:
        d = Decimal(str(value).replace(",", "").strip())
        return d.is_finite()
    except InvalidOperation:
        return False


def _pick(row: dict[str, Any], *names: str) -> Any:
    lower = {str(k).lower(): v for k, v in row.items()}
    for name in names:
        if name in lower and str(lower[name]).strip() != "":
            return lower[name]
    return None


def _read_csv(path: Path) -> list[dict[str, Any]]:
    return [dict(r) for r in csv.DictReader(read_text_auto(path)[0].splitlines())]


def _ceil_multiple(qty: Decimal, multiple: Decimal) -> Decimal:
    if multiple <= 0:
        return qty
    return (qty / multiple).to_integral_value(rounding=ROUND_CEILING) * multiple


def read_on_hand(
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Decimal], list[dict[str, Any]], list[dict[str, Any]]]:
    """Add up stock per SKU. Return the totals, the rows left out and a note for each combined SKU."""
    on_hand: dict[str, Decimal] = {}
    row_counts: dict[str, int] = {}
    rejected: list[dict[str, Any]] = []
    for row in rows:
        sku = str(_pick(row, "sku", "item") or "").strip()
        qty_raw = _pick(row, "qty", "quantity", "on_hand")
        qty = _dec(qty_raw)
        if not sku or qty is None:
            rejected.append({
                "source": "on_hand", "sku": sku or None,
                "reason": "missing sku" if not sku else "missing quantity" if qty_raw is None else "unreadable quantity",
                "value": str(qty_raw) if qty_raw is not None else None, "row": row,
            })
            continue
        on_hand[sku] = on_hand.get(sku, Decimal("0")) + qty
        row_counts[sku] = row_counts.get(sku, 0) + 1
    warnings = [{
        "kind": "on_hand_rows_combined", "sku": sku,
        "detail": (
            f"Stock for SKU {sku!r} adds {count} rows to {on_hand[sku]}. Confirm that they are separate "
            "locations or batches that can all supply this demand, and not repeated or older counts."
        ),
    } for sku, count in sorted(row_counts.items()) if count > 1]
    return on_hand, rejected, warnings


def net_requirements(
    items: list[dict[str, Any]],
    demand: list[dict[str, Any]],
    on_hand: dict[str, Decimal],
    scheduled: list[dict[str, Any]],
    *,
    as_of: date,
    release_window_days: int,
) -> dict[str, Any]:
    # --- Build item index; detect duplicates. ---
    item_by_sku: dict[str, dict[str, Any]] = {}
    item_warnings: list[dict[str, Any]] = []
    for row in items:
        sku = str(_pick(row, "sku", "item") or "").strip()
        if not sku:
            continue
        if sku in item_by_sku:
            item_warnings.append({
                "kind": "duplicate_item_row",
                "sku": sku,
                "detail": (
                    f"SKU {sku!r} appears more than once in the items file. "
                    "The first row is used; later rows are ignored. "
                    "Verify lead time, safety stock, MOQ and multiple."
                ),
            })
        else:
            item_by_sku[sku] = row

    rejected_rows: list[dict[str, Any]] = []

    # --- Parse demand; collect rejected rows. ---
    demand_by_sku: dict[str, list[tuple[date, Decimal]]] = {}
    unknown_skus: set[str] = set()
    for row in demand:
        sku = str(_pick(row, "sku", "item") or "").strip()
        need_raw = str(_pick(row, "need_date", "date", "week_start") or "")[:10]
        qty_raw = _pick(row, "qty", "quantity", "forecast_qty")
        qty = _dec(qty_raw)
        if not sku or not need_raw:
            rejected_rows.append({
                "source": "demand", "reason": "missing sku or need_date", "row": row,
            })
            continue
        if qty is None:
            # Non-finite or unparseable quantity — make it visible.
            is_nonfinite = not _is_finite_str(qty_raw) and qty_raw is not None
            rejected_rows.append({
                "source": "demand", "sku": sku, "need_date": need_raw,
                "reason": "non-finite quantity" if is_nonfinite else "unreadable quantity",
                "value": str(qty_raw) if qty_raw is not None else None,
                "row": row,
            })
            continue
        try:
            need = date.fromisoformat(need_raw)
        except ValueError:
            rejected_rows.append({
                "source": "demand", "sku": sku,
                "reason": "invalid need_date", "value": need_raw, "row": row,
            })
            continue
        if sku not in item_by_sku:
            unknown_skus.add(sku)
        demand_by_sku.setdefault(sku, []).append((need, qty))

    for sku in sorted(unknown_skus):
        item_warnings.append({
            "kind": "unknown_sku",
            "sku": sku,
            "detail": (
                f"SKU {sku!r} appears in demand but has no matching item row. "
                "Lead time, safety stock, MOQ and multiple will all default to zero. "
                "Add an item row for this SKU to get correct netting."
            ),
        })

    # --- Parse scheduled receipts; collect rejected rows. ---
    sched_by_sku: dict[str, list[tuple[date, Decimal]]] = {}
    for row in scheduled:
        sku = str(_pick(row, "sku", "item") or "").strip()
        when_raw = str(_pick(row, "need_date", "date", "due_date", "available_date") or "")[:10]
        qty_raw = _pick(row, "qty", "quantity")
        qty = _dec(qty_raw)
        if not sku or not when_raw:
            rejected_rows.append({
                "source": "scheduled", "reason": "missing sku or date", "row": row,
            })
            continue
        if qty is None:
            is_nonfinite = not _is_finite_str(qty_raw) and qty_raw is not None
            rejected_rows.append({
                "source": "scheduled", "sku": sku, "date": when_raw,
                "reason": "non-finite quantity" if is_nonfinite else "unreadable quantity",
                "value": str(qty_raw) if qty_raw is not None else None,
                "row": row,
            })
            continue
        try:
            when = date.fromisoformat(when_raw)
        except ValueError:
            rejected_rows.append({
                "source": "scheduled", "sku": sku,
                "reason": "invalid date", "value": when_raw, "row": row,
            })
            continue
        sched_by_sku.setdefault(sku, []).append((when, qty))

    planned: list[dict[str, Any]] = []
    not_released: list[dict[str, Any]] = []
    window_end = as_of + timedelta(days=release_window_days)
    for sku in sorted(demand_by_sku):
        item = item_by_sku.get(sku, {})
        lead = int(_dec(_pick(item, "lead_time_days", "lead_time")) or 0)
        safety = _dec(_pick(item, "safety_stock")) or Decimal("0")
        moq = _dec(_pick(item, "moq", "minimum_order_qty")) or Decimal("0")
        multiple = _dec(_pick(item, "order_multiple")) or Decimal("0")
        projected = on_hand.get(sku, Decimal("0"))
        buckets = sorted(demand_by_sku[sku])
        receipts = sorted(sched_by_sku.get(sku, []))
        receipt_idx = 0
        for need_date, qty_needed in buckets:
            # Apply receipts available on or before this need date.
            while receipt_idx < len(receipts) and receipts[receipt_idx][0] <= need_date:
                projected += receipts[receipt_idx][1]
                receipt_idx += 1
            projected -= qty_needed
            if projected >= safety:
                continue
            # Round up to cover the gap, then enforce MOQ (also rounded to multiple).
            gap = safety - projected
            order_qty = _ceil_multiple(gap, multiple)
            if moq > 0:
                moq_at_multiple = _ceil_multiple(moq, multiple) if multiple > 0 else moq
                if order_qty < moq_at_multiple:
                    order_qty = moq_at_multiple
            release = need_date - timedelta(days=lead)
            entry = {
                "sku": sku, "need_date": need_date.isoformat(), "qty": str(order_qty),
                "release_date": release.isoformat(), "expedite": release < as_of,
                "projected_before_order": str(projected),
            }
            if need_date <= window_end:
                planned.append(entry)
            else:
                not_released.append(entry)
            projected += order_qty
    return {
        "as_of": as_of.isoformat(),
        "release_window_days": release_window_days,
        "planned_orders": planned,
        "planned_not_released": not_released,
        "rejected_rows": rejected_rows,
        "warnings": item_warnings,
        "coverage": (
            "Demand file states the caller's forecast/firm rule; verify lead times "
            "(calendar days — convert working-day vendor quotes before entry), "
            "safety stock and the firm fence against the handbook before releasing."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--items", required=True,
                   help="Items CSV (sku, lead_time_days [calendar days], moq, order_multiple, safety_stock)")
    p.add_argument("--demand", required=True,
                   help="Demand CSV (sku, need_date, qty) -- caller states additive vs max rule")
    p.add_argument("--on-hand", default="",
                   help="On-hand CSV (sku, qty); rows for one SKU are added together; absent means zero stock everywhere")
    p.add_argument("--scheduled", default="",
                   help="Scheduled receipts CSV (sku, need_date, qty)")
    p.add_argument("--as-of", required=True, help="Planning date YYYY-MM-DD")
    p.add_argument("--release-window-days", type=int, default=14)
    p.add_argument("--out", default="")
    p.add_argument("--case-dir", default="")
    args = p.parse_args(argv)

    on_hand, rejected_stock, stock_warnings = read_on_hand(
        _read_csv(Path(args.on_hand).expanduser()) if args.on_hand else [])
    result = net_requirements(
        _read_csv(Path(args.items).expanduser()),
        _read_csv(Path(args.demand).expanduser()),
        on_hand,
        _read_csv(Path(args.scheduled).expanduser()) if args.scheduled else [],
        as_of=date.fromisoformat(args.as_of),
        release_window_days=args.release_window_days,
    )
    result["rejected_rows"].extend(rejected_stock)
    result["warnings"].extend(stock_warnings)
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out_path, payload)
        result["out_file"] = str(out_path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {"action": "analyze", "tool": "mrp_netting.py",
             "inputs": {"input_paths": [str(args.items), str(args.demand)]},
             "outputs": {"out_file": args.out or "stdout",
                         "planned_orders": len(result["planned_orders"]),
                         "rejected_rows": len(result["rejected_rows"])},
             "summary": (
                 f"Time-phased netting as of {args.as_of}: "
                 f"{len(result['planned_orders'])} planned order(s), "
                 f"{len(result['rejected_rows'])} rejected row(s)."
             )},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
