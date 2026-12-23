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

from checks.statutory_common import EntityIndex, add_months, parse_day, parse_month, period_label, rule_on, trade_side  # noqa: E402
from checks.uae_statutory import check_uae_statutory_audit as audit  # noqa: E402
from checks.uae_statutory import load_uae_rules  # noqa: E402
from finmath import FinDataError  # noqa: E402
from triage import _build_title  # noqa: E402

TRN = "100123456789012"


def kinds(result: dict[str, Any]) -> list[str]:
    return [finding["kind"] for finding in result["findings"]]


def limits(result: dict[str, Any]) -> str:
    return " ".join(item["detail"] for item in result["coverage_limitations"])


def line(**fields: Any) -> dict[str, Any]:
    return {"file": "vat.csv", "row": 2, "invoice_id": "V1", "period": "2026-Q3", "side": "input", "trn": TRN,
            "net_amount": "1000", "vat_amount": "50", "vat_treatment": "standard", "currency": "AED", **fields}


def months(amount: str, count: int = 12, **fields: str) -> list[dict[str, Any]]:
    return [{"file": "rev.csv", "row": i + 2, "entity": "Shop", "amount": amount, "currency": "AED",
             "period": f"{2025 + (i + 6) // 12}-{(i + 6) % 12 + 1:02d}", "vat_treatment": "standard", **fields} for i in range(count)]


def tax_case(**fields: str) -> dict[str, Any]:
    return audit(tax_summary=[{"file": "ct.csv", "row": 2, "entity": "Shop", "regime": "mainland", "taxable_income": "575000",
                               "ct_provision": "18000", "period_end": "2025-12-31", "currency": "AED", **fields}])


class RulesFileTests(unittest.TestCase):
    def test_every_dated_rule_names_its_source_and_evidence(self) -> None:
        rules = load_uae_rules()
        rows = [row for group in ("vat", "corporate_tax", "penalties", "payroll") for entries in rules[group].values() for row in entries]
        rows += rules["upcoming"]
        self.assertGreater(len(rows), 15)
        for row in rows:
            date.fromisoformat(row["effective_from"])
            for url in (row["source_url"], *row.get("source_urls", [])):
                self.assertTrue(url.split("/")[2].endswith(".gov.ae"), row)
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
        return tax_case(**fields)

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


def run_check(tmp: str, command: list[str], files: dict[str, str]) -> dict[str, Any]:
    """Run the real command on CSV text, so row numbers and flags are the ones a user gets."""
    arguments = []
    for flag, text in files.items():
        source = Path(tmp) / f"{flag}.csv"
        source.write_text(text, encoding="utf-8")
        arguments += [f"--{flag}", str(source)]
    done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "verify_checks.py"), "uae-audit", *arguments, *command],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def amounts(result: dict[str, Any], kind: str = "") -> list[str]:
    return [f["excess_amount"] for f in result["findings"] if f.get("excess_amount") and f["kind"].startswith(kind)]


def vat_return(**fields: str) -> dict[str, Any]:
    return {"file": "r.csv", "row": 2, "period": "2026-Q3", "output_vat": "0", "input_vat": "50", "currency": "AED", **fields}


def pay(person: str, amount: str, row: int = 2, period: str = "2026-07", **fields: str) -> dict[str, Any]:
    return {"_source_file": "pay.csv", "_source_row": row, "period": period, "employee_id": person, "net_pay": amount, "currency": "AED", **fields}


def sent(person: str, amount: str, row: int = 2, period: str = "2026-07", **fields: str) -> dict[str, Any]:
    return {"_source_file": "wps.csv", "_source_row": row, "period": period, "employee_id": person, "paid_amount": amount,
            "transfer_date": "2026-08-01", "currency": "AED", **fields}


class SharedHelperTests(unittest.TestCase):
    def test_dates_follow_the_named_format_and_reject_absurd_years(self) -> None:
        self.assertEqual(parse_day("30/09/2026"), date(2026, 9, 30))
        self.assertEqual(parse_day("2026-09-30 00:00:00"), date(2026, 9, 30))
        self.assertEqual(parse_day("03/04/2026", "%m/%d/%Y"), date(2026, 3, 4))
        self.assertIsNone(parse_day("30/09/2026", "%m/%d/%Y"))
        for value in ("9999-12-31", "0001-01-01", "soon", "", None):
            self.assertIsNone(parse_day(value))

    def test_month_and_period_labels(self) -> None:
        for text in ("2026-07", "2026-7", "07/2026", "Jul-2026", "July 2026", "Jul-26", "2026-07-15", "15/07/2026", "202607"):
            with self.subTest(text=text):
                self.assertEqual(parse_month(text), (2026, 7))
        for text in ("0000-05", "9999-12", "2026-13", "2026-Q3", "Julius 2026", ""):
            self.assertIsNone(parse_month(text))
        self.assertEqual(period_label("q3 2026"), period_label("2026-Q3"))

    def test_add_months_keeps_a_month_end(self) -> None:
        self.assertEqual(add_months(date(2025, 5, 31), 9), date(2026, 2, 28))
        self.assertEqual(add_months(date(2024, 2, 29), 12), date(2025, 2, 28))
        self.assertEqual(add_months(date(2025, 1, 15), 1), date(2025, 2, 15))

    def test_side_words(self) -> None:
        self.assertEqual([trade_side(word) for word in ("Sale", "sales invoice", "Purchase", "AP", "", "transfer")],
                         ["output", "output", "input", "input", None, None])

    def test_company_names_link_to_ids_but_suffixes_stay_apart(self) -> None:
        index = EntityIndex([{"entity_id": "S1", "entity": "Shop LLC"}, {"entity": "SHOP  L.L.C."}, {"entity": "Shop FZE"}, {}])
        self.assertEqual(index.key({"entity": "shop llc"}), "id:s1")
        self.assertNotEqual(index.key({"entity": "Shop FZE"}), "id:s1")
        self.assertIsNone(index.key({}))


class ReviewedVatTests(unittest.TestCase):
    def test_two_companies_are_never_added_together(self) -> None:
        books = [line(entity_id="A", side="output"), line(entity_id="B", side="output", net_amount="2000", vat_amount="100")]
        returns = [vat_return(entity_id="A", output_vat="50", input_vat="0"), vat_return(entity_id="B", output_vat="100", input_vat="0", period_end="2026-09-30")]
        result = audit(vat_books=books, vat_return=returns)
        self.assertEqual(kinds(result), [])
        self.assertEqual(result["obligations"][0]["entity"], "B")
        returns[1]["output_vat"] = "130"
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in audit(vat_books=books, vat_return=returns)["findings"]], [("B", "30.00")])
        del books[0]["entity_id"]
        blocked = audit(vat_books=books, vat_return=returns)
        self.assertEqual(kinds(blocked), [])
        self.assertIn("uae_vat_return_company_unknown: 1", limits(blocked))

    def test_two_registrations_and_a_single_named_company(self) -> None:
        books = [line(vat_registration_id="R1"), line(vat_registration_id="R2")]
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[vat_return(vat_registration_id="R1"), vat_return(vat_registration_id="R2")])), [])
        self.assertEqual(kinds(audit(vat_books=[line(entity_id="A")], vat_return=[vat_return()])), [])

    def test_day_first_dates_and_the_date_format_flag_work_from_the_command(self) -> None:
        text = "period,output_vat,input_vat,period_end,filed_date,currency\n2026-Q3,1,1,{end},{filed},AED\n"
        with tempfile.TemporaryDirectory() as tmp:
            for end, filed, flags in (("30/09/2026", "15/12/2026", []), ("30/09/2026", "15/12/2026", ["--date-format", "%d/%m/%Y"]),
                                      ("2026-09-30 00:00:00", "2026-12-15 00:00:00", []), ("09/30/2026", "12/15/2026", ["--date-format", "%m/%d/%Y"])):
                with self.subTest(end=end, flags=flags):
                    result = run_check(tmp, flags, {"vat-return": text.format(end=end, filed=filed)})
                    self.assertEqual(kinds(result), ["uae_vat_return_filed_late"])
                    self.assertEqual(result["obligations"][0]["due_date"], "2026-10-28")

    def test_unreadable_date_is_named_with_its_row(self) -> None:
        result = audit(vat_return=[vat_return(period_end="2026-09-30", filed_date="mid December")])
        self.assertIn("uae_date_unreadable: 1 filed_date", limits(result))
        self.assertIn("'mid December'; r.csv row 2", limits(result))
        self.assertIn("uae_vat_filing_date_unknown", limits(result))

    def test_day_first_supply_dates_find_a_late_invoice(self) -> None:
        self.assertEqual(kinds(audit(vat_books=[line(side="output", supply_date="01/07/2026", invoice_date="30/09/2026")])), ["uae_tax_invoice_issued_late"])

    def test_sale_label_is_a_sale(self) -> None:
        self.assertEqual(kinds(audit(vat_books=[line(side="Sale", trn="")], vat_return=[vat_return(output_vat="50", input_vat="0")])), [])

    def test_unknown_or_blank_side_is_reported_and_left_out(self) -> None:
        for side in ("", "transfer"):
            with self.subTest(side=side):
                result = audit(vat_books=[line(side=side, trn="", expense_category="entertainment")], vat_return=[vat_return()])
                self.assertEqual(kinds(result), [])
                self.assertIn("uae_vat_side_unknown: 1", limits(result))
                self.assertIn("uae_vat_return_not_concluded", limits(result))
        # 50.00 of unlabelled VAT cannot explain a 950.00 difference.
        self.assertEqual(amounts(audit(vat_books=[line(side="")], vat_return=[vat_return(input_vat="950")])), ["900.00"])

    def test_plural_categories_and_personal_use(self) -> None:
        rows = [line(expense_category="Motor Vehicles", personal_use_available="yes"), line(expense_category="Cars", personal_use_available="yes"),
                line(expense_category="Hospitality"), line(expense_category="Staff transport", personal_use_available="yes")]
        self.assertEqual(kinds(audit(vat_books=rows)), ["uae_blocked_input_vat"] * 4)
        other = audit(vat_books=[line(expense_category="Yacht days")])
        self.assertEqual(kinds(other), [])
        self.assertIn("uae_expense_category_not_tested: 1", limits(other))
        self.assertIn("'Yacht days'", limits(other))

    def test_rate_amount_is_the_difference_from_the_one_expected_rate(self) -> None:
        cases = [("1000000", "0", "standard", ["50000.00"]), ("100000", "8000", "standard", ["3000.00"]), ("-1000", "-80", "standard", ["30.00"]),
                 ("1000", "80", "", [])]
        for net, vat, treatment, expected in cases:
            with self.subTest(net=net, vat=vat):
                result = audit(vat_books=[line(side="output", net_amount=net, vat_amount=vat, vat_treatment=treatment)])
                self.assertEqual(kinds(result), ["uae_vat_rate_anomaly"])
                self.assertEqual(amounts(result), expected)

    def test_a_one_fils_rounding_is_not_a_rate_problem(self) -> None:
        self.assertEqual(kinds(audit(vat_books=[line(net_amount="0.90", vat_amount="0.05")])), [])

    def test_one_vat_amount_is_counted_once(self) -> None:
        books = [line(trn="", expense_category="entertainment", vat_treatment="zero_rated", net_amount="100000", vat_amount="5000")]
        # A return that leaves out exactly the questioned 5,000 is no longer a mismatch, so an ordinary bill keeps the return wrong here.
        result = audit(vat_books=[*books, line(row=3, invoice_id="V2")], vat_return=[vat_return(input_vat="0")])
        self.assertEqual(len(result["findings"]), 4)
        self.assertEqual(sorted(amounts(result)), ["50.00", "5000.00"])
        self.assertEqual(amounts(audit(vat_books=books, vat_return=[vat_return(input_vat="7000")])), ["5000.00", "2000.00"])

    def test_credit_note_uses_its_own_event_date(self) -> None:
        note = {"side": "output", "net_amount": "-1000", "vat_amount": "-50", "supply_date": "2026-07-01", "invoice_date": "2026-09-15"}
        result = audit(vat_books=[line(**note)])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_credit_note_timing_not_checked: 1", limits(result))
        self.assertEqual(kinds(audit(vat_books=[line(**note, credit_event_date="2026-09-01")])), [])
        self.assertEqual(kinds(audit(vat_books=[line(**note, credit_event_date="2026-08-31")])), ["uae_credit_note_issued_late"])

    def test_placeholder_dates_do_not_stop_the_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_check(tmp, [], {
                "vat-return": "period,output_vat,input_vat,period_end,currency\n2026-Q3,1,1,9999-12-31,AED\n",
                "payroll-register": "period,employee_id,net_pay,currency\n0000-05,E1,100,AED\n9999-12,E1,100,AED\n",
                "wps-transfers": "period,employee_id,paid_amount,transfer_date,currency\n0000-05,E1,100,2026-08-01,AED\n9999-12,E1,100,2026-08-01,AED\n"})
        self.assertIn("'9999-12-31'; vat-return.csv row 2", limits(result))
        self.assertIn("0000-05 is not a wage month", limits(result))
        self.assertIn("9999-12 is not a wage month", limits(result))

    def test_zero_tolerance_is_exact(self) -> None:
        books = [line(net_amount="100000", vat_amount="5000")]
        with tempfile.TemporaryDirectory() as tmp:
            result = run_check(tmp, ["--tolerance", "0"], {
                "vat-books": f"invoice_id,period,side,trn,net_amount,vat_amount,vat_treatment,currency\nV1,2026-Q3,input,{TRN},100000,5000.00,standard,AED\n",
                "vat-return": "period,output_vat,input_vat,currency\n2026-Q3,0,5000.90,AED\n"})
        self.assertEqual(amounts(result), ["0.90"])
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[vat_return(input_vat="5000.90")])), [])

    def test_unreadable_amount_is_unknown_and_other_currency_is_refused(self) -> None:
        self.assertIn("uae_amount_unreadable: 1 vat_amount", limits(audit(vat_books=[line(vat_amount="N/A")])))
        with self.assertRaises(FinDataError):
            audit(vat_books=[line(vat_amount="USD 50")])

    def test_vat_before_2018_is_outside_the_rules(self) -> None:
        result = audit(vat_books=[line(side="output", vat_amount="0", supply_date="2017-12-31")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_rule_date_outside_range", limits(result))

    def test_two_versions_of_a_return_are_not_guessed_between(self) -> None:
        result = audit(vat_books=[line()], vat_return=[vat_return(input_vat="80"), vat_return()])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_vat_return_repeated", limits(result))


class ReviewedCorporateTaxTests(unittest.TestCase):
    def run_ct(self, **fields: str) -> dict[str, Any]:
        return tax_case(**fields)

    def test_periods_that_started_before_june_2023_are_outside_the_tax(self) -> None:
        for dates in ({"period_start": "2023-01-01", "period_end": "2023-12-31"}, {"period_end": "2023-12-31"}, {"period_end": "2022-12-31"},
                      {"period_start": "2022-07-01", "period_end": "2023-06-30"}, {"period_end": "2024-05-30"}):
            with self.subTest(dates=dates):
                result = self.run_ct(ct_provision="0", **dates)
                self.assertEqual((kinds(result), result["obligations"]), ([], []))
                self.assertIn("uae_corporate_tax_period_not_covered", limits(result))
        for dates in ({"period_end": "2024-05-31"}, {"period_start": "2023-07-01", "period_end": "2024-06-30"}):
            self.assertEqual(amounts(self.run_ct(ct_provision="0", **dates)), ["18000.00"])
        self.assertIn("so 2025-01-01 was assumed, 12 months before", limits(self.run_ct()))

    def test_day_first_and_missing_period_end(self) -> None:
        self.assertEqual(self.run_ct(period_end="31/12/2025")["obligations"][0]["due_date"], "2026-09-30")
        unknown = self.run_ct(period_end="", ct_provision="0")
        self.assertIn("uae_corporate_tax_period_unknown", limits(unknown))
        self.assertIn("This assumes the tax period started on or after", unknown["findings"][0]["calculation"])

    def test_free_zone_wording_blocks_or_questions_the_relief(self) -> None:
        relief = {"small_business_relief": "yes", "revenue": "1000000", "highest_prior_period_revenue": "900000", "ct_provision": "0"}
        for regime in ("Qualifying Free Zone Person", "QFZP (DMCC)", "qualifying_free_zone"):
            self.assertEqual(kinds(self.run_ct(regime=regime, **relief)), ["uae_small_business_relief_ineligible"])
        for regime in ("free zone", "", "Non-Qualifying Free Zone"):
            result = self.run_ct(regime=regime, **relief)
            self.assertEqual(kinds(result), [])
            self.assertIn("uae_small_business_relief_regime_unclear", limits(result))
        self.assertIn("multinational group", limits(self.run_ct(**relief)))

    def test_provision_beside_a_relief_election_is_questioned(self) -> None:
        result = self.run_ct(small_business_relief="yes", revenue="1000000", highest_prior_period_revenue="900000")
        self.assertEqual(kinds(result), ["uae_small_business_relief_provision_conflict"])
        self.assertEqual(amounts(result), ["18000.00"])
        self.assertNotIn("uae_small", _build_title(result["findings"][0], "F1"))

    def test_negative_losses_are_read_as_losses(self) -> None:
        for losses in ("-1900000", "(1,900,000)"):
            result = self.run_ct(taxable_income="2000000", losses_brought_forward=losses, ct_provision="11250")
            self.assertEqual(kinds(result), [])
            self.assertIn("uae_corporate_tax_losses_sign", limits(result))


class ReviewedWagesTests(unittest.TestCase):
    def test_two_companies_with_the_same_staff_number(self) -> None:
        result = audit(payroll_register=[pay("1", "5000", entity_id="A"), pay("1", "5000", 3, entity_id="B")],
                       wps_transfers=[sent("1", "9000", entity_id="A"), sent("1", "1000", 3, entity_id="B")])
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in result["findings"] if f["kind"] == "uae_wps_salary_mismatch"], [("A", "4000.00"), ("B", "4000.00")])

    def test_different_id_schemes_give_one_limitation(self) -> None:
        payroll = [pay(f"E{i}", "100", i + 1) for i in range(1, 5)]
        transfers = [sent(f"784{i}", "100", i + 1) for i in range(1, 5)]
        result = audit(payroll_register=payroll, wps_transfers=transfers)
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_wps_employee_ids_do_not_match", limits(result))
        linked = [{**row, "labour_card_no": f"784{i}"} for i, row in enumerate(payroll, start=1)]
        transfers[0]["paid_amount"] = "40"
        result = audit(payroll_register=linked, wps_transfers=transfers)
        self.assertEqual([f["employee_id"] for f in result["findings"] if f["kind"] == "uae_wps_employee_mismatch"], ["E1"])

    def test_case_and_leading_zeros_do_not_matter(self) -> None:
        self.assertEqual(kinds(audit(payroll_register=[pay("001", "5000"), pay("e2", "6000", 3)], wps_transfers=[sent("1", "5000"), sent("E2", "6000", 3)])), [])

    def test_a_blank_id_does_not_switch_off_the_check(self) -> None:
        result = audit(payroll_register=[pay("E1", "5000"), pay("E2", "5000", 3), pay("", "1000", 4)],
                       wps_transfers=[sent("E1", "9000"), sent("E2", "1000", 3), sent("", "1000", 4)])
        self.assertEqual([(f["employee_id"], f.get("excess_amount")) for f in result["findings"]], [("E1", None), ("E2", "4000.00")])
        self.assertIn("uae_wps_employee_id_missing: 2", limits(result))
        only_payroll = audit(payroll_register=[pay("E1", "5000"), pay("E2", "5000", 3)], wps_transfers=[sent("", "9000"), sent("", "1000", 3)])
        self.assertIn("uae_wps_employee_id_missing: 2", limits(only_payroll))

    def test_large_swap_is_not_hidden_by_a_small_total(self) -> None:
        result = audit(payroll_register=[pay("E1", "50000"), pay("E2", "50000", 3)], wps_transfers=[sent("E1", "99995"), sent("E2", "0", 3)])
        self.assertEqual(amounts(result), ["50000.00"])
        self.assertIn("is 50.00% of wages, which is below the 85%", result["findings"][0]["calculation"])

    def test_employee_finding_cites_that_employee(self) -> None:
        result = audit(payroll_register=[pay(f"E{i}", "100", i + 1) for i in range(1, 5)],
                       wps_transfers=[*(sent(f"E{i}", "100", i + 1) for i in range(1, 5)), sent("GHOST", "900", 6)])
        ghost = next(f for f in result["findings"] if f.get("employee_id") == "GHOST")
        self.assertEqual([(c["file"], c["row"]) for c in ghost["citations"]], [("wps.csv", 6)])
        self.assertEqual((result["findings"][0]["citations"][0]["file"], result["findings"][0]["citations"][0]["row"]), ("wps.csv", 6))
        self.assertIn("is 100.00% of wages", result["findings"][0]["calculation"])

    def test_month_spelling_and_a_month_in_one_file_only(self) -> None:
        self.assertEqual(kinds(audit(payroll_register=[pay("E1", "5000", period="Jul-2026")], wps_transfers=[sent("E1", "5000")])), [])
        result = audit(payroll_register=[pay("E1", "5000"), pay("E1", "5000", 3, period="2026-08")], wps_transfers=[sent("E1", "5000")])
        self.assertEqual(kinds(result), [])
        self.assertIn("no WPS transfer rows were loaded for 2026-08", limits(result))

    def test_wage_test_counts_only_on_time_pay(self) -> None:
        late = audit(payroll_register=[pay("E1", "10000")], wps_transfers=[sent("E1", "9000", transfer_date="2026-09-20")])
        text = late["findings"][0]["calculation"]
        self.assertIn("is 0.00% of wages, which is below the 85%", text)
        self.assertIn("could not open it", text)
        undated = audit(payroll_register=[pay("E1", "10000")], wps_transfers=[sent("E1", "9000", transfer_date="")])
        self.assertIn("was not tested, because some transfers have no usable date", undated["findings"][0]["calculation"])


class ReviewedRegistrationTests(unittest.TestCase):
    def test_capital_asset_sale_does_not_count(self) -> None:
        result = audit(revenue=[{**months("380000", 1)[0], "category": "capital_asset", "description": "sale of delivery truck"}])
        self.assertEqual(kinds(result), [])
        self.assertIn("uae_vat_registration_capital_assets: 1", limits(result))

    def test_wording_for_zero_rated_sales_and_a_mistyped_trn(self) -> None:
        self.assertIn("Article 15", audit(revenue=months("40000", vat_treatment="zero_rated"))["findings"][0]["calculation"])
        text = audit(revenue=months("40000", own_trn="10012345678901"))["findings"][0]["calculation"]
        self.assertIn("('10012345678901') is not in the expected format", text)
        self.assertNotIn("No TRN is on record", text)

    def test_rows_loaded_twice_do_not_prove_a_breach(self) -> None:
        result = audit(revenue=months("20000") * 2)
        self.assertEqual(kinds(result), ["uae_vat_registration_unclear"])
        self.assertIn("uae_vat_registration_repeated_rows: 12", limits(result))

    def test_a_trn_does_not_silently_clear_the_company(self) -> None:
        for position in (0, -1):
            rows = months("40000")
            rows[position]["own_trn"] = TRN
            self.assertIn("uae_vat_registration_timing_not_checked", limits(audit(revenue=rows)))
        # The limit is passed at the end of April 2026, the tenth month.
        for registered, expected in (("2026-05-30", []), ("2026-05-31", ["uae_vat_registration_possibly_late"])):
            self.assertEqual(kinds(audit(revenue=months("40000", own_trn=TRN, registration_date=registered))), expected)

    def test_one_company_typed_two_ways_is_one_company(self) -> None:
        named = [{**row, "entity": "Shop LLC" if i % 2 else "SHOP LLC"} for i, row in enumerate(months("50000"))]
        numbered = [{**row, **({"entity_id": "S1"} if i % 2 else {})} for i, row in enumerate(months("50000"))]
        for rows in (named, numbered):
            self.assertEqual(kinds(audit(revenue=rows)), ["uae_vat_registration_required"])
        alike = [{**row, "entity": "Shop LLC" if i % 2 else "Shop Ltd"} for i, row in enumerate(months("50000"))]
        self.assertIn("uae_similar_company_names", limits(audit(revenue=alike)))

    def test_expenses_open_voluntary_registration(self) -> None:
        result = audit(revenue=months("5000", taxable_expenses="30000"))
        self.assertEqual(kinds(result), ["uae_vat_voluntary_registration_available"])
        self.assertIn("360000.00 of taxable expenses", result["findings"][0]["calculation"])
        self.assertIn("uae_vat_registration_expenses_not_checked", limits(audit(revenue=months("5000"))))


class ReviewedRulesFileTests(unittest.TestCase):
    def test_wording_and_dates(self) -> None:
        rules = load_uae_rules()
        invoicing = " ".join(row["detail"] for row in rules["upcoming"] if row["topic"] == "Electronic invoicing")
        self.assertIn("below AED 50,000,000 must appoint an accredited provider by 31 March 2027 and implement e-invoicing by 1 July 2027", invoicing)
        self.assertIn("sightseeing", rules["vat"]["local_passenger_transport"][0]["note"])
        self.assertEqual(rules["vat"]["simplified_invoice"][0]["effective_from"], "2025-09-29")
        self.assertEqual(rules["corporate_tax"]["rates"][0]["date_basis"], "tax_period_start")
        self.assertEqual(rules["review_status"], "unvalidated_pending_practitioner_review")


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


class SecondReviewTests(unittest.TestCase):
    """One test for each problem found in the review of the three country packs, with the reviewer's figures."""

    def test_positive_credit_notes_reduce_sales(self) -> None:
        sale = line(side="sale", net_amount="10000", vat_amount="500")
        for label in ({"side": "sales credit note"}, {"side": "sale", "record_type": "credit_note"}):
            with self.subTest(label=label):
                books = [sale, line(row=3, invoice_id="CN1", net_amount="2000", vat_amount="100", **label)]
                result = audit(vat_books=books, vat_return=[vat_return(output_vat="400", input_vat="0")])
                self.assertNotIn("uae_vat_return_mismatch", kinds(result))
                self.assertIn("credit_note_sign", limits(result))
        note = {**months("30000", 1)[0], "row": 20, "period": "2026-06", "record_type": "credit_note"}
        result = audit(revenue=[*months("33000"), note])
        self.assertNotIn("uae_vat_registration_required", kinds(result))
        self.assertIn("uae_vat_registration_required", kinds(audit(revenue=months("33000"))))

    def test_blocked_vat_left_out_of_the_return_is_not_a_mismatch(self) -> None:
        books = [line(expense_category="entertainment", net_amount="100000", vat_amount="5000")]
        result = audit(vat_books=books, vat_return=[vat_return(input_vat="0")])
        self.assertEqual((kinds(result), amounts(result)), (["uae_blocked_input_vat"], []))
        self.assertEqual(result["findings"][0]["severity"], "low")
        self.assertIn("uae_vat_return_leaves_out_questioned_vat", limits(result))
        self.assertEqual(kinds(audit(vat_books=[{**books[0], "vat_reclaimed": "0"}], vat_return=[vat_return(input_vat="0")])), [])
        self.assertEqual(amounts(audit(vat_books=books, vat_return=[vat_return(input_vat="5000")])), ["5000.00"])

    def test_registration_is_matched_however_it_is_written(self) -> None:
        books = [line(side="sale", vat_amount="50", own_trn="100-1234-5678-9012")]
        result = audit(vat_books=books, vat_return=[vat_return(output_vat="900", input_vat="0", own_trn="100123456789012")])
        self.assertEqual(amounts(result, "uae_vat_return_mismatch"), ["850.00"])
        other = audit(vat_books=books, vat_return=[vat_return(output_vat="900", input_vat="0", own_trn="100999999999999")])
        self.assertEqual(kinds(other), [])
        self.assertIn("100999999999999", limits(other))
        self.assertNotIn("no return was supplied", limits(other))

    def test_provision_kept_as_a_credit_is_not_doubled(self) -> None:
        result = tax_case(ct_provision="-18000")
        self.assertEqual((kinds(result), amounts(result)), ([], []))
        self.assertIn("uae_corporate_tax_provision_sign", limits(result))
        unclear = tax_case(ct_provision="-5000")
        self.assertEqual((kinds(unclear), amounts(unclear)), (["uae_corporate_tax_provision_gap"], []))
        self.assertEqual(unclear["findings"][0]["status"], "insufficient_evidence")

    def test_repeated_tax_summary_is_counted_once(self) -> None:
        row = {"file": "ct.csv", "row": 2, "entity": "Shop", "regime": "mainland", "taxable_income": "575000", "ct_provision": "0", "period_end": "2025-12-31", "currency": "AED"}
        result = audit(tax_summary=[row, {**row, "row": 3}])
        self.assertEqual(amounts(result), ["18000.00"])
        self.assertIn("uae_corporate_tax_repeated", limits(result))
        versions = audit(tax_summary=[row, {**row, "row": 3, "taxable_income": "675000"}])
        self.assertEqual(amounts(versions), [])
        self.assertIn("uae_corporate_tax_repeated", limits(versions))

    def test_payroll_loaded_twice_is_a_question(self) -> None:
        payroll = [pay("E1", "5000"), pay("E2", "6000", 3)]
        result = audit(payroll_register=[*payroll, *(dict(row) for row in payroll)], wps_transfers=[sent("E1", "5000"), sent("E2", "6000", 3)])
        self.assertEqual(amounts(result), [])
        self.assertEqual({f["status"] for f in result["findings"]}, {"insufficient_evidence"})
        self.assertIn("twice", " ".join(f["calculation"] for f in result["findings"]))

    def test_vat_books_loaded_twice_are_a_question(self) -> None:
        result = audit(vat_books=[line(), line()], vat_return=[vat_return()])
        mismatch = [f for f in result["findings"] if f["kind"] == "uae_vat_return_mismatch"]
        self.assertEqual([f["status"] for f in mismatch], ["insufficient_evidence"])
        self.assertEqual(amounts(result), [])

    def test_small_rate_errors_are_reported_in_money(self) -> None:
        for fields, amount in (({"vat_treatment": "standard", "vat_amount": "46000"}, "4000.00"), ({"vat_treatment": "zero_rated", "vat_amount": "4900"}, "4900.00")):
            with self.subTest(fields=fields):
                result = audit(vat_books=[line(side="sale", net_amount="1000000", **fields)])
                self.assertEqual((kinds(result), amounts(result)), (["uae_vat_rate_anomaly"], [amount]))

    def test_huge_numbers_are_unreadable_and_do_not_stop_the_command(self) -> None:
        for income in ("9" * 32, "1E+400", "1E+30"):
            with self.subTest(income=income):
                result = tax_case(taxable_income=income)
                self.assertEqual(amounts(result), [])
                self.assertIn("too_large", limits(result))
        self.assertIn("uae_amount_too_large", limits(audit(vat_books=[line(vat_amount="9" * 29)])))

    def test_employee_ids_with_extra_zeros_match(self) -> None:
        payroll = [pay(f"E{n}", "5000", n + 1) for n in range(1, 5)]
        result = audit(payroll_register=payroll, wps_transfers=[sent(name, "5000", n) for n, name in enumerate(("E1", "E2", "E003", "E004"), 2)])
        self.assertEqual(kinds(result), [])
        renamed = audit(payroll_register=payroll, wps_transfers=[sent(name, "5000", n) for n, name in enumerate(("E1", "E2", "X77", "X78"), 2)])
        self.assertEqual((kinds(renamed), amounts(renamed)), (["uae_wps_employee_mismatch"], []))
        self.assertEqual(renamed["findings"][0]["status"], "insufficient_evidence")
        self.assertIn("IDs to match up", _build_title(renamed["findings"][0], "F1"))


def low_question(test: unittest.TestCase, result: dict[str, Any], source: str) -> dict[str, Any]:
    """Return the only question about a repeated file, after checking that it asks and claims nothing."""
    found: list[dict[str, Any]] = [f for f in result["findings"] if f.get("repeated_file")]
    test.assertEqual([f["repeated_file"] for f in found], [source])
    test.assertEqual((found[0]["severity"], found[0]["status"], found[0].get("excess_amount")), ("low", "insufficient_evidence", None))
    test.assertIn("loaded twice", _build_title(found[0], "F1"))
    return found[0]


def again(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Load the same rows a second time."""
    return [*rows, *(dict(row) for row in rows)]


class ThirdReviewTests(unittest.TestCase):
    """Decimal endings on tax numbers, and files loaded twice together with a real error."""

    def test_a_decimal_ending_is_not_part_of_a_trn(self) -> None:
        for written in (f"{TRN}.0", str(float(TRN))):
            with self.subTest(written=written):
                self.assertEqual(kinds(audit(vat_books=[line(trn=written)])), [])
                self.assertNotIn("uae_vat_registration_required", kinds(audit(revenue=months("40000", own_trn=written))))
        self.assertEqual(kinds(audit(vat_books=[line(trn=f"{TRN}5.0")])), ["uae_invalid_trn"])

    def test_books_loaded_twice_with_a_real_error(self) -> None:
        books = [line(side="sale", vat_amount="50"), line(row=3, invoice_id="V2", side="sale", net_amount="2000", vat_amount="100"), line(row=4, invoice_id="V3")]
        for count in (3, 1):
            with self.subTest(count=count):
                result = audit(vat_books=[*books, *(dict(row) for row in books[:count])], vat_return=[vat_return(output_vat="120")])
                self.assertEqual(amounts(result), ["30.00"])
                text = result["findings"][0]["calculation"]
                self.assertIn("With them the difference would be", text)
                self.assertEqual("loaded twice" in text, count == 3)
                if count == 3:
                    low_question(self, result, "vat.csv")
                else:
                    self.assertIn("80.00", text)
                    question = result["findings"][1]
                    self.assertEqual((question["severity"], question["repeated_lines_in"]), ("low", "vat.csv"))
                    self.assertNotIn("loaded twice", json.dumps(result["findings"]))

    def test_wages_loaded_twice_with_one_person_underpaid(self) -> None:
        payroll, transfers = [pay("E1", "5000"), pay("E2", "6000", 3), pay("E3", "4000", 4)], [sent("E1", "5000"), sent("E2", "5000", 3), sent("E3", "4000", 4)]
        for owed, paid in ((again(payroll), transfers), (payroll, again(transfers)), (again(payroll), again(transfers))):
            with self.subTest(payroll=len(owed), transfers=len(paid)):
                result = audit(payroll_register=owed, wps_transfers=paid)
                self.assertEqual(amounts(result), ["1000.00"])
                self.assertEqual([f["employee_id"] for f in result["findings"] if f["kind"] == "uae_wps_employee_mismatch"], ["E2"])
                self.assertIn("uae_wps_repeated_rows", limits(result))

    def test_two_equal_transfers_can_be_real(self) -> None:
        payroll = [pay("E1", "6000"), pay("E2", "6000", 3)]
        result = audit(payroll_register=payroll, wps_transfers=[sent("E1", "3000"), sent("E1", "3000", 3), sent("E2", "5000", 4)])
        self.assertEqual(amounts(result), ["1000.00"])
        self.assertEqual([f["employee_id"] for f in result["findings"] if f.get("employee_id")], ["E2"])
        self.assertIn("4000.00", result["findings"][0]["calculation"])

    def test_one_question_for_each_repeated_file(self) -> None:
        books = [line(side="sale"), line(row=3, invoice_id="V2"), line(row=4, invoice_id="V3", side="sale", period="2026-Q2"), line(row=5, invoice_id="V4", period="2026-Q2")]
        returns = [vat_return(output_vat="50"), vat_return(output_vat="50", period="2026-Q2")]
        self.assertEqual(kinds(audit(vat_books=books, vat_return=returns)), [])
        result = audit(vat_books=again(books), vat_return=returns)
        self.assertEqual(len(result["findings"]), 1)
        question = low_question(self, result, "vat.csv")
        self.assertEqual((question["repeated_rows"], question["affected"]), (4, ["2026-Q2 return", "2026-Q3 return"]))

    def test_repeated_revenue_asks_about_the_file(self) -> None:
        finding = audit(revenue=again(months("20000")))["findings"][0]
        self.assertEqual((finding["kind"], finding["severity"]), ("uae_vat_registration_unclear", "low"))
        self.assertIn("loaded twice", finding["calculation"])
        self.assertNotIn("treatment", finding["calculation"])
        self.assertIn("Confirm the VAT treatment", audit(revenue=months("40000", vat_treatment=""))["findings"][0]["calculation"])


def paid_twice(test: unittest.TestCase, result: dict[str, Any], payee: str, amount: str) -> dict[str, Any]:
    """Return the only question about a payment made twice, after checking that it names the payee and the amount."""
    found: list[dict[str, Any]] = [f for f in result["findings"] if f.get("paid_twice_to")]
    test.assertEqual([(f["severity"], f["status"], f["paid_twice_to"], f.get("excess_amount")) for f in found], [("medium", "insufficient_evidence", [payee], amount)])
    for text in (found[0]["calculation"], _build_title(found[0], "F1")):
        test.assertIn("paid twice?", text)
        test.assertIn(payee, text)
        test.assertNotIn("loaded twice", text)
    test.assertIn(amount, _build_title(found[0], "F1"))
    return found[0]


class FourthReviewTests(unittest.TestCase):
    """TRNs damaged by a spreadsheet, real double payments, equal part payments and repeated invoice lines."""

    def test_a_trn_in_another_number_format_is_restored(self) -> None:
        for written in ("1.00123456789012E+14", "1.00123456789012e+14", "1,00123456789012E+14", f"{TRN}.00", f"{TRN},00", "100,123,456,789,012", "100,123,456,789,012.00"):
            with self.subTest(written=written):
                result = audit(vat_books=[line(trn=written)], revenue=months("40000", own_trn=written))
                self.assertEqual(kinds(result), [])
                self.assertNotIn("uae_trn_damaged", limits(result))
                self.assertIn("uae_vat_registration_timing_not_checked", limits(result))
                filed = audit(vat_books=[line(side="sale", own_trn=written)], vat_return=[vat_return(output_vat="90", input_vat="0", own_trn=TRN)])
                self.assertEqual(amounts(filed), ["40.00"])
        # Restoring the digits does not excuse a number that is really wrong.
        wrong = audit(vat_books=[line(trn="2.00123456789012E+14")], revenue=months("40000", own_trn="2.00123456789012E+14"))
        self.assertEqual(kinds(wrong), ["uae_invalid_trn", "uae_vat_registration_required"])

    def test_a_trn_with_lost_digits_is_a_limitation(self) -> None:
        for written in ("1.00123E+14", "1,00123E+14", "1E+14", "1.0012345678901E+14"):
            with self.subTest(written=written):
                result = audit(vat_books=[line(trn=written)], revenue=months("40000", own_trn=written))
                self.assertEqual(kinds(result), [])
                self.assertIn("uae_trn_damaged: 1 line(s)", limits(result))
                self.assertIn(f"the TRN of 'Shop' reads '{written}'", limits(result))
                self.assertIn("passed the AED 375,000 registration limit", limits(result))
                self.assertIn("Export the TRN column as text", limits(result))
        late = audit(revenue=months("40000", own_trn="1.00123E+14", registration_date="2026-05-31"))
        self.assertEqual(kinds(late), ["uae_vat_registration_possibly_late"])

    def test_one_salary_paid_twice(self) -> None:
        payroll = [pay(f"E{n}", str(5000 + n), n + 1) for n in range(1, 6)]
        transfers = [sent(f"E{n}", str(5000 + n), n + 1) for n in range(1, 6)]
        result = audit(payroll_register=payroll, wps_transfers=[*transfers, sent("E1", "5001", 7)])
        self.assertEqual(len(result["findings"]), 1)
        self.assertIn("5001.00", paid_twice(self, result, "employee 'E1'", "5001.00")["calculation"])
        # A real shortfall of a colleague stays separate.
        transfers[1] = sent("E2", "4002", 3)
        both = audit(payroll_register=payroll, wps_transfers=[*transfers, sent("E1", "5001", 7)])
        paid_twice(self, both, "employee 'E1'", "5001.00")
        self.assertEqual([(f["employee_id"]) for f in both["findings"] if f.get("employee_id")], ["E2"])
        self.assertEqual(amounts(both), ["1000.00", "5001.00"])
        # If the repeated payment is real, only the part above what was owed is overpaid.
        short = audit(payroll_register=[pay("E1", "6000"), pay("E2", "100", 3)], wps_transfers=[sent("E1", "5000"), sent("E1", "5000", 3), sent("E2", "100", 4)])
        paid_twice(self, short, "employee 'E1'", "4000.00")

    def test_one_payment_number_listed_twice_is_one_payment(self) -> None:
        result = audit(payroll_register=[pay("E1", "5000"), pay("E2", "100", 3)],
                       wps_transfers=[sent("E1", "5000", payment_id="P1"), sent("E1", "5000", 3, payment_id="P1"), sent("E2", "100", 4, payment_id="P2")])
        self.assertEqual([(f["severity"], f.get("excess_amount"), f.get("repeated_lines_in")) for f in result["findings"]], [("low", None, "wps.csv")])
        self.assertIn("Are the repeated rows in wps.csv real?", _build_title(result["findings"][0], "F1"))

    def test_one_month_loaded_twice_is_a_question_about_the_file(self) -> None:
        payroll = [pay("E1", "5000"), pay("E2", "6000", 3), pay("E1", "5000", 4, "2026-06"), pay("E2", "6000", 5, "2026-06")]
        transfers = [sent(row["employee_id"], row["net_pay"], row["_source_row"], row["period"]) for row in payroll]
        result = audit(payroll_register=payroll, wps_transfers=[*transfers, *(dict(row) for row in transfers[:2])])
        self.assertEqual(len([f for f in result["findings"] if f["kind"] == "uae_wps_salary_mismatch"]), 1)
        self.assertEqual(low_question(self, result, "wps.csv")["affected"], ["2026-07 wages"])

    def test_equal_part_payments_with_an_overpaid_colleague(self) -> None:
        payroll = [pay("010", "6000"), pay("003", "4100.50", 3), pay("004", "5000", 4)]
        halves = [sent("010", "3000"), sent("010", "3000", 3)]
        for paid, gap in (("8100.50", "4000.00"), ("1100.50", "3000.00")):
            with self.subTest(paid=paid):
                result = audit(payroll_register=payroll, wps_transfers=[*halves, sent("003", paid, 4), sent("004", "5000", 5)])
                self.assertEqual(amounts(result), [gap])
                self.assertEqual([f["employee_id"] for f in result["findings"] if f.get("employee_id")], ["003"])
                self.assertNotIn("By person", result["findings"][0]["calculation"])
        # The same holds when every transfer in the file is one of two equal halves.
        everyone = audit(payroll_register=payroll[:2], wps_transfers=[*halves, sent("003", "4050", 4), sent("003", "4050", 5)])
        self.assertNotIn("'010'", json.dumps([f["calculation"] for f in everyone["findings"]]))

    def test_part_payments_under_an_unknown_id_are_not_left_out(self) -> None:
        payroll = [pay("E1", "5000"), pay("E2", "4000", 3), pay("E3", "6000", 4)]
        result = audit(payroll_register=payroll, wps_transfers=[sent("E1", "5000"), sent("E2", "3000", 3), sent("X7", "3000", 4), sent("X7", "3000", 5)])
        self.assertIn("approved net payroll 15000.00 vs WPS transfer 14000.00", " ".join(f["calculation"] for f in result["findings"]))

    def test_two_equal_lines_of_one_invoice(self) -> None:
        books = [line(side="sale", invoice_id="A"), line(row=3, side="sale", invoice_id="A"), line(row=4, side="sale", invoice_id="B", net_amount="20000", vat_amount="1000")]
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[vat_return(output_vat="1100", input_vat="0")])), [])
        for filed, amount, other in (("400", "650.00", "700.00"), ("1800", "700.00", "750.00")):
            with self.subTest(filed=filed):
                result = audit(vat_books=books, vat_return=[vat_return(output_vat=filed, input_vat="0")])
                self.assertEqual(amounts(result), [amount])
                self.assertIn(f"the difference would be {other}", result["findings"][0]["calculation"])
                self.assertNotIn("loaded twice", json.dumps(result["findings"]))


def second_load(rows: list[dict[str, Any]], **changes: Any) -> list[dict[str, Any]]:
    """Return the rows as a second export writes them. A change is a value, or a function of the row."""
    return [{**row, "_source_row": 100 + number, **{name: change(row) if callable(change) else change for name, change in changes.items()}} for number, row in enumerate(rows)]


def day_first(row: dict[str, Any]) -> str:
    return "/".join(reversed(row["transfer_date"].split("-")))


class RegistrationEvidenceTests(unittest.TestCase):
    """Whether a company is registered is decided from every file loaded for it."""

    sales = months("60000", entity="Falcon Cabs LLC", entity_id="F1")

    def test_a_number_or_a_return_in_another_file_shows_registration(self) -> None:
        books = line(entity_id="F1", own_trn=TRN)
        files: list[tuple[str, dict[str, Any]]] = [
            ("return with a TRN", {"vat_return": [vat_return(entity_id="F1", own_trn=TRN)]}),
            ("return without a TRN", {"vat_return": [vat_return(entity_id="F1")]}),
            ("return that names no company", {"vat_return": [vat_return()]}),
            ("plain TRN on the return", {"vat_return": [vat_return(entity_id="F1", trn=TRN)]}),
            ("books only", {"vat_books": [books]}),
            ("tax summary only", {"tax_summary": [{"file": "ct.csv", "row": 2, "entity_id": "F1", "trn": TRN, "period_end": "2025-12-31", "currency": "AED"}]}),
        ]
        for name, loaded in files:
            with self.subTest(name=name):
                result = audit(revenue=self.sales, **loaded)
                self.assertEqual([kind for kind in kinds(result) if "registration" in kind], [])
                self.assertIn("uae_vat_registration_timing_not_checked: 'Falcon Cabs LLC' appears to be registered for VAT", limits(result))

    def test_a_registration_date_in_another_file_is_used(self) -> None:
        result = audit(revenue=self.sales, vat_return=[vat_return(entity_id="F1", registration_date="2026-06-01")])
        self.assertEqual(kinds(result), ["uae_vat_registration_possibly_late"])

    def test_a_possible_registration_is_a_question(self) -> None:
        cases: list[tuple[str, list[dict[str, Any]], dict[str, Any]]] = [
            ("does not say whose it is", [{**row, "trn": TRN} for row in self.sales], {}),
            ("a company that may be this one", self.sales, {"vat_return": [vat_return()], "payroll_register": [pay("E1", "5", entity_id="F2")]}),
            ("VAT was charged on sales", self.sales, {"vat_books": [line(side="sale", entity_id="F1")]}),
        ]
        for words, revenue, loaded in cases:
            with self.subTest(words=words):
                found = [f for f in audit(revenue=revenue, **loaded)["findings"] if "registration" in f["kind"]]
                self.assertEqual([(f["kind"], f["severity"], f["status"]) for f in found], [("uae_vat_registration_unclear", "medium", "insufficient_evidence")])
                self.assertIn(words, found[0]["calculation"])
                self.assertNotIn("No TRN is on record", found[0]["calculation"])

    def test_another_company_or_a_supplier_does_not_count(self) -> None:
        cases: list[dict[str, Any]] = [{"vat_return": [vat_return(entity_id="Z9", entity="Zebra Foods", own_trn=TRN)]}, {"vat_books": [line(entity_id="F1")]}]
        for loaded in cases:
            self.assertIn("uae_vat_registration_required", kinds(audit(revenue=self.sales, **loaded)))


class SecondLoadTests(unittest.TestCase):
    """A file loaded again in another format, or with a few changes, is one question."""

    periods = ("2026-06", "2026-07", "2026-08")
    payroll = [pay(f"E{n}", str(4000 + n * 100), n + 1, period) for period in periods for n in range(1, 9)]
    transfers = [sent(row["employee_id"], row["net_pay"], row["_source_row"], row["period"], transfer_date=f"{row['period']}-28") for row in payroll]

    def test_sales_loaded_again_do_not_cross_the_limit(self) -> None:
        sales = months("31000")
        corrected = [{**row, "amount": "32000"} if number == 4 else row for number, row in enumerate(sales)]
        names = {f"2026-{n:02d}": f"{name}-2026" for n, name in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun"), 1)}
        for name, copy in (("one corrected month", corrected), ("number format", second_load(sales, amount="31000.00")), ("month names", second_load(sales, period=lambda row: names.get(row["period"], row["period"]))),
                           ("months as dates", second_load(sales, period=lambda row: f"{row['period']}-01")), ("an unused column", second_load(sales, export_note="x")),
                           ("a treatment spelling", second_load(sales, vat_treatment="Standard-rated"))):
            with self.subTest(name=name):
                result = audit(revenue=[*sales, *copy])
                self.assertEqual([(f["kind"], f["severity"]) for f in result["findings"]], [("uae_vat_registration_unclear", "low")])
                self.assertEqual("(amount 31000 / 32000)" in result["findings"][0]["calculation"], name == "one corrected month")
        self.assertEqual(kinds(audit(revenue=[*sales, {**sales[3], "amount": "31500"}])), ["uae_vat_registration_unclear"])

    def test_clear_sales_still_cross_the_limit(self) -> None:
        sales = months("60000")
        self.assertEqual(kinds(audit(revenue=[*sales, *second_load(sales[:-1]), {**sales[-1], "amount": "61000"}])), ["uae_vat_registration_required"])
        branches = [{**row, "branch": branch} for branch in ("Deira", "Marina") for row in months("20000")]
        self.assertEqual(kinds(audit(revenue=branches)), ["uae_vat_registration_required"])

    def test_transfers_in_another_format(self) -> None:
        for name, copy in (("dates", second_load(self.transfers, transfer_date=day_first)), ("amounts", second_load(self.transfers, paid_amount=lambda row: f"{int(row['paid_amount']):,}.00")),
                           ("extra column", second_load(self.transfers, bank_name="First Bank"))):
            with self.subTest(name=name):
                result = audit(payroll_register=self.payroll, wps_transfers=[*self.transfers, *copy])
                self.assertEqual(len(result["findings"]), 1)
                self.assertEqual(low_question(self, result, "wps.csv")["repeated_rows"], 24)

    def test_a_column_the_check_does_not_use_may_differ(self) -> None:
        first = [{**row, "bank_name": "First Bank"} for row in self.transfers]
        result = audit(payroll_register=self.payroll, wps_transfers=[*first, *second_load(first, bank_name="FIRST BANK PJSC")])
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(low_question(self, result, "wps.csv")["repeated_rows"], 24)
        sales = [{**row, "exported_at": "2026-11-01"} for row in months("31000")]
        self.assertEqual(kinds(audit(revenue=[*sales, *second_load(sales, exported_at="2026-11-02")])), ["uae_vat_registration_unclear"])

    def test_transfers_with_one_corrected_row(self) -> None:
        copy = second_load(self.transfers)
        copy[11]["paid_amount"] = "4450"
        for rows in ([*self.transfers, *copy], [*copy, *self.transfers], [row for pair in zip(copy, self.transfers) for row in pair]):
            result = audit(payroll_register=self.payroll, wps_transfers=rows)
            self.assertEqual(len(result["findings"]), 1)
            question = low_question(self, result, "wps.csv")
            self.assertEqual((question["repeated_rows"], len(question["rows_that_differ"])), (23, 1))
            for text in ("with changes?", "wps.csv row 5", "wps.csv row 111", "4450"):
                self.assertIn(text, question["calculation"])
            self.assertNotIn("employee", question["calculation"])
            self.assertIn("with changes", _build_title(question, "F1"))

    def test_a_real_shortfall_survives_a_changed_second_load(self) -> None:
        transfers = [dict(row) for row in self.transfers]
        transfers[1]["paid_amount"] = "4000"
        copy = second_load(transfers, transfer_date=day_first)
        copy[11]["paid_amount"] = "4450"
        result = audit(payroll_register=self.payroll, wps_transfers=[*transfers, *copy])
        self.assertEqual(amounts(result), ["200.00"])
        self.assertEqual([f["employee_id"] for f in result["findings"] if f.get("employee_id")], ["E2"])

    def test_a_row_in_one_load_only_is_named_and_still_checked(self) -> None:
        extra = sent("X9", "900", 300, "2026-07", transfer_date="2026-07-28")
        result = audit(payroll_register=self.payroll, wps_transfers=[*self.transfers, *second_load(self.transfers), extra])
        self.assertEqual(amounts(result), ["900.00"])
        self.assertIn("wps.csv row 300 (in one load only)", low_question(self, result, "wps.csv")["calculation"])

    def test_books_with_a_corrected_invoice(self) -> None:
        books = [line(row=n, invoice_id=f"V{n}", side="sale", net_amount=str(n * 100), vat_amount=str(n * 5)) for n in range(2, 10)]
        copy = [{**row, "vat_amount": f"{row['vat_amount']}.00", "row": row["row"] + 50} for row in books]
        copy[2].update(net_amount="1000", vat_amount="50")
        for output, expected in (("220", []), ("250", []), ("190", ["30.00"])):
            with self.subTest(output=output):
                result = audit(vat_books=[*books, *copy], vat_return=[vat_return(output_vat=output, input_vat="0")])
                self.assertEqual(amounts(result), expected)
                self.assertIn("(net_amount 400 / 1000; vat_amount 20 / 50)", low_question(self, result, "vat.csv")["calculation"])

    def test_everyone_paid_twice_shows_names_and_amount(self) -> None:
        payroll = [pay("E1", "5001"), pay("E2", "5002", 3)]
        question = low_question(self, audit(payroll_register=payroll, wps_transfers=again([sent("E1", "5001"), sent("E2", "5002", 3)])), "wps.csv")
        self.assertEqual((question["possible_overpayment"], question["possibly_paid_twice_to"]), ("10003.00", ["employee 'E1'", "employee 'E2'"]))
        for text in (question["calculation"], _build_title(question, "F1")):
            for part in ("10003.00", "'E1'", "'E2'"):
                self.assertIn(part, text)

    def test_different_payments_are_not_one_payment(self) -> None:
        payroll = [pay("E1", "6000"), pay("E2", "5000", 3)]
        for fields in ({"transfer_date": "2026-07-29"}, {"payment_id": "P2"}):
            with self.subTest(fields=fields):
                first = sent("E1", "6000", payment_id="P1", transfer_date="2026-07-28")
                result = audit(payroll_register=payroll, wps_transfers=[first, {**first, **{"payment_id": "", **fields}}, sent("E2", "5000", 4)])
                self.assertEqual([f["severity"] for f in result["findings"]], ["high", "high"])
                self.assertEqual(amounts(result), ["6000.00"])

class NumberedLineTests(unittest.TestCase):
    """Lines told apart only by a list number are separate, unless the file was loaded again."""

    NAMES = ("id", "sr_no", "serial_number", "source_invoice_no")

    def test_two_equal_purchases_are_both_counted(self) -> None:
        for name in self.NAMES:
            with self.subTest(name=name):
                books = [line(invoice_id="", side="output", vat_amount="50", **{name: "1"}), line(invoice_id="", side="output", vat_amount="50", row=3, **{name: "2"})]
                self.assertEqual(amounts(audit(vat_books=books, vat_return=[vat_return(output_vat="50", input_vat="0")])), ["50.00"])


if __name__ == "__main__":
    unittest.main()
