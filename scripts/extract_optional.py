#!/usr/bin/env python3
"""Optional converter for legacy binary `.xls`, `.xlsb`, digital `.pdf`, and trial OCR extraction.

Never installs third-party packages automatically. Reports missing optional
libraries with exact user-approval install instructions using `requirements-optional.txt`
or `requirements-ocr-trial.txt`.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import os
import sys
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SKILL_DIR = _SCRIPTS_DIR.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, read_json  # noqa: E402
from finmath import FinDataError, atomic_write_text, clean_text_cell, sha256_file  # noqa: E402
from map_table import _read_calamine_rows, _read_scanned_pdf_ocr_trial  # noqa: E402


def _install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-optional.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def _ocr_install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-ocr-trial.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def _resolve_allow_non_private(args: argparse.Namespace) -> bool:
    allow = bool(getattr(args, "allow_non_private_dir", False))
    if not allow and getattr(args, "case_dir", ""):
        manifest_path = Path(args.case_dir).expanduser() / "evidence-manifest.json"
        if manifest_path.exists():
            manifest = read_json(manifest_path)
            allow = bool(manifest.get("case_meta", {}).get("allow_non_private_dir", False))
    return allow


def cmd_check(_args: argparse.Namespace) -> dict[str, Any]:
    pkgs = ("xlrd", "pdfplumber", "python_calamine")
    ocr_pkgs = ("pypdfium2", "rapidocr_onnxruntime")
    status = {name: (importlib.util.find_spec(name) is not None) for name in pkgs}
    ocr_status = {name: (importlib.util.find_spec(name) is not None) for name in ocr_pkgs}
    return {
        "status": "checked",
        "optional_packages": status,
        "trial_ocr_packages": ocr_status,
        "requirements_file": str((_SKILL_DIR / "requirements-optional.txt").resolve()),
        "user_approval_install_command": _install_cmd(),
        "ocr_trial_requirements_file": str((_SKILL_DIR / "requirements-ocr-trial.txt").resolve()),
        "ocr_trial_install_command": _ocr_install_cmd(),
        "note": "FinDet core CSV/TSV/JSON/JSONL/XLSX/ODS/HTML-XLS/XML2003-XLS tools work with zero external dependencies. Ask the user before installing optional or trial OCR packages.",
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
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    rows_written = 0
    for r_idx in range(ws.nrows):
        row_vals: list[str] = []
        for c_idx in range(ws.ncols):
            cell = ws.cell(r_idx, c_idx)
            if cell.ctype == xlrd.XL_CELL_DATE:
                dt = xlrd.xldate.xldate_as_datetime(cell.value, wb.datemode)
                row_vals.append(dt.date().isoformat())
            elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                row_vals.append("TRUE" if cell.value else "FALSE")
            elif cell.ctype == xlrd.XL_CELL_NUMBER:
                num = float(cell.value)
                row_vals.append(str(int(num)) if num.is_integer() else str(cell.value))
            elif cell.ctype == xlrd.XL_CELL_ERROR:
                row_vals.append(xlrd.error_text_from_code.get(cell.value, "#ERR"))
            else:
                row_vals.append(clean_text_cell(cell.value))
        if r_idx == 0:
            row_vals.extend(["source_file", "source_row"])
        else:
            row_vals.extend([f"{src.name}#{ws.name}", str(r_idx + 1)])
        writer.writerow(row_vals)
        rows_written += 1
    atomic_write_text(out_path, buf.getvalue())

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
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    pdf_password = str(getattr(args, "pdf_password", "") or os.environ.get("FINDET_PDF_PASSWORD", "") or "")
    records: list[dict[str, Any]] = []
    total_text_chars = 0
    try:
        pdf_ctx = pdfplumber.open(str(src), password=pdf_password or None)
    except Exception as exc:
        err_msg = f"{type(exc).__name__} {exc}".lower()
        if "password" in err_msg or "encrypted" in err_msg or "decrypt" in err_msg:
            return 2, {
                "code": "PASSWORD_PROTECTED_PDF",
                "error": (
                    f"[PASSWORD_PROTECTED_PDF] PDF '{src.name}' is password-protected. "
                    "Ask the user for the password and rerun with --pdf-password or FINDET_PDF_PASSWORD."
                ),
            }
        raise

    with pdf_ctx as pdf:
        page_count = len(pdf.pages)
        for p_idx, page in enumerate(pdf.pages, start=1):
            page_text = page.extract_text() or ""
            total_text_chars += len(page_text.strip())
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
                for l_idx, line in enumerate(page_text.splitlines(), start=1):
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

    if total_text_chars == 0 and not records:
        return 2, {
            "code": "SCANNED_PDF_UNSUPPORTED",
            "error": (
                f"[SCANNED_PDF_UNSUPPORTED] Scanned image-only PDF detected in '{src.name}' "
                "(0 selectable text characters). Run OCR or provide a digital text-layer PDF/CSV/Excel export."
            ),
        }

    if out_path.suffix.lower() == ".csv":
        buf = io.StringIO()
        if args.mode == "tables":
            max_cols = max((len(r["cells"]) for r in records), default=0)
            hdr = ["source_file", "source_page", "table_index", "source_row"] + [f"col_{i}" for i in range(1, max_cols + 1)]
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(hdr)
            for r in records:
                padded = r["cells"] + [""] * (max_cols - len(r["cells"]))
                w.writerow([r["source_file"], r["source_page"], r["table_index"], r["source_row"], *padded])
        else:
            w = csv.DictWriter(buf, fieldnames=["source_file", "source_page", "line_no", "text"], lineterminator="\n")
            w.writeheader()
            w.writerows(records)
        atomic_write_text(out_path, buf.getvalue())
    else:
        atomic_write_text(out_path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")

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


def cmd_xlsb_to_csv(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        return 2, {"error": f"Input .xlsb/.xlsx file not found: {src}"}

    try:
        _, sel_sheet, raw_rows = _read_calamine_rows(src, sheet_name=args.sheet)
    except FinDataError as exc:
        msg = str(exc)
        if "python-calamine" in msg:
            return 2, _missing_pkg_error("python-calamine", "Excel binary (.xlsb) / high-speed Excel workbooks")
        return 2, {"error": msg}

    out_path = Path(args.out).expanduser().resolve()
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    rows_written = 0
    for idx, (r_num, vals) in enumerate(raw_rows):
        row_out = list(vals) + (["source_file", "source_row"] if idx == 0 else [f"{src.name}#{sel_sheet}", str(r_num)])
        writer.writerow(row_out)
        rows_written += 1
    atomic_write_text(out_path, buf.getvalue())

    res = {
        "status": "extracted_xlsb",
        "input_file": str(src),
        "input_sha256": sha256_file(src),
        "selected_sheet": sel_sheet,
        "rows_written": rows_written,
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "extract_xlsb",
                "tool": "extract_optional.py xlsb-to-csv",
                "inputs": {"input_file": str(src), "sheet": sel_sheet},
                "outputs": {"out_file": str(out_path), "rows_written": rows_written},
                "summary": f"Extracted {rows_written} rows from {src.name}#{sel_sheet} via python-calamine into {out_path.name}.",
            },
        )
    return 0, res


def cmd_ocr_pdf(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        return 2, {"error": f"Input .pdf file not found: {src}"}

    out_path = Path(args.out).expanduser().resolve()
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    pdf_password = str(getattr(args, "pdf_password", "") or os.environ.get("FINDET_PDF_PASSWORD", "") or "")
    try:
        _, rows_with_hdr, notice = _read_scanned_pdf_ocr_trial(src, pdf_password=pdf_password)
    except FinDataError as exc:
        msg = str(exc)
        code = (
            "OCR_TRIAL_MISSING"
            if "[OCR_TRIAL_MISSING]" in msg
            else ("PASSWORD_PROTECTED_PDF" if "[PASSWORD_PROTECTED_PDF]" in msg else "SCANNED_PDF_UNSUPPORTED")
        )
        return 2, {"code": code, "error": msg, "ocr_trial_install_command": _ocr_install_cmd()}

    records = [
        {
            "source_file": src.name,
            "source_page": int(vals[0]),
            "line_no": int(vals[1]),
            "text": vals[2],
            "confidence": vals[3],
        }
        for _, vals in rows_with_hdr[1:]
    ]
    confs = [float(r["confidence"]) for r in records]
    avg_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
    low_conf = sum(1 for c in confs if c < 0.80)

    if out_path.suffix.lower() == ".csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["source_file", "source_page", "line_no", "text", "confidence"], lineterminator="\n")
        w.writeheader()
        w.writerows(records)
        atomic_write_text(out_path, buf.getvalue())
    else:
        atomic_write_text(out_path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")

    res = {
        "status": "ocr_extracted_pdf",
        "experimental_trial_ocr": True,
        "input_file": str(src),
        "input_sha256": sha256_file(src),
        "records_extracted": len(records),
        "avg_confidence": avg_conf,
        "low_confidence_lines": low_conf,
        "conversion_notice": notice,
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "ocr_pdf_trial",
                "tool": "extract_optional.py ocr-pdf",
                "inputs": {"input_file": str(src)},
                "outputs": {"out_file": str(out_path), "records_extracted": len(records), "avg_confidence": avg_conf},
                "summary": f"Ran experimental local OCR on {src.name}: {len(records)} line(s) extracted into {out_path.name}.",
            },
        )
    return 0, res


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Optional FinDet helpers for legacy .xls, .xlsb, digital .pdf, and trial OCR.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Check availability of optional packages (xlrd, pdfplumber, python_calamine) and trial OCR packages.")

    p_xls = sub.add_parser("xls-to-csv", help="Convert legacy .xls workbook sheet to provenance-tagged CSV (requires xlrd).")
    p_xls.add_argument("--input", required=True)
    p_xls.add_argument("--out", required=True)
    p_xls.add_argument("--sheet", default="")
    p_xls.add_argument("--case-dir", default="")
    p_xls.add_argument("--allow-non-private-dir", action="store_true")

    p_xlsb = sub.add_parser("xlsb-to-csv", help="Convert Excel binary .xlsb or large workbook to provenance-tagged CSV (requires python-calamine).")
    p_xlsb.add_argument("--input", required=True)
    p_xlsb.add_argument("--out", required=True)
    p_xlsb.add_argument("--sheet", default="")
    p_xlsb.add_argument("--case-dir", default="")
    p_xlsb.add_argument("--allow-non-private-dir", action="store_true")

    p_pdf = sub.add_parser("pdf-extract", help="Extract tables or text lines from digital PDF with page citations (requires pdfplumber).")
    p_pdf.add_argument("--input", required=True)
    p_pdf.add_argument("--out", required=True)
    p_pdf.add_argument("--mode", choices=("tables", "lines"), default="tables")
    p_pdf.add_argument("--pdf-password", default="", help="Optional password for protected PDF files (or set FINDET_PDF_PASSWORD).")
    p_pdf.add_argument("--case-dir", default="")
    p_pdf.add_argument("--allow-non-private-dir", action="store_true")

    p_ocr = sub.add_parser("ocr-pdf", help="Run opt-in local CPU OCR on a scanned image-only PDF (requires pypdfium2 + rapidocr-onnxruntime).")
    p_ocr.add_argument("--input", required=True)
    p_ocr.add_argument("--out", required=True)
    p_ocr.add_argument("--pdf-password", default="", help="Optional password for protected PDF files (or set FINDET_PDF_PASSWORD).")
    p_ocr.add_argument("--case-dir", default="")
    p_ocr.add_argument("--allow-non-private-dir", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            rc, payload = 0, cmd_check(args)
        elif args.command == "xls-to-csv":
            rc, payload = cmd_xls_to_csv(args)
        elif args.command == "xlsb-to-csv":
            rc, payload = cmd_xlsb_to_csv(args)
        elif args.command == "ocr-pdf":
            rc, payload = cmd_ocr_pdf(args)
        else:
            rc, payload = cmd_pdf_extract(args)
    except (CaseError, FinDataError, FileNotFoundError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    stream = sys.stdout if rc == 0 else sys.stderr
    print(json.dumps(payload, indent=2, ensure_ascii=False), file=stream)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
