"""Compare incremental economics separately from dated cash and preserve a proposed decision."""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from case_manager import append_journal_entry, check_safe_private_dir
from checks.finance_ops import _simulate_cashflow_schedule, cash_outlook
from finance_close import _object, _only_keys
from finance_decisions import FinanceDecisions
from finmath import (
    FinDataError, atomic_write_text, fmt_report_amount, parse_decimal, quantize_money,
    require_amount_currency, sha256_file, workspace_output_path,
)
from security_guard import validate_safe_input_file
from state_store import stable_hash


def _fields(raw: Any, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    data = _object(raw, "Decision input")
    _only_keys(data, required + optional, "decision input")
    if missing := set(required) - data.keys():
        raise FinDataError("Missing decision input " + ", ".join(sorted(missing)))
    return data


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 180 or not value.isprintable():
        raise FinDataError("Use a short single-line label or reference.")
    return value.strip()


def _money(raw: Any, cur: str) -> Decimal:
    if type(raw) not in (int, str) or len(str(raw)) > 32:
        raise FinDataError("Use an exact decimal string or integer amount.")
    require_amount_currency(raw, cur, "amount")
    amount = parse_decimal(raw)
    if amount < 0 or amount > 10**18 or amount != quantize_money(amount, cur):
        raise FinDataError("Use nonnegative amounts in the case currency and its minor units.")
    return amount


def _economics(raw: Any, cur: str) -> dict[str, str]:
    """Amounts are totals for one alternative over the stated horizon except unit price and cost."""
    keys = ("units", "unit_price", "unit_cost", "discount", "refunds", "commission", "other_direct_cost")
    values = _fields(raw, keys)
    units = values["units"]
    if type(units) is not int or not 0 <= units <= 10**9:
        raise FinDataError("Supply a whole nonnegative number of units.")
    parts = {k: _money(values[k], cur) for k in keys[1:]}
    gross = units * parts["unit_price"]
    net = gross - parts["discount"] - parts["refunds"]
    if net < 0:
        raise FinDataError("Discounts and refunds exceed these sales. Review the scope.")
    costs = units * parts["unit_cost"] + parts["commission"] + parts["other_direct_cost"]
    return {"net_sales": fmt_report_amount(net, cur), "direct_cost": fmt_report_amount(costs, cur),
            "contribution": fmt_report_amount(net - costs, cur)}


def _events(rows: Any, cur: str, start: date, end: date) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list) or len(rows) > 5000:
        raise FinDataError("Use a list of up to 5,000 dated commitments.")
    result = {}
    for value in rows:
        event = _fields(value, ("id", "date", "side", "amount"))
        key = _text(event["id"])
        due = date.fromisoformat(_text(event["date"]))
        if key in result or event["side"] not in ("in", "out") or not start <= due <= end:
            raise FinDataError("Use distinct event IDs, in or out, and dates inside the stated horizon.")
        result[key] = {"side": "INFLOW" if event["side"] == "in" else "OUTFLOW", "due_date": due,
                       "amount": _money(event["amount"], cur), "row": {"id": key}}
    return result


def compare(data: Any, scope: dict[str, str]) -> dict[str, Any]:
    data = _fields(data, ("scope", "question", "start", "weeks", "opening", "reserve", "commitments", "options"))
    weeks = data["weeks"]
    start = date.fromisoformat(_text(data["start"]))
    if data["scope"] != scope or start.isoformat()[:7] != scope["period"]:
        raise FinDataError("Use the exact case scope and an opening date in that month.")
    if type(weeks) is not int or not 1 <= weeks <= 52 or start.year == 9999:
        raise FinDataError("Use a planning horizon of one to 52 weeks.")
    end = start + timedelta(days=weeks * 7 - 1)
    cur = scope["currency"]
    opening, floor = _money(data["opening"], cur), _money(data["reserve"], cur)
    base = _events(data["commitments"], cur, start, end)
    if not base:
        raise FinDataError("Include dated existing commitments before testing affordability.")
    options = data["options"]
    if not isinstance(options, list) or not 1 <= len(options) <= 12:
        raise FinDataError("Supply one to twelve alternatives.")
    question = _text(data["question"])
    cases: list[dict[str, Any]] = []
    names = set()
    for raw in [{"name": "Existing commitments", "events": []}, *options]:
        option = _fields(raw, ("name", "events"), ("replace", "economics"))
        name = _text(option["name"])
        changes = _events(option["events"], cur, start, end)
        replaced = option.get("replace", [])
        if (not isinstance(replaced, list) or not all(isinstance(k, str) for k in replaced)
                or len(set(replaced)) != len(replaced) or set(replaced) != base.keys() & changes.keys()):
            raise FinDataError("Declare each replaced commitment once and reuse its event ID to avoid double counting.")
        if any(changes[k]["side"] != base[k]["side"] for k in replaced):
            raise FinDataError("A rescheduled payment cannot become a receipt or vice versa.")
        if name.casefold() in names or (cases and not changes):
            raise FinDataError("Provide a different name and dated cash changes for each option.")
        names.add(name.casefold())
        merged = {**base, **changes}
        *_, schedule = _simulate_cashflow_schedule(
            currency=cur, start_cash=opening, ref_date=start, horizon_weeks=weeks, use_open_schedule=True,
            cur_open=list(merged.values()), weekly_in=Decimal(0), weekly_out=Decimal(0), cur_txns=[])
        outlook = cash_outlook(schedule, floor, cur)
        below = next((day for week in schedule for day, value in week.get("dated_closes", {}).items()
                      if parse_decimal(value) < floor), None)
        if opening < floor:
            below = start.isoformat()
            outlook["projected_gap"] = fmt_report_amount(max(floor - opening, parse_decimal(outlook["projected_gap"])), cur)
        closing = schedule[-1]["closing_cash"]
        row = {"name": name, "first_shortfall": below, "reserve_gap": outlook["projected_gap"],
               "closing_cash": closing, "events_on_first_shortfall": [
                   key for key, ev in merged.items() if ev["due_date"].isoformat() == below],
               "schedule": schedule}
        if cases:
            row["change_in_closing_cash"] = fmt_report_amount(parse_decimal(closing) - parse_decimal(cases[0]["closing_cash"]), cur)
        if "economics" in option:
            row.update(_economics(option["economics"], cur))
        cases.append(row)
    return {"question": question, "scope": scope, "start": start.isoformat(), "end": end.isoformat(),
            "reserve": fmt_report_amount(floor, cur), "cases": cases, "status": "conditional_forecast",
            "limits": "Based on supplied assumptions and end-of-day cash. Confirm complete commitments, settlement timing and costs. Contribution excludes shared overhead. No spend or payment approved."}


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(dict(pairs)) != len(pairs):
        raise FinDataError("Duplicate decision input field.")
    return dict(pairs)


def run_options(case: Path, source_id: str, supporting: list[str], *, review: dict[str, str] | None = None) -> dict[str, Any]:
    register = FinanceDecisions(case)
    ids = [source_id, *supporting]
    citations = register.evidence(ids)
    source = validate_safe_input_file(Path(citations[0]["source_file"]), max_bytes=2_000_000, error_cls=FinDataError)
    with localcontext() as ctx:
        ctx.prec = 48
        result = compare(json.loads(source.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique), register.scope)
    if citations != register.evidence(ids):
        raise FinDataError("Decision inputs changed during analysis.")
    result["sources"] = citations
    if review:
        result["review"] = review
    folder = workspace_output_path(f"working/finance-options/{stable_hash(result)}", case)
    check_safe_private_dir(folder, allow_non_private=bool(register.manifest["case_meta"].get("allow_non_private_dir")))
    report = folder / "comparison.txt"
    receipt = folder / "comparison.json"
    cur = register.scope["currency"]
    lines = [result["question"], f"Conditional forecast from {result['start']} to {result['end']} in {cur}. "
             f"Cash reserve {result['reserve']}.", ""]
    for row in result["cases"]:
        risk = (f"Below reserve on {row['first_shortfall']}. Largest gap {row['reserve_gap']}."
                if row["first_shortfall"] else "No modeled reserve breach.")
        margin = f" Direct contribution {row['contribution']}." if "contribution" in row else ""
        lines.append(f"{row['name']} — {risk} Closing cash {row['closing_cash']}.{margin}")
    review = review or {}
    action = review.get("action") or "Review the dated alternatives against the owner's commitments and assumptions."
    for key in ("challenge", "verify"):
        if review.get(key):
            lines.extend(["", review[key]])
    lines.extend(["", action, result["limits"], "Case inputs " + ", ".join(ids)])
    atomic_write_text(report, "\n".join(lines) + "\n")
    atomic_write_text(receipt, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    decision = register.store.propose_finance_followup(
        company_id=register.company, case_id=register.case_id, scope=register.scope,
        key="review/options/" + stable_hash(result["question"])[:24], title=result["question"], action=action,
        owner=review.get("owner") or "CFO", due="", citations=citations, confidence="assumption", carry_open=False)
    append_journal_entry(case, {"action": "analysis", "tool": "finance_plan.py", "decision_id": decision,
                                "objectives": {"options": {"question": result["question"], "decision_id": decision,
                                                           "next_check": action, "verify": review.get("verify", ""),
                                                           "challenge": review.get("challenge", "")}},
                                "summary": "Compared dated cash and incremental contribution under supplied assumptions.",
                                "outputs": {"out_file": str(receipt), "out_sha256": sha256_file(receipt),
                                            "comparison": str(report), "comparison_sha256": sha256_file(report)}})
    return {"status": result["status"], "decision_id": decision, "file": str(receipt), "text": str(report),
            "cases": [{k: v for k, v in row.items() if k not in ("schedule", "events_on_first_shortfall")}
                      for row in result["cases"]], "limits": result["limits"], "next": action}
