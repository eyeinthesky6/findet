"""Duplicate and near-duplicate invoice/payment detection with lookalike filtering."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from finmath import (
    detect_prompt_injection_markers,
    fmt_money,
    id_similarity,
    is_credit_or_reversal,
    is_petty_cash,
    make_check_result,
    make_citation,
    normalize_id,
    parse_date,
    parse_decimal,
    record_id_of,
    resolve_currency,
    vendor_key,
)


def check_duplicates(
    records: list[dict[str, Any]],
    *,
    date_window_days: int = 14,
    amount_tolerance: Decimal = Decimal("0.00"),
    id_similarity_threshold: float = 0.80,
    exclude_cash: bool = True,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Detect exact duplicates and invoice-number variants while filtering known lookalikes."""
    warnings = detect_prompt_injection_markers(records)
    lookalikes: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    if not records:
        coverage.append({"kind": "empty_input", "detail": "No records supplied to duplicates check."})
        return make_check_result(
            check_name="duplicates",
            parameters={},
            input_summary={"total_records": 0},
            findings=[],
            lookalikes_filtered=[],
            coverage_limitations=coverage,
            untrusted_text_warnings=warnings,
        )

    parsed: list[dict[str, Any]] = []
    credits: list[dict[str, Any]] = []

    for row in records:
        amt = parse_decimal(row.get("amount"), field_name="amount")
        dt = parse_date(row.get("date"), field_name="date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        vkey = vendor_key(row)
        inv_no = str(row.get("invoice_no") or row.get("invoice_ref") or "").strip()
        memo = str(row.get("memo") or "").strip()
        rtype = str(row.get("record_type") or "").strip()
        vname = str(row.get("vendor_name") or "").strip()

        item = {
            "row": row,
            "id": record_id_of(row),
            "vendor_key": vkey,
            "vendor_name": vname,
            "invoice_no": inv_no,
            "norm_inv": normalize_id(inv_no),
            "po_id": normalize_id(row.get("po_id") or ""),
            "date": dt,
            "amount": amt,
            "currency": cur,
            "memo": memo,
            "record_type": rtype,
        }

        if exclude_cash and is_petty_cash(vname, memo, rtype):
            lookalikes.append(
                {
                    "kind": "petty_cash_excluded",
                    "record_id": item["id"],
                    "vendor": vname or vkey,
                    "amount": fmt_money(amt),
                    "currency": cur,
                    "date": dt.isoformat(),
                    "reason": "Cash/imprest transaction excluded from identical-entry duplicate check.",
                    "citations": [make_citation(row, "petty cash excluded")],
                }
            )
            continue

        if amt == Decimal("0"):
            lookalikes.append(
                {
                    "kind": "zero_amount_entry_excluded",
                    "record_id": item["id"],
                    "vendor": vname or vkey,
                    "amount": fmt_money(amt),
                    "currency": cur,
                    "date": dt.isoformat(),
                    "reason": "Zero-value accounting line excluded from duplicate charge detection.",
                    "citations": [make_citation(row, "zero amount excluded")],
                }
            )
            continue

        if is_credit_or_reversal(row, amt):
            credits.append(item)
        else:
            parsed.append(item)

    # Neutralize reversed duplicates when a matching credit note exists.
    cancelled_indices: set[int] = set()
    used_credit_indices: set[int] = set()
    for c_idx, cred in enumerate(credits):
        abs_c = abs(cred["amount"])
        cred_ref = normalize_id(cred["row"].get("invoice_ref") or cred["invoice_no"])
        candidates: list[int] = []
        for p_idx, pos in enumerate(parsed):
            if p_idx in cancelled_indices:
                continue
            if pos["vendor_key"] != cred["vendor_key"] or pos["currency"] != cred["currency"]:
                continue
            if abs(pos["amount"] - abs_c) > amount_tolerance:
                continue
            if pos["date"] > cred["date"] and (pos["date"] - cred["date"]).days > date_window_days:
                continue
            # Prefer matching invoice_no/reference or identical amount group with >=2 positives
            candidates.append(p_idx)

        if not candidates:
            continue
        # Only cancel an entry if there are >=2 positive counterparts or direct ref match
        same_ref = [i for i in candidates if parsed[i]["norm_inv"] and parsed[i]["norm_inv"] in cred_ref]
        target_pool = same_ref if same_ref else candidates
        if len(candidates) >= 2 or same_ref:
            chosen_idx = target_pool[-1]
            cancelled_indices.add(chosen_idx)
            used_credit_indices.add(c_idx)
            lookalikes.append(
                {
                    "kind": "credit_note_reversal",
                    "vendor": cred["vendor_name"] or cred["vendor_key"],
                    "currency": cred["currency"],
                    "amount": fmt_money(abs_c),
                    "cancelled_record_id": parsed[chosen_idx]["id"],
                    "credit_note_id": cred["id"],
                    "reason": "Duplicate or erroneous entry offset by a recorded credit note / reversal.",
                    "citations": [
                        make_citation(parsed[chosen_idx]["row"], "reversed entry"),
                        make_citation(cred["row"], "credit note offset"),
                    ],
                }
            )

    active = [item for idx, item in enumerate(parsed) if idx not in cancelled_indices]

    # Detect recurring periodic charges (>=3 occurrences at ~weekly/monthly/quarterly cadence, distinct IDs).
    recurring_indices: set[int] = set()
    by_vendor_amt: dict[tuple[str, str, Decimal], list[int]] = defaultdict(list)
    for idx, item in enumerate(active):
        by_vendor_amt[(item["vendor_key"], item["currency"], item["amount"])].append(idx)

    for (vkey, cur, amt), idxs in by_vendor_amt.items():
        if len(idxs) < 3:
            continue
        ordered = sorted(idxs, key=lambda i: active[i]["date"])
        norm_ids = [active[i]["norm_inv"] for i in ordered if active[i]["norm_inv"]]
        if len(norm_ids) != len(set(norm_ids)):
            continue
        gaps = [(active[ordered[k + 1]]["date"] - active[ordered[k]]["date"]).days for k in range(len(ordered) - 1)]
        is_monthly = all(24 <= g <= 37 for g in gaps)
        is_quarterly = all(85 <= g <= 95 for g in gaps)
        is_weekly = all(6 <= g <= 8 for g in gaps)
        if is_monthly or is_quarterly or is_weekly:
            for i in ordered:
                recurring_indices.add(i)
            lookalikes.append(
                {
                    "kind": "recurring_periodic_charge",
                    "vendor": active[ordered[0]]["vendor_name"] or vkey,
                    "currency": cur,
                    "amount": fmt_money(amt),
                    "count": len(ordered),
                    "cadence": "monthly" if is_monthly else ("quarterly" if is_quarterly else "weekly"),
                    "reason": "Identical amounts recur at regular calendar intervals with distinct sequential invoice IDs.",
                    "citations": [make_citation(active[i]["row"]) for i in ordered],
                }
            )

    # 1. Exact duplicate detection (same vendor, currency, amount, and normalized invoice_no; or blank invoice_no + same date).
    consumed: set[int] = set(recurring_indices)
    exact_groups: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for idx, item in enumerate(active):
        if idx in consumed:
            continue
        if item["norm_inv"]:
            key = ("INV", item["vendor_key"], item["currency"], item["norm_inv"], item["amount"])
        else:
            key = ("NOINV", item["vendor_key"], item["currency"], item["date"].isoformat(), item["amount"])
        exact_groups[key].append(idx)

    finding_seq = 0
    for key, idxs in sorted(exact_groups.items(), key=lambda kv: (active[kv[1][0]]["date"], active[kv[1][0]]["id"])):
        if len(idxs) < 2:
            continue
        ordered = sorted(idxs, key=lambda i: (active[i]["date"], active[i]["id"]))
        for i in ordered:
            consumed.add(i)
        first = active[ordered[0]]
        total_amt = sum((active[i]["amount"] for i in ordered), Decimal("0"))
        excess_amt = total_amt - first["amount"]
        finding_seq += 1
        findings.append(
            {
                "id": f"DUP-{finding_seq:03d}",
                "kind": "exact_duplicate_invoice_or_payment",
                "status": "verified_discrepancy",
                "evidence_confidence": "high",
                "vendor_key": first["vendor_key"],
                "vendor_name": first["vendor_name"],
                "currency": first["currency"],
                "record_ids": [active[i]["id"] for i in ordered],
                "invoice_numbers": [active[i]["invoice_no"] for i in ordered],
                "excess_amount": fmt_money(excess_amt),
                "calculation": (
                    f"{len(ordered)} identical entries of {first['currency']} {fmt_money(first['amount'])} "
                    f"sum to {fmt_money(total_amt)}; excess over 1 genuine charge = "
                    f"{fmt_money(total_amt)} - {fmt_money(first['amount'])} = {fmt_money(excess_amt)}"
                ),
                "citations": [make_citation(active[i]["row"], f"date={active[i]['date'].isoformat()}") for i in ordered],
                "alternative_explanations": [
                    "Unrecorded reversal/credit note or separate authorized replenishment with reused reference.",
                    "Duplicate accounting export row rather than two cash disbursements (verify against bank statement).",
                ],
            }
        )

    # 2. Near-duplicate invoice variant detection within date window.
    remaining = [i for i in range(len(active)) if i not in consumed]
    by_vc: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx in remaining:
        by_vc[(active[idx]["vendor_key"], active[idx]["currency"])].append(idx)

    adj: dict[int, set[int]] = defaultdict(set)
    pair_reasons: dict[tuple[int, int], str] = {}

    for (_, _), idxs in by_vc.items():
        ordered = sorted(idxs, key=lambda i: (active[i]["date"], active[i]["id"]))
        for pos_a in range(len(ordered)):
            ia = ordered[pos_a]
            a = active[ia]
            for pos_b in range(pos_a + 1, len(ordered)):
                ib = ordered[pos_b]
                b = active[ib]
                day_gap = (b["date"] - a["date"]).days
                if day_gap > date_window_days:
                    break
                amt_diff = abs(a["amount"] - b["amount"])
                if amt_diff > amount_tolerance:
                    continue
                if a["po_id"] and b["po_id"] and a["po_id"] != b["po_id"]:
                    continue

                sim = id_similarity(a["invoice_no"], b["invoice_no"])
                norm_equal = bool(a["norm_inv"] and a["norm_inv"] == b["norm_inv"])
                close_same_amt = day_gap <= 7 and a["amount"] == b["amount"] and (not a["po_id"] or not b["po_id"])
                if norm_equal or sim >= id_similarity_threshold or close_same_amt:
                    adj[ia].add(ib)
                    adj[ib].add(ia)
                    reason_tag = (
                        ""
                        if (norm_equal or sim >= id_similarity_threshold)
                        else "same_vendor_same_amount_within_7d; "
                    )
                    pair_reasons[(ia, ib)] = (
                        f"{reason_tag}day_gap={day_gap}, amount_diff={fmt_money(amt_diff)}, id_similarity={sim:.2f}"
                    )

    visited: set[int] = set()
    for start in sorted(adj.keys()):
        if start in visited:
            continue
        comp: list[int] = []
        stack = [start]
        visited.add(start)
        while stack:
            cur_i = stack.pop()
            comp.append(cur_i)
            for nxt in sorted(adj[cur_i]):
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        if len(comp) < 2:
            continue
        comp.sort(key=lambda i: (active[i]["date"], active[i]["id"]))
        first = active[comp[0]]
        total_amt = sum((active[i]["amount"] for i in comp), Decimal("0"))
        excess_amt = total_amt - first["amount"]
        finding_seq += 1
        reasons = [
            pair_reasons[k]
            for k in sorted(pair_reasons.keys())
            if k[0] in comp and k[1] in comp
        ]
        findings.append(
            {
                "id": f"DUP-{finding_seq:03d}",
                "kind": "near_duplicate_invoice_variant",
                "status": "corroborated_suspicion",
                "evidence_confidence": "medium",
                "vendor_key": first["vendor_key"],
                "vendor_name": first["vendor_name"],
                "currency": first["currency"],
                "record_ids": [active[i]["id"] for i in comp],
                "invoice_numbers": [active[i]["invoice_no"] for i in comp],
                "excess_amount": fmt_money(excess_amt),
                "match_signals": reasons,
                "calculation": (
                    f"{len(comp)} near-duplicate entries within {date_window_days} days sum to "
                    f"{first['currency']} {fmt_money(total_amt)}; potential excess over 1 charge = {fmt_money(excess_amt)}"
                ),
                "citations": [
                    make_citation(active[i]["row"], f"inv={active[i]['invoice_no']} date={active[i]['date'].isoformat()}")
                    for i in comp
                ],
                "alternative_explanations": [
                    "Split shipment or back-to-back orders of identical value (check distinct POs and Goods Receipts).",
                    "Re-issued invoice suffix variant where the original was cancelled outside the extracted period.",
                    "Multi-period batch settlement of fixed recurring contract invoices paid on the same date.",
                ],
            }
        )

    return make_check_result(
        check_name="duplicates",
        parameters={
            "date_window_days": date_window_days,
            "amount_tolerance": fmt_money(amount_tolerance),
            "id_similarity_threshold": id_similarity_threshold,
            "exclude_cash": exclude_cash,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "total_records": len(records),
            "active_positive_records": len(active),
            "credit_notes_seen": len(credits),
            "credit_notes_applied": len(used_credit_indices),
            "petty_cash_excluded": sum(1 for l in lookalikes if l["kind"] == "petty_cash_excluded"),
            "recurring_series_filtered": sum(1 for l in lookalikes if l["kind"] == "recurring_periodic_charge"),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
