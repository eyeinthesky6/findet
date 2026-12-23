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
    r"(?P<compare>\b(?:compared\s+(?:with|to)|versus|vs\.?|against|than|(?:up|down)\s+from|from)(?=\W|$))"
    r"|(?<!\d),|,(?!\d)|[;:()\u2013\u2014]|\b(?:and|but|while|whereas|to)\b", re.I)
_LACKING = re.compile(r"\b(?:missing|no|not|none|without|excluding|except|only|leaves? out|left out|lacks?|don't|haven't)\b", re.I)
_ACCUSES = re.compile(
    r"\b(?:siphon(?:s|ed|ing)?|syphon(?:s|ed|ing)?|cook(?:s|ed|ing)?\s+(?:the|their|his|her|our|your|its)\s+(?:books|accounts|numbers)"
    r"|(?:fake|bogus|phoney|phony|sham)|shell\s+(?:compan(?:y|ies)|entit(?:y|ies)|firms?|vendors?|suppliers?)|misappropriat\w+"
    r"|launder(?:s|ed|ing)|swindl\w+|scam(?:s|med|ming|mers?)?|crooks?|dishonest(?:y|ly)?|ghost\s+(?:employees?|workers?|vendors?|suppliers?)"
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
_PAID_RECORD = re.compile(r"bank|payment|receipt|paid|settle|withdraw|deposit|challan|remit|cash|credit|debit", re.I)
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
_TOPICS = {
    "~tds": r"\btds\b|withh[eo]ld|withholding|salary[\s_]*tax|tax\s+(?:on|from)\s+(?:salar|wage)|deducted\s+at\s+source|tax\s+deducted",
    "~fund": r"provident|\be?pf\b|\bfund\b", "~ptax": r"profession(?:al)?[\s_]*tax",
    "~gst": r"\bgst|goods\s+and\s+services", "~vat": r"\bvat\b", "~esi": r"\besic?\b|state\s+insurance",
}
_COMMON_WORDS = """this that these those with from your their have been must will would should could last date month monthly quarterly
following next before after about which each into over then also than still they them what when where paid payment payments deposit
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
        single.append(MonthRef(m.start(), m.end(), frozenset({month}), False, bool(m["isoday"] or m["d1"] or m["d2"])))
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
                    joined[-1] = MonthRef(left.start, ref.end, frozenset(_month(i) for i in range(first, last + 1)), True, False)
                    continue
            if re.fullmatch(r"\s*(?:,|,?\s*(?:and|or|&))\s*", gap) and left.is_date == ref.is_date:
                joined[-1] = MonthRef(left.start, ref.end, left.months | ref.months, left.is_range, ref.is_date)
                continue
        joined.append(ref)
    return joined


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
    for ref in reversed([r for r in refs if part(r.start) < own]):
        if not compares[part(ref.start)]:
            return ref
    after = next((r for r in refs if part(r.start) == own + 1), None)
    if after and not compares[own + 1] and re.fullmatch(
            r"\s*(?:(?:in|for|during|at\s+the\s+end\s+of)\s+)?", sentence[starts[own + 1]:after.start], re.I):
        return after
    return None


def claimed_span(sentence: str) -> int:
    """Number of months claimed by 'for the quarter' or 'the full year'."""
    if re.search(r"\b(?:full|whole|entire)[\s-]+(?:financial\s+)?year\b", sentence, re.I):
        return 12
    return 3 if re.search(r"\b(?:for|in|over|during)\s+(?:the|this|last)\s+(?:(?:full|whole|entire)\s+)?quarter\b", sentence, re.I) else 0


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
        if index < len(gaps) and _RESULT.search(gaps[index]) and not re.search(r";|\b(?:and|but|while)\b", gaps[index], re.I):
            found.append((parts, values[index + 1]))
        elif first and _MADE_OF.search(gaps[first - 1]):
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
    return m[0] if (m := _ACCUSES.search(text)) else ""


def amounts_in_words(text: str) -> list[str]:
    return list(dict.fromkeys(m[0] for m in _WORD_AMOUNT.finditer(text)))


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


def claim_problems(sentence: str, used: list[Row]) -> list[Row]:
    """Refuse an all-clear, and refuse 'paid' or 'filed' unless a figure in the sentence comes from such a record."""
    problems = []
    for m in _CLEAR.finditer(sentence):
        before = sentence[:m.start()]
        if not re.search(r"\b(?:not|cannot|never|whether|if|until|unless)\b|n['\u2019]t\b", before, re.I):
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
            if re.search(r"calendar", record, re.I):
                continue
            if (_FILED_RECORD if filed else _PAID_RECORD).search(record.replace("_", " ")):
                named = {t for t in topics(f"{f.get('row_text', '')} {f['label']} {f.get('chosen_by', '')} {record}") if t.startswith("~")}
                backed = backed or not about or bool(about & named)
            elif not filed and _STAFF_RECORD.search(record) and not about:
                # '21 staff were paid' and 'Asha was paid X' repeat the payroll record itself.
                near = m.start() - item["end"] if f["kind"] == "count" else item["start"] - m.end()
                backed = backed or 0 <= near <= 20
        if not backed:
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


def _score(about: set[str], kinds: set[str], source: DueSource) -> int:
    return 3 * len(about & topics(source.text)) + len(about & topics(source.label)) + len(kinds & _kinds(f"{source.text} {source.label}"))


def due_date_problems(text: str, found: list[tuple[int, int, date]], sources: list[DueSource], period_end: date) -> list[Row]:
    """Every future or due date must come from a record about the same thing."""
    problems = []
    earlier = ""
    for offset, sentence in sentences(text):
        here = [(a - offset, b - offset, day) for a, b, day in found if offset <= a < offset + len(sentence)]
        for index, (start, end, day) in enumerate(here):
            if day <= period_end and not _DUE.search(sentence[:start]):
                continue
            raw = sentence[start:end]
            shown = f"{day.day} {calendar.month_name[day.month]} {day.year}"
            same = [s for s in sources if s.day == day]
            if not same:
                if not owner_said(sentence):
                    problems.append({"kind": "due_date_without_source", "raw": raw, "detail":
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
            fits = any(about & topics(f"{s.text} {s.label}") for s in same)
            best = max(_score(about, kinds, s) for s in same)
            rivals = [s for s in sources if s.day != day and s.is_calendar] if any(s.is_calendar for s in same) else []
            rival = max(rivals, key=lambda s: _score(about, kinds, s), default=None)
            if rival and _score(about, kinds, rival) > best:
                problems.append({"kind": "due_date_for_something_else", "raw": raw, "detail":
                                 f"'{raw}' is recorded for '{same[0].text[:80]}'. The record that fits this sentence, '{rival.text[:80]}', gives "
                                 f"{rival.day.day} {calendar.month_name[rival.day.month]} {rival.day.year}, not {shown}."})
            elif not best or not fits and any(about & topics(s.text) for s in sources):
                problems.append({"kind": "due_date_for_something_else", "raw": raw, "detail":
                                 f"'{raw}' is recorded for '{same[0].text[:80]}'. Name that in the same sentence, or use the date recorded for what you mean."})
        earlier = sentence
    return problems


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


def other_label(before: str, own: str, others: Iterable[str]) -> str:
    """Return another figure's name when the words directly before the amount are that name."""
    for label in others:
        words = re.findall(r"\w+", label)
        if not words or label_words(own) >= label_words(label):
            continue
        phrase = r"[\s_-]+".join(map(re.escape, words))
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
