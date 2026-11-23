#!/usr/bin/env python3
"""Optional converter for legacy binary `.xls` and digital `.pdf` exports.

Never installs third-party packages automatically. Reports missing optional
libraries with exact user-approval install instructions using `requirements-optional.txt`.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SKILL_DIR = _SCRIPTS_DIR.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry  # noqa: E402
from finmath import clean_text_cell, sha256_file  # noqa: E402


def _install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-optional.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def cmd_check(_args: argparse.Namespace) -> dict[str, Any]:
    pkgs = ("xlrd", "pdfplumber", "openpyxl")
    status = {name: (importlib.util.find_spec(name) is not None) for name in pkgs}
    return {
        "status": "checked",
        "optional_packages": status,
        "requirements_file": str((_SKILL_DIR / "requirements-optional.txt").resolve()),
        "user_approval_install_command": _install_cmd(),
        "note": "FinDet core CSV/TSV/JSON/JSONL/XLSX tools work with zero external dependencies. Ask the user before installing optional packages.",
    }


def _missing_pkg_error(pkg: str, purpose: str) -> dict[str, Any]:
    return {
        "error": f"Optional package '{pkg}' is not installed (needed only for {purpose}).",
        "missing_package": pkg,
        "install_command_requires_user_approval": _install_cmd(),
    }


def cmd_xls_to_csv(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        import xlrd  # type: ignore
    except ImportError:
        return 2, _missing_pkg_error("xlrd", "legacy binary .xls spreadsheets")

    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        return 2, {"error": f"Input .xls file not found: {src}"}

    wb = xlrd.open_workbook(str(src))
    sheet_names = wb.sheet_names()
    if args.sheet:
        if args.sheet not in sheet_names:
            return 2, {"error": f"Sheet '{args.sheet}' not found in '{src.name}'. Available: {sheet_names}"}
        ws = wb.sheet_by_name(args.sheet)
    else:
        ws = wb.sheet_by_index(0)

    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows_written = 0
    with open(out_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for r_idx in range(ws.nrows):
            row_vals: list[str] = []
            for c_idx in range(ws.ncols):
                cell = ws.cell(r_idx, c_idx)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    dt = xlrd.xldate.xldate_as_datetime(cell.value, wb.datemode)
                    row_vals.append(dt.date().isoformat())
                else:
                    row_vals.append(clean_text_cell(cell.value))
            row_vals.extend([f"{src.name}#{ws.name}", str(r_idx + 1)])
            writer.writerow(row_vals)
            rows_written += 1

    res = {
        "status": "extracted_xls",
        "input_file": str(src),
        "input_sha256": sha256_file(src),
        "selected_sheet": ws.name,
        "rows_written": rows_written,
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "extract_xls",
                "tool": "extract_optional.py xls-to-csv",
                "inputs": {"input_file": str(src), "sheet": ws.name},
                "outputs": {"out_file": str(out_path), "rows_written": rows_written},
                "summary": f"Extracted {rows_written} rows from {src.name}#{ws.name} into {out_path.name}.",
            },
        )
    return 0, res


def cmd_pdf_extract(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        import pdfplumber  # type: ignore
    except ImportError:
        return 2, _missing_pkg_error("pdfplumber", "digital text PDF table/line extraction")

    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        return 2, {"error": f"Input .pdf file not found: {src}"}

    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    with pdfplumber.open(str(src)) as pdf:
        page_count = len(pdf.pages)
        for p_idx, page in enumerate(pdf.pages, start=1):
            if args.mode == "tables":
                tables = page.extract_tables() or []
                for t_idx, table in enumerate(tables, start=1):
                    for r_idx, row in enumerate(table or [], start=1):
                        cleaned = [clean_text_cell(c) for c in (row or [])]
                        if any(cleaned):
                            records.append(
                                {
                                    "source_file": src.name,
                                    "source_page": p_idx,
                                    "table_index": t_idx,
                                    "source_row": r_idx,
                                    "cells": cleaned,
                                }
                            )
            else:
                text = page.extract_text() or ""
                for l_idx, line in enumerate(text.splitlines(), start=1):
                    cleaned_line = clean_text_cell(line)
                    if cleaned_line:
                        records.append(
                            {
                                "source_file": src.name,
                                "source_page": p_idx,
                                "line_no": l_idx,
                                "text": cleaned_line,
                            }
                        )

    if out_path.suffix.lower() == ".csv":
        with open(out_path, "w", encoding="utf-8", newline="") as handle:
            if args.mode == "tables":
                max_cols = max((len(r["cells"]) for r in records), default=0)
                hdr = ["source_file", "source_page", "table_index", "source_row"] + [f"col_{i}" for i in range(1, max_cols + 1)]
                w = csv.writer(handle)
                w.writerow(hdr)
                for r in records:
                    padded = r["cells"] + [""] * (max_cols - len(r["cells"]))
                    w.writerow([r["source_file"], r["source_page"], r["table_index"], r["source_row"], *padded])
            else:
                w = csv.DictWriter(handle, fieldnames=["source_file", "source_page", "line_no", "text"])
                w.writeheader()
                w.writerows(records)
    else:
        out_path.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    res = {
        "status": "extracted_pdf",
        "mode": args.mode,
        "input_file": str(src),
        "input_sha256": sha256_file(src),
        "pages": page_count,
        "records_extracted": len(records),
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "extract_pdf",
                "tool": f"extract_optional.py pdf-extract --mode {args.mode}",
                "inputs": {"input_file": str(src), "mode": args.mode},
                "outputs": {"out_file": str(out_path), "records_extracted": len(records)},
                "summary": f"Extracted {len(records)} {args.mode} record(s) from {src.name} ({page_count} page(s)) into {out_path.name}.",
            },
        )
    return 0, res


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Optional FinDet helpers for legacy .xls and digital .pdf extraction.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Check availability of optional packages (xlrd, pdfplumber, openpyxl).")

    p_xls = sub.add_parser("xls-to-csv", help="Convert legacy .xls workbook sheet to provenance-tagged CSV (requires xlrd).")
    p_xls.add_argument("--input", required=True)
    p_xls.add_argument("--out", required=True)
    p_xls.add_argument("--sheet", default="")
    p_xls.add_argument("--case-dir", default="")

    p_pdf = sub.add_parser("pdf-extract", help="Extract tables or text lines from digital PDF with page citations (requires pdfplumber).")
    p_pdf.add_argument("--input", required=True)
    p_pdf.add_argument("--out", required=True)
    p_pdf.add_argument("--mode", choices=("tables", "lines"), default="tables")
    p_pdf.add_argument("--case-dir", default="")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            rc, payload = 0, cmd_check(args)
        elif args.command == "xls-to-csv":
            rc, payload = cmd_xls_to_csv(args)
        else:
            rc, payload = cmd_pdf_extract(args)
    except (CaseError, FileNotFoundError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    stream = sys.stdout if rc == 0 else sys.stderr
    print(json.dumps(payload, indent=2, ensure_ascii=False), file=stream)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
