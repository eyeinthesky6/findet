"""Monthly spend spikes, AR/AP ageing, Section 40A(3) cash limits, and declarative custom rules."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from fractions import Fraction
from functools import lru_cache
from typing import Any

from checks import CASH_TIMING_REVISION as CASH_TIMING_REVISION
from checks.expense_heads import NON_EXPENSE_KINDS, expense_entry_kind, summarize_expense_heads
from checks.india_tds import load_india_rules, section_name
from checks.spend_channels import is_petty_cash_row
from checks.statutory_caro import msme_payment_limit, msme_registered_late
from finmath import (
    FinDataError,
    decimal_median,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    is_credit_or_reversal,
    is_petty_cash,
    is_valid_indian_udyam,
    ledger_scope,
    make_check_result,
    make_citation,
    normalize_id,
    normalize_name,
    parse_date,
    parse_decimal,
    parse_optional_decimal,
    quantize_money,
    record_id_of,
    resolve_currency,
    vendor_key,
)
from jurisdictions import review_jurisdiction_match
from profile_manager import validate_recipe_doc

_DIRECTION_FIELDS = ("direction", "cashflow_type", "txn_type", "dc", "dr_cr")
_MONEY_IN_LABELS = frozenset({
    "in", "inflow", "money in", "cash in", "paid in", "payment in", "transfer in", "incoming", "c", "cr", "credit", "bank giro credit",
    "receipt", "received", "money received", "payment received", "ar receipt", "sales receipt", "customer payment", "collection", "deposit",
})
_MONEY_OUT_LABELS = frozenset({
    "out", "outflow", "money out", "cash out", "paid out", "payment out", "transfer out", "outgoing", "d", "dr", "debit", "direct debit",
    "payment", "paid", "money paid", "payment made", "ap payment", "supplier payment", "vendor payment", "card payment", "card purchase",
    "bill payment", "standing order", "disbursement", "withdrawal", "cash withdrawal", "expense", "payroll", "tax",
})

_OPEN_AP_TOKENS = frozenset(
    {"AP", "PAYABLE", "PAYABLES", "BILL", "VENDOR", "SUPPLIER", "VENDOR_BILL", "PURCHASE", "PURCHASE_INVOICE", "OUTFLOW", "CREDITORS", "CREDITOR"}
)
_OPEN_AR_TOKENS = frozenset(
    {"AR", "RECEIVABLE", "RECEIVABLES", "CUSTOMER", "SALES", "SALES_INVOICE", "INFLOW", "DEBTORS", "DEBTOR"}
)
_MSME_INDICATOR_KEYS = (
    "msme_category",
    "supplier_type",
    "enterprise_type",
    "udyam_no",
    "udyam_reg_no",
    "udyam_registration",
    "udyam",
)


@lru_cache(maxsize=1)
def _india_rules() -> dict[str, Any]:
    return load_india_rules()


def _india_cash_limits() -> tuple[Decimal, Decimal, Decimal]:
    """Daily cash payment, goods-transport payment and cash receipt limits from the dated India rules file."""
    rules = _india_rules()["income_tax_provisions"]
    return (Decimal(rules["sec_40a_3"]["general_daily_cash_limit_inr"]), Decimal(rules["sec_40a_3"]["gta_goods_carriage_sec_40a_3a_limit_inr"]),
            Decimal(rules["sec_269st"]["daily_cash_receipt_limit_inr"]))


def _resolve_open_item_side(row: dict[str, Any]) -> tuple[str, bool]:
    """Resolve explicit AP vs AR ledger side across common column aliases without silent AR bias."""
    sides = set()
    for key in ("ledger_side", "side", "direction", "record_type", "doc_type", "type"):
        raw = str(row.get(key) or "").strip().upper().replace(" ", "_")
        if not raw:
            continue
        if raw in _OPEN_AP_TOKENS:
            sides.add("AP")
        if raw in _OPEN_AR_TOKENS:
            sides.add("AR")
    if sides:
        return (next(iter(sides)) if len(sides) == 1 else "UNKNOWN"), False
    vendor = any(str(row.get(k) or "").strip() for k in ("vendor_name", "supplier_name", "vendor_id", "supplier_id"))
    customer = any(str(row.get(k) or "").strip() for k in ("customer_name", "customer_id"))
    if not vendor and not customer and any(str(row.get(k) or "").strip() for k in _MSME_INDICATOR_KEYS):
        return "AP", True
    if vendor == customer:
        return "UNKNOWN", False
    return ("AP" if vendor else "AR"), True


def _direction_limits(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    limits: list[dict[str, Any]] = []
    unresolved: dict[str, list[dict[str, Any]]] = defaultdict(list)
    inferred: dict[str, int] = defaultdict(int)
    for item in items:
        if item["side"] == "UNKNOWN":
            unresolved[item["currency"]].append(item)
        elif item["side_inferred"]:
            inferred[item["currency"]] += 1
    for currency, rows in sorted(unresolved.items()):
        total = sum((abs(item["amount"]) for item in rows), Decimal("0"))
        limits.append({
            "kind": "open_items_direction_unknown", "currency": currency,
            "detail": f"Confirm whether each of {len(rows)} open items totalling {currency} {fmt_report_amount(total, currency)} "
                      "is payable or receivable. Their direction is missing or conflicting, so they are outside the cash schedule.",
            "citations": [make_citation(item["row"]) for item in rows[:6]],
        })
    for currency, count in sorted(inferred.items()):
        limits.append({
            "kind": "open_items_ledger_side_inferred", "currency": currency,
            "detail": f"Confirm whether the {count} open {currency} item(s) with inferred direction are payable or receivable. "
                      "The estimate uses the supplier or customer fields.",
        })
    return limits


def _modified_z_score(value: Decimal, baseline: list[Decimal]) -> tuple[Decimal, Decimal, Decimal | None]:
    """Compute exact-Decimal median, MAD, and Iglewicz-Hoaglin modified Z-score (None when MAD=0)."""
    med = decimal_median(baseline)
    deviations = [abs(x - med) for x in baseline]
    mad = decimal_median(deviations)
    if mad <= Decimal("0"):
        return med, mad, None
    mod_z = (Decimal("0.6745") * (value - med)) / mad
    return med, mad, mod_z

_GTA_TRANSPORT_RE = re.compile(
    r"\b(?:gta|goods\s+transport\s+agency|goods\s+carriage|plying\s+carriage|lorry|trucking|transporter)\b",
    re.IGNORECASE,
)

def check_finance_ops_summary(
    transactions: list[dict[str, Any]],
    *,
    open_invoices: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    spike_pct: Decimal = Decimal("30"),
    min_spike_amount: Decimal | None = None,
    cash_daily_limit: Decimal | None = None,
    cash_receipt_daily_limit: Decimal | None = None,
    min_spike_currency: str | None = None,
    cash_daily_currency: str | None = None,
    cash_receipt_currency: str | None = None,
    overdue_alert_days: int = 60,
    ageing_basis: str = "due_date",
    concentration_alert_pct: Decimal | None = None,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    review_expense_heads: bool = False,
    expense_heads: list[dict[str, Any]] | None = None,
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Compute monthly burn rollups, vendor spikes, AR/AP ageing, and daily cash limit checks."""
    if ageing_basis not in {"due_date", "invoice_date"}:
        raise ValueError(f"Invalid ageing_basis '{ageing_basis}'. Must be 'due_date' or 'invoice_date'.")
    all_rows = transactions + (open_invoices or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    finding_seq = 0

    monthly_totals: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
    vendor_monthly: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    vendor_totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    cash_by_day: dict[tuple[str, bool, str, date, str], list[dict[str, Any]]] = defaultdict(list)
    cash_receipts_by_day: dict[tuple[str, bool, str, date, str], list[dict[str, Any]]] = defaultdict(list)
    seen_months: set[str] = set()
    head_entries: list[tuple[dict[str, Any], date, str, Decimal]] = []
    skipped_settlements = 0
    review_heads = review_expense_heads or expense_heads is not None

    for row in transactions:
        entry_kind = expense_entry_kind(row) if review_heads else ""
        if entry_kind in NON_EXPENSE_KINDS:
            skipped_settlements += 1
            continue
        amt = parse_decimal(row.get("amount"), field_name="amount")
        dt = parse_date(row.get("date"), field_name="date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        is_rev = is_credit_or_reversal(row, amt) or entry_kind == "expense_credit"
        signed_amt = amt.copy_abs().copy_negate() if is_rev else amt
        ym = dt.strftime("%Y-%m")
        vkey = vendor_key(row)
        vname = str(row.get("vendor_name") or vkey).strip()
        direction = str(
            row.get("direction") or row.get("cashflow_type") or row.get("txn_type")
            or row.get("dc") or row.get("dr_cr") or row.get("ledger_side") or row.get("type") or ""
        ).strip().upper()
        is_inflow_receipt = _cash_direction(row)[0] == "in" or direction in {
            "IN", "INFLOW", "RECEIPT", "CUSTOMER_PAYMENT", "SALES_RECEIPT",
            "COLLECTION", "CR", "CREDIT", "DEPOSIT", "AR", "AR_RECEIPT",
        } or bool(not direction and row.get("customer_name") and not row.get("vendor_name"))
        if entry_kind == "expense_credit":
            is_inflow_receipt = False
        if not is_inflow_receipt:
            seen_months.add(ym)
            monthly_totals[cur][ym] += signed_amt
            vendor_totals[(cur, vname)] += signed_amt
            vendor_monthly[(cur, vkey)][ym].append({"row": row, "amount": signed_amt, "date": dt, "vendor_name": vname})
            if review_heads:
                head_entries.append((row, dt, cur, signed_amt))

        pmode = str(row.get("payment_mode") or "").strip().lower()
        is_cash_mode = bool(re.search(r"\bcash\b", pmode)) or (
            not pmode and (is_petty_cash(row.get("memo"), row.get("record_type")) or is_petty_cash_row(row))
        )
        if not is_rev and amt > Decimal("0") and is_cash_mode:
            entity, _ = ledger_scope(row)
            india = review_jurisdiction_match(row, "IN", declared=jurisdiction) == "included"
            if is_inflow_receipt:
                cname = str(row.get("customer_name") or row.get("payer") or vname).strip()
                ckey = normalize_name(cname) or vkey
                cash_receipts_by_day[(entity, india, ckey, dt, cur)].append(
                    {
                        "row": row,
                        "amount": amt,
                        "customer_name": cname,
                    }
                )
            elif cash_daily_limit is not None:
                gta_text = " ".join(
                    str(row.get(k) or "")
                    for k in ("category", "memo", "description", "narration", "vendor_name")
                )
                cash_by_day[(entity, india, vkey, dt, cur)].append(
                    {
                        "row": row,
                        "amount": amt,
                        "vendor_name": vname,
                        "is_gta": bool(_GTA_TRANSPORT_RE.search(gta_text)),
                        "has_freight_hint": bool(re.search(r"\b(?:freight|logistics|transport)\b", gta_text, re.IGNORECASE)),
                    }
                )

    # 1. Vendor spend spike check across every month with a positive prior average baseline
    missing_spike_floors: set[str] = set()
    if len(seen_months) >= 2:
        sorted_months = sorted(seen_months)
        spike_mult = Decimal("1") + (spike_pct / Decimal("100"))
        for (cur, vkey), months_map in sorted(vendor_monthly.items()):
            if len(months_map) < 2:
                continue
            floor = min_spike_amount if min_spike_currency in {None, cur} else None
            if floor is None and cur != "INR":
                missing_spike_floors.add(cur)
                continue
            if floor is None:
                floor = Decimal("10000")
            for cur_month in sorted_months:
                if cur_month not in months_map:
                    continue
                prior_months = [m for m in months_map if m < cur_month]
                if not prior_months:
                    continue
                cur_items = months_map[cur_month]
                cur_amt = sum((x["amount"] for x in cur_items), Decimal("0"))
                if cur_amt <= Decimal("0"):
                    continue
                prior_month_totals = [sum((x["amount"] for x in months_map[m]), Decimal("0")) for m in prior_months]
                prior_sum = sum(prior_month_totals, Decimal("0"))
                prior_avg = prior_sum / Decimal(len(prior_months))
                mean_delta = cur_amt - prior_avg
                mean_hit = (
                    prior_avg > Decimal("0")
                    and cur_amt >= prior_avg * spike_mult
                    and mean_delta >= floor
                )
                prior_med: Decimal | None = None
                mod_z: Decimal | None = None
                mad_hit = False
                mad_zero_step_hit = False
                if len(prior_month_totals) >= 4:
                    prior_med, prior_mad, mod_z = _modified_z_score(cur_amt, prior_month_totals)
                    if prior_med > Decimal("0"):
                        mad_delta = cur_amt - prior_med
                        mad_hit = (
                            cur_amt >= prior_med * spike_mult
                            and mad_delta >= floor
                            and mod_z is not None
                            and mod_z >= Decimal("3.5")
                        )
                        mad_zero_step_hit = (
                            prior_mad == Decimal("0")
                            and cur_amt >= prior_med * spike_mult
                            and mad_delta >= floor
                        )

                if mean_hit or mad_hit or mad_zero_step_hit:
                    finding_seq += 1
                    vname = cur_items[0]["vendor_name"]
                    eff_delta = mean_delta if mean_hit else (cur_amt - (prior_med or Decimal("0")))
                    if mean_hit:
                        calc_msg = (
                            f"{vname} net spend in {cur_month} is {cur} {fmt_report_amount(cur_amt, cur)} vs prior "
                            f"{len(prior_months)}-month average {fmt_report_amount(prior_avg, cur)} (+{fmt_report_amount(eff_delta, cur)})."
                        )
                    elif mad_hit and mod_z is not None:
                        mod_z_str = format(mod_z.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
                        calc_msg = (
                            f"{vname} net spend in {cur_month} is {cur} {fmt_report_amount(cur_amt, cur)} vs prior "
                            f"{len(prior_months)}-month median {fmt_report_amount(prior_med or Decimal('0'), cur)} "
                            f"(+{fmt_report_amount(eff_delta, cur)}, modified Z={mod_z_str} >= 3.5; robust against prior outlier months)."
                        )
                    else:
                        calc_msg = (
                            f"{vname} net spend in {cur_month} is {cur} {fmt_report_amount(cur_amt, cur)} vs prior "
                            f"{len(prior_months)}-month median {fmt_report_amount(prior_med or Decimal('0'), cur)} "
                            f"(+{fmt_report_amount(eff_delta, cur)}, baseline MAD=0 with >=50% prior months flat; robust against prior outlier months)."
                        )
                    spike_finding: dict[str, Any] = {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "vendor_spend_spike",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "medium",
                        "vendor_key": vkey,
                        "vendor_name": vname,
                        "currency": cur,
                        "month": cur_month,
                        "excess_amount": fmt_report_amount(eff_delta, cur),
                        "calculation": calc_msg,
                        "citations": [make_citation(x["row"], f"{cur_month}={fmt_report_amount(x['amount'], cur)}") for x in cur_items],
                        "alternative_explanations": [
                            "Annual SaaS/insurance renewal, seasonal inventory stock-up, or approved expansion.",
                        ],
                    }
                    if prior_med is not None:
                        spike_finding["prior_median"] = fmt_report_amount(prior_med, cur)
                    if mod_z is not None:
                        spike_finding["modified_z_score"] = format(mod_z.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
                    findings.append(spike_finding)

    for cur in sorted(missing_spike_floors):
        coverage.append({"kind": "spend_spike_threshold_missing", "currency": cur,
                         "detail": f"Provide an approved spend-spike amount in {cur} for the historical comparison."})

    general_limit, transport_limit, receipt_limit = _india_cash_limits()
    # 2. Daily cash-limit check (e.g., India Sec 40A(3) > Rs 10,000/day, Rs 35,000 for GTA)
    unused_cash_policy: set[str] = set()
    if cash_daily_limit is not None:
        limit = parse_decimal(cash_daily_limit, "cash_daily_limit")
        for (_, indian_rules, vkey, dt, cur), items in sorted(cash_by_day.items()):
            if cash_daily_currency not in {None, cur}:
                unused_cash_policy.add(cur)
                continue
            day_sum = sum((i["amount"] for i in items), Decimal("0"))
            if day_sum > limit:
                vname = items[0]["vendor_name"]
                is_gta_group = all(i["is_gta"] for i in items)
                if indian_rules and cur == "INR" and is_gta_group and limit <= general_limit and day_sum <= transport_limit:
                    lookalikes.append(
                        {
                            "kind": "sec_40a3_gta_35k_exception",
                            "vendor_key": vkey,
                            "vendor_name": vname,
                            "date": dt.isoformat(),
                            "currency": cur,
                            "amount": fmt_report_amount(day_sum, cur),
                            "reason": (
                                f"Cash payment {cur} {fmt_report_amount(day_sum, cur)} to GTA/goods-transport vendor {vname} "
                                f"falls within India Sec 40A(3A) / Rule 6DD Rs 35,000 daily transport threshold."
                            ),
                            "citations": [make_citation(i["row"], f"cash {fmt_report_amount(i['amount'], cur)}") for i in items],
                        }
                    )
                    continue
                eff_limit = transport_limit if (indian_rules and cur == "INR" and is_gta_group and limit <= general_limit) else limit
                limit_note = " (Sec 40A(3) GTA Rs 35,000 daily threshold)" if eff_limit != limit else ""
                has_freight_hint = any(i["has_freight_hint"] for i in items)
                alt_notes = [
                    "Confirm whether the approved cash policy or an applicable statutory exception covers these payments.",
                ]
                if indian_rules and cur == "INR" and not is_gta_group and has_freight_hint and limit <= general_limit and day_sum <= transport_limit:
                    alt_notes.insert(
                        0,
                        "Income Tax Sec 40A(3A) / 2nd proviso raises the daily cash limit to Rs 35,000 specifically for plying, hiring, or leasing goods carriages (GTA); verify whether this freight/logistics vendor qualifies as a GTA carriage payment.",
                    )
                finding_seq += 1
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "cash_daily_limit_exceeded",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "vendor_key": vkey,
                        "vendor_name": vname,
                        "currency": cur,
                        "date": dt.isoformat(),
                        **({"section_on_date": section_name("40A(3A)" if is_gta_group else "40A(3)", dt, _india_rules())} if indian_rules and cur == "INR" else {}),
                        "excess_amount": fmt_report_amount(day_sum, cur),
                        "calculation": (
                            f"{len(items)} cash disbursement(s) to {vname} on {dt.isoformat()} total "
                            f"{cur} {fmt_report_amount(day_sum, cur)}, exceeding daily limit {fmt_report_amount(eff_limit, cur)}{limit_note}."
                        ),
                        "citations": [make_citation(i["row"], f"cash {fmt_report_amount(i['amount'], cur)}") for i in items],
                        "alternative_explanations": alt_notes,
                    }
                )

        # 2b. Structured cash splitting / smurfing just below Sec 40A(3) daily limit (>=3 days in rolling 14d window)
        cash_band_by_vendor_cur: dict[tuple[str, bool, str, str, Decimal], list[dict[str, Any]]] = defaultdict(list)
        for (entity, indian_rules, vkey, dt, cur), items in sorted(cash_by_day.items()):
            if not vkey or cash_daily_currency not in {None, cur}:
                continue
            day_sum = sum((i["amount"] for i in items), Decimal("0"))
            is_gta_group = all(i["is_gta"] for i in items)
            eff_limit = transport_limit if (indian_rules and cur == "INR" and is_gta_group and limit <= general_limit) else limit
            band_floor = eff_limit * Decimal("0.75")
            if eff_limit > Decimal("0") and band_floor <= day_sum <= eff_limit:
                cash_band_by_vendor_cur[(entity, indian_rules, vkey, cur, eff_limit)].append(
                    {
                        "date": dt,
                        "amount": day_sum,
                        "eff_limit": eff_limit,
                        "vendor_name": items[0]["vendor_name"],
                        "items": items,
                    }
                )

        for (_, _, vkey, cur, _), day_entries in sorted(cash_band_by_vendor_cur.items()):
            day_entries.sort(key=lambda d: d["date"])
            idx = 0
            while idx < len(day_entries):
                start_dt = day_entries[idx]["date"]
                window = [d for d in day_entries[idx:] if (d["date"] - start_dt).days <= 14]
                if len(window) >= 3:
                    win_limit = max(d["eff_limit"] for d in window)
                    cluster_total = sum((d["amount"] for d in window), Decimal("0"))
                    if cluster_total >= (win_limit * Decimal("2.25")):
                        span_days = (window[-1]["date"] - window[0]["date"]).days
                        rec_ids = [record_id_of(i["row"]) for d in window for i in d["items"]]
                        cits = [make_citation(i["row"], f"cash {fmt_report_amount(i['amount'], cur)}") for d in window for i in d["items"]]
                        vname = window[0]["vendor_name"]
                        band_floor = win_limit * Decimal("0.75")
                        finding_seq += 1
                        findings.append(
                            {
                                "id": f"OPS-{finding_seq:03d}",
                                "kind": "structured_cash_splitting_smurfing",
                                "status": "corroborated_suspicion",
                                "evidence_confidence": "high",
                                "vendor_key": vkey,
                                "vendor_name": vname,
                                "currency": cur,
                                "record_ids": rec_ids,
                                "qualifying_dates": [d["date"].isoformat() for d in window],
                                "window_days": span_days,
                                "daily_limit": fmt_report_amount(win_limit, cur),
                                "structuring_band_floor": fmt_report_amount(band_floor, cur),
                                "excess_amount": fmt_report_amount(cluster_total, cur),
                                "calculation": (
                                    f"{len(window)} separate cash-payment days to {vname} within {span_days} days "
                                    f"({window[0]['date'].isoformat()} to {window[-1]['date'].isoformat()}) each stayed within "
                                    f"[{fmt_report_amount(band_floor, cur)}, {fmt_report_amount(win_limit, cur)}], totaling {cur} {fmt_report_amount(cluster_total, cur)} "
                                    "just below the applicable daily limit."
                                ),
                                "citations": cits,
                                "alternative_explanations": [
                                    "Genuine staggered daily labour or petty-cash settlements supported by independent attendance muster rolls and distinct tax invoices/vouchers.",
                                    "Multiple unrelated field crews settling small daily bills on consecutive days within the policy.",
                                ],
                                "recommended_corroboration": [
                                    "Inspect physical cash vouchers, consecutive serial numbers on supplier cash receipts, and whether underlying single invoice exceeded daily threshold.",
                                    "Verify any evidence of an applicable exception.",
                                ],
                            }
                        )
                        idx += len(window)
                        continue
                idx += 1

    # 2c. Daily cash receipt check (India Sec 269ST >= Rs 2,00,000 / day from a person, 100% penalty u/s 271DA)
    for (_, indian_rules, ckey, dt, cur), items in sorted(cash_receipts_by_day.items()):
        policy_limit = cash_receipt_daily_limit if cash_receipt_currency in {None, cur} else None
        if cash_receipt_daily_limit is not None and policy_limit is None:
            unused_cash_policy.add(cur)
        statutory = indian_rules and cur == "INR" and policy_limit is None
        cur_limit = receipt_limit if statutory else policy_limit
        if cur_limit is not None:
            day_sum = sum((i["amount"] for i in items), Decimal("0"))
            if day_sum >= cur_limit:
                cname = items[0]["customer_name"]
                finding_seq += 1
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "sec_269st_cash_receipt_limit_exceeded" if statutory else "cash_receipt_policy_limit_exceeded",
                        "status": "verified_discrepancy",
                        "evidence_confidence": "high",
                        "customer_key": ckey,
                        "customer_name": cname,
                        **({"section_on_date": section_name("269ST", dt, _india_rules())} if statutory else {}),
                        "currency": cur,
                        "date": dt.isoformat(),
                        "excess_amount": fmt_report_amount(day_sum, cur),
                        "calculation": (
                            f"{len(items)} cash receipt(s) from '{cname}' on {dt.isoformat()} total "
                            f"{cur} {fmt_report_amount(day_sum, cur)}, reaching or exceeding the "
                            f"{'Section 269ST' if statutory else 'configured daily cash receipt'} "
                            f"threshold of {cur} {fmt_report_amount(cur_limit, cur)}."
                        ),
                        "citations": [make_citation(i["row"], f"cash receipt {fmt_report_amount(i['amount'], cur)}") for i in items],
                        "alternative_explanations": [
                            "Direct cash deposit by customer into company bank account via bank branch counter (verify whether bank slip shows cash deposit by bearer or ECS/cheque transfer).",
                            "An applicable exception may cover this type of receipt.",
                        ],
                        "recommended_corroboration": [
                            "Inspect stamped bank deposit counterfoil and verify whether the receipt relates to multiple separate invoices or a single transaction.",
                        ],
                    }
                )

    # 3. AR / AP ageing buckets
    for cur in sorted(unused_cash_policy):
        coverage.append({"kind": "cash_policy_currency_uncovered", "currency": cur,
                         "detail": f"The configured cash policy does not cover {cur}. Supply the policy in the transaction currency."})

    ageing_summary: dict[str, dict[str, str]] = {}
    ageing_summary_by_side: dict[str, dict[str, dict[str, str]]] = {}
    banker_dp_ineligible_ar: dict[str, str] = {}
    parsed_open: list[dict[str, Any]] = []
    msme_terms_unknown: list[dict[str, Any]] = []
    if open_invoices:
        msme_rule = _india_rules()["income_tax_provisions"]["sec_43b_h_msme"]
        max_seen_dt: date | None = None
        has_udyam_column = any(
            review_jurisdiction_match(r, "IN", declared=jurisdiction) == "included"
            and any(k in r for k in ("udyam_no", "udyam_reg_no", "udyam_registration", "udyam"))
            for r in open_invoices
        )
        assumed_due_count = 0
        for row in open_invoices:
            amt = parse_decimal(row.get("amount"), field_name="open_invoice.amount")
            inv_dt = parse_date(row.get("date"), field_name="open_invoice.date", fmt=date_format)
            due_raw = str(row.get("due_date") or "").strip()
            if due_raw:
                due_dt = parse_date(due_raw, field_name="open_invoice.due_date", fmt=date_format)
            else:
                due_dt = inv_dt + timedelta(days=30)
                assumed_due_count += 1
            cur = resolve_currency(row, default_currency)
            side, side_inferred = _resolve_open_item_side(row)
            max_seen_dt = inv_dt if max_seen_dt is None else max(max_seen_dt, inv_dt)
            parsed_open.append(
                {
                    "row": row,
                    "id": record_id_of(row),
                    "party": str(row.get("vendor_name") or row.get("customer_name") or vendor_key(row)).strip(),
                    "side": side,
                    "side_inferred": side_inferred,
                    "inv_date": inv_dt,
                    "due_date": due_dt,
                    "anchor_date": inv_dt if ageing_basis == "invoice_date" else due_dt,
                    "is_credit": amt <= Decimal("0") or is_credit_or_reversal(row, amt),
                    "msme_cat": str(
                        row.get("msme_category") or row.get("supplier_type") or row.get("enterprise_type") or ""
                    )
                    .strip()
                    .lower()
                    .replace(" ", "_"),
                    "udyam_no": str(
                        row.get("udyam_no") or row.get("udyam_reg_no") or row.get("udyam_registration") or row.get("udyam") or ""
                    )
                    .strip()
                    .upper(),
                    "amount": amt,
                    "currency": cur,
                }
            )
        coverage.extend(_direction_limits(parsed_open))
        if assumed_due_count:
            coverage.append(
                {
                    "kind": "open_items_due_date_assumed_30d",
                    "detail": f"{assumed_due_count} open item(s) omitted due_date; defaulted due_date to invoice date + 30 days.",
                }
            )
        if as_of_date:
            try:
                ref_date = parse_date(as_of_date, "as_of_date", fmt=date_format)
            except (FinDataError, ValueError):
                ref_date = parse_date(as_of_date, "as_of_date", fmt="%Y-%m-%d")
        else:
            ref_date = max_seen_dt or date.today()
            coverage.append(
                {
                    "kind": "as_of_date_inferred",
                    "detail": f"No --as-of-date supplied; ageing reference date inferred as {ref_date.isoformat()}.",
                }
            )
        buckets: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: {"current": Decimal("0"), "1_30": Decimal("0"), "31_60": Decimal("0"), "61_90": Decimal("0"), "90_plus": Decimal("0")}
        )
        buckets_by_side: dict[str, dict[str, dict[str, Decimal]]] = defaultdict(
            lambda: defaultdict(
                lambda: {"current": Decimal("0"), "1_30": Decimal("0"), "31_60": Decimal("0"), "61_90": Decimal("0"), "90_plus": Decimal("0")}
            )
        )
        seen_open_sides: set[str] = set()
        for item in parsed_open:
            indian_rules = review_jurisdiction_match(item["row"], "IN", declared=jurisdiction) == "included"
            overdue = (ref_date - item["anchor_date"]).days
            bkey = "current" if overdue <= 0 else ("1_30" if overdue <= 30 else ("31_60" if overdue <= 60 else ("61_90" if overdue <= 90 else "90_plus")))
            bucket_amt = item["amount"].copy_abs().copy_negate() if item["is_credit"] else item["amount"]
            buckets[item["currency"]][bkey] += bucket_amt
            buckets_by_side[item["currency"]][item["side"]][bkey] += bucket_amt
            seen_open_sides.add(item["side"])
            if item["is_credit"] or item["amount"] <= Decimal("0"):
                continue
            is_overdue_alert = (overdue > overdue_alert_days) if ageing_basis == "invoice_date" else (overdue >= overdue_alert_days)
            pay_by = None
            if indian_rules and ageing_basis == "invoice_date" and item["side"] == "AP" and item["msme_cat"].removesuffix("_enterprise") in msme_rule["applicable_enterprises"]:
                registered = msme_registered_late(item["row"], item["inv_date"], date_format)
                if registered and is_overdue_alert:
                    lookalikes.append({
                        "kind": "msme_43bh_registered_after_invoice", "record_id": item["id"], "party": item["party"], "currency": item["currency"],
                        "amount": fmt_report_amount(item["amount"], item["currency"]),
                        "reason": f"The supplier registered on {registered.isoformat()}, after this invoice. The late-payment rule needs registration first.",
                        "citations": [make_citation(item["row"], f"registered {registered.isoformat()}")],
                    })
                    continue
                if not registered:
                    pay_by = msme_payment_limit(item["row"], item["inv_date"], msme_rule, date_format)
                    if pay_by.known:
                        is_overdue_alert = ref_date > pay_by.latest
                    elif ref_date > pay_by.earliest:
                        msme_terms_unknown.append(item)
            if is_overdue_alert:
                if (
                    indian_rules and ageing_basis == "invoice_date"
                    and item["side"] == "AP"
                    and item["msme_cat"] in msme_rule["excluded_categories"]
                ):
                    lookalikes.append(
                        {
                            "kind": "msme_43bh_non_applicable_excluded",
                            "record_id": item["id"],
                            "party": item["party"],
                            "msme_category": item["msme_cat"],
                            "currency": item["currency"],
                            "amount": fmt_report_amount(item["amount"], item['currency']),
                            "reason": (
                                f"Supplier category '{item['msme_cat']}' is excluded from Income Tax Sec 43B(h) "
                                "(which covers registered Micro and Small enterprises only, not Medium enterprises or Traders)."
                            ),
                            "citations": [make_citation(item["row"], f"msme_category={item['msme_cat']}")],
                        }
                    )
                    continue
                if (
                    indian_rules and ageing_basis == "invoice_date"
                    and item["side"] == "AP"
                    and has_udyam_column
                    and item["udyam_no"] in {"", "N/A", "NA", "NONE", "NIL", "-"}
                    and item["msme_cat"] not in {"micro", "small", "micro_enterprise", "small_enterprise"}
                ):
                    lookalikes.append(
                        {
                            "kind": "msme_43bh_missing_udyam_excluded",
                            "record_id": item["id"],
                            "party": item["party"],
                            "msme_category": item["msme_cat"],
                            "currency": item["currency"],
                            "amount": fmt_report_amount(item["amount"], item['currency']),
                            "reason": (
                                "Open AP extract includes an Udyam registration column, and this supplier has no Udyam number "
                                "or Micro/Small tag; excluded from Sec 43B(h) overdue alert to prevent non-MSME false positives."
                            ),
                            "citations": [make_citation(item["row"], "udyam_no=missing")],
                        }
                    )
                    continue
                finding_seq += 1
                basis_lbl = "invoice date" if ageing_basis == "invoice_date" else "due date"
                ops_finding: dict[str, Any] = {
                    "id": f"OPS-{finding_seq:03d}",
                    "kind": "overdue_receivable_or_payable",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "record_id": item["id"],
                    "party": item["party"],
                    "ledger_side": item["side"],
                    "days_overdue": overdue,
                    "currency": item["currency"],
                    "excess_amount": fmt_report_amount(item["amount"], item['currency']),
                    "calculation": (
                        f"Open {item['side']} item {item['id']} ({item['party']}) for "
                        f"{item['currency']} {fmt_report_amount(item['amount'], item['currency'])} is {overdue} days past {basis_lbl} {item['anchor_date'].isoformat()}."
                    ),
                    "citations": [make_citation(item["row"], f"{ageing_basis}={item['anchor_date'].isoformat()}, overdue={overdue}d")],
                    "alternative_explanations": [
                        "Receipt or credit note recorded in bank/ERP after extract date, or approved extended credit terms.",
                    ],
                }
                if indian_rules and item["udyam_no"] not in {"", "N/A", "NA", "NONE", "NIL", "-"}:
                    ops_finding["udyam_no"] = item["udyam_no"]
                    ops_finding["udyam_valid"] = is_valid_indian_udyam(item["udyam_no"])
                if pay_by:
                    ops_finding["pay_by_date"] = pay_by.latest.isoformat()
                    ops_finding["section_on_date"] = section_name("43B(h)", ref_date, _india_rules())
                    ops_finding["calculation"] += f" The last day to pay was {pay_by.latest.isoformat()}, from the {pay_by.counted_from} and {pay_by.terms}."
                    if not pay_by.known:
                        ops_finding["pay_by_date_without_agreement"] = pay_by.earliest.isoformat()
                        ops_finding["calculation"] += f" With no written agreement it was {pay_by.earliest.isoformat()}."
                findings.append(ops_finding)
        if msme_terms_unknown:
            coverage.append({
                "kind": "msme_written_terms_unknown", "count": len(msme_terms_unknown),
                "detail": f"{len(msme_terms_unknown)} invoice(s) from micro or small suppliers are past {msme_rule['credit_period_days_without_written_agreement']} days with no record of written terms. "
                          f"Payment is late already if there is no written agreement, or after {msme_rule['max_credit_period_days_with_written_agreement']} days at most if there is one. Say which applies.",
                "citations": [make_citation(item["row"]) for item in msme_terms_unknown[:6]],
            })
        ageing_summary = {cur: {b: fmt_report_amount(v, cur) for b, v in bmap.items()} for cur, bmap in sorted(buckets.items())}
        ageing_summary_by_side = {
            cur: {side_k: {b: fmt_report_amount(v, cur) for b, v in bmap.items()} for side_k, bmap in sorted(smap.items())}
            for cur, smap in sorted(buckets_by_side.items())
        }
        if "AR" in seen_open_sides and "AP" in seen_open_sides:
            coverage.append(
                {
                    "kind": "mixed_ar_ap_open_items",
                    "detail": (
                        "Open invoices contain both AR receivables and AP payables; combined ageing_buckets mixes sides, "
                        "so use ageing_buckets_by_side to inspect AR and AP separately."
                    ),
                }
            )
        banker_dp_ineligible_ar = {
            cur: fmt_report_amount(buckets_by_side[cur]["AR"]["90_plus"], cur)
            for cur in sorted(buckets_by_side)
            if buckets_by_side[cur].get("AR", {}).get("90_plus", Decimal("0")) > Decimal("0")
        }

    monthly_out = {cur: {m: fmt_report_amount(v, cur) for m, v in sorted(mmap.items())} for cur, mmap in sorted(monthly_totals.items())}
    top_vendors_out = {
        cur: [
            {"vendor": v, "total": fmt_report_amount(tot, cur)}
            for (_, v), tot in sorted(
                [(k, val) for k, val in vendor_totals.items() if k[0] == cur],
                key=lambda kv: -kv[1],
            )[:10]
        ]
        for cur in sorted(monthly_totals.keys())
    }

    # Counterparty concentration metrics (vendors from transactions, customers from open AR)
    concentration_summary: dict[str, dict[str, Any]] = {}
    ar_customer_totals: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    if open_invoices:
        for item in parsed_open:
            if item["is_credit"] or item["amount"] <= Decimal("0"):
                continue
            if item["side"] in {"AR", "RECEIVABLE", "INFLOW"}:
                ar_customer_totals[item["currency"]][item["party"] or "UNKNOWN"].append(item)

    all_conc_curs = sorted(set(monthly_totals.keys()) | set(ar_customer_totals.keys()))
    for cur in all_conc_curs:
        cur_entry: dict[str, Any] = {}
        v_pos = [(v, tot) for (c, v), tot in vendor_totals.items() if c == cur and tot > Decimal("0")]
        if v_pos:
            v_pos.sort(key=lambda kv: (-kv[1], kv[0]))
            v_sum = sum((t for _, t in v_pos), Decimal("0"))
            top_v, top_v_amt = v_pos[0]
            top_v_pct = (
                (top_v_amt / v_sum * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                if v_sum > Decimal("0")
                else Decimal("0.0")
            )
            cur_entry["vendors"] = {
                "distinct_count": len(v_pos),
                "top_counterparty": top_v,
                "top_amount": fmt_report_amount(top_v_amt, cur),
                "total_amount": fmt_report_amount(v_sum, cur),
                "top_share_pct": str(top_v_pct),
            }
            if concentration_alert_pct is not None and concentration_alert_pct > Decimal("0") and len(v_pos) >= 4 and top_v_pct >= concentration_alert_pct:
                top_v_rows = [
                    r for r in transactions
                    if resolve_currency(r, default_currency) == cur
                    and (str(r.get("vendor_name") or vendor_key(r)).strip() == top_v)
                ]
                finding_seq += 1
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "counterparty_concentration_risk",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "high",
                        "ledger_side": "VENDOR",
                        "counterparty": top_v,
                        "share_pct": str(top_v_pct),
                        "distinct_counterparties": len(v_pos),
                        "currency": cur,
                        "excess_amount": fmt_report_amount(top_v_amt, cur),
                        "calculation": (
                            f"Top vendor '{top_v}' accounts for {top_v_pct}% ({cur} {fmt_report_amount(top_v_amt, cur)} of "
                            f"{fmt_report_amount(v_sum, cur)} across {len(v_pos)} vendors), exceeding {concentration_alert_pct}% concentration threshold."
                        ),
                        "citations": [make_citation(r, f"{cur} {top_v}") for r in top_v_rows[:6]] or [{"file": "transactions", "row": 1}],
                        "alternative_explanations": [
                            "Single critical OEM supplier, cloud/ad platform, or contracted distributor with high planned spend share.",
                        ],
                    }
                )
        if cur in ar_customer_totals:
            c_list = [
                (cust, sum((x["amount"] for x in items), Decimal("0")), items)
                for cust, items in ar_customer_totals[cur].items()
            ]
            c_list.sort(key=lambda x: (-x[1], x[0]))
            c_sum = sum((amt for _, amt, _ in c_list), Decimal("0"))
            top_c, top_c_amt, top_c_items = c_list[0]
            top_c_pct = (
                (top_c_amt / c_sum * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                if c_sum > Decimal("0")
                else Decimal("0.0")
            )
            cur_entry["ar_customers"] = {
                "distinct_count": len(c_list),
                "top_counterparty": top_c,
                "top_amount": fmt_report_amount(top_c_amt, cur),
                "total_amount": fmt_report_amount(c_sum, cur),
                "top_share_pct": str(top_c_pct),
            }
            if concentration_alert_pct is not None and concentration_alert_pct > Decimal("0") and len(c_list) >= 4 and top_c_pct >= concentration_alert_pct:
                finding_seq += 1
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "counterparty_concentration_risk",
                        "status": "unexplained_anomaly",
                        "evidence_confidence": "high",
                        "ledger_side": "AR",
                        "counterparty": top_c,
                        "share_pct": str(top_c_pct),
                        "distinct_counterparties": len(c_list),
                        "currency": cur,
                        "excess_amount": fmt_report_amount(top_c_amt, cur),
                        "calculation": (
                            f"Top AR customer '{top_c}' represents {top_c_pct}% ({cur} {fmt_report_amount(top_c_amt, cur)} of "
                            f"{fmt_report_amount(c_sum, cur)} open AR across {len(c_list)} customers), creating collections concentration risk."
                        ),
                        "citations": [make_citation(x["row"], f"AR={fmt_report_amount(x['amount'], cur)}") for x in top_c_items[:6]],
                        "alternative_explanations": [
                            "Large milestone invoice with a creditworthy enterprise anchor client prior to scheduled settlement.",
                        ],
                    }
                )
        if cur_entry:
            concentration_summary[cur] = cur_entry

    head_counts: dict[str, int] = {}
    head_result = None
    if review_heads:
        inventory, head_counts, head_gaps = summarize_expense_heads(head_entries, expense_heads)
        head_counts["excluded_non_expense_rows"] = skipped_settlements
        coverage.extend(head_gaps)
        head_result = {"expense_heads": inventory}

    return make_check_result(
        check_name="spend_summary",
        parameters={
            "spike_pct": str(spike_pct),
            "min_spike_amount": fmt_report_amount(min_spike_amount, min_spike_currency or default_currency or "") if min_spike_amount is not None else None,
            "cash_daily_limit": fmt_report_amount(cash_daily_limit, cash_daily_currency or default_currency or "") if cash_daily_limit is not None else None,
            "cash_receipt_daily_limit": fmt_report_amount(cash_receipt_daily_limit, cash_receipt_currency or default_currency or "") if cash_receipt_daily_limit is not None else None,
            "overdue_alert_days": overdue_alert_days,
            "ageing_basis": ageing_basis,
            "concentration_alert_pct": str(concentration_alert_pct) if concentration_alert_pct is not None else None,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "transactions_total": len(transactions),
            "months_covered": sorted(seen_months),
            "monthly_totals": monthly_out,
            "top_vendors": top_vendors_out,
            "ageing_buckets": ageing_summary,
            "ageing_buckets_by_side": ageing_summary_by_side,
            "banker_drawing_power_ineligible_ar": banker_dp_ineligible_ar,
            "counterparty_concentration": concentration_summary,
            **head_counts,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
        extra=head_result,
    )


def _matches_rule_filter(row: dict[str, Any], rule: dict[str, Any]) -> bool:
    cat_filter = str(rule.get("category") or "").strip().lower()
    if cat_filter:
        row_cat = str(row.get("category") or "").strip().lower()
        if cat_filter not in row_cat:
            return False
    vnd_filter = str(rule.get("vendor") or "").strip().lower()
    if vnd_filter:
        row_vnd = str(row.get("vendor_name") or row.get("vendor_id") or "").strip().lower()
        if vnd_filter not in row_vnd:
            return False
    return True


def check_declarative_rules(
    records: list[dict[str, Any]],
    recipe: dict[str, Any],
    *,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    tolerance: Decimal = Decimal("0.01"),
) -> dict[str, Any]:
    """Safely evaluate user-approved declarative JSON rules against tabular records."""
    rules = validate_recipe_doc(recipe)
    warnings = detect_prompt_injection_markers(records)
    findings: list[dict[str, Any]] = []
    finding_seq = 0

    for rule in rules:
        rtype = rule["type"]
        rid = rule["id"]
        rdesc = str(rule.get("description") or rtype)

        if rtype == "max_amount":
            limit = Decimal(str(rule["limit"]))
            for row in records:
                if not _matches_rule_filter(row, rule):
                    continue
                amt = parse_decimal(row.get("amount"), "amount")
                if amt > limit:
                    cur = resolve_currency(row, default_currency)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"RUL-{finding_seq:03d}",
                            "kind": "custom_rule_violation",
                            "rule_id": rid,
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "currency": cur,
                            "excess_amount": fmt_report_amount(amt - limit, cur),
                            "calculation": f"Rule {rid} ({rdesc}): {cur} {fmt_report_amount(amt, cur)} exceeds limit {fmt_report_amount(limit, cur)}.",
                            "citations": [make_citation(row, f"rule={rid}")],
                            "alternative_explanations": ["Pre-approved management exception not reflected in rule config."],
                        }
                    )

        elif rtype == "max_daily_per_group":
            limit = Decimal(str(rule["limit"]))
            gfield = str(rule["group_field"])
            grouped: dict[tuple[str, date, str], list[tuple[dict[str, Any], Decimal]]] = defaultdict(list)
            for row in records:
                if not _matches_rule_filter(row, rule):
                    continue
                gval = str(row.get(gfield) or "").strip()
                if not gval:
                    continue
                amt = parse_decimal(row.get("amount"), "amount")
                dt = parse_date(row.get("date"), "date", fmt=date_format)
                cur = resolve_currency(row, default_currency)
                grouped[(gval, dt, cur)].append((row, amt))
            for (gval, dt, cur), entries in sorted(grouped.items()):
                tot = sum((a for _, a in entries), Decimal("0"))
                if tot > limit:
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"RUL-{finding_seq:03d}",
                            "kind": "custom_rule_violation",
                            "rule_id": rid,
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "group_value": gval,
                            "currency": cur,
                            "excess_amount": fmt_report_amount(tot - limit, cur),
                            "calculation": (
                                f"Rule {rid} ({rdesc}): {gfield}={gval} on {dt.isoformat()} totals "
                                f"{cur} {fmt_report_amount(tot, cur)} vs daily limit {fmt_report_amount(limit, cur)}."
                            ),
                            "citations": [make_citation(r, f"{gfield}={gval}, amt={fmt_report_amount(a, cur)}") for r, a in entries],
                            "alternative_explanations": ["Approved multi-person or multi-day combined reimbursement claim."],
                        }
                    )

        elif rtype == "disallowed_weekdays":
            bad_days = set(rule["weekdays"])
            for row in records:
                if not _matches_rule_filter(row, rule):
                    continue
                amt = parse_decimal(row.get("amount"), "amount")
                if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
                    continue
                dt = parse_date(row.get("date"), "date", fmt=date_format)
                wd = dt.strftime("%a")
                if wd in bad_days:
                    cur = resolve_currency(row, default_currency)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"RUL-{finding_seq:03d}",
                            "kind": "custom_rule_violation",
                            "rule_id": rid,
                            "status": "corroborated_suspicion",
                            "evidence_confidence": "medium",
                            "currency": cur,
                            "excess_amount": fmt_report_amount(amt, cur),
                            "calculation": f"Rule {rid} ({rdesc}): transaction dated {dt.isoformat()} ({wd}) falls on disallowed weekday.",
                            "citations": [make_citation(row, f"weekday={wd}")],
                            "alternative_explanations": ["Approved weekend client work, travel, or automated billing date."],
                        }
                    )

        elif rtype == "required_fields":
            req_fields = list(rule["fields"])
            for row in records:
                if not _matches_rule_filter(row, rule):
                    continue
                missing = [f for f in req_fields if not str(row.get(f) or "").strip()]
                if missing:
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"RUL-{finding_seq:03d}",
                            "kind": "custom_rule_violation",
                            "rule_id": rid,
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "currency": resolve_currency(row, default_currency, allow_unspecified=True),
                            "excess_amount": None,
                            "calculation": f"Rule {rid} ({rdesc}): record missing required field(s): {', '.join(missing)}.",
                            "citations": [make_citation(row, f"missing={','.join(missing)}")],
                            "alternative_explanations": ["Export schema omitted optional metadata column."],
                        }
                    )

        elif rtype == "fee_ratio_bounds":
            max_ratio = Decimal(str(rule["max_ratio"]))
            fee_tol = parse_optional_decimal(rule.get("tolerance"), "rule.tolerance", default=tolerance)
            gross_col = str(rule.get("gross_field") or "gross_amount")
            fee_col = str(rule.get("fee_field") or "fee_amount")
            for row in records:
                if not _matches_rule_filter(row, rule):
                    continue
                raw_gross = row.get(gross_col)
                if raw_gross is None or not str(raw_gross).strip():
                    continue
                gross = parse_decimal(raw_gross, gross_col)
                fee = parse_optional_decimal(row.get(fee_col), fee_col)
                allowed_fee = gross * max_ratio
                excess = fee - allowed_fee
                if gross > Decimal("0") and excess > fee_tol:
                    cur = resolve_currency(row, default_currency)
                    finding_seq += 1
                    findings.append(
                        {
                            "id": f"RUL-{finding_seq:03d}",
                            "kind": "custom_rule_violation",
                            "rule_id": rid,
                            "status": "verified_discrepancy",
                            "evidence_confidence": "high",
                            "currency": cur,
                            "excess_amount": fmt_report_amount(excess, cur),
                            "calculation": (
                                f"Rule {rid} ({rdesc}): fee {cur} {fmt_report_amount(fee, cur)} on gross {fmt_report_amount(gross, cur)} "
                                f"is {(fee / gross):.4%}, exceeding max ratio {max_ratio:.4%} (excess={fmt_report_amount(excess, cur)})."
                            ),
                            "citations": [make_citation(row, f"fee={fmt_report_amount(fee, cur)}/{fmt_report_amount(gross, cur)}")],
                            "alternative_explanations": ["International card, EMI, or Amex surcharge tier on payment gateway."],
                        }
                    )

    return make_check_result(
        check_name="custom_rules",
        parameters={"recipe_name": recipe.get("name"), "rule_count": len(rules), "default_currency": default_currency},
        input_summary={"records_total": len(records), "violations_count": len(findings)},
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=[],
        untrusted_text_warnings=warnings,
    )


def _cash_direction(row: dict[str, Any]) -> tuple[str, str]:
    """Return "in", "out" or "" plus the label as written. The first readable label decides."""
    written = ""
    for field in _DIRECTION_FIELDS:
        raw = str(row.get(field) or "").strip()
        label = re.sub(r"[\W_]+", " ", raw).strip().lower()
        if label in _MONEY_IN_LABELS:
            return "in", raw
        if label in _MONEY_OUT_LABELS:
            return "out", raw
        written = written or raw
    side = str(row.get("ledger_side") or "").strip().upper()
    return {"AR": "in", "AP": "out"}.get(side, ""), written


def _credit_less_debit(row: dict[str, Any]) -> Decimal | None:
    """Read separate credit and debit columns, or None when the amount column has to be used."""
    credit_raw = row.get("credit_amount")
    debit_raw = row.get("debit_amount")
    cr_txt = str(credit_raw if credit_raw is not None else "").strip()
    dr_txt = str(debit_raw if debit_raw is not None else "").strip()
    if cr_txt or dr_txt:
        cr = parse_optional_decimal(cr_txt, "credit_amount")
        dr = parse_optional_decimal(dr_txt, "debit_amount")
        if cr != Decimal("0") or dr != Decimal("0") or str(row.get("amount") or "").strip() == "":
            return cr - dr
    return None


def _require_readable_directions(rows: list[dict[str, Any]]) -> None:
    """Stop when an unsigned amount cannot be read as money in or money out."""
    unclear: list[tuple[Decimal, str]] = []
    paid_out: list[Decimal] = []
    for row in rows:
        if _credit_less_debit(row) is not None:
            continue
        direction, label = _cash_direction(row)
        amount = parse_decimal(row.get("amount"), field_name="amount")
        if direction == "out" and amount:
            paid_out.append(amount)
        elif not direction:
            unclear.append((amount, label or "(blank)"))
    # The export carries its own signs when money out is negative. Payments shown as positive rule that out.
    if any(amount < 0 for amount in [*paid_out, *(amount for amount, _ in unclear)]) and not any(amount > 0 for amount in paid_out):
        return
    labels = sorted({label for amount, label in unclear if amount > 0})
    if labels:
        shown = ", ".join(repr(label) for label in labels[:8]) + (" and others" if len(labels) > 8 else "")
        raise FinDataError(
            f"Which of these labels mean money in, and which mean money out: {shown}? "
            "Set direction to inflow or outflow for those rows, or supply signed amounts."
        )


def _infer_cashflow_signed_amount(row: dict[str, Any], default_all_outflows: bool) -> Decimal:
    net = _credit_less_debit(row)
    if net is not None:
        return net
    amt = parse_decimal(row.get("amount"), field_name="amount")
    direction, _ = _cash_direction(row)
    rtype_norm = re.sub(r"[\s-]+", "_", str(row.get("record_type") or row.get("doc_type") or "").strip().lower())
    is_rev_doc = rtype_norm in {"credit_note", "cn", "reversal", "refund"}
    incoming = amt.copy_abs()
    outgoing = incoming.copy_negate()
    if direction == "in":
        return outgoing if is_rev_doc else incoming
    if direction == "out":
        return incoming if is_rev_doc else outgoing
    if default_all_outflows and amt > Decimal("0") and not is_credit_or_reversal(row, amt):
        return outgoing
    return amt


def _open_party(row: dict[str, Any]) -> str:
    """Identify the supplier or customer, or return blank when neither is stated."""
    code = first_supplied(row, "vendor_id", "supplier_id", "customer_id", "party_id")
    if code is not None:
        return f"ID:{str(code).strip().upper()}"
    return normalize_name(str(first_supplied(row, "vendor_name", "supplier_name", "customer_name", "party_name") or ""))


def _net_open_credits(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], Decimal, list[dict[str, Any]]]:
    """Take credit notes off the same party's open items, named invoice first and then earliest due.

    Returns the remaining items, the amount taken off, and credits with an amount left over.
    """
    bills = [dict(item) for item in items if not item["is_credit"] and item["amount"] > 0]
    used = Decimal("0")
    left_over: list[dict[str, Any]] = []
    owed_by: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for bill in sorted(bills, key=lambda bill: bill["due_date"]):
        if party := _open_party(bill["row"]):
            owed_by[bill["side"], party].append(bill)
    for credit in items:
        remaining = abs(credit["amount"])
        if not credit["is_credit"] or not remaining or credit["side"] == "UNKNOWN":
            continue
        party = _open_party(credit["row"])
        reference = normalize_id(first_supplied(credit["row"], "invoice_ref", "against_invoice", "original_invoice_no") or "")
        matches = owed_by[credit["side"], party] = [bill for bill in owed_by.get((credit["side"], party), []) if bill["amount"]]
        if reference:
            matches = sorted(matches, key=lambda bill: reference not in {normalize_id(bill["row"].get(key) or "") for key in ("invoice_id", "invoice_no")})
        for bill in matches:
            if not remaining:
                break
            taken = min(remaining, bill["amount"])
            bill["amount"] -= taken
            remaining -= taken
            used += taken
        if remaining:
            left_over.append({**credit, "amount": remaining})
    return [bill for bill in bills if bill["amount"] > 0], used, left_over


def _observed_days(dates: list[date], ref_date: date) -> int:
    """Count the days the payments cover, including the days that follow the last regular payment.

    Rent paid on the 1st of three months covers three months, not the 60 days between the
    first and last payment. The allowance never exceeds a gap already seen in the history, or
    the days that exist between the start of the first month and the forecast date.
    """
    days = sorted(set(dates))
    gaps = sorted((later - earlier).days for earlier, later in zip(days, days[1:]))
    span = (days[-1] - days[0]).days
    if not gaps:
        return 0
    usual = gaps[-1]
    if len(gaps) > 1 and gaps[-2] * 5 < usual * 4:
        usual = gaps[-2]  # One long gap is an exception, not the payment rhythm.
    available = (days[0].day - 1) + max(0, (ref_date - days[-1]).days) + 1
    return max(7, span + min(usual, available))


def _simulate_cashflow_schedule(
    *,
    currency: str,
    start_cash: Decimal,
    ref_date: date,
    horizon_weeks: int,
    use_open_schedule: bool,
    cur_open: list[dict[str, Any]],
    weekly_in: Decimal,
    weekly_out: Decimal,
    cur_txns: list[dict[str, Any]],
    ar_delay_days: int = 0,
    ar_factor: Decimal = Decimal("1"),
) -> tuple[Decimal, dict[str, Any] | None, dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep weekly totals and test dated end-of-day balances within each week."""
    running_cash = start_cash
    schedule: list[dict[str, Any]] = []
    min_bal: Decimal | None = None
    min_week: dict[str, Any] | None = None
    first_neg_week: dict[str, Any] | None = None
    min_week_rows: list[dict[str, Any]] = []

    for w in range(1, horizon_weeks + 1):
        w_start = ref_date + timedelta(days=(w - 1) * 7)
        w_end = ref_date + timedelta(days=w * 7 - 1)
        w_rows: list[dict[str, Any]] = []
        events: dict[date, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
        if use_open_schedule:
            w_in = Decimal("0")
            w_out = Decimal("0")
            for o in cur_open:
                is_ar = o["side"] in {"AR", "RECEIVABLE", "INFLOW"}
                is_ap = o["side"] in {"AP", "PAYABLE", "OUTFLOW"}
                if is_ar:
                    if o["due_date"] >= ref_date:
                        eff_due = o.get("collection_date", o["due_date"]) + timedelta(days=ar_delay_days)
                        if w_start <= eff_due <= w_end:
                            w_in += o["amount"]
                            events[eff_due][0] += o["amount"]
                            w_rows.append(o["row"])
                elif is_ap and ((w == 1 and o["due_date"] < w_start) or (w_start <= o["due_date"] <= w_end)):
                    w_out += o["amount"]
                    events[max(w_start, o["due_date"])][1] += o["amount"]
                    w_rows.append(o["row"])
        else:
            w_in = weekly_in
            w_out = weekly_out
            w_rows = [t["row"] for t in cur_txns[-3:]]

        if ar_factor != 1:
            w_in = quantize_money(Fraction(w_in) * Fraction(ar_factor), currency)
        open_w = running_cash
        close_w = open_w + w_in - w_out
        running_cash = close_w
        w_entry: dict[str, Any] = {
            "week": w,
            "week_start": w_start.isoformat(),
            "week_end": w_end.isoformat(),
            "opening_cash": fmt_report_amount(open_w, currency),
            "projected_inflows": fmt_report_amount(w_in, currency),
            "projected_outflows": fmt_report_amount(w_out, currency),
            "closing_cash": fmt_report_amount(close_w, currency),
        }
        low = close_w
        if events:
            dated: dict[str, str] = {}
            receipts = payments = Decimal("0")
            for day, (incoming, outgoing) in sorted(events.items()):
                receipts += incoming
                payments += outgoing
                # Apply stress to the cumulative inflow, never round individual invoices.
                received = receipts if ar_factor == 1 else quantize_money(Fraction(receipts) * Fraction(ar_factor), currency)
                balance = open_w + received - payments
                dated[day.isoformat()] = fmt_report_amount(balance, currency)
                low = min(low, balance)
            w_entry["dated_closes"] = dated
        schedule.append(w_entry)
        if min_bal is None or low < min_bal:
            min_bal = low
            min_week = w_entry
            min_week_rows = list(w_rows)
        if low < Decimal("0") and first_neg_week is None:
            first_neg_week = w_entry

    return (min_bal if min_bal is not None else start_cash), min_week, first_neg_week, min_week_rows, schedule


def _withhold_balances(schedule: list[dict[str, Any]], scenarios: dict[str, dict[str, Any]]) -> None:
    """Show weekly amounts as unknown. Level balances would look like safe cash."""
    for week in schedule:
        week.update(dict.fromkeys(("opening_cash", "projected_inflows", "projected_outflows", "closing_cash")))
    for scenario in scenarios.values():
        scenario.update(dict.fromkeys(scenario))


_MIN_PAID_INVOICES = 3


def _party_keys(row: dict[str, Any]) -> list[str]:
    """Every way a row names its customer, so an ID in one file and a name in another still meet."""
    code = first_supplied(row, "customer_id", "party_id")
    name = normalize_name(str(first_supplied(row, "customer_name", "party_name") or ""))
    return [key for key in (f"ID:{str(code).strip().upper()}" if code is not None else "", name) if key]


def _usual_days_late(paid: list[dict[str, Any]], cutoff: date, date_format: str) -> tuple[dict[str, tuple[int, int]], int]:
    """Median days late for each customer with enough paid invoices, with the sample size, and the rows left out.

    Early payers count as on time, so the forecast never brings cash forward.
    """
    seen: dict[str, list[Decimal]] = defaultdict(list)
    left_out = 0
    for row in paid:
        due_raw, paid_raw = first_supplied(row, "due_date"), first_supplied(row, "payment_date", "paid_date", "receipt_date")
        keys = _party_keys(row)
        if due_raw is None or paid_raw is None or not keys:
            left_out += 1
            continue
        paid_on = parse_date(paid_raw, "payment_date", fmt=date_format)
        if paid_on > cutoff:
            left_out += 1
            continue
        for key in keys:
            seen[key].append(Decimal((paid_on - parse_date(due_raw, "due_date", fmt=date_format)).days))
    usual = {key: (max(0, int(decimal_median(days).to_integral_value(rounding=ROUND_CEILING))), len(days))
             for key, days in seen.items() if len(days) >= _MIN_PAID_INVOICES}
    return usual, left_out


def _with_usual_timing(items: list[dict[str, Any]], usual: dict[str, tuple[int, int]], ref_date: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Move each upcoming customer invoice by that customer's usual delay. Returns the items, the samples used and the invoices with no sample."""
    moved: list[dict[str, Any]] = []
    samples: dict[str, dict[str, Any]] = {}
    without = 0
    for item in items:
        if item["side"] != "AR" or item["due_date"] < ref_date:
            moved.append(item)
            continue
        found = next((usual[key] for key in _party_keys(item["row"]) if key in usual), None)
        if found is None:
            without += 1
            moved.append(item)
            continue
        days, count = found
        samples[item["party"]] = {"customer": item["party"], "usual_days_late": days, "paid_invoices_used": count}
        moved.append({**item, "collection_date": max(item["collection_date"], item["due_date"] + timedelta(days=days))})
    return moved, sorted(samples.values(), key=lambda row: str(row["customer"])), without


def cash_outlook(weeks: list[dict[str, Any]], floor: Decimal, currency: str) -> dict[str, Any]:
    """Compare dated closes when known, retaining weekly-only/legacy forecasts."""
    if not weeks or any(w.get("closing_cash") in (None, "") or w.get("week") is None for w in weeks):
        return {}
    balances = []
    for week in weeks:
        for day, amount in sorted(week.get("dated_closes", {}).items()):
            balances.append((parse_decimal(amount, "dated close"), week, day))
        balances.append((parse_decimal(week["closing_cash"], "closing_cash"), week, ""))
    low, trough, _ = min(balances, key=lambda pair: pair[0])
    first, when = next(((w, day) for balance, w, day in balances if balance < floor), ({}, ""))
    return {
        "first_below_week": first.get("week"),
        **({"first_below_date": when} if when else {}),
        "first_below_start": first.get("week_start"),
        "first_below_end": first.get("week_end"),
        "trough_week": trough["week"],
        "trough_cash": fmt_report_amount(low, currency),
        "projected_gap": fmt_report_amount(max(Decimal("0"), floor - low), currency),
    }


def check_cfo_cashflow_forecast(
    transactions: list[dict[str, Any]],
    *,
    open_invoices: list[dict[str, Any]] | None = None,
    paid_invoices: list[dict[str, Any]] | None = None,
    cash_balance: Decimal | str | None = None,
    cash_balance_date: str | None = None,
    as_of_date: str | None = None,
    horizon_weeks: int = 13,
    min_runway_weeks: Decimal = Decimal("12"),
    min_cash_buffer: Decimal | str = Decimal("0"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Build historical burn/runway metrics and a deterministic 13-week rolling CFO cash flow schedule.

    paid_invoices is optional: customer invoices with due_date and payment_date. It adds the scenario
    usual_payment_timing. The main schedule always uses due dates.
    """
    if horizon_weeks < 1:
        raise ValueError("horizon_weeks must be >= 1")
    all_rows = list(transactions) + list(open_invoices or []) + list(paid_invoices or [])
    entities = {ledger_scope(row)[0] for row in all_rows} - {""}
    if len(entities) > 1:
        raise FinDataError("Use one entity's cash history and open items per forecast. Select the entity with --scope-json.")
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    finding_seq = 0

    def parse_anchor(value: str, field: str) -> date:
        try:
            return parse_date(value, field, fmt=date_format)
        except (FinDataError, ValueError):
            return parse_date(value, field, fmt="%Y-%m-%d")

    balance_date = parse_anchor(cash_balance_date, "cash_balance_date") if cash_balance_date else None
    cutoff = parse_anchor(as_of_date, "as_of_date") if as_of_date else balance_date
    if cash_balance not in (None, "") and balance_date is not None and cutoff != balance_date:
        raise FinDataError("Opening cash must be dated on the forecast as-of date. Supply the closing balance for that date.")
    dated_transactions = [
        (parse_date(row.get("date"), field_name="date", fmt=date_format), row)
        for row in transactions
    ]
    eligible_transactions = [(dt, row) for dt, row in dated_transactions if cutoff is None or dt <= cutoff]
    future_transaction_count = len(dated_transactions) - len(eligible_transactions)
    if future_transaction_count:
        coverage.append({
            "kind": "post_cutoff_transactions_excluded",
            "detail": f"Excluded {future_transaction_count} bank transaction(s) dated after the forecast as-of date.",
        })

    explicit_direction_or_negative = any(
        (
            str(
                r.get("direction")
                or r.get("cashflow_type")
                or r.get("txn_type")
                or r.get("dc")
                or r.get("dr_cr")
                or r.get("ledger_side")
                or ""
            ).strip()
            or (
                (
                    str(r.get("credit_amount") if r.get("credit_amount") is not None else "").strip() != ""
                    or str(r.get("debit_amount") if r.get("debit_amount") is not None else "").strip() != ""
                )
                and (
                    parse_optional_decimal(r.get("credit_amount"), "credit_amount") != Decimal("0")
                    or parse_optional_decimal(r.get("debit_amount"), "debit_amount") != Decimal("0")
                    or str(r.get("amount") or "").strip() == ""
                )
            )
            or parse_optional_decimal(r.get("amount"), "amount") < Decimal("0")
        )
        for _, r in eligible_transactions
    )
    default_all_outflows = bool(eligible_transactions) and not explicit_direction_or_negative
    if default_all_outflows:
        coverage.append(
            {
                "kind": "unsigned_transactions_assumed_outflows",
                "detail": (
                    "Historical transactions contained only positive unsigned amounts with no direction/credit/debit "
                    "columns; treated as cash outflows for burn/runway calculation."
                ),
            }
        )

    if not default_all_outflows:
        _require_readable_directions([row for _, row in eligible_transactions])

    parsed_txns: list[dict[str, Any]] = []
    max_seen_dt: date | None = None
    for dt, row in eligible_transactions:
        signed_amt = _infer_cashflow_signed_amount(row, default_all_outflows)
        cur = resolve_currency(row, default_currency)
        max_seen_dt = dt if max_seen_dt is None else max(max_seen_dt, dt)
        parsed_txns.append({"row": row, "date": dt, "ym": dt.strftime("%Y-%m"), "signed_amt": signed_amt, "currency": cur})

    parsed_open: list[dict[str, Any]] = []
    cf_assumed_due = 0
    future_open_count = 0
    for row in open_invoices or []:
        # Preserve invoice issue dates. A dated commitment list can instead supply
        # the date a planned obligation was known, separately from when it is due.
        known = str(row.get("known_on") or "").strip()
        if known and not str(row.get("due_date") or "").strip():
            raise FinDataError("A known commitment needs a separate due_date for cash timing.")
        inv_dt = parse_date(row.get("date") or known, field_name="open_invoice.date or known_on", fmt=date_format)
        if known:
            inv_dt = max(inv_dt, parse_anchor(known, "open_invoice.known_on"))
        if cutoff is not None and inv_dt > cutoff:
            future_open_count += 1
            continue
        amt = parse_decimal(row.get("amount"), field_name="open_invoice.amount")
        due_raw = str(row.get("due_date") or "").strip()
        if due_raw:
            due_dt = parse_date(due_raw, field_name="open_invoice.due_date", fmt=date_format)
        else:
            due_dt = inv_dt + timedelta(days=30)
            # Credits are set against open items, so their own due date does not matter.
            cf_assumed_due += not (amt <= Decimal("0") or is_credit_or_reversal(row, amt))
        cur = resolve_currency(row, default_currency)
        side, side_inferred = _resolve_open_item_side(row)
        collection_date = due_dt
        earliest = str(row.get("earliest_receipt_date") or "").strip()
        if earliest and side in {"AR", "RECEIVABLE", "INFLOW"}:
            collection_date = max(due_dt, parse_anchor(earliest, "open_invoice.earliest_receipt_date"))
        max_seen_dt = inv_dt if max_seen_dt is None else max(max_seen_dt, inv_dt)
        parsed_open.append(
            {
                "row": row,
                "id": record_id_of(row),
                "collection_date": collection_date,
                "party": str(row.get("vendor_name") or row.get("customer_name") or vendor_key(row)).strip(),
                "side": side,
                "side_inferred": side_inferred,
                "inv_date": inv_dt,
                "due_date": due_dt,
                "amount": amt,
                "currency": cur,
                "is_credit": amt <= Decimal("0") or is_credit_or_reversal(row, amt),
            }
        )
    if future_open_count:
        coverage.append({
            "kind": "post_cutoff_open_items_excluded",
            "detail": f"Excluded {future_open_count} item(s) issued or learned after the forecast date. "
                      "For an existing commitment, map the evidence date to known_on and payment date to due_date. "
                      "Do not use this projection to confirm cover for excluded payments.",
        })
    coverage.extend(_direction_limits(parsed_open))
    if cf_assumed_due:
        coverage.append(
            {
                "kind": "open_items_due_date_assumed_30d",
                "detail": f"Confirm the due dates for {cf_assumed_due} open item(s). The forecast assumes 30 days from the invoice date.",
            }
        )

    if cutoff is not None:
        ref_date = cutoff
    else:
        ref_date = max_seen_dt or date.today()
        coverage.append(
            {
                "kind": "as_of_date_inferred",
                "detail": f"No --as-of-date or --cash-balance-date supplied; forecast anchor inferred as {ref_date.isoformat()}.",
            }
        )

    cur_counts: dict[str, int] = defaultdict(int)
    for t in parsed_txns:
        cur_counts[t["currency"]] += 1
    for o in parsed_open:
        cur_counts[o["currency"]] += 1
    def_cur_up = str(default_currency or "").strip().upper() or "UNSPECIFIED"
    opening_cash = (
        parse_decimal(cash_balance, "cash_balance")
        if cash_balance not in (None, "")
        else None
    )
    balance_currency = resolve_currency({"amount": cash_balance, "currency": default_currency}, allow_unspecified=True) if opening_cash is not None else "UNSPECIFIED"
    currencies = sorted(cur_counts) or [balance_currency if balance_currency != "UNSPECIFIED" else def_cur_up]
    primary_cur = max(currencies, key=lambda c: (cur_counts.get(c, 0), c == def_cur_up))
    if opening_cash is not None:
        if balance_currency != "UNSPECIFIED" and balance_currency not in currencies:
            raise FinDataError(f"Opening cash currency {balance_currency} does not match the forecast records. Supply a balance in a forecast currency.")
        if balance_currency == "UNSPECIFIED" and len(currencies) > 1:
            raise FinDataError("The opening cash balance needs an explicit currency. Set --default-currency to its currency for a mixed-currency forecast.")
        if balance_currency != "UNSPECIFIED":
            primary_cur = balance_currency
    min_runway = parse_decimal(min_runway_weeks, "min_runway_weeks")
    buffer_currency = resolve_currency({"amount": min_cash_buffer}, primary_cur)
    if buffer_currency != primary_cur:
        raise FinDataError(f"Minimum cash buffer currency {buffer_currency} does not match the forecast currency {primary_cur}.")
    cash_buffer = parse_decimal(min_cash_buffer, "min_cash_buffer") if min_cash_buffer not in (None, "") else Decimal("0")

    # Historical monthly rollups & burn rate per currency
    monthly_cashflow: dict[str, dict[str, dict[str, str]]] = {}
    historical_summary: dict[str, dict[str, Any]] = {}
    rolling_schedules: dict[str, list[dict[str, Any]]] = {}
    stress_scenarios: dict[str, dict[str, Any]] = {}
    timing_samples: dict[str, dict[str, Any]] = {}
    usual_days, unread_paid = _usual_days_late(paid_invoices or [], ref_date, date_format)
    if unread_paid:
        coverage.append({"kind": "paid_invoices_left_out", "count": unread_paid,
                         "detail": f"{unread_paid} paid invoice(s) lack a customer, due date or payment date, or were paid after the forecast date. They are not used for usual payment timing."})

    for cur in currencies:
        cur_txns = [t for t in parsed_txns if t["currency"] == cur]
        m_in: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        m_out: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        for t in cur_txns:
            if t["signed_amt"] >= Decimal("0"):
                m_in[t["ym"]] += t["signed_amt"]
            else:
                m_out[t["ym"]] += abs(t["signed_amt"])
        months_cur = sorted(set(m_in.keys()) | set(m_out.keys()))
        monthly_cashflow[cur] = {
            ym: {
                "inflows": fmt_report_amount(m_in[ym], cur),
                "outflows": fmt_report_amount(m_out[ym], cur),
                "net_cashflow": fmt_report_amount(m_in[ym] - m_out[ym], cur),
            }
            for ym in months_cur
        }

        tot_in = sum(m_in.values(), Decimal("0"))
        tot_out = sum(m_out.values(), Decimal("0"))
        obs_days = _observed_days([t["date"] for t in cur_txns], ref_date) if cur_txns else 0
        obs_weeks = Decimal(obs_days) / 7
        weekly_in = quantize_money(Fraction(tot_in) * 7 / obs_days, cur) if obs_days else Decimal("0")
        weekly_out = quantize_money(Fraction(tot_out) * 7 / obs_days, cur) if obs_days else Decimal("0")
        weekly_net_burn = weekly_out - weekly_in
        pace_unknown = bool(cur_txns) and not obs_days
        all_open = [o for o in parsed_open if o["currency"] == cur]
        use_open_schedule = any(not o["is_credit"] and o["amount"] > Decimal("0") for o in all_open)
        history_gap = (f"The {cur} history has payments on one date only, so weekly cash use and runway are unknown. "
                       "Supply at least two months of bank history.") if pace_unknown else None
        if history_gap and not use_open_schedule:  # Dated open items do not rest on the history.
            coverage.append({"kind": "cash_history_too_short", "currency": cur, "detail": history_gap})
        cur_open, credit_used, credit_left = _net_open_credits(all_open)
        if credit_used:
            coverage.append({
                "kind": "open_credits_netted", "currency": cur, "amount": fmt_report_amount(credit_used, cur),
                "detail": f"Credit notes of {cur} {fmt_report_amount(credit_used, cur)} are taken off the same party's open items, "
                          "using the named invoice first and then the earliest due. Confirm that they can be used this way.",
            })
        if credit_left:
            left_total = sum((o["amount"] for o in credit_left), Decimal("0"))
            coverage.append({
                "kind": "open_credits_left_out", "currency": cur, "amount": fmt_report_amount(left_total, cur),
                "detail": f"{len(credit_left)} credit note(s) with {cur} {fmt_report_amount(left_total, cur)} unused have no matching "
                          "open item for the same party, so the forecast leaves that amount out. Confirm how they will be settled.",
                "citations": [make_citation(o["row"]) for o in credit_left[:6]],
            })
        overdue_ar = Decimal("0")
        overdue_ap = Decimal("0")
        upcoming_ar = Decimal("0")
        upcoming_ap = Decimal("0")
        for o in cur_open:
            is_ar = o["side"] in {"AR", "RECEIVABLE", "INFLOW"}
            is_ap = o["side"] in {"AP", "PAYABLE", "OUTFLOW"}
            if not (is_ar or is_ap):
                continue
            if o["due_date"] < ref_date:
                if is_ar:
                    overdue_ar += o["amount"]
                else:
                    overdue_ap += o["amount"]
            elif o["collection_date"] < ref_date + timedelta(days=horizon_weeks * 7):
                if is_ar:
                    upcoming_ar += o["amount"]
                else:
                    upcoming_ap += o["amount"]

        has_balance_basis = opening_cash is not None and cur == primary_cur
        # Without an opening, the simulator accumulates relative movements only.
        start_cash = opening_cash if (opening_cash is not None and cur == primary_cur) else Decimal("0")
        runway_weeks: Decimal | None = None
        if has_balance_basis and weekly_net_burn > Decimal("0"):
            runway_weeks = (start_cash / weekly_net_burn).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            target_cash = weekly_net_burn * min_runway
            if start_cash < target_cash:
                finding_seq += 1
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "short_cash_runway",
                        "status": "unexplained_anomaly",
                        "basis": "forecast",
                        "evidence_confidence": "medium",
                        "currency": cur,
                        "runway_weeks": str(runway_weeks),
                        "weekly_net_burn": fmt_report_amount(weekly_net_burn, cur),
                        "opening_cash": fmt_report_amount(start_cash, cur),
                        "excess_amount": fmt_report_amount(target_cash - start_cash, cur),
                        "calculation": (
                            f"At {cur} {fmt_report_amount(weekly_net_burn, cur)} net burn per week, "
                            f"{min_runway} weeks require {cur} {fmt_report_amount(target_cash, cur)}. "
                            f"Opening cash is {cur} {fmt_report_amount(start_cash, cur)}."
                        ),
                        "citations": [make_citation(t["row"], f"{cur} {fmt_report_amount(t['signed_amt'], cur)}") for t in cur_txns[-5:]],
                        "alternative_explanations": [
                            "Historical outflows include one-time capex, annual advance tax, or pending equity/debt drawdown not reflected in cash balance.",
                        ],
                    }
                )

        if overdue_ar > Decimal("0"):
            coverage.append(
                {
                    "kind": "overdue_ar_excluded_from_assumed_collections",
                    "currency": cur,
                    "amount": fmt_report_amount(overdue_ar, cur),
                    "detail": (
                        f"{cur} {fmt_report_amount(overdue_ar, cur)} in past-due AR receivables is excluded from guaranteed Week-1..13 "
                        "collections so delayed collections do not mask a working-capital cash crunch."
                    ),
                }
            )

        historical_summary[cur] = {
            "forecast_basis": "dated_open_items" if use_open_schedule else "historical_average",
            "total_inflows": fmt_report_amount(tot_in, cur),
            "total_outflows": fmt_report_amount(tot_out, cur),
            "observed_days": obs_days,
            "observed_weeks": str(obs_weeks.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "weekly_avg_inflow": None if pace_unknown else fmt_report_amount(weekly_in, cur),
            "weekly_avg_outflow": None if pace_unknown else fmt_report_amount(weekly_out, cur),
            "weekly_net_burn": None if pace_unknown else fmt_report_amount(weekly_net_burn, cur),
            "runway_weeks": str(runway_weeks) if runway_weeks is not None else None,
            **({"runway_unknown_reason": history_gap} if history_gap else {}),
            "open_ar_upcoming": fmt_report_amount(upcoming_ar, cur),
            "open_ap_upcoming": fmt_report_amount(upcoming_ap, cur),
            "open_ar_overdue_excluded": fmt_report_amount(overdue_ar, cur),
            "open_ap_overdue_due_week1": fmt_report_amount(overdue_ap, cur),
            "working_capital_net_gap_13w": fmt_report_amount(upcoming_ar - upcoming_ap - overdue_ap, cur),
        }

        # Build 13-week rolling forecast schedule + AR stress tests via shared simulator
        min_bal, min_week, first_neg_week, min_week_rows, schedule = _simulate_cashflow_schedule(
            currency=cur,
            start_cash=start_cash,
            ref_date=ref_date,
            horizon_weeks=horizon_weeks,
            use_open_schedule=use_open_schedule,
            cur_open=cur_open,
            weekly_in=weekly_in,
            weekly_out=weekly_out,
            cur_txns=cur_txns,
        )
        rolling_schedules[cur] = schedule

        d_min, d_min_wk, d_first_neg, d_rows, _ = _simulate_cashflow_schedule(
            currency=cur,
            start_cash=start_cash,
            ref_date=ref_date,
            horizon_weeks=horizon_weeks,
            use_open_schedule=use_open_schedule,
            cur_open=cur_open,
            weekly_in=weekly_in,
            weekly_out=weekly_out,
            cur_txns=cur_txns,
            ar_delay_days=14,
        )
        h_min, h_min_wk, h_first_neg, _, _ = _simulate_cashflow_schedule(
            currency=cur,
            start_cash=start_cash,
            ref_date=ref_date,
            horizon_weeks=horizon_weeks,
            use_open_schedule=use_open_schedule,
            cur_open=cur_open,
            weekly_in=weekly_in,
            weekly_out=weekly_out,
            cur_txns=cur_txns,
            ar_factor=Decimal("0.80"),
        )
        stress_scenarios[cur] = {
            "ar_delayed_2_weeks": {
                "trough_week": d_min_wk["week"] if d_min_wk else 1,
                "trough_closing_cash": fmt_report_amount(d_min, cur),
                "first_negative_week": d_first_neg["week"] if d_first_neg else None,
                "breaches_zero": d_first_neg is not None,
            },
            "ar_haircut_20pct": {
                "trough_week": h_min_wk["week"] if h_min_wk else 1,
                "trough_closing_cash": fmt_report_amount(h_min, cur),
                "first_negative_week": h_first_neg["week"] if h_first_neg else None,
                "breaches_zero": h_first_neg is not None,
            },
        }

        if paid_invoices and use_open_schedule:
            timed_open, samples, without_history = _with_usual_timing(cur_open, usual_days, ref_date)
            timing_samples[cur] = {"customers": samples, "open_invoices_without_enough_history": without_history, "paid_invoices_needed": _MIN_PAID_INVOICES}
            if without_history:
                coverage.append({"kind": "usual_payment_timing_partial", "currency": cur, "count": without_history,
                                 "detail": f"{without_history} open invoice(s) belong to customers with fewer than {_MIN_PAID_INVOICES} paid invoices. They keep their due dates in the usual-timing case."})
            if samples:
                u_min, u_min_wk, u_first_neg, _, _ = _simulate_cashflow_schedule(
                    currency=cur, start_cash=start_cash, ref_date=ref_date, horizon_weeks=horizon_weeks, use_open_schedule=True,
                    cur_open=timed_open, weekly_in=weekly_in, weekly_out=weekly_out, cur_txns=cur_txns,
                )
                stress_scenarios[cur]["usual_payment_timing"] = {
                    "trough_week": u_min_wk["week"] if u_min_wk else 1,
                    "trough_closing_cash": fmt_report_amount(u_min, cur),
                    "first_negative_week": u_first_neg["week"] if u_first_neg else None,
                    "breaches_zero": u_first_neg is not None,
                }

        if not has_balance_basis:
            coverage.append({
                "kind": "opening_cash_balance_missing", "currency": cur,
                "detail": f"Supply the {cur} bank balance on {ref_date.isoformat()} to estimate available cash. "
                          f"Use {cur} 0 only if the balance was zero.",
            })
            if pace_unknown and not use_open_schedule:
                _withhold_balances(schedule, stress_scenarios[cur])
                continue
            for week in schedule:
                week.pop("dated_closes", None)
                week["cumulative_net_movement"] = week["closing_cash"]
                week["opening_cash"] = week["closing_cash"] = None
            for scenario in stress_scenarios[cur].values():
                scenario["lowest_cumulative_net_movement"] = scenario["trough_closing_cash"]
                scenario.update(trough_closing_cash=None, trough_week=None, first_negative_week=None, breaches_zero=None)
            continue

        if pace_unknown and not use_open_schedule and start_cash >= max(cash_buffer, Decimal("0")):
            _withhold_balances(schedule, stress_scenarios[cur])
            continue

        outlook = cash_outlook(schedule, cash_buffer, cur)
        historical_summary[cur]["cash_outlook"] = outlook
        if first_neg_week is not None and min_week is not None:
            finding_seq += 1
            crunch_drivers = min_week_rows or [t["row"] for t in cur_txns[-5:]]
            findings.append(
                {
                    "id": f"OPS-{finding_seq:03d}",
                    "kind": "projected_cash_crunch",
                    "basis": "forecast",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "horizon_weeks": horizon_weeks,
                    "first_below_week": outlook["first_below_week"],
                    "currency": cur,
                    "first_negative_week": first_neg_week["week"],
                    "trough_week": min_week["week"],
                    "trough_closing_cash": fmt_report_amount(min_bal, cur),
                    "excess_amount": fmt_report_amount(abs(min_bal), cur),
                    "calculation": (
                        f"{horizon_weeks}-week rolling CFO cash flow projects deficit starting Week {first_neg_week['week']} "
                        f"({first_neg_week['week_start']}..{first_neg_week['week_end']}) with trough {cur} {fmt_report_amount(min_bal, cur)} "
                        f"in Week {min_week['week']} (peak funding shortfall = {cur} {fmt_report_amount(abs(min_bal), cur)})."
                    ),
                    "citations": [make_citation(r) for r in crunch_drivers[:6]],
                    "alternative_explanations": [
                        "Approved credit line drawdown, overdue AR recovery before the trough week, or re-phased vendor AP terms.",
                    ],
                }
            )
        elif (
            cash_buffer > Decimal("0")
            and Decimal("0") <= min_bal < cash_buffer
            and min_week is not None
        ):
            finding_seq += 1
            shortfall = cash_buffer - min_bal
            buf_drivers = min_week_rows or [t["row"] for t in cur_txns[-5:]]
            findings.append(
                {
                    "id": f"OPS-{finding_seq:03d}",
                    "kind": "cash_buffer_breach",
                    "basis": "forecast",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "horizon_weeks": horizon_weeks,
                    "first_below_week": outlook["first_below_week"],
                    "currency": cur,
                    "trough_week": min_week["week"],
                    "trough_closing_cash": fmt_report_amount(min_bal, cur),
                    "min_cash_buffer": fmt_report_amount(cash_buffer, cur),
                    "excess_amount": fmt_report_amount(shortfall, cur),
                    "calculation": (
                        f"Cash first falls below the minimum in week {outlook['first_below_week']}. "
                        f"The projected low of {cur} {fmt_report_amount(min_bal, cur)} in Week {min_week['week']} "
                        f"dips below configured operating safety buffer {cur} {fmt_report_amount(cash_buffer, cur)} by {fmt_report_amount(shortfall, cur)}."
                    ),
                    "citations": [make_citation(r) for r in buf_drivers[:6]],
                    "alternative_explanations": [
                        "Planned working-capital drawdown before seasonal inflows or undrawn overdraft facility available.",
                    ],
                }
            )

        if (
            use_open_schedule
            and upcoming_ar > Decimal("0")
            and first_neg_week is None
            and d_first_neg is not None
            and d_min_wk is not None
        ):
            finding_seq += 1
            stress_drivers = d_rows or [t["row"] for t in cur_txns[-5:]] or [o["row"] for o in cur_open[:5]]
            findings.append(
                {
                    "id": f"OPS-{finding_seq:03d}",
                    "kind": "cashflow_stress_vulnerability",
                    "basis": "forecast",
                    "horizon_weeks": horizon_weeks,
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "currency": cur,
                    "first_negative_week": d_first_neg["week"],
                    "trough_week": d_min_wk["week"],
                    "trough_closing_cash": fmt_report_amount(d_min, cur),
                    "excess_amount": fmt_report_amount(abs(d_min), cur),
                    "calculation": (
                        f"Base {horizon_weeks}-week forecast stays at or above zero, but a 14-day AR collection slip turns Week {d_first_neg['week']} "
                        f"negative with trough {cur} {fmt_report_amount(d_min, cur)} in Week {d_min_wk['week']}."
                    ),
                    "citations": [make_citation(r) for r in stress_drivers[:6]],
                    "alternative_explanations": [
                        "Customers under irrevocable LC / autopay mandates with negligible collection slippage risk, or undrawn credit line available.",
                    ],
                }
            )

    return make_check_result(
        check_name="cfo_cashflow",
        parameters={
            "as_of_date": ref_date.isoformat(),
            "horizon_weeks": horizon_weeks,
            "min_runway_weeks": str(min_runway),
            "min_cash_buffer": fmt_report_amount(cash_buffer, primary_cur),
            "opening_cash": fmt_report_amount(opening_cash, primary_cur) if opening_cash is not None else None,
            "opening_cash_currency": primary_cur if opening_cash is not None else None,
            "entity_id": next(iter(entities), None),
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "transactions_total": len(parsed_txns),
            "open_invoices_total": len(parsed_open),
            "historical_monthly_cashflow": monthly_cashflow,
            "currency_summary": historical_summary,
            "rolling_13_week_forecast": rolling_schedules,
            "stress_scenarios": stress_scenarios,
            **({"usual_payment_timing": timing_samples} if paid_invoices else {}),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
