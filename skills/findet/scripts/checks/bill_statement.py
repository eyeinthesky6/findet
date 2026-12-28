"""Verify printed invoice and card-statement summaries without assuming payment."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from checks.bank_patterns import _gap, _money, _text
from finmath import CURRENCY_CODE_PATTERN, FinDataError, make_citation, parse_date


def _card_financing(
    row: dict[str, Any], currency: str, period_end: date, period_start: date | None,
    previous: Fraction, paid: Fraction, credits: Fraction, charges: Fraction,
) -> dict[str, Any]:
    fields = ("card_interest", "card_interest_tax", "card_late_fee", "card_late_fee_tax", "prior_minimum_due")
    interest, interest_tax, late_fee, late_tax, minimum = (
        parse_bank_amount(row.get(field), currency) for field in fields
    )
    prior_due = parse_date(row.get("prior_due_date"))
    first_payment = parse_date(row.get("first_payment_received_date")) if _text(row, "first_payment_received_date") else None
    if (min(interest, interest_tax, late_fee, late_tax, minimum) < 0
            or interest + interest_tax + late_fee + late_tax > charges
            or minimum > max(previous, Fraction()) or prior_due > period_end
            or (period_start is not None and prior_due < period_start)
            or (first_payment is not None and (not paid or first_payment > period_end
                or (period_start is not None and first_payment < period_start)))):
        raise FinDataError("Check the card's prior due date, fee lines and dated payments.")

    finance_cost, late_cost = interest + interest_tax, late_fee + late_tax
    remaining_previous = max(previous - paid - credits, Fraction())
    minimum_shortfall = max(minimum - paid, Fraction())
    days_late = max((first_payment - prior_due).days, 0) if first_payment is not None else None
    detail = []
    if finance_cost:
        explanation = ""
        if remaining_previous:
            explanation = (f" The prior bill less all cycle payments and credits was {currency} {_money(remaining_previous, currency)} "
                           "before new charges. Carrying a balance can trigger this interest.")
        detail.append(f"Credit card interest and tax were {currency} {_money(finance_cost, currency)}.{explanation} "
                      "Ask the issuer for the daily interest calculation and credit dates to verify the charge.")
    if late_cost:
        detail.append(f"The late fee and tax were {currency} {_money(late_cost, currency)}.")
        if days_late:
            detail.append(f"The first documented payment arrived {days_late} days after the due date.")
        if minimum_shortfall:
            detail.append(f"The cycle payments were {currency} {_money(minimum_shortfall, currency)} below the prior minimum due.")
        detail.append("Offer to request a goodwill waiver. Request a correction if payment evidence establishes an error.")
    return {
        "interest_with_tax_amount": _money(finance_cost, currency),
        "late_fee_with_tax_amount": _money(late_cost, currency),
        "previous_bill_less_cycle_payments_and_credits_amount": _money(remaining_previous, currency),
        "cycle_payment_shortfall_vs_prior_minimum_amount": _money(minimum_shortfall, currency),
        "first_payment_days_after_prior_due": days_late,
        "action": " ".join(detail),
    }


def check_bill_statements(
    rows: list[dict[str, Any]], as_of: date, issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    fields = ("entity_id", "service_account_id", "currency", "bill_id")
    counts = Counter(tuple(_text(row, field) for field in fields) for row in rows)
    histories: dict[tuple[str, str, str], list[tuple[date, date, Fraction, Fraction, dict[str, Any]]]] = defaultdict(list)
    review: list[dict[str, Any]] = []
    for row in rows:
        entity, account, currency, bill_id = (_text(row, field) for field in fields)
        key = (entity, account, currency, bill_id)
        try:
            bill_date, due_date = (parse_date(row.get(field)) for field in ("bill_date", "due_date"))
            if (not all(key) or counts[key] != 1 or not re.fullmatch(CURRENCY_CODE_PATTERN, currency)
                    or bill_date > as_of or bill_date > due_date):
                raise FinDataError("Identify one issued bill and its due date.")
            previous, paid, credits, charges, due = (parse_bank_amount(row.get(field), currency) for field in
                                                     ("previous_balance", "payments", "credits", "current_charges", "amount_due"))
            if paid < 0 or credits < 0:
                raise FinDataError("Map printed payments and credits as positive deductions.")
            adjustment = parse_bank_amount(_text(row, "adjustments") or "0", currency)
            later = parse_bank_amount(row["amount_after_due"], currency) if _text(row, "amount_after_due") else None
            components = [_text(row, field) for field in ("net_charges", "tax_amount")]
            if any(components) and not all(components):
                raise FinDataError("Supply both the printed charge subtotal and tax for a component check.")
            component_gap = charges - sum((parse_bank_amount(value, currency) for value in components), Fraction()) if all(components) else None
            start = parse_date(row.get("period_from")) if _text(row, "period_from") else None
            end = parse_date(row.get("period_through")) if _text(row, "period_through") else None
            if (start is None) != (end is None) or (start is not None and end is not None and (start > end or end > bill_date)):
                raise FinDataError("Get the printed billing period.")
        except (FinDataError, TypeError, ValueError, KeyError):
            issues.append(_gap("bank_review_invoice_summary_unusable", f"Check the original dates and printed summary for {bill_id or 'this bill'}.", [row]))
            continue
        expected = previous - paid - credits + charges + adjustment
        gap = due - expected
        fee_difference = later - due if later is not None and due >= 0 and later > due else None
        status = "arithmetic_agrees" if not gap and not component_gap else "explanation_needed"
        credit = -due if due < 0 and status == "arithmetic_agrees" else None
        if gap:
            direction = "higher" if gap > 0 else "lower"
            action = (f"Ask for the account ledger for {bill_id}. The printed amount due is {currency} {_money(abs(gap), currency)} {direction} "
                      "than the displayed components explain.")
            issues.append(_gap("bank_review_invoice_balance_difference", action, [row]))
        elif component_gap:
            action = f"Ask for the itemization behind {bill_id}. Its displayed charge components differ by {currency} {_money(abs(component_gap), currency)}."
        elif credit:
            action = (f"{bill_id} shows a provider credit of {currency} {_money(credit, currency)} and no payment due on this bill. "
                      "Confirm it carries to the next bill or ask how it will be returned if the account is closed.")
        elif fee_difference and due_date >= as_of:
            action = (f"Check whether {bill_id} is still unpaid before {due_date}. The invoice prints a later amount "
                      f"{currency} {_money(fee_difference, currency)} higher.")
        elif fee_difference:
            action = (f"Check the payment and next statement for {bill_id}. The later printed amount was "
                      f"{currency} {_money(fee_difference, currency)} higher.")
        else:
            action = "The printed summary adds up. Use bank or card evidence to confirm settlement."
        if component_gap:
            issues.append(_gap("bank_review_invoice_charge_difference", f"Get the complete charge and tax detail for {bill_id}.", [row]))
        if start is not None and end is not None:
            histories[(entity, account, currency)].append((start, end, previous, due, row))
        card_review = None
        if _text(row, "statement_kind") == "credit_card" and status == "arithmetic_agrees":
            try:
                card_review = _card_financing(row, currency, end or bill_date, start, previous, paid, credits, charges)
            except (FinDataError, TypeError, ValueError):
                issues.append(_gap("bank_review_card_financing_unusable", f"Get the card's prior due date, payment records and itemized fees for {bill_id}.", [row]))
        review.append({"entity_id": entity, "service_account_id": account, "currency": currency, "bill_id": bill_id,
                       "bill_date": bill_date.isoformat(), "due_date": due_date.isoformat(), "state": status,
                       "printed_due_amount": _money(due, currency), "calculated_due_amount": _money(expected, currency),
                       "provider_credit_amount": _money(credit, currency) if credit is not None else None,
                       "due_difference_amount": _money(gap, currency),
                       "charge_difference_amount": _money(component_gap, currency) if component_gap is not None else None,
                       "possible_late_cost_amount": _money(fee_difference, currency) if fee_difference is not None else None,
                       "action": action, "citations": [make_citation(row)],
                       **({"card_financing": card_review} if card_review is not None else {})})
    for periods in histories.values():
        ordered = sorted(periods, key=lambda item: item[:2])
        for earlier, later_period in zip(ordered, ordered[1:], strict=False):
            if (later_period[0] - earlier[1]).days == 1 and later_period[2] != earlier[3]:
                issues.append(_gap("bank_review_invoice_carry_difference",
                                   f"Trace the prior closing amount to the next opening amount for {_text(later_period[4], 'bill_id')}.",
                                   [earlier[4], later_period[4]]))
    return review
