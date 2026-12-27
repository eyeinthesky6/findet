"""Synthetic first use, corrections, authority and evidence drift."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import company_books as books
from finmath import FinDataError, sha256_file

Row = dict[str, Any]


@pytest.fixture
def plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Row:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "company"))
    records = tmp_path / "records"
    records.mkdir()
    invoice = records / "source.csv"
    invoice.write_text("Event,Value\nInvoice,125.50\nReceived,100.00\n")
    rows = [dict(zip(books.FIELDS, ["2026-04-15", ref, account, dr, cr, invoice.name, line, "=1+1"], strict=True))
            for ref, account, dr, cr, line in [
                ("INV1", "Customer", "125.50", 0, "row 2"), ("INV1", "Sales", 0, "125.50", "row 2"),
                ("PAY1", "Bank", "100", 0, "row 3"), ("PAY1", "Customer", 0, "100", "row 3")]]
    return {"owner": {"approved_creation": True, "confirmed_missing": True, "confirmation_ref": "Synthetic owner request 1"},
            "book": {"company": "Sample", "currency": "INR", "journal": rows,
                     "accounts": {"Bank": "Cash", "Customer": "Asset", "Sales": "Income"},
                     "sources": {invoice.name: sha256_file(invoice)}}}


def test_first_book_and_later_owner_edits(plan: Row, tmp_path: Path) -> None:
    xl = pytest.importorskip("openpyxl")
    records = tmp_path / "records"
    summary = books.create(plan, records, Path("Finance/Books.xlsx"))
    path = Path(summary["out"])
    assert summary["journal_result"] == 125.5 and summary["journal_cash"] == 100
    assert books.check(path, records)["entries"] == 2
    with pytest.raises(FinDataError):
        books.create(plan, records, path)
    book = xl.load_workbook(path)
    assert book["Journal"]["H2"].data_type == "s" and book["Journal"]["I2"].data_type == "f"
    assert "SUMIF" in book["Balances"]["C2"].value and "COUNT" in book["Cash plan"]["F2"].value
    revised = path.with_name("Reviewed.xlsx")
    book["Journal"]["D4"] = 90
    book.save(revised)
    with pytest.raises(FinDataError, match="Unbalanced"):
        books.check(revised, records)
    book["Journal"]["E5"] = 90
    book.save(revised)
    assert books.check(revised, records)["journal_cash"] == 90
    book["Journal"]["D4"] = "=90"
    book.save(revised)
    with pytest.raises(FinDataError, match="literal"):
        books.check(revised, records)
    (records / "source.csv").write_text("changed")
    with pytest.raises(FinDataError, match="original"):
        books.check(path, records)
    assert sha256_file(path) == summary["sha256"]


@pytest.mark.parametrize("fault", ["unconfirmed", "approval", "duplicate", "currency", "precision", "escape", "wrong_account"])
def test_hold_before_creation(plan: Row, tmp_path: Path, fault: str) -> None:
    data = plan["book"]
    if fault == "unconfirmed":
        plan["owner"]["confirmed_missing"] = False
    if fault == "approval":
        plan["owner"]["approved_creation"] = "yes"
    if fault == "duplicate":
        data["journal"].extend(data["journal"][:2])
    if fault == "currency":
        data["currency"] = "abc"
    if fault == "precision":
        data["journal"][0]["debit"] = "125.551"
    if fault == "wrong_account":
        data["journal"][0]["account"] = "Cash?"
    with pytest.raises(FinDataError):
        books.create(plan, tmp_path / "records", Path("../escape.xlsx" if fault == "escape" else "book.xlsx"))
    assert not list(tmp_path.rglob("*.xlsx"))


def test_staging_document_lines_and_unknown_files_are_never_posted(plan: Row, tmp_path: Path) -> None:
    import importlib.util
    import zipfile

    xl = pytest.importorskip("openpyxl")
    records = tmp_path / "records"
    (records / "scan.png").write_bytes(b"unsupported")
    (records / "notes.txt").write_text("=1+1\nPayment under review.")
    with zipfile.ZipFile(records / "contract.docx", "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>Lease starting May</w:t></w:r></w:p></w:body></w:document>')
    files = ["notes.txt", "scan.png", "source.csv", "contract.docx"]
    if importlib.util.find_spec("pdfplumber"):
        from test_pdf_batch_and_install import _build_minimal_pdf

        (records / "bill.pdf").write_bytes(_build_minimal_pdf(["Invoice INV-7", "USD 12.50"]))
        files.append("bill.pdf")
    data = {"owner": plan["owner"], "company": "Example", "files": files}
    result = books.create(data, records, Path("Staged.xlsx"), stage=True)
    assert result["status"] == "unverified_extraction" and "scan.png" in result["attention"]
    wb = xl.load_workbook(result["out"])
    assert wb.sheetnames == ["Coverage", "Source lines"]
    assert wb["Source lines"]["C2"].data_type == "s" and wb["Source lines"]["C2"].value == "=1+1"
    assert any(text == "Lease starting May" and loc == "Block 1" for _, loc, text, *_ in wb["Source lines"].values)
    if "bill.pdf" in files:
        assert any("12.50" in text and "Page 1" in loc for _, loc, text, *_ in wb["Source lines"].values)
    with pytest.raises(FinDataError):
        books.create({**data, "files": ["../other.txt"]}, records, Path("Unsafe.xlsx"), stage=True)
