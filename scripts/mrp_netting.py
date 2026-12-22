"""Deterministic time-phased MRP netting (per need-date bucket).

Agents previously consolidated quantities across need dates and guessed
demand-netting rules. This tool performs the arithmetic exactly:

per SKU, walking need-date buckets in order:
    projected = on_hand + scheduled_receipts(by date) - demand(bucket)
    if projected < safety_stock:
        order_qty = ceil_to_multiple(safety_stock - projected, order_multiple)
        order_qty = max(order_qty, moq)
        release_date = need_date - lead_time_days
        expedite = release_date < as_of (already late to release)

Demand inputs stay explicit: the caller states whether forecast and firm
orders are additive or max-per-period when building the --demand file
(sku,need_date,qty). Orders with need_date beyond the release window are
reported as planned_not_released, never silently dropped or consolidated.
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
    if value is None:
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None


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


def net_requirements(
    items: list[dict[str, Any]],
    demand: list[dict[str, Any]],
    on_hand: dict[str, Decimal],
    scheduled: list[dict[str, Any]],
    *,
    as_of: date,
    release_window_days: int,
) -> dict[str, Any]:
    item_by_sku = {str(_pick(r, "sku", "item") or ""): r for r in items}
    demand_by_sku: dict[str, list[tuple[date, Decimal]]] = {}
    for row in demand:
        sku = str(_pick(row, "sku", "item") or "")
        need = str(_pick(row, "need_date", "date", "week_start") or "")[:10]
        qty = _dec(_pick(row, "qty", "quantity", "forecast_qty"))
        if sku and need and qty is not None:
            demand_by_sku.setdefault(sku, []).append((date.fromisoformat(need), qty))
    sched_by_sku: dict[str, list[tuple[date, Decimal]]] = {}
    for row in scheduled:
        sku = str(_pick(row, "sku", "item") or "")
        when = str(_pick(row, "need_date", "date", "due_date", "available_date") or "")[:10]
        qty = _dec(_pick(row, "qty", "quantity"))
        if sku and when and qty is not None:
            sched_by_sku.setdefault(sku, []).append((date.fromisoformat(when), qty))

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
            while receipt_idx < len(receipts) and receipts[receipt_idx][0] <= need_date:
                projected += receipts[receipt_idx][1]
                receipt_idx += 1
            projected -= qty_needed
            if projected >= safety:
                continue
            order_qty = _ceil_multiple(safety - projected, multiple)
            if order_qty < moq:
                order_qty = moq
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
        "coverage": "Demand file states the caller's forecast/firm rule; verify lead times, safety stock and the firm fence against the handbook before releasing.",
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--items", required=True, help="Items CSV (sku, lead_time_days, moq, order_multiple, safety_stock)")
    p.add_argument("--demand", required=True, help="Demand CSV (sku, need_date, qty) -- caller states additive vs max rule")
    p.add_argument("--on-hand", default="", help="On-hand CSV (sku, qty); absent means zero stock everywhere")
    p.add_argument("--scheduled", default="", help="Scheduled receipts CSV (sku, need_date, qty)")
    p.add_argument("--as-of", required=True, help="Planning date YYYY-MM-DD")
    p.add_argument("--release-window-days", type=int, default=14)
    p.add_argument("--out", default="")
    p.add_argument("--case-dir", default="")
    args = p.parse_args(argv)

    on_hand: dict[str, Decimal] = {}
    if args.on_hand:
        for row in _read_csv(Path(args.on_hand).expanduser()):
            sku = str(_pick(row, "sku", "item") or "")
            qty = _dec(_pick(row, "qty", "quantity", "on_hand"))
            if sku and qty is not None:
                on_hand[sku] = qty
    result = net_requirements(
        _read_csv(Path(args.items).expanduser()),
        _read_csv(Path(args.demand).expanduser()),
        on_hand,
        _read_csv(Path(args.scheduled).expanduser()) if args.scheduled else [],
        as_of=date.fromisoformat(args.as_of),
        release_window_days=args.release_window_days,
    )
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
                         "planned_orders": len(result["planned_orders"])},
             "summary": f"Time-phased netting as of {args.as_of}: {len(result['planned_orders'])} planned order(s)."},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
