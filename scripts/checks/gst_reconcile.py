"""GSTR-2B vs. Purchase Register Input Tax Credit (ITC) reconciliation."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from finmath import (
    detect_prompt_injection_markers,
    fmt_money,
    is_credit_or_reversal,
    load_records,
    make_check_result,
    make_citation,
    normalize_id,
    parse_optional_decimal,
    record_id_of,
    resolve_currency,
)

_GSTIN_RE = re.compile(r"^(0[1-9]|[12][0-9]|3[0-8])[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")


def _inv_numeric_tail(inv_no: str) -> str:
    match = _TRAILING_DIGITS_RE.search((inv_no or "").strip())
    if not match:
        return ""
    return match.group(1).lstrip("0") or match.group(1)


def _is_valid_gstin(gstin: str) -> bool:
    return bool(_GSTIN_RE.match((gstin or "").strip().upper()))


def _extract_gstr2b_amounts(
    entry: dict[str, Any], prefix: str
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    txval = parse_optional_decimal(entry.get("txval"), f"{prefix}.txval")
    igst = parse_optional_decimal(entry.get("igst"), f"{prefix}.igst")
    cgst = parse_optional_decimal(entry.get("cgst"), f"{prefix}.cgst")
    sgst = parse_optional_decimal(entry.get("sgst"), f"{prefix}.sgst")
    cess = parse_optional_decimal(entry.get("cess"), f"{prefix}.cess")
    itms = entry.get("itms") or []
    if itms and txval == Decimal("0") and (igst + cgst + sgst + cess) == Decimal("0"):
        for itm in itms:
            det = itm.get("itm_det") if isinstance(itm.get("itm_det"), dict) else itm
            txval += parse_optional_decimal(det.get("txval"), f"{prefix}.itm.txval")
            igst += parse_optional_decimal(det.get("igst"), f"{prefix}.itm.igst")
            cgst += parse_optional_decimal(det.get("cgst"), f"{prefix}.itm.cgst")
            sgst += parse_optional_decimal(det.get("sgst"), f"{prefix}.itm.sgst")
            cess += parse_optional_decimal(det.get("cess"), f"{prefix}.itm.cess")
    return txval, igst, cgst, sgst, cess


def load_gstr2b_records(path: str | Path) -> list[dict[str, Any]]:
    """Load either flat CSV/JSON tables or native nested GST Portal GSTR-2B JSON exports."""
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(f"GSTR-2B file not found: {src}")
    if src.suffix.lower() != ".json":
        return load_records(src)

    parsed = json.loads(src.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    if isinstance(parsed, list):
        return load_records(src)
    if not isinstance(parsed, dict):
        raise ValueError(f"Unsupported GSTR-2B JSON structure in '{src}'.")

    docdata = parsed.get("data", {}).get("docdata") if isinstance(parsed.get("data"), dict) else parsed.get("docdata", parsed)
    rows: list[dict[str, Any]] = []

    for s_idx, sup in enumerate(docdata.get("b2b") or []):
        ctin = str(sup.get("ctin") or "").strip().upper()
        trdnm = str(sup.get("trdnm") or sup.get("cname") or "").strip()
        for i_idx, inv in enumerate(sup.get("inv") or []):
            txval, igst, cgst, sgst, cess = _extract_gstr2b_amounts(inv, "gstr2b")
            rows.append(
                {
                    "supplier_gstin": ctin,
                    "vendor_name": trdnm,
                    "doc_type": "invoice",
                    "invoice_no": str(inv.get("inum") or "").strip(),
                    "date": str(inv.get("idt") or "").strip(),
                    "invoice_value": str(inv.get("val") or ""),
                    "taxable_value": format(txval, "f"),
                    "igst": format(igst, "f"),
                    "cgst": format(cgst, "f"),
                    "sgst": format(sgst, "f"),
                    "cess": format(cess, "f"),
                    "itcavl": str(inv.get("itcavl") or "Y").strip().upper(),
                    "itc_reason": str(inv.get("rsn") or "").strip(),
                    "currency": "INR",
                    "_source_file": src.name,
                    "_source_row": f"b2b[{s_idx}].inv[{i_idx}]",
                }
            )

    for s_idx, sup in enumerate(docdata.get("cdnr") or []):
        ctin = str(sup.get("ctin") or "").strip().upper()
        trdnm = str(sup.get("trdnm") or sup.get("cname") or "").strip()
        for n_idx, nt in enumerate(sup.get("nt") or []):
            ntty = str(nt.get("ntty") or "C").strip().upper()
            doc_type = "debit_note" if ntty == "D" else "credit_note"
            txval, igst, cgst, sgst, cess = _extract_gstr2b_amounts(nt, "gstr2b.cdnr")
            rows.append(
                {
                    "supplier_gstin": ctin,
                    "vendor_name": trdnm,
                    "doc_type": doc_type,
                    "invoice_no": str(nt.get("ntnum") or "").strip(),
                    "date": str(nt.get("dt") or "").strip(),
                    "invoice_value": str(nt.get("val") or ""),
                    "taxable_value": format(txval, "f"),
                    "igst": format(igst, "f"),
                    "cgst": format(cgst, "f"),
                    "sgst": format(sgst, "f"),
                    "cess": format(cess, "f"),
                    "itcavl": str(nt.get("itcavl") or "Y").strip().upper(),
                    "itc_reason": str(nt.get("rsn") or "").strip(),
                    "currency": "INR",
                    "_source_file": src.name,
                    "_source_row": f"cdnr[{s_idx}].nt[{n_idx}]",
                }
            )
    return rows


def _normalize_gst_row(row: dict[str, Any], default_currency: str | None) -> dict[str, Any]:
    gstin = str(row.get("supplier_gstin") or row.get("gstin") or row.get("ctin") or "").strip().upper()
    inv_no = str(row.get("invoice_no") or row.get("inum") or row.get("ntnum") or row.get("invoice_id") or "").strip()
    taxable = parse_optional_decimal(row.get("taxable_value") or row.get("txval"), "taxable_value")
    igst = parse_optional_decimal(row.get("igst"), "igst")
    cgst = parse_optional_decimal(row.get("cgst"), "cgst")
    sgst = parse_optional_decimal(row.get("sgst"), "sgst")
    cess = parse_optional_decimal(row.get("cess"), "cess")
    explicit_tax = row.get("total_tax")
    total_tax = (
        parse_optional_decimal(explicit_tax, "total_tax")
        if explicit_tax not in (None, "")
        else (igst + cgst + sgst + cess)
    )
    raw_doc_type = (
        str(row.get("doc_type") or row.get("record_type") or row.get("ntty") or "")
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    cn_amount = total_tax if total_tax != Decimal("0") else taxable
    if raw_doc_type in {"credit_note", "cn", "c"} or is_credit_or_reversal(row, cn_amount) or taxable < Decimal("0"):
        doc_type = "credit_note"
    elif raw_doc_type in {"debit_note", "dn", "d"}:
        doc_type = "debit_note"
    else:
        doc_type = "invoice"

    cur = resolve_currency(row, default_currency)
    itcavl = str(row.get("itcavl") or "Y").strip().upper() or "Y"
    itc_reason = str(row.get("itc_reason") or row.get("rsn") or "").strip()
    return {
        "row": row,
        "id": inv_no or record_id_of(row),
        "gstin": gstin,
        "vendor_name": str(row.get("vendor_name") or "").strip(),
        "doc_type": doc_type,
        "invoice_no": inv_no,
        "norm_inv": normalize_id(inv_no),
        "tail_inv": _inv_numeric_tail(inv_no),
        "taxable": taxable,
        "abs_taxable": abs(taxable),
        "igst": igst,
        "cgst": cgst,
        "sgst": sgst,
        "cess": cess,
        "total_tax": total_tax,
        "abs_total_tax": abs(total_tax),
        "itcavl": itcavl,
        "itc_reason": itc_reason,
        "currency": cur,
    }


def _index_gst_rows(
    rows: list[dict[str, Any]],
) -> tuple[dict[tuple[str, str], list[int]], dict[tuple[str, str], list[int]]]:
    by_exact: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_tail: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, item in enumerate(rows):
        if item["gstin"] and item["norm_inv"]:
            by_exact[(item["gstin"], item["norm_inv"])].append(idx)
        if item["gstin"] and item["tail_inv"]:
            by_tail[(item["gstin"], item["tail_inv"])].append(idx)
    return by_exact, by_tail


def _find_matching_idx(
    item: dict[str, Any],
    by_exact: dict[tuple[str, str], list[int]],
    by_tail: dict[tuple[str, str], list[int]],
    used: set[int],
) -> tuple[int | None, bool]:
    exact_key = (item["gstin"], item["norm_inv"])
    idx = next((i for i in by_exact.get(exact_key, []) if i not in used), None)
    if idx is not None:
        return idx, False
    if item["gstin"] and item["tail_inv"]:
        tail_cands = [i for i in by_tail.get((item["gstin"], item["tail_inv"]), []) if i not in used]
        if len(tail_cands) == 1:
            return tail_cands[0], True
    return None, False


def _record_followup(
    vendor_followup: dict[tuple[str, str], dict[str, Any]],
    *,
    gstin: str,
    vendor_name: str,
    doc_no: str,
    issue_type: str,
    itc_at_risk: Decimal,
) -> None:
    fkey = (gstin, vendor_name)
    if fkey not in vendor_followup:
        vendor_followup[fkey] = {
            "gstin": gstin,
            "vendor_name": vendor_name,
            "missing_invoices": [],
            "issue_docs": [],
            "issue_types": [],
            "itc_at_risk": Decimal("0"),
        }
    entry = vendor_followup[fkey]
    if issue_type == "in_books_missing_in_gstr2b" and doc_no and doc_no not in entry["missing_invoices"]:
        entry["missing_invoices"].append(doc_no)
    if doc_no and doc_no not in entry["issue_docs"]:
        entry["issue_docs"].append(doc_no)
    if issue_type and issue_type not in entry["issue_types"]:
        entry["issue_types"].append(issue_type)
    entry["itc_at_risk"] += itc_at_risk


def check_gst_itc_reconciliation(
    books: list[dict[str, Any]],
    gstr2b: list[dict[str, Any]],
    *,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = "INR",
) -> dict[str, Any]:
    """Reconcile purchase register against GSTR-2B across invoices, CDNR notes, and ITC eligibility."""
    warnings = detect_prompt_injection_markers(books) + detect_prompt_injection_markers(gstr2b)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    if not books or not gstr2b:
        if not books:
            coverage.append({"kind": "missing_purchase_register", "detail": "No purchase register rows supplied."})
        if not gstr2b:
            coverage.append({"kind": "missing_gstr2b", "detail": "No GSTR-2B rows supplied."})
        return make_check_result(
            check_name="gst_itc",
            parameters={},
            input_summary={"books_rows": len(books), "gstr2b_rows": len(gstr2b)},
            findings=[],
            lookalikes_filtered=[],
            coverage_limitations=coverage,
            untrusted_text_warnings=warnings,
        )

    b_rows = [_normalize_gst_row(r, default_currency) for r in books]
    g_rows = [_normalize_gst_row(r, default_currency) for r in gstr2b]

    finding_seq = 0
    invalid_gstins: list[tuple[str, dict[str, Any]]] = []
    for label, coll in (("purchase_register", b_rows), ("gstr2b", g_rows)):
        for item in coll:
            if item["gstin"] and not _is_valid_gstin(item["gstin"]):
                invalid_gstins.append((label, item))

    for label, item in invalid_gstins:
        finding_seq += 1
        findings.append(
            {
                "id": f"GST-{finding_seq:03d}",
                "kind": "invalid_gstin_format",
                "status": "verified_discrepancy",
                "evidence_confidence": "high",
                "gstin": item["gstin"],
                "invoice_no": item["invoice_no"],
                "currency": item["currency"],
                "excess_amount": fmt_money(item["abs_total_tax"]),
                "calculation": (
                    f"Supplier GSTIN '{item['gstin']}' in {label} fails 15-character Indian GSTIN syntax check "
                    f"(tax amount = {item['currency']} {fmt_money(item['abs_total_tax'])})."
                ),
                "citations": [make_citation(item["row"], f"invalid GSTIN={item['gstin']}")],
                "alternative_explanations": [
                    "Typographical data-entry error in vendor master; confirm corrected GSTIN on tax invoice before claiming ITC.",
                ],
            }
        )

    b_regular = [r for r in b_rows if r["doc_type"] != "credit_note"]
    g_regular = [r for r in g_rows if r["doc_type"] != "credit_note"]
    b_cn = [r for r in b_rows if r["doc_type"] == "credit_note"]
    g_cn = [r for r in g_rows if r["doc_type"] == "credit_note"]

    g_by_exact, g_by_tail = _index_gst_rows(g_regular)
    matched_g: set[int] = set()
    exact_matches = 0
    matched_tax_at_risk = Decimal("0")
    missing_in_2b_tax = Decimal("0")
    missing_in_books_tax = Decimal("0")
    ineligible_itc_tax = Decimal("0")
    unbooked_cn_itc_risk = Decimal("0")
    vendor_followup: dict[tuple[str, str], dict[str, Any]] = {}

    for b_item in b_regular:
        g_idx, tail_matched = _find_matching_idx(b_item, g_by_exact, g_by_tail, matched_g)

        if g_idx is None:
            missing_in_2b_tax += b_item["total_tax"]
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "in_books_missing_in_gstr2b",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "gstin": b_item["gstin"],
                    "vendor_name": b_item["vendor_name"],
                    "invoice_no": b_item["invoice_no"],
                    "currency": b_item["currency"],
                    "excess_amount": fmt_money(b_item["total_tax"]),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}) in books with ITC "
                        f"{b_item['currency']} {fmt_money(b_item['total_tax'])} is absent from GSTR-2B."
                    ),
                    "citations": [make_citation(b_item["row"], f"ITC={fmt_money(b_item['total_tax'])}")],
                    "alternative_explanations": [
                        "Supplier filed GSTR-1 after cutoff or files quarterly under QRMP scheme.",
                        "Invoice number or GSTIN recorded with formatting error in purchase register.",
                    ],
                }
            )
            _record_followup(
                vendor_followup,
                gstin=b_item["gstin"],
                vendor_name=b_item["vendor_name"],
                doc_no=b_item["invoice_no"],
                issue_type="in_books_missing_in_gstr2b",
                itc_at_risk=b_item["total_tax"],
            )
            continue

        matched_g.add(g_idx)
        g_item = g_regular[g_idx]
        vname = b_item["vendor_name"] or g_item["vendor_name"]

        if g_item["itcavl"] == "N":
            ineligible_itc_tax += b_item["total_tax"]
            finding_seq += 1
            rsn_note = f" (GSTR-2B reason: {g_item['itc_reason']})" if g_item["itc_reason"] else ""
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gstr2b_itc_ineligible",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "gstin": b_item["gstin"],
                    "vendor_name": vname,
                    "invoice_no": b_item["invoice_no"],
                    "currency": b_item["currency"],
                    "excess_amount": fmt_money(b_item["total_tax"]),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}) is present in GSTR-2B with itcavl='N'{rsn_note}; "
                        f"books tax of {b_item['currency']} {fmt_money(b_item['total_tax'])} is marked ineligible for ITC."
                    ),
                    "citations": [
                        make_citation(b_item["row"], f"books tax={fmt_money(b_item['total_tax'])}"),
                        make_citation(g_item["row"], f"itcavl=N{' rsn=' + g_item['itc_reason'] if g_item['itc_reason'] else ''}"),
                    ],
                    "alternative_explanations": [
                        "Supplier filed GSTR-1 past the Section 16(4) statutory cutoff or place-of-supply renders ITC blocked u/s 17(5).",
                        "Confirm ITC reversal/ineligibility treatment with your Chartered Accountant before GSTR-3B filing.",
                    ],
                }
            )
            _record_followup(
                vendor_followup,
                gstin=b_item["gstin"],
                vendor_name=vname,
                doc_no=b_item["invoice_no"],
                issue_type="gstr2b_itc_ineligible",
                itc_at_risk=b_item["total_tax"],
            )
            continue

        taxable_diff = abs(b_item["taxable"] - g_item["taxable"])
        tax_diff = b_item["total_tax"] - g_item["total_tax"]

        if taxable_diff <= tolerance and abs(tax_diff) <= tolerance:
            exact_matches += 1
            if taxable_diff > Decimal("0") or abs(tax_diff) > Decimal("0") or tail_matched:
                lookalikes.append(
                    {
                        "kind": "gst_rounding_within_tolerance",
                        "gstin": b_item["gstin"],
                        "books_invoice_no": b_item["invoice_no"],
                        "gstr2b_invoice_no": g_item["invoice_no"],
                        "tax_diff": fmt_money(abs(tax_diff)),
                        "currency": b_item["currency"],
                        "reason": "Books and GSTR-2B match within ₹1 rounding / normalized invoice format tolerance.",
                        "citations": [make_citation(b_item["row"]), make_citation(g_item["row"])],
                    }
                )
        else:
            itc_risk = max(Decimal("0"), tax_diff)
            matched_tax_at_risk += itc_risk
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gst_value_or_tax_mismatch",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "gstin": b_item["gstin"],
                    "vendor_name": vname,
                    "invoice_no": b_item["invoice_no"],
                    "currency": b_item["currency"],
                    "excess_amount": fmt_money(itc_risk if itc_risk > Decimal("0") else abs(tax_diff)),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}): books taxable={fmt_money(b_item['taxable'])}, "
                        f"tax={fmt_money(b_item['total_tax'])} vs GSTR-2B taxable={fmt_money(g_item['taxable'])}, "
                        f"tax={fmt_money(g_item['total_tax'])} (excess ITC claimed in books = {fmt_money(itc_risk)})."
                    ),
                    "citations": [
                        make_citation(b_item["row"], f"books tax={fmt_money(b_item['total_tax'])}"),
                        make_citation(g_item["row"], f"gstr2b tax={fmt_money(g_item['total_tax'])}"),
                    ],
                    "alternative_explanations": [
                        "Supplier amended or split the invoice in GSTR-1, or only partial ITC is eligible under Rule 42/43.",
                        "Credit note or freight adjustment booked separately in purchase register.",
                    ],
                }
            )
            if itc_risk > Decimal("0"):
                _record_followup(
                    vendor_followup,
                    gstin=b_item["gstin"],
                    vendor_name=vname,
                    doc_no=b_item["invoice_no"],
                    issue_type="gst_value_or_tax_mismatch",
                    itc_at_risk=itc_risk,
                )

    for idx, g_item in enumerate(g_regular):
        if idx in matched_g:
            continue
        missing_in_books_tax += g_item["total_tax"]
        finding_seq += 1
        findings.append(
            {
                "id": f"GST-{finding_seq:03d}",
                "kind": "in_gstr2b_missing_in_books",
                "status": "unexplained_anomaly",
                "evidence_confidence": "high",
                "gstin": g_item["gstin"],
                "vendor_name": g_item["vendor_name"],
                "invoice_no": g_item["invoice_no"],
                "currency": g_item["currency"],
                "excess_amount": fmt_money(g_item["total_tax"]),
                "calculation": (
                    f"Invoice {g_item['invoice_no']} ({g_item['gstin']}, {g_item['vendor_name']}) with tax "
                    f"{g_item['currency']} {fmt_money(g_item['total_tax'])} appears in GSTR-2B but is missing in books."
                ),
                "citations": [make_citation(g_item["row"], "in GSTR-2B only")],
                "alternative_explanations": [
                    "Genuine supplier invoice not yet entered in purchase register (missed expense / ITC).",
                    "Supplier mistakenly tagged your GSTIN on GSTR-1 (consider rejecting via GST IMS portal after CA review).",
                ],
            }
        )

    # Reconcile GSTR-2B CDNR credit notes against purchase register credit notes
    b_cn_exact, b_cn_tail = _index_gst_rows(b_cn)
    matched_b_cn: set[int] = set()
    for g_item in g_cn:
        b_idx, tail_matched = _find_matching_idx(g_item, b_cn_exact, b_cn_tail, matched_b_cn)
        if b_idx is None:
            unbooked_cn_itc_risk += g_item["abs_total_tax"]
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gstr2b_credit_note_missing_in_books",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "gstin": g_item["gstin"],
                    "vendor_name": g_item["vendor_name"],
                    "invoice_no": g_item["invoice_no"],
                    "currency": g_item["currency"],
                    "excess_amount": fmt_money(g_item["abs_total_tax"]),
                    "calculation": (
                        f"Supplier credit note {g_item['invoice_no']} ({g_item['gstin']}, {g_item['vendor_name']}) reducing ITC by "
                        f"{g_item['currency']} {fmt_money(g_item['abs_total_tax'])} appears in GSTR-2B CDNR but is missing in books."
                    ),
                    "citations": [
                        make_citation(g_item["row"], f"CN tax={fmt_money(g_item['abs_total_tax'])} itcavl={g_item['itcavl']}")
                    ],
                    "alternative_explanations": [
                        "Supplier credit note omitted or booked in the next accounting period, causing excess ITC retention if unreversed.",
                        "Supplier issued an erroneous credit note requiring GST IMS rejection after vendor confirmation.",
                    ],
                }
            )
            _record_followup(
                vendor_followup,
                gstin=g_item["gstin"],
                vendor_name=g_item["vendor_name"],
                doc_no=g_item["invoice_no"],
                issue_type="gstr2b_credit_note_missing_in_books",
                itc_at_risk=g_item["abs_total_tax"],
            )
            continue

        matched_b_cn.add(b_idx)
        b_item = b_cn[b_idx]
        vname = b_item["vendor_name"] or g_item["vendor_name"]
        cn_taxable_diff = abs(b_item["abs_taxable"] - g_item["abs_taxable"])
        cn_tax_diff = abs(b_item["abs_total_tax"] - g_item["abs_total_tax"])
        if cn_taxable_diff <= tolerance and cn_tax_diff <= tolerance:
            exact_matches += 1
            if cn_taxable_diff > Decimal("0") or cn_tax_diff > Decimal("0") or tail_matched:
                lookalikes.append(
                    {
                        "kind": "gst_rounding_within_tolerance",
                        "gstin": b_item["gstin"],
                        "books_invoice_no": b_item["invoice_no"],
                        "gstr2b_invoice_no": g_item["invoice_no"],
                        "tax_diff": fmt_money(cn_tax_diff),
                        "currency": b_item["currency"],
                        "reason": "Credit note matched between purchase register and GSTR-2B CDNR within tolerance.",
                        "citations": [make_citation(b_item["row"]), make_citation(g_item["row"])],
                    }
                )
        else:
            itc_risk = max(Decimal("0"), g_item["abs_total_tax"] - b_item["abs_total_tax"])
            matched_tax_at_risk += itc_risk
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gst_value_or_tax_mismatch",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "gstin": b_item["gstin"],
                    "vendor_name": vname,
                    "invoice_no": b_item["invoice_no"],
                    "currency": b_item["currency"],
                    "excess_amount": fmt_money(itc_risk if itc_risk > Decimal("0") else cn_tax_diff),
                    "calculation": (
                        f"Credit note {b_item['invoice_no']} ({b_item['gstin']}): books tax={fmt_money(b_item['abs_total_tax'])} vs "
                        f"GSTR-2B CDNR tax={fmt_money(g_item['abs_total_tax'])} (unreversed ITC risk = {fmt_money(itc_risk)})."
                    ),
                    "citations": [
                        make_citation(b_item["row"], f"books CN tax={fmt_money(b_item['abs_total_tax'])}"),
                        make_citation(g_item["row"], f"gstr2b CN tax={fmt_money(g_item['abs_total_tax'])}"),
                    ],
                    "alternative_explanations": [
                        "Partial credit note booked in purchase register or split across GST periods.",
                    ],
                }
            )
            if itc_risk > Decimal("0"):
                _record_followup(
                    vendor_followup,
                    gstin=b_item["gstin"],
                    vendor_name=vname,
                    doc_no=b_item["invoice_no"],
                    issue_type="gst_value_or_tax_mismatch",
                    itc_at_risk=itc_risk,
                )

    followup_list = [
        {
            "gstin": v["gstin"],
            "vendor_name": v["vendor_name"],
            "missing_invoice_count": len(v["missing_invoices"]),
            "missing_invoices": v["missing_invoices"],
            "issue_count": len(v["issue_docs"]),
            "issue_docs": v["issue_docs"],
            "issue_types": sorted(v["issue_types"]),
            "itc_at_risk": fmt_money(v["itc_at_risk"]),
        }
        for v in sorted(vendor_followup.values(), key=lambda x: -x["itc_at_risk"])
    ]

    return make_check_result(
        check_name="gst_itc",
        parameters={"tolerance": fmt_money(tolerance), "default_currency": default_currency},
        input_summary={
            "books_rows": len(books),
            "gstr2b_rows": len(gstr2b),
            "exact_matches": exact_matches,
            "mismatches_count": sum(1 for f in findings if f["kind"] == "gst_value_or_tax_mismatch"),
            "in_books_missing_in_gstr2b_count": sum(1 for f in findings if f["kind"] == "in_books_missing_in_gstr2b"),
            "in_gstr2b_missing_in_books_count": sum(1 for f in findings if f["kind"] == "in_gstr2b_missing_in_books"),
            "ineligible_itc_count": sum(1 for f in findings if f["kind"] == "gstr2b_itc_ineligible"),
            "unbooked_credit_notes_count": sum(1 for f in findings if f["kind"] == "gstr2b_credit_note_missing_in_books"),
            "total_itc_at_risk_books_only_and_mismatch": fmt_money(
                missing_in_2b_tax + matched_tax_at_risk + ineligible_itc_tax + unbooked_cn_itc_risk
            ),
            "total_unbooked_gstr2b_tax": fmt_money(missing_in_books_tax),
            "vendor_followup_summary": followup_list,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
        extra={
            "compliance_note": "Informational reconciliation only; confirm final GSTR-3B ITC claims and IMS actions with your Chartered Accountant."
        },
    )
