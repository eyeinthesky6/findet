"""Deterministic time-phased MRP netting (per need-date bucket)."""
from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import mrp_netting  # noqa: E402


def _run(
    items: list[dict[str, Any]], demand: list[dict[str, Any]], on_hand: Any = None, scheduled: Any = None,
    *, as_of: str = "2026-10-12", window: int = 14,
) -> Any:
    return mrp_netting.net_requirements(
        items, demand, on_hand or {}, scheduled or [],
        as_of=date.fromisoformat(as_of), release_window_days=window,
    )


def test_time_phased_buckets_not_consolidated() -> None:
    items = [{"sku": "A", "lead_time_days": "5", "moq": "0", "order_multiple": "10", "safety_stock": "100"}]
    demand = [
        {"sku": "A", "need_date": "2026-10-12", "qty": "80"},
        {"sku": "A", "need_date": "2026-10-21", "qty": "50"},
        {"sku": "A", "need_date": "2026-11-04", "qty": "10"},
    ]
    result = _run(items, demand, {"A": Decimal("50")})
    planned = result["planned_orders"]
    assert [(p["need_date"], p["qty"]) for p in planned] == [("2026-10-12", "130"), ("2026-10-21", "50")]
    assert planned[0]["release_date"] == "2026-10-07"
    assert planned[0]["expedite"] is True
    assert planned[1]["expedite"] is False
    assert [p["need_date"] for p in result["planned_not_released"]] == ["2026-11-04"]


def test_nonfinite_inputs_rejected_not_silently_dropped() -> None:
    """Non-finite and unreadable quantities must appear in rejected_rows, not be silently skipped."""
    items = [{"sku": "A", "lead_time_days": "2", "moq": "0", "order_multiple": "0", "safety_stock": "0"}]
    demand = [
        {"sku": "A", "need_date": "2026-10-15", "qty": "Infinity"},   # non-finite
        {"sku": "A", "need_date": "2026-10-16", "qty": "NaN"},        # NaN
        {"sku": "A", "need_date": "2026-10-17", "qty": "not-a-number"},  # unparseable
        {"sku": "A", "need_date": "2026-10-18", "qty": "50"},         # valid
    ]
    result = _run(items, demand)
    # Three rows must be rejected; the valid row should still produce a planned order if needed.
    assert len(result["rejected_rows"]) == 3
    reasons = {r["reason"] for r in result["rejected_rows"]}
    assert "non-finite quantity" in reasons or "unreadable quantity" in reasons


def test_unknown_sku_visible_in_warnings() -> None:
    """A demand SKU not in items must appear in warnings, not be silently planned with zero params."""
    items = [{"sku": "KNOWN", "lead_time_days": "2", "moq": "0", "order_multiple": "0", "safety_stock": "0"}]
    demand = [
        {"sku": "KNOWN", "need_date": "2026-10-15", "qty": "10"},
        {"sku": "UNKNOWN_SKU", "need_date": "2026-10-15", "qty": "50"},
    ]
    result = _run(items, demand)
    warnings = result["warnings"]
    unknown_warns = [w for w in warnings if w.get("kind") == "unknown_sku"]
    assert any(w["sku"] == "UNKNOWN_SKU" for w in unknown_warns), (
        f"UNKNOWN_SKU must appear in warnings; got: {warnings}"
    )


def test_duplicate_item_rows_visible_in_warnings() -> None:
    """Duplicate item rows must be flagged in warnings; first row wins."""
    items = [
        {"sku": "A", "lead_time_days": "5", "moq": "0", "order_multiple": "0", "safety_stock": "50"},
        {"sku": "A", "lead_time_days": "10", "moq": "0", "order_multiple": "0", "safety_stock": "200"},
    ]
    demand = [{"sku": "A", "need_date": "2026-10-20", "qty": "10"}]
    result = _run(items, demand, {"A": Decimal("0")})
    dup_warns = [w for w in result["warnings"] if w.get("kind") == "duplicate_item_row"]
    assert dup_warns, "duplicate SKU A must be flagged"
    # First row wins: safety_stock=50, so a small order is generated, not 200.
    assert any(o["sku"] == "A" for o in result["planned_orders"])
    planned = [o for o in result["planned_orders"] if o["sku"] == "A"]
    # safety_stock=50 (first row), on_hand=0, demand=10 → projected=-10, need=50-(-10)=60
    assert planned[0]["qty"] == "60"


def test_moq_and_multiple_both_applied() -> None:
    """When moq and order_multiple are both set, the quantity must satisfy both.

    Worked example: needed=10, moq=55, multiple=25.
    ceil_multiple(10, 25)=25; ceil_multiple(55, 25)=75.
    max(25, 75)=75. The result must be 75, not 55.
    """
    items = [{"sku": "A", "lead_time_days": "2", "moq": "55", "order_multiple": "25", "safety_stock": "20"}]
    # on_hand=20, demand=30 → projected=20-30=-10; gap=20-(-10)=30
    demand = [{"sku": "A", "need_date": "2026-10-15", "qty": "30"}]
    result = _run(items, demand, {"A": Decimal("20")})
    planned = result["planned_orders"]
    assert len(planned) == 1
    # ceil_multiple(30, 25)=50; ceil_multiple(55, 25)=75; max(50,75)=75
    assert planned[0]["qty"] == "75", f"expected 75, got {planned[0]['qty']}"


def test_moq_only_no_multiple() -> None:
    """With moq set and order_multiple=0, moq is the floor, no rounding up to multiple."""
    items = [{"sku": "A", "lead_time_days": "2", "moq": "100", "order_multiple": "0", "safety_stock": "50"}]
    demand = [{"sku": "A", "need_date": "2026-10-15", "qty": "10"}]
    result = _run(items, demand, {"A": Decimal("0")})
    planned = result["planned_orders"]
    assert len(planned) == 1
    # gap=50-(-10)=60; moq=100 wins → 100
    assert planned[0]["qty"] == "100"


def test_safety_stock_honored() -> None:
    """When on_hand after demand is below safety_stock, an order covers the gap to safety_stock."""
    items = [{"sku": "A", "lead_time_days": "2", "moq": "0", "order_multiple": "0", "safety_stock": "200"}]
    demand = [{"sku": "A", "need_date": "2026-10-15", "qty": "50"}]
    result = _run(items, demand, {"A": Decimal("100")})
    planned = result["planned_orders"]
    assert len(planned) == 1
    # on_hand=100, demand=50 → projected=50 < safety=200; gap=200-50=150
    assert planned[0]["qty"] == "150"


def test_receipts_before_need_date_reduce_order() -> None:
    """Scheduled receipts arriving on or before the need date reduce the order quantity."""
    items = [{"sku": "A", "lead_time_days": "2", "moq": "0", "order_multiple": "0", "safety_stock": "0"}]
    demand = [{"sku": "A", "need_date": "2026-10-20", "qty": "100"}]
    scheduled = [{"sku": "A", "need_date": "2026-10-15", "qty": "60"}]  # arrives before need
    result = _run(items, demand, {"A": Decimal("0")}, scheduled)
    # on_hand=0 + receipt 60 (before 10-20) - demand 100 = -40; gap=40
    planned = result["planned_orders"]
    assert len(planned) == 1
    assert planned[0]["qty"] == "40"


def test_receipts_after_need_date_do_not_reduce_order() -> None:
    """Scheduled receipts arriving after the need date must not reduce the order quantity."""
    items = [{"sku": "A", "lead_time_days": "2", "moq": "0", "order_multiple": "0", "safety_stock": "0"}]
    demand = [{"sku": "A", "need_date": "2026-10-20", "qty": "100"}]
    scheduled = [{"sku": "A", "need_date": "2026-10-25", "qty": "60"}]  # arrives after need
    result = _run(items, demand, {"A": Decimal("0")}, scheduled)
    # on_hand=0 - demand 100 = -100; receipt after need date doesn't help
    planned = result["planned_orders"]
    assert len(planned) == 1
    assert planned[0]["qty"] == "100"


def test_past_due_release_marked_expedite() -> None:
    """When release_date < as_of, the order must be flagged expedite=True."""
    items = [{"sku": "A", "lead_time_days": "10", "moq": "0", "order_multiple": "0", "safety_stock": "0"}]
    demand = [{"sku": "A", "need_date": "2026-10-15", "qty": "50"}]
    result = _run(items, demand, {"A": Decimal("0")}, as_of="2026-10-12")
    planned = result["planned_orders"]
    assert len(planned) == 1
    # release_date = 2026-10-15 - 10d = 2026-10-05 < as_of 2026-10-12 → expedite
    assert planned[0]["expedite"] is True
    assert planned[0]["release_date"] == "2026-10-05"


def test_textbook_five_week_example() -> None:
    """
    Hand-worked textbook netting example (APICS/Arnold & Chapman style).

    Item master: lead=14 days, safety_stock=0, moq=0, order_multiple=50.
    On-hand: 65.  Scheduled receipt: 50 on 2026-10-19.

    Bucket-by-bucket arithmetic (each need_date is a Monday):

      Date     Gross  SchedRcpt  Projected  Order?
      ------   -----  ---------  ---------  ------
      10-12     30        0        35         -
      10-19     40       50        45         -
      10-26     70        0       -25  →  50  (rounded up to multiple of 50)
      11-02     20        0         5         -     (projected = 25+50-70+... wait, see below)
      11-09     50        0       -45  →  50

    Step through:
      After 10-12: projected = 65 + 0 - 30 = 35
      After 10-19: projected = 35 + 50 - 40 = 45
      After 10-26: projected = 45 + 0 - 70 = -25  → gap=25, ceil_to_50=50; planned receipt 50;
                   projected_after = 45 - 70 + 50 = 25
      After 11-02: projected = 25 + 0 - 20 = 5
      After 11-09: projected = 5 + 0 - 50 = -45 → gap=45, ceil_to_50=50; planned receipt 50;
                   projected_after = 5 - 50 + 50 = 5

    Planned orders (release = need_date - 14):
      need=10-26, release=10-12  (not past, not expedite)
      need=11-09, release=10-26  (not past, not expedite)
    """
    items = [
        {
            "sku": "VALVE",
            "lead_time_days": "14",
            "moq": "0",
            "order_multiple": "50",
            "safety_stock": "0",
        }
    ]
    demand = [
        {"sku": "VALVE", "need_date": "2026-10-12", "qty": "30"},
        {"sku": "VALVE", "need_date": "2026-10-19", "qty": "40"},
        {"sku": "VALVE", "need_date": "2026-10-26", "qty": "70"},
        {"sku": "VALVE", "need_date": "2026-11-02", "qty": "20"},
        {"sku": "VALVE", "need_date": "2026-11-09", "qty": "50"},
    ]
    scheduled = [{"sku": "VALVE", "need_date": "2026-10-19", "qty": "50"}]

    result = _run(
        items,
        demand,
        {"VALVE": Decimal("65")},
        scheduled,
        as_of="2026-10-12",
        window=100,
    )
    planned = result["planned_orders"]

    # Exactly two planned orders.
    assert len(planned) == 2, f"expected 2 planned orders, got {len(planned)}: {planned}"

    by_need = {o["need_date"]: o for o in planned}

    # First order: covers week-3 shortfall.
    o3 = by_need.get("2026-10-26")
    assert o3 is not None, "expected planned order with need_date 2026-10-26"
    assert o3["qty"] == "50", f"week-3 qty should be 50 (gap 25 rounded to multiple 50), got {o3['qty']}"
    assert o3["release_date"] == "2026-10-12", f"release = 10-26 - 14d = 10-12, got {o3['release_date']}"
    assert o3["expedite"] is False, "release_date == as_of is not past; expedite must be False"

    # Second order: covers week-5 shortfall.
    o5 = by_need.get("2026-11-09")
    assert o5 is not None, "expected planned order with need_date 2026-11-09"
    assert o5["qty"] == "50", f"week-5 qty should be 50 (gap 45 rounded to multiple 50), got {o5['qty']}"
    assert o5["release_date"] == "2026-10-26", f"release = 11-09 - 14d = 10-26, got {o5['release_date']}"
    assert o5["expedite"] is False


def test_moq_and_multiple_enforce_both_constraints() -> None:
    """
    MOQ=100 and order_multiple=30: the order must be >= 100 AND a multiple of 30.
    Net requirement = 1 (tiny shortfall): result must be ceil_to_30(100) = 120, not 100.
    Net requirement = 110: next multiple of 30 above 110 that is also >= 100 = 120.
    Net requirement = 65: must be >= 100, then next multiple of 30 >= 100 = 120.
    """
    items = [
        {
            "sku": "X",
            "lead_time_days": "1",
            "moq": "100",
            "order_multiple": "30",
            "safety_stock": "0",
        }
    ]

    # Case 1: gap = 1 → moq=100 kicks in; ceil(100, 30) = 120.
    demand1 = [{"sku": "X", "need_date": "2026-10-14", "qty": "1"}]
    r1 = _run(items, demand1, {"X": Decimal("0")}, as_of="2026-10-12", window=10)
    assert len(r1["planned_orders"]) == 1
    assert r1["planned_orders"][0]["qty"] == "120", (
        f"moq=100, multiple=30: gap 1 should yield 120, got {r1['planned_orders'][0]['qty']}"
    )

    # Case 2: gap = 110 → already >= moq; next multiple of 30 above 110 = 120.
    demand2 = [{"sku": "X", "need_date": "2026-10-14", "qty": "110"}]
    r2 = _run(items, demand2, {"X": Decimal("0")}, as_of="2026-10-12", window=10)
    assert len(r2["planned_orders"]) == 1
    assert r2["planned_orders"][0]["qty"] == "120", (
        f"moq=100, multiple=30: gap 110 should yield 120, got {r2['planned_orders'][0]['qty']}"
    )
