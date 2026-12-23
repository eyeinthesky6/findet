"""Shared building blocks for the country rule checks.

These helpers keep one promise: a missing, blank or unreadable figure, date or
label is reported as a coverage limitation. It never becomes zero and never
disappears. Country rules, wording and rates stay in the country modules.
"""

from __future__ import annotations

import json
import re
from calendar import monthrange
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import product
from math import gcd
from pathlib import Path
from typing import Any

from finmath import (
    FinDataError,
    first_supplied,
    fmt_report_amount,
    is_credit_or_reversal,
    make_citation,
    name_similarity,
    parse_decimal,
    parse_optional_date,
    require_amount_currency,
)

Row = dict[str, Any]

REVIEW_STATUS = "unvalidated_pending_practitioner_review"
ISO_DATE = "%Y-%m-%d"
DAY_FIRST_FORMATS = (ISO_DATE, "%d-%m-%Y", "%d/%m/%Y")
WHOLE_FILE = "ALL"
MAX_CITATIONS = 50
_YEARS = range(1990, 2101)
_MONTH_NAMES = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_LONG_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december", "sept")
_YES = {"yes", "y", "true", "1", "elected", "claimed"}
_NO = {"no", "n", "false", "0", "not_elected", "not_claimed"}
_BLANK_LABELS = {"", "n_a", "na", "none", "null", "nil", "_"}
_SALE_SIDES = {
    "output", "outputs", "output_vat", "output_tax", "outward", "sale", "sales", "sales_invoice", "sale_invoice",
    "customer_invoice", "sales_credit_note", "customer_credit_note", "ar", "accounts_receivable", "receivable",
    "receivables", "revenue",
}
_PURCHASE_SIDES = {
    "input", "inputs", "input_vat", "input_tax", "inward", "purchase", "purchases", "purchase_invoice", "purchase_bill",
    "supplier_invoice", "vendor_invoice", "vendor_bill", "supplier_bill", "bill", "purchase_credit_note",
    "supplier_credit_note", "vendor_credit_note", "ap", "accounts_payable", "payable", "payables", "expense", "expenses",
}
OUTPUT = "output"
INPUT = "input"
_SCIENTIFIC_RE = re.compile(r"(\d)(?:[.,](\d+))?[eE]\+?(\d{1,2})")
SIDE_FIELDS = ("side", "ledger_side", "type")
CLAIMED_FIELDS = ("vat_reclaimed", "input_vat_reclaimed", "vat_claimed")
VAT_ROUNDING = Decimal("0.05")  # Allows for VAT rounded on each line of an invoice, whatever its size.
_ZERO = Decimal("0")
_LARGEST_EXPONENT = 15  # Amounts of 1,000,000,000,000,000 or more are not real company records.
_FINEST_EXPONENT = -30


# Rules

def load_rules(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise FinDataError(f"The rules file {path.name} must hold one JSON object.")
    return document


def rule_on(rows: Sequence[dict[str, Any]], day: date) -> dict[str, Any] | None:
    """Return the single rule in force on a day. A gap or an overlap gives no rule."""
    live = [
        row for row in rows
        if date.fromisoformat(row["effective_from"]) <= day
        and (row["effective_to"] is None or day <= date.fromisoformat(row["effective_to"]))
    ]
    return live[0] if len(live) == 1 else None


# Labels

def token(value: Any) -> str:
    """Lower-case a label and join its words with underscores: 'Zero-Rated (Export)' is 'zero_rated_export'."""
    return re.sub(r"[\W_]+", "_", str("" if value is None else value).strip().lower()).strip("_")


def is_blank_label(value: Any) -> bool:
    return token(value) in _BLANK_LABELS


def yes_no(value: Any) -> bool | None:
    """Read a yes or no. Anything else, including blank, is unknown."""
    words = token(value)
    if words in _YES:
        return True
    return False if words in _NO else None


def trade_side(value: Any) -> str | None:
    """Return OUTPUT for a sale, INPUT for a purchase, or None when the label is blank or unrecognised."""
    words = token(value)
    if words in _SALE_SIDES:
        return OUTPUT
    return INPUT if words in _PURCHASE_SIDES else None


# Identifiers and repeated rows

def without_decimal(value: Any) -> str:
    """Return an identifier as text without the number format a spreadsheet gave it, when every digit survives.

    '100111122223333.0', '100111122223333.00', '100,111,122,223,333' and '1.00111122223333E+14' are one
    number. '1.00111E+14' has lost digits and is returned as it is written; see lost_digits.
    """
    text = str("" if value is None else value).strip()
    if parts := _SCIENTIFIC_RE.fullmatch(text):
        decimals, places = parts[2] or "", int(parts[3])
        whole, extra = decimals[:places], decimals[places:]
        return parts[1] + whole if whole and len(whole) == places and not extra.strip("0") else text
    if grouped := re.fullmatch(r"(\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.0+)?", text):
        return grouped[1].replace(",", "")
    return re.sub(r"\.0$", "", re.sub(r"^(\d+)[.,]0+$", r"\1", text))


def lost_digits(value: Any) -> bool:
    """Say whether a spreadsheet shortened an identifier to a form such as 1.00111E+14, so its last digits are gone."""
    return _SCIENTIFIC_RE.fullmatch(without_decimal(value)) is not None


def same_id(value: Any) -> str:
    """Give one key to one ID. Case, spaces and leading zeros are ignored, because exports often change them.

    'E003', 'e-3' and 'E3' match. '007', '7' and '7.0' match.
    """
    text = re.sub(r"\s+", "", without_decimal(value)).casefold()
    text = re.sub(r"^([a-z]+)[-_]?(?=\d)", r"\1", text)
    return re.sub(r"^0+(?=.)|^([a-z]+)0+(?=\d)", lambda match: match[1] or "", text, count=1)


def same_registration(value: Any) -> str | None:
    """Give one key to one tax registration. Spaces, dots, hyphens, a GB or XI prefix and one lost leading zero do not make it a different number."""
    if is_blank_label(value):
        return None
    text = re.sub(r"[\W_]+", "", without_decimal(value)).upper()
    text = re.sub(r"^(?:GB|XI)(?=\d{9}(?:\d{3})?$|(?:GD|HA)\d{3}$)", "", text)
    # Spreadsheets drop the first zero of a nine-digit number.
    return (f"0{text}" if re.fullmatch(r"\d{8}", text) else text) or None


def row_content(row: Row) -> tuple[tuple[str, str], ...]:
    """Describe what a row says, without where it was loaded from."""
    return tuple(sorted((name, str(value).strip()) for name, value in row.items()
                        if not name.startswith("_") and name not in {"file", "row"} and value is not None))


def exact_copies(rows: Iterable[Row]) -> list[Row]:
    """Return each row that repeats an earlier row in every column."""
    seen: set[tuple[tuple[str, str], ...]] = set()
    copies = []
    for row in rows:
        content = row_content(row)
        if content in seen:
            copies.append(row)
        seen.add(content)
    return copies


def without_copies(rows: Iterable[Row]) -> list[Row]:
    rows = list(rows)
    repeated = {id(row) for row in exact_copies(rows)}
    return [row for row in rows if id(row) not in repeated]


def reloaded_copies(rows: Sequence[Row]) -> set[int]:
    """Return the id() of every row after the first load when a whole file was loaded two or more times.

    A real pair of equal rows keeps both of its rows. One row that appears twice is not enough to tell.
    """
    contents = [row_content(row) for row in rows]
    counts = Counter(contents)
    loads = gcd(*counts.values())
    if loads < 2 or len(counts) < 2:
        return set()
    seen: Counter[tuple[tuple[str, str], ...]] = Counter()
    copies = set()
    for row, content in zip(rows, contents):
        seen[content] += 1
        if seen[content] > counts[content] // loads:
            copies.add(id(row))
    return copies


def registration_question(unclear: Decimal, repeated: Decimal, show: Callable[[Decimal], str]) -> tuple[str, str]:
    """Say what a possible VAT registration depends on and what to do. Repeated rows alone are only a question about the file."""
    parts, steps = [], []
    if unclear:
        parts.append(f"{show(unclear)} of sales with no recognised VAT treatment")
        steps.append("Confirm the VAT treatment of those sales.")
    if repeated:
        parts.append(f"{show(repeated)} of rows that repeat another row exactly")
        steps.append("Check whether the revenue file was loaded twice. If it was, load it once and run this again.")
    return f"The answer depends on {' and '.join(parts)}. {' '.join(steps)}", "medium" if unclear else "low"


def settle_versions(rows: Sequence[Row], key: Callable[[Row], Hashable | None], figures: Callable[[Row], Hashable],
                    limits: Limitations, code: str, name: Callable[[Row], str]) -> list[Row]:
    """Keep one row for each company and period. Different versions of one period stop its test.

    A row whose key is None cannot be tied to a period. It is dropped only when it is an exact copy.
    """
    groups: dict[Hashable, list[Row]] = defaultdict(list)
    for row in rows:
        found = key(row)
        groups[("copy", row_content(row)) if found is None else ("key", found)].append(row)
    kept = []
    for members in groups.values():
        first = members[0]
        if len(members) == 1:
            kept.append(first)
        elif len({figures(row) for row in members}) == 1:
            limits.add(f"{code}_repeated: {name(first)} appears {len(members)} times with the same figures ({_name_rows(members)}). It was tested once.")
            kept.append(first)
        else:
            limits.add(f"{code}_repeated: there are {len(members)} different versions of {name(first)} ({_name_rows(members)}), so none was tested. Keep only the final one.")
    return kept


# Dates

def parse_day(value: Any, date_format: str = ISO_DATE, fallback_formats: tuple[str, ...] = DAY_FIRST_FORMATS) -> date | None:
    """Read a date in the command's format. A blank, unreadable or absurd date (year 0000, 9999) gives None.

    When the caller names a format, only that format and ISO are accepted, so a
    month-first file is never read day-first.
    """
    formats = fallback_formats if date_format == ISO_DATE else (ISO_DATE,)
    day = parse_optional_date(value, fmt=date_format, fallback_formats=formats)
    return day if day and day.year in _YEARS else None


def parse_month(value: Any, date_format: str = ISO_DATE) -> tuple[int, int] | None:
    """Read 2026-07, 07/2026, Jul-2026, July 2026, Jul-26 or a full date as (year, month)."""
    text = str("" if value is None else value).strip()
    year = month = 0
    if match := re.fullmatch(r"(\d{4})(?:[-/. ](\d{1,2})|(\d{2}))", text):
        year, month = int(match[1]), int(match[2] or match[3])
    elif match := re.fullmatch(r"(\d{1,2})[-/. ](\d{4})", text):
        year, month = int(match[2]), int(match[1])
    elif match := re.fullmatch(r"([A-Za-z]+)\.?[-/ ,']*(\d{4}|\d{2})", text):
        name = match[1].lower()
        if name in _MONTH_NAMES or name in _LONG_MONTHS:
            year = int(match[2]) + (2000 if len(match[2]) == 2 else 0)
            month = _MONTH_NAMES[name[:3]]
    elif match := re.fullmatch(r"(\d{4})[-/ ]([A-Za-z]+)", text):
        name = match[2].lower()
        if name in _MONTH_NAMES or name in _LONG_MONTHS:
            year, month = int(match[1]), _MONTH_NAMES[name[:3]]
    elif day := parse_day(text, date_format):
        year, month = day.year, day.month
    return (year, month) if year in _YEARS and 1 <= month <= 12 else None


def period_label(value: Any, date_format: str = ISO_DATE) -> str:
    """Give one spelling to equal periods: Jul-2026 and 2026-07, Q3 2026 and 2026-Q3. Other labels keep their text."""
    text = re.sub(r"\s+", " ", str("" if value is None else value).strip()).upper()
    if month := parse_month(text, date_format):
        return f"{month[0]}-{month[1]:02d}"
    if match := re.fullmatch(r"(\d{4})[-/ ]?Q([1-4])", text):
        return f"{match[1]}-Q{match[2]}"
    if match := re.fullmatch(r"Q([1-4])[-/ ]?(\d{4})", text):
        return f"{match[2]}-Q{match[1]}"
    return text


def period_last_day(label: str) -> date | None:
    """Return the last day of a normalised month or calendar-quarter label."""
    if match := re.fullmatch(r"(\d{4})-Q([1-4])", label):
        year, month = int(match[1]), int(match[2]) * 3
        return month_end(year, month) if year in _YEARS else None
    parsed = parse_month(label)
    return month_end(*parsed) if parsed else None


def month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def add_months(day: date, months: int) -> date:
    """Move by whole months. A month-end stays a month-end."""
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    last = monthrange(year, month)[1]
    at_end = day.day == monthrange(day.year, day.month)[1]
    return date(year, month, last if at_end else min(day.day, last))


# Limitations and findings

def row_reference(row: Row) -> str:
    source, number = row.get("_source_file") or row.get("file"), row.get("_source_row") or row.get("row")
    return " ".join(part for part in (str(source or ""), f"row {number}" if number else "") if part) or "an unnumbered row"


def _name_rows(rows: Sequence[Row], limit: int = 5) -> str:
    names = list(dict.fromkeys(row_reference(row) for row in rows))
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


class Limitations:
    """Collect what could not be checked. Row-level gaps are counted into one sentence."""

    def __init__(self) -> None:
        self._messages: list[str] = []
        self._rows: dict[tuple[str, str], list[Row]] = {}
        self._values: dict[tuple[str, str], list[str]] = {}

    def add(self, message: str) -> None:
        if message not in self._messages:
            self._messages.append(message)

    def row(self, code: str, text: str, row: Row, value: Any = None) -> None:
        """Count a row under one message: '<code>: <count> <text> (values; source rows).'"""
        self._rows.setdefault((code, text), []).append(row)
        shown = str("" if value is None else value).strip()
        values = self._values.setdefault((code, text), [])
        if shown and shown not in values:
            values.append(shown)

    def as_list(self) -> list[dict[str, str]]:
        counted = []
        for (code, text), rows in self._rows.items():
            values = self._values[(code, text)]
            shown = ", ".join(f"'{value}'" for value in values[:10]) + (f" and {len(values) - 10} more" if len(values) > 10 else "")
            head, _, advice = text.partition(" | ")
            detail = "; ".join(part for part in (shown, _name_rows(rows)) if part)
            counted.append(f"{code}: {len(rows)} {head} ({detail})." + (f" {advice}" if advice else ""))
        return [{"detail": message} for message in (*self._messages, *counted)]


class FindingsBuilder:
    """Number findings and add the fields every country finding shares."""

    def __init__(self, prefix: str, jurisdiction: str, currency: str) -> None:
        self.findings: list[dict[str, Any]] = []
        self._prefix, self._jurisdiction, self._currency = prefix, jurisdiction, currency

    def add(self, kind: str, severity: str, calculation: str, rows: Sequence[Row] | Sequence[tuple[Row, str]],
            alternatives: list[str], *, amount: Decimal | None = None, **fields: Any) -> dict[str, Any]:
        """Record a finding citing its evidence rows. Leave amount out when another finding already carries it."""
        pairs: list[tuple[Row, str]] = [item if isinstance(item, tuple) else (item, "") for item in rows]
        finding: dict[str, Any] = {
            "id": f"{self._prefix}-{len(self.findings) + 1:03d}", "kind": kind, "severity": severity,
            "jurisdiction": self._jurisdiction, "review_status": REVIEW_STATUS, "currency": self._currency, **fields,
            "calculation": calculation, "citations": [make_citation(row, note) for row, note in pairs[:MAX_CITATIONS]],
            "alternative_explanations": alternatives,
        }
        if len(pairs) > MAX_CITATIONS:
            finding["evidence_rows_not_listed"] = len(pairs) - MAX_CITATIONS
        self.findings.append(finding)
        if amount is not None:
            self.set_amount(finding, amount)
        return finding

    def set_amount(self, finding: dict[str, Any], amount: Decimal) -> None:
        finding["excess_amount"] = fmt_report_amount(amount, self._currency)


Lines = Sequence[tuple[Row, Decimal]]
Groups = list[tuple[str, list[Row]]]


@dataclass(frozen=True)
class Settled:
    """A difference after rows that repeat another row were weighed."""

    gap: Decimal
    closed: bool
    # Copies left out because a whole file, or a whole company and period, was loaded again.
    reloaded: Groups
    # Other copies left out: payments that may have been made twice, and any other repeated lines.
    payments: Groups
    lines: Groups
    note: str
    # What was overpaid if the repeated payments are real.
    overpaid: Decimal
    amounts: dict[int, Decimal]

    @property
    def left_out(self) -> Groups:
        return [*self.reloaded, *self.payments, *self.lines]

    @property
    def ids(self) -> set[int]:
        return {id(row) for _, rows in self.left_out for row in rows}


@dataclass
class _Question:
    """Repeated rows that one question covers, with the comparisons they affect."""

    rows: dict[int, Row] = field(default_factory=dict)
    places: dict[str, bool] = field(default_factory=dict)
    amounts: dict[int, Decimal] = field(default_factory=dict)
    # Keyed by the rows, because one payment can appear in two comparisons.
    overpaid: dict[frozenset[int], Decimal] = field(default_factory=dict)


class RepeatedFiles:
    """Decide whether repeated rows belong in a comparison, and ask about each repeated file, payment or line."""

    def __init__(self, findings: FindingsBuilder, files: Iterable[Sequence[Row]], show: Callable[[Decimal], str],
                 payees: dict[str, Callable[[Row], str]]) -> None:
        """Payees names the sides that hold payments and says who each payment went to."""
        self._findings, self._show, self._payees = findings, show, payees
        self._reloaded = {number for rows in files for number in reloaded_copies(rows)}
        self._asked: dict[tuple[str, str, str, str], _Question] = defaultdict(_Question)

    def check_scope(self, scope: Scope) -> None:
        """Notice one company and period that was loaded again inside a file that was not."""
        for rows in (scope.left, scope.right):
            if not any(id(row) in self._reloaded for row in rows):
                self._reloaded |= reloaded_copies(rows)

    def _same_payment(self, name: str, row: Row) -> bool:
        """One payment number on two rows is one payment listed twice."""
        return name in self._payees and first_supplied(row, "payment_id", "transaction_id") is not None

    def weigh(self, gap: Decimal, sides: Sequence[tuple[str, Lines]], tolerance: Decimal, group: Callable[[Row], str] = lambda row: "") -> Settled:
        """Leave out the copies that are probably not real, and return the difference that remains.

        Each side holds its rows with the amount each one adds to the difference. Copies from a second load
        are left out unless more groups agree with them. Any other copy is judged inside its own group, such
        as one employee: it stays when the group agrees with it, and otherwise the smaller difference is used.
        """
        amounts = {id(row): amount for _, lines in sides for row, amount in lines}
        groups = {id(row): group(row) for _, lines in sides for row, _ in lines}
        copies: Groups = [(name, exact_copies(row for row, _ in lines)) for name, lines in sides]
        start: dict[str, Decimal] = defaultdict(lambda: _ZERO, {"": gap - sum(amounts.values(), _ZERO)})
        for number, amount in amounts.items():
            start[groups[number]] += amount

        def total(rows: Iterable[Row]) -> Decimal:
            return sum((amounts[id(row)] for row in rows), _ZERO)

        def without(chosen: Sequence[list[Row]]) -> dict[str, Decimal]:
            gaps = dict(start)
            for rows in chosen:
                for row in rows:
                    gaps[groups[id(row)]] -= amounts[id(row)]
            return gaps

        def agreement(chosen: Sequence[list[Row]]) -> tuple[int, int]:
            return sum(abs(value) <= tolerance for value in without(chosen).values()), sum(map(len, chosen))

        loads = [[row for row in rows if id(row) in self._reloaded] for _, rows in copies]
        reload = max(product(*(([], rows) if rows else ([],) for rows in loads)), key=agreement)
        gaps = without(reload)
        dropped = {id(row) for rows in reload for row in rows}
        rest = {name: [row for row in rows if id(row) not in dropped] for name, rows in copies}
        left_out: dict[str, list[Row]] = {name: [] for name in rest}
        overpaid = _ZERO
        # When everything counted together agrees, the copies are real and any difference is between people.
        for key in sorted({groups[id(row)] for rows in rest.values() for row in rows}) if abs(sum(gaps.values(), _ZERO)) > tolerance else []:
            mine = [(name, sorted((row for row in rows if groups[id(row)] == key), key=lambda row: not self._same_payment(name, row))) for name, rows in rest.items()]
            certain = [sum(self._same_payment(name, row) for row in rows) for name, rows in mine]

            best = _best_cuts(gaps[key], [[amounts[id(row)] for row in rows] for _, rows in mine], certain, tolerance)
            for (name, rows), cut in zip(mine, best):
                left_out[name] += rows[:cut]
                gaps[key] -= total(rows[:cut])
            for (name, rows), cut in zip(mine, best):
                paid = total(row for row in rows[:cut] if name in self._payees and not self._same_payment(name, row))
                over = gaps[key] + paid if paid > 0 else -(gaps[key] + paid)
                overpaid += max(min(abs(paid), over), _ZERO)
        final = sum(gaps.values(), _ZERO)
        closed = abs(final) <= tolerance
        again = [(name, rows) for (name, _), rows in zip(sides, reload) if rows]
        single = [(name, rows) for name, rows in left_out.items() if rows]
        gone = {id(row) for rows in left_out.values() for row in rows}
        counted = [(name, kept) for name, rows in rest.items() if (kept := [row for row in rows if id(row) not in gone])]
        note = ""
        if again and not closed:
            note += (f" The files also contain {_count_rows(again)}. A file was probably loaded twice, so those rows were left out."
                     f" With them the difference would be {self._show(abs(final + sum((total(rows) for _, rows in again), _ZERO)))}.")
        if single and not closed:
            note += (f" The files contain {_count_rows(single)}. They were left out."
                     f" With them the difference would be {self._show(abs(final + sum((total(rows) for _, rows in single), _ZERO)))}. Check whether they are real.")
        if counted and not closed:
            note += (f" The files contain {_count_rows(counted)}. They were counted."
                     f" Without them the difference would be {self._show(abs(final - sum((total(rows) for _, rows in counted), _ZERO)))}. Check whether they are real.")
        payments = [(name, found) for name, rows in single if name in self._payees and (found := [row for row in rows if not self._same_payment(name, row)])]
        others = [(name, found) for name, rows in single if (found := [row for row in rows if name not in self._payees or self._same_payment(name, row)])]
        return Settled(final, closed, again, payments, others, note, overpaid, amounts)

    def ask(self, kind: str, settled: Settled, where: str) -> None:
        """Remember which comparison the left-out rows belong to."""
        for topic, groups in (("file", settled.reloaded), ("payment", settled.payments), ("line", settled.lines)):
            for name, rows in groups:
                for row in rows:
                    question = self._asked[(topic, kind, name, "" if topic == "payment" else _source(row))]
                    question.rows[id(row)] = row
                    question.amounts[id(row)] = abs(settled.amounts[id(row)])
                    question.places[where] = question.places.get(where, True) and settled.closed
                if topic == "payment":
                    numbers = frozenset(map(id, rows))
                    question.overpaid[numbers] = max(question.overpaid.get(numbers, _ZERO), settled.overpaid)

    def report(self) -> None:
        for (topic, kind, name, source), question in self._asked.items():
            rows, listed = list(question.rows.values()), list(question.places)
            affected = "; ".join(listed[:10]) + (f"; and {len(listed) - 10} more" if len(listed) > 10 else "")
            outcome = "Without them the figures agree." if all(question.places.values()) else "They were left out of those comparisons, and any difference that remains is reported separately."
            shown = source or f"the {name} file"
            found = f"It contains {_count_rows([(name, rows)])}"
            evidence = [(row, "repeats another row exactly") for row in rows]
            fields: dict[str, Any] = {"status": "insufficient_evidence", "repeated_rows": len(rows), "affected": listed}
            if topic == "file":
                self._findings.add(
                    kind, "low", f"Was {shown} loaded twice? {found}. They affect: {affected}. {outcome}"
                    " If the file was loaded twice, load it once and run this again. If the rows are real and separate, the totals do not agree and need a closer look.",
                    evidence, ["The rows are real and separate, and the other file is incomplete."], repeated_file=shown, **fields)
            elif topic == "payment":
                by_payee: dict[str, Decimal] = defaultdict(lambda: _ZERO)
                for row in rows:
                    by_payee[self._payees[name](row)] += question.amounts[id(row)]
                payees = list(by_payee)
                details = ", ".join(f"{payee} {self._show(amount)}" for payee, amount in list(by_payee.items())[:10]) + (f" and {len(payees) - 10} more" if len(payees) > 10 else "")
                overpaid = sum(question.overpaid.values(), _ZERO)
                self._findings.add(
                    kind, "medium", f"Was this paid twice? {details}. The records contain {_count_rows([(name, rows)])}. They affect: {affected}. {outcome}"
                    f" If the money left the bank twice, {self._show(overpaid)} was overpaid. Check the bank statement, and ask for it back if so. If it left once, remove the repeated row and run this again.",
                    evidence, ["The payment was made once and the export lists it twice.", "The payments are real and separate, and the other file is incomplete."],
                    amount=overpaid if overpaid else None, paid_twice_to=payees, **fields)
            else:
                worth = self._show(sum(question.amounts.values(), _ZERO))
                self._findings.add(
                    kind, "low", f"Are the repeated rows in {shown} real? {found}, worth {worth}. They affect: {affected}. {outcome}"
                    " Two equal lines can both be real, so check the documents. If a row was entered by mistake, remove it and run this again.",
                    evidence, ["The rows are real and separate, and the other file is incomplete."], repeated_lines_in=shown, **fields)


def _best_cuts(gap: Decimal, sides: Sequence[Sequence[Decimal]], certain: Sequence[int], tolerance: Decimal) -> tuple[int, ...]:
    """Say how many repeated rows to leave out of each side: the fewest that agree, or else the smallest difference.

    Certain counts the rows, listed first, that are surely not a second payment. They stay only when that makes the figures agree.
    """
    def rank(cuts: Sequence[int]) -> tuple[int, Decimal, int]:
        size = abs(gap - sum((sum(values[:cut], _ZERO) for values, cut in zip(sides, cuts)), _ZERO))
        return (0, _ZERO, sum(cuts)) if size <= tolerance else (1 + any(cut < least for cut, least in zip(cuts, certain)), size, sum(cuts))

    # A long list is taken whole or not at all, which keeps the number of combinations small.
    return min(product(*(range(len(values) + 1) if len(values) <= 10 else sorted({0, least, len(values)}) for values, least in zip(sides, certain))), key=rank)


def _source(row: Row) -> str:
    return str(row.get("_source_file") or row.get("file") or "")


def _count_rows(groups: Sequence[tuple[str, Sequence[Row]]]) -> str:
    return " and ".join(f"{len(rows)} {name} row(s) that repeat another row exactly ({_name_rows(rows)})" for name, rows in groups)


@dataclass
class RecordReader:
    """Read amounts and dates from rows and report every supplied value that cannot be used."""

    prefix: str
    currency: str
    limits: Limitations
    date_format: str = ISO_DATE
    fallback_formats: tuple[str, ...] = DAY_FIRST_FORMATS
    _reported: set[tuple[int, str]] = field(default_factory=set)
    _credits: set[int] = field(default_factory=set)

    def _unreadable(self, code: str, text: str, row: Row, name: str, value: Any) -> None:
        if (id(row), name) not in self._reported:
            self._reported.add((id(row), name))
            self.limits.row(f"{self.prefix}_{code}", text, row, value)

    def money(self, row: Row, *fields: str) -> Decimal | None:
        """Return an exact amount. A missing, unreadable or impossibly large amount stays None. Another currency is refused."""
        value = first_supplied(row, *fields)
        if value is None:
            return None
        require_amount_currency(value, self.currency, fields[0])
        try:
            amount = parse_decimal(value, field_name=fields[0])
        except (FinDataError, TypeError):
            amount = None
        if amount is None or int(amount.as_tuple().exponent) < _FINEST_EXPONENT:
            self._unreadable("amount_unreadable", f"{fields[0]} value(s) could not be read as a number and were treated as unknown", row, fields[0], str(value)[:40])
            return None
        if amount and amount.adjusted() >= _LARGEST_EXPONENT:
            self._unreadable("amount_too_large", f"{fields[0]} value(s) are too large to be real and were treated as unknown", row, fields[0], str(value)[:40])
            return None
        # A zero such as 0E+400 has no size, but rounding it later would fail.
        return amount if amount else _ZERO

    @staticmethod
    def is_credit(row: Row) -> bool:
        """Say whether the row is labelled as a credit note, reversal or refund."""
        return is_credit_or_reversal(row, Decimal(1)) or "credit_note" in token(first_supplied(row, *SIDE_FIELDS))

    def signed(self, row: Row, amount: Decimal | None) -> Decimal | None:
        """A credit note reduces the total, whichever sign the export uses."""
        if amount is None or amount <= 0 or not self.is_credit(row):
            return amount
        if id(row) not in self._credits:
            self._credits.add(id(row))
            self.limits.row(f"{self.prefix}_credit_note_sign", "credit note or refund row(s) show positive amounts and were read as reductions | Confirm that.", row)
        return -amount

    def claimed(self, row: Row, *vat_fields: str) -> Decimal | None:
        """VAT reclaimed on a purchase. The VAT charged is used when no reclaimed figure is given."""
        fields = CLAIMED_FIELDS if first_supplied(row, *CLAIMED_FIELDS) is not None else vat_fields
        return self.signed(row, self.money(row, *fields))

    def day(self, row: Row, *fields: str) -> date | None:
        value = first_supplied(row, *fields)
        day = parse_day(value, self.date_format, self.fallback_formats)
        if value is not None and day is None:
            self._unreadable("date_unreadable", f"{fields[0]} value(s) could not be read as a date, so checks that need them were not run"
                             " | Use YYYY-MM-DD, or pass the file's format with --date-format.", row, fields[0], value)
        return day

    def month(self, row: Row, *fields: str) -> tuple[int, int] | None:
        return parse_month(first_supplied(row, *fields), self.date_format)

    def period(self, row: Row, *fields: str) -> str:
        return period_label(first_supplied(row, *fields), self.date_format)


# Companies

_ENTITY_IDS = ("entity_id", "legal_entity_id", "company_id")
_ENTITY_NAMES = ("entity", "entity_name", "legal_entity", "company_name", "company")


def clean_name(value: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[.,']", "", str(value))).strip().casefold()


def _company_id(value: Any) -> str:
    return re.sub(r"[.,']", "", same_id(value))


class EntityIndex:
    """Give one key to one company. An ID wins; a name is linked to an ID when some row carries both.

    Legal suffixes are kept, because Shop LLC and Shop FZE can be different companies.
    """

    def __init__(self, rows: Iterable[Row]) -> None:
        ids_of_name: dict[str, set[str]] = defaultdict(set)
        self._labels: dict[str, str] = {}
        named: set[str] = set()
        rows = list(rows)
        for row in rows:
            identity, name = first_supplied(row, *_ENTITY_IDS), first_supplied(row, *_ENTITY_NAMES)
            if identity is not None and name is not None:
                ids_of_name[clean_name(name)].add(_company_id(identity))
        self._id_of_name = {name: next(iter(ids)) for name, ids in ids_of_name.items() if len(ids) == 1}
        for row in rows:
            key, name = self.key(row), first_supplied(row, *_ENTITY_NAMES)
            shown = name if name is not None else first_supplied(row, *_ENTITY_IDS)
            if key and (key not in self._labels or (name is not None and key not in named)):
                self._labels[key] = str(shown).strip()
                if name is not None:
                    named.add(key)

    def key(self, row: Row) -> str | None:
        identity, name = first_supplied(row, *_ENTITY_IDS), first_supplied(row, *_ENTITY_NAMES)
        if identity is not None:
            return f"id:{_company_id(identity)}"
        if name is None:
            return None
        linked = self._id_of_name.get(clean_name(name))
        return f"id:{linked}" if linked else f"name:{clean_name(name)}"

    def label(self, key: str | None) -> str:
        return self._labels.get(key or "", "")

    def similar_names(self) -> list[tuple[str, str]]:
        """List companies kept apart although their names look alike and no ID separates them."""
        keys = sorted(self._labels)[:200]
        return [
            (self._labels[left], self._labels[right])
            for index, left in enumerate(keys) for right in keys[index + 1:]
            if (left.startswith("name:") or right.startswith("name:"))
            and name_similarity(self._labels[left], self._labels[right]) >= 0.9
        ]


@dataclass
class Scope:
    """Rows of two files for one company, registration and period."""

    entity: str | None
    label: str
    registration: str
    period: str
    left: list[Row]
    right: list[Row]


def _fill_single(keys: list[str | None]) -> list[str] | None:
    """Blank keys join the only key present. With several keys a blank one is ambiguous, so return None."""
    known = {key for key in keys if key}
    if len(known) > 1 and None in keys:
        return None
    only = next(iter(known), "")
    return [key or only for key in keys]


def pair_scopes(
    left: Sequence[Row], right: Sequence[Row], *, entities: EntityIndex, reader: RecordReader, topic: str,
    period_fields: tuple[str, ...], registration_fields: tuple[str, ...] = (),
) -> Iterator[Scope]:
    """Split two files into like-for-like scopes. Different companies, registrations and periods are never pooled.

    A row without a company, registration or period is accepted only when nothing
    else in the group makes it ambiguous. Otherwise the comparison stops for that
    group and the limitation says why.
    """
    limits, code = reader.limits, f"{reader.prefix}_{token(topic)}"
    tagged = [(row, True) for row in left] + [(row, False) for row in right]

    def blocked(rows: list[tuple[Row, bool]], keys: list[str | None], what: str, where: str) -> None:
        blank = [row for (row, _), key in zip(rows, keys) if key is None]
        limits.add(f"{code}_{what}_unknown: {len(blank)} {topic} row(s){where} have no {what} although other rows do ({_name_rows(blank)}),"
                   f" so it is not clear where they belong. No {topic} comparison was made{where}. Fill in the {what} on every row.")

    entity_keys = [entities.key(row) for row, _ in tagged]
    filled = _fill_single(entity_keys)
    if filled is None:
        blocked(tagged, entity_keys, "company", "")
        return
    by_entity: dict[str, list[tuple[Row, bool]]] = defaultdict(list)
    for item, key in zip(tagged, filled):
        by_entity[key].append(item)
    for entity, items in sorted(by_entity.items()):
        label = entities.label(entity)
        where = f" for '{label}'" if label else ""
        raw = [first_supplied(row, *registration_fields) for row, _ in items]
        registrations = [same_registration(value) for value in raw]
        filled = _fill_single(registrations)
        if filled is None:
            blocked(items, registrations, "registration", where)
            continue
        by_registration: dict[str, list[tuple[Row, bool]]] = defaultdict(list)
        for item, key in zip(items, filled):
            by_registration[key].append(item)
        only = [sorted(key for key, members in by_registration.items() if all(is_left == side for _, is_left in members)) for side in (True, False)]
        if all(only):
            spelling = {key: str(value).strip() for key, value in zip(reversed(registrations), reversed(raw)) if key}
            shown = [", ".join(f"'{spelling.get(key, key)}'" for key in keys) for keys in only]
            limits.add(f"{code}_registration_differs: one {topic} file shows registration {shown[0]}{where} and the other shows {shown[1]}, so those rows were not compared."
                       " If they are one registration, correct the number and run this again. If not, load the matching rows for each.")
            for key in (*only[0], *only[1]):
                del by_registration[key]
        for registration, members in sorted(by_registration.items()):
            periods: list[str | None] = [reader.period(row, *period_fields) or None for row, _ in members]
            if any(periods) and None in periods:
                blocked(members, periods, "period", where)
                continue
            by_period: dict[str, list[tuple[Row, bool]]] = defaultdict(list)
            for item, period in zip(members, periods):
                by_period[period or WHOLE_FILE].append(item)
            for period, found in sorted(by_period.items()):
                yield Scope(entity or None, label, registration, period,
                            [row for row, is_left in found if is_left], [row for row, is_left in found if not is_left])


# Findings that need the same care in every country

def negative_provision(findings: FindingsBuilder, limits: Limitations, row: Row, *, kind: str, entity: str, provision: Decimal, lowest: Decimal,
                       highest: Decimal, tolerance: Decimal, show: Callable[[Decimal], str], period: str | None = None) -> bool:
    """Handle a tax provision with a minus sign. Books often show a charge that way, so it is never doubled into a gap.

    Return False when the provision is not negative, so that the ordinary test applies.
    """
    if provision >= 0:
        return False
    size = abs(provision)
    if lowest - tolerance <= size <= highest + tolerance:
        limits.add(f"{kind.removesuffix('_gap')}_sign: '{entity}' records a provision of {show(provision)}. Read as a tax charge of {show(size)}, it agrees with the estimate. Confirm that the minus sign means a charge.")
        return True
    expected = show(lowest) if lowest == highest else f"between {show(lowest)} and {show(highest)}"
    fields: dict[str, Any] = {"period": period} if period else {}
    findings.add(kind, "medium", f"'{entity}' records a tax provision of {show(provision)}, with a minus sign. The estimated tax is {expected}. Neither a charge of {show(size)} nor a credit of {show(size)} agrees with it."
                 " Confirm which sign your books use for a tax charge, then compare the figures again. No amount is given until then.",
                 [(row, f"provision={provision}")], ["Many ledgers show a tax charge as a negative figure. A tax credit or refund would also be negative."], entity=entity, status="insufficient_evidence", **fields)
    return True


@dataclass
class QuestionedVat:
    """VAT that line findings question, kept so that the return comparison does not count it twice."""

    findings: FindingsBuilder
    # Signed change to a book line's VAT that a finding already carries an amount for.
    carried: dict[int, Decimal] = field(default_factory=dict)
    # VAT on a purchase line that should perhaps not be reclaimed, with the findings that say so.
    _withheld: dict[int, tuple[Decimal, list[dict[str, Any]]]] = field(default_factory=dict)

    def settle(self, row: Row, shared: list[tuple[dict[str, Any], Decimal, Decimal, bool]]) -> None:
        """Give the largest of several findings about one line its amount. Each entry is finding, amount, correction and whether the VAT may not be reclaimable."""
        if not shared:
            return
        finding, amount, correction, _ = max(shared, key=lambda item: item[1])
        self.findings.set_amount(finding, amount)
        self.carried[id(row)] = correction
        for other, *_ in shared:
            if other is not finding:
                other["amount_counted_in"] = finding["id"]
        held = [item for item in shared if item[3]]
        if held:
            # A rate finding on the same line loses its amount too, unless it is about more VAT than was left out.
            largest = max(item[1] for item in held)
            self._withheld[id(row)] = (largest, [item[0] for item in shared if item[3] or item[1] <= largest])

    def left_out(self, rows: Iterable[Row], missing: Decimal, tolerance: Decimal, where: str) -> Decimal | None:
        """Return the questioned VAT when the return is lower than the books by exactly that much.

        The return then appears to leave it out, so its findings lose their amounts.
        """
        held = [(row, *self._withheld[id(row)]) for row in rows if id(row) in self._withheld]
        total = sum((amount for _, amount, _ in held), _ZERO)
        if not held or missing <= 0 or abs(missing - total) > tolerance:
            return None
        for row, _, found in held:
            self.carried.pop(id(row), None)
            for finding in found:
                finding.pop("excess_amount", None)
                finding.pop("amount_counted_in", None)
                finding["severity"] = "low"
                finding["left_out_of_return"] = True
                finding["calculation"] += f" {where} is lower than the books by exactly the VAT questioned here, so it appears to have been left out already and no amount is counted. Enter the VAT you reclaimed in a vat_reclaimed column to confirm that."
        return total
