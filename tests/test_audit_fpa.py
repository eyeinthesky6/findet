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
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr or result.stdout
    response = json.loads(result.stdout)
    assert isinstance(response, dict)
    return response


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


def test_paired_budget_handles_explicit_zero_and_unverified_scope(tmp_path: Path) -> None:
    scope = {"entity_id": "ACME", "period": "2026-04", "currency": "INR", "jurisdiction": "IN"}
    mapped = {**scope, "category": "freight"}
    budget = [{**mapped, "amount": 0}]
    actual = [{**mapped, "amount": "30000"}, {**mapped, "entity_id": "OTHER", "amount": "999999"}]
    flags = ("--scope-json", json.dumps(scope), "--require-paired-budget", "--variance-pct", "120")
    result = _fpa(tmp_path, *flags, budget=budget, actual=actual)
    variance, = result["findings"]
    assert variance["variance_amount"] == "30000.00"
    assert "percentage unavailable" in variance["calculation"]
    actual.append({"category": "freight", "amount": "1"})
    incomplete = _fpa(tmp_path, *flags, budget=budget, actual=actual)
    assert incomplete["findings"] == []
    assert any(gap["kind"] == "check_input_scope_unverified" for gap in incomplete["coverage_limitations"])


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


def test_fpa_uses_invoice_currency_for_revenue_cutoff_and_variance_bridge(tmp_path: Path) -> None:
    result = _fpa(
        tmp_path, "--default-currency", "KWD", "--tolerance", "0", "--min-variance-amount", "0",
        "--as-of-date", "2026-05-01",
        budget=[{"account_name": "Widgets", "qty": 2, "amount": "1.003"}],
        actual=[{"account_name": "Widgets", "qty": 3, "amount": "1.506"}],
        contracts=[{"contract_id": "C", "start_date": "2026-05-01", "end_date": "2026-05-02",
                    "billed_amount": "0.003", "recognized_revenue": "0.003"}],
        orders=[{"batch_id": "A", "gmv": "5.002"}],
        settlements=[{"batch_id": "A", "net_settlement": "5.001"}],
    )
    findings = {f["kind"]: f for f in result["findings"]}
    assert {kind: item["excess_amount"] for kind, item in findings.items()} == {
        "bva_variance_outlier": "0.503",
        "deferred_revenue_cutoff_violation": "0.001",
        "marketplace_settlement_leakage": "0.001",
    }
    assert "[Volume var: 0.502, Price var: 0.001]" in findings["bva_variance_outlier"]["calculation"]


def test_fpa_cli_runs_all_three_checks_with_partial_inputs(tmp_path: Path) -> None:
    contract = {"start_date": "2026-05-01", "billed_amount": 100, "recognized_revenue": 100}
    result = _fpa(
        tmp_path, "--min-variance-amount", "0", "--as-of-date", "2026-05-01",
        budget=[
            {"account_name": "Contractors", "qty": 5, "amount": 50},
            {"account_name": "Contractors", "amount": 50},
            {"account_name": "Widgets", "qty": 2, "amount": "1.01"},
        ],
        actual=[
            {"account_name": "Contractors", "qty": 10, "amount": 200},
            {"account_name": "Widgets", "qty": 3, "amount": "2.02"},
        ],
        contracts=[
            {**contract, "contract_id": "reversed", "end_date": "2026-04-30"},
            {**contract, "contract_id": "bad-date", "end_date": "2026-02-30"},
            {**contract, "contract_id": "bad-amount", "end_date": "2026-05-02", "billed_amount": "unknown"},
            {**contract, "contract_id": "same-day", "end_date": "2026-05-01"},
            {**contract, "contract_id": "half-earned", "end_date": "2026-05-02"},
        ],
        orders=[{"batch_id": "S1", "gmv": 500, "commission": 50}],
        settlements=[{"batch_id": "S1", "net_settlement": 300}],
    )
    contractor, widgets = [f for f in result["findings"] if f["kind"] == "bva_variance_outlier"]
    assert contractor["category"] == "contractors" and contractor["excess_amount"] == "100.00"
    assert "Volume var" not in contractor["calculation"]
    assert any(
        g["kind"] == "bva_volume_bridge_incomplete" and g["category"] == "contractors"
        for g in result["coverage_limitations"]
    )
    assert "[Volume var: 0.51, Price var: 0.50]" in widgets["calculation"]
    assert {citation["file"] for citation in widgets["citations"]} == {"budget.json", "actual.json"}
    assert [(f["contract_id"], f["excess_amount"]) for f in result["findings"] if f["kind"] == "deferred_revenue_cutoff_violation"] == [
        ("half-earned", "50.00"),
    ]
    assert [(f["batch_id"], f["excess_amount"]) for f in result["findings"] if f["kind"] == "marketplace_settlement_leakage"] == [
        ("S1", "150.00"),
    ]
    assert [(g["kind"], g.get("contract_id")) for g in result["coverage_limitations"]] == [
        ("bva_volume_bridge_incomplete", None), ("contract_date_range_invalid", "reversed"),
        ("contract_date_invalid", "bad-date"), ("contract_amount_invalid", "bad-amount"),
    ]
    assert [
        (g["contract_id"], g["citations"][0]["file"], g["citations"][0]["row"])
        for g in result["coverage_limitations"] if g["kind"] in {"contract_date_invalid", "contract_amount_invalid"}
    ] == [("bad-date", "contracts.json", 2), ("bad-amount", "contracts.json", 3)]


def test_mix_is_not_a_price_increase_and_unmatched_units_block_explanation(tmp_path: Path) -> None:
    def rows(a: int, b: int) -> list[dict[str, Any]]:
        return [{"category": "Products", "sku": sku, "unit": "piece", "qty": n, "amount": n * price}
                for sku, n, price in [("A", a, 10), ("B", b, 30)]]
    budget, actual = rows(8, 2), rows(2, 8)
    finding = _fpa(tmp_path, budget=budget, actual=actual)["findings"][0]
    assert finding["drivers"] == {"basis": "matched_products", "volume": "0.00", "mix": "120.00", "price": "0.00"}
    assert finding["variance_amount"] == "120.00"
    for change in [{"unit": "box"}, {"sku": "C"}, {"sku": ""}, {"unit": ""}]:
        result = _fpa(tmp_path, budget=budget, actual=[actual[0], {**actual[1], **change}])
        finding = result["findings"][0]
        assert "drivers" not in finding and "Price var" not in finding["calculation"]
        assert finding["variance_amount"] == "120.00"
        assert result["coverage_limitations"][0]["kind"] == "bva_volume_bridge_incomplete"


def test_cfo_preserves_product_identity_and_signed_driver_totals(tmp_path: Path, monkeypatch: Any) -> None:
    from decimal import Decimal
    monkeypatch.syspath_prepend(str(VERIFY.parent))
    from cfo_brief import _compute_budget_variance

    def row(sku: str, qty: int, value: str) -> dict[str, Any]:
        return {"account_name": "Goods", "account_role": "revenue", "product_id": sku, "uom": "kg",
                "qty": qty, "amount": value, "currency": "INR"}

    result = _compute_budget_variance(budget_rows=[row("A", 3, "10.00"), row("B", 7, "100.00")],
                                      pnl_rows=[row("A", 2, "5.00"), row("B", 2, "20.00")],
                                      pnl_totals={}, columns={}, coa={}, currency="INR",
                                      variance_pct=Decimal(0), min_variance_amount=Decimal(0), has_stale=False)
    assert result
    line = result["outliers"][0]
    assert line["drivers"]["volume"] == "-66.00"
    assert line["drivers"]["mix"] == "-8.76"
    assert line["drivers"]["price"] == "-10.24"
    assert sum(Decimal(line["drivers"][k]) for k in ("volume", "mix", "price")) == Decimal(line["variance"])
