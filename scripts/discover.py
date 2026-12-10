#!/usr/bin/env python3
"""Schema-agnostic folder inspection & explicit-spec safe normalization (#32).

Design boundary:
  - Semantic understanding (what a file represents, which columns are money/dates,
    which checks to run) is performed by the **agent**, not hardcoded Python regexes.
  - This module provides two deterministic primitives for the agent:
      1. `inspect`: safely reads authorized files via `map_table._read_raw_table`,
         returning headers, sample rows, SHA-256 hashes, and existing SQLite
         `control-context` so the agent can decide what the files mean.
      2. `normalize`: applies reversible Tier-1 formatting normalization (currency
         symbols/commas, mixed date formats, exact summary/footer rows) ONLY on
         columns and rules explicitly specified by the agent, writing to
         `<workspace>/working/` without modifying original files.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from finmath import (  # noqa: E402
    FinDataError,
    atomic_write_text,
    parse_optional_date,
    sha256_file,
    workspace_write_path,
)
from map_table import _read_raw_table, _suggest_currency_hint  # noqa: E402
from state_store import FinDetStateStore, stable_hash  # noqa: E402

_SUPPORTED_SUFFIXES = frozenset({".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".ods", ".json", ".jsonl", ".pdf"})
_MONEY_CLEAN_RE = re.compile(r"(?:₹|Rs\.?|INR|USD|GBP|AED|\$|£|€|/-\s*$|\s+)", re.IGNORECASE)
_DEFAULT_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y")


def _normalize_money_cell(raw: str) -> tuple[str, bool]:
    txt = raw.strip()
    if not txt:
        return "", False
    neg = txt.startswith("(") and txt.endswith(")")
    inner = txt[1:-1].strip() if neg else txt
    cleaned = _MONEY_CLEAN_RE.sub("", inner).replace(",", "")
    if not cleaned or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", cleaned):
        return raw, False
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return raw, False
    if neg and dec > 0:
        dec = -dec
    norm = format(dec, "f")
    return norm, (norm != raw.strip())


def _normalize_date_cell(raw: str, date_formats: tuple[str, ...]) -> tuple[str, bool]:
    txt = raw.strip()
    if not txt or re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        return raw, False
    for fmt in date_formats:
        dt = parse_optional_date(txt, fmt=fmt, field_name="date")
        if dt is not None:
            iso = dt.isoformat()
            return iso, (iso != txt)
    return raw, False


def inspect_sources(
    *,
    inputs: list[Path | str],
    workspace_dir: Path | str | None = None,
    company_id: str = "",
    sample_rows: int = 5,
) -> dict[str, Any]:
    """Inspect authorized files/folders and return compact packets for agent reasoning."""
    files: list[Path] = []
    for item in inputs:
        p = Path(item).expanduser().resolve()
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and child.suffix.lower() in _SUPPORTED_SUFFIXES:
                    files.append(child)
        elif p.is_file():
            files.append(p)
        else:
            raise FinDataError(f"Authorized source not found: '{p}'.")

    if not files:
        raise FinDataError("No supported financial files (.csv, .xlsx, .pdf, .json, etc.) found.")

    packets: list[dict[str, Any]] = []
    for src in files:
        parsed = _read_raw_table(src, skip_rows=0)
        headers = list(parsed["headers"] or [])
        records = list(parsed["records"] or [])
        packets.append({
            "file": src.name,
            "resolved_path": str(src),
            "sha256": sha256_file(src),
            "detected_format": parsed["detected_format"],
            "total_rows": parsed["total_rows"],
            "suggested_skip_rows": parsed["suggested_skip_rows"],
            "suggested_currency_hint": _suggest_currency_hint(headers, records),
            "conversion_notice": parsed.get("conversion_notice"),
            "headers": headers,
            "sample_rows": records[: max(1, int(sample_rows))],
        })

    control_context: dict[str, Any] | None = None
    if workspace_dir and company_id:
        store = FinDetStateStore(workspace_dir)
        try:
            control_context = store.load_control_context(company_id)
        except FinDataError:
            control_context = None

    return {
        "files_count": len(packets),
        "files": packets,
        "control_context": control_context,
    }


def normalize_working_copy(
    *,
    input_path: Path | str,
    workspace_dir: Path | str,
    company_id: str,
    money_cols: list[str] | None = None,
    date_cols: list[str] | None = None,
    drop_footer_labels: list[str] | None = None,
    skip_rows: int = 0,
    date_formats: tuple[str, ...] = _DEFAULT_DATE_FORMATS,
) -> dict[str, Any]:
    """Safely normalize agent-specified columns into `<workspace>/working/` without altering originals."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        raise FinDataError(f"Source file not found: '{src}'.")

    ws = workspace_write_path(Path(workspace_dir).expanduser())
    working_dir = workspace_write_path(ws / "working")
    working_dir.mkdir(parents=True, exist_ok=True)
    store = FinDetStateStore(ws)

    parsed = _read_raw_table(src, skip_rows=skip_rows)
    headers = list(parsed["headers"] or [])
    raw_records = list(parsed["records"] or [])

    m_cols = {c.strip() for c in (money_cols or []) if c.strip()}
    d_cols = {c.strip() for c in (date_cols or []) if c.strip()}
    footer_tokens = {lbl.strip().casefold() for lbl in (drop_footer_labels or []) if lbl.strip()}

    cleaned_rows: list[dict[str, Any]] = []
    footers_dropped = 0
    money_cells_fixed = 0
    dates_fixed = 0
    sample_orig = ""
    sample_fixed = ""

    for rec in raw_records:
        vals = [str(rec.get(h) or "").strip() for h in headers]
        if not any(vals):
            continue
        if footer_tokens and any(v.rstrip(":").strip().casefold() in footer_tokens for v in vals if v):
            footers_dropped += 1
            continue
        new_row: dict[str, Any] = {}
        for h in headers:
            v = str(rec.get(h) or "").strip()
            if h in m_cols:
                nv, changed = _normalize_money_cell(v)
                if changed:
                    money_cells_fixed += 1
                    if not sample_orig:
                        sample_orig, sample_fixed = v, nv
                v = nv
            elif h in d_cols:
                nv, changed = _normalize_date_cell(v, date_formats)
                if changed:
                    dates_fixed += 1
                    if not sample_orig:
                        sample_orig, sample_fixed = v, nv
                v = nv
            new_row[h] = v
        cleaned_rows.append(new_row)

    work_csv = workspace_write_path(working_dir / f"repaired_{src.stem}.csv")
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(cleaned_rows)
    atomic_write_text(work_csv, buf.getvalue())

    src_sha = sha256_file(src)
    repair_record: dict[str, Any] | None = None
    if footers_dropped or money_cells_fixed or dates_fixed:
        # Ensure company row exists if caller hasn't initialized it yet
        try:
            store.load_control_context(company_id)
        except FinDataError:
            store.upsert_company(company_id=company_id, name=company_id, default_currency="INR")
        detail = (
            f"Dropped {footers_dropped} footer row(s), normalized {money_cells_fixed} monetary cell(s) "
            f"and {dates_fixed} date cell(s) on agent-specified columns."
        )
        repair_record = store.record_data_repair(
            company_id=company_id,
            repair_id=stable_hash({"file": str(src), "sha": src_sha, "m": sorted(m_cols), "d": sorted(d_cols)})[:16],
            source_path=str(src),
            working_path=str(work_csv),
            issue_kind="explicit_working_normalization",
            repair_tier="safe_normalization",
            original_sample=sample_orig,
            repaired_sample=sample_fixed,
            detail=detail,
        )

    return {
        "source_file": src.name,
        "source_sha256": src_sha,
        "working_csv": str(work_csv),
        "rows_in": len(raw_records),
        "rows_out": len(cleaned_rows),
        "footers_dropped": footers_dropped,
        "money_cells_fixed": money_cells_fixed,
        "dates_fixed": dates_fixed,
        "repair_logged": repair_record,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Schema-agnostic source inspection and explicit working-copy normalization.")
    sub = p.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect authorized files/folders and return compact packets for the agent.")
    p_ins.add_argument("--input", action="append", required=True, help="Authorized file or folder path (repeatable).")
    p_ins.add_argument("--workspace-dir", default="")
    p_ins.add_argument("--company-id", default="")
    p_ins.add_argument("--sample-rows", type=int, default=5)

    p_norm = sub.add_parser("normalize", help="Normalize explicit agent-specified money/date columns into working/.")
    p_norm.add_argument("--input", required=True)
    p_norm.add_argument("--workspace-dir", required=True)
    p_norm.add_argument("--company-id", required=True)
    p_norm.add_argument("--money-cols", default="", help="Comma-separated column names to normalize as Decimal.")
    p_norm.add_argument("--date-cols", default="", help="Comma-separated column names to normalize to ISO YYYY-MM-DD.")
    p_norm.add_argument("--drop-footer-labels", default="", help="Comma-separated exact summary labels to drop (e.g. 'Grand Total,Total').")
    p_norm.add_argument("--skip-rows", type=int, default=0)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "inspect":
            res: dict[str, Any] = inspect_sources(
                inputs=args.input,
                workspace_dir=args.workspace_dir or None,
                company_id=args.company_id,
                sample_rows=args.sample_rows,
            )
        elif args.command == "normalize":
            res = normalize_working_copy(
                input_path=args.input,
                workspace_dir=args.workspace_dir,
                company_id=args.company_id,
                money_cols=[c.strip() for c in args.money_cols.split(",") if c.strip()],
                date_cols=[c.strip() for c in args.date_cols.split(",") if c.strip()],
                drop_footer_labels=[c.strip() for c in args.drop_footer_labels.split(",") if c.strip()],
                skip_rows=args.skip_rows,
            )
        else:
            raise FinDataError(f"Unsupported command: {args.command}")
    except (FinDataError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
