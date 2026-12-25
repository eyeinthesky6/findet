"""Tie customer invoice allocations and posted bank credits to the receipts recorded in the books.

Also suggests an invoice for a receipt that names none, and watches the time limit for export money.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from checks.india_tds import rule_on
from due_dates import country_rules
from finmath import (
    FinDataError,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_optional_date,
    quantize_money,
    require_single_currency,
)
from jurisdictions import independent_record_sources, normalize_jurisdiction


def _key(row: dict[str, Any], field: str) -> str:
    return str(row.get(field) or "").strip()


def _amount(row: dict[str, Any], field: str, currency: str) -> Fraction:
    if row.get(field) in (None, ""):
        raise FinDataError(f"Map the confirmed {field} before reconciling customer collections.")
    amount = parse_bank_amount(row[field], currency)
    if amount < 0:
        raise FinDataError(f"Map positive customer credits for {field}. Keep refunds in their own reconciliation.")
    return amount


def _add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _company_country(rows: list[dict[str, Any]], stated: str) -> str:
    """The company's own country, as stated or as every row that names one agrees."""
    names = {stated} if stated else {_key(row, "jurisdiction") for row in rows} - {""}
    try:
        codes = {normalize_jurisdiction(name) for name in names}
    except ValueError:
        return ""
    return codes.pop() if len(codes) == 1 else ""


def _sold_abroad(row: dict[str, Any], home: str) -> bool:
    supply = _key(row, "supply_type").upper()
    if supply in {"EXP", "EXPORT"} or _key(row, "is_export").casefold() in {"yes", "y", "true", "1"}:
        return True
    country = str(first_supplied(row, "customer_country", "customer_country_code", "buyer_country") or "").strip()
    # A country with no rules of its own is still not the company's country.
    code = _company_country([], country)
    return bool(country) and (not code or code != home)


def _export_start(row: dict[str, Any], date_format: str) -> tuple[date | None, str]:
    for field, name in (("shipment_date", "shipment"), ("invoice_date", "invoice"), ("date", "invoice")):
        if day := parse_optional_date(row.get(field), field_name=field, fmt=date_format):
            return day, name
    return None, ""


def export_receipt_leads(
    invoices: list[dict[str, Any]], *, country: str, as_of: date | None, currency: str,
    received: dict[str, Fraction] | None = None, date_format: str = "%Y-%m-%d",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Unpaid sales abroad that are near or past the country's time limit for bringing the money home.

    A country without an export_receipts rule in its rules file gives nothing.
    """
    rows = country_rules(country).get("export_receipts") if country else None
    abroad = [row for row in invoices if _sold_abroad(row, country)]
    if not abroad:
        return [], []
    if not rows:
        return [], [{"kind": "export_receipt_limit_not_checked", "count": len(abroad), "citations": [make_citation(row) for row in abroad[:6]],
                     "detail": f"Some customers are abroad. FinDet holds no time limit for export money for {country}. Ask the bank whether one applies." if country
                               else "The time limit for export money was not checked. Say which country the company is in."}]
    rule = rule_on(rows, as_of)
    if as_of is None or rule is None:
        return [], [{"kind": "export_receipt_limit_not_checked", "count": len(abroad), "citations": [make_citation(row) for row in abroad[:6]],
                     "detail": "The time limit for export money was not checked. " + ("Supply the review date." if as_of is None else f"The recorded rule starts on {rows[0]['effective_from']}.")}]
    findings: list[dict[str, Any]] = []
    undated = []
    for row in abroad:
        invoice = _key(row, "invoice_id")
        raw = first_supplied(row, "outstanding_amount", "available_to_allocate", "amount")
        if raw is None:
            undated.append(row)
            continue
        owed = parse_bank_amount(raw, currency)
        if first_supplied(row, "outstanding_amount") is None:
            owed -= (received or {}).get(invoice, Fraction())
        start, counted_from = _export_start(row, date_format)
        if start is None:
            undated.append(row)
            continue
        home_currency = rule["home_currency"]
        paid_in = _key(row, "settlement_currency").upper()
        months = rule["months_when_in_home_currency"] if paid_in == home_currency else rule["months_to_receive"]
        limit = _add_months(start, months)
        if owed <= 0 or as_of < limit - timedelta(days=rule["warn_days_before"]):
            continue
        days = (limit - as_of).days
        amount = fmt_report_amount(quantize_money(owed, currency), currency)
        when = f"{-days} days past" if days < 0 else f"{days} days before"
        # Books are often kept in the home currency even when the customer pays in another.
        longer = [] if paid_in or currency != home_currency else [
            f"If the sale was billed or paid in {home_currency}, the date is {_add_months(start, rule['months_when_in_home_currency']).isoformat()}."]
        notes = [rule["counted_from"], *longer, *([rule["older_exports_note"]] if start.isoformat() < rule["effective_from"] else [])]
        findings.append({
            "kind": "collections_export_receipt_time_limit", "status": "unexplained_anomaly", "severity": "medium" if days < 0 else "low",
            "currency": currency, "excess_amount": amount, "invoice_id": invoice, "receive_by": limit.isoformat(), "days_left": days,
            "calculation": f"{currency} {amount} of invoice {invoice} to a customer abroad is still open {when} {limit.isoformat()}, "
                           f"{months} months after the {counted_from} date {start.isoformat()}. {' '.join(notes)}",
            "source": rule["source_url"], "rule_last_checked": rule["last_checked"],
            "alternative_explanations": ["The money may have arrived without being matched to the invoice.", "The bank may have given more time."],
            "recommended_corroboration": ["Ask the bank for the remittance advice for this invoice.", rule["ask"]],
            "citations": [make_citation(row, f"receive by {limit.isoformat()}")],
        })
    gaps = [{"kind": "export_receipt_dates_missing", "count": len(undated), "citations": [make_citation(row) for row in undated[:6]],
             "detail": f"{len(undated)} sale(s) abroad have no invoice or shipment date, or no amount, so the time limit was not checked for them."}] if undated else []
    return findings, gaps


def _suggest_invoices(
    money_in: list[tuple[str, dict[str, Any], Fraction]], open_invoices: dict[str, Fraction], by_invoice: dict[str, dict[str, Any]],
    currency: str, date_format: str,
) -> list[dict[str, Any]]:
    """Offer open invoices of exactly the same amount for money that names no invoice. Nothing is posted."""
    choices = []
    claims: dict[str, int] = defaultdict(int)
    for kind, row, amount in money_in:
        customer = _key(row, "customer_id").casefold()
        paid_on = parse_optional_date(first_supplied(row, "receipt_date", "date", "posting_date"), field_name="receipt_date", fmt=date_format)
        found = []
        for invoice, owed in open_invoices.items():
            source = by_invoice[invoice]
            billed = parse_optional_date(first_supplied(source, "invoice_date", "date"), field_name="invoice_date", fmt=date_format)
            other = _key(source, "customer_id").casefold()
            if owed == amount and not (customer and other and customer != other) and not (paid_on and billed and billed > paid_on):
                found.append(invoice)
        if found:
            choices.append((kind, row, amount, found))
            for invoice in found:
                claims[invoice] += 1
    suggestions = []
    for kind, row, amount, found in choices:
        single = len(found) == 1 and claims[found[0]] == 1
        shared = not single and len(found) == 1
        suggestions.append({
            "status": "suggested_not_posted", "record": kind, "record_id": _key(row, "receipt_id" if kind == "receipt" else "movement_id"),
            "amount": fmt_report_amount(quantize_money(amount, currency), currency), "currency": currency,
            "match": "one_open_invoice" if single else "several_choices", "invoice_ids": found,
            "say": f"Invoice {found[0]} is the only open invoice of this amount. Confirm it with the customer before posting." if single
                   else f"Invoice {found[0]} has this amount, but so does more than one receipt. Ask the customer which receipt paid it." if shared
                   else f"{len(found)} open invoices have this amount. Ask the customer which one was paid.",
            "citations": [make_citation(row), *(make_citation(by_invoice[invoice]) for invoice in found)],
        })
    return suggestions


def check_customer_collections(
    invoices: list[dict[str, Any]], receipts: list[dict[str, Any]], allocations: list[dict[str, Any]],
    bank_credits: list[dict[str, Any]], *, default_currency: str = "",
    jurisdiction: str = "", as_of_date: str = "", date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    currency = require_single_currency([*invoices, *receipts, *allocations, *bank_credits], default_currency)
    gaps: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    settlements = []

    def money(value: Fraction) -> str:
        return fmt_report_amount(quantize_money(value, currency), currency)

    def gap(kind: str, detail: str, rows: list[dict[str, Any]]) -> None:
        gaps.append({"kind": kind, "detail": detail, "citations": [make_citation(row) for row in rows]})

    def unique(rows: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            groups[_key(row, field)].append(row)
        found = {}
        for key, members in groups.items():
            if not key or len(members) != 1:
                gap("collections_identity_unconfirmed", f"Confirm the unique {field} for the supplied records.", members)
            else:
                found[key] = members[0]
        return found

    def difference(kind: str, context: str, expected: Fraction, observed: Fraction, rows: list[dict[str, Any]]) -> None:
        findings.append({
            "kind": kind, "status": "verified_discrepancy", "severity": "medium", "currency": currency,
            "excess_amount": money(abs(observed - expected)),
            "calculation": f"{context}: expected {currency} {money(expected)}, observed {currency} {money(observed)}.",
            "citations": [make_citation(row) for row in rows],
            "alternative_explanations": ["A posting, approved adjustment or allocation may be recorded in a later export."],
        })

    by_invoice = unique(invoices, "invoice_id")
    by_receipt = unique(receipts, "receipt_id")
    by_allocation = unique(allocations, "allocation_id")
    invoice_allocations: dict[str, list[dict[str, Any]]] = defaultdict(list)
    receipt_allocations: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in by_allocation.values():
        invoice, receipt = _key(row, "invoice_id"), _key(row, "receipt_id")
        if invoice not in by_invoice or receipt not in by_receipt:
            gap("collections_allocation_source_missing", "Get the original invoice and receipt for this allocation.", [row])
            continue
        invoice_allocations[invoice].append(row)
        receipt_allocations[receipt].append(row)

    open_invoices: dict[str, Fraction] = {}
    allocated_to: dict[str, Fraction] = {}
    unnamed: list[tuple[str, dict[str, Any], Fraction]] = []
    for invoice, row in by_invoice.items():
        linked = invoice_allocations[invoice]
        expected = _amount(row, "available_to_allocate", currency)
        allocated = sum((_amount(a, "allocated_amount", currency) for a in linked), Fraction())
        if allocated > expected:
            difference("collections_invoice_overallocated", f"Allocations to invoice {invoice}", expected, allocated, [row, *linked])
        elif allocated < expected:
            open_invoices[invoice] = expected - allocated
        allocated_to[invoice] = allocated

    expected_credits: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for receipt, row in by_receipt.items():
        gross = _amount(row, "gross_receipt", currency)
        linked = receipt_allocations[receipt]
        allocated = sum((_amount(a, "allocated_amount", currency) for a in linked), Fraction())
        if allocated > gross:
            difference("collections_receipt_overallocated", f"Allocations from receipt {receipt}", gross, allocated, [row, *linked])
        elif allocated < gross:
            gap("collections_receipt_unallocated", f"Confirm the remaining allocation or customer advance for receipt {receipt}.", [row, *linked])
            if not linked:
                unnamed.append(("receipt", row, gross))
        account, reference = _key(row, "bank_account_id"), _key(row, "bank_reference")
        if not account or not reference:
            gap("collections_reference_missing", "Get the confirmed bank account and settlement reference for this receipt.", [row])
            continue
        expected_credits[(account, reference)].append(row)

    # A bank credit of the same amount as a recorded receipt may be the same money, so only the receipt gets a suggestion.
    receipt_amounts = {_amount(row, field, currency) for row in by_receipt.values() for field in ("gross_receipt", "expected_bank_amount") if _key(row, field)}

    def unmatched_credit(row: dict[str, Any]) -> None:
        amount = _amount(row, "amount", currency)
        if amount and amount not in receipt_amounts:
            unnamed.append(("bank_credit", row, amount))

    posted: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in unique(bank_credits, "movement_id").values():
        account, reference = _key(row, "bank_account_id"), _key(row, "bank_reference")
        if not account or not reference:
            gap("collections_credit_reference_missing", "Confirm the bank account and reference for this customer credit.", [row])
            unmatched_credit(row)
        else:
            posted[(account, reference)].append(row)

    for key, members in expected_credits.items():
        credits = posted.pop(key, [])
        if len(credits) != 1 or any(not independent_record_sources(row, credits[0]) for row in members):
            gap("collections_bank_credit_unconfirmed", f"Get the independently posted credit for settlement {key[1]} and resolve duplicate references.", [*members, *credits])
            continue
        if any(_amount(row, "expected_bank_amount", currency) != _amount(row, "gross_receipt", currency)
               and not _key(row, "settlement_evidence_ref") for row in members):
            gap("collections_adjustment_unconfirmed", "Supply a settlement reference for the fee, withholding or reserve between gross and net cash.", members)
            continue
        expected = sum((_amount(row, "expected_bank_amount", currency) for row in members), Fraction())
        actual = _amount(credits[0], "amount", currency)
        if expected != actual:
            difference("collections_bank_credit_difference", f"Settlement {key[1]}", expected, actual, [*members, *credits])
        else:
            settlements.append({"bank_account_id": key[0], "bank_reference": key[1], "amount": money(actual),
                                "currency": currency, "receipt_ids": [_key(row, "receipt_id") for row in members],
                                "citations": [make_citation(row) for row in [*members, *credits]]})
    for _, rows in posted.items():
        gap("collections_credit_not_linked", "Find the receipt or other documented source of this bank credit.", rows)
        for row in rows:
            unmatched_credit(row)

    suggested = _suggest_invoices(unnamed, open_invoices, by_invoice, currency, date_format)
    all_rows = [*invoices, *receipts, *allocations, *bank_credits]
    as_of = parse_optional_date(as_of_date, field_name="as_of_date", fmt=date_format)
    if as_of is None:
        dates = [day for row in all_rows for field in ("date", "invoice_date", "receipt_date", "posting_date")
                 if (day := parse_optional_date(row.get(field), field_name=field, fmt=date_format))]
        as_of = max(dates, default=None)
    export_findings, export_gaps = export_receipt_leads(
        list(by_invoice.values()), country=_company_country(all_rows, jurisdiction), as_of=as_of,
        currency=currency, received=allocated_to, date_format=date_format)
    if export_findings and not as_of_date and as_of:
        export_gaps.append({"kind": "export_receipt_date_inferred", "detail": f"Time left was counted from {as_of.isoformat()}, the latest date in the files."})
    findings.extend(export_findings)
    gaps.extend(export_gaps)

    return make_check_result(check_name="collections_close", parameters={"currency": currency},
                             input_summary={"invoices": len(invoices), "receipts": len(receipts), "allocations": len(allocations),
                                            "bank_credits": len(bank_credits), "matched_settlements": len(settlements),
                                            "suggested_matches": len(suggested)},
                             findings=findings, lookalikes_filtered=[], coverage_limitations=gaps,
                             untrusted_text_warnings=[], extra={"customer_settlements": settlements, "suggested_matches": suggested})
