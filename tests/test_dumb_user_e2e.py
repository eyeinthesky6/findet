"""Integrated 'dumb-user' E2E evaluation for #32 agent-led discovery, explicit repair, simulation, and backup/restore."""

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

from cfo_brief import build_cfo_brief, simulate_scenario  # noqa: E402
from checks.duplicates import check_duplicates  # noqa: E402
from discover import inspect_sources, normalize_working_copy  # noqa: E402
from finmath import load_records, sha256_file  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402


class TestDumbUserE2E(unittest.TestCase):
    def test_agent_led_discovery_explicit_repair_simulation_and_backup_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw_dir = root / "founder_inbox"
            ws_dir = root / "private_ws"
            backup_dir = root / "backup"
            restore_dir = root / "restored_ws"
            raw_dir.mkdir()
            ws_dir.mkdir()

            # Deliberately non-standard filenames & messy cells (agent must inspect, not regex-guess filenames)
            pnl_p = raw_dir / "export_01.csv"
            pnl_p.write_text(
                "period,revenue,cogs,opex,currency\n"
                "2026-03,Rs. 500000.00,₹300000/-,120000.00,INR\n"
                "Grand Total,500000.00,300000.00,120000.00,INR\n",
                encoding="utf-8",
            )
            inv_p = raw_dir / "export_02.csv"
            inv_p.write_text(
                "invoice_id,invoice_no,vendor_id,date,amount\n"
                "INV-1,BILL-90,V1,15/03/2026,₹25000.00\n"
                "INV-2,BILL-90,V1,15/03/2026,₹25000.00\n",
                encoding="utf-8",
            )
            arap_p = raw_dir / "export_03.csv"
            arap_p.write_text(
                "ledger_side,party,amount,days_overdue\n"
                "AR,Client Alpha,150000.00,22\n"
                "AP,Vendor Beta,80000.00,0\n",
                encoding="utf-8",
            )
            bank_p = raw_dir / "export_04.csv"
            bank_p.write_text(
                "date,description,amount,closing_balance\n"
                "20/03/2026,Closing balance check,10000.00,220000.00\n",
                encoding="utf-8",
            )

            orig_hashes = {p.name: sha256_file(p) for p in (pnl_p, inv_p, arap_p, bank_p)}

            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                # Step 1: Agent calls inspect_sources -> receives headers & 5 sample rows with zero regex guessing
                pkt = inspect_sources(inputs=[raw_dir], workspace_dir=ws_dir, company_id="FOUNDER-1")
                self.assertEqual(pkt["files_count"], 4)
                by_name = {item["file"]: item for item in pkt["files"]}
                self.assertIn("revenue", by_name["export_01.csv"]["headers"])
                self.assertIn("invoice_no", by_name["export_02.csv"]["headers"])

                # Step 2: Agent explicitly specifies columns/footers to normalize into working/ (originals untouched)
                n_pnl = normalize_working_copy(
                    input_path=pnl_p, workspace_dir=ws_dir, company_id="FOUNDER-1",
                    money_cols=["revenue", "cogs", "opex"], drop_footer_labels=["Grand Total"],
                )
                n_inv = normalize_working_copy(
                    input_path=inv_p, workspace_dir=ws_dir, company_id="FOUNDER-1",
                    money_cols=["amount"], date_cols=["date"],
                )
                self.assertEqual(n_pnl["footers_dropped"], 1)
                self.assertEqual(n_pnl["money_cells_fixed"], 2)
                self.assertEqual(n_inv["dates_fixed"], 2)
                for p in (pnl_p, inv_p, arap_p, bank_p):
                    self.assertEqual(sha256_file(p), orig_hashes[p.name])

                # Step 3: Agent composes deterministic checks + CFO brief on working copies
                inv_rows = load_records(n_inv["working_csv"])
                for r in inv_rows:
                    r["currency"] = "INR"
                dup_res = check_duplicates(inv_rows, default_currency="INR")
                self.assertEqual(len(dup_res["findings"]), 1)

                store = FinDetStateStore(ws_dir)
                store.upsert_company(company_id="FOUNDER-1", name="Foundry Ops Pvt Ltd", default_currency="INR")
                store.upsert_decision(
                    company_id="FOUNDER-1",
                    decision_id="DUP-001",
                    case_id="discovery",
                    title="Verify potential duplicate invoice BILL-90",
                    impact_amount="25000.00",
                    currency="INR",
                    confidence_tier="verified",
                    recommended_action="Confirm whether INV-1 and INV-2 represent the same bill.",
                )

                pnl_rows = load_records(n_pnl["working_csv"])
                arap_rows = load_records(arap_p)
                for r in arap_rows:
                    r["currency"] = "INR"
                bank_rows = load_records(bank_p)

                brief = build_cfo_brief(
                    company_id="FOUNDER-1",
                    entity="Foundry Ops Pvt Ltd",
                    period="2026-03",
                    currency="INR",
                    pnl_rows=pnl_rows,
                    ar_ap_rows=arap_rows,
                    cash_balance=bank_rows[-1]["closing_balance"],
                    store_dir=ws_dir,
                    mode="simple",
                )
                self.assertEqual(brief["kpis"]["revenue"], "500000.00")
                self.assertEqual(brief["kpis"]["gross_margin_pct"], "40.00")
                self.assertEqual(brief["kpis"]["ar_overdue"], "150000.00")
                self.assertEqual(brief["kpis"]["cash_balance"], "220000.00")
                self.assertNotIn("Fact Lineage", brief["markdown"])

                # Step 4: Counterfactual simulation preserves baseline
                sim = simulate_scenario(
                    baseline=brief,
                    scenario_name="Collect AR + Hire",
                    collect_ar_amount="100000.00",
                    new_hire_monthly_cost="50000.00",
                )
                self.assertEqual(sim["projected"]["cash_balance"], "270000.00")
                self.assertEqual(sim["deltas"]["cash_balance_delta"], "50000.00")

                # Step 5: Record outcome -> Value Ledger -> Online Backup & Restore
                store.record_decision_outcome(
                    company_id="FOUNDER-1",
                    outcome_id="OUT-1",
                    decision_id="DUP-001",
                    user_decision="accepted",
                    action_taken="Stopped duplicate payment of BILL-90",
                    observed_outcome="Prevented duplicate INR 25,000 disbursement",
                    evidence_locator="Owner-confirmed stopped payment register, BILL-90",
                    value_category="verified_prevented",
                    value_amount="25000.00",
                    currency="INR",
                )
                bk = store.backup_state(backup_dir)
                self.assertTrue(Path(bk["backup_db"]).is_file())
                FinDetStateStore.restore_state(backup_dir, restore_dir)
                self.assertEqual(
                    FinDetStateStore(restore_dir).value_ledger_summary("FOUNDER-1")["totals_by_currency"]["INR"]["verified_prevented"],
                    "25000.00",
                )

                # Step 6: CLI smoke on discover.py inspect
                env = {**os.environ, "FINDET_WORKSPACE": str(root)}
                p_cli = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS_DIR / "discover.py"), "inspect", "--input", str(raw_dir)],
                    capture_output=True, text=True, env=env, check=True,
                )
                self.assertEqual(json.loads(p_cli.stdout)["files_count"], 4)
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws


if __name__ == "__main__":
    unittest.main()
