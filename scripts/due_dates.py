#!/usr/bin/env python3
"""Return statutory due dates from the dated rules file, and check a stated rule day against its date.

Only rules recorded in the references file are used. Anything else is listed as missing, never guessed.
"""
from __future__ import annotations

import argparse
import calendar
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

# A country is added here only when its rules file holds a sourced due-date rule. No other country borrows it.
_RULES = {"IN": Path(__file__).resolve().parents[1] / "references" / "india-statutory-guardrails.json"}
_MONTHS = {name.casefold(): i for i, name in enumerate(calendar.month_name) if name}
# Capitalised full or short names only, so words such as "may" and "market" are not dates.
_MONTH = "(?:" + "|".join([*list(calendar.month_name)[1:], "Sept", *list(calendar.month_abbr)[1:]]) + ")"
_DATE_RE = re.compile(
    rf"\b(?:(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})"
    rf"|(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m1>{_MONTH})\.?(?:,?\s+(?P<y1>\d{{4}}))?"
    rf"|(?P<m2>{_MONTH})\.?\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:,?\s+(?P<y2>\d{{4}}))?"
    r"|(?P<d3>\d{1,2})/(?P<m3>\d{1,2})/(?P<y3>\d{4}))\b")
_RULE_RE = re.compile(
    r"\b(?:(?P<day>\d{1,2})(?:st|nd|rd|th)?|(?P<last>last))\s*(?:day\s+)?(?:of|in)\s+"
    r"(?:the\s+)?(?:(?P<next>following|next|succeeding|subsequent)\s+month|month\s+(?P<after>following|after))\b", re.I)
_MOVED_RE = re.compile(r"\b(?:holiday|extended|extension)\b", re.I)
# '... for the earlier month' refers to a month the sentence does not name.
_EARLIER_RE = re.compile(r"\b(?:earlier|previous|prior|preceding|last)\s+month(?:['\u2019]s)?\b", re.I)
_WEEKEND_RE = re.compile(r"\b(?:sunday|saturday|weekend|working day)\b", re.I)
# Words that tie a rule to the date beside it. Any other word starts a different statement.
_LINK_RE = re.compile(r"\b(?:i\.?e|that|which|this|is|was|means?|meaning|namely|so|or|by|on|before|the|a|an|due|falls?|falling|date|"
                      r"for|in|now|moves?|to|extended|holiday|working|day|" + "|".join(calendar.day_name) + r")\b", re.I)


def month_number(name: str) -> int:
    return next(number for full, number in _MONTHS.items() if full.startswith(name[:3].casefold()))


def dates_in(text: str, *, year: int | None = None, order: str = "") -> list[tuple[int, int, date]]:
    """Return calendar dates as (start, end, date). A date without a year uses the supplied year.

    09/07/2026 is read day first unless the records are known to write the month first. 09/30/2026 can only be month first.
    """
    found = []
    for m in _DATE_RE.finditer(text):
        try:
            if m["iso"]:
                value = date.fromisoformat(m["iso"])
            elif m["d3"]:
                first, second = int(m["d3"]), int(m["m3"])
                month_first = second > 12 or order.casefold() == "mdy" and first <= 12
                value = date(int(m["y3"]), *((first, second) if month_first else (second, first)))
            else:
                stated = m["y1"] or m["y2"]
                if not stated and year is None:
                    continue
                value = date(int(stated or year or 0), month_number(m["m1"] or m["m2"]), int(m["d1"] or m["d2"]))
        except ValueError:
            continue
        found.append((m.start(), m.end(), value))
    return found


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def rule_day_conflicts(text: str, period: str = "") -> list[str]:
    """Report a stated rule day whose adjacent calendar date is a different day or month."""
    base = re.match(r"(\d{4})-(\d{2})(?!.*\d{4}-\d{2}.*\d{4}-\d{2})", period.strip())
    problems = []
    for sentence in re.split(r"(?<=[.!?;])(?<!\.\w\.)(?<!\bSept\.)\s+(?=\S)|\n", text):
        dates = dates_in(sentence, year=int(base[1]) if base else None)
        for rule in _RULE_RE.finditer(sentence):
            after = [d for d in dates if d[0] >= rule.end() and joined(sentence[rule.end():d[0]])]
            before = [d for d in dates if d[1] <= rule.start() and joined(sentence[d[1]:rule.start()])]
            beside = after[:1] or before[-1:]
            if not beside:
                continue
            start, end, stated = beside[0]
            length = calendar.monthrange(stated.year, stated.month)[1]
            day = length if rule["last"] else int(rule["day"])
            moved = _MOVED_RE.search(sentence) or (
                _WEEKEND_RE.search(sentence) and date(stated.year, stated.month, min(day, length)).weekday() >= 5)
            wrong_day = stated.day != day and not (moved and abs(stated.day - day) <= 4)
            named = {month_number(m[0]) for m in re.finditer(rf"\b{_MONTH}\b", sentence[:start] + " " * (end - start)
                                                             + sentence[end:]) if m[0].casefold() in _MONTHS}
            if base:
                named.add(int(base[2]))
            wrong_month = bool(named) and stated.month not in {_next_month(2000, m)[1] for m in named}
            if base and _EARLIER_RE.search(sentence) and (stated.year, stated.month) <= (int(base[1]), int(base[2])):
                wrong_month = False
            if wrong_day or wrong_month:
                expected = ""
                if base and 1 <= int(base[2]) <= 12:
                    y, m = _next_month(int(base[1]), int(base[2]))
                    last = calendar.monthrange(y, m)[1]
                    if rule["last"] or day <= last:
                        expected = f" For {period.strip()[:7]} the rule gives {_words(date(y, m, last if rule['last'] else day))}. If the date is for another month, name that month in the sentence."
                problems.append(f"'{rule[0]}' does not match the date beside it, '{sentence[start:end]}'.{expected}")
    return problems


def joined(gap: str) -> bool:
    """A date belongs to the rule only when no other clause separates them."""
    return len(gap) <= 60 and not re.search(r"[^\W_]", _LINK_RE.sub("", gap))


def _words(value: date) -> str:
    return f"{value.day} {calendar.month_name[value.month]} {value.year}"


def country_rules(country: str) -> dict[str, Any]:
    """The dated rules file of a country, or nothing when FinDet holds no due-date or receipt rules for it."""
    path = _RULES.get(country.strip().upper())
    rules = json.loads(path.read_text(encoding="utf-8")) if path else {}
    return rules if isinstance(rules, dict) else {}


def rule_due_date(rule: dict[str, Any], year: int, month: int) -> date | None:
    """The date in the next month that a rule gives for this month. None when the rule does not cover the month."""
    if month not in rule.get("months", range(1, 13)):
        return None
    next_year, next_month = _next_month(year, month)
    due = date(next_year, next_month, int(rule.get("day_by_month", {}).get(str(month), rule["day_of_next_month"])))
    return due if due.isoformat() >= str(rule["effective_from"]) else None


def deposit_due_date(rules: dict[str, Any], key: str, day: date) -> date | None:
    rule = next((row for row in rules.get("due_dates", []) if row.get("obligation_id", row.get("key")) == key), None)
    return rule_due_date(rule, day.year, day.month) if rule else None


def _rule_words(rule: dict[str, Any], due: date, month: int) -> str:
    share = rule.get("share_of_year_tax_pct", {}).get(str(month))
    if share:
        return f"{due.day} {calendar.month_name[due.month]}, by when at least {share}% of the year's tax must be paid in total"
    if str(month) in rule.get("day_by_month", {}):
        return f"{due.day} {calendar.month_name[due.month]} for {rule.get('for_what', 'amounts')} in {calendar.month_name[month]}"
    quarterly = rule.get("filing_frequency") == "quarterly" and len(rule.get("months", [])) == 4
    return f"day {due.day} of the month after the quarter" if quarterly else f"day {due.day} of the following month"


def _place(name: str) -> str:
    return " ".join(name.casefold().replace("&", " and ").split())


def _due_row(rule: dict[str, Any], due: date, month: str, file: str) -> dict[str, Any]:
    return {
        "key": rule["obligation_id"] if "obligation_id" in rule else rule["key"], "obligation": rule["obligation"], "for_month": month,
        "due_date": due.isoformat(), "say": _words(due), "weekday": due.strftime("%A"), "rule": _rule_words(rule, due, int(month[5:])),
        "source": f"{rule['source_url']} ({file}, last checked {rule['last_checked']})", "source_limit": rule["check_before_use"],
        **({"weekend": "Falls on a weekend. Confirm whether an extension applies."} if due.weekday() >= 5 else {}),
    }


def due_dates(month: str, country: str, filing_frequency: str = "", state: str = "") -> dict[str, Any]:
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", month):
        raise ValueError("Give the month the tax or pay relates to as YYYY-MM.")
    country = country.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("Give the country where the tax is due as its two-letter code, such as IN, AE, GB or US.")
    frequency = filing_frequency.strip().lower()
    if frequency not in ("", "monthly", "quarterly"):
        raise ValueError("Give the filing frequency as monthly or quarterly.")
    rest = ("Quote the company's own compliance calendar with its file and row, or say the date is not confirmed. "
            "Do not work it out from memory.")
    if country not in _RULES:
        return {"month": month, "jurisdiction": country, "due_dates": [], "not_in_rules_file": ["Every due date"],
                "for_the_rest": f"FinDet holds no monthly due-date rule for {country}. {rest}"}
    rules = country_rules(country)
    result: list[dict[str, Any]] = []
    waiting: list[str] = []
    missing = list(rules.get("due_dates_not_recorded", []))
    for rule in rules.get("due_dates", []):
        needed = rule.get("filing_frequency")
        if needed and frequency and needed != frequency or int(month[5:]) not in rule.get("months", range(1, 13)):
            continue
        due = rule_due_date(rule, int(month[:4]), int(month[5:]))
        if due is None:
            missing.append(f"{rule['obligation']} for {month}. The recorded rule starts on {rule['effective_from']}")
        elif needed and not frequency:
            waiting.append(f"{rule['obligation']}: {_words(due)} if the company files {needed}{' in ' + ', '.join(rule['states']) if rule.get('states') else ''}")
        elif rule.get("states") and _place(state) not in map(_place, rule["states"]):
            if not any(_place(state) in map(_place, row.get("states", [])) for row in rules["due_dates"]):
                waiting.append(f"{rule['obligation']}: {_words(due)} in {', '.join(rule['states'])}")
        else:
            result.append(_due_row(rule, due, month, _RULES[country].name))
    answer = {"month": month, "jurisdiction": rules.get("jurisdiction"), "due_dates": result,
              "not_in_rules_file": missing, "for_the_rest": f"FinDet holds no sourced due date for these. {rest}"}
    if waiting:
        missing.extend(f"{line.split(':')[0]}, until the question under needs_an_answer is settled" for line in waiting)
        answer["needs_an_answer"] = {
            "ask": "Which state is the main place of business in?" if frequency else "Does the company file its sales-tax returns monthly or quarterly, and in which state?",
            "dates_that_depend_on_it": waiting}
    return answer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Statutory due dates for one month from the dated rules file of one country.")
    parser.add_argument("--month", required=True, help="Month the tax or pay relates to, YYYY-MM. Payments fall due in the month after it.")
    parser.add_argument("--country", required=True, help="Two-letter code of the country where the tax is due, such as IN. Take it from the company's records.")
    parser.add_argument("--filing-frequency", choices=("monthly", "quarterly"), default="", help="How often the company files its sales-tax returns.")
    parser.add_argument("--state", default="", help="State of the main place of business, when the date depends on it.")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(due_dates(args.month, args.country, args.filing_frequency, args.state), ensure_ascii=False, indent=1))
        return 0
    except (OSError, ValueError, StopIteration) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
