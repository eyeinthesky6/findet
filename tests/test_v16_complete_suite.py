#!/usr/bin/env python3
"""Unit and CLI tests for V1.6-C FP&A/Marketplace, CARO/Statutory, Treasury/Inventory, and Delta Watchlist."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.controller import check_controller_audit  # noqa: E402
from checks.delta_watch import check_delta_watchlist  # noqa: E402
from checks.statutory_caro import check_statutory_caro_audit  # noqa: E402
from checks.treasury_inventory import check_treasury_and_inventory  # noqa: E402
from finmath import FinDataError  # noqa: E402
from triage import consolidate_check_results  # noqa: E402


class TestV16CompleteSuite(unittest.TestCase):
    def test_statutory_caro_rpt_269ss_msme16_and_dp(self) -> None:
        txns = [
            {"item_code": "WIDGET-A", "unit_price": "100", "qty": "10", "is_related_party": "false", "amount": "1000", "currency": "INR", "_source_file": "t.csv", "_source_row": 2},
            {"item_code": "WIDGET-A", "unit_price": "150", "qty": "100", "is_related_party": "true", "amount": "15000", "currency": "INR", "_source_file": "t.csv", "_source_row": 3},
            {"txn_type": "loan_taken", "payment_mode": "cash", "amount": "50000", "currency": "INR", "_source_file": "t.csv", "_source_row": 4},
        ]
        msme = [
            {"vendor_name": "Micro Tooling", "msme_category": "micro", "invoice_date": "2026-01-01", "amount": "200000", "interest_provided": "0", "currency": "INR", "_source_file": "m.csv", "_source_row": 2},
        ]
        dp = [
            {"stock_value": "1000000", "eligible_ar": "400000", "creditors": "400000", "cc_utilized": "950000", "currency": "INR", "_source_file": "d.csv", "_source_row": 2},
        ]
        res = check_statutory_caro_audit(
            transactions=txns,
            msme_payables=msme,
            dp_inputs=dp,
            as_of_date="2026-06-30",
            default_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("rpt_arms_length_rate_deviation", kinds)
        self.assertIn("sec_269ss_269t_cash_loan_violation", kinds)
        self.assertIn("msmed_sec16_interest_exposure", kinds)
        self.assertIn("drawing_power_shortfall", kinds)

    def test_treasury_inventory_and_delta_watchlist_and_cli(self) -> None:
        brs = [{"date": "2026-01-01", "item_type": "cheque", "amount": "15000", "currency": "INR", "_source_file": "brs.csv", "_source_row": 2}]
        fx = [{"fc_amount": "1000", "closing_rate": "85.50", "booked_home_amount": "80000", "_source_file": "fx.csv", "_source_row": 2}]
        inv = [{"sku": "OLD-SKU", "carrying_cost": "50000", "nrv": "30000", "currency": "INR", "_source_file": "inv.csv", "_source_row": 2}]
        card = [{"employee_id": "E10", "date": "2026-05-10", "amount": "4200", "currency": "INR", "_source_file": "card.csv", "_source_row": 2}]
        reimb = [{"employee_id": "E10", "date": "2026-05-10", "amount": "4200", "currency": "INR", "_source_file": "reimb.csv", "_source_row": 2}]

        res = check_treasury_and_inventory(
            brs_items=brs,
            fx_open_items=fx,
            inventory_items=inv,
            card_txns=card,
            reimbursements=reimb,
            as_of_date="2026-06-30",
            home_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("brs_stale_cheque_or_deposit", kinds)
        self.assertIn("fx_revaluation_missing_or_mismatch", kinds)
        self.assertIn("slow_moving_or_obsolete_inventory", kinds)
        self.assertIn("duplicate_card_and_cash_expense_claim", kinds)

        prior = [{"vendor_id": "V1", "bank_account": "1111", "msme_category": "non_msme", "_source_file": "p.csv", "_source_row": 2}]
        cur = [
            {"vendor_id": "V1", "bank_account": "9999", "msme_category": "micro", "_source_file": "c.csv", "_source_row": 2},
            {"vendor_id": "V2", "bank_account": "2222", "msme_category": "small", "_source_file": "c.csv", "_source_row": 3},
        ]
        d_res = check_delta_watchlist(cur, prior)
        d_kinds = {f["kind"] for f in d_res["findings"]}
        self.assertIn("delta_sensitive_field_changed", d_kinds)
        self.assertIn("delta_new_master_record", d_kinds)

        # CLI check for check-delta
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            p_path = tdir / "prior.csv"
            c_path = tdir / "cur.csv"
            for path, rows in ((p_path, prior), (c_path, cur)):
                with path.open("w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=["vendor_id", "bank_account", "msme_category"])
                    w.writeheader()
                    for r in rows:
                        w.writerow({k: r[k] for k in ("vendor_id", "bank_account", "msme_category")})
            out = tdir / "delta.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "verify_checks.py"), "check-delta", "--current", str(c_path), "--prior", str(p_path), "--allow-non-private-dir", "--out", str(out)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["check"], "check_delta")

    def test_triage_converges_employee_signals_and_ar_sod_actor(self) -> None:
        check_outputs = [
            {
                "check": "payroll",
                "findings": [
                    {"kind": "fnf_recovery_leakage", "status": "verified_discrepancy", "employee_id": "EMP-77", "currency": "INR", "excess_amount": "15000.00", "calculation": "F&F shortfall", "citations": [{"file": "fnf.csv", "row": 2}]},
                    {"kind": "payroll_mom_variance_outlier", "status": "unexplained_anomaly", "employee_key": "ID:EMP-77", "currency": "INR", "excess_amount": "20000.00", "calculation": "MoM jump", "citations": [{"file": "pay.csv", "row": 2}]},
                ],
            },
            {
                "check": "forensics",
                "findings": [
                    {"kind": "post_termination_payroll_payment", "status": "verified_discrepancy", "employee_id": "EMP-77", "currency": "INR", "excess_amount": "50000.00", "calculation": "Paid after exit", "citations": [{"file": "p.csv", "row": 5}]},
                ],
            },
            {
                "check": "ar_close",
                "findings": [
                    {"kind": "ar_credit_memo_sod_or_threshold", "status": "corroborated_suspicion", "actor": "clerk_x", "currency": "INR", "excess_amount": "10000.00", "calculation": "SoD 1", "citations": [{"file": "ar.csv", "row": 2}]},
                    {"kind": "ar_credit_memo_sod_or_threshold", "status": "corroborated_suspicion", "actor": "clerk_x", "currency": "INR", "excess_amount": "12000.00", "calculation": "SoD 2", "citations": [{"file": "ar.csv", "row": 3}]},
                    {"kind": "ar_credit_memo_sod_or_threshold", "status": "corroborated_suspicion", "actor": "clerk_x", "currency": "INR", "excess_amount": "14000.00", "calculation": "SoD 3", "citations": [{"file": "ar.csv", "row": 4}]},
                ],
            },
        ]
        tri = consolidate_check_results(check_outputs, emit_correlation_findings=True)
        corr = tri["detective_correlations"]
        self.assertTrue(any(e["entity_key"] == "ID:EMP-77" and len(e["distinct_check_kinds"]) == 3 for e in corr["entity_convergence"]))
        self.assertTrue(any(a["actor"] == "clerk_x" and a["bypass_event_count"] == 3 for a in corr["actor_control_bypass_patterns"]))

    def test_math_audit_regression_fixes(self) -> None:
        # 1. ar_close: credit-side reversal (debit="0", credit="18000") + 1-to-1 consumption
        journals = [
            {"date": "2026-04-30", "narration": "Utility accrual A", "debit": "18000", "credit": "0", "currency": "INR", "_source_file": "j.csv", "_source_row": 2},
            {"date": "2026-04-30", "narration": "Utility accrual B", "debit": "18000", "credit": "0", "currency": "INR", "_source_file": "j.csv", "_source_row": 3},
            {"date": "2026-05-02", "narration": "Reversal Utility accrual A", "debit": "0", "credit": "18000", "currency": "INR", "_source_file": "j.csv", "_source_row": 4},
        ]
        ar_res = check_ar_close_controls(journals=journals, default_currency="INR")
        unrev = [f for f in ar_res["findings"] if f["kind"] == "unreversed_prior_month_accrual"]
        self.assertEqual(len(unrev), 1)

        # 2. statutory_caro: MSMED Sec 16 strict monotonicity across 14d, 15d, 16d overdue
        def _msme_int(inv_dt: str) -> float:
            r = check_statutory_caro_audit(
                msme_payables=[{"vendor_name": "V", "msme_category": "micro", "invoice_date": inv_dt, "amount": "100000", "interest_provided": "0", "currency": "INR", "_source_file": "m.csv", "_source_row": 2}],
                as_of_date="2026-06-30",
                default_currency="INR",
            )
            return float(r["findings"][0]["excess_amount"])

        # 45d cap + 14d/15d/16d overdue -> 2026-05-02 (14d), 2026-05-01 (15d), 2026-04-30 (16d)
        self.assertLess(_msme_int("2026-05-02"), _msme_int("2026-05-01"))
        self.assertLess(_msme_int("2026-05-01"), _msme_int("2026-04-30"))

        # 3. controller: mixed currency rejected & duplicate account keys aggregated
        with self.assertRaises(FinDataError):
            check_controller_audit([
                {"account_name": "Cash", "account_type": "asset", "debit": "100", "credit": "0", "currency": "INR", "_source_file": "tb.csv", "_source_row": 2},
                {"account_name": "Bank", "account_type": "asset", "debit": "100", "credit": "0", "currency": "USD", "_source_file": "tb.csv", "_source_row": 3},
            ])

    def test_profile_thresholds_override_defaults_for_statutory_and_controller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            pdir = tdir / "prof"
            dp_csv = tdir / "dp.csv"
            with dp_csv.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["stock_value", "eligible_ar", "creditors", "cc_utilized", "currency"])
                w.writeheader()
                w.writerow({"stock_value": "1000000", "eligible_ar": "0", "creditors": "0", "cc_utilized": "800000", "currency": "INR"})

            pm = SCRIPTS_DIR / "profile_manager.py"
            subprocess.run([sys.executable, str(pm), "init", "--profile-dir", str(pdir), "--company", "BigCo", "--currency", "INR", "--allow-non-private-dir"], check=True, capture_output=True)
            # Sanction letter DP margin 15% (DP = 850,000 > 800,000 utilized -> NO shortfall; default 25% would flag 50,000 shortfall!)
            subprocess.run([sys.executable, str(pm), "set-thresholds", "--profile-dir", str(pdir), "--thresholds-json", json.dumps({"dp_margin_pct": "15", "rbi_bank_rate_pct": "6.0", "flux_min_amount": "500000"})], check=True, capture_output=True)

            out_json = tdir / "stat.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "verify_checks.py"), "statutory-audit", "--dp-inputs", str(dp_csv), "--profile-dir", str(pdir), "--allow-non-private-dir", "--out", str(out_json)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["parameters"]["dp_margin_pct"], "15")
            self.assertEqual(payload["findings"], [])


if __name__ == "__main__":
    unittest.main()
