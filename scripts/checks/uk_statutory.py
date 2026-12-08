"""UK-specific statutory & tax screening checks (GBP / HMRC VAT / PAYE RTI / Companies House).

Isolated module: never executed for non-UK entities unless UK jurisdiction is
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

_UK_STANDARD_VAT_RATES = (Decimal("0"), Decimal("5"), Decimal("20"))
_GB_9_RE = re.compile(r"^GB(\d{9})$")
_GB_12_RE = re.compile(r"^GB(\d{12})$")
_GB_GOV_RE = re.compile(r"^GB(?:GD|HA)\d{3}$")


def is_valid_uk_vat(value: str, *, verify_checksum: bool = True) -> bool:
    """Validate UK VAT registration format (GB + 9/12 digits or GD/HA) and Mod-97 checksum."""
    token = re.sub(r"[\s-]+", "", str(value or "").strip().upper())
    if not token:
        return False
    if _GB_GOV_RE.match(token) or _GB_12_RE.match(token):
        if _GB_12_RE.match(token) and verify_checksum:
            return _check_gb_mod97(token[2:11])
        return True
    m = _GB_9_RE.match(token)
    if not m:
        return False
    if not verify_checksum:
        return True
    return _check_gb_mod97(m.group(1))


def _check_gb_mod97(nine_digits: str) -> bool:
    digits = [int(ch) for ch in nine_digits]
    check_val = int(nine_digits[7:9])
    weighted = sum(d * w for d, w in zip(digits[:7], (8, 7, 6, 5, 4, 3, 2)))
    rem_old = (weighted + check_val) % 97
    rem_new = (weighted + 55 + check_val) % 97
    return rem_old == 0 or rem_new == 0


def check_uk_statutory_audit(
    *,
    vat_books: list[dict[str, Any]] | None = None,
    vat_return: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    rti_remittances: list[dict[str, Any]] | None = None,
    dormant_entities: list[dict[str, Any]] | None = None,
    default_currency: str = "GBP",
    tolerance: Decimal | str = Decimal("1.00"),
) -> dict[str, Any]:
    """Run UK VAT, PAYE/RTI, and dormant-entity screening checks."""
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00")) or Decimal("1.00")
    cur_hint = (default_currency or "GBP").strip().upper()
    findings: list[dict[str, Any]] = []
    coverage_limitations: list[str] = []
    seq = 0

    all_rows = [*(vat_books or []), *(vat_return or []), *(payroll_register or []), *(rti_remittances or []), *(dormant_entities or [])]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint

    # 1. UK VAT number & rate sanity on vat_books
    if vat_books:
        seen_invalid_vat: set[str] = set()
        for row in vat_books:
            vat_no = str(first_supplied(row, "vat_number", "uk_vat_number", "supplier_vat") or "").strip()
            inv_id = str(first_supplied(row, "invoice_id", "record_id", "doc_no") or "?")
            if vat_no and not is_valid_uk_vat(vat_no) and vat_no not in seen_invalid_vat:
                seen_invalid_vat.add(vat_no)
                seq += 1
                findings.append({
                    "id": f"UK-{seq:03d}",
                    "kind": "uk_invalid_vat_number",
                    "severity": "medium",
                    "jurisdiction": "UK",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "vat_number": vat_no,
                    "invoice_id": inv_id,
                    "currency": str(row.get("currency") or cur).strip().upper(),
                    "calculation": f"UK VAT number '{vat_no}' on '{inv_id}' failed GB format/Mod-97 checksum validation.",
                    "citations": [make_citation(row, f"vat_number={vat_no}")],
                    "alternative_explanations": ["Redacted placeholder VAT number or overseas (non-GB) supplier."],
                })

            net = parse_optional_decimal(first_supplied(row, "net_amount", "taxable_value"), "net_amount")
            vat_amt = parse_optional_decimal(first_supplied(row, "vat_amount", "tax_amount"), "vat_amount")
            regime = str(first_supplied(row, "vat_treatment", "tax_treatment") or "").strip().lower()
            if net is not None and vat_amt is not None and net > 0 and regime not in {"reverse_charge", "exempt", "mixed_rate", "outside_scope"}:
                rate_pct = quantize_money((vat_amt / net) * Decimal("100"), cur)
                if all(abs(rate_pct - slab) > Decimal("0.50") for slab in _UK_STANDARD_VAT_RATES):
                    seq += 1
                    findings.append({
                        "id": f"UK-{seq:03d}",
                        "kind": "uk_vat_rate_anomaly",
                        "severity": "medium",
                        "jurisdiction": "UK",
                        "review_status": "unvalidated_pending_practitioner_review",
                        "invoice_id": inv_id,
                        "rate_pct": str(rate_pct),
                        "excess_amount": fmt_report_amount(vat_amt, cur),
                        "currency": str(row.get("currency") or cur).strip().upper(),
                        "calculation": f"Invoice '{inv_id}' effective UK VAT rate {rate_pct}% ({fmt_report_amount(vat_amt, cur)} on {fmt_report_amount(net, cur)}) differs from 0%/5%/20%.",
                        "citations": [make_citation(row, f"net={net}, vat={vat_amt}")],
                        "alternative_explanations": ["Mixed-rate invoice (e.g. standard 20% + zero-rated items) or partial exemption."],
                    })

    # 2. UK VAT Box 1/4/6/7 reconciliation (vat_books vs vat_return)
    if vat_books and vat_return:
        books_by_period: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
        books_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in vat_books:
            period = str(first_supplied(row, "period", "vat_period") or "ALL").strip()
            side = str(first_supplied(row, "side", "ledger_side", "type") or "input").strip().lower()
            net = parse_optional_decimal(first_supplied(row, "net_amount", "taxable_value"), "net_amount", default=Decimal("0")) or Decimal("0")
            vat_amt = parse_optional_decimal(first_supplied(row, "vat_amount", "tax_amount"), "vat_amount", default=Decimal("0")) or Decimal("0")
            if side in {"output", "sales", "ar"}:
                books_by_period[period]["box1"] += vat_amt
                books_by_period[period]["box6"] += net
            else:
                books_by_period[period]["box4"] += vat_amt
                books_by_period[period]["box7"] += net
            if len(books_cits[period]) < 3:
                books_cits[period].append(make_citation(row, f"period={period}, side={side}, vat={vat_amt}"))

        for rrow in vat_return:
            period = str(first_supplied(rrow, "period", "vat_period") or "ALL").strip()
            b_sums = books_by_period.get(period, {})
            for box_key, field_names in (
                ("box1", ("box1_output_vat", "output_vat", "box1")),
                ("box4", ("box4_input_vat", "input_vat", "box4")),
            ):
                ret_val = parse_optional_decimal(first_supplied(rrow, *field_names), box_key)
                if ret_val is None:
                    continue
                book_val = b_sums.get(box_key, Decimal("0"))
                diff = abs(ret_val - book_val)
                if diff > tol:
                    seq += 1
                    findings.append({
                        "id": f"UK-{seq:03d}",
                        "kind": "uk_vat_return_mismatch",
                        "severity": "high",
                        "jurisdiction": "UK",
                        "review_status": "unvalidated_pending_practitioner_review",
                        "period": period,
                        "box": box_key,
                        "excess_amount": fmt_report_amount(diff, cur),
                        "currency": cur,
                        "calculation": f"UK VAT {period} {box_key}: return {fmt_report_amount(ret_val, cur)} vs books {fmt_report_amount(book_val, cur)} (diff {fmt_report_amount(diff, cur)}).",
                        "citations": [make_citation(rrow, f"{box_key}={ret_val}"), *books_cits.get(period, [])],
                        "alternative_explanations": ["Late-posted purchase/sales invoices or flat-rate scheme adjustment."],
                    })
    elif vat_books or vat_return:
        coverage_limitations.append("uk_vat_return_reconciliation_skipped: provide both --vat-books and --vat-return.")

    # 3. UK PAYE / NIC RTI tie-out
    if payroll_register and rti_remittances:
        due_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        pay_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in payroll_register:
            period = str(first_supplied(row, "period", "tax_month", "pay_period") or "ALL").strip()
            paye = parse_optional_decimal(first_supplied(row, "paye_tax", "paye"), "paye", default=Decimal("0")) or Decimal("0")
            ee_nic = parse_optional_decimal(first_supplied(row, "employee_nic", "ee_nic"), "ee_nic", default=Decimal("0")) or Decimal("0")
            er_nic = parse_optional_decimal(first_supplied(row, "employer_nic", "er_nic"), "er_nic", default=Decimal("0")) or Decimal("0")
            due_by_period[period] += paye + ee_nic + er_nic
            if len(pay_cits[period]) < 3:
                pay_cits[period].append(make_citation(row, f"PAYE+NIC={paye + ee_nic + er_nic}"))

        paid_by_period: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        rti_cits: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rti_remittances:
            period = str(first_supplied(row, "period", "tax_month", "pay_period") or "ALL").strip()
            amt = parse_optional_decimal(first_supplied(row, "remitted_amount", "paid_amount", "amount"), "remitted_amount", default=Decimal("0")) or Decimal("0")
            paid_by_period[period] += amt
            if len(rti_cits[period]) < 3:
                rti_cits[period].append(make_citation(row, f"remitted={amt}"))

        for period, due in sorted(due_by_period.items()):
            paid = paid_by_period.get(period, Decimal("0"))
            diff = due - paid
            if abs(diff) > tol:
                seq += 1
                findings.append({
                    "id": f"UK-{seq:03d}",
                    "kind": "uk_paye_rti_mismatch",
                    "severity": "high",
                    "jurisdiction": "UK",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "period": period,
                    "excess_amount": fmt_report_amount(abs(diff), cur),
                    "currency": cur,
                    "calculation": f"UK PAYE/NIC {period}: payroll liability {fmt_report_amount(due, cur)} vs HMRC RTI remittance {fmt_report_amount(paid, cur)}.",
                    "citations": [*pay_cits.get(period, []), *rti_cits.get(period, [])],
                    "alternative_explanations": ["Employment Allowance offset, statutory maternity/sick pay recovery, or timing difference."],
                })
    elif payroll_register or rti_remittances:
        coverage_limitations.append("uk_paye_rti_skipped: provide both --payroll-register and --rti-remittances.")

    # 4. Dormant entity activity screen
    if dormant_entities:
        for row in dormant_entities:
            status = str(first_supplied(row, "company_status", "status") or "").strip().lower()
            amt = parse_optional_decimal(first_supplied(row, "movement_amount", "amount"), "amount", default=Decimal("0")) or Decimal("0")
            purpose = str(first_supplied(row, "purpose", "description") or "").strip().lower()
            if status == "dormant" and abs(amt) > Decimal("0") and "companies house" not in purpose and "filing fee" not in purpose:
                seq += 1
                entity = str(first_supplied(row, "entity", "company_name") or "?")
                findings.append({
                    "id": f"UK-{seq:03d}",
                    "kind": "uk_dormant_account_activity",
                    "severity": "medium",
                    "jurisdiction": "UK",
                    "review_status": "unvalidated_pending_practitioner_review",
                    "entity": entity,
                    "excess_amount": fmt_report_amount(abs(amt), cur),
                    "currency": str(row.get("currency") or cur).strip().upper(),
                    "calculation": f"Dormant UK entity '{entity}' recorded non-exempt movement {fmt_report_amount(abs(amt), cur)}.",
                    "citations": [make_citation(row, f"dormant movement={amt}")],
                    "alternative_explanations": ["Permitted Companies House filing fee or share-capital payment."],
                })

    return make_check_result(
        check_name="uk_audit",
        parameters={"default_currency": cur, "tolerance": str(tol)},
        input_summary={
            "vat_books": len(vat_books or []),
            "vat_return": len(vat_return or []),
            "payroll_register": len(payroll_register or []),
            "rti_remittances": len(rti_remittances or []),
            "dormant_entities": len(dormant_entities or []),
        },
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=[{"detail": msg} for msg in coverage_limitations],
        untrusted_text_warnings=[],
        extra={"jurisdiction": "UK", "review_status": "unvalidated_pending_practitioner_review"},
    )
