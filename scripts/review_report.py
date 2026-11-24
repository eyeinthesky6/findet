#!/usr/bin/env python3
"""Deterministic pre-presentation review gate for FinDet deliverables.

Validates case integrity, anti-gap completeness, finding schema/citations,
exact Decimal parity between findings.json, Markdown report, and .xlsx workbook,
non-accusatory framing, coverage honesty, and optional draft summary grounding
using Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from contextlib import suppress
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import (  # noqa: E402
    CaseError,
    _ACCUSATORY_RE,
    _compute_case_gaps,
    _ensure_case_exists,
    _load_tasks_doc,
    _read_jsonl,
    _validate_finding_payload,
    _verify_evidence_integrity,
    append_journal_entry,
    read_json,
    utc_now,
)
from finmath import (  # noqa: E402
    ENGINE_TAG,
    FinDataError,
    parse_decimal,
    read_text_auto,
)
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

_CURRENCY_PREFIX_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?:INR|USD|EUR|GBP|AED|SGD|AUD|CAD|Rs\.?)\s*|(?<!\w)[₹$€£]\s*)"
    r"([+-]?\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?|k\b))?",
    re.IGNORECASE,
)

_CURRENCY_SUFFIX_RE = re.compile(
    r"([+-]?\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(crores?|cr\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b|thousands?|k\b))?"
    r"\s+(?:INR|USD|EUR|GBP|AED|SGD|AUD|CAD)\b",
    re.IGNORECASE,
)

_CITATION_IN_TEXT_RE = re.compile(
    r"\b([A-Za-z0-9_.-]+\.(?:csv|tsv|xlsx|xlsm|xlsb|xls|ods|pdf|json|jsonl)(?:#[^:\s,;\)\]`\"']+)?):(\d+)\b",
    re.IGNORECASE,
)

_PLAIN_NUM_IN_EXPR_RE = re.compile(r"(?<![A-Za-z0-9_.-])([+-]?\d[\d,]*(?:\.\d+)?)")
_PURE_NUM_STR_RE = re.compile(r"^[+-]?\d[\d,]*(?:\.\d+)?$")


def _add_issue(
    target: list[dict[str, Any]],
    kind: str,
    detail: str,
    **extra: Any,
) -> None:
    item: dict[str, Any] = {"kind": kind, "detail": detail}
    item.update(extra)
    target.append(item)


def _norm_path_token(raw: str) -> str:
    return raw.strip().replace("\\", "/").split("#", 1)[0].lower()


def _format_indian_number(amount: Decimal) -> str:
    """Format Decimal with Indian lakh/crore grouping (two decimal places)."""
    q = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    abs_q = abs(q)
    int_part, _, dec_part = f"{abs_q:.2f}".partition(".")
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
    return f"{sign}{grouped}.{dec_part}"


def _format_variants_for_amount(currency: str, amount: Decimal) -> list[str]:
    """Return accepted currency-prefixed formatted forms for an exact Decimal."""
    q = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    variants = [
        f"{currency} {q:,.2f}",
        f"{currency} {_format_indian_number(q)}",
        f"{currency} {q:.2f}",
    ]
    if q == q.to_integral_value():
        whole = int(q)
        variants.append(f"{currency} {whole:,}")
        variants.append(f"{currency} {whole}")
    cur_up = currency.strip().upper()
    if cur_up == "INR":
        for sym in ("Rs.", "Rs", "₹"):
            variants.append(f"{sym} {q:,.2f}")
            variants.append(f"{sym} {_format_indian_number(q)}")
            variants.append(f"{sym}{q:,.2f}")
            variants.append(f"{sym}{_format_indian_number(q)}")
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
            if idx > 0 and vl and vl[0].isdigit():
                prev_ch = haystack_lower[idx - 1]
                if prev_ch.isdigit() or prev_ch in {".", ",", "-"}:
                    pos = idx + 1
                    continue
            end = idx + len(vl)
            if end < len(haystack_lower):
                nxt = haystack_lower[end]
                if nxt.isdigit() or nxt == ".":
                    pos = idx + 1
                    continue
                if nxt == "," and end + 1 < len(haystack_lower) and haystack_lower[end + 1].isdigit():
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

    def _record(start: int, end: int, raw_text: str, num_str: str, scale_tok: str | None) -> None:
        clean_num = num_str.replace(",", "")
        try:
            base = Decimal(clean_num)
        except InvalidOperation:
            return
        if not base.is_finite():
            return
        scale_key = (scale_tok or "").strip().lower()
        factor = _SCALE_FACTORS.get(scale_key, Decimal("1"))
        val = base * factor
        tolerance = Decimal("0")
        if scale_key:
            # Allow display rounding at the stated decimal precision (e.g., 1.25 lakh ~= 124,800..125,200)
            frac_digits = len(clean_num.partition(".")[2])
            step = Decimal("1").scaleb(-frac_digits) * factor
            tolerance = step / Decimal("2")
        mentions.append(
            {
                "span": (start, end),
                "raw": raw_text.strip(),
                "value": val,
                "scaled": bool(scale_key),
                "tolerance": tolerance,
            }
        )

    for m in _CURRENCY_PREFIX_RE.finditer(text):
        seen_spans.add((m.start(), m.end()))
        _record(m.start(), m.end(), m.group(0), m.group(1), m.group(2))

    for m in _CURRENCY_SUFFIX_RE.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for s, e in seen_spans):
            continue
        seen_spans.add((m.start(), m.end()))
        _record(m.start(), m.end(), m.group(0), m.group(1), m.group(2))

    return mentions


def _add_grounded_decimal(grounded: set[Decimal], val: Decimal) -> None:
    if not val.is_finite():
        return
    grounded.add(val)
    grounded.add(abs(val))
    try:
        q = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        grounded.add(q)
        grounded.add(abs(q))
    except InvalidOperation:
        pass


def _collect_grounded_decimals(obj: Any, grounded: set[Decimal], *, parse_calc_exprs: bool = False) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, Decimal):
        _add_grounded_decimal(grounded, obj)
        return
    if isinstance(obj, int):
        _add_grounded_decimal(grounded, Decimal(obj))
        return
    if isinstance(obj, float):
        with suppress(InvalidOperation):
            _add_grounded_decimal(grounded, Decimal(str(obj)))
        return
    if isinstance(obj, str):
        stripped = obj.strip()
        if not stripped:
            return
        if _PURE_NUM_STR_RE.match(stripped):
            with suppress(ValueError, InvalidOperation):
                _add_grounded_decimal(grounded, Decimal(stripped.replace(",", "")))
            return
        for mention in _extract_monetary_mentions(stripped):
            _add_grounded_decimal(grounded, mention["value"])
        if parse_calc_exprs:
            for nm in _PLAIN_NUM_IN_EXPR_RE.finditer(stripped):
                with suppress(InvalidOperation):
                    _add_grounded_decimal(grounded, Decimal(nm.group(1).replace(",", "")))
        return
    if isinstance(obj, list):
        for item in obj:
            _collect_grounded_decimals(item, grounded, parse_calc_exprs=parse_calc_exprs)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            use_expr = parse_calc_exprs or str(k) in {"calculations", "summary", "detail", "formula"}
            _collect_grounded_decimals(v, grounded, parse_calc_exprs=use_expr)


def _is_amount_grounded(mention: dict[str, Any], grounded: set[Decimal]) -> bool:
    val: Decimal = mention["value"]
    if val in grounded or abs(val) in grounded:
        return True
    try:
        val_q = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if val_q in grounded or abs(val_q) in grounded:
            return True
    except InvalidOperation:
        pass
    if mention["scaled"] and mention["tolerance"] > Decimal("0"):
        tol: Decimal = mention["tolerance"]
        abs_val = abs(val)
        for g in grounded:
            if abs(g - val) <= tol or abs(abs(g) - abs_val) <= tol:
                return True
    return False


def _is_tracked_file(file_ref: str, tracked_paths: set[str], tracked_names: set[str]) -> bool:
    norm = _norm_path_token(file_ref)
    if not norm:
        return False
    if norm in tracked_paths:
        return True
    if "/" not in norm and norm in tracked_names:
        return True
    is_abs = bool(re.match(r"^(?:[a-z]:/|/)", norm))
    if not is_abs:
        for tp in tracked_paths:
            if tp.endswith("/" + norm):
                return True
    return False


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
        if "quantified discrepancy/exposure" in s.lower():
            return s
    return ""


def review_case_deliverables(
    *,
    case_dir: Path,
    report_path: str | None = None,
    xlsx_path: str | None = None,
    summary_file: str | None = None,
    allow_open_tasks: bool = False,
    log_review: bool = True,
) -> dict[str, Any]:
    """Run all deterministic pre-presentation checks against a FinDet case."""
    resolved_case_dir = case_dir.expanduser().resolve()
    _ensure_case_exists(resolved_case_dir)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    manifest = read_json(resolved_case_dir / "evidence-manifest.json")
    hyp_doc = read_json(resolved_case_dir / "hypotheses.json")
    find_doc = read_json(resolved_case_dir / "findings.json")
    case_id = str(manifest["case_id"])
    tasks_doc = _load_tasks_doc(resolved_case_dir, case_id)
    journal = _read_jsonl(resolved_case_dir / "investigation-log.jsonl")
    integrity_rows = _verify_evidence_integrity(manifest)

    gap_summary = _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
    )

    resolved_report = _resolve_report_path(resolved_case_dir, case_id, report_path)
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

    summary_text = ""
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
            summary_text, _ = read_text_auto(resolved_summary)

    combined_text_lower = (report_text + "\n" + summary_text).lower()

    # 1. Evidence SHA-256 integrity
    for row in integrity_rows:
        if row["integrity"] != "ok":
            _add_issue(
                errors,
                "evidence_integrity",
                f"Evidence {row['evidence_id']} ({row['filename']}) has integrity status '{row['integrity']}'.",
                evidence_id=row["evidence_id"],
                filename=row["filename"],
                integrity=row["integrity"],
            )

    # 2. Anti-gap completeness
    for gap in gap_summary["gaps"]:
        if gap["kind"] == "evidence_integrity_alert":
            continue
        if not allow_open_tasks:
            _add_issue(
                errors,
                "unresolved_gap",
                gap["detail"],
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
            disclosed_id = bool(
                id_token and re.search(rf"(?<![a-z0-9_-]){re.escape(id_token)}(?![a-z0-9_-])", combined_text_lower)
            )
            disclosed_extra = bool(extra_token and extra_token in combined_text_lower)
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
                    f"--allow-open-tasks specified, but gap '{gap['id']}' ({gap['detail']}) is not disclosed in report/summary.",
                    gap_kind=gap["kind"],
                    gap_id=gap["id"],
                )

    # Build tracked evidence & working file sets
    tracked_paths: set[str] = set()
    tracked_names: set[str] = set()
    for ev in manifest.get("evidence", []):
        fname = str(ev.get("filename") or "").strip()
        rpath = str(ev.get("resolved_path") or "").strip()
        if fname:
            tracked_names.add(_norm_path_token(fname))
        if rpath:
            np = _norm_path_token(rpath)
            tracked_paths.add(np)
            tracked_names.add(Path(np).name)

    working_dir = resolved_case_dir / "working"
    working_json_docs: list[dict[str, Any]] = []
    if working_dir.is_dir():
        for wpath in sorted(working_dir.rglob("*")):
            if not wpath.is_file():
                continue
            rel = _norm_path_token(str(wpath.relative_to(resolved_case_dir)))
            tracked_paths.add(rel)
            tracked_paths.add(_norm_path_token(str(wpath)))
            tracked_names.add(_norm_path_token(wpath.name))
            if wpath.suffix.lower() == ".json":
                try:
                    doc = read_json(wpath)
                    if isinstance(doc, dict):
                        working_json_docs.append(doc)
                except (CaseError, json.JSONDecodeError, OSError) as exc:
                    _add_issue(
                        warnings,
                        "corrupt_working_json",
                        f"Could not parse working JSON '{wpath.name}': {exc}",
                        file=wpath.name,
                    )

    # 3. Validate findings.json schema & source citations + non-accusation
    raw_findings = find_doc.get("findings", [])
    validated_findings: list[dict[str, Any]] = []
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
        for cidx, cit in enumerate(vf.get("citations") or []):
            cit_file = str(cit.get("file") or "").strip()
            if not _is_tracked_file(cit_file, tracked_paths, tracked_names):
                _add_issue(
                    errors,
                    "untracked_citation_file",
                    f"Finding '{fid}' citation[{cidx}] references '{cit_file}', which is not in evidence-manifest or working/.",
                    finding_id=fid,
                    file=cit_file,
                )
            row_val = cit.get("row")
            if row_val is not None:
                row_str = str(row_val).strip()
                if row_str.lstrip("+-").isdigit() and int(row_str) < 1:
                    _add_issue(
                        errors,
                        "invalid_citation_row",
                        f"Finding '{fid}' citation[{cidx}] has invalid row number {row_val!r} (must be >= 1).",
                        finding_id=fid,
                        file=cit_file,
                    )

    # 4. Report Markdown parity + non-accusation + totals check
    impact_by_currency: dict[str, Decimal] = {}
    for vf in validated_findings:
        if vf.get("financial_impact") is not None and vf.get("currency"):
            cur = str(vf["currency"]).strip().upper()
            impact_by_currency[cur] = impact_by_currency.get(cur, Decimal("0")) + Decimal(str(vf["financial_impact"]))

    if report_text.strip():
        acc_hit = _ACCUSATORY_RE.search(report_text)
        if acc_hit:
            _add_issue(
                errors,
                "accusatory_language",
                f"Report contains disallowed accusatory phrasing '{acc_hit.group(0)}'.",
                term=acc_hit.group(0),
            )

        report_lower = report_text.lower()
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

            if vf.get("financial_impact") is not None and vf.get("currency"):
                cur = str(vf["currency"]).strip().upper()
                amt = Decimal(str(vf["financial_impact"]))
                variants = _format_variants_for_amount(cur, amt)
                block = _extract_finding_block(report_text, fid)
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
        agg_target = agg_line.lower() if agg_line else report_lower
        for cur, total in sorted(impact_by_currency.items()):
            tot_variants = _format_variants_for_amount(cur, total)
            if not _contains_any_variant(agg_target, tot_variants):
                _add_issue(
                    errors,
                    "report_total_mismatch",
                    f"Report is missing exact aggregate {cur} finding total {tot_variants[0]}.",
                    currency=cur,
                    expected=tot_variants[0],
                )

    # 5. Optional / present XLSX workbook parity
    resolved_xlsx, xlsx_explicit = _resolve_xlsx_path(resolved_case_dir, case_id, resolved_report, xlsx_path)
    if xlsx_explicit and (resolved_xlsx is None or not resolved_xlsx.is_file()):
        _add_issue(
            errors,
            "missing_xlsx",
            f"Requested Excel workbook not found at '{resolved_xlsx}'.",
        )
    elif resolved_xlsx is not None and resolved_xlsx.is_file():
        try:
            all_sheets, _, xlsx_rows = _read_xlsx_rows(resolved_xlsx, sheet_name="Findings")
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
                        sheet_map[fid_cell] = {
                            "status": cells[col_idx["Status"]].strip() if col_idx["Status"] < len(cells) else "",
                            "currency": cells[col_idx["Currency"]].strip().upper() if col_idx["Currency"] < len(cells) else "",
                            "impact": cells[col_idx["Quantified Impact"]].strip()
                            if col_idx["Quantified Impact"] < len(cells)
                            else "",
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
    has_insufficient = any(vf["status"] == "insufficient_evidence" or bool(vf.get("missing_evidence")) for vf in validated_findings)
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
    summary_citations_checked = 0
    if resolved_summary is not None and resolved_summary.is_file():
        acc_sum = _ACCUSATORY_RE.search(summary_text)
        if acc_sum:
            _add_issue(
                errors,
                "accusatory_language",
                f"Draft summary contains disallowed accusatory phrasing '{acc_sum.group(0)}'.",
                location="summary",
                term=acc_sum.group(0),
            )

        grounded_decimals: set[Decimal] = set()
        _collect_grounded_decimals(find_doc, grounded_decimals)
        for cur_total in impact_by_currency.values():
            _add_grounded_decimal(grounded_decimals, cur_total)
        for wdoc in working_json_docs:
            _collect_grounded_decimals(wdoc, grounded_decimals)
        if report_text.strip():
            for rep_m in _extract_monetary_mentions(report_text):
                _add_grounded_decimal(grounded_decimals, rep_m["value"])

        mentions = _extract_monetary_mentions(summary_text)
        summary_amounts_checked = len(mentions)
        for mention in mentions:
            if not _is_amount_grounded(mention, grounded_decimals):
                _add_issue(
                    errors,
                    "ungrounded_summary_amount",
                    f"Draft summary cites ungrounded monetary value '{mention['raw']}' ({mention['value']}), which does not match findings.json, working/*.json, or the verified report.",
                    raw=mention["raw"],
                    parsed_value=str(mention["value"]),
                )

        cit_matches = list(_CITATION_IN_TEXT_RE.finditer(summary_text))
        summary_citations_checked = len(cit_matches)
        for cm in cit_matches:
            fname = cm.group(1)
            row_num = int(cm.group(2))
            if not _is_tracked_file(fname, tracked_paths, tracked_names):
                _add_issue(
                    errors,
                    "ungrounded_summary_citation",
                    f"Draft summary cites '{fname}:{row_num}', but '{fname}' is not in evidence-manifest or working/.",
                    file=fname,
                    row=row_num,
                )
            elif row_num < 1:
                _add_issue(
                    errors,
                    "ungrounded_summary_citation",
                    f"Draft summary cites invalid row number '{fname}:{row_num}'.",
                    file=fname,
                    row=row_num,
                )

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
        "checked": {
            "evidence_files": len(integrity_rows),
            "findings": len(raw_findings),
            "working_jsons": len(working_json_docs),
            "summary_amounts": summary_amounts_checked,
            "summary_citations": summary_citations_checked,
            "has_coverage_limits": has_coverage_limits,
        },
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }

    if log_review:
        append_journal_entry(
            resolved_case_dir,
            {
                "ts": utc_now(),
                "action": "review_report",
                "passed": passed,
                "error_count": len(errors),
                "warning_count": len(warnings),
                "report_path": result["report_path"],
                "xlsx_path": result["xlsx_path"],
                "summary_file": result["summary_file"],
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
    parser.add_argument("--xlsx", default=None, help="Optional explicit path to .xlsx deliverable.")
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
            summary_file=args.summary_file,
            allow_open_tasks=bool(args.allow_open_tasks),
            log_review=not bool(args.no_log),
        )
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res["passed"] else 1
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        err = {"engine": ENGINE_TAG, "status": "error", "passed": False, "error": str(exc)}
        print(json.dumps(err, indent=2, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
