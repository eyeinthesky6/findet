from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write


def _row(period: str, metric: str, amount: str, **extra: str) -> dict[str, str]:
    day = "30" if period.endswith("-09") else "31"
    return {**_scope(period), "basis": "standalone", "as_of": f"{period}-{day}", "display_quantum": "1000",
            "metric": metric, "amount": amount, **extra}


def test_public_company_working_capital_carries_the_same_collections_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    # Enser Communications FY26 annual report, standalone balance sheet and Notes 15/19, and H1 FY27 standalone cash flow.
    annual = _case(tmp_path, "2026-03")
    review = _case(tmp_path, "2026-09")
    fy25 = _write(tmp_path / "fy25.json", [_row("2025-03", "trade_receivables", "238629000")])
    fy26 = _write(tmp_path / "fy26.json", [
        _row("2026-03", "trade_receivables", "415427000", available_on="2026-09-07"),
        _row("2026-03", "inventory", "2057000"),
        _row("2026-03", "trade_payables", "164023000"),
        _row("2026-03", "sales_proxy", "856836000", from_date="2025-04-01"),
    ])
    ageing = _write(tmp_path / "ageing-march.json", [
        _row("2026-03", "ageing_band", value, min_age_months=low, max_age_months=high, available_on="2026-09-07")
        for low, high, value in (("0", "6", "60841000"), ("6", "12", "213892000"), ("12", "24", "140694000"),
                                 ("24", "36", "0"), ("36", "", "0"))
    ])

    def run(case: Path, current: str, prior: str, prior_period: str, **extra: str) -> dict[str, Any]:
        plan = _write(tmp_path / f"{case.name}-working-plan.json", {"modules": {"working_capital": {
            "inputs": {"working_capital": current, "prior_working_capital": prior, **extra}, "prior_period": prior_period,
        }}})
        return _run("finance_department.py", "run", "--case-dir", case, "--plan", plan, "--module", "working_capital")

    initial = run(annual, fy26, fy25, "2025-03", ar_ageing=ageing)
    module = initial["workstreams"]["working_capital"]
    report = module["working_capital"]
    assert report["ageing"]["status"] == "exact" and report["ageing"]["aged_12_months_or_more"] == "140694000.00"
    assert report["dso"]["status"] == "estimate" and report["dpo"]["status"] == "unknown"
    decision_id = module["collections_decision_id"]
    decision, = initial["decision_followthrough"]["items"]
    assert decision["status"] == "proposed" and decision["due_date"] == "2026-09-14"
    interim = _write(tmp_path / "september.json", [
        _row("2026-09", "trade_receivables", "344288000", available_on="2026-11-14"),
        _row("2026-09", "inventory", "2346000"),
        _row("2026-09", "trade_payables", "53445000"),
        _row("2026-09", "cashflow_ar_movement", "71138000", from_date="2026-04-01"),
        _row("2026-09", "cashflow_inventory_movement", "-289000", from_date="2026-04-01"),
        _row("2026-09", "cashflow_ap_movement", "-110578000", from_date="2026-04-01"),
    ])
    followup = run(review, interim, fy26, "2026-03")
    latest = followup["workstreams"]["working_capital"]
    report = latest["working_capital"]
    cashflow = report["receivables_cashflow_bridge"]
    assert (cashflow["status"], cashflow["balance_decrease"], cashflow["difference"]) == ("within_display_rounding", "71139000.00", "1000.00")
    assert report["reported_trade_cashflow_adjustments"] == "-39729000.00"
    assert report["cash_collection_status"] == "invoice_and_bank_evidence_needed"
    assert latest["collections_decision_id"] == decision_id
    continuing, = followup["decision_followthrough"]["items"]
    assert (continuing["decision_id"], continuing["status"]) == (decision_id, "proposed")
    assert followup["report"]["status"] == "reviewed", followup["report"]
    management = Path(followup["management_pack"]).read_text(encoding="utf-8")
    assert "posted bank credits" in management


def test_cash_conversion_uses_matched_opening_and_same_period_flows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    balances = [("trade_receivables", "10000"), ("inventory", "20000"), ("trade_payables", "15000")]
    prior = _write(tmp_path / "prior.json", [_row("2026-03", key, val) for key, val in balances])
    current_rows = [_row("2026-09", key, val) for key, val in balances]
    flows = [_row("2026-09", key, val, from_date="2026-04-01") for key, val in
             (("credit_sales", "100000"), ("cost_of_sales", "80000"), ("credit_purchases", "75000"))]
    current = _write(tmp_path / "current.json", [*current_rows, *flows, _row("2026-09", "trade_receivables", "999000", entity_id="OTHER")])

    def check() -> dict[str, Any]:
        response = _run("verify_checks.py", "working-capital", "--working-capital", current, "--prior-working-capital", prior,
                    "--scope-json", json.dumps({**_scope("2026-09"), "prior_period": "2026-03"}))["working_capital"]
        assert isinstance(response, dict)
        return response

    result = check()
    assert result["operating_working_capital"] == "15000.00"
    assert result["dso"]["days"] == "18.30"
    assert result["cash_conversion_cycle"] == {"status": "derived", "days": "27.45", "from_date": "2026-04-01"}
    _write(Path(current), [*current_rows, *flows[:2], {**flows[-1], "from_date": "2026-05-01"}])
    assert check()["cash_conversion_cycle"]["status"] == "unknown"
    _write(Path(current), [*current_rows, *flows, {**current_rows[0], "entity_id": ""}])
    assert check()["status"] == "evidence_needed"
