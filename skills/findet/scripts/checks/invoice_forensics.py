"""Screen invoice records and document metadata for leads that warrant a closer look."""

from __future__ import annotations

import re
import zlib
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from finmath import (
    first_supplied,
    FinDataError,
    detect_prompt_injection_markers,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    record_id_of,
    resolve_currency,
    vendor_key,
)

from jurisdictions import review_scope_match

_HIGH_RISK_EDITOR_OR_AI_RE = re.compile(
    r"(?:adobe\s*photoshop|photoshop|gimp|"
    r"chatgpt|openai|dall[\s_-]*e|midjourney|stable\s*diffusion|gemini|imagen|ai[\s_-]*generated|remove\.bg)",
    re.IGNORECASE,
)
_CONTEXTUAL_DESIGN_OR_PDF_RE = re.compile(
    r"(?:canva|figma|illustrator|coreldraw|lightroom|ilovepdf|smallpdf|sejda|pdfescape|foxit\s*phantom|nitro\s*pdf)",
    re.IGNORECASE,
)
_SUSPICIOUS_TOOL_RE = re.compile(
    _HIGH_RISK_EDITOR_OR_AI_RE.pattern + r"|" + _CONTEXTUAL_DESIGN_OR_PDF_RE.pattern,
    re.IGNORECASE,
)

_PDF_INFO_TAG_RE = re.compile(rb"/(Producer|Creator|Author|Title|CreationDate|ModDate)\s*\(([^)]{1,512})\)")
_PDF_DATE_RE = re.compile(r"D:(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?")
_INV_NUM_SUFFIX_RE = re.compile(r"(\d+)$")
_STANDARD_GST_SLABS = (
    Decimal("0"),
    Decimal("0.25"),
    Decimal("3"),
    Decimal("5"),
    Decimal("12"),
    Decimal("18"),
    Decimal("28"),
)


def _parse_pdf_date(raw: str) -> datetime | None:
    m = _PDF_DATE_RE.search(raw or "")
    if not m:
        return None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        return datetime(y, mo, d, hh, mm, ss)
    except ValueError:
        return None


def _inspect_pdf_bytes(data: bytes) -> dict[str, Any]:
    """Extract PDF /Info metadata, XMP strings, and image-vs-text indicators using pure stdlib."""
    info: dict[str, str] = {}
    for info_match in _PDF_INFO_TAG_RE.finditer(data):
        key = info_match.group(1).decode("ascii", errors="ignore")
        val = info_match.group(2).decode("utf-8", errors="ignore").replace("\\(", "(").replace("\\)", ")").strip()
        if val and key not in info:
            info[key] = val

    # Scan uncompressed or FlateDecode streams up to bounded chunks for XMP / Font / Image markers
    has_font = b"/Font" in data or b"/Subtype /Type0" in data or b"/Subtype /TrueType" in data
    has_image = b"/Subtype /Image" in data or b"/Subtype/Image" in data
    xmp_hits: list[str] = []
    for m in _SUSPICIOUS_TOOL_RE.finditer(data.decode("latin-1", errors="ignore")):
        tok = m.group(0).strip()
        if tok.lower() not in {x.lower() for x in xmp_hits}:
            xmp_hits.append(tok)

    # Check compressed object streams if no direct font/tool hit yet
    if not has_font or not xmp_hits:
        pos = 0
        streams_checked = 0
        while streams_checked < 20:
            s_idx = data.find(b"stream", pos)
            if s_idx == -1:
                break
            e_idx = data.find(b"endstream", s_idx + 6)
            if e_idx == -1:
                break
            raw_stream = data[s_idx + 6 : e_idx].lstrip(b"\r\n")
            pos = e_idx + 9
            streams_checked += 1
            if len(raw_stream) > 2_000_000:
                continue
            try:
                decoder = zlib.decompressobj()
                dec = decoder.decompress(raw_stream, 2_000_001)
            except zlib.error:
                continue
            if len(dec) > 2_000_000 or not decoder.eof:
                continue
            if b"/Font" in dec or b"BT\n" in dec or b"BT " in dec or b" Tj" in dec or b" TJ" in dec:
                has_font = True
            if b"/Subtype /Image" in dec or b"/Subtype/Image" in dec:
                has_image = True
            for m in _SUSPICIOUS_TOOL_RE.finditer(dec.decode("latin-1", errors="ignore")):
                tok = m.group(0).strip()
                if tok.lower() not in {x.lower() for x in xmp_hits}:
                    xmp_hits.append(tok)

    return {
        "info": info,
        "has_font": has_font,
        "has_image": has_image,
        "tool_hits": xmp_hits,
    }


def _inspect_image_bytes(data: bytes) -> list[str]:
    """Scan PNG/JPEG EXIF/XMP/tEXt metadata bytes for editing or AI-generation software tags."""
    hits: list[str] = []
    # Bound scan to first 256 KB (metadata headers live at the start; PNG tEXt can also be near end)
    head = data[:262_144]
    tail = data[-65_536:] if len(data) > 262_144 else b""
    text = (head + b"\n" + tail).decode("latin-1", errors="ignore")
    for m in _SUSPICIOUS_TOOL_RE.finditer(text):
        tok = m.group(0).strip()
        if tok.lower() not in {x.lower() for x in hits}:
            hits.append(tok)
    return hits


def check_invoice_forensics(
    *,
    invoices: list[dict[str, Any]] | None = None,
    doc_paths: list[str | Path] | None = None,
    tolerance: Decimal = Decimal("1.00"),
    mod_delay_days: int = 7,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run AI/document-tampering metadata checks and tabular invoice fraud checks."""
    inv_rows = invoices or []
    paths = [Path(p) for p in (doc_paths or [])]
    if not inv_rows and not paths:
        raise FinDataError("Supply --invoices and/or --doc-files / --doc-dir for invoice-forensics check.")

    warnings = detect_prompt_injection_markers(inv_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = resolve_currency(inv_rows[0], default_currency, allow_unspecified=True) if inv_rows else (default_currency or "UNSPECIFIED")

    # Metadata reflects file processing. Confirm invoice content against independent records before attributing a change.
    docs_scanned = 0
    for fpath in sorted(paths, key=lambda p: str(p)):
        if not fpath.exists() or not fpath.is_file():
            coverage.append({"kind": "doc_file_missing", "detail": f"Document file not found: {fpath}"})
            continue
        suffix = fpath.suffix.lower()
        if suffix not in {".pdf", ".png", ".jpg", ".jpeg", ".webp"}:
            continue
        raw = fpath.read_bytes()[:5_000_000]
        docs_scanned += 1
        cite = {"file": fpath.name, "row": 1, "record_id": fpath.name, "note": "document metadata"}

        if suffix == ".pdf":
            meta = _inspect_pdf_bytes(raw)
            info = meta["info"]
            if meta["tool_hits"]:
                high_hits = [t for t in meta["tool_hits"] if _HIGH_RISK_EDITOR_OR_AI_RE.search(t)]
                ctx_hits = [t for t in meta["tool_hits"] if not _HIGH_RISK_EDITOR_OR_AI_RE.search(t)]
                if high_hits:
                    findings.append({
                        "kind": "invoice_document_editor_or_ai_metadata",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "document": fpath.name,
                        "currency": currency,
                        "tools_detected": high_hits,
                        "producer": info.get("Producer", ""),
                        "creator": info.get("Creator", ""),
                        "calculation": (
                            f"PDF '{fpath.name}' has these software tags: {', '.join(high_hits)}. "
                            "Compare its invoice details with the original from the supplier."
                        ),
                        "innocent_alternatives": [
                            "Legitimate vendor scanned or re-exported receipt using an image tool.",
                        ],
                        "citations": [cite],
                    })
                if ctx_hits:
                    lookalikes.append({
                        "kind": "invoice_document_editor_or_ai_metadata",
                        "document": fpath.name,
                        "tools_detected": ctx_hits,
                        "reason": (
                            f"Design/PDF-utility tool ({', '.join(ctx_hits)}) detected in '{fpath.name}'; "
                            "normal for freelancers/SMBs—agent should weigh against vendor type."
                        ),
                        "citations": [cite],
                    })
            c_dt = _parse_pdf_date(info.get("CreationDate", ""))
            m_dt = _parse_pdf_date(info.get("ModDate", ""))
            if c_dt and m_dt and (m_dt - c_dt).days > mod_delay_days:
                gap_days = (m_dt - c_dt).days
                findings.append({
                    "kind": "invoice_document_modified_after_creation",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "document": fpath.name,
                    "currency": currency,
                    "creation_date": c_dt.isoformat(),
                    "mod_date": m_dt.isoformat(),
                    "days_between": gap_days,
                    "calculation": (
                        f"PDF '{fpath.name}' ModDate ({m_dt.date().isoformat()}) is {gap_days}d after "
                        f"CreationDate ({c_dt.date().isoformat()})."
                    ),
                    "innocent_alternatives": [
                        "Authorized digital signature, stamp, or payment-received annotation added later.",
                    ],
                    "citations": [cite],
                })
            if meta["has_image"] and not meta["has_font"]:
                findings.append({
                    "kind": "invoice_flattened_image_pdf",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "document": fpath.name,
                    "currency": currency,
                    "calculation": (
                        f"PDF '{fpath.name}' contains embedded raster image(s) with no selectable text/fonts "
                        f"(flattened scan or screenshot)."
                    ),
                    "innocent_alternatives": [
                        "Legitimate paper invoice scanned to PDF by vendor without OCR layer.",
                    ],
                    "citations": [cite],
                })
        else:
            img_hits = _inspect_image_bytes(raw)
            if img_hits:
                high_img = [t for t in img_hits if _HIGH_RISK_EDITOR_OR_AI_RE.search(t)]
                ctx_img = [t for t in img_hits if not _HIGH_RISK_EDITOR_OR_AI_RE.search(t)]
                if high_img:
                    findings.append({
                        "kind": "invoice_document_editor_or_ai_metadata",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "document": fpath.name,
                        "currency": currency,
                        "tools_detected": high_img,
                        "calculation": (
                            f"Image '{fpath.name}' has these software tags: {', '.join(high_img)}. "
                            "Compare the receipt details with the original or a posted transaction."
                        ),
                        "innocent_alternatives": [
                            "Receipt photo cropped or annotated in an image editor before reimbursement upload.",
                        ],
                        "citations": [cite],
                    })
                if ctx_img:
                    lookalikes.append({
                        "kind": "invoice_document_editor_or_ai_metadata",
                        "document": fpath.name,
                        "tools_detected": ctx_img,
                        "reason": (
                            f"Design/photo-utility tool ({', '.join(ctx_img)}) detected in '{fpath.name}'; "
                            "agent should weigh against vendor/expense context."
                        ),
                        "citations": [cite],
                    })

    # 2. Tabular invoice fraud checks
    if inv_rows:
        by_vendor_seq: dict[str, list[tuple[int, Any, str, dict[str, Any]]]] = defaultdict(list)
        template_map: dict[tuple[str, str, Decimal], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        template_currency_missing = 0
        gst_scope_unverified = 0
        gst_scope_examples: list[dict[str, Any]] = []

        for row in inv_rows:
            cur = resolve_currency(row, default_currency, allow_unspecified=True)
            vkey = vendor_key(row)
            inv_id = str(row.get("invoice_id") or row.get("invoice_no") or record_id_of(row)).strip()
            raw_dt = row.get("invoice_date") or row.get("date")
            dt = parse_date(raw_dt, fmt=date_format, field_name="invoice_date") if raw_dt else None

            m_num = _INV_NUM_SUFFIX_RE.search(inv_id)
            if vkey and m_num and dt is not None:
                by_vendor_seq[vkey].append((int(m_num.group(1)), dt, inv_id, row))

            gst_scope = review_scope_match(row, {"jurisdiction": "IN"})
            if gst_scope == "included":
                # Tax / GST slab & CGST==SGST math check
                taxable = parse_optional_decimal(
                    first_supplied(row, "taxable_amount", "subtotal", "base_amount"),
                    field_name="taxable_amount",
                    default=Decimal("0"),
                )
                cgst = parse_optional_decimal(row.get("cgst"), field_name="cgst", default=Decimal("0"))
                sgst = parse_optional_decimal(row.get("sgst"), field_name="sgst", default=Decimal("0"))
                igst = parse_optional_decimal(row.get("igst"), field_name="igst", default=Decimal("0"))
                tax_amt = parse_optional_decimal(first_supplied(row, "tax_amount", "gst_amount"), field_name="tax_amount", default=Decimal("0"))

                if cgst > Decimal("0") and sgst > Decimal("0") and abs(cgst - sgst) > tolerance:
                    findings.append({
                        "kind": "invoice_tax_slab_or_math_anomaly",
                        "status": "verified_discrepancy",
                        "severity": "high",
                        "invoice_id": inv_id,
                        "currency": cur,
                        "excess_amount": fmt_report_amount(abs(cgst - sgst), cur),
                        "calculation": f"Invoice '{inv_id}' has CGST ({fmt_report_amount(cgst, cur)}) != SGST ({fmt_report_amount(sgst, cur)}).",
                        "innocent_alternatives": ["Rounding variance on multi-rate line export."],
                        "citations": [make_citation(row, "CGST != SGST")],
                    })
                elif igst > Decimal("0") and (cgst > Decimal("0") or sgst > Decimal("0")):
                    findings.append({
                        "kind": "invoice_tax_slab_or_math_anomaly",
                        "status": "verified_discrepancy",
                        "severity": "high",
                        "invoice_id": inv_id,
                        "currency": cur,
                        "excess_amount": fmt_report_amount(min(igst, cgst + sgst), cur),
                        "calculation": f"Invoice '{inv_id}' mixes IGST ({fmt_report_amount(igst, cur)}) with CGST/SGST ({fmt_report_amount(cgst + sgst, cur)}).",
                        "innocent_alternatives": ["Combined summary row across interstate and intrastate supplies."],
                        "citations": [make_citation(row, "IGST + CGST/SGST mix")],
                    })
                else:
                    eff_tax = (cgst + sgst + igst) if (cgst + sgst + igst) > Decimal("0") else tax_amt
                    if taxable > Decimal("0") and eff_tax > Decimal("0"):
                        rate_pct = (eff_tax / taxable) * Decimal("100")
                        if all(abs(rate_pct - slab) > Decimal("0.5") for slab in _STANDARD_GST_SLABS):
                            findings.append({
                                "kind": "invoice_tax_slab_or_math_anomaly",
                                "status": "unexplained_anomaly",
                                "severity": "medium",
                                "invoice_id": inv_id,
                                "currency": cur,
                                "excess_amount": fmt_report_amount(eff_tax, cur),
                                "calculation": (
                                    f"Invoice '{inv_id}' effective tax rate {quantize_money(rate_pct)}% "
                                    f"({fmt_report_amount(eff_tax, cur)} on {fmt_report_amount(taxable, cur)}) does not match standard GST slabs."
                                ),
                                "innocent_alternatives": [
                                    "Mixed-rate invoice (e.g., 5% + 18% items summed on one header) or cess/TDS included in tax column.",
                                ],
                                "citations": [make_citation(row, f"non-standard tax rate {quantize_money(rate_pct)}%")],
                            })
            elif gst_scope == "scope_unverified" and first_supplied(
                row, "cgst", "sgst", "igst", "tax_amount", "gst_amount",
            ) is not None:
                gst_scope_unverified += 1
                if len(gst_scope_examples) < 5:
                    gst_scope_examples.append(make_citation(row))

            # Cross-vendor identical line-item template check
            desc = normalize_name(str(row.get("description") or row.get("item_description") or row.get("memo") or ""))
            amt = parse_optional_decimal(first_supplied(row, "amount", "total_amount"), field_name="amount", default=Decimal("0"))
            if desc and len(desc) >= 10 and amt > Decimal("0") and vkey:
                if cur == "UNSPECIFIED":
                    template_currency_missing += 1
                else:
                    template_map[(desc, cur, amt)].append((vkey, row))

        if gst_scope_unverified:
            coverage.append({
                "kind": "invoice_gst_jurisdiction_unverified",
                "count": gst_scope_unverified,
                "detail": "Confirm the invoice tax jurisdiction before running the India GST checks.",
                "citations": gst_scope_examples,
            })

        if template_currency_missing:
            coverage.append({
                "kind": "invoice_template_currency_missing",
                "count": template_currency_missing,
                "detail": "Supply the invoice currency or a verified default to compare identical invoice amounts across vendors.",
            })

        # Chronological invoice number inversion per vendor
        for vkey, items in sorted(by_vendor_seq.items()):
            items_sorted = sorted(items, key=lambda x: x[0])
            for i in range(1, len(items_sorted)):
                prev_num, prev_dt, prev_id, prev_row = items_sorted[i - 1]
                cur_num, cur_dt, cur_id, cur_row = items_sorted[i]
                if cur_num > prev_num and cur_dt < prev_dt:
                    findings.append({
                        "kind": "invoice_number_date_inversion",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "vendor_key": vkey,
                        "currency": currency,
                        "calculation": (
                            f"Vendor '{vkey}': higher invoice '{cur_id}' ({cur_dt.isoformat()}) "
                            f"is dated earlier than '{prev_id}' ({prev_dt.isoformat()})."
                        ),
                        "innocent_alternatives": [
                            "Multiple billing branches or proforma-to-tax-invoice conversion out of sequence.",
                        ],
                        "citations": [make_citation(prev_row, prev_id), make_citation(cur_row, cur_id)],
                    })

        # Cross-vendor identical template hits
        for (desc, cur, amount), entries in sorted(template_map.items()):
            distinct_vendors = {vk for vk, _ in entries}
            if len(distinct_vendors) >= 2:
                amount_text = fmt_report_amount(amount, cur)
                findings.append({
                    "kind": "cross_vendor_identical_invoice_template",
                    "status": "corroborated_suspicion",
                    "severity": "high",
                    "currency": cur,
                    "excess_amount": amount_text,
                    "vendor_count": len(distinct_vendors),
                    "calculation": (
                        f"{len(distinct_vendors)} distinct vendors billed identical description '{desc[:60]}' "
                        f"for exact amount {cur} {amount_text}."
                    ),
                    "innocent_alternatives": [
                        "Standardized SaaS/marketplace SKU or fixed statutory fee charged by multiple regional branches.",
                    ],
                    "citations": [make_citation(r, vk) for vk, r in entries[:5]],
                })

    return make_check_result(
        check_name="invoice_forensics",
        parameters={
            "tolerance": str(tolerance),
            "mod_delay_days": mod_delay_days,
            "default_currency": currency,
            "date_format": date_format,
        },
        input_summary={
            "invoices_count": len(inv_rows),
            "documents_scanned": docs_scanned,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
