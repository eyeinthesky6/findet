#!/usr/bin/env python3
"""Inspect messy spreadsheets/exports and deterministically map them into FinDet working CSVs.

Supports CSV, TSV, JSON, JSONL, and standard `.xlsx` workbooks using Python 3.9+
standard library only (`zipfile` + `xml.etree.ElementTree`). Preserves exact
`source_file` and 1-based `source_row` provenance on every mapped row so downstream
checks cite the user's original document rather than temporary working files.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, read_json
from finmath import FinDataError, load_json_object, parse_date, parse_decimal, sha256_file

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_EMPTY_NUM_TOKENS = {"", "-", "--", "—", "nil", "n/a", "na"}
_DR_CR_SUFFIX_RE = re.compile(r"^(.*?)\s*(dr|cr)\.?$", re.IGNORECASE)
_EXCEL_SERIAL_RE = re.compile(r"^\d{5}(?:\.\d+)?$")
_PURE_NUM_SEP_RE = re.compile(r"^[\d,.\-+/:\s]+$")


def _suggest_header_skip_rows(non_empty: list[tuple[int, list[str]]]) -> int:
    """Return 0-based index of the first likely multi-column header row."""
    for idx, (_, row) in enumerate(non_empty):
        cells = [str(c).strip() for c in row if str(c).strip()]
        if len(cells) < 3:
            continue
        text_headers = [
            c for c in cells if any(ch.isalpha() for ch in c) and not _PURE_NUM_SEP_RE.match(c)
        ]
        if len(text_headers) >= 2:
            return idx
    return 0


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _col_letters_to_idx(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xlsx_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for si in root:
        if _local_tag(si.tag) != "si":
            continue
        parts = [el.text or "" for el in si.iter() if _local_tag(el.tag) == "t"]
        strings.append("".join(parts))
    return strings


def _list_xlsx_sheets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return ordered list of (sheet_name, zip_member_path) from an .xlsx archive."""
    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
    rel_map: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in zf.namelist():
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rels_root:
            if _local_tag(rel.tag) != "Relationship":
                continue
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "").lstrip("/")
            if target and not target.startswith("xl/"):
                target = f"xl/{target}"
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


def _extract_xlsx_cell(cell: ET.Element, shared_strings: list[str]) -> str:
    ctype = cell.attrib.get("t", "n")
    if ctype == "inlineStr":
        return "".join(el.text or "" for el in cell.iter() if _local_tag(el.tag) == "t")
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


def _read_xlsx_rows(path: Path, sheet_name: str = "") -> tuple[list[str], str, list[tuple[int, list[str]]]]:
    """Read raw rows as (all_sheets, selected_sheet, [(1_based_row_num, cells), ...])."""
    with zipfile.ZipFile(path, "r") as zf:
        sheets = _list_xlsx_sheets(zf)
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
        ws_root = ET.fromstring(zf.read(member))
        rows: list[tuple[int, list[str]]] = []
        seq_row = 0
        for el in ws_root.iter():
            if _local_tag(el.tag) != "row":
                continue
            seq_row += 1
            row_num = int(el.attrib.get("r", seq_row))
            sparse: dict[int, str] = {}
            max_col = -1
            for cell in el:
                if _local_tag(cell.tag) != "c":
                    continue
                ref = cell.attrib.get("r", "")
                m = _CELL_REF_RE.match(ref)
                c_idx = _col_letters_to_idx(m.group(1)) if m else (max_col + 1)
                max_col = max(max_col, c_idx)
                sparse[c_idx] = _extract_xlsx_cell(cell, shared)
            if max_col < 0:
                continue
            vals = [sparse.get(i, "") for i in range(max_col + 1)]
            if any(v.strip() for v in vals):
                rows.append((row_num, vals))
        return sheet_names, selected_name, rows


def _read_raw_table(
    path: Path,
    *,
    sheet: str = "",
    skip_rows: int = 0,
    preview_rows: int = 15,
) -> dict[str, Any]:
    """Read CSV, TSV, JSON, JSONL, or XLSX into headers and provenance-tagged dicts."""
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    sheets: list[str] = []
    selected_sheet = ""
    raw_preview: list[dict[str, Any]] = []
    headers: list[str] = []
    records: list[dict[str, Any]] = []
    suggested_skip = 0

    if suffix in {".csv", ".tsv"}:
        delim = "\t" if suffix == ".tsv" else ","
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            all_rows = list(enumerate(csv.reader(handle, delimiter=delim), start=1))
        non_empty = [(rn, r) for rn, r in all_rows if any(c.strip() for c in r)]
        suggested_skip = _suggest_header_skip_rows(non_empty)
        for rn, r in non_empty[:preview_rows]:
            raw_preview.append({"source_row": rn, "values": r})
        if skip_rows >= len(non_empty):
            raise FinDataError(f"--skip-rows {skip_rows} exceeds non-empty row count ({len(non_empty)}).")
        _, header_row = non_empty[skip_rows]
        headers = [h.strip() for h in header_row]
        for rn, r in non_empty[skip_rows + 1 :]:
            row_dict = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers)) if headers[i]}
            row_dict["_source_file"] = path.name
            row_dict["_source_row"] = rn
            records.append(row_dict)

    elif suffix == ".xlsx":
        sheets, selected_sheet, non_empty = _read_xlsx_rows(path, sheet_name=sheet)
        suggested_skip = _suggest_header_skip_rows(non_empty)
        for rn, r in non_empty[:preview_rows]:
            raw_preview.append({"source_row": rn, "values": r})
        if skip_rows >= len(non_empty):
            raise FinDataError(f"--skip-rows {skip_rows} exceeds non-empty row count ({len(non_empty)}).")
        _, header_row = non_empty[skip_rows]
        headers = [h.strip() for h in header_row]
        src_label = f"{path.name}#{selected_sheet}" if selected_sheet else path.name
        for rn, r in non_empty[skip_rows + 1 :]:
            row_dict = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers)) if headers[i]}
            row_dict["_source_file"] = src_label
            row_dict["_source_row"] = rn
            records.append(row_dict)

    elif suffix in {".json", ".jsonl", ".ndjson"}:
        if suffix == ".json":
            loaded = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
            if not isinstance(loaded, list):
                raise FinDataError(f"JSON file '{path}' must contain a list of row objects.")
            enumerated = list(enumerate(loaded, start=1))
        else:
            enumerated = []
            with open(path, "r", encoding="utf-8-sig") as handle:
                for idx, line in enumerate(handle, start=1):
                    if line.strip():
                        enumerated.append((idx, json.loads(line, parse_float=Decimal)))
        if enumerated:
            headers = list(enumerated[0][1].keys())
        for rn, obj in enumerated:
            row_dict = {k: ("" if v is None else str(v)) for k, v in obj.items()}
            row_dict["_source_file"] = path.name
            row_dict["_source_row"] = rn
            records.append(row_dict)
        raw_preview = [{"source_row": r["_source_row"], "values": r} for r in records[:preview_rows]]

    else:
        raise FinDataError(f"Unsupported format '{suffix}'. Supported: CSV, TSV, JSON, JSONL, XLSX.")

    return {
        "file": path.name,
        "format": suffix.lstrip("."),
        "sheets": sheets,
        "selected_sheet": selected_sheet,
        "skip_rows": skip_rows,
        "suggested_skip_rows": suggested_skip,
        "headers": headers,
        "total_rows": len(records),
        "raw_top_rows": raw_preview,
        "records": records,
    }


def _excel_serial_to_iso(value: str) -> str:
    dec = parse_decimal(value, field_name="excel_serial_date")
    days = int(dec)
    # Excel 1900 date system treats 1900 as a leap year (serial 60 = 1900-02-29)
    base = date(1899, 12, 31) if days < 60 else date(1899, 12, 30)
    return (base + timedelta(days=days)).isoformat()


def cmd_inspect(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.input).expanduser().resolve()
    parsed = _read_raw_table(path, sheet=args.sheet, skip_rows=args.skip_rows, preview_rows=args.preview_rows)
    sample = parsed["records"][: args.rows]
    return {
        "file": parsed["file"],
        "resolved_path": str(path),
        "sha256": sha256_file(path),
        "format": parsed["format"],
        "sheets": parsed["sheets"],
        "selected_sheet": parsed["selected_sheet"],
        "skip_rows": parsed["skip_rows"],
        "suggested_skip_rows": parsed["suggested_skip_rows"],
        "headers": parsed["headers"],
        "total_rows": parsed["total_rows"],
        "raw_top_rows": parsed["raw_top_rows"],
        "sample_rows": sample,
    }


def _resolve_map_options(args: argparse.Namespace) -> dict[str, Any]:
    """Merge optional profile mapping preset with explicit CLI overrides."""
    preset_cfg: dict[str, Any] = {}
    if args.preset:
        if not args.profile_dir:
            raise FinDataError("--preset requires --profile-dir.")
        pfile = Path(args.profile_dir).expanduser() / "profile.json"
        profile = read_json(pfile)
        mappings = profile.get("mappings") or {}
        if args.preset not in mappings:
            raise FinDataError(f"Preset '{args.preset}' not found in '{pfile}'. Available: {sorted(mappings.keys())}")
        preset_cfg = dict(mappings[args.preset])
        if not preset_cfg.get("default_currency") and profile.get("currency"):
            preset_cfg["default_currency"] = profile["currency"]

    col_map = load_json_object(args.columns_json) if args.columns_json else dict(preset_cfg.get("columns") or {})
    if not col_map:
        raise FinDataError("Provide --columns-json or --profile-dir + --preset with a saved column map.")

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
    }


def _should_skip_raw_row(
    row: dict[str, Any],
    *,
    drop_pattern: re.Pattern[str] | None,
    opts: dict[str, Any],
) -> bool:
    if drop_pattern is not None:
        raw_text = " | ".join(
            str(v).strip() for k, v in row.items() if not k.startswith("_") and str(v).strip()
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
        elif req in col_map:
            if str(row.get(str(col_map[req]), "")).strip() == "":
                return True
        elif req not in static_vals:
            if str(row.get(req, "")).strip() == "":
                return True
    return False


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

    drcr = raw_drcr.strip().lower().rstrip(".") if raw_drcr.strip() else inline_tag
    val = parse_decimal(text, col_label)
    if drcr == "dr":
        return abs(val) if sign_mode == "debit_positive" else -abs(val)
    if drcr == "cr":
        return -abs(val) if sign_mode == "debit_positive" else abs(val)
    return val


def cmd_map(args: argparse.Namespace) -> dict[str, Any]:
    opts = _resolve_map_options(args)
    path = Path(args.input).expanduser().resolve()
    parsed = _read_raw_table(path, sheet=opts["sheet"], skip_rows=opts["skip_rows"])
    col_map = opts["col_map"]
    static_vals = opts["static_vals"]
    date_cols = opts["date_cols"]
    excel_date_cols = opts["excel_date_cols"]
    default_cur = opts["default_cur"]
    debit_col = opts["debit_col"]
    credit_col = opts["credit_col"]
    amount_col = opts["amount_col"]
    dr_cr_col = opts["dr_cr_col"]
    is_xlsx = parsed["format"] == "xlsx"
    drop_pattern = re.compile(opts["drop_row_regex"], re.IGNORECASE) if opts["drop_row_regex"] else None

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
    for row in parsed["records"]:
        if _should_skip_raw_row(row, drop_pattern=drop_pattern, opts=opts):
            skipped_row_numbers.append(row["_source_row"])
            continue

        out: dict[str, Any] = {}
        for dst_col, src_col in col_map.items():
            val = str(row.get(str(src_col), "")).strip()
            if dst_col in excel_date_cols and val:
                val = _excel_serial_to_iso(val)
            elif dst_col in date_cols and val:
                try:
                    val = parse_date(val, field_name=dst_col, fmt=opts["date_format"]).isoformat()
                except FinDataError:
                    if is_xlsx and _EXCEL_SERIAL_RE.match(val):
                        val = _excel_serial_to_iso(val)
                    else:
                        raise
            out[dst_col] = val

        for k, v in static_vals.items():
            if not str(out.get(k) or "").strip():
                out[k] = str(v)

        if debit_col or credit_col:
            debit_raw = str(row.get(debit_col, "")).strip() if debit_col else ""
            credit_raw = str(row.get(credit_col, "")).strip() if credit_col else ""
            debit = Decimal("0") if debit_raw.lower() in _EMPTY_NUM_TOKENS else parse_decimal(debit_raw, debit_col)
            credit = Decimal("0") if credit_raw.lower() in _EMPTY_NUM_TOKENS else parse_decimal(credit_raw, credit_col)
            net = (debit - credit) if opts["sign"] == "debit_positive" else (credit - debit)
            out["amount"] = format(net, "f")
        elif amount_col:
            raw_amt = str(row.get(amount_col, "")).strip()
            raw_drcr = str(row.get(dr_cr_col, "")).strip() if dr_cr_col else ""
            net = _parse_amount_with_dr_cr(raw_amt, raw_drcr, col_label=amount_col, sign_mode=opts["sign"])
            out["amount"] = format(net, "f")

        if default_cur and not str(out.get("currency") or "").strip():
            out["currency"] = default_cur

        out["source_file"] = row["_source_file"]
        out["source_row"] = row["_source_row"]
        mapped_rows.append(out)

    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=target_cols)
        writer.writeheader()
        writer.writerows(mapped_rows)

    summary = {
        "status": "mapped",
        "input_file": str(path),
        "input_sha256": sha256_file(path),
        "selected_sheet": parsed["selected_sheet"] or None,
        "preset": args.preset or None,
        "rows_written": len(mapped_rows),
        "skipped_rows_count": len(skipped_row_numbers),
        "skipped_row_numbers": skipped_row_numbers[:50],
        "out_file": str(out_path),
        "columns": target_cols,
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "map_table",
                "tool": "map_table.py",
                "inputs": {
                    "input_file": str(path),
                    "sheet": parsed["selected_sheet"] or None,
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
                },
                "summary": f"Mapped {len(mapped_rows)} rows from {path.name} into {out_path.name} (skipped {len(skipped_row_numbers)} footer/blank rows).",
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

    p_map = sub.add_parser("map", help="Transform authorized table into canonical CSV with source provenance.")
    p_map.add_argument("--input", required=True)
    p_map.add_argument("--out", required=True)
    p_map.add_argument("--columns-json", default="", help="JSON object or @path/to/map.json mapping canonical->source.")
    p_map.add_argument("--profile-dir", default="", help="Optional company profile dir containing saved mapping presets.")
    p_map.add_argument("--preset", default="", help="Saved mapping preset name in profile.json.")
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
    p_map.add_argument("--case-dir", default="", help="Optional case directory to journal this mapping run.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        res = cmd_inspect(args) if args.command == "inspect" else cmd_map(args)
    except (FinDataError, CaseError, FileNotFoundError, TypeError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
