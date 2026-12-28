"""Point out things in a folder of records that deserve a look, before anyone has asked a question.

Every lead comes from comparing the records with themselves: a document number used twice, a balance that does not follow
from the line above it, a number or a month missing from a series. A lead is an observation with its rows, not a conclusion.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import NamedTuple

from answer_rows import _TOTAL_WORD, Row, accounts, amount_columns, ledger_columns, number, runs_on, words

_DOCUMENT = re.compile(r"\b(?:invoice|inv|bill|voucher|vch|receipt|order|po|grn|cn|dn|credit note|debit note|challan|cheque|document|doc)\b|^num$", re.I)
_NOT_A_NUMBER = re.compile(r"date|amount|value|total|qty|quantity|type|status|count|rate|\bby\b|name", re.I)
_PARTY = re.compile(r"\b(?:supplier|vendor|customer|party|client|payee|buyer|seller)\b", re.I)
_OUT = re.compile(r"withdraw|paid(?! in\b)|\bdebit|\bdr\b|money out|payment", re.I)
_IN = re.compile(r"deposit|receiv|paid in\b|\bcredit|\bcr\b|money in|receipt", re.I)
_BANK_REFERENCE = re.compile(r"\b(?:ref|reference|utr|rrn|transaction id|txn id|tran id|transaction no|txn no|trace)\b", re.I)
_CASH_MACHINE = re.compile(r"\b(?:atm|cash|self|wdl|withdrawal)\b", re.I)
_PENDING = re.compile(r"pending|outstanding|open|balance|unpaid|\bdue\b", re.I)
_MONTHS = "|".join(calendar.month_abbr[1:])
_MONTH_IN_NAME = re.compile(
    rf"(?<!\d)(?P<y1>20\d\d)[-_ ]?(?P<m1>0[1-9]|1[0-2])(?!\d)|(?<!\d)(?P<m2>0[1-9]|1[0-2])[-_ ]?(?P<y2>20\d\d)(?!\d)"
    rf"|(?<![A-Za-z])(?P<m3>{_MONTHS})[a-z]*[-_ '\u2019]*(?P<y3>20\d\d|\d\d)(?!\d)", re.I)


def _text(row: Row, header: str) -> str:
    return str(row.get(header) if row.get(header) is not None else "").strip()


def _rows(numbers: Sequence[int]) -> str:
    return ", ".join(map(str, numbers[:6])) + (f" and {len(numbers) - 6} more" if len(numbers) > 6 else "")


def _document_columns(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """Columns that number the documents, where nearly every row has its own number. In a short list one repeat is allowed."""
    found = []
    for header in headers:
        name = words(header)
        values = [v.casefold() for r in rows if (v := _text(r, header))]
        if (_DOCUMENT.search(name) and not _NOT_A_NUMBER.search(name) and len(values) * 10 >= len(rows) * 9 and len(values) - len(set(values)) <= max(len(values) // 20, 1 if len(set(values)) > 1 else 0)
                and sum(1 for v in values if re.search(r"\d", v)) * 10 >= len(values) * 9):
            found.append(header)
    return found


def _party(headers: Sequence[str]) -> str:
    """Who a document is with. Some systems call that column only 'Name' or 'Contact'."""
    return next((h for h in headers if _PARTY.search(words(h))), "") or next(
        (h for h in headers if re.fullmatch(r"(?:contact|account|company)?\s*name|contact", words(h), re.I)), "")


def repeated_documents(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    party = _party(headers)
    leads = []
    for header in _document_columns(headers, rows):
        seen: dict[tuple[str, str], list[int]] = defaultdict(list)
        for r in rows:
            if value := re.sub(r"[^a-z0-9]", "", _text(r, header).casefold()):
                seen[(value, _text(r, party).casefold() if party else "")].append(int(r["_source_row"]))
        names = {int(r["_source_row"]): _text(r, header) for r in rows}
        same = [lines for lines in seen.values() if len(lines) > 1]
        leads += [f"{header} {names[lines[0]]} is in rows {_rows(lines)}" + (f" for the same {words(party).lower()}" if party else "") + ". Check whether it was entered twice."
                  for lines in same[:4]]
        if len(same) > 4:
            leads.append(f"{len(same) - 4} more values of {header} are repeated.")
    return leads


def same_amount_twice(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[str]:
    """Two documents of one party for one amount, weeks apart. Three or more are taken as a regular charge, such as rent."""
    party = _party(headers)
    documents = _document_columns(headers, rows)
    totals = {h: sum((abs(v) for r in rows if (v := number(r.get(h))) is not None), Decimal(0)) for h in amount_columns(headers, rows) if not re.search(r"rate|qty|quantity|%", h, re.I)}
    if not party or not documents or not totals or not days:
        return []
    amount = max(totals, key=lambda h: totals[h])
    groups: dict[tuple[str, Decimal], list[int]] = defaultdict(list)
    for r in rows:
        if (value := number(r.get(amount))) and int(r["_source_row"]) in days and _text(r, party):
            groups[(_text(r, party), value)].append(int(r["_source_row"]))
    numbers = {int(r["_source_row"]): _text(r, documents[0]).casefold() for r in rows}
    pairs = [(who, value, lines) for (who, value), lines in groups.items()
             if len(lines) == 2 and numbers[lines[0]] != numbers[lines[1]] and abs(days[lines[0]] - days[lines[1]]).days <= 45]
    # Where equal amounts are common, such as fixed-price orders, they show nothing.
    if not pairs or len(pairs) * 20 > len(rows):
        return []
    listed = "; ".join(f"{who} {value:,f} in rows {_rows(lines)}" for who, value, lines in pairs[:6])
    return [f"The same {words(party).lower()} has the same {amount} twice under different document numbers: {listed}{' and others' if len(pairs) > 6 else ''}. "
            "Check that each pair is two separate transactions."]


_PAYEE_ACCOUNT = re.compile(r"\b(?:paid\s+to|to|payee|beneficiary|supplier|vendor|employee)\b.*(?:\ba/c\b|\baccount\b|\biban\b)|\biban\b", re.I)


def new_payee_account(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[str]:
    """A payee whose money starts going to another bank account. It is routine when confirmed, and a common way to be cheated when not."""
    party = _party(headers)
    column = next((h for h in headers if h != party and _PAYEE_ACCOUNT.search(words(h)) and not re.search(r"\bname\b", words(h), re.I)), "")
    if not party or not column or not days:
        return []
    paid: dict[str, list[tuple[date, str, int]]] = defaultdict(list)
    for r in rows:
        account = re.sub(r"[^a-z0-9]", "", _text(r, column).casefold())
        if (row := int(r["_source_row"])) in days and _text(r, party) and re.search(r"\d", account):
            paid[_text(r, party)].append((days[row], account, row))
    changed = []
    for who, entries in paid.items():
        entries.sort(key=lambda entry: entry[0])
        # The change is the point after which only the other account is used. Payments that go to and fro are split payments.
        at = next((i for i in range(1, len(entries)) if entries[i][1] != entries[i - 1][1]), 0)
        before, after = {a for _, a, _ in entries[:at]}, {a for _, a, _ in entries[at:]}
        if at and not before & after:
            changed.append((entries[at][0], who, entries[at][2]))
    if not changed or len(changed) * 3 > len(paid):
        return []
    listed = "; ".join(f"{who} from {day} (row {row})" for day, who, row in sorted(changed, reverse=True)[:6])
    return [f"{column} changed for {listed}. Check that each change was confirmed with the payee on a number already known, before paying again."]


class CashFact(NamedTuple):
    """Something in the bank records that an owner asking how the business is doing has to hear."""
    topic: str
    text: str
    amount: Decimal
    day: date | None


class Entry(NamedTuple):
    """One line of a statement, with what left, what came in and the balance after it. Overdrawn is negative."""
    row: int
    day: date | None
    out: Decimal
    into: Decimal
    balance: Decimal | None
    cells: Row


class Statement(NamedTuple):
    balance: str
    amounts: tuple[str, ...]  # Every column that holds an amount, a balance or the side of one.
    accounts: list[list[Entry]]  # The oldest entry first. One list for each account in the file.
    way: int  # 1 when money in raises the balance, -1 when it lowers it, as on a loan or card.
    sure: bool = True  # False when a balance marked Dr can be money held or money owed, and the file does not say which.


_SIDE = re.compile(r"(?:dr|cr|debit|credit|d|c|withdrawal|deposit)\.?", re.I)
_SIDED = re.compile(r"(.*\d.*?)\s*(dr|cr)\.?", re.I)


def _breaks(entries: Sequence[Entry], way: int) -> list[tuple[int, Decimal]]:
    """The rows whose balance does not follow from the entry before, and by how much."""
    held = [e for e in entries if e.balance is not None]
    return [(e.row, gap) for before, e in zip(held, held[1:])
            if e.balance is not None and before.balance is not None and (gap := e.balance - before.balance - way * (e.into - e.out))]


def _in_order(entries: list[Entry]) -> list[Entry]:
    """The oldest entry first. Many banks list the newest first."""
    turned = entries[::-1]
    days = [e.day for e in entries if e.day]
    if days and days[0] != days[-1]:
        return turned if days[0] > days[-1] else entries
    return turned if min(len(_breaks(turned, w)) for w in (1, -1)) < min(len(_breaks(entries, w)) for w in (1, -1)) else entries


def statement(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> Statement | None:
    """Read a bank or cash statement in any of its usual layouts: two columns, one signed amount, or an amount marked Dr or Cr.

    Which sign means money out, and whether Dr means overdrawn, is taken from how the balance moves.
    """
    balance = next((h for h in headers if re.search(r"balance", words(h), re.I)), "")
    if not balance or not runs_on(balance, headers):
        return None
    filled = {h: [v for r in rows if (v := _text(r, h))] for h in headers}
    sides = [h for h in headers if filled[h] and all(_SIDE.fullmatch(v) for v in filled[h])]
    # A column that is empty on every row still says which way money would have gone.
    usable = [h for h in headers if h != balance and h not in sides and (not filled[h] or sum(1 for v in filled[h] if number(v) is not None) * 2 > len(filled[h]))]
    paid = next((h for h in usable if _OUT.search(words(h))), "")
    received = next((h for h in usable if h != paid and _IN.search(words(h))), "")
    place = list(headers).index
    amount = side = ""
    if not (paid and received):
        amount = next((h for h in usable if filled[h] and re.search(r"\b(?:amount|amt|value)\b", words(h), re.I)), "")
        side = next((h for h in sides if amount and place(h) > place(amount) and not (place(h) > place(balance) > place(amount))), "")
        if not amount or not side and not any((number(v) or 0) < 0 for v in filled[amount]):
            return None
    balance_side = next((h for h in sides if h != side and place(h) > place(balance)), "")

    def held(r: Row) -> Decimal | None:
        text = _text(r, balance)
        m = _SIDED.fullmatch(text)
        mark = m[2] if m else _text(r, balance_side) if balance_side else ""
        value = number(m[1] if m else text)
        return -abs(value) if value is not None and mark[:1].casefold() == "d" else value

    def moved(r: Row) -> tuple[Decimal, Decimal]:
        zero = Decimal(0)
        if not amount:
            return number(r.get(paid)) or zero, number(r.get(received)) or zero
        value = number(r.get(amount)) or zero
        gone = _text(r, side)[:1].casefold() in ("d", "w") and not re.match(r"deposit", _text(r, side), re.I) if side else value < 0
        return (abs(value), zero) if gone else (zero, abs(value))

    entries = [Entry(int(r["_source_row"]), days.get(int(r["_source_row"])), *moved(r), held(r), r) for r in rows]
    marked = bool(balance_side) or any(_SIDED.fullmatch(v) for v in filled[balance])

    def best(split: list[list[Entry]]) -> tuple[int, int, list[list[Entry]]]:
        ordered = [_in_order(part) for part in split]
        return min(((sum(len(_breaks(part, way)) for part in ordered), -way, ordered) for way in (1, -1)), key=lambda t: t[:2])

    faults, way, accounts = best([entries])
    # One export can hold several accounts. It is split only when the balances then follow better.
    for h in headers:
        if h not in (balance, paid, received, amount, *sides) and re.search(r"\b(?:account|iban|a/c|card)\b", words(h), re.I) and 1 < len(set(filled[h])) * 2 <= len(rows):
            parts: dict[str, list[Entry]] = defaultdict(list)
            for e in entries:
                parts[_text(e.cells, h)].append(e)
            if (other := best(list(parts.values())))[0] < faults:
                faults, way, accounts = other
    way = -way
    if amount and not side and faults * 5 > len(rows):
        return None  # Nothing shows that these amounts move this balance.
    if faults * 3 > len(rows):
        way = 1
    heading = " ".join(words(h) for h in headers)
    bank = re.search(r"withdraw|deposit|\bvalue d|\bcheque\b|\bchq\b|\biban\b|\butr\b|paid (?:in|out)", heading, re.I)
    sure = not marked or way == -1 and not faults or bool(bank) and not re.search(r"\bvch\b|voucher|\bledger\b", heading, re.I)
    if marked and way == -1 and not faults:
        # In the company's own cash book Dr means money it holds.
        accounts = [[e._replace(balance=None if e.balance is None else -e.balance) for e in part] for part in accounts]
        way = 1
    if amount and not side and way == -1:
        # A card statement writes what was spent as a positive amount. Its balance is what is owed.
        accounts = [[e._replace(out=e.into, into=e.out) for e in part] for part in accounts]
    return Statement(balance, tuple(h for h in (balance, paid, received, amount, *sides) if h), accounts, way, sure)


_LINE_NUMBER = re.compile(r"(?:s|sr|sl|serial|line|row)\.?\s*(?:no|num|number)?\.?|#|no\.?", re.I)


def _payment_details(headers: Sequence[str], rows: Sequence[Row], amounts: tuple[str, ...]) -> tuple[list[str], bool]:
    """The columns that say what a payment was for, and whether a number the bank gives every entry was left out.

    The bank numbers two payments of one bill differently, so its own number cannot show that they are different bills.
    """
    named = [h for h in headers if h not in amounts and not re.search(r"date", h, re.I)]
    named = [h for h in named if not _LINE_NUMBER.fullmatch(words(h).strip())] or named
    own = []
    for h in named:
        values = [v.casefold() for r in rows if (v := _text(r, h))]
        if _BANK_REFERENCE.search(words(h)) and len(values) > 1 and len(set(values)) == len(values):
            own.append(h)
    return ([h for h in named if h not in own], True) if own and len(own) < len(named) else (named, False)


def _too_close(paid_on: list[tuple[date, str, int]]) -> list[tuple[date, str, int]]:
    """Payments of one amount under one reference that come sooner than they usually do."""
    paid_on = sorted(paid_on)
    gaps = [(b[0] - a[0]).days for a, b in zip(paid_on, paid_on[1:])]
    if len(paid_on) == 2:
        return paid_on if gaps[0] <= 21 else []
    usual = sorted(gaps)[len(gaps) // 2]
    if max(gaps) - min(gaps) <= 1 and min(gaps) > 1:
        return []  # A standing payment, such as every week.
    if usual > 21:
        near = {i + step for i, gap in enumerate(gaps) if gap * 2 < usual and gap <= 21 for step in (0, 1)}
        return [paid_on[i] for i in sorted(near)]
    return paid_on if len(paid_on) <= 4 else []


def paid_twice(files: Sequence[tuple[str, Sequence[str], Sequence[Row], dict[int, date]]]) -> list[tuple[str, CashFact]]:
    """The same amount leaving under the same reference within three weeks, in one statement or in several with the same columns."""
    groups: dict[tuple[str, Decimal], list[tuple[date, str, int]]] = defaultdict(list)
    read = [(name, headers, found) for name, headers, rows, days in files if (found := statement(headers, rows, days))]
    if not read:
        return []
    columns, numbered = _payment_details(read[0][1], [r for _, _, rows, _ in files for r in rows], read[0][2].amounts)
    for name, _, found in read:
        for e in (e for part in found.accounts for e in part):
            details = " ".join(_text(e.cells, h) for h in columns)
            if numbered and _CASH_MACHINE.search(details):
                continue  # Two equal cash withdrawals with their own bank numbers are two withdrawals.
            # A reference with a number in it names one document. 'Fuel' or 'Salary' does not.
            if e.day and e.out and re.search(r"\d", details):
                key = (re.sub(r"\s+", " ", details).strip().casefold(), abs(e.out))
                # Two exports that overlap show one payment twice.
                if not any(day == e.day and other != name for day, other, _ in groups[key]):
                    groups[key].append((e.day, name, e.row))
    close = [(value, near) for (_, value), paid_on in groups.items() if len(paid_on) > 1 and (near := _too_close(paid_on))]
    close.sort(key=lambda pair: -pair[0])
    facts = []
    for value, near in close[:4]:
        times = "twice" if len(near) == 2 else f"{len(near)} times"
        one = len({name for _, name, _ in near}) == 1
        rows = f"rows {_rows([row for *_, row in near])}" if one else " and ".join(f"row {row} of {name}" for _, name, row in near)
        on = ", ".join(str(day) for day, *_ in near[:-1]) + f" and {near[-1][0]}"
        facts.append((near[-1][1], CashFact("paid twice", f"{value:,f} left {times} with the same details, in {rows}, on {on}. Check whether it was paid twice.",
                                            value, near[-1][0])))
    return facts


def below_zero(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[CashFact]:
    """A statement that is usually in credit and went below zero."""
    found = statement(headers, rows, days)
    facts = []
    # In the company's own cash book money in is a debit. On a card or loan a balance below zero is no concern.
    for part in found.accounts if found and found.sure and (found.way == 1 or len(found.amounts) == 3 and re.search(r"debit|receipt", " ".join(found.amounts), re.I)) else []:
        lines = [(e.balance, e.row) for e in part if e.balance is not None]
        under = [line for line in lines if line[0] < 0]
        if found and under and len(under) * 2 <= len(lines):
            lowest, row = min(under)
            on = f" on {days[row]}" if row in days else ""
            facts.append(CashFact("below zero", f"{found.balance} went below zero in {len(under)} of {len(lines)} rows. The lowest is {lowest:,f} in row {row}{on}.",
                                  abs(lowest), days.get(row)))
    return facts


def next_payments(files: Sequence[tuple[str, Sequence[str], Sequence[Row], dict[int, date]]]) -> list[tuple[str, CashFact]]:
    """The payments due next, from the newest statement of each account. The next statement starts from the balance the last one ended on."""
    starts: dict[str, set[tuple[date, Decimal]]] = {}
    ends: dict[str, list[tuple[date, Decimal]]] = {}
    for name, headers, rows, days in files:
        found = statement(headers, rows, days)
        parts = [[e for e in part if e.day and e.balance is not None] for part in found.accounts] if found else []
        held = [(part[0], part[-1]) for part in parts if part]
        # An account that is below zero on every day is a cash credit or card. Its balance does not say what can still be drawn.
        if found and any((e.balance or 0) > 0 for part in parts for e in part):
            ends[name] = [(last.day, last.balance) for _, last in held if last.day and last.balance is not None]
        if found:
            starts[name] = {(first.day, first.balance - found.way * (first.into - first.out)) for first, _ in held if first.day and first.balance is not None}
    facts = []
    for name, headers, rows, days in files:
        later = {start for other, begins in starts.items() if other != name for start in begins}
        if name in ends and not any(day >= end and opening == balance for end, balance in ends[name] for day, opening in later):
            facts += [(name, fact) for fact in next_payment_short(headers, rows, days)]
    return facts


def next_payment_short(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[CashFact]:
    """Monthly payments, such as pay and rent, that come round within two weeks and are more than the closing balance."""
    found = statement(headers, rows, days)
    if not found or found.way != 1 or not found.sure:
        return []
    facts = []
    columns, _ = _payment_details(headers, rows, found.amounts)
    for part in found.accounts:
        dated = [(e.day, e) for e in part if e.day]
        held = [e.balance for _, e in dated if e.balance is not None]
        if not held or any(later[0] < earlier[0] for earlier, later in zip(dated, dated[1:])):
            continue
        groups: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
        for day, e in dated:
            details = " ".join(_text(e.cells, h) for h in columns)
            name = " ".join(re.sub(rf"\b(?:{_MONTHS})[a-z]*\b|[\W\d_]+", " ", details, flags=re.I).split())
            if name and e.out:
                groups[name].append((day, abs(e.out)))
        end = dated[-1][0]
        coming = [(name, *paid_on[-1]) for name, paid_on in groups.items() if len(paid_on) > 1
                  and all(25 <= (later[0] - earlier[0]).days <= 36 for earlier, later in zip(paid_on, paid_on[1:]))
                  and 16 <= (end - paid_on[-1][0]).days <= 36]
        total = sum((value for _, _, value in coming), Decimal(0))
        if not coming or total <= held[-1]:
            continue
        listed = ", ".join(f"{name} {value:,f} (last on {day})" for name, day, value in coming[:4])
        facts.append(CashFact("next payments", f"The balance on {end} is {held[-1]:,f}. Payments that leave about every month and are next due soon come to {total:,f}: {listed}. "
                              "Check what comes in before then.", total, end))
    return facts


def open_but_paid(headers: Sequence[str], rows: Sequence[Row], payments: Sequence[tuple[str, Decimal, date]]) -> list[CashFact]:
    """Bills marked as open for which the bank shows the same amount paid under the same number."""
    status = next((h for h in headers if re.search(r"status", h, re.I)), "")
    documents, amounts = _document_columns(headers, rows), amount_columns(headers, rows)
    if not (status and documents and amounts and payments):
        return []
    found: dict[str, tuple[list[int], Decimal, list[date], str]] = {}
    for r in rows:
        name = _text(r, documents[0])
        if not re.fullmatch(r"open|unpaid|pending|outstanding|due|overdue|not paid", _text(r, status), re.I) or len(name) < 3:
            continue
        values = {abs(v) for h in amounts if (v := number(r.get(h)))}
        whole = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.I)
        if on := [(value, day) for details, value, day in payments if value in values and whole.search(details)]:
            found.setdefault(name, ([], on[0][0], [day for _, day in on], _text(r, status)))[0].append(int(r["_source_row"]))
    return [CashFact("open but paid", f"{documents[0]} {name} is marked {state} in rows {_rows(lines)}, but the bank shows {value:,f} paid under that number on "
                     f"{' and '.join(map(str, paid_on))}. Do not count it as still owed before checking.", value, max(paid_on))
            for name, (lines, value, paid_on, state) in sorted(found.items(), key=lambda item: -item[1][1])[:4]]


def bank_payments(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[tuple[str, Decimal, date]]:
    """Details, amount and day of every payment on a statement."""
    found = statement(headers, rows, days)
    return [(" ".join(_text(e.cells, h) for h in headers if h not in found.amounts), abs(e.out), e.day)
            for part in found.accounts for e in part if e.day and e.out] if found else []


def missing_numbers(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """Numbers left out of an unbroken series, such as invoice 41 between 40 and 42."""
    leads = []
    for header in _document_columns(headers, rows):
        if re.search(r"supplier|vendor|bank|ref", header, re.I):
            continue
        # The group of digits that changes from row to row is the running number. A year beside it is part of the name.
        shapes: dict[tuple[str, ...], list[list[str]]] = defaultdict(list)
        for r in rows:
            pieces = re.split(r"(\d+)", _text(r, header))
            if len(pieces) > 1:
                shapes[tuple(pieces[::2])].append(pieces[1::2])
        for around, numbers in shapes.items():
            at = max(range(len(numbers[0])), key=lambda i: (len({n[i] for n in numbers}), i))
            series: dict[tuple[str, str], dict[int, int]] = defaultdict(dict)
            for n in numbers:
                pieces = [text for pair in zip(around, [*n, ""]) for text in pair]
                if len(n[at]) <= 9:
                    series[("".join(pieces[:2 * at + 1]), "".join(pieces[2 * at + 2:]))][int(n[at])] = len(n[at])
            for (prefix, suffix), used in series.items():
                size = max(used) - min(used) + 1
                if len(used) >= 20 and 0 < size - len(used) <= max(3, len(used) // 100):
                    gone = [n for n in range(min(used), max(used) + 1) if n not in used]
                    leads.append(f"{header} skips {', '.join(f'{prefix}{n:0{min(used.values())}d}{suffix}' for n in gone[:6])}{' and others' if len(gone) > 6 else ''}. Ask whether it was cancelled or left out.")
    return leads[:3]


def broken_balances(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date] | None = None) -> list[str]:
    """Rows of a statement whose balance does not follow from the entry before."""
    found = statement(headers, rows, days or {})
    leads = []
    for part in found.accounts if found else []:
        held = [e.row for e in part if e.balance is not None]
        wrong = _breaks(part, found.way) if found else []
        if found and len(held) >= 5 and wrong and len(wrong) * 10 <= len(held):
            above = "above" if held[0] < held[-1] else "below"
            leads += [f"{found.balance} in row {line} does not follow from the row {above}. It is off by {gap:,f}." for line, gap in wrong[:3]]
    return leads[:3]


def unequal_sides(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """A list of accounts whose two sides differ."""
    columns = ledger_columns(headers)
    if not columns or not accounts(headers, rows):
        return []
    gap = sum((balance for _, _, balance, _ in accounts(headers, rows)), Decimal(0))
    return [f"Total {columns[2]} and total {columns[3]} differ by {abs(gap):,f}."] if gap else []


def short_totals(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """A total line that leaves out some of the rows above it. The same rows have to explain the gap in every column."""
    amounts, above, leads = amount_columns(headers, rows), [], []
    names = [h for h in headers if h not in amounts]
    for row in rows:
        label = next((t for h in names[:8] if (t := _text(row, h)) and _TOTAL_WORD.search(t)), "")
        if not label:
            above.append(row)
            continue
        said = {h: v for h in amounts if (v := number(row.get(h)))}
        if not 4 <= len(above) <= 40 or len(said) < 2:
            above = []
            continue
        gaps = {h: sum((number(r.get(h)) or Decimal(0) for r in above), Decimal(0)) - v for h, v in said.items()}
        if all(gaps.values()):
            missed = next((some for size in (1, 2, 3) for some in combinations(above, size)
                           if all(sum((number(r.get(h)) or Decimal(0) for r in some), Decimal(0)) == gap for h, gap in gaps.items())), ())
            if missed:
                last = list(gaps)[-1]
                parts = " and ".join(next((t for h in names if (t := _text(r, h))), f"row {r['_source_row']}") for r in missed)
                leads.append(f"'{label}' in row {row['_source_row']} may be short of the listed lines. Check whether it leaves out {parts}. In {last} it is {abs(gaps[last]):,f} too {'low' if gaps[last] > 0 else 'high'}, "
                             "compared with the lines above. Confirm which costs belong in this total before using it.")
        above = []
    return leads


_SPENT = re.compile(r"\b(?:actuals?|spent|spend|spending|used|expenditure|cost to date)\b", re.I)
_BUDGET = re.compile(r"\b(?:budget(?:ed)?|plan(?:ned)?|target|forecast)\b", re.I)


def budget_gaps(headers: Sequence[str], rows: Sequence[Row]) -> list[tuple[str, list[tuple[str, str]]]]:
    """For each budget column, the lines furthest from it: the name of the line, and its two amounts. Largest gap first."""
    def rest(header: str, without: str) -> list[str]:
        return re.sub(without, " ", header.replace("_", " "), flags=re.I).casefold().split()

    planned = [h for h in headers if _BUDGET.search(h.replace("_", " ")) and any(number(r.get(h)) for r in rows)]
    names = next((h for h in headers if h not in planned and sum(1 for r in rows if re.search(r"[A-Za-z]{3}", _text(r, h))) * 2 > len(rows)), "")
    if not planned or not names:
        return []
    leads = []
    for budget in planned:
        actual = next((h for h in headers if h not in planned and h != names and rest(h, r"\bactuals?\b") == rest(budget, _BUDGET.pattern)
                       and any(number(r.get(h)) for r in rows)), "")
        loose = "" if actual or len(planned) > 1 else min(
            (h for h in headers if h not in planned and h != names and _SPENT.search(words(h)) and not re.search(r"%|percent|varian|remain|left|differ", words(h), re.I)
             and any(number(r.get(h)) for r in rows)), key=lambda h: abs(list(headers).index(h) - list(headers).index(budget)), default="")
        if not (actual := actual or loose):
            continue
        gaps = []
        for r in rows:
            spent, meant = number(r.get(actual)), number(r.get(budget))
            # A fifth away from the budget is worth a look. A line with no budget at all is too.
            if spent is not None and meant is not None and abs(spent - meant) * 5 >= abs(meant) and spent != meant:
                gaps.append((abs(spent - meant), _text(r, names), f"{spent:,f} against {meant:,f} (row {r['_source_row']})"))
        if gaps:
            gaps.sort(key=lambda g: -g[0])
            leads.append((f"{budget} (beside {actual})" if loose else budget, [(name, amounts) for _, name, amounts in gaps[:5]]))
    return leads


def far_from_budget(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """The largest gaps between a budget column and the actual column beside it. Which ones matter is for the agent to judge."""
    return [f"Furthest from {budget}: {'; '.join(f'{name} {amounts}' for name, amounts in gaps)}. Say which of these matter to the owner and why."
            for budget, gaps in budget_gaps(headers, rows)]


def overdue(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date], due_column: str, as_at: date) -> list[str]:
    """What an open list shows as past its due date."""
    column = next((h for h in amount_columns(headers, rows) if _PENDING.search(h) and h != due_column), "")
    billed = settled = ""
    if not column:
        # An invoice list may show what was billed and what came in, and leave the rest to the reader.
        amounts = amount_columns(headers, rows)
        settled = next((h for h in amounts if re.search(r"\breceived\b|\bpaid\b", h.replace("_", " "), re.I)), "")
        billed = next((h for h in amounts if h != settled and re.search(r"\b(?:amount|total|value|gross|invoiced|billed)\b", h.replace("_", " "), re.I)), "")
        if not (billed and settled):
            return []

    def unpaid(row: Row) -> Decimal | None:
        if column:
            return number(row.get(column))
        full = number(row.get(billed))
        return None if full is None else full - (number(row.get(settled)) or Decimal(0))

    late = [(int(r["_source_row"]), v) for r in rows if (v := unpaid(r)) and v > 0 and (d := days.get(int(r["_source_row"]))) and d < as_at]
    if not late:
        return []
    return [f"{len(late)} of {len(rows)} rows were past {due_column} on {as_at.isoformat()}. Their {column or f'{billed} less {settled}'} adds up to {sum((v for _, v in late), Decimal(0)):,f}."]


def month_named(name: str) -> str:
    """The one month in a file name, or nothing when it names a range or none."""
    found = set()
    for m in _MONTH_IN_NAME.finditer(name):
        year = m["y1"] or m["y2"] or m["y3"]
        month = m["m1"] or m["m2"] or f"{[a.casefold() for a in calendar.month_abbr].index(m['m3'].casefold()):02d}"
        found.add(f"{year if len(year) == 4 else '20' + year}-{month}")
    ranged = re.search(rf"(?<![A-Za-z])(?:{_MONTHS})[a-z]*\s*(?:-|to)\s*(?:{_MONTHS})", name, re.I)
    return found.pop() if len(found) == 1 and not ranged else ""


def missing_months(paths: Sequence[Path]) -> list[str]:
    """A month left out of files that come once a month, such as a return for every month but June."""
    series: dict[tuple[Path, str], list[tuple[str, str]]] = defaultdict(list)
    for path in paths:
        if month := month_named(path.stem):
            series[(path.parent, _MONTH_IN_NAME.sub("*", path.stem).casefold() + path.suffix.lower())].append((month, path.name))
    leads = []
    for (folder, _), files in series.items():
        held = Counter(month for month, _ in files)
        if len(held) < 3 or max(held.values()) > 1:
            continue
        year, number_of_month = map(int, min(held).split("-"))
        gone = []
        while (label := f"{year}-{number_of_month:02d}") < max(held):
            if label not in held:
                gone.append(label)
            year, number_of_month = (year + 1, 1) if number_of_month == 12 else (year, number_of_month + 1)
        if gone and len(gone) <= len(held):
            leads.append(f"{folder.name}: files like {files[0][1]} are there for {len(held)} months, but not for {', '.join(gone)}.")
    return leads
