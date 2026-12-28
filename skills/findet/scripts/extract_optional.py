#!/usr/bin/env python3
"""Optional converter for legacy binary `.xls`, `.xlsb`, digital `.pdf`, and trial OCR extraction.

Never installs third-party packages automatically. Reports missing optional
libraries with exact user-approval install instructions using `requirements-optional.txt`
or `requirements-ocr-trial.txt`.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import re
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SKILL_DIR = _SCRIPTS_DIR.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from analysis_capacity import capacity, check_intake  # noqa: E402
from case_manager import CaseError, append_journal_entry, check_safe_private_dir, read_json  # noqa: E402
from finmath import FinDataError, atomic_write_text, clean_text_cell, configured_workspace, protect_inputs, sha256_file, workspace_output_path  # noqa: E402
from map_table import _read_calamine_rows, _read_scanned_pdf_ocr_trial  # noqa: E402
from pdf_access import (  # noqa: E402
    add_pdf_password_options,
    bank_accounts_in,
    detect_pdf_signal_flags,
    differing_bank_accounts,
    detect_untrusted_instruction_text,
    extract_digital_pdf_content,
    infer_path_date_hint,
    load_prior_sha_set,
    normalize_invoice_record,
    pdf_reader_status,
    prefer_pdf_tables,
    resolve_date_window,
    resolve_pdf_password,
)
from security_guard import (  # noqa: E402
    DEFAULT_MAX_DUCKDB_FILE_BYTES,
    scan_pdf_safety,
    scan_xls_ole2_safety,
    validate_safe_input_file,
)
from skill_package import dependency_command  # noqa: E402


def _install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-optional.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def _ocr_install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-ocr-trial.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def _scale_install_cmd() -> str:
    req_path = (_SKILL_DIR / "requirements-scale.txt").resolve()
    return f'python -m pip install -r "{req_path}"'


def _resolve_allow_non_private(args: argparse.Namespace) -> bool:
    allow = bool(getattr(args, "allow_non_private_dir", False))
    case_dir_val = str(getattr(args, "case_dir", "") or "")
    if not allow and case_dir_val:
        manifest_path = Path(case_dir_val).expanduser() / "evidence-manifest.json"
        if manifest_path.exists():
            manifest = read_json(manifest_path)
            allow = bool(manifest.get("case_meta", {}).get("allow_non_private_dir", False))
    return allow


def _fetchone_required(cur: Any, label: str) -> tuple[Any, ...]:
    row = cur.fetchone()
    if row is None:
        raise FinDataError(f"DuckDB query returned no row for {label}.")
    return tuple(row)


def cmd_check(_args: argparse.Namespace) -> dict[str, Any]:
    pkgs = ("xlrd", "pdfplumber", "python_calamine")
    ocr_pkgs = ("pypdfium2", "rapidocr_onnxruntime")
    scale_pkgs = ("duckdb", "rapidfuzz")
    status = {name: (importlib.util.find_spec(name) is not None) for name in pkgs}
    ocr_status = {name: (importlib.util.find_spec(name) is not None) for name in ocr_pkgs}
    scale_status = {name: (importlib.util.find_spec(name) is not None) for name in scale_pkgs}
    pdf_status = pdf_reader_status()
    return {
        "status": "checked",
        "optional_packages": status,
        "digital_pdf_ready": pdf_status["digital_pdf_ready"],
        "trial_ocr_packages": ocr_status,
        "scale_packages": scale_status,
        "requirements_file": str((_SKILL_DIR / "requirements-optional.txt").resolve()),
        "user_approval_install_command": _install_cmd(),
        "in_session_doc_libs_install_command": f'{dependency_command("--with-doc-libs")} --confirm-in-session',
        "ocr_trial_requirements_file": str((_SKILL_DIR / "requirements-ocr-trial.txt").resolve()),
        "ocr_trial_install_command": _ocr_install_cmd(),
        "scale_requirements_file": str((_SKILL_DIR / "requirements-scale.txt").resolve()),
        "scale_install_command": _scale_install_cmd(),
        "note": "FinDet core CSV/TSV/JSON/JSONL/XLSX/ODS/HTML-XLS/XML2003-XLS tools work with zero external dependencies. Ask the user before installing optional doc, scale, or trial OCR packages.",
    }


def _missing_pkg_error(pkg: str, purpose: str) -> dict[str, Any]:
    return {
        "error": f"Optional package '{pkg}' is not installed (needed only for {purpose}).",
        "missing_package": pkg,
        "install_command_requires_user_approval": _install_cmd(),
        "in_session_install_command_requires_user_approval": f'{dependency_command("--with-doc-libs")} --confirm-in-session',
    }


def cmd_ensure_doc_libs(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Verify or, only with explicit --confirm, install requirements-optional.txt for PDFs and legacy spreadsheets."""
    before = cmd_check(args)
    missing = [pkg for pkg, ok in before["optional_packages"].items() if not ok]
    if not missing:
        return 0, {**before, "status": "already_ready"}
    if not args.confirm:
        return 2, {
            **before,
            "status": "approval_required",
            "missing_packages": missing,
            "error": (
                f"Optional document packages missing ({', '.join(missing)}). "
                "Ask user consent before installing requirements-optional.txt, then rerun with --confirm."
            ),
            "install_command_requires_user_approval": before["in_session_doc_libs_install_command"],
        }
    from install_skill import _install_req_file

    req_file = (_SKILL_DIR / "requirements-optional.txt").resolve()
    installed = _install_req_file(req_file)
    after = cmd_check(args)
    return 0, {**after, "status": "installed", "install_result": installed}


def _missing_scale_pkg_error(pkg: str, purpose: str) -> dict[str, Any]:
    return {
        "error": f"Optional scale package '{pkg}' is not installed (needed for {purpose}).",
        "missing_package": pkg,
        "install_command_requires_user_approval": _scale_install_cmd(),
    }


def cmd_xls_to_csv(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        import xlrd
    except ImportError:
        return 2, _missing_pkg_error("xlrd", "legacy binary .xls spreadsheets")

    src = Path(args.input).expanduser().resolve()
    validate_safe_input_file(src, error_cls=FinDataError)
    check_intake([src])
    security_warnings = scan_xls_ole2_safety(
        src,
        allow_macro_readonly=bool(getattr(args, "allow_macro_readonly", False)),
        error_cls=FinDataError,
    )

    wb = xlrd.open_workbook(str(src))
    sheet_names = wb.sheet_names()
    if args.sheet:
        if args.sheet not in sheet_names:
            return 2, {"error": f"Sheet '{args.sheet}' not found in '{src.name}'. Available: {sheet_names}"}
        ws = wb.sheet_by_name(args.sheet)
    else:
        ws = wb.sheet_by_index(0)

    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, [src])
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    rows_written = 0
    for r_idx in range(ws.nrows):
        row_vals: list[str] = []
        for c_idx in range(ws.ncols):
            cell = ws.cell(r_idx, c_idx)
            if cell.ctype == xlrd.XL_CELL_DATE:
                dt = xlrd.xldate.xldate_as_datetime(float(cell.value), wb.datemode)
                row_vals.append(dt.date().isoformat())
            elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                row_vals.append("TRUE" if cell.value else "FALSE")
            elif cell.ctype == xlrd.XL_CELL_NUMBER:
                num = float(cell.value)
                row_vals.append(str(int(num)) if num.is_integer() else str(cell.value))
            elif cell.ctype == xlrd.XL_CELL_ERROR:
                row_vals.append(xlrd.error_text_from_code.get(int(cell.value), "#ERR"))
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
        "security_warnings": security_warnings,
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
    if not pdf_reader_status()["digital_pdf_ready"]:
        return 2, _missing_pkg_error("pdfplumber", "digital text PDF table/line extraction")

    src = Path(args.input).expanduser().resolve()
    check_intake([src])
    digest = sha256_file(src)

    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, [src])
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    pdf_password = resolve_pdf_password(args)

    try:
        extracted = extract_digital_pdf_content(
            src,
            pdf_password=pdf_password,
            include_tables=(args.mode != "lines"),
            include_lines=True,
        )
    except FinDataError as exc:
        msg = str(exc)
        if "[PASSWORD_PROTECTED_PDF]" in msg:
            return 2, {"code": "PASSWORD_PROTECTED_PDF", "error": msg}
        raise

    if sha256_file(src) != digest:
        raise FinDataError("The PDF changed during extraction. Recheck the original.")

    records: list[dict[str, Any]] = [
        {
            "source_file": src.name,
            "source_page": p_idx,
            "table_index": t_idx,
            "source_row": r_idx,
            "cells": cells,
        }
        for p_idx, t_idx, r_idx, cells in extracted["table_rows"]
    ]
    lines: list[dict[str, Any]] = [
        {
            "source_file": src.name,
            "source_page": p_idx,
            "line_no": l_idx,
            "text": line_text,
        }
        for p_idx, l_idx, line_text in extracted["line_rows"]
    ]
    page_count = int(extracted["page_count"])
    total_text_chars = int(extracted["total_text_chars"])
    security_warnings = list(extracted["security_warnings"])

    mode = args.mode
    if mode == "auto":
        multi = sum(sum(bool(c) for c in row["cells"]) >= 2 for row in records)
        use_tables = prefer_pdf_tables(
            len(records),
            multi,
            len(lines),
            int(extracted["table_pages"]),
            int(extracted["text_pages"]),
        )
        mode = "tables" if use_tables or not lines else "lines"
    if mode == "lines":
        records = lines
    if total_text_chars == 0 and not records:
        return 2, {
            "code": "SCANNED_PDF_UNSUPPORTED",
            "error": (
                f"[SCANNED_PDF_UNSUPPORTED] Scanned image-only PDF detected in '{src.name}' "
                "(0 selectable text characters). Run OCR or provide a digital text-layer PDF/CSV/Excel export."
            ),
        }

    if not records:
        return 2, {"code": "NO_PDF_ROWS", "error": "No usable rows in this mode. Try --mode auto or inspect the original."}
    missing = sorted(set(range(1, page_count + 1)) - {r["source_page"] for r in records})
    if out_path.suffix.lower() == ".csv":
        buf = io.StringIO()
        if mode == "tables":
            max_cols = max((len(r["cells"]) for r in records), default=0)
            hdr = ["source_file", "source_page", "table_index", "source_row"] + [f"col_{i}" for i in range(1, max_cols + 1)]
            writer_tbl = csv.writer(buf, lineterminator="\n")
            writer_tbl.writerow(hdr)
            for r in records:
                padded = r["cells"] + [""] * (max_cols - len(r["cells"]))
                writer_tbl.writerow([r["source_file"], r["source_page"], r["table_index"], r["source_row"], *padded])
        else:
            writer_lines = csv.DictWriter(
                buf, fieldnames=["source_file", "source_page", "line_no", "text"], lineterminator="\n"
            )
            writer_lines.writeheader()
            writer_lines.writerows(records)
        atomic_write_text(out_path, buf.getvalue())
    else:
        atomic_write_text(out_path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")

    res = {
        "status": "extracted_pdf",
        "engine": extracted["engine"],
        "mode": mode,
        "pages_without_rows": missing,
        "coverage_status": "incomplete" if missing else "unverified",
        "coverage": "Check original pages for omitted content and confirm signs, columns and units before using amounts.",
        "input_file": str(src),
        "input_sha256": digest,
        "pages": page_count,
        "records_extracted": len(records),
        "security_warnings": security_warnings,
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "extract_pdf",
                "tool": f"extract_optional.py pdf-extract --mode {args.mode}",
                "inputs": {"input_file": str(src), "mode": args.mode, "input_sha256": digest},
                "outputs": {"out_file": str(out_path), "mode": mode, "records_extracted": len(records), "pages_without_rows": missing},
                "summary": f"Extracted {len(records)} {mode} record(s) from {src.name} ({page_count} page(s)) into {out_path.name}.",
            },
        )
    return 0, res


def _collect_batch_pdfs(raw_inputs: list[str], *, recursive: bool, max_files: int) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in raw_inputs:
        target = Path(raw).expanduser().resolve()
        if not target.exists():
            raise FinDataError(f"Batch PDF input not found: '{target}'.")
        candidates: list[Path]
        if target.is_file():
            if target.suffix.lower() != ".pdf":
                raise FinDataError(f"Batch PDF input '{target.name}' is not a .pdf file.")
            candidates = [target]
        else:
            iterator = target.rglob("*") if recursive else target.iterdir()
            candidates = sorted(
                p for p in iterator
                if p.is_file() and not p.is_symlink() and not p.name.startswith(".") and p.suffix.lower() == ".pdf"
            )
        for cand in candidates:
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
    if not found:
        raise FinDataError("No digital .pdf files found in the selected inputs.")
    if len(found) > max_files:
        raise FinDataError(
            f"Found {len(found)} PDFs exceeding --max-files={max_files}. Narrow the folder slice or raise --max-files explicitly."
        )
    return found


_CHECKPOINT_VERSION = 4


_BILL_RE = re.compile(r"\b(?:invoice|bill|remit)", re.IGNORECASE)
_STATEMENT_RE = re.compile(r"\b(?:bank|account)\s+statement\b|\bstatement\s+of\s+account\b", re.IGNORECASE)


def _bill_bank_details(lines: list[str], text: str) -> dict[str, Any]:
    """Who a bill is from and the accounts it prints. A bank statement prints the company's own accounts, so it is left out."""
    accounts = bank_accounts_in(text) if _BILL_RE.search(text) and not _STATEMENT_RE.search(text) else set()
    return {"bill_from": normalize_invoice_record(lines, [])["supplier_name"], "bank_accounts": sorted(accounts)} if accounts else {}


def cmd_pdf_batch(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Extract selectable text/tables from a folder or list of digital PDFs in one auditable pass."""
    if not pdf_reader_status()["digital_pdf_ready"]:
        return 2, _missing_pkg_error("pdfplumber", "batch digital text PDF screening")

    pdfs = _collect_batch_pdfs(args.input, recursive=args.recursive, max_files=max(1, int(args.max_files)))
    dated_hints = [hint for p in pdfs if (hint := infer_path_date_hint(p))]
    anchor_date = date.fromisoformat(max(dated_hints)) if dated_hints else None
    since_iso, until_iso = resolve_date_window(
        since=args.since,
        until=args.until,
        recent_months=int(args.recent_months or 0),
        anchor_date=anchor_date,
    )
    prior_shas = load_prior_sha_set(Path(args.changed_since)) if args.changed_since else set()

    selected_pdfs: list[Path] = []
    excluded_by_window = 0
    undated_kept = 0
    for pdf_path in pdfs:
        hint = infer_path_date_hint(pdf_path)
        if not hint:
            undated_kept += 1
            selected_pdfs.append(pdf_path)
            continue
        if (since_iso and hint < since_iso) or (until_iso and hint > until_iso):
            excluded_by_window += 1
            continue
        selected_pdfs.append(pdf_path)

    if selected_pdfs:
        check_intake(selected_pdfs)

    # Structural progressive loading: a large batch defaults to index-only
    # unless the caller explicitly requests full text with --full-text.
    # Agents must never need willpower (or SKILL.md compliance) to avoid
    # dumping a whole PDF folder into context.
    full_text_requested = bool(getattr(args, "full_text", False))
    index_only_defaulted = len(selected_pdfs) >= 25 and not full_text_requested and not args.index_only
    effective_index_only = bool(args.index_only) or index_only_defaulted

    out_path = workspace_output_path(args.out, args.case_dir)
    protected = [*pdfs, *([Path(args.changed_since)] if args.changed_since else [])]
    protect_inputs(out_path, protected)
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    pdf_password = resolve_pdf_password(args)

    documents: list[dict[str, Any]] = []
    line_records: list[dict[str, Any]] = []
    ok_count = 0
    scanned_count = 0
    error_count = 0
    skipped_unchanged = 0
    checkpoint_skipped = 0
    engines: set[str] = set()

    # Partial-progress memory: each finished file is appended to a checkpoint
    # JSONL immediately, so an interrupted batch resumes from the checkpoint
    # instead of repeating (or silently losing) completed work.
    checkpoint_path = None
    # A summary is not full text, and an identical file in another folder
    # must keep its own evidence locator. Never reuse failed attempts.
    options = [args.mode, effective_index_only, bool(args.include_tables)]
    checkpoint_map: dict[tuple[str, str], dict[str, Any]] = {}
    torn_tail = False
    if not getattr(args, "no_checkpoint", False):
        checkpoint_path = workspace_output_path(getattr(args, "checkpoint", "") or str(out_path) + ".checkpoint.jsonl", args.case_dir)
        protect_inputs(checkpoint_path, [*protected, out_path])
        check_safe_private_dir(checkpoint_path.parent, allow_non_private=_resolve_allow_non_private(args))
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        if checkpoint_path.is_file():
            if checkpoint_path.stat().st_nlink != 1:
                raise FinDataError("Choose a private checkpoint without other file links.")
            with checkpoint_path.open("rb") as source:
                for raw in source:
                    torn_tail = not raw.endswith(b"\n")
                    try:
                        entry = json.loads(raw)
                    except (ValueError, UnicodeError):
                        continue
                    if (not isinstance(entry, dict) or entry.get("checkpoint_version") != _CHECKPOINT_VERSION
                            or entry.get("options") != options):
                        continue
                    checksum = entry.pop("checksum", None)
                    if checksum != hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest():
                        continue
                    saved = entry["document"]
                    if saved["status"] == "ok":
                        checkpoint_map[saved["resolved_path"], saved["input_sha256"]] = entry

    def _record(doc: dict[str, Any], file_lines: list[dict[str, Any]], engine: str = "") -> None:
        nonlocal torn_tail
        documents.append(doc)
        line_records.extend(file_lines)
        if checkpoint_path is not None and doc["status"] == "ok":
            entry = {"checkpoint_version": _CHECKPOINT_VERSION, "options": options,
                     "document": doc, "lines": file_lines, "engine": engine}
            entry["checksum"] = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
            with checkpoint_path.open("a", encoding="utf-8") as fh:
                if torn_tail:
                    fh.write("\n")
                    torn_tail = False
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    for pdf_path in selected_pdfs:
        digest = sha256_file(pdf_path)
        date_hint = infer_path_date_hint(pdf_path)
        if prior_shas and digest.lower() in prior_shas:
            skipped_unchanged += 1
            continue
        cached = checkpoint_map.get((str(pdf_path), digest))
        if cached is not None:
            documents.append(cached["document"])
            line_records.extend(cached["lines"])
            engines.add(str(cached["engine"]))
            ok_count += 1
            checkpoint_skipped += 1
            continue
        try:
            extracted = extract_digital_pdf_content(
                pdf_path,
                pdf_password=pdf_password,
                include_tables=(args.mode != "lines"),
                include_lines=True,
            )
        except (FinDataError, OSError, ValueError) as exc:
            error_count += 1
            msg = str(exc)
            code = "PASSWORD_PROTECTED_PDF" if "[PASSWORD_PROTECTED_PDF]" in msg else (
                "UNSAFE_PDF_ACTIVE_CONTENT" if "[UNSAFE_PDF_ACTIVE_CONTENT]" in msg else "PDF_READ_ERROR"
            )
            _record({
                "source_file": pdf_path.name,
                "resolved_path": str(pdf_path),
                "input_sha256": digest,
                "date_hint": date_hint,
                "status": "error",
                "code": code,
                "error": msg,
                "pages": 0,
                "mode": "",
                "line_count": 0,
                "signal_flags": [],
                "text": "" if not effective_index_only else None,
                "tables": [] if not effective_index_only else None,
                "security_warnings": [],
            }, [])
            continue

        if sha256_file(pdf_path) != digest:
            raise FinDataError(f"PDF '{pdf_path.name}' changed during batch extraction. Recheck the original.")

        engines.add(str(extracted["engine"]))
        lines = [line_text for _p, _l, line_text in extracted["line_rows"]]
        tables_out = [
            {"source_page": p_idx, "table_index": t_idx, "source_row": r_idx, "cells": cells}
            for p_idx, t_idx, r_idx, cells in extracted["table_rows"]
        ]
        if int(extracted["total_text_chars"]) == 0 and not tables_out:
            scanned_count += 1
            _record({
                "source_file": pdf_path.name,
                "resolved_path": str(pdf_path),
                "input_sha256": digest,
                "date_hint": date_hint,
                "status": "scanned_or_empty",
                "code": "SCANNED_PDF_UNSUPPORTED",
                "error": "0 selectable text characters.",
                "pages": int(extracted["page_count"]),
                "mode": "",
                "line_count": 0,
                "signal_flags": [],
                "security_warnings": list(extracted["security_warnings"]),
            }, [])
            continue

        multi = sum(sum(bool(c) for c in row["cells"]) >= 2 for row in tables_out)
        mode = args.mode
        if mode == "invoices":
            pass
        elif mode == "auto":
            use_tables = prefer_pdf_tables(
                len(tables_out),
                multi,
                len(lines),
                int(extracted["table_pages"]),
                int(extracted["text_pages"]),
            )
            mode = "tables" if use_tables or not lines else "lines"

        full_text = "\n".join(lines)
        ok_count += 1
        pages = set(range(1, int(extracted["page_count"]) + 1))
        text_pages = {p for p, _, value in extracted["line_rows"] if value.strip()}
        row_pages = ({p for p, _, _, cells in extracted["table_rows"] if any(cells)}
                     if mode == "tables" else text_pages)
        doc_rec: dict[str, Any] = {
            "source_file": pdf_path.name,
            "resolved_path": str(pdf_path),
            "input_sha256": digest,
            "date_hint": date_hint,
            "status": "ok",
            "pages": int(extracted["page_count"]),
            "mode": mode,
            "line_count": len(lines),
            "table_row_count": len(tables_out),
            "pages_without_text": sorted(pages - text_pages),
            "pages_without_rows": sorted(pages - row_pages),
            "interpretation": "Unverified extraction. Flags, date hints, invoice and beneficiary fields are suggestions.",
            "first_line": lines[0][:160] if lines else "",
            "signal_flags": detect_pdf_signal_flags(full_text),
            **_bill_bank_details(lines, full_text),
            "security_warnings": list(extracted["security_warnings"]),
        }
        if not effective_index_only:
            doc_rec["text"] = full_text
            doc_rec["tables"] = tables_out if args.include_tables else []
        if mode == "invoices":
            grouped: dict[tuple[int, int], list[list[str]]] = {}
            for trow in tables_out:
                grouped.setdefault((int(trow["source_page"]), int(trow["table_index"])), []).append(
                    [str(c) for c in trow["cells"]])
            doc_rec["invoice"] = normalize_invoice_record(lines, list(grouped.values()))
        file_lines: list[dict[str, Any]] = []
        if not effective_index_only:
            for p_idx, l_idx, line_text in extracted["line_rows"]:
                file_lines.append({
                    "source_file": pdf_path.name,
                    "input_sha256": digest,
                    "source_page": p_idx,
                    "line_no": l_idx,
                    "text": line_text,
                })
        _record(doc_rec, file_lines, str(extracted["engine"]))

    other_accounts = differing_bank_accounts([
        (str(doc["resolved_path"]), str(doc["bill_from"]),
         "\n".join(f"{'IBAN' if number[0].isalpha() else 'Account'} {number}" for number in doc["bank_accounts"]))
        for doc in documents if doc.get("bank_accounts")
    ])
    for doc in documents:
        if str(doc.get("resolved_path")) in other_accounts and "bank_account_differs" not in doc["signal_flags"]:
            doc["signal_flags"] = [*doc["signal_flags"], "bank_account_differs"]

    summary: dict[str, Any] = {
        "pages_needing_visual_review": [
            {"file": doc["source_file"], "pages": gaps or "all"}
            for doc in documents
            if (gaps := sorted(set(doc.get("pages_without_text", [])) | set(doc.get("pages_without_rows", []))))
            or doc["status"] != "ok"
        ],
        "files_total": len(pdfs),
        "files_selected": len(selected_pdfs),
        "ok_count": ok_count,
        "scanned_or_empty_count": scanned_count,
        "error_count": error_count,
        "skipped_unchanged_count": skipped_unchanged,
        "excluded_by_window_count": excluded_by_window,
        "undated_kept_count": undated_kept,
        "index_only": bool(effective_index_only),
        "index_only_defaulted": bool(index_only_defaulted),
        "checkpoint_skipped_count": checkpoint_skipped,
        "checkpoint_file": str(checkpoint_path or ""),
        "engines": sorted(engines),
        "bills_with_another_bank_account": sorted(Path(name).name for name in other_accounts),
    }
    summary["coverage_status"] = (
        "incomplete" if summary["pages_needing_visual_review"] or not pdfs
        else "index_only" if effective_index_only and documents
        else "subset" if skipped_unchanged or excluded_by_window
        else "unverified"
    )
    if since_iso or until_iso:
        summary["window"] = {
            "since": since_iso,
            "until": until_iso,
            "recent_months": int(args.recent_months or 0),
        }

    ext = out_path.suffix.lower()
    if ext == ".csv":
        buf = io.StringIO()
        if args.granularity == "lines" and not effective_index_only:
            writer = csv.DictWriter(
                buf, fieldnames=["source_file", "input_sha256", "source_page", "line_no", "text"], lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(line_records)
        else:
            fieldnames = (
                [
                    "source_file",
                    "resolved_path",
                    "input_sha256",
                    "date_hint",
                    "status",
                    "pages",
                    "mode",
                    "line_count",
                    "table_row_count",
                    "first_line",
                    "signal_flags",
                    "error",
                ]
                if effective_index_only
                else [
                    "source_file",
                    "resolved_path",
                    "input_sha256",
                    "date_hint",
                    "status",
                    "pages",
                    "mode",
                    "line_count",
                    "signal_flags",
                    "text",
                    "error",
                ]
            )
            writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            for doc in documents:
                writer.writerow({
                    **doc,
                    "signal_flags": ",".join(doc.get("signal_flags") or []),
                    "error": doc.get("error", ""),
                })
        atomic_write_text(out_path, buf.getvalue())
    elif ext == ".jsonl":
        content = "".join(json.dumps(doc, ensure_ascii=False) + "\n" for doc in documents)
        atomic_write_text(out_path, content)
    else:
        atomic_write_text(out_path, json.dumps({"summary": summary, "documents": documents}, indent=2, ensure_ascii=False) + "\n")

    res = {
        "status": "extracted_pdf_batch",
        "out_file": str(out_path),
        **summary,
        "coverage": "Verify column mapping, units, signs and exceptions against individual PDFs before relying on batch extracts. "
                    "Date hints, flags and normalized invoice fields are suggestions. A page with text can still contain unread images.",
    }
    if index_only_defaulted:
        res["tip"] = (
            "Large batch (>=25 PDFs) defaulted to --index-only: no full text was emitted. "
            "Screen the index/signal flags, then pull targeted text with pdf-extract per file "
            "(or re-run with --full-text only for a deliberate, bounded subset)."
        )
    elif not effective_index_only and len(selected_pdfs) >= 25:
        res["tip"] = (
            "Full text was emitted for a large batch (>=25 PDFs) because --full-text was given; "
            "prefer --index-only screening for large or repeated folders."
        )
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "extract_pdf_batch",
                "tool": f"extract_optional.py pdf-batch --mode {args.mode}",
                "inputs": {"input_paths": [str(p) for p in args.input], "files_total": len(pdfs)},
                "outputs": {"out_file": str(out_path), **summary},
                "summary": f"Batch extracted {ok_count}/{len(pdfs)} PDFs ({scanned_count} scanned/empty, {error_count} error) into {out_path.name}.",
            },
        )
    return 0, res


def cmd_xlsb_to_csv(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        return 2, {"error": f"Input .xlsb/.xlsx file not found: {src}"}
    check_intake([src])

    try:
        _, sel_sheet, raw_rows = _read_calamine_rows(src, sheet_name=args.sheet)
    except FinDataError as exc:
        msg = str(exc)
        if "python-calamine" in msg:
            return 2, _missing_pkg_error("python-calamine", "Excel binary (.xlsb) / high-speed Excel workbooks")
        return 2, {"error": msg}

    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, [src])
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    max_cols = max((len(vals) for _, vals in raw_rows), default=0)
    rows_written = 0
    for idx, (r_num, vals) in enumerate(raw_rows):
        padded = list(vals) + [""] * (max_cols - len(vals))
        row_out = padded + (["source_file", "source_row"] if idx == 0 else [f"{src.name}#{sel_sheet}", str(r_num)])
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
    check_intake([src], ocr=True)
    security_warnings = scan_pdf_safety(src, error_cls=FinDataError)

    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, [src])
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))
    pdf_password = resolve_pdf_password(args)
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

    records: list[dict[str, Any]] = [
        {
            "source_file": src.name,
            "source_page": int(vals[0]),
            "line_no": int(vals[1]),
            "text": vals[2],
            "confidence": vals[3],
        }
        for _, vals in rows_with_hdr[1:]
    ]
    _ocr_text_by_page: dict[int, str] = {}
    for _rec in records:
        _ocr_text_by_page.setdefault(int(_rec["source_page"]), "")
        _ocr_text_by_page[int(_rec["source_page"])] += str(_rec["text"]) + "\n"
    security_warnings.extend(detect_untrusted_instruction_text(_ocr_text_by_page))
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
        "security_warnings": security_warnings,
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


_SQL_TOKEN_MASK_RE = re.compile(r"'(?:''|[^'])*'|--[^\r\n]*|/\*[\s\S]*?\*/")
_FORBIDDEN_SQL_KW_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|ATTACH|DETACH|COPY|EXPORT|IMPORT|"
    r"INSTALL|LOAD|PRAGMA|SET|CALL|TRUNCATE|MERGE|VACUUM|CHECKPOINT|EXECUTE|PREPARE|FORCE|"
    r"READ_CSV|READ_CSV_AUTO|READ_PARQUET|READ_JSON|READ_JSON_AUTO|READ_NDJSON|READ_NDJSON_AUTO|"
    r"READ_TEXT|READ_BLOB|SNIFF_CSV|GLOB|GETENV|CURRENT_SETTING|DUCKDB_SECRETS|DUCKDB_SETTINGS|"
    r"DUCKDB_EXTENSIONS|DUCKDB_DATABASES|PRAGMA_[A-Z0-9_]*|HTTP_[A-Z0-9_]*|"
    r"SQLITE_[A-Z0-9_]*|POSTGRES_[A-Z0-9_]*|MYSQL_[A-Z0-9_]*|ICEBERG_[A-Z0-9_]*|DELTA_[A-Z0-9_]*)\b",
    re.IGNORECASE,
)


def _harden_duckdb_pre_load(con: Any, case_dir: str = "") -> None:
    """Disable DuckDB network/community extension autoloading before reading local tables."""
    con.execute("SET allow_community_extensions = false")
    con.execute("SET allow_unsigned_extensions = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    if workspace := (case_dir or configured_workspace()):
        scratch = workspace_output_path("working/duckdb-scratch", workspace)
        scratch.mkdir(parents=True, exist_ok=True)
        con.execute("SET temp_directory = ?", [str(scratch)])


def _limits(args: argparse.Namespace) -> dict[str, int]:
    return {key: value for key in ("memory_mib", "scratch_mib", "threads", "seconds")
            if (value := getattr(args, key, None)) is not None}


@contextmanager
def _bounded_connection(engine: Any, paths: list[Path], case_dir: str, output: Path | None,
                        ceiling: dict[str, int] | None = None) -> Iterator[tuple[Any, dict[str, Any]]]:
    plan = capacity(paths, case_dir, output, ceiling)
    if plan["status"] == "hold":
        raise FinDataError(" ".join([*plan["reasons"], plan["next_step"]]))
    limits = plan["limits"]
    con = engine.connect(":memory:")
    deadline = threading.Event()

    def interrupt() -> None:
        deadline.set()
        con.interrupt()

    timer = threading.Timer(limits["seconds"], interrupt)
    try:
        con.execute(f"SET threads = {limits['threads']}")
        con.execute(f"SET memory_limit = '{limits['memory_mib']}MiB'")
        _harden_duckdb_pre_load(con, case_dir)
        con.execute(f"SET max_temp_directory_size = '{limits['scratch_mib']}MiB'")
        timer.start()
        yield con, plan
        if deadline.is_set():
            raise FinDataError("The local time allowance expired. Narrow the job and rerun.")
    except Exception as exc:
        if deadline.is_set() or isinstance(exc, MemoryError) or type(exc).__name__ in {
            "OutOfMemoryException", "InterruptException", "OutOfMemoryError"
        }:
            raise FinDataError("Local analysis stopped at a resource limit. Use a smaller slice or an approved alternate host.") from exc
        if type(exc).__module__ in {"duckdb", "_duckdb"}:
            raise FinDataError(f"DuckDB could not complete this local analysis: {exc}") from exc
        raise
    finally:
        timer.cancel()
        if timer.is_alive():
            timer.join()
        con.close()


def _seal_duckdb_sandbox(con: Any) -> None:
    """Block all DuckDB external filesystem/network access and lock configuration before SQL runs."""
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
_ALIAS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return format(val, "f")
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    return val


def _validate_readonly_duckdb_sql(sql: str) -> str:
    raw = str(sql or "").strip()
    if not raw:
        raise FinDataError("[UNSAFE_SQL] SQL query cannot be empty.")

    def _mask(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.startswith("'"):
            return "''"
        return " "

    masked = _SQL_TOKEN_MASK_RE.sub(_mask, raw).strip()
    if masked.endswith(";"):
        masked = masked[:-1].strip()
    if ";" in masked:
        raise FinDataError("[UNSAFE_SQL] Multiple/stacked SQL statements are forbidden in read-only duckdb-query.")
    if not re.match(r"^(?:SELECT|WITH|DESCRIBE|SUMMARIZE)\b", masked, re.IGNORECASE):
        raise FinDataError(
            "[UNSAFE_SQL] Read-only duckdb-query allows only SELECT, WITH, DESCRIBE, or SUMMARIZE queries."
        )
    hit = _FORBIDDEN_SQL_KW_RE.search(masked)
    if hit:
        raise FinDataError(
            f"[UNSAFE_SQL] Forbidden SQL keyword '{hit.group(0).upper()}' in read-only duckdb-query."
        )

    cleaned = raw
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    return cleaned


def _duckdb_read_expr(path: Path, *, csv_as_text: bool = False) -> str:
    esc = str(path).replace("'", "''")
    suf = path.suffix.lower()
    if suf == ".parquet":
        return f"read_parquet('{esc}')"
    if suf in {".json", ".jsonl", ".ndjson"}:
        return f"read_json_auto('{esc}')"
    all_varchar = ", all_varchar=true" if csv_as_text else ""
    return f"read_csv_auto('{esc}', header=true, normalize_names=false{all_varchar})"


def _duckdb_parsed_amount_expr(acol_quoted: str) -> str:
    """SQL expression normalizing commas, INR/FX prefixes, trailing /-, and (neg) into DECIMAL(18, 2) or NULL."""
    cur_re = r"^([+-]?)\s*(?i)(?:INR|USD|EUR|GBP|Rs\.?|[$€£₹])\s*"
    s1 = f"TRIM(REGEXP_REPLACE(REGEXP_REPLACE(TRIM(CAST({acol_quoted} AS VARCHAR)), '{cur_re}', '\\1'), '/-$', ''))"
    inner = f"TRIM(REGEXP_REPLACE(REGEXP_REPLACE(TRIM(SUBSTR({s1}, 2, LENGTH({s1}) - 2)), '{cur_re}', '\\1'), '/-$', ''))"
    paren_norm = f"CASE WHEN LEFT({s1}, 1) = '(' AND RIGHT({s1}, 1) = ')' THEN '-' || {inner} ELSE {s1} END"
    grouped = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3})(?:\.[0-9]+)?"
    return (
        f"CASE WHEN NOT CONTAINS({paren_norm}, ',') OR REGEXP_FULL_MATCH({paren_norm}, '{grouped}') "
        f"THEN TRY_CAST(REPLACE({paren_norm}, ',', '') AS DECIMAL(18, 2)) END"
    )


def cmd_duckdb_profile(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        import duckdb
    except ImportError:
        return 2, _missing_scale_pkg_error("duckdb", "high-volume local SQL profiling")

    paths = [validate_safe_input_file(Path(p).expanduser().resolve(), max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=FinDataError) for p in args.input]

    out_path: Path | None = None
    if args.out:
        out_path = workspace_output_path(args.out, args.case_dir)
        protect_inputs(out_path, paths)
        check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))

    with _bounded_connection(duckdb, paths, args.case_dir, out_path, _limits(args)) as (con, plan):
        # All identifiers escaped via _quote_ident against schema allowlist before DuckDB sandbox lock
        union_sql = " UNION ALL BY NAME ".join(f"SELECT * FROM {_duckdb_read_expr(p, csv_as_text=True)}" for p in paths)  # nosec B608
        con.execute(f"CREATE TEMP TABLE _src AS {union_sql}")  # nosec B608
        _seal_duckdb_sandbox(con)

        desc_rows = con.execute("DESCRIBE _src").fetchall()
        columns = [{"name": str(r[0]), "type": str(r[1])} for r in desc_rows]
        col_names = {c["name"] for c in columns}

        for flag, col_val in (
            ("--amount-col", args.amount_col),
            ("--date-col", args.date_col),
            ("--vendor-col", args.vendor_col),
            ("--invoice-col", args.invoice_col),
        ):
            if col_val and col_val not in col_names:
                raise FinDataError(f"Column '{col_val}' passed to {flag} not found. Available: {sorted(col_names)}")

        row_count = int(_fetchone_required(con.execute("SELECT COUNT(*) FROM _src"), "row_count")[0])
        currency_col = next((name for name in sorted(col_names) if name.casefold() == "currency"), "")
        currency_expr = (
            f"NULLIF(UPPER(TRIM(CAST({_quote_ident(currency_col)} AS VARCHAR))), '')"
            if currency_col else "NULL"
        )
        money_filter = f" AND {currency_expr} IS NOT NULL" if currency_col else ""
        currency_scope = "by_currency" if currency_col else "currency_column_unavailable"
        unparseable_amount_rows: int | None = None
        if args.amount_col:
            acol_q = _quote_ident(args.amount_col)
            p_expr = _duckdb_parsed_amount_expr(acol_q)
            unparse_sql = f"SELECT COUNT(*) FROM _src WHERE {acol_q} IS NOT NULL AND TRIM(CAST({acol_q} AS VARCHAR)) <> '' AND {p_expr} IS NULL"  # nosec B608
            unparseable_amount_rows = int(
                _fetchone_required(con.execute(unparse_sql), "unparseable_amount_rows")[0]
            )
        date_range: dict[str, Any] | None = None
        unparseable_date_rows: int | None = None
        monthly_summary: list[dict[str, Any]] = []
        if args.date_col:
            dcol = _quote_ident(args.date_col)
            date_expr = f"TRY_CAST({dcol} AS DATE)"
            mm_sql = f"SELECT MIN({date_expr}), MAX({date_expr}), COUNT(*) FILTER (WHERE {dcol} IS NOT NULL AND {date_expr} IS NULL) FROM _src"  # nosec B608
            mm_row = _fetchone_required(con.execute(mm_sql), "date_range")
            date_range = {"min": _json_safe(mm_row[0]), "max": _json_safe(mm_row[1])}
            unparseable_date_rows = int(mm_row[2])
            month_expr = f"STRFTIME({date_expr}, '%Y-%m')"
            valid_date = f"{date_expr} IS NOT NULL"
            if args.amount_col:
                acol = _quote_ident(args.amount_col)
                amt_expr = _duckdb_parsed_amount_expr(acol)
                m_sql = f"SELECT {month_expr} AS ym, {currency_expr} AS currency, COUNT(*) AS cnt, SUM({amt_expr}) AS total_amt FROM _src WHERE {valid_date}{money_filter} GROUP BY 1, 2 ORDER BY 1, 2"  # nosec B608
                mrows = con.execute(m_sql).fetchall()
                monthly_summary = [
                    {"month": _json_safe(r[0]), "currency": _json_safe(r[1]), "count": int(r[2]), "total_amount": _json_safe(r[3])}
                    for r in mrows
                ]
            else:
                m_sql = f"SELECT {month_expr} AS ym, COUNT(*) AS cnt FROM _src WHERE {valid_date} GROUP BY 1 ORDER BY 1"  # nosec B608
                mrows = con.execute(m_sql).fetchall()
                monthly_summary = [{"month": _json_safe(r[0]), "count": int(r[1])} for r in mrows]

        distinct_vendors: int | None = None
        top_vendors: list[dict[str, Any]] = []
        if args.vendor_col:
            vcol = _quote_ident(args.vendor_col)
            dv_sql = f"SELECT COUNT(DISTINCT {vcol}) FROM _src"  # nosec B608
            distinct_vendors = int(
                _fetchone_required(con.execute(dv_sql), "distinct_vendors")[0]
            )
            if args.amount_col:
                acol = _quote_ident(args.amount_col)
                amt_expr = _duckdb_parsed_amount_expr(acol)
                tv_sql = (
                    f"WITH totals AS (SELECT {vcol} AS vendor, {currency_expr} AS currency, "  # nosec B608
                    f"COUNT(*) AS cnt, SUM({amt_expr}) AS total_amt FROM _src WHERE TRUE{money_filter} GROUP BY 1, 2) "  # nosec B608
                    "SELECT vendor, currency, cnt, total_amt FROM totals QUALIFY "
                    "ROW_NUMBER() OVER (PARTITION BY currency ORDER BY ABS(total_amt) DESC NULLS LAST, cnt DESC, vendor) <= 10 "
                    "ORDER BY currency, ABS(total_amt) DESC NULLS LAST, vendor"
                )
                vrows = con.execute(tv_sql).fetchall()
                top_vendors = [
                    {"vendor": _json_safe(r[0]), "currency": _json_safe(r[1]), "count": int(r[2]), "total_amount": _json_safe(r[3])}
                    for r in vrows
                ]
            else:
                tv_sql = f"SELECT {vcol} AS vendor, COUNT(*) AS cnt FROM _src GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 10"  # nosec B608
                vrows = con.execute(tv_sql).fetchall()
                top_vendors = [{"vendor": _json_safe(r[0]), "count": int(r[1])} for r in vrows]

        exact_dup_groups: int | None = None
        if args.vendor_col and args.invoice_col and args.amount_col:
            vcol = _quote_ident(args.vendor_col)
            icol = _quote_ident(args.invoice_col)
            acol = _quote_ident(args.amount_col)
            dup_sql = (
                "SELECT COUNT(*) FROM ("  # nosec B608
                f"SELECT {vcol}, {icol}, {acol}, {currency_expr} FROM _src "
                f"WHERE {icol} IS NOT NULL AND CAST({icol} AS VARCHAR) <> ''{money_filter} "
                "GROUP BY 1, 2, 3, 4 HAVING COUNT(*) > 1"
                ") t"
            )
            exact_dup_groups = int(_fetchone_required(con.execute(dup_sql), "exact_dup_groups")[0])
    res: dict[str, Any] = {
        "status": "duckdb_profiled",
        "capacity": plan,
        "inputs": [{"file": str(p), "sha256": sha256_file(p)} for p in paths],
        "row_count": row_count,
        "unparseable_amount_rows": unparseable_amount_rows,
        "unparseable_date_rows": unparseable_date_rows,
        "currency_scope": currency_scope,
        "columns": columns,
        "date_range": date_range,
        "monthly_summary": monthly_summary,
        "distinct_vendors": distinct_vendors,
        "top_vendors": top_vendors,
        "exact_duplicate_candidate_groups": exact_dup_groups,
        "out_file": str(out_path) if out_path else None,
    }
    if out_path is not None:
        atomic_write_text(out_path, json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "duckdb_profile",
                "tool": "extract_optional.py duckdb-profile",
                "inputs": {"files": [str(p) for p in paths]},
                "outputs": {"row_count": row_count, "out_file": str(out_path) if out_path else None},
                "summary": f"Profiled {row_count} row(s) across {len(paths)} file(s) via optional DuckDB.",
            },
        )
    return 0, res


def cmd_duckdb_query(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    try:
        import duckdb
    except ImportError:
        return 2, _missing_scale_pkg_error("duckdb", "high-volume read-only SQL slicing/joining")

    if args.limit < 1:
        raise FinDataError("--limit must be >= 1.")

    clean_sql = _validate_readonly_duckdb_sql(args.sql)
    tables: list[tuple[str, Path]] = []
    seen_aliases: set[str] = set()
    for spec in args.table:
        if "=" not in spec:
            raise FinDataError(f"Invalid --table '{spec}'. Expected ALIAS=PATH.")
        alias, raw_path = spec.split("=", 1)
        alias = alias.strip()
        if not _ALIAS_RE.match(alias):
            raise FinDataError(f"Invalid SQL table alias '{alias}'. Use letters, digits, and underscore only.")
        if alias in seen_aliases:
            raise FinDataError(f"Duplicate --table alias '{alias}'.")
        seen_aliases.add(alias)
        src = validate_safe_input_file(
            Path(raw_path.strip()).expanduser().resolve(),
            max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES,
            error_cls=FinDataError,
        )
        tables.append((alias, src))

    out_path = workspace_output_path(args.out, args.case_dir)
    protect_inputs(out_path, (path for _, path in tables))
    check_safe_private_dir(out_path.parent, allow_non_private=_resolve_allow_non_private(args))

    with _bounded_connection(duckdb, [path for _, path in tables], args.case_dir, out_path, _limits(args)) as (con, plan):
        for alias, src in tables:
            tbl_sql = f"CREATE TEMP TABLE {_quote_ident(alias)} AS SELECT * FROM {_duckdb_read_expr(src)}"  # nosec B608
            con.execute(tbl_sql)
        _seal_duckdb_sandbox(con)
        cur = con.execute(clean_sql)
        headers = [str(d[0]) for d in (cur.description or [])]
        rows: list[tuple[Any, ...]] = []
        remaining = min(16, plan["limits"]["memory_mib"] // 8) * 1024 * 1024
        truncated = False
        while True:
            requested = min(256, args.limit + 1 - len(rows))
            batch = cur.fetchmany(requested)
            for row in batch:
                if len(rows) == args.limit:
                    truncated = True
                    break
                remaining -= len(json.dumps(row, default=str)) + 64 * len(row)
                if remaining < 0:
                    raise FinDataError("This result is too large to return safely. Select fewer columns or a smaller period.")
                rows.append(row)
            if truncated or len(batch) < requested:
                break

    if out_path.suffix.lower() == ".json":
        records = [
            {h: _json_safe(v) for h, v in zip(headers, row)}
            for row in rows
        ]
        atomic_write_text(out_path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    else:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        if headers:
            writer.writerow(headers)
        for row in rows:
            writer.writerow(["" if v is None else str(_json_safe(v)) for v in row])
        atomic_write_text(out_path, buf.getvalue())

    res = {
        "status": "duckdb_queried",
        "capacity": plan,
        "tables": {alias: str(src) for alias, src in tables},
        "headers": headers,
        "rows_returned": len(rows),
        "limit": args.limit,
        "truncated": truncated,
        "out_file": str(out_path),
    }
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {
                "action": "duckdb_query",
                "tool": "extract_optional.py duckdb-query",
                "inputs": {"tables": {alias: str(src) for alias, src in tables}, "sql": clean_sql},
                "outputs": {"rows_returned": len(rows), "truncated": truncated, "out_file": str(out_path)},
                "summary": f"Ran read-only DuckDB query returning {len(rows)} row(s) into {out_path.name}.",
            },
        )
    return 0, res


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Optional FinDet helpers for legacy .xls, .xlsb, digital .pdf, trial OCR, and DuckDB scale queries."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Check availability of optional doc, scale (duckdb, rapidfuzz), and trial OCR packages.")
    p_doc = sub.add_parser("ensure-doc-libs", help="Check or (only with explicit --confirm) install optional document libraries (PDF, .xls, .xlsb).")
    p_doc.add_argument("--confirm", action="store_true", help="Explicitly install requirements-optional.txt after user consent.")
    probe = sub.add_parser("capacity", help="Check local headroom before a demanding job. No installation or data upload.")
    probe.add_argument("--input", action="append", default=[])
    probe.add_argument("--case-dir", default="")

    p_xls = sub.add_parser("xls-to-csv", help="Convert legacy .xls workbook sheet to provenance-tagged CSV (requires xlrd).")
    p_xls.add_argument("--input", required=True)
    p_xls.add_argument("--out", required=True)
    p_xls.add_argument("--sheet", default="")
    p_xls.add_argument("--allow-macro-readonly", action="store_true", help="Explicitly allow read-only cell extraction via xlrd when an OLE2 .xls contains VBA macro streams.")
    p_xls.add_argument("--case-dir", default="")
    p_xls.add_argument("--allow-non-private-dir", action="store_true")

    p_xlsb = sub.add_parser("xlsb-to-csv", help="Convert Excel binary .xlsb or large workbook to provenance-tagged CSV (requires python-calamine).")
    p_xlsb.add_argument("--input", required=True)
    p_xlsb.add_argument("--out", required=True)
    p_xlsb.add_argument("--sheet", default="")
    p_xlsb.add_argument("--case-dir", default="")
    p_xlsb.add_argument("--allow-non-private-dir", action="store_true")

    p_pdf = sub.add_parser("pdf-extract", help="Extract tables or text lines from digital PDF with page citations (requires pdfplumber or pypdfium2).")
    p_pdf.add_argument("--input", required=True)
    p_pdf.add_argument("--out", required=True)
    p_pdf.add_argument("--mode", choices=("auto", "tables", "lines"), default="auto",
                       help="Auto selects tables or cited text lines. Set a mode for a fixed output schema.")
    add_pdf_password_options(p_pdf)
    p_pdf.add_argument("--case-dir", default="")
    p_pdf.add_argument("--allow-non-private-dir", action="store_true")

    p_pdf_batch = sub.add_parser("pdf-batch", help="Extract selectable text/tables from a folder or list of PDFs in one pass.")
    p_pdf_batch.add_argument("--input", action="append", required=True, help="PDF file or directory path (repeatable).")
    p_pdf_batch.add_argument("--out", required=True, help="Output .jsonl, .json, or .csv inside safe private workspace.")
    p_pdf_batch.add_argument("--recursive", action="store_true", help="Recurse subdirectories when scanning PDF folders.")
    p_pdf_batch.add_argument("--mode", choices=("auto", "tables", "lines", "invoices"), default="auto", help="invoices adds a normalized invoice record (number/date/supplier/lines/totals, heuristic) per document.")
    p_pdf_batch.add_argument("--granularity", choices=("document", "lines"), default="document",
                             help="CSV row granularity when --out is .csv.")
    p_pdf_batch.add_argument("--include-tables", action="store_true", help="Include extracted table arrays in JSON/JSONL records.")
    p_pdf_batch.add_argument("--index-only", action="store_true", help="Emit compact metadata, date hints, and signal flags without full PDF text.")
    p_pdf_batch.add_argument("--full-text", action="store_true", help="Emit full extracted text/tables even for large batches (>=25 PDFs); without it, large batches default to --index-only.")
    p_pdf_batch.add_argument("--changed-since", default="", help="Prior pdf-batch JSON/JSONL or manifest file; skip unchanged PDFs by SHA-256.")
    p_pdf_batch.add_argument("--checkpoint", default="", help="Partial-progress checkpoint JSONL (default: <out>.checkpoint.jsonl); finished files are appended immediately and reused on re-run.")
    p_pdf_batch.add_argument("--no-checkpoint", action="store_true", help="Disable checkpoint writing/reuse for this batch.")
    p_pdf_batch.add_argument("--since", default="", help="Only process PDFs dated on or after YYYY-MM-DD (undated PDFs stay included).")
    p_pdf_batch.add_argument("--until", default="", help="Only process PDFs dated on or before YYYY-MM-DD (undated PDFs stay included).")
    p_pdf_batch.add_argument("--recent-months", type=int, default=0, help="Convenience calendar-month window ending at --until or latest dated PDF.")
    p_pdf_batch.add_argument("--max-files", type=int, default=500, help="Maximum PDFs per batch command (default: 500).")
    add_pdf_password_options(p_pdf_batch)
    p_pdf_batch.add_argument("--case-dir", default="")
    p_pdf_batch.add_argument("--allow-non-private-dir", action="store_true")

    p_ocr = sub.add_parser("ocr-pdf", help="Run opt-in local CPU OCR on a scanned image-only PDF (requires pypdfium2 + rapidocr-onnxruntime).")
    p_ocr.add_argument("--input", required=True)
    p_ocr.add_argument("--out", required=True)
    add_pdf_password_options(p_ocr)
    p_ocr.add_argument("--case-dir", default="")
    p_ocr.add_argument("--allow-non-private-dir", action="store_true")

    p_dp = sub.add_parser("duckdb-profile", help="Profile high-volume CSV/JSON/Parquet ledgers via optional local DuckDB.")
    p_dp.add_argument("--input", action="append", required=True, help="Input file path (repeatable; combined via UNION ALL BY NAME).")
    p_dp.add_argument("--amount-col", default="")
    p_dp.add_argument("--date-col", default="")
    p_dp.add_argument("--vendor-col", default="")
    p_dp.add_argument("--invoice-col", default="")
    p_dp.add_argument("--out", default="")
    p_dp.add_argument("--case-dir", default="")
    p_dp.add_argument("--allow-non-private-dir", action="store_true")

    p_dq = sub.add_parser("duckdb-query", help="Run read-only SQL slice/join over high-volume local files via optional DuckDB.")
    p_dq.add_argument("--table", action="append", required=True, help="Table mapping ALIAS=PATH (repeatable).")
    p_dq.add_argument("--sql", required=True, help="Read-only SELECT/WITH/DESCRIBE/SUMMARIZE query.")
    p_dq.add_argument("--out", required=True, help="Output CSV or JSON file inside a safe private directory.")
    p_dq.add_argument("--limit", type=int, default=50000)
    p_dq.add_argument("--case-dir", default="")
    p_dq.add_argument("--allow-non-private-dir", action="store_true")
    for command in (probe, p_dp, p_dq):
        command.add_argument("--memory-mib", type=int, help="Lower the DuckDB memory budget in MiB.")
        command.add_argument("--scratch-mib", type=int, help="Lower temporary disk space in MiB. Zero disables spill.")
        command.add_argument("--threads", type=int, help="Lower the worker thread count.")
        command.add_argument("--seconds", type=int, help="Shorten the query interruption timer.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            rc, payload = 0, cmd_check(args)
        elif args.command == "ensure-doc-libs":
            rc, payload = cmd_ensure_doc_libs(args)
        elif args.command == "capacity":
            paths = [validate_safe_input_file(Path(raw).expanduser().resolve(),
                                              max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=FinDataError)
                     for raw in args.input]
            payload = capacity(paths, args.case_dir, ceiling=_limits(args))
            rc = 2 if payload["status"] == "hold" else 0
        elif args.command == "xls-to-csv":
            rc, payload = cmd_xls_to_csv(args)
        elif args.command == "xlsb-to-csv":
            rc, payload = cmd_xlsb_to_csv(args)
        elif args.command == "ocr-pdf":
            rc, payload = cmd_ocr_pdf(args)
        elif args.command == "duckdb-profile":
            rc, payload = cmd_duckdb_profile(args)
        elif args.command == "duckdb-query":
            rc, payload = cmd_duckdb_query(args)
        elif args.command == "pdf-batch":
            rc, payload = cmd_pdf_batch(args)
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
