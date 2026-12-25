"""Invoice-to-payment matching with credit-note netting and bounded subset-sum."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from itertools import combinations
import re
from typing import Any

from checks.india_tds import load_tds_rate_sections, tds_screen_rates
from finmath import (
    FinDataError,
    currency_minor_unit,
    detect_prompt_injection_markers,
    extract_indian_pan,
    fmt_money,
    fmt_report_amount,
    indian_pan_entity_type,
    is_credit_or_reversal,
    make_check_result,
    make_citation,
    normalize_id,
    parse_date,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    record_id_of,
    resolve_currency,
    split_export_copies,
    vendor_key,
)
from jurisdictions import review_jurisdiction_match

_ADVANCE_MARKER_RE = re.compile(
    r"\b(?:advance|prepayment|prepaid|security\s+deposit|emd|earnest\s+money|mobilisation|mobilization|on\s+account)\b",
    re.IGNORECASE,
)

_PAYMENT_LINK_EVIDENCE = {
    "payment_reference_missing": "Link the bank transaction reference to an invoice using the remittance advice or payment allocation export.",
    "invoice_reference_outside_extract": "Find this exact invoice reference in the supplier subledger, including prior periods, credits and reversals.",
    "invoice_currency_disagrees": "Check both original currencies and get the bank or processor FX settlement details before matching these amounts.",
    "invoice_supplier_disagrees": "Verify the supplier ID and its aliases against the invoice and bank remittance. Use an approved crosswalk to rerun the join.",
    "invoice_reference_netting_unresolved": "Compare the linked invoice, payments, credits and deductions to find which amount is still unallocated.",
}


def _payment_link_issue(
    payment: dict[str, Any], invoice_scopes: dict[str, set[tuple[str, str]]],
) -> str:
    ref = payment["norm_ref"]
    if not ref:
        return "payment_reference_missing"
    scopes = invoice_scopes.get(ref, set())
    if not scopes:
        return "invoice_reference_outside_extract"
    if (payment["vendor_key"], payment["currency"]) in scopes:
        return "invoice_reference_netting_unresolved"
    if any(vendor == payment["vendor_key"] for vendor, _ in scopes):
        return "invoice_currency_disagrees"
    return "invoice_supplier_disagrees"


def _is_quarter_end_window(d: date) -> bool:
    """True when date falls in the last 7 days of an Indian/calendar quarter (Mar/Jun/Sep/Dec)."""
    if d.month == 3:
        return 25 <= d.day <= 31
    if d.month == 6:
        return 24 <= d.day <= 30
    if d.month == 9:
        return 24 <= d.day <= 30
    if d.month == 12:
        return 25 <= d.day <= 31
    return False


def _is_following_quarter_opening_window(inv_date: date, cn_date: date) -> bool:
    """True when credit note date falls within opening month (days 1..31) of the quarter immediately following inv_date."""
    if cn_date <= inv_date or not (1 <= cn_date.day <= 31):
        return False
    if inv_date.month == 3:
        return cn_date.year == inv_date.year and cn_date.month == 4
    if inv_date.month == 6:
        return cn_date.year == inv_date.year and cn_date.month == 7
    if inv_date.month == 9:
        return cn_date.year == inv_date.year and cn_date.month == 10
    if inv_date.month == 12:
        return cn_date.year == inv_date.year + 1 and cn_date.month == 1
    return False


def _check_194c_pan_rate_class(
    inv_list: list[dict[str, Any]],
    pay_list: list[dict[str, Any]],
    net_match: dict[str, Any],
    cur: str,
    finding_seq: int,
    tds_rate_sections: dict[str, list[dict[str, Any]]],
    coverage: list[dict[str, Any]],
    jurisdiction: str = "",
) -> tuple[int, dict[str, Any] | None]:
    """Screen a net settlement against the dated contractor rates by PAN class."""
    rate_str = net_match.get("matched_rate")
    if cur != "INR" or rate_str is None:
        return finding_seq, None
    entries = inv_list + pay_list
    pan = next((x["pan"] for x in entries if x.get("pan")), "")
    if not pan:
        return finding_seq, None
    scopes = {review_jurisdiction_match(x["row"], "IN", declared=jurisdiction) for x in entries}
    if scopes != {"included"}:
        if "scope_unverified" in scopes and not any(gap["kind"] == "tds_jurisdiction_unverified" for gap in coverage):
            coverage.append({
                "kind": "tds_jurisdiction_unverified",
                "detail": "Confirm Indian tax jurisdiction for both the invoice and settlement before applying the contractor deduction screen.",
            })
        return finding_seq, None

    sec_blob = " ".join(x.get("tds_section", "") for x in entries).upper()
    sec_clean = re.sub(r"[\s-]+", "", sec_blob)
    if any(tok in sec_clean for tok in ("194O", "194IA", "194Q", "LDC", "197")):
        return finding_seq, None

    first_payment = min(payment["date"] for payment in pay_list)
    event_dates = {min(invoice["date"], first_payment) for invoice in inv_list}
    rate_options = {tds_screen_rates(tds_rate_sections, "194C", event) for event in event_dates}
    rates = next(iter(rate_options)) if len(rate_options) == 1 else None
    if rates is None or rates.other_pan is None:
        if not any(gap["kind"] == "tds_section_screen_unavailable" for gap in coverage):
            coverage.append({
                "kind": "tds_section_screen_unavailable",
                "detail": "The contractor rate screen was unavailable for some matched records. Confirm the applicable rates and dates separately.",
            })
        return finding_seq, None

    entity_code = pan[3]
    entity_type = indian_pan_entity_type(pan) or f"Code '{entity_code}'"
    base_val = net_match.get("base_value") or net_match["gross"]
    inv_ids = [i["id"] for i in inv_list]
    pay_ids = [p["id"] for p in pay_list]

    rate = Decimal(rate_str)
    expected_rate = rates.for_pan(pan)
    if rate == expected_rate or rate not in {rates.standard, rates.other_pan}:
        return finding_seq, None
    if rate > expected_rate and "194C" not in sec_clean:
        return finding_seq, None
    diff_amt = quantize_money(base_val * abs(rate - expected_rate))
    actual_pct = format((rate * 100).normalize(), "f")
    expected_pct = format((expected_rate * 100).normalize(), "f")
    difference = "shortfall" if rate < expected_rate else "over-deduction"
    desc = (
        f"Matched deduction at {actual_pct}% (INR {fmt_report_amount(net_match['implied_deduction'], cur)}) on {', '.join(inv_ids)} "
        f"with PAN {pan} ({entity_type}). The contractor screen expects {expected_pct}% "
        f"(potential TDS {difference} = INR {fmt_money(diff_amt)})."
    )

    finding_seq += 1
    return finding_seq, {
        "id": f"MCH-{finding_seq:03d}",
        "kind": "tds_pan_rate_class_mismatch",
        "status": "corroborated_suspicion",
        "evidence_confidence": "medium",
        "invoice_ids": inv_ids,
        "payment_ids": pay_ids,
        "pan": pan,
        "pan_entity_type": entity_type,
        "matched_rate": rate_str,
        "expected_194c_rate": format(expected_rate, "f"),
        "currency": cur,
        "excess_amount": fmt_money(diff_amt),
        "calculation": desc,
        "citations": [make_citation(i["row"], f"PAN={pan} ({entity_type})") for i in inv_list]
        + [make_citation(p["row"], f"paid={fmt_report_amount(p['amount'], cur)}, rate={rate_str}") for p in pay_list],
        "alternative_explanations": [
            "Supplier holds a Lower Deduction Certificate u/s 197 or transaction is covered by Sec 194-I(a)/194O/194Q instead of Sec 194C.",
            "Fee discount, credit adjustment, or non-TDS deduction coinciding with a 1% or 2% variance.",
        ],
    }


def _find_subsets(
    candidates: list[dict[str, Any]],
    target: Decimal,
    tolerance: Decimal,
    max_size: int,
    max_solutions: int = 2,
) -> list[tuple[int, ...]]:
    """Bounded deterministic subset-sum returning up to max_solutions index tuples."""
    solutions: list[tuple[int, ...]] = []
    n = len(candidates)

    # Sort ascending by amount for stable pruning & determinism
    ordered = sorted(range(n), key=lambda i: (candidates[i]["amount"], candidates[i]["date"], candidates[i]["id"]))
    reordered = [candidates[i] for i in ordered]
    orig_map = ordered

    def backtrack_ordered(start: int, chosen: list[int], running: Decimal) -> None:
        if len(solutions) >= max_solutions:
            return
        if len(chosen) >= 2 and abs(running - target) <= tolerance:
            solutions.append(tuple(orig_map[c] for c in chosen))
            if len(solutions) >= max_solutions:
                return
        if len(chosen) >= max_size:
            return
        for pos in range(start, len(reordered)):
            amt = reordered[pos]["amount"]
            nxt = running + amt
            if amt > Decimal("0") and nxt > target + tolerance:
                break
            chosen.append(pos)
            backtrack_ordered(pos + 1, chosen, nxt)
            chosen.pop()

    backtrack_ordered(0, [], Decimal("0"))
    return solutions


def _match_net_deduction(
    inv_list: list[dict[str, Any]],
    pay_list: list[dict[str, Any]],
    *,
    amount_tolerance: Decimal,
    deduction_rates: list[Decimal] | None,
    deduction_tolerance: Decimal,
) -> dict[str, Any] | None:
    """Test whether payments match invoice gross minus explicit TDS/fee or configured deduction rates."""
    gross = sum((i["amount"] for i in inv_list), Decimal("0"))
    paid = sum((p["amount"] for p in pay_list), Decimal("0"))
    if paid <= Decimal("0") or paid >= gross - amount_tolerance:
        return None

    explicit_ded = sum((i["tds_amount"] + i["fee_amount"] for i in inv_list), Decimal("0")) + sum(
        (p["tds_amount"] + p["fee_amount"] for p in pay_list), Decimal("0")
    )
    if explicit_ded > Decimal("0") and abs((gross - explicit_ded) - paid) <= deduction_tolerance:
        return {
            "mode": "explicit_deduction",
            "gross": gross,
            "paid": paid,
            "implied_deduction": gross - paid,
            "matched_rate": None,
            "base_used": "explicit",
        }

    if not deduction_rates:
        return None

    all_have_taxable = bool(inv_list) and all(i["taxable_amount"] > Decimal("0") for i in inv_list)
    taxable_sum = sum((i["taxable_amount"] for i in inv_list), Decimal("0")) if all_have_taxable else Decimal("0")
    bases: list[tuple[str, Decimal]] = []
    if all_have_taxable and Decimal("0") < taxable_sum <= gross:
        bases.append(("taxable_amount", taxable_sum))
    bases.append(("gross_amount", gross))

    for base_label, base_val in bases:
        for rate in deduction_rates:
            expected_ded = quantize_money(Fraction(base_val) * Fraction(rate), inv_list[0]["currency"])
            if abs((gross - expected_ded) - paid) <= deduction_tolerance:
                return {
                    "mode": "rate_deduction",
                    "gross": gross,
                    "paid": paid,
                    "implied_deduction": gross - paid,
                    "matched_rate": format(rate, "f"),
                    "base_used": base_label,
                    "base_value": base_val,
                }
    return None


def _max_gross_for_rate_deduction(
    paid: Decimal, max_rate: Decimal, tolerance: Decimal, currency: str,
) -> Decimal | Fraction:
    if max_rate >= 1:
        return Decimal("Infinity")
    # Rounding the deduction up by half a minor unit can bring a larger invoice into tolerance.
    upper_paid = Fraction(paid) + Fraction(tolerance) + Fraction(currency_minor_unit(currency)) / 2
    return upper_paid / (1 - Fraction(max_rate))


def check_invoice_payment_matching(
    invoices: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    *,
    amount_tolerance: Decimal = Decimal("0.00"),
    min_days_before_invoice: int = 5,
    max_days_after_invoice: int = 120,
    max_subset_candidates: int = 20,
    max_subset_size: int = 4,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    deduction_rates: list[Decimal] | None = None,
    deduction_tolerance: Decimal = Decimal("1.00"),
    as_of_date: str | date | None = None,
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Reconcile invoices against payments across exact, credit-netted, and split-settlement passes."""
    warnings = detect_prompt_injection_markers(invoices) + detect_prompt_injection_markers(payments)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    parsed_as_of: date | None = None
    if isinstance(as_of_date, datetime):
        parsed_as_of = as_of_date.date()
    elif isinstance(as_of_date, date):
        parsed_as_of = as_of_date
    elif isinstance(as_of_date, str) and as_of_date.strip():
        parsed_as_of = parse_date(as_of_date.strip(), field_name="as_of_date", fmt=date_format)
    if parsed_as_of is not None:
        provided = len(invoices) + len(payments)
        invoices = [row for row in invoices if parse_date(row.get("date"), "invoice.date", fmt=date_format) <= parsed_as_of]
        payments = [row for row in payments if parse_date(row.get("date"), "payment.date", fmt=date_format) <= parsed_as_of]
        if excluded := provided - len(invoices) - len(payments):
            coverage.append({
                "kind": "post_cutoff_match_rows_excluded", "count": excluded,
                "detail": f"Excluded invoices, payments or reversal records dated after {parsed_as_of.isoformat()}.",
            })

    if not invoices or not payments:
        if not invoices:
            coverage.append({"kind": "missing_invoices", "detail": "No invoice rows supplied."})
        if not payments:
            coverage.append({"kind": "missing_payments", "detail": "No payment rows supplied."})
        return make_check_result(
            check_name="match",
            parameters={},
            input_summary={"invoices": len(invoices), "payments": len(payments)},
            findings=[],
            lookalikes_filtered=[],
            coverage_limitations=coverage,
            untrusted_text_warnings=warnings,
            extra={"reconciliation_note": "Numerical matching does not prove vendor legitimacy or delivery of goods/services."},
        )

    unique_invoices, invoice_copies = split_export_copies(invoices, "invoice_id", "record_id")
    unique_payments, payment_copies = split_export_copies(payments, "payment_id")
    lookalikes.extend({
        "kind": "repeated_invoice_export_row",
        "invoice_id": record_id_of(copy),
        "reason": "The same invoice or adjustment ID and fields appear more than once. The identical export row is counted once.",
        "citations": [make_citation(first, "first row"), make_citation(copy, "repeated row")],
    } for first, copy in invoice_copies)
    lookalikes.extend({
        "kind": "repeated_payment_export_row",
        "payment_id": str(copy["payment_id"]),
        "reason": "The same payment ID and fields appear more than once. The identical export row is counted once.",
        "citations": [make_citation(first, "first row"), make_citation(copy, "repeated row")],
    } for first, copy in payment_copies)

    may_screen_indian_tds = review_jurisdiction_match({}, "IN", declared=jurisdiction) != "outside_scope"
    tds_rate_sections = load_tds_rate_sections() if deduction_rates and may_screen_indian_tds else {}
    pos_invs: list[dict[str, Any]] = []
    credit_invs: list[dict[str, Any]] = []
    for row in unique_invoices:
        amt = parse_decimal(row.get("amount"), field_name="invoice.amount")
        dt = parse_date(row.get("date"), field_name="invoice.date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        inv_no = str(row.get("invoice_no") or row.get("invoice_id") or "").strip()
        item = {
            "row": row,
            "id": record_id_of(row),
            "vendor_key": vendor_key(row),
            "vendor_name": str(row.get("vendor_name") or "").strip(),
            "invoice_no": inv_no,
            "norm_no": normalize_id(inv_no),
            "invoice_ref": normalize_id(row.get("invoice_ref") or ""),
            "date": dt,
            "amount": amt,
            "original_amount": amt,
            "credit_applied": Decimal("0"),
            "taxable_amount": parse_optional_decimal(row.get("taxable_amount"), "invoice.taxable_amount"),
            "tds_amount": parse_optional_decimal(row.get("tds_amount"), "invoice.tds_amount"),
            "fee_amount": parse_optional_decimal(row.get("fee_amount"), "invoice.fee_amount"),
            "pan": extract_indian_pan(
                row.get("pan") or row.get("vendor_pan") or row.get("tax_id") or row.get("gstin") or row.get("supplier_gstin")
            ),
            "tds_section": str(row.get("tds_section") or row.get("section") or "").strip().upper(),
            "currency": cur,
        }
        if is_credit_or_reversal(row, amt):
            credit_invs.append(item)
        else:
            pos_invs.append(item)

    referenced_pay_keys: set[tuple[str, str, str]] = set()
    for prow in unique_payments:
        pref = normalize_id(prow.get("invoice_ref") or "")
        if not pref:
            continue
        pamt = parse_decimal(prow.get("amount"), field_name="payment.amount")
        if pamt <= Decimal("0") or is_credit_or_reversal(prow, pamt):
            continue
        referenced_pay_keys.add((vendor_key(prow), resolve_currency(prow, default_currency), pref))

    # Apply explicit-ref credit notes before unreferenced credit notes so input row order never steals referenced matches.
    credit_invs.sort(key=lambda c: (0 if c["invoice_ref"] else 1, c["date"], c["id"]))
    cancelled_inv_ids: set[int] = set()
    washing_credits_by_inv: dict[int, list[dict[str, Any]]] = defaultdict(list)
    unapplied_credit_notes_count = 0
    finding_seq = 0
    for cred in credit_invs:
        rem_c = abs(cred["amount"])
        if rem_c <= Decimal("0"):
            continue
        matched_credit = False
        # Prefer explicit invoice_ref matches, then unreferenced invoices without explicit payment refs, then earliest deterministic tie-break
        cands: list[tuple[int, int, int, int, str, str, int]] = []
        ref_excess_cands: list[int] = []
        for idx, inv in enumerate(pos_invs):
            if inv["vendor_key"] != cred["vendor_key"] or inv["currency"] != cred["currency"]:
                continue
            ref_match = bool(cred["invoice_ref"] and cred["invoice_ref"] == inv["norm_no"])
            if idx in cancelled_inv_ids or inv["amount"] <= Decimal("0"):
                if ref_match:
                    ref_excess_cands.append(idx)
                continue
            if cred["invoice_ref"] and not ref_match:
                continue
            if not cred["invoice_ref"] and inv["date"] > cred["date"]:
                continue
            amt_exact = 0 if abs(inv["amount"] - rem_c) <= amount_tolerance else (1 if inv["amount"] > rem_c + amount_tolerance else 2)
            if amt_exact == 2:
                if ref_match:
                    ref_excess_cands.append(idx)
                continue
            pay_ref_penalty = (
                0
                if (ref_match or (inv["vendor_key"], inv["currency"], inv["norm_no"]) not in referenced_pay_keys)
                else 1
            )
            cands.append(
                (
                    0 if ref_match else 1,
                    pay_ref_penalty,
                    amt_exact,
                    -inv["date"].toordinal() if isinstance(inv["date"], date) else 0,
                    inv["norm_no"],
                    inv["id"],
                    idx,
                )
            )
        cands.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4], x[5], x[6]))
        if cands:
            idx = cands[0][6]
            inv = pos_invs[idx]
            matched_credit = True
            if _is_quarter_end_window(inv["date"]) and _is_following_quarter_opening_window(inv["date"], cred["date"]):
                washing_credits_by_inv[idx].append(cred)
            if abs(inv["amount"] - rem_c) <= amount_tolerance:
                cancelled_inv_ids.add(idx)
                reason = "Credit note cancelled gross invoice obligation prior to payment matching."
            else:
                inv["amount"] -= rem_c
                inv["credit_applied"] += rem_c
                if inv["taxable_amount"] > Decimal("0") and cred["taxable_amount"] != Decimal("0"):
                    inv["taxable_amount"] = max(Decimal("0"), inv["taxable_amount"] - abs(cred["taxable_amount"]))
                reason = f"Partial credit note deducted {fmt_report_amount(rem_c, inv['currency'])} from invoice {inv['id']} (net payable {fmt_report_amount(inv['amount'], inv['currency'])})."
            lookalikes.append(
                {
                    "kind": "credit_note_netted",
                    "invoice_id": inv["id"],
                    "credit_note_id": cred["id"],
                    "amount": fmt_report_amount(rem_c, inv["currency"]),
                    "currency": inv["currency"],
                    "reason": reason,
                    "citations": [make_citation(inv["row"]), make_citation(cred["row"])],
                }
            )
        elif ref_excess_cands:
            idx = ref_excess_cands[0]
            inv = pos_invs[idx]
            rem_inv_amt = Decimal("0") if idx in cancelled_inv_ids else inv["amount"]
            if rem_c > rem_inv_amt + amount_tolerance:
                matched_credit = True
                if _is_quarter_end_window(inv["date"]) and _is_following_quarter_opening_window(inv["date"], cred["date"]):
                    washing_credits_by_inv[idx].append(cred)
                excess_cn = rem_c - rem_inv_amt
                # Fully exhaust/cancel remaining invoice balance so a reversed bill cannot falsely settle a later payment
                cancelled_inv_ids.add(idx)
                inv["amount"] = Decimal("0")
                inv["taxable_amount"] = Decimal("0")
                finding_seq += 1
                findings.append(
                    {
                        "id": f"MCH-{finding_seq:03d}",
                        "kind": "credit_note_exceeds_invoice",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "vendor_key": inv["vendor_key"],
                        "vendor_name": inv["vendor_name"],
                        "currency": inv["currency"],
                        "invoice_id": inv["id"],
                        "credit_note_id": cred["id"],
                        "excess_amount": fmt_report_amount(excess_cn, inv["currency"]),
                        "calculation": (
                            f"Credit note {cred['id']} ({inv['currency']} {fmt_report_amount(rem_c, inv['currency'])}) referencing invoice {inv['id']} "
                            f"exceeds remaining invoice balance {fmt_report_amount(rem_inv_amt, inv['currency'])} by {fmt_report_amount(excess_cn, inv['currency'])}."
                        ),
                        "citations": [
                            make_citation(inv["row"], f"inv_orig={fmt_report_amount(inv['original_amount'], inv['currency'])} rem={fmt_report_amount(rem_inv_amt, inv['currency'])}"),
                            make_citation(cred["row"], f"cn={fmt_report_amount(rem_c, inv['currency'])}"),
                        ],
                        "alternative_explanations": [
                            "Consolidated multi-invoice volume rebate or penalty credit note referencing only the first invoice number.",
                            "Duplicate reversal or write-off memo entered twice in subledger (verify against supplier statement).",
                        ],
                    }
                )
        if not matched_credit:
            unapplied_credit_notes_count += 1

    # Flag period-end credit-note washing / channel stuffing (quarter-end bill >= 25k reversed >= 50% in first 15d of next quarter)
    for idx, creds in sorted(washing_credits_by_inv.items()):
        inv = pos_invs[idx]
        if inv["original_amount"] < Decimal("25000"):
            continue
        washed_total = sum((abs(c["amount"]) for c in creds), Decimal("0"))
        if washed_total >= (inv["original_amount"] * Decimal("0.50")):
            ratio_pct = ((washed_total / inv["original_amount"]) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            cn_ids = [c["id"] for c in creds]
            cn_dates = [c["date"].isoformat() for c in creds]
            finding_seq += 1
            findings.append(
                {
                    "id": f"MCH-{finding_seq:03d}",
                    "kind": "period_end_credit_note_washing",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "vendor_key": inv["vendor_key"],
                    "vendor_name": inv["vendor_name"],
                    "currency": inv["currency"],
                    "invoice_id": inv["id"],
                    "invoice_ids": [inv["id"]],
                    "credit_note_ids": cn_ids,
                    "record_ids": [inv["id"], *cn_ids],
                    "invoice_date": inv["date"].isoformat(),
                    "credit_note_dates": cn_dates,
                    "reversal_ratio_pct": str(ratio_pct),
                    "excess_amount": fmt_report_amount(washed_total, inv["currency"]),
                    "calculation": (
                        f"Quarter-end invoice {inv['id']} ({inv['date'].isoformat()}, {inv['currency']} {fmt_report_amount(inv['original_amount'], inv['currency'])}) "
                        f"was reversed {ratio_pct}% ({inv['currency']} {fmt_report_amount(washed_total, inv['currency'])}) via credit note(s) {', '.join(cn_ids)} "
                        f"in the first 15 days of the following quarter ({', '.join(cn_dates)})."
                    ),
                    "citations": [make_citation(inv["row"], f"quarter_end_inv={fmt_report_amount(inv['original_amount'], inv['currency'])}")]
                    + [make_citation(c["row"], f"next_q_cn={fmt_report_amount(abs(c['amount']), inv['currency'])}") for c in creds],
                    "alternative_explanations": [
                        "Genuine post-delivery quality rejection or short-supply return documented by a goods return or transport record.",
                        "Clerical duplicate billing generated at period close and reversed promptly upon reconciliation.",
                    ],
                    "recommended_corroboration": [
                        "Inspect dispatch, transport and goods-return records.",
                        "Review incentive and sales cutoffs, credit-note approval and the applicable sales tax reporting.",
                    ],
                }
            )

    active_invs = [inv for idx, inv in enumerate(pos_invs) if idx not in cancelled_inv_ids]

    pos_pays: list[dict[str, Any]] = []
    rev_pays: list[dict[str, Any]] = []
    for row in unique_payments:
        amt = parse_decimal(row.get("amount"), field_name="payment.amount")
        dt = parse_date(row.get("date"), field_name="payment.date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        ref = str(row.get("invoice_ref") or "").strip()
        pitem = {
            "row": row,
            "id": record_id_of(row),
            "vendor_key": vendor_key(row),
            "vendor_name": str(row.get("vendor_name") or "").strip(),
            "invoice_ref": ref,
            "norm_ref": normalize_id(ref),
            "date": dt,
            "amount": amt,
            "tds_amount": parse_optional_decimal(row.get("tds_amount"), "payment.tds_amount"),
            "fee_amount": parse_optional_decimal(row.get("fee_amount"), "payment.fee_amount"),
            "pan": extract_indian_pan(
                row.get("pan") or row.get("vendor_pan") or row.get("tax_id") or row.get("gstin") or row.get("supplier_gstin")
            ),
            "tds_section": str(row.get("tds_section") or row.get("section") or "").strip().upper(),
            "currency": cur,
        }
        if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
            rev_pays.append(pitem)
        else:
            pos_pays.append(pitem)

    rev_pays.sort(key=lambda r: (0 if r["norm_ref"] else 1, r["date"], r["id"]))
    cancelled_pay_ids: set[int] = set()
    unapplied_reversals_count = 0
    for rev in rev_pays:
        abs_rev = abs(rev["amount"])
        if abs_rev <= Decimal("0"):
            lookalikes.append(
                {
                    "kind": "payment_reversal_netted",
                    "payment_id": rev["id"],
                    "amount": fmt_report_amount(rev["amount"], rev["currency"]),
                    "currency": rev["currency"],
                    "reason": "Zero-value payment/adjustment excluded prior to matching.",
                    "citations": [make_citation(rev["row"])],
                }
            )
            continue
        p_cands: list[tuple[int, int, int, str, str, int]] = []
        same_reference: list[int] = []
        for pidx, pos in enumerate(pos_pays):
            if pidx in cancelled_pay_ids or pos["amount"] <= Decimal("0"):
                continue
            if pos["vendor_key"] != rev["vendor_key"] or pos["currency"] != rev["currency"]:
                continue
            ref_match = bool(rev["norm_ref"] and pos["norm_ref"] == rev["norm_ref"])
            if rev["norm_ref"] and not ref_match:
                continue
            if pos["date"] > rev["date"]:
                continue
            if ref_match:
                same_reference.append(pidx)
            if abs(pos["amount"] - abs_rev) <= amount_tolerance or pos["amount"] > abs_rev + amount_tolerance:
                exact_rank = 0 if abs(pos["amount"] - abs_rev) <= amount_tolerance else 1
                p_cands.append((0 if ref_match else 1, exact_rank, -pos["date"].toordinal(), pos["norm_ref"], pos["id"], pidx))
        p_cands.sort()
        if p_cands:
            pidx = p_cands[0][5]
            pos = pos_pays[pidx]
            if abs(pos["amount"] - abs_rev) <= amount_tolerance:
                cancelled_pay_ids.add(pidx)
                reason = "Payment reversal cancelled prior positive disbursement."
            else:
                pos["amount"] -= abs_rev
                reason = f"Partial refund/reversal deducted {fmt_report_amount(abs_rev, rev['currency'])} from payment {pos['id']}."
            lookalikes.append(
                {
                    "kind": "payment_reversal_netted",
                    "payment_id": pos["id"],
                    "reversal_id": rev["id"],
                    "amount": fmt_report_amount(abs_rev, rev["currency"]),
                    "currency": pos["currency"],
                    "reason": reason,
                    "citations": [make_citation(pos["row"]), make_citation(rev["row"])],
                }
            )
        elif same_reference:
            remaining = abs_rev
            applied: list[dict[str, Any]] = []
            for pidx in sorted(same_reference, key=lambda i: (pos_pays[i]["date"], pos_pays[i]["id"]), reverse=True):
                pos = pos_pays[pidx]
                allocation = min(pos["amount"], remaining)
                pos["amount"] -= allocation
                remaining -= allocation
                applied.append(pos)
                if pos["amount"] == Decimal("0"):
                    cancelled_pay_ids.add(pidx)
                if remaining == Decimal("0"):
                    break
            lookalikes.append({
                "kind": "payment_reversal_netted", "reversal_id": rev["id"],
                "amount": fmt_report_amount(abs_rev - remaining, rev["currency"]), "currency": rev["currency"],
                "reason": "Reversal netted against earlier payments linked to the same invoice.",
                "citations": [make_citation(p["row"]) for p in applied] + [make_citation(rev["row"])],
            })
            if remaining > Decimal("0"):
                unapplied_reversals_count += 1
        else:
            unapplied_reversals_count += 1

    if unapplied_reversals_count:
        coverage.append({
            "kind": "unapplied_payment_reversals",
            "detail": f"{unapplied_reversals_count} payment reversal(s) could not be fully allocated from the supplied records.",
        })
    parsed_pays = [p for idx, p in enumerate(pos_pays) if idx not in cancelled_pay_ids]

    matched_inv_idxs: set[int] = set()
    matched_pay_idxs: set[int] = set()
    partial_applied_inv_idxs: set[int] = set()
    matched_exact_count = 0
    matched_split_count = 0
    matched_net_deduction_count = 0
    partial_multi_open_count = 0
    early_payment_anomalies: list[dict[str, Any]] = []
    has_contract_dates = any(str(row.get("contract_due_date") or "").strip() for row in invoices)
    exact_timing_pairs = 0
    early_contract_payments = 0
    payment_ids = Counter((p["vendor_key"], p["currency"], p["id"]) for p in pos_pays) if has_contract_dates else {}

    # Pass 1: Referenced grouping by (vendor_key, currency, norm_invoice_no).
    inv_groups: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for idx, inv in enumerate(active_invs):
        if inv["norm_no"]:
            inv_groups[(inv["vendor_key"], inv["currency"], inv["norm_no"])].append(idx)

    pay_by_ref: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for pidx, pay in enumerate(parsed_pays):
        if pay["norm_ref"]:
            pay_by_ref[(pay["vendor_key"], pay["currency"], pay["norm_ref"])].append(pidx)

    for key, i_idxs in sorted(inv_groups.items()):
        p_idxs = pay_by_ref.get(key, [])
        if not p_idxs:
            continue
        inv_sum = sum((active_invs[i]["amount"] for i in i_idxs), Decimal("0"))
        pay_sum = sum((parsed_pays[p]["amount"] for p in p_idxs), Decimal("0"))
        diff = pay_sum - inv_sum
        first_inv = active_invs[i_idxs[0]]
        earliest_inv_date = min(active_invs[i]["date"] for i in i_idxs)
        earliest_pay_date = min(parsed_pays[p]["date"] for p in p_idxs)

        if abs(diff) <= amount_tolerance:
            matched_inv_idxs.update(i_idxs)
            matched_pay_idxs.update(p_idxs)
            if len(p_idxs) >= 2 and len(i_idxs) == 1:
                matched_split_count += 1
                lookalikes.append(
                    {
                        "kind": "matched_split_settlement",
                        "invoice_id": first_inv["id"],
                        "payment_ids": [parsed_pays[p]["id"] for p in p_idxs],
                        "amount": fmt_report_amount(inv_sum, first_inv["currency"]),
                        "currency": first_inv["currency"],
                        "reason": f"{len(p_idxs)} partial payments sum exactly to invoice amount.",
                        "citations": [make_citation(first_inv["row"])] + [make_citation(parsed_pays[p]["row"]) for p in p_idxs],
                    }
                )
            else:
                matched_exact_count += len(i_idxs)
            if has_contract_dates and len(i_idxs) == len(p_idxs) == 1:
                payment = parsed_pays[p_idxs[0]]
                terms_date = first_inv["row"].get("contract_due_date")
                if (
                    terms_date and first_inv["vendor_key"].startswith("ID:")
                    and first_inv["invoice_no"] == payment["invoice_ref"]
                    and str(payment["row"].get("payment_id") or "").strip()
                    and payment_ids[(payment["vendor_key"], payment["currency"], payment["id"])] == 1
                    and diff == 0
                    and first_inv["amount"] == first_inv["original_amount"]
                    and payment["amount"] == parse_decimal(payment["row"]["amount"], "payment.amount")
                ):
                    try:
                        due_date = parse_date(terms_date, "invoice.contract_due_date", fmt=date_format)
                    except FinDataError:
                        # Leave this row in the timing coverage gap. Keep the amount match.
                        due_date = None
                    if due_date is not None and due_date >= first_inv["date"]:
                        exact_timing_pairs += 1
                        days_early = (due_date - payment["date"]).days
                        if days_early > 0:
                            early_contract_payments += 1
                            finding_seq += 1
                            currency = payment["currency"]
                            paid = fmt_report_amount(payment["amount"], currency)
                            findings.append({
                                "id": f"MCH-{finding_seq:03d}",
                                "kind": "payment_before_agreed_due_date",
                                "status": "verified_discrepancy",
                                "evidence_confidence": "high",
                                "vendor_key": first_inv["vendor_key"],
                                "currency": currency,
                                "invoice_ids": [first_inv["id"]],
                                "payment_ids": [payment["id"]],
                                "payment_amount": paid,
                                "days_before_due": days_early,
                                "calculation": (
                                    f"Recorded payment of {currency} {paid} on {payment['date']} was {days_early} "
                                    f"calendar day(s) before the agreed due date of {due_date}."
                                ),
                                "citations": [
                                    make_citation(first_inv["row"], "agreed due date"),
                                    make_citation(payment["row"], "recorded payment date and amount"),
                                ],
                                "alternative_explanations": [
                                    "An early-payment discount, an approved advance, or an operating deadline may justify the date.",
                                ],
                                "missing_evidence": [
                                    "Ask Accounts Payable to confirm the signed terms, any due-date amendment, and the bank debit. "
                                    "Then compare payment approval, discount actually earned and operating deadlines before changing the schedule.",
                                ],
                            })
            if (earliest_inv_date - earliest_pay_date).days > min_days_before_invoice:
                early_payment_anomalies.append(
                    {
                        "invoice_id": first_inv["id"],
                        "payment_ids": [parsed_pays[p]["id"] for p in p_idxs],
                        "days_before_invoice": (earliest_inv_date - earliest_pay_date).days,
                    }
                )
        elif diff > amount_tolerance:
            matched_inv_idxs.update(i_idxs)
            matched_pay_idxs.update(p_idxs)
            finding_seq += 1
            findings.append(
                {
                    "id": f"MCH-{finding_seq:03d}",
                    "kind": "overpayment",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "vendor_key": first_inv["vendor_key"],
                    "vendor_name": first_inv["vendor_name"],
                    "currency": first_inv["currency"],
                    "invoice_ids": [active_invs[i]["id"] for i in i_idxs],
                    "payment_ids": [parsed_pays[p]["id"] for p in p_idxs],
                    "excess_amount": fmt_report_amount(diff, first_inv["currency"]),
                    "calculation": (
                        f"Payments ({', '.join(parsed_pays[p]['id'] for p in p_idxs)}) total "
                        f"{first_inv['currency']} {fmt_report_amount(pay_sum, first_inv['currency'])} vs billed {fmt_report_amount(inv_sum, first_inv['currency'])}; "
                        f"overpayment = {fmt_report_amount(pay_sum, first_inv['currency'])} - {fmt_report_amount(inv_sum, first_inv['currency'])} = {fmt_report_amount(diff, first_inv['currency'])}"
                    ),
                    "citations": [make_citation(active_invs[i]["row"], "billed") for i in i_idxs]
                    + [make_citation(parsed_pays[p]["row"], "paid") for p in p_idxs],
                    "alternative_explanations": [
                        "Combined payment settled another open invoice not listed in invoice_ref.",
                        "Advance retainer or deposit awaiting final credit offset.",
                    ],
                }
            )
        else:
            net_match = _match_net_deduction(
                [active_invs[i] for i in i_idxs],
                [parsed_pays[p] for p in p_idxs],
                amount_tolerance=amount_tolerance,
                deduction_rates=deduction_rates,
                deduction_tolerance=deduction_tolerance,
            )
            if net_match is not None:
                matched_inv_idxs.update(i_idxs)
                matched_pay_idxs.update(p_idxs)
                matched_net_deduction_count += len(i_idxs)
                lookalikes.append(
                    {
                        "kind": "matched_net_of_deduction",
                        "invoice_ids": [active_invs[i]["id"] for i in i_idxs],
                        "payment_ids": [parsed_pays[p]["id"] for p in p_idxs],
                        "gross_amount": fmt_report_amount(net_match["gross"], first_inv["currency"]),
                        "paid_amount": fmt_report_amount(net_match["paid"], first_inv["currency"]),
                        "implied_deduction": fmt_report_amount(net_match["implied_deduction"], first_inv["currency"]),
                        "matched_rate": net_match["matched_rate"],
                        "base_used": net_match["base_used"],
                        "currency": first_inv["currency"],
                        "reason": "Payment matches gross invoice minus a deduction. Verify it against the remittance, withholding record or processor fee invoice.",
                        "citations": [make_citation(active_invs[i]["row"]) for i in i_idxs]
                        + [make_citation(parsed_pays[p]["row"]) for p in p_idxs],
                    }
                )
                finding_seq, tds_finding = _check_194c_pan_rate_class(
                    [active_invs[i] for i in i_idxs],
                    [parsed_pays[p] for p in p_idxs],
                    net_match,
                    first_inv["currency"],
                    finding_seq,
                    tds_rate_sections,
                    coverage,
                    jurisdiction,
                )
                if tds_finding is not None:
                    findings.append(tds_finding)
            else:
                # Partial payment (< invoice amount): apply payment toward invoice balance without hiding later settlements
                matched_pay_idxs.update(p_idxs)
                if len(i_idxs) == 1:
                    ii = i_idxs[0]
                    pre_pay_amt = active_invs[ii]["amount"]
                    active_invs[ii]["amount"] = max(Decimal("0"), pre_pay_amt - pay_sum)
                    if active_invs[ii]["taxable_amount"] > Decimal("0") and pre_pay_amt > Decimal("0"):
                        taxable = Fraction(active_invs[ii]["taxable_amount"])
                        ratio = Fraction(active_invs[ii]["amount"]) / Fraction(pre_pay_amt)
                        active_invs[ii]["taxable_amount"] = quantize_money(taxable * ratio, active_invs[ii]["currency"])
                    partial_applied_inv_idxs.add(ii)
                else:
                    rem_p = pay_sum
                    for ii in sorted(i_idxs, key=lambda idx_val: (active_invs[idx_val]["date"], active_invs[idx_val]["id"])):
                        if rem_p <= Decimal("0"):
                            break
                        pre_ii_amt = active_invs[ii]["amount"]
                        if pre_ii_amt <= Decimal("0"):
                            matched_inv_idxs.add(ii)
                            continue
                        if rem_p + amount_tolerance >= pre_ii_amt:
                            rem_p = max(Decimal("0"), rem_p - pre_ii_amt)
                            active_invs[ii]["amount"] = Decimal("0")
                            active_invs[ii]["taxable_amount"] = Decimal("0")
                            matched_inv_idxs.add(ii)
                            matched_exact_count += 1
                        else:
                            active_invs[ii]["amount"] = pre_ii_amt - rem_p
                            if active_invs[ii]["taxable_amount"] > Decimal("0"):
                                taxable = Fraction(active_invs[ii]["taxable_amount"])
                                ratio = Fraction(active_invs[ii]["amount"]) / Fraction(pre_ii_amt)
                                active_invs[ii]["taxable_amount"] = quantize_money(taxable * ratio, active_invs[ii]["currency"])
                            partial_applied_inv_idxs.add(ii)
                            rem_p = Decimal("0")

    # Pass 2: Unreferenced 1-to-1 exact amount match within date window using amount-sorted bisect indexing.
    unmatched_invs_by_vc: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, inv in enumerate(active_invs):
        if i not in matched_inv_idxs:
            unmatched_invs_by_vc[(inv["vendor_key"], inv["currency"])].append(i)

    unmatched_pays_by_vc: dict[tuple[str, str], list[int]] = defaultdict(list)
    for p, pay in enumerate(parsed_pays):
        if p not in matched_pay_idxs:
            unmatched_pays_by_vc[(pay["vendor_key"], pay["currency"])].append(p)

    sorted_inv_idx_by_vc: dict[tuple[str, str], list[int]] = {}
    sorted_inv_amt_by_vc: dict[tuple[str, str], list[Decimal]] = {}
    for vc_key, idxs in unmatched_invs_by_vc.items():
        s_idxs = sorted(idxs, key=lambda idx: (active_invs[idx]["amount"], active_invs[idx]["date"], active_invs[idx]["id"]))
        sorted_inv_idx_by_vc[vc_key] = s_idxs
        sorted_inv_amt_by_vc[vc_key] = [active_invs[idx]["amount"] for idx in s_idxs]

    for vc_key, p_list in sorted(unmatched_pays_by_vc.items()):
        s_idxs = sorted_inv_idx_by_vc.get(vc_key, [])
        s_amts = sorted_inv_amt_by_vc.get(vc_key, [])
        if not s_idxs:
            continue
        candidate_pairs: list[tuple[Decimal, int, date, str, date, str, int, int]] = []
        for pidx in p_list:
            if pidx in matched_pay_idxs:
                continue
            pay = parsed_pays[pidx]
            lo = bisect_left(s_amts, pay["amount"] - amount_tolerance)
            hi = bisect_right(s_amts, pay["amount"] + amount_tolerance)
            for inv_pos in range(lo, hi):
                iidx = s_idxs[inv_pos]
                if iidx in matched_inv_idxs:
                    continue
                inv = active_invs[iidx]
                if pay["norm_ref"] and pay["norm_ref"] != inv["norm_no"]:
                    continue
                day_diff = (pay["date"] - inv["date"]).days
                if -min_days_before_invoice <= day_diff <= max_days_after_invoice:
                    amt_diff = abs(pay["amount"] - inv["amount"])
                    candidate_pairs.append((
                        amt_diff,
                        abs(day_diff),
                        pay["date"],
                        pay["id"],
                        inv["date"],
                        inv["id"],
                        pidx,
                        iidx,
                    ))
        candidate_pairs.sort()
        for _adiff, _ddays, _pdate, _pid, _idate, _iid, pidx, chosen_iidx in candidate_pairs:
            if pidx in matched_pay_idxs or chosen_iidx in matched_inv_idxs:
                continue
            matched_inv_idxs.add(chosen_iidx)
            matched_pay_idxs.add(pidx)
            matched_exact_count += 1

    # Pass 2b: Unreferenced 1-to-1 net-of-deduction match (TDS / gateway fees) within date window
    max_rate = max(Decimal("0"), max(deduction_rates or [Decimal("0")]))
    for vc_key, p_list in sorted(unmatched_pays_by_vc.items()):
        s_idxs = sorted_inv_idx_by_vc.get(vc_key, [])
        s_amts = sorted_inv_amt_by_vc.get(vc_key, [])
        if not s_idxs:
            continue
        max_inv_exp_vc = max(
            ((active_invs[i]["tds_amount"] + active_invs[i]["fee_amount"]) for i in s_idxs if i not in matched_inv_idxs),
            default=Decimal("0"),
        )
        net_candidate_pairs: list[tuple[int, date, str, date, str, int, int, dict[str, Any]]] = []
        for pidx in p_list:
            if pidx in matched_pay_idxs:
                continue
            pay = parsed_pays[pidx]
            lo = bisect_left(s_amts, pay["amount"] + amount_tolerance)
            exp_hi = pay["amount"] + pay["tds_amount"] + pay["fee_amount"] + max_inv_exp_vc + deduction_tolerance
            if deduction_rates:
                rate_hi = _max_gross_for_rate_deduction(pay["amount"], max_rate, deduction_tolerance, pay["currency"])
                hi_bound = max(exp_hi, rate_hi)
            else:
                hi_bound = exp_hi
            hi = bisect_right(s_amts, hi_bound)
            for inv_pos in range(lo, hi):
                iidx = s_idxs[inv_pos]
                if iidx in matched_inv_idxs:
                    continue
                inv = active_invs[iidx]
                if pay["norm_ref"] and pay["norm_ref"] != inv["norm_no"]:
                    continue
                day_diff = (pay["date"] - inv["date"]).days
                if -min_days_before_invoice <= day_diff <= max_days_after_invoice:
                    nm = _match_net_deduction(
                        [inv],
                        [pay],
                        amount_tolerance=amount_tolerance,
                        deduction_rates=deduction_rates,
                        deduction_tolerance=deduction_tolerance,
                    )
                    if nm is not None:
                        net_candidate_pairs.append((
                            abs(day_diff),
                            pay["date"],
                            pay["id"],
                            inv["date"],
                            inv["id"],
                            pidx,
                            iidx,
                            nm,
                        ))
        net_candidate_pairs.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
        for _ddays, _pdate, _pid, _idate, _iid, pidx, chosen_iidx, nm in net_candidate_pairs:
            if pidx in matched_pay_idxs or chosen_iidx in matched_inv_idxs:
                continue
            pay = parsed_pays[pidx]
            inv = active_invs[chosen_iidx]
            matched_inv_idxs.add(chosen_iidx)
            matched_pay_idxs.add(pidx)
            matched_net_deduction_count += 1
            lookalikes.append(
                {
                    "kind": "matched_net_of_deduction",
                    "invoice_ids": [inv["id"]],
                    "payment_ids": [pay["id"]],
                    "gross_amount": fmt_report_amount(nm["gross"], inv["currency"]),
                    "paid_amount": fmt_report_amount(nm["paid"], inv["currency"]),
                    "implied_deduction": fmt_report_amount(nm["implied_deduction"], inv["currency"]),
                    "matched_rate": nm["matched_rate"],
                    "base_used": nm["base_used"],
                    "currency": inv["currency"],
                    "reason": "Payment matches gross invoice minus a deduction. Verify it against the remittance, withholding record or processor fee invoice.",
                    "citations": [make_citation(inv["row"]), make_citation(pay["row"])],
                }
            )
            finding_seq, tds_finding = _check_194c_pan_rate_class(
                [inv], [pay], nm, inv["currency"], finding_seq, tds_rate_sections, coverage, jurisdiction,
            )
            if tds_finding is not None:
                findings.append(tds_finding)

    # Pass 3: Bounded subset-sum (1 payment -> N invoices, then 1 invoice -> N payments).
    skipped_subset_limit = 0
    ambiguous_subsets = 0

    for vc_key in sorted(set(unmatched_invs_by_vc.keys()) & set(unmatched_pays_by_vc.keys())):
        rem_pays = [p for p in unmatched_pays_by_vc[vc_key] if p not in matched_pay_idxs]
        rem_invs = [i for i in unmatched_invs_by_vc[vc_key] if i not in matched_inv_idxs]

        # 3a. 1 payment -> N invoices (exact gross subset-sum, then bounded net-of-deduction fallback)
        inv_exps_3a = sorted(
            ((active_invs[i]["tds_amount"] + active_invs[i]["fee_amount"]) for i in rem_invs if i not in matched_inv_idxs),
            reverse=True,
        )
        max_inv_exp_3a = sum(inv_exps_3a[:max_subset_size], Decimal("0"))
        for pidx in rem_pays:
            if pidx in matched_pay_idxs:
                continue
            pay = parsed_pays[pidx]
            if pay["norm_ref"]:
                continue
            exp_bound = pay["amount"] + pay["tds_amount"] + pay["fee_amount"] + max_inv_exp_3a + deduction_tolerance
            rate_bound = (
                _max_gross_for_rate_deduction(pay["amount"], max_rate, deduction_tolerance, pay["currency"])
                if deduction_rates
                else (pay["amount"] + amount_tolerance)
            )
            max_gross_cand = max(rate_bound, exp_bound)
            pool_idxs = [
                i for i in rem_invs
                if i not in matched_inv_idxs
                and -min_days_before_invoice <= (pay["date"] - active_invs[i]["date"]).days <= max_days_after_invoice
                and active_invs[i]["amount"] <= max_gross_cand
            ]
            if len(pool_idxs) > max_subset_candidates:
                skipped_subset_limit += 1
                continue
            if len(pool_idxs) >= 2:
                exact_pool = [i for i in pool_idxs if active_invs[i]["amount"] <= pay["amount"] + amount_tolerance]
                sols = _find_subsets(
                    [active_invs[i] for i in exact_pool],
                    pay["amount"],
                    amount_tolerance,
                    max_subset_size,
                ) if len(exact_pool) >= 2 else []
                if len(sols) == 1:
                    chosen_invs = [exact_pool[k] for k in sols[0]]
                    matched_pay_idxs.add(pidx)
                    matched_inv_idxs.update(chosen_invs)
                    matched_split_count += 1
                    lookalikes.append(
                        {
                            "kind": "matched_subset_settlement",
                            "payment_id": pay["id"],
                            "invoice_ids": [active_invs[i]["id"] for i in chosen_invs],
                            "amount": fmt_report_amount(pay["amount"], pay["currency"]),
                            "currency": pay["currency"],
                            "reason": "Single batch payment equals sum of multiple open invoices.",
                            "citations": [make_citation(pay["row"])] + [make_citation(active_invs[i]["row"]) for i in chosen_invs],
                        }
                    )
                elif len(sols) > 1:
                    ambiguous_subsets += 1
                elif deduction_rates or max_inv_exp_3a + pay["tds_amount"] + pay["fee_amount"] > 0:
                    net_matches_3a: list[tuple[list[int], dict[str, Any]]] = []
                    for r_sz in range(2, min(max_subset_size, len(pool_idxs)) + 1):
                        for combo in combinations(pool_idxs, r_sz):
                            nm = _match_net_deduction(
                                [active_invs[i] for i in combo],
                                [pay],
                                amount_tolerance=amount_tolerance,
                                deduction_rates=deduction_rates,
                                deduction_tolerance=deduction_tolerance,
                            )
                            if nm is not None:
                                net_matches_3a.append((list(combo), nm))
                                if len(net_matches_3a) >= 2:
                                    break
                        if len(net_matches_3a) >= 2:
                            break
                    if len(net_matches_3a) == 1:
                        chosen_invs, nm = net_matches_3a[0]
                        matched_pay_idxs.add(pidx)
                        matched_inv_idxs.update(chosen_invs)
                        matched_net_deduction_count += len(chosen_invs)
                        lookalikes.append(
                            {
                                "kind": "matched_net_of_deduction",
                                "invoice_ids": [active_invs[i]["id"] for i in chosen_invs],
                                "payment_ids": [pay["id"]],
                                "gross_amount": fmt_report_amount(nm["gross"], pay["currency"]),
                                "paid_amount": fmt_report_amount(nm["paid"], pay["currency"]),
                                "implied_deduction": fmt_report_amount(nm["implied_deduction"], pay["currency"]),
                                "matched_rate": nm["matched_rate"],
                                "base_used": nm["base_used"],
                                "currency": pay["currency"],
                                "reason": "Batch payment equals multiple open invoices less a deduction. Verify the deduction breakdown.",
                                "citations": [make_citation(active_invs[i]["row"]) for i in chosen_invs]
                                + [make_citation(pay["row"])],
                            }
                        )
                        finding_seq, tds_finding = _check_194c_pan_rate_class(
                            [active_invs[i] for i in chosen_invs],
                            [pay],
                            nm,
                            pay["currency"],
                            finding_seq,
                            tds_rate_sections,
                            coverage,
                            jurisdiction,
                        )
                        if tds_finding is not None:
                            findings.append(tds_finding)
                    elif len(net_matches_3a) > 1:
                        ambiguous_subsets += 1

        # 3b. 1 invoice -> N payments
        rem_invs = [i for i in unmatched_invs_by_vc[vc_key] if i not in matched_inv_idxs]
        rem_pays = [p for p in unmatched_pays_by_vc[vc_key] if p not in matched_pay_idxs]
        for iidx in rem_invs:
            if iidx in matched_inv_idxs:
                continue
            inv = active_invs[iidx]
            pool_idxs = [
                p for p in rem_pays
                if p not in matched_pay_idxs
                and (not parsed_pays[p]["norm_ref"] or parsed_pays[p]["norm_ref"] == inv["norm_no"])
                and -min_days_before_invoice <= (parsed_pays[p]["date"] - inv["date"]).days <= max_days_after_invoice
                and parsed_pays[p]["amount"] <= inv["amount"] + amount_tolerance
            ]
            if len(pool_idxs) > max_subset_candidates:
                skipped_subset_limit += 1
                continue
            if len(pool_idxs) >= 2:
                sols = _find_subsets(
                    [parsed_pays[p] for p in pool_idxs],
                    inv["amount"],
                    amount_tolerance,
                    max_subset_size,
                )
                if len(sols) == 1:
                    chosen_pays = [pool_idxs[k] for k in sols[0]]
                    matched_inv_idxs.add(iidx)
                    matched_pay_idxs.update(chosen_pays)
                    matched_split_count += 1
                    lookalikes.append(
                        {
                            "kind": "matched_split_settlement",
                            "invoice_id": inv["id"],
                            "payment_ids": [parsed_pays[p]["id"] for p in chosen_pays],
                            "amount": fmt_report_amount(inv["amount"], inv["currency"]),
                            "currency": inv["currency"],
                            "reason": "Multiple payments sum exactly to open invoice.",
                            "citations": [make_citation(inv["row"])] + [make_citation(parsed_pays[p]["row"]) for p in chosen_pays],
                        }
                    )
                elif len(sols) > 1:
                    ambiguous_subsets += 1

    # Residuals: unmatched payments are high-priority leads; classify long-aged unadjusted advances separately.
    all_doc_dates = [i["date"] for i in pos_invs + credit_invs if isinstance(i.get("date"), date)] + [
        p["date"] for p in pos_pays + rev_pays if isinstance(p.get("date"), date)
    ]
    ref_date = parsed_as_of or (max(all_doc_dates) if all_doc_dates else None)
    residual_payments = [p for p in range(len(parsed_pays)) if p not in matched_pay_idxs]
    invoice_scopes: dict[str, set[tuple[str, str]]] = defaultdict(set)
    if residual_payments:
        for invoice in pos_invs + credit_invs:
            if invoice["norm_no"]:
                invoice_scopes[invoice["norm_no"]].add((invoice["vendor_key"], invoice["currency"]))
    payment_link_issues: Counter[str] = Counter()
    for pidx in residual_payments:
        pay = parsed_pays[pidx]
        join_issue = _payment_link_issue(pay, invoice_scopes)
        payment_link_issues[join_issue] += 1
        adv_text = " ".join(
            str(pay["row"].get(k) or "") for k in ("memo", "category", "record_type", "description", "narration")
        )
        age_days = (ref_date - pay["date"]).days if ref_date is not None else 0
        is_stale_advance = bool(_ADVANCE_MARKER_RE.search(adv_text)) and (pay["currency"] != "INR" or pay["amount"] >= Decimal("10000")) and age_days >= 90
        finding_seq += 1
        if is_stale_advance and ref_date is not None:
            findings.append(
                {
                    "id": f"MCH-{finding_seq:03d}",
                    "kind": "stale_unadjusted_vendor_advance",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "vendor_key": pay["vendor_key"],
                    "vendor_name": pay["vendor_name"],
                    "currency": pay["currency"],
                    "payment_id": pay["id"],
                    "record_ids": [pay["id"]],
                    "invoice_ref": pay["invoice_ref"],
                    "join_issue": join_issue,
                    "age_days": age_days,
                    "as_of_date": ref_date.isoformat(),
                    "excess_amount": fmt_report_amount(pay["amount"], pay["currency"]),
                    "calculation": (
                        f"Vendor advance/deposit {pay['id']} of {pay['currency']} {fmt_report_amount(pay['amount'], pay['currency'])} "
                        f"paid on {pay['date'].isoformat()} remains unadjusted for {age_days} days as of "
                        f"{ref_date.isoformat()} with no linked invoice or GRN."
                    ),
                    "citations": [make_citation(pay["row"], f"advance age={age_days}d as_of={ref_date.isoformat()}")],
                    "alternative_explanations": [
                        "Long-lead capital equipment or turnkey EPC milestone advance awaiting final commissioning.",
                        "Active refundable security deposit or EMD held against an ongoing multi-year contract.",
                    ],
                    "recommended_corroboration": [
                        "Obtain direct signed vendor balance confirmation, underlying PO/contract milestone schedule, and bank guarantee (if any).",
                        "Confirm why the advance is still open and check delivery, recoverability, and any applicable tax treatment.",
                    ],
                }
            )
        else:
            recorded_amount = fmt_report_amount(pay["amount"], pay["currency"])
            findings.append(
                {
                    "id": f"MCH-{finding_seq:03d}",
                    "kind": "unmatched_payment",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "vendor_key": pay["vendor_key"],
                    "vendor_name": pay["vendor_name"],
                    "currency": pay["currency"],
                    "payment_id": pay["id"],
                    "invoice_ref": pay["invoice_ref"],
                    "join_issue": join_issue,
                    "payment_amount": recorded_amount,
                    "calculation": f"The supplied records leave payment {pay['id']} of {pay['currency']} {recorded_amount} on {pay['date'].isoformat()} unreconciled.",
                    "citations": [make_citation(pay["row"], f"invoice_ref={pay['invoice_ref'] or 'blank'}")],
                    "alternative_explanations": [
                        "Advance payment / prepayment for an invoice issued after the extract cutoff.",
                        "Invoice missing from extracted AP subledger or recorded under a different vendor alias.",
                    ],
                    "recommended_corroboration": [
                        f"Reconcile the recorded {pay['currency']} {recorded_amount} payment. {_PAYMENT_LINK_EVIDENCE[join_issue]}"
                    ],
                }
            )

    for issue, count in sorted(payment_link_issues.items()):
        coverage.append({
            "kind": issue,
            "detail": f"{count} payment row(s) could not be reconciled. {_PAYMENT_LINK_EVIDENCE[issue]}",
        })

    residual_invoices = [active_invs[i] for i in range(len(active_invs)) if i not in matched_inv_idxs]
    partial_open_count = partial_multi_open_count + sum(
        1 for i in partial_applied_inv_idxs if i not in matched_inv_idxs
    )
    timing_summary = None
    if has_contract_dates:
        unchecked = len(invoices) - exact_timing_pairs
        timing_summary = {
            "exact_pairs_checked": exact_timing_pairs,
            "early_payments": early_contract_payments,
            "invoice_rows_unchecked": unchecked,
        }
        if unchecked:
            coverage.append({
                "kind": "contract_payment_timing_incomplete",
                "detail": (
                    f"{unchecked} invoice row(s) did not have both a usable agreed due date and an exact "
                    "single-invoice, single-payment link without adjustments. Check those rows against signed terms "
                    "and bank payment allocations before concluding how early they were paid."
                ),
            })

    return make_check_result(
        check_name="match",
        parameters={
            "amount_tolerance": fmt_report_amount(amount_tolerance, ""),
            "min_days_before_invoice": min_days_before_invoice,
            "max_days_after_invoice": max_days_after_invoice,
            "max_subset_candidates": max_subset_candidates,
            "max_subset_size": max_subset_size,
            "default_currency": default_currency,
            "date_format": date_format,
            "as_of_date": ref_date.isoformat() if ref_date else None,
            "deduction_rates": [format(r, "f") for r in (deduction_rates or [])],
            "deduction_tolerance": fmt_report_amount(deduction_tolerance, ""),
        },
        input_summary={
            "invoices_total": len(invoices),
            "active_invoices": len(active_invs),
            "payments_total": len(payments),
            "repeated_invoice_rows_excluded": len(invoice_copies),
            "repeated_payment_rows_excluded": len(payment_copies),
            "matched_exact": matched_exact_count,
            "matched_split_or_batch": matched_split_count,
            "matched_net_of_deduction": matched_net_deduction_count,
            "partial_open_invoices": partial_open_count,
            "unapplied_credit_notes": unapplied_credit_notes_count,
            "unapplied_payment_reversals": unapplied_reversals_count,
            "unmatched_open_invoices": len(residual_invoices),
            "unmatched_payments": len(residual_payments),
            "ambiguous_subsets": ambiguous_subsets,
            "skipped_subset_limit": skipped_subset_limit,
            "early_payment_anomalies": early_payment_anomalies,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
        extra={
            "reconciliation_note": "Numerical matching does not prove vendor legitimacy or delivery of goods/services.",
            "join_diagnostics": {"unresolved_payment_rows_by_reason": dict(sorted(payment_link_issues.items()))},
            **({"contract_payment_timing": timing_summary} if timing_summary is not None else {}),
        },
    )
