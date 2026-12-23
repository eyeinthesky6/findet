"""US federal rules: exact limits, dates and missing evidence. All records are invented."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from checks.statutory_common import rule_on  # noqa: E402
from checks.us_statutory import _tax_class, is_valid_us_ein, load_us_rules, next_business_day  # noqa: E402
from checks.us_statutory import check_us_statutory_audit as audit  # noqa: E402
from finmath import FinDataError  # noqa: E402
from triage import _build_title  # noqa: E402

EXCEPTION = "us_1099_threshold_exception"


def kinds(result: dict[str, Any]) -> list[str]:
    return [finding["kind"] for finding in result["findings"]]


def limits(result: dict[str, Any]) -> str:
    return " ".join(item["detail"] for item in result["coverage_limitations"])


def due_dates(result: dict[str, Any], name: str) -> list[str]:
    return [item["due_date"] for item in result["obligations"] if item["obligation"].startswith(name)]


def paid(amount: str, day: str = "2026-05-01", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "pay.csv", "_source_row": row, "vendor_id": "V1", "vendor_name": "Ana Diaz", "paid_amount": amount, "payment_date": day,
            "payment_method": "ACH", "service_type": "services", "currency": "USD", **fields}


def vendor(**fields: str) -> dict[str, Any]:
    return {"_source_file": "vendors.csv", "_source_row": 2, "vendor_id": "V1", "vendor_name": "Ana Diaz", "tax_classification": "Individual", "w9_on_file": "no",
            "currency": "USD", **fields}


def contractor(*payments: dict[str, Any], **fields: str) -> dict[str, Any]:
    return audit(vendors=[vendor(**fields)], vendor_payments=list(payments))


def wage(ss: str, medicare: str | None = None, day: str = "2026-03-13", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "payroll.csv", "_source_row": row, "employee_id": "E1", "pay_date": day, "social_security_wages": ss,
            "medicare_wages": ss if medicare is None else medicare, "currency": "USD", **fields}


def quarter(period: str = "2026-Q1", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "payroll.csv", "_source_row": row, "period": period, "federal_tax": "1000", "employee_fica": "500", "employer_fica": "500", "currency": "USD", **fields}


def deposit(amount: str, period: str = "2026-Q1", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "eftps.csv", "_source_row": row, "period": period, "paid_amount": amount, "currency": "USD", **fields}


def form_941(total: str, period: str = "2026-Q1", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "941.csv", "_source_row": row, "period": period, "total_tax": total, "currency": "USD", **fields}


def book(tax: str, state: str = "CA", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "books.csv", "_source_row": row, "state": state, "sales_tax_collected": tax, "currency": "USD", **fields}


def filed(tax: str, state: str = "CA", row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "returns.csv", "_source_row": row, "state": state, "tax_reported": tax, "currency": "USD", **fields}


def corporation(**fields: str) -> dict[str, Any]:
    return audit(tax_summary=[{"_source_file": "tax.csv", "_source_row": 2, "entity": "Acme Inc", "tax_classification": "C corporation", "taxable_income": "100000",
                               "tax_provision": "21000", "tax_year_start": "2026-01-01", "tax_year_end": "2026-12-31", "currency": "USD", **fields}])


def trip(miles: str, day: str, row: int = 2, **fields: str) -> dict[str, Any]:
    return {"_source_file": "trips.csv", "_source_row": row, "trip_date": day, "miles": miles, "trip_type": "business", "currency": "USD", **fields}


class RulesFileTests(unittest.TestCase):
    def test_every_dated_rule_names_its_source_and_evidence(self) -> None:
        rules = load_us_rules()
        groups = [value for value in rules.values() if isinstance(value, dict) and all(isinstance(rows, list) for rows in value.values())]
        dated = [rows for group in groups for rows in group.values()]
        self.assertGreater(len(dated), 15)
        for rows in dated:
            for row in rows:
                date.fromisoformat(row["effective_from"])
                self.assertIn(row["source_url"].split("/")[2], {"www.irs.gov", "www.dol.gov"})
                for url in row.get("source_urls", []):
                    self.assertIn(url.split("/")[2], {"www.irs.gov", "www.dol.gov", "www.opm.gov"})
                self.assertIn(row["evidence_basis"], rules["evidence_basis_values"])
                self.assertTrue(row["citation"])
                self.assertIs(rule_on(rows, date.fromisoformat(row["effective_from"])), row)
        self.assertEqual(rules["review_status"], "unvalidated_pending_practitioner_review")

    def test_result_names_status_and_open_areas(self) -> None:
        result = audit()
        self.assertEqual(result["review_status"], "unvalidated_pending_practitioner_review")
        self.assertIn("state", " ".join(result["not_covered"]).lower())
        self.assertTrue(result["upcoming_rules"])


class TaxNumberTests(unittest.TestCase):
    def test_prefix_list(self) -> None:
        good = {*range(1, 7), *range(10, 17), *range(20, 28), *range(30, 49), *range(50, 69), *range(71, 78), *range(80, 89), *range(90, 96), 98, 99}
        for prefix in range(100):
            self.assertEqual(is_valid_us_ein(f"{prefix:02d}-1234567"), prefix in good, prefix)
        self.assertTrue(is_valid_us_ein("123456789"))
        for bad in ("12-345678", "123-45-6789", "", "12-34567890"):
            self.assertFalse(is_valid_us_ein(bad))

    def test_personal_numbers_are_not_called_invalid_and_never_shown(self) -> None:
        for fields in ({"tin": "073-45-6789"}, {"ein": "073-45-6789"}, {"tin": "073456789", "tin_type": "SSN"}, {"tin": "***-**-6789"}):
            result = contractor(paid("5000"), **fields)
            self.assertNotIn("us_invalid_ein", kinds(result), fields)
            self.assertNotIn("073-45", json.dumps(result))
            self.assertNotIn("073456789", json.dumps(result))
        untyped = audit(vendors=[vendor(tin="073456789")])
        self.assertEqual(kinds(untyped), [])
        self.assertIn("us_tax_number_type_unknown: 1", limits(untyped))
        self.assertNotIn("073456789", json.dumps(untyped))

    def test_one_bad_number_is_one_finding_with_all_rows(self) -> None:
        result = audit(vendors=[vendor(ein="96-1234567"), {**vendor(ein="96-1234567", vendor_id="V2"), "_source_row": 3}, vendor(ein="12-34567")])
        self.assertEqual(kinds(result), ["us_invalid_ein", "us_invalid_ein"])
        self.assertEqual([c["row"] for c in result["findings"][0]["citations"]], [2, 3])

    def test_tax_classification_labels(self) -> None:
        cases = {"LLC taxed as C corporation": "c", "LLC (S Corp)": "s", "LLC - C": "c", "LLC taxed as a corporation": "corporation", "LLC taxed as C or S corporation": "corporation",
                 "Inc.": "corporation", "S Corporation": "s", "C-Corp": "c", "LLC": "llc", "LLC - P": "other", "Single-member LLC": "other", "Sole proprietor": "other",
                 "LLC, not a corporation": "unknown", "non-corporate": "unknown", "Foreign corporation": "foreign", "W-8BEN": "foreign", "": "blank", "N/A": "blank", "agency": "unknown"}
        for label, expected in cases.items():
            self.assertEqual(_tax_class(label), expected, label)


class PaymentThresholdTests(unittest.TestCase):
    def test_exact_threshold_in_each_year(self) -> None:
        for amount, day, flagged in (("599.99", "2025-12-31", False), ("600", "2025-12-31", True), ("1999.99", "2026-01-01", False), ("2000", "2026-01-01", True),
                                     ("2000", "2026-12-31", True), ("2099.99", "2027-01-01", False), ("2100", "2027-01-01", True), ("700", "2026-05-01", False)):
            with self.subTest(amount=amount, day=day):
                self.assertEqual(kinds(contractor(paid(amount, day))), [EXCEPTION] if flagged else [])

    def test_a_year_outside_the_file_is_reported(self) -> None:
        result = contractor(paid("9000", "2028-01-01"))
        self.assertEqual(kinds(result), [])
        self.assertIn("us_1099_year_not_covered: 1", limits(result))

    def test_years_and_payers_are_not_added_together(self) -> None:
        self.assertEqual(kinds(contractor(paid("400", "2025-12-01"), paid("400", "2026-01-05", 3))), [])
        self.assertEqual(kinds(contractor(paid("1500", entity="A"), paid("1500", row=3, entity="B"))), [])
        two = audit(vendor_payments=[paid("2000", entity="A", tax_classification="Individual"), paid("1000", row=3, entity="B", tax_classification="Individual")])
        self.assertEqual([f["entity"] for f in two["findings"]], ["A"])

    def test_each_kind_of_payment_has_its_own_limit(self) -> None:
        cases = (("rent", "1999.99", False), ("rent", "2000", True), ("royalties", "9.99", False), ("royalties", "10", True),
                 ("attorney gross proceeds", "599.99", False), ("attorney gross proceeds", "600", True), ("legal", "600", False), ("legal", "2000", True),
                 ("merchandise", "9000", False))
        for kind, amount, flagged in cases:
            with self.subTest(kind=kind, amount=amount):
                self.assertEqual(kinds(contractor(paid(amount, service_type=kind))), [EXCEPTION] if flagged else [])
        self.assertEqual(kinds(contractor(paid("1500"), paid("1500", row=3, service_type="rent"))), [])

    def test_card_payments_and_corporations(self) -> None:
        for method in ("credit card", "Debit Card", "PayPal", "third-party network"):
            self.assertEqual(kinds(contractor(paid("5000", payment_method=method))), [], method)
        for label in ("C corporation", "S-Corp", "LLC taxed as C corporation", "Inc"):
            self.assertEqual(kinds(contractor(paid("5000"), tax_classification=label)), [], label)
            for service in ("legal", "medical", "attorney gross proceeds"):
                self.assertEqual(kinds(contractor(paid("5000", service_type=service), tax_classification=label)), [EXCEPTION], (label, service))
        unknown = contractor(paid("5000", service_type=""), tax_classification="C corporation")
        self.assertIn("us_1099_corporation_type_unknown: 1", limits(unknown))

    def test_unknown_labels_are_reported_and_left_out(self) -> None:
        for fields, code in (({"service_type": "misc stuff"}, "payment_type_not_recognised"), ({"payment_method": "barter"}, "payment_method_not_recognised")):
            result = contractor({**paid("5000"), **fields})
            self.assertEqual(kinds(result), [])
            self.assertIn(f"us_1099_{code}: 1", limits(result))
        self.assertIn("us_1099_classification_not_recognised", limits(contractor(paid("5000"), tax_classification="agency")))
        self.assertIn("us_1099_foreign_payee", limits(contractor(paid("5000"), tax_classification="W-8BEN")))

    def test_blank_labels_leave_the_answer_open(self) -> None:
        for payment, fields in ((paid("5000", payment_method=""), {}), (paid("5000", service_type=""), {}), (paid("5000"), {"tax_classification": "LLC"}), (paid("5000"), {"tax_classification": ""})):
            finding = contractor(payment, **fields)["findings"][0]
            self.assertEqual(finding["status"], "insufficient_evidence")
            self.assertNotIn("excess_amount", finding)
            self.assertIn("depends on", finding["calculation"])
        clear = contractor(paid("2000"), paid("100", row=3, payment_method=""))["findings"][0]
        self.assertNotIn("status", clear)

    def test_missing_amounts_and_dates_are_reported(self) -> None:
        result = contractor(paid(""), paid("abc", row=3), paid("5000", "", 4), paid("5000", "05/01/2026", 5))
        self.assertEqual(kinds(result), [])
        for text in ("us_1099_amount_unknown: 2", "us_amount_unreadable: 1", "us_1099_payment_date_unknown: 2", "us_date_unreadable: 1", "--date-format"):
            self.assertIn(text, limits(result))
        self.assertEqual(kinds(contractor(paid("5000", "", payment_year="2026"))), [EXCEPTION])
        self.assertIn("us_amount_too_large: 1", limits(contractor(paid("1e30"))))
        self.assertIn("us_1099_payment_date_unknown", limits(contractor(paid("5000", "", invoice_date="2026-05-01"))))

    def test_month_first_dates_need_the_format(self) -> None:
        result = audit(vendors=[vendor()], vendor_payments=[paid("5000", "01/02/2026")], date_format="%m/%d/%Y")
        self.assertEqual(result["findings"][0]["tax_year"], 2026)

    def test_reversals_are_deducted_and_disclosed(self) -> None:
        for back in (paid("-300", row=3), paid("300", row=3, record_type="credit_note")):
            result = contractor(paid("2100"), back)
            self.assertEqual(kinds(result), [])
            self.assertIn("us_1099_reversals_decide", limits(result))
        result = contractor(paid("2500"), paid("-300", row=3))
        # The payment itself is not money at risk. The amount is the tax that perhaps had to be held back: 24% of 2,200.
        self.assertEqual((result["findings"][0]["total_paid"], result["findings"][0]["excess_amount"]), ("2200.00", "528.00"))
        self.assertIn("us_1099_reversals_netted: 1", limits(result))
        self.assertIn("us_1099_void_payments", limits(contractor(paid("5000", status="void"))))

    def test_a_file_loaded_twice_does_not_prove_the_threshold(self) -> None:
        finding = contractor(paid("1000"), paid("1000", row=9))["findings"][0]
        self.assertEqual(finding["status"], "insufficient_evidence")

    def test_backup_withholding(self) -> None:
        finding = contractor(paid("2000"))["findings"][0]
        self.assertEqual(finding["possible_backup_withholding"], "480.00")
        self.assertIn("not tax due", finding["calculation"])
        self.assertEqual(contractor(paid("2000", backup_withheld="80"))["findings"][0]["possible_backup_withholding"], "400.00")
        self.assertNotIn("possible_backup_withholding", contractor(paid("2000"), tin="123-45-6789")["findings"][0])
        self.assertEqual(kinds(contractor(paid("50", backup_withheld="12"))), [EXCEPTION])
        self.assertNotIn("possible_backup_withholding", contractor(paid("50", backup_withheld="12"))["findings"][0])
        self.assertIn("us_1099_withheld_on_excluded_payment", limits(contractor(paid("50", backup_withheld="12", payment_method="card"))))

    def test_records_that_are_complete_give_dates_and_no_finding(self) -> None:
        result = contractor(paid("5000", "2025-06-01"), w9_on_file="yes", tin="123-45-6789", form_1099_filed="yes")
        self.assertEqual(kinds(result), [])
        self.assertEqual(due_dates(result, "Form 1099-NEC"), ["2026-02-02"])
        result = contractor(paid("5000"), w9_on_file="yes", tin="123-45-6789")
        self.assertIn("us_1099_filing_status_unknown", limits(result))
        self.assertEqual(due_dates(result, "Form 1099-NEC"), ["2027-02-01"])
        rent = contractor(paid("5000", service_type="rent"), w9_on_file="yes", tin="123-45-6789", form_1099_filed="no")
        self.assertEqual(kinds(rent), [EXCEPTION])
        self.assertEqual(due_dates(rent, "Form 1099-MISC"), ["2027-02-01", "2027-03-01", "2027-03-31"])

    def test_payee_identity(self) -> None:
        suffixes = audit(vendor_payments=[paid("1500", vendor_id="", vendor_name="Solo LLC"), paid("1500", row=3, vendor_id="", vendor_name="Solo Inc")])
        self.assertEqual(kinds(suffixes), [])
        shared = audit(vendors=[vendor(tin="123-45-6789"), vendor(vendor_id="V2", vendor_name="A Diaz", tin="123-45-6789")],
                       vendor_payments=[paid("1500"), paid("1500", row=3, vendor_id="V2", vendor_name="A Diaz")])
        self.assertIn("us_1099_same_tax_number", limits(shared))
        clash = audit(vendors=[vendor(), vendor(tax_classification="C corporation")], vendor_payments=[paid("5000"), paid("10", row=3)])
        self.assertIn("us_1099_payee_details_conflict: 1", limits(clash))
        self.assertEqual(clash["findings"][0]["status"], "insufficient_evidence")
        self.assertIn("us_1099_payee_unknown", limits(audit(vendor_payments=[paid("5000", vendor_id="", vendor_name="")])))

    def test_a_blank_company_is_not_guessed(self) -> None:
        result = audit(vendor_payments=[paid("10", entity="A"), paid("10", row=3, entity="B"), paid("9000", row=4)])
        self.assertEqual(kinds(result), [])
        self.assertIn("us_company_unknown: 1", limits(result))


class SalesTaxTests(unittest.TestCase):
    def test_missing_figures_are_not_zero(self) -> None:
        for books, returns in (([book("500")], [filed("")]), ([book("")], [filed("500")]), ([book("500"), book("", row=3)], [filed("900")])):
            result = audit(sales_tax_books=books, sales_tax_returns=returns)
            self.assertEqual(kinds(result), [])
            self.assertIn("us_sales_tax_amount_unknown", limits(result))

    def test_several_returns_and_missing_states(self) -> None:
        self.assertEqual(kinds(audit(sales_tax_books=[book("500")], sales_tax_returns=[filed("250"), filed("250", row=3)])), [])
        repeated = audit(sales_tax_books=[book("500")], sales_tax_returns=[filed("500"), filed("450", row=3)])
        self.assertEqual(kinds(repeated), [])
        self.assertIn("us_sales_tax_return_repeated", limits(repeated))
        missing = audit(sales_tax_books=[book("500")], sales_tax_returns=[filed("10", "TX")])
        self.assertEqual(kinds(missing), [])
        self.assertIn("us_sales_tax_return_missing: no return for CA", limits(missing))
        self.assertIn("us_sales_tax_books_missing: no book rows for TX", limits(missing))

    def test_scope_credit_notes_and_state_names(self) -> None:
        books = [book("500", period="2026-01"), book("700", row=3, period="Feb 2026"), book("100", row=4, period="2026-02", record_type="credit_note")]
        self.assertEqual(kinds(audit(sales_tax_books=books, sales_tax_returns=[filed("500", "California", period="2026-01"), filed("600", row=3, period="2026-02")])), [])
        two = audit(sales_tax_books=[book("500", entity="A"), book("100", row=3, entity="B")], sales_tax_returns=[filed("400", entity="A"), filed("200", row=3, entity="B")])
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in two["findings"]], [("A", "100.00"), ("B", "100.00")])
        self.assertEqual([c["file"] for c in two["findings"][0]["citations"]], ["returns.csv", "books.csv"])
        blank = audit(sales_tax_books=[book("500"), book("9", "TX", 3, entity="A"), book("9", "TX", 4, entity="B")], sales_tax_returns=[filed("1")])
        self.assertEqual(kinds(blank), [])
        self.assertIn("us_sales_tax_company_unknown", limits(blank))

    def test_rows_without_a_state(self) -> None:
        result = audit(sales_tax_books=[book("500"), book("100", "", 3)], sales_tax_returns=[filed("600")])
        self.assertEqual(kinds(result), [])
        self.assertIn("us_sales_tax_not_concluded", limits(result))
        result = audit(sales_tax_books=[book("500"), book("100", "Cali", 3)], sales_tax_returns=[filed("900")])
        self.assertEqual(result["findings"][0]["excess_amount"], "300.00")

    def test_states_are_routed_and_not_estimated(self) -> None:
        result = audit(sales_tax_books=[book("5", "OR")], payroll_register=[quarter(work_state="Washington")])
        self.assertEqual([(s["state"], s["status"], s["topics"]) for s in result["state_sources"]], [("OR", "not_checked", ["sales tax"]), ("WA", "not_checked", ["minimum wage", "state income tax"])])
        self.assertIn("oregon.gov", result["state_sources"][0]["sources"]["sales tax"])
        self.assertEqual(result["estimates"], [])

    def test_zero_tolerance_is_kept(self) -> None:
        result = audit(sales_tax_books=[book("500")], sales_tax_returns=[filed("500.50")], tolerance="0")
        self.assertEqual((result["parameters"]["tolerance"], kinds(result)), ("0", ["us_sales_tax_mismatch"]))


class PayrollTaxTests(unittest.TestCase):
    def test_wage_base_by_year_of_payment(self) -> None:
        for year, base, most in (("2024", "168600", "10453.20"), ("2025", "176100", "10918.20"), ("2026", "184500", "11439.00"), ("2027", "192300", "11922.60")):
            row = wage(str(int(base) + 5000), "0", f"{year}-12-31", prior_ytd_social_security_wages="0", employee_social_security=most, employer_social_security=most)
            self.assertEqual(kinds(audit(payroll_register=[row])), [], year)
            row["employee_social_security"] = str(float(most) + 1.50)
            self.assertEqual([f["excess_amount"] for f in audit(payroll_register=[row])["findings"]], ["1.50"], year)
        for day in ("2023-12-31", "2028-01-01"):
            self.assertIn("Social Security and Medicare rules in this pack", limits(audit(payroll_register=[wage("1000", day=day, employee_social_security="1")])))

    def test_pay_that_crosses_the_base(self) -> None:
        row = wage("1000", prior_ytd_social_security_wages="184000", prior_ytd_medicare_wages="184000",
                   social_security_withheld="31", employer_social_security="31", medicare_withheld="14.50", employer_medicare="14.50")
        self.assertEqual(kinds(audit(payroll_register=[row], tolerance="0")), [])
        self.assertEqual(kinds(audit(payroll_register=[{**row, "social_security_withheld": "62"}])), ["us_fica_mismatch"])

    def test_running_total_uses_earlier_rows_in_date_order(self) -> None:
        late = wage("10000", "0", "2026-12-15", 2, employee_social_security="279")
        early = wage("180000", "0", "2026-06-15", 3, employee_social_security="11160")
        self.assertEqual(kinds(audit(payroll_register=[late, early])), [])
        next_year = wage("10000", "0", "2027-01-04", 4, employee_social_security="620", period="2026-12")
        result = audit(payroll_register=[late, early, next_year])
        self.assertEqual(kinds(result), [])
        self.assertIn("us_payroll_quarter_from_pay_date", limits(result))

    def test_additional_medicare(self) -> None:
        for wages, prior, due in (("200000", "0", "0"), ("3000", "199000", "18"), ("3000", "250000", "27")):
            medicare = str(int(wages) * 145 / 10000)
            row = wage("0", wages, prior_ytd_medicare_wages=prior, medicare_withheld=medicare, employer_medicare=medicare, additional_medicare_withheld=due)
            self.assertEqual(kinds(audit(payroll_register=[row], tolerance="0")), [], wages)
        row = wage("0", "3000", prior_ytd_medicare_wages="199000", medicare_withheld="43.50", employer_medicare="43.50")
        finding = audit(payroll_register=[row])["findings"][0]
        self.assertEqual(finding["excess_amount"], "18.00")
        self.assertIn("no employer share", finding["calculation"])
        # The limit is per employer: two companies do not add up.
        rows = [wage("0", "150000", row=i, entity=name, employee_medicare="2175") for i, name in ((2, "A"), (3, "B"))]
        self.assertEqual(kinds(audit(payroll_register=rows)), [])

    def test_missing_wages_stop_the_running_total(self) -> None:
        rows = [wage("100000", "0", "2026-01-15", 2, employee_social_security="6200"), wage("", "0", "2026-02-15", 3, employee_social_security="1"),
                wage("100000", "0", "2026-03-15", 4, employee_social_security="6200")]
        result = audit(payroll_register=rows)
        self.assertEqual(kinds(result), [])
        self.assertIn("us_payroll_wages_unknown: 2", limits(result))
        self.assertIn("us_payroll_not_tested_by_employee: 1", limits(audit(payroll_register=[quarter()])))

    def test_finding_cites_only_the_wrong_row(self) -> None:
        rows = [wage("1000", "0", f"2026-01-{day:02d}", day, employee_social_security="62" if day != 5 else "0") for day in range(2, 9)]
        finding = audit(payroll_register=rows)["findings"][0]
        self.assertEqual([c["row"] for c in finding["citations"]], [5])
        self.assertEqual(finding["excess_amount"], "62.00")

    def test_personal_number_used_as_employee_id_is_hidden(self) -> None:
        result = audit(payroll_register=[wage("1000", "0", employee_id="123-45-6789", employee_social_security="0", prior_ytd_social_security_wages="0")])
        self.assertEqual(result["findings"][0]["employee_id"], "***-**-6789")
        self.assertNotIn("123-45", json.dumps(result))

    def test_unemployment_tax(self) -> None:
        def run(people: int, credit: str) -> dict[str, Any]:
            return audit(payroll_register=[wage("8000", day="2026-02-13", row=i, employee_id=f"E{i}", futa_wages="8000", full_state_credit_confirmed=credit) for i in range(2, people + 2)])
        eleven, twelve = run(11, "yes"), run(12, "yes")
        self.assertEqual(eleven["estimates"][0]["after_full_state_credit"], "462.00")
        self.assertEqual(due_dates(eleven, "Federal unemployment tax deposit"), [])
        self.assertEqual(twelve["estimates"][0]["after_full_state_credit"], "504.00")
        self.assertEqual(due_dates(twelve, "Federal unemployment tax deposit"), ["2026-04-30"])
        self.assertEqual(due_dates(twelve, "Form 940"), ["2027-02-01"])
        unconfirmed = run(1, "")
        self.assertEqual((unconfirmed["estimates"][0]["before_state_credit"], unconfirmed["estimates"][0]["after_full_state_credit"]), ("420.00", None))
        self.assertIn("us_futa_credit_not_confirmed", limits(unconfirmed))

    def test_unemployment_tax_shown_on_the_register(self) -> None:
        for shown, credit, flagged in (("42", "yes", False), ("420", "yes", True), ("42", "", False), ("420", "", False), ("200", "", False), ("500", "", True), ("0", "", True)):
            row = wage("9000", futa_wages="9000", futa_tax=shown, full_state_credit_confirmed=credit, prior_ytd_futa_wages="0")
            self.assertEqual("us_futa_mismatch" in kinds(audit(payroll_register=[row])), flagged, (shown, credit))
        after = wage("9000", futa_wages="9000", prior_ytd_futa_wages="7000", futa_tax="0")
        self.assertEqual(kinds(audit(payroll_register=[after])), [])
        exact = [wage("1", row=i, employee_id=f"E{i}", futa_wages=pay, day="2026-02-02") for i, pay in ((2, "7000"), (3, "1333.33"))]
        self.assertIn("us_futa_deposit_exact_limit", limits(audit(payroll_register=exact)))


class Form941Tests(unittest.TestCase):
    def test_missing_part_is_not_zero(self) -> None:
        for name in ("federal_tax", "employee_fica", "employer_fica"):
            result = audit(payroll_register=[{**quarter(), name: ""}], form_941_payments=[deposit("2000")])
            self.assertEqual(kinds(result), [])
            self.assertIn("us_payroll_941_amount_unknown", limits(result))
        self.assertIn("us_payroll_941_amount_unknown", limits(audit(payroll_register=[quarter()], form_941_payments=[deposit("")])))

    def test_quarters_and_companies(self) -> None:
        result = audit(payroll_register=[quarter()], form_941_payments=[deposit("200", "2026-Q2")])
        self.assertEqual(kinds(result), [])
        self.assertIn("no deposit rows were loaded for 2026-Q1", limits(result))
        self.assertIn("no payroll rows were loaded for 2026-Q2", limits(result))
        months = [quarter("2026-01"), quarter("Feb 2026", 3)]
        self.assertEqual(kinds(audit(payroll_register=months, form_941_payments=[deposit("4000", "Q1 2026")])), [])
        both = audit(payroll_register=[quarter(entity="A"), quarter(row=3, entity="B")], form_941_payments=[deposit("1500", entity="A"), deposit("2500", row=3, entity="B")])
        self.assertEqual([(f["entity"], f["excess_amount"]) for f in both["findings"]], [("A", "500.00"), ("B", "500.00")])

    def test_one_shortfall_is_counted_once(self) -> None:
        result = audit(payroll_register=[quarter()], form_941_payments=[deposit("2500")], form_941_returns=[form_941("2500")])
        self.assertEqual([f.get("excess_amount") for f in result["findings"]], ["500.00", None])
        self.assertEqual(result["findings"][1]["amount_counted_in"], result["findings"][0]["id"])
        # The register is short by the tax the wages imply, and the deposits were right.
        row = wage("10000", employee_social_security="620", employer_social_security="0", employee_medicare="145", employer_medicare="145", federal_tax="1000")
        result = audit(payroll_register=[row], form_941_payments=[deposit("2530")])
        self.assertEqual([(f["kind"], f.get("excess_amount")) for f in result["findings"]], [("us_fica_mismatch", "620.00"), ("us_payroll_941_mismatch", None)])

    def test_return_against_deposits_and_repeated_returns(self) -> None:
        self.assertEqual(kinds(audit(form_941_returns=[form_941("2000")], form_941_payments=[deposit("1500")])), ["us_payroll_941_mismatch"])
        self.assertEqual(kinds(audit(payroll_register=[quarter()], form_941_returns=[form_941("2000"), form_941("2000", row=3)])), [])
        self.assertIn("us_form_941_repeated", limits(audit(payroll_register=[quarter()], form_941_returns=[form_941("2000"), form_941("2100", row=3)])))

    def test_due_dates_and_late_filing(self) -> None:
        for period, due, later in (("2026-Q1", "2026-04-30", "2026-05-11"), ("2026-Q2", "2026-07-31", "2026-08-10"), ("2026-Q3", "2026-11-02", "2026-11-10"), ("2026-Q4", "2027-02-01", "2027-02-10")):
            item = audit(form_941_returns=[form_941("1", period)])["obligations"][0]
            self.assertEqual((item["due_date"], item["due_date_if_all_deposits_on_time"]), (due, later))
            self.assertIn("holiday", item["date_note"])
        for day, on_time, expected, text in (("2026-11-02", "", [], ""), ("2026-11-03", "", [], "us_form_941_late_unless_deposits_on_time"), ("2026-11-03", "no", ["us_form_941_filed_late"], ""),
                                             ("2026-11-10", "yes", [], ""), ("2026-11-11", "yes", ["us_form_941_filed_late"], ""), ("", "", [], "us_form_941_filing_date_unknown")):
            result = audit(form_941_returns=[form_941("1", "2026-Q3", filed_date=day, all_deposits_on_time=on_time)])
            self.assertEqual(kinds(result), expected, (day, on_time))
            self.assertIn(text, limits(result))
        joined = audit(payroll_register=[quarter()], form_941_returns=[form_941("2000", entity="Acme")])
        self.assertEqual(len(due_dates(joined, "Form 941")), 1)


class CorporateTaxTests(unittest.TestCase):
    def test_estimate_and_gap(self) -> None:
        self.assertEqual(kinds(corporation()), [])
        self.assertEqual(corporation()["estimates"][0]["amount"], "21000.00")
        self.assertEqual(corporation(tax_provision="0")["findings"][0]["excess_amount"], "21000.00")
        self.assertEqual(corporation(taxable_income="-5000", tax_provision="0")["estimates"][0]["amount"], "0.00")

    def test_only_a_c_corporation_is_estimated(self) -> None:
        for label in ("S corporation", "Partnership", "LLC", "Corporation", "", "agency"):
            result = corporation(tax_classification=label)
            self.assertEqual((kinds(result), result["estimates"], result["obligations"]), ([], [], []), label)
            self.assertIn("us_corporate_tax_not_calculated", limits(result))

    def test_missing_figures(self) -> None:
        result = corporation(taxable_income="", net_profit="100000")
        self.assertEqual((kinds(result), result["estimates"]), ([], []))
        self.assertIn("Book profit is not taxable income", limits(result))
        self.assertIn("us_corporate_estimated_tax_unknown", limits(result))
        self.assertIn("us_corporate_tax_provision_unknown", limits(corporation(tax_provision="")))
        self.assertIn("us_corporate_tax_year_unknown", limits(corporation(tax_year_start="", tax_year_end="")))
        self.assertIn("us_corporate_tax_year_not_covered", limits(corporation(tax_year_start="2017-12-31", tax_year_end="")))
        self.assertEqual(corporation(tax_year_start="2018-01-01", tax_year_end="2018-12-31")["estimates"][0]["amount"], "21000.00")

    def test_payment_dates(self) -> None:
        payment = "Federal corporate estimated tax"
        self.assertEqual(due_dates(corporation(), payment), ["2026-04-15", "2026-06-15", "2026-09-15", "2026-12-15"])
        self.assertEqual(due_dates(corporation(), "Federal corporate income tax return"), ["2027-04-15"])
        june = corporation(tax_year_start="2026-07-01", tax_year_end="2027-06-30")
        self.assertEqual(due_dates(june, payment), ["2026-10-15", "2026-12-15", "2027-03-15", "2027-06-15"])
        self.assertEqual(len(due_dates(corporation(expected_tax="500"), payment)), 4)
        self.assertEqual(due_dates(corporation(expected_tax="499.99"), payment), [])
        short = corporation(tax_year_start="2026-03-10")
        self.assertEqual(due_dates(short, payment), [])
        self.assertIn("us_corporate_estimated_tax_dates_not_calculated", limits(short))


class WageAndMileageTests(unittest.TestCase):
    def test_federal_floor(self) -> None:
        def run(hours: str, pay: str, **fields: str) -> dict[str, Any]:
            return audit(payroll_register=[{"_source_file": "p.csv", "_source_row": 2, "employee_id": "E1", "hours_worked": hours, "gross_pay": pay, "workweek_end": "2026-03-07", "currency": "USD", **fields}])
        self.assertEqual(kinds(run("40", "290")), [])
        self.assertIn("us_minimum_wage_state_not_checked", limits(run("40", "290")))
        self.assertEqual(run("40", "289.60")["findings"][0]["excess_amount"], "0.40")
        self.assertEqual(kinds(run("40", "100", exempt="yes")), [])
        self.assertEqual(kinds(run("40", "100", tipped="yes", tips="190")), [])
        self.assertEqual(kinds(run("40", "100", tipped="yes", tips="189")), ["us_federal_minimum_wage_shortfall"])
        self.assertEqual(kinds(run("40", "85", tipped="yes", tips="900")), ["us_federal_minimum_wage_shortfall"])
        self.assertIn("us_minimum_wage_tips_unknown", limits(run("40", "100", tipped="yes")))
        for hours, pay in (("40", ""), ("0", "100"), ("x", "100")):
            self.assertEqual(kinds(run(hours, pay)), [])
            self.assertIn("us_minimum_wage_figures_unknown", limits(run(hours, pay)))
        self.assertIn("us_minimum_wage_hours_unknown", limits(run("", "100")))

    def test_two_lines_of_one_week_are_one_week(self) -> None:
        rows = [{"employee_id": "E1", "hours_worked": hours, "gross_pay": pay, "workweek_end": "2026-03-07", "currency": "USD"} for hours, pay in (("20", "100"), ("20", "200"))]
        self.assertEqual(kinds(audit(payroll_register=rows)), [])

    def test_mileage_rate_follows_the_trip_date(self) -> None:
        for day, amount in (("2024-12-31", "67.00"), ("2025-01-01", "70.00"), ("2026-06-30", "72.50"), ("2026-07-01", "76.00")):
            self.assertEqual(audit(mileage=[trip("100", day)])["estimates"][0]["amount"], amount)
        self.assertEqual(len(audit(mileage=[trip("100", "2026-06-30"), trip("100", "2026-07-01", 3)])["estimates"]), 2)
        result = audit(mileage=[trip("100", "2027-01-01")])
        self.assertEqual(result["estimates"], [])
        self.assertIn("us_mileage_rate_not_loaded: 1", limits(result))

    def test_mileage_claims_and_gaps(self) -> None:
        result = audit(mileage=[trip("100", "2026-06-30", claimed_amount="76"), trip("10", "2026-06-29", 3, claimed_amount="7.25")])
        self.assertEqual((result["findings"][0]["excess_amount"], [c["row"] for c in result["findings"][0]["citations"]]), ("3.50", [2]))
        for row, code in ((trip("", "2026-06-30"), "figures_unknown"), (trip("5", ""), "figures_unknown"), (trip("5", "2026-06-30", trip_type="commuting"), "not_business"),
                          (trip("5", "2026-06-30", trip_type=""), "purpose_unknown"), (trip("5", "2026-06-30"), "claim_unknown")):
            self.assertIn(f"us_mileage_{code}: 1", limits(audit(mileage=[row])))


class InterfaceTests(unittest.TestCase):
    def test_other_currency_is_refused(self) -> None:
        with self.assertRaises(FinDataError):
            audit(vendor_payments=[paid("5000", currency="CAD")])

    def test_titles_and_evidence(self) -> None:
        result = audit(vendors=[vendor(ein="96-1234567")], vendor_payments=[paid("5000")], tax_summary=corporation_rows(), mileage=[trip("100", "2026-06-30", claimed_amount="90")],
                       payroll_register=[wage("9000", employee_social_security="0", futa_wages="9000", futa_tax="0", hours_worked="40", gross_pay="100",
                                              prior_ytd_social_security_wages="0", prior_ytd_futa_wages="0")],
                       form_941_returns=[form_941("1", filed_date="2026-08-01")])
        self.assertGreaterEqual(len(set(kinds(result))), 7)
        for finding in result["findings"]:
            self.assertTrue(finding["citations"], finding["kind"])
            self.assertNotIn(finding["kind"], _build_title(finding, finding["id"]))
            self.assertEqual(finding["review_status"], "unvalidated_pending_practitioner_review")

    def test_command_reads_the_new_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            files = {"mileage": [trip("100", "07/01/2026")], "tax-summary": [{**corporation_rows()[0], "tax_year_start": "01/01/2026", "tax_year_end": "12/31/2026"}],
                     "form-941-returns": [form_941("1", filed_date="04/30/2026")], "vendor-payments": [paid("5000", "05/01/2026")]}
            command = [sys.executable, str(ROOT / "scripts" / "verify_checks.py"), "us-audit", "--date-format", "%m/%d/%Y"]
            for name, rows in files.items():
                source = Path(tmp) / f"{name}.json"
                source.write_text(json.dumps(rows), encoding="utf-8")
                command += [f"--{name}", str(source)]
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
        self.assertEqual(sorted(kinds(result)), [EXCEPTION, "us_corporate_tax_provision_gap"])
        self.assertEqual({item["estimate"] for item in result["estimates"]}, {"Federal corporate income tax before credits", "Business mileage at the IRS standard rate"})
        self.assertNotIn("us_date_unreadable", limits(result))


def corporation_rows() -> list[dict[str, Any]]:
    return [{"_source_file": "tax.csv", "_source_row": 2, "entity": "Acme Inc", "tax_classification": "C corporation", "taxable_income": "100000", "tax_provision": "1",
             "tax_year_start": "2026-01-01", "tax_year_end": "2026-12-31", "currency": "USD"}]


def amounts(result: dict[str, Any], kind: str = "") -> list[str]:
    return [f["excess_amount"] for f in result["findings"] if f.get("excess_amount") and f["kind"].startswith(kind)]


class SecondReviewTests(unittest.TestCase):
    """One test for each problem found in the review of the three country packs, with the reviewer's figures."""

    def test_vendor_ids_that_lost_their_zeros_still_match(self) -> None:
        vendors = [vendor(vendor_id="001", vendor_name="Ann Lee", w9_on_file="yes", tin="123-45-6789", form_1099_filed="yes"),
                   {**vendor(vendor_id="002", vendor_name="Big Inc", tax_classification="C Corp", w9_on_file="yes", form_1099_filed="yes"), "_source_row": 3}]
        payments = [paid("5000", vendor_id="1", vendor_name="Ann Lee"), paid("7000", row=3, vendor_id="2", vendor_name="Big Inc")]
        self.assertEqual(kinds(audit(vendors=vendors, vendor_payments=payments)), [])
        by_name = audit(vendors=vendors, vendor_payments=[paid("5000", vendor_id="A-77", vendor_name="Ann Lee"), payments[1]])
        self.assertEqual(kinds(by_name), [])
        self.assertIn("us_1099_vendor_matched_by_name", limits(by_name))
        strangers = [paid("5000", row=n, vendor_id=f"Z{n}", vendor_name=f"Payee {n}") for n in range(2, 6)]
        wrong_file = audit(vendors=vendors, vendor_payments=strangers)
        self.assertEqual(kinds(wrong_file), [])
        self.assertIn("us_1099_vendor_file_does_not_match", limits(wrong_file))

    def test_payroll_that_starts_late_in_the_year_is_not_guessed(self) -> None:
        def rows(first: dict[str, str]) -> list[dict[str, Any]]:
            return [wage("20000", day=f"2026-{month}-30", row=n, employee_social_security=tax, employer_social_security=tax, futa_wages="20000", futa_tax="0", **(first if n == 2 else {}))
                    for n, (month, tax) in enumerate((("10", "279"), ("11", "0"), ("12", "0")), 2)]
        result = audit(payroll_register=rows({}))
        self.assertEqual(kinds(result), [])
        self.assertIn("us_year_to_date_unknown", limits(result))
        hired = {"prior_ytd_social_security_wages": "0", "prior_ytd_medicare_wages": "0", "prior_ytd_futa_wages": "0"}
        self.assertEqual(sorted(kinds(audit(payroll_register=rows(hired)))), ["us_fica_mismatch", "us_futa_mismatch"])
        earlier = {"prior_ytd_social_security_wages": "180000", "prior_ytd_medicare_wages": "180000", "prior_ytd_futa_wages": "180000"}
        self.assertEqual(kinds(audit(payroll_register=rows(earlier))), [])

    def test_employer_numbers_match_with_or_without_the_dash(self) -> None:
        payroll = [quarter(federal_tax="1530", employer_ein="12-3456789")]
        result = audit(payroll_register=payroll, form_941_payments=[deposit("100", employer_ein="123456789")])
        self.assertEqual(amounts(result, "us_payroll_941_mismatch"), ["2430.00"])
        other = audit(payroll_register=payroll, form_941_payments=[deposit("100", employer_ein="98-7654321")])
        self.assertEqual(kinds(other), [])
        self.assertIn("registration_differs", limits(other))

    def test_june_year_end_uses_the_third_month(self) -> None:
        # The exception ends for tax years that begin on or after 1 January 2026, so a short year from that day has the ordinary fourth month.
        for start, end, expected in (("2025-07-01", "2026-06-30", "2026-09-15"), ("2025-10-01", "2026-06-30", "2026-09-15"), ("2026-01-01", "2026-06-30", "2026-10-15")):
            result = corporation(tax_year_start=start, tax_year_end=end)
            self.assertEqual([item["due_date"] for item in result["obligations"] if "return" in item["obligation"]], [expected], start)

    def test_provision_kept_as_a_credit_is_not_doubled(self) -> None:
        result = corporation(tax_provision="-21000")
        self.assertEqual((kinds(result), amounts(result)), ([], []))
        self.assertIn("provision_sign", limits(result))
        unclear = corporation(tax_provision="-5000")
        self.assertEqual((kinds(unclear), amounts(unclear)), (["us_corporate_tax_provision_gap"], []))

    def test_repeated_tax_summary_is_counted_once(self) -> None:
        row = {**corporation_rows()[0], "taxable_income": "100000", "tax_provision": "0"}
        result = audit(tax_summary=[row, {**row, "_source_row": 3}])
        self.assertEqual(amounts(result), ["21000.00"])
        self.assertIn("us_corporate_tax_repeated", limits(result))
        self.assertEqual(amounts(audit(tax_summary=[row, {**row, "_source_row": 3, "taxable_income": "150000"}])), [])

    def test_payroll_loaded_twice_is_a_question(self) -> None:
        payroll = [quarter(federal_tax="1530")]
        result = audit(payroll_register=[*payroll, *(dict(row) for row in payroll)], form_941_payments=[deposit("2530")])
        self.assertEqual((kinds(result), amounts(result)), (["us_payroll_941_mismatch"], []))
        self.assertEqual(result["findings"][0]["status"], "insufficient_evidence")
        books = audit(sales_tax_books=[book("500"), book("500")], sales_tax_returns=[filed("500")])
        self.assertEqual((kinds(books), amounts(books)), (["us_sales_tax_mismatch"], []))

    def test_contractor_amount_is_the_tax_not_the_payment(self) -> None:
        for total, tax in (("50000", "12000.00"), ("5000", "1200.00")):
            finding = contractor(paid(total), form_1099_filed="no")["findings"][0]
            self.assertEqual((finding["excess_amount"], finding["total_paid"]), (tax, f"{total}.00"))

    def test_year_zero_does_not_stop_the_command(self) -> None:
        self.assertIn("us_payroll_period_not_a_quarter", limits(audit(payroll_register=[quarter()], form_941_payments=[deposit("2000"), deposit("5", "0000-01", 3)])))
        self.assertEqual(kinds(audit(payroll_register=[quarter("0000-05")], form_941_payments=[deposit("2000")])), [])

    def test_employer_number_that_lost_its_zero(self) -> None:
        result = audit(vendors=[vendor(tin="41234567", tin_type="EIN")])
        self.assertEqual(kinds(result), [])
        self.assertIn("us_tax_number_leading_zero", limits(result))
        self.assertIn("did not pass the format check", _build_title({"kind": "us_invalid_ein", "vendor_name": "c"}, "F1"))

    def test_huge_numbers_are_unreadable(self) -> None:
        result = corporation(taxable_income="1E+400")
        self.assertEqual(amounts(result), [])
        self.assertIn("us_amount_too_large", limits(result))


class LegalHolidayTests(unittest.TestCase):
    def test_due_dates_move_past_legal_holidays(self) -> None:
        cases = {
            "2027-02-15": "2027-02-16",  # Washington's Birthday
            "2028-04-15": "2028-04-18",  # Saturday, then Emancipation Day kept on Monday 17 April
            "2028-11-10": "2028-11-13",  # Veterans Day falls on Saturday and is kept on Friday
            "2026-07-03": "2026-07-06",  # Independence Day falls on Saturday
            "2027-12-31": "2028-01-03",  # New Year's Day 2028 falls on Saturday
            "2026-09-15": "2026-09-15",
        }
        for day, expected in cases.items():
            self.assertEqual(next_business_day(date.fromisoformat(day)), date.fromisoformat(expected), day)

    def test_no_due_date_is_given_for_years_without_holiday_rules(self) -> None:
        old = audit(form_941_returns=[form_941("2000", "2023-Q3", filed_date="2023-10-20")])
        self.assertEqual((kinds(old), old["obligations"]), ([], []))
        self.assertIn("us_form_941_due_date_not_covered", limits(old))
        new = audit(form_941_returns=[form_941("2000", filed_date="2026-04-20")])
        self.assertIn("federal holidays and DC Emancipation Day", new["obligations"][0]["date_note"])

    def test_filing_on_the_moved_date_is_on_time(self) -> None:
        for day, late in (("2028-11-13", False), ("2028-11-14", True)):
            result = audit(form_941_returns=[form_941("2000", "2028-Q3", filed_date=day, all_deposits_on_time="yes")])
            self.assertEqual("us_form_941_filed_late" in kinds(result), late, day)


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
    """Decimal endings on taxpayer numbers, files loaded twice together with a real error, and payment methods."""

    def test_a_decimal_ending_is_not_part_of_a_taxpayer_number(self) -> None:
        self.assertTrue(is_valid_us_ein("271234567.0"))
        for tin, kind in (("271234567.0", "EIN"), ("123456789.0", "SSN"), ("41234567.0", "EIN")):
            with self.subTest(tin=tin):
                self.assertEqual(kinds(audit(vendors=[vendor(tin=tin, tin_type=kind)])), [])
        self.assertEqual(kinds(audit(vendors=[vendor(tin="1234567890.0", tin_type="EIN")])), ["us_invalid_ein"])
        shown = json.dumps(audit(vendors=[vendor(vendor_name="123456789.0", tin="1234567890.0", tin_type="EIN")])["findings"])
        self.assertNotIn("123456789.0", shown)

    def test_payroll_or_deposits_loaded_twice_with_a_short_deposit(self) -> None:
        payroll, deposits = [quarter(), quarter(row=3, federal_tax="1500")], [deposit("2000"), deposit("2300", row=3)]
        for owed, paid_in, source in ((again(payroll), deposits, "payroll.csv"), (payroll, again(deposits), "eftps.csv")):
            with self.subTest(source=source):
                result = audit(payroll_register=owed, form_941_payments=paid_in, form_941_returns=[form_941("4500")])
                self.assertEqual(amounts(result), ["200.00"])
                low_question(self, result, source)

    def test_sales_tax_loaded_twice_with_a_short_return(self) -> None:
        books, returns = [book("500"), book("300", row=3, state="TX")], [filed("450"), filed("300", row=3, state="TX")]
        for left, right, source in ((again(books), returns, "books.csv"), (books, again(returns), "returns.csv")):
            with self.subTest(source=source):
                result = audit(sales_tax_books=left, sales_tax_returns=right)
                self.assertEqual(amounts(result), ["50.00"])
                self.assertEqual(low_question(self, result, source)["affected"], ["CA sales tax", "TX sales tax"])

    def test_check_labels_are_direct_payments(self) -> None:
        for method in ("E-check", "eCheck", "Check #1022", "Check no. 7", "Electronic check"):
            with self.subTest(method=method):
                self.assertEqual(amounts(contractor(paid("2950", payment_method=method))), ["708.00"])
        for method in ("Check card", "Check / PayPal"):
            self.assertEqual(kinds(contractor(paid("2950", payment_method=method))), [], method)

    def test_zelle_is_an_open_question(self) -> None:
        result = contractor(paid("2950", payment_method="Zelle"))
        finding = result["findings"][0]
        self.assertEqual((finding["status"], finding.get("excess_amount")), ("insufficient_evidence", None))
        self.assertIn("how it was paid", finding["calculation"])
        self.assertIn("Zelle", finding["calculation"])
        self.assertIn("us_1099_zelle_not_settled: 1", limits(result))
        self.assertIn("Instructions for Form 1099-K", limits(result))
        self.assertEqual(kinds(contractor(paid("1950", payment_method="Zelle"))), [])

    def test_repeated_payments_do_not_raise_the_amount(self) -> None:
        self.assertEqual(amounts(contractor(*again([paid("2950")]))), ["708.00"])
        over = contractor(*again([paid("1950")]))["findings"][0]
        self.assertEqual((over["severity"], over.get("excess_amount")), ("low", None))
        self.assertIn("loaded twice", over["calculation"])


class FourthReviewTests(unittest.TestCase):
    def test_one_deposit_made_twice(self) -> None:
        payroll, deposits = [quarter(), quarter(row=3, federal_tax="1500")], [deposit("2000"), deposit("2500", row=3)]
        result = audit(payroll_register=payroll, form_941_payments=[*deposits, deposit("2000", row=4)], form_941_returns=[form_941("4500")])
        self.assertEqual([(f["severity"], f["status"], f["paid_twice_to"], f["excess_amount"]) for f in result["findings"]], [("medium", "insufficient_evidence", ["the IRS"], "2000.00")])


class FifthReviewTests(unittest.TestCase):
    """Damaged taxpayer numbers, and files loaded again with small differences."""

    deposits = [deposit(str(2000 + n), row=n, deposit_date=f"2026-0{1 + n % 3}-1{n}") for n in range(2, 8)]
    payroll = [quarter(federal_tax="11027")]

    def test_a_number_damaged_by_a_spreadsheet_is_a_limitation(self) -> None:
        for field in ("tin", "ein"):
            result = audit(vendors=[vendor(**{field: "1.23457E+08", "tin_type": "EIN"})])
            self.assertEqual(kinds(result), [])
            self.assertIn("us_tax_number_damaged: 1", limits(result))
            self.assertIn("Export the taxpayer number column as text", limits(result))
            self.assertNotIn("1.23457", json.dumps(result))
        self.assertEqual(kinds(audit(vendors=[vendor(tin="2.71234567E+08", tin_type="EIN")])), [])
        self.assertNotIn("damaged", limits(audit(vendors=[vendor(tin="2.71234567E+08", tin_type="EIN")])))
        # A number was given, so its absence is not a reason for backup withholding.
        self.assertEqual(amounts(contractor(paid("5000"), tin="1.23457E+08", tin_type="EIN")), [])

    def test_deposits_loaded_again(self) -> None:
        copies: list[tuple[str, list[dict[str, Any]]]] = [
            ("number text", [{**row, "paid_amount": f"${row['paid_amount']}.00"} for row in self.deposits]),
            ("extra column", [{**row, "remarks": "copy"} for row in self.deposits]),
            ("month-first dates", [{**row, "deposit_date": f"{row['deposit_date'][5:].replace('-', '/')}/2026"} for row in self.deposits]),
            ("one changed date", [{**row, "deposit_date": "2026-03-30"} if n == 2 else row for n, row in enumerate(self.deposits)]),
            ("one changed amount", [{**row, "paid_amount": "2054"} if n == 2 else row for n, row in enumerate(self.deposits)]),
        ]
        for name, copy in copies:
            with self.subTest(name=name):
                result = audit(payroll_register=self.payroll, form_941_payments=[*self.deposits, *copy])
                self.assertEqual((len(result["findings"]), amounts(result)), (1, []))
                question = low_question(self, result, "eftps.csv")
                self.assertEqual("rows_that_differ" in question, "one changed" in name)
                self.assertEqual("possible_overpayment" in question, "one changed" not in name)

    def test_equal_deposits_on_two_dates_are_two_deposits(self) -> None:
        rows = [deposit("2000", deposit_date="01/15/2026"), deposit("2000", row=3, deposit_date="02/15/2026")]
        result = audit(payroll_register=[quarter(federal_tax="2000")], form_941_payments=rows)
        self.assertEqual([(f["severity"], f["excess_amount"]) for f in result["findings"]], [("high", "1000.00")])

    def test_sales_tax_and_contractor_payments_loaded_again(self) -> None:
        books = [book(str(100 + n), row=n, invoice_id=f"S{n}") for n in range(2, 8)]
        copy = [{**row, "sales_tax_collected": f"{row['sales_tax_collected']}.00"} for row in books]
        copy[1]["sales_tax_collected"] = "150"
        result = audit(sales_tax_books=[*books, *copy], sales_tax_returns=[filed("627")])
        self.assertEqual((len(result["findings"]), amounts(result)), (1, []))
        low_question(self, result, "books.csv")
        payments = [paid(str(300 + n), f"2026-0{n}-01", n) for n in range(2, 8)]
        copy = [{**row, "paid_amount": f"{row['paid_amount']}.00"} for row in payments]
        copy[1]["paid_amount"] = "310"
        finding = contractor(*payments, *copy)["findings"]
        self.assertEqual([(f["severity"], f["status"], f.get("excess_amount")) for f in finding], [("low", "insufficient_evidence", None)])

    def test_employee_taxes_use_one_version_of_a_row(self) -> None:
        rows = [{**wage("1000", day=f"2026-0{n}-15", row=n), "social_security_withheld": "62", "medicare_withheld": "14.50", "employer_social_security": "62", "employer_medicare": "14.50"} for n in range(1, 7)]
        copy = [{**row, "social_security_wages": "1000.00", "_source_row": row["_source_row"] + 50} for row in rows]
        copy[2].update(social_security_wages="2000", medicare_wages="2000", social_security_withheld="124", medicare_withheld="29", employer_social_security="124", employer_medicare="29")
        result = audit(payroll_register=[*rows, *copy])
        self.assertEqual(kinds(result), [])
        self.assertIn("us_second_version: 1", limits(result))

class NumberedLineTests(unittest.TestCase):
    """Lines told apart only by a list number are separate, unless the file was loaded again."""

    NAMES = ("id", "sr_no", "serial_number", "source_invoice_no")

    def test_two_equal_sales_tax_lines_are_both_counted(self) -> None:
        for name in self.NAMES:
            with self.subTest(name=name):
                books = [book("165", **{name: "1"}), book("165", row=3, **{name: "2"})]
                self.assertEqual(amounts(audit(sales_tax_books=books, sales_tax_returns=[filed("165")])), ["165.00"])


if __name__ == "__main__":
    unittest.main()
