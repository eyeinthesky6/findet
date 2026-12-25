"""Load the dated India rules, and select the tax-at-source rate and section name for one date."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "india-statutory-guardrails.json"


_TABLE_ITEM_RE = re.compile(r"\b(\d{1,2})\s*\(\s*([ivx]+)\s*\)", re.I)


def load_india_rules() -> dict[str, Any]:
    try:
        document = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def rule_on(rows: Any, day: date | None) -> dict[str, Any] | None:
    """The row in force on a date: the latest one that had started. None when the file does not go back that far."""
    if day is None or not isinstance(rows, list):
        return None
    started = [row for row in rows if isinstance(row, dict) and str(row.get("effective_from") or "9999") <= day.isoformat()]
    return max(started, key=lambda row: str(row["effective_from"]), default=None)


def _map_rows(rules: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in (rules.get("income_tax_provisions") or {}).get("section_map") or [] if isinstance(row, dict)]


def section_name(old_section: str, day: date | None, rules: dict[str, Any]) -> str:
    """Name the section that applied on a date. The 2025 Act took over from the 1961 Act for later payments and credits."""
    row = rule_on([row for row in _map_rows(rules) if row.get("old_section") == old_section], day)
    if row is None:
        return f"section {old_section}"
    item = f", table item {row['table_item']}" if row.get("table_item") else ""
    return f"section {row['new_section']}{item} of the Income-tax Act 2025 (earlier section {old_section})"


def has_words(text: str, words: Any) -> bool:
    return any(re.search(rf"\b{re.escape(str(word))}\b", text, re.I) for word in words or [])


def tds_nature_text(row: dict[str, Any]) -> str:
    fields = ("nature_of_payment", "payment_nature", "nature", "description", "service", "narration", "memo", "expense_head")
    return " ".join(str(row.get(field) or "") for field in fields)


def rate_table_section(label: str, row: dict[str, Any], rules: dict[str, Any]) -> tuple[str, bool]:
    """Find the rate-table row for a section written with the old or the new label.

    Returns the old section, and whether the nature of payment is still needed. The new Act puts most
    payments in one section, so the table item or the nature of payment must tell them apart.
    """
    wanted = re.sub(r"\s+", "", label).upper()
    mapped = [entry for entry in _map_rows(rules) if entry.get("table_item")]
    if not any(wanted.startswith(str(entry["new_section"]).upper()) for entry in mapped):
        return label, False
    rest = label[label.find(")") + 1:]
    stated = " ".join([rest, *(str(row.get(field) or "") for field in ("table_item", "tds_table_item", "section_item"))])
    if item := _TABLE_ITEM_RE.search(stated):
        code = f"{item[1]}({item[2].lower()})"
        found = [entry for entry in mapped if entry["table_item"] == code]
        return (str(found[0]["old_section"]), False) if found else (label, False)
    text = tds_nature_text(row)
    found = [entry for entry in mapped if has_words(text, entry.get("nature_words"))]
    return (str(found[0]["old_section"]), False) if len(found) == 1 else (label, True)


def no_pan_rate(section: str, day: date | None, rules: dict[str, Any]) -> Decimal | None:
    rows = (rules.get("tds_rates") or {}).get("no_pan_rates") or []
    row = rule_on(rows, day) if day is not None else (rows[-1] if rows else None)
    return _valid_rate((row.get("rate_by_section") or {}).get(section, row.get("rate"))) if row else None


@dataclass(frozen=True)
class TdsScreenRates:
    standard: Decimal
    other_pan: Decimal | None
    higher: Decimal | None = None

    def for_pan(self, pan: str) -> Decimal:
        if self.other_pan is not None and len(pan) == 10 and pan[3] not in {"P", "H"}:
            return self.other_pan
        return self.standard


def load_tds_rate_sections() -> dict[str, list[dict[str, Any]]]:
    tds = load_india_rules().get("tds_rates")
    sections = tds.get("sections") if isinstance(tds, dict) else None
    by_section: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if isinstance(sections, list):
        for row in sections:
            if isinstance(row, dict) and isinstance(row.get("section"), str):
                by_section[row["section"]].append(row)
    return by_section


def tds_screen_rates(
    sections: dict[str, list[dict[str, Any]]], section: str, event_date: date | None,
) -> TdsScreenRates | None:
    """Select one applicable period. Missing or ambiguous rules disable only this screen."""
    entries = sections.get(section, [])
    if len(entries) != 1:
        return None
    entry = entries[0]
    history = entry.get("previous_rate_periods", [])
    if not isinstance(history, list):
        return None
    applicable = []
    for period in [entry, *history]:
        if not isinstance(period, dict):
            return None
        start_raw = period.get("effective_from")
        stop_raw = period.get("effective_to")
        if not isinstance(start_raw, str) or (stop_raw is not None and not isinstance(stop_raw, str)):
            return None
        try:
            start = date.fromisoformat(start_raw)
            stop = date.fromisoformat(stop_raw) if stop_raw is not None else None
        except ValueError:
            return None
        if stop is not None and stop <= start:
            return None
        if event_date is None:
            matches = not history and stop is None and entry.get("allow_undated") is True
        else:
            matches = start <= event_date and (stop is None or event_date < stop)
        if matches:
            applicable.append(period)
    if len(applicable) != 1:
        return None

    rates = applicable[0].get("rates")
    standard_key = entry.get("screen_rate_key")
    other_key = entry.get("other_pan_rate_key")
    if not isinstance(rates, dict) or not isinstance(standard_key, str):
        return None
    if section == "194C" and not isinstance(other_key, str):
        return None
    standard = _valid_rate(rates.get(standard_key))
    other = _valid_rate(rates.get(other_key)) if isinstance(other_key, str) else None
    if standard is None or (other_key is not None and (other is None or other < standard)):
        return None
    higher_key = entry.get("higher_rate_key")
    higher = _valid_rate(rates.get(higher_key)) if isinstance(higher_key, str) else None
    return TdsScreenRates(standard, other, higher)


def _valid_rate(value: Any) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        rate = Decimal(value)
    except InvalidOperation:
        return None
    return rate if rate.is_finite() and 0 < rate <= 1 else None
