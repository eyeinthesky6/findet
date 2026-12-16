"""Rebuild selected transaction facts from registered originals, without executing expressions."""
from __future__ import annotations

import re
import hashlib
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path
from typing import Any

from finmath import FinDataError, load_records, parse_decimal, sha256_file
from security_guard import validate_safe_input_file
from state_store import stable_hash

MAX_ROWS = 200_000
MAX_GROUPS = 2000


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


def _fmt(value: Decimal) -> str:
    digits = Decimal(".01") if abs(value) >= 1 or not value else Decimal(1).scaleb(value.adjusted() - 3)
    return format(value.quantize(digits, rounding=ROUND_HALF_UP), "f").removesuffix(".00")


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
    return sorted(leads, key=lambda lead: -int(lead["repeated_rows"]))[:3]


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
    boundary = [k for k in rows[0] if k.lower() in {"currency", "currency_code", "entity_id", "unit", "scale"}]
    by_scope: dict[tuple[str, ...], set[tuple[str, ...]]] = defaultdict(set)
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
        by_scope[key].add(tuple(_label(row[k]) for k in boundary))
        if len(by_scope[key]) > 1:
            raise FinDataError("Mixed scopes. Filter or group by " + ", ".join(boundary))
        buckets[key][period].append(row)
        sizes[period] += 1
        if len(buckets) > MAX_GROUPS:
            raise FinDataError("Too many groups. Narrow the scope or choose a broader grouping.")
    if not sizes:
        raise FinDataError("No rows matched. Check the dates and filters.")
    facts: dict[str, str] = {}
    omitted = []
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
                if periods:
                    prior = data[0][name]
                    change = ""
                    if prior > 0:
                        pct = (value - prior) * 100 / prior
                        change = f" ({pct:+.2f}%)"
                    line = f"{prefix} · {periods[0]} {_fmt(prior)} to {periods[1]} {_fmt(value)}{change}"
                else:
                    share = f" of {sizes['']} matching rows ({value * 100 / sizes['']:.2f}%)" if name == "rows" and key else ""
                    line = f"{prefix} · {_fmt(value)}{share}"
                token = stable_hash([digest, q, key, name, line])[:12]
                facts[token] = line
    return {"sha256": digest, "facts": facts, "matched": sum(sizes.values()),
            **({"leads": _contrasts(buckets, q)} if explore else {}),
            "unpaired": len(omitted), "unpaired_examples": omitted[:3]}


def replay(receipt: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    source = next((e for e in manifest["evidence"] if e["evidence_id"] == receipt["evidence_id"]), None)
    if not source or source["sha256"] != receipt["sha256"]:
        raise FinDataError("The original transaction evidence is no longer registered.")
    result = calculate(Path(source["resolved_path"]), receipt["query"])
    if result["sha256"] != receipt["sha256"] or any(k not in result["facts"] for k in receipt["keys"]):
        raise FinDataError("Transaction figures changed. Repeat the comparison before relying on it.")
    return [result["facts"][k] for k in receipt["keys"]]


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
    suffix = "\nSource · " + source + "\n" + "\n".join(lines)
    if not lines or not text.endswith(suffix):
        raise FinDataError("The comparison lines no longer match the original records.")
    return text[:-len(suffix)], len(lines)


def unverified_quantity(text: str, mentions: list[dict[str, Any]], checked: int,
                        verified_lines: set[str] | None = None,
                        references: list[re.Match[str]] | None = None) -> bool:
    """Identify unbound numeric claims without guessing what a business metric means."""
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
    text = re.sub(r"\b\d{4}-\d\d(?:-\d\d)?\b", "", text)
    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
    text = re.sub(rf"\b(?:\d{{1,2}}\s+)?{month}\s+(?:\d{{1,2}},?\s+)?\d{{4}}\b", "", text, flags=re.I)
    text = re.sub(r"\b(?:EV|F|INP|H|T)-\d+\b", "", text)
    return bool(re.search(r"(?<![\w])\d+(?:[.,]\d+)*(?![\w])|%|\bpercent\b", text, re.I))
