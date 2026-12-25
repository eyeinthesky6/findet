"""Review bank returns, recurring debits and transfers using scoped posted records."""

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
    make_check_result, make_citation, parse_date, quantize_money, resolve_currency,
)

Scope = tuple[str, str, str]
RETURN_KINDS = {"refund", "failed_transfer"}


def _text(row: dict[str, Any], field: str) -> str:
    return str(row.get(field) or "").strip()


def _scope(row: dict[str, Any], default_currency: str | None) -> Scope:
    entity, account = _text(row, "entity_id"), _text(row, "bank_account_id")
    currency = resolve_currency(row, default_currency)
    if not entity or not account or not re.fullmatch(CURRENCY_CODE_PATTERN, currency):
        raise FinDataError("Use a legal entity, bank account ID and valid account currency.")
    return entity, account, currency


def _money(value: Fraction, currency: str) -> str:
    return fmt_report_amount(quantize_money(value, currency), currency)


def _gap(kind: str, detail: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": kind, "detail": detail, "citations": [make_citation(row) for row in rows]}


@dataclass(frozen=True)
class Movement:
    scope: Scope
    movement_id: str
    posted: date
    cash: Fraction
    row: dict[str, Any]

    def field(self, name: str) -> str:
        return _text(self.row, name)


def _load_movements(
    rows: list[dict[str, Any]], as_of: date, date_format: str, positive_means: str, default_currency: str | None,
) -> tuple[dict[tuple[Scope, str], Movement], set[Scope], list[dict[str, Any]]]:
    groups: dict[tuple[Scope, str], list[Movement]] = defaultdict(list)
    invalid_ids: set[tuple[Scope, str]] = set()
    blocked: set[Scope] = set()
    gaps: list[dict[str, Any]] = []
    unknown_scope = False
    for row in rows:
        status = _text(row, "posting_status").casefold()
        if status in {"pending", "authorized", "authorised"}:
            continue
        try:
            posted = parse_date(row.get("date"), fmt=date_format)
            if posted > as_of:
                continue
        except (FinDataError, TypeError, ValueError):
            posted = None
        try:
            scope = _scope(row, default_currency)
        except (FinDataError, TypeError, ValueError):
            unknown_scope = True
            gaps.append(_gap("bank_pattern_scope_missing", "Identify the account, company and currency for the bank row.", [row]))
            continue
        movement_id = _text(row, "movement_id")
        try:
            if not movement_id or posted is None or status not in {"", "posted", "settled", "booked"}:
                raise FinDataError("Bank movement needs a stable ID, date and posted status.")
            amount = parse_bank_amount(row.get("amount"), scope[2])
        except (FinDataError, TypeError, ValueError):
            blocked.add(scope)
            if movement_id:
                invalid_ids.add((scope, movement_id))
            gaps.append(_gap("bank_pattern_movement_unusable", "Get the posted amount, date and stable bank movement ID for this row.", [row]))
            continue
        groups[(scope, movement_id)].append(Movement(scope, movement_id, posted, amount if positive_means == "inflow" else -amount, row))
    fields = ("transfer_ref", "counterparty_account_id", "return_ref", "reverses_movement_id", "return_kind",
              "return_id", "return_due_date", "return_amount", "recurring_key", "payee", "movement_kind", "fee_code", "fee_basis", "bill_ref")
    movements = {}
    for key, copies in sorted(groups.items()):
        signatures = {(entry.posted, entry.cash, tuple(entry.field(field) for field in fields)) for entry in copies}
        if key in invalid_ids or len(signatures) != 1:
            blocked.add(key[0])
            gaps.append(_gap("bank_pattern_movement_conflict", "Get the original bank entry for this conflicting movement ID.", [entry.row for entry in copies]))
            continue
        movements[key] = copies[0]
    if unknown_scope:
        blocked.update(entry.scope for entry in movements.values())
    return movements, blocked, gaps


def _review_returns(
    movements: dict[tuple[Scope, str], Movement], expectations: list[dict[str, Any]], coverage: list[dict[str, Any]],
    blocked: set[Scope], as_of: date, default_currency: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], set[tuple[Scope, str]]]:
    periods: dict[Scope, list[tuple[date, date, str, dict[str, Any]]]] = defaultdict(list)
    gaps: list[dict[str, Any]] = []
    for row in coverage:
        try:
            scope = _scope(row, default_currency)
            start, end = parse_date(row.get("coverage_from")), parse_date(row.get("coverage_through"))
            statement = _text(row, "statement_file")
            if start > end or not statement:
                raise FinDataError("Coverage requires one original statement and an ordered date range.")
            periods[scope].append((start, end, statement, row))
        except (FinDataError, TypeError, ValueError):
            gaps.append(_gap("bank_return_coverage_invalid", "Verify the account and dates on the posted bank coverage record.", [row]))

    claims: dict[tuple[Scope, str], list[tuple[str, date, Fraction, str, dict[str, Any]]]] = defaultdict(list)
    activity: dict[tuple[Scope, str], list[Movement]] = defaultdict(list)
    origins: set[tuple[Scope, str]] = set()
    for movement in movements.values():
        if movement.cash < 0 and movement.field("return_kind"):
            expectations.append({
                **movement.row, "currency": movement.scope[2], "original_movement_id": movement.movement_id,
                "return_id": movement.field("return_id") or movement.movement_id,
                "return_amount": movement.field("return_amount") or (
                    _money(-movement.cash, movement.scope[2]) if movement.field("return_kind") == "failed_transfer" else ""
                ),
            })
    for row in expectations:
        try:
            scope = _scope({**row, "amount": row.get("return_amount")}, default_currency)
            ref, origin, kind = (_text(row, field) for field in ("return_id", "original_movement_id", "return_kind"))
            if origin:
                origins.add((scope, origin))
            expected = parse_bank_amount(row.get("return_amount"), scope[2])
            due = parse_date(row.get("return_due_date"))
            if not ref or not origin or kind not in RETURN_KINDS or expected <= 0:
                raise FinDataError("Return case lacks a confirmed amount, reference or type.")
            claims[(scope, ref)].append((origin, due, expected, kind, row))
        except (FinDataError, TypeError, ValueError):
            gaps.append(_gap("bank_return_expectation_incomplete", "Get the confirmed refund or failure notice, original debit ID, expected amount and due date.", [row]))

    reserved: dict[tuple[Scope, str], Fraction] = defaultdict(Fraction)
    refs_by_debit: dict[tuple[Scope, str], list[str]] = defaultdict(list)
    for (scope, ref), candidates in claims.items():
        if len({candidate[:4] for candidate in candidates}) == 1:
            origin, _, expected, _, _ = candidates[0]
            reserved[(scope, origin)] += expected
            refs_by_debit[(scope, origin)].append(ref)
        else:
            blocked.add(scope)
    credits: dict[tuple[Scope, str], str] = {}
    for item in movements.values():
        if item.cash <= 0:
            continue
        ref = item.field("return_ref")
        alternatives = refs_by_debit.get((item.scope, item.field("reverses_movement_id")), [])
        if not ref and len(alternatives) == 1:
            ref = alternatives[0]
        if ref:
            credits[(item.scope, item.movement_id)] = ref
        elif alternatives or item.field("movement_kind").casefold() in {"refund", "reversal", "transfer_reversal"}:
            blocked.add(item.scope)
            gaps.append(_gap("bank_return_credit_unallocated", "Get the original reference for this refund or reversal credit.", [item.row]))
    for item in movements.values():
        explicit = item.field("return_ref")
        linked = credits.get((item.scope, item.movement_id if item.cash > 0 else item.field("reverses_movement_id")), "")
        if explicit and linked and explicit != linked:
            blocked.add(item.scope)
            gaps.append(_gap("bank_return_credit_conflict", "Confirm which refund this reversal reference belongs to.", [item.row]))
        if ref := explicit or linked:
            activity[(item.scope, ref)].append(item)
    days_by_scope: dict[Scope, dict[str, set[date]]] = defaultdict(lambda: defaultdict(set))
    for item in movements.values():
        file = str(make_citation(item.row)["file"])
        days_by_scope[item.scope][file].add(item.posted)
    latest_uncovered: dict[Scope, date] = {}
    for scope, files in days_by_scope.items():
        by_file: dict[str, list[tuple[date, date]]] = defaultdict(list)
        for start, end, file, _ in periods[scope]:
            by_file[file].append((start, end))
        for file, days in files.items():
            uncovered_days = (day for day in days if not any(start <= day <= end for start, end in by_file[file]))
            if latest := max(uncovered_days, default=None):
                latest_uncovered[scope] = max(latest, latest_uncovered.get(scope, latest))
    results, findings = [], []
    for (scope, ref), candidates in sorted(claims.items()):
        origin, due, expected, kind, row = candidates[0]
        debit = movements.get((scope, origin))
        basis = [candidate[4] for candidate in candidates]
        if debit:
            basis.append(debit.row)
        if (
            len({candidate[:4] for candidate in candidates}) != 1
            or debit is None or debit.cash >= 0 or due < debit.posted or reserved[(scope, origin)] > -debit.cash
        ):
            gaps.append(_gap("bank_return_debit_unverified", "Resolve the original posted debit, conflicting return claims or overlapping allocations.", basis))
            continue
        related = activity[(scope, ref)]
        basis.extend(item.row for item in related)
        if (returned := _net_return(related, debit)) is None or returned > expected:
            gaps.append(_gap("bank_return_credit_conflict", "Get the bank's credit and reversal breakdown for this return reference.", basis))
            continue
        scope_proof = []
        uncovered = latest_uncovered.get(scope)
        if scope not in blocked and (uncovered is None or uncovered < debit.posted):
            scope_proof = _covering_statements(periods[scope], days_by_scope[scope], debit.posted, as_of)
        complete = bool(scope_proof)
        basis.extend(scope_proof)
        remaining = expected - returned
        state = "awaiting_evidence"
        if complete:
            state = "returned" if not remaining else ("overdue" if as_of > due else "not_due")
        currency = scope[2]
        action = {
            "returned": "Close the return review using the posted credit records.",
            "not_due": f"Check this reference again after the recorded due date of {due.isoformat()}.",
            "overdue": "Raise the original reference with the bank or refund owner and request the missing credit.",
            "awaiting_evidence": "Get complete, usable posted bank records and credit references through the review date.",
        }[state]
        citations = [make_citation(item) for item in basis]
        result = {
            "entity_id": scope[0], "bank_account_id": scope[1], "currency": currency, "return_id": ref, "return_kind": kind,
            "original_movement_id": origin,
            "due_date": due.isoformat(), "state": state, "expected_amount": _money(expected, currency),
            "recorded_return_amount": _money(returned, currency),
            "outstanding_amount": _money(remaining, currency) if complete else None,
            "next_action": action, "citations": citations,
        }
        results.append(result)
        if state == "awaiting_evidence":
            gaps.append(_gap("bank_return_coverage_missing", f"{action} Return {ref}.", basis))
        if state == "overdue":
            findings.append({
                "kind": "bank_return_overdue", "status": "verified_discrepancy", "severity": "high",
                "currency": currency, "excess_amount": result["outstanding_amount"], "id": ref, "due_date": result["due_date"],
                "calculation": f"Return {ref} on debit {origin} was due {result['due_date']}. "
                               f"{currency} {result['outstanding_amount']} has no posted return within the verified statement scope.",
                "innocent_alternatives": ["The bank may have rerouted the return with a different reference or processed it after the review date."],
                "missing_evidence": [action], "citations": citations,
            })
    return results, findings, gaps, origins


def _covering_statements(
    periods: list[tuple[date, date, str, dict[str, Any]]], files: dict[str, set[date]], origin: date, as_of: date,
) -> list[dict[str, Any]]:
    proofs = []
    next_day = origin.toordinal()
    for start, end, source, proof in sorted(periods, key=lambda row: (row[0], row[1], row[2])):
        if start.toordinal() <= next_day <= end.toordinal() and any(start <= day <= end for day in files.get(source, ())):
            proofs.append(proof)
            next_day = end.toordinal() + 1
            if next_day > as_of.toordinal():
                return proofs
    return []


def _net_return(related: list[Movement], debit: Movement) -> Fraction | None:
    credits = {item.movement_id: item for item in related if item.cash > 0}
    reversals: dict[str, Fraction] = defaultdict(Fraction)
    for item in related:
        ref = item.field("reverses_movement_id")
        if item.posted < debit.posted or (item.cash > 0 and ref and ref != debit.movement_id):
            return None
        if item.cash <= 0:
            if not (original := credits.get(ref)) or original.posted > item.posted or not item.cash:
                return None
            reversals[ref] -= item.cash
            if reversals[ref] > original.cash:
                return None
    return sum((item.cash for item in related), Fraction())


def _charge_increases(movements: list[Movement], origins: set[tuple[Scope, str]], blocked: set[Scope],
                      comparison_month: str = "") -> tuple[list[dict[str, Any]], int]:
    streams: dict[tuple[Scope, str, str], dict[int, list[Movement]]] = defaultdict(lambda: defaultdict(list))
    for item in movements:
        if (
            item.scope in blocked or item.cash >= 0 or item.field("transfer_ref") or item.field("return_ref")
            or (item.scope, item.movement_id) in origins
            or item.field("movement_kind").casefold() in {"transfer", "internal_transfer", "refund", "reversal", "transfer_reversal"}
        ):
            continue
        stable_key = item.field("recurring_key")
        payee = item.field("payee").casefold()
        if stable_key or payee:
            streams[(item.scope, stable_key or payee, "mandate" if stable_key else "payee")][item.posted.year * 12 + item.posted.month].append(item)
    findings = []
    comparisons = 0
    for (scope, key, basis), months in sorted(streams.items()):
        for month in sorted(months):
            if comparison_month and months[month][0].posted.isoformat()[:7] != comparison_month:
                continue
            consecutive = [months.get(i, []) for i in range(month - 3, month + 1)]
            if any(len(entries) != 1 for entries in consecutive):
                continue
            entries = [group[0] for group in consecutive]
            if not all(24 <= (b.posted - a.posted).days <= 38 for a, b in zip(entries, entries[1:], strict=False)):
                continue
            if len({entry.cash for entry in entries[:3]}) != 1:
                continue
            comparisons += 1
            prior, latest = -entries[0].cash, -entries[-1].cash
            if latest <= prior:
                continue
            currency = scope[2]
            label = key if basis == "mandate" else entries[-1].field("payee")
            findings.append({
                "kind": "bank_recurring_charge_increased", "status": "unexplained_anomaly", "severity": "medium",
                "currency": currency, "id": entries[-1].movement_id, "stream_key": key, "grouping_basis": basis,
                "prior_amount": _money(prior, currency), "posted_amount": _money(latest, currency),
                "increase_amount": _money(latest - prior, currency),
                "calculation": f"The latest debit for {label} is {currency} {_money(latest - prior, currency)} higher than three preceding monthly charges. "
                               f"It rose from {currency} {_money(prior, currency)} to {currency} {_money(latest, currency)}.",
                "innocent_alternatives": ["A plan, usage level, tax, currency pricing or authorised contract change may explain the increase."],
                "missing_evidence": ["Get the latest bill and previous contract or mandate. Check what changed before the next payment."],
                "citations": [make_citation(entry.row) for entry in entries],
            })
    return findings, comparisons


def _own_transfers(
    movements: list[Movement], owners: list[dict[str, Any]], origins: set[tuple[Scope, str]], blocked: set[Scope], transfer_days: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    known = {(_text(row, "entity_id"), _text(row, "bank_account_id")): row for row in owners if _text(row, "entity_id") and _text(row, "bank_account_id")}
    groups: dict[tuple[str, str, str], list[Movement]] = defaultdict(list)
    for item in movements:
        if ref := item.field("transfer_ref"):
            groups[(item.scope[0], item.scope[2], ref)].append(item)
    results, gaps = [], []
    for (entity, currency, ref), items in sorted(groups.items()):
        if len(items) == 2:
            debit, credit = sorted(items, key=lambda item: item.cash)
            debit_acct, credit_acct = debit.scope[1], credit.scope[1]
            if (
                debit.cash < 0 and debit.cash == -credit.cash and debit_acct != credit_acct
                and (entity, debit_acct) in known and (entity, credit_acct) in known
                and all(
                    item.scope not in blocked and not item.field("return_ref") and not item.field("reverses_movement_id")
                    and (item.scope, item.movement_id) not in origins for item in items
                )
                and abs((credit.posted - debit.posted).days) <= transfer_days
                and debit.field("counterparty_account_id") in {"", credit_acct}
                and credit.field("counterparty_account_id") in {"", debit_acct}
            ):
                results.append({
                    "entity_id": entity, "currency": currency, "transfer_ref": ref,
                    "from_account": debit_acct, "to_account": credit_acct, "transfer_amount": _money(credit.cash, currency),
                    "citations": [make_citation(row) for row in (debit.row, credit.row, known[(entity, debit_acct)], known[(entity, credit_acct)])],
                })
                continue
        gaps.append(_gap("bank_transfer_unconfirmed", "Check both posted entries and account ownership before treating this reference as an internal transfer.", [item.row for item in items]))
    return results, gaps, len(groups)


def check_bank_patterns(
    bank_rows: list[dict[str, Any]], *, as_of: date, positive_means: str,
    expectations: list[dict[str, Any]] | None = None, coverage: list[dict[str, Any]] | None = None,
    owners: list[dict[str, Any]] | None = None, date_format: str = "%Y-%m-%d", default_currency: str | None = None,
    transfer_days: int = 7, comparison_month: str = "",
) -> dict[str, Any]:
    if positive_means not in {"inflow", "outflow"} or transfer_days < 0:
        raise FinDataError("Supply the sign of posted bank amounts and a nonnegative transfer posting window.")
    movements, blocked, gaps = _load_movements(bank_rows, as_of, date_format, positive_means, default_currency)
    # Historical rows only establish the baseline. Never republish old transfers or alerts as this month's.
    comparison = list(movements.values())
    if comparison_month:
        movements = {k: m for k, m in movements.items() if m.posted.isoformat()[:7] == comparison_month}
        if not movements:
            raise FinDataError("Supply usable posted movements for the current month before comparing history.")
        comparison = [m for m in comparison if m.posted.isoformat()[:7] == comparison_month or not m.field("return_kind")]
    returns, overdue, return_gaps, origins = _review_returns(movements, list(expectations or []), coverage or [], blocked.copy(), as_of, default_currency)
    charges, comparisons = _charge_increases(comparison, origins, blocked, comparison_month)
    transfers, transfer_gaps, transfer_refs_checked = _own_transfers(list(movements.values()), owners or [], origins, blocked, transfer_days)
    preview = []
    for item in sorted(overdue, key=lambda result: result["due_date"])[:2] + charges[:2]:
        source = item["citations"][-1] if item["kind"] == "bank_recurring_charge_increased" else item["citations"][0]
        preview.append(f"{item['calculation']} {item['missing_evidence'][0]} Source {source['file']}:{source['row']}.")
    if not bank_rows:
        gaps.append(_gap("bank_patterns_empty", "Supply the bank's posted transactions for the account and period.", []))
    elif movements and not comparisons and all(not item.field("recurring_key") and not item.field("payee") for item in movements.values()):
        gaps.append(_gap("bank_recurring_identity_missing", "Get the posted payee or mandate identifiers and enough monthly history to compare recurring amounts.", []))
    if movements and not (returns or return_gaps):
        return_gaps.append(_gap("bank_return_expectations_missing", "Get confirmed refund or failure notices with original debit references before assessing missing returns.", []))
    if not transfer_refs_checked and any(item.field("movement_kind").casefold() in {"transfer", "internal_transfer"} for item in movements.values()):
        transfer_gaps.append(_gap("bank_transfer_reference_missing", "Get the shared bank reference, the opposite statement entry and confirmed account ownership for each proposed internal transfer.", []))
    limitations = [*gaps, *return_gaps, *transfer_gaps]
    first_gap = next(iter(return_gaps or transfer_gaps or gaps), None)
    if first_gap:
        text = first_gap["detail"]
        if first_gap["citations"]:
            source = first_gap["citations"][0]
            text += f" Source {source['file']}:{source['row']}."
        preview.append(text)
    totals: dict[str, Fraction] = defaultdict(Fraction)
    for item in transfers:
        currency = item["currency"]
        totals[currency] += parse_bank_amount(item["transfer_amount"], currency)
    return make_check_result(
        check_name="bank_patterns", parameters={"as_of": as_of.isoformat(), "transfer_days": transfer_days, "positive_means": positive_means},
        input_summary={
            "bank_rows": len(bank_rows), "posted_bank_movements": len(movements), "return_cases_reviewed": len(returns),
            "overdue_returns": len(overdue), "returned_cases": sum(item["state"] == "returned" for item in returns),
            "recurring_comparisons": comparisons, "recurring_increases": len(charges),
            "transfer_refs_checked": transfer_refs_checked, "own_transfers_confirmed": len(transfers),
        },
        findings=[*overdue, *charges], lookalikes_filtered=[], coverage_limitations=limitations,
        untrusted_text_warnings=detect_prompt_injection_markers(bank_rows + (expectations or []) + (coverage or []) + (owners or [])),
        extra={"return_reviews": returns, "own_account_transfers": transfers,
               "bank_pattern_review": {"as_of": as_of.isoformat(), "priority": preview,
                                       "internal_transfer_amount_by_currency": {c: _money(total, c) for c, total in sorted(totals.items())}}},
    )
