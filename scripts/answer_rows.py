"""Read what the rows of one table are: total lines, units in a heading, accounts and matching balances.

answer_figures.py uses this before it adds rows up. discover.py uses it to describe a folder. Every rule here
compares numbers or headings in the records. None of them guesses what a business does.
"""
from __future__ import annotations

import re
from collections import Counter, OrderedDict
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from copy import copy, deepcopy
from decimal import Decimal
from functools import lru_cache, wraps
from typing import Any, NamedTuple, TypeVar

from finmath import FinDataError, currency_minor_unit, parse_decimal

Row = dict[str, Any]
T = TypeVar("T")
_BARE_TOTAL = re.compile(r"(?:grand\s+|sub.?\s*|net\s+)?totals?\s*:?", re.I)
_TOTAL_WORD = re.compile(r"^(?:grand\s+|sub.?\s*|net\s+)?totals?\b|\btotals?\s*(?:\([^)]*\))?\s*:?$|^sum\b", re.I)
_KEY = re.compile(r"(?:^|_|\b)(?:id|no|ref|code|voucher|year|phone|trn|tin|ein|pan|gstin|hsn|sac)\.?(?:$|_|\b)|(?:^|_|\b)account\s*$|\ba/c\b|\b(?:mobile|ifsc|iban)\b", re.I)
_UNIT = re.compile(
    r"(?:^|[\s_(/'\u2019-])(?:(?P<minor>cents?|paise|paisa|pence|fils|minor(?:[\s_]units?)?)|(?P<thousand>0{3}s?|thousands?)|(?P<lakh>lakhs?|lacs?)"
    r"|(?P<crore>crores?)|(?P<million>millions?|mn)|(?P<billion>billions?|bn))(?=$|[\s_)/-])", re.I)
_SCALE = {"thousand": 10 ** 3, "lakh": 10 ** 5, "million": 10 ** 6, "crore": 10 ** 7, "billion": 10 ** 9}
_UNIT_NAME = {"minor": "cents", "thousand": "thousands", "lakh": "lakhs", "crore": "crores", "million": "millions", "billion": "billions"}
# Money that belongs to someone else until it is returned or earned.
_HELD = re.compile(r"\bdeposits?\b|\bescrow\b|\bin trust\b|\bclient money\b|\badvances? (?:from|received)\b|\bcustomer advances?\b|\bretentions?\b", re.I)
_OWED_BY_US = re.compile(r"payable|liabilit|held|refundable|received|customer|client|advance", re.I)
# Words that name a kind of file or account, not the thing it is about.
_PLAIN = frozenset({
    "accou", "account", "amoun", "and", "asset", "balan", "charges", "closi", "cost", "costs", "daily", "data", "detai", "entri",
    "entry", "expen", "file", "for", "gener", "invoi", "item", "items", "ledge", "liabi", "list", "log", "main", "month",
    "open", "openi", "paid", "payab", "payme", "recei", "regis", "repor", "sched", "state", "summa", "the", "total", "trial",
    "yearl",
})


def number(raw: Any) -> Decimal | None:
    return _number(str(raw).strip())


@lru_cache(maxsize=262_144)
def _number(text: str) -> Decimal | None:
    try:
        return parse_decimal(text, "cell")
    except (FinDataError, TypeError, ValueError):
        return None


def words(header: str) -> str:
    """A heading as separate words: 'DueDate', 'due_date' and '*Due Date' are the same."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", header.replace("_", " ")).lstrip("* ")


def runs_on(header: str, headers: Sequence[str]) -> bool:
    """True for a balance that carries on from row to row. In a list of bills, 'Balance' is what is still owed on each one."""
    name = words(header)
    if not re.search(r"balance", name, re.I) or re.search(r"\b(?:open|due|outstanding|unpaid|remaining)\b", name, re.I):
        return False
    others = [words(h) for h in headers if h != header]
    if any(re.search(r"\bdue\b", h, re.I) for h in others):
        return False
    moves = any(re.search(r"withdraw|debit|paid out|money out", h, re.I) for h in others) or (
        # A customer or supplier statement: what was billed and what was paid, each in its own column.
        any(re.search(r"\bcharges?\b", h, re.I) for h in others) and any(re.search(r"\b(?:payments?|receipts?|credits?)\b", h, re.I) for h in others))
    return moves or not any(re.search(r"\b(?:invoice|bill)\b", h, re.I) for h in others)


def _text(row: Row, header: str) -> str:
    return str(row.get(header) if row.get(header) is not None else "").strip()


_ScanCache = OrderedDict[tuple[str, int, tuple[str, ...]], tuple[Any, Any]]
table_scans: ContextVar[_ScanCache | None] = ContextVar("table_scans", default=None)


def _scan_once(scan: Callable[[Sequence[str], Sequence[Row]], T]) -> Callable[[Sequence[str], Sequence[Row]], T]:
    """Remember the result for a loaded table, which is a tuple that nobody changes. A list of chosen rows is scanned each time."""
    @wraps(scan)
    def once(headers: Sequence[str], rows: Sequence[Row]) -> T:
        scanned = table_scans.get()
        if scanned is None or not isinstance(rows, tuple):
            return scan(headers, rows)
        key = (scan.__name__, id(rows), tuple(headers))
        if key not in scanned:
            # Holding the rows keeps their id from being used for another table.
            scanned[key] = (rows, scan(headers, rows))
            if len(scanned) > 128:
                scanned.popitem(last=False)
        found: T = scanned[key][1]
        return deepcopy(found) if isinstance(found, TotalLines) else copy(found)
    return once


@_scan_once
def amount_columns(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    result = []
    for header in headers:
        filled = [v for r in rows if (v := _text(r, header))]
        if filled and not _KEY.search(header) and sum(1 for v in filled if number(v) is not None) * 2 > len(filled):
            result.append(header)
    return result


class TotalLines(NamedTuple):
    left_out: list[int]
    unsure: dict[int, str]
    possible: list[int]


@_scan_once
def total_lines(headers: Sequence[str], rows: Sequence[Row]) -> TotalLines:
    """Find lines that repeat the rows above them.

    A line is a total when its amount equals the rows above and it is labelled or left blank like one. A total label with
    another amount is reported as unsure. An ordinary row that happens to equal the rows above is only pointed out.
    """
    if grouped := _group_lines(headers, rows):
        return TotalLines(grouped, {}, [])
    amounts = amount_columns(headers, rows)
    words = [h for h in headers if h not in amounts]
    filled = Counter(h for r in rows for h in words if _text(r, h))
    usual = [h for h in words if filled[h] * 2 > len(rows)]
    whole = dict.fromkeys(amounts, Decimal(0))
    block = dict.fromkeys(amounts, Decimal(0))
    found = TotalLines([], {}, [])
    above = in_block = 0
    for row in rows:
        line = int(row["_source_row"])
        values = {h: v for h in amounts if (v := number(row.get(h))) is not None}
        label = next((t for h in headers[:8] if h in words and (t := _text(row, h)) and _TOTAL_WORD.search(t)), "")
        bare = bool(label) and bool(_BARE_TOTAL.fullmatch(label))
        equal = any(bool(v) and (above >= 2 and v == whole[h] or in_block >= 2 and v == block[h] or bool(label) and above > 0 and v == whole[h])
                    for h, v in values.items())
        sparse = sum(1 for h in usual if _text(row, h)) * 2 <= len(usual)
        # Most kinds of total line leave out the date, the reference or the name that every other row has.
        shorter = any(not _text(row, h) for h in usual)
        if bare or values and equal and (label or sparse and (shorter or not usual)):
            found.left_out.append(line)
            block = dict.fromkeys(amounts, Decimal(0))
            in_block = 0
            continue
        if values and label and shorter:
            found.unsure[line] = label
        elif above >= 3 and any(values.values()) and all(v == whole[h] for h, v in values.items() if v):
            found.possible.append(line)
        for h, v in values.items():
            whole[h] += v
            block[h] += v
        above += 1
        in_block += 1
    return found


def _group_lines(headers: Sequence[str], rows: Sequence[Row]) -> list[int]:
    """The group lines and closing totals of a trial balance that lists each group above its own accounts.

    The figures have to prove it: every row belongs to a group, and each group line equals the net of the accounts below it.
    """
    columns = ledger_columns(headers)
    if not columns or re.search(r"\bdate\b", " ".join(headers).replace("_", " "), re.I):
        return []
    _, name, debit, credit = columns
    sides = [(number(r.get(debit)) or Decimal(0), number(r.get(credit)) or Decimal(0)) for r in rows]
    end = len(rows)
    while end and _TOTAL_WORD.search(_text(rows[end - 1], name)):
        end -= 1
    if end < 5:
        return []
    upto = [Decimal(0)]
    for debits, credits_ in sides[:end]:
        upto.append(upto[-1] + debits - credits_)
    following: list[int | None] = [None] * end  # Where the next group starts when a group line stands here.
    nearest = {upto[end]: end}  # The first later place, by running total, where the rest can be split into groups.
    for i in range(end - 2, -1, -1):
        if i + 2 < end and following[i + 2] is not None:
            nearest[upto[i + 2]] = i + 2
        following[i] = nearest.get(upto[i + 1] * 2 - upto[i])
    groups, at = [], 0
    while at < end:
        after = following[at]
        if after is None:
            return []
        groups.append(at)
        at = after
    if len(groups) < 2 or len(groups) * 2 >= end:
        return []
    lines = set(groups)
    whole = [sum((sides[i][side] for i in range(end) if i not in lines), Decimal(0)) for side in (0, 1)]
    if any(value and value != whole[side] for i in range(end, len(rows)) for side, value in enumerate(sides[i])):
        return []
    return [int(rows[i]["_source_row"]) for i in (*groups, *range(end, len(rows)))]


def fill_entries(headers: Sequence[str], rows: Sequence[Row]) -> tuple[list[Row], list[str]]:
    """Repeat the date and number of an entry on its other lines, where a day book writes them on the first line only.

    The figures have to prove it: the debits and credits of the entries read this way agree.
    """
    named = [(h, h.replace("_", " ")) for h in headers]
    day = next((h for h, w in named if re.search(r"\bdate\b", w, re.I)), "")
    debit, credit = (next((h for h, w in named if re.search(p, w, re.I)), "") for p in (r"\bdebits?\b|\bdr\b", r"\bcredits?\b|\bcr\b"))
    if not (day and debit and credit) or not rows or not _text(rows[0], day) or sum(1 for r in rows if not _text(r, day)) * 3 < len(rows):
        return list(rows), []
    entries: list[list[int]] = []
    for i, r in enumerate(rows):
        if _text(r, day):
            entries.append([i])
        elif not any(_TOTAL_WORD.search(_text(r, h)) for h in headers) and (number(r.get(debit)) is not None or number(r.get(credit)) is not None):
            entries[-1].append(i)
    long = [e for e in entries if len(e) > 1]
    agree = [e for e in long if sum((number(rows[i].get(debit)) or Decimal(0)) - (number(rows[i].get(credit)) or Decimal(0)) for i in e) == 0]
    if len(long) < 2 or len(agree) * 20 < len(long) * 19:
        return list(rows), []
    amounts = {debit, credit, *amount_columns(headers, rows)}  # An amount written once for the whole entry stays on its own line.
    once = [h for h in headers if h not in amounts and not any(_text(rows[i], h) for e in long for i in e[1:]) and any(_text(rows[e[0]], h) for e in long)]
    filled = list(rows)
    for entry in long:
        first = {h: rows[entry[0]].get(h) for h in once}
        for i in entry[1:]:
            filled[i] = {**rows[i], **first}
    return filled, once


def heading_unit(heading: str) -> str:
    """Return cents, thousands, lakhs and so on when a heading says its amounts are not in whole currency units."""
    m = _UNIT.search(heading)
    return _UNIT_NAME[next(k for k, v in m.groupdict().items() if v)] if m else ""


_TITLE_UNIT = re.compile(
    r"(?:\bin\s+|\(\s*)(?:the\s+)?(?:(?:[\u20b9$\u20ac\u00a3\u00a5]|rs\.?|[A-Z]{3})\s*)?(?:in\s+)?(['\u2019]?0{3}s?|thousands?|lakhs?|lacs?|crores?|millions?|mn|billions?|bn|cents|paise|pence|fils)\b", re.I)


def title_unit(titles: Sequence[str]) -> str:
    """The unit that a line above the table gives for all its amounts, such as '(Rs. in lakhs)'. A limit of 'Rs 2.5 crore' is not one."""
    return next((heading_unit(m[1]) for t in titles if (m := _TITLE_UNIT.search(t))), "")


def unit_factor(unit: str, currency: str) -> Decimal:
    """How many whole currency units one unit of the column is worth."""
    m = _UNIT.fullmatch(" " + unit.strip())
    if not m:
        raise FinDataError(f"\"unit\" is cents, thousands, lakhs, millions, crores or billions, not '{unit}'.")
    kind = next(k for k, v in m.groupdict().items() if v)
    return currency_minor_unit(currency) if kind == "minor" else Decimal(_SCALE[kind])


def ledger_columns(headers: Sequence[str]) -> tuple[str, str, str, str] | None:
    """Account code, account name, debit and credit columns when each row is one account or one posting to it."""
    def pick(pattern: str) -> list[str]:
        return [h for h in headers if re.search(pattern, h.replace("_", " "), re.I)]

    debit = [h for h in pick(r"\bdebits?\b|\bdr\b") if not re.search(r"account|name|code", h, re.I)]
    credit = [h for h in pick(r"\bcredits?\b|\bcr\b") if not re.search(r"account|name|code", h, re.I)]
    accounts = [h for h in pick(r"\baccount|\bledger\b|\bhead\b") if h not in (*debit, *credit)] or (pick(r"^particulars$") if _lists_particulars(headers) else [])
    if not debit or not credit or not accounts:
        return None
    name = next((h for h in accounts if re.search(r"name|title|ledger|head", h, re.I)), accounts[-1])
    code = next((h for h in accounts if h != name), "")
    return code, name, debit[0], credit[0]


def _lists_particulars(headers: Sequence[str]) -> bool:
    """Some accounting programs head the account names 'Particulars'. A bank statement does too, but it has dates and no voucher."""
    text = " ".join(headers)
    if not re.search(r"\bparticulars\b", text, re.I) or re.search(r"cheque|chq|\bvalue d", text, re.I):
        return False
    return not re.search(r"\bdate\b", text, re.I) or not re.search(r"balance", text, re.I) and bool(re.search(r"\bvch\b|voucher|journal", text, re.I))


def is_books(headers: Sequence[str]) -> bool:
    """A ledger, journal or trial balance has both a debit and a credit side and names accounts."""
    text = " ".join(headers).replace("_", " ")
    return bool(re.search(r"\bdebit|\bdr\b", text, re.I) and re.search(r"\bcredit|\bcr\b", text, re.I) and (re.search(r"\baccount|\bledger\b", text, re.I) or _lists_particulars(headers)))


@_scan_once
def accounts(headers: Sequence[str], rows: Sequence[Row]) -> list[tuple[str, str, Decimal, int]]:
    """Every account of a trial balance as (code, name, debit less credit, row). Empty for any other table."""
    columns = ledger_columns(headers)
    if not columns or not rows:
        return []
    code, name, debit, credit = columns
    skip = set(total_lines(headers, rows).left_out)
    found = [(_text(r, code) if code else "", _text(r, name), (number(r.get(debit)) or Decimal(0)) - (number(r.get(credit)) or Decimal(0)),
              int(r["_source_row"])) for r in rows if _text(r, name) and r["_source_row"] not in skip]
    names = {(c, n) for c, n, _, _ in found}
    return found if len(names) == len(found) else []


def money_held(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    """Accounts that hold other people's money, such as security deposits owed back to customers."""
    return [name for _, name, balance, _ in accounts(headers, rows) if balance < 0 and _HELD.search(name) and _OWED_BY_US.search(name)]


def left_out_accounts(headers: Sequence[str], rows: Sequence[Row], used: set[int]) -> list[str]:
    """Income and cost accounts that a profit figure misses, going by the account numbers it does use."""
    listed = accounts(headers, rows)
    codes = {row: int(code) for code, _, _, row in listed if code.isdigit()}
    chosen = [codes[row] for row in used if row in codes]
    if not chosen or len(codes) * 2 <= len(listed):
        return []
    return [f"{code} {name}" for code, name, balance, row in listed if row in codes and codes[row] >= min(chosen) and row not in used and balance]


def _stems(text: str) -> set[str]:
    return {s for w in re.findall(r"[a-z]{3,}", text.casefold().replace("_", " ")) if (s := w.rstrip("s")[:5]) not in _PLAIN and w not in _PLAIN}


@_scan_once
def one_way(headers: Sequence[str], rows: Sequence[Row]) -> bool:
    """False when rows go both ways, such as deposits received and returned, so that a plain total is not a balance."""
    words = [h for h in headers if h not in amount_columns(headers, rows)]
    return not any(re.search(r"\b(?:returned|refund(?:ed)?|repaid|released|withdrawn|reversed|paid\s+(?:out|back)|out|adjusted|closed)\b", _text(r, h), re.I)
                   for h in words if len({_text(r, h) for r in rows}) <= 12 for r in rows)


class Difference(NamedTuple):
    """A file whose total is close to, but not equal to, the ledger accounts named after the same thing."""
    file: str
    column: str
    book: str
    accounts: tuple[tuple[str, str], ...]
    account_rows: tuple[int, ...]
    gap: Decimal
    text: str
    # What the ledger account changes by, debit less credit, if the file is right.
    account_change: Decimal


def balance_leads(books: dict[str, list[tuple[str, str, Decimal, int]]], measures: dict[str, dict[str, Decimal]]) -> list[Difference]:
    """Compare each file's total with the ledger accounts named after the same thing.

    Both sides are plain additions. A lead needs every naming word of the file in the account and a gap of at most a tenth.
    A file that agrees with any single account or with the whole group gives no lead.
    """
    leads: dict[tuple[str, ...], Difference] = {}
    for book, listed in books.items():
        for name, columns in measures.items():
            wanted = _stems(re.sub(r"\.\w+(?=$|#)", " ", name.rpartition("/")[2]))
            if not wanted or name.rpartition("/")[0] != book.rpartition("/")[0]:
                continue
            for side in (1, -1):
                same = [(c, n, abs(b), row) for c, n, b, row in listed if b * side > 0 and wanted <= _stems(n)]
                if not same:
                    continue
                groups = [[a] for a in same] + ([same] if len(same) > 1 else [])
                agree = {sum((a[2] for a in g), Decimal(0)) for g in groups}
                if any(v in agree for v in columns.values()):
                    continue
                for group in groups:
                    held = sum((a[2] for a in group), Decimal(0))
                    for column, value in columns.items():
                        gap = abs(value - held)
                        if not value or gap * 10 > held:
                            continue
                        key = (book, *(f"{c} {n}".strip() for c, n, _, _ in group))
                        text = (f"{name} {column} comes to {value:,f}. {' + '.join(key[1:])} in {book.rpartition('/')[2]} comes to {held:,f}. "
                                f"The gap is {gap:,f}.")
                        if key not in leads or gap < leads[key].gap:
                            leads[key] = Difference(name, column, book, tuple((c, n) for c, n, _, _ in group), tuple(r for *_, r in group), gap, text, side * (value - held))
    return sorted(leads.values(), key=lambda lead: lead.text)[:6]


class Trace(NamedTuple):
    rows: tuple[int, ...]
    accounts: tuple[str, ...]
    text: str


_ACCOUNT_NUMBER = re.compile(r"(?<!\d)\d{4,}(?!\d)")


def numbered_leads(book: str, listed: list[tuple[str, str, Decimal, int]], statements: dict[str, tuple[str, str, Decimal]]) -> list[Difference]:
    """Compare the closing balance of each bank statement with the one ledger account that carries its account number.

    'statements' holds the balance column, the text that names the account, and the closing balance, by file with the newest last.
    """
    leads: dict[int, Difference | None] = {}
    for name, (column, about, value) in statements.items():
        numbers = set(_ACCOUNT_NUMBER.findall(about))
        same = [(c, n, b, row) for c, n, b, row in listed
                if any(whole.endswith(part) for part in _ACCOUNT_NUMBER.findall(n) if not re.fullmatch(r"(?:19|20)\d\d", part) for whole in numbers)]
        if len(same) != 1 or not value:
            continue
        code, account, balance, row = same[0]
        held, gap = abs(balance), abs(abs(value) - abs(balance))
        leads[row] = None
        if gap and gap * 10 <= held:
            label = f"{code} {account}".strip()
            leads[row] = Difference(name, column, book, ((code, account),), (row,), gap, f"{name} {column} comes to {abs(value):,f}. {label} in "
                                    f"{book.rpartition('/')[2]} comes to {held:,f}. The gap is {gap:,f}.", (1 if balance > 0 else -1) * (abs(value) - held))
    return [lead for lead in leads.values() if lead]


def trace_difference(lead: Difference, listed: Sequence[tuple[str, str, Decimal, int]], headers: Sequence[str], rows: Sequence[Row],
                     journal_headers: Sequence[str], journal: Sequence[Row]) -> Trace | None:
    """Find the file's rows that the ledger holds in another account.

    A row is matched to a posting by its amount and a reference or party that few postings share. The rows are reported
    only when they add up to the whole gap, so a chance match explains nothing.
    """
    def cells(row: Row, among: Sequence[str]) -> set[str]:
        return {t.casefold() for h in among if (t := _text(row, h))}

    def label(code: str, name: str) -> str:
        return f"{code} {name}".strip()

    known = {key.casefold(): label(c, n) for c, n, _, _ in listed for key in (c, n) if key}
    wanted = {label(c, n) for c, n in lead.accounts}
    amounts = amount_columns(journal_headers, journal)
    postings = [(cells(p, journal_headers), {v for h in amounts if (v := number(p.get(h))) is not None}) for p in journal]
    seen = Counter(t for texts, _ in postings for t in texts)
    words = [h for h in headers if h not in amount_columns(headers, rows)]
    skip = set(total_lines(headers, rows).left_out)
    elsewhere: list[tuple[int, str, Decimal, set[str]]] = []
    usual: set[str] = set()
    for row in rows:
        value = number(row.get(lead.column))
        if not value or row["_source_row"] in skip:
            continue
        keys = {t for t in cells(row, words) if len(t) >= 3 and re.search(r"[a-z]", t) and 1 <= seen[t] <= 5}
        touched = [{known[t] for t in texts if t in known} for texts, sums in postings if value in sums and keys & texts]
        if not touched:
            continue
        if any(t & wanted for t in touched):
            usual |= set().union(*touched)
        else:
            name = next((t for h in words if re.search(r"name|party|customer|supplier|vendor|employee", h, re.I) and re.search(r"[A-Za-z]{3}", t := _text(row, h))), "")
            elsewhere.append((int(row["_source_row"]), name, value, set().union(*touched)))
    if not elsewhere or abs(sum((v for _, _, v, _ in elsewhere), Decimal(0))) != lead.gap:
        return None
    others = set.intersection(*(t for *_, t in elsewhere)) - usual
    if not others:
        return None
    lines, names = [n for n, *_ in elsewhere], [n for _, n, *_ in elsewhere if n]
    place = " and ".join(sorted(others))
    return Trace(tuple(lines), tuple(sorted(others)), (
        f"Row{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines[:8]))} of {lead.file}{' (' + ', '.join(names[:8]) + ')' if names else ''} "
        f"{'are' if len(lines) > 1 else 'is'} in {place} in the ledger, not in {' or '.join(sorted(wanted))}. That is the whole gap. "
        f"If {lead.file} is right, {place} is misstated by {lead.gap:,f}, and so is every total or profit that includes it."))
