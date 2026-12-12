#!/usr/bin/env python3
"""Pure-stdlib formula-safe multi-sheet Excel (.xlsx) audit workbook exporter for FinDet.

Python 3.9+ standard library only (`zipfile` + `xml.sax.saxutils`).
Applies spreadsheet formula-injection neutralization on all text cells (`=`, `+`, `-`, `@`, `\\t`, `\\r`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
# Output XML entity escaping only (not parsing untrusted XML)
from xml.sax.saxutils import escape as xml_escape  # nosec B406

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import (  # noqa: E402
    CaseError,
    CaseReportData,
    append_journal_entry,
    case_taskboard_rows,
    check_safe_private_dir,
    largest_active_impact_by_currency,
    load_case_report_data,
    payout_assessment_rows,
    report_output_path,
    supplier_credit_rows,
)
from checks.expense_heads import expense_head_workbook_rows  # noqa: E402
from finmath import _os_replace_with_retry, clean_text_cell, read_text_auto, workspace_write_path  # noqa: E402
from founder_report import audit_coverage_rows, common_cause_rows  # noqa: E402
from security_guard import strip_bidi_controls  # noqa: E402

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "|")
_BAD_SHEET_CHARS_RE = re.compile(r"[\[\]\*\?/\\:]")
_ILLEGAL_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sanitize_excel_text(value: Any) -> str:
    """Clean whitespace, strip illegal XML/bidi chars, and neutralize formula prefixes in text cells."""
    if value is None:
        return ""
    text = strip_bidi_controls(_ILLEGAL_XML_CTRL_RE.sub("", str(value))).replace("\xa0", " ").strip()
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _safe_sheet_name(name: str, existing: set[str]) -> str:
    base = _BAD_SHEET_CHARS_RE.sub("_", _ILLEGAL_XML_CTRL_RE.sub("", name)).strip().strip("'") or "Sheet"
    cand = base[:31].strip("'") or "Sheet"
    idx = 2
    while cand.lower() in existing:
        suffix = f"_{idx}"
        stem = base[: 31 - len(suffix)].rstrip("'") or "Sheet"
        cand = f"{stem}{suffix}"
        idx += 1
    existing.add(cand.lower())
    return cand


def _col_letter(idx: int) -> str:
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(ord("A") + rem) + res
    return res


def _is_numeric_cell(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, Decimal):
        return val.is_finite()
    return False


def _sheet_to_xml(rows: list[list[Any]]) -> str:
    row_xml: list[str] = []
    for r_idx, cells in enumerate(rows, start=1):
        c_xml: list[str] = []
        for c_idx, val in enumerate(cells):
            if val is None or val == "":
                continue
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if _is_numeric_cell(val):
                num_str = str(val) if isinstance(val, int) else format(val, "f")
                c_xml.append(f'<c r="{ref}"><v>{num_str}</v></c>')
            else:
                safe = sanitize_excel_text(val)
                c_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(safe)}</t></is></c>')
        row_xml.append(f'<row r="{r_idx}">{"".join(c_xml)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        '</worksheet>'
    )


def write_multi_sheet_xlsx(out_path: Path, sheets: list[tuple[str, list[list[Any]]]]) -> list[str]:
    """Write an atomic multi-sheet OOXML workbook using Python stdlib only."""
    out_path = workspace_write_path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    normalized_sheets = [(_safe_sheet_name(name, used_names), rows) for name, rows in sheets]

    sheet_tags: list[str] = []
    rel_tags: list[str] = []
    override_tags = [
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    for idx, (sname, _) in enumerate(normalized_sheets, start=1):
        sheet_tags.append(f'<sheet name="{xml_escape(sname)}" sheetId="{idx}" r:id="rId{idx}"/>')
        rel_tags.append(
            f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        override_tags.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )

    styles_rid = f"rId{len(normalized_sheets) + 1}"
    rel_tags.append(
        f'<Relationship Id="{styles_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>'
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(sheet_tags)}</sheets>'
        '</workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(rel_tags)}'
        '</Relationships>'
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(override_tags)}'
        '</Types>'
    )

    with tempfile.NamedTemporaryFile(dir=out_path.parent, suffix=".xlsx.tmp", delete=False) as tf:
        tmp_name = tf.name
    try:
        with zipfile.ZipFile(tmp_name, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types_xml)
            zf.writestr("_rels/.rels", root_rels_xml)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/styles.xml", styles_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
            for idx, (_, rows) in enumerate(normalized_sheets, start=1):
                zf.writestr(f"xl/worksheets/sheet{idx}.xml", _sheet_to_xml(rows))
        _os_replace_with_retry(Path(tmp_name), out_path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)

    return [sname for sname, _ in normalized_sheets]


def _read_json_safe(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    text, _ = read_text_auto(path)
    return json.loads(text, parse_float=Decimal)


def _parse_case_md_meta(case_md: Path) -> dict[str, str]:
    meta: dict[str, str] = {}
    if not case_md.exists():
        return meta
    text, _ = read_text_auto(case_md)
    for line in text.splitlines():
        if line.startswith("# Case Brief — ") and "(`" in line:
            meta["Title"] = clean_text_cell(line[len("# Case Brief — ") :].split("(`", 1)[0])
        elif line.startswith("- **") and ":**" in line:
            k, _, v = line[4:].partition(":**")
            meta[clean_text_cell(k)] = clean_text_cell(v)
    return meta


def _parse_decimal_or_none(val: Any) -> Decimal | None:
    if isinstance(val, bool) or val in (None, ""):
        return None
    if isinstance(val, Decimal):
        return val if val.is_finite() else None
    try:
        cleaned = str(val).strip().replace(",", "")
        if not cleaned:
            return None
        parsed = Decimal(cleaned)
        return parsed if parsed.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def export_case_workbook(
    case_dir: Path,
    out_path: Path | None = None,
    *,
    allow_non_private: bool = False,
    case_data: CaseReportData | None = None,
) -> dict[str, Any]:
    """Export findings, coverage gaps, task ledger, and GST follow-up to a multi-sheet .xlsx workbook."""
    cdir = case_dir.expanduser().resolve()
    if case_data is None:
        case_data = load_case_report_data(cdir)
    manifest = case_data.manifest
    case_id = str(manifest["case_id"])
    case_meta = manifest.get("case_meta") or {}
    md_meta = _parse_case_md_meta(cdir / "CASE.md")
    title_val = str(case_meta.get("title") or md_meta.get("Title") or case_id)
    business_val = str(case_meta.get("business") or md_meta.get("Business / Process") or md_meta.get("Business") or "N/A")
    period_val = str(case_meta.get("period") or md_meta.get("Period in Scope") or md_meta.get("Period") or "N/A")
    concern_val = str(case_meta.get("concern") or md_meta.get("Concern") or "")

    findings = case_data.findings
    tasks = case_data.tasks
    integrity_rows = case_data.integrity_rows
    gap_summary = case_data.gap_summary
    impact_by_currency = largest_active_impact_by_currency(findings)

    totals_str = ", ".join(f"{c} {format(v, 'f')}" for c, v in sorted(impact_by_currency.items())) or "None"
    summary_rows: list[list[Any]] = [
        ["Metric", "Value"],
        ["Case ID", case_id],
        ["Title", title_val],
        ["Business / Process", business_val],
        ["Period in Scope", period_val],
        ["Concern", concern_val],
        ["Total Findings", len(findings)],
        ["Largest Active Flagged Amount by Currency", totals_str],
        ["Registered Evidence Files", len(integrity_rows)],
        ["Open Anti-Gap Count", gap_summary["gap_count"]],
        ["Ready For Checkpoint", "YES" if gap_summary["ready_for_checkpoint"] else "NO"],
        ["Investigative Notice", "Screening output only; not a certified audit or legal finding."],
    ]
    dismissed_count = sum(1 for f in findings if f.get("feedback_outcome") == "dismissed")
    if dismissed_count:
        summary_rows.append(["Management Reviewed & Dismissed", f"{dismissed_count} finding(s) dismissed by management"])

    findings_rows: list[list[Any]] = [
        [
            "Rank",
            "Finding ID",
            "Status",
            "Confidence",
            "Currency",
            "Quantified Impact",
            "Title",
            "Summary",
            "Source Citations",
            "Calculations",
            "Alternative Explanations",
            "Missing Evidence",
            "Review Outcome",
            "Review Explanation",
            "Operational Resolution Date",
            "Operational Resolution Outcome",
            "Operational Resolution Sources",
        ]
    ]
    for f in findings:
        imp = _parse_decimal_or_none(f.get("financial_impact"))
        resolution = f.get("resolution", {})
        cit_strs = []
        for cit in f.get("citations") or []:
            c_txt = f"{cit.get('file', '?')}:{cit.get('row', '?')}"
            if cit.get("record_id"):
                c_txt += f" ({cit['record_id']})"
            cit_strs.append(c_txt)
        findings_rows.append(
            [
                f.get("rank", ""),
                f.get("id", ""),
                f.get("status", ""),
                f.get("evidence_confidence", ""),
                f.get("currency", ""),
                imp if imp is not None else "",
                f.get("title", ""),
                f.get("summary", ""),
                "; ".join(cit_strs),
                "; ".join(str(x) for x in (f.get("calculations") or [])),
                "; ".join(str(x) for x in (f.get("alternative_explanations") or [])),
                "" if resolution else "; ".join(str(x) for x in (f.get("missing_evidence") or [])),
                f.get("feedback_outcome", ""),
                f.get("feedback_explanation", ""),
                resolution.get("decision", {}).get("as_of", ""),
                ("Outside the current lookahead" if resolution.get("reason") == "outside_lookahead" else "Resolved from supporting records") if resolution else "",
                "; ".join(f"{c['file']}:{c['row']}" for c in resolution.get("citations", [])),
            ]
        )

    coverage_rows: list[list[Any]] = [
        ["Section", "ID", "Name / Kind", "Owner / Status", "Period", "Independence", "Detail / Hash", "Resolved Path"],
    ]
    for row in integrity_rows:
        coverage_rows.append(
            [
                "Evidence",
                row.get("evidence_id", ""),
                row.get("filename", ""),
                row.get("integrity", ""),
                row.get("period", ""),
                row.get("independence", ""),
                row.get("sha256", ""),
                row.get("resolved_path", ""),
            ]
        )
    for g in gap_summary.get("gaps", []):
        coverage_rows.append(
            [
                "Anti-Gap Alert",
                g.get("id", ""),
                g.get("kind", ""),
                g.get("status", "open"),
                "",
                "",
                g.get("detail", ""),
                "",
            ]
        )

    task_rows = case_taskboard_rows(tasks, gap_summary["unmet_task_dependencies"])

    sheets: list[tuple[str, list[list[Any]]]] = [
        ("Summary", summary_rows),
        ("Findings", findings_rows),
        ("Coverage_Gaps", coverage_rows),
        ("Audit_Coverage", audit_coverage_rows(case_data.journal)),
        ("Task_Ledger", task_rows),
    ]
    tested_causes = common_cause_rows(case_data.hypotheses)
    if len(tested_causes) > 1:
        sheets.append(("Common_Causes", tested_causes))
    if head_rows := expense_head_workbook_rows(cdir, case_data.journal):
        sheets.append(("Expense_Heads", head_rows))
    payout_rows = payout_assessment_rows(case_data.hypotheses)
    if payout_rows:
        sheets.append(("Payout_Review", [
            ["Hypothesis ID", "Status", "Outcome", "Alternative Status", "Explanation", "Next Evidence", "Source Rows"],
            *payout_rows,
        ]))
    if credit_rows := supplier_credit_rows(case_data.manifest, case_data.journal, case_data.integrity_rows):
        sheets.append(("Supplier_Credits", [
            ["Entity", "Supplier", "Credit ID", "As of", "Status", "Currency", "Issued",
             "Invoice offsets", "Bank refunds", "Outstanding", "Next action", "Source rows"],
            *credit_rows,
        ]))

    # Collect Vendor_Followup and RCM schedule from gst_itc working JSONs (newest first, deduplicated)
    followup_rows: list[list[Any]] = []
    rcm_rows: list[list[Any]] = []
    seen_followup: set[tuple[str, str, str]] = set()
    seen_rcm: set[tuple[str, str]] = set()
    working_dir = cdir / "working"
    if working_dir.is_dir():
        gst_candidates = sorted(
            working_dir.glob("*.json"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        for jpath in gst_candidates:
            doc = _read_json_safe(jpath, {})
            if not isinstance(doc, dict) or doc.get("check") != "gst_itc":
                continue
            isum = doc.get("input_summary") or {}
            for vf in isum.get("vendor_followup_summary") or []:
                gstin_k = str(vf.get("gstin") or "").upper()
                missing_str = ", ".join(str(x) for x in (vf.get("missing_invoices") or []))
                docs_str = ", ".join(str(x) for x in (vf.get("issue_docs") or vf.get("missing_invoices") or []))
                fkey = (gstin_k, missing_str, docs_str)
                if fkey in seen_followup:
                    continue
                seen_followup.add(fkey)
                risk = _parse_decimal_or_none(vf.get("itc_at_risk"))
                followup_rows.append(
                    [
                        "Vendor Followup",
                        vf.get("gstin", ""),
                        vf.get("vendor_name", ""),
                        vf.get("issue_count", vf.get("missing_invoice_count", 0)),
                        missing_str,
                        docs_str,
                        ", ".join(str(x) for x in (vf.get("issue_types") or [])),
                        risk if risk is not None else "",
                    ]
                )
            for rcm in isum.get("rcm_entries") or []:
                rgstin = str(rcm.get("gstin") or "").upper()
                rinv = str(rcm.get("invoice_no") or "")
                rkey = (rgstin, rinv)
                if rkey in seen_rcm:
                    continue
                seen_rcm.add(rkey)
                rtax = _parse_decimal_or_none(rcm.get("total_tax"))
                cits = ", ".join(f"{c.get('file', '?')}:{c.get('row', '?')}" for c in (rcm.get("citations") or []))
                rcm_rows.append(
                    [
                        "RCM Review",
                        rcm.get("gstin", ""),
                        rcm.get("vendor_name", ""),
                        1,
                        "",
                        rcm.get("invoice_no", ""),
                        f"RCM ({rcm.get('currency', 'INR')}) @ {cits}",
                        rtax if rtax is not None else "",
                    ]
                )

    if followup_rows or rcm_rows:
        vf_sheet: list[list[Any]] = [
            [
                "Category",
                "Supplier GSTIN",
                "Vendor Name",
                "Issue Count",
                "Missing In GSTR-2B",
                "Affected Docs",
                "Issue Types / Notes",
                "Tax / ITC Amount",
            ]
        ]
        vf_sheet.extend(followup_rows)
        vf_sheet.extend(rcm_rows)
        sheets.append(("Vendor_Followup", vf_sheet))

    corr_path = working_dir / "correlations.json"
    if corr_path.is_file():
        corr_doc = _read_json_safe(corr_path, {})
        if isinstance(corr_doc, dict):
            ent_corrs = corr_doc.get("entity_convergence") or []
            actor_corrs = corr_doc.get("actor_control_bypass_patterns") or []
            if ent_corrs or actor_corrs:
                dc_rows: list[list[Any]] = [
                    [
                        "Correlation Type",
                        "Subject / Entity / Actor",
                        "Pattern Tier",
                        "Signal / Event Count",
                        "Check Kinds",
                        "Check Families",
                        "Linked Findings",
                        "Largest Individual Flag / Notes",
                    ]
                ]
                for ec in ent_corrs:
                    exp_map = ec.get("largest_flagged_amount_by_currency") or {}
                    exp_str = ", ".join(f"{c} {a}" for c, a in sorted(exp_map.items())) or "N/A"
                    dc_rows.append(
                        [
                            "Entity Convergence",
                            ec.get("display_name") or ec.get("entity_key", ""),
                            ec.get("pattern_tier", ""),
                            len(ec.get("distinct_check_kinds") or []),
                            ", ".join(ec.get("distinct_check_kinds") or []),
                            ", ".join(ec.get("distinct_check_families") or []),
                            ", ".join(ec.get("finding_ids") or []),
                            exp_str,
                        ]
                    )
                for ac in actor_corrs:
                    dc_rows.append(
                        [
                            "Repeat Actor Control Bypass",
                            ac.get("actor", ""),
                            ac.get("pattern_tier", ""),
                            ac.get("bypass_event_count", 0),
                            ", ".join(ac.get("distinct_check_kinds") or []),
                            "controls",
                            ", ".join(ac.get("finding_ids") or []),
                            ", ".join(ac.get("record_ids") or []),
                        ]
                    )
                sheets.append(("Detective_Correlations", dc_rows))

    dest = report_output_path(cdir, out_path or f"reports/{case_id}-report.xlsx", manifest)
    check_safe_private_dir(dest.parent, allow_non_private=allow_non_private or bool(case_meta.get("allow_non_private_dir", False)))
    written_sheets = write_multi_sheet_xlsx(dest, sheets)
    return {
        "status": "exported_xlsx",
        "xlsx_path": str(dest),
        "sheets": written_sheets,
        "findings_count": len(findings),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export FinDet case state to a formula-safe multi-sheet .xlsx workbook.")
    parser.add_argument("--case-dir", required=True)
    parser.add_argument("--out", default="", help="Optional output .xlsx path (defaults to <case-dir>/reports/<case-id>-report.xlsx).")
    parser.add_argument("--allow-non-private-dir", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        out_p = Path(args.out).expanduser() if args.out else None
        res = export_case_workbook(
            Path(args.case_dir),
            out_p,
            allow_non_private=bool(args.allow_non_private_dir),
        )
        append_journal_entry(Path(args.case_dir).expanduser(), {
            "action": "analysis", "tool": "export_excel.py", "status": res["status"],
            "summary": f"Exported the case workbook with {len(res['sheets'])} sheets.",
            "xlsx_path": res["xlsx_path"],
        })
    except (FileNotFoundError, OSError, ValueError, KeyError, TypeError, CaseError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
