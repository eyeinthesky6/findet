"""US-specific statutory & tax screening checks (USD / IRS EIN & 1099 / State Sales Tax / Form 941).

Isolated module: never executed for non-US entities unless US jurisdiction is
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
    normalize_name,
    parse_optional_decimal,
    require_single_currency,
)

_US_EIN_RE = re.compile(r"^(\d{2})-?(\d{7})$")
_INVALID_EIN_PREFIXES = frozenset({
    "00", "07", "08", "09", "17", "18", "19", "28", "29", "49", "69", "70", "78", "79", "89",
})
_US_1099_THRESHOLD = Decimal("600.00")


def is_valid_us_ein(value: str) -> bool:
    """Validate US 9-digit IRS EIN format and exclude unassigned two-digit prefixes."""
    token = str(value or "").strip()
    m = _US_EIN_RE.match(token)
    if not m:
        return False
    return m.group(1) not in _INVALID_EIN_PREFIXES


def check_us_statutory_audit(
    *,
    vendors: list[dict[str, Any]] | None = None,
    vendor_payments: list[dict[str, Any]] | None = None,
    sales_tax_books: list[dict[str, Any]] | None = None,
    sales_tax_returns: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    form_941_payments: list[dict[str, Any]] | None = None,
    default_currency: str = "USD",
    tolerance: Decimal | str = Decimal("1.00"),
) -> dict[str, Any]:
    """Run US EIN, 1099-NEC threshold/W-9, State Sales Tax, and Form 941 payroll checks."""
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00")) or Decimal("1.00")
    cur_hint = (default_currency or "USD").strip().upper()
    findings: list[dict[str, Any]] = []
    coverage_limitations: list[str] = []
    seq = 0

    all_rows = [
        *(vendors or []),
        *(vendor_payments or []),
        *(sales_tax_books or []),
        *(sales_tax_returns or []),
        *(payroll_register or []),
        *(form_941_payments or []),
    ]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint

    # 1. US EIN format validation
    vendor_meta: dict[str, dict[str, Any]] = {}
    if vendors:
        seen_bad_ein: set[str] = set()
        for row in vendors:
            vid = normalize_name(str(row.get("vendor_id") or ""))
            vname_k = normalize_name(str(first_supplied(row, "vendor_name", "name") or ""))
            if vid:
                vendor_meta[vid] = row
            if vname_k:
                vendor_meta[vname_k] = row
            ein = str(first_supplied(row, "ein", "us_ein", "tin") or "").strip()
            if ein and not is_valid_us_ein(ein) and ein not in seen_bad_ein:
                seen_bad_ein.add(ein)
                seq += 1
                vname = str(first_supplied(row, "vendor_name", "name", "vendor_id") or "?")
                findings.append({
                    "id": f"US-{seq:03d}",
                    "kind": "us_invalid_ein",
                    "severity": "medium",
                    "jurisdiction": "US",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "vendor_name": vname,
                    "ein": ein,
                    "currency": str(row.get("currency") or cur).strip().upper(),
                    "calculation": f"US EIN/TIN '{ein}' for '{vname}' failed IRS 9-digit prefix/format validation.",
                    "citations": [make_citation(row, f"ein={ein}")],
                    "alternative_explanations": ["Individual SSN redacted or foreign W-8BEN supplier without US EIN."],
                })

    # 2. US 1099-NEC >= $600 contractor threshold & missing W-9/TIN check
    if vendor_payments:
        pay_by_vendor: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pay_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        pay_meta: dict[str, dict[str, Any]] = {}
        for row in vendor_payments:
            vname = str(first_supplied(row, "vendor_name", "payee_name", "vendor_id") or "").strip()
            vkey = normalize_name(vname)
            if not vkey:
                continue
            amt = parse_optional_decimal(first_supplied(row, "paid_amount", "amount"), "amount", default=Decimal("0")) or Decimal("0")
            if amt <= 0:
                continue
            pay_by_vendor[vkey] += amt
            pay_meta.setdefault(vkey, row)
            if len(pay_cits[vkey]) < 3:
                pay_cits[vkey].append(make_citation(row, f"paid={amt}"))

        for vkey, total in sorted(pay_by_vendor.items()):
            if total < _US_1099_THRESHOLD:
                continue
            p_row = pay_meta[vkey]
            vid_lookup = normalize_name(str(p_row.get("vendor_id") or ""))
            meta = vendor_meta.get(vid_lookup) or vendor_meta.get(vkey) or p_row
            entity_type = str(first_supplied(meta, "entity_type", "tax_classification") or "").strip().lower()
            service_type = str(first_supplied(meta, "service_type", "category") or "").strip().lower()
            is_corp = entity_type in {"c-corp", "s-corp", "corp", "corporation"}
            if is_corp and service_type not in {"legal", "medical", "attorney"}:
                continue
            w9_flag = str(first_supplied(meta, "w9_on_file") or "").strip().upper()
            raw_tin = str(first_supplied(meta, "tin", "ein", "us_ein") or "").strip()
            has_valid_tin = bool(raw_tin) and (is_valid_us_ein(raw_tin) if "-" in raw_tin or raw_tin.isdigit() else True)
            if w9_flag in {"N", "NO", "FALSE"}:
                missing_w9 = True
            elif w9_flag in {"Y", "YES", "TRUE"}:
                missing_w9 = False
            else:
                missing_w9 = not has_valid_tin
            filed_1099 = str(first_supplied(meta, "form_1099_filed", "1099_filed") or "").strip().upper()
            if missing_w9 or filed_1099 in {"N", "NO", "FALSE"}:
                seq += 1
                vname = str(first_supplied(meta, "vendor_name", "payee_name", "vendor_id") or vkey)
                findings.append({
                    "id": f"US-{seq:03d}",
                    "kind": "us_1099_threshold_exception",
                    "severity": "medium",
                    "jurisdiction": "US",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "vendor_name": vname,
                    "excess_amount": fmt_report_amount(total, cur),
                    "currency": cur,
                    "calculation": f"US contractor '{vname}' payments total {fmt_report_amount(total, cur)} (>= $600) with missing W-9/TIN or unfiled Form 1099.",
                    "citations": pay_cits[vkey],
                    "alternative_explanations": ["Payments settled via credit card/third-party network (1099-K) or exempt corporate entity."],
                })

    # 3. US State & Local Sales Tax reconciliation (grouped by state; no national VAT assumption)
    if sales_tax_books and sales_tax_returns:
        books_by_state: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        books_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in sales_tax_books:
            state = str(first_supplied(row, "state", "jurisdiction_state") or "UNKNOWN").strip().upper()
            tax_amt = parse_optional_decimal(first_supplied(row, "sales_tax_collected", "tax_amount"), "sales_tax", default=Decimal("0")) or Decimal("0")
            books_by_state[state] += tax_amt
            if len(books_cits[state]) < 3:
                books_cits[state].append(make_citation(row, f"state={state}, tax={tax_amt}"))

        for rrow in sales_tax_returns:
            state = str(first_supplied(rrow, "state", "jurisdiction_state") or "UNKNOWN").strip().upper()
            ret_tax = parse_optional_decimal(first_supplied(rrow, "tax_reported", "sales_tax_due", "tax_amount"), "tax_reported")
            if ret_tax is None:
                continue
            book_tax = books_by_state.get(state, Decimal("0"))
            diff = abs(ret_tax - book_tax)
            if diff > tol:
                seq += 1
                findings.append({
                    "id": f"US-{seq:03d}",
                    "kind": "us_sales_tax_mismatch",
                    "severity": "high",
                    "jurisdiction": "US",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "state": state,
                    "excess_amount": fmt_report_amount(diff, cur),
                    "currency": cur,
                    "calculation": f"US state '{state}' sales tax return {fmt_report_amount(ret_tax, cur)} vs books {fmt_report_amount(book_tax, cur)}.",
                    "citations": [make_citation(rrow, f"state={state}, reported={ret_tax}"), *books_cits.get(state, [])],
                    "alternative_explanations": ["Marketplace facilitator collection (e.g. Amazon/Shopify) or exempt resale certificates."],
                })
    elif sales_tax_books or sales_tax_returns:
        coverage_limitations.append("us_sales_tax_reconciliation_skipped: provide both --sales-tax-books and --sales-tax-returns.")

    # 4. US Form 941 Federal Withholding + FICA tie-out
    if payroll_register and form_941_payments:
        due_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pay_cits_941: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in payroll_register:
            period = str(first_supplied(row, "period", "quarter", "pay_period") or "ALL").strip()
            fit = parse_optional_decimal(first_supplied(row, "federal_tax", "fit_withheld"), "fit", default=Decimal("0")) or Decimal("0")
            ee_fica = parse_optional_decimal(first_supplied(row, "employee_fica", "ee_fica"), "ee_fica", default=Decimal("0")) or Decimal("0")
            er_fica = parse_optional_decimal(first_supplied(row, "employer_fica", "er_fica"), "er_fica", default=Decimal("0")) or Decimal("0")
            due_by_period[period] += fit + ee_fica + er_fica
            if len(pay_cits_941[period]) < 3:
                pay_cits_941[period].append(make_citation(row, f"FIT+FICA={fit + ee_fica + er_fica}"))

        paid_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        eftps_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in form_941_payments:
            period = str(first_supplied(row, "period", "quarter", "pay_period") or "ALL").strip()
            amt = parse_optional_decimal(first_supplied(row, "paid_amount", "eftps_amount", "amount"), "paid_amount", default=Decimal("0")) or Decimal("0")
            paid_by_period[period] += amt
            if len(eftps_cits[period]) < 3:
                eftps_cits[period].append(make_citation(row, f"eftps={amt}"))

        for period, due in sorted(due_by_period.items()):
            paid = paid_by_period.get(period, Decimal("0"))
            diff = abs(due - paid)
            if diff > tol:
                seq += 1
                findings.append({
                    "id": f"US-{seq:03d}",
                    "kind": "us_payroll_941_mismatch",
                    "severity": "high",
                    "jurisdiction": "US",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "period": period,
                    "excess_amount": fmt_report_amount(diff, cur),
                    "currency": cur,
                    "calculation": f"US Form 941 {period}: payroll FIT+FICA {fmt_report_amount(due, cur)} vs EFTPS deposits {fmt_report_amount(paid, cur)}.",
                    "citations": [*pay_cits_941.get(period, []), *eftps_cits.get(period, [])],
                    "alternative_explanations": ["Quarter-end deposit timing or R&D payroll tax credit offset."],
                })
    elif payroll_register or form_941_payments:
        coverage_limitations.append("us_payroll_941_skipped: provide both --payroll-register and --form-941-payments.")

    return make_check_result(
        check_name="us_audit",
        parameters={"default_currency": cur, "tolerance": str(tol)},
        input_summary={
            "vendors": len(vendors or []),
            "vendor_payments": len(vendor_payments or []),
            "sales_tax_books": len(sales_tax_books or []),
            "sales_tax_returns": len(sales_tax_returns or []),
            "payroll_register": len(payroll_register or []),
            "form_941_payments": len(form_941_payments or []),
        },
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=[{"detail": msg} for msg in coverage_limitations],
        untrusted_text_warnings=[],
        extra={"jurisdiction": "US", "review_status": "unvalidated_pending_practitioner_review"},
    )
