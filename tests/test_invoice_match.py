"""Native invoice normalization + three-way matching (no agent ad-hoc parsers)."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import invoice_match  # noqa: E402
import map_table  # noqa: E402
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
    # INV-1 already used the 40 units ordered and received.
    assert by_no["INV-2"]["lines"][0]["reasons"] == ["price_diff", "qty_over_received", "qty_over_ordered"]
    assert by_no["INV-3"]["status"] == "no_po"
    assert result["counts"] == {"matched": 1, "on_hold": 1, "no_po": 1}
    assert Decimal("40") == Decimal(by_no["INV-1"]["lines"][0]["received_qty"])


def test_unreadable_prices_and_quantities_visible() -> None:
    """Non-finite and corrupt prices/quantities must appear in line results, not be silently None."""
    records = [
        {"source_file": "a.pdf", "input_sha256": "x", "invoice": {
            "invoice_number": "INV-BAD", "purchase_order": "PO-1",
            "lines": [
                {"description": "CAST-1-BODY Valve body", "quantity": "Infinity",
                 "unit_price": "18.40"},  # non-finite qty
                {"description": "CAST-1-BODY Valve body", "quantity": "10",
                 "unit_price": "NaN"},   # NaN price
            ],
        }},
    ]
    po_lines = [{"po_id": "PO-1", "line": "1", "sku": "CAST-1-BODY",
                 "description": "CAST-1-BODY Valve body casting", "qty": "40", "unit_price": "18.40"}]
    result = invoice_match.match_invoices(records, po_lines)
    inv = result["invoices"][0]
    # Non-finite qty must be flagged as unreadable_qty, not silently absent.
    line_inf_qty = inv["lines"][0]
    assert line_inf_qty.get("unreadable_qty") is not None, (
        "Non-finite quantity 'Infinity' must appear as unreadable_qty in the line result"
    )
    assert "unreadable_qty" in line_inf_qty.get("reasons", [line_inf_qty.get("unreadable_qty", "")]) \
        or line_inf_qty.get("unreadable_qty"), "Non-finite qty must be flagged"
    # NaN price must be flagged as unreadable_price.
    line_nan_price = inv["lines"][1]
    assert line_nan_price.get("unreadable_price") is not None, (
        "Non-finite price 'NaN' must appear as unreadable_price in the line result"
    )


def test_semicolon_csv_comma_decimal_flagged(tmp_path: Path) -> None:
    """item-5: semicolon CSV with comma-decimal values must be flagged, not silently parsed wrong.

    Three cases:
    - '1.234,56' — European thousands+decimal notation: cannot be parsed safely → error on parse.
    - '12,50'    — European decimal: looks like 2-digit grouping but doesn't fit thousands; error.
    - '1,234'    — Ambiguous: thousands (1234) or European decimal (1.234); must be flagged.

    map_table must set a conversion_notice naming the ambiguous/problematic values.
    """
    # Build a semicolon-delimited file with European-format numbers.
    csv_content = (
        "vendor;amount;days\n"
        "Alpha;1.234,56;30\n"
        "Beta;12,50;45\n"
        "Gamma;1,234;60\n"
        "Delta;5000;15\n"
    )
    csv_file = tmp_path / "semicolon_test.csv"
    csv_file.write_text(csv_content, encoding="utf-8")

    result = map_table._read_raw_table(csv_file)
    notice = result.get("conversion_notice") or ""

    # 1. The file must be detected as semicolon-delimited.
    assert "semicolon" in notice.lower() or ";" in notice, (
        f"Expected semicolon-delimited detection, got notice: {notice!r}"
    )

    # 2. The notice must flag ambiguous/comma-decimal values — not silently ignore them.
    # It should mention at least one of the problematic values or use the word "ambiguous".
    problematic_tokens = ["1,234", "12,50", "1.234,56", "ambiguous", "comma-decimal", "comma decimal"]
    assert any(tok in notice for tok in problematic_tokens), (
        f"conversion_notice must name the ambiguous/comma-decimal values: {notice!r}"
    )

    # 3. The raw records must NOT have silently coerced '1.234,56' to 1234.56 or similar.
    # The value must remain as the raw string in the records so callers can decide.
    records = result.get("records", [])
    amount_vals = [str(r.get("amount", "")) for r in records]
    # '1.234,56' must NOT have been silently stripped to '123456' or '1234.56'.
    assert "1.234,56" in amount_vals or any("1.234,56" in v for v in amount_vals), (
        f"'1.234,56' must be preserved as raw string in records, got: {amount_vals}"
    )

    # 4. Attempting to parse '1.234,56' through parse_decimal must raise FinDataError.
    from finmath import parse_decimal, FinDataError as FDE
    try:
        parse_decimal("1.234,56", field_name="amount")
        raise AssertionError("'1.234,56' must raise FinDataError — not silently parsed")
    except FDE:
        pass  # expected

    # 5. '12,50' must also raise FinDataError (not silently parsed as 1250).
    try:
        parse_decimal("12,50", field_name="amount")
        raise AssertionError("'12,50' must raise FinDataError — not silently parsed")
    except FDE:
        pass  # expected
