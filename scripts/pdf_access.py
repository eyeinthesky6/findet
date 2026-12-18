"""Shared PDF access, layout-preserving digital extraction, and row selection."""

from __future__ import annotations

import argparse
import getpass
import importlib.util
import os
import re
import sys
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

from finmath import FinDataError, clean_text_cell
from security_guard import scan_pdf_safety
from skill_package import dependency_command

_SKILLS_REQ_FILE = Path(__file__).resolve().parent.parent / "requirements-optional.txt"
_MULTI_GAP_RE = re.compile(r" {3,}")


def pdf_reader_status() -> dict[str, bool]:
    has_pdfplumber = importlib.util.find_spec("pdfplumber") is not None
    has_pypdfium2 = importlib.util.find_spec("pypdfium2") is not None
    return {
        "pdfplumber": has_pdfplumber,
        "pypdfium2": has_pypdfium2,
        "digital_pdf_ready": has_pdfplumber or has_pypdfium2,
    }


def doc_lib_missing_message(pkg: str, fmt_label: str) -> str:
    req_file = _SKILLS_REQ_FILE.resolve()
    return (
        f"{fmt_label} requires optional package '{pkg}'. With explicit user approval, run outside the session: "
        f'{dependency_command("--with-doc-libs")} (or with explicit authorization during a run: '
        f'{dependency_command("--with-doc-libs")} --confirm-in-session, or python -m pip install -r "{req_file}").'
    )


def normalize_pdf_layout_line(raw: str) -> str:
    """Normalize layout text while keeping multi-column boundaries separated by double spaces."""
    stripped = raw.replace("\xa0", " ").strip()
    if not stripped:
        return ""
    return _MULTI_GAP_RE.sub("  ", stripped)


def split_multiline_table_row(
    row: list[Any] | tuple[Any, ...] | None,
    clean_cell: Callable[[Any], str] = clean_text_cell,
) -> list[list[str]]:
    """Split stacked sub-rows when multiple bordered table columns share identical line counts."""
    raw_cells = list(row or [])
    if not raw_cells:
        return []
    per_cell_lines = [
        [clean_cell(part) for part in clean_cell(cell).splitlines() if clean_cell(part)]
        for cell in raw_cells
    ]
    multi_counts = {len(lines) for lines in per_cell_lines if len(lines) > 1}
    multi_col_count = sum(1 for lines in per_cell_lines if len(lines) > 1)
    expanded: list[list[str]] = []
    if len(multi_counts) == 1 and multi_col_count >= 2:
        row_count = next(iter(multi_counts))
        for idx in range(row_count):
            sub_row = [
                lines[idx] if len(lines) == row_count else (lines[0] if len(lines) == 1 and idx == 0 else "")
                for lines in per_cell_lines
            ]
            while sub_row and not sub_row[-1]:
                sub_row.pop()
            if any(sub_row):
                expanded.append(sub_row)
        return expanded
    single_row = [" ".join(lines) for lines in per_cell_lines]
    while single_row and not single_row[-1]:
        single_row.pop()
    return [single_row] if any(single_row) else []


def _extract_plumber_page_text(page: Any) -> str:
    try:
        layout_text = page.extract_text(layout=True, x_tolerance=2) or ""
    except TypeError:
        layout_text = ""
    if layout_text.strip():
        return "\n".join(norm for raw in layout_text.splitlines() if (norm := normalize_pdf_layout_line(raw)))
    plain = page.extract_text() or ""
    return "\n".join(cleaned for raw in plain.splitlines() if (cleaned := clean_text_cell(raw)))


def _raise_if_password_error(path: Path, exc: BaseException) -> None:
    err_msg = f"{type(exc).__name__} {exc}".lower()
    if "password" in err_msg or "encrypted" in err_msg or "decrypt" in err_msg:
        raise FinDataError(
            f"[PASSWORD_PROTECTED_PDF] PDF '{path.name}' is password-protected. "
            "Confirm the document password and use --prompt-pdf-password in a local terminal."
        ) from exc


def extract_digital_pdf_content(
    path: Path,
    *,
    # Empty default sentinel, not a credential
    pdf_password: str = "",  # nosec B107
    page_number: int | None = None,
    include_tables: bool = True,
    include_lines: bool = True,
) -> dict[str, Any]:
    """Read digital PDF text lines and tables read-only via pdfplumber or fallback pypdfium2."""
    security_warnings = scan_pdf_safety(path, error_cls=FinDataError)
    table_rows: list[tuple[int, int, int, list[str]]] = []
    line_rows: list[tuple[int, int, str]] = []
    page_texts: dict[int, str] = {}
    total_text_chars = 0
    text_pages = 0
    table_pages = 0

    pdfplumber_mod: Any = None
    try:
        import pdfplumber as pdfplumber_mod
    except ImportError:
        pdfplumber_mod = None

    if pdfplumber_mod is not None:
        engine = "pdfplumber"
        try:
            pdf_ctx = pdfplumber_mod.open(str(path), password=pdf_password or None)
        except Exception as exc:
            _raise_if_password_error(path, exc)
            raise
        with pdf_ctx as pdf:
            page_count = len(pdf.pages)
            if page_number is not None and (page_number < 1 or page_number > page_count):
                raise FinDataError("The cited page is outside the PDF.")
            page_items = (
                [(page_number, pdf.pages[page_number - 1])]
                if page_number is not None
                else list(enumerate(pdf.pages, start=1))
            )
            for p_idx, original_page in page_items:
                page = original_page.dedupe_chars()
                page_text = _extract_plumber_page_text(page)
                page_texts[p_idx] = page_text
                stripped_len = len(page_text.strip())
                total_text_chars += stripped_len
                if stripped_len:
                    text_pages += 1
                if include_lines and stripped_len:
                    for l_idx, line in enumerate(page_text.splitlines(), start=1):
                        if line:
                            line_rows.append((p_idx, l_idx, line))
                if include_tables:
                    tables = page.extract_tables() or []
                    page_has_table = False
                    for t_idx, tbl in enumerate(tables, start=1):
                        t_row_seq = 0
                        for row in tbl or []:
                            for split_row in split_multiline_table_row(row, clean_text_cell):
                                t_row_seq += 1
                                page_has_table = True
                                table_rows.append((p_idx, t_idx, t_row_seq, split_row))
                    if page_has_table:
                        table_pages += 1
    else:
        try:
            import pypdfium2 as pdfium
        except ImportError as exc:
            raise FinDataError(doc_lib_missing_message("pdfplumber", f"PDF document '{path.name}'")) from exc
        engine = "pypdfium2"
        try:
            pdf_doc = pdfium.PdfDocument(str(path), password=pdf_password or None)
        except Exception as exc:
            _raise_if_password_error(path, exc)
            raise
        try:
            page_count = len(pdf_doc)
            if page_number is not None and (page_number < 1 or page_number > page_count):
                raise FinDataError("The cited page is outside the PDF.")
            indices = [page_number] if page_number is not None else list(range(1, page_count + 1))
            for p_idx in indices:
                page = pdf_doc[p_idx - 1]
                textpage = page.get_textpage()
                try:
                    raw_text = textpage.get_text_bounded() or ""
                finally:
                    textpage.close()
                    page.close()
                norm_lines = [norm for raw in raw_text.splitlines() if (norm := normalize_pdf_layout_line(raw))]
                page_text = "\n".join(norm_lines)
                page_texts[p_idx] = page_text
                if page_text:
                    total_text_chars += len(page_text)
                    text_pages += 1
                    if include_lines:
                        for l_idx, line in enumerate(norm_lines, start=1):
                            line_rows.append((p_idx, l_idx, line))
        finally:
            pdf_doc.close()

    return {
        "engine": engine,
        "page_count": page_count,
        "page_texts": page_texts,
        "line_rows": line_rows,
        "table_rows": table_rows,
        "text_pages": text_pages,
        "table_pages": table_pages,
        "total_text_chars": total_text_chars,
        "security_warnings": security_warnings,
    }


def prefer_pdf_tables(rows: int, multi_column: int, lines: int, table_pages: int, text_pages: int) -> bool:
    """Use the same sparse-box check for inspection and export."""
    sparse = lines > max(rows * 2, 6) and (rows <= 4 or table_pages * 2 <= text_pages)
    return rows >= 2 and multi_column >= 2 and not sparse


def add_pdf_password_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pdf-password", default="", help="Legacy explicit PDF password. Prefer hidden input.")
    group.add_argument(
        "--prompt-pdf-password", action="store_true",
        help="Ask once in a local terminal. Reuse the password for the PDFs selected in this command.",
    )


def resolve_pdf_password(args: argparse.Namespace | None = None) -> str:
    if args is not None and getattr(args, "prompt_pdf_password", False):
        if not sys.stdin.isatty():
            raise FinDataError("A local terminal is required for hidden PDF password entry.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("PDF document password for this group: ")
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise FinDataError("Hidden PDF password entry was unavailable or cancelled.") from None
        if not password:
            raise FinDataError("No PDF password was entered.")
        return password
    return str(getattr(args, "pdf_password", "") or os.environ.get("FINDET_PDF_PASSWORD", ""))
