"""UK-specific statutory & tax screening checks (GBP / HMRC VAT / Corporation Tax / PAYE RTI / wages / pensions).

Isolated module: never executed for non-UK entities unless UK jurisdiction is
configured or proven in entity records. Statutory rules carry
`review_status="unvalidated_pending_practitioner_review"`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from checks.statutory_common import (
    CLAIMED_FIELDS,
    INPUT,
    ISO_DATE,
    OUTPUT,
    REVIEW_STATUS,
    SIDE_FIELDS,
    VAT_ROUNDING,
    vat_allowance,
    EntityIndex,
    FindingsBuilder,
    Limitations,
    QuestionedVat,
    RecordReader,
    RegistrationEvidence,
    Row,
    Scope,
    add_months,
    is_blank_label,
    load_rules,
    lost_digits,
    month_end,
    negative_provision,
    pair_scopes,
    parse_month,
    period_last_day,
    registration_evidence,
    registration_question,
    row_reference,
    rule_on,
    same_id,
    same_registration,
    settle_versions,
    token,
    trade_side,
    without_decimal,
    yes_no,
)
from checks.statutory_repeats import Columns, RepeatedFiles, SameRows
from finmath import (
    FinDataError,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_optional_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

Rule = dict[str, Any]
Span = tuple[date, date]

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "uk-statutory-rules.json"
_VAT_NUMBER_RE = re.compile(r"(?:GB|XI)?(?:([0-9]{9})(?:[0-9]{3})?|(GD|HA)([0-9]{3}))")
_OVERSEAS_PREFIXES = {
    "AT", "BE", "BG", "CH", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "EU", "FI", "FR", "HR", "HU", "IE", "IM", "IT", "LT",
    "LU", "LV", "MT", "NL", "NO", "PL", "PT", "RO", "SE", "SI", "SK",
}
_UK_COUNTRIES = {"uk", "gb", "xi", "united_kingdom", "great_britain", "england", "scotland", "wales", "northern_ireland"}
_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_VAT_NUMBER_FIELDS = ("vat_number", "uk_vat_number", "supplier_vat", "supplier_vat_number")
_OWN_VAT_FIELDS = ("own_vat_number", "entity_vat_number", "vat_registration_number")
_REGISTRATION_FIELDS = ("filing_registration_id", "vat_registration_id", "registration_id", *_OWN_VAT_FIELDS)
_OWN_NUMBER_FIELDS = (*_OWN_VAT_FIELDS, "vat_registration_id", "filing_registration_id", "registration_id")
_PAYE_FIELDS = ("paye_reference", "employer_paye_reference")
_TREATMENT_FIELDS = ("vat_treatment", "tax_treatment", "supply_type")
_PERIOD_FIELDS = ("period", "tax_month", "pay_period")
_TREATMENTS = {
    "standard": "standard", "standard_rate": "standard", "standard_rated": "standard", "standard_20": "standard",
    "standard_rated_20": "standard", "20": "standard", "20_vat": "standard", "20_vat_on_income": "standard", "20_vat_on_expenses": "standard",
    "reduced": "reduced", "reduced_rate": "reduced", "reduced_rated": "reduced", "reduced_5": "reduced", "reduced_rated_5": "reduced",
    "5": "reduced", "5_vat": "reduced", "5_vat_on_income": "reduced", "5_vat_on_expenses": "reduced",
    "zero": "zero", "zero_rate": "zero", "zero_rated": "zero", "export": "zero",
    "exempt": "exempt", "exempt_income": "exempt", "exempt_expense": "exempt", "exempt_expenses": "exempt",
    "outside_scope": "outside", "out_of_scope": "outside", "outside_the_scope": "outside", "outside_scope_of_vat": "outside",
    "mixed": "mixed", "mixed_rate": "mixed", "margin": "mixed", "margin_scheme": "mixed",
    **dict.fromkeys(("children_meal", "children_s_meal", "children_admission", "children_s_admission", "family_attraction",
                     "family_rate", "temporary_family_rate"), "family_activities"),
    **dict.fromkeys(("domestic_electricity", "qualifying_electricity", "de_minimis_electricity", "electricity_de_minimis"), "electricity"),
}
_TAXABLE = {"standard", "reduced", "zero", "family_activities", "electricity", "reverse_charge"}
_CAR_PURCHASE = {"car_purchase", "motor_car_purchase", "company_car_purchase", "purchase_of_car", "purchase_of_motor_car", "new_car"}
_CAR_LEASE = {"car_lease", "car_leasing", "motor_car_lease", "company_car_lease", "car_contract_hire", "lease_of_car", "car_lease_rental"}
_CAR = {"car", "motor_car", "company_car", "passenger_car", "motor_vehicle", "vehicle", "company_vehicle", "vehicle_purchase",
        "vehicle_lease", "vehicle_leasing", "vehicle_hire", "car_hire", "car_rental", "vehicle_rental", "fleet", "fleet_vehicle"}
_NOT_A_CAR = {"van", "van_purchase", "van_lease", "van_hire", "commercial_vehicle", "lorry", "truck", "motorcycle"}
_BUSINESS_ENTERTAINMENT = {"client_entertainment", "customer_entertainment", "business_entertainment", "client_entertaining", "business_entertaining",
                           "client_hospitality", "customer_hospitality", "supplier_entertainment", "client_gift_and_entertainment"}
_ENTERTAINMENT = {"entertainment", "entertaining", "hospitality", "entertainment_expense", "entertainment_and_hospitality"}
_STAFF_ENTERTAINMENT = {"staff_entertainment", "employee_entertainment", "staff_entertaining", "staff_party", "staff_welfare"}
_CAPITAL_ASSETS = {"capital_asset", "fixed_asset", "asset_sale", "asset_disposal", "capital_asset_sale", "capital_asset_disposal",
                   "sale_of_capital_asset", "disposal_of_capital_asset", "fixed_asset_sale", "fixed_asset_disposal",
                   "sale_of_fixed_asset", "disposal_of_fixed_asset"}
_FREQUENCIES = {"weekly": "weekly", "week": "weekly", "monthly": "monthly", "month": "monthly", "calendar_monthly": "monthly",
                "annual": "annual", "annually": "annual", "yearly": "annual", "year": "annual"}
_BOXES = (
    ("box1", OUTPUT, True, ("box1_output_vat", "output_vat", "box1", "box_1")),
    ("box4", INPUT, True, ("box4_input_vat", "input_vat", "box4", "box_4")),
    ("box6", OUTPUT, False, ("box6_net_sales", "box6_total_sales", "net_sales", "box6", "box_6")),
    ("box7", INPUT, False, ("box7_net_purchases", "box7_total_purchases", "net_purchases", "box7", "box_7")),
)


def load_uk_rules() -> dict[str, Any]:
    return load_rules(_RULES_PATH)


def is_valid_uk_vat(value: str, *, verify_checksum: bool = True) -> bool:
    """Screen a UK VAT number: optional GB or XI prefix, 9 or 12 digits, or a GD or HA number.

    The check-digit formula comes from an Austrian government document. HMRC does
    not publish it. A pass does not prove that the number is registered.
    """
    match = _VAT_NUMBER_RE.fullmatch(re.sub(r"[\s.-]+", "", without_decimal(value).upper()))
    if not match:
        return False
    if match[2]:
        return int(match[3]) <= 499 if match[2] == "GD" else int(match[3]) >= 500
    if int(match[1]) == 0:
        return False
    return _check_gb_mod97(match[1]) if verify_checksum else True


@lru_cache(maxsize=1)
def _unused_ranges() -> tuple[tuple[tuple[int, int], ...], ...]:
    """Return the ranges of first seven digits that each variant of the formula does not use."""
    rule = load_uk_rules()["vat"]["number_format"][-1]
    return tuple(tuple((int(first), int(last)) for first, last in rule[name]) for name in ("ranges_not_used_plain", "ranges_not_used_with_offset"))


def _check_gb_mod97(nine_digits: str) -> bool:
    total = sum(int(ch) * w for ch, w in zip(nine_digits[:7], (8, 7, 6, 5, 4, 3, 2))) + int(nine_digits[7:9])
    start = int(nine_digits[:7])
    return any(value % 97 == 0 and not any(first <= start <= last for first, last in unused)
               for value, unused in zip((total, total + 55), _unused_ranges()))


def _is_overseas_number(number: str) -> bool:
    return re.fullmatch(r"[A-Z]{2}[A-Z0-9]{4,13}", number) is not None and number[:2] in _OVERSEAS_PREFIXES and any(ch.isdigit() for ch in number)


def _category(value: Any) -> str:
    """Treat 'Car Purchases' and 'car purchase' as the same category."""
    words = token(value).split("_")
    return "_".join(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in words)


def _treatment(row: Row) -> str:
    """Return the VAT treatment, '' when none is given, or 'unrecognised'."""
    label = first_supplied(row, *_TREATMENT_FIELDS)
    if is_blank_label(label):
        return ""
    words = token(label)
    if "reverse_charge" in words:
        return "reverse_charge"
    if words.startswith("zero_rated"):
        return "zero"
    return _TREATMENTS.get(words) or _TREATMENTS.get(_category(label), "unrecognised")


def _same_treatment(value: Any) -> str:
    """Give one word to labels that mean the same VAT treatment. Labels this check does not know keep their own text."""
    found = _treatment({"vat_treatment": value})
    return token(value) if found == "unrecognised" else found


_TEXTS: dict[str, Callable[[Any], Hashable]] = {
    **dict.fromkeys(_TREATMENT_FIELDS, _same_treatment), **dict.fromkeys(SIDE_FIELDS, lambda value: trade_side(value) or token(value)),
    **dict.fromkeys(("category", "expense_category"), _category)}
_INVOICE_FIELDS = ("invoice_id", "record_id", "doc_no")
_COLUMNS = {
    "vat_books": Columns((("net_amount", "taxable_value"), ("vat_amount", "tax_amount"), CLAIMED_FIELDS), ("period", "vat_period"), key=_INVOICE_FIELDS, registration=_REGISTRATION_FIELDS, texts=_TEXTS),
    "vat_return": Columns(tuple(names for _, _, _, names in _BOXES), ("period", "vat_period"),
                          others=("period_end", "tax_period_end", "filed_date", "submission_date", "paid_date", "payment_date", "vat_scheme", "accounting_scheme", "scheme"), registration=_REGISTRATION_FIELDS),
    "payroll_register": Columns(
        (("gross_pay",), ("niable_pay", "ni_pay"), ("paye_tax", "paye"), ("employee_nic", "ee_nic"), ("employer_nic", "er_nic")), _PERIOD_FIELDS, ("employee_id", "employee_number", "employee_name"),
        others=("pay_date", "tax_year", "period_start", "pay_period_start", "period_end", "pay_period_end", "hours_worked", "hours", "minimum_wage_pay", "basic_pay", "pay_frequency", "frequency",
                "ni_category", "ni_category_letter", "nic_category", "employer_pension", "employer_pension_contribution", "employee_pension", "employee_pension_contribution",
                "employment_allowance", "employment_allowance_claimed", "statutory_pay_recovered", "statutory_pay_recovery"), registration=_PAYE_FIELDS),
    "rti_remittances": Columns((("remitted_amount", "paid_amount", "amount"),), _PERIOD_FIELDS, others=(
        "payment_date", "paid_date", "date", "tax_year", "employment_allowance", "employment_allowance_claimed", "statutory_pay_recovered", "statutory_pay_recovery"), registration=_PAYE_FIELDS),
    "dormant_entities": Columns((("movement_amount", "amount"),), ("period", "date")),
    "revenue": Columns((("taxable_supplies", "net_amount", "amount"),), ("period", "month", "date", "invoice_date"), key=_INVOICE_FIELDS, registration=_REGISTRATION_FIELDS, texts=_TEXTS),
    "tax_summary": Columns((("taxable_total_profits", "taxable_profits", "taxable_profit", "taxable_income"), ("ct_provision", "tax_provision"))),
}


def _birthday(born: date, years: int) -> date:
    """Return the same day in a later year. 29 February becomes 1 March when the year has no such day."""
    year = born.year + years
    return date(year, 3, 1) if (born.month, born.day) == (2, 29) and year % 4 else date(year, born.month, born.day)


def _age_on(born: date, day: date) -> int:
    years = day.year - born.year
    return years if day >= _birthday(born, years) else years - 1


def _tax_year(day: date) -> int:
    return day.year if (day.month, day.day) >= (4, 6) else day.year - 1


def _total(values: Iterable[Decimal | None]) -> Decimal:
    return sum((value for value in values if value is not None), _ZERO)


class _Reader(RecordReader):
    """Also read dates of birth and the days a period covers."""

    def birth_date(self, row: Row) -> date | None:
        """Read a date of birth. Other dates reject years before 1990, which many workers were born in."""
        value = first_supplied(row, "date_of_birth", "dob")
        born = parse_optional_date(value, fmt=self.date_format, fallback_formats=self.fallback_formats if self.date_format == ISO_DATE else (ISO_DATE,))
        if value is not None and (born is None or not 1900 <= born.year <= 2100):
            self._unreadable("date_unreadable", "date_of_birth value(s) could not be read as a date, so checks that need them were not run"
                             " | Use YYYY-MM-DD, or pass the file's format with --date-format.", row, "date_of_birth", value)
            return None
        return born

    def period_span(self, row: Row, *fields: str) -> Span | None:
        """Return the first and last day of a month or calendar-quarter label."""
        label = self.period(row, *fields)
        last = period_last_day(label)
        if last is None:
            return None
        first = date(last.year, last.month, 1)
        return (add_months(first, -2) if "Q" in label else first), last


@dataclass
class _Pay:
    """One employee's pay for one earnings period. National Insurance and pension limits apply once to it."""

    company: str
    person: str
    period: str
    frequency: str
    rows: list[Row]
    span: Span | None

    @property
    def title(self) -> str:
        return f"employee '{self.person}'" + (f" of '{self.company}'" if self.company else "") + (f" for {self.period}" if self.period else "")


@dataclass
class _Audit:
    rules: dict[str, Any]
    currency: str
    tolerance: Decimal
    reader: _Reader
    findings: FindingsBuilder
    limits: Limitations
    entities: EntityIndex
    questioned: QuestionedVat
    same: SameRows
    repeats: RepeatedFiles
    obligations: list[dict[str, Any]] = field(default_factory=list)
    estimates: list[dict[str, Any]] = field(default_factory=list)
    # Signed change to recorded employer NI that a finding already carries an amount for.
    carried: dict[int, Decimal] = field(default_factory=dict)

    def gbp(self, value: Decimal) -> str:
        return ("-" if value < 0 else "") + "£" + fmt_report_amount(abs(value), self.currency, grouped=True)

    def company(self, row: Row) -> str:
        return self.entities.label(self.entities.key(row))

    def entity_field(self, label: str) -> dict[str, Any]:
        return {"entity": label} if label else {}

    def rule_over(self, rows: Sequence[Rule], span: Span | None, row: Row, topic: str) -> Rule | None:
        """Return the one rule in force for the whole span. A span that crosses a change gives no rule."""
        if span is None:
            if len(rows) == 1:
                self.limits.row("uk_rule_date_unknown", f"record(s) have no usable date, so the {topic} rule in force since {rows[0]['effective_from']} was assumed", row)
                return rows[0]
            self.limits.row("uk_rule_date_unknown", f"record(s) have no usable date, so the {topic} rule could not be chosen", row)
            return None
        first, last = rule_on(rows, span[0]), rule_on(rows, span[1])
        if first is not None and first is last:
            return first
        shown = str(span[0]) if span[0] == span[1] else f"{span[0]} to {span[1]}"
        if first is None or last is None:
            self.limits.row("uk_rule_date_outside_range", f"record(s) are dated outside the {topic} rules in this pack, so that check was not run", row, shown)
        else:
            self.limits.row("uk_rule_changes_within_period", f"record(s) have only a period in which the {topic} rule changed, so it could not be chosen | Add the exact date.", row, shown)
        return None

    # VAT book lines

    def vat(self, row: Row) -> Decimal | None:
        return self.reader.signed(row, self.reader.money(row, "vat_amount", "tax_amount"))

    def net(self, row: Row) -> Decimal | None:
        return self.reader.signed(row, self.reader.money(row, "net_amount", "taxable_value"))

    def claimed(self, row: Row) -> Decimal | None:
        return self.reader.claimed(row, "vat_amount", "tax_amount")

    def vat_span(self, row: Row) -> Span | None:
        """VAT follows the date of supply. Use the invoice date, then the period, when it is not recorded."""
        day = self.reader.day(row, "supply_date", "tax_point") or self.reader.day(row, "invoice_date", "issue_date")
        return (day, day) if day else self.reader.period_span(row, "period", "vat_period")

    def check_vat_books(self, rows: list[Row]) -> None:
        for row in self.same.copies(rows):
            self.limits.row("uk_vat_repeated_rows", "VAT book line(s) repeat another line. Each was tested once | Check whether the file was loaded twice.", row)
        books = self.same.current(rows)
        self.check_vat_numbers(books, rows)
        for row in books:
            invoice = str(first_supplied(row, "invoice_id", "record_id", "doc_no") or "?")
            net, vat, treatment = self.net(row), self.vat(row), _treatment(row)
            side_label = first_supplied(row, *SIDE_FIELDS)
            side = trade_side(side_label)
            if side is None:
                self.limits.row("uk_vat_side_unknown", "VAT line(s) do not say clearly whether they are a sale or a purchase, so the blocked VAT and return checks left them out"
                                " | Label each line 'sale' or 'purchase'.", row, side_label)
            # Each entry is one way to question the same VAT. Only the largest carries the amount.
            shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]] = []
            self.check_vat_rate(row, invoice, net, vat, treatment, side, shared)
            if side == INPUT:
                self.check_blocked_vat(row, invoice, net, vat, treatment, shared)
            self.questioned.settle(row, shared)

    def check_vat_numbers(self, books: list[Row], every_row: list[Row]) -> None:
        failed: dict[str, list[Row]] = defaultdict(list)
        passed: set[str] = set()
        for row in books:
            label = first_supplied(row, *_VAT_NUMBER_FIELDS)
            vat = self.vat(row)
            if is_blank_label(label):
                if trade_side(first_supplied(row, *SIDE_FIELDS)) == INPUT and vat and _treatment(row) != "reverse_charge":
                    self.limits.row("uk_supplier_vat_number_missing", "purchase line(s) show VAT but no supplier VAT number | Check that each invoice shows one before reclaiming the VAT.", row)
                continue
            if lost_digits(label):
                self.limits.row("uk_vat_number_damaged", "line(s) have a VAT number that a spreadsheet shortened, so its last digits are lost and it was not checked | Export the VAT number column as text and run this again.", row, label)
                continue
            number = re.sub(r"[\s.-]+", "", without_decimal(label).upper())
            country = first_supplied(row, "supplier_country", "country")
            if _is_overseas_number(number) or (not is_blank_label(country) and token(country) not in _UK_COUNTRIES):
                self.limits.row("uk_vat_number_overseas", "line(s) carry a VAT number that does not look like a UK one, so the UK format screen was not run", row, label)
            elif is_valid_uk_vat(number):
                passed.add(same_registration(label) or number)
            else:
                failed[same_registration(label) or number].append(row)
        cited: dict[str | None, list[Row]] = defaultdict(list)
        for row in every_row if failed else ():
            cited[same_registration(first_supplied(row, *_VAT_NUMBER_FIELDS))].append(row)
        for key, rows in failed.items():
            shown = without_decimal(first_supplied(rows[0], *_VAT_NUMBER_FIELDS))
            invoice = str(first_supplied(rows[0], "invoice_id", "record_id", "doc_no") or "?")
            others = f" and {len(rows) - 1} other line(s)" if len(rows) > 1 else ""
            self.findings.add(
                "uk_invalid_vat_number", "medium",
                f"UK VAT number '{shown}' on '{invoice}'{others} did not pass a format and check-digit screen. Ask the supplier to confirm it and look it up in HMRC's online checker."
                " The screen uses a formula from an Austrian government document, because HMRC does not publish one, so a failure is a prompt to check and not proof that the number is wrong.",
                [(row, f"vat_number={shown}") for row in cited[key] or rows], ["A typing error, a placeholder, or an overseas supplier."],
                vat_number=shown, invoice_id=invoice, evidence_basis="read_in_official_non_uk_document")
        if passed:
            self.limits.add(f"uk_vat_number_format_only: {len(passed)} VAT number(s) passed the format screen. That does not show that a number is registered or belongs to the supplier.")

    def rate(self, name: str, row: Row, span: Span | None) -> Decimal | None:
        rule = self.rule_over(self.rules["vat"]["rates"][name], span, row, "VAT rate")
        return Decimal(rule["rate_pct"]) if rule else None

    def expected_rates(self, row: Row, treatment: str) -> list[Decimal]:
        """Return every rate the stated treatment allows on that date. An empty list means the line cannot be tested."""
        span = self.vat_span(row)
        if treatment in {"zero", "exempt", "outside"}:
            return [_ZERO]
        names = [treatment]
        if treatment in {"", "unrecognised"}:
            names = ["standard", "reduced"]
        elif treatment == "electricity":
            place = token(first_supplied(row, "place_of_supply", "supply_region", "region"))
            names = ["electricity_northern_ireland"] if place in {"ni", "northern_ireland"} else ["electricity_great_britain"]
            if place not in {"ni", "northern_ireland", "gb", "great_britain", "england", "scotland", "wales"}:
                names = ["electricity_great_britain", "electricity_northern_ireland"]
                self.limits.row("uk_electricity_place_unknown", "electricity line(s) do not say whether the supply was in Great Britain or Northern Ireland, so either rate was accepted", row)
        if treatment in {"family_activities", "electricity"} and first_supplied(row, "supply_date", "tax_point") is None and first_supplied(row, "invoice_date", "issue_date") is not None:
            self.limits.row("uk_supply_date_assumed", "line(s) with a temporary VAT rate have no supply date, so the invoice date was used | The rate depends on the supply date.", row)
        rates: set[Decimal] = set()
        for name in names:
            rule = self.rule_over(self.rules["vat"]["rates"][name], span, row, "VAT rate")
            if rule is None:
                return []
            rates |= {Decimal(value) for value in (rule["rate_pct"], rule.get("also_accepted_rate_pct")) if value is not None}
            if "also_accepted_rate_pct" in rule and treatment == "electricity":
                self.limits.row("uk_electricity_rate_not_settled", "line(s) for electricity in Northern Ireland are dated when 0% was announced but not yet law, so 0% and 5% were both accepted"
                                " | Check VAT Notice 701/19 for the rate that applied on the supply date.", row, span[0] if span else None)
        return sorted(rates | ({_ZERO} if treatment in {"", "unrecognised"} else set()))

    def check_vat_rate(self, row: Row, invoice: str, net: Decimal | None, vat: Decimal | None, treatment: str, side: str | None,
                       shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]]) -> None:
        if net is None or vat is None or net == 0:
            self.limits.row("uk_vat_rate_not_checked", "line(s) lack a usable net or VAT amount, so the rate was not tested", row)
            return
        if treatment in {"reverse_charge", "mixed"}:
            self.limits.row("uk_vat_rate_special_treatment", "line(s) use the reverse charge, mixed rates or a margin scheme, so the rate was not tested", row, first_supplied(row, *_TREATMENT_FIELDS))
            return
        if treatment == "unrecognised":
            self.limits.row("uk_vat_treatment_not_recognised", "line(s) use a VAT treatment label this check does not know, so any UK rate was accepted", row, first_supplied(row, *_TREATMENT_FIELDS))
        elif not treatment:
            self.limits.row("uk_vat_treatment_unknown", "line(s) state no VAT treatment, so any UK rate was accepted and the right rate for the supply was not tested"
                            " | Mark each as standard, reduced, zero-rated, exempt or outside scope.", row)
        options = self.expected_rates(row, treatment)
        self.question_electricity_rate(row, net, vat, treatment)
        wanted = [quantize_money(net * option / _HUNDRED, self.currency) for option in options]
        if not options or any(abs(vat - amount) <= vat_allowance(net, vat, option) for amount, option in zip(wanted, options)):
            return
        if side == INPUT and self.vehicle_deal(row) == "lease" and any(abs(vat - amount / 2) <= vat_allowance(net, vat, option) for amount, option in zip(wanted, options)):
            return
        shown, known = quantize_money(vat / net * _HUNDRED, self.currency), len(options) == 1
        stated = f", recorded as '{str(first_supplied(row, *_TREATMENT_FIELDS)).strip()}'," if treatment else ""
        rates = " or ".join(f"{option}%" for option in options)
        if known:
            advice = f"At {rates} it would be {self.gbp(wanted[0])}, a difference of {self.gbp(abs(wanted[0] - vat))}. Check the treatment and the supply date, then correct the invoice or the entry."
        else:
            advice = f"That matches none of the possible rates ({rates}). No amount is given, because the VAT treatment is not certain. Confirm the treatment first."
        finding = self.findings.add(
            "uk_vat_rate_anomaly", "medium", f"Invoice '{invoice}'{stated} shows VAT of {self.gbp(vat)} on {self.gbp(net)}, or {shown}%. {advice}",
            [(row, f"net={net}, vat={vat}")], ["An invoice that mixes rates, a cash discount, or another charge in the VAT column."], invoice_id=invoice, rate_pct=str(shown))
        if known:
            shared.append((finding, abs(wanted[0] - vat), wanted[0] - vat, False))

    def question_electricity_rate(self, row: Row, net: Decimal, vat: Decimal, treatment: str) -> None:
        """Domestic electricity charged at 5% may qualify for the temporary zero rate."""
        words = f"_{_category(first_supplied(row, 'expense_category', 'category', 'description'))}_"
        if treatment not in {"reduced", "", "unrecognised"} or "_electricity_" not in words or abs(net * 5 / _HUNDRED - vat) > VAT_ROUNDING:
            return
        place = token(first_supplied(row, "place_of_supply", "supply_region", "region"))
        name = "electricity_northern_ireland" if place in {"ni", "northern_ireland"} else "electricity_great_britain"
        span = self.vat_span(row)
        rules = [rule_on(self.rules["vat"]["rates"][name], day) for day in span or ()]
        if any(rule and "0" in (rule["rate_pct"], rule.get("also_accepted_rate_pct")) for rule in rules):
            self.limits.row("uk_electricity_zero_rate_possible", "line(s) charge 5% VAT on electricity at a time when qualifying domestic electricity can be 0%"
                            " | Check whether the supply qualifies under VAT Notice 701/19. If it does, ask the supplier to correct the bill.", row, span[0] if span else None)

    def vehicle_deal(self, row: Row) -> str:
        """Return 'purchase' or 'lease' for a car, 'unclear' when the deal is not stated, or '' for anything else."""
        category = _category(first_supplied(row, "expense_category", "category"))
        if category in _CAR_PURCHASE or category in _CAR_LEASE:
            return "purchase" if category in _CAR_PURCHASE else "lease"
        if category not in _CAR:
            return ""
        kind, deal = _category(row.get("vehicle_type")), token(first_supplied(row, "acquisition", "purchase_or_lease"))
        if kind in _NOT_A_CAR:
            return ""
        if "car" not in f"{category}_{kind}".split("_"):
            return "unclear"
        return "purchase" if deal in {"purchase", "purchased", "buy", "bought"} else "lease" if deal in {"lease", "leased", "contract_hire"} else "unclear"

    def check_blocked_vat(self, row: Row, invoice: str, net: Decimal | None, vat: Decimal | None, treatment: str,
                          shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]]) -> None:
        claimed = self.claimed(row)
        if claimed is None or claimed <= 0:
            if claimed is None:
                self.limits.row("uk_blocked_vat_not_checked", "purchase line(s) have no usable VAT figure, so blocked VAT was not tested", row)
            return
        label = first_supplied(row, "expense_category", "category")
        category, deal = _category(label), self.vehicle_deal(row)
        guests = token(first_supplied(row, "entertained", "guest_type"))
        entertainment = category in _BUSINESS_ENTERTAINMENT | _ENTERTAINMENT
        if not deal and not entertainment:
            if category in _STAFF_ENTERTAINMENT and guests in {"directors_only", "directors", "director"}:
                entertainment = True
            elif category in _STAFF_ENTERTAINMENT | _NOT_A_CAR | _CAR:
                return
            else:
                if is_blank_label(label):
                    self.limits.row("uk_expense_category_unknown", "purchase line(s) have no expense category, so blocked VAT on cars and entertainment was not tested", row)
                else:
                    self.limits.row("uk_expense_category_not_tested", "purchase line(s) have a category this check does not link to cars or entertainment, so blocked VAT was not tested on them"
                                    " | Check whether any of them covers a car or hospitality.", row, label)
                return
        rule = self.rule_over(self.rules["vat"]["blocked_input_tax"], self.vat_span(row), row, "blocked input VAT")
        if rule is None:
            return
        separate = first_supplied(row, *CLAIMED_FIELDS) is not None
        base = "reclaimed" if separate else "recorded, and no separate reclaimed figure is given,"
        hint = "" if separate else " If it was not reclaimed, enter 0 in a vat_reclaimed column."
        if entertainment:
            if guests in {"staff", "employee", "employees"}:
                return
            if guests in {"overseas_customer", "overseas_customers"}:
                self.limits.row("uk_entertainment_overseas_customer", "line(s) cover entertaining overseas customers, which may be reclaimable. They were not tested", row)
                return
            confirmed = guests in {"directors_only", "directors", "director", "client", "clients", "customer", "customers", "supplier", "suppliers", "business_contact", "business_contacts", "uk_customer", "uk_customers"}
            if category in _ENTERTAINMENT and not confirmed:
                self.limits.row("uk_entertainment_guests_unknown", "entertainment line(s) do not say who was entertained, so blocked VAT was not tested"
                                " | Add 'entertained' as staff, client, directors_only or overseas_customer.", row, guests)
                return
            finding = self.findings.add(
                "uk_blocked_input_vat", "medium",
                f"VAT of {self.gbp(claimed)} is {base} on '{invoice}' under '{str(label).strip()}'. VAT on business entertainment normally cannot be reclaimed. Check who was entertained and whether this VAT is in Box 4.{hint}",
                [(row, f"category={category}, vat={claimed}")], ["The guests were staff or overseas customers, or the VAT was left out of the return."], invoice_id=invoice)
            shared.append((finding, claimed, -claimed, True))
            return
        if deal == "unclear":
            self.limits.row("uk_vehicle_input_vat_unknown", "vehicle line(s) do not say whether the vehicle is a car, or whether it was bought or leased, so blocked VAT was not tested"
                            " | Add vehicle_type (car or van) and acquisition (purchase or lease).", row, label)
            return
        use = token(row.get("vehicle_use"))
        if use in rule["car_exceptions"] or yes_no(first_supplied(row, "private_use_available", "personal_use_available")) is False:
            self.limits.row("uk_car_exception_stated", "car line(s) are marked as an exception or as having no private use, so no VAT was treated as blocked | Keep the evidence for that.", row, use)
            return
        blocked = claimed
        text = "VAT on buying a car normally cannot be reclaimed."
        if deal == "lease":
            charged = vat if vat is not None and vat > 0 else claimed
            if treatment == "standard" and net is not None and net > 0:
                rate = self.rate("standard", row, self.vat_span(row))
                charged = max(charged, quantize_money(net * rate / _HUNDRED, self.currency)) if rate is not None else charged
            blocked = claimed - charged * (_HUNDRED - Decimal(rule["car_lease_blocked_pct"])) / _HUNDRED
            if blocked <= VAT_ROUNDING:
                return
            blocked = quantize_money(blocked, self.currency)
            text = f"Half of the VAT on a car lease, here half of {self.gbp(charged)}, normally cannot be reclaimed. That leaves {self.gbp(blocked)} to question."
        finding = self.findings.add(
            "uk_blocked_input_vat", "medium", f"VAT of {self.gbp(claimed)} is {base} on '{invoice}' for a car {deal}. {text} Check how the car is used and what went into Box 4.{hint}",
            [(row, f"category={category}, vat={claimed}")],
            ["The car is used only for business with no private use, is a taxi, driving-school or hire car, is dealer stock, or was a short hire."], invoice_id=invoice)
        shared.append((finding, blocked, -blocked, True))

    # VAT returns

    def compare_vat_return(self, scope: Scope) -> None:
        whose = f" of '{scope.label}'" if scope.label else ""
        name = f"{scope.period} VAT return{whose}"
        if not scope.right:
            self.limits.add(f"uk_vat_return_missing: no return was supplied to match the {scope.period} VAT book lines{whose}, so they were not compared.")
            return
        if not scope.left:
            self.limits.add(f"uk_vat_books_missing: no VAT book lines match the {name}, so it was not compared. Check that both files use the same company, registration and period labels.")
            return
        returned = scope.right[0]
        if len(scope.right) > 1:
            if len({tuple(self.reader.money(row, *names) for _, _, _, names in _BOXES) for row in scope.right}) > 1:
                self.limits.add(f"uk_vat_return_repeated: there are {len(scope.right)} different versions of the {name}, so none was compared. Keep only the final one.")
                return
            self.limits.add(f"uk_vat_return_repeated: the {name} appears {len(scope.right)} times with the same figures. It was compared once.")
        self.repeats.check_scope(scope)
        scheme = token(first_supplied(returned, "vat_scheme", "accounting_scheme", "scheme"))
        if any(word in scheme for word in ("flat_rate", "cash", "margin")) or scheme == "frs":
            self.limits.add(f"uk_vat_return_scheme_not_compared: the {name} uses the '{scheme}' scheme, whose boxes do not follow invoice totals, so it was not compared with the books.")
            return
        missing = [box for box, _, _, names in _BOXES if self.reader.money(returned, *names) is None]
        if missing:
            self.limits.add(f"uk_vat_return_box_unknown: the {name} shows no usable figure for {', '.join(missing)}, so {'those boxes were' if len(missing) > 1 else 'that box was'} not compared.")
        for box, wanted, is_vat, names in _BOXES:
            figure = self.reader.money(returned, *names)
            if figure is not None:
                self.compare_box(scope, name, box, wanted, is_vat, figure)

    def placed(self, row: Row, box: str, wanted: str, is_vat: bool) -> tuple[str, Decimal | None]:
        """Say whether a line belongs in a box ('in'), may belong ('maybe') or does not ('out'), with its amount."""
        side, treatment = trade_side(first_supplied(row, *SIDE_FIELDS)), _treatment(row)
        amount = (self.claimed(row) if wanted == INPUT else self.vat(row)) if is_vat else self.net(row)
        if side is None:
            return "maybe", amount
        if side == INPUT and treatment == "reverse_charge" and box != "box7":
            # The customer accounts for this VAT in Box 1 and Box 4. Many books show the purchase with no VAT.
            net = self.net(row)
            if is_vat and not amount:
                amount = None if net is None else net * Decimal(self.rules["vat"]["rates"]["standard"][-1]["rate_pct"]) / _HUNDRED
            return ("in" if box == "box4" and self.claimed(row) else "maybe"), amount
        if side != wanted:
            return "out", None
        if box == "box7" and treatment == "outside":
            return "maybe", amount
        return "in", amount

    def compare_box(self, scope: Scope, name: str, box: str, wanted: str, is_vat: bool, figure: Decimal) -> None:
        placed = [(row, *self.placed(row, box, wanted, is_vat)) for row in scope.left]
        lines = [(row, amount) for row, where, amount in placed if where == "in"]
        maybe = [(row, amount) for row, where, amount in placed if where == "maybe"]
        kind = "VAT" if is_vat else "net"
        if any(amount is None for _, amount in (*lines, *maybe)):
            self.limits.add(f"uk_vat_books_incomplete: some {scope.period} book lines have no usable {kind} amount, so the {name} was not compared for {box}.")
            return
        booked, open_amount = _total(amount for _, amount in lines), _total(abs(amount) for _, amount in maybe if amount is not None)
        gap = figure - booked
        # Net value boxes are normally filed in whole pounds.
        whole_pounds = not is_vat and figure == figure.to_integral_value() and abs(gap) < 1
        if abs(gap) <= self.tolerance or whole_pounds:
            return
        settled = self.repeats.weigh(gap, [("VAT book", [(row, -amount) for row, amount in lines if amount is not None])], self.tolerance)
        self.repeats.ask("uk_vat_return_mismatch", settled, name)
        if settled.closed:
            return
        if ids := settled.ids:
            gap, lines, unique = settled.gap, [line for line in lines if id(line[0]) not in ids], self.same.current(row for row, _ in maybe)
            maybe = [line for line in maybe if any(line[0] is row for row in unique)]
            booked, open_amount = figure - gap, _total(abs(amount) for _, amount in maybe if amount is not None)
            if not is_vat and figure == figure.to_integral_value() and abs(gap) < 1:
                return
        left_out = self.questioned.left_out((row for row, _ in lines), -gap, self.tolerance, f"Box 4 on the {name}") if box == "box4" else None
        if left_out is not None:
            self.limits.add(f"uk_vat_return_leaves_out_questioned_vat: the {name} shows box4 {self.gbp(figure)} and the books show {self.gbp(booked)}. The difference of {self.gbp(-gap)} is the VAT questioned in the invoice findings,"
                            " so the return appears to leave it out. Confirm that this was intended.")
            return
        if abs(gap) <= open_amount + self.tolerance:
            self.limits.add(f"uk_vat_return_not_concluded: the {name} shows {box} {self.gbp(figure)} and the books show {self.gbp(booked)}, but {len(maybe)} book line(s) worth {self.gbp(open_amount)}"
                            " could belong there. They have no clear sale or purchase label, use the reverse charge or are outside the scope of VAT.")
            return
        remaining, note = abs(gap) - open_amount, settled.note
        if open_amount:
            note += f" Lines that may belong in this box could explain up to {self.gbp(open_amount)}, so only the rest is counted."
        if is_vat:
            already = min(remaining, abs(_total(change for row, _ in lines if (change := self.questioned.carried.get(id(row))) is not None and (change > 0) == (gap > 0))))
            if already:
                remaining -= already
                note += f" {self.gbp(already)} of this may be the same VAT already counted in the invoice findings, so it is not counted again."
        else:
            note += " This is a difference in net value, not in VAT owed, so no amount at risk is given."
        self.findings.add(
            "uk_vat_return_mismatch", "high" if is_vat else "medium",
            f"The {name} shows {box} as {self.gbp(figure)} and the books show {self.gbp(booked)}, a difference of {self.gbp(abs(gap))}.{note} Trace the difference line by line before correcting the return.",
            [(scope.right[0], f"{box}={figure}"), *((row, f"{box} {kind}={amount}") for row, amount in lines), *((row, f"may belong in {box}, {kind}={amount}") for row, amount in maybe)],
            ["Invoices posted late, blocked or partly recoverable VAT, a scheme adjustment, or a correction of an earlier return."],
            amount=remaining if is_vat and remaining > self.tolerance else None, period=scope.period, box=box, difference=fmt_report_amount(abs(gap), self.currency), **self.entity_field(scope.label))

    def check_return_dates(self, returns: list[Row]) -> None:
        for row in self.same.current(returns):
            end, scheme = self.reader.day(row, "period_end", "tax_period_end"), token(first_supplied(row, "vat_scheme", "accounting_scheme", "scheme"))
            if end is None:
                self.limits.row("uk_vat_due_date_not_calculated", "VAT return row(s) have no usable period end, so no due date is given", row)
                continue
            if end != month_end(end.year, end.month) or "annual" in scheme or "payments_on_account" in scheme:
                self.limits.row("uk_vat_due_date_special_period", "VAT return row(s) do not end at a month end, or use annual accounting or payments on account, so no due date is given"
                                " | Use the date in the VAT online account.", row, end)
                continue
            rule = self.rule_over(self.rules["vat"]["return_and_payment_due"], (end, end), row, "VAT return due date")
            if rule is None:
                continue
            due, company = add_months(end, rule["months_after_period_end"]) + timedelta(days=rule["extra_days"]), self.company(row)
            self.obligations.append({"obligation": "VAT return and payment", "entity": company or None, "registration": first_supplied(row, *_REGISTRATION_FIELDS), "period_end": str(end),
                                     "due_date": str(due), "basis": rule["citation"], "note": "The date does not move for weekends or bank holidays.", "citations": [make_citation(row, f"period_end={end}")]})
            whose = f" of '{company}'" if company else ""
            tests = [("uk_vat_return_filed_late", "filed", ("filed_date", "submission_date"), "The filing date shown may be for a correction.")]
            net_due = self.reader.money(row, "box5_net_vat", "net_vat_due", "box5", "box_5")
            if net_due is None or net_due > 0:
                tests.append(("uk_vat_payment_late", "paid", ("paid_date", "payment_date"), "HMRC had agreed time to pay, the return was a repayment, or the date shown is not the date the money reached HMRC."))
            for kind, verb, names, alternative in tests:
                done = self.reader.day(row, *names)
                if done is None:
                    self.limits.row(f"uk_vat_{verb}_date_unknown", f"VAT return row(s) do not show when they were {verb}, so lateness was not tested", row)
                elif done > due:
                    self.findings.add(kind, "medium", f"The VAT return{whose} for the period ended {end} was {verb} on {done}. It was due by {due}. Check HMRC's record of the date.",
                                      [(row, f"{names[0]}={done}")], [alternative], period=str(end), **self.entity_field(company))

    # VAT registration

    def check_registration(self, revenue: list[Row], files: dict[str, list[Row]]) -> None:
        keys = [self.entities.key(row) for row in revenue]
        named = {key for key in keys if key}
        by_entity: dict[str, list[Row]] = defaultdict(list)
        for row, key in zip(revenue, keys):
            if key is None and len(named) > 1:
                self.limits.row("uk_vat_registration_company_unknown", "revenue row(s) name no company while others name several, so they were left out", row)
            else:
                by_entity[key or next(iter(named), "")].append(row)
        for key, rows in sorted(by_entity.items()):
            evidence = registration_evidence(
                self.entities, key, revenue=rows, returns=files["vat_return"], books=files["vat_books"], others=[*files["tax_summary"], *files["payroll_register"], *files["rti_remittances"]],
                own_fields=_OWN_NUMBER_FIELDS, plain_fields=("vat_number", "uk_vat_number"), valid=is_valid_uk_vat, number_name="VAT number", sales_vat=self.vat)
            self.check_registration_of(self.entities.label(key) or "This business", rows, evidence)

    def counted_sales(self, row: Row) -> Decimal:
        """Return what a revenue row adds to taxable sales. Exempt sales add nothing."""
        amount = self.reader.signed(row, self.reader.money(row, *_COLUMNS["revenue"].amounts[0]))
        return _ZERO if amount is None or _treatment(row) in {"exempt", "outside"} else amount

    def check_registration_of(self, entity: str, rows: list[Row], registration: RegistrationEvidence) -> None:
        amounts: dict[str, dict[int, list[tuple[Row, Decimal]]]] = {name: defaultdict(list) for name in ("taxable", "unclear", "repeated")}
        months: set[int] = set()
        incomplete = False
        limits = self.limits
        repeats, changes = self.same.uncertain(rows, self.counted_sales, lambda row: (self.reader.month(row, *_COLUMNS["revenue"].period), _treatment(row)))
        for row in rows:
            when = self.reader.month(row, "period", "month", "date", "invoice_date")
            amount = self.reader.signed(row, self.reader.money(row, "taxable_supplies", "net_amount", "amount"))
            if when is None or amount is None:
                incomplete = True
                limits.row("uk_vat_registration_rows_skipped", f"'{entity}' revenue row(s) lack a readable month or an amount, so their sales were left out", row)
                continue
            month = when[0] * 12 + when[1] - 1
            months.add(month)
            labels = {_category(row.get(name)) for name in ("category", "supply_category", "revenue_category", "asset_type", "record_type")}
            if labels & _CAPITAL_ASSETS or yes_no(row.get("capital_asset")):
                limits.row("uk_vat_registration_capital_assets", f"'{entity}' sale(s) of capital assets were left out, because they do not count towards the VAT registration limit", row)
                continue
            treatment = _treatment(row)
            if treatment in {"exempt", "outside"}:
                continue
            group = "taxable" if treatment in _TAXABLE else "unclear"
            if id(row) in repeats:
                group = "repeated"
                limits.row("uk_vat_registration_repeated_rows", f"'{entity}' revenue row(s) repeat another row, or may be a second version of one, and were not added again | Check whether the file was loaded twice, with or without changes.", row)
            elif group == "unclear":
                limits.row("uk_vat_registration_treatment_unknown", f"'{entity}' revenue row(s) have no VAT treatment this check recognises, so they were not counted as taxable"
                           " | Mark each as standard, reduced, zero-rated, exempt or outside scope.", row, first_supplied(row, *_TREATMENT_FIELDS))
            amounts[group][month].append((row, amount))
        if not months:
            return

        def rule_at(month: int) -> Rule | None:
            return rule_on(self.rules["vat"]["registration"], month_end(month // 12, month % 12 + 1))

        def lines(last: int, *names: str) -> list[tuple[Row, Decimal]]:
            span = (rule_at(last) or {"lookback_months": 0})["lookback_months"]
            return [line for name in names for month, found in sorted(amounts[name].items()) if last - span < month <= last for line in found]

        def window(last: int, *names: str) -> Decimal:
            return _total(amount for _, amount in lines(last, *names))

        def crossing(*names: str) -> tuple[int, Rule] | None:
            """Return the first month in which these sales pass the limit, with the rule that sets it."""
            return next(((m, rule) for m in sorted(months) if (rule := rule_at(m)) and window(m, *names) > Decimal(rule["threshold_gbp"])), None)

        def label(month: int) -> str:
            return f"{month // 12}-{month % 12 + 1:02d}"

        uncovered = [label(month) for month in sorted(months) if rule_at(month) is None]
        if uncovered:
            limits.add(f"uk_vat_registration_month_not_covered: '{entity}' has revenue for {', '.join(uncovered[:6])}{' and others' if len(uncovered) > 6 else ''}, outside the VAT registration rules in this pack.")
        crossed, possible = crossing("taxable"), crossing("taxable", "unclear", "repeated")
        numbers, registered = registration.numbers, bool(registration.proof)
        dated = [(day, row) for row in registration.rows if (day := self.reader.day(row, "registration_date", "vat_registration_date", "effective_registration_date"))]
        if registered or dated:
            month_passed = crossed[0] if crossed else None
            self.check_registration_timing(entity, month_passed, dated, registration, [(row, f"counted={amount}") for row, amount in lines(crossed[0], "taxable")] if crossed else [])
        elif damaged := next((number for number in numbers if lost_digits(number)), None):
            passing = f" Taxable sales passed the {self.gbp(Decimal(crossed[1]['threshold_gbp']))} registration limit in the 12 months to {label(crossed[0])}." if crossed else ""
            limits.add(f"uk_vat_number_damaged: the VAT number of '{entity}' reads '{damaged}'. A spreadsheet shortened it, so its last digits are lost and it could not be checked.{passing}"
                       " Whether the business must register was not concluded. Export the VAT number column as text and run this again.")
        elif crossed is not None and registration.hints:
            month, rule = crossed
            self.findings.add(
                "uk_vat_registration_unclear", "medium",
                f"'{entity}' shows {self.gbp(window(month, 'taxable'))} of taxable sales in the 12 months to {label(month)}, above the {self.gbp(Decimal(rule['threshold_gbp']))} VAT registration limit."
                f" The files do not say clearly whether it is already registered: {registration.told(registration.hints)}. If it is, add its VAT number in an own_vat_number column of the revenue file and run this again."
                f" If it is not, it had to register by {month_end(month // 12, month % 12 + 1) + timedelta(days=rule['register_within_days'])}.",
                [*registration.hints, *((row, f"counted={amount}") for row, amount in lines(month, "taxable"))],
                ["The business is registered and its own VAT number is not in these files."], entity=entity, status="insufficient_evidence")
        elif crossed is not None:
            month, rule = crossed
            passed = month_end(month // 12, month % 12 + 1)
            deadline, starts = passed + timedelta(days=rule["register_within_days"]), passed + timedelta(days=1)
            starts = add_months(starts, 1)
            evidence = [(row, f"counted={amount}") for row, amount in lines(month, "taxable")]
            on_record = f"The VAT number on record ('{numbers[0]}') does not pass the format screen." if numbers else "No VAT number is on record in the files loaded."
            self.findings.add(
                "uk_vat_registration_required", "high",
                f"'{entity}' shows {self.gbp(window(month, 'taxable'))} of taxable sales in the 12 months to {label(month)}, above the {self.gbp(Decimal(rule['threshold_gbp']))} VAT registration limit. {on_record}"
                f" If the figures are right, it had to register by {deadline}, with effect from {starts}. Check the sales figures and the registration status first.", evidence,
                ["The business is registered but its VAT number is missing or mistyped here.", "Some sales are exempt, include VAT, repeat, or are sales of capital assets.",
                 "HMRC agreed an exception because the rise was temporary."], entity=entity)
            self.obligations.append({"obligation": "Register for VAT", "entity": entity, "period_end": str(passed), "due_date": str(deadline), "basis": rule["citation"],
                                     "note": f"If the figures are right. Registration would take effect on {starts}.", "citations": [make_citation(row, note) for row, note in evidence[-3:]]})
        elif possible is not None:
            month, rule = possible
            question, severity = registration_question(window(month, "unclear"), window(month, "repeated"), changes, self.gbp)
            self.findings.add(
                "uk_vat_registration_unclear", severity,
                f"'{entity}' may have passed the {self.gbp(Decimal(rule['threshold_gbp']))} VAT registration limit in the 12 months to {label(month)}. {question}",
                [(row, f"counted={amount}") for row, amount in lines(month, "taxable", "unclear", "repeated")],
                ["Some of these sales may be exempt, outside the scope of VAT or loaded twice."], entity=entity, status="insufficient_evidence")
        if crossed is None:
            latest = max(months)
            if incomplete or any(latest - offset not in months for offset in range(12)):
                limits.add(f"uk_vat_registration_history_incomplete: '{entity}' does not have 12 consecutive months with complete figures up to {label(latest)}, so staying under the limit is not proven.")
            if not registered and not dated and (current := rule_at(latest)):
                limits.add(f"uk_vat_registration_forecast: check whether '{entity}' expects taxable sales above {self.gbp(Decimal(current['threshold_gbp']))} in the next {current['forward_days']} days alone. That also requires registration.")

    def check_registration_timing(self, entity: str, crossed: int | None, dated: list[tuple[date, Row]], registration: RegistrationEvidence, evidence: list[tuple[Row, str]]) -> None:
        """A registered business may still owe VAT on sales made before it registered."""
        if crossed is None:
            return
        if not dated:
            shown = registration.told(registration.proof)
            wrong = "" if any(map(is_valid_uk_vat, registration.numbers)) or not registration.numbers else f" The VAT number on record ('{registration.numbers[0]}') does not pass the format screen, so check it."
            self.limits.add(f"uk_vat_registration_timing_not_checked: '{entity}' appears to be registered for VAT ({shown}).{wrong} Whether it registered in time was not checked. Add registration_date to test that.")
            return
        registered, source = min(dated, key=lambda item: item[0])
        passed = month_end(crossed // 12, crossed % 12 + 1)
        starts = add_months(passed + timedelta(days=1), 1)
        if registered > starts:
            self.findings.add(
                "uk_vat_registration_possibly_late", "medium",
                f"'{entity}' passed the VAT registration limit in the 12 months to {passed}, so registration should normally take effect by {starts}. Its registration is dated {registered}."
                " VAT may be owed on sales in between. Check the effective date on the VAT certificate.", [(source, f"registration_date={registered}"), *evidence],
                ["The date shown may be the approval date and not the effective date, or some sales are exempt."], entity=entity)

    # Corporation Tax

    def tax_figures(self, row: Row) -> tuple[Any, ...]:
        money = self.reader.money
        return (money(row, "taxable_total_profits", "taxable_profits", "taxable_profit", "taxable_income"), money(row, "ct_provision", "tax_provision"),
                money(row, "associated_companies", "number_of_associated_companies"), money(row, "exempt_distributions", "qualifying_distributions"),
                self.reader.day(row, "filed_date", "submission_date"), self.reader.day(row, "paid_date", "payment_date"),
                *(yes_no(row.get(name)) for name in ("close_investment_holding", "uk_resident", "ring_fence_profits")))

    def tax_key(self, row: Row) -> tuple[Any, ...] | None:
        dates = self.reader.day(row, "period_start", "accounting_period_start"), self.reader.day(row, "period_end", "accounting_period_end")
        company = self.entities.key(row)
        return (company, *dates) if company and any(dates) else None

    def check_corporation_tax(self, rows: list[Row]) -> None:
        for row in settle_versions(rows, self.tax_key, self.tax_figures, self.limits, "uk_corporation_tax",
                                   lambda row: f"the tax summary of '{self.company(row)}' for {self.reader.period(row, 'period_end', 'accounting_period_end') or 'one period'}", self.same.record):
            entity = self.company(row) or f"unnamed company in {row_reference(row)}"
            start, end = self.reader.day(row, "period_start", "accounting_period_start"), self.reader.day(row, "period_end", "accounting_period_end")
            if start is None or end is None:
                self.limits.add(f"uk_corporation_tax_period_unknown: '{entity}' needs a usable period start and period end. Without both, no tax was calculated.")
            elif start > end or end >= _birthday(start, 1):
                self.limits.add(f"uk_corporation_tax_period_invalid: '{entity}' has a period from {start} to {end}. A Corporation Tax period cannot be longer than 12 months or end before it starts, so nothing was calculated. Split a longer period.")
                continue
            count = self.reader.money(row, "associated_companies", "number_of_associated_companies")
            if count is not None and (count < 0 or count != count.to_integral_value() or count > 10000):
                self.limits.add(f"uk_associated_companies_unreadable: '{entity}' shows '{count}' associated companies, which is not a usable number.")
                count = None
            profits = self.reader.money(row, "taxable_total_profits", "taxable_profits", "taxable_profit", "taxable_income")
            if end is not None:
                self.corporation_tax_dates(row, entity, start, end, profits, count)
            if start is not None and end is not None:
                self.corporation_tax_estimate(row, entity, start, end, profits, count)

    def corporation_tax_dates(self, row: Row, entity: str, start: date | None, end: date, profits: Decimal | None, count: Decimal | None) -> None:
        rule = self.rule_over(self.rules["corporation_tax"]["payment_and_return"], (end, end), row, "Corporation Tax date")
        if rule is None:
            return
        paid_by, filed_by = add_months(end, rule["payment_months"]) + timedelta(days=rule["payment_extra_days"]), add_months(end, rule["return_months"])
        base = {"entity": entity, "period_start": str(start) if start else None, "period_end": str(end), "basis": rule["citation"], "citations": [make_citation(row, f"period_end={end}")]}
        days = (end - start).days + 1 if start else 365
        yearly = None if profits is None else profits * 365 / min(days, 365)
        shares = (count or _ZERO) + 1
        large = yearly is not None and yearly > Decimal(rule["large_profits_gbp"]) / shares
        if yearly is None or (count is None and yearly > 0):
            self.limits.add(f"uk_corporation_tax_size_not_confirmed: '{entity}' does not show both its taxable profits and its number of associated companies, so it is not certain that the ordinary payment date applies."
                            " Large companies pay by instalments.")
        note = "This company may be large. The date applies only if instalments do not." if large else "For a company that does not pay by instalments."
        self.obligations.append({**base, "obligation": "Corporation Tax payment", "due_date": str(paid_by), "note": note})
        self.obligations.append({**base, "obligation": "Company Tax Return", "due_date": str(filed_by)})
        if large and yearly is not None:
            if yearly > Decimal(rule["very_large_profits_gbp"]) / shares or start is None or end != _birthday(start, 1) - timedelta(days=1):
                self.limits.add(f"uk_corporation_tax_instalments_not_calculated: '{entity}' may have to pay by instalments, but its size or its short period needs dates this check does not work out.")
            else:
                first = add_months(start, rule["first_instalment_months"]) + timedelta(days=rule["first_instalment_extra_days"])
                last = add_months(end, rule["last_instalment_months_after_end"]) + timedelta(days=rule["last_instalment_extra_days"])
                for number, due in enumerate((first, add_months(first, rule["instalment_interval_months"]), add_months(first, 2 * rule["instalment_interval_months"]), last), start=1):
                    self.obligations.append({**base, "obligation": f"Corporation Tax instalment {number} of 4", "due_date": str(due),
                                             "note": "If the company is large. It is not if its tax is under £10,000, and often not in its first year above the limit."})
        for kind, verb, names, due in (("uk_corporation_tax_filed_late", "filed", ("filed_date", "submission_date"), filed_by), ("uk_corporation_tax_paid_late", "paid", ("paid_date", "payment_date"), paid_by)):
            done = self.reader.day(row, *names)
            if done is None:
                self.limits.row(f"uk_corporation_tax_{verb}_date_unknown", f"Corporation Tax row(s) do not show when the {'return was filed' if verb == 'filed' else 'tax was paid'}, so lateness was not tested", row)
            elif done > due:
                self.findings.add(kind, "medium", f"Corporation Tax for '{entity}', period ended {end}, was {verb} on {done}. It was due by {due}. Check HMRC's record of the date.",
                                  [(row, f"{names[0]}={done}")], ["The date shown may be for an amendment, or HMRC had agreed another date."], entity=entity, period=str(end))

    def corporation_tax(self, rule: Rule, profits: Decimal, augmented: Decimal, shares: Decimal, length: Fraction) -> Decimal:
        """Apply the small profits rate, marginal relief or the main rate."""
        if profits <= 0:
            return quantize_money(_ZERO, self.currency)
        lower, upper = (Fraction(rule[name]) * length / Fraction(shares) for name in ("lower_limit_gbp", "upper_limit_gbp"))
        taxable, total = Fraction(profits), Fraction(augmented)
        if total <= lower:
            return quantize_money(taxable * Fraction(rule["small_profits_rate_pct"]) / 100, self.currency)
        relief = Fraction(rule["marginal_relief_fraction"]) * max(upper - total, Fraction(0)) * taxable / total
        return quantize_money(taxable * Fraction(rule["main_rate_pct"]) / 100 - relief, self.currency)

    def corporation_tax_estimate(self, row: Row, entity: str, start: date, end: date, profits: Decimal | None, count: Decimal | None) -> None:
        if profits is None:
            accounting = first_supplied(row, "net_profit", "profit_before_tax") is not None
            self.limits.add(f"uk_corporation_tax_profit_unknown: '{entity}' shows no taxable profits, so no tax was calculated."
                            + (" An accounting profit is shown, but it is not the same as taxable profit." if accounting else ""))
            return
        rows = self.rules["corporation_tax"]["rates"]
        rule = rule_on(rows, start)
        if rule is None or rule is not rule_on(rows, end):
            self.limits.add(f"uk_corporation_tax_period_not_covered: '{entity}' has a period from {start} to {end}, which is not wholly inside the rates in this pack ({rows[0]['effective_from']} to {rows[-1]['effective_to']}). It would need to be split, so no tax was calculated.")
            return
        special = [text for text, applies in (("a close investment-holding company", yes_no(row.get("close_investment_holding"))), ("not UK resident", yes_no(row.get("uk_resident")) is False),
                                              ("having ring fence profits", yes_no(row.get("ring_fence_profits")))) if applies]
        if special:
            self.limits.add(f"uk_corporation_tax_special_company: '{entity}' is marked as {' and '.join(special)}, so no tax was calculated.")
            return
        extra = self.reader.money(row, "exempt_distributions", "qualifying_distributions")
        if extra is not None and extra < 0:
            self.limits.add(f"uk_exempt_distributions_unreadable: '{entity}' shows negative exempt distributions, so the figure was treated as unknown.")
            extra = None
        days = (end - start).days + 1
        length = Fraction(1) if end == _birthday(start, 1) - timedelta(days=1) else Fraction(min(days, 365), 365)
        # With an input missing, the tax lies between the most relief it could get and the full main rate.
        lowest = self.corporation_tax(rule, profits, profits + (extra or _ZERO), (count or _ZERO) + 1, length)
        highest = lowest if count is not None and extra is not None else quantize_money(max(profits, _ZERO) * Decimal(rule["main_rate_pct"]) / _HUNDRED, self.currency)
        unknown = [text for text, value in (("the number of associated companies", count), ("exempt distributions received", extra)) if value is None]
        exact = lowest == highest
        shown = self.gbp(lowest) if exact else f"between {self.gbp(lowest)} and {self.gbp(highest)}"
        self.estimates.append({"estimate": "Corporation Tax", "entity": entity, "period_start": str(start), "period_end": str(end), "lowest": fmt_report_amount(lowest, self.currency),
                               "highest": fmt_report_amount(highest, self.currency), "not_supplied": unknown, "basis": rule["citation"], "citations": [make_citation(row, f"taxable_profits={profits}")]})
        if not exact:
            self.limits.add(f"uk_corporation_tax_range: '{entity}' does not show {' or '.join(unknown)}. Its tax is {shown}. Supply {'them' if len(unknown) > 1 else 'that figure'} to narrow it.")
        self.limits.add(f"uk_corporation_tax_conditions_not_tested: for '{entity}', confirm that the profit figure is after tax adjustments and losses, and that it is a UK resident company that is not a close investment-holding company.")
        provision = self.reader.money(row, "ct_provision", "tax_provision")
        if provision is None:
            self.limits.add(f"uk_corporation_tax_provision_unknown: '{entity}' shows no tax provision. The estimated tax is {shown}.")
            return
        if negative_provision(self.findings, self.limits, row, kind="uk_corporation_tax_provision_gap", entity=entity, provision=provision, lowest=lowest, highest=highest,
                              tolerance=self.tolerance, show=self.gbp, period=str(end)):
            return
        gap = lowest - provision if provision < lowest else provision - highest
        if gap > self.tolerance:
            self.findings.add(
                "uk_corporation_tax_provision_gap", "medium",
                f"'{entity}' shows taxable profits of {self.gbp(profits)} for {start} to {end}. The estimated Corporation Tax is {shown}, against {self.gbp(provision)} recorded."
                f" That is at least {self.gbp(gap)} {'less' if provision < lowest else 'more'} than the estimate. Check the tax computation before changing the accounts.",
                [(row, f"taxable_profits={profits}, provision={provision}")], ["Reliefs, credits, deferred tax or prior-year adjustments, or a profit figure that is not the final taxable profit."],
                entity=entity, period=str(end), amount=gap)
        elif not exact:
            self.limits.add(f"uk_corporation_tax_provision_not_concluded: the provision of {self.gbp(provision)} for '{entity}' is inside that range, so it is neither confirmed nor questioned.")

    # PAYE and National Insurance

    def offset(self, scope: Scope, what: str, *names: str) -> tuple[list[Decimal], list[tuple[Row, str]]]:
        """Return the possible totals of an amount set off against PAYE. No totals means that it was not supplied."""
        rows = [row for row in (*scope.left, *scope.right) if first_supplied(row, *names) is not None]
        found = [(row, self.reader.money(row, *names)) for row in rows]
        if not found or any(value is None for _, value in found):
            return [], []
        # A file loaded twice repeats these amounts too, so the total without them is also possible.
        unique = {id(row) for row in self.same.current(rows)}
        used = [(row, abs(value)) for row, value in found if value and id(row) in unique]
        values = {value for _, value in used}
        totals = {_total(value for _, value in used), _total(abs(value) for _, value in found if value)}
        if len(used) > 1 and len(values) == 1:
            self.limits.add(f"uk_paye_offset_repeated: the same {what} appears on {len(used)} rows for {scope.period}. It may be one amount copied, so both readings were allowed. Show it on one row only.")
            totals |= values
        return sorted(totals), [(row, f"{what}={value}") for row, value in used]

    def scope_tax_year(self, scope: Scope) -> int | None:
        years: set[int | None] = set()
        for row in (*scope.left, *scope.right):
            if match := re.match(r"\s*(20[0-9]{2})\s*[-/]", str(row.get("tax_year") or "")):
                years.add(int(match[1]))
            elif day := self.reader.day(row, "pay_date"):
                years.add(_tax_year(day))
            elif span := self.reader.period_span(row, *_PERIOD_FIELDS):
                years.add(_tax_year(span[0]) if _tax_year(span[0]) == _tax_year(span[1]) else None)
        years.discard(None)
        return next(iter(years)) if len(years) == 1 else None

    def allowance(self, year: int | None) -> Decimal | None:
        rule = rule_on(self.rules["payroll"]["employment_allowance"], date(year, 4, 6)) if year else None
        return Decimal(rule["annual_gbp"]) if rule else None

    def compare_paye(self, scope: Scope) -> tuple[int | None, Decimal, list[tuple[Row, str]]]:
        """Compare payroll with payments. Return the tax year, the Employment Allowance used and its rows."""
        whose = f" for '{scope.label}'" if scope.label else ""
        allowances, allowance_rows = self.offset(scope, "Employment Allowance", "employment_allowance", "employment_allowance_claimed")
        recoveries, recovery_rows = self.offset(scope, "recovered statutory pay", "statutory_pay_recovered", "statutory_pay_recovery")
        year = self.scope_tax_year(scope)
        used = (year, min(allowances, default=_ZERO), allowance_rows)
        parts = {name: [(row, self.reader.money(row, *names)) for row in scope.left]
                 for name, names in (("PAYE tax", ("paye_tax", "paye")), ("employee NI", ("employee_nic", "ee_nic")), ("employer NI", ("employer_nic", "er_nic")))}
        payments = [(row, self.reader.money(row, "remitted_amount", "paid_amount", "amount")) for row in scope.right]
        if not scope.left or not scope.right:
            total = _total(amount for _, amount in (payments if scope.right else [line for lines in parts.values() for line in lines]))
            text = f"payments of {self.gbp(total)} but no payroll rows" if scope.right else f"payroll with {self.gbp(total)} of recorded PAYE and National Insurance but no payment rows"
            self.limits.add(f"uk_paye_period_missing: {scope.period}{whose} has {text}, so it was not compared. Load the other file for that period, or confirm that nothing was due or paid."
                            " Quarterly payers need the same quarter label in both files.")
            return used
        gaps = [name for name, lines in parts.items() if any(amount is None for _, amount in lines)]
        if any(amount is None for _, amount in payments):
            gaps.append("payment")
        if gaps:
            self.limits.add(f"uk_paye_amount_unknown: some {scope.period} rows{whose} have no usable {', '.join(gaps)} amount, so payroll was not compared with payments.")
            return used
        owed_on: dict[int, Decimal] = defaultdict(lambda: _ZERO)
        for lines in parts.values():
            for row, amount in lines:
                owed_on[id(row)] += amount or _ZERO
        sides = [("payroll", [(row, owed_on[id(row)]) for row in scope.left]), ("payment", [(row, -(amount or _ZERO)) for row, amount in payments])]
        gross = _total(amount for _, lines in sides for _, amount in lines)
        readings = [(a, s, gross - a - s) for a in allowances or [_ZERO] for s in recoveries or [_ZERO]]
        if any(abs(gap) <= self.tolerance for _, _, gap in readings):
            return used
        self.repeats.check_scope(scope)
        # Take the reading of the set-off amounts and repeated rows that leaves the smallest difference.
        taken, recovered, settled = min(((a, s, self.repeats.weigh(gap, sides, self.tolerance)) for a, s, gap in readings), key=lambda item: (not item[2].closed, abs(item[2].gap)))
        self.repeats.ask("uk_paye_rti_mismatch", settled, f"PAYE for {scope.period}{whose}")
        missing = [what for what, values in (("Employment Allowance claimed", allowances), ("statutory pay recovered", recoveries)) if not values]
        if missing:
            self.limits.add(f"uk_paye_offsets_unknown: {scope.period}{whose} does not show {' or '.join(missing)}. Either can lower the amount due. Enter 0 if there was none.")
        if settled.closed:
            return used
        gap, ids = settled.gap, settled.ids
        parts = {name: [line for line in lines if id(line[0]) not in ids] for name, lines in parts.items()}
        payments = [line for line in payments if id(line[0]) not in ids]
        employer = _total(amount for _, amount in parts["employer NI"])
        due, paid = _total(amount for lines in parts.values() for _, amount in lines), _total(amount for _, amount in payments)
        setoff = "".join(f", less {self.gbp(value)} of {what}" for what, value in (("Employment Allowance", taken), ("recovered statutory pay", recovered)) if value)
        text = (f"PAYE and National Insurance for {scope.period}{whose}: payroll shows {self.gbp(due)}{setoff}, and {self.gbp(paid)} was paid to HMRC,"
                f" so {self.gbp(abs(gap))} {'more' if gap < 0 else 'less'} was paid than payroll shows.{settled.note}")
        evidence = [*((row, f"{name}={amount}") for name, lines in parts.items() for row, amount in lines), *allowance_rows, *recovery_rows, *((row, f"paid={amount}") for row, amount in payments)]
        remaining, fields = abs(gap), {"period": scope.period, **self.entity_field(scope.label)}
        alternatives = ["Employment Allowance, recovered statutory pay, a payment for another month, student loans, the apprenticeship levy or Construction Industry Scheme amounts."]
        if gap > 0 and not allowances and employer > 0:
            most = min(employer, self.allowance(year) or employer)
            if gap <= most + self.tolerance:
                self.findings.add("uk_paye_rti_mismatch", "medium", f"{text} Employment Allowance alone could explain this, and the files do not say whether it was claimed. Check the claim before treating anything as unpaid.",
                                  evidence, alternatives, status="insufficient_evidence", difference=fmt_report_amount(gap, self.currency), **fields)
                return used
            remaining -= most
            text += f" Employment Allowance is not shown and could explain up to {self.gbp(most)}, so only the rest is counted."
        if gap > 0 and not recoveries:
            text += " Recovered statutory pay is not shown and could also lower the amount due."
        # A correction to recorded employer NI may be the same money as an overpayment, or as part of an underpayment.
        already = min(remaining, abs(_total(change for row in scope.left if (change := self.carried.get(id(row))) is not None and (change > 0) == (gap < 0))))
        if already:
            remaining -= already
            text += f" {self.gbp(already)} may be the employer National Insurance difference already counted for single employees, so it is not counted again."
        self.findings.add("uk_paye_rti_mismatch", "high", f"{text} Check the HMRC account for that month before paying or reclaiming anything.", evidence, alternatives,
                          amount=remaining if remaining > self.tolerance else None, difference=fmt_report_amount(abs(gap), self.currency), **fields)
        return used

    def check_paye(self, payroll: list[Row], payments: list[Row]) -> None:
        by_year: dict[tuple[str | None, int], list[tuple[Decimal, list[tuple[Row, str]]]]] = defaultdict(list)
        labels: dict[str | None, str] = {}
        for scope in pair_scopes(payroll, payments, entities=self.entities, reader=self.reader, topic="PAYE", period_fields=_PERIOD_FIELDS, registration_fields=_PAYE_FIELDS):
            year, used, rows = self.compare_paye(scope)
            labels[scope.entity] = scope.label
            if used and year is None:
                self.limits.add(f"uk_employment_allowance_year_unknown: the tax year of the Employment Allowance in {scope.period} is not clear, so it was not tested against the yearly limit. Add tax_year or pay_date.")
            elif used and year is not None:
                by_year[(scope.entity, year)].append((used, rows))
        for (entity, year), items in sorted(by_year.items(), key=lambda item: (item[0][0] or "", item[0][1])):
            limit, total = self.allowance(year), _total(amount for amount, _ in items)
            if limit is None:
                self.limits.add(f"uk_employment_allowance_year_not_covered: Employment Allowance for {year}-{(year + 1) % 100:02d} is outside the rules in this pack.")
            elif total > limit:
                whose = f"'{labels[entity]}'" if labels[entity] else "The employer"
                self.findings.add(
                    "uk_employment_allowance_over_limit", "medium",
                    f"{whose} used {self.gbp(total)} of Employment Allowance in {year}-{(year + 1) % 100:02d}. The most an employer can use in that tax year is {self.gbp(limit)}. Check the claim in the payroll software.",
                    [pair for _, rows in items for pair in rows], ["Some of it may belong to another tax year, or one amount was entered twice."], amount=total - limit, period=f"{year}-{(year + 1) % 100:02d}", **self.entity_field(labels[entity]))

    # Pay for each employee

    def pay_periods(self, payroll: list[Row]) -> list[_Pay]:
        """Group payroll rows by company, employer reference, employee and earnings period, so that yearly, monthly and weekly limits apply once."""
        groups: dict[tuple[Any, ...], list[Row]] = defaultdict(list)
        for row in self.same.copies(payroll):
            self.limits.row("uk_payroll_repeated_rows", "payroll row(s) repeat another row and were left out of the pay checks for each employee | Check whether the file was loaded twice.", row)
        payroll = self.same.current(payroll)
        named = {key for row in payroll if (key := self.entities.key(row))}
        for row in payroll:
            person = same_id(first_supplied(row, "employee_id", "employee_number", "employee_name"))
            if not person:
                self.limits.row("uk_employee_unknown", "payroll row(s) name no employee, so employer National Insurance, minimum wage and pension were not tested on them", row)
                continue
            company = self.entities.key(row)
            if company is None and len(named) > 1:
                self.limits.row("uk_payroll_company_unknown", "payroll row(s) name no company while others name several, so pay for each employee was not tested on them", row)
                continue
            frequency = _FREQUENCIES.get(token(first_supplied(row, "pay_frequency", "frequency")), "")
            paid, label = self.reader.day(row, "pay_date"), self.reader.period(row, *_PERIOD_FIELDS)
            slot: Any = label
            if frequency == "monthly" and not parse_month(label) and paid:
                slot = add_months(paid.replace(day=1), -1 if paid.day < 6 else 0)
            elif frequency == "annual" and paid:
                slot = _tax_year(paid)
            elif frequency == "weekly" and paid:
                slot = (_tax_year(paid), (paid - date(_tax_year(paid), 4, 6)).days // 7)
            elif frequency == "weekly":
                slot = (label, str(first_supplied(row, "period_start", "pay_period_start") or id(row)))
            elif not frequency and paid:
                slot = paid
            groups[(company or next(iter(named), ""), token(first_supplied(row, *_PAYE_FIELDS)), person, frequency, slot)].append(row)
        found = []
        for rows in groups.values():
            days = [day for row in rows if (day := self.reader.day(row, "pay_date"))]
            spans = [(min(days), max(days))] if len(days) == len(rows) else [span for row in rows if (span := self.reader.period_span(row, *_PERIOD_FIELDS))]
            span = (min(first for first, _ in spans), max(last for _, last in spans)) if spans else None
            frequency = _FREQUENCIES.get(token(first_supplied(rows[0], "pay_frequency", "frequency")), "")
            label = self.reader.period(rows[0], *_PERIOD_FIELDS)
            if days and (not label or frequency != "monthly"):
                label = f"pay date {days[0]}"
            found.append(_Pay(self.company(rows[0]) or (self.entities.label(next(iter(named))) if len(named) == 1 else ""),
                              str(first_supplied(rows[0], "employee_id", "employee_number", "employee_name")).strip(), label, frequency, rows, span))
        return found

    def add_up(self, rows: list[Row], *names: str) -> Decimal | None:
        """Add one column. Any missing figure makes the total unknown."""
        values = [self.reader.money(row, *names) for row in rows]
        return None if None in values else _total(values)

    def usable_frequency(self, pay: _Pay, topic: str) -> bool:
        row = pay.rows[0]
        if not pay.frequency:
            self.limits.row(f"uk_{topic}_frequency_unknown", "payroll row(s) do not state a weekly, monthly or annual pay frequency, so this was not tested", row, first_supplied(row, "pay_frequency", "frequency"))
        elif pay.frequency == "weekly" and any(self.reader.day(item, "pay_date") is None for item in pay.rows):
            self.limits.row(f"uk_{topic}_pay_date_unknown", "weekly payroll row(s) have no usable pay date, so weeks could not be told apart and this was not tested", row)
        else:
            return True
        return False

    def ni_expected(self, earned: Decimal, rule: Rule, threshold: Decimal) -> Decimal:
        return quantize_money(max(earned - threshold, _ZERO) * Decimal(rule["rate_pct"]) / _HUNDRED, self.currency)

    def split_paydays(self, pay: _Pay, rule: Rule, threshold: Decimal) -> tuple[list[_Pay], list[_Pay]]:
        """Split pay by payday into those whose employer National Insurance is right and wrong when each gets its own monthly threshold."""
        by_day: dict[date | None, list[Row]] = defaultdict(list)
        for row in pay.rows:
            by_day[self.reader.day(row, "pay_date")].append(row)
        right: list[_Pay] = []
        wrong: list[_Pay] = []
        for day, rows in by_day.items():
            earned, recorded = self.add_up(rows, "niable_pay", "ni_pay", "gross_pay"), self.add_up(rows, "employer_nic", "er_nic")
            passed = earned is not None and recorded is not None and abs(self.ni_expected(earned, rule, threshold) - recorded) <= self.tolerance
            (right if passed else wrong).append(replace(pay, rows=rows, period=f"pay date {day}"))
        return right, wrong

    def regular_pay(self, paydays: Sequence[_Pay]) -> bool:
        """Say whether every payday looks like ordinary pay: each is at least four fifths of the largest."""
        earned = [self.add_up(part.rows, "niable_pay", "ni_pay", "gross_pay") or _ZERO for part in paydays]
        return min(earned) >= max(earned) * Decimal("0.8")

    def question_paydays(self, pay: _Pay, letter: str, rule: Rule, threshold: Decimal, paydays: Sequence[_Pay]) -> None:
        """Show both readings of several paydays in one tax month. The records do not say which applies, so no single amount is given."""
        parts = sorted(((self.reader.day(part.rows[0], "pay_date"), self.add_up(part.rows, "niable_pay", "ni_pay", "gross_pay") or _ZERO) for part in paydays), key=lambda item: str(item[0]))
        recorded = self.add_up(pay.rows, "employer_nic", "er_nic") or _ZERO

        def reading(expected: Decimal) -> str:
            gap = expected - recorded
            return f"the estimate is {self.gbp(expected)}, " + ("which agrees with the records" if abs(gap) <= self.tolerance else f"so {self.gbp(abs(gap))} too {'little' if gap > 0 else 'much'} is recorded")

        together = self.ni_expected(_total(amount for _, amount in parts), rule, threshold)
        apart = _total(self.ni_expected(amount, rule, threshold) for _, amount in parts)
        self.findings.add(
            "uk_employer_ni_mismatch", "medium",
            f"Employee '{pay.person}'{f' of {pay.company!r}' if pay.company else ''} was paid {' and '.join(f'{self.gbp(amount)} on {day}' for day, amount in parts)}, in one tax month."
            f" Employer National Insurance is recorded as {self.gbp(recorded)} in total, at {rule['rate_pct']}% above {self.gbp(threshold)} in category {letter}."
            f" If one is an extra payment, such as a bonus, they are added together: {reading(together)}. If one is the normal pay of another month whose payday moved, each is tested alone: {reading(apart)}."
            " Which applies? Put the month each payment is for in the period column and run this again.",
            [(item, f"pay={first_supplied(item, 'niable_pay', 'ni_pay', 'gross_pay')}, employer_nic={first_supplied(item, 'employer_nic', 'er_nic')}") for item in pay.rows],
            ["Salary sacrifice, benefits or expenses that change the pay subject to National Insurance, a director, or an earlier correction."],
            status="insufficient_evidence", employee_id=pay.person, period=pay.period, **self.entity_field(pay.company))

    def check_employer_ni(self, periods: list[_Pay]) -> None:
        totals: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
        for pay in periods:
            row = pay.rows[0]
            labels = {str(first_supplied(item, "ni_category", "ni_category_letter", "nic_category") or "").strip().upper() for item in pay.rows}
            if labels == {""}:
                self.limits.row("uk_employer_ni_category_unknown", "payroll row(s) show no National Insurance category letter, so employer National Insurance was not tested", row)
                continue
            if not self.usable_frequency(pay, "employer_ni"):
                continue
            directors = [yes_no(first_supplied(item, "director", "is_director")) for item in pay.rows]
            if True in directors:
                self.limits.row("uk_employer_ni_director", "payroll row(s) are for a director, whose National Insurance is worked out over the year, so it was not tested", row)
                continue
            rule = self.rule_over(self.rules["payroll"]["employer_national_insurance"], pay.span, row, "employer National Insurance")
            if rule is None:
                continue
            letter = next(iter(labels)) if len(labels) == 1 else ""
            if letter not in rule["full_rate_categories"] + rule["relief_categories"]:
                self.limits.row("uk_employer_ni_category_not_tested", "payroll row(s) use a category letter, or a mix of letters, that this check does not calculate", row, ", ".join(sorted(labels)))
                continue
            earned = self.add_up(pay.rows, "niable_pay", "ni_pay", "gross_pay")
            if earned is None:
                self.limits.row("uk_employer_ni_pay_unknown", "payroll row(s) have no usable gross pay, so employer National Insurance was not tested", row)
                continue
            if False not in directors:
                self.limits.row("uk_employer_ni_director_unknown", "payroll row(s) do not say whether the employee is a director. They were tested as if not", row)
            threshold = Decimal(rule["relief_threshold_gbp" if letter in rule["relief_categories"] else "secondary_threshold_gbp"][pay.frequency])
            expected = self.ni_expected(earned, rule, threshold)
            recorded = self.add_up(pay.rows, "employer_nic", "er_nic")
            paydays = sorted({day for item in pay.rows if (day := self.reader.day(item, "pay_date"))})
            joined = pay.frequency == "monthly" and len(paydays) > 1 and not self.reader.period(row, *_PERIOD_FIELDS)
            company_period = (pay.company, self.reader.period(row, *_PERIOD_FIELDS) or pay.period)
            right, wrong = self.split_paydays(pay, rule, threshold) if joined and recorded is not None and abs(expected - recorded) > self.tolerance else ([], [])
            if (right or wrong) and not (right and self.regular_pay([*right, *wrong])):
                self.question_paydays(pay, letter, rule, threshold, [*right, *wrong])
                self.limits.row("uk_two_paydays_in_tax_month", "employee(s) have two or more paydays in one tax month with no period. The estimate total adds those payments together"
                                " | Put the month each payment is for in the period column.", row, " and ".join(str(day) for day in paydays))
                totals[company_period].append(expected)
                continue
            if right:
                for part in (*right, *wrong):
                    totals[company_period].append(self.ni_expected(self.add_up(part.rows, "niable_pay", "ni_pay", "gross_pay") or _ZERO, rule, threshold))
                for part in wrong:
                    self.report_employer_ni(part, letter, rule, threshold, " The other payday in that tax month is right by itself, so each payday was tested separately.")
            if right and not wrong:
                self.limits.row("uk_two_paydays_in_tax_month", "employee(s) have two paydays in one tax month, and the employer National Insurance on each is right by itself, so it was not questioned"
                                " | HMRC has rules for a payday that moves. Put the month each payment is for in the period column.", row, " and ".join(str(day) for day in paydays))
            if right:
                continue
            totals[company_period].append(expected)
            if recorded is None:
                self.limits.row("uk_employer_ni_not_recorded", "payroll row(s) show no employer National Insurance, so the estimate could not be compared", row)
            else:
                self.report_employer_ni(pay, letter, rule, threshold, "")
        for (company, period), values in totals.items():
            self.estimates.append({"estimate": "Employer National Insurance before Employment Allowance", "entity": company or None, "period": period, "pay_periods_included": len(values),
                                   "amount": fmt_report_amount(_total(values), self.currency)})

    def report_employer_ni(self, pay: _Pay, letter: str, rule: Rule, threshold: Decimal, note: str) -> None:
        earned, recorded = self.add_up(pay.rows, "niable_pay", "ni_pay", "gross_pay"), self.add_up(pay.rows, "employer_nic", "er_nic")
        if earned is None or recorded is None:
            return
        expected = self.ni_expected(earned, rule, threshold)
        if abs(expected - recorded) <= self.tolerance:
            return
        self.carried[id(pay.rows[0])] = expected - recorded
        self.findings.add(
            "uk_employer_ni_mismatch", "medium",
            f"Employer National Insurance for {pay.title} is recorded as {self.gbp(recorded)}. On {self.gbp(earned)} of {pay.frequency} pay in category {letter} the estimate is {self.gbp(expected)}: {rule['rate_pct']}% above {self.gbp(threshold)}.{note}"
            " Check the category letter, the pay date and the payroll settings.",
            [(item, f"pay={first_supplied(item, 'niable_pay', 'ni_pay', 'gross_pay')}, employer_nic={first_supplied(item, 'employer_nic', 'er_nic')}") for item in pay.rows],
            ["Salary sacrifice, benefits or expenses that change the pay subject to National Insurance, a director, or an earlier correction."],
            amount=abs(expected - recorded), employee_id=pay.person, period=pay.period, **self.entity_field(pay.company))

    def hourly_rates(self, rule: Rule, day: date, age: int, apprentice: bool, started: date | None) -> tuple[Decimal, Decimal]:
        """Return the lowest and highest rate that can apply on a day."""
        full = Decimal(rule["age_21_and_over_gbp" if age >= 21 else "age_18_to_20_gbp" if age >= 18 else "under_18_gbp"])
        learner = Decimal(rule["apprentice_gbp"])
        if not apprentice or (age >= 19 and started is not None and day >= _birthday(started, 1)):
            return full, full
        return (learner, learner) if age < 19 or started is not None else (learner, full)

    def check_minimum_wage(self, payroll: list[Row], periods: list[_Pay]) -> None:
        if not any(first_supplied(row, "hours_worked", "hours") is not None for row in payroll):
            self.limits.add("uk_minimum_wage_not_tested: the payroll file shows no hours worked, so pay was not tested against the minimum wage.")
            return
        for pay in periods:
            row = pay.rows[0]
            hours = self.add_up(pay.rows, "hours_worked", "hours")
            counted = self.add_up(pay.rows, "minimum_wage_pay", "basic_pay")
            earned = counted if counted is not None else self.add_up(pay.rows, "gross_pay")
            if hours is None or hours <= 0 or earned is None:
                self.limits.row("uk_minimum_wage_figures_unknown", "payroll row(s) have no usable pay or hours above zero, so the minimum wage was not tested", row)
                continue
            starts, ends = [self.reader.day(item, "period_start", "pay_period_start") for item in pay.rows], [self.reader.day(item, "period_end", "pay_period_end") for item in pay.rows]
            days = [day for day in (*starts, *ends) if day]
            span: Span | None = (min(days), max(days)) if days and None not in starts and None not in ends else self.reader.period_span(row, *_PERIOD_FIELDS)
            # A weekly payment, or one made early in the month, is usually for work done before that month.
            early = span is not None and pay.span is not None and not days and (pay.frequency == "weekly" or pay.span[0] < span[0] + timedelta(days=14))
            if (span is None or early) and pay.span is not None:
                span = (pay.span[0] - timedelta(days=31), pay.span[1])
                self.limits.row("uk_minimum_wage_period_assumed", "payroll row(s) show only a pay date, so work in the 31 days before it was assumed", row)
            if span is None or span[0] > span[1]:
                self.limits.row("uk_minimum_wage_period_unknown", "payroll row(s) do not show when the work was done, so the minimum wage was not tested", row)
                continue
            born, stated = self.reader.birth_date(row), self.reader.money(row, "age")
            ages = (_age_on(born, span[0]), _age_on(born, span[1])) if born else (int(stated), int(stated)) if stated is not None and stated == stated.to_integral_value() else None
            if ages is None or not 16 <= ages[0] <= 100:
                self.limits.row("uk_minimum_wage_age_unknown", "payroll row(s) have no usable date of birth or age of 16 or over, so the minimum wage was not tested", row)
                continue
            rules = [rule_on(self.rules["payroll"]["minimum_wage"], day) for day in span]
            first, last = rules
            if first is None or last is None:
                self.limits.row("uk_rule_date_outside_range", "record(s) are dated outside the minimum wage rules in this pack, so that check was not run", row, f"{span[0]} to {span[1]}")
                continue
            apprentice, started = yes_no(first_supplied(row, "apprentice", "is_apprentice")), self.reader.day(row, "apprenticeship_start_date", "apprentice_start_date")
            low = min(self.hourly_rates(first, span[0], ages[0], apprentice is True, started))
            high = max(self.hourly_rates(last, span[1], ages[1], apprentice is True, started))
            short = quantize_money(low * hours, self.currency) - earned
            if short > 0:
                assumed = ""
                if apprentice is None:
                    assumed = " This assumes that the worker is not an apprentice, because the file does not say."
                    self.limits.row("uk_minimum_wage_apprentice_unknown", "payroll row(s) below the age rate do not say whether the worker is an apprentice, so the ordinary age rate was used", row)
                self.findings.add(
                    "uk_minimum_wage_shortfall", "high",
                    f"Pay of {self.gbp(earned)} for {hours} hours for {pay.title} is {self.gbp(short)} below the minimum wage of {self.gbp(low)} an hour at age {ages[0]}.{assumed}"
                    " Check the hours, the age and what counts as pay, then correct any underpayment.",
                    [(item, f"pay={first_supplied(item, 'minimum_wage_pay', 'basic_pay', 'gross_pay')}, hours={first_supplied(item, 'hours_worked', 'hours')}") for item in pay.rows],
                    ["Salaried hours averaged over the year, an apprentice, an accommodation offset, or hours that include unpaid breaks."],
                    amount=short, employee_id=pay.person, period=pay.period, **self.entity_field(pay.company))
            elif quantize_money(high * hours, self.currency) > earned:
                self.limits.row("uk_minimum_wage_rate_unclear", "payroll row(s) meet the lower but not the higher of two minimum wage rates that could apply, because the rate, age band or apprentice stage changed or is not known"
                                " | Split the hours by date, or add the apprenticeship start date.", row)
            elif counted is None:
                self.limits.row("uk_minimum_wage_gross_pay_used", "payroll row(s) pass only on gross pay, which can include amounts that do not count, such as overtime premiums and tips | Supply minimum_wage_pay to confirm.", row)

    def check_pension(self, payroll: list[Row], periods: list[_Pay]) -> None:
        employer_names, worker_names = ("employer_pension", "employer_pension_contribution"), ("employee_pension", "employee_pension_contribution")
        if not any(first_supplied(row, *employer_names, *worker_names) is not None for row in payroll):
            self.limits.add("uk_pension_not_tested: the payroll file shows no pension contributions, so workplace pension minimums were not tested. That does not show that none were due.")
            return
        for pay in periods:
            row = pay.rows[0]
            if any(yes_no(item.get("pension_opted_out")) for item in pay.rows):
                self.limits.row("uk_pension_opted_out", "payroll row(s) are marked as opted out of the pension, so contributions were not tested | Keep the opt-out notice.", row)
                continue
            if not self.usable_frequency(pay, "pension"):
                continue
            rule = self.rule_over(self.rules["payroll"]["workplace_pension"], pay.span, row, "workplace pension")
            if rule is None or pay.span is None:
                if rule is not None:
                    self.limits.row("uk_pension_date_unknown", "payroll row(s) have no usable date, so the worker's age and pension minimum were not tested", row)
                continue
            earned, born, stated = self.add_up(pay.rows, "gross_pay"), self.reader.birth_date(row), self.reader.money(row, "age")
            ages = (_age_on(born, pay.span[0]), _age_on(born, pay.span[1])) if born else (int(stated), int(stated)) if stated is not None and stated == stated.to_integral_value() else None
            if earned is None or ages is None or not 0 <= ages[0] <= 120:
                self.limits.row("uk_pension_age_or_pay_unknown", "payroll row(s) have no usable gross pay, or no date of birth or age, so eligibility for a pension was not tested", row)
                continue
            if ages[1] < rule["minimum_age"] or earned < Decimal(rule["trigger_gbp"][pay.frequency]):
                continue
            if ages[0] < rule["minimum_age"] or ages[1] >= rule["state_pension_age_question_from"]:
                self.limits.row("uk_pension_age_unclear", "payroll row(s) are for a worker who turned 22 in the period or may have reached State Pension age, so the pension was not tested", row)
                continue
            basis = token(first_supplied(row, "pension_basis", "pension_scheme_basis"))
            if basis and basis not in {"qualifying_earnings", "qualifying", "qe"}:
                self.limits.row("uk_pension_other_basis", "payroll row(s) use a pension scheme on another pay basis, which has different percentages, so contributions were not tested", row, basis)
                continue
            employer, worker = self.add_up(pay.rows, *employer_names), self.add_up(pay.rows, *worker_names)
            if employer is None or worker is None:
                self.limits.row("uk_pension_contribution_unknown", "payroll row(s) for an eligible worker lack an employer or employee pension figure, so the minimum was not tested | Enter 0 if nothing was paid.", row)
                continue
            qualifying = min(earned, Decimal(rule["qualifying_upper_gbp"][pay.frequency])) - Decimal(rule["qualifying_lower_gbp"][pay.frequency])
            least, total = (quantize_money(qualifying * Decimal(rule[name]) / _HUNDRED, self.currency) for name in ("employer_minimum_pct", "total_minimum_pct"))
            short = max(least - employer, total - employer - worker)
            if short <= VAT_ROUNDING:
                continue
            if least - employer <= VAT_ROUNDING and employer + worker >= total - quantize_money(qualifying / _HUNDRED, self.currency) - VAT_ROUNDING:
                self.limits.row("uk_pension_tax_relief", "payroll row(s) are short of the total pension minimum by no more than 1% of qualifying pay, which basic-rate tax relief added by the pension provider may cover | Confirm it with the provider.", row)
                continue
            self.findings.add(
                "uk_pension_contribution_low", "medium",
                f"Pension contributions for {pay.title} are {self.gbp(employer)} from the employer and {self.gbp(worker)} from the worker. On {self.gbp(qualifying)} of qualifying pay the minimum is {self.gbp(least)} from the employer and {self.gbp(total)} in total,"
                f" so up to {self.gbp(short)} may be missing. Check the worker's enrolment status and the scheme's pay basis.",
                [(item, f"gross_pay={item.get('gross_pay')}, employer={first_supplied(item, *employer_names)}, worker={first_supplied(item, *worker_names)}") for item in pay.rows],
                ["The worker opted out, enrolment was postponed, the scheme uses another pay basis, or the provider adds tax relief."],
                amount=short, employee_id=pay.person, period=pay.period, **self.entity_field(pay.company))

    # Dormant companies

    def check_dormant(self, rows: list[Row]) -> None:
        for row in self.same.copies(rows):
            self.limits.row("uk_dormant_repeated_rows", "dormant company row(s) repeat another row and were counted once | Check whether the file was loaded twice.", row)
        for row in self.same.current(rows):
            status, amount = token(first_supplied(row, "company_status", "status")), self.reader.money(row, "movement_amount", "amount")
            if not status or is_blank_label(status):
                self.limits.row("uk_dormant_status_unknown", "row(s) do not state the company's status, so dormant activity was not tested", row)
            elif status.startswith("dormant") and amount is None:
                self.limits.row("uk_dormant_amount_unknown", "dormant company row(s) have no usable movement amount, so activity could not be ruled out", row)
            elif status.startswith("dormant") and amount:
                purpose = str(first_supplied(row, "purpose", "description") or "").lower()
                if "companies house" in purpose or "filing fee" in purpose:
                    continue
                entity = self.company(row) or "?"
                self.findings.add("uk_dormant_account_activity", "medium",
                                  f"'{entity}' is recorded as dormant but shows a movement of {self.gbp(amount)}. Check what it was for and whether the company can still file as dormant.",
                                  [(row, f"dormant movement={amount}")], ["A permitted Companies House filing fee or a payment for shares."], entity=entity, amount=abs(amount))


def check_uk_statutory_audit(
    *,
    vat_books: list[dict[str, Any]] | None = None,
    vat_return: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    rti_remittances: list[dict[str, Any]] | None = None,
    dormant_entities: list[dict[str, Any]] | None = None,
    revenue: list[dict[str, Any]] | None = None,
    tax_summary: list[dict[str, Any]] | None = None,
    default_currency: str = "GBP",
    tolerance: Decimal | str = Decimal("1.00"),
    date_format: str = ISO_DATE,
) -> dict[str, Any]:
    """Run UK VAT, VAT registration, Corporation Tax, PAYE, employer NI, minimum wage, pension and dormant-company screens.

    Dated amounts and rates come from references/uk-statutory-rules.json. Missing
    figures stay unknown and are reported as coverage limits.
    """
    rules = load_uk_rules()
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00"))
    if tol < 0:
        raise FinDataError("The tolerance cannot be negative.")
    cur_hint = (default_currency or "GBP").strip().upper()
    supplied = {"vat_books": vat_books, "vat_return": vat_return, "payroll_register": payroll_register, "rti_remittances": rti_remittances,
                "dormant_entities": dormant_entities, "revenue": revenue, "tax_summary": tax_summary}
    # Each row is its own object, because repeated rows are told apart by identity.
    inputs = {name: [dict(row) for row in rows or []] for name, rows in supplied.items()}
    vat_books, vat_return, payroll_register, rti_remittances, dormant_entities, revenue, tax_summary = inputs.values()
    all_rows = [row for rows in inputs.values() for row in rows]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint
    if all_rows and cur != "GBP":
        raise FinDataError("UK limits are set in GBP. Convert the records to GBP on a documented basis before this check.")

    limits = Limitations()
    reader = _Reader("uk", cur, limits, date_format)
    entities = EntityIndex(all_rows)
    findings = FindingsBuilder("UK", "UK", cur)
    same = SameRows(reader, entities, {name: (rows, _COLUMNS[name]) for name, rows in inputs.items()})
    repeats = RepeatedFiles(findings, same, lambda value: "£" + fmt_report_amount(value, cur, grouped=True), {"payment": lambda row: "HMRC"})
    audit = _Audit(rules, cur, tol, reader, findings, limits, entities, QuestionedVat(findings), same, repeats)
    alike = entities.similar_names()
    if alike:
        shown = "; ".join(f"'{left}' and '{right}'" for left, right in alike[:5]) + (f"; and {len(alike) - 5} more" if len(alike) > 5 else "")
        limits.add(f"uk_similar_company_names: these were treated as different companies: {shown}. If any pair is one company, give both the same entity_id and run this again.")

    if vat_books:
        audit.check_vat_books(vat_books)
    if vat_books and vat_return:
        for scope in pair_scopes(vat_books, vat_return, entities=entities, reader=reader, topic="VAT return",
                                 period_fields=("period", "vat_period"), registration_fields=_REGISTRATION_FIELDS):
            audit.compare_vat_return(scope)
    elif vat_books or vat_return:
        limits.add("uk_vat_return_reconciliation_skipped: provide both --vat-books and --vat-return.")
    if vat_return:
        audit.check_return_dates(vat_return)
    if revenue:
        audit.check_registration(revenue, inputs)
    if tax_summary:
        audit.check_corporation_tax(tax_summary)
    if payroll_register:
        periods = audit.pay_periods(payroll_register)
        audit.check_employer_ni(periods)
        audit.check_minimum_wage(payroll_register, periods)
        audit.check_pension(payroll_register, periods)
    if payroll_register and rti_remittances:
        audit.check_paye(payroll_register, rti_remittances)
    elif payroll_register or rti_remittances:
        limits.add("uk_paye_rti_skipped: provide both --payroll-register and --rti-remittances.")
    if dormant_entities:
        audit.check_dormant(dormant_entities)
    repeats.report()

    return make_check_result(
        check_name="uk_audit",
        parameters={"default_currency": cur, "tolerance": str(tol), "date_format": date_format},
        input_summary={name: len(rows) for name, rows in inputs.items()},
        findings=audit.findings.findings,
        lookalikes_filtered=[],
        coverage_limitations=[dict(item) for item in limits.as_list()],
        untrusted_text_warnings=[],
        extra={
            "jurisdiction": "UK", "review_status": REVIEW_STATUS, "rules_verified_on": rules["last_verified"],
            "obligations": audit.obligations, "estimates": audit.estimates, "upcoming_rules": rules["upcoming"], "not_covered": rules["not_covered"],
        },
    )
