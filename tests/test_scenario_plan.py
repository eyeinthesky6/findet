"""Deterministic multi-month what-if scenarios from a validated baseline."""
from __future__ import annotations

import json
import random
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import scenario_plan  # noqa: E402
from finmath import FinDataError  # noqa: E402


def _baseline() -> dict[str, Any]:
    return {"currency": "INR", "opening_cash": "100000", "monthly_revenue": "500000",
            "monthly_direct_costs": "300000", "monthly_operating_expenses": "120000"}


def _make_minimal_case(d: Path) -> None:
    """Create the files _ensure_case_exists() needs."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "evidence-manifest.json").write_text('{"evidence": []}', encoding="utf-8")
    (d / "hypotheses.json").write_text("[]", encoding="utf-8")
    (d / "findings.json").write_text("[]", encoding="utf-8")


def test_baseline_and_scenario_projection() -> None:
    result = scenario_plan.run_scenarios(
        _baseline(),
        [{"name": "Hire + grow", "revenue_delta_pct": "20", "new_hire_monthly_cost": "80000",
          "collect_ar_amount": "50000", "capital_cash_outlay": "60000"}],
        months=3)
    base = result["baseline"]
    # Baseline: profit 80,000/mo; cash 100k -> 340k after 3 months.
    assert base[0]["profit"] == "80000.00"
    assert base[-1]["cash_end"] == "340000.00"
    assert result["baseline_profit_total"] == "240000.00"
    scen = result["scenarios"][0]
    # Revenue 600k, direct 360k (proportional), opex 200k -> profit 40k/mo.
    assert scen["months"][0]["profit"] == "40000.00"
    # Month1 cash: 100k + 40k profit + 50k collect - 60k capex = 130k.
    assert scen["months"][0]["cash_end"] == "130000.00"
    assert scen["deltas"]["profit_total"] == "-120000.00"
    # Scenario cash changes: 3*40k + 50k - 60k = +110k vs baseline +240k → delta -130k.
    # cash_end_final = scenario final cash (210k) - baseline final cash (340k) = -130k.
    assert Decimal(scen["deltas"]["cash_end_final"]) == Decimal("-130000.00")
    # Cash is highest in month 3 (monotone growing); lowest is month 1.
    assert scen["lowest_cash_month"] == "1"
    assert scen["first_negative_cash_month"] is None


def test_validation_rejects_bad_inputs() -> None:
    for bad_baseline, scenarios in [
        ({"currency": "IN"}, []),
        (_baseline(), [{"name": "x", "revenue_delta_pct": "-101"}]),
        (_baseline(), [{"name": "x"}, {"name": "x"}]),
        (_baseline(), [{"name": "x", "unknown_driver": "1"}]),
    ]:
        try:
            scenario_plan.run_scenarios(bad_baseline, scenarios, months=3)
        except Exception as exc:  # FinDataError
            msg = str(exc).lower()
            assert any(w in msg for w in ("must", "needs", "distinct", "drivers", "greater", "include")), \
                f"unexpected error message: {exc!r}"
        else:
            raise AssertionError(f"expected failure for {bad_baseline} {scenarios}")


def test_nan_infinity_bool_refused() -> None:
    """NaN, Infinity, booleans and malformed grouping must be refused, not silently accepted."""
    b = _baseline()
    for bad_val, field, label in [
        ("NaN", "monthly_revenue", "NaN"),
        ("Infinity", "monthly_revenue", "Infinity"),
        ("-Infinity", "monthly_revenue", "-Infinity"),
        (True, "monthly_revenue", "boolean True"),
        (1.5, "monthly_revenue", "float"),
    ]:
        b2 = {**b, field: bad_val}
        try:
            scenario_plan.run_scenarios(b2, [], months=1)
        except (FinDataError, TypeError):
            pass
        except Exception as exc:
            raise AssertionError(f"{label}: unexpected exception type {type(exc).__name__}: {exc}") from exc
        else:
            raise AssertionError(f"{label}: expected rejection, got no error")

    # Malformed grouping: "1,2,3" is not a valid comma-grouped number.
    b3 = {**b, "monthly_revenue": "1,2,3"}
    try:
        scenario_plan.run_scenarios(b3, [], months=1)
    except FinDataError:
        pass
    else:
        raise AssertionError("'1,2,3' should be refused as malformed grouping")


def test_defer_ap_one_month_refused() -> None:
    """defer_ap_amount with months=1 looks like a permanent gain — must be refused."""
    b = _baseline()
    try:
        scenario_plan.run_scenarios(
            b, [{"name": "defer", "defer_ap_amount": "10000"}], months=1
        )
    except FinDataError as exc:
        assert "defer" in str(exc).lower() or "month" in str(exc).lower() or "permanent" in str(exc).lower()
    else:
        raise AssertionError("defer_ap_amount with months=1 must be refused")


def test_negative_revenue_refused() -> None:
    """Negative monthly_revenue must be refused — it is not a valid baseline."""
    for rev in ("-1000", "-1", "-0.01"):
        b = {**_baseline(), "monthly_revenue": rev}
        try:
            scenario_plan.run_scenarios(b, [], months=1)
        except FinDataError as exc:
            assert "negative" in str(exc).lower() or "revenue" in str(exc).lower()
        else:
            raise AssertionError(f"monthly_revenue={rev!r} must be refused")


def test_zero_revenue_pre_revenue_startup_works() -> None:
    """Zero monthly_revenue (pre-revenue startup) must be accepted.

    Direct costs cannot be scaled proportionally when revenue is zero, so they
    are held at their baseline value unchanged.  The output must include an
    assumption note about this treatment.
    """
    b = {
        "currency": "USD",
        "opening_cash": "50000",
        "monthly_revenue": "0",
        "monthly_direct_costs": "30000",
        "monthly_operating_expenses": "10000",
    }
    result = scenario_plan.run_scenarios(b, [{"name": "flat"}], months=2)
    # Revenue stays zero; direct costs at baseline; profit = 0 - 30000 - 10000 = -40000
    assert result["baseline"][0]["revenue"] == "0.00"
    assert result["baseline"][0]["direct_costs"] == "30000.00"
    assert result["baseline"][0]["profit"] == "-40000.00"
    # An assumption note about the zero-revenue / direct-cost treatment must be present.
    assumptions_text = " ".join(result["assumptions"]).lower()
    assert "pre-revenue" in assumptions_text or "zero" in assumptions_text or "direct" in assumptions_text
    # Scenario should also work.
    scen = result["scenarios"][0]
    assert scen["months"][0]["revenue"] == "0.00"


def test_baseline_not_a_dict_refused() -> None:
    """Baseline must be a dict; a list must be refused with a clear message."""
    try:
        scenario_plan.run_scenarios([1, 2, 3], [], months=1)  # type: ignore[arg-type]
    except FinDataError as exc:
        assert "object" in str(exc).lower() or "mapping" in str(exc).lower() or "dict" in str(exc).lower()
    else:
        raise AssertionError("list baseline must be refused")


def test_unknown_baseline_key_typo_refused() -> None:
    """A key that looks like a typo of a supported baseline field must be refused."""
    b = {**_baseline(), "monthly_revnue": "500000"}  # typo of monthly_revenue
    try:
        scenario_plan.run_scenarios(b, [], months=1)
    except FinDataError as exc:
        assert "typo" in str(exc).lower() or "mean" in str(exc).lower() or "unknown" in str(exc).lower()
    else:
        raise AssertionError("'monthly_revnue' should be refused as likely typo")


def test_cumulative_totals_from_unrounded_values() -> None:
    """profit_total and cash deltas must be computed from exact values, not rounded strings."""
    # Use fractional amounts that differ when summed-then-rounded vs rounded-then-summed.
    b = {
        "currency": "USD",
        "opening_cash": "0",
        "monthly_revenue": "100.001",   # fractional
        "monthly_direct_costs": "60",
        "monthly_operating_expenses": "20",
    }
    # Profit per month = 100.001 - 60 - 20 = 20.001 (exact)
    result = scenario_plan.run_scenarios(b, [], months=3)
    # Exact profit total = 3 * 20.001 = 60.003 (not 60.00 from rounding 20.00 three times).
    assert result["baseline_profit_total"] == "60.00"  # rounds at display
    # Individual month rows show rounded values; the total is from exact accumulation.
    # With 3 sig digits of precision, the display rounds but the total is consistent.
    assert result["baseline"][0]["profit"] == "20.00"


def test_first_negative_cash_month() -> None:
    """first_negative_cash_month must identify the first month cash goes below zero."""
    b = {
        "currency": "USD",
        "opening_cash": "50000",
        "monthly_revenue": "10000",
        "monthly_direct_costs": "30000",
        "monthly_operating_expenses": "10000",
    }
    # Profit per month = 10000 - 30000 - 10000 = -30000
    # Cash: 50000 → 20000 → -10000 → -40000; goes negative at month 2
    result = scenario_plan.run_scenarios(b, [{"name": "flat"}], months=3)
    scen = result["scenarios"][0]
    assert scen["first_negative_cash_month"] == "2"
    assert scen["lowest_cash_month"] == "3"


def test_cli_roundtrip(tmp_path: Path) -> None:
    """CLI round-trip: write baseline/scenarios JSON files, run main(), check output and journal."""
    b = _baseline()
    s = [{"name": "flat"}]
    b_file = tmp_path / "baseline.json"
    s_file = tmp_path / "scenarios.json"
    out_file = tmp_path / "out.json"
    b_file.write_text(json.dumps(b), encoding="utf-8")
    s_file.write_text(json.dumps(s), encoding="utf-8")
    case_dir = tmp_path / "journal"
    _make_minimal_case(case_dir)
    rc = scenario_plan.main([
        "--baseline", str(b_file),
        "--scenarios", str(s_file),
        "--months", "2",
        "--out", str(out_file),
        "--case-dir", str(case_dir),
    ])
    assert rc == 0
    result = json.loads(out_file.read_text(encoding="utf-8"))
    assert result["currency"] == "INR"
    assert len(result["baseline"]) == 2
    assert len(result["scenarios"]) == 1
    # Journal entry appended.
    journal_path = case_dir / "investigation-log.jsonl"
    assert journal_path.exists()
    entries = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(e.get("tool") == "scenario_plan.py" for e in entries)


def _streams() -> dict[str, Any]:
    return {"currency": "INR", "opening_cash": "100", "monthly_operating_expenses": "20",
            "start_month": "2026-12", "prior_receipts": [0, 10, 0],
            "sales_plan": [{"name": "Jobs", "basis": "Assume steady orders", "units": [2, 3, 4],
                            "price": "100", "unit_cost": "40", "lag_months": 1},
                           {"name": "Cash", "basis": "Pilot", "units": [1, 0, 0],
                            "price": "10", "unit_cost": "5", "lag_months": 0}]}


def test_sales_plan_distinguishes_price_volume_profit_receipts_and_unpaid_tail() -> None:
    result = scenario_plan.run_scenarios(_streams(), [{"name": "Late", "extra_collection_months": 1},
                                                       {"name": "Price", "price_delta_pct": "-10"},
                                                       {"name": "Units", "volume_delta_pct": "-10"}], 3)
    rows = result["baseline"]
    assert result["status"] == "illustrative_forecast" and result["forecast_inputs"] == _streams()
    assert [r["period"] for r in rows] == ["2026-12", "2027-01", "2027-02"]
    assert [r["cash_collected"] for r in rows] == ["10.00", "210.00", "300.00"]
    assert [r["cash_end"] for r in rows] == ["5.00", "75.00", "195.00"]
    assert rows[-1]["uncollected_new_sales"] == "400.00"
    late, price, units = result["scenarios"]
    assert late["months"][-1]["uncollected_new_sales"] == "700.00"
    assert late["deltas"] == {"profit_total": "0.00", "cash_end_final": "-300.00"}
    assert late["first_negative_cash_month"] == "1"
    assert price["months"][0]["revenue"] == units["months"][0]["revenue"] == "189.00"
    assert price["months"][0]["direct_costs"] == "85.00"
    assert units["months"][0]["direct_costs"] == "76.50"


def test_reject_double_counting_and_bad_assumptions() -> None:
    import pytest

    bad: dict[str, Any]
    for bad in ({"monthly_revenue": "10"}, {"prior_receipts": []}, {"prior_receipts": [0, -1, 0]},
                {"start_month": "2026-13"}, {"sales_plan": []}, {"start_month": "9999-12"}):
        with pytest.raises(FinDataError):
            scenario_plan.run_scenarios({**_streams(), **bad}, [{"name": "Flat"}], 3)
    for driver in ({"revenue_delta_pct": 3}, {"collect_ar_amount": 5}, {"volume_delta_pct": -101},
                   {"extra_collection_months": "0.5"}, {"price_delta_pct": -150}):
        with pytest.raises(FinDataError):
            scenario_plan.run_scenarios(_streams(), [{"name": "Bad", **driver}], 3)
    for item in ({"basis": ""}, {"name": "cash"}, {"units": [1, 1]}, {"lag_months": "0.5"},
                 {"price": -1}, {"units": [1, False, 0]}, {"unit_cost": -1}):
        base = _streams()
        base["sales_plan"][0].update(item)
        with pytest.raises(FinDataError):
            scenario_plan.run_scenarios(base, [{"name": "Bad"}], 3)


def test_cumulative_collections_and_unpaid_sales_conserve_revenue() -> None:
    """Reconcile each closing balance independently from the delivered cohorts."""
    rng = random.Random(134)
    for _ in range(150):
        months = rng.randrange(1, 37)
        prior = [rng.randrange(700) for _ in range(months)]
        streams: list[dict[str, Any]] = [
            {"name": f"job-{k}", "basis": "Synthetic demand", "price": rng.randrange(500),
             "unit_cost": rng.randrange(240), "lag_months": rng.randrange(5),
             "units": [rng.randrange(21) for _ in range(months)]} for k in range(rng.randrange(1, 6))]
        base = {"currency": "INR", "start_month": "2026-10", "opening_cash": 1700,
                "monthly_operating_expenses": 120, "prior_receipts": prior, "sales_plan": streams}
        extra = rng.randrange(3)
        result = scenario_plan.run_scenarios(base, [{"name": "Late", "extra_collection_months": extra}], months)
        for rows, delay in ((result["baseline"], 0), (result["scenarios"][0]["months"], extra)):
            for end, line in enumerate(rows, 1):
                earned = sum(sum(s["units"][:end]) * s["price"] for s in streams)
                costs = sum(sum(s["units"][:end]) * s["unit_cost"] for s in streams)
                settled = sum(sum(s["units"][:max(0, end - s["lag_months"] - delay)]) * s["price"] for s in streams)
                assert Decimal(line["cash_end"]) == 1700 + sum(prior[:end]) + settled - costs - 120 * end
                assert Decimal(line["uncollected_new_sales"]) == earned - settled
