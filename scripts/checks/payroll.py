"""HR & Payroll Reconciliation: bank tie-out, MoM variance, statutory challans, and F&F recovery leakage."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_account,
    normalize_name,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    require_amount_currency,
    require_single_currency,
    resolve_currency,
)
from jurisdictions import review_jurisdiction_match

_EXITED_TOKENS = frozenset({"resigned", "terminated", "exited", "fnf", "full_and_final", "separated", "relieved"})
_STATUTORY_HEAD_MAP = {
    "pf": "epf",
    "epf": "epf",
    "epfo": "epf",
    "provident_fund": "epf",
    "esi": "esic",
    "esic": "esic",
    "pt": "pt",
    "ptax": "pt",
    "professional_tax": "pt",
    "tds": "tds",
    "24q": "tds",
    "tds_24q": "tds",
}


_PAY_PERIOD_FIELDS = ("period", "pay_period", "payroll_period", "month", "week", "period_start", "period_end")
_PAY_DATE_FIELDS = ("pay_date", "payment_date", "date")


def _emp_id(row: dict[str, Any]) -> str:
    return str(row.get("employee_id") or row.get("emp_id") or row.get("staff_id") or "").strip().upper()


def _emp_name(row: dict[str, Any]) -> str:
    return str(row.get("employee_name") or row.get("name") or row.get("full_name") or row.get("beneficiary_name") or "").strip()


def _emp_bank(row: dict[str, Any]) -> str:
    return normalize_account(row.get("bank_account") or row.get("salary_account") or row.get("beneficiary_account") or "")


def _emp_key(row: dict[str, Any]) -> str:
    eid = _emp_id(row)
    if eid:
        return f"ID:{eid}"
    bank = _emp_bank(row)
    if bank:
        return f"ACC:{bank}"
    return f"NAME:{normalize_name(_emp_name(row))}"


def _pays_employee(payment: dict[str, Any], employee: dict[str, Any]) -> bool:
    """Match on the first identifier both rows carry: employee ID, account, then name."""
    for read in (_emp_id, _emp_bank, lambda row: normalize_name(_emp_name(row))):
        paid, listed = read(payment), read(employee)
        if paid and listed:
            return bool(paid == listed)
    return False


def _net_pay(row: dict[str, Any]) -> Decimal | None:
    value = first_supplied(row, "net_pay", "net_salary", "payable_amount", "amount", "paid_amount")
    return parse_decimal(value, "net_pay") if value is not None else None


def _gross_pay(row: dict[str, Any]) -> Decimal | None:
    gross = first_supplied(row, "gross_pay", "gross_salary", "gross_earnings", "total_earnings", "ctc", "salary")
    return parse_decimal(gross, "gross_pay") if gross is not None else _net_pay(row)


def check_payroll_reconciliation(
    payroll_register: list[dict[str, Any]],
    *,
    bank_payments: list[dict[str, Any]] | None = None,
    prior_payroll: list[dict[str, Any]] | None = None,
    statutory_challans: list[dict[str, Any]] | None = None,
    fnf_settlements: list[dict[str, Any]] | None = None,
    tolerance: Decimal = Decimal("1.00"),
    mom_spike_pct: Decimal = Decimal("25"),
    mom_min_amount: Decimal | None = None,
    mom_min_currency: str | None = None,
    default_currency: str | None = None,
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Run HR & Payroll reconciliation checks across register, bank, prior month, challans, and F&F."""
    if not payroll_register and not bank_payments and not fnf_settlements:
        raise FinDataError("Supply --payroll-register (and optional --bank-payments / --prior-payroll / --challans / --fnf) for payroll check.")

    statutory_rows_to_check = payroll_register + (statutory_challans or [])
    statutory_scopes = {review_jurisdiction_match(row, "IN", declared=jurisdiction) for row in statutory_rows_to_check}
    indian_statutory_scope = bool(payroll_register) and statutory_scopes == {"included"}
    all_rows = payroll_register + (bank_payments or []) + (prior_payroll or []) + (fnf_settlements or [])
    warnings = detect_prompt_injection_markers(all_rows + (statutory_challans or []))
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows + ((statutory_challans or []) if indian_statutory_scope else []), default_currency)
    for record in all_rows:
        for field in ("net_pay", "net_salary", "payable_amount", "paid_amount", "gross_pay", "gross_salary",
                      "ctc", "salary", "total_earnings", "gross_earnings", "total_deductions", "fnf_payout", "notice_shortfall_amount", "notice_recovery_due",
                      "salary_advance_balance", "advance_due", "unreturned_assets_value", "asset_recovery_due",
                      "recovery_deducted", "recoveries", "allowance", "overtime", "reimbursement"):
            if field in record:
                require_amount_currency(record[field], currency, field)
    if mom_min_currency and mom_min_currency.upper() != currency:
        mom_min_amount = None
    if mom_min_amount is None and currency == "INR":
        mom_min_amount = Decimal("5000")

    # Index current payroll register
    reg_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    reg_by_bank: dict[str, list[dict[str, Any]]] = defaultdict(list)
    reg_by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    reg_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)

    statutory_fields = {
        "epf": ("epf", "pf", "pf_deduction", "employee_pf"),
        "esic": ("esic", "esi"),
        "pt": ("pt", "professional_tax"),
        "tds": ("tds", "tds_24q"),
    }
    statutory_deducted: dict[str, Decimal] = defaultdict(Decimal)
    statutory_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

    net_total = Decimal("0")
    missing_net = []
    arithmetic_checked = 0
    for row in payroll_register:
        eid = _emp_id(row)
        bank = _emp_bank(row)
        nname = normalize_name(_emp_name(row))
        ekey = _emp_key(row)
        if eid:
            reg_by_id[eid].append(row)
        if bank:
            reg_by_bank[bank].append(row)
        if nname:
            reg_by_name[nname].append(row)
        reg_by_key[ekey].append(row)

        stated_net = first_supplied(row, "net_pay", "net_salary", "payable_amount")
        net = parse_decimal(stated_net, "net_pay") if stated_net is not None else None
        if net is None:
            missing_net.append(row)
        else:
            net_total += net
        gross = first_supplied(row, "gross_pay", "gross_salary", "gross_earnings", "total_earnings")
        deductions = first_supplied(row, "total_deductions")
        if gross is not None and deductions is not None and net is not None:
            arithmetic_checked += 1
            expected = parse_decimal(gross, "gross earnings") - parse_decimal(deductions, "total deductions")
            if net != expected:
                findings.append({
                    "kind": "payroll_gross_to_net_difference", "employee_key": ekey,
                    "status": "verified_discrepancy", "evidence_confidence": "high",
                    "currency": currency, "excess_amount": fmt_report_amount(abs(net - expected), currency),
                    "calculation": f"For {ekey}, gross earnings less deductions give {currency} {fmt_report_amount(expected, currency)}. "
                                   f"The register shows net pay of {currency} {fmt_report_amount(net, currency)}.",
                    "alternative_explanations": ["Check separately paid adjustments, reimbursements and rounding."],
                    "citations": [make_citation(row)],
                })

        if indian_statutory_scope and statutory_challans is not None:
            for head, fields in statutory_fields.items():
                raw = first_supplied(row, *fields)
                require_amount_currency(raw, currency, head)
                amount = parse_optional_decimal(raw, head)
                if amount:
                    statutory_deducted[head] += amount
                    statutory_rows[head].append(row)

    if missing_net:
        coverage.append({"kind": "payroll_net_pay_missing", "detail": "Confirm missing net pay before totaling the register.",
                         "citations": [make_citation(row) for row in missing_net[:5]]})

    # 1. Repeated entries for the same payroll component.
    for ekey, erows in sorted(reg_by_key.items()):
        if len(erows) < 2:
            continue
        for field in ("overtime", "allowance", "reimbursement"):
            positive = [(row, parse_optional_decimal(row.get(field), field)) for row in erows]
            entries = [(row, amount) for row, amount in positive if amount > 0]
            if len(entries) < 2:
                continue
            total = sum((amount for _, amount in entries), Decimal(0))
            findings.append({
                "kind": "duplicate_payroll_overtime_or_allowance",
                "status": "unexplained_anomaly",
                "severity": "medium",
                "employee_key": ekey,
                "currency": currency,
                "excess_amount": None,
                "calculation": f"Employee {ekey} has {len(entries)} {field} entries totaling {fmt_report_amount(total, currency)} in the supplied register. Check the earning dates and approvals for repeated payments.",
                "innocent_alternatives": ["Split pay-cycle adjustment or separate shift-differential batch."],
                "citations": [make_citation(row, f"{field} entry") for row, _ in entries],
            })

    # A doubled register agrees with doubled bank payments, so the comparison below cannot show it.
    for ekey, erows in sorted(reg_by_key.items()):
        if ekey == "NAME:":
            continue
        same_pay: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for row in erows:
            net_value, gross_value = _net_pay(row), _gross_pay(row)
            # A stated period decides. Without one, different pay dates are separate pay runs.
            pay_period = next((stated for fields in (_PAY_PERIOD_FIELDS, _PAY_DATE_FIELDS)
                               if any(stated := tuple(str(row.get(field) or "").strip().lower() for field in fields))), ())
            if net_value is not None and net_value > 0:
                same_pay[(net_value, gross_value, pay_period)].append(row)
        for (net_value, _, _), repeats in same_pay.items():
            if len(repeats) < 2:
                continue
            bank_repeats = [brow for brow in bank_payments or [] if _net_pay(brow) == net_value and _pays_employee(brow, repeats[0])]
            if bank_payments is not None and len(bank_repeats) < 2:
                continue  # The bank comparison below reports a register that pays less than it lists.
            copies = len(repeats) if bank_payments is None else min(len(repeats), len(bank_repeats))
            findings.append({
                "kind": "repeated_payroll_register_entry",
                "status": "unexplained_anomaly",
                "severity": "high" if bank_repeats else "medium",
                "employee_key": ekey,
                "currency": currency,
                "excess_amount": fmt_report_amount(net_value * (copies - 1), currency),
                "calculation": (
                    f"Employee {ekey} is on the supplied register {len(repeats)} times with the same net pay of "
                    f"{fmt_report_amount(net_value, currency)}"
                    + (f", and the bank export shows {len(bank_repeats)} payments of that amount." if bank_repeats
                       else ". Bank payments were not supplied, so payment is not confirmed.")
                ),
                "innocent_alternatives": [
                    "Arrears, pay split into equal parts, a second pay period in one file, two people with the same name, or a repeated export row.",
                ],
                "citations": [make_citation(row, "Register row") for row in repeats] + [make_citation(row, "Bank payment") for row in bank_repeats],
            })

    # 2. Payroll Register vs Bank Disbursements
    if bank_payments is not None:
        bank_paid_by_ekey: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        bank_rows_by_ekey: dict[str, list[dict[str, Any]]] = defaultdict(list)
        unresolved_bank_rows: list[dict[str, Any]] = []
        unresolved_employee_keys: set[str] = set()
        uncertain_amounts: list[dict[str, Any]] = []

        for brow in bank_payments:
            amt = _net_pay(brow)
            if amt == 0:
                continue
            eid = _emp_id(brow)
            bank = _emp_bank(brow)
            nname = normalize_name(_emp_name(brow))
            id_matches = reg_by_id.get(eid, [])
            bank_matches = reg_by_bank.get(bank, [])
            name_matches = reg_by_name.get(nname, [])
            matched_rows = id_matches or bank_matches or name_matches
            matched_keys = {_emp_key(row) for row in matched_rows}
            conflict = bool(eid and not id_matches and any(_emp_id(row) for row in matched_rows))
            conflict |= bool(id_matches and bank_matches and eid not in {_emp_id(row) for row in bank_matches})
            registered_accounts = {account for row in id_matches if (account := _emp_bank(row))}
            conflict |= bool(bank and registered_accounts and bank not in registered_accounts)
            if amt is None or amt < 0:
                uncertain_amounts.append(brow)
                unresolved_employee_keys.update(matched_keys | {_emp_key(row) for row in bank_matches})
                continue
            if conflict or len(matched_keys) > 1 or not (eid or bank or nname):
                unresolved_bank_rows.append(brow)
                unresolved_employee_keys.update(matched_keys | {_emp_key(row) for row in bank_matches})
                continue
            if not matched_rows:
                findings.append({
                    "kind": "payroll_bank_unregistered_disbursement",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "employee_id": eid or _emp_name(brow),
                    "currency": resolve_currency(brow, currency),
                    "excess_amount": fmt_report_amount(amt, currency),
                    "calculation": f"Bank payroll disbursement of {fmt_report_amount(amt, currency)} to '{_emp_name(brow) or eid}' is missing from the HR-approved payroll register.",
                    "innocent_alternatives": ["Off-cycle contractor/intern payout or manual advance not routed through HR payroll."],
                    "citations": [make_citation(brow, f"unregistered bank payout {fmt_report_amount(amt, currency)}")],
                })
            else:
                target_key = next(iter(matched_keys))
                bank_paid_by_ekey[target_key] += amt
                bank_rows_by_ekey[target_key].append(brow)

        for ekey, reg_rows in sorted(reg_by_key.items()):
            if ekey in unresolved_employee_keys:
                continue
            amounts = [_net_pay(r) for r in reg_rows]
            if None in amounts or ekey == "NAME:":
                uncertain_amounts.extend(reg_rows)
                continue
            reg_net = sum((value for value in amounts if value is not None), Decimal("0"))
            paid_net = bank_paid_by_ekey.get(ekey, Decimal("0"))
            diff = paid_net - reg_net
            if abs(diff) > tolerance:
                findings.append({
                    "kind": "payroll_bank_net_pay_mismatch",
                    "status": "verified_discrepancy" if bank_rows_by_ekey[ekey] else "unexplained_anomaly",
                    "severity": "high",
                    "employee_key": ekey,
                    "currency": currency,
                    "excess_amount": fmt_report_amount(abs(diff), currency),
                    "calculation": f"Employee {ekey}: matched payments in the supplied bank export total {fmt_report_amount(paid_net, currency)} vs. HR payroll net pay {fmt_report_amount(reg_net, currency)} (diff {fmt_report_amount(abs(diff), currency)}).",
                    "innocent_alternatives": ["Separate reimbursement or TDS/advance adjustment paid in another bank batch."],
                    "citations": [make_citation(reg_rows[0], "HR net pay")] + [make_citation(b, "bank payout") for b in bank_rows_by_ekey[ekey][:3]],
                })
        if uncertain_amounts:
            coverage.append({
                "kind": "payroll_amount_unconfirmed", "count": len(uncertain_amounts),
                "detail": "Confirm employee identity, net pay and bank payout direction, including any reversals, before comparing these payments.",
                "citations": [make_citation(row, "Confirm net payout") for row in uncertain_amounts[:8]],
            })
        if unresolved_bank_rows:
            coverage.append({
                "kind": "payroll_bank_identity_unresolved", "count": len(unresolved_bank_rows),
                "detail": "Some bank payments have missing or conflicting employee identity or destination account. Confirm their assignment before comparing affected employee totals.",
                "citations": [make_citation(row, "Bank payout with unresolved employee identity") for row in unresolved_bank_rows],
            })
    else:
        coverage.append({"kind": "bank_payments_missing", "detail": "Get the salary bank export to check who was paid and how much."})

    # 3. Month-over-Month Payroll Variance
    if prior_payroll is not None and mom_min_amount is not None:
        prior_by_key: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        missing_pay: set[str] = set()
        for prow in prior_payroll:
            prior_amount = _gross_pay(prow)
            if prior_amount is None:
                missing_pay.add(_emp_key(prow))
            else:
                prior_by_key[_emp_key(prow)] += prior_amount
        for ekey, reg_rows in sorted(reg_by_key.items()):
            current = [_gross_pay(r) for r in reg_rows]
            if ekey in missing_pay or None in current or ekey == "NAME:":
                coverage.append({"kind": "payroll_comparison_incomplete", "detail": "Confirm employee identity and pay in both periods before comparing pay."})
                continue
            cur_gross = sum((value for value in current if value is not None), Decimal("0"))
            pri_gross = prior_by_key.get(ekey, Decimal("0"))
            if pri_gross > Decimal("0"):
                delta = cur_gross - pri_gross
                pct = (abs(delta) / pri_gross) * Decimal("100")
                if delta >= mom_min_amount and pct >= mom_spike_pct:
                    findings.append({
                        "kind": "payroll_mom_variance_outlier",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "employee_key": ekey,
                        "currency": currency,
                        "excess_amount": fmt_report_amount(delta, currency),
                        "calculation": (
                            f"Employee {ekey} gross pay jumped +{quantize_money(pct)}% "
                            f"({fmt_report_amount(pri_gross, currency)} -> {fmt_report_amount(cur_gross, currency)}, +{fmt_report_amount(delta, currency)})."
                        ),
                        "innocent_alternatives": ["Annual appraisal increment, sales commission, or approved joining/retention bonus."],
                        "citations": [make_citation(reg_rows[0], f"+{quantize_money(pct)}% MoM pay jump")],
                    })
    elif prior_payroll is None:
        coverage.append({"kind": "prior_payroll_missing", "detail": "No --prior-payroll provided; MoM employee salary variance skipped."})
    else:
        coverage.append({
            "kind": "payroll_variance_threshold_missing",
            "detail": f"Supply an approved salary variance amount in {currency} with --mom-min-amount.",
        })

    # 4. Statutory Payroll Tie-Out (EPF / ESIC / PT / TDS)
    if statutory_challans is not None and indian_statutory_scope:
        challan_paid: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        challan_cites: dict[str, list[dict[str, Any]]] = defaultdict(list)
        incomplete_heads: set[str] = set()
        for crow in statutory_challans:
            raw_head = str(crow.get("statutory_head") or crow.get("head") or crow.get("challan_type") or crow.get("type") or "").strip().lower().replace(" ", "_")
            head = _STATUTORY_HEAD_MAP.get(raw_head, raw_head)
            supplied = first_supplied(crow, "amount", "paid_amount", "challan_amount")
            if supplied is None:
                incomplete_heads.add(head)
                continue
            require_amount_currency(supplied, currency, "challan_amount")
            amt = parse_decimal(supplied, "challan_amount")
            if head:
                challan_paid[head] += amt
                challan_cites[head].append(make_citation(crow, f"{head} challan {fmt_report_amount(amt, currency)}"))
        for head in statutory_fields:
            ded = statutory_deducted.get(head, Decimal("0"))
            if ded > tolerance and (head not in challan_paid or head in incomplete_heads):
                coverage.append({
                    "kind": "payroll_challan_unconfirmed", "statutory_head": head.upper(),
                    "detail": f"Confirm the {head.upper()} challan amount for this period before reporting a difference.",
                    "citations": [make_citation(row, f"{head.upper()} deduction") for row in statutory_rows[head]],
                })
                continue
            paid = challan_paid.get(head, Decimal("0"))
            if ded > tolerance and (ded - paid) > tolerance:
                shortfall = ded - paid
                findings.append({
                    "kind": "payroll_statutory_deduction_challan_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "statutory_head": head.upper(),
                    "currency": currency,
                    "excess_amount": fmt_report_amount(shortfall, currency),
                    "calculation": f"Payroll deducted {head.upper()} {fmt_report_amount(ded, currency)}. Supplied challans show {fmt_report_amount(paid, currency)}, a difference of {fmt_report_amount(shortfall, currency)}.",
                    "innocent_alternatives": ["A timely remittance may be missing from the export. Check the filing period and original payment receipt."],
                    "citations": [make_citation(row, f"{head.upper()} deduction") for row in statutory_rows[head]]
                    + challan_cites[head],
                })
    elif indian_statutory_scope:
        coverage.append({"kind": "statutory_challans_missing", "detail": "No --challans provided; EPF/ESIC/PT/TDS challan tie-out skipped."})
    elif statutory_challans is not None or "scope_unverified" in statutory_scopes:
        coverage.append({
            "kind": "payroll_statutory_jurisdiction_unverified",
            "detail": "The India challan tie-out requires a payroll register and remittance records confirmed for India. Use the applicable country screen for other jurisdictions.",
        })

    # 5. F&F Recovery Leakage
    fnf_rows = list(fnf_settlements or []) + [
        r for r in payroll_register
        if str(r.get("status") or r.get("employment_status") or "").strip().lower() in _EXITED_TOKENS
    ]
    for frow in fnf_rows:
        payout = parse_optional_decimal(first_supplied(frow, "fnf_payout", "net_pay", "amount"), "fnf_payout", Decimal("0"))
        if payout <= Decimal("0"):
            continue
        notice_due = parse_optional_decimal(first_supplied(frow, "notice_shortfall_amount", "notice_recovery_due"), "notice_shortfall_amount", Decimal("0"))
        adv_due = parse_optional_decimal(first_supplied(frow, "salary_advance_balance", "advance_due"), "salary_advance_balance", Decimal("0"))
        asset_due = parse_optional_decimal(first_supplied(frow, "unreturned_assets_value", "asset_recovery_due"), "unreturned_assets_value", Decimal("0"))
        expected_rec = notice_due + adv_due + asset_due
        actual_rec = parse_optional_decimal(first_supplied(frow, "recovery_deducted", "recoveries"), "recovery_deducted", Decimal("0"))
        if expected_rec > tolerance and (expected_rec - actual_rec) > tolerance:
            leak = expected_rec - actual_rec
            findings.append({
                "kind": "fnf_recovery_leakage",
                "status": "verified_discrepancy",
                "severity": "high",
                "employee_id": _emp_id(frow) or _emp_name(frow),
                "currency": resolve_currency(frow, currency),
                "excess_amount": fmt_report_amount(leak, currency),
                "calculation": (
                    f"F&F payout {fmt_report_amount(payout, currency)} for '{_emp_name(frow) or _emp_id(frow)}' recovered only "
                    f"{fmt_report_amount(actual_rec, currency)} against {fmt_report_amount(expected_rec, currency)} due (notice/advance/asset shortfall {fmt_report_amount(leak, currency)})."
                ),
                "innocent_alternatives": ["HR/Management granted formal notice-period waiver or asset was returned after F&F sheet export."],
                "citations": [make_citation(frow, f"F&F unrecovered {fmt_report_amount(leak, currency)}")],
            })

    return make_check_result(
        check_name="payroll",
        parameters={
            "tolerance": str(tolerance),
            "mom_spike_pct": str(mom_spike_pct),
            "mom_min_amount": str(mom_min_amount) if mom_min_amount is not None else None,
            "default_currency": currency,
        },
        input_summary={
            "payroll_register_rows": len(payroll_register),
            "net_pay_total": fmt_report_amount(net_total, currency) if payroll_register and not missing_net else None,
            "gross_to_net_checked": arithmetic_checked,
            "bank_payments_rows": len(bank_payments or []),
            "prior_payroll_rows": len(prior_payroll or []),
            "statutory_challans_rows": len(statutory_challans or []),
            "fnf_rows": len(fnf_rows),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
