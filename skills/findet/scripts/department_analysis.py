"""Agent-mapped comparisons and decision workpapers. No guessing, posting or filing."""
from __future__ import annotations

import argparse
import csv
import io
import json
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from finmath import (FinDataError, configured_workspace, parse_date, parse_decimal, quantize_money, read_text_auto,
                     sha256_file, validate_unique_headers, workspace_output_path)
from security_guard import validate_safe_input_file

Row = dict[str, Any]


def require(condition: Any, message: str) -> None:
    if not condition:
        raise FinDataError(message)


def number(value: Any) -> Decimal:
    amount = parse_decimal(value)
    require(amount.as_tuple().exponent in range(-6, 19) and abs(amount) < 10**18,
            "Use fewer than 19 whole digits and at most six fractional places.")
    return amount


def exact_keys(row: Row, required: str, optional: str = "") -> None:
    wanted = set(required.split())
    require(isinstance(row, dict) and wanted <= row.keys() and not row.keys() - wanted - set(optional.split()),
            f"Required fields are {required}. Optional fields are {optional or 'none'}.")


def source(root: Path, name: str) -> Path:
    require(isinstance(name, str) and name and ":" not in name and not Path(name).is_absolute(), "Use a relative record name.")
    path = root / name
    require(path.resolve() == path and path.is_relative_to(root) and ".." not in Path(name).parts, "Use an original inside the records folder.")
    return validate_safe_input_file(path, allow_nul=False, error_cls=FinDataError)


def read_side(root: Path, spec: Row) -> tuple[Row, dict[str, Decimal]]:
    exact_keys(spec, "file key value", "alternate expected_rows expected_total")
    path = source(root, spec["file"])
    require(path.suffix.lower() == ".csv", "Use an inspected CSV export with one header row.")
    digest = sha256_file(path)
    text = read_text_auto(path)[0]
    require(sha256_file(path) == digest, "The input changed while reading it.")
    stream = csv.reader(io.StringIO(text, newline=""), strict=True)
    headers = next(stream, [])
    validate_unique_headers(headers, path.name)
    measure = spec["value"]
    if isinstance(measure, dict):
        exact_keys(measure, "plus minus")
        plus, minus = measure["plus"], measure["minus"]
        require(isinstance(plus, list) and plus and isinstance(minus, list), "Map positive and negative columns explicitly.")
    else:
        plus, minus = [measure], []
    cols = [spec["key"], *plus, *minus]
    if "alternate" in spec:
        cols.append(spec["alternate"])
    require(all(isinstance(c, str) and c and c in headers for c in cols) and len(set(cols)) == len(cols),
            f"Map distinct existing columns in {path.name}. Available columns are {headers}.")
    keys: dict[str, Decimal] = {}
    lines: dict[str, list[int]] = {}
    alt: dict[str, Decimal] = {}
    rejects: list[Row] = []
    count = 0
    while True:
        line = stream.line_num + 1
        try:
            cells = next(stream)
        except StopIteration:
            break
        except csv.Error as exc:
            raise FinDataError(f"{path.name} line {line} is unreadable. Coverage after it is unknown.") from exc
        count += 1
        try:
            require(len(cells) == len(headers), "Wrong column count.")
            row = dict(zip(headers, cells, strict=True))
            key = row[cols[0]].strip()
            require(key, "Missing key.")
            value = sum((number(row[name]) for name in plus), Decimal(0)) - sum((number(row[name]) for name in minus), Decimal(0))
            if "alternate" in spec:
                other = number(row[spec["alternate"]])
                if value != other:
                    alt[key] = other
        except (TypeError, ValueError) as exc:
            rejects.append({"line": line, "reason": str(exc)})
            continue
        lines.setdefault(key, []).append(line)
        keys[key] = value
    holds = []
    if rejects or not keys:
        holds.append("Incomplete population")
    duplicates = {k: v for k, v in lines.items() if len(v) > 1}
    if duplicates:
        holds.append("Repeated keys need a confirmed allocation or aggregation")
    if "expected_rows" in spec and (type(spec["expected_rows"]) is not int or spec["expected_rows"] != count):
        holds.append("Row count differs from the control")
    if "expected_total" in spec and sum(keys.values()) != number(spec["expected_total"]):
        holds.append("Total differs from the control")
    return {"mapping": spec, "sha256": digest, "rows": count, "unread": rejects, "duplicates": duplicates,
            "lines": lines, "alternate_values": alt, "holds": holds}, keys


def differences(left: dict[str, Decimal], right: dict[str, Decimal], engine: str, paths: list[Path]) -> dict[str, Decimal]:
    """Only validated scalar arrays enter the sealed engine. Column names and SQL never come from the plan."""
    if engine == "python":
        return {k: left[k] - right[k] for k in sorted(left.keys() & right.keys()) if left[k] != right[k]}
    import duckdb
    from extract_optional import _bounded_connection, _seal_duckdb_sandbox

    with _bounded_connection(duckdb, paths, "", None) as (con, _):
        _seal_duckdb_sandbox(con)
        sql = """
            WITH a AS (SELECT unnest(?::VARCHAR[]) AS k, unnest(?::DECIMAL(30,6)[]) AS v),
                 b AS (SELECT unnest(?::VARCHAR[]) AS k, unnest(?::DECIMAL(30,6)[]) AS v)
            SELECT k, a.v - b.v FROM a JOIN b USING (k) WHERE a.v <> b.v ORDER BY k
        """
        rows = con.execute(sql, [list(left), [str(v) for v in left.values()],
                                 list(right), [str(v) for v in right.values()]]).fetchall()
    return {k: v.normalize() for k, v in rows}


def compare(plan: Row, root: Path, engine: str) -> Row:
    exact_keys(plan, "scope left right", "witnesses")
    a, left = read_side(root, plan["left"])
    b, right = read_side(root, plan["right"])
    holds = [*a["holds"], *b["holds"]]
    same_input = a["sha256"] == b["sha256"]
    if same_input:
        def columns(spec: Row) -> set[str]:
            field = spec["value"]
            return set(field["plus"] + field["minus"]) if isinstance(field, dict) else {field}
        if columns(plan["left"]) & columns(plan["right"]):
            holds.append("The same source measure cannot independently corroborate itself")
    witnesses = plan.get("witnesses", [])
    require(isinstance(witnesses, list), "Use a list of witnesses.")
    checked: set[str] = set()
    for witness in witnesses:
        exact_keys(witness, "key left right basis")
        key = witness["key"]
        require(isinstance(witness["basis"], str) and witness["basis"].strip(), "Cite a checked document or control for each witness.")
        require(isinstance(key, str) and key.strip(), "Supply a nonempty witness key.")
        if left.get(key) != number(witness["left"]) or right.get(key) != number(witness["right"]):
            holds.append(f"Map contradicts witness for {key}")
        else:
            checked.add(key)
    if not checked:
        holds.append("Test the selected columns against an independently inspected example")
    for side in (a, b):
        if side["alternate_values"] and not checked.intersection(side["alternate_values"]):
            holds.append("Inspect a row where competing measures differ")
    result = {"left": a, "right": b, "holds": holds, "witnesses": witnesses,
              "status": "incomplete" if holds else "compared", "engine": "none",
              "evidence": "same-source arithmetic only" if same_input else "separate files, confirm independence"}
    if a["holds"] or b["holds"]:
        return result
    diff = differences(left, right, engine, [root / x["mapping"]["file"] for x in (a, b)])
    result.update(engine=engine, left_only=sorted(left.keys() - right.keys()), right_only=sorted(right.keys() - left.keys()),
                  differences={k: format(v, "f") for k, v in diff.items()},
                  left_total=sum(left.values()), right_total=sum(right.values()),
                  scope_limit="Only these mapped rows. Review meaning, unmatched keys and coverage before drawing conclusions.")
    return result

def series(plan: Row, fields: str) -> list[Row]:
    rows = plan["rows"]
    require(isinstance(rows, list) and rows, "Provide a nonempty list of evidence rows.")
    for row in rows:
        exact_keys(row, fields + " basis")
        require(isinstance(row["basis"], str) and row["basis"].strip(), "Cite the source row or assumption.")
    return list(rows)


def ladder(plan: Row) -> Row:
    exact_keys(plan, "scope opening restricted rows")
    cash, locked = number(plan["opening"]), number(plan["restricted"])
    require(locked >= 0, "Restricted cash must be nonnegative.")
    available = cash - locked
    low = available
    first = "opening" if available < 0 else None
    running = []
    movements: dict[str, Decimal] = {}
    skipped = []
    seen = set()
    for row in series(plan, "date id kind amount"):
        key = row["id"]
        require(key and key not in seen, "Use each movement ID once.")
        seen.add(key)
        day = parse_date(row["date"]).isoformat()
        amount = number(row["amount"])
        kind = row["kind"]
        require(kind in {"obligation", "settled", "promise", "reversal"} and amount >= 0, "Use a supported kind and a nonnegative amount.")
        if kind == "promise":
            skipped.append(key)
            continue
        movements[day] = movements.get(day, Decimal(0)) + (amount if kind == "settled" else -amount)
    for day, net in sorted(movements.items()):
        available += net
        running.append({"date": day, "net": net, "available": available})
        low = min(low, available)
        if first is None and available < 0:
            first = day
    return {"days": running, "excluded_promises": skipped, "first_shortfall": first, "funding_gap": max(-low, Decimal(0)),
            "closing_available": available, "basis": "End of day, from opening available funds. Check intraday sequence separately."}


def bridge(plan: Row) -> Row:
    exact_keys(plan, "scope rows prior_total current_total", "comparable_unit")
    changes = []
    common_old = common_new = common_margin = common_volume = Decimal(0)
    old = new = Decimal(0)
    seen = set()
    for row in series(plan, "line old_units old_price old_cost units price cost"):
        require(row["line"] and row["line"] not in seen, "Use one row per business line.")
        seen.add(row["line"])
        q, p, c, units, price, cost = (number(row[f]) for f in ["old_units", "old_price", "old_cost", "units", "price", "cost"])
        require(min(q, units) >= 0, "Separate returns before comparing delivered units.")
        prior, current = q * (p - c), units * (price - cost)
        old += prior
        new += current
        effects = {"new_or_lost": current - prior} if not units or not q else {
            "volume_at_old_margin": (units - q) * (p - c), "price": units * (price - p), "unit_cost": units * (c - cost)}
        require(sum(effects.values()) == current - prior, "Contribution bridge failed to reconcile.")
        if q and units:
            common_old += q
            common_new += units
            common_margin += prior
            common_volume += effects["volume_at_old_margin"]
        changes.append({"line": row["line"], "basis": row["basis"], "prior": prior, "current": current, **effects})
    gaps = {"prior": number(plan["prior_total"]) - old, "current": number(plan["current_total"]) - new}
    result: Row = {"lines": changes, "delta": new - old, "unexplained": gaps, "status": "hold" if any(gaps.values()) else "tied"}
    if plan.get("comparable_unit") and common_old and not any(gaps.values()):
        volume = (common_new - common_old) * common_margin / common_old
        result["continuing_lines"] = {"volume": volume, "mix": common_volume - volume,
                                      "unit": plan["comparable_unit"], "combined": common_volume}
    return result


def pilot(plan: Row) -> Row:
    exact_keys(plan, "scope price variable_cost fixed_cost demand capacity basis")
    price, cost, fixed, demand, capacity = (number(plan[f]) for f in ["price", "variable_cost", "fixed_cost", "demand", "capacity"])
    require(plan["basis"] and min(cost, fixed, demand, capacity) >= 0 and demand == int(demand) and capacity == int(capacity),
            "Give the basis, nonnegative costs and whole available units.")
    margin = price - cost
    units = min(capacity, demand)
    threshold = int(fixed // margin + bool(fixed % margin)) if margin > 0 else None
    return {"contribution_per_unit": margin, "break_even_units": threshold, "possible_units": units,
            "incremental_result": units * margin - fixed,
            "price_floor": cost + fixed / units if units else None,
            "covers_fixed_cost": threshold is not None and units >= threshold,
            "limit": "Incremental economics only. Check collection timing, capacity evidence and downside funding separately."}


def approvals(plan: Row) -> Row:
    exact_keys(plan, "scope threshold rule rows")
    threshold = number(plan["threshold"])
    require(threshold >= 0 and plan["rule"], "State the effective cumulative authority rule.")
    groups: dict[str, Row] = {}
    seen = set()
    for row in series(plan, "group id amount approved_for_group"):
        require(row["id"] and row["id"] not in seen, "Use each request ID once.")
        seen.add(row["id"])
        amount = number(row["amount"])
        require(amount >= 0 and type(row["approved_for_group"]) is bool and row["group"], "Confirm the group, authority evidence and positive exposure.")
        item = groups.setdefault(row["group"], {"amount": Decimal(0), "requests": [], "covered": True})
        item["requests"].append(row["id"])
        item["amount"] += amount
        item["covered"] &= row["approved_for_group"]
    return {"groups": groups, "verify_authority": [k for k, v in groups.items() if v["amount"] > threshold and not v["covered"]],
            "limit": "A grouped exception needs review. It cannot establish intent or authorize payment."}


def loan(plan: Row) -> Row:
    """Level end-of-month payments. Contract inputs and rounding remain visible."""
    exact_keys(plan, "scope opening monthly_rate_pct months basis")
    opening, rate = number(plan["opening"]), number(plan["monthly_rate_pct"]) / 100
    months = plan["months"]
    currency = plan["scope"]["unit"].upper()
    require(type(months) is int and 1 <= months <= 600 and plan["basis"] and 0 <= rate <= 1,
            "Supply a contract basis, 1 to 600 months and a monthly percentage from 0 to 100.")
    require(currency.isascii() and currency.isalpha() and len(currency) == 3 and opening > 0
            and opening == quantize_money(opening, currency), "Use a currency code and a positive principal in currency units.")
    try:
        from numpy_financial import pmt
    except ImportError as exc:
        raise FinDataError("Use the lender's amortization schedule or an approved environment with numpy-financial.") from exc
    payment = quantize_money(-parse_decimal(pmt(rate, months, opening)), currency)
    balance = opening
    schedule: list[Row] = []
    for i in range(1, months + 1):
        interest = quantize_money(balance * rate, currency)
        principal = balance if i == months else payment - interest
        require(0 < principal <= balance, "Rounding prevents a level payment. Use the lender's schedule.")
        balance -= principal
        schedule.append({"month": i, "principal": principal, "interest": interest, "payment": principal + interest, "debt": balance})
    require(sum(x["principal"] for x in schedule) == opening and balance == 0, "Loan schedule did not tie.")
    return {"schedule": schedule, "regular_payment": payment, "total_interest": sum(x["interest"] for x in schedule),
            "limit": "Fixed monthly rate. End-of-month payments with final rounding adjustment. Verify charges and contract terms."}


def timeline(plan: Row) -> Row:
    """Review a chain of system events under agent-confirmed meanings. Never send or execute."""
    exact_keys(plan, "scope rows")
    seen = set()
    history: dict[str, list[Row]] = {}
    for row in series(plan, "item id at state"):
        require(isinstance(row["item"], str) and row["item"].strip() and row["id"] and row["id"] not in seen,
                "Name the obligation and use a distinct event ID.")
        seen.add(row["id"])
        parse_date(row["at"])
        require(row["state"] in {"submitted", "rejected", "accepted", "settled", "returned", "retry", "cancelled"},
                "Map the event to a supported status from the source.")
        history.setdefault(row["item"], []).append(row)
    results = {}
    for key, events in history.items():
        events.sort(key=lambda x: parse_date(x["at"]))
        require(len({parse_date(x["at"]) for x in events}) == len(events), "Resolve same-day event order before drawing a conclusion.")
        states = [e["state"] for e in events]
        require(set(states) <= {"submitted", "rejected", "accepted"} or set(states) <= {"settled", "returned", "retry", "cancelled"},
                "Track filings and payment batches as separate obligations.")
        settled = False
        duplicate = False
        retry = False
        for state in states:
            if state == "settled":
                duplicate |= settled
                settled = True
                retry = False
            elif state == "returned":
                settled = False
            elif state == "retry":
                retry = True
            elif state == "cancelled":
                retry = False
        results[key] = {"latest": states[-1], "source_ids": [e["id"] for e in events],
                        "settled_with_retry": settled and retry, "possible_duplicate": duplicate,
                        "needs_follow_up": duplicate or retry or not (settled or states[-1] == "accepted")}
    return {"items": results, "limit": "Check that a replacement covers the same item. Cancellation here refers to the retry. No certification or filing."}


def _period_lines(months: dict[str, Row], field: str) -> dict[str, Decimal | None]:
    """Adapted from OpenFPA extract_lines (MIT, see references/third-party-finance.md)."""
    # Closing cash is a stock. Flows must include every reported month, even when unknown.
    periods = sorted(months)
    selected = periods[-1:] if field == "cash_end" else periods
    summary: dict[str, Decimal | None] = {}
    for key in ("expected", "actual", "actual_less_expected"):
        values = [months[p][field][key] for p in selected]
        summary[key] = None if None in values else sum(values, Decimal(0))
    return summary


def variance(plan: Row, root: Path) -> Row:
    """Compare later evidence to a preserved forecast without re-estimating it."""
    exact_keys(plan, "scope forecast sha256 rows")
    path = source(root, plan["forecast"])
    require(sha256_file(path) == plan["sha256"], "The saved forecast has changed. Recover its preserved version.")
    forecast = json.loads(read_text_auto(path)[0])
    require(sha256_file(path) == plan["sha256"] and isinstance(forecast, dict)
            and forecast.get("status") == "illustrative_forecast" and forecast.get("currency") == plan["scope"]["unit"],
            "Use an unchanged dated operating projection with the same currency.")
    fields = "revenue profit cash_collected cash_end"
    base = forecast["baseline"]
    require(isinstance(base, list) and base and all(isinstance(r, dict) for r in base), "Use the original forecast rows.")
    months = {r["period"]: r for r in base}
    require(len(months) == len(base), "Forecast periods are ambiguous.")
    result: dict[str, Row] = {}
    for row in series(plan, "period " + fields):
        period = row["period"]
        require(period in months and period not in result, "Use each forecast month once.")
        changes = {}
        for key in fields.split():
            actual = number(row[key]) if row[key] is not None else None
            expected = number(months[period][key])
            changes[key] = {"expected": expected, "actual": actual,
                            "actual_less_expected": actual - expected if actual is not None else None}
        result[period] = changes
    return {"by_month": result, "observed_periods": sorted(result),
            "observed_summary": {f: _period_lines(result, f) for f in fields.split()} if result else {},
            "not_remeasured": sorted(months.keys() - result.keys()),
            "unknown": [f"{period}.{key}" for period, row in result.items() for key, item in row.items() if item["actual"] is None],
            "limit": "Compare like-for-like scopes and recognition policies. Differences do not establish cause."}


def run(job: str, plan: Row, root: Path, engine: str = "python") -> Row:
    require(isinstance(plan, dict) and isinstance(plan.get("scope"), dict), "Supply a scoped plan.")
    scope = plan["scope"]
    exact_keys(scope, "entity period unit basis")
    require(all(isinstance(v, str) and v.strip() for v in scope.values()), "Confirm company, period, unit and scope evidence.")
    require(engine in {"python", "duckdb"} and (job == "compare" or engine == "python"), "DuckDB is available only for compare.")
    with localcontext() as ctx:
        ctx.prec = 80
        if job == "compare":
            report = compare(plan, root.resolve(), engine)
        elif job == "variance":
            report = variance(plan, root.resolve())
        else:
            report = {"ladder": ladder, "bridge": bridge, "pilot": pilot, "approvals": approvals,
                      "loan": loan, "timeline": timeline}[job](plan)
        return {"job": job, "scope": scope, "inputs": plan, "execution_authorized": False, **report}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=("compare", "ladder", "bridge", "pilot", "approvals", "loan", "timeline", "variance"))
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="New private JSON file inside FINDET_WORKSPACE.")
    parser.add_argument("--records", type=Path, default=Path.cwd())
    parser.add_argument("--engine", choices=("python", "duckdb"), default="python")
    args = parser.parse_args()
    try:
        path = validate_safe_input_file(args.plan, allow_nul=False, error_cls=FinDataError)
        result = run(args.job, json.loads(read_text_auto(path)[0]), args.records, args.engine)
        payload = json.dumps(result, default=str, ensure_ascii=True)
        if args.out:
            workspace = configured_workspace()
            require(workspace, "Set the approved private workspace before saving.")
            target = workspace_output_path(args.out, workspace)
            require(target.suffix.lower() == ".json", "Use a new JSON working file.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as handle:
                handle.write(payload)
            summary: Row = {k: result[k] for k in ("status", "holds", "job", "engine", "execution_authorized") if k in result}
            summary.update(out=str(target), sha256=sha256_file(target))
            if args.job == "compare":
                summary["counts"] = {k: len(result[k]) for k in ("differences", "left_only", "right_only") if k in result}
                summary["unread"] = {k: len(result[k]["unread"]) for k in ("left", "right")}
            print(json.dumps(summary))
        else:
            require(len(payload) <= 500000, "Use --out for a large private workpaper. No partial result was returned.")
            print(payload)
        return 0
    except (OSError, ValueError, TypeError, KeyError, ImportError, ArithmeticError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
