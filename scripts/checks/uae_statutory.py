"""UAE-specific statutory & tax screening checks (AED / FTA TRN & VAT / Corporate Tax / WPS).

Isolated module: never executed for non-UAE entities unless UAE jurisdiction is
configured or proven in entity records. Statutory rules carry
`review_status="unvalidated_pending_practitioner_review"`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from finmath import (
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

_UAE_VAT_RATES = (Decimal("0"), Decimal("5"))
_UAE_TRN_RE = re.compile(r"^100\d{12}$")
_UAE_CT_THRESHOLD = Decimal("375000.00")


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
    default_currency: str = "AED",
    tolerance: Decimal | str = Decimal("1.00"),
) -> dict[str, Any]:
    """Run UAE TRN, VAT 201, Corporate Tax threshold/regime, and WPS payroll checks."""
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00")) or Decimal("1.00")
    cur_hint = (default_currency or "AED").strip().upper()
    findings: list[dict[str, Any]] = []
    coverage_limitations: list[str] = []
    seq = 0

    all_rows = [*(vat_books or []), *(vat_return or []), *(tax_summary or []), *(payroll_register or []), *(wps_transfers or [])]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint

    # 1. UAE TRN format & 5% / 0% VAT rate sanity
    if vat_books:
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

            net = parse_optional_decimal(first_supplied(row, "net_amount", "taxable_value"), "net_amount")
            vat_amt = parse_optional_decimal(first_supplied(row, "vat_amount", "tax_amount"), "vat_amount")
            regime = str(first_supplied(row, "vat_treatment", "supply_type") or "").strip().lower()
            if net is not None and vat_amt is not None and net > 0 and regime not in {"exempt", "designated_zone", "reverse_charge", "mixed_rate"}:
                rate_pct = quantize_money((vat_amt / net) * Decimal("100"), cur)
                if all(abs(rate_pct - slab) > Decimal("0.50") for slab in _UAE_VAT_RATES):
                    seq += 1
                    findings.append({
                        "id": f"UAE-{seq:03d}",
                        "kind": "uae_vat_rate_anomaly",
                        "severity": "medium",
                        "jurisdiction": "AE",
                        "review_status": "unvalidated_pending_practitioner_review",
                        "invoice_id": inv_id,
                        "rate_pct": str(rate_pct),
                        "excess_amount": fmt_report_amount(vat_amt, cur),
                        "currency": str(row.get("currency") or cur).strip().upper(),
                        "calculation": f"Invoice '{inv_id}' effective UAE VAT rate {rate_pct}% differs from standard 5% or 0%.",
                        "citations": [make_citation(row, f"net={net}, vat={vat_amt}")],
                        "alternative_explanations": ["Mixed standard/exempt supply or municipality/tourism fee included in tax column."],
                    })

    # 2. UAE VAT 201 return reconciliation
    if vat_books and vat_return:
        books_by_period: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
        books_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in vat_books:
            period = str(first_supplied(row, "period", "vat_period") or "ALL").strip()
            side = str(first_supplied(row, "side", "ledger_side", "type") or "input").strip().lower()
            vat_amt = parse_optional_decimal(first_supplied(row, "vat_amount", "tax_amount"), "vat_amount", default=Decimal("0")) or Decimal("0")
            key = "output_vat" if side in {"output", "sales", "ar"} else "input_vat"
            books_by_period[period][key] += vat_amt
            if len(books_cits[period]) < 3:
                books_cits[period].append(make_citation(row, f"{key}={vat_amt}"))

        for rrow in vat_return:
            period = str(first_supplied(rrow, "period", "vat_period") or "ALL").strip()
            for key in ("output_vat", "input_vat"):
                ret_val = parse_optional_decimal(first_supplied(rrow, key), key)
                if ret_val is None:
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

    # 3. UAE Corporate Tax 9% above AED 375,000 + Free-Zone / Mainland guard
    if tax_summary:
        for row in tax_summary:
            entity = str(first_supplied(row, "entity", "company_name") or "?")
            regime = str(first_supplied(row, "regime", "zone_type", "ct_regime") or "").strip().lower()
            taxable_income = parse_optional_decimal(first_supplied(row, "taxable_income", "net_profit"), "taxable_income")
            provision = parse_optional_decimal(first_supplied(row, "ct_provision", "tax_provision"), "ct_provision", default=Decimal("0")) or Decimal("0")
            if taxable_income is None:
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
            elif regime == "mainland" and taxable_income > _UAE_CT_THRESHOLD:
                expected_ct = quantize_money((taxable_income - _UAE_CT_THRESHOLD) * Decimal("0.09"), cur)
                if abs(expected_ct - provision) > tol:
                    seq += 1
                    findings.append({
                        "id": f"UAE-{seq:03d}",
                        "kind": "uae_corporate_tax_provision_gap",
                        "severity": "medium",
                        "jurisdiction": "AE",
                        "review_status": "unvalidated_pending_practitioner_review",
                        "entity": entity,
                        "excess_amount": fmt_report_amount(abs(expected_ct - provision), cur),
                        "currency": cur,
                        "calculation": f"Mainland UAE entity '{entity}' taxable income {fmt_report_amount(taxable_income, cur)} implies ~{fmt_report_amount(expected_ct, cur)} CT (9% > AED 375k) vs recorded {fmt_report_amount(provision, cur)}.",
                        "citations": [make_citation(row, f"taxable_income={taxable_income}, provision={provision}")],
                        "alternative_explanations": ["Small Business Relief election (revenue <= AED 3M) or brought-forward tax losses."],
                    })

    # 4. UAE WPS (Wage Protection System) payroll tie-out
    if payroll_register and wps_transfers:
        due_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pay_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in payroll_register:
            period = str(first_supplied(row, "period", "pay_period") or "ALL").strip()
            net_pay = parse_optional_decimal(first_supplied(row, "net_pay", "net_salary", "amount"), "net_pay", default=Decimal("0")) or Decimal("0")
            due_by_period[period] += net_pay
            if len(pay_cits[period]) < 3:
                pay_cits[period].append(make_citation(row, f"net_pay={net_pay}"))

        paid_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        wps_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in wps_transfers:
            period = str(first_supplied(row, "period", "pay_period") or "ALL").strip()
            amt = parse_optional_decimal(first_supplied(row, "paid_amount", "wps_amount", "amount"), "paid_amount", default=Decimal("0")) or Decimal("0")
            paid_by_period[period] += amt
            if len(wps_cits[period]) < 3:
                wps_cits[period].append(make_citation(row, f"wps_paid={amt}"))

        for period, due in sorted(due_by_period.items()):
            paid = paid_by_period.get(period, Decimal("0"))
            diff = abs(due - paid)
            if diff > tol:
                seq += 1
                findings.append({
                    "id": f"UAE-{seq:03d}",
                    "kind": "uae_wps_salary_mismatch",
                    "severity": "high",
                    "jurisdiction": "AE",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "period": period,
                    "excess_amount": fmt_report_amount(diff, cur),
                    "currency": cur,
                    "calculation": f"UAE WPS {period}: approved net payroll {fmt_report_amount(due, cur)} vs WPS transfer {fmt_report_amount(paid, cur)}.",
                    "citations": [*pay_cits.get(period, []), *wps_cits.get(period, [])],
                    "alternative_explanations": ["DIFC/ADGM non-WPS payroll or documented salary hold/advance recovery."],
                })
    elif payroll_register or wps_transfers:
        coverage_limitations.append("uae_wps_reconciliation_skipped: provide both --payroll-register and --wps-transfers.")

    return make_check_result(
        check_name="uae_audit",
        parameters={"default_currency": cur, "tolerance": str(tol)},
        input_summary={
            "vat_books": len(vat_books or []),
            "vat_return": len(vat_return or []),
            "tax_summary": len(tax_summary or []),
            "payroll_register": len(payroll_register or []),
            "wps_transfers": len(wps_transfers or []),
        },
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=[{"detail": msg} for msg in coverage_limitations],
        untrusted_text_warnings=[],
        extra={"jurisdiction": "AE", "review_status": "unvalidated_pending_practitioner_review"},
    )
