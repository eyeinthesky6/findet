#!/usr/bin/env python3
"""Draft a next-month budget and compare owner-specified scenarios using a saved close."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, read_json, resolve_case_store_settings
from cfo_brief import simulate_scenario
from finance_options import run_options
from finmath import FinDataError, atomic_write_text, fmt_report_amount, parse_decimal, require_amount_currency, workspace_output_path
from jurisdictions import normalize_review_scope
from state_store import FinDetStateStore, stable_hash

_PLANNING_FACTS = ("revenue", "gross_profit", "operating_profit")
_DRIVERS = ("collect_ar_amount", "cut_opex_pct", "revenue_delta_pct", "new_hire_monthly_cost", "defer_ap_amount")


def _scenario(raw: Any, currency: str, inherited: dict[str, Decimal] | None = None) -> tuple[str, dict[str, Decimal]]:
    if not isinstance(raw, dict) or raw.keys() - {"name", *_DRIVERS, "capital_cash_outlay", "one_off_cost"}:
        raise FinDataError("Use a scenario name and supported planning drivers.")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise FinDataError("Give each scenario a name.")
    drivers = dict(inherited or {})
    for key, value in raw.items():
        if key != "name":
            require_amount_currency(value, "" if key.endswith("_pct") else currency, key)
            drivers[key] = parse_decimal(value, key)
    for key, value in drivers.items():
        if key == "revenue_delta_pct" and value < -100:
            raise FinDataError("Revenue change cannot go below minus 100%.")
        if key != "revenue_delta_pct" and value < 0:
            raise FinDataError(f"Use a nonnegative value for {key}.")
        if key == "cut_opex_pct" and value > 100:
            raise FinDataError("Expense reduction cannot exceed 100%.")
    return name.strip(), drivers


def _project(kpis: dict[str, Any], name: str, drivers: dict[str, Decimal]) -> dict[str, Any]:
    result = simulate_scenario(baseline={"kpis": kpis}, scenario_name=name,
                               **{key: value for key, value in drivers.items() if key in _DRIVERS})
    capital = drivers.get("capital_cash_outlay", Decimal("0"))
    projected = result["projected"]
    one_off = drivers.get("one_off_cost", Decimal("0"))
    result["assumptions"].update(capital_cash_outlay=str(capital), one_off_cost=str(one_off))
    # A one-off cost lowers profit and cash. A capital outlay lowers cash only.
    for section, key, amount in (
        (projected, "cash_balance", capital + one_off), (result["deltas"], "cash_balance_delta", capital + one_off),
        (projected, "operating_profit", one_off), (result["deltas"], "operating_profit_delta", one_off),
    ):
        if amount and section.get(key) is not None:
            section[key] = fmt_report_amount(Decimal(section[key]) - amount, kpis["currency"])
    if all(projected.get(key) is not None for key in _PLANNING_FACTS):
        profit = Decimal(projected["gross_profit"])
        projected["direct_costs"] = fmt_report_amount(Decimal(projected["revenue"]) - profit, kpis["currency"])
        projected["operating_expenses"] = fmt_report_amount(profit - Decimal(projected["operating_profit"]), kpis["currency"])
    return result


def draft_finance_plan(
    store: FinDetStateStore, company: str, scope: dict[str, str], assumptions: dict[str, Any],
    *, expected_snapshot: str | None = None,
) -> dict[str, Any]:
    """Use only the immediately preceding comparable monthly snapshot for the plan."""
    if assumptions.keys() - {"base", "alternatives"}:
        raise FinDataError("Use base and alternatives for budget assumptions.")
    base_name, base = _scenario(assumptions.get("base", {"name": "Carry forward the last month"}), scope["currency"])
    alternatives = assumptions.get("alternatives", [])
    if not isinstance(alternatives, list):
        raise FinDataError("Provide a list of alternative scenarios.")
    scenarios = [_scenario(item, scope["currency"], base) for item in alternatives]
    if len({base_name, *(name for name, _ in scenarios)}) != len(scenarios) + 1:
        raise FinDataError("Give the base and alternatives distinct names.")

    start = date.fromisoformat(f"{scope['period']}-01")
    previous_month = (start - timedelta(days=1)).isoformat()[:7]
    prior = store.prior_cfo_snapshot(company, entity=scope["entity_id"], period=scope["period"], currency=scope["currency"],
                                     jurisdiction=scope["jurisdiction"], registration_id=scope.get("registration_id"))
    result: dict[str, Any] = {"scope": scope, "company_id": company, "status": "waiting_for_evidence", "source_snapshot": None}
    if not prior or prior["period"] != previous_month or not 28 <= prior["payload"].get("period_days", 0) <= 31:
        result["next_evidence"] = f"Build the scoped monthly CFO brief for {previous_month}."
        return result
    if expected_snapshot is not None and prior["version_id"] != expected_snapshot:
        result["next_evidence"] = f"The CFO snapshot changed. Refresh the close for {previous_month} before drafting its outlook."
        return result
    result["source_snapshot"] = {"period": prior["period"], "version_id": prior["version_id"]}
    baseline = {"currency": scope["currency"]}
    for name, value, _, trust, _ in prior["payload"]["facts"]:
        if name == "cash_balance":
            if trust == "verified":
                baseline[name] = value
        elif name in {*_PLANNING_FACTS, "ar_total", "ap_total"} and trust in {"verified", "derived"}:
            baseline[name] = value
    if any(key not in baseline for key in _PLANNING_FACTS):
        result["next_evidence"] = f"Confirm scoped revenue, gross profit and operating profit for {previous_month}."
        return result
    for _, drivers in [(base_name, base), *scenarios]:
        for driver, fact in (("collect_ar_amount", "ar_total"), ("defer_ap_amount", "ap_total")):
            if drivers.get(driver, Decimal("0")) > 0 and (
                fact not in baseline or drivers[driver] > Decimal(baseline[fact])
            ):
                raise FinDataError(f"Support {driver} with an available, scoped working-capital balance in the prior close.")
    result.update({"status": "draft", "budget": _project(baseline, base_name, base),
                   "scenarios": [_project(baseline, name, drivers) for name, drivers in scenarios],
                   "assumptions": ["Prior month is the baseline. Direct costs change in proportion to revenue.",
                                   "Cash figures estimate the effect of the scenario on the baseline balance. Use a dated cash forecast for funding decisions.",
                                   "Capital outlay affects cash. Depreciation and financing are outside this scenario."]})
    return result


def _render(result: dict[str, Any]) -> str:
    lines = [f"# Draft finance plan for {result['scope']['period']}", ""]
    if result["status"] != "draft":
        return "\n".join([*lines, result["next_evidence"], ""])
    lines.extend((f"Baseline month {result['source_snapshot']['period']}.", "",
                  "| Scenario | Revenue | Direct costs | Operating expenses | Operating profit | Illustrative cash |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"))
    for item in [result["budget"], *result["scenarios"]]:
        name = " ".join(item["scenario_name"].split()).replace("|", "/")
        values = [item["projected"].get(key) for key in ("revenue", "direct_costs", "operating_expenses", "operating_profit", "cash_balance")]
        amounts = " | ".join(f"{item['currency']} {value}" if value is not None else "Unknown" for value in values)
        lines.append(f"| {name} | {amounts} |")
    lines.extend(("", *(f"- {note}" for note in result["assumptions"]), "", "[Assumptions and snapshot link](plan.json)"))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", required=True, type=Path, help="Scoped case for the planned month.")
    parser.add_argument("--assumptions", type=Path, help="Local JSON assumptions inside an authorized case source root.")
    parser.add_argument("--next-month", action="store_true", help="Draft an outlook for the month after the case close.")
    parser.add_argument("--source-snapshot-version", help=argparse.SUPPRESS)
    parser.add_argument("--options-evidence", help="Registered case ID of the dated decision options sheet.")
    parser.add_argument("--action", help="Proposed next step for the owner, separate from the forecast.")
    parser.add_argument("--owner", help="Role responsible for the proposed follow-up.")
    parser.add_argument("--challenge", help="Assumption or competing explanation to test.")
    parser.add_argument("--verify", help="How to check the outcome.")
    parser.add_argument("--supporting-evidence", action="append", default=[], help="Additional registered source ID.")
    args = parser.parse_args(argv)
    try:
        case = workspace_output_path(args.case_dir)
        review = {key: getattr(args, key).strip() for key in ("action", "owner", "challenge", "verify") if getattr(args, key)}
        if review and (not args.options_evidence or any(not v or len(v) > 600 or not v.isprintable() for v in review.values())):
            raise FinDataError("Use short review details with a dated options comparison.")
        if args.options_evidence:
            if args.assumptions or args.next_month or args.source_snapshot_version:
                raise FinDataError("Compare dated options separately from a monthly budget draft.")
            print(json.dumps(run_options(case, args.options_evidence, args.supporting_evidence, review=review), ensure_ascii=False))
            return 0
        if args.supporting_evidence:
            raise FinDataError("Include the options sheet for these supporting records.")
        manifest = read_json(case / "evidence-manifest.json")
        meta = manifest["case_meta"]
        scope = normalize_review_scope(meta.get("review_scope"))
        store_dir, company = resolve_case_store_settings(manifest)
        if scope["jurisdiction"] != "IN" or not store_dir or scope["period"] != meta.get("period"):
            raise FinDataError("Use an Indian monthly case with a confirmed review scope and the shared company store.")
        source = None
        assumptions: dict[str, Any] = {}
        if args.assumptions:
            source = (case / args.assumptions).expanduser().resolve()
            roots = [Path(path).resolve() for path in manifest.get("authorized_roots", [])] + [workspace_output_path("working", case)]
            if not any(source.is_relative_to(path) for path in roots):
                raise FinDataError("Use an assumptions file inside the case working directory or authorized roots.")
            assumptions = read_json(source)
            if not isinstance(assumptions, dict):
                raise FinDataError("Budget assumptions must be a JSON object.")
        if args.next_month:
            if len(scope["period"]) != 7:
                raise FinDataError("Use a calendar-month close to draft the next month's outlook.")
            next_month = (date.fromisoformat(scope["period"] + "-01") + timedelta(days=32)).isoformat()[:7]
            scope = {**scope, "period": next_month}
        result = draft_finance_plan(FinDetStateStore(store_dir), company, scope, assumptions,
                                    expected_snapshot=args.source_snapshot_version)
        directory = workspace_output_path(f"working/finance-plans/{stable_hash(result)}", case)
        check_safe_private_dir(directory, allow_non_private=bool(meta.get("allow_non_private_dir")))
        atomic_write_text(directory / "plan.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        atomic_write_text(directory / "plan.md", _render(result))
        append_journal_entry(case, {"action": "analysis", "tool": "finance_plan.py", "inputs": [str(source)] if source else [],
                                    "summary": "Prepared the draft finance plan and its assumptions.",
                                    "outputs": {"out_file": str(directory / "plan.json"),
                                                "markdown": str(directory / "plan.md")}})
        print(json.dumps({**result, "file": str(directory / "plan.json"), "markdown": str(directory / "plan.md")}, ensure_ascii=False))
    except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
