"""UK rules: exact limits, dates and missing evidence. All records are invented."""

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

from checks.uk_statutory import check_uk_statutory_audit as audit  # noqa: E402
from checks.uk_statutory import is_valid_uk_vat, load_uk_rules  # noqa: E402
from finmath import FinDataError  # noqa: E402
from triage import _build_title  # noqa: E402

VAT = "GB434031494"
Result = dict[str, Any]


def kinds(result: Result) -> list[str]:
    return [finding["kind"] for finding in result["findings"]]


def limits(result: Result) -> str:
    return " ".join(item["detail"] for item in result["coverage_limitations"])


def amounts(result: Result, kind: str = "") -> list[str]:
    return [f["excess_amount"] for f in result["findings"] if f.get("excess_amount") and f["kind"].startswith(kind)]


def due(result: Result) -> dict[str, str]:
    return {item["obligation"]: item["due_date"] for item in result["obligations"]}


def line(**fields: Any) -> Result:
    return {"_source_file": "vat.csv", "_source_row": 2, "invoice_id": "V1", "period": "2026-Q3", "side": "output", "vat_number": VAT,
            "net_amount": "1000", "vat_amount": "200", "vat_treatment": "standard", "currency": "GBP", **fields}


def bought(**fields: Any) -> Result:
    return line(side="input", expense_category="stationery", **fields)


def ret(**fields: Any) -> Result:
    return {"_source_file": "ret.csv", "_source_row": 2, "period": "2026-Q3", "box1": "200", "box4": "0", "box6": "1000", "box7": "0", "currency": "GBP", **fields}


def months(amount: str, count: int = 12, first: tuple[int, int] = (2025, 11), **fields: Any) -> list[Result]:
    start = first[0] * 12 + first[1] - 1
    return [{"_source_file": "rev.csv", "_source_row": i + 2, "entity": "Shop", "amount": amount, "currency": "GBP",
             "period": f"{(start + i) // 12}-{(start + i) % 12 + 1:02d}", "vat_treatment": "standard", **fields} for i in range(count)]


def tax_case(**fields: Any) -> Result:
    row = {"_source_file": "ct.csv", "_source_row": 2, "entity": "Shop", "taxable_profits": "100000", "ct_provision": "22750", "associated_companies": "0",
           "exempt_distributions": "0", "period_start": "2026-01-01", "period_end": "2026-12-31", "currency": "GBP", **fields}
    return audit(tax_summary=[row])


def pay(**fields: Any) -> Result:
    return {"_source_file": "pay.csv", "_source_row": 2, "period": "2026-05", "pay_date": "2026-05-29", "employee_id": "E1", "pay_frequency": "monthly", "ni_category": "A",
            "director": "no", "gross_pay": "2500", "paye_tax": "290", "employee_nic": "116.16", "employer_nic": "312.45", "currency": "GBP", **fields}


def remit(amount: str, **fields: Any) -> Result:
    return {"_source_file": "hmrc.csv", "_source_row": 2, "period": "2026-05", "remitted_amount": amount, "currency": "GBP", **fields}


def pension(**fields: Any) -> Result:
    return audit(payroll_register=[pay(**{"date_of_birth": "1985-03-01", "employer_pension": "59.40", "employee_pension": "99.00", **fields})])


class RulesFileTests(unittest.TestCase):
    def test_every_dated_rule_names_its_source_and_evidence(self) -> None:
        rules = load_uk_rules()
        found: list[Result] = list(rules["upcoming"])

        def walk(node: Any) -> None:
            if isinstance(node, dict) and "source_url" in node:
                found.append(node)
            elif isinstance(node, (dict, list)):
                for child in node.values() if isinstance(node, dict) else node:
                    walk(child)
        for group in ("vat", "corporation_tax", "company_filing", "payroll"):
            walk(rules[group])
        self.assertGreater(len(found), 25)
        for row in found:
            date.fromisoformat(row["effective_from"])
            self.assertTrue(row["effective_to"] is None or row["effective_from"] <= row["effective_to"], row)
            self.assertIn(row["evidence_basis"], rules["evidence_basis_values"])
            self.assertTrue(row["citation"])
            foreign = row["evidence_basis"] == "read_in_official_non_uk_document"
            self.assertEqual(row["source_url"].split("/")[2], "bmf.gv.at" if foreign else "www.gov.uk")
            for url in row.get("source_urls", []):
                self.assertIn(url.split("/")[2], {"bmf.gv.at", "www.gov.uk", "www.thepensionsregulator.gov.uk"})
        self.assertEqual([row["citation"].split()[0] for row in found if "non_uk" in row["evidence_basis"]], ["Austrian"])
        self.assertEqual(rules["review_status"], "unvalidated_pending_practitioner_review")

    def test_dated_rules_of_one_kind_never_overlap(self) -> None:
        rules = load_uk_rules()
        series = [*rules["vat"]["rates"].values(), rules["vat"]["registration"], *rules["payroll"].values(), *rules["corporation_tax"].values()]
        for rows in series:
            for earlier, later in zip(rows, rows[1:]):
                self.assertLess(earlier["effective_to"], later["effective_from"])


class VatNumberTests(unittest.TestCase):
    def test_check_digits_prefixes_and_ranges(self) -> None:
        for good in (VAT, "434031494", "XI434031494", "GB 434 0314 94", "GB434031494001", "GBGD001", "GBGD499", "GBHA500"):
            self.assertTrue(is_valid_uk_vat(good), good)
        for bad in ("GB123456789", "GB000000000", "GB000000000001", "GBGD500", "GBGD999", "GBHA499", "GBHA001", "GB99999997", "", "GB٩٩٩٩٩٩٩٧٣"):
            self.assertFalse(is_valid_uk_vat(bad), bad)

    def test_a_failure_is_only_a_format_screen(self) -> None:
        result = audit(vat_books=[line(vat_number="GB123456789"), line(vat_number="gb 123 4567 89", _source_row=3)])
        self.assertEqual(kinds(result), ["uk_invalid_vat_number"])
        finding = result["findings"][0]
        self.assertEqual([c["row"] for c in finding["citations"]], [2, 3])
        self.assertIn("Austrian", finding["calculation"])
        self.assertIn("not proof", finding["calculation"])
        self.assertIn("uk_vat_number_format_only", limits(audit(vat_books=[line()])))

    def test_overseas_and_missing_numbers_are_limitations(self) -> None:
        for fields in ({"vat_number": "IE1234567FA"}, {"vat_number": "123456789", "supplier_country": "Ireland"}):
            result = audit(vat_books=[bought(**fields)])
            self.assertEqual(kinds(result), [])
            self.assertIn("uk_vat_number_overseas: 1", limits(result))
        self.assertIn("uk_supplier_vat_number_missing: 1", limits(audit(vat_books=[bought(vat_number="")])))


class VatRateTests(unittest.TestCase):
    def check(self, **fields: Any) -> list[str]:
        return amounts(audit(vat_books=[line(**fields)]))

    def test_stated_treatment_decides_the_rate(self) -> None:
        cases = [("standard", "200", []), ("standard", "50", ["150.00"]), ("Reduced", "50", []), ("reduced", "200", ["150.00"]), ("zero-rated", "0", []),
                 ("exempt", "50", ["50.00"]), ("outside scope", "0", []), ("20% (VAT on Income)", "200", [])]
        for treatment, vat, expected in cases:
            with self.subTest(treatment=treatment, vat=vat):
                self.assertEqual(self.check(vat_treatment=treatment, vat_amount=vat), expected)

    def test_large_and_small_differences(self) -> None:
        self.assertEqual(self.check(net_amount="100000", vat_amount="20400"), ["400.00"])
        self.assertEqual(self.check(net_amount="0.90", vat_amount="0.18"), [])
        self.assertEqual(self.check(vat_amount="200.05"), [])
        self.assertEqual(self.check(vat_amount="200.06"), ["0.06"])

    def test_temporary_family_rate_dates(self) -> None:
        for day, vat in (("2026-06-24", "200"), ("2026-06-25", "50"), ("2026-09-01", "50"), ("2026-09-02", "200")):
            with self.subTest(day=day):
                self.assertEqual(self.check(vat_treatment="children's meals", supply_date=day, vat_amount=vat), [])
                self.assertEqual(self.check(vat_treatment="children's meals", supply_date=day, vat_amount="250" if vat == "200" else "200"), ["50.00" if vat == "200" else "150.00"])
        # The third quarter holds both rates, so a period label alone cannot choose one.
        result = audit(vat_books=[line(vat_treatment="family attraction", vat_amount="200")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_rule_changes_within_period: 1", limits(result))

    def test_electricity_depends_on_place_and_date(self) -> None:
        for place, day, vat in (("GB", "2026-09-30", "50"), ("GB", "2026-10-01", "0"), ("GB", "2027-06-30", "0"), ("GB", "2027-07-01", "50"), ("Northern Ireland", "2026-10-01", "50")):
            with self.subTest(place=place, day=day):
                self.assertEqual(kinds(audit(vat_books=[line(vat_treatment="domestic electricity", place_of_supply=place, supply_date=day, vat_amount=vat)])), [])
        self.assertEqual(self.check(vat_treatment="domestic electricity", place_of_supply="GB", supply_date="2026-10-01", vat_amount="50"), ["50.00"])
        unknown = audit(vat_books=[line(vat_treatment="domestic electricity", supply_date="2026-10-01", vat_amount="50")])
        self.assertEqual(kinds(unknown), [])
        self.assertIn("uk_electricity_place_unknown", limits(unknown))

    def test_missing_figures_and_treatments_are_reported(self) -> None:
        for fields in ({"vat_amount": ""}, {"net_amount": ""}, {"vat_amount": "N/A"}, {"vat_amount": True}, {"vat_amount": "1E+999999"}):
            result = audit(vat_books=[line(**fields)])
            self.assertEqual(kinds(result), [])
            self.assertIn("uk_vat_rate_not_checked: 1", limits(result))
        self.assertIn("uk_vat_treatment_unknown: 1", limits(audit(vat_books=[line(vat_treatment="", vat_amount="50")])))
        odd = audit(vat_books=[line(vat_treatment="consulting", vat_amount="150")])
        self.assertEqual((kinds(odd), amounts(odd)), (["uk_vat_rate_anomaly"], []))
        self.assertIn("'consulting'", limits(odd))
        self.assertIn("uk_vat_rate_special_treatment: 1", limits(audit(vat_books=[line(vat_treatment="reverse_charge", vat_amount="0")])))

    def test_credit_notes_are_tested(self) -> None:
        self.assertEqual(self.check(net_amount="-1000", vat_amount="-200"), [])
        self.assertEqual(self.check(net_amount="-1000", vat_amount="-150"), ["50.00"])
        positive = audit(vat_books=[line(), line(record_type="credit_note", net_amount="100", vat_amount="20")], vat_return=[ret(box1="180", box6="900")])
        self.assertEqual(kinds(positive), [])
        self.assertIn("uk_credit_note_sign: 1", limits(positive))

    def test_dates_outside_the_rules(self) -> None:
        result = audit(vat_books=[line(vat_treatment="reduced", vat_amount="200", supply_date="2024-03-31")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_rule_date_outside_range", limits(result))
        self.assertEqual(kinds(audit(vat_books=[line(vat_treatment="reduced", vat_amount="200", supply_date="2024-04-01")])), ["uk_vat_rate_anomaly"])


class BlockedVatTests(unittest.TestCase):
    def test_cars_vans_and_leases(self) -> None:
        cases: list[tuple[dict[str, str], list[str]]] = [
            ({"expense_category": "Car purchases"}, ["200.00"]), ({"expense_category": "motor vehicle", "vehicle_type": "car", "acquisition": "purchase"}, ["200.00"]),
            ({"expense_category": "car", "acquisition": "lease"}, ["100.00"]), ({"expense_category": "car lease", "vat_reclaimed": "100"}, []),
            ({"expense_category": "car lease", "vat_reclaimed": "100.06"}, ["0.06"]), ({"expense_category": "car lease", "vat_amount": "100"}, []),
            ({"expense_category": "car purchase", "vat_reclaimed": "0"}, []), ({"expense_category": "van purchase"}, []),
            ({"expense_category": "vehicle", "vehicle_type": "van"}, []), ({"expense_category": "car purchase", "vehicle_use": "taxi"}, []),
            ({"expense_category": "car purchase", "private_use_available": "no"}, [])]
        for fields, expected in cases:
            with self.subTest(fields=fields):
                self.assertEqual(amounts(audit(vat_books=[{**bought(), **fields}])), expected)
        unclear = audit(vat_books=[{**bought(), "expense_category": "motor vehicle"}])
        self.assertEqual(kinds(unclear), [])
        self.assertIn("uk_vehicle_input_vat_unknown: 1", limits(unclear))

    def test_entertainment_depends_on_the_guests(self) -> None:
        def run(category: str, guests: str = "") -> Result:
            return audit(vat_books=[{**bought(), "expense_category": category, "entertained": guests}])
        self.assertEqual(amounts(run("Client entertainment")), ["200.00"])
        self.assertEqual(amounts(run("entertainment", "directors only")), ["200.00"])
        self.assertEqual(kinds(run("Staff entertainment")), [])
        self.assertIn("uk_entertainment_guests_unknown", limits(run("Entertainment")))
        self.assertIn("uk_entertainment_overseas_customer", limits(run("Client entertainment", "overseas customers")))
        self.assertIn("uk_expense_category_not_tested", limits(run("Sundry")))
        self.assertIn("uk_expense_category_unknown", limits(run("")))

    def test_one_vat_amount_is_counted_once(self) -> None:
        # A return that leaves out exactly the questioned 200 is no longer a mismatch, so an ordinary bill keeps the return wrong here.
        books = [{**bought(vat_treatment="zero rated"), "expense_category": "client entertainment"}, bought(_source_row=3, invoice_id="V2", net_amount="500", vat_amount="100")]
        result = audit(vat_books=books, vat_return=[ret(box1="0", box6="0", box7="1500")])
        self.assertEqual(len(result["findings"]), 3)
        self.assertEqual(sorted(amounts(result)), ["100.00", "200.00"])


class VatReturnTests(unittest.TestCase):
    def test_all_four_boxes_are_compared(self) -> None:
        books = [line(), bought(net_amount="500", vat_amount="100")]
        good = ret(box4="100", box7="500")
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[good])), [])
        for box, value, carried in (("box1", "250", ["50.00"]), ("box4", "130", ["30.00"]), ("box6", "99", []), ("box7", "600", [])):
            with self.subTest(box=box):
                result = audit(vat_books=books, vat_return=[{**good, box: value}])
                self.assertEqual([(f["kind"], f["box"]) for f in result["findings"]], [("uk_vat_return_mismatch", box)])
                self.assertEqual(amounts(result), carried)

    def test_blank_boxes_and_blank_books_are_unknown(self) -> None:
        result = audit(vat_books=[line()], vat_return=[ret(box1="", box7="")])
        self.assertEqual(kinds(result), [])
        self.assertIn("no usable figure for box1, box7", limits(result))
        result = audit(vat_books=[line(vat_amount="")], vat_return=[ret(box1="0")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_vat_books_incomplete", limits(result))

    def test_whole_pounds_in_the_value_boxes(self) -> None:
        books = [line(net_amount="1000.90", vat_amount="200.18")]
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[ret(box1="200.18")], tolerance="0")), [])
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[ret(box1="200.18", box6="999")], tolerance="0")), ["uk_vat_return_mismatch"])

    def test_unrecognised_side_is_left_out(self) -> None:
        result = audit(vat_books=[line(), line(side="credit note")], vat_return=[ret(box4="0")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_vat_side_unknown: 1", limits(result))
        concluded = audit(vat_books=[line(), line(side="")], vat_return=[ret(box1="350")])
        self.assertIn("uk_vat_return_not_concluded", limits(concluded))
        self.assertEqual(amounts(audit(vat_books=[line(), line(side="")], vat_return=[ret(box1="700")])), ["300.00"])

    def test_reverse_charge_and_other_schemes_are_not_guessed(self) -> None:
        books = [line(), bought(vat_treatment="reverse_charge", vat_amount="0")]
        result = audit(vat_books=books, vat_return=[ret(box1="400", box4="200", box6="1000", box7="1000")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_vat_return_not_concluded", limits(result))
        self.assertIn("uk_vat_return_scheme_not_compared", limits(audit(vat_books=[line()], vat_return=[ret(box1="9", vat_scheme="Flat Rate")])))

    def test_periods_in_one_file_only_and_repeated_returns(self) -> None:
        result = audit(vat_books=[line()], vat_return=[ret(period="2026-Q4", box1="900")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_vat_books_missing", limits(result))
        self.assertIn("uk_vat_return_missing", limits(result))
        self.assertIn("uk_vat_return_repeated", limits(audit(vat_books=[line()], vat_return=[ret(), ret(box1="1")])))

    def test_two_companies_are_never_added_together(self) -> None:
        books = [line(entity_id="A"), line(entity_id="B")]
        returns = [ret(entity_id="A"), ret(entity_id="B", box1="260")]
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in audit(vat_books=books, vat_return=returns)["findings"]], [("B", "60.00")])
        del books[0]["entity_id"]
        blocked = audit(vat_books=books, vat_return=returns)
        self.assertEqual(kinds(blocked), [])
        self.assertIn("uk_vat_return_company_unknown: 1", limits(blocked))

    def test_due_dates_do_not_move_and_late_dates_are_separate(self) -> None:
        def run(**fields: str) -> Result:
            return audit(vat_return=[ret(period_end="2026-09-30", **fields)])
        self.assertEqual(due(run()), {"VAT return and payment": "2026-11-07"})
        self.assertEqual(due(audit(vat_return=[ret(period_end="2026-12-31")])), {"VAT return and payment": "2027-02-07"})
        self.assertEqual(kinds(run(filed_date="2026-11-07", paid_date="2026-11-07")), [])
        self.assertEqual(kinds(run(filed_date="2026-11-08", paid_date="2026-11-07")), ["uk_vat_return_filed_late"])
        self.assertEqual(kinds(run(filed_date="2026-11-07", paid_date="08/11/2026")), ["uk_vat_payment_late"])
        self.assertIn("uk_vat_paid_date_unknown", limits(run(filed_date="2026-11-07")))
        self.assertNotIn("uk_vat_paid_date_unknown", limits(run(net_vat_due="-10")))
        for fields in ({"period_end": "2026-09-15"}, {"period_end": "2026-09-30", "vat_scheme": "annual accounting"}):
            special = audit(vat_return=[ret(**fields)])
            self.assertEqual(special["obligations"], [])
            self.assertIn("uk_vat_due_date_special_period", limits(special))


class RegistrationTests(unittest.TestCase):
    def test_limit_must_be_exceeded(self) -> None:
        self.assertEqual(kinds(audit(revenue=months("7500"))), [])
        over = months("7500")
        over[-1]["amount"] = "7500.01"
        result = audit(revenue=over)
        self.assertEqual(kinds(result), ["uk_vat_registration_required"])
        self.assertEqual(due(result), {"Register for VAT": "2026-11-30"})
        self.assertIn("with effect from 2026-12-01", result["findings"][0]["calculation"])
        self.assertEqual(len(result["findings"][0]["citations"]), 12)

    def test_threshold_follows_the_month_end(self) -> None:
        for first, amount, expected in (((2023, 4), "85000.01", 1), ((2023, 4), "85000", 0), ((2023, 5), "85000.01", 0), ((2023, 5), "90000.01", 1)):
            rows = months("0", 12, first)
            rows[-1]["amount"] = amount
            self.assertEqual(len(audit(revenue=rows)["findings"]), expected, (first, amount))

    def test_old_months_leave_the_window(self) -> None:
        rows = months("100", 14)
        rows[0]["amount"] = "88000"
        rows[-1]["amount"] = "50000"
        self.assertEqual(kinds(audit(revenue=rows)), [])

    def test_what_counts(self) -> None:
        self.assertEqual(kinds(audit(revenue=months("9000", vat_treatment="zero_rated"))), ["uk_vat_registration_required"])
        self.assertEqual(kinds(audit(revenue=months("9000", vat_treatment="exempt"))), [])
        self.assertEqual(kinds(audit(revenue=[*months("7500"), *months("50000", 1, category="capital asset")])), [])
        unclear = audit(revenue=months("9000", vat_treatment=""))
        self.assertEqual([(f["kind"], f["status"]) for f in unclear["findings"]], [("uk_vat_registration_unclear", "insufficient_evidence")])
        self.assertEqual(kinds(audit(revenue=months("5000") * 2)), ["uk_vat_registration_unclear"])

    def test_missing_months_or_figures_do_not_prove_staying_under(self) -> None:
        blank = months("1000")
        blank[4]["amount"] = ""
        for rows in (blank, months("1000", 3)):
            self.assertIn("uk_vat_registration_history_incomplete", limits(audit(revenue=rows)))
        self.assertNotIn("uk_vat_registration_history_incomplete", limits(audit(revenue=months("1000"))))
        self.assertIn("uk_vat_registration_forecast", limits(audit(revenue=months("1000"))))

    def test_credit_notes_reduce_sales_and_companies_stay_apart(self) -> None:
        rows = [*months("7600"), *months("2000", 1, record_type="credit_note")]
        self.assertEqual(kinds(audit(revenue=rows)), [])
        self.assertEqual(kinds(audit(revenue=[*months("5000", entity="Shop A"), *months("5000", entity="Kiosk B")])), [])

    def test_registered_business_timing(self) -> None:
        self.assertIn("uk_vat_registration_timing_not_checked", limits(audit(revenue=months("9000", own_vat_number=VAT))))
        # 9,000 a month passes 90,000 in the eleventh month, September 2026.
        for registered, expected in (("2026-11-01", []), ("2026-11-02", ["uk_vat_registration_possibly_late"])):
            self.assertEqual(kinds(audit(revenue=months("9000", own_vat_number=VAT, registration_date=registered))), expected)


class CorporationTaxTests(unittest.TestCase):
    def test_rates_and_marginal_relief(self) -> None:
        cases = [("50000", "0", "0", "9500.00"), ("100000", "0", "0", "22750.00"), ("250000", "0", "0", "62500.00"), ("300000", "0", "0", "75000.00"),
                 ("90000", "8000", "0", "20406.12"), ("12500", "0", "3", "2375.00"), ("62500", "0", "3", "15625.00"), ("-5000", "0", "0", "0.00")]
        for profits, extra, associated, tax in cases:
            with self.subTest(profits=profits, associated=associated):
                result = tax_case(taxable_profits=profits, exempt_distributions=extra, associated_companies=associated, ct_provision=tax)
                self.assertEqual(kinds(result), [])
                self.assertEqual((result["estimates"][0]["lowest"], result["estimates"][0]["highest"]), (tax, tax))
        self.assertEqual(amounts(tax_case(ct_provision="20000")), ["2750.00"])

    def test_short_periods_scale_the_limits(self) -> None:
        # 73 days is a fifth of 365, so the limits are 10,000 and 50,000.
        for profits, tax in (("10000", "1900.00"), ("50000", "12500.00")):
            result = tax_case(period_start="2026-01-01", period_end="2026-03-14", taxable_profits=profits, ct_provision=tax)
            self.assertEqual(result["estimates"][0]["highest"], tax)
        leap = tax_case(period_start="2024-02-29", period_end="2025-02-28")
        self.assertEqual(leap["estimates"][0]["highest"], "22750.00")

    def test_missing_associates_or_distributions_give_a_range(self) -> None:
        for field in ("associated_companies", "exempt_distributions"):
            result = tax_case(**{field: ""})
            self.assertEqual(kinds(result), [])
            self.assertEqual((result["estimates"][0]["lowest"], result["estimates"][0]["highest"]), ("22750.00", "25000.00"))
            self.assertIn("uk_corporation_tax_range", limits(result))
            self.assertIn("uk_corporation_tax_provision_not_concluded", limits(result))
        self.assertEqual(amounts(tax_case(associated_companies="", ct_provision="20000")), ["2750.00"])
        self.assertIn("uk_associated_companies_unreadable", limits(tax_case(associated_companies="1.5")))
        # Above the undivided upper limit the main rate applies whatever is missing.
        self.assertEqual(amounts(tax_case(associated_companies="", exempt_distributions="", taxable_profits="300000", ct_provision="70000")), ["5000.00"])

    def test_missing_profit_provision_or_period(self) -> None:
        result = tax_case(taxable_profits="", net_profit="90000", ct_provision="0")
        self.assertEqual((kinds(result), result["estimates"]), ([], []))
        self.assertIn("not the same as taxable profit", limits(result))
        self.assertIn("uk_corporation_tax_provision_unknown", limits(tax_case(ct_provision="")))
        self.assertIn("uk_corporation_tax_period_unknown", limits(tax_case(period_start="", ct_provision="0")))

    def test_periods_outside_or_across_the_rates(self) -> None:
        for start, end in (("2022-07-01", "2023-06-30"), ("2027-07-01", "2028-06-30")):
            result = tax_case(period_start=start, period_end=end, ct_provision="0")
            self.assertEqual(kinds(result), [])
            self.assertIn("uk_corporation_tax_period_not_covered", limits(result))
        self.assertEqual(kinds(tax_case(period_start="2023-04-01", period_end="2024-03-31", ct_provision="0")), ["uk_corporation_tax_provision_gap"])
        for start, end in (("2026-01-01", "2027-01-01"), ("2026-12-31", "2026-01-01")):
            self.assertIn("uk_corporation_tax_period_invalid", limits(tax_case(period_start=start, period_end=end)))
        self.assertIn("uk_corporation_tax_special_company", limits(tax_case(close_investment_holding="yes", ct_provision="0")))

    def test_dates(self) -> None:
        self.assertEqual(due(tax_case(period_start="2025-04-01", period_end="2026-03-31")), {"Corporation Tax payment": "2027-01-01", "Company Tax Return": "2027-03-31"})
        self.assertEqual(kinds(tax_case(paid_date="2027-10-01", filed_date="2027-12-31")), [])
        self.assertEqual(kinds(tax_case(paid_date="2027-10-02", filed_date="2028-01-01")), ["uk_corporation_tax_filed_late", "uk_corporation_tax_paid_late"])

    def test_large_company_instalments(self) -> None:
        self.assertEqual(len(tax_case(taxable_profits="1500000", ct_provision="375000")["obligations"]), 2)
        large = due(tax_case(taxable_profits="1500000.01", ct_provision="375000"))
        self.assertEqual([day for name, day in large.items() if "instalment" in name], ["2026-07-14", "2026-10-14", "2027-01-14", "2027-04-14"])
        self.assertEqual(len(tax_case(taxable_profits="800000", associated_companies="1", ct_provision="200000")["obligations"]), 6)
        self.assertIn("uk_corporation_tax_instalments_not_calculated", limits(tax_case(taxable_profits="20000001", ct_provision="5000000")))
        self.assertIn("uk_corporation_tax_size_not_confirmed", limits(tax_case(associated_companies="")))


class PayeTests(unittest.TestCase):
    # PAYE 290 + employee 116.16 + employer 312.45 = 718.61.
    def run_paye(self, paid: str, payroll: dict[str, Any] | None = None, **fields: Any) -> Result:
        return audit(payroll_register=[pay(**(payroll or {}))], rti_remittances=[remit(paid, **fields)])

    def test_offsets_are_deducted_when_supplied(self) -> None:
        none: dict[str, Any] = {"employment_allowance": "0", "statutory_pay_recovered": "0"}
        self.assertEqual(kinds(self.run_paye("718.61", **none)), [])
        self.assertEqual(amounts(self.run_paye("406.16", **none)), ["312.45"])
        self.assertEqual(kinds(self.run_paye("406.16", employment_allowance="312.45", statutory_pay_recovered="0")), [])
        self.assertEqual(kinds(self.run_paye("306.16", employment_allowance="312.45", statutory_pay_recovered="100")), [])

    def test_unknown_allowance_is_not_called_unpaid(self) -> None:
        result = self.run_paye("406.16")
        self.assertEqual([(f["kind"], f["status"], f["severity"]) for f in result["findings"]], [("uk_paye_rti_mismatch", "insufficient_evidence", "medium")])
        self.assertEqual(amounts(result), [])
        self.assertIn("uk_paye_offsets_unknown", limits(result))
        self.assertEqual(amounts(self.run_paye("306.16")), ["100.00"])

    def test_blank_figures_are_unknown(self) -> None:
        for result in (self.run_paye(""), self.run_paye("718.61", {"paye_tax": ""}), self.run_paye("406.16", {"employer_nic": "n/a"})):
            self.assertEqual(kinds(result), [])
            self.assertIn("uk_paye_amount_unknown", limits(result))

    def test_payment_for_a_month_without_payroll_is_reported(self) -> None:
        result = audit(payroll_register=[pay()], rti_remittances=[remit("718.61"), remit("500", period="2026-06")])
        self.assertEqual(kinds(result), [])
        self.assertIn("2026-06 has payments of £500.00 but no payroll rows", limits(result))

    def test_allowance_repeated_on_every_employee_row(self) -> None:
        rows = [pay(employment_allowance="624.90", statutory_pay_recovered="0"), pay(employee_id="E2", employment_allowance="624.90", statutory_pay_recovered="0")]
        result = audit(payroll_register=rows, rti_remittances=[remit("812.32")])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_paye_offset_repeated", limits(result))

    def test_yearly_allowance_limit_by_tax_year(self) -> None:
        def run(period: str, amount: str) -> Result:
            return audit(payroll_register=[pay(period=period, pay_date="", paye_tax="20000")], rti_remittances=[remit("1", period=period, employment_allowance=amount, statutory_pay_recovered="0")])
        self.assertEqual(amounts(run("2026-05", "10500"), "uk_employment"), [])
        self.assertEqual(amounts(run("2026-05", "10500.01"), "uk_employment"), ["0.01"])
        self.assertEqual(amounts(run("2025-03", "5000.01"), "uk_employment"), ["0.01"])
        self.assertIn("uk_employment_allowance_year_unknown", limits(run("2026-04", "11000")))

    def test_same_national_insurance_error_is_counted_once(self) -> None:
        result = audit(payroll_register=[pay(employer_nic="212.45")], rti_remittances=[remit("718.61", employment_allowance="0", statutory_pay_recovered="0")])
        self.assertEqual(kinds(result), ["uk_employer_ni_mismatch", "uk_paye_rti_mismatch"])
        self.assertEqual(amounts(result), ["100.00"])

    def test_two_companies_with_the_same_employee_number(self) -> None:
        zero = {"employment_allowance": "0", "statutory_pay_recovered": "0"}
        result = audit(payroll_register=[pay(entity_id="A"), pay(entity_id="B")], rti_remittances=[remit("818.61", entity_id="A", **zero), remit("618.61", entity_id="B", **zero)])
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in result["findings"]], [("A", "100.00"), ("B", "100.00")])


class EmployerNiTests(unittest.TestCase):
    def test_thresholds_rates_and_tax_years(self) -> None:
        cases = [("417", "2026-05-29", "monthly", "A", "0.00"), ("2500", "2026-05-29", "monthly", "A", "312.45"), ("30000", "2026-05-29", "annual", "A", "3750.00"),
                 ("30000", "2025-04-05", "annual", "A", "2884.20"), ("30000", "2025-04-06", "annual", "A", "3750.00"), ("96", "2026-05-29", "weekly", "A", "0.00"),
                 ("4189", "2026-05-29", "monthly", "M", "0.00"), ("4289", "2026-05-29", "monthly", "H", "15.00")]
        for gross, day, frequency, letter, expected in cases:
            with self.subTest(gross=gross, day=day, letter=letter):
                result = audit(payroll_register=[pay(gross_pay=gross, pay_date=day, pay_frequency=frequency, ni_category=letter, employer_nic=expected)], tolerance="0")
                self.assertEqual(kinds(result), [])
                self.assertEqual(result["estimates"][0]["amount"], expected)

    def test_two_payments_in_a_month_share_one_threshold(self) -> None:
        rows = [pay(gross_pay="2000", employer_nic="312.45"), pay(gross_pay="500", employer_nic="0", _source_row=3)]
        self.assertEqual(kinds(audit(payroll_register=rows)), [])
        weeks = [pay(pay_frequency="weekly", pay_date=day, gross_pay="500", employer_nic="60.60") for day in ("2026-05-08", "2026-05-15")]
        self.assertEqual(kinds(audit(payroll_register=weeks)), [])

    def test_missing_facts_stop_the_test(self) -> None:
        cases = [({"ni_category": ""}, "category_unknown"), ({"pay_frequency": ""}, "frequency_unknown"), ({"pay_frequency": "fortnightly"}, "frequency_unknown"), ({"gross_pay": ""}, "pay_unknown"),
                 ({"director": "yes"}, "director"), ({"ni_category": "F"}, "category_not_tested"), ({"employer_nic": ""}, "not_recorded"), ({"pay_frequency": "weekly", "pay_date": ""}, "pay_date_unknown")]
        for fields, code in cases:
            with self.subTest(fields=fields):
                result = audit(payroll_register=[pay(**{"employer_nic": "1", **fields})])
                self.assertEqual(kinds(result), [])
                self.assertIn(f"uk_employer_ni_{code}", limits(result))
        self.assertIn("uk_employer_ni_director_unknown", limits(audit(payroll_register=[pay(director="")])))

    def test_rows_loaded_twice_are_not_added(self) -> None:
        result = audit(payroll_register=[pay(), pay(_source_row=3)])
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_payroll_repeated_rows: 1", limits(result))


class MinimumWageTests(unittest.TestCase):
    def one(self, rate: str, **fields: Any) -> Result:
        row = pay(**{"period": "2026-12", "pay_date": "2026-12-31", "hours_worked": "1", "minimum_wage_pay": rate, "ni_category": "", "apprentice": "no", **fields})
        return audit(payroll_register=[row])

    def test_age_bands_and_one_penny(self) -> None:
        for age, rate, low in (("21", "12.71", "12.70"), ("20", "10.85", "10.84"), ("18", "10.85", "10.84"), ("17", "8.00", "7.99")):
            with self.subTest(age=age):
                self.assertEqual(kinds(self.one(rate, age=age)), [])
                self.assertEqual(amounts(self.one(low, age=age), "uk_minimum"), ["0.01"])

    def test_each_april_change(self) -> None:
        for period, rate in (("2025-03", "11.44"), ("2025-04", "12.21"), ("2026-03", "12.21"), ("2026-04", "12.71"), ("2027-03", "12.71"), ("2027-04", "13.21")):
            with self.subTest(period=period):
                exact = self.one(rate, age="30", period=period, pay_date="")
                self.assertEqual((kinds(exact), "rate_unclear" in limits(exact)), ([], False))
                self.assertEqual(len(amounts(self.one(str(Decimal(rate) - 1), age="30", period=period, pay_date=""), "uk_minimum")), 1)
        self.assertIn("outside the minimum wage rules", limits(self.one("1", age="30", period="2024-03", pay_date="")))
        crossing = {"age": "30", "period_start": "2026-03-20", "period_end": "2026-04-19"}
        self.assertIn("uk_minimum_wage_rate_unclear", limits(self.one("12.50", **crossing)))
        self.assertEqual(amounts(self.one("12.20", **crossing), "uk_minimum"), ["0.01"])

    def test_pay_early_in_april_may_be_for_march_work(self) -> None:
        for fields in ({"pay_date": "2026-04-03"}, {"pay_date": "2026-04-17", "pay_frequency": "weekly"}):
            result = self.one("12.21", age="30", period="2026-04", **fields)
            self.assertEqual(amounts(result, "uk_minimum"), [])
            self.assertIn("uk_minimum_wage_period_assumed", limits(result))

    def test_birthday_in_the_period(self) -> None:
        self.assertIn("uk_minimum_wage_rate_unclear", limits(self.one("11.00", date_of_birth="2005-12-15")))
        self.assertEqual(amounts(self.one("12.00", date_of_birth="2005-12-01"), "uk_minimum"), ["0.71"])
        self.assertEqual(amounts(self.one("12.00", date_of_birth="1961-02-03"), "uk_minimum"), ["0.71"])

    def test_apprentices(self) -> None:
        self.assertEqual(kinds(self.one("8.00", age="18", apprentice="yes")), [])
        self.assertEqual(kinds(self.one("8.00", age="21", apprentice="yes", apprenticeship_start_date="2026-06-01")), [])
        self.assertEqual(amounts(self.one("8.00", age="21", apprentice="yes", apprenticeship_start_date="2025-06-01"), "uk_minimum"), ["4.71"])
        self.assertIn("rate_unclear", limits(self.one("8.00", age="21", apprentice="yes")))
        unknown = self.one("8.00", age="21", apprentice="")
        self.assertIn("assumes that the worker is not an apprentice", unknown["findings"][-1]["calculation"])
        self.assertIn("uk_minimum_wage_apprentice_unknown", limits(unknown))

    def test_missing_hours_or_age(self) -> None:
        self.assertIn("uk_minimum_wage_not_tested", limits(audit(payroll_register=[pay()])))
        for fields, code in (({"hours_worked": "0", "age": "30"}, "figures_unknown"), ({}, "age_unknown"), ({"age": "14"}, "age_unknown"), ({"date_of_birth": "2030-01-01"}, "age_unknown")):
            self.assertIn(f"uk_minimum_wage_{code}", limits(self.one("1", **fields)))
        self.assertIn("uk_minimum_wage_gross_pay_used", limits(self.one("", age="30")))


class PensionTests(unittest.TestCase):
    def test_minimum_contributions(self) -> None:
        self.assertEqual(kinds(pension()), [])
        self.assertEqual(amounts(pension(employer_pension="50"), "uk_pension"), ["9.40"])
        self.assertEqual(amounts(pension(employer_pension="0", employee_pension="0"), "uk_pension"), ["158.40"])
        relief = pension(employee_pension="79.20")
        self.assertEqual(kinds(relief), [])
        self.assertIn("uk_pension_tax_relief", limits(relief))

    def test_trigger_and_age(self) -> None:
        none = {"employer_pension": "0", "employee_pension": "0", "employer_nic": "62.40"}
        self.assertEqual(kinds(pension(gross_pay="832.99", **none)), [])
        self.assertEqual(kinds(pension(gross_pay="833", **none)), ["uk_pension_contribution_low"])
        self.assertEqual(kinds(pension(**{**none, "employer_nic": "312.45"}, date_of_birth="2004-06-15")), [])
        self.assertIn("uk_pension_age_unclear", limits(pension(date_of_birth="1960-01-01", employer_pension="0")))

    def test_missing_or_other_basis(self) -> None:
        for fields, code in (({"employer_pension": ""}, "contribution_unknown"), ({"date_of_birth": ""}, "age_or_pay_unknown"), ({"pension_basis": "basic pay", "employer_pension": "0"}, "other_basis"),
                             ({"pension_opted_out": "yes", "employer_pension": "0"}, "opted_out")):
            with self.subTest(code=code):
                result = pension(**fields)
                self.assertEqual(kinds(result), [])
                self.assertIn(f"uk_pension_{code}", limits(result))
        self.assertIn("uk_pension_not_tested", limits(audit(payroll_register=[pay()])))
        # Weekly pay used to be left out. The regulator's page gives weekly limits of 120 and 967: 847 x 3% = 25.41 and 847 x 8% = 67.76.
        weekly = {"pay_frequency": "weekly", "employer_nic": "360.60"}
        self.assertEqual(kinds(pension(employer_pension="25.41", employee_pension="42.35", **weekly)), [])
        self.assertEqual(kinds(pension(employer_pension="0", employee_pension="42.35", **weekly)), ["uk_pension_contribution_low"])
        self.assertIn("uk_rule_date_outside_range", limits(pension(pay_date="2027-04-30", period="2027-04", employer_pension="0")))


class OtherTests(unittest.TestCase):
    def test_dormant_company_with_a_blank_amount(self) -> None:
        row = {"_source_file": "d.csv", "_source_row": 4, "entity": "Old Ltd", "company_status": "Dormant", "currency": "GBP"}
        blank = audit(dormant_entities=[{**row, "movement_amount": ""}])
        self.assertEqual(kinds(blank), [])
        self.assertIn("uk_dormant_amount_unknown: 1", limits(blank))
        self.assertEqual(amounts(audit(dormant_entities=[{**row, "movement_amount": "-250"}])), ["250.00"])
        self.assertEqual(kinds(audit(dormant_entities=[{**row, "movement_amount": "13", "purpose": "Companies House filing fee"}])), [])

    def test_zero_tolerance_is_kept_and_other_currencies_are_refused(self) -> None:
        result = audit(vat_books=[line()], vat_return=[ret(box1="200.90")], tolerance="0")
        self.assertEqual((result["parameters"]["tolerance"], amounts(result)), ("0", ["0.90"]))
        for books in ([line(currency="USD")], [line(), line(currency="EUR")], [line(vat_amount="USD 200")]):
            with self.assertRaises(FinDataError):
                audit(vat_books=books)

    def test_every_finding_has_a_title_and_a_source_row(self) -> None:
        zero = {"employment_allowance": "20000", "statutory_pay_recovered": "0"}
        result = audit(
            vat_books=[line(vat_number="GB123456789", vat_amount="150"), {**bought(), "expense_category": "car purchase"}],
            vat_return=[ret(period_end="2026-09-30", filed_date="2026-12-01", paid_date="2026-12-01")],
            revenue=[*months("9000"), *months("9000", entity="Kiosk", vat_treatment=""), *months("9000", entity="Barn", own_vat_number=VAT, registration_date="2027-01-01")],
            tax_summary=[{"_source_file": "ct.csv", "_source_row": 2, "entity": "Shop", "taxable_profits": "100000", "ct_provision": "1", "period_start": "2024-01-01", "period_end": "2024-12-31",
                          "filed_date": "2026-01-02", "paid_date": "2026-01-02", "currency": "GBP"}],
            payroll_register=[pay(employer_nic="1", hours_worked="300", age="40", employer_pension="0", employee_pension="0")], rti_remittances=[remit("1", **zero)],
            dormant_entities=[{"_source_file": "d.csv", "_source_row": 4, "entity": "Old Ltd", "status": "dormant", "amount": "9", "currency": "GBP"}])
        # The VAT return here names no company, so only a file without one can show that nobody is registered.
        result["findings"] += audit(revenue=months("9000"))["findings"]
        self.assertEqual(len(set(kinds(result))), 18)
        for finding in result["findings"]:
            self.assertTrue(finding["citations"] and all(c["file"] != "unknown" for c in finding["citations"]), finding["kind"])
            self.assertEqual(finding["review_status"], "unvalidated_pending_practitioner_review")
            self.assertNotIn(finding["kind"], _build_title(finding, finding["id"]))

    def test_command_reads_the_new_files(self) -> None:
        files = {"revenue": "entity,period,amount,vat_treatment,currency\nShop,Oct-2026,90000.01,standard,GBP\n",
                 "tax-summary": "entity,period_start,period_end,taxable_profits,associated_companies,exempt_distributions,ct_provision,currency\nShop,01/01/2026,31/12/2026,\"£100,000\",0,0,22750,GBP\n"}
        with tempfile.TemporaryDirectory() as tmp:
            arguments = []
            for flag, text in files.items():
                source = Path(tmp) / f"{flag}.csv"
                source.write_text(text, encoding="utf-8")
                arguments += [f"--{flag}", str(source)]
            done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "verify_checks.py"), "uk-audit", *arguments, "--date-format", "%d/%m/%Y"],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(kinds(result), ["uk_vat_registration_required"])
        self.assertEqual(due(result), {"Register for VAT": "2026-11-30", "Corporation Tax payment": "2027-10-01", "Company Tax Return": "2027-12-31"})
        self.assertTrue(result["not_covered"] and result["upcoming_rules"] and result["estimates"])


class SecondReviewTests(unittest.TestCase):
    """One test for each problem found in the review of the three country packs, with the reviewer's figures."""

    def test_blocked_vat_left_out_of_the_return_is_not_a_mismatch(self) -> None:
        car = {**bought(net_amount="20000", vat_amount="4000"), "expense_category": "car purchase"}
        result = audit(vat_books=[car], vat_return=[ret(box1="0", box6="0", box7="20000")])
        self.assertEqual((kinds(result), amounts(result)), (["uk_blocked_input_vat"], []))
        self.assertIn("uk_vat_return_leaves_out_questioned_vat", limits(result))
        claimed = audit(vat_books=[car], vat_return=[ret(box1="0", box4="4000", box6="0", box7="20000")])
        self.assertEqual(amounts(claimed), ["4000.00"])
        self.assertIn("vat_reclaimed", json.dumps(claimed["findings"]))

    def test_registration_is_matched_however_it_is_written(self) -> None:
        books = [line(own_vat_number="GB 434 0314 94")]
        result = audit(vat_books=books, vat_return=[ret(box1="900", own_vat_number="434031494")])
        self.assertEqual(amounts(result, "uk_vat_return_mismatch"), ["700.00"])
        other = audit(vat_books=books, vat_return=[ret(box1="900", own_vat_number="GB123456789")])
        self.assertEqual(kinds(other), [])
        self.assertIn("123456789", limits(other))
        self.assertNotIn("no return was supplied", limits(other))

    def test_northern_ireland_electricity_from_april_2027(self) -> None:
        def power(day: str, vat: str) -> Result:
            return audit(vat_books=[{**bought(net_amount="1000", vat_amount=vat, supply_date=day, place_of_supply="Northern Ireland", period="2027-05"),
                                     "vat_treatment": "domestic electricity", "expense_category": "domestic electricity"}])
        for vat in ("0", "50"):
            result = power("2027-05-01", vat)
            self.assertEqual(kinds(result), [], vat)
            self.assertIn("uk_electricity_rate_not_settled", limits(result))
        self.assertEqual(kinds(power("2027-05-01", "200")), ["uk_vat_rate_anomaly"])
        self.assertEqual(kinds(power("2027-03-31", "0")), ["uk_vat_rate_anomaly"])
        upcoming = json.dumps([row for row in load_uk_rules()["upcoming"] if "electricity" in json.dumps(row).lower()])
        self.assertIn("Northern Ireland", upcoming)

    def test_rules_do_not_cite_pages_that_lack_them(self) -> None:
        rules = load_uk_rules()
        rates = rules["vat"]["rates"]
        for name in ("family_activities", "electricity_great_britain", "electricity_northern_ireland"):
            for row in rates[name]:
                self.assertNotEqual(row["source_url"].rstrip("/"), "https://www.gov.uk/vat-rates", name)
        for row in rules["upcoming"]:
            if "roadmap" in row["source_url"]:
                self.assertIn("invoic", json.dumps(row).lower())

    def test_reduced_rate_electricity_asks_about_the_zero_rate(self) -> None:
        books = [{**bought(net_amount="1000", vat_amount="50", supply_date="2026-11-01", period="2026-Q4"), "vat_treatment": "reduced", "expense_category": "domestic electricity"}]
        result = audit(vat_books=books)
        self.assertEqual(kinds(result), [])
        self.assertIn("uk_electricity_zero_rate_possible", limits(result))
        self.assertNotIn("uk_electricity_zero_rate_possible", limits(audit(vat_books=[{**books[0], "expense_category": "child car seats"}])))

    def test_provision_kept_as_a_credit_is_not_doubled(self) -> None:
        result = tax_case(ct_provision="-22750")
        self.assertEqual((kinds(result), amounts(result)), ([], []))
        self.assertIn("uk_corporation_tax_provision_sign", limits(result))
        unclear = tax_case(ct_provision="-5000")
        self.assertEqual((kinds(unclear), amounts(unclear)), (["uk_corporation_tax_provision_gap"], []))

    def test_repeated_tax_summary_is_counted_once(self) -> None:
        row = {"_source_file": "ct.csv", "_source_row": 2, "entity": "Shop", "taxable_profits": "100000", "ct_provision": "0", "associated_companies": "0",
               "exempt_distributions": "0", "period_start": "2026-01-01", "period_end": "2026-12-31", "currency": "GBP"}
        result = audit(tax_summary=[row, {**row, "_source_row": 3}])
        self.assertEqual(amounts(result), ["22750.00"])
        self.assertIn("uk_corporation_tax_repeated", limits(result))
        self.assertEqual(amounts(audit(tax_summary=[row, {**row, "_source_row": 3, "taxable_profits": "120000"}])), [])

    def test_files_loaded_twice_are_a_question(self) -> None:
        books = audit(vat_books=[line(), line()], vat_return=[ret()])
        payroll = [pay(paye_tax="1000", employee_nic="100", employer_nic="400")]
        paye = audit(payroll_register=[*payroll, *(dict(row) for row in payroll)], rti_remittances=[remit("1500", employment_allowance="0", statutory_pay_recovered="0")])
        for result, kind in ((books, "uk_vat_return_mismatch"), (paye, "uk_paye_rti_mismatch")):
            found = [f for f in result["findings"] if f["kind"] == kind]
            self.assertEqual({f["status"] for f in found}, {"insufficient_evidence"}, kind)
            self.assertEqual(amounts(result, kind), [])

    def test_unused_vat_number_ranges_fail(self) -> None:
        for number in ("GB050000062", "GB950000087", "GB999900057"):
            self.assertFalse(is_valid_uk_vat(number), number)
        self.assertTrue(is_valid_uk_vat(VAT))

    def test_two_monthly_paydays_in_one_tax_month(self) -> None:
        def rows(nic: str) -> list[Result]:
            return [{**pay(gross_pay="3000", employer_nic=nic, pay_date=day, _source_row=n), "period": ""} for n, day in enumerate(("2026-07-06", "2026-07-31"), 2)]
        right = audit(payroll_register=rows("387.45"))
        self.assertEqual(kinds(right), [])
        self.assertIn("uk_two_paydays_in_tax_month", limits(right))
        wrong = audit(payroll_register=rows("100"))
        self.assertEqual(kinds(wrong), ["uk_employer_ni_mismatch"])
        for day in ("2026-07-06", "2026-07-31"):
            self.assertIn(day, wrong["findings"][0]["calculation"])

    def test_huge_numbers_and_credit_notes(self) -> None:
        self.assertIn("uk_amount_too_large", limits(audit(vat_books=[line(vat_amount="9" * 29)])))
        books = [line(), line(_source_row=3, invoice_id="CN1", net_amount="100", vat_amount="20", record_type="credit_note")]
        self.assertEqual(kinds(audit(vat_books=books, vat_return=[ret(box1="180", box6="900")])), [])


def low_question(test: unittest.TestCase, result: dict[str, Any], source: str) -> dict[str, Any]:
    """Return the only question about a repeated file, after checking that it asks and claims nothing."""
    found: list[dict[str, Any]] = [f for f in result["findings"] if f.get("repeated_file")]
    test.assertEqual([f["repeated_file"] for f in found], [source])
    test.assertEqual((found[0]["severity"], found[0]["status"], found[0].get("excess_amount")), ("low", "insufficient_evidence", None))
    test.assertIn("loaded twice", _build_title(found[0], "F1"))
    return found[0]


def again(rows: list[Result]) -> list[Result]:
    """Load the same rows a second time."""
    return [*rows, *(dict(row) for row in rows)]


class ThirdReviewTests(unittest.TestCase):
    """Decimal endings on VAT numbers, files loaded twice together with a real error, and split paydays."""

    none = {"employment_allowance": "0", "statutory_pay_recovered": "0"}

    def test_a_decimal_ending_is_not_part_of_a_vat_number(self) -> None:
        self.assertTrue(is_valid_uk_vat("434031494.0"))
        self.assertEqual(kinds(audit(vat_books=[line(vat_number="434031494.0")])), [])
        self.assertEqual(kinds(audit(vat_books=[line(vat_number="434031495.0")])), ["uk_invalid_vat_number"])
        self.assertNotIn("uk_vat_registration_required", kinds(audit(revenue=months("9000", own_vat_number="434031494.0"))))

    def test_books_loaded_twice(self) -> None:
        books = [line(), line(_source_row=3, invoice_id="V2", net_amount="500", vat_amount="100"), bought(_source_row=4, vat_amount="200")]
        filed = {"box1": "300", "box4": "200", "box6": "1500", "box7": "1000"}
        clean = audit(vat_books=again(books), vat_return=[ret(**filed)])
        self.assertEqual(len(clean["findings"]), 1)
        self.assertEqual(low_question(self, clean, "vat.csv")["repeated_rows"], 3)
        short = audit(vat_books=again(books), vat_return=[ret(**{**filed, "box1": "255"})])
        self.assertEqual(amounts(short), ["45.00"])
        self.assertEqual([(f["box"], f["difference"]) for f in short["findings"] if f.get("box")], [("box1", "45.00")])
        low_question(self, short, "vat.csv")

    def test_payroll_or_payments_loaded_twice_with_a_short_payment(self) -> None:
        payroll = [pay(), pay(employee_id="E2", _source_row=3)]
        paid = [remit("1337.22", **self.none), remit("1437.22", period="2026-06", _source_row=3, **self.none)]
        payroll += [pay(period="2026-06", pay_date="2026-06-30", _source_row=4), pay(period="2026-06", pay_date="2026-06-30", employee_id="E2", _source_row=5)]
        for owed, sent, source in ((again(payroll), paid, "pay.csv"), (payroll, again(paid), "hmrc.csv")):
            with self.subTest(source=source):
                result = audit(payroll_register=owed, rti_remittances=sent)
                self.assertEqual(amounts(result), ["100.00"])
                low_question(self, result, source)

    def test_set_off_amounts_in_a_file_loaded_twice(self) -> None:
        paid = [remit("318.61", employment_allowance="200", statutory_pay_recovered="0"), remit("50", employment_allowance="50", statutory_pay_recovered="0", _source_row=3)]
        result = audit(payroll_register=[pay()], rti_remittances=again(paid))
        self.assertEqual(amounts(result), ["100.00"])

    def test_pay_checks_run_once_on_a_repeated_payroll(self) -> None:
        result = audit(payroll_register=again([pay(employer_nic="212.45"), pay(employee_id="E2", _source_row=3)]))
        self.assertEqual(amounts(result), ["100.00"])
        self.assertIn("uk_payroll_repeated_rows: 2", limits(result))

    def test_repeated_sales_ask_about_the_file(self) -> None:
        finding = audit(revenue=again(months("5000")))["findings"][0]
        self.assertEqual((finding["kind"], finding["severity"]), ("uk_vat_registration_unclear", "low"))
        self.assertIn("loaded twice", finding["calculation"])
        self.assertNotIn("treatment", finding["calculation"])
        self.assertIn("Confirm the VAT treatment", audit(revenue=months("9000", vat_treatment=""))["findings"][0]["calculation"])

    def test_only_the_wrong_payday_is_reported(self) -> None:
        def paydays(*lines_: tuple[str, str, str]) -> Result:
            return audit(payroll_register=[{**pay(gross_pay=gross, employer_nic=nic, pay_date=day, _source_row=n), "period": ""} for n, (day, gross, nic) in enumerate(lines_, 2)])
        result = paydays(("2026-07-06", "3000", "387.45"), ("2026-07-31", "3000", "300"))
        self.assertEqual((kinds(result), amounts(result)), (["uk_employer_ni_mismatch"], ["87.45"]))
        self.assertIn("2026-07-31", result["findings"][0]["calculation"])
        self.assertNotIn("2026-07-06", result["findings"][0]["calculation"])
        # A small first payment has no National Insurance of its own. Added together, the two are right.
        self.assertEqual(kinds(paydays(("2026-07-06", "300", "0"), ("2026-07-31", "3000", "432.45"))), [])


class FourthReviewTests(unittest.TestCase):
    """Damaged VAT numbers, a payment made twice and a bonus on a second payday."""

    def test_vat_numbers_in_scientific_notation(self) -> None:
        for written in ("4.34031494001E+11", "434031494001.00"):
            self.assertEqual(kinds(audit(vat_books=[line(vat_number=written)], revenue=months("9000", own_vat_number=written))), [], written)
        result = audit(vat_books=[line(vat_number="4.34031E+11")], revenue=months("9000", own_vat_number="4.34031E+11"))
        self.assertEqual((kinds(result), result["obligations"]), ([], []))
        self.assertIn("uk_vat_number_damaged: 1 line(s)", limits(result))
        self.assertIn("the VAT number of 'Shop' reads '4.34031E+11'", limits(result))

    def test_one_payment_to_hmrc_made_twice(self) -> None:
        none = {"employment_allowance": "0", "statutory_pay_recovered": "0"}
        paid = [remit("718.61", **none), remit("718.61", period="2026-06", _source_row=3, **none)]
        payroll = [pay(), pay(period="2026-06", pay_date="2026-06-30", _source_row=3)]
        for sent in ([*paid, dict(paid[0])], [paid[0], dict(paid[0])]):
            result = audit(payroll_register=payroll, rti_remittances=sent)
            self.assertEqual([(f["severity"], f["status"], f["paid_twice_to"], f["excess_amount"]) for f in result["findings"]], [("medium", "insufficient_evidence", ["HMRC"], "718.61")])
            self.assertIn("Was HMRC paid twice? (possible GBP 718.61)", _build_title(result["findings"][0], "F1"))

    def test_two_equal_lines_of_one_invoice(self) -> None:
        books = [line(), line(_source_row=3), line(_source_row=4, invoice_id="B", net_amount="20000", vat_amount="4000")]
        result = audit(vat_books=books, vat_return=[ret(box1="5000", box6="22000")])
        self.assertEqual(amounts(result), ["600.00"])
        self.assertIn("the difference would be £800.00", result["findings"][0]["calculation"])
        self.assertNotIn("loaded twice", str(result["findings"]))

    def test_a_bonus_on_a_second_payday(self) -> None:
        for recorded, together, apart in (("0", "£150.00 too little", "£87.45 too little"), ("100", "£50.00 too little", "£12.55 too much"), ("87.45", "£62.55 too little", "agrees with the records")):
            with self.subTest(recorded=recorded):
                rows = [{**pay(gross_pay=gross, employer_nic=nic, pay_date=day, _source_row=n), "period": ""}
                        for n, (day, gross, nic) in enumerate((("2026-07-10", "1000", recorded), ("2026-07-31", "3000", "387.45")), 2)]
                result = audit(payroll_register=rows)
                self.assertEqual((kinds(result), amounts(result)), (["uk_employer_ni_mismatch"], []))
                finding = result["findings"][0]
                self.assertEqual(finding["status"], "insufficient_evidence")
                self.assertIn(together, finding["calculation"])
                self.assertIn(apart, finding["calculation"])
        rows[0]["employer_nic"] = "150"
        self.assertEqual(kinds(audit(payroll_register=rows)), [])


class FifthReviewTests(unittest.TestCase):
    """Registration shown in another file, and files loaded again with small differences."""

    none = {"employment_allowance": "0", "statutory_pay_recovered": "0"}

    def test_registration_shown_in_another_file(self) -> None:
        sales = months("15000")
        for loaded in ({"vat_return": [ret(entity="Shop", own_vat_number=VAT)]}, {"vat_return": [ret(entity="Shop")]}, {"vat_books": [bought(entity="Shop", own_vat_number=VAT)]},
                       {"tax_summary": [{"_source_file": "ct.csv", "_source_row": 2, "entity": "Shop", "vat_registered": "yes", "currency": "GBP"}]}):
            with self.subTest(loaded=loaded):
                result = audit(revenue=sales, **loaded)
                self.assertEqual([kind for kind in kinds(result) if "registration" in kind], [])
                self.assertNotIn("Register for VAT", due(result))
                self.assertIn("uk_vat_registration_timing_not_checked: 'Shop' appears to be registered", limits(result))
        self.assertIn("uk_vat_registration_required", kinds(audit(revenue=sales, vat_return=[ret(entity="Kiosk", own_vat_number=VAT)])))
        for revenue, loaded in (([{**row, "vat_number": VAT} for row in sales], {}), (sales, {"vat_books": [line(entity="Shop")]})):
            result = audit(revenue=revenue, **loaded)
            self.assertEqual([(f["kind"], f["severity"]) for f in result["findings"]], [("uk_vat_registration_unclear", "medium")])
            self.assertNotIn("Register for VAT", due(result))

    def test_sales_loaded_again_do_not_cross_the_limit(self) -> None:
        sales = months("7400")
        corrected = [{**row, "amount": "7900"} if number == 4 else row for number, row in enumerate(sales)]
        for copy in (corrected, [{**row, "amount": "7,400.00"} for row in sales], [{**row, "period": f"{row['period'][5:]}/{row['period'][:4]}"} for row in sales], [{**row, "uploaded_by": "x"} for row in sales]):
            result = audit(revenue=[*sales, *copy])
            self.assertEqual([(f["kind"], f["severity"]) for f in result["findings"]], [("uk_vat_registration_unclear", "low")])
        self.assertIn("(amount 7400 / 7900)", audit(revenue=[*sales, *corrected])["findings"][0]["calculation"])

    def test_payroll_loaded_again(self) -> None:
        payroll = [pay(employee_id=f"E{n}", _source_row=n, period=month, pay_date=f"{month}-29") for month in ("2026-05", "2026-06") for n in range(1, 6)]
        paid = [remit("3593.05", period=month, _source_row=n, **self.none) for n, month in enumerate(("2026-05", "2026-06"), 2)]
        copy = [{**row, "_source_row": row["_source_row"] + 50, "gross_pay": "2,500.00", "pay_date": "/".join(reversed(row["pay_date"].split("-")))} for row in payroll]
        same = audit(payroll_register=[*payroll, *copy], rti_remittances=paid)
        self.assertEqual((len(same["findings"]), amounts(same)), (1, []))
        low_question(self, same, "pay.csv")
        copy[2].update(gross_pay="2600", employer_nic="327.45")
        changed = audit(payroll_register=[*payroll, *copy], rti_remittances=paid)
        self.assertEqual((len(changed["findings"]), amounts(changed)), (1, []))
        self.assertIn("pay.csv row 3 and pay.csv row 53 (gross_pay 2500 / 2600; employer_nic 312.45 / 327.45)", low_question(self, changed, "pay.csv")["calculation"])
        self.assertIn("uk_second_version: 1", limits(changed))

    def test_all_payments_repeated_show_the_possible_overpayment(self) -> None:
        payroll = [pay(), pay(period="2026-06", pay_date="2026-06-30", _source_row=3)]
        paid = [remit("718.61", **self.none), remit("718.61", period="2026-06", _source_row=3, **self.none)]
        question = low_question(self, audit(payroll_register=payroll, rti_remittances=again(paid)), "hmrc.csv")
        self.assertIn("£1,437.22 was overpaid: HMRC", question["calculation"])
        self.assertIn("1,437.22", _build_title(question, "F1"))

class NumberedLineTests(unittest.TestCase):
    """Lines told apart only by a list number are separate, unless the file was loaded again."""

    NAMES = ("id", "sr_no", "serial_number", "source_invoice_no")

    def test_two_equal_sales_are_both_counted(self) -> None:
        for name in self.NAMES:
            with self.subTest(name=name):
                books = [line(invoice_id="", **{name: "1"}), line(invoice_id="", _source_row=3, **{name: "2"})]
                self.assertEqual(amounts(audit(vat_books=books, vat_return=[ret()])), ["200.00"])

    def test_a_shared_invoice_number_or_a_second_load_is_still_a_copy(self) -> None:
        self.assertEqual(amounts(audit(vat_books=[line(sr_no="1"), line(_source_row=3, sr_no="2")], vat_return=[ret()])), [])
        rows = [line(invoice_id="", net_amount=str(n * 100), vat_amount=str(n * 20), sr_no=str(load * 4 + n), _source_row=load * 4 + n) for load in (0, 1) for n in range(1, 5)]
        self.assertEqual(amounts(audit(vat_books=rows, vat_return=[ret()])), [])


if __name__ == "__main__":
    unittest.main()
