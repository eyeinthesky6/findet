"""Rebuild selected transaction facts from registered originals, without executing expressions."""
from __future__ import annotations

import re
import hashlib
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path
from typing import Any

from finmath import FinDataError, load_records, parse_decimal, read_csv_rows, read_text_auto, sha256_file, validate_unique_headers
from map_table import _parse_cell_coord
from security_guard import validate_safe_input_file
from state_store import stable_hash

MAX_ROWS = 200_000
MAX_GROUPS = 2000
_BOUNDARIES = frozenset({"currency", "company", "company_id", "entity_id", "registration_id",
                         "jurisdiction", "scope", "unit", "scale"})


def _dimension(field: str) -> str:
    name = field.strip().lower()
    return "currency" if name == "currency_code" else name


def _scope(record: dict[str, Any]) -> dict[str, str]:
    """Keep explicit identifiers and units consistent across both calculation paths."""
    scope: dict[str, str] = {}
    for field, value in record.items():
        name = _dimension(field)
        if name in _BOUNDARIES:
            label = _label(value)
            if scope.setdefault(name, label) != label:
                raise FinDataError(f"Conflicting {name} in this record.")
    return scope


def _label(value: Any) -> str:
    s = str(value if value is not None else "").strip()
    if not s or len(s) > 120 or not s.isprintable():
        raise FinDataError("Use nonempty, single-line column names and group labels up to 120 characters.")
    return s


def _number(value: Any, column: str) -> Decimal:
    # Do not silently discard a unit, currency or percentage sign.
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", str(value).strip()):
        raise FinDataError(f"Confirm plain numeric values and one unit in {column} before calculating.")
    d = parse_decimal(value, column)
    if len(d.as_tuple().digits) > 30 or d.adjusted() > 20 or d.adjusted() < -12:
        raise FinDataError("Review the scale and precision before combining these values.")
    return d


def _fmt(value: Decimal, *, exact: bool = False) -> str:
    digits = Decimal(".01") if abs(value) >= 1 or not value else Decimal(1).scaleb(value.adjusted() - 3)
    shown = value.quantize(digits, rounding=ROUND_HALF_UP)
    if exact and shown != value:
        # A source total may have three-decimal currency or finer quantity units.
        return format(value.normalize(), "f")
    return format(shown, "f").removesuffix(".00")


def _metrics(rows: list[dict[str, Any]], q: dict[str, Any]) -> dict[str, Decimal]:
    count = Decimal(len(rows))
    out = {"rows": count}
    days = len({row[q["date"]] for row in rows}) if q["date"] else 0
    if days:
        out["rows per recorded day"] = count / days
    for column in q["distinct"]:
        out[f"distinct {column}"] = Decimal(len({_label(r[column]) for r in rows}))
    totals = {}
    for column in dict.fromkeys(q["sum"] + q["ratio"]):
        totals[column] = sum((_number(r[column], column) for r in rows), Decimal(0))
    for column in q["sum"]:
        amount = totals[column]
        out[f"total {column}"] = amount
        out[f"{column} per row"] = amount / count
        if days:
            out[f"{column} per recorded day"] = amount / days
    if q["ratio"]:
        a, b = q["ratio"]
        if not totals[b]:
            raise FinDataError(f"Cannot divide by a zero total for {b}. Inspect the group separately.")
        out[f"total {a} / total {b}"] = totals[a] / totals[b]
    return out


def _contrasts(buckets: dict[tuple[str, ...], dict[str, list[dict[str, Any]]]],
               q: dict[str, Any]) -> list[dict[str, Any]]:
    """Point to repeated categories with an invariant measure and varying peers. Never emit cell labels."""
    if not q["sum"]:
        return []
    rows = [row for groups in buckets.values() for part in groups.values() for row in part]
    skips = set(q["group_by"] + q["sum"] + q["distinct"] + [q["date"], q["split_zero"]])
    fields = [k for k in rows[0] if k not in skips and not k.startswith("_")][:24]
    leads = []
    measure = q["sum"][0]
    for field in fields:
        counts: dict[str, int] = defaultdict(int)
        values: dict[str, str | None] = {}
        for row in rows:
            key = str(row.get(field, "")).strip()
            if not key:
                continue
            counts[key] += 1
            if len(counts) > 32:
                break
            val = str(row[measure])
            if values.setdefault(key, val) != val:
                values[key] = None
        else:
            fixed = [n for k, n in counts.items() if n > 1 and values[k] is not None]
            if fixed and None in values.values():
                leads.append({"group_by": field, "measure": measure, "repeated_rows": max(fixed),
                              "check": "One category has a constant value while peers vary. Compare groups and check the definition."})
    return sorted(leads, key=lambda lead: -int(lead["repeated_rows"]))


def calculate(path: Path, q: dict[str, Any], *, explore: bool = False) -> dict[str, Any]:
    """One bounded grouped scan. Selection keys bind source, parameters, scope and rendered value."""
    validate_safe_input_file(path, max_bytes=16 * 1024 * 1024, allow_nul=False, error_cls=FinDataError)
    digest = sha256_file(path)
    rows = load_records(path, use_mapped_provenance=False)
    if not rows or len(rows) > MAX_ROWS:
        raise FinDataError(f"Choose a nonempty table of at most {MAX_ROWS} rows.")
    if digest != sha256_file(path):
        raise FinDataError("The source changed during the calculation.")
    groups, periods, when = q["group_by"], q["periods"], q["date"]
    if periods and (not when or len(periods) != 2 or periods[0] >= periods[1]
                    or not all(re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", p) for p in periods)):
        raise FinDataError("Compare two increasing YYYY-MM periods using an ISO date column.")
    filters = [f.partition("=") for f in q["where"]]
    if any(not eq or not val for _, eq, val in filters):
        raise FinDataError("Use --where Column=value for an exact filter.")
    fields = groups + q["sum"] + q["distinct"] + q["ratio"] + [f[0] for f in filters]
    fields += [k for k in (when, q["split_zero"]) if k]
    if len(fields) > 20 or len(set(groups)) != len(groups) or len(q["ratio"]) not in (0, 2):
        raise FinDataError("Choose fewer fields, distinct group columns and at most one ratio.")
    for field in fields:
        if _label(field) != field or field.startswith("_") or field not in rows[0]:
            raise FinDataError(f"Select an original column. Check the spelling of {field!r}.")
    buckets: dict[tuple[str, ...], dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    boundary = [k for k in rows[0] if _dimension(k) in _BOUNDARIES]
    by_scope: dict[tuple[str, ...], dict[str, str]] = {}
    coverage: list[str] = []
    sizes: dict[str, int] = defaultdict(int)
    for row in rows:
        if "_extra_columns" in row or any(k not in row for k in fields + boundary):
            raise FinDataError("A row has missing or extra columns. Repair a copy before calculating.")
        if any(str(row[k]) != v for k, _, v in filters):
            continue
        period = ""
        if when:
            day = _label(row[when])
            if date.fromisoformat(day).isoformat() != day:
                raise FinDataError("Use dates in YYYY-MM-DD format.")
            if periods:
                period = day[:7]
                if period not in periods:
                    continue
            coverage.append(day)
        key = tuple(_label(row[k]) for k in groups)
        if col := q["split_zero"]:
            key += ("zero" if _number(row[col], col) == 0 else "nonzero",)
        row_scope = _scope(row)
        if by_scope.setdefault(key, row_scope) != row_scope:
            raise FinDataError("Mixed scopes. Filter or group by " + ", ".join(boundary))
        buckets[key][period].append(row)
        sizes[period] += 1
        if len(buckets) > MAX_GROUPS:
            raise FinDataError("Too many groups. Narrow the scope or choose a broader grouping.")
    if not sizes:
        raise FinDataError("No rows matched. Check the dates and filters.")
    facts: dict[str, str] = {}
    omitted = []
    exact_totals = {f"total {column}" for column in q["sum"]}
    scope = ", ".join(map(_label, q["where"]))
    if coverage and not periods:
        scope = ", ".join(filter(None, [scope, f"{min(coverage)} to {max(coverage)}"]))
    with localcontext() as ctx:
        ctx.prec = 70
        ctx.rounding = ROUND_HALF_UP
        for key, partitions in sorted(buckets.items()):
            names = [f"{k}={v}" for k, v in zip(groups, key)]
            if q["split_zero"]:
                names.append(f"{q['split_zero']} {key[-1]}")
            label = ", ".join(filter(None, [scope, *names]))
            if periods and set(partitions) != set(periods):
                omitted.append(label)
                continue
            data = [_metrics(partitions[p], q) for p in (periods or [""])]
            for name, value in data[-1].items():
                prefix = " · ".join(filter(None, [label, name]))
                exact = name in exact_totals
                if periods:
                    prior = data[0][name]
                    change = ""
                    if prior > 0:
                        pct = (value - prior) * 100 / prior
                        change = f" ({pct:+.2f}%)"
                    line = f"{prefix} · {periods[0]} {_fmt(prior, exact=exact)} to {periods[1]} {_fmt(value, exact=exact)}{change}"
                else:
                    share = f" of {sizes['']} matching rows ({value * 100 / sizes['']:.2f}%)" if name == "rows" and key else ""
                    line = f"{prefix} · {_fmt(value, exact=exact)}{share}"
                token = stable_hash([digest, q, key, name, line])[:12]
                facts[token] = line
    return {"sha256": digest, "facts": facts, "matched": sum(sizes.values()),
            **({"leads": _contrasts(buckets, q), "_unpaired": omitted} if explore else {}),
            "unpaired": len(omitted), "unpaired_examples": omitted[:3]}


def _carry_checks(tables: dict[str, dict[int, list[str]]], columns: list[str]) -> tuple[dict[str, tuple[str, str]], int]:
    """Match additive lines by their confirmed keys, even when their order changes."""
    if len(tables) < 2 or not 3 <= len(columns) <= 6:
        raise FinDataError("For --roll-forward supply ordered files and column letters for activity, cumulative and one to four keys.")
    letters = [c.upper() for c in columns]
    if len(set(letters)) != len(letters) or any(not re.fullmatch("[A-Z]{1,3}", c) for c in letters):
        raise FinDataError("Use distinct column letters for the measures and matching keys.")
    current, cumulative = letters[:2]
    indexes = [_parse_cell_coord(c + "1") for c in letters]
    cols = [coord[1] for coord in indexes if coord]
    header = tables["A"][1]
    if len(cols) != len(letters) or max(cols) >= len(header):
        raise FinDataError("Check the roll-forward columns against the headers.")
    matched: dict[tuple[str, ...], dict[str, int]] = {}
    excluded = 0
    for alias, rows in tables.items():
        if rows[1] != header:
            raise FinDataError("Report headers changed. Confirm mappings and use --tie for selected lines.")
        for n, row in rows.items():
            if n == 1:
                continue
            if len(row) != len(header):
                raise FinDataError(f"Check report {alias} row {n} for missing or extra columns.")
            if not row[cols[1]].strip():
                excluded += 1
                continue
            key = tuple(_label(row[i]) for i in cols[2:])
            group = matched.setdefault(key, {})
            if alias in group:
                raise FinDataError("Repeated roll-forward key. Include another identifying column.")
            group[alias] = n
    equation_labels: dict[str, tuple[str, str]] = {}
    names = list(tables)
    for key, group in matched.items():
        if len(group) != len(names):
            raise FinDataError("A cumulative line is missing in another period. Inspect changed keys or use --tie.")
        for i, alias in enumerate(names[1:], 1):
            for start in sorted({0, i - 1}):
                base = names[start]
                rhs = [f"{base}.{cumulative}{group[base]}"]
                rhs.extend(f"{a}.{current}{group[a]}" for a in names[start + 1:i + 1])
                formula = f"{alias}.{cumulative}{group[alias]}=" + "+".join(rhs)
                equation_labels[formula] = (" / ".join(key), f"A.{current}{group['A']}")
                if len(equation_labels) > MAX_GROUPS:
                    raise FinDataError("Too many comparisons. Select a smaller set of periods or use --tie.")
    if not equation_labels:
        raise FinDataError("No comparable cumulative amounts. Check the columns and reporting periods.")
    return equation_labels, excluded


def _component_leads(tables: dict[str, dict[int, list[str]]], columns: list[str],
                     cells: list[str]) -> list[dict[str, str]]:
    """Suggest signed ties only when the same adjacent rows balance in every later report."""
    activity, cumulative, *keys = [p[1] for c in columns if (p := _parse_cell_coord(c.upper() + "1"))]
    header = tables["A"][1]
    leads = []
    for cell in cells:
        coord = _parse_cell_coord(cell.split(".")[1])
        if not coord:
            continue
        end = coord[0]
        target = tables["A"][end]
        scope = None
        block: list[list[Decimal]] = []
        with localcontext() as ctx:
            ctx.prec = 70
            for n in range(end, max(1, end - 13), -1):
                row = tables["A"].get(n)
                if not row or any(row[k] != target[k] for k in keys[:-1]):
                    break
                rows = [table.get(n, []) for table in tables.values()]
                if any(not other or any(other[k] != row[k] for k in keys)
                       or (n != end and other[cumulative].strip()) for other in rows):
                    break
                try:
                    scopes = [_scope(dict(zip(header, other, strict=True))) for other in rows]
                    if scope is None:
                        scope = scopes[0]
                    if any(other_scope != scope for other_scope in scopes):
                        break
                    block.append([_number(other[activity], cell) for other in rows])
                except FinDataError:
                    break  # A missing component cannot invalidate an unrelated explicit comparison.
                if len(block) < 3:
                    continue
                terms = list(zip(*block, strict=True))
                if any(sum(bool(v) for v in values[1:]) < 2 for values in terms[1:]):
                    continue
                for sign in (1, -1):
                    gaps = [values[0] - (values[-1] + sign * sum(values[1:-1])) for values in terms]
                    if not gaps[0] or any(gaps[1:]):
                        continue
                    op = "+" if sign == 1 else "-"
                    rhs = op.join(f"A.{columns[0].upper()}{r}" for r in range(n, end))
                    leads.append({"proposed_tie": f"{cell}={rhs}", "gap_if_applicable": format(gaps[0], "f"),
                                  "unit": " ".join(dict.fromkeys(scope[k] for k in ("currency", "unit", "scale") if k in scope))})
                    break
                else:
                    continue
                break
    return leads


def _starting_rows(table: dict[int, list[str]], columns: list[str], cells: list[str]) -> dict[str, dict[str, str]]:
    """Show nearby original activity without guessing whether rows add, subtract or overlap."""
    indexes = [_parse_cell_coord(c.upper() + "1") for c in columns]
    activity, cumulative, *keys = [coord[1] for coord in indexes if coord]
    samples: dict[str, dict[str, str]] = {}
    for ref in cells[:3]:
        coord = _parse_cell_coord(ref.split(".")[1])
        if not coord:
            continue
        line = coord[0]
        for n in range(max(2, line - 12), line + 1):
            row = table.get(n)
            if not row or (n != line and row[cumulative].strip()):
                continue
            if any(row[k] != table[line][k] for k in keys[:-1]):
                continue
            value = row[activity] if len(row[activity]) <= 60 else "See original cell"
            samples[f"A.{columns[0].upper()}{n}"] = {"label": row[keys[-1]][:100], "activity": value}
    return samples


def tie_cells(paths: list[Path], equations: list[str], *, carry: list[str] | None = None,
              selected: list[str] | None = None, readable: dict[str, str] | None = None,
              plain: dict[str, str] | None = None) -> dict[str, Any]:
    """Compare signed CSV cells across reports. No expression interpreter or implicit constants."""
    if (not 1 <= len(paths) <= 8 or len(set(paths)) != len(paths) or len(equations) > 16
            or not (equations or carry)):
        raise FinDataError("Use one to eight distinct CSV files and up to sixteen comparisons.")
    tables = {}
    hashes = []
    labels = {}
    for i, path in enumerate(paths):
        if path.suffix.lower() != ".csv":
            raise FinDataError("Select original CSV tables for cell comparisons.")
        validate_safe_input_file(path, max_bytes=4 * 1024 * 1024, allow_nul=False, error_cls=FinDataError)
        hashes.append(sha256_file(path))
        records = dict(read_csv_rows(read_text_auto(path)[0]))
        if not records.get(1) or sha256_file(path) != hashes[-1]:
            raise FinDataError("Empty or changed source. Recheck the original.")
        validate_unique_headers(records[1], path.name)
        alias = chr(65 + i)
        tables[alias] = records
        labels[alias] = _label(path.parent.name + "/" + path.name)
    if len(set(labels.values())) != len(labels):
        raise FinDataError("Use unambiguous parent and file names for source references.")
    descriptions, excluded = _carry_checks(tables, carry) if carry else ({}, 0)
    facts = {}
    differences = {}
    opening: dict[str, str] = {}
    component_checks: set[str] = set()
    largest: dict[tuple[tuple[str, str], ...], tuple[Decimal, str]] = {}
    used: set[str] = set()
    cross_file = False
    for raw in dict.fromkeys([*equations, *descriptions]):
        formula = raw.strip().upper()
        cell = r"(?:[A-H]\.)?[A-Z]{1,3}[1-9]\d{0,6}"
        expr = rf"[+-]?{cell}(?:[+-]{cell})*"
        if len(formula) > 512 or not re.fullmatch(rf"{expr}={expr}", formula):
            raise FinDataError("Use signed cells only, for example C9=C2+C3-C4 or B.D4=A.D4+B.C4.")
        scope: dict[str, str] = {}
        seen: set[tuple[str, int, int]] = set()
        totals = []
        with localcontext() as ctx:
            ctx.prec = 70
            for side in formula.split("="):
                total = Decimal(0)
                for sign, code, address in re.findall(r"([+-]?)(?:([A-H])\.)?([A-Z]+\d+)", side):
                    key = code or "A"
                    coord = _parse_cell_coord(address)
                    if key not in tables or not coord:
                        raise FinDataError(f"Check table and cell {key}.{address}.")
                    n, col = coord
                    table = tables[key]
                    header, row = table[1], table.get(n, [])
                    if (key, n, col) in seen:
                        raise FinDataError(f"Repeated cell {key}.{address} in {formula}. Verify the total column and each component.")
                    if n == 1 or len(row) != len(header) or col >= len(row):
                        raise FinDataError(f"Missing or malformed cell {key}.{address}. Count the header as line one and check the original CSV.")
                    row_scope = _scope(dict(zip(header, row, strict=True)))
                    if seen and row_scope != scope:
                        conflict = next(k for k in sorted(row_scope.keys() | scope.keys())
                                        if scope.get(k) != row_scope.get(k))
                        raise FinDataError(f"Conflicting {conflict} in this comparison.")
                    scope = row_scope
                    seen.add((key, n, col))
                    total += _number(row[col], address) * (-1 if sign == "-" else 1)
                totals.append(total)
            left, right = totals
            unit = " ".join(dict.fromkeys(scope[k] for k in ("currency", "unit", "scale") if k in scope))
            values = " vs ".join(format(amount, "f") for amount in totals)
            line = f"{formula} · {unit} {values} · left minus right {left - right:f}"
            if formula in descriptions:
                line = descriptions[formula][0] + " · " + line
            fact_id = stable_hash([hashes, labels, line])[:12]
            facts[fact_id] = line
            if plain is not None and selected and fact_id in selected:
                prefix = unit + " " if unit else ""
                label = descriptions[formula][0] + " · " if formula in descriptions else ""
                if left == right:
                    plain[fact_id] = f"{label}Both amounts were {prefix}{left:,f}."
                else:
                    direction = "higher" if left > right else "lower"
                    plain[fact_id] = (f"{label}{prefix}{left:,f} compared with {prefix}{right:,f}. "
                                      f"The first amount was {prefix}{abs(left - right):,f} {direction}.")
            if readable is not None and selected and fact_id in selected:
                names = []
                for side in formula.split("="):
                    match = re.fullmatch(r"(?:([A-H])\.)?([A-Z]+\d+)", side)
                    coord = _parse_cell_coord(match[2]) if match else None
                    if match and coord:
                        name = tables[match[1] or "A"][1][coord[1]]
                        names.append(name if name.isprintable() and 0 < len(name) <= 80 else side)
                    else:
                        names.append("calculated amount")
                prefix = unit + " " if unit else ""
                label = descriptions[formula][0] + " · " if formula in descriptions else ""
                readable[fact_id] = (f"{label}{names[0]} {prefix}{left:,f} compared with {names[1]} {prefix}{right:,f}. "
                                     f"Difference {prefix}{left - right:,f} ({formula})")
            aliases = {ref[0] for ref in seen}
            if formula in descriptions and left != right:
                label, first_cell = descriptions[formula]
                opening[first_cell] = label
            if not selected or fact_id in selected:
                used.update(aliases)
                cross_file |= len(aliases) > 1
                if formula not in descriptions and aliases == {"A"}:
                    target = formula.split("=")[0].removeprefix("A.")
                    component_checks.add("A." + target)
            if left != right:
                differences[fact_id] = line
            if unit and left != right:
                boundary = tuple(sorted(scope.items()))
                magnitude = (left - right).copy_abs()
                if boundary not in largest or magnitude > largest[boundary][0]:
                    largest[boundary] = magnitude, fact_id
    result: dict[str, Any] = {"sha256": hashes[0], "hashes": hashes, "tables": labels,
                              "facts": {**differences, **facts} if carry else facts,
                              "_exceptions": list(differences)}
    if len(tables) > 1:
        unused = sorted(set(tables) - used)
        result["coverage"] = {"used": sorted(used), "unused": unused, "cross_file": cross_file}
        if unused or not cross_file:
            result["coverage_note"] = (
                ("Tables outside the calculation: " + ", ".join(unused) + ". " if unused else "")
                + ("Only separate checks within individual files. " if not cross_file else "")
                + "Check related periods directly before relying on a trend.")
    if carry:
        result.update(comparisons=len(facts), differences=len(differences), rows_without_cumulative=excluded)
        if opening:
            result["starting_activity"] = dict(list(opening.items())[:8])
            result["starting_activity_count"] = len(opening)
            uncovered = [cell for cell in opening if cell not in component_checks]
            if uncovered:
                result["coverage_note"] = (result.get("coverage_note", "") + " The starting period still needs "
                                           "a separate check against the underlying figures.").strip()
                leads = _component_leads(tables, carry, uncovered)
                if leads:
                    result["unverified_patterns"] = leads
                    result["verify_pattern"] = (
                        "These equations fit the same rows in later reports only. Check labels, overlap and signs. "
                        "If the business meaning fits, rerun with --tie for each proposed_tie and select the new IDs. "
                        "Never report a pattern as a verified amount.")
                if not selected:
                    result["nearby_source_rows"] = _starting_rows(tables["A"], carry, uncovered)
            result["check_basis"] = (
                "A roll-forward takes the first cumulative figure as given. For each material exception, "
                "check the starting activity against its components with a signed --tie in the same run. "
                "Nearby rows are leads only. Confirm signs, scope and subtotals. A repeating gap may reflect one adjustment.")
    if largest:
        result["largest_gap_ids_by_scope"] = [key for _, key in largest.values()]
    return result


def replay(receipt: dict[str, Any], manifest: dict[str, Any], *,
           readable: dict[str, str] | None = None) -> list[str]:
    source = next((e for e in manifest["evidence"] if e["evidence_id"] == receipt["evidence_id"]), None)
    if not source or source["sha256"] != receipt["sha256"]:
        raise FinDataError("The original transaction evidence is no longer registered.")
    if "ties" in receipt["query"]:
        originals = {e["evidence_id"]: e for e in manifest["evidence"]}
        paths = [Path(originals[k]["resolved_path"]) for k in receipt["sources"]]
        result = tie_cells(paths, receipt["query"]["ties"], carry=receipt["query"].get("carry"),
                           selected=receipt["keys"], readable=readable)
        if result["hashes"] != receipt["hashes"] or result["tables"] != receipt["tables"]:
            raise FinDataError("The cells or source versions changed. Repeat the comparison.")
    else:
        result = calculate(Path(source["resolved_path"]), receipt["query"])
    if result["sha256"] != receipt["sha256"] or any(k not in result["facts"] for k in receipt["keys"]):
        raise FinDataError("Transaction figures changed. Repeat the comparison before relying on it.")
    return [result["facts"][k] for k in receipt["keys"]]


def fact_scope(manifest: dict[str, Any], sources: list[str]) -> str:
    meta = manifest["case_meta"]
    records = {ev["evidence_id"]: ev for ev in manifest["evidence"]}
    return stable_hash([manifest["case_id"], manifest.get("company_id"), meta.get("business"),
                        meta.get("review_scope"), meta.get("period"),
                        [(key, records[key]["sha256"], records[key]["period"], records[key].get("role"),
                          records[key].get("coverage_gaps")) for key in sources]])


def reusable_facts(case: Path, manifest: dict[str, Any], journal: list[dict[str, Any]],
                   ids: list[str] | None = None, *, offset: int = 0) -> dict[str, str]:
    """Recalculate only the requested, previously issued facts. Never match by amount alone."""
    from workspace_memory import owner_answer_path
    from case_manager import _is_within_roots

    if ids is not None and (not 1 <= len(ids) <= 8 or len(set(ids)) != len(ids)):
        raise FinDataError("Select one to eight distinct facts from this case.")
    issued = {r["owner_sha256"]: r for r in journal if r.get("action") == "review_report"
              and r.get("passed") is True and r.get("owner_file") and r.get("owner_sha256")}
    index: dict[str, tuple[dict[str, Any], str, str]] = {}
    for entry in reversed(journal):
        receipt = entry.get("calculation")
        digest = entry.get("answer_hash")
        if (entry.get("tool") != "transaction_review.py" or not receipt or not isinstance(digest, str) or digest not in issued
                or entry.get("action") != "analysis"):
            continue
        sources = receipt.get("sources") or [receipt["evidence_id"]]
        scope = fact_scope(manifest, sources)
        if receipt.get("scope", scope) != scope:
            continue
        for key in receipt["keys"]:
            ref = stable_hash([scope, key])[:16]
            index.setdefault(ref, (receipt, key, digest))
    chosen = ids if ids is not None else list(index)[offset:offset + 9]
    records = {ev["evidence_id"]: ev for ev in manifest["evidence"]}
    checked: dict[str, dict[str, str]] = {}
    result = {}
    for ref in chosen:
        if ref not in index:
            scope_period = str((manifest.get("case_meta", {}).get("review_scope") or {}).get("period")
                               or manifest.get("case_meta", {}).get("period") or "")
            raise FinDataError(
                f"Unknown fact or scope changed (review_scope period: {scope_period!r})."
                f" Run transaction_review.py --case-dir ... --request to generate new facts for the current period."
            )
        receipt, key, digest = index[ref]
        if digest not in checked:
            path = owner_answer_path(case, issued[digest])
            if (not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 32768
                    or sha256_file(path) != digest):
                raise FinDataError("Recover the original checked answer before using its facts.")
            for source_id in receipt.get("sources") or [receipt["evidence_id"]]:
                original = Path(records[source_id]["resolved_path"])
                if (original.resolve() != original or not original.is_file() or original.stat().st_nlink != 1
                        or not _is_within_roots(original, manifest["authorized_roots"])):
                    raise FinDataError("Check access to the original records before reusing facts.")
            readable: dict[str, str] = {}
            lines = replay(receipt, manifest, readable=readable)
            if not path.read_bytes().decode("utf8").endswith("\n" + "\n".join(lines)):
                raise FinDataError("The selected facts no longer match the checked answer.")
            checked[digest] = {**dict(zip(receipt["keys"], lines, strict=True)), **readable}
        sources = receipt.get("sources") or [receipt["evidence_id"]]
        labels = []
        for i, source in enumerate(sources):
            ev = records[source]
            labels.append(f"{chr(65 + i)} = {ev['filename']} ({ev['period']}, {source})")
        context = " · ".join([manifest["case_meta"]["business"], *labels])
        if not context.isprintable():
            raise FinDataError("Check the business, source and period labels before reuse.")
        result[ref] = checked[digest][key] + " · " + context
    return result


def fact_paragraphs(case: Path, text: str, manifest: dict[str, Any],
                    journal: list[dict[str, Any]], *, bindings: dict[str, str]) -> tuple[str, str, list[str]]:
    """Bind only standalone generated paragraphs. The remaining prose must still pass all checks."""
    lines = text.splitlines(keepends=True)
    markers = [line.strip() for line in lines if "{{fact:" in line]
    if markers:
        if any(not re.fullmatch(r"\{\{fact:[0-9a-f]{16}\}\}", token) for token in markers):
            raise FinDataError("Put each {{fact:ID}} on its own line and keep explanations separate.")
        ids = [token[7:-2] for token in markers]
    else:
        digest = hashlib.sha256(text.encode()).hexdigest()
        ids = next((entry["reused_fact_ids"] for entry in reversed(journal) if entry.get("reused_fact_ids")
                    and (entry.get("answer_hash") == digest or entry.get("owner_sha256") == digest)), [])
    if not ids:
        # A rewritten paragraph may retain an intact previously issued fact line.
        hashes = {hashlib.sha256(line.strip().encode()).hexdigest() for line in lines}
        issued = {digest: ref for row in journal if row.get("action") == "review_report"
                  and row.get("passed") is True and row.get("owner_sha256")
                  for digest, ref in row.get("fact_line_ids", {}).items() if digest in hashes}
        ids = list(issued.values())
        if not ids:
            return text, text, []
    facts = reusable_facts(case, manifest, journal, ids)
    bindings.update({hashlib.sha256(value.encode()).hexdigest(): key for key, value in facts.items()})
    replacements = {("{{fact:" + key + "}}" if markers else value): value for key, value in facts.items()}
    output, prose = [], []
    for line in lines:
        if line.strip() in replacements:
            output.append(replacements.pop(line.strip()) + line[len(line.rstrip("\r\n")):])
            prose.append("\n")
        else:
            output.append(line)
            prose.append(line)
    if replacements:
        raise FinDataError("The reused facts no longer match the checked sources.")
    return "".join(output), "".join(prose), ids


def reviewed_lines(text: str, manifest: dict[str, Any], journal: list[dict[str, Any]]) -> tuple[str, int]:
    """Remove only verbatim, recomputed facts from the prose that still requires review."""
    digest = hashlib.sha256(text.encode()).hexdigest()
    receipt = next((item["calculation"] for item in reversed(journal)
                    if item.get("action") == "analysis" and item.get("answer_hash") == digest
                    and item.get("calculation")), None)
    if not receipt:
        return text, 0
    lines = replay(receipt, manifest)
    source = next(e["filename"] for e in manifest["evidence"] if e["evidence_id"] == receipt["evidence_id"])
    if "tables" in receipt:
        source = ", ".join(f"{k} = {v}" for k, v in receipt["tables"].items())
    suffix = "\nSource · " + source + "\n" + "\n".join(lines)
    if not lines or not text.endswith(suffix):
        raise FinDataError("The comparison lines no longer match the original records.")
    return text[:-len(suffix)], len(lines)


# 23,16,300 and 2,316,300 are both grouped numbers.
GROUPED_NUMBER = r"\d{1,3}(?:(?:,\d{2})*,\d{3}|(?:,\d{3})+)(?:\.\d+)?"


def _strip_unverified_quantity_text(
    text: str, mentions: list[dict[str, Any]], checked: int,
    verified_lines: set[str] | None, references: list[re.Match[str]] | None, *, business: str = ""
) -> str:
    """Apply the same stripping logic as unverified_quantity and return the remaining text."""
    if verified_lines:
        text = "".join(" " * len(line) if line.strip() in verified_lines else line for line in text.splitlines(True))
    for ref in references or []:
        text = text[:ref.start()] + " " * len(ref[0]) + text[ref.end():]
    for mention in sorted(mentions, key=lambda m: m["span"][0], reverse=True):
        a, b = mention["span"]
        text = text[:a] + " " * (b - a) + text[b:]
    if checked:
        # The statement validator checks both the metric and direction.
        text = re.sub(r"[+-]?\d+(?:\.\d+)?\s*(?:%|percent\b)", "", text, flags=re.I)
    if business and any(c.isalpha() for c in business):
        text = re.sub(r"(?<!\w)" + re.escape(business) + r"(?!\w)", "", text, flags=re.I)
    # A requested planning horizon is a scope, not evidence of actual runway or age.
    text = re.sub(r"\b(?:obtain|request|review|check|forecast|show|list)\s+"
                  r"(?:the\s+)?next\s+[1-9]\d{0,2}\s+(?:days?|weeks?|months?)\b", "", text, flags=re.I)
    # Numbers that only order a list, counting up from 1.
    expected = 1
    for item in list(re.finditer(r"(?m)^[ \t]*(\d{1,2})[.)](?=[ \t]+\S)", text)):
        if int(item[1]) == expected:
            text = text[:item.start()] + " " * len(item[0]) + text[item.end():]
            expected += 1
    text = re.sub(r"(?<![\w/-])\d{1,2}/\d{1,2}/\d{4}(?![\w/-])", "", text)
    text = re.sub(r"\b(?:part|page|section|row|column)\s+#?\d+\b", "", text, flags=re.I)
    text = re.sub(r"\b\d{4}-\d\d(?:-\d\d)?\b", "", text)
    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
    text = re.sub(
        rf"\b(?:\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?\s+{month}(?:\s+\d{{4}})?|"
        rf"{month}\s+\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?(?:,?\s+\d{{4}})?|{month}\s+\d{{4}})\b",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(r"\b(?:EV|F|INP|H|T)-\d+\b", "", text)
    # Grouped numbers (1,000-style) checked separately by ambiguous_owner_number; suppress here
    # to avoid double-flagging the same token.
    text = re.sub(rf"(?<![\w/-]){GROUPED_NUMBER}(?![\w/-])(?!,\d)", "", text)
    return text


def unverified_quantity(text: str, mentions: list[dict[str, Any]], checked: int,
                        verified_lines: set[str] | None = None,
                        references: list[re.Match[str]] | None = None, *, business: str = "") -> bool:
    """Identify unbound numeric claims without guessing what a business metric means."""
    stripped = _strip_unverified_quantity_text(text, mentions, checked, verified_lines, references, business=business)
    return bool(re.search(r"(?<![\w])\d+(?:[.,]\d+)*(?![\w])|%|\bpercent\b", stripped, re.I))


def unverified_quantity_texts(text: str, mentions: list[dict[str, Any]], checked: int,
                              verified_lines: set[str] | None = None,
                              references: list[re.Match[str]] | None = None,
                              *, business: str = "") -> list[str]:
    """Return every number that triggers unsupported_quantity, each with a few words around it."""
    stripped = _strip_unverified_quantity_text(text, mentions, checked, verified_lines, references, business=business)
    return list(dict.fromkeys(
        " ".join(stripped[stripped.rfind(" ", 0, max(0, m.start() - 15)) + 1:m.end() + 15].split())
        for m in re.finditer(r"(?<![\w])\d+(?:[.,]\d+)*(?![\w])|%|\bpercent\b", stripped, re.I)))
