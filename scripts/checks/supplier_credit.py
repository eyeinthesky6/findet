"""Trace one issued supplier credit through documented offsets and bank refunds."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any

from finmath import FinDataError, currency_minor_unit, fmt_report_amount, make_citation, parse_decimal, resolve_currency

SOURCE_TYPES = {
    "supplier_credit_note": {"independent_operational"},
    "supplier_credit_invoice": {"independent_operational", "internal_accounting"},
    "supplier_credit_offset": {"independent_operational"},
    "supplier_credit_bank": {"independent_financial"},
}
SOURCE_FIELDS = {
    "supplier_credit_note": {"credit_id", "invoice_id"},
    "supplier_credit_invoice": {"invoice_id"},
    "supplier_credit_offset": {"credit_id", "invoice_id", "event_id"},
    "supplier_credit_bank": {"credit_id", "event_id", "direction"},
}
SCOPE_FIELDS = ("entity_id", "supplier_id", "currency", "date", "amount")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}")
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def credit_date(value: str) -> date:
    if not ISO_DAY.fullmatch(value):
        raise FinDataError("Supply dates as YYYY-MM-DD.")
    return date.fromisoformat(value)


def _units(row: dict[str, Any], currency: str) -> int:
    if resolve_currency(row) != currency:
        raise FinDataError("Credit evidence has a conflicting amount currency.")
    amount = parse_decimal(row.get("amount"))
    minor = currency_minor_unit(currency)
    if not minor <= amount <= Decimal("1e18"):
        raise FinDataError("Credit evidence requires a positive amount within the supported range.")
    units = Fraction(amount) / Fraction(minor)
    if units.denominator != 1:
        raise FinDataError("Credit evidence must use whole currency minor units.")
    return units.numerator


def _covered(periods: list[tuple[str, set[str]]], since: date, cutoff: date, observed: set[str]) -> bool:
    for period, event_ids in periods:
        start, sep, end = period.partition("..")
        if sep and observed <= event_ids:
            try:
                if credit_date(start) <= since <= cutoff <= credit_date(end):
                    return True
            except ValueError:
                continue
    return False


def assess_supplier_credit(
    scope: tuple[str, str, str, str], as_of: str, sources: dict[str, list[dict[str, Any]]],
    periods: dict[str, list[tuple[str, set[str]]]],
) -> dict[str, Any]:
    entity, supplier, currency, credit_id = scope
    cutoff = credit_date(as_of)
    minor = currency_minor_unit(currency)
    citations: list[dict[str, Any]] = []
    problems: list[str] = []

    def amount_text(units: int) -> str:
        return fmt_report_amount(units * minor, currency)

    def in_scope(row: dict[str, Any]) -> bool:
        return (row.get("entity_id"), row.get("supplier_id"), row.get("currency")) == scope[:3]

    def record(role: str, field: str, ref: str) -> tuple[dict[str, Any], date, int] | None:
        rows = [row for row in sources[role] if in_scope(row) and row.get(field) == ref]
        if not rows:
            return None
        observations = [
            (credit_date(str(row.get("date", ""))), _units(row, currency), row.get("invoice_id")) for row in rows
        ]
        if len(set(observations)) != 1:
            raise FinDataError(f"Conflicting source rows for {ref}. Resolve them before using this amount.")
        day, units, _ = observations[0]
        return rows[0], day, units

    note = record("supplier_credit_note", "credit_id", credit_id)
    issued: date | None = None
    face: int | None = None
    original = ""
    if note is None or note[1] > cutoff:
        problems.append("Obtain the supplier-issued credit note dated on or before the review date.")
    else:
        note_row, issued, face = note
        citations.append(make_citation(note_row, "supplier-issued credit"))
        original = str(note_row.get("invoice_id") or "")
        invoice = record("supplier_credit_invoice", "invoice_id", original) if REF.fullmatch(original) else None
        if invoice is None or invoice[1] > issued or invoice[2] < face:
            problems.append("Verify the original invoice ID, date and amount against the supplier credit note.")
        else:
            citations.append(make_citation(invoice[0], "original invoice"))

    totals: dict[str, int] = {}
    observed_by_role: dict[str, set[str]] = {}
    for role in ("supplier_credit_offset", "supplier_credit_bank"):
        activities: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in sources[role]:
            if row.get("entity_id") == entity:
                activities[str(row.get("event_id") or "")].append(row)
            if in_scope(row) and not REF.fullmatch(str(row.get("credit_id") or "")):
                day = credit_date(str(row.get("date", "")))
                if day <= cutoff and (issued is None or day >= issued):
                    problems.append("Identify which credit the unallocated supplier settlement belongs to.")
                    citations.append(make_citation(row, "unallocated supplier settlement"))
        # Only examine events tied to this credit or to an invoice used by one of its offsets.
        target_invoices = {
            row.get("invoice_id") for row in sources[role]
            if role == "supplier_credit_offset" and in_scope(row) and row.get("credit_id") == credit_id
        }
        relevant_ids = {
            event_id for event_id, rows in activities.items()
            if any(in_scope(row) and (row.get("credit_id") == credit_id or
                   (target_invoices and row.get("invoice_id") in target_invoices)) for row in rows)
        }
        events: dict[str, tuple[dict[str, Any], date, int]] = {}
        for event_id, rows in activities.items():
            if event_id not in relevant_ids and not any(row.get("reverses_event_id") in relevant_ids for row in rows):
                continue
            signature = ("credit_id", "invoice_id", "direction", "reverses_event_id")
            observations = {
                (credit_date(str(row.get("date", ""))), _units(row, currency), tuple(str(row.get(key) or "") for key in signature))
                for row in rows if in_scope(row)
            }
            if not REF.fullmatch(event_id) or not all(in_scope(row) for row in rows) or len(observations) != 1:
                problems.append("Resolve missing or conflicting settlement event IDs before using those amounts.")
                citations.extend(make_citation(row, "conflicting settlement record") for row in rows)
                continue
            day, units, _ = next(iter(observations))
            if day > cutoff:
                continue
            events[event_id] = rows[0], day, units
        observed_by_role[role] = {event_id for event_id, (_, day, _) in events.items() if issued is not None and day >= issued}

        reversals: dict[str, list[tuple[dict[str, Any], int]]] = defaultdict(list)
        valid: dict[str, tuple[dict[str, Any], date, int]] = {}
        for event_id, (row, day, units) in events.items():
            reversal = str(row.get("reverses_event_id") or "")
            if role == "supplier_credit_bank" and row.get("direction") != ("debit" if reversal else "credit"):
                problems.append("Verify the bank movement direction and its original refund reference.")
                citations.append(make_citation(row, "unusable bank movement"))
                continue
            if reversal:
                prior = events.get(reversal)
                if (
                    prior is None or prior[1] > day or prior[0].get("reverses_event_id")
                    or any(str(prior[0].get(key) or "") != str(row.get(key) or "") for key in ("credit_id", "invoice_id"))
                ):
                    problems.append("Match the reversal to its original settlement event and verify the amount.")
                    citations.append(make_citation(row, "unmatched reversal"))
                    continue
                reversals[reversal].append((row, units))
            else:
                valid[event_id] = row, day, units

        settled = 0
        by_invoice: dict[str, list[tuple[dict[str, Any], date, int]]] = defaultdict(list)
        for event_id, (row, day, units) in valid.items():
            target = row.get("credit_id") == credit_id
            reversed_units = sum(value for _, value in reversals[event_id])
            if reversed_units > units:
                problems.append("Resolve reversal amounts that exceed the original settlement.")
                citations.append(make_citation(row, "settlement with excess reversals"))
                citations.extend(make_citation(item, "settlement reversal") for item, _ in reversals[event_id])
                continue
            if target and (issued is None or day < issued):
                problems.append("Verify settlement dates against the date the credit was issued.")
                continue
            if target:
                citations.append(make_citation(row, "bank refund" if role == "supplier_credit_bank" else "supplier-confirmed offset"))
                citations.extend(make_citation(item, "settlement reversal") for item, _ in reversals[event_id])
            if role == "supplier_credit_bank":
                if target:
                    settled += units - reversed_units
            else:
                by_invoice[str(row.get("invoice_id") or "")].append((row, day, units - reversed_units))
        for invoice_id, offsets in by_invoice.items():
            invoice = record("supplier_credit_invoice", "invoice_id", invoice_id) if REF.fullmatch(invoice_id) else None
            if (
                invoice is None or invoice_id == original or issued is None or invoice[1] < issued
                or any(day < invoice[1] for _, day, _ in offsets) or sum(value for _, _, value in offsets) > invoice[2]
            ):
                problems.append("Verify the later invoice and the combined credit offsets applied to it.")
                continue
            settled += sum(value for row, _, value in offsets if row.get("credit_id") == credit_id)
            citations.append(make_citation(invoice[0], "later invoice supporting the offset"))
        totals[role] = settled

    bank, applied = totals["supplier_credit_bank"], totals["supplier_credit_offset"]
    if face is not None and bank + applied > face:
        problems.append("Recorded refunds and offsets exceed the credit. Resolve duplicate or incorrect allocations.")
    if issued is not None:
        if not _covered(periods["supplier_credit_offset"], issued, cutoff, observed_by_role["supplier_credit_offset"]):
            problems.append("Get the complete supplier statement or offset history through the review date.")
        if not _covered(periods["supplier_credit_bank"], issued, cutoff, observed_by_role["supplier_credit_bank"]):
            problems.append("Get complete bank refund and reversal coverage through the review date.")
    open_units = face - bank - applied if face is not None and not problems else None
    state = "awaiting_evidence" if open_units is None else ("settled" if open_units == 0 else "open")
    missing = list(dict.fromkeys(problems))
    if state == "settled":
        action = "Close the credit review. The documented refund and offset total covers the issued credit."
    elif open_units is not None:
        action = f"Ask accounts payable to collect or apply the outstanding {currency} {amount_text(open_units)}."
    else:
        action = missing[0]
    return {
        "scope": list(scope), "as_of": as_of, "state": state,
        "issued": amount_text(face) if face is not None else "",
        "bank_refunds": amount_text(bank), "invoice_offsets": amount_text(applied),
        "outstanding": amount_text(open_units) if open_units is not None else "",
        "next_action": action, "missing_evidence": missing, "citations": citations,
    }
