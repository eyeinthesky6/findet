"""Calculate the figures behind an owner answer from the original rows, and recheck them at review.

quick_answer.py saves the request and its results. review_report.py recalculates the same request from the
registered originals, so a changed source, an edited file or a figure without a source cannot pass.
"""
from __future__ import annotations

import ast
import calendar
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from answer_wording import (
    RULE_DAY, DueSource, MonthRef, attached_months, claim_problems, claimed_span, due_date_problems, label_words,
    month_refs, month_words, names_mentioned, other_label, owner_said, rule_date, says_missing, sentences, share_problem, sum_problems,
)
from due_dates import dates_in, due_dates, joined
from finmath import CURRENCY_CODE_PATTERN, FinDataError, parse_decimal, quantize_money, read_text_auto, round_fraction, sha256_file
from map_table import _read_raw_table

CHECK = "answer_figures"
UNSTATED = "NOT STATED"
KINDS = ("amount", "count", "percent", "date")
Row = dict[str, Any]
_KEYS = {"label", "from", "sum", "count", "column", "row", "where", "by", "calc", "assume", "why", "rule",
         "value", "kind", "decimals", "date_order", "gap"}
_TOTAL_ROW = re.compile(r"(?:grand\s+|sub.?\s*|net\s+)?totals?\s*:?", re.I)
# Unpaid leave in a payroll register is not an open list of bills.
_OPEN_LIST = re.compile(r"outstanding|overdue|settled|unpaid(?!\s+leave)|\bage?ing\b", re.I)
_OTHER_DATE = re.compile(r"due|join|left|last|birth|expir|valid|start|end|promis|required", re.I)
_NUMERIC_DATE = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")
_NAMED_DATE = re.compile(r"(\d{1,2})[-\s]([A-Za-z]{3})[a-z]*[-\s](\d{4})")
_WORD_NUMBERS = {w: i for i, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"], 1)}
# Unit conversions only. Any other number is a figure and needs its own source.
_CALENDAR_NUMBERS = {Fraction(n) for n in (1, 2, 7, 12, 24, 28, 29, 30, 31, 52, 60, 100, 365, 366)}
_ASSUMED = re.compile(r"\bassum|\bestimat|\bsuppos|\bforecast|\bexpect|\bif\b", re.I)
_CHANGE = re.compile(r"\b(?:gr[eo]w\w*|r[io]se\w*|risen|f[ae]ll\w*|drop\w*|increas\w*|decreas\w*|declin\w*|chang\w*|up|down)\b", re.I)
# Balances, prices and limits hold at a date. They are not totals for a period.
_AS_AT = re.compile(r"balance|closing|opening|outstanding|\brate|price|\bfee\b|\blimit\b|budget|\bplan|annual|yearly|\bdue\b", re.I)
_NAME_COLUMN = re.compile(r"(?:.*[ _])?(?:name|customer|client|supplier|vendor|party|employee|driver|payee)(?:[ _]name)?", re.I)
_DOLLARS = frozenset({"USD", "AUD", "CAD", "NZD", "SGD", "HKD", "TWD", "JMD", "TTD", "FJD", "BBD", "BSD", "BZD", "NAD", "LRD"})
_CURRENCY_MARKS = {"\u20b9": frozenset({"INR"}), "$": _DOLLARS, "\u20ac": frozenset({"EUR"}), "\u00a3": frozenset({"GBP"}),
                   "\u00a5": frozenset({"JPY", "CNY"}), "rs": frozenset({"INR", "PKR", "LKR", "NPR", "MUR"})}
_CELL_MARK = re.compile(rf"([\u20b9$\u20ac\u00a3\u00a5])|(?<![A-Za-z])(Rs)\b|(?<![A-Za-z])({CURRENCY_CODE_PATTERN})(?![A-Za-z])", re.I)
_HEADING_MARK = re.compile(r"([\u20b9$\u20ac\u00a3\u00a5])|(?<![A-Za-z])(Rs)(?![A-Za-z])|(?<![A-Za-z])"
                           r"(INR|USD|EUR|GBP|AED|SAR|QAR|OMR|KWD|BHD|SGD|AUD|CAD|NZD|HKD|JPY|CNY|CHF|ZAR|MYR|THB)(?![A-Za-z])")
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


@lru_cache(maxsize=128)
def _load(path: str, digest: str) -> tuple[tuple[str, ...], tuple[Row, ...]]:
    raw = _read_raw_table(Path(path), skip_rows=0)
    return tuple(str(h) for h in raw["headers"]), tuple(raw["records"])


def table(path: Path) -> tuple[tuple[str, ...], tuple[Row, ...]]:
    return _load(str(path), sha256_file(path))


def number(raw: Any) -> Decimal | None:
    try:
        return parse_decimal(str(raw).strip(), "cell")
    except (FinDataError, TypeError, ValueError):
        return None


def date_order(values: list[str]) -> str:
    """Return the day-month order only when the values prove it."""
    pairs = [(int(m[1]), int(m[2])) for v in values if (m := _NUMERIC_DATE.fullmatch(v))]
    day_first, month_first = any(a > 12 for a, _ in pairs), any(b > 12 for _, b in pairs)
    return "" if day_first == month_first else ("dmy" if day_first else "mdy")


def cell_date(raw: Any, order: str) -> date | None:
    text = str(raw).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T].*)?", text):
            return date.fromisoformat(text[:10])
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return date.fromisoformat(text + "-01")
        if m := _NAMED_DATE.fullmatch(text):
            return date(int(m[3]), [a.casefold() for a in calendar.month_abbr].index(m[2].casefold()), int(m[1]))
        if (m := _NUMERIC_DATE.fullmatch(text)) and order:
            day, month = (m[1], m[2]) if order == "dmy" else (m[2], m[1])
            return date(int(m[3]), int(month), int(day))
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


def file_dates(path: Path, order: str = "") -> tuple[str, str]:
    """Return the first column that dates the transactions and the proven day-month order."""
    headers, rows = table(path)
    columns = _columns_with_dates(headers, rows)
    proven = order or date_order([v for values in columns.values() for v in values])
    return next((h for h in columns if not _OTHER_DATE.search(h)), ""), proven


def tables_in(folder: Path) -> list[Path]:
    return [p for p in sorted(folder.iterdir())
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".")
            and p.suffix.lower() in {".csv", ".tsv", ".xlsx", ".json", ".jsonl"} and p.stat().st_size <= 4 * 1024 * 1024][:80]


def file_months(path: Path, order: str = "") -> Counter[str]:
    column, proven = file_dates(path, order)
    if not column:
        return Counter()
    _, rows = table(path)
    return Counter(f"{d:%Y-%m}" for r in rows if (d := cell_date(r.get(column), proven)))


def source_months(path: Path) -> list[str]:
    """Months a file covers. An undated file takes the main month of the dated files beside it."""
    own = file_months(path)
    if own:
        return sorted(own)
    beside: Counter[str] = Counter()
    order = date_order([v for p in tables_in(path.parent) for v in _all_date_text(p)])
    for other in tables_in(path.parent):
        try:
            beside.update(file_months(other, order))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not beside:
        return []
    month, seen = beside.most_common(1)[0]
    return [month] if seen * 2 > sum(beside.values()) else []


@lru_cache(maxsize=256)
def _date_text(path: str, digest: str) -> tuple[str, ...]:
    return tuple(v for values in _columns_with_dates(*_load(path, digest)).values() for v in values)


def _all_date_text(path: Path) -> tuple[str, ...]:
    try:
        return _date_text(str(path), sha256_file(path))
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
        if wanted in ("last", "first"):
            chosen = [chosen[-1 if wanted == "last" else 0]] if chosen else []
        else:
            numbers = {int(n) for n in (wanted if isinstance(wanted, list) else [wanted]) if str(n).isdigit()}
            chosen = [r for r in chosen if r["_source_row"] in numbers]
            if not numbers or len(chosen) != len(numbers):
                raise FinDataError(f"{source} has no data row {wanted}. Count the heading as row 1.")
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
    headers, rows = _load(path, digest)
    seen = {_codes(m) for h in headers if (m := _HEADING_MARK.search(h.replace("_", " ")))}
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
    text = " ".join([*headers, *(str(v) for r in rows for k, v in r.items() if not k.startswith("_"))])
    marks = {code for m in _HEADING_MARK.finditer(text) for code in _codes(m)}
    if currency not in marks and _CURRENCY_WORDS.get(currency, "\n") not in text.casefold():
        raise FinDataError(f"{path.name} does not state {currency}. Name a record that does in \"currency_from\", or set \"currency\" to \"not stated\".")
    return path


def _check_currency(entry: Row, group: list[Row], columns: list[str], headers: tuple[str, ...], currency: str,
                    named: Path | None) -> None:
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
    inside = _file_currencies(str(path), sha256_file(path))
    if len(inside) == 1:
        if currency not in next(iter(inside)):
            raise FinDataError(f"{path.name} shows {_code_name(next(iter(inside)))}, not {currency}. Correct \"currency\".")
        return
    beside: dict[frozenset[str], Path] = {}
    if not inside:
        for other in tables_in(path.parent):
            try:
                for mark in _file_currencies(str(other), sha256_file(other)):
                    beside.setdefault(mark, other)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    if len(beside) == 1 and currency in next(iter(beside)):
        source = next(iter(beside.values()))
        entry.update(currency_path=str(source))
        entry["notes"].append(f"{path.name} shows no currency. {currency} is taken from {source.name} in the same folder.")
        return
    raise FinDataError(f"nothing in {path.name} shows that {', '.join(columns)} is in {currency}. Add \"currency_from\" with the name of a record that "
                       "states it, or set \"currency\" to \"not stated\".")


def _code_name(mark: frozenset[str]) -> str:
    return "USD" if "USD" in mark else "INR" if "INR" in mark else sorted(mark)[0]


def _find(source: str, root: Path) -> Path:
    path = Path(source)
    path = (path if path.is_absolute() else root / path).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        inside = [*tables_in(root), *(p for d in sorted(root.iterdir()) if d.is_dir() and not d.is_symlink()
                                      and not d.name.startswith(".") for p in tables_in(d))]
        same = [p for p in inside if p.name.casefold() == source.casefold()]
        if len(same) != 1:
            names = ", ".join(p.relative_to(root).as_posix() for p in (same or inside)[:60])
            raise FinDataError(f"{'Choose one file' if same else f'No file {source!r} in the records folder'}. "
                               f"Files there: {names or 'none, check the folder'}.")
        path = same[0].resolve()
    return path


def _from_file(item: Row, root: Path, order: str, month: str = "", currency: str = UNSTATED, named: Path | None = None) -> list[Row]:
    path = _find(str(item["from"]), root)
    headers, rows = table(path)
    dated, proven = file_dates(path, str(item.get("date_order") or order or ""))
    if not proven:
        proven = date_order([v for p in tables_in(path.parent) for v in _all_date_text(p)])
    totals = [r for r in rows if any(_TOTAL_ROW.fullmatch(str(r.get(h) or "").strip()) for h in headers[:8])]
    usable = tuple(r for r in rows if r not in totals)
    chosen = _select(item, headers, rows if "row" in item else usable, proven, path.name)
    notes = []
    if totals and "row" not in item:
        notes.append(f"Left out total line in row {', '.join(str(r['_source_row']) for r in totals)}.")

    date_columns = _columns_with_dates(headers, rows)
    by_date = "row" in item or any(_column(c, headers, path.name) in date_columns for c in (item.get("where") or {}))
    name_column = _name_column(headers, rows)
    chosen_by = " ".join(f"{k} {v}" for k, v in (item.get("where") or {}).items())
    money = str(item.get("kind") or "amount") == "amount"

    def made(label: str, group: list[Row], **extra: Any) -> Row:
        days = sorted({f"{d:%Y-%m}" for r in group if dated and (d := cell_date(r.get(dated), proven))})
        return {"label": label, "path": str(path), "file": path.name, "rows": [r["_source_row"] for r in group][:40],
                "row_count": len(group), "names": list(dict.fromkeys(str(r.get(name_column) or "").strip() for r in group))[:4] if name_column else [],
                "row_text": " ".join(str(r.get(h) or "") for r in group[:3] for h in headers)[:400], "chosen_by": chosen_by, "dated": bool(dated),
                "by_date": by_date, "row_months": days, "open_list": any(_OPEN_LIST.search(h.replace("_", " ")) for h in headers),
                "notes": list(notes), **extra}

    groups: dict[str, list[Row]] = {str(item["label"]): chosen}
    if "by" in item:
        column = _column(item["by"], headers, path.name)
        groups = {}
        for r in chosen:
            groups.setdefault(f"{item['label']} / {str(r.get(column) or '').strip() or '(blank)'}", []).append(r)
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
            if money:
                _check_currency(entry, group, columns, headers, currency, named)
            if repeats:
                entry["notes"].append(f"Rows {', '.join(map(str, repeats[:10]))} are identical. Check for a double entry.")
        elif "count" in item:
            if str(item["count"]) == "rows":
                size = len(group)
            else:
                column = _column(item["count"], headers, path.name)
                size = len({text for r in group if (text := str(r.get(column) or "").strip())})
            entry = made(label, group, value=Fraction(size), kind="count", missing_rows=[], measure=str(item["count"]), taken="count")
        else:
            cell = _cell(item, group, headers, path.name, proven, month)
            column = _column(item["column"], headers, path.name) if "column" in item else ""
            note = cell.pop("note", "")
            entry = made(label, group, missing_rows=[], measure=column, taken="cell", **cell)
            entry["notes"] += [note] if note else []
            if money and entry["kind"] == "amount" and column:
                _check_currency(entry, group, [column], headers, currency, named)
            elif money and entry["kind"] == "amount" and (mark := re.search(
                    rf"({_CELL_MARK.pattern})\.?\s*{re.escape(str(item['value']))}(?![\d,.]*\d)", " ".join(str(group[0].get(h) or "") for h in headers), re.I)):
                codes = _codes(_CELL_MARK.search(mark[0]))  # type: ignore[arg-type]
                if currency not in codes:
                    raise FinDataError(f"{path.name} gives {item['value']} in {_code_name(codes)}, not {currency}.")
        result.append(entry)
    if "by" in item:
        result.sort(key=lambda e: -abs(e["value"]) if isinstance(e["value"], Fraction) else 0)
    return result


def _cell(item: Row, group: list[Row], headers: tuple[str, ...], source: str, order: str, month: str = "") -> Row:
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
        if stated is None and (rule := RULE_DAY.search(raw)):
            if month and (day := rule_date(rule, month)):
                late_march = " For tax deducted in March the recorded rule is 30 April. Check which applies." if (
                    month.endswith("-03") and re.search(r"\btds\b", " ".join(str(v) for v in row.values()), re.I)) else ""
                return {"value": day, "kind": "date", "note": f"Worked out from '{raw[:80]}' for {month}.{late_march}"}
            raise FinDataError(f"'{raw[:80]}' in {source} gives no valid date for {month or 'this period'}.")
        if not raw:
            raise FinDataError(f"{item['column']} is blank in row {row['_source_row']} of {source}. Say the figure is missing.")
        if _NUMERIC_DATE.fullmatch(raw):
            raise FinDataError(f"'{raw}' may be day-first or month-first. Add \"date_order\": \"dmy\" or \"mdy\" after checking.")
    else:
        raw = " ".join(str(row.get(h) or "") for h in headers)
    if stated is None:
        raise FinDataError(f"Row {row['_source_row']} of {source} is text. Add \"value\" with the number written there.")
    written = {number(t) for t in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", raw)}
    if stated not in written:
        raise FinDataError(f"Row {row['_source_row']} of {source} does not contain {item['value']}.")
    return {"value": Fraction(stated), "kind": "amount"}


def _name_column(headers: tuple[str, ...], rows: tuple[Row, ...]) -> str:
    """The column that names the person or company on each row."""
    for header in headers:
        if _NAME_COLUMN.fullmatch(header):
            filled = [str(r.get(header) or "").strip() for r in rows if str(r.get(header) or "").strip()]
            if filled and sum(1 for v in filled if re.search(r"[A-Za-z]{3}", v) and not re.search(r"\d", v)) * 2 > len(filled):
                return header
    return ""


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


def _arithmetic(node: ast.AST, names: dict[str, Fraction]) -> Fraction:
    if isinstance(node, ast.Expression):
        return _arithmetic(node.body, names)
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        value = Fraction(str(node.value))
        if value not in _CALENDAR_NUMBERS:
            raise FinDataError(f"The number {node.value} in the arithmetic has no source. Give it its own figure with "
                               "\"from\" and a row, or \"assume\" and \"why\".")
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _arithmetic(node.operand, names)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left, right = _arithmetic(node.left, names), _arithmetic(node.right, names)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            for side, value in ((node.left, left), (node.right, right)):
                if value != 1 and not any(isinstance(n, ast.Name) for n in ast.walk(side)):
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


def shown(entry: Row, currency: str) -> str:
    """Write a figure the way an owner reads it."""
    if entry["kind"] == "date":
        day = date.fromisoformat(entry["result"])
        return f"{day.day} {calendar.month_name[day.month]} {day.year}"
    value = Decimal(entry["result"])
    sign = "-" if value < 0 else ""
    if entry["kind"] != "amount":
        return sign + _number_text(value) + ("%" if entry["kind"] == "percent" else "")
    symbol = {"INR": "₹", UNSTATED: ""}.get(currency, currency + " ")
    return f"{sign}{symbol}{_number_text(value, currency)}"


def working(entry: Row, by_label: dict[str, Row], currency: str) -> str:
    """Say where a figure came from, so a wrong row, column or division can be seen."""
    if entry.get("calc"):
        text = str(entry["calc"])
        inputs = "; ".join(f"{name} = {shown(by_label[name], currency)}" for name in entry["uses"] if name in by_label)
        return f"{text}, where {inputs}"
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
    template = re.sub(r"(?m)^\s*#{1,6}\s+", "", re.sub(r"\*\*([^*\n]+)\*\*", r"\1", template)).strip()
    text, position = "", 0
    unknown: list[str] = []
    placed: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\{([^{}\n]+)\}", template):
        text += template[position:m.start()]
        position = m.end()
        key = names.get(m[1].strip().casefold())
        value = "[figure missing]" if key is None else shown(by_label[key], currency)
        if key is None:
            unknown.append(m[1])
        else:
            placed.append((len(text), len(text) + len(value), key))
        text += value
    text += template[position:] + "\n"
    if currency == UNSTATED and not re.search(r"\bcurrency\b", text, re.I) and any(f["kind"] == "amount" for f in by_label.values()):
        text += "The records do not state a currency, so amounts are shown as plain numbers.\n"
    return text, unknown, placed


def calculate(items: list[Row], root: Path, *, currency: str, period: str, question: str = "",
              order: str = "", currency_from: str = "") -> tuple[list[Row], list[Row]]:
    """Return every figure that can be calculated and every problem, each with the change that fixes it."""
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
        if kind in ("percent", "count") and value and not Decimal(entry["result"]):
            more = next((n for n in range(1, 5) if round_fraction(value, n)), 0)
            return problem(entry["label"], "is not zero but would be shown as 0" + ("%" if kind == "percent" else "") + ". "
                           + (f"Add \"decimals\": {more}." if more else "Say it is close to zero instead of giving a number."), "rounds_to_zero")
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
        if "calc" in item:
            waiting.append(item)
            continue
        try:
            if "assume" in item:
                value = number(item["assume"])
                if value is None or not str(item.get("why") or "").strip():
                    raise FinDataError("give \"assume\" a number and \"why\" a reason.")
                keep(item, {"label": label, "value": Fraction(value), "kind": "amount", "assumed": True, "notes": []})
            elif "rule" in item:
                known = {r["key"]: r for r in due_dates(months[-1])["due_dates"]} if months else {}
                if item["rule"] not in known:
                    raise FinDataError(f"FinDet has no sourced due date called '{item['rule']}'. It has: {', '.join(known) or 'none'}. "
                                       "Use the company's own calendar file and row.")
                rule = known[item["rule"]]
                keep(item, {"label": label, "value": date.fromisoformat(rule["due_date"]), "kind": "date", "row_text": rule["obligation"],
                            "notes": [rule["rule"], rule["source_limit"]]})
            elif item.get("from") == "question":
                stated = number(item.get("value"))
                said = {number(t) for t in re.findall(r"\d[\d,]*(?:\.\d+)?", question)}
                said |= {Decimal(n) for w, n in _WORD_NUMBERS.items() if re.search(rf"\b{w}\b", question, re.I)}
                if stated is None or stated not in said:
                    raise FinDataError("the owner's question does not contain that number.")
                keep(item, {"label": label, "value": Fraction(stated), "kind": "amount", "from_owner": True, "notes": []})
            elif "from" in item:
                for entry in _from_file(item, root, order, months[-1] if months else "", currency, named):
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
                outcome, calc = _arithmetic(tree, values), re.sub(r"[{}]", "", str(item["calc"]))
                wanted = str(item.get("kind") or "amount")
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
                keep(item, {"label": item["label"], "value": outcome, "kind": "amount", "uses": sorted(set(names.values())), "notes": [],
                            "calc": calc, "above": above, "below": below, "assumed": any(s.get("assumed") for s in sources),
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


def evidence_period(path: Path) -> str:
    months = source_months(path)
    return months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}" if months else "Not dated"


def _leaves(entry: Row, by_label: dict[str, Row]) -> list[Row]:
    if entry.get("uses"):
        return [leaf for name in entry["uses"] if name in by_label for leaf in _leaves(by_label[name], by_label)]
    return [entry]


def _out_of_period(entry: Row, periods: dict[str, str], months: list[str]) -> set[str]:
    """Months behind a figure when none of its rows, or none of its file, belongs to the reviewed period."""
    if not months or "path" not in entry:
        return set()
    covered = months_in(periods.get(entry["path"], ""))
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
        if ("path" not in leaf or leaf["kind"] == "date" or leaf["open_list"] or _AS_AT.search(f"{leaf['measure']} {leaf['label']}".replace("_", " "))
                or leaf["taken"] == "cell" and (leaf["dated"] or not leaf["measure"])):
            continue
        months = leaf["row_months"] if leaf["dated"] and leaf["by_date"] else source_months(Path(leaf["path"]))
        if months:
            # payroll_jul.csv and payroll_aug.csv hold the same measure.
            stem = re.sub(r"\d+|" + "|".join(calendar.month_abbr[1:]) + r"|[\W_]+", "", Path(leaf["file"]).stem, flags=re.I)
            result.setdefault((stem.casefold(), leaf["measure"]), set()).update(months)
    return result


def _month_problem(entry: Row, by_label: dict[str, Row], periods: dict[str, str], period: str, sentence: str, span: tuple[int, int]) -> str:
    """Compare the months behind a figure with the month or period the sentence gives it."""
    months = months_in(period)
    refs = month_refs(sentence, months)
    leaves = _leaves(entry, by_label)
    outside = [_out_of_period(leaf, periods, months) for leaf in leaves]
    beside = attached_months(sentence, *span, refs)
    if wrong := set().union(*outside):
        # A figure that also uses the reviewed month compares two months, so naming the other one anywhere is enough.
        whole = all(o or "path" not in leaf for o, leaf in zip(outside, leaves))
        named = (set(beside.months) if beside else set()) if whole else {m for r in refs for m in r.months}
        if unnamed := wrong - named:
            return (f"comes from {', '.join(sorted(unnamed))}, not {period}. Use the {period} records, or put that month beside the amount, "
                    f"such as '{calendar.month_name[int(min(unnamed)[5:])]} ... was ...'.")
        if whole:
            return ""
    covered = _covered(entry, by_label) if len(months) > 1 or claimed_span(sentence) or beside and beside.is_range else {}
    if not covered or entry.get("assumed"):
        return ""
    plain: list[MonthRef] = [r for r in refs if not r.is_date]
    beside = attached_months(sentence, *span, plain)
    span_months = claimed_span(sentence)
    held = set.intersection(*covered.values())
    if span_months > len(held):
        return (f"covers only {month_words(held) or 'part of the period'}, not the {'full year' if span_months == 12 else 'quarter'}. "
                "Name the months it covers.")
    needed = set(beside.months) if beside else set(months) if len(months) > 1 and not span_months else set()
    if beside and beside.is_range and "-" in str(entry.get("calc", "")) and _CHANGE.search(sentence):
        # 'Grew 5% from July to September' compares the first month with the last.
        needed = {min(needed), max(needed)}
    if (missing := needed - held) and not says_missing(sentence, missing, plain):
        return (f"covers {month_words(held) or 'different months for each part'}, but not {month_words(missing)}. Add the missing records, "
                "name only the months covered, or say in the same sentence which months are missing.")
    return ""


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
    label = other_label(before, f["label"], rivals)
    if label and not (own - label_words(label)) & label_words(f"{before} {after}"):
        return {"kind": "wrong_name", "detail": f"the sentence calls this '{label}', but it is the figure '{f['label']}'. "
                f"Use {{{label}}}, or name it as what it is."}
    if f.get("path") and len(f["names"]) == 1 and f["names"][0]:
        headers, rows = table(Path(f["path"]))
        column = _name_column(headers, rows)
        known = [n for r in rows if (n := str(r.get(column) or "").strip()) and re.search(r"[A-Za-z]{3}", n)]
        named = names_mentioned(f"{before} {after}", known) or names_mentioned(sentence[:start], known)[-1:]
        if named and f["names"][0] not in named:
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
            notes.append(f"{label}: no word of this name is in the sentence that uses it. Check that the sentence says what the figure is.")
    return notes


def review(doc: Row, manifest: Row, text: str, mentions: list[Row]) -> tuple[list[Row], str]:
    """Recalculate the saved request and check how the answer uses it. Returns problems and the text left to check."""
    issues: list[Row] = []
    request = doc["request"]
    currency, months = doc["currency"], months_in(doc["period"])
    registered = {ev["resolved_path"]: ev for ev in manifest.get("evidence", [])}
    figures, problems = calculate(request["figures"], Path(request["records"]), currency=currency, period=doc["period"],
                                  question=request["question"], order=request.get("date_order", ""), currency_from=request.get("currency_from", ""))
    issues.extend(problems)
    if [{k: f.get(k) for k in ("label", "kind", "result")} for f in figures] != [
            {k: f.get(k) for k in ("label", "kind", "result")} for f in doc["figures"]]:
        issues.append({"kind": "figures_changed", "detail": "The saved figures differ from the original rows. Run the same command again."})
    if unknown := sorted({Path(p).name for f in figures for p in (f.get("path"), f.get("currency_path")) if p and p not in registered}):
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
    for index, item in enumerate(used):
        raw, same, (start, end) = item["raw"], item["same"], item["span"]
        offset, sentence = place(start)
        beside = [u["span"] for u in (used[index - 1:index] + used[index + 1:index + 2]) if place(u["span"][0])[0] == offset]
        previous = max((b - offset for _, b in beside if b <= start), default=0)
        following = min((a - offset for a, _ in beside if a >= end), default=len(sentence))
        at = (start - offset, end - offset)
        name = same[0]["label"]
        months_wrong = [_month_problem(f, by_label, periods, doc["period"], sentence, at) for f in same]
        if all(months_wrong):
            issues.append({"kind": "wrong_month", "raw": raw, "detail": f"'{raw}' ({name}) {months_wrong[0]}"})
        if all(f.get("assumed") for f in same) and not _ASSUMED.search(sentence):
            issues.append({"kind": "undisclosed_assumption", "raw": raw, "detail":
                           f"'{raw}' ({name}) rests on an assumption. Say so in the same sentence, for example 'assuming ...'."})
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
    for offset, sentence in parts:
        inside = [m for m in mentions if offset <= m["span"][0] < offset + len(sentence)]
        local = [{**m, "span": (m["span"][0] - offset, m["span"][1] - offset)} for m in inside]
        issues.extend({"kind": "sum_in_words", "detail": problem} for problem in sum_problems(sentence, local))
        items = [{"figure": leaf, "start": u["span"][0] - offset, "end": u["span"][1] - offset} for u in used
                 if offset <= u["span"][0] < offset + len(sentence) for f in u["same"] for leaf in _leaves(f, by_label)]
        issues.extend(claim_problems(sentence, items))
    flat = re.sub(r"\s+", " ", text).casefold()
    for f in figures:
        if f.get("gap") and re.sub(r"\s+", " ", f["gap"]).casefold() not in flat:
            issues.append({"kind": "undisclosed_gap", "detail":
                           f"Figure '{f['label']}' leaves out rows with no amount. Put these words in the answer: {f['gap']}"})
    if currency == UNSTATED and any(f["kind"] == "amount" for u in used for f in u["same"]) and not re.search(r"\bcurrency\b", text, re.I):
        issues.append({"kind": "unstated_currency", "detail": "Tell the owner that the records do not state a currency."})
    dates, proven = _due_date_issues(text, figures, manifest, months, Path(request["records"]))
    issues.extend(dates)
    for start, end in proven:
        left[start:end] = " " * (end - start)
    return issues, "".join(left)


def _rounds_to(figure: Row, mention: Row) -> bool:
    step = mention["tolerance"] * 2
    return bool(step) and round_fraction(Fraction(figure["exact"]) / Fraction(step), 0) * step in (mention["value"], -mention["value"])


def _due_sources(figures: list[Row], manifest: Row, month: str) -> list[DueSource]:
    """Dates written in the records used here, with the row that explains each one."""
    found = []
    for f in figures:
        if f["kind"] == "date":
            text = f"{f.get('row_text', '')} {f.get('file', '')}" if f.get("path") else f.get("row_text", "")
            found.append(DueSource(date.fromisoformat(f["result"]), text, f["label"], not f.get("path") or _is_calendar(f["file"], ())))
    for ev in manifest.get("evidence", []):
        path = Path(ev["resolved_path"])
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
            days = {d for h in columns if not re.fullmatch(r"\d{4}-\d{2}", str(row.get(h) or "").strip()) and (d := cell_date(row.get(h), order))}
            if month:
                days |= {d for m in RULE_DAY.finditer(text) if (d := rule_date(m, month))}
            found += [DueSource(d, text[:400], path.stem, listed) for d in sorted(days)]
    return found


def _is_calendar(name: str, headers: tuple[str, ...]) -> bool:
    return bool(re.search(r"calendar|compliance|filing|due.?date", name, re.I)) or any(
        _plain(h) in {"forperiod", "filing", "obligation", "howoften", "frequency"} for h in headers)


def _due_date_issues(text: str, figures: list[Row], manifest: Row, months: list[str],
                     root: Path) -> tuple[list[Row], list[tuple[int, int]]]:
    """Check each stated date or rule day. Also returns the rule days that a record supports, so their numbers need no other source."""
    if not months:
        return [], []
    year, month = int(months[-1][:4]), int(months[-1][5:])
    period_end = date(year, month, calendar.monthrange(year, month)[1])
    sources = _due_sources(figures, manifest, months[-1])
    known = {s.day for s in sources}
    found: list[tuple[int, int, date]] = []
    stated = {(a, b) for a, b, _ in dates_in(text)}
    for start, end, day in dates_in(text, year=year):
        if (start, end) not in stated:
            # '7 January' beside a December period means the next January.
            later = [d for y in (year, year + 1) if (d := _with_year(day, y))]
            day = next((d for d in later if d in known), next((d for d in later if d.month >= int(months[0][5:]) or d.year > year), day))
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
    problems = due_date_problems(text, sorted(found), sources, period_end)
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


def mask_record_references(text: str, paths: list[Path]) -> str:
    """Blank out document references, such as INV-1047, only when a registered record contains them."""
    tokens = list(re.finditer(r"(?<![\w/-])(?=[\w/-]*[A-Za-z])(?=[\w/-]*\d)[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+(?![\w-])", text))
    if not tokens:
        return text
    wanted = {m[0].casefold() for m in tokens}
    found: set[str] = set()
    for path in paths:
        if path.suffix.lower() in {".csv", ".tsv", ".json", ".jsonl", ".txt"} and path.is_file() and path.stat().st_size <= 4 * 1024 * 1024:
            body = read_text_auto(path)[0].casefold()
            found |= {t for t in wanted - found if re.search(rf"(?<![\w/-]){re.escape(t)}(?![\w-])", body)}
    for m in reversed(tokens):
        if m[0].casefold() in found:
            text = text[:m.start()] + " " * len(m[0]) + text[m.end():]
    return text
