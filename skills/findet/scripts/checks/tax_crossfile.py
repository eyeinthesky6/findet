"""V1.6-B Outward GST (GSTR-1 vs 3B vs Sales) & Direct-Tax TDS (26AS/AIS/TRACES) Cross-Filings."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from checks.india_tds import (
    TdsScreenRates,
    has_words,
    load_india_rules,
    load_tds_rate_sections,
    no_pan_rate,
    rate_table_section,
    rule_on,
    section_name,
    tds_nature_text,
    tds_screen_rates,
)
from due_dates import deposit_due_date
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


_NO_PAN_WORDS = frozenset({"", "NA", "N/A", "NIL", "NONE", "-", "PANNOTAVBL", "PANAPPLIED", "PANINVALID", "NOTAVAILABLE", "NOT AVAILABLE"})


def _pct(rate: Decimal) -> str:
    return f"{format((rate * 100).normalize(), 'f')}%"


def _rate_table_row(rules: dict[str, Any], section: str) -> dict[str, Any]:
    rows = (rules.get("tds_rates") or {}).get("sections") or []
    return next((row for row in rows if row.get("section") == section), {})


def _threshold_words(entry: dict[str, Any], currency: str) -> str:
    limits = [f"{name.replace('_', ' ')} {currency} {value}" for name, value in (entry.get("thresholds_inr") or {}).items() if Decimal(value) > 0]
    return f"The payment may be under the limit where tax starts ({', '.join(limits)})." if limits else "The payment may be under the limit where tax starts."


def _tds_alternatives(entry: dict[str, Any], rules: dict[str, Any], currency: str) -> list[str]:
    notes = [f"{_threshold_words(entry, currency)} A lower-deduction certificate may also apply."]
    if ((rules.get("tds_rates") or {}).get("general_rules") or {}).get("gst_excluded_when_shown_separately"):
        notes.append("The amount may include GST. Tax is worked out before GST when the invoice shows GST separately.")
    return notes


def _tds_rate_question(
    row: dict[str, Any], section: str, applied: str, entry: dict[str, Any], rates: TdsScreenRates,
    base: Decimal, deducted: Decimal, tolerance: Decimal, currency: str,
) -> dict[str, Any] | None:
    """Ask about the nature of the work when one section has two rates and the lower one was used."""
    if rates.higher is None or has_words(tds_nature_text(row), entry.get("lower_rate_words")):
        return None
    at_higher = quantize_money(base * rates.higher, currency)
    difference = at_higher - deducted
    if difference <= tolerance:
        return None
    return {
        "kind": "tds_rate_nature_question", "status": "unexplained_anomaly", "severity": "medium",
        "tds_section": section, "section_on_date": applied, "currency": currency,
        "excess_amount": fmt_report_amount(difference, currency), "question": entry["higher_rate_question"],
        "calculation": (
            f"Tax of {fmt_report_amount(deducted, currency)} was deducted on {fmt_report_amount(base, currency)} under {applied}. "
            f"At {_pct(rates.higher)} it would be {fmt_report_amount(at_higher, currency)}, a difference of {fmt_report_amount(difference, currency)}. "
            f"{entry['higher_rate_question']}"
        ),
        "alternative_explanations": [f"The lower {_pct(rates.standard)} rate is right for some payments in this section."],
        "recommended_corroboration": ["Read the invoice or contract for the kind of work or item paid for."],
        "citations": [make_citation(row, f"tax deducted {fmt_report_amount(deducted, currency)}")],
    }


def _no_pan_lead(
    row: dict[str, Any], section: str, applied: str, rate: Decimal, base: Decimal, deducted: Decimal, tolerance: Decimal, currency: str,
) -> dict[str, Any] | None:
    expected = quantize_money(base * rate, currency)
    difference = expected - deducted
    if difference <= tolerance:
        return None
    return {
        "kind": "tds_no_pan_rate_shortfall", "status": "unexplained_anomaly", "severity": "medium",
        "tds_section": section, "section_on_date": applied, "currency": currency,
        "excess_amount": fmt_report_amount(difference, currency),
        "calculation": (
            f"The PAN is blank and tax of {fmt_report_amount(deducted, currency)} was deducted on {fmt_report_amount(base, currency)}. "
            f"Without a PAN the rate is {_pct(rate)}, or {fmt_report_amount(expected, currency)}. The difference is {fmt_report_amount(difference, currency)}."
        ),
        "alternative_explanations": ["The supplier may have given a PAN that was not carried into this file.",
                                     "A supplier outside India may qualify for relief without a PAN."],
        "recommended_corroboration": ["Look for the PAN in the supplier record or on the invoice before correcting the deduction."],
        "citations": [make_citation(row, "PAN blank")],
    }


def _missing_irn_rows(sales: list[dict[str, Any]], lookalikes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sales to businesses, and exports, that carry no e-invoice number."""
    rows = []
    for row in sales:
        buyer_gstin = str(row.get("buyer_gstin") or row.get("customer_gstin") or row.get("gstin") or "").strip()
        supply = str(row.get("supply_type") or "").strip().upper()
        irn = str(row.get("irn") or row.get("e_invoice_irn") or "").strip()
        if irn or not (buyer_gstin or supply in {"B2B", "EXP", "EXPORT", "SEZ"}):
            continue
        if supply in {"B2C", "EXEMPT", "NIL"}:
            lookalikes.append({"kind": "gst_einvoice_irn_gap", "reason": "B2C/exempt supply does not require IRN.", "citations": [make_citation(row)]})
        else:
            rows.append(row)
    return rows


def _einvoice_question(rows: list[dict[str, Any]], with_number: int, limit: Decimal | None, currency: str) -> dict[str, Any]:
    """One question about turnover. It stands in for a finding on each invoice until the rule is known to apply."""
    over = f" above {currency} {fmt_report_amount(limit, currency)}" if limit is not None else " above the e-invoice limit"
    other = f" {with_number} other invoice(s) do carry one, so the rule may already apply." if with_number else ""
    return {
        "kind": "gst_einvoice_irn_gap", "status": "unexplained_anomaly", "severity": "low", "applicability": "unknown",
        "currency": currency, "excess_amount": None, "invoices_without_number": len(rows),
        "question": f"Has the business's yearly turnover, across all its GST numbers, ever been{over}?",
        "calculation": f"{len(rows)} invoice(s) to businesses have no e-invoice number (IRN).{other} The rule applies only when yearly turnover has been{over}.",
        "alternative_explanations": ["A business below the turnover limit, or in an exempt trade, does not need e-invoice numbers."],
        "recommended_corroboration": ["Check the highest yearly turnover in the GST annual returns since 2017-18."],
        "citations": [make_citation(row, "no e-invoice number") for row in rows[:6]],
    }


def check_tax_crossfile_reconciliation(
    *,
    sales_register: list[dict[str, Any]] | None = None,
    gstr1_rows: list[dict[str, Any]] | None = None,
    gstr3b_rows: list[dict[str, Any]] | None = None,
    books_tds: list[dict[str, Any]] | None = None,
    portal_26as_rows: list[dict[str, Any]] | None = None,
    tds_challans: list[dict[str, Any]] | None = None,
    einvoice_applicable: bool | None = None,
    highest_yearly_turnover: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Cross-reconcile outward GST (GSTR-1/3B/Sales) and direct-tax TDS (Books/26AS/Challans).

    Leave einvoice_applicable as None when nobody has confirmed it. The check then asks one question instead of raising each invoice.
    """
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
    rules = load_india_rules()
    if sales_register and einvoice_applicable is not False:
        limits = ((rules.get("cgst_provisions") or {}).get("e_invoice") or {}).get("turnover_limits") or []
        sale_dates = [parse_date(row["date"], "date", fmt=date_format) for row in sales_register if row.get("date")]
        limit_row = rule_on(limits, max(sale_dates)) if sale_dates else (limits[-1] if limits else None)
        limit = Decimal(limit_row["highest_yearly_turnover_above_inr"]) if limit_row else None
        if einvoice_applicable is None and highest_yearly_turnover is not None and limit is not None:
            einvoice_applicable = highest_yearly_turnover > limit
        without = _missing_irn_rows(sales_register, lookalikes) if einvoice_applicable is not False else []
        if without and einvoice_applicable and not any("irn" in row or "e_invoice_irn" in row for row in sales_register):
            coverage.append({
                "kind": "einvoice_number_column_missing", "count": len(without),
                "detail": f"The sales file has no e-invoice number (IRN) column, so {len(without)} invoice(s) that need one were not checked. "
                          "Export the sales register with the IRN, or check them on the e-invoice portal.",
                "citations": [make_citation(row) for row in without[:5]],
            })
        elif without and einvoice_applicable is None:
            with_number = sum(bool(str(row.get("irn") or row.get("e_invoice_irn") or "").strip()) for row in sales_register)
            findings.append(_einvoice_question(without, with_number, limit, currency))
        else:
            for row in without:
                amt = _taxable_val(row)
                findings.append({
                    "kind": "gst_einvoice_irn_gap",
                    "status": "unexplained_anomaly",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(amt, currency),
                    "calculation": f"B2B/Export invoice '{row.get('invoice_id') or row.get('invoice_no') or ''}' ({fmt_report_amount(amt, currency)}) has no e-Invoice IRN.",
                    "innocent_alternatives": ["The invoice may be older than the rule, or in an exempt trade such as goods transport or banking."],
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
    nature_needed: list[dict[str, Any]] = []
    no_pan_column: list[dict[str, Any]] = []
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
        table_section, ask_nature = rate_table_section(sec, row, rules)
        if ask_nature:
            nature_needed.append(row)
            continue
        rates = tds_screen_rates(tds_rate_sections, table_section, rate_date)
        if rates is None:
            unavailable_tds_sections.add(sec)
            continue
        base = parse_optional_decimal(first_supplied(row, "gross_amount", "base_amount", "amount"), "gross_amount", Decimal("0"))
        tds_ded = parse_optional_decimal(first_supplied(row, "tds_deducted", "tds_amount", "tds"), "tds_deducted")
        if base <= Decimal("0"):
            continue
        pan = str(row.get("pan") or "").strip().upper()
        applied = section_name(table_section, rate_date, rules)
        entry = _rate_table_row(rules, table_section)
        if tds_ded > 0:
            blank_rate = no_pan_rate(table_section, rate_date, rules)
            if "pan" not in row:
                no_pan_column.append(row)
            elif pan in _NO_PAN_WORDS and blank_rate is not None and (
                lead := _no_pan_lead(row, sec, applied, blank_rate, base, tds_ded, tolerance, currency)
            ):
                findings.append(lead)
                continue
        rate = rates.for_pan(pan)
        expected_min_tds = quantize_money(base * rate, currency)
        if (expected_min_tds - tds_ded) <= tolerance:
            if question := _tds_rate_question(row, sec, applied, entry, rates, base, tds_ded, tolerance, currency):
                findings.append(question)
        else:
            short = expected_min_tds - tds_ded
            findings.append({
                "kind": "tds_short_deduction_by_section",
                "status": "unexplained_anomaly",
                "severity": "high",
                "tds_section": sec,
                "section_on_date": applied,
                "tds_screen_date": rate_date.isoformat() if rate_date else None,
                "tds_screen_rate": format(rate, "f"),
                "currency": currency,
                "excess_amount": fmt_report_amount(short, currency),
                "calculation": (
                    f"TDS deducted {fmt_report_amount(tds_ded, currency)} on {fmt_report_amount(base, currency)} is below the {_pct(rate)} screen for {applied} "
                    f"({fmt_report_amount(expected_min_tds, currency)}). The screening difference is {fmt_report_amount(short, currency)}. Confirm applicability and the governing tax year."
                ),
                "innocent_alternatives": _tds_alternatives(entry, rules, currency),
                "citations": [make_citation(row, f"Sec {sec} short TDS {fmt_report_amount(short, currency)}")],
            })

    if unavailable_tds_sections:
        sections = ", ".join(sorted(unavailable_tds_sections))
        coverage.append({
            "kind": "tds_section_screen_unavailable",
            "count": len(unavailable_tds_sections),
            "detail": f"Rate screening skipped for some {sections} records. Check the credit or payment date and confirm a valid rate rule for the period.",
        })

    if nature_needed:
        coverage.append({
            "kind": "tds_nature_of_payment_needed", "count": len(nature_needed),
            "detail": f"{len(nature_needed)} payment(s) name a section that covers many kinds of payment, so the rate was not checked. "
                      "Say what each payment was for, or add its table item, such as 6(i).",
            "citations": [make_citation(row) for row in nature_needed[:6]],
        })
    if no_pan_column:
        coverage.append({"kind": "tds_pan_column_missing", "count": len(no_pan_column),
                         "detail": "The file has no PAN column, so the higher rate for a missing PAN was not checked. Add the supplier's PAN."})

    # 5. Late TDS challan deposit u/s 201(1A)
    undated_challans = [row for row in tds_challans or [] if not (row.get("deduction_date") or row.get("date")) or not (row.get("deposit_date") or row.get("challan_date"))]
    if undated_challans:
        coverage.append({"kind": "tds_challan_dates_missing", "count": len(undated_challans),
                         "detail": "Some tax deposits have no deduction date or deposit date, so late deposit was not checked for them.",
                         "citations": [make_citation(row) for row in undated_challans[:6]]})
    for row in (tds_challans or []):
        ded_raw = row.get("deduction_date") or row.get("date")
        dep_raw = row.get("deposit_date") or row.get("challan_date")
        if not ded_raw or not dep_raw:
            continue
        ded_dt = parse_date(ded_raw, fmt=date_format, field_name="deduction_date")
        dep_dt = parse_date(dep_raw, fmt=date_format, field_name="deposit_date")
        supplied_due = first_supplied(row, "tds_due_date", "due_date")
        due_dt = parse_date(supplied_due, "tds_due_date", fmt=date_format) if supplied_due is not None else deposit_due_date(rules, "tds_deposit", ded_dt)
        if due_dt is None:
            coverage.append({"kind": "tds_challan_due_date_not_recorded", "detail": f"No deposit rule is recorded for tax deducted on {ded_dt.isoformat()}. Supply its due date.", "citations": [make_citation(row)]})
            continue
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
        parameters={"einvoice_applicable": "unknown" if einvoice_applicable is None else einvoice_applicable, "tolerance": str(tolerance), "default_currency": currency,
                    "highest_yearly_turnover": str(highest_yearly_turnover) if highest_yearly_turnover is not None else None},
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
