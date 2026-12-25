"""Reconcile one bank account and its cash book across a dated close."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from finmath import (
    CURRENCY_CODE_PATTERN, FinDataError, detect_prompt_injection_markers, fmt_report_amount,
    make_check_result, make_citation, parse_date, quantize_money,
)

Scope = tuple[str, str, str]


def _text(row: dict[str, Any], field: str) -> str:
    value = row.get(field)
    return str(value).strip() if value is not None else ""


def _scope(row: dict[str, Any]) -> Scope:
    return _text(row, "entity_id"), _text(row, "bank_account_id"), _text(row, "currency")


def _locator(row: dict[str, Any]) -> dict[str, Any]:
    return make_citation(row)


def _problem(kind: str, detail: str, owner: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": kind, "detail": detail, "owner": owner, "citations": [_locator(row) for row in rows]}


@dataclass(frozen=True)
class Posting:
    entry_id: str
    ref: str
    day: date
    amount: Fraction
    row: dict[str, Any]


@dataclass(frozen=True)
class TimingItem:
    posting: Posting
    review_date: date
    kind: str
    row: dict[str, Any]


def _load_postings(
    rows: list[dict[str, Any]], scope: Scope, source: str, start: date, end: date, side: str,
    date_format: str, problems: list[dict[str, Any]],
) -> list[Posting]:
    groups: dict[str, list[Posting]] = defaultdict(list)
    rejected: set[str] = set()
    for row in rows:
        key = _text(row, "entry_id") or _text(row, "movement_id")
        try:
            if _scope(row) != scope or _text(row, "_source_file") != source:
                raise FinDataError("Wrong company, account, currency or original source.")
            day = parse_date(row.get("date"), fmt=date_format)
            if not start <= day <= end:
                raise FinDataError("Row falls outside the close period.")
            amount = parse_bank_amount(row.get("amount"), scope[2])
            if not key or not amount:
                raise FinDataError("Posting needs a stable record ID and a nonzero amount.")
            groups[key].append(Posting(key, _text(row, "bank_ref"), day, amount, row))
        except (FinDataError, TypeError, ValueError):
            if key:
                rejected.add(key)
            problems.append(_problem(
                "bank_close_input_unusable", f"Check this {side} row's source, date, account, currency and posted amount.",
                "Treasury" if side == "bank" else "Accounting", [row],
            ))
    postings = []
    for key, copies in sorted(groups.items()):
        if key in rejected or len({(p.ref, p.day, p.amount) for p in copies}) != 1:
            problems.append(_problem("bank_close_posting_id_conflict", f"Resolve the conflicting {side} posting ID {key}.",
                                     "Treasury" if side == "bank" else "Accounting", [p.row for p in copies]))
        else:
            postings.append(copies[0])
    return postings


def _load_timing(
    rows: list[dict[str, Any]], scope: Scope, end: date, date_format: str, problems: list[dict[str, Any]],
) -> list[TimingItem]:
    items: list[TimingItem] = []
    for row in rows:
        try:
            key, ref, kind = (_text(row, field) for field in ("entry_id", "bank_ref", "timing_kind"))
            day, review = parse_date(row.get("date"), fmt=date_format), parse_date(row.get("review_date"))
            amount = parse_bank_amount(row.get("amount"), scope[2])
            if (
                _scope(row) != scope or not key or not ref or not _text(row, "support_ref") or day > end or review < day
                or not ((kind == "deposit_in_transit" and amount > 0) or (kind == "outstanding_cheque" and amount < 0))
            ):
                raise FinDataError("Timing item lacks consistent scope, dates, direction or support.")
            items.append(TimingItem(Posting(key, ref, day, amount, row), review, kind, row))
        except (FinDataError, TypeError, ValueError):
            problems.append(_problem("bank_close_timing_unusable", "Get the supported timing schedule with its reference, amount, posting date and review date.",
                                     "Treasury", [row]))
    # Two schedule lines cannot carry the same prior posting or shared bank reference.
    by_ref: dict[str, list[TimingItem]] = defaultdict(list)
    by_id: dict[str, list[TimingItem]] = defaultdict(list)
    for item in items:
        by_ref[item.posting.ref].append(item)
        by_id[item.posting.entry_id].append(item)
    unique_items = []
    for item in items:
        if len(by_ref[item.posting.ref]) != 1 or len(by_id[item.posting.entry_id]) != 1:
            problems.append(_problem("bank_close_timing_conflict", "Resolve duplicate references or IDs in the timing schedule.",
                                     "Treasury", [item.row]))
        else:
            unique_items.append(item)
    return unique_items


def _offer_probable(
    bank: list[tuple[Posting, dict[str, Any]]], book: list[tuple[Posting, dict[str, Any]]], problems: list[dict[str, Any]], currency: str,
) -> list[dict[str, Any]]:
    """Offer entries left over on both sides with the same date and amount as probable matches. They stay open until someone confirms them.

    One question for each pair takes the place of two separate searches.
    """
    sides: dict[tuple[date, Fraction], tuple[list[tuple[Posting, dict[str, Any]]], list[tuple[Posting, dict[str, Any]]]]] = defaultdict(lambda: ([], []))
    for index, items in enumerate((bank, book)):
        for item in items:
            sides[item[0].day, item[0].amount][index].append(item)
    offered = []
    for (day, amount), (banks, books) in sorted(sides.items(), key=lambda entry: entry[0]):
        if not banks or len(banks) != len(books):
            continue
        both = [*banks, *books]
        bank_refs, book_refs = (", ".join(p.ref or p.entry_id for p, _ in items) for items in (banks, books))
        value = fmt_report_amount(quantize_money(amount, currency), currency)
        settled = [problem for _, problem in both]
        at = min(i for i, p in enumerate(problems) if any(p is q for q in settled))
        problems[:] = [p for p in problems if not any(p is q for q in settled)]
        rows = [p.row for p, _ in both]
        problems.insert(at, _problem(
            "bank_close_probable_match",
            f"Bank entry {bank_refs} and cash-book entry {book_refs} have the same date, {day}, and amount, {currency} {value}, but not the same reference. "
            "They are probably the same payment. Confirm it from the voucher and correct the reference.", "Accounting", rows))
        offered.append({"date": day.isoformat(), "amount": value, "currency": currency, "bank_refs": [p.ref for p, _ in banks],
                        "book_refs": [p.ref for p, _ in books], "entries": len(banks), "status": "probable, not confirmed",
                        "citations": [_locator(row) for row in rows]})
    return offered


def _target_next(posting: Posting, side: str) -> tuple[str, str]:
    ref = posting.ref or posting.entry_id
    if side == "bank":
        return "Accounting", f"Find the cash-book voucher for bank entry {ref}. Check its purpose and posting date before making an adjustment."
    return "Treasury", f"Get the bank's clearing confirmation for cash-book entry {ref}, or document why it is still outstanding."


def _check_previous_close(
    receipt: dict[str, Any], scope: Scope, start: date,
    balances: dict[str, Fraction], prior: list[TimingItem],
) -> bool:
    review, outgoing = receipt.get("bank_close_review"), receipt.get("timing_items")
    if not isinstance(review, dict) or not isinstance(outgoing, list):
        return False
    if receipt.get("check") != "bank_close" or review.get("state") not in ("reconciled", "reconciled_with_timing") or _scope(review) != scope:
        return False
    try:
        due = (start - parse_date(review.get("period_through"))).days == 1
        balances_agree = all(
            parse_bank_amount(review.get(f"{side}_closing_amount"), scope[2]) == balances.get(f"{side}_opening")
            for side in ("bank", "book")
        )
        carried = {(item.posting.entry_id, item.posting.ref, item.posting.day, item.posting.amount, item.kind) for item in prior}
        expected = {
            (_text(row, "entry_id"), _text(row, "bank_ref"), parse_date(row.get("date")),
             parse_bank_amount(row.get("amount"), scope[2]), _text(row, "timing_kind"))
            for row in outgoing if isinstance(row, dict)
        }
    except (FinDataError, TypeError, ValueError):
        return False
    return due and balances_agree and len(expected) == len(outgoing) and carried == expected


def _check_vouchers(
    rows: list[dict[str, Any]], book: list[Posting], scope: Scope, date_format: str,
    problems: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_entry: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_voucher: dict[str, list[dict[str, Any]]] = defaultdict(list)
    book_ids = {posting.entry_id for posting in book}
    for row in rows:
        entry_id, voucher_id = _text(row, "book_entry_id"), _text(row, "voucher_id")
        if _scope(row) != scope or not entry_id or not voucher_id:
            problems.append(_problem("bank_close_voucher_unusable",
                                     "Verify this voucher's ID, cash-book entry and account scope.", "Accounting", [row]))
            continue
        by_voucher[voucher_id].append(row)
        if entry_id in book_ids:
            by_entry[entry_id].append(row)
        else:
            problems.append(_problem("bank_close_voucher_unlinked",
                                     f"Find the cash-book posting {entry_id} for voucher {voucher_id} in this period.",
                                     "Accounting", [row]))

    matched = []
    for entry in book:
        candidates = by_entry[entry.entry_id]
        if not candidates:
            problems.append(_problem("bank_close_voucher_missing", f"Get the original voucher for cash-book entry {entry.entry_id}.",
                                     "Accounting", [entry.row]))
            continue
        voucher = candidates[0]
        voucher_id = _text(voucher, "voucher_id")
        if len(candidates) != 1 or len(by_voucher[voucher_id]) != 1:
            problems.append(_problem("bank_close_voucher_ambiguous",
                                     f"Resolve duplicate or reused voucher references for cash-book entry {entry.entry_id}.",
                                     "Accounting", [entry.row, *(candidates if len(candidates) > 1 else by_voucher[voucher_id])]))
            continue
        try:
            agrees = (
                parse_bank_amount(voucher.get("amount"), scope[2]) == entry.amount
                and parse_date(voucher.get("date"), fmt=date_format) == entry.day
            )
        except (FinDataError, TypeError, ValueError):
            agrees = False
        if not agrees:
            problems.append(_problem("bank_close_voucher_disagrees",
                                     f"Verify the posted amount and date on voucher {voucher_id} for cash-book entry {entry.entry_id}.",
                                     "Accounting", [entry.row, voucher]))
            continue
        matched.append({"book_entry_id": entry.entry_id, "voucher_id": voucher_id,
                        "citations": [_locator(entry.row), _locator(voucher)]})
    return matched


def check_bank_close(
    bank_rows: list[dict[str, Any]], book_rows: list[dict[str, Any]], balance_rows: list[dict[str, Any]], *,
    timing_rows: list[dict[str, Any]] | None = None, date_format: str = "%Y-%m-%d",
    source_problems: list[dict[str, Any]] | None = None,
    previous_receipt: dict[str, Any] | None = None,
    voucher_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if len(balance_rows) != 1:
        raise FinDataError("Supply exactly one bank-to-cash-book balance record for this close.")
    control = balance_rows[0]
    scope = _scope(control)
    if not all(scope) or not re.fullmatch(CURRENCY_CODE_PATTERN, scope[2]):
        raise FinDataError("Supply one legal entity, bank account and valid account currency in the balance record.")
    start, end = parse_date(control.get("period_from")), parse_date(control.get("period_through"))
    bank_source, book_source = _text(control, "bank_source_file"), _text(control, "book_source_file")
    if start > end or not bank_source or not book_source or bank_source.casefold() == book_source.casefold():
        raise FinDataError("Supply an ordered close period and distinct original bank and cash-book sources.")
    currency = scope[2]
    def money(value: Fraction) -> str:
        return fmt_report_amount(quantize_money(value, currency), currency)

    problems = list(source_problems or [])
    balances: dict[str, Fraction] = {}
    for field in ("bank_opening", "bank_closing", "book_opening", "book_closing"):
        raw = _text(control, field)
        try:
            balances[field] = parse_bank_amount(raw, currency)
        except (FinDataError, TypeError, ValueError):
            side, stage = field.split("_")
            label = "bank statement" if side == "bank" else "cash book"
            problems.append(_problem(
                "bank_close_balance_evidence_missing", f"Get the {stage} balance from the original {label} for these dates.",
                "Treasury" if side == "bank" else "Accounting", [control],
            ))
    bank = _load_postings(bank_rows, scope, bank_source, start, end, "bank", date_format, problems)
    book = _load_postings(book_rows, scope, book_source, start, end, "cash-book", date_format, problems)
    timing = _load_timing(timing_rows or [], scope, end, date_format, problems)
    for side, postings in (("bank", bank), ("book", book)):
        count = _text(control, f"{side}_posting_count")
        if (count and (not count.isascii() or not count.isdigit() or int(count) != len(postings))) or (not postings and not count):
            problems.append(_problem(
                "bank_close_posting_count_unverified", f"Verify the {side} posting count for this period and get the complete transaction export.",
                "Treasury" if side == "bank" else "Accounting", [control],
            ))
    for side, postings in (("bank", bank), ("book", book)):
        if f"{side}_opening" not in balances or f"{side}_closing" not in balances:
            continue
        calculated = balances[f"{side}_opening"] + sum((item.amount for item in postings), Fraction())
        printed = balances[f"{side}_closing"]
        if calculated != printed:
            label = "bank statement" if side == "bank" else "cash book"
            problems.append(_problem(
                "bank_close_control_total_break",
                f"The {label} rolls to {currency} {money(calculated)}. Its supplied closing balance is {currency} {money(printed)}.",
                "Treasury" if side == "bank" else "Accounting", [control],
            ))

    prior = [item for item in timing if item.posting.day < start]
    carried_forward_verified = previous_receipt is not None and _check_previous_close(previous_receipt, scope, start, balances, prior)
    if previous_receipt is not None and not carried_forward_verified:
        problems.append(_problem(
            "bank_close_continuity_unverified",
            "Compare both opening balances and the brought-forward timing items with the checked close immediately before this period. Correct the export or document the gap.",
            "Treasury", [control],
        ))
    current_ids = {posting.entry_id for posting in book}
    for item in prior:
        if item.posting.entry_id in current_ids:
            problems.append(_problem("bank_close_carried_posting_reused",
                                     f"Check whether brought-forward item {item.posting.ref} was posted twice in the cash book.",
                                     "Accounting", [item.row]))
    opening_timing = sum((item.posting.amount for item in prior), Fraction())
    opening_gap = (
        balances["book_opening"] - balances["bank_opening"] - opening_timing
        if "book_opening" in balances and "bank_opening" in balances else None
    )
    if opening_gap:
        problems.append(_problem(
            "bank_close_opening_unexplained",
            f"Explain {currency} {money(opening_gap)} of the opening cash-book minus bank balance. Get the previous close and its outstanding items.",
            "Treasury", [control, *(item.row for item in prior)],
        ))

    left_over: dict[str, list[tuple[Posting, dict[str, Any]]]] = {"bank": [], "book": []}

    def unmatched(side: str, posting: Posting, problem: dict[str, Any]) -> None:
        problems.append(problem)
        left_over[side].append((posting, problem))

    bank_by_ref: dict[str, list[Posting]] = defaultdict(list)
    book_by_ref: dict[str, list[Posting]] = defaultdict(list)
    for side, postings, index in (("bank", bank, bank_by_ref), ("book", book, book_by_ref)):
        for posting in postings:
            if posting.ref:
                index[posting.ref].append(posting)
            else:
                owner, detail = _target_next(posting, side)
                unmatched(side, posting, _problem("bank_close_reference_missing", detail, owner, [posting.row]))
    prior_by_id = {item.posting.entry_id for item in prior}
    for item in prior:
        book_by_ref[item.posting.ref].append(item.posting)
    schedule = {item.posting.ref: item for item in timing}
    close_items: list[TimingItem] = []
    matches: list[dict[str, Any]] = []
    consumed_timing: set[str] = set()
    for ref in sorted(bank_by_ref.keys() | book_by_ref.keys()):
        banks, books = bank_by_ref[ref], book_by_ref[ref]
        if len(banks) > 1 or len(books) > 1:
            problems.append(_problem("bank_close_ambiguous_reference", f"Get the approved allocation or bank reference correction for {ref}.",
                                     "Accounting", [item.row for item in [*banks, *books]]))
            continue
        if banks and books:
            payment, voucher = banks[0], books[0]
            if payment.amount != voucher.amount:
                problems.append(_problem(
                    "bank_close_amount_disagrees",
                    f"Entry {ref} is {currency} {money(payment.amount)} at the bank and {currency} {money(voucher.amount)} in the cash book. Verify the voucher and bank receipt.",
                    "Accounting", [payment.row, voucher.row],
                ))
                continue
            support = schedule.get(ref)
            if support and (voucher.entry_id, voucher.day, voucher.amount) == (support.posting.entry_id, support.posting.day, support.posting.amount):
                consumed_timing.add(ref)
            matches.append({"bank_ref": ref, "amount": money(payment.amount), "currency": currency,
                            "brought_forward": voucher.entry_id in prior_by_id and voucher.day < start,
                            "citations": [_locator(payment.row), _locator(voucher.row)]})
        elif books:
            posting = books[0]
            support = schedule.get(ref)
            if (
                support and (posting.entry_id, posting.day, posting.amount)
                == (support.posting.entry_id, support.posting.day, support.posting.amount)
            ):
                consumed_timing.add(ref)
                if support.review_date >= end:
                    close_items.append(support)
                else:
                    problems.append(_problem(
                        "bank_close_timing_overdue", f"Check the bank for outstanding item {ref}. Its review date was {support.review_date}.",
                        "Treasury", [posting.row, support.row],
                    ))
            else:
                owner, detail = _target_next(posting, "book")
                unmatched("book", posting, _problem("bank_close_unexplained_book_entry", detail, owner, [posting.row]))
        else:
            owner, detail = _target_next(banks[0], "bank")
            unmatched("bank", banks[0], _problem("bank_close_unexplained_bank_entry", detail, owner, [banks[0].row]))
    probable = _offer_probable(left_over["bank"], left_over["book"], problems, currency)
    for ref, item in schedule.items():
        if ref not in consumed_timing:
            problems.append(_problem("bank_close_timing_not_supported_by_book",
                                     f"Trace timing item {ref} back to the prior reconciliation or original cash-book voucher.",
                                     "Treasury", [item.row]))

    pending = sum((item.posting.amount for item in close_items), Fraction())
    adjusted = balances["bank_closing"] + pending if "bank_closing" in balances else None
    gap = balances["book_closing"] - adjusted if adjusted is not None and "book_closing" in balances else None
    if gap and not problems:
        problems.append(_problem("bank_close_unexplained_balance", "Explain the remaining bank-to-cash-book closing difference.",
                                 "Treasury", [control]))
    voucher_problems: list[dict[str, Any]] = []
    voucher_matches = []
    if voucher_rows is not None:
        voucher_matches = _check_vouchers(voucher_rows, book, scope, date_format, voucher_problems)
        prior_review = (previous_receipt or {}).get("bank_close_review", {})
        prior_vouchers = prior_review.get("voucher_review", {}) if carried_forward_verified else {}
        if prior and (not isinstance(prior_vouchers, dict) or prior_vouchers.get("state") != "verified"):
            voucher_problems.append(_problem(
                "bank_close_prior_vouchers_unverified", "Check the vouchers in the preceding close for brought-forward items.",
                "Accounting", [item.row for item in prior],
            ))
        problems.extend(voucher_problems)
    voucher_source_unverified = any(p["kind"] == "bank_close_voucher_source_unverified" for p in (source_problems or []))
    voucher_state = "not_supplied" if voucher_rows is None else ("open" if voucher_problems or voucher_source_unverified else "verified")
    state = "open" if problems else ("reconciled_with_timing" if close_items else "reconciled")
    timing_out = [{
        "bank_ref": item.posting.ref, "amount": money(item.posting.amount), "currency": currency,
        "entry_id": item.posting.entry_id, "date": item.posting.day.isoformat(),
        "review_date": item.review_date.isoformat(), "timing_kind": item.kind, "owner": "Treasury",
        "citations": [_locator(item.row)],
    } for item in sorted(close_items, key=lambda row: (row.review_date, row.posting.ref))]
    if problems:
        next_action = problems[0]
    elif timing_out:
        first = timing_out[0]
        next_action = {"owner": "Treasury", "detail": f"Check clearance for {first['bank_ref']} by {first['review_date']}.",
                       "citations": first["citations"]}
    else:
        next_action = {"owner": "Accounting", "detail": "Save this checked close with the bank statement and cash-book records.",
                       "citations": [_locator(control)]}
    balance_sources = [{"file": source, "row": locator} for source, field in
                       ((bank_source, "bank_balance_row"), (book_source, "book_balance_row"))
                       if (locator := _text(control, field))]
    amounts = {
        "bank_closing_amount": balances.get("bank_closing"), "book_closing_amount": balances.get("book_closing"),
        "supported_timing_amount": pending, "adjusted_bank_amount": adjusted,
        "opening_unexplained_amount": opening_gap, "closing_unexplained_amount": gap,
    }
    review = {
        "state": state, "entity_id": scope[0], "bank_account_id": scope[1], "currency": currency,
        "period_from": start.isoformat(), "period_through": end.isoformat(),
        **{field: money(amount) if amount is not None else None for field, amount in amounts.items()},
        "matched_postings": len(matches), "probable_matches": sum(item["entries"] for item in probable), "cleared_brought_forward": sum(row["brought_forward"] for row in matches),
        "previous_close_verified": carried_forward_verified,
        "voucher_review": {"state": voucher_state, "cash_book_postings": len(book), "supported_postings": len(voucher_matches),
                           "brought_forward_supported": len(prior) if voucher_state == "verified" else 0},
        "outstanding_timing_items": len(close_items), "unresolved_checks": len(problems),
        "balance_sources": balance_sources or [_locator(control)], "next_action": next_action,
    }
    return make_check_result(
        check_name="bank_close", parameters={"date_format": date_format},
        input_summary={"bank_postings": len(bank), "book_postings": len(book), "matched_postings": len(matches),
                       "outstanding_timing_items": len(close_items), "unresolved_checks": len(problems)},
        findings=[], lookalikes_filtered=[], coverage_limitations=problems,
        untrusted_text_warnings=detect_prompt_injection_markers(bank_rows + book_rows + balance_rows + (timing_rows or []) + (voucher_rows or [])),
        extra={"bank_close_review": review, "matched_entries": matches, "probable_matches": probable, "timing_items": timing_out, "voucher_matches": voucher_matches},
    )
