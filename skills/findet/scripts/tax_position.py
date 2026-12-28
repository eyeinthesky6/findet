"""Work out the sales tax position (GST, VAT or similar) from a company's own tax register and compare it with the other records.

The column names, tax name, filing dates and frequency all come from the records. Nothing here is particular to one country,
except that the UAE and UK rule checks are run on the same rows when the company is there.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import answer_figures as figures
from answer_rows import accounts, amount_columns, ledger_columns, number
from answer_wording import RULE_DAY, month_refs, rule_date
from checks.statutory_common import INPUT, OUTPUT, SIDE_FIELDS, token, trade_side
from checks.uae_statutory import check_uae_statutory_audit
from checks.uk_statutory import check_uk_statutory_audit
from due_dates import dates_in
from finmath import FinDataError
from jurisdictions import normalize_jurisdiction

Row = dict[str, Any]
Need = tuple[str, str]
_SALES_TAX = r"\b(?:gst|vat|hst|gstr\w*|(?:[cis]|ut)gst|(?:sales|indirect|input|output)[\s-]+tax)\b"
_OTHER_TAX = re.compile(
    r"\b(?:income|corporat\w+|company|profits?|payroll|salary|professional|property|road|advance|deferred|council|withh\w+|tds|wht|tcs|paye|ct)\b"
    r"|\bdeducted\s+at\s+source\b", re.I)
_QUESTION = re.compile(rf"{_SALES_TAX}|\btax(?:es)?\b", re.I)
_ASKS_AMOUNT = re.compile(
    r"\bhow\s+much\b|\b(?:owe|owing|run\s+up|set\s+aside|payable|refund|reclaim|claim\s+back|liab\w+)\b|\bwhat\b[^.?!]*\b(?:pay|owe|due)\b", re.I)
_ASKS_DATE = re.compile(r"\bwhen\b|\bby\s+what\s+date\b|\bdeadline\b|\bdue\s+date\b|\bdate\b[^.?!]*\bdue\b|\blast\s+date\b", re.I)
_TAX_COLUMN = re.compile(r"\b(?:tax|vat|gst|hst|igst|cgst|sgst|utgst)\b", re.I)
_NOT_TAX_AMOUNT = re.compile(r"\b(?:net|before|ex|excl\w*|incl\w*|with|rate|percent|withh\w+|tds|tcs|income|base|status|type|code|reg\w*|number|no|id)\b|%", re.I)
_PARTS = {"igst", "cgst", "sgst", "utgst"}
_NOTHING = re.compile(r"\b(?:nil|zero|nothing|no\s+(?:net\s+)?(?:gst|vat|sales\s+tax|tax))\b", re.I)
_CLAIMED = re.compile(r"\b(?:claimed|reclaimed|claimable|eligible|allowed)\b", re.I)
_ACCOUNT = re.compile(rf"{_SALES_TAX}", re.I)
_NOT_BALANCE = re.compile(r"\b(?:expense|cost|penalt\w+|fine|interest|irrecoverable|revenue|income)\b", re.I)
_PAID_OUT = re.compile(r"\b(?:out|paid|withdrawals?|debit|dr|payments?|spent)\b", re.I)
_BANK_FEE = re.compile(r"\b(?:charges?|chgs?|fees?|commission)\b", re.I)  # 'GST on bank charges' is not a payment of the company's own tax.
_NET_COLUMN = re.compile(r"\b(?:taxable|net)\b", re.I)
_REGISTRATION = re.compile(r"\b(?:gstin|trn|vat\s+(?:reg\w*|no|number|id)|tax\s+(?:reg\w*|id|no|number)|registration)\b", re.I)
SALES, PURCHASES, NET, REFUND = "Tax on sales", "Tax on purchases", "Net tax to pay", "Net tax to claim back"
STATEMENT, PAID, UNPAID = "Purchase tax on supplier statement", "Tax payment for an earlier period", "Earlier tax still unpaid"
UNPAID_DUE = "Earlier tax due"
_CREDIT = "_credit_note"  # Marks the rows of a register that are credit notes.
_KIND_FIELDS = {"record_type", "document_type", "doc_type", "voucher_type", "transaction_type", "type", "kind"}


class Position(NamedTuple):
    """The figures to offer, the plain facts behind them, and what an answer about the amount or the date has to say."""
    figures: list[Row]
    facts: list[str]
    needs: list[str]
    problems: list[tuple[str, str, Any]]
    order: str = ""


def asks_tax(question: str) -> bool:
    """A question about GST, VAT or sales tax. Income, payroll and withheld taxes have their own records."""
    return bool(re.search(_SALES_TAX, question, re.I) or _QUESTION.search(question) and not _OTHER_TAX.search(question))


def _words(header: str) -> str:
    return re.sub(r"[_\W]+", " ", header).strip()


def _net_description(value: Decimal) -> str:
    if not value:
        return "0 (both sides agree)"
    side = "sales" if value > 0 else "purchases"
    return f"{_money(value)} (tax on {side} is higher)"


def _money(value: Decimal) -> str:
    return f"{abs(value):,}"


def _tax_columns(headers: Sequence[str], rows: Sequence[Row]) -> list[str]:
    found = [h for h in amount_columns(headers, rows) if _TAX_COLUMN.search(_words(h)) and not _NOT_TAX_AMOUNT.search(_words(h).replace("%", " rate"))]
    whole = [h for h in found if not _PARTS & set(_words(h).casefold().split())]
    return whole[:1] if len(whole) == 1 else found if not whole else []


class _Register(NamedTuple):
    path: Path
    side: str
    tax: list[str]
    claimed: str
    sales: list[Row]
    purchases: list[Row]
    order: str
    dated: str
    unlabelled: int
    late: list[Row]
    kind: str  # The column that says a row is a credit note.

    def purchase_columns(self) -> list[str]:
        return [self.claimed] if self.claimed else self.tax


def _total(rows: Sequence[Row], columns: Sequence[str]) -> Decimal:
    """Add up the tax. A credit note lowers it, whether its amount is written as a positive or a negative number."""
    amounts = ((number(r.get(c)) or Decimal(0), r.get(_CREDIT)) for r in rows for c in columns)
    return sum((-abs(amount) if credit else amount for amount, credit in amounts), Decimal(0))


def _credit_column(headers: Sequence[str], rows: Sequence[Row], side: str) -> str:
    """The column that says which rows are credit notes."""
    return next((h for h in (side, *headers) if (h == side or token(h) in _KIND_FIELDS)
                 and any("credit_note" in token(r.get(h)) for r in rows)), "")


def _register(path: Path, months: list[str], order: str) -> _Register | None:
    """A table whose rows are each labelled as a sale or a purchase and carry a tax amount."""
    headers, rows = figures.table(path)
    side = next((h for h in headers if token(h) in SIDE_FIELDS and sum(1 for r in rows if trade_side(r.get(h))) * 2 > len(rows)), "")
    tax = _tax_columns(headers, rows)
    if not side or not tax:
        return None
    dated, proven = figures.file_dates(path, order)
    if not proven:
        proven = figures.date_order([v for p in figures.tables_in(path.parent) for v in figures._all_date_text(p)])
    skip = set(figures.file_totals(path).left_out)
    kind = _credit_column(headers, rows, side)
    held = [{**r, _CREDIT: bool(kind) and "credit_note" in token(r.get(kind))} for r in rows if r["_source_row"] not in skip]
    late: list[Row] = []
    if dated:
        month_of = {r["_source_row"]: f"{d:%Y-%m}" if (d := figures.cell_date(r.get(dated), proven)) else "" for r in held}
        inside = [r for r in held if month_of[r["_source_row"]] in months]
        # A register for one period may claim a bill from an earlier month. A file that also holds other months' sales is a running list.
        if inside and all(month_of[r["_source_row"]] in months for r in held if trade_side(r.get(side)) != INPUT):
            late = [r for r in held if "" < month_of[r["_source_row"]] < months[0]]
        if len(late) * 2 > len(inside):
            late = []
        held = [*inside, *late]
    elif not set(figures.source_months(path)) & set(months):
        return None
    if not held:
        return None
    purchases = [r for r in held if trade_side(r.get(side)) == INPUT]
    claimed = next((h for h in headers if h not in tax and _CLAIMED.search(_words(h)) and purchases
                    and all(number(r.get(h)) is not None for r in purchases)), "")
    sales = [r for r in held if trade_side(r.get(side)) == OUTPUT]
    return _Register(path, side, tax, claimed, sales, purchases, proven, dated, len(held) - len(sales) - len(purchases), late, kind)


def _month_name(month: str) -> str:
    return f"{calendar.month_name[int(month[5:])]} {month[:4]}"


def _earlier_month(month: str, back: int) -> str:
    index = int(month[:4]) * 12 + int(month[5:]) - 1 - back
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _long(day: date) -> str:
    return f"{day.day} {calendar.month_name[day.month]} {day.year}"


class _Ledger(NamedTuple):
    path: Path
    owed: Decimal
    opening: Decimal | None
    name_column: str
    parts: list[tuple[int, str, list[str]]]  # What is owed: the sign, the column and the accounts of each sum.
    opening_parts: list[tuple[int, str, list[str]]]


def _balance_signs(r: Row, opening: str, debit: str, credit: str, closing: str) -> set[int]:
    """1 when the row's balance is written as money owed, -1 when it is written as debit less credit. Both when nothing moved."""
    first, last, moved = _total([r], [opening]), _total([r], [closing]), _total([r], [credit]) - _total([r], [debit])
    return {sign for sign in (1, -1) if first + sign * moved == last}


def _ledger(beside: list[Path]) -> _Ledger | None:
    """What the sales tax accounts of a trial balance say is owed, and what they opened with when the table shows it."""
    for path in beside:
        headers, rows = figures.table(path)
        columns = ledger_columns(headers)
        named = {row: name for _, name, _, row in accounts(headers, rows) if _is_tax_account(name)}
        if not columns or not named:
            continue
        _, name_column, debit, credit = columns
        chosen = [r for r in rows if r["_source_row"] in named]
        names = list(named.values())
        opening, closing = (next((h for h in amount_columns(headers, rows) if re.search(p, _words(h), re.I)), "") for p in (r"\bopening\b", r"\b(?:closing|ending)\b"))
        if not opening or not closing:
            parts = [(sign, c, names) for sign, c in ((1, credit), (-1, debit)) if any(number(r.get(c)) is not None for r in chosen)]
            return _Ledger(path, _total(chosen, [credit]) - _total(chosen, [debit]), None, name_column, parts, [])
        # Some tables show every balance as a positive number, others show what is owed as a negative one.
        positive = any(_balance_signs(r, opening, debit, credit, closing) == {1} for r in rows)
        held: dict[int, list[Row]] = {1: [], -1: []}
        for r in chosen:
            fits = _balance_signs(r, opening, debit, credit, closing)
            if not fits:
                return None
            owed = positive and not re.search(r"\b(?:input|recoverable|receivable|refund\w*)\b", named[r["_source_row"]], re.I)
            held[fits.pop() if len(fits) == 1 else 1 if owed else -1].append(r)
        totals = {c: sum((sign * _total(part, [c]) for sign, part in held.items()), Decimal(0)) for c in (opening, closing)}
        first, last = ([(sign, c, [named[r["_source_row"]] for r in part]) for sign, part in held.items() if part] for c in (opening, closing))
        return _Ledger(path, totals[closing], totals[opening], name_column, last, first)
    return None


def _ledger_figures(ledger: _Ledger, parts: list[tuple[int, str, list[str]]], source: str, label: str, stem: str) -> list[Row]:
    """One sum for each sign, and the amount owed as their difference."""
    ends = {1: "credits", -1: "debits"}
    sums = [{"label": f"{stem} {ends[sign]}", "from": source, "sum": column, "where": {ledger.name_column: names}} for sign, column, names in parts]
    # What is owed comes first, so only a table with nothing but amounts to claim back starts with a minus.
    terms = sorted((-sign, f"{'' if sign > 0 else '-'}{{{stem} {ends[sign]}}}") for sign, _, _ in parts)
    return [*sums, {"label": label, "calc": " ".join(term if i == 0 else term.replace("-", "- ", 1) for i, (_, term) in enumerate(terms))}]


def _opening(beside: list[Path]) -> tuple[Path, int, str, Decimal] | None:
    """The sales tax owed at the start, from a list of opening balances."""
    for path in beside:
        if not re.search(r"opening", figures.subject(path), re.I):
            continue
        headers, rows = figures.table(path)
        amounts = amount_columns(headers, rows)
        lines = [r for r in rows if _ACCOUNT.search(line := " ".join(str(r.get(h) or "") for h in headers)) and not _OTHER_TAX.search(line)]
        if len(amounts) == 1 and len(lines) == 1 and (owed := number(lines[0].get(amounts[0]))):
            return path, int(lines[0]["_source_row"]), amounts[0], abs(owed)
    return None


def _payments(beside: list[Path], months: list[str], order: str) -> list[tuple[Path, int, str, Decimal, date]]:
    """Money that left the bank for tax during the period, apart from income, payroll and withheld taxes."""
    found: list[tuple[Path, int, str, Decimal, date]] = []
    for path in beside:
        if not re.search(r"bank", figures.subject(path), re.I):
            continue
        headers, rows = figures.table(path)
        dated, proven = figures.file_dates(path, order)
        columns = [h for h in amount_columns(headers, rows) if _PAID_OUT.search(_words(h)) and not re.search(r"\b(?:in|received)\b", _words(h), re.I)]
        if not dated or len(columns) != 1:
            continue
        for r in rows:
            line = re.sub(r"[_\W]+", " ", " ".join(str(r.get(h) or "") for h in headers))
            paid, day = number(r.get(columns[0])), figures.cell_date(r.get(dated), proven or order)
            if not (paid and day and f"{day:%Y-%m}" in months and _QUESTION.search(line)) or _OTHER_TAX.search(line) or _BANK_FEE.search(line):
                continue
            if (abs(paid), day) not in {(p[3], p[4]) for p in found if p[0] != path}:  # A second copy of the bank record holds the same payment.
                found.append((path, int(r["_source_row"]), columns[0], abs(paid), day))
    return found


class _Filing(NamedTuple):
    path: Path
    row: int
    column: str
    name: str
    day: date
    quarterly: bool
    earlier: date | None
    earlier_month: str


def _filings(beside: list[Path], month: str, order: str) -> list[_Filing]:
    """The company's own calendar rows for this tax, with the date each gives for the month."""
    found, paying = [], []
    plain: dict[tuple[Path, str], list[_Filing]] = {}  # Rows with a date and no month, by file and what they are about.
    for path in beside:
        headers, rows = figures.table(path)
        if not re.search(r"calendar|compliance|filing|due.?date", figures.subject(path), re.I):
            continue
        order_here = figures.file_dates(path, order)[1] or order
        for r in rows:
            line = " ".join(str(r.get(h) or "") for h in headers)
            if not re.search(_SALES_TAX, line.replace("_", " "), re.I) or _OTHER_TAX.search(line):
                continue
            for header in (h for h in headers if re.search(r"\b(?:due|deadline|pay\s+by|date)\b", _words(h), re.I)):
                cell = str(r.get(header) or "")
                rule = RULE_DAY.search(cell)
                day = figures.cell_date(cell, order_here) or (rule_date(rule, month) if rule else None)
                if not day or day < date(int(month[:4]), int(month[5:]), 1):
                    continue
                quarterly = bool(re.search(r"\bquarter", line, re.I))
                before = _earlier_month(month, (int(month[5:]) - 1) % 3 + 1 if quarterly else 1)
                name = next((str(r.get(h)) for h in headers if str(r.get(h) or "").strip()), "Tax")
                filing = _Filing(path, int(r["_source_row"]), header, name, day, quarterly, rule_date(rule, before) if rule else None, before)
                told = [h for h in headers if h != header and not re.search(
                    r"\b(?:due|deadline|date|filed|paid|remind\w*|status|notes?|remarks?|comments?|proof|source)\b", _words(h), re.I)]
                about = {m for h in told for ref in month_refs(str(r.get(h) or "").replace("_", " "), [month]) if not ref.is_date for m in ref.months}
                if quarterly:  # A row for a quarter names its first or last month.
                    about |= {f"{m[:4]}-{n:02d}" for m in about for n in range((int(m[5:]) - 1) // 3 * 3 + 1, (int(m[5:]) - 1) // 3 * 3 + 4)}
                if not rule and about and month not in about:
                    break  # This row is for another month's return.
                found.append(filing)
                kind = " ".join(v for h in told if re.search(r"[A-Za-z]", v := str(r.get(h) or "")))
                if re.search(r"\bpay", kind, re.I):
                    paying.append(filing)
                if not rule and not about:
                    plain.setdefault((path, kind.casefold()), []).append(filing)
                break
    for same in plain.values():
        after = [f for f in same if f"{f.day:%Y-%m}" > month]
        if len(same) > 1 and after:  # One row for each period: the first date after the period ends is this one.
            first = min(after, key=lambda f: f.day)
            found = [f for f in found if f not in same or f is first]
    return [f for f in found if f in paying] or found


def _supplier_statement(beside: list[Path], months: list[str], order: str) -> tuple[Path, list[str], Decimal] | None:
    """The purchase tax that suppliers have reported, where a tax portal gives the company such a statement."""
    for path in beside:
        name = _words(figures.subject(path))
        if re.search(r"\b(?:supplier|vendor|purchase|gstr2b|2b)\b", name, re.I) and re.search(r"\b(?:statement|gstr2b|2b|portal)\b", name, re.I):
            headers, rows = figures.table(path)
            columns = _tax_columns(headers, rows)
            dated, proven = figures.file_dates(path, order)
            skip = set(figures.file_totals(path).left_out)
            held = [r for r in rows if r["_source_row"] not in skip and not (
                dated and (d := figures.cell_date(r.get(dated), proven or order)) and f"{d:%Y-%m}" not in months)]
            if columns and held:
                return path, columns, _total(held, columns)
    return None


def _documents(register: _Register, beside: list[Path], months: list[str]) -> list[str]:
    """Bills whose tax is different in the register and in the invoice list, or that only one of them holds."""
    headers, _ = figures.table(register.path)
    held = [*register.sales, *register.purchases]
    keys = [h for h in headers if re.search(r"\b(?:document|doc|invoice|bill|voucher|reference|ref)\b", _words(h), re.I) and not re.search(r"\bdate\b", _words(h), re.I)]
    if not keys:
        return []
    key, party = keys[0], next((h for h in headers if re.search(r"\b(?:party|supplier|customer|vendor|client|name)\b", _words(h), re.I)), "")
    listed: dict[str, Decimal] = {}
    for r in held:
        listed[str(r.get(key) or "").strip()] = listed.get(str(r.get(key) or "").strip(), Decimal(0)) + _total([r], register.tax)
    notes = []
    seen = Counter((trade_side(r.get(register.side)), str(r.get(key)).strip(), str(r.get(party) or "").strip().casefold(), _total([r], register.tax))
                   for r in held if str(r.get(key) or "").strip())
    if twice := [doc for (_, doc, _, tax), times in seen.items() if times > 1 and tax]:
        notes.append(f"{register.path.name} lists {', '.join(twice[:5])} more than once with the same tax. Check that it is not counted twice.")
    for path in beside:
        columns, rows = figures.table(path)
        tax = _tax_columns(columns, rows)
        if path == register.path or not tax or not rows or re.search(r"statement", figures.subject(path), re.I):
            continue
        column = max(columns, key=lambda h: sum(1 for r in rows if str(r.get(h) or "").strip() in listed))
        same = [r for r in rows if str(r.get(column) or "").strip() in listed]
        if len(same) * 2 < len(rows):
            continue
        billed: dict[str, Decimal] = {}
        for r in same:
            doc = str(r.get(column)).strip()
            billed[doc] = billed.get(doc, Decimal(0)) + _total([r], tax)
        if apart := [doc for doc, amount in billed.items() if abs(amount) != abs(listed[doc])]:
            doc = apart[0]
            notes.append(f"{len(apart)} document(s) have different tax in {register.path.name} and {path.name}, such as {doc}: "
                         f"{_money(listed[doc])} and {_money(billed[doc])}.")
        dated, proven = figures.file_dates(path, register.order)
        absent = [r for r in rows if r not in same and _total([r], tax) and dated
                  and (d := figures.cell_date(r.get(dated), proven or register.order)) and f"{d:%Y-%m}" in months]
        if absent:
            notes.append(f"{len(absent)} row(s) of {path.name} with tax of {_money(_total(absent, tax))} are not in {register.path.name}, such as "
                         f"{str(absent[0].get(column) or '').strip() or 'row ' + str(absent[0]['_source_row'])}.")
    return notes


def _country_rules(register: _Register, country: str, currency: str) -> list[str]:
    """Run the installed UAE or UK VAT rules on the register's own rows. One line for each kind of finding."""
    try:
        place = normalize_jurisdiction(country)
    except ValueError:
        return []
    if place not in {"AE", "UK"}:
        return []
    headers, _ = figures.table(register.path)
    net = next((h for h in headers if _NET_COLUMN.search(_words(h)) and h not in register.tax), "")
    doc = next((h for h in headers if re.search(r"\b(?:document|doc|invoice|bill|ref\w*)\b", _words(h), re.I) and not re.search(r"\bdate\b", _words(h), re.I)), "")
    who = next((h for h in headers if _REGISTRATION.search(_words(h))), "")
    if not net or not doc:
        return []
    books = []
    for side, r in [*((OUTPUT, r) for r in register.sales), *((INPUT, r) for r in register.purchases)]:
        day = figures.cell_date(r.get(register.dated), register.order) if register.dated else None
        books.append({
            "_source_file": register.path.name, "_source_row": r["_source_row"], "side": side, "invoice_id": str(r.get(doc) or ""),
            "net_amount": str(_total([r], [net])), "vat_amount": str(_total([r], register.tax)), "currency": currency,
            **({"trn" if place == "AE" else "vat_number": str(r.get(who) or "")} if who else {}),
            **({"invoice_date": day.isoformat(), "period": f"{day:%Y-%m}"} if day else {})})
    check = check_uae_statutory_audit if place == "AE" else check_uk_statutory_audit
    try:
        found = check(vat_books=books, default_currency=currency)["findings"]
    except (FinDataError, ValueError) as exc:
        return [f"The country rules could not be run on {register.path.name}: {exc}"]
    kinds: dict[str, list[Row]] = {}
    for finding in found:
        # Without a registration column every supplier would look unregistered.
        if who or not re.search(r"trn|vat_number", finding["kind"]):
            kinds.setdefault(finding["kind"], []).append(finding)
    return [str(group[0]["calculation"]) + (f" {len(group) - 1} more like this." if len(group) > 1 else "") for group in list(kinds.values())[:5]]


def _side_figures(register: _Register, title: str, rows: list[Row], columns: list[str], source: str, more: Row) -> list[Row]:
    """The figure for one side. Credit notes written as positive amounts get a figure of their own, which is taken off."""
    def summed(label: str, chosen: list[Row], extra: Row) -> Row:
        sides = list(dict.fromkeys(str(r.get(register.side)) for r in chosen))
        return {"label": label, "from": source, "sum": columns if len(columns) > 1 else columns[0], **({"where": where} if (where := {**({register.side: sides} if register.side else {}), **extra, **more}) else {})}

    credits = [r for r in rows if r.get(_CREDIT)]
    signs = {1 if amount > 0 else -1 for r in credits for c in columns if (amount := number(r.get(c)))}
    if 1 not in signs:
        return [summed(title, rows, {})]
    other = [r for r in rows if not r.get(_CREDIT)]
    kinds = {} if register.kind == register.side else {register.kind: list(dict.fromkeys(str(r.get(register.kind)) for r in credits))}
    plain = {} if register.kind == register.side else {register.kind: list(dict.fromkeys(str(r.get(register.kind)) for r in other))}
    parts = [summed(f"{title} before credit notes", other, plain)] if other else []
    written = {1: ("Tax on credit notes", ">0"), -1: ("Tax on credit notes written as minus", "<0")}
    taken_off = ""
    for sign in sorted(signs, reverse=True):
        name, test = f"{written[sign][0]}, {title.removeprefix('Tax on ')}", written[sign][1]
        if len(signs) == 1:
            parts.append(summed(name, credits, kinds))
            taken_off += f" {'-' if sign > 0 else '+'} {{{name}}}"
            continue
        for column in columns:  # One column can be empty on a credit note that has its tax in another.
            if any((number(r.get(column)) or 0) * sign > 0 for r in credits):
                own = name if len(columns) == 1 else f"{name}, {column}"
                parts.append({**summed(own, credits, {**kinds, column: test}), "sum": column})
                taken_off += f" {'-' if sign > 0 else '+'} {{{own}}}"
    return [*parts, {"label": title, "calc": (f"{{{title} before credit notes}}" if other else "0") + taken_off}]


_NOT_A_REGISTER = re.compile(
    r"\b(?:orders?|quotes?|quotations?|proforma|budget|forecast|plan|estimate\w*|outstanding|age?ing|template|rates?|summary|stock|price\s+list|opening|trial\s+balance|bank|tds|wht)\b", re.I)
_FILED = re.compile(r"\b(?:filed|returns?|statements?|portal|gstr\w*)\b", re.I)  # A copy of the registers sent to or received from the tax office.
_GOODS_BACK = re.compile(r"\b(?:sales?|purchases?|goods)\s+returns?\b(?!\s+(?:filed|filing|form))", re.I)
_NOTE_LIST = re.compile(r"\b(?:credit|debit)\s*(?:notes?|memos?)\b|\b(?:cn|dn)s?\b|\breturns?\s+(?:inward|outward)s?\b", re.I)
_SOLD = re.compile(r"\b(?:sales?|sold|outward|output|revenue|gstr\s*1|customers?|buyers?|clients?)\b", re.I)
_BOUGHT = re.compile(r"\b(?:purchases?|bought|inward|input|bills?|expenses?|gstr\s*2\w?|suppliers?|vendors?|sellers?)\b", re.I)
_DOCUMENT = re.compile(r"\b(?:document|doc|invoice|inv|bill|voucher|vch|receipt|ref|reference|(?:cn|dn|credit\s+note|debit\s+note)(?=\s+(?:no|number)))\b", re.I)
_BANK_NAME = re.compile(r"\b(?:bank|cash|current\s+a/?c|a/?c\s+\d+)\b", re.I)
_TAX_INCLUDED = re.compile(r"\bincl\w*\b[^|]*\b(?:gst|vat|tax)\b", re.I)


def _side_of(path: Path, headers: Sequence[str], root: Path) -> str:
    """'sales', 'purchases' or '' for a list of documents that holds one side only. Its name decides, then its headings, then its folder."""
    folder = path.parent.name if path.parent != root else ""
    for text in (_words(figures.subject(path)), " | ".join(_words(h) for h in headers), _words(folder)):
        sold, bought = bool(_SOLD.search(text)), bool(_BOUGHT.search(text))
        if sold != bought:
            return "sales" if sold else "purchases"
    return ""


def _document_sets(register: _Register) -> list[dict[str, Decimal]]:
    """For each column of document numbers: the tax on each document. Spaces, dashes and capitals make no difference."""
    headers, _ = figures.table(register.path)
    found: list[dict[str, Decimal]] = []
    for h in headers:
        if _DOCUMENT.search(_words(h)) and not re.search(r"\b(?:date|type|value|amount|total)\b", _words(h), re.I):
            held: dict[str, Decimal] = {}
            for r in [*register.sales, *register.purchases]:
                if key := re.sub(r"[\W_]+", "", str(r.get(h) or "")).casefold():
                    held[key] = held.get(key, Decimal(0)) + _total([r], register.tax)
            if held:
                found.append(held)
    return found


class _Repeat(NamedTuple):
    """How one list repeats the documents of another."""
    shared: int
    differs: list[str]
    only: dict[str, Decimal]  # Documents with tax that the counted list does not have.


def _repeats(counted: _Register, other: _Register) -> _Repeat | None:
    """None when the two lists hold different documents."""
    pairs = [(a, b) for a in _document_sets(counted) for b in _document_sets(other)]
    if pairs:
        a, b = max(pairs, key=lambda pair: len(pair[0].keys() & pair[1].keys()))
        same = a.keys() & b.keys()
        if len(same) > 1 or any(a[k] and abs(a[k]) == abs(b[k]) for k in same):
            return _Repeat(len(same), [k for k in same if abs(a[k]) != abs(b[k])], {k: v for k, v in b.items() if k not in a and v})

    def lines(register: _Register) -> Counter[tuple[date | None, Decimal]]:
        return Counter((figures.cell_date(r.get(register.dated), register.order), abs(_total([r], register.tax)))
                       for r in [*register.sales, *register.purchases] if _total([r], register.tax))

    mine, theirs = lines(counted), lines(other)
    same_lines = sum((mine & theirs).values())
    if same_lines and same_lines * 2 >= min(sum(mine.values()), sum(theirs.values())) or _side_total(counted) == _side_total(other) != 0:
        return _Repeat(same_lines, [], {})
    return None


def _side_total(register: _Register) -> Decimal:
    return _total(register.sales, register.tax) + _total(register.purchases, register.purchase_columns())


class _List(NamedTuple):
    """A list of documents that holds one side only."""
    register: _Register
    group: str  # 'register', 'notes' for credit notes, or 'filed' for a copy of what was sent to the tax office.
    side: str  # 'sales', 'purchases', or '' when the list does not say.


def _one_sided(path: Path, root: Path, months: list[str], order: str) -> _List | str:
    """Read such a list for the period. Text says why a table with tax was not used, and is empty when there is nothing to say."""
    headers, rows = figures.table(path)
    name, heads = _words(figures.subject(path)), " | ".join(_words(h) for h in headers)
    tax = _tax_columns(headers, rows)
    if ledger_columns(headers):
        return ""
    ignored = bool(_NOT_A_REGISTER.search(name))
    dated, proven = figures.file_dates(path, order)
    proven = proven or figures.date_order([v for p in figures.tables_in(path.parent) for v in figures._all_date_text(p)])
    skip = set(figures.file_totals(path).left_out)
    held = [r for r in rows if r["_source_row"] not in skip]
    if dated:
        held = [r for r in held if (d := figures.cell_date(r.get(dated), proven)) and f"{d:%Y-%m}" in months]
    elif not set(figures.source_months(path)) & set(months):
        return "" if figures.source_months(path) or not tax or ignored else f"{path.name} holds tax but no dates, so it is not counted."
    if held and not tax and _TAX_INCLUDED.search(heads) and not re.search(r"\b(?:orders?|quot\w+|budget|forecast|plan)\b", name, re.I) and (
            any(_TAX_INCLUDED.search(_words(h)) and _SOLD.search(_words(h)) for h in headers) or _side_of(path, headers, root) == "sales"):
        return f"{path.name} shows sales with the tax inside the price and no tax amount, so its tax is not counted. Work it out from the tax rates of the items."
    if ignored or not any(number(r.get(c)) for r in held for c in tax):
        return ""
    notes = bool(_NOTE_LIST.search(name) or _GOODS_BACK.search(name))
    # Tax on a marketplace's or an agent's fee is paid by the company, wherever the statement is kept.
    side = _notes_side(name, heads) if notes else "purchases" if any(_BANK_FEE.search(_words(c)) for c in tax) else _side_of(path, headers, root)
    kind = "" if notes else _credit_column(headers, rows, "")
    held = [{**r, _CREDIT: bool(kind) and "credit_note" in token(r.get(kind))} for r in held]
    claimed = next((h for h in headers if h not in tax and _CLAIMED.search(_words(h)) and all(number(r.get(h)) is not None for r in held)), "")
    bought = side == "purchases"
    register = _Register(path, "", tax, claimed if bought else "", [] if bought else held, held if bought else [], proven, dated, 0, [], kind)
    group = "notes" if notes else "filed" if _FILED.search(name) else "register"
    if not notes and not side:
        return f"{path.name} holds tax of {_money(_side_total(register))}, but nothing in it says whether these are sales or purchases, so it is not counted. Find out which."
    return _List(register, group, side)


def _notes_side(name: str, heads: str) -> str:
    """Credit notes to customers lower the tax on sales. A debit note goes to a supplier and lowers the tax on purchases."""
    said = re.search(r"\b(?:(sales?|customers?|issued|inwards?)|(purchases?|suppliers?|vendors?|received|outwards?|debit))\b", name, re.I)
    if said:
        return "sales" if said[1] else "purchases"
    if re.search(r"\b(?:customer|buyer|client)\b", heads, re.I):
        return "sales"
    return "purchases" if re.search(r"\b(?:supplier|vendor)\b", heads, re.I) else ""


def _parties(register: _Register) -> set[str]:
    headers, _ = figures.table(register.path)
    column = next((h for h in headers if re.search(r"\b(?:party|supplier|customer|vendor|client|buyer|name)\b", _words(h), re.I)), "")
    return {str(r.get(column) or "").strip().casefold() for r in [*register.sales, *register.purchases]} - {""} if column else set()


class _Books(NamedTuple):
    """The sales tax posted in the dated journal of an accounting system."""
    figures: list[Row]
    sales: Decimal
    purchases: Decimal
    files: list[str]


def _account_side(name: str, kind: str, credited: bool) -> str:
    """Which side a posting belongs to: from the account's own name, then the voucher type, then debit or credit."""
    if re.search(r"\b(?:output|sales|collected)\b", name, re.I):
        return "sales"
    if re.search(r"\b(?:input|purchases?|recoverable|receivable|itc)\b", name, re.I):
        return "purchases"
    if re.search(r"\b(?:sales?|credit\s+note)\b", kind, re.I) or not kind and credited:
        return "sales"
    return "purchases" if re.search(r"\b(?:purchases?|debit\s+note|expense|bill)\b", kind, re.I) or not kind else ""


def _is_tax_account(name: str) -> bool:
    return bool(_ACCOUNT.search(name) and not _OTHER_TAX.search(name) and not _NOT_BALANCE.search(name))


def _books(tables: list[Path], root: Path, months: list[str], order: str) -> _Books | None:
    """Tax charged and tax paid from the day books. A payment of the tax, or moving it between tax accounts, is neither."""
    offered: list[Row] = []
    sums: dict[str, list[tuple[str, Decimal]]] = {"sales": [], "purchases": []}
    files = []
    for path in tables:
        headers, rows = figures.table(path)
        columns = ledger_columns(headers)
        dated, proven = figures.file_dates(path, order)
        numbered = next((h for h in headers if re.search(r"\b(?:vch|voucher|journal|entry|jv|transaction)\b", _words(h), re.I) and not re.search(r"\b(?:type|date)\b", _words(h), re.I)), "")
        kind = next((h for h in headers if re.search(r"\b(?:vch|voucher|journal|entry|transaction)\s+type\b", _words(h), re.I)), "")
        if not columns or not dated or not numbered:
            continue
        _, name, debit, credit = columns
        skip = set(figures.file_totals(path).left_out)
        entries: dict[tuple[str, ...], list[Row]] = {}
        for r in rows:
            if r["_source_row"] not in skip and (d := figures.cell_date(r.get(dated), proven or order)) and f"{d:%Y-%m}" in months:
                entries.setdefault((d.isoformat(), str(r.get(numbered) or ""), str(r.get(kind) or "")), []).append(r)

        posted: dict[tuple[str, str], list[Row]] = {}
        left_out = False
        for (_, _, voucher), lines in entries.items():
            others = [r for r in lines if not _is_tax_account(str(r.get(name) or ""))]
            taxed = [r for r in lines if r not in others]
            if taxed and (not others or all(_BANK_NAME.search(text := str(r.get(name) or "")) and not _BANK_FEE.search(text) for r in others)):
                left_out = True
                continue
            for r in taxed:
                for column in (debit, credit):
                    if number(r.get(column)) and (side := _account_side(str(r.get(name)), voucher, column == credit)):
                        posted.setdefault((side, column), []).append(r)
        if not posted:
            continue
        files.append(path.name)
        for (side, column), lines in posted.items():
            amount = sum((number(r.get(column)) or Decimal(0) for r in lines), Decimal(0))
            label = f"Books {side} tax {'credited' if column == credit else 'debited'}" + (f", {figures.subject(path)}" if len(tables) > 1 else "")
            names = list(dict.fromkeys(str(r.get(name)) for r in lines))
            where = {dated: _span(months), name: names}
            every = [r for group in entries.values() for r in group if str(r.get(name)) in names and number(r.get(column))]
            wanted: Row = {"where": where} if not left_out and len(every) == len(lines) else {"row": [int(r["_source_row"]) for r in lines]}
            offered.append({"label": label, "from": path.relative_to(root).as_posix(), "sum": column, **wanted})
            sums[side].append((label, amount if (side == "sales") == (column == credit) else -amount))
    if not files:
        return None
    for side, title in (("sales", SALES), ("purchases", PURCHASES)):
        if sums[side]:
            offered.append({"label": title, "calc": _terms([(-1 if amount < 0 else 1, label) for label, amount in sums[side]])})
    totals = {side: sum((amount for _, amount in parts), Decimal(0)) for side, parts in sums.items()}
    return _Books(offered, totals["sales"], totals["purchases"], files)


def _terms(parts: list[tuple[int, str]]) -> str:
    """'{A} + {B} - {C}' for figures that are added or taken off."""
    text = " ".join(f"{'-' if sign < 0 else '+'} {{{label}}}" for sign, label in sorted(parts, key=lambda part: -part[0]))
    return text.removeprefix("+ ") if text.startswith("+") else f"0 {text}"


def _span(months: list[str]) -> str:
    return f"{months[0]}-01..{figures._last_day(months[-1])}"


def _on_sheet(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


class _Base(NamedTuple):
    """The tax charged and the tax paid, and where both were read. A side that was not found is None."""
    figures: list[Row]
    facts: list[str]
    needs: list[str]
    sales: Decimal | None
    purchases: Decimal | None
    name: str
    order: str
    registers: list[_Register]
    beside: list[Path]
    kept_back: Decimal = Decimal(0)


def _placed_notes(lists: list[_List]) -> list[_List]:
    """Give credit notes without a side the side whose parties they name."""
    def parties(side: str) -> set[str]:
        return {p for x in lists if x.side == side and x.group != "notes" for p in _parties(x.register)}

    placed = []
    for x in lists:
        if not x.side:
            named = _parties(x.register)
            sold, bought = len(named & parties("sales")), len(named & parties("purchases"))
            side = "sales" if sold > bought else "purchases" if bought > sold else ""
            register = x.register._replace(sales=[], purchases=x.register.sales) if side == "purchases" else x.register
            x = _List(register, x.group, side)
        placed.append(x)
    return placed


def _counted_once(lists: list[_List]) -> tuple[list[_Register], list[str], list[str]]:
    """The registers of one side that add up, with what is said about the lists that only repeat them."""
    ready = sorted((x for x in lists if x.group == "register"), key=lambda x: -len([*x.register.sales, *x.register.purchases]))
    filed = [x for x in lists if x.group == "filed"]
    counted: list[_Register] = []
    facts, needs = [], []
    for x in [*ready, *filed]:
        register, name = x.register, x.register.path.name
        repeated = next(((c, again) for c in counted if (again := _repeats(c, register))), None)
        if repeated:
            first, again = repeated
            facts.append(f"{name} lists the same documents as {first.path.name}, so it is not added again.")
            if again.differs:
                facts.append(f"{len(again.differs)} document(s) have different tax in {first.path.name} and {name}, such as {again.differs[0]}.")
            if again.only:
                facts.append(f"{name} has {len(again.only)} document(s) with tax of {_money(sum(again.only.values(), Decimal(0)))} that are not in {first.path.name}, such as {next(iter(again.only))}. They are not counted.")
                needs.append(f"Say that {name} has documents that are not in {first.path.name}, and that someone has to check them before filing.")
        elif x in ready or not counted:
            counted.append(register)
            if x in filed:
                facts.append(f"{name} is a filed copy or a statement. It is used because there is no register.")
        else:
            facts.append(f"{name} shows tax of {_money(_side_total(register))} on other documents. It looks like a filed copy or a statement, so it is not added.")
    return counted, facts, needs


def _one_side(side: str, lists: list[_List], root: Path, months: list[str], span: str) -> _Base:
    """The tax of one side: its registers added up, less the credit notes that are kept apart."""
    title = SALES if side == "sales" else PURCHASES
    counted, facts, needs = _counted_once([x for x in lists if x.side == side and x.group != "notes"])
    if not counted:
        return _Base([], facts, needs, None, None, "", "", [], [])
    notes = [x.register for x in lists if x.side == side and x.group == "notes"]
    inside = [n for n in notes if any(_repeats(c, n) for c in counted)]
    facts += [f"The credit notes in {n.path.name} are already in the {side} register, so they are not taken off again." for n in inside]
    notes = [n for n in notes if n not in inside]
    offered: list[Row] = []
    parts: list[tuple[int, str]] = []
    total = kept_back = Decimal(0)
    alone = len(counted) == 1 and not notes
    for register in counted:
        columns = register.purchase_columns() if side == "purchases" else register.tax
        label = title if alone else f"{title}, {figures.subject(register.path)}"
        where = {register.dated: _span(months)} if register.dated else {}
        rows = register.sales or register.purchases
        offered += _side_figures(register, label, rows, columns, _on_sheet(register.path, root), where)
        parts.append((1, label))
        amount = _side_total(register)
        total += amount
        kept_back += _total(register.purchases, register.tax) - _total(register.purchases, register.purchase_columns())
        facts.append(f"{register.path.name}: {title.lower()} {_money(amount)} for {span}.")
        if credits := [r for r in rows if r.get(_CREDIT)]:
            facts.append(f"That is after taking off {_money(abs(_total(credits, columns)))} for {len(credits)} credit note row(s) in {register.path.name}.")
    for n in notes:
        amount = sum((number(r.get(c)) or Decimal(0) for r in [*n.sales, *n.purchases] for c in n.tax), Decimal(0))
        if not amount:
            continue
        label = f"Tax on credit notes, {figures.subject(n.path)}"
        offered.append({"label": label, "from": _on_sheet(n.path, root), "sum": n.tax if len(n.tax) > 1 else n.tax[0], **({"where": {n.dated: _span(months)}} if n.dated else {})})
        parts.append((-1 if amount > 0 else 1, label))  # A list may write them as plus or as minus. Both take tax off.
        total -= abs(amount)
        facts.append(f"{n.path.name}: {_money(amount)} is taken off {title.lower()} for credit notes.")
    if not alone:
        offered.append({"label": title, "calc": _terms(parts)})
    if kept_back:
        facts.append(f"{_money(kept_back)} of purchase tax is not claimed in this period. Say why if the owner would expect it.")
    names = " and ".join(r.path.name for r in counted)
    return _Base(offered, facts, needs, total if side == "sales" else None, total if side == "purchases" else None, names, counted[0].order, counted, [], kept_back)


def _separate(root: Path, months: list[str], order: str, span: str) -> _Base | None:
    """The tax when sales and purchases are kept in separate lists, or in the day book of an accounting system."""
    readable, lists, unused = [], [], []
    for path in figures.all_tables(root):
        try:
            found = _one_sided(path, root, months, order)
            readable.append(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(found, _List):
            lists.append(found)
        elif found:
            unused.append(found)
    lists = _placed_notes(lists)
    unused += [f"{x.register.path.name} does not say whose credit notes it holds, so its tax of {_money(_side_total(x.register))} is not taken off." for x in lists if not x.side]
    sold, bought = (_one_side(side, lists, root, months, span) for side in ("sales", "purchases"))
    books = _books(readable, root, months, order)
    if sold.sales is None and bought.purchases is None and not books:
        return None
    dates = [x.register.order for x in lists] or [order]
    facts = [*sold.facts, *bought.facts]
    # Dated postings are compared below. Balances named for another month say nothing about this one.
    balances = [p for p in readable if not figures.file_dates(p, order)[0] or not ledger_columns(figures.table(p)[0])]
    balances = [p for p in balances if not ledger_columns(figures.table(p)[0]) or not (named := _named_months(p, months)) or months[-1] in named]
    registers = _Base([*sold.figures, *bought.figures], [*facts], [*sold.needs, *bought.needs], sold.sales, bought.purchases,
                      " and ".join(filter(None, (sold.name, bought.name))), dates[0], [*sold.registers, *bought.registers], balances, bought.kept_back)
    # Shops of one chain often have the same kind of list. They are named together.
    inside_price = [text.split(" shows sales with the tax inside")[0] for text in unused if " shows sales with the tax inside" in text]
    if len(inside_price) > 1:
        unused = [t for t in unused if " shows sales with the tax inside" not in t]
        unused.append(f"{', '.join(inside_price)} show sales with the tax inside the price and no tax amount, so their tax is not counted. Work it out from the tax rates of the items.")
    registers.facts.extend(unused)
    if unused:
        registers.needs.append(f"Say what is not counted: {' '.join(unused[:3])}")
    if not books:
        return registers
    said = f"{' and '.join(books.files)}: tax on sales {_money(books.sales)}, tax on purchases {_money(books.purchases)} posted for {span}."
    if sold.sales is not None and bought.purchases is not None and books.sales <= sold.sales:
        if (books.sales, books.purchases) != (sold.sales, bought.purchases):
            registers.facts.append(f"{said} The registers give {_money(sold.sales)} and {_money(bought.purchases)}.")
            registers.needs.append(f"Say that {' and '.join(books.files)} shows other tax than the registers, and that the difference needs an explanation before filing.")
        else:
            registers.facts.append(f"{said} That agrees with the registers.")
        return registers
    needs = []
    if registers.name:
        gaps = [f"{title.lower()} {_money(a)} in {base.name} and {_money(b)} in the books" for title, base, a, b in (
            (SALES, sold, sold.sales, books.sales), (PURCHASES, bought, bought.purchases, books.purchases)) if a is not None and a != b]
        if gaps:
            facts.append(f"The registers and the books differ: {'; '.join(gaps)}. The books are used because they hold tax that the registers leave out.")
            needs.append(f"Say that the books and the registers ({registers.name}) show different tax, and that the difference needs an explanation before filing.")
    return _Base(books.figures, [said, *facts], needs, books.sales, books.purchases, " and ".join(books.files), dates[0], [], balances)


def _named_months(path: Path, months: list[str]) -> set[str]:
    return {m for ref in month_refs(_words(figures.subject(path)), months) for m in ref.months}


def _labelled(register: _Register, root: Path, span: str, months: list[str]) -> _Base:
    """The tax from one register whose rows say whether each is a sale or a purchase."""
    beside = []
    for path in figures.tables_in(register.path.parent):
        try:
            figures.table(path)
            beside.append(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    name = register.path.name

    sales, purchases = _total(register.sales, register.tax), _total(register.purchases, register.purchase_columns())
    net = sales - purchases

    # Bills claimed late carry an earlier date, so the dates are given for the purchases.
    earliest = min((d for r in register.late if (d := figures.cell_date(r.get(register.dated), register.order))), default=None)
    late_too = {register.dated: f"{earliest}..{figures._last_day(months[-1])}"} if earliest else {}
    offered: list[Row] = []
    for title, rows, columns in ((SALES, register.sales, register.tax), (PURCHASES, register.purchases, register.purchase_columns())):
        if rows:
            offered += _side_figures(register, title, rows, columns, _on_sheet(register.path, root), late_too if rows is register.purchases else {})
    facts = [f"{name}: tax on sales {_money(sales)}, tax on purchases {_money(purchases)}, net {_net_description(net)} for {span}."]
    needs = []
    if register.unlabelled:
        facts.append(f"{register.unlabelled} row(s) of {name} are not labelled as a sale or a purchase, so they are not in these totals.")
    for title, rows, columns in ((SALES, register.sales, register.tax), (PURCHASES, register.purchases, register.purchase_columns())):
        if credits := [r for r in rows if r.get(_CREDIT)]:
            facts.append(f"{title} is after taking off {_money(abs(_total(credits, columns)))} for {len(credits)} credit note row(s) in {name}.")
    if register.late:
        facts.append(f"{len(register.late)} purchase row(s) of {name} are dated before {span} and claimed in it, with tax of {_money(_total(register.late, register.purchase_columns()))}.")
        if earliest:
            needs.append(f"Name every month beside {{{PURCHASES}}}, for example 'bills dated {_month_name(f'{earliest:%Y-%m}')} to {_month_name(months[-1])}', because it holds bills claimed late.")
    kept_back = _total(register.purchases, register.tax) - purchases if register.claimed else Decimal(0)
    if kept_back:
        facts.append(f"{_money(kept_back)} of purchase tax in {name} is not claimed in this period. Say why if the owner would expect it.")
    return _Base(offered, facts, needs, sales if register.sales else None, purchases if register.purchases else None, name, register.order, [register], beside, kept_back)


def position(root: Path, period: str, *, currency: str, country: str = "", order: str = "") -> Position | None:
    """The tax position for the period, or None when no table labels each row as a sale or a purchase with its tax."""
    months = figures.months_in(period)
    registers = []
    for path in figures.all_tables(root):
        try:
            if months and (found := _register(path, months, order)):
                registers.append(found)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    span = _month_name(months[0]) if len(months) == 1 else f"{_month_name(months[0])} to {_month_name(months[-1])}" if months else ""
    if len(registers) > 1:
        names = ", ".join(r.path.name for r in registers)
        return Position([], [f"More than one tax register covers this period ({names}). Find out which one is right, or whether they add up, before giving a figure."], [], [])
    base = _labelled(registers[0], root, span, months) if registers else _separate(root, months, order, span) if months else None
    if base is None:
        return None
    offered, facts, name, beside, kept_back, date_style = [*base.figures], [*base.facts], base.name, base.beside, base.kept_back, base.order
    sales, purchases = base.sales or Decimal(0), base.purchases or Decimal(0)
    both = base.sales is not None and base.purchases is not None
    net = sales - purchases

    def where(path: Path) -> str:
        return _on_sheet(path, root)

    if both:
        label = NET if net >= 0 else REFUND
        offered.append({"label": label, "calc": f"{{{SALES}}} - {{{PURCHASES}}}" if net >= 0 else f"{{{PURCHASES}}} - {{{SALES}}}"})
        needs = [f"Give the difference in the records for {span} as {{{label}}}. Explain which side is higher or if both sides agree. Leave final liability and credit eligibility for practitioner review."]
        if not registers:
            facts.append(f"The recorded net tax for {span} is {_net_description(net)}.")
            needs.append(f"Say that this comes from {name}.")
    else:
        label, missing = (SALES, "purchases") if base.sales is not None else (PURCHASES, "sales")
        facts.append(f"No list of {missing} with tax was found for {span}, so this is one side only and not the tax to pay.")
        needs = [f"Give {{{label}}} for {span}. Say that no record of the tax on {missing} was found, so the tax to pay is not known yet, and ask for it."]
    needs += base.needs
    problems: list[tuple[str, str, Any]] = []
    acceptable = {abs(net)}

    if both and (statement := _supplier_statement([p for p in beside if p not in [r.path for r in base.registers]], months, date_style)):
        path, columns, supported = statement
        if supported != purchases:
            offered.append({"label": STATEMENT, "from": where(path), "sum": columns if len(columns) > 1 else columns[0]})
            other = sales - supported
            acceptable.add(abs(other))
            facts.append(f"{path.name} supports {_money(supported)} of purchase tax, but {name} claims {_money(purchases)}. The gap is {_money(supported - purchases)}. "
                         f"Using the supplier statement, the net tax is {_net_description(other)}.")
            need = f"Say that {path.name} supports {{{STATEMENT}}} of purchase tax, not the {{{PURCHASES}}} in {name}, and what that does to the tax to pay."
            needs.append(need)
            problems.append((path.name, need, {abs(supported), abs(supported - purchases), abs(other)}))
    problems.insert(0, (name, f"The answer does not give the tax for {span}. {needs[0]} FinDet makes it {_money(net)}.", acceptable))

    filings = _filings(beside, months[-1], date_style)
    quarterly = bool(filings) and all(f.quarterly for f in filings)
    for f in filings:
        offered.append({"label": f"{f.name} due", "from": where(f.path), "row": f.row, "column": f.column})
        facts.append(f"{f.path.name}: {f.name} for {span} is due on {_long(f.day)}{' (quarterly)' if f.quarterly else ''}.")
    if filings:
        dates = " or ".join(f"{{{f.name} due}}" for f in filings)
        need = f"Say when it has to be paid: {dates}." + (" Use the one that the payment goes with." if len(filings) > 1 else "")
        needs.append(need)
        problems.append((filings[0].path.name, need, {f.day for f in filings}))
    else:
        facts.append("No calendar in this folder gives a date for this tax. Say so instead of giving a date from memory.")
    if quarterly and len(months) < 3:
        end = int(months[-1][5:]) + 2 - (int(months[-1][5:]) - 1) % 3
        quarter = f"{calendar.month_name[end - 2]} to {calendar.month_name[end]}"
        if end == int(months[-1][5:]):
            need = f"Say that this tax is paid by quarter. The date is for the whole of {quarter}, and {{{label}}} is only the part for {span}, so the bill for the quarter also includes the months before it."
        else:
            need = f"Say that this tax is paid by quarter, so {span} is part of {quarter} and nothing is due for it alone. The bill for the quarter will be different."
        needs.append(need)
        problems.append((filings[0].path.name, need, re.compile(rf"\bquarter|{re.escape(quarter)}", re.I)))

    ledger, opening, payments = _ledger(beside), _opening(beside), _payments(beside, months, date_style)
    earlier = opening[3] if opening else ledger.opening if ledger and ledger.opening and ledger.opening > 0 else None
    paid = sum((p[3] for p in payments), Decimal(0))
    unpaid = Decimal(0)
    paid_names = []
    for i, (path, row, column, *_) in enumerate(payments, 1):
        paid_names.append(PAID if i == 1 else f"{PAID} {i}")
        offered.append({"label": paid_names[-1], "from": where(path), "row": row, "column": column})
    if earlier:
        owner = payments[0][0].name if payments else opening[0].name if opening else name
        if paid >= earlier:
            facts.append(f"{owner}: {_money(paid)} left the bank for tax by {_long(payments[-1][4])}. {_money(earlier)} was owed at the start, so this paid an earlier period.")
            need = f"Say that {{{PAID}}}, which left the bank in {_month_name(f'{payments[0][4]:%Y-%m}')}, paid an earlier period and is not {span}'s tax."
            problems.append((owner, need, {earlier, paid, payments[0][3]}))
        else:
            unpaid = earlier - paid
            start = UNPAID if not paid else "Tax owed at the start"
            if opening:
                offered.append({"label": start, "from": where(opening[0]), "row": opening[1], "column": opening[2]})
            elif ledger:
                offered += _ledger_figures(ledger, ledger.opening_parts, where(ledger.path), start, "Opening tax")
            if paid:
                offered.append({"label": UNPAID, "calc": " - ".join(f"{{{n}}}" for n in (start, *paid_names))})
            due = next((f for f in filings if f.earlier), None)
            facts.append(f"{_money(earlier)} was owed for an earlier period and the bank record shows {'only part' if paid else 'no payment'} of it by the end of {span}."
                         + (f" The calendar rule makes it due on {_long(due.earlier)}." if due and due.earlier else ""))
            if due:
                offered.append({"label": UNPAID_DUE, "from": where(due.path), "row": due.row, "column": due.column, "months": due.earlier_month})
            need = (f"Tell the owner that {{{UNPAID}}} from an earlier period is on top of {span}'s tax and has no payment in these records"
                    + (f", that it is due on {{{UNPAID_DUE}}}," if due else "") + " and to check it now.")
            problems.append((owner, need, {earlier, unpaid}))
        needs.append(need)
    elif payments:
        facts.append(f"{payments[0][0].name}: {_money(paid)} was paid for tax during {span}. Nothing here says which period it was for.")

    if ledger and both:
        gap = ledger.owed - net
        if gap in (Decimal(0), unpaid):
            facts.append(f"{ledger.path.name} agrees: {_money(ledger.owed)} owed" + (f", which is {_money(net)} for {span} and {_money(unpaid)} from before." if gap else "."))
        elif gap + kept_back in (Decimal(0), unpaid):
            facts.append(f"{ledger.path.name} shows {_money(ledger.owed)} owed. It already counts the {_money(kept_back)} of purchase tax that is not claimed yet.")
        else:
            offered += _ledger_figures(ledger, ledger.parts, where(ledger.path), "Tax in the books", "Ledger tax")
            need = f"Tell the owner that {ledger.path.name} shows {{Tax in the books}} {'as a payable' if ledger.owed >= 0 else 'as a credit balance'} and {name} shows {{{label}}}. The difference needs an explanation before filing."
            facts.append(f"{ledger.path.name} shows {_money(ledger.owed)}. The tax worked out here is {_money(net)}. The gap is {_money(gap)}.")
            needs.append(need)
            problems.append((ledger.path.name, need, {abs(gap), abs(ledger.owed)}))
    for register in base.registers:
        facts += _documents(register, beside if registers else [], months)
        facts += _country_rules(register, country, currency) if currency != figures.UNSTATED else []
    needs.append("Say that the amount is subject to the tax adviser's confirmation, and what the owner should have ready.")
    return Position(offered, facts, needs, problems, date_style.casefold())


def answer_problems(found: Position, question: str, text: str, period: str, explained: Any) -> list[Row]:
    """What an answer leaves out when the owner asked how much tax there is or when to pay it."""
    asks_amount, asks_date = bool(_ASKS_AMOUNT.search(question)), bool(_ASKS_DATE.search(question))
    if not asks_amount and not asks_date:
        return []
    reasons = {str(k).casefold() for k, v in explained.items() if str(v).strip()} if isinstance(explained, dict) else set()
    amounts = {abs(v) for t in re.findall(r"\d+(?:,\d+)*(?:\.\d+)?", text) if (v := number(t)) is not None}
    stated = {day for _, _, day in dates_in(text, year=int(figures.months_in(period)[-1][:4]), order=found.order)}
    issues = []
    for file, detail, wanted in found.problems:
        if isinstance(wanted, re.Pattern):
            said = bool(wanted.search(text))
        elif any(isinstance(w, date) for w in wanted):
            said = not asks_date or bool(wanted & stated)
        else:
            said = not asks_amount or bool(wanted & amounts) or Decimal(0) in wanted and bool(_NOTHING.search(text))
        if not said and file.casefold() not in reasons:
            issues.append({"kind": "tax_position", "detail": detail})
    return issues
