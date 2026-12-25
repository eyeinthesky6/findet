"""Look for suspicious transactions in a folder of raw records, before anyone has asked and without any column mapping.

Each test compares records with each other: bills with goods received, pay with leaving dates, one payee's bank account with
another's. A lead names the rows and an ordinary explanation. It is a reason to check, never proof of wrongdoing.
The result also says which tests ran and which record each of the others still needs, so that silence is not read as a clean result.
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple
from zipfile import BadZipFile

from answer_rows import Row, amount_columns, fill_entries, ledger_columns, number, words
import record_leads
from finmath import normalize_name
from record_leads import _document_columns, _text, statement


class Table(NamedTuple):
    name: str
    subject: str
    headers: tuple[str, ...]
    rows: list[Row]
    days: dict[int, date]
    month: str  # The month in the sheet or file name, when the rows carry no date.


class Lead(NamedTuple):
    role: str
    amount: Decimal
    text: str


class Test(NamedTuple):
    name: str
    role: str
    needs: str
    run: Callable[[list[Table]], list[Lead] | None]  # None when the folder does not hold the records for it.


_STAFF = re.compile(r"\b(?:employee|staff|salary|payroll|worker|designation|joined|joining|attendance)\b", re.I)
_BANK_ACCOUNT = re.compile(r"\biban\b|\b(?:bank|beneficiary|payee|supplier|vendor|employee|paid to|credit)\b.*(?:\ba/c\b|\baccount\b|\bacct\b)|^(?:a/c|account|acct)\.?\s*(?:no|num|number)\b", re.I)
_NAME = re.compile(r"\b(?:name|supplier|vendor|employee|payee|beneficiary|party|staff|worker)\b", re.I)
_STAFF_CODE = re.compile(r"^(?:(?:employee|emp|staff|worker)\s*(?:id|code|no|number)|code|id)\.?$", re.I)
_LEFT = re.compile(r"\b(?:left|leaving|exit|last working|resign\w*|terminat\w*|separation|reliev\w*|end date)\b", re.I)
_NET_PAY = re.compile(r"\bnet\s*(?:pay|salary|wages?|amount|paid)\b|\btake.?home\b", re.I)
_OVERTIME = re.compile(r"\b(?:ot|overtime)\b.*\b(?:hours?|hrs)\b", re.I)
_PRESENT = re.compile(r"\bpresent\b|\bdays worked\b|\battended\b", re.I)
_ITEM = re.compile(r"\b(?:item|material|product|description|sku|particulars|goods)\b", re.I)
_QUANTITY = re.compile(r"\bqty\b|\bquantity\b|\bunits?\s+(?:received|billed|ordered)\b", re.I)
_RATE = re.compile(r"\brate\b|\bunit price\b|\bunit cost\b|^price$", re.I)
_ORDER = re.compile(r"\b(?:po|purchase order|order)\b\s*(?:no|num|number|ref|id)?\.?$", re.I)
_COUNTED = re.compile(r"\b(?:counted|physical|actual count)\b", re.I)
_BOOK = re.compile(r"\b(?:book|system|closing|on hand|as per (?:books|tally|system))\b", re.I)
_APPROVED = re.compile(r"\b(?:approved|authori[sz]ed|verified|released|sanctioned)\s+by\b|\bapproval\b|\bcall.?back\b", re.I)
_MADE = re.compile(r"\b(?:raised|made|prepared|created|entered|requested|claimed)\s+by\b", re.I)
_REFERENCE = re.compile(r"\b(?=[A-Z0-9/_-]*\d{3})[A-Z0-9]+(?:[/_-][A-Z0-9]+)*\b", re.I)
_DATE = re.compile(r"\d{1,2}[-/](?:\d{1,2}|[a-z]{3})[-/]\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2}|20\d\d[-/]\d\d|20\d{4}(?:\d\d)?", re.I)
_SALES_ACCOUNT = re.compile(r"\bsales?\b|\brevenue\b|\bturnover\b|\bfees? earned\b|\b(?:service|rental|hire|lease|rent|trading|operating|fee|subscription)s? income\b", re.I)
_NOT_SALES = re.compile(r"return|tax|gst|vat|discount|commission|promotion|salar|officer|expense|receivable|asset", re.I)
_BORROWED = re.compile(r"\b(?:security deposit|deposit|loan|borrow\w*|refundable|share capital)\b", re.I)
_REPAIR = re.compile(r"\brepairs?\b|\bmaintenance\b", re.I)
_CASH_ACCOUNT = re.compile(r"\bcash\b(?!\s*(?:credit|discount|back|flow))|\bpetty\b|\btill\b", re.I)
_ORDINARY_RETURN = re.compile(r"revers|return|refund|fail|reject|bounce|own account|\bself\b|\bfd\b|fixed dep|sweep|contra|recall", re.I)
_COMMON_WORDS = frozenset((
    "payment", "paid", "from", "bank", "transfer", "neft", "rtgs", "imps", "upi", "ach", "wire", "faster", "cheque", "chq", "ref", "account", "limited",
    "ltd", "private", "pvt", "inc", "llc", "llp", "company", "and", "the", "for", "settlement", "receipt", "invoice", "bill", "credit", "debit", "charges",
    "cash", "deposit", "card", "being", "towards", "trading", "traders", "enterprises", "services", "india",
))


def _digits(raw: str) -> str:
    """A full account number, or nothing for a masked or short one."""
    return "" if re.search(r"[xX*]{2,}", raw) else text if len(text := re.sub(r"[^A-Z0-9]", "", raw.upper())) >= 7 and sum(c.isdigit() for c in text) >= 6 else ""


def _few(count: int, of: int) -> bool:
    """An exception and not the rule. When most lines differ, the two records are kept on a different basis."""
    return count * 5 <= of or count <= 3 and count * 2 <= of


def _find(table: Table, pattern: re.Pattern[str], unless: str = "") -> str:
    return next((h for h in table.headers if pattern.search(words(h)) and not (unless and re.search(unless, words(h), re.I))), "")


def _who(table: Table) -> str:
    names = [h for h in table.headers if _NAME.search(words(h)) and not re.search(r"\b(?:a/c|account|code|id|no|number|bank|bill|gst\w*|invoice|type|class|by)\b", words(h), re.I)]
    return names[0] if names else ""


def _party(headers: Sequence[str]) -> str:
    """The column naming the other side. 'Supplier Bill No' names a document, not a supplier."""
    return record_leads._party([h for h in headers if not re.search(r"\b(?:bill|invoice|no|number|code|id|a/c|account|gst\w*|type)\b", words(h), re.I)])


def _row(r: Row) -> int:
    return int(r["_source_row"])


def _money(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def _share(names: Iterable[str]) -> bool:
    """True when every name is a form of the same one: 'Asha Rao' and 'Rao Asha K'."""
    sets = [set(re.findall(r"[^\W\d_]{2,}", normalize_name(n) or n.casefold())) for n in names]
    shortest = min(sets, key=len)
    return not shortest or all(shortest <= s for s in sets)


def _total_column(table: Table) -> str:
    """The column with the full amount of a bill, order or payment."""
    amounts = [h for h in amount_columns(table.headers, table.rows) if not re.search(
        r"rate|price|qty|quantity|%|percent|\bdays?\b|limit|\btax\b|gst|vat|tds|discount|\bpo\b(?! (?:value|amount|total))|\bdue\b", words(h), re.I)]
    return max(amounts, key=lambda h: sum((abs(v) for r in table.rows if (v := number(r.get(h))) is not None), Decimal(0)), default="")


def _is_order(table: Table) -> bool:
    return bool(re.search(r"\border|\bpo\b", table.subject, re.I))


def shared_accounts(tables: list[Table]) -> list[Lead] | None:
    held: dict[str, dict[tuple[bool, str], str]] = defaultdict(dict)
    ends: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(dict))
    for t in tables:
        account, who = _find(t, _BANK_ACCOUNT, r"\bold\b|\bname\b|holder"), _who(t)
        if not account or not who:
            continue
        staff = bool(_STAFF.search(f"{t.subject} {' '.join(t.headers)}")) and not re.search(r"supplier|vendor", who, re.I)
        for r in t.rows:
            if name := _text(r, who):
                if key := _digits(_text(r, account)):
                    held[key].setdefault((staff, name), f"{t.name} row {_row(r)}")
                elif end := re.search(r"\d{4}$", _text(r, account)):
                    ends[t.name][end[0]].setdefault(name, _row(r))
    if not held and not ends:
        return None
    leads = []
    told: set[frozenset[str]] = set()
    for source, groups in ends.items():
        # Four digits agree by chance in a long list.
        for tail, people in groups.items() if len(groups) <= 150 else []:
            if len(people) == 2 and not _share(people) and frozenset(people) not in told:
                told.add(frozenset(people))
                listed = " and ".join(f"{name} (row {row})" for name, row in people.items())
                leads.append(Lead("payroll" if _STAFF.search(words(source)) else "payables", Decimal(1),
                                  f"{source}: {listed} have bank accounts with the same last four digits, {tail}. Compare the full numbers. Chance or a shared family account would explain it."))
    for key, owners in held.items():
        if len({name for _, name in owners}) < 2 or _share([name for _, name in owners]):
            continue
        mixed = len({staff for staff, _ in owners}) > 1
        listed = " and ".join(f"{name} ({'staff' if staff else 'payee'}, {where})" for (staff, name), where in list(owners.items())[:4])
        leads.append(Lead("controls" if mixed else "payroll" if all(s for s, _ in owners) else "payables", Decimal(2 if mixed else 1),
                          f"One bank account ending {key[-4:]} is used for {listed}. Check who owns it. A married couple, a family firm or a typing mistake would explain it."))
    return leads


def _staff_key(table: Table) -> str:
    return next((h for h in table.headers if _STAFF_CODE.fullmatch(words(h).strip())), "") or _who(table)


def _pay_month(table: Table, r: Row) -> str:
    if day := table.days.get(_row(r)):
        return f"{day:%Y-%m}"
    return table.month


def pay_and_time(tables: list[Table]) -> list[Lead] | None:
    pay = [(t, key, net) for t in tables if (net := _find(t, _NET_PAY)) and (key := _staff_key(t))]
    left: dict[str, tuple[date, str]] = {}
    for t in tables:
        gone, key = _find(t, _LEFT), _staff_key(t)
        if gone and key:
            from answer_figures import cell_date, date_order
            order = date_order([_text(r, gone) for r in t.rows])
            left.update({_text(r, key).casefold(): (day, _text(r, _who(t)) or _text(r, key)) for r in t.rows if (day := cell_date(_text(r, gone), order))})
    time: dict[tuple[str, str], tuple[Decimal | None, Decimal | None, str]] = {}
    for t in tables:
        present, extra, key = _find(t, _PRESENT), _find(t, _OVERTIME), _staff_key(t)
        if key and present and not _find(t, _NET_PAY):
            for r in t.rows:
                if month := _pay_month(t, r):
                    time[_text(r, key).casefold(), month] = (number(r.get(present)), number(r.get(extra)) if extra else None, f"{t.name} row {_row(r)}")
    if not pay or not left and not time:
        return None
    late: dict[str, list[tuple[str, Decimal, str]]] = defaultdict(list)
    idle: dict[str, list[tuple[str, Decimal, str]]] = defaultdict(list)
    extra_paid: list[tuple[Decimal, str]] = []
    for t, key, net in pay:
        hours = _find(t, _OVERTIME)
        for r in t.rows:
            who, month, paid = _text(r, key).casefold(), _pay_month(t, r), number(r.get(net))
            if not who or not month or not paid or paid <= 0:
                continue
            where, name = f"{t.name} row {_row(r)}", _text(r, _who(t)) or _text(r, key)
            if who in left and f"{left[who][0]:%Y-%m}" < month:
                late[left[who][1]].append((month, paid, where))
            elif (seen := time.get((who, month))) and seen[0] == 0:
                idle[name].append((month, paid, where))
            if (seen := time.get((who, month))) and seen[1] is not None and hours and (claimed := number(r.get(hours))) and claimed > seen[1] and claimed - seen[1] >= 2:
                extra_paid.append((claimed - seen[1], f"{name} {month}: {claimed} paid, {seen[1]} recorded"))
    leads = []
    gone_on = {name: day for day, name in left.values()}
    for people, said, plain in ((late, "left on {day} but the pay records show pay of", "A final settlement or leave pay would explain it."),
                                (idle, "has no day present but was paid", "Paid leave or a missing attendance record would explain it.")):
        for name, lines in people.items():
            total = sum((p for _, p, _ in lines), Decimal(0))
            leads.append(Lead("payroll", total, f"{name} {said.format(day=gone_on.get(name, ''))} {_money(total)} for {', '.join(m for m, _, _ in lines[:4])} ({lines[0][2]}). "
                                                f"Check who received it. {plain}"))
    if extra_paid:
        extra_paid.sort(reverse=True)
        leads.append(Lead("payroll", Decimal(1), f"Overtime paid is above the hours recorded for {len(extra_paid)} pay record(s): {'; '.join(text for _, text in extra_paid[:4])}. Ask who approved the hours."))
    return leads


def just_under_a_limit(tables: list[Table]) -> list[Lead] | None:
    found, usable = [], False
    told: set[tuple[str, tuple[Decimal, ...]]] = set()
    for t in tables:
        party, amount, documents = _party(t.headers), _total_column(t), _document_columns(t.headers, t.rows)
        if not party or not amount or not documents or not t.days or re.search(r"\bcustomer|\bsales|\breceipt|\bdebtor|outstanding|\btax\b|\bgst|\bvat\b|\btds\b|statement", f"{t.subject} {party}", re.I):
            continue
        usable = True
        per: dict[str, list[tuple[date, Decimal, Row]]] = defaultdict(list)
        for r in t.rows:
            if (value := number(r.get(amount))) and value > 0 and _row(r) in t.days and _text(r, party):
                per[_text(r, party)].append((t.days[_row(r)], value, r))
        for who, lines in per.items():
            lines.sort(key=lambda line: line[0])
            for limit in (Decimal(n) * 10 ** e for e in range(3, 8) for n in ("1", "2", "2.5", "5")):
                near = [line for line in lines if limit * 90 / 100 <= line[1] < limit]
                if len(near) < 2 or len(near) * 2 > len(lines) and len(near) > 6:
                    continue  # A supplier whose every bill has this size is not avoiding anything.
                best = max(([line for line in near if 0 <= (line[0] - first[0]).days <= 3] for first in near), key=len)
                same = (who.casefold(), tuple(sorted(line[1] for line in best)))
                if len(best) >= 3 and len(set(same[1])) > 1 and same not in told and len({_text(line[2], documents[0]) for line in best}) == len(best):
                    told.add(same)
                    total = sum((line[1] for line in best), Decimal(0))
                    listed = ", ".join(f"{_text(line[2], documents[0])} {_money(line[1])}" for line in best[:4])
                    found.append(Lead("payables", total, f"{t.name}: {len(best)} separate documents for {who} between {best[0][0]} and {best[-1][0]} are each just under {_money(limit)}: "
                                                         f"{listed}. Together {_money(total)}. Ask whether an approval limit is near this amount and why they were not one."))
                    break
    return found if usable else None


def stock_count(tables: list[Table]) -> list[Lead] | None:
    counts = [(t, item, h) for t in tables if (h := _find(t, _COUNTED)) and (item := _find(t, _ITEM))]
    if not counts:
        return None
    leads, compared = [], False
    for t, item, counted in counts:
        book: dict[str, tuple[Decimal, Decimal | None]] = {}
        own = _find(t, _BOOK)
        for source, column in [(t, own)] if own else [(s, h) for s in tables if s is not t and (h := _find(s, re.compile(r"\bclosing\b|\bbook\b", re.I), r"value|amount")) and _find(s, _ITEM)
                                                      and re.search(r"stock|inventory", s.subject, re.I)]:
            rate = _find(source, re.compile(r"\brate\b|\bcost\b|\bprice\b", re.I))
            for r in source.rows:  # The last row of an item is its latest month.
                if (held := number(r.get(column))) is not None:
                    book[_text(r, _find(source, _ITEM)).casefold()] = (held, number(r.get(rate)) if rate else None)
        if not book:
            continue
        compared = True
        short = []
        for r in t.rows:
            name = _text(r, item)
            have, (held, rate_value) = number(r.get(counted)), book.get(name.casefold(), (None, None))
            if have is not None and held is not None and held > 0 and (held - have) * 100 >= held:
                short.append(((held - have) * (rate_value or 1), f"{name} {_money(held - have)} short of {_money(held)}" + (f", worth {_money((held - have) * rate_value)}" if rate_value else "")))
        absent = [n for n, (held, _) in book.items() if held > 0 and n not in {_text(r, item).casefold() for r in t.rows if number(r.get(counted)) is not None}]
        if short:
            short.sort(reverse=True)
            leads.append(Lead("controls", short[0][0], f"{t.name}: the count is below the books for {'; '.join(text for _, text in short[:4])}. Check the count, unposted issues and wastage before asking about loss."))
        if absent and len(absent) * 2 < len(book):
            leads.append(Lead("controls", Decimal(1), f"{t.name} has no count for {len(absent)} item(s) that the books hold, such as {', '.join(absent[:4])}."))
    return leads if compared else None


def no_approval(tables: list[Table]) -> list[Lead] | None:
    found, usable = [], False
    told: set[tuple[str, ...]] = set()
    for t in tables:
        checks = [h for h in t.headers if _APPROVED.search(words(h))]
        maker = _find(t, _MADE)
        amount, party = _total_column(t), _party(t.headers) or _who(t)
        documents = _document_columns(t.headers, t.rows)

        def described(r: Row, amount: str = amount, party: str = party, documents: list[str] = documents) -> str:
            value = number(r.get(amount)) if amount else None
            return " ".join(filter(None, (_text(r, documents[0]) if documents else "", _text(r, party) if party else "", _money(value) if value else "", f"(row {_row(r)})")))

        blank: dict[int, tuple[Row, list[str]]] = {}
        for h in checks:
            usable = True
            # 'Overtime approved by' may stay empty where there was no overtime.
            about = set(re.findall(r"[a-z]{4,}", words(h).casefold())) - {"approved", "authorised", "authorized", "verified", "released", "sanctioned", "approval", "call", "back"}
            linked = [o for o in t.headers if o != h and about & set(re.findall(r"[a-z]{4,}", words(o).casefold()))]
            empty = [r for r in t.rows if re.fullmatch(r"|no|none|n/?a|pending|-", _text(r, h), re.I) and not any(number(r.get(o)) == 0 for o in linked)]
            if empty and len(empty) * 2 <= len(t.rows) and len(empty) <= max(5, len(t.rows) // 10):
                for r in empty:
                    blank.setdefault(_row(r), (r, []))[1].append(h)
        # A list kept for each month repeats the same people and suppliers.
        blank = {line: (r, columns) for line, (r, columns) in blank.items() if (described(r).rpartition(" (row")[0], *columns) not in told}
        told |= {(described(r).rpartition(" (row")[0], *columns) for r, columns in blank.values()}
        if blank:
            listed = "; ".join(f"{described(r)} without {' and '.join(columns)}" for r, columns in list(blank.values())[:4])
            total = sum((abs(number(r.get(amount)) or Decimal(0)) for r, _ in blank.values()), Decimal(0)) if amount else Decimal(1)
            # Money may be on its way to the wrong account, so this one belongs to the people who pay.
            role = "payables" if re.search(r"\bbank\b.*\bchang|\bchang\w*\b.*\bbank\b", f"{t.subject} {' '.join(map(words, t.headers))}", re.I) else "controls"
            found.append(Lead(role, total, f"{t.name}: approval or confirmation is blank for {listed}. The others have it. Ask for the approval."))
        if maker and checks:
            own = [r for r in t.rows if _text(r, maker) and _text(r, maker).casefold() == _text(r, checks[0]).casefold()]
            if own and len(own) * 10 <= len(t.rows) and len(t.rows) >= 10:
                found.append(Lead("controls", Decimal(1), f"{t.name}: {len(own)} of {len(t.rows)} were made and approved by the same person, such as {described(own[0])}. Usually two people do this."))
    return found if usable else None


def out_and_back(tables: list[Table]) -> list[Lead] | None:
    outs: list[tuple[date, Decimal, set[str], str]] = []
    ins: list[tuple[date, Decimal, set[str], str]] = []
    usable = False
    sizes: Counter[Decimal] = Counter()
    for t in tables:
        if not (found := statement(t.headers, t.rows, t.days)):
            continue
        usable = True
        for e in (e for part in found.accounts for e in part if e.day):
            text = " ".join(_text(e.cells, h) for h in t.headers if h not in found.amounts)
            if _ORDINARY_RETURN.search(text) or not e.day:
                continue
            names = {w for w in re.findall(r"[^\W\d_]{4,}", text.casefold()) if w not in _COMMON_WORDS}
            for value, side in ((abs(e.out), outs), (abs(e.into), ins)):
                if value:
                    sizes[value] += 1
                    side.append((e.day, value, names, f"{t.name} row {e.row}"))
    if not usable:
        return None
    returned: dict[Decimal, list[tuple[date, set[str], str]]] = defaultdict(list)
    for day, value, names, where in ins:
        returned[value].append((day, names, where))
    leads = []
    for day, value, names, where in outs:
        for back, others, there in returned.get(value, []):
            if where.rpartition(' row ')[0] == there.rpartition(' row ')[0] and 0 <= (back - day).days <= 14 and (shared := names & others) and sizes[value] <= 4:
                leads.append(Lead("treasury", value, f"{_money(value)} went out on {day} ({where}) and the same amount came back on {back} ({there}), both naming {' '.join(sorted(shared)[:3])}. "
                                                     "Ask what it was for. A cancelled order, a short loan or a transfer between own accounts would explain it."))
                break
    return leads


def same_receipt(tables: list[Table]) -> list[Lead] | None:
    leads, usable = [], False
    for t in tables:
        claims = bool(re.search(r"claim|reimburs|expense", t.subject, re.I))
        person = _find(t, re.compile(r"\b(?:employee|staff|claimant|claimed by|spent by)\b", re.I), r"\b(?:id|code|no)\b") or (_who(t) if claims else "")
        shop = _find(t, re.compile(r"\b(?:merchant|vendor|shop|supplier|paid to|hotel)\b", re.I))
        receipt = _find(t, re.compile(r"\breceipt\b.*\b(?:no|num|number|ref)\b", re.I)) if claims else ""
        amount = _total_column(t)
        if not person or not (shop or receipt) or not amount or person == shop or not t.days:
            continue
        usable = True
        groups: dict[tuple[str, date, Decimal], list[Row]] = defaultdict(list)
        numbered: dict[tuple[str, Decimal], list[Row]] = defaultdict(list)
        for r in t.rows:
            if (value := number(r.get(amount))) and _row(r) in t.days:
                if receipt and len(_text(r, receipt)) >= 3:
                    numbered[_text(r, receipt).casefold(), value].append(r)
                elif shop:
                    groups[_text(r, shop).casefold(), t.days[_row(r)], value].append(r)
        for (_, value), lines in numbered.items():
            if 1 < len(lines) <= 3:
                by = " and ".join(dict.fromkeys(_text(r, person) for r in lines))
                leads.append(Lead("payables", value, f"{t.name}: receipt {_text(lines[0], receipt)} for {_money(value)} is claimed {len(lines)} times, by {by}, in rows {', '.join(str(_row(r)) for r in lines)}. "
                                                     "Check whether both were paid. One claim entered again would explain it."))
        for (_, day, value), lines in groups.items():
            people = list(dict.fromkeys(_text(r, person) for r in lines))
            if 1 < len(people) <= 3:
                leads.append(Lead("payables", value, f"{t.name}: {' and '.join(people)} each claimed {_money(value)} at {_text(lines[0], shop)} on {day}. Compare the two receipts. Two equal tickets or a shared stay would explain it."))
    return leads if usable else None


_COVER = re.compile(r"insurance|\bpolicy\b|\bpolicies\b|licen[cs]e|permit|registration|certificate", re.I)


def run_out(tables: list[Table]) -> list[Lead] | None:
    """Insurance, licences and permits that ended while the business carried on, with no later one on the list."""
    from answer_figures import cell_date, date_order

    worked = [d for t in tables if re.search(r"bank|sales|payment|ledger|receipt|day book", t.subject, re.I) for d in t.days.values()]
    leads, usable = [], False
    latest: dict[tuple[str, str], tuple[date, str]] = {}
    for t in tables:
        end = _find(t, re.compile(r"\b(?:end|ends|expiry|expires|expiration|valid (?:to|till|until|upto)|renewal)\b", re.I))
        if not end or not worked or not _COVER.search(f"{t.subject} {' '.join(words(h) for h in t.headers)}"):
            continue
        about = [h for h in t.headers if h != end and not re.search(r"\bdate\b|start|end|from|premium|amount|sum|insurer|company|\bno\b|number|status|remark|note", words(h), re.I)]
        if not about:
            continue
        usable = True
        order = date_order([_text(r, end) for r in t.rows])
        for r in t.rows:
            what = " ".join(filter(None, (_text(r, h) for h in about[:2])))
            if what and (day := cell_date(_text(r, end), order)):
                key = (t.subject, what)
                latest[key] = max(latest.get(key, (day, "")), (day, f"{t.name} row {_row(r)}"))
    for (_, what), (day, where) in latest.items():
        if (gone := (max(worked) - day).days) > 0:
            leads.append(Lead("controls", Decimal(1) / gone, f"{what}: the cover, licence or registration ended on {day} ({where}) and no later one is listed. The records run to {max(worked)}. Ask for the renewal, or check whether it is still in use without cover."))
    return leads if usable else None


def paid_but_still_open(tables: list[Table]) -> list[Lead] | None:
    """A bank receipt naming an invoice that the list kept beside it still shows as unpaid."""
    leads, usable = [], False
    for t in tables:
        due = _find(t, re.compile(r"outstanding|\bbalance\b|\bopen amount\b|\bamount due\b|\bunpaid\b", re.I))
        invoices = [h for h in t.headers if re.search(r"\b(?:invoice|inv|bill)\b", words(h), re.I) and not re.search(r"date|amount|value|total", words(h), re.I)]
        if not due or not invoices or not re.search(r"customer|debtor|receivable|sales", f"{t.subject} {' '.join(t.headers)}", re.I):
            continue
        owed = {_text(r, invoices[0]).casefold(): (value, r) for r in t.rows if (value := number(r.get(due))) and value > 0 and len(_text(r, invoices[0])) >= 4}
        for bank in tables:
            if bank.name.rpartition("/")[0] != t.name.rpartition("/")[0] or not (found := statement(bank.headers, bank.rows, bank.days)):
                continue
            usable = True
            hits = []
            for e in (e for part in found.accounts for e in part if e.into):
                text = " ".join(_text(e.cells, h) for h in bank.headers if h not in found.amounts).casefold()
                hits += [(value, key, e, r) for key, (value, r) in owed.items() if value == abs(e.into) and re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", text)]
            if len(hits) <= 5:  # More than a few means the list was made before these receipts.
                leads += [Lead("receivables", value, f"{_money(value)} came in on {e.day} naming {key.upper()} ({bank.name} row {e.row}), but {t.name} row {_row(r)} still shows it as unpaid. Match it before chasing the customer. A list made before that day would explain it.")
                          for value, key, e, r in hits]
    return leads if usable else None


def _running_number(document: str) -> str:
    groups = re.findall(r"\d+", document)
    return groups[-1].lstrip("0") if groups else ""


def one_bill_two_numbers(tables: list[Table]) -> list[Lead] | None:
    leads, usable = [], False
    seen: set[tuple[str, Decimal]] = set()
    for t in tables:
        party, amount = _party(t.headers), _total_column(t)
        columns = [h for h in t.headers if re.search(r"\b(?:bill|invoice|inv)\b", words(h), re.I) and not re.search(r"date|total|value|amount|type", words(h), re.I)]
        if not party or not amount or not columns:
            continue
        usable = True
        groups: dict[tuple[str, Decimal, str], dict[str, int]] = defaultdict(dict)
        for r in t.rows:
            document = _text(r, columns[0])
            if (value := number(r.get(amount))) and value > 0 and len(run := _running_number(document)) >= 2:
                groups[_text(r, party), value, run].setdefault(re.sub(r"\s+", "", document).casefold(), _row(r))
        for (who, value, _), documents in groups.items():
            letters = {re.sub(r"[^a-z]", "", d)[:3] for d in documents}
            if len(documents) == 2 and len(letters) == 1 and (who, value) not in seen:
                seen.add((who, value))
                first, second = documents.items()
                leads.append(Lead("payables", value, f"{t.name}: {who} bills {first[0].upper()} (row {first[1]}) and {second[0].upper()} (row {second[1]}) have the same amount, {_money(value)}, and the same running number. "
                                                     "They look like one bill entered twice. Check whether both were paid."))
    return leads if usable else None


def _ledger_entries(t: Table) -> tuple[list[tuple[str, list[tuple[str, Decimal, Row]], str, date | None]], str] | None:
    """Each entry of a day book as (voucher number, its lines, all its words, day), and the voucher type column."""
    both = [next((h for h in sorted(t.headers, key=lambda h: "name" not in words(h).casefold()) if re.fullmatch(rf"{side} account(?: name| head)?", words(h).strip(), re.I)), "") for side in ("debit", "credit")]
    single = [h for h in t.headers if re.search(r"\bamount\b", words(h), re.I)]
    if all(both) and single and t.days:  # One line names both accounts.
        code = next((h for h in t.headers if re.search(r"\b(?:vch|voucher|journal|entry|event|transaction|txn)\b.*\b(?:no|num|number|id|ref)\b", words(h), re.I)), "")
        rest = [h for h in t.headers if h not in (*both, *single, code) and not re.search(r"\bdate\b|\bby\b|account", words(h), re.I)]
        entries_found = []
        for r in t.rows:
            if (value := number(r.get(single[0]))) and not re.search(r"\bopening\b", " ".join(_text(r, h) for h in rest), re.I):
                entries_found.append((_text(r, code) or str(_row(r)), [(_text(r, both[0]), value, r), (_text(r, both[1]), -value, r)],
                                      " ".join(_text(r, h) for h in rest if _text(r, h)), t.days.get(_row(r))))
        return (entries_found, "") if code else None
    columns = ledger_columns(t.headers)
    number_column = _find(t, re.compile(r"\b(?:vch|voucher|journal|entry)\b.*\b(?:no|num|number|id|ref)\b", re.I))
    if not columns or not t.days or not number_column:
        return None
    _, name, debit, credit = columns
    rows, _ = fill_entries(t.headers, t.rows)
    entries: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        if _text(r, number_column):
            entries[_text(r, number_column)].append(r)
    rest = [h for h in t.headers if h not in (debit, credit, name, number_column) and not re.search(r"\bdate\b|\bby\b", words(h), re.I)]
    result = []
    for key, lines in entries.items():
        told = " ".join(dict.fromkeys(_text(r, h) for r in lines for h in rest if _text(r, h)))
        posted = [(_text(r, name), (number(r.get(debit)) or Decimal(0)) - (number(r.get(credit)) or Decimal(0)), r) for r in lines]
        result.append((key, posted, told, next((t.days[_row(r)] for r in lines if _row(r) in t.days), None)))
    return result, _find(t, re.compile(r"\b(?:vch|voucher|entry|journal)\b.*\btype\b", re.I))


def entered_twice(tables: list[Table]) -> list[Lead] | None:
    leads, usable = [], False
    groups: dict[tuple[Any, ...], list[tuple[str, str, date | None]]] = defaultdict(list)
    for t in tables:
        if not (book := _ledger_entries(t)):
            continue
        usable = True
        party = _party(t.headers)
        for key, posted, told, day in book[0]:
            references = {m.casefold() for m in _REFERENCE.findall(told) if len(re.sub(r"\D", "", m)) >= 4 and not _DATE.fullmatch(m)}
            lines = tuple(sorted((name, amount) for name, amount, _ in posted if amount))
            for reference in references:
                if lines:
                    groups[reference, lines, _text(posted[0][2], party) if party else ""].append((t.name, key, day))
    told_already: set[tuple[Any, ...]] = set()
    used: dict[str, set[str]] = defaultdict(set)
    for (reference, _, _), entries in groups.items():
        used[reference].update(key for _, key, _ in entries)
    for (reference, lines, _), entries in groups.items():
        if len(used[reference]) > 4:
            continue  # The number of a batch or a filing, shared by many payments.
        dates = sorted({day for _, _, day in entries if day})
        if len(dates) > 1 and all(24 <= (later - first).days <= 37 for first, later in zip(dates, dates[1:], strict=False)):
            continue  # A policy, loan or account number comes back every month.
        keys = tuple(sorted({key for _, key, _ in entries}))
        if 1 < len(keys) <= 3 and keys not in told_already:
            told_already.add(keys)
            size = sum((amount for _, amount in lines if amount > 0), Decimal(0))
            leads.append(Lead("controller", size, f"{entries[0][0]}: entries {' and '.join(keys)} have the same accounts and amounts, {_money(size)}, and the same reference {reference.upper()}. Check whether one import or bill was entered twice."))
    return leads if usable else None


def odd_postings(tables: list[Table]) -> list[Lead] | None:
    """Borrowed or refundable money shown as sales, and a machine shown as a repair."""
    leads, usable = [], False
    direct: list[Lead] = []
    sales_entries = 0
    repairs: dict[str, list[tuple[Decimal, str]]] = defaultdict(list)
    for t in tables:
        if not (book := _ledger_entries(t)):
            continue
        usable = True
        moved: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
        for _, posted, _, _ in book[0]:
            for name, amount, _ in posted:
                moved[name][amount < 0] += abs(amount)
        # A customer called 'Asha Sales Agency' is debited when it is billed. An income account hardly ever is.
        sales = {name for name, (debit, credit) in moved.items() if credit > debit * 5 and _SALES_ACCOUNT.search(name) and not _NOT_SALES.search(name)}
        # Scrap and counter sales are booked this way every time. One such entry among invoices stands out.
        straight = {key: posted[0][0] if posted[0][1] < 0 else posted[1][0] for key, posted, _, _ in book[0]
                    if len(posted) == 2 and book[1] and re.search(r"receipt", _text(posted[0][2], book[1]), re.I)}
        often = Counter(straight.values())
        entries = Counter(name for _, posted, _, _ in book[0] for name, amount, _ in posted if amount < 0)
        for key, posted, told, day in book[0]:
            income = [(name, -amount) for name, amount, _ in posted if amount < 0 and name in sales]
            if income:
                sales_entries += 1
                value = sum((v for _, v in income), Decimal(0))
                if m := _BORROWED.search(told):
                    direct.append(Lead("controller", value, f"{t.name}: entry {key} on {day} puts {_money(value)} in {income[0][0]}, but its text says '{m[0]}': {told[:90]}. Money that has to be given back is not a sale. Check the agreement."))
                elif key in straight and often[income[0][0]] * 10 <= entries[income[0][0]]:
                    direct.append(Lead("controller", value, f"{t.name}: entry {key} on {day} puts {_money(value)} received straight into {income[0][0]} with no invoice: {told[:90]}. Check whether it is a sale, a deposit or a loan."))
            for name, amount, _ in posted:
                if amount > 0 and _REPAIR.search(name):
                    repairs[name].append((amount, f"{t.name} entry {key} on {day}: {told[:90]}"))
    if direct and len(direct) * 20 <= max(sales_entries, 20):
        leads += direct
    for name, lines in repairs.items():
        usual = median(amount for amount, _ in lines)
        leads += [Lead("controller", amount, f"{_money(amount)} in {name} is far above its usual {_money(Decimal(usual))} ({where}). Check whether it bought equipment that lasts for years, or something for private use.")
                  for amount, where in sorted(lines, reverse=True)[:3] if len(lines) >= 4 and amount >= usual * 5]
    return leads if usable else None


def cash_building_up(tables: list[Table]) -> list[Lead] | None:
    moves: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    start: dict[str, Decimal] = {}
    for t in tables:
        if book := _ledger_entries(t):
            for _, posted, _, day in book[0]:
                for name, amount, _ in posted:
                    if day and _CASH_ACCOUNT.search(name) and not re.search(r"\bbank\b|expense|sales", name, re.I):
                        moves[name][f"{day:%Y-%m}"] += amount
        elif (columns := ledger_columns(t.headers)) and re.search(r"opening", t.subject, re.I):
            for r in t.rows:
                start[_text(r, columns[1])] = (number(r.get(columns[2])) or Decimal(0)) - (number(r.get(columns[3])) or Decimal(0))
    if not moves:
        return None
    leads = []
    for name, months in moves.items():
        held, ends = start.get(name, Decimal(0)), []
        for month in sorted(months):
            held += months[month]
            ends.append((month, held))
        if len(ends) >= 4:
            usual = median(value for _, value in ends[:-2])
            month, last = ends[-1]
            if usual > 0 and last >= usual * 3 and last == max(v for _, v in ends):
                leads.append(Lead("treasury", last, f"{name} shows {_money(last)} at the end of {month}. It was usually about {_money(Decimal(usual))}. Count the cash and compare the deposit slips with the daily cash sales."))
    return leads


def _lines_by_order(t: Table) -> dict[str, list[Row]]:
    column = next((h for h in t.headers if _ORDER.search(words(h).strip())), "")
    lines: dict[str, list[Row]] = defaultdict(list)
    for r in t.rows if column else []:
        if key := re.sub(r"[^a-z0-9]", "", _text(r, column).casefold()):
            lines[key].append(r)
    return lines


def _same_item(first: str, second: str) -> bool:
    a, b = (set(re.findall(r"[^\W_]{3,}", text.casefold())) for text in (first, second))
    return bool(a & b)


def bills_against_goods(tables: list[Table]) -> list[Lead] | None:
    """Bills for more than was received, or at a higher price than was ordered."""
    bills = [t for t in tables if re.search(r"purchase|bill|invoice|payable", t.subject, re.I) and not _is_order(t) and _find(t, _QUANTITY) and _find(t, _RATE) and _lines_by_order(t)]
    received = [t for t in tables if re.search(r"\bgrn\b|goods|receiv|receipt note|inward", f"{t.subject} {' '.join(t.headers)}", re.I) and t not in bills and _find(t, _QUANTITY) and _lines_by_order(t)]
    orders = [t for t in tables if _is_order(t) and t not in received and _find(t, _RATE) and _lines_by_order(t)]
    if not bills or not (received or orders):
        return None
    leads: list[Lead] = []
    for t in bills:
        quantity, rate, item = _find(t, _QUANTITY), _find(t, _RATE), _find(t, _ITEM)
        party = _party(t.headers)
        named = [h for h in t.headers if re.search(r"\b(?:bill|invoice)\b", words(h), re.I) and not re.search(r"date|total|value|amount", words(h), re.I)] or _document_columns(t.headers, t.rows)
        for goods in received:
            came, absent, short = _lines_by_order(goods), [], []
            what, count = _find(goods, _ITEM), _find(goods, _QUANTITY)
            own = _lines_by_order(t)
            for key, lines in own.items():
                if key not in came:
                    absent += lines
                    continue
                for name in {_text(r, item).casefold() for r in lines} if item else {""}:
                    billed = [r for r in lines if not item or _text(r, item).casefold() == name]
                    got = [r for r in came[key] if len(lines) == 1 or not item or not what or _same_item(_text(r, what), name)]
                    asked = sum((number(r.get(quantity)) or Decimal(0) for r in billed), Decimal(0))
                    there = sum((number(r.get(count)) or Decimal(0) for r in got), Decimal(0))
                    if got and there > 0 and there < asked and (asked - there) * 200 >= asked:
                        price = number(billed[0].get(rate)) or Decimal(0)
                        short.append(((asked - there) * price, f"{_text(billed[0], party)} {_text(billed[0], named[0]) if named else ''} billed {_money(asked)}, received {_money(there)} (row {_row(billed[0])}), {_money((asked - there) * price)} too much"))
            if short and _few(len(short), len(own)):
                short.sort(reverse=True)
                leads.append(Lead("payables", short[0][0], f"{t.name} against {goods.name}: {'; '.join(text for _, text in short[:3])}. Check for a later delivery or a credit note."))
            if absent and _few(len(absent), len(own)):
                total = _total_column(t)
                absent.sort(key=lambda r: -(number(r.get(total)) or Decimal(0)))
                listed = "; ".join(f"{_text(r, party)} {_text(r, named[0]) if named else ''} {_money(number(r.get(total)) or Decimal(0))} (row {_row(r)})" for r in absent[:4])
                leads.append(Lead("payables", number(absent[0].get(total)) or Decimal(0),
                                  f"{t.name}: no goods receipt in {goods.name} for {listed}. Find the delivery note before paying, or ask who saw the goods."))
        for order in orders:
            agreed, dearer = _lines_by_order(order), []
            for key, lines in _lines_by_order(t).items():
                if len(agreed.get(key, [])) == 1 and len(lines) == 1:
                    asked_rate, order_rate = number(lines[0].get(rate)), number(agreed[key][0].get(_find(order, _RATE)))
                    if asked_rate and order_rate and asked_rate > order_rate * Decimal("1.005"):
                        extra = (asked_rate - order_rate) * (number(lines[0].get(quantity)) or Decimal(0))
                        dearer.append((extra, f"{_text(lines[0], party)} {_text(lines[0], named[0]) if named else ''} at {asked_rate}, ordered at {order_rate} (row {_row(lines[0])}), {_money(extra)} more"))
            if dearer and _few(len(dearer), len(agreed)):
                dearer.sort(reverse=True)
                leads.append(Lead("commercial", dearer[0][0], f"{t.name} against {order.name}: {'; '.join(text for _, text in dearer[:3])}. Check whether a price change was agreed."))
    return leads


def price_rise(tables: list[Table]) -> list[Lead] | None:
    """One supplier charging more for an item than it has before, while its other suppliers do not."""
    leads, usable = [], False
    for t in tables:
        party, item, rate, quantity = _party(t.headers), _find(t, _ITEM), _find(t, _RATE), _find(t, _QUANTITY)
        if not (party and item and rate and quantity and t.days) or re.search(r"\bsales|customer", f"{t.subject} {party}", re.I) or _is_order(t):
            continue
        usable = True
        bought: dict[str, dict[str, list[tuple[date, Decimal, Row]]]] = defaultdict(lambda: defaultdict(list))
        for r in t.rows:
            if (price := number(r.get(rate))) and price > 0 and _row(r) in t.days and _text(r, item):
                bought[_text(r, item).casefold()][_text(r, party)].append((t.days[_row(r)], price, r))
        for suppliers in bought.values():
            for who, lines in suppliers.items():
                lines.sort(key=lambda line: line[0])
                flat = Counter(price for _, price, _ in lines[:-1]).most_common(1)
                # A price that had stayed the same shows an agreement. Market prices move all the time.
                if not flat or flat[0][1] < 3 or flat[0][1] * 3 < len(lines[:-1]) * 2:
                    continue
                usual = flat[0][0]
                raised = [line for line in lines if line[1] > usual * Decimal("1.02") and line[0] >= next(d for d, p, _ in lines if p == usual)]
                if raised and len(raised) * 2 < len(lines):
                    extra = sum(((p - usual) * (number(r.get(quantity)) or Decimal(0)) for _, p, r in raised), Decimal(0))
                    leads.append(Lead("commercial", extra, f"{t.name}: {who} charged {raised[0][1]} for {_text(raised[0][2], item)} from {raised[0][0]} (row {_row(raised[0][2])}) after {usual} on {flat[0][1]} earlier bills, "
                                                           f"{_money(extra)} more so far. Compare the contract and ask who agreed the change."))
    return leads if usable else None


def not_on_the_list(tables: list[Table]) -> list[Lead] | None:
    masters = [(t, _who(t)) for t in tables if re.search(r"(?:supplier|vendor).*(?:master|list)|(?:master|list).*(?:supplier|vendor)", t.subject, re.I) and _who(t)]
    paid = [(t, _party(t.headers), _total_column(t)) for t in tables if re.search(r"payment|paid|purchase", t.subject, re.I) and not _is_order(t)]
    if not masters or not any(p and a for _, p, a in paid):
        return None
    known = {normalize_name(_text(r, who)) for t, who in masters for r in t.rows}
    leads = []
    for t, party, amount in paid:
        if not party or not amount or re.search(r"customer|buyer", party, re.I):
            continue
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for r in t.rows:
            if _text(r, party):
                totals[_text(r, party)] += number(r.get(amount)) or Decimal(0)
        strange = sorted(((v, n) for n, v in totals.items() if normalize_name(n) not in known), reverse=True)
        if strange and len(strange) * 5 <= len(totals):
            leads.append(Lead("payables", strange[0][0], f"{t.name}: {', '.join(f'{n} {_money(v)}' for v, n in strange[:4])} not found in {masters[0][0].name}. Check who added the supplier and what was supplied."))
    return leads


def credited_after_month_end(tables: list[Table]) -> list[Lead] | None:
    notes = [(t, h) for t in tables if re.search(r"credit.?note|\breturns?\b", t.subject, re.I)
             and (h := _find(t, re.compile(r"\b(?:invoice|bill|against|original)\b", re.I), r"date|value|amount|total"))]
    sold: dict[str, tuple[date, Decimal]] = {}
    for t in tables:
        if re.search(r"sales|invoice", t.subject, re.I) and not re.search(r"credit|purchase", t.subject, re.I) and (keys := _document_columns(t.headers, t.rows)) and (amount := _total_column(t)):
            sold.update({_text(r, keys[0]).casefold(): (t.days[_row(r)], number(r.get(amount)) or Decimal(0)) for r in t.rows if _row(r) in t.days})
    if not notes or not sold:
        return None
    leads = []
    for t, column in notes:
        amount = _total_column(t)
        for r in t.rows:
            sale, day, value = sold.get(_text(r, column).casefold()), t.days.get(_row(r)), number(r.get(amount)) if amount else None
            if sale and day and value and sale[0].day >= 25 and (day.year, day.month) != (sale[0].year, sale[0].month) and 0 < (day - sale[0]).days <= 45 and abs(value) * 10 >= abs(sale[1]) * 9 > 0:
                leads.append(Lead("receivables", abs(value), f"{_text(r, column)}, a sale of {_money(sale[1])} on {sale[0]}, was cancelled by a credit note on {day} ({t.name} row {_row(r)}). Check that the goods really left, and which month the sale belongs to."))
    return leads


def _covered_month_missing(t: Table, party: str, amount: str, last: str) -> list[Lead]:
    """Power and phone bills arrive a month late and name the month they cover. The last month is then easily left out."""
    about = [h for h in t.headers if re.search(r"description|narration|particular|detail|remark|\bitem\b|\bfor\b", words(h), re.I)]
    covered: dict[str, dict[str, Decimal]] = defaultdict(dict)
    for r in t.rows:
        named = record_leads.month_named(" ".join(_text(r, h) for h in about))
        if named and _row(r) in t.days and (value := number(r.get(amount))) and value > 0:
            covered[_text(r, party)][named] = value
    leads = []
    for who, bills in covered.items():
        latest = max(bills)
        if len(bills) >= 4 and latest < last and int(last[:4]) * 12 + int(last[5:]) - int(latest[:4]) * 12 - int(latest[5:]) == 1:
            leads.append(Lead("controller", bills[latest], f"{t.name}: the last bill of {who} covers {latest} ({_money(bills[latest])}), and none covers {last}. If the result is for {last}, that cost is not in it yet. Ask for the bill or estimate it."))
    return leads


def usual_cost_missing(tables: list[Table]) -> list[Lead] | None:
    """A supplier billed in most of the last months and not in the latest whole one: rent, power, software."""
    leads, usable = [], False
    for t in tables:
        party, amount = _party(t.headers), _total_column(t)
        if not party or not amount or not t.days or not re.search(r"purchase|\bbills?\b|supplier invoice|expense|payable", t.subject, re.I) or _is_order(t) or re.search(r"outstanding|open", t.subject, re.I):
            continue
        months = sorted({f"{d:%Y-%m}" for d in t.days.values()})
        if len(months) < 6:
            continue
        usable = True
        # The last month counts only when its records reach the final week.
        latest = months[-1] if max(d.day for d in t.days.values() if f"{d:%Y-%m}" == months[-1]) >= 24 else months[-2]
        before = [m for m in months if m < latest][-5:]
        billed: dict[str, dict[str, Decimal]] = defaultdict(dict)
        for r in t.rows:
            if _row(r) in t.days and (value := number(r.get(amount))) and value > 0:
                month = f"{t.days[_row(r)]:%Y-%m}"
                billed[_text(r, party)][month] = billed[_text(r, party)].get(month, Decimal(0)) + value
        leads += _covered_month_missing(t, party, amount, months[-1])
        for who, held in billed.items():
            past = [held[m] for m in before if m in held]
            # Goods bought when needed have gaps of their own. A regular charge is about the same each month.
            if latest not in held and not any(m > latest for m in held) and len(past) >= 4 and before[-1] in held and max(past) <= min(past) * 2:
                usual = Decimal(median(past))
                leads.append(Lead("controller", usual, f"{t.name}: {who} billed about {_money(usual)} in {len(past)} of the {len(before)} months before {latest}, and nothing in {latest}. Ask whether the bill has not arrived, was paid early or has stopped. A missing bill makes profit look higher."))
    return leads if usable else None


TESTS = (
    Test("one bank account for two names", "payables", "supplier, staff or payment lists that show bank account numbers", shared_accounts),
    Test("pay after leaving, without attendance or above the hours recorded", "payroll", "a pay register for each month, with leaving dates or attendance", pay_and_time),
    Test("one bill entered under two numbers", "payables", "a purchase register or payment list with bill numbers", one_bill_two_numbers),
    Test("bills against goods received and prices ordered", "payables", "bills that name their order, with the goods receipts or orders", bills_against_goods),
    Test("a price that rose after staying the same", "commercial", "a purchase register with item, quantity and rate", price_rise),
    Test("several documents just under a round limit", "payables", "orders, bills or payments with dates and numbers", just_under_a_limit),
    Test("paid suppliers missing from the supplier list", "payables", "a supplier list and a payment or purchase list", not_on_the_list),
    Test("missing approvals and self-approval", "controls", "records that name who approved them", no_approval),
    Test("money out and the same amount back", "treasury", "a bank statement with a running balance", out_and_back),
    Test("one accounting entry made twice", "controller", "a day book or journal with entry numbers", entered_twice),
    Test("deposits or loans shown as sales, equipment shown as repairs", "controller", "a day book or journal with entry numbers", odd_postings),
    Test("cash building up in the books", "treasury", "a day book with cash accounts", cash_building_up),
    Test("a usual monthly bill that is missing", "controller", "a purchase or expense register for six months or more", usual_cost_missing),
    Test("stock count against the books", "controls", "a stock count and the book quantities", stock_count),
    Test("sales cancelled just after a month end", "receivables", "credit notes that name the invoice, with the sales list", credited_after_month_end),
    Test("one receipt claimed twice", "payables", "expense claims with the person, the shop or receipt number, date and amount", same_receipt),
    Test("money received for an invoice still shown as unpaid", "receivables", "a list of unpaid customer invoices beside the bank statement", paid_but_still_open),
    Test("insurance, licences and permits that have run out", "controls", "an insurance, licence or permit list with end dates", run_out),
)


def review(tables: Sequence[Table], *, each: int | None = 3) -> dict[str, Any]:
    """Every test on every table that fits it. Larger amounts come first within a test."""
    # 'purchase_orders' and 'purchase orders' are the same subject.
    usable = [t._replace(subject=words(t.subject)) for t in tables if t.rows and t.headers]
    found: list[dict[str, str]] = []
    ran, waiting = [], {}
    for test in TESTS:
        leads = test.run(usable)
        if leads is None:
            waiting[test.name] = test.needs
            continue
        ran.append(f"{test.name}: {len(leads) or 'nothing'} found")
        leads.sort(key=lambda lead: -lead.amount)
        found += [{"for": lead.role, "check": lead.text} for lead in leads[:each]]
        if each is not None and len(leads) > each:
            found.append({"for": test.role, "check": f"{len(leads) - each} more of the kind: {test.name}."})
    return {"found": found, "tested": ran, "not_tested_needs": waiting}


def tables_in(root: Path, paths: Sequence[Path], usual: str = "") -> list[Table]:
    """The readable tables under a folder, without their total lines. `usual` is how undecided dates are written there."""
    import answer_figures as figures

    found = []
    for path in paths:
        try:
            headers, rows = figures.table(path)
            dated, order = figures.file_dates(path)
            skip = set(figures.file_totals(path).left_out)
            months = figures.source_months(path)
        except (OSError, ValueError, BadZipFile, csv.Error, TypeError, RecursionError, KeyError):
            continue
        kept = [r for r in rows if _row(r) not in skip]
        days = {_row(r): day for r in kept if dated and (day := figures.cell_date(r.get(dated), order or usual))}
        found.append(Table(path.relative_to(root).as_posix(), figures.subject(path), tuple(headers), kept, days,
                           record_leads.month_named(path.name) or (months[0] if len(months) == 1 else "")))
    return found
