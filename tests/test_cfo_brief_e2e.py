"""Integrated end-to-end milestone tests for #32 CFO brief, lineage, degradation, and UX modes."""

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

from cfo_brief import build_cfo_brief  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402


class TestCfoBriefE2E(unittest.TestCase):
    def test_fresh_vs_resumed_user_degradation_and_progressive_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig_ws = os.environ.get("FINDET_WORKSPACE")
            os.environ["FINDET_WORKSPACE"] = str(root)
            try:
                store_dir = root / "state"
                # 1. Fresh user: bank cash + P&L only (no AR/AP, no 13-week forecast) -> degrades honestly
                m1 = build_cfo_brief(
                    company_id="ACME",
                    entity="Acme India Pvt Ltd",
                    period="2026-02",
                    currency="INR",
                    pnl_rows=[
                        {"file": "pnl_feb.csv", "row": 2, "revenue": "500000.00", "cogs": "300000.00", "opex": "120000.00", "currency": "INR"},
                    ],
                    cash_balance="250000.00",
                    store_dir=store_dir,
                    mode="simple",
                )
                self.assertEqual(m1["kpis"]["gross_margin_pct"], "40.00")
                self.assertEqual(m1["kpis"]["trust"]["pnl"], "verified")
                self.assertEqual(m1["kpis"]["trust"]["working_capital"], "unknown")
                self.assertIn("13-week cash forecast not supplied", " ".join(m1["limitations"]))
                self.assertNotIn("Fact Lineage", m1["markdown"])

                # 2. Seed an open forensic decision & stale source, then resume in Month 2 with margin drop + AR/AP
                store = FinDetStateStore(store_dir)
                store.upsert_decision(
                    company_id="ACME",
                    decision_id="DEC-F1",
                    case_id="CASE-FEB",
                    title="Verify duplicate vendor payout",
                    impact_amount="45000.00",
                    currency="INR",
                    confidence_tier="verified",
                    recommended_action="Confirm UTR with bank before next payout.",
                )
                m2_adv = build_cfo_brief(
                    company_id="ACME",
                    entity="Acme India Pvt Ltd",
                    period="2026-03",
                    currency="INR",
                    pnl_rows=[
                        {"file": "pnl_mar.csv", "row": 2, "revenue": "500000.00", "cogs": "330000.00", "opex": "120000.00", "currency": "INR"},
                    ],
                    ar_ap_rows=[
                        {"file": "arap.csv", "row": 2, "ledger_side": "AR", "amount": "200000.00", "days_overdue": "15", "currency": "INR"},
                        {"file": "arap.csv", "row": 3, "ledger_side": "AP", "amount": "110000.00", "days_overdue": "0", "currency": "INR"},
                    ],
                    cashflow_json={"summary": {"opening_cash": "180000.00", "runway_weeks": "6.5", "trough_cash": "90000.00", "trough_week": 4}},
                    min_cash_buffer="150000.00",
                    store_dir=store_dir,
                    mode="advanced",
                )
                self.assertEqual(m2_adv["kpis"]["gross_margin_pct"], "34.00")
                self.assertEqual(m2_adv["prior_period_deltas"]["gross_margin_pct"], "-6.00")
                titles = [a["title"] for a in m2_adv["actions"]]
                self.assertTrue(any("cash buffer gap" in t.lower() for t in titles))
                self.assertTrue(any("overdue customer receivables" in t.lower() for t in titles))
                self.assertTrue(any("gross margin drop" in t.lower() for t in titles))
                self.assertTrue(any("duplicate vendor payout" in t.lower() for t in titles))
                self.assertIn("Fact Lineage & Formulas", m2_adv["markdown"])
                self.assertIn("DSO:", m2_adv["markdown"])

                # 3. Stale source degrades trust automatically
                store.register_case(company_id="ACME", case_id="CASE-MAR", case_dir=root / "case_mar", period="2026-03")
                store.register_source(
                    company_id="ACME", case_id="CASE-MAR", source_id="EV-1",
                    file_path=root / "pnl_mar.csv", sha256="abc", freshness_status="stale_modified",
                )
                m2_stale = build_cfo_brief(
                    company_id="ACME",
                    entity="Acme India Pvt Ltd",
                    period="2026-04",
                    currency="INR",
                    pnl_rows=[
                        {"file": "pnl_mar.csv", "row": 2, "revenue": "500000.00", "cogs": "330000.00", "opex": "120000.00", "currency": "INR"},
                    ],
                    store_dir=store_dir,
                    mode="guided",
                )
                self.assertEqual(m2_stale["kpis"]["trust"]["pnl"], "stale")
            finally:
                if orig_ws is None:
                    os.environ.pop("FINDET_WORKSPACE", None)
                else:
                    os.environ["FINDET_WORKSPACE"] = orig_ws

    def test_cfo_brief_cli_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pnl_csv = root / "pnl.csv"
            pnl_csv.write_text("revenue,cogs,opex,currency\n100000.00,40000.00,30000.00,USD\n", encoding="utf-8")
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}
            proc = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "US-CO", "--entity", "US SaaS Inc", "--period", "2026-03",
                    "--pnl", str(pnl_csv), "--cash-balance", "120000.00", "--store-dir", str(root / "db"),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            out = json.loads(proc.stdout)
            self.assertEqual(out["kpis"]["currency"], "USD")
            self.assertEqual(out["kpis"]["gross_margin_pct"], "60.00")


if __name__ == "__main__":
    unittest.main()
