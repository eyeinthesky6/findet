"""Line arithmetic, invoice footing, unit-rate, and quantity-vs-delivery verification."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from finmath import (
    decimal_median,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_decimal,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_id,
    parse_date,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    resolve_currency,
    vendor_key,
)


_QuantityScope = tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]


def _quantity_scopes(
    invoices: list[dict[str, Any]], orders: list[dict[str, Any]], receipts: list[dict[str, Any]],
) -> list[_QuantityScope]:
    """Use exact PO line references when every input row can be assigned."""
    tables = (invoices, orders, receipts)
    invoice_refs, order_refs, receipt_refs = ({row["line_ref"] for row in rows} for rows in tables)
    all_refs = invoice_refs | order_refs | receipt_refs
    if "" in all_refs or (order_refs and not (invoice_refs | receipt_refs) <= order_refs):
        return [("", invoices, orders, receipts)]
    groups: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]] = {
        ref: ([], [], []) for ref in sorted(all_refs)
    }
    for index, rows in enumerate(tables):
        for row in rows:
            groups[row["line_ref"]][index].append(row)
    return [(ref, inv, po, grn) for ref, (inv, po, grn) in groups.items()]


def _line_reference(row: dict[str, Any], *aliases: str) -> str:
    value = first_supplied(row, "po_line_id", "po_line_no", *aliases)
    return str(value).strip() if value is not None else ""


def _quantity_rates(rows: list[dict[str, Any]]) -> set[Decimal]:
    return {row["unit_price"] for row in rows if row["qty"] > 0}


def _select_po_baseline(po_rows: list[dict[str, Any]]) -> dict[str, Any]:
    pos_rows = sorted(
        [pr for pr in po_rows if pr["qty"] > Decimal("0") and pr["unit_price"] > Decimal("0")],
        key=lambda pr: (pr["currency"], pr["unit_price"], pr["qty"]),
    )
    if pos_rows:
        total_qty = sum((pr["qty"] for pr in pos_rows), Decimal("0"))
        weighted_price = sum((pr["qty"] * pr["unit_price"] for pr in pos_rows), Decimal("0")) / total_qty
        return {
            "row": pos_rows[0]["row"],
            "unit_price": weighted_price,
            "currency": pos_rows[0]["currency"],
            "contributors": pos_rows,
        }
    pos_price = sorted(
        [pr for pr in po_rows if pr["unit_price"] > Decimal("0")],
        key=lambda pr: (pr["currency"], pr["unit_price"]),
    )
    if pos_price:
        return pos_price[0]
    return sorted(po_rows, key=lambda pr: (pr["currency"], pr["unit_price"], pr["qty"]))[0]


def _select_rate_card(rc_list: list[dict[str, Any]], ref_date: date | None) -> dict[str, Any] | None:
    if not rc_list:
        return None
    undated = [rc for rc in rc_list if rc["effective_from"] is None and rc["effective_to"] is None]
    dated = [rc for rc in rc_list if rc["effective_from"] is not None or rc["effective_to"] is not None]
    if ref_date is not None:
        matched_dated = [
            rc for rc in dated
            if (rc["effective_from"] is None or ref_date >= rc["effective_from"])
            and (rc["effective_to"] is None or ref_date <= rc["effective_to"])
        ]
        if matched_dated:
            matched_dated.sort(
                key=lambda rc: (rc["effective_from"] or date.min, rc["effective_to"] or date.max),
                reverse=True,
            )
            return matched_dated[0]
        return undated[0] if undated else None
    if undated:
        return undated[0]
    distinct_terms = {(rc["currency"], rc["unit_price"]) for rc in rc_list}
    if len(distinct_terms) == 1:
        return rc_list[0]
    return None


_MIN_EARLIER_PURCHASES = 4
_PRICE_RISE_LIMIT = Decimal("1.10")


def _price_keeps_moving(prices: list[Decimal]) -> bool:
    """True for goods whose price changes from one purchase to the next, such as fresh produce, metal or fuel."""
    moves = sum(1 for before, after in zip(prices, prices[1:]) if abs(after - before) * 100 > before)
    return moves * 3 > len(prices) - 1


def _unit_price_rises(lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Compare each bill's unit price with the middle price this supplier charged earlier for the same item and unit."""
    purchases: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for line in lines:
        row = line["row"]
        item = line["item_norm"] or normalize_id(first_supplied(row, "item_name", "description", "item") or "")
        if item and line["vendor_key"] != "UNKNOWN" and line["date"] and line["qty"] > 0 and line["unit_price"] > 0:
            unit = str(first_supplied(row, "unit", "uom", "unit_of_measure") or "").strip().casefold()
            purchases[(line["vendor_key"], item, unit, line["currency"])].append(line)

    findings, lookalikes, compared = [], [], 0
    for (vkey, _, unit, cur), group in sorted(purchases.items()):
        ordered = sorted(group, key=lambda line: (line["date"], line["inv_norm"]))
        raised = []
        moving = False
        for line in ordered:
            earlier = [other for other in ordered if other["date"] < line["date"]]
            if len({other["inv_norm"] or other["date"] for other in earlier}) < _MIN_EARLIER_PURCHASES:
                continue
            compared += 1
            usual = decimal_median(other["unit_price"] for other in earlier)
            if line["unit_price"] <= usual * _PRICE_RISE_LIMIT:
                continue
            if _price_keeps_moving([other["unit_price"] for other in earlier]):
                moving = True
                continue
            raised.append((line, usual, earlier))
        if moving and not raised:
            lookalikes.append({
                "kind": "price_changes_with_each_purchase", "vendor_key": vkey, "item_code": ordered[0]["item_raw"] or ordered[0]["item_norm"],
                "reason": "This item's price has moved in most purchases, so one higher price is not unusual. Compare it with the market price for that day.",
                "citations": [make_citation(line["row"], f"unit price {fmt_report_amount(line['unit_price'], cur)}") for line in ordered[-5:]],
            })
        if not raised:
            continue
        first, usual, earlier = raised[0]
        row = first["row"]
        name = str(first_supplied(row, "item_name", "description", "item_code", "item") or "").strip()
        per_unit = f" per {unit}" if unit else ""
        extra = sum((line["qty"] * (line["unit_price"] - before) for line, before, _ in raised), Decimal("0"))
        findings.append({
            "kind": "unit_price_rise",
            "status": "unexplained_anomaly",
            "evidence_confidence": "medium",
            "invoice_id": first["inv_id"],
            "item_code": first["item_raw"],
            "vendor_key": vkey,
            "vendor_name": str(row.get("vendor_name") or "").strip(),
            "currency": cur,
            "usual_unit_price": fmt_report_amount(usual, cur),
            "new_unit_price": fmt_report_amount(first["unit_price"], cur),
            "excess_amount": fmt_report_amount(extra, cur),
            "calculation": (
                f"{name} cost {cur} {fmt_report_amount(first['unit_price'], cur)}{per_unit} on {first['date'].isoformat()}. "
                f"The middle price of {len(earlier)} earlier purchases from the same supplier was {fmt_report_amount(usual, cur)}, "
                f"so this is {quantize_money(first['unit_price'] / usual * 100 - 100)}% higher. "
                f"Across {len(raised)} bill line(s) above the usual price the difference is {cur} {fmt_report_amount(extra, cur)}. "
                "Check whether someone agreed the new price."
            ),
            "citations": [make_citation(line["row"], f"unit price {fmt_report_amount(line['unit_price'], cur)}") for line, _, _ in raised]
            + [make_citation(line["row"], f"earlier unit price {fmt_report_amount(line['unit_price'], cur)}") for line in earlier],
            "alternative_explanations": [
                "An agreed price revision, a smaller order without the bulk price, a better grade, or freight now included in the price.",
            ],
        })
    return findings, lookalikes, compared


def check_amount_qty_rate(
    invoice_lines: list[dict[str, Any]],
    *,
    invoices: list[dict[str, Any]] | None = None,
    po_lines: list[dict[str, Any]] | None = None,
    goods_receipts: list[dict[str, Any]] | None = None,
    rate_cards: list[dict[str, Any]] | None = None,
    amount_tolerance: Decimal = Decimal("0.01"),
    flag_underpricing: bool = False,
    flag_underbilled_delivery: bool = False,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Verify line math, footing, unit rates, and cumulative billed qty vs PO/delivery logs."""
    all_tables = [t for t in (invoice_lines, invoices, po_lines, goods_receipts, rate_cards) if t]
    warnings = [w for tbl in all_tables for w in detect_prompt_injection_markers(tbl)]
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    finding_seq = 0

    if not invoice_lines:
        coverage.append({"kind": "empty_invoice_lines", "detail": "No invoice line items supplied."})
        return make_check_result(
            check_name="discrepancies",
            parameters={},
            input_summary={"invoice_lines": 0},
            findings=[],
            lookalikes_filtered=[],
            coverage_limitations=coverage,
            untrusted_text_warnings=warnings,
        )

    owners_by_item: dict[tuple[str, str], set[str]] = defaultdict(set)
    for table in (invoice_lines, po_lines or [], goods_receipts or []):
        for row in table:
            po_key = normalize_id(row.get("po_id") or "")
            owner = vendor_key(row)
            if po_key and owner != "UNKNOWN":
                owners_by_item[(po_key, normalize_id(row.get("item_code") or ""))].add(owner)
    shared_items = {key for key, owners in owners_by_item.items() if len(owners) > 1}

    # Ownerless exports can still join by PO and item when that pair has at most one known owner.
    def scoped_item(po_key: str, item_key: str, owner: str) -> tuple[str, str, str]:
        return (po_key, item_key, owner if (po_key, item_key) in shared_items else "UNKNOWN")

    ambiguous_orders: set[tuple[str, str]] = set()
    po_index: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in po_lines or []:
        po_key = normalize_id(row.get("po_id") or "")
        item_key = normalize_id(row.get("item_code") or "")
        if po_key:
            owner = vendor_key(row)
            if owner == "UNKNOWN" and (po_key, item_key) in shared_items:
                ambiguous_orders.add((po_key, item_key))
                continue
            po_index[scoped_item(po_key, item_key, owner)].append(
                {
                    "row": row,
                    "qty": parse_decimal(row.get("qty"), field_name="po_line.qty"),
                    "unit_price": parse_decimal(row.get("unit_price"), field_name="po_line.unit_price"),
                    "currency": resolve_currency(row, default_currency),
                    "line_ref": _line_reference(row, "line_no"),
                }
            )

    rate_index: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rate_cards or []:
        vkey = vendor_key(row)
        item_key = normalize_id(row.get("item_code") or "")
        if vkey != "UNKNOWN" and item_key:
            rate_index[(vkey, item_key)].append(
                {
                    "row": row,
                    "unit_price": parse_decimal(row.get("unit_price"), field_name="rate_card.unit_price"),
                    "currency": resolve_currency(row, default_currency),
                    "effective_from": parse_date(row["effective_from"], field_name="rate_card.effective_from", fmt=date_format)
                    if str(row.get("effective_from") or "").strip()
                    else None,
                    "effective_to": parse_date(row["effective_to"], field_name="rate_card.effective_to", fmt=date_format)
                    if str(row.get("effective_to") or "").strip()
                    else None,
                }
            )

    ambiguous_receipts: set[tuple[str, str]] = set()
    grn_index: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in goods_receipts or []:
        po_key = normalize_id(row.get("po_id") or "")
        item_key = normalize_id(row.get("item_code") or "")
        if po_key:
            owner = vendor_key(row)
            if owner == "UNKNOWN" and (po_key, item_key) in shared_items:
                ambiguous_receipts.add((po_key, item_key))
                continue
            qty_raw = row.get("received_qty") if row.get("received_qty") not in (None, "") else row.get("qty")
            grn_dt = parse_date(row["date"], field_name="grn.date", fmt=date_format) if str(row.get("date") or "").strip() else None
            grn_index[scoped_item(po_key, item_key, owner)].append(
                {
                    "row": row,
                    "qty": parse_decimal(qty_raw, field_name="grn.received_qty"),
                    "po_raw": str(row.get("po_id") or "").strip(),
                    "item_raw": str(row.get("item_code") or "").strip(),
                    "vendor_key": owner,
                    "currency": resolve_currency(row, default_currency, allow_unspecified=True),
                    "date": grn_dt,
                    "line_ref": _line_reference(row),
                }
            )

    # Parse invoice lines and run Check 1 (line arithmetic) + Check 3 (rate variance)
    lines_by_invoice: dict[str, list[dict[str, Any]]] = defaultdict(list)
    lines_by_po_item: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    po_currency_mismatch_emitted: set[tuple[str, str, str]] = set()
    ambiguous_invoices: set[tuple[str, str]] = set()
    discounts_observed = 0
    derived_unit_price_count = 0

    unresolved_po_rates = 0
    without_agreed_rate: list[dict[str, Any]] = []
    for row in invoice_lines:
        inv_id = str(row.get("invoice_id") or row.get("invoice_no") or "").strip()
        inv_norm = normalize_id(inv_id)
        po_norm = normalize_id(row.get("po_id") or "")
        item_norm = normalize_id(row.get("item_code") or "")
        vkey = vendor_key(row)
        purchase_item = (po_norm, item_norm)
        owned_item = scoped_item(po_norm, item_norm, vkey)
        ambiguous_owner = vkey == "UNKNOWN" and purchase_item in shared_items
        cur = resolve_currency(row, default_currency)
        qty = parse_decimal(row.get("qty"), field_name="line.qty")
        tax = parse_optional_decimal(row.get("tax_amount"), field_name="line.tax_amount")
        line_total = parse_decimal(row.get("line_total"), field_name="line.line_total")
        raw_up = row.get("unit_price")
        unit_price_derived = False
        if raw_up is None or str(raw_up).strip() == "":
            if qty != Decimal("0"):
                unit_price = (line_total - tax) / qty
                unit_price_derived = True
                derived_unit_price_count += 1
            else:
                unit_price = Decimal("0")
                unit_price_derived = True
        else:
            unit_price = parse_decimal(raw_up, field_name="line.unit_price")
        line_date = parse_date(row["date"], field_name="line.date", fmt=date_format) if str(row.get("date") or "").strip() else None

        parsed_line = {
            "row": row,
            "inv_id": inv_id,
            "inv_norm": inv_norm,
            "po_norm": po_norm,
            "po_raw": str(row.get("po_id") or "").strip(),
            "item_norm": item_norm,
            "item_raw": str(row.get("item_code") or "").strip(),
            "vendor_key": vkey,
            "currency": cur,
            "qty": qty,
            "unit_price": unit_price,
            "tax": tax,
            "line_total": line_total,
            "date": line_date,
            "line_ref": _line_reference(row),
        }
        if inv_norm:
            lines_by_invoice[inv_norm].append(parsed_line)
        if po_norm and qty != Decimal("0"):
            if ambiguous_owner:
                ambiguous_invoices.add(purchase_item)
            else:
                lines_by_po_item[owned_item].append(parsed_line)

        # 1. Line arithmetic check (skipped when unit_price was derived algebraically from line_total)
        expected_total = qty * unit_price + tax
        math_diff = line_total - expected_total
        if (not unit_price_derived) and abs(math_diff) > amount_tolerance:
            finding_seq += 1
            findings.append(
                {
                    "id": f"DSC-{finding_seq:03d}",
                    "kind": "line_arithmetic_discrepancy",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "invoice_id": inv_id,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(abs(math_diff), cur),
                    "calculation": (
                        f"Line {row.get('line_no', '?')} of {inv_id}: {fmt_decimal(qty)} * {fmt_report_amount(unit_price, cur)} + "
                        f"{fmt_report_amount(tax, cur)} = {fmt_report_amount(expected_total, cur)}, but line_total is {fmt_report_amount(line_total, cur)} "
                        f"(diff = {fmt_report_amount(math_diff, cur)})."
                    ),
                    "citations": [make_citation(row, f"line_no={row.get('line_no', '?')}")],
                    "alternative_explanations": [
                        "Unlisted surcharge, freight, or rounding discount applied directly to line_total.",
                    ],
                }
            )

        # 3. Rate check vs PO line or rate card
        if qty <= Decimal("0"):
            continue
        ref_entry = None
        ref_source = ""
        po_list = po_index.get(owned_item, []) if purchase_item not in ambiguous_orders else []
        po_line_ref = parsed_line["line_ref"]
        if po_list and po_line_ref:
            po_list = [entry for entry in po_list if entry["line_ref"] == po_line_ref]
            if not po_list:
                unresolved_po_rates += 1
                continue
        if po_list:
            po_curs = sorted({pr["currency"] for pr in po_list if pr.get("currency")})
            if len(po_curs) > 1:
                if owned_item not in po_currency_mismatch_emitted:
                    po_currency_mismatch_emitted.add(owned_item)
                    cur_list = ", ".join(po_curs)
                    sorted_po = sorted(po_list, key=lambda pr: (pr["currency"], pr["unit_price"], pr["qty"]))
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"DSC-{finding_seq:03d}",
                            "kind": "currency_mismatch",
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "po_id": parsed_line["po_raw"] or po_norm,
                            "item_code": parsed_line["item_raw"] or item_norm,
                            "vendor_key": vkey,
                            "currency": po_curs[0],
                            "calculation": (
                                f"PO lines for ({po_norm}, {item_norm}) mix multiple currencies ({cur_list}); "
                                "refusing to blend cross-currency unit rates."
                            ),
                            "citations": [
                                make_citation(r["row"], f"PO currency={r['currency']}") for r in sorted_po[:4]
                            ],
                            "alternative_explanations": [
                                "Purchase order issued in foreign currency while freight or surcharge line used local INR.",
                            ],
                        }
                    )
            elif len({entry["unit_price"] for entry in po_list if entry["qty"] > 0 and entry["unit_price"] > 0}) > 1:
                unresolved_po_rates += 1
            else:
                ref_entry = _select_po_baseline(po_list)
                ref_source = "PO line"
        elif (vkey, item_norm) in rate_index:
            ref_entry = _select_rate_card(rate_index[(vkey, item_norm)], line_date)
            if ref_entry is not None:
                ref_source = "contract rate card"

        if ref_entry is None and not po_list:
            without_agreed_rate.append(parsed_line)
        if ref_entry is not None and ref_entry["currency"] != cur:
            finding_seq += 1
            findings.append(
                {
                    "id": f"DSC-{finding_seq:03d}",
                    "kind": "currency_mismatch",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "invoice_id": inv_id,
                    "po_id": parsed_line["po_raw"],
                    "item_code": parsed_line["item_raw"],
                    "vendor_key": vkey,
                    "currency": cur,
                    "calculation": (
                        f"Invoice line currency {cur} disagrees with {ref_source} currency "
                        f"{ref_entry['currency']} for {parsed_line['item_raw']}."
                    ),
                    "citations": [
                        make_citation(row, f"line currency={cur}"),
                        make_citation(ref_entry["row"], f"{ref_source} currency={ref_entry['currency']}"),
                    ],
                    "alternative_explanations": [
                        "Foreign-currency billing conversion applied outside line currency column.",
                    ],
                }
            )
        elif ref_entry is not None and ref_entry["currency"] == cur:
            contracted_price = ref_entry["unit_price"]
            rate_diff = unit_price - contracted_price
            line_impact = qty * rate_diff
            rate_sources = [
                make_citation(entry["row"], f"{ref_source} rate {fmt_report_amount(entry['unit_price'], cur)}")
                for entry in ref_entry.get("contributors", [ref_entry])
            ] if line_impact > amount_tolerance or (flag_underpricing and line_impact < -amount_tolerance) else []
            if line_impact > amount_tolerance:
                overbill = line_impact
                finding_seq += 1
                findings.append(
                    {
                        "id": f"DSC-{finding_seq:03d}",
                        "kind": "rate_overbilling",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "invoice_id": inv_id,
                        "po_id": parsed_line["po_raw"],
                        "item_code": parsed_line["item_raw"],
                        "vendor_key": vkey,
                        "currency": cur,
                        "excess_amount": fmt_report_amount(overbill, cur),
                        "calculation": (
                            f"Billed unit price {cur} {fmt_report_amount(unit_price, cur)} vs {ref_source} {fmt_report_amount(contracted_price, cur)} "
                            f"for {fmt_decimal(qty)} units of {parsed_line['item_raw']}: "
                            f"{fmt_decimal(qty)} * ({fmt_report_amount(unit_price, cur)} - {fmt_report_amount(contracted_price, cur)}) = {fmt_report_amount(overbill, cur)}."
                        ),
                        "citations": [make_citation(row, f"billed rate {fmt_report_amount(unit_price, cur)}")] + rate_sources,
                        "alternative_explanations": [
                            "Approved price revision, emergency expedite fee, or specification upgrade not yet updated in PO/rate card.",
                        ],
                    }
                )
            elif line_impact < -amount_tolerance:
                discounts_observed += 1
                if flag_underpricing:
                    underbill = abs(line_impact)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"DSC-{finding_seq:03d}",
                            "kind": "rate_underpricing_vs_price_list",
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "invoice_id": inv_id,
                            "item_code": parsed_line["item_raw"],
                            "vendor_key": vkey,
                            "currency": cur,
                            "excess_amount": fmt_report_amount(underbill, cur),
                            "calculation": (
                                f"Billed unit price {cur} {fmt_report_amount(unit_price, cur)} vs {ref_source} {fmt_report_amount(contracted_price, cur)} "
                                f"for {fmt_decimal(qty)} units: revenue variance = "
                                f"{fmt_decimal(qty)} * ({fmt_report_amount(contracted_price, cur)} - {fmt_report_amount(unit_price, cur)}) = {fmt_report_amount(underbill, cur)}."
                            ),
                            "citations": [make_citation(row, f"billed rate {fmt_report_amount(unit_price, cur)}")] + rate_sources,
                            "alternative_explanations": [
                                "Approved promotional discount, volume tier rebate, or management-authorized price concession.",
                            ],
                        }
                    )

    price_rises, price_lookalikes, prices_compared = _unit_price_rises(without_agreed_rate)
    lookalikes.extend(price_lookalikes)
    for rise in price_rises:
        finding_seq += 1
        findings.append({"id": f"DSC-{finding_seq:03d}", **rise})

    # 2. Invoice header footing check
    if invoices is not None:
        header_vendors: dict[str, set[str]] = defaultdict(set)
        for header in invoices:
            key = vendor_key(header)
            if key != "UNKNOWN":
                for field in ("invoice_id", "invoice_no"):
                    header_vendors[normalize_id(header.get(field) or "")].add(key)
        ambiguous_headers = 0
        for inv_row in invoices:
            raw_inv_id = str(inv_row.get("invoice_id") or inv_row.get("invoice_no") or "").strip()
            inv_norm = normalize_id(raw_inv_id)
            if not inv_norm or inv_norm not in lines_by_invoice:
                alt_norm = normalize_id(inv_row.get("invoice_no") or "")
                inv_norm = alt_norm if (alt_norm and alt_norm in lines_by_invoice) else ""
            if not inv_norm:
                continue
            inv_id = raw_inv_id or str(inv_row.get("invoice_no") or "").strip()
            candidates = lines_by_invoice[inv_norm]
            owner = vendor_key(inv_row)
            known_owners = {line["vendor_key"] for line in candidates if line["vendor_key"] != "UNKNOWN"} | header_vendors[inv_norm]
            inv_line_list = candidates if len(known_owners) <= 1 else [
                line for line in candidates if owner != "UNKNOWN" and line["vendor_key"] == owner
            ]
            if not inv_line_list or (len(known_owners) > 1 and any(line["vendor_key"] == "UNKNOWN" for line in candidates)):
                ambiguous_headers += 1
                continue
            header_total = parse_decimal(inv_row.get("amount"), field_name="invoice.amount")
            cur = resolve_currency(inv_row, default_currency)
            mismatched_cur_lines = [ln for ln in inv_line_list if ln["currency"] != cur]
            if mismatched_cur_lines:
                finding_seq += 1
                findings.append(
                    {
                        "id": f"DSC-{finding_seq:03d}",
                        "kind": "currency_mismatch",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "invoice_id": inv_id,
                        "currency": cur,
                        "calculation": (
                            f"Invoice {inv_id} header currency {cur} differs from line currency "
                            f"{mismatched_cur_lines[0]['currency']} across {len(mismatched_cur_lines)} line(s)."
                        ),
                        "citations": [make_citation(inv_row, f"header currency={cur}")]
                        + [make_citation(ln["row"], f"line currency={ln['currency']}") for ln in mismatched_cur_lines],
                        "alternative_explanations": [
                            "Multi-currency invoice exported using unconverted transaction-line currency codes.",
                        ],
                    }
                )
                continue
            lines_sum = sum((ln["line_total"] for ln in inv_line_list), Decimal("0"))
            diff = header_total - lines_sum
            if abs(diff) > amount_tolerance:
                finding_seq += 1
                findings.append(
                    {
                        "id": f"DSC-{finding_seq:03d}",
                        "kind": "invoice_footing_discrepancy",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "invoice_id": inv_id,
                        "currency": cur,
                        "excess_amount": fmt_report_amount(abs(diff), cur),
                        "calculation": (
                            f"Invoice {inv_id} header total {cur} {fmt_report_amount(header_total, cur)} differs from sum of lines "
                            f"{fmt_report_amount(lines_sum, cur)} by {fmt_report_amount(diff, cur)}."
                        ),
                        "citations": [make_citation(inv_row, "header total")]
                        + [make_citation(ln["row"], f"line_total={fmt_report_amount(ln['line_total'], cur)}") for ln in inv_line_list],
                        "alternative_explanations": [
                            "Header-level freight, handling charge, or tax rounding not broken out as a line item.",
                        ],
                    }
                )

        if ambiguous_headers:
            coverage.append({
                "kind": "ambiguous_invoice_line_ownership",
                "detail": f"Could not uniquely assign line rows for {ambiguous_headers} invoice header(s).",
            })

    # 4. Cumulative quantity check vs Goods Receipts and POs (multi-shipment aware)
    qty_tol = Decimal("0.0001")
    all_po_item_keys = sorted(set(lines_by_po_item.keys()) | set(grn_index.keys()))
    comparisons: list[tuple[str, bool, _QuantityScope]] = []
    for owned_item in all_po_item_keys:
        po_key, item_key, owner = owned_item
        purchase_item = (po_key, item_key)
        if purchase_item in ambiguous_invoices:
            continue
        inv_lines = lines_by_po_item.get(owned_item, [])
        grn_rows = grn_index.get(owned_item, []) if purchase_item not in ambiguous_receipts else []
        po_rows = po_index.get(owned_item, []) if purchase_item not in ambiguous_orders else []

        # Currency consistency check across matched PO/GRN/invoice records
        if owned_item in po_currency_mismatch_emitted:
            continue
        seen_curs = {
            r["currency"]
            for grp in (inv_lines, po_rows, grn_rows)
            for r in grp
            if r.get("currency") and r["currency"] != "UNSPECIFIED"
        }
        if len(seen_curs) > 1 and (inv_lines or grn_rows):
            rep_any = (inv_lines or po_rows or grn_rows)[0]
            cur_list = ", ".join(sorted(seen_curs))
            finding_seq += 1
            findings.append(
                {
                    "id": f"DSC-{finding_seq:03d}",
                    "kind": "currency_mismatch",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "po_id": rep_any.get("po_raw") or po_key,
                    "item_code": rep_any.get("item_raw") or item_key,
                    "vendor_key": owner if purchase_item in shared_items else rep_any.get("vendor_key", "UNKNOWN"),
                    "currency": next(iter(sorted(seen_curs))),
                    "calculation": (
                        f"PO/GRN/invoice records for ({po_key}, {item_key}) mix multiple currencies: {cur_list}."
                    ),
                    "citations": [make_citation(r["row"], f"currency={r['currency']}") for grp in (inv_lines, po_rows, grn_rows) for r in grp[:2]],
                    "alternative_explanations": [
                        "Purchase order issued in foreign currency while domestic freight or local invoicing used INR.",
                    ],
                }
            )
            continue

        # Missing receipt references must not block comparisons with the ordered quantities.
        for compare_po, receipts in ((False, grn_rows), (True, [])):
            if (compare_po and not (po_rows and inv_lines)) or (not compare_po and not receipts):
                continue
            scopes = _quantity_scopes(inv_lines, po_rows, receipts)
            refs = {row["line_ref"] for rows in (inv_lines, po_rows, receipts) for row in rows if row["line_ref"]}
            rates = _quantity_rates(po_rows or inv_lines)
            if scopes and not scopes[0][0] and (len(refs) > 1 or len(rates) > 1):
                coverage.append({
                    "kind": "purchase_order_quantity_line_scope_unresolved" if compare_po else "purchase_delivery_line_scope_unresolved",
                    "po_id": po_key, "item_code": item_key,
                    "detail": "Supply the PO line reference for each row to compare quantities by line and value differences at the agreed rates.",
                })
            comparisons.extend((item_key, compare_po, scope) for scope in scopes)

    for item_key, compare_po, (line_ref, inv_lines, po_rows, grn_rows) in comparisons:
        billed_qty = sum((ln["qty"] for ln in inv_lines), Decimal("0"))
        recv_qty = sum((gr["qty"] for gr in grn_rows), Decimal("0"))
        po_qty = sum((pr["qty"] for pr in po_rows), Decimal("0"))
        rep_inv = next((ln for ln in inv_lines if ln["qty"] > Decimal("0")), inv_lines[0]) if inv_lines else None
        rates = _quantity_rates(po_rows or inv_lines)
        reference_price = next(iter(rates)) if len(rates) == 1 else None
        line_label = f" line {line_ref}" if line_ref else ""

        if not compare_po and line_ref and billed_qty > qty_tol and not grn_rows and rep_inv is not None:
            coverage.append({
                "kind": "purchase_delivery_receipt_missing_for_line", "po_id": rep_inv["po_raw"],
                "po_line_id": line_ref, "item_code": rep_inv["item_raw"],
                "detail": f"No receipt in the supplied export links to billed PO line {line_ref}.",
                "citations": [make_citation(ln["row"]) for ln in inv_lines],
            })
        if grn_rows and inv_lines and rep_inv is not None:
            if abs(billed_qty - recv_qty) <= qty_tol and len(rates) <= 1 and (len(inv_lines) > 1 or len(grn_rows) > 1):
                lookalikes.append(
                    {
                        "kind": "multi_shipment_partial_billing",
                        "po_id": rep_inv["po_raw"],
                        "item_code": rep_inv["item_raw"],
                        "total_qty": fmt_decimal(billed_qty),
                        "invoice_line_count": len(inv_lines),
                        "grn_count": len(grn_rows),
                        "reason": "Cumulative billed quantity across split invoices matches cumulative delivered quantity.",
                        "citations": [make_citation(ln["row"]) for ln in inv_lines] + [make_citation(gr["row"]) for gr in grn_rows],
                    }
                )
            elif billed_qty > recv_qty + qty_tol:
                excess_qty = billed_qty - recv_qty
                cur = rep_inv["currency"]
                impact = excess_qty * reference_price if reference_price is not None else None
                valuation = (
                    f" * {cur} {fmt_report_amount(reference_price, cur)} = {fmt_report_amount(impact, cur)}."
                    if reference_price is not None and impact is not None else ". The monetary amount needs line-level rates and quantities."
                )
                finding_seq += 1
                findings.append(
                    {
                        "id": f"DSC-{finding_seq:03d}",
                        "kind": "quantity_overbilling_vs_delivery",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "po_id": rep_inv["po_raw"],
                        "po_line_id": line_ref or None,
                        "item_code": rep_inv["item_raw"],
                        "vendor_key": rep_inv["vendor_key"],
                        "currency": cur,
                        "excess_qty": fmt_decimal(excess_qty),
                        "excess_amount": fmt_report_amount(impact, cur) if impact is not None else None,
                        "calculation": (
                            f"PO {rep_inv['po_raw']}{line_label} item {rep_inv['item_raw']}: cumulative billed qty "
                            f"{fmt_decimal(billed_qty)} exceeds delivered GRN qty {fmt_decimal(recv_qty)} by "
                            f"{fmt_decimal(excess_qty)} units{valuation}"
                        ),
                        "citations": [make_citation(ln["row"], f"billed qty={fmt_decimal(ln['qty'])}") for ln in inv_lines]
                        + [make_citation(gr["row"], f"received qty={fmt_decimal(gr['qty'])}") for gr in grn_rows]
                        + [make_citation(entry["row"], f"PO rate={fmt_report_amount(entry['unit_price'], cur)}") for entry in po_rows],
                        "alternative_explanations": [
                            "Remaining shipment still in transit or goods receipt posted under a different PO/reference.",
                            "Advance milestone billing permitted under supplier contract.",
                        ],
                    }
                )
            elif flag_underbilled_delivery and recv_qty > billed_qty + qty_tol:
                unbilled_qty = recv_qty - billed_qty
                cur = rep_inv["currency"]
                impact = unbilled_qty * reference_price if reference_price is not None else None
                valuation = (
                    f" * {cur} {fmt_report_amount(reference_price, cur)} = {fmt_report_amount(impact, cur)}."
                    if reference_price is not None and impact is not None else ". The monetary amount needs line-level rates and quantities."
                )
                finding_seq += 1
                findings.append(
                    {
                        "id": f"DSC-{finding_seq:03d}",
                        "kind": "unbilled_delivered_quantity",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "po_id": rep_inv["po_raw"],
                        "po_line_id": line_ref or None,
                        "item_code": rep_inv["item_raw"],
                        "vendor_key": rep_inv["vendor_key"],
                        "currency": cur,
                        "unbilled_qty": fmt_decimal(unbilled_qty),
                        "excess_amount": fmt_report_amount(impact, cur) if impact is not None else None,
                        "calculation": (
                            f"Order {rep_inv['po_raw']}{line_label} item {rep_inv['item_raw']}: delivered qty "
                            f"{fmt_decimal(recv_qty)} exceeds billed qty {fmt_decimal(billed_qty)} by "
                            f"{fmt_decimal(unbilled_qty)} units{valuation}"
                        ),
                        "citations": [make_citation(gr["row"], f"dispatched qty={fmt_decimal(gr['qty'])}") for gr in grn_rows]
                        + [make_citation(ln["row"], f"billed qty={fmt_decimal(ln['qty'])}") for ln in inv_lines]
                        + [make_citation(entry["row"], f"PO rate={fmt_report_amount(entry['unit_price'], cur)}") for entry in po_rows],
                        "alternative_explanations": [
                            "Timing cutoff where the final shipment was invoiced in the next billing cycle.",
                            "Free-of-charge warranty replacement or quality-shortage credit.",
                        ],
                    }
                )
        elif flag_underbilled_delivery and grn_rows and not inv_lines and recv_qty > qty_tol:
            po_raw = grn_rows[0]["po_raw"]
            item_raw = grn_rows[0]["item_raw"]
            vkey = grn_rows[0]["vendor_key"]
            rc_list = rate_index.get((vkey, item_key), [])
            grn_date = next((gr.get("date") for gr in grn_rows if gr.get("date") is not None), None)
            rc_entry = _select_rate_card(rc_list, grn_date)
            po_base = next((row for row in po_rows if row["qty"] > 0), None) if reference_price is not None else None
            if po_rows and po_base is None:
                rc_entry = None
            cur = grn_rows[0]["currency"]
            if cur == "UNSPECIFIED":
                cur = po_base["currency"] if po_base is not None else (rc_entry["currency"] if rc_entry is not None else "UNSPECIFIED")
            rate_source = next((entry for entry in (po_base, rc_entry) if entry is not None and entry["currency"] == cur), None)
            ref_price = (
                rate_source["unit_price"]
                if rate_source is not None and cur != "UNSPECIFIED"
                and all(gr["currency"] in {cur, "UNSPECIFIED"} for gr in grn_rows)
                else None
            )
            impact_val = recv_qty * ref_price if ref_price is not None else None
            finding_seq += 1
            findings.append(
                {
                    "id": f"DSC-{finding_seq:03d}",
                    "kind": "unbilled_delivered_quantity",
                    "status": "verified_discrepancy" if ref_price is not None else "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "po_id": po_raw,
                    "po_line_id": line_ref or None,
                    "item_code": item_raw,
                    "vendor_key": vkey,
                    "currency": cur,
                    "unbilled_qty": fmt_decimal(recv_qty),
                    "excess_amount": fmt_report_amount(impact_val, cur) if impact_val is not None else None,
                    "calculation": (
                        f"Order {po_raw}{line_label} item {item_raw}: delivered qty {fmt_decimal(recv_qty)} has zero billed invoice lines"
                        + (
                            f" ({fmt_decimal(recv_qty)} * {cur} {fmt_report_amount(ref_price, cur)} = {fmt_report_amount(impact_val, cur)})."
                            if ref_price is not None and impact_val is not None
                            else "."
                        )
                    ),
                    "citations": [make_citation(gr["row"], f"dispatched qty={fmt_decimal(gr['qty'])}, unbilled") for gr in grn_rows]
                    + ([make_citation(rate_source["row"], "same-currency valuation baseline")] if ref_price is not None and rate_source is not None else []),
                    "alternative_explanations": [
                        "Timing cutoff where the delivery was invoiced in the subsequent accounting period.",
                        "Free-of-charge warranty replacement, sample, or internal transfer.",
                    ],
                }
            )

        if compare_po and po_rows and inv_lines and rep_inv is not None and billed_qty > po_qty + qty_tol:
            excess_qty = billed_qty - po_qty
            cur = rep_inv["currency"]
            impact = excess_qty * reference_price if reference_price is not None else None
            valuation = f" = {cur} {fmt_report_amount(impact, cur)}." if impact is not None else ". The monetary amount needs line-level rates and quantities."
            finding_seq += 1
            findings.append(
                {
                    "id": f"DSC-{finding_seq:03d}",
                    "kind": "quantity_overbilling_vs_po",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "po_id": rep_inv["po_raw"],
                    "po_line_id": line_ref or None,
                    "item_code": rep_inv["item_raw"],
                    "vendor_key": rep_inv["vendor_key"],
                    "currency": cur,
                    "excess_qty": fmt_decimal(excess_qty),
                    "excess_amount": fmt_report_amount(impact, cur) if impact is not None else None,
                    "calculation": (
                        f"PO {rep_inv['po_raw']}{line_label} item {rep_inv['item_raw']}: billed qty {fmt_decimal(billed_qty)} "
                        f"> PO qty {fmt_decimal(po_qty)} by {fmt_decimal(excess_qty)} units{valuation}"
                    ),
                    "citations": [make_citation(ln["row"]) for ln in inv_lines] + [make_citation(pr["row"]) for pr in po_rows],
                    "alternative_explanations": [
                        "Approved PO quantity amendment not exported in the original PO table.",
                    ],
                }
            )

    ambiguous_items = ambiguous_invoices | ambiguous_orders | ambiguous_receipts
    if ambiguous_items:
        coverage.append({
            "kind": "ambiguous_purchase_item_ownership",
            "count": len(ambiguous_items),
            "detail": (
                "A PO and item pair has multiple known vendors and some rows omit vendor identity. "
                "Affected comparisons were skipped until those rows can be assigned to a vendor."
            ),
            "invoice_items": len(ambiguous_invoices),
            "purchase_order_items": len(ambiguous_orders),
            "goods_receipt_items": len(ambiguous_receipts),
        })
    if unresolved_po_rates:
        coverage.append({"kind": "purchase_order_rate_scope_unresolved", "count": unresolved_po_rates, "detail": "Supply a unique PO line reference and its agreed rate for invoice lines with unmatched or conflicting purchase-order rates."})
    if goods_receipts is None:
        coverage.append(
            {
                "kind": "no_goods_receipts_supplied",
                "detail": "Quantity checks could not verify billed quantities against independent delivery receipts.",
            }
        )
    if po_lines is None and rate_cards is None:
        coverage.append(
            {
                "kind": "no_rate_baseline_supplied",
                "detail": "No PO lines or rate cards supplied; unit-rate overbilling could not be verified. "
                          f"{prices_compared} line(s) had at least {_MIN_EARLIER_PURCHASES} earlier purchases of the same item from the same supplier and were compared with the usual price instead.",
            }
        )
    if derived_unit_price_count > 0:
        coverage.append(
            {
                "kind": "unit_price_derived_from_line_total",
                "count": derived_unit_price_count,
                "detail": (
                    f"{derived_unit_price_count} line(s) omitted explicit unit_price; derived (line_total - tax) / qty "
                    "so PO rate and GRN delivery checks still run while line-math check was skipped."
                ),
            }
        )

    return make_check_result(
        check_name="discrepancies",
        parameters={
            "amount_tolerance": fmt_report_amount(amount_tolerance, ""),
            "flag_underpricing": flag_underpricing,
            "flag_underbilled_delivery": flag_underbilled_delivery,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "invoice_lines": len(invoice_lines),
            "invoices": len(invoices) if invoices is not None else None,
            "po_lines": len(po_lines) if po_lines is not None else None,
            "goods_receipts": len(goods_receipts) if goods_receipts is not None else None,
            "rate_cards": len(rate_cards) if rate_cards is not None else None,
            "rate_discounts_observed": discounts_observed,
            "lines_compared_with_earlier_prices": prices_compared,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
