"""Shared PDF access and selection of page-cited rows."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import warnings

from finmath import FinDataError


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
