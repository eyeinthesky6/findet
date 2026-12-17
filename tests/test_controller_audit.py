#!/usr/bin/env python3
"""Unit and integration tests for V1.6-A Financial Controller audit checks."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from checks.controller import check_controller_audit  # noqa: E402


def _row(
    name: str,
    atype: str,
    *,
    debit: str = "0",
    credit: str = "0",
    row_no: int = 2,
    source: str = "tb.csv",
) -> dict[str, object]:
    return {
        "account_name": name,
        "account_type": atype,
        "debit": debit,
        "credit": credit,
        "currency": "INR",
        "_source_file": source,
        "_source_row": row_no,
    }


class TestControllerAudit(unittest.TestCase):
    def test_reported_pnl_footing_keeps_totals_and_detail_in_one_scope(self) -> None:
        def lines(entity: str, period: str, reported: str) -> list[dict[str, Any]]:
            return [
                {**_row("Revenue", "revenue", credit="200", row_no=1), "entity_id": entity, "period": period},
                {**_row("Operating costs", "expense", debit="100", row_no=2), "entity_id": entity, "period": period},
                {"account_name": "Printed profit or loss", "account_role": "reported_net_profit",
                 "entity_id": entity, "period": period, "currency": "INR", "amount": reported,
                 "_source_file": "printed-pnl.csv", "_source_row": 3},
            ]

        pnl = [*lines("A", "2026-03", "-25"), *lines("A", "2026-04", "100"), *lines("B", "2026-03", "100")]
        result = check_controller_audit([], pnl_rows=pnl, default_currency="INR")
        findings = [item for item in result["findings"] if item["kind"] == "reported_pnl_profit_footing_mismatch"]
        self.assertEqual([(f["entity"], f["period"], f["excess_amount"]) for f in findings], [("a", "2026-03", "125.00")])
        self.assertEqual([row["row"] for row in findings[0]["citations"]], [3, 1, 2])
        self.assertEqual([row["state"] for row in result["pnl_footing"]], ["difference", "matched", "matched"])

        missing = check_controller_audit([], pnl_rows=[lines("A", "2026-03", "100")[2], *lines("B", "2026-03", "100")])
        self.assertEqual(missing["findings"], [])
        self.assertIn("reported_pnl_footing_inputs_incomplete", {gap["kind"] for gap in missing["coverage_limitations"]})

    def test_clean_balanced_tb_and_contra_lookalikes_filtered(self) -> None:
        prior_tb = [
            _row("Cash at Bank - HDFC", "asset", debit="500000", row_no=2, source="prior_tb.csv"),
            _row("Plant & Machinery", "asset", debit="1000000", row_no=3, source="prior_tb.csv"),
            _row("Accumulated Depreciation", "asset", credit="200000", row_no=4, source="prior_tb.csv"),
            _row("Bank Overdraft - ICICI", "asset", credit="50000", row_no=5, source="prior_tb.csv"),
            _row("Input GST Receivable", "liability", debit="20000", row_no=6, source="prior_tb.csv"),
            _row("Trade Payables", "liability", credit="270000", row_no=7, source="prior_tb.csv"),
            _row("Share Capital", "equity", credit="800000", row_no=8, source="prior_tb.csv"),
            _row("Retained Earnings", "equity", credit="200000", row_no=9, source="prior_tb.csv"),
        ]
        # Net Profit = 400000 - 250000 = 150000; Closing Equity = 800000 + 350000 = 1150000
        # Assets = 600000 + 1000000 - 200000 - 50000 = 1350000
        # Liabilities + Equity = (220000 - 20000) + 1150000 = 1350000
        current_tb = [
            {**_row("Cash at Bank - HDFC", "asset", debit="600000", row_no=2), "account_role": "cash_bank"},
            _row("Plant & Machinery", "asset", debit="1000000", row_no=3),
            _row("Accumulated Depreciation", "asset", credit="200000", row_no=4),
            _row("Bank Overdraft - ICICI", "asset", credit="50000", row_no=5),
            _row("Input GST Receivable", "liability", debit="20000", row_no=6),
            _row("Trade Payables", "liability", credit="220000", row_no=7),
            _row("Share Capital", "equity", credit="800000", row_no=8),
            _row("Retained Earnings", "equity", credit="200000", row_no=9),
            _row("Sales Revenue", "revenue", credit="420000", row_no=10),
            _row("Sales Return", "revenue", debit="20000", row_no=11),
            _row("Operating Expenses", "expense", debit="250000", row_no=12),
        ]
        res = check_controller_audit(
            current_tb,
            prior_trial_balance=prior_tb,
            bank_closing_cash=Decimal("600000"),
            flux_min_amount=Decimal("500000"),
            default_currency="INR",
        )
        self.assertEqual(res["check"], "controller")
        self.assertEqual(res["findings"], [])
        self.assertEqual(len(res["lookalikes_filtered"]), 4)

    def test_detects_tb_imbalance_suspense_contra_and_negative_inventory(self) -> None:
        tb = [
            _row("Cash in Hand", "asset", credit="15000", row_no=2),
            _row("Raw Material Inventory", "asset", credit="30000", row_no=3),
            _row("Suspense Account", "asset", debit="45000", row_no=4),
            _row("Intercompany Due From Subsidiary", "asset", debit="75000", row_no=5),
            _row("Trade Payables", "liability", credit="60000", row_no=6),
            _row("Share Capital", "equity", credit="50000", row_no=7),
            _row("Consulting Revenue", "revenue", debit="10000", row_no=8),
        ]
        res = check_controller_audit(
            tb,
            bank_closing_cash=Decimal("10000"),
            default_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("trial_balance_out_of_balance", kinds)
        self.assertIn("balance_sheet_out_of_balance", kinds)
        self.assertIn("persistent_suspense_or_clearing_balance", kinds)
        self.assertIn("uncleared_intercompany_balance", kinds)
        self.assertIn("negative_inventory_balance", kinds)
        self.assertIn("contra_natural_account_balance", kinds)

    def test_detects_capex_jump_flux_and_retained_earnings_mismatch(self) -> None:
        prior_tb = [
            _row("Cash at Bank", "asset", debit="500000", row_no=2, source="prior.csv"),
            _row("Software & CapEx Assets", "asset", debit="100000", row_no=3, source="prior.csv"),
            _row("Trade Payables", "liability", credit="100000", row_no=4, source="prior.csv"),
            _row("Retained Earnings", "equity", credit="500000", row_no=5, source="prior.csv"),
            _row("Operating Expenses", "expense", debit="400000", row_no=6, source="prior.csv"),
            _row("Sales Revenue", "revenue", credit="400000", row_no=7, source="prior.csv"),
        ]
        # Current: CapEx jumps from 100k (20% of 500k) to 600k (85.7% of 700k); OpEx drops to 100k.
        # Equity roll-forward also broken by 50,000 unexplained plug.
        current_tb = [
            _row("Cash at Bank", "asset", debit="200000", row_no=2),
            _row("Software & CapEx Assets", "asset", debit="600000", row_no=3),
            _row("Trade Payables", "liability", credit="150000", row_no=4),
            _row("Retained Earnings", "equity", credit="550000", row_no=5),
            _row("Operating Expenses", "expense", debit="100000", row_no=6),
            _row("Sales Revenue", "revenue", credit="200000", row_no=7),
        ]
        res = check_controller_audit(
            current_tb,
            prior_trial_balance=prior_tb,
            flux_pct=Decimal("25"),
            flux_min_amount=Decimal("50000"),
            capex_jump_pct=Decimal("30"),
            default_currency="INR",
        )
        kinds = {f["kind"] for f in res["findings"]}
        self.assertIn("capex_opex_ratio_jump", kinds)
        self.assertIn("account_flux_variance_outlier", kinds)
        self.assertIn("retained_earnings_rollforward_mismatch", kinds)

    def test_cli_controller_and_triage_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            tb_path = tdir / "tb.csv"
            with tb_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["account_name", "account_type", "debit", "credit", "currency"])
                writer.writeheader()
                writer.writerow({"account_name": "Cash at Bank", "account_type": "asset", "debit": "100000", "credit": "0", "currency": "INR"})
                writer.writerow({"account_name": "Suspense Clearing", "account_type": "asset", "debit": "25000", "credit": "0", "currency": "INR"})
                writer.writerow({"account_name": "Share Capital", "account_type": "equity", "debit": "0", "credit": "125000", "currency": "INR"})

            out_json = tdir / "controller.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verify_checks.py"),
                    "controller",
                    "--trial-balance",
                    str(tb_path),
                    "--allow-non-private-dir",
                    "--out",
                    str(out_json),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["check"], "controller")
            self.assertEqual(len(payload["findings"]), 1)
            self.assertEqual(payload["findings"][0]["kind"], "persistent_suspense_or_clearing_balance")

    def test_agent_coa_roles_override_regex_for_messy_tally_names(self) -> None:
        tb = [
            _row("Cash at Bank", "asset", debit="100000", row_no=2),
            _row("Diff in Op Bal", "asset", debit="25000", row_no=3),
            _row("Kotak OD 4412", "asset", credit="40000", row_no=4),
            _row("Share Capital", "equity", credit="85000", row_no=5),
        ]
        coa_roles = {
            "diff in op bal": "suspense",
            "kotak od 4412": "contra_asset",
        }
        res = check_controller_audit(tb, coa_roles=coa_roles, default_currency="INR")
        kinds = {f["kind"] for f in res["findings"]}
        self.assertEqual(kinds, {"persistent_suspense_or_clearing_balance"})
        self.assertEqual(len(res["lookalikes_filtered"]), 1)
        self.assertEqual(res["lookalikes_filtered"][0]["account_name"], "Kotak OD 4412")


if __name__ == "__main__":
    unittest.main()
