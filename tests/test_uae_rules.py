"""UAE rules: exact limits, dates and missing evidence. All records are invented."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from checks.uae_statutory import check_uae_statutory_audit as audit  # noqa: E402
from checks.uae_statutory import load_uae_rules, rule_on  # noqa: E402
from finmath import FinDataError  # noqa: E402
from triage import _build_title  # noqa: E402

TRN = "100123456789012"


def kinds(result: dict[str, Any]) -> list[str]:
    return [finding["kind"] for finding in result["findings"]]


def limits(result: dict[str, Any]) -> str:
    return " ".join(item["detail"] for item in result["coverage_limitations"])


def line(**fields: str) -> dict[str, Any]:
    return {"file": "vat.csv", "row": 2, "invoice_id": "V1", "period": "2026-Q3", "side": "input", "trn": TRN,
            "net_amount": "1000", "vat_amount": "50", "vat_treatment": "standard", "currency": "AED", **fields}


def months(amount: str, count: int = 12, **fields: str) -> list[dict[str, Any]]:
    return [{"file": "rev.csv", "row": i + 2, "entity": "Shop", "amount": amount, "currency": "AED",
             "period": f"{2025 + (i + 6) // 12}-{(i + 6) % 12 + 1:02d}", "vat_treatment": "standard", **fields} for i in range(count)]


class RulesFileTests(unittest.TestCase):
    def test_every_dated_rule_names_its_source_and_evidence(self) -> None:
        rules = load_uae_rules()
        rows = [row for group in ("vat", "corporate_tax", "penalties", "payroll") for entries in rules[group].values() for row in entries]
        rows += rules["upcoming"]
        self.assertGreater(len(rows), 15)
        for row in rows:
            date.fromisoformat(row["effective_from"])
            self.assertTrue(row["source_url"].split("/")[2].endswith(".gov.ae"), row)
            self.assertIn(row["evidence_basis"], rules["evidence_basis_values"])
            self.assertTrue(row["citation"])

    def test_rule_selection_respects_dates_and_overlaps(self) -> None:
        old = {"effective_from": "2020-01-01", "effective_to": "2020-12-31"}
        new = {"effective_from": "2021-01-01", "effective_to": None}
        self.assertIs(rule_on([old, new], date(2020, 12, 31)), old)
        self.assertIs(rule_on([old, new], date(2021, 1, 1)), new)
        self.assertIsNone(rule_on([old], date(2021, 1, 1)))
        self.assertIsNone(rule_on([new, new], date(2022, 1, 1)))


class VatTests(unittest.TestCase):
    def test_stated_treatment_decides_the_expected_rate(self) -> None:
        cases = [("standard", "50", False), ("standard", "0", True), ("zero-rated export", "0", False),
                 ("exempt", "0", False), ("exempt", "50", True), ("reverse_charge", "50", False), ("", "50", False), ("", "80", True)]
        for treatment, vat, flagged in cases:
            with self.subTest(treatment=treatment, vat=vat):
                treatment = "zero_rated_export" if "export" in treatment else treatment
                result = audit(vat_books=[line(vat_treatment=treatment, vat_amount=vat, side="output")])
                self.assertEqual("uae_vat_rate_anomaly" in kinds(result), flagged)

    def test_credit_note_uses_the_same_rate(self) -> None:
        self.assertEqual(kinds(audit(vat_books=[line(side="output", net_amount="-1000", vat_amount="-50")])), [])

    def test_missing_figures_are_reported_and_not_treated_as_zero(self) -> None:
        result = audit(vat_books=[line(vat_amount=""), line(vat_treatment="", vat_amount="0", side="output")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_vat_rate_not_checked: 1", limits(result))
        self.assertIn("uae_vat_treatment_unknown: 1", limits(result))

    def test_return_box_that_is_absent_is_unknown(self) -> None:
        ret = {"file": "r.csv", "row": 2, "period": "2026-Q3", "output_vat": "0", "currency": "AED"}
        result = audit(vat_books=[line()], vat_return=[ret])
        self.assertNotIn("uae_vat_return_mismatch", kinds(result))
        self.assertIn("uae_vat_return_input_vat_unknown", limits(result))
        result = audit(vat_books=[line()], vat_return=[{**ret, "input_vat": "80"}])
        self.assertEqual([f["excess_amount"] for f in result["findings"]], ["30.00"])

    def test_return_for_a_period_without_books_is_not_compared(self) -> None:
        ret = {"file": "r.csv", "row": 2, "period": "2026-Q4", "output_vat": "900", "input_vat": "10", "currency": "AED"}
        result = audit(vat_books=[line()], vat_return=[ret])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_vat_books_missing", limits(result))

    def test_return_due_date_and_late_filing(self) -> None:
        def run(filed: str) -> dict[str, Any]:
            return audit(vat_return=[{"file": "r.csv", "row": 2, "period": "2026-Q3", "period_end": "2026-09-30", "filed_date": filed, "currency": "AED"}])
        self.assertEqual(run("2026-10-28")["obligations"][0]["due_date"], "2026-10-28")
        self.assertEqual(kinds(run("2026-10-28")), [])
        self.assertEqual(kinds(run("2026-10-29")), ["uae_vat_return_filed_late"])

    def test_fleet_vehicle_vat_depends_on_use(self) -> None:
        cases = [({"vehicle_use": "rental_to_customer", "personal_use_available": "yes"}, False), ({"vehicle_use": "licensed taxi"}, False),
                 ({"personal_use_available": "yes"}, True), ({"personal_use_available": "no"}, False)]
        for fields, blocked in cases:
            with self.subTest(fields=fields):
                self.assertEqual("uae_blocked_input_vat" in kinds(audit(vat_books=[line(expense_category="motor vehicle", **fields)])), blocked)
        unknown = audit(vat_books=[line(expense_category="motor vehicle")])
        self.assertEqual(kinds(unknown), [])
        self.assertIn("uae_vehicle_input_vat_unknown", limits(unknown))

    def test_supplier_trn_and_entertainment(self) -> None:
        self.assertEqual(kinds(audit(vat_books=[line(trn="")])), ["uae_input_vat_without_supplier_trn"])
        self.assertEqual(kinds(audit(vat_books=[line(trn="", vat_treatment="reverse_charge")])), [])
        self.assertEqual(kinds(audit(vat_books=[line(expense_category="client entertainment")])), ["uae_blocked_input_vat"])

    def test_invoice_issue_limit_is_fourteen_days(self) -> None:
        for issued, expected in (("2026-08-15", []), ("2026-08-16", ["uae_tax_invoice_issued_late"])):
            self.assertEqual(kinds(audit(vat_books=[line(side="output", supply_date="2026-08-01", invoice_date=issued)])), expected)


class RegistrationTests(unittest.TestCase):
    def test_limit_must_be_exceeded_and_names_the_month(self) -> None:
        at_limit = audit(revenue=months("31250"))
        self.assertEqual(kinds(at_limit), ["uae_vat_voluntary_registration_available"])
        over = months("31250")
        over[-1]["amount"] = "31250.01"
        result = audit(revenue=over)
        self.assertEqual(kinds(result), ["uae_vat_registration_required"])
        self.assertIn("2026-06", result["findings"][0]["calculation"])

    def test_old_months_leave_the_window(self) -> None:
        # All 14 months add up to 375,200. No 12-month window passes 374,400.
        rows = months("400", 14)
        rows[0]["amount"] = "370000"
        self.assertEqual(kinds(audit(revenue=rows)), [])

    def test_zero_rated_counts_and_exempt_does_not(self) -> None:
        self.assertEqual(kinds(audit(revenue=months("40000", vat_treatment="zero_rated"))), ["uae_vat_registration_required"])
        self.assertEqual(kinds(audit(revenue=months("40000", vat_treatment="exempt"))), [])

    def test_unlabelled_revenue_is_unclear_not_a_breach(self) -> None:
        result = audit(revenue=months("40000", vat_treatment=""))
        self.assertEqual([(f["kind"], f["status"]) for f in result["findings"]], [("uae_vat_registration_unclear", "insufficient_evidence")])

    def test_short_history_does_not_prove_the_business_is_under(self) -> None:
        self.assertIn("uae_vat_registration_history_short", limits(audit(revenue=months("1000", 3))))

    def test_registered_entity_is_left_alone(self) -> None:
        self.assertEqual(kinds(audit(revenue=months("90000", own_trn=TRN))), [])


class CorporateTaxTests(unittest.TestCase):
    def run_ct(self, **fields: str) -> dict[str, Any]:
        return audit(tax_summary=[{"file": "ct.csv", "row": 2, "entity": "Shop", "regime": "mainland", "taxable_income": "575000",
                                   "ct_provision": "18000", "period_end": "2025-12-31", "currency": "AED", **fields}])

    def test_rate_applies_above_the_nil_band(self) -> None:
        self.assertEqual(kinds(self.run_ct()), [])
        self.assertEqual(kinds(self.run_ct(taxable_income="375000", ct_provision="0")), [])
        self.assertEqual(self.run_ct(ct_provision="0")["findings"][0]["excess_amount"], "18000.00")
        self.assertEqual(kinds(self.run_ct(taxable_income="100000", ct_provision="9000")), ["uae_corporate_tax_provision_gap"])

    def test_losses_offset_at_most_three_quarters_of_income(self) -> None:
        # 2,000,000 less 1,500,000 allowed loss leaves 500,000; 9% of 125,000 is 11,250.
        self.assertEqual(kinds(self.run_ct(taxable_income="2000000", losses_brought_forward="1900000", ct_provision="11250")), [])

    def test_missing_provision_or_income_is_unknown(self) -> None:
        result = self.run_ct(ct_provision="")
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_corporate_tax_provision_unknown", limits(result))
        self.assertIn("uae_corporate_tax_income_unknown", limits(self.run_ct(taxable_income="")))

    def test_small_business_relief_conditions(self) -> None:
        good = {"small_business_relief": "yes", "ct_provision": "0", "revenue": "3000000", "highest_prior_period_revenue": "2900000"}
        self.assertEqual(kinds(self.run_ct(**good)), [])
        for change in ({"revenue": "3000000.01"}, {"highest_prior_period_revenue": "3500000"}, {"regime": "qfzp"}, {"period_end": "2030-12-31"}):
            with self.subTest(change=change):
                self.assertIn("uae_small_business_relief_ineligible", kinds(self.run_ct(**{**good, **change})))
        self.assertIn("uae_small_business_relief_unproven", limits(self.run_ct(**{**good, "highest_prior_period_revenue": ""})))

    def test_return_due_nine_months_after_period_end(self) -> None:
        self.assertEqual(self.run_ct()["obligations"][0]["due_date"], "2026-09-30")
        self.assertEqual(self.run_ct(period_end="2025-05-31")["obligations"][0]["due_date"], "2026-02-28")


class WagesTests(unittest.TestCase):
    def run_wps(self, due: dict[str, Any], paid: dict[str, Any], period: str = "2026-07", sent: str = "2026-08-01") -> dict[str, Any]:
        return audit(
            payroll_register=[{"file": "p.csv", "row": 2, "period": period, "employee_id": k, "net_pay": v, "currency": "AED"} for k, v in due.items()],
            wps_transfers=[{"file": "w.csv", "row": 2, "period": period, "employee_id": k, "paid_amount": v, "transfer_date": sent, "currency": "AED"} for k, v in paid.items()])

    def test_matching_total_does_not_hide_two_wrong_payments(self) -> None:
        result = self.run_wps({"E1": "5000", "E2": "5000"}, {"E1": "6000", "E2": "4000"})
        self.assertEqual([(f["kind"], f["employee_id"]) for f in result["findings"]],
                         [("uae_wps_employee_mismatch", "E1"), ("uae_wps_employee_mismatch", "E2")])

    def test_difference_is_counted_once(self) -> None:
        result = self.run_wps({"E1": "10000"}, {"E1": "8500"})
        self.assertEqual([f.get("excess_amount") for f in result["findings"]], ["1500.00", None])
        self.assertIn("meets the 85%", result["findings"][0]["calculation"])
        self.assertIn("is below the 85%", self.run_wps({"E1": "10000"}, {"E1": "8499"})["findings"][0]["calculation"])

    def test_late_transfer_from_june_2026_only(self) -> None:
        self.assertEqual(kinds(self.run_wps({"E1": "100"}, {"E1": "100"})), [])
        late = self.run_wps({"E1": "100"}, {"E1": "100"}, sent="2026-08-02")
        self.assertEqual(kinds(late), ["uae_wps_late_transfer"])
        self.assertIn("could not open it", late["findings"][0]["calculation"])
        december = self.run_wps({"E1": "100"}, {"E1": "100"}, period="2026-12", sent="2027-01-01")
        self.assertEqual(kinds(december), [])
        earlier = self.run_wps({"E1": "100"}, {"E1": "100"}, period="2026-05", sent="2026-06-20")
        self.assertEqual(kinds(earlier), [])
        self.assertIn("uae_wps_timing_not_checked", limits(earlier))

    def test_transfer_to_someone_not_on_payroll_is_reported(self) -> None:
        self.assertIn("uae_wps_employee_mismatch", kinds(self.run_wps({"E1": "100"}, {"E1": "100", "GHOST": "900"})))


class BoundaryTests(unittest.TestCase):
    def test_other_currency_is_refused(self) -> None:
        with self.assertRaises(FinDataError):
            audit(vat_books=[line(currency="USD")])

    def test_titles_are_plain_and_exact_amounts_stay_exact(self) -> None:
        result = audit(revenue=months("40000"), vat_books=[line(trn="", expense_category="entertainment")])
        for finding in result["findings"]:
            self.assertNotIn(finding["kind"], _build_title(finding, finding["id"]))
        self.assertEqual(Decimal(load_uae_rules()["vat"]["registration"][0]["mandatory_aed"]), Decimal("375000"))

    def test_command_reads_revenue_and_reports_open_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "rev.json"
            source.write_text(json.dumps(months("40000")), encoding="utf-8")
            done = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_checks.py"), "uae-audit", "--revenue", str(source)],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
        self.assertEqual(kinds(result), ["uae_vat_registration_required"])
        self.assertTrue(result["not_covered"])
        self.assertTrue(result["upcoming_rules"])


if __name__ == "__main__":
    unittest.main()
