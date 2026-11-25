from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


VERIFY = Path(__file__).resolve().parents[1] / "scripts" / "verify_checks.py"


def _fpa(tmp_path: Path, *flags: str, **inputs: list[dict[str, Any]]) -> dict[str, Any]:
    args = [sys.executable, "-B", str(VERIFY), "fpa-audit", "--default-currency", "INR", *flags]
    for name, rows in inputs.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        args.extend((f"--{name}", str(path)))
    result = subprocess.run(args, capture_output=True, check=True, text=True, encoding="utf-8")
    return json.loads(result.stdout)


def test_marketplace_batch_shortfalls_cannot_cancel(tmp_path: Path) -> None:
    orders = [
        {"settlement_batch_id": "B1", "gmv": 750, "returns": 20, "fee": 30},
        {"settlement_batch_id": "B1", "gmv": 300},
        {"settlement_batch_id": "B2", "gmv": 1000},
    ]
    payouts = [
        {"batch_id": "B1", "payout_id": "P-1", "net_settlement": 500},
        {"batch_id": "B2", "payout_id": "P-2", "net_settlement": 1500},
    ]
    result = _fpa(tmp_path, orders=orders, settlements=payouts)
    assert result["coverage_limitations"] == []
    assert [
        (row["kind"], row["batch_id"], row["expected_net"], row["actual_settled"], row["excess_amount"])
        for row in result["findings"]
    ] == [
        ("marketplace_settlement_leakage", "B1", "1000.00", "500.00", "500.00"),
        ("marketplace_settlement_overage", "B2", "1000.00", "1500.00", "500.00"),
    ]
    assert sum(c["file"] == "orders.json" for c in result["findings"][0]["citations"]) == 2


def test_marketplace_keeps_explicit_zero_and_reports_legacy_scope(tmp_path: Path) -> None:
    result = _fpa(
        tmp_path,
        orders=[{"gmv": 100, "returns": 0, "refund_amount": 100}],
        settlements=[{"settlement_id": "S1", "net_settlement": 0, "amount": 100}],
    )
    finding, = result["findings"]
    assert finding["actual_settled"] == "0.00" and finding["excess_amount"] == "100.00"
    assert finding["status"] == "unexplained_anomaly"
    assert result["coverage_limitations"][0]["kind"] == "marketplace_settlement_scope_unverified"


def test_marketplace_reports_unresolved_or_unmatched_ids_without_pooling(tmp_path: Path) -> None:
    result = _fpa(
        tmp_path,
        orders=[{"batch_id": "B1", "gmv": 100}, {"batch_id": "only-orders", "gmv": 100}],
        settlements=[{"batch_id": "B1", "amount": 75}, {"amount": 25}, {"batch_id": "only-bank", "amount": 100}],
    )
    finding, = result["findings"]
    assert (finding["batch_id"], finding["excess_amount"], finding["status"]) == ("B1", "25.00", "unexplained_anomaly")
    coverage, = result["coverage_limitations"]
    assert coverage["unassigned_settlement_rows"] == 1
    assert coverage["batches_without_settlements"] == ["only-orders"]
    assert coverage["batches_without_orders"] == ["only-bank"]

    unscoped = _fpa(
        tmp_path,
        orders=[{"gmv": 200}],
        settlements=[{"settlement_id": "S1", "amount": 150}, {"settlement_id": "S2", "amount": 50}],
    )
    assert unscoped["findings"] == []
    assert unscoped["coverage_limitations"][0]["kind"] == "marketplace_settlement_batch_unresolved"


def test_saas_invalid_term_has_no_earned_value_and_one_day_term_is_valid(tmp_path: Path) -> None:
    base = {"start_date": "2026-05-01", "billed_amount": 100, "recognized_revenue": 100}
    result = _fpa(
        tmp_path, "--as-of-date", "2026-05-01",
        contracts=[
            {**base, "contract_id": "reversed", "end_date": "2026-04-30"},
            {**base, "contract_id": "same-day", "end_date": "2026-05-01"},
            {**base, "contract_id": "half-earned", "end_date": "2026-05-02"},
        ],
    )
    finding, = result["findings"]
    assert (finding["contract_id"], finding["excess_amount"]) == ("half-earned", "50.00")
    limitation, = result["coverage_limitations"]
    assert (limitation["kind"], limitation["contract_id"]) == ("contract_date_range_invalid", "reversed")


def test_budget_variance_display_conserves_the_difference(tmp_path: Path) -> None:
    result = _fpa(
        tmp_path, "--min-variance-amount", "0",
        budget=[{"account_name": "Widgets", "qty": 2, "amount": "1.01"}],
        actual=[{"account_name": "Widgets", "qty": 3, "amount": "2.02"}],
    )
    finding, = result["findings"]
    assert finding["excess_amount"] == "1.01"
    assert "[Volume var: 0.51, Price var: 0.50]" in finding["calculation"]
    assert {citation["file"] for citation in finding["citations"]} == {"budget.json", "actual.json"}
