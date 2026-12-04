"""Consolidate posted statements without treating internal transfers as spend."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import StatementMovement, check_statement_balances, parse_bank_amount
from checks.bank_patterns import Scope, _gap, _load_movements, _money, _own_transfers, _scope, _text
from finmath import FinDataError, detect_prompt_injection_markers, make_check_result, make_citation, parse_date


def _statement_checks(
    rows: list[dict[str, Any]], controls: list[dict[str, Any]], kinds: dict[tuple[str, str], str],
    as_of: date, date_format: str, positive_means: str, supplied_files: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_file[_text(row, "_source_file")].append(row)
    periods: dict[Scope, list[tuple[date, date, Fraction, Fraction, dict[str, Any]]]] = defaultdict(list)
    checked: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for control in controls:
        source = _text(control, "statement_file")
        try:
            scope = _scope(control, None)
            start, end = (parse_date(control.get(field)) for field in ("period_from", "period_through"))
            opening = parse_bank_amount(control.get("opening_balance"), scope[2])
            closing = parse_bank_amount(control.get("closing_balance"), scope[2])
            if not source or source in seen or start > end or end > as_of or scope[:2] not in kinds:
                raise FinDataError("Use one control per original statement for a completed period on a known account.")
            seen.add(source)
            source_rows = by_file.get(source, [])
            movements, _, errors = _load_movements(source_rows, end, date_format, positive_means, None)
            count = _text(control, "posting_count")
            valid_count = not count or count == str(len(movements))
            ordered = sorted(movements.values(), key=lambda item: item.row.get("_source_row", 0))
            if not valid_count or errors or any(parse_date(row.get("date"), fmt=date_format) > end for row in source_rows):
                raise FinDataError("The statement export does not match the control period and count.")
            if (any(item.scope != scope or item.posted < start for item in ordered)
                    or (not ordered and (count != "0" or source not in supplied_files))):
                raise FinDataError("The posted rows must match the statement scope and period.")
        except (FinDataError, TypeError, ValueError):
            gaps.append(_gap("cash_register_statement_control_unusable", f"Verify account, period, posted rows and printed balances for {source}.", [control]))
            continue
        status = "matched" if opening == closing else "difference"
        if ordered:
            detail, issues = check_statement_balances(
                {scope[2]: [StatementMovement(item.posted, item.cash, [item.row]) for item in ordered]},
                skipped=0, opening_balance=_money(opening, scope[2]), closing_balance=_money(closing, scope[2]),
                opening_row=_text(control, "opening_row"), closing_row=_text(control, "closing_row"),
                running_balance_field=_text(control, "running_balance_field"), statement_order=_text(control, "statement_order"),
            )
            gaps.extend(issues)
            status = "matched" if detail and detail[0]["period_status"] == "matched" and not issues else "difference"
        if status == "matched":
            periods[scope].append((start, end, opening, closing, control))
        else:
            gaps.append(_gap("cash_register_statement_difference", f"Resolve the balance difference for {source}.", [control]))
        checked.append({"statement_file": source, "account_id": scope[1], "currency": scope[2], "state": status,
                        "period_from": start.isoformat(), "period_through": end.isoformat(),
                        "opening_amount": _money(opening, scope[2]), "closing_amount": _money(closing, scope[2]),
                        "citations": [make_citation(control)]})
    for source in sorted(by_file.keys() - seen):
        gaps.append(_gap("cash_register_statement_boundaries_missing", f"Supply printed opening and closing balances for {source}.", by_file[source][:1]))
    ids_by_file = {source: {_text(row, "movement_id") for row in items} for source, items in by_file.items()}
    earliest = min((record[0] for records in periods.values() for record in records), default=as_of)
    for scope, records in periods.items():
        ordered_periods = sorted(records, key=lambda item: item[:4])
        previous = ordered_periods[0]
        if previous[0] > earliest:
            gaps.append(_gap("cash_register_statement_start_missing",
                             f"Confirm {scope[1]}'s statement coverage or opening date before {previous[0]}.", [previous[4]]))
        for current in ordered_periods[1:]:
            if (current[:4] == previous[:4] and ids_by_file.get(_text(current[4], "statement_file"), set())
                    == ids_by_file.get(_text(previous[4], "statement_file"), set())):
                continue
            days = (current[0] - previous[1]).days
            if days > 1:
                gaps.append(_gap("cash_register_statement_gap", f"Get the missing dates for {scope[1]} between {previous[1]} and {current[0]}.", [previous[4], current[4]]))
            elif days == 1 and current[2] != previous[3]:
                gaps.append(_gap("cash_register_opening_mismatch", f"Check the next opening balance against the prior closing balance for {scope[1]}.", [previous[4], current[4]]))
            elif days <= 0:
                gaps.append(_gap("cash_register_statement_overlap", f"Verify the overlapping boundaries for {scope[1]}. Stable posted IDs were used to remove copies.", [previous[4], current[4]]))
            if current[1] >= previous[1]:
                previous = current
        if previous[1] < as_of:
            gaps.append(_gap("cash_register_statement_tail_missing", f"Get {scope[1]}'s posted statement after {previous[1]} through {as_of}.", [previous[4]]))
    return checked, gaps


def check_bank_register(
    rows: list[dict[str, Any]], owners: list[dict[str, Any]], controls: list[dict[str, Any]], *,
    as_of: date, positive_means: str, date_format: str = "%Y-%m-%d", transfer_days: int = 3,
    supplied_files: set[str] | None = None,
) -> dict[str, Any]:
    kinds: dict[tuple[str, str], str] = {}
    for owner in owners:
        key = (_text(owner, "entity_id"), _text(owner, "bank_account_id"))
        kind = _text(owner, "account_type")
        if not all(key) or kind not in {"bank", "card"} or key in kinds:
            raise FinDataError("List each owned account once with entity_id, bank_account_id and account_type bank or card.")
        kinds[key] = kind
    entities = {entity for entity, _ in kinds}
    if len(entities) != 1 or transfer_days < 0:
        raise FinDataError("Use owned accounts for one entity and a nonnegative transfer window.")
    entity = next(iter(entities))
    if any(_text(row, "entity_id") not in {"", entity} for row in rows + controls):
        raise FinDataError("Prepare a separate cash register for each entity.")

    movements, blocked, issues = _load_movements(rows, as_of, date_format, positive_means, None)
    statements, statement_issues = _statement_checks(rows, controls, kinds, as_of, date_format, positive_means, supplied_files or set())
    issues.extend(statement_issues)
    pairs, pair_issues, _ = _own_transfers(list(movements.values()), owners, set(), blocked, transfer_days)
    issues.extend(pair_issues)
    links = {}
    for pair in pairs:
        key = (pair["currency"], pair["transfer_ref"])
        types = (kinds[(entity, pair["from_account"])], kinds[(entity, pair["to_account"])])
        if types == ("bank", "bank"):
            links[key] = "internal_transfer"
        elif types == ("bank", "card"):
            links[key] = "card_payment"
        else:
            links[key] = "unresolved_transfer"
            issues.append({"kind": "cash_register_transfer_type_unverified", "detail": "Verify the payment between these account types.",
                           "citations": pair["citations"]})
    register: list[dict[str, Any]] = []
    totals: defaultdict[str, dict[str, Fraction]] = defaultdict(lambda: defaultdict(Fraction))
    for item in movements.values():
        currency = item.scope[2]
        account_type = kinds.get(item.scope[:2])
        ref = item.field("transfer_ref")
        state = links.get((currency, ref), "posted_activity")
        if not account_type:
            state = "unclassified_account"
            issues.append(_gap("cash_register_account_unconfirmed", "Confirm the account owner and type.", [item.row]))
        elif state == "posted_activity" and (
            ref or item.field("movement_kind").casefold() in {"internal_transfer", "card_settlement", "card_payment"}
        ):
            state = "unresolved_transfer"
            if not ref:
                issues.append(_gap("cash_register_transfer_reference_missing", "Get both posted legs and their shared reference.", [item.row]))
        by_currency = totals[currency]
        if state in {"posted_activity", "unclassified_account", "unresolved_transfer"}:
            category = "observed" if state == "posted_activity" else "unclassified"
            direction = "inflows" if item.cash > 0 else "outflows"
            by_currency[f"{category}_{direction}"] += abs(item.cash)
        register.append({
            **{name: item.field(name) for name in ("payee", "recurring_key", "reverses_movement_id", "return_ref",
                                                    "movement_kind", "transfer_ref", "fee_code", "fee_basis", "bill_ref")},
            "entity_id": entity, "bank_account_id": item.scope[1], "currency": currency, "movement_id": item.movement_id,
            "account_type": account_type, "date": item.posted.isoformat(), "amount": _money(item.cash, currency),
            "classification": state, "citations": [make_citation(item.row)],
        })
    accounts_seen = {item.scope[:2] for item in movements.values()} | {
        (entity, statement["account_id"]) for statement in statements if statement["state"] == "matched"
    }
    for owner in owners:
        if (_text(owner, "entity_id"), _text(owner, "bank_account_id")) not in accounts_seen:
            issues.append(_gap("cash_register_account_missing", f"Get the statement for {_text(owner, 'bank_account_id')}.", [owner]))
    ending: dict[tuple[str, str], set[Fraction]] = defaultdict(set)
    for statement in statements:
        account, currency = statement["account_id"], statement["currency"]
        if statement["state"] == "matched" and statement["period_through"] == as_of.isoformat() and kinds[(entity, account)] == "bank":
            ending[(account, currency)].add(parse_bank_amount(statement["closing_amount"], currency))
    bank_totals: dict[str, Fraction] = defaultdict(Fraction)
    bank_accounts = {account for (_, account), kind in kinds.items() if kind == "bank"}
    if not issues and bank_accounts == {account for account, _ in ending} and all(len(values) == 1 for values in ending.values()):
        for (_, currency), values in ending.items():
            bank_totals[currency] += next(iter(values))
    fields = ("observed_inflows", "observed_outflows", "unclassified_inflows", "unclassified_outflows")
    summary = {"entity_id": entity, "as_of": as_of.isoformat(), "posted_movements": len(register),
               "paired_transfers": sum(kind == "internal_transfer" for kind in links.values()),
               "paired_card_payments": sum(kind == "card_payment" for kind in links.values()),
               "unresolved_movements": sum(row["classification"] in {"unresolved_transfer", "unclassified_account"} for row in register),
               "verified_statements": sum(statement["state"] == "matched" for statement in statements),
               "coverage_checks": len(issues),
               "bank_closing_by_currency": {currency: _money(amount, currency) for currency, amount in sorted(bank_totals.items())},
               "by_currency": {currency: {field: _money(amounts[field], currency) for field in fields} for currency, amounts in sorted(totals.items())}}
    return make_check_result(check_name="bank_register", parameters={"transfer_days": transfer_days},
                             input_summary={field: summary[field] for field in ("posted_movements", "paired_transfers", "paired_card_payments")},
                             findings=[], lookalikes_filtered=[], coverage_limitations=issues,
                             untrusted_text_warnings=detect_prompt_injection_markers(rows + owners + controls),
                             extra={"cash_register_review": summary, "movements": register, "statement_checks": statements, "transfer_pairs": pairs})


def register_movements(document: dict[str, Any]) -> list[dict[str, Any]]:
    summary, records = document.get("cash_register_review"), document.get("movements")
    if document.get("check") != "bank_register" or not isinstance(summary, dict) or not isinstance(records, list):
        raise FinDataError("Supply the JSON output from bank-register.")
    end = parse_date(summary.get("as_of"))
    seen = set()
    if not _text(summary, "entity_id") or not isinstance(document.get("coverage_limitations"), list):
        raise FinDataError("The cash register is missing its entity or coverage.")
    for row in records:
        if not isinstance(row, dict):
            raise FinDataError("The cash register contains an invalid movement.")
        scope, movement_id = _scope(row, None), _text(row, "movement_id")
        key = (scope, movement_id)
        parse_bank_amount(row.get("amount"), scope[2])
        citations = row.get("citations")
        if (scope[0] != summary["entity_id"] or not movement_id or key in seen or parse_date(row.get("date")) > end
                or row.get("classification") not in ("posted_activity", "internal_transfer", "card_payment", "unresolved_transfer", "unclassified_account")
                or row.get("account_type") not in ("bank", "card", None)
                or not isinstance(citations, list) or not citations or not isinstance(citations[0], dict)
                or not citations[0].get("file") or citations[0].get("row") is None):
            raise FinDataError("The cash register contains invalid or duplicate movement evidence.")
        seen.add(key)
    return records


def forecast_movements(document: dict[str, Any]) -> list[dict[str, Any]]:
    history = []
    for row in register_movements(document):
        if row["account_type"] == "bank" and row["classification"] != "internal_transfer":
            source = row["citations"][0]
            history.append({**row, "direction": "inflow" if parse_bank_amount(row["amount"], row["currency"]) >= 0 else "outflow",
                            "_source_file": source["file"], "_source_row": source["row"]})
    return history
