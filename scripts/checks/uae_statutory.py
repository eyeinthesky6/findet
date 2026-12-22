"""UAE-specific statutory & tax screening checks (AED / FTA TRN & VAT / Corporate Tax / WPS).

Isolated module: never executed for non-UAE entities unless UAE jurisdiction is
configured or proven in entity records. Statutory rules carry
`review_status="unvalidated_pending_practitioner_review"`.
"""

from __future__ import annotations

import json
import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from finmath import (
    FinDataError,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "uae-statutory-rules.json"
_REVIEW_STATUS = "unvalidated_pending_practitioner_review"
_UAE_TRN_RE = re.compile(r"^100\d{12}$")
_STANDARD = {"standard", "standard_rated", "taxable"}
_ZERO = {"zero", "zero_rated", "zero_rated_export", "zero_rated_transport", "zero_rated_healthcare",
         "zero_rated_education", "zero_rated_residential", "export"}
_NO_SUPPLIER_VAT = {"exempt", "out_of_scope", "reverse_charge"}
_OUTPUT_SIDES = {"output", "sales", "ar"}
_YES = {"yes", "y", "true", "1", "elected"}
_VEHICLE_CATEGORIES = {"motor_vehicle", "vehicle", "car", "vehicle_lease", "vehicle_purchase", "vehicle_rental"}
_ENTERTAINMENT_CATEGORIES = {"entertainment", "client_entertainment", "customer_entertainment"}


def load_uae_rules() -> dict[str, Any]:
    document = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise FinDataError("The UAE rules file must hold one JSON object.")
    return document


def rule_on(rows: list[dict[str, Any]], day: date) -> dict[str, Any] | None:
    """Return the single rule in force on a day. A gap or an overlap gives no rule."""
    live = [
        row for row in rows
        if date.fromisoformat(row["effective_from"]) <= day
        and (row["effective_to"] is None or day <= date.fromisoformat(row["effective_to"]))
    ]
    return live[0] if len(live) == 1 else None


def _token(value: Any) -> str:
    return re.sub(r"[\s-]+", "_", str(value or "").strip().lower())


def _money(row: dict[str, Any], *fields: str) -> Decimal | None:
    """Keep a missing amount unknown. An absent figure is not zero."""
    value = first_supplied(row, *fields)
    return None if value is None else parse_decimal(value, field_name=fields[0])


def _iso_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "").strip())
    except ValueError:
        return None


def _month(value: Any) -> tuple[int, int] | None:
    match = re.match(r"^(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?$", str(value or "").strip())
    return (int(match.group(1)), int(match.group(2))) if match else None


def _add_months(day: date, months: int) -> date:
    """Move by whole months. A month-end stays a month-end."""
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    last = monthrange(year, month)[1]
    at_end = day.day == monthrange(day.year, day.month)[1]
    return date(year, month, last if at_end else min(day.day, last))


def is_valid_uae_trn(value: str) -> bool:
    """Validate UAE Federal Tax Authority 15-digit TRN format (starts with 100)."""
    token = re.sub(r"[\s-]+", "", str(value or "").strip())
    return bool(_UAE_TRN_RE.match(token))


def check_uae_statutory_audit(
    *,
    vat_books: list[dict[str, Any]] | None = None,
    vat_return: list[dict[str, Any]] | None = None,
    tax_summary: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    wps_transfers: list[dict[str, Any]] | None = None,
    revenue: list[dict[str, Any]] | None = None,
    default_currency: str = "AED",
    tolerance: Decimal | str = Decimal("1.00"),
) -> dict[str, Any]:
    """Run UAE TRN, VAT, VAT registration, Corporate Tax and WPS payroll screens.

    Dated amounts and rates come from references/uae-statutory-rules.json. Missing
    figures stay unknown and are reported as coverage limits.
    """
    rules = load_uae_rules()
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00")) or Decimal("1.00")
    cur_hint = (default_currency or "AED").strip().upper()
    findings: list[dict[str, Any]] = []
    coverage_limitations: list[str] = []
    obligations: list[dict[str, Any]] = []
    seq = 0

    def add(kind: str, severity: str, calculation: str, citations: list[dict[str, Any]],
            alternatives: list[str], **fields: Any) -> None:
        nonlocal seq
        seq += 1
        findings.append({
            "id": f"UAE-{seq:03d}", "kind": kind, "severity": severity, "jurisdiction": "AE",
            "review_status": _REVIEW_STATUS, "currency": cur, **fields,
            "calculation": calculation, "citations": citations, "alternative_explanations": alternatives,
        })

    def limit(message: str) -> None:
        if message not in coverage_limitations:
            coverage_limitations.append(message)

    all_rows = [*(vat_books or []), *(vat_return or []), *(tax_summary or []), *(payroll_register or []), *(wps_transfers or []), *(revenue or [])]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint

    if all_rows and cur != "AED":
        raise FinDataError("UAE limits are set in AED. Convert the records to AED on a documented basis before this check.")

    # 1. UAE TRN format & VAT rate by stated treatment
    if vat_books:
        standard_rate = Decimal(rules["vat"]["standard_rate"][0]["rate_pct"])
        unlabelled = incomplete = 0
        seen_invalid_trn: set[str] = set()
        for row in vat_books:
            trn = str(first_supplied(row, "trn", "uae_trn", "tax_registration_number") or "").strip()
            inv_id = str(first_supplied(row, "invoice_id", "record_id", "doc_no") or "?")
            if trn and not is_valid_uae_trn(trn) and trn not in seen_invalid_trn:
                seen_invalid_trn.add(trn)
                seq += 1
                findings.append({
                    "id": f"UAE-{seq:03d}",
                    "kind": "uae_invalid_trn",
                    "severity": "medium",
                    "jurisdiction": "AE",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "trn": trn,
                    "invoice_id": inv_id,
                    "currency": str(row.get("currency") or cur).strip().upper(),
                    "calculation": f"UAE TRN '{trn}' on '{inv_id}' does not match 15-digit FTA format (100xxxxxxxxxxxx).",
                    "citations": [make_citation(row, f"trn={trn}")],
                    "alternative_explanations": ["Non-VAT-registered supplier or redacted placeholder TRN."],
                })

            net = _money(row, "net_amount", "taxable_value")
            vat_amt = _money(row, "vat_amount", "tax_amount")
            regime = _token(first_supplied(row, "vat_treatment", "supply_type"))
            side = _token(first_supplied(row, "side", "ledger_side", "type"))
            if net is None or vat_amt is None or net == 0:
                incomplete += 1
            elif regime not in {"mixed_rate", "designated_zone", "reverse_charge"}:
                raw_pct = vat_amt / net * Decimal("100")
                rate_pct = quantize_money(raw_pct, cur)
                expected = (standard_rate,) if regime in _STANDARD else (
                    (Decimal("0"),) if regime in _ZERO | _NO_SUPPLIER_VAT else (Decimal("0"), standard_rate))
                if regime not in _STANDARD | _ZERO | _NO_SUPPLIER_VAT and raw_pct == 0:
                    unlabelled += 1
                if all(abs(raw_pct - rate) > Decimal("0.50") for rate in expected):
                    stated = f" recorded as '{regime}'" if regime else ""
                    add("uae_vat_rate_anomaly", "medium",
                        f"Invoice '{inv_id}'{stated} has an effective VAT rate of {rate_pct}%, expected {' or '.join(str(r) for r in expected)}%.",
                        [make_citation(row, f"net={net}, vat={vat_amt}")],
                        ["Mixed supply, a rounding or currency difference, or another fee included in the tax column."],
                        invoice_id=inv_id, rate_pct=str(rate_pct), excess_amount=fmt_report_amount(vat_amt, cur))

            claimed = vat_amt if side and side not in _OUTPUT_SIDES and vat_amt is not None and vat_amt > 0 else None
            if claimed is not None and not trn and regime not in _NO_SUPPLIER_VAT:
                add("uae_input_vat_without_supplier_trn", "medium",
                    f"Input VAT {fmt_report_amount(claimed, cur)} is recorded on '{inv_id}' without a supplier TRN. A tax invoice must show it.",
                    [make_citation(row, f"vat={vat_amt}")],
                    ["The TRN may be on the original invoice but missing from this export."],
                    invoice_id=inv_id, excess_amount=fmt_report_amount(claimed, cur))
            category = _token(first_supplied(row, "expense_category", "category"))
            vehicle_use = _token(row.get("vehicle_use"))
            if claimed is not None and category in _ENTERTAINMENT_CATEGORIES:
                add("uae_blocked_input_vat", "medium",
                    f"Input VAT {fmt_report_amount(claimed, cur)} on '{inv_id}' is recorded as entertainment. Entertainment of non-employees is not recoverable.",
                    [make_citation(row, f"category={category}, vat={vat_amt}")],
                    ["Food and drink in the normal course of a meeting, or the VAT was already excluded from the return."],
                    invoice_id=inv_id, excess_amount=fmt_report_amount(claimed, cur))
            elif claimed is not None and category in _VEHICLE_CATEGORIES:
                personal = _token(row.get("personal_use_available"))
                if vehicle_use in rules["vat"]["blocked_input_tax"][0]["vehicle_exceptions"] or personal in {"no", "n", "false", "0"}:
                    pass
                elif personal in _YES:
                    add("uae_blocked_input_vat", "medium",
                        f"Input VAT {fmt_report_amount(claimed, cur)} on '{inv_id}' relates to a vehicle available for personal use, so recovery is blocked.",
                        [make_citation(row, f"category={category}, vat={vat_amt}")],
                        ["The vehicle carries more than 10 people, or is rented to customers, a licensed taxi or an emergency vehicle."],
                        invoice_id=inv_id, excess_amount=fmt_report_amount(claimed, cur))
                else:
                    limit("uae_vehicle_input_vat_unknown: say whether each vehicle is rented to customers or available for personal use.")

            issued, supplied = _iso_day(first_supplied(row, "invoice_date", "issue_date")), _iso_day(row.get("supply_date"))
            if side in _OUTPUT_SIDES and issued and supplied and regime not in _NO_SUPPLIER_VAT | _ZERO:
                invoice_rule = rule_on(rules["vat"]["tax_invoice_issue_days"], supplied)
                if invoice_rule and issued > supplied + timedelta(days=invoice_rule["days"]):
                    add("uae_tax_invoice_issued_late", "low",
                        f"Invoice '{inv_id}' was issued {(issued - supplied).days} days after supply. The general limit is {invoice_rule['days']} days.",
                        [make_citation(row, f"supply_date={supplied}, invoice_date={issued}")],
                        ["A monthly summary invoice, or a date of supply set by payment or contract terms."], invoice_id=inv_id)
        if unlabelled:
            limit(f"uae_vat_treatment_unknown: {unlabelled} line(s) carry no VAT and no usable treatment. Confirm zero-rated, exempt or out of scope.")
        if incomplete:
            limit(f"uae_vat_rate_not_checked: {incomplete} line(s) lack a usable net or VAT amount.")

    # 2. UAE VAT 201 return reconciliation
    if vat_books and vat_return:
        books_by_period: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
        books_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        books_unknown: set[tuple[str, str]] = set()
        for row in vat_books:
            period = str(first_supplied(row, "period", "vat_period") or "ALL").strip()
            side = str(first_supplied(row, "side", "ledger_side", "type") or "input").strip().lower()
            key = "output_vat" if side in _OUTPUT_SIDES else "input_vat"
            vat_amt = _money(row, "vat_amount", "tax_amount")
            if vat_amt is None:
                books_unknown.add((period, key))
                continue
            books_by_period[period][key] += vat_amt
            if len(books_cits[period]) < 3:
                books_cits[period].append(make_citation(row, f"{key}={vat_amt}"))

        for rrow in vat_return:
            period = str(first_supplied(rrow, "period", "vat_period") or "ALL").strip()
            for key in ("output_vat", "input_vat"):
                ret_val = _money(rrow, key)
                if ret_val is None:
                    limit(f"uae_vat_return_{key}_unknown: the {period} return does not show {key}.")
                    continue
                if period not in books_by_period and (period, key) not in books_unknown:
                    limit(f"uae_vat_books_missing: no VAT book lines for {period}, so its return was not compared.")
                    continue
                if (period, key) in books_unknown:
                    limit(f"uae_vat_books_incomplete: some {period} {key} lines have no VAT amount, so the return was not compared.")
                    continue
                book_val = books_by_period.get(period, {}).get(key, Decimal("0"))
                diff = abs(ret_val - book_val)
                if diff > tol:
                    seq += 1
                    findings.append({
                        "id": f"UAE-{seq:03d}",
                        "kind": "uae_vat_return_mismatch",
                        "severity": "high",
                        "jurisdiction": "AE",
                        "review_status": "unvalidated_pending_practitioner_review",
                        "period": period,
                        "excess_amount": fmt_report_amount(diff, cur),
                        "currency": cur,
                        "calculation": f"UAE VAT 201 {period} {key}: return {fmt_report_amount(ret_val, cur)} vs books {fmt_report_amount(book_val, cur)}.",
                        "citations": [make_citation(rrow, f"{key}={ret_val}"), *books_cits.get(period, [])],
                        "alternative_explanations": ["Blocked entertainment/motor vehicle input VAT or reverse-charge adjustment."],
                    })
    elif vat_books or vat_return:
        coverage_limitations.append("uae_vat_return_reconciliation_skipped: provide both --vat-books and --vat-return.")

    for rrow in vat_return or []:
        period_end = _iso_day(first_supplied(rrow, "period_end", "tax_period_end"))
        due_rule = rule_on(rules["vat"]["return_due_days_after_period_end"], period_end) if period_end else None
        if period_end and due_rule:
            due = period_end + timedelta(days=due_rule["days"])
            obligations.append({"obligation": "VAT return and payment", "period_end": str(period_end), "due_date": str(due),
                                "basis": due_rule["citation"], "citations": [make_citation(rrow, f"period_end={period_end}")]})
            filed = _iso_day(first_supplied(rrow, "filed_date", "submission_date"))
            if filed and filed > due:
                add("uae_vat_return_filed_late", "medium", f"The VAT return for the period ended {period_end} was filed on {filed}, after {due}.",
                    [make_citation(rrow, f"filed_date={filed}")], ["The FTA directed another date, or the due date fell on a non-working day."],
                    period=str(period_end))

    # 3. UAE Corporate Tax, small business relief and losses
    if tax_summary:
        for row in tax_summary:
            entity = str(first_supplied(row, "entity", "company_name") or "?")
            regime = _token(first_supplied(row, "regime", "zone_type", "ct_regime"))
            taxable_income = _money(row, "taxable_income", "net_profit")
            provision = _money(row, "ct_provision", "tax_provision")
            row_revenue = _money(row, "revenue", "total_revenue")
            losses = _money(row, "losses_brought_forward", "tax_losses_brought_forward")
            ct = rules["corporate_tax"]
            period_end = _iso_day(first_supplied(row, "period_end", "tax_period_end"))
            if period_end and period_end >= date(2023, 6, 1):
                due_rule = ct["return_and_payment_months"][0]
                obligations.append({"obligation": "Corporate Tax return and payment", "entity": entity, "period_end": str(period_end),
                                    "due_date": str(_add_months(period_end, due_rule["months"])), "basis": due_rule["citation"],
                                    "citations": [make_citation(row, f"period_end={period_end}")]})
            relief = ct["small_business_relief"][0]
            if _token(first_supplied(row, "small_business_relief", "sbr_election")) in _YES:
                revenue_cap = Decimal(relief["revenue_limit_aed"])
                highest_prior = _money(row, "highest_prior_period_revenue")
                reasons = []
                if row_revenue is not None and row_revenue > revenue_cap:
                    reasons.append(f"revenue {fmt_report_amount(row_revenue, cur)} is above {fmt_report_amount(revenue_cap, cur)}")
                if highest_prior is not None and highest_prior > revenue_cap:
                    reasons.append(f"an earlier period had revenue {fmt_report_amount(highest_prior, cur)}, above {fmt_report_amount(revenue_cap, cur)}")
                if regime in {"qualifying_free_zone", "qfzp"}:
                    reasons.append("a Qualifying Free Zone Person cannot use it")
                if period_end and period_end > date.fromisoformat(relief["effective_to"]):
                    reasons.append(f"the period ends after {relief['effective_to']}")
                if reasons:
                    add("uae_small_business_relief_ineligible", "high", f"'{entity}' elected Small Business Relief, but {'; '.join(reasons)}.",
                        [make_citation(row, f"revenue={row_revenue}")], ["Revenue may be stated on a different basis or period."], entity=entity)
                else:
                    if row_revenue is None or highest_prior is None or period_end is None:
                        limit(f"uae_small_business_relief_unproven: for '{entity}' supply revenue, the highest earlier revenue and the period end.")
                    continue
            if taxable_income is None:
                limit(f"uae_corporate_tax_income_unknown: '{entity}' has no taxable income figure.")
                continue
            if not regime:
                seq += 1
                findings.append({
                    "id": f"UAE-{seq:03d}",
                    "kind": "uae_corporate_tax_scope_unknown",
                    "severity": "low",
                    "status": "insufficient_evidence",
                    "jurisdiction": "AE",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "entity": entity,
                    "currency": cur,
                    "calculation": f"UAE entity '{entity}' lacks mainland vs. qualifying free-zone (DIFC/ADGM/QFZP) regime classification.",
                    "citations": [make_citation(row, f"taxable_income={taxable_income}")],
                    "alternative_explanations": ["Confirm FTA Corporate Tax registration and qualifying free-zone status."],
                })
            elif regime == "mainland":
                rate = ct["rates"][0]
                band, pct = Decimal(rate["nil_band_aed"]), Decimal(rate["rate_pct"])
                chargeable, loss_note = taxable_income, ""
                if losses is not None and losses > 0 and taxable_income > 0:
                    used = min(losses, taxable_income * Decimal(ct["loss_offset_cap"][0]["pct"]) / Decimal("100"))
                    chargeable -= used
                    loss_note = f" after {fmt_report_amount(used, cur)} of earlier losses"
                expected_ct = quantize_money(max(chargeable - band, Decimal("0")) * pct / Decimal("100"), cur)
                if provision is None:
                    if expected_ct > 0:
                        limit(f"uae_corporate_tax_provision_unknown: '{entity}' shows no provision. The indicated tax is about {fmt_report_amount(expected_ct, cur)}.")
                elif abs(expected_ct - provision) > tol:
                    alternatives = ["Tax adjustments, earlier losses, or a taxable income figure that is still accounting profit."]
                    cap = Decimal(relief["revenue_limit_aed"])
                    if row_revenue is None or row_revenue <= cap:
                        alternatives.append(f"Small Business Relief, if elected and revenue never exceeded AED {cap:,.0f}.")
                    add("uae_corporate_tax_provision_gap", "medium",
                        f"Mainland UAE entity '{entity}' taxable income {fmt_report_amount(taxable_income, cur)}{loss_note} implies about {fmt_report_amount(expected_ct, cur)} of tax ({pct}% above AED {band:,.0f}) against {fmt_report_amount(provision, cur)} recorded.",
                        [make_citation(row, f"taxable_income={taxable_income}, provision={provision}")], alternatives,
                        entity=entity, excess_amount=fmt_report_amount(abs(expected_ct - provision), cur))
            else:
                limit(f"uae_corporate_tax_not_calculated: '{entity}' is recorded as '{regime}'. Free-zone and special regimes need a tax agent.")

    # 4. UAE WPS (Wage Protection System) payroll tie-out
    if payroll_register and wps_transfers:
        def grouped(rows: list[dict[str, Any]], *fields: str) -> tuple[dict[tuple[str, str], Decimal], dict[str, list[dict[str, Any]]], set[str]]:
            totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
            cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
            unknown: set[str] = set()
            for row in rows:
                period = str(first_supplied(row, "period", "pay_period") or "ALL").strip()
                amount = _money(row, *fields)
                if amount is None:
                    unknown.add(period)
                    continue
                totals[(period, str(first_supplied(row, "employee_id", "labour_card_no") or "").strip())] += amount
                if len(cits[period]) < 3:
                    cits[period].append(make_citation(row, f"{fields[0]}={amount}"))
            return totals, cits, unknown

        due_rows, pay_cits, due_unknown = grouped(payroll_register, "net_pay", "net_salary", "amount")
        paid_rows, wps_cits, paid_unknown = grouped(wps_transfers, "paid_amount", "wps_amount", "amount")
        wps_rules = rules["payroll"]["wage_protection"]
        for period in sorted({key[0] for key in (*due_rows, *paid_rows)} | due_unknown | paid_unknown):
            if period in due_unknown | paid_unknown:
                limit(f"uae_wps_amount_unknown: some {period} payroll or transfer rows have no amount, so the period was not compared.")
                continue
            due_total = sum((v for k, v in due_rows.items() if k[0] == period), Decimal("0"))
            paid = sum((v for k, v in paid_rows.items() if k[0] == period), Decimal("0"))
            period_cits = [*pay_cits.get(period, []), *wps_cits.get(period, [])]
            wage_month = _month(period)
            wps_rule = wps_due = None
            if wage_month:
                wps_due = _add_months(date(*wage_month, 1), 1)
                wps_rule = rule_on(wps_rules, date(*wage_month, 1))
            diff = abs(due_total - paid)
            if diff > tol:
                note = ""
                if wps_rule and due_total > 0:
                    share = paid / due_total * Decimal("100")
                    word = "meets" if share >= Decimal(wps_rule["establishment_threshold_pct"]) else "is below"
                    note = f" That is {quantize_money(share, cur)}% of wages, which {word} the {wps_rule['establishment_threshold_pct']}% establishment test, if paid on time."
                add("uae_wps_salary_mismatch", "high",
                    f"UAE WPS {period}: approved net payroll {fmt_report_amount(due_total, cur)} vs WPS transfer {fmt_report_amount(paid, cur)}.{note}",
                    period_cits, ["Payroll outside WPS, such as some free zones, or a documented hold or lawful deduction."],
                    period=period, excess_amount=fmt_report_amount(diff, cur))
            due_people = {k[1]: v for k, v in due_rows.items() if k[0] == period}
            paid_people = {k[1]: v for k, v in paid_rows.items() if k[0] == period}
            if "" not in due_people and "" not in paid_people:
                for person in sorted(due_people.keys() | paid_people.keys()):
                    owed, got = due_people.get(person, Decimal("0")), paid_people.get(person, Decimal("0"))
                    if abs(owed - got) > tol:
                        add("uae_wps_employee_mismatch", "high",
                            f"UAE WPS {period}, employee '{person}': net pay {fmt_report_amount(owed, cur)} vs transfer {fmt_report_amount(got, cur)}.",
                            period_cits, ["A documented hold, lawful deduction, final settlement or an employee paid outside WPS."],
                            period=period, employee_id=person,
                            **({} if diff > tol else {"excess_amount": fmt_report_amount(abs(owed - got), cur)}))
            if not wps_rule or not wps_due:
                limit(f"uae_wps_timing_not_checked: {period} has no confirmed timing rule in this pack.")
                continue
            for row in wps_transfers:
                if str(first_supplied(row, "period", "pay_period") or "ALL").strip() != period:
                    continue
                sent = _iso_day(first_supplied(row, "transfer_date", "payment_date"))
                if sent is None:
                    limit(f"uae_wps_timing_not_checked: {period} transfers have no usable date.")
                elif sent > wps_due:
                    add("uae_wps_late_transfer", "medium",
                        f"UAE WPS {period}: transfer on {sent} is after {wps_due}, the due date quoted from {wps_rule['citation']}. Confirm the resolution, because this pack's author could not open it.",
                        [make_citation(row, f"transfer_date={sent}")], ["Bank processing time, an exempt employer, or a transfer correcting an earlier payment."],
                        period=period)
    elif payroll_register or wps_transfers:
        coverage_limitations.append("uae_wps_reconciliation_skipped: provide both --payroll-register and --wps-transfers.")

    # 5. VAT registration: rolling 12-month taxable supplies for unregistered entities
    if revenue:
        reg = rules["vat"]["registration"][0]
        mandatory, voluntary = Decimal(reg["mandatory_aed"]), Decimal(reg["voluntary_aed"])
        by_entity: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in revenue:
            by_entity[str(first_supplied(row, "entity_id", "entity", "company_name") or "?").strip()].append(row)
        for entity, rows in sorted(by_entity.items()):
            if any(is_valid_uae_trn(str(first_supplied(row, "own_trn", "entity_trn") or "")) for row in rows):
                continue
            taxable: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
            unclear: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
            months: set[int] = set()
            for row in rows:
                when = _month(first_supplied(row, "period", "month", "date", "invoice_date"))
                amount = _money(row, "taxable_supplies", "net_amount", "amount")
                if when is None or amount is None:
                    limit(f"uae_vat_registration_rows_skipped: some '{entity}' revenue rows lack a YYYY-MM period or an amount.")
                    continue
                index = when[0] * 12 + when[1] - 1
                months.add(index)
                treatment = _token(first_supplied(row, "vat_treatment", "supply_type"))
                if treatment in _STANDARD | _ZERO | {"reverse_charge"}:
                    taxable[index] += amount
                elif treatment not in {"exempt", "out_of_scope"}:
                    unclear[index] += amount
            if not months:
                continue

            def window(values: dict[int, Decimal], last: int, span: int = reg["lookback_months"]) -> Decimal:
                return sum((v for m, v in values.items() if last - span < m <= last), Decimal("0"))

            latest = max(months)
            crossed = next((m for m in sorted(months) if window(taxable, m) > mandatory), None)
            possible = next((m for m in sorted(months) if window(taxable, m) + window(unclear, m) > mandatory), None)
            cits = [make_citation(row, "revenue row") for row in rows[:3]]
            if crossed is not None:
                add("uae_vat_registration_required", "high",
                    f"'{entity}' made {fmt_report_amount(window(taxable, crossed), cur)} of taxable supplies in the 12 months to {crossed // 12}-{crossed % 12 + 1:02d}, above AED {mandatory:,.0f}. No TRN is on record. An application is due within {reg['application_days']} days of having to register.",
                    cits, ["The entity is registered but its TRN is missing here, or some supplies are exempt."], entity=entity)
            elif possible is not None:
                add("uae_vat_registration_unclear", "medium",
                    f"'{entity}' may have crossed AED {mandatory:,.0f} in the 12 months to {possible // 12}-{possible % 12 + 1:02d}. The answer depends on {fmt_report_amount(window(unclear, possible), cur)} of revenue with no VAT treatment.",
                    cits, ["Some of this revenue may be exempt or out of scope."], entity=entity, status="insufficient_evidence")
            elif window(taxable, latest) > voluntary:
                add("uae_vat_voluntary_registration_available", "low",
                    f"'{entity}' made {fmt_report_amount(window(taxable, latest), cur)} of taxable supplies in the latest 12 months. It may register voluntarily above AED {voluntary:,.0f}, and must register above AED {mandatory:,.0f}.",
                    cits, ["Registration may not suit a business whose customers cannot recover VAT."], entity=entity)
            if crossed is None and any(latest - offset not in months for offset in range(reg["lookback_months"])):
                limit(f"uae_vat_registration_history_short: '{entity}' has fewer than 12 consecutive months, so staying under the limit is not proven.")
            if crossed is None:
                limit(f"uae_vat_registration_forecast: check whether '{entity}' expects to pass AED {mandatory:,.0f} in the next {reg['forward_days']} days, and include imports and related-party supplies.")

    return make_check_result(
        check_name="uae_audit",
        parameters={"default_currency": cur, "tolerance": str(tol)},
        input_summary={
            "vat_books": len(vat_books or []),
            "vat_return": len(vat_return or []),
            "tax_summary": len(tax_summary or []),
            "payroll_register": len(payroll_register or []),
            "wps_transfers": len(wps_transfers or []),
            "revenue": len(revenue or []),
        },
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=[{"detail": msg} for msg in coverage_limitations],
        untrusted_text_warnings=[],
        extra={
            "jurisdiction": "AE", "review_status": _REVIEW_STATUS, "rules_verified_on": rules["last_verified"],
            "obligations": obligations, "upcoming_rules": rules["upcoming"], "not_covered": rules["not_covered"],
        },
    )
