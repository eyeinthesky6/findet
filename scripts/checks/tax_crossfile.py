"""V1.6-B Outward GST (GSTR-1 vs 3B vs Sales) & Direct-Tax TDS (26AS/AIS/TRACES) Cross-Filings."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from checks.india_tds import load_tds_rate_sections, tds_screen_rates
from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

def _taxable_val(row: dict[str, Any]) -> Decimal:
    return parse_optional_decimal(first_supplied(row, "taxable_value", "taxable_amount", "subtotal", "amount"), "taxable_value")


def _tax_val(row: dict[str, Any]) -> Decimal:
    heads = ("igst", "cgst", "sgst")
    if first_supplied(row, *heads) is not None:
        return sum((parse_optional_decimal(row.get(head), head) for head in heads), Decimal("0"))
    return parse_optional_decimal(first_supplied(row, "outward_tax", "tax_amount", "gst_amount"), "tax_amount")


def _outward_scope(row: dict[str, Any]) -> tuple[str, str]:
    period = first_supplied(row, "return_period", "tax_period", "period")
    gstin = first_supplied(row, "filing_gstin", "registration_gstin", "seller_gstin", "supplier_gstin")
    return str(gstin or "").strip().upper(), str(period or "").strip()


def _compare_outward_totals(
    left: list[dict[str, Any]], right: list[dict[str, Any]], left_name: str, right_name: str,
    measure: str, amount: Callable[[dict[str, Any]], Decimal], currency: str, tolerance: Decimal,
    findings: list[dict[str, Any]], coverage: list[dict[str, Any]],
) -> None:
    groupings: list[dict[tuple[str, str], list[dict[str, Any]]]] = []
    registrations = periods = False
    for rows in (left, right):
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            gstin, period = _outward_scope(row)
            registrations |= bool(gstin)
            periods |= bool(period)
            groups[(gstin, period)].append(row)
        groupings.append(groups)
    left_groups, right_groups = groupings
    all_scopes = left_groups.keys() | right_groups.keys()
    if any((registrations and not gstin) or (periods and not period) for gstin, period in all_scopes):
        coverage.append({"kind": "gst_outward_scope_unresolved", "detail": f"Supply consistent registration and return-period fields before comparing {left_name} with {right_name}."})
        return
    if unmatched := (left_groups.keys() ^ right_groups.keys()):
        coverage.append({"kind": "gst_outward_scope_unresolved", "count": len(unmatched), "detail": f"Supply the missing counterpart for unmatched {left_name} or {right_name} scopes."})
    for gstin, period in sorted(left_groups.keys() & right_groups.keys()):
        left_rows = left_groups[(gstin, period)]
        right_rows = right_groups[(gstin, period)]
        left_total = sum(map(amount, left_rows), Decimal("0"))
        right_total = sum(map(amount, right_rows), Decimal("0"))
        diff = abs(left_total - right_total)
        if diff > tolerance:
            scope = f" for {' / '.join(value for value in (gstin, period) if value)}" if gstin or period else ""
            findings.append({
                "kind": "gst_outward_sales_gstr1_3b_mismatch", "status": "verified_discrepancy", "severity": "high",
                "currency": currency, "excess_amount": fmt_report_amount(diff, currency), "return_period": period or None,
                "filing_gstin": gstin or None, "compared_measure": measure,
                "calculation": f"{left_name} {measure}{scope} ({fmt_report_amount(left_total, currency)}) differs from {right_name} ({fmt_report_amount(right_total, currency)}) by {fmt_report_amount(diff, currency)}.",
                "alternative_explanations": ["A credit note, amendment, or filing timing difference may explain the variance."],
                "citations": [make_citation(row, left_name) for row in left_rows] + [make_citation(row, right_name) for row in right_rows],
            })


def _tds_due_date(deduction_date: date) -> date:
    if deduction_date.month == 3:
        return date(deduction_date.year, 4, 30)
    if deduction_date.month == 12:
        return date(deduction_date.year + 1, 1, 7)
    return date(deduction_date.year, deduction_date.month + 1, 7)


def _tds_rate_date(row: dict[str, Any], date_format: str) -> date | None:
    events = [
        parse_date(raw, field, fmt=date_format)
        for field in ("credit_date", "payment_date")
        if (raw := first_supplied(row, field)) is not None
    ]
    if events:
        return min(events)
    raw = first_supplied(row, "deduction_date", "date")
    return parse_date(raw, "deduction_date", fmt=date_format) if raw is not None else None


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
    if any((sales_register, gstr1_rows, gstr3b_rows)):
        missing_tables = [label for label, rows in (("sales register", sales_register), ("GSTR-1", gstr1_rows), ("GSTR-3B", gstr3b_rows)) if rows is None]
        if missing_tables:
            coverage.append({"kind": "gst_outward_counterpart_missing", "detail": f"Outward reconciliation is limited because {', '.join(missing_tables)} was not supplied."})
    if sales_register and gstr1_rows:
        _compare_outward_totals(sales_register, gstr1_rows, "Sales register", "GSTR-1", "taxable value", _taxable_val, currency, tolerance, findings, coverage)
    if gstr1_rows and gstr3b_rows:
        _compare_outward_totals(gstr1_rows, gstr3b_rows, "GSTR-1", "GSTR-3B", "outward tax", _tax_val, currency, tolerance, findings, coverage)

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
                        "status": "unexplained_anomaly",
                        "severity": "high",
                        "currency": currency,
                        "excess_amount": fmt_report_amount(amt, currency),
                        "calculation": f"B2B/Export invoice '{row.get('invoice_id') or row.get('invoice_no') or ''}' ({fmt_report_amount(amt, currency)}) has no e-Invoice IRN.",
                        "innocent_alternatives": ["Entity below mandatory e-invoice AATO threshold (₹5 Cr) or exempt category (GTA/banking)."],
                        "citations": [make_citation(row, "missing IRN")],
                    })

    # 3. GSTR-3B RCM Table 3.1(d) tax paid vs Table 4(A)(2)/(3) ITC claimed
    for row in (gstr3b_rows or []):
        rcm_paid = parse_optional_decimal(first_supplied(row, "rcm_tax_paid", "table_3_1_d"), "rcm_tax_paid", Decimal("0"))
        rcm_itc = parse_optional_decimal(first_supplied(row, "rcm_itc_claimed", "table_4_a_2_3"), "rcm_itc_claimed", Decimal("0"))
        if rcm_itc > rcm_paid + tolerance:
            excess = rcm_itc - rcm_paid
            findings.append({
                "kind": "gst_rcm_3b_table_mismatch",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "excess_amount": fmt_report_amount(excess, currency),
                "calculation": f"GSTR-3B Table 4(A) RCM ITC claimed ({fmt_report_amount(rcm_itc, currency)}) exceeds Table 3.1(d) RCM tax paid ({fmt_report_amount(rcm_paid, currency)}) by {fmt_report_amount(excess, currency)}.",
                "innocent_alternatives": ["RCM tax paid in prior month and ITC availed upon receipt of services/goods in current month."],
                "citations": [make_citation(row, f"RCM ITC > RCM tax paid by {fmt_report_amount(excess, currency)}")],
            })

    # 4. Books TDS short deduction by section & PAN
    tds_rate_sections = load_tds_rate_sections() if books_tds else {}
    unavailable_tds_sections: set[str] = set()
    for row in (books_tds or []):
        sec = str(row.get("tds_section") or row.get("section") or "").strip().upper()
        if not sec:
            continue
        cert = str(first_supplied(row, "lower_deduction_cert", "cert_197") or "").strip().lower()
        if cert not in {"", "0", "false", "no", "n", "none", "n/a"}:
            lookalikes.append({"kind": "tds_short_deduction_by_section", "reason": "Section 197 lower/nil deduction certificate recorded.", "citations": [make_citation(row)]})
            continue
        try:
            rate_date = _tds_rate_date(row, date_format)
        except FinDataError:
            unavailable_tds_sections.add(sec)
            continue
        rates = tds_screen_rates(tds_rate_sections, sec, rate_date)
        if rates is None:
            unavailable_tds_sections.add(sec)
            continue
        base = parse_optional_decimal(first_supplied(row, "gross_amount", "base_amount", "amount"), "gross_amount", Decimal("0"))
        tds_ded = parse_optional_decimal(first_supplied(row, "tds_deducted", "tds_amount", "tds"), "tds_deducted")
        if base <= Decimal("0"):
            continue
        pan = str(row.get("pan") or "").strip().upper()
        rate = rates.for_pan(pan)
        min_rate = format((rate * 100).normalize(), "f")
        expected_min_tds = quantize_money(base * rate, currency)
        if (expected_min_tds - tds_ded) > tolerance:
            short = expected_min_tds - tds_ded
            findings.append({
                "kind": "tds_short_deduction_by_section",
                "status": "unexplained_anomaly",
                "severity": "high",
                "tds_section": sec,
                "tds_screen_date": rate_date.isoformat() if rate_date else None,
                "tds_screen_rate": format(rate, "f"),
                "currency": currency,
                "excess_amount": fmt_report_amount(short, currency),
                "calculation": (
                    f"TDS deducted {fmt_report_amount(tds_ded, currency)} on {fmt_report_amount(base, currency)} is below the {min_rate}% screen for {sec} "
                    f"({fmt_report_amount(expected_min_tds, currency)}). The screening difference is {fmt_report_amount(short, currency)}. Confirm applicability and the governing tax year."
                ),
                "innocent_alternatives": ["Threshold exemption (e.g. 194C ₹30k/₹1L) or Section 197 certificate not flagged in export."],
                "citations": [make_citation(row, f"Sec {sec} short TDS {fmt_report_amount(short, currency)}")],
            })

    if unavailable_tds_sections:
        sections = ", ".join(sorted(unavailable_tds_sections))
        coverage.append({
            "kind": "tds_section_screen_unavailable",
            "count": len(unavailable_tds_sections),
            "detail": f"Rate screening skipped for some {sections} records. Check the credit or payment date and confirm a valid rate rule for the period.",
        })

    # 5. Late TDS challan deposit u/s 201(1A)
    for row in (tds_challans or []):
        ded_raw = row.get("deduction_date") or row.get("date")
        dep_raw = row.get("deposit_date") or row.get("challan_date")
        if not ded_raw or not dep_raw:
            continue
        ded_dt = parse_date(ded_raw, fmt=date_format, field_name="deduction_date")
        dep_dt = parse_date(dep_raw, fmt=date_format, field_name="deposit_date")
        supplied_due = first_supplied(row, "tds_due_date", "due_date")
        due_dt = parse_date(supplied_due, "tds_due_date", fmt=date_format) if supplied_due is not None else _tds_due_date(ded_dt)
        if dep_dt < ded_dt or due_dt < ded_dt:
            coverage.append({"kind": "tds_challan_dates_unresolved", "detail": "A deposit or due date precedes its deduction date. Confirm the linked dates.", "citations": [make_citation(row)]})
            continue
        if dep_dt > due_dt:
            amt = parse_optional_decimal(first_supplied(row, "amount", "tds_amount"), "tds_amount", Decimal("0"))
            days_late = (dep_dt - due_dt).days
            findings.append({
                "kind": "tds_late_challan_deposit_201_1a",
                "status": "verified_discrepancy" if supplied_due is not None else "unexplained_anomaly",
                "severity": "medium",
                "currency": currency,
                "excess_amount": fmt_report_amount(amt, currency),
                "days_late": days_late,
                "calculation": f"The {fmt_report_amount(amt, currency)} TDS challan posted on {dep_dt.isoformat()}, {days_late} days after the {'supplied' if supplied_due is not None else 'screening'} due date {due_dt.isoformat()}. The amount is the challan principal. Confirm the applicable due date and any interest separately.",
                "innocent_alternatives": ["Bank holiday extension or challan date reflects bank clearing rather than payment initiation."],
                "citations": [make_citation(row, f"late deposit +{days_late}d")],
            })

    # 6. Form 26AS / AIS unbooked TDS receivable credits
    if portal_26as_rows and books_tds is None:
        coverage.append({"kind": "tds_credit_books_missing", "detail": "Supply books TDS credit data before deciding whether a 26AS credit was booked."})
    elif portal_26as_rows:
        def credit_groups(rows: list[dict[str, Any]], fields: tuple[str, ...]) -> dict[tuple[str, str], list[tuple[Decimal, dict[str, Any]]]]:
            groups: dict[tuple[str, str], list[tuple[Decimal, dict[str, Any]]]] = defaultdict(list)
            missing = 0
            for row in rows:
                tan = str(first_supplied(row, "deductor_tan", "tan") or "").strip().upper()
                period = str(first_supplied(row, "tax_period", "financial_year", "tax_year") or "").strip()
                value = first_supplied(row, *fields)
                if tan and value is not None:
                    groups[(tan, period)].append((parse_optional_decimal(value, "tds_credit"), row))
                elif value is not None:
                    missing += 1
            if missing:
                coverage.append({"kind": "tds_credit_scope_unresolved", "count": missing, "detail": "Some credit rows lack a deductor TAN and were excluded."})
            return groups

        booked = credit_groups(books_tds or [], ("tds_receivable", "tds_amount", "tds"))
        reported = credit_groups(portal_26as_rows, ("tds_deposited", "tds_amount", "amount"))
        credit_scopes = booked.keys() | reported.keys()
        partly_scoped_tans = {tan for tan, period in credit_scopes if not period} & {tan for tan, period in credit_scopes if period}
        if partly_scoped_tans:
            coverage.append({"kind": "tds_credit_scope_unresolved", "count": len(partly_scoped_tans), "detail": "Compare 26AS credits using consistent tax periods for each deductor."})
        for (tan, period), credits in sorted(reported.items()):
            if tan in partly_scoped_tans:
                continue
            book_entries = booked.get((tan, period), [])
            p_tds = sum((value for value, _ in credits), Decimal("0"))
            b_tds = sum((value for value, _ in book_entries), Decimal("0"))
            if p_tds > b_tds + tolerance:
                unbooked = p_tds - b_tds
                findings.append({
                    "kind": "tds_26as_ais_unbooked_credit",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "deductor_tan": tan,
                    "tax_period": period or None,
                    "currency": currency,
                    "excess_amount": fmt_report_amount(unbooked, currency),
                    "calculation": f"26AS/AIS shows TDS credit {fmt_report_amount(p_tds, currency)} from TAN '{tan}' vs. {fmt_report_amount(b_tds, currency)} booked (unbooked = {fmt_report_amount(unbooked, currency)}).",
                    "innocent_alternatives": ["Customer deducted TDS on advance/proforma or booked under different TAN/branch."],
                    "citations": [make_citation(row, "26AS credit") for _, row in credits] + [make_citation(row, "Booked credit") for _, row in book_entries],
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
