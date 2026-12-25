"""Ask whether India's Provident Fund (PF) and Employees' State Insurance (ESI) were deducted for the right people and amounts."""

from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Any

from checks.india_tds import load_india_rules, rule_on
from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_optional_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

_PF = ("pf_deducted", "epf_deducted", "employee_pf", "pf", "epf")
_ESI = ("esi_deducted", "esic_deducted", "employee_esi", "esi", "esic")
_YES = {"yes", "y", "true", "1"}


def _month_of(row: dict[str, Any], period: str) -> date | None:
    text = str(first_supplied(row, "period", "pay_period", "payroll_period", "month") or period).strip()
    if found := re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?", text):
        return date(int(found[1]), int(found[2]), 1)
    paid = parse_optional_date(first_supplied(row, "period_end"), field_name="period_end")
    return paid.replace(day=1) if paid else None


def _money(row: dict[str, Any], *fields: str) -> Decimal | None:
    value = first_supplied(row, *fields)
    return parse_optional_decimal(value, fields[0]) if value is not None else None


def _pf_wage(row: dict[str, Any]) -> Decimal | None:
    stated = _money(row, "pf_wages", "epf_wages")
    if stated is not None:
        return stated
    basic = _money(row, "basic_pay", "basic", "basic_salary")
    return None if basic is None else basic + (_money(row, "dearness_allowance", "da") or Decimal("0"))


class _Screen:
    def __init__(self, tolerance: Decimal, currency: str) -> None:
        self.tolerance, self.currency = tolerance, currency
        self.findings: list[dict[str, Any]] = []
        self.gaps: dict[str, list[dict[str, Any]]] = {}

    def ask(self, kind: str, row: dict[str, Any]) -> None:
        rows = self.gaps.setdefault(kind, [])
        if not rows or rows[-1] is not row:
            rows.append(row)

    def lead(self, kind: str, row: dict[str, Any], difference: Decimal, text: str, why: list[str], check: str) -> None:
        person = str(first_supplied(row, "employee_id", "emp_id", "employee_name", "name") or "")
        self.findings.append({
            "kind": kind, "status": "unexplained_anomaly", "severity": "medium", "employee": person, "currency": self.currency,
            "excess_amount": fmt_report_amount(difference, self.currency), "calculation": f"{person}: {text}",
            "alternative_explanations": why, "recommended_corroboration": [check], "citations": [make_citation(row, kind)],
        })


def _check_pf(row: dict[str, Any], month: date, rules: dict[str, Any], covered: bool, screen: _Screen) -> None:
    wage, deducted = _pf_wage(row), _money(row, *_PF)
    if wage is None or deducted is None:
        screen.ask("pf_columns", row)
        return
    month_end = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    first, last = (rule_on(rules["pf_wage_ceilings"], day) for day in (month, month_end))
    rate_row = rule_on(rules["pf_employee_rates"], month)
    if first is None or last is None or rate_row is None:
        screen.ask("no_rule", row)
        return
    if first is not last:
        screen.ask("pf_split_month", row)
        return
    ceiling, rate = Decimal(last["monthly_wage_inr"]), Decimal(rate_row["rate"])
    lower = Decimal(rate_row["lower_rate_for_some_businesses"])
    base = min(wage, ceiling)
    expected = quantize_money(base * rate, screen.currency)
    if not deducted:
        if covered and 0 < wage <= ceiling:
            screen.lead("payroll_pf_not_deducted", row, expected,
                        f"no PF was deducted on pay of {wage}, which is within the {ceiling} monthly limit. At {rate:%} it would be {expected}.",
                        ["The person may be exempt, such as someone who was above the limit on joining and never a member."],
                        "Ask payroll for the person's PF membership or exemption record.")
        return
    if expected - deducted > screen.tolerance and abs(deducted - base * lower) > screen.tolerance:
        screen.lead("payroll_pf_amount_differs", row, expected - deducted,
                    f"PF of {deducted} was deducted. {rate:%} of {base} is {expected}.",
                    [f"Some kinds of business may use {lower:%}.", "Unpaid leave may have reduced the pay PF is worked on."],
                    "Ask payroll which pay amount and rate were used.")


def _check_esi(row: dict[str, Any], month: date, rules: dict[str, Any], covered: bool, screen: _Screen) -> None:
    gross, deducted = _money(row, "esi_wages", "gross_pay", "gross_salary", "gross_earnings"), _money(row, *_ESI)
    if gross is None or deducted is None:
        screen.ask("esi_columns", row)
        return
    limit_row, rate_row = rule_on(rules["esi_wage_limits"], month), rule_on(rules["esi_employee_rates"], month)
    if limit_row is None or rate_row is None:
        screen.ask("no_rule", row)
        return
    disabled = str(row.get("has_disability") or "").strip().lower() in _YES
    limit = Decimal(limit_row["monthly_wage_with_disability_inr" if disabled else "monthly_wage_inr"])
    daily = _money(row, "esi_average_daily_wage", "average_daily_wage")
    exemption = rule_on(rules["esi_daily_exemptions"], month)
    if daily is not None and exemption and 0 < daily <= Decimal(exemption["average_daily_wage_max_inr"]):
        if deducted:
            screen.ask("esi_daily_exemption", row)
        return
    expected = (gross * Decimal(rate_row["rate"])).to_integral_value(rounding=ROUND_CEILING)
    if gross > limit:
        if deducted:
            screen.ask("esi_over_limit", row)
    elif not deducted:
        if covered and gross > 0:
            screen.lead("payroll_esi_not_deducted", row, expected,
                        f"no ESI was deducted on pay of {gross}, which is within the {limit} monthly limit. The employee share would be {expected}.",
                        ["The workplace may be outside the areas or sizes the scheme covers.", "People on very low daily pay do not pay the employee share."],
                        "Ask payroll whether this person and workplace are registered.")
    elif abs(expected - deducted) > screen.tolerance:
        screen.lead("payroll_esi_amount_differs", row, abs(expected - deducted),
                    f"ESI of {deducted} was deducted. The employee share on {gross} is {expected}.",
                    ["Some allowances may be left out of the pay ESI is worked on."], "Ask payroll which pay amount was used.")


def _check_basic_share(row: dict[str, Any], month: date, rules: dict[str, Any], screen: _Screen) -> None:
    rule = rule_on(rules["basic_pay_shares"], month)
    basic, gross = _pf_wage(row), _money(row, "gross_pay", "gross_salary", "gross_earnings")
    if rule and basic is not None and gross and basic < gross * Decimal(rule["smallest_share_of_total_pay"]):
        screen.ask("basic_below_share", row)


_QUESTIONS = {
    "month": "have no pay month, so they were not checked. Supply it as YYYY-MM.",
    "no_rule": "are for a month before the recorded rules, so they were not fully checked.",
    "pf_columns": "have no basic pay or no PF column, so PF was not checked for them.",
    "esi_columns": "have no gross pay or no ESI column, so ESI was not checked for them.",
    "pf_split_month": "are for a month in which the PF pay limit changed. Ask payroll how it split the month.",
    "pf_not_seen": "show no PF for anyone. Is the business registered for the Provident Fund?",
    "esi_not_seen": "show no ESI for anyone. Is the business registered for Employees' State Insurance?",
    "esi_daily_exemption": "show an employee deduction despite a reported average daily wage within the ESI exemption. Confirm the wage period and eligibility with payroll.",
    "esi_over_limit": "have ESI deducted although pay is above the limit. This is right when pay rose part-way through a contribution period (April to September, October to March). Ask payroll when it rose.",
    "basic_below_share": "have basic pay below half of total pay. Under the 2025 labour codes the extra allowances may count as wages for PF and other dues. Ask payroll whether it was reviewed.",
}


def check_india_payroll(
    payroll_register: list[dict[str, Any]], *, period: str = "", tolerance: Decimal = Decimal("2.00"), default_currency: str = "INR",
) -> dict[str, Any]:
    """Compare each employee's PF and ESI with the dated India rules. Every result is a question for payroll."""
    if not payroll_register:
        raise FinDataError("Supply the payroll register for the India payroll check.")
    currency = require_single_currency(payroll_register, default_currency)
    if currency != "INR":
        raise FinDataError("Indian statutory amounts must use INR reporting currency.")
    rules = load_india_rules().get("payroll")
    if not rules:
        raise FinDataError("The India payroll rules could not be read.")
    screen = _Screen(tolerance, currency)
    pf_used = any(_money(row, *_PF) for row in payroll_register)
    esi_used = any(_money(row, *_ESI) for row in payroll_register)
    for row in payroll_register:
        month = _month_of(row, period)
        if month is None:
            screen.ask("month", row)
            continue
        _check_pf(row, month, rules, pf_used, screen)
        _check_esi(row, month, rules, esi_used, screen)
        _check_basic_share(row, month, rules, screen)
    if not pf_used and "pf_columns" not in screen.gaps:
        screen.gaps["pf_not_seen"] = payroll_register
    if not esi_used and "esi_columns" not in screen.gaps:
        screen.gaps["esi_not_seen"] = payroll_register
    return make_check_result(
        check_name="india_payroll", parameters={"period": period, "tolerance": str(tolerance), "default_currency": currency},
        input_summary={"payroll_rows": len(payroll_register)}, findings=screen.findings, lookalikes_filtered=[],
        coverage_limitations=[{"kind": f"payroll_{kind}", "count": len(rows), "detail": f"{len(rows)} payroll row(s) {_QUESTIONS[kind]}",
                               "citations": [make_citation(row) for row in rows[:6]]} for kind, rows in screen.gaps.items()],
        untrusted_text_warnings=detect_prompt_injection_markers(payroll_register),
    )
