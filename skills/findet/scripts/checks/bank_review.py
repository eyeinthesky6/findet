"""Compare posted payments to dated bill terms and review monthly renewals."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from checks.bank_patterns import Movement, Scope, _gap, _money, _net_return, _scope, _text
from checks.bank_register import register_movements
from checks.bill_statement import check_bill_statements
from finmath import FinDataError, detect_prompt_injection_markers, make_check_result, make_citation, parse_date

MovementKey = tuple[Scope, str]


def _rate_index(
    terms: list[dict[str, Any]], issues: list[dict[str, Any]],
) -> dict[tuple[str, str, str, str, str], list[tuple[date, date, Fraction, dict[str, Any]]]]:
    index: dict[tuple[str, str, str, str, str], list[tuple[date, date, Fraction, dict[str, Any]]]] = defaultdict(list)
    for row in terms:
        key = tuple(_text(row, field) for field in ("entity_id", "currency", "payee", "charge_code", "basis"))
        entity, currency, payee, charge_code, basis = key
        try:
            start, end = (parse_date(row.get(field)) for field in ("effective_from", "effective_through"))
            if not all(key) or start > end or not _text(row, "terms_ref"):
                raise FinDataError("Expected one dated rate and comparable basis.")
            rate = parse_bank_amount(row.get("unit_rate"), currency)
        except (FinDataError, ValueError, TypeError):
            issues.append(_gap("bank_review_terms_unusable", "Get the dated tariff or agreement, charge code, units and applicable tax basis.", [row]))
            continue
        index[(entity, currency, payee, charge_code, basis)].append((start, end, rate, row))
    return index


def _bill_checks(
    payments: dict[MovementKey, Movement], bills: list[dict[str, Any]], terms: list[dict[str, Any]],
    issues: list[dict[str, Any]], as_of: date,
) -> list[dict[str, Any]]:
    by_bill: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in bills:
        by_bill[(_text(row, "entity_id"), _text(row, "bill_id"))].append(row)
    rate_index = _rate_index(terms, issues)
    payment_usage: Counter[MovementKey] = Counter()
    linked: dict[tuple[str, str], MovementKey] = {}
    for bill, lines in by_bill.items():
        try:
            keys = {(_scope(row, None), _text(row, "movement_id")) for row in lines}
            if len(keys) != 1 or not all(bill) or not next(iter(keys))[1]:
                raise FinDataError("Ambiguous bill payment.")
        except (FinDataError, ValueError, TypeError):
            issues.append(_gap("bank_review_bill_link_missing", "Identify the posted payment and its account for each bill line.", lines))
            continue
        key = next(iter(keys))
        linked[bill] = key
        payment_usage[key] += 1

    refund_by_original: dict[MovementKey, list[Movement]] = defaultdict(list)
    changes_by_original: dict[MovementKey, list[Movement]] = defaultdict(list)
    for item in payments.values():
        if original := item.field("reverses_movement_id"):
            changes_by_original[(item.scope, original)].append(item)
            if item.cash > 0 and item.field("movement_kind").casefold() in {"refund", "bill_overcharge_refund"}:
                refund_by_original[(item.scope, original)].append(item)
    checked = []
    for (entity, bill_id), key in sorted(linked.items()):
        lines = by_bill[(entity, bill_id)]
        payment = payments.get(key)
        if payment is None or payment.cash >= 0 or payment_usage[key] != 1:
            issues.append(_gap("bank_review_bill_payment_unmatched", f"Get a unique posted payment or allocation for bill {bill_id}.", lines))
            continue
        currency = key[0][2]
        actual = allowed = Fraction()
        ids: set[str] = set()
        evidence: list[dict[str, Any]] = [make_citation(payment.row)]
        try:
            if len({(_text(line, "payee"), _text(line, "bill_date")) for line in lines}) != 1:
                raise FinDataError("Use one payee and bill date per bill.")
            for line in lines:
                line_id = _text(line, "line_id")
                bill_day = parse_date(line.get("bill_date"))
                payee = _text(line, "payee")
                rate_key = (entity, currency, payee, _text(line, "charge_code"), _text(line, "basis"))
                rates = [entry for entry in rate_index[rate_key] if entry[0] <= bill_day <= entry[1]]
                if (not line_id or line_id in ids or bill_day > as_of or len(rates) != 1
                        or (payment.field("payee") and payment.field("payee") != payee)):
                    raise FinDataError("A line needs one dated rate and a unique ID under the same payee.")
                ids.add(line_id)
                quantity = _text(line, "quantity")
                if not quantity.isascii() or not quantity.isdecimal() or len(quantity) > 9 or int(quantity) < 1:
                    raise FinDataError("Use a positive whole number of comparable billed units.")
                actual += parse_bank_amount(line.get("billed_amount"), currency)
                allowed += rates[0][2] * int(quantity)
                evidence.extend((make_citation(line), make_citation(rates[0][3])))
        except (FinDataError, ValueError, TypeError):
            issues.append(_gap("bank_review_bill_terms_unverified",
                               f"Verify the itemized lines, quantities, date and unique effective terms for bill {bill_id}.", lines))
            continue
        if actual != -payment.cash:
            issues.append(_gap("bank_review_bill_total_unmatched", f"Explain the difference between bill {bill_id} and its posted debit.", [*lines, payment.row]))
            continue

        excess = max(actual - allowed, Fraction())
        refunds = refund_by_original.get(key, [])
        related = [*refunds, *(item for credit in refunds for item in changes_by_original[(credit.scope, credit.movement_id)])]
        refund = _net_return(related, payment) if related else Fraction()
        if refund is None or refund > actual:
            issues.append(_gap("bank_review_refund_unclear", f"Verify the posted refund and reversal chain for bill {bill_id}.", [item.row for item in related]))
            refund = None
        attributed = bool(refunds) and all(item.field("return_ref") == bill_id
                                          and item.field("movement_kind").casefold() == "bill_overcharge_refund" for item in refunds)
        estimated = max(excess - refund, Fraction()) if refund is not None and (not refunds or attributed) else None
        if refunds and not attributed and excess:
            issues.append(_gap("bank_review_refund_attribution_missing", f"Confirm whether the posted credits relate to the rate difference on bill {bill_id}.", [item.row for item in refunds]))
        if not excess:
            action = "The matched bill is within the supplied comparable terms."
        elif estimated is None:
            action = "Confirm what the refunds covered before requesting an amount."
        elif not estimated:
            action = "Keep the matched refund and its bill reference with the case."
        else:
            action = f"Ask the provider to review {_money(estimated, currency)} {currency} against the cited bill, paid debit and dated terms."
        draft = None
        if excess and estimated:
            draft = (f"Please review bill {bill_id} and payment reference {payment.movement_id}. The posted payment was "
                     f"{currency} {_money(actual, currency)}. The supplied itemized rates reconcile to {currency} {_money(allowed, currency)}. "
                     f"After any linked adjustment, the amount to review is {currency} {_money(estimated, currency)}. "
                     "Please confirm the applicable terms and provide a breakdown or credit reference.")
        checked.append({"bill_id": bill_id, "entity_id": entity, "bank_account_id": key[0][1], "movement_id": key[1],
                        "currency": currency, "billed_amount": _money(actual, currency),
                        "allowed_amount": _money(allowed, currency), "excess_amount": _money(excess, currency),
                        "linked_refund_amount": _money(refund, currency) if refund is not None and attributed else None,
                        "claim_candidate_amount": _money(estimated, currency) if estimated is not None and excess else None,
                        "action": action, "claim_draft": draft,
                        "citations": evidence + [make_citation(item.row) for item in related]})
    return checked


def _monthly_inventory(
    payments: dict[MovementKey, Movement], bills: list[dict[str, Any]], renewal_rows: list[dict[str, Any]],
    as_of: date, issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, bool], list[Movement]] = defaultdict(list)
    decisions: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    linked_bills = {((bill["entity_id"], bill["bank_account_id"], bill["currency"]), bill["movement_id"]): bill for bill in bills}
    for row in renewal_rows:
        key = (_text(row, "entity_id"), _text(row, "currency"), _text(row, "recurring_key"))
        if not all(key):
            issues.append(_gap("bank_review_renewal_scope_missing", "Identify the recurring charge and its currency before using renewal terms.", [row]))
        else:
            decisions[key].append(row)
    inventory = []
    for item in payments.values():
        if item.cash >= 0 or item.field("reverses_movement_id") or item.field("movement_kind").casefold() in {"refund", "reversal"}:
            continue
        mandate = item.field("recurring_key")
        if label := mandate or item.field("payee"):
            groups[(item.scope[0], item.scope[2], label, bool(mandate))].append(item)
    used = set()
    for (entity, currency, label, stable), entries in sorted(groups.items()):
        entries.sort(key=lambda item: (item.posted, item.scope, item.movement_id))
        decision_key = (entity, currency, label)
        options = decisions.get(decision_key, []) if stable else []
        action = "Confirm usage, renewal date and cancellation terms before proposing a change."
        savings = realized = None
        next_on = None
        refs: list[dict[str, Any]] = []
        if len(entries) < 3:
            continue
        observed = entries[-3:]
        if not all(24 <= (b.posted - a.posted).days <= 38 for a, b in zip(observed, observed[1:], strict=False)):
            continue
        if not options and (as_of - observed[-1].posted).days > 38:
            continue
        payees = {item.field("payee") for item in observed}
        merchant = next(iter(payees)) if len(payees) == 1 else ""
        if options:
            used.add(decision_key)
            decision = options[0]
            try:
                next_on = parse_date(decision.get("renewal_date"))
                change = parse_date(decision.get("change_effective_date")) if _text(decision, "change_effective_date") else None
                basis = [item for item in entries if not change or item.posted < change][-3:]
                periodic = len(basis) == 3 and all(24 <= (b.posted - a.posted).days <= 38 for a, b in zip(basis, basis[1:], strict=False))
                replacement = parse_bank_amount(decision.get("monthly_replacement"), currency)
                one_off = parse_bank_amount(decision.get("one_off_cost"), currency)
                if (len(options) != 1 or not _text(decision, "usage_ref") or not _text(decision, "terms_ref") or not periodic
                        or len({item.cash for item in basis}) != 1 or min(replacement, one_off) < 0
                        or _text(decision, "decision") not in {"cancel", "downgrade", "switch"}):
                    raise FinDataError("Need usage, dated terms and three comparable baseline charges.")
                savings = 12 * (-basis[-1].cash - replacement) - one_off
                if savings <= 0:
                    action = "The supplied alternative does not produce first-year savings."
                else:
                    action = (f"Review the proposed {_text(decision, 'decision')} for {merchant or label} before {next_on}. "
                              f"Estimated first-year savings are {currency} {_money(savings, currency)}.")
                refs = [make_citation(item.row) for item in basis] + [make_citation(decision)]
                if change and change <= as_of:
                    after = [item for item in entries if item.posted >= change
                             and item.movement_id == _text(decision, "after_movement_id")
                             and item.scope[1] == _text(decision, "after_bank_account_id")]
                    after_bill = linked_bills.get((after[0].scope, after[0].movement_id)) if len(after) == 1 else None
                    if (after_bill and _text(decision, "after_bill_ref") == after_bill["bill_id"]
                            and -after[0].cash == replacement and after[0].cash > basis[-1].cash):
                        realized = after[0].cash - basis[-1].cash
                        refs.extend(after_bill["citations"])
                        action = (f"The linked post-change bill and payment for {merchant or label} show a reduction of "
                                  f"{currency} {_money(realized, currency)} this month.")
                    else:
                        action = "Verify the next comparable bill and payment before recording realized savings."
            except (FinDataError, TypeError, ValueError):
                issues.append(_gap("bank_review_renewal_unverified", f"Verify usage, renewal terms and comparable monthly charges for {label}.", options))
        inventory.append({"recurring_key": label, "merchant": merchant or None, "currency": currency, "basis": "mandate" if stable else "payee lead",
                          "last_amount": _money(-observed[-1].cash, currency), "renewal_date": next_on.isoformat() if next_on else None,
                          "estimated_first_year_savings_amount": _money(savings, currency) if savings is not None and savings > 0 else None,
                          "observed_monthly_reduction_amount": _money(realized, currency) if realized is not None else None,
                          "action": action, "citations": refs or [make_citation(item.row) for item in observed]})
    for key in decisions.keys() - used:
        issues.append(_gap("bank_review_renewal_unlinked", f"Get qualifying monthly bank charges for {key[2]}.", decisions[key]))
    return inventory


def _duplicate_charges(payments: dict[MovementKey, Movement], bills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_bill: dict[tuple[str, str, str], list[Movement]] = defaultdict(list)
    linked_adjustments = {(item.scope, item.field("reverses_movement_id")) for item in payments.values() if item.field("reverses_movement_id")}
    for item in payments.values():
        if item.cash < 0 and (bill_id := item.field("bill_ref")):
            by_bill[(item.scope[0], item.scope[2], bill_id)].append(item)
    results = []
    for bill in bills:
        entity, bill_id, currency = bill["entity_id"], bill["bill_id"], bill["currency"]
        key = ((entity, bill["bank_account_id"], currency), bill["movement_id"])
        first = payments[key]
        if not (payee := first.field("payee")):
            continue
        extras = [item for item in by_bill[(entity, currency, bill_id)] if (item.scope, item.movement_id) != key
                  and item.field("payee") == payee and item.cash == first.cash]
        if not extras:
            continue
        refs = [first, *extras]
        has_adjustments = any((item.scope, item.movement_id) in linked_adjustments for item in refs)
        gross = -first.cash * len(extras)
        action = f"Compare the {len(refs)} distinct posted charges against the single bill {bill_id} and check provider payment history."
        if not has_adjustments:
            action += f" Possible duplicate charges total {currency} {_money(gross, currency)}."
        else:
            action += " Verify how the linked credits were applied before requesting a net amount."
        results.append({"bill_id": bill_id, "currency": currency,
                        "possible_duplicate_amount": _money(gross, currency) if not has_adjustments else None,
                        "action": action, "citations": bill["citations"] + [make_citation(item.row) for item in extras]})
    return results


def check_bank_review(
    document: dict[str, Any] | None, bills: list[dict[str, Any]], terms: list[dict[str, Any]], renewals: list[dict[str, Any]],
    invoice_summaries: list[dict[str, Any]] | None = None, *, review_date: date | None = None,
) -> dict[str, Any]:
    if document is None and (not invoice_summaries or review_date is None or bills or terms or renewals):
        raise FinDataError("Use a cash register for payment, rate or renewal checks, or supply invoice summaries and a review date.")
    records = register_movements(document) if document is not None else []
    as_of = parse_date(document["cash_register_review"]["as_of"]) if document is not None else review_date
    if as_of is None:
        raise FinDataError("A review date is required.")
    payments: dict[MovementKey, Movement] = {}
    for row in records:
        if row["classification"] != "posted_activity":
            continue
        scope = _scope(row, None)
        ref = _text(row, "movement_id")
        source = row["citations"][0]
        payments[(scope, ref)] = Movement(scope, ref, parse_date(row.get("date")), parse_bank_amount(row["amount"], scope[2]),
                                           {**row, "_source_file": source["file"], "_source_row": source["row"]})
    issues: list[dict[str, Any]] = []
    invoice_review = check_bill_statements(invoice_summaries or [], review_date or as_of, issues)
    linked = {tuple(_text(row, field) for field in ("entity_id", "bank_account_id", "currency", "movement_id")) for row in bills}
    fees = [
        {**payment.row, "bill_id": f"fee/{payment.scope[1]}/{payment.movement_id}", "line_id": "bank-fee",
         "bill_date": payment.posted.isoformat(), "charge_code": payment.field("fee_code"), "basis": payment.field("fee_basis"),
         "quantity": "1", "billed_amount": _money(-payment.cash, payment.scope[2])}
        for key, payment in payments.items()
        if payment.cash < 0 and payment.field("fee_code") and (*key[0], key[1]) not in linked
    ]
    bill_review = _bill_checks(payments, bills + fees, terms, issues, as_of)
    inventory = _monthly_inventory(payments, bill_review, renewals, as_of, issues)
    duplicates = _duplicate_charges(payments, bill_review)
    priority = [
        {"detail": item["action"], "citations": item["citations"]} for item in bill_review
        if parse_bank_amount(item["excess_amount"], item["currency"]) > 0
    ] + [{"detail": item["action"], "citations": item["citations"]} for item in duplicates]
    priority.extend({"detail": item["action"], "citations": item["citations"]}
                    for item in inventory if item["estimated_first_year_savings_amount"])
    priority.extend({"detail": card["action"], "citations": item["citations"]}
                    for item in invoice_review if (card := item.get("card_financing")) and card["action"])
    priority.extend({"detail": item["action"], "citations": item["citations"]}
                    for item in invoice_review if item["state"] == "explanation_needed" or item["provider_credit_amount"])
    if not priority:
        upcoming = sorted((item for item in invoice_review if item["possible_late_cost_amount"] and item["due_date"] >= (review_date or as_of).isoformat()),
                          key=lambda item: item["due_date"])
        priority.extend({"detail": item["action"], "citations": item["citations"]} for item in upcoming[:3])
    summary = {"bills_compared": len(bill_review), "monthly_charges": len(inventory), "actionable_items": len(priority),
               "invoice_summaries_checked": len(invoice_review),
               "invoice_differences": sum(item["state"] == "explanation_needed" for item in invoice_review),
               "register_coverage_checks": document["cash_register_review"]["coverage_checks"] if document is not None else None,
               "priority": priority[:3]}
    return make_check_result(check_name="bank_review", parameters={"as_of": as_of.isoformat()},
                             input_summary={key: summary[key] for key in ("bills_compared", "monthly_charges", "actionable_items")},
                             findings=[], lookalikes_filtered=[], coverage_limitations=issues,
                             untrusted_text_warnings=[*(document or {}).get("untrusted_text_warnings", []),
                                                      *detect_prompt_injection_markers(bills + terms + renewals + (invoice_summaries or []))],
                             extra={"bank_review_summary": summary, "bill_review": bill_review,
                                    "duplicate_charge_review": duplicates, "recurring_inventory": inventory, "invoice_summary_review": invoice_review})
