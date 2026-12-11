"""Tie customer invoice allocations and posted bank credits to the receipts recorded in the books."""

from __future__ import annotations

from collections import defaultdict
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from finmath import FinDataError, fmt_report_amount, make_check_result, make_citation, quantize_money, require_single_currency
from jurisdictions import independent_record_sources


def _key(row: dict[str, Any], field: str) -> str:
    return str(row.get(field) or "").strip()


def _amount(row: dict[str, Any], field: str, currency: str) -> Fraction:
    if row.get(field) in (None, ""):
        raise FinDataError(f"Map the confirmed {field} before reconciling customer collections.")
    amount = parse_bank_amount(row[field], currency)
    if amount < 0:
        raise FinDataError(f"Map positive customer credits for {field}. Keep refunds in their own reconciliation.")
    return amount


def check_customer_collections(
    invoices: list[dict[str, Any]], receipts: list[dict[str, Any]], allocations: list[dict[str, Any]],
    bank_credits: list[dict[str, Any]], *, default_currency: str = "",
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

    for invoice, row in by_invoice.items():
        linked = invoice_allocations[invoice]
        expected = _amount(row, "available_to_allocate", currency)
        allocated = sum((_amount(a, "allocated_amount", currency) for a in linked), Fraction())
        if allocated > expected:
            difference("collections_invoice_overallocated", f"Allocations to invoice {invoice}", expected, allocated, [row, *linked])

    expected_credits: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for receipt, row in by_receipt.items():
        gross = _amount(row, "gross_receipt", currency)
        linked = receipt_allocations[receipt]
        allocated = sum((_amount(a, "allocated_amount", currency) for a in linked), Fraction())
        if allocated > gross:
            difference("collections_receipt_overallocated", f"Allocations from receipt {receipt}", gross, allocated, [row, *linked])
        elif allocated < gross:
            gap("collections_receipt_unallocated", f"Confirm the remaining allocation or customer advance for receipt {receipt}.", [row, *linked])
        account, reference = _key(row, "bank_account_id"), _key(row, "bank_reference")
        if not account or not reference:
            gap("collections_reference_missing", "Get the confirmed bank account and settlement reference for this receipt.", [row])
            continue
        expected_credits[(account, reference)].append(row)

    posted: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in unique(bank_credits, "movement_id").values():
        account, reference = _key(row, "bank_account_id"), _key(row, "bank_reference")
        if not account or not reference:
            gap("collections_credit_reference_missing", "Confirm the bank account and reference for this customer credit.", [row])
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

    return make_check_result(check_name="collections_close", parameters={"currency": currency},
                             input_summary={"invoices": len(invoices), "receipts": len(receipts), "allocations": len(allocations),
                                            "bank_credits": len(bank_credits), "matched_settlements": len(settlements)},
                             findings=findings, lookalikes_filtered=[], coverage_limitations=gaps,
                             untrusted_text_warnings=[], extra={"customer_settlements": settlements})
