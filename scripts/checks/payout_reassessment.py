"""Reassess one vendor payout against dated, scoped authorization evidence."""

from __future__ import annotations

from typing import Any

from checks.vendors import bank_change_approval_date
from finmath import (
    FinDataError,
    fmt_report_amount,
    is_credit_or_reversal,
    make_citation,
    normalize_account,
    normalize_actor,
    parse_date,
    parse_decimal,
    parse_optional_date,
    resolve_currency,
)

ALTERNATIVE = "The supplied records show a properly authorized bank change effective before this payout."
_BANK_FIELDS = {"bank_account", "beneficiary_account", "iban", "account"}


def _change_citation(row: dict[str, Any], note: str) -> dict[str, Any]:
    citation = make_citation(row, note)
    change_id = str(row.get("change_id") or "").strip()
    if change_id:
        citation["record_id"] = change_id
    return citation


def assess_payout(
    payment_id: str, payments: list[dict[str, Any]], masters: list[dict[str, Any]],
    changes: list[dict[str, Any]] | None, date_format: str,
) -> dict[str, Any]:
    matched = [row for row in payments if str(row.get("payment_id") or "").strip() == payment_id]
    if len(matched) != 1:
        raise FinDataError("Supply exactly one bank payout row with the selected payment_id.")
    payment = matched[0]
    amount = parse_decimal(payment.get("amount"), "payment.amount")
    paid = parse_date(payment.get("date"), "payment.date", fmt=date_format)
    currency = resolve_currency(payment, None)
    amount_text = fmt_report_amount(amount, currency)
    vendor_id = str(payment.get("vendor_id") or "").strip().upper()
    beneficiary = normalize_account(payment.get("beneficiary_account") or "")
    if amount <= 0 or not vendor_id or not beneficiary or is_credit_or_reversal(payment, amount):
        raise FinDataError("The selected record must be a positive outflow with a vendor ID and beneficiary.")
    citations = [make_citation(payment, "Independently recorded bank payout")]

    def decision(
        state: str, hypothesis_status: str, alternative_status: str, summary: str, hint: str = "",
        kind: str = "payout_authorization_unresolved", finding_status: str = "insufficient_evidence",
    ) -> dict[str, Any]:
        return {
            "state": state, "hypothesis_status": hypothesis_status, "alternative_status": alternative_status,
            "summary": summary, "citations": citations, "next_evidence": hint,
            "finding_kind": None if hypothesis_status == "refuted" else kind,
            "finding_status": finding_status,
            "amount": amount_text, "currency": currency,
        }

    baselines = [row for row in masters if str(row.get("vendor_id") or "").strip().upper() == vendor_id]
    if len(baselines) != 1:
        return decision("baseline_unresolved", "insufficient_evidence", "untested",
                        "The payout cannot be joined to one vendor baseline.", "Supply one dated pre-payment master baseline for this vendor.")
    master = baselines[0]
    citations.append(make_citation(master, "Vendor bank-account baseline"))
    baseline = parse_optional_date(master.get("as_of_date"), field_name="master.as_of_date", fmt=date_format)
    expected = normalize_account(master.get("bank_account") or "")
    if not expected or baseline is None or baseline >= paid:
        return decision("baseline_unresolved", "insufficient_evidence", "untested",
                        "The master row cannot establish the bank account before the payout.", "Supply the vendor bank account in a snapshot dated before the payout.")
    if changes is None:
        observed = "The payout account differs from the dated master baseline." if beneficiary != expected else "The payout account matches the dated master baseline."
        return decision("awaiting_change_log", "insufficient_evidence", "untested", observed,
                        "Supply the scoped bank-change log with decision status, change and approval dates, old and new accounts, and both recorded actors.")

    approved = []
    ambiguous_dates = []
    declined = []
    for row in changes:
        if str(row.get("vendor_id") or "").strip().upper() != vendor_id or str(row.get("field") or "").strip().lower() not in _BANK_FIELDS:
            continue
        proposed = parse_optional_date(row.get("change_date"), field_name="change.change_date", fmt=date_format)
        if proposed is not None and proposed > paid:
            continue
        state = str(row.get("approval_status") or "").strip().casefold()
        if state == "rejected":
            if proposed is not None and proposed >= baseline and normalize_account(row.get("new_value") or "") == beneficiary:
                declined.append(row)
            continue
        effective = bank_change_approval_date(row, proposed, date_format, require_explicit=True) if proposed is not None else None
        if effective is None:
            if proposed is None or proposed >= baseline:
                ambiguous_dates.append(row)
        elif effective >= baseline and effective <= paid:
            approved.append((effective, row))
        elif effective > paid and normalize_account(row.get("new_value") or "") == beneficiary:
            declined.append(row)

    if not approved and not ambiguous_dates and not declined:
        return decision("change_scope_unresolved", "insufficient_evidence", "untested",
                        "The supplied change rows do not establish an effective history for this vendor and payout period.",
                        "Supply vendor-scoped workflow history or document the absence of changes from the source system.")
    if ambiguous_dates:
        citations.extend(_change_citation(row, "Relevant change without a concluded dated approval") for row in ambiguous_dates)
        return decision("change_status_unresolved", "insufficient_evidence", "untested",
                        "The supplied log leaves a relevant bank change's authorization status or timing unresolved.",
                        "Supply the effective workflow decision and recorded actors for the unresolved change.")
    approved.sort(key=lambda item: item[0])
    effective_dates = [effective for effective, _ in approved]
    citations.extend(_change_citation(row, "Recorded bank change in the authorization timeline") for _, row in approved)
    citations.extend(_change_citation(row, "Recorded change rejected or authorized after payout") for row in declined)
    if baseline in effective_dates or paid in effective_dates or len(set(effective_dates)) != len(effective_dates):
        return decision("event_order_unresolved", "insufficient_evidence", "untested",
                        "The supplied dates cannot establish the order of the baseline, approvals, and payout.",
                        "Supply timestamped workflow and payout events or a source-confirmed chronology.")

    for _, row in approved:
        next_account = normalize_account(row.get("new_value") or "")
        if not next_account or normalize_account(row.get("old_value") or "") != expected:
            return decision("change_chain_unresolved", "insufficient_evidence", "untested",
                            "The recorded changes do not connect continuously from the dated baseline.",
                            "Supply the missing change history or a dated correction explaining the broken account chain.")
        expected = next_account

    if beneficiary != expected:
        return decision("account_mismatch", "supported", "refuted",
                        f"The {currency} {amount_text} payout differs from the account reconstructed from the supplied records as of the payout date. The amount is the payout under review.",
                        "Check for a separately authorized assignment, direct beneficiary confirmation, or a missing workflow event.",
                        "payout_effective_account_mismatch", "verified_discrepancy")
    if approved:
        last_change = approved[-1][1]
        maker = normalize_actor(last_change.get("changed_by"))
        approver = normalize_actor(last_change.get("approved_by"))
        if not maker or not approver:
            return decision("change_actors_unresolved", "insufficient_evidence", "untested",
                            "The payout matches the effective changed account. The workflow fields cannot establish who entered and approved the change.",
                            "Supply both actor IDs from the workflow log.")
        if maker == approver:
            return decision("self_approved_change", "supported", "refuted",
                            f"The {currency} {amount_text} payout matches the changed account. The workflow records the same account '{last_change['approved_by']}' as maker and approver. The amount is the payout under review.",
                            "Verify who controlled the recorded login and obtain any separately authorized exception.",
                            "payout_bank_change_same_actor", "verified_discrepancy")
        return decision("approved_change_explains_payout", "refuted", "supported",
                        "A dated, continuous change with separate recorded maker and approver accounts explains the payout beneficiary.")
    return decision("baseline_explains_payout", "refuted", "not_needed",
                    "The payout matches the dated baseline and supplied history for this vendor.")
