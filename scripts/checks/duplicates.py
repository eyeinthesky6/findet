"""Duplicate and near-duplicate invoice/payment detection with lookalike filtering."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from checks.spend_channels import is_petty_cash_row
from finmath import (
    detect_prompt_injection_markers,
    fmt_report_amount,
    id_similarity,
    is_credit_or_reversal,
    make_check_result,
    make_citation,
    normalize_id,
    parse_date,
    parse_decimal,
    record_id_of,
    resolve_currency,
    split_export_copies,
    vendor_key,
)


_SEQ_TAIL_RE = re.compile(r"^(.*?)(\d+)$")


def _unreferenced_duplicate(group: list[dict[str, Any]], sequence: int) -> dict[str, Any]:
    first = group[0]
    return {
        "id": f"DUP-{sequence:03d}",
        "kind": "possible_duplicate_without_invoice_reference",
        "status": "unexplained_anomaly",
        "evidence_confidence": "low",
        "vendor_key": first["vendor_key"],
        "vendor_name": first["vendor_name"],
        "currency": first["currency"],
        "record_ids": [item["id"] for item in group],
        "calculation": "Entries have similar amounts for the same vendor. At least one invoice reference is missing.",
        "citations": [make_citation(item["row"], f"date={item['date'].isoformat()}") for item in group],
        "alternative_explanations": ["Separate authorized charges or repeated rows in the export."],
        "missing_evidence": ["Provide the underlying invoice references and corresponding bank clearing records."],
    }


def _document_number(ref: str) -> tuple[str, int, tuple[int, int] | None] | None:
    """Split a bill number into its letters, its running number and the year it names. 'SPP/26-27/0375' is SPP, 375, 26-27."""
    text = str(ref or "").upper()
    letters = "".join(re.findall(r"[A-Z]+", text))
    numbers = re.findall(r"\d+", text)
    year = None
    for i in range(len(numbers)):
        pair = numbers[i:i + 2]
        if len(numbers) > 2 and len(pair) == 2 and len(pair[0]) in {2, 4} and len(pair[1]) in {2, 4} and int(pair[0][-2:]) >= 15:
            start, end = int(pair[0][-2:]), int(pair[1][-2:])
            if end == start + 1 and all(len(part) == 2 or part.startswith("20") for part in pair):
                year = (start, end)
                del numbers[i:i + 2]
                break
        if len(numbers) > 1 and len(numbers[i]) == 4:
            start, end = int(numbers[i][:2]), int(numbers[i][2:])
            single = 2015 <= int(numbers[i]) <= 2099
            if single or start >= 15 and end == start + 1 and len(numbers) == 2:
                year = (end, end) if single else (start, end)
                del numbers[i]
                break
    return (letters, int(numbers[0]), year) if len(numbers) == 1 else None


def compare_document_numbers(ref_a: str, ref_b: str) -> str:
    """'same' or 'different' when two references read as one number series written in two styles, or blank when that is unclear."""
    a, b = _document_number(ref_a), _document_number(ref_b)
    if a is None or b is None or normalize_id(ref_a) == normalize_id(ref_b):
        return ""
    if a[0] != b[0] and (a[0] and b[0] or min(a[1], b[1]) < 100):
        return ""
    if a[2] and b[2] and a[2] != b[2]:
        (start_a, end_a), (start_b, end_b) = a[2], b[2]
        both_fiscal = start_a != end_a and start_b != end_b
        if both_fiscal or end_a < start_b or end_b < start_a:
            return "different"
    return "same" if a[1] == b[1] else "different"


def _two_number_styles(ref_a: str, ref_b: str) -> bool:
    """The year or the zeros in front are written in one reference and not in the other."""
    def shape(ref: str) -> str:
        return re.sub(r"[A-Z]+", "A", re.sub(r"\d+", "9", re.sub(r"[^A-Z0-9]+", "-", str(ref).upper())))

    return shape(ref_a) != shape(ref_b)


def _are_strictly_sequential_ids(inv_a: str, inv_b: str) -> bool:
    """Return True when two IDs share the same prefix and differ only by sequential integer tail (e.g. INV-001 vs INV-002)."""
    ma = _SEQ_TAIL_RE.match(inv_a.strip())
    mb = _SEQ_TAIL_RE.match(inv_b.strip())
    if not ma or not mb:
        return False
    pa, na = ma.group(1), ma.group(2)
    pb, nb = mb.group(1), mb.group(2)
    if pa.upper() != pb.upper():
        return False
    if na == nb:
        return False
    return abs(int(na) - int(nb)) == 1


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

    unique_records, copies = split_export_copies(records, "record_id", "invoice_id", "payment_id")
    lookalikes.extend({
        "kind": "repeated_duplicate_input_export_row",
        "record_id": record_id_of(copy),
        "reason": "The same stable ID and fields appear more than once. The identical export row is counted once.",
        "citations": [make_citation(first, "first row"), make_citation(copy, "repeated row")],
    } for first, copy in copies)

    for row in unique_records:
        amt = parse_decimal(row.get("amount"), field_name="amount")
        dt = parse_date(row.get("date"), field_name="date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        vkey = vendor_key(row)
        inv_no = str(row.get("invoice_no") or row.get("invoice_number") or row.get("invoice_ref") or "").strip()
        memo = str(row.get("memo") or "").strip()
        rtype = str(row.get("record_type") or "").strip()
        vname = str(row.get("vendor_name") or "").strip()

        item: dict[str, Any] = {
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

        if exclude_cash and is_petty_cash_row(row):
            lookalikes.append(
                {
                    "kind": "petty_cash_excluded",
                    "record_id": item["id"],
                    "vendor": vname or vkey,
                    "amount": fmt_report_amount(amt, cur),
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
                    "amount": fmt_report_amount(amt, cur),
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
    parsed_by_vc: dict[tuple[str, str], list[int]] = defaultdict(list)
    for p_idx, pos in enumerate(parsed):
        parsed_by_vc[(pos["vendor_key"], pos["currency"])].append(p_idx)

    # Deterministically order credit notes so explicit invoice reference matches evaluate
    # before unreferenced credits, with stable date and ID tie-breaking.
    def _credit_eval_key(c: dict[str, Any]) -> tuple[int, date, str]:
        c_ref = normalize_id(c["row"].get("invoice_ref") or "")
        if not c_ref:
            c_ref = normalize_id(c["invoice_no"])
        has_exact_ref = bool(
            c_ref
            and any(
                parsed[p_idx]["norm_inv"] == c_ref
                for p_idx in parsed_by_vc.get((c["vendor_key"], c["currency"]), [])
                if parsed[p_idx]["norm_inv"]
            )
        )
        tier = 0 if has_exact_ref else (1 if c["row"].get("invoice_ref") else 2)
        return (tier, c["date"], c["id"])

    credits.sort(key=_credit_eval_key)

    cancelled_indices: set[int] = set()
    used_credit_indices: set[int] = set()
    for c_idx, cred in enumerate(credits):
        abs_c = abs(cred["amount"])
        cred_ref = normalize_id(cred["row"].get("invoice_ref") or cred["invoice_no"])
        candidates: list[int] = []
        for p_idx in parsed_by_vc.get((cred["vendor_key"], cred["currency"]), []):
            if p_idx in cancelled_indices:
                continue
            pos = parsed[p_idx]
            if abs(pos["amount"] - abs_c) > amount_tolerance:
                continue
            if pos["date"] > cred["date"] and (pos["date"] - cred["date"]).days > date_window_days:
                continue
            candidates.append(p_idx)

        if not candidates:
            continue
        # Only cancel an entry if there are >=2 positive counterparts or exact normalized invoice reference match
        same_ref = [i for i in candidates if cred_ref and parsed[i]["norm_inv"] and parsed[i]["norm_inv"] == cred_ref]
        if str(cred["row"].get("invoice_ref") or "").strip() and not same_ref:
            continue
        target_pool = same_ref if same_ref else candidates
        if len(candidates) >= 2 or same_ref:
            chosen_idx = min(
                target_pool,
                key=lambda i: (
                    abs((cred["date"] - parsed[i]["date"]).days),
                    0 if parsed[i]["date"] <= cred["date"] else 1,
                    parsed[i]["date"],
                    parsed[i]["id"],
                    parsed[i]["norm_inv"],
                    i,
                ),
            )
            cancelled_indices.add(chosen_idx)
            used_credit_indices.add(c_idx)
            lookalikes.append(
                {
                    "kind": "credit_note_reversal",
                    "vendor": cred["vendor_name"] or cred["vendor_key"],
                    "currency": cred["currency"],
                    "amount": fmt_report_amount(abs_c, cred['currency']),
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
        non_empty_invs = [active[i]["norm_inv"] for i in ordered if active[i]["norm_inv"]]
        if non_empty_invs:
            if len(non_empty_invs) != len(ordered) or len(non_empty_invs) != len(set(non_empty_invs)):
                continue
        else:
            rec_ids = [active[i]["id"] for i in ordered if active[i]["id"]]
            if len(rec_ids) != len(ordered) or len(rec_ids) != len(set(rec_ids)):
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
                    "amount": fmt_report_amount(amt, cur),
                    "count": len(ordered),
                    "cadence": "monthly" if is_monthly else ("quarterly" if is_quarterly else "weekly"),
                    "reason": "Identical amounts recur at regular calendar intervals with distinct sequential invoice IDs.",
                    "citations": [make_citation(active[i]["row"]) for i in ordered],
                }
            )

    # 1. Exact invoice references and same-day lookalikes without an invoice reference.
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
    for _key, idxs in sorted(exact_groups.items(), key=lambda kv: (active[kv[1][0]]["date"], active[kv[1][0]]["id"])):
        if len(idxs) < 2:
            continue
        ordered = sorted(idxs, key=lambda i: (active[i]["date"], active[i]["id"]))
        for i in ordered:
            consumed.add(i)
        first = active[ordered[0]]
        finding_seq += 1
        if not first["norm_inv"]:
            findings.append(_unreferenced_duplicate([active[i] for i in ordered], finding_seq))
            continue
        total_amt = sum((active[i]["amount"] for i in ordered), Decimal("0"))
        excess_amt = total_amt - first["amount"]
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
                "excess_amount": fmt_report_amount(excess_amt, first['currency']),
                "calculation": (
                    f"{len(ordered)} identical entries of {first['currency']} {fmt_report_amount(first['amount'], first['currency'])} "
                    f"sum to {fmt_report_amount(total_amt, first['currency'])}; excess over 1 genuine charge = "
                    f"{fmt_report_amount(total_amt, first['currency'])} - {fmt_report_amount(first['amount'], first['currency'])} = {fmt_report_amount(excess_amt, first['currency'])}"
                ),
                "citations": [make_citation(active[i]["row"], f"date={active[i]['date'].isoformat()}") for i in ordered],
                "alternative_explanations": [
                    "Unrecorded reversal/credit note or separate authorized replenishment with reused reference.",
                    "Duplicate accounting export row rather than two cash disbursements (verify against bank statement).",
                ],
            }
        )

    # One bill entered under two number styles. The number itself agrees, so a wider window is safe.
    same_bill: dict[tuple[str, str, Decimal], list[int]] = defaultdict(list)
    for idx, item in enumerate(active):
        if idx not in consumed and item["norm_inv"]:
            same_bill[(item["vendor_key"], item["currency"], item["amount"])].append(idx)
    for idxs in same_bill.values():
        waiting = sorted(idxs, key=lambda i: (active[i]["date"], active[i]["id"]))
        while waiting:
            first_idx = waiting.pop(0)
            a = active[first_idx]
            group = [first_idx] + [
                i for i in waiting
                if (active[i]["date"] - a["date"]).days <= max(date_window_days, 90)
                and compare_document_numbers(a["invoice_no"], active[i]["invoice_no"]) == "same"
                and not (a["po_id"] and active[i]["po_id"] and a["po_id"] != active[i]["po_id"])
            ]
            if len(group) < 2:
                continue
            waiting = [i for i in waiting if i not in group]
            consumed.update(group)
            finding_seq += 1
            excess_amt = a["amount"] * (len(group) - 1)
            refs = " and ".join(active[i]["invoice_no"] for i in group)
            findings.append({
                "id": f"DUP-{finding_seq:03d}",
                "kind": "near_duplicate_invoice_variant",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high",
                "vendor_key": a["vendor_key"],
                "vendor_name": a["vendor_name"],
                "currency": a["currency"],
                "record_ids": [active[i]["id"] for i in group],
                "invoice_numbers": [active[i]["invoice_no"] for i in group],
                "excess_amount": fmt_report_amount(excess_amt, a["currency"]),
                "match_signals": ["same supplier, amount and running number in two number styles"],
                "calculation": (
                    f"{refs} look like one bill number written in different styles. The supplier and the amount of {a['currency']} "
                    f"{fmt_report_amount(a['amount'], a['currency'])} are the same, so {fmt_report_amount(excess_amt, a['currency'])} may be entered twice. "
                    "Compare the original bills and the bank payments."
                ),
                "citations": [make_citation(active[i]["row"], f"inv={active[i]['invoice_no']} date={active[i]['date'].isoformat()}") for i in group],
                "alternative_explanations": [
                    "The supplier changed its number style or restarted its numbers, or an order number was typed where the bill number belongs.",
                ],
            })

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
                sequential_diff_dates = day_gap > 0 and _are_strictly_sequential_ids(a["invoice_no"], b["invoice_no"])
                if _two_number_styles(a["invoice_no"], b["invoice_no"]) and compare_document_numbers(a["invoice_no"], b["invoice_no"]) == "different":
                    continue  # Two running numbers are two bills, however each one is written.
                close_same_amt = (
                    day_gap <= 7
                    and a["amount"] == b["amount"]
                    and (not a["po_id"] or not b["po_id"])
                    and not sequential_diff_dates
                )
                sim_match = sim >= id_similarity_threshold and not sequential_diff_dates
                if norm_equal or sim_match or close_same_amt:
                    adj[ia].add(ib)
                    adj[ib].add(ia)
                    reason_tag = "" if (norm_equal or sim_match) else "same_vendor_same_amount_within_7d; "
                    pair_key = (ia, ib) if ia < ib else (ib, ia)
                    pair_reasons[pair_key] = (
                        f"{reason_tag}day_gap={day_gap}, amount_diff={fmt_report_amount(amt_diff, a['currency'])}, id_similarity={sim:.2f}"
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

        # Bound component diameter by date_window_days so transitive chains don't span months.
        sub_comps: list[list[int]] = []
        cur_group: list[int] = [comp[0]]
        for nxt_idx in comp[1:]:
            if (active[nxt_idx]["date"] - active[cur_group[0]]["date"]).days <= date_window_days:
                cur_group.append(nxt_idx)
            else:
                if len(cur_group) >= 2:
                    sub_comps.append(cur_group)
                cur_group = [nxt_idx]
        if len(cur_group) >= 2:
            sub_comps.append(cur_group)

        for sub in sub_comps:
            sub_set = set(sub)
            reasons = [
                pair_reasons[k]
                for k in sorted(pair_reasons.keys())
                if k[0] in sub_set and k[1] in sub_set
            ]
            if not reasons:
                continue
            finding_seq += 1
            if any(not active[i]["norm_inv"] for i in sub):
                findings.append(_unreferenced_duplicate([active[i] for i in sub], finding_seq))
                continue
            first = active[sub[0]]
            total_amt = sum((active[i]["amount"] for i in sub), Decimal("0"))
            excess_amt = total_amt - first["amount"]
            findings.append(
                {
                    "id": f"DUP-{finding_seq:03d}",
                    "kind": "near_duplicate_invoice_variant",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "medium",
                    "vendor_key": first["vendor_key"],
                    "vendor_name": first["vendor_name"],
                    "currency": first["currency"],
                    "record_ids": [active[i]["id"] for i in sub],
                    "invoice_numbers": [active[i]["invoice_no"] for i in sub],
                    "excess_amount": fmt_report_amount(excess_amt, first['currency']),
                    "match_signals": reasons,
                    "calculation": (
                        f"{len(sub)} near-duplicate entries within {date_window_days} days sum to "
                        f"{first['currency']} {fmt_report_amount(total_amt, first['currency'])}; potential excess over 1 charge = {fmt_report_amount(excess_amt, first['currency'])}"
                    ),
                    "citations": [
                        make_citation(active[i]["row"], f"inv={active[i]['invoice_no']} date={active[i]['date'].isoformat()}")
                        for i in sub
                    ],
                    "alternative_explanations": [
                        "Split shipment or back-to-back orders of identical value (check distinct POs and Goods Receipts).",
                        "Re-issued invoice suffix variant where the original was cancelled outside the extracted period.",
                        "Multi-period batch settlement of fixed recurring contract invoices paid on the same date.",
                    ],
                }
            )

    # 3. Cross-vendor identical invoice detection (same normalized invoice_no >=5 chars w/ digit & exact amount across >=2 vendors).
    xv_window = max(date_window_days, 90)
    xv_groups: dict[tuple[str, str, Decimal], list[int]] = defaultdict(list)
    for idx, item in enumerate(active):
        if idx in recurring_indices:
            continue
        inv_tok = item["norm_inv"]
        if len(inv_tok) < 5 or not any(ch.isdigit() for ch in inv_tok):
            continue
        if item["amount"] <= Decimal("0"):
            continue
        xv_groups[(item["currency"], inv_tok, item["amount"])].append(idx)

    for (cur, _inv_tok, amt), idxs in sorted(xv_groups.items(), key=lambda kv: (active[kv[1][0]]["date"], kv[0][1])):
        if len(idxs) < 2:
            continue
        ordered = sorted(idxs, key=lambda i: (active[i]["date"], active[i]["id"]))
        # Cluster temporally within xv_window days so recycled years-apart numbers stay ignored
        cur_cluster = [ordered[0]]
        clusters: list[list[int]] = []
        for ni in ordered[1:]:
            if (active[ni]["date"] - active[cur_cluster[0]]["date"]).days <= xv_window:
                cur_cluster.append(ni)
            else:
                if len(cur_cluster) >= 2:
                    clusters.append(cur_cluster)
                cur_cluster = [ni]
        if len(cur_cluster) >= 2:
            clusters.append(cur_cluster)

        for cl in clusters:
            distinct_vkeys = list(dict.fromkeys(active[i]["vendor_key"] for i in cl))
            if len(distinct_vkeys) < 2:
                continue
            by_vkey: dict[str, int] = {}
            for i in cl:
                vk = active[i]["vendor_key"]
                if vk not in by_vkey:
                    by_vkey[vk] = i
            rep_cl = list(by_vkey.values())
            first = active[rep_cl[0]]
            total_amt = sum((active[i]["amount"] for i in rep_cl), Decimal("0"))
            excess_amt = total_amt - first["amount"]
            finding_seq += 1
            findings.append(
                {
                    "id": f"DUP-{finding_seq:03d}",
                    "kind": "cross_vendor_duplicate_invoice",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "vendor_ids": distinct_vkeys,
                    "vendor_names": list(dict.fromkeys(active[i]["vendor_name"] or active[i]["vendor_key"] for i in rep_cl)),
                    "currency": cur,
                    "record_ids": [active[i]["id"] for i in rep_cl],
                    "invoice_numbers": [active[i]["invoice_no"] for i in rep_cl],
                    "excess_amount": fmt_report_amount(excess_amt, cur),
                    "calculation": (
                        f"Identical normalized invoice reference '{first['invoice_no']}' for {cur} {fmt_report_amount(amt, cur)} "
                        f"appears across {len(distinct_vkeys)} distinct vendor profiles ({', '.join(distinct_vkeys)}) within {xv_window} days; "
                        f"excess over 1 unique bill = {fmt_report_amount(excess_amt, cur)}."
                    ),
                    "citations": [
                        make_citation(active[i]["row"], f"vendor={active[i]['vendor_key']} inv={active[i]['invoice_no']}")
                        for i in rep_cl
                    ],
                    "alternative_explanations": [
                        "Same supplier registered twice in vendor master (e.g., legal vs trade name) receiving double payment.",
                        "Independent vendors using coincidentally identical standard numeric sequences for an identical contractual fee (verify PO/GSTIN).",
                    ],
                }
            )

    return make_check_result(
        check_name="duplicates",
        parameters={
            "date_window_days": date_window_days,
            "amount_tolerance": fmt_report_amount(amount_tolerance, default_currency or ""),
            "id_similarity_threshold": id_similarity_threshold,
            "exclude_cash": exclude_cash,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "total_records": len(records),
            "repeated_export_rows_excluded": len(copies),
            "active_positive_records": len(active),
            "credit_notes_seen": len(credits),
            "credit_notes_applied": len(used_credit_indices),
            "petty_cash_excluded": sum(1 for item in lookalikes if item["kind"] == "petty_cash_excluded"),
            "recurring_series_filtered": sum(1 for item in lookalikes if item["kind"] == "recurring_periodic_charge"),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
