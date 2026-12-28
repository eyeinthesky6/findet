"""Read stable line locators from authorized, text-bearing business documents."""

from __future__ import annotations

import re
from email import policy
from email.parser import BytesParser
from pathlib import Path

from finmath import FinDataError, read_text_auto
from pdf_access import extract_digital_pdf_content, resolve_pdf_password
from security_guard import validate_safe_input_file
from word_documents import LEGACY_WORD_SUFFIX, WORD_SUFFIXES, block_text, read_word_blocks

DOCUMENT_EXTENSIONS = {".txt", ".md", ".eml", ".pdf", *WORD_SUFFIXES, LEGACY_WORD_SUFFIX}


def read_document_lines(path: Path, section: str) -> dict[str, str]:
    """Use one-based PDF pages and lines, or physical lines in text, Word, and plain email bodies."""
    suffix = path.suffix.lower()
    validate_safe_input_file(path, error_cls=FinDataError)
    if suffix == ".pdf":
        page = re.fullmatch(r"page-([1-9][0-9]{0,5})", section)
        if page is None:
            raise FinDataError("PDF evidence needs a one-based page locator such as page-2.")
        extracted = extract_digital_pdf_content(
            path,
            pdf_password=resolve_pdf_password(),
            page_number=int(page[1]),
            include_tables=False,
            include_lines=True,
        )
        text = extracted["page_texts"].get(int(page[1]), "")
    elif suffix == ".eml" and section == "body":
        message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        body = message.get_body(preferencelist=("plain",))
        if body is None:
            raise FinDataError("The email has no plain-text body. Use an authorized text export of the visible message.")
        text = body.get_content()
    elif (suffix in WORD_SUFFIXES or suffix == LEGACY_WORD_SUFFIX) and not section:
        blocks, _ = read_word_blocks(path)
        return {str(index): line for index, block in enumerate(blocks, 1) if (line := block_text(block).strip())}
    elif suffix in {".txt", ".md"} and not section:
        text, _ = read_text_auto(path)
    else:
        raise FinDataError("Use a text file, a Word document, a plain email body locator, or a digital PDF page.")
    return {str(index): line for index, line in enumerate(text.splitlines(), 1) if line.strip()}


def normalized_excerpt(text: str) -> str:
    return " ".join(text.split())
