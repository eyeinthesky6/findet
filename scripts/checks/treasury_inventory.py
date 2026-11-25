"""Treasury, FX Revaluation, Inventory Obsolescence & Card-vs-Cash T&E Double-Dipping Checks."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_money,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    resolve_currency,
)


def check_treasury_and_inventory(
    *,
    brs_items: list[dict[str, Any]] | None = None,
    fx_open_items: list[dict[str, Any]] | None = None,
    inventory_items: list[dict[str, Any]] | None = None,
    card_txns: list[dict[str, Any]] | None = None,
    reimbursements: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    home_currency: str = "INR",
    stale_cheque_days: int = 90,
    stale_deposit_days: int = 15,
    slow_inventory_days: int = 180,
    tolerance: Decimal = Decimal("1.00"),
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run BRS stale items, FX revaluation, slow-moving/NRV inventory, and T&E card-vs-cash double-dip checks."""
    if not any((brs_items, fx_open_items, inventory_items, card_txns, reimbursements)):
        raise FinDataError("Supply at least one input for treasury-audit.")

    all_rows = (brs_items or []) + (fx_open_items or []) + (inventory_items or []) + (card_txns or []) + (reimbursements or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    as_dt = parse_date(as_of_date, fmt=date_format, field_name="as_of_date") if as_of_date else None
    if (brs_items or any(row.get("last_movement_date") for row in inventory_items or [])) and as_dt is None:
        coverage.append({"kind": "treasury_ageing_date_missing", "detail": "Supply an as-of date for bank reconciliation and inventory ageing."})

    # 1. BRS Stale Cheques & Deposits-in-Transit
    if brs_items and as_dt:
        for brow in brs_items:
            raw_dt = brow.get("date") or brow.get("issue_date")
            if not raw_dt:
                continue
            bdt = parse_date(raw_dt, fmt=date_format, field_name="brs_date")
            age = (as_dt - bdt).days
            btype = str(brow.get("item_type") or brow.get("type") or "").strip().lower()
            amt = parse_optional_decimal(brow.get("amount"), "amount", Decimal("0"))
            is_dep = "deposit" in btype or "receipt" in btype
            limit = stale_deposit_days if is_dep else stale_cheque_days
            if age > limit:
                findings.append({
                    "kind": "brs_stale_cheque_or_deposit",
                    "status": "verified_discrepancy",
                    "severity": "medium",
                    "currency": resolve_currency(brow, home_currency),
                    "excess_amount": str(quantize_money(amt)),
                    "age_days": age,
                    "calculation": f"BRS {'deposit-in-transit' if is_dep else 'unpresented cheque'} ({fmt_money(amt)}) is {age}d old (limit {limit}d).",
                    "innocent_alternatives": ["Cheque re-validated or bank clearing delay across quarter-end."],
                    "citations": [make_citation(brow, f"stale BRS {age}d")],
                })

    # 2. Month-End FX Revaluation (Ind AS 21 / AS 11)
    unresolved_fx_rows = 0
    for frow in (fx_open_items or []):
        raw_foreign = first_supplied(frow, "fc_amount", "foreign_amount")
        raw_booked = first_supplied(frow, "booked_home_amount", "inr_amount", "home_amount")
        fc_amt = parse_optional_decimal(raw_foreign, "fc_amount")
        closing_rate = parse_optional_decimal(frow.get("closing_rate"), "closing_rate")
        if raw_foreign is None or (fc_amt != 0 and (closing_rate <= 0 or raw_booked is None)):
            unresolved_fx_rows += 1
            continue
        booked_home = parse_optional_decimal(raw_booked, "booked_home_amount")
        if fc_amt != Decimal("0"):
            expected_home = fc_amt * closing_rate
            diff = expected_home - booked_home
            if abs(diff) > tolerance:
                findings.append({
                    "kind": "fx_revaluation_missing_or_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": home_currency,
                    "excess_amount": str(quantize_money(abs(diff))),
                    "calculation": f"FX item ({fc_amt} @ {closing_rate}) should value at {fmt_money(expected_home)} {home_currency} vs. booked {fmt_money(booked_home)} (diff {fmt_money(abs(diff))}).",
                    "innocent_alternatives": ["Hedged forward contract rate applied per AS 30 / Ind AS 109."],
                    "citations": [make_citation(frow, f"FX reval diff {fmt_money(abs(diff))}")],
                })

    if unresolved_fx_rows:
        coverage.append({"kind": "fx_revaluation_inputs_missing", "count": unresolved_fx_rows, "detail": "Supply foreign amounts, positive closing rates and explicit booked amounts before verifying revaluation."})

    # 3. Inventory Obsolescence & NRV Write-Down
    missing_nrv = 0
    for irow in (inventory_items or []):
        carrying = parse_optional_decimal(first_supplied(irow, "carrying_cost", "book_value", "amount"), "carrying_cost")
        raw_nrv = first_supplied(irow, "nrv", "net_realizable_value")
        nrv = parse_optional_decimal(raw_nrv, "nrv")
        if raw_nrv is None and carrying > tolerance:
            missing_nrv += 1
        if raw_nrv is not None and nrv >= 0 and carrying > nrv + tolerance:
            write_down = carrying - nrv
            findings.append({
                "kind": "slow_moving_or_obsolete_inventory",
                "status": "verified_discrepancy",
                "severity": "high",
                "sku": str(irow.get("sku") or irow.get("item_name") or ""),
                "currency": resolve_currency(irow, home_currency),
                "excess_amount": str(quantize_money(write_down)),
                "calculation": f"Inventory '{irow.get('sku') or irow.get('item_name')}' carrying cost ({fmt_money(carrying)}) exceeds NRV ({fmt_money(nrv)}); write-down needed = {fmt_money(write_down)}.",
                "innocent_alternatives": ["Firm sales order already locked at contracted price above NRV."],
                "citations": [make_citation(irow, f"NRV shortfall {fmt_money(write_down)}")],
            })
        elif as_dt and irow.get("last_movement_date"):
            m_dt = parse_date(irow["last_movement_date"], fmt=date_format, field_name="last_movement_date")
            idle_days = (as_dt - m_dt).days
            if idle_days > slow_inventory_days and carrying > tolerance:
                findings.append({
                    "kind": "slow_moving_or_obsolete_inventory",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "sku": str(irow.get("sku") or irow.get("item_name") or ""),
                    "currency": resolve_currency(irow, home_currency),
                    "excess_amount": str(quantize_money(carrying)),
                    "idle_days": idle_days,
                    "calculation": f"Inventory '{irow.get('sku') or irow.get('item_name')}' ({fmt_money(carrying)}) has zero movement for {idle_days}d (>{slow_inventory_days}d).",
                    "innocent_alternatives": ["Strategic safety stock or seasonal spare parts."],
                    "citations": [make_citation(irow, f"idle inventory {idle_days}d")],
                })

    if missing_nrv:
        coverage.append({"kind": "inventory_nrv_missing", "count": missing_nrv, "detail": "Supply net realizable values for inventory with a carrying value to complete the valuation check."})

    # 4. Corporate Card vs Out-of-Pocket Cash T&E Double-Dipping
    if card_txns and reimbursements:
        card_idx: dict[tuple[str, str, str, Decimal], list[dict[str, Any]]] = defaultdict(list)
        for crow in card_txns:
            emp = normalize_name(str(crow.get("employee_id") or crow.get("employee_name") or ""))
            dt = str(crow.get("date") or "").strip()
            card_amount = quantize_money(parse_optional_decimal(crow.get("amount"), "amount", Decimal("0")))
            if emp and dt and card_amount > Decimal("0"):
                card_idx[(emp, dt, resolve_currency(crow, home_currency), card_amount)].append(crow)
        for rrow in reimbursements:
            emp = normalize_name(str(rrow.get("employee_id") or rrow.get("employee_name") or ""))
            dt = str(rrow.get("date") or "").strip()
            claim_amount = quantize_money(parse_optional_decimal(rrow.get("amount"), "amount", Decimal("0")))
            claim_currency = resolve_currency(rrow, home_currency)
            card_ref = (emp, dt, claim_currency, claim_amount)
            if card_ref in card_idx:
                findings.append({
                    "kind": "duplicate_card_and_cash_expense_claim",
                    "status": "corroborated_suspicion",
                    "severity": "high",
                    "employee": emp,
                    "currency": claim_currency,
                    "excess_amount": fmt_money(claim_amount),
                    "calculation": f"Employee '{emp}' claimed cash reimbursement of {fmt_money(claim_amount)} on {dt} matching a corporate card charge.",
                    "innocent_alternatives": ["Two separate identical-fare trips on the same day or reversed card charge."],
                    "citations": [make_citation(rrow, "cash claim"), make_citation(card_idx[card_ref][0], "corporate card")],
                })

    return make_check_result(
        check_name="treasury_audit",
        parameters={"home_currency": home_currency, "stale_cheque_days": stale_cheque_days, "stale_deposit_days": stale_deposit_days, "slow_inventory_days": slow_inventory_days},
        input_summary={"brs_rows": len(brs_items or []), "fx_rows": len(fx_open_items or []), "inventory_rows": len(inventory_items or []), "card_rows": len(card_txns or []), "reimbursement_rows": len(reimbursements or [])},
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
