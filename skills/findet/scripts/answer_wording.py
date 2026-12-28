"""Read what an owner answer says: months, sums, dates, payments and names beside its figures.

These checks compare words with the figures and records behind them. They find contradictions. They cannot prove
that a sentence is true, so quick_answer.py also shows where every figure came from.
"""
from __future__ import annotations

import calendar
import re
from bisect import bisect_right
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

Row = dict[str, Any]
_MONTH = "(?:" + "|".join([*list(calendar.month_name)[1:], "Sept", *list(calendar.month_abbr)[1:]]) + ")"
_MONTH_REF = re.compile(
    rf"\b(?:(?P<iso>\d{{4}}-(?:0[1-9]|1[0-2]))(?P<isoday>-\d{{2}})?"
    rf"|(?:(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?)?(?P<name>{_MONTH})\b(?!\s+(?:I|we|you)\b)\.?"
    r"(?:\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?(?!\d))?(?:,?\s+(?P<year>\d{4})\b)?)")
_BOUNDARY = re.compile(
    r"(?P<compare>\b(?:compared\s+(?:with|to)|versus|vs\.?|against|than|beat|exceed(?:s|ed)?|(?:up|down)\s+from|from)(?=\W|$))"
    r"|(?<!\d),|,(?!\d)|[;:()\u2013\u2014]|\b(?:and|but|while|whereas|to)\b", re.I)
_LACKING = re.compile(r"\b(?:missing|no|not|none|without|excluding|except|only|leaves? out|left out|lacks?|don't|haven't)\b", re.I)
_ACCUSES = re.compile(
    r"\b(?:siphon(?:s|ed|ing)?|syphon(?:s|ed|ing)?|cook(?:s|ed|ing)?\s+(?:the|their|his|her|our|your|its)\s+(?:books|accounts|numbers)"
    r"|(?:fake|bogus|phoney|phony|sham)|shell\s+(?:compan(?:y|ies)|entit(?:y|ies)|firms?|vendors?|suppliers?)|misappropriat\w+"
    r"|launder(?:s|ed|ing)?(?=[^.]{0,40}\b(?:money|cash|funds?|proceeds|payments?)\b)|swindl\w+|scam(?:s|med|ming|mers?)?|crooks?|dishonest(?:y|ly)?|ghost\s+(?:employees?|workers?|vendors?|suppliers?)"
    r"|pocket(?:ed|ing)|doctored|looted|looting|money\s+trail\s+proves)\b", re.I)
_UNITS = (r"(?:thousands?|lakhs?|lacs?|crores?|millions?|billions?|rupees?|paise|dollars?|dirhams?|pounds?|euros?|riyals?"
          r"|INR|USD|AED|GBP|EUR)")
_NUMBER_WORD = (r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
                r"|eighteen|nineteen|twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|crore|million"
                r"|half\s+an?|several|few|couple\s+of|dozen)")
_WORD_AMOUNT = re.compile(
    rf"\b{_NUMBER_WORD}(?:[\s-]+(?:and\s+(?:a\s+half\s+)?)?{_NUMBER_WORD})*(?:\s+and\s+a\s+half)?[\s-]+(?:of\s+)?{_UNITS}\b"
    r"|\ban?\s+(?:thousand|lakh|lac|crore|million|billion)\b", re.I)
_CLEAR = re.compile(
    r"\b(?:(?:fully|completely|entirely|totally|perfectly|all)\s+reconciled|everything\s+(?:is|was|has\s+been)?\s*(?:reconciled|reconciles|"
    r"correct|fine|in\s+order|ok|okay|accurate)|reconciles?\s+(?:fully|completely|perfectly)"
    r"|(?:no|zero)\s+(?:\w+\s+)?(?:issues|problems|errors|discrepancies|concerns|mistakes|irregularities)"
    r"|(?:books|accounts|records)\s+are\s+(?:clean|correct|in\s+order))\b", re.I)
_DONE = re.compile(
    r"\b(?:(?:has|have|had)\s+(?:(?:already|now|since|all|both|also|just)\s+)*(?:been\s+)?|(?:was|were|got)\s+"
    r"(?:(?:already|now|fully|duly|all|both|also)\s+)*|(?:is|are)\s+(?:(?:already|now|fully|duly|all)\s+)+|(?:we|you|they|company|business)\s+(?:already\s+)?)"
    r"(?:(?:fully|duly)\s+)?(?P<verb>paid|settled|remitted|deposited|cleared|filed|submitted|lodged)\b(?!\s+(?:late\s+)?fees?\b)", re.I)
_UNSURE = re.compile(
    r"\b(?:not|no|never|cannot|whether|if|until|once|unless|confirm|check|ask|verify|proof|unclear|unconfirmed|you\s+(?:said|told)|when|assum\w+)\b"
    r"|n['\u2019]t\b", re.I)
_PAID_RECORD = re.compile(r"bank|payment|receipt|(?<!un)paid|settle|withdraw|deposit|challan|remit|cash|credit|debit", re.I)
_STILL_OWED = re.compile(r"\b(?:unpaid|open|outstanding|payables?|receivables?|age?ing|trial\s+balance)\b", re.I)
_STILL_TO_PAY = re.compile(r"\bdue\b|upcoming|schedule|\bplan|budget|forecast|to\s+pay\b", re.I)
_FILED_RECORD = re.compile(r"return|filing|filed|challan|acknowledg|gstr|submission", re.I)
_STAFF_RECORD = re.compile(r"payroll|salar|wage", re.I)
_OWNER_SAID = re.compile(
    r"\b(?:you(?:['\u2019]ve|\s+have)?\s+(?:just\s+)?(?:said|say|told|mentioned|gave|give|stated|state|asked|ask|quoted|expect|expected|estimate"
    r"|estimated|suggested|wrote|named|plan|planned|want|proposed)|as\s+you\s+\w+|according\s+to\s+you|your\s+(?:own\s+)?(?:figure|number|estimate"
    r"|target|question|message|assumption|plan|budget|limit))\b", re.I)
RULE_DAY = re.compile(
    r"\b(?:(?:the\s+)?(?:day\s+(?P<day>\d{1,2})|(?P<nth>\d{1,2})(?:st|nd|rd|th)(?:\s+day)?|(?P<last>last)\s+day)\s+(?:of|in)\s+(?:the\s+)?"
    r"(?:(?:following|next|succeeding|subsequent)\s+month|month\s+(?:following|after))"
    r"|(?:within\s+)?(?P<after>\d{1,3})\s+days\s+(?:after|from|of)\s+(?:the\s+)?(?:end\s+of\s+(?:the\s+|each\s+)?)?(?P<unit>month|quarter)"
    r"(?:\s+ends?|[-\s]end)?)\b", re.I)
_DUE = re.compile(
    r"(?:\bdue\b|\bdeadline\b|\blast\s+(?:date|day)\b|\bno\s+later\s+than\b"
    r"|\b(?:pay|payable|paid\s+over|deposit\w*|remit\w*|file[ds]?|filing|reach|submit)\b.{0,60}\b(?:by|before)\b)[^\d]{0,40}$", re.I)
_ONLY_LINKS = re.compile(r"^(?:\W|\b(?:on|or|by|before|and|then|is|are|was|due|falls?|the|payable|no|later|than|i|e|that|it|which|to|be|paid)\b)*$", re.I)
# 'due by the end of August' or 'due next Friday' instead of the recorded day.
_LOOSE_DUE = re.compile(
    r"\b(?:due|payable|deadline|(?:pay|paid|file|filed|deposit|remit|submit)\b[^.;,]{0,40}\b(?:by|before))\b[^.;\d]{0,30}?"
    rf"(?P<when>\b(?:(?P<part>end\s+of|mid|middle\s+of|early|late|start\s+of|beginning\s+of)[\s-]+(?:the\s+month|(?P<m1>{_MONTH}))"
    rf"|(?:in|by|before|during)\s+(?P<m2>{_MONTH})|next\s+(?:week|month|(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
    r"|(?:this|coming|by|on)\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day))\b(?!\s+\d)", re.I)
_OWN_PLAN = re.compile(r"^\W*(?:(?:first|then|next|also|now|please)\W+)*(?:chase|call|ring|phone|email|remind|ask|check|review|follow\s+up|speak|visit|meet|look)\b|\b(?:I|we)(?:['\u2019](?:ll|d)|\s+(?:suggest|recommend|propose|would|will|can|could|plan|intend))\b|\blet['\u2019]?s\b", re.I)
_TOPICS = {
    "~tds": r"\btds\b|withh[eo]ld|withholding|salary[\s_]*tax|tax\s+(?:on|from)\s+(?:salar|wage)|deducted\s+at\s+source|tax\s+deducted",
    "~fund": r"provident|\be?pf\b|\bfund\b", "~ptax": r"profession(?:al)?[\s_]*tax",
    "~gst": r"\bgst|goods\s+and\s+services", "~vat": r"\bvat\b", "~esi": r"\besic?\b|state\s+insurance",
}
_COMMON_WORDS = """this that these those with from your their have been must will would should could last date month monthly quarterly
following next before after about which each into over then also than within still they them what when where paid payment payments deposit
deposits return returns filing filed statement statements reach government govt authority pays payable amount remit send submit
january february march april june july august september sept october november december company records show shows because
please late early days today year annual none"""
_COMMON = frozenset(_COMMON_WORDS.split())
_GENERIC_WORDS = """national office general global united state city india indian royal modern metro super first prime total cash bank
other staff sales north south east west central best great"""
_GENERIC_NAME = frozenset(_GENERIC_WORDS.split())


def sentences(text: str) -> list[tuple[int, str]]:
    found, start = [], 0
    for m in re.finditer(r"(?<=[.!?;])(?<!\bRs\.)(?<!\bNo\.)(?<!\.\w\.)\s+|\n+", text):
        if re.match(r"\d", text[m.end():]) and re.search(rf"\b(?:{'|'.join([*calendar.month_abbr[1:], 'Sept'])})\.$", text[:m.start()]):
            continue  # 'Sept. 7' is one date.
        found.append((start, text[start:m.start()]))
        start = m.end()
    return [*found, (start, text[start:])]


# --- Months -----------------------------------------------------------------------------------------------------------

class MonthRef(NamedTuple):
    start: int
    end: int
    months: frozenset[str]
    is_range: bool
    is_date: bool
    year_said: bool = True


def _index(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:]) - 1


def _month(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_refs(sentence: str, period: list[str]) -> list[MonthRef]:
    """Read the months a sentence names. A range such as 'July to September' covers every month in it."""
    single: list[MonthRef] = []
    for m in _MONTH_REF.finditer(sentence):
        if m["iso"]:
            month = m["iso"]
        else:
            number = next(i for i in range(1, 13) if calendar.month_name[i].startswith(m["name"][:3]))
            years = [int(m["year"])] if m["year"] else [int(period[-1][:4]) + step for step in (0, -1, 1)] if period else []
            if not years:
                continue
            options = [f"{y:04d}-{number:02d}" for y in years]
            month = next((o for o in options if o in period),
                         min(options, key=lambda o: abs(_index(o) - _index(period[-1])) if period else 0))
        single.append(MonthRef(m.start(), m.end(), frozenset({month}), False, bool(m["isoday"] or m["d1"] or m["d2"]), bool(m["iso"] or m["year"])))
    if period:
        for m in re.finditer(r"\bthe\s+(?:month\s+before|previous\s+month|prior\s+month)\b", sentence, re.I):
            single.append(MonthRef(m.start(), m.end(), frozenset({_month(_index(period[0]) - 1)}), False, False))
        for i, ref in enumerate(single):
            first, last = min(map(_index, ref.months)), _index(period[-1])
            if not ref.is_date and first < last and re.search(r"\bsince\s+(?:the\s+start\s+of\s+)?$", sentence[:ref.start], re.I):
                single[i] = MonthRef(ref.start, ref.end, frozenset(_month(n) for n in range(first, last + 1)), True, False, ref.year_said)
        single.sort(key=lambda r: r.start)
    joined: list[MonthRef] = []
    for ref in single:
        if joined:
            left = joined[-1]
            gap = sentence[left.end:ref.start]
            between = re.search(r"\bbetween\s+$", sentence[:left.start], re.I)
            if re.fullmatch(r"(?:['\u2019]s)?\s*(?:to|until|till|through|-|\u2013|\u2014)\s*(?:the\s+end\s+of\s+)?", gap, re.I) or (
                    between and re.fullmatch(r"\s+and\s+", gap)):
                first, last = min(map(_index, left.months)), max(map(_index, ref.months))
                if first <= last < first + 60:
                    joined[-1] = MonthRef(left.start, ref.end, frozenset(_month(i) for i in range(first, last + 1)), True, False, left.year_said or ref.year_said)
                    continue
            if re.fullmatch(r"\s*(?:,|,?\s*(?:and|or|&))\s*", gap) and left.is_date == ref.is_date:
                joined[-1] = MonthRef(left.start, ref.end, left.months | ref.months, left.is_range, ref.is_date, left.year_said or ref.year_said)
                continue
        joined.append(ref)
    return joined


def fit_years(refs: list[MonthRef], own: set[str], period: list[str]) -> list[MonthRef]:
    """Read 'December' as the December the rows are from, when the sentence gives no year and the reviewed period has no December."""
    def fitted(ref: MonthRef) -> MonthRef:
        if ref.year_said or ref.months & (own | set(period)):
            return ref
        moved = (frozenset(_month(_index(m) + 12 * years) for m in ref.months) for years in (-1, 1, -2, 2))
        return ref._replace(months=next((months for months in moved if months & own), ref.months))

    return [fitted(ref) for ref in refs]


# 'The July cheque' names a paper. The money may have moved in another month.
_DATED_THING = re.compile(
    r"(?:['\u2019]s)?\s+(?:\w+\s+)?(?:cheques?|checks?|bills?|invoices?|orders?|statements?|returns?|challans?|vouchers?|receipts?|payments?|instal+ments?|shipments?|deliver(?:y|ies)|dues)\b", re.I)


def month_is_sure(sentence: str, start: int, end: int, ref: MonthRef) -> bool:
    """True when the words tie the month to this amount, and not to another item of the sentence or to a paper named after a month."""
    if re.search(r"\b(?:in|for|during|throughout)\s+(?:the\s+month\s+of\s+|all\s+of\s+|late\s+|early\s+)?$", sentence[:ref.start], re.I):
        return True
    if _DATED_THING.match(sentence[ref.end:]):
        return False
    between = sentence[ref.end:start] if ref.end <= start else sentence[end:ref.start]
    return not _BOUNDARY.search(between) or not re.search(r"\d", between)


def attached_months(sentence: str, start: int, end: int, refs: list[MonthRef]) -> MonthRef | None:
    """Return the month beside an amount. A month that is only compared with, as in 'compared with August', does not count."""
    marks = [m for m in _BOUNDARY.finditer(sentence)
             if not any(r.start < m.end() and m.start() < r.end for r in refs) and not (start < m.end() and m.start() < end)]
    starts = [0, *(m.end() for m in marks)]
    # 'from July to September' is a period. 'from August' alone is a comparison.
    compares = [False, *(bool(m["compare"]) and not (m[0].casefold() == "from" and any(r.is_range and r.start - m.end() in (0, 1) for r in refs))
                         for m in marks)]

    def part(position: int) -> int:
        return bisect_right(starts, position) - 1

    own = part(start)
    here = [r for r in refs if part(r.start) == own]
    if here:
        return min(here, key=lambda r: r.start - end if r.start >= end else start - r.end + 0.5)
    bracketed = sentence[:start].rstrip().endswith("(")
    for ref in reversed([r for r in refs if part(r.start) < own]):
        if bracketed and part(ref.start) == own - 1:
            return ref  # 'in June (X) ... than in May (Y)'
        if not compares[part(ref.start)]:
            return ref
    after = next((r for r in refs if part(r.start) == own + 1), None)
    if after and not compares[own + 1] and re.fullmatch(
            r"\s*(?:(?:in|for|during|at\s+the\s+end\s+of)\s+)?", sentence[starts[own + 1]:after.start], re.I):
        return after
    return None


_THINGS = (r"(?:\w+\s+){0,2}(?:fees?|premiums?|plans?|budgets?|rates?|limits?|returns?|reports?|accounts|audit|leave|contracts?|filings?|statements?|deposits?"
           r"|subscriptions?|increments?|reviews?|licen[cs]es?|prices?|payments?|instalments?)\b")
_SPANS = (
    (12, r"\b(?:full|whole|entire)[\s-]+(?:(?:financial|calendar)\s+)?year\b"
         r"|\b(?:for|over|during|across)\s+(?:the|this|last)\s+(?:(?:financial|calendar)\s+)?year\b(?!\s+(?:to\s+date|so\s+far))"
         rf"|\b(?:annual|yearly)\b(?!\s+{_THINGS})"),
    (6, r"\bhalf[\s-]*(?:of\s+the\s+)?year\b|\b(?:first|second)\s+half\b(?!\s+of\s+(?:the\s+month|(?:" + "|".join(calendar.month_name[1:]) + r")\b))"),
    (3, r"\b(?:for|in|over|during|across)\s+(?:the|this|last)\s+(?:(?:full|whole|entire|last|past|previous)\s+)*quarter\b|\bQ[1-4]\b"
        rf"|\bquarterly\b(?!\s+{_THINGS})"),
    (2, r"\bthis\s+(?:financial\s+)?year\b|\byear[\s-]to[\s-]date\b|\bYTD\b"),
)
_COUNT_WORDS = {w: n for n, w in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), 1)}


def claimed_span(sentence: str) -> int:
    """Fewest months that words such as 'for the quarter', 'annual' or 'so far this year' can cover."""
    def claims(pattern: str) -> Iterable[re.Match[str]]:
        # 'not the full year' and 'part of the quarter' claim nothing.
        return (m for m in re.finditer(pattern, sentence, re.I) if not re.search(
            r"\b(?:not|part\s+of|before|until)\b[^,.;]{0,20}$|n['\u2019]t\b[^,.;]{0,20}$", sentence[:m.start()], re.I))

    for m in claims(r"\b(?:last|past|previous)\s+(\d{1,2}|" + "|".join(_COUNT_WORDS) + r")\s+months\b"):
        return int(m[1]) if m[1].isdigit() else _COUNT_WORDS[m[1].casefold()]
    return next((months for months, pattern in _SPANS if any(True for _ in claims(pattern))), 0)


def span_words(months: int) -> str:
    return {12: "the full year", 6: "the half year", 3: "the quarter", 2: "the year so far"}.get(months, f"{months} months")


def says_missing(sentence: str, missing: Iterable[str], refs: list[MonthRef]) -> bool:
    """True when every missing month is named by itself in a sentence that says it is not there."""
    alone = {m for r in refs if not r.is_range for m in r.months}
    return bool(_LACKING.search(sentence)) and set(missing) <= alone


def month_words(months: Iterable[str]) -> str:
    return ", ".join(f"{calendar.month_name[int(m[5:])]} {m[:4]}" for m in sorted(months))


# --- Sums -------------------------------------------------------------------------------------------------------------

_PLUS = re.compile(r"\bplus\b|\badded\s+to\b|(?<=\s)\+(?=\s)", re.I)
_LESS = re.compile(r"\b(?:less(?!\s+than)|minus|net\s+of|after\s+(?:deducting|subtracting|taking\s+off))\b|(?<=\s)[-\u2212](?=\s)", re.I)
_AND = re.compile(r"\band\b", re.I)
_ABOUT = r"\s*(?:to\s+)?(?:(?:a\s+total\s+of|about|around|only|just|roughly|exactly|in\s+all)\s+)*$"
_RESULT = re.compile(
    r"\b(?:comes?\s+to|came\s+to|makes?|making|made|leaves?|leaving|left|totals?|totalling|totalled|adds?\s+up\s+to|equals?|gives?|giving"
    r"|is|are|was|were|=)" + _ABOUT, re.I)
_TOTAL = re.compile(r"\b(?:come\s+to|came\s+to|total|totalled|totalling|add\s+up\s+to|together\s+(?:make|are|were))" + _ABOUT, re.I)
_MADE_OF = re.compile(r"(?:\b(?:made\s+up\s+of|which\s+is|being|that\s+is|i\.e\.|equals|consisting\s+of)|[=:(])[^\d,;]{0,40}$", re.I)


def sum_problems(sentence: str, amounts: list[Row]) -> list[str]:
    """Check sums written in words, such as 'A plus B comes to C' and 'A less B leaves C'."""
    found = []
    values = sorted((a for a in amounts if a["value"] is not None), key=lambda a: a["span"][0])
    gaps = [sentence[a["span"][1]:b["span"][0]] for a, b in zip(values, values[1:])]
    signs = [1 if _PLUS.search(g) and len(g) <= 90 else -1 if _LESS.search(g) and len(g) <= 90 else 0 for g in gaps]
    index = 0
    while index < len(gaps):
        first = index
        while index < len(gaps) and signs[index]:
            index += 1
        if index == first:
            index += 1
            continue
        parts = [(1, values[first]), *((signs[i], values[i + 1]) for i in range(first, index))]
        # A list closed by a bracket explains what stands before it. What follows the bracket is a new statement.
        if index < len(gaps) and _RESULT.search(gaps[index]) and ")" not in gaps[index] and not re.search(r";|\b(?:and|but|while)\b", gaps[index], re.I):
            found.append((parts, values[index + 1]))
        elif first and _MADE_OF.search(gaps[first - 1]) and not re.search(r"\b(?:versus|vs|against|but|while|compared)\b", gaps[first - 1], re.I):
            found.append((parts, values[first - 1]))
    # 'A and B come to C' adds up only when nothing else starts between B and the result.
    for i, gap in enumerate(gaps):
        if i and not any(signs[:i]) and _TOTAL.search(gap) and not re.search(r"[,;]|\b(?:and|but|while)\b", gap, re.I) and _AND.search(gaps[i - 1]):
            begin = i - 1
            while begin and re.fullmatch(r"[^.;]*,[^.;\d]*", gaps[begin - 1]) and not re.search(r"\b(?:and|but|while)\b", gaps[begin - 1], re.I):
                begin -= 1
            found.append(([(1, v) for v in values[begin:i + 1]], values[i + 1]))
    problems = []
    for parts, stated in found:
        total = sum((sign * a["value"] for sign, a in parts), Decimal(0))
        slack = sum((a.get("tolerance") or Decimal(0) for _, a in parts), stated.get("tolerance") or Decimal(0)) + Decimal("0.01") * len(parts)
        if abs(abs(total) - abs(stated["value"])) > slack:
            working = "".join((" less " if sign < 0 else " plus " if n else "") + a["raw"] for n, (sign, a) in enumerate(parts))
            problems.append(f"The sum does not add up: {working} is {total.normalize():,f}, not '{stated['raw']}'. Correct the figures or the words.")
    return problems


# --- Claims -----------------------------------------------------------------------------------------------------------

def accusation(text: str) -> str:
    for m in _ACCUSES.finditer(text):
        before = text[:m.start()]
        named = m[0].startswith("Shell") and re.search(r"[a-z,]\s+$", before)  # A supplier called Shell.
        warning = re.search(r"\b(?:watch\s+(?:out\s+)?for|beware\s+of|look\s+out\s+for|protect\s+\w+\s+(?:from|against))\s+(?:\w+\s+)?$", before, re.I)
        if not named and not warning:
            return m[0]
    return ""


def amounts_in_words(text: str) -> list[str]:
    # 'seven pounds of flour' is a weight.
    return list(dict.fromkeys(m[0] for m in _WORD_AMOUNT.finditer(text) if not (
        re.fullmatch(r"[a-z-]+\s+pounds", m[0], re.I) and re.match(r"\s+of\s+(?!tax|vat|rent|sales|pay|profit|cost|debt|cash|fee|bill|it\b|this\b|that\b|the\b)[a-z]", text[m.end():], re.I))))


def owner_said(sentence: str) -> bool:
    return bool(_OWNER_SAID.search(sentence))


def topics(text: str) -> set[str]:
    """Words that say which bill, tax or person a sentence is about. Common names for one tax count as the same."""
    text = re.sub(r"_", " ", text.casefold())
    found = {name for name, pattern in _TOPICS.items() if re.search(pattern, text)}
    found |= {m[0] for m in re.finditer(r"\b[a-z]{2,}-\d+[a-z]?\b", text)}
    return found | {w.rstrip("s")[:5] for w in re.findall(r"[a-z]{4,}", text) if w not in _COMMON and w.rstrip("s") not in {"fund", "due"}}


def _kinds(text: str) -> set[str]:
    return {name for name, pattern in (
        ("pay", r"\b(?:pay|deposit|remit)|[\u20b9$\u20ac\u00a3]|\d,\d{3}\b"), ("file", r"\b(?:return|statement|file|filing)\b|\breturns\b|\bstatements\b"),
        ("tax", r"(?<!professional )\btax|\btds\b")) if re.search(pattern, re.sub(r"_", " ", text.casefold()))}


def _proves(f: Row, filed: bool, about: set[str]) -> bool:
    """A bank, payment or filing record about the same tax. A list of what is due shows nothing paid."""
    record = f"{f.get('file', '')} {f.get('measure', '')}".replace("_", " ")
    if re.search(r"calendar", record, re.I) or _STILL_TO_PAY.search(str(f.get("file", "")).replace("_", " ")) or not (_FILED_RECORD if filed else _PAID_RECORD).search(record):
        return False
    # A list of open bills, or one balance for each account, shows what is owed. Only its own 'paid' column shows a payment.
    if not filed and not re.search(r"\b(?:paid|settled)\b", str(f.get("measure", "")).replace("_", " "), re.I) and (
            f.get("balances") or _STILL_OWED.search(str(f.get("file", "")).replace("_", " "))):
        return False
    named = {t for t in topics(f"{f.get('row_text', '')} {f['label']} {f.get('chosen_by', '')} {record}") if t.startswith("~")}
    return not about or bool(about & named)


def claim_problems(sentence: str, used: list[Row], elsewhere: Iterable[Row] = ()) -> list[Row]:
    """Refuse an all-clear, and refuse 'paid' or 'filed' unless a figure in the answer comes from such a record.

    'elsewhere' holds the figures of the whole answer. One of them about the same thing is enough, and the agent checks the match.
    """
    problems = []
    for m in _CLEAR.finditer(sentence):
        before = sentence[:m.start()]
        # 'No errors in the two bills' names what was looked at. 'No problems paying' is not about the records.
        looked_at = re.match(r"\s+(?:paying\b|in\s+(?:the|these|those)\s+(?:\d+|" + "|".join(_COUNT_WORDS) + r")\s+\w+)", sentence[m.end():], re.I)
        if not looked_at and not re.search(r"\b(?:not|cannot|never|whether|if|until|unless)\b|n['\u2019]t\b", before, re.I):
            problems.append({"kind": "unsupported_clearance", "raw": m[0], "detail":
                             f"'{m[0]}' says more than these figures show. Say what was compared with what, and what was not checked."})
    for m in _DONE.finditer(sentence):
        if _UNSURE.search(sentence[:m.end()]):
            continue
        filed = m["verb"].casefold() in {"filed", "submitted", "lodged"}
        about = {t for t in topics(sentence) if t.startswith("~")}
        backed = False
        for item in used:
            f = item["figure"]
            record = f"{f.get('file', '')} {f.get('measure', '')}"
            if _proves(f, filed, about):
                backed = True
            elif not filed and _STAFF_RECORD.search(record) and not about:
                # '21 staff were paid' and 'Asha was paid X' repeat the payroll record itself.
                near = m.start() - item["end"] if f["kind"] == "count" else item["start"] - m.end()
                cited = re.search(r"\b(?:according\s+to|(?:register|records?)\s+shows?)\b", sentence, re.I)
                backed = backed or 0 <= near <= 20 or bool(cited)
        shown = next((f for f in elsewhere if _proves(f, filed, about) and topics(sentence) & topics(f"{f.get('row_text', '')} {f['label']}")), None)
        if not backed and shown:
            problems.append({"kind": "shown_elsewhere", "raw": m[0], "detail":
                             f"'{m[0]}' has no record in its own sentence. Check that '{shown['label']}' ({shown.get('file', '')}) is the payment it speaks of."})
        elif not backed:
            record = "return or filing record" if filed else "bank or payment record"
            problems.append({"kind": "unsupported_status", "raw": m[0], "detail":
                             f"'{m[0]}' needs a figure from a {record} in the same sentence. Add that figure, or say that you have not seen proof."})
    return problems


# --- Dates ------------------------------------------------------------------------------------------------------------

def rule_date(m: re.Match[str], month: str) -> date | None:
    """Work out the date for a rule such as 'Day 20 of the following month' and the month it relates to."""
    index = _index(month)
    if m["after"]:
        if m["unit"].casefold() == "quarter":
            index += 2 - index % 3
        last = date(index // 12, index % 12 + 1, calendar.monthrange(index // 12, index % 12 + 1)[1])
        return last + timedelta(days=int(m["after"]))
    year, number = (index + 1) // 12, (index + 1) % 12 + 1
    length = calendar.monthrange(year, number)[1]
    day = length if m["last"] else int(m["day"] or m["nth"])
    return date(year, number, day) if 1 <= day <= length else None


class DueSource(NamedTuple):
    day: date
    text: str
    label: str
    is_calendar: bool
    is_due: bool = True
    before: bool = False  # Worked out for a month before the reviewed one.


def _score(about: set[str], kinds: set[str], source: DueSource) -> int:
    return 3 * len(about & topics(source.text)) + len(about & topics(source.label)) + len(kinds & _kinds(f"{source.text} {source.label}"))


_BEFORE = re.compile(r"\b(?:earlier|previous|prior|preceding|last|before|brought\s+forward|carried\s+over|overdue)\b", re.I)


def _contradicts(about: set[str], same: list[DueSource], sources: list[DueSource]) -> bool:
    """True when the date belongs to another tax, or a record that shares two words with the sentence gives another day."""
    if any(about & topics(f"{s.text} {s.label}") for s in same):
        return False
    return any(t.startswith("~") for t in about) or any(s.is_due and s.day != same[0].day and len(about & topics(s.text)) > 1 for s in sources)


def due_date_problems(text: str, found: list[tuple[int, int, date]], sources: list[DueSource], period_end: date,
                      official: Iterable[DueSource] = ()) -> list[Row]:
    """Every future or due date must come from a record, or from the country's own rule for that tax.

    A date that a record contradicts is refused. Whether the words describe the right row is for the agent to judge.
    """
    problems = []
    earlier = ""
    for offset, sentence in sentences(text):
        here = [(a - offset, b - offset, day) for a, b, day in found if offset <= a < offset + len(sentence)]
        problems.extend(_loose_due(sentence, [day for _, _, day in here], sources, period_end))
        for index, (start, end, day) in enumerate(here):
            is_due = bool(_DUE.search(sentence[:start]))
            if not is_due and (day <= period_end or _OWN_PLAN.search(sentence[:start])):
                continue
            raw = sentence[start:end]
            shown = f"{day.day} {calendar.month_name[day.month]} {day.year}"
            # A receipt or start date elsewhere in the records does not make a due date.
            same = [s for s in sources if s.day == day and (s.is_due or not is_due)]
            # The taxes named since the last date, or straight after this one when none is.
            taxes = next((t for part in (sentence[here[index - 1][1] if index else 0:start], sentence[end:])
                          if (t := {w for w in topics(part) if w.startswith("~")})), set())
            if taxes and any(s.day == day and taxes <= topics(f"{s.text} {s.label}") for s in official):
                continue
            if not same:
                if not owner_said(sentence):
                    problems.append({"kind": "due_date_without_source", "raw": raw, "day": day.isoformat(), **({"about": topics(sentence)} if is_due else {}), "detail":
                                     f"Due date '{raw}' is not in the records used. Add a figure that reads the date from the company's calendar or bill "
                                     "(\"from\", \"where\" and \"column\"). A cell such as 'Day 20 of the following month' is turned into its date. "
                                     "Or use \"rule\" from due_dates.py. If neither has it, say the date is not confirmed, or leave the date out."})
                continue
            before = sentence[here[index - 1][1] if index else 0:start]
            after = sentence[end:here[index + 1][0] if index + 1 < len(here) else len(sentence)]
            clause = re.split(r"[,;:]|\band\b|\bthen\b", before)[-1]
            windows = [after, before] if _ONLY_LINKS.match(clause) and re.search(r"[,;:]|\band\b|\bthen\b|^\W*\w*\W*$", before) else [before, after]
            # A date that opens its clause belongs to the words after it, unless those words name nothing.
            context = next((w for w in windows if topics(w) and any(_score(topics(w), set(), s) for s in sources)), sentence)
            if not any(topics(context) & topics(f"{s.text} {s.label}") for s in sources):
                context = f"{earlier} {sentence}"
            about, kinds = topics(context), _kinds(context)
            # The same calendar line gives this month's date too. Words such as 'the last period' show which one is meant.
            if any(s.before and about & topics(f"{s.text} {s.label}") for s in same) and _BEFORE.search(sentence):
                continue
            fits = any(about & topics(f"{s.text} {s.label}") for s in same)
            best = max(_score(about, kinds, s) for s in same)
            rivals = [s for s in sources if s.day != day and s.is_calendar] if any(s.is_calendar for s in same) else []
            rival = max(rivals, key=lambda s: _score(about, kinds, s), default=None)
            if rival and _score(about, kinds, rival) > best:
                # Two dates of one tax, such as the return and the payment. Which one is meant is for the agent to judge.
                problems.append({"kind": "date_beside_other_words" if fits and not any(s.before for s in same) else "due_date_for_something_else", "raw": raw, "detail":
                                 f"'{raw}' is recorded for '{same[0].text[:80]}'. The record that fits this sentence, '{rival.text[:80]}', gives "
                                 f"{rival.day.day} {calendar.month_name[rival.day.month]} {rival.day.year}, not {shown}."})
            elif not best or not fits and any(about & topics(s.text) for s in sources):
                other = _contradicts(about, same, sources)
                problems.append({"kind": "due_date_for_something_else" if other else "date_beside_other_words", "raw": raw, "detail":
                                 f"'{raw}' is recorded for '{same[0].text[:80]}'. Name that in the same sentence, or use the date recorded for what you mean."})
        earlier = sentence
    return problems


def _loose_due(sentence: str, exact: list[date], sources: list[DueSource], period_end: date) -> list[Row]:
    """'Due by the end of August' needs a recorded due date in those days."""
    m = _LOOSE_DUE.search(sentence)
    if not m or owner_said(sentence):
        return []
    name = m["m1"] or m["m2"]
    wanted = next((i for i in range(1, 13) if name and calendar.month_name[i].casefold().startswith(name.casefold()[:3])), 0)
    part = (m["part"] or "").casefold()
    first, last = (25, 31) if part.startswith(("end", "late")) else (11, 20) if part.startswith("mid") else (1, 10) if part else (1, 31)

    def agrees(day: date) -> bool:
        return bool(wanted) and day.month == wanted and first <= day.day <= last

    if any(agrees(day) for day in exact):
        return []
    fitting = [s for s in sources if s.is_due and topics(sentence) & topics(f"{s.text} {s.label}")]
    if any(agrees(s.day) for s in fitting) or wanted and wanted == period_end.month and not part:
        return []
    known = sorted({s.day for s in fitting if s.day > period_end})
    found = f" The records give {', '.join(f'{d.day} {calendar.month_name[d.month]} {d.year}' for d in known[:3])}." if known else ""
    return [{"kind": "due_date_without_source", "raw": m["when"], "detail":
             f"'{m['when']}' is not a recorded due date.{found} Give the exact date from the company's calendar or bill, or say it is not confirmed."}]


# --- Direction --------------------------------------------------------------------------------------------------------

_UP = (r"\b(?:rose|risen|rises?|rising|grew|grown|grows?|increas(?:e|es|ed|ing)|(?<!set )(?<!made )(?<!add )(?<!adds )(?<!added )(?<!follow )up(?!\s+to\b)"
       r"|higher|more\s+than|climbed|doubled|tripled|beat|exceed(?:s|ed)?|better\s+than)\b")
_DOWN = (r"\b(?:fell|fallen|falls?|falling|dropp?(?:s|ed|ing)?|decreas(?:e|es|ed|ing)|declin(?:e|es|ed|ing)|down(?!\s+payment)|lower|less\s+than|shrank|halved"
         r"|worse\s+than)\b")
_BASE = re.compile(r"\b(?:from|than|compared\s+(?:with|to)|against|versus|vs|beat|exceed(?:s|ed)?)\b", re.I)
# 'X, below the budget of Y' compares two amounts. 'X over the budget of Y' may give the size of the gap, so only a comma settles that.
_BESIDE = re.compile(r"^\s*(?P<comma>,?)\s*(?:(?:which|that|and|is|was|are|were|well|just|far|still|slightly|much)\s+)*"
                     r"(?:(?P<up>above|over|ahead\s+of|larger\s+than|bigger\s+than|greater\s+than)|(?P<down>below|under|short\s+of|smaller\s+than)|(?P<within>within))\b", re.I)
_TIMES = {"doubled": (Decimal("1.9"), Decimal("2.5")), "tripled": (Decimal("2.85"), Decimal("3.5")), "halved": (Decimal("0.4"), Decimal("0.55"))}


def _direction(words: str) -> int:
    """1 for up, -1 for down, 0 when the words say both, neither or a denial."""
    if re.search(r"\b(?:not|no|never)\b|n['\u2019]t\b", words, re.I):
        return 0
    return bool(re.search(_UP, words, re.I)) - bool(re.search(_DOWN, words, re.I))


def direction_problems(sentence: str, amounts: list[Row]) -> list[str]:
    """Compare rose, fell, higher, doubled, profit and loss with the figures beside them.

    Each amount has its span, value, raw text and kind. 'trend' is the sign of a later month less an earlier one,
    and 'result' is 1 for a profit and -1 for a loss.
    """
    found = []
    amounts = sorted(amounts, key=lambda a: a["span"][0])
    for a, b in zip(amounts, amounts[1:]):
        before = sentence[:a["span"][0]]
        before = re.split(r"[;:]|\b(?:but|while|whereas)\b", before[max((x["span"][1] for x in amounts if x["span"][1] <= a["span"][0]), default=0):])[-1]
        gap = sentence[a["span"][1]:b["span"][0]]
        if a["kind"] != b["kind"] or a["value"] is None or b["value"] is None or len(gap) > 90 or re.search(r";|\b(?:but|while|whereas)\b|,\s*(?:or|so)\b", gap):
            continue
        if re.search(r"\bby\s*$", gap, re.I):  # 'exceeds it by 3,000' gives the size of a gap, not a second level.
            continue
        if (m := _BESIDE.match(gap)) and not a.get("trend") and not b.get("trend") and min(a["value"], b["value"]) >= 0 and not re.search(r"\b(?:not|no|never)\b|n['\u2019]t\b", before, re.I):
            bad = a["value"] > b["value"] if m["within"] else a["value"] >= b["value"] if m["down"] else (
                a["value"] <= b["value"] and bool(m["comma"] or re.search(r"than", m["up"], re.I)))
            if bad:
                change = "is higher than" if a["value"] > b["value"] else "is lower than" if a["value"] < b["value"] else "equals"
                found.append(f"The words do not fit the amounts: {a['raw']} {change} {b['raw']}. Correct the direction or the figures.")
            continue
        if re.search(r"\bfrom\b[^.,;]{0,30}$", before, re.I) and re.search(r"\bto\b", gap, re.I):
            now, base, words = b, a, before + " " + gap
        elif _BASE.search(gap):
            now, base, words = a, b, before + " " + gap
        else:
            continue
        # 'Down 110 from 12,000' gives the size of the change and not the new amount.
        if a.get("trend") or b.get("trend"):
            continue
        new, old = now["value"], base["value"]
        if new < 0 and old < 0:
            new, old = -new, -old
        way = _direction(words)
        times = next((t for t in _TIMES if re.search(rf"\b{t}\b", words, re.I)), "")
        wrong = way and (new > old) - (new < old) != way
        if not wrong and times and old > 0:
            wrong = not _TIMES[times][0] <= new / old <= _TIMES[times][1]
        if wrong:
            change = "is higher than" if new > old else "is lower than" if new < old else "equals"
            found.append(f"The words do not fit the amounts: {now['raw']} {change} {base['raw']}. Correct the direction or the figures.")
    for a in amounts:
        start, end = a["span"]
        close = re.split(r"[.,;:]", sentence[:start])[-1][-45:]
        after = re.split(r"[.,;:]", sentence[end:])[0][:25]
        if a.get("trend"):
            way = _direction(re.split(r"\b(?:and|but|while)\b|\d", close)[-1]) or _direction(after)
            if way and way != a["trend"]:
                found.append(f"The words do not fit the change: '{a['raw']}' is {'an increase' if a['trend'] > 0 else 'a decrease'} on the earlier month.")
        if a.get("result"):
            told = [m[1].casefold() for m in re.finditer(r"\b(profit|surplus|loss|deficit)\b", close, re.I)
                    if not re.search(r"\b(?:no|not|or|avoid|than)\s+(?:a\s+)?$", close[:m.start()], re.I)
                    and not re.match(r"\s+(?:or|and|before)\b", close[m.end():], re.I)]
            if not told and (m := re.match(r"\s*(?:net\s+)?(profit|surplus|loss|deficit)\b", after, re.I)):
                told = [m[1].casefold()]
            if told and (told[-1] in {"profit", "surplus"}) != (a["result"] > 0):
                found.append(f"'{a['raw']}' is a {'profit' if a['result'] > 0 else 'loss'} in the records, but the sentence calls it a {told[-1]}.")
    return found


# --- Overall performance and standing rules ---------------------------------------------------------------------------

_OVERALL = re.compile(
    rf"\bhow(?:['\u2019]s|\s+(?:are|is|were|was|did|do|does|have|has))\s+(?:we|us|things|business|it|the\s+(?:business|company|month|year|quarter|shop|firm)"
    rf"|(?:my|our)\s+(?:business|company|shop|firm)|the\s+last\s+(?:\w+\s+)?(?:months?|quarter|year)|{_MONTH})\b[^?.!]{{0,25}}?"
    r"\b(?:doing|going|go|gone|do|done|perform\w*)\b(?!\s+(?:on|with|against|about|for\s+(?!the\s+(?:month|year|quarter))|in\s+(?!\w+\s*\?)))"
    r"|\bhow['\u2019]?s\s+(?:the\s+|my\s+)?business\b|\bhow\s+is\s+(?:the\s+|my\s+|our\s+)?business\s*\?"
    r"|\boverall\s+(?:performance|position)\b|\bare\s+we\s+(?:making|losing)\s+money\b|\bdid\s+we\s+(?:make|lose)\s+(?:any\s+|a\s+)?(?:money|profit|loss)\b", re.I)
_STANDING = re.compile(
    r"\bfrom\s+(?:now|here|today|this\s+(?:point|day|month|week))\s+on(?:wards?)?\b|\bfrom\s+(?:today|now)\s+onwards?\b|\bgoing\s+forward\b|\bin\s+future\b"
    r"|\bas\s+a\s+(?:standing\s+)?rule\b|\bremember\s+(?:that|this|to)\b|\b(?:always|never)\s+(?:take|keep|pay|show|use|ask|tell|include|leave|count|let|give|send|put|check)\b"
    r"|\b(?:every|each)\s+(?:month|week|time)\s+(?:when\s+)?I\s+ask\b|\b(?:whenever|every\s+time)\s+I\s+ask\b", re.I)
_CANNOT_TELL = re.compile(
    r"(?:\b(?:cannot|can\s?not|unable|not\s+(?:able|possible))\b|\bcan['\u2019]t\b)[^.\n]*\b(?:profit|loss)\b|\b(?:profit|loss)\b[^.\n]*\b(?:unknown|cannot|not\s+(?:possible|known|clear))\b", re.I)


def asks_overall(question: str) -> bool:
    return bool(_OVERALL.search(question))


def standing_words(question: str) -> str:
    return m[0] if (m := _STANDING.search(question)) else ""


def explains_no_profit(text: str) -> bool:
    return bool(_CANNOT_TELL.search(text))


# --- Numbers held in the owner's words or a record --------------------------------------------------------------------

_SPOKEN = re.compile(r"(?<![\w.,\u20b9$\u20ac\u00a3-])(\d{1,3}|" + "|".join(_COUNT_WORDS) + r")(?![\d.,]*\d)(?:[\s-]+([a-z]+))?", re.I)
QUOTED = re.compile(r"(?<![\w.,/\u20b9$\u20ac\u00a3-])(\d{1,3}(?:\.\d+)?)(?![\d.,/]*\d)(?:\s*(%|per\s?cent\b)|[\s-]+([a-z]{3,}))", re.I)
_SCALE_WORD = re.compile(rf"{_UNITS}|k|percent|cents?", re.I)


def small_numbers(text: str) -> set[Decimal]:
    """Whole numbers up to 366 that the owner used as a count, such as 'three days'. Amounts and percentages are left out."""
    found = set()
    for m in _SPOKEN.finditer(text):
        value = int(m[1]) if m[1].isdigit() else _COUNT_WORDS[m[1].casefold()]
        before = text[:m.start()]
        if value <= 366 and not (m[2] and _SCALE_WORD.fullmatch(m[2])) and not re.search(r"(?:\brs\.?|\b[A-Z]{3})\s*$", before) and text[m.end(1):m.end(1) + 1] != "%":
            found.add(Decimal(value))
    return found


def quoted_from(sentence: str, m: re.Match[str], source: str, *, shared: int) -> bool:
    """True when a source has the same number and unit, and its words are about the same thing as the sentence."""
    unit = "%" if m[2] else m[3].casefold().rstrip("s")
    for other in QUOTED.finditer(re.sub(r"\b(" + "|".join(_COUNT_WORDS) + r")(?=[\s-]+[a-z])", lambda w: str(_COUNT_WORDS[w[1].casefold()]), source, flags=re.I)):
        if Decimal(other[1]) == Decimal(m[1]) and ("%" if other[2] else other[3].casefold().rstrip("s")) == unit:
            return len((topics(sentence) & topics(source)) - {unit[:5]}) >= shared
    return False


# --- Names ------------------------------------------------------------------------------------------------------------

def label_words(label: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{3,}", label.casefold())}


def names_mentioned(text: str, names: Iterable[str]) -> list[str]:
    """People or companies named in the text, in order. A first name counts only when one record holder has it."""
    names = list(dict.fromkeys(names))
    firsts = [n.split()[0].casefold() for n in names]
    found = []
    for name, first in zip(names, firsts):
        words = name.split()
        forms = [re.escape(name), r"\s+".join(map(re.escape, words[:2]))]
        if len(first) >= 4 and first.isalpha() and firsts.count(first) == 1 and first not in _GENERIC_NAME:
            forms.append(re.escape(words[0]))
        if len(words) == 1 and (len(first) < 4 or first in _GENERIC_NAME):
            continue
        if m := re.search(rf"(?<!\w)(?:{'|'.join(forms)})(?!\w)", text):
            found.append((m.start(), name))
    return [name for _, name in sorted(found)]


def lists_names(text: str, names: list[str]) -> bool:
    """'Oak, Elm and Ash are owed X, Y and Z': the names stand together, so code cannot tell which amount is whose."""
    if len(names) < 2:
        return False
    first = [re.escape(n) + "|" + r"\s+".join(map(re.escape, n.split()[:2])) + "|" + re.escape(n.split()[0]) for n in names]
    return bool(re.search(rf"(?:{'|'.join(first)})\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)(?:{'|'.join(first)})(?!\w)", text))


def other_label(before: str, own: str, others: Iterable[str]) -> str:
    """Return another figure's name when the words directly before the amount are that name."""
    for label in others:
        words = re.findall(r"\w+", label)
        if not words or label_words(own) >= label_words(label):
            continue
        phrase = r"(?<!to )(?<!till )(?<!until )(?<!through )" + r"[\s_-]+".join(map(re.escape, words))
        if re.search(rf"(?<!\w){phrase}(?:\s+(?:to\s+pay|due|(?:for|in)\s+\w+))?(?:\s+(?:is|was|are|were|of|costs?|comes?\s+to|came\s+to|totals?|totalled"
                     rf"|stood\s+at|at))?\s*:?\s*(?:(?:about|around)\s+)?$", before, re.I):
            return label
    return ""


def share_problem(after: str, top: list[str], bottom: list[str]) -> str:
    """'X% of gross pay' must divide by gross pay."""
    m = re.match(r"\s*of\s+([^.,;:]{2,60})", after)
    if not m:
        return ""
    words = label_words(re.split(r"\b(?:and|but|while|is|was|are|were)\b", m[1])[0])
    over, under = words & label_words(" ".join(top)), words & label_words(" ".join(bottom))
    return m[1].strip() if over - under and not under - over else ""
