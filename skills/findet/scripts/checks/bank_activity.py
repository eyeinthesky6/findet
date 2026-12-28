"""A first-pass view of cash movements in one supplied bank statement."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import StatementMovement, check_statement_balances, parse_bank_amount
from finmath import (
    CURRENCY_CODE_PATTERN, FinDataError, detect_prompt_injection_markers,
    first_supplied, fmt_report_amount, ledger_scope, make_check_result, make_citation,
    parse_date, quantize_money, resolve_currency,
)


def check_bank_activity(
    rows: list[dict[str, Any]], *, positive_means: str, movement_id_field: str = "",
    default_currency: str | None = None, date_format: str = "%Y-%m-%d",
    opening_balance: str = "", closing_balance: str = "", opening_row: str = "", closing_row: str = "",
    running_balance_field: str = "", statement_order: str = "",
    printed_debits: str = "", printed_credits: str = "", totals_row: str = "",
) -> dict[str, Any]:
    """Screen posted statement rows. Account, posting scope and sign are confirmed at intake."""
    if positive_means not in {"inflow", "outflow"}:
        raise FinDataError("Confirm whether a positive bank amount means money in or money out.")
    scopes = {
        (*ledger_scope(row), str(first_supplied(row, "bank_account_id", "account_id") or "").strip())
        for row in rows
    }
    if len(scopes) > 1:
        raise FinDataError("Review one legal entity, book and bank account at a time. Split the statement by its source account.")

    coverage: list[dict[str, Any]] = []
    copies: list[dict[str, Any]] = []
    groups: dict[str | int, list[dict[str, Any]]] = defaultdict(list)
    missing_ids: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        movement_id = str(row.get(movement_id_field) or "").strip() if movement_id_field else ""
        if movement_id_field and not movement_id:
            missing_ids.append(row)
        else:
            groups[movement_id or index].append(row)

    def gap(kind: str, detail: str, evidence: list[dict[str, Any]]) -> None:
        coverage.append({"kind": kind, "detail": detail, "citations": [make_citation(row) for row in evidence]})

    if missing_ids:
        gap("bank_movement_id_missing", "Verify the bank movement IDs for excluded statement rows.", missing_ids)
    parsed: dict[str, list[StatementMovement]] = defaultdict(list)
    skipped = len(missing_ids)
    for group in groups.values():
        observations: set[tuple[str, date, Fraction]] = set()
        for row in group:
            try:
                currency = resolve_currency(row, default_currency)
                if not re.fullmatch(CURRENCY_CODE_PATTERN, currency):
                    raise FinDataError("Unsupported statement currency.")
                amount = parse_bank_amount(row.get("amount"), currency)
                observations.add((currency, parse_date(row.get("date"), fmt=date_format), amount))
            except (FinDataError, TypeError, ValueError):
                gap("bank_row_unusable", "Verify the posting date, currency and amount for these statement rows.", group)
                skipped += len(group)
                break
        else:
            if len(observations) != 1:
                gap("bank_movement_id_conflict", "Get the original bank entry for this movement ID. Its statement rows disagree.", group)
                skipped += len(group)
                continue
            currency, day, signed = next(iter(observations))
            parsed[currency].append(StatementMovement(day, signed if positive_means == "inflow" else -signed, group))
            if len(group) > 1:
                copies.append({"kind": "repeated_bank_statement_row", "excluded_copies": len(group) - 1,
                               "reason": "The same bank movement ID, currency, date and amount were supplied more than once.",
                               "citations": [make_citation(row) for row in group]})

    activity: list[dict[str, Any]] = []
    for currency, movements in sorted(parsed.items()):
        days = [movement.posted for movement in movements]
        incoming = sum((movement.cash for movement in movements if movement.cash > 0), Fraction())
        outgoing = sum((-movement.cash for movement in movements if movement.cash < 0), Fraction())
        source_order = movements[::-1] if statement_order == "newest-first" else movements
        activity.append({
            "currency": currency, "first_posting": min(days).isoformat(), "last_posting": max(days).isoformat(),
            "rows_counted": len(movements),
            "inflow": fmt_report_amount(quantize_money(incoming, currency), currency),
            "outflow": fmt_report_amount(quantize_money(outgoing, currency), currency),
            "net_cash_movement": fmt_report_amount(quantize_money(incoming - outgoing, currency), currency),
            "first_source": make_citation(min(source_order, key=lambda item: item.posted).rows[0]),
            "last_source": make_citation(max(reversed(source_order), key=lambda item: item.posted).rows[0]),
        })
    counted = sum(item["rows_counted"] for item in activity)
    if not rows:
        gap("empty_bank_statement", "Supply the bank's posted transaction detail for the account and period.", [])
    elif not movement_id_field:
        gap("bank_uniqueness_not_checked", "Supply a stable bank movement ID to distinguish copies from distinct movements. Totals are for the supplied rows.", [])
    balances, balance_issues = check_statement_balances(
        parsed, skipped=skipped, opening_balance=opening_balance, closing_balance=closing_balance,
        opening_row=opening_row, closing_row=closing_row,
        running_balance_field=running_balance_field, statement_order=statement_order,
        printed_debits=printed_debits, printed_credits=printed_credits, totals_row=totals_row,
    )
    mismatch = next((result for result in balances if "difference" in (result["period_status"], result["running_status"])), None)
    if mismatch:
        first = mismatch.get("first_difference")
        if first:
            source = first["source"]
            next_evidence = f"Check the original statement at {source['file']}:{source['row']} and the preceding posted balance."
        else:
            next_evidence = "Compare the original opening and closing balances and the posted debits and credits for this period."
    elif any(row["status"] == "difference" for result in balances for row in result.get("printed_total_comparisons", [])):
        next_evidence = "Compare the bank's printed debit and credit totals with the original transaction rows for this period."
    elif balance_issues or coverage:
        next_evidence = (coverage if skipped else balance_issues or coverage)[0]["detail"]
    elif any(movement.cash < 0 for movements in parsed.values() for movement in movements):
        next_evidence = "Get the accounts payable payment register for these posting dates to identify which invoices the debits settled."
    else:
        next_evidence = "Get the customer receipts or processor settlement export for these posting dates to explain the credits."
    return make_check_result(
        check_name="bank_activity", parameters={
            "positive_means": positive_means, "movement_id_field": movement_id_field,
            "running_balance_field": running_balance_field, "statement_order": statement_order,
        },
        input_summary={"statement_rows": len(rows), "rows_counted": counted, "rows_excluded": skipped,
                       "repeated_copies": sum(item["excluded_copies"] for item in copies)},
        findings=[], lookalikes_filtered=copies, coverage_limitations=[*coverage, *balance_issues],
        untrusted_text_warnings=detect_prompt_injection_markers(rows),
        extra={"statement_activity": activity, "statement_balances": balances, "next_evidence": next_evidence,
               "scope_note": "Shown for the supplied posted rows. A payment register or other independent records are needed to verify what the movements settled."},
    )
