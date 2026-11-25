"""V1.6-C FP&A, Budget-vs-Actuals (Price/Volume/Mix), Deferred Revenue Cutoff & Marketplace Tie-Out."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    fmt_money,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
    resolve_currency,
)


def _acct_key(row: dict[str, Any]) -> str:
    return normalize_name(str(row.get("account_name") or row.get("category") or row.get("sku") or row.get("item") or "UNKNOWN"))


def check_fpa_and_marketplace(
    *,
    budget: list[dict[str, Any]] | None = None,
    actual: list[dict[str, Any]] | None = None,
    contracts: list[dict[str, Any]] | None = None,
    marketplace_orders: list[dict[str, Any]] | None = None,
    marketplace_settlements: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    variance_pct: Decimal = Decimal("15"),
    min_variance_amount: Decimal = Decimal("25000"),
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run BVA Price/Volume/Mix bridges, SaaS deferred revenue cutoff, and D2C marketplace settlement tie-outs."""
    if not any((budget, actual, contracts, marketplace_orders, marketplace_settlements)):
        raise FinDataError("Supply at least one input for fpa-audit check.")

    all_rows = (budget or []) + (actual or []) + (contracts or []) + (marketplace_orders or []) + (marketplace_settlements or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows, default_currency)

    # 1. Budget-vs-Actuals (BVA) & Price / Volume / Mix Bridge
    if budget and actual:
        b_map: dict[str, dict[str, Any]] = {}
        a_map: dict[str, dict[str, Any]] = {}
        for r in budget:
            k = _acct_key(r)
            cur_entry = b_map.setdefault(k, {"amt": Decimal("0"), "qty": Decimal("0"), "row": r})
            cur_entry["amt"] += parse_optional_decimal(r.get("amount") or r.get("budget_amount"), "budget_amount", Decimal("0"))
            cur_entry["qty"] += parse_optional_decimal(r.get("qty") or r.get("quantity") or r.get("units"), "qty", Decimal("0"))
        for r in actual:
            k = _acct_key(r)
            cur_entry = a_map.setdefault(k, {"amt": Decimal("0"), "qty": Decimal("0"), "row": r})
            cur_entry["amt"] += parse_optional_decimal(r.get("amount") or r.get("actual_amount"), "actual_amount", Decimal("0"))
            cur_entry["qty"] += parse_optional_decimal(r.get("qty") or r.get("quantity") or r.get("units"), "qty", Decimal("0"))

        for k in sorted(set(b_map) | set(a_map)):
            b_amt = b_map.get(k, {}).get("amt", Decimal("0"))
            a_amt = a_map.get(k, {}).get("amt", Decimal("0"))
            b_qty = b_map.get(k, {}).get("qty", Decimal("0"))
            a_qty = a_map.get(k, {}).get("qty", Decimal("0"))
            diff = a_amt - b_amt
            if abs(diff) < min_variance_amount:
                continue
            pct = (abs(diff) / abs(b_amt)) * Decimal("100") if b_amt != Decimal("0") else Decimal("100")
            if pct >= variance_pct:
                bridge_txt = ""
                if b_qty > Decimal("0") and a_qty > Decimal("0"):
                    b_price = b_amt / b_qty
                    a_price = a_amt / a_qty
                    vol_var = (a_qty - b_qty) * b_price
                    price_var = (a_price - b_price) * a_qty
                    bridge_txt = f" [Volume var: {fmt_money(vol_var)}, Price var: {fmt_money(price_var)}]"
                ref_row = (a_map[k] if k in a_map else b_map[k])["row"]
                findings.append({
                    "kind": "bva_variance_outlier",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "category": k,
                    "currency": currency,
                    "excess_amount": str(quantize_money(abs(diff))),
                    "calculation": (
                        f"BVA '{k}': Actual {fmt_money(a_amt)} vs. Budget {fmt_money(b_amt)} "
                        f"(variance {fmt_money(diff)}, {quantize_money(pct)}%).{bridge_txt}"
                    ),
                    "innocent_alternatives": ["Approved mid-quarter hiring/campaign shift or timing difference."],
                    "citations": [make_citation(ref_row, f"BVA variance {fmt_money(diff)}")],
                })

    # 2. Deferred / Unearned Revenue Cutoff (Ind AS 115 / SaaS)
    if contracts:
        if not as_of_date:
            coverage.append({"kind": "as_of_date_missing_for_cutoff", "detail": "Supply --as-of-date for pro-rata deferred revenue cutoff calculation."})
        else:
            cutoff_dt = parse_date(as_of_date, fmt=date_format, field_name="as_of_date")
            for crow in contracts:
                s_raw = crow.get("start_date")
                e_raw = crow.get("end_date")
                if not s_raw or not e_raw:
                    continue
                s_dt = parse_date(s_raw, fmt=date_format, field_name="start_date")
                e_dt = parse_date(e_raw, fmt=date_format, field_name="end_date")
                total_days = max(1, (e_dt - s_dt).days + 1)
                elapsed_days = max(0, min(total_days, (cutoff_dt - s_dt).days + 1))
                billed = parse_optional_decimal(crow.get("billed_amount") or crow.get("amount"), "billed_amount", Decimal("0"))
                recog = parse_optional_decimal(crow.get("recognized_revenue"), "recognized_revenue", Decimal("0"))
                earned = (billed * Decimal(elapsed_days)) / Decimal(total_days)
                if recog > earned + tolerance:
                    over_rec = recog - earned
                    findings.append({
                        "kind": "deferred_revenue_cutoff_violation",
                        "status": "verified_discrepancy",
                        "severity": "high",
                        "contract_id": str(crow.get("contract_id") or crow.get("customer_name") or ""),
                        "currency": resolve_currency(crow, currency),
                        "excess_amount": str(quantize_money(over_rec)),
                        "calculation": (
                            f"Contract recognized {fmt_money(recog)} by {cutoff_dt.isoformat()} vs. pro-rata earned "
                            f"{fmt_money(earned)} ({elapsed_days}/{total_days}d of {fmt_money(billed)}); "
                            f"premature recognition = {fmt_money(over_rec)}."
                        ),
                        "innocent_alternatives": ["Distinct upfront implementation/onboarding milestone deliverable completed at Day 1."],
                        "citations": [make_citation(crow, f"over-recognized {fmt_money(over_rec)}")],
                    })

    # 3. Marketplace / D2C 3-Way Settlement Tie-Out
    if marketplace_orders and marketplace_settlements:
        for r in marketplace_orders + marketplace_settlements:
            rcur = resolve_currency(r, currency)
            if rcur != currency:
                raise FinDataError(f"Mixed currencies in marketplace tie-out ({currency} and {rcur}).")
        gross_gmv = sum((parse_optional_decimal(r.get("gmv") or r.get("order_amount") or r.get("amount"), "gmv") for r in marketplace_orders), Decimal("0"))
        returns_rto = sum((parse_optional_decimal(r.get("returns") or r.get("rto_amount") or r.get("refund_amount"), "returns") for r in marketplace_orders), Decimal("0"))
        exp_fees = sum((parse_optional_decimal(r.get("commission") or r.get("platform_fee") or r.get("fee"), "fee") for r in marketplace_orders), Decimal("0"))
        expected_net = gross_gmv - returns_rto - exp_fees
        actual_settled = sum((parse_optional_decimal(r.get("net_settlement") or r.get("settled_amount") or r.get("amount"), "net_settlement") for r in marketplace_settlements), Decimal("0"))
        shortfall = expected_net - actual_settled
        if shortfall > tolerance:
            findings.append({
                "kind": "marketplace_settlement_leakage",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "excess_amount": str(quantize_money(shortfall)),
                "calculation": (
                    f"Marketplace expected net ({fmt_money(expected_net)} = GMV {fmt_money(gross_gmv)} - "
                    f"Returns/RTO {fmt_money(returns_rto)} - Fees {fmt_money(exp_fees)}) vs. actual settled {fmt_money(actual_settled)}; "
                    f"unexplained shortfall = {fmt_money(shortfall)}."
                ),
                "innocent_alternatives": ["Rolling T+7 reserve holdback, ad-spend deduction, or unmapped COD settlement batch."],
                "citations": [make_citation(marketplace_orders[0], "orders GMV"), make_citation(marketplace_settlements[0], "settlements")],
            })

    return make_check_result(
        check_name="fpa_audit",
        parameters={"variance_pct": str(variance_pct), "min_variance_amount": str(min_variance_amount), "tolerance": str(tolerance), "default_currency": currency},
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
    )
