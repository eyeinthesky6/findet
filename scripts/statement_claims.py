"""Reconstruct dated statement comparisons from evidence, independent of agent-supplied totals."""
from __future__ import annotations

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


def read_comparisons(path: Path, scales: dict[str, Decimal]) -> tuple[set[str], list[Comparison]]:
    """Only pair like durations and like dates. Do not infer signs or currency from a country."""
    if path.suffix.lower() not in {".csv", ".tsv"} or path.stat().st_size > 4 * 1024 * 1024:
        return set(), []
    digest = sha256_file(path)
    text, _ = read_text_auto(path)
    rows = read_csv_rows(text, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
    _, headers = next(rows, (0, []))
    columns = [m.groups() for h in headers if (m := _PERIOD.fullmatch(h))]
    label = next((h for h in ("metric", "selected_metric") if h in headers), "")
    if not label or not columns or "unit" not in headers:
        return set(), []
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


def check_claims(text: str, refs: set[str], sources: Iterable[Path], mentions: list[dict[str, Any]],
                 scales: dict[str, Decimal], period: str, currency: str) -> tuple[set[int], list[str], int]:
    """Check generated lines exactly and simple comparative prose against its cited source cells."""
    rows: list[Comparison] = []
    known: set[str] = set()
    for path in sources:
        locators, items = read_comparisons(path, scales)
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
    # Unqualified changes in a quarterly review inherit the named quarter.
    default = "3m" if re.search(r"\bquarter\b", text, re.I) else ""
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.strip()
        line_money = [m for m in mentions if offset <= m["span"][0] < offset + len(raw)]
        offset += len(raw)
        if not ("%" in line or re.search(r"\bpercent\b", line, re.I) or line_money):
            continue
        exact = [r for r in candidates if line == r.line()]
        if len(exact) == 1:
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
                    problems.append("Identify one metric, duration and matching source row for each percentage.")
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
