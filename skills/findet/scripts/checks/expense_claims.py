"""Screen employee expense claims and their supporting records."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from finmath import FinDataError, fmt_report_amount, make_citation, normalize_name, parse_date, parse_decimal, resolve_currency

EXPENSE_TITLES = {
    "expense_claim_self_approval": "The same ID claimed or submitted the expense and approved it",
    "expense_receipt_support_gap": "Check incomplete expense receipt support",
    "expense_shared_receipt_attachment": "Expense claims reference the same receipt attachment",
    "expense_shared_receipt_reference": "Expense claims reference the same merchant receipt",
    "expense_possible_receipt_reuse": "Compare expense claims with the same event and amount",
    "duplicate_card_and_cash_expense_claim": "Check a possible card and cash double claim",
}

_PLACEHOLDERS = {"", "-", "0", "n/a", "na", "none", "null", "unknown", "not available"}


def _value(row: dict[str, Any], field: str) -> str:
    value = str(row.get(field) or "").strip()
    return "" if value.casefold() in _PLACEHOLDERS else value


def _claim_finding(kind: str, rows: list[dict[str, Any]], summary: str, alternative: str, evidence: str) -> dict[str, Any]:
    return {
        "kind": kind, "status": "unexplained_anomaly", "evidence_confidence": "medium",
        "calculation": summary, "excess_amount": None,
        "citations": [make_citation(row, "expense claim") for row in rows],
        "alternative_explanations": [alternative], "missing_evidence": [evidence],
    }


def _claim_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if not key.startswith("_source") and key not in {"source_file", "source_row"}}


def check_expense_claim_support(
    rows: list[dict[str, Any]], home_currency: str, date_format: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Use known receipt and approval facts and leave unsupported comparisons open."""
    findings: list[dict[str, Any]] = []
    missing: Counter[str] = Counter()
    by_claim: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not (claim_id := _value(row, "claim_id") or _value(row, "record_id")):
            missing["expense_claim_identity_missing"] += 1
            continue
        by_claim[(_value(row, "entity_id").casefold(), claim_id.casefold())].append(row)

    attachments: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    references: defaultdict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    events: defaultdict[tuple[str, str, str, str, Decimal], list[dict[str, Any]]] = defaultdict(list)
    employees: dict[tuple[str, str], str] = {}
    counts: Counter[str] = Counter()
    for key, copies in by_claim.items():
        row = copies[0]
        first_fields = _claim_fields(row)
        if any(_claim_fields(other) != first_fields for other in copies[1:]):
            missing["expense_claim_versions_conflict"] += 1
            continue
        entity, claim = key
        counts["unique_claims_screened"] += 1
        employee = _value(row, "employee_id").casefold()
        employees[key] = employee
        approver = _value(row, "approved_by").casefold()
        submitter = _value(row, "submitted_by").casefold()
        if approver and (employee or submitter):
            counts["approval_identity_comparisons"] += 1
            if approver in {employee, submitter}:
                relation = "claimant" if approver == employee else "submitter"
                findings.append(_claim_finding(
                    "expense_claim_self_approval", [row], f"Claim {claim} records the same ID as {relation} and approver.",
                    "The export may show a workflow owner or an authorized exception with separate review.",
                    "Check the actual approval history and authority. Ask who reviewed this specific claim independently.",
                ))
        else:
            missing["expense_approval_identity_missing"] += 1

        receipt_number = _value(row, "receipt_number").casefold()
        receipt_date = _value(row, "receipt_date")
        dated_receipt = ""
        if receipt_date:
            try:
                dated_receipt = parse_date(receipt_date, "receipt date", date_format).isoformat()
            except FinDataError:
                missing["expense_receipt_date_invalid"] += 1
        merchant = normalize_name(_value(row, "merchant"))
        reviewed = _value(row, "receipt_reviewed").casefold() in {"yes", "true", "1"}
        if reviewed:
            counts["original_receipts_reviewed"] += 1
            absent = [label for label, value in (("date", receipt_date), ("number", receipt_number)) if not value]
            if absent:
                handwriting = "handwritten " if _value(row, "receipt_format").casefold() == "handwritten" else ""
                findings.append(_claim_finding(
                    "expense_receipt_support_gap", [row],
                    f"The inspected {handwriting}receipt for claim {claim} has no " + " or ".join(absent) + " recorded.",
                    "A small supplier can issue a valid handwritten receipt or the claim may have other support.",
                    "Ask for the original, supplier confirmation or independent proof of the purchase and the documented exception approval.",
                ))
        else:
            missing["expense_original_receipt_not_reviewed"] += 1

        digest = _value(row, "receipt_sha256").casefold()
        valid_digest = re.fullmatch(r"[0-9a-f]{64}", digest)
        if valid_digest:
            attachments[(entity, digest)].append(row)
        elif digest:
            missing["expense_receipt_digest_invalid"] += 1
        # A receipt number is merchant scoped and may repeat on different dates.
        if merchant and receipt_number and dated_receipt:
            references[(entity, merchant, receipt_number, dated_receipt)].append(row)
        event = _value(row, "receipt_event_ref").casefold()
        if merchant and event and employee:
            try:
                amount = parse_decimal(row.get("amount"), "expense amount")
                currency = resolve_currency(row, home_currency)
            except FinDataError:
                missing["expense_pattern_amount_invalid"] += 1
            else:
                if amount > 0:
                    events[(entity, merchant, event, currency, amount)].append(row)
        if not (valid_digest or (merchant and receipt_number and dated_receipt) or (merchant and event and employee)):
            missing["expense_receipt_link_missing"] += 1

    groups_reported: set[tuple[tuple[str, str], ...]] = set()
    for groups, kind, detail in (
        (attachments, "expense_shared_receipt_attachment", "the same attachment digest"),
        (references, "expense_shared_receipt_reference", "the same merchant, receipt number and receipt date"),
        (events, "expense_possible_receipt_reuse", "the same merchant, event reference, currency and amount"),
    ):
        for match_key, group in groups.items():
            if len(group) < 2:
                continue
            claim_keys = tuple(sorted(
                (_value(row, "entity_id").casefold(), (_value(row, "claim_id") or _value(row, "record_id")).casefold())
                for row in group
            ))
            known_people = {employees[key] for key in claim_keys} - {""}
            if kind == "expense_possible_receipt_reuse":
                if len(known_people) < 2:
                    continue
                # Different recorded receipt numbers or dates can be normal purchases for the same job.
                if any(len({_value(row, field).casefold() for row in group} - {""}) > 1 for field in ("receipt_number", "receipt_date")):
                    continue
            if claim_keys in groups_reported:
                continue
            groups_reported.add(claim_keys)
            cross_employee = f" across {len(known_people)} employee IDs" if len(known_people) > 1 else ""
            amount_note = ""
            if isinstance(matched_amount := match_key[-1], Decimal):
                currency = match_key[-2]
                amount_note = f" Each records {currency} {fmt_report_amount(matched_amount, currency, grouped=True)}."
            findings.append(_claim_finding(
                kind, group, f"{len(group)} expense claims{cross_employee} show {detail}.{amount_note}",
                "Employees may have allocated a legitimate shared expense or linked a batch document.",
                "Compare the original receipt or supplier record and the allocation. Trace distinct claims to actual debits before quantifying an overpayment.",
            ))

    details = {
        "expense_claim_identity_missing": "Map a stable claim-line ID before comparing claims.",
        "expense_claim_versions_conflict": "Compare overlapping extracts or claim revisions and establish the applicable record.",
        "expense_approval_identity_missing": "Ask for claim-level approval history with stable claimant and approver IDs.",
        "expense_original_receipt_not_reviewed": "Sample original receipts and record whether dates, numbers and independent approvals are present.",
        "expense_receipt_digest_invalid": "Use the SHA-256 digest of the original attachment from the authorized source.",
        "expense_receipt_date_invalid": "Confirm the receipt date and its format on the original document.",
        "expense_pattern_amount_invalid": "Supply valid same-currency claim amounts for the affected event comparisons.",
        "expense_receipt_link_missing": "Collect the original receipt or a specific event reference. Equal amounts alone leave receipt reuse untested.",
    }
    coverage = [{"kind": kind, "count": count, "detail": detail} for kind, detail in details.items() if (count := missing[kind])]
    return findings, coverage, dict(counts)


def expense_amount_samples(
    rows: list[dict[str, Any]], home_currency: str, date_format: str, limit: int,
) -> list[dict[str, Any]]:
    """Select repeated recorded amounts to sample. A group is not a finding."""
    cohorts: Counter[tuple[str, str, str, str, str]] = Counter()
    counts: Counter[tuple[tuple[str, str, str, str, str], Decimal]] = Counter()
    examples: defaultdict[tuple[tuple[str, str, str, str, str], Decimal], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        try:
            amount = parse_decimal(row.get("amount"), "expense amount")
            currency = resolve_currency(row, home_currency)
        except FinDataError:
            continue
        if amount <= 0:
            continue
        posted = _value(row, "date")
        period = _value(row, "period")
        if posted:
            try:
                period = parse_date(posted, "expense posting date", date_format).isoformat()[:7]
            except FinDataError:
                continue
        cohort = (_value(row, "entity_id"), period, _value(row, "branch"), _value(row, "category"), currency)
        key = (cohort, amount)
        cohorts[cohort] += 1
        counts[key] += 1
        if len(examples[key]) < 5:
            examples[key].append(make_citation(row))

    groups = sorted((key for key in counts if counts[key] > 1), key=lambda key: (-counts[key], key))[:limit]
    return [
        {
            "entity_id": cohort[0], "period": cohort[1], "branch": cohort[2], "category": cohort[3],
            "currency": cohort[4], "recorded_amount": fmt_report_amount(amount, cohort[4]),
            "rows_with_amount": counts[(cohort, amount)], "rows_in_comparable_group": cohorts[cohort],
            "example_rows": examples[(cohort, amount)],
            "next_check": "Compare fixed allowances and source receipts or approvals before drawing a conclusion.",
        }
        for cohort, amount in groups
    ]
