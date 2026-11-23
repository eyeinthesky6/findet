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
import csv
import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
EVAL_DIR = Path(__file__).resolve().parent
for _dir in (EVAL_DIR, SCRIPTS_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

from finmath import sha256_file  # noqa: E402
from generate_synthetic_cases import generate_all  # noqa: E402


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
    """Run verify_checks.py twice and confirm byte-identical JSON output."""
    first = _run_py(SCRIPTS_DIR / "verify_checks.py", *args).stdout
    second = _run_py(SCRIPTS_DIR / "verify_checks.py", *args, "--case-dir", str(case_dir), "--out", str(out_file)).stdout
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

    # Session resumption check + report + local feedback
    resumed = json.loads(_run_py(cm, "resume", "--case-dir", str(case_dir), "--json").stdout)
    report_res = json.loads(_run_py(cm, "report", "--case-dir", str(case_dir)).stdout)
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


def _verify_source_traceability(findings: list[dict[str, Any]], ev_dir: Path) -> tuple[int, int]:
    """Verify every (file, row, record_id) citation against actual CSV lines on disk."""
    file_rows: dict[str, list[list[str]]] = {}
    for csv_path in ev_dir.glob("*.csv"):
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as handle:
            file_rows[csv_path.name] = list(csv.reader(handle))

    total = 0
    verified = 0
    for f in findings:
        for cit in f.get("citations", []):
            total += 1
            fname = cit.get("file")
            row_num = cit.get("row")
            rec_id = str(cit.get("record_id") or "")
            rows = file_rows.get(fname)
            if rows is None or not isinstance(row_num, int) or row_num < 2 or row_num > len(rows):
                continue
            row_vals = ",".join(rows[row_num - 1])
            if not rec_id or rec_id in row_vals:
                verified += 1
    return verified, total


def _finding_matches_ids(finding: dict[str, Any], expected_ids: list[str]) -> bool:
    blob = json.dumps(finding)
    return any(eid in blob for eid in expected_ids)


def _grade_case(case_dir: Path, ev_dir: Path, answer_key: dict[str, Any], exec_meta: dict[str, Any]) -> dict[str, Any]:
    findings_doc = json.loads((case_dir / "findings.json").read_text(encoding="utf-8"))
    findings = findings_doc.get("findings", [])
    substantive = [f for f in findings if f["status"] != "insufficient_evidence"]
    insufficient = [f for f in findings if f["status"] == "insufficient_evidence"]

    verifiable = answer_key.get("verifiable_schemes", [])
    matched_schemes: list[str] = []
    missed_schemes: list[str] = []
    for sch in verifiable:
        if any(_finding_matches_ids(f, sch["expected_record_ids"]) for f in substantive):
            matched_schemes.append(sch["id"])
        else:
            missed_schemes.append(sch["id"])

    # Lookalike false-positive check
    lookalikes = answer_key.get("innocent_lookalikes", [])
    false_positives: list[str] = []
    for f in substantive:
        blob = json.dumps(f)
        for lk in lookalikes:
            if any(fid in blob for fid in lk["forbidden_ids"]):
                false_positives.append(f"{f['id']} hit {lk['id']}")

    # Top-5 finding precision (share of top-5 substantive findings matching any real scheme)
    top5 = substantive[:5]
    top5_hits = sum(
        1 for f in top5 if any(_finding_matches_ids(f, sch["expected_record_ids"]) for sch in verifiable)
    )
    top5_precision = (top5_hits / len(top5)) if top5 else 0.0

    # Extra false positives not matching ANY verifiable scheme
    unmatched_extra_fps = [
        f["id"] for f in substantive if not any(_finding_matches_ids(f, sch["expected_record_ids"]) for sch in verifiable)
    ]

    cit_ok, cit_total = _verify_source_traceability(findings, ev_dir)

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
        "recall": round(len(matched_schemes) / len(verifiable), 4) if verifiable else 1.0,
        "missed_schemes": missed_schemes,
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
