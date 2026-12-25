"""Evidence-linked process-gap discovery & conformance checks (Issue #30).

Works from 1 file upward (no formal ERP event log required). Reconstructs
observed procurement/payment chains (PO -> Receipt/Acceptance -> Invoice -> Approval -> Payment),
distinguishes missing controls vs. policy breaches vs. missing evidence vs. financial
contradictions, respects small-team compensating controls, and avoids double-counting
financial exposure across multiple control gaps on the same transaction.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from checks import CONTROL_GAP_TYPES as CONTROL_GAP_TYPES
from finmath import (
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_actor,
    parse_optional_date,
    parse_optional_decimal,
    require_single_currency,
)


def _index_by_key(rows: list[dict[str, Any]] | None, *keys: str) -> dict[str, list[dict[str, Any]]]:
    idx: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows or []:
        for k in keys:
            val = str(row.get(k) or "").strip()
            if val:
                idx[val].append(row)
                break
    return idx


def _month(record: dict[str, Any]) -> str:
    """The record's month as YYYY-MM, or an empty string when its period is written another way."""
    period = str(record.get("period") or "").strip()
    return period if re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period) else ""


def _in_time_for(record: dict[str, Any], payment: dict[str, Any]) -> bool:
    """A bill, order, receipt or approval from the payment's month or an earlier one can support that payment."""
    if not (record.get("period") and payment.get("period")) or record["period"] == payment["period"]:
        return True
    earlier, paid = _month(record), _month(payment)
    return bool(earlier and paid and earlier < paid)


def _nearest_month(records: list[dict[str, Any]], payment: dict[str, Any]) -> list[dict[str, Any]]:
    """Prefer this month's records when a reference number is used again in another month."""
    return [r for r in records if r.get("period") == payment.get("period")] or records


def check_process_gaps(
    *,
    payments: list[dict[str, Any]] | None = None,
    invoices: list[dict[str, Any]] | None = None,
    purchase_orders: list[dict[str, Any]] | None = None,
    receipts: list[dict[str, Any]] | None = None,
    approvals: list[dict[str, Any]] | None = None,
    approval_evidence: list[dict[str, Any]] | None = None,
    compensating_controls: list[dict[str, Any]] | None = None,
    approval_threshold: Decimal | str | None = None,
    default_currency: str = "",
) -> dict[str, Any]:
    """Reconstruct transaction chains and classify process/control gaps without double counting."""
    thresh = parse_optional_decimal(approval_threshold, "approval_threshold")
    all_rows = [
        *(payments or []),
        *(invoices or []),
        *(purchase_orders or []),
        *(receipts or []),
        *(approvals or []),
        *(approval_evidence or []),
    ]
    cur = require_single_currency(all_rows, default_currency=default_currency) if all_rows else (default_currency or "UNKNOWN")

    findings: list[dict[str, Any]] = []
    lookalikes_filtered: list[dict[str, Any]] = []
    coverage_limitations: list[dict[str, Any]] = []
    seq = 0

    if not payments and not invoices:
        coverage_limitations.append({
            "kind": "evidence_incomplete",
            "detail": "Provide at least --payments or --invoices to reconstruct expenditure process chains.",
        })
        return make_check_result(
            check_name="process_gaps",
            parameters={"approval_threshold": str(thresh) if thresh is not None else None, "currency": cur},
            input_summary={"payments": 0, "invoices": 0},
            findings=[],
            lookalikes_filtered=[],
            coverage_limitations=coverage_limitations,
            untrusted_text_warnings=[],
            extra={"process_variants": {}, "control_coverage": {}},
        )

    inv_by_id = _index_by_key(invoices, "invoice_id", "invoice_no")
    po_by_id = _index_by_key(purchase_orders, "po_id", "po_number")
    rcpt_by_po = _index_by_key(receipts, "po_id", "invoice_id", "grn_id")
    appr_by_ref = _index_by_key(approvals, "invoice_id", "payment_id", "po_id")
    policy_by_payment = _index_by_key(approval_evidence, "payment_id")
    exact_approvals = _index_by_key(approvals, "payment_id")

    comp_map: dict[str, dict[str, Any]] = {}
    for cc in compensating_controls or []:
        proc = str(first_supplied(cc, "process_name", "control_name") or "").strip().lower()
        if proc:
            comp_map[proc] = cc

    has_po_table = purchase_orders is not None
    has_rcpt_table = receipts is not None
    has_appr_table = approvals is not None

    if not has_po_table:
        coverage_limitations.append({
            "kind": "evidence_incomplete",
            "detail": "Purchase orders file not provided; PO authorization control is not_assessable.",
        })
    if not has_rcpt_table:
        coverage_limitations.append({
            "kind": "evidence_incomplete",
            "detail": "Goods/service receipts file not provided; independent delivery acceptance is not_assessable.",
        })
    if not has_appr_table:
        coverage_limitations.append({
            "kind": "evidence_incomplete",
            "detail": "Approvals log not provided; formal maker-checker approval trail is not_assessable.",
        })

    variant_counts: dict[str, int] = defaultdict(int)
    assessed_chains = 0
    chains_with_independent_receipt = 0
    reviewed_exceptions = 0
    chains_with_valid_approval = 0
    counted_exposure_keys: set[str] = set()

    source_rows = payments if payments else (invoices or [])
    payment_counts = Counter(str(p.get("payment_id") or "") for p in payments or [])
    corrections = []
    for row in source_rows:
        assessed_chains += 1
        pay_id = str(first_supplied(row, "payment_id", "record_id") or "")
        inv_ref = str(first_supplied(row, "invoice_ref", "invoice_id", "invoice_no") or "")
        po_ref = str(first_supplied(row, "po_id", "po_number") or "")
        amt = parse_optional_decimal(first_supplied(row, "paid_amount", "amount"), "amount", default=Decimal("0")) or Decimal("0")
        pay_date = parse_optional_date(first_supplied(row, "payment_date", "date"), field_name="payment_date")
        pay_actor = normalize_actor(str(first_supplied(row, "released_by", "initiated_by", "actor") or ""))
        supplier = str(first_supplied(row, "supplier_id", "vendor_id") or "").strip()
        exposure_key = json.dumps([row.get("entity_id"), row.get("registration_id"), supplier,
                                   inv_ref or pay_id or f"row:{row.get('row', assessed_chains)}"], default=str)

        def compatible(record: dict[str, Any], payment: dict[str, Any] = row, party: str = supplier) -> bool:
            counterparty = str(first_supplied(record, "supplier_id", "vendor_id") or "").strip()
            if party and counterparty and party != counterparty:
                return False
            return _in_time_for(record, payment) and all(
                not (record.get(field) and payment.get(field)) or record[field] == payment[field]
                for field in ("entity_id", "jurisdiction", "registration_id", "payment_id"))

        def supporting(records: list[dict[str, Any]], payment: dict[str, Any] = row) -> list[dict[str, Any]]:
            return _nearest_month([r for r in records if compatible(r)], payment)

        linked_invs = supporting(inv_by_id.get(inv_ref, [])) if inv_ref else []
        if not po_ref and linked_invs:
            po_ref = str(first_supplied(linked_invs[0], "po_id", "po_number") or "")
        linked_pos = supporting(po_by_id.get(po_ref, [])) if po_ref else []
        linked_rcpts = (rcpt_by_po.get(po_ref, []) if po_ref else []) or (rcpt_by_po.get(inv_ref, []) if inv_ref else [])
        linked_apprs = exact_approvals.get(pay_id, []) or (
            (appr_by_ref.get(inv_ref, []) if inv_ref else [])
            or (appr_by_ref.get(pay_id, []) if pay_id else [])
            or (appr_by_ref.get(po_ref, []) if po_ref else [])
        )

        linked_rcpts = [r for r in linked_rcpts if compatible(r)]
        linked_apprs = supporting(linked_apprs)

        # Record observed process variant string
        steps_present = [
            "PO" if linked_pos else "NO_PO",
            "RECEIPT" if linked_rcpts else "NO_RECEIPT",
            "INVOICE" if (linked_invs or not payments) else "NO_INVOICE",
            "APPROVAL" if linked_apprs else "NO_APPROVAL",
            "PAYMENT" if payments else "NO_PAYMENT",
        ]
        variant = " -> ".join(steps_present)
        variant_counts[variant] += 1

        # 1. Missing independent delivery / service acceptance when receipts file was provided
        item_type = str(first_supplied(linked_invs[0] if linked_invs else {}, "item_type", "category")
                        or first_supplied(row, "item_type", "category") or "").strip().lower()
        is_service = item_type in {"service", "saas", "retainer", "advisory", "utility"}
        assigned = normalize_actor(str(row.get("assigned_by") or ""))
        service_actor = normalize_actor(str(row.get("service_accepted_by") or ""))
        # Use explicit mapped actors and dated evidence. An exception label alone proves no review.
        acceptance_records = []
        exceptions = []
        for entry in linked_rcpts:
            if entry.get("invoice_id") and inv_ref and entry["invoice_id"] != inv_ref:
                continue
            actor = normalize_actor(str(first_supplied(entry, "accepted_by", "service_accepted_by") or ""))
            acceptance = str(entry.get("accepted", "")).strip().lower()
            if acceptance and acceptance != "true":
                continue
            if entry.get("exception_due"):
                due = parse_optional_date(entry["exception_due"], field_name="exception_due")
                reviewed = parse_optional_date(entry.get("reviewed_on"), field_name="reviewed_on")
                reviewer = normalize_actor(str(entry.get("reviewed_by") or ""))
                if (due and reviewed and reviewed <= due and reviewer and assigned and reviewer != assigned
                        and str(entry.get("exception_allowed")).lower() == "true" and entry.get("review_reference")):
                    exceptions.append(entry)
            elif (not assigned or (actor and actor != assigned)) and (
                    actor or acceptance == "true" or (not is_service and str(entry.get("grn_id") or "").strip())):
                acceptance_records.append(entry)
        if has_rcpt_table and not (acceptance_records or exceptions):
            if is_service and service_actor and service_actor != assigned and not linked_rcpts:
                chains_with_independent_receipt += 1
            else:
                seq += 1
                include_exposure = exposure_key not in counted_exposure_keys
                counted_exposure_keys.add(exposure_key)
                findings.append({
                    "id": f"PG-{seq:03d}",
                    "kind": "process_gap_missing_independent_receipt",
                    "gap_type": "no_independent_evidence_of_operation",
                    "process_name": "purchase_to_pay",
                    "severity": "medium",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "excess_amount": fmt_report_amount(abs(amt), cur) if include_exposure else None,
                    "currency": cur if include_exposure else None,
                    "exposure_deduplicated": not include_exposure,
                    "calculation": (
                        f"Transaction '{pay_id or inv_ref}' ({fmt_report_amount(abs(amt), cur)}) lacks independent "
                        f"{'service acceptance' if is_service else 'goods receipt (GRN)'} in supplied receipts."
                    ),
                    "citations": [make_citation(row, f"amount={amt}, po={po_ref or 'none'}"),
                                  *(make_citation(r, "Check acceptance or exception evidence") for r in linked_rcpts
                                    if r.get("entity_id") == row.get("entity_id") and r.get("invoice_id") == inv_ref)],
                    "alternative_explanations": [
                        "Service/SaaS delivery confirmed via email/ticket outside the GRN table, or goods in transit."
                    ],
                    "recommended_control": "Require dated independent service/delivery sign-off before releasing payment.",
                })
        elif acceptance_records or exceptions:
            chains_with_independent_receipt += 1
            if exceptions and not acceptance_records:
                reviewed_exceptions += 1
                lookalikes_filtered.append({
                    "kind": "compensating_control_recorded", "record_id": pay_id or inv_ref,
                    "reason": "Timely review under the supplied exception route.",
                    "citations": [make_citation(r, "Documented exception review") for r in exceptions],
                })

        # 2. Approval evidence describes the applicable policy and the supplied log's coverage.
        policy_rows = policy_by_payment.get(pay_id, []) if payments and pay_id else []
        policy = policy_rows[0] if len(policy_rows) == 1 else {}
        if not compatible(policy) or (policy.get("period") and row.get("period") and policy["period"] != row["period"]) or not policy.get("_source_file") or not policy.get("_source_row"):
            policy = {}
        approval_required = policy.get("policy_status") == "pre_payment_required"
        approval_complete = has_appr_table and str(policy.get("approval_records_complete")).lower() == "true"
        payment_key = hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()
        # Match exceptions against the actual approval evidence when it has been supplied.
        if has_appr_table:
            if not linked_apprs:
                # Check if a documented small-team compensating control covers this process
                comp = comp_map.get("purchase_to_pay") or comp_map.get("vendor_payments")
                if comp and str(comp.get("verified") or "").lower() in {"true", "1", "yes", "y"}:
                    lookalikes_filtered.append({
                        "kind": "compensating_control_recorded",
                        "record_id": pay_id or inv_ref,
                        "control": comp.get("control_description") or comp.get("compensating_control"),
                        "reason": "Formal per-transaction approval absent, but verified small-team compensating control is documented.",
                    })
                elif thresh is None or abs(amt) >= thresh:
                    seq += 1
                    confirmed_bypass = approval_required and approval_complete
                    gap_kind = "evidence_incomplete"
                    if confirmed_bypass:
                        gap_kind = "policy_not_followed"
                    elif policy.get("policy_status") == "no_policy_confirmed":
                        gap_kind = "control_never_existed"
                    include_exposure = confirmed_bypass and exposure_key not in counted_exposure_keys
                    if include_exposure:
                        counted_exposure_keys.add(exposure_key)
                    citations = [make_citation(row, f"payment={pay_id}, amount={amt}")]
                    if policy:
                        citations.append(make_citation(policy, "Applicable approval policy and evidence coverage"))
                    findings.append({
                        "id": f"PG-{seq:03d}",
                        "kind": "process_gap_unapproved_disbursement",
                        "payment_key": payment_key,
                        "gap_type": gap_kind,
                        "process_name": "purchase_to_pay",
                        "severity": "high" if confirmed_bypass else "medium",
                        "status": "verified_discrepancy" if confirmed_bypass else (
                            "insufficient_evidence" if gap_kind == "evidence_incomplete" else "unexplained_anomaly"
                        ),
                        "evidence_confidence": "high" if confirmed_bypass else "medium",
                        "excess_amount": fmt_report_amount(abs(amt), cur) if include_exposure else None,
                        "currency": cur if include_exposure else None,
                        "exposure_deduplicated": confirmed_bypass and not include_exposure,
                        "calculation": (
                            f"No approval for disbursement '{pay_id or inv_ref}' was located in the supplied records."
                            + (" Confirm the applicable policy and the approval export's coverage." if gap_kind == "evidence_incomplete" else "")
                        ),
                        "citations": citations,
                        "alternative_explanations": ["Founder verbal/email approval or pre-approved standing contract."],
                        "missing_evidence": [f"For {pay_id or inv_ref}, obtain the applicable approval policy and the complete approval trail."]
                        if gap_kind == "evidence_incomplete" else [],
                        "recommended_control": "Record owner/approver sign-off or periodic independent bank review.",
                    })
            else:
                if len(linked_apprs) != 1 or any(
                    str(entry.get(field, "")).strip().casefold() not in {"", "true", "approved"}
                    for entry in linked_apprs for field in ("approval_status", "approved")
                ):
                    coverage_limitations.append({
                        "kind": "evidence_incomplete",
                        "detail": f"Confirm the operative approval and any rejection or amendment for {pay_id or inv_ref}.",
                        "citations": [make_citation(entry) for entry in linked_apprs],
                    })
                    continue
                appr = linked_apprs[0]
                approver = normalize_actor(str(first_supplied(appr, "approved_by", "approver", "actor") or ""))
                appr_date = parse_optional_date(first_supplied(appr, "approved_date", "date"), field_name="approved_date")
                if pay_actor and approver and pay_actor == approver:
                    comp = comp_map.get("purchase_to_pay") or comp_map.get("sod_override")
                    if comp and str(comp.get("verified") or "").lower() in {"true", "1", "yes", "y"}:
                        lookalikes_filtered.append({
                            "kind": "compensating_control_recorded",
                            "record_id": pay_id or inv_ref,
                            "actor": approver,
                            "reason": "Single-actor approval/release covered by documented founder compensating control.",
                        })
                    else:
                        seq += 1
                        include_exposure = exposure_key not in counted_exposure_keys
                        counted_exposure_keys.add(exposure_key)
                        findings.append({
                            "id": f"PG-{seq:03d}",
                            "kind": "process_gap_same_actor_approval_release",
                            "gap_type": "no_independent_evidence_of_operation",
                            "process_name": "purchase_to_pay",
                            "severity": "high",
                            "status": "corroborated_suspicion",
                            "evidence_confidence": "high",
                            "excess_amount": fmt_report_amount(abs(amt), cur) if include_exposure else None,
                            "currency": cur if include_exposure else None,
                            "exposure_deduplicated": not include_exposure,
                            "calculation": f"Actor '{approver}' both approved and released payment '{pay_id or inv_ref}' ({fmt_report_amount(abs(amt), cur)}).",
                            "citations": [make_citation(row, f"released_by={pay_actor}"), make_citation(appr, f"approved_by={approver}")],
                            "alternative_explanations": ["Small-team dual role with independent founder bank-statement review."],
                            "recommended_control": "Separate payment release from invoice approval or add weekly founder bank sign-off.",
                        })
                if pay_date and appr_date and appr_date > pay_date:
                    seq += 1
                    confirmed_bypass = approval_required and approval_complete and len(linked_apprs) == 1
                    include_exposure = confirmed_bypass and exposure_key not in counted_exposure_keys
                    if include_exposure:
                        counted_exposure_keys.add(exposure_key)
                    citations = [make_citation(row, f"pay_date={pay_date}"), make_citation(appr, f"approved_date={appr_date}")]
                    if policy:
                        citations.append(make_citation(policy, "Applicable approval policy and evidence coverage"))
                    findings.append({
                        "id": f"PG-{seq:03d}",
                        "kind": "process_gap_post_payment_approval",
                        "gap_type": "policy_not_followed" if confirmed_bypass else "no_independent_evidence_of_operation",
                        "process_name": "purchase_to_pay",
                        "severity": "medium",
                        "status": "verified_discrepancy" if confirmed_bypass else "unexplained_anomaly",
                        "evidence_confidence": "high",
                        "excess_amount": fmt_report_amount(abs(amt), cur) if include_exposure else None,
                        "currency": cur if include_exposure else None,
                        "exposure_deduplicated": confirmed_bypass and not include_exposure,
                        "calculation": f"Approval date {appr_date.isoformat()} occurred after payment date {pay_date.isoformat()} for '{pay_id or inv_ref}'.",
                        "citations": citations,
                        "alternative_explanations": ["Emergency payment ratified after release or delayed log timestamp."],
                        "missing_evidence": [f"For {pay_id or inv_ref}, confirm the rule in effect and check the full approval history."]
                        if not confirmed_bypass else [],
                        "recommended_control": "Require pre-payment approval capture in accounting/bank workflow.",
                    })
                elif not approver or not appr_date or not pay_date or appr_date == pay_date:
                    coverage_limitations.append({
                        "kind": "evidence_incomplete",
                        "detail": f"Confirm the approver and order of approval and release for {pay_id or inv_ref}.",
                        "citations": [make_citation(row), make_citation(appr)],
                    })
                elif not pay_actor or pay_actor != approver:
                    chains_with_valid_approval += 1
                    if (approval_complete and approval_required and pay_id and payment_counts[pay_id] == 1
                            and len(linked_apprs) == 1 and str(appr.get("payment_id")) == pay_id
                            and approver and appr_date and pay_date and appr_date < pay_date
                            and len({record.get("_source_file") for record in (row, policy, appr)}) == 3
                            and all(record.get("_source_file") and record.get("_source_row") for record in (row, policy, appr))):
                        corrections.append({"payment_key": payment_key, "citations": [
                            make_citation(row), make_citation(appr), make_citation(policy)]})

    return make_check_result(
        check_name="process_gaps",
        parameters={"approval_threshold": str(thresh) if thresh is not None else None, "currency": cur},
        input_summary={
            "payments": len(payments or []),
            "invoices": len(invoices or []),
            "purchase_orders": len(purchase_orders or []),
            "receipts": len(receipts or []),
            "approvals": len(approvals or []),
        },
        findings=findings,
        lookalikes_filtered=lookalikes_filtered,
        coverage_limitations=coverage_limitations,
        untrusted_text_warnings=[],
        extra={
            "process_variants": dict(sorted(variant_counts.items())),
            "approval_corrections": corrections,
            "control_coverage": {
                "assessed_chains": assessed_chains,
                "receipt_verified": chains_with_independent_receipt if has_rcpt_table else "not_assessable",
                "reviewed_exceptions": reviewed_exceptions if has_rcpt_table else "not_assessable",
                "approval_verified": chains_with_valid_approval if has_appr_table else "not_assessable",
            },
        },
    )
