"""Unfamiliar companies, adversarial maps and decision calculations."""
from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import department_analysis as tools
import scenario_plan
from finmath import FinDataError

SCOPE = {"entity": "Training", "period": "2026-09", "unit": "INR", "basis": "confirmed scoped exports"}
ENGINES = ["python"] + (["duckdb"] if importlib.util.find_spec("duckdb") else [])


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(("names", "quantities", "delta", "unbilled"), [
    ("Job Billed Received Ordered", (100, 80), "20", False),
    ("Auftrag Stunden Bestätigt Bestellt", (9, 6), "3", False),
    ("Viaje Facturado Recorrido Pedido", (400, 310), "90", True),
])
def test_agent_maps_only(tmp_path: Path, engine: str, names: str, quantities: tuple[int, int], delta: str, unbilled: bool) -> None:
    key, billed, received, ordered = names.split()
    a, b = quantities
    (tmp_path / "one.csv").write_text(f"{key},{billed}\nA,{a}\nB,5\n", encoding="utf-8")
    (tmp_path / "two.csv").write_text(f"{key},{ordered},{received}\nA,{a},{b}\nB,5,5\n"
                                      + ("C,30,30\n" if unbilled else ""), encoding="utf-8")
    plan: dict[str, Any] = {"scope": {**SCOPE, "unit": names},
                            "left": {"file": "one.csv", "key": key, "value": billed},
                            "right": {"file": "two.csv", "key": key, "value": received, "alternate": ordered},
                            "witnesses": [{"key": "A", "left": a, "right": b, "basis": "signed ticket A"}]}
    result = tools.run("compare", plan, tmp_path, engine)
    assert result["status"] == "compared" and result["differences"] == {"A": delta}
    assert result["right_only"] == (["C"] if unbilled else [])
    plan["right"].update(value=ordered, alternate=received)
    wrong = tools.run("compare", plan, tmp_path, engine)
    assert wrong["status"] == "incomplete" and not wrong["differences"]
    assert "contradicts witness" in str(wrong["holds"])
    plan["witnesses"] = [{"key": "B", "left": 5, "right": 5, "basis": "ticket B"}]
    assert "competing measures" in str(tools.run("compare", plan, tmp_path, engine)["holds"])
    plan["left"]["value"] = "Missing"
    with pytest.raises(FinDataError, match="Missing|existing columns"):
        tools.run("compare", plan, tmp_path, engine)


def test_unread_lines_duplicates_missing_controls_and_escape(tmp_path: Path) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("id,amount\n" + "".join(f"{i},ERR\n" if i < 18 else f"{i},10\n" for i in range(240)))
    (tmp_path / "other.csv").write_text("id,amount\nA,20\nA,20\n")
    plan: dict[str, Any] = {"scope": SCOPE, "left": {"key": "id", "value": "amount", "file": "bad.csv", "expected_rows": 250},
                            "right": {"key": "id", "value": "amount", "file": "other.csv"}}
    result = tools.run("compare", plan, tmp_path)
    assert result["status"] == "incomplete" and "left_total" not in result
    assert result["left"]["rows"] == 240 and [f["line"] for f in result["left"]["unread"]] == list(range(2, 20))
    assert result["right"]["duplicates"] == {"A": [2, 3]}
    assert any("Row count" in h for h in result["holds"])
    plan["right"]["file"] = "../other.csv"
    with pytest.raises(FinDataError):
        tools.run("compare", plan, tmp_path)


@pytest.mark.parametrize("engine", ENGINES)
def test_large_exact_decimal_not_float(tmp_path: Path, engine: str) -> None:
    spec = {"key": "Code", "value": "Amount"}
    for name, amount in (("a", "9007199254740993.000003"), ("b", "9007199254740993.000001")):
        (tmp_path / name).with_suffix(".csv").write_text(f"Code,Amount\n0034,{amount}\n")
    out = tools.run("compare", {"scope": SCOPE, "left": {**spec, "file": "a.csv"},
                               "right": {**spec, "file": "b.csv"}}, tmp_path, engine)
    assert out["differences"] == {"0034": "0.000002"} and out["status"] == "incomplete"


def test_promises_and_reversals_never_fund_payroll(tmp_path: Path) -> None:
    rows = [{"date": f"2026-09-0{idx}", "kind": kind, "amount": value, "id": str(idx), "basis": "test"}
            for idx, (kind, value) in enumerate([("settled", 50), ("reversal", 50), ("promise", 200),
                                                  ("obligation", 120), ("settled", 150)], 1)]
    plan = {"scope": SCOPE, "opening": 100, "restricted": 10, "rows": rows}
    cash = tools.run("ladder", plan, tmp_path)
    assert cash["first_shortfall"] == "2026-09-04" and cash["funding_gap"] == 30 and cash["closing_available"] == 120
    rows.append(rows[-1])
    with pytest.raises(FinDataError):
        tools.run("ladder", plan, tmp_path)


def test_project_scope_and_price_floor(tmp_path: Path) -> None:
    rows = [{"id": k, "group": g, "amount": 600, "approved_for_group": False, "basis": "requests"}
            for k, g in [("1", "A"), ("2", "A"), ("3", "B")]]
    result = tools.run("approvals", {"scope": SCOPE, "threshold": 1000, "rule": "per project", "rows": rows}, tmp_path)
    assert result["verify_authority"] == ["A"] and not result["execution_authorized"]
    pilot = tools.run("pilot", {"scope": SCOPE, "price": 500, "variable_cost": 300, "fixed_cost": 5500,
                                "demand": 20, "capacity": 30, "basis": "test"}, tmp_path)
    assert pilot["break_even_units"] == 28 and pilot["price_floor"] == 575 and pilot["incremental_result"] == -1500


def test_contribution_bridge_and_residual(tmp_path: Path) -> None:
    lines = [{"line": "A", "old_units": 10, "units": 12, "old_price": 20, "price": 18, "old_cost": 10, "cost": 11, "basis": "sales"}]
    plan = {"scope": SCOPE, "prior_total": 100, "current_total": 84, "rows": lines}
    result = tools.run("bridge", plan, tmp_path)
    assert result["status"] == "tied" and result["delta"] == -16
    assert result["lines"][0]["price"] == -24 and result["lines"][0]["unit_cost"] == -12
    assert tools.run("bridge", {**plan, "current_total": 85}, tmp_path)["status"] == "hold"


def test_linked_financial_model() -> None:
    model = {"basis": "opening trial balance and loan schedule", "receivables": 40, "payables": 25,
             "fixed_assets": 100, "debt": 50, "equity": 165, "pay_down_ap": [25, 0], "principal": [10, 15],
             "interest": [5, 4], "depreciation": [10, 10], "draws": [0, 20]}
    plan = {"statements": model, "opening_cash": 100, "monthly_operating_expenses": 20, "currency": "INR",
            "start_month": "2026-09", "prior_receipts": [40, 0], "sales_plan": [{"name": "Services", "basis": "pilot",
            "units": [1, 2], "price": 100, "unit_cost": 40, "lag_months": 1}]}
    result = scenario_plan.run_scenarios(plan, [{"name": "Capex", "capital_cash_outlay": 75, "defer_ap_amount": 25}], 2)
    first, last = result["baseline"]
    assert first["profit"] == "25.00" and first["cash_end"] == "40.00"
    assert first["assets"] == "230.00" and first["balance_difference"] == "0.00"
    assert last["profit"] == "86.00" and last["cash_end"] == "41.00"
    assert last["debt"] == "45.00" and last["receivables"] == "200.00"
    assert result["scenarios"][0]["months"][1]["cash_end"] == "-34.00"
    for change in ({"equity": 164}, {"principal": [99, 0]}, {"pay_down_ap": [26, 0]}, {"depreciation": [0, 120]}):
        with pytest.raises(FinDataError):
            scenario_plan.run_scenarios({**plan, "statements": {**model, **change}}, [], 2)
    assert Decimal(last["cash_end"]) + Decimal(last["fixed_assets"]) + Decimal(last["receivables"]) == Decimal(last["assets"])


def test_loan_with_real_optional_dependency(tmp_path: Path) -> None:
    pytest.importorskip("numpy_financial")
    plan = {"scope": SCOPE, "opening": 120000, "monthly_rate_pct": "1", "months": 12, "basis": "contract"}
    out = tools.run("loan", plan, tmp_path)
    assert out["regular_payment"] == Decimal("10661.85")
    assert out["schedule"][0]["interest"] == 1200 and out["schedule"][-1]["debt"] == 0
    assert sum(r["principal"] for r in out["schedule"]) == 120000
    interest_free = tools.run("loan", {**plan, "monthly_rate_pct": 0}, tmp_path)
    assert interest_free["regular_payment"] == 10000 and not interest_free["total_interest"]


def test_legacy_filing_rejected_and_settled_pay_retry(tmp_path: Path) -> None:
    def event(item: str, i: int, state: str) -> dict[str, str]:
        return {"item": item, "state": state, "id": item + str(i), "at": f"2026-09-0{i}", "basis": "history"}

    rows = [event("staff", 1, "settled"), event("filing", 2, "rejected"), event("filing", 1, "submitted"),
            event("staff", 2, "retry")]
    plan = {"scope": SCOPE, "rows": rows}
    report = tools.run("timeline", plan, tmp_path)
    assert not report["execution_authorized"] and report["items"]["filing"]["needs_follow_up"]
    assert report["items"]["staff"]["settled_with_retry"]
    rows.extend([event("staff", 3, "cancelled"), event("filing", 3, "accepted")])
    assert not any(x["needs_follow_up"] for x in tools.run("timeline", plan, tmp_path)["items"].values())
    rows.append(event("staff", 4, "settled"))
    assert tools.run("timeline", plan, tmp_path)["items"]["staff"]["possible_duplicate"]


def test_preserved_forecast_cannot_be_replaced_with_revised_plan(tmp_path: Path) -> None:
    base = {"currency": "INR", "start_month": "2026-08", "opening_cash": 100, "monthly_operating_expenses": 20,
            "prior_receipts": [0, 0], "sales_plan": [{"name": "service", "basis": "pilot", "price": 100,
                                                      "units": [2, 3], "unit_cost": 30, "lag_months": 1}]}
    report = scenario_plan.run_scenarios(base, [], 2)
    path = tmp_path / "forecast.json"
    path.write_text(json.dumps(report))
    from finmath import sha256_file

    plan: dict[str, Any] = {"scope": SCOPE, "forecast": path.name, "sha256": sha256_file(path),
            "rows": [{"period": "2026-09", "revenue": 290, "profit": None,
                      "cash_collected": 120, "cash_end": 30, "basis": "bank statement and books"}]}
    delta = tools.run("variance", plan, tmp_path)
    assert delta["by_month"]["2026-09"]["cash_collected"]["actual_less_expected"] == -80
    assert delta["unknown"] == ["2026-09.profit"] and delta["not_remeasured"] == ["2026-08"]
    plan["rows"].append({"period": "2026-08", "revenue": 210, "profit": 40, "cash_collected": 10,
                          "cash_end": 50, "basis": "ledger and bank"})
    summary = tools.run("variance", plan, tmp_path)["observed_summary"]
    assert summary["cash_end"]["actual"] == 30 and summary["revenue"]["actual"] == 500
    assert summary["profit"]["actual"] is None
    path.write_text("{}")
    with pytest.raises(FinDataError, match="changed"):
        tools.run("variance", plan, tmp_path)


def test_mix_is_split_only_for_confirmed_comparable_products(tmp_path: Path) -> None:
    lines = [{"line": key, "old_units": q, "units": n, "old_price": p, "price": p, "old_cost": 0,
              "cost": 0, "basis": "sales"} for key, q, n, p in [("A", 10, 6, 10), ("B", 10, 18, 20)]]
    plan = {"scope": SCOPE, "prior_total": 300, "current_total": 420, "rows": lines}
    assert "continuing_lines" not in tools.run("bridge", plan, tmp_path)
    out = tools.run("bridge", {**plan, "comparable_unit": "tickets"}, tmp_path)
    assert out["continuing_lines"] == {"unit": "tickets", "volume": 60, "mix": 60, "combined": 120}


def test_private_output_is_create_only_and_scoped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    plan = tmp_path / "input.json"
    plan.write_text(json.dumps({"scope": SCOPE, "price": 10, "variable_cost": 2, "fixed_cost": 25,
                                "demand": 4, "capacity": 6, "basis": "term sheet"}))
    root = tmp_path / "private"
    root.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    args = ["department_analysis.py", "pilot", "--plan", str(plan), "--out"]
    monkeypatch.setattr(sys, "argv", [*args, "paper.json"])
    assert tools.main() == 0
    assert json.loads(capsys.readouterr().out)["execution_authorized"] is False
    assert tools.main() == 2
    monkeypatch.setattr(sys, "argv", [*args, "../elsewhere.json"])
    assert tools.main() == 2
    assert not (tmp_path / "elsewhere.json").exists()


def test_crossfoot_same_sheet_and_block_circular_mapping(tmp_path: Path) -> None:
    (tmp_path / "prior.csv").write_text("period,sales,cost,rent,profit\n2026-09,1200,400,500,350\n")
    row = {"file": "prior.csv", "key": "period"}
    plan: dict[str, Any] = {"scope": SCOPE, "left": {**row, "value": "profit"},
                            "right": {**row, "value": {"plus": ["sales"], "minus": ["cost", "rent"]}},
                            "witnesses": [{"key": "2026-09", "left": 350, "right": 300, "basis": "statement row two"}]}
    out = tools.run("compare", plan, tmp_path)
    assert out["differences"] == {"2026-09": "50"} and out["evidence"] == "same-source arithmetic only"
    plan["right"]["value"] = "profit"
    plan["witnesses"][0]["right"] = 350
    assert tools.run("compare", plan, tmp_path)["status"] == "incomplete"


def test_monthly_simulator_exposes_only_the_released_month(tmp_path: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
    from department_months import stage
    from grade_department_months import audit

    for company in ("River", "Orchid"):
        directory = tmp_path / company
        stage(directory, company, 0)
        assert all("2026-07" in p.name for p in directory.iterdir())
        assert not audit(tmp_path, directory, company, 0, "")["passed"]
        with pytest.raises(FileExistsError):
            stage(directory, company, 0)
        stage(directory, company, 1)
        stage(directory, company, 2)
        assert not audit(tmp_path, directory, company, 2, "")["changed"]
        (directory / "bank_2026-08.csv").write_text("edited")
        assert audit(tmp_path, directory, company, 2, "")["changed"] == ["bank_2026-08.csv"]
