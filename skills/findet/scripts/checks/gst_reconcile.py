"""GSTR-2B vs. Purchase Register Input Tax Credit (ITC) reconciliation."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from finmath import (
    first_supplied,
    detect_prompt_injection_markers,
    fmt_report_amount,
    id_similarity,
    is_credit_or_reversal,
    is_valid_indian_gstin,
    load_records,
    make_check_result,
    make_citation,
    normalize_id,
    normalize_name,
    parse_optional_date,
    parse_optional_decimal,
    quantize_money,
    read_text_auto,
    record_id_of,
    resolve_currency,
    vendor_key,
)

_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")
_BLOCKED_CREDIT_17_5_RE = re.compile(
    r"\b(?:"
    r"motor\s+vehicles?|car\s+(?:repair|service|servicing|maintenance|lease|hire)|"
    r"food\s*(?:&|and)\s*beverages?|outdoor\s+catering|catering|restaurant|"
    r"club\s+membership|gym\s+membership|health\s+club|beauty\s+treatment|"
    r"free\s+samples?|personal\s+(?:gift|travel)"
    r")\b",
    re.IGNORECASE,
)
_BLOCKED_HSN_SAC_PREFIXES: tuple[tuple[str, str], ...] = (
    ("8703", "HSN 8703 (passenger motor vehicle — Sec 17(5)(a))"),
    ("99633", "SAC 99633x (restaurant / outdoor catering / F&B — Sec 17(5)(b)(i))"),
    ("99965", "SAC 99965x (club / health & fitness membership — Sec 17(5)(b)(ii))"),
    ("99972", "SAC 99972x (beauty / cosmetic / wellness treatment — Sec 17(5)(b)(i))"),
    ("997132", "SAC 997132 (health insurance — Sec 17(5)(b)(i))"),
    ("997133", "SAC 997133 (life insurance — Sec 17(5)(b)(i))"),
)


def _inv_numeric_tail(inv_no: str) -> str:
    match = _TRAILING_DIGITS_RE.search((inv_no or "").strip())
    if not match:
        return ""
    return match.group(1).lstrip("0") or match.group(1)


def _is_valid_gstin(gstin: str, *, verify_checksum: bool = True) -> bool:
    return is_valid_indian_gstin(gstin, verify_checksum=verify_checksum)


def _try_parse_gst_date(raw: Any, fmt: str = "%Y-%m-%d") -> date | None:
    return parse_optional_date(raw, field_name="gst.date", fmt=fmt)


def _dec_or_alt(entry: dict[str, Any], primary: str, alt: str, label: str) -> Decimal:
    raw = entry.get(primary)
    if raw in (None, ""):
        raw = entry.get(alt)
    return parse_optional_decimal(raw, label)


def _extract_gstr2b_amounts(
    entry: dict[str, Any], prefix: str
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    txval = parse_optional_decimal(entry.get("txval"), f"{prefix}.txval")
    igst = _dec_or_alt(entry, "igst", "iamt", f"{prefix}.igst")
    cgst = _dec_or_alt(entry, "cgst", "camt", f"{prefix}.cgst")
    sgst = _dec_or_alt(entry, "sgst", "samt", f"{prefix}.sgst")
    cess = _dec_or_alt(entry, "cess", "csamt", f"{prefix}.cess")

    itms = entry.get("itms") or entry.get("items") or []
    if itms:
        itm_txval = Decimal("0")
        itm_igst = Decimal("0")
        itm_cgst = Decimal("0")
        itm_sgst = Decimal("0")
        itm_cess = Decimal("0")
        for itm in itms:
            det = itm.get("itm_det") if isinstance(itm.get("itm_det"), dict) else itm
            itm_txval += parse_optional_decimal(det.get("txval"), f"{prefix}.itm.txval")
            itm_igst += _dec_or_alt(det, "igst", "iamt", f"{prefix}.itm.igst")
            itm_cgst += _dec_or_alt(det, "cgst", "camt", f"{prefix}.itm.cgst")
            itm_sgst += _dec_or_alt(det, "sgst", "samt", f"{prefix}.itm.sgst")
            itm_cess += _dec_or_alt(det, "cess", "csamt", f"{prefix}.itm.cess")
        # Fill missing txval or missing main tax heads/cess independently
        if txval == Decimal("0") and itm_txval != Decimal("0"):
            txval = itm_txval
        if (igst + cgst + sgst) == Decimal("0") and (itm_igst + itm_cgst + itm_sgst) != Decimal("0"):
            igst, cgst, sgst = itm_igst, itm_cgst, itm_sgst
        if cess == Decimal("0") and itm_cess != Decimal("0"):
            cess = itm_cess
    return txval, igst, cgst, sgst, cess


def _parse_gstr2b_section(
    blocks: list[dict[str, Any]],
    *,
    section: str,
    child_key: str,
    child_tag: str,
    src_name: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s_idx, sup in enumerate(blocks):
        ctin = str(sup.get("ctin") or "").strip().upper()
        trdnm = str(sup.get("trdnm") or sup.get("cname") or "").strip()
        for c_idx, doc in enumerate(sup.get(child_key) or []):
            if child_key == "nt":
                ntty = str(doc.get("ntty") or "C").strip().upper()
                doc_type = "debit_note" if ntty == "D" else "credit_note"
                inv_no = str(doc.get("ntnum") or doc.get("inum") or "").strip()
                orig_inv_no = str(doc.get("ontnum") or doc.get("oinum") or "").strip()
                dt_str = str(doc.get("dt") or doc.get("idt") or "").strip()
            else:
                doc_type = "invoice"
                inv_no = str(doc.get("inum") or "").strip()
                orig_inv_no = str(doc.get("oinum") or "").strip()
                dt_str = str(doc.get("idt") or doc.get("dt") or "").strip()
            txval, igst, cgst, sgst, cess = _extract_gstr2b_amounts(doc, f"gstr2b.{section}")
            out.append(
                {
                    "supplier_gstin": ctin,
                    "vendor_name": trdnm,
                    "doc_type": doc_type,
                    "invoice_no": inv_no,
                    "original_invoice_no": orig_inv_no,
                    "is_amendment": section in {"b2ba", "cdnra"},
                    "date": dt_str,
                    "invoice_value": str(doc.get("val") or ""),
                    "taxable_value": format(txval, "f"),
                    "igst": format(igst, "f"),
                    "cgst": format(cgst, "f"),
                    "sgst": format(sgst, "f"),
                    "cess": format(cess, "f"),
                    "itcavl": str(doc.get("itcavl") or doc.get("itc_avl") or doc.get("itc_elg") or "Y").strip().upper(),
                    "itc_reason": str(doc.get("rsn") or doc.get("reason") or "").strip(),
                    "rcm": str(doc.get("rev") or doc.get("rchrg") or "N").strip().upper(),
                    "supplier_3b_status": str(
                        doc.get("gstr3b_filed")
                        or doc.get("sup_gstr3b_status")
                        or doc.get("gstr3b_status")
                        or doc.get("supplier_3b_filed")
                        or doc.get("fil_status_3b")
                        or doc.get("supfildt_3b")
                        or sup.get("gstr3b_filed")
                        or sup.get("sup_gstr3b_status")
                        or sup.get("gstr3b_status")
                        or ""
                    ).strip(),
                    "currency": "INR",
                    "_source_file": src_name,
                    "_source_row": f"{section}[{s_idx}].{child_tag}[{c_idx}]",
                }
            )
    return out


_GST_XLSX_COL_MAP: dict[str, str] = {
    "gstin of supplier": "supplier_gstin",
    "supplier gstin": "supplier_gstin",
    "gstin": "supplier_gstin",
    "ctin": "supplier_gstin",
    "trade legal name": "vendor_name",
    "trade legal name of the supplier": "vendor_name",
    "trade name": "vendor_name",
    "supplier name": "vendor_name",
    "vendor name": "vendor_name",
    "invoice number": "invoice_no",
    "invoice no": "invoice_no",
    "note number": "invoice_no",
    "note no": "invoice_no",
    "inum": "invoice_no",
    "ntnum": "invoice_no",
    "invoice type": "doc_type",
    "note type": "doc_type",
    "document type": "doc_type",
    "doc type": "doc_type",
    "invoice date": "date",
    "note date": "date",
    "document date": "date",
    "date": "date",
    "invoice value": "invoice_value",
    "note value": "invoice_value",
    "taxable value": "taxable_value",
    "taxable amount": "taxable_value",
    "txval": "taxable_value",
    "integrated tax": "igst",
    "igst": "igst",
    "central tax": "cgst",
    "cgst": "cgst",
    "state ut tax": "sgst",
    "state tax": "sgst",
    "sgst": "sgst",
    "utgst": "sgst",
    "cess": "cess",
    "total tax": "total_tax",
    "tax amount": "total_tax",
    "supply attracting reverse charge": "rcm",
    "reverse charge": "rcm",
    "rcm": "rcm",
    "itc availability": "itcavl",
    "itc available": "itcavl",
    "itcavl": "itcavl",
    "reason": "itc_reason",
    "itc reason": "itc_reason",
    "gstr 3b filing status": "supplier_3b_status",
    "gstr 3b status": "supplier_3b_status",
    "gstr3b status": "supplier_3b_status",
    "supplier gstr 3b filed": "supplier_3b_status",
    "gstr 3b filed": "supplier_3b_status",
}


def _norm_gst_hdr(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").replace("\xa0", " ").lower()).strip()


def _load_gstr2b_xlsx(src: Path) -> list[dict[str, Any]]:
    """Load official multi-tab GST Portal GSTR-2B workbooks (B2B/B2BA/CDNR/CDNRA) or flat .xlsx."""
    from map_table import _read_xlsx_rows

    sheet_names, _, first_rows = _read_xlsx_rows(src)
    portal_tabs = [s for s in sheet_names if s.strip().upper() in {"B2B", "B2BA", "CDNR", "CDNRA"}]
    target_tabs = portal_tabs if portal_tabs else [sheet_names[0]]
    sub_hdr_markers = ("integrated", "central", "state ut", "cgst", "sgst", "igst", "invoice number", "note number")

    out: list[dict[str, Any]] = []
    for tab in target_tabs:
        rows = first_rows if tab == sheet_names[0] else _read_xlsx_rows(src, sheet_name=tab)[2]
        if not rows:
            continue

        hdr_idx = 0
        for idx, (_, cells) in enumerate(rows[:25]):
            joined = " ".join(c.lower() for c in cells)
            if (
                any("gstin" in c.lower() for c in cells)
                and any(k in joined for k in ("invoice", "note", "taxable", "inum", "ntnum", "document"))
                and not any(_is_valid_gstin(c) for c in cells)
            ):
                hdr_idx = idx
                break

        top_cells = [c.strip() for c in rows[hdr_idx][1]]
        data_start = hdr_idx + 1
        if hdr_idx + 1 < len(rows):
            sub_cells = [c.strip() for c in rows[hdr_idx + 1][1]]
            sub_joined = " ".join(_norm_gst_hdr(c) for c in sub_cells)
            if any(m in sub_joined for m in sub_hdr_markers) and not any(_is_valid_gstin(c) for c in sub_cells):
                width = max(len(top_cells), len(sub_cells))
                headers = [
                    (sub_cells[c] if c < len(sub_cells) and sub_cells[c] else (top_cells[c] if c < len(top_cells) else ""))
                    for c in range(width)
                ]
                data_start = hdr_idx + 2
            else:
                headers = top_cells
        else:
            headers = top_cells

        canonical_cols = [_GST_XLSX_COL_MAP.get(_norm_gst_hdr(h), _norm_gst_hdr(h)) for h in headers]
        tab_upper = tab.strip().upper()
        is_cdnr_tab = tab_upper in {"CDNR", "CDNRA"}
        is_amendment_tab = tab_upper in {"B2BA", "CDNRA"}
        has_group_hdr = data_start == hdr_idx + 2

        for rn, cells in rows[data_start:]:
            rec: dict[str, Any] = {}
            for col_idx, col_key in enumerate(canonical_cols):
                if col_key and col_idx < len(cells):
                    val = cells[col_idx].replace("\xa0", " ").strip()
                    if not val:
                        continue
                    grp_hdr = _norm_gst_hdr(top_cells[col_idx]) if (has_group_hdr and col_idx < len(top_cells)) else ""
                    if is_amendment_tab and col_key in {"invoice_no", "date"}:
                        if "original" in grp_hdr and col_key == "invoice_no":
                            rec["original_invoice_no"] = val
                        elif "original" not in grp_hdr:
                            # On B2BA/CDNRA, prefer Revised columns (appearing right of Original)
                            rec[col_key] = val
                        elif col_key not in rec:
                            rec[col_key] = val
                    elif col_key not in rec or not rec[col_key]:
                        rec[col_key] = val
            gstin_val = str(rec.get("supplier_gstin") or "").strip().upper()
            inv_val = str(rec.get("invoice_no") or "").strip()
            vname_val = str(rec.get("vendor_name") or "").strip()
            if not gstin_val and not inv_val:
                continue
            if not inv_val and (gstin_val in {"TOTAL", "GRAND TOTAL"} or vname_val.upper() in {"TOTAL", "GRAND TOTAL"}):
                continue
            if is_cdnr_tab:
                raw_dt = str(rec.get("doc_type") or "").strip().upper()
                rec["doc_type"] = "debit_note" if raw_dt.startswith("D") else "credit_note"
            elif not rec.get("doc_type"):
                rec["doc_type"] = "invoice"
            if is_amendment_tab:
                rec["is_amendment"] = True
            rec["currency"] = str(rec.get("currency") or "INR").strip().upper() or "INR"
            rec["_source_file"] = f"{src.name}#{tab}"
            rec["_source_row"] = rn
            out.append(rec)
    return out


def load_gstr2b_records(path: str | Path) -> list[dict[str, Any]]:
    """Load flat CSV/JSON tables, official GSTR-2B .xlsx/.xlsm workbooks, or GST Portal GSTR-2B JSON."""
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(f"GSTR-2B file not found: {src}")
    suffix = src.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return _load_gstr2b_xlsx(src)
    if suffix != ".json":
        return load_records(src)

    text, _ = read_text_auto(src)
    parsed = json.loads(text, parse_float=Decimal)
    if isinstance(parsed, list):
        return load_records(src)
    if not isinstance(parsed, dict):
        raise ValueError(f"Unsupported GSTR-2B JSON structure in '{src}'.")

    raw_data_val = parsed.get("data")
    raw_data: dict[str, Any] = raw_data_val if isinstance(raw_data_val, dict) else parsed
    docdata_val = raw_data.get("docdata")
    docdata: dict[str, Any] = docdata_val if isinstance(docdata_val, dict) else raw_data
    rows: list[dict[str, Any]] = []
    for section, child_key, child_tag in (
        ("b2b", "inv", "inv"),
        ("b2ba", "inv", "inv"),
        ("cdnr", "nt", "nt"),
        ("cdnra", "nt", "nt"),
    ):
        rows.extend(
            _parse_gstr2b_section(
                docdata.get(section) or [],
                section=section,
                child_key=child_key,
                child_tag=child_tag,
                src_name=src.name,
            )
        )
    return rows


def _supplier_registration(row: dict[str, Any]) -> str:
    registrations = {str(row.get(key) or "").strip().upper() for key in ("supplier_gstin", "vendor_gstin", "ctin")}
    registrations.discard("")
    if len(registrations) > 1:
        return ""
    return next(iter(registrations), str(row.get("gstin") or "").strip().upper())


def _normalize_gst_row(row: dict[str, Any], default_currency: str | None) -> dict[str, Any]:
    gstin = _supplier_registration(row)
    inv_no = str(row.get("invoice_no") or row.get("inum") or row.get("ntnum") or row.get("invoice_id") or "").strip()
    taxable = parse_optional_decimal(first_supplied(row, "taxable_value", "txval"), "taxable_value")
    igst = parse_optional_decimal(row.get("igst"), "igst")
    cgst = parse_optional_decimal(row.get("cgst"), "cgst")
    sgst = parse_optional_decimal(row.get("sgst"), "sgst")
    cess = parse_optional_decimal(row.get("cess"), "cess")
    explicit_tax = row.get("total_tax")
    total_tax = (
        parse_optional_decimal(explicit_tax, "total_tax")
        if explicit_tax is not None and str(explicit_tax).strip() != ""
        else (igst + cgst + sgst + cess)
    )
    raw_doc_type = (
        str(row.get("doc_type") or row.get("record_type") or row.get("ntty") or "")
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    raw_rec_type = str(row.get("record_type") or "").strip().lower().replace("-", "_").replace(" ", "_")
    cn_amount = total_tax if total_tax != Decimal("0") else taxable
    explicit_cn = raw_doc_type in {"credit_note", "credit", "cn", "c"} or raw_rec_type in {
        "credit_note",
        "credit",
        "reversal",
        "refund",
    }
    explicit_dn = raw_doc_type in {"debit_note", "debit", "dn", "d"}
    if explicit_cn:
        doc_type = "credit_note"
        agg_bucket = "credit_note"
    elif explicit_dn:
        doc_type = "debit_note"
        agg_bucket = "debit_note"
    elif taxable < Decimal("0") or total_tax < Decimal("0") or is_credit_or_reversal(row, cn_amount):
        # Negative invoice/discount line stays in "invoice" bucket until multi-line aggregation resolves net polarity
        doc_type = "credit_note"
        agg_bucket = "invoice"
    else:
        doc_type = "invoice"
        agg_bucket = "invoice"

    cur = resolve_currency(row, default_currency)
    raw_itc = str(row.get("itcavl") or row.get("itc_availability") or "Y").strip().upper()
    itcavl = "N" if raw_itc in {"N", "NO", "FALSE", "0", "INELIGIBLE"} else "Y"
    itc_reason = str(row.get("itc_reason") or row.get("rsn") or row.get("reason") or "").strip()
    raw_rcm = str(row.get("rcm") or row.get("rchrg") or row.get("rev") or "N").strip().upper()
    rcm = "Y" if raw_rcm in {"Y", "YES", "TRUE", "1"} else "N"
    sup_3b = str(
        row.get("supplier_3b_status")
        or row.get("gstr3b_filed")
        or row.get("sup_gstr3b_status")
        or row.get("gstr3b_status")
        or row.get("supplier_3b_filed")
        or row.get("fil_status_3b")
        or row.get("supfildt_3b")
        or ""
    ).strip()
    raw_date = str(row.get("date") or row.get("invoice_date") or row.get("idt") or row.get("dt") or "").strip()
    invoice_value = parse_optional_decimal(
        row.get("invoice_value") if row.get("invoice_value") not in (None, "") else (row.get("val") or row.get("total_amount")),
        "invoice_value",
    )
    descriptions = [
        str(row.get(k) or "").strip()
        for k in ("description", "category", "memo", "ledger_name", "narration", "item_description", "hsn_description")
        if str(row.get(k) or "").strip()
    ]
    hsn_codes: list[str] = []
    for k in ("hsn", "hsn_code", "hsn_sac", "sac", "sac_code", "itm_hsn"):
        raw_h = str(row.get(k) or "").strip()
        if raw_h:
            digits = re.sub(r"\D+", "", raw_h)
            if len(digits) >= 4:
                hsn_codes.append(digits)
    return {
        "row": row,
        "rows": [row],
        "id": inv_no or record_id_of(row),
        "gstin": gstin,
        "vendor_name": str(row.get("vendor_name") or "").strip(),
        "doc_type": doc_type,
        "agg_bucket": agg_bucket,
        "explicit_doc_type": explicit_cn or explicit_dn,
        "is_amendment": (
            row.get("is_amendment") is True
            or str(row.get("is_amendment") or "").strip().lower() in {"true", "1", "yes", "y"}
        ),
        "orig_norm_inv": normalize_id(row.get("original_invoice_no") or ""),
        "invoice_no": inv_no,
        "norm_inv": normalize_id(inv_no),
        "tail_inv": _inv_numeric_tail(inv_no),
        "raw_date": raw_date,
        "invoice_value": invoice_value,
        "descriptions": list(dict.fromkeys(descriptions)),
        "hsn_codes": list(dict.fromkeys(hsn_codes)),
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
        "rcm": rcm,
        "supplier_3b_status": sup_3b,
        "currency": cur,
    }


def _scope_reused_numbers(
    books: list[dict[str, Any]], portal: list[dict[str, Any]], date_format: str, coverage: list[dict[str, Any]],
) -> None:
    """Identify reused numbers before combining tax slabs. Keep original invoice IDs for evidence."""
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    book_ids = {id(item) for item in books}
    for rows in (books, portal):
        for item in rows:
            if item["gstin"] and item["norm_inv"]:
                groups[item["gstin"], item["norm_inv"], item["agg_bucket"], item["currency"]].append(item)
    for group in groups.values():
        dates = [_try_parse_gst_date(item["raw_date"], date_format) for item in group]
        if len({d for d in dates if d is not None}) < 2:
            continue
        book_dates = {issued for item, issued in zip(group, dates, strict=True) if id(item) in book_ids}
        portal_dates = {issued for item, issued in zip(group, dates, strict=True) if id(item) not in book_ids}
        conflicting = book_dates and portal_dates and book_dates.isdisjoint(portal_dates)
        if None in dates or conflicting or any(item["is_amendment"] for item in group):
            coverage.append({
                "kind": "gst_invoice_date_ambiguous",
                "detail": f"Confirm the original dates and any amendments for {group[0]['invoice_no']} before matching records with different dates.",
                "citations": [make_citation(item["row"]) for item in group[:8]],
            })
            for item in group:
                item["date_ambiguous"] = True
        for item, issued in zip(group, dates, strict=True):
            item["match_date"] = issued


def _aggregate_multiline_rows(
    rows: list[dict[str, Any]],
    label: str,
    lookalikes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate multi-rate slab rows (and supersede B2BA/CDNRA amendments) before matching."""
    superseded_originals: set[tuple[str, str, str, str]] = {
        (item["gstin"], item["orig_norm_inv"], item["agg_bucket"], item["currency"])
        for item in rows
        if item.get("is_amendment") and item.get("gstin") and item.get("orig_norm_inv")
    }

    grouped: dict[tuple[str, str, str, str, date | None], list[dict[str, Any]]] = {}
    order: list[tuple[bool, tuple[str, str, str, str, date | None] | None, dict[str, Any] | None]] = []
    for item in rows:
        if item["gstin"] and item["norm_inv"]:
            identity = (item["gstin"], item["norm_inv"], item["agg_bucket"], item["currency"])
            if not item.get("is_amendment") and identity in superseded_originals and not item.get("match_date"):
                continue
            key = (*identity, item.get("match_date"))
            if key not in grouped:
                grouped[key] = []
                order.append((True, key, None))
            grouped[key].append(item)
        else:
            order.append((False, None, item))

    result: list[dict[str, Any]] = []
    for is_keyed, order_key, unkeyed_item in order:
        if not is_keyed:
            if unkeyed_item is not None:
                result.append(unkeyed_item)
            continue
        if order_key is None:
            continue
        grp = grouped[order_key]
        if any(g.get("is_amendment") for g in grp) and any(not g.get("is_amendment") for g in grp):
            grp = [g for g in grp if g.get("is_amendment")]
        if len(grp) == 1:
            result.append(grp[0])
            continue
        merged = dict(grp[0])
        merged["taxable"] = sum((g["taxable"] for g in grp), Decimal("0"))
        merged["igst"] = sum((g["igst"] for g in grp), Decimal("0"))
        merged["cgst"] = sum((g["cgst"] for g in grp), Decimal("0"))
        merged["sgst"] = sum((g["sgst"] for g in grp), Decimal("0"))
        merged["cess"] = sum((g["cess"] for g in grp), Decimal("0"))
        merged["total_tax"] = sum((g["total_tax"] for g in grp), Decimal("0"))
        merged["abs_taxable"] = abs(merged["taxable"])
        merged["abs_total_tax"] = abs(merged["total_tax"])
        if any(g.get("explicit_doc_type") for g in grp):
            merged["doc_type"] = next(g["doc_type"] for g in grp if g.get("explicit_doc_type"))
        elif merged["taxable"] < Decimal("0") or merged["total_tax"] < Decimal("0"):
            merged["doc_type"] = "credit_note"
        else:
            merged["doc_type"] = "invoice"
        merged["itcavl"] = "N" if any(g["itcavl"] == "N" for g in grp) else "Y"
        merged["rcm"] = "Y" if any(g["rcm"] == "Y" for g in grp) else "N"
        merged["supplier_3b_status"] = next(
            (g.get("supplier_3b_status", "") for g in grp if g.get("supplier_3b_status")),
            "",
        )
        merged["vendor_name"] = next((g["vendor_name"] for g in grp if g["vendor_name"]), "")
        reasons = [g["itc_reason"] for g in grp if g["itc_reason"]]
        merged["itc_reason"] = "; ".join(dict.fromkeys(reasons))
        merged["raw_date"] = next((g.get("raw_date", "") for g in grp if g.get("raw_date")), "")
        max_inv_val = max((g.get("invoice_value", Decimal("0")) for g in grp), default=Decimal("0"))
        sum_inv_val = sum((g.get("invoice_value", Decimal("0")) for g in grp), Decimal("0"))
        tax_plus_taxable = merged["abs_taxable"] + merged["abs_total_tax"]
        merged["invoice_value"] = (
            sum_inv_val
            if (
                max_inv_val > Decimal("0")
                and tax_plus_taxable > max_inv_val + Decimal("1.00")
                and abs(sum_inv_val - tax_plus_taxable) <= abs(max_inv_val - tax_plus_taxable)
            )
            else max_inv_val
        )
        merged["descriptions"] = list(dict.fromkeys(d for g in grp for d in g.get("descriptions", [])))
        merged["hsn_codes"] = list(dict.fromkeys(c for g in grp for c in g.get("hsn_codes", [])))
        merged["rows"] = [r for g in grp for r in g["rows"]]
        result.append(merged)
        lookalikes.append(
            {
                "kind": "multi_line_invoice_aggregated",
                "source": label,
                "gstin": merged["gstin"],
                "invoice_no": merged["invoice_no"],
                "line_count": len(grp),
                "taxable_value": fmt_report_amount(merged["taxable"], merged['currency']),
                "total_tax": fmt_report_amount(merged["total_tax"], merged['currency']),
                "currency": merged["currency"],
                "reason": f"Combined {len(grp)} slab/line rows for invoice {merged['invoice_no']} before reconciliation.",
                "citations": [make_citation(r) for r in merged["rows"]],
            }
        )
    return result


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


def _match_gst_pairs(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
    tolerance: Decimal,
    *,
    date_format: str = "%Y-%m-%d",
) -> tuple[dict[int, tuple[int, str]], set[int]]:
    """Match two normalized GST lists: Pass 1 exact (gstin, norm_inv), Pass 2 unique tail, Pass 3 unique typo match."""
    by_exact, by_tail = _index_gst_rows(right)
    matches: dict[int, tuple[int, str]] = {}
    used_right: set[int] = set()

    # Pass 1: exact (gstin, norm_inv) across all entries so missing invoices cannot steal exact matches
    for l_idx, l_item in enumerate(left):
        exact_key = (l_item["gstin"], l_item["norm_inv"])
        candidates = [i for i in by_exact.get(exact_key, []) if i not in used_right
                      and l_item.get("match_date") == right[i].get("match_date")]
        r_idx = min(candidates, key=lambda i: right[i]["currency"] != l_item["currency"], default=None)
        if r_idx is not None:
            matches[l_idx] = (r_idx, "exact")
            used_right.add(r_idx)

    # Pass 2: 1-to-1 unique numeric tail on remaining unmatched entries with amount and 90-day date proximity guards
    tail_l_to_r: dict[int, list[int]] = defaultdict(list)
    tail_r_to_l: dict[int, list[int]] = defaultdict(list)
    for l_idx, l_item in enumerate(left):
        if l_idx in matches or not (l_item["gstin"] and l_item["tail_inv"]):
            continue
        l_dt = _try_parse_gst_date(l_item.get("raw_date"), date_format)
        for r_idx in by_tail.get((l_item["gstin"], l_item["tail_inv"]), []):
            if r_idx in used_right or right[r_idx]["currency"] != l_item["currency"]:
                continue
            r_item = right[r_idx]
            if r_item.get("match_date") != l_item.get("match_date"):
                continue
            amt_ok = (
                abs(l_item["abs_total_tax"] - r_item["abs_total_tax"])
                <= max(tolerance, r_item["abs_total_tax"] * Decimal("0.20"))
                or abs(l_item["abs_taxable"] - r_item["abs_taxable"])
                <= max(tolerance, r_item["abs_taxable"] * Decimal("0.20"))
            )
            if not amt_ok:
                continue
            if l_dt is not None:
                r_dt = _try_parse_gst_date(r_item.get("raw_date"), date_format)
                if r_dt is not None and abs((l_dt - r_dt).days) > 90:
                    continue
            tail_l_to_r[l_idx].append(r_idx)
            tail_r_to_l[r_idx].append(l_idx)

    for l_idx, r_cands in sorted(tail_l_to_r.items()):
        if len(r_cands) != 1:
            continue
        r_idx = r_cands[0]
        if len(tail_r_to_l.get(r_idx, [])) != 1 or r_idx in used_right:
            continue
        matches[l_idx] = (r_idx, "tail")
        used_right.add(r_idx)

    # Pass 3: strict 1-to-1 probable invoice typo/transposition match (same GSTIN + taxable & tax within tolerance)
    unmatched_l = [i for i in range(len(left)) if i not in matches and left[i]["gstin"] and left[i]["invoice_no"]]
    unmatched_r = [j for j in range(len(right)) if j not in used_right and right[j]["gstin"] and right[j]["invoice_no"]]
    if unmatched_l and unmatched_r:
        right_by_gstin: dict[str, list[int]] = defaultdict(list)
        for j in unmatched_r:
            right_by_gstin[right[j]["gstin"]].append(j)

        l_to_r: dict[int, list[int]] = defaultdict(list)
        r_to_l: dict[int, list[int]] = defaultdict(list)
        for li in unmatched_l:
            li_item = left[li]
            l_dt = _try_parse_gst_date(li_item.get("raw_date"), date_format)
            for rj in right_by_gstin.get(li_item["gstin"], []):
                rj_item = right[rj]
                if rj_item.get("match_date") != li_item.get("match_date"):
                    continue
                if li_item["currency"] != rj_item["currency"]:
                    continue
                if abs(li_item["abs_taxable"] - rj_item["abs_taxable"]) > tolerance:
                    continue
                if abs(li_item["abs_total_tax"] - rj_item["abs_total_tax"]) > tolerance:
                    continue
                if id_similarity(li_item["invoice_no"], rj_item["invoice_no"]) < 0.78:
                    continue
                if l_dt is not None:
                    r_dt = _try_parse_gst_date(rj_item.get("raw_date"), date_format)
                    if r_dt is not None and abs((l_dt - r_dt).days) > 15:
                        continue
                l_to_r[li].append(rj)
                r_to_l[rj].append(li)

        for li, rcands in sorted(l_to_r.items()):
            if len(rcands) != 1:
                continue
            rj = rcands[0]
            if len(r_to_l.get(rj, [])) != 1 or rj in used_right:
                continue
            matches[li] = (rj, "probable_typo")
            used_right.add(rj)

    # Pass 4: the same supplier, amounts and date, one on each side, whatever the number says. A voucher number is often booked instead.
    for li, rj in _same_bill_other_number(left, right, set(matches), used_right, tolerance, date_format).items():
        matches[li] = (rj, "other_number")
        used_right.add(rj)

    return matches, used_right


_OTHER_NUMBER_DAYS = 3  # A bill is often entered a day or two after its date.


def _same_bill_other_number(
    left: list[dict[str, Any]], right: list[dict[str, Any]], used_left: set[int], used_right: set[int],
    tolerance: Decimal, date_format: str, *, by_name: bool = False,
) -> dict[int, int]:
    """Pairs with the same supplier, amounts and date where each side has only one candidate."""
    def open_items(items: list[dict[str, Any]], used: set[int]) -> list[tuple[int, dict[str, Any], date]]:
        return [(i, item, day) for i, item in enumerate(items) if i not in used and item["abs_total_tax"] > 0
                and (day := _try_parse_gst_date(item.get("raw_date"), date_format))]

    def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (abs(a["abs_total_tax"] - b["abs_total_tax"]) <= tolerance and abs(a["abs_taxable"] - b["abs_taxable"]) <= tolerance
                and a["currency"] == b["currency"] and (_names_supplier(a, b) if by_name else bool(a["gstin"]) and a["gstin"] == b["gstin"]))

    waiting = open_items(left, used_left)
    pairs = [(i, j) for j, b, b_day in open_items(right, used_right) for i, a, a_day in waiting
             if abs((a_day - b_day).days) <= _OTHER_NUMBER_DAYS and same(a, b)]
    lefts, rights = Counter(i for i, _ in pairs), Counter(j for _, j in pairs)
    return {i: j for i, j in pairs if lefts[i] == rights[j] == 1}


def _names_supplier(book: dict[str, Any], portal: dict[str, Any]) -> bool:
    """The book row names the supplier, in its name or its description."""
    name = normalize_name(portal["vendor_name"])
    return bool(name) and any(name in normalize_name(text) for text in (book["vendor_name"], *book["descriptions"]))


def _registration_questions(
    books: list[dict[str, Any]], portal: list[dict[str, Any]], date_format: str,
) -> dict[int, int]:
    """Identify unique pairs for investigation only, never for an ITC match."""
    def index(rows: list[dict[str, Any]]) -> dict[tuple[Any, ...], list[int]]:
        candidates: dict[tuple[Any, ...], list[int]] = defaultdict(list)
        for idx, row in enumerate(rows):
            name = " ".join(row["vendor_name"].casefold().split())
            if (not name or not row["gstin"] or row["rcm"] == "Y" or row["doc_type"] != "invoice"
                    or row["is_amendment"] or row["taxable"] <= 0):
                continue
            issued = _try_parse_gst_date(row["raw_date"], date_format)
            if issued:
                key = (row["invoice_no"].upper(), name, issued, row["currency"], row["taxable"],
                       row["igst"], row["cgst"], row["sgst"], row["cess"], row["total_tax"])
                candidates[key].append(idx)
        return candidates

    left, right = index(books), index(portal)
    return {ids[0]: right[key][0] for key, ids in left.items()
            if len(ids) == 1 and len(right.get(key, [])) == 1 and books[ids[0]]["gstin"] != portal[right[key][0]]["gstin"]}


def _format_currency_dict(d: dict[str, Decimal]) -> str:
    if not d:
        return "0.00"
    if len(d) == 1:
        currency, amount = next(iter(d.items()))
        return fmt_report_amount(amount, currency)
    return ", ".join(f"{c} {fmt_report_amount(a, c)}" for c, a in sorted(d.items()))


def _record_followup(
    vendor_followup: dict[tuple[str, str], dict[str, Any]],
    *,
    gstin: str,
    vendor_name: str,
    doc_no: str,
    issue_type: str,
    itc_at_risk: Decimal,
    currency: str = "INR",
) -> None:
    fkey = (gstin, vendor_name)
    if fkey not in vendor_followup:
        vendor_followup[fkey] = {
            "gstin": gstin,
            "vendor_name": vendor_name,
            "missing_invoices": [],
            "issue_docs": [],
            "issue_types": [],
            "_doc_risks": {},
            "itc_at_risk_by_currency": {},
        }
    entry = vendor_followup[fkey]
    if issue_type == "in_books_missing_in_gstr2b" and doc_no and doc_no not in entry["missing_invoices"]:
        entry["missing_invoices"].append(doc_no)
    if doc_no and doc_no not in entry["issue_docs"]:
        entry["issue_docs"].append(doc_no)
    if issue_type and issue_type not in entry["issue_types"]:
        entry["issue_types"].append(issue_type)
    doc_key = f"DOC:{doc_no.upper()}" if doc_no else f"UNKEYED:{len(entry['_doc_risks']) + 1}:{issue_type}"
    risk_key = (doc_key, currency)
    if itc_at_risk > entry["_doc_risks"].get(risk_key, Decimal("0")):
        entry["_doc_risks"][risk_key] = itc_at_risk

    by_cur: dict[str, Decimal] = defaultdict(Decimal)
    for (_, c_code), amt in entry["_doc_risks"].items():
        by_cur[c_code] += amt
    entry["itc_at_risk_by_currency"] = dict(by_cur)


def _receipt_invoice_key(row: dict[str, Any], date_format: str) -> tuple[str, str, str, date] | None:
    recipient = str(row.get("recipient_gstin") or "").strip().upper()
    supplier = _supplier_registration(row)
    invoice = str(row.get("invoice_no") or "").strip().upper()
    issued = _try_parse_gst_date(row.get("invoice_date") or row.get("date"), date_format)
    if recipient and supplier and invoice and issued is not None:
        return recipient, supplier, invoice, issued
    return None


def _check_itc_receipt_evidence(
    books: list[dict[str, Any]], receipts: list[dict[str, Any]], date_format: str, default_currency: str | None,
    as_of_date: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    as_of = _try_parse_gst_date(as_of_date, date_format)
    evidence: dict[tuple[str, str, str, date], list[tuple[date, str, dict[str, Any]]]] = defaultdict(list)
    statuses = {"received", "deemed_received", "not_received", "partially_received", "rejected"}
    unresolved_receipts = 0
    for row in receipts:
        key = _receipt_invoice_key(row, date_format)
        observed = _try_parse_gst_date(row.get("evidence_date"), date_format)
        status = str(row.get("receipt_status") or "").strip().lower()
        if key is None or observed is None or status not in statuses or not str(row.get("document_ref") or "").strip():
            unresolved_receipts += 1
        else:
            evidence[key].append((observed, status, row))

    claims: dict[tuple[str, str, str, date], list[tuple[date, Decimal, dict[str, Any]]]] = defaultdict(list)
    unresolved_claims = 0
    positive_claims = 0
    for row in books:
        amount = parse_optional_decimal(row.get("itc_availed_amount"), "itc_availed_amount")
        if amount <= 0:
            continue
        key = _receipt_invoice_key(row, date_format)
        claim_date = _try_parse_gst_date(row.get("itc_claim_date"), date_format)
        if as_of is not None and claim_date is not None and claim_date > as_of:
            continue
        positive_claims += 1
        if key is None or claim_date is None or claim_date < key[3]:
            unresolved_claims += 1
        else:
            claims[key].append((claim_date, amount, row))

    findings: list[dict[str, Any]] = []
    for key, claim_rows in sorted(claims.items()):
        if len(claim_rows) != 1:
            unresolved_claims += len(claim_rows)
            continue
        claim_date, amount, book_row = claim_rows[0]
        observations = [observation for observation in evidence[key] if observation[0] <= claim_date]
        if not observations:
            unresolved_claims += 1
            continue
        last_date = max(observed for observed, _, _ in observations)
        latest = [(status, row) for observed, status, row in observations if observed == last_date]
        book_citation = make_citation(book_row, "Explicit ITC availed amount and claim date")
        latest_statuses = {status for status, _ in latest}
        book_source = book_row.get("_source_file")
        if len(latest_statuses) != 1 or (book_source and any(row.get("_source_file") == book_source for _, row in latest)):
            unresolved_claims += 1
            continue
        status = next(iter(latest_statuses))
        if status in {"received", "deemed_received"}:
            continue
        recipient, supplier, invoice, _ = key
        currency = resolve_currency(book_row, default_currency)
        findings.append({
            "kind": "gst_itc_claim_receipt_exception", "status": "unexplained_anomaly", "evidence_confidence": "medium",
            "gstin": supplier, "recipient_gstin": recipient, "invoice_no": invoice, "currency": currency,
            "excess_amount": fmt_report_amount(amount, currency),
            "calculation": (
                f"Books record {currency} {fmt_report_amount(amount, currency)} ITC availed for {invoice} on {claim_date.isoformat()}. "
                f"The latest linked receiving evidence on or before that date ({last_date.isoformat()}) says {status.replace('_', ' ')}. "
                "The amount is the claim under review."
            ),
            "citations": [book_citation] + [make_citation(row, f"Independent receipt status: {status}") for _, row in latest],
            "alternative_explanations": [
                "A later or separately recorded receipt, delivery to a nominated party, or a corrected claim may explain the exception.",
            ],
        })

    coverage: list[dict[str, Any]] = []
    if not positive_claims:
        coverage.append({"kind": "gst_itc_explicit_claims_missing", "detail": "Supply explicit ITC availed amounts and claim dates. Invoice tax or GSTR-2B availability alone cannot establish a claim."})
    if unresolved_claims or unresolved_receipts:
        coverage.append({
            "kind": "gst_itc_receipt_evidence_unresolved", "claims": unresolved_claims, "evidence_rows": unresolved_receipts,
            "detail": "Supply uniquely scoped claims and dated independent evidence for the receipt status at each claim date.",
        })
    return findings, coverage


def check_gst_itc_reconciliation(
    books: list[dict[str, Any]],
    gstr2b: list[dict[str, Any]],
    *,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = "INR",
    payments: list[dict[str, Any]] | None = None,
    receipt_evidence: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    date_format: str = "%Y-%m-%d",
    verify_gstin_checksum: bool = True,
    screen_blocked_credits: bool = True,
) -> dict[str, Any]:
    """Reconcile purchase register against GSTR-2B across invoices, CDNR notes, ITC eligibility, Sec 17(5), and Rule 37."""
    warnings = (
        detect_prompt_injection_markers(books)
        + detect_prompt_injection_markers(gstr2b)
        + detect_prompt_injection_markers(payments or [])
        + detect_prompt_injection_markers(receipt_evidence or [])
    )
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

    normalized_books = [_normalize_gst_row(r, default_currency) for r in books]
    normalized_portal = [_normalize_gst_row(r, default_currency) for r in gstr2b]
    _scope_reused_numbers(normalized_books, normalized_portal, date_format, coverage)
    b_rows = _aggregate_multiline_rows(normalized_books, "purchase_register", lookalikes)
    g_rows = _aggregate_multiline_rows(normalized_portal, "gstr2b", lookalikes)

    finding_seq = 0
    invalid_groups: dict[tuple[str, str], dict[str, Any]] = {}
    usable: dict[str, list[dict[str, Any]]] = {}
    unresolved_keys: dict[str, set[tuple[str, str]]] = {}

    def invoice_key(item: dict[str, Any]) -> tuple[str, str]:
        return item["doc_type"], item["norm_inv"]

    for label, coll in (("purchase_register", b_rows), ("gstr2b", g_rows)):
        usable[label] = []
        unresolved_keys[label] = set()
        unresolved = []
        for item in coll:
            if item.get("date_ambiguous"):
                continue
            valid_supplier = _is_valid_gstin(item["gstin"], verify_checksum=verify_gstin_checksum)
            if item["norm_inv"] and valid_supplier:
                usable[label].append(item)
            else:
                unresolved.append(item)
                if item["norm_inv"]:
                    unresolved_keys[label].add(invoice_key(item))
            if item["gstin"] and not valid_supplier:
                gkey = (item["gstin"], item["norm_inv"])
                if gkey not in invalid_groups:
                    invalid_groups[gkey] = {
                        "gstin": item["gstin"],
                        "invoice_no": item["invoice_no"],
                        "currency": item["currency"],
                        "tax": item["abs_total_tax"],
                        "labels": [],
                        "rows": [],
                    }
                if label not in invalid_groups[gkey]["labels"]:
                    invalid_groups[gkey]["labels"].append(label)
                invalid_groups[gkey]["rows"].extend(item["rows"])
        if unresolved:
            coverage.append({
                "kind": "gst_document_identity_unresolved",
                "source": label,
                "count": len(unresolved),
                "detail": (
                    f"{label} has records whose supplier GSTIN or invoice number cannot establish document identity. "
                    "Correct them before confirming matches or absence, including possible counterparts with the same invoice number."
                ),
                "citations": [make_citation(item["rows"][0]) for item in unresolved[:8]],
            })

    for _, grp in sorted(invalid_groups.items()):
        finding_seq += 1
        src_labels = " & ".join(grp["labels"])
        syntax_ok = is_valid_indian_gstin(grp["gstin"], verify_checksum=False)
        fail_desc = (
            "Mod-36 check-digit verification"
            if syntax_ok
            else "15-character Indian GSTIN syntax check"
        )
        findings.append(
            {
                "id": f"GST-{finding_seq:03d}",
                "kind": "invalid_gstin_format",
                "status": "verified_discrepancy",
                "evidence_confidence": "high",
                "gstin": grp["gstin"],
                "invoice_no": grp["invoice_no"],
                "currency": grp["currency"],
                "excess_amount": fmt_report_amount(grp["tax"], grp['currency']),
                "calculation": (
                    f"Supplier GSTIN '{grp['gstin']}' in {src_labels} fails {fail_desc} "
                    f"(tax amount = {grp['currency']} {fmt_report_amount(grp['tax'], grp['currency'])})."
                ),
                "citations": [make_citation(r, f"invalid GSTIN={grp['gstin']}") for r in grp["rows"]],
                "alternative_explanations": [
                    "Typographical data-entry error in vendor master or wrong 15th check digit; confirm corrected GSTIN on tax invoice before claiming ITC.",
                ],
            }
        )

    rcm_entries: list[dict[str, Any]] = []
    rcm_tax_total = Decimal("0")
    rcm_tax_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    for item in g_rows:
        if item["rcm"] == "Y":
            signed_rcm = -item["abs_total_tax"] if item["doc_type"] == "credit_note" else item["abs_total_tax"]
            rcm_tax_total += signed_rcm
            rcm_tax_by_cur[item["currency"]] += signed_rcm
            rcm_entries.append(
                {
                    "gstin": item["gstin"],
                    "vendor_name": item["vendor_name"],
                    "invoice_no": item["invoice_no"],
                    "doc_type": item["doc_type"],
                    "total_tax": fmt_report_amount(signed_rcm, item['currency']),
                    "currency": item["currency"],
                    "citations": [make_citation(r, "RCM=Y") for r in item["rows"]],
                }
            )

    b_usable = usable["purchase_register"]
    g_usable = usable["gstr2b"]
    b_usable_ids = {id(r) for r in b_usable}
    b_regular = [r for r in b_rows if r["doc_type"] != "credit_note" and (id(r) in b_usable_ids or r["rcm"] == "Y")]
    g_regular = [r for r in g_usable if r["doc_type"] != "credit_note"]
    b_cn = [r for r in b_usable if r["doc_type"] == "credit_note"]
    g_cn = [r for r in g_usable if r["doc_type"] == "credit_note"]

    reg_matches, matched_g = _match_gst_pairs(b_regular, g_regular, tolerance, date_format=date_format)
    questions = _registration_questions(b_regular, g_regular, date_format)
    questioned_portal: set[int] = set()
    exact_matches = 0
    matched_tax_at_risk = Decimal("0")
    matched_tax_at_risk_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    head_mismatch_tax = Decimal("0")
    head_mismatch_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    missing_in_2b_tax = Decimal("0")
    missing_in_2b_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    missing_in_books_tax = Decimal("0")
    missing_in_books_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    ineligible_itc_tax = Decimal("0")
    ineligible_itc_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    unbooked_cn_itc_risk = Decimal("0")
    unbooked_cn_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    sec17_5_tax = Decimal("0")
    sec17_5_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    sec16_4_tax = Decimal("0")
    sec16_4_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    rule37a_tax = Decimal("0")
    rule37a_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    rule37_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    vendor_followup: dict[tuple[str, str], dict[str, Any]] = {}

    for b_idx, b_item in enumerate(b_regular):
        match_pair = reg_matches.get(b_idx)
        if match_pair is None:
            if b_item["rcm"] == "Y":
                rcm_tax_total += b_item["total_tax"]
                rcm_tax_by_cur[b_item["currency"]] += b_item["total_tax"]
                rcm_entries.append(
                    {
                        "source": "books",
                        "gstin": b_item["gstin"],
                        "vendor_name": b_item["vendor_name"],
                        "invoice_no": b_item["invoice_no"],
                        "doc_type": b_item["doc_type"],
                        "total_tax": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                        "currency": b_item["currency"],
                        "citations": [make_citation(r, "RCM=Y (self-invoice / books)") for r in b_item["rows"]],
                    }
                )
                lookalikes.append(
                    {
                        "kind": "rcm_self_invoice_excluded_from_2b_match",
                        "gstin": b_item["gstin"],
                        "invoice_no": b_item["invoice_no"],
                        "currency": b_item["currency"],
                        "total_tax": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                        "reason": (
                            "Reverse Charge (RCM) book entry excluded from standard GSTR-2B missing-in-portal alert; "
                            "verify Sec 31(3)(f) self-invoice and GSTR-3B Table 3.1(d) payment / Table 4(A)(2)-(3) ITC claim."
                        ),
                        "citations": [make_citation(r, "rcm=Y") for r in b_item["rows"]],
                    }
                )
                continue
            if invoice_key(b_item) in unresolved_keys["gstr2b"]:
                continue
            candidate = questions.get(b_idx)
            if (candidate is not None and candidate not in matched_g and id(b_item) in b_usable_ids
                    and invoice_key(b_item) not in unresolved_keys["purchase_register"]):
                counterpart = g_regular[candidate]
                questioned_portal.add(candidate)
                finding_seq += 1
                findings.append({
                    "id": f"GST-{finding_seq:03d}", "kind": "gst_supplier_registration_difference",
                    "status": "unexplained_anomaly", "evidence_confidence": "medium",
                    "invoice_no": b_item["invoice_no"], "vendor_name": b_item["vendor_name"],
                    "gstin": b_item["gstin"], "portal_gstin": counterpart["gstin"],
                    "currency": b_item["currency"], "excess_amount": None,
                    "calculation": f"Invoice {b_item['invoice_no']} has the same supplier name, date and amounts but different "
                                   f"registrations in books ({b_item['gstin']}) and GSTR-2B ({counterpart['gstin']}).",
                    "citations": [make_citation(row) for row in [*b_item["rows"], *counterpart["rows"]]],
                    "alternative_explanations": ["Different supplier branches or a registration entry error."],
                    "missing_evidence": ["Check the supplier registration on the original invoice before treating these records as a match."],
                })
                _record_followup(vendor_followup, gstin=b_item["gstin"], vendor_name=b_item["vendor_name"],
                                 doc_no=b_item["invoice_no"], issue_type="gst_supplier_registration_difference",
                                 itc_at_risk=Decimal("0"), currency=b_item["currency"])
                continue
            missing_in_2b_tax += b_item["total_tax"]
            missing_in_2b_by_cur[b_item["currency"]] += b_item["total_tax"]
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
                    "excess_amount": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}) in books with ITC "
                        f"{b_item['currency']} {fmt_report_amount(b_item['total_tax'], b_item['currency'])} is absent from GSTR-2B."
                    ),
                    "citations": [make_citation(r, f"ITC={fmt_report_amount(b_item['total_tax'], b_item['currency'])}") for r in b_item["rows"]],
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
                currency=b_item["currency"],
            )
            continue

        g_idx, match_mode = match_pair
        tail_matched = match_mode == "tail"
        g_item = g_regular[g_idx]
        vname = b_item["vendor_name"] or g_item["vendor_name"]
        if match_mode in ("probable_typo", "other_number"):
            other_number = match_mode == "other_number"
            sim_score = id_similarity(b_item["invoice_no"], g_item["invoice_no"])
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gst_probable_invoice_typo_match",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "gstin": b_item["gstin"],
                    "vendor_name": vname,
                    "invoice_no": b_item["invoice_no"],
                    "books_invoice_no": b_item["invoice_no"],
                    "gstr2b_invoice_no": g_item["invoice_no"],
                    "similarity": round(sim_score, 4),
                    "currency": b_item["currency"],
                    "excess_amount": "0.00",
                    "calculation": (
                        f"Probably the same bill under another number: books='{b_item['invoice_no']}' and GSTR-2B='{g_item['invoice_no']}' "
                        f"have the same supplier, amounts and date (tax {b_item['currency']} {fmt_report_amount(b_item['total_tax'], b_item['currency'])}). "
                        "Compare the number on the bill itself."
                        if other_number else
                        f"Probable invoice-number typo under same GSTIN {b_item['gstin']} and matching taxable/tax amounts "
                        f"({b_item['currency']} {fmt_report_amount(b_item['total_tax'], b_item['currency'])}): books='{b_item['invoice_no']}' vs "
                        f"GSTR-2B='{g_item['invoice_no']}' (similarity={sim_score:.2f})."
                    ),
                    "citations": [
                        *[make_citation(r, f"books inv={b_item['invoice_no']}") for r in b_item["rows"]],
                        *[make_citation(r, f"gstr2b inv={g_item['invoice_no']}") for r in g_item["rows"]],
                    ],
                    "alternative_explanations": [
                        "Data-entry transposition or punctuation typo in invoice number between purchase register and supplier GSTR-1 (correct before GST IMS / GSTR-9 filing).",
                        "Two distinct invoices of identical value under the same GSTIN; verify original supplier PDF copy.",
                    ],
                }
            )
            _record_followup(
                vendor_followup,
                gstin=b_item["gstin"],
                vendor_name=vname,
                doc_no=f"{b_item['invoice_no']} (~{g_item['invoice_no']})",
                issue_type="gst_probable_invoice_typo_match",
                itc_at_risk=Decimal("0"),
                currency=b_item["currency"],
            )
        if b_item["currency"] != g_item["currency"]:
            matched_tax_at_risk += b_item["total_tax"]
            matched_tax_at_risk_by_cur[b_item["currency"]] += b_item["total_tax"]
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
                    "excess_amount": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}) has mismatched currencies: "
                        f"books={b_item['currency']} {fmt_report_amount(b_item['total_tax'], b_item['currency'])} vs GSTR-2B={g_item['currency']} {fmt_report_amount(g_item['total_tax'], g_item['currency'])}."
                    ),
                    "citations": [make_citation(r, "books currency") for r in b_item["rows"]]
                    + [make_citation(r, "gstr2b currency") for r in g_item["rows"]],
                    "alternative_explanations": ["INR conversion missing in books or foreign-currency column mapped without FX conversion."],
                }
            )
            continue
        b_intra = b_item["cgst"] + b_item["sgst"]
        g_intra = g_item["cgst"] + g_item["sgst"]
        b_has_split = (b_item["igst"] + b_intra) > Decimal("0")
        g_has_split = (g_item["igst"] + g_intra) > Decimal("0")
        igst_diff = abs(b_item["igst"] - g_item["igst"])
        intra_diff = abs(b_intra - g_intra)
        head_mismatch = (
            b_has_split
            and g_has_split
            and (
                (igst_diff > tolerance and intra_diff > tolerance)
                or ((b_item["igst"] > Decimal("0")) != (g_item["igst"] > Decimal("0")) and igst_diff > tolerance)
                or ((b_intra > Decimal("0")) != (g_intra > Decimal("0")) and intra_diff > tolerance)
            )
        )

        if g_item["itcavl"] == "N":
            ineligible_itc_tax += b_item["total_tax"]
            ineligible_itc_by_cur[b_item["currency"]] += b_item["total_tax"]
            finding_seq += 1
            rsn_note = f" (GSTR-2B reason: {g_item['itc_reason']})" if g_item["itc_reason"] else ""
            head_note = (
                f" Also note tax-head swap: books IGST={fmt_report_amount(b_item['igst'], b_item['currency'])}, CGST+SGST={fmt_report_amount(b_item['cgst'] + b_item['sgst'], b_item['currency'])} "
                f"vs GSTR-2B IGST={fmt_report_amount(g_item['igst'], g_item['currency'])}, CGST+SGST={fmt_report_amount(g_item['cgst'] + g_item['sgst'], g_item['currency'])}."
                if head_mismatch
                else ""
            )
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
                    "excess_amount": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}) is present in GSTR-2B with itcavl='N'{rsn_note}; "
                        f"books tax of {b_item['currency']} {fmt_report_amount(b_item['total_tax'], b_item['currency'])} is marked ineligible for ITC.{head_note}"
                    ),
                    "citations": [
                        *[make_citation(r, f"books tax={fmt_report_amount(b_item['total_tax'], b_item['currency'])}") for r in b_item["rows"]],
                        *[make_citation(r, f"itcavl=N{' rsn=' + g_item['itc_reason'] if g_item['itc_reason'] else ''}") for r in g_item["rows"]],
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
                currency=b_item["currency"],
            )
            continue

        taxable_diff = abs(b_item["taxable"] - g_item["taxable"])
        tax_diff = b_item["total_tax"] - g_item["total_tax"]

        if taxable_diff <= tolerance and abs(tax_diff) <= tolerance:
            if head_mismatch:
                head_mismatch_tax += b_item["total_tax"]
                head_mismatch_by_cur[b_item["currency"]] += b_item["total_tax"]
                finding_seq += 1
                findings.append(
                    {
                        "id": f"GST-{finding_seq:03d}",
                        "kind": "gst_tax_head_mismatch",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "gstin": b_item["gstin"],
                        "vendor_name": vname,
                        "invoice_no": b_item["invoice_no"],
                        "currency": b_item["currency"],
                        "excess_amount": fmt_report_amount(b_item["total_tax"], b_item['currency']),
                        "calculation": (
                            f"Invoice {b_item['invoice_no']} ({b_item['gstin']}): total tax matches ({fmt_report_amount(b_item['total_tax'], b_item['currency'])}) "
                            f"but tax heads swap IGST vs CGST/SGST (books IGST={fmt_report_amount(b_item['igst'], b_item['currency'])}, CGST+SGST={fmt_report_amount(b_item['cgst'] + b_item['sgst'], b_item['currency'])} "
                            f"vs GSTR-2B IGST={fmt_report_amount(g_item['igst'], g_item['currency'])}, CGST+SGST={fmt_report_amount(g_item['cgst'] + g_item['sgst'], g_item['currency'])})."
                        ),
                        "citations": [
                            *[make_citation(r, "books tax-head") for r in b_item["rows"]],
                            *[make_citation(r, "gstr2b tax-head") for r in g_item["rows"]],
                        ],
                        "alternative_explanations": [
                            "Place-of-Supply (POS) / inter-state vs intra-state classification error between supplier GSTR-1 and purchase register.",
                        ],
                    }
                )
                _record_followup(
                    vendor_followup,
                    gstin=b_item["gstin"],
                    vendor_name=vname,
                    doc_no=b_item["invoice_no"],
                    issue_type="gst_tax_head_mismatch",
                    itc_at_risk=b_item["total_tax"],
                    currency=b_item["currency"],
                )
            elif match_mode != "probable_typo":
                exact_matches += 1
                if taxable_diff > Decimal("0") or abs(tax_diff) > Decimal("0") or tail_matched:
                    lookalikes.append(
                        {
                            "kind": "gst_rounding_within_tolerance",
                            "gstin": b_item["gstin"],
                            "books_invoice_no": b_item["invoice_no"],
                            "gstr2b_invoice_no": g_item["invoice_no"],
                            "tax_diff": fmt_report_amount(abs(tax_diff), b_item['currency']),
                            "currency": b_item["currency"],
                            "reason": "Books and GSTR-2B match within ₹1 rounding / normalized invoice format tolerance.",
                            "citations": [make_citation(r) for r in b_item["rows"]] + [make_citation(r) for r in g_item["rows"]],
                        }
                    )
        else:
            itc_risk = max(Decimal("0"), tax_diff)
            underclaimed = max(Decimal("0"), -tax_diff)
            matched_tax_at_risk += itc_risk
            matched_tax_at_risk_by_cur[b_item["currency"]] += itc_risk
            finding_seq += 1
            extra_under = f"; potential underclaimed ITC = {fmt_report_amount(underclaimed, b_item['currency'])}" if underclaimed > Decimal("0") else ""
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
                    "excess_amount": fmt_report_amount(itc_risk, b_item['currency']),
                    "underclaimed_itc": fmt_report_amount(underclaimed, b_item['currency']) if underclaimed > Decimal("0") else None,
                    "calculation": (
                        f"Invoice {b_item['invoice_no']} ({b_item['gstin']}): books taxable={fmt_report_amount(b_item['taxable'], b_item['currency'])}, "
                        f"tax={fmt_report_amount(b_item['total_tax'], b_item['currency'])} vs GSTR-2B taxable={fmt_report_amount(g_item['taxable'], g_item['currency'])}, "
                        f"tax={fmt_report_amount(g_item['total_tax'], g_item['currency'])} (excess ITC claimed in books = {fmt_report_amount(itc_risk, b_item['currency'])}{extra_under})."
                    ),
                    "citations": [
                        *[make_citation(r, f"books tax={fmt_report_amount(b_item['total_tax'], b_item['currency'])}") for r in b_item["rows"]],
                        *[make_citation(r, f"gstr2b tax={fmt_report_amount(g_item['total_tax'], g_item['currency'])}") for r in g_item["rows"]],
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
                    currency=b_item["currency"],
                )

    # A book row without a usable registration cannot confirm a match, but it can show that the bill was entered.
    entered = [b for b in b_rows if b["doc_type"] != "credit_note" and id(b) not in b_usable_ids]
    probable = {j: entered[i] for i, j in _same_bill_other_number(
        entered, g_regular, set(), matched_g | questioned_portal, tolerance, date_format, by_name=True).items()}
    for idx, g_item in enumerate(g_regular):
        if idx in matched_g or idx in questioned_portal or invoice_key(g_item) in unresolved_keys["purchase_register"]:
            continue
        if booked := probable.get(idx):
            finding_seq += 1
            findings.append({
                "id": f"GST-{finding_seq:03d}", "kind": "gst_probable_invoice_typo_match", "status": "unexplained_anomaly",
                "evidence_confidence": "medium", "gstin": g_item["gstin"], "vendor_name": g_item["vendor_name"],
                "invoice_no": g_item["invoice_no"], "books_invoice_no": booked["invoice_no"], "gstr2b_invoice_no": g_item["invoice_no"],
                "similarity": round(id_similarity(booked["invoice_no"], g_item["invoice_no"]), 4),
                "currency": g_item["currency"], "excess_amount": "0.00",
                "calculation": (
                    f"Bill {g_item['invoice_no']} from {g_item['vendor_name']} in GSTR-2B is probably in the books as "
                    f"'{booked['invoice_no'] or 'an entry without a bill number'}'. The supplier, amounts and date are the same, but the books row has no usable GSTIN."),
                "citations": [*[make_citation(r, "books entry") for r in booked["rows"]], *[make_citation(r, "GSTR-2B entry") for r in g_item["rows"]]],
                "alternative_explanations": ["Two separate bills of the same value on the same date. Compare the number on the bill itself."],
            })
            continue
        missing_in_books_tax += g_item["total_tax"]
        missing_in_books_by_cur[g_item["currency"]] += g_item["total_tax"]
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
                "excess_amount": fmt_report_amount(g_item["total_tax"], g_item['currency']),
                "calculation": (
                    f"Invoice {g_item['invoice_no']} ({g_item['gstin']}, {g_item['vendor_name']}) with tax "
                    f"{g_item['currency']} {fmt_report_amount(g_item['total_tax'], g_item['currency'])} appears in GSTR-2B but is missing in books."
                ),
                "citations": [make_citation(r, "in GSTR-2B only") for r in g_item["rows"]],
                "alternative_explanations": [
                    "Genuine supplier invoice not yet entered in purchase register (missed expense / ITC).",
                    "Supplier mistakenly tagged your GSTIN on GSTR-1 (consider rejecting via GST IMS portal after CA review).",
                ],
            }
        )

    # Reconcile GSTR-2B CDNR credit notes against purchase register credit notes (three-pass + head checks)
    cn_matches, matched_b_cn = _match_gst_pairs(g_cn, b_cn, tolerance, date_format=date_format)
    for g_idx, g_item in enumerate(g_cn):
        match_pair = cn_matches.get(g_idx)
        if match_pair is None:
            if invoice_key(g_item) in unresolved_keys["purchase_register"]:
                continue
            unbooked_cn_itc_risk += g_item["abs_total_tax"]
            unbooked_cn_by_cur[g_item["currency"]] += g_item["abs_total_tax"]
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
                    "excess_amount": fmt_report_amount(g_item["abs_total_tax"], g_item['currency']),
                    "calculation": (
                        f"Supplier credit note {g_item['invoice_no']} ({g_item['gstin']}, {g_item['vendor_name']}) reducing ITC by "
                        f"{g_item['currency']} {fmt_report_amount(g_item['abs_total_tax'], g_item['currency'])} appears in GSTR-2B CDNR but is missing in books."
                    ),
                    "citations": [
                        make_citation(r, f"CN tax={fmt_report_amount(g_item['abs_total_tax'], g_item['currency'])} itcavl={g_item['itcavl']}")
                        for r in g_item["rows"]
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
                currency=g_item["currency"],
            )
            continue

        b_idx, cn_match_mode = match_pair
        tail_matched = cn_match_mode in {"tail", "probable_typo"}
        b_item = b_cn[b_idx]
        vname = b_item["vendor_name"] or g_item["vendor_name"]
        cn_has_split_b = (abs(b_item["igst"]) + abs(b_item["cgst"]) + abs(b_item["sgst"])) > Decimal("0")
        cn_has_split_g = (abs(g_item["igst"]) + abs(g_item["cgst"]) + abs(g_item["sgst"])) > Decimal("0")
        cn_igst_diff = abs(abs(b_item["igst"]) - abs(g_item["igst"]))
        cn_intra_diff = abs(abs(b_item["cgst"] + b_item["sgst"]) - abs(g_item["cgst"] + g_item["sgst"]))
        cn_head_mismatch = cn_has_split_b and cn_has_split_g and (cn_igst_diff > tolerance or cn_intra_diff > tolerance)

        if g_item["itcavl"] == "N":
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gstr2b_itc_ineligible",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "gstin": b_item["gstin"],
                    "vendor_name": vname,
                    "invoice_no": b_item["invoice_no"],
                    "currency": b_item["currency"],
                    "excess_amount": "0.00",
                    "calculation": (
                        f"Credit note {b_item['invoice_no']} ({b_item['gstin']}, reversal tax {fmt_report_amount(b_item['abs_total_tax'], b_item['currency'])}) "
                        "is marked itcavl='N' in GSTR-2B CDNR; confirm whether reversal impact is handled outside ITC availability."
                    ),
                    "citations": [
                        *[make_citation(r, "books CN") for r in b_item["rows"]],
                        *[make_citation(r, "gstr2b CDNR itcavl=N") for r in g_item["rows"]],
                    ],
                    "alternative_explanations": ["Ineligible or cut-off credit note treatment in GSTR-2B CDNR; review with CA."],
                }
            )
            continue

        cn_taxable_diff = abs(b_item["abs_taxable"] - g_item["abs_taxable"])
        cn_tax_diff = abs(b_item["abs_total_tax"] - g_item["abs_total_tax"])
        if cn_taxable_diff <= tolerance and cn_tax_diff <= tolerance:
            if cn_head_mismatch:
                head_mismatch_tax += b_item["abs_total_tax"]
                head_mismatch_by_cur[b_item["currency"]] += b_item["abs_total_tax"]
                finding_seq += 1
                findings.append(
                    {
                        "id": f"GST-{finding_seq:03d}",
                        "kind": "gst_tax_head_mismatch",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "gstin": b_item["gstin"],
                        "vendor_name": vname,
                        "invoice_no": b_item["invoice_no"],
                        "currency": b_item["currency"],
                        "excess_amount": fmt_report_amount(b_item["abs_total_tax"], b_item['currency']),
                        "calculation": (
                            f"Credit note {b_item['invoice_no']} ({b_item['gstin']}): total tax matches "
                            "but IGST vs CGST/SGST tax heads differ between books and GSTR-2B CDNR."
                        ),
                        "citations": [
                            *[make_citation(r, "books CN tax-head") for r in b_item["rows"]],
                            *[make_citation(r, "gstr2b CDNR tax-head") for r in g_item["rows"]],
                        ],
                        "alternative_explanations": ["Place-of-Supply mismatch on credit note between books and supplier GSTR-1."],
                    }
                )
            else:
                exact_matches += 1
                if cn_taxable_diff > Decimal("0") or cn_tax_diff > Decimal("0") or tail_matched:
                    lookalikes.append(
                        {
                            "kind": "gst_rounding_within_tolerance",
                            "gstin": b_item["gstin"],
                            "books_invoice_no": b_item["invoice_no"],
                            "gstr2b_invoice_no": g_item["invoice_no"],
                            "tax_diff": fmt_report_amount(cn_tax_diff, b_item['currency']),
                            "currency": b_item["currency"],
                            "reason": "Credit note matched between purchase register and GSTR-2B CDNR within tolerance.",
                            "citations": [make_citation(r) for r in b_item["rows"]] + [make_citation(r) for r in g_item["rows"]],
                        }
                    )
        else:
            itc_risk = max(Decimal("0"), g_item["abs_total_tax"] - b_item["abs_total_tax"])
            matched_tax_at_risk += itc_risk
            matched_tax_at_risk_by_cur[b_item["currency"]] += itc_risk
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
                    "excess_amount": fmt_report_amount(itc_risk, b_item['currency']),
                    "calculation": (
                        f"Credit note {b_item['invoice_no']} ({b_item['gstin']}): books tax={fmt_report_amount(b_item['abs_total_tax'], b_item['currency'])} vs "
                        f"GSTR-2B CDNR tax={fmt_report_amount(g_item['abs_total_tax'], g_item['currency'])} (unreversed ITC risk = {fmt_report_amount(itc_risk, b_item['currency'])})."
                    ),
                    "citations": [
                        *[make_citation(r, f"books CN tax={fmt_report_amount(b_item['abs_total_tax'], b_item['currency'])}") for r in b_item["rows"]],
                        *[make_citation(r, f"gstr2b CN tax={fmt_report_amount(g_item['abs_total_tax'], g_item['currency'])}") for r in g_item["rows"]],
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
                    currency=b_item["currency"],
                )

    for b_idx, b_item in enumerate(b_cn):
        if b_idx in matched_b_cn or invoice_key(b_item) in unresolved_keys["gstr2b"]:
            continue
        finding_seq += 1
        findings.append(
            {
                "id": f"GST-{finding_seq:03d}",
                "kind": "credit_note_in_books_missing_in_gstr2b",
                "status": "unexplained_anomaly",
                "evidence_confidence": "medium",
                "gstin": b_item["gstin"],
                "vendor_name": b_item["vendor_name"],
                "invoice_no": b_item["invoice_no"],
                "currency": b_item["currency"],
                "excess_amount": fmt_report_amount(b_item["abs_total_tax"], b_item['currency']),
                "calculation": (
                    f"Credit note {b_item['invoice_no']} ({b_item['gstin']}) reversing {b_item['currency']} {fmt_report_amount(b_item['abs_total_tax'], b_item['currency'])} "
                    "is recorded in books but absent from GSTR-2B CDNR."
                ),
                "citations": [make_citation(r, "books CN absent in CDNR") for r in b_item["rows"]],
                "alternative_explanations": [
                    "Supplier has not yet uploaded the credit note in GSTR-1 or recorded under an amended period.",
                    "Internal debit adjustment booked directly in purchase register without a supplier GST credit note.",
                ],
            }
        )

    # CGST Sec 17(5) blocked-credit keyword & numeric HSN/SAC screening on purchase register ITC claims
    sec17_5_tax = Decimal("0")
    if screen_blocked_credits:
        for item in b_rows:
            if item["doc_type"] == "credit_note" or item["itcavl"] == "N" or item["abs_total_tax"] <= Decimal("0"):
                continue
            desc_text = " ".join(item.get("descriptions") or [])
            hit = _BLOCKED_CREDIT_17_5_RE.search(desc_text) if desc_text else None
            hsn_codes = item.get("hsn_codes") or []
            matched_code = ""
            matched_hsn_desc = ""
            for c_val in hsn_codes:
                for pfx, desc_lbl in _BLOCKED_HSN_SAC_PREFIXES:
                    if c_val.startswith(pfx):
                        matched_code = c_val
                        matched_hsn_desc = desc_lbl
                        break
                if matched_code:
                    break
            if hit or matched_code:
                finding_seq += 1
                sec17_5_tax += item["abs_total_tax"]
                sec17_5_by_cur[item["currency"]] += item["abs_total_tax"]
                reasons_17_5: list[str] = []
                cite_tags: list[str] = []
                if hit:
                    reasons_17_5.append(f"keyword '{hit.group(0)}'")
                    cite_tags.append(f"keyword='{hit.group(0)}'")
                if matched_code:
                    reasons_17_5.append(matched_hsn_desc)
                    cite_tags.append(f"hsn_sac={matched_code}")
                findings.append(
                    {
                        "id": f"GST-{finding_seq:03d}",
                        "kind": "gst_sec17_5_blocked_credit_risk",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "medium",
                        "gstin": item["gstin"],
                        "vendor_name": item["vendor_name"],
                        "invoice_no": item["invoice_no"],
                        "matched_term": hit.group(0).lower() if hit else "",
                        "matched_hsn_sac": matched_code,
                        "currency": item["currency"],
                        "excess_amount": fmt_report_amount(item["abs_total_tax"], item['currency']),
                        "calculation": (
                            f"Purchase register invoice {item['invoice_no']} ({item['vendor_name'] or item['gstin']}) "
                            f"claims ITC of {item['currency']} {fmt_report_amount(item['abs_total_tax'], item['currency'])} matching "
                            f"CGST Sec 17(5) blocked-credit {' and '.join(reasons_17_5)}."
                        ),
                        "citations": [
                            make_citation(r, f"Sec 17(5) {', '.join(cite_tags)}, tax={fmt_report_amount(item['abs_total_tax'], item['currency'])}")
                            for r in item["rows"]
                        ],
                        "alternative_explanations": [
                            "Onward taxable supply of the same category (e.g., sub-contracted event/catering or motor vehicle dealer/driver training).",
                            "Statutory obligation under labour/welfare law (Sec 17(5)(b) proviso) or plant & machinery exception; confirm eligibility with CA.",
                        ],
                    }
                )

    # CGST Sec 16(4) FY cutoff check (Nov 30 of following FY when as_of_date is supplied)
    sec16_4_tax = Decimal("0")
    if as_of_date:
        ref16_dt = _try_parse_gst_date(as_of_date, date_format)
        if ref16_dt is not None:
            for item in b_rows:
                if item["doc_type"] == "credit_note" or item["itcavl"] == "N" or item["abs_total_tax"] <= Decimal("0"):
                    continue
                inv_dt = _try_parse_gst_date(item.get("raw_date"), date_format)
                if inv_dt is None:
                    continue
                fy_end_year = inv_dt.year + 1 if inv_dt.month >= 4 else inv_dt.year
                cutoff_dt_16 = date(fy_end_year, 11, 30)
                if ref16_dt > cutoff_dt_16:
                    sec16_4_tax += item["abs_total_tax"]
                    sec16_4_by_cur[item["currency"]] += item["abs_total_tax"]
                    finding_seq += 1
                    fy_label = f"FY {fy_end_year - 1}-{str(fy_end_year)[2:]}"
                    findings.append(
                        {
                            "id": f"GST-{finding_seq:03d}",
                            "kind": "gst_sec16_4_time_barred_itc",
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "gstin": item["gstin"],
                            "vendor_name": item["vendor_name"],
                            "invoice_no": item["invoice_no"],
                            "invoice_date": inv_dt.isoformat(),
                            "financial_year": fy_label,
                            "cutoff_date": cutoff_dt_16.isoformat(),
                            "currency": item["currency"],
                            "excess_amount": fmt_report_amount(item["abs_total_tax"], item['currency']),
                            "calculation": (
                                f"Invoice {item['invoice_no']} ({item['vendor_name'] or item['gstin']}, dated {inv_dt.isoformat()}, {fy_label}) "
                                f"with tax {item['currency']} {fmt_report_amount(item['abs_total_tax'], item['currency'])} exceeds the CGST Sec 16(4) November 30 statutory ITC cutoff "
                                f"({cutoff_dt_16.isoformat()}) as of {ref16_dt.isoformat()}."
                            ),
                            "citations": [
                                make_citation(r, f"inv_date={inv_dt.isoformat()} cutoff={cutoff_dt_16.isoformat()}")
                                for r in item["rows"]
                            ],
                            "alternative_explanations": [
                                "Credit was already availed in an earlier GSTR-3B return filed on or before November 30.",
                                "Valid re-availment of credit previously reversed under Rule 37 or Rule 37A (exempt from Sec 16(4) time bar).",
                            ],
                        }
                    )

    # CGST Rule 37A supplier GSTR-3B non-filing reversal risk (when 3B filing status column is present in GSTR-2B)
    rule37a_tax = Decimal("0")
    for g_item in g_regular:
        if g_item["itcavl"] == "N" or g_item["abs_total_tax"] <= Decimal("0"):
            continue
        st_tok = str(g_item.get("supplier_3b_status") or "").strip().lower()
        if st_tok in {"n", "no", "false", "0", "not filed", "unfiled", "pending", "defaulted"}:
            rule37a_tax += g_item["abs_total_tax"]
            rule37a_by_cur[g_item["currency"]] += g_item["abs_total_tax"]
            finding_seq += 1
            findings.append(
                {
                    "id": f"GST-{finding_seq:03d}",
                    "kind": "gst_rule37a_supplier_3b_unfiled_risk",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "gstin": g_item["gstin"],
                    "vendor_name": g_item["vendor_name"],
                    "invoice_no": g_item["invoice_no"],
                    "supplier_3b_status": g_item.get("supplier_3b_status"),
                    "currency": g_item["currency"],
                    "excess_amount": fmt_report_amount(g_item["abs_total_tax"], g_item['currency']),
                    "calculation": (
                        f"Supplier {g_item['vendor_name'] or g_item['gstin']} reported invoice {g_item['invoice_no']} in GSTR-1/2B "
                        f"({g_item['currency']} {fmt_report_amount(g_item['abs_total_tax'], g_item['currency'])}) but supplier GSTR-3B status is '{g_item['supplier_3b_status']}'. "
                        "For Rule 37A, verify the financial year the buyer availed the credit and whether the supplier filed "
                        "by 30 September following that year before determining any 30 November reversal."
                    ),
                    "citations": [
                        make_citation(r, f"supplier_3b_status={g_item['supplier_3b_status']}")
                        for r in g_item["rows"]
                    ],
                    "alternative_explanations": [
                        "Quarterly QRMP supplier whose GSTR-3B return is due at quarter-end rather than monthly.",
                        "Stale GSTR-2B JSON extract; refresh supplier GSTR-3B filing status on GST portal before Nov 30 reversal.",
                    ],
                }
            )
            _record_followup(
                vendor_followup,
                gstin=g_item["gstin"],
                vendor_name=g_item["vendor_name"],
                doc_no=g_item["invoice_no"],
                issue_type="gst_rule37a_supplier_3b_unfiled_risk",
                itc_at_risk=g_item["abs_total_tax"],
                currency=g_item["currency"],
            )

    # CGST Rule 37: 180-day supplier non-payment ITC reversal risk (RCM supplies exempt per first proviso)
    rule37_tax = Decimal("0")
    if payments is not None:
        pos_pays_37: list[dict[str, Any]] = []
        rev_pays_37: list[dict[str, Any]] = []
        cross_border_pays: dict[str, Decimal] = defaultdict(Decimal)
        cross_border_count = 0
        undated_payment_count = 0
        explicit_ref_date = _try_parse_gst_date(as_of_date, date_format) if as_of_date else None
        if as_of_date and explicit_ref_date is None:
            raise ValueError("Invalid GST as-of date. Use YYYY-MM-DD or the selected date format.")
        max_seen_dt: date | None = None
        for item in b_rows:
            dt = _try_parse_gst_date(item.get("raw_date"), date_format)
            if dt is not None:
                max_seen_dt = dt if max_seen_dt is None else max(max_seen_dt, dt)
        for prow in payments:
            p_amt = parse_optional_decimal(prow.get("amount"), "payment.amount")
            if p_amt is None:
                continue
            p_cur = resolve_currency(prow, default_currency)
            p_dt = _try_parse_gst_date(prow.get("date") or prow.get("payment_date"), date_format)
            if p_dt is None:
                if p_amt:
                    undated_payment_count += 1
                continue
            if explicit_ref_date is not None and p_dt > explicit_ref_date:
                continue
            if p_dt is not None:
                max_seen_dt = p_dt if max_seen_dt is None else max(max_seen_dt, p_dt)
            p_inv = str(prow.get("invoice_ref") or prow.get("invoice_no") or prow.get("invoice_id") or prow.get("ref_no") or "").strip()
            p_gstin = _supplier_registration(prow)
            p_vnorm = normalize_name(str(prow.get("vendor_name") or ""))
            tds = parse_optional_decimal(prow.get("tds_amount"), "payment.tds_amount") if p_inv else Decimal("0")
            if tds < Decimal("0"):
                raise ValueError("Rule 37 payment.tds_amount must be nonnegative.")
            settlement = abs(p_amt) + tds
            if (
                p_cur != "INR"
                and p_amt > Decimal("0")
                and not is_credit_or_reversal(prow, p_amt)
                and (not p_gstin or not is_valid_indian_gstin(p_gstin, verify_checksum=False))
            ):
                cross_border_pays[p_cur] += abs(p_amt)
                cross_border_count += 1
            p_entry: dict[str, Any] = {
                "row": prow,
                "amount": settlement,
                "rem": settlement,
                "currency": p_cur,
                "date": p_dt,
                "gstin": p_gstin,
                "vendor_norm": p_vnorm,
                "vendor_key": vendor_key(prow),
                "norm_inv": normalize_id(p_inv),
            }
            if p_amt < Decimal("0") or is_credit_or_reversal(prow, p_amt):
                if p_entry["amount"] > Decimal("0"):
                    rev_pays_37.append(p_entry)
            else:
                pos_pays_37.append(p_entry)

        # Net reversals/bounces against matching positive supplier payouts so bounced disbursements do not mask unpaid ITC
        rev_pays_37.sort(key=lambda r: (0 if r["norm_inv"] else 1, r["date"] or date.min, r["amount"]))
        for rev in rev_pays_37:
            rem_rev = rev["amount"]
            for pos in pos_pays_37:
                if rem_rev <= Decimal("0"):
                    break
                if pos["rem"] <= Decimal("0"):
                    continue
                if pos["currency"] != rev["currency"]:
                    continue
                same_sup = bool(
                    pos["gstin"] == rev["gstin"] if rev["gstin"] and pos["gstin"]
                    else rev["vendor_norm"] and pos["vendor_norm"] == rev["vendor_norm"]
                )
                if not same_sup:
                    continue
                if rev["norm_inv"] and pos["norm_inv"] != rev["norm_inv"]:
                    continue
                if pos["date"] and rev["date"] and rev["date"] < pos["date"]:
                    continue
                ded = min(pos["rem"], rem_rev)
                pos["rem"] -= ded
                rem_rev -= ded

        if cross_border_pays:
            cur_summary = ", ".join(f"{c} {fmt_report_amount(a, c)}" for c, a in sorted(cross_border_pays.items()))
            coverage.append(
                {
                    "kind": "cross_border_import_of_services_rcm_advisory",
                    "payment_count": cross_border_count,
                    "amounts_by_currency": {c: fmt_report_amount(a, c) for c, a in sorted(cross_border_pays.items())},
                    "detail": (
                        f"Payments include {cross_border_count} cross-border non-INR disbursement(s) without Indian GSTIN ({cur_summary}). "
                        "Cross-border import of services from overseas suppliers is not reported in GSTR-2B but attracts "
                        "statutory Reverse Charge Mechanism (RCM) IGST liability u/s 5(3) of the IGST Act, 2017 "
                        "(payable in cash via GSTR-3B Table 3.1(d) with self-invoicing u/s 31(3)(f) before claiming ITC)."
                    ),
                }
            )

        parsed_pays = [
            {**p, "amount": p["rem"]}
            for p in pos_pays_37
            if p["rem"] > Decimal("0")
        ]
        parsed_pays.sort(key=lambda p: (p["date"] or date.min, p["norm_inv"], p["amount"]))

        if undated_payment_count:
            coverage.append({
                "kind": "rule37_undated_payments_excluded",
                "detail": f"Excluded {undated_payment_count} undated payment row(s) from the 180-day settlement calculation.",
            })
        ref_dt = explicit_ref_date
        if ref_dt is None:
            ref_dt = max_seen_dt or date.today()
            coverage.append(
                {
                    "kind": "as_of_date_inferred",
                    "detail": f"No valid --as-of-date supplied for Rule 37 180-day test; reference date inferred as {ref_dt.isoformat()}.",
                }
            )
        missing_date_rows = 0

        eligible_rule37_rows: list[tuple[date, dict[str, Any]]] = []
        for item in b_rows:
            if item["doc_type"] == "credit_note" or item["itcavl"] == "N" or item["abs_total_tax"] <= Decimal("0"):
                continue
            if item["rcm"] == "Y":
                lookalikes.append(
                    {
                        "kind": "rule37_rcm_exempt",
                        "gstin": item["gstin"],
                        "invoice_no": item["invoice_no"],
                        "reason": "CGST Rule 37(1) first proviso exempts Reverse Charge (RCM) supplies from the 180-day supplier payment ITC reversal rule.",
                        "citations": [make_citation(r, "rcm=Y") for r in item["rows"]],
                    }
                )
                continue
            inv_dt = _try_parse_gst_date(item.get("raw_date"), date_format)
            if inv_dt is None:
                missing_date_rows += 1
                continue
            if (ref_dt - inv_dt).days <= 180:
                continue
            eligible_rule37_rows.append((inv_dt, item))

        eligible_rule37_rows.sort(key=lambda pair: (pair[0], pair[1]["invoice_no"]))
        for inv_dt, item in eligible_rule37_rows:
            days_old = (ref_dt - inv_dt).days
            cutoff_dt = inv_dt + timedelta(days=180)
            advance_floor_dt = inv_dt - timedelta(days=180)
            b_vnorm = normalize_name(item["vendor_name"])
            inv_gross = (
                item["invoice_value"]
                if item.get("invoice_value", Decimal("0")) > Decimal("0")
                else (item["abs_taxable"] + item["abs_total_tax"])
            )
            supplier_pays = [
                p for p in parsed_pays
                if p["currency"] == item["currency"]
                and (
                    p["gstin"] == item["gstin"] if p["gstin"] and item["gstin"]
                    else bool(b_vnorm and p["vendor_norm"] == b_vnorm)
                )
            ]
            linked_pays = [
                p for p in supplier_pays
                if p["norm_inv"] and p["norm_inv"] == item["norm_inv"]
            ]
            paid_within = Decimal("0")
            for p in linked_pays:
                if advance_floor_dt <= p["date"] <= cutoff_dt:
                    allocated = min(p["rem"], inv_gross - paid_within)
                    p["rem"] -= allocated
                    paid_within += allocated
            unlinked_used: list[tuple[dict[str, Any], Decimal]] = []
            if paid_within < inv_gross:
                for p in supplier_pays:
                    if p["norm_inv"] or p["rem"] <= Decimal("0"):
                        continue
                    if p["date"] is not None and not (advance_floor_dt <= p["date"] <= cutoff_dt):
                        continue
                    need = inv_gross - paid_within
                    if need <= Decimal("0"):
                        break
                    alloc = min(p["rem"], need)
                    p["rem"] -= alloc
                    paid_within += alloc
                    unlinked_used.append((p, alloc))

            if unlinked_used and paid_within >= inv_gross and inv_gross > Decimal("0"):
                on_acct_sum = sum((amt for _, amt in unlinked_used), Decimal("0"))
                lookalikes.append(
                    {
                        "kind": "rule37_on_account_payment_offset",
                        "gstin": item["gstin"],
                        "invoice_no": item["invoice_no"],
                        "reason": f"Unlinked on-account supplier payments totaling {item['currency']} {fmt_report_amount(on_acct_sum, item['currency'])} settled within 180 days.",
                        "citations": [make_citation(r) for r in item["rows"]]
                        + [make_citation(p["row"]) for p, _ in unlinked_used[:3]],
                    }
                )
                continue

            if inv_gross > Decimal("0") and paid_within < inv_gross:
                paid_late = Decimal("0")
                for p in linked_pays:
                    if p["date"] > cutoff_dt:
                        allocated = min(p["rem"], inv_gross - paid_within - paid_late)
                        p["rem"] -= allocated
                        paid_late += allocated
                unpaid_amount = min(inv_gross, inv_gross - paid_within)
                itc_risk = quantize_money(
                    Fraction(item["abs_total_tax"]) * Fraction(unpaid_amount) / Fraction(inv_gross),
                    item["currency"],
                )
                rule37_tax += itc_risk
                rule37_by_cur[item["currency"]] += itc_risk
                finding_seq += 1
                findings.append(
                    {
                        "id": f"GST-{finding_seq:03d}",
                        "kind": "gst_rule37_unpaid_180d_itc_risk",
                        "status": "unexplained_anomaly" if undated_payment_count else (
                            "corroborated_suspicion" if paid_late > Decimal("0") else "verified_discrepancy"
                        ),
                        "evidence_confidence": "medium" if undated_payment_count else "high",
                        "gstin": item["gstin"],
                        "vendor_name": item["vendor_name"],
                        "invoice_no": item["invoice_no"],
                        "invoice_date": inv_dt.isoformat(),
                        "days_elapsed": days_old,
                        "paid_within_180_days": fmt_report_amount(paid_within, item['currency']),
                        "currency": item["currency"],
                        "excess_amount": fmt_report_amount(itc_risk, item['currency']),
                        "calculation": (
                            f"Invoice {item['invoice_no']} ({item['vendor_name'] or item['gstin']}, dated {inv_dt.isoformat()}) "
                            f"has {days_old} days elapsed as of {ref_dt.isoformat()} (>180 days) with "
                            f"{item['currency']} {fmt_report_amount(paid_within, item['currency'])} paid within 180 days against gross {fmt_report_amount(inv_gross, item['currency'])}; "
                            f"CGST Rule 37 puts {item['currency']} {fmt_report_amount(itc_risk, item['currency'])} ITC at reversal/interest risk."
                            + (f" (Late payment of {fmt_report_amount(paid_late, item['currency'])} recorded after day 180; eligible for re-availment once settled.)" if paid_late > Decimal("0") else "")
                        ),
                        "citations": [
                            make_citation(r, f"inv_date={inv_dt.isoformat()}, tax={fmt_report_amount(item['abs_total_tax'], item['currency'])}")
                            for r in item["rows"]
                        ]
                        + [make_citation(p["row"], f"paid={fmt_report_amount(p['amount'], item['currency'])}") for p in linked_pays[:3]]
                        + [make_citation(p["row"], f"allocated_unlinked={fmt_report_amount(alloc, item['currency'])}") for p, alloc in unlinked_used[:3]],
                        "alternative_explanations": [
                            "Payment made from another bank account, journal adjustment, or retention/security deposit agreement not yet settled.",
                            "Confirm credit note, write-off, or late payment settlement date before reversing & re-availing ITC in GSTR-3B Table 4(B)(2).",
                        ],
                    }
                )
        if missing_date_rows:
            coverage.append(
                {
                    "kind": "rule37_missing_invoice_dates",
                    "count": missing_date_rows,
                    "detail": f"{missing_date_rows} purchase register row(s) lacked parseable invoice dates and were skipped from CGST Rule 37 180-day checks.",
                }
            )

    if receipt_evidence is not None:
        receipt_findings, receipt_coverage = _check_itc_receipt_evidence(books, receipt_evidence, date_format, default_currency, as_of_date)
        for finding in receipt_findings:
            finding_seq += 1
            findings.append({"id": f"GST-{finding_seq:03d}", **finding})
        coverage.extend(receipt_coverage)

    followup_list = [
        {
            "gstin": v["gstin"],
            "vendor_name": v["vendor_name"],
            "missing_invoice_count": len(v["missing_invoices"]),
            "missing_invoices": v["missing_invoices"],
            "issue_count": len(v["issue_docs"]),
            "issue_docs": v["issue_docs"],
            "issue_types": sorted(v["issue_types"]),
            "itc_at_risk": _format_currency_dict(v.get("itc_at_risk_by_currency", {})),
            "itc_at_risk_by_currency": {c: fmt_report_amount(a, c) for c, a in sorted(v.get("itc_at_risk_by_currency", {}).items())},
        }
        for v in sorted(
            vendor_followup.values(),
            key=lambda x: (
                -(max(x.get("itc_at_risk_by_currency", {}).values()) if x.get("itc_at_risk_by_currency") else Decimal("0")),
                x["gstin"],
                x["vendor_name"],
            ),
        )
    ]

    total_itc_risk_by_cur: dict[str, Decimal] = defaultdict(Decimal)
    for d in (missing_in_2b_by_cur, matched_tax_at_risk_by_cur, ineligible_itc_by_cur, unbooked_cn_by_cur, head_mismatch_by_cur):
        for c, a in d.items():
            total_itc_risk_by_cur[c] += a

    return make_check_result(
        check_name="gst_itc",
        parameters={
            "tolerance": fmt_report_amount(tolerance, default_currency or ""),
            "default_currency": default_currency,
            "verify_gstin_checksum": verify_gstin_checksum,
            "screen_blocked_credits": screen_blocked_credits,
            "rule37_payments_checked": payments is not None,
            "receipt_evidence_checked": receipt_evidence is not None,
        },
        input_summary={
            "books_rows": len(books),
            "gstr2b_rows": len(gstr2b),
            "exact_matches": exact_matches,
            "supplier_registration_questions": len(questioned_portal),
            "mismatches_count": sum(1 for f in findings if f["kind"] == "gst_value_or_tax_mismatch"),
            "tax_head_mismatches_count": sum(1 for f in findings if f["kind"] == "gst_tax_head_mismatch"),
            "in_books_missing_in_gstr2b_count": sum(1 for f in findings if f["kind"] == "in_books_missing_in_gstr2b"),
            "in_gstr2b_missing_in_books_count": sum(1 for f in findings if f["kind"] == "in_gstr2b_missing_in_books"),
            "ineligible_itc_count": sum(1 for f in findings if f["kind"] == "gstr2b_itc_ineligible"),
            "unbooked_credit_notes_count": sum(1 for f in findings if f["kind"] == "gstr2b_credit_note_missing_in_books"),
            "sec17_5_blocked_credit_count": sum(1 for f in findings if f["kind"] == "gst_sec17_5_blocked_credit_risk"),
            "sec16_4_time_barred_count": sum(1 for f in findings if f["kind"] == "gst_sec16_4_time_barred_itc"),
            "rule37_unpaid_180d_count": sum(1 for f in findings if f["kind"] == "gst_rule37_unpaid_180d_itc_risk"),
            "rule37a_supplier_3b_unfiled_count": sum(1 for f in findings if f["kind"] == "gst_rule37a_supplier_3b_unfiled_risk"),
            "probable_typo_matches_count": sum(1 for f in findings if f["kind"] == "gst_probable_invoice_typo_match"),
            "rcm_invoices_count": len(rcm_entries),
            "rcm_tax_total": _format_currency_dict(rcm_tax_by_cur),
            "rcm_entries": rcm_entries,
            "total_itc_at_risk_books_only_and_mismatch": _format_currency_dict(total_itc_risk_by_cur),
            "itc_at_risk_by_currency": {c: fmt_report_amount(a, c) for c, a in sorted(total_itc_risk_by_cur.items())},
            "total_sec17_5_blocked_credit_risk": _format_currency_dict(sec17_5_by_cur),
            "total_sec16_4_time_barred_itc": _format_currency_dict(sec16_4_by_cur),
            "total_rule37_180d_itc_risk": _format_currency_dict(rule37_by_cur),
            "total_rule37a_supplier_3b_risk": _format_currency_dict(rule37a_by_cur),
            "total_unbooked_gstr2b_tax": _format_currency_dict(missing_in_books_by_cur),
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
