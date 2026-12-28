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
from typing import Any, TypedDict

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from checks.fpa_marketplace import check_fpa_and_marketplace, costs_shown_negative  # noqa: E402
from finmath import (  # noqa: E402
    FINDET_VERSION,
    FinDataError,
    amount_currency,
    atomic_write_text,
    first_supplied,
    fmt_report_amount,
    load_json_object,
    load_records,
    make_citation,
    material_floor,
    parse_decimal,
    parse_optional_decimal,
    protect_inputs,
    quantize_money,
    require_amount_currency,
    require_single_currency,
    workspace_output_path,
)
from checks.bank_register import credit_line_text, register_movements  # noqa: E402
from checks.finance_ops import cash_outlook  # noqa: E402
from finance_decisions import cash_review_key  # noqa: E402
from state_store import FinDetStateStore, stable_hash  # noqa: E402
from jurisdictions import recorded_scope_values  # noqa: E402

_MODES = ("simple", "guided", "advanced")
_PNL_COLUMNS = ("revenue", "cogs", "opex")


class _BriefScope(TypedDict):
    jurisdiction: str
    registration_id: str | None


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _scope_brief_rows(
    rows: list[dict[str, Any]] | None, *, entity: str, period: str, source: str, limitations: list[str],
    jurisdiction: str = "", registration_id: str | None = None,
) -> list[dict[str, Any]]:
    if not rows:
        return []
    requested = {"entity": entity.strip(), "period": period.strip()}
    if jurisdiction:
        requested["jurisdiction"] = jurisdiction
    if registration_id:
        requested["registration_id"] = registration_id
    scopes = []
    for row in rows:
        entity_ids = {str(row[key]).strip() for key in ("entity_id", "legal_entity_id") if first_supplied(row, key) is not None}
        entity_name = first_supplied(row, "entity")
        scopes.append({"entity": entity_ids or ({str(entity_name).strip()} if entity_name else set()),
                       **{key: recorded_scope_values(row, key) for key in requested if key != "entity"}})
    recorded_fields = {field for field in requested if any(scope[field] for scope in scopes)}
    if registration_id:
        recorded_fields.add("registration_id")
    selected = [
        row for row, scope in zip(rows, scopes, strict=True)
        if all(scope[field] == {requested[field]} for field in recorded_fields)
    ]
    if len(selected) != len(rows):
        limitations.append(f"{source}: excluded {len(rows) - len(selected)} row(s) outside or missing the selected scope ({', '.join(sorted(recorded_fields))}).")
    if selected and recorded_fields != requested.keys():
        missing = ", ".join(sorted(requested.keys() - recorded_fields))
        limitations.append(f"{source}: the requested {missing} applies to this pre-scoped input because those fields are absent.")
    return selected


def _cfo_norm_key(s: str) -> str:
    """Normalize column name for case/space/underscore-insensitive matching inside cfo_brief."""
    return s.casefold().replace(" ", "").replace("_", "")


def _cfo_first_supplied(row: dict[str, Any], *fields: str | None) -> Any:
    """Like first_supplied, but also tries case/space/underscore-normalized keys.

    Exact match wins first; normalization is a fallback.  When two or more row
    columns normalize to the same key AND none of them is an exact match for the
    requested field, the lookup returns None rather than silently picking the first
    match — the caller must treat the value as unmatched and name the collision.
    Does NOT change global first_supplied.
    """
    # Build normalized key index: normalized_key -> list of all row column names.
    norm_index: dict[str, list[str]] = {}
    for k in row:
        nk = _cfo_norm_key(k)
        norm_index.setdefault(nk, []).append(k)

    for f in fields:
        if f is None:
            continue
        # Exact match first (always wins, even when other columns share the norm key).
        if f in row:
            v = row[f]
            if v is not None and not (isinstance(v, str) and not v.strip()):
                return v
        # Normalized fallback: use only when exactly one row column shares the norm key
        # with the requested field, and that column is not the field itself (already tried).
        nf = _cfo_norm_key(f)
        candidates = [c for c in norm_index.get(nf, []) if c != f]
        if len(candidates) == 1:
            v = row[candidates[0]]
            if v is not None and not (isinstance(v, str) and not v.strip()):
                return v
        # len(candidates) > 1: ambiguous — do not pick silently; fall through.
    return None


def _mapped_value(row: dict[str, Any], columns: dict[str, str], field: str, *aliases: str) -> Any:
    column = columns.get(field)
    return _cfo_first_supplied(row, column) if column else _cfo_first_supplied(row, *aliases)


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
    floor: Decimal | None = None,
) -> dict[str, Any]:
    scope = cashflow.get("review_scope") or {}
    params = cashflow.get("parameters") or {}
    if cashflow.get("check") != "cfo_cashflow":
        summary = cashflow.get("summary") or cashflow
        for block in (scope, params, cashflow, summary):
            if (any(str(block[key]).strip().casefold() != entity.casefold() for key in ("entity", "entity_id") if block.get(key))
                    or any(str(block[key])[:7] != period for key in ("period", "as_of_date") if block.get(key))
                    or any(str(block[key]).upper() != currency for key in ("currency", "opening_cash_currency") if block.get(key))):
                limits.append("Cash forecast covers a different entity, period or currency. Run it for this brief.")
                return {}
        return summary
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
    weekly = (inputs.get("rolling_13_week_forecast") or {}).get(currency) or []
    if opening_currency != currency or params.get("opening_cash") is None:
        request = f"Supply the {currency} bank balance for {entity} on {params.get('as_of_date') or period}."
        last = weekly[-1] if weekly else {}
        if last.get("cumulative_net_movement") is not None:
            limits.append(f"Projected net movement through {last['week_end']} is {currency} {last['cumulative_net_movement']}. "
                          "Available cash is unknown.")
        limits.append(request)
        return {"opening_request": request}
    if floor is None:
        floor = _known_decimal(params.get("min_cash_buffer"), "min_cash_buffer") or Decimal("0")
    outlook = cash_outlook(weekly, floor, currency)
    if not outlook:
        limits.append("The weekly cash balances are incomplete. Refresh the forecast to check the lowest balance.")
    return {
        "opening_cash": params["opening_cash"],
        "min_cash_buffer": params.get("min_cash_buffer"),
        "runway_weeks": currencies[currency].get("runway_weeks"),
        **outlook,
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


def _credit_lines(document: dict[str, Any], currency: str) -> list[dict[str, Any]]:
    """Overdraft and cash credit accounts at the closing date. Their limits are borrowing room and never count as cash."""
    return [line for line in document["cash_register_review"].get("credit_lines") or [] if line["currency"] == currency]


def _overdrawn_note(document: dict[str, Any] | None, currency: str, cash: Decimal) -> str:
    """A balance below zero may be a loan account that was listed as an ordinary bank account."""
    accounts = [row["account_id"] for row in (document or {}).get("cash_register_review", {}).get("overdrawn_bank_accounts") or []
                if row["currency"] == currency]
    if not accounts and (document is not None or cash >= 0):
        return ""
    name = ", ".join(accounts) or "this account"
    return f" If {name} is an overdraft or cash credit account, list it as overdraft with its limit. Money borrowed within a limit is not a cash shortfall."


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
    currency: str,
    amount_field_override: str = "",
    cost_signs: dict[str, int] | None = None,
    sign_notes: list[str] | None = None,
) -> dict[str, Decimal | None]:
    """Total revenue and costs. Costs written with minus signs come back as positive costs.

    cost_signs receives the sign used for each cost, and sign_notes receives what to confirm.
    """
    amounts: dict[str, list[Decimal]] = {key: [] for key in _PNL_COLUMNS}
    totals: dict[str, Decimal] = dict.fromkeys(_PNL_COLUMNS, Decimal("0"))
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
                require_amount_currency(value, currency, key)
                amounts[key].append(parse_optional_decimal(value, key))
                totals[key] += amounts[key][-1]
    for key, label in (("cogs", "Cost of sales"), ("opex", "Operating expenses")):
        reversed_sign, mixed = costs_shown_negative(amounts[key])
        if reversed_sign:
            totals[key] = -totals[key]
            if cost_signs is not None:
                cost_signs[key] = -1
        if sign_notes is not None and mixed:
            sign_notes.append(f"{label}: some amounts have plus signs and some minus. Confirm which lines are costs and which are credits.")
        elif sign_notes is not None and reversed_sign:
            sign_notes.append(f"{label}: the amounts are negative, so they are deducted as costs. Confirm that they are not credits.")
    return {key: total if key in seen and key not in incomplete else None for key, total in totals.items()}


def _budget_totals(budget: Decimal, actual: Decimal, currency: str, gaps: list[dict[str, Any]]) -> dict[str, Any]:
    paired = {"budget": fmt_report_amount(budget, currency), "actual": fmt_report_amount(actual, currency),
              "variance": fmt_report_amount(actual - budget, currency)}
    complete = not any(gap["kind"] == "bva_budget_pair_incomplete" for gap in gaps)
    return {"paired_totals": paired, "total_budget": paired["budget"] if complete else None,
            "total_actual": paired["actual"] if complete else None, "net_variance": paired["variance"] if complete else None}


def _compute_budget_variance(
    *,
    budget_rows: list[dict[str, Any]],
    pnl_rows: list[dict[str, Any]],
    pnl_totals: dict[str, Decimal | None],
    columns: dict[str, str],
    coa: dict[str, str],
    currency: str,
    variance_pct: Decimal,
    min_variance_amount: Decimal | None,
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
        b_totals = _pnl_totals(budget_rows, columns, coa, currency=currency, amount_field_override="budget_amount")
        coverage = []
        b_sum = Decimal("0")
        a_sum = Decimal("0")
        for key in _PNL_COLUMNS:
            b_val = b_totals.get(key)
            a_val = pnl_totals.get(key)
            if b_val is None or a_val is None:
                if b_val is not None or a_val is not None:
                    coverage.append({"kind": "bva_budget_pair_incomplete", "category": key,
                                     "detail": f"Confirm the budget and actual amounts for {key}."})
                continue
            b_sum += b_val
            a_sum += a_val
            diff = a_val - b_val
            pct = abs(diff) * 100 / abs(b_val) if b_val else None
            favorable = (diff >= 0) if key == "revenue" else (diff <= 0)
            outliers.append({
                "account": key,
                "role": key,
                "budget": fmt_report_amount(b_val, currency),
                "actual": fmt_report_amount(a_val, currency),
                "variance": fmt_report_amount(diff, currency),
                "variance_pct": str(_q2(pct)) if pct is not None else None,
                "direction": "favorable" if favorable else "unfavorable",
                "citations": [make_citation(budget_rows[0], f"budget {key}"), make_citation(pnl_rows[0], f"actual {key}")],
            })
        floor = material_floor(min_variance_amount, [Decimal(it[side]) for it in outliers for side in ("budget", "actual")])
        for it in outliers:
            pct_text, change = it["variance_pct"], abs(Decimal(it["variance"]))
            it["material_outlier"] = bool(change) and change >= floor and (pct_text is None or Decimal(pct_text) >= variance_pct)
        outliers.sort(key=lambda it: abs(Decimal(it["variance"])), reverse=True)
        return {
            "currency": currency,
            "trust_status": trust,
            "mode": "wide_pnl",
            "coverage": coverage,
            **_budget_totals(b_sum, a_sum, currency, coverage),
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
        signs: dict[str, int] = {}
        _pnl_totals(src, columns, coa, currency=currency, amount_field_override=amt_field, cost_signs=signs)
        for idx, row in enumerate(src, 1):
            label = str(_mapped_value(row, columns, "account", "account_name", "account", "ledger_name", "ledger", "head", "category") or "").strip()
            raw_amt = _mapped_value(row, columns, amt_field if columns.get(amt_field) else "amount", *aliases)
            require_amount_currency(raw_amt, currency, amt_field)
            amt = _known_decimal(raw_amt, amt_field)
            norm_lbl = " ".join(label.lower().split())
            role = str(row.get("account_role") or coa.get(norm_lbl) or "unmapped").strip().lower()
            if amt is not None:
                amt *= signs.get(role, 1)
            entry = target_map.setdefault(norm_lbl, {"label": label, "role": role, "amt": Decimal("0"), "rows": []})
            if amt is not None:
                entry["amt"] += amt
            entry["rows"].append(row)
            qty = _mapped_value(row, columns, "qty", "qty", "quantity", "units")
            n_rec: dict[str, Any] = {
                "category": norm_lbl,
                "amount": str(amt) if amt is not None else None,
                "currency": currency,
                "_source_file": row.get("_source_file", row.get("file", "bva")),
                "_source_row": row.get("_source_row", row.get("row", idx)),
            }
            for field in ("sku", "product_id", "item", "unit_of_measure", "uom", "unit"):
                if field in row:
                    n_rec[field] = row[field]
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
        require_paired_budget=True,
    )
    incomplete = {gap["category"] for gap in fpa_res["coverage_limitations"] if gap["kind"] == "bva_budget_pair_incomplete"}
    fpa_by_cat = {str(f.get("category") or ""): f for f in fpa_res.get("findings", []) if f.get("kind") == "bva_variance_outlier"}

    b_sum = Decimal("0")
    a_sum = Decimal("0")
    for norm_lbl in sorted((b_map.keys() & a_map.keys()) - incomplete - {"", "unknown"}):
        b_ent, a_ent = b_map[norm_lbl], a_map[norm_lbl]
        b_val, a_val = b_ent["amt"], a_ent["amt"]
        b_sum += b_val
        a_sum += a_val
        diff = a_val - b_val
        pct = _q2(abs(diff) * 100 / abs(b_val)) if b_val else None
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
            "budget": fmt_report_amount(b_val, currency),
            "actual": fmt_report_amount(a_val, currency),
            "variance": fmt_report_amount(diff, currency),
            "variance_pct": str(pct) if pct is not None else None,
            "direction": direction,
            "material_outlier": fpa_match is not None,
            **({"fpa_calculation": fpa_match["calculation"]} if fpa_match else {}),
            **({"drivers": fpa_match["drivers"]} if fpa_match and "drivers" in fpa_match else {}),
            "citations": (fpa_match["citations"] if fpa_match else [
                make_citation(r, "budget/actual row") for r in [*b_ent.get("rows", [])[:2], *a_ent.get("rows", [])[:2]]
            ]),
        })
    outliers.sort(key=lambda it: abs(Decimal(it["variance"])), reverse=True)
    return {
        "currency": currency,
        "trust_status": trust,
        "mode": "account_level",
        **_budget_totals(b_sum, a_sum, currency, fpa_res["coverage_limitations"]),
        "outliers": outliers,
        "coverage": fpa_res.get("coverage_limitations", []),
    }


def _compute_segment_breakdown(
    rows: list[dict[str, Any]],
    columns: dict[str, str],
    coa: dict[str, str],
    total_revenue: Decimal | None,
    currency: str = "",
    cost_signs: dict[str, int] | None = None,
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
                bucket[key] = bucket.get(key, Decimal("0")) + amount * (cost_signs or {}).get(key, 1)

    out: list[dict[str, Any]] = []
    for seg, vals in sorted(seg_acc.items(), key=lambda item: item[1].get("revenue", Decimal("0")), reverse=True):
        blocked = unassigned_roles | incomplete.get(seg, set())
        s_rev, s_cogs, s_opex = (None if key in blocked else vals.get(key) for key in _PNL_COLUMNS)
        s_gp = s_rev - s_cogs if s_rev is not None and s_cogs is not None else None
        gm_pct = _q2((s_gp / s_rev) * Decimal("100")) if s_gp is not None and s_rev is not None and s_rev > 0 else None
        share_pct = _q2((s_rev / total_revenue) * Decimal("100")) if (s_rev is not None and total_revenue is not None and total_revenue > 0) else None
        out.append({
            "segment": seg,
            "revenue": fmt_report_amount(s_rev, currency) if s_rev is not None else None,
            "cogs": fmt_report_amount(s_cogs, currency) if s_cogs is not None else None,
            "opex": fmt_report_amount(s_opex, currency) if s_opex is not None else None,
            "gross_profit": fmt_report_amount(s_gp, currency) if s_gp is not None else None,
            "gross_margin_pct": str(gm_pct) if gm_pct is not None else None,
            "revenue_share_pct": str(share_pct) if share_pct is not None else None,
        })
    return out


def _compute_driver_bridge(
    *,
    rev: Decimal | None,
    gross_profit: Decimal | None,
    currency: str,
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

    scale_eff: Decimal | None = None
    rate_eff: Decimal | None = None
    if prev_rev > 0 and rev > 0:
        # Use the underlying ratio. Assign the minor-unit remainder to the rate effect.
        scale_eff = quantize_money(rev_delta * prev_gp / prev_rev, currency)
        rate_eff = quantize_money(gp_delta, currency) - scale_eff

    return {
        "prior_period": latest_prev_period,
        "revenue_delta": fmt_report_amount(rev_delta, currency),
        "gross_profit_delta": fmt_report_amount(gp_delta, currency),
        "revenue_scale_margin_effect": str(scale_eff) if scale_eff is not None else None,
        "gross_margin_rate_effect": str(rate_eff) if rate_eff is not None else None,
        "opex_delta": fmt_report_amount(opex_delta, currency),
        "operating_profit_delta": fmt_report_amount(op_delta, currency),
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
    min_variance_amount: Decimal | str | None = None,
    jurisdiction: str = "",
    registration_id: str | None = None,
    margin_drop_pp: Decimal | str | None = None,
) -> dict[str, Any]:
    """Build a deterministic, lineage-tracked CFO snapshot and progressive brief."""
    margin_trigger = _known_decimal(margin_drop_pp, "margin_drop_pp")
    if margin_trigger is not None and margin_trigger < 0:
        raise FinDataError("Supply a nonnegative margin decline threshold in percentage points.")
    m = str(mode or "simple").strip().lower()
    if m not in _MODES:
        raise FinDataError(f"Unsupported mode '{mode}'. Choose from: {', '.join(_MODES)}.")

    entity, period = entity.strip(), period.strip()
    if not entity or not period:
        raise FinDataError("Supply the entity and reporting period for the CFO brief.")
    limitations: list[str] = []
    if not jurisdiction:
        countries = {value for rows in (pnl_rows, budget_rows, ar_ap_rows) for row in rows or []
                     for value in recorded_scope_values(row, "jurisdiction")}
        if len(countries) > 1:
            raise FinDataError("Select a case with the intended jurisdiction before combining these records.")
        jurisdiction = next(iter(countries), "")
    dimensions: _BriefScope = {"jurisdiction": jurisdiction, "registration_id": registration_id or None}
    pnl_rows = _scope_brief_rows(pnl_rows, entity=entity, period=period, source="P&L", limitations=limitations, **dimensions)
    budget_rows = _scope_brief_rows(budget_rows, entity=entity, period=period, source="Budget", limitations=limitations, **dimensions)
    ar_ap_rows = _scope_brief_rows(ar_ap_rows, entity=entity, period=period, source="AR/AP", limitations=limitations, **dimensions)
    combined = [*pnl_rows, *budget_rows, *ar_ap_rows]
    if not combined and not currency.strip():
        raise FinDataError("Give the currency of these figures. The records supplied do not state one.")
    cur = require_single_currency(combined, default_currency=currency) if combined else currency.strip().upper()
    if currency.strip() and cur != currency.strip().upper():
        raise FinDataError("The CFO inputs must match the requested currency.")
    require_amount_currency(cash_balance, cur, "Cash")
    require_amount_currency(min_cash_buffer, cur, "Minimum cash balance")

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
            ctx = store.load_cfo_context(company_id, entity=entity, period=period, currency=cur,
                                         jurisdiction=jurisdiction, registration_id=registration_id, all_decisions=True)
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
    cost_signs: dict[str, int] = {}
    sign_notes: list[str] = []
    pnl = _pnl_totals(pnl_rows, eff_col_map, eff_coa, currency=cur, cost_signs=cost_signs, sign_notes=sign_notes)
    rev, cogs, opex = (pnl[key] for key in _PNL_COLUMNS)
    missing_pnl = [key for key, value in pnl.items() if value is None]
    if missing_pnl:
        limitations.append(f"P&L amounts are missing or unmapped for {', '.join(missing_pnl)}.")
    gross_profit = rev - cogs if rev is not None and cogs is not None else None
    operating_profit = gross_profit - opex if gross_profit is not None and opex is not None else None
    if rev is not None and rev < 0:
        sign_notes.append("Revenue is negative in total. Confirm whether the export writes income with a minus sign.")
    if rev is not None and cogs is not None and cogs < 0 and not any(note.startswith("Cost of sales") for note in sign_notes):
        sign_notes.append("Cost of sales is negative in total. Confirm whether these lines are costs or credits.")
    limitations.extend(sign_notes)
    gross_margin_pct = _q2((gross_profit / rev) * Decimal("100")) if gross_profit is not None and rev is not None and rev > 0 else None

    # 2. Cash & Runway (reusing cfo-cashflow output if supplied, or direct cash balance)
    cash_bal = _known_decimal(cash_balance, "cash_balance")
    buf = _known_decimal(min_cash_buffer, "min_cash_buffer")
    runway_weeks: Decimal | None = None
    trough_cash: Decimal | None = None
    trough_week: int | None = None
    summ: dict[str, Any] = {}
    forecast_request = ""
    cash_trust = "unknown"
    cash_source = "cash_input"
    forecast_for_snapshot: dict[str, Any] | None = None
    actual_date = ""
    bank_accounts: list[str] = []
    credit_lines: list[dict[str, Any]] = []
    bank_receipt: dict[str, str] | None = None
    for document, label in ((bank_register[0] if bank_register else None, "Bank register"), (cashflow_json, "Cash forecast")):
        if not document:
            continue
        declared = document.get("review_scope") or {}
        for field, expected in dimensions.items():
            values = recorded_scope_values(declared, field) | recorded_scope_values(document, field)
            if (expected and values and values != {expected}) or (field == "registration_id" and bool(values) != bool(expected)):
                raise FinDataError(f"{label} does not establish the selected {field}. Use a matching receipt.")
    if bank_register is not None:
        checked_cash, actual_date, bank_accounts = _checked_bank_actual(bank_register, entity, period, cur)
        if cash_bal is not None and checked_cash != cash_bal:
            limitations.append("Supplied cash differs from the checked bank closing balance. The brief uses the checked balance.")
        cash_bal = checked_cash
        credit_lines = _credit_lines(bank_register[0], cur)
        bank_receipt = bank_register[1]
        cash_source = f"{bank_receipt['path']}#cash_register_review.bank_closing_by_currency.{cur}"
    if cashflow_json:
        summ = _forecast_summary(cashflow_json, entity, period, cur, limitations, buf)
        if bank_receipt and cashflow_json.get("check") == "cfo_cashflow":
            source = cashflow_json.get("input_summary") or {}
            if ((cashflow_json.get("parameters") or {}).get("as_of_date") != actual_date
                    or (source.get("opening_cash_basis") == "case_bank_register"
                        and (not bank_accounts or source.get("opening_cash_bank_accounts") != bank_accounts))):
                limitations.append("Rerun the forecast for the checked bank date and accounts.")
                summ = {}
        if any((tag := amount_currency(summ.get(key))) and tag != cur
               for key in ("opening_cash", "cash_balance", "min_cash_buffer", "trough_cash", "minimum_projected_cash")):
            limitations.append("Forecast amounts use a different currency. Supply the forecast in the brief currency.")
            summ = {}
        opening = _known_decimal(first_supplied(summ, "opening_cash", "cash_balance"), "cash_balance")
        if cash_bal is not None and opening is not None and cash_bal != opening:
            limitations.append("The forecast used a different opening balance. Rerun it with the current cash balance.")
            summ = {}
        elif cash_bal is None:
            cash_bal = opening
            cash_source = "cash_forecast"
        if buf is None:
            buf = _known_decimal(summ.get("min_cash_buffer"), "min_cash_buffer")
        runway_weeks = _known_decimal(summ.get("runway_weeks"), "runway_weeks")
        trough_cash = _known_decimal(first_supplied(summ, "trough_cash", "minimum_projected_cash"), "trough_cash")
        if summ.get("trough_week") is not None:
            trough_week = int(summ["trough_week"])
        if not summ:
            limitations.append("The supplied forecast has no usable cash and runway values for this brief.")
        elif cashflow_json.get("check") == "cfo_cashflow" and opening is not None:
            inputs = cashflow_json.get("input_summary") or {}
            for gap in cashflow_json.get("coverage_limitations") or []:
                if gap.get("currency", cur) != cur or not gap.get("detail"):
                    continue
                limitations.append(str(gap["detail"]))
                if gap.get("kind") in {"open_items_direction_unknown", "open_items_ledger_side_inferred", "open_items_due_date_assumed_30d"}:
                    forecast_request = forecast_request or str(gap["detail"])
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
    # Track blank-amount rows per side for limitation messages
    blank_ar_rows: list[int] = []
    blank_ap_rows: list[int] = []
    ar_readable_subtotal = Decimal("0")
    ap_readable_subtotal = Decimal("0")
    arap_source_files: set[str] = set()
    arap_all_columns: set[str] = set()
    # Track unmapped side values and whether any recognizable AR/AP side appeared.
    unmapped_side_values: dict[str, int] = {}
    any_recognized_side = False
    if ar_ap_rows:
        for row in ar_ap_rows:
            # Collect file and column metadata for limitation messages
            sf = first_supplied(row, "_source_file", "source_file", "file")
            if sf:
                arap_source_files.add(str(sf))
            for k in row:
                if not k.startswith("_"):
                    arap_all_columns.add(str(k)[:64])
            raw_side = str(_mapped_value(row, eff_col_map, "ledger_side", "ledger_side", "side", "type") or "").strip()
            norm_side = " ".join(raw_side.lower().split())
            side = eff_sides.get(norm_side, raw_side.upper())
            if side in {"AR", "RECEIVABLE", "CUSTOMER"}:
                side = "AR"
            elif side in {"AP", "PAYABLE", "VENDOR"}:
                side = "AP"
            else:
                # Unmapped side: record the original value for diagnostics.
                # Only record non-empty raw_side values as "unmapped"; an empty value
                # means the side column was absent or blank, which is a column-mapping
                # issue (not an unrecognised side label).
                if raw_side:
                    unmapped_side_values[raw_side] = unmapped_side_values.get(raw_side, 0) + 1
                incomplete_sides.update(("AR", "AP"))
                continue
            any_recognized_side = True
            seen_sides.add(side)
            raw_amt = _mapped_value(row, eff_col_map, "open_amount", "open_amount", "amount", "balance")
            if raw_amt is None:
                incomplete_sides.add(side)
                row_num = first_supplied(row, "_source_row", "source_row", "row")
                rn = int(row_num) if row_num is not None else 0
                if side == "AR" and len(blank_ar_rows) < 10:
                    blank_ar_rows.append(rn)
                elif side == "AP" and len(blank_ap_rows) < 10:
                    blank_ap_rows.append(rn)
                continue
            require_amount_currency(raw_amt, cur, "Open balance")
            amt = parse_optional_decimal(raw_amt, "amount")
            file = first_supplied(row, "_source_file", "source_file", "file") or "ar_ap"
            line = first_supplied(row, "_source_row", "source_row", "row")
            side_locations.setdefault(side, f"{file}:row {line if line is not None else '?'}")
            raw_days = _mapped_value(row, eff_col_map, "days_overdue", "days_overdue", "past_due_days")
            days_past = parse_optional_decimal(raw_days, "days_overdue")
            if side == "AR":
                ar_total += amt
                ar_readable_subtotal += amt
                ar_age_known = ar_age_known and raw_days is not None
                if days_past > 0:
                    ar_overdue += amt
            else:
                ap_total += amt
                ap_readable_subtotal += amt
                ap_age_known = ap_age_known and raw_days is not None
                if days_past > 0:
                    ap_overdue += amt
    known_sides = seen_sides - incomplete_sides
    has_ar = "AR" in known_sides
    has_ap = "AP" in known_sides
    # Build informative limitation messages for missing sides
    _arap_cols_summary = (
        (", ".join(sorted(arap_all_columns)[:8]) + (" …" if len(arap_all_columns) > 8 else ""))
        if arap_all_columns else "no columns found"
    )
    _arap_files_summary = (", ".join(sorted(arap_source_files)) or "the supplied rows")
    # Unmapped-side summary for limitation messages.
    _unmapped_summary = (
        ", ".join(f"{v!r} ({n} row{'s' if n != 1 else ''})" for v, n in list(unmapped_side_values.items())[:5])
        if unmapped_side_values else ""
    )

    def _side_limitation(side_label: str, blank_rows: list[int], readable_sub: Decimal) -> str:
        """Return the most informative limitation message for a missing AR or AP balance."""
        if blank_rows:
            return (
                f"Open {side_label} balance is unknown: {len(blank_rows)} row(s) have a blank amount "
                f"(rows {blank_rows[:5]}). Readable-row subtotal is {str(readable_sub)} (incomplete). "
                "Fix missing amounts and rerun, or exclude those rows explicitly."
            )
        if unmapped_side_values and not any_recognized_side:
            # Side column was present but no row mapped to AR or AP.
            return (
                f"Open {side_label} balance is unknown. "
                f"Rows were read but their side values could not be mapped to AR or AP: {_unmapped_summary}. "
                "Check the side/type column values and map them with --columns-json."
            )
        if any_recognized_side:
            if unmapped_side_values:
                # Some rows were mapped; some have unrecognised side values.
                return (
                    f"Open {side_label} balance is unknown. "
                    f"No {side_label} rows were found in the file. "
                    f"Note: {sum(unmapped_side_values.values())} row(s) have unrecognised side values "
                    f"({_unmapped_summary}); check whether any of those are {side_label}."
                )
            else:
                # Side column parsed fine — there simply are no payables/receivables rows.
                return (
                    f"Open {side_label} balance is unknown. "
                    f"No {side_label} rows were found in {_arap_files_summary!r}. "
                    "If the file contains both sides, check the ledger_side/side/type column values."
                )
        if ar_ap_rows:
            return (
                f"Open {side_label} balance is unknown. "
                f"File {_arap_files_summary!r} was read with columns: {_arap_cols_summary}. "
                "The expected fields (open_amount/amount/balance and ledger_side/side/type) were not matched. "
                "Use --columns-json to map the correct column names."
            )
        return f"Open {side_label} balance is unknown. Supply complete mapped {side_label.lower()}."

    if not has_ar:
        limitations.append(_side_limitation("receivables", blank_ar_rows, ar_readable_subtotal))
    if not has_ap:
        limitations.append(_side_limitation("payables", blank_ap_rows, ap_readable_subtotal))
    if (has_ar and not ar_age_known) or (has_ap and not ap_age_known):
        limitations.append("Some open items have no ageing value; the affected overdue total is unknown.")

    days_dec = Decimal(str(max(1, int(period_days))))
    dso_days = _q2((ar_total / rev) * days_dec) if has_ar and rev is not None and rev > 0 else None
    dpo_days = _q2((ap_total / cogs) * days_dec) if has_ap and cogs is not None and cogs > 0 else None

    # 4. Record semantic facts with lineage in SQLite if store provided
    # Profit rests on how the signs were read until that reading is confirmed.
    pnl_trust = "unknown" if missing_pnl else "stale" if has_stale else "assumption" if sign_notes else "verified"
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
            metrics_to_record.append((key, str(value) if key == "gross_margin_pct" else fmt_report_amount(value, cur), definition,
                                       "stale" if has_stale else "assumption" if sign_notes else "verified", pnl_loc))
    if cash_bal is not None:
        metrics_to_record.append(("cash_balance", fmt_report_amount(cash_bal, cur), "Closing/current cash balance", cash_trust, cash_source))
    if has_ar:
        metrics_to_record.append(("ar_total", fmt_report_amount(ar_total, cur), "Total open accounts receivable", ar_trust, side_locations["AR"]))
        if ar_age_known:
            metrics_to_record.append(("ar_overdue", fmt_report_amount(ar_overdue, cur), "Overdue accounts receivable (>0 days past due)", ar_trust, side_locations["AR"]))
    if has_ap:
        metrics_to_record.append(("ap_total", fmt_report_amount(ap_total, cur), "Total open accounts payable", ap_trust, side_locations["AP"]))

    prior_facts: dict[str, Decimal] = {}
    latest_prev_period: str | None = None
    forecast_actual: dict[str, str] | None = None
    if store is not None:
        for key, val_s, defn, ts, loc in metrics_to_record:
            store.record_financial_fact(
                company_id=company_id,
                fact_id=("CFO-" + stable_hash([entity, period, cur, key, dimensions])
                         if jurisdiction or registration_id else f"{entity}:{period}:{cur}:{key}"),
                jurisdiction=jurisdiction, registration_id=registration_id,
                entity=entity,
                period=period,
                metric_key=key,
                value_decimal=val_s,
                unit_currency=cur,
                definition=defn,
                trust_status=ts,
                source_locator=loc,
            )
        prior = store.prior_cfo_snapshot(company_id, entity=entity, period=period, currency=cur, **dimensions)
        if actual_date and cash_bal is not None and cash_trust == "verified":
            earlier_forecast = store.prior_cfo_snapshot(company_id, entity=entity, period=period, currency=cur,
                                                        bank_forecast_before=actual_date, **dimensions)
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
                    """SELECT metric_key, value_decimal, period, trust_status FROM financial_facts
                       WHERE company_id=? AND entity=? AND unit_currency=? AND period<? AND jurisdiction=? AND registration_id=?
                       ORDER BY period DESC, recorded_at DESC""",
                    (company_id, entity, cur, period, jurisdiction, registration_id or ""),
                ).fetchall()
                latest_prev_period = rows[0]["period"] if rows else None
                if latest_prev_period:
                    for r in rows:
                        if r["period"] == latest_prev_period and r["trust_status"] in {"verified", "derived"}:
                            prior_facts.setdefault(str(r["metric_key"]), Decimal(str(r["value_decimal"])))

    var_pct_dec = parse_optional_decimal(variance_pct, "variance_pct", default=Decimal("15"))
    min_var_dec = None if min_variance_amount in (None, "") else parse_decimal(min_variance_amount, "min_variance_amount")
    if var_pct_dec < 0 or (min_var_dec is not None and min_var_dec < 0):
        raise FinDataError("Budget variance thresholds must be nonnegative.")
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
    if budget_variance:
        limitations.extend(gap["detail"] for gap in budget_variance["coverage"])
    segment_breakdown = _compute_segment_breakdown(pnl_rows, eff_col_map, eff_coa, rev, cur, cost_signs)
    driver_bridge = _compute_driver_bridge(
        rev=rev,
        gross_profit=gross_profit,
        currency=cur,
        operating_profit=operating_profit,
        prior_facts=prior_facts,
        latest_prev_period=latest_prev_period,
        driver_rules=driver_rules,
    )

    # 5. Build prioritized CFO actions (combining liquidity, collections, margin & forensic decisions)
    actions: list[dict[str, Any]] = []
    floor = buf if buf is not None else Decimal("0")
    current_gap = cash_bal is not None and cash_bal < floor
    unused = sum((Decimal(line["unused_limit"]) for line in credit_lines if line["unused_limit"] is not None), Decimal(0))
    borrowing_room = (f" Apart from cash, {cur} {fmt_report_amount(unused, cur)} of overdraft limit is unused. "
                      "Confirm with the bank that it can be drawn before relying on it.") if unused > 0 else ""
    if cash_bal is not None and current_gap:
        actions.append({
            "priority": 1,
            "title": "Check the opening cash shortfall" if cash_source == "cash_forecast" else "Check the current cash shortfall",
            "impact": fmt_report_amount(floor - cash_bal, cur),
            "confidence": cash_trust,
            "action": f"The balance is below {cur} {fmt_report_amount(floor, cur)}. Confirm available cash and the next payments due."
                      + _overdrawn_note(bank_register[0] if bank_register else None, cur, cash_bal) + borrowing_room,
        })
    if trough_cash is not None and trough_cash < floor and (cash_bal is None or not current_gap or trough_cash < cash_bal):
        first = summ.get("first_below_week")
        timing = f"starting in week {first}" if first else f"at the projected low in week {trough_week or '?'}"
        window = (f" for {summ['first_below_start']} to {summ['first_below_end']}"
                  if summ.get("first_below_start") and summ.get("first_below_end") else "")
        timing_check = (f"Confirm cover{window} before the projected shortfall on {summ['first_below_date']}. "
                        "Exclude receipts that can only clear later." if summ.get("first_below_date")
                        else f"Confirm receipts and payments{window}.")
        actions.append({
            "priority": 1,
            "title": f"Check the projected cash buffer gap {timing}",
            "impact": fmt_report_amount(floor - trough_cash, cur),
            "confidence": "stale" if has_stale else "forecast",
            "action": f"{timing_check} The total gap is largest in week {trough_week or '?'} "
                      f"when projected cash reaches {cur} {fmt_report_amount(trough_cash, cur)}.{borrowing_room}",
        })
    if actions and bank_accounts:
        review_key = cash_review_key(bank_accounts)
        review = next((d for d in open_decisions if d.get("followup_key") == review_key), None)
        if review:
            for action in actions:
                action["decision_id"] = review["decision_id"]
            open_decisions.remove(review)
    for line in credit_lines:
        if line["over_limit"] is not None and Decimal(line["over_limit"]) > 0:
            actions.append({
                "priority": 1,
                "title": f"Check {line['account_id']}, which is above its overdraft limit",
                "impact": line["over_limit"],
                "confidence": cash_trust,
                "action": f"{credit_line_text(line)}. Confirm the current limit with the bank and what it will charge or refuse.",
            })
    if has_ar and ar_age_known and ar_overdue > 0:
        actions.append({
            "priority": 2,
            "title": "Collect overdue customer receivables",
            "impact": fmt_report_amount(ar_overdue, cur),
            "confidence": ar_trust,
            "action": "Check posted receipts and credits before following up on the overdue invoices.",
        })
    if has_ap and ap_age_known and ap_overdue > 0:
        actions.append({
            "priority": 2,
            "title": "Review overdue supplier bills",
            "impact": fmt_report_amount(ap_overdue, cur),
            "confidence": ap_trust,
            "action": "Check payments already made, disputed bills and agreed extensions before scheduling payment.",
        })
    for dec in open_decisions:
        actions.append({
            "priority": 3,
            "decision_id": dec["decision_id"],
            "followup_due": dec.get("followup_due"),
            "followup_owner": dec.get("followup_owner"),
            "title": str(dec.get("title") or "Resolve flagged exception"),
            "impact": fmt_report_amount(Decimal(str(dec["impact_amount"])), dec.get("currency") or cur) if dec.get("impact_amount") else "Control / review",
            "confidence": str(dec.get("confidence_tier") or "derived"),
            "action": str(dec.get("recommended_action") or "Review evidence and confirm disposition."),
        })
    if rev is not None and gross_profit is not None and gross_margin_pct is not None and "gross_margin_pct" in prior_facts:
        delta_gm = gross_margin_pct - prior_facts["gross_margin_pct"]
        if delta_gm < 0 and (margin_trigger is None or -delta_gm >= margin_trigger):
            actions.append({
                "priority": 2,
                "title": f"Investigate gross margin drop ({abs(delta_gm)} percentage points vs prior period)",
                "impact": (fmt_report_amount(abs(Decimal(driver_bridge["gross_margin_rate_effect"])), cur)
                           if driver_bridge and driver_bridge["gross_margin_rate_effect"] is not None else "Review margin"),
                "confidence": pnl_trust,
                "action": "Check whether both periods include the same costs and sales. Compare realized prices, "
                          "sales mix and direct costs before attributing the change.",
                "screening_threshold_pp": str(margin_trigger) if margin_trigger is not None else None,
            })
    if budget_variance:
        adverse = [item for item in budget_variance["outliers"] if item["direction"] == "unfavorable" and item["material_outlier"]]
        for out in adverse:
            var_dec = abs(Decimal(out["variance"]))
            if var_dec:
                actions.append({
                    "priority": 2,
                    "title": f"Address unfavorable budget variance on '{out['account']}' ({_variance_label(out)})",
                    "impact": fmt_report_amount(var_dec, cur),
                    "confidence": budget_variance["trust_status"],
                    "action": f"Actual {fmt_report_amount(Decimal(out['actual']), cur)} vs budget {fmt_report_amount(Decimal(out['budget']), cur)}; inspect underlying vouchers.",
                })

    actions.sort(key=lambda item: int(item["priority"]))

    # 6. Minimum Viable Truth / Next highest-value input
    if current_gap:
        next_input = ("Confirm the next payment dates and amounts." if cash_trust == "verified"
                      else "Confirm the latest bank balance and the next payments due.")
    elif summ.get("opening_request"):
        next_input = summ["opening_request"]
    elif forecast_request:
        next_input = forecast_request
    elif summ.get("first_below_start"):
        next_input = f"Confirm which receipts and payments will clear in the week starting {summ['first_below_start']}."
    elif open_needs:
        next_input = open_needs[0]["smallest_input"]
    elif missing_pnl and pnl_rows:
        next_input = "Confirm the missing P&L amounts for this entity and period."
    elif budget_variance and budget_variance["coverage"]:
        next_input = budget_variance["coverage"][0]["detail"]
    elif has_ar != has_ap:
        next_input = "Supply the open payables." if has_ar else "Supply the open receivables."
    elif not has_ar:
        next_input = "Supply the open receivables and payables needed to finish the working-capital review."
    elif cash_bal is None:
        next_input = "Supply the latest bank balance for this entity."
    elif missing_pnl:
        next_input = "Supply the P&L for this entity and period."
    else:
        next_input = "None required for current decision."

    kpis = {
        **dimensions,
        "entity": entity,
        "period": period,
        "currency": cur,
        "revenue": fmt_report_amount(rev, cur) if rev is not None else None,
        "gross_profit": fmt_report_amount(gross_profit, cur) if gross_profit is not None else None,
        "gross_margin_pct": str(gross_margin_pct) if gross_margin_pct is not None else None,
        "operating_profit": fmt_report_amount(operating_profit, cur) if operating_profit is not None else None,
        "cash_balance": fmt_report_amount(cash_bal, cur) if cash_bal is not None else None,
        "credit_lines": credit_lines,
        "min_cash_buffer": fmt_report_amount(buf, cur) if buf is not None else None,
        "runway_weeks": str(runway_weeks) if runway_weeks is not None else None,
        "ar_total": fmt_report_amount(ar_total, cur) if has_ar else None,
        "ar_overdue": fmt_report_amount(ar_overdue, cur) if has_ar and ar_age_known else None,
        "ap_total": fmt_report_amount(ap_total, cur) if has_ap else None,
        "ap_overdue": fmt_report_amount(ap_overdue, cur) if has_ap and ap_age_known else None,
        "dso_days": str(dso_days) if dso_days is not None else None,
        "dpo_days": str(dpo_days) if dpo_days is not None else None,
        "trust": {"pnl": pnl_trust, "cash": cash_trust, "working_capital": working_capital_trust, "receivables": ar_trust, "payables": ap_trust},
    }

    snapshot_version = None
    if store is not None and (metrics_to_record or forecast_for_snapshot):
        snapshot_payload = {
            **dimensions,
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
            k: fmt_report_amount(Decimal(str(kpis[k])) - prior_facts[k], "" if k == "gross_margin_pct" else cur)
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


def _variance_label(item: dict[str, Any]) -> str:
    return f"{item['variance_pct']}%" if item["variance_pct"] is not None else "zero budget, percentage unavailable"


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
    lines = [f"## Business Health Brief — {entity} ({period})", "", f"Amounts in {cur}.", ""]
    if kpis.get("registration_id"):
        lines.extend([f"Filing registration · {kpis['jurisdiction']} {kpis['registration_id']}", ""])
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
        cash_label = {"verified": "Checked bank balance", "derived": "Forecast opening cash",
                      "stale": "Last recorded cash (stale)"}.get(kpis["trust"]["cash"], "Supplied cash (unverified)")
        lines.append(f"- {cash_label}: **{cur} {fmt_report_amount(Decimal(kpis['cash_balance']), cur)}**{runway_part}")
    for line in kpis["credit_lines"]:
        lines.append(f"- Overdraft, not counted as cash: {credit_line_text(line)}.")
    if kpis["ar_total"] is not None:
        overdue = kpis["ar_overdue"]
        ageing = f"{fmt_report_amount(Decimal(overdue), cur)} overdue" if overdue is not None else "overdue amount unknown"
        lines.append(f"- Open receivables: **{fmt_report_amount(Decimal(kpis['ar_total']), cur)}** (**{ageing}**)")
    if kpis["ap_total"] is not None:
        overdue = kpis["ap_overdue"]
        ageing = f"{fmt_report_amount(Decimal(overdue), cur)} overdue" if overdue is not None else "overdue amount unknown"
        lines.append(f"- Open payables: **{fmt_report_amount(Decimal(kpis['ap_total']), cur)}** (**{ageing}**)")
    if budget_variance and budget_variance.get("outliers"):
        top = budget_variance["outliers"][0]
        lines.append(
            f"- Budget vs Actual top variance: **{top['account']}** is **{top['direction']}** "
            f"({fmt_report_amount(Decimal(top['variance']), cur)}, {_variance_label(top)})"
        )
    if driver_bridge:
        lines.append(
            f"- Period bridge vs {driver_bridge['prior_period']}: revenue {fmt_report_amount(Decimal(driver_bridge['revenue_delta']), cur)}, "
            f"operating profit {fmt_report_amount(Decimal(driver_bridge['operating_profit_delta']), cur)}"
        )
    lines.extend(["", "### Items for CFO review"])
    if actions:
        for idx, act in enumerate(actions, 1):
            lines.append(f"{idx}. **{act['title']}** ({act['impact']}) — {act['action']}")
    elif limitations:
        lines.append("1. The available records leave open questions. Check the next input below before drawing a conclusion.")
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
                    f"(Variance {fmt_report_amount(Decimal(out['variance']), cur)}, {_variance_label(out)}){extra}"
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
            unit = "%" if key == "gross_margin_pct" else cur
            lines.append(f"- `{key}` = `{val_s} {unit}` (`{ts}`) — {defn} [source: `{loc}`]")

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
    for field, value in (("Collections", collect_ar_amount), ("Hiring", new_hire_monthly_cost), ("Deferred bills", defer_ap_amount)):
        require_amount_currency(value, cur, field)
    require_amount_currency(revenue_delta_pct, "", "Revenue change")
    require_amount_currency(cut_opex_pct, "", "Expense reduction")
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
    def round_amount(value: Decimal) -> Decimal:
        return quantize_money(value, cur)

    scen_rev = round_amount(rev * rev_factor) if rev is not None else None
    # Assume proportional variable COGS when revenue moves.
    scen_gp = round_amount(gp * rev_factor) if gp is not None else None
    scen_opex = round_amount(opex * (Decimal("1") - opex_cut_p / Decimal("100")) + hire_cost) if opex is not None else None
    gross_effect = scen_gp - gp if scen_gp is not None and gp is not None else (None if rev_delta_p else Decimal("0"))
    expense_effect = scen_opex - opex if scen_opex is not None and opex is not None else (None if opex_cut_p else round_amount(hire_cost))
    profit_delta = round_amount(gross_effect - expense_effect) if gross_effect is not None and expense_effect is not None else None
    scen_op_profit = round_amount(op_prof + profit_delta) if op_prof is not None and profit_delta is not None else None
    cash_delta = round_amount(ar_in + ap_defer + profit_delta) if profit_delta is not None else None
    scen_cash = round_amount(cash + cash_delta) if cash is not None and cash_delta is not None else None

    def money(value: Decimal | None) -> str | None:
        return fmt_report_amount(value, cur) if value is not None else None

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
    p.add_argument("--margin-drop-pp", help="Optional confirmed margin decline threshold in percentage points.")
    p.add_argument("--min-variance-amount", default=None, help="Smallest budget difference to mark as material. Defaults to 1%% of the largest budget or actual line.")
    p.add_argument("--out", default="", help="Save a .md briefing or a structured JSON result. Standard output remains JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        checked_bank_register = forecast_receipt = None
        out_path = workspace_output_path(args.out) if args.out else None
        if out_path is not None:
            sources = [args.pnl, args.budget, args.ar_ap, args.cashflow_json, args.bank_register]
            for mapping in (args.columns_json, args.coa_map, args.side_map):
                if mapping and not mapping.strip().startswith("{"):
                    sources.append(mapping.strip().removeprefix("@"))
            protect_inputs(out_path, [item for item in sources if item])
        case_store_dir = ""
        case: Path | None = None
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
            if case_scope and (args.entity.strip(), args.currency.strip().upper()) != (
                    case_scope.get("entity_id"), case_scope.get("currency")):
                if args.bank_register or args.cashflow_json:
                    raise FinDataError("Use the original case scope for checked bank and forecast receipts.")
                # A standalone brief cannot inherit another entity's filing registration.
                case_scope = {}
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
            jurisdiction=case_scope.get("jurisdiction", ""), registration_id=case_scope.get("registration_id"),
            margin_drop_pp=args.margin_drop_pp,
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
        if out_path is not None:
            if out_path.suffix.lower() in {".md", ".markdown"}:
                text = res["markdown"]
                if scenario := res.get("simulation"):
                    text += "\n\n## Scenario\n\n" + str(scenario["scenario_name"]) + "\n"
                    for section in ("assumptions", "projected", "deltas"):
                        text += f"\n### {section.title()} ({scenario['currency']}, except percentages)\n\n"
                        for key, value in scenario[section].items():
                            label = key.replace("_pct", " (%)").replace("_", " ").capitalize()
                            text += f"- {label}  {value if value is not None else 'Unknown'}\n"
            else:
                text = json.dumps(res, indent=2, ensure_ascii=False)
            atomic_write_text(out_path, text)
        # A standalone brief can select a different scope from the linked company case.
        # Only attach a case receipt when it describes that case's own period, entity and currency.
        if case is not None and case_scope and (args.entity.strip(), args.period.strip(), args.currency.strip().upper()) == (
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
