"""Tie business-line profitability to independent company totals before publishing margins."""

from collections import defaultdict
from fractions import Fraction
from typing import Any

from checks.bank_balance import parse_bank_amount
from finmath import FinDataError, currency_minor_unit, fmt_report_amount, make_check_result, make_citation, quantize_money
from jurisdictions import independent_record_sources
from state_store import stable_hash

ROLES = ("revenue", "cogs", "opex")


def _field(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def _split_cost(minor_units: int, weights: dict[str, int]) -> dict[str, int]:
    whole = {line: divmod(abs(minor_units) * weight, 10_000) for line, weight in weights.items()}
    remaining = abs(minor_units) - sum(value[0] for value in whole.values())
    priority = sorted(weights, key=lambda line: (-whole[line][1], line))
    extra = set(priority[:remaining])
    sign = -1 if minor_units < 0 else 1
    return {line: sign * (value + (line in extra)) for line, (value, _) in whole.items()}


def check_profitability(
    entries: list[dict[str, Any]], controls: list[dict[str, Any]], allocations: list[dict[str, Any]], *, currency: str,
) -> dict[str, Any]:
    unit = Fraction(currency_minor_unit(currency))
    gaps: list[dict[str, Any]] = []
    lines: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(ROLES, 0))
    pools: dict[str, int] = defaultdict(int)
    totals = dict.fromkeys(ROLES, 0)
    citations: dict[str, list[dict[str, Any]]] = defaultdict(list)
    pool_sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    assignments: list[tuple[str, str, str, str, int]] = []
    for entry in entries:
        counts[_field(entry, "entry_id")] += 1

    def gap(kind: str, detail: str, rows: list[dict[str, Any]]) -> None:
        gaps.append({"kind": kind, "detail": detail, "citations": [make_citation(row) for row in rows[:5]]})

    def amount(row: dict[str, Any]) -> int:
        return int(parse_bank_amount(row.get("amount"), currency) / unit)

    for entry in entries:
        key, role = _field(entry, "entry_id"), _field(entry, "account_role")
        line, pool = _field(entry, "business_line"), _field(entry, "pool_id")
        if not key or counts[key] != 1 or role not in ROLES:
            gap("profitability_entry_unconfirmed", "Confirm a unique entry ID and a mapped P&L role.", [entry])
            continue
        try:
            value = amount(entry)
        except FinDataError:
            gap("profitability_amount_unconfirmed", "Confirm a valid signed amount in the scoped currency.", [entry])
            continue
        totals[role] += value
        assignments.append((key, role, line, pool, value))
        if line and not pool:
            lines[line][role] += value
            citations[line].append(make_citation(entry))
        elif pool and not line and role == "opex":
            pools[pool] += value
            if len(pool_sources[pool]) < 2:
                pool_sources[pool].append(make_citation(entry))
        else:
            gap("profitability_assignment_missing", "Assign this entry to a business line or map shared operating costs to a pool.", [entry])

    actual_controls: dict[str, int] = {}
    for control in controls:
        role = _field(control, "account_role")
        if role in actual_controls or role not in ROLES or not all(independent_record_sources(row, control) for row in entries):
            gap("profitability_control_unconfirmed", "Supply one independent company P&L control per mapped role.", [control])
            continue
        try:
            actual_controls[role] = amount(control)
        except FinDataError:
            gap("profitability_control_amount", "Confirm a valid signed company control amount.", [control])

    if not entries or not lines:
        gap("profitability_detail_missing", "Supply the mapped entries for at least one business line.", [])
    for role in ROLES:
        if role not in actual_controls or totals[role] != actual_controls[role]:
            gap("profitability_control_difference", f"Tie the mapped {role} entries to the independent company total.", controls)

    # Splitting overhead changes line profit, never the company result or direct costs.
    direct_checked = not gaps
    basis = stable_hash([currency, sorted(assignments), actual_controls]) if direct_checked else None
    rules: dict[str, dict[str, int]] = defaultdict(dict)
    rule_citations: dict[tuple[str, str], dict[str, Any]] = {}
    invalid_pools = set()
    for rule in allocations:
        pool, line = _field(rule, "pool_id"), _field(rule, "business_line")
        raw = _field(rule, "share_bps")
        weight = int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 5 else 0
        if (pool not in pools or line not in lines or line in rules[pool] or not 0 < weight <= 10_000
                or _field(rule, "approval_status").lower() != "approved" or not _field(rule, "approval_ref")):
            invalid_pools.add(pool)
            gap("profitability_allocation_unconfirmed", "Confirm the approved allocation, business line, share and approval reference.", [rule])
            continue
        rules[pool][line] = weight
        rule_citations[pool, line] = make_citation(rule, f"Allocation approval {_field(rule, 'approval_ref')}")

    shared: dict[str, int] = defaultdict(int)
    unresolved: set[str] = set()
    allocation_sources: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pool, total in pools.items():
        if pool in invalid_pools or sum(rules[pool].values()) != 10_000:
            unresolved.add(pool)
            gap("profitability_pool_unallocated", f"Supply approved shares totaling 10,000 basis points for {pool}.", [])
            continue
        for line, share in _split_cost(total, rules[pool]).items():
            shared[line] += share
            allocation_sources[line].extend([rule_citations[pool, line], *pool_sources[pool]])

    if basis:
        for limitation in gaps:
            limitation["allocation_basis"] = basis

    def money(minor_units: int) -> str:
        return fmt_report_amount(quantize_money(minor_units * unit, currency), currency)

    segments = []
    for line, values in sorted(lines.items()):
        gross = values["revenue"] - values["cogs"]
        contribution = gross - values["opex"]
        profit = contribution - shared[line]
        margin = Fraction(100 * profit, values["revenue"]) if values["revenue"] > 0 else None
        segments.append({
            "business_line": line, "observed_entries": {role: money(values[role]) for role in ROLES},
            "gross_profit": money(gross) if direct_checked else None,
            "direct_contribution": money(contribution) if direct_checked else None,
            "allocated_shared_cost": None if gaps else money(shared[line]),
            "operating_profit": None if gaps else money(profit),
            "operating_margin_pct": None if gaps or margin is None else f"{quantize_money(margin):.2f}",
            "loss_making": not gaps and profit < 0,
            "citations": [*citations[line][:8], *allocation_sources[line], *[make_citation(row) for row in controls[:3]]],
        })
    company_profit = totals["revenue"] - totals["cogs"] - totals["opex"]
    return make_check_result(
        check_name="profitability", parameters={"currency": currency}, input_summary={"entries": len(entries), "lines": len(lines)},
        findings=[], lookalikes_filtered=[], coverage_limitations=gaps, untrusted_text_warnings=[],
        extra={"profitability": {"status": "evidence_needed" if gaps else "reconciled", "currency": currency,
                                "allocation_basis": basis,
                                "company_operating_profit": money(company_profit) if direct_checked else None,
                                "observed_company_entries": {role: money(value) for role, value in totals.items()},
                                "company_controls": {role: money(value) for role, value in actual_controls.items()},
                                "unallocated_pools": {pool: money(pools[pool]) for pool in sorted(unresolved)},
                                "lines": segments}},
    )
