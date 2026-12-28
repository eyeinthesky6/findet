"""US-specific statutory & tax screening checks (USD / IRS EIN & 1099 / payroll taxes / Form 941 / federal estimates).

Isolated module: never executed for non-US entities unless US jurisdiction is
configured or proven in entity records. Statutory rules carry
`review_status="unvalidated_pending_practitioner_review"`. Only federal rules
are applied. State taxes and wages are routed to the state's own source.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from checks.statutory_common import (
    ISO_DATE,
    REVIEW_STATUS,
    WHOLE_FILE,
    EntityIndex,
    FindingsBuilder,
    Limitations,
    RecordReader,
    Row,
    Scope,
    add_months,
    clean_name,
    is_blank_label,
    load_rules,
    lost_digits,
    month_end,
    negative_provision,
    pair_scopes,
    period_last_day,
    row_reference,
    rule_on,
    same_id,
    settle_versions,
    token,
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
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
)

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "us-statutory-rules.json"
_US_EIN_RE = re.compile(r"^(\d{2})-?(\d{7})$")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-(\d{4})\b")
_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_CENT = Decimal("0.01")
_HALF_CENT = Decimal("0.005")

# Payment labels. A label outside these sets is reported and left out.
_NETWORK_METHODS = {
    "card", "credit", "credit_card", "debit_card", "payment_card", "business_card", "business_credit_card", "company_card", "corporate_card",
    "purchasing_card", "check_card", "p_card", "pcard", "visa", "mastercard", "amex", "american_express", "discover", "third_party_network",
    "payment_network", "paypal", "venmo", "cash_app", "stripe",
}
_DIRECT_METHODS = {
    "ach", "ach_credit", "wire", "wire_transfer", "bank_wire", "check", "cheque", "paper_check", "cash", "bank_transfer", "bank", "eft",
    "direct_deposit", "bill_pay", "transfer", "echeck", "e_check", "e_cheque", "electronic_check", "electronic_cheque",
}
_CHECK_RE = re.compile(r"(?:e_?|electronic_)?(?:checks?|cheques?|chk)(?:_|$)")
_VOID = {"void", "voided", "cancelled", "canceled", "failed", "rejected", "returned"}
SERVICES, RENT, ROYALTY, MEDICAL, ATTORNEY_PROCEEDS, OTHER_INCOME = "services", "rent", "royalties", "medical", "attorney_proceeds", "other_income"
_LEGAL = {"legal", "legal_fee", "legal_fees", "legal_service", "legal_services", "attorney", "attorney_fee", "attorney_fees", "lawyer", "law_firm"}
_PAYMENT_TYPES: dict[str, str] = {
    **dict.fromkeys((
        "service", "services", "contractor", "contractors", "contract_labor", "contractor_services", "consulting", "consultant", "consulting_services",
        "professional_fees", "professional_services", "nonemployee_compensation", "freelance", "freelancer", "design", "design_services", "design_work",
        "marketing", "marketing_services", "accounting", "bookkeeping", "software_development", "development", "repairs", "cleaning", "labor",
        "commission", "commissions", *_LEGAL), SERVICES),
    **dict.fromkeys(("rent", "rents", "office_rent", "equipment_rent", "equipment_rental", "machine_rental"), RENT),
    **dict.fromkeys(("royalty", "royalties"), ROYALTY),
    **dict.fromkeys(("medical", "healthcare", "health_care", "medical_services", "medical_and_health_care", "medical_payment", "medical_payments"), MEDICAL),
    **dict.fromkeys(("attorney_gross_proceeds", "gross_proceeds_to_attorney", "attorney_proceeds", "gross_proceeds_paid_to_an_attorney",
                     "legal_settlement", "settlement_to_attorney"), ATTORNEY_PROCEEDS),
    **dict.fromkeys(("other_income", "prize", "prizes", "award", "awards"), OTHER_INCOME),
}
_NOT_REPORTED_TYPES = {
    "merchandise", "goods", "inventory", "materials", "supplies", "telephone", "phone", "freight", "shipping", "storage", "personal",
}
# Form, words for the reader, rule list and whether the general $600/$2,000/$2,100 amount applies.
_BOXES: dict[str, tuple[str, str, str, bool]] = {
    SERVICES: ("1099-NEC", "services", "service_payments", True),
    RENT: ("1099-MISC", "rent", "rent_and_other_section_6041", True),
    MEDICAL: ("1099-MISC", "medical and health care", "rent_and_other_section_6041", True),
    OTHER_INCOME: ("1099-MISC", "prizes and other income", "rent_and_other_section_6041", True),
    ROYALTY: ("1099-MISC", "royalties", "royalties", False),
    ATTORNEY_PROCEEDS: ("1099-MISC", "gross proceeds to an attorney", "attorney_gross_proceeds", False),
}
_NO_NUMBER_YET = {"applied_for", "applied", "pending", "tbd", "tba", "unknown", "missing", "not_provided", "not_on_file", "requested"}
_ON_FILE = {"on_file", "received", "signed", "complete", "completed"}
_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california", "CO": "colorado", "CT": "connecticut", "DE": "delaware",
    "DC": "district_of_columbia", "FL": "florida", "GA": "georgia", "HI": "hawaii", "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa",
    "KS": "kansas", "KY": "kentucky", "LA": "louisiana", "ME": "maine", "MD": "maryland", "MA": "massachusetts", "MI": "michigan", "MN": "minnesota",
    "MS": "mississippi", "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada", "NH": "new_hampshire", "NJ": "new_jersey",
    "NM": "new_mexico", "NY": "new_york", "NC": "north_carolina", "ND": "north_dakota", "OH": "ohio", "OK": "oklahoma", "OR": "oregon",
    "PA": "pennsylvania", "RI": "rhode_island", "SC": "south_carolina", "SD": "south_dakota", "TN": "tennessee", "TX": "texas", "UT": "utah",
    "VT": "vermont", "VA": "virginia", "WA": "washington", "WV": "west_virginia", "WI": "wisconsin", "WY": "wyoming",
}
_STATE_CODES = {**{code.lower(): code for code in _STATES}, **{name: code for code, name in _STATES.items()}}
_REGISTRATION_FIELDS = ("employer_ein", "filing_registration_id", "registration_id")
_PERIOD_FIELDS = ("period", "quarter", "liability_period", "pay_period")
_SS_WAGES = ("social_security_wages", "ss_wages")
_MEDICARE_WAGES = ("medicare_wages",)
_NOT_BUSINESS_TRIPS = {"commute", "commuting", "personal", "private", "medical", "charity", "charitable", "moving"}
_BUSINESS_TRIPS = {"business", "work", "client", "client_visit", "business_travel"}


_COLUMNS = {
    "vendor_payments": Columns((("paid_amount", "amount"),), ("payment_year", "tax_year", "calendar_year"), ("vendor_id", "payee_id", "vendor_name", "payee_name", "name"),
                               key=("payment_id", "transaction_id", "invoice_id")),
    "sales_tax_books": Columns((("sales_tax_collected", "tax_amount"),), _PERIOD_FIELDS, key=("invoice_id", "record_id", "doc_no"), registration=_REGISTRATION_FIELDS),
    "sales_tax_returns": Columns((("tax_reported", "sales_tax_due", "tax_amount"),), _PERIOD_FIELDS, registration=_REGISTRATION_FIELDS),
    "payroll_register": Columns(
        (_SS_WAGES, _MEDICARE_WAGES, ("gross_pay", "gross_wages", "regular_pay"), ("federal_tax", "fit_withheld", "federal_income_tax_withheld"), ("employee_fica", "ee_fica"), ("employer_fica", "er_fica")),
        _PERIOD_FIELDS, ("employee_id", "employee_name", "employee"),
        others=("pay_date", "payment_date", "paid_date", "workweek_end", "week_ending", "hours_worked", "hours", "tips", "reported_tips", "work_state", "state", "futa_wages", "futa_tax",
                "social_security_withheld", "employee_social_security", "medicare_withheld", "employee_medicare", "employer_social_security", "employer_medicare", "additional_medicare_withheld",
                "additional_medicare", "prior_ytd_social_security_wages", "prior_ytd_medicare_wages", "prior_ytd_futa_wages"), registration=_REGISTRATION_FIELDS),
    "form_941_payments": Columns((("paid_amount", "eftps_amount", "deposit_amount", "amount"),), _PERIOD_FIELDS, others=("deposit_date", "payment_date", "paid_date", "pay_date", "settlement_date", "date"),
                                 registration=_REGISTRATION_FIELDS),
    "form_941_returns": Columns((("total_tax_after_adjustments", "line_12", "total_tax"),), _PERIOD_FIELDS, others=("filed_date", "submission_date"), registration=_REGISTRATION_FIELDS),
    "tax_summary": Columns((("taxable_income",), ("federal_tax_provision", "tax_provision"), ("expected_tax", "estimated_tax"))),
    "mileage": Columns((("miles", "business_miles"), ("claimed_amount", "reimbursed_amount", "amount"))),
}


def load_us_rules() -> dict[str, Any]:
    return load_rules(_RULES_PATH)


def is_valid_us_ein(value: str) -> bool:
    """Check nine digits and a first pair on the IRS list. This does not prove that the number exists."""
    text = without_decimal(value)
    prefixes: list[str] = load_us_rules()["employer_id"]["valid_prefixes"][-1]["prefixes"]
    return bool(_US_EIN_RE.match(text)) and text[:2] in prefixes


def _safe(value: Any) -> str:
    """Hide the first digits of anything shaped like a Social Security number."""
    text = str("" if value is None else value).strip()
    if re.fullmatch(r"\d{9}\.0", text):
        text = without_decimal(text)
    text = _SSN_RE.sub(r"***-**-\1", text)
    return f"*****{text[-4:]}" if re.fullmatch(r"\d{9}", text) else text


@lru_cache(maxsize=256)
def _legal_holidays(year: int) -> frozenset[date]:
    """Return the days on which federal holidays and DC Emancipation Day of one year are observed.

    A Saturday holiday is observed on the Friday before, and a Sunday one on the Monday after.
    """
    rule = rule_on(load_us_rules()["calendar"]["legal_holidays"], date(year, 1, 1))
    observed = set()
    for holiday in rule["holidays"] if rule else ():
        month = holiday["month"]
        if "day" in holiday:
            day = date(year, month, holiday["day"])
            observed.add(day + timedelta(days={5: -1, 6: 1}.get(day.weekday(), 0)))
        else:
            matches = [day for number in range(1, month_end(year, month).day + 1) if (day := date(year, month, number)).weekday() == holiday["weekday"]]
            observed.add(matches[holiday["occurrence"] - 1 if holiday["occurrence"] > 0 else -1])
    return frozenset(observed)


def next_business_day(day: date) -> date:
    """Move a due date to the next day that is not a Saturday, Sunday or legal holiday."""
    # New Year's Day can be observed on 31 December of the year before.
    while day.weekday() >= 5 or day in _legal_holidays(day.year) | _legal_holidays(day.year + 1):
        day += timedelta(days=1)
    return day


def _month_day(year: int, text: str) -> date:
    month, day = text.split("-")
    return next_business_day(date(year, int(month), int(day)))


def _payment_route(value: Any) -> str:
    """Return network, direct, zelle, blank or unknown. 'Check #1022' is a check, but 'check card' is a card."""
    words = token(value)
    if is_blank_label(value):
        return "blank"
    if words in _NETWORK_METHODS:
        return "network"
    if words in _DIRECT_METHODS:
        return "direct"
    parts = set(words.split("_"))
    if "card" in parts or parts & _NETWORK_METHODS:
        return "unknown"
    if "zelle" in parts:
        return "zelle"
    return "direct" if _CHECK_RE.match(words) else "unknown"


def _state(value: Any) -> str | None:
    return _STATE_CODES.get(token(value))


def _tax_class(value: Any) -> str:
    """Return c, s, corporation, llc, other, foreign, blank or unknown. A plain 'LLC' does not say how it is taxed."""
    words = token(value)
    parts = set(words.split("_"))
    if is_blank_label(value):
        return "blank"
    if re.search(r"(?:^|_)(?:w_?8|foreign|nonresident|non_resident|overseas)", words):
        return "foreign"
    if re.search(r"c_or_s(?:_corp|_corporation)?$|s_or_c(?:_corp|_corporation)?$", words):
        return "corporation"
    if parts & {"not", "non", "except", "or"} or words.startswith("non"):
        return "unknown"
    person = bool(parts & {"individual", "sole", "partnership", "disregarded", "proprietor", "proprietorship", "llp", "lp", "trust", "estate", "single"}) or bool(re.search(r"^p$|^llc_p$", words))
    c_type = bool(re.search(r"(?:^|_)(?:c_corp|ccorp|c_corporation)(?:_|$)|^c$|^llc_(?:.*_)?c$", words))
    s_type = bool(re.search(r"(?:^|_)(?:s_corp|scorp|s_corporation)(?:_|$)|^s$|^llc_(?:.*_)?s$", words))
    corporate = c_type or s_type or bool(parts & {"corp", "corporation", "inc", "incorporated", "corporate"})
    if words == "limited_liability_corporation":
        return "llc"
    if (person and corporate) or (c_type and s_type):
        return "unknown"
    if c_type or s_type:
        return "c" if c_type else "s"
    if corporate:
        return "corporation"
    if person:
        return "other"
    return "llc" if "llc" in parts or words == "limited_liability_company" else "unknown"


@dataclass(frozen=True)
class _TaxNumber:
    """status: ok, none, invalid, masked, damaged or untyped. A damaged number lost its last digits in a spreadsheet."""

    status: str
    digits: str = ""
    is_ein: bool = False
    shown: str = ""
    lost_zero: bool = False


def _read_tax_number(row: Row) -> _TaxNumber:
    ein_field = first_supplied(row, "ein", "us_ein")
    value = ein_field if ein_field is not None else row.get("tin")
    text = without_decimal(value)
    words = token(text)
    if is_blank_label(text) or words in _NO_NUMBER_YET:
        return _TaxNumber("none")
    if re.search(r"[xX*#•]", text) and re.search(r"\d", text):
        return _TaxNumber("masked")
    if lost_digits(value):
        return _TaxNumber("damaged")
    digits = re.sub(r"[\s.-]", "", text)
    if digits.isdigit() and len(set(digits)) == 1:
        return _TaxNumber("none")
    kind = token(row.get("tin_type"))
    shown = text if re.fullmatch(r"\d{2}-\d{7}", text) else f"ending {digits[-4:]}" if len(digits) >= 4 else "a short value"
    if re.fullmatch(r"\d-?\d{7}", text):
        # Spreadsheets drop the first zero of a number. Accept it when the number is right with the zero put back.
        padded, ein = f"0{digits}", ein_field is not None or kind in {"ein", "fein"}
        if not ein or is_valid_us_ein(padded):
            return _TaxNumber("ok" if ein or kind == "ssn" else "untyped", padded, ein, shown, lost_zero=True)
    if not re.fullmatch(r"\d{9}", digits):
        return _TaxNumber("invalid", digits, ein_field is not None or kind == "ein", shown)
    if re.fullmatch(r"\d{3}-\d{2}-\d{4}", text) or kind in {"ssn", "itin"}:
        return _TaxNumber("ok", digits, False, shown)
    if re.fullmatch(r"\d{2}-\d{7}", text) or ein_field is not None or kind in {"ein", "fein"}:
        return _TaxNumber("ok" if is_valid_us_ein(digits) else "invalid", digits, True, shown)
    return _TaxNumber("untyped", digits, False, shown)


def _person(row: Row) -> Row:
    """Describe an employee for EntityIndex."""
    return {"entity_id": first_supplied(row, "employee_id"), "entity": first_supplied(row, "employee_name", "employee")}


class _UsReader(RecordReader):
    """Read US rows. 03/04/2026 can mean two days, so slash dates need --date-format."""

    def period(self, row: Row, *fields: str) -> str:
        text = str(first_supplied(row, *fields) or "").strip()
        if self.date_format == ISO_DATE and re.fullmatch(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{4}", text):
            return text
        return super().period(row, *fields)


@dataclass
class _QuarterReader(_UsReader):
    """Give federal payroll rows their calendar quarter. Payroll rows are placed by pay date before pairing."""

    assigned: dict[int, str] = field(default_factory=dict)

    def period(self, row: Row, *fields: str) -> str:
        label = self.assigned.get(id(row)) or super().period(row, *fields)
        if match := re.fullmatch(r"(\d{4})-(\d{2})", label):
            return f"{match[1]}-Q{(int(match[2]) + 2) // 3}"
        return label


def _quarter_end(label: str) -> date | None:
    return period_last_day(label) if re.fullmatch(r"\d{4}-Q[1-4]", label) else None


_Range = tuple[Decimal, Decimal]


def _share(part: _Range, pct: str) -> _Range:
    return part[0] * Decimal(pct) / _HUNDRED, part[1] * Decimal(pct) / _HUNDRED


def _add(*parts: _Range | None) -> _Range | None:
    """Add ranges. One unknown part makes the sum unknown."""
    known = [part for part in parts if part is not None]
    return (sum((part[0] for part in known), _ZERO), sum((part[1] for part in known), _ZERO)) if len(known) == len(parts) else None


def _nearest(value: Decimal, allowed: _Range) -> Decimal:
    return min(max(value, allowed[0]), allowed[1])


@dataclass
class _WageLine:
    """One pay row with the part of the wage below a yearly limit and the part above another.

    When earlier wages in the year are not known, `before` is the least they can be.
    """

    row: Row
    day: date
    wage: Decimal
    before: Decimal
    known: bool = True

    def below(self, cap: Decimal) -> Decimal:
        return min(max(self.before + self.wage, _ZERO), cap) - min(max(self.before, _ZERO), cap)

    def above(self, floor: Decimal) -> Decimal:
        return max(self.before + self.wage - floor, _ZERO) - max(self.before - floor, _ZERO)

    def below_range(self, cap: Decimal) -> _Range:
        most = self.below(cap)
        return (most, most) if self.known else (min(most, _ZERO), max(most, _ZERO))

    def above_range(self, floor: Decimal) -> _Range:
        least = self.above(floor)
        return (least, least) if self.known else (min(least, self.wage), max(least, self.wage))


class _FutaLine(NamedTuple):
    """One pay row for unemployment tax. `least` is below `taxable` when earlier wages are not known."""

    row: Row
    day: date
    taxable: Decimal
    least: Decimal
    tax: Decimal | None
    credit: bool | None


@dataclass
class _Bucket:
    """Payments to one payee, in one year, for one kind of payment."""

    counted: list[tuple[Row, Decimal]] = field(default_factory=list)
    unclear: list[tuple[Row, Decimal]] = field(default_factory=list)
    # Rows that repeat another payment or give a second version of it. They are left out of the total unless they alone decide the threshold.
    repeated: list[tuple[Row, Decimal]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    withheld: Decimal = _ZERO


@dataclass
class _Audit:
    rules: dict[str, Any]
    currency: str
    tolerance: Decimal
    reader: _UsReader
    quarters: _QuarterReader
    findings: FindingsBuilder
    limits: Limitations
    entities: EntityIndex
    same: SameRows
    repeats: RepeatedFiles
    obligations: list[dict[str, Any]] = field(default_factory=list)
    estimates: list[dict[str, Any]] = field(default_factory=list)
    states: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    # Signed correction to a payroll row's Social Security and Medicare tax that a finding already carries.
    carried: dict[int, Decimal] = field(default_factory=dict)
    conflicts: set[tuple[int, str]] = field(default_factory=set)

    def usd(self, value: Decimal) -> str:
        return fmt_report_amount(value, self.currency)

    def by_company(self, rows: Sequence[Row], topic: str) -> list[tuple[str, str, list[Row]]]:
        """Split rows by company. A row with no company is left out when the file names several."""
        named = {key for row in rows if (key := self.entities.key(row))}
        groups: dict[str, list[Row]] = defaultdict(list)
        for row in rows:
            key = self.entities.key(row)
            if key is None and len(named) > 1:
                self.limits.row("us_company_unknown", f"{topic} row(s) name no company while others name several, so they were left out | Fill in entity_id on every row.", row)
            else:
                groups[key or next(iter(named), "")].append(row)
        return [(key, self.entities.label(key), found) for key, found in sorted(groups.items())]

    def rule(self, group: str, name: str, day: date) -> dict[str, Any] | None:
        return rule_on(self.rules[group][name], day)

    def rule_for(self, group: str, name: str, day: date, row: Row, topic: str) -> dict[str, Any] | None:
        found = self.rule(group, name, day)
        if found is None:
            self.limits.row("us_rule_date_outside_range", f"record(s) are dated outside the {topic} rules in this pack, so that check was not run", row, day)
        return found

    # Taxpayer numbers

    def check_employer_numbers(self, vendors: list[Row]) -> None:
        bad: dict[str, list[tuple[Row, _TaxNumber]]] = defaultdict(list)
        for row in vendors:
            number = _read_tax_number(row)
            if number.lost_zero:
                self.limits.row("us_tax_number_leading_zero", "vendor number(s) have eight digits and were read with a zero in front, because spreadsheets often drop it | Compare them with the Forms W-9 and store the column as text.", row)
            if number.status == "untyped":
                self.limits.row("us_tax_number_type_unknown", "vendor number(s) have nine digits and no type, so the EIN check was not run on them | Add tin_type: EIN, SSN or ITIN.", row)
            elif number.status == "masked":
                self.limits.row("us_tax_number_masked", "vendor number(s) are partly hidden, so they were not checked", row)
            elif number.status == "damaged":
                self.limits.row("us_tax_number_damaged", "vendor number(s) were shortened by a spreadsheet, so their last digits are lost and they were not checked | Export the taxpayer number column as text and run this again.", row)
            elif number.status == "invalid":
                bad[number.digits or number.shown].append((row, number))
        reviewed = self.rules["employer_id"]["valid_prefixes"][-1]["page_reviewed_on"]
        for found in bad.values():
            row, number = found[0]
            name = _safe(first_supplied(row, "vendor_name", "name", "vendor_id") or "?")
            others = f" and {len(found) - 1} other vendor row(s)" if len(found) > 1 else ""
            if len(number.digits) == 9 and number.digits.isdigit():
                why = f"starts with {number.digits[:2]}, which is not on the IRS list of EIN prefixes (list reviewed {reviewed})"
            elif re.fullmatch(r"\d{8}", number.digits):
                why = f"has eight digits. A zero may be missing at the front, but {number.digits[:1].zfill(2)} is not on the IRS list of EIN prefixes either"
            else:
                why = "does not have nine digits"
            self.findings.add("us_invalid_ein", "medium", f"The US taxpayer number {number.shown} for '{name}'{others} {why}. Compare it with the signed Form W-9.",
                              [(item, f"number {number.shown}") for item, _ in found],
                              ["A typing mistake in this export, a foreign supplier with a Form W-8, or a prefix the IRS added after that date."],
                              vendor_name=name, ein=number.shown)

    # Information returns

    def check_payments(self, payments: list[Row], vendors: list[Row]) -> None:
        for company, label, rows in self.by_company(payments, "vendor payment"):
            master = [row for row in vendors if not company or self.entities.key(row) in (None, company)]
            self.check_payer(label, rows, master)

    def check_payer(self, label: str, payments: list[Row], master: list[Row]) -> None:
        def alias(row: Row) -> Row:
            return {"entity_id": first_supplied(row, "vendor_id", "payee_id"), "entity": first_supplied(row, "vendor_name", "payee_name", "name")}

        payees = EntityIndex(alias(row) for row in (*payments, *master))
        ids = {key for row in master if (key := same_id(alias(row)["entity_id"]))}
        by_name: dict[str, dict[str, Row]] = defaultdict(dict)
        for row in master:
            vendor = alias(row)
            if vendor["entity"] is not None:
                by_name[clean_name(vendor["entity"])][same_id(vendor["entity_id"])] = vendor
        linked: dict[int, str | None] = {}
        for row in payments:
            paid_to = alias(row)
            same_name = list(by_name.get(clean_name(paid_to["entity"]), {}).values()) if paid_to["entity"] is not None else []
            other = same_name[0] if len(same_name) == 1 and same_id(same_name[0]["entity_id"]) != same_id(paid_to["entity_id"]) else None
            if other is not None and paid_to["entity_id"] is not None:
                # The two files number vendors differently, so the exact name decides.
                self.limits.row("us_1099_vendor_matched_by_name", "payment row(s) carry a vendor ID that the vendor file does not give to that name, so they were matched by the exact name | Confirm the match.", row,
                                f"{paid_to['entity_id']} {_safe(paid_to['entity'])}")
            linked[id(row)] = payees.key(other or paid_to)
        facts: dict[str, list[Row]] = defaultdict(list)
        vendor_rows: dict[str, list[Row]] = defaultdict(list)
        for rows, found in ((master, vendor_rows), ((*master, *payments), facts)):
            for row in rows:
                if payee_key := linked.get(id(row)) or payees.key(alias(row)):
                    found[payee_key].append(row)
        paid_keys = {key for key in linked.values() if key}
        absent = {key for key in paid_keys if not vendor_rows[key]} if master else set()
        if len(absent) * 2 <= len(paid_keys):
            absent = set()  # Most payees match, so a missing one is a real question about that payee.
        else:
            known_ids = "" if ids else " The vendor file shows no vendor IDs."
            self.limits.add(f"us_1099_vendor_file_does_not_match: {len(absent)} of {len(paid_keys)} payees are not in the vendor file by ID or exact name.{known_ids}"
                            " The files probably use different IDs or names, so a missing Form W-9 was not reported for those payees. Use one vendor_id in both files and run this again.")
        buckets: dict[tuple[str, int, str], _Bucket] = defaultdict(_Bucket)
        repeats, _ = self.same.uncertain(payments, lambda row: self.reader.money(row, "paid_amount", "amount") or _ZERO)
        for row in payments:
            payee = linked[id(row)]
            if payee is None:
                self.limits.row("us_1099_payee_unknown", "payment row(s) name no payee, so they are in no payee's total", row)
                continue
            self.place_payment(row, payee, facts[payee], vendor_rows[payee], id(row) in repeats, buckets)
        due: dict[tuple[int, str], list[tuple[Row, str]]] = defaultdict(list)
        uncertain: set[tuple[int, str]] = set()
        for (payee, year, box), bucket in sorted(buckets.items()):
            state = self.check_payee_year(label, _safe(payees.label(payee)), facts[payee], vendor_rows[payee], year, box, bucket, payee in absent)
            if state is not None:
                due[(year, _BOXES[box][0])] += [(row, f"paid={amount}") for row, amount in (*bucket.counted, *bucket.unclear)]
                if not state:
                    uncertain.add((year, _BOXES[box][0]))
        self.add_information_return_dates(label, due, uncertain)
        by_number: dict[str, set[str]] = defaultdict(set)
        for payee, rows in facts.items():
            for row in rows:
                number = _read_tax_number(row)
                if number.status in {"ok", "untyped"}:
                    by_number[number.digits].add(payee)
        for digits, sharing in by_number.items():
            if len(sharing) > 1:
                names = ", ".join(f"'{_safe(payees.label(key))}'" for key in sorted(sharing))
                self.limits.add(f"us_1099_same_tax_number: {names} share the taxpayer number ending {digits[-4:]}. They were totalled separately."
                                " If they are one payee, give them one vendor_id and run this again, because together they may reach the reporting threshold.")

    def one_label(self, rows: list[Row], what: str, *fields: str) -> Any:
        """Return the label all of a payee's rows agree on. Conflicting labels are unknown."""
        found = {token(value): value for row in rows if (value := first_supplied(row, *fields)) is not None and not is_blank_label(value)}
        if len(found) > 1:
            if (id(rows[0]), what) in self.conflicts:
                return None
            self.conflicts.add((id(rows[0]), what))
            self.limits.row("us_1099_payee_details_conflict", f"payee(s) have rows that disagree about the {what}, so it was treated as unknown", rows[0],
                            " / ".join(str(value) for value in found.values()))
            return None
        return next(iter(found.values()), None)

    def place_payment(self, row: Row, payee: str, facts: list[Row], vendor_rows: list[Row], repeated: bool, buckets: dict[tuple[str, int, str], _Bucket]) -> None:
        limits = self.limits
        if token(first_supplied(row, "status", "payment_status")) in _VOID:
            limits.row("us_1099_void_payments", "payment row(s) are marked void, cancelled, failed or returned and were left out", row)
            return
        class_label = self.one_label(facts, "tax classification", "tax_classification", "entity_type")
        kind = _tax_class(class_label)
        if kind == "foreign":
            limits.row("us_1099_foreign_payee", "payment row(s) go to a payee marked foreign, so they were left out | Foreign payees follow other rules. Ask a tax adviser.", row)
            return
        if kind == "unknown":
            limits.row("us_1099_classification_not_recognised", "payment row(s) go to a payee whose tax classification this check does not know, so they were left out"
                       " | Take the classification from the Form W-9.", row, class_label)
            return
        type_label = first_supplied(row, "payment_type", "service_type", "category")
        if type_label is None or is_blank_label(type_label):
            type_label = self.one_label(vendor_rows, "type of payment", "service_type", "payment_type", "category")
        words = token(type_label)
        withheld = self.reader.money(row, "backup_withheld", "backup_withholding") or _ZERO

        def leave_out() -> None:
            if withheld > 0:
                limits.row("us_1099_withheld_on_excluded_payment", "payment row(s) are usually not reported but show tax withheld | Any payment with backup withholding is reportable. Check these by hand.", row)

        if words in _NOT_REPORTED_TYPES:
            leave_out()
            return
        box = _PAYMENT_TYPES.get(words)
        if words and not is_blank_label(type_label) and box is None:
            limits.row("us_1099_payment_type_not_recognised", "payment row(s) have a type this check does not know, so they were left out"
                       " | Use services, legal, rent, royalties, medical, attorney gross proceeds, other income or merchandise.", row, type_label)
            return
        method_label = first_supplied(row, "payment_method", "method", "payment_mode")
        route = _payment_route(method_label)
        if route == "network":
            leave_out()
            return
        if route == "unknown":
            limits.row("us_1099_payment_method_not_recognised", "payment row(s) have a payment method this check does not know, so they were left out"
                       " | Use ACH, wire, check, cash, card or third-party network.", row, method_label)
            return
        if kind in {"c", "s", "corporation"}:
            if box is None:
                limits.row("us_1099_corporation_type_unknown", "payment row(s) go to a corporation and do not say what they were for, so they were left out"
                           " | Legal, medical and health care payments to a corporation are still reportable.", row)
                return
            if box not in {MEDICAL, ATTORNEY_PROCEEDS} and words not in _LEGAL:
                leave_out()
                return
        day = self.reader.day(row, "payment_date", "paid_date", "date")
        year_text = str(first_supplied(row, "payment_year", "tax_year", "calendar_year") or "").strip()
        year = day.year if day else int(year_text) if re.fullmatch(r"(?:19|20)\d{2}", year_text) else None
        if year is None:
            limits.row("us_1099_payment_date_unknown", "payment row(s) have no usable payment date, so they are in no year's total"
                       " | The threshold depends on the date paid, not the invoice date. Add payment_date.", row)
            return
        amount = self.reader.money(row, "paid_amount", "amount")
        if amount is None:
            limits.row("us_1099_amount_unknown", "payment row(s) have no usable amount, so the payee's yearly total may be too low", row)
            return
        if amount < 0 or self.reader.is_credit(row):
            amount = -abs(amount)
            limits.row("us_1099_reversals_netted", "refund or reversal row(s) were deducted from the payee's total"
                       " | Confirm each one cancelled a payment in the same year.", row)
        bucket = buckets[(payee, year, box or SERVICES)]
        if repeated:
            limits.row("us_1099_repeated_rows", "payment row(s) repeat another row, or give a second version of one, and were left out of the payee's total | Check whether the file was loaded twice, with or without changes.", row)
            bucket.repeated.append((row, amount))
            return
        questions = []
        if box is None:
            questions.append("what the payment was for (it was read as services)")
        if route == "blank":
            questions.append("how it was paid, because card and payment-network payments do not count")
        if route == "zelle":
            source = self.rules["information_returns"]["payment_network_definition"][-1]
            questions.append("how it was paid, because the IRS pages read for this pack do not say whether Zelle is a payment network")
            limits.row("us_1099_zelle_not_settled", "payment row(s) were made by Zelle, which the IRS pages read for this pack do not name"
                       f" | A payment network guarantees payment to its sellers and reports on Form 1099-K. A direct bank transfer does not. Source: {source['citation']}. Ask a tax adviser which applies.", row)
        (bucket.unclear if questions else bucket.counted).append((row, amount))
        bucket.questions += [question for question in questions if question not in bucket.questions]
        bucket.withheld += withheld

    def check_payee_year(self, company: str, payee: str, facts: list[Row], vendor_rows: list[Row], year: int, box: str, bucket: _Bucket, absent: bool) -> bool | None:
        """Return True when the total is reportable, False when that depends on open questions, or None when it is not."""
        form, words, rule_name, general = _BOXES[box]
        lines = [*bucket.counted, *bucket.unclear]
        day = date(year, 1, 1)
        rule = self.rule("information_returns", rule_name, day)
        if rule is None:
            for row, _ in lines:
                self.limits.row("us_1099_year_not_covered", "payment row(s) fall in a year with no reporting threshold in this pack, so they were not tested", row, year)
            return None
        threshold = Decimal(rule["threshold_usd"])
        counted = sum((amount for _, amount in bucket.counted), _ZERO)
        unclear = [amount for _, amount in bucket.unclear]
        total = counted + sum(unclear, _ZERO)
        low = counted + sum((amount for amount in unclear if amount < 0), _ZERO)
        high = counted + sum((amount for amount in unclear if amount > 0), _ZERO)
        copied = sum((amount for _, amount in bucket.repeated if amount > 0), _ZERO)
        only_copies = high < threshold <= high + copied and bucket.withheld <= 0
        if only_copies:
            lines, total, high = [*lines, *bucket.repeated], total + copied, high + copied
        whose = f" by '{company}'" if company else ""
        if high < threshold and bucket.withheld <= 0:
            gross = sum((amount for _, amount in lines if amount > 0), _ZERO)
            if gross >= threshold:
                self.limits.add(f"us_1099_reversals_decide: '{payee}' was paid {self.usd(gross)}{whose} in {year} for {words}. Refunds and reversals bring that to {self.usd(high)},"
                                f" below the {self.usd(threshold)} threshold. Confirm they cancelled payments made in {year}.")
            return None
        questions = list(bucket.questions) if low < threshold else []
        if only_copies:
            questions.append("whether rows that repeat another row, or give a second version of one, are real payments, so check whether the file was loaded twice")
        kind = _tax_class(self.one_label(facts, "tax classification", "tax_classification", "entity_type"))
        corporation_matters = box not in {MEDICAL, ATTORNEY_PROCEEDS} and not all(self.is_legal(row, vendor_rows) for row, _ in lines)
        if kind in {"llc", "blank"} and corporation_matters:
            questions.append("whether the payee is taxed as a corporation, which its Form W-9 shows")
        if bucket.withheld > 0:
            questions = []
        w9_label = self.one_label(facts, "Form W-9", "w9_on_file", "w9")
        w9 = True if token(w9_label) in _ON_FILE else yes_no(w9_label)
        numbers = [_read_tax_number(row) for row in facts]
        usable = any(number.status in {"ok", "untyped", "masked", "damaged"} for number in numbers)
        invalid = any(number.status == "invalid" for number in numbers)
        problems = []
        if w9 is False or (w9 is None and not usable and not absent):
            problems.append("no Form W-9 is recorded" if w9 is False or not is_blank_label(w9_label) else "neither a Form W-9 nor a usable taxpayer number is recorded")
        filed = yes_no(self.one_label(facts, "filing status", "form_1099_filed", "1099_filed"))
        if filed is False:
            problems.append("the form is marked as not filed")
        if filed is None:
            self.limits.add(f"us_1099_filing_status_unknown: for '{payee}' in {year}, the records do not say whether Form {form} was filed{whose}.")
        if w9 and not usable:
            self.limits.add(f"us_1099_tax_number_not_in_export: '{payee}' has a Form W-9 on file, but the export has no usable taxpayer number.")
        if problems:
            exposure, possible = self.backup_exposure(day, total, bucket.withheld, general, usable, bool(w9), invalid)
            reaches = f"Any amount is reportable once tax was withheld from it, and {self.usd(bucket.withheld)} was." if bucket.withheld > 0 and low < threshold else (
                f"The {year} reporting threshold is {self.usd(threshold)} or more.")
            open_text = f" Whether it must be reported depends on {'; '.join(questions)}." if questions else ""
            fields: dict[str, Any] = {"vendor_name": payee, "tax_year": year, "form": form, "total_paid": self.usd(total), **({"entity": company} if company else {})}
            if possible is not None:
                fields["possible_backup_withholding"] = self.usd(possible)
            if questions:
                fields["status"] = "insufficient_evidence"
            self.findings.add(
                "us_1099_threshold_exception", "low" if only_copies else "medium",
                f"'{payee}' was paid {self.usd(total)}{whose} in {year} for {words}. {reaches} This would go on Form {form}, and {' and '.join(problems)}.{open_text}{exposure}"
                " Get the signed Form W-9, then confirm whether the form is needed.",
                [(row, f"paid={amount}") for row, amount in lines],
                ["The Form W-9 or the filing is kept outside this export.", "Part of the total was for goods, or was paid by card or through a payment network."],
                amount=None if questions else possible, **fields)
        return not questions

    @staticmethod
    def is_legal(row: Row, vendor_rows: list[Row]) -> bool:
        label = first_supplied(row, "payment_type", "service_type", "category")
        if label is not None:
            return token(label) in _LEGAL
        return any(token(first_supplied(fact, "service_type", "payment_type", "category")) in _LEGAL for fact in vendor_rows)

    def backup_exposure(self, day: date, total: Decimal, withheld: Decimal, general: bool, usable: bool, w9: bool, invalid: bool) -> tuple[str, Decimal | None]:
        """Return the tax that perhaps had to be held back. The payment itself is not money at risk."""
        if usable or w9 or not general or total <= 0:
            return "", None
        rate = self.rule("backup_withholding", "rate", day)
        if rate is None:
            return " The backup withholding rate for that year is not in this pack.", None
        amount = max(quantize_money(total * Decimal(rate["rate_pct"]) / _HUNDRED, self.currency) - withheld, _ZERO)
        if not amount:
            return "", None
        reason = "the taxpayer number is not valid" if invalid else "no taxpayer number was given"
        return (f" If {reason} before payment, {rate['rate_pct']}% should have been held back. That is up to {self.usd(amount)} not yet withheld, and it is a possible exposure, not tax due.", amount)

    def add_information_return_dates(self, company: str, due: dict[tuple[int, str], list[tuple[Row, str]]], uncertain: set[tuple[int, str]]) -> None:
        for (year, form), rows in sorted(due.items()):
            rule = self.rule("information_returns", "due_dates", date(year + 1, 1, 1))
            if rule is None:
                self.limits.add(f"us_1099_due_date_not_covered: this pack has no due dates for {year} information returns.")
                continue
            count = rule["electronic_filing_from_returns"]
            if form == "1099-NEC":
                dates = [("to the IRS and the recipient", _month_day(year + 1, rule["nec_irs_and_recipient"]))]
            else:
                proceeds = f" ({_month_day(year + 1, rule['misc_recipient_box_8_or_10'])} for attorney gross proceeds)"
                dates = [(f"to the recipient{proceeds}", _month_day(year + 1, rule["misc_recipient"])),
                         ("to the IRS on paper", _month_day(year + 1, rule["misc_irs_paper"])),
                         ("to the IRS electronically", _month_day(year + 1, rule["misc_irs_electronic"]))]
            for whom, day in dates:
                self.add_obligation(f"Form {form} {whom}", company, day, rule, rows, tax_year=year, condition=(
                    f"{'Some payees still have open questions. ' if (year, form) in uncertain else ''}Electronic filing is required from {count} information returns in total."))

    def add_obligation(self, name: str, company: str, day: date, rule: dict[str, Any], rows: Sequence[tuple[Row, str]], **extra: Any) -> None:
        self.obligations.append({
            "obligation": name, "entity": company or None, "due_date": str(day), **extra,
            "date_note": "Moved past weekends, federal holidays and DC Emancipation Day. A state holiday or disaster relief can move it further.",
            "basis": rule["citation"], "citations": [make_citation(row, note) for row, note in rows[:3]]})

    # State sales tax

    def check_sales_tax(self, books: list[Row], returns: list[Row]) -> None:
        by_state: dict[str, tuple[list[Row], list[Row]]] = defaultdict(lambda: ([], []))
        unplaced: list[Row] = []
        for side, rows in enumerate((books, returns)):
            for row in rows:
                label = first_supplied(row, "state", "jurisdiction_state")
                code = _state(label)
                if code is None:
                    self.limits.row("us_sales_tax_state_unknown", "sales tax row(s) have no state this check recognises, so they were left out", row, label)
                    if side == 0:
                        unplaced.append(row)
                    continue
                self.states[code].add("sales tax")
                by_state[code][side].append(row)
        if not books or not returns:
            self.limits.add("us_sales_tax_reconciliation_skipped: provide both --sales-tax-books and --sales-tax-returns.")
            return
        keys = [self.entities.key(row) for row in (*books, *returns)]
        if None in keys and len(set(keys)) > 2:
            self.limits.add("us_sales_tax_company_unknown: some sales tax rows name no company while others name several, so no sales tax comparison was made. Fill in entity_id on every row.")
            return
        for state, (left, right) in sorted(by_state.items()):
            for scope in pair_scopes(left, right, entities=self.entities, reader=self.reader, topic=f"{state} sales tax", period_fields=_PERIOD_FIELDS, registration_fields=_REGISTRATION_FIELDS):
                self.compare_sales_tax(state, scope, unplaced)

    def signed(self, row: Row, *fields: str) -> Decimal | None:
        return self.reader.signed(row, self.reader.money(row, *fields))

    def compare_sales_tax(self, state: str, scope: Scope, unplaced: list[Row]) -> None:
        whose = f" of '{scope.label}'" if scope.label else ""
        when = "" if scope.period == WHOLE_FILE else f" for {scope.period}"
        if not scope.left or not scope.right:
            missing = "return" if scope.left else "book rows"
            self.limits.add(f"us_sales_tax_{'return' if scope.left else 'books'}_missing: no {missing} for {state}{when}{whose} were loaded, so that state was not compared. This does not show whether a return was due.")
            return
        booked = [(row, self.signed(row, "sales_tax_collected", "tax_amount")) for row in scope.left]
        reported = [(row, self.signed(row, "tax_reported", "sales_tax_due", "tax_amount")) for row in scope.right]
        for word, lines in (("book", booked), ("return", reported)):
            if any(amount is None for _, amount in lines):
                self.limits.add(f"us_sales_tax_amount_unknown: some {state} {word} rows{when}{whose} have no usable tax amount, so {state} was not compared.")
                return
        book_total = sum((amount or _ZERO for _, amount in booked), _ZERO)
        return_total = sum((amount or _ZERO for _, amount in reported), _ZERO)
        if abs(return_total - book_total) <= self.tolerance:
            return
        self.repeats.check_scope(scope)
        settled = self.repeats.weigh(return_total - book_total, [("sales tax book", [(row, -(amount or _ZERO)) for row, amount in booked]),
                                                                 ("sales tax return", [(row, amount or _ZERO) for row, amount in reported])], self.tolerance)
        self.repeats.ask("us_sales_tax_mismatch", settled, f"{state} sales tax{when}{whose}")
        if settled.closed:
            return
        gap = abs(settled.gap)
        if ids := settled.ids:
            booked, reported = [line for line in booked if id(line[0]) not in ids], [line for line in reported if id(line[0]) not in ids]
            book_total, return_total = (sum((amount or _ZERO for _, amount in lines), _ZERO) for lines in (booked, reported))
            unplaced = self.same.current(unplaced)
        if len(reported) > 1:
            self.limits.add(f"us_sales_tax_return_repeated: there are {len(reported)} {state} returns{when}{whose}. Together they show {self.usd(return_total)} and the books show {self.usd(book_total)}."
                            " They may be amended, repeated or partial returns, so no difference was concluded. Give each return its own period and keep only the final version.")
            return
        loose = [self.signed(row, "sales_tax_collected", "tax_amount") for row in unplaced]
        loose_total = sum((abs(amount) for amount in loose if amount is not None), _ZERO)
        if unplaced and (None in loose or gap <= loose_total + self.tolerance):
            self.limits.add(f"us_sales_tax_not_concluded: the {state} return{when}{whose} shows {self.usd(return_total)} and the books show {self.usd(book_total)}, but {len(unplaced)} book row(s) with no usable state could explain the difference.")
            return
        note = f" Book rows with no usable state could explain up to {self.usd(loose_total)}, so only the rest is counted." if loose_total else ""
        self.findings.add(
            "us_sales_tax_mismatch", "high",
            f"{state} sales tax{when}{whose}: the return shows {self.usd(return_total)} and the books show {self.usd(book_total)}.{settled.note}{note} Trace the difference by invoice before changing the return.",
            [*((row, f"state={state}, reported={amount}") for row, amount in reported), *((row, f"state={state}, tax={amount}") for row, amount in booked)],
            ["A marketplace collected the tax (such as Amazon or Shopify), exempt resale sales, or a filing discount."],
            amount=gap - loose_total, state=state, period=scope.period, **({"entity": scope.label} if scope.label else {}))

    # Payroll taxes

    def place_payroll(self, payroll: list[Row]) -> None:
        """Federal payroll tax follows the date paid. Use the stated period only when there is no pay date."""
        for row in payroll:
            day = self.quarters.day(row, "pay_date", "payment_date", "paid_date")
            stated = self.quarters.period(row, *_PERIOD_FIELDS)
            if day is None:
                if stated:
                    self.limits.row("us_payroll_quarter_assumed", "payroll row(s) have no usable pay date, so the stated period was read as the period in which they were paid", row)
                continue
            label = f"{day.year}-Q{(day.month + 2) // 3}"
            if _quarter_end(stated) and stated != label:
                self.limits.row("us_payroll_quarter_from_pay_date", "payroll row(s) were paid in a different quarter from the period they name, and were counted in the quarter they were paid", row, f"{stated} paid {day}")
            self.quarters.assigned[id(row)] = label

    def employee_years(self, payroll: list[Row]) -> list[tuple[str, int, list[tuple[Row, date]]]]:
        """Group dated pay rows by company, employee and calendar year of payment."""
        result = []
        for _, label, rows in self.by_company(self.same.current(payroll), "payroll"):
            people = EntityIndex(_person(row) for row in rows)
            groups: dict[tuple[str, int], list[tuple[Row, date]]] = defaultdict(list)
            for row in rows:
                person, day = people.key(_person(row)), self.quarters.day(row, "pay_date", "payment_date", "paid_date")
                if not person or day is None:
                    self.limits.row("us_payroll_not_tested_by_employee", "payroll row(s) lack an employee or a usable pay date, so Social Security, Medicare and unemployment tax were not tested on them", row)
                else:
                    groups[(person, day.year)].append((row, day))
            for (_, year), found in sorted(groups.items()):
                result.append((label, year, sorted(found, key=lambda item: item[1])))
        return result

    def wage_lines(self, rows: list[tuple[Row, date]], wage_fields: tuple[str, ...], prior_field: str, what: str) -> list[_WageLine]:
        """Build a running yearly total. After a missing wage the total is unknown until a row states it."""
        lines: list[_WageLine] = []
        running: Decimal | None = _ZERO
        known = True
        for index, (row, day) in enumerate(rows):
            wage, prior = self.quarters.money(row, *wage_fields), self.quarters.money(row, prior_field)
            if prior is not None:
                if running is not None and index and known and abs(prior - running) > self.tolerance:
                    self.limits.row("us_year_to_date_differs", f"payroll row(s) state a {prior_field} that differs from the rows loaded. The stated figure was used", row, f"{prior} against {running}")
                running, known = prior, True
            elif index == 0 and wage is not None:
                known = day.month == 1
                if known:
                    self.limits.row("us_year_to_date_assumed", f"employee-year(s) have no {prior_field} on the first pay row, so no earlier {what} wages in that year were assumed", row)
                else:
                    self.limits.row("us_year_to_date_unknown", f"employee-year(s) start after January with no {prior_field}, so earlier {what} wages in that year are unknown"
                                    " | They may have used up the yearly limit, so only tax outside what is possible is questioned. Enter the earlier wages, or 0 for someone hired after January.", row)
            if wage is None or running is None:
                self.limits.row("us_payroll_wages_unknown", f"payroll row(s) have no usable {what} wages or yearly total, so that tax was not tested on them", row)
                running = None
                continue
            lines.append(_WageLine(row, day, wage, running, known))
            running += wage
        return lines

    def check_employee_taxes(self, people: list[tuple[str, int, list[tuple[Row, date]]]]) -> None:
        for company, year, rows in people:
            first_row = rows[0][0]
            fica = self.rule_for("payroll", "fica", date(year, 1, 1), first_row, "Social Security and Medicare")
            extra = self.rule("payroll", "additional_medicare", date(year, 1, 1))
            if fica is None or extra is None:
                continue
            social = {id(line.row): line for line in self.wage_lines(rows, _SS_WAGES, "prior_ytd_social_security_wages", "Social Security")}
            medicare = {id(line.row): line for line in self.wage_lines(rows, _MEDICARE_WAGES, "prior_ytd_medicare_wages", "Medicare")}
            base, floor = Decimal(fica["social_security_wage_base_usd"]), Decimal(extra["wages_above_usd"])
            gaps: dict[str, list[tuple[Row, _Range, Decimal]]] = defaultdict(list)
            for row, _ in rows:
                ss_line, med_line = social.get(id(row)), medicare.get(id(row))
                ss = _share(ss_line.below_range(base), fica["social_security_pct"]) if ss_line else None
                med = _share((med_line.wage, med_line.wage), fica["medicare_pct"]) if med_line else None
                more = _share(med_line.above_range(floor), extra["rate_pct"]) if med_line else None
                for name, expected, actual in self.tax_pairs(row, ss, med, more):
                    gaps[name].append((row, expected, actual))
            self.report_employee_taxes(company, first_row, year, gaps, base, floor)

    def tax_pairs(self, row: Row, ss: _Range | None, med: _Range | None, more: _Range | None) -> list[tuple[str, _Range, Decimal]]:
        """Pair each tax shown on a row with the least and most tax its wages allow."""
        read = self.quarters.money
        ee_ss, ee_med = read(row, "social_security_withheld", "employee_social_security"), read(row, "medicare_withheld", "employee_medicare")
        er_ss, er_med = read(row, "employer_social_security"), read(row, "employer_medicare")
        ee_all, er_all = read(row, "employee_fica", "ee_fica"), read(row, "employer_fica", "er_fica")
        added = read(row, "additional_medicare_withheld", "additional_medicare")
        # Without its own column, Additional Medicare is expected inside the employee's Medicare figure.
        inside = (_ZERO, _ZERO) if added is not None else more
        # Earlier wages would stop both shares at the same point, so one share shown is the least the other can be.
        ee_part = er_part = ss
        if ss is not None and ee_ss is not None and er_ss is not None:
            ee_part, er_part = (_nearest(er_ss, ss), ss[1]), (_nearest(ee_ss, ss), ss[1])
        candidates: list[tuple[str, _Range | None, Decimal | None]] = []
        if ee_ss is None and ee_med is None:
            candidates.append(("employee Social Security and Medicare", _add(ss, med, inside), ee_all))
        else:
            candidates += [("employee Social Security", ee_part, ee_ss), ("employee Medicare", _add(med, inside), ee_med)]
        if er_ss is None and er_med is None:
            candidates.append(("employer Social Security and Medicare", _add(ss, med), er_all))
        else:
            candidates += [("employer Social Security", er_part, er_ss), ("employer Medicare", med, er_med)]
        if added is not None or (more and more[0] and ee_med is None and ee_all is None):
            candidates.append(("Additional Medicare", more, added))
        for name, expected, actual in candidates:
            if expected is not None and actual is None:
                self.limits.row("us_payroll_tax_not_shown", "payroll tax figure(s) are missing next to usable wages, so they were not tested", row, name)
        return [(name, expected, actual) for name, expected, actual in candidates if expected is not None and actual is not None]

    def report_employee_taxes(self, company: str, first_row: Row, year: int, gaps: dict[str, list[tuple[Row, _Range, Decimal]]], base: Decimal, floor: Decimal) -> None:
        parts, evidence, amount = [], [], _ZERO
        named: dict[str, Any] = {"entity": company} if company else {}
        for name, lines in gaps.items():
            least, most = sum((line[1][0] for line in lines), _ZERO), sum((line[1][1] for line in lines), _ZERO)
            actual = sum((line[2] for line in lines), _ZERO)
            expected = _nearest(actual, (least, most))
            if abs(expected - actual) <= self.tolerance + _HALF_CENT * len(lines):
                if most - actual > self.tolerance + _HALF_CENT * len(lines) and "Social Security" in name:
                    self.limits.row("us_payroll_tax_depends_on_earlier_wages", "employee tax total(s) are lower than the wages in the file imply, which is right only if earlier wages used up the yearly limit"
                                    " | Add the earlier wages for the year to settle it.", first_row, name)
                continue
            expected = quantize_money(expected, self.currency)
            amount += abs(expected - actual)
            parts.append(f"{name[0].upper()}{name[1:]}: {self.usd(actual)} shown, about {self.usd(expected)} expected")
            wanted_lines = [(row, _nearest(shown, allowed), shown) for row, allowed, shown in lines]
            evidence += [(row, f"{name}: shown={shown}, expected={quantize_money(wanted, self.currency)}") for row, wanted, shown in wanted_lines if abs(wanted - shown) > _CENT]
            for row, wanted, shown in wanted_lines:
                self.carried[id(row)] = self.carried.get(id(row), _ZERO) + wanted - shown
        if not parts:
            return
        employee = _safe(first_supplied(first_row, "employee_id", "employee_name", "employee"))
        whose = f" of '{company}'" if company else ""
        self.findings.add(
            "us_fica_mismatch", "medium",
            f"Payroll tax for employee '{employee}'{whose} in {year} differs from the wages shown. {'; '.join(parts)}. Social Security applies up to {self.usd(base)} of wages in {year}."
            f" Additional Medicare applies to wages above {self.usd(floor)} and has no employer share. Check the wage columns and the yearly totals in the payroll system.",
            evidence, ["Earlier wages this year that are not in the file, a correction for another period, or wages exempt from these taxes."],
            amount=amount, employee_id=employee, tax_year=year, **named)

    def check_unemployment_tax(self, people: list[tuple[str, int, list[tuple[Row, date]]]]) -> None:
        totals: dict[tuple[str, int], list[_FutaLine]] = defaultdict(list)
        incomplete: set[tuple[str, int]] = set()
        for company, year, rows in people:
            rule = self.rule_for("payroll", "futa", date(year, 1, 1), rows[0][0], "federal unemployment tax")
            if rule is None:
                continue
            lines = self.wage_lines(rows, ("futa_wages",), "prior_ytd_futa_wages", "federal unemployment")
            if len(lines) < len(rows) or not all(line.known for line in lines):
                incomplete.add((company, year))
            for line in lines:
                credit = yes_no(first_supplied(line.row, "full_state_credit_confirmed", "futa_full_credit"))
                least, _ = line.below_range(Decimal(rule["wage_base_usd"]))
                totals[(company, year)].append(_FutaLine(line.row, line.day, line.below(Decimal(rule["wage_base_usd"])), least, self.quarters.money(line.row, "futa_tax"), credit))
        for (company, year), found in sorted(totals.items()):
            self.report_unemployment_tax(company, year, found, (company, year) in incomplete)

    def report_unemployment_tax(self, company: str, year: int, found: list[_FutaLine], incomplete: bool) -> None:
        rule = self.rule("payroll", "futa", date(year, 1, 1))
        if rule is None:
            return
        gross_pct, net_pct = Decimal(rule["gross_pct"]), Decimal(rule["net_pct_with_full_state_credit"])
        confirmed = all(line.credit is True for line in found)
        taxable, least = sum((line.taxable for line in found), _ZERO), sum((line.least for line in found), _ZERO)
        gross, net = (quantize_money(taxable * pct / _HUNDRED, self.currency) for pct in (gross_pct, net_pct))
        whose = f" for '{company}'" if company else ""
        named: dict[str, Any] = {"entity": company} if company else {}
        self.estimates.append({
            "estimate": "Federal unemployment tax", "entity": company or None, "tax_year": year, "taxable_wages": self.usd(taxable), "before_state_credit": self.usd(gross),
            "after_full_state_credit": self.usd(net) if confirmed else None, "complete": not incomplete,
            "basis": f"{rule['citation']}: {gross_pct}% on the first {self.usd(Decimal(rule['wage_base_usd']))} of each employee's wages",
            "citations": [make_citation(line.row, f"taxable={line.taxable}") for line in found[:3]]})
        if not confirmed:
            self.limits.add(f"us_futa_credit_not_confirmed: the full state credit{whose} in {year} is not confirmed on every row, so only the {gross_pct}% figure before credit is given."
                            f" With the full credit the rate is {net_pct}%. Check that state unemployment tax was paid on time and that the state has no credit reduction.")
        shown = [(line.row, line.tax, line.taxable) for line in found if line.tax is not None]
        if shown and len(shown) == len(found):
            actual = sum((tax for _, tax, _ in shown), _ZERO)
            lowest, highest = quantize_money(least * net_pct / _HUNDRED, self.currency), net if confirmed else gross
            nearest = _nearest(actual, (lowest, highest))
            if abs(actual - nearest) > self.tolerance + _HALF_CENT * len(shown):
                wanted = self.usd(net) if lowest == highest else f"between {self.usd(lowest)} and {self.usd(highest)}, depending on {'earlier wages this year' if confirmed else 'the state credit' if least == taxable else 'the state credit and earlier wages this year'}"
                self.findings.add("us_futa_mismatch", "medium",
                                  f"Federal unemployment tax{whose} in {year} is shown as {self.usd(actual)}. The wages imply {wanted}. Check the first {self.usd(Decimal(rule['wage_base_usd']))} of wages for each employee.",
                                  [(row, f"futa_tax={tax}, taxable={part}") for row, tax, part in shown], ["A state credit reduction, exempt wages, or earlier wages this year that are not in the file."],
                                  amount=abs(actual - nearest), tax_year=year, **named)
        elif shown:
            self.limits.add(f"us_futa_tax_incomplete: some {year} payroll rows{whose} have no futa_tax figure, so the tax shown was not compared.")
        self.add_unemployment_dates(company, year, found, rule, confirmed)

    def add_unemployment_dates(self, company: str, year: int, found: list[_FutaLine], rule: dict[str, Any], confirmed: bool) -> None:
        limit = Decimal(rule["deposit_when_liability_above_usd"])
        rate = Decimal(rule["net_pct_with_full_state_credit"] if confirmed else rule["gross_pct"]) / _HUNDRED
        whose = f" for '{company}'" if company else ""
        carried = _ZERO
        for quarter in range(1, 5):
            rows = [line for line in found if (line.day.month + 2) // 3 == quarter]
            carried += quantize_money(sum((line.taxable for line in rows), _ZERO) * rate, self.currency)
            if carried == limit:
                self.limits.add(f"us_futa_deposit_exact_limit: unemployment tax{whose} is exactly {self.usd(limit)} at the end of {year}-Q{quarter}. IRS pages differ on whether a deposit is due at that exact figure, so ask your payroll provider.")
            if carried > limit:
                day = next_business_day(month_end(year + quarter // 4, quarter % 4 * 3 + 1))
                condition = "Applies if it was not already deposited." + ("" if confirmed else " Based on the rate before state credit. With the full credit the liability is lower and may not need a deposit yet.")
                if any(line.least != line.taxable for line in rows):
                    condition += " Earlier wages this year are unknown and could mean that less or nothing is due."
                self.add_obligation("Federal unemployment tax deposit", company, day, rule, [(line.row, f"taxable={line.taxable}") for line in rows], period=f"{year}-Q{quarter}", liability=self.usd(carried), condition=condition)
                carried = _ZERO
        annual = self.rule("payroll", "form_940_due", date(year, 12, 31))
        if annual:
            self.add_obligation("Form 940", company, _month_day(year + 1, annual["standard"]), annual, [(found[0].row, "")], tax_year=year, condition="Ten more days if all unemployment tax was deposited on time.")

    # Form 941

    def payroll_liability(self, row: Row) -> Decimal | None:
        read = self.quarters.money
        income_tax = read(row, "federal_tax", "fit_withheld", "federal_income_tax_withheld")
        employee, employer = read(row, "employee_fica", "ee_fica"), read(row, "employer_fica", "er_fica")
        added = read(row, "additional_medicare_withheld", "additional_medicare")
        if employee is None:
            parts = read(row, "social_security_withheld", "employee_social_security"), read(row, "medicare_withheld", "employee_medicare")
            employee = None if parts[0] is None or parts[1] is None else parts[0] + parts[1]
        elif added:
            self.limits.row("us_additional_medicare_added", "payroll row(s) show Additional Medicare beside employee_fica, and the two were added together | If employee_fica already includes it, leave the separate column out.", row)
        if employer is None:
            parts = read(row, "employer_social_security"), read(row, "employer_medicare")
            employer = None if parts[0] is None or parts[1] is None else parts[0] + parts[1]
        return None if income_tax is None or employee is None or employer is None else income_tax + employee + employer + (added or _ZERO)

    def side_total(self, scope: Scope, rows: list[Row], what: str) -> tuple[Decimal, list[tuple[Row, Decimal]]] | None:
        """Add up one side of a quarter, or explain why that is not possible."""
        whose = f" for '{scope.label}'" if scope.label else ""
        if not rows:
            self.limits.add(f"us_payroll_941_{token(what)}_missing: no {what} rows were loaded for {scope.period}{whose}, so that quarter was not fully compared. Load them, or confirm that there were none.")
            return None
        if what == "Form 941 return":
            amounts = [self.quarters.money(row, "total_tax_after_adjustments", "line_12", "total_tax") for row in rows]
            if len(rows) > 1:
                if len(set(amounts)) > 1:
                    self.limits.add(f"us_form_941_repeated: there are {len(rows)} different Form 941 rows for {scope.period}{whose}, so none was compared. Keep only the final one.")
                    return None
                rows, amounts = rows[:1], amounts[:1]
        elif what == "payroll":
            amounts = [self.payroll_liability(row) for row in rows]
        else:
            amounts = [self.quarters.money(row, "paid_amount", "eftps_amount", "deposit_amount", "amount") for row in rows]
        if any(amount is None for amount in amounts):
            missing = "income tax, employee share or employer share" if what == "payroll" else "amount"
            self.limits.add(f"us_payroll_941_amount_unknown: some {scope.period} {what} rows{whose} have no usable {missing}, so {what} was not compared for that quarter.")
            return None
        return sum((amount or _ZERO for amount in amounts), _ZERO), [(row, amount or _ZERO) for row, amount in zip(rows, amounts)]

    def compare_quarters(self, payroll: list[Row], deposits: list[Row], returns: list[Row]) -> None:
        pairs = [(payroll, "payroll", deposits, "deposit"), (payroll, "payroll", returns, "Form 941 return")]
        if not payroll:
            pairs = [(returns, "Form 941 return", deposits, "deposit")]
        first_gap: dict[tuple[str | None, str, str], tuple[dict[str, Any], Decimal, Decimal]] = {}
        for left, left_name, right, right_name in pairs:
            if not left or not right:
                continue
            for scope in pair_scopes(left, right, entities=self.entities, reader=self.quarters, topic=f"{left_name} and {right_name}", period_fields=_PERIOD_FIELDS, registration_fields=_REGISTRATION_FIELDS):
                before, after = self.side_total(scope, scope.left, left_name), self.side_total(scope, scope.right, right_name)
                if before is None or after is None:
                    continue
                gap = after[0] - before[0]
                if abs(gap) <= self.tolerance:
                    continue
                period = "for all periods" if scope.period == WHOLE_FILE else f"for {scope.period}"
                whose = f" of '{scope.label}'" if scope.label else ""
                self.repeats.check_scope(scope)
                settled = self.repeats.weigh(gap, [(left_name, [(row, -amount) for row, amount in before[1]]), (right_name, after[1])], self.tolerance)
                self.repeats.ask("us_payroll_941_mismatch", settled, f"{left_name} against {right_name} {period}{whose}")
                if settled.closed:
                    continue
                if ids := settled.ids:
                    gap = settled.gap
                    kept = [[line for line in lines if id(line[0]) not in ids] for _, lines in (before, after)]
                    before, after = ((sum((amount for _, amount in lines), _ZERO), lines) for lines in kept)
                corrections = sum((self.carried.get(id(row), _ZERO) for row in scope.left), _ZERO)
                already = min(abs(gap), abs(corrections)) if corrections and (corrections > 0) == (gap > 0) else _ZERO
                remaining = abs(gap) - already
                note = f" {self.usd(quantize_money(already, self.currency))} of this may be the payroll tax already counted in the employee findings, so it is not counted again." if already else ""
                named: dict[str, Any] = {"entity": scope.label} if scope.label else {}
                words = {"payroll": "payroll shows income tax plus Social Security and Medicare of", "deposit": "deposits are", "Form 941 return": "the Form 941 return shows"}
                evidence = [(row, f"{name}={amount}") for name, lines in ((left_name, before[1]), (right_name, after[1])) for row, amount in lines]
                finding = self.findings.add(
                    "us_payroll_941_mismatch", "high",
                    f"Federal payroll tax {period}{whose}: {words[left_name]} {self.usd(before[0])} and {words[right_name]} {self.usd(after[0])}.{settled.note}{note} Match each deposit to its pay date to find the difference.",
                    evidence, ["A deposit made for another quarter, a payroll tax credit, or rounding on the return."],
                    period=scope.period, compared=f"{left_name} and {right_name}", **named)
                key = (scope.entity, scope.registration, scope.period)
                other = first_gap.get(key)
                if other and (other[1] > 0) == (gap > 0):
                    # The same missing payroll can show up against both files, so only the larger difference counts.
                    if remaining > other[2]:
                        other[0].pop("excess_amount", None)
                        other[0]["amount_counted_in"] = finding["id"]
                    else:
                        finding["amount_counted_in"] = other[0]["id"]
                        continue
                if remaining > self.tolerance:
                    self.findings.set_amount(finding, quantize_money(remaining, self.currency))
                first_gap.setdefault(key, (finding, gap, remaining))

    def check_quarter_dates(self, payroll: list[Row], deposits: list[Row], returns: list[Row]) -> None:
        quarters: dict[tuple[str, str], list[Row]] = defaultdict(list)
        for row in (*returns, *payroll, *deposits):
            label = self.quarters.period(row, *_PERIOD_FIELDS)
            if label and _quarter_end(label) is None:
                self.limits.row("us_payroll_period_not_a_quarter", "payroll, deposit or Form 941 row(s) have a period that cannot be read as a month or quarter, so no Form 941 date was given for them | Use 2026-Q1 or 2026-03.", row, label)
            if _quarter_end(label):
                quarters[(self.company(row), label)].append(row)
        returned = {id(row) for row in returns}
        named = {name for name, _ in quarters if name}
        if len(named) == 1:
            for name, label in [key for key in quarters if not key[0]]:
                quarters[(next(iter(named)), label)] += quarters.pop((name, label))
        for (company, label), rows in sorted(quarters.items()):
            end = _quarter_end(label)
            rule = self.rule("payroll", "form_941_due", end) if end else None
            if end is None or rule is None:
                self.limits.add(f"us_form_941_due_date_not_covered: this pack has no Form 941 due date rule for {label}.")
                continue
            following = add_months(end, 1)
            standard, extended = next_business_day(following), next_business_day(add_months(date(following.year, following.month, 10), 1))
            self.add_obligation("Form 941", company, standard, rule, [(row, "") for row in rows], period=label, due_date_if_all_deposits_on_time=str(extended),
                                condition="The later date applies only if every deposit for the quarter was on time and in full.")
            for row in self.same.current(rows):
                if id(row) in returned:
                    self.check_filed_date(row, company, label, standard, extended)

    def company(self, row: Row) -> str:
        return self.entities.label(self.entities.key(row))

    def check_filed_date(self, row: Row, company: str, label: str, standard: date, extended: date) -> None:
        filed = self.quarters.day(row, "filed_date", "submission_date")
        on_time = yes_no(row.get("all_deposits_on_time"))
        whose = f" of '{company}'" if company else ""
        named: dict[str, Any] = {"entity": company} if company else {}
        if filed is None:
            self.limits.row("us_form_941_filing_date_unknown", "Form 941 row(s) have no usable filing date, so late filing was not tested", row)
        elif filed > (standard if on_time is False else extended):
            due = standard if on_time is False else extended
            self.findings.add("us_form_941_filed_late", "medium", f"Form 941{whose} for {label} was filed on {filed}, after {due}. Check the filing receipt and any IRS notice.",
                              [(row, f"filed_date={filed}")], ["A holiday or disaster relief moved the due date, or the date shown is an amended filing."],
                              period=label, **named)
        elif filed > standard and on_time is None:
            self.limits.add(f"us_form_941_late_unless_deposits_on_time: Form 941{whose} for {label} was filed on {filed}, after {standard}. That is on time only if every deposit was on time and in full.")

    # Corporate tax

    def tax_figures(self, row: Row) -> tuple[Any, ...]:
        money = self.reader.money
        return (money(row, "taxable_income"), money(row, "federal_tax_provision", "tax_provision"), money(row, "expected_tax", "estimated_tax"),
                _tax_class(first_supplied(row, "tax_classification", "entity_type")))

    def tax_key(self, row: Row) -> tuple[Any, ...] | None:
        dates = self.reader.day(row, "tax_year_start", "period_start"), self.reader.day(row, "tax_year_end", "period_end")
        company = self.entities.key(row)
        return (company, *dates) if company and any(dates) else None

    def check_corporate_tax(self, rows: list[Row]) -> None:
        for row in settle_versions(rows, self.tax_key, self.tax_figures, self.limits, "us_corporate_tax",
                                   lambda row: f"the tax summary of '{self.company(row)}' for the tax year ending {self.reader.day(row, 'tax_year_end', 'period_end') or 'on an unknown date'}", self.same.record):
            entity = self.company(row) or f"unnamed company in {row_reference(row)}"
            label = first_supplied(row, "tax_classification", "entity_type")
            kind = _tax_class(label)
            if kind != "c":
                if kind in {"s", "other"}:
                    detail = f"'{entity}' is recorded as '{str(label).strip()}'. Its owners generally pay the tax, so the {self.rules['corporate_tax']['rate'][0]['rate_pct']}% corporate rate was not applied"
                else:
                    shown = f"is recorded as '{str(label).strip()}'" if not is_blank_label(label) else "has no tax classification"
                    detail = f"'{entity}' {shown}. Say whether it is taxed as a C corporation. No federal income tax was estimated"
                self.limits.add(f"us_corporate_tax_not_calculated: {detail}.")
                continue
            self.check_c_corporation(row, entity)

    def check_c_corporation(self, row: Row, entity: str) -> None:
        start, end = self.reader.day(row, "tax_year_start", "period_start"), self.reader.day(row, "tax_year_end", "period_end")
        if start and end and start > end:
            self.limits.add(f"us_corporate_tax_year_invalid: '{entity}' has a tax year that starts on {start} and ends on {end}, so it was not tested.")
            return
        if start is None and end is not None:
            start = add_months(end, -12) + timedelta(days=1)
            self.limits.add(f"us_corporate_tax_year_start_assumed: '{entity}' has no usable tax year start, so {start} was assumed, 12 months before {end}.")
        if start is None:
            self.limits.add(f"us_corporate_tax_year_unknown: '{entity}' has no usable tax year dates, so no rate or due date was chosen.")
            return
        rate = self.rule("corporate_tax", "rate", start)
        if rate is None:
            self.limits.add(f"us_corporate_tax_year_not_covered: '{entity}' has a tax year starting {start}, which is outside the rates in this pack.")
            return
        income = self.reader.money(row, "taxable_income")
        tax: Decimal | None = None
        if income is None:
            book = " Book profit is not taxable income, so it was not used." if first_supplied(row, "net_profit", "book_profit") is not None else ""
            self.limits.add(f"us_corporate_tax_income_unknown: '{entity}' has no usable taxable income figure, so no tax was estimated.{book}")
        else:
            tax = quantize_money(max(income, _ZERO) * Decimal(rate["rate_pct"]) / _HUNDRED, self.currency)
            self.estimates.append({"estimate": "Federal corporate income tax before credits", "entity": entity, "tax_year_start": str(start), "taxable_income": self.usd(income), "amount": self.usd(tax),
                                   "basis": rate["citation"], "note": "A rough figure for planning, not the tax due.", "citations": [make_citation(row, f"taxable_income={income}")]})
            provision = self.reader.money(row, "federal_tax_provision", "tax_provision")
            if provision is None:
                self.limits.add(f"us_corporate_tax_provision_unknown: '{entity}' shows no federal tax provision. The rough estimate is {self.usd(tax)}.")
            elif negative_provision(self.findings, self.limits, row, kind="us_corporate_tax_provision_gap", entity=entity, provision=provision, lowest=tax, highest=tax, tolerance=self.tolerance, show=self.usd):
                pass
            elif abs(tax - provision) > self.tolerance:
                self.findings.add("us_corporate_tax_provision_gap", "medium",
                                  f"'{entity}' shows taxable income of {self.usd(income)}. At {rate['rate_pct']}% that is about {self.usd(tax)} of federal tax before credits, against {self.usd(provision)} recorded. Ask your tax adviser which adjustments explain the difference.",
                                  [(row, f"taxable_income={income}, provision={provision}")], ["Credits, earlier losses, deferred tax, state tax in the provision, or a taxable income figure that is still book profit."],
                                  entity=entity, amount=abs(tax - provision))
        self.add_corporate_dates(row, entity, start, end, tax)

    def add_corporate_dates(self, row: Row, entity: str, start: date, end: date | None, tax: Decimal | None) -> None:
        rule = self.rule("corporate_tax", "estimated_tax", start)
        if rule is None:
            self.limits.add(f"us_corporate_tax_dates_not_covered: this pack has no estimated tax dates for the tax year of '{entity}' starting {start}.")
            return
        cite = [(row, f"tax_year_start={start}")]
        if end is None:
            self.limits.add(f"us_corporate_tax_due_date_not_calculated: '{entity}' has no usable tax year end, so no return date is given.")
        else:
            # Returns for years that end in June were due a month earlier until the rule changed.
            june = rule["june_year_end_return_due_month"] if end.month == 6 else None
            month = add_months(date(end.year, end.month, 1), june or rule["return_due_month_after_year_end"])
            condition = "This is the general rule and it has exceptions. Confirm the date for a tax year that does not end on December 31."
            if june:
                condition = f"A tax year that ends in June and began on or before {rule['effective_to']} has an earlier due date, in the {june}rd month after the year ends."
            self.add_obligation("Federal corporate income tax return", entity, next_business_day(month.replace(day=rule["day"])), rule, cite, period_end=str(end),
                                condition=condition)
        if start.day != 1 or (end is not None and end != add_months(start, 12) - timedelta(days=1)):
            self.limits.add(f"us_corporate_estimated_tax_dates_not_calculated: the tax year of '{entity}' is not 12 whole months, so its payment dates need a tax adviser.")
            return
        needed = Decimal(rule["required_from_usd"])
        expected = self.reader.money(row, "expected_tax", "estimated_tax")
        if expected is None:
            expected = tax
        if expected is not None and expected < needed:
            return
        if expected is None:
            self.limits.add(f"us_corporate_estimated_tax_unknown: '{entity}' has no expected tax figure, so this check cannot tell whether estimated payments are required. They are when the expected tax is {self.usd(needed)} or more.")
        condition = f"Applies when the expected tax for the year is {self.usd(needed)} or more" + (f". The figure used is {self.usd(expected)}." if expected is not None else ". That figure is not known.")
        for number, month_number in enumerate(rule["instalment_months_of_tax_year"], start=1):
            day = add_months(start, month_number - 1).replace(day=rule["day"])
            self.add_obligation(f"Federal corporate estimated tax, payment {number} of 4", entity, next_business_day(day), rule, cite, tax_year_start=str(start), condition=condition)
        self.limits.add(f"us_corporate_estimated_payments_not_tested: this check did not test how much '{entity}' must pay on each date, or whether it paid.")

    # Minimum wage

    def check_minimum_wage(self, payroll: list[Row]) -> None:
        payroll = self.same.current(payroll)
        timed = [row for row in payroll if first_supplied(row, "hours_worked", "hours") is not None]
        if len(timed) < len(payroll):
            rest = [row for row in payroll if first_supplied(row, "hours_worked", "hours") is None]
            for row in rest:
                self.limits.row("us_minimum_wage_hours_unknown", "payroll row(s) have no hours worked, so the federal minimum wage was not tested on them", row)
        for row in payroll:
            label = first_supplied(row, "work_state", "state")
            if code := _state(label):
                self.states[code] |= {"minimum wage", "state income tax"}
            elif label is not None:
                self.limits.row("us_work_state_unknown", "payroll row(s) have a work state this check does not recognise", row, label)
        for _, company, rows in self.by_company(timed, "hours"):
            weeks: dict[tuple[str, str], list[Row]] = defaultdict(list)
            people = EntityIndex(_person(row) for row in rows)
            for index, row in enumerate(rows):
                week, person = self.quarters.day(row, "workweek_end", "week_ending"), people.key(_person(row))
                weeks[(person, str(week)) if week and person else ("", str(index))].append(row)
            for lines in weeks.values():
                self.check_workweek(company, lines)

    def check_workweek(self, company: str, lines: list[Row]) -> None:
        first = lines[0]
        if any(yes_no(first_supplied(row, "exempt", "exempt_status")) or token(first_supplied(row, "exempt_status")) == "exempt" for row in lines):
            return
        read = self.quarters.money
        hours = [read(row, "hours_worked", "hours") for row in lines]
        pay = [read(row, "gross_pay", "gross_wages", "regular_pay") for row in lines]
        if any(item is None for item in (*hours, *pay)):
            self.limits.row("us_minimum_wage_figures_unknown", "workweek(s) lack usable hours or pay, so the federal minimum wage was not tested on them", first)
            return
        worked, paid = sum((item or _ZERO for item in hours), _ZERO), sum((item or _ZERO for item in pay), _ZERO)
        if worked <= 0:
            self.limits.row("us_minimum_wage_figures_unknown", "workweek(s) lack usable hours or pay, so the federal minimum wage was not tested on them", first)
            return
        week = self.quarters.day(first, "workweek_end", "week_ending")
        day = week or self.quarters.day(first, "pay_date", "payment_date", "paid_date")
        if day is None:
            self.limits.row("us_minimum_wage_date_unknown", "workweek(s) have no usable date, so the federal minimum wage was not tested on them", first)
            return
        rule = self.rule_for("payroll", "minimum_wage", day, first, "federal minimum wage")
        if rule is None:
            return
        if week is None:
            self.limits.row("us_minimum_wage_not_by_week", "payroll row(s) have no workweek_end, so pay was averaged over the row | An average can hide one low week.", first)
        floor, tipped = Decimal(rule["hourly_usd"]), any(yes_no(first_supplied(row, "tipped", "tipped_employee")) for row in lines)
        tips = [read(row, "tips", "reported_tips") for row in lines]
        needed, basis = floor * worked, f"the federal floor of {self.usd(floor)} an hour"
        if tipped:
            cash = Decimal(rule["tipped_cash_hourly_usd"])
            if cash * worked - paid >= _CENT:
                needed, basis = cash * worked, f"the federal cash wage of {self.usd(cash)} an hour for tipped staff"
            elif None in tips:
                self.limits.row("us_minimum_wage_tips_unknown", "tipped workweek(s) show no tips, so the federal floor was not fully tested", first)
                return
            else:
                paid += sum((item or _ZERO for item in tips), _ZERO)
        short = needed - paid
        if short >= _CENT:
            employee = _safe(first_supplied(first, "employee_id", "employee_name", "employee") or "?")
            named: dict[str, Any] = {"entity": company} if company else {}
            shown = quantize_money(short, self.currency)
            self.findings.add(
                "us_federal_minimum_wage_shortfall", "high",
                f"Employee '{employee}'{f' of {company!r}' if company else ''}: {self.usd(paid)} for {worked} hours is {self.usd(shown)} below {basis}. Check the hours, tips and exempt status. A state or city rate can be higher.",
                [(row, f"hours={hour}, pay={amount}") for row, hour, amount in zip(lines, hours, pay)],
                ["The employee is exempt or tipped, or the hours and pay cover different days."], amount=shown, employee_id=employee, **named)
        else:
            self.limits.add("us_minimum_wage_state_not_checked: rows that meet the federal floor were not checked against state or city minimum wages, which can be higher.")

    # Mileage

    def check_mileage(self, trips: list[Row]) -> None:
        for row in self.same.copies(trips):
            self.limits.row("us_mileage_repeated_trips", "trip(s) repeat another trip and were counted once | If the same trip was made twice, add a trip number or time to each.", row)
        for _, company, rows in self.by_company(self.same.current(trips), "mileage"):
            by_rate: dict[str, list[tuple[Row, Decimal, Decimal, Decimal | None]]] = defaultdict(list)
            rules: dict[str, dict[str, Any]] = {}
            for row in rows:
                label = first_supplied(row, "trip_type", "mileage_type")
                words, purpose = token(label), first_supplied(row, "business_purpose", "purpose")
                if words in _NOT_BUSINESS_TRIPS or token(purpose) in _NOT_BUSINESS_TRIPS:
                    self.limits.row("us_mileage_not_business", "trip(s) are marked as commuting, personal or another non-business use and were left out", row, label if words else purpose)
                    continue
                if (words and words not in _BUSINESS_TRIPS) or (not words and purpose is None):
                    self.limits.row("us_mileage_purpose_unknown", "trip(s) have no business purpose this check can use, so they were left out | Set trip_type to business, commuting or personal.", row, label)
                    continue
                day, miles = self.reader.day(row, "trip_date", "date"), self.reader.money(row, "miles", "business_miles")
                if day is None or miles is None or miles < 0:
                    self.limits.row("us_mileage_figures_unknown", "trip(s) lack a usable trip date or a positive number of miles, so they were left out", row)
                    continue
                rule = self.rule("deductions", "standard_mileage", day)
                if rule is None:
                    self.limits.row("us_mileage_rate_not_loaded", "trip(s) fall on dates with no mileage rate in this pack, so they were left out | Do not reuse another year's rate.", row, day)
                    continue
                rules[rule["effective_from"]] = rule
                by_rate[rule["effective_from"]].append((row, miles, miles * Decimal(rule["business_cents_per_mile"]) / _HUNDRED, self.reader.money(row, "claimed_amount", "reimbursed_amount", "amount")))
            for start, found in sorted(by_rate.items()):
                self.report_mileage(company, rules[start], found)

    def report_mileage(self, company: str, rule: dict[str, Any], found: list[tuple[Row, Decimal, Decimal, Decimal | None]]) -> None:
        miles, value = sum((line[1] for line in found), _ZERO), quantize_money(sum((line[2] for line in found), _ZERO), self.currency)
        span = f"{rule['effective_from']} to {rule['effective_to']}"
        whose = f" of '{company}'" if company else ""
        self.estimates.append({"estimate": "Business mileage at the IRS standard rate", "entity": company or None, "period": span, "miles": str(miles), "cents_per_mile": rule["business_cents_per_mile"],
                               "amount": self.usd(value), "basis": rule["citation"], "citations": [make_citation(line[0], f"miles={line[1]}") for line in found[:3]]})
        named: dict[str, Any] = {"entity": company} if company else {}
        differing = [(row, count, wanted, claimed) for row, count, wanted, claimed in found if claimed is not None and abs(claimed - wanted) > _CENT]
        for row, _, _, claimed in found:
            if claimed is None:
                self.limits.row("us_mileage_claim_unknown", "trip(s) show no amount claimed, so only the value at the IRS rate is given", row)
        gap = quantize_money(sum((abs(claimed - wanted) for _, _, wanted, claimed in differing), _ZERO), self.currency)
        if gap > self.tolerance:
            self.findings.add("us_mileage_rate_difference", "low",
                              f"{len(differing)} trip(s){whose} from {span} were claimed at amounts that differ by {self.usd(gap)} in total from the IRS rate of {rule['business_cents_per_mile']} cents a mile. Check which rate was used for each trip date.",
                              [(row, f"miles={count}, claimed={claimed}, at IRS rate={quantize_money(wanted, self.currency)}") for row, count, wanted, claimed in differing],
                              ["The company pays its own rate, which is allowed but may have tax effects, or the claim includes tolls and parking."], amount=gap, period=span, **named)

    # State routing

    def state_sources(self) -> list[dict[str, Any]]:
        routing = self.rules["state_routing"]
        result: list[dict[str, Any]] = []
        for code, topics in sorted(self.states.items()):
            sources = {"general": routing["general_source_url"]}
            if "sales tax" in topics and code in routing["sales_tax_sources"]:
                sources["sales tax"] = routing["sales_tax_sources"][code]
            if "minimum wage" in topics:
                sources["minimum wage"] = routing["minimum_wage_source_url"]
            result.append({"state": code, "topics": sorted(topics), "status": "not_checked", "sources": sources,
                           "next_step": f"Confirm the current {_STATES[code].replace('_', ' ').title()} rules with the state's own agency, and record the page and date."})
        if result:
            self.limits.add(f"us_state_rules_not_checked: records mention {', '.join(item['state'] for item in result)}. State rules differ and were not estimated. See state_sources for where to look.")
        return result


def check_us_statutory_audit(
    *,
    vendors: list[dict[str, Any]] | None = None,
    vendor_payments: list[dict[str, Any]] | None = None,
    sales_tax_books: list[dict[str, Any]] | None = None,
    sales_tax_returns: list[dict[str, Any]] | None = None,
    payroll_register: list[dict[str, Any]] | None = None,
    form_941_payments: list[dict[str, Any]] | None = None,
    form_941_returns: list[dict[str, Any]] | None = None,
    tax_summary: list[dict[str, Any]] | None = None,
    mileage: list[dict[str, Any]] | None = None,
    default_currency: str = "USD",
    tolerance: Decimal | str = Decimal("1.00"),
    date_format: str = ISO_DATE,
) -> dict[str, Any]:
    """Run US federal contractor, payroll, corporate tax and mileage screens, and a state sales tax tie-out.

    Dated amounts and rates come from references/us-statutory-rules.json. Missing
    figures stay unknown and are reported as coverage limits.
    """
    rules = load_us_rules()
    tol = parse_optional_decimal(tolerance, "tolerance", default=Decimal("1.00"))
    cur_hint = (default_currency or "USD").strip().upper()
    supplied = {"vendors": vendors, "vendor_payments": vendor_payments, "sales_tax_books": sales_tax_books, "sales_tax_returns": sales_tax_returns, "payroll_register": payroll_register,
                "form_941_payments": form_941_payments, "form_941_returns": form_941_returns, "tax_summary": tax_summary, "mileage": mileage}
    # Each row is its own object, because repeated rows are told apart by identity.
    inputs = {name: [dict(row) for row in rows or []] for name, rows in supplied.items()}
    all_rows = [row for rows in inputs.values() for row in rows]
    cur = require_single_currency(all_rows, default_currency=cur_hint) if all_rows else cur_hint
    if all_rows and cur != "USD":
        raise FinDataError("US limits are set in USD. Convert the records to USD on a documented basis before this check.")

    limits = Limitations()
    reader = _UsReader("us", cur, limits, date_format, fallback_formats=(ISO_DATE,))
    quarters = _QuarterReader("us", cur, limits, date_format, fallback_formats=(ISO_DATE,))
    entities = EntityIndex(all_rows)
    findings = FindingsBuilder("US", "US", cur)
    same = SameRows(reader, entities, {name: (inputs[name], columns) for name, columns in _COLUMNS.items()}, _safe)
    repeats = RepeatedFiles(findings, same, lambda value: fmt_report_amount(value, cur), {"deposit": lambda row: "the IRS"})
    audit = _Audit(rules, cur, tol, reader, quarters, findings, limits, entities, same, repeats)
    alike = entities.similar_names()
    if alike:
        shown = "; ".join(f"'{left}' and '{right}'" for left, right in alike[:5]) + (f"; and {len(alike) - 5} more" if len(alike) > 5 else "")
        limits.add(f"us_similar_company_names: these were treated as different companies: {shown}. If any pair is one company, give both the same entity_id and run this again.")

    if inputs["vendors"]:
        audit.check_employer_numbers(inputs["vendors"])
    if inputs["vendor_payments"]:
        audit.check_payments(inputs["vendor_payments"], inputs["vendors"])
    if inputs["sales_tax_books"] or inputs["sales_tax_returns"]:
        audit.check_sales_tax(inputs["sales_tax_books"], inputs["sales_tax_returns"])
    payroll, deposits, returns = inputs["payroll_register"], inputs["form_941_payments"], inputs["form_941_returns"]
    if payroll:
        for name, rows in (("payroll", payroll), ("deposit", deposits)):
            for row in same.copies(rows):
                limits.row("us_repeated_rows", f"{name} row(s) repeat another row. Each was tested once in the employee checks | Check whether the file was loaded twice.", row)
        audit.place_payroll(payroll)
        people = audit.employee_years(payroll)
        audit.check_employee_taxes(people)
        audit.check_unemployment_tax(people)
        audit.check_minimum_wage(payroll)
    if payroll or deposits or returns:
        if sum(map(bool, (payroll, deposits, returns))) < 2:
            limits.add("us_payroll_941_skipped: provide both --payroll-register and --form-941-payments.")
        audit.compare_quarters(payroll, deposits, returns)
        audit.check_quarter_dates(payroll, deposits, returns)
    if inputs["tax_summary"]:
        audit.check_corporate_tax(inputs["tax_summary"])
    if inputs["mileage"]:
        audit.check_mileage(inputs["mileage"])
    repeats.report()
    state_sources = audit.state_sources()
    for item in (*audit.findings.findings, *audit.obligations, *audit.estimates):
        for citation in item["citations"]:
            citation["record_id"] = _safe(citation["record_id"])

    return make_check_result(
        check_name="us_audit",
        parameters={"default_currency": cur, "tolerance": str(tol), "date_format": date_format},
        input_summary={name: len(rows) for name, rows in inputs.items()},
        findings=audit.findings.findings,
        lookalikes_filtered=[],
        coverage_limitations=[dict(item) for item in limits.as_list()],
        untrusted_text_warnings=[],
        extra={
            "jurisdiction": "US", "review_status": REVIEW_STATUS, "rules_verified_on": rules["last_verified"],
            "obligations": audit.obligations, "estimates": audit.estimates, "state_sources": state_sources,
            "upcoming_rules": rules["upcoming"], "not_covered": rules["not_covered"],
        },
    )
