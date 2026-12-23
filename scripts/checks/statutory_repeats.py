"""Find rows that say the same thing twice, for every country's rule checks.

Two rows are one record when their amounts, person and period have equal
values and nothing that both rows fill in disagrees. Number and date formats,
and columns about the export itself, do not count. When most rows of a file or
period repeat, that is one question about the file, not many findings.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial
from itertools import product
from math import gcd
from typing import Any

from checks.statutory_common import (
    ENTITY_FIELDS,
    EntityIndex,
    FindingsBuilder,
    RecordReader,
    Row,
    Scope,
    is_blank_label,
    lost_digits,
    name_rows,
    parse_day,
    row_reference,
    same_id,
    same_registration,
)
from finmath import FinDataError, first_supplied, parse_decimal

_ZERO = Decimal("0")
# Columns that describe the export or its handling, not the transaction.
_ABOUT_EXPORT = re.compile(
    r"(?:^|_)(?:batch|export|exported|exports|import|imported|load|loaded|loads|upload|uploaded|file|filename|filepath|source|system|version|extract|extracted"
    r"|note|notes|comment|comments|remark|remarks|created|updated|modified|prepared|printed|generated|timestamp|row|sr|sl|serial|sequence|seq|index)(?:_|$)|^(?:s_?no|id|evidence_role)$")
_PAYMENT_REFERENCE = re.compile(
    r"(?:payment|transaction|txn|transfer|deposit|receipt|check|cheque|confirmation|eft|payslip|voucher|invoice)_(?:id|no|number|ref|reference)|(?:bank_|payment_)?(?:ref|reference)|utr")
# A document's own number, even when the column also says where it came from.
_DOCUMENT_NUMBER = re.compile(r"(?:^|_)(?:invoice|bill|voucher|receipt|payment|transaction|txn|transfer|order|document|doc)_(?:id|no|number|ref|reference)$")
# The number of a line in a list. A second load may number its lines again, so this only separates lines of a file that was loaded once.
_LINE_NUMBER = re.compile(r"(?:(?:^|_)(?:sr|sl|serial|sequence|seq|index)(?:_(?:no|num|number|id))?$)|^(?:s_?no|id)$")
_DATE_NAME = re.compile(r"(?:^|_)(?:date|day|start|end|ending|paid_on)$")
_MOST_CANDIDATES = 20
_MOST_CHOICES = 8
_NAMES_SHOWN = 10

Names = tuple[str, ...]


@dataclass(frozen=True)
class Columns:
    """The columns of one input that say which record a row is. Each group lists the names one column can have."""

    amounts: tuple[Names, ...]
    period: Names = ()
    person: Names = ()
    # A number that belongs to one record, such as an invoice number.
    key: Names = ()
    # Other columns to compare when both rows fill them. None means every column that is not about the export.
    others: Names | None = None
    registration: Names = ()
    # How to read labels that have several spellings.
    texts: Mapping[str, Callable[[Any], Hashable]] = field(default_factory=dict)


@dataclass
class _Record:
    """What one row says, in parsed values."""

    number: int
    core: tuple[Hashable, ...]
    soft: dict[str, Hashable]
    columns: Columns

    def conflicts(self, other: _Record) -> list[str]:
        return [name for name, value in self.soft.items() if name in other.soft and other.soft[name] != value]

    def references_differ(self, other: _Record) -> bool:
        return any(name in self.columns.key or _PAYMENT_REFERENCE.fullmatch(name) or name in {"company", "registration"} for name in self.conflicts(other))


@dataclass
class Reload:
    """A file, or one company and period of it, that appears to have been loaded more than once."""

    copies: list[Row]
    # Rows that are two versions of one record, in the order they were loaded.
    versions: list[list[Row]]
    # Rows found in only one of the loads.
    alone: list[Row]

    @property
    def changed(self) -> bool:
        return bool(self.versions or self.alone)


class SameRows:
    """Know which rows of each input repeat another row, and which files or periods were loaded again."""

    def __init__(self, reader: RecordReader, entities: EntityIndex, files: Mapping[str, tuple[Sequence[Row], Columns]], mask: Callable[[Any], str] = str) -> None:
        """Every row must be its own object. Mask hides personal numbers when a differing value is shown."""
        self._reader, self._entities, self._mask = reader, entities, mask
        self._records: dict[int, _Record] = {}
        self._reload_of: dict[int, Reload] = {}
        self._copies: set[int] = set()
        self._versions: dict[int, list[Row]] = {}
        self._older_reported: set[int] = set()
        self._split = 0
        for rows, columns in files.values():
            self._number(rows, columns)
            if self._note(rows):
                continue
            periods: dict[Hashable, list[Row]] = defaultdict(list)
            for row in rows:
                periods[(entities.key(row), reader.period(row, *columns.period))].append(row)
            for found in periods.values() if len(periods) > 1 else ():
                self._note(found)
            self._separate_lines(rows)

    def _separate_lines(self, rows: Sequence[Row]) -> None:
        """Lines that a file numbers differently are separate records, unless they share a document number or the file was loaded again."""
        numbers: dict[tuple[Hashable, tuple[tuple[str, str], ...]], int] = {}
        first: dict[Hashable, tuple[tuple[str, str], ...]] = {}
        for row in rows:
            line = tuple((name, str(value).strip()) for name, value in sorted(row.items()) if _LINE_NUMBER.search(name) and not is_blank_label(value))
            if not line or id(row) in self._reload_of:
                continue
            record = self._records[id(row)]
            if any(name in record.columns.key or _PAYMENT_REFERENCE.fullmatch(name) or _DOCUMENT_NUMBER.search(name) for name in record.soft):
                continue  # The document's own number already says whether it is the same record.
            if first.setdefault(record.number, line) != line:
                record.number = numbers.setdefault((record.number, line), -1 - self._split - len(numbers))
        self._split += len(numbers)

    # Reading a row

    def _amount(self, value: Any) -> Hashable:
        if value is None:
            return None
        try:
            return parse_decimal(str(value) if isinstance(value, float) else value)
        except (FinDataError, TypeError):
            return str(value).strip().casefold()

    def _soft(self, row: Row, columns: Columns) -> dict[str, Hashable]:
        """Read the columns that only count when both rows fill them.

        A damaged number or unreadable date is stored under another name. It then differs from
        another unreadable value, but not from a readable one.
        """
        core = {name for group in (*columns.amounts, columns.person, columns.period) for name in group}
        soft: dict[str, Hashable] = {}
        for name, value in row.items():
            if name.startswith("_") or name in core or name in ENTITY_FIELDS or name in columns.registration or name == "currency" or is_blank_label(value):
                continue
            if columns.others is None:
                if _ABOUT_EXPORT.search(name) and name not in columns.key and not _DOCUMENT_NUMBER.search(name):
                    continue
            elif name not in columns.others and not _PAYMENT_REFERENCE.fullmatch(name):
                continue
            if name in columns.texts:
                soft[name] = columns.texts[name](value)
            elif day := parse_day(value, self._reader.date_format, self._reader.fallback_formats):
                soft[name] = day
            elif _DATE_NAME.search(name) or lost_digits(value):
                soft[f"{name}?"] = str(value).strip()
            else:
                amount = self._amount(value)
                soft[name] = amount if isinstance(amount, Decimal) else same_id(value)
        # A month typed as its first day is still that month. Two different days in it are two records.
        if day := parse_day(first_supplied(row, *columns.period), self._reader.date_format, self._reader.fallback_formats):
            soft["period day"] = day
        if company := self._entities.key(row):
            soft["company"] = company
        registration = first_supplied(row, *columns.registration)
        if (number := same_registration(registration)) and not lost_digits(registration):
            soft["registration"] = number
        return soft

    def _number(self, rows: Sequence[Row], columns: Columns) -> None:
        """Give rows that say the same thing one number. Rows that say most are placed first, so a blank cannot join two different references."""
        read = []
        for row in rows:
            person = first_supplied(row, *columns.person)
            core = (same_id(person) if person is not None else "", self._reader.period(row, *columns.period), *(self._amount(first_supplied(row, *names)) for names in columns.amounts))
            read.append((row, core, self._soft(row, columns)))
        known: dict[tuple[Hashable, ...], dict[frozenset[str], _Pattern]] = defaultdict(dict)
        for row, core, soft in sorted(read, key=lambda item: -len(item[2])):
            patterns, names = known[core], frozenset(soft)
            number = patterns[names].find(soft) if names in patterns else None
            if number is None:
                number = next((found for pattern in patterns.values() if (found := pattern.find(soft)) is not None), None)
            if number is None:
                number = len(self._records)
                patterns.setdefault(names, _Pattern(names)).add(number, soft)
            self._records[id(row)] = _Record(number, core, soft, columns)

    # Repeated rows

    def record(self, row: Row) -> Hashable:
        found = self._records.get(id(row))
        return found.number if found else ("row", id(row))

    def _filled(self, row: Row) -> int:
        found = self._records.get(id(row))
        return len(found.soft) if found else 0

    def _members(self, rows: Iterable[Row]) -> dict[Hashable, list[Row]]:
        """Group rows by record. The row that says most comes first in its group."""
        members: dict[Hashable, list[Row]] = defaultdict(list)
        for row in rows:
            members[self.record(row)].append(row)
        return {number: sorted(found, key=lambda row: -self._filled(row)) for number, found in members.items()}

    def copies(self, rows: Iterable[Row]) -> list[Row]:
        """Return each row that repeats another row. The fullest row of each group is not a copy."""
        rows = list(rows)
        extra = {id(row) for found in self._members(rows).values() for row in found[1:]}
        return [row for row in rows if id(row) in extra]

    def without_copies(self, rows: Iterable[Row]) -> list[Row]:
        rows = list(rows)
        extra = {id(row) for row in self.copies(rows)}
        return [row for row in rows if id(row) not in extra]

    def current(self, rows: Iterable[Row]) -> list[Row]:
        """Keep one row for each record. Of two versions in a file loaded again, keep the one loaded last and say so."""
        rows = self.without_copies(rows)
        present = {id(row) for row in rows}
        older = {id(row) for row in rows if (versions := self._versions.get(id(row))) and any(id(later) in present for later in versions[self._place(versions, row) + 1:])}
        for row in rows:
            if id(row) in older and id(row) not in self._older_reported:
                self._older_reported.add(id(row))
                self._reader.limits.row(f"{self._reader.prefix}_second_version", "row(s) have a later version in a file that was probably loaded twice, so only the later version was tested row by row"
                                        " | Keep only the final version of each row and run this again.", row)
        return [row for row in rows if id(row) not in older]

    @staticmethod
    def _place(versions: Sequence[Row], row: Row) -> int:
        return next(index for index, version in enumerate(versions) if version is row)

    # Files loaded again

    def _note(self, rows: Sequence[Row]) -> bool:
        reload = self.find_reload(rows)
        if reload is None:
            return False
        for row in (*rows, *reload.copies):
            self._reload_of[id(row)] = reload
        self._copies |= {id(row) for row in reload.copies}
        for versions in reload.versions:
            for row in versions:
                self._versions[id(row)] = versions
        return True

    def notice(self, rows: Sequence[Row]) -> None:
        """Look at one comparison for a second load that the file as a whole did not show."""
        if not any(id(row) in self._reload_of for row in rows):
            self._note(rows)

    def is_reloaded(self, row: Row) -> bool:
        return id(row) in self._copies

    def reload(self, row: Row) -> Reload | None:
        return self._reload_of.get(id(row))

    def versions(self, row: Row) -> list[Row] | None:
        return self._versions.get(id(row))

    def find_reload(self, rows: Sequence[Row]) -> Reload | None:
        """Say whether most of these rows were loaded again, and which rows changed between the loads.

        A record that really occurs twice in each load keeps both rows. One row that appears twice is not enough to tell.
        """
        members = self._members(rows)
        repeated = [len(found) for found in members.values() if len(found) > 1]
        if not repeated:
            return None
        loads = gcd(*(len(found) for found in members.values()))
        if loads < 2:
            loads = Counter(repeated).most_common(1)[0][0]
        full = [found for found in members.values() if len(found) >= loads]
        short = [found for found in members.values() if len(found) < loads]
        if len(short) > 3 * len(full):
            return None
        versions, alone = self._pair(rows, full, short, loads)
        whole = len(full) + len(versions)
        if whole < 2 or len(full) <= len(versions) or (alone and 2 * len(alone) > whole - 2):
            return None
        copies = [row for found in full for row in found[-(-len(found) // loads):]]
        copies += [row for pair in versions for found in pair for row in found[1:]]
        return Reload(copies, [[found[0] for found in pair] for pair in versions], [row for found in alone for row in found])

    def _pair(self, rows: Sequence[Row], full: list[list[Row]], short: list[list[Row]], loads: int) -> tuple[list[list[list[Row]]], list[list[Row]]]:
        """Match records that are missing from a load with the record that replaced them."""
        position = {id(row): index for index, row in enumerate(rows)}
        first_ends = max(min(position[id(row)] for row in found) for found in full)
        second_starts = min(max(position[id(row)] for row in found) for found in full)
        waiting = sorted(short, key=lambda found: position[id(found[0])])
        pairs: list[list[list[Row]]] = []
        done: set[int] = set()

        def fits(left: list[Row], right: list[Row]) -> bool:
            if len(left) + len(right) != loads or self._records[id(left[0])].references_differ(self._records[id(right[0])]):
                return False
            # When the loads follow each other in the file, one version must come from each. A person and period are clear enough without that.
            return bool(self._records[id(left[0])].columns.person) or first_ends > second_starts or (position[id(left[0])] < second_starts and position[id(right[0])] > first_ends)

        def match(signature: Callable[[_Record], Hashable | None], most: int | None) -> None:
            """Pair records with one signature. Without a limit on differences, only a signature shared by exactly two is clear."""
            buckets: dict[Hashable, list[list[Row]]] = defaultdict(list)
            for found in waiting:
                if id(found[0]) not in done and (key := signature(self._records[id(found[0])])) is not None:
                    buckets[key].append(found)
            for bucket in buckets.values():
                if most is None and len(bucket) != 2:
                    continue
                for index, left in enumerate(bucket):
                    for right in bucket[index + 1:index + 1 + _MOST_CANDIDATES]:
                        if {id(left[0]), id(right[0])} & done or not fits(left, right):
                            continue
                        if most is None or len(self.differences(left[0], right[0])) <= most:
                            pairs.append([left, right])
                            done.update((id(left[0]), id(right[0])))
                            break

        amounts = len(self._records[id(rows[0])].columns.amounts)
        match(lambda record: record.core, 1)
        for place in range(2, amounts + 2):
            match(partial(self._without_amount, place), 1)
        match(self._own_key, None)
        return pairs, [found for found in waiting if id(found[0]) not in done]

    @staticmethod
    def _without_amount(place: int, record: _Record) -> Hashable:
        return (*record.core[:place], *record.core[place + 1:])

    @staticmethod
    def _own_key(record: _Record) -> Hashable | None:
        """Return what names this record whatever its figures are: its own number, or a person and period."""
        numbers = tuple(record.soft[name] for name in record.columns.key if name in record.soft)
        if numbers:
            return ("number", record.core[0], *numbers)
        return ("person", *record.core[:2]) if record.columns.person and record.core[0] and not record.columns.key else None

    def differences(self, left: Row, right: Row) -> list[str]:
        """List the columns in which two rows differ, with both values as written."""
        one, two = self._records[id(left)], self._records[id(right)]

        def shown(names: Names) -> str:
            name = next((name for row in (left, right) for name in names if first_supplied(row, name) is not None), names[0])
            return f"{name} {' / '.join(self._mask(str(value).strip() if (value := first_supplied(row, *names)) is not None else 'blank') for row in (left, right))}"

        groups = [names for index, names in enumerate(one.columns.amounts, start=2) if one.core[index] != two.core[index]]
        groups += [one.columns.period] if one.core[1] != two.core[1] else []
        groups += [(name.removesuffix("?"),) for name in one.conflicts(two)]
        return [shown(names) for names in groups]

    def describe(self, reload: Reload) -> list[str]:
        """Name the rows that changed between two loads."""
        lines = [f"{row_reference(older)} and {row_reference(newer)} ({'; '.join(self.differences(older, newer))})" for older, newer in reload.versions]
        return lines + [f"{row_reference(row)} (in one load only)" for row in reload.alone]

    def uncertain(self, rows: Sequence[Row], amount: Callable[[Row], Decimal], slot: Callable[[Row], Hashable] | None = None) -> tuple[set[int], list[str]]:
        """Return the id() of each row that may not add anything new to a yearly total, and what differs between versions.

        These are copies, the larger of two versions, and, when a slot such as the month is given,
        rows from only one of two loads and the larger of two nearly equal rows in a slot that normally has one.
        """
        found = {id(row) for row in self.copies(rows)}
        present = {id(row): row for row in rows}
        for row in rows:
            if versions := [version for version in self._versions.get(id(row), ()) if id(version) in present]:
                lowest = min(versions, key=amount)
                found |= {id(version) for version in versions if version is not lowest}
        if slot is None:
            return found, []
        reloads = {id(reload): reload for row in rows if (reload := self._reload_of.get(id(row)))}
        changes = [text for reload in reloads.values() for text in self.describe(reload)]
        for row in rows:
            if (reload := self._reload_of.get(id(row))) and any(row is other for other in reload.alone):
                found.add(id(row))
        slots: dict[Hashable, list[Row]] = defaultdict(list)
        for row in rows:
            if id(row) not in found:
                slots[slot(row)].append(row)
        shared = [lines for lines in slots.values() if len(lines) > 1]
        if 2 * len(shared) < len(slots):
            for lines in shared:
                if len(lines) != 2:
                    continue
                low, high = sorted(lines, key=amount)
                if amount(low) > 0 and amount(low) >= amount(high) * Decimal("0.8") and not self._records[id(low)].conflicts(self._records[id(high)]):
                    found.add(id(high))
                    changes.append(f"{row_reference(lines[0])} and {row_reference(lines[1])} ({'; '.join(self.differences(*lines))})")
        return found, changes


class _Pattern:
    """Records that fill the same optional columns, found by the columns another row shares with them."""

    def __init__(self, names: frozenset[str]) -> None:
        self._names = names
        self._members: list[tuple[int, dict[str, Hashable]]] = []
        self._found: dict[Names, dict[tuple[Hashable, ...], deque[int]]] = {}

    def add(self, number: int, soft: dict[str, Hashable]) -> None:
        self._members.append((number, soft))
        for shared, index in self._found.items():
            index[tuple(soft[name] for name in shared)].append(number)

    def find(self, soft: dict[str, Hashable]) -> int | None:
        shared = tuple(sorted(self._names & soft.keys()))
        index = self._found.get(shared)
        if index is None:
            index = self._found[shared] = defaultdict(deque)
            for number, member in self._members:
                index[tuple(member[name] for name in shared)].append(number)
        matching = index.get(tuple(soft[name] for name in shared))
        if not matching:
            return None
        # Several records can fit a row that says less. Take turns, so that each gets its own copy.
        number = matching[0]
        matching.rotate(-1)
        return number


Lines = Sequence[tuple[Row, Decimal]]
Groups = list[tuple[str, list[Row]]]


@dataclass(frozen=True)
class Settled:
    """A difference after rows that repeat another row were weighed."""

    gap: Decimal
    closed: bool
    # Rows left out because a whole file, or a whole company and period, was loaded again: copies and unused versions.
    reloaded: Groups
    # Other copies left out: payments that may have been made twice, and any other repeated lines.
    payments: Groups
    lines: Groups
    note: str
    # What was overpaid if the repeated payments are real.
    overpaid: Decimal
    # What was overpaid if a file that seems to be loaded twice really shows two sets of payments.
    overpaid_if_real: Decimal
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

    def __init__(self, findings: FindingsBuilder, same: SameRows, show: Callable[[Decimal], str], payees: dict[str, Callable[[Row], str]]) -> None:
        """Payees names the sides that hold payments and says who each payment went to."""
        self._findings, self._same, self._show, self._payees = findings, same, show, payees
        self._asked: dict[tuple[str, str, str, str], _Question] = defaultdict(_Question)

    def check_scope(self, scope: Scope) -> None:
        """Notice one company and period that was loaded again inside a file that was not."""
        for rows in (scope.left, scope.right):
            self._same.notice(rows)

    def _same_payment(self, name: str, row: Row) -> bool:
        """One payment number on two rows is one payment listed twice."""
        return name in self._payees and first_supplied(row, "payment_id", "transaction_id") is not None

    def weigh(self, gap: Decimal, sides: Sequence[tuple[str, Lines]], tolerance: Decimal, group: Callable[[Row], str] = lambda row: "") -> Settled:
        """Leave out the copies that are probably not real, and return the difference that remains.

        Each side holds its rows with the amount each one adds to the difference. Copies from a second load
        are left out unless more groups agree with them. When a row changed between the loads, the version that
        leaves its group the smaller difference is used. Any other copy is judged inside its own group, such
        as one employee: it stays when the group agrees with it, and otherwise the smaller difference is used.
        """
        amounts = {id(row): amount for _, lines in sides for row, amount in lines}
        groups = {id(row): group(row) for _, lines in sides for row, _ in lines}
        copies: Groups = [(name, self._same.copies(row for row, _ in lines)) for name, lines in sides]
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

        loads = [[row for row in rows if self._same.is_reloaded(row)] for _, rows in copies]
        changed = [self._versions_in(row for row, _ in lines) for _, lines in sides]

        def best_versions(size: Decimal, found: list[tuple[int, list[Row], bool]]) -> Sequence[int]:
            """Name the version of each row to keep. The latest wins a tie. A version may also belong to another comparison, and then none is kept here."""
            def remaining(kept: Sequence[int]) -> Decimal:
                left = abs(size - total(row for keep, (_, versions, _) in zip(kept, found) for index, row in enumerate(versions) if index != keep))
                return left if left > tolerance else _ZERO

            choices = [[*range(len(versions) - 1, -1, -1), *([-1] if elsewhere else [])] for _, versions, elsewhere in found]
            options = list(product(*choices)) if len(found) <= _MOST_CHOICES else [tuple(part[0] for part in choices), tuple(part[-1] for part in choices)]
            return min(options, key=remaining)

        def second_load(use: Sequence[bool]) -> list[list[Row]]:
            """Leave out the second load of the chosen sides, keeping the better of two versions of a row."""
            out = [list(rows) if used else [] for used, rows in zip(use, loads)]
            gaps = without(out)
            by_group: dict[str, list[tuple[int, list[Row], bool]]] = defaultdict(list)
            for place, used in enumerate(use):
                for versions, elsewhere in changed[place] if used else ():
                    by_group[groups[id(versions[0])]].append((place, versions, elsewhere))
            for key, found in by_group.items():
                for keep, (place, versions, _) in zip(best_versions(gaps[key], found), found):
                    out[place] += [row for index, row in enumerate(versions) if index != keep]
            return out

        uses = product(*((False, True) if rows or versions else (False,) for rows, versions in zip(loads, changed)))
        reload = max(map(second_load, uses), key=agreement)
        gaps = without(reload)
        dropped = {id(row) for rows in reload for row in rows}
        rest = {name: [row for row in rows if id(row) not in dropped] for name, rows in copies}
        left_out: dict[str, list[Row]] = {name: [] for name in rest}
        overpaid = _ZERO
        # When everything counted together agrees, the copies are real and any difference is between people.
        waiting: dict[str, dict[str, list[Row]]] = defaultdict(lambda: {name: [] for name in rest})
        for name, rows in rest.items():
            for row in sorted(rows, key=lambda row: not self._same_payment(name, row)):
                waiting[groups[id(row)]][name].append(row)
        for key in sorted(waiting) if abs(sum(gaps.values(), _ZERO)) > tolerance else []:
            mine = list(waiting[key].items())
            certain = [sum(self._same_payment(name, row) for row in rows) for name, rows in mine]

            best = _best_cuts(gaps[key], [[amounts[id(row)] for row in rows] for _, rows in mine], certain, tolerance)
            for (name, rows), cut in zip(mine, best):
                left_out[name] += rows[:cut]
                gaps[key] -= total(rows[:cut])
            for (name, rows), cut in zip(mine, best):
                overpaid += self._overpaid(name, gaps[key], [(row, amounts[id(row)]) for row in rows[:cut]])
        final = sum(gaps.values(), _ZERO)
        closed = abs(final) <= tolerance
        again = [(name, rows) for (name, _), rows in zip(sides, reload) if rows]
        if_real = _ZERO
        # When both files were loaded twice, the payments were not made twice.
        if len(again) == 1:
            name, rows = again[0]
            by_key: dict[str, list[tuple[Row, Decimal]]] = defaultdict(list)
            for row in rows:
                by_key[groups[id(row)]].append((row, amounts[id(row)]))
            if_real = sum((self._overpaid(name, gaps[key], lines) for key, lines in by_key.items()), _ZERO)
        single = [(name, rows) for name, rows in left_out.items() if rows]
        gone = {id(row) for rows in left_out.values() for row in rows}
        counted = [(name, kept) for name, rows in rest.items() if (kept := [row for row in rows if id(row) not in gone])]
        note = ""
        if again and not closed:
            note += (f" The files also contain {self._count_loaded(again)}. A file was probably loaded twice, so those rows were left out."
                     f" With them the difference would be {self._show(abs(final + sum((total(rows) for _, rows in again), _ZERO)))}.")
        if single and not closed:
            note += (f" The files contain {_count_rows(single)}. They were left out."
                     f" With them the difference would be {self._show(abs(final + sum((total(rows) for _, rows in single), _ZERO)))}. Check whether they are real.")
        if counted and not closed:
            note += (f" The files contain {_count_rows(counted)}. They were counted."
                     f" Without them the difference would be {self._show(abs(final - sum((total(rows) for _, rows in counted), _ZERO)))}. Check whether they are real.")
        payments = [(name, found) for name, rows in single if name in self._payees and (found := [row for row in rows if not self._same_payment(name, row)])]
        others = [(name, found) for name, rows in single if (found := [row for row in rows if name not in self._payees or self._same_payment(name, row)])]
        return Settled(final, closed, again, payments, others, note, overpaid, if_real, amounts)

    def _versions_in(self, rows: Iterable[Row]) -> list[tuple[list[Row], bool]]:
        """List rows here that have another version, and say whether that version is in another comparison."""
        found: dict[int, tuple[list[Row], bool]] = {}
        here = {id(row): row for row in rows}
        for row in here.values():
            if versions := self._same.versions(row):
                inside = [version for version in versions if id(version) in here]
                found[id(inside[0])] = (inside, len(inside) < len(versions))
        return list(found.values())

    def _overpaid(self, name: str, gap: Decimal, lines: Lines) -> Decimal:
        """Return how much was paid above what was due if these left-out payments are real."""
        paid = sum((amount for row, amount in lines if name in self._payees and not self._same_payment(name, row)), _ZERO)
        return max(min(abs(paid), gap + paid if paid > 0 else -(gap + paid)), _ZERO)

    def _count_loaded(self, groups: Groups) -> str:
        """Count the copies of a second load, and the versions of a row that were not used."""
        copies = [(name, found) for name, rows in groups if (found := [row for row in rows if self._same.is_reloaded(row)])]
        versions = [row for _, rows in groups for row in rows if not self._same.is_reloaded(row)]
        parts = [_count_rows(copies)] if copies else []
        return " and ".join([*parts, *([f"{len(versions)} row(s) that are another version of a row ({name_rows(versions)})"] if versions else [])])

    def ask(self, kind: str, settled: Settled, where: str) -> None:
        """Remember which comparison the left-out rows belong to."""
        for topic, groups in (("file", settled.reloaded), ("payment", settled.payments), ("line", settled.lines)):
            for name, rows in groups:
                for row in rows:
                    question = self._asked[(topic, kind, name, "" if topic == "payment" else _source(row))]
                    question.rows[id(row)] = row
                    question.amounts[id(row)] = abs(settled.amounts[id(row)])
                    question.places[where] = question.places.get(where, True) and settled.closed
                if topic != "line" and name in self._payees:
                    numbers = frozenset(map(id, rows))
                    question.overpaid[numbers] = max(question.overpaid.get(numbers, _ZERO), settled.overpaid if topic == "payment" else settled.overpaid_if_real)

    def report(self) -> None:
        for (topic, kind, name, source), question in self._asked.items():
            rows, listed = list(question.rows.values()), list(question.places)
            affected = "; ".join(listed[:10]) + (f"; and {len(listed) - 10} more" if len(listed) > 10 else "")
            outcome = "Without them the figures agree." if all(question.places.values()) else "They were left out of those comparisons, and any difference that remains is reported separately."
            shown = source or f"the {name} file"
            found = f"It contains {self._count_loaded([(name, rows)]) if topic == 'file' else _count_rows([(name, rows)])}"
            evidence = [(row, "repeats another row") for row in rows]
            by_payee: dict[str, Decimal] = defaultdict(lambda: _ZERO)
            for row in rows if name in self._payees else ():
                by_payee[self._payees[name](row)] += question.amounts[id(row)]
            payees, overpaid = list(by_payee), sum(question.overpaid.values(), _ZERO)
            details = ", ".join(f"{payee} {self._show(amount)}" for payee, amount in list(by_payee.items())[:_NAMES_SHOWN]) + (f" and {len(payees) - _NAMES_SHOWN} more" if len(payees) > _NAMES_SHOWN else "")
            fields: dict[str, Any] = {"status": "insufficient_evidence", "repeated_rows": len(rows), "affected": listed}
            reloads = list({id(reload): reload for row in rows if (reload := self._same.reload(row)) and reload.changed}.values())
            if topic == "file" and reloads:
                # Most rows repeat, so this is one question about the file and never a list of people paid twice.
                changes = [text for reload in reloads for text in self._same.describe(reload)]
                differing = [row for reload in reloads for row in (*(row for versions in reload.versions for row in versions), *reload.alone)]
                listed_changes = "; ".join(changes[:_NAMES_SHOWN]) + (f"; and {len(changes) - _NAMES_SHOWN} more" if len(changes) > _NAMES_SHOWN else "")
                copied = [pair for pair in evidence if self._same.is_reloaded(pair[0])]
                self._findings.add(
                    kind, "low", f"Was {shown} loaded twice, with changes? {found}. These rows differ between the loads: {listed_changes}. They affect: {affected}. {outcome}"
                    " Where a row has two versions, the one that leaves the smaller difference was used, so check which version is right. Load only the final file and run this again."
                    " If the rows are real and separate, the totals do not agree and need a closer look.",
                    [*((row, "differs between the two loads") for row in differing), *copied],
                    ["The rows are real and separate, and the other file is incomplete."], repeated_file=shown, rows_that_differ=changes, **{**fields, "repeated_rows": len(copied)})
            elif topic == "file":
                possible = ""
                if overpaid:
                    possible = f" If the payments were really made twice, {self._show(overpaid)} was overpaid: {details}. Check the bank statement."
                    fields |= {"possible_overpayment": self._show(overpaid), "possibly_paid_twice_to": payees}
                self._findings.add(
                    kind, "low", f"Was {shown} loaded twice? {found}. They affect: {affected}. {outcome}"
                    f" If the file was loaded twice, load it once and run this again. If the rows are real and separate, the totals do not agree and need a closer look.{possible}",
                    evidence, ["The rows are real and separate, and the other file is incomplete."], repeated_file=shown, **fields)
            elif topic == "payment":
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
    return " and ".join(f"{len(rows)} {name} row(s) that repeat another row ({name_rows(rows)})" for name, rows in groups)
