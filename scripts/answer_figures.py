"""Calculate the figures behind an owner answer from the original rows, and recheck them at review.

quick_answer.py saves the request and its results. review_report.py recalculates the same request from the
registered originals, so a changed source, an edited file or a figure without a source cannot pass.
"""
from __future__ import annotations

import ast
import calendar
import email
import email.policy
import html
import json
import re
import zipfile
from collections import Counter, OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

import pdf_access
import record_leads
from answer_rows import (
    Difference,
    TotalLines,
    Trace,
    accounts,
    amount_columns,
    balance_leads,
    fill_entries,
    heading_unit,
    is_books,
    ledger_columns,
    left_out_accounts,
    money_held,
    numbered_leads,
    one_way,
    runs_on,
    title_unit,
    total_lines,
    words,
    table_scans,
    trace_difference,
    unit_factor,
)
from answer_rows import number as number
from answer_wording import (
    QUOTED,
    RULE_DAY,
    DueSource,
    MonthRef,
    asks_overall,
    attached_months,
    claim_problems,
    claimed_span,
    direction_problems,
    due_date_problems,
    fit_years,
    explains_no_profit,
    label_words,
    lists_names,
    month_is_sure,
    month_refs,
    month_words,
    names_mentioned,
    other_label,
    owner_said,
    quoted_from,
    rule_date,
    says_missing,
    sentences,
    share_problem,
    small_numbers,
    span_words,
    sum_problems,
    topics,
)
from due_dates import country_rules, dates_in, due_dates, joined
from finmath import (
    CURRENCY_CODE_PATTERN,
    FinDataError,
    configured_workspace,
    quantize_money,
    read_text_auto,
    round_fraction,
    sha256_file,
)
from map_table import _list_xlsx_sheets, _read_raw_table

CHECK = "answer_figures"
UNSTATED = "NOT STATED"
KINDS = ("amount", "count", "percent", "date")
Row = dict[str, Any]
# The date is in the records, but the words beside it match no record. No record contradicts it, so the agent is told and decides.
# What a sentence means is for the agent to judge. These point at the place to look and refuse nothing.
_ADVICE = frozenset({"date_beside_other_words", "month_beside_other_words", "name_beside_other_words", "written_in_records", "shown_elsewhere", "assumption_said_nearby", "part_of_period"})
_KEYS = {"label", "from", "sheet", "sum", "count", "column", "row", "where", "by", "calc", "assume", "why", "rule",
         "value", "kind", "decimals", "date_order", "gap", "months", "unit", "keep_rows", "quote", "page", "line"}
# Unpaid leave in a payroll register is not an open list of bills.
_OPEN_LIST = re.compile(r"outstanding|overdue|settled|unpaid(?!\s+leave)|\bage?ing\b", re.I)
_OPEN_FILE = re.compile(r"\bopen\b|outstanding|\bage?ing\b|unpaid|\b(?:receivable|payable|due)s?\b", re.I)
_DUE_COLUMN = re.compile(r"\bdue|deadline|pay(?:able)?\s*(?:by|before|on)\b|last\s*(?:date|day)|promis|expir|renew|valid|matur|\bends?\b", re.I)
_OTHER_DATE = re.compile(r"due|join|left|last|birth|expir|valid|start|end|promis|required", re.I)
_TIME = r"(?:[ T]+\d{1,2}[:.]\d{2}.*)?"
_NUMERIC_DATE = re.compile(rf"(?<![\d.,/-])(\d{{1,2}})([-/.])(\d{{1,2}})\2(\d{{4}}|\d{{2}})(?!\d|[-/.,]\d){_TIME}")
_YEAR_FIRST = re.compile(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})(?:[ T].*)?")
_NAMED_DATE = re.compile(rf"(\d{{1,2}})[-\s]([A-Za-z]{{3}})[a-z]*[-\s](\d{{4}}|\d{{2}}){_TIME}")
_MONTH_FIRST = re.compile(rf"([A-Za-z]{{3}})[a-z]*\.?\s+(\d{{1,2}}),?\s+(\d{{4}}){_TIME}")
_WORD_NUMBERS = {w: i for i, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"], 1)}
# Unit conversions only. Any other number is a figure and needs its own source.
_CALENDAR_NUMBERS = {Fraction(n) for n in (1, 2, 7, 12, 24, 28, 29, 30, 31, 52, 60, 100, 365, 366, 1000)}
_ASSUMED = re.compile(r"\bassum|\bestimat|\bsuppos|\bforecast|\bexpect|\bif\b", re.I)
_CHANGE = re.compile(r"\b(?:gr[eo]w\w*|r[io]se\w*|risen|f[ae]ll\w*|drop\w*|increas\w*|decreas\w*|declin\w*|chang\w*|up|down)\b", re.I)
# Balances, prices and limits hold at a date. They are not totals for a period.
_AS_AT = re.compile(r"balance|closing|opening|outstanding|\brate|price|\bfee\b|\blimit\b|budget|\bplan|annual|yearly|\bdue\b", re.I)
_NAME_COLUMN = re.compile(r"(?:.*[ _])?(?:name|customer|client|supplier|vendor|party|employee|driver|payee)(?:[ _]name)?", re.I)
_DOLLARS = frozenset({"USD", "AUD", "CAD", "NZD", "SGD", "HKD", "TWD", "JMD", "TTD", "FJD", "BBD", "BSD", "BZD", "NAD", "LRD"})
_CURRENCY_MARKS = {"\u20b9": frozenset({"INR"}), "$": _DOLLARS, "\u20ac": frozenset({"EUR"}), "\u00a3": frozenset({"GBP"}),
                   "\u00a5": frozenset({"JPY", "CNY"}), "rs": frozenset({"INR", "PKR", "LKR", "NPR", "MUR"})}
_CELL_MARK = re.compile(rf"([\u20b9$\u20ac\u00a3\u00a5])|(?<![A-Za-z])(Rs)\b|(?<![A-Za-z])({CURRENCY_CODE_PATTERN})(?![A-Za-z])", re.I)
_WORD_CODES = "(?:ALL|TOP|TRY|CUP|MOP|GEL|SOS|COP|MAD|PEN|RON|BAM|BOB|LAK|SHP|SSP|ANG|AMD|STD|STN|SLE|VED|XAD)"
_CODES = CURRENCY_CODE_PATTERN.replace("(?-i:", "(?:")
_HEADING_MARK = re.compile(r"([\u20b9$\u20ac\u00a3\u00a5])|(?<![A-Za-z])(Rs)(?![A-Za-z])|(?<![A-Za-z])"
                           r"(INR|USD|EUR|GBP|AED|SAR|QAR|OMR|KWD|BHD|SGD|AUD|CAD|NZD|HKD|JPY|CNY|CHF|ZAR|MYR|THB"
                           # Any other code in brackets or at the end. One that is also a word or a name counts only in brackets.
                           rf"|(?<=[(\[])(?:{_CODES})(?=[)\]])|(?!{_WORD_CODES}\b)(?:{_CODES})(?=\W*$))(?![A-Za-z])")
_CURRENCY_COLUMN = re.compile(r"(?:.*[ _])?(?:currency|ccy)(?:[ _]code)?", re.I)
_FOREIGN_COLUMN = re.compile(r"foreign|original[ _]amount|\bfcy|fc[ _]amount", re.I)
_CURRENCY_WORDS = {"INR": "rupee", "USD": "us dollar", "GBP": "sterling", "EUR": "euro", "AED": "dirham"}


def months_in(period: str) -> list[str]:
    """Expand YYYY-MM, or a range between two months, into its months."""
    found = re.findall(r"\d{4}-(?:0[1-9]|1[0-2])", period)
    if not found:
        return []
    year, month = map(int, min(found).split("-"))
    months: list[str] = []
    while len(months) < 60:
        months.append(f"{year:04d}-{month:02d}")
        if months[-1] >= max(found):
            break
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


_SHEET = re.compile(r"(.+\.xlsx)#(.+)", re.I)


def split_sheet(path: Path) -> tuple[Path, str]:
    """The file and the sheet behind a name such as 'Payroll.xlsx#May'. The first sheet goes by the name of the file alone."""
    m = _SHEET.fullmatch(path.name)
    return (path.with_name(m[1]), m[2]) if m and not path.is_file() else (path, "")


def real_file(path: Path) -> Path:
    return split_sheet(path)[0]


def _sha(path: Path) -> str:
    """The fingerprint of the bytes. Within one calculation or review a file is read once."""
    path, seen = real_file(path), _LOOK.get()
    if seen is None:
        return sha256_file(path)
    if (key := ("bytes", path)) not in seen:
        seen[key] = sha256_file(path)
    return str(seen[key])


class Layout(NamedTuple):
    heading_row: int
    titles: tuple[str, ...]
    note: str = ""


@lru_cache(maxsize=512)
def _read(path: str, digest: str) -> tuple[tuple[str, ...], tuple[Row, ...], Layout]:
    book, sheet = split_sheet(Path(path))
    raw = _read_raw_table(book, sheet=sheet, skip_rows=None, as_shown=True)
    headers = tuple(str(h) for h in raw["headers"])
    rows, once = fill_entries(headers, raw["records"])
    note = f"{', '.join(once)} are written once for each entry. They are repeated here on its other lines." if once else ""
    return (headers, tuple(rows), Layout(int(raw["heading_row"]), tuple(text for _, text in raw["title_lines"]),
                                         " ".join(filter(None, (str(raw["conversion_notice"] or ""), note)))))


def _load(path: str, digest: str) -> tuple[tuple[str, ...], tuple[Row, ...]]:
    return _read(path, digest)[:2]


def table(path: Path) -> tuple[tuple[str, ...], tuple[Row, ...]]:
    return _load(str(path), _sha(path))


def layout(path: Path) -> Layout:
    """Where the heading is, and the title lines above it."""
    return _read(str(path), _sha(path))[2]


@lru_cache(maxsize=512)
def _sheets(path: str, digest: str) -> tuple[str, ...]:
    try:
        with zipfile.ZipFile(path) as book:
            return tuple(name for name, _ in _list_xlsx_sheets(book))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return ()


def sheet_names(path: Path) -> tuple[str, ...]:
    book = real_file(path)
    return _sheets(str(book), _version(book)) if book.suffix.lower() == ".xlsx" else ()


def subject(path: Path) -> str:
    """What a table is about: the file name without its ending, and the sheet name when there are several sheets."""
    book, sheet = split_sheet(path)
    names = sheet_names(path)
    return f"{book.stem} {sheet or names[0]}" if len(names) > 1 else book.stem


def with_sheets(path: Path) -> list[Path]:
    """One table for each sheet of a workbook. Any other file is one table."""
    return [path, *(path.with_name(f"{path.name}#{name}") for name in sheet_names(path)[1:])]


@lru_cache(maxsize=512)
def _total_lines(path: str, digest: str) -> TotalLines:
    return total_lines(*_load(path, digest))


def file_totals(path: Path) -> TotalLines:
    return _total_lines(str(path), _sha(path))


_LOOK: ContextVar[dict[Any, Any] | None] = ContextVar("one_look", default=None)


@contextmanager
def _one_look() -> Iterator[None]:
    """List and fingerprint the records once for one calculation or review. The next one looks again."""
    if _LOOK.get() is not None:
        yield
        return
    token = _LOOK.set({})
    scan_token = table_scans.set(OrderedDict())
    try:
        yield
    finally:
        table_scans.reset(scan_token)
        _LOOK.reset(token)


@lru_cache(maxsize=1024)
def _digest(path: str, stamp: tuple[int, ...]) -> str:
    return sha256_file(Path(path))


def _version(path: Path) -> str:
    """Fingerprint used to date a file. The file is read again only after its size or change time moves."""
    seen = _LOOK.get()
    path = real_file(path)
    if seen is not None and path in seen:
        return str(seen[path])
    s = path.stat()
    found = _digest(str(path), (s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino))
    if seen is not None:
        seen[path] = found
    return found


def date_order(values: list[str]) -> str:
    """Return the day-month order only when the values prove it."""
    found = [m for v in values if (m := _NUMERIC_DATE.fullmatch(v))]
    pairs = [(int(m[1]), int(m[3])) for m in found]
    short = [m for m in found if len(m[4]) == 2]
    if short and all(15 <= int(m[1]) <= 40 for m in short) and len({m[1] for m in short}) <= 3 and any(not 15 <= int(m[4]) <= 40 for m in short):
        return ""  # 25/12/05 and 26/01/19 put the year first.
    day_first, month_first = any(a > 12 for a, _ in pairs), any(b > 12 for _, b in pairs)
    return "" if day_first == month_first else ("dmy" if day_first else "mdy")


def cell_date(raw: Any, order: str) -> date | None:
    return _text_date(str(raw).strip(), order)


@lru_cache(maxsize=65536)
def _text_date(text: str, order: str) -> date | None:
    try:
        if m := _YEAR_FIRST.fullmatch(text):
            return date(int(m[1]), int(m[3]), int(m[4]))
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return date.fromisoformat(text + "-01")
        if m := _NAMED_DATE.fullmatch(text):
            return date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), [a.casefold() for a in calendar.month_abbr].index(m[2].casefold()), int(m[1]))
        if m := _MONTH_FIRST.fullmatch(text):
            return date(int(m[3]), [a.casefold() for a in calendar.month_abbr].index(m[1].casefold()), int(m[2]))
        if (m := _NUMERIC_DATE.fullmatch(text)) and order:
            day, month = (m[1], m[3]) if order.casefold() == "dmy" else (m[3], m[1])
            return date(int(m[4]) + (2000 if len(m[4]) == 2 else 0), int(month), int(day))
    except ValueError:
        return None
    return None


def _columns_with_dates(headers: tuple[str, ...], rows: tuple[Row, ...]) -> dict[str, list[str]]:
    result = {}
    for header in headers:
        values = [str(r.get(header) or "").strip() for r in rows]
        filled = [v for v in values if v]
        if filled and sum(1 for v in filled if cell_date(v, "dmy") or cell_date(v, "mdy")) * 2 > len(filled):
            result[header] = values
    return result


@lru_cache(maxsize=256)
def _dated_values(path: str, digest: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple((h, tuple(values)) for h, values in _columns_with_dates(*_load(path, digest)).items())


def file_dates(path: Path, order: str = "") -> tuple[str, str]:
    """Return the first column that dates the transactions and the proven day-month order."""
    columns = _dated_values(str(path), _version(path))
    proven = order or date_order([v for _, values in columns for v in values])
    return next((h for h, _ in columns if not _OTHER_DATE.search(h)), ""), proven


LARGEST = 4 * 1024 * 1024
_TABLE_FILES = frozenset({".csv", ".tsv", ".xlsx", ".json", ".jsonl"})


def listing(folder: Path) -> list[Path]:
    """What a folder holds. One that may not be opened holds nothing, and discover.py names it."""
    try:
        return sorted(folder.iterdir())
    except PermissionError:
        return []


def tables_in(folder: Path) -> list[Path]:
    """Every table in one folder. Each sheet of a workbook is a table."""
    seen = _LOOK.get()
    if seen is not None and folder in seen:
        return list(seen[folder])
    found = [t for p in listing(folder)
             if p.suffix.lower() in _TABLE_FILES and not p.name.startswith((".", "~$"))
             and p.is_file() and not p.is_symlink() and p.stat().st_size <= LARGEST for t in with_sheets(p)]
    if seen is not None:
        seen[folder] = found
    return list(found)


def _is_link(folder: Path) -> bool:
    # Python 3.11 cannot name a Windows junction, but resolving one gives another place.
    return folder.is_symlink() or folder.resolve() != folder.parent.resolve() / folder.name


def folders_in(root: Path) -> list[Path]:
    """The folder and every folder inside it, without hidden folders and links that lead elsewhere."""
    seen = _LOOK.get()
    key = root / "*"
    if seen is not None and key in seen:
        return list(seen[key])
    found = []
    waiting = [root]
    while waiting:
        folder = waiting.pop(0)
        found.append(folder)
        if len(found) > 500:
            raise FinDataError(f"{root} holds more than 500 folders. Choose the folder with this company's records.")
        waiting += [d for d in listing(folder) if d.is_dir() and not _is_link(d) and not d.name.startswith(".")]
    found = [root, *sorted(found[1:])]
    if seen is not None:
        seen[key] = found
    return list(found)


@lru_cache(maxsize=512)
def _month_counts(path: str, digest: str, order: str) -> tuple[tuple[str, int], ...]:
    column, proven = file_dates(Path(path), order)
    if not column:
        return ()
    _, rows = _load(path, digest)
    return tuple(Counter(f"{d:%Y-%m}" for r in rows if (d := cell_date(r.get(column), proven))).items())


def file_months(path: Path, order: str = "") -> Counter[str]:
    return Counter(dict(_month_counts(str(path), _version(path), order)))


def source_months(path: Path) -> list[str]:
    """Months a file covers. An undated file takes the main month of the dated files beside it."""
    own = file_months(path)
    if own:
        return sorted(own)
    if named := _sheet_month(path):
        return [named]
    return list(_months_beside(tuple((str(p), _version(p)) for p in tables_in(path.parent))))


def _sheet_month(path: Path) -> str:
    """The month that a sheet is named after, such as 'May 2026' or 'May-26'."""
    names = sheet_names(path)
    if len(names) < 2:
        return ""
    m = re.fullmatch(r"\W*(" + "|".join(calendar.month_abbr[1:]) + r")[a-z]*[\s_'\u2019-]*(\d{4}|\d{2})\W*", split_sheet(path)[1] or names[0], re.I)
    if not m:
        return ""
    return f"{int(m[2]) + (2000 if len(m[2]) == 2 else 0)}-{[a.casefold() for a in calendar.month_abbr].index(m[1].casefold()):02d}"


@lru_cache(maxsize=64)
def _months_beside(files: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    beside: Counter[str] = Counter()
    order = date_order([v for name, _ in files for v in _all_date_text(Path(name))])
    for name, _ in files:
        try:
            beside.update(file_months(Path(name), order))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not beside:
        return ()
    month, seen = beside.most_common(1)[0]
    return (month,) if seen * 2 > sum(beside.values()) else ()


def _all_date_text(path: Path) -> tuple[str, ...]:
    try:
        return tuple(v for _, values in _dated_values(str(path), _version(path)) for v in values)
    except (OSError, ValueError, KeyError, TypeError):
        return ()


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def _column(name: Any, headers: tuple[str, ...], source: str) -> str:
    if str(name) in headers:
        return str(name)
    close = [h for h in headers if _plain(h) == _plain(str(name))]
    if len(close) == 1:
        return close[0]
    raise FinDataError(f"{source} has no column '{name}'. Its columns are: {', '.join(headers)}.")


def _matches(cell: Any, wanted: Any, order: str) -> bool:
    if isinstance(wanted, list):
        return any(_matches(cell, item, order) for item in wanted)
    text, want = str(cell if cell is not None else "").strip(), str(wanted).strip()
    if want.startswith("!="):
        return not _matches(cell, want[2:], order)
    if want.startswith("~"):
        return want[1:].strip().casefold() in text.casefold()
    if m := re.fullmatch(r"(\S+)\s*\.\.\s*(\S+)", want):
        return _matches(cell, ">=" + m[1], order) and _matches(cell, "<=" + m[2], order)
    if m := re.fullmatch(r"(>=|<=|>|<)\s*(.+)", want):
        left: Any = cell_date(text, order)
        right: Any = cell_date(m[2], order)
        if left is None or right is None:
            left, right = number(text), number(m[2])
        if left is None or right is None:
            return False
        return bool({">=": left >= right, "<=": left <= right, ">": left > right, "<": left < right}[m[1]])
    if text.casefold() == want.casefold():
        return True
    if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", want) and (day := cell_date(text, order)):
        return day.isoformat().startswith(want)
    left, right = number(text), number(want)
    return left is not None and left == right


def _select(item: Row, headers: tuple[str, ...], rows: tuple[Row, ...], order: str, source: str) -> list[Row]:
    chosen = list(rows)
    where = item.get("where") or {}
    if not isinstance(where, dict):
        raise FinDataError('Write "where" as {"Column": "value"}.')
    for name, wanted in where.items():
        column = _column(name, headers, source)
        if (re.search(r"\d{4}-\d{2}", str(wanted)) and not order
                and any(_NUMERIC_DATE.fullmatch(str(r.get(column) or "").strip()) for r in rows)):
            raise FinDataError(f"{source} does not show whether {column} is day-first. Add \"date_order\": \"dmy\" or \"mdy\" after checking.")
        kept = [r for r in chosen if _matches(r.get(column), wanted, order)]
        if not kept:
            seen = Counter(str(r.get(column) or "").strip() or "(blank)" for r in chosen)
            raise FinDataError(f"No row in {source} has {column} = {wanted}. Values there include: "
                               f"{', '.join(v[:40] for v, _ in seen.most_common(8))}.")
        chosen = kept
    if "row" in item:
        wanted = item["row"]
        if isinstance(wanted, dict):
            raise FinDataError(f"\"row\" is a row number. Write \"where\": {json.dumps(wanted, ensure_ascii=False)} with \"column\" instead.")
        if wanted in ("last", "first"):
            # Notes under a statement, such as '*** end of statement ***', hold no amount.
            holds = amount_columns(headers, chosen)
            chosen = [r for r in chosen if not holds or any(number(r.get(h)) is not None for h in holds)]
            chosen = [chosen[-1 if wanted == "last" else 0]] if chosen else []
        else:
            numbers = {int(n) for n in (wanted if isinstance(wanted, list) else [wanted]) if str(n).isdigit()}
            chosen = [r for r in chosen if r["_source_row"] in numbers]
            if not numbers or len(chosen) != len(numbers):
                raise FinDataError(f"{source} has no data row {wanted}. Use the row number in the original file, counting title lines, the heading and blank rows."
                                   + (f" The rows run from {rows[0]['_source_row']} to {rows[-1]['_source_row']}." if rows else ""))
    return chosen


def _blank_gap(column: str, headers: tuple[str, ...], rows: list[Row]) -> list[int]:
    """Rows with no usable amount, unless a paired column (such as money in and money out) explains the blank."""
    blank = [r for r in rows if not str(r.get(column) or "").strip()]
    odd = [r["_source_row"] for r in rows if str(r.get(column) or "").strip() and number(r.get(column)) is None]
    if blank and len(blank) * 2 <= len(rows):
        paired = any(
            sum(1 for r in blank if number(r.get(other)) is not None) * 2 > len(blank)
            and not any(number(r.get(other)) is not None and number(r.get(column)) is not None for r in rows)
            for other in headers if other != column)
        if not paired:
            odd += [r["_source_row"] for r in blank]
    return sorted(odd)


def _codes(m: re.Match[str]) -> frozenset[str]:
    return _CURRENCY_MARKS.get(m[1] or (m[2] or "").casefold()) or frozenset({str(m[3]).upper()})


def _row_currency(row: Row, column: str, headers: tuple[str, ...]) -> frozenset[str] | None:
    """Currency of one amount: the mark in the cell, then its heading, then the row's Currency column."""
    if m := _CELL_MARK.search(str(row.get(column) or "")) or _HEADING_MARK.search(column.replace("_", " ")):
        return _codes(m)
    stated = next((h for h in headers if _CURRENCY_COLUMN.fullmatch(h)), None)
    # Beside a foreign amount, the Currency column describes that amount and not the home amount.
    describes = _FOREIGN_COLUMN.search(column) or not any(_FOREIGN_COLUMN.search(h) for h in headers)
    m = _CELL_MARK.fullmatch(str(row.get(stated) or "").strip()) if stated and describes else None
    return _codes(m) if m else None


@lru_cache(maxsize=256)
def _file_currencies(path: str, digest: str) -> frozenset[frozenset[str]]:
    """Every currency shown by the amounts, headings and Currency column of one file."""
    headers, rows, above = _read(path, digest)
    seen = {_codes(m) for h in (*headers, *above.titles) if (m := _HEADING_MARK.search(h.replace("_", " ")))}
    for row in rows:
        for header in headers:
            text = str(row.get(header) or "").strip()
            if len(text) <= 40 and (m := _CELL_MARK.search(text)) and (
                    number(text) is not None or _CURRENCY_COLUMN.fullmatch(header) and _CELL_MARK.fullmatch(text)):
                seen.add(_codes(m))
    return frozenset(seen)


def _named_currency(source: str, root: Path, currency: str) -> Path:
    path = _find(source, root)
    headers, rows = table(path)
    text = " ".join([*headers, *layout(path).titles, *(str(v) for r in rows for k, v in r.items() if not k.startswith("_"))])
    marks = {code for m in _HEADING_MARK.finditer(text) for code in _codes(m)}
    if currency not in marks and not re.search(rf"(?<![A-Za-z]){re.escape(currency)}(?![A-Za-z])", text) and _CURRENCY_WORDS.get(currency, "\n") not in text.casefold():
        raise FinDataError(f"{path.name} does not state {currency}. Name a record that does in \"currency_from\", beside \"currency\" in the request, or set \"currency\" to \"not stated\".")
    return path


def _check_currency(entry: Row, group: list[Row], columns: list[str], headers: tuple[str, ...], currency: str,
                    named: Path | None, root: Path | None = None) -> None:
    """Refuse an amount whose rows show another currency, several currencies, or none at all."""
    path = Path(entry["path"])
    shown_by: dict[frozenset[str], list[int]] = {}
    unmarked = False
    for row in group:
        for column in columns:
            if number(row.get(column)) is None and len(columns) > 1:
                continue
            if str(row.get(column) or "").strip():
                if mark := _row_currency(row, column, headers):
                    shown_by.setdefault(mark, []).append(row["_source_row"])
                else:
                    unmarked = True
    if len(shown_by) > 1:
        seen = "; ".join(f"{_code_name(k)} in row {', '.join(map(str, v[:4]))}" for k, v in shown_by.items())
        raise FinDataError(f"{path.name} mixes currencies in {', '.join(columns)} ({seen}). They cannot be added. Narrow it with \"where\", "
                           "or use the column already converted to one currency.")
    for mark in shown_by:
        if currency == UNSTATED:
            raise FinDataError(f"{path.name} shows {_code_name(mark)} for these rows. Set \"currency\" to that, not \"not stated\".")
        if currency not in mark:
            raise FinDataError(f"{path.name} shows {_code_name(mark)} for these rows, not {currency}. Use the {currency} column or rows, "
                               f"or make a separate request with \"currency\": \"{_code_name(mark)}\".")
    if not unmarked or currency == UNSTATED or named:
        if named and unmarked:
            entry.update(currency_path=str(named))
        return
    inside = _file_currencies(str(path), _sha(path))
    if len(inside) == 1:
        if currency not in next(iter(inside)):
            raise FinDataError(f"{path.name} shows {_code_name(next(iter(inside)))}, not {currency}. Correct \"currency\".")
        return
    beside: dict[frozenset[str], Path] = {}
    if not inside:
        for other in tables_in(path.parent):
            try:
                for mark in _file_currencies(str(other), _sha(other)):
                    beside.setdefault(mark, other)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    where = "in the same folder"
    if not inside and not beside and root:
        # Exports are often sorted into folders. Every file that states a currency has to state the same one.
        where = "in the same records"
        for other in all_tables(root):
            with suppress(OSError, ValueError, KeyError, TypeError):
                for mark in _file_currencies(str(other), _sha(other)):
                    beside.setdefault(mark, other)
    if len(beside) == 1 and currency in next(iter(beside)):
        source = next(iter(beside.values()))
        entry.update(currency_path=str(source))
        entry["notes"].append(f"{path.name} shows no currency. {currency} is taken from {source.name} {where}.")
        return
    raise FinDataError(f"nothing in {path.name} shows that {', '.join(columns)} is in {currency}. Beside \"currency\" in the request, not in the figure, add \"currency_from\" with the name of a record that "
                       "states it, or set \"currency\" to \"not stated\".")


def _code_name(mark: frozenset[str]) -> str:
    return "USD" if "USD" in mark else "INR" if "INR" in mark else sorted(mark)[0]


def _find(source: str, root: Path, sheet: str = "") -> Path:
    path = Path(source)
    path, named = split_sheet((path if path.is_absolute() else root / path).resolve())
    if sheet and named and sheet.casefold() != named.casefold():
        raise FinDataError(f"\"from\" names the sheet {named} and \"sheet\" names {sheet}. Give one.")
    sheet = sheet or named
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        inside = list(dict.fromkeys(real_file(p) for p in all_tables(root)))
        if path.suffix.lower() not in _TABLE_FILES:
            inside += [p for d in folders_in(root) for p in listing(d) if p.suffix.lower() == path.suffix.lower() and p.is_file() and not p.is_symlink()]
        # Only a bare file name is looked up elsewhere. A path that is wrong must not turn into another month's file.
        same = [p for p in inside if p.name.casefold() == path.name.casefold()] if not re.search(r"[\\/]", source) else []
        if len(same) != 1:
            listed = ", ".join(p.relative_to(root).as_posix() for p in (same or inside)[:60])
            raise FinDataError(f"{'Choose one file' if same else f'No file {source!r} in the records folder'}. "
                               f"Files there: {listed or 'none, check the folder'}.")
        path = same[0].resolve()
    if not sheet:
        return path
    names = sheet_names(path)
    index = next((i for i, n in enumerate(names) if n.casefold() == sheet.casefold()), None)
    if index is None:
        raise FinDataError(f"{path.name} has no sheet '{sheet}'. " + (f"Its sheets are: {', '.join(names)}." if names else "It is not a workbook with sheets."))
    return path.with_name(f"{path.name}#{names[index]}") if index else path


def _order_that_fits(values: list[str], months: list[str]) -> bool:
    """True when an unproven day-month order cannot move rows out of the period."""
    if not any(_NUMERIC_DATE.fullmatch(v) for v in values):
        return True
    return any(all((d := cell_date(v, order)) is None or f"{d:%Y-%m}" in months for v in values) for order in ("dmy", "mdy"))


def _months_in_name(name: str, year: str) -> set[str]:
    """The months a file is named after. 'Apr-Jun' and 'April to June' name three."""
    numbers = {a.casefold(): i for i, a in enumerate(calendar.month_abbr) if a}
    word = rf"(?<![A-Za-z])({'|'.join(numbers)})[a-z]*"
    if m := re.search(rf"{word}[\s_\d'\u2019]*(?:-|\u2013|to)[\s_]*{word}", name.replace("_", " "), re.I):
        first, last = numbers[m[1].casefold()], numbers[m[2].casefold()]
        return {f"{year}-{n:02d}" for n in range(first, last + 1)}
    return {f"{year}-{numbers[w.casefold()]:02d}" for w in re.findall(word, name, re.I)}


def _due_months(path: Path, chosen: set[int], order: str) -> set[str]:
    """The months of the due dates on the chosen rows."""
    headers, rows = table(path)
    column = next((h for h in _columns_with_dates(headers, rows) if _DUE_COLUMN.search(h.replace("_", " "))), "")
    return {f"{d:%Y-%m}" for r in rows if column and r["_source_row"] in chosen and (d := cell_date(r.get(column), order))}


def _column_month(header: str, months: list[str]) -> str:
    """The month a column is headed with, such as 'Jul 2026 INR' or 'August'. A running total to a month covers more than that month."""
    name = words(header)
    if not months or re.search(r"\b(?:ytd|to\s+date|cumulative|since|due)\b", name, re.I):
        return ""
    if found := record_leads.month_named(name):
        return found
    alone = re.sub(r"[^A-Za-z]+", " ", _HEADING_MARK.sub(" ", name)).split()
    if len(alone) != 1 or not (hit := re.fullmatch(_MONTH_WORD, alone[0], re.I)):
        return ""
    number_of_month = [a.casefold() for a in calendar.month_abbr].index(hit[0][:3].casefold())
    year = int(months[-1][:4]) - (number_of_month > int(months[-1][5:]))
    return f"{year}-{number_of_month:02d}"


def _check_months(item: Row, entry: Row, dated: str, filtered: bool, path: Path, order: str, months: list[str]) -> None:
    """A total over dated rows covers the reviewed months only, unless the figure says which months it is for."""
    rows, wanted = entry["row_months"], str(item.get("months") or "").strip()
    if not rows and not dated:
        _date_that_cannot_be_read(entry, path, months)
    shown = rows[0] if len(rows) == 1 else f"{rows[0]} to {rows[-1]}" if rows else ""
    period = months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}" if months else ""
    if re.fullmatch(r"to\s+date", wanted, re.I):
        if late := [m for m in rows if months and m > months[-1]]:
            raise FinDataError(f"rows are dated up to {late[-1]}, after {months[-1]}. Add \"where\": {{\"{dated}\": \"<={_last_day(months[-1])}\"}}.")
        entry["to_date"] = True
    elif wanted:
        declared = months_in(wanted)
        if not declared:
            raise FinDataError("write \"months\" as YYYY-MM, \"YYYY-MM to YYYY-MM\", or \"to date\" for a balance built up over time.")
        if not dated and (due := _due_months(path, set(entry["rows"]), order)):
            if due <= set(declared):
                entry["open_list"] = True  # A list of what falls due next is dated by its due dates.
                return
            raise FinDataError(f"the due dates chosen are in {', '.join(sorted(due))}. Narrow them with \"where\", or correct \"months\".")
        if not dated and not file_months(path) and _months_in_name(subject(path), declared[0][:4]) == set(declared):
            entry["declared"] = declared  # 'VAT purchases Apr-Jun.csv' has no dates inside, and its name says which months it is for.
            return
        # A quiet month is covered when the file has other rows for it.
        held = set(rows) if filtered else set(rows) | set(file_months(path, order)) if dated else set(source_months(path))
        if other := set(rows or held) - set(declared):
            raise FinDataError(f"rows are dated {shown or ', '.join(sorted(held))}, which includes {', '.join(sorted(other))}. "
                               f"Add \"where\": {{\"{dated or 'Date'}\": \"{declared[0]}..{_last_day(declared[-1])}\"}}, or correct \"months\".")
        if absent := set(declared) - held:
            raise FinDataError(f"{path.name} has no rows for {', '.join(sorted(absent))}. Correct \"months\", or add the missing records.")
        entry["declared"] = declared
    elif months and rows and not filtered and not entry["open_list"] and set(rows) & set(months) and (extra := set(rows) - set(months)):
        limit = f"\"{months[0]}\"" if len(months) == 1 else f"\"{months[0]}-01..{_last_day(months[-1])}\""
        raise FinDataError(f"rows in {path.name} are dated {shown}, but the question is about {period} ({', '.join(sorted(extra))} would be included). "
                           f"Add \"where\": {{\"{dated}\": {limit}}}. If you want them all, add \"months\": \"{shown}\" and name those months in the answer, "
                           "or \"months\": \"to date\" for a balance built up over time.")


def _date_that_cannot_be_read(entry: Row, path: Path, months: list[str]) -> None:
    """A Date column in an unknown form must not turn a file of several months into an undated one."""
    headers, rows = table(path)
    chosen = [r for r in rows if r["_source_row"] in set(entry["rows"])]
    for header in headers:
        if re.search(r"\bdate\b", words(header), re.I) and not _OTHER_DATE.search(header):
            held = [v for r in chosen if (v := str(r.get(header) or "").strip()) and re.search(r"\d", v)]
            if months and len(held) * 2 > len(chosen) and not any(cell_date(v, o) for v in held for o in ("dmy", "mdy")):
                raise FinDataError(f"the dates in {header} of {path.name}, such as '{held[0][:30]}', cannot be read, so the months of these rows are not known. "
                                   "Choose the rows with \"row\", or ask for the file with dates such as 2026-08-05.")


def _last_day(month: str) -> str:
    return f"{month}-{calendar.monthrange(int(month[:4]), int(month[5:]))[1]}"


def _wanted_columns(item: Row) -> list[str]:
    where = item.get("where")
    named = item.get("sum") if isinstance(item.get("sum"), list) else [item.get("sum")]
    return [str(c) for c in [*(named or []), item.get("column"), item.get("by"), *(where if isinstance(where, dict) else {})] if c]


_PICTURES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp", ".gif"})
_LETTERS = frozenset({".docx", ".eml", ".txt", ".md"})
_LINE_REF = re.compile(r"p(\d+)(?:-l(\d+))?", re.I)
_COUNTED = r"(?:days?|weeks?|months?|years?|hours?|hrs?|times|people|staff|persons?|members|kgs?|kilos?|tonnes?|tons?|litres?|liters?|units?|pcs|pieces|nos|bags|boxes|cartons|packs|shares|km|miles)\b"


def is_document(item: Row, path: Path) -> bool:
    """A PDF, a picture or a letter is quoted. Only a table is read by its columns."""
    kind = real_file(path).suffix.lower()
    return kind == ".pdf" or kind in _PICTURES or kind in _LETTERS and any(k in item for k in ("quote", "page", "line"))


@lru_cache(maxsize=256)
def _document_lines(path: str, digest: str) -> tuple[tuple[int, int, str], ...]:
    """(page, line, text) of a letter or PDF. A picture, a scan or a PDF without a reader gives nothing. Page 0 means the file has no pages."""
    kind = Path(path).suffix.lower()
    if kind == ".pdf":
        if not pdf_access.pdf_reader_status()["digital_pdf_ready"]:
            return ()
        return tuple((int(p), int(n), str(line)) for p, n, line in pdf_access.extract_digital_pdf_content(Path(path), include_tables=False)["line_rows"])
    if kind in {".txt", ".md"}:
        lines: list[str] = read_text_auto(Path(path))[0].splitlines()
    elif kind == ".eml":
        letter = email.message_from_bytes(Path(path).read_bytes(), policy=email.policy.default)
        body = letter.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        text = html.unescape(re.sub(r"<[^>]*>", " ", text)) if body and body.get_content_subtype() == "html" else text
        lines = [f"{name}: {letter[name]}" for name in ("From", "Date", "Subject") if letter[name]] + text.splitlines()
    elif kind == ".docx":
        lines = list(_letter_text(path, digest))
    else:
        return ()
    return tuple((0, n, line) for n, line in enumerate(lines, 1) if line.strip())


def _quote_pattern(quote: str) -> re.Pattern[str]:
    """The quoted words with any spacing and any kind of dash or quotation mark. '48,000' is not found inside '1,48,000'."""
    alike = {**dict.fromkeys("'\u2018\u2019", "['\u2018\u2019]"), **dict.fromkeys('"\u201c\u201d', '["\u201c\u201d]'), **dict.fromkeys("-\u2013\u2014", "[-\u2013\u2014]")}
    letters = [alike.get(c, re.escape(c)) for c in quote if not c.isspace()]
    first, last = quote.strip()[0], quote.strip()[-1]
    return re.compile((r"(?<!\d)(?<!\d[.,])" if first.isdigit() else r"(?<!\w)" if first.isalpha() else "") + r"\s*".join(letters)
                      + (r"(?!\d|[.,]\d)" if last.isdigit() else r"(?!\w)" if last.isalpha() else ""), re.I)


def _find_quote(lines: tuple[tuple[int, int, str], ...], quote: str, page: int, line: int) -> tuple[int, int] | None:
    """The page and line where the quoted words start."""
    inside = [x for x in lines if not page or x[0] in (0, page)]
    starts, text = [], ""
    for p, n, words_there in inside:
        starts.append((len(text), p, n))
        text += words_there + "\n"
    found = [next((p, n) for at, p, n in reversed(starts) if at <= m.start()) for m in _quote_pattern(quote).finditer(text)]
    # The same words can stand in several places. A line that was named has to be the one, or the start of it.
    return next((place for place in found if place[1] == line), found[0] if found and not line else None)


def _from_document(item: Row, path: Path, currency: str, order: str, year: int | None) -> Row:
    """One figure from words that the agent read in a PDF, a letter or a picture."""
    if wrong := sorted({"sum", "count", "column", "by", "where"} & set(item)):
        raise FinDataError(f"{path.name} is a document, not a table, so \"{wrong[0]}\" cannot be used. Give \"quote\" with the words you read and \"value\" with the number in them, "
                           "or turn its table into a CSV file with map_table.py first.")
    page, line = (int(item[k]) if str(item.get(k) or "").isdigit() else 0 for k in ("page", "line"))
    if ref := _LINE_REF.fullmatch(str(item.get("row") or "")):
        page, line = int(ref[1]), int(ref[2] or 0)
    elif "row" in item:
        line = int(item["row"]) if str(item["row"]).isdigit() else line
    lines = _document_lines(str(path), _sha(path))
    quote = " ".join(str(item.get("quote") or "").split())
    if not quote:
        quote = next((" ".join(text.split()) for p, n, text in lines if line and n == line and p in (0, page or 1)), "")
        if not quote:
            raise FinDataError(f"add \"quote\" with the exact words you read in {path.name}, and \"page\" if it has pages.")
    if len(quote) > 500:
        raise FinDataError("quote only the words around the figure, up to 500 characters.")
    entry: Row = {"label": item["label"], "document": str(path), "file": path.name, "quote": quote, "row_text": quote[:400], "row_count": 1, "names": [],
                  "measure": "", "taken": "quote", "missing_rows": [], "notes": []}
    if lines:
        place = _find_quote(lines, quote, page, line)
        if place is None:
            near = {t.casefold() for t in re.findall(r"\w{3,}", quote)}
            best = max(lines, key=lambda x: len(near & {t.casefold() for t in re.findall(r"\w{3,}", x[2])}))
            where = f"page {page} of " if page and lines[0][0] else f"line {line} of " if line else ""
            raise FinDataError(f"{where}{path.name} does not hold the words '{quote[:80]}'. The closest line is '{best[2].strip()[:120]}'. Copy the words as they are written.")
        page, line = place
    else:
        entry["by_eye"] = True
        entry["notes"].append(f"{path.name} holds no text that a program can check, so this was read by eye. Look at it once more before you rely on the number.")
    entry.update(rows=[line] if line else [], place=", ".join(filter(None, (f"page {page}" if page else "", f"line {line}" if line else ""))))
    return {**entry, **_quoted_value(item, quote, path.name, currency, order, year)}


def _quoted_value(item: Row, quote: str, source: str, currency: str, order: str, year: int | None) -> Row:
    """The number or date that the quoted words give, and what kind of number it is."""
    stated = str(item.get("value") if item.get("value") is not None else "").strip()
    if item.get("kind") == "date":
        days = {d for _, _, d in dates_in(quote, year=year, order=order)}
        if not days:
            written = [m[0] for m in _NUMERIC_DATE.finditer(quote)]
            way = order or date_order(written)
            ways = [way] if way else ["dmy", "mdy"] if stated else []
            days = {d for text in written for w in ways if (d := cell_date(text, w))}
        said = {d for _, _, d in dates_in(stated, year=year, order=order)} or ({d} if (d := cell_date(stated, order)) else set())
        if not stated and len(days) == 1 or len(said) == 1 and said <= days:
            return {"value": next(iter(said or days)), "kind": "date"}
        raise FinDataError(f"the quoted words give {', '.join(str(d) for d in sorted(days)) or 'no date'}. Add \"value\" with the date written there.")
    found = [(m, v) for m in re.finditer(r"(?<![\d.,])(?<!\w-)\d[\d,]*(?:\.\d+)?", quote) if (v := number(m[0].rstrip(","))) is not None]
    wanted = number(stated) if stated else None
    if wanted is None and (stated or len({v for _, v in found}) != 1):
        raise FinDataError("add \"value\" with the number that the quoted words give.")
    here = [m for m, v in found if v == (abs(wanted) if wanted is not None else v)]
    if not here:
        raise FinDataError(f"the quoted words '{quote[:80]}' do not give {stated}.")
    m = here[0]
    value = wanted if wanted is not None else number(m[0].rstrip(","))
    before, after = quote[max(0, m.start() - 8):m.start()], quote[m.end():]
    mark = re.search(rf"(?:{_CELL_MARK.pattern})\.?\s*$", before, re.I) or re.match(rf"\s*(?:{_CELL_MARK.pattern})", after[:8], re.I)
    if mark and (codes := _codes(_CELL_MARK.search(mark[0]))) and (currency == UNSTATED or currency not in codes):  # type: ignore[arg-type]
        raise FinDataError(f"{source} gives {m[0]} in {_code_name(codes)}, not {'an unstated currency' if currency == UNSTATED else currency}.")
    kind = str(item.get("kind") or ("percent" if re.match(r"\s*(?:%|per\s?cent)", after, re.I) else "amount" if mark or re.search(r",\d|\.\d\d$", m[0])
                                    else "count" if re.match(rf"\s*[-(]?\s*{_COUNTED}", after, re.I) else ""))
    if not kind:
        raise FinDataError(f"say what {m[0]} is: add \"kind\": \"amount\" for money, \"count\" or \"percent\".")
    scale, stated_unit = heading_unit(re.split(r"[^\w\s]", after)[0][:12]) if kind == "amount" else "", str(item.get("unit") or "")
    exact = Fraction(value)  # type: ignore[arg-type]
    if scale and not stated_unit:
        raise FinDataError(f"the quoted words give {m[0]} {after.split()[0]}. Add \"unit\": \"{scale}\" so that it is converted.")
    if stated_unit and stated_unit.casefold() != "whole":
        exact *= Fraction(unit_factor(stated_unit, "" if currency == UNSTATED else currency))
    return {"value": exact, "kind": kind}


def _from_file(item: Row, root: Path, order: str, months: list[str], currency: str = UNSTATED, named: Path | None = None) -> list[Row]:
    # A rule such as 'Day 20 of the following month' gives the date for the month the figure names, or else for the reviewed month.
    month = next(reversed(months_in(str(item.get("months") or "")) or months), "")
    path = _find(str(item["from"]), root, str(item.get("sheet") or ""))
    if is_document(item, path):
        return [_from_document(item, path, currency, order, int(month[:4]) if month else None)]
    item = _counted(item)
    headers, rows = table(path)
    where = item.get("where")
    if isinstance(where, dict) and "row" in where and "row" not in item and not any(_plain(h) == "row" for h in headers):
        # "row" chooses a row by its number. Written inside "where" it can only mean the same.
        item = {**item, "row": where["row"], "where": {k: v for k, v in where.items() if k != "row"}}
    others = [n for n in sheet_names(path)[1:] if table(path.with_name(f"{path.name}#{n}"))[1]] if not split_sheet(path)[1] else []
    if others and any(str(c) not in headers and not any(_plain(h) == _plain(str(c)) for h in headers) for c in _wanted_columns(item)):
        fits = [n for n in others if all(any(_plain(h) == _plain(c) for h in table(path.with_name(f"{path.name}#{n}"))[0]) for c in _wanted_columns(item))]
        raise FinDataError(f"{path.name} has more than one sheet and the first, '{sheet_names(path)[0]}', does not have these columns. "
                           + (f"Add \"sheet\" with one of: {', '.join(fits)}. " if fits else f"No sheet has all of them. The others are: {', '.join(others)}. ")
                           + f"The first sheet has: {', '.join(headers)}.")
    dated, proven = file_dates(path, str(item.get("date_order") or order or ""))
    if not proven:
        proven = date_order([v for p in tables_in(path.parent) for v in _all_date_text(p)])
    lines = file_totals(path)
    keep = {int(n) for n in (item.get("keep_rows") or []) if str(n).isdigit()} if isinstance(item.get("keep_rows") or [], list) else set()
    totals = [r for r in rows if r["_source_row"] in lines.left_out and r["_source_row"] not in keep]
    left_out = {r["_source_row"] for r in totals}
    usable = tuple(r for r in rows if r["_source_row"] not in left_out)
    chosen = _select(item, headers, rows if "row" in item else usable, proven, path.name)
    notes = []
    if others and not item.get("sheet") and "#" not in str(item["from"]):
        notes.append(f"Read from the first sheet, '{sheet_names(path)[0]}'. {path.name} also has {', '.join(others[:12])}. Add \"sheet\" to choose.")
    if totals and "row" not in item:
        notes.append(f"Left out total line in row {', '.join(str(r['_source_row']) for r in totals)}.")
    if "sum" in item or "count" in item:
        doubtful = [r for r in chosen if r["_source_row"] in lines.unsure and r["_source_row"] not in keep] if "row" not in item else []
        if doubtful:
            line = doubtful[0]["_source_row"]
            label = lines.unsure[line]
            where = next((h for h in headers if str(doubtful[0].get(h) or "").strip() == label), headers[0])
            raise FinDataError(f"row {line} of {path.name}, '{label[:40]}', is labelled as a total but does not equal the rows above. Leave it out with "
                               f"\"where\": {{\"{where}\": \"!={label[:40]}\"}}, or add \"keep_rows\": [{line}] if it is an ordinary entry.")
        if same := [r["_source_row"] for r in chosen if r["_source_row"] in lines.possible and r["_source_row"] not in keep]:
            notes.append(f"Row {', '.join(map(str, same[:4]))} equals the rows above it added up. Check that it is an entry and not a total.")
    if dated and not proven and "row" not in item and ("sum" in item or "count" in item) and months and not _order_that_fits(
            [str(r.get(dated) or "").strip() for r in chosen], months):
        raise FinDataError(f"{path.name} does not show whether {dated} is day-first. Add \"date_order\": \"dmy\" or \"mdy\" after checking.")

    date_columns = _columns_with_dates(headers, rows)
    by_date = "row" in item or any(_column(c, headers, path.name) in date_columns for c in (item.get("where") or {}))
    filtered = "row" in item or any(_column(c, headers, path.name) == dated for c in (item.get("where") or {}))
    due_columns = [h for h in date_columns if _DUE_COLUMN.search(h.replace("_", " "))]
    open_list = any(_OPEN_LIST.search(h.replace("_", " ")) for h in headers) or bool(_OPEN_FILE.search(subject(path).replace("_", " ")))
    name_column = _name_column(headers, rows)
    chosen_by = " ".join(f"{k} {v}" for k, v in (item.get("where") or {}).items())
    money = str(item.get("kind") or "amount") == "amount"

    def made(label: str, group: list[Row], **extra: Any) -> Row:
        exact = [d for r in group if dated and (d := cell_date(r.get(dated), proven))]
        days = sorted({f"{d:%Y-%m}" for d in exact})
        due = sorted({d.isoformat() for r in group for h in due_columns if (d := cell_date(r.get(h), proven))})
        return {"label": label, "path": str(path), "file": path.name, "rows": [r["_source_row"] for r in group][:400 if is_books(headers) else 40],
                "row_count": len(group), "names": list(dict.fromkeys(str(r.get(name_column) or "").strip() for r in group))[:4] if name_column else [],
                "row_text": " ".join(str(r.get(h) or "") for r in group[:3] for h in headers)[:400], "chosen_by": chosen_by, "dated": bool(dated),
                "by_date": by_date, "row_months": days, "open_list": open_list, "due_days": due[:31],
                "opens_month": bool(exact) and max(exact).day == 1, "books": is_books(headers),
                "notes": list(notes), **extra}

    groups: dict[str, list[Row]] = {str(item["label"]): chosen}
    if "by" in item:
        column = _column(item["by"], headers, path.name)
        groups = {}
        for r in chosen:
            groups.setdefault(f"{item['label']} / {str(r.get(column) or '').strip() or '(blank)'}", []).append(r)
        # A code such as D-12 means little to the owner when the same row holds a name.
        if name_column and name_column != column:
            named_as = {key: {str(r.get(name_column) or "").strip() for r in rows_of} for key, rows_of in groups.items()}
            names = [next(iter(v)) for v in named_as.values() if len(v) == 1 and "" not in v]
            if len(names) == len(groups) == len(set(names)):
                groups = {f"{item['label']} / {name}": rows_of for name, rows_of in zip(names, groups.values())}
        if len(groups) > 60:
            raise FinDataError(f"{column} has {len(groups)} different values. Narrow it with \"where\".")
    result = []
    for label, group in groups.items():
        if "sum" in item:
            wanted = item["sum"] if isinstance(item["sum"], list) else [item["sum"]]
            columns = [_column(name, headers, path.name) for name in wanted]
            if not group or not any(number(r.get(c)) is not None for r in group for c in columns):
                raise FinDataError(f"{', '.join(columns)} in {path.name} holds no numbers for the chosen rows.")
            value = sum((Fraction(v) for r in group for c in columns if (v := number(r.get(c))) is not None), Fraction(0))
            missing = sorted({n for c in columns for n in _blank_gap(c, headers, group)})
            seen = Counter(tuple(str(r.get(h)) for h in headers) for r in group)
            repeats = [r["_source_row"] for r in group if seen[tuple(str(r.get(h)) for h in headers)] > 1]
            entry = made(label, group, value=value, kind="amount", missing_rows=missing, measure=" + ".join(columns), taken="sum")
            _check_months(item, entry, dated, filtered, path, proven, months)
            if money:
                _check_currency(entry, group, columns, headers, currency, named, root)
            if repeats:
                entry["notes"].append(f"Rows {', '.join(map(str, repeats[:10]))} are identical. Check for a double entry.")
        elif "count" in item:
            held = {f"{d:%Y-%m}" for r in group if dated and (d := cell_date(r.get(dated), proven))}
            if str(item["count"]) == "rows":
                size = len(group)
            elif str(item["count"]) == "months" and "months" not in headers:
                size = len(held or source_months(path))
                if not size:
                    raise FinDataError(f"{path.name} does not show which months it covers.")
            else:
                column = _column(item["count"], headers, path.name)
                size = len({text for r in group if (text := str(r.get(column) or "").strip())})
            entry = made(label, group, value=Fraction(size), kind="count", missing_rows=[], measure=str(item["count"]), taken="count")
            if str(item["count"]) != "months":
                _check_months(item, entry, dated, filtered, path, proven, months)
        else:
            cell = _cell(item, group, headers, path.name, proven, month, rows)
            column = _column(item["column"], headers, path.name) if "column" in item else ""
            note = cell.pop("note", "")
            if note:
                cell["rule_month"] = month
            entry = made(label, group, missing_rows=[], measure=column, taken="cell", **cell)
            entry["notes"] += [note] if note else []
            if money and entry["kind"] == "amount" and column:
                _check_currency(entry, group, [column], headers, currency, named, root)
            elif money and entry["kind"] == "amount" and (mark := re.search(
                    rf"({_CELL_MARK.pattern})\.?\s*{re.escape(str(item['value']))}(?![\d,.]*\d)", " ".join(str(group[0].get(h) or "") for h in headers), re.I)):
                codes = _codes(_CELL_MARK.search(mark[0]))  # type: ignore[arg-type]
                if currency not in codes:
                    raise FinDataError(f"{path.name} gives {item['value']} in {_code_name(codes)}, not {currency}.")
        if entry["taken"] in ("sum", "cell") and entry["kind"] == "amount" and not entry.get("declared"):
            headed = {_column_month(h, months) for h in entry["measure"].split(" + ")}
            if "" not in headed:
                entry.update(declared=sorted(headed), by_column=True)
        if money and entry["kind"] == "amount" and entry["taken"] in ("sum", "cell") and entry["measure"]:
            _convert_unit(item, entry, currency)
        if item.get("_inferred") and entry["kind"] == "amount":
            entry["kind"] = "count"
        if "by" in item:
            entry["split"] = str(item["label"])
        result.append(entry)
    if "by" in item:
        result.sort(key=lambda e: -abs(e["value"]) if isinstance(e["value"], Fraction) else 0)
    return result


_QUANTITY = re.compile(r"\b(?:qty|quantity|quantities|(?:units|packs|pieces|boxes|bags|items|pairs)\s+(?:sold|made|bought|received|issued|ordered|shipped|billed|returned|used))\b", re.I)
_MEASURED = re.compile(r"\b(?:hours?|hrs?|days?|kgs?|kilograms?|kilos?|grams?|gms|litres?|liters?|ltrs?|units|pcs|pieces|nos|tonnes?|tons?|quintals?|km|kilometres?|miles|sq\s?ft|kwh|headcount)\b", re.I)
_MONEY_WORDS = re.compile(
    r"\b(?:amount|amt|value|price|rate|cost|costs|pay|paid(?!\s+days\b)|wages?|fees?|charges?|sales|revenue|balance|total\s+due|turnover|per|minor|currency|allowance|bonus|salary|tax|mrp|profit|margin)\b|/", re.I)


def is_quantity(heading: str) -> bool:
    """'Qty', 'Hours' and 'Kg made' count things. '31-60 days' in a list of old bills, 'Rate per kg' and 'Sales 5 kg' are money."""
    name = words(heading)
    if _HEADING_MARK.search(heading.replace("_", " ")) or _MONEY_WORDS.search(name):
        return False
    return bool(_QUANTITY.search(name) or _MEASURED.search(name) and not re.search(r"\d", name))


def _counted(item: Row) -> Row:
    """A figure from a column of quantities is a count, unless the request says what it is."""
    columns = item["sum"] if isinstance(item.get("sum"), list) else [item.get("sum") or item.get("column")]
    if item.get("kind") or item.get("unit") or not columns or not all(c and is_quantity(str(c)) for c in columns):
        return item
    return {**item, "kind": "count", "_inferred": True}


def _convert_unit(item: Row, entry: Row, currency: str) -> None:
    """Turn cents, thousands or lakhs into whole currency units. Refuse such a column until the request names its unit."""
    headings = {heading_unit(h) for h in entry["measure"].split(" + ")}
    stated = str(item.get("unit") or "").strip()
    if len(headings) > 1:
        raise FinDataError(f"{entry['measure']} mixes amounts in different units. Give each column its own figure.")
    heading = headings.pop()
    if not heading and (titled := title_unit(layout(Path(entry["path"])).titles)):
        if stated.casefold() == "whole":
            return
        if not stated:
            raise FinDataError(f"the title of {entry['file']} says its amounts are in {titled}. Add \"unit\": \"{titled}\", or \"unit\": \"whole\" if {entry['measure']} is not.")
        heading = titled
    if not stated:
        if heading:
            raise FinDataError(f"{entry['measure']} in {entry['file']} is in {heading}. Add \"unit\": \"{heading}\" so that it is converted.")
        return
    factor = unit_factor(stated, "" if currency == UNSTATED else currency)
    if heading and factor != unit_factor(heading, "" if currency == UNSTATED else currency):
        raise FinDataError(f"{entry['measure']} in {entry['file']} is in {heading}, not {stated}.")
    entry["value"] *= Fraction(factor)
    entry["notes"].append(f"Converted from {stated}.")


def _cell(item: Row, group: list[Row], headers: tuple[str, ...], source: str, order: str, month: str = "", rows: tuple[Row, ...] = ()) -> Row:
    if len(group) != 1:
        raise FinDataError(f"{len(group)} rows in {source} match. Add \"sum\", or narrow \"where\" to one row.")
    row = group[0]
    stated = number(item.get("value")) if "value" in item else None
    if "column" in item:
        cell = row.get(_column(item["column"], headers, source))
        raw = str(cell if cell is not None else "").strip()
        if (value := number(raw)) is not None:
            return {"value": Fraction(value), "kind": "amount"}
        if day := cell_date(raw, order):
            return {"value": day, "kind": "date"}
        if re.fullmatch(r".*\d.*?\s*(?:dr|cr)\.?", raw, re.I) and (read := record_leads.statement(headers, rows, {})) and read.balance == _column(item["column"], headers, source):
            held = next((e.balance for part in read.accounts for e in part if e.row == row["_source_row"]), None)
            if held is not None and read.sure:
                return {"value": Fraction(held), "bank": True, "kind": "amount", "note": f"'{raw}' read as {'overdrawn' if held < 0 else 'money held'}, from how the balance moves."}
        if stated is None and (rule := RULE_DAY.search(raw)):
            if month and (day := rule_date(rule, month)):
                late_march = f" For tax deducted in March the recorded rule is {due_dates(month, 'IN')['due_dates'][0]['say']}. Check which applies." if (
                    month.endswith("-03") and re.search(r"\btds\b", " ".join(str(v) for v in row.values()), re.I)) else ""
                return {"value": day, "kind": "date", "note": f"Worked out from '{raw[:80]}' for {month}.{late_march}"}
            raise FinDataError(f"'{raw[:80]}' in {source} gives no valid date for {month or 'this period'}.")
        if not raw:
            raise FinDataError(f"{item['column']} is blank in row {row['_source_row']} of {source}. Say the figure is missing.")
        if _NUMERIC_DATE.fullmatch(raw):
            raise FinDataError(f"'{raw}' may be day-first or month-first. Add \"date_order\": \"dmy\" or \"mdy\" after checking.")
    else:
        raw = " ".join(str(row.get(h) or "") for h in headers)
    if stated is None and not item.get("column") and (amounts := amount_columns(headers, [row])):
        raise FinDataError(f"Say which column of {source} to read: add \"column\", such as \"{amounts[0]}\". Row {row['_source_row']} has a number there.")
    side = re.fullmatch(r"\W*(\d[\d,]*(?:\.\d+)?)\s*(dr|cr|debit|credit)\.?", raw, re.I)
    if stated is None and side:
        raise FinDataError(f"'{raw}' in row {row['_source_row']} of {source} says which side the balance is on. A bank writes Dr for an overdrawn account, "
                           f"but a company's own books write Dr for money it holds. Add \"value\": \"-{side[1]}\" if the money is owed, or \"value\": \"{side[1]}\" if it is held.")
    if stated is None:
        raise FinDataError(f"Row {row['_source_row']} of {source} holds words, not a number"
                           + (". Add \"value\" with the number written there." if re.search(r"\d", raw) else
                              f": '{raw[:60]}'. Remove this figure and write the words in the answer. Names need no figure."))

    def written(text: str) -> set[Decimal | None]:
        return {number(t) for t in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", text)}

    if stated not in written(raw) and not (side and -stated in written(raw)):
        there = [r["_source_row"] for r in rows if stated in written(" ".join(str(r.get(h) or "") for h in headers))]
        raise FinDataError(f"Row {row['_source_row']} of {source} does not contain {item['value']}."
                           + (f" It is in row {', '.join(map(str, there[:4]))}." if there else ""))
    note = {"note": f"'{raw}' taken as {'owed' if stated < 0 else 'held'}. Check that this is what {side[2]} means in {source}."} if side else {}
    return {"value": Fraction(stated), "kind": "amount", **note}


def _name_column(headers: tuple[str, ...], rows: tuple[Row, ...]) -> str:
    """The column that names the person or company on each row."""
    for header in headers:
        if _NAME_COLUMN.fullmatch(header):
            filled = [str(r.get(header) or "").strip() for r in rows if str(r.get(header) or "").strip()]
            if filled and sum(1 for v in filled if re.search(r"[A-Za-z]{3}", v) and not re.search(r"\d", v)) * 2 > len(filled):
                return header
    return ""


_PERCENT = re.compile(r"\s*(-?\d+(?:\.\d+)?)\s*(?:%|per\s?cent)\s*", re.I)


def _rates_in(tree: ast.Expression) -> dict[Fraction, set[Fraction]]:
    """Percentages written into the arithmetic, with the numbers that write them: 5/105 takes 5% out of an amount that includes it, and 5/100 is 5%."""
    over: set[Fraction] = set()
    under: set[Fraction] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
            for side, held in ((node.left, over), (node.right, under if isinstance(node.op, ast.Div) else over)):
                if isinstance(side, ast.Constant) and isinstance(side.value, (int, float)):
                    held.add(Fraction(str(side.value)))
    rates = {n: {n, 100 + n} for n in over if 0 < n < 100 and 100 + n in under}
    rates |= {n: {n} for n in over if 0 < n < 100 and 100 in under and n not in _CALENDAR_NUMBERS and n not in rates}
    return rates | {n - 100: {n} for n in under if 100 < n < 200 and 100 in over and n - 100 not in rates}


def _rate_notes(rates: dict[Fraction, set[Fraction]], known: frozenset[Fraction], done: dict[str, Row]) -> list[str]:
    said = known | {Fraction(f["exact"]) for f in done.values() if f["kind"] == "percent"}
    return [f"The {_number_text(round_fraction(n, 4).normalize())}% written into the arithmetic has no source here. Check it against the bill or the tax rule."
            for n in sorted(rates) if n not in said]


def _outcome_kind(tree: ast.AST, money: dict[str, bool]) -> str:
    """Money divided by money, or a count of anything, is a plain number and never gets a currency."""
    def degree(node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return degree(node.body)
        if isinstance(node, ast.Name):
            return int(money.get(node.id, True))
        if isinstance(node, ast.UnaryOp):
            return degree(node.operand)
        if isinstance(node, ast.BinOp):
            left, right = degree(node.left), degree(node.right)
            return left + right if isinstance(node.op, ast.Mult) else left - right if isinstance(node.op, ast.Div) else max(left, right)
        return 0

    return "amount" if degree(tree) > 0 else "count"


def _percent_degree(node: ast.AST, percents: dict[str, bool]) -> int:
    """1 when the result is already per hundred, 0 when it is a plain ratio or amount."""
    if isinstance(node, ast.Expression):
        return _percent_degree(node.body, percents)
    if isinstance(node, ast.Name):
        return int(percents.get(node.id, False))
    if isinstance(node, ast.Constant):
        return int(node.value == 100)
    if isinstance(node, ast.UnaryOp):
        return _percent_degree(node.operand, percents)
    if isinstance(node, ast.BinOp):
        left, right = _percent_degree(node.left, percents), _percent_degree(node.right, percents)
        if isinstance(node.op, ast.Mult):
            return left + right
        if isinstance(node.op, ast.Div):
            return left - right
        if left != right:
            raise FinDataError("this adds or subtracts a percentage and a plain number. Divide the percentage by 100, or multiply the ratio by 100.")
        return left
    return 0


def _ratio(tree: ast.Expression, names: dict[str, str]) -> tuple[list[str], list[str]]:
    """Figures above and below the line when the arithmetic is one share, such as {Net pay} / {Gross pay}."""
    node = tree.body
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult) and (
            isinstance(node.left, ast.Constant) or isinstance(node.right, ast.Constant)):
        node = node.right if isinstance(node.left, ast.Constant) else node.left
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
        return [], []
    above, below = ([names[n.id] for n in ast.walk(side) if isinstance(n, ast.Name)] for side in (node.left, node.right))
    return above, below


def _difference(tree: ast.Expression, names: dict[str, str]) -> tuple[list[str], list[str]]:
    """Figures before and after the minus sign when the result is a change, or a change as a share."""
    node = tree.body
    while isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Mult)):
        node = node.left
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Sub):
        return [], []

    def inside(side: ast.AST) -> list[str]:
        return [names[n.id] for n in ast.walk(side) if isinstance(n, ast.Name)]

    return inside(node.left), inside(node.right)


def _arithmetic(node: ast.AST, names: dict[str, Fraction], known: frozenset[Fraction] = frozenset()) -> Fraction:
    if isinstance(node, ast.Expression):
        return _arithmetic(node.body, names, known)
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        value = Fraction(str(node.value))
        if value not in _CALENDAR_NUMBERS and value not in known:
            raise FinDataError(f"The number {node.value} in the arithmetic has no source. Give it its own figure with "
                               "\"from\" and a row, or \"assume\" and \"why\".")
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _arithmetic(node.operand, names, known)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and isinstance(node.left, ast.Constant) and node.left.value == 0:
        return -_arithmetic(node.right, names, known)  # '0 - {Loss}' only turns the sign.
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left, right = _arithmetic(node.left, names, known), _arithmetic(node.right, names, known)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            for side, value in ((node.left, left), (node.right, right)):
                # '100 + growth' and '1 - share' turn a rate into a multiplier.
                if value not in (1, 100) and not any(isinstance(n, ast.Name) for n in ast.walk(side)):
                    raise FinDataError("Add or subtract figures only. Give the plain number its own figure with a source.")
            return left + right if isinstance(node.op, ast.Add) else left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if not right:
            raise FinDataError("The arithmetic divides by zero.")
        return left / right
    raise FinDataError("Use only {figure names}, + - * / and brackets in \"calc\".")


def _rounded(value: Fraction, kind: str, item: Row, currency: str) -> Decimal:
    if "decimals" in item:
        return round_fraction(value, max(0, min(4, int(item["decimals"]))))
    if kind == "amount":
        return quantize_money(value, "" if currency == UNSTATED else currency)
    if value.denominator == 1:
        return Decimal(value.numerator)
    return round_fraction(value, 1 if kind == "percent" else 2)


def _about(value: Decimal) -> Decimal:
    """An estimate to four figures and never to cents: 402,418.65 is about 402,400. Below 100 the cents still matter."""
    if abs(value) < 100:
        return value
    step = Decimal(10) ** max(0, value.adjusted() - 3)
    return Decimal(round_fraction(Fraction(value) / Fraction(step), 0)) * step


def _number_text(value: Decimal, currency: str = "") -> str:
    whole, _, fraction = format(abs(value), "f").partition(".")
    fraction = fraction if fraction.strip("0") else ""
    if currency == "INR" and len(whole) > 3:
        head = whole[:-3]
        head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = f"{head},{whole[-3:]}"
    elif currency:
        whole = f"{int(whole):,}"
    return whole + ("." + fraction if fraction else "")


_BALANCE = re.compile(r"balance|closing|outstanding|\bowe[ds]?\b|\bowing\b|receivable|payable|\bdues?\b|credit", re.I)
_CASH = re.compile(r"\bbank|\bcash", re.I)
_PROFIT = re.compile(r"\b(?:profit|surplus|net income|net result|earnings)\b", re.I)
_LOSS = re.compile(r"\b(?:loss(?!\s+of)|deficit)\b", re.I)
_INCOME = re.compile(r"revenue|sales|income|turnover|earned|billed", re.I)
_COSTS = re.compile(r"cost|expens|purchase|spend|spent|outgo|overhead|bills", re.I)
# How a negative figure reads, and the words that already say so.
_READS = {"credit": ("{} in credit", r"\bcredit(?:\s+balance)?(?:\s+(?:of|is|was|by|for))?\s*:?\s*$", r"\s*(?:in\s+)?credit\b"),
          "loss": ("a loss of {}", r"\b(?:loss|deficit|profit|surplus)(?:\s+(?:of|is|was|came\s+to|for\s+\w+\s+(?:is|was)))?\s*:?\s*$", r"\s*(?:net\s+)?(?:loss|deficit|profit|surplus)\b"),
          "overdrawn": ("{} overdrawn", r"\b(?:overdrawn|overdraft)(?:\s+(?:by|of|is|was))?\s*:?\s*$", r"\s*overdrawn\b")}


def _result_sign(entry: Row, value: Fraction) -> int:
    """1 for a profit, -1 for a loss, 0 for any other figure."""
    minus: tuple[list[str], list[str]] = entry.get("minus") or ([], [])
    before, after = " ".join(minus[0]), " ".join(minus[1])
    way = (value > 0) - (value < 0)
    if _PROFIT.search(entry["label"]) or _INCOME.search(before) and _COSTS.search(after):
        return way
    # A negative amount on the books' own 'Net profit' line is a loss, whatever the figure is called.
    line = entry.get("taken") == "cell" and _PROFIT.search(str(entry.get("row_text") or ""))
    return -1 if way and _LOSS.search(entry["label"]) or way < 0 and line else 0


def _reads(entry: Row, value: Fraction) -> str:
    text = f"{entry['label']} {entry.get('measure', '')}".replace("_", " ")
    if value >= 0:
        return ""
    if entry["result_sign"]:
        return "loss"
    if entry.get("calc"):
        return ""
    if entry.get("bank") or _CASH.search(f"{text} {entry.get('file', '')}".replace("_", " ")):
        return "overdrawn" if entry.get("bank") or _BALANCE.search(text) else ""
    return "credit" if _BALANCE.search(text) else ""


def plain(entry: Row, currency: str) -> str:
    """The size of an amount without its sign."""
    symbol = {"INR": "₹", UNSTATED: ""}.get(currency, currency + " ")
    return f"{symbol}{_number_text(Decimal(entry['result']), currency)}"


def shown(entry: Row, currency: str) -> str:
    """Write a figure the way an owner reads it."""
    if entry["kind"] == "date":
        day = date.fromisoformat(entry["result"])
        return f"{day.day} {calendar.month_name[day.month]} {day.year}"
    value = Decimal(entry["result"])
    sign = "-" if value < 0 else ""
    if entry["kind"] != "amount":
        return sign + _number_text(value) + ("%" if entry["kind"] == "percent" else "")
    return _READS[entry["reads"]][0].format(plain(entry, currency)) if entry.get("reads") else sign + plain(entry, currency)


def working(entry: Row, by_label: dict[str, Row], currency: str) -> str:
    """Say where a figure came from, so a wrong row, column or division can be seen."""
    if entry.get("calc"):
        text = str(entry["calc"])
        inputs = "; ".join(f"{name} = {shown(by_label[name], currency)}" for name in entry["uses"] if name in by_label)
        return f"{text}, where {inputs}"
    if entry.get("document"):
        place = f", {entry['place']}" if entry.get("place") else ""
        return f"{entry['file']}{place}: '{entry['quote']}'{' (read by eye)' if entry.get('by_eye') else ''}"
    if not entry.get("path"):
        return "your assumption" if entry.get("assumed") else "the owner's question" if entry.get("from_owner") else "recorded due-date rule"
    rows = entry["rows"]
    place = f"row {rows[0]}" if entry["row_count"] == 1 else f"{entry['row_count']} rows ({rows[0]} to {rows[-1]}{' and more' if entry['row_count'] > len(rows) else ''})"
    taken = {"sum": f"sum of {entry['measure']}", "count": f"count of {entry['measure']}"}.get(entry["taken"], entry["measure"] or "number in the text")
    who = f", {', '.join(entry['names'][:3])}{' and others' if len(entry['names']) > 3 else ''}" if entry["names"] and entry["row_count"] <= 3 else ""
    return f"{entry['file']}, {place}{who}: {taken}"


def render(template: str, by_label: dict[str, Row], currency: str) -> tuple[str, list[str], list[tuple[int, int, str]]]:
    """Put checked values in place of {names}. Returns the text, unknown names and where each figure was placed."""
    names = {k.casefold(): k for k in by_label}
    # The name of a split lists every row that is not zero, largest first.
    split: dict[str, list[str]] = {}
    for label, f in by_label.items():
        if f.get("split") and (f["kind"] == "date" or Decimal(f["result"])):
            split.setdefault(f["split"].casefold(), []).append(label)
    template = re.sub(r"(?m)^\s*#{1,6}\s+", "", re.sub(r"\*\*([^*\n]+)\*\*", r"\1", template)).strip()
    text, position = "", 0
    unknown: list[str] = []
    placed: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\{([^{}\n]+)\}", template):
        text += template[position:m.start()]
        position = m.end()
        key = names.get(m[1].strip().casefold())
        if key is None and (rows := split.get(m[1].strip().casefold())):
            line = template[template.rfind("\n", 0, m.start()) + 1:m.start()]
            alone = not line.strip(" -\u2022") and re.match(r"[ .]*(?:\n|$)", template[m.end():])
            for index, label in enumerate(rows):
                text += ("" if not index else "\n" + line if alone else " and " if index == len(rows) - 1 else ", ")
                text += label.partition(" / ")[2] + (": " if alone else " ")
                value = shown(by_label[label], currency)
                placed.append((len(text), len(text) + len(value), label))
                text += value
            continue
        value = "[figure missing]" if key is None else shown(by_label[key], currency)
        if key is None:
            unknown.append(m[1])
        else:
            if by_label[key].get("result_sign"):  # 'a profit or loss of X' leaves the owner guessing.
                text = re.sub(r"\bprofit\s+or\s+loss(?=(?:\s+of)?\s*$)", "loss" if by_label[key]["result_sign"] < 0 else "profit", text, flags=re.I)
            words = _READS.get(by_label[key].get("reads") or "")
            if words and (re.search(words[1], text, re.I) or re.match(words[2], template[m.end():], re.I)):
                value = plain(by_label[key], currency)
            placed.append((len(text), len(text) + len(value), key))
        text += value
    text += template[position:] + "\n"
    if currency == UNSTATED and not re.search(r"\bcurrency\b", text, re.I) and any(f["kind"] == "amount" for f in by_label.values()):
        text += "The records do not state a currency, so amounts are shown as plain numbers.\n"
    return text, unknown, placed


@_one_look()
def calculate(items: list[Row], root: Path, *, currency: str, period: str, question: str = "",
              order: str = "", currency_from: str = "", rules: str = "", country: str = "") -> tuple[list[Row], list[Row]]:
    """Return every figure that can be calculated and every problem, each with the change that fixes it.

    "rules" holds the owner's saved rules, so a number in one of them can be used like a number in the question.
    """
    spoken = f"{question}\n{rules}"
    done: dict[str, Row] = {}
    problems: list[Row] = []
    waiting: list[Row] = []
    months = months_in(period)
    named: Path | None = None
    if currency_from and currency != UNSTATED:
        try:
            named = _named_currency(currency_from, root, currency)
        except (FinDataError, OSError, ValueError, KeyError, TypeError) as exc:
            problems.append({"kind": "figure_not_supported", "detail": str(exc)})

    def problem(label: str, text: str, kind: str = "figure_not_supported") -> None:
        problems.append({"kind": kind, "detail": f"Figure '{label}': {text}"})

    def keep(item: Row, entry: Row) -> None:
        kind = str(item.get("kind") or entry["kind"])
        if (kind == "date") != isinstance(entry["value"], date) or kind not in KINDS:
            return problem(entry["label"], "Set \"kind\" to amount, count or percent. Dates come from a date column.")
        if entry["label"].casefold() in {k.casefold() for k in done}:
            return problem(entry["label"], "this name is used twice. Give each figure its own name.")
        value = entry.pop("value")
        entry.update(kind=kind, result=value.isoformat() if kind == "date" else str(_rounded(value, kind, item, currency)))
        if kind == "amount" and entry.get("assumed") and entry.get("calc") and "decimals" not in item and (rounded := _about(Decimal(entry["result"]))) != Decimal(entry["result"]):
            entry["rounded"] = entry["result"]
            entry["result"] = format(rounded, "f")
        if kind in ("percent", "count") and value and not Decimal(entry["result"]):
            more = next((n for n in range(1, 5) if round_fraction(value, n)), 0)
            return problem(entry["label"], "is not zero but would be shown as 0" + ("%" if kind == "percent" else "") + ". "
                           + (f"Add \"decimals\": {more}." if more else "Say it is close to zero instead of giving a number."), "rounds_to_zero")
        if kind == "amount":
            entry["result_sign"] = _result_sign(entry, value)
            turned = re.fullmatch(r"\s*0\s*-\s*\{([^{}]+)\}\s*|\s*-\s*\{([^{}]+)\}\s*", str(item.get("calc") or ""))
            if turned and (source := next((d for d in done.values() if d["label"].casefold() == (turned[1] or turned[2]).strip().casefold()), None)) and source.get("result_sign"):
                entry["result_sign"] = source["result_sign"]  # Turning the sign round does not turn a loss into a profit.
            entry["reads"] = _reads(entry, value)
        if kind != "date":
            entry["exact"] = f"{value.numerator}/{value.denominator}"
        if item.get("value") is not None and "by" not in item:
            stated = number(item["value"]) if kind != "date" else None
            places = max(0, -int(stated.as_tuple().exponent)) if stated is not None else 0
            if kind != "date" and (stated is None or round_fraction(value, places) != stated):
                return problem(entry["label"], f"you gave {item['value']}, but the records give {shown(entry, currency)}. "
                               "Use the calculated figure, or correct the file, rows or arithmetic.", "wrong_figure")
        if missing := entry.get("missing_rows"):
            entry["gap"] = str(item.get("gap") or "").strip()
            if not entry["gap"]:
                problem(entry["label"], f"{len(missing)} row(s) in {entry['file']} have no usable amount (row "
                        f"{', '.join(map(str, missing[:8]))}). Add \"gap\" with the plain words that tell the owner, "
                        "and use the same words in the answer.", "undisclosed_gap")
        done[entry["label"]] = entry

    for item in items:
        label = str(item.get("label") or "").strip() if isinstance(item, dict) else ""
        if not label or re.search(r"[{}\n]", label):
            problem(label or "(no name)", "give it a short \"label\" without brackets.")
            continue
        if unknown := sorted(set(item) - _KEYS):
            problem(label, f"unknown field {', '.join(unknown)}. Use: {', '.join(sorted(_KEYS))}.")
            continue
        item = {**item, "label": label}
        if (share := _PERCENT.fullmatch(str(item.get("value")))) and item.get("kind") in (None, "percent"):
            item |= {"value": share[1], "kind": "percent"}
        if "calc" in item:
            waiting.append(item)
            continue
        try:
            if "assume" in item:
                share = _PERCENT.fullmatch(str(item["assume"]))
                if share and item.get("kind") not in (None, "percent"):
                    raise FinDataError(f"{item['assume']} is a percentage. Set \"kind\" to \"percent\", or give the number without the % sign.")
                item = {**item, "kind": "percent"} if share else item
                value = number(share[1] if share else item["assume"])
                if value is None or not str(item.get("why") or "").strip():
                    raise FinDataError("give \"assume\" a number and \"why\" a reason.")
                if item.get("kind") not in ("amount", "count", "percent"):
                    raise FinDataError("say what this number is: add \"kind\": \"amount\" for money, \"count\" for days, people, times or a plain factor, or \"percent\".")
                keep(item, {"label": label, "value": Fraction(value), "kind": "amount", "assumed": True, "notes": []})
            elif "rule" in item:
                if not country:
                    raise FinDataError("a due-date rule belongs to one country. Add \"country\" to the request, such as \"IN\" or \"GB\", from the company's own records.")
                known = {r["key"]: r for r in due_dates(months[-1], country)["due_dates"]} if months else {}
                if item["rule"] not in known:
                    raise FinDataError(f"FinDet has no sourced due date for {country} called '{item['rule']}'. It has: {', '.join(known) or 'none'}. "
                                       "Use the company's own calendar file and row.")
                rule = known[item["rule"]]
                keep(item, {"label": label, "value": date.fromisoformat(rule["due_date"]), "kind": "date", "row_text": rule["obligation"],
                            "notes": [rule["rule"], rule["source_limit"]]})
            elif item.get("from") == "question":
                stated = number(item.get("value"))
                said = {number(t) for t in re.findall(r"\d[\d,]*(?:\.\d+)?", spoken)}
                said |= {Decimal(n) for w, n in _WORD_NUMBERS.items() if re.search(rf"\b{w}\b", spoken, re.I)}
                if stated is None or stated not in said:
                    raise FinDataError("the owner's question does not contain that number.")
                # 'Three days' is a count. An amount of money from the owner is still named as theirs.
                small = stated in small_numbers(spoken) and str(item.get("kind") or "count") == "count"
                keep(item, {"label": label, "value": Fraction(stated), "kind": "count" if small else "amount", "from_owner": not small,
                            "spoken": True, "notes": []})
            elif "from" in item:
                for entry in _from_file(item, root, order, months, currency, named):
                    keep(item, entry)
            else:
                raise FinDataError("say where it comes from: \"from\" a file, \"calc\" from other figures, or \"assume\" with \"why\".")
        except (FinDataError, OSError, ValueError, KeyError, TypeError) as exc:
            problem(label, str(exc))
    while waiting:
        later = []
        for item in waiting:
            parts = [p.strip() for p in re.findall(r"\{([^{}]+)\}", str(item["calc"]))]
            names = {p: next((k for k in done if k.casefold() == p.casefold()), "") for p in parts}
            if parts and not all(names.values()):
                later.append(item)
                continue
            try:
                if not parts:
                    raise FinDataError("name the figures it uses, for example \"{Gross pay} + {Employer fund}\".")
                if any(done[n]["kind"] == "date" for n in names.values()):
                    raise FinDataError("dates cannot be used in the arithmetic.")
                values = {}
                text = str(item["calc"])
                for index, part in enumerate(parts):
                    values[f"f{index}"] = Fraction(done[names[part]]["exact"])
                    text = re.sub(r"\{\s*" + re.escape(part) + r"\s*\}", f" f{index} ", text, count=1)
                if len(text) > 2000:
                    raise FinDataError("split the arithmetic into smaller figures.")
                sources = [done[n] for n in names.values()]
                tree = ast.parse(text.strip(), mode="eval")
                known_numbers = _known_numbers(item, tree, [leaf for s in sources for leaf in _leaves(s, done)], months, spoken)
                rates = _rates_in(tree)
                outcome, calc = _arithmetic(tree, values, known_numbers | {n for used in rates.values() for n in used}), re.sub(r"[{}]", "", str(item["calc"]))
                wanted = str(item.get("kind") or _outcome_kind(tree, {f"f{i}": done[names[p]]["kind"] == "amount" for i, p in enumerate(parts)}))
                percents = {f"f{i}": done[names[p]]["kind"] == "percent" for i, p in enumerate(parts)}
                if wanted == "percent":
                    degree = _percent_degree(tree, percents)
                    if degree == 0:
                        # A plain division gives 0.92. The owner reads that as 92%.
                        outcome, calc = outcome * 100, f"({calc}) * 100"
                    elif degree != 1:
                        raise FinDataError("the percentage is multiplied or divided by 100 too often. Write the plain division, such as \"{Net pay} / {Gross pay}\".")
                elif any(percents.values()) and _percent_degree(tree, percents) == 1:
                    raise FinDataError("this result is a percentage. Divide by 100 to get an amount, or set \"kind\" to \"percent\".")
                above, below = _ratio(tree, {f"f{i}": names[p] for i, p in enumerate(parts)})
                keep(item, {"label": item["label"], "value": outcome, "kind": wanted, "uses": sorted(set(names.values())), "notes": _rate_notes(rates, known_numbers, done),
                            "calc": calc, "above": above, "below": below, "why": str(item.get("why") or ""),
                            "minus": _difference(tree, {f"f{i}": names[p] for i, p in enumerate(parts)}), "assumed": any(s.get("assumed") for s in sources),
                            "from_owner": any(s.get("from_owner") for s in sources)})
            except (FinDataError, SyntaxError, ValueError, RecursionError) as exc:
                problem(item["label"], str(exc) if isinstance(exc, FinDataError) else "the arithmetic cannot be read. "
                        "Use {figure names}, + - * / and brackets.")
        if len(later) == len(waiting):
            # A figure that waits only for a failed one needs no message of its own.
            failed = {str(i.get("label") or "").strip().casefold() for i in items if isinstance(i, dict)}
            circular = all(i["label"].casefold() in failed for i in later) and not problems
            for item in later:
                missing = [p for p in re.findall(r"\{([^{}]+)\}", str(item["calc"]))
                           if p.strip().casefold() not in {k.casefold() for k in done}]
                if not circular and all(p.strip().casefold() in failed for p in missing):
                    continue
                problem(item["label"], f"no usable figure is called {', '.join(missing)}. Names available: {', '.join(list(done)[:30])}.")
            break
        waiting = later
    return list(done.values()), problems


def _known_numbers(item: Row, tree: ast.Expression, leaves: list[Row], months: list[str], spoken: str) -> frozenset[Fraction]:
    """Numbers the arithmetic may use as they are: small numbers the owner gave, and the number of months the figures cover."""
    covered = {m for leaf in leaves for m in _own_months(leaf)}
    count = len(covered) or len(months)
    divisors = {Fraction(str(n.right.value)) for n in ast.walk(tree) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
                and isinstance(n.right, ast.Constant) and isinstance(n.right.value, int)}
    small = {Fraction(n) for n in small_numbers(spoken)}
    in_months = {Fraction(n) for n in small if re.search(
        rf"\b(?:{n}|{next((w for w, i in _WORD_NUMBERS.items() if i == n), n)})[\s-]+months?\b", spoken, re.I)}
    if wanted := str(item.get("months") or "").strip():
        stated = int(wanted) if wanted.isdigit() else len(months_in(wanted))
        if stated != count:
            raise FinDataError(f"\"months\" says {stated}, but the figures cover {count}.")
    if wrong := sorted(n for n in divisors & in_months if n != count):
        raise FinDataError(f"it divides by {wrong[0]} months, but the figures cover {count} ({', '.join(sorted(covered)) or 'the reviewed period'}).")
    # A monthly average has one right divisor.
    if len(covered) > 1 and re.search(r"\bmonth|\baverage\b", str(item["label"]), re.I) and (odd := sorted(n for n in divisors if 1 < n < 12 and n != count)):
        raise FinDataError(f"it divides by {odd[0]}, but the figures cover {count} months ({', '.join(sorted(covered))}).")
    return frozenset(small | {Fraction(count)} & divisors)


def _own_months(leaf: Row) -> set[str]:
    """Months that the rows behind one figure belong to."""
    if "path" not in leaf or leaf["kind"] == "date":
        return set()
    return set(leaf.get("declared") or leaf["row_months"] or source_months(Path(leaf["path"])))


def evidence_period(path: Path) -> str:
    if real_file(path).suffix.lower() not in _TABLE_FILES:
        return "Not dated"
    months = sorted({m for p in with_sheets(real_file(path)) for m in source_months(p)})
    return months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}" if months else "Not dated"


def _leaves(entry: Row, by_label: dict[str, Row]) -> list[Row]:
    if entry.get("uses"):
        return [leaf for name in entry["uses"] if name in by_label for leaf in _leaves(by_label[name], by_label)]
    return [entry]


def _out_of_period(entry: Row, periods: dict[str, str], months: list[str]) -> set[str]:
    """Months behind a figure when none of its rows, or none of its file, belongs to the reviewed period."""
    if not months or "path" not in entry:
        return set()
    if entry.get("by_column"):
        return set() if set(entry["declared"]) & set(months) else set(entry["declared"])
    covered = source_months(Path(entry["path"])) if len(sheet_names(Path(entry["path"]))) > 1 else months_in(periods.get(entry["path"], ""))
    rows = entry["row_months"]
    if covered and not set(covered) & set(months):
        return set(rows or covered)
    if rows and (min(rows) > months[-1] or (max(rows) < months[0] and not entry["open_list"])):
        return set(rows)
    return set()


def _covered(entry: Row, by_label: dict[str, Row]) -> dict[tuple[str, str], set[str]]:
    """Months covered by each measure behind a period total. Balances, prices and undated files are left out."""
    result: dict[tuple[str, str], set[str]] = {}
    for leaf in _leaves(entry, by_label):
        if ("path" not in leaf or leaf["kind"] == "date" or leaf["open_list"] or leaf.get("to_date")
                or _AS_AT.search(f"{leaf['measure']} {re.sub('annual|yearly', '', leaf['label'], flags=re.I)}".replace("_", " "))
                or leaf["taken"] == "cell" and (leaf["dated"] or not leaf["measure"])):
            continue
        months = leaf.get("declared") or (leaf["row_months"] if leaf["dated"] and leaf["by_date"] else source_months(Path(leaf["path"])))
        if months:
            # payroll_jul.csv and payroll_aug.csv hold the same measure.
            stem = re.sub(r"\d+|" + "|".join(calendar.month_abbr[1:]) + r"|[\W_]+", "", Path(leaf["file"]).stem, flags=re.I)
            result.setdefault((stem.casefold(), leaf["measure"]), set()).update(months)
    return result


_FORWARD = re.compile(r"\b(?:due|pay|payable|will|plan|expect|need|collect|chase|set aside|before|by|next|should|fix|keep|carry|from|start|owe[ds]?)\b", re.I)
_BUILT_UP = re.compile(r"\b(?:end\s+of|at|by|as\s+of|to\s+date|so\s+far|since|hold(?:s|ing)?|held|balance|owe[ds]?|now|still|today)\b", re.I)


def _named_month_problem(entry: Row, leaves: list[Row], sentence: str, beside: MonthRef | None, refs: list[MonthRef], alone: bool) -> str:
    """Compare the month written beside an amount with the months of its rows, in both directions."""
    own = {m for leaf in leaves for m in _own_months(leaf)}
    if not own or not leaves:
        return ""
    if all(leaf.get("to_date") for leaf in leaves if "path" in leaf) or any(leaf.get("to_date") for leaf in leaves) and not entry.get("calc"):
        single = beside and not beside.is_range
        return ("is a balance built up to date, not the movement of one month. Write 'at the end of ...', or limit the rows to that month."
                if single and not _BUILT_UP.search(sentence) else "")
    flows = [leaf for leaf in leaves if "path" in leaf and leaf["taken"] in ("sum", "count") and not leaf["open_list"]]
    changes = bool(re.search(r"[-/]", str(entry.get("calc") or "").replace(" / ", "/")) and len({frozenset(_own_months(f)) for f in leaves if "path" in f}) > 1)
    if flows and not changes and len(own) > 1:
        # Rows of several months stand for all of them.
        named = set(beside.months) if beside else {m for r in refs for m in r.months}
        if any(len(_own_months(f)) > 1 for f in flows) and beside and own - named and not says_missing(sentence, own - named, refs):
            return f"covers {month_words(own)}. Name all of them beside the amount, or limit the rows with \"where\"."
        if entry.get("calc") and beside and not own <= named and not says_missing(sentence, own - named, refs):
            return f"adds up {month_words(own)}, not only {month_words(named)}. Name every month beside the amount."
    if not beside or set(beside.months) & own:
        return ""
    if alone and any(set(r.months) & own for r in refs):
        return ""  # 'In July we paid June's tax of X' gives both months.
    said = max(beside.months)
    if said > max(own) and _FORWARD.search(sentence):
        return ""
    order = (int(min(own)[:4]) * 12 + int(min(own)[5:])) - (int(said[:4]) * 12 + int(said[5:]))
    if order == 1 and any(leaf.get("opens_month") or re.search(r"opening|brought\s+forward|start", f"{leaf.get('measure', '')} {leaf['label']} {leaf.get('row_text', '')}", re.I)
                          for leaf in leaves if leaf.get("taken") == "cell"):
        return ""  # The opening balance of July is the closing balance of June.
    text = " ".join(f"{leaf.get('row_text', '')} {leaf.get('chosen_by', '')} {leaf['label']} {leaf.get('file', '')}" for leaf in leaves).replace("_", " ")
    names = {calendar.month_name[int(m[5:])][:3].casefold() for m in beside.months}
    if any(m in text for m in beside.months) or any(re.search(rf"\b{n}", text, re.I) for n in names):
        return ""  # The record itself names that month, as a tax payment for June does.
    if any(leaf["open_list"] for leaf in leaves if "path" in leaf):
        return ""
    return f"comes from {month_words(own)}, not {month_words(beside.months)}. Correct the month beside the amount, or use the records for that month."


def _single_document(entry: Row) -> bool:
    return entry.get("row_count") == 1 and bool(re.search(
        r"\b(?:bill|invoice|order|receipt|deposit)[_ #.-]*(?:no|number|id|ref)\b", str(entry.get("chosen_by", "")), re.I))


def _month_problem(entry: Row, by_label: dict[str, Row], periods: dict[str, str], period: str, sentence: str, span: tuple[int, int],
                   alone: bool = False) -> str:
    """Compare the months behind a figure with the month or period the sentence gives it."""
    months = months_in(period)
    leaves = _leaves(entry, by_label)
    refs = fit_years(month_refs(sentence, months), {m for leaf in leaves for m in _own_months(leaf)}, months)
    outside = [_out_of_period(leaf, periods, months) for leaf in leaves]
    beside = attached_months(sentence, *span, refs)
    if wrong := set().union(*outside):
        # A figure that also uses the reviewed month compares two months, so naming the other one anywhere is enough.
        whole = all(o or "path" not in leaf for o, leaf in zip(outside, leaves))
        named = (set(beside.months) if beside else set()) if whole else {m for r in refs for m in r.months}
        if unnamed := wrong - named:
            return (f"comes from {', '.join(sorted(unnamed))}, not {period}. Use the {period} records, put that month beside the amount, "
                    f"such as '{calendar.month_name[int(min(unnamed)[5:])]} ... was ...', or give the number of the bill or invoice.")
        if whole:
            return "" if beside is None else _named_month_problem(entry, leaves, sentence, beside, refs, alone)
    if months and not entry.get("assumed"):
        named_refs = [r for r in refs if not r.is_date]
        if found := _named_month_problem(entry, leaves, sentence, attached_months(sentence, *span, named_refs), named_refs, alone):
            return found
    if entry.get("taken") == "cell" and _single_document(entry) and len(months) > 1:
        own = _own_months(entry)
        if own and own < set(months) and (not beside or beside.is_range or claimed_span(sentence)):
            return f"covers {month_words(own)} only."
    covered = _covered(entry, by_label) if len(months) > 1 or claimed_span(sentence) or beside and beside.is_range else {}
    if not covered or entry.get("assumed"):
        return ""
    plain: list[MonthRef] = [r for r in refs if not r.is_date]
    beside = attached_months(sentence, *span, plain)
    span_months = claimed_span(sentence)
    held = set.intersection(*covered.values())
    if span_months > len(held):
        return (f"covers only {month_words(held) or 'part of the period'}, not {span_words(span_months)}. "
                "Name the months it covers.")
    needed = set(beside.months) if beside else set(months) if len(months) > 1 and not span_months else set()
    if beside and beside.is_range and "-" in str(entry.get("calc", "")) and _CHANGE.search(sentence):
        # 'Grew 5% from July to September' compares the first month with the last.
        needed = {min(needed), max(needed)}
    if (missing := needed - held) and not says_missing(sentence, missing, plain):
        return (f"covers {month_words(held) or 'different months for each part'}, but not {month_words(missing)}. Add the missing records, "
                "name only the months covered, or say in the same sentence which months are missing.")
    return ""


def _picked_part(entry: Row, by_label: dict[str, Row], period: str, sentence: str, span: tuple[int, int]) -> str:
    """The months of rows that were picked on purpose, such as one bill, when the sentence claims no period for them. Otherwise nothing."""
    months, leaves = months_in(period), [leaf for leaf in _leaves(entry, by_label) if "path" in leaf]
    own = {m for leaf in leaves for m in _own_months(leaf)}
    refs = [r for r in fit_years(month_refs(sentence, months), own, months) if not r.is_date]
    named = {m for r in refs if not r.is_range for m in r.months}
    beside = attached_months(sentence, *span, refs)
    if (len(months) < 2 or not own or not own <= set(months) or claimed_span(sentence) or any(r.is_range for r in refs)
            or beside and not own <= named
            or not all(_single_document(leaf) or (leaf.get("chosen_by") and own <= named) for leaf in leaves)):
        return ""
    return month_words(own)


def _month_unsure(entry: Row, by_label: dict[str, Row], periods: dict[str, str], period: str, sentence: str, span: tuple[int, int]) -> bool:
    """True when the month beside an amount may belong to another item of the sentence. An amount from a month the sentence never names is not one."""
    months, leaves = months_in(period), _leaves(entry, by_label)
    own = {m for leaf in leaves for m in _own_months(leaf)}
    refs = [r for r in fit_years(month_refs(sentence, months), own, months) if not r.is_date]
    beside = attached_months(sentence, *span, refs)
    if beside is None or month_is_sure(sentence, *span, beside):
        return False
    named = bool(own) and own <= {m for r in refs for m in r.months}
    return named or not any(_out_of_period(leaf, periods, months) for leaf in leaves)


def _measures(entry: Row, by_label: dict[str, Row]) -> set[tuple[str, str, str]]:
    return {(leaf.get("file", ""), leaf.get("measure", ""), leaf.get("chosen_by", "")) for leaf in _leaves(entry, by_label)}


def _name_problem(f: Row, by_label: dict[str, Row], sentence: str, start: int, end: int, previous: int, following: int) -> Row | None:
    """Refuse a figure placed under another figure's name, or read from another person's row."""
    others = list(by_label.values())
    before, after = sentence[previous:start], re.split(r"[,;:]", sentence[end:following])[0]
    own = label_words(f["label"])
    # The same measure for another month may share its name. A number from the owner or an assumption is disclosed as such.
    rivals = [] if f.get("from_owner") or f.get("assumed") else [
        o["label"] for o in others if o["kind"] == f["kind"] and o["result"] != f["result"] and _measures(o, by_label) != _measures(f, by_label)]
    # 'June sales were X higher than May' names what changed. X itself is the difference.
    gap = any(f.get("minus") or ()) and re.match(r"\s*(?:higher|lower|more|less|up|down|better|worse)\b", after, re.I)
    label = "" if gap else other_label(before, f["label"], rivals)
    if label and not (own - label_words(label)) & label_words(f"{before} {after}"):
        return {"kind": "wrong_name", "detail": f"the sentence calls this '{label}', but it is the figure '{f['label']}'. "
                f"Use {{{label}}}, or name it as what it is."}
    if f.get("path") and len(f["names"]) == 1 and f["names"][0]:
        headers, rows = table(Path(f["path"]))
        column = _name_column(headers, rows)
        known = [n for r in rows if (n := str(r.get(column) or "").strip()) and re.search(r"[A-Za-z]{3}", n)]
        # A person named earlier may still be the subject. An account named earlier is only the previous item in a list.
        named = names_mentioned(f"{before} {after}", known) or ([] if ledger_columns(headers) else names_mentioned(sentence[:start], known)[-1:])
        if named and f["names"][0] not in named:
            everyone = names_mentioned(sentence, known)
            if f["names"][0] in everyone and lists_names(sentence, everyone):
                return {"kind": "name_beside_other_words", "detail": f"row {f['rows'][0]} of {f['file']} belongs to {f['names'][0]}. "
                        "The sentence names several parties. Check that the amounts stand in the same order as the names."}
            return {"kind": "wrong_row", "detail": f"row {f['rows'][0]} of {f['file']} belongs to {f['names'][0]}, not {named[0]}. Choose the right row with \"where\"."}
    return None


def naming_notes(figures: list[Row], text: str, placed: list[tuple[int, int, str]]) -> list[str]:
    """Point out a figure whose name shares no word with the sentence that uses it. The agent should look again."""
    by_label = {f["label"]: f for f in figures}
    parts = sentences(text)
    notes = []
    for start, _, label in placed:
        sentence = next(s for at, s in reversed(parts) if at <= start)
        if by_label[label]["kind"] != "date" and not label_words(label) & label_words(sentence):
            notes.append(label)
    names = ", ".join(dict.fromkeys(notes))
    return [f"{names}: no word of this name is in the sentence that uses it. Check that the sentence says what the figure is."] if notes else []


@_one_look()
def review(doc: Row, manifest: Row, text: str, mentions: list[Row]) -> tuple[list[Row], str]:
    """Recalculate the saved request and check how the answer uses it. Returns problems and the text left to check."""
    issues: list[Row] = []
    request = doc["request"]
    currency, months = doc["currency"], months_in(doc["period"])
    registered = {ev["resolved_path"]: ev for ev in manifest.get("evidence", [])}
    figures, problems = calculate(request["figures"], Path(request["records"]), currency=currency, period=doc["period"],
                                  question=request["question"], order=request.get("date_order", ""), currency_from=request.get("currency_from", ""),
                                  rules="\n".join(request.get("rules") or []), country=request.get("country", ""))
    issues.extend(problems)
    if [{k: f.get(k) for k in ("label", "kind", "result")} for f in figures] != [
            {k: f.get(k) for k in ("label", "kind", "result")} for f in doc["figures"]]:
        issues.append({"kind": "figures_changed", "detail": "The saved figures differ from the original rows. Run the same command again."})
    if unknown := sorted({Path(p).name for f in figures for p in (f.get("path"), f.get("currency_path"), f.get("document")) if p and str(real_file(Path(p))) not in registered}):
        issues.append({"kind": "figures_changed", "detail": f"{', '.join(unknown)} is not registered in this case. Run quick_answer.py again."})
    by_label = {f["label"]: f for f in figures}
    periods = {path: str(ev.get("period") or "") for path, ev in registered.items()}
    parts = sentences(text)
    rendered, _, placed = render(str(doc.get("answer") or ""), by_label, currency)
    if rendered != text:
        placed = []

    def place(position: int) -> tuple[int, str]:
        return next((start, s) for start, s in reversed(parts) if start <= position)

    def chosen(start: int, end: int, same: list[Row]) -> list[Row]:
        """The figure the answer named here. A number typed by hand may be any figure with that value."""
        exact = [f for f in same if any(a < end and start < b and label == f["label"] for a, b, label in placed)]
        return exact or same

    # Collect each use of a figure in the answer.
    used: list[Row] = []
    left = list(text)
    for mention in mentions:
        value = mention["value"]
        same = [f for f in figures if f["kind"] == "amount" and value is not None and (
            abs(Decimal(f["result"])) == abs(value) or (mention.get("scaled") and _rounds_to(f, mention)))]
        used.append({"raw": mention["raw"], "same": chosen(mention["span"][0], mention["span"][1], same), "span": mention["span"]})
    for m in re.finditer(r"(?<![\w.,])\d[\d,]*(?:\.\d+)?(?:\s*%|\s+per\s?cent\b)?", text):
        if any(a["span"][0] <= m.start() < a["span"][1] for a in mentions):
            continue
        percent = bool(re.search(r"%|cent", m[0]))
        value = number(re.match(r"[\d,]*\d(?:\.\d+)?", m[0])[0])  # type: ignore[index]
        sentence = place(m.start())[1]
        same = [f for f in figures if value is not None and (
            (percent and f["kind"] == "percent" and abs(Decimal(f["result"])) == value)
            or (not percent and f["kind"] == "count" and Decimal(f["result"]) == value
                and label_words(f["label"]) & label_words(sentence))
            or (not percent and currency == UNSTATED and f["kind"] == "amount" and abs(Decimal(f["result"])) == value))]
        if same:
            used.append({"raw": m[0], "same": chosen(m.start(), m.end(), same), "span": m.span()})
            left[m.start():m.end()] = " " * (m.end() - m.start())
    used = sorted((u for u in used if u["same"]), key=lambda u: u["span"][0])
    parts_only: dict[str, str] = {}
    for index, item in enumerate(used):
        raw, same, (start, end) = item["raw"], item["same"], item["span"]
        offset, sentence = place(start)
        beside = [u["span"] for u in (used[index - 1:index] + used[index + 1:index + 2]) if place(u["span"][0])[0] == offset]
        previous = max((b - offset for _, b in beside if b <= start), default=0)
        following = min((a - offset for a, _ in beside if a >= end), default=len(sentence))
        at = (start - offset, end - offset)
        name = same[0]["label"]
        months_wrong = [_month_problem(f, by_label, periods, doc["period"], sentence, at, not beside) for f in same]
        if all(months_wrong) and (picked := _picked_part(same[0], by_label, doc["period"], sentence, at)):
            parts_only[name] = picked
        elif all(months_wrong) and not any(_document_named(f, by_label, sentence, at, months) for f in same):
            unsure = any(_month_unsure(f, by_label, periods, doc["period"], sentence, at) for f in same)
            issues.append({"kind": "month_beside_other_words" if unsure else "wrong_month", "raw": raw, "detail": f"'{raw}' ({name}) {months_wrong[0]}"})
        if all(f.get("assumed") for f in same) and not _ASSUMED.search(sentence):
            here = next(i for i, (begin, _) in enumerate(parts) if begin == offset)
            nearby = any(_ASSUMED.search(s) for _, s in parts[max(here - 1, 0):here + 2])
            issues.append({"kind": "assumption_said_nearby" if nearby else "undisclosed_assumption", "raw": raw, "detail":
                           f"'{raw}' ({name}) rests on an assumption. " + ("Check that the sentence beside it makes that clear." if nearby else
                                                                         "Say so there or in the next sentence, for example 'assuming ...'.")})
        if all(f.get("from_owner") for f in same) and not owner_said(sentence):
            issues.append({"kind": "undisclosed_owner_number", "raw": raw, "detail":
                           f"'{raw}' ({name}) comes from the owner's question, not from a record. Say so in the same sentence, for example "
                           "'you said ...', or use the figure in the records."})
        naming = [_name_problem(f, by_label, sentence, *at, previous, following) for f in same]
        if all(naming) and naming[0]:
            issues.append({**naming[0], "raw": raw, "detail": f"'{raw}' ({name}): {naming[0]['detail']}"})
        shares = [share_problem(sentence[at[1]:], f.get("above") or [], f.get("below") or []) for f in same if f["kind"] == "percent"]
        if shares and all(shares):
            issues.append({"kind": "share_upside_down", "raw": raw, "detail":
                           f"'{raw}' ({name}) is not a share of {shares[0]}. It divides by {', '.join(same[0]['below'])}. Turn the division round, "
                           "or change the sentence."})
    if parts_only:
        issues.append({"kind": "part_of_period", "detail": "These amounts come from part of the period: "
                       + "; ".join(f"{name} ({held})" for name, held in parts_only.items()) + ". Name the month where the owner needs it."})
    outside = [i for i in issues if i["kind"] == "wrong_month"]
    if len(outside) > 2 and (named := sorted({m for i in outside for m in re.findall(r"\b\d{4}-(?:0[1-9]|1[0-2])\b", i["detail"])})) and len(named) > 1:
        issues.append({"kind": "period_too_short", "detail": f"{len(outside)} amounts come from other months. If the question covers them all, set \"period\": "
                       f"\"{named[0]} to {named[-1]}\" instead of naming the month beside each one."})
    told = [leaf for u in used for f in u["same"] for leaf in _leaves(f, by_label)]
    for offset, sentence in parts:
        inside = [m for m in mentions if offset <= m["span"][0] < offset + len(sentence)]
        off = {u["span"]: max((abs(Decimal(f["result"]) - Decimal(f["rounded"])) for f in u["same"] if f.get("rounded")), default=Decimal(0)) for u in used}
        local = [{**m, "span": (m["span"][0] - offset, m["span"][1] - offset), "tolerance": (m.get("tolerance") or Decimal(0)) + off.get(m["span"], Decimal(0))} for m in inside]
        issues.extend({"kind": "sum_in_words", "detail": problem} for problem in sum_problems(sentence, local))
        items = [{"figure": leaf, "start": u["span"][0] - offset, "end": u["span"][1] - offset} for u in used
                 if offset <= u["span"][0] < offset + len(sentence) for f in u["same"] for leaf in _leaves(f, by_label)]
        for leaf in told:
            leaf.setdefault("balances", bool(leaf.get("path") and accounts(*table(Path(leaf["path"])))))
        issues.extend(claim_problems(sentence, items, told))
        compared = [_compared(u["same"][0], u, offset, by_label) for u in used
                    if offset <= u["span"][0] < offset + len(sentence) and len({f["result"] for f in u["same"]}) == 1 and u["same"][0]["kind"] != "date"]
        issues.extend({"kind": "wrong_direction", "detail": problem} for problem in direction_problems(sentence, compared))
        issues.extend(_bill_date_problems(sentence, [u for u in used if offset <= u["span"][0] < offset + len(sentence)], offset, figures, months))
    _mask_quoted(text, left, parts, [f"{request['question']}\n" + "\n".join(request.get("rules") or [])], registered)
    # 'Rows 3 and 10 of the bank file' says where to look.
    longest = max((int(r["_source_row"]) for f in figures if f.get("path") for r in table(Path(f["path"]))[1][-1:]), default=0)
    for m in re.finditer(r"\b(?:rows?|lines?)\s+\d{1,5}(?:\s*(?:,|and|to|&|-)\s*\d{1,5})*\b", text, re.I):
        if all(1 <= int(n) <= longest for n in re.findall(r"\d+", m[0])):
            left[m.start():m.end()] = " " * len(m[0])
    issues.extend(_mask_written(text, left, mentions, Path(request["records"]), months, request.get("country", "")))
    for start, _, label in placed:
        # The name or code that a listed row starts with, such as 'Room 4'.
        name = label.partition(" / ")[2]
        if by_label[label].get("split") and text[:start].rstrip(" :").endswith(name):
            at_name = text.rfind(name, 0, start)
            left[at_name:at_name + len(name)] = " " * len(name)
    issues.extend(_difference_problems([f for u in used for f in u["same"]], by_label, Path(request["records"]), text, request.get("differences") or {}))
    if asks_overall(request["question"]):
        issues.extend(overall_problems(text, [f for u in used for f in u["same"]], by_label, Path(request["records"])))
        issues.extend(_cash_not_told(Path(request["records"]), doc["period"], text, request.get("differences") or {}))
    flat = re.sub(r"\s+", " ", text).casefold()
    for f in figures:
        if f.get("gap") and re.sub(r"\s+", " ", f["gap"]).casefold() not in flat:
            issues.append({"kind": "undisclosed_gap", "detail":
                           f"Figure '{f['label']}' leaves out rows with no amount. Put these words in the answer: {f['gap']}"})
    if currency == UNSTATED and any(f["kind"] == "amount" for u in used for f in u["same"]) and not re.search(r"\bcurrency\b", text, re.I):
        issues.append({"kind": "unstated_currency", "detail": "Tell the owner that the records do not state a currency."})
    dates, proven = _due_date_issues(text, figures, manifest, months, Path(request["records"]), request.get("country", ""))
    issues.extend(dates)
    for start, end in proven:
        left[start:end] = " " * (end - start)
    return [{**i, "advice": True} if i["kind"] in _ADVICE else i for i in issues], "".join(left)


def _compared(f: Row, use: Row, offset: int, by_label: dict[str, Row]) -> Row:
    """What direction_problems needs to know about one amount in a sentence."""
    def covered(side: list[str]) -> set[str]:
        return {m for name in side if name in by_label for leaf in _leaves(by_label[name], by_label) for m in _own_months(leaf)}

    sides: tuple[list[str], list[str]] = f.get("minus") or ([], [])
    first, second = covered(sides[0]), covered(sides[1])
    value = Decimal(f["result"])
    way = (value > 0) - (value < 0)
    trend = 0 if not first or not second or max(first) == max(second) else way if max(first) > max(second) else -way
    return {"span": (use["span"][0] - offset, use["span"][1] - offset), "value": value, "raw": use["raw"], "kind": f["kind"], "trend": trend,
            "result": f.get("result_sign", 0)}


def _bill_date_problems(sentence: str, used: list[Row], offset: int, figures: list[Row], months: list[str]) -> list[Row]:
    """A bill's due date is the one in its own row, not the date of another bill."""
    issues: list[Row] = []
    if not months:
        return issues
    calendars = {f["result"] for f in figures if f["kind"] == "date" and (not f.get("path") or _is_calendar(f["file"], ()))}
    for start, end, day in dates_in(sentence, year=int(months[-1][:4]), order=_folder_order(figures)):
        amounts = [u for u in used if u["same"][0]["kind"] == "amount"]
        before = [u for u in amounts if u["span"][1] - offset <= start]
        near = before[-1] if before else next((u for u in amounts if u["span"][0] - offset >= end), None)
        if near is None or not re.search(r"\b(?:due|payable|deadline|pay\b.*\bby)\b", sentence[near["span"][1] - offset if before else 0:start], re.I):
            continue
        dated = [f for f in near["same"] if f.get("due_days") and not f.get("calc") and not _is_calendar(f["file"], ())]
        if len(dated) != len(near["same"]) or day.isoformat() in calendars or any(day.isoformat() in f["due_days"] for f in dated):
            continue
        if all(f["row_count"] > 1 for f in dated):
            continue  # A total of many bills has no one due date.
        given = ", ".join(shown({"kind": "date", "result": d}, "") for d in dated[0]["due_days"][:3])
        issues.append({"kind": "due_date_for_something_else", "raw": sentence[start:end], "detail":
                       f"'{sentence[start:end]}' is not the due date of '{near['raw']}' ({dated[0]['label']}). Row {', '.join(map(str, dated[0]['rows'][:4]))} of "
                       f"{dated[0]['file']} gives {given}."})
    return issues


def _file_measures(path: Path) -> dict[str, Decimal]:
    """Column totals that can stand for a balance. Running balances give their last row."""
    headers, rows = table(path)
    if accounts(headers, rows):
        return {}
    days = {h for h, _ in _dated_values(str(path), _version(path))}
    dated = file_dates(path)[0]
    skip = set(file_totals(path).left_out)
    steady = one_way(headers, rows)
    result = {}
    for header in amount_columns(headers, rows):
        values = [v for r in rows if r["_source_row"] not in skip and (v := number(r.get(header))) is not None]
        if header in days or not values:
            continue
        if dated and runs_on(header, headers) and len({r.get(dated) for r in rows}) > 1:
            result[header] = values[-1]
        elif steady and not heading_unit(header) and not title_unit(layout(path).titles):
            result[header] = sum(values, Decimal(0))
    return result


def _statement_leads(root: Path, books: dict[str, list[tuple[str, str, Decimal, int]]]) -> list[Difference]:
    """Bank statements in any folder against a ledger named after the month they end in, matched by account number."""
    ends: list[tuple[date, str, tuple[str, str, Decimal]]] = []
    for path in all_tables(root) if books else []:
        try:
            headers, rows = table(path)
            dated, order = file_dates(path)
            days = {int(r["_source_row"]): d for r in rows if dated and (d := cell_date(r.get(dated), order))}
            found = record_leads.statement(headers, rows, days)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        held = [e for e in found.accounts[0] if e.day and e.balance is not None] if found and len(found.accounts) == 1 else []
        if found and held and (day := held[-1].day) and (balance := held[-1].balance) is not None:
            about = " ".join((path.stem, *layout(path).titles))
            ends.append((day, path.relative_to(root).as_posix(), (found.balance, about, balance)))
    leads = []
    for month in sorted({f"{day:%Y-%m}" for day, *_ in ends}):
        statements = {name: held for day, name, held in sorted(ends) if f"{day:%Y-%m}" == month}
        for book, listed in books.items():
            path = root / book
            names = sheet_names(path)
            named = _months_in_name(split_sheet(path)[1] or names[0] if len(names) > 1 else "", month[:4]) or _months_in_name(split_sheet(path)[0].stem, month[:4])
            if named == {month}:
                leads += numbered_leads(book, listed, statements)
    return leads


@_one_look()
def differences(root: Path) -> list[tuple[Difference, Trace | None]]:
    """Files that disagree with the ledger accounts named after them, with the postings that explain the gap when they can be found."""
    books: dict[str, list[tuple[str, str, Decimal, int]]] = {}
    measures: dict[str, dict[str, Decimal]] = {}
    journals: list[Path] = []
    for path in all_tables(root):
        name = path.relative_to(root).as_posix()
        try:
            headers, rows = table(path)
            if listed := accounts(headers, rows):
                books[name] = listed
            elif is_books(headers):
                journals.append(path)
            elif found := _file_measures(path):
                measures[name] = found
        except (OSError, ValueError, KeyError, TypeError):
            continue
    result = []
    leads = balance_leads(books, measures)
    leads += [lead for lead in _statement_leads(root, books) if not any(set(lead.account_rows) == set(old.account_rows) and lead.book == old.book for old in leads)]
    for lead in leads:
        beside = [p for p in journals if p.parent == (root / lead.file).parent]
        traces = (trace_difference(lead, books[lead.book], *table(root / lead.file), *table(p)) for p in beside)
        result.append((lead, next((t for t in traces if t), None)))
    return result


_MISMATCH = re.compile(
    r"\b(?:gap|differ\w*|disagree\w*|mismatch\w*|mis-?(?:post|class|book|record|stat|cod|plac|alloc)\w*|(?:over|under)-?stat\w*|wrong\w*|incorrect\w*|correct\w*"
    r"|instead|rather\s+than|not\s+(?:in|match\w*|agree\w*)|missing|exceeds?|more|less|higher|lower|short|(?:entered|booked|posted|recorded|treated|counted|shown)\s+(?:as|in|to|under))\b", re.I)


def _difference_problems(used: list[Row], by_label: dict[str, Row], root: Path, text: str, explained: Any) -> list[Row]:
    """A figure must not be given without the difference FinDet found in the records behind it."""
    issues = []
    leaves = [leaf for f in used for leaf in _leaves(f, by_label) if "path" in leaf]
    # Every correction to one profit counts together. Two files that disagree with the same account give one correction.
    corrections: dict[str, dict[tuple[str, tuple[int, ...]], tuple[Difference, Trace, Decimal]]] = {}

    def amounts_in(part: str) -> set[Decimal]:
        return {abs(v) for t in re.findall(r"\d+(?:,\d+)*(?:\.\d+)?", part) if (v := number(t)) is not None}

    given = amounts_in(text)
    # The same number said about something else, such as an advance of that size, does not tell the owner about the gap.
    told = {v for _, sentence in sentences(text) if _MISMATCH.search(sentence) for v in amounts_in(sentence)}
    reasons = {str(k).casefold(): str(v).strip() for k, v in explained.items()} if isinstance(explained, dict) else {}
    for lead, trace in differences(root):
        book = str(root / lead.book)
        touched = set(lead.account_rows)
        wrong = {row for c, n, _, row in accounts(*table(root / lead.book)) if trace and f"{c} {n}".strip() in trace.accounts}
        about = any(leaf["path"] == str(root / lead.file) and lead.column in leaf["measure"].split(" + ")
                    or leaf["path"] == book and leaf["rows"] and (set(leaf["rows"]) <= touched or wrong & set(leaf["rows"])) for leaf in leaves)
        if not about or len(reasons.get(lead.file.casefold(), "")) >= 15:
            continue
        if trace:
            # Only a profit taken straight from the ledger needs correcting. One that already uses other records is the correction.
            for profit in (f for f in used if f.get("result_sign") and all(leaf.get("path") == book for leaf in _leaves(f, by_label))):
                inside = {row for leaf in _leaves(profit, by_label) if leaf.get("path") == book for row in leaf["rows"]}
                # Moving postings between two accounts changes the profit only when the profit counts one of them and not the other.
                if wrong <= inside and not touched & inside:
                    change = lead.account_change
                elif touched <= inside and not wrong & inside:
                    change = -lead.account_change
                else:
                    continue
                corrections.setdefault(profit["label"], {}).setdefault((lead.book, tuple(sorted(touched))), (lead, trace, change))
        if lead.gap in told:
            continue
        issues.append({"kind": "difference_not_told", "detail":
                       f"The records behind this answer disagree. {lead.text} {trace.text + ' ' if trace else ''}Tell the owner the gap and what it means, using a figure "
                       f"for it. If it does not matter here, add \"differences\": {{\"{lead.file}\": \"the reason\"}}."})
    for label, found in corrections.items():
        change = sum((moved for *_, moved in found.values()), Decimal(0))
        corrected = Decimal(by_label[label]["result"]) + change
        if change and not any(abs(abs(corrected) - v) <= 1 for v in given):
            told_already = {i["detail"] for i in issues}
            why = " ".join(f"{lead.text} {trace.text}" for lead, trace, _ in found.values() if not any(lead.text in d for d in told_already))
            issues.append({"kind": "corrected_profit_not_told", "detail":
                           f"{why} So '{label}' would be a {'loss' if corrected < 0 else 'profit'} of {_number_text(abs(corrected), 'XXX')} after correcting "
                           f"{'it' if len(found) == 1 else 'all of them'}. Give the owner both, with a figure such as "
                           f"\"{{{label}}} {'-' if change < 0 else '+'} {{the gap}}\".".strip()})
    return issues


def _record_lines(path: Path) -> list[str]:
    """Rows that hold written terms, such as 'Returned within 7 days'."""
    try:
        headers, rows = table(path)
        titles = layout(path).titles
    except (OSError, ValueError, KeyError, TypeError):
        return []
    lines = (*titles, *(" ".join(str(r.get(h) or "") for h in headers) for r in rows[:2000]))
    return [line for line in lines if QUOTED.search(line)]


def _quotes(text: str) -> list[tuple[str, re.Match[str], int]]:
    return [(sentence, m, offset) for offset, sentence in sentences(text) for m in QUOTED.finditer(sentence)]


def _folder_lines(root: Path) -> list[tuple[str, str]]:
    """Every line of the readable records, letters and notes included, with its file. FinDet's own saved answers prove nothing."""
    seen = _LOOK.get()
    key = root / "?"
    if seen is not None and key in seen:
        return list(seen[key])
    own = configured_workspace()
    found: list[tuple[str, str]] = []
    for folder in folders_in(root):
        if "findet-cases" in folder.parts or own and own != root and (folder == own or own in folder.parents):
            continue
        for path in listing(folder):
            if path.name.startswith((".", "~$")) or path.is_symlink() or not path.is_file() or path.stat().st_size > LARGEST:
                continue
            name = path.relative_to(root).as_posix()
            with suppress(OSError, ValueError, KeyError, TypeError):
                if path.suffix.lower() in {".txt", ".md", ".eml", ".csv", ".tsv"}:
                    found += [(name, line.strip()) for line in read_text_auto(path)[0].splitlines() if re.search(r"\d", line)]
                elif path.suffix.lower() == ".xlsx":
                    found += [(name, " ".join(str(r.get(h) or "") for h in headers)) for sheet in with_sheets(path) for headers, rows in [table(sheet)] for r in rows]
    if seen is not None:
        seen[key] = found
    return list(found)


@lru_cache(maxsize=256)
def _letter_text(path: str, digest: str) -> tuple[str, ...]:
    """Lines of a Word or PDF letter. A PDF needs one of the optional readers. A scan has no text."""
    if path.casefold().endswith(".docx"):
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 4 * LARGEST:
                return ()
            body = z.read(info).decode("utf-8", "replace")
        return tuple(html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:tab/>", part))) for part in body.split("</w:p>"))
    return tuple(line for _, _, line in _document_lines(path, digest))


def _written_lines(root: Path) -> Iterator[tuple[str, str]]:
    """The readable records first, then Word and PDF letters, which are slower and are opened only when still needed."""
    yield from _folder_lines(root)
    letters = [p for folder in folders_in(root) if "findet-cases" not in folder.parts for p in listing(folder)
               if p.suffix.lower() in {".docx", ".pdf"} and not p.name.startswith((".", "~$")) and p.is_file() and not p.is_symlink() and p.stat().st_size <= LARGEST]
    for path in letters[:60]:
        lines: tuple[str, ...] = ()
        with suppress(Exception):  # A damaged or locked letter proves nothing and must not stop the answer.
            lines = _letter_text(str(path), _version(path))
        yield from ((path.relative_to(root).as_posix(), line.strip()) for line in lines if re.search(r"\d", line))


def _folder_order(figures: list[Row]) -> str:
    """Whether the records behind these figures write the day or the month first, when they show it."""
    folders = {real_file(Path(f["path"])).parent for f in figures if f.get("path")}
    return date_order([v for folder in folders for p in tables_in(folder) for v in _all_date_text(p)])


def _date_written(root: Path, day: date, about: set[str] | None = None) -> tuple[str, str] | None:
    """The first record line that gives this day, about the same thing when asked. A line without a year is read in the year asked about."""
    order = date_order([v for p in all_tables(root) for v in _all_date_text(p)])
    for name, line in _written_lines(root):
        if str(day.day) in line and (about is None or about & topics(f"{name} {line}")) and (any(d == day for _, _, d in dates_in(line, year=day.year, order=order))
                                     or any(cell_date(m[0], order) == day for m in _NUMERIC_DATE.finditer(line))):
            return name, line
    return None


_WRITTEN = re.compile(r"(?:(?P<before>[A-Za-z]{3,})[\s#]+)?(?<![\w.,/\u20b9$\u20ac\u00a3])(?P<n>\d+(?:,\d{2,3})*(?:\.\d+)?)(?![\d/]|[.,]\d)"
                      r"(?:\s*(?P<unit>%|per\s?cent\b|(?:p|c)\b)|[\s-]+(?P<after>[A-Za-z]{3,}))?")
# '10 and 4 of the' says nothing about what is counted.
_JOINING_WORDS = """about after all and are around been before but every for from had has have into its just last least more most next not only
off one our out over per than that the their then these they this those under until was were when which who will with you your"""
_JOINING = frozenset(_JOINING_WORDS.split())
_DAY_IN_LIST = re.compile(r"(?<![\w.,/-])(\d{1,2})(?:st|nd|rd|th)?(?=(?:\s*,\s*\d{1,2}(?:st|nd|rd|th)?)*\s*(?:,|and|or|to|&|[-\u2013])\s*(?:(?:then|again)\s+)?(?:on\s+)?$)", re.I)


def _written_keys(text: str) -> dict[tuple[str, Decimal, str], re.Match[str]]:
    """Each number with the word that says what it counts, such as 'kiosk 3', '4 years' and '71%'."""
    found: dict[tuple[str, Decimal, str], re.Match[str]] = {}
    for m in _WRITTEN.finditer(text):
        value = Decimal(m["n"].replace(",", ""))
        if m["unit"]:
            found[("unit", value, "%" if m["unit"][0] in "%pP" and m["unit"].casefold() != "p" else m["unit"].casefold())] = m
            continue
        for side in ("before", "after"):
            word = (m[side] or "").casefold().rstrip("s")
            if len(word) > 2 and (m[side] or "").casefold() not in _JOINING and not re.fullmatch(_MONTH_WORD, word):
                found[(side, value, word)] = m
    return found


_MONTH_WORD = "|".join(f"{calendar.month_name[i]}|{calendar.month_abbr[i]}".casefold() for i in range(1, 13)) + "|sept"


def _said(m: re.Match[str], side: str) -> str:
    return f"{m['before']} {m['n']}" if side == "before" else f"{m['n']}{'' if side == 'unit' else ' '}{m[side].strip()}"


def _mask_written(text: str, left: list[str], mentions: list[Row], root: Path, months: list[str], country: str = "") -> list[Row]:
    """Accept a number that a record in the folder gives with the same word or unit, and show the agent where it stands."""
    notes: list[Row] = []
    year = int(months[-1][:4]) if months else None
    dates = dates_in(text, year=year)
    for start, _, day in dates:
        # '5 and again on 21 August' names two days of August.
        for m in _DAY_IN_LIST.finditer(text[max(start - 60, 0):start]):
            at = max(start - 60, 0)
            with suppress(ValueError):
                if _date_written(root, day.replace(day=int(m[1]))):
                    left[at + m.start(1):at + m.end(1)] = " " * len(m[1])
    taken = [m["span"] for m in mentions] + [(a, b) for a, b, _ in dates]
    wanted = {k: m for k, m in _written_keys(text).items() if "".join(left[m.start("n"):m.end("n")]).strip()
              and not any(a < m.end("n") and m.start("n") < b for a, b in taken)}
    done: set[int] = set()
    official = {str(line["number"]) for line in country_rules(country).get("helplines", [])}
    for m in wanted.values():
        prefix = text[max(0, m.start("n") - 60):m.start("n")]
        if m["n"] in official and re.search(r"\b(?:helpline|hotline|call|dial|phone)(?:\s+(?:on|at|number))?\s*[:#-]?\s*$", prefix, re.I):
            left[m.start("n"):m.end("n")] = " " * len(m["n"])
            done.add(m.start("n"))
    if len(done) == len({m.start("n") for m in wanted.values()}):
        return notes
    for name, line in _written_lines(root):
        if len(done) == len({m.start("n") for m in wanted.values()}):
            break
        held = _written_keys(line)
        for key, m in wanted.items():
            # Rates such as 18% stand in many records, so a percentage also needs a word in common.
            if key in held and m.start("n") not in done and (key[2] != "%" or topics(line) & topics(next(s for at, s in reversed(sentences(text)) if at <= m.start("n")))):
                done.add(m.start("n"))
                # The same number may stand elsewhere in the answer with the same word.
                for other in _WRITTEN.finditer(text):
                    if set(_written_keys(other[0])) & {key}:
                        end = other.end("unit") if other["unit"] else other.end("n")
                        left[other.start("n"):end] = " " * (end - other.start("n"))
                notes.append({"kind": "written_in_records", "raw": m[0], "detail":
                              f"'{_said(m, key[0])}' is written in {name}: '{line[:160]}'. Check that your sentence is about the same thing."})
    return notes


def _mask_quoted(text: str, left: list[str], parts: list[tuple[int, str]], spoken: list[str], registered: dict[str, Row]) -> None:
    """Accept a number with its unit when the owner's words or a registered record say the same about the same thing."""
    lines: list[str] | None = None
    for sentence, m, offset in _quotes(text):
        start, end = offset + m.start(1), offset + (m.end(2) if m[2] else m.end(1))
        if not "".join(left[start:end]).strip():
            continue
        known = any(quoted_from(sentence, m, source, shared=0 if owner_said(sentence) else 1) for source in spoken) if not m[2] else False
        if not known:
            lines = lines if lines is not None else [line for p in registered for t in with_sheets(Path(p)) for line in _record_lines(t)]
            known = any(quoted_from(sentence, m, line, shared=2) for line in lines)
        if known:
            left[start:end] = " " * (end - start)


def quoted_sources(text: str, root: Path, used: set[str]) -> list[Path]:
    """Records in the folder that hold a rule number the answer repeats, so that they can be registered with the case."""
    found: list[Path] = []
    paths = sorted(all_tables(root), key=lambda p: str(p) not in used)
    for sentence, m, _ in _quotes(text):
        source = next((p for p in paths if any(quoted_from(sentence, m, line, shared=2) for line in _record_lines(p))), None)
        if source and real_file(source) not in found:
            found.append(real_file(source))
    return found


def _document_named(f: Row, by_label: dict[str, Row], sentence: str, span: tuple[int, int], months: list[str]) -> bool:
    """'INV-790' or 'I assume it is X again, as in August' tells the owner which month an amount is from."""
    leaves = [leaf for leaf in _leaves(f, by_label) if "path" in leaf]
    if not leaves or any(leaf["taken"] != "cell" for leaf in leaves):
        return False
    own = {m for leaf in leaves for m in _own_months(leaf)}
    refs = [r for r in month_refs(sentence, months) if not r.is_date]
    if claimed_span(sentence) or any(r.is_range for r in refs):
        return False
    if _ASSUMED.search(sentence) and any(set(r.months) & own for r in refs):
        return True
    beside = attached_months(sentence, *span, refs)
    if beside and own and not set(beside.months) & own:
        return False
    codes = {m[0].casefold() for m in re.finditer(r"\b(?=[\w/-]*[A-Za-z])(?=[\w/-]*\d)[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+\b", sentence)}
    return all(codes & set(re.split(r"[\s,;]+", str(leaf.get("row_text") or "").casefold())) for leaf in leaves)


def all_tables(root: Path) -> list[Path]:
    return [p for d in folders_in(root) for p in tables_in(d)]


def _books_in(root: Path) -> tuple[list[Path], list[str]]:
    """Ledgers and trial balances in the folder, and the accounts in them that hold other people's money."""
    books, held = [], []
    for path in all_tables(root):
        try:
            headers, rows = table(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if is_books(headers):
            books.append(path)
            held += money_held(headers, rows)
    # A trial balance has one row for each account, so it comes before a journal. Opening balances show no result for the period.
    return sorted(books, key=lambda p: (not accounts(*table(p)), "opening" in p.name.casefold())), list(dict.fromkeys(held))


_CASH_WORDS = {
    "paid twice": r"twice|duplicat|repeat|same (?:details|reference|amount)|two (?:payments|bank)|both",
    "below zero": r"below zero|overdr|negative|minus|went under",
    "next payments": r"cover|short|not enough|exceed|more than|less than|next|coming|due",
    "open but paid": r"\bpaid\b|settled|left the bank|cleared|twice",
}


def cash_facts(root: Path) -> list[tuple[str, record_leads.CashFact]]:
    """What the bank statements in a folder show that changes how the business stands, with the file it came from."""
    tables, payments, facts = [], [], []
    alike: dict[tuple[Path, tuple[str, ...]], list[tuple[str, tuple[str, ...], list[Row], dict[int, date]]]] = {}
    # A file that cannot show whether the day comes first is read like the others in the folder.
    usual = date_order([v for p in all_tables(root) for v in _all_date_text(p)])
    for path in all_tables(root):
        try:
            headers, rows = table(path)
            dated, order = file_dates(path)
            skip = set(file_totals(path).left_out)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        kept = [r for r in rows if r["_source_row"] not in skip]
        days = {int(r["_source_row"]): d for r in kept if dated and (d := cell_date(r.get(dated), order or usual))}
        name = path.relative_to(root).as_posix()
        tables.append((name, headers, kept))
        payments += record_leads.bank_payments(headers, kept, days)
        alike.setdefault((path.parent, headers), []).append((name, headers, kept, days))
        facts += [(name, fact) for fact in record_leads.below_zero(headers, kept, days)]
    for same in alike.values():
        facts += record_leads.paid_twice(same)
        facts += record_leads.next_payments(same)
    for name, headers, kept in tables:
        facts += [(name, fact) for fact in record_leads.open_but_paid(headers, kept, payments)]
    return facts


def _cash_not_told(root: Path, period: str, text: str, explained: Any) -> list[Row]:
    """An answer about the whole business must give each cash fact of the period, or say why it does not matter."""
    months = months_in(period)
    reasons = {str(k).casefold(): str(v).strip() for k, v in explained.items()} if isinstance(explained, dict) else {}
    said = [(sentence, {abs(v) for t in re.findall(r"\d+(?:,\d+)*(?:\.\d+)?", sentence) if (v := number(t)) is not None}) for _, sentence in sentences(text)]
    issues: list[Row] = []
    for name, fact in cash_facts(root):
        key = f"{name} {fact.topic}"
        if (months and fact.day and fact.day.isoformat()[:7] not in months or len(reasons.get(key.casefold(), "")) >= 15
                # Two payments of one amount may be given as their total, and a rounded amount is still the amount.
                or any(re.search(_CASH_WORDS[fact.topic], sentence, re.I) and any(abs(v - n * fact.amount) < 1 for v in amounts for n in (1, 2))
                       for sentence, amounts in said)):
            continue
        issues.append({"kind": "cash_fact_not_told", "detail": f"{name}: {fact.text} Tell the owner in plain words, using a figure for the amount. "
                       f"If it does not matter here, add \"differences\": {{\"{key}\": \"the reason\"}}."})
    return issues


def overall_needs(root: Path) -> list[str]:
    """What an answer about overall performance has to say, in words that name the files to use."""
    books, held = _books_in(root)
    profit = "Say whether the period made a profit or a loss"
    if books:
        headers, _ = table(books[0])
        columns = ledger_columns(headers)
        how = (f". Sum {columns[3]} less {columns[2]} over every income and cost account in {books[0].name}, including depreciation and interest, "
               "and call the figure 'Net result'. Write 'profit' or 'loss' in the answer." if columns else f", worked out from {books[0].name}.")
    else:
        how = (". No ledger or trial balance was identified. Recompute any finished management result first. "
               "Report what the statement supports and explain why final net profit cannot be confirmed. "
               "If no usable result exists, say what is missing.")
    cash = ("Say how much of the bank balance is really the owner's: subtract " + ", ".join(held[:4]) + ", which the business holds for others.") if held else (
        "Give the bank balance, less any money held for others.")
    corrected = [f"{trace.text} If that is an income or cost account, also give the profit or loss after correcting it." for _, trace in differences(root) if trace]
    return [profit + how, cash, "Give one priority and its reason, such as 'First, ... because ...'.", *corrected,
            *(f"Tell the owner: {fact.text}" for _, fact in cash_facts(root)), *_budget_needs(root)]


def _budget_needs(root: Path) -> list[str]:
    """The line furthest from its budget, apart from the profit, which every overall answer gives anyway."""
    found = []
    for path in all_tables(root):
        with suppress(OSError, ValueError, KeyError, TypeError):
            headers, rows = table(path)
            skip = set(file_totals(path).left_out)
            for budget, gaps in record_leads.budget_gaps(headers, [r for r in rows if r["_source_row"] not in skip]):
                lines = [f"{name} {amounts}" for name, amounts in gaps if not _PROFIT.search(name)][:3]
                if lines:
                    found.append(f"Compare with {budget} in {path.name}. Furthest away: {'; '.join(lines)}. Name the line, its amount and its budget where it matters, "
                                 "even if the same payment is a finding for another reason.")
    return found[:3]


def overall_problems(text: str, used: list[Row], by_label: dict[str, Row], root: Path) -> list[Row]:
    """'How are we doing?' needs the profit or loss in the books and the owner's own cash."""
    books, held = _books_in(root)
    needs = overall_needs(root)
    issues = []

    def from_books(f: Row) -> bool:
        leaves = [leaf for leaf in _leaves(f, by_label) if "path" in leaf]
        return bool(leaves) and all(leaf["books"] or re.search(
            r"profit|income.?statement|\bp.{0,3}l\b", f"{leaf['file']} {leaf['row_text']}".replace("_", " "), re.I) for leaf in leaves)

    results = [f for f in used if f["kind"] == "amount" and (f.get("result_sign") or _PROFIT.search(f["label"]))]
    stated = [f for f in results if from_books(f)]
    if stated and re.search(r"\b(?:profit|loss|surplus|deficit|broke\s+even)\b", text, re.I):
        if not any(_whole_result(f, by_label) == "" for f in stated):
            issues.append({"kind": "profit_not_whole", "detail": _whole_result(stated[0], by_label)})
    elif not (explains_no_profit(text) and (not books or re.search(r"ledger|trial\s+balance|\bbooks\b", text, re.I))):
        issues.append({"kind": "no_profit_or_loss", "detail": ("This profit figure does not come from the books. " if results else "The answer does not give the profit or loss. ") + needs[0]})
    if held and not any(f.get("minus") and f["minus"][1] and any(_CASH.search(f"{leaf.get('file', '')} {leaf['label']} {leaf.get('row_text', '')}".replace("_", " "))
                                                                 for name in f["minus"][0] for leaf in _leaves(by_label[name], by_label)) for f in used):
        issues.append({"kind": "cash_held_for_others", "detail": needs[1]})
    return issues


def _whole_result(f: Row, by_label: dict[str, Row]) -> str:
    """Say which income or cost accounts a profit figure misses."""
    rows: dict[str, set[int]] = {}
    for leaf in _leaves(f, by_label):
        if "path" in leaf:
            if leaf["row_count"] > len(leaf["rows"]):
                return ""
            # A cost row chosen through its empty credit side is not counted yet.
            lines = {r["_source_row"]: r for r in table(Path(leaf["path"]))[1]}
            rows.setdefault(leaf["path"], set()).update(n for n in leaf["rows"] if any(number(lines[n].get(h)) for h in leaf["measure"].split(" + ")))
    missed = [a for path, chosen in rows.items() for a in left_out_accounts(*table(Path(path)), chosen)]
    if not missed or f.get("why"):
        return ""
    return (f"'{f['label']}' leaves out {', '.join(missed[:8])}{' and others' if len(missed) > 8 else ''}. Include every income and cost account. If one of these is "
            "neither, say so in \"why\" on that figure.")


def _rounds_to(figure: Row, mention: Row) -> bool:
    step = mention["tolerance"] * 2
    return bool(step) and round_fraction(Fraction(figure["exact"]) / Fraction(step), 0) * step in (mention["value"], -mention["value"])


def _due_sources(figures: list[Row], manifest: Row, month: str) -> list[DueSource]:
    """Dates written in the records used here, with the row that explains each one."""
    found = []
    for f in figures:
        if f["kind"] == "date":
            text = f"{f.get('row_text', '')} {f.get('file', '')}" if f.get("path") or f.get("document") else f.get("row_text", "")
            calendar_entry = not f.get("path") and not f.get("document") or _is_calendar(f["file"], ())
            found.append(DueSource(date.fromisoformat(f["result"]), text, f["label"], calendar_entry,
                                   calendar_entry or bool(_DUE_COLUMN.search((f["measure"] or f.get("quote", "")).replace("_", " "))) or "Worked out from" in " ".join(f["notes"]),
                                   bool(month and f.get("rule_month", month) < month)))
    for path in (t for ev in manifest.get("evidence", []) for t in with_sheets(Path(ev["resolved_path"]))):
        try:
            headers, rows = table(path)
            order = date_order([v for p in tables_in(path.parent) for v in _all_date_text(p)])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        columns = list(_columns_with_dates(headers, rows))
        listed = _is_calendar(path.name, headers)
        for row in rows:
            text = " ".join(str(row.get(h) or "") for h in headers)
            # A month such as 2026-07 names a period, not its first day.
            days: dict[date, bool] = {}
            for h in columns:
                if not re.fullmatch(r"\d{4}-\d{2}", str(row.get(h) or "").strip()) and (d := cell_date(row.get(h), order)):
                    days[d] = days.get(d, False) or listed or bool(_DUE_COLUMN.search(h.replace("_", " ")))
            if month:
                days |= {d: True for m in RULE_DAY.finditer(text) if (d := rule_date(m, month))}
            found += [DueSource(d, text[:400], subject(path), listed, is_due) for d, is_due in sorted(days.items())]
    return found


def _is_calendar(name: str, headers: tuple[str, ...]) -> bool:
    return bool(re.search(r"calendar|compliance|filing|due.?date", name, re.I)) or any(
        _plain(h) in {"forperiod", "filing", "obligation", "howoften", "frequency"} for h in headers)


def _due_date_issues(text: str, figures: list[Row], manifest: Row, months: list[str],
                     root: Path, country: str = "") -> tuple[list[Row], list[tuple[int, int]]]:
    """Check each stated date or rule day. Also returns the rule days that a record supports, so their numbers need no other source."""
    if not months:
        return [], []
    year, month = int(months[-1][:4]), int(months[-1][5:])
    period_end = date(year, month, calendar.monthrange(year, month)[1])
    sources = _due_sources(figures, manifest, months[-1])
    known = {s.day for s in sources}
    found: list[tuple[int, int, date]] = []
    usual = date_order([v for p in all_tables(root) for v in _all_date_text(p)])
    stated = {(a, b) for a, b, _ in dates_in(text, order=usual)}
    for start, end, day in dates_in(text, year=year, order=usual):
        if (start, end) not in stated:
            # '7 January' beside a December period means the next January.
            later = [d for y in (year, year + 1) if (d := _with_year(day, y))]
            # A day this year that a record gives, such as the day someone left, is not next year's.
            day = next((d for d in later if d in known), None) or next((d for d in later[:1] if _date_written(root, d)), None) or next((d for d in later if d.month >= int(months[0][5:]) or d.year > year), day)
        found.append((start, end, day))
    proven = []
    for m in RULE_DAY.finditer(text):
        # A date beside the rule is compared with it by the final review.
        if (due := rule_date(m, months[-1])) and not any(
                _beside(text[m.end():start]) if start >= m.end() else _beside(text[end:m.start()]) for start, end, _ in found):
            found.append((m.start(), m.end(), due))
            if due in known:
                proven.append(m.span())
    for m in re.finditer(r"\b(?:by|before|on)\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b(?!\s+(?:of|day|[A-Z]))", text):
        following = rule_date(RULE_DAY.fullmatch(f"{m[1]}th of the following month"), months[-1])  # type: ignore[arg-type]
        if following:
            found.append((m.start(1), m.end(), following))
    official = [DueSource(date.fromisoformat(r["due_date"]), r["obligation"], r["key"], True)
                for month in months[-1:] for r in due_dates(month, country)["due_dates"]] if country else []
    problems = due_date_problems(text, sorted(found), sources, period_end, official)
    for index, item in enumerate(problems):
        about = item.pop("about", None)
        day_said = date.fromisoformat(item.pop("day")) if "day" in item else None
        # A tax or bill whose record gives another day is not due on a day that some other line happens to hold.
        taxes = {t for t in about or () if t.startswith("~")}
        if day_said and taxes and any(s.is_due and s.day != day_said and taxes & topics(f"{s.text} {s.label}") for s in sources):
            continue
        if day_said and (there := _date_written(root, day_said, about)):
            problems[index] = {"kind": "written_in_records", "raw": item["raw"], "detail":
                               f"'{item['raw']}' is written in {there[0]}: '{there[1][:160]}'. Check that your sentence says the same."}
    calendars = sorted({p.name for folder in {root, *(Path(ev["resolved_path"]).parent for ev in manifest.get("evidence", []))}
                        if folder.is_dir() for p in tables_in(folder) if _is_calendar(p.name, ())})
    if calendars:
        for item in problems:
            if item["kind"] == "due_date_without_source":
                item["detail"] += f" The records folder has {', '.join(calendars[:3])}."
    return problems, proven


def _with_year(day: date, year: int) -> date | None:
    try:
        return day.replace(year=year)
    except ValueError:
        return None


def _beside(gap: str) -> bool:
    return bool(gap) and not re.search(r"[.!?]\s|\n", gap) and joined(gap)


_DOCUMENT_NUMBER = re.compile(r"\b(?:invoices?|bills?|receipts?|vouchers?|orders?|cheques?|challans?)\s+(?:(?:nos?\.?|numbers?)\s+)?#?(\d{3,}(?:\s*(?:,|and|&)\s*\d{3,})*)(?![\d,.]*\d)", re.I)
_NUMBER_COLUMN = re.compile(r"invoice|bill|receipt|voucher|order|cheque|challan|\bno\b|number|\bref|document|\bid\b", re.I)


def _registered_tables(paths: list[Path]) -> list[Path]:
    return [t for p in paths if p.suffix.lower() in _TABLE_FILES and p.is_file() for t in with_sheets(p)]


def _mask_account_codes(text: str, paths: list[Path]) -> str:
    """Blank out 'account 4000' or 'accounts 2100 + 2110' when a registered ledger has those account codes."""
    found = list(re.finditer(r"\b(?:accounts?|a/c)\s+(?:(?:nos?\.?|codes?)\s+)?\(?(\d{3,}(?:\s*(?:,|\+|/|and|&)\s*\d{3,})*)(?![\d,.]*\d)", text, re.I))
    if not found:
        return text
    codes: set[str] = set()
    for path in _registered_tables(paths):
        with suppress(OSError, ValueError, KeyError, TypeError):
            codes |= {code for code, *_ in accounts(*table(path))}
    for m in reversed(found):
        for n in re.finditer(r"\d+", m[1]):
            if n[0] in codes:
                text = text[:m.start(1) + n.start()] + " " * len(n[0]) + text[m.start(1) + n.end():]
    return text


def _mask_list_marks(text: str) -> str:
    """Blank out the marks of a list written in a line, '(1) ... (2) ...', which are not quantities."""
    marks = list(re.finditer(r"(?<![\w(])\((\d)\)(?=\s+[A-Za-z])", text))
    if len(marks) > 1 and [int(m[1]) for m in marks] == list(range(1, len(marks) + 1)):
        for m in marks:
            text = text[:m.start()] + "   " + text[m.end():]
    return text


def _number_forms(code: str) -> set[str]:
    """How people say a document number: 'SPP/26-27/0375' is bill 375. The year in the middle is not its number."""
    ends = re.search(r"\d+$", code)
    return {code, *((ends[0], ends[0].lstrip("0")) if ends else ())}


def _mask_plain_numbers(text: str, paths: list[Path]) -> str:
    """Blank out 'invoice 1001' when a registered record has that number in a document column."""
    text = _mask_list_marks(_mask_account_codes(text, paths))
    found = list(_DOCUMENT_NUMBER.finditer(text))
    if not found:
        return text
    known: set[str] = set()
    for path in _registered_tables(paths):
        with suppress(OSError, ValueError, KeyError, TypeError):
            headers, rows = table(path)
            known |= {n for h in headers if _NUMBER_COLUMN.search(h.replace("_", " ")) for r in rows for n in _number_forms(str(r.get(h) or "").strip())}
    known |= {n for p in paths for n in _number_forms(p.stem)}
    for m in found:
        for n in re.finditer(r"\d+", m[1]):
            if n[0] in known:
                text = text[:m.start(1) + n.start()] + " " * len(n[0]) + text[m.start(1) + n.end():]
    return text


def mask_record_references(text: str, paths: list[Path]) -> str:
    """Blank out document references, such as INV-1047, only when a registered record contains them."""
    tokens = list(re.finditer(r"(?<![\w/-])(?=[\w/-]*[A-Za-z])(?=[\w/-]*\d)[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+(?![\w-])", text))
    text = _mask_plain_numbers(text, paths)
    if not tokens:
        return text
    wanted = {m[0].casefold() for m in tokens}
    found: set[str] = set()
    for path in paths:
        if path.suffix.lower() in {".csv", ".tsv", ".json", ".jsonl", ".txt"} and path.is_file() and path.stat().st_size <= 4 * 1024 * 1024:
            body = read_text_auto(path)[0].casefold()
            found |= {t for t in wanted - found if re.search(rf"(?<![\w/-]){re.escape(t)}(?![\w-])", body)}
    for path in _registered_tables([p for p in paths if p.suffix.lower() == ".xlsx"]):
        if wanted - found:
            with suppress(OSError, ValueError, KeyError, TypeError):
                headers, rows = table(path)
                body = "\n".join(str(r.get(h) or "") for r in rows for h in headers).casefold()
                found |= {t for t in wanted - found if re.search(rf"(?<![\w/-]){re.escape(t)}(?![\w-])", body)}
    for m in reversed(tokens):
        if m[0].casefold() in found:
            text = text[:m.start()] + " " * len(m[0]) + text[m.end():]
    return text
