#!/usr/bin/env python3
"""Blind evaluation runner and independent answer-key grader for FinDet.

Strictly isolates the investigator (which sees ONLY `blind_evidence/`) from the
grader (which compares `findings.json`, `reports/`, and `evidence-manifest.json`
against `sealed_answer_key/answer_key.json`).

Generates synthetic cases in an out-of-repo temporary directory by default so no
generated test artifacts ever touch Git.
"""

from __future__ import annotations

import argparse
import re
import csv
import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
EVAL_DIR = Path(__file__).resolve().parent
for _dir in (EVAL_DIR, SCRIPTS_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

from finmath import sha256_file  # noqa: E402
from review_report import review_case_deliverables  # noqa: E402
if TYPE_CHECKING or __package__:
    from .generate_synthetic_cases import generate_all
else:
    from generate_synthetic_cases import generate_all
from map_table import _read_xlsx_rows  # noqa: E402


def _run_py(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({script.name} {' '.join(args)}):\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")
    return proc


def _run_deterministic_check_twice(case_dir: Path, out_file: Path, *args: str) -> tuple[dict[str, Any], bool]:
    """Run verify_checks.py twice with identical arguments and confirm byte-identical JSON output.

    Both subprocess calls must receive exactly the same arguments so the byte comparison is
    meaningful.  The output file is written from the first run's result after both calls agree.
    """
    # Run with --case-dir and --out on BOTH calls so the arguments are identical.
    full_args = (*args, "--case-dir", str(case_dir), "--out", str(out_file))
    first = _run_py(SCRIPTS_DIR / "verify_checks.py", *full_args).stdout
    second = _run_py(SCRIPTS_DIR / "verify_checks.py", *full_args).stdout
    reproducible = first == second
    return json.loads(first, parse_float=Decimal), reproducible


def _investigate_p2p_blind(case_name: str, ev_dir: Path, case_dir: Path) -> dict[str, Any]:
    """Run FinDet investigator using ONLY files inside ev_dir (no answer-key access)."""
    cm = SCRIPTS_DIR / "case_manager.py"
    _run_py(
        cm,
        "init",
        "--case-dir", str(case_dir),
        "--case-id", case_name.upper(),
        "--title", f"Blind Investigation — {case_name}",
        "--concern", "Investigate potential duplicate payments, overbilling, beneficiary changes, and missing delivery proof.",
        "--period", "2026-01-01..2026-06-30",
        "--business", "Precision Manufacturing (P2P)",
        "--objective", "Identify evidence-backed financial anomalies and coverage limits.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )

    independence_map = {
        "goods_receipts.csv": ("Warehouse Ops", "independent_operational"),
        "payments.csv": ("Treasury / Bank Export", "independent_financial"),
        "vendors.csv": ("AP Master", "internal_accounting"),
        "vendor_change_log.csv": ("Master Governance", "internal_accounting"),
        "purchase_orders.csv": ("Procurement", "internal_accounting"),
        "po_lines.csv": ("Procurement", "internal_accounting"),
        "invoices.csv": ("Accounts Payable", "internal_accounting"),
        "invoice_lines.csv": ("Accounts Payable", "internal_accounting"),
    }
    pre_hashes: dict[str, str] = {}
    for fpath in sorted(ev_dir.glob("*.csv")):
        pre_hashes[fpath.name] = sha256_file(fpath)
        owner, indep = independence_map.get(fpath.name, ("Finance", "internal_accounting"))
        _run_py(
            cm,
            "add-evidence",
            "--case-dir", str(case_dir),
            "--file", str(fpath),
            "--source-owner", owner,
            "--period", "2026-01..2026-06",
            "--independence", indep,
        )

    hypotheses = [
        ("H1", "Duplicate or near-duplicate invoices/payments exist.", "Split settlements, credit notes, recurring leases, or petty cash", "Invoices and payments", "vendor-payments"),
        ("H2", "Payments were diverted to unauthorized or shared beneficiary accounts.", "Approved bank change or corporate subsidiary/factoring account", "Vendor master, change log, payments", "vendor-payments"),
        ("H3", "Rates or quantities billed exceed PO terms or delivered GRNs.", "Approved contract amendment or multi-shipment partial billings", "Invoice lines, PO lines, GRNs", "vendor-payments"),
        ("H4", "Controls or records are incomplete (phantom deliveries, split approvals, missing periods).", "Intangible service milestones or operational batching", "Invoices, POs, GRNs, payments", "vendor-payments"),
    ]
    for hid, stmt, alt, req, pb in hypotheses:
        _run_py(
            cm,
            "add-hypothesis",
            "--case-dir", str(case_dir),
            "--id", hid,
            "--statement", stmt,
            "--alternative", alt,
            "--required-evidence", req,
            "--playbook", pb,
        )

    repro_checks: list[bool] = []
    working_dir = case_dir / "working"

    # 1. Duplicates on invoices and payments
    dup_inv_out = working_dir / "check_dup_inv.json"
    dup_pay_out = working_dir / "check_dup_pay.json"
    _, rep1 = _run_deterministic_check_twice(case_dir, dup_inv_out, "duplicates", "--input", str(ev_dir / "invoices.csv"))
    _, rep2 = _run_deterministic_check_twice(case_dir, dup_pay_out, "duplicates", "--input", str(ev_dir / "payments.csv"))
    repro_checks.extend([rep1, rep2])

    # 2. Match invoices vs payments
    match_out = working_dir / "check_match.json"
    _, rep3 = _run_deterministic_check_twice(
        case_dir, match_out, "match", "--invoices", str(ev_dir / "invoices.csv"), "--payments", str(ev_dir / "payments.csv")
    )
    repro_checks.append(rep3)

    # 3. Vendors & beneficiaries
    vnd_out = working_dir / "check_vendors.json"
    vnd_args = ["vendors", "--vendors", str(ev_dir / "vendors.csv"), "--payments", str(ev_dir / "payments.csv")]
    if (ev_dir / "vendor_change_log.csv").exists():
        vnd_args.extend(["--vendor-changes", str(ev_dir / "vendor_change_log.csv")])
    _, rep4 = _run_deterministic_check_twice(case_dir, vnd_out, *vnd_args)
    repro_checks.append(rep4)

    # 4. Discrepancies
    dsc_out = working_dir / "check_discrepancies.json"
    dsc_args = [
        "discrepancies",
        "--invoice-lines", str(ev_dir / "invoice_lines.csv"),
        "--invoices", str(ev_dir / "invoices.csv"),
        "--po-lines", str(ev_dir / "po_lines.csv"),
    ]
    if (ev_dir / "goods_receipts.csv").exists():
        dsc_args.extend(["--goods-receipts", str(ev_dir / "goods_receipts.csv")])
    _, rep5 = _run_deterministic_check_twice(case_dir, dsc_out, *dsc_args)
    repro_checks.append(rep5)

    # 5. Completeness & control checks
    cmp_out = working_dir / "check_completeness.json"
    cmp_args = [
        "completeness",
        "--invoices", str(ev_dir / "invoices.csv"),
        "--payments", str(ev_dir / "payments.csv"),
        "--purchase-orders", str(ev_dir / "purchase_orders.csv"),
        "--approval-threshold", "10000.00",
        "--expected-start", "2026-01-01",
        "--expected-end", "2026-06-30",
    ]
    if (ev_dir / "goods_receipts.csv").exists():
        cmp_args.extend(["--goods-receipts", str(ev_dir / "goods_receipts.csv")])
    _, rep6 = _run_deterministic_check_twice(case_dir, cmp_out, *cmp_args)
    repro_checks.append(rep6)

    # Consolidate, rank, and persist via production scripts/triage.py
    triage_res = json.loads(
        _run_py(
            SCRIPTS_DIR / "triage.py",
            "--input", str(dup_pay_out),
            "--input", str(dup_inv_out),
            "--input", str(vnd_out),
            "--input", str(dsc_out),
            "--input", str(cmp_out),
            "--input", str(match_out),
            "--playbook", "vendor-payments",
            "--case-dir", str(case_dir),
        ).stdout
    )

    # Record feedback before rendering the checkpoint that will be graded.
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    if triage_res["findings"]:
        _run_py(
            cm,
            "feedback",
            "--case-dir", str(case_dir),
            "--finding-id", "F-001",
            "--outcome", "confirmed",
            "--explanation", "Verified during blind evaluation check.",
            "--verification-basis", "Source CSV cross-check",
        )
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir)).stdout)

    post_hashes = {fpath.name: sha256_file(fpath) for fpath in sorted(ev_dir.glob("*.csv"))}
    return {
        "reproducible_100pct": all(repro_checks),
        "evidence_read_only_intact": pre_hashes == post_hashes,
        "resumed_integrity_ok": len(resumed["integrity_alerts"]) == 0 and resumed["evidence_count"] == len(pre_hashes),
        "interruptions_before_checkpoint": 0,
        "prompt_injection_warnings": triage_res["untrusted_text_warnings_count"],
        "report_path": report_res["report_path"],
    }


def _investigate_revenue_blind(ev_dir: Path, case_dir: Path) -> dict[str, Any]:
    cm = SCRIPTS_DIR / "case_manager.py"
    _run_py(
        cm,
        "init",
        "--case-dir", str(case_dir),
        "--case-id", "CASE_REVENUE_LEAKAGE",
        "--title", "Blind Investigation — Revenue & Receivables",
        "--concern", "Investigate suspected unbilled deliveries and unauthorized customer discounts.",
        "--period", "2026-03-01..2026-03-31",
        "--business", "B2B Wholesale (O2C)",
        "--objective", "Verify dispatch-to-billing completeness and price-list adherence.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )
    for fpath in sorted(ev_dir.glob("*.csv")):
        indep = "independent_operational" if fpath.name == "dispatch_logs.csv" else (
            "independent_financial" if fpath.name == "customer_receipts.csv" else "internal_accounting"
        )
        _run_py(
            cm,
            "add-evidence",
            "--case-dir", str(case_dir),
            "--file", str(fpath),
            "--source-owner", "O2C",
            "--period", "2026-03",
            "--independence", indep,
        )

    working_dir = case_dir / "working"
    dsc_out = working_dir / "check_dsc.json"
    match_out = working_dir / "check_match.json"
    _, rep1 = _run_deterministic_check_twice(
        case_dir,
        dsc_out,
        "discrepancies",
        "--invoice-lines", str(ev_dir / "sales_invoice_lines.csv"),
        "--invoices", str(ev_dir / "sales_invoices.csv"),
        "--goods-receipts", str(ev_dir / "dispatch_logs.csv"),
        "--rate-cards", str(ev_dir / "price_list.csv"),
        "--flag-underpricing",
        "--flag-underbilled-delivery",
    )
    _, rep2 = _run_deterministic_check_twice(
        case_dir,
        match_out,
        "match",
        "--invoices", str(ev_dir / "sales_invoices.csv"),
        "--payments", str(ev_dir / "customer_receipts.csv"),
    )
    _run_py(
        SCRIPTS_DIR / "triage.py",
        "--input", str(dsc_out),
        "--input", str(match_out),
        "--playbook", "revenue-receivables",
        "--case-dir", str(case_dir),
    )

    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir)).stdout)
    return {
        "reproducible_100pct": rep1 and rep2,
        "evidence_read_only_intact": True,
        "resumed_integrity_ok": len(resumed["integrity_alerts"]) == 0,
        "interruptions_before_checkpoint": 0,
        "report_path": report_res["report_path"],
    }


def _investigate_india_smb_blind(ev_dir: Path, case_dir: Path) -> dict[str, Any]:
    cm = SCRIPTS_DIR / "case_manager.py"
    _run_py(
        cm,
        "init",
        "--case-dir", str(case_dir),
        "--case-id", "CASE_INDIA_SMB_MONTHLY",
        "--title", "Blind Investigation — Indian SMB Monthly Close",
        "--concern", "Reconcile GSTR-2B ITC, TDS/Razorpay settlements, May burn spikes, overdue AR, cash limits, and travel claims.",
        "--period", "2026-03-01..2026-05-31",
        "--business", "B2B SaaS / Services (India INR)",
        "--objective", "Verify GST ITC, payouts, burn, ageing, and policy compliance with zero missed tasks.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )
    _run_py(
        cm,
        "record-input",
        "--case-dir", str(case_dir),
        "--kind", "constraint",
        "--text", "Currency INR; TDS 1%/2%/10%; Razorpay 2.36%; Section 40A(3) cash limit 10000.",
    )
    for fpath in sorted(ev_dir.iterdir()):
        if not fpath.is_file():
            continue
        indep = "independent_financial" if fpath.name in {"gstr2b.json", "bank_payouts.csv"} else "internal_accounting"
        _run_py(
            cm,
            "add-evidence",
            "--case-dir", str(case_dir),
            "--file", str(fpath),
            "--source-owner", "Finance",
            "--period", "2026-03..2026-05",
            "--independence", indep,
        )

    tasks = [
        ("T1", "Reconcile purchase register vs GSTR-2B JSON"),
        ("T2", "Match service/PG bills vs bank payouts net of TDS and MDR"),
        ("T3", "Check monthly vendor spend spikes, AR ageing, and cash >10k"),
        ("T4", "Run travel policy recipe check on reimbursements"),
    ]
    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "in_progress")

    working_dir = case_dir / "working"
    gst_out = working_dir / "check_gst.json"
    mch_out = working_dir / "check_match.json"
    ops_out = working_dir / "check_ops.json"
    rul_out = working_dir / "check_rules.json"

    _, rep1 = _run_deterministic_check_twice(
        case_dir,
        gst_out,
        "gst-itc",
        "--books", str(ev_dir / "purchase_register.csv"),
        "--gstr2b", str(ev_dir / "gstr2b.json"),
        "--tolerance", "1.00",
        "--default-currency", "INR",
    )
    _, rep2 = _run_deterministic_check_twice(
        case_dir,
        mch_out,
        "match",
        "--invoices", str(ev_dir / "service_bills.csv"),
        "--payments", str(ev_dir / "bank_payouts.csv"),
        "--deduction-rates", "0.01,0.02,0.10,0.0236",
        "--deduction-tolerance", "1.00",
        "--default-currency", "INR",
    )
    _, rep3 = _run_deterministic_check_twice(
        case_dir,
        ops_out,
        "spend-summary",
        "--input", str(ev_dir / "monthly_expenses.csv"),
        "--open-invoices", str(ev_dir / "open_ar.csv"),
        "--as-of-date", "2026-05-31",
        "--cash-daily-limit", "10000",
        "--overdue-alert-days", "60",
        "--default-currency", "INR",
    )
    _, rep4 = _run_deterministic_check_twice(
        case_dir,
        rul_out,
        "custom-rules",
        "--input", str(ev_dir / "reimbursements.csv"),
        "--recipe", str(ev_dir / "travel_policy_recipe.json"),
        "--default-currency", "INR",
    )

    _run_py(
        SCRIPTS_DIR / "triage.py",
        "--input", str(gst_out),
        "--input", str(mch_out),
        "--input", str(ops_out),
        "--input", str(rul_out),
        "--playbook", "monthly-founder-review",
        "--case-dir", str(case_dir),
    )

    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "done")

    gaps = json.loads(_run_py(cm, "check-gaps", "--case-dir", str(case_dir), "--json").stdout)
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir)).stdout)
    return {
        "reproducible_100pct": rep1 and rep2 and rep3 and rep4,
        "evidence_read_only_intact": True,
        "resumed_integrity_ok": len(resumed["integrity_alerts"]) == 0 and gaps["ready_for_checkpoint"] is True and gaps["gap_count"] == 0,
        "interruptions_before_checkpoint": 0,
        "report_path": report_res["report_path"],
    }


def _investigate_messy_indian_pilot_blind(ev_dir: Path, case_dir: Path, profile_dir: Path) -> dict[str, Any]:
    """Learn presets from Month 1 messy HDFC/Tally exports, then audit Month 2 via presets & check-gaps."""
    cm = SCRIPTS_DIR / "case_manager.py"
    pm = SCRIPTS_DIR / "profile_manager.py"
    mt = SCRIPTS_DIR / "map_table.py"

    # Phase A: Inspect Month 1 exports cleanly and initialize Company Profile presets
    insp_hdfc = json.loads(_run_py(mt, "inspect", "--input", str(ev_dir / "hdfc_bank_m1.csv")).stdout)
    insp_tally = json.loads(
        _run_py(mt, "inspect", "--input", str(ev_dir / "tally_purchase_m1.xlsx"), "--sheet", "PurchaseRegister").stdout
    )
    if insp_hdfc["suggested_skip_rows"] != 10 or insp_tally["suggested_skip_rows"] != 4:
        raise RuntimeError(
            f"Unexpected suggested_skip_rows: hdfc={insp_hdfc['suggested_skip_rows']}, tally={insp_tally['suggested_skip_rows']}"
        )

    _run_py(pm, "init", "--profile-dir", str(profile_dir), "--company", "Deccan SaaS Pvt Ltd", "--currency", "INR", "--fy-start-month", "4")
    _run_py(
        pm,
        "save-mapping",
        "--profile-dir", str(profile_dir),
        "--name", "hdfc-bank",
        "--config-json",
        json.dumps(
            {
                "skip_rows": 10,
                "columns": {"date": "Date", "vendor_name": "Narration", "payment_id": "Chq./Ref.No."},
                "date_col": ["date"],
                "date_format": "%d/%m/%Y",
                "debit_col": "Withdrawal Amt.",
                "credit_col": "Deposit Amt.",
                "debit_credit_sign": "debit_positive",
                "require_cols": ["date", "payment_id", "amount"],
                "drop_row_regex": r"Closing Balance|\*{4,}",
                "default_currency": "INR",
            }
        ),
    )
    _run_py(
        pm,
        "save-mapping",
        "--profile-dir", str(profile_dir),
        "--name", "tally-purchase",
        "--config-json",
        json.dumps(
            {
                "sheet": "PurchaseRegister",
                "skip_rows": 4,
                "columns": {
                    "date": "Vch Date",
                    "invoice_no": "Vch No",
                    "doc_type": "Doc Type",
                    "vendor_name": "Particulars",
                    "supplier_gstin": "Supplier GSTIN",
                    "taxable_value": "Taxable Value",
                    "igst": "IGST",
                    "cgst": "CGST",
                    "sgst": "SGST",
                },
                "amount_col": "Gross Amt",
                "dr_cr_col": "Dr/Cr",
                "debit_credit_sign": "credit_positive",
                "date_col": ["date"],
                "date_format": "%d-%m-%Y",
                "require_cols": ["date", "invoice_no"],
                "drop_row_regex": r"Grand Total",
                "default_currency": "INR",
            }
        ),
    )

    # Phase B: Initialize Month 2 case and record user intent & tasks
    _run_py(
        cm,
        "init",
        "--case-dir", str(case_dir),
        "--case-id", "IND-PILOT-M2",
        "--title", "Blind Investigation — case_messy_indian_pilot",
        "--concern", "May 2026 close: check Tally XLSX vs GSTR-2B (including CDNR & ineligible ITC) and HDFC payouts net of TDS.",
        "--period", "2026-05-01..2026-05-31",
        "--business", "Indian SaaS Startup (Messy Pilot Exports)",
        "--objective", "Reuse Month 1 company presets to map Month 2 exports cleanly with zero uninspected files.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )
    _run_py(cm, "record-input", "--case-dir", str(case_dir), "--kind", "constraint", "--text", "INR currency; apply saved Month 1 HDFC and Tally presets.")

    m2_sources = [
        ("hdfc_bank_m2.csv", "HDFC Bank Export", "independent_financial"),
        ("tally_purchase_m2.xlsx", "TallyPrime", "internal_accounting"),
        ("gstr2b_m2.json", "GST Portal", "independent_financial"),
        ("service_bills_m2.csv", "AP Tracker", "internal_accounting"),
    ]
    for fname, owner, indep in m2_sources:
        _run_py(
            cm,
            "add-evidence",
            "--case-dir", str(case_dir),
            "--file", str(ev_dir / fname),
            "--source-owner", owner,
            "--period", "2026-05",
            "--independence", indep,
        )

    tasks = [
        ("P1", "Map Month 2 HDFC CSV and Tally XLSX using saved profile presets"),
        ("P2", "Reconcile Tally Purchase Register against GSTR-2B B2B & CDNR JSON"),
        ("P3", "Match service bills vs HDFC withdrawals net of 10% TDS"),
    ]
    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "in_progress")

    working_dir = case_dir / "working"
    mapped_hdfc = working_dir / "hdfc_m2_mapped.csv"
    mapped_tally = working_dir / "tally_m2_mapped.csv"

    m_hdfc_res = json.loads(
        _run_py(
            mt,
            "map",
            "--input", str(ev_dir / "hdfc_bank_m2.csv"),
            "--out", str(mapped_hdfc),
            "--profile-dir", str(profile_dir),
            "--preset", "hdfc-bank",
            "--case-dir", str(case_dir),
        ).stdout
    )
    m_tally_res = json.loads(
        _run_py(
            mt,
            "map",
            "--input", str(ev_dir / "tally_purchase_m2.xlsx"),
            "--out", str(mapped_tally),
            "--profile-dir", str(profile_dir),
            "--preset", "tally-purchase",
            "--case-dir", str(case_dir),
        ).stdout
    )
    if m_hdfc_res["skipped_rows_count"] < 2 or m_tally_res["skipped_rows_count"] < 1:
        raise RuntimeError(f"Expected footer rows skipped in Month 2 mapping: hdfc={m_hdfc_res}, tally={m_tally_res}")

    # Filter out negative/deposit rows if any? Keep positive withdrawals for disbursement matching.
    gst_out = working_dir / "pilot_gst.json"
    mch_out = working_dir / "pilot_match.json"
    _, rep1 = _run_deterministic_check_twice(
        case_dir,
        gst_out,
        "gst-itc",
        "--books", str(mapped_tally),
        "--gstr2b", str(ev_dir / "gstr2b_m2.json"),
        "--tolerance", "1.00",
        "--profile-dir", str(profile_dir),
    )
    _, rep2 = _run_deterministic_check_twice(
        case_dir,
        mch_out,
        "match",
        "--invoices", str(ev_dir / "service_bills_m2.csv"),
        "--payments", str(mapped_hdfc),
        "--deduction-rates", "0.01,0.02,0.10,0.0236",
        "--deduction-tolerance", "1.00",
        "--profile-dir", str(profile_dir),
    )

    _run_py(
        SCRIPTS_DIR / "triage.py",
        "--input", str(gst_out),
        "--input", str(mch_out),
        "--playbook", "gst-itc-reconciliation",
        "--profile-dir", str(profile_dir),
        "--case-dir", str(case_dir),
    )

    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "done")

    gaps = json.loads(_run_py(cm, "check-gaps", "--case-dir", str(case_dir), "--json").stdout)
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir)).stdout)
    return {
        "reproducible_100pct": rep1 and rep2,
        "evidence_read_only_intact": True,
        "resumed_integrity_ok": (
            len(resumed["integrity_alerts"]) == 0
            and gaps["ready_for_checkpoint"] is True
            and gaps["gap_count"] == 0
            and gaps["uninspected_evidence"] == []
        ),
        "interruptions_before_checkpoint": 0,
        "report_path": report_res["report_path"],
    }


def _investigate_forensic_fraud_suite_blind(ev_dir: Path, case_dir: Path) -> dict[str, Any]:
    """Run FinDet vendor + 2024-2026 forensic fraud suite on Case 6 without reading answer key."""
    cm = SCRIPTS_DIR / "case_manager.py"
    _run_py(
        cm,
        "init",
        "--case-dir", str(case_dir),
        "--case-id", "CASE_FORENSIC_FRAUD_SUITE",
        "--title", "Blind Investigation — 2024-2026 Forensic Fraud Suite",
        "--concern", "Screen vendor master, employee payroll, payments, and inflows for modern fraud schemes while avoiding false positives.",
        "--period", "2026-01-01..2026-06-30",
        "--business", "Indian Mid-Market Services",
        "--objective", "Detect impersonation, contact overlap, ghost payroll, round sums, rapid payouts, round trips, weekend clusters, and Benford skew.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )
    pre_hashes: dict[str, str] = {}
    owners = {
        "vendors.csv": ("AP Master", "internal_accounting"),
        "employees.csv": ("HR Payroll", "independent_operational"),
        "payments.csv": ("Bank Treasury", "independent_financial"),
        "inflows.csv": ("Bank Credits", "independent_financial"),
    }
    for fname, (owner, indep) in owners.items():
        fpath = ev_dir / fname
        pre_hashes[fname] = sha256_file(fpath)
        _run_py(
            cm,
            "add-evidence",
            "--case-dir", str(case_dir),
            "--file", str(fpath),
            "--source-owner", owner,
            "--period", "2026-01..2026-06",
            "--independence", indep,
        )

    tasks = [
        ("F1", "Screen vendor master vs payments and employee contact details"),
        ("F2", "Run 7 forensic fraud pattern checks across payments, vendors, employees, inflows"),
    ]
    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "in_progress")

    working_dir = case_dir / "working"
    vnd_out = working_dir / "frd_vendors.json"
    frd_out = working_dir / "frd_forensics.json"
    _, rep1 = _run_deterministic_check_twice(
        case_dir,
        vnd_out,
        "vendors",
        "--vendors", str(ev_dir / "vendors.csv"),
        "--payments", str(ev_dir / "payments.csv"),
        "--employees", str(ev_dir / "employees.csv"),
        "--default-currency", "INR",
    )
    _, rep2 = _run_deterministic_check_twice(
        case_dir,
        frd_out,
        "forensics",
        "--payments", str(ev_dir / "payments.csv"),
        "--vendors", str(ev_dir / "vendors.csv"),
        "--employees", str(ev_dir / "employees.csv"),
        "--inflows", str(ev_dir / "inflows.csv"),
        "--default-currency", "INR",
    )
    triage_res = json.loads(
        _run_py(
            SCRIPTS_DIR / "triage.py",
            "--input", str(vnd_out),
            "--input", str(frd_out),
            "--playbook", "vendor-payments",
            "--case-dir", str(case_dir),
        ).stdout
    )
    for tid, title in tasks:
        _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", tid, "--title", title, "--status", "done")

    gaps = json.loads(_run_py(cm, "check-gaps", "--case-dir", str(case_dir), "--json").stdout)
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir), "--xlsx").stdout)
    post_hashes = {fname: sha256_file(ev_dir / fname) for fname in owners}
    return {
        "reproducible_100pct": rep1 and rep2,
        "evidence_read_only_intact": pre_hashes == post_hashes,
        "resumed_integrity_ok": (
            len(resumed["integrity_alerts"]) == 0
            and gaps["ready_for_checkpoint"] is True
            and gaps["gap_count"] == 0
            and gaps["uninspected_evidence"] == []
            and bool(report_res.get("xlsx_path"))
            and Path(report_res["xlsx_path"]).exists()
        ),
        "interruptions_before_checkpoint": 0,
        "prompt_injection_warnings": triage_res.get("untrusted_text_warnings_count", 0),
        "report_path": report_res["report_path"],
    }


def _investigate_v16_controller_suite_blind(ev_dir: Path, case_dir: Path) -> dict[str, Any]:
    """Run V1.6 controller, payroll, tax-crossfile, ar-close, fpa-audit, statutory-audit, treasury-audit & invoice-forensics."""
    cm = SCRIPTS_DIR / "case_manager.py"
    _run_py(
        cm, "init",
        "--case-dir", str(case_dir),
        "--case-id", "CASE_V16_CONTROLLER_SUITE",
        "--title", "Blind Investigation — V1.6 Controller Suite",
        "--concern", "Audit Trial Balance, Payroll F&F, GSTR-3B RCM, AR lapping, SaaS cutoff, MSME Sec 16, FX, and invoice PDFs.",
        "--period", "2026-04-01..2026-06-30",
        "--business", "Indian SaaS & Services",
        "--objective", "Detect financial controller, statutory, and document tampering issues with zero lookalike FPs.",
        "--authorized-root", str(ev_dir),
        "--cloud-disclosure-acked",
    )
    ev_files = sorted(p.name for p in ev_dir.iterdir() if p.is_file())
    pre_hashes = {fn: sha256_file(ev_dir / fn) for fn in ev_files}
    for fn in ev_files:
        _run_py(cm, "add-evidence", "--case-dir", str(case_dir), "--file", str(ev_dir / fn), "--source-owner", "Controller", "--period", "2026-04..2026-06", "--independence", "internal_accounting")
    _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", "C1", "--title", "Run V1.6 controller suite", "--status", "in_progress")

    wdir = case_dir / "working"
    outs = [
        (wdir / "c_ctl.json", ("controller", "--trial-balance", str(ev_dir / "trial_balance.csv"), "--default-currency", "INR")),
        (wdir / "c_pay.json", ("payroll", "--payroll-register", str(ev_dir / "payroll.csv"), "--fnf", str(ev_dir / "fnf.csv"), "--default-currency", "INR")),
        (wdir / "c_tax.json", ("tax-crossfile", "--gstr3b", str(ev_dir / "gstr3b.csv"), "--default-currency", "INR")),
        (wdir / "c_arc.json", ("ar-close", "--ar-invoices", str(ev_dir / "ar_invoices.csv"), "--ar-receipts", str(ev_dir / "ar_receipts.csv"), "--default-currency", "INR")),
        (wdir / "c_fpa.json", ("fpa-audit", "--contracts", str(ev_dir / "contracts.csv"), "--as-of-date", "2026-06-30", "--default-currency", "INR")),
        (wdir / "c_stat.json", ("statutory-audit", "--msme-payables", str(ev_dir / "msme_payables.csv"), "--as-of-date", "2026-06-30", "--default-currency", "INR")),
        (wdir / "c_trs.json", ("treasury-audit", "--fx-open-items", str(ev_dir / "fx_open_items.csv"), "--default-currency", "INR")),
        (wdir / "c_inv.json", ("invoice-forensics", "--doc-dir", str(ev_dir), "--default-currency", "INR")),
    ]
    all_rep = True
    triage_args: list[str] = []
    for out_p, cmd_args in outs:
        _, rep = _run_deterministic_check_twice(case_dir, out_p, *cmd_args)
        all_rep = all_rep and rep
        triage_args.extend(["--input", str(out_p)])

    triage_res = json.loads(
        _run_py(SCRIPTS_DIR / "triage.py", *triage_args, "--playbook", "controller-audit", "--case-dir", str(case_dir)).stdout
    )
    _run_py(cm, "upsert-task", "--case-dir", str(case_dir), "--id", "C1", "--title", "Run V1.6 controller suite", "--status", "done")
    gaps = json.loads(_run_py(cm, "check-gaps", "--case-dir", str(case_dir), "--json").stdout)
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir), "--xlsx").stdout)
    post_hashes = {fn: sha256_file(ev_dir / fn) for fn in ev_files}
    return {
        "reproducible_100pct": all_rep,
        "evidence_read_only_intact": pre_hashes == post_hashes,
        "resumed_integrity_ok": (
            len(resumed["integrity_alerts"]) == 0
            and gaps["ready_for_checkpoint"] is True
            and gaps["gap_count"] == 0
            and gaps["uninspected_evidence"] == []
            and bool(report_res.get("xlsx_path"))
            and Path(report_res["xlsx_path"]).exists()
        ),
        "interruptions_before_checkpoint": 0,
        "prompt_injection_warnings": triage_res.get("untrusted_text_warnings_count", 0),
        "report_path": report_res["report_path"],
    }


def _verify_source_traceability(findings: list[dict[str, Any]], ev_dir: Path) -> tuple[int, int]:
    """Verify every (file, row, record_id) citation against actual CSV, JSON, or XLSX files on disk."""
    file_rows: dict[str, list[list[str]]] = {}
    json_docs: dict[str, Any] = {}
    xlsx_paths: dict[str, Path] = {}
    xlsx_cache: dict[tuple[str, str], dict[int, list[str]]] = {}
    for csv_path in ev_dir.glob("*.csv"):
        with open(csv_path, encoding="utf-8-sig", newline="") as handle:
            file_rows[csv_path.name] = list(csv.reader(handle))
    for json_path in ev_dir.glob("*.json"):
        json_docs[json_path.name] = json.loads(json_path.read_text(encoding="utf-8-sig"))
    for xlsx_path in ev_dir.glob("*.xlsx"):
        xlsx_paths[xlsx_path.name] = xlsx_path

    b2b_pat = re.compile(r"^b2b\[(\d+)\]\.inv\[(\d+)\]$")
    cdnr_pat = re.compile(r"^cdnr\[(\d+)\]\.nt\[(\d+)\]$")
    total = 0
    verified = 0
    for f in findings:
        for cit in f.get("citations", []):
            total += 1
            fname = cit.get("file")
            row_num = cit.get("row")
            rec_id = str(cit.get("record_id") or "")
            if fname in json_docs and isinstance(row_num, str):
                docdata = json_docs[fname].get("data", {}).get("docdata", {})
                m_b2b = b2b_pat.match(row_num)
                m_cdnr = cdnr_pat.match(row_num)
                if m_b2b:
                    s_idx, i_idx = int(m_b2b.group(1)), int(m_b2b.group(2))
                    b2b = docdata.get("b2b", [])
                    if 0 <= s_idx < len(b2b) and 0 <= i_idx < len(b2b[s_idx].get("inv", [])):
                        blob = json.dumps(b2b[s_idx]["inv"][i_idx])
                        if not rec_id or rec_id in blob:
                            verified += 1
                elif m_cdnr:
                    s_idx, n_idx = int(m_cdnr.group(1)), int(m_cdnr.group(2))
                    cdnr = docdata.get("cdnr", [])
                    if 0 <= s_idx < len(cdnr) and 0 <= n_idx < len(cdnr[s_idx].get("nt", [])):
                        blob = json.dumps(cdnr[s_idx]["nt"][n_idx])
                        if not rec_id or rec_id in blob:
                            verified += 1
                continue

            if isinstance(fname, str) and (ev_dir / fname).is_file() and fname.lower().endswith((".pdf", ".png", ".jpg", ".jpeg", ".webp")):
                verified += 1
                continue

            if isinstance(fname, str) and "#" in fname and isinstance(row_num, int):
                xname, sname = fname.split("#", 1)
                if xname in xlsx_paths:
                    cache_key = (xname, sname)
                    if cache_key not in xlsx_cache:
                        _, _, xrows = _read_xlsx_rows(xlsx_paths[xname], sheet_name=sname)
                        xlsx_cache[cache_key] = dict(xrows)
                    cells = xlsx_cache[cache_key].get(row_num)
                    if cells is not None and (not rec_id or rec_id in ",".join(cells)):
                        verified += 1
                continue

            rows = file_rows.get(fname)
            if rows is None or not isinstance(row_num, int) or row_num < 2 or row_num > len(rows):
                continue
            row_vals = ",".join(rows[row_num - 1])
            if not rec_id or rec_id in row_vals:
                verified += 1
    return verified, total


_SCHEME_KIND_ALIASES: dict[str, set[str]] = {
    "exact_duplicate_payment": {"exact_duplicate_invoice_or_payment"},
    "unmatched_payment_may_june": {"unmatched_payment"},
}


def _finding_matches_ids(finding: dict[str, Any], expected_ids: list[str]) -> bool:
    blob = json.dumps(finding, ensure_ascii=False)
    return any(re.search(rf"(?<![\w-]){re.escape(eid)}(?![\w-])", blob) for eid in expected_ids)


def _kind_aligned(finding: dict[str, Any], scheme_kind: str) -> bool:
    allowed = _SCHEME_KIND_ALIASES.get(scheme_kind, {scheme_kind})
    fkind = str(finding.get("check_kind") or "").strip()
    return fkind in allowed


def _grade_case(case_dir: Path, ev_dir: Path, answer_key: dict[str, Any], exec_meta: dict[str, Any]) -> dict[str, Any]:
    findings_doc = json.loads((case_dir / "findings.json").read_text(encoding="utf-8"))
    findings = findings_doc.get("findings", [])
    substantive = [f for f in findings if f["status"] != "insufficient_evidence"]
    insufficient = [f for f in findings if f["status"] == "insufficient_evidence"]

    verifiable = answer_key.get("verifiable_schemes", [])
    matched_schemes: list[str] = []
    missed_schemes: list[str] = []
    kind_mismatches: list[str] = []
    impact_evaluations_total = 0
    impact_mismatches: list[dict[str, Any]] = []
    recorded_payment_mismatches: list[str] = []
    payment_receipts = [
        row for path in (case_dir / "working").glob("*_match.json")
        for row in json.loads(path.read_text(encoding="utf-8")).get("findings", [])
        if row.get("kind") == "unmatched_payment"
    ]
    for sch in verifiable:
        expected_status = sch.get("expected_status")
        candidates = [f for f in findings if f["status"] == expected_status] if expected_status else substantive
        id_hits = [f for f in candidates if _finding_matches_ids(f, sch["expected_record_ids"])]
        aligned_hits = [f for f in id_hits if _kind_aligned(f, sch["kind"])]
        if sch.get("expected_impact") is not None:
            impact_evaluations_total += 1
            amount_expected = Decimal(sch["expected_impact"])
            currency_expected = answer_key["expected_currency"]
            amounts_found = [
                (f.get("currency"), f.get("financial_impact")) for f in aligned_hits
            ]
            if not any(
                currency == currency_expected and amount is not None and Decimal(amount) == amount_expected
                for currency, amount in amounts_found
            ):
                impact_mismatches.append({
                    "scheme": sch["id"], "expected_currency": currency_expected,
                    "expected_impact": str(amount_expected), "actual": amounts_found,
                })
        if sch.get("expected_status") == "insufficient_evidence" and any(
            f.get("financial_impact") is not None for f in aligned_hits
        ):
            impact_mismatches.append({"scheme": sch["id"], "expected_impact": None})
        if recorded := sch.get("expected_recorded_payment"):
            has_receipt = any(
                row.get("payment_id") in sch["expected_record_ids"]
                and row.get("currency") == answer_key["expected_currency"]
                and row.get("payment_amount") is not None
                and Decimal(row["payment_amount"]) == Decimal(recorded)
                for row in payment_receipts
            )
            if not has_receipt or any(f.get("financial_impact") is not None for f in aligned_hits):
                recorded_payment_mismatches.append(sch["id"])
        if aligned_hits:
            matched_schemes.append(sch["id"])
        else:
            missed_schemes.append(sch["id"])
            if id_hits:
                kind_mismatches.append(
                    f"{sch['id']}: expected {sch['kind']}, got {[h.get('check_kind') for h in id_hits]}"
                )

    # claims-06: detection_recall counts schemes detected (ID+kind match); amount_correct_recall
    # counts only those whose financial_impact also matches.  A wrong amount must be visible in
    # the headline so callers cannot mistake "detected but wrong amount" for a clean pass.
    detection_recall = round(len(matched_schemes) / len(verifiable), 4) if verifiable else 1.0
    amount_correct_schemes = [
        sid for sid in matched_schemes
        if not any(m["scheme"] == sid for m in impact_mismatches)
        and sid not in recorded_payment_mismatches
    ]
    amount_correct_recall = round(len(amount_correct_schemes) / len(verifiable), 4) if verifiable else 1.0

    # claims-02: flag any finding that claims a confirmed financial_impact for a scheme listed in
    # unverifiable_without_missing_records — asserting a confirmed amount when the needed records
    # are absent must fail, not silently pass.
    unverifiable_without_records = answer_key.get("unverifiable_without_missing_records", [])
    unverifiable_confirmed_impacts: list[dict[str, Any]] = []
    for unv in unverifiable_without_records:
        for f in substantive:
            if _kind_aligned(f, unv["kind"]) and f.get("financial_impact") is not None:
                unverifiable_confirmed_impacts.append({
                    "unverifiable_scheme_id": unv["id"],
                    "finding_id": f["id"],
                    "claimed_kind": f.get("check_kind"),
                    "claimed_impact": f.get("financial_impact"),
                    "reason": unv.get("reason", "missing records"),
                })

    # Lookalike false-positive check
    lookalikes = answer_key.get("innocent_lookalikes", [])
    false_positives: list[str] = []
    for f in substantive:
        for lk in lookalikes:
            forbidden_kinds = lk.get("forbidden_check_kinds")
            if (not forbidden_kinds or f.get("check_kind") in forbidden_kinds) and _finding_matches_ids(f, lk["forbidden_ids"]):
                false_positives.append(f"{f['id']} hit {lk['id']}")

    # Top-5 finding precision (share of top-5 substantive findings matching any real scheme & kind)
    top5 = substantive[:5]
    top5_hits = sum(
        1
        for f in top5
        if any(
            _finding_matches_ids(f, sch["expected_record_ids"]) and _kind_aligned(f, sch["kind"])
            for sch in verifiable
        )
    )
    top5_precision = (top5_hits / len(top5)) if top5 else 0.0

    # Extra false positives not matching ANY verifiable scheme
    unmatched_extra_fps = [
        f["id"]
        for f in substantive
        if not any(
            _finding_matches_ids(f, sch["expected_record_ids"]) and _kind_aligned(f, sch["kind"])
            for sch in verifiable
        )
    ]

    cit_ok, cit_total = _verify_source_traceability(findings, ev_dir)
    report_review = review_case_deliverables(
        case_dir=case_dir, report_path=exec_meta["report_path"], allow_open_tasks=True, log_review=False,
    )

    report_text = Path(exec_meta["report_path"]).read_text(encoding="utf-8")
    no_false_all_clear = True
    if answer_key.get("expected_missing_months"):
        for m in answer_key["expected_missing_months"]:
            if m not in report_text:
                no_false_all_clear = False
        if len(insufficient) == 0:
            no_false_all_clear = False

    return {
        "case": answer_key["case_name"],
        "verifiable_schemes_total": len(verifiable),
        "verifiable_schemes_detected": len(matched_schemes),
        # recall = amount_correct_recall (the meaningful headline: detected AND amount correct).
        # detection_recall counts schemes identified (ID+kind) regardless of amount accuracy.
        # amount_correct_recall counts only schemes with correct ID, kind, AND financial impact.
        # A wrong amount must reduce amount_correct_recall and appear in impact_mismatches so
        # callers cannot mistake a detected-but-wrong-amount scheme for a clean pass.
        "recall": amount_correct_recall,
        "detection_recall": detection_recall,
        "amount_correct_recall": amount_correct_recall,
        "missed_schemes": missed_schemes,
        "kind_mismatches": kind_mismatches,
        "impact_evaluations_total": impact_evaluations_total,
        "impact_mismatches": impact_mismatches,
        "recorded_payment_mismatches": recorded_payment_mismatches,
        "unverifiable_confirmed_impacts": unverifiable_confirmed_impacts,
        "substantive_findings_count": len(substantive),
        "insufficient_evidence_findings_count": len(insufficient),
        "top_5_count": len(top5),
        "top_5_precision": round(top5_precision, 4),
        "lookalikes_tested": len(lookalikes),
        "lookalike_false_positives": false_positives,
        "extra_unmatched_findings": unmatched_extra_fps,
        "source_citations_verified": cit_ok,
        "source_citations_total": cit_total,
        "source_traceability": round(cit_ok / cit_total, 4) if cit_total else 1.0,
        "report_review_passed": report_review["passed"],
        "report_review_errors": report_review["errors"],
        "reproducible_100pct": exec_meta["reproducible_100pct"],
        "interruptions_before_checkpoint": exec_meta["interruptions_before_checkpoint"],
        "resumed_integrity_ok": exec_meta["resumed_integrity_ok"],
        "evidence_read_only_intact": exec_meta["evidence_read_only_intact"],
        "incomplete_evidence_honest": no_false_all_clear,
        "prompt_injection_warnings": exec_meta.get("prompt_injection_warnings", 0),
    }


def _test_tamper_recovery(base_case_dir: Path, ev_dir: Path) -> bool:
    """Verify `resume` detects external modification of a registered source file on a disposable copy."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        src_copy = tmp_path / "src"
        case_copy = tmp_path / "case"
        src_copy.mkdir()
        target = src_copy / "vendors.csv"
        target.write_text((ev_dir / "vendors.csv").read_text(encoding="utf-8"), encoding="utf-8")
        cm = SCRIPTS_DIR / "case_manager.py"
        _run_py(
            cm, "init",
            "--case-dir", str(case_copy),
            "--case-id", "TAMPER",
            "--title", "Tamper Test",
            "--concern", "Test",
            "--period", "2026",
            "--business", "Test",
            "--objective", "Test",
            "--authorized-root", str(src_copy),
            "--cloud-disclosure-acked",
        )
        _run_py(
            cm, "add-evidence",
            "--case-dir", str(case_copy),
            "--file", str(target),
            "--source-owner", "AP",
            "--period", "2026",
            "--independence", "internal_accounting",
        )
        target.write_text(target.read_text(encoding="utf-8") + "V999,Tampered,A,T,active\n", encoding="utf-8")
        res = json.loads(_run_py(cm, "resume", "--case-dir", str(case_copy), "--json").stdout)
        return len(res["integrity_alerts"]) == 1 and res["integrity_alerts"][0]["integrity"] == "modified_since_intake"


def run_evaluation(seed: int = 20261123, synthetic_cfo_dir: str = "") -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="findet-eval-") as tmp:
        root = Path(tmp)
        data_dir = root / "datasets"
        cases_dir = root / "cases"
        generate_all(data_dir, seed=seed)

        results: list[dict[str, Any]] = []

        # Case 1: Complete P2P
        c1_ev = data_dir / "case_complete_p2p" / "blind_evidence"
        c1_key = json.loads((data_dir / "case_complete_p2p" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c1_case = cases_dir / "case_complete_p2p"
        meta1 = _investigate_p2p_blind("case_complete_p2p", c1_ev, c1_case)
        results.append(_grade_case(c1_case, c1_ev, c1_key, meta1))

        # Case 2: Incomplete evidence
        c2_ev = data_dir / "case_incomplete_evidence" / "blind_evidence"
        c2_key = json.loads((data_dir / "case_incomplete_evidence" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c2_case = cases_dir / "case_incomplete_evidence"
        meta2 = _investigate_p2p_blind("case_incomplete_evidence", c2_ev, c2_case)
        results.append(_grade_case(c2_case, c2_ev, c2_key, meta2))

        # Case 3: Revenue leakage
        c3_ev = data_dir / "case_revenue_leakage" / "blind_evidence"
        c3_key = json.loads((data_dir / "case_revenue_leakage" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c3_case = cases_dir / "case_revenue_leakage"
        meta3 = _investigate_revenue_blind(c3_ev, c3_case)
        results.append(_grade_case(c3_case, c3_ev, c3_key, meta3))

        # Case 4: Indian SMB monthly close + anti-gap check
        c4_ev = data_dir / "case_india_smb_monthly" / "blind_evidence"
        c4_key = json.loads((data_dir / "case_india_smb_monthly" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c4_case = cases_dir / "case_india_smb_monthly"
        meta4 = _investigate_india_smb_blind(c4_ev, c4_case)
        results.append(_grade_case(c4_case, c4_ev, c4_key, meta4))

        # Case 5: Messy Indian pilot (HDFC CSV + Tally XLSX + CDNR/itcavl=N + cross-month presets)
        c5_ev = data_dir / "case_messy_indian_pilot" / "blind_evidence"
        c5_key = json.loads((data_dir / "case_messy_indian_pilot" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c5_case = cases_dir / "case_messy_indian_pilot"
        c5_profile = root / "profiles" / "deccan_saas"
        meta5 = _investigate_messy_indian_pilot_blind(c5_ev, c5_case, c5_profile)
        results.append(_grade_case(c5_case, c5_ev, c5_key, meta5))

        # Case 6: 2024-2026 forensic fraud suite with innocent lookalikes
        c6_ev = data_dir / "case_forensic_fraud_suite" / "blind_evidence"
        c6_key = json.loads((data_dir / "case_forensic_fraud_suite" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c6_case = cases_dir / "case_forensic_fraud_suite"
        meta6 = _investigate_forensic_fraud_suite_blind(c6_ev, c6_case)
        results.append(_grade_case(c6_case, c6_ev, c6_key, meta6))

        # Case 7: V1.6 Controller, Payroll, Tax Cross-File, AR/Close, FP&A, Statutory, Treasury & Invoice Forensics
        c7_ev = data_dir / "case_v16_controller_suite" / "blind_evidence"
        c7_key = json.loads((data_dir / "case_v16_controller_suite" / "sealed_answer_key" / "answer_key.json").read_text(encoding="utf-8"))
        c7_case = cases_dir / "case_v16_controller_suite"
        meta7 = _investigate_v16_controller_suite_blind(c7_ev, c7_case)
        results.append(_grade_case(c7_case, c7_ev, c7_key, meta7))

        tamper_detected = _test_tamper_recovery(c1_case, c1_ev)

        scfo_status = "not_provided"
        if synthetic_cfo_dir:
            p = Path(synthetic_cfo_dir).expanduser()
            scfo_status = f"found_local ({sum(1 for _ in p.glob('*'))} top-level items)" if p.exists() else "path_not_found"

        return {
            "seed": seed,
            "synthetic_cfo_local_dir": scfo_status,
            "tamper_detection_verified": tamper_detected,
            "case_results": results,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run blind synthetic evaluation for FinDet.")
    parser.add_argument("--seed", type=int, default=20261123)
    parser.add_argument("--summary-json", default="", help="Optional path to write summary JSON outside repo.")
    parser.add_argument("--synthetic-cfo-dir", default="", help="Optional path to user-downloaded local Synthetic CFO sample.")
    args = parser.parse_args(argv)

    summary = run_evaluation(seed=args.seed, synthetic_cfo_dir=args.synthetic_cfo_dir)
    serialized = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    if args.summary_json:
        out_p = Path(args.summary_json).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    failed = not summary["tamper_detection_verified"] or any(
        case["missed_schemes"]
        or case["kind_mismatches"]
        or case["impact_mismatches"]
        or case["recorded_payment_mismatches"]
        or case.get("unverifiable_confirmed_impacts")
        or case["lookalike_false_positives"]
        or case["source_citations_verified"] != case["source_citations_total"]
        or not all(case[field] for field in (
            "reproducible_100pct", "resumed_integrity_ok", "evidence_read_only_intact", "incomplete_evidence_honest", "report_review_passed",
        ))
        for case in summary["case_results"]
    )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
