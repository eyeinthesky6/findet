"""Check statement totals and posted running balances with exact arithmetic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any

from finmath import (
    FinDataError, amount_currency, currency_minor_unit, fmt_report_amount,
    make_citation, parse_decimal, quantize_money,
)


@dataclass(frozen=True)
class StatementMovement:
    posted: date
    cash: Fraction
    rows: list[dict[str, Any]]


def parse_bank_amount(raw: Any, currency: str) -> Fraction:
    if (tagged := amount_currency(raw)) and tagged != currency:
        raise FinDataError("Statement amount and currency disagree.")
    amount = parse_decimal(raw)
    if abs(amount) > 10**18:
        raise FinDataError("Amount exceeds the supported statement range.")
    ratio = Fraction(amount)
    if (ratio / Fraction(currency_minor_unit(currency))).denominator != 1:
        raise FinDataError("Amount has fractional minor units.")
    return ratio


def _source(movement: StatementMovement) -> dict[str, Any]:
    return make_citation(movement.rows[0])


def _money(value: Fraction, currency: str) -> str:
    return fmt_report_amount(quantize_money(value, currency), currency)


def check_statement_balances(
    parsed: dict[str, list[StatementMovement]], *, skipped: int,
    opening_balance: str = "", closing_balance: str = "", opening_row: str = "", closing_row: str = "",
    running_balance_field: str = "", statement_order: str = "",
    printed_debits: str = "", printed_credits: str = "", totals_row: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if (opening_row and not opening_balance) or (closing_row and not closing_balance):
        raise FinDataError("A statement balance locator needs its corresponding balance value.")
    totals = {label: raw for label, raw in (("debits", printed_debits), ("credits", printed_credits)) if raw}
    if totals_row and not totals:
        raise FinDataError("A statement totals locator needs a printed debit or credit total.")
    if not (opening_balance or closing_balance or running_balance_field or totals):
        return [], []
    issues: list[dict[str, Any]] = []

    def issue(kind: str, detail: str, citations: list[dict[str, Any]] | None = None) -> None:
        issues.append({"kind": kind, "detail": detail, "citations": citations or []})

    if skipped or not parsed:
        issue("statement_balance_rows_incomplete", "Resolve the excluded or missing statement rows before checking balances.")
        return [], issues
    if len(parsed) != 1 and (opening_balance or closing_balance or totals):
        issue("statement_balance_currency_scope", "Use a separate statement and printed totals or balances for each account currency.")
        opening_balance = closing_balance = ""
        totals = {}

    results: list[dict[str, Any]] = []
    for currency, movements in sorted(parsed.items()):
        result: dict[str, Any] = {"currency": currency, "period_status": "unavailable", "running_status": "unavailable"}
        source_files = {str(row.get("_source_file", "unknown")) for movement in movements for row in movement.rows}
        boundaries: dict[str, Fraction] = {}
        sources: dict[str, dict[str, Any]] = {}
        if (opening_balance or closing_balance or totals) and len(source_files) != 1:
            issue("statement_balance_source_scope", "Use the printed totals and balances for one original statement.")
        elif len(source_files) == 1:
            file = next(iter(source_files))
            for label, raw, row in (("opening", opening_balance, opening_row), ("closing", closing_balance, closing_row)):
                if not raw:
                    continue
                if row:
                    sources[label] = {"file": file, "row": row, "note": f"{label} balance"}
                try:
                    boundaries[label] = parse_bank_amount(raw, currency)
                except (FinDataError, TypeError, ValueError):
                    issue("statement_boundary_unusable", f"Verify the printed {label} balance and its currency.",
                          [sources[label]] if label in sources else [])
            if sources:
                result["boundary_sources"] = list(sources.values())
            if totals:
                total_source = {"file": file, "row": totals_row} if totals_row else None
                calculated = {"debits": Fraction(), "credits": Fraction()}
                for movement in movements:
                    calculated["debits" if movement.cash < 0 else "credits"] += abs(movement.cash)
                comparisons = []
                for side, raw in totals.items():
                    try:
                        printed = parse_bank_amount(raw, currency)
                        if printed < 0:
                            raise FinDataError("Use positive printed debit and credit totals.")
                    except (FinDataError, TypeError, ValueError):
                        issue("statement_printed_total_unusable", f"Verify the amount and currency of the printed total {side}.",
                              [total_source] if total_source else [])
                        continue
                    difference = calculated[side] - printed
                    comparisons.append({
                        "side": side, "status": "difference" if difference else "matched",
                        "calculated_amount": _money(calculated[side], currency), "printed_amount": _money(printed, currency),
                        "difference_amount": _money(difference, currency),
                    })
                result["printed_total_comparisons"] = comparisons
                if total_source:
                    result["printed_totals_source"] = total_source
        opening, closing = boundaries.get("opening"), boundaries.get("closing")
        if opening is not None and closing is not None:
            expected = opening + sum((movement.cash for movement in movements), Fraction())
            result.update({
                "period_status": "matched" if closing == expected else "difference",
                "opening_amount": _money(opening, currency), "closing_amount": _money(closing, currency),
                "expected_closing_amount": _money(expected, currency), "closing_difference_amount": _money(closing - expected, currency),
            })
        elif bool(opening_balance) != bool(closing_balance):
            issue("statement_balance_boundary_missing", "Get both opening and closing balances to check the full statement period.")
        if not running_balance_field:
            if opening_balance or closing_balance or totals:
                results.append(result)
            continue
        ordered = movements[::-1] if statement_order == "newest-first" else movements
        if (
            statement_order not in {"oldest-first", "newest-first"} or len(source_files) != 1
            or any(previous.posted > current.posted for previous, current in zip(ordered, ordered[1:], strict=False))
        ):
            issue("statement_balance_order_unclear", "Get one statement in its original posting order and confirm whether it is oldest or newest first.")
            results.append(result)
            continue
        previous_balance = opening
        previous_source = sources.get("opening")
        checked = 0
        observed: list[tuple[Fraction, date, dict[str, Any]]] = []
        missing: list[dict[str, Any]] = []
        for movement in ordered:
            source = _source(movement)
            try:
                readings = {parse_bank_amount(row.get(running_balance_field), currency) for row in movement.rows}
                if len(readings) != 1:
                    raise FinDataError("Copies disagree about the balance.")
                reported = next(iter(readings))
            except (FinDataError, TypeError, ValueError):
                missing.append(source)
                previous_balance, previous_source = None, None
                continue
            observed.append((reported, movement.posted, source))
            if previous_balance is not None:
                checked += 1
                expected = previous_balance + movement.cash
                if expected != reported and "first_difference" not in result:
                    result["first_difference"] = {
                        "expected_amount": _money(expected, currency), "printed_amount": _money(reported, currency),
                        "difference_amount": _money(reported - expected, currency), "source": source,
                        "previous_source": previous_source,
                    }
            previous_balance, previous_source = reported, source
        if missing:
            issue("statement_running_balances_incomplete", "Get the printed running balances for these rows before treating the full sequence as checked.", missing)
        if not checked:
            issue("statement_running_balance_anchor_missing", "Get an opening balance or at least two consecutive posted running balances.")
        if "first_difference" in result:
            result["running_status"] = "difference"
        elif checked:
            result["running_status"] = "partial" if missing or opening is None else "matched"
            if opening is None:
                issue("statement_running_opening_unverified", "Get the printed opening balance to verify the first posting.")
        result["running_rows_checked"] = checked
        if observed:
            lowest, posted, source = min(observed, key=lambda item: item[0])
            result.update({
                "lowest_printed_balance": _money(lowest, currency), "lowest_balance_source": source,
                "lowest_balance_posting": posted.isoformat(),
                "printed_negative_balance_rows": sum(value < 0 for value, _, _ in observed),
            })
        results.append(result)
    return results, issues
