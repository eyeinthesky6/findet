"""Compare scoped working-capital balances, terms and reported receivables ageing."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from finmath import FinDataError, currency_minor_unit, fmt_report_amount, make_check_result, make_citation, parse_date, quantize_money

_BALANCES = ("trade_receivables", "inventory", "trade_payables")
_CASH_BRIDGES = {"trade_receivables": ("cashflow_ar_movement", 1), "inventory": ("cashflow_inventory_movement", 1),
                 "trade_payables": ("cashflow_ap_movement", -1)}
_CASH_METRICS = frozenset(key for key, _ in _CASH_BRIDGES.values())
_FLOWS = ("credit_sales", "sales_proxy", "cost_of_sales", "credit_purchases", "purchase_cost_proxy", *_CASH_METRICS)


@dataclass(frozen=True)
class Amount:
    value: Fraction
    quantum: Fraction
    row: dict[str, Any]
    start: date | None = None


def _month_end(month: str) -> date:
    try:
        beginning = date.fromisoformat(month + "-01")
    except ValueError as exc:
        raise FinDataError("Use a YYYY-MM review period with a balance as of its end.") from exc
    if beginning.strftime("%Y-%m") != month:
        raise FinDataError("Use a YYYY-MM review period with a balance as of its end.")
    return beginning.replace(day=monthrange(beginning.year, beginning.month)[1])


def _read_amount(row: dict[str, Any], currency: str, start: date | None = None) -> Amount:
    value = parse_bank_amount(row.get("amount"), currency)
    quantum = parse_bank_amount(row.get("display_quantum") or str(currency_minor_unit(currency)), currency)
    if quantum <= 0 or (value / quantum).denominator != 1:
        raise FinDataError("Supply the amount in major currency units at its confirmed source display precision.")
    return Amount(value, quantum, row, start)


def _snapshot(rows: list[dict[str, Any]], ending: date, currency: str, basis: str) -> dict[str, Amount]:
    available: dict[str, Amount] = {}
    for row in rows:
        key = str(row.get("metric") or "").strip()
        if key not in _BALANCES + _FLOWS or key in available:
            raise FinDataError("Supply one row per confirmed working-capital metric for each snapshot.")
        if str(row.get("basis") or "").strip() != basis or parse_date(row.get("as_of"), "as_of") != ending:
            raise FinDataError("Confirm the same accounting basis and exact ending date for the snapshot.")
        start = parse_date(row.get("from_date"), "from_date") if key in _FLOWS else None
        if start and start > ending:
            raise FinDataError("A flow must start on or before the snapshot date.")
        value = _read_amount(row, currency, start)
        if key not in _CASH_METRICS and value.value < 0:
            raise FinDataError("Map positive balance and turnover amounts. The cash-flow adjustment can be signed.")
        available[key] = value
    return available


def _tie(discrepancy: Fraction, parts: list[Amount]) -> str:
    if not discrepancy:
        return "exact"
    rounding = sum((part.quantum for part in parts), Fraction()) / 2
    return "within_display_rounding" if abs(discrepancy) <= rounding else "unreconciled"


def _ageing(
    rows: list[dict[str, Any]], receivables: Amount, ending: date, currency: str, basis: str,
) -> tuple[Fraction, Fraction, list[Amount], str]:
    bands: dict[int, tuple[int | None, Amount]] = {}
    for row in rows:
        if str(row.get("basis") or "").strip() != basis or parse_date(row.get("as_of"), "as_of") != ending:
            raise FinDataError("Use receivables ageing from the same accounting basis and ending date.")
        try:
            low = int(str(row.get("min_age_months", "")))
            raw_high = row.get("max_age_months")
            high = int(str(raw_high)) if raw_high not in (None, "") else None
        except ValueError as exc:
            raise FinDataError("Map ageing band limits as whole months.") from exc
        amount = _read_amount(row, currency)
        if low in bands or low < 0 or (high is not None and high <= low) or amount.value < 0:
            raise FinDataError("Supply unique nonnegative ageing buckets with increasing band limits.")
        bands[low] = (high, amount)
    expected: int | None = 0
    for low, (high, _) in sorted(bands.items()):
        if low != expected or (high is not None and low < 12 < high):
            raise FinDataError("Supply contiguous ageing bands (including zero bands) with a boundary at twelve months.")
        expected = high
    if expected is not None or 12 not in bands:
        raise FinDataError("Include the twelve-month boundary and an open-ended final ageing band.")
    amounts = [value for _, value in bands.values()]
    total = sum((value.value for value in amounts), Fraction())
    older = sum((value.value for low, (_, value) in bands.items() if low >= 12), Fraction())
    return total, older, amounts, _tie(total - receivables.value, [receivables, *amounts])


def check_working_capital(
    rows: list[dict[str, Any]], prior: list[dict[str, Any]], ageing: list[dict[str, Any]], *,
    period: str, prior_period: str | None, currency: str,
) -> dict[str, Any]:
    ending = _month_end(period)
    previous = _month_end(prior_period) if prior_period else None
    if previous and previous >= ending:
        raise FinDataError("The comparison snapshot must precede the current period.")
    basis = str(rows[0].get("basis") or "").strip() if rows else ""
    if not basis:
        raise FinDataError("Confirm the accounting basis of the current statement (e.g. standalone or consolidated).")
    current = _snapshot(rows, ending, currency, basis)
    opening = _snapshot(prior, previous, currency, basis) if previous else {}
    coverage: list[dict[str, Any]] = []

    def money(value: Fraction) -> str:
        return fmt_report_amount(quantize_money(value, currency), currency)

    def gap(kind: str, detail: str, amounts: list[Amount] | None = None) -> None:
        coverage.append({"kind": kind, "detail": detail, "citations": [make_citation(amount.row) for amount in amounts or []]})

    def number(value: Fraction) -> str:
        return str(quantize_money(value))

    def days(balance: str, denominator: str, proxy: str = "") -> tuple[dict[str, Any], Fraction | None]:
        chosen = denominator if denominator in current else proxy
        before, after = opening.get(balance), current.get(balance)
        flow = current.get(chosen)
        if (not flow or flow.value <= 0 or flow.start is None or previous is None or previous + timedelta(days=1) != flow.start
                or before is None or after is None):
            return {"status": "unknown", "needs": [f"opening and closing {balance}", denominator]}, None
        duration = (ending - flow.start).days + 1
        ratio = (before.value + after.value) * duration / (2 * flow.value)
        return {"status": "derived" if chosen == denominator else "estimate", "days": number(ratio),
                "denominator": chosen, "days_covered": duration, "from_date": flow.start.isoformat(),
                "citations": [make_citation(item.row) for item in (before, after, flow)]}, ratio

    dso, ar_days = days("trade_receivables", "credit_sales", "sales_proxy")
    dio, inventory_days = days("inventory", "cost_of_sales")
    dpo, ap_days = days("trade_payables", "credit_purchases", "purchase_cost_proxy")
    components = (dso, dio, dpo)
    dates = {part.get("from_date") for part in components}
    cycle: dict[str, Any] = {"status": "unknown"}
    if ar_days is not None and inventory_days is not None and ap_days is not None and len(dates) == 1:
        cycle = {"status": "estimate" if any(part["status"] == "estimate" for part in components) else "derived",
                 "days": number(ar_days + inventory_days - ap_days), "from_date": dso["from_date"]}

    balances_out: dict[str, Any] = {}
    for key in _BALANCES:
        before, after = opening.get(key), current.get(key)
        balances_out[key] = {
            "current": money(after.value) if after else None, "prior": money(before.value) if before else None,
            "change": money(after.value - before.value) if before and after else None,
            "citations": [make_citation(value.row) for value in (before, after) if value is not None],
        }
    ar_before, ar_now = opening.get("trade_receivables"), current.get("trade_receivables")
    ageing_review: dict[str, Any] = {"status": "unknown"}
    proposed_review = False
    if ar_now and ageing:
        try:
            age_total, older, age_parts, age_tie = _ageing(ageing, ar_now, ending, currency, basis)
        except FinDataError as exc:
            gap("working_capital_ageing_unconfirmed", str(exc), [ar_now])
        else:
            ageing_review = {"status": age_tie, "ageing_total": money(age_total),
                             "aged_12_months_or_more": money(older) if age_tie != "unreconciled" else None,
                             "citations": [make_citation(item.row) for item in [ar_now, *age_parts]]}
            proposed_review = age_tie != "unreconciled" and older > 0
            if age_tie == "unreconciled":
                gap("working_capital_ageing_difference", "Reconcile the ageing schedule to the reported trade receivables control.", [ar_now, *age_parts])

    movements: dict[str, Any] = {}
    compared: list[Amount] = []
    for balance, (flow_key, sign) in _CASH_BRIDGES.items():
        before, after, cashflow = opening.get(balance), current.get(balance), current.get(flow_key)
        movement: dict[str, Any] = {"status": "unknown"}
        if before and after and cashflow and previous and cashflow.start == previous + timedelta(days=1):
            decrease = before.value - after.value
            difference = sign * decrease - cashflow.value
            parts = [before, after, cashflow]
            state = _tie(difference, parts)
            movement = {"status": state, "balance_decrease": money(decrease), "reported_cashflow_adjustment": money(cashflow.value),
                        "difference": money(difference), "citations": [make_citation(value.row) for value in parts]}
            if state == "unreconciled":
                gap("working_capital_cashflow_bridge", f"Get the ledger bridge for {balance.replace('_', ' ')}, including non-cash adjustments.", parts)
            else:
                compared.append(cashflow)
        movements[balance] = movement
    trade_cashflow_total = money(sum((flow.value for flow in compared), Fraction())) if len(compared) == len(_CASH_BRIDGES) else None

    if ar_now and ar_now.value > 0:
        proposed_review = proposed_review or (ar_before is not None and ar_now.value > ar_before.value)
        if not ageing:
            gap("working_capital_ageing_missing", "Get the current receivables ageing and map the balance back to issued invoices.", [ar_now])
    if ar_now is None:
        gap("working_capital_receivables_missing", "Get the trade receivables balance for the current scope.")
    if unknown := [name for name, part in zip(("receivables", "inventory", "payables"), components, strict=True) if part["status"] == "unknown"]:
        gap("working_capital_days_unconfirmed", "Get confirmed opening and closing balances and same-period turnover for " + ", ".join(unknown) + ".")
    required = ("Get the invoice-level ageing, receipt allocations, credits and posted bank credits for these receivables." if proposed_review
                else "Get current invoice-level ageing and dated receipt evidence if an earlier collections review is still open.")
    available_on = max((parse_date(row["available_on"], "available_on") for row in [*rows, *prior, *ageing] if row.get("available_on")),
                       default=ending)
    net = (money(current["trade_receivables"].value + current["inventory"].value - current["trade_payables"].value)
           if all(key in current for key in _BALANCES) else None)
    return make_check_result(
        check_name="working-capital", parameters={"currency": currency, "basis": basis, "period": period, "prior_period": prior_period},
        input_summary={"current": len(rows), "prior": len(prior), "ageing_bands": len(ageing)},
        findings=[], lookalikes_filtered=[], coverage_limitations=coverage, untrusted_text_warnings=[],
        extra={"working_capital": {"status": "reviewed", "currency": currency, "basis": basis, "operating_working_capital": net,
                                  "balances": balances_out, "dso": dso, "dio": dio, "dpo": dpo, "cash_conversion_cycle": cycle,
                                  "ageing": ageing_review, "receivables_cashflow_bridge": movements["trade_receivables"],
                                  "cashflow_bridges": movements, "reported_trade_cashflow_adjustments": trade_cashflow_total,
                                  "evidence_available_on": available_on.isoformat(),
                                  "rank_collections_review": proposed_review, "next_receivables_evidence": required,
                                  "cash_collection_status": "invoice_and_bank_evidence_needed"}},
    )
