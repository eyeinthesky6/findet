"""Deterministic time-phased MRP netting (per need-date bucket)."""
from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import mrp_netting  # noqa: E402


def test_time_phased_buckets_not_consolidated() -> None:
    items = [{"sku": "A", "lead_time_days": "5", "moq": "0", "order_multiple": "10", "safety_stock": "100"}]
    demand = [
        {"sku": "A", "need_date": "2026-10-12", "qty": "80"},
        {"sku": "A", "need_date": "2026-10-21", "qty": "50"},
        {"sku": "A", "need_date": "2026-11-04", "qty": "10"},
    ]
    result = mrp_netting.net_requirements(
        items, demand, {"A": Decimal("50")}, [],
        as_of=date(2026, 10, 12), release_window_days=14)
    planned = result["planned_orders"]
    assert [(p["need_date"], p["qty"]) for p in planned] == [("2026-10-12", "130"), ("2026-10-21", "50")]
    assert planned[0]["release_date"] == "2026-10-07"
    assert planned[0]["expedite"] is True
    assert planned[1]["expedite"] is False
    assert [p["need_date"] for p in result["planned_not_released"]] == ["2026-11-04"]
