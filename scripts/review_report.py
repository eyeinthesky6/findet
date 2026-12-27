#!/usr/bin/env python3
"""Deterministic pre-presentation review gate for FinDet deliverables.

Validates case integrity, anti-gap completeness, finding schema/citations,
exact Decimal parity between findings.json, Markdown report, and .xlsx workbook,
non-accusatory framing, coverage honesty, and optional draft summary grounding
using Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections.abc import Callable
from contextlib import nullcontext, suppress
from functools import wraps
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, ParamSpec
from zipfile import BadZipFile

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import (  # noqa: E402
    CaseError,
    _collect_strings,
    _compute_case_gaps,
    _ensure_case_exists,
    _load_tasks_doc,
    _read_jsonl,
    _validate_finding_payload,
    _verify_evidence_integrity,
    accusatory_term,
    append_journal_entry,
    case_feedback_history,
    evidence_retrieval_report_lines,
    case_taskboard_rows,
    case_turn,
    check_safe_private_dir,
    compute_supplier_credit,
    dir_lock,
    largest_active_impact_by_currency,
    latest_supplier_credit_entries,
    moved_case_file,
    outside_owner_words,
    payout_assessment_rows,
    payout_evidence_scope,
    read_case_correlations,
    read_json,
    report_output_path,
    resolve_prior_finance_case,
    settled_versions,
    render_case_feedback_log,
    render_case_taskboard,
    render_finding_review_note,
    render_payout_assessment,
    render_supplier_credit,
    supplier_credit_rows,
    superseded_payout_findings,
    utc_now,
    validate_common_cause_tests,
    refresh_report_helper,
)
from answer_figures import CHECK as ANSWER_FIGURES, UNSTATED, mask_record_references, review as review_figures  # noqa: E402
from checks.gst_reconcile import load_gstr2b_records  # noqa: E402
from checks.expense_heads import expense_head_workbook_rows  # noqa: E402
from export_excel import sanitize_excel_text  # noqa: E402
from finverify import verify_finding_against_sources  # noqa: E402
from statement_claims import check_claims, confirmed_columns  # noqa: E402
from transaction_claims import (  # noqa: E402
    GROUPED_NUMBER, fact_paragraphs, fact_scope, reviewed_lines, unverified_quantity, unverified_quantity_texts,
)
from answer_wording import accusation, amounts_in_words  # noqa: E402
from due_dates import rule_day_conflicts  # noqa: E402
from finmath import (  # noqa: E402
    CURRENCY_CODE_PATTERN,
    ENGINE_TAG,
    FinDataError,
    atomic_write_bytes,
    fmt_report_amount,
    iter_jsonl_lines,
    parse_decimal,
    read_csv_rows,
    read_text_auto,
    sha256_file,
    workspace_output_path,
    validate_unique_headers,
)
from security_guard import validate_safe_input_file  # noqa: E402
from jurisdictions import review_scope_match  # noqa: E402
from founder_report import (  # noqa: E402
    AUDIT_COVERAGE_END,
    AUDIT_COVERAGE_START,
    DEFAULT_QUEUE_LIMIT,
    OVERVIEW_END,
    OVERVIEW_START,
    audit_coverage_rows,
    common_cause_rows,
    latest_bank_close_runs,
    render_audit_coverage,
    render_common_causes,
    render_founder_overview,
)
from document_evidence import DOCUMENT_EXTENSIONS, normalized_excerpt, read_document_lines  # noqa: E402
from incidents import active_finding, has_independent_operational_sources  # noqa: E402
from map_table import _read_xlsx_rows  # noqa: E402

_REQUIRED_XLSX_SHEETS = ("Summary", "Findings", "Coverage_Gaps", "Task_Ledger")

_FALSE_CLEARANCE_CONDITIONAL_RE = re.compile(
    r"\b("
    r"all\s+clear|"
    r"100%\s+clean|"
    r"completely\s+clean|"
    r"everything\s+matches\s+perfectly|"
    r"fully\s+reconciled\s+with\s+no\s+gaps"
    r")\b",
    re.IGNORECASE,
)

_FALSE_CLEARANCE_ABSOLUTE_RE = re.compile(
    r"\b("
    r"no\s+issues\s+found|"
    r"zero\s+discrepancies|"
    r"nothing\s+wrong|"
    r"zero\s+issues\s+found"
    r")\b",
    re.IGNORECASE,
)

_NEGATED_DISCLAIMER_RE = re.compile(
    r"(?:"
    r"\bno\b|"
    r"\bnot(?:\s+an?)?\b|"
    r"\bnever(?:\s+(?:claim(?:ed)?|assert(?:ed)?|say))?\b|"
    r"\bwithout(?:\s+(?:claiming|asserting))?\b|"
    r"\bcannot(?:\s+(?:claim|assert))?\b|"
    r"\bcan't(?:\s+(?:claim|assert))?\b|"
    r"\bavoid(?:ing)?(?:\s+any)?\b"
    r")\s*['\"`“‘]?$",
    re.IGNORECASE,
)

_SCALE_FACTORS: dict[str, Decimal] = {
    "k": Decimal("1000"),
    "thousand": Decimal("1000"),
    "thousands": Decimal("1000"),
    "lac": Decimal("100000"),
    "lacs": Decimal("100000"),
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "cr": Decimal("10000000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
    "mn": Decimal("1000000"),
    "million": Decimal("1000000"),
    "millions": Decimal("1000000"),
    "bn": Decimal("1000000000"),
    "billion": Decimal("1000000000"),
    "billions": Decimal("1000000000"),
}

# A comma after the last digit is punctuation, so "₹40,404, professional tax" reads as 40,404.
_MONEY_NUMBER = r"([+-]?\d(?:[\d,]*\d)?(?:\.\d+)?(?:e[+-]?\d+)?)"

_CURRENCY_PREFIX_RE = re.compile(
    rf"(?:(?<![A-Za-z0-9_])(?P<code>{CURRENCY_CODE_PATTERN}|Rs\.?)\s*|(?<!\w)(?P<symbol>[₹$€£])\s*)"
    rf"{_MONEY_NUMBER}"
    r"(?:\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?|k\b))?",
    re.IGNORECASE,
)

_CURRENCY_SUFFIX_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_MONEY_NUMBER}"
    r"(?:\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?|k\b))?"
    rf"\s+(?P<code>{CURRENCY_CODE_PATTERN})\b",
    re.IGNORECASE,
)

_CITATION_EXT = r"\.(?:csv|tsv|xlsx|xlsm|xlsb|xls|ods|pdf|txt|md|eml|json|jsonl|ndjson)"
_ROW_LOCATOR = r"\d+\b|[a-z]+\[\d+\]\.[a-z]+\[\d+\]"
_CITATION_IN_TEXT_RE = re.compile(
    rf"`(?P<quoted_file>[^`\r\n]+{_CITATION_EXT}(?:#[^`\r\n]+)?):(?P<quoted_row>{_ROW_LOCATOR})`"
    rf"|\b(?P<file>[A-Za-z0-9_.-]+{_CITATION_EXT}(?:#[^:\s,;\)\]`\"']+)?):(?P<row>{_ROW_LOCATOR})",
    re.IGNORECASE,
)

_PURE_NUM_STR_RE = re.compile(r"^[+-]?\d[\d,]*(?:\.\d+)?$")


def calculations_outside_scope(
    manifest: dict[str, Any], journal: list[dict[str, Any]], *, statement_used: bool,
) -> list[str]:
    """Return the months behind recorded calculations when none is the reviewed month but its records are registered.

    Returns an empty list when a period is missing or is not a calendar month, because the comparison is then unknown.
    """
    meta = manifest.get("case_meta", {})
    month = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])(?:-\d{2})?")
    scope = str((meta.get("review_scope") or {}).get("period") or meta.get("period") or "").strip()
    periods = {ev["evidence_id"]: str(ev.get("period") or "").strip() for ev in manifest.get("evidence", [])}
    if not month.fullmatch(scope) or not any(month.fullmatch(p) and p[:7] == scope[:7] for p in periods.values()):
        return []
    used = [periods.get((entry.get("calculation") or {}).get("evidence_id"), "")
            for entry in journal if entry.get("action") == "analysis" and entry.get("calculation")]
    if statement_used:
        used.append(str(meta.get("statement_end") or ""))
    if not used or any(not month.fullmatch(p) or p[:7] == scope[:7] for p in used):
        return []
    return sorted({p[:7] for p in used})


def _add_issue(
    target: list[dict[str, Any]],
    kind: str,
    detail: str,
    **extra: Any,
) -> None:
    item: dict[str, Any] = {"kind": kind, "detail": detail}
    item.update(extra)
    target.append(item)


def _unused_changed_sources(
    rows: list[dict[str, Any]], manifest: dict[str, Any], figures_doc: dict[str, Any], used_ids: set[str], findings: list[dict[str, Any]],
    text: str, journal: list[dict[str, Any]],
) -> dict[str, str]:
    """Changed or missing sources that this exact answer and the case's findings do not use, with a note for each. No row is dropped silently."""
    latest = {str(ev["resolved_path"]): ev for ev in manifest["evidence"]}
    read = {str(Path(p).resolve()) for f in figures_doc["figures"] for p in (f.get("path"), f.get("currency_path"), f.get("document")) if p}
    # A working table made from an original rests on that original.
    made_from = [(str(Path(out).resolve()), {str(Path(p).resolve()) for p in _collect_strings(entry.get("inputs")) if Path(p).is_absolute()})
                 for entry in journal if isinstance(entry.get("outputs"), dict) and (out := entry["outputs"].get("out_file"))]
    while more := {p for out, sources in made_from if out in read for p in sources} - read:
        read |= more
    used = used_ids | {ev["evidence_id"] for path, ev in latest.items() if path in read}
    cited = (json.dumps(findings, default=str, ensure_ascii=False) + text).casefold()
    by_id = {ev["evidence_id"]: ev for ev in manifest["evidence"]}
    notes = {}
    for row in rows:
        if row["integrity"] == "ok" or row["evidence_id"] in used or json.dumps(row["filename"], ensure_ascii=False)[1:-1].casefold() in cited:
            continue
        note = ""
        if row["integrity"] != "superseded":
            state = "is missing" if row["integrity"] == "missing" else "has changed"
            note = f"{row['filename']} {state} since it was used for an earlier answer. This answer does not use it. Check it before you rely on it again."
        elif by_id[row["evidence_id"]]["superseded_by"] in used:
            note = f"{row['filename']} has a later version, and this answer uses that. Earlier answers from the older version need asking again."
        notes[row["evidence_id"]] = note
    return notes


def _norm_path_token(raw: str) -> str:
    return raw.strip().replace("\\", "/").lower()


def _format_indian_number(amount: str) -> str:
    """Apply lakh and crore grouping to an exact fixed-point amount."""
    sign = "-" if amount.startswith("-") else ""
    int_part, dot, dec_part = amount.removeprefix("-").partition(".")
    if len(int_part) <= 3:
        grouped = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        chunks: list[str] = []
        while len(rest) > 2:
            chunks.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            chunks.append(rest)
        grouped = ",".join(reversed(chunks)) + "," + last3
    return f"{sign}{grouped}{dot}{dec_part}"


def _format_variants_for_amount(currency: str, amount: Decimal) -> list[str]:
    """Return accepted currency-prefixed formatted forms for an exact Decimal."""
    ungrouped = fmt_report_amount(amount, currency)
    grouped = fmt_report_amount(amount, currency, grouped=True)
    indian = _format_indian_number(ungrouped)
    variants = [
        f"{currency} {grouped}",
        f"{currency} {indian}",
        f"{currency} {ungrouped}",
        f"{currency} {amount:f}",
        f"{currency} {amount:,f}",
    ]
    if amount == amount.to_integral_value():
        whole = int(amount)
        variants.append(f"{currency} {whole:,}")
        variants.append(f"{currency} {whole}")
    cur_up = currency.strip().upper()
    if cur_up == "INR":
        for sym in ("Rs.", "Rs", "₹"):
            variants.append(f"{sym} {grouped}")
            variants.append(f"{sym} {indian}")
            variants.append(f"{sym}{grouped}")
            variants.append(f"{sym}{indian}")
    # Preserve order while deduplicating
    seen: set[str] = set()
    out: list[str] = []
    for v in variants:
        vl = v.lower()
        if vl not in seen:
            seen.add(vl)
            out.append(v)
    return out


_TRAILING_SCALE_SUFFIX_RE = re.compile(
    r"^(?:\s*(?:k|m|b|bn|mn|cr|lakh|lakhs|crore|crores|thousand|thousands|million|millions|billion|billions)(?![a-z0-9]))"
)


def _contains_any_variant(haystack_lower: str, variants: list[str]) -> bool:
    for v in variants:
        vl = v.lower()
        pos = 0
        while True:
            idx = haystack_lower.find(vl, pos)
            if idx == -1:
                break
            if idx > 0 and vl and vl[0].isalnum():
                prev_ch = haystack_lower[idx - 1]
                if prev_ch.isalnum() or prev_ch == "_" or (vl[0].isdigit() and prev_ch in {".", ",", "-"}):
                    pos = idx + 1
                    continue
            end = idx + len(vl)
            if end < len(haystack_lower):
                nxt = haystack_lower[end]
                if nxt.isalnum() or nxt == "_":
                    pos = idx + 1
                    continue
                if nxt in {".", ","} and end + 1 < len(haystack_lower) and haystack_lower[end + 1].isdigit():
                    pos = idx + 1
                    continue
                if _TRAILING_SCALE_SUFFIX_RE.match(haystack_lower[end:]):
                    pos = idx + 1
                    continue
            return True
    return False


def _find_false_clearance_matches(text: str) -> list[str]:
    hits: list[str] = []
    for match in _FALSE_CLEARANCE_CONDITIONAL_RE.finditer(text):
        prefix = text[max(0, match.start() - 40) : match.start()]
        if _NEGATED_DISCLAIMER_RE.search(prefix):
            continue
        hits.append(match.group(0))
    for match in _FALSE_CLEARANCE_ABSOLUTE_RE.finditer(text):
        prefix = text[max(0, match.start() - 35) : match.start()]
        if re.search(r"\b(?:not|cannot|never)\s+(?:claim|say|assert|mean)\b\s*['\"`“‘]?$", prefix, re.IGNORECASE):
            continue
        hits.append(match.group(0))
    return hits


def _extract_monetary_mentions(text: str) -> list[dict[str, Any]]:
    """Extract currency-qualified monetary mentions and exact/scaled Decimal bounds."""
    mentions: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int]] = set()

    def _record(match: re.Match[str], num_str: str, scale_tok: str | None, currency: str) -> None:
        scale_key = (scale_tok or "").strip().lower()
        tolerance = Decimal("0")
        try:
            base = parse_decimal(num_str, "summary amount")
            val = base
            if scale_key:
                factor = _SCALE_FACTORS[scale_key]
                val = base * factor
                step = Decimal("1").scaleb(int(base.as_tuple().exponent)) * factor
                tolerance = step / Decimal("2")
        except (FinDataError, DecimalException):
            mentions.append({"span": match.span(), "raw": match.group(0).strip(), "currency": currency, "value": None})
            return
        mentions.append(
            {
                "span": match.span(),
                "raw": match.group(0).strip(),
                "currency": currency,
                "value": val,
                "scaled": bool(scale_key),
                "tolerance": tolerance,
            }
        )

    for m in _CURRENCY_PREFIX_RE.finditer(text):
        seen_spans.add((m.start(), m.end()))
        token = (m["code"] or m["symbol"]).upper()
        currency = {"₹": "INR", "RS.": "INR", "RS": "INR", "$": "USD", "€": "EUR", "£": "GBP"}.get(token, token)
        _record(m, m.group(3), m.group(4), currency)

    for m in _CURRENCY_SUFFIX_RE.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in seen_spans):
            continue
        seen_spans.add((m.start(), m.end()))
        _record(m, m.group(1), m.group(2), m["code"].upper())

    return mentions


_UNSTATED_AMOUNT_RE = re.compile(
    rf"(?<![\w/.,-])(?:({GROUPED_NUMBER})(?!,?\d)(?:\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?))?"
    r"|(\d+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?))(?![\w/-])", re.IGNORECASE)


def _unstated_currency_mentions(text: str, mentions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Read grouped amounts when the records state no currency. They still need a matching checked figure."""
    found = []
    for m in _UNSTATED_AMOUNT_RE.finditer(text):
        if any(item["span"][0] < m.end() and m.start() < item["span"][1] for item in mentions):
            continue
        # Reuse the normal reader with a stand-in code of the same rules, then restore the original position.
        read = _extract_monetary_mentions("INR " + m[0])[0]
        found.append({**read, "span": m.span(), "raw": m[0], "currency": UNSTATED})
    return sorted([*mentions, *found], key=lambda item: item["span"][0])


def _add_grounded_decimal(grounded: set[Decimal], val: Decimal) -> None:
    if val.is_finite():
        grounded.add(val)


def _collect_grounded_decimals(
    obj: Any, grounded: dict[str, set[Decimal]], currency: str = "", *, money_field: bool = False,
    scale: Decimal = Decimal("1"),
) -> None:
    if isinstance(obj, list):
        for item in obj:
            _collect_grounded_decimals(item, grounded, currency, money_field=money_field, scale=scale)
    elif isinstance(obj, dict):
        currency = str(obj.get("currency") or currency).upper()
        for field, value in obj.items():
            field = str(field)
            if re.fullmatch(r"[A-Z]{3}", field):
                _collect_grounded_decimals(value, grounded, field, money_field=True)
            else:
                amount_field = bool(re.search(
                    r"(?:accrual|amount|balance|burn|cash|cost|difference|ebitda|expense|impact|income|inflow|itc|loss|margin|outflow|payroll|profit|receipt|rent|returns|revenue|salary|sales|spend|tax|total|variance|wage)",
                    field,
                ))
                amount_field = amount_field and not re.search(r"(?:count|rows|pct|rate|weeks|days|ratio|_by_)", field)
                fld_scale = Decimal("0.01") if re.search(r"_(?:cents|paise)$", field, re.I) else Decimal("1")
                _collect_grounded_decimals(value, grounded, currency, money_field=amount_field, scale=fld_scale)
    elif currency and money_field and _PURE_NUM_STR_RE.fullmatch(str(obj).strip()):
        with suppress(InvalidOperation):
            _add_grounded_decimal(grounded.setdefault(currency, set()), Decimal(str(obj).replace(",", "")) * scale)


def _is_amount_grounded(mention: dict[str, Any], grounded: set[Decimal]) -> bool:
    val: Decimal | None = mention["value"]
    if val is None:
        return False
    if val in grounded:
        return True
    if -val in grounded:
        # Amounts grounded with the opposite sign convention (e.g. a loss
        # carried negative) still ground the cited magnitude.
        return True
    if mention["scaled"] and mention["tolerance"] > Decimal("0"):
        step: Decimal = mention["tolerance"] * 2
        for g in grounded:
            if (g / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step == val:
                return True
    return False


def _resolve_citation(file_ref: str, tracked: dict[str, set[Path]]) -> tuple[Path, str] | None:
    norm = _norm_path_token(file_ref)
    parts = file_ref.strip().split("#")
    for end in range(len(parts), 0, -1):
        key = norm if end == len(parts) else _norm_path_token("#".join(parts[:end]))
        if key in tracked:
            paths = tracked[key]
            return (next(iter(paths)), "#".join(parts[end:])) if len(paths) == 1 else None
    return None


def _read_citable_rows(path: Path, section: str) -> dict[str, set[str]] | None:
    suffix = path.suffix.lower()
    if suffix in DOCUMENT_EXTENSIONS:
        if suffix in {".pdf", ".eml"} and not section:
            return None  # Legacy citations without a page or body stay unverified.
        return {line: {normalized_excerpt(text)} for line, text in read_document_lines(path, section).items()}
    rows: list[tuple[str | int, Any]]
    if suffix in {".csv", ".tsv"}:
        text, _ = read_text_auto(path)
        rows = list(read_csv_rows(text, delimiter="\t" if suffix == ".tsv" else ","))
    elif suffix in {".jsonl", ".ndjson"}:
        text, _ = read_text_auto(path)
        rows = [(number, json.loads(line)) for number, line in iter_jsonl_lines(text)]
    elif suffix == ".json":
        text, _ = read_text_auto(path)
        doc = json.loads(text)
        if isinstance(doc, list):
            rows = list(enumerate(doc, 1))
        elif isinstance(doc, dict):
            rows = [(record["_source_row"], record) for record in load_gstr2b_records(path)]
        else:
            return {}
    elif suffix in {".xlsx", ".xlsm"}:
        sheets, _, sheet_rows = _read_xlsx_rows(path, sheet_name=section)
        if not section and len(sheets) > 1:
            return {}
        rows = list(sheet_rows)
    else:
        return None
    result = {}
    for index, record in rows:
        if isinstance(record, dict):
            fields = [value for field, value in record.items() if not field.startswith("_source")]
        elif isinstance(record, list):
            fields = record
        else:
            continue
        cells = {str(value).strip().casefold() for value in fields if value is not None and str(value).strip()}
        if cells:
            result[str(index)] = cells
    return result


def _read_citable_row_dicts(path: Path, section: str) -> dict[str, dict[str, Any]]:
    """Read structured column->value dicts keyed by citable row string for 5-dimension FinVerify checks."""
    suffix = path.suffix.lower()
    rows: list[tuple[str | int, Any]] = []
    if suffix in {".csv", ".tsv"}:
        text, _ = read_text_auto(path)
        raw_rows = list(read_csv_rows(text, delimiter="\t" if suffix == ".tsv" else ","))
        if raw_rows:
            headers = [str(h or "").strip() for h in raw_rows[0][1]]
            for idx, cells in raw_rows[1:]:
                rows.append((idx, {h: (cells[i] if i < len(cells) else "") for i, h in enumerate(headers) if h}))
    elif suffix in {".jsonl", ".ndjson"}:
        text, _ = read_text_auto(path)
        rows = [(number, json.loads(line)) for number, line in iter_jsonl_lines(text)]
    elif suffix == ".json":
        text, _ = read_text_auto(path)
        doc = json.loads(text)
        if isinstance(doc, list):
            rows = list(enumerate(doc, 1))
        elif isinstance(doc, dict):
            rows = [(record["_source_row"], record) for record in load_gstr2b_records(path)]
    elif suffix in {".xlsx", ".xlsm"}:
        sheets, _, sheet_rows = _read_xlsx_rows(path, sheet_name=section)
        if not section and len(sheets) > 1:
            return {}
        if sheet_rows:
            headers = [str(h or "").strip() for h in sheet_rows[0][1]]
            for idx, cells in sheet_rows[1:]:
                rows.append((idx, {h: (cells[i] if i < len(cells) else "") for i, h in enumerate(headers) if h}))
    return {str(index): dict(record) for index, record in rows if isinstance(record, dict)}


def _mask_checked_bank_references(
    text: str, closes: list[dict[str, Any]], tracked: dict[str, set[Path]], sources: dict[Path, tuple[str, str]]
) -> str:
    """Exclude only the referenced identifier span from numeric-claim checks."""
    if "bank entry" not in text.casefold():
        return text
    for close in closes:
        action = close["bank_close_review"].get("next_action") or {}
        for citation in action.get("citations", []):
            filename = citation.get("file", "")
            if not filename or filename not in text:
                continue
            source = _resolve_citation(filename, tracked)
            if source is None or source[0] not in sources:
                continue
            row = _read_citable_row_dicts(*source).get(str(citation.get("row")), {})
            ref = str(row.get("bank_ref") or "").strip()
            if not re.fullmatch(r"[\w./-]{1,128}", ref) or not any(c.isalpha() for c in ref):
                continue
            pattern = r"(?i:\bbank entry\s+)" + re.escape(ref) + r"(?=\s+in\s+" + re.escape(filename) + r"(?:[.,;]?(?:\s|$)))"
            text = re.sub(pattern, lambda m: " " * len(m[0]), text)
    return text


def _check_citation_row(
    reference: tuple[Path, str], row: str, record_id: str, cache: dict[tuple[Path, str], dict[str, set[str]] | None],
    *, excerpt: str = "",
) -> str:
    if row.isascii() and row.isdigit():
        if len(row) > 12 or int(row) < 1:
            return "invalid_citation_row"
        row = str(int(row))
    if reference not in cache:
        try:
            cache[reference] = _read_citable_rows(*reference)
        except (FinDataError, ValueError, OSError, BadZipFile, csv.Error):
            cache[reference] = {}
    available = cache[reference]
    if available is None:
        return "citation_locator_unverified" if row.isascii() and row.isdigit() else "invalid_citation_row"
    if row not in available:
        return "invalid_citation_row"
    if excerpt and normalized_excerpt(excerpt) not in available[row]:
        return "citation_excerpt_mismatch"
    if record_id and record_id != f"row-{row}" and record_id.casefold() not in available[row]:
        return "citation_record_mismatch"
    return ""


def _journaled_verified_amounts(
    checks: list[dict[str, Any]], tracked: dict[str, set[Path]],
) -> dict[tuple[str, str, Decimal], list[set[tuple[Path, str, str]]]]:
    amounts: dict[tuple[str, str, Decimal], list[set[tuple[Path, str, str]]]] = {}
    for check in checks:
        for candidate in check.get("findings", []):
            amount = candidate.get("excess_amount")
            if candidate.get("status") != "verified_discrepancy" or amount is None:
                continue
            try:
                key = (str(candidate["kind"]), str(candidate["currency"]).upper(), parse_decimal(amount))
            except (KeyError, TypeError, FinDataError):
                continue
            locations = {
                (*ref, str(citation["row"]).strip())
                for citation in candidate.get("citations", [])
                if citation.get("row") is not None
                and (ref := _resolve_citation(str(citation.get("file") or ""), tracked)) is not None
            }
            if locations:
                amounts.setdefault(key, []).append(locations)
    return amounts


def _review_payout_assessments(
    hypotheses: list[dict[str, Any]], findings: list[dict[str, Any]],
    manifest: dict[str, Any], journal: list[dict[str, Any]], checks: list[dict[str, Any]],
    report_text: str, errors: list[dict[str, Any]],
) -> list[list[str]]:
    latest = {entry["hypothesis_id"]: entry for entry in journal if entry.get("action") == "verify_payout_reassessment"}
    stored = {hypothesis["id"]: hypothesis for hypothesis in hypotheses if hypothesis.get("assessment")}
    verified = {doc["assessment"]["hypothesis_id"]: doc["assessment"] for doc in checks if doc.get("check") == "payout_reassessment" and doc.get("assessment")}
    evidence = payout_evidence_scope(manifest)
    live_findings = {finding["id"]: finding for finding in findings}
    for hypothesis_id in sorted(set(latest) | set(stored)):
        hypothesis = stored.get(hypothesis_id, {})
        assessment = hypothesis.get("assessment")
        if not assessment or hypothesis_id not in latest or assessment != verified.get(hypothesis_id):
            _add_issue(errors, "unverified_payout_assessment", f"Payout assessment '{hypothesis_id}' does not match a journaled check output.")
            continue
        if assessment["evidence_scope"] != evidence:
            _add_issue(errors, "stale_payout_assessment", f"Relevant case evidence changed for '{hypothesis_id}'. Run reassess-payout again.")
        if hypothesis["status"] != assessment["hypothesis_status"]:
            _add_issue(errors, "payout_hypothesis_drift", f"The hypothesis outcome for '{hypothesis_id}' differs from the verified assessment.")
        finding = live_findings.get(hypothesis_id.removeprefix("H-"))
        amount = assessment["amount"] if assessment["finding_status"] == "verified_discrepancy" else None
        currency = assessment["currency"] if amount is not None else None
        finding_matches = finding and (
            finding.get("check_kind"), finding.get("status"), finding.get("summary"), finding.get("citations"),
            finding.get("financial_impact"), finding.get("currency"), finding.get("hypothesis_ids"), finding.get("missing_evidence"),
            finding.get("evidence_confidence"),
        ) == (
            assessment["finding_kind"], assessment["finding_status"], assessment["summary"], assessment["citations"],
            amount, currency, [hypothesis_id], [assessment["next_evidence"]] if assessment["next_evidence"] else [],
            "high" if amount is not None else "low",
        )
        if (assessment["finding_kind"] is None and finding is not None) or (assessment["finding_kind"] and not finding_matches):
            _add_issue(errors, "payout_finding_drift", f"The active finding for '{hypothesis_id}' differs from the verified assessment.")
        if (assessment["hypothesis_status"] in {"supported", "refuted"}
                and superseded_payout_findings(assessment, findings, manifest)):
            _add_issue(errors, "superseded_bulk_payout_finding", f"An earlier single-payout finding remains active for '{hypothesis_id}'. Run reassess-payout again.")
    rows = payout_assessment_rows(list(stored.values()))
    actual_lines = [line for line in report_text.splitlines() if line.startswith("- **Payout reassessment `")]
    if actual_lines != [render_payout_assessment(row) for row in rows]:
        _add_issue(errors, "payout_report_drift", "Markdown payout reassessments differ from the case. Regenerate the report.")
    return rows


def _resolve_report_path(case_dir: Path, case_id: str, explicit_report: str | None) -> Path | None:
    if explicit_report:
        return Path(explicit_report).expanduser()
    default_md = case_dir / "reports" / f"{case_id}-report.md"
    if default_md.exists():
        return default_md
    reports_dir = case_dir / "reports"
    if reports_dir.is_dir():
        cands = sorted(reports_dir.glob("*.md"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        if cands:
            return cands[0]
    return default_md


def _resolve_xlsx_path(
    case_dir: Path,
    case_id: str,
    report_path: Path | None,
    explicit_xlsx: str | None,
) -> tuple[Path | None, bool]:
    if explicit_xlsx:
        return Path(explicit_xlsx).expanduser(), True
    if report_path is not None:
        sibling = report_path.with_suffix(".xlsx")
        if sibling.exists():
            return sibling, False
    default_xlsx = case_dir / "reports" / f"{case_id}-report.xlsx"
    if default_xlsx.exists():
        return default_xlsx, False
    return None, False


def _extract_finding_block(report_text: str, finding_id: str) -> str:
    """Return lines belonging to `### <finding_id>: ...` section when present."""
    marker = f"### {finding_id}:"
    idx = report_text.find(marker)
    if idx == -1:
        return ""
    next_h3 = report_text.find("\n### ", idx + len(marker))
    next_h2 = report_text.find("\n## ", idx + len(marker))
    ends = [pos for pos in (next_h3, next_h2) if pos != -1]
    end = min(ends) if ends else len(report_text)
    return report_text[idx:end]


def _extract_finding_table_rows(report_text: str, finding_id: str) -> list[str]:
    """Return Markdown table rows mentioning `` `<finding_id>` `` when present."""
    needle = f"`{finding_id}`"
    rows: list[str] = []
    for line in report_text.splitlines():
        s = line.strip()
        if s.startswith("|") and needle in s:
            rows.append(s)
    return rows


def _extract_aggregate_total_line(report_text: str) -> str:
    """Return Executive Checkpoint aggregate total line when present."""
    for line in report_text.splitlines():
        s = line.strip()
        if "largest active flagged amount by currency" in s.lower():
            return s
    return ""


def _source_quote_matches(line: str, mention: dict[str, Any], tracked: dict[str, set[Path]],
                          manifest: dict[str, Any]) -> bool | str:
    """A standalone transcription from a scoped original, never proof of a finding or total.

    Returns True on a valid match, False on a generic mismatch, or a non-empty str with the
    rejection reason when the evidence file exists but belongs to the wrong period (gate-02).
    """
    match = re.fullmatch(
        r"Source amount " + re.escape(mention["raw"]) +
        r" \[([A-Za-z0-9_.-]+\.(?:csv|tsv)):(\d+) \| ((?:[a-z]+_)*(?:amount|total|balance|value))\]",
        line.strip(),
    )
    if not match or mention.get("scaled") or mention.get("value") is None:
        return False
    name, number, field = match.groups()
    ref = _resolve_citation(name, tracked)
    scope = manifest.get("case_meta", {}).get("review_scope") or {}
    scope_period = scope.get("period", "")
    if not ref or scope.get("currency") != mention["currency"]:
        return False
    # Check if evidence is registered for this file; detect period mismatch explicitly.
    ev_period: str | None = None
    matched_ev = False
    for ev in manifest.get("evidence", []):
        if Path(ev["resolved_path"]) == ref[0]:
            if ev.get("period") == scope_period:
                matched_ev = True
                break
            ev_period = ev.get("period") or ev_period
    if not matched_ev:
        if ev_period and scope_period and ev_period != scope_period:
            return (f"Source citation rejected: evidence '{name}' belongs to period {ev_period!r}"
                    f" but the review scope is {scope_period!r}."
                    f" Register or cite evidence for period {scope_period!r} instead.")
        return False
    text, _ = read_text_auto(ref[0])
    rows = read_csv_rows(text, delimiter="\t" if name.endswith(".tsv") else ",")
    _, headers = next(rows, (0, []))
    try:
        validate_unique_headers(headers, name)
    except FinDataError:
        return False
    cells = next((cells for index, cells in rows if str(index) == number), [])
    if len(cells) != len(headers):
        return False
    row = dict(zip(headers, cells))
    if review_scope_match(row, scope) != "included":
        return False
    if any(row.get(key, "").strip().lower() not in ("", "1", "units", mention["currency"].lower())
           for key in ("unit", "units", "scale", "multiplier")):
        return False
    raw = row.get(field, "")
    return bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw)) and Decimal(raw) == mention["value"]


def _task_rows_match(expected: list[list[str]], actual: list[list[str]]) -> bool:
    """A spreadsheet reader may omit empty cells at the end of a row."""
    return len(expected) == len(actual) and all(
        len(row) <= len(want) and row + [""] * (len(want) - len(row)) == want
        for want, row in zip(expected, actual)
    )


_P = ParamSpec("_P")


def _one_answer_at_a_time(review: Callable[_P, dict[str, Any]]) -> Callable[_P, dict[str, Any]]:
    """Two chats may finish answers for the same case. The second waits, so neither sees the other's half-saved work."""
    @wraps(review)
    def run(*args: _P.args, **kwargs: _P.kwargs) -> dict[str, Any]:
        case = Path(str(kwargs.get("case_dir") or args[0])).expanduser().resolve()
        with case_turn(case) if kwargs.get("finish") and (case / "evidence-manifest.json").is_file() else nullcontext():
            return review(*args, **kwargs)
    return run


@_one_answer_at_a_time
def review_case_deliverables(
    *,
    case_dir: Path,
    report_path: str | None = None,
    xlsx_path: str | None = None,
    markdown_only: bool = False,
    summary_file: str | None = None,
    allow_open_tasks: bool = False,
    strict_evidence: bool = False,
    log_review: bool = True,
    finish: bool = False,
    earlier_problems: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run all deterministic pre-presentation checks against a FinDet case."""
    if markdown_only and xlsx_path is not None:
        raise CaseError("Choose either Markdown-only review or an explicit workbook.")
    resolved_case_dir = case_dir.expanduser().resolve()
    _ensure_case_exists(resolved_case_dir)
    draft_bytes = b""
    refresh_notice: str | None = None
    _pre_refresh_report_text = ""  # Populated before refresh; used for gap disclosure check.
    if finish:
        if not summary_file or not log_review or markdown_only or report_path or xlsx_path:
            raise CaseError("Use --finish with --summary-file working/answer.txt and the standard logged case review.")
        draft = workspace_output_path(summary_file, resolved_case_dir)
        if draft.parent != resolved_case_dir / "working" or draft.suffix.lower() != ".txt":
            raise CaseError("Keep the plain-text answer in this case's working folder.")
        validate_safe_input_file(draft, max_bytes=32768, allow_nul=False, error_cls=CaseError)
        draft_bytes = draft.read_bytes()
        if not draft_bytes.decode("utf-8-sig").strip():
            raise CaseError("Give the owner a useful answer before finishing.")
        summary_file = str(draft)
        initial = read_json(resolved_case_dir / "evidence-manifest.json")
        # Capture the pre-refresh report text so the gap-disclosure check
        # sees only evidence that was in the report BEFORE this finish run,
        # not evidence that the refresh will add.
        _pre_refresh_report = _resolve_report_path(resolved_case_dir, initial["case_id"], None)
        if _pre_refresh_report and _pre_refresh_report.is_file():
            with suppress(OSError, UnicodeDecodeError):
                _pre_refresh_report_text, _ = read_text_auto(_pre_refresh_report)
        with dir_lock(resolved_case_dir):
            refresh_notice = refresh_report_helper(resolved_case_dir, initial)

    # Problems a caller already found count as errors, so the review cannot pass around them.
    errors: list[dict[str, Any]] = list(earlier_problems or [])
    warnings: list[dict[str, Any]] = []
    if refresh_notice:
        _add_issue(warnings, "report_rebuilt_without_edit_check", refresh_notice)

    with dir_lock(resolved_case_dir):
        manifest = read_json(resolved_case_dir / "evidence-manifest.json")
        hyp_doc = read_json(resolved_case_dir / "hypotheses.json")
        find_doc = read_json(resolved_case_dir / "findings.json")
        feedback = case_feedback_history(resolved_case_dir, find_doc)
        case_id = str(manifest["case_id"])
        tasks_doc = _load_tasks_doc(resolved_case_dir, case_id)
        journal = _read_jsonl(resolved_case_dir / "investigation-log.jsonl")
        user_inputs = _read_jsonl(resolved_case_dir / "user-inputs.jsonl")
    integrity_rows = _verify_evidence_integrity(manifest)
    case_business = str(manifest.get("case_meta", {}).get("business") or "")

    gap_summary = _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
        user_inputs=user_inputs,
    )
    taskboard = case_taskboard_rows(tasks_doc.get("tasks", []), gap_summary["unmet_task_dependencies"])

    # Month binding: warn when later-period evidence is registered for an earlier-scoped review (gate month-binding)
    if finish:
        scope_period = str(
            (manifest.get("case_meta", {}).get("review_scope") or {}).get("period")
            or manifest.get("case_meta", {}).get("period") or ""
        ).strip()
        if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", scope_period):
            later_ev_periods = sorted({
                ev["period"] for ev in manifest.get("evidence", [])
                if ev.get("period") and re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", ev["period"])
                and ev["period"] > scope_period
            })
            if later_ev_periods:
                _add_issue(
                    warnings,
                    "evidence_period_mismatch",
                    f"Evidence for period(s) {', '.join(later_ev_periods)} is registered but the review scope is {scope_period!r}."
                    f" Confirm the answer uses only {scope_period!r} data, or update the review scope."
                    f" Run transaction_review.py --case-dir for the later period to generate scoped facts.",
                )

    resolved_report = _resolve_report_path(resolved_case_dir, case_id, report_path)
    report_location = str(resolved_report.resolve()) if resolved_report else None
    receipt: dict[str, Any] = next((
        item for item in reversed(journal) if item.get("action") in {"prepare_report", "generate_report"}
        and report_location and item.get("report_path") == report_location
    ), {})
    latest_map: dict[str, Any] = next((entry for entry in reversed(journal) if entry.get("action") == "verify_money-map"), {})
    map_outputs = latest_map.get("outputs", {})
    for name in ("out", "mermaid"):
        if filename := map_outputs.get(f"{name}_file"):
            path = Path(filename).resolve()
            valid = False
            if path.is_relative_to((resolved_case_dir / "working").resolve()) and path.is_file():
                with suppress(OSError):
                    valid = sha256_file(path) == map_outputs.get(f"{name}_sha256")
            if not valid:
                _add_issue(errors, "money_map_receipt_invalid", f"Saved money map file {path.name} differs from the case log. Regenerate it.")
    bank_runs = []
    for bank_check, keys in (
        ("bank-activity", ("statement_activity", "statement_balances", "next_evidence")),
        ("bank-patterns", ("bank_pattern_review",)),
        ("bank-register", ("cash_register_review",)),
        ("bank-review", ("bank_review_summary", "cash_register_source")),
    ):
        bank_outputs: dict[str, Any] = next(
            (entry.get("outputs", {}) for entry in reversed(journal) if entry.get("action") == f"verify_{bank_check}"), {},
        )
        if keys[0] in bank_outputs:
            bank_runs.append((bank_check, keys, bank_outputs))
    current_closes = latest_bank_close_runs(journal)
    bank_runs.extend(("bank-close", ("bank_close_review",), outputs) for outputs in current_closes)
    current_close_receipts = {(moved_case_file(resolved_case_dir, run["out_file"]).resolve(), run["out_sha256"]) for run in current_closes}
    for bank_check, keys, bank_outputs in bank_runs:
        path = moved_case_file(resolved_case_dir, bank_outputs["out_file"]).resolve()
        valid = False
        check_name = bank_check.replace("-", "_")
        if path.is_relative_to(resolved_case_dir) and path.is_file():
            with suppress(OSError, ValueError, KeyError, TypeError):
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() == bank_outputs.get("out_sha256"):
                    activity = json.loads(raw)
                    valid = activity["check"] == check_name and all(activity.get(key) == bank_outputs.get(key) for key in keys)
        if not valid:
            _add_issue(errors, f"{check_name}_receipt_invalid", f"Saved bank check file {path.name} differs from the case log. Rerun the bank check.")
        if bank_check == "bank-close" and bank_outputs["bank_close_review"].get("previous_close_verified"):
            previous = bank_outputs["bank_close_review"].get("previous_close_receipt", {})
            prior = Path(previous.get("path", ""))
            prior = (prior if previous.get("case_dir") else moved_case_file(resolved_case_dir, prior)).resolve()
            prior_valid = False
            with suppress(OSError, ValueError, CaseError):
                receipts = current_close_receipts
                source_case = resolved_case_dir
                if previous.get("case_dir"):
                    source_case = resolve_prior_finance_case(resolved_case_dir, previous["case_dir"], prior)
                    prior_runs = latest_bank_close_runs(_read_jsonl(source_case / "investigation-log.jsonl"))
                    receipts = {(Path(run["out_file"]).resolve(), run["out_sha256"]) for run in prior_runs}
                if (prior, previous.get("sha256")) in receipts and prior.is_relative_to(source_case) and prior.is_file():
                    prior_valid = sha256_file(prior) == previous.get("sha256")
            if not prior_valid:
                _add_issue(errors, "bank_close_previous_receipt_invalid",
                           f"The previous close {prior.name} changed or was superseded. Rerun the affected close using the latest verified receipt."
                           " If you re-ran the prior period close after adding evidence, re-run this period close to reference its latest receipt.")
    cash_register = next((outputs for check, _, outputs in bank_runs if check == "bank-register"), {})
    for consumer_name in ("bank-review", "cfo-cashflow"):
        latest_outputs: dict[str, Any] = next(
            (entry.get("outputs", {}) for entry in reversed(journal) if entry.get("action") == f"verify_{consumer_name}"), {},
        )
        register_source = latest_outputs.get("cash_register_source")
        if register_source and (register_source["path"], register_source["sha256"]) != (cash_register.get("out_file"), cash_register.get("out_sha256")):
            _add_issue(errors, "cash_register_consumer_stale", f"Rerun {consumer_name} with the latest cash register before presenting the report.")
    report_text = ""
    if resolved_report is None or not resolved_report.is_file():
        _add_issue(
            errors,
            "missing_report",
            f"Report Markdown file not found at '{resolved_report}'. Run case_manager.py report first.",
        )
    else:
        report_text, _ = read_text_auto(resolved_report)
        if not report_text.strip():
            _add_issue(errors, "missing_report", f"Report Markdown '{resolved_report}' is empty.")
        actual_retrievals = [line for line in report_text.splitlines() if line.startswith("- **Retrieval ")]
        if actual_retrievals != evidence_retrieval_report_lines(manifest):
            _add_issue(errors, "retrieval_report_drift", "The Markdown retrieval records differ from the case. Regenerate the report.")

    summary_text = ""
    reused_ids: list[str] = []
    fact_line_ids: dict[str, str] = {}
    output_bytes = draft_bytes
    resolved_summary: Path | None = None
    if summary_file:
        resolved_summary = Path(summary_file).expanduser().resolve()
        if not resolved_summary.is_file():
            _add_issue(
                errors,
                "missing_summary_file",
                f"Draft summary file not found at '{resolved_summary}'.",
            )
        else:
            if finish:
                summary_text = draft_bytes.decode("utf-8-sig")
            else:
                summary_text, _ = read_text_auto(resolved_summary)

    # For the gap disclosure check, use the pre-refresh report text when in --finish mode:
    # the refresh may have added newly-registered evidence to the report, which would
    # falsely satisfy the uninspected_evidence disclosure requirement.
    disclosure_report_text = _pre_refresh_report_text if (finish and _pre_refresh_report_text) else report_text
    disclosure_combined_lower = (disclosure_report_text + "\n" + summary_text).lower()

    # 1. Evidence SHA-256 integrity
    settled = settled_versions(manifest, journal, find_doc.get("findings", [])) if any(row["integrity"] == "superseded" for row in integrity_rows) else set()
    for row in integrity_rows:
        if row["integrity"] != "ok" and row["evidence_id"] not in settled:
            _add_issue(
                errors,
                "evidence_integrity",
                f"Evidence {row['evidence_id']} ({row['filename']}) has integrity status '{row['integrity']}'.",
                evidence_id=row["evidence_id"],
                filename=row["filename"],
                integrity=row["integrity"],
            )

    # 2. Anti-gap completeness
    _case_dir_arg = f"--case-dir {resolved_case_dir}"
    for gap in gap_summary["gaps"]:
        if gap["kind"] == "evidence_integrity_alert":
            continue
        if not allow_open_tasks or gap["kind"] == "payout_reassessment_incomplete":
            # Append a resolution command and an honest disclosure alternative to every gap message.
            _resolve_hint = ""
            _gap_kind = gap["kind"]
            if _gap_kind == "uninspected_evidence":
                # Find the evidence filename from the gap summary
                _ev_file = next(
                    (ev["filename"] for ev in gap_summary.get("uninspected_evidence", [])
                     if ev["evidence_id"] == gap["id"]), "")
                _ev_arg = f" --input <path-to/{_ev_file}>" if _ev_file else ""
                _resolve_hint = (
                    f" Run: transaction_review.py {_case_dir_arg}{_ev_arg} to analyze it."
                    f" Or pass --allow-open-tasks and add '{gap['id']}' to the report to disclose the gap."
                )
            elif _gap_kind in {"incomplete_task", "blocked_task", "task_needs_recheck"}:
                _resolve_hint = (
                    f" Complete the required owner action to close this task."
                    f" Or pass --allow-open-tasks and add '{gap['id']}' to the report to disclose the open state."
                )
            elif _gap_kind == "open_hypothesis":
                _resolve_hint = (
                    f" Verify the hypothesis against evidence to close it, or dismiss it with case_manager.py."
                    f" Or pass --allow-open-tasks and add '{gap['id']}' to the report to disclose it."
                )
            elif _gap_kind in {"untracked_follow_up", "untracked_request"}:
                _resolve_hint = (
                    f" Run: transaction_review.py {_case_dir_arg} --request-ref {gap['id']} to link it to a task."
                )
            elif _gap_kind == "payout_reassessment_incomplete":
                _resolve_hint = " Run: case_manager.py reassess-payout to complete the interrupted reassessment."
            _add_issue(
                errors,
                "unresolved_gap",
                gap["detail"] + _resolve_hint,
                gap_kind=gap["kind"],
                gap_id=gap["id"],
            )
        else:
            id_token = str(gap["id"]).lower()
            # Text matching buffer for filename disclosure check, not a secret
            extra_token = ""  # nosec B105
            if gap["kind"] == "uninspected_evidence":
                for ev in gap_summary.get("uninspected_evidence", []):
                    if ev["evidence_id"] == gap["id"]:
                        extra_token = str(ev["filename"]).lower()
                        break
            # Use the pre-refresh report text for disclosure: in --finish mode the report may have
            # been regenerated to include newly-registered evidence, which should not by itself
            # satisfy the disclosure requirement. For all gap types use the same haystack.
            # In --finish mode the Evidence Inventory table in the auto-generated report always
            # lists every registered evidence ID, so an ID match in the report alone cannot
            # constitute deliberate disclosure for uninspected_evidence gaps. Only the
            # agent-written summary text counts in that mode.
            if finish and gap["kind"] == "uninspected_evidence":
                summary_lower = summary_text.lower()
                disclosed_id = bool(
                    id_token and re.search(rf"(?<![a-z0-9_-]){re.escape(id_token)}(?![a-z0-9_-])", summary_lower)
                )
                disclosed_extra = bool(extra_token and extra_token in summary_lower)
            else:
                disclosed_id = bool(
                    id_token and re.search(rf"(?<![a-z0-9_-]){re.escape(id_token)}(?![a-z0-9_-])", disclosure_combined_lower)
                )
                disclosed_extra = bool(extra_token and extra_token in disclosure_combined_lower)
            disclosed = disclosed_id or disclosed_extra
            if disclosed:
                _add_issue(
                    warnings,
                    "disclosed_open_gap",
                    f"Disclosed open gap ({gap['kind']}): {gap['detail']}",
                    gap_kind=gap["kind"],
                    gap_id=gap["id"],
                )
            else:
                _add_issue(
                    errors,
                    "undisclosed_open_gap",
                    f"--allow-open-tasks specified, but gap '{gap['id']}' ({gap['detail']}) is not disclosed in report/summary."
                    f" Add '{gap['id']}' as a word in the report or summary text to disclose it.",
                    gap_kind=gap["kind"],
                    gap_id=gap["id"],
                )

    # Build tracked evidence & working file sets
    tracked: dict[str, set[Path]] = {}
    registered_sources: dict[Path, tuple[str, str]] = {}
    for ev in manifest.get("evidence", []):
        fname = str(ev.get("filename") or "").strip()
        rpath = str(ev.get("resolved_path") or "").strip()
        if rpath:
            path = Path(rpath)
            registered_sources[path] = (str(ev.get("source_owner") or "").strip().casefold(), str(ev.get("independence") or ""))
            for alias in (rpath, fname or path.name, f"{path.parent.name}/{path.name}"):
                tracked.setdefault(_norm_path_token(alias), set()).add(path)

    working_dir = resolved_case_dir / "working"
    working_json_docs: list[dict[str, Any]] = []
    journaled_checks: list[dict[str, Any]] = []
    journaled_analysis_docs: list[dict[str, Any]] = []
    output_hashes: dict[Path, str] = {}
    analysis_hashes: dict[Path, str] = {}
    for entry in journal:
        act = str(entry.get("action") or "").strip().lower()
        outputs = entry.get("outputs") or {}
        if isinstance(outputs, dict) and outputs.get("out_file") and outputs.get("out_sha256"):
            out_p = moved_case_file(resolved_case_dir, outputs["out_file"])
            if (strict_evidence or act == "verify_payout_reassessment") and act.startswith("verify_"):
                output_hashes[out_p] = outputs["out_sha256"]
            elif act in {"analyze", "analysis", "custom_check", "triage", "map_table", "map"}:
                analysis_hashes[out_p] = outputs["out_sha256"]
    if working_dir.is_dir():
        for wpath in sorted(working_dir.rglob("*")):
            if not wpath.is_file():
                continue
            for alias in (str(wpath.relative_to(resolved_case_dir)), str(wpath), wpath.name):
                tracked.setdefault(_norm_path_token(alias), set()).add(wpath)
            if wpath.suffix.lower() == ".json":
                try:
                    resolved_w = wpath.resolve()
                    known_digest = output_hashes.get(wpath) or output_hashes.get(resolved_w)
                    ana_digest = analysis_hashes.get(wpath) or analysis_hashes.get(resolved_w)
                    content = wpath.read_bytes() if (known_digest or ana_digest) else None
                    doc = json.loads(content, parse_float=Decimal) if content is not None else read_json(wpath)
                    if isinstance(doc, dict):
                        working_json_docs.append(doc)
                        if content is not None:
                            actual_digest = hashlib.sha256(content).hexdigest()
                            if known_digest and actual_digest == known_digest:
                                journaled_checks.append(doc)
                            if ana_digest and actual_digest == ana_digest:
                                journaled_analysis_docs.append(doc)
                except (CaseError, json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
                    _add_issue(
                        warnings,
                        "corrupt_working_json",
                        f"Could not parse working JSON '{wpath.name}': {exc}",
                        file=wpath.name,
                    )

    # 3. Validate findings.json schema & source citations + non-accusation
    raw_findings = find_doc.get("findings", [])
    payout_rows = _review_payout_assessments(hyp_doc.get("hypotheses", []), raw_findings, manifest, journal, journaled_checks, report_text, errors)
    credit_rows = supplier_credit_rows(manifest, journal, integrity_rows)
    for (scope, entry), credit_row in zip(sorted(latest_supplier_credit_entries(journal).items()), credit_rows, strict=True):
        if credit_row[4] == "needs_recheck":
            continue
        try:
            expected = compute_supplier_credit(manifest, scope, entry["assessment"]["as_of"])
        except (FinDataError, CaseError, OSError, ValueError) as exc:
            _add_issue(errors, "supplier_credit_replay_failed", f"Could not recheck supplier credit {scope[-1]}: {exc}")
        else:
            if entry["assessment"] != expected:
                _add_issue(errors, "supplier_credit_drift", f"Reassess supplier credit {scope[-1]}. Its case record differs from the source.")
    if [line for line in report_text.splitlines() if line.startswith("- **Supplier credit `")] != [
        render_supplier_credit(row) for row in credit_rows
    ]:
        _add_issue(errors, "supplier_credit_report_drift", "Supplier credit outcomes differ from the case. Regenerate the report.")
    validated_findings: list[dict[str, Any]] = []
    hypothesis_ids = {str(h["id"]) for h in hyp_doc.get("hypotheses", [])}
    citation_rows: dict[tuple[Path, str], dict[str, set[str]] | None] = {}
    citation_row_dicts: dict[tuple[Path, str], dict[str, dict[str, Any]]] = {}
    tested_hypotheses = []
    for hypothesis in hyp_doc.get("hypotheses", []):
        if "common_cause_tests" not in hypothesis:
            continue
        hid = hypothesis["id"]
        try:
            common_tests = validate_common_cause_tests(hypothesis["common_cause_tests"])
        except CaseError as exc:
            _add_issue(errors, "invalid_common_cause_tests", f"{hid}. {exc}", hypothesis_id=hid)
            continue
        tested_hypotheses.append({"id": hid, "common_cause_tests": common_tests})
        for test in common_tests:
            for citation in test["citations"]:
                source = _resolve_citation(citation["file"], tracked)
                if source is None or source[0] not in registered_sources or _check_citation_row(
                    source, str(citation["row"]), str(citation.get("record_id") or ""), citation_rows,
                    excerpt=str(citation.get("excerpt") or ""),
                ):
                    _add_issue(
                        errors, "invalid_common_cause_citation",
                        f"{hid} needs a verified original locator for {citation['file']}:{citation['row']}.",
                        hypothesis_id=hid,
                    )
    tested_causes = common_cause_rows(tested_hypotheses)
    journaled_amounts = _journaled_verified_amounts(journaled_checks, tracked)
    comparison_proofs: dict[tuple[str, str], list[set[tuple[Path, str, str]]]] = {}
    for check in journaled_checks:
        family = check.get("check")
        if family not in {"match", "operational-review"}:
            continue
        for candidate in check.get("findings", []):
            kind = str(candidate.get("kind") or "")
            citations = candidate.get("citations", [])
            if family == "match" and kind != "payment_before_agreed_due_date":
                continue
            if family == "operational-review" and (len(citations) != 2 or not all(item.get("excerpt") for item in citations)):
                continue
            locations = {
                (*ref, str(citation["row"]).strip())
                for citation in citations
                if citation.get("row") is not None
                and (ref := _resolve_citation(str(citation.get("file") or ""), tracked)) is not None
            }
            if len(locations) == 2 and isinstance(candidate.get("calculation"), str):
                comparison_proofs.setdefault((kind, candidate["calculation"]), []).append(locations)
    for idx, rf in enumerate(raw_findings):
        try:
            vf = _validate_finding_payload(rf)
            validated_findings.append(vf)
        except CaseError as exc:
            _add_issue(
                errors,
                "invalid_finding_schema",
                f"findings[{idx}] ({rf.get('id', '?')}): {exc}",
                finding_id=rf.get("id"),
            )
            continue

        fid = vf["id"]
        for request, proof, basis in (("cash", "balance_evidence", "balance_date"),
                                      ("payroll", "payroll_evidence", "register_sha256"),
                                      ("allocation", "allocation_evidence", "allocation_basis")):
            if vf.get(proof) and not any(
                entry.get("action") == f"match_{request}_request" and entry.get("finding_id") == fid
                and entry.get("review_scope") == vf.get("review_scope") and entry.get(basis) == vf.get(basis)
                and entry.get("outputs") == vf[proof] for entry in journal
            ):
                _add_issue(errors, f"{request}_request_proof_mismatch",
                           f"Evidence for the {request} request '{fid}' differs from the case history.", finding_id=fid)
        substantive = vf["status"] != "insufficient_evidence"
        if strict_evidence and substantive and not vf["hypothesis_ids"]:
            _add_issue(errors, "missing_hypothesis_link", f"Finding '{fid}' needs a linked case hypothesis.", finding_id=fid)
        for hid in vf["hypothesis_ids"]:
            if hid not in hypothesis_ids:
                _add_issue(errors, "unknown_hypothesis", f"Finding '{fid}' references missing hypothesis '{hid}'.", finding_id=fid)
        located_citations = set()
        primary_citations = vf.get("citations") or []
        resolution_citations = vf.get("resolution", {}).get("citations", [])
        resolution_locations = set()
        for cidx, cit in enumerate([*primary_citations, *resolution_citations]):
            cit_file = str(cit.get("file") or "").strip()
            reference = _resolve_citation(cit_file, tracked)
            if reference is None:
                _add_issue(
                    errors,
                    "untracked_citation_file",
                    f"Finding '{fid}' citation[{cidx}] references '{cit_file}', which is not in evidence-manifest or working/.",
                    finding_id=fid,
                    file=cit_file,
                )
                continue
            row_val = cit.get("row")
            if row_val is not None:
                row_str = str(row_val).strip()
                issue = _check_citation_row(
                    reference, row_str, str(cit.get("record_id") or "").strip(), citation_rows,
                    excerpt=str(cit.get("excerpt") or ""),
                )
                if issue:
                    _add_issue(
                        warnings if issue == "citation_locator_unverified" else errors,
                        issue,
                        f"Finding '{fid}' citation[{cidx}] could not be verified at {cit_file}:{row_val}.",
                        finding_id=fid,
                        file=cit_file,
                    )
                    continue
                if cidx < len(primary_citations):
                    located_citations.add((*reference, row_str))
                else:
                    resolution_locations.add((*reference, row_str))
        if vf.get("decision"):
            resolved = bool(vf.get("resolution"))
            decision_locations = resolution_locations if resolved else located_citations
            if resolved or vf["status"] != "insufficient_evidence" or vf["decision"].get("continuity_impact"):
                sources = {registered_sources.get(path, ("", "")) for path, _, _ in decision_locations}
                if not has_independent_operational_sources(sources):
                    _add_issue(errors, "operational_evidence_not_independent",
                               f"Decision '{fid}' requires cited records from distinct registered source owners, including independent operational proof.",
                               finding_id=fid)
        if strict_evidence and vf["status"] == "verified_discrepancy":
            if not located_citations:
                _add_issue(errors, "missing_located_evidence", f"Finding '{fid}' needs a verified source location.", finding_id=fid)
            elif vf["financial_impact"] is not None:
                amount_key = (str(vf.get("check_kind") or ""), vf["currency"], Decimal(vf["financial_impact"]))
                if not any(locations <= located_citations for locations in journaled_amounts.get(amount_key, [])):
                    _add_issue(
                        errors, "unverified_finding_amount",
                        f"Finding '{fid}' needs a journaled check output with the same source rows, amount and currency.",
                        finding_id=fid,
                    )
            if vf.get("check_kind") == "payment_before_agreed_due_date" and not any(
                locations <= located_citations
                for locations in comparison_proofs.get(("payment_before_agreed_due_date", vf["summary"]), [])
            ):
                _add_issue(errors, "unverified_payment_timing",
                           f"Finding '{fid}' needs a saved, journaled date comparison using the same invoice and payment rows.",
                           finding_id=fid)
        if vf.get("evidence_verification"):
            cited_dicts: list[dict[str, Any]] = []
            cited_cells: list[set[str]] = []
            all_prim_located = bool(primary_citations)
            for cit in primary_citations:
                ref = _resolve_citation(str(cit.get("file") or "").strip(), tracked)
                rval = cit.get("row")
                if ref is None or rval is None:
                    all_prim_located = False
                    continue
                rstr = str(rval).strip()
                if (*ref, rstr) not in located_citations:
                    all_prim_located = False
                    continue
                if ref not in citation_row_dicts:
                    try:
                        citation_row_dicts[ref] = _read_citable_row_dicts(*ref)
                    except (FinDataError, ValueError, OSError, BadZipFile, csv.Error):
                        citation_row_dicts[ref] = {}
                rdict = citation_row_dicts[ref].get(rstr)
                if rdict is not None:
                    cited_dicts.append(rdict)
                cset = (citation_rows.get(ref) or {}).get(rstr)
                if cset is not None:
                    cited_cells.append(cset)
            fv = verify_finding_against_sources(
                vf,
                cited_row_dicts=cited_dicts,
                cited_cell_sets=cited_cells,
                all_citations_located=all_prim_located,
            )
            if fv["verdict"] == "contradicted":
                _add_issue(
                    errors,
                    "evidence_verification_contradicted",
                    f"Finding '{fid}' failed 5-dimension evidence verification: {', '.join(fv['reasons'])}.",
                    finding_id=fid,
                    reasons=fv["reasons"],
                )
            elif fv["verdict"] == "insufficient_evidence" and vf["status"] != "insufficient_evidence":
                _add_issue(
                    errors,
                    "evidence_verification_abstain_required",
                    f"Finding '{fid}' has incomplete/unverified dimensions ({', '.join(fv['reasons'])}) and must abstain as insufficient_evidence.",
                    finding_id=fid,
                    reasons=fv["reasons"],
                )
            elif not fv["matches_recorded"]:
                _add_issue(
                    errors,
                    "evidence_verification_drift",
                    f"Finding '{fid}' evidence_verification outcomes differ from source recomputation ({fv['checks']}).",
                    finding_id=fid,
                )
        if strict_evidence and substantive and vf.get("decision") and any(c.get("excerpt") for c in primary_citations):
            comparison_key = (str(vf.get("check_kind") or ""), vf["summary"])
            if not any(locations <= located_citations for locations in comparison_proofs.get(comparison_key, [])):
                _add_issue(errors, "unverified_document_comparison",
                           f"Finding '{fid}' needs a saved, journaled comparison using the same original document lines.",
                           finding_id=fid)
        if strict_evidence and vf["status"] == "corroborated_suspicion":
            resolved_sources = {path for path, _, _ in located_citations}
            owners = {
                owner for path in resolved_sources
                for owner, label in [registered_sources.get(path, ("", ""))]
                if owner and label in {"internal_accounting", "independent_financial", "independent_operational"}
            }
            has_independent = any(
                registered_sources.get(path, ("", ""))[1] in {"independent_financial", "independent_operational"}
                for path in resolved_sources
            )
            if len(owners) < 2 or not has_independent:
                _add_issue(
                    errors, "corroboration_not_independent",
                    f"Finding '{fid}' needs located evidence from different source owners, including an independent source.",
                    finding_id=fid,
                )

    # 4. Report Markdown parity + non-accusation + totals check
    impact_by_currency = largest_active_impact_by_currency(validated_findings)

    if report_text.strip():
        if len(tested_causes) > 1 and render_common_causes(tested_causes) not in report_text:
            _add_issue(errors, "common_cause_report_drift", "The common explanations table differs from the case. Regenerate the report.")
        elif len(tested_causes) == 1 and "## Common explanations tested\n" in report_text:
            _add_issue(errors, "common_cause_report_drift", "The case has no recorded common-cause tests. Regenerate the report.")
        feedback_section = re.search(r"^## 8\. Local Feedback Log\n.*?(?=^## |\Z)", report_text, re.M | re.S)
        if (feedback or feedback_section) and (
            not feedback_section or feedback_section[0].strip() != render_case_feedback_log(feedback).strip()
        ):
            _add_issue(errors, "feedback_report_drift", "The Markdown feedback log differs from the current case. Regenerate the report.")
        if len(taskboard) > 1 and render_case_taskboard(taskboard) not in report_text:
            _add_issue(errors, "taskboard_report_drift", "The Markdown taskboard differs from the current case. Regenerate the report.")
        if (OVERVIEW_START in report_text or OVERVIEW_END in report_text
                or any(f.get("decision") or f.get("incident") for f in validated_findings)):
            queue = receipt.get("founder_queue") or {}
            overview = render_founder_overview(
                validated_findings, read_case_correlations(resolved_case_dir),
                limit=queue.get("limit", DEFAULT_QUEUE_LIMIT), focus_finding=queue.get("focus_finding", ""),
            )
            if overview not in report_text or report_text.count(OVERVIEW_START) != 1:
                _add_issue(errors, "founder_overview_drift", "The review queue or connection map differs from the current case. Regenerate the FinDet report.")
        if (
            receipt.get("audit_coverage") or AUDIT_COVERAGE_START in report_text or AUDIT_COVERAGE_END in report_text
        ) and (
            render_audit_coverage(journal) not in report_text
            or any(report_text.count(marker) != 1 for marker in (AUDIT_COVERAGE_START, AUDIT_COVERAGE_END))
        ):
            _add_issue(errors, "audit_coverage_drift", "The coverage table differs from the case log. Regenerate the FinDet report.")
        # Only the exact generated lines that repeat the owner's words or the names are left out. Keep every
        # narrative, altered header and additional line subject to review.
        acc_hit = accusatory_term(outside_owner_words(report_text, manifest.get("case_meta", {}), case_id, tasks_doc.get("tasks", []),
                                                      user_inputs, gap_summary["gaps"]), case_business)
        if acc_hit:
            _add_issue(
                errors,
                "accusatory_language",
                f"Report contains disallowed accusatory phrasing '{acc_hit}'.",
                term=acc_hit,
            )

        for vf in validated_findings:
            fid = vf["id"]
            fid_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(fid)}(?![A-Za-z0-9_-])")
            if not fid_re.search(report_text):
                _add_issue(
                    errors,
                    "missing_finding_in_report",
                    f"Finding '{fid}' from findings.json is missing in '{resolved_report.name if resolved_report else 'report'}'.",
                    finding_id=fid,
                )
                continue

            block = _extract_finding_block(report_text, fid)
            review_note = render_finding_review_note(vf)
            if (review_note and review_note not in block) or (not review_note and " | **Management review:** " in block):
                _add_issue(errors, "feedback_report_drift", f"Finding '{fid}' shows a different review decision. Regenerate the report.",
                           finding_id=fid)
            if vf.get("financial_impact") is not None and vf.get("currency"):
                cur = str(vf["currency"]).strip().upper()
                amt = Decimal(str(vf["financial_impact"]))
                variants = _format_variants_for_amount(cur, amt)
                table_rows = _extract_finding_table_rows(report_text, fid)
                impact_lines = [ln for ln in block.splitlines() if "quantified impact:" in ln.lower()] if block else []
                if impact_lines:
                    search_target = "\n".join(impact_lines).lower()
                elif block:
                    search_target = block.lower()
                elif table_rows:
                    search_target = "\n".join(table_rows).lower()
                else:
                    fid_lines = [ln for ln in report_text.splitlines() if fid_re.search(ln)]
                    search_target = "\n".join(fid_lines).lower()
                table_ok = all(_contains_any_variant(row.lower(), variants) for row in table_rows) if table_rows else True
                if (not search_target) or (not _contains_any_variant(search_target, variants)) or (not table_ok):
                    _add_issue(
                        errors,
                        "report_impact_mismatch",
                        f"Finding '{fid}' expected quantified impact {variants[0]} not found accurately in report.",
                        finding_id=fid,
                        expected=variants[0],
                    )

        agg_line = _extract_aggregate_total_line(report_text)
        agg_target = agg_line.lower()
        for cur, total in sorted(impact_by_currency.items()):
            tot_variants = _format_variants_for_amount(cur, total)
            if not _contains_any_variant(agg_target, tot_variants):
                _add_issue(
                    errors,
                    "report_total_mismatch",
                    f"Report is missing the largest active {cur} flagged amount {tot_variants[0]}.",
                    currency=cur,
                    expected=tot_variants[0],
                )

    # 5. Optional / present XLSX workbook parity
    resolved_xlsx = None
    xlsx_required = False
    if not markdown_only:
        if receipt.get("xlsx_status") == "pending":
            _add_issue(errors, "xlsx_export_incomplete", "The latest paired export did not finish. Regenerate the paired report or review Markdown alone.")
        elif not xlsx_path and receipt.get("xlsx_status") == "failed":
            _add_issue(errors, "xlsx_export_failed", "The latest paired export failed. Regenerate the workbook or review Markdown alone.")
        else:
            resolved_xlsx, xlsx_required = _resolve_xlsx_path(
                resolved_case_dir, case_id, resolved_report, xlsx_path or receipt.get("xlsx_path"),
            )
    if xlsx_required and (resolved_xlsx is None or not resolved_xlsx.is_file()):
        _add_issue(
            errors,
            "missing_xlsx",
            f"Requested Excel workbook not found at '{resolved_xlsx}'.",
        )
    elif resolved_xlsx is not None and resolved_xlsx.is_file():
        try:
            all_sheets, _, xlsx_rows = _read_xlsx_rows(resolved_xlsx, sheet_name="Findings")
            head_rows = expense_head_workbook_rows(resolved_case_dir, journal)
            if head_rows or "Expense_Heads" in all_sheets:
                actual_heads = []
                if "Expense_Heads" in all_sheets:
                    _, _, head_sheet = _read_xlsx_rows(resolved_xlsx, sheet_name="Expense_Heads")
                    actual_heads = [cells for _, cells in head_sheet]
                expected_heads = [[sanitize_excel_text(cell) for cell in row] for row in head_rows]
                if actual_heads != expected_heads:
                    _add_issue(errors, "expense_head_workbook_drift", "The workbook's expense heads differ from the saved check.")
            if len(tested_causes) > 1 or "Common_Causes" in all_sheets:
                actual_causes = []
                if "Common_Causes" in all_sheets:
                    _, _, cause_rows = _read_xlsx_rows(resolved_xlsx, sheet_name="Common_Causes")
                    actual_causes = [cells for _, cells in cause_rows]
                expected_causes = [[sanitize_excel_text(cell) for cell in row] for row in tested_causes]
                if actual_causes != expected_causes:
                    _add_issue(errors, "common_cause_xlsx_drift", "The workbook's common explanations differ from the case. Regenerate the workbook.")
            if receipt.get("audit_coverage") or "Audit_Coverage" in all_sheets:
                actual_coverage = []
                if "Audit_Coverage" in all_sheets:
                    _, _, coverage_sheet = _read_xlsx_rows(resolved_xlsx, sheet_name="Audit_Coverage")
                    actual_coverage = [cells for _, cells in coverage_sheet]
                expected_coverage = [[sanitize_excel_text(cell) for cell in row] for row in audit_coverage_rows(journal)]
                if actual_coverage != expected_coverage:
                    _add_issue(errors, "audit_coverage_xlsx_drift",
                               "The workbook coverage table differs from the case log. Regenerate the workbook.")
            if "Task_Ledger" in all_sheets:
                _, _, actual_tasks = _read_xlsx_rows(resolved_xlsx, sheet_name="Task_Ledger")
                expected_rows = [[sanitize_excel_text(cell) for cell in row] for row in taskboard]
                actual_rows = [cells for _, cells in actual_tasks]
                if (len(expected_rows) > 1 and not _task_rows_match(expected_rows, actual_rows)) or (
                    len(expected_rows) == 1 and len(actual_rows) > 1
                ):
                    _add_issue(errors, "taskboard_xlsx_drift", "The workbook taskboard differs from the current case. Regenerate the workbook.")
            if payout_rows:
                actual_payout_rows = []
                if "Payout_Review" in all_sheets:
                    _, _, payout_sheet = _read_xlsx_rows(resolved_xlsx, sheet_name="Payout_Review")
                    actual_payout_rows = [cells for _, cells in payout_sheet[1:]]
                if actual_payout_rows != payout_rows:
                    _add_issue(errors, "payout_xlsx_drift", "Workbook payout reassessments differ from the case. Regenerate the workbook.")
            if credit_rows or "Supplier_Credits" in all_sheets:
                actual_credit_rows = []
                if "Supplier_Credits" in all_sheets:
                    _, _, credit_sheet = _read_xlsx_rows(resolved_xlsx, sheet_name="Supplier_Credits")
                    actual_credit_rows = [(cells + [""] * 12)[:12] for _, cells in credit_sheet[1:]]
                if actual_credit_rows != credit_rows:
                    _add_issue(errors, "supplier_credit_xlsx_drift", "Workbook supplier credits differ from the case. Regenerate the workbook.")
            missing_sheets = [s for s in _REQUIRED_XLSX_SHEETS if s not in all_sheets]
            if missing_sheets:
                _add_issue(
                    errors,
                    "xlsx_missing_sheets",
                    f"Workbook '{resolved_xlsx.name}' is missing required sheets: {', '.join(missing_sheets)}.",
                )
            if not xlsx_rows:
                _add_issue(errors, "xlsx_parity_mismatch", f"Workbook '{resolved_xlsx.name}' Findings sheet is empty.")
            else:
                header = [c.strip() for c in xlsx_rows[0][1]]
                col_idx = {name: i for i, name in enumerate(header)}
                needed = ("Finding ID", "Status", "Currency", "Quantified Impact")
                if not all(n in col_idx for n in needed):
                    _add_issue(
                        errors,
                        "xlsx_parity_mismatch",
                        f"Workbook '{resolved_xlsx.name}' Findings header is missing required columns.",
                    )
                else:
                    sheet_map: dict[str, dict[str, str]] = {}
                    for rnum, cells in xlsx_rows[1:]:
                        if not any(c.strip() for c in cells):
                            continue
                        fid_cell = cells[col_idx["Finding ID"]].strip() if col_idx["Finding ID"] < len(cells) else ""
                        if not fid_cell:
                            continue
                        if fid_cell in sheet_map:
                            _add_issue(
                                errors,
                                "xlsx_parity_mismatch",
                                f"Workbook Findings sheet has duplicate row for '{fid_cell}' at row {rnum}.",
                                finding_id=fid_cell,
                            )
                            continue
                        resolution_col = col_idx.get("Operational Resolution Date", len(cells))
                        sheet_map[fid_cell] = {
                            "status": cells[col_idx["Status"]].strip() if col_idx["Status"] < len(cells) else "",
                            "currency": cells[col_idx["Currency"]].strip().upper() if col_idx["Currency"] < len(cells) else "",
                            "impact": cells[col_idx["Quantified Impact"]].strip()
                            if col_idx["Quantified Impact"] < len(cells)
                            else "",
                            "resolution_date": cells[resolution_col].strip() if resolution_col < len(cells) else "",
                        }

                    expected_ids = {vf["id"] for vf in validated_findings}
                    actual_ids = set(sheet_map.keys())
                    for missing_id in sorted(expected_ids - actual_ids):
                        _add_issue(
                            errors,
                            "xlsx_parity_mismatch",
                            f"Finding '{missing_id}' is missing from '{resolved_xlsx.name}' Findings sheet.",
                            finding_id=missing_id,
                        )
                    for extra_id in sorted(actual_ids - expected_ids):
                        _add_issue(
                            errors,
                            "xlsx_parity_mismatch",
                            f"Workbook '{resolved_xlsx.name}' contains unrecorded finding '{extra_id}'.",
                            finding_id=extra_id,
                        )

                    for vf in validated_findings:
                        fid = vf["id"]
                        if fid not in sheet_map:
                            continue
                        row_data = sheet_map[fid]
                        if row_data["status"] != vf["status"]:
                            _add_issue(
                                errors,
                                "xlsx_parity_mismatch",
                                f"Workbook '{fid}' status '{row_data['status']}' != findings.json '{vf['status']}'.",
                                finding_id=fid,
                            )
                        resolved_on = vf.get("resolution", {}).get("decision", {}).get("as_of", "")
                        if row_data["resolution_date"] != resolved_on:
                            _add_issue(errors, "xlsx_parity_mismatch",
                                       f"Workbook operational resolution for '{fid}' differs from findings.json.",
                                       finding_id=fid)
                        exp_cur = str(vf.get("currency") or "").strip().upper()
                        if row_data["currency"] != exp_cur:
                            _add_issue(
                                errors,
                                "xlsx_parity_mismatch",
                                f"Workbook '{fid}' currency '{row_data['currency']}' != findings.json '{exp_cur}'.",
                                finding_id=fid,
                            )
                        exp_imp = vf.get("financial_impact")
                        if exp_imp is None:
                            if row_data["impact"] != "":
                                _add_issue(
                                    errors,
                                    "xlsx_parity_mismatch",
                                    f"Workbook '{fid}' impact '{row_data['impact']}' != null in findings.json.",
                                    finding_id=fid,
                                )
                        else:
                            try:
                                sheet_dec = parse_decimal(row_data["impact"], field_name="xlsx_impact")
                                exp_dec = Decimal(str(exp_imp))
                                if sheet_dec != exp_dec:
                                    _add_issue(
                                        errors,
                                        "xlsx_parity_mismatch",
                                        f"Workbook '{fid}' impact {sheet_dec} != findings.json {exp_dec}.",
                                        finding_id=fid,
                                    )
                            except (FinDataError, InvalidOperation, ValueError):
                                _add_issue(
                                    errors,
                                    "xlsx_parity_mismatch",
                                    f"Workbook '{fid}' impact '{row_data['impact']}' is not a valid Decimal matching {exp_imp}.",
                                    finding_id=fid,
                                )
        except (FinDataError, OSError, KeyError, ValueError) as exc:
            _add_issue(
                errors,
                "xlsx_parity_mismatch",
                f"Failed to read/verify workbook '{resolved_xlsx}': {exc}",
            )

    # 6. Coverage honesty check (prevent false 'all clear' claims when limits exist)
    has_operational = any(r.get("independence") == "independent_operational" for r in integrity_rows)
    has_insufficient = any(
        active_finding(vf) and (vf["status"] == "insufficient_evidence" or bool(vf.get("missing_evidence")))
        for vf in validated_findings
    )
    has_ev_gaps = any(bool(r.get("coverage_gaps")) for r in integrity_rows)
    has_working_lims = any(
        isinstance(doc.get("coverage_limitations"), (list, str)) and bool(doc.get("coverage_limitations"))
        for doc in working_json_docs
    )
    has_coverage_limits = has_insufficient or has_ev_gaps or has_working_lims or (not has_operational) or (gap_summary["gap_count"] > 0)

    if has_coverage_limits:
        for label, txt in (("report", report_text), ("summary", summary_text)):
            if not txt.strip():
                continue
            for phrase in _find_false_clearance_matches(txt):
                _add_issue(
                    errors,
                    "false_clearance_with_gaps",
                    f"Disallowed false-clearance phrasing '{phrase}' in {label} while coverage gaps or missing operational proof exist.",
                    location=label,
                    phrase=phrase,
                )

    # 7. Draft summary number grounding & citation grounding (--summary-file)
    summary_amounts_checked = 0
    transaction_count = 0
    summary_citations_checked = 0
    comparison_count = 0
    mentions: list[dict[str, Any]] = []
    if resolved_summary is not None and resolved_summary.is_file():
        accusing = accusatory_term(summary_text, case_business) or accusation(summary_text)
        if accusing:
            _add_issue(
                errors,
                "accusatory_language",
                f"Draft summary contains disallowed accusatory phrasing '{accusing}'. Describe what the records show and what to check.",
                location="summary",
                term=accusing,
            )
        if in_words := amounts_in_words(summary_text):
            _add_issue(errors, "amount_in_words", f"Write amounts as figures with a source, not in words: {'; '.join(in_words[:8])}.")

        grounded_decimals: dict[str, set[Decimal]] = {}
        _collect_grounded_decimals(validated_findings, grounded_decimals)
        for credit_row in credit_rows:
            for amount in credit_row[6:10]:
                if amount:
                    _add_grounded_decimal(grounded_decimals.setdefault(credit_row[5], set()), Decimal(amount))
        for cur, total in impact_by_currency.items():
            _add_grounded_decimal(grounded_decimals.setdefault(cur, set()), total)
        case_currency = str((manifest.get("case_meta", {}).get("review_scope") or {}).get("currency") or "").upper()
        for wdoc in working_json_docs:
            _collect_grounded_decimals(
                {key: value for key, value in wdoc.items() if key != "parameters"},
                grounded_decimals,
                currency=case_currency,
            )
        amounts_by_finding: dict[str, dict[str, set[Decimal]]] = {}
        for finding in validated_findings:
            amounts: dict[str, set[Decimal]] = {}
            _collect_grounded_decimals(finding, amounts)
            amounts_by_finding[finding["id"]] = amounts

        try:
            if "{{fact:" in summary_text and not finish:
                raise FinDataError("Use --finish to render scoped fact references.")
            rendered, prose, reused_ids = fact_paragraphs(resolved_case_dir, summary_text, manifest, journal,
                                                         bindings=fact_line_ids)
            if reused_ids:
                output_bytes = rendered.encode("utf8")
                if len(output_bytes) > 32768:
                    raise FinDataError("Shorten the answer or select fewer facts.")
                summary_text, transaction_count = prose, len(reused_ids)
            else:
                summary_text, transaction_count = reviewed_lines(summary_text, manifest, journal)
        except (OSError, ValueError, KeyError, TypeError, FinDataError, DecimalException) as exc:
            _add_issue(errors, "transaction_claim_mismatch", str(exc))
        mentions = _extract_monetary_mentions(summary_text)
        # The figures saved for this exact answer. An edited or unlogged copy never supports an amount.
        draft_digest = hashlib.sha256(draft_bytes).hexdigest() if finish else ""
        saved_figures = [doc for doc in working_json_docs if doc.get("check") == ANSWER_FIGURES]
        if edited := [doc for doc in saved_figures if doc not in journaled_analysis_docs]:
            requests: list[dict[str, Any]] = [doc["request"] if isinstance(doc.get("request"), dict) else {} for doc in edited[:3]]
            asked = "; ".join(f"'{str(request.get('question') or 'not readable')[:120]}'" for request in requests)
            _add_issue(errors, "figures_changed", f"A saved figures file was edited after it was checked. Run quick_answer.py again for the question {asked}.")
        # Two questions can have the same answer text. The latest run says which question this one belongs to.
        saved_run: dict[str, Any] = next((e for e in reversed(journal) if e.get("tool") == "quick_answer.py"
                                          and e.get("answer_hash") == draft_digest and isinstance(e.get("owner_question"), dict)), {})
        if finish and saved_run.get("review_ready") is False:
            _add_issue(errors, "review_incomplete", "The review is unfinished. Continue review.remaining in references/full-review.md. "
                       "If only blockers remain, state the missing evidence and next owner. Do not repeat an unchanged request.")
        asked_last = saved_run["owner_question"].get("question") if saved_run else None
        figures_doc = next((doc for doc in saved_figures if doc in journaled_analysis_docs
                            and doc.get("answer_sha256") == draft_digest and doc["request"]["question"] == asked_last), None)
        figures_text = ""
        if figures_doc is not None:
            grounded_decimals = {}
            _collect_grounded_decimals(figures_doc["figures_by_kind"], grounded_decimals, currency=figures_doc["currency"])
            if figures_doc["currency"] == UNSTATED:
                mentions = _unstated_currency_mentions(summary_text, mentions)
            try:
                figure_issues, figures_text = review_figures(figures_doc, manifest, summary_text, mentions)
            except (OSError, ValueError, KeyError, TypeError, FinDataError, DecimalException) as exc:
                figure_issues = [{"kind": "figures_changed", "detail": f"The figures could not be recalculated: {exc}"}]
            known_details = {e["detail"] for e in errors}
            errors.extend(issue for issue in figure_issues if not issue.get("advice") and issue["detail"] not in known_details)
            warnings.extend(issue for issue in figure_issues if issue.get("advice"))
        summary_amounts_checked = len(mentions)
        cit_matches = list(_CITATION_IN_TEXT_RE.finditer(summary_text))
        checked_spans: set[int] = set()
        verified_lines: set[str] = set()
        column_drift = False
        if mentions or "%" in summary_text or "percent" in summary_text.lower():
            references = {f"{m['quoted_file'] or m['file']}:{m['quoted_row'] or m['row']}" for m in cit_matches}
            statement_scope = manifest.get("case_meta", {}).get("review_scope") or {}
            try:
                checked_spans, issues, comparison_count = check_claims(
                    summary_text, references, {p: source for p, source in registered_sources.items() if p.is_file()}, mentions, _SCALE_FACTORS,
                    manifest.get("case_meta", {}).get("statement_end") or statement_scope.get(
                        "period", manifest.get("case_meta", {}).get("period", "")),
                    statement_scope.get("currency", ""), confirmed_columns(manifest, journal), verified_lines)
            except (OSError, ValueError, FinDataError, DecimalException) as exc:
                issues = [str(exc)]
                column_drift = True
            for issue in dict.fromkeys(issues):
                _add_issue(errors, "statement_claim_mismatch", issue)

        # Only the sources behind a quick answer can make it wrong. The rest stay on record and are named as a note.
        if finish and figures_doc is not None and not (transaction_count or comparison_count or reused_ids):
            unused = _unused_changed_sources(integrity_rows, manifest, figures_doc, set(saved_run.get("evidence_ids") or []),
                                             [vf for vf in validated_findings if active_finding(vf)], summary_text, journal)
            errors = [e for e in errors if e["kind"] != "evidence_integrity" or e.get("evidence_id") not in unused]
            for note in dict.fromkeys(filter(None, unused.values())):
                _add_issue(warnings, "unused_source_changed", note, advice=True)

        # Month binding: the reviewed month's records are registered, but no calculation used them.
        if finish and (transaction_count or comparison_count):
            wrong_periods = calculations_outside_scope(manifest, journal, statement_used=bool(comparison_count))
            if wrong_periods:
                _add_issue(
                    errors,
                    "evidence_period_mismatch",
                    f"The calculations in the answer used records for {', '.join(wrong_periods)} only, although records for the "
                    "reviewed month are registered. Run transaction_review.py --case-dir on the reviewed month's records, "
                    "or change the review scope to match.",
                )

        grounded_pcts: set[Decimal] = set()
        def _collect_pcts(node: Any, *, pct_field: bool = False) -> None:
            if isinstance(node, list):
                for item in node:
                    _collect_pcts(item, pct_field=pct_field)
            elif isinstance(node, dict):
                for fk, fv in node.items():
                    is_pct = bool(re.search(r"(?:pct|percent|margin_pct|rate_pct)$", str(fk), re.I))
                    _collect_pcts(fv, pct_field=is_pct)
            elif isinstance(node, (str, int, float, Decimal)):
                raw_s = str(node).strip()
                if raw_s.endswith("%") and _PURE_NUM_STR_RE.fullmatch(raw_s[:-1].strip()):
                    with suppress(InvalidOperation):
                        grounded_pcts.add(Decimal(raw_s[:-1].strip().replace(",", "")))
                elif pct_field and _PURE_NUM_STR_RE.fullmatch(raw_s):
                    with suppress(InvalidOperation):
                        grounded_pcts.add(Decimal(raw_s.replace(",", "")))
        for jdoc in ([figures_doc["figures_by_kind"]] if figures_doc is not None else working_json_docs):
            _collect_pcts({k: v for k, v in jdoc.items() if k != "parameters"})

        qty_text = _mask_checked_bank_references(figures_text or summary_text, current_closes, tracked, registered_sources)
        if figures_doc is not None:
            # Other reviews tie each reference to the file named beside it. This looser rule is only for quick answers.
            qty_text = mask_record_references(qty_text, list(registered_sources))
        def _pct_matches(raw_num: str) -> bool:
            try:
                val = Decimal(raw_num)
            except InvalidOperation:
                return False
            return any(g == val or g.quantize(val, rounding=ROUND_HALF_UP) == val for g in grounded_pcts)

        if grounded_pcts:
            qty_text = re.sub(
                r"([+-]?\d+(?:\.\d+)?)\s*(?:%|percent\b)",
                lambda m: (" " * len(m[0])) if _pct_matches(m[1]) else m[0],
                qty_text,
                flags=re.I,
            )
        if not column_drift and (finish or transaction_count or (not mentions and not validated_findings) or "%" in summary_text
                or re.search(r"\bpercent\b", summary_text, re.I)) and unverified_quantity(
            qty_text,
            mentions, comparison_count, verified_lines, cit_matches,
            business=manifest.get("case_meta", {}).get("business", "")
        ):
            _biz = manifest.get("case_meta", {}).get("business", "")
            _offenders = unverified_quantity_texts(
                qty_text, mentions, comparison_count, verified_lines, cit_matches, business=_biz)
            _offender_clause = f" (offending text: {'; '.join(repr(o) for o in _offenders[:12])})" if _offenders else ""
            _add_issue(errors, "unsupported_quantity",
                       f"Unverified quantity in answer{_offender_clause}. " + (
                       "Add a figure for each number, or leave the number out." if figures_doc is not None else
                       "Select transaction_review.py facts for counts and rates, or cite the matching statement comparison. "
                       "Keep unverified quantities out of the advice."))
        if re.search(r"\b(?:we|you|the owner|management)\s+(?:have\s+)?(?:approved|decided|agreed|accepted|authorized)\b",
                     summary_text, re.I):
            _add_issue(errors, "unbound_decision",
                       "Describe a recommendation as proposed. Quote any actual owner choice separately from its decision record.")
        for conflict in rule_day_conflicts(summary_text, str(
                (manifest.get("case_meta", {}).get("review_scope") or {}).get("period")
                or manifest.get("case_meta", {}).get("period") or "")):
            _add_issue(errors, "due_date_conflict", conflict + " Correct the date, or explain the change of date in the same sentence.")
        # gate-04: build a map of amounts grounded by working JSON docs that have a known period.
        # {(currency, Decimal): set[period_str]} — only populated from JSONs that have a "period" field.
        _wjson_period_amounts: dict[tuple[str, Decimal], set[str]] = {}
        for _wdoc in working_json_docs:
            _wdoc_period = str(_wdoc.get("period") or _wdoc.get("month") or "").strip()
            if _wdoc_period and re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", _wdoc_period):
                _wdoc_amounts: dict[str, set[Decimal]] = {}
                _collect_grounded_decimals(
                    {key: value for key, value in _wdoc.items() if key not in {"parameters", "period", "month"}},
                    _wdoc_amounts, currency=case_currency,
                )
                for _cur, _vals in _wdoc_amounts.items():
                    for _val in _vals:
                        _wjson_period_amounts.setdefault((_cur, _val), set()).add(_wdoc_period)
        _scope_period_for_gate04 = str(
            (manifest.get("case_meta", {}).get("review_scope") or {}).get("period")
            or manifest.get("case_meta", {}).get("period") or ""
        ).strip()

        for mention in mentions:
            start, end = mention["span"]
            line_end = summary_text.find("\n", end)
            line = summary_text[summary_text.rfind("\n", 0, start) + 1 : line_end if line_end >= 0 else len(summary_text)]
            ids = re.findall(r"(?<![\w-])F-\d+(?![\w-])", line)
            currency = mention["currency"]
            candidates = (
                set().union(*(amounts_by_finding.get(fid, {}).get(currency, set()) for fid in ids))
                if ids else grounded_decimals.get(currency, set())
            )
            grounded = (not ids and start in checked_spans) or _is_amount_grounded(mention, candidates)
            # gate-04: warn when grounded only by a working JSON that declares a different period.
            if grounded and not ids and start not in checked_spans and _scope_period_for_gate04:
                _mention_val = mention.get("value")
                try:
                    _mention_dec = Decimal(str(_mention_val)).normalize() if _mention_val is not None else None
                except InvalidOperation:
                    _mention_dec = None
                if _mention_dec is not None:
                    _wjson_periods = _wjson_period_amounts.get((currency, _mention_dec), set())
                    # Check if the finding or transaction evidence covers it; if not → it came from wjson only.
                    _finding_amounts: set[Decimal] = set()
                    _finding_amounts_tmp: dict[str, set[Decimal]] = {}
                    _collect_grounded_decimals(validated_findings, _finding_amounts_tmp)
                    _finding_amounts = set().union(*(_finding_amounts_tmp.get(c, set()) for c in _finding_amounts_tmp))
                    _other_grounded = _is_amount_grounded(mention, _finding_amounts)
                    if _wjson_periods and not _other_grounded:
                        _wrong_periods = {p for p in _wjson_periods
                                          if not p.startswith(_scope_period_for_gate04)
                                          and not _scope_period_for_gate04.startswith(p)}
                        if _wrong_periods and not re.search(
                            "|".join(re.escape(p[:7]) for p in _wrong_periods), line
                        ):
                            _add_issue(
                                warnings,
                                "working_json_period_mismatch",
                                f"Amount '{mention['raw']}' is grounded only by a working JSON for period(s)"
                                f" {', '.join(sorted(_wrong_periods))} but the review scope is {_scope_period_for_gate04!r}."
                                f" Confirm this amount applies to {_scope_period_for_gate04!r} or name the period in the line.",
                                raw=mention["raw"],
                            )
            period_rejection: str = ""
            if line.strip().startswith("Source amount "):
                sq_result = not ids and _source_quote_matches(line, mention, tracked, manifest)
                if isinstance(sq_result, str):
                    period_rejection = sq_result
                    grounded = False
                else:
                    grounded = bool(sq_result)
            if not grounded:
                detail = (period_rejection if period_rejection
                          else f"Draft summary cites monetary value '{mention['raw']}' without a matching amount in the same currency."
                          + (f" Check referenced findings {', '.join(ids)}." if ids else ""))
                _add_issue(
                    errors,
                    "ungrounded_summary_amount",
                    detail,
                    raw=mention["raw"],
                    parsed_value=str(mention["value"]),
                )

        summary_citations_checked = len(cit_matches)
        for cm in cit_matches:
            fname = cm["quoted_file"] or cm["file"]
            row_num = cm["quoted_row"] or cm["row"]
            reference = _resolve_citation(fname, tracked)
            if reference is None:
                _add_issue(
                    errors,
                    "ungrounded_summary_citation",
                    f"Draft summary cites '{fname}:{row_num}', but '{fname}' is not in evidence-manifest or working/.",
                    file=fname,
                    row=row_num,
                )
            else:
                issue = _check_citation_row(reference, row_num, "", citation_rows)
                if not issue:
                    continue
                _add_issue(
                    warnings if issue == "citation_locator_unverified" else errors,
                    issue if issue == "citation_locator_unverified" else "ungrounded_summary_citation",
                    f"Draft summary citation '{fname}:{row_num}' could not be located.",
                    file=fname,
                    row=row_num,
                )

    standalone_deliverables: list[Path] = []
    if finish:
        deliv_dir = working_dir / "deliverables"
        if deliv_dir.is_dir():
            for dp in sorted(deliv_dir.iterdir()):
                if dp.is_file() and not dp.name.startswith((".", "~")) and dp.suffix.lower() in {".txt", ".md", ".csv"}:
                    standalone_deliverables.append(dp)
        reports_dir = resolved_case_dir / "reports"
        if reports_dir.is_dir():
            system_names = {
                f"{case_id}-report.md",
                f"{case_id}-report.xlsx",
                "maker-feedback.json",
                "maker-feedback.md",
            }
            for rp in sorted(reports_dir.iterdir()):
                if (
                    rp.is_file()
                    and not rp.name.startswith((".", "~", "owner-"))
                    and rp.name not in system_names
                    and rp.suffix.lower() in {".txt", ".md", ".csv"}
                ):
                    standalone_deliverables.append(rp)
                    _add_issue(
                        warnings,
                        "legacy_report_deliverable",
                        f"Standalone deliverable '{rp.relative_to(resolved_case_dir).as_posix()}' is in reports/; "
                        "save standalone notes/checklists in working/deliverables/ with the current business date.",
                        file=rp.name,
                    )
        if standalone_deliverables:
            deliv_grounded: dict[str, set[Decimal]] = {}
            _collect_grounded_decimals(validated_findings, deliv_grounded)
            for credit_row in credit_rows:
                for amount in credit_row[6:10]:
                    if amount:
                        _add_grounded_decimal(deliv_grounded.setdefault(credit_row[5], set()), Decimal(amount))
            for cur, total in impact_by_currency.items():
                _add_grounded_decimal(deliv_grounded.setdefault(cur, set()), total)
            deliv_case_currency = str((manifest.get("case_meta", {}).get("review_scope") or {}).get("currency") or "").upper()
            for wdoc in working_json_docs:
                _collect_grounded_decimals(
                    {k: v for k, v in wdoc.items() if k != "parameters"},
                    deliv_grounded,
                    currency=deliv_case_currency,
                )
            for dp in standalone_deliverables:
                try:
                    dtext = dp.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for dm in _extract_monetary_mentions(dtext):
                    if not _is_amount_grounded(dm, deliv_grounded.get(dm["currency"], set())):
                        rel_dp = dp.relative_to(resolved_case_dir).as_posix()
                        _add_issue(
                            errors,
                            "ungrounded_deliverable_amount",
                            f"Deliverable '{rel_dp}' cites monetary value '{dm['raw']}' without a matching amount in {dm['currency']}.",
                            file=rel_dp,
                            raw=dm["raw"],
                        )

    if finish:
        if not integrity_rows:
            _add_issue(errors, "empty_owner_evidence", "Register the source for the owner answer first.")
        if re.search(r"(?m)^\s*(?:#{1,6}\s|>{1,3}\s|\x60{3})|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^\n]+\)", summary_text):
            _add_issue(errors, "owner_text_format", "Use ordinary sentences and plain source references in the text answer.")
        # A grouped number without a currency must not slip past the monetary checks.
        for number in re.finditer(rf"(?<![\w/-]){GROUPED_NUMBER}(?![\w/-])(?!,\d)", figures_text or summary_text):
            if not any(item["span"][0] <= number.start() and item["span"][1] >= number.end()
                       for item in mentions):
                _add_issue(errors, "ambiguous_owner_number",
                           f"Grouped amount '{number.group()}' has no currency. "
                           "State and verify the currency for a grouped amount (e.g. 'INR 15,000'), "
                           "or write counts without grouping (e.g. '15000 items').")
                break
    passed = len(errors) == 0
    result: dict[str, Any] = {
        "engine": ENGINE_TAG,
        "status": "passed" if passed else "failed",
        "passed": passed,
        "case_id": case_id,
        "case_dir": str(resolved_case_dir),
        "report_path": str(resolved_report.resolve()) if resolved_report and resolved_report.exists() else str(resolved_report),
        "xlsx_path": str(resolved_xlsx.resolve()) if resolved_xlsx and resolved_xlsx.exists() else None,
        "summary_file": str(resolved_summary) if resolved_summary else None,
        "owner_answer": (
            "Review failed. Repair the evidence or withhold affected figures." if not passed else
            "Only the report was checked. Review the actual answer with --summary-file before quoting amounts."
            if not resolved_summary else
            "Draft reviewed. Keep the checked figures with their sources." if (
                summary_amounts_checked or transaction_count or comparison_count
            ) else "Qualitative review only. No figures or owner decisions were verified."
        ),
        "checked": {
            "evidence_files": len(integrity_rows),
            "findings": len(raw_findings),
            "working_jsons": len(working_json_docs),
            "summary_amounts": summary_amounts_checked,
            "summary_citations": summary_citations_checked,
            "statement_comparisons": comparison_count,
            "transaction_facts": transaction_count,
            "has_coverage_limits": has_coverage_limits,
        },
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    if not passed:
        hints: list[str] = []
        if not allow_open_tasks and any(
            e.get("kind") == "unresolved_gap" and e.get("gap_kind") == "incomplete_task"
            for e in errors
        ):
            hints.append(
                "For an interim checkpoint where remaining owner-action tasks are explicitly disclosed, rerun with --allow-open-tasks."
            )
        ungrounded_raws = list(dict.fromkeys(
            str(e.get("raw"))
            for e in errors
            if e.get("kind") in {"ungrounded_deliverable_amount", "ungrounded_summary_amount"} and e.get("raw")
        ))
        if ungrounded_raws:
            shown = ", ".join(ungrounded_raws[:8])
            more = f" and {len(ungrounded_raws) - 8} more" if len(ungrounded_raws) > 8 else ""
            hints.append(
                f"Ungrounded amounts already in the draft: {shown}{more}. Add each as a numeric money field "
                "(for example \"total\": 123456) with explicit \"currency\" in <case>/working/<analysis>.json, "
                "log it with case_manager.py log --action analyze --evidence-id <EV-...> "
                "--outputs-json '{\"out_file\": \"working/<analysis>.json\"}', then rerun --finish."
            )
        if hints:
            result["next_step_hints"] = hints

    if finish and passed and resolved_summary:
        digest = hashlib.sha256(output_bytes).hexdigest()
        with dir_lock(resolved_case_dir):
            if resolved_summary.read_bytes() != draft_bytes or any(
                read_json(resolved_case_dir / name) != prior for name, prior in (
                    ("evidence-manifest.json", manifest), ("findings.json", find_doc),
                    ("hypotheses.json", hyp_doc),
                )
            ) or _load_tasks_doc(resolved_case_dir, case_id) != tasks_doc or (
                _verify_evidence_integrity(manifest) != integrity_rows
            ):
                raise CaseError("The case or answer changed during review. Review the current version again.")
            target = report_output_path(resolved_case_dir, f"reports/owner-{digest[:16]}.txt", manifest)
            check_safe_private_dir(target.parent, allow_non_private=bool(
                manifest.get("case_meta", {}).get("allow_non_private_dir")))
            if target.exists():
                if target.read_bytes() != output_bytes:
                    raise CaseError("The saved answer changed. Preserve the edit and prepare a new version.")
            else:
                atomic_write_bytes(target, output_bytes)
            for rp in standalone_deliverables:
                if rp.parent.name == "reports" and rp.is_file():
                    raw_rp = rp.read_bytes()
                    hist_name = hashlib.sha256(raw_rp).hexdigest() + rp.suffix
                    hist_path = report_output_path(resolved_case_dir, f"reports/history/{hist_name}", manifest)
                    if not hist_path.exists():
                        atomic_write_bytes(hist_path, raw_rp)
            if reused_ids:
                result.update(rendered_answer=output_bytes.decode("utf8"), reused_fact_ids=reused_ids)
            result.update(owner_file=str(target), owner_sha256=digest)
    if log_review:
        topic = next((entry["owner_question"] for entry in reversed(journal)
                      if entry.get("tool") in {"transaction_review.py", "quick_answer.py"} and entry.get("owner_question")
                      and entry.get("answer_hash") == result.get("owner_sha256")), None) if "owner_file" in result else None
        if finish and passed:
            import finance_review
            outputs = finance_review.capture(resolved_case_dir, manifest)
            if outputs:
                result["private_work"] = [item["file"] for item in outputs]
            view = finance_review.overview(resolved_case_dir, manifest, finance_review.events(resolved_case_dir))
            if view:
                result["review"] = view
            if advice := finance_review.advice(view, topic):
                result["cfo_review"] = advice
        append_journal_entry(
            resolved_case_dir,
            {
                "ts": utc_now(),
                "action": "review_report",
                **({"reused_fact_ids": reused_ids, "fact_line_ids": fact_line_ids} if reused_ids and passed else {}),
                **({"objectives": {"custom": topic}} if topic else {}),
                "passed": passed,
                "error_count": len(errors),
                "warning_count": len(warnings),
                **({"error_kinds": {k: sum(1 for e in errors if e.get("kind") == k) for k in sorted({str(e.get("kind") or "unknown") for e in errors})}} if errors else {}),
                "report_path": result["report_path"],
                "xlsx_path": result["xlsx_path"],
                "summary_file": result["summary_file"],
                **({"owner_file": Path(result["owner_file"]).relative_to(resolved_case_dir).as_posix(),
                    "owner_sha256": result["owner_sha256"],
                    "answer_scope": fact_scope(manifest, [r["evidence_id"] for r in manifest["evidence"]])}
                   if "owner_file" in result else {}),
                "summary": (
                    f"Pre-presentation review {'PASSED' if passed else 'FAILED'} "
                    f"({len(errors)} error(s), {len(warnings)} warning(s))."
                ),
            },
        )

    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic pre-presentation review gate validating FinDet report numbers, parity, integrity, and tone."
    )
    parser.add_argument("--case-dir", required=True, help="FinDet case directory.")
    parser.add_argument("--report", default=None, help="Optional explicit path to Markdown report.")
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--xlsx", default=None, help="Optional explicit path to .xlsx deliverable.")
    formats.add_argument("--markdown-only", action="store_true", help="Review Markdown and its evidence without Excel parity checks.")
    parser.add_argument(
        "--summary-file",
        default=None,
        help="Optional draft agent narrative/summary file to verify cited monetary numbers and file:row citations.",
    )
    parser.add_argument(
        "--allow-open-tasks",
        action="store_true",
        help="Downgrade open tasks/hypotheses/uninspected evidence from blocking errors to warnings if explicitly disclosed.",
    )
    parser.add_argument("--no-log", action="store_true", help="Do not append review_report entry to investigation-log.jsonl.")
    parser.add_argument("--finish", action="store_true", help="Create a missing workpaper and save a checked private text answer.")
    parser.add_argument("--strict-evidence", action="store_true", help="Require linked hypotheses and independent corroboration for deep investigations.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON (default).")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        res = review_case_deliverables(
            case_dir=Path(args.case_dir),
            report_path=args.report,
            xlsx_path=args.xlsx,
            markdown_only=args.markdown_only,
            summary_file=args.summary_file,
            allow_open_tasks=bool(args.allow_open_tasks),
            strict_evidence=args.strict_evidence,
            log_review=not bool(args.no_log),
            finish=args.finish,
        )
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res["passed"] else 1
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        err = {"engine": ENGINE_TAG, "status": "error", "passed": False, "error": str(exc)}
        print(json.dumps(err, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
