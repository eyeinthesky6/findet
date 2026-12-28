"""Integrated end-to-end milestone tests for #32 CFO brief, lineage, degradation, and UX modes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from functools import partial
from pathlib import Path
from unittest.mock import patch
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from cfo_brief import _compute_segment_breakdown, build_cfo_brief, simulate_scenario  # noqa: E402
from checks.finance_ops import check_cfo_cashflow_forecast, check_finance_ops_summary  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402


class TestCfoBriefE2E(unittest.TestCase):

    def test_review_retains_late_decisions_and_every_material_budget_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"FINDET_WORKSPACE": tmp}):
            store = FinDetStateStore(tmp)
            store.upsert_company(company_id="G", name="Group", default_currency="INR")
            scope = {"entity_id": "A", "period": "2026-04", "currency": "INR", "jurisdiction": "IN"}
            store.register_case(company_id="G", case_id="close", case_dir=tmp, review_scope=scope)
            for i in range(8):
                store.upsert_decision(company_id="G", case_id="close", decision_id=f"item-{i}", title=f"Dispute {i}",
                                      impact_amount="800", currency="INR", confidence_tier="derived",
                                      recommended_action="Match the settlement",
                                      review_scope={**scope, "entity_id": "B"} if i == 7 else scope)
            rows = [{"account_name": name, "account_role": "opex", "amount": "120"}
                    for name in ("Rent", "Courier", "Cleaning", "Fuel")]
            brief = build_cfo_brief(company_id="G", entity="A", period="2026-04", currency="INR",
                                    store_dir=tmp, jurisdiction="IN", variance_pct="0", min_variance_amount="0",
                                    pnl_rows=rows, budget_rows=[{**r, "amount": "90"} for r in rows])
            self.assertEqual({a["decision_id"] for a in brief["actions"] if "decision_id" in a},
                             {f"item-{i}" for i in range(7)})
            self.assertEqual(len(brief["actions"]), 11)
            self.assertNotIn("Dispute 7", brief["markdown"])
            for item in brief["actions"]:
                self.assertIn(item["title"], brief["markdown"])
            compact = store.load_control_context("G", review_scope=scope)
            self.assertEqual(len(compact["open_decisions"]), 5)

    def test_dated_commitments_are_distinct_from_future_invoices(self) -> None:
        forecast = partial(check_cfo_cashflow_forecast, [], as_of_date="2026-12-15", default_currency="INR",
                           cash_balance="480000")
        supplier = {"known_on": "2026-12-15", "due_date": "2026-12-16", "amount": "260000", "ledger_side": "AP"}
        pay = {**supplier, "due_date": "2026-12-18", "amount": "340000"}
        late = {"date": "2026-11-17", "due_date": "2026-12-17", "earliest_receipt_date": "2026-12-23",
                "amount": "400000", "ledger_side": "AR"}
        result = forecast(open_invoices=[supplier, pay, late, {**pay, "date": "2026-12-19"}])
        summary = result["input_summary"]
        self.assertEqual(summary["open_invoices_total"], 3)
        self.assertEqual(summary["currency_summary"]["INR"]["forecast_basis"], "dated_open_items")
        self.assertEqual(summary["currency_summary"]["INR"]["cash_outlook"]["projected_gap"], "120000.00")
        self.assertEqual(summary["rolling_13_week_forecast"]["INR"][1]["closing_cash"], "280000.00")
        self.assertTrue(any(gap["kind"] == "post_cutoff_open_items_excluded" for gap in result["coverage_limitations"]))
        with self.assertRaisesRegex(ValueError, "due_date"):
            forecast(open_invoices=[{**pay, "due_date": ""}])

    def test_unavailable_receipt_cannot_fund_earlier_payment(self) -> None:
        invoice = {"date": "2026-12-10", "due_date": "2026-12-16", "amount": "100", "ledger_side": "AR",
                   "earliest_receipt_date": "2026-12-19", "_source_file": "events.csv", "_source_row": 2}
        bill = {"date": "2026-12-11", "due_date": "2026-12-17", "amount": "90", "ledger_side": "AP",
                "_source_file": "events.csv", "_source_row": 3}
        forecast = partial(check_cfo_cashflow_forecast, [], as_of_date="2026-12-15", default_currency="INR")
        result = forecast(open_invoices=[invoice, bill], cash_balance="20")
        week = result["input_summary"]["rolling_13_week_forecast"]["INR"][0]
        self.assertEqual(week["closing_cash"], "30.00")
        outlook = result["input_summary"]["currency_summary"]["INR"]["cash_outlook"]
        self.assertEqual(outlook["projected_gap"], "70.00")
        self.assertEqual(outlook["first_below_date"], "2026-12-17")
        self.assertEqual(result["findings"][0]["kind"], "projected_cash_crunch")
        self.assertEqual(result["findings"][0]["excess_amount"], "70.00")
        self.assertEqual(result["findings"][0]["basis"], "forecast")
        brief = build_cfo_brief(company_id="a", entity="A", period="2026-12", currency="INR", cashflow_json=result)
        self.assertIn("2026-12-17", brief["actions"][0]["action"])
        self.assertEqual(brief["actions"][0]["impact"], "70.00")
        unknown = forecast(open_invoices=[invoice, bill])
        self.assertFalse(unknown["findings"])
        self.assertNotIn("dated_closes", unknown["input_summary"]["rolling_13_week_forecast"]["INR"][0])
        delayed = forecast(open_invoices=[bill, {**invoice, "earliest_receipt_date": "2026-12-22"}], cash_balance="20")
        weeks = delayed["input_summary"]["rolling_13_week_forecast"]["INR"]
        self.assertEqual([row["closing_cash"] for row in weeks[:2]], ["-70.00", "30.00"])
        on_time = forecast(open_invoices=[bill, {**invoice, "earliest_receipt_date": "2026-12-16"}], cash_balance="20")
        self.assertFalse(any(item["kind"] == "projected_cash_crunch" for item in on_time["findings"]))

    def test_unfunded_schedule_needs_an_opening_balance_per_currency(self) -> None:
        bill = {"date": "2026-04-15", "due_date": "2026-05-01", "amount": "100", "ledger_side": "AP"}
        forecast = partial(check_cfo_cashflow_forecast, [], as_of_date="2026-04-30", default_currency="INR")
        unknown = forecast(open_invoices=[bill])
        self.assertFalse(unknown["findings"])
        brief = build_cfo_brief(company_id="a", entity="A", period="2026-04", currency="INR", cashflow_json=unknown)
        self.assertIn("INR", brief["next_smallest_input"])
        self.assertIn("2026-04-30", brief["next_smallest_input"])
        self.assertFalse(brief["actions"])
        mixed = forecast(open_invoices=[bill, {**bill, "currency": "USD"}], cash_balance="0")
        self.assertEqual([f["currency"] for f in mixed["findings"]], ["INR"])
        crunch = mixed["findings"][0]
        self.assertEqual(crunch["excess_amount"], "100.00")
        self.assertEqual(crunch["basis"], "forecast")
        self.assertNotEqual(crunch["status"], "verified_discrepancy")
        for result, cur in ((unknown, "INR"), (mixed, "USD")):
            inputs = result["input_summary"]
            week = inputs["rolling_13_week_forecast"][cur][0]
            self.assertIsNone(week["opening_cash"])
            self.assertIsNone(week["closing_cash"])
            self.assertEqual(week["projected_outflows"], "100.00")
            self.assertEqual(week["cumulative_net_movement"], "-100.00")
            for scenario in inputs["stress_scenarios"][cur].values():
                self.assertIsNone(scenario["breaches_zero"])
                self.assertIsNone(scenario["trough_closing_cash"])

    def test_first_cash_warning_precedes_low_point(self) -> None:
        bill = {"date": "2026-04-15", "due_date": "2026-05-01", "amount": "30", "ledger_side": "AP"}
        forecast = check_cfo_cashflow_forecast([], open_invoices=[bill, {**bill, "due_date": "2026-05-15", "amount": "90"}],
                                               as_of_date="2026-04-30", default_currency="INR", cash_balance="100", min_cash_buffer="80")
        brief = partial(build_cfo_brief, company_id="a", entity="A", period="2026-04", currency="INR", cashflow_json=forecast)
        warning = brief()["actions"][0]
        self.assertIn("week 1", warning["title"])
        self.assertIn("2026-04-30", warning["action"])
        self.assertIn("week 3", warning["action"])
        self.assertEqual(warning["impact"], "100.00")
        self.assertIn("week 3", brief(min_cash_buffer="70")["actions"][0]["title"])

    def test_runway_warning_uses_exact_boundary(self) -> None:
        forecast = partial(check_cfo_cashflow_forecast, [{"date": day, "amount": "-100"} for day in ("2026-04-23", "2026-04-30")],
                           as_of_date="2026-04-30", default_currency="INR")
        for cash, expected in (("1199", ["1.00"]), ("1200", []), ("1201", [])):
            alerts = forecast(cash_balance=cash)["findings"]
            self.assertEqual([a["excess_amount"] for a in alerts if a["kind"] == "short_cash_runway"], expected)

    def test_vendor_bill_cannot_fund_payments_and_unknown_direction_stays_separate(self) -> None:
        base = {"date": "2026-04-02", "due_date": "2026-05-01", "currency": "INR"}
        records = [
            {**base, "amount": "100", "vendor_name": "Supplier"},
            {**base, "amount": "20", "ledger_side": "VENDOR"},
            {**base, "amount": "10", "customer_name": "Customer"},
            {**base, "amount": "800"},
            {**base, "amount": "200", "ledger_side": "AP", "direction": "inflow"},
        ]
        forecast = check_cfo_cashflow_forecast([], open_invoices=records, cash_balance="100", as_of_date="2026-04-30")
        week = forecast["input_summary"]["rolling_13_week_forecast"]["INR"][0]
        self.assertEqual((week["projected_outflows"], week["projected_inflows"], week["closing_cash"]), ("120.00", "10.00", "-10.00"))
        ops = check_finance_ops_summary([], open_invoices=records, as_of_date="2026-04-30")
        buckets = ops["input_summary"]["ageing_buckets_by_side"]["INR"]
        self.assertEqual({side: bucket["current"] for side, bucket in buckets.items()},
                         {"AP": "120.00", "AR": "10.00", "UNKNOWN": "1000.00"})
        for result in (forecast, ops):
            self.assertIn("open_items_direction_unknown", [c["kind"] for c in result["coverage_limitations"]])
        brief = build_cfo_brief(company_id="a", entity="A", period="2026-04", currency="INR", cashflow_json=forecast)
        self.assertIn("payable or receivable", brief["next_smallest_input"])
        self.assertIn("INR 1000.00", brief["markdown"])

    def test_cash_floor_and_partial_answers(self) -> None:
        brief = partial(build_cfo_brief, company_id="a", entity="A", period="2026-04", currency="INR")
        for cash, floor, gap in (("250000", "300000", "50000.00"), ("0", "1", "1.00"), ("-50", "0", "50.00")):
            result = brief(cash_balance=cash, min_cash_buffer=floor)
            self.assertEqual(result["actions"][0]["impact"], gap)
            self.assertEqual(result["actions"][0]["confidence"], "assumption")
            self.assertIn("INR", result["markdown"])
            self.assertIn("bank", result["next_smallest_input"].lower())
        for balance in (None, "300000", "300001"):
            result = brief(cash_balance=balance, min_cash_buffer="300000")
            self.assertFalse(result["actions"])
            self.assertNotIn("No urgent", result["markdown"])
        forecast = check_cfo_cashflow_forecast([], open_invoices=[{
            "entity_id": "A", "ledger_side": "AP", "currency": "INR", "amount": "70",
            "date": "2026-04-01", "due_date": "2026-04-18",
        }], cash_balance="100", min_cash_buffer="50", default_currency="INR", as_of_date="2026-04-15")
        projected = brief(cashflow_json=forecast)
        self.assertEqual(projected["actions"][0]["impact"], "20.00")
        self.assertEqual(projected["actions"][0]["confidence"], "forecast")
        self.assertFalse(brief(cashflow_json=forecast, min_cash_buffer="0")["actions"])
        self.assertFalse(brief(cashflow_json=forecast, cash_balance="20")["actions"])

    def test_margin_bridge_conserves_profit_and_currency_precision(self) -> None:
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"FINDET_WORKSPACE": root}):
            brief = partial(build_cfo_brief, company_id="a", entity="A", currency="INR", store_dir=Path(root) / "state")
            brief(period="2026-03", pnl_rows=[{"revenue": "300000", "cogs": "200000", "opex": "0"}])
            report = brief(period="2026-04", pnl_rows=[{"revenue": "600000", "cogs": "450000", "opex": "10"}])
            bridge = report["driver_bridge"]
            self.assertEqual(bridge["revenue_scale_margin_effect"], "100000.00")
            self.assertEqual(bridge["gross_margin_rate_effect"], "-50000.00")
            self.assertEqual(Decimal(bridge["gross_profit_delta"]) - Decimal(bridge["opex_delta"]), Decimal("49990"))
            self.assertEqual(bridge["operating_profit_delta"], "49990.00")
        report = build_cfo_brief(company_id="b", entity="B", period="2026-04", currency="KWD",
                                 cash_balance="1.001", pnl_rows=[{"revenue": "2.003", "cogs": "1.001", "opex": "0.001"}])
        self.assertEqual(report["kpis"]["operating_profit"], "1.001")
        self.assertEqual(simulate_scenario(baseline=report, scenario_name="collect", collect_ar_amount="0.001")["projected"]["cash_balance"], "1.002")

    def test_budget_needs_both_sides_and_honours_explicit_zero(self) -> None:
        report = build_cfo_brief(company_id="a", entity="A", period="2026-04", currency="INR",
                                 min_variance_amount="0", variance_pct="0",
                                 pnl_rows=[{"account_name": "Rent", "account_role": "opex", "amount": "50"},
                                           {"account_name": "Sales", "account_role": "revenue", "amount": "12000"}],
                                 budget_rows=[{"account_name": "Rent", "account_role": "opex", "amount": "0"},
                                              {"account_name": "Ads", "account_role": "opex", "amount": "20000"}])
        variance = report["budget_variance"]
        self.assertEqual([row["account"] for row in variance["outliers"]], ["Rent"])
        self.assertIsNone(variance["outliers"][0]["variance_pct"])
        self.assertTrue(variance["coverage"])
        self.assertIn("Rent", report["actions"][0]["title"])
        self.assertNotIn("100.00%", report["markdown"])
        self.assertIsNone(variance["total_actual"])
        self.assertEqual(variance["paired_totals"]["actual"], "50.00")

    def test_cash_units_and_overdue_payables_reach_the_founder(self) -> None:
        brief = partial(build_cfo_brief, company_id="a", entity="A", period="2026-04", currency="INR")
        with self.assertRaisesRegex(ValueError, "currency"):
            brief(cash_balance="USD 250", min_cash_buffer="300")
        with self.assertRaisesRegex(ValueError, "currency"):
            brief(cash_balance="250", min_cash_buffer="USD 300")
        with self.assertRaisesRegex(ValueError, "currency"):
            brief(pnl_rows=[{"revenue": "USD 500", "cogs": "100", "opex": "200"}])
        with self.assertRaisesRegex(ValueError, "currency"):
            brief(ar_ap_rows=[{"ledger_side": "AR", "balance": "USD 20"}])
        with self.assertRaisesRegex(ValueError, "currency"):
            brief(pnl_rows=[{"Turnover": "USD 500"}], column_map={"revenue": "Turnover"})
        with self.assertRaisesRegex(ValueError, "currency"):
            simulate_scenario(baseline=brief(cash_balance="1000"), scenario_name="hire", new_hire_monthly_cost="USD 500")
        other = brief(cashflow_json={"summary": {"opening_cash": "100", "currency": "USD", "trough_cash": "-200"}})
        self.assertIsNone(other["kpis"]["cash_balance"])
        self.assertFalse(other["actions"])
        payable = {"ledger_side": "AP", "amount": "150", "days_overdue": "2"}
        due = brief(ar_ap_rows=[payable])
        self.assertEqual(due["actions"][0]["impact"], "150.00")
        self.assertIn("overdue", due["markdown"])
        unaged = brief(ar_ap_rows=[{**payable, "days_overdue": ""}])
        self.assertFalse(unaged["actions"])
        self.assertIn("overdue amount unknown", unaged["markdown"])


    def test_segment_margin_withholds_unassigned_costs_and_distinguishes_known_zero(self) -> None:
        revenue = {"segment": "Services", "account_role": "revenue", "amount": "100"}
        unknown, = _compute_segment_breakdown([revenue], {}, {}, Decimal("100"))
        self.assertIsNone(unknown["gross_margin_pct"])
        partially_mapped, = _compute_segment_breakdown(
            [revenue, {"segment": "Services", "account_role": "cogs", "amount": "10"}, {"account_role": "cogs", "amount": "60"}],
            {}, {}, Decimal("100"),
        )
        self.assertIsNone(partially_mapped["cogs"])
        self.assertIsNone(partially_mapped["gross_margin_pct"])
        confirmed_zero, = _compute_segment_breakdown(
            [revenue, {"segment": "Services", "account_role": "cogs", "amount": "0"}], {}, {}, Decimal("100"),
        )
        self.assertEqual(confirmed_zero["gross_margin_pct"], "100.00")

    def test_scenario_deltas_stay_reproducible_without_inventing_missing_baselines(self) -> None:
        baseline = {"kpis": {"currency": "USD", "revenue": "1000.00", "gross_profit": "900.00",
                             "operating_profit": "700.00", "cash_balance": "1000.00"}}
        scenarios = [
            ("collections", {"collect_ar_amount": "200"}, "200.00"),
            ("operating cost reduction", {"cut_opex_pct": "10"}, "20.00"),
            ("revenue shock", {"revenue_delta_pct": "-10"}, "-90.00"),
            ("hiring", {"new_hire_monthly_cost": "150"}, "-150.00"),
            ("deferred supplier payment", {"defer_ap_amount": "50"}, "50.00"),
        ]
        for name, assumptions, expected in scenarios:
            with self.subTest(name=name):
                result = simulate_scenario(baseline=baseline, scenario_name=name, **assumptions)
                self.assertEqual(result["deltas"]["cash_balance_delta"], expected)

        incomplete = {"kpis": {"currency": "USD", "revenue": "1000.00", "gross_profit": None,
                               "operating_profit": None, "cash_balance": None}}
        collect = simulate_scenario(baseline=incomplete, scenario_name="collect", collect_ar_amount="200")
        self.assertIsNone(collect["baseline"]["cash_balance"])
        self.assertIsNone(collect["projected"]["cash_balance"])
        self.assertEqual(collect["deltas"]["cash_balance_delta"], "200.00")
        shock = simulate_scenario(baseline=incomplete, scenario_name="shock", revenue_delta_pct="-10")
        self.assertEqual(shock["projected"]["revenue"], "900.00")
        self.assertIsNone(shock["projected"]["operating_profit"])
        self.assertIsNone(shock["deltas"]["cash_balance_delta"])

    def test_native_forecast_and_partial_working_capital_preserve_source_scope(self) -> None:
        pnl = [{"revenue": "1000", "cogs": "100", "opex": "200", "currency": "USD"}]
        ar = {"entity_id": "Example", "ledger_side": "AR", "currency": "USD", "date": "2026-04-15",
              "due_date": "2026-04-18", "amount": "200"}
        forecast = check_cfo_cashflow_forecast([], open_invoices=[ar], cash_balance="1000",
                                               default_currency="USD", as_of_date="2026-04-15")
        self.assertEqual(forecast["parameters"]["opening_cash_currency"], "USD")
        report = build_cfo_brief(company_id="example", entity="Example", period="2026-04", currency="USD",
                                 pnl_rows=pnl, ar_ap_rows=[ar], cashflow_json=forecast)
        kpis = report["kpis"]
        self.assertEqual(kpis["cash_balance"], "1000.00")
        self.assertEqual(kpis["ar_total"], "200.00")
        self.assertIsNone(kpis["ar_overdue"])
        self.assertIsNone(kpis["ap_total"])
        self.assertIsNone(kpis["ap_overdue"])
        self.assertIsNone(kpis["dpo_days"])
        self.assertNotIn("Open payables: **0.00**", report["markdown"])

        payable = {**ar, "ledger_side": "AP", "amount": "0", "days_overdue": "0"}
        ap_only = build_cfo_brief(company_id="example", entity="Example", period="2026-04", currency="USD",
                                  pnl_rows=pnl, ar_ap_rows=[payable])
        self.assertIsNone(ap_only["kpis"]["ar_total"])
        self.assertEqual(ap_only["kpis"]["ap_total"], "0.00")
        self.assertEqual(ap_only["kpis"]["ap_overdue"], "0.00")

        for entity, period in (("Other company", "2026-04"), ("Example", "2026-05")):
            foreign = build_cfo_brief(company_id="example", entity=entity, period=period, currency="USD", cashflow_json=forecast)
            self.assertIsNone(foreign["kpis"]["cash_balance"])
            self.assertIn("different entity, period or currency", " ".join(foreign["limitations"]))

    def test_india_close_versions_keep_forecast_assumptions_and_reject_other_scope(self) -> None:
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"FINDET_WORKSPACE": root}):
            store = FinDetStateStore(root)
            pnl = [{"entity_id": "INDIA", "period": "2026-04", "currency": "INR", "revenue": "1000", "cogs": "400",
                    "opex": "100", "_source_file": "ledger.csv", "_source_row": 7}]
            open_item = {"entity_id": "INDIA", "currency": "INR", "ledger_side": "AR", "date": "2026-04-15",
                         "due_date": "2026-04-18", "amount": "100"}

            def forecast(offset: str) -> dict[str, Any]:
                return check_cfo_cashflow_forecast([], open_invoices=[open_item], cash_balance=offset,
                                                   default_currency="INR", as_of_date="2026-04-15")

            scoped_brief = partial(build_cfo_brief, company_id="SME", entity="INDIA", currency="INR", store_dir=root)
            first = scoped_brief(period="2026-04", pnl_rows=pnl, cashflow_json=forecast("1000"))
            self.assertIsNotNone(first["snapshot_version"])
            repeated = scoped_brief(period="2026-04", pnl_rows=pnl, cashflow_json=forecast("1000"))
            self.assertEqual(first["snapshot_version"], repeated["snapshot_version"])
            revised = scoped_brief(period="2026-04", pnl_rows=pnl, cashflow_json=forecast("900"))
            self.assertNotEqual(first["snapshot_version"], revised["snapshot_version"])

            prior = store.prior_cfo_snapshot("SME", entity="INDIA", period="2026-05", currency="INR")
            self.assertIsNotNone(prior)
            assert prior is not None
            self.assertEqual(prior["version_id"], revised["snapshot_version"])
            self.assertEqual(prior["payload"]["forecast"]["parameters"]["opening_cash"], "900.00")
            self.assertEqual(prior["payload"]["source_rows"]["pnl"], {"ledger.csv": ["7"]})
            self.assertIsNone(store.prior_cfo_snapshot("SME", entity="OTHER", period="2026-05", currency="INR"))
            self.assertIsNone(store.prior_cfo_snapshot("SME", entity="INDIA", period="2026-05", currency="GBP"))
            with store._connect() as conn:
                saved = conn.execute("SELECT version_id FROM cfo_snapshot_versions;").fetchall()
            self.assertEqual({row["version_id"] for row in saved}, {first["snapshot_version"], revised["snapshot_version"]})

            may_pnl = [{**pnl[0], "period": "2026-05", "revenue": "1200"}]
            monthly = scoped_brief(period="2026-05", pnl_rows=may_pnl)
            self.assertEqual(monthly["prior_period_deltas"]["revenue"], "200.00")
            mixed_durations = scoped_brief(period="2026-05", pnl_rows=may_pnl, period_days=90)
            self.assertEqual(mixed_durations["prior_period_deltas"], {})

    def test_scores_bank_based_forecast_only_for_an_earlier_version_with_same_accounts_and_date(self) -> None:
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"FINDET_WORKSPACE": root}):
            scoped_brief = partial(build_cfo_brief, company_id="SME", entity="INDIA", currency="INR", store_dir=root)
            cashflow = check_cfo_cashflow_forecast([], cash_balance="1000", default_currency="INR", as_of_date="2026-03-29")
            cashflow["input_summary"].update({"opening_cash_basis": "case_bank_register", "opening_cash_bank_accounts": ["BANK-1"]})
            self.assertEqual(cashflow["input_summary"]["rolling_13_week_forecast"]["INR"][0]["week_end"], "2026-04-04")
            with patch("state_store._utc_now", return_value="2026-03-29T08:00:00Z"):
                scoped_brief(period="2026-03", cashflow_json=cashflow, forecast_receipt={"path": "forecast.json", "sha256": "forecast-hash"})
            bank_scope: dict[str, object] = {
                "entity_id": "INDIA", "as_of": "2026-04-04", "verified_statements": 1,
                "bank_closing_by_currency": {"INR": "960"}, "bank_accounts_by_currency": {"INR": ["BANK-1"]},
            }
            register = {"check": "bank_register", "movements": [], "coverage_limitations": [], "cash_register_review": bank_scope}
            receipt = {"path": "bank-close.json", "sha256": "bank-hash"}
            for start, account in (("2026-04-03", "BANK-1"), ("2026-04-04", "BANK-2")):
                other = check_cfo_cashflow_forecast([], cash_balance="960", min_cash_buffer="1000",
                                                    default_currency="INR", as_of_date=start)
                other["input_summary"].update({"opening_cash_basis": "case_bank_register",
                                               "opening_cash_bank_accounts": [account]})
                separate = build_cfo_brief(company_id="SME", entity="INDIA", currency="INR", period="2026-04",
                                           bank_register=(register, receipt), cashflow_json=other)
                self.assertIsNone(separate["kpis"]["min_cash_buffer"])
                self.assertFalse(separate["actions"])
                self.assertIn("checked bank date and accounts", " ".join(separate["limitations"]))
            brief = scoped_brief(period="2026-04", bank_register=(register, receipt))
            self.assertEqual(brief["forecast_actual"]["actual_minus_forecast"], "-40.00")
            late_forecast = check_cfo_cashflow_forecast([], cash_balance="960", default_currency="INR", as_of_date="2026-03-29")
            late_forecast["input_summary"].update({"opening_cash_basis": "case_bank_register", "opening_cash_bank_accounts": ["BANK-1"]})
            with patch("state_store._utc_now", return_value="2026-04-06T08:00:00Z"):
                scoped_brief(period="2026-03", cashflow_json=late_forecast, forecast_receipt={"path": "late.json", "sha256": "late-hash"})
            rerun = scoped_brief(period="2026-04", bank_register=(register, receipt))
            self.assertEqual(rerun["forecast_actual"], brief["forecast_actual"])
            bank_scope["bank_accounts_by_currency"] = {"INR": ["BANK-1", "BANK-2"]}
            self.assertIsNone(scoped_brief(period="2026-04", bank_register=(register, receipt))["forecast_actual"])
            bank_scope["bank_accounts_by_currency"] = {"INR": ["BANK-1"]}
            bank_scope["as_of"] = "2026-04-05"
            self.assertIsNone(scoped_brief(period="2026-04", bank_register=(register, receipt))["forecast_actual"])

    def test_cfo_treats_saved_mapping_guesses_as_hints_until_confirmed(self) -> None:
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"FINDET_WORKSPACE": root}):
            store = FinDetStateStore(root)
            store.upsert_company(company_id="SME", name="India SME", default_currency="INR")
            mapping = {"revenue": "Turnover", "cogs": "Direct Spend", "opex": "Overheads"}
            rows = [{"Turnover": "1000", "Direct Spend": "0", "Overheads": "75", "currency": "INR"}]
            scoped_brief = partial(build_cfo_brief, company_id="SME", entity="INDIA", period="2026-04", currency="INR", store_dir=root)
            store.upsert_semantic_mapping(company_id="SME", mapping_kind="column_map", scope_key="cfo_pnl", mapping=mapping)
            store.upsert_semantic_mapping(company_id="SME", mapping_kind="coa_role", scope_key="Invoice value", mapping="revenue")
            self.assertIsNone(scoped_brief(pnl_rows=rows)["kpis"]["revenue"])
            self.assertNotIn("invoice value", store.get_coa_roles("SME", confirmed_only=True))
            store.upsert_semantic_mapping(company_id="SME", mapping_kind="column_map", scope_key="cfo_pnl",
                                          mapping=mapping, source_status="user_confirmed")
            self.assertEqual(scoped_brief(pnl_rows=rows)["kpis"]["operating_profit"], "925.00")

    def test_unmapped_pnl_abstains_and_explicit_zero_survives_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pnl_rows = [{"Turnover": "1000", "Direct Spend": "0", "Overheads": "75"}]
            unmapped = build_cfo_brief(
                company_id="A", entity="A", period="2026-03", currency="GBP", pnl_rows=pnl_rows, store_dir=Path(tmp),
            )
            self.assertIsNone(unmapped["kpis"]["revenue"])
            self.assertEqual(unmapped["kpis"]["trust"]["pnl"], "unknown")
            store = FinDetStateStore(Path(tmp))
            with store._connect() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0], 0)

            mapped = build_cfo_brief(
                company_id="A", entity="A", period="2026-03", currency="GBP", pnl_rows=pnl_rows, store_dir=Path(tmp),
                column_map={"revenue": "Turnover", "cogs": "Direct Spend", "opex": "Overheads"},
            )
            self.assertEqual(mapped["kpis"]["revenue"], "1000.00")
            self.assertEqual(mapped["kpis"]["gross_margin_pct"], "100.00")
            self.assertEqual(mapped["kpis"]["operating_profit"], "925.00")

    def test_cfo_keeps_entity_and_period_separate_in_report_and_store(self) -> None:
        def pnl(entity: str, period: str, revenue: str) -> dict[str, str]:
            return {"entity": entity, "period": period, "revenue": revenue, "cogs": "10", "opex": "10", "currency": "GBP"}

        with tempfile.TemporaryDirectory() as tmp:
            report = build_cfo_brief(
                company_id="group", entity="A", period="2026-03", currency="GBP", store_dir=Path(tmp),
                pnl_rows=[pnl("A", "2026-03", "100"), pnl("B", "2026-03", "200"), pnl("A", "2026-02", "300"), pnl("", "2026-03", "400")],
                ar_ap_rows=[
                    {"entity_id": "A", "reporting_period": "2026-03", "ledger_side": "AR", "amount": "25", "currency": "GBP"},
                    {"entity_id": "B", "reporting_period": "2026-03", "ledger_side": "AR", "amount": "999", "days_overdue": "3", "currency": "GBP"},
                ],
            )
            self.assertEqual(report["kpis"]["revenue"], "100.00")
            self.assertEqual(report["kpis"]["ar_total"], "25.00")
            self.assertIsNone(report["kpis"]["ar_overdue"])
            self.assertIn("excluded 3 row(s)", " ".join(report["limitations"]))
            self.assertNotIn("Collect overdue customer receivables", [item["title"] for item in report["actions"]])
            with FinDetStateStore(Path(tmp))._connect() as conn:
                facts = conn.execute("SELECT entity, period, value_decimal FROM financial_facts WHERE metric_key = 'revenue'").fetchall()
                self.assertEqual([tuple(row) for row in facts], [("A", "2026-03", "100.00")])

    def test_cfo_scope_isolates_stored_support_records_and_keeps_legacy_in_inbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"FINDET_WORKSPACE": tmp}):
            store = FinDetStateStore(tmp)
            store.upsert_company(company_id="GROUP", name="Group", default_currency="INR")
            scope = {"entity_id": "INDIA", "period": "2026-03", "currency": "INR", "jurisdiction": "IN"}
            for case_id, case_scope in (
                ("current", scope),
                ("other-entity", {**scope, "entity_id": "OTHER"}),
                ("prior-month", {**scope, "period": "2026-02"}),
                ("other-currency", {**scope, "currency": "GBP"}),
                ("legacy", None),
            ):
                store.register_case(company_id="GROUP", case_id=case_id, case_dir=tmp, review_scope=case_scope)
                store.upsert_decision(
                    company_id="GROUP", case_id=case_id, decision_id=case_id, title=f"Decision {case_id}",
                    impact_amount="25", currency="INR", confidence_tier="derived", recommended_action="Check source",
                )
                store.upsert_information_need(
                    company_id="GROUP", case_id=case_id, need_id=case_id, question="What changed?",
                    why_it_matters="Close review", smallest_input=f"Evidence for {case_id}",
                )
                store.upsert_control_gap(
                    company_id="GROUP", case_id=case_id, gap_id=case_id, process_name=f"Process {case_id}",
                    gap_type="evidence_incomplete", applicable_control="Approval",
                )
                if case_id != "current":
                    store.register_source(company_id="GROUP", case_id=case_id, source_id=case_id,
                                          file_path=f"{case_id}.csv", sha256="test", freshness_status="stale")
            store.upsert_decision(
                company_id="GROUP", case_id="legacy", decision_id="scoped-finding", title="Scoped finding",
                impact_amount="25", currency="INR", confidence_tier="derived", recommended_action="Check source", review_scope=scope,
            )
            brief = build_cfo_brief(company_id="GROUP", entity="INDIA", period="2026-03", currency="INR",
                                    store_dir=tmp, mode="advanced", cash_balance="1000")
            self.assertEqual({item["title"] for item in brief["actions"]}, {"Decision current", "Scoped finding"})
            self.assertEqual(brief["next_smallest_input"], "Evidence for current")
            self.assertIn("Process current", brief["markdown"])
            self.assertNotIn("Process other", brief["markdown"])
            self.assertEqual(brief["kpis"]["trust"]["cash"], "assumption")
            self.assertIn("legacy", {item["need_id"] for item in store.load_control_context("GROUP")["open_information_needs"]})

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
                    case_id="CASE-MAR",
                    title="Verify duplicate vendor payout",
                    impact_amount="45000.00",
                    currency="INR",
                    confidence_tier="verified",
                    recommended_action="Confirm UTR with bank before next payout.",
                    review_scope={"entity_id": "Acme India Pvt Ltd", "period": "2026-03", "currency": "INR", "jurisdiction": "IN"},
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
                store.register_case(
                    company_id="ACME", case_id="CASE-APR", case_dir=root / "case_apr", period="2026-04",
                    review_scope={"entity_id": "Acme India Pvt Ltd", "period": "2026-04", "currency": "INR", "jurisdiction": "IN"},
                )
                store.register_source(
                    company_id="ACME", case_id="CASE-APR", source_id="EV-1",
                    file_path=root / "pnl_apr.csv", sha256="abc", freshness_status="stale_modified",
                )
                m2_stale = build_cfo_brief(
                    company_id="ACME",
                    entity="Acme India Pvt Ltd",
                    period="2026-04",
                    currency="INR",
                    pnl_rows=[
                        {"file": "pnl_apr.csv", "row": 2, "revenue": "500000.00", "cogs": "330000.00", "opex": "120000.00", "currency": "INR"},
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
                    sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "US-CO", "--entity", "US SaaS Inc", "--period", "2026-03",
                    "--pnl", str(pnl_csv), "--cash-balance", "120000.00", "--store-dir", str(root / "db"),
                    "--out", str(root / "owner.md"),
                ],
                capture_output=True, encoding="utf-8", env=env, check=True,
            )
            out = json.loads(proc.stdout)
            self.assertEqual(out["kpis"]["currency"], "USD")
            self.assertEqual(out["kpis"]["gross_margin_pct"], "60.00")
            self.assertEqual((root / "owner.md").read_text(encoding="utf-8"), out["markdown"])
            advanced = subprocess.run([*proc.args[:-1], str(root / "scenario.md"), "--mode", "advanced",
                                       "--simulate", "Hiring", "--new-hire-monthly", "15000"],
                                      capture_output=True, encoding="utf-8", env=env, check=True)
            scenario = (root / "scenario.md").read_text(encoding="utf-8")
            self.assertIn("Hiring", scenario)
            self.assertIn(json.loads(advanced.stdout)["simulation"]["projected"]["operating_profit"], scenario)
            before = pnl_csv.read_bytes()
            rejected = subprocess.run([*proc.args[:-1], str(pnl_csv)], capture_output=True, text=True, env=env)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(pnl_csv.read_bytes(), before)

    def test_budget_vs_actual_segment_margin_and_driver_bridge_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store_dir = root / "store"
            env = {**os.environ, "FINDET_WORKSPACE": str(root)}

            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "DRV-CO", "--currency", "INR",
                    "--kind", "coa_role", "--scope-key", "pnl_accounts",
                    "--mapping-json", json.dumps({
                        "Retainer Income": "revenue",
                        "Contractor Delivery": "cogs",
                        "Paid Ads": "opex",
                    }),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "DRV-CO", "--currency", "INR",
                    "--kind", "driver_rule", "--scope-key", "contractor_margin",
                    "--mapping-json", json.dumps({
                        "driver": "Contractor utilization & billing rate",
                        "target": "gross_margin_pct",
                        "mechanism": "Unbilled contractor hours compress gross margin directly.",
                    }),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "state_store.py"),
                    "save-mapping", "--store-dir", str(store_dir),
                    "--company-id", "DRV-CO", "--currency", "INR",
                    "--kind", "driver_rule", "--scope-key", "unconfirmed_guess",
                    "--source-status", "agent_inferred",
                    "--mapping-json", json.dumps({
                        "driver": "Guessed unconfirmed link",
                        "target": "opex",
                    }),
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            # Period 1 baseline for prior-period driver bridge
            p1_pnl = root / "p1_pnl.csv"
            p1_pnl.write_text(
                "Stream,Actual_Val,Currency\n"
                "Retainer Income,500000.00,INR\n"
                "Contractor Delivery,200000.00,INR\n"
                "Paid Ads,100000.00,INR\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "DRV-CO", "--entity", "Driver Co", "--period", "2026-04",
                    "--currency", "INR", "--pnl", str(p1_pnl), "--store-dir", str(store_dir),
                    "--columns-json", json.dumps({"account": "Stream", "amount": "Actual_Val"}),
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            # Period 2 with Budget vs Actual (qty for price/volume bridge) and Segments
            p2_pnl = root / "p2_pnl.csv"
            p2_pnl.write_text(
                "Stream,Segment,Actual_Val,Units,Currency\n"
                "Retainer Income,Enterprise,400000.00,40,INR\n"
                "Retainer Income,SMB,200000.00,25,INR\n"
                "Contractor Delivery,Enterprise,160000.00,40,INR\n"
                "Contractor Delivery,SMB,110000.00,25,INR\n"
                "Paid Ads,SMB,150000.00,1,INR\n",
                encoding="utf-8",
            )
            p2_budget = root / "p2_budget.csv"
            p2_budget.write_text(
                "Stream,Plan_Val,Units,Currency\n"
                "Retainer Income,600000.00,60,INR\n"
                "Contractor Delivery,210000.00,60,INR\n"
                "Paid Ads,100000.00,1,INR\n",
                encoding="utf-8",
            )
            p2 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "cfo_brief.py"),
                    "--company-id", "DRV-CO", "--entity", "Driver Co", "--period", "2026-05",
                    "--currency", "INR", "--pnl", str(p2_pnl), "--budget", str(p2_budget),
                    "--store-dir", str(store_dir), "--mode", "guided",
                    "--columns-json", json.dumps({
                        "account": "Stream",
                        "segment": "Segment",
                        "amount": "Actual_Val",
                        "budget_amount": "Plan_Val",
                        "qty": "Units",
                    }),
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            out = json.loads(p2.stdout)
            bva = out["budget_variance"]
            self.assertIsNotNone(bva)
            self.assertEqual(bva["total_budget"], "910000.00")
            self.assertEqual(bva["total_actual"], "1020000.00")
            by_acct = {o["account"]: o for o in bva["outliers"]}
            self.assertEqual(by_acct["Contractor Delivery"]["direction"], "unfavorable")
            self.assertEqual(by_acct["Contractor Delivery"]["variance"], "60000.00")
            self.assertIn("Volume var:", by_acct["Contractor Delivery"]["fpa_calculation"])
            self.assertEqual(by_acct["Paid Ads"]["direction"], "unfavorable")

            segs = {s["segment"]: s for s in out["segment_breakdown"]}
            self.assertEqual(segs["Enterprise"]["gross_margin_pct"], "60.00")
            self.assertEqual(segs["SMB"]["gross_margin_pct"], "45.00")

            drv = out["driver_bridge"]
            self.assertIsNotNone(drv)
            self.assertEqual(drv["revenue_delta"], "100000.00")
            self.assertEqual(drv["gross_profit_delta"], "30000.00")
            self.assertEqual(drv["opex_delta"], "50000.00")
            self.assertEqual(drv["operating_profit_delta"], "-20000.00")
            self.assertEqual(len(drv["learned_driver_links"]), 1)

            self.assertIn("Budget vs Actual Drivers", out["markdown"])
            self.assertIn("Segment Margin Breakdown", out["markdown"])


class TestCfoBriefIntakeFixes(unittest.TestCase):
    """Regression tests for fix-intake: AR/AP unknown message improvements and blank-amount handling."""

    def _make_ar_rows(self, headers: list[str], rows: list[list[str]]) -> list[dict[str, Any]]:
        result = []
        for i, row in enumerate(rows, start=2):
            d: dict[str, Any] = dict(zip(headers, row))
            d["_source_file"] = "ar.csv"
            d["_source_row"] = i
            result.append(d)
        return result

    def test_ar_unknown_message_names_file_and_columns_and_flag(self) -> None:
        """intake-4: unknown AR message must say file was read, list columns, mention --columns-json."""
        ar_rows = self._make_ar_rows(
            ["Customer", "Outstanding", "Due Dt"],
            [["Acme", "75000", "2026-04-30"], ["Beta", "120000", "2026-05-15"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=ar_rows,
        )
        limitations = brief.get("limitations", [])
        ar_lim = next((lim for lim in limitations if "--columns-json" in lim or "receivable" in lim.lower()), "")
        # Must mention that the file was read (column info), and the flag
        assert "--columns-json" in ar_lim, f"Expected --columns-json in limitation: {ar_lim!r}"
        # Must list at least one of the actual columns found
        assert any(col in ar_lim for col in ("Customer", "Outstanding", "Due Dt")), (
            f"Expected column names in limitation: {ar_lim!r}"
        )

    def test_ar_title_case_column_match_inside_cfo_brief(self) -> None:
        """intake-8: Title Case column names (Amount, Type) matched inside cfo_brief only."""
        ar_rows = self._make_ar_rows(
            ["Customer", "Amount", "Type"],
            [["Acme", "75000", "AR"], ["Beta", "120000", "AR"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=ar_rows,
        )
        kpis = brief.get("kpis", {})
        # ar_total should be recognized (not unknown)
        assert kpis.get("ar_total") is not None, (
            f"Expected ar_total to be matched with Title Case columns, kpis={kpis}"
        )
        assert kpis["ar_total"] != "unknown", f"ar_total must not be unknown: {kpis['ar_total']}"

    def test_blank_amount_keeps_total_unknown_with_blank_info(self) -> None:
        """intake-10 (task decision): blank amount row keeps total UNKNOWN; limitation explains blank rows."""
        ar_rows = self._make_ar_rows(
            ["customer", "amount", "ledger_side"],
            [["Acme", "75000", "AR"], ["Beta", "120000", "AR"], ["Gamma", "", "AR"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=ar_rows,
        )
        kpis = brief.get("kpis", {})
        limitations = brief.get("limitations", [])
        # Total must remain unknown (not partial) when any amount is blank
        ar_total_val = kpis.get("ar_total")
        assert ar_total_val is None or str(ar_total_val) in ("unknown", "None"), (
            f"ar_total must remain UNKNOWN with blank rows, got: {ar_total_val}"
        )
        # Limitation must mention blank rows and subtotal of readable rows
        ar_lim = next((lim for lim in limitations if "receivable" in lim.lower()), "")
        assert "1" in ar_lim and ("blank" in ar_lim.lower() or "missing" in ar_lim.lower()), (
            f"Limitation must mention blank row count: {ar_lim!r}"
        )
        # Must mention the subtotal of readable rows (195000)
        assert "195000" in ar_lim or "195,000" in ar_lim or "incomplete" in ar_lim.lower(), (
            f"Limitation should mention subtotal of readable rows: {ar_lim!r}"
        )


    def test_cfo_first_supplied_collision_treated_as_unmatched(self) -> None:
        """intake-11: when two row columns normalize to the same alias and none is an exact match, treat as unmatched."""
        # Two columns that both normalize to "openamount": "Open Amount" and "OpenAmount".
        # Neither is an exact match for the internal alias "open_amount", so the lookup
        # must return None (not silently pick the first).
        rows = self._make_ar_rows(
            ["Open Amount", "OpenAmount", "ledger_side"],
            [["75000", "80000", "AR"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=rows,
        )
        kpis = brief.get("kpis", {})
        # ar_total must remain unknown because the amount column is ambiguous.
        ar_total = kpis.get("ar_total")
        assert ar_total is None or str(ar_total) in ("unknown", "None"), (
            f"Expected ar_total to remain unknown on alias collision, got {ar_total!r}"
        )

    def test_no_payables_rows_says_no_rows_found_not_unmatched(self) -> None:
        """intake-12: when columns ARE matched but file has only AR rows, say no payables rows were found."""
        # All rows have side="AR"; ledger_side column is present and matched.
        rows = self._make_ar_rows(
            ["customer", "amount", "ledger_side"],
            [["Acme", "75000", "AR"], ["Beta", "120000", "AR"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=rows,
        )
        limitations = brief.get("limitations", [])
        ap_lim = next((lim for lim in limitations if "payable" in lim.lower()), "")
        # Must NOT claim columns were unmatched
        assert "--columns-json" not in ap_lim, (
            f"Should not claim columns unmatched when side column IS matched: {ap_lim!r}"
        )
        # Must say no payables rows were found
        assert "no" in ap_lim.lower() or "not found" in ap_lim.lower() or "were found" in ap_lim.lower(), (
            f"Expected 'no payables rows found' message, got: {ap_lim!r}"
        )

    def test_unmapped_side_values_named_in_limitation(self) -> None:
        """intake-13: when rows have a recognisable side column but values don't map to AR/AP, name them."""
        # Row has side="Debit" which is not a recognized alias for AR or AP.
        rows = self._make_ar_rows(
            ["customer", "amount", "ledger_side"],
            [["Acme", "75000", "Debit"], ["Beta", "120000", "Credit"]],
        )
        brief = build_cfo_brief(
            company_id="X", entity="X", period="2026-04", currency="INR",
            ar_ap_rows=rows,
        )
        limitations = brief.get("limitations", [])
        # At least one limitation must mention the unmapped side values.
        combined = " ".join(limitations).lower()
        assert "debit" in combined or "credit" in combined or "unrecogni" in combined, (
            f"Expected unmapped side values named in limitations: {limitations}"
        )


if __name__ == "__main__":
    unittest.main()
