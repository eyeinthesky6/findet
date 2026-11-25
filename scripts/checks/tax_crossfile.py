"""V1.6-B Outward GST (GSTR-1 vs 3B vs Sales) & Direct-Tax TDS (26AS/AIS/TRACES) Cross-Filings."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    fmt_money,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

# Minimum statutory TDS rates under Indian Income-tax Act (1961)
_TDS_SECTION_MIN_RATE: dict[str, Decimal] = {
    "194C": Decimal("1"),    # 1% Ind/HUF, 2% Company/Firm
    "194J": Decimal("2"),    # 2% technical/call-centre, 10% professional
    "194I": Decimal("2"),    # 2% plant/machinery, 10% land/building
    "194H": Decimal("2"),    # 2% (reduced from 5% w.e.f. Oct 2024)
    "194Q": Decimal("0.1"),  # 0.1% purchase of goods > 50L
    "194A": Decimal("10"),
}


def _taxable_val(row: dict[str, Any]) -> Decimal:
    return parse_optional_decimal(
        row.get("taxable_value") or row.get("taxable_amount") or row.get("subtotal") or row.get("amount"),
        "taxable_value",
        Decimal("0"),
    )


def _tax_val(row: dict[str, Any]) -> Decimal:
    igst = parse_optional_decimal(row.get("igst"), "igst", Decimal("0"))
    cgst = parse_optional_decimal(row.get("cgst"), "cgst", Decimal("0"))
    sgst = parse_optional_decimal(row.get("sgst"), "sgst", Decimal("0"))
    if (igst + cgst + sgst) > Decimal("0"):
        return igst + cgst + sgst
    return parse_optional_decimal(row.get("tax_amount") or row.get("gst_amount") or row.get("outward_tax"), "tax_amount", Decimal("0"))


def _tds_due_date(deduction_date: date) -> date:
    if deduction_date.month == 3:
        return date(deduction_date.year, 4, 30)
    if deduction_date.month == 12:
        return date(deduction_date.year + 1, 1, 7)
    return date(deduction_date.year, deduction_date.month + 1, 7)


def check_tax_crossfile_reconciliation(
    *,
    sales_register: list[dict[str, Any]] | None = None,
    gstr1_rows: list[dict[str, Any]] | None = None,
    gstr3b_rows: list[dict[str, Any]] | None = None,
    books_tds: list[dict[str, Any]] | None = None,
    portal_26as_rows: list[dict[str, Any]] | None = None,
    tds_challans: list[dict[str, Any]] | None = None,
    einvoice_applicable: bool = True,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Cross-reconcile outward GST (GSTR-1/3B/Sales) and direct-tax TDS (Books/26AS/Challans)."""
    if not any((sales_register, gstr1_rows, gstr3b_rows, books_tds, portal_26as_rows, tds_challans)):
        raise FinDataError("Supply at least one input for tax-crossfile check.")

    all_rows = (
        (sales_register or [])
        + (gstr1_rows or [])
        + (gstr3b_rows or [])
        + (books_tds or [])
        + (portal_26as_rows or [])
        + (tds_challans or [])
    )
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows, default_currency or "INR")
    if currency != "INR":
        raise FinDataError("Indian statutory amounts must use INR reporting currency.")

    # 1. GSTR-1 vs GSTR-3B vs Sales Register
    sales_taxable = sum((_taxable_val(r) for r in (sales_register or [])), Decimal("0"))
    g1_taxable = sum((_taxable_val(r) for r in (gstr1_rows or [])), Decimal("0"))
    g1_tax = sum((_tax_val(r) for r in (gstr1_rows or [])), Decimal("0"))
    g3_tax = sum((_tax_val(r) for r in (gstr3b_rows or [])), Decimal("0"))

    if sales_register and gstr1_rows and abs(sales_taxable - g1_taxable) > tolerance:
        diff = sales_taxable - g1_taxable
        findings.append({
            "kind": "gst_outward_sales_gstr1_3b_mismatch",
            "status": "verified_discrepancy",
            "severity": "high",
            "currency": currency,
            "excess_amount": str(quantize_money(abs(diff))),
            "calculation": f"Sales Register taxable ({fmt_money(sales_taxable)}) != GSTR-1 taxable ({fmt_money(g1_taxable)}); diff = {fmt_money(abs(diff))}.",
            "innocent_alternatives": ["Credit note or export invoice reported in subsequent month's GSTR-1."],
            "citations": [make_citation(sales_register[0], "Sales Register"), make_citation(gstr1_rows[0], "GSTR-1")],
        })

    if gstr1_rows and gstr3b_rows and abs(g1_tax - g3_tax) > tolerance:
        diff = g1_tax - g3_tax
        findings.append({
            "kind": "gst_outward_sales_gstr1_3b_mismatch",
            "status": "verified_discrepancy",
            "severity": "high",
            "currency": currency,
            "excess_amount": str(quantize_money(abs(diff))),
            "calculation": f"GSTR-1 outward tax ({fmt_money(g1_tax)}) != GSTR-3B outward tax ({fmt_money(g3_tax)}); diff = {fmt_money(abs(diff))}.",
            "innocent_alternatives": ["DRC-03 voluntary tax payment or B2C amendment in next GSTR-3B."],
            "citations": [make_citation(gstr1_rows[0], "GSTR-1"), make_citation(gstr3b_rows[0], "GSTR-3B")],
        })

    # 2. E-invoice IRN gap on B2B / Export sales invoices
    if sales_register and einvoice_applicable:
        for row in sales_register:
            buyer_gstin = str(row.get("buyer_gstin") or row.get("customer_gstin") or row.get("gstin") or "").strip()
            stype = str(row.get("supply_type") or "").strip().upper()
            irn = str(row.get("irn") or row.get("e_invoice_irn") or "").strip()
            if (buyer_gstin or stype in {"B2B", "EXP", "EXPORT", "SEZ"}) and not irn:
                if stype in {"B2C", "EXEMPT", "NIL"}:
                    lookalikes.append({"kind": "gst_einvoice_irn_gap", "reason": "B2C/exempt supply does not require IRN.", "citations": [make_citation(row)]})
                else:
                    amt = _taxable_val(row)
                    findings.append({
                        "kind": "gst_einvoice_irn_gap",
                        "status": "verified_discrepancy",
                        "severity": "high",
                        "currency": currency,
                        "excess_amount": str(quantize_money(amt)),
                        "calculation": f"B2B/Export invoice '{row.get('invoice_id') or row.get('invoice_no') or ''}' ({fmt_money(amt)}) has no e-Invoice IRN.",
                        "innocent_alternatives": ["Entity below mandatory e-invoice AATO threshold (₹5 Cr) or exempt category (GTA/banking)."],
                        "citations": [make_citation(row, "missing IRN")],
                    })

    # 3. GSTR-3B RCM Table 3.1(d) tax paid vs Table 4(A)(2)/(3) ITC claimed
    for row in (gstr3b_rows or []):
        rcm_paid = parse_optional_decimal(row.get("rcm_tax_paid") or row.get("table_3_1_d"), "rcm_tax_paid", Decimal("0"))
        rcm_itc = parse_optional_decimal(row.get("rcm_itc_claimed") or row.get("table_4_a_2_3"), "rcm_itc_claimed", Decimal("0"))
        if rcm_itc > rcm_paid + tolerance:
            excess = rcm_itc - rcm_paid
            findings.append({
                "kind": "gst_rcm_3b_table_mismatch",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "excess_amount": str(quantize_money(excess)),
                "calculation": f"GSTR-3B Table 4(A) RCM ITC claimed ({fmt_money(rcm_itc)}) exceeds Table 3.1(d) RCM tax paid ({fmt_money(rcm_paid)}) by {fmt_money(excess)}.",
                "innocent_alternatives": ["RCM tax paid in prior month and ITC availed upon receipt of services/goods in current month."],
                "citations": [make_citation(row, f"RCM ITC > RCM tax paid by {fmt_money(excess)}")],
            })

    # 4. Books TDS short deduction by section & PAN
    for row in (books_tds or []):
        sec = str(row.get("tds_section") or row.get("section") or "").strip().upper()
        if sec not in _TDS_SECTION_MIN_RATE:
            continue
        if str(row.get("lower_deduction_cert") or row.get("cert_197") or "").strip():
            lookalikes.append({"kind": "tds_short_deduction_by_section", "reason": "Section 197 lower/nil deduction certificate recorded.", "citations": [make_citation(row)]})
            continue
        base = parse_optional_decimal(row.get("gross_amount") or row.get("base_amount") or row.get("amount"), "gross_amount", Decimal("0"))
        tds_ded = parse_optional_decimal(row.get("tds_deducted") or row.get("tds_amount") or row.get("tds"), "tds_deducted", Decimal("0"))
        if base <= Decimal("0"):
            continue
        min_rate = _TDS_SECTION_MIN_RATE[sec]
        pan = str(row.get("pan") or "").strip().upper()
        if sec == "194C" and len(pan) == 10 and pan[3] not in {"P", "H"}:
            min_rate = Decimal("2")
        expected_min_tds = (base * min_rate) / Decimal("100")
        if (expected_min_tds - tds_ded) > tolerance:
            short = expected_min_tds - tds_ded
            findings.append({
                "kind": "tds_short_deduction_by_section",
                "status": "verified_discrepancy",
                "severity": "high",
                "tds_section": sec,
                "currency": currency,
                "excess_amount": str(quantize_money(short)),
                "calculation": (
                    f"Sec {sec} TDS deducted {fmt_money(tds_ded)} on {fmt_money(base)} is below minimum {min_rate}% "
                    f"({fmt_money(expected_min_tds)}); short deduction = {fmt_money(short)}."
                ),
                "innocent_alternatives": ["Threshold exemption (e.g. 194C ₹30k/₹1L) or Section 197 certificate not flagged in export."],
                "citations": [make_citation(row, f"Sec {sec} short TDS {fmt_money(short)}")],
            })

    # 5. Late TDS challan deposit u/s 201(1A)
    for row in (tds_challans or []):
        ded_raw = row.get("deduction_date") or row.get("date")
        dep_raw = row.get("deposit_date") or row.get("challan_date")
        if not ded_raw or not dep_raw:
            continue
        ded_dt = parse_date(ded_raw, fmt=date_format, field_name="deduction_date")
        dep_dt = parse_date(dep_raw, fmt=date_format, field_name="deposit_date")
        due_dt = _tds_due_date(ded_dt)
        if dep_dt > due_dt:
            amt = parse_optional_decimal(row.get("amount") or row.get("tds_amount"), "tds_amount", Decimal("0"))
            days_late = (dep_dt - due_dt).days
            findings.append({
                "kind": "tds_late_challan_deposit_201_1a",
                "status": "verified_discrepancy",
                "severity": "medium",
                "currency": currency,
                "excess_amount": str(quantize_money(amt)),
                "days_late": days_late,
                "calculation": f"TDS challan {fmt_money(amt)} deposited on {dep_dt.isoformat()} ({days_late}d past due date {due_dt.isoformat()}); attracts Sec 201(1A) interest.",
                "innocent_alternatives": ["Bank holiday extension or challan date reflects bank clearing rather than payment initiation."],
                "citations": [make_citation(row, f"late deposit +{days_late}d")],
            })

    # 6. Form 26AS / AIS unbooked TDS receivable credits
    if portal_26as_rows:
        booked_by_tan: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        for brow in (books_tds or []):
            tan = str(brow.get("deductor_tan") or brow.get("tan") or "").strip().upper()
            if tan:
                booked_by_tan[tan] += parse_optional_decimal(brow.get("tds_receivable") or brow.get("tds_amount") or brow.get("tds"), "tds_receivable", Decimal("0"))
        for prow in portal_26as_rows:
            tan = str(prow.get("deductor_tan") or prow.get("tan") or "").strip().upper()
            p_tds = parse_optional_decimal(prow.get("tds_deposited") or prow.get("tds_amount") or prow.get("amount"), "tds_deposited", Decimal("0"))
            b_tds = booked_by_tan.get(tan, Decimal("0"))
            if p_tds > b_tds + tolerance:
                unbooked = p_tds - b_tds
                findings.append({
                    "kind": "tds_26as_ais_unbooked_credit",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "deductor_tan": tan or normalize_name(str(prow.get("deductor_name") or "")),
                    "currency": currency,
                    "excess_amount": str(quantize_money(unbooked)),
                    "calculation": f"26AS/AIS shows TDS credit {fmt_money(p_tds)} from TAN '{tan}' vs. {fmt_money(b_tds)} booked (unbooked = {fmt_money(unbooked)}).",
                    "innocent_alternatives": ["Customer deducted TDS on advance/proforma or booked under different TAN/branch."],
                    "citations": [make_citation(prow, f"unbooked 26AS credit {fmt_money(unbooked)}")],
                })

    return make_check_result(
        check_name="tax_crossfile",
        parameters={"einvoice_applicable": einvoice_applicable, "tolerance": str(tolerance), "default_currency": currency},
        input_summary={
            "sales_register_rows": len(sales_register or []),
            "gstr1_rows": len(gstr1_rows or []),
            "gstr3b_rows": len(gstr3b_rows or []),
            "books_tds_rows": len(books_tds or []),
            "portal_26as_rows": len(portal_26as_rows or []),
            "tds_challans_rows": len(tds_challans or []),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
