"""Monthly spend spikes, AR/AP ageing, Section 40A(3) cash limits, and declarative custom rules."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from finmath import (
    detect_prompt_injection_markers,
    fmt_money,
    is_credit_or_reversal,
    is_petty_cash,
    make_check_result,
    make_citation,
    parse_date,
    parse_decimal,
    parse_optional_decimal,
    record_id_of,
    resolve_currency,
    vendor_key,
)
from profile_manager import validate_recipe_doc


def check_finance_ops_summary(
    transactions: list[dict[str, Any]],
    *,
    open_invoices: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    spike_pct: Decimal = Decimal("30"),
    min_spike_amount: Decimal = Decimal("10000"),
    cash_daily_limit: Decimal | None = None,
    overdue_alert_days: int = 60,
    ageing_basis: str = "due_date",
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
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
    cash_by_day: dict[tuple[str, date, str], list[dict[str, Any]]] = defaultdict(list)
    seen_months: set[str] = set()

    for row in transactions:
        amt = parse_decimal(row.get("amount"), field_name="amount")
        dt = parse_date(row.get("date"), field_name="date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        is_rev = is_credit_or_reversal(row, amt)
        signed_amt = -abs(amt) if is_rev else amt
        ym = dt.strftime("%Y-%m")
        seen_months.add(ym)
        vkey = vendor_key(row)
        vname = str(row.get("vendor_name") or vkey).strip()
        monthly_totals[cur][ym] += signed_amt
        vendor_totals[(cur, vname)] += signed_amt
        vendor_monthly[(cur, vkey)][ym].append({"row": row, "amount": signed_amt, "date": dt, "vendor_name": vname})

        pmode = str(row.get("payment_mode") or "").strip().lower()
        is_cash_mode = ("cash" in pmode) or (
            not pmode and is_petty_cash(vname, row.get("memo"), row.get("record_type"))
        )
        if cash_daily_limit is not None and not is_rev and amt > Decimal("0") and is_cash_mode:
            cash_by_day[(vkey, dt, cur)].append({"row": row, "amount": amt, "vendor_name": vname})

    # 1. Vendor spend spike check across every month with a positive prior average baseline
    if len(seen_months) >= 2:
        sorted_months = sorted(seen_months)
        spike_mult = Decimal("1") + (spike_pct / Decimal("100"))
        for (cur, vkey), months_map in sorted(vendor_monthly.items()):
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
                prior_sum = sum((x["amount"] for m in prior_months for x in months_map[m]), Decimal("0"))
                prior_avg = prior_sum / Decimal(len(prior_months))
                if prior_avg <= Decimal("0"):
                    continue
                delta = cur_amt - prior_avg
                if cur_amt >= prior_avg * spike_mult and delta >= min_spike_amount:
                    finding_seq += 1
                    vname = cur_items[0]["vendor_name"]
                    findings.append(
                        {
                            "id": f"OPS-{finding_seq:03d}",
                            "kind": "vendor_spend_spike",
                            "status": "unexplained_anomaly",
                            "evidence_confidence": "medium",
                            "vendor_key": vkey,
                            "vendor_name": vname,
                            "currency": cur,
                            "month": cur_month,
                            "excess_amount": fmt_money(delta),
                            "calculation": (
                                f"{vname} net spend in {cur_month} is {cur} {fmt_money(cur_amt)} vs prior "
                                f"{len(prior_months)}-month average {fmt_money(prior_avg)} (+{fmt_money(delta)})."
                            ),
                            "citations": [make_citation(x["row"], f"{cur_month}={fmt_money(x['amount'])}") for x in cur_items],
                            "alternative_explanations": [
                                "Annual SaaS/insurance renewal, seasonal inventory stock-up, or approved expansion.",
                            ],
                        }
                    )

    # 2. Daily cash-limit check (e.g., India Sec 40A(3) > Rs 10,000/day per vendor)
    if cash_daily_limit is not None:
        limit = parse_decimal(cash_daily_limit, "cash_daily_limit")
        for (vkey, dt, cur), items in sorted(cash_by_day.items()):
            day_sum = sum((i["amount"] for i in items), Decimal("0"))
            if day_sum > limit:
                finding_seq += 1
                vname = items[0]["vendor_name"]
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
                        "excess_amount": fmt_money(day_sum),
                        "calculation": (
                            f"{len(items)} cash disbursement(s) to {vname} on {dt.isoformat()} total "
                            f"{cur} {fmt_money(day_sum)}, exceeding daily limit {fmt_money(limit)}."
                        ),
                        "citations": [make_citation(i["row"], f"cash {fmt_money(i['amount'])}") for i in items],
                        "alternative_explanations": [
                            "Confirm with your Chartered Accountant whether statutory exceptions (e.g., Rule 6DD) apply or disallowance risk exists.",
                        ],
                    }
                )

    # 3. AR / AP ageing buckets
    ageing_summary: dict[str, dict[str, str]] = {}
    if open_invoices:
        parsed_open: list[dict[str, Any]] = []
        max_seen_dt: date | None = None
        for row in open_invoices:
            amt = parse_decimal(row.get("amount"), field_name="open_invoice.amount")
            inv_dt = parse_date(row.get("date"), field_name="open_invoice.date", fmt=date_format)
            due_raw = str(row.get("due_date") or "").strip()
            due_dt = parse_date(due_raw, field_name="open_invoice.due_date", fmt=date_format) if due_raw else (inv_dt + timedelta(days=30))
            cur = resolve_currency(row, default_currency)
            max_seen_dt = inv_dt if max_seen_dt is None else max(max_seen_dt, inv_dt)
            parsed_open.append(
                {
                    "row": row,
                    "id": record_id_of(row),
                    "party": str(row.get("vendor_name") or row.get("customer_name") or vendor_key(row)).strip(),
                    "side": str(row.get("ledger_side") or "AR").strip().upper(),
                    "inv_date": inv_dt,
                    "due_date": due_dt,
                    "anchor_date": inv_dt if ageing_basis == "invoice_date" else due_dt,
                    "is_credit": amt <= Decimal("0") or is_credit_or_reversal(row, amt),
                    "amount": amt,
                    "currency": cur,
                }
            )
        if as_of_date:
            try:
                ref_date = parse_date(as_of_date, "as_of_date", fmt=date_format)
            except Exception:
                ref_date = parse_date(as_of_date, "as_of_date", fmt="%Y-%m-%d")
        else:
            ref_date = max_seen_dt or date.today()
        buckets: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: {"current": Decimal("0"), "1_30": Decimal("0"), "31_60": Decimal("0"), "61_90": Decimal("0"), "90_plus": Decimal("0")}
        )
        for item in parsed_open:
            overdue = (ref_date - item["anchor_date"]).days
            bkey = "current" if overdue <= 0 else ("1_30" if overdue <= 30 else ("31_60" if overdue <= 60 else ("61_90" if overdue <= 90 else "90_plus")))
            buckets[item["currency"]][bkey] += item["amount"]
            if item["is_credit"] or item["amount"] <= Decimal("0"):
                continue
            if overdue >= overdue_alert_days:
                finding_seq += 1
                basis_lbl = "invoice date" if ageing_basis == "invoice_date" else "due date"
                findings.append(
                    {
                        "id": f"OPS-{finding_seq:03d}",
                        "kind": "overdue_receivable_or_payable",
                        "status": "corroborated_suspicion",
                        "evidence_confidence": "high",
                        "record_id": item["id"],
                        "party": item["party"],
                        "ledger_side": item["side"],
                        "days_overdue": overdue,
                        "currency": item["currency"],
                        "excess_amount": fmt_money(item["amount"]),
                        "calculation": (
                            f"Open {item['side']} item {item['id']} ({item['party']}) for "
                            f"{item['currency']} {fmt_money(item['amount'])} is {overdue} days past {basis_lbl} {item['anchor_date'].isoformat()}."
                        ),
                        "citations": [make_citation(item["row"], f"{ageing_basis}={item['anchor_date'].isoformat()}, overdue={overdue}d")],
                        "alternative_explanations": [
                            "Receipt or credit note recorded in bank/ERP after extract date, or approved extended credit terms.",
                        ],
                    }
                )
        ageing_summary = {cur: {b: fmt_money(v) for b, v in bmap.items()} for cur, bmap in sorted(buckets.items())}

    monthly_out = {cur: {m: fmt_money(v) for m, v in sorted(mmap.items())} for cur, mmap in sorted(monthly_totals.items())}
    top_vendors_out = {
        cur: [
            {"vendor": v, "total": fmt_money(tot)}
            for (_, v), tot in sorted(
                [(k, val) for k, val in vendor_totals.items() if k[0] == cur],
                key=lambda kv: -kv[1],
            )[:10]
        ]
        for cur in sorted(monthly_totals.keys())
    }

    return make_check_result(
        check_name="spend_summary",
        parameters={
            "spike_pct": str(spike_pct),
            "min_spike_amount": fmt_money(min_spike_amount),
            "cash_daily_limit": fmt_money(cash_daily_limit) if cash_daily_limit is not None else None,
            "overdue_alert_days": overdue_alert_days,
            "ageing_basis": ageing_basis,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "transactions_total": len(transactions),
            "months_covered": sorted(seen_months),
            "monthly_totals": monthly_out,
            "top_vendors": top_vendors_out,
            "ageing_buckets": ageing_summary,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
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
                            "excess_amount": fmt_money(amt - limit),
                            "calculation": f"Rule {rid} ({rdesc}): {cur} {fmt_money(amt)} exceeds limit {fmt_money(limit)}.",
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
                            "excess_amount": fmt_money(tot - limit),
                            "calculation": (
                                f"Rule {rid} ({rdesc}): {gfield}={gval} on {dt.isoformat()} totals "
                                f"{cur} {fmt_money(tot)} vs daily limit {fmt_money(limit)}."
                            ),
                            "citations": [make_citation(r, f"{gfield}={gval}, amt={fmt_money(a)}") for r, a in entries],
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
                            "excess_amount": fmt_money(amt),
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
                            "excess_amount": fmt_money(excess),
                            "calculation": (
                                f"Rule {rid} ({rdesc}): fee {cur} {fmt_money(fee)} on gross {fmt_money(gross)} "
                                f"is {(fee / gross):.4%}, exceeding max ratio {max_ratio:.4%} (excess={fmt_money(excess)})."
                            ),
                            "citations": [make_citation(row, f"fee={fmt_money(fee)}/{fmt_money(gross)}")],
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
