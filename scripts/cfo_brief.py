#!/usr/bin/env python3
"""Progressive Virtual CFO brief, semantic fact lineage & Minimum Viable Truth (Issue #32).

Synthesizes existing FinDet outputs (cashflow, controller/P&L, AR/AP, process gaps,
and SQLite FinDetStateStore continuity) into:
  - Entity/currency/period-isolated Decimal KPIs with explicit trust_status
  - Automatic model degradation when sources are missing or stale
  - Progressive Simple / Guided / Advanced Markdown & JSON output
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from finmath import (  # noqa: E402
    FinDataError,
    atomic_write_text,
    first_supplied,
    fmt_report_amount,
    load_json_object,
    load_records,
    parse_optional_decimal,
    require_single_currency,
    workspace_output_path,
)
from state_store import FinDetStateStore  # noqa: E402

_MODES = ("simple", "guided", "advanced")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def build_cfo_brief(
    *,
    company_id: str,
    entity: str,
    period: str,
    currency: str = "",
    pnl_rows: list[dict[str, Any]] | None = None,
    ar_ap_rows: list[dict[str, Any]] | None = None,
    cash_balance: Decimal | str | None = None,
    min_cash_buffer: Decimal | str | None = None,
    cashflow_json: dict[str, Any] | None = None,
    store_dir: Path | str | None = None,
    period_days: int = 30,
    mode: str = "simple",
    column_map: dict[str, str] | None = None,
    coa_roles: dict[str, str] | None = None,
    side_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, lineage-tracked CFO snapshot and progressive brief."""
    m = str(mode or "simple").strip().lower()
    if m not in _MODES:
        raise FinDataError(f"Unsupported mode '{mode}'. Choose from: {', '.join(_MODES)}.")

    combined = [*(pnl_rows or []), *(ar_ap_rows or [])]
    cur = require_single_currency(combined, default_currency=currency) if combined else (currency.strip().upper() or "INR")

    store = FinDetStateStore(store_dir) if store_dir else None
    stale_sources: list[dict[str, Any]] = []
    open_decisions: list[dict[str, Any]] = []
    open_needs: list[dict[str, Any]] = []
    open_gaps: list[dict[str, Any]] = []

    learned_coa: dict[str, str] = {}
    learned_cols: dict[str, str] = {}
    learned_sides: dict[str, str] = {}
    if store is not None:
        try:
            ctx = store.load_control_context(company_id)
            stale_sources = ctx.get("stale_sources", [])
            open_decisions = ctx.get("open_decisions", [])
            open_needs = ctx.get("open_information_needs", [])
            open_gaps = ctx.get("open_control_gaps", [])
            learned_coa = store.get_coa_roles(company_id)
            for row_m in store.get_semantic_mappings(company_id, mapping_kind="side_label"):
                if isinstance(row_m.get("mapping"), dict):
                    for k, v in row_m["mapping"].items():
                        learned_sides[" ".join(str(k).strip().lower().split())] = str(v).strip().upper()
            for row_m in store.get_semantic_mappings(company_id, mapping_kind="column_map"):
                cfg = row_m.get("mapping")
                if row_m["scope_key"] in {"cfo_pnl", "cfo_ar_ap"} and isinstance(cfg, dict):
                    raw_cols = cfg.get("columns")
                    cols_cfg: dict[str, Any] = raw_cols if isinstance(raw_cols, dict) else cfg
                    for k, v in cols_cfg.items():
                        learned_cols[str(k)] = str(v)
        except FinDataError:
            store.upsert_company(company_id=company_id, name=entity or company_id, default_currency=cur, interaction_mode=m)

    eff_col_map = {**learned_cols, **{str(k): str(v) for k, v in (column_map or {}).items()}}
    eff_coa = {**learned_coa, **{" ".join(str(k).strip().lower().split()): str(v).strip().lower() for k, v in (coa_roles or {}).items()}}
    eff_sides = {**learned_sides, **{" ".join(str(k).strip().lower().split()): str(v).strip().upper() for k, v in (side_map or {}).items()}}

    has_stale = len(stale_sources) > 0
    limitations: list[str] = []
    if has_stale:
        limitations.append(f"{len(stale_sources)} registered source file(s) changed or missing since intake; refresh before relying on affected metrics.")

    # 1. P&L / Margin facts
    rev = Decimal("0")
    cogs = Decimal("0")
    opex = Decimal("0")
    has_pnl = bool(pnl_rows)
    pnl_loc = ""
    if pnl_rows:
        pnl_loc = f"{pnl_rows[0].get('file', 'pnl')}:row {pnl_rows[0].get('row', '?')}"
        rev_col = eff_col_map.get("revenue", "")
        cogs_col = eff_col_map.get("cogs", "")
        opex_col = eff_col_map.get("opex", "")
        acct_col = eff_col_map.get("account", "")
        amt_col = eff_col_map.get("amount", "")
        for row in pnl_rows:
            if rev_col or cogs_col or opex_col:
                if rev_col and rev_col in row:
                    rev += parse_optional_decimal(row.get(rev_col), "revenue", default=Decimal("0")) or Decimal("0")
                if cogs_col and cogs_col in row:
                    cogs += parse_optional_decimal(row.get(cogs_col), "cogs", default=Decimal("0")) or Decimal("0")
                if opex_col and opex_col in row:
                    opex += parse_optional_decimal(row.get(opex_col), "opex", default=Decimal("0")) or Decimal("0")
                continue
            acct_label = str(
                (row.get(acct_col) if acct_col else None)
                or first_supplied(row, "account_name", "account", "ledger_name", "ledger", "head", "category")
                or ""
            )
            norm_acct = " ".join(acct_label.strip().lower().split())
            row_role = str(row.get("account_role") or eff_coa.get(norm_acct) or "").strip().lower()
            if row_role in {"revenue", "cogs", "opex"}:
                raw_amt = row.get(amt_col) if amt_col else first_supplied(row, "amount", "net_amount", "value", "balance")
                amt_val = parse_optional_decimal(raw_amt, row_role, default=Decimal("0")) or Decimal("0")
                if row_role == "revenue":
                    rev += amt_val
                elif row_role == "cogs":
                    cogs += amt_val
                else:
                    opex += amt_val
                continue
            rev += parse_optional_decimal(first_supplied(row, "revenue", "sales", "income"), "revenue", default=Decimal("0")) or Decimal("0")
            cogs += parse_optional_decimal(first_supplied(row, "cogs", "direct_cost", "cost_of_goods"), "cogs", default=Decimal("0")) or Decimal("0")
            opex += parse_optional_decimal(first_supplied(row, "opex", "operating_expenses", "indirect_cost"), "opex", default=Decimal("0")) or Decimal("0")
    else:
        limitations.append("P&L / revenue and cost summary not supplied; profitability metrics are unknown.")

    gross_profit = rev - cogs
    operating_profit = gross_profit - opex
    gross_margin_pct = _q2((gross_profit / rev) * Decimal("100")) if (has_pnl and rev > 0) else None

    # 2. Cash & Runway (reusing cfo-cashflow output if supplied, or direct cash balance)
    cash_bal = parse_optional_decimal(cash_balance, "cash_balance")
    buf = parse_optional_decimal(min_cash_buffer, "min_cash_buffer", default=Decimal("0")) or Decimal("0")
    runway_weeks: Decimal | None = None
    trough_cash: Decimal | None = None
    trough_week: int | None = None
    cash_trust = "unknown"
    if cashflow_json:
        summ = cashflow_json.get("summary") or cashflow_json
        if cash_bal is None:
            cash_bal = parse_optional_decimal(summ.get("opening_cash") or summ.get("cash_balance"), "cash_balance")
        runway_weeks = parse_optional_decimal(summ.get("runway_weeks"), "runway_weeks")
        trough_cash = parse_optional_decimal(summ.get("trough_cash") or summ.get("minimum_projected_cash"), "trough_cash")
        if summ.get("trough_week") is not None:
            trough_week = int(summ["trough_week"])
        cash_trust = "stale" if has_stale else "derived"
    elif cash_bal is not None:
        cash_trust = "stale" if has_stale else "verified"
        limitations.append("13-week cash forecast not supplied; runway weeks not modeled.")
    else:
        limitations.append("Cash balance and 13-week forecast not supplied; liquidity position is unknown.")

    # 3. Working capital (AR/AP & DSO/DPO)
    ar_total = Decimal("0")
    ar_overdue = Decimal("0")
    ap_total = Decimal("0")
    ap_overdue = Decimal("0")
    has_ar_ap = bool(ar_ap_rows)
    ar_ap_loc = ""
    if ar_ap_rows:
        ar_ap_loc = f"{ar_ap_rows[0].get('file', 'ar_ap')}:row {ar_ap_rows[0].get('row', '?')}"
        side_col = eff_col_map.get("ledger_side", "")
        open_amt_col = eff_col_map.get("open_amount", "")
        overdue_col = eff_col_map.get("days_overdue", "")
        for row in ar_ap_rows:
            raw_side = str(
                (row.get(side_col) if side_col else None)
                or first_supplied(row, "ledger_side", "side", "type")
                or ""
            ).strip()
            norm_side = " ".join(raw_side.lower().split())
            side = eff_sides.get(norm_side, raw_side.upper())
            raw_amt = row.get(open_amt_col) if open_amt_col else first_supplied(row, "open_amount", "amount", "balance")
            amt = parse_optional_decimal(raw_amt, "amount", default=Decimal("0")) or Decimal("0")
            raw_days = row.get(overdue_col) if overdue_col else first_supplied(row, "days_overdue", "past_due_days")
            days_past = parse_optional_decimal(raw_days, "days_overdue", default=Decimal("0")) or Decimal("0")
            if side in {"AR", "RECEIVABLE", "CUSTOMER"}:
                ar_total += amt
                if days_past > 0:
                    ar_overdue += amt
            elif side in {"AP", "PAYABLE", "VENDOR"}:
                ap_total += amt
                if days_past > 0:
                    ap_overdue += amt
    else:
        limitations.append("Open receivables/payables not supplied; collections and near-term payables are unknown.")

    days_dec = Decimal(str(max(1, int(period_days))))
    dso_days = _q2((ar_total / rev) * days_dec) if (has_pnl and has_ar_ap and rev > 0) else None
    dpo_days = _q2((ap_total / cogs) * days_dec) if (has_pnl and has_ar_ap and cogs > 0) else None

    # 4. Record semantic facts with lineage in SQLite if store provided
    pnl_trust = "unknown" if not has_pnl else ("stale" if has_stale else "verified")
    ar_trust = "unknown" if not has_ar_ap else ("stale" if has_stale else ("derived" if not has_pnl else "verified"))
    metrics_to_record: list[tuple[str, str, str, str, str]] = []
    if has_pnl:
        metrics_to_record.extend([
            ("revenue", str(_q2(rev)), "Total recognized revenue for period", pnl_trust, pnl_loc),
            ("gross_profit", str(_q2(gross_profit)), "Revenue minus COGS/direct costs", pnl_trust, pnl_loc),
            ("operating_profit", str(_q2(operating_profit)), "Gross profit minus operating expenses", pnl_trust, pnl_loc),
        ])
        if gross_margin_pct is not None:
            metrics_to_record.append(("gross_margin_pct", str(gross_margin_pct), "(Revenue - COGS) / Revenue * 100", pnl_trust, pnl_loc))
    if cash_bal is not None:
        metrics_to_record.append(("cash_balance", str(_q2(cash_bal)), "Closing/current cash balance", cash_trust, "cash_input"))
    if has_ar_ap:
        metrics_to_record.extend([
            ("ar_total", str(_q2(ar_total)), "Total open accounts receivable", ar_trust, ar_ap_loc),
            ("ar_overdue", str(_q2(ar_overdue)), "Overdue accounts receivable (>0 days past due)", ar_trust, ar_ap_loc),
            ("ap_total", str(_q2(ap_total)), "Total open accounts payable", ar_trust, ar_ap_loc),
        ])

    prior_facts: dict[str, Decimal] = {}
    if store is not None:
        for key, val_s, defn, ts, loc in metrics_to_record:
            store.record_financial_fact(
                company_id=company_id,
                fact_id=f"{entity}:{period}:{key}",
                entity=entity,
                period=period,
                metric_key=key,
                value_decimal=val_s,
                unit_currency=cur,
                definition=defn,
                trust_status=ts,
                source_locator=loc,
            )
        # Fetch most recent earlier period facts for delta explanation
        with store._connect() as conn:
            rows = conn.execute(
                "SELECT metric_key, value_decimal, period FROM financial_facts WHERE company_id = ? AND entity = ? AND unit_currency = ? AND period < ? ORDER BY period DESC;",
                (company_id, entity, cur, period),
            ).fetchall()
            latest_prev_period = rows[0]["period"] if rows else None
            if latest_prev_period:
                for r in rows:
                    if r["period"] == latest_prev_period:
                        prior_facts[str(r["metric_key"])] = Decimal(str(r["value_decimal"]))

    # 5. Build prioritized CFO actions (combining liquidity, collections, margin & forensic decisions)
    actions: list[dict[str, Any]] = []
    if trough_cash is not None and buf > 0 and trough_cash < buf:
        actions.append({
            "priority": 1,
            "title": f"Close projected cash buffer gap in week {trough_week or '?'}",
            "impact": fmt_report_amount(buf - trough_cash, cur),
            "confidence": cash_trust,
            "action": "Accelerate overdue collections and defer discretionary payables before the trough week.",
        })
    if ar_overdue > 0:
        actions.append({
            "priority": 2,
            "title": "Collect overdue customer receivables",
            "impact": fmt_report_amount(ar_overdue, cur),
            "confidence": ar_trust,
            "action": f"Follow up on {fmt_report_amount(ar_overdue, cur)} in past-due AR to strengthen cash runway.",
        })
    for dec in open_decisions[:3]:
        actions.append({
            "priority": 3,
            "title": str(dec.get("title") or "Resolve flagged exception"),
            "impact": fmt_report_amount(Decimal(str(dec["impact_amount"])), dec.get("currency") or cur) if dec.get("impact_amount") else "Control / review",
            "confidence": str(dec.get("confidence_tier") or "derived"),
            "action": str(dec.get("recommended_action") or "Review evidence and confirm disposition."),
        })
    if has_pnl and gross_margin_pct is not None and "gross_margin_pct" in prior_facts:
        delta_gm = gross_margin_pct - prior_facts["gross_margin_pct"]
        if delta_gm <= Decimal("-2.00"):
            actions.append({
                "priority": 2,
                "title": f"Investigate gross margin drop ({delta_gm}% vs prior period)",
                "impact": fmt_report_amount(abs(gross_profit - (rev * prior_facts["gross_margin_pct"] / Decimal("100"))), cur),
                "confidence": pnl_trust,
                "action": "Review subcontractor/COGS spikes and unbilled revenue/rate discounts.",
            })

    actions.sort(key=lambda item: int(item["priority"]))

    # 6. Minimum Viable Truth / Next highest-value input
    next_input = (
        open_needs[0]["smallest_input"]
        if open_needs
        else ("Supply a 13-week cash forecast or open AR/AP ageing export." if not has_ar_ap else ("Supply current-period P&L summary." if not has_pnl else "None required for current decision."))
    )

    kpis = {
        "entity": entity,
        "period": period,
        "currency": cur,
        "revenue": str(_q2(rev)) if has_pnl else None,
        "gross_profit": str(_q2(gross_profit)) if has_pnl else None,
        "gross_margin_pct": str(gross_margin_pct) if gross_margin_pct is not None else None,
        "operating_profit": str(_q2(operating_profit)) if has_pnl else None,
        "cash_balance": str(_q2(cash_bal)) if cash_bal is not None else None,
        "runway_weeks": str(runway_weeks) if runway_weeks is not None else None,
        "ar_total": str(_q2(ar_total)) if has_ar_ap else None,
        "ar_overdue": str(_q2(ar_overdue)) if has_ar_ap else None,
        "ap_total": str(_q2(ap_total)) if has_ar_ap else None,
        "ap_overdue": str(_q2(ap_overdue)) if has_ar_ap else None,
        "dso_days": str(dso_days) if dso_days is not None else None,
        "dpo_days": str(dpo_days) if dpo_days is not None else None,
        "trust": {"pnl": pnl_trust, "cash": cash_trust, "working_capital": ar_trust},
    }

    rendered = _render_brief(
        mode=m,
        entity=entity,
        period=period,
        cur=cur,
        kpis=kpis,
        actions=actions,
        limitations=limitations,
        next_input=next_input,
        open_gaps=open_gaps,
        metrics_to_record=metrics_to_record,
    )
    return {
        "company_id": company_id,
        "mode": m,
        "kpis": kpis,
        "prior_period_deltas": {
            k: str(_q2(Decimal(str(kpis[k])) - prior_facts[k]))
            for k in ("revenue", "gross_margin_pct", "operating_profit")
            if kpis.get(k) is not None and k in prior_facts
        },
        "actions": actions,
        "limitations": limitations,
        "next_smallest_input": next_input,
        "markdown": rendered,
    }


def _render_brief(
    *,
    mode: str,
    entity: str,
    period: str,
    cur: str,
    kpis: dict[str, Any],
    actions: list[dict[str, Any]],
    limitations: list[str],
    next_input: str,
    open_gaps: list[dict[str, Any]],
    metrics_to_record: list[tuple[str, str, str, str, str]],
) -> str:
    lines = [f"## Business Health Brief — {entity} ({period})", ""]
    lines.append("### What Happened")
    if kpis["revenue"] is not None:
        lines.append(
            f"- Revenue: **{fmt_report_amount(Decimal(kpis['revenue']), cur)}** | "
            f"Gross margin: **{kpis['gross_margin_pct'] or '?'}%** | "
            f"Operating profit: **{fmt_report_amount(Decimal(kpis['operating_profit']), cur)}**"
        )
    if kpis["cash_balance"] is not None:
        runway_part = f" | Estimated runway: **{kpis['runway_weeks']} weeks**" if kpis["runway_weeks"] else ""
        lines.append(f"- Cash on hand: **{fmt_report_amount(Decimal(kpis['cash_balance']), cur)}**{runway_part}")
    if kpis["ar_overdue"] is not None:
        lines.append(
            f"- Open receivables: **{fmt_report_amount(Decimal(kpis['ar_total']), cur)}** "
            f"(**{fmt_report_amount(Decimal(kpis['ar_overdue']), cur)}** overdue) | "
            f"Open payables: **{fmt_report_amount(Decimal(kpis['ap_total']), cur)}**"
        )
    lines.extend(["", "### Recommended Actions"])
    if actions:
        for idx, act in enumerate(actions[:5], 1):
            lines.append(f"{idx}. **{act['title']}** ({act['impact']}) — {act['action']}")
    else:
        lines.append("1. No urgent cash or discrepancy actions detected from supplied records.")

    lines.extend(["", "### Next Helpful Input", f"- {next_input}"])
    if limitations:
        lines.extend(["", "### Evidence Limits"])
        lines.extend(f"- {lim}" for lim in limitations)

    if mode in {"guided", "advanced"}:
        lines.extend(["", "### Trust & Working Capital"])
        lines.append(
            f"- Trust tiers: P&L={kpis['trust']['pnl']}, Cash={kpis['trust']['cash']}, Working Capital={kpis['trust']['working_capital']}"
        )
        if kpis["dso_days"] or kpis["dpo_days"]:
            lines.append(f"- DSO: {kpis['dso_days'] or 'N/A'} days | DPO: {kpis['dpo_days'] or 'N/A'} days")
        if open_gaps:
            lines.append(f"- Open control gaps: {len(open_gaps)} ({', '.join(g['process_name'] for g in open_gaps[:3])})")

    if mode == "advanced" and metrics_to_record:
        lines.extend(["", "### Fact Lineage & Formulas"])
        for key, val_s, defn, ts, loc in metrics_to_record:
            lines.append(f"- `{key}` = `{val_s} {cur}` (`{ts}`) — {defn} [source: `{loc}`]")

    return "\n".join(lines) + "\n"


def simulate_scenario(
    *,
    baseline: dict[str, Any],
    scenario_name: str,
    collect_ar_amount: Decimal | str = Decimal("0"),
    cut_opex_pct: Decimal | str = Decimal("0"),
    revenue_delta_pct: Decimal | str = Decimal("0"),
    new_hire_monthly_cost: Decimal | str = Decimal("0"),
    defer_ap_amount: Decimal | str = Decimal("0"),
) -> dict[str, Any]:
    """Deterministic counterfactual simulator (#32 §55); never modifies baseline snapshot."""
    kpis = baseline["kpis"]
    cur = str(kpis["currency"])
    rev = parse_optional_decimal(kpis.get("revenue"), "revenue", default=Decimal("0")) or Decimal("0")
    gp = parse_optional_decimal(kpis.get("gross_profit"), "gross_profit", default=Decimal("0")) or Decimal("0")
    op_prof = parse_optional_decimal(kpis.get("operating_profit"), "operating_profit", default=Decimal("0")) or Decimal("0")
    cash = parse_optional_decimal(kpis.get("cash_balance"), "cash_balance", default=Decimal("0")) or Decimal("0")
    opex = gp - op_prof

    ar_in = parse_optional_decimal(collect_ar_amount, "collect_ar_amount", default=Decimal("0")) or Decimal("0")
    opex_cut_p = parse_optional_decimal(cut_opex_pct, "cut_opex_pct", default=Decimal("0")) or Decimal("0")
    rev_delta_p = parse_optional_decimal(revenue_delta_pct, "revenue_delta_pct", default=Decimal("0")) or Decimal("0")
    hire_cost = parse_optional_decimal(new_hire_monthly_cost, "new_hire_monthly_cost", default=Decimal("0")) or Decimal("0")
    ap_defer = parse_optional_decimal(defer_ap_amount, "defer_ap_amount", default=Decimal("0")) or Decimal("0")

    rev_factor = Decimal("1") + (rev_delta_p / Decimal("100"))
    scen_rev = _q2(rev * rev_factor)
    # Assume proportional variable COGS when revenue moves
    scen_gp = _q2(gp * rev_factor)
    scen_opex = _q2((opex * (Decimal("1") - (opex_cut_p / Decimal("100")))) + hire_cost)
    scen_op_profit = _q2(scen_gp - scen_opex)
    profit_delta = _q2(scen_op_profit - op_prof)
    scen_cash = _q2(cash + ar_in + ap_defer + profit_delta)
    cash_delta = _q2(scen_cash - cash)

    return {
        "scenario_name": scenario_name,
        "currency": cur,
        "assumptions": {
            "collect_ar_amount": str(ar_in),
            "cut_opex_pct": str(opex_cut_p),
            "revenue_delta_pct": str(rev_delta_p),
            "new_hire_monthly_cost": str(hire_cost),
            "defer_ap_amount": str(ap_defer),
        },
        "baseline": {
            "revenue": str(_q2(rev)),
            "operating_profit": str(_q2(op_prof)),
            "cash_balance": str(_q2(cash)),
        },
        "projected": {
            "revenue": str(scen_rev),
            "gross_profit": str(scen_gp),
            "operating_profit": str(scen_op_profit),
            "cash_balance": str(scen_cash),
        },
        "deltas": {
            "operating_profit_delta": str(profit_delta),
            "cash_balance_delta": str(cash_delta),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Generate a progressive Virtual CFO brief with SQLite fact lineage.")
    p.add_argument("--company-id", required=True)
    p.add_argument("--entity", required=True)
    p.add_argument("--period", required=True)
    p.add_argument("--currency", default="")
    p.add_argument("--pnl", default="")
    p.add_argument("--ar-ap", default="")
    p.add_argument("--cash-balance", default="")
    p.add_argument("--min-cash-buffer", default="")
    p.add_argument("--cashflow-json", default="")
    p.add_argument("--store-dir", default="")
    p.add_argument("--period-days", type=int, default=30)
    p.add_argument("--mode", default="simple", choices=_MODES)
    p.add_argument("--simulate", default="", help="Optional counterfactual scenario name.")
    p.add_argument("--collect-ar", default="0")
    p.add_argument("--cut-opex-pct", default="0")
    p.add_argument("--revenue-delta-pct", default="0")
    p.add_argument("--new-hire-monthly", default="0")
    p.add_argument("--defer-ap", default="0")
    p.add_argument("--columns-json", default="", help="Optional JSON string/file mapping P&L/AR-AP columns.")
    p.add_argument("--coa-map", default="", help="Optional JSON string/file mapping account labels to revenue/cogs/opex roles.")
    p.add_argument("--side-map", default="", help="Optional JSON string/file mapping custom AR/AP side labels to AR/AP.")
    p.add_argument("--out", default="")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cf_doc = load_json_object(args.cashflow_json) if args.cashflow_json else None
        col_map = load_json_object(args.columns_json) if args.columns_json else None
        coa_map = load_json_object(args.coa_map) if args.coa_map else None
        side_map = load_json_object(args.side_map) if args.side_map else None
        res = build_cfo_brief(
            company_id=args.company_id,
            entity=args.entity,
            period=args.period,
            currency=args.currency,
            pnl_rows=load_records(args.pnl) if args.pnl else None,
            ar_ap_rows=load_records(args.ar_ap) if args.ar_ap else None,
            cash_balance=args.cash_balance or None,
            min_cash_buffer=args.min_cash_buffer or None,
            cashflow_json=cf_doc,
            store_dir=args.store_dir or None,
            period_days=args.period_days,
            mode=args.mode,
            column_map=col_map if isinstance(col_map, dict) else None,
            coa_roles=coa_map if isinstance(coa_map, dict) else None,
            side_map=side_map if isinstance(side_map, dict) else None,
        )
        if args.simulate:
            res["simulation"] = simulate_scenario(
                baseline=res,
                scenario_name=args.simulate,
                collect_ar_amount=args.collect_ar,
                cut_opex_pct=args.cut_opex_pct,
                revenue_delta_pct=args.revenue_delta_pct,
                new_hire_monthly_cost=args.new_hire_monthly,
                defer_ap_amount=args.defer_ap,
            )
        if args.out:
            out_path = workspace_output_path(args.out)
            atomic_write_text(out_path, json.dumps(res, indent=2, ensure_ascii=False))
    except (FinDataError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
