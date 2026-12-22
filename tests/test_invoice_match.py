"""Native invoice normalization + three-way matching (no agent ad-hoc parsers)."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import invoice_match  # noqa: E402
import pdf_access  # noqa: E402


def test_normalize_invoice_record_text_layouts() -> None:
    lines = [
        "Dayton Castings INVOICE",
        "Invoice no.: DC-31153",
        "Invoice date: 2026-10-09",
        "Your PO: PO-10170",
        "PO line Item Description Qty Unit price Amount",
        "1 CAST-1-BODY Valve body casting 1in 40 18.40 736.00",
        "Subtotal 736.00",
        "TOTAL DUE 821.00",
    ]
    rec = pdf_access.normalize_invoice_record(lines, [])
    assert rec["invoice_number"] == "DC-31153"
    assert rec["purchase_order"] == "PO-10170"
    assert rec["invoice_date"] == "2026-10-09"
    assert rec["supplier_name"] == "Dayton Castings"
    assert rec["lines"][0]["quantity"] == "40"
    assert rec["lines"][0]["unit_price"] == "18.40"
    assert rec["grand_total"] == "821.00"

    qty_first = [
        "Keystone Fasteners INVOICE",
        "Invoice #: KF-20319",
        "Date: 2026-10-12",
        "Customer PO: PO-10191",
        "Qty Item / description Unit price Extension",
        "5000 HEX-NUT-10 Hex nut M10 brass 0.09 450.00",
        "Amount due 1,043.50",
    ]
    rec2 = pdf_access.normalize_invoice_record(qty_first, [])
    assert rec2["purchase_order"] == "PO-10191"
    assert rec2["lines"][0]["quantity"] == "5000"
    assert rec2["lines"][0]["amount"] == "450.00"


def test_invoice_match_statuses() -> None:
    records = [
        {"source_file": "a.pdf", "input_sha256": "x", "invoice": {
            "invoice_number": "INV-1", "purchase_order": "PO-1",
            "lines": [{"description": "CAST-1-BODY Valve body", "quantity": "40",
                       "unit_price": "18.40", "amount": "736.00"}]}},
        {"source_file": "b.pdf", "input_sha256": "y", "invoice": {
            "invoice_number": "INV-2", "purchase_order": "PO-1",
            "lines": [{"description": "CAST-1-BODY Valve body", "quantity": "40",
                       "unit_price": "19.40", "amount": "776.00"}]}},
        {"source_file": "c.pdf", "input_sha256": "z", "invoice": {
            "invoice_number": "INV-3", "purchase_order": "PO-9",
            "lines": [{"description": "Unknown widget", "quantity": "1",
                       "unit_price": "5.00", "amount": "5.00"}]}},
    ]
    po_lines = [{"po_id": "PO-1", "line": "1", "sku": "CAST-1-BODY",
                 "description": "CAST-1-BODY Valve body casting", "qty": "40", "unit_price": "18.40"}]
    receipts = [{"id": "RCV-1", "po_id": "PO-1", "status": "posted"}]
    receipt_lines = [{"receipt_id": "RCV-1", "po_line": "1", "qty_received": "40"}]
    result = invoice_match.match_invoices(records, po_lines, receipts, receipt_lines)
    by_no = {inv["invoice_number"]: inv for inv in result["invoices"]}
    assert by_no["INV-1"]["status"] == "matched"
    assert by_no["INV-2"]["status"] == "on_hold"
    assert by_no["INV-2"]["lines"][0]["reasons"] == ["price_diff"]
    assert by_no["INV-3"]["status"] == "no_po"
    assert result["counts"] == {"matched": 1, "on_hold": 1, "no_po": 1}
    assert Decimal("40") == Decimal(by_no["INV-1"]["lines"][0]["received_qty"])
