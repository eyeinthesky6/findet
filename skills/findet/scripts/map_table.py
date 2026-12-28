#!/usr/bin/env python3
"""Inspect messy spreadsheets/exports and deterministically map them into FinDet working tables.

Supports CSV, TSV, JSON, JSONL, and standard `.xlsx` workbooks using Python 3.9+
standard library only (`zipfile` + `xml.etree.ElementTree`). Preserves exact
`source_file` and 1-based `source_row` provenance on every mapped row so downstream
checks cite the user's original document rather than temporary working files.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import posixpath
import re
import sys
import unicodedata
# All XML parsing goes through _safe_parse_xml() which rejects DOCTYPE/ENTITY first
import xml.etree.ElementTree as ET  # nosec B405
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Context, Decimal, DecimalException
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, read_json
from analysis_capacity import check_intake
from skill_package import dependency_command
from finmath import (
    FinDataError,
    amount_currency,
    atomic_write_text,
    workspace_output_path,
    protect_inputs,
    read_csv_rows,
    validate_unique_headers,
    clean_text_cell,
    load_json_object,
    parse_date,
    parse_decimal,
    iter_jsonl_lines,
    read_text_auto,
    sha256_file,
)
from local_ocr import group_ocr_lines, load_ocr_engine, ocr_notice, ocr_rows, read_image_ocr_trial
from pdf_access import (
    add_pdf_password_options,
    doc_lib_missing_message,
    extract_digital_pdf_content,
    pdf_reader_status,
    prefer_pdf_tables,
    resolve_pdf_password,
)
from security_guard import (
    compile_safe_regex,
    reject_unsafe_xml_declarations,
    scan_html_safety,
    scan_pdf_safety,
    scan_xls_ole2_safety,
    scan_zip_archive_safety,
    validate_safe_input_file,
)
from word_documents import (
    LEGACY_WORD_SUFFIX,
    OLE_COMPOUND_MAGIC,
    WORD_SUFFIXES,
    read_word_blocks,
    word_rows_for_intake,
)

_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"})

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_EMPTY_NUM_TOKENS = {"", "-", "--", "—", "nil", "n/a", "na"}
_DR_CR_SUFFIX_RE = re.compile(r"^(.*?)\s*(dr|cr|debit|credit)\.?$", re.IGNORECASE)
_EXCEL_SERIAL_RE = re.compile(r"^\d{5}(?:\.\d+)?$")
_PURE_NUM_SEP_RE = re.compile(r"^[\d,.\-+/:\s]+$")
_MAX_XML_MEMBER_BYTES = 50 * 1024 * 1024
_MAX_ODS_REPEAT_ROWS = 50000
_MAX_MERGE_CELL_AREA = 1000


def _safe_read_zip_member(zf: zipfile.ZipFile, member: str, max_bytes: int = _MAX_XML_MEMBER_BYTES) -> bytes:
    info = zf.getinfo(member)
    if info.file_size > max_bytes:
        raise FinDataError(
            f"Archive member '{member}' uncompressed size ({info.file_size} bytes) exceeds {max_bytes}-byte safety limit."
        )
    with zf.open(info, "r") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FinDataError(
            f"Archive member '{member}' exceeded {max_bytes}-byte decompression limit."
        )
    return data


def _safe_parse_xml(raw: bytes | str, label: str = "XML") -> ET.Element:
    raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
    reject_unsafe_xml_declarations(raw_bytes, label, error_cls=FinDataError)
    # Unsafe DOCTYPE/ENTITY declarations explicitly rejected above
    return ET.fromstring(raw_bytes)  # nosec B314


def _suggest_header_skip_rows(non_empty: list[tuple[int, list[str]]]) -> int:
    """Return 0-based index of the first likely multi-column header row."""
    for idx, (_, row) in enumerate(non_empty):
        cells = [str(c).strip() for c in row if str(c).strip()]
        if len(cells) < 3:
            continue
        text_headers = [
            c for c in cells if any(ch.isalpha() for ch in c) and not _PURE_NUM_SEP_RE.match(c)
        ]
        if len(set(text_headers)) >= 2:
            return idx
    return 0


# Years, months and the day ranges of an ageing report.
_HEADING_NUMBER = re.compile(r"(?:19|20)\d{2}(?:-\d{2}){0,2}(?:[ T].*)?|\d{1,3}\s*(?:-|\u2013|to)\s*\d{1,3}|[<>]=?\s*\d{1,3}|\d{1,3}\s*\+")


def find_heading_row(non_empty: list[tuple[Any, list[str]]]) -> int:
    """Index of the row that names the columns, for exports that put a company name, a period or notes above the table.

    The first row stays the heading unless it is clearly narrower than the rows below it. A later row is chosen only when
    it is all labels and names most of the columns that are in use. If no row fits, the first row is used as before.
    """
    for idx, (_, row) in enumerate(non_empty[:20]):
        below = [r for _, r in non_empty[idx + 1:idx + 31]]
        filled = {i for i, c in enumerate(row) if c.strip()}
        if not below:
            return 0
        need = 1 if len(below) < 4 else 2
        used = {i for i in range(max(map(len, below))) if sum(1 for r in below if i < len(r) and r[i].strip()) >= need}
        # A merged title repeats one text across the sheet.
        names = {row[i].strip().casefold() for i in filled}
        if len(filled & used) * 5 < len(used) * 3 or len(names) == 1 < len(filled):
            continue
        if idx == 0:
            return 0
        labels = [row[i].strip() for i in filled]
        if len(labels) >= 2 and any(re.search(r"[^\W\d_]", c) for c in labels) and all(
                re.search(r"[^\W\d_]", c) or not re.search(r"\d", c) or _HEADING_NUMBER.fullmatch(c) for c in labels):
            return idx if len(names) == len(filled) else 0
        return 0
    return 0


def join_two_line_heading(rows: list[tuple[Any, list[str]]]) -> list[tuple[Any, list[str]]]:
    """Join a heading written on two lines, such as 'Closing Balance' above 'Debit' and 'Credit', into one.

    The second line must be all words, name a column of numbers that the first leaves blank or repeats, and leave blank a
    column that the first names. A title above an ordinary heading does not fit that, and neither does a row of data.
    """
    def cell(row: list[str], i: int) -> str:
        return row[i].strip() if i < len(row) else ""

    for idx in range(min(20, len(rows) - 2)):
        top, sub, below = rows[idx][1], rows[idx + 1][1], [r for _, r in rows[idx + 2:idx + 32]]
        width = max(len(top), len(sub))
        first, second = [cell(top, i) for i in range(width)], [cell(sub, i) for i in range(width)]
        if sum(map(bool, first)) < 2 or sum(map(bool, second)) < 2 or not all(re.search(r"[^\W\d_]", c) for c in first if c) or any(
                re.search(r"\d", c) or not re.search(r"[^\W\d_]", c) or len(c) > 30 for c in second if c):
            continue
        numeric = [i for i in range(width) if (held := [c for r in below if (c := cell(r, i))]) and sum(1 for c in held if _PURE_NUM_SEP_RE.match(c)) * 2 > len(held)]
        if not any(second[i] and (not first[i] or first.count(first[i]) > 1) for i in numeric) or not any(
                first[i] and not second[i] and any(cell(r, i) for r in below) for i in range(width)):
            continue
        over, names = "", []
        for upper, lower in zip(first, second):
            if upper:
                over = upper if lower else ""
            names.append(f"{over} {lower}".strip() if lower else upper)
        named = [n.casefold() for n in names if n]
        if len(set(named)) == len(named):
            return [*rows[:idx], (rows[idx + 1][0], names), *rows[idx + 2:]]
    return rows


def _split_by_semicolon(text: str) -> bool:
    """True when most lines hold the same number of semicolons and the first of them holds no comma. Title lines may differ."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:40]
    usual, _ = max(Counter(n for ln in lines if (n := ln.count(";"))).items(), key=lambda item: (item[1], item[0]), default=(0, 0))
    if not usual:
        return False
    start = next(i for i, ln in enumerate(lines) if ln.count(";") == usual)
    table = lines[start:]
    return "," not in lines[start] and sum(1 for ln in table if ln.count(";") == usual) >= max(2, len(table) * 7 / 10)


_COMMA_AMOUNT = re.compile(
    r"(?P<sign>[+-]?)\s*(?P<open>\(?)\s*(?P<mark>[^\w\s()+.,'-]|[A-Za-z]{2,3}\.?)?\s*(?P<minus>-?)\s*"
    r"(?P<whole>\d{1,3}(?:[. '\u2019]\d{3})+|\d+)(?:,(?P<part>\d{1,3}))?\s*(?P<after>[^\w\s()+.,'-]|[A-Za-z]{2,3}\.?)?\s*(?P<close>\)?)(?P<end>-?)")
_POINT_AMOUNT = re.compile(r"\d\.\d{1,2}(?!\d)|\d,\d{3}[.,]\d|(?<!\d)0\.\d")
_POINT_NUMBER = re.compile(r"[^\w.,]*(?:[A-Za-z]{2,3}\s?)?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{1,2}\D{0,5}|0\.\d+")
_THREE_DECIMALS = re.compile(r"\b(?:KWD|BHD|OMR|JOD|TND|IQD|LYD)\b")
_CODE_HEADING = re.compile(r"\b(?:account|code|no|nr|number|id|ref\w*|konto|date|datum)\b", re.I)


def decimal_comma_columns(headers: list[str], rows: list[list[str]], *, semicolon: bool) -> dict[int, str]:
    """Columns whose amounts use a comma for decimals, by position. One cell such as 1.250,00 proves it and 1,250.00 disproves it.

    Where a semicolon separates the columns, or another column proves the style, 1.200 is twelve hundred. An amount such as
    12.50 anywhere in the table shows that a point is used for decimals.
    """
    proven, points, thirds = {}, {}, {}
    pointed = False
    for i, header in enumerate(headers):
        cells = [c for r in rows if i < len(r) and (c := r[i].strip()) and re.search(r"\d", c)]
        found = [m for c in cells if (m := _COMMA_AMOUNT.fullmatch(c))]
        if not cells or not header or _CODE_HEADING.search(header.replace("_", " ")):
            continue
        pointed = pointed or sum(1 for c in cells if _POINT_NUMBER.fullmatch(c)) * 2 > len(cells)
        if len(found) * 10 < len(cells) * 9 or any(_POINT_AMOUNT.search(c) for c in cells):
            continue
        parts = {len(m["part"]) for m in found if m["part"]}
        if parts and 3 not in parts and (semicolon or 2 in parts):
            proven[i] = header
        elif parts == {3}:
            thirds[i] = header  # 1,250 is twelve hundred and fifty, or one and a quarter.
        elif not parts and any("." in m["whole"] for m in found):
            points[i] = header
    if pointed:
        return dict(sorted(proven.items()))
    if proven or semicolon and not _THREE_DECIMALS.search(" ".join(headers)):
        proven |= points
    if any(i not in points for i in proven):
        proven |= thirds
    return dict(sorted(proven.items()))


def mixed_amount_styles(headers: list[str], rows: list[list[str]], commas: dict[int, str]) -> str:
    """Say which columns hold amounts such as 12,50 beside others that do not fit that style, so that none is read as the wrong size."""
    unclear = []
    for i, header in enumerate(headers):
        cells = [c.strip() for r in rows if i < len(r) and (c := r[i])]
        odd = [c for c in cells if (m := _COMMA_AMOUNT.fullmatch(c)) and m["part"] and (len(m["part"]) < 3 or commas)]
        if header and i not in commas and odd and len(odd) * 10 > len(cells) and not _CODE_HEADING.search(header.replace("_", " ")):
            unclear.append(f"{header} (such as {' and '.join(dict.fromkeys(odd[:2]))})")
    return f"Amounts are written in more than one style in {', '.join(unclear)}. Check the original before using them." if unclear else ""


def point_decimal(cell: str) -> str:
    """Write 1.250,00 as 1250.00. Anything that is not such an amount stays as it is."""
    m = _COMMA_AMOUNT.fullmatch(cell.strip())
    if not m:
        return cell
    after = m["after"] or ""
    side = f" {after}" if re.fullmatch(r"(?:dr|cr)\.?", after, re.I) else ""
    mark = m["mark"] or ("" if side else after)
    amount = re.sub(r"\D", "", m["whole"]) + (f".{m['part']}" if m["part"] else "")
    return f"{m['sign'] or m['minus']}{m['open']}{mark}{' ' if len(mark) > 1 else ''}{amount}{m['close']}{m['end']}{side}"


def _as_shown(rows: list[tuple[Any, list[str]]], skip: int, commas: dict[int, str]) -> tuple[list[tuple[Any, list[str]]], str | None]:
    """Give every column that holds something its own name, and write amounts with a point for decimals. Also returns what to tell the reader."""
    if skip >= len(rows):
        return rows, None
    number, heading = rows[skip]
    width = max(len(r) for _, r in rows[skip:])
    names: list[str] = []
    for i in range(width):
        name = heading[i].strip() if i < len(heading) else ""
        if not name and any(i < len(r) and r[i].strip() for _, r in rows[skip + 1:]):
            name = f"Column {i + 1}"
        copies = sum(1 for n in names if name and re.fullmatch(rf"{re.escape(name)}(?: \(\d+\))?", n, re.I))
        names.append(f"{name} ({copies + 1})" if copies else name)
    body = [(rn, [point_decimal(c) if i in commas else c for i, c in enumerate(r)]) for rn, r in rows[skip + 1:]]
    example = next((c for _, r in rows[skip + 1:] for i, c in enumerate(r) if i in commas and point_decimal(c) != c), "")
    notice = f"{', '.join(commas.values())} read with a comma for decimals: {example} is {point_decimal(example)}." if example else None
    return [*rows[:skip], (number, names), *body], notice


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _col_letters_to_idx(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _collect_xlsx_text(root_el: ET.Element) -> str:
    """Collect text nodes inside XLSX shared-string/inlineStr elements, excluding <rPh> phonetic ruby."""
    parts: list[str] = []

    def _walk(node: ET.Element) -> None:
        tag = _local_tag(node.tag)
        if tag == "rPh":
            return
        if tag == "t" and node.text:
            parts.append(node.text)
        for child in node:
            _walk(child)

    _walk(root_el)
    return "".join(parts)


def _read_xlsx_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = _safe_parse_xml(_safe_read_zip_member(zf, "xl/sharedStrings.xml"), "xl/sharedStrings.xml")
    strings: list[str] = []
    for si in root:
        if _local_tag(si.tag) != "si":
            continue
        strings.append(_collect_xlsx_text(si))
    return strings


def _xlsx_is_date1904(wb_root: ET.Element) -> bool:
    for el in wb_root.iter():
        if _local_tag(el.tag) == "workbookPr":
            val = str(el.attrib.get("date1904") or "").strip().lower()
            if val in {"1", "true"}:
                return True
    return False


def _list_xlsx_sheets(zf: zipfile.ZipFile, wb_root: ET.Element | None = None) -> list[tuple[str, str]]:
    """Return ordered list of (sheet_name, zip_member_path) from an .xlsx archive."""
    if wb_root is None:
        if "xl/workbook.xml" not in zf.namelist():
            raise FinDataError("Invalid .xlsx archive: missing xl/workbook.xml.")
        wb_root = _safe_parse_xml(_safe_read_zip_member(zf, "xl/workbook.xml"), "xl/workbook.xml")
    rel_map: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in zf.namelist():
        rels_root = _safe_parse_xml(
            _safe_read_zip_member(zf, "xl/_rels/workbook.xml.rels"),
            "xl/_rels/workbook.xml.rels",
        )
        for rel in rels_root:
            if _local_tag(rel.tag) != "Relationship":
                continue
            rid = rel.attrib.get("Id", "")
            raw_target = rel.attrib.get("Target", "").strip().replace("\\", "/")
            if not raw_target:
                continue
            if raw_target.startswith("/"):
                target = posixpath.normpath(raw_target.lstrip("/"))
            else:
                target = posixpath.normpath(posixpath.join("xl", raw_target))
            rel_map[rid] = target

    sheets: list[tuple[str, str]] = []
    for el in wb_root.iter():
        if _local_tag(el.tag) != "sheet":
            continue
        name = el.attrib.get("name", "")
        rid = ""
        for k, v in el.attrib.items():
            if _local_tag(k) == "id":
                rid = v
                break
        target = rel_map.get(rid) or f"xl/worksheets/sheet{len(sheets) + 1}.xml"
        sheets.append((name, target))
    return sheets


def _is_date_format(code: str) -> bool:
    """True when a number format shows a calendar day, month or year. A time or a plain number is not a date."""
    plain = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]', "", code.split(";")[0]).casefold()
    return bool(re.search(r"[dy]", plain)) or "mmm" in plain


def _xlsx_date_styles(zf: zipfile.ZipFile) -> frozenset[int]:
    """Cell style numbers that Excel shows as a date."""
    if "xl/styles.xml" not in zf.namelist():
        return frozenset()
    root = _safe_parse_xml(_safe_read_zip_member(zf, "xl/styles.xml"), "xl/styles.xml")
    custom = {el.attrib.get("numFmtId", ""): el.attrib.get("formatCode", "") for el in root.iter() if _local_tag(el.tag) == "numFmt"}
    built_in = {str(n) for n in (*range(14, 18), 22, *range(27, 32), 36, *range(50, 59))}
    cells = next((el for el in root if _local_tag(el.tag) == "cellXfs"), None)
    formats = [el.attrib.get("numFmtId", "0") for el in cells if _local_tag(el.tag) == "xf"] if cells is not None else []
    return frozenset(i for i, n in enumerate(formats) if (_is_date_format(custom[n]) if n in custom else n in built_in))


def _shown_date(raw: str, date1904: bool) -> str:
    """The day, and the time if there is one, that Excel shows for a date cell. Anything else is returned unchanged."""
    try:
        stamp = Decimal(raw)
        if not 1 <= stamp < 2958466:
            return raw
        day, part = _excel_serial_to_iso(str(int(stamp)), date1904=date1904), stamp % 1
    except (ArithmeticError, ValueError, FinDataError):
        return raw
    minutes = int((part * 1440).to_integral_value())
    return day if not 0 < minutes < 1440 else f"{day} {minutes // 60:02d}:{minutes % 60:02d}"


def _shown_number(raw: str) -> str:
    """Excel keeps 15 digits. A file may store 0.1 + 0.2 as 0.30000000000000004, which would look like a difference."""
    # A long whole number is an account, card or reference number and stays as it is.
    if "." not in raw or len(re.sub(r"\D", "", raw)) <= 15:
        return raw
    try:
        return format(Context(prec=15).create_decimal(raw).normalize(), "f")
    except ArithmeticError:
        return raw


def _extract_xlsx_cell(cell: ET.Element, shared_strings: list[str]) -> str:
    ctype = cell.attrib.get("t", "n")
    if ctype == "inlineStr":
        return _collect_xlsx_text(cell)
    val_el = next((ch for ch in cell if _local_tag(ch.tag) == "v"), None)
    if val_el is None or val_el.text is None:
        return ""
    raw = val_el.text
    if ctype == "s":
        idx = int(raw)
        return shared_strings[idx] if 0 <= idx < len(shared_strings) else raw
    if ctype == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw


def _parse_cell_coord(ref: str) -> tuple[int, int] | None:
    m = _CELL_REF_RE.match((ref or "").strip())
    if not m:
        return None
    return int(m.group(2)), _col_letters_to_idx(m.group(1))


def _read_xlsx_rows_with_meta(path: Path, sheet_name: str = "", *, as_shown: bool = False) -> tuple[list[str], str, list[tuple[int, list[str]]], bool]:
    """Read raw rows plus workbook date1904 metadata from .xlsx/.xlsm archive."""
    scan_zip_archive_safety(path, allow_macros_readonly=True, error_cls=FinDataError)
    with zipfile.ZipFile(path, "r") as zf:
        if "xl/workbook.xml" not in zf.namelist():
            raise FinDataError(f"Workbook '{path}' is missing xl/workbook.xml.")
        wb_root = _safe_parse_xml(_safe_read_zip_member(zf, "xl/workbook.xml"), "xl/workbook.xml")
        date1904 = _xlsx_is_date1904(wb_root)
        sheets = _list_xlsx_sheets(zf, wb_root=wb_root)
        if not sheets:
            raise FinDataError(f"Workbook '{path}' contains no worksheets.")
        sheet_names = [s[0] for s in sheets]
        if sheet_name:
            match = [s for s in sheets if s[0] == sheet_name]
            if not match:
                raise FinDataError(f"Sheet '{sheet_name}' not found in '{path}'. Available: {sheet_names}")
            selected_name, member = match[0]
        else:
            selected_name, member = sheets[0]

        if member not in zf.namelist():
            raise FinDataError(f"Worksheet XML '{member}' missing in '{path}'.")

        shared = _read_xlsx_shared_strings(zf)
        date_styles = _xlsx_date_styles(zf) if as_shown else frozenset()
        ws_root = _safe_parse_xml(_safe_read_zip_member(zf, member), member)
        row_map: dict[int, dict[int, str]] = {}
        merge_ranges: list[str] = []
        seq_row = 0
        for el in ws_root.iter():
            tag = _local_tag(el.tag)
            if tag == "mergeCell":
                mref = el.attrib.get("ref", "")
                if ":" in mref:
                    merge_ranges.append(mref)
                continue
            if tag != "row":
                continue
            seq_row += 1
            row_num = int(el.attrib.get("r", seq_row))
            sparse = row_map.setdefault(row_num, {})
            max_col = max(sparse.keys(), default=-1)
            for cell in el:
                if _local_tag(cell.tag) != "c":
                    continue
                ref = cell.attrib.get("r", "")
                m = _CELL_REF_RE.match(ref)
                c_idx = _col_letters_to_idx(m.group(1)) if m else (max_col + 1)
                max_col = max(max_col, c_idx)
                value = _extract_xlsx_cell(cell, shared)
                if as_shown and value and cell.attrib.get("t", "n") == "n":
                    value = _shown_date(value, date1904) if int(cell.attrib.get("s") or 0) in date_styles else _shown_number(value)
                sparse[c_idx] = value

        for mref in merge_ranges:
            start_ref, _, end_ref = mref.partition(":")
            p1 = _parse_cell_coord(start_ref)
            p2 = _parse_cell_coord(end_ref)
            if p1 is None or p2 is None:
                continue
            r1, c1 = p1
            r2, c2 = p2
            if r2 < r1 or c2 < c1 or (r2 - r1 + 1) * (c2 - c1 + 1) > _MAX_MERGE_CELL_AREA:
                continue
            top_val = row_map.get(r1, {}).get(c1, "")
            if not top_val.strip():
                continue
            for rr in range(r1, r2 + 1):
                if rr not in row_map:
                    continue
                target_sparse = row_map[rr]
                for cc in range(c1, c2 + 1):
                    if not target_sparse.get(cc, "").strip():
                        target_sparse[cc] = top_val

        rows: list[tuple[int, list[str]]] = []
        for row_num in sorted(row_map.keys()):
            sparse = row_map[row_num]
            max_col = max(sparse.keys(), default=-1)
            if max_col < 0:
                continue
            vals = [sparse.get(i, "") for i in range(max_col + 1)]
            if any(v.strip() for v in vals):
                rows.append((row_num, vals))
        return sheet_names, selected_name, rows, date1904


def _read_xlsx_rows(path: Path, sheet_name: str = "") -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    """Read raw rows as (all_sheets, selected_sheet, [(1_based_row_num, cells), ...])."""
    sheet_names, selected_name, rows, _ = _read_xlsx_rows_with_meta(path, sheet_name=sheet_name)
    return sheet_names, selected_name, rows


def _attr_local(el: ET.Element, attr_name: str) -> str:
    for k, v in el.attrib.items():
        if _local_tag(k) == attr_name:
            return v
    return ""


def _doc_lib_error(pkg: str, fmt_label: str) -> FinDataError:
    return FinDataError(doc_lib_missing_message(pkg, fmt_label))


def _read_ods_rows(path: Path, sheet_name: str = "") -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    """Read OpenDocument Spreadsheet (.ods) via Python stdlib zipfile + ElementTree."""
    scan_zip_archive_safety(path, allow_macros_readonly=True, error_cls=FinDataError)
    with zipfile.ZipFile(path, "r") as zf:
        if "content.xml" not in zf.namelist():
            raise FinDataError(f"Invalid .ods file '{path.name}': missing content.xml.")
        root = _safe_parse_xml(_safe_read_zip_member(zf, "content.xml"), "content.xml")

    tables: list[tuple[str, ET.Element]] = []
    for el in root.iter():
        if _local_tag(el.tag) == "table":
            tname = _attr_local(el, "name") or f"Sheet{len(tables) + 1}"
            tables.append((tname, el))
    if not tables:
        raise FinDataError(f"ODS workbook '{path.name}' contains no tables.")

    sheet_names = [t[0] for t in tables]
    if sheet_name:
        matches = [t for t in tables if t[0] == sheet_name]
        if not matches:
            raise FinDataError(f"Sheet '{sheet_name}' not found in '{path.name}'. Available: {sheet_names}")
        selected_name, table_el = matches[0]
    else:
        selected_name, table_el = tables[0]

    rows: list[tuple[int, list[str]]] = []
    seq_row = 0
    for child in table_el:
        if _local_tag(child.tag) != "table-row":
            continue
        rep_r_str = _attr_local(child, "number-rows-repeated")
        rep_r = max(1, int(rep_r_str)) if rep_r_str.isdigit() else 1
        cells: list[str] = []
        for c_el in child:
            ctag = _local_tag(c_el.tag)
            if ctag not in {"table-cell", "covered-table-cell"}:
                continue
            vtype = _attr_local(c_el, "value-type").lower()
            raw_date_attr = clean_text_cell(_attr_local(c_el, "date-value"))
            raw_val_attr = clean_text_cell(_attr_local(c_el, "value"))
            if vtype == "date" and raw_date_attr:
                val = raw_date_attr[:10]
            else:
                p_texts = [clean_text_cell("".join(p.itertext())) for p in c_el if _local_tag(p.tag) == "p"]
                disp = " ".join(p for p in p_texts if p).strip()
                if vtype in {"float", "currency", "percentage"} and raw_val_attr:
                    if not disp:
                        val = raw_val_attr
                    else:
                        try:
                            exact_dec = parse_decimal(raw_val_attr, "ods.value")
                            disp_dec = parse_decimal(disp, "ods.text")
                            val = disp if disp_dec == exact_dec else raw_val_attr
                        except FinDataError:
                            val = raw_val_attr
                else:
                    val = disp or raw_date_attr or raw_val_attr
            rep_c_str = _attr_local(c_el, "number-columns-repeated")
            rep_c = max(1, int(rep_c_str)) if rep_c_str.isdigit() else 1
            if val:
                cells.extend([val] * min(rep_c, 256))
            else:
                cells.extend([""] * min(rep_c, 256))
        while cells and not cells[-1]:
            cells.pop()
        if not any(cells):
            seq_row += rep_r
            continue
        if rep_r > _MAX_ODS_REPEAT_ROWS:
            raise FinDataError(
                f"ODS sheet '{selected_name}' row {seq_row + 1} repeats {rep_r} non-empty times (exceeds {_MAX_ODS_REPEAT_ROWS} safety limit)."
            )
        for _ in range(rep_r):
            seq_row += 1
            rows.append((seq_row, list(cells)))
    return sheet_names, selected_name, rows


class _TableHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table_stack: list[list[list[str]]] = []
        self._row_stack: list[list[str] | None] = []
        self._cell_stack: list[tuple[int, int, list[str]]] = []

    def _close_cell_at_depth(self, depth: int) -> None:
        while self._cell_stack and self._cell_stack[-1][0] == depth:
            _, span, parts = self._cell_stack.pop()
            if self._row_stack and self._row_stack[-1] is not None:
                self._row_stack[-1].append(clean_text_cell("".join(parts)))
                if span > 1:
                    self._row_stack[-1].extend([""] * (span - 1))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "table":
            self._table_stack.append([])
            self._row_stack.append(None)
        elif t == "tr" and self._table_stack:
            self._close_cell_at_depth(len(self._table_stack))
            self._row_stack[-1] = []
        elif t in {"td", "th"} and self._row_stack and self._row_stack[-1] is not None:
            depth = len(self._table_stack)
            self._close_cell_at_depth(depth)
            span = 1
            for k, v in attrs:
                if k.lower() == "colspan" and v and v.strip().isdigit():
                    span = max(1, min(int(v.strip()), 64))
                    break
            self._cell_stack.append((depth, span, []))
        elif t == "br" and self._cell_stack and self._cell_stack[-1][0] == len(self._table_stack):
            self._cell_stack[-1][2].append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        depth = len(self._table_stack)
        if t in {"td", "th"}:
            self._close_cell_at_depth(depth)
        elif t == "tr" and self._row_stack and self._row_stack[-1] is not None:
            self._close_cell_at_depth(depth)
            cur_row = self._row_stack[-1]
            if any(cur_row) and self._table_stack:
                self._table_stack[-1].append(cur_row)
            self._row_stack[-1] = None
        elif t == "table" and self._table_stack:
            while self._cell_stack and self._cell_stack[-1][0] >= depth:
                self._cell_stack.pop()
            cur_tbl = self._table_stack.pop()
            self._row_stack.pop()
            if cur_tbl:
                self.tables.append(cur_tbl)

    def handle_data(self, data: str) -> None:
        if self._cell_stack and self._cell_stack[-1][0] == len(self._table_stack):
            self._cell_stack[-1][2].append(data)


def _read_html_table_rows(text: str, filename: str) -> list[tuple[int, list[str]]]:
    scan_html_safety(text.encode("utf-8", errors="ignore"), filename, error_cls=FinDataError)
    parser = _TableHTMLParser()
    parser.feed(text)
    parser.close()
    if not parser.tables:
        raise FinDataError(f"HTML-disguised file '{filename}' contains no extractable <table> rows.")
    best = max(parser.tables, key=lambda tbl: sum(len([c for c in r if c]) for r in tbl))
    return [(idx, r) for idx, r in enumerate(best, start=1)]


def _read_xml2003_rows(text: str, filename: str, sheet_name: str = "") -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    root = _safe_parse_xml(text.lstrip("\ufeff\r\n\t "), filename)
    worksheets = [el for el in root.iter() if _local_tag(el.tag) == "Worksheet"]
    if not worksheets:
        raise FinDataError(f"XML 2003 file '{filename}' contains no <Worksheet> elements.")
    named = [(_attr_local(ws, "Name") or f"Sheet{i}", ws) for i, ws in enumerate(worksheets, start=1)]
    sheet_names = [n for n, _ in named]
    if sheet_name:
        matches = [x for x in named if x[0] == sheet_name]
        if not matches:
            raise FinDataError(f"Sheet '{sheet_name}' not found in '{filename}'. Available: {sheet_names}")
        sel_name, ws_el = matches[0]
    else:
        sel_name, ws_el = named[0]

    rows: list[tuple[int, list[str]]] = []
    seq_row = 0
    for row_el in ws_el.iter():
        if _local_tag(row_el.tag) != "Row":
            continue
        idx_attr = _attr_local(row_el, "Index")
        seq_row = int(idx_attr) if idx_attr.isdigit() else (seq_row + 1)
        sparse: dict[int, str] = {}
        col_ptr = 0
        for cell_el in row_el:
            if _local_tag(cell_el.tag) != "Cell":
                continue
            c_idx_attr = _attr_local(cell_el, "Index")
            col_ptr = (int(c_idx_attr) - 1) if c_idx_attr.isdigit() else col_ptr
            data_el = next((ch for ch in cell_el if _local_tag(ch.tag) == "Data"), None)
            val = clean_text_cell("".join(data_el.itertext())) if data_el is not None else clean_text_cell("".join(cell_el.itertext()))
            sparse[col_ptr] = val
            merge_across = _attr_local(cell_el, "MergeAcross")
            span = int(merge_across) if merge_across.isdigit() else 0
            col_ptr += 1 + min(max(span, 0), 256)
        max_col = max(sparse.keys(), default=-1)
        vals = [sparse.get(i, "") for i in range(max_col + 1)]
        while vals and not vals[-1]:
            vals.pop()
        if any(vals):
            rows.append((seq_row, vals))
    return sheet_names, sel_name, rows


def _format_calamine_cell(val: Any) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0 and val.microsecond == 0:
            return val.date().isoformat()
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return format(Decimal(str(val)), "f").rstrip("0").rstrip(".")
    return clean_text_cell(val)


def _read_xlsx_date1904_flag(path: Path) -> bool:
    """Read date1904 workbook attribute from an XLSX/XLSM zip without full sheet parse."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "xl/workbook.xml" not in zf.namelist():
                return False
            wb_xml = _safe_read_zip_member(zf, "xl/workbook.xml")
        wb_root = _safe_parse_xml(wb_xml, "xl/workbook.xml")
        return _xlsx_is_date1904(wb_root)
    except FinDataError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError):
        return False


def _read_calamine_rows(path: Path, sheet_name: str = "") -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    """Read .xlsb or large .xlsx/.xlsm workbooks via optional MIT-licensed python-calamine."""
    try:
        from python_calamine import CalamineWorkbook  # pyright: ignore[reportMissingImports]
    except ImportError as exc:
        raise _doc_lib_error("python-calamine", f"Excel binary/fast workbook '{path.name}'") from exc

    wb = CalamineWorkbook.from_path(str(path))
    sheet_names = list(wb.sheet_names)
    if not sheet_names:
        raise FinDataError(f"Workbook '{path.name}' contains no sheets.")
    if sheet_name:
        if sheet_name not in sheet_names:
            raise FinDataError(f"Sheet '{sheet_name}' not found in '{path.name}'. Available: {sheet_names}")
        sel_name = sheet_name
    else:
        sel_name = sheet_names[0]

    raw_rows = wb.get_sheet_by_name(sel_name).to_python(skip_empty_area=False)
    rows: list[tuple[int, list[str]]] = []
    for r_idx, raw_row in enumerate(raw_rows, start=1):
        vals = [_format_calamine_cell(c) for c in (raw_row or [])]
        while vals and not vals[-1]:
            vals.pop()
        if any(vals):
            rows.append((r_idx, vals))
    return sheet_names, sel_name, rows


def _read_scanned_pdf_ocr_trial(
    path: Path,
    # Empty default sentinel, not a credential
    pdf_password: str = "",  # nosec B107
) -> tuple[str, list[tuple[Any, list[str]]], str]:
    """Run opt-in local offline CPU OCR (pypdfium2 + rapidocr-onnxruntime) on scanned PDFs."""
    scan_pdf_safety(path, error_cls=FinDataError)
    ocr_engine = load_ocr_engine(f"scanned PDF '{path.name}'", needs_pdfium=True)
    import numpy as np
    import pypdfium2 as pdfium

    try:
        pdf_doc = pdfium.PdfDocument(str(path), password=pdf_password or None)
    except Exception as exc:
        err_msg = f"{type(exc).__name__} {exc}".lower()
        if "password" in err_msg or "encrypted" in err_msg or "decrypt" in err_msg:
            raise FinDataError(
                f"[PASSWORD_PROTECTED_PDF] PDF '{path.name}' is password-protected. "
                "Confirm the document password and use --prompt-pdf-password in a local terminal."
            ) from exc
        raise

    pages: list[list[tuple[str, float]]] = []
    page_count = len(pdf_doc)
    try:
        for p_idx in range(page_count):
            page = pdf_doc[p_idx]
            try:
                if hasattr(page, "render"):
                    bitmap = page.render(scale=2)
                    pil_img = bitmap.to_pil()
                else:
                    render_func = getattr(page, "render_topil", None)
                    if render_func is not None:
                        pil_img = render_func(scale=2)
                    else:
                        continue
                img_arr = np.array(pil_img.convert("RGB"))
            finally:
                page.close()

            ocr_out, _ = ocr_engine(img_arr)
            pages.append(group_ocr_lines(ocr_out) if ocr_out else [])
    finally:
        pdf_doc.close()

    if not any(pages):
        raise FinDataError(
            f"[SCANNED_PDF_UNSUPPORTED] Trial OCR extracted 0 readable lines from '{path.name}'. "
            "Check image clarity or use a Vision LLM / CSV / XLSX source."
        )

    return "pdf_ocr_trial", ocr_rows(pages), ocr_notice(pages, "pypdfium2 + rapidocr-onnxruntime")


def _read_xls_binary_rows(
    path: Path,
    sheet_name: str = "",
    *,
    allow_macro_readonly: bool = False,
) -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    try:
        import xlrd
    except ImportError as exc:
        raise _doc_lib_error("xlrd", f"Legacy binary .xls file '{path.name}'") from exc

    scan_xls_ole2_safety(path, allow_macro_readonly=allow_macro_readonly, error_cls=FinDataError)
    wb = xlrd.open_workbook(str(path))
    sheet_names = wb.sheet_names()
    if not sheet_names:
        raise FinDataError(f"Legacy .xls workbook '{path.name}' contains no sheets.")
    if sheet_name:
        if sheet_name not in sheet_names:
            raise FinDataError(f"Sheet '{sheet_name}' not found in '{path.name}'. Available: {sheet_names}")
        ws = wb.sheet_by_name(sheet_name)
    else:
        ws = wb.sheet_by_index(0)

    rows: list[tuple[int, list[str]]] = []
    for r_idx in range(ws.nrows):
        vals: list[str] = []
        for c_idx in range(ws.ncols):
            cell = ws.cell(r_idx, c_idx)
            if cell.ctype == xlrd.XL_CELL_DATE:
                dt = xlrd.xldate.xldate_as_datetime(float(cell.value), wb.datemode)
                vals.append(dt.date().isoformat())
            elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                vals.append("TRUE" if cell.value else "FALSE")
            elif cell.ctype == xlrd.XL_CELL_NUMBER:
                num = float(cell.value)
                vals.append(str(int(num)) if num.is_integer() else str(cell.value))
            else:
                vals.append(clean_text_cell(cell.value))
        while vals and not vals[-1]:
            vals.pop()
        if any(vals):
            rows.append((r_idx + 1, vals))
    return sheet_names, ws.name, rows


def _read_pdf_rows(
    path: Path,
    # Empty default sentinel, not a credential
    pdf_password: str = "",  # nosec B107
) -> tuple[str, list[tuple[Any, list[str]]]]:
    extracted = extract_digital_pdf_content(
        path,
        pdf_password=pdf_password,
        include_tables=True,
        include_lines=True,
    )
    table_rows: list[tuple[Any, list[str]]] = [
        (f"p{p_idx}-r{r_idx}", cells)
        for p_idx, _t_idx, r_idx, cells in extracted["table_rows"]
    ]
    line_rows: list[tuple[Any, list[str]]] = [
        (f"p{p_idx}-l{l_idx}", [str(p_idx), str(l_idx), line_text])
        for p_idx, l_idx, line_text in extracted["line_rows"]
    ]
    multi_col_rows = sum(1 for _, r in table_rows if len([c for c in r if c]) >= 2)
    if prefer_pdf_tables(
        len(table_rows),
        multi_col_rows,
        len(line_rows),
        int(extracted["table_pages"]),
        int(extracted["text_pages"]),
    ):
        return "pdf_tables", table_rows
    if line_rows:
        return "pdf_lines", [(1, ["Page", "Line", "Text"])] + line_rows
    if int(extracted["total_text_chars"]) == 0:
        raise FinDataError(
            f"[SCANNED_PDF_UNSUPPORTED] Scanned image-only PDF detected in '{path.name}' "
            "(0 selectable text characters). Run OCR or provide a digital text-layer PDF/CSV/Excel export."
        )
    raise FinDataError(f"Could not extract any structured rows from PDF '{path.name}'.")


def _detect_input_format(path: Path) -> str:
    suffix = path.suffix.lower()
    with open(path, "rb") as handle:
        head_bytes = handle.read(65536)
    if head_bytes.startswith(b"%PDF-"):
        return "pdf"
    if (
        head_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        or head_bytes.startswith(b"\xff\xd8\xff")
        or (head_bytes.startswith(b"RIFF") and head_bytes[8:12] == b"WEBP")
        or head_bytes.startswith((b"BM", b"II*\x00", b"MM\x00*"))
        or suffix in _IMAGE_SUFFIXES
    ):
        return "image"
    if head_bytes.startswith(OLE_COMPOUND_MAGIC):
        if suffix == LEGACY_WORD_SUFFIX:
            return "word_doc"
        if suffix in WORD_SUFFIXES:
            return "word_docx"
        return "xls_binary"
    if head_bytes.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = set(zf.namelist())
            if "content.xml" in names:
                return "ods"
            if "word/document.xml" in names or suffix in WORD_SUFFIXES:
                return "word_docx"
            if "xl/workbook.bin" in names or suffix == ".xlsb":
                return "xlsb"
            if "xl/workbook.xml" in names or any(n.startswith("xl/") for n in names):
                return "xlsm" if suffix == ".xlsm" else "xlsx"
        except zipfile.BadZipFile:
            pass
    if head_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        text_sample = head_bytes.decode("utf-16", errors="ignore")
    else:
        text_sample = ""
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text_sample = head_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not text_sample and head_bytes:
            text_sample = head_bytes.decode("latin-1", errors="ignore")
    low = text_sample.lstrip("\ufeff\r\n\t ").lower()
    if "<worksheet" in low and ("schemas-microsoft-com:office:spreadsheet" in low or low.startswith(("<?xml", "<workbook"))):
        return "xls_xml_2003"
    if "<table" in low and ("<html" in low or "<!doctype" in low or "<tr" in low or low.startswith("<table")):
        return "xls_html"
    if suffix in WORD_SUFFIXES:
        return "word_docx"
    if suffix == LEGACY_WORD_SUFFIX:
        return "word_doc"
    if suffix == ".json" or low.startswith("["):
        return "json"
    if suffix in {".jsonl", ".ndjson"} or low.startswith("{"):
        return "jsonl"
    if suffix == ".tsv":
        return "tsv"
    return "csv"


def _build_tabular_records(
    non_empty: list[tuple[Any, list[str]]],
    *,
    skip_rows: int,
    src_label: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    if not non_empty:
        return [], []
    if skip_rows >= len(non_empty):
        raise FinDataError(f"--skip-rows {skip_rows} exceeds non-empty row count ({len(non_empty)}).")
    _, header_row = non_empty[skip_rows]
    headers = [clean_text_cell(h) for h in header_row]
    records: list[dict[str, Any]] = []
    for rn, r in non_empty[skip_rows + 1 :]:
        row_dict = {
            headers[i]: (clean_text_cell(r[i]) if i < len(r) else "")
            for i in range(len(headers))
            if headers[i]
        }
        row_dict["_source_file"] = src_label
        row_dict["_source_row"] = rn
        records.append(row_dict)
    return headers, records


class NonTabularJSON(FinDataError):
    """The JSON root is an object requiring a format-specific reader."""


def _read_raw_table(
    path: Path,
    *,
    sheet: str = "",
    skip_rows: int | None = 0,
    preview_rows: int = 15,
    pdf_password: str = "",
    ocr_trial: bool = False,
    allow_macro_readonly: bool = False,
    as_shown: bool = False,
) -> dict[str, Any]:
    """Read CSV, TSV, JSON, JSONL, XLSX, XLSM, XLSB, ODS, legacy XLS (binary/HTML/XML), or PDF cleanly.

    `skip_rows=None` finds the heading below any title lines. `as_shown=True` gives Excel date cells as YYYY-MM-DD
    and numbers with the 15 digits that Excel keeps.
    """
    validate_safe_input_file(path, error_cls=FinDataError)
    check_intake([path], ocr=ocr_trial)
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    detected_fmt = _detect_input_format(path)
    security_warnings: list[str] = []
    sheets: list[str] = []
    selected_sheet = ""
    date1904 = False
    raw_preview: list[dict[str, Any]] = []
    headers: list[str] = []
    records: list[dict[str, Any]] = []
    hint_headers: list[str] = []
    hint_records: list[dict[str, Any]] = []
    suggested_skip = 0
    above: list[tuple[Any, str]] = []
    heading_row: Any = 1
    encoding_detected = detected_fmt
    conversion_notice: str | None = None

    if detected_fmt in {"csv", "tsv"}:
        delim = "\t" if detected_fmt == "tsv" else ","
        text, encoding_detected = read_text_auto(path)
        if detected_fmt == "csv" and _split_by_semicolon(text):
            delim = ";"
        all_rows = read_csv_rows(text, delimiter=delim)
        non_empty = [(rn, [clean_text_cell(c) for c in r]) for rn, r in all_rows if any(clean_text_cell(c) for c in r)]
        suggested_skip = _suggest_header_skip_rows(non_empty)
        if skip_rows is None:
            non_empty = join_two_line_heading(non_empty)
            skip_rows = find_heading_row(non_empty)
        commas = decimal_comma_columns(non_empty[skip_rows][1], [r for _, r in non_empty[skip_rows + 1:]], semicolon=delim == ";") if skip_rows < len(non_empty) else {}
        mixed = mixed_amount_styles(non_empty[skip_rows][1], [r for _, r in non_empty[skip_rows + 1:]], commas) if skip_rows < len(non_empty) else ""
        if as_shown:
            non_empty, conversion_notice = _as_shown(non_empty, skip_rows, commas)
        elif delim == ";":
            conversion_notice = "Semicolon-delimited CSV detected and read as a multi-column table." + (
                f" {', '.join(commas.values())} uses a comma for decimals. Run discover.py normalize with --money-cols on this file first, and map the working copy it writes." if commas else "")
        conversion_notice = " ".join(filter(None, (conversion_notice, mixed))) or None
        above = [(rn, " | ".join(c for c in r if c)) for rn, r in non_empty[:skip_rows]]
        heading_row = non_empty[skip_rows][0] if skip_rows < len(non_empty) else 1
        raw_preview = [{"source_row": rn, "values": r} for rn, r in non_empty[:preview_rows]]
        headers, records = _build_tabular_records(non_empty, skip_rows=skip_rows, src_label=path.name)
        hint_headers, hint_records = (
            _build_tabular_records(non_empty, skip_rows=suggested_skip, src_label=path.name)
            if (skip_rows == 0 and suggested_skip > 0)
            else (headers, records)
        )

    elif detected_fmt in {"xlsx", "xlsm", "xlsb", "ods", "xls_binary", "xls_xml_2003", "xls_html", "pdf", "word_docx", "word_doc", "image"}:
        src_label = path.name
        raw_non_empty: list[tuple[Any, list[str]]] = []
        if detected_fmt in {"xlsx", "xlsm"}:
            security_warnings.extend(scan_zip_archive_safety(path, allow_macros_readonly=True, error_cls=FinDataError))
            use_calamine = (
                importlib.util.find_spec("python_calamine") is not None
                and path.stat().st_size >= 2 * 1024 * 1024
            )
            if use_calamine:
                try:
                    sheets, selected_sheet, raw_non_empty = _read_calamine_rows(path, sheet_name=sheet)
                    date1904 = _read_xlsx_date1904_flag(path)
                    src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
                    conversion_notice = "Read large Excel workbook fast read-only via optional python-calamine (original file untouched)."
                except FinDataError:
                    raise
                except (ImportError, OSError, ValueError):
                    use_calamine = False
            if not use_calamine:
                sheets, selected_sheet, raw_non_empty, date1904 = _read_xlsx_rows_with_meta(path, sheet_name=sheet, as_shown=as_shown)
                src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
                if detected_fmt == "xlsm":
                    conversion_notice = "Read macro-enabled .xlsm workbook data read-only ignoring macros (original file untouched)."
        elif detected_fmt == "xlsb":
            sheets, selected_sheet, raw_non_empty = _read_calamine_rows(path, sheet_name=sheet)
            src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
            conversion_notice = "Converted Excel binary (.xlsb) workbook read-only via optional python-calamine (original file untouched)."
        elif detected_fmt == "ods":
            security_warnings.extend(scan_zip_archive_safety(path, allow_macros_readonly=True, error_cls=FinDataError))
            sheets, selected_sheet, raw_non_empty = _read_ods_rows(path, sheet_name=sheet)
            src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
            conversion_notice = "Converted OpenDocument (.ods) spreadsheet read-only in memory (original file untouched)."
        elif detected_fmt == "xls_binary":
            security_warnings.extend(scan_xls_ole2_safety(path, allow_macro_readonly=allow_macro_readonly, error_cls=FinDataError))
            sheets, selected_sheet, raw_non_empty = _read_xls_binary_rows(
                path, sheet_name=sheet, allow_macro_readonly=allow_macro_readonly
            )
            src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
            conversion_notice = "Converted legacy binary Excel (.xls) workbook read-only via xlrd (original file untouched)."
        elif detected_fmt == "xls_xml_2003":
            text, encoding_detected = read_text_auto(path)
            sheets, selected_sheet, raw_non_empty = _read_xml2003_rows(text, path.name, sheet_name=sheet)
            src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
            conversion_notice = "Converted Excel 2003 XML (.xls) spreadsheet read-only in memory (original file untouched)."
        elif detected_fmt == "xls_html":
            text, encoding_detected = read_text_auto(path)
            raw_non_empty = _read_html_table_rows(text, path.name)
            conversion_notice = "Read an HTML table exported with an Excel (.xls) extension. The original file is intact."
        elif detected_fmt in {"word_docx", "word_doc"}:
            blocks, word_warnings = read_word_blocks(path)
            security_warnings.extend(word_warnings)
            word_mode, raw_non_empty = word_rows_for_intake(blocks)
            detected_fmt = word_mode
            conversion_notice = (
                "Extracted structured table(s) from Word document read-only in memory (original file untouched)."
                if word_mode == "word_tables"
                else "Extracted main-body text lines from Word document read-only in memory (original file untouched)."
            )
        elif detected_fmt == "image":
            if ocr_trial:
                img_mode, raw_non_empty, conversion_notice = read_image_ocr_trial(path)
                detected_fmt = img_mode
            else:
                raise FinDataError(
                    f"[IMAGE_OCR_UNSUPPORTED] Image file '{path.name}' requires opt-in OCR. "
                    "Options: export CSV/XLSX, use host multimodal vision, or explicitly opt into "
                    "`--ocr-trial` (see references/ocr-and-document-extraction.md)."
                )
        elif detected_fmt == "pdf":
            security_warnings.extend(scan_pdf_safety(path, error_cls=FinDataError))
            try:
                pdf_mode, raw_non_empty = _read_pdf_rows(path, pdf_password=pdf_password)
                pdf_engine = "pdfplumber" if pdf_reader_status()["pdfplumber"] else "pypdfium2"
                detected_fmt = pdf_mode
                conversion_notice = (
                    f"Extracted structured table(s) from digital PDF read-only via {pdf_engine} (original file untouched)."
                    if pdf_mode == "pdf_tables"
                    else f"Extracted selectable text lines from digital PDF read-only via {pdf_engine} (no bordered tables detected; original file untouched)."
                )
            except FinDataError as exc:
                if "[SCANNED_PDF_UNSUPPORTED]" in str(exc):
                    if ocr_trial:
                        pdf_mode, raw_non_empty, conversion_notice = _read_scanned_pdf_ocr_trial(
                            path, pdf_password=pdf_password
                        )
                        detected_fmt = pdf_mode
                    else:
                        raise FinDataError(
                            str(exc)
                            + " Options: export CSV/XLSX, use host multimodal vision, or explicitly opt into "
                            "`--ocr-trial` (see references/ocr-and-document-extraction.md)."
                        ) from exc
                else:
                    raise

        non_empty = [(rn, [clean_text_cell(c) for c in r]) for rn, r in raw_non_empty]
        suggested_skip = _suggest_header_skip_rows(non_empty)
        if skip_rows is None:
            non_empty = join_two_line_heading(non_empty)
            skip_rows = find_heading_row(non_empty)
        if as_shown and skip_rows < len(non_empty):
            commas = decimal_comma_columns(non_empty[skip_rows][1], [r for _, r in non_empty[skip_rows + 1:]], semicolon=False)
            non_empty, read_as = _as_shown(non_empty, skip_rows, commas)
            conversion_notice = " ".join(n for n in (conversion_notice, read_as) if n) or None
        above = [(rn, " | ".join(c for c in r if c)) for rn, r in non_empty[:skip_rows]]
        heading_row = non_empty[skip_rows][0] if skip_rows < len(non_empty) else 1
        raw_preview = [{"source_row": rn, "values": r} for rn, r in non_empty[:preview_rows]]
        headers, records = _build_tabular_records(non_empty, skip_rows=skip_rows, src_label=src_label)
        hint_headers, hint_records = (
            _build_tabular_records(non_empty, skip_rows=suggested_skip, src_label=src_label)
            if (skip_rows == 0 and suggested_skip > 0)
            else (headers, records)
        )

    elif detected_fmt in {"json", "jsonl"}:
        text, encoding_detected = read_text_auto(path)
        if detected_fmt == "json":
            loaded = json.loads(text, parse_float=Decimal)
            if isinstance(loaded, dict):
                raise NonTabularJSON(f"JSON file '{path}' must contain a list of row objects.")
            if not isinstance(loaded, list):
                raise FinDataError(f"JSON file '{path}' must contain a list of row objects.")
            enumerated = list(enumerate(loaded, start=1))
        else:
            enumerated = [(idx, json.loads(line, parse_float=Decimal)) for idx, line in iter_jsonl_lines(text)]
        if enumerated:
            header_seen: dict[str, None] = {}
            for _, obj in enumerated:
                if isinstance(obj, dict):
                    for k in obj:
                        ck = clean_text_cell(k)
                        if ck:
                            header_seen.setdefault(ck, None)
            headers = list(header_seen.keys())
        for rn, obj in enumerated:
            if not isinstance(obj, dict):
                raise FinDataError(f"Expected a JSON row object at row {rn} in '{path}'.")
            row_dict: dict[str, Any] = {
                clean_text_cell(k): ("" if v is None else clean_text_cell(v)) for k, v in obj.items()
            }
            row_dict["_source_file"] = path.name
            row_dict["_source_row"] = rn
            records.append(row_dict)
        raw_preview = [{"source_row": r["_source_row"], "values": r} for r in records[:preview_rows]]
        hint_headers, hint_records = headers, records

    else:
        raise FinDataError(
            f"Unsupported format '{detected_fmt}'. Supported: CSV, TSV, JSON, JSONL, XLSX, XLSM, ODS, XLS, PDF."
        )

    return {
        "file": path.name,
        "format": detected_fmt,
        "detected_format": detected_fmt,
        "conversion_notice": conversion_notice,
        "semicolon": detected_fmt == "csv" and delim == ";",
        "security_warnings": security_warnings,
        "encoding_detected": encoding_detected,
        "sheets": sheets,
        "selected_sheet": selected_sheet,
        "date1904": date1904,
        "skip_rows": skip_rows or 0,
        "title_lines": above,
        "heading_row": heading_row,
        "suggested_skip_rows": suggested_skip,
        "headers": headers,
        "hint_headers": hint_headers,
        "hint_records": hint_records,
        "total_rows": len(records),
        "raw_top_rows": raw_preview,
        "records": records,
    }


def _norm_hdr(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", clean_text_cell(header).lower()).strip()


_COLUMN_SYNONYMS: tuple[tuple[str, set[str]], ...] = (
    ("supplier_gstin", {"gstin", "gstin of supplier", "supplier gstin", "ctin", "vendor gstin", "party gstin"}),
    ("tax_id", {"pan", "pan no", "pan number", "tax id", "gstin uin", "vat number", "uk vat number", "trn", "uae trn", "tax registration number", "ein", "us ein", "tin", "fein"}),
    ("invoice_no", {"invoice no", "invoice number", "inv no", "inum", "vch no", "voucher no", "voucher number", "bill no", "bill number", "ntnum", "note number"}),
    ("payment_id", {"payment id", "chq ref no", "cheque ref no", "ref no cheque no", "ref no chq no", "chq no", "ch no", "utr", "utr no", "utr number", "instrument no", "transaction id", "transaction number", "txn id", "ref no", "reference no", "bacs ref", "faster payments ref", "ach trace", "wire ref", "check no"}),
    ("po_id", {"po id", "po no", "po number", "purchase order"}),
    ("grn_id", {"grn id", "grn no", "gr number", "goods receipt"}),
    ("date", {"date", "payment date", "date of payment", "document date", "invoice date", "po date", "receipt date", "value dt", "value date", "txn dt", "vch date", "voucher date", "txn date", "transaction date", "bill date", "post date", "postdate", "posted date", "posting date", "dt", "idt"}),
    ("due_date", {"due date", "payment due date"}),
    ("vendor_name", {"vendor name", "supplier", "supplier name", "party", "party name", "particulars", "narration", "trade name", "trdnm", "customer name", "payee", "payee name", "merchant", "contact", "contact name"}),
    ("vendor_id", {"vendor id", "supplier id", "party id", "account code"}),
    ("taxable_value", {"taxable value", "taxable amount", "txval", "assessable value", "net amount"}),
    ("igst", {"igst", "igst amount", "iamt"}),
    ("cgst", {"cgst", "cgst amount", "camt"}),
    ("sgst", {"sgst", "sgst amount", "utgst", "samt"}),
    ("cess", {"cess", "cess amount", "csamt"}),
    ("total_tax", {"total tax", "tax amount", "gst amount", "vat", "vat amount", "sales tax", "sales tax collected"}),
    ("itcavl", {"itc availability", "itcavl", "itc eligible", "itc eligibility"}),
    ("rcm", {"rcm", "rchrg", "reverse charge", "reverse charge applicable"}),
    ("doc_type", {"document type", "doc type", "voucher type", "vch type", "record type", "ntty"}),
    ("category", {"category", "expense head", "account code description", "publication description", "ledger"}),
    ("currency", {"currency", "curr", "ccy"}),
)

_DEBIT_SYNONYMS = {"withdrawal amt", "withdrawal", "withdrawals", "withdrawal amount", "debit", "debits", "debit amt", "debit amount", "dr amt", "money out"}
_CREDIT_SYNONYMS = {"deposit amt", "deposit", "deposits", "deposit amount", "credit", "credits", "credit amt", "credit amount", "cr amt", "money in"}
_DR_CR_SYNONYMS = {"dr cr", "dr or cr", "drcr", "cr dr", "polarity"}
_AMOUNT_SYNONYMS = {"amount", "transaction amount", "gross amt", "gross amount", "net amount", "invoice value", "po value", "receipt value", "total amount", "value"}


# Every word of a heading must come from one group's words, so 'Employee PF No' or 'Net Pay YTD' is left for a person to confirm.
_PERSON_WORDS = frozenset(["employee", "employees", "emp", "staff", "worker", "workman", "personnel", "payroll", "empleado", "trabajador", "employe", "salarie", "mitarbeiter"])
_ID_WORDS = frozenset(["id", "no", "nr", "num", "number", "code", "numero", "codigo", "nummer"])
_NAME_WORDS = frozenset(["name", "full", "nombre", "nom"])
_PAY_WORDS = frozenset(["pay", "salary", "salaries", "wage", "wages", "remuneration", "earnings", "earning", "salario", "sueldo", "salaire", "gehalt", "lohn"])
_PAYABLE_WORDS = frozenset(["payable", "paid", "payment"])
_NET_WORDS = frozenset(["net", "neto", "netto"])
_GROSS_WORDS = frozenset(["gross", "bruto", "brutto", "brut"])
_BANK_WORDS = frozenset(["bank", "bancaria", "bancaire", "banque", "banco"])
_ACCOUNT_WORDS = frozenset(["account", "acct", "acc", "ac", "cuenta", "compte", "konto"])
_PAYEE_WORDS = frozenset(["beneficiary", "payee", "recipient", "creditor"])
_LEAVE_WORDS = frozenset(["exit", "leaving", "termination", "relieving", "relieved", "separation", "left", "salida", "sortie"])
_APPROVE_WORDS = frozenset(["approved", "authorised", "authorized", "sanctioned", "approval", "authorisation", "authorization"])
_DATE_WORDS = frozenset(["date", "dt", "day", "fecha"])
_FILLER_WORDS = frozenset(["of", "the", "de", "del", "la", "du", "a", "s", "for", "monthly", "month", "this", "amount", "amt", "total"])
_WHOLE_HEADINGS = {
    "personalnummer": "employee_id", "matricule": "employee_id", "nettolohn": "net_pay", "nettogehalt": "net_pay",
    "bruttolohn": "gross_pay", "bruttogehalt": "gross_pay", "take home": "net_pay", "take home pay": "net_pay",
    "take home salary": "net_pay", "salary in hand": "net_pay", "lwd": "exit_date", "last day": "exit_date",
    "last working day": "exit_date", "last working date": "exit_date", "last day of work": "exit_date",
    "last day worked": "exit_date", "employment end date": "exit_date", "austrittsdatum": "exit_date",
    "approver": "approved_by", "approver name": "approved_by", "name of approver": "approved_by", "signed off by": "approved_by",
    "iban": "bank_account", "iban number": "bank_account", "iban no": "bank_account", "kontonummer": "bank_account",
}


def _heading_words(header: str) -> str:
    plain = unicodedata.normalize("NFKD", re.sub(r"\([^)]*\)", " ", clean_text_cell(header)))
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r"\ba c\b", "ac", _norm_hdr(re.sub(r"([a-z])([A-Z])", r"\1 \2", plain)))


def _people_field(header: str, *, payments: bool, people: bool, holders: bool) -> str:
    """The payroll, bank or approval field that a heading names in plain words, or nothing when it is unclear."""
    text = _heading_words(header)
    if text in _WHOLE_HEADINGS:
        field = _WHOLE_HEADINGS[text]
        return "beneficiary_account" if field == "bank_account" and payments else field
    words = set(text.split())
    said = words - _FILLER_WORDS

    def only(*groups: frozenset[str]) -> bool:
        return all(said & group for group in groups) and said <= frozenset().union(*groups)

    if only(_PERSON_WORDS, _ID_WORDS):
        return "employee_id"
    if only(_PERSON_WORDS, _NAME_WORDS) or said and said <= _PERSON_WORDS - {"payroll"}:
        return "employee_name"
    if only(_NET_WORDS, _PAY_WORDS) or only(_NET_WORDS, _PAY_WORDS, _PAYABLE_WORDS) or people and only(_NET_WORDS, _PAYABLE_WORDS):
        return "net_pay"
    if only(_GROSS_WORDS, _PAY_WORDS) or people and (only(_GROSS_WORDS, _PAYABLE_WORDS) or text == "total earnings"):
        return "gross_pay"
    if only(_LEAVE_WORDS, _DATE_WORDS) or people and "on" in said and only(_LEAVE_WORDS, frozenset({"on"})):
        return "exit_date"
    if "by" in words and only(_APPROVE_WORDS, frozenset({"by", "name"})):
        return "approved_by"
    if said <= _BANK_WORDS | _ACCOUNT_WORDS | _ID_WORDS | _PAYEE_WORDS | _PERSON_WORDS | {"salary", "vendor", "supplier"} and said & _ACCOUNT_WORDS and "code" not in said:
        if said & _PAYEE_WORDS:
            return "beneficiary_account" if payments else "bank_account"
        if said & _BANK_WORDS or "salary" in said or holders and said & _ID_WORDS:
            return "bank_account"
    return ""


def _people_columns(headers: list[str], *, payments: bool, holders: bool) -> dict[str, str]:
    """`holders` says each row is a supplier or a person, so a plain account number is their bank account."""
    found: dict[str, str] = {}
    for people in (False, True):
        if people and not found.keys() & {"employee_id", "employee_name", "net_pay", "gross_pay"}:
            break
        for header in headers:
            if header not in found.values() and (field := _people_field(header, payments=payments, people=people, holders=people or holders)):
                found.setdefault(field, header)
    if "employee_id" in found and "employee_name" not in found:
        name = next((h for h in headers if (said := set(_heading_words(h).split())) and said <= _NAME_WORDS), "")
        found.update({"employee_name": name} if name else {})
    return found


def missing_columns(
    path: str, rows: list[dict[str, Any]], fields: list[tuple[tuple[str, ...], str]],
) -> dict[str, Any] | None:
    """Say which fields a check needs and no row holds, with the headings seen and the command that maps them."""
    absent = [(names, use) for names, use in fields
              if not any(str(row.get(name) if row.get(name) is not None else "").strip() for row in rows for name in names)]
    if not rows or not absent:
        return None
    headers = list(dict.fromkeys(
        str(key) for row in rows for key in row if not str(key).startswith("_") and key not in {"source_file", "source_row"}))
    suggested, amounts = _suggest_column_mapping(headers, rows[:20])
    likely = {names[0]: heading for names, _ in absent for name in names
              if (heading := suggested.get(name) or (amounts.get("amount_col") if name == "amount" else ""))
              and heading not in names}
    empty = sorted({name for names, _ in absent for name in names if name in headers})
    command = f'python "{Path(__file__).resolve()}" inspect --input "{path}"'
    needs = "; ".join(f"{names[0]} (needed for {use})" for names, use in absent)
    detail = (f"{Path(path).name}: no usable column was found for {needs}. That part was not checked, so no finding here does not mean it is clear. "
              f"Headings seen: {', '.join(headers) or 'none'}. "
              + (f"These columns are there but blank in every row: {', '.join(empty)}. " if empty else "")
              + (f"Likely matches to confirm: {', '.join(f'{name} = {heading}' for name, heading in likely.items())}. " if likely else "")
              + f"Run {command} and then its map command with --columns-json, and use the mapped file.")
    return {"kind": "columns_not_recognised", "file": Path(path).name, "missing_columns": [names[0] for names, _ in absent],
            "headers_seen": headers, "likely_columns": likely, "map_command": command, "detail": detail}


def _suggest_column_mapping(
    headers: list[str],
    records: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    col_map: dict[str, str] = {}
    amt_opts: dict[str, Any] = {}
    used_sources: set[str] = set()
    norm_pairs = [(h, _norm_hdr(h)) for h in headers if h]

    for canonical, syns in _COLUMN_SYNONYMS:
        for orig, nh in norm_pairs:
            if orig in used_sources:
                continue
            if nh in syns:
                col_map[canonical] = orig
                used_sources.add(orig)
                break

    moves_money = any(nh in _DEBIT_SYNONYMS | _CREDIT_SYNONYMS | _AMOUNT_SYNONYMS for _, nh in norm_pairs)
    people_columns = _people_columns([h for h, _ in norm_pairs if h not in used_sources], payments="date" in col_map and moves_money,
                                     holders="vendor_name" in col_map and not moves_money)
    for canonical, orig in people_columns.items():
        col_map[canonical] = orig
        used_sources.add(orig)

    if "vendor_name" not in col_map:
        for orig, nh in norm_pairs:
            if orig not in used_sources and nh == "description":
                col_map["vendor_name"] = orig
                used_sources.add(orig)
                break

    debit_src = next((orig for orig, nh in norm_pairs if nh in _DEBIT_SYNONYMS), "")
    credit_src = next((orig for orig, nh in norm_pairs if nh in _CREDIT_SYNONYMS), "")
    drcr_src = next((orig for orig, nh in norm_pairs if nh in _DR_CR_SYNONYMS), "")
    if not drcr_src and records:
        for orig, nh in norm_pairs:
            if orig not in used_sources and nh in {"type", "txn type", "transaction type"}:
                vals = [
                    str(r.get(orig) or "").strip().lower().rstrip(".")
                    for r in records[:20]
                    if str(r.get(orig) or "").strip()
                ]
                if vals and set(vals) <= {"dr", "cr", "debit", "credit"}:
                    drcr_src = orig
                    break
    amt_src = next((orig for orig, nh in norm_pairs if nh in _AMOUNT_SYNONYMS), "")

    if debit_src or credit_src:
        if debit_src:
            amt_opts["debit_col"] = debit_src
        if credit_src:
            amt_opts["credit_col"] = credit_src
    elif drcr_src and amt_src:
        amt_opts["amount_col"] = amt_src
        amt_opts["dr_cr_col"] = drcr_src
    elif amt_src:
        col_map["amount"] = amt_src

    return col_map, amt_opts


def _suggest_date_format(records: list[dict[str, Any]], date_src_col: str) -> str | None:
    if not date_src_col:
        return None
    samples = []
    for r in records[:25]:
        s = str(r.get(date_src_col) or "").strip()
        if not s:
            continue
        low_s = s.lower()
        if re.match(r"^\*{3,}|^-{3,}", s) or any(
            tok in low_s for tok in ("end of statement", "closing balance", "grand total")
        ):
            continue
        samples.append(s)
    if not samples:
        return None

    has_serial = any(_EXCEL_SERIAL_RE.match(s) for s in samples)
    text_samples = [s for s in samples if not _EXCEL_SERIAL_RE.match(s)]
    if not text_samples:
        return "excel_serial" if has_serial else None

    for pat, fmt in (
        (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
        (re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{2}$"), "%d-%b-%y"),
        (re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{4}$"), "%d-%b-%Y"),
        (re.compile(r"^\d{1,2}/[A-Za-z]{3}/\d{4}$"), "%d/%b/%Y"),
        (re.compile(r"^\d{1,2}\s+[A-Za-z]{3}\s+\d{4}$"), "%d %b %Y"),
        (re.compile(r"^\d{1,2}\s+[A-Za-z]{3}\s+\d{2}$"), "%d %b %y"),
        (re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$"), "%d.%m.%Y"),
    ):
        if all(pat.match(s) for s in text_samples):
            return fmt

    num_pat = re.compile(r"^(\d{1,2})([/-])(\d{1,2})\2(\d{4})$")
    matches = [num_pat.match(s) for s in text_samples]
    if all(matches):
        seps = {m.group(2) for m in matches if m}
        if len(seps) == 1:
            sep = next(iter(seps))
            firsts = [int(m.group(1)) for m in matches if m]
            seconds = [int(m.group(3)) for m in matches if m]
            if any(x > 12 for x in firsts) and all(y <= 12 for y in seconds):
                return f"%d{sep}%m{sep}%Y"
            if any(y > 12 for y in seconds) and all(x <= 12 for x in firsts):
                return f"%m{sep}%d{sep}%Y"
            return "ambiguous_dmy_or_mdy"

    num_pat2 = re.compile(r"^(\d{1,2})([/-])(\d{1,2})\2(\d{2})$")
    matches2 = [num_pat2.match(s) for s in text_samples]
    if all(matches2):
        seps = {m.group(2) for m in matches2 if m}
        if len(seps) == 1:
            sep = next(iter(seps))
            firsts = [int(m.group(1)) for m in matches2 if m]
            seconds = [int(m.group(3)) for m in matches2 if m]
            if any(x > 12 for x in firsts) and all(y <= 12 for y in seconds):
                return f"%d{sep}%m{sep}%y"
            if any(y > 12 for y in seconds) and all(x <= 12 for x in firsts):
                return f"%m{sep}%d{sep}%y"
            return "ambiguous_dmy_or_mdy_2digit"
    return None


def _suggest_currency_hint(headers: list[str], records: list[dict[str, Any]]) -> str | None:
    blobs: list[str] = list(headers)
    for row in records[:15]:
        for k, v in row.items():
            if not str(k).startswith("_"):
                blobs.append(str(v))
    joined = " ".join(blobs)

    if "₹" in joined or re.search(r"\b(?:Rs\.?|INR)\b", joined, re.IGNORECASE):
        return "INR"
    if re.search(r"\b(?:UPI|NEFT|RTGS|IMPS|CPIN|HDFC|ICICI|SBI|KOTAK|AXIS BANK|TALLY|GSTIN|CGST|SGST|IGST|HSN)\b", joined, re.IGNORECASE):
        return "INR"
    if re.search(r"\b\d{1,2},\d{2},\d{3}(?:\.\d+)?\b", joined):
        return "INR"
    if "£" in joined or re.search(r"\b(?:GBP|BACS|FASTER\s+PAYMENTS|SORT\s+CODE|PAYE)\b", joined, re.IGNORECASE):
        return "GBP"
    if re.search(r"\b(?:AED|DHS|DIRHAM|WPS|EMIRATES\s+NBD|ADCB|FAB)\b", joined, re.IGNORECASE):
        return "AED"
    if "€" in joined or re.search(r"\bEUR\b", joined, re.IGNORECASE):
        return "EUR"
    if "$" in joined or re.search(r"\b(?:USD|ACH|FEDWIRE|FEIN|ZELLE|VENMO)\b", joined, re.IGNORECASE):
        return "USD"

    norm_hdrs = {_norm_hdr(h) for h in headers}
    if norm_hdrs & {"gstin", "supplier gstin", "gstin of supplier", "igst", "cgst", "sgst"}:
        return "INR"
    if norm_hdrs & {"vat number", "uk vat number", "sort code"}:
        return "GBP"
    if norm_hdrs & {"trn", "uae trn", "wps"}:
        return "AED"
    if norm_hdrs & {"ein", "us ein", "fein", "sales tax", "sales tax collected"}:
        return "USD"
    return None


def _excel_serial_to_iso(value: str, *, date1904: bool = False) -> str:
    dec = parse_decimal(value, field_name="excel_serial_date")
    days = int(dec)
    try:
        if date1904:
            return (date(1904, 1, 1) + timedelta(days=days)).isoformat()
        # Excel 1900 date system treats 1900 as a leap year (serial 60 = 1900-02-29)
        base = date(1899, 12, 31) if days < 60 else date(1899, 12, 30)
        return (base + timedelta(days=days)).isoformat()
    except (OverflowError, ValueError) as exc:
        raise FinDataError(f"Excel serial date out of valid calendar range: {value!r}") from exc


def cmd_inspect(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.input).expanduser().resolve()
    pdf_password = resolve_pdf_password(args)
    parsed = _read_raw_table(
        path,
        sheet=args.sheet,
        skip_rows=args.skip_rows,
        preview_rows=args.preview_rows,
        pdf_password=pdf_password,
        ocr_trial=bool(getattr(args, "ocr_trial", False)),
        allow_macro_readonly=bool(getattr(args, "allow_macro_readonly", False)),
    )
    sample = parsed["records"][: args.rows]
    hint_headers = parsed["hint_headers"]
    hint_records = parsed["hint_records"]
    sugg_map, sugg_amt_opts = _suggest_column_mapping(hint_headers, hint_records)
    sugg_date_fmt = _suggest_date_format(hint_records, sugg_map.get("date", ""))
    sugg_cur = _suggest_currency_hint(hint_headers, hint_records)
    total_rows = int(parsed["total_rows"])
    scale_advisory: dict[str, Any] | None = None
    if total_rows >= 25000:
        has_duckdb = importlib.util.find_spec("duckdb") is not None
        has_rapidfuzz = importlib.util.find_spec("rapidfuzz") is not None
        ext_script = (Path(__file__).resolve().parent / "extract_optional.py").resolve()
        scale_advisory = {
            "threshold_rows": 25000,
            "total_rows": total_rows,
            "duckdb_installed": has_duckdb,
            "rapidfuzz_installed": has_rapidfuzz,
            "recommended_profile_command": f'python "{ext_script}" duckdb-profile --input "{path}"',
            "recommended_query_tool": f'python "{ext_script}" duckdb-query',
            "install_scale_libs_command": dependency_command("--with-scale-libs"),
            "note": (
                f"Detected {total_rows} rows (>= 25,000). Small-business high-volume exports benefit from optional "
                "DuckDB SQL profiling/slicing and RapidFuzz matching (ask user permission before installing --with-scale-libs if missing)."
            ),
        }
    return {
        "file": parsed["file"],
        "resolved_path": str(path),
        "sha256": sha256_file(path),
        "format": parsed["format"],
        "detected_format": parsed["detected_format"],
        "conversion_notice": parsed["conversion_notice"],
        "security_warnings": parsed.get("security_warnings", []),
        "encoding_detected": parsed["encoding_detected"],
        "sheets": parsed["sheets"],
        "selected_sheet": parsed["selected_sheet"],
        "skip_rows": parsed["skip_rows"],
        "suggested_skip_rows": parsed["suggested_skip_rows"],
        "suggested_column_map": sugg_map,
        "suggested_amount_options": sugg_amt_opts,
        "suggested_date_format": sugg_date_fmt,
        "suggested_currency_hint": sugg_cur,
        "mapping_confidence": "unconfirmed_hint",
        "requires_confirmation": True,
        "saved_company_mappings": _matching_saved_mappings(
            headers=parsed["headers"],
            store_dir=getattr(args, "store_dir", ""),
            company_id=getattr(args, "company_id", ""),
        ),
        "scale_advisory": scale_advisory,
        "headers": parsed["headers"],
        "total_rows": parsed["total_rows"],
        "raw_top_rows": parsed["raw_top_rows"],
        "sample_rows": sample,
    }


def _matching_saved_mappings(
    *, headers: list[str], store_dir: str, company_id: str,
) -> list[dict[str, Any]]:
    if not store_dir or not company_id:
        return []
    from state_store import FinDetStateStore  # noqa: E402

    header_set = {str(h) for h in headers if str(h)}
    try:
        rows = FinDetStateStore(store_dir).get_semantic_mappings(company_id, mapping_kind="column_map")
    except FinDataError:
        return []
    matches: list[dict[str, Any]] = []
    for row in rows:
        cfg = row.get("mapping")
        if not isinstance(cfg, dict):
            continue
        cols = cfg.get("columns") or {}
        if not isinstance(cols, dict) or not cols:
            continue
        if all(str(src) in header_set for src in cols.values()):
            matches.append({
                "scope_key": row["scope_key"],
                "source_status": row["source_status"],
                "mapping": cfg,
            })
    return matches


def _resolve_map_options(args: argparse.Namespace) -> dict[str, Any]:
    """Merge optional profile/SQLite mapping preset with explicit CLI overrides."""
    preset_cfg: dict[str, Any] = {}
    if args.preset:
        if args.profile_dir:
            pfile = Path(args.profile_dir).expanduser() / "profile.json"
            profile = read_json(pfile)
            mappings = profile.get("mappings") or {}
            if args.preset not in mappings:
                raise FinDataError(f"Preset '{args.preset}' not found in '{pfile}'. Available: {sorted(mappings.keys())}")
            preset_cfg = dict(mappings[args.preset])
            if not preset_cfg.get("default_currency") and profile.get("currency"):
                preset_cfg["default_currency"] = profile["currency"]
        elif getattr(args, "store_dir", "") and getattr(args, "company_id", ""):
            from state_store import FinDetStateStore  # noqa: E402

            rows = FinDetStateStore(args.store_dir).get_semantic_mappings(args.company_id, mapping_kind="column_map")
            found = next((r for r in rows if r["scope_key"] == args.preset), None)
            if found is None or not isinstance(found.get("mapping"), dict):
                raise FinDataError(
                    f"SQLite mapping preset '{args.preset}' not found for company '{args.company_id}'."
                )
            preset_cfg = dict(found["mapping"])
        else:
            raise FinDataError("--preset requires --profile-dir or both --store-dir and --company-id.")

    col_map = load_json_object(args.columns_json) if args.columns_json else dict(preset_cfg.get("columns") or {})
    if not col_map:
        raise FinDataError("Provide --columns-json, --profile-dir + --preset, or --store-dir + --company-id + --preset.")

    static_vals = load_json_object(args.static_json) if args.static_json else dict(preset_cfg.get("static") or {})
    sheet = args.sheet if args.sheet else str(preset_cfg.get("sheet") or "")
    skip_rows = args.skip_rows if args.skip_rows is not None else int(preset_cfg.get("skip_rows") or 0)
    date_cols = set(args.date_col) if args.date_col else set(preset_cfg.get("date_col") or [])
    date_format = args.date_format if args.date_format else str(preset_cfg.get("date_format") or "%Y-%m-%d")
    excel_date_cols = set(args.excel_date_col) if args.excel_date_col else set(preset_cfg.get("excel_date_col") or [])
    debit_col = args.debit_col if args.debit_col else str(preset_cfg.get("debit_col") or "")
    credit_col = args.credit_col if args.credit_col else str(preset_cfg.get("credit_col") or "")
    amount_col = args.amount_col if args.amount_col else str(preset_cfg.get("amount_col") or "")
    dr_cr_col = args.dr_cr_col if args.dr_cr_col else str(preset_cfg.get("dr_cr_col") or "")
    sign = args.debit_credit_sign if args.debit_credit_sign else str(preset_cfg.get("debit_credit_sign") or "debit_positive")
    default_cur = (args.default_currency if args.default_currency else str(preset_cfg.get("default_currency") or "")).strip().upper()
    require_cols = (
        [str(c).strip() for c in args.require_cols if str(c).strip()]
        if args.require_cols
        else [str(c).strip() for c in (preset_cfg.get("require_cols") or []) if str(c).strip()]
    )
    drop_row_regex = args.drop_row_regex if args.drop_row_regex else str(preset_cfg.get("drop_row_regex") or "")
    if skip_rows < 0:
        raise FinDataError("--skip-rows must be >= 0.")
    return {
        "col_map": col_map,
        "static_vals": static_vals,
        "sheet": sheet,
        "skip_rows": skip_rows,
        "date_cols": date_cols,
        "date_format": date_format,
        "excel_date_cols": excel_date_cols,
        "debit_col": debit_col,
        "credit_col": credit_col,
        "amount_col": amount_col,
        "dr_cr_col": dr_cr_col,
        "sign": sign,
        "default_cur": default_cur,
        "require_cols": require_cols,
        "drop_row_regex": drop_row_regex,
        "ocr_trial": bool(getattr(args, "ocr_trial", False)),
        "allow_macro_readonly": bool(getattr(args, "allow_macro_readonly", False)),
    }


def _should_skip_raw_row(
    row: dict[str, Any],
    *,
    drop_pattern: re.Pattern[str] | None,
    opts: dict[str, Any],
) -> bool:
    if drop_pattern is not None:
        raw_text = " | ".join(
            str(v).strip() for k, v in row.items() if isinstance(k, str) and not k.startswith("_") and str(v).strip()
        )
        if drop_pattern.search(raw_text):
            return True

    col_map = opts["col_map"]
    static_vals = opts["static_vals"]
    debit_col = opts["debit_col"]
    credit_col = opts["credit_col"]
    amount_col = opts["amount_col"]

    for req in opts["require_cols"]:
        if req == "amount" and (debit_col or credit_col or amount_col):
            active_cols = [c for c in (debit_col, credit_col, amount_col) if c]
            if all(str(row.get(c, "")).strip().lower() in _EMPTY_NUM_TOKENS for c in active_cols):
                return True
        elif req == "amount" and "amount" in col_map:
            if str(row.get(str(col_map["amount"]), "")).strip().lower() in _EMPTY_NUM_TOKENS:
                return True
        elif req in col_map:
            if str(row.get(str(col_map[req]), "")).strip() == "":
                return True
        elif req not in static_vals and str(row.get(req, "")).strip() == "":
            return True
    return False


_DR_CR_ALIASES = {
    "": "",
    "dr": "dr",
    "debit": "dr",
    "d": "dr",
    "cr": "cr",
    "credit": "cr",
    "c": "cr",
}


def _parse_amount_with_dr_cr(
    raw_amt: str,
    raw_drcr: str,
    *,
    col_label: str,
    sign_mode: str,
) -> Decimal:
    text = raw_amt.strip()
    if text.lower() in _EMPTY_NUM_TOKENS:
        return Decimal("0")

    inline_tag = ""
    m = _DR_CR_SUFFIX_RE.match(text)
    if m and m.group(1).strip():
        text = m.group(1).strip()
        inline_tag = m.group(2).lower()

    sep_raw = raw_drcr.strip().lower().rstrip(".")
    if sep_raw and sep_raw not in _DR_CR_ALIASES:
        raise FinDataError(
            f"Unrecognized Dr/Cr polarity token {raw_drcr!r} for amount column '{col_label}'."
        )
    if inline_tag and inline_tag not in _DR_CR_ALIASES:
        raise FinDataError(
            f"Unrecognized inline Dr/Cr polarity token {inline_tag!r} for amount column '{col_label}'."
        )
    if inline_tag and sep_raw and _DR_CR_ALIASES[inline_tag] != _DR_CR_ALIASES[sep_raw]:
        raise FinDataError(
            f"Conflicting Dr/Cr polarity tokens ({inline_tag!r} vs {raw_drcr!r}) for amount column '{col_label}'."
        )
    drcr_raw = sep_raw or inline_tag
    drcr = _DR_CR_ALIASES[drcr_raw]
    val = parse_decimal(text, col_label)
    if drcr and val < Decimal("0"):
        raise FinDataError(
            f"Negative amount {raw_amt!r} paired with Dr/Cr token {raw_drcr or inline_tag!r} in '{col_label}'."
        )
    if drcr == "dr":
        return val if sign_mode == "debit_positive" else -val
    if drcr == "cr":
        return -val if sign_mode == "debit_positive" else val
    return val


def cmd_map(args: argparse.Namespace) -> dict[str, Any]:
    opts = _resolve_map_options(args)
    raw_inputs = args.input if isinstance(args.input, list) else [args.input]
    paths = [Path(p).expanduser().resolve() for p in raw_inputs]
    if len(paths) != len(set(paths)):
        raise FinDataError("The same source was supplied more than once. Include each input file once.")
    check_intake(paths, ocr=bool(getattr(args, "ocr_trial", False)))
    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, paths)
    pdf_password = resolve_pdf_password(args)
    col_map = opts["col_map"]
    static_vals = opts["static_vals"]
    date_cols = opts["date_cols"]
    excel_date_cols = opts["excel_date_cols"]
    default_cur = opts["default_cur"]
    debit_col = opts["debit_col"]
    credit_col = opts["credit_col"]
    amount_col = opts["amount_col"]
    dr_cr_col = opts["dr_cr_col"]
    drop_pattern = compile_safe_regex(opts["drop_row_regex"], label="--drop-row-regex", error_cls=FinDataError) if opts["drop_row_regex"] else None

    target_cols = list(col_map.keys())
    for k in static_vals:
        if k not in target_cols:
            target_cols.append(k)
    if (debit_col or credit_col or amount_col) and "amount" not in target_cols:
        target_cols.append("amount")
    if default_cur and "currency" not in target_cols:
        target_cols.append("currency")
    for prov_col in ("source_file", "source_row"):
        if prov_col not in target_cols:
            target_cols.append(prov_col)

    mapped_rows: list[dict[str, Any]] = []
    skipped_row_numbers: list[Any] = []
    selected_sheets: list[str] = []
    encodings_detected: dict[str, str] = {}
    detected_formats: dict[str, str] = {}
    conversion_notices: dict[str, str] = {}
    security_warnings_all: list[str] = []
    multi_file = len(paths) > 1
    name_counts: dict[str, int] = {}
    for p in paths:
        name_counts[p.name] = name_counts.get(p.name, 0) + 1
    used_labels: set[str] = set()
    path_labels: list[str] = []
    for p in paths:
        lbl = p.name if name_counts[p.name] == 1 else f"{p.parent.name}/{p.name}"
        if lbl in used_labels:
            lbl = str(p)
        used_labels.add(lbl)
        path_labels.append(lbl)

    for path, path_lbl in zip(paths, path_labels):
        parsed = _read_raw_table(
            path,
            sheet=opts["sheet"],
            skip_rows=opts["skip_rows"],
            pdf_password=pdf_password,
            ocr_trial=opts["ocr_trial"],
            allow_macro_readonly=opts["allow_macro_readonly"],
        )
        headers = parsed["headers"]
        validate_unique_headers(headers, path.name)
        requested_headers = {col for col in (*col_map.values(), debit_col, credit_col, amount_col, dr_cr_col) if col}
        unknown_headers = sorted(requested_headers.difference(headers))
        if unknown_headers:
            raise FinDataError(f"Mapped columns missing from '{path.name}': {', '.join(unknown_headers)}.")
        is_xlsx = parsed["format"] in {"xlsx", "xlsm"}
        date1904 = bool(parsed.get("date1904", False))
        encodings_detected[path_lbl] = parsed["encoding_detected"]
        detected_formats[path_lbl] = parsed["detected_format"]
        for sw in parsed.get("security_warnings") or []:
            if sw not in security_warnings_all:
                security_warnings_all.append(sw)
        if parsed["conversion_notice"]:
            conversion_notices[path_lbl] = parsed["conversion_notice"]
        if parsed["selected_sheet"]:
            selected_sheets.append(parsed["selected_sheet"])

        has_colliding_name = name_counts[path.name] > 1
        for row in parsed["records"]:
            if _should_skip_raw_row(row, drop_pattern=drop_pattern, opts=opts):
                skipped_row_numbers.append(f"{path_lbl}:{row['_source_row']}" if multi_file else row["_source_row"])
                continue

            out: dict[str, Any] = {}
            for dst_col, src_col in col_map.items():
                val = clean_text_cell(row.get(str(src_col), ""))
                if dst_col in excel_date_cols and val:
                    val = _excel_serial_to_iso(val, date1904=date1904)
                elif dst_col in date_cols and val:
                    try:
                        val = parse_date(val, field_name=dst_col, fmt=opts["date_format"]).isoformat()
                    except FinDataError:
                        if is_xlsx and _EXCEL_SERIAL_RE.match(val):
                            val = _excel_serial_to_iso(val, date1904=date1904)
                        else:
                            raise
                out[dst_col] = val

            has_mapped_val = any(str(v or "").strip() for v in out.values())
            has_amt_val = any(
                clean_text_cell(row.get(c, "")).lower() not in _EMPTY_NUM_TOKENS
                for c in (debit_col, credit_col, amount_col)
                if c
            )
            if not has_mapped_val and not has_amt_val:
                skipped_row_numbers.append(f"{path_lbl}:{row['_source_row']}" if multi_file else row["_source_row"])
                continue

            for k, v in static_vals.items():
                if not str(out.get(k) or "").strip():
                    out[k] = str(v)

            source_amounts = [out.get("amount")]
            source_amounts.extend(row.get(col) for col in (debit_col, credit_col, amount_col) if col)
            explicit_currency = str(out.get("currency") or "").strip().upper()
            currencies = {tag for value in source_amounts if (tag := amount_currency(value))}
            if explicit_currency:
                currencies.add(explicit_currency)
            if len(currencies) > 1:
                raise FinDataError(f"Conflicting amount currencies in '{path.name}' at row {row['_source_row']}: {', '.join(sorted(currencies))}.")
            if currencies and not explicit_currency:
                out["currency"] = next(iter(currencies))
                if "currency" not in target_cols:
                    target_cols.append("currency")

            if debit_col or credit_col:
                debit_raw = clean_text_cell(row.get(debit_col, "")) if debit_col else ""
                credit_raw = clean_text_cell(row.get(credit_col, "")) if credit_col else ""
                debit = Decimal("0") if debit_raw.lower() in _EMPTY_NUM_TOKENS else parse_decimal(debit_raw, debit_col)
                credit = Decimal("0") if credit_raw.lower() in _EMPTY_NUM_TOKENS else parse_decimal(credit_raw, credit_col)
                net = (debit - credit) if opts["sign"] == "debit_positive" else (credit - debit)
                out["amount"] = format(net, "f")
            elif amount_col:
                raw_amt = clean_text_cell(row.get(amount_col, ""))
                raw_drcr = clean_text_cell(row.get(dr_cr_col, "")) if dr_cr_col else ""
                net = _parse_amount_with_dr_cr(raw_amt, raw_drcr, col_label=amount_col, sign_mode=opts["sign"])
                out["amount"] = format(net, "f")

            if default_cur and not str(out.get("currency") or "").strip():
                out["currency"] = default_cur

            raw_src_file = str(row["_source_file"])
            out["source_file"] = (
                raw_src_file.replace(path.name, path_lbl, 1)
                if has_colliding_name and raw_src_file.startswith(path.name)
                else raw_src_file
            )
            out["source_row"] = row["_source_row"]
            mapped_rows.append(out)

    allow_non_private = bool(getattr(args, "allow_non_private_dir", False))
    if not allow_non_private and args.case_dir:
        manifest_path = Path(args.case_dir).expanduser() / "evidence-manifest.json"
        if manifest_path.exists():
            allow_non_private = bool(read_json(manifest_path).get("case_meta", {}).get("allow_non_private_dir", False))

    check_safe_private_dir(out_path.parent, allow_non_private=allow_non_private)
    suffix = out_path.suffix.lower()
    if suffix == ".json":
        content = json.dumps(mapped_rows, ensure_ascii=False) + "\n"
    elif suffix in {".jsonl", ".ndjson"}:
        content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in mapped_rows)
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=target_cols, lineterminator="\n")
        writer.writeheader()
        writer.writerows(mapped_rows)
        content = buf.getvalue()
    atomic_write_text(out_path, content)

    sha_map = {lbl: sha256_file(p) for p, lbl in zip(paths, path_labels)}
    top_notice = (
        next(iter(conversion_notices.values()))
        if len(conversion_notices) == 1 and len(paths) == 1
        else ("; ".join(f"{k}: {v}" for k, v in conversion_notices.items()) if conversion_notices else None)
    )
    summary = {
        "status": "mapped",
        "input_file": str(paths[0]),
        "input_files": [str(p) for p in paths],
        "input_sha256": sha_map[path_labels[0]],
        "input_sha256_map": sha_map,
        "detected_format": detected_formats[path_labels[0]] if len(paths) == 1 else detected_formats,
        "conversion_notice": top_notice,
        "conversion_notices": conversion_notices,
        "security_warnings": security_warnings_all,
        "encodings_detected": encodings_detected,
        "selected_sheet": selected_sheets[0] if len(selected_sheets) == 1 else (selected_sheets or None),
        "preset": args.preset or None,
        "rows_written": len(mapped_rows),
        "skipped_rows_count": len(skipped_row_numbers),
        "skipped_row_numbers": skipped_row_numbers[:50],
        "out_file": str(out_path),
        "output_format": suffix[1:] if suffix in {".json", ".jsonl", ".ndjson"} else "csv",
        "columns": target_cols,
    }
    if getattr(args, "store_dir", "") and getattr(args, "company_id", "") and getattr(args, "save_mapping_key", ""):
        from state_store import FinDetStateStore  # noqa: E402

        store = FinDetStateStore(args.store_dir)
        try:
            store.load_control_context(args.company_id)
        except FinDataError:
            store.upsert_company(
                company_id=args.company_id,
                name=args.company_id,
                default_currency=default_cur or "",
            )
        saved_cfg: dict[str, Any] = {
            "columns": col_map,
            **({"static": opts["static_vals"]} if opts["static_vals"] else {}),
            **({"sheet": summary["selected_sheet"]} if summary["selected_sheet"] else {}),
            **({"skip_rows": opts["skip_rows"]} if opts["skip_rows"] else {}),
            **({"date_col": sorted(date_cols)} if date_cols else {}),
            **({"date_format": opts["date_format"]} if date_cols else {}),
            **({"default_currency": default_cur} if default_cur else {}),
            **({"debit_col": opts["debit_col"]} if opts["debit_col"] else {}),
            **({"credit_col": opts["credit_col"]} if opts["credit_col"] else {}),
            **({"amount_col": opts["amount_col"]} if opts["amount_col"] else {}),
            **({"dr_cr_col": opts["dr_cr_col"]} if opts["dr_cr_col"] else {}),
            **({"require_cols": opts["require_cols"]} if opts["require_cols"] else {}),
        }
        store.upsert_semantic_mapping(
            company_id=args.company_id,
            mapping_kind="column_map",
            scope_key=args.save_mapping_key,
            mapping=saved_cfg,
            source_status="user_confirmed",
            provenance=str(paths[0]),
        )
        summary["saved_mapping_key"] = args.save_mapping_key
    if args.case_dir:
        src_desc = ", ".join(p.name for p in paths)
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "map_table",
                "tool": "map_table.py",
                "inputs": {
                    "input_file": str(paths[0]),
                    "input_files": [str(p) for p in paths],
                    "sheet": summary["selected_sheet"],
                    "skip_rows": opts["skip_rows"],
                    "preset": args.preset or None,
                    "column_map": col_map,
                    "date_format": opts["date_format"] if date_cols else None,
                    "default_currency": default_cur or None,
                },
                "outputs": {
                    "out_file": str(out_path),
                    "rows_written": len(mapped_rows),
                    "skipped_rows_count": len(skipped_row_numbers),
                    "skipped_row_numbers": skipped_row_numbers[:50],
                    "conversion_notices": conversion_notices,
                },
                "summary": f"Mapped {len(mapped_rows)} rows from {src_desc} into {out_path.name} (skipped {len(skipped_row_numbers)} footer/blank rows).",
            },
        )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect and deterministically map CSV/XLSX/JSON files for FinDet.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_insp = sub.add_parser("inspect", help="Preview sheets, headers, and sample rows with provenance.")
    p_insp.add_argument("--input", required=True)
    p_insp.add_argument("--sheet", default="")
    p_insp.add_argument("--skip-rows", type=int, default=0)
    p_insp.add_argument("--rows", type=int, default=5)
    p_insp.add_argument("--preview-rows", type=int, default=15)
    add_pdf_password_options(p_insp)
    p_insp.add_argument("--store-dir", default="", help="Optional FinDet local SQLite state directory to look up saved company mappings.")
    p_insp.add_argument("--company-id", default="", help="Optional company identifier in SQLite state.")
    p_insp.add_argument("--ocr-trial", action="store_true", help="Enable experimental local CPU OCR on scanned PDFs and photographs/scans of printed documents (requires user-approved requirements-ocr-trial.txt).")
    p_insp.add_argument("--allow-macro-readonly", action="store_true", help="Explicitly allow read-only cell inspection via xlrd when an OLE2 .xls contains VBA macro streams.")

    p_map = sub.add_parser("map", help="Transform authorized tables into CSV, JSON or JSON Lines with original source locations.")
    p_map.add_argument("--input", action="append", required=True, help="Input file path (pass multiple times to merge monthly files).")
    p_map.add_argument("--out", required=True, help="Use .csv, .json, .jsonl or .ndjson. With --case-dir, use working/name.csv or an absolute case path.")
    p_map.add_argument("--columns-json", default="", help="JSON object or @path/to/map.json mapping canonical->source.")
    p_map.add_argument("--profile-dir", default="", help="Optional company profile dir containing saved mapping presets.")
    p_map.add_argument("--preset", default="", help="Saved mapping preset name in profile.json or SQLite state.")
    p_map.add_argument("--store-dir", default="", help="Optional FinDet local SQLite state directory for saved company mappings.")
    p_map.add_argument("--company-id", default="", help="Optional company identifier in SQLite state.")
    p_map.add_argument("--save-mapping-key", default="", help="Optional key to persist this confirmed column mapping into SQLite.")
    p_map.add_argument("--sheet", default="")
    p_map.add_argument("--skip-rows", type=int, default=None)
    p_map.add_argument("--date-col", action="append", default=[], help="Canonical date column(s) to parse to YYYY-MM-DD.")
    p_map.add_argument("--date-format", default="", help="Input strptime format for --date-col (default: %%Y-%%m-%%d).")
    p_map.add_argument("--excel-date-col", action="append", default=[], help="Canonical date column(s) stored as Excel serial numbers.")
    p_map.add_argument("--debit-col", default="", help="Optional source debit column to combine with --credit-col.")
    p_map.add_argument("--credit-col", default="", help="Optional source credit column to combine with --debit-col.")
    p_map.add_argument("--amount-col", default="", help="Optional single amount column (supports inline Dr/Cr or --dr-cr-col).")
    p_map.add_argument("--dr-cr-col", default="", help="Optional separate Dr/Cr polarity column paired with --amount-col.")
    p_map.add_argument("--debit-credit-sign", choices=("debit_positive", "credit_positive"), default="")
    p_map.add_argument("--require-cols", action="append", default=[], help="Canonical column(s) that must be non-empty; skips footer/blank rows.")
    p_map.add_argument("--drop-row-regex", default="", help="Case-insensitive regex against joined raw row cells to skip footers/totals.")
    p_map.add_argument("--default-currency", default="")
    p_map.add_argument("--static-json", default="", help="Optional constant canonical fields JSON object or file.")
    add_pdf_password_options(p_map)
    p_map.add_argument("--ocr-trial", action="store_true", help="Enable experimental local CPU OCR on scanned PDFs and photographs/scans of printed documents (requires user-approved requirements-ocr-trial.txt).")
    p_map.add_argument("--allow-macro-readonly", action="store_true", help="Explicitly allow read-only cell mapping via xlrd when an OLE2 .xls contains VBA macro streams.")
    p_map.add_argument("--case-dir", default="", help="Optional case directory to journal this mapping run.")
    p_map.add_argument("--allow-non-private-dir", action="store_true", help="Allow writing --out inside Git or cloud-synced directories.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        res = cmd_inspect(args) if args.command == "inspect" else cmd_map(args)
    except (
        FinDataError,
        CaseError,
        FileNotFoundError,
        TypeError,
        ValueError,
        KeyError,
        OSError,
        re.error,
        DecimalException,
        zipfile.BadZipFile,
        ET.ParseError,
    ) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
