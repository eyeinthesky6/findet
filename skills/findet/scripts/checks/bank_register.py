"""Consolidate posted statements without treating internal transfers as spend."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import StatementMovement, check_statement_balances, parse_bank_amount
from checks.bank_patterns import Scope, _gap, _load_movements, _money, _own_transfers, _scope, _text
from finmath import FinDataError, detect_prompt_injection_markers, first_supplied, make_check_result, make_citation, parse_date, parse_decimal, quantize_money, split_export_copies
from jurisdictions import independent_record_sources

# An overdraft or cash credit account is a loan with a limit. It pays and receives like a bank account, but it holds no cash.
_ACCOUNT_KINDS = {"bank": "bank", "card": "card", "overdraft": "overdraft", "cash_credit": "overdraft", "credit_line": "overdraft"}
_GROUP_TRANSFER_KINDS = frozenset({"cross_border_transfer", "intercompany_transfer", "fx_transfer"})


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
            count = first_supplied(control, "posting_count")
            count_text = str(count).strip()
            valid_count = count is None or count_text == str(len(movements))
            ordered = sorted(movements.values(), key=lambda item: item.row.get("_source_row", 0))
            if not valid_count or errors or any(parse_date(row.get("date"), fmt=date_format) > end for row in source_rows):
                raise FinDataError("The statement export does not match the control period and count.")
            if (any(item.scope != scope or item.posted < start for item in ordered)
                    or (not ordered and (count_text != "0" or source not in supplied_files))):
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


def _account_kinds(owners: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    kinds: dict[tuple[str, str], str] = {}
    for owner in owners:
        key = (_text(owner, "entity_id"), _text(owner, "bank_account_id"))
        kind = _ACCOUNT_KINDS.get(_text(owner, "account_type").casefold().replace(" ", "_").replace("-", "_"))
        if not all(key) or kind is None or key in kinds:
            raise FinDataError("List each owned account once with entity_id, bank_account_id and account_type bank, card or overdraft. "
                               "Use overdraft for a cash credit account or any other bank loan with a limit.")
        kinds[key] = kind
    return kinds


def _credit_line(owner: dict[str, Any], balance: Fraction, currency: str) -> dict[str, Any]:
    """What one overdraft owes and what is left of its limit. The unused limit is borrowing room, not cash."""
    supplied = first_supplied(owner, "credit_limit", "limit")
    limit = parse_bank_amount(supplied, currency) if supplied is not None else None
    if limit is not None and limit < 0:
        raise FinDataError(f"Enter the limit of {_text(owner, 'bank_account_id')} as a positive amount.")
    owed = max(Fraction(0), -balance)
    room = limit - owed if limit is not None else None
    return {
        "account_id": _text(owner, "bank_account_id"), "currency": currency, "amount_owed": _money(owed, currency),
        "credit_limit": _money(limit, currency) if limit is not None else None,
        "unused_limit": _money(max(Fraction(0), room), currency) if room is not None else None,
        "over_limit": _money(max(Fraction(0), -room), currency) if room is not None else None,
        "citations": [make_citation(owner)],
    }


def credit_line_text(line: dict[str, Any]) -> str:
    currency = line["currency"]
    owed = f"{line['account_id']} owes {currency} {line['amount_owed']}"
    if line["credit_limit"] is None:
        return f"{owed}. Its limit was not supplied"
    if parse_decimal(line["over_limit"]) > 0:
        return f"{owed}, which is {currency} {line['over_limit']} above its limit of {currency} {line['credit_limit']}"
    return f"{owed} and has {currency} {line['unused_limit']} of its limit unused"


def check_bank_register(
    rows: list[dict[str, Any]], owners: list[dict[str, Any]], controls: list[dict[str, Any]], *,
    as_of: date, positive_means: str, date_format: str = "%Y-%m-%d", transfer_days: int = 3,
    supplied_files: set[str] | None = None,
) -> dict[str, Any]:
    kinds = _account_kinds(owners)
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
        source, target = kinds[(entity, pair["from_account"])], kinds[(entity, pair["to_account"])]
        if source != "card" and target != "card":
            links[key] = "internal_transfer"
        elif source != "card":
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
            ref or item.field("movement_kind").casefold() in (_GROUP_TRANSFER_KINDS | {"internal_transfer", "card_settlement", "card_payment"})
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
        if statement["state"] == "matched" and statement["period_through"] == as_of.isoformat() and kinds[(entity, account)] != "card":
            ending[(account, currency)].add(parse_bank_amount(statement["closing_amount"], currency))
    bank_totals: dict[str, Fraction] = defaultdict(Fraction)
    bank_accounts = {account for (_, account), kind in kinds.items() if kind != "card"}
    account_rows = {_text(owner, "bank_account_id"): owner for owner in owners}
    credit_lines: list[dict[str, Any]] = []
    overdrawn: list[dict[str, Any]] = []
    if not issues and bank_accounts == {account for account, _ in ending} and all(len(values) == 1 for values in ending.values()):
        for (account, currency), values in sorted(ending.items()):
            balance = next(iter(values))
            if kinds[(entity, account)] == "overdraft":
                credit_lines.append(_credit_line(account_rows[account], balance, currency))
                balance = max(Fraction(0), balance)
            elif balance < 0:
                overdrawn.append({"account_id": account, "currency": currency, "balance": _money(balance, currency)})
            bank_totals[currency] += balance
    fields = ("observed_inflows", "observed_outflows", "unclassified_inflows", "unclassified_outflows")
    summary = {"entity_id": entity, "as_of": as_of.isoformat(), "posted_movements": len(register),
               "paired_transfers": sum(kind == "internal_transfer" for kind in links.values()),
               "paired_card_payments": sum(kind == "card_payment" for kind in links.values()),
               "unresolved_movements": sum(row["classification"] in {"unresolved_transfer", "unclassified_account"} for row in register),
               "verified_statements": sum(statement["state"] == "matched" for statement in statements),
               "coverage_checks": len(issues),
               "bank_closing_by_currency": {currency: _money(amount, currency) for currency, amount in sorted(bank_totals.items())},
               "credit_lines": credit_lines,
               "overdrawn_bank_accounts": overdrawn,
               "bank_accounts_by_currency": {
                   currency: sorted(account for account, unit in ending if unit == currency) for currency in sorted(bank_totals)
               },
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
                or row.get("account_type") not in ("bank", "card", "overdraft", None)
                or not isinstance(citations, list) or not citations or not isinstance(citations[0], dict)
                or not citations[0].get("file") or citations[0].get("row") is None):
            raise FinDataError("The cash register contains invalid or duplicate movement evidence.")
        seen.add(key)
    return records


def check_cross_border_transfers(
    bank_rows: list[dict[str, Any]], ownership: list[dict[str, Any]], settlements: list[dict[str, Any]], *,
    as_of: date, positive_means: str, date_format: str = "%Y-%m-%d", transfer_days: int = 7,
) -> dict[str, Any]:
    """Tie confirmed cross-entity or FX transfers without netting their currencies."""
    if transfer_days < 0:
        raise FinDataError("Use a nonnegative settlement window.")
    movements, blocked, gaps = _load_movements(bank_rows, as_of, date_format, positive_means, None)
    reversals = {(item.scope, item.field("reverses_movement_id")) for item in movements.values()
                 if item.field("reverses_movement_id")}
    owned: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in ownership:
        key = (_text(row, "entity_id"), _text(row, "bank_account_id"))
        if all(key):
            owned[key].append(row)

    def leg(row: dict[str, Any], side: str) -> tuple[Scope, str]:
        scoped = {key: row.get(f"{side}_{key}") for key in ("entity_id", "bank_account_id", "currency")}
        return _scope(scoped, None), _text(row, f"{side}_movement_id")

    seen, repeated = split_export_copies(settlements, "transfer_ref")
    if not movements:
        gaps.append(_gap("cross_border_transfer_no_posted_movements", "Supply original posted bank movements for the sending and receiving accounts.", []))
    if not owned:
        gaps.append(_gap("cross_border_transfer_no_account_ownership", "Supply account ownership evidence for the sending and receiving accounts.", []))
    if not seen:
        gaps.append(_gap("cross_border_transfer_no_confirmations", "Supply dated settlement confirmations with the linked movements and any FX and fees.", []))
    references = Counter(_text(row, "transfer_ref") for row in seen)
    reserved: Counter[tuple[Scope, str]] = Counter()
    requests = []
    for row in seen:
        try:
            out_key, in_key = leg(row, "from"), leg(row, "to")
        except FinDataError:
            gaps.append(_gap("cross_border_transfer_scope_missing", "Get the entities, accounts and currencies for both sides of the candidate transfer, with the dated confirmation.", [row]))
            continue
        reserved.update((out_key, in_key))
        requests.append((row, out_key, in_key))

    pairs = []
    for row, debit_key, credit_key in requests:
        ref = _text(row, "transfer_ref")
        debit, credit = movements.get(debit_key), movements.get(credit_key)
        debit_owners, credit_owners = owned[debit_key[0][:2]], owned[credit_key[0][:2]]
        if not ref or references[ref] != 1 or reserved[debit_key] != 1 or reserved[credit_key] != 1:
            gaps.append(_gap("cross_border_transfer_reused_reference", "Resolve the repeated confirmation or bank movement before pairing it.", [row]))
            continue
        if not debit or not credit or any(key[0] in blocked or key in reversals for key in (debit_key, credit_key)):
            gaps.append(_gap("cross_border_transfer_missing_posted_leg", "Get both original posted movements and any reversal before pairing the transfer.", [row]))
            continue
        if len(debit_owners) != 1 or len(credit_owners) != 1:
            gaps.append(_gap("cross_border_transfer_unverified_ownership", "Confirm each sending and receiving account owner.", [row]))
            continue
        debit_owner, credit_owner = debit_owners[0], credit_owners[0]
        group = _text(debit_owner, "group_id")
        same_entity = debit.scope[0] == credit.scope[0]
        if not same_entity and (not group or group != _text(credit_owner, "group_id")):
            gaps.append(_gap("cross_border_transfer_unverified_ownership", "Get evidence that both entities are within the reporting group.", [row, debit_owner, credit_owner]))
            continue
        evidence = [row, debit.row, credit.row, debit_owner, credit_owner]
        if not all(independent_record_sources(row, item.row) for item in (debit, credit)):
            gaps.append(_gap("cross_border_transfer_confirmation_needed", "Get a settlement confirmation independent of the posted statements.", evidence))
            continue
        from_currency, to_currency = debit.scope[2], credit.scope[2]
        try:
            settled = parse_date(row.get("settlement_date"), fmt=date_format)
            principal = parse_bank_amount(row.get("from_principal"), from_currency)
            send_fee = parse_bank_amount(row.get("from_fee"), from_currency)
            receive_fee = parse_bank_amount(row.get("to_fee"), to_currency)
            rate = Fraction(parse_decimal(row.get("fx_rate"), "fx_rate"))
            if principal <= 0 or send_fee < 0 or receive_fee < 0 or rate <= 0 or (from_currency == to_currency and rate != 1):
                raise FinDataError("Invalid settlement principal, FX quote or fee.")
        except (FinDataError, TypeError, ValueError):
            gaps.append(_gap("cross_border_transfer_terms_missing", "Get the dated settlement confirmation with source principal, destination units per source unit and both fees.", evidence))
            continue
        expected_credit = Fraction(quantize_money(principal * rate, to_currency)) - receive_fee
        if (
            settled > as_of or max(abs((item.posted - settled).days) for item in (debit, credit)) > transfer_days
            or (same_entity and from_currency == to_currency)
            or debit.field("counterparty_account_id") not in {"", credit.scope[1]}
            or credit.field("counterparty_account_id") not in {"", debit.scope[1]}
            or any(item.field("return_ref") or item.field("reverses_movement_id") for item in (debit, credit))
            or debit.cash != -(principal + send_fee) or credit.cash != expected_credit or expected_credit <= 0
        ):
            gaps.append(_gap("cross_border_transfer_amount_or_date_unresolved", "Reconcile the directions, posting dates, FX and fees before excluding these amounts from group spend.", evidence))
            continue
        pairs.append({
            "transfer_ref": ref, "group_id": group, "settlement_date": settled.isoformat(),
            "from_entity_id": debit.scope[0], "from_currency": from_currency, "from_movement_id": debit.movement_id,
            "from_principal": _money(principal, from_currency), "from_fee": _money(send_fee, from_currency),
            "to_entity_id": credit.scope[0], "to_currency": to_currency, "to_movement_id": credit.movement_id,
            "to_principal": _money(credit.cash + receive_fee, to_currency), "to_fee": _money(receive_fee, to_currency),
            "fx_rate": str(parse_decimal(row["fx_rate"], "fx_rate")),
            "citations": [make_citation(item) for item in evidence],
        })
    for movement_key, item in movements.items():
        if movement_key not in reserved and item.field("movement_kind").casefold() in _GROUP_TRANSFER_KINDS:
            gaps.append(_gap("cross_border_transfer_confirmation_needed", "Get a settlement confirmation and the other posted leg for this movement.", [item.row]))
    return make_check_result(
        check_name="cross_border_transfers", parameters={"as_of": as_of.isoformat(), "transfer_days": transfer_days},
        input_summary={"posted_rows": len(movements), "settlement_records": len(seen), "confirmed_pairs": len(pairs)},
        findings=[], lookalikes_filtered=[{"kind": "duplicate_settlement_export", "count": len(repeated)}] if repeated else [],
        coverage_limitations=gaps, untrusted_text_warnings=detect_prompt_injection_markers(bank_rows + ownership + settlements),
        extra={"cross_border_pairs": pairs},
    )


def forecast_movements(document: dict[str, Any]) -> list[dict[str, Any]]:
    history = []
    for row in register_movements(document):
        if row["account_type"] in ("bank", "overdraft") and row["classification"] != "internal_transfer":
            source = row["citations"][0]
            history.append({**row, "direction": "inflow" if parse_bank_amount(row["amount"], row["currency"]) >= 0 else "outflow",
                            "_source_file": source["file"], "_source_row": source["row"]})
    return history
