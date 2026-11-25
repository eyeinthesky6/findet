"""Load and select the dated TDS rate screens from the India guardrails."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_RULES_PATH = Path(__file__).resolve().parents[2] / "references" / "india-statutory-guardrails.json"


@dataclass(frozen=True)
class TdsScreenRates:
    standard: Decimal
    other_pan: Decimal | None

    def for_pan(self, pan: str) -> Decimal:
        if self.other_pan is not None and len(pan) == 10 and pan[3] not in {"P", "H"}:
            return self.other_pan
        return self.standard


def load_tds_rate_sections() -> dict[str, list[dict[str, Any]]]:
    try:
        document = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    tds = document.get("tds_rates") if isinstance(document, dict) else None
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
    return TdsScreenRates(standard, other)


def _valid_rate(value: Any) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        rate = Decimal(value)
    except InvalidOperation:
        return None
    return rate if rate.is_finite() and 0 < rate <= 1 else None
