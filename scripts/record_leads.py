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
from pathlib import Path
from typing import NamedTuple

from answer_rows import Row, accounts, amount_columns, ledger_columns, number

_DOCUMENT = re.compile(r"\b(?:invoice|inv|bill|voucher|vch|receipt|order|po|grn|cn|dn|credit note|debit note|challan|cheque|document|doc)\b", re.I)
_NOT_A_NUMBER = re.compile(r"date|amount|value|total|qty|quantity|type|status|count|rate|\bby\b|name", re.I)
_PARTY = re.compile(r"\b(?:supplier|vendor|customer|party|client|payee|buyer|seller)\b", re.I)
_OUT = re.compile(r"withdraw|paid|\bdebit|\bdr\b|money out|payment", re.I)
_IN = re.compile(r"deposit|receiv|\bcredit|\bcr\b|money in|receipt", re.I)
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
        name = header.replace("_", " ")
        values = [v.casefold() for r in rows if (v := _text(r, header))]
        if (_DOCUMENT.search(name) and not _NOT_A_NUMBER.search(name) and len(values) * 10 >= len(rows) * 9 and len(values) - len(set(values)) <= max(len(values) // 20, 1 if len(set(values)) > 1 else 0)
                and sum(1 for v in values if re.search(r"\d", v)) * 10 >= len(values) * 9):
            found.append(header)
    return found


def repeated_documents(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    party = next((h for h in headers if _PARTY.search(h.replace("_", " "))), "")
    leads = []
    for header in _document_columns(headers, rows):
        seen: dict[tuple[str, str], list[int]] = defaultdict(list)
        for r in rows:
            if value := re.sub(r"[^a-z0-9]", "", _text(r, header).casefold()):
                seen[(value, _text(r, party).casefold() if party else "")].append(int(r["_source_row"]))
        names = {int(r["_source_row"]): _text(r, header) for r in rows}
        same = [lines for lines in seen.values() if len(lines) > 1]
        leads += [f"{header} {names[lines[0]]} is in rows {_rows(lines)}" + (f" for the same {party.lower()}" if party else "") + ". Check whether it was entered twice."
                  for lines in same[:4]]
        if len(same) > 4:
            leads.append(f"{len(same) - 4} more values of {header} are repeated.")
    return leads


def same_amount_twice(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[str]:
    """Two documents of one party for one amount, weeks apart. Three or more are taken as a regular charge, such as rent."""
    party = next((h for h in headers if _PARTY.search(h.replace("_", " "))), "")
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
    return [f"The same {party.lower()} has the same {amount} twice under different document numbers: {listed}{' and others' if len(pairs) > 6 else ''}. "
            "Check that each pair is two separate transactions."]


class CashFact(NamedTuple):
    """Something in the bank records that an owner asking how the business is doing has to hear."""
    topic: str
    text: str
    amount: Decimal
    day: date | None


def _statement(headers: Sequence[str]) -> tuple[str, str, str]:
    """The balance, paid out and received columns of a bank or cash statement."""
    balance = next((h for h in headers if re.search(r"balance", h, re.I)), "")
    paid = next((h for h in headers if h != balance and _OUT.search(h.replace("_", " "))), "")
    received = next((h for h in headers if h not in (balance, paid) and _IN.search(h.replace("_", " "))), "")
    return balance, paid, received


def payments_twice(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[CashFact]:
    """The same amount leaving under the same reference within three weeks. Monthly payments are further apart."""
    balance, paid, received = _statement(headers)
    if not (balance and paid and received):
        return []
    groups: dict[tuple[str, Decimal], list[int]] = defaultdict(list)
    for r in rows:
        details = " ".join(_text(r, h) for h in headers if h not in (balance, paid, received) and not re.search(r"date", h, re.I))
        # A reference with a number in it names one document. 'Fuel' or 'Salary' does not.
        if int(r["_source_row"]) in days and (value := number(r.get(paid))) and re.search(r"\d", details):
            groups[(re.sub(r"\s+", " ", details).strip().casefold(), abs(value))].append(int(r["_source_row"]))
    close = [(value, lines) for (_, value), lines in groups.items() if len(lines) == 2 and abs(days[lines[0]] - days[lines[1]]).days <= 21]
    close.sort(key=lambda pair: -pair[0])
    return [CashFact("paid twice", f"{value:,f} left twice with the same details, in rows {_rows(lines)}, on {days[lines[0]]} and {days[lines[1]]}. "
                     "Check whether it was paid twice.", value, max(days[n] for n in lines)) for value, lines in close[:4]]


def below_zero(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[CashFact]:
    """A statement that is usually in credit and went below zero."""
    balance, paid, received = _statement(headers)
    lines = [(b, int(r["_source_row"])) for r in rows if balance and paid and received and (b := number(r.get(balance))) is not None]
    under = [line for line in lines if line[0] < 0]
    if not under or len(under) * 2 > len(lines):
        return []
    lowest, row = min(under)
    on = f" on {days[row]}" if row in days else ""
    return [CashFact("below zero", f"{balance} went below zero in {len(under)} of {len(lines)} rows. The lowest is {lowest:,f} in row {row}{on}.",
                     abs(lowest), days.get(row))]


def next_payment_short(headers: Sequence[str], rows: Sequence[Row], days: dict[int, date]) -> list[CashFact]:
    """Monthly payments, such as pay and rent, that come round within two weeks and are more than the closing balance."""
    balance, paid, received = _statement(headers)
    dated = [(days[int(r["_source_row"])], r) for r in rows if int(r["_source_row"]) in days] if balance and paid and received else []
    if dated and dated[0][0] > dated[-1][0]:
        dated.reverse()  # Many banks list the newest entry first.
    if any(later[0] < earlier[0] for earlier, later in zip(dated, dated[1:])):
        return []
    held = [b for _, r in dated if (b := number(r.get(balance))) is not None]
    if not held:
        return []
    groups: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for day, r in dated:
        details = " ".join(_text(r, h) for h in headers if h not in (balance, paid, received) and not re.search(r"date", h, re.I))
        name = " ".join(re.sub(rf"\b(?:{_MONTHS})[a-z]*\b|[\W\d_]+", " ", details, flags=re.I).split())
        if name and (value := number(r.get(paid))):
            groups[name].append((day, abs(value)))
    end = dated[-1][0]
    coming = [(name, *paid_on[-1]) for name, paid_on in groups.items() if len(paid_on) > 1
              and all(25 <= (later[0] - earlier[0]).days <= 36 for earlier, later in zip(paid_on, paid_on[1:]))
              and 16 <= (end - paid_on[-1][0]).days <= 36]
    total = sum((value for _, _, value in coming), Decimal(0))
    if not coming or total <= held[-1]:
        return []
    listed = ", ".join(f"{name} {value:,f} (last on {day})" for name, day, value in coming[:4])
    return [CashFact("next payments", f"The balance on {end} is {held[-1]:,f}. Payments that leave about every month and are next due soon come to {total:,f}: {listed}. "
                     "Check what comes in before then.", total, end)]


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
    balance, paid, received = _statement(headers)
    if not (balance and paid and received):
        return []
    return [(" ".join(_text(r, h) for h in headers if h not in (balance, paid, received)), abs(value), days[int(r["_source_row"])])
            for r in rows if int(r["_source_row"]) in days and (value := number(r.get(paid)))]


def missing_numbers(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """Numbers left out of an unbroken series, such as invoice 41 between 40 and 42."""
    leads = []
    for header in _document_columns(headers, rows):
        if re.search(r"supplier|vendor|bank|ref", header, re.I):
            continue
        series: dict[tuple[str, str], set[int]] = defaultdict(set)
        width: dict[tuple[str, str], int] = {}
        for r in rows:
            if m := re.fullmatch(r"(.*?)(\d{1,9})(\D{0,3})", _text(r, header)):
                series[(m[1], m[3])].add(int(m[2]))
                width[(m[1], m[3])] = min(len(m[2]), width.get((m[1], m[3]), 9))
        for (prefix, suffix), used in series.items():
            size = max(used) - min(used) + 1
            if len(used) >= 20 and 0 < size - len(used) <= max(3, len(used) // 100):
                gone = sorted(set(range(min(used), max(used) + 1)) - used)
                leads.append(f"{header} skips {', '.join(f'{prefix}{n:0{width[(prefix, suffix)]}d}{suffix}' for n in gone[:6])}{' and others' if len(gone) > 6 else ''}. Ask whether it was cancelled or left out.")
    return leads[:3]


def broken_balances(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """Rows of a statement whose balance does not follow from the row above."""
    balance, paid, received = _statement(headers)
    lines = [(int(r["_source_row"]), number(r.get(paid)) or Decimal(0), number(r.get(received)) or Decimal(0), b)
             for r in rows if balance and paid and received and (b := number(r.get(balance))) is not None]
    if len(lines) < 5:
        return []
    best: list[tuple[int, Decimal]] | None = None
    for sign in (1, -1):
        wrong = [(line, held - (above[3] + sign * (into - out))) for above, (line, out, into, held) in zip(lines, lines[1:]) if held != above[3] + sign * (into - out)]
        if best is None or len(wrong) < len(best):
            best = wrong
    if not best or len(best) * 10 > len(lines):
        return []
    return [f"{balance} in row {line} does not follow from the row above. It is off by {gap:,f}." for line, gap in best[:3]]


def unequal_sides(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """A list of accounts whose two sides differ."""
    columns = ledger_columns(headers)
    if not columns or not accounts(headers, rows):
        return []
    gap = sum((balance for _, _, balance, _ in accounts(headers, rows)), Decimal(0))
    return [f"Total {columns[2]} and total {columns[3]} differ by {abs(gap):,f}."] if gap else []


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
