"""Integrated 'dumb-user' E2E evaluation for #32 discovery, repair, simulation, backup/restore, and value ledger."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from cfo_brief import simulate_scenario  # noqa: E402
from discover import discover_and_help  # noqa: E402
from finmath import sha256_file  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402


class TestDumbUserE2E(unittest.TestCase):
    def test_messy_folder_discovery_safe_repair_simulation_and_backup_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw_dir = root / "founder_inbox"
            ws_dir = root / "private_ws"
            backup_dir = root / "backup"
            restore_dir = root / "restored_ws"
            raw_dir.mkdir()
            ws_dir.mkdir()

            # Messy raw exports with Indian symbols, commas, footers, mixed dates, and duplicate bill
            pnl_p = raw_dir / "monthly_pnl.csv"
            pnl_p.write_text(
                "period,revenue,cogs,opex,currency\n"
                "2026-03,Rs. 500000.00,₹300000/-,120000.00,INR\n"
                "Grand Total,500000.00,300000.00,120000.00,INR\n",
                encoding="utf-8",
            )
            inv_p = raw_dir / "vendor_bills.csv"
            inv_p.write_text(
                "invoice_id,invoice_no,vendor_id,date,amount\n"
                "INV-1,BILL-90,V1,15/03/2026,₹25000.00\n"
                "INV-2,BILL-90,V1,15/03/2026,₹25000.00\n",
                encoding="utf-8",
            )
            arap_p = raw_dir / "arap_ageing.csv"
            arap_p.write_text(
                "ledger_side,party,amount,days_overdue\n"
                "AR,Client Alpha,150000.00,22\n"
                "AP,Vendor Beta,80000.00,0\n",
                encoding="utf-8",
            )
            bank_p = raw_dir / "bank_statement.csv"
            bank_p.write_text(
                "date,description,amount,closing_balance\n"
                "20/03/2026,Closing balance check,10000.00,220000.00\n",
                encoding="utf-8",
            )

            orig_hashes = {p.name: sha256_file(p) for p in (pnl_p, inv_p, arap_p, bank_p)}

            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                out = discover_and_help(
                    inputs=[raw_dir],
                    company_id="FOUNDER-1",
                    entity="Foundry Ops Pvt Ltd",
                    period="2026-03",
                    workspace_dir=ws_dir,
                    mode="simple",
                )

                # 1. Originals untouched
                for p in (pnl_p, inv_p, arap_p, bank_p):
                    self.assertEqual(sha256_file(p), orig_hashes[p.name])

                # 2. Safe data repairs applied & duplicate detected + Simple brief emitted
                self.assertGreaterEqual(len(out["repairs_applied"]), 2)
                self.assertEqual(out["duplicate_findings_count"], 1)
                brief = out["brief"]
                self.assertEqual(brief["kpis"]["revenue"], "500000.00")
                self.assertEqual(brief["kpis"]["gross_margin_pct"], "40.00")
                self.assertEqual(brief["kpis"]["ar_overdue"], "150000.00")
                self.assertEqual(brief["kpis"]["cash_balance"], "220000.00")
                self.assertIn("Business Health Brief", brief["markdown"])
                self.assertNotIn("Fact Lineage", brief["markdown"])  # Simple mode omits technical lineage

                # 3. Counterfactual simulator preserves baseline and computes exact Decimal delta
                sim = simulate_scenario(
                    baseline=brief,
                    scenario_name="Collect AR + Hire",
                    collect_ar_amount="100000.00",
                    new_hire_monthly_cost="50000.00",
                )
                self.assertEqual(sim["baseline"]["cash_balance"], "220000.00")
                self.assertEqual(sim["projected"]["operating_profit"], "30000.00")
                self.assertEqual(sim["projected"]["cash_balance"], "270000.00")
                self.assertEqual(sim["deltas"]["cash_balance_delta"], "50000.00")

                # 4. Record decision outcome + Value Ledger + Backup & Restore
                store = FinDetStateStore(ws_dir)
                store.record_decision_outcome(
                    company_id="FOUNDER-1",
                    outcome_id="OUT-1",
                    decision_id="DUP-DUP-001",
                    user_decision="accepted",
                    action_taken="Stopped duplicate payment of BILL-90",
                    observed_outcome="Prevented duplicate INR 25,000 disbursement",
                    value_category="verified_prevented",
                    value_amount="25000.00",
                    currency="INR",
                )
                val_sum = store.value_ledger_summary("FOUNDER-1")
                self.assertEqual(val_sum["totals_by_currency"]["INR"]["verified_prevented"], "25000.00")

                ctx = store.load_control_context("FOUNDER-1")
                self.assertGreaterEqual(len(ctx["active_goals"]), 1)
                self.assertGreaterEqual(ctx["data_repairs_recorded"], 2)

                bk = store.backup_state(backup_dir)
                self.assertTrue(Path(bk["backup_db"]).is_file())
                res = FinDetStateStore.restore_state(backup_dir, restore_dir)
                self.assertEqual(res["status"], "restored")
                self.assertEqual(FinDetStateStore(restore_dir).value_ledger_summary("FOUNDER-1")["totals_by_currency"]["INR"]["verified_prevented"], "25000.00")

                # 5. CLI smoke for discover.py + state_store.py health
                env = {**os.environ, "FINDET_WORKSPACE": str(root)}
                p_cli = subprocess.run(
                    [
                        sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                        "health", "--store-dir", str(restore_dir),
                    ],
                    capture_output=True, text=True, env=env, check=True,
                )
                health = json.loads(p_cli.stdout)
                self.assertTrue(health["passed"])
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws


if __name__ == "__main__":
    unittest.main()
