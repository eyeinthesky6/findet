"""Deterministic multi-month what-if scenarios from an explicit baseline.

Designing on the gaps needs quantified options, not prose arithmetic:
finance_plan.py drafts a single next month from a scoped CFO snapshot
(India monthly cases). This tool complements it for any jurisdiction and
horizon: the caller supplies a validated baseline (amounts taken from
checked case facts, in one currency) plus named scenarios, and gets
per-month revenue/direct-cost/operating-expense/profit/cash projections
with deltas vs baseline and every assumption stated.

Model (per month, deliberately simple and stated):
  revenue   = baseline revenue * (1 + revenue_delta_pct/100)
  direct    = baseline direct costs scaled by revenue ratio
              (direct costs change in proportion to revenue)
  opex      = baseline opex * (1 - cut_opex_pct/100) + new-hire cost
  profit    = revenue - direct - opex - one-off cost (month 1 only)
  cash(m)   = cash(m-1) + revenue - direct - opex - one-off(m1)
              - capital outlay (m1) + collect_ar (m1) - defer_ap catch-up (m2)
Depreciation, financing and tax are outside this model (state so in outputs).
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_manager import append_journal_entry  # noqa: E402
from finmath import FinDataError, atomic_write_text, parse_decimal, quantize_money, read_text_auto  # noqa: E402

_DRIVERS = (
    "revenue_delta_pct", "cut_opex_pct", "new_hire_monthly_cost",
    "collect_ar_amount", "defer_ap_amount", "capital_cash_outlay", "one_off_cost",
)
_BASELINE_FIELDS = ("opening_cash", "monthly_revenue", "monthly_direct_costs", "monthly_operating_expenses")
_SUPPORTED_BASELINE_KEYS = frozenset(("currency", *_BASELINE_FIELDS))


def _dec(value: Any, field: str) -> Decimal:
    """Parse exact Decimal; refuse booleans, NaN, Infinity and malformed grouping."""
    try:
        return parse_decimal(value, field_name=field)
    except TypeError as exc:
        raise FinDataError(str(exc)) from exc


def _money(value: Decimal) -> str:
    return str(quantize_money(value))


def _similar_to_supported(key: str) -> str | None:
    """Return the most similar supported baseline key if it looks like a typo."""
    best: tuple[float, str] = (0.0, "")
    for supported in _SUPPORTED_BASELINE_KEYS:
        ratio = SequenceMatcher(None, key.lower(), supported.lower()).ratio()
        if ratio > best[0]:
            best = (ratio, supported)
    return best[1] if best[0] >= 0.75 else None


def project(
    baseline: dict[str, Any], months: int, drivers: dict[str, Decimal]
) -> tuple[list[dict[str, str]], list[Decimal], list[Decimal]]:
    """Return (rows, exact_profits, exact_cash_ends).

    Callers must sum exact_profits and read exact_cash_ends for cumulative
    statistics; do not sum from the rounded string fields in rows.
    """
    revenue0 = _dec(baseline["monthly_revenue"], "monthly_revenue")
    if revenue0 < Decimal("0"):
        raise FinDataError(
            "monthly_revenue in baseline must be zero or positive; "
            "negative revenue is not a valid baseline."
        )
    direct0 = _dec(baseline["monthly_direct_costs"], "monthly_direct_costs")
    opex0 = _dec(baseline["monthly_operating_expenses"], "monthly_operating_expenses")
    cash = _dec(baseline["opening_cash"], "opening_cash")
    revenue = revenue0 * (Decimal("1") + drivers.get("revenue_delta_pct", Decimal("0")) / Decimal("100"))
    # When baseline revenue is zero (pre-revenue startup), proportional direct-cost
    # scaling is undefined.  Direct costs are held at the baseline value unchanged.
    # This assumption is surfaced in run_scenarios() output.
    direct = direct0 if revenue0 == Decimal("0") else direct0 * (revenue / revenue0)
    opex = opex0 * (Decimal("1") - drivers.get("cut_opex_pct", Decimal("0")) / Decimal("100"))
    opex += drivers.get("new_hire_monthly_cost", Decimal("0"))
    rows: list[dict[str, str]] = []
    exact_profits: list[Decimal] = []
    exact_cash_ends: list[Decimal] = []
    for m in range(1, months + 1):
        one_off = drivers.get("one_off_cost", Decimal("0")) if m == 1 else Decimal("0")
        capex = drivers.get("capital_cash_outlay", Decimal("0")) if m == 1 else Decimal("0")
        collect = drivers.get("collect_ar_amount", Decimal("0")) if m == 1 else Decimal("0")
        defer_catchup = drivers.get("defer_ap_amount", Decimal("0")) if m == 2 else Decimal("0")
        defer_relief = drivers.get("defer_ap_amount", Decimal("0")) if m == 1 else Decimal("0")
        profit = revenue - direct - opex - one_off
        cash = cash + profit + collect + defer_relief - defer_catchup - capex
        exact_profits.append(profit)
        exact_cash_ends.append(cash)
        rows.append({
            "month": str(m), "revenue": _money(revenue), "direct_costs": _money(direct),
            "operating_expenses": _money(opex), "profit": _money(profit), "cash_end": _money(cash),
        })
    return rows, exact_profits, exact_cash_ends


def run_scenarios(baseline: dict[str, Any], scenarios: list[dict[str, Any]], months: int) -> dict[str, Any]:
    if not isinstance(baseline, dict):
        raise FinDataError("Baseline must be a JSON object (mapping), not a list or other type.")
    currency = str(baseline.get("currency") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise FinDataError("Baseline must include a three-letter currency code (for example INR).")
    for field in _BASELINE_FIELDS:
        if field not in baseline:
            raise FinDataError(f"Baseline is missing required field '{field}'.")
        _dec(baseline[field], field)
    # Refuse unknown keys that look like typos of supported ones, to catch misspelled fields.
    for key in sorted(set(baseline) - _SUPPORTED_BASELINE_KEYS):
        match = _similar_to_supported(key)
        if match:
            raise FinDataError(
                f"Unknown baseline key {key!r} looks like a typo of {match!r}. "
                f"Supported keys: {', '.join(sorted(_SUPPORTED_BASELINE_KEYS))}."
            )
    if not 1 <= months <= 36:
        raise FinDataError("months must be between 1 and 36.")
    names: set[str] = set()
    parsed: list[tuple[str, dict[str, Decimal]]] = []
    for raw in scenarios:
        if not isinstance(raw, dict) or raw.keys() - {"name", *_DRIVERS}:
            raise FinDataError("Each scenario needs a name and supported drivers only.")
        name = str(raw.get("name") or "").strip()
        if not name or name in names:
            raise FinDataError("Give each scenario a distinct name.")
        names.add(name)
        drivers: dict[str, Decimal] = {}
        for key, value in raw.items():
            if key == "name":
                continue
            dec = _dec(value, key)
            if key == "revenue_delta_pct" and dec < Decimal("-100"):
                raise FinDataError("revenue_delta_pct must be greater than -100.")
            if key == "cut_opex_pct" and dec > Decimal("100"):
                raise FinDataError("cut_opex_pct must not exceed 100.")
            if key != "revenue_delta_pct" and dec < 0:
                raise FinDataError(f"{key} must be nonnegative.")
            drivers[key] = dec
        # defer_ap_amount requires at least 2 months: month 1 gives relief, month 2 is the
        # catch-up. With only 1 month the repayment never shows, making the deferral look
        # like a permanent gain rather than a timing shift.
        if months == 1 and drivers.get("defer_ap_amount", Decimal("0")) > Decimal("0"):
            raise FinDataError(
                f"Scenario '{name}': defer_ap_amount requires at least 2 months — the amount "
                f"is relieved in month 1 and repaid in month 2; with only 1 month the "
                f"repayment never appears, making a deferral look like a permanent gain. "
                f"Use months >= 2 when deferring AP."
            )
        parsed.append((name, drivers))

    base_rows, base_exact_profits, base_exact_cash_ends = project(baseline, months, {})
    # Sum from unrounded values, not from rounded strings.
    base_profit = sum(base_exact_profits, Decimal("0"))
    base_cash_end = base_exact_cash_ends[-1]
    base_profit_total = base_profit

    scenario_results = []
    for name, drivers in parsed:
        rows, exact_profits, exact_cash_ends = project(baseline, months, drivers)
        profit_total = sum(exact_profits, Decimal("0"))
        # Lowest cash month and first month cash goes negative (owner decisions).
        min_cash_val = min(exact_cash_ends)
        lowest_cash_month = exact_cash_ends.index(min_cash_val) + 1
        first_neg_month = next(
            (m + 1 for m, c in enumerate(exact_cash_ends) if c < Decimal("0")), None
        )
        scenario_results.append({
            "name": name, "drivers": {k: str(v) for k, v in drivers.items()},
            "months": rows,
            "deltas": {
                "profit_total": _money(profit_total - base_profit),
                "cash_end_final": _money(exact_cash_ends[-1] - base_cash_end),
            },
            "lowest_cash_month": str(lowest_cash_month),
            "first_negative_cash_month": str(first_neg_month) if first_neg_month is not None else None,
        })
    # Build assumption list; add zero-revenue note when applicable.
    revenue0_check = _dec(baseline["monthly_revenue"], "monthly_revenue")
    assumptions = [
        "Direct costs change in proportion to revenue; opex is flat except cut_opex_pct and new hires.",
        "collect_ar_amount is received in month 1; defer_ap_amount is deferred from month 1 to month 2.",
        "Capital outlay hits cash (not profit) in month 1; depreciation, financing and tax are outside this model.",
        "Baseline figures must come from validated case facts; this tool does not verify them.",
    ]
    if revenue0_check == Decimal("0"):
        assumptions.insert(0,
            "Pre-revenue baseline (monthly_revenue = 0): direct costs cannot be scaled "
            "proportionally to revenue, so they are held at the baseline direct-cost value "
            "unchanged across all scenarios. Verify this matches the business model; "
            "if direct costs are volume-driven, supply a positive revenue baseline instead.")
    return {
        "currency": currency, "months": months,
        "baseline": base_rows,
        "baseline_profit_total": _money(base_profit_total),
        "scenarios": scenario_results,
        "assumptions": assumptions,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--baseline", required=True, help="Baseline JSON: currency, opening_cash, monthly_revenue, monthly_direct_costs, monthly_operating_expenses")
    p.add_argument("--scenarios", required=True, help="JSON list of {name, drivers...} scenarios")
    p.add_argument("--months", type=int, default=3)
    p.add_argument("--out", default="")
    p.add_argument("--case-dir", default="")
    args = p.parse_args(argv)
    try:
        baseline = json.loads(read_text_auto(args.baseline)[0])
        scenarios = json.loads(read_text_auto(args.scenarios)[0])
        if not isinstance(scenarios, list):
            raise FinDataError("Scenarios file must contain a JSON list.")
        result = run_scenarios(baseline, scenarios, args.months)
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out_path, payload)
        result["out_file"] = str(out_path)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.case_dir:
        append_journal_entry(
            Path(args.case_dir).expanduser(),
            {"action": "analyze", "tool": "scenario_plan.py",
             "inputs": {"input_paths": [str(args.baseline), str(args.scenarios)]},
             "outputs": {"out_file": args.out or "stdout", "months": args.months,
                         "scenarios": [s["name"] for s in result["scenarios"]]},
             "summary": f"Projected baseline vs {len(result['scenarios'])} scenario(s) over {args.months} month(s) in {result['currency']}."},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
