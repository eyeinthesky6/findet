"""Read what the rows of one table are: total lines, units in a heading, accounts and matching balances.

answer_figures.py uses this before it adds rows up. discover.py uses it to describe a folder. Every rule here
compares numbers or headings in the records. None of them guesses what a business does.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, NamedTuple

from finmath import FinDataError, currency_minor_unit, parse_decimal

Row = dict[str, Any]
_BARE_TOTAL = re.compile(r"(?:grand\s+|sub.?\s*|net\s+)?totals?\s*:?", re.I)
_TOTAL_WORD = re.compile(r"^(?:grand\s+|sub.?\s*|net\s+)?totals?\b|\btotals?\s*(?:\([^)]*\))?\s*:?$|^sum\b", re.I)
_KEY = re.compile(r"(?:^|_|\b)(?:id|no|ref|code|voucher|year|phone)\.?(?:$|_|\b)|(?:^|_|\b)account\s*$|\ba/c\b|\b(?:mobile|ifsc|iban)\b", re.I)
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
    try:
        return parse_decimal(str(raw).strip(), "cell")
    except (FinDataError, TypeError, ValueError):
        return None


def _text(row: Row, header: str) -> str:
    return str(row.get(header) if row.get(header) is not None else "").strip()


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


def total_lines(headers: Sequence[str], rows: Sequence[Row]) -> TotalLines:
    """Find lines that repeat the rows above them.

    A line is a total when its amount equals the rows above and it is labelled or left blank like one. A total label with
    another amount is reported as unsure. An ordinary row that happens to equal the rows above is only pointed out.
    """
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
    return bool(re.search(r"\bparticulars\b", text, re.I)) and not re.search(r"balance|cheque|chq|\bvalue d", text, re.I) and (
        not re.search(r"\bdate\b", text, re.I) or bool(re.search(r"\bvch\b|voucher|journal", text, re.I)))


def is_books(headers: Sequence[str]) -> bool:
    """A ledger, journal or trial balance has both a debit and a credit side and names accounts."""
    text = " ".join(headers).replace("_", " ")
    return bool(re.search(r"\bdebit|\bdr\b", text, re.I) and re.search(r"\bcredit|\bcr\b", text, re.I) and (re.search(r"\baccount|\bledger\b", text, re.I) or _lists_particulars(headers)))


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
