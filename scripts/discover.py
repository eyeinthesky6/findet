#!/usr/bin/env python3
"""'Just Help Me' Discovery Controller & Data-Health Repair pipeline (#32).

Given a directory or list of files (no FinDet jargon or onboarding form needed):
  1. Discovers supported exports inside the authorized path without modifying originals.
  2. Diagnoses & safely repairs working copies in <workspace>/working/ (strips total/footer
     rows, normalizes currency/comma strings and mixed dates, logs every repair in SQLite).
  3. Classifies each export's economic role (pnl, ar_ap, invoices, bank_statement, payroll).
  4. Infers provisional management goals, runs the highest-value immediate checks
     (duplicates, CFO brief), and returns one clear Simple-mode brief + next smallest input.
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

from cfo_brief import build_cfo_brief  # noqa: E402
from checks.duplicates import check_duplicates  # noqa: E402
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
_FOOTER_RE = re.compile(r"^(?:grand\s+total|sub\s*-?total|total)\s*:?$", re.IGNORECASE)
_MONEY_CLEAN_RE = re.compile(r"(?:₹|Rs\.?|INR|USD|GBP|AED|\$|£|€|/-\s*$|\s+)", re.IGNORECASE)


def _classify_role(headers: list[str], filename: str) -> str:
    hset = {h.strip().lower().replace(" ", "_") for h in headers if h}
    fname = filename.lower()
    if {"revenue", "cogs"} <= hset or {"revenue", "opex"} <= hset or "pnl" in fname:
        return "pnl"
    if "ledger_side" in hset or ("days_overdue" in hset) or "arap" in fname or "ageing" in fname:
        return "ar_ap"
    if "invoice_id" in hset or "invoice_no" in hset or "bill" in fname or "invoice" in fname:
        return "invoices"
    if "payment_id" in hset or "debit" in hset or "credit" in hset or "bank" in fname or "statement" in fname:
        return "bank_statement"
    if "employee_id" in hset or "net_pay" in hset or "payroll" in fname:
        return "payroll"
    return "unknown"


def _normalize_money_cell(raw: str) -> tuple[str, bool]:
    txt = raw.strip()
    if not txt:
        return "", False
    # Handle bracketed negatives e.g. "(1,200.00)"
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


def _normalize_date_cell(raw: str) -> tuple[str, bool]:
    txt = raw.strip()
    if not txt or re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        return raw, False
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y"):
        dt = parse_optional_date(txt, fmt=fmt, field_name="date")
        if dt is not None:
            iso = dt.isoformat()
            return iso, (iso != txt)
    return raw, False


def discover_and_help(
    *,
    inputs: list[Path | str],
    company_id: str,
    entity: str,
    period: str,
    workspace_dir: Path | str,
    currency: str = "",
    mode: str = "simple",
) -> dict[str, Any]:
    """Discover sources, safely repair working copies, run top checks, and emit a CFO brief."""
    ws = workspace_write_path(Path(workspace_dir).expanduser())
    working_dir = workspace_write_path(ws / "working")
    working_dir.mkdir(parents=True, exist_ok=True)
    store = FinDetStateStore(ws)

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

    discovered: list[dict[str, Any]] = []
    repairs_applied: list[dict[str, Any]] = []
    inferred_currency = currency.strip().upper()
    store.upsert_company(company_id=company_id, name=entity, default_currency=inferred_currency or "INR", interaction_mode=mode)
    role_rows: dict[str, list[dict[str, Any]]] = {}

    for src in files:
        parsed = _read_raw_table(src, skip_rows=0)
        headers: list[str] = list(parsed["headers"] or [])
        raw_records: list[dict[str, Any]] = list(parsed["records"] or [])
        if not inferred_currency:
            hint = _suggest_currency_hint(headers, raw_records)
            if hint:
                inferred_currency = hint

        role = _classify_role(headers, src.name)
        cleaned_rows: list[dict[str, Any]] = []
        footers_dropped = 0
        money_cells_fixed = 0
        dates_fixed = 0
        sample_orig = ""
        sample_fixed = ""

        for idx, rec in enumerate(raw_records, start=2):
            vals = [str(rec.get(h) or "").strip() for h in headers]
            if not any(vals):
                continue
            if any(_FOOTER_RE.match(v) for v in vals if v):
                footers_dropped += 1
                continue
            new_row: dict[str, Any] = {"file": src.name, "row": idx}
            for h in headers:
                v = str(rec.get(h) or "").strip()
                h_low = h.lower()
                if any(tok in h_low for tok in ("amount", "revenue", "cogs", "opex", "balance", "cash", "paid", "tax")):
                    nv, changed = _normalize_money_cell(v)
                    if changed:
                        money_cells_fixed += 1
                        if not sample_orig:
                            sample_orig, sample_fixed = v, nv
                    v = nv
                elif "date" in h_low:
                    nv, changed = _normalize_date_cell(v)
                    if changed:
                        dates_fixed += 1
                        if not sample_orig:
                            sample_orig, sample_fixed = v, nv
                    v = nv
                new_row[h] = v
            cleaned_rows.append(new_row)

        # Write safe normalized working CSV (never touching original file)
        work_csv = workspace_write_path(working_dir / f"repaired_{src.stem}.csv")
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(cleaned_rows)
        atomic_write_text(work_csv, buf.getvalue())

        src_sha = sha256_file(src)
        discovered.append({
            "file": src.name,
            "role": role,
            "sha256": src_sha,
            "source_path": str(src),
            "rows_read": len(raw_records),
            "rows_repaired": len(cleaned_rows),
            "working_csv": str(work_csv),
        })
        role_rows.setdefault(role, []).extend(cleaned_rows)

        if footers_dropped or money_cells_fixed or dates_fixed:
            repair_summary = (
                f"Dropped {footers_dropped} total/footer row(s), normalized {money_cells_fixed} monetary cell(s) "
                f"and {dates_fixed} date cell(s) into working copy."
            )
            rep_entry = store.record_data_repair(
                company_id=company_id,
                repair_id=stable_hash({"file": str(src), "sha": src_sha})[:16],
                source_path=str(src),
                working_path=str(work_csv),
                issue_kind="mixed_formatting_and_footers",
                repair_tier="safe_normalization",
                original_sample=sample_orig,
                repaired_sample=sample_fixed,
                detail=repair_summary,
            )
            repairs_applied.append({**rep_entry, "file": src.name, "detail": repair_summary})

    cur = inferred_currency or "INR"
    store.upsert_company(company_id=company_id, name=entity, default_currency=cur, interaction_mode=mode)
    for disc_item in discovered:
        store.register_source(
            company_id=company_id,
            case_id="discovery",
            source_id=disc_item["file"],
            file_path=disc_item["source_path"],
            sha256=disc_item["sha256"],
            period=period,
        )

    # Ensure each row carries currency if omitted before running deterministic checks
    for rows in role_rows.values():
        for r in rows:
            if not str(r.get("currency") or "").strip():
                r["currency"] = cur

    # Run immediate highest-value checks
    duplicate_findings: list[dict[str, Any]] = []
    if role_rows.get("invoices"):
        dup_res = check_duplicates(role_rows["invoices"], default_currency=cur)
        duplicate_findings = dup_res.get("findings", [])
        for df in duplicate_findings:
            store.upsert_decision(
                company_id=company_id,
                decision_id=f"DUP-{df['id']}",
                case_id="discovery",
                title=f"Verify potential duplicate invoice ({df.get('excess_amount', '')} {cur})",
                impact_amount=str(df.get("excess_amount") or "0"),
                currency=cur,
                confidence_tier="verified",
                recommended_action=str(df.get("calculation") or "Confirm whether both bills should be paid."),
                citations=list(df.get("citations") or []),
            )

    cash_bal: str | None = None
    if role_rows.get("bank_statement"):
        # Derive net bank total or closing balance if provided
        closing = next((r.get("closing_balance") for r in reversed(role_rows["bank_statement"]) if r.get("closing_balance")), None)
        if closing:
            cash_bal = str(closing)
        else:
            net = sum((Decimal(str(r.get("amount") or "0")) for r in role_rows["bank_statement"]), Decimal("0"))
            cash_bal = str(net)

    brief = build_cfo_brief(
        company_id=company_id,
        entity=entity,
        period=period,
        currency=cur,
        pnl_rows=role_rows.get("pnl"),
        ar_ap_rows=role_rows.get("ar_ap"),
        cash_balance=cash_bal,
        store_dir=ws,
        mode=mode,
    )

    if brief["kpis"].get("ar_overdue") and Decimal(brief["kpis"]["ar_overdue"]) > 0:
        store.upsert_goal(
            company_id=company_id,
            goal_id="GOAL-AR-RECOVERY",
            title="Collect overdue customer receivables to protect liquidity",
            category="working_capital",
            target_value=brief["kpis"]["ar_overdue"],
            priority=1,
            source_type="inferred_hypothesis",
        )

    return {
        "company_id": company_id,
        "currency": cur,
        "discovered_files": discovered,
        "repairs_applied": repairs_applied,
        "duplicate_findings_count": len(duplicate_findings),
        "brief": brief,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="FinDet 'Just Help Me' discovery controller and safe data-repair runner.")
    p.add_argument("--input", action="append", required=True, help="Authorized file or folder path (repeatable).")
    p.add_argument("--workspace-dir", required=True, help="Private writable FinDet workspace.")
    p.add_argument("--company-id", required=True)
    p.add_argument("--entity", required=True)
    p.add_argument("--period", required=True)
    p.add_argument("--currency", default="")
    p.add_argument("--mode", default="simple", choices=("simple", "guided", "advanced"))
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        res = discover_and_help(
            inputs=args.input,
            company_id=args.company_id,
            entity=args.entity,
            period=args.period,
            workspace_dir=args.workspace_dir,
            currency=args.currency,
            mode=args.mode,
        )
    except (FinDataError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
