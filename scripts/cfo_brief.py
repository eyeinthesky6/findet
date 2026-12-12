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

from checks.fpa_marketplace import check_fpa_and_marketplace  # noqa: E402
from finmath import (  # noqa: E402
    FINDET_VERSION,
    FinDataError,
    atomic_write_text,
    first_supplied,
    fmt_report_amount,
    load_json_object,
    load_records,
    make_citation,
    parse_optional_decimal,
    require_single_currency,
    workspace_output_path,
)
from checks.bank_register import register_movements  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402

_MODES = ("simple", "guided", "advanced")
_PNL_COLUMNS = ("revenue", "cogs", "opex")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _scope_brief_rows(
    rows: list[dict[str, Any]] | None, *, entity: str, period: str, source: str, limitations: list[str],
) -> list[dict[str, Any]]:
    if not rows:
        return []
    requested = {"entity": entity.strip(), "period": period.strip()}
    scopes = []
    for row in rows:
        entity_ids = {str(row[key]).strip() for key in ("entity_id", "legal_entity_id") if first_supplied(row, key) is not None}
        entity_name = first_supplied(row, "entity")
        periods = {str(row[key]).strip() for key in ("period", "reporting_period") if first_supplied(row, key) is not None}
        scopes.append({"entity": entity_ids or ({str(entity_name).strip()} if entity_name else set()), "period": periods})
    recorded_fields = {field for field in requested if any(scope[field] for scope in scopes)}
    selected = [
        row for row, scope in zip(rows, scopes, strict=True)
        if all(scope[field] == {requested[field]} for field in recorded_fields)
    ]
    if len(selected) != len(rows):
        limitations.append(f"{source}: excluded {len(rows) - len(selected)} row(s) outside or missing the selected entity or period.")
    if selected and recorded_fields != requested.keys():
        missing = ", ".join(sorted(requested.keys() - recorded_fields))
        limitations.append(f"{source}: the requested {missing} applies to this pre-scoped input because those fields are absent.")
    return selected


def _mapped_value(row: dict[str, Any], columns: dict[str, str], field: str, *aliases: str) -> Any:
    column = columns.get(field)
    return first_supplied(row, column) if column else first_supplied(row, *aliases)


def _known_decimal(value: Any, field: str) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_optional_decimal(value, field)


def _snapshot_sources(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    sources: dict[str, set[str]] = {}
    for row in rows:
        filename = first_supplied(row, "_source_file", "file")
        locator = first_supplied(row, "_source_row", "row")
        if filename is not None and locator is not None:
            sources.setdefault(str(filename), set()).add(str(locator))
    return {filename: sorted(locators) for filename, locators in sorted(sources.items())}


def _forecast_summary(
    cashflow: dict[str, Any], entity: str, period: str, currency: str, limits: list[str],
) -> dict[str, Any]:
    if cashflow.get("check") != "cfo_cashflow":
        return cashflow.get("summary") or cashflow
    scope = cashflow.get("review_scope") or {}
    params = cashflow.get("parameters") or {}
    source_entity = str(scope.get("entity_id") or params.get("entity_id") or "").strip()
    source_period = str(scope.get("period") or str(params.get("as_of_date") or "")[:7])
    if ((source_entity and source_entity.casefold() != entity.strip().casefold())
            or (source_period and source_period != period)
            or (scope.get("currency") and scope["currency"] != currency)):
        limits.append("Cash forecast covers a different entity, period or currency. Run it for this brief.")
        return {}
    inputs = cashflow.get("input_summary") or {}
    currencies = inputs.get("currency_summary") or {}
    if currency not in currencies:
        limits.append(f"Cash forecast does not include {currency} movements.")
        return {}
    opening_currency = params.get("opening_cash_currency") or params.get("default_currency")
    if not opening_currency and len(currencies) == 1:
        opening_currency = currency
    if opening_currency != currency or params.get("opening_cash") is None:
        return {}
    weekly = (inputs.get("rolling_13_week_forecast") or {}).get(currency) or []
    balances = [
        (value, row["week"]) for row in weekly
        if row.get("week") is not None and (value := _known_decimal(row.get("closing_cash"), "closing_cash")) is not None
    ]
    trough = min(balances, default=None)
    return {
        "opening_cash": params["opening_cash"],
        "runway_weeks": currencies[currency].get("runway_weeks"),
        "trough_cash": trough[0] if trough else None,
        "trough_week": trough[1] if trough else None,
    }


def _checked_bank_actual(
    bank_register: tuple[dict[str, Any], dict[str, str]], entity: str, period: str, currency: str,
) -> tuple[Decimal, str, list[str]]:
    document, _ = bank_register
    register_movements(document)
    scope = document["cash_register_review"]
    as_of = scope["as_of"]
    if scope["entity_id"] != entity or as_of[:7] != period:
        raise FinDataError("Use a bank register for the selected entity and reporting period.")
    amount = _known_decimal((scope.get("bank_closing_by_currency") or {}).get(currency), "bank closing cash")
    if amount is None or document["coverage_limitations"] or not scope.get("verified_statements"):
        raise FinDataError("A checked closing balance in the selected currency requires complete bank statement controls.")
    return amount, as_of, (scope.get("bank_accounts_by_currency") or {}).get(currency, [])


def _compare_forecast_to_bank(
    prior: dict[str, Any], actual_cash: Decimal, actual_date: str, currency: str, bank_accounts: list[str],
) -> dict[str, str] | None:
    forecast = prior["payload"].get("forecast") or {}
    if (forecast.get("opening_cash_basis") != "case_bank_register" or not forecast.get("forecast_receipt")
            or not bank_accounts or forecast.get("opening_cash_bank_accounts") != bank_accounts
            or prior["recorded_at"][:10] >= actual_date):
        return None
    for week in forecast.get("weekly") or []:
        if week.get("week_end") != actual_date:
            continue
        projected = _known_decimal(week.get("closing_cash"), "forecast closing cash")
        if projected is not None:
            return {
                "as_of": actual_date, "currency": currency, "forecast_version": prior["version_id"],
                "projected_cash": fmt_report_amount(projected, currency),
                "checked_bank_cash": fmt_report_amount(actual_cash, currency),
                "actual_minus_forecast": fmt_report_amount(actual_cash - projected, currency),
            }
    return None


def _pnl_totals(
    rows: list[dict[str, Any]],
    columns: dict[str, str],
    coa: dict[str, str],
    *,
    amount_field_override: str = "",
) -> dict[str, Decimal | None]:
    totals = dict.fromkeys(_PNL_COLUMNS, Decimal("0"))
    seen: set[str] = set()
    incomplete: set[str] = set()
    wide_map = any(columns.get(key) for key in _PNL_COLUMNS)
    amt_key = amount_field_override or "amount"
    amt_aliases = (
        (amount_field_override, "amount", "net_amount", "value", "balance")
        if amount_field_override
        else ("amount", "net_amount", "value", "balance")
    )
    for row in rows:
        account = _mapped_value(row, columns, "account", "account_name", "account", "ledger_name", "ledger", "head", "category")
        role = ""
        if not wide_map:
            role = str(row.get("account_role") or coa.get(" ".join(str(account or "").lower().split())) or "").strip().lower()
        if role in totals:
            values = {role: _mapped_value(row, columns, amt_key, *amt_aliases)}
        elif not wide_map and account and not role:
            incomplete.update(totals)
            continue
        elif role:
            continue
        else:
            values = {key: _mapped_value(row, columns, key, key) for key in _PNL_COLUMNS}
        for key, value in values.items():
            if value is None:
                incomplete.add(key)
            else:
                seen.add(key)
                totals[key] += parse_optional_decimal(value, key)
    return {key: total if key in seen and key not in incomplete else None for key, total in totals.items()}


def _compute_budget_variance(
    *,
    budget_rows: list[dict[str, Any]],
    pnl_rows: list[dict[str, Any]],
    pnl_totals: dict[str, Decimal | None],
    columns: dict[str, str],
    coa: dict[str, str],
    currency: str,
    variance_pct: Decimal,
    min_variance_amount: Decimal,
    has_stale: bool,
) -> dict[str, Any] | None:
    """Compare scoped budget vs actual rows, reusing FPA price/volume bridge where quantities exist."""
    if not budget_rows or not pnl_rows:
        return None
    trust = "stale" if has_stale else "verified"
    wide_budget = any(first_supplied(r, key) is not None for r in budget_rows for key in _PNL_COLUMNS) or any(columns.get(k) for k in _PNL_COLUMNS)
    wide_actual = any(first_supplied(r, key) is not None for r in pnl_rows for key in _PNL_COLUMNS) or any(columns.get(k) for k in _PNL_COLUMNS)
    outliers: list[dict[str, Any]] = []

    if wide_budget and wide_actual:
        b_totals = _pnl_totals(budget_rows, columns, coa, amount_field_override="budget_amount")
        b_sum = Decimal("0")
        a_sum = Decimal("0")
        for key in _PNL_COLUMNS:
            b_val = b_totals.get(key)
            a_val = pnl_totals.get(key)
            if b_val is None or a_val is None:
                continue
            b_sum += b_val
            a_sum += a_val
            diff = a_val - b_val
            pct = _q2((abs(diff) / abs(b_val)) * Decimal("100")) if b_val != Decimal("0") else (Decimal("100.00") if diff else Decimal("0.00"))
            favorable = (diff >= 0) if key == "revenue" else (diff <= 0)
            outliers.append({
                "account": key,
                "role": key,
                "budget": str(_q2(b_val)),
                "actual": str(_q2(a_val)),
                "variance": str(_q2(diff)),
                "variance_pct": str(pct),
                "direction": "favorable" if favorable else "unfavorable",
                "citations": [make_citation(budget_rows[0], f"budget {key}"), make_citation(pnl_rows[0], f"actual {key}")],
            })
        outliers.sort(key=lambda it: abs(Decimal(it["variance"])), reverse=True)
        return {
            "currency": currency,
            "trust_status": trust,
            "mode": "wide_pnl",
            "total_budget": str(_q2(b_sum)),
            "total_actual": str(_q2(a_sum)),
            "net_variance": str(_q2(a_sum - b_sum)),
            "outliers": outliers,
        }

    b_map: dict[str, dict[str, Any]] = {}
    a_map: dict[str, dict[str, Any]] = {}
    norm_budget_rows: list[dict[str, Any]] = []
    norm_actual_rows: list[dict[str, Any]] = []

    for src, target_map, norm_list, amt_field, aliases in (
        (budget_rows, b_map, norm_budget_rows, "budget_amount", ("budget_amount", "plan_amount", "amount", "net_amount", "value")),
        (pnl_rows, a_map, norm_actual_rows, "actual_amount", ("actual_amount", "amount", "net_amount", "value")),
    ):
        for idx, row in enumerate(src, 1):
            label = str(_mapped_value(row, columns, "account", "account_name", "account", "ledger_name", "ledger", "head", "category") or "").strip()
            raw_amt = _mapped_value(row, columns, amt_field if columns.get(amt_field) else "amount", *aliases)
            if not label or raw_amt is None:
                continue
            amt = parse_optional_decimal(raw_amt, amt_field)
            norm_lbl = " ".join(label.lower().split())
            role = str(row.get("account_role") or coa.get(norm_lbl) or "unmapped").strip().lower()
            entry = target_map.setdefault(norm_lbl, {"label": label, "role": role, "amt": Decimal("0"), "rows": []})
            entry["amt"] += amt
            entry["rows"].append(row)
            qty = _mapped_value(row, columns, "qty", "qty", "quantity", "units")
            n_rec: dict[str, Any] = {
                "category": norm_lbl,
                "amount": str(amt),
                "currency": currency,
                "_source_file": row.get("_source_file", row.get("file", "bva")),
                "_source_row": row.get("_source_row", row.get("row", idx)),
            }
            if qty is not None and str(qty).strip():
                n_rec["qty"] = str(qty)
            norm_list.append(n_rec)

    if not norm_budget_rows or not norm_actual_rows:
        return None

    fpa_res = check_fpa_and_marketplace(
        budget=norm_budget_rows,
        actual=norm_actual_rows,
        variance_pct=variance_pct,
        min_variance_amount=min_variance_amount,
        default_currency=currency,
    )
    fpa_by_cat = {str(f.get("category") or ""): f for f in fpa_res.get("findings", []) if f.get("kind") == "bva_variance_outlier"}

    b_sum = Decimal("0")
    a_sum = Decimal("0")
    for norm_lbl in sorted(set(b_map) | set(a_map)):
        b_ent = b_map.get(norm_lbl, {})
        a_ent = a_map.get(norm_lbl, {})
        b_val = b_ent.get("amt", Decimal("0"))
        a_val = a_ent.get("amt", Decimal("0"))
        b_sum += b_val
        a_sum += a_val
        diff = a_val - b_val
        pct = _q2((abs(diff) / abs(b_val)) * Decimal("100")) if b_val != Decimal("0") else (Decimal("100.00") if diff else Decimal("0.00"))
        role = str(a_ent.get("role") or b_ent.get("role") or "unmapped")
        if role not in _PNL_COLUMNS:
            direction = "unknown"
        else:
            favorable = (diff >= 0) if role == "revenue" else (diff <= 0)
            direction = "favorable" if favorable else "unfavorable"
        fpa_match = fpa_by_cat.get(norm_lbl)
        outliers.append({
            "account": str(a_ent.get("label") or b_ent.get("label") or norm_lbl),
            "role": role,
            "budget": str(_q2(b_val)),
            "actual": str(_q2(a_val)),
            "variance": str(_q2(diff)),
            "variance_pct": str(pct),
            "direction": direction,
            "material_outlier": fpa_match is not None,
            **({"fpa_calculation": fpa_match["calculation"]} if fpa_match else {}),
            "citations": (fpa_match["citations"] if fpa_match else [
                make_citation(r, "budget/actual row") for r in [*b_ent.get("rows", [])[:2], *a_ent.get("rows", [])[:2]]
            ]),
        })
    outliers.sort(key=lambda it: abs(Decimal(it["variance"])), reverse=True)
    return {
        "currency": currency,
        "trust_status": trust,
        "mode": "account_level",
        "total_budget": str(_q2(b_sum)),
        "total_actual": str(_q2(a_sum)),
        "net_variance": str(_q2(a_sum - b_sum)),
        "outliers": outliers,
        "coverage": fpa_res.get("coverage_limitations", []),
    }


def _compute_segment_breakdown(
    rows: list[dict[str, Any]],
    columns: dict[str, str],
    coa: dict[str, str],
    total_revenue: Decimal | None,
) -> list[dict[str, Any]]:
    """Compute segment/business-line margin only when an explicit segment dimension is present."""
    if not rows:
        return []
    seg_acc: dict[str, dict[str, Decimal]] = {}
    unassigned_roles: set[str] = set()
    incomplete: dict[str, set[str]] = {}
    for row in rows:
        seg_raw = _mapped_value(row, columns, "segment", "segment", "business_line", "product", "stream", "customer")
        seg = str(seg_raw or "").strip()
        account = _mapped_value(row, columns, "account", "account_name", "account", "ledger_name", "ledger", "head", "category")
        role = str(row.get("account_role") or coa.get(" ".join(str(account or "").lower().split())) or "").strip().lower()
        amt_raw = _mapped_value(row, columns, "amount", "amount", "net_amount", "value", "balance")
        values = [(role, _known_decimal(amt_raw, role))] if role in _PNL_COLUMNS else [
            (key, _known_decimal(raw_value, key)) for key in _PNL_COLUMNS
            if (raw_value := _mapped_value(row, columns, key, key)) is not None
        ]
        uncertain = {key for key, amount in values if amount is None}
        if not values and amt_raw is not None:
            uncertain.update(_PNL_COLUMNS)
        if not seg:
            unassigned_roles.update(uncertain | {key for key, _ in values})
            continue
        if uncertain:
            incomplete.setdefault(seg, set()).update(uncertain)
        for key, amount in values:
            if amount is not None:
                bucket = seg_acc.setdefault(seg, {})
                bucket[key] = bucket.get(key, Decimal("0")) + amount

    out: list[dict[str, Any]] = []
    for seg, vals in sorted(seg_acc.items(), key=lambda item: item[1].get("revenue", Decimal("0")), reverse=True):
        blocked = unassigned_roles | incomplete.get(seg, set())
        s_rev, s_cogs, s_opex = (None if key in blocked else vals.get(key) for key in _PNL_COLUMNS)
        s_gp = s_rev - s_cogs if s_rev is not None and s_cogs is not None else None
        gm_pct = _q2((s_gp / s_rev) * Decimal("100")) if s_gp is not None and s_rev is not None and s_rev > 0 else None
        share_pct = _q2((s_rev / total_revenue) * Decimal("100")) if (s_rev is not None and total_revenue is not None and total_revenue > 0) else None
        out.append({
            "segment": seg,
            "revenue": str(_q2(s_rev)) if s_rev is not None else None,
            "cogs": str(_q2(s_cogs)) if s_cogs is not None else None,
            "opex": str(_q2(s_opex)) if s_opex is not None else None,
            "gross_profit": str(_q2(s_gp)) if s_gp is not None else None,
            "gross_margin_pct": str(gm_pct) if gm_pct is not None else None,
            "revenue_share_pct": str(share_pct) if share_pct is not None else None,
        })
    return out


def _compute_driver_bridge(
    *,
    rev: Decimal | None,
    gross_profit: Decimal | None,
    gross_margin_pct: Decimal | None,
    operating_profit: Decimal | None,
    prior_facts: dict[str, Decimal],
    latest_prev_period: str | None,
    driver_rules: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Quantify deterministic period-over-period revenue/margin/opex bridges and stored driver rules."""
    if latest_prev_period is None or rev is None or gross_profit is None or operating_profit is None:
        return None
    if "revenue" not in prior_facts or "gross_profit" not in prior_facts or "operating_profit" not in prior_facts:
        return None
    prev_rev = prior_facts["revenue"]
    prev_gp = prior_facts["gross_profit"]
    prev_op = prior_facts["operating_profit"]
    prev_opex = prev_gp - prev_op
    cur_opex = gross_profit - operating_profit
    rev_delta = rev - prev_rev
    gp_delta = gross_profit - prev_gp
    opex_delta = cur_opex - prev_opex
    op_delta = operating_profit - prev_op

    prev_gm_pct = prior_facts.get("gross_margin_pct")
    scale_eff: Decimal | None = None
    rate_eff: Decimal | None = None
    if prev_gm_pct is not None and gross_margin_pct is not None:
        scale_eff = _q2((rev_delta * prev_gm_pct) / Decimal("100"))
        rate_eff = _q2((rev * (gross_margin_pct - prev_gm_pct)) / Decimal("100"))

    return {
        "prior_period": latest_prev_period,
        "revenue_delta": str(_q2(rev_delta)),
        "gross_profit_delta": str(_q2(gp_delta)),
        "revenue_scale_margin_effect": str(scale_eff) if scale_eff is not None else None,
        "gross_margin_rate_effect": str(rate_eff) if rate_eff is not None else None,
        "opex_delta": str(_q2(opex_delta)),
        "operating_profit_delta": str(_q2(op_delta)),
        "learned_driver_links": driver_rules,
    }


def build_cfo_brief(
    *,
    company_id: str,
    entity: str,
    period: str,
    currency: str = "",
    pnl_rows: list[dict[str, Any]] | None = None,
    budget_rows: list[dict[str, Any]] | None = None,
    ar_ap_rows: list[dict[str, Any]] | None = None,
    cash_balance: Decimal | str | None = None,
    min_cash_buffer: Decimal | str | None = None,
    cashflow_json: dict[str, Any] | None = None,
    forecast_receipt: dict[str, str] | None = None,
    bank_register: tuple[dict[str, Any], dict[str, str]] | None = None,
    store_dir: Path | str | None = None,
    period_days: int = 30,
    mode: str = "simple",
    column_map: dict[str, str] | None = None,
    coa_roles: dict[str, str] | None = None,
    side_map: dict[str, str] | None = None,
    variance_pct: Decimal | str = Decimal("15"),
    min_variance_amount: Decimal | str = Decimal("10000"),
) -> dict[str, Any]:
    """Build a deterministic, lineage-tracked CFO snapshot and progressive brief."""
    m = str(mode or "simple").strip().lower()
    if m not in _MODES:
        raise FinDataError(f"Unsupported mode '{mode}'. Choose from: {', '.join(_MODES)}.")

    entity, period = entity.strip(), period.strip()
    if not entity or not period:
        raise FinDataError("Supply the entity and reporting period for the CFO brief.")
    limitations: list[str] = []
    pnl_rows = _scope_brief_rows(pnl_rows, entity=entity, period=period, source="P&L", limitations=limitations)
    budget_rows = _scope_brief_rows(budget_rows, entity=entity, period=period, source="Budget", limitations=limitations)
    ar_ap_rows = _scope_brief_rows(ar_ap_rows, entity=entity, period=period, source="AR/AP", limitations=limitations)
    combined = [*pnl_rows, *budget_rows, *ar_ap_rows]
    cur = require_single_currency(combined, default_currency=currency) if combined else (currency.strip().upper() or "INR")
    if currency.strip() and cur != currency.strip().upper():
        raise FinDataError("The CFO inputs must match the requested currency.")

    store = FinDetStateStore(store_dir) if store_dir else None
    stale_sources: list[dict[str, Any]] = []
    open_decisions: list[dict[str, Any]] = []
    open_needs: list[dict[str, Any]] = []
    open_gaps: list[dict[str, Any]] = []

    learned_coa: dict[str, str] = {}
    learned_cols: dict[str, str] = {}
    learned_sides: dict[str, str] = {}
    driver_rules: list[dict[str, Any]] = []
    if store is not None:
        try:
            ctx = store.load_cfo_context(company_id, entity=entity, period=period, currency=cur)
            stale_sources = ctx.get("stale_sources", [])
            open_decisions = ctx.get("open_decisions", [])
            open_needs = ctx.get("open_information_needs", [])
            open_gaps = ctx.get("open_control_gaps", [])
            learned_coa = store.get_coa_roles(company_id, confirmed_only=True)
            for row_m in store.get_semantic_mappings(company_id, mapping_kind="side_label", confirmed_only=True):
                if isinstance(row_m.get("mapping"), dict):
                    for k, v in row_m["mapping"].items():
                        learned_sides[" ".join(str(k).strip().lower().split())] = str(v).strip().upper()
            for row_m in store.get_semantic_mappings(company_id, mapping_kind="column_map", confirmed_only=True):
                cfg = row_m.get("mapping")
                if row_m["scope_key"] in {"cfo_pnl", "cfo_ar_ap", "cfo_budget"} and isinstance(cfg, dict):
                    raw_cols = cfg.get("columns")
                    cols_cfg: dict[str, Any] = raw_cols if isinstance(raw_cols, dict) else cfg
                    for k, v in cols_cfg.items():
                        learned_cols[str(k)] = str(v)
            for row_m in store.get_semantic_mappings(company_id, mapping_kind="driver_rule", confirmed_only=True):
                driver_rules.append({
                    "scope_key": row_m["scope_key"],
                    "source_status": row_m["source_status"],
                    "rule": row_m["mapping"],
                })
        except FinDataError:
            store.upsert_company(company_id=company_id, name=entity or company_id, default_currency=cur, interaction_mode=m)

    eff_col_map = {**learned_cols, **{str(k): str(v) for k, v in (column_map or {}).items()}}
    eff_coa = {**learned_coa, **{" ".join(str(k).strip().lower().split()): str(v).strip().lower() for k, v in (coa_roles or {}).items()}}
    eff_sides = {**learned_sides, **{" ".join(str(k).strip().lower().split()): str(v).strip().upper() for k, v in (side_map or {}).items()}}

    has_stale = len(stale_sources) > 0
    if has_stale:
        limitations.append(f"{len(stale_sources)} registered source file(s) changed or missing since intake; refresh before relying on affected metrics.")

    # 1. P&L / Margin facts
    pnl = _pnl_totals(pnl_rows, eff_col_map, eff_coa)
    rev, cogs, opex = (pnl[key] for key in _PNL_COLUMNS)
    missing_pnl = [key for key, value in pnl.items() if value is None]
    if missing_pnl:
        limitations.append(f"P&L amounts are missing or unmapped for {', '.join(missing_pnl)}.")
    gross_profit = rev - cogs if rev is not None and cogs is not None else None
    operating_profit = gross_profit - opex if gross_profit is not None and opex is not None else None
    gross_margin_pct = _q2((gross_profit / rev) * Decimal("100")) if gross_profit is not None and rev is not None and rev > 0 else None

    # 2. Cash & Runway (reusing cfo-cashflow output if supplied, or direct cash balance)
    cash_bal = _known_decimal(cash_balance, "cash_balance")
    buf = parse_optional_decimal(min_cash_buffer, "min_cash_buffer", default=Decimal("0")) or Decimal("0")
    runway_weeks: Decimal | None = None
    trough_cash: Decimal | None = None
    trough_week: int | None = None
    cash_trust = "unknown"
    cash_source = "cash_input"
    forecast_for_snapshot: dict[str, Any] | None = None
    actual_date = ""
    bank_accounts: list[str] = []
    bank_receipt: dict[str, str] | None = None
    if bank_register is not None:
        checked_cash, actual_date, bank_accounts = _checked_bank_actual(bank_register, entity, period, cur)
        if cash_bal is not None and checked_cash != cash_bal:
            limitations.append("Supplied cash differs from the checked bank closing balance. The brief uses the checked balance.")
        cash_bal = checked_cash
        bank_receipt = bank_register[1]
        cash_source = f"{bank_receipt['path']}#cash_register_review.bank_closing_by_currency.{cur}"
    if cashflow_json:
        summ = _forecast_summary(cashflow_json, entity, period, cur, limitations)
        opening = _known_decimal(first_supplied(summ, "opening_cash", "cash_balance"), "cash_balance")
        if cash_bal is not None and opening is not None and cash_bal != opening:
            limitations.append("The forecast used a different opening balance. Rerun it with the current cash balance.")
            summ = {}
        elif cash_bal is None:
            cash_bal = opening
            cash_source = "cash_forecast"
        runway_weeks = _known_decimal(summ.get("runway_weeks"), "runway_weeks")
        trough_cash = _known_decimal(first_supplied(summ, "trough_cash", "minimum_projected_cash"), "trough_cash")
        if summ.get("trough_week") is not None:
            trough_week = int(summ["trough_week"])
        if not summ:
            limitations.append("The supplied forecast has no usable cash and runway values for this brief.")
        elif cashflow_json.get("check") == "cfo_cashflow":
            inputs = cashflow_json.get("input_summary") or {}
            forecast_for_snapshot = {
                "scope": cashflow_json.get("review_scope"),
                "parameters": cashflow_json.get("parameters"),
                "weekly": (inputs.get("rolling_13_week_forecast") or {}).get(cur),
                "historical_periods": (inputs.get("historical_monthly_cashflow") or {}).get(cur),
                "coverage_limitations": cashflow_json.get("coverage_limitations"),
                "opening_cash_basis": inputs.get("opening_cash_basis"),
                "opening_cash_bank_accounts": inputs.get("opening_cash_bank_accounts"),
                "cash_register_source": cashflow_json.get("cash_register_source"),
                "forecast_receipt": forecast_receipt,
            }
    elif cash_bal is not None:
        limitations.append("13-week cash forecast not supplied; runway weeks not modeled.")
    else:
        limitations.append("Cash balance and 13-week forecast not supplied; liquidity position is unknown.")
    if cash_bal is not None:
        if has_stale:
            cash_trust = "stale"
        elif bank_receipt:
            cash_trust = "verified"
        elif cash_source == "cash_forecast":
            cash_trust = "derived"
        else:
            cash_trust = "assumption"

    # 3. Working capital (AR/AP & DSO/DPO)
    ar_total = Decimal("0")
    ar_overdue = Decimal("0")
    ap_total = Decimal("0")
    ap_overdue = Decimal("0")
    seen_sides: set[str] = set()
    incomplete_sides: set[str] = set()
    ar_age_known = True
    ap_age_known = True
    side_locations: dict[str, str] = {}
    if ar_ap_rows:
        for row in ar_ap_rows:
            raw_side = str(_mapped_value(row, eff_col_map, "ledger_side", "ledger_side", "side", "type") or "").strip()
            norm_side = " ".join(raw_side.lower().split())
            side = eff_sides.get(norm_side, raw_side.upper())
            if side in {"AR", "RECEIVABLE", "CUSTOMER"}:
                side = "AR"
            elif side in {"AP", "PAYABLE", "VENDOR"}:
                side = "AP"
            else:
                incomplete_sides.update(("AR", "AP"))
                continue
            seen_sides.add(side)
            raw_amt = _mapped_value(row, eff_col_map, "open_amount", "open_amount", "amount", "balance")
            if raw_amt is None:
                incomplete_sides.add(side)
                continue
            amt = parse_optional_decimal(raw_amt, "amount")
            file = first_supplied(row, "_source_file", "source_file", "file") or "ar_ap"
            line = first_supplied(row, "_source_row", "source_row", "row")
            side_locations.setdefault(side, f"{file}:row {line if line is not None else '?'}")
            raw_days = _mapped_value(row, eff_col_map, "days_overdue", "days_overdue", "past_due_days")
            days_past = parse_optional_decimal(raw_days, "days_overdue")
            if side == "AR":
                ar_total += amt
                ar_age_known = ar_age_known and raw_days is not None
                if days_past > 0:
                    ar_overdue += amt
            else:
                ap_total += amt
                ap_age_known = ap_age_known and raw_days is not None
                if days_past > 0:
                    ap_overdue += amt
    known_sides = seen_sides - incomplete_sides
    has_ar = "AR" in known_sides
    has_ap = "AP" in known_sides
    if not has_ar:
        limitations.append("Open receivables balance is unknown. Supply complete mapped receivables.")
    if not has_ap:
        limitations.append("Open payables balance is unknown. Supply complete mapped payables.")
    if (has_ar and not ar_age_known) or (has_ap and not ap_age_known):
        limitations.append("Some open items have no ageing value; the affected overdue total is unknown.")

    days_dec = Decimal(str(max(1, int(period_days))))
    dso_days = _q2((ar_total / rev) * days_dec) if has_ar and rev is not None and rev > 0 else None
    dpo_days = _q2((ap_total / cogs) * days_dec) if has_ap and cogs is not None and cogs > 0 else None

    # 4. Record semantic facts with lineage in SQLite if store provided
    pnl_trust = "unknown" if missing_pnl else ("stale" if has_stale else "verified")
    ar_trust = ("stale" if has_stale else "verified") if has_ar else "unknown"
    ap_trust = ("stale" if has_stale else "verified") if has_ap else "unknown"
    working_capital_trust = ar_trust if has_ar and has_ap else "unknown"
    metrics_to_record: list[tuple[str, str, str, str, str]] = []
    pnl_loc = ""
    if pnl_rows:
        first_row = pnl_rows[0]
        pnl_loc = f"{first_row.get('_source_file', first_row.get('file', 'pnl'))}:row {first_row.get('_source_row', first_row.get('row', '?'))}"
    for key, value, definition in (
        ("revenue", rev, "Total recognized revenue for period"),
        ("gross_profit", gross_profit, "Revenue minus COGS/direct costs"),
        ("operating_profit", operating_profit, "Gross profit minus operating expenses"),
        ("gross_margin_pct", gross_margin_pct, "(Revenue - COGS) / Revenue * 100"),
    ):
        if value is not None:
            metrics_to_record.append((key, str(_q2(value)), definition, "stale" if has_stale else "verified", pnl_loc))
    if cash_bal is not None:
        metrics_to_record.append(("cash_balance", str(_q2(cash_bal)), "Closing/current cash balance", cash_trust, cash_source))
    if has_ar:
        metrics_to_record.append(("ar_total", str(_q2(ar_total)), "Total open accounts receivable", ar_trust, side_locations["AR"]))
        if ar_age_known:
            metrics_to_record.append(("ar_overdue", str(_q2(ar_overdue)), "Overdue accounts receivable (>0 days past due)", ar_trust, side_locations["AR"]))
    if has_ap:
        metrics_to_record.append(("ap_total", str(_q2(ap_total)), "Total open accounts payable", ap_trust, side_locations["AP"]))

    prior_facts: dict[str, Decimal] = {}
    latest_prev_period: str | None = None
    forecast_actual: dict[str, str] | None = None
    if store is not None:
        for key, val_s, defn, ts, loc in metrics_to_record:
            store.record_financial_fact(
                company_id=company_id,
                fact_id=f"{entity}:{period}:{cur}:{key}",
                entity=entity,
                period=period,
                metric_key=key,
                value_decimal=val_s,
                unit_currency=cur,
                definition=defn,
                trust_status=ts,
                source_locator=loc,
            )
        prior = store.prior_cfo_snapshot(company_id, entity=entity, period=period, currency=cur)
        if actual_date and cash_bal is not None and cash_trust == "verified":
            earlier_forecast = store.prior_cfo_snapshot(company_id, entity=entity, period=period, currency=cur,
                                                        bank_forecast_before=actual_date)
            if earlier_forecast is not None:
                forecast_actual = _compare_forecast_to_bank(earlier_forecast, cash_bal, actual_date, cur, bank_accounts)
        if prior is not None:
            prior_days = prior["payload"]["period_days"]
            if prior_days == period_days or (28 <= prior_days <= 31 and 28 <= period_days <= 31):
                latest_prev_period = prior["period"]
                prior_facts = {
                    str(key): Decimal(str(value)) for key, value, _, trust, _ in prior["payload"]["facts"]
                    if trust in {"verified", "derived"}
                }
            else:
                limitations.append("The prior close covers a different reporting duration. Period changes are omitted.")
        else:
            # Cases written before snapshot versioning retain their scoped period comparisons.
            with store._connect() as conn:
                rows = conn.execute(
                    "SELECT metric_key, value_decimal, period, trust_status FROM financial_facts WHERE company_id = ? AND entity = ? AND unit_currency = ? AND period < ? ORDER BY period DESC, recorded_at DESC;",
                    (company_id, entity, cur, period),
                ).fetchall()
                latest_prev_period = rows[0]["period"] if rows else None
                if latest_prev_period:
                    for r in rows:
                        if r["period"] == latest_prev_period and r["trust_status"] in {"verified", "derived"}:
                            prior_facts.setdefault(str(r["metric_key"]), Decimal(str(r["value_decimal"])))

    var_pct_dec = parse_optional_decimal(variance_pct, "variance_pct", default=Decimal("15")) or Decimal("15")
    min_var_dec = parse_optional_decimal(min_variance_amount, "min_variance_amount", default=Decimal("10000")) or Decimal("10000")
    budget_variance = _compute_budget_variance(
        budget_rows=budget_rows,
        pnl_rows=pnl_rows,
        pnl_totals=pnl,
        columns=eff_col_map,
        coa=eff_coa,
        currency=cur,
        variance_pct=var_pct_dec,
        min_variance_amount=min_var_dec,
        has_stale=has_stale,
    )
    segment_breakdown = _compute_segment_breakdown(pnl_rows, eff_col_map, eff_coa, rev)
    driver_bridge = _compute_driver_bridge(
        rev=rev,
        gross_profit=gross_profit,
        gross_margin_pct=gross_margin_pct,
        operating_profit=operating_profit,
        prior_facts=prior_facts,
        latest_prev_period=latest_prev_period,
        driver_rules=driver_rules,
    )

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
    if has_ar and ar_age_known and ar_overdue > 0:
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
    if rev is not None and gross_profit is not None and gross_margin_pct is not None and "gross_margin_pct" in prior_facts:
        delta_gm = gross_margin_pct - prior_facts["gross_margin_pct"]
        if delta_gm <= Decimal("-2.00"):
            actions.append({
                "priority": 2,
                "title": f"Investigate gross margin drop ({delta_gm}% vs prior period)",
                "impact": fmt_report_amount(abs(gross_profit - (rev * prior_facts["gross_margin_pct"] / Decimal("100"))), cur),
                "confidence": pnl_trust,
                "action": "Review subcontractor/COGS spikes and unbilled revenue/rate discounts.",
            })
    if budget_variance:
        for out in budget_variance.get("outliers", [])[:2]:
            var_dec = abs(Decimal(out["variance"]))
            pct_dec = Decimal(out["variance_pct"])
            if out["direction"] == "unfavorable" and var_dec >= min_var_dec and pct_dec >= var_pct_dec:
                actions.append({
                    "priority": 2,
                    "title": f"Address unfavorable budget variance on '{out['account']}' ({pct_dec}%)",
                    "impact": fmt_report_amount(var_dec, cur),
                    "confidence": budget_variance["trust_status"],
                    "action": f"Actual {fmt_report_amount(Decimal(out['actual']), cur)} vs budget {fmt_report_amount(Decimal(out['budget']), cur)}; inspect underlying vouchers.",
                })

    actions.sort(key=lambda item: int(item["priority"]))

    # 6. Minimum Viable Truth / Next highest-value input
    if open_needs:
        next_input = open_needs[0]["smallest_input"]
    elif missing_pnl and pnl_rows:
        next_input = "Confirm the missing P&L amounts for this entity and period."
    elif not has_ar or not has_ap:
        next_input = "Supply the open receivables and payables needed to finish the working-capital review."
    elif missing_pnl:
        next_input = "Supply the P&L for this entity and period."
    else:
        next_input = "None required for current decision."

    kpis = {
        "entity": entity,
        "period": period,
        "currency": cur,
        "revenue": str(_q2(rev)) if rev is not None else None,
        "gross_profit": str(_q2(gross_profit)) if gross_profit is not None else None,
        "gross_margin_pct": str(gross_margin_pct) if gross_margin_pct is not None else None,
        "operating_profit": str(_q2(operating_profit)) if operating_profit is not None else None,
        "cash_balance": str(_q2(cash_bal)) if cash_bal is not None else None,
        "runway_weeks": str(runway_weeks) if runway_weeks is not None else None,
        "ar_total": str(_q2(ar_total)) if has_ar else None,
        "ar_overdue": str(_q2(ar_overdue)) if has_ar and ar_age_known else None,
        "ap_total": str(_q2(ap_total)) if has_ap else None,
        "ap_overdue": str(_q2(ap_overdue)) if has_ap and ap_age_known else None,
        "dso_days": str(dso_days) if dso_days is not None else None,
        "dpo_days": str(dpo_days) if dpo_days is not None else None,
        "trust": {"pnl": pnl_trust, "cash": cash_trust, "working_capital": working_capital_trust, "receivables": ar_trust, "payables": ap_trust},
    }

    snapshot_version = None
    if store is not None and (metrics_to_record or forecast_for_snapshot):
        snapshot_payload = {
            "findet_version": FINDET_VERSION,
            "period_days": period_days,
            "kpis": kpis,
            "facts": metrics_to_record,
            "source_rows": {"pnl": _snapshot_sources(pnl_rows), "ar_ap": _snapshot_sources(ar_ap_rows)},
            "mappings": {"columns": eff_col_map, "coa_roles": eff_coa, "side_labels": eff_sides},
            "forecast": forecast_for_snapshot,
            "bank_actual": {"as_of": actual_date, "receipt": bank_receipt, "account_ids": bank_accounts} if bank_receipt else None,
            "forecast_actual": forecast_actual,
        }
        snapshot_version = store.record_cfo_snapshot(
            company_id, entity=entity, period=period, currency=cur,
            payload=json.loads(json.dumps(snapshot_payload, default=str)),
        )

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
        budget_variance=budget_variance,
        segment_breakdown=segment_breakdown,
        driver_bridge=driver_bridge,
    )
    if forecast_actual:
        rendered += (
            f"\nChecked bank cash on {actual_date} was {cur} {forecast_actual['checked_bank_cash']}. "
            f"The prior forecast projected {cur} {forecast_actual['projected_cash']} for that date. "
            f"Actual minus forecast was {cur} {forecast_actual['actual_minus_forecast']}.\n"
        )
    return {
        "company_id": company_id,
        "snapshot_version": snapshot_version,
        "forecast_actual": forecast_actual,
        "mode": m,
        "kpis": kpis,
        "prior_period_deltas": {
            k: str(_q2(Decimal(str(kpis[k])) - prior_facts[k]))
            for k in ("revenue", "gross_margin_pct", "operating_profit")
            if kpis.get(k) is not None and k in prior_facts
        },
        "budget_variance": budget_variance,
        "segment_breakdown": segment_breakdown,
        "driver_bridge": driver_bridge,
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
    budget_variance: dict[str, Any] | None = None,
    segment_breakdown: list[dict[str, Any]] | None = None,
    driver_bridge: dict[str, Any] | None = None,
) -> str:
    lines = [f"## Business Health Brief — {entity} ({period})", ""]
    lines.append("### What Happened")
    if kpis["revenue"] is not None:
        margin = f"{kpis['gross_margin_pct']}%" if kpis["gross_margin_pct"] is not None else "unknown"
        profit = kpis["operating_profit"]
        lines.append(
            f"- Revenue: **{fmt_report_amount(Decimal(kpis['revenue']), cur)}** | "
            f"Gross margin: **{margin}** | "
            f"Operating profit: **{fmt_report_amount(Decimal(profit), cur) if profit is not None else 'unknown'}**"
        )
    if kpis["cash_balance"] is not None:
        runway_part = f" | Estimated runway: **{kpis['runway_weeks']} weeks**" if kpis["runway_weeks"] else ""
        lines.append(f"- Cash on hand: **{fmt_report_amount(Decimal(kpis['cash_balance']), cur)}**{runway_part}")
    if kpis["ar_total"] is not None:
        overdue = kpis["ar_overdue"]
        ageing = f"{fmt_report_amount(Decimal(overdue), cur)} overdue" if overdue is not None else "overdue amount unknown"
        lines.append(f"- Open receivables: **{fmt_report_amount(Decimal(kpis['ar_total']), cur)}** (**{ageing}**)")
    if kpis["ap_total"] is not None:
        lines.append(f"- Open payables: **{fmt_report_amount(Decimal(kpis['ap_total']), cur)}**")
    if budget_variance and budget_variance.get("outliers"):
        top = budget_variance["outliers"][0]
        lines.append(
            f"- Budget vs Actual top variance: **{top['account']}** is **{top['direction']}** "
            f"({fmt_report_amount(Decimal(top['variance']), cur)}, {top['variance_pct']}%)"
        )
    if driver_bridge:
        lines.append(
            f"- Period bridge vs {driver_bridge['prior_period']}: revenue {fmt_report_amount(Decimal(driver_bridge['revenue_delta']), cur)}, "
            f"operating profit {fmt_report_amount(Decimal(driver_bridge['operating_profit_delta']), cur)}"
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
        if budget_variance and budget_variance.get("outliers"):
            lines.extend(["", "### Budget vs Actual Drivers"])
            for out in budget_variance["outliers"]:
                extra = f" — {out['fpa_calculation']}" if out.get("fpa_calculation") else ""
                lines.append(
                    f"- **{out['account']}** ({out['direction']}): Budget {fmt_report_amount(Decimal(out['budget']), cur)} vs Actual {fmt_report_amount(Decimal(out['actual']), cur)} "
                    f"(Variance {fmt_report_amount(Decimal(out['variance']), cur)}, {out['variance_pct']}%){extra}"
                )
        if segment_breakdown:
            lines.extend(["", "### Segment Margin Breakdown"])
            for seg in segment_breakdown:
                revenue_text = fmt_report_amount(Decimal(seg["revenue"]), cur) if seg["revenue"] is not None else "unknown"
                share_text = f" ({seg['revenue_share_pct']}%)" if seg["revenue_share_pct"] is not None else ""
                margin_text = f"{seg['gross_margin_pct']}%" if seg["gross_margin_pct"] is not None else "unknown"
                lines.append(f"- **{seg['segment']}**: Revenue {revenue_text}{share_text}, gross margin {margin_text}")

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
    rev = _known_decimal(kpis.get("revenue"), "revenue")
    gp = _known_decimal(kpis.get("gross_profit"), "gross_profit")
    op_prof = _known_decimal(kpis.get("operating_profit"), "operating_profit")
    cash = _known_decimal(kpis.get("cash_balance"), "cash_balance")
    opex = gp - op_prof if gp is not None and op_prof is not None else None

    ar_in = parse_optional_decimal(collect_ar_amount, "collect_ar_amount", default=Decimal("0")) or Decimal("0")
    opex_cut_p = parse_optional_decimal(cut_opex_pct, "cut_opex_pct", default=Decimal("0")) or Decimal("0")
    rev_delta_p = parse_optional_decimal(revenue_delta_pct, "revenue_delta_pct", default=Decimal("0")) or Decimal("0")
    hire_cost = parse_optional_decimal(new_hire_monthly_cost, "new_hire_monthly_cost", default=Decimal("0")) or Decimal("0")
    ap_defer = parse_optional_decimal(defer_ap_amount, "defer_ap_amount", default=Decimal("0")) or Decimal("0")

    rev_factor = Decimal("1") + (rev_delta_p / Decimal("100"))
    scen_rev = _q2(rev * rev_factor) if rev is not None else None
    # Assume proportional variable COGS when revenue moves.
    scen_gp = _q2(gp * rev_factor) if gp is not None else None
    scen_opex = _q2(opex * (Decimal("1") - opex_cut_p / Decimal("100")) + hire_cost) if opex is not None else None
    gross_effect = scen_gp - gp if scen_gp is not None and gp is not None else (None if rev_delta_p else Decimal("0"))
    expense_effect = scen_opex - opex if scen_opex is not None and opex is not None else (None if opex_cut_p else _q2(hire_cost))
    profit_delta = _q2(gross_effect - expense_effect) if gross_effect is not None and expense_effect is not None else None
    scen_op_profit = _q2(op_prof + profit_delta) if op_prof is not None and profit_delta is not None else None
    cash_delta = _q2(ar_in + ap_defer + profit_delta) if profit_delta is not None else None
    scen_cash = _q2(cash + cash_delta) if cash is not None and cash_delta is not None else None

    def money(value: Decimal | None) -> str | None:
        return str(_q2(value)) if value is not None else None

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
            "revenue": money(rev),
            "operating_profit": money(op_prof),
            "cash_balance": money(cash),
        },
        "projected": {
            "revenue": money(scen_rev),
            "gross_profit": money(scen_gp),
            "operating_profit": money(scen_op_profit),
            "cash_balance": money(scen_cash),
        },
        "deltas": {
            "operating_profit_delta": money(profit_delta),
            "cash_balance_delta": money(cash_delta),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Generate a progressive Virtual CFO brief with SQLite fact lineage.")
    p.add_argument("--company-id", required=True)
    p.add_argument("--entity", required=True)
    p.add_argument("--period", required=True)
    p.add_argument("--currency", default="")
    p.add_argument("--pnl", default="")
    p.add_argument("--budget", default="", help="Optional budget CSV/XLSX/JSON rows for variance & driver analysis.")
    p.add_argument("--ar-ap", default="")
    p.add_argument("--cash-balance", default="")
    p.add_argument("--min-cash-buffer", default="")
    p.add_argument("--cashflow-json", default="")
    p.add_argument("--case-dir", default="", help="Case that recorded the bank register used for checked actual cash.")
    p.add_argument("--bank-register", default="", help="Latest verified bank-register output from --case-dir.")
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
    p.add_argument("--variance-pct", default="15", help="Material budget variance %% threshold (default 15).")
    p.add_argument("--min-variance-amount", default="10000", help="Material minimum monetary budget variance (default 10000).")
    p.add_argument("--out", default="")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        checked_bank_register = forecast_receipt = None
        case_store_dir = ""
        case_scope = {}
        if args.bank_register and not args.case_dir:
            raise FinDataError("Use --case-dir with --bank-register to verify the saved evidence receipt.")
        cf_doc = load_json_object(args.cashflow_json) if args.cashflow_json and not args.case_dir else None
        if args.case_dir:
            from case_manager import read_check_receipt, read_json, resolve_case_store_settings

            case = Path(args.case_dir).expanduser().resolve()
            manifest = read_json(case / "evidence-manifest.json")
            case_store_dir, company_id = resolve_case_store_settings(manifest)
            if company_id != args.company_id:
                raise FinDataError("The selected case belongs to a different company.")
            case_scope = manifest.get("case_meta", {}).get("review_scope", {})
            if args.bank_register:
                checked_bank_register = read_check_receipt(args.bank_register, args.case_dir, "bank-register")
            if args.cashflow_json:
                cf_doc, forecast_receipt = read_check_receipt(args.cashflow_json, args.case_dir, "cfo-cashflow")
        col_map = load_json_object(args.columns_json) if args.columns_json else None
        coa_map = load_json_object(args.coa_map) if args.coa_map else None
        side_map = load_json_object(args.side_map) if args.side_map else None
        res = build_cfo_brief(
            company_id=args.company_id,
            entity=args.entity,
            period=args.period,
            currency=args.currency,
            pnl_rows=load_records(args.pnl) if args.pnl else None,
            budget_rows=load_records(args.budget) if args.budget else None,
            ar_ap_rows=load_records(args.ar_ap) if args.ar_ap else None,
            cash_balance=args.cash_balance or None,
            min_cash_buffer=args.min_cash_buffer or None,
            cashflow_json=cf_doc,
            forecast_receipt=forecast_receipt,
            bank_register=checked_bank_register,
            store_dir=args.store_dir or case_store_dir or None,
            period_days=args.period_days,
            mode=args.mode,
            column_map=col_map if isinstance(col_map, dict) else None,
            coa_roles=coa_map if isinstance(coa_map, dict) else None,
            side_map=side_map if isinstance(side_map, dict) else None,
            variance_pct=args.variance_pct,
            min_variance_amount=args.min_variance_amount,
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
        out_path = workspace_output_path(args.out) if args.out else None
        if out_path is not None:
            atomic_write_text(out_path, json.dumps(res, indent=2, ensure_ascii=False))
        # A standalone brief can select a different scope from the linked company case.
        # Only attach a case receipt when it describes that case's own period, entity and currency.
        if case_scope and (args.entity.strip(), args.period.strip(), args.currency.strip().upper()) == (
            case_scope.get("entity_id"), case_scope.get("period"), case_scope.get("currency"),
        ):
            from case_manager import append_journal_entry

            append_journal_entry(case, {
                "action": "analysis", "tool": "cfo_brief.py",
                "status": "needs_review" if res["limitations"] else "checked",
                "summary": "Calculated the CFO briefing for the case.",
                "outputs": {"out_file": str(out_path) if out_path is not None else None,
                            "snapshot_version": res["snapshot_version"]},
            })
    except (FinDataError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
