"""V1.6-C FP&A, Budget-vs-Actuals (Price/Volume/Mix), Deferred Revenue Cutoff & Marketplace Tie-Out."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    material_floor,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
    resolve_currency,
)


_BATCH_FIELDS = ("settlement_batch_id", "batch_id")


def _acct_key(row: dict[str, Any]) -> str:
    return normalize_name(str(row.get("account_name") or row.get("category") or row.get("sku") or row.get("item") or "UNKNOWN"))


def costs_shown_negative(values: list[Decimal]) -> tuple[bool, bool]:
    """Tell whether a cost column is written with minus signs, and whether its signs are mixed.

    Occasional credits in a column of positive costs keep their usual meaning.
    """
    below, above = sum(value < 0 for value in values), sum(value > 0 for value in values)
    total = sum(values, Decimal("0"))
    return total < 0 and below > above, total < 0 and above > 0


def _settlement_groups(
    rows: list[dict[str, Any]], fields: tuple[str, ...],
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unresolved = 0
    for row in rows:
        keys = {str(row[field]).strip() for field in fields if first_supplied(row, field) is not None}
        if len(keys) == 1:
            groups[next(iter(keys))].append(row)
        else:
            unresolved += 1
    return groups, unresolved


_HOLD_FIELDS = {"chargebacks": ("chargebacks", "chargeback"), "held": ("reserve_held",), "released": ("reserve_released",)}


def _holds(order_rows: list[dict[str, Any]], settlement_rows: list[dict[str, Any]]) -> dict[str, tuple[Decimal, list[dict[str, Any]]]]:
    """Chargebacks and reserve movements for one payout, read from the payout file, or from the orders when only they show them."""
    amounts: dict[str, tuple[Decimal, list[dict[str, Any]]]] = {}
    for name, fields in _HOLD_FIELDS.items():
        for rows in (settlement_rows, order_rows):
            stated = [(row, parse_optional_decimal(value, name)) for row in rows if (value := first_supplied(row, *fields)) is not None]
            if stated:
                # A column written with minus signs says the same thing as one without them.
                total = sum((amount for _, amount in stated), Decimal("0"))
                amounts[name] = -total if costs_shown_negative([amount for _, amount in stated])[0] else total, [row for row, amount in stated if amount]
                break
    return amounts


def _check_marketplace_settlements(
    orders: list[dict[str, Any]], settlements: list[dict[str, Any]], currency: str, tolerance: Decimal,
    coverage: list[dict[str, Any]], reserves: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not orders or not settlements:
        coverage.append({"kind": "marketplace_settlement_input_missing", "detail": "Supply both order and settlement rows to compare amounts."})
        return []

    # Batch and payout IDs can both be present and identify different levels.
    # Prefer batch scope when the two exports share that field.
    shared_fields = []
    declared_fields = []
    for scheme in (_BATCH_FIELDS, ("payout_id",), ("settlement_id",)):
        order_ids = any(first_supplied(row, *scheme) is not None for row in orders)
        settlement_ids = any(first_supplied(row, *scheme) is not None for row in settlements)
        if order_ids and settlement_ids:
            shared_fields.append(scheme)
        if order_ids or (settlement_ids and scheme != ("settlement_id",)):
            declared_fields.append(scheme)
    groups = shared_fields or declared_fields
    unresolved = False
    if groups:
        fields = groups[0]
        order_groups, unmatched_orders = _settlement_groups(orders, fields)
        settlement_groups, unmatched_settlements = _settlement_groups(settlements, fields)
        missing_settlement_batches = sorted(order_groups.keys() - settlement_groups.keys())
        missing_order_batches = sorted(settlement_groups.keys() - order_groups.keys())
        unresolved = bool(unmatched_orders or unmatched_settlements)
        if unresolved or missing_settlement_batches or missing_order_batches:
            coverage.append({
                "kind": "marketplace_settlement_batch_unresolved",
                "detail": "Some rows lack an unambiguous batch identifier or a matching batch in the other export. Those rows were excluded from the batch comparison.",
                "unassigned_order_rows": unmatched_orders,
                "unassigned_settlement_rows": unmatched_settlements,
                "batches_without_settlements": missing_settlement_batches,
                "batches_without_orders": missing_order_batches,
            })
    else:
        ids, unassigned = _settlement_groups(settlements, ("settlement_id",))
        if len(settlements) > 1 and (len(ids) != 1 or unassigned):
            coverage.append({
                "kind": "marketplace_settlement_batch_unresolved",
                "detail": "The multiple settlement rows could not be assigned to a single payout. Supply a common batch identifier on both exports.",
            })
            return []
        coverage.append({
            "kind": "marketplace_settlement_scope_unverified",
            "detail": "Compared the uploaded totals against one settlement scope. Confirm both uploads cover that payout or supply a common batch identifier.",
        })
        order_groups, settlement_groups = {"": orders}, {"": settlements}

    # Exports write refunds and fees as positive costs or as negative movements. Read each column one way.
    returns_fields = ("returns", "rto_amount", "refund_amount")
    fee_fields = ("commission", "platform_fee", "fee")
    signs: dict[tuple[str, ...], int] = {}
    signs_mixed = False
    for label, deduction_fields in (("Refunds", returns_fields), ("Fees", fee_fields)):
        reversed_sign, mixed = costs_shown_negative(
            [parse_optional_decimal(first_supplied(row, *deduction_fields), label) for row in orders])
        signs[deduction_fields] = -1 if reversed_sign else 1
        signs_mixed = signs_mixed or mixed
        if reversed_sign or mixed:
            coverage.append({
                "kind": "marketplace_deduction_sign_mixed" if mixed else "marketplace_deduction_shown_negative",
                "detail": (f"{label} have both plus and minus signs. Confirm which ones reduce the payout." if mixed else
                           f"{label} are written as negative amounts and are deducted from sales. Confirm that they are not credits to you."),
            })

    findings = []
    for batch in sorted(order_groups.keys() & settlement_groups.keys()):
        order_rows = order_groups[batch]
        settlement_rows = settlement_groups[batch]
        gross_fields = ("gmv", "order_amount", "amount")
        settled_fields = ("net_settlement", "settled_amount", "amount")
        if any(first_supplied(row, *gross_fields) is None for row in order_rows) or any(first_supplied(row, *settled_fields) is None for row in settlement_rows):
            coverage.append({
                "kind": "marketplace_settlement_amount_missing",
                "batch_id": batch or None,
                "detail": "A compared batch has missing order or settlement amounts. Provide explicit amounts, including zero where applicable.",
            })
            continue
        gross = sum((parse_optional_decimal(first_supplied(row, *gross_fields), "gmv") for row in order_rows), Decimal("0"))
        returns = signs[returns_fields] * sum((parse_optional_decimal(first_supplied(row, *returns_fields), "returns") for row in order_rows), Decimal("0"))
        fees = signs[fee_fields] * sum((parse_optional_decimal(first_supplied(row, *fee_fields), "fee") for row in order_rows), Decimal("0"))
        settled = sum((parse_optional_decimal(first_supplied(row, *settled_fields), "net_settlement") for row in settlement_rows), Decimal("0"))
        holds = _holds(order_rows, settlement_rows)
        chargebacks, held, released = (holds.get(name, (Decimal("0"), []))[0] for name in _HOLD_FIELDS)
        expected = gross - returns - fees - chargebacks - held + released
        shortfall = expected - settled
        if holds:
            reserves.append({
                "batch_id": batch or None, "currency": currency,
                "chargebacks": fmt_report_amount(chargebacks, currency),
                "held_expected_later": fmt_report_amount(held, currency),
                "released_from_earlier": fmt_report_amount(released, currency),
                "unexplained": fmt_report_amount(shortfall, currency),
                "detail": (f"{fmt_report_amount(held, currency)} is held by the marketplace and expected later. "
                           f"{fmt_report_amount(abs(shortfall), currency)} is unexplained. Check the release date of the held amount against the marketplace terms."),
                "citations": [make_citation(row, "Chargeback or reserve") for row in {id(row): row for _, rows in holds.values() for row in rows}.values()],
            })
        if abs(shortfall) <= tolerance or (shortfall < 0 and not batch):
            continue
        direction = "shortfall" if shortfall > 0 else "over-settlement"
        scope = f"Marketplace batch '{batch}'" if batch else "Marketplace uploaded totals"
        findings.append({
            "kind": "marketplace_settlement_leakage" if shortfall > 0 else "marketplace_settlement_overage",
            "status": "verified_discrepancy" if batch and not unresolved and not signs_mixed else "unexplained_anomaly",
            "severity": "high",
            "batch_id": batch or None,
            "currency": currency,
            "excess_amount": fmt_report_amount(abs(shortfall), currency),
            "expected_net": fmt_report_amount(expected, currency),
            "actual_settled": fmt_report_amount(settled, currency),
            "calculation": (
                f"{scope} expected net ({fmt_report_amount(expected, currency)} = GMV {fmt_report_amount(gross, currency)} - "
                f"Returns/RTO {fmt_report_amount(returns, currency)} - Fees {fmt_report_amount(fees, currency)}"
                + (f" - Chargebacks {fmt_report_amount(chargebacks, currency)}" if "chargebacks" in holds else "")
                + (f" - Reserve held {fmt_report_amount(held, currency)}" if "held" in holds else "")
                + (f" + Reserve released {fmt_report_amount(released, currency)}" if "released" in holds else "")
                + ") "
                f"vs. actual settled {fmt_report_amount(settled, currency)}. "
                f"The recorded {direction} is {fmt_report_amount(abs(shortfall), currency)}."
                + (f" The {fmt_report_amount(held, currency)} held in reserve is expected later and is not part of it." if held else "")
            ),
            **({"held_expected_later": fmt_report_amount(held, currency)} if "held" in holds else {}),
            "innocent_alternatives": [("Ad-spend deduction" if "held" in holds else "Rolling reserve holdback, ad-spend deduction") + ", an incomplete export, or an unmapped COD payout."],
            "citations": [make_citation(row, "Order amount and deductions") for row in order_rows]
            + [make_citation(row, "Net settlement") for row in settlement_rows],
        })
    return findings


def _drivers(budget: dict[str, Any], actual: dict[str, Any], currency: str) -> tuple[dict[str, str], str]:
    """Reprice actual quantities at budget rates before attributing any change to price."""
    rows = budget["rows"] + actual["rows"]
    if budget["missing_amount"] or actual["missing_amount"]:
        return {}, "Confirm all amounts before attributing the variance."
    units = {str(first_supplied(row, "unit_of_measure", "uom", "unit") or "").strip().casefold() for row in rows}
    if len(units) != 1:
        return {}, "Confirm a common quantity unit for every budget and actual row."
    identity = next((field for field in ("sku", "product_id", "item")
                     if any(first_supplied(row, field) is not None for row in rows)), None)
    groups: list[dict[str, tuple[Fraction, Fraction]]] = []
    for side, amount_key in ((budget, "budget_amount"), (actual, "actual_amount")):
        group: dict[str, tuple[Fraction, Fraction]] = {}
        for row in side["rows"]:
            item = first_supplied(row, identity) if identity else "aggregate"
            if item is None:
                return {}, "Confirm each product identifier on both sides before separating price and mix."
            key = str(item).strip()
            amount, qty = group.get(key, (Fraction(0), Fraction(0)))
            units_sold = Fraction(parse_optional_decimal(first_supplied(row, "qty", "quantity", "units"), "qty"))
            if units_sold <= 0:
                return {}, "Separate returns and adjustments before comparing unit amounts."
            value = Fraction(parse_optional_decimal(first_supplied(row, "amount", amount_key), amount_key))
            group[key] = (amount + value, qty + units_sold)
        groups.append(group)
    plan, observed = groups
    if plan.keys() != observed.keys() or (len(plan) > 1 and "" in units):
        return {}, "Match the product set and confirm a common quantity unit before attributing the variance."
    base = Fraction(budget["amt"])
    scaled = base * Fraction(actual["qty"]) / Fraction(budget["qty"])
    repriced = sum((amount * observed[k][1] / qty for k, (amount, qty) in plan.items()), Fraction(0))
    # Round cumulative steps so the three displayed amounts sum to the displayed signed difference.
    volume = quantize_money(scaled - base, currency)
    quantity = quantize_money(repriced - base, currency)
    delta = quantize_money(Fraction(actual["amt"]) - base, currency)
    drivers = {"volume": fmt_report_amount(volume, currency), "price": fmt_report_amount(delta - quantity, currency),
               "basis": "matched_products" if identity else "average_unit_amount"}
    if len(plan) > 1:
        drivers["mix"] = fmt_report_amount(quantity - volume, currency)
    return drivers, ""


def check_fpa_and_marketplace(
    *,
    budget: list[dict[str, Any]] | None = None,
    actual: list[dict[str, Any]] | None = None,
    contracts: list[dict[str, Any]] | None = None,
    marketplace_orders: list[dict[str, Any]] | None = None,
    marketplace_settlements: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    variance_pct: Decimal = Decimal("15"),
    min_variance_amount: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    require_paired_budget: bool = False,
) -> dict[str, Any]:
    """Run budget variance bridges, SaaS deferred revenue cutoff, and marketplace settlement tie-outs."""
    if not any((budget, actual, contracts, marketplace_orders, marketplace_settlements)):
        raise FinDataError("Supply at least one input for fpa-audit check.")
    if tolerance < 0 or (min_variance_amount is not None and min_variance_amount < 0) or variance_pct < 0:
        raise FinDataError("FPA thresholds and tolerance must be nonnegative.")

    all_rows = (budget or []) + (actual or []) + (contracts or []) + (marketplace_orders or []) + (marketplace_settlements or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows, default_currency)

    # 1. Budget versus actuals and volume / average unit price bridge.
    if (budget and actual) or (require_paired_budget and (budget or actual)):
        b_map: dict[str, dict[str, Any]] = {}
        a_map: dict[str, dict[str, Any]] = {}
        for source, totals, amount_field in ((budget or [], b_map, "budget_amount"), (actual or [], a_map, "actual_amount")):
            for row in source:
                entry = totals.setdefault(_acct_key(row), {
                    "amt": Decimal("0"), "qty": Decimal("0"), "rows": [], "missing_qty": [], "missing_amount": [],
                })
                amount = first_supplied(row, "amount", amount_field)
                if amount is None:
                    entry["missing_amount"].append(row)
                entry["amt"] += parse_optional_decimal(amount, amount_field)
                quantity = first_supplied(row, "qty", "quantity", "units")
                if quantity is None:
                    entry["missing_qty"].append(row)
                else:
                    entry["qty"] += parse_optional_decimal(quantity, "qty")
                entry["rows"].append(row)

        floor = material_floor(min_variance_amount, [entry["amt"] for totals in (b_map, a_map) for entry in totals.values()])
        for k in sorted(set(b_map) | set(a_map)):
            if require_paired_budget and (
                k in {"", "unknown"} or k not in b_map or k not in a_map
                or b_map[k]["missing_amount"] or a_map[k]["missing_amount"]
            ):
                coverage.append({
                    "kind": "bva_budget_pair_incomplete", "category": k,
                    "detail": f"Confirm the matching budget and actual amounts for {k}. Use an explicit zero only if the source supports it.",
                    "citations": [make_citation(row) for group in (b_map, a_map) for row in group.get(k, {}).get("rows", [])][:8],
                })
                continue
            b_amt = b_map.get(k, {}).get("amt", Decimal("0"))
            a_amt = a_map.get(k, {}).get("amt", Decimal("0"))
            b_qty = b_map.get(k, {}).get("qty", Decimal("0"))
            a_qty = a_map.get(k, {}).get("qty", Decimal("0"))
            diff = a_amt - b_amt
            if not diff or abs(diff) < floor:
                continue
            pct = abs(diff) / abs(b_amt) * Decimal("100") if b_amt else (None if require_paired_budget else Decimal("100"))
            if pct is None or pct >= variance_pct:
                pct_text = "percentage unavailable for a zero budget" if pct is None else f"{quantize_money(pct)}%"
                bridge_txt = ""
                drivers: dict[str, str] = {}
                missing_qty = b_map.get(k, {}).get("missing_qty", []) + a_map.get(k, {}).get("missing_qty", [])
                if missing_qty and (b_qty or a_qty):
                    coverage.append({
                        "kind": "bva_volume_bridge_incomplete",
                        "category": k,
                        "detail": "The budget difference is available. Supply comparable quantities for all rows before attributing the difference to price and volume.",
                        "citations": [make_citation(row, "Missing quantity") for row in missing_qty],
                    })
                elif b_qty > 0 and a_qty > 0:
                    drivers, reason = _drivers(b_map[k], a_map[k], currency)
                    if reason:
                        coverage.append({"kind": "bva_volume_bridge_incomplete", "category": k, "detail": reason,
                                         "citations": [make_citation(r) for r in (b_map[k]["rows"] + a_map[k]["rows"])[:8]]})
                    else:
                        mix = f", Mix var: {drivers['mix']}" if "mix" in drivers else ""
                        bridge_txt = f" [Volume var: {drivers['volume']}{mix}, Price var: {drivers['price']}]"
                        if drivers["basis"] == "average_unit_amount":
                            bridge_txt += " Price here is an average unit amount and may include changes in product mix."
                findings.append({
                    "kind": "bva_variance_outlier",
                    **({"drivers": drivers} if drivers else {}),
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "category": k,
                    "currency": currency,
                    "budget_amount": fmt_report_amount(b_amt, currency),
                    "actual_amount": fmt_report_amount(a_amt, currency),
                    "variance_amount": fmt_report_amount(diff, currency),
                    "excess_amount": fmt_report_amount(abs(diff), currency),
                    "calculation": (
                        f"BVA '{k}': Actual {fmt_report_amount(a_amt, currency)} vs. Budget {fmt_report_amount(b_amt, currency)} "
                        f"(variance {fmt_report_amount(diff, currency)}, {pct_text}).{bridge_txt}"
                    ),
                    "innocent_alternatives": ["Approved mid-quarter hiring/campaign shift or timing difference."],
                    "citations": [make_citation(row, "Budget") for row in b_map.get(k, {}).get("rows", [])]
                    + [make_citation(row, "Actual") for row in a_map.get(k, {}).get("rows", [])],
                })

    # 2. Deferred / Unearned Revenue Cutoff (Ind AS 115 / SaaS)
    if contracts:
        if not as_of_date:
            coverage.append({"kind": "as_of_date_missing_for_cutoff", "detail": "Supply --as-of-date for pro-rata deferred revenue cutoff calculation."})
        else:
            cutoff_dt = parse_date(as_of_date, fmt=date_format, field_name="as_of_date")
            for crow in contracts:
                s_raw = first_supplied(crow, "start_date")
                e_raw = first_supplied(crow, "end_date")
                contract_id = str(crow.get("contract_id") or crow.get("customer_name") or "")
                if s_raw is None or e_raw is None:
                    coverage.append({"kind": "contract_dates_missing", "contract_id": contract_id, "detail": "Supply the service start and end dates.", "citations": [make_citation(crow)]})
                    continue
                try:
                    s_dt = parse_date(s_raw, fmt=date_format, field_name="start_date")
                    e_dt = parse_date(e_raw, fmt=date_format, field_name="end_date")
                except FinDataError:
                    coverage.append({
                        "kind": "contract_date_invalid", "contract_id": contract_id,
                        "detail": f"Supply valid service dates in {date_format} format.", "citations": [make_citation(crow)],
                    })
                    continue
                if e_dt < s_dt:
                    coverage.append({"kind": "contract_date_range_invalid", "contract_id": contract_id, "detail": "The service end date precedes the start date. Correct the contract dates before estimating earned revenue.", "citations": [make_citation(crow)]})
                    continue
                raw_billed = first_supplied(crow, "billed_amount", "amount")
                raw_recognized = first_supplied(crow, "recognized_revenue")
                if raw_billed is None or raw_recognized is None:
                    coverage.append({"kind": "contract_amounts_missing", "contract_id": contract_id, "detail": "Supply both billed and recognized amounts as of the cutoff.", "citations": [make_citation(crow)]})
                    continue
                total_days = (e_dt - s_dt).days + 1
                elapsed_days = max(0, min(total_days, (cutoff_dt - s_dt).days + 1))
                try:
                    billed = parse_optional_decimal(raw_billed, "billed_amount")
                    recog = parse_optional_decimal(raw_recognized, "recognized_revenue")
                except (FinDataError, TypeError):
                    coverage.append({
                        "kind": "contract_amount_invalid", "contract_id": contract_id,
                        "detail": "Supply valid billed and recognized amounts.", "citations": [make_citation(crow)],
                    })
                    continue
                contract_currency = resolve_currency(crow, currency)
                earned = quantize_money(Fraction(billed) * elapsed_days / total_days, contract_currency)
                recognized = quantize_money(recog, contract_currency)
                over_rec = recognized - earned
                if over_rec > tolerance:
                    findings.append({
                        "kind": "deferred_revenue_cutoff_violation",
                        "status": "verified_discrepancy",
                        "severity": "high",
                        "contract_id": contract_id,
                        "currency": contract_currency,
                        "excess_amount": str(over_rec),
                        "calculation": (
                            f"Contract recognized {recognized:f} by {cutoff_dt.isoformat()} vs. pro-rata earned "
                            f"{earned:f} ({elapsed_days}/{total_days}d of {fmt_report_amount(billed, contract_currency)}); "
                            f"premature recognition = {over_rec:f}."
                        ),
                        "innocent_alternatives": ["Distinct upfront implementation/onboarding milestone deliverable completed at Day 1."],
                        "citations": [make_citation(crow, f"over-recognized {over_rec:f}")],
                    })

    # 3. Marketplace / D2C 3-Way Settlement Tie-Out
    reserves: list[dict[str, Any]] = []
    if marketplace_orders is not None or marketplace_settlements is not None:
        findings.extend(_check_marketplace_settlements(marketplace_orders or [], marketplace_settlements or [], currency, tolerance, coverage, reserves))

    return make_check_result(
        check_name="fpa_audit",
        parameters={"variance_pct": str(variance_pct), "min_variance_amount": "1% of the largest line" if min_variance_amount is None else str(min_variance_amount), "tolerance": str(tolerance), "default_currency": currency},
        input_summary={
            "budget_rows": len(budget or []),
            "actual_rows": len(actual or []),
            "contracts_rows": len(contracts or []),
            "marketplace_orders_rows": len(marketplace_orders or []),
            "marketplace_settlements_rows": len(marketplace_settlements or []),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
        extra={"marketplace_reserves": reserves} if reserves else None,
    )
