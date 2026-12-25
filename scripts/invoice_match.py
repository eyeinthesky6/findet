"""Native three-way invoice matching: normalized invoices vs PO lines and receipts.

Consumes `extract_optional.py pdf-batch --mode invoices` JSONL output and
register CSVs (purchase orders lines, receipts, receipt lines). This is the
matching agents previously hand-rolled per run; keeping it here preserves
provenance (source files + SHA-256 from the batch records), deterministic
Decimal comparisons, and journaled outputs for review grounding.

Statuses per invoice: matched | on_hold (price/quantity exceptions) |
no_po (no line matched a PO line) | partial (some lines matched).
Receipt quantities only count posted, non-reversed receipts when a
status/reversed_on column is present. Billed quantities add up across the
invoices in the batch, in file order, so one delivery cannot support two bills.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_manager import append_journal_entry  # noqa: E402
from finmath import FinDataError, atomic_write_text, read_text_auto  # noqa: E402


def _dec(value: Any) -> Decimal | None:
    """Return a finite Decimal, or None if absent, unreadable, or non-finite."""
    if value is None:
        return None
    text = str(value).replace(",", "").replace("$", "").strip()
    if not text:
        return None
    try:
        d = Decimal(text)
        return d if d.is_finite() else None
    except InvalidOperation:
        return None


def _is_unreadable(value: Any) -> bool:
    """Return True if value is present but does not parse as a finite Decimal.

    Use this to flag non-finite or corrupt prices/quantities in line results
    so reviewers see them rather than having them silently treated as absent.
    """
    supplied = value is not None and bool(str(value).replace(",", "").replace("$", "").strip())
    return supplied and _dec(value) is None


def _pick(row: dict[str, Any], *names: str) -> Any:
    lower = {str(k).lower(): v for k, v in row.items()}
    for name in names:
        if name in lower and str(lower[name]).strip() != "":
            return lower[name]
    return None


def _read_csv(path: Path) -> list[dict[str, Any]]:
    text = read_text_auto(path)[0]
    return [dict(r) for r in csv.DictReader(text.splitlines())]


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) > 2}


def match_invoices(
    invoice_records: list[dict[str, Any]],
    po_lines: list[dict[str, Any]],
    receipts: list[dict[str, Any]] | None = None,
    receipt_lines: list[dict[str, Any]] | None = None,
    *,
    price_tolerance_pct: Decimal = Decimal("0"),
    qty_tolerance: Decimal = Decimal("0"),
) -> dict[str, Any]:
    received_by_po_line: dict[tuple[str, str], Decimal] = {}
    if receipts is not None and receipt_lines is not None:
        receipt_po = {
            str(_pick(r, "id", "receipt_id")): str(_pick(r, "po_id", "po") or "")
            for r in receipts
            if str(_pick(r, "status") or "posted").lower() not in {"reversed", "void", "cancelled"}
            and not str(_pick(r, "reversed_on") or "").strip()
        }
        for rl in receipt_lines:
            rid = str(_pick(rl, "receipt_id", "receipt") or "")
            po_id = receipt_po.get(rid)
            line_no = str(_pick(rl, "po_line", "line") or "")
            qty = _dec(_pick(rl, "qty_received", "received_qty", "quantity_received"))
            if po_id and line_no and qty is not None:
                key = (po_id, line_no)
                received_by_po_line[key] = received_by_po_line.get(key, Decimal("0")) + qty

    po_index: list[dict[str, Any]] = []
    ordered: dict[tuple[str, str], list[Decimal | None]] = {}
    for row in po_lines:
        entry_po: dict[str, Any] = {
            "po_id": str(_pick(row, "po_id", "po", "order_id") or ""),
            "line": str(_pick(row, "line", "line_no") or ""),
            "description": str(_pick(row, "description", "item", "sku") or ""),
            "qty": _dec(_pick(row, "qty", "quantity", "ordered_qty")),
            "unit_price": _dec(_pick(row, "unit_price", "price", "rate")),
        }
        # Lines without a number stay separate, so their quantities are never mixed.
        entry_po["key"] = (entry_po["po_id"], entry_po["line"] or f"row {len(po_index) + 1}")
        ordered.setdefault(entry_po["key"], []).append(entry_po["qty"])
        po_index.append(entry_po)
    billed: dict[tuple[str, str], Decimal] = {}
    billed_by: dict[tuple[str, str], list[str]] = {}

    results: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for rec in invoice_records:
        inv = rec.get("invoice") or {}
        po_ref = str(inv.get("purchase_order") or "")
        line_results: list[dict[str, Any]] = []
        any_matched = False
        any_exception = False
        for line in inv.get("lines") or []:
            desc = str(line.get("description") or "")
            raw_price = line.get("unit_price")
            raw_qty = line.get("quantity")
            inv_price = _dec(raw_price)
            inv_qty = _dec(raw_qty)
            # Non-finite or corrupt prices/quantities must be visible, not silently absent.
            price_unreadable = _is_unreadable(raw_price)
            qty_unreadable = _is_unreadable(raw_qty)
            candidates = [p for p in po_index if not po_ref or p["po_id"] == po_ref]
            desc_tokens = _tokens(desc)
            scored = []
            for cand in candidates:
                overlap = len(desc_tokens & _tokens(cand["description"]))
                price_close = (
                    inv_price is not None and cand["unit_price"] is not None
                    and abs(inv_price - cand["unit_price"])
                    <= abs(cand["unit_price"]) * price_tolerance_pct / Decimal("100")
                )
                # Between equally good lines, take the same wording, then one with quantity left to bill.
                left = (cand["qty"] or Decimal("0")) + qty_tolerance - billed.get(cand["key"], Decimal("0"))
                same_text = desc.strip().lower() == cand["description"].strip().lower()
                scored.append((overlap, price_close, cand, same_text, inv_qty is not None and inv_qty <= left))
            scored.sort(key=lambda t: (t[0], t[1], t[3], t[4]), reverse=True)
            best = scored[0] if scored and (scored[0][0] > 0 or scored[0][1]) else None
            if best is None:
                entry: dict[str, Any] = {
                    "description": desc, "status": "no_po_match",
                    "invoice_qty": str(inv_qty) if inv_qty is not None else None,
                    "invoice_unit_price": str(inv_price) if inv_price is not None else None,
                }
                if price_unreadable:
                    entry["unreadable_price"] = str(raw_price)
                if qty_unreadable:
                    entry["unreadable_qty"] = str(raw_qty)
                line_results.append(entry)
                continue
            any_matched = True
            cand = best[2]
            reasons: list[str] = []
            if price_unreadable:
                reasons.append("unreadable_price")
            elif (inv_price is not None and cand["unit_price"] is not None
                    and abs(inv_price - cand["unit_price"])
                    > abs(cand["unit_price"]) * price_tolerance_pct / Decimal("100")):
                reasons.append("price_diff")
            if qty_unreadable:
                reasons.append("unreadable_qty")
            earlier_qty = billed.get(cand["key"], Decimal("0"))
            earlier_invoices = list(billed_by.get(cand["key"], []))
            if inv_qty is not None:
                total_billed = earlier_qty + inv_qty
                received = received_by_po_line.get((cand["po_id"], cand["line"]))
                if received is not None and inv_qty > 0 and total_billed > received + qty_tolerance:
                    reasons.append("qty_over_received")
                order_parts = [qty for qty in ordered[cand["key"]] if qty is not None]
                if (len(order_parts) == len(ordered[cand["key"]]) and inv_qty > 0
                        and total_billed > sum(order_parts, Decimal("0")) + qty_tolerance):
                    reasons.append("qty_over_ordered")
                billed[cand["key"]] = total_billed
                billed_by.setdefault(cand["key"], []).append(
                    str(inv.get("invoice_number") or rec.get("source_file") or "unnumbered invoice"))
            status = "matched" if not reasons else "exception"
            any_exception = any_exception or bool(reasons)
            matched_entry: dict[str, Any] = {
                "description": desc, "status": status, "reasons": reasons,
                "po_id": cand["po_id"], "po_line": cand["line"],
                "po_unit_price": str(cand["unit_price"]) if cand["unit_price"] is not None else None,
                "received_qty": str(received_by_po_line.get((cand["po_id"], cand["line"])))
                    if received_by_po_line.get((cand["po_id"], cand["line"])) is not None else None,
                "invoice_qty": str(inv_qty) if inv_qty is not None else None,
                "invoice_unit_price": str(inv_price) if inv_price is not None else None,
            }
            if earlier_invoices:
                matched_entry["earlier_billed_qty"] = str(earlier_qty)
                matched_entry["earlier_invoices"] = list(dict.fromkeys(earlier_invoices))
            if price_unreadable:
                matched_entry["unreadable_price"] = str(raw_price)
            if qty_unreadable:
                matched_entry["unreadable_qty"] = str(raw_qty)
            line_results.append(matched_entry)
        if not line_results:
            status = "no_lines"
        elif not any_matched:
            status = "no_po"
        elif any_exception:
            status = "on_hold"
        elif any(lr["status"] == "no_po_match" for lr in line_results):
            status = "partial"
        else:
            status = "matched"
        counts[status] = counts.get(status, 0) + 1
        results.append({
            "source_file": rec.get("source_file"),
            "input_sha256": rec.get("input_sha256"),
            "invoice_number": inv.get("invoice_number"),
            "purchase_order": po_ref or None,
            "status": status,
            "lines": line_results,
        })
    return {"counts": counts, "invoices": results,
            "coverage": "Verify exceptions against the original PDFs and registers before relying on any match."}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--invoices", required=True, help="pdf-batch --mode invoices JSONL/JSON output")
    p.add_argument("--po-lines", required=True, help="Purchase order lines CSV")
    p.add_argument("--receipts", default="", help="Receipts CSV (with --receipt-lines enables qty checks)")
    p.add_argument("--receipt-lines", default="", help="Receipt lines CSV")
    p.add_argument("--price-tolerance-pct", default="0")
    p.add_argument("--qty-tolerance", default="0")
    p.add_argument("--out", default="")
    p.add_argument("--case-dir", default="")
    args = p.parse_args(argv)

    inv_path = Path(args.invoices).expanduser()
    if not inv_path.is_file():
        raise FinDataError(f"Invoice batch file not found: {inv_path}")
    raw = read_text_auto(inv_path)[0]
    records: list[dict[str, Any]] = []
    stripped = raw.strip()
    try:
        doc = json.loads(stripped)
        records = doc.get("documents") or [doc]
    except ValueError:
        records = [json.loads(line) for line in stripped.splitlines() if line.strip()]
    records = [r for r in records if isinstance(r, dict) and r.get("invoice")]

    receipts = _read_csv(Path(args.receipts).expanduser()) if args.receipts else None
    receipt_lines = _read_csv(Path(args.receipt_lines).expanduser()) if args.receipt_lines else None
    result = match_invoices(
        records, _read_csv(Path(args.po_lines).expanduser()), receipts, receipt_lines,
        price_tolerance_pct=Decimal(args.price_tolerance_pct),
        qty_tolerance=Decimal(args.qty_tolerance),
    )
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out_path, payload)
        result["out_file"] = str(out_path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {"action": "analyze", "tool": "invoice_match.py",
             "inputs": {"input_paths": [str(inv_path), str(args.po_lines)]},
             "outputs": {"out_file": args.out or "stdout", "counts": result["counts"]},
             "summary": f"Matched {len(records)} normalized invoices: {result['counts']}."},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
