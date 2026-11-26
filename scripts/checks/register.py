"""Reconcile scoped POS movements against independent books and tender records."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    fmt_report_amount,
    make_check_result,
    make_citation,
    parse_date,
    parse_decimal,
    resolve_currency,
)


@dataclass(frozen=True)
class Movement:
    row: dict[str, Any]
    date: date
    kind: str
    amount: Decimal
    currency: str


def _field(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def _index_movements(
    rows: list[dict[str, Any]], table: str, kinds: set[str], *,
    as_of: date, default_currency: str | None, date_format: str,
    coverage: list[dict[str, Any]],
) -> tuple[dict[tuple[str, str], Movement], set[tuple[str, str]], bool]:
    indexed: dict[tuple[str, str], Movement] = {}
    ambiguous: set[tuple[str, str]] = set()
    invalid_keys: set[tuple[str, str]] = set()
    invalid_rows = []
    unlinked_rows = []
    for row in rows:
        key = (_field(row, "location_id"), _field(row, "event_id"))
        kind = _field(row, "evidence_type" if table == "return evidence" else "event_type").lower()
        try:
            posted = parse_date(row.get("date"), field_name=f"{table}.date", fmt=date_format)
            if posted > as_of:
                continue
            if not all(key):
                unlinked_rows.append(row)
                continue
            amount = parse_decimal(row.get("amount"), field_name=f"{table}.amount")
            currency = resolve_currency(row, default_currency)
            if kind not in kinds or (kind == "void" and amount != 0) or (kind != "void" and amount <= 0):
                raise FinDataError(f"Invalid {table} movement type or amount.")
        except (FinDataError, TypeError):
            if all(key):
                invalid_keys.add(key)
                invalid_rows.append(row)
            else:
                unlinked_rows.append(row)
            continue
        if key in indexed:
            ambiguous.add(key)
        indexed[key] = Movement(row, posted, kind, amount, currency)
    for key in ambiguous | invalid_keys:
        indexed.pop(key, None)
    if ambiguous:
        coverage.append({
            "kind": "register_ambiguous_event_key", "count": len(ambiguous),
            "detail": f"{table} contains repeated location and event keys. Resolve them before comparing those events.",
        })
    if invalid_rows:
        coverage.append({
            "kind": "register_invalid_movement_rows", "table": table, "count": len(invalid_rows),
            "detail": f"Some {table} movements have an invalid date, amount, currency, or type. Correct those rows before comparing the affected events.",
            "citations": [make_citation(row) for row in invalid_rows[:5]],
        })
    if unlinked_rows:
        coverage.append({
            "kind": "register_unlinked_movement_rows", "table": table, "count": len(unlinked_rows),
            "detail": f"Some {table} rows lack a location or event reference. Supply documented event allocations for grouped amounts.",
            "citations": [make_citation(row) for row in unlinked_rows[:5]],
        })
    return indexed, ambiguous | invalid_keys, bool(unlinked_rows)


def _movement_finding(
    key: tuple[str, str], kind: str, status: str, message: str, movements: list[Movement],
    alternatives: list[str], amount: Decimal | None = None,
) -> dict[str, Any]:
    finding = {
        "kind": kind, "status": status, "location_id": key[0], "event_id": key[1],
        "currency": movements[0].currency, "excess_amount": fmt_report_amount(amount, movements[0].currency) if amount is not None else None,
        "calculation": message, "citations": [make_citation(movement.row) for movement in movements],
        "alternative_explanations": alternatives,
    }
    if actor := _field(movements[0].row, "actor_id"):
        finding["recorded_actor"] = actor
    return finding


def _same_source(left: Movement, right: Movement) -> bool:
    source = _field(left.row, "_source_file")
    return bool(source and source == _field(right.row, "_source_file"))


def check_register_reconciliation(
    events: list[dict[str, Any]], *, scope_start: date, as_of: date,
    bookings: list[dict[str, Any]] | None = None,
    settlements: list[dict[str, Any]] | None = None,
    return_evidence: list[dict[str, Any]] | None = None,
    lag_days: int = 3, tolerance: Decimal = Decimal("0.01"),
    default_currency: str | None = None, date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    if scope_start > as_of or not 0 <= lag_days <= (as_of - date.min).days or tolerance < 0:
        raise FinDataError("Use an ordered register scope and nonnegative lag and tolerance.")
    mature_through = as_of - timedelta(days=lag_days)
    tables = (
        ("register", events, {"sale", "refund", "void"}),
        ("books", bookings, {"sale", "refund"}),
        ("settlements", settlements, {"sale", "refund"}),
        ("return evidence", return_evidence, {"return", "approved_exception"}),
    )
    coverage: list[dict[str, Any]] = []
    indexes: dict[str, dict[tuple[str, str], Movement]] = {}
    unusable_keys: dict[str, set[tuple[str, str]]] = {}
    unlinked: dict[str, bool] = {}
    for table, rows, kinds in tables:
        indexes[table], unusable_keys[table], unlinked[table] = _index_movements(
            rows or [], table, kinds, as_of=as_of, default_currency=default_currency, date_format=date_format,
            coverage=coverage,
        )
        if rows is None:
            coverage.append({"kind": "register_independent_input_missing", "detail": f"Supply independent {table} records for the reviewed scope."})
    if mature_through < scope_start:
        coverage.append({"kind": "register_no_mature_events_in_scope", "detail": "The reviewed dates are inside the configured posting or settlement lag."})

    findings: list[dict[str, Any]] = []
    register = indexes["register"]
    observed_refunds: dict[tuple[str, str], list[Movement]] = defaultdict(list)
    unresolved_originals = 0
    nonindependent_pairs = 0
    for key, event in sorted(register.items()):
        if event.date > mature_through:
            continue
        in_scope = event.date >= scope_start
        if in_scope:
            for table, supplied in (("books", bookings), ("settlements", settlements)):
                if supplied is None or key in unusable_keys[table]:
                    continue
                counter = indexes[table].get(key)
                if counter is not None and _same_source(event, counter):
                    nonindependent_pairs += 1
                    continue
                if counter is None and event.kind != "void" and not unlinked[table]:
                    suffix = "sale_missing_from_books" if table == "books" and event.kind == "sale" else f"movement_missing_from_{table}"
                    findings.append(_movement_finding(
                        key, f"register_{suffix}", "unexplained_anomaly",
                        f"Register {event.kind} {key[1]} ({event.currency} {fmt_report_amount(event.amount, event.currency)}) has no linked {table} row by {as_of.isoformat()}.",
                        [event], ["Posting or settlement may be late, grouped, or filed under a different event reference."], event.amount,
                    ))
                elif counter is not None:
                    if counter.kind != event.kind or counter.currency != event.currency or counter.date < event.date:
                        kind = "register_void_with_financial_movement" if event.kind == "void" else "register_movement_link_conflict"
                        findings.append(_movement_finding(
                            key, kind, "unexplained_anomaly",
                            f"Register {event.kind} {key[1]} conflicts with linked {table} movement type, currency, or date.",
                            [event, counter], ["A linked reversal, transaction date convention, or reference mapping may explain the difference."],
                        ))
                    elif abs(event.amount - counter.amount) > tolerance:
                        findings.append(_movement_finding(
                            key, "register_gross_amount_mismatch", "verified_discrepancy",
                            f"Register {event.kind} {key[1]} shows {event.currency} {fmt_report_amount(event.amount, event.currency)}, while linked {table} show {event.currency} {fmt_report_amount(counter.amount, event.currency)}.",
                            [event, counter], ["An export may report net fees, split tender, taxes, or a different gross basis."], abs(event.amount - counter.amount),
                        ))
        if event.kind != "refund":
            continue
        original_key = (key[0], _field(event.row, "original_sale_id"))
        original = register.get(original_key)
        if original is None or original.kind != "sale" or original.date > event.date or original.currency != event.currency:
            unresolved_originals += int(in_scope)
            original = None
        else:
            observed_refunds[original_key].append(event)
        settled = indexes["settlements"].get(key)
        if (not in_scope or settled is None or settled.kind != "refund" or settled.currency != event.currency
                or settled.date < event.date or abs(settled.amount - event.amount) > tolerance
                or _same_source(event, settled)
                or return_evidence is None or key in unusable_keys["return evidence"]):
            continue
        proof = indexes["return evidence"].get(key)
        if proof is None and unlinked["return evidence"]:
            continue
        if proof is not None and (_same_source(event, proof) or _same_source(settled, proof)):
            nonindependent_pairs += 1
            continue
        actor = _field(event.row, "actor_id").casefold()
        approval = _field(proof.row, "approved_by").casefold() if proof is not None else ""
        authorized = bool(proof and proof.kind == "approved_exception" and actor and approval and actor != approval)
        proof_valid = bool(
            proof and proof.currency == event.currency and _field(proof.row, "document_ref")
            and (proof.kind == "return" or authorized) and (original is None or proof.date >= original.date)
        )
        original_tender = _field(original.row, "tender_token") if original is not None else ""
        refund_tender = _field(settled.row, "tender_token")
        changed_tender = bool(original_tender and refund_tender and original_tender != refund_tender)
        unsupported = event.amount - (proof.amount if proof is not None and proof_valid else Decimal("0"))
        if unsupported > tolerance or (changed_tender and not authorized):
            linked = [event, settled] + ([original] if original is not None else []) + ([proof] if proof is not None else [])
            explanation = "a different tender without an independent exception" if changed_tender and not authorized else "incomplete return or independent approval evidence"
            findings.append(_movement_finding(
                key, "register_settled_refund_support_gap", "unexplained_anomaly",
                f"Settled refund {key[1]} ({event.currency} {fmt_report_amount(event.amount, event.currency)}) has {explanation}.",
                linked, ["A legitimate return or tender change may be documented outside the supplied export."],
                event.amount if changed_tender and not authorized else unsupported,
            ))

    for original_key, refunds in sorted(observed_refunds.items()):
        original = register[original_key]
        total = sum((refund.amount for refund in refunds), Decimal("0"))
        if any(refund.date >= scope_start for refund in refunds) and total - original.amount > tolerance:
            findings.append(_movement_finding(
                original_key, "register_cumulative_refund_exceeds_sale", "verified_discrepancy",
                f"Refunds linked to sale {original_key[1]} total {original.currency} {fmt_report_amount(total, original.currency)} against a gross sale of {fmt_report_amount(original.amount, original.currency)}.",
                [original, *refunds], ["Multiple sales or an approved adjustment may need to be linked to this refund series."], total - original.amount,
            ))

    for key, settled in sorted(indexes["settlements"].items()):
        if (settled.kind == "sale" and scope_start <= settled.date <= mature_through
                and not unlinked["register"] and key not in register and key not in unusable_keys["register"]):
            books_also_missing = (bookings is not None and not unlinked["books"]
                                  and key not in indexes["books"] and key not in unusable_keys["books"])
            missing = "register or books event" if books_also_missing else "register event"
            findings.append(_movement_finding(
                key, "register_settled_sale_missing_from_register", "unexplained_anomaly",
                f"Tender records show a {settled.currency} {fmt_report_amount(settled.amount, settled.currency)} sale for {key[1]} with no keyed {missing}.",
                [settled], ["The sale may belong to a separate channel, or the source event reference may differ between exports."], settled.amount,
            ))
    if unresolved_originals:
        coverage.append({
            "kind": "register_refund_original_unresolved", "count": unresolved_originals,
            "detail": "Supply earlier sale rows and consistently scoped original references and currencies to verify these refund limits.",
        })
    if nonindependent_pairs:
        coverage.append({
            "kind": "register_nonindependent_source", "count": nonindependent_pairs,
            "detail": "Linked rows trace back to the same original file. Supply evidence recorded independently to verify those comparisons.",
        })
    return make_check_result(
        check_name="register", parameters={"scope_start": scope_start.isoformat(), "as_of": as_of.isoformat(), "lag_days": lag_days, "tolerance": str(tolerance)},
        input_summary={table: len(rows) if rows is not None else None for table, rows, _ in tables},
        findings=findings, lookalikes_filtered=[], coverage_limitations=coverage,
        untrusted_text_warnings=[warning for _, rows, _ in tables for warning in detect_prompt_injection_markers(rows or [])],
    )
