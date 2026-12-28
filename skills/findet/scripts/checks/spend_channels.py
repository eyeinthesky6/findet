"""Evidence-led first checks for company cards, petty cash floats and bank fees."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from finmath import FinDataError, amount_currency, first_supplied, fmt_report_amount, make_citation, normalize_name, parse_date, parse_decimal, resolve_currency

CHANNEL_TITLES = {
    "card_repeat_charge": "Check repeated corporate card charges",
    "petty_cash_count_difference": "Reconcile petty cash to the physical count",
    "bank_fee_above_supplied_rate": "Check bank charges against agreed terms",
}


_PETTY_CASH_RE = re.compile(r"\b(?:petty[\s_-]*cash|cash[\s_-]+in[\s_-]+hand|cash[\s_-]+voucher|imprest)(?![^\W_])|^\s*cash\s*$", re.IGNORECASE)
_PETTY_CASH_PAYEE_RE = re.compile(r"^\s*(?:petty\s+cash|cash\s+in\s+hand|imprest)\b|^\s*cash\s*$", re.IGNORECASE)


def is_petty_cash_row(row: dict[str, Any]) -> bool:
    """Tell a cash float entry from a payment whose supplier or note merely mentions cash."""
    mode = str(first_supplied(row, "payment_mode", "payment_method") or "")
    paid_electronically = bool(mode.strip()) and not re.search(r"cash|imprest", mode, re.IGNORECASE)
    if paid_electronically or any(char.isdigit() for char in str(row.get("beneficiary_account") or "")):
        return False
    return bool(_PETTY_CASH_PAYEE_RE.search(_text(row, "vendor_name"))) or any(
        _PETTY_CASH_RE.search(_text(row, field)) for field in ("memo", "record_type"))


def _text(row: dict[str, Any], field: str) -> str:
    return str(row.get(field) or "").strip()


def _amount(row: dict[str, Any], field: str, currency: str) -> Decimal:
    value = row.get(field)
    if (explicit := amount_currency(value)) and explicit != currency:
        raise FinDataError(f"{field} is stated in a different currency.")
    result = parse_decimal(value, field)
    if result < 0:
        raise FinDataError(f"{field} must be non-negative.")
    return result


def _lead(kind: str, rows: list[dict[str, Any]], calculation: str, alternatives: str, required: str) -> dict[str, Any]:
    return {
        "kind": kind, "status": "unexplained_anomaly", "evidence_confidence": "medium", "excess_amount": None,
        "calculation": calculation, "citations": [make_citation(row) for row in rows],
        "alternative_explanations": [alternatives], "missing_evidence": [required],
    }


def _gap(coverage: list[dict[str, Any]], kind: str, count: int, detail: str) -> None:
    if count:
        coverage.append({"kind": kind, "count": count, "detail": detail})


def check_spend_channels(
    cards: list[dict[str, Any]], floats: list[dict[str, Any]], fees: list[dict[str, Any]],
    currency: str, date_format: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    card_groups: defaultdict[tuple[str, str, str, str, str, Decimal], dict[str, dict[str, Any]]] = defaultdict(dict)
    card_missing = 0
    for row in cards:
        if _text(row, "status").casefold() in {"pending", "authorization", "reversed", "cancelled", "declined"}:
            continue
        card = _text(row, "card_id")
        merchant = _text(row, "merchant_id") or normalize_name(_text(row, "merchant"))
        txid = _text(row, "transaction_id") or _text(row, "record_id")
        try:
            posted = parse_date(row.get("date"), "card posting date", date_format).isoformat()
            cur = resolve_currency(row, currency)
            charge = parse_decimal(row.get("amount"), "card amount")
        except FinDataError:
            card_missing += 1
            continue
        if charge <= 0:
            continue
        if not all((card, merchant, txid)):
            card_missing += 1
            continue
        card_groups[(_text(row, "entity_id"), card, merchant, posted, cur, charge)].setdefault(txid, row)
    for (_, _, _, posted, cur, charge), records in sorted(card_groups.items()):
        if len(records) > 1:
            findings.append(_lead(
                "card_repeat_charge", list(records.values()),
                f"{len(records)} card transaction IDs share a card, merchant, posting date ({posted}) and {cur} {fmt_report_amount(charge, cur)} amount.",
                "Separate legitimate purchases may have the same price or a reversal may settle later.",
                "Compare original card transaction and authorization IDs, receipts, posted refunds and any company or employee claim.",
            ))
    _gap(coverage, "card_charge_details_missing", card_missing,
         "Supply stable masked card IDs, merchant, posting date, currency, amount and transaction IDs for skipped card comparisons.")

    float_missing = 0
    float_keys: Counter[tuple[str, str, str]] = Counter(
        (_text(row, "entity_id"), _text(row, "float_id"), _text(row, "date")) for row in floats
    )
    for row in floats:
        key = (_text(row, "entity_id"), _text(row, "float_id"), _text(row, "date"))
        try:
            if not key[1] or float_keys[key] != 1:
                raise FinDataError("Provide a unique snapshot for the float on this date.")
            parse_date(row.get("date"), "float count date", date_format)
            cur = resolve_currency(row, currency)
            opening, replenished, vouchers, returned, counted = (
                _amount(row, field, cur) for field in ("opening_cash", "replenishments", "voucher_total", "bank_returns", "cash_count")
            )
        except FinDataError:
            float_missing += 1
            continue
        expected = opening + replenished - vouchers - returned
        if counted != expected:
            findings.append(_lead(
                "petty_cash_count_difference", [row],
                f"Float {key[1]} has expected cash of {cur} {fmt_report_amount(expected, cur)} and a supplied count of "
                f"{cur} {fmt_report_amount(counted, cur)}. Difference {cur} {fmt_report_amount(abs(expected - counted), cur)}.",
                "A voucher may be unposted, recorded in the wrong period or included in another count.",
                "Obtain the signed cash count, replenishment and bank return records, and sample serial vouchers and approvals.",
            ))
    _gap(coverage, "petty_cash_count_support_missing", float_missing,
         "Supply a unique dated count per float with same-currency opening cash, replenishments, vouchers, returns and counted cash.")

    fee_missing = 0
    fee_totals: defaultdict[tuple[str, str, str, str], Decimal] = defaultdict(Decimal)
    fee_counts: Counter[tuple[str, str, str, str]] = Counter()
    for row in fees:
        try:
            cur = resolve_currency(row, currency)
            charge = _amount(row, "amount", cur)
        except FinDataError:
            fee_missing += 1
            continue
        fee_key = (_text(row, "entity_id"), _text(row, "account_id"), _text(row, "fee_code") or "Unclassified fee", cur)
        fee_totals[fee_key] += charge
        fee_counts[fee_key] += 1
        try:
            if not fee_key[1] or not _text(row, "fee_code") or not _text(row, "tariff_ref"):
                raise FinDataError("The fee needs an account, fee code and tariff reference.")
            parse_date(row.get("date"), "fee date", date_format)
            limit = _amount(row, "allowed_amount", cur)
        except FinDataError:
            fee_missing += 1
            continue
        if charge > limit:
            findings.append(_lead(
                "bank_fee_above_supplied_rate", [row],
                f"Bank charge {fee_key[2]} is {cur} {fmt_report_amount(charge, cur)} against the supplied allowance of "
                f"{cur} {fmt_report_amount(limit, cur)}. Difference {cur} {fmt_report_amount(charge - limit, cur)}.",
                "Tax, a volume tier, a separate service or a dated amendment may explain the amount.",
                "Verify the original debit, effective tariff or bank agreement, waivers, taxes and any fee refund.",
            ))
    _gap(coverage, "bank_fee_terms_missing", fee_missing,
         "Obtain the actual bank charge and applicable dated tariff or waiver for the same fee, account and currency.")
    return findings, coverage, {"bank_fee_totals": [
        {"entity_id": entity, "account_id": account, "fee_code": fee, "currency": cur,
         "rows": fee_counts[(entity, account, fee, cur)], "amount": fmt_report_amount(amount, cur)}
        for (entity, account, fee, cur), amount in sorted(fee_totals.items())
    ]}
