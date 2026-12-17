"""A profitable order can still crowd out payroll before the customer pays."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write


def _example() -> dict[str, Any]:
    return {
        "scope": _scope("2026-04"), "question": "Can we take this order?", "start": "2026-04-01",
        "weeks": 4, "opening": "1000", "reserve": "100",
        "commitments": [{"id": "salary", "date": "2026-04-05", "side": "out", "amount": "700"},
                        {"id": "old_invoice", "date": "2026-04-15", "side": "in", "amount": "300"}],
        "options": [
            {"name": "Net terms", "events": [
                {"id": "inputs", "date": "2026-04-03", "side": "out", "amount": "450"},
                {"id": "receipt", "date": "2026-04-17", "side": "in", "amount": "650"}],
             "economics": {"units": 10, "unit_price": "75", "unit_cost": "40", "discount": "75",
                           "refunds": "25", "commission": "40", "other_direct_cost": "10"}},
            {"name": "Earlier collection", "replace": ["old_invoice"], "events": [
                {"id": "old_invoice", "date": "2026-04-02", "side": "in", "amount": "300"},
                {"id": "inputs", "date": "2026-04-03", "side": "out", "amount": "450"},
                {"id": "receipt", "date": "2026-04-17", "side": "in", "amount": "650"}]},
        ]}


def _register(case: Path, path: Path, data: dict[str, Any]) -> str:
    value = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", _write(path, data),
                "--source-owner", "Sales", "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    assert isinstance(value, str)
    return value


def test_order_contribution_is_not_available_cash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    path = tmp_path / "terms.json"
    ref = _register(case, path, _example())
    args = ("finance_plan.py", "--case-dir", case, "--options-evidence", ref, "--owner", "Commercial",
            "--action", "Ask for a deposit.", "--verify", "Check cleared funds.", "--challenge", "What if the customer pays late?")
    result = _run(*args)
    base, order, faster = result["cases"]
    assert base["closing_cash"] == "600.00"
    assert order["contribution"] == "200.00" and order["first_shortfall"] == "2026-04-05"
    assert order["reserve_gap"] == "250.00" and faster["first_shortfall"] is None
    assert faster["closing_cash"] == order["closing_cash"] == "800.00"
    assert "2026-04-05" in Path(result["text"]).read_text(encoding="utf-8")
    assert _run(*args)["decision_id"] == result["decision_id"]
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert view["total"] == 1 and view["items"][0]["id"] == result["decision_id"]
    assert view["items"][0]["owner"] == "Commercial" and result["next"] == "Ask for a deposit."
    path.write_text("{}")
    assert "changed" in _run(*args, expected=2)["error"]


def test_no_double_counting_or_unscoped_cash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    for index, (target, field, value) in enumerate([
        ("options", "replace", []), ("scope", "currency", "USD"), ("commitments", "date", "2026-05-01"),
        ("commitments", "amount", "-1"), ("commitments", "amount", "1.001"),
    ]):
        data = _example()
        obj = data[target]
        (obj[-1] if isinstance(obj, list) else obj)[field] = value
        ref = _register(case, tmp_path / f"terms{index}.json", data)
        assert _run("finance_plan.py", "--case-dir", case, "--options-evidence", ref, expected=2)["error"]
    assert _run("finance_operations.py", "next", "--brief")["handoff"]["total"] == 0
