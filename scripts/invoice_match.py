"""Match invoices to purchase orders and receipts, or a supplier's own statement to the books.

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

With --supplier-statement and --supplier-ledger it compares the supplier's own
statement with the supplier's account in the books, in both directions.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_manager import append_journal_entry  # noqa: E402
from checks.duplicates import compare_document_numbers  # noqa: E402
from finmath import (  # noqa: E402
    FinDataError,
    atomic_write_text,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    load_records,
    make_check_result,
    make_citation,
    normalize_id,
    normalize_name,
    parse_decimal,
    parse_optional_date,
    parse_optional_decimal,
    protect_inputs,
    read_text_auto,
    require_single_currency,
)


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


_REF_FIELDS = ("invoice_no", "invoice_number", "bill_no", "reference", "ref_no", "document_no", "voucher_no", "invoice_id", "payment_id")
_TYPE_FIELDS = ("record_type", "doc_type", "type", "voucher_type")
_NOTE_FIELDS = ("description", "narration", "particulars", "memo")
_OPENING_RE = re.compile(r"\b(?:opening\s+balance|balance\s+(?:b/?f|brought\s+forward)|brought\s+forward)", re.I)
_CLOSING_RE = re.compile(r"\b(?:closing\s+balance|balance\s+(?:c/?f|carried\s+forward|due)|carried\s+forward|total\s+(?:due|outstanding))", re.I)
_CREDIT_RE = re.compile(r"\b(?:credit\s*(?:note|memo)|debit\s*note|purchase\s+returns?|returns?|cn|rebate|refund)\b", re.I)
_PAYMENT_RE = re.compile(r"\b(?:payments?|(?<!goods )receipt|remittance)\b", re.I)
_TIMING_DAYS = 10


def _statement_entries(
    rows: list[dict[str, Any]], *, owed_side: str, date_format: str,
) -> tuple[list[dict[str, Any]], Decimal | None, Decimal | None, list[dict[str, Any]]]:
    """Read bills, credits and payments with one sign: a positive amount is money owed to the supplier."""
    entries: list[dict[str, Any]] = []
    unread: list[dict[str, Any]] = []
    opening = closing = None
    for row in rows:
        type_text, note_text = (" ".join(str(row.get(field) or "") for field in fields).replace("_", " ").strip() for fields in (_TYPE_FIELDS, _NOTE_FIELDS))
        text = f"{type_text} {note_text}"
        debit, credit = first_supplied(row, "debit"), first_supplied(row, "credit")
        sided = debit is not None or credit is not None
        stated = first_supplied(row, "amount")
        if sided:
            amount = parse_optional_decimal(debit, "debit") - parse_optional_decimal(credit, "credit")
            amount = amount if owed_side == "debit" else -amount
        else:
            amount = parse_optional_decimal(stated, "amount")
        reference = str(first_supplied(row, *_REF_FIELDS) or "").strip()
        if (_OPENING_RE.search(text) or _CLOSING_RE.search(text)) and not reference:
            shown = first_supplied(row, "balance") if stated is None and not amount else None
            value = parse_decimal(shown, "balance") if shown is not None else amount
            opening, closing = (value, closing) if _OPENING_RE.search(text) else (opening, value)
            continue
        if stated is None and not sided:
            unread.append(row)
            continue
        if sided:  # The column says whether the row adds to what is owed. The words only tell a credit note from a payment.
            kind = "bill" if amount >= 0 else "credit" if _CREDIT_RE.search(text) else "payment"
        else:
            words = type_text or note_text
            kind = "credit" if _CREDIT_RE.search(words) else "payment" if _PAYMENT_RE.search(words) else "bill" if amount >= 0 else "credit"
            amount = amount if kind == "bill" else -abs(amount)
        entries.append({
            "row": row, "kind": kind, "ref": reference, "norm": normalize_id(reference), "amount": amount,
            "date": parse_optional_date(first_supplied(row, "date", "invoice_date", "document_date"), fmt=date_format),
            "open": first_supplied(row, "unapplied_amount", "open_amount", "outstanding"),
        })
    return entries, opening, closing, unread


def _group_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One group for each document. A bill split over several rows, or entered twice, stays together."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for position, entry in enumerate(entries):
        key = (entry["kind"], entry["norm"] or f"row {position}")
        group = groups.setdefault(key, {"kind": entry["kind"], "ref": entry["ref"], "norm": entry["norm"], "amount": Decimal("0"),
                                        "date": entry["date"], "entries": []})
        group["amount"] += entry["amount"]
        group["entries"].append(entry)
    return list(groups.values())


def _pair_documents(ours: list[dict[str, Any]], theirs: list[dict[str, Any]], tolerance: Decimal) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Pair on the document number, then on the same number in another style, then on amount and date where a number is missing."""
    def days_apart(a: dict[str, Any], b: dict[str, Any]) -> int:
        return abs((a["date"] - b["date"]).days) if a["date"] and b["date"] else _TIMING_DAYS + 1

    def same_number(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return bool(a["norm"]) and a["norm"] == b["norm"]

    def same_number_other_style(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return compare_document_numbers(a["ref"], b["ref"]) == "same"

    def same_amount(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (a["kind"] == "payment" or not a["norm"] or not b["norm"]) and abs(a["amount"] - b["amount"]) <= tolerance and days_apart(a, b) <= _TIMING_DAYS

    pairs = []
    for test in (same_number, same_number_other_style, same_amount):
        for own in list(ours):
            fits = [other for other in theirs if other["kind"] == own["kind"] and test(own, other)]
            if test is same_number_other_style and len(fits) != 1:
                continue
            if fits:
                chosen = min(fits, key=lambda other: days_apart(own, other))
                pairs.append((own, chosen))
                ours.remove(own)
                theirs.remove(chosen)
    return pairs


def match_supplier_statement(
    statement_rows: list[dict[str, Any]], book_rows: list[dict[str, Any]], *, supplier: str = "",
    statement_balance: Decimal | None = None, book_balance: Decimal | None = None, tolerance: Decimal = Decimal("0.01"),
    default_currency: str | None = None, date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Compare a supplier's own statement with that supplier's account in the books, both ways."""
    coverage: list[dict[str, Any]] = []

    def one_supplier(rows: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
        names = {normalize_name(row.get("vendor_name")) for row in rows} - {""}
        if len(names) <= 1:
            return rows
        if not supplier:
            raise FinDataError(f"The {source} holds {len(names)} suppliers. Name one with --supplier.")
        chosen = [row for row in rows if normalize_name(row.get("vendor_name")) == normalize_name(supplier)]
        if not chosen:
            raise FinDataError(f"No row in the {source} names the supplier '{supplier}'.")
        return chosen

    statement_rows, book_rows = one_supplier(statement_rows, "statement"), one_supplier(book_rows, "books")
    if not statement_rows or not book_rows:
        raise FinDataError("Supply rows for both the supplier's statement and the supplier's account in the books.")
    currency = require_single_currency(statement_rows + book_rows, default_currency)

    def money(value: Decimal) -> str:
        return fmt_report_amount(value, currency)

    sides: list[dict[str, Any]] = []
    for label, rows, owed_side, given in (("statement", statement_rows, "debit", statement_balance), ("books", book_rows, "credit", book_balance)):
        entries, opening, closing, unread = _statement_entries(rows, owed_side=owed_side, date_format=date_format)
        if not entries:
            raise FinDataError(f"No amounts were found in the {label}. Map amount, or debit and credit, with map_table.py first.")
        if not any(entry["norm"] for entry in entries):
            coverage.append({"kind": "document_numbers_missing", "detail": f"The {label} rows have no bill number column. Map it to invoice_no. Rows were paired by amount and date only."})
        if unread:
            coverage.append({"kind": "statement_rows_without_amount", "count": len(unread), "detail": f"{len(unread)} row(s) in the {label} have no amount and were not compared.",
                             "citations": [make_citation(row) for row in unread[:5]]})
        movement = sum((entry["amount"] for entry in entries), Decimal("0"))
        balance = given if given is not None else closing if closing is not None else (opening or Decimal("0")) + movement
        basis = "supplied" if given is not None else "printed closing balance" if closing is not None else (
            "opening balance plus the rows" if opening is not None else "total of the rows, with no opening balance")
        sides.append({"entries": entries, "opening": opening, "balance": balance, "basis": basis,
                      "last": max((entry["date"] for entry in entries if entry["date"]), default=None)})
    theirs, ours = sides
    statement_groups, book_groups = _group_entries(theirs["entries"]), _group_entries(ours["entries"])
    pairs = _pair_documents(statement_groups, book_groups, tolerance)

    findings: list[dict[str, Any]] = []

    def cite(group: dict[str, Any], note: str) -> list[dict[str, Any]]:
        return [make_citation(entry["row"], note) for entry in group["entries"]]

    def add(kind: str, amount: Decimal, text: str, check: str, why: str, citations: list[dict[str, Any]], **extra: Any) -> None:
        findings.append({"id": f"SUP-{len(findings) + 1:03d}", "kind": kind, "status": "unexplained_anomaly", "currency": currency,
                         "excess_amount": money(abs(amount)), "calculation": f"{text} {check}", "alternative_explanations": [why], "citations": citations, **extra})

    names = {"bill": "Bill", "credit": "Credit note", "payment": "Payment"}
    for group, own, other_last in ([(g, False, ours["last"]) for g in statement_groups] + [(g, True, theirs["last"]) for g in book_groups]):
        label = f"{names[group['kind']]} {group['ref'] or 'without a number'} for {money(abs(group['amount']))}"
        on: date | None = group["date"]
        label += f" dated {on.isoformat()}" if on else ""
        late = bool(on and other_last and (other_last - on).days < _TIMING_DAYS)
        timing = "It is near the end of the other record, so it may be there next time." if late else "It may have been entered under another supplier, number or period."
        if not own and group["kind"] == "credit":
            add("credit_not_used", group["amount"], f"{label} is on the supplier's statement and not in the books.",
                "Get the credit note and take it off the next payment.", timing, cite(group, "supplier's statement"), document=group["ref"], likely_timing=late)
        elif own:
            add("only_in_books", group["amount"], f"{label} is in the books and not on the supplier's statement.",
                "Ask the supplier whether they have it, and compare the original paper.", timing, cite(group, "books"), document=group["ref"], likely_timing=late)
        else:
            add("only_on_statement", group["amount"], f"{label} is on the supplier's statement and not in the books.",
                "Get the original and the delivery or bank record before entering it.", timing, cite(group, "supplier's statement"), document=group["ref"], likely_timing=late)
    for stated, booked in pairs:
        rows = cite(stated, "supplier's statement") + cite(booked, "books")
        difference = booked["amount"] - stated["amount"]
        if abs(difference) > tolerance:
            repeated = " It has more than one row in the books." if len(booked["entries"]) > len(stated["entries"]) else ""
            add("different_amount", difference,
                f"{names[stated['kind']]} {stated['ref'] or booked['ref']} is {money(abs(stated['amount']))} on the statement and {money(abs(booked['amount']))} in the books, "
                f"a difference of {money(abs(difference))}.{repeated}", "Compare both with the original document.",
                "Tax held back, a discount, freight or rounding entered on one side only.", rows, document=stated["ref"] or booked["ref"])
        still_open = sum((abs(parse_optional_decimal(entry["open"], "open_amount")) for entry in stated["entries"]), Decimal("0"))
        if stated["kind"] == "credit" and still_open > tolerance:
            add("credit_not_used", still_open, f"Credit note {stated['ref']} still has {money(still_open)} open on the supplier's statement.",
                "Take it off the next payment or ask for a refund.", "It may already be set against a payment that the supplier has not matched yet.", rows, document=stated["ref"])

    gap: Decimal = ours["balance"] - theirs["balance"]
    explained: Decimal = sum((group["amount"] for group in book_groups), Decimal("0"))
    explained -= sum((group["amount"] for group in statement_groups), Decimal("0"))
    explained += sum((booked["amount"] - stated["amount"] for stated, booked in pairs), Decimal("0"))
    unexplained = gap - explained
    summary = {
        "statement_balance": money(theirs["balance"]), "statement_balance_basis": theirs["basis"],
        "books_balance": money(ours["balance"]), "books_balance_basis": ours["basis"],
        "difference": money(gap), "explained_by_items_listed": money(explained), "not_explained": money(unexplained),
    }
    if abs(gap) > tolerance:
        more = "more" if gap > 0 else "less"
        rest = f"The items listed explain {money(explained)}. {money(unexplained)} is left, which is usually an opening balance or an earlier period." if abs(unexplained) > tolerance \
            else "The items listed explain all of it."
        add("balance_difference", gap, f"The books say {money(ours['balance'])} is owed and the supplier says {money(theirs['balance'])}, so the books show {money(abs(gap))} {more}. {rest}",
            "Settle the items listed first, then compare opening balances.", "Bills or payments on the way at the closing date.", [], **{"balances": summary})
    if ours["last"] is None or theirs["last"] is None:
        coverage.append({"kind": "statement_dates_missing", "detail": "One of the records has no usable dates, so items on the way could not be told apart from missing ones."})
    return make_check_result(
        check_name="supplier_statement",
        parameters={"supplier": supplier or None, "tolerance": str(tolerance), "default_currency": currency, "date_format": date_format},
        input_summary={"statement_rows": len(statement_rows), "book_rows": len(book_rows), "matched_documents": len(pairs), **summary},
        findings=findings, lookalikes_filtered=[], coverage_limitations=coverage,
        untrusted_text_warnings=detect_prompt_injection_markers(statement_rows + book_rows),
    )


def _run_supplier_statement(args: argparse.Namespace) -> tuple[dict[str, Any], list[str]]:
    paths = [Path(args.supplier_statement).expanduser(), Path(args.supplier_ledger).expanduser()]
    if paths[0].resolve() == paths[1].resolve():
        raise FinDataError("Supply the supplier's own statement and your books as two separate files.")
    result = match_supplier_statement(
        load_records(paths[0]), load_records(paths[1]), supplier=args.supplier,
        statement_balance=parse_decimal(args.statement_balance, "statement balance") if args.statement_balance else None,
        book_balance=parse_decimal(args.books_balance, "books balance") if args.books_balance else None,
        tolerance=parse_decimal(args.balance_tolerance, "tolerance"), default_currency=args.default_currency or None, date_format=args.date_format,
    )
    return result, [str(path) for path in paths]


def _finish(args: argparse.Namespace, result: dict[str, Any], inputs: list[str], counts: dict[str, int], summary: str) -> int:
    if args.out:
        out_path = Path(args.out).expanduser()
        protect_inputs(out_path, inputs)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out_path, json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        result["out_file"] = str(out_path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {"action": "analyze", "tool": "invoice_match.py",
             "inputs": {"input_paths": inputs},
             "outputs": {"out_file": args.out or "stdout", "counts": counts},
             "summary": summary},
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--invoices", default="", help="pdf-batch --mode invoices JSONL/JSON output. Use with --po-lines.")
    p.add_argument("--po-lines", default="", help="Purchase order lines CSV")
    p.add_argument("--receipts", default="", help="Receipts CSV (with --receipt-lines enables qty checks)")
    p.add_argument("--receipt-lines", default="", help="Receipt lines CSV")
    p.add_argument("--price-tolerance-pct", default="0")
    p.add_argument("--qty-tolerance", default="0")
    p.add_argument("--out", default="")
    p.add_argument("--case-dir", default="")
    p.add_argument("--supplier-statement", default="", help="The supplier's own statement as mapped CSV or JSON. Use with --supplier-ledger.")
    p.add_argument("--supplier-ledger", default="", help="The supplier's account in the books as mapped CSV or JSON.")
    p.add_argument("--supplier", default="", help="Supplier name when a file holds several suppliers.")
    p.add_argument("--statement-balance", default="", help="Closing balance the supplier says is owed.")
    p.add_argument("--books-balance", default="", help="Closing balance the books say is owed.")
    p.add_argument("--balance-tolerance", default="0.01", help="Largest rounding difference to ignore in the supplier statement comparison.")
    p.add_argument("--default-currency", default="")
    p.add_argument("--date-format", default="%Y-%m-%d", help="Date format in the supplier statement and ledger (default %%Y-%%m-%%d).")
    args = p.parse_args(argv)

    if args.supplier_statement or args.supplier_ledger:
        if not (args.supplier_statement and args.supplier_ledger) or args.invoices or args.po_lines:
            p.error("Use --supplier-statement and --supplier-ledger together, without --invoices or --po-lines.")
        statement_result, inputs = _run_supplier_statement(args)
        return _finish(args, statement_result, inputs, {"findings": len(statement_result["findings"])},
                       f"Compared a supplier statement with the books: {len(statement_result['findings'])} difference(s).")
    if not args.invoices or not args.po_lines:
        p.error("Supply --invoices with --po-lines, or --supplier-statement with --supplier-ledger.")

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
    return _finish(args, result, [str(inv_path), str(args.po_lines)], result["counts"], f"Matched {len(records)} normalized invoices: {result['counts']}.")


if __name__ == "__main__":
    raise SystemExit(main())
