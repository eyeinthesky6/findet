"""Reconstruct dated statement comparisons from evidence, independent of agent-supplied totals."""
from __future__ import annotations

import calendar
import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path
from typing import Any

from finmath import (CURRENCY_CODE_PATTERN, FinDataError, parse_decimal, read_csv_rows,
                     read_text_auto, sha256_file, validate_unique_headers)

_PERIOD = re.compile(r"(at|[1-9]\d?m)_(\d{4}-\d{2}-\d{2})")
_RATE = re.compile(r"(?<![\d.])([+-]?\d{1,6}(?:\.\d{1,6})?)\s*(?:%|percent\b)", re.I)
_DURATION = re.compile(r"\b(quarter(?:ly)?|three[- ]month|six[- ]month|half[- ]year|annual|[1-9]\d?[- ]months?)\b", re.I)
_WINDOWS = {"quarter": "3m", "quarterly": "3m", "three month": "3m", "six month": "6m",
            "half year": "6m", "annual": "12m"}
_ALIASES = {"revenue": ("sales", "revenues"), "net profit": ("net income", "profit after tax"),
            "free cash flow": ("fcf",), "operating expenses": ("opex",)}
_DIRECTION = re.compile(r"\b(grew|rose|increased|gained|up|growth|fell|dropped|declined|decreased|down|decline)\b", re.I)
_DOWN = {"fell", "dropped", "declined", "decreased", "down", "decline"}


@dataclass(frozen=True)
class Comparison:
    company: str
    scope: str
    metric: str
    unit: str
    factor: Decimal
    window: str
    end: str
    prior: str
    current: Decimal
    previous: Decimal
    refs: tuple[str, ...]
    digest: str

    @property
    def currency(self) -> str:
        return self.unit.split()[0]

    def change(self, places: int) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 80
            return ((self.current - self.previous) * 100 / self.previous).quantize(
                Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)

    def money(self, amount: Decimal) -> str:
        code, _, scale = self.unit.partition(" ")
        return f"{code} {amount:,f}" + (f" {scale}" if scale else "")

    def line(self) -> str:
        span = "as at" if self.window == "at" else f"{self.window[:-1]} months ended"
        change = self.change(1)
        move = "up" if change > 0 else "down" if change < 0 else "flat at displayed precision"
        return (f"{self.metric}, {span} {self.end}, {self.money(self.current)} vs "
                f"{self.money(self.previous)} on {self.prior}, {move} {abs(change)}%. "
                + ", ".join(self.refs))

    def key(self) -> str:
        return hashlib.sha256((self.digest + self.line()).encode()).hexdigest()[:10]


def statement_headers_supported(headers: list[str]) -> bool:
    """Return True when headers contain required statement period, metric and unit fields."""
    return bool(any(_PERIOD.fullmatch(h) for h in headers)
                and any(h in headers for h in ("metric", "selected_metric"))
                and "unit" in headers)


def read_statement_headers(path: Path) -> list[str]:
    """Read header cells from a small CSV/TSV statement without reading data values."""
    if path.suffix.lower() not in {".csv", ".tsv"} or path.stat().st_size > 4 * 1024 * 1024:
        return []
    text, _ = read_text_auto(path)
    rows = read_csv_rows(text, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
    return next(rows, (0, []))[1]


def read_comparisons(path: Path, scales: dict[str, Decimal],
                     mapping: dict[str, str] | None = None) -> tuple[set[str], list[Comparison]]:
    """Only pair like durations and like dates. Do not infer signs or currency from a country."""
    if path.suffix.lower() not in {".csv", ".tsv"} or path.stat().st_size > 4 * 1024 * 1024:
        return set(), []
    digest = sha256_file(path)
    text, _ = read_text_auto(path)
    rows = read_csv_rows(text, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
    _, headers = next(rows, (0, []))
    if mapping is not None:
        validate_unique_headers(headers, path.name)
        canonical = {"company", "entity_id", "scope", "metric", "selected_metric", "unit"}
        if not isinstance(mapping, dict) or not mapping:
            raise FinDataError("Provide confirmed original headers and their statement meanings.")
        for original, target in mapping.items():
            if (original not in headers or not isinstance(target, str)
                    or (target not in canonical and not _PERIOD.fullmatch(target))
                    or ((original in canonical or _PERIOD.fullmatch(original)) and original != target)):
                raise FinDataError("Check the original statement columns. Do not override existing meanings.")
        headers = [mapping.get(h, h) for h in headers]
        validate_unique_headers(headers, path.name)
        if any({a, b} <= set(headers) for a, b in (("company", "entity_id"), ("metric", "selected_metric"))):
            raise FinDataError("Choose one company and metric field per statement.")
    if not statement_headers_supported(headers):
        return set(), []
    columns = [m.groups() for h in headers if (m := _PERIOD.fullmatch(h))]
    label = next((h for h in ("metric", "selected_metric") if h in headers), "")
    validate_unique_headers(headers, path.name)
    pairs = []
    for window, end in columns:
        try:
            when = date.fromisoformat(end)
        except ValueError as exc:
            raise FinDataError(f"Invalid statement date in {path.name}.") from exc
        prior = f"{when.year - 1:04d}{end[4:]}"
        if (window, prior) in columns:
            pairs.append((window, end, prior))
    out: list[Comparison] = []
    locators: set[str] = set()
    for number, cells in rows:
        if not cells:
            continue
        ref = f"{path.name}:{number}"
        locators.add(ref)
        if len(cells) != len(headers):
            raise FinDataError(f"Check the statement columns at {ref}.")
        row = dict(zip(headers, cells))
        unit = row["unit"].strip()
        code, _, scale = unit.partition(" ")
        company = row.get("company", row.get("entity_id", "")).strip()
        scope = row.get("scope", "").strip()
        metric = row[label].strip()
        if not (company and metric and re.fullmatch(CURRENCY_CODE_PATTERN, code)
                and (not scale or scale.lower() in scales)):
            continue
        if any(len(v) > 120 or (v and not v.isprintable()) for v in (company, scope, metric)):
            raise FinDataError(f"Invalid statement label at {ref}.")
        for window, end, prior in pairs:
            values = [row[f"{window}_{d}"].strip() for d in (end, prior)]
            if any(not re.fullmatch(r"[+-]?\d[\d,]{0,22}(?:\.\d{1,8})?", v) for v in values):
                continue
            current, previous = (parse_decimal(v) for v in values)
            out.append(Comparison(company, scope, metric, unit, scales.get(scale.lower(), Decimal(1)),
                                  window, end, prior, current, previous, (ref,), digest))
    if sha256_file(path) != digest:
        raise FinDataError(f"{path.name} changed during comparison. Read it again.")
    return locators, out


def _flow_start(end: str, window: str) -> int:
    day = date.fromisoformat(end)
    if window == "at" or day.day != calendar.monthrange(day.year, day.month)[1]:
        raise FinDataError("Use whole-month additive flows, never point-in-time balances.")
    return day.year * 12 + day.month - int(window[:-1])


def checked_components(control: Comparison, rows: dict[str, list[Comparison]],
                       flows: list[list[str]]) -> tuple[list[dict[str, Any]], Decimal, Decimal]:
    if not flows or len(flows) > 40 or len(control.refs) != 1:
        raise FinDataError("Use one reported interim control and one to forty component pairs.")
    scope = (control.company, control.scope, control.unit)
    used = set(control.refs)
    start = _flow_start(control.end, control.window)
    prior_start = _flow_start(control.prior, control.window)
    parts = []
    with localcontext() as ctx:
        ctx.prec = 80
        current = previous = Decimal(0)
        for later, early in flows:
            if later == early or {later, early} & used:
                raise FinDataError("Control and component rows must be distinct. Do not count a row twice.")
            used.update((later, early))
            matches = []
            for a in rows.get(later, []):
                if (a.company, a.scope, a.unit) != scope or a.end != control.end or a.prior != control.prior or a.window == "at":
                    continue
                for b in rows.get(early, []):
                    if (b.company, b.scope, b.unit) != scope or b.metric != a.metric or b.window == "at":
                        continue
                    if (_flow_start(a.end, a.window) == _flow_start(b.end, b.window)
                            and _flow_start(a.prior, a.window) == _flow_start(b.prior, b.window)
                            and _flow_start(b.end, b.window) + int(b.window[:-1]) == start
                            and _flow_start(b.prior, b.window) + int(b.window[:-1]) == prior_start):
                        matches.append((a, b))
            if len(matches) != 1:
                raise FinDataError(f"Need one matching flow for {later} and {early}. Check scope, metric, units and periods.")
            a, b = matches[0]
            now, then = a.current - b.current, a.previous - b.previous
            current += now
            previous += then
            parts.append({"metric": a.metric, "refs": [later, early], "current": str(now),
                          "prior": str(then), "change": str(now - then)})
        gap, old_gap = control.current - current, control.previous - previous
    return parts, gap, old_gap


def component_line(control: Comparison, part: dict[str, Any]) -> str:
    return (f"Signed component · {part['metric']} · {control.end} {control.money(Decimal(part['current']))} vs "
            f"{control.prior} {control.money(Decimal(part['prior']))} · change {control.money(Decimal(part['change']))}. "
            + " less ".join(part["refs"]))


def _verify_bridge(text: str, candidates: list[Comparison], rows: list[Comparison]) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("Signed component ·")]
    if not lines:
        return []
    controls = [r for r in candidates if r.line() in text.splitlines()]
    if len(controls) != 1 or len(lines) > 40:
        raise FinDataError("Include one reported interim total with its component rows.")
    flows = []
    for line in lines:
        match = re.search(r" ([\w.-]+:\d+) less ([\w.-]+:\d+)$", line, re.ASCII)
        if not match:
            raise FinDataError("Use the original interim calculation lines with both source rows.")
        flows.append(list(match.groups()))
    grouped: dict[str, list[Comparison]] = {}
    for row in rows:
        grouped.setdefault(row.refs[0], []).append(row)
    parts, gap, old_gap = checked_components(controls[0], grouped, flows)
    if gap or old_gap or lines != [component_line(controls[0], p) for p in parts]:
        raise FinDataError("The interim components do not reconcile to the original records in both periods.")
    return [ref for pair in flows for ref in pair]


def comparisons(rows: list[Comparison]) -> list[Comparison]:
    """Compute free cash flow only from a signed net outflow in the same statement."""
    result = [r for r in rows if r.previous > 0]
    capex: dict[tuple[str, ...], list[Comparison]] = {}

    def group(r: Comparison) -> tuple[str, ...]:
        return (r.company, r.scope, r.unit, r.end, r.window, r.digest)

    for r in rows:
        if r.metric.casefold() == "net capital expenditure" and max(r.current, r.previous) <= 0:
            capex.setdefault(group(r), []).append(r)
    for r in rows:
        parts = capex.get(group(r), [])
        if r.metric.casefold() == "operating cash flow" and len(parts) == 1:
            cost = parts[0]
            if r.previous + cost.previous > 0:
                result.append(Comparison(r.company, r.scope, "Free cash flow", r.unit, r.factor, r.window,
                                         r.end, r.prior, r.current + cost.current, r.previous + cost.previous,
                                         r.refs + cost.refs, r.digest))
    return result


def _matching(prefix: str, facts: list[Comparison], default_window: str) -> list[Comparison]:
    """Resolve the nearest named metric and explicit duration, never select by amount."""
    matches: list[tuple[int, int, Comparison]] = []
    for r in facts:
        name = r.metric.casefold()
        for term in (name, *_ALIASES.get(name, ())):
            for m in re.finditer(r"(?<!\w)" + re.escape(term) + r"(?!\w)", prefix.casefold()):
                matches.append((m.end(), len(term), r))
    if not matches:
        return []
    pos = max((end, size) for end, size, _ in matches)
    window = default_window
    for hint in _DURATION.finditer(prefix):
        word = hint.group().lower().replace("-", " ")
        window = _WINDOWS.get(word, word.split()[0] + "m")
    return [r for end, size, r in matches if (end, size) == pos and (not window or r.window == window)]


def confirmed_columns(manifest: dict[str, Any], journal: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    recorded: dict[str, dict[str, str]] = next((entry["statement_columns"] for entry in reversed(journal)
                                              if entry.get("tool") == "statement_review.py" and "statement_columns" in entry), {})
    if recorded != manifest.get("statement_columns", {}) or not isinstance(recorded, dict):
        raise FinDataError("The statement column meanings changed. Check the original mapping before reuse.")
    return recorded


def check_claims(text: str, refs: set[str], sources: Iterable[Path], mentions: list[dict[str, Any]],
                 scales: dict[str, Decimal], period: str, currency: str,
                 mappings: dict[str, dict[str, str]] | None = None,
                 verified_lines: set[str] | None = None) -> tuple[set[int], list[str], int]:
    """Check generated lines exactly and simple comparative prose against its cited source cells."""
    rows: list[Comparison] = []
    known: set[str] = set()
    for path in sources:
        locators, items = read_comparisons(path, scales, (mappings or {}).get(str(path)))
        known.update(locators)
        rows.extend(items)
    if not known:
        return set(), [], 0
    covered: set[int] = set()
    problems: list[str] = []
    checked = 0
    used: set[str] = set()
    candidates = [r for r in comparisons(rows) if set(r.refs) <= refs
                  and (not currency or r.currency == currency)
                  and (not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", period) or r.end.startswith(period))]
    if len({(r.company, r.scope, r.currency, r.end) for r in candidates}) > 1:
        return set(), ["Separate companies, scopes, currencies and period ends before comparing."], 0
    # gate-06: detect period mismatch (candidates empty because period filter excluded all rows)
    _ambiguous_msg = "Identify one metric, duration and matching source row for each percentage."
    if not candidates and re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", period):
        all_comparable = [r for r in comparisons(rows)
                          if set(r.refs) <= refs and (not currency or r.currency == currency)]
        if all_comparable:
            available_ends = sorted({r.end for r in all_comparable})
            _ambiguous_msg = (
                f"No comparison ends in the review period {period!r}"
                f" (available: {', '.join(available_ends)})."
                f" Run statement_review.py for the current period to update the statement ends."
            )
    # Unqualified changes in a quarterly review inherit the named quarter.
    default = "3m" if re.search(r"\bquarter\b", text, re.I) else ""
    component_refs = _verify_bridge(text, candidates, rows)
    used.update(component_refs)
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.strip()
        line_money = [m for m in mentions if offset <= m["span"][0] < offset + len(raw)]
        offset += len(raw)
        if component_refs and line.startswith("Signed component ·"):
            if verified_lines is not None:
                verified_lines.add(line)
            covered.update(m["span"][0] for m in line_money)
            checked += 1
            continue
        if not ("%" in line or re.search(r"\bpercent\b", line, re.I) or line_money):
            continue
        exact = [r for r in candidates if line == r.line()]
        if len(exact) == 1:
            if verified_lines is not None:
                verified_lines.add(line)
            used.update(exact[0].refs)
            covered.update(m["span"][0] for m in line_money)
            checked += 1
            continue
        if line.startswith("Source amount "):
            continue
        if re.search(r"\b(?:months ended|as at)\s+\d{4}-", line, re.I):
            problems.append("A statement line differs from its source. Regenerate the comparison.")
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            rates = list(_RATE.finditer(sentence))
            money = [m for m in line_money if m["raw"] in sentence]
            if not rates and not money and "%" not in sentence and not re.search(r"\bpercent\b", sentence, re.I):
                continue
            if not rates:
                problems.append("Use an exact source quote or a dated comparison for statement amounts.")
                continue
            for i, rate in enumerate(rates):
                prefix = sentence[:rate.start()]
                choices = _matching(prefix, candidates, default)
                if len(choices) != 1:
                    # gate-03: if rows exist for this metric but were excluded because previous <= 0,
                    # say so instead of the generic message.
                    _zero_neg = [r for r in _matching(prefix, rows, default) if r.previous <= 0]
                    if _zero_neg:
                        r0 = _zero_neg[0]
                        problems.append(
                            f"State the current and prior amounts directly (e.g. 'from {r0.previous:,} to {r0.current:,} {r0.unit}');"
                            f" a percentage change is not defined when the prior period is zero or negative (prior: {r0.previous})."
                        )
                    else:
                        problems.append(_ambiguous_msg)
                    continue
                fact = choices[0]
                period_text = _RATE.sub("", sentence)
                for item in money:
                    period_text = period_text.replace(item["raw"], "")
                if re.search(r"\b(?:19|20)\d{2}\b", period_text):
                    problems.append("Use the dated comparison line to verify explicit years.")
                    continue
                directions = _DIRECTION.findall(prefix[rates[i-1].end() if i else 0:])
                value = Decimal(rate[1])
                if directions and directions[-1].lower() in _DOWN:
                    value = -abs(value)
                if (not directions or (value < 0) != (directions[-1].lower() in _DOWN)
                        or fact.change(len(rate[1].partition(".")[2])) != value):
                    problems.append(f"Recalculate the change and direction for {fact.refs[0]}.")
                    continue
                if money:
                    suffix = sentence[rate.end():].strip()
                    if (len(rates) != 1 or len(money) != 2 or not suffix.startswith("to " + money[0]["raw"]
                            + " from " + money[1]["raw"]) or any(
                                m["currency"] != fact.currency or m["value"] != amount * fact.factor
                                for m, amount in zip(money, (fact.current, fact.previous)))):
                        problems.append(f"Match current and prior amounts in that order to {fact.refs[0]}.")
                        continue
                    covered.update(m["span"][0] for m in money)
                checked += 1
                used.update(fact.refs)
    if (checked or problems) and (refs & known) - used:
        problems.append("A cited statement row does not support the comparisons. Check the metric and period.")
    return covered, problems, checked
