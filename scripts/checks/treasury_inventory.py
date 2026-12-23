"""Treasury, FX Revaluation, Inventory Obsolescence & Card-vs-Cash T&E Double-Dipping Checks."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any

from checks.expense_claims import check_expense_claim_support, expense_amount_samples
from checks.spend_channels import check_spend_channels
from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    require_amount_currency,
    resolve_currency,
)


def _expense_groups(
    rows: list[dict[str, Any]], home_currency: str, date_format: str,
) -> tuple[dict[tuple[str, date, str, Decimal], list[dict[str, Any]]], int]:
    groups: dict[tuple[str, date, str, Decimal], list[dict[str, Any]]] = defaultdict(list)
    invalid = 0
    for row in rows:
        employee = normalize_name(str(row.get("employee_id") or row.get("employee_name") or ""))
        try:
            posted = parse_date(row.get("date"), "expense_date", date_format)
            amount = parse_decimal(row.get("amount"), "expense_amount")
            currency = resolve_currency(row, home_currency)
            if not employee:
                raise FinDataError("Expense row needs an employee reference.")
        except FinDataError:
            invalid += 1
            continue
        if amount > 0:
            groups[(employee, posted, currency, amount)].append(row)
    return groups, invalid


def check_treasury_and_inventory(
    *,
    brs_items: list[dict[str, Any]] | None = None,
    fx_open_items: list[dict[str, Any]] | None = None,
    inventory_items: list[dict[str, Any]] | None = None,
    card_txns: list[dict[str, Any]] | None = None,
    reimbursements: list[dict[str, Any]] | None = None,
    petty_cash: list[dict[str, Any]] | None = None,
    bank_charges: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    home_currency: str = "",
    stale_cheque_days: int = 90,
    stale_deposit_days: int = 15,
    slow_inventory_days: int = 180,
    tolerance: Decimal = Decimal("1.00"),
    date_format: str = "%Y-%m-%d",
    expense_samples: int = 0,
) -> dict[str, Any]:
    """Run BRS stale items, FX revaluation, slow-moving/NRV inventory, and T&E card-vs-cash double-dip checks."""
    if not any((brs_items, fx_open_items, inventory_items, card_txns, reimbursements, petty_cash, bank_charges)):
        raise FinDataError("Supply at least one input for treasury-audit.")
    if expense_samples < 0:
        raise FinDataError("Expense samples must be non-negative.")
    if not home_currency:
        if fx_open_items:
            raise FinDataError("Give the home currency with --default-currency. Foreign balances cannot be valued without it.")
        # Every row keeps its own currency. Rows without one borrow it only if the records use a single currency.
        stated = {str(row.get("currency") or "").strip().upper() for group in (brs_items, inventory_items, card_txns, reimbursements, petty_cash, bank_charges)
                  for row in group or []} - {""}
        home_currency = stated.pop() if len(stated) == 1 else "UNSPECIFIED"
    home_currency = resolve_currency({}, home_currency)

    all_rows = (brs_items or []) + (fx_open_items or []) + (inventory_items or []) + (card_txns or []) + (reimbursements or [])
    all_rows += (petty_cash or []) + (bank_charges or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    as_dt = parse_date(as_of_date, fmt=date_format, field_name="as_of_date") if as_of_date else None
    if (brs_items or any(row.get("last_movement_date") for row in inventory_items or [])) and as_dt is None:
        coverage.append({"kind": "treasury_ageing_date_missing", "detail": "Supply an as-of date for bank reconciliation and inventory ageing."})

    # 1. BRS Stale Cheques & Deposits-in-Transit
    if brs_items and as_dt:
        invalid_brs = 0
        for brow in brs_items:
            raw_dt = brow.get("date") or brow.get("issue_date")
            try:
                bdt = parse_date(raw_dt, fmt=date_format, field_name="brs_date")
                amt = parse_decimal(brow.get("amount"), "amount")
                currency = resolve_currency(brow, home_currency)
            except FinDataError:
                invalid_brs += 1
                continue
            age = (as_dt - bdt).days
            btype = str(brow.get("item_type") or brow.get("type") or "").strip().lower()
            is_dep = "deposit" in btype or "receipt" in btype
            limit = stale_deposit_days if is_dep else stale_cheque_days
            if age > limit:
                reported_amount = fmt_report_amount(amt, currency)
                findings.append({
                    "kind": "brs_stale_cheque_or_deposit",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(abs(amt), currency),
                    "age_days": age,
                    "calculation": f"BRS {'deposit-in-transit' if is_dep else 'unpresented cheque'} ({reported_amount}) is {age}d old (limit {limit}d).",
                    "innocent_alternatives": ["Cheque re-validated or bank clearing delay across quarter-end."],
                    "citations": [make_citation(brow, f"stale BRS {age}d")],
                })

        if invalid_brs:
            coverage.append({"kind": "brs_inputs_invalid", "count": invalid_brs,
                             "detail": "Supply valid dates, amounts, and currencies for the excluded bank reconciliation rows."})

    # 2. Month-End FX Revaluation (Ind AS 21 / AS 11)
    unresolved_fx_rows = 0
    booked_fields = ("booked_home_amount", "inr_amount", "home_amount") if home_currency == "INR" else ("booked_home_amount", "home_amount")
    for frow in (fx_open_items or []):
        try:
            fc_amt = parse_decimal(first_supplied(frow, "fc_amount", "foreign_amount"), "fc_amount")
            booked_raw = first_supplied(frow, *booked_fields)
            if resolve_currency({"amount": booked_raw}, home_currency) != home_currency:
                raise FinDataError("Booked amount must be in the home currency.")
            booked_home = parse_decimal(booked_raw, "booked_home_amount")
            closing_rate = parse_decimal(frow.get("closing_rate"), "closing_rate") if fc_amt else Decimal(0)
            if fc_amt and closing_rate <= 0:
                raise FinDataError("A nonzero foreign balance needs a positive closing rate.")
        except FinDataError:
            unresolved_fx_rows += 1
            continue
        booked_home = quantize_money(booked_home, home_currency)
        expected_home = quantize_money(Fraction(fc_amt) * Fraction(closing_rate), home_currency)
        diff = abs(expected_home - booked_home)
        if diff > tolerance:
            basis = f"{fc_amt} @ {closing_rate}" if fc_amt else "zero foreign balance"
            impact = fmt_report_amount(diff, home_currency)
            findings.append({
                "kind": "fx_revaluation_missing_or_mismatch",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": home_currency,
                "excess_amount": impact,
                "calculation": f"FX item ({basis}) values at {expected_home:f} {home_currency} with {booked_home:f} booked (diff {impact}).",
                "innocent_alternatives": ["Hedged forward contract rate or a pending accounting adjustment."],
                "citations": [make_citation(frow, f"FX reval diff {impact}")],
            })

    if unresolved_fx_rows:
        coverage.append({"kind": "fx_revaluation_inputs_missing", "count": unresolved_fx_rows,
                         "detail": f"Supply foreign balances, positive closing rates for open positions, and booked amounts in {home_currency}."})

    # 3. Inventory Obsolescence & NRV Write-Down
    missing_nrv = 0
    unclear_cost = 0
    valued = 0
    for irow in (inventory_items or []):
        currency = resolve_currency(irow, home_currency)
        raw_cost = first_supplied(irow, "carrying_cost", "book_value", "amount")
        raw_nrv = first_supplied(irow, "nrv", "net_realizable_value")
        require_amount_currency(raw_cost, currency, "carrying_cost")
        require_amount_currency(raw_nrv, currency, "nrv")
        carrying = parse_optional_decimal(raw_cost, "carrying_cost")
        nrv = parse_optional_decimal(raw_nrv, "nrv")
        if raw_cost is None or carrying < 0:
            unclear_cost += 1
        elif raw_nrv is None or nrv < 0:
            missing_nrv += 1
        else:
            valued += 1
        if raw_nrv is not None and nrv >= 0 and carrying > nrv + tolerance:
            write_down = fmt_report_amount(carrying - nrv, currency)
            cost_text = fmt_report_amount(carrying, currency)
            nrv_text = fmt_report_amount(nrv, currency)
            findings.append({
                "kind": "slow_moving_or_obsolete_inventory",
                "status": "verified_discrepancy",
                "severity": "high",
                "sku": str(irow.get("sku") or irow.get("item_name") or ""),
                "currency": currency,
                "excess_amount": write_down,
                "calculation": f"Inventory '{irow.get('sku') or irow.get('item_name')}' carrying cost ({cost_text}) exceeds NRV ({nrv_text}) by {write_down}.",
                "innocent_alternatives": ["Firm sales order already locked at contracted price above NRV."],
                "citations": [make_citation(irow, f"NRV shortfall {write_down}")],
            })
        elif as_dt and irow.get("last_movement_date"):
            m_dt = parse_date(irow["last_movement_date"], fmt=date_format, field_name="last_movement_date")
            idle_days = (as_dt - m_dt).days
            if idle_days > slow_inventory_days and carrying > tolerance:
                currency = resolve_currency(irow, home_currency)
                cost_text = fmt_report_amount(carrying, currency)
                findings.append({
                    "kind": "slow_moving_or_obsolete_inventory",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "sku": str(irow.get("sku") or irow.get("item_name") or ""),
                    "currency": currency,
                    "excess_amount": cost_text,
                    "idle_days": idle_days,
                    "calculation": f"Inventory '{irow.get('sku') or irow.get('item_name')}' ({cost_text}) has zero movement for {idle_days}d (>{slow_inventory_days}d).",
                    "innocent_alternatives": ["Strategic safety stock or seasonal spare parts."],
                    "citations": [make_citation(irow, f"idle inventory {idle_days}d")],
                })

    if unclear_cost:
        coverage.append({"kind": "inventory_cost_unconfirmed", "count": unclear_cost,
                         "detail": "Confirm missing or negative inventory costs before comparing stock values."})
    if missing_nrv:
        coverage.append({"kind": "inventory_nrv_missing", "count": missing_nrv,
                         "detail": "Confirm missing or negative net realizable values before comparing stock values."})

    # 4. Corporate Card vs Out-of-Pocket Cash T&E Double-Dipping
    if card_txns and reimbursements:
        cards, invalid_cards = _expense_groups(card_txns, home_currency, date_format)
        claims, invalid_claims = _expense_groups(reimbursements, home_currency, date_format)
        if invalid_cards or invalid_claims:
            coverage.append({"kind": "expense_inputs_invalid", "count": invalid_cards + invalid_claims,
                             "detail": "Supply employee references, valid dates, amounts, and currencies for the excluded expense rows."})
        for key in sorted(cards.keys() & claims.keys()):
            employee, posted, currency, amount = key
            amount_text = fmt_report_amount(amount, currency)
            findings.append({
                "kind": "duplicate_card_and_cash_expense_claim",
                "status": "unexplained_anomaly",
                "severity": "medium",
                "employee": employee,
                "currency": currency,
                "excess_amount": None,
                "calculation": f"{len(claims[key])} cash claim(s) and {len(cards[key])} corporate card charge(s) for '{employee}' show {currency} {amount_text} on {posted}. A receipt or linked transaction is needed to establish a duplicate expense.",
                "innocent_alternatives": ["Separate identical-fare trips on the same day or a reversed card charge."],
                "citations": [make_citation(row, "cash claim") for row in claims[key]]
                + [make_citation(row, "corporate card") for row in cards[key]],
            })

    expense_counts: dict[str, int] = {}
    if reimbursements:
        expense_findings, expense_coverage, expense_counts = check_expense_claim_support(reimbursements, home_currency, date_format)
        findings.extend(expense_findings)
        coverage.extend(expense_coverage)
        if not card_txns:
            coverage.append({
                "kind": "expense_card_data_missing",
                "detail": "Supply company card transactions to check whether reimbursed expenses were also paid by card.",
            })

    extra = {}
    if expense_samples:
        extra["expense_amount_samples"] = expense_amount_samples(reimbursements or [], home_currency, date_format, expense_samples)
    if card_txns or petty_cash or bank_charges:
        channel_findings, channel_coverage, channel_summary = check_spend_channels(
            card_txns or [], petty_cash or [], bank_charges or [], home_currency, date_format,
        )
        findings.extend(channel_findings)
        coverage.extend(channel_coverage)
        extra.update(channel_summary)

    return make_check_result(
        check_name="treasury_audit",
        parameters={"home_currency": home_currency, "stale_cheque_days": stale_cheque_days, "stale_deposit_days": stale_deposit_days, "slow_inventory_days": slow_inventory_days},
        input_summary={
            "brs_rows": len(brs_items or []), "fx_rows": len(fx_open_items or []),
            "inventory_rows": len(inventory_items or []), "inventory_values_compared": valued, "card_rows": len(card_txns or []),
            "reimbursement_rows": len(reimbursements or []), "petty_cash_rows": len(petty_cash or []),
            "bank_fee_rows": len(bank_charges or []), **expense_counts,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
        extra=extra or None,
    )
