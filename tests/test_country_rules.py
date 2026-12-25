"""Dated India rules, the checks that read them, and the general cash checks beside them. All records are invented."""

from __future__ import annotations

import ast
import json
import re
import sys
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import due_dates  # noqa: E402
from checks import finance_ops, gst_reconcile, india_tds  # noqa: E402
from checks.collections import check_customer_collections, export_receipt_leads  # noqa: E402
from checks.finance_ops import check_cfo_cashflow_forecast, check_finance_ops_summary  # noqa: E402
from checks.india_payroll import check_india_payroll  # noqa: E402
from checks.statutory_caro import check_statutory_caro_audit  # noqa: E402
from checks.tax_crossfile import check_tax_crossfile_reconciliation  # noqa: E402

Result = dict[str, Any]
RULES: Result = json.loads((ROOT / "references" / "india-statutory-guardrails.json").read_text(encoding="utf-8"))


def found(result: Result, kind: str) -> list[Result]:
    return [row for row in result["findings"] if row["kind"] == kind]


def gaps(result: Result) -> set[str]:
    return {row["kind"] for row in result["coverage_limitations"]}


# Rules file

# File layouts and identifier formats describe data. They are not dated rules.
NOT_RULES = ("identifiers", "gstn_gstr2b_schema")
# Text that explains a rule to a reader, and names of related checks.
FOR_READERS = {
    "summary", "agent_note", "note", "notes", "source_url", "more_sources", "last_checked", "effective_from_basis", "warn_days_note", "timing_note",
    "findet_check_kinds", "lookalike_kind", "lookalike_kinds", "gta_lookalike_kind", "cli_flags", "disable_flag", "rule_6dd_note", "nature_of_payment",
    "statutory_exceptions_to_verify", "exemptions_and_guards", "rate_sources", "fy_reference", "tds_settlement_requires_linked_payment_amount",
    "employer_rate", "compounding",
}
# Values that gst_reconcile.py and finance_ops.py hold themselves. The next test compares each one with the code.
HELD_IN_CODE = {"cutoff_month", "cutoff_day", "day_threshold", "blocked_keywords", "blocked_hsn_sac_prefixes", "explicit_gta_keywords"}


def _strings_in_scripts() -> set[str]:
    words: set[str] = set()
    for path in (ROOT / "scripts").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.add(node.value)
    return words


def unread_keys(rules: Any, read: set[str], inside: str = "") -> Iterator[str]:
    if isinstance(rules, list):
        for row in rules:
            yield from unread_keys(row, read, inside)
    elif isinstance(rules, dict):
        # A rate is chosen by a key named in the same row, such as higher_rate_key.
        named = {value for key, value in rules.items() if key.endswith("_rate_key")}
        for key, value in rules.items():
            if key in FOR_READERS or key in HELD_IN_CODE:
                continue
            if key == "rates":
                yield from (f"{inside}.{key}.{name}" for name in value if named and name not in named)
            elif isinstance(value, dict) and key not in {"thresholds_inr", "rate_by_section", "day_by_month", "share_of_year_tax_pct"}:
                yield from unread_keys(value, read, f"{inside}.{key}")
            elif isinstance(value, list) and value and isinstance(value[0], dict):
                yield from ([] if key in read else [f"{inside}.{key}"])
                yield from unread_keys(value, read, f"{inside}.{key}")
            elif key not in read:
                yield f"{inside}.{key}"


def test_every_value_in_the_india_rules_file_is_read_by_a_script() -> None:
    read = _strings_in_scripts()
    rules = {key: value for key, value in RULES.items() if key not in (*NOT_RULES, "disclaimer", "schema_version", "engine_version", "last_verified")}
    assert not list(unread_keys(rules, read))
    assert list(unread_keys({"payroll": {"limit_nobody_reads": "1"}}, read)) == [".payroll.limit_nobody_reads"]


def test_values_held_in_code_match_the_rules_file() -> None:
    gst = RULES["cgst_provisions"]
    source = (ROOT / "scripts" / "checks" / "gst_reconcile.py").read_text(encoding="utf-8")
    assert f"date(fy_end_year, {gst['sec_16_4']['cutoff_month']}, {gst['sec_16_4']['cutoff_day']})" in source
    assert f"timedelta(days={gst['rule_37']['day_threshold']})" in source
    assert all(gst_reconcile._BLOCKED_CREDIT_17_5_RE.search(word) for word in gst["sec_17_5"]["blocked_keywords"])
    assert gst["sec_17_5"]["blocked_hsn_sac_prefixes"] == [prefix for prefix, _ in gst_reconcile._BLOCKED_HSN_SAC_PREFIXES]
    assert all(finance_ops._GTA_TRANSPORT_RE.search(word) for word in RULES["income_tax_provisions"]["sec_40a_3"]["explicit_gta_keywords"])


def rule_rows() -> list[tuple[str, Result]]:
    """Each dated rule: every provision, and every row of every list of rules."""
    rows: list[tuple[str, Result]] = []

    def add(name: str, value: Any) -> None:
        if isinstance(value, list) and value and isinstance(value[0], dict):
            rows.extend((f"{name}[{index}]", row) for index, row in enumerate(value))
            for index, row in enumerate(value):
                add(f"{name}[{index}].previous", row.get("previous_rate_periods"))
        elif isinstance(value, dict) and not any(isinstance(item, list) and item and isinstance(item[0], dict) for item in value.values()):
            rows.append((name, value))
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, (dict, list)):
                    add(f"{name}.{key}", item)

    for block in ("cgst_provisions", "income_tax_provisions", "payroll"):
        for key, value in RULES[block].items():
            add(f"{block}.{key}", value)
    for name in ("due_dates", "export_receipts"):
        add(name, RULES[name])
    for name in ("sections", "general_rules", "no_pan_rates"):
        add(f"tds_rates.{name}", RULES["tds_rates"][name])
    return rows


def test_every_rule_row_has_a_source_a_start_and_a_check_date() -> None:
    rows = rule_rows()
    assert len(rows) > 50
    official = re.compile(r"https://[\w.-]*\.(?:gov|nic|org)\.in/")
    for name, row in rows:
        start, checked = date.fromisoformat(row["effective_from"]), date.fromisoformat(row["last_checked"])
        assert official.match(row["source_url"]), name
        assert start.year >= 2006 and checked >= date(2026, 11, 23), name


# Tax deducted at source

def tds(**row: Any) -> Result:
    return check_tax_crossfile_reconciliation(books_tds=[{
        "tds_section": "194J", "pan": "AABCS1234E", "payment_date": "2026-01-10", "gross_amount": "100000", "tds_deducted": "2000",
        "_source_file": "tds.csv", "_source_row": 2, **row}], default_currency="INR")


def test_professional_fees_at_the_technical_rate_raise_a_question() -> None:
    (question,) = tds(description="Monthly retainer")["findings"]
    assert question["kind"] == "tds_rate_nature_question" and question["excess_amount"] == "8000.00"
    assert "professional" in question["question"] and question["citations"]
    (rent,) = tds(tds_section="194I", description="Office rent")["findings"]
    assert rent["excess_amount"] == "8000.00" and "building" in rent["question"]


@pytest.mark.parametrize("row", [
    {"description": "Technical support services"}, {"tds_deducted": "10000"},
    {"tds_section": "194I", "description": "Rent of machinery"}, {"tds_section": "194C", "description": "Site work"},
])
def test_right_rates_raise_nothing(row: Result) -> None:
    result = tds(**row)
    assert not result["findings"] and not result["coverage_limitations"]


def test_blank_pan_below_the_no_pan_rate_is_a_lead() -> None:
    (lead,) = tds(tds_section="194C", pan="", tds_deducted="1000")["findings"]
    assert lead["kind"] == "tds_no_pan_rate_shortfall" and lead["excess_amount"] == "19000.00"
    (goods,) = tds(tds_section="194Q", pan="PANNOTAVBL", tds_deducted="100")["findings"]
    assert goods["excess_amount"] == "4900.00"


def test_full_no_pan_rate_is_quiet_and_a_missing_pan_column_is_said() -> None:
    assert not tds(tds_section="194C", pan="", tds_deducted="20000")["findings"]
    row = {"tds_section": "194C", "payment_date": "2026-01-10", "gross_amount": "100000", "tds_deducted": "2000"}
    result = check_tax_crossfile_reconciliation(books_tds=[row], default_currency="INR")
    assert not result["findings"] and gaps(result) == {"tds_pan_column_missing"}


@pytest.mark.parametrize("row", [
    {"tds_section": "393(1) Table Sl. No. 6(i)"}, {"tds_section": "Section 393(1)", "table_item": "6(i)"},
    {"tds_section": "393(1)", "nature_of_payment": "Contractor bill"},
])
def test_new_act_labels_get_the_rate_check(row: Result) -> None:
    row["tds_section"] = row["tds_section"].removeprefix("Section ")
    (finding,) = tds(payment_date="2026-05-10", tds_deducted="0", **row)["findings"]
    assert finding["kind"] == "tds_short_deduction_by_section" and finding["excess_amount"] == "2000.00"
    assert finding["section_on_date"] == "section 393(1), table item 6(i) of the Income-tax Act 2025 (earlier section 194C)"


def test_new_section_alone_asks_for_the_nature_of_payment() -> None:
    result = tds(tds_section="393(1)", payment_date="2026-05-10", tds_deducted="0")
    assert not result["findings"] and gaps(result) == {"tds_nature_of_payment_needed"}


def test_findings_name_the_section_that_applied_on_the_date() -> None:
    assert tds(tds_section="194C", payment_date="2026-03-31", tds_deducted="0")["findings"][0]["section_on_date"] == "section 194C"
    assert "393(1)" in tds(tds_section="194C", payment_date="2026-04-01", tds_deducted="0")["findings"][0]["section_on_date"]


def test_late_tax_deposit_uses_the_recorded_due_dates() -> None:
    def late(deducted: str, deposited: str) -> list[Result]:
        rows = [{"deduction_date": deducted, "deposit_date": deposited, "amount": "500"}]
        return check_tax_crossfile_reconciliation(tds_challans=rows, default_currency="INR")["findings"]  # type: ignore[no-any-return]
    assert late("2026-03-31", "2026-05-01")[0]["days_late"] == 1 and late("2026-04-15", "2026-05-08")[0]["days_late"] == 1
    assert not late("2026-03-31", "2026-04-30") and not late("2026-12-15", "2027-01-07")


# E-invoices

SALES = [{"invoice_id": f"S{n}", "date": "2026-05-01", "customer_gstin": "27AABCS1234E1Z5", "taxable_value": "5000"} for n in range(5)]


def test_unknown_e_invoice_rule_asks_one_question() -> None:
    (question,) = found(check_tax_crossfile_reconciliation(sales_register=SALES, default_currency="INR"), "gst_einvoice_irn_gap")
    assert question["severity"] == "low" and question["excess_amount"] is None and "50000000.00" in question["question"]


@pytest.mark.parametrize(("settings", "count"), [
    ({"einvoice_applicable": True}, 5), ({"einvoice_applicable": False}, 0),
    ({"highest_yearly_turnover": Decimal("60000000")}, 5), ({"highest_yearly_turnover": Decimal("50000000")}, 0),
])
def test_known_e_invoice_rule(settings: Result, count: int) -> None:
    sales = [{**row, "irn": ""} for row in SALES]
    rows = found(check_tax_crossfile_reconciliation(sales_register=sales, default_currency="INR", **settings), "gst_einvoice_irn_gap")
    assert len(rows) == count and all(row["severity"] == "high" for row in rows)


def test_invoices_that_need_no_number_raise_no_question() -> None:
    numbered = [{**row, "irn": "a1"} for row in SALES]
    consumers = [{"invoice_id": "C1", "date": "2026-05-01", "supply_type": "B2C", "taxable_value": "900"}]
    assert not check_tax_crossfile_reconciliation(sales_register=numbered + consumers, default_currency="INR")["findings"]


# Micro and small suppliers

def msme(as_of: str = "2026-06-30", rate: Decimal | None = None, **row: Any) -> Result:
    return check_statutory_caro_audit(msme_payables=[{"vendor_name": "Small Works", "msme_category": "micro", "invoice_date": "2026-05-01", "amount": "100000", **row}],
                                      as_of_date=as_of, rbi_bank_rate_pct=rate, default_currency="INR")


@pytest.mark.parametrize(("row", "last_day"), [
    ({"written_terms_days": "30"}, "2026-05-31"), ({"written_terms_days": "90"}, "2026-06-15"),
    ({"written_agreement": "no"}, "2026-05-16"), ({"written_terms_days": "30", "acceptance_date": "2026-05-10"}, "2026-06-09"),
])
def test_last_day_to_pay_follows_acceptance_and_terms(row: Result, last_day: str) -> None:
    result = msme(**row)
    (finding,) = result["findings"]
    assert finding["payment_limit_date"] == last_day and finding["payment_limit_date_without_agreement"] is None
    assert not result["coverage_limitations"]
    assert not msme(as_of=last_day, **row)["findings"]


def test_unknown_terms_show_both_dates_and_ask() -> None:
    result = msme()
    (finding,) = result["findings"]
    assert (finding["payment_limit_date_without_agreement"], finding["payment_limit_date"]) == ("2026-05-16", "2026-06-15")
    assert "written agreement?" in finding["calculation"] and gaps(result) == {"msme_terms_needed"}
    early = msme(as_of="2026-05-25")
    assert not early["findings"] and gaps(early) == {"msme_terms_needed"}


def test_supplier_registered_after_the_invoice_is_left_out() -> None:
    result = msme(udyam_date="2026-05-20", written_agreement="no")
    assert not result["findings"] and result["lookalikes_filtered"][0]["kind"] == "msme_registered_after_invoice"
    assert msme(udyam_date="2026-04-20", written_agreement="no")["findings"]


def test_interest_uses_the_bank_rate_of_each_day() -> None:
    def interest(as_of: str, rate: str = "") -> Decimal:
        (row,) = msme(as_of=as_of, rate=Decimal(rate) if rate else None, invoice_date="2026-09-01", written_agreement="no")["findings"]
        return Decimal(row["excess_amount"])
    # Every late day up to 6 October is at 5.50%. Later days are at 5.75%, then 6.25%.
    assert interest("2026-10-06") == interest("2026-10-06", "5.50")
    assert interest("2026-12-20", "5.50") < interest("2026-12-20") < interest("2026-12-20", "6.25")
    old = msme(as_of="2021-06-30", invoice_date="2021-01-01", written_agreement="no")
    assert not old["findings"] and gaps(old) == {"msme_rate_needed"}


def test_missing_category_or_review_date_is_not_a_clean_pass() -> None:
    assert gaps(msme(msme_category="")) == {"msme_category_needed"}
    row = {"msme_category": "micro", "invoice_date": "2026-01-01", "amount": "100"}
    assert gaps(check_statutory_caro_audit(msme_payables=[row], default_currency="INR")) == {"msme_interest_not_checked"}
    medium = msme(msme_category="medium")
    assert not medium["findings"] and not medium["coverage_limitations"]


def ageing(as_of: str, **row: Any) -> Result:
    bill = {"vendor_name": "Small Works", "ledger_side": "AP", "msme_category": "small", "invoice_id": "B1", "date": "2026-05-01", "amount": "9000", "currency": "INR", **row}
    return check_finance_ops_summary([], open_invoices=[bill], as_of_date=as_of, overdue_alert_days=45, ageing_basis="invoice_date", default_currency="INR", jurisdiction="IN")


def test_open_bills_use_the_same_last_day_to_pay() -> None:
    (late,) = ageing("2026-05-17", written_agreement="no")["findings"]
    assert late["pay_by_date"] == "2026-05-16" and "37" in ageing("2026-06-20")["findings"][0]["section_on_date"]
    assert not ageing("2026-05-16", written_agreement="no")["findings"]
    assert not ageing("2026-06-20", acceptance_date="2026-05-20", written_terms_days="45")["findings"]
    assert not ageing("2026-06-20", udyam_date="2026-06-01")["findings"]
    unknown = ageing("2026-05-25")
    assert not unknown["findings"] and "msme_written_terms_unknown" in gaps(unknown)
    assert "msme_written_terms_unknown" not in gaps(ageing("2026-05-25", msme_category="medium"))


# Drawing power

def test_stock_and_debtors_use_their_own_margins() -> None:
    row = {"stock_value": "1000", "eligible_ar": "1000", "creditors": "0", "cc_utilized": "1300"}
    def shortfall(**settings: Any) -> list[str]:
        extra = settings.pop("row", {})
        return [f["excess_amount"] for f in check_statutory_caro_audit(dp_inputs=[{**row, **extra}], default_currency="INR", **settings)["findings"]]
    assert shortfall() == []
    assert shortfall(dp_stock_margin_pct=Decimal("25"), dp_debtor_margin_pct=Decimal("50")) == ["50.00"]
    assert shortfall(row={"stock_margin_pct": "25", "debtor_margin_pct": "50"}) == ["50.00"]


# Due dates

def dates(month: str, *settings: str) -> dict[str, str]:
    return {row["key"]: row["due_date"] for row in due_dates.due_dates(month, "IN", *settings)["due_dates"]}


def test_due_dates_follow_filing_frequency_and_state() -> None:
    assert dates("2026-11", "monthly") == {"tds_deposit": "2026-12-07", "pf_deposit": "2026-12-15", "esi_deposit": "2026-12-15",
                                           "gstr1_monthly": "2026-12-11", "gstr3b_monthly": "2026-12-20", "advance_tax": "2026-12-15"}
    assert dates("2026-12", "quarterly", "Karnataka")["gstr3b_quarterly"] == "2027-01-22"
    assert dates("2026-12", "quarterly", "jammu & kashmir")["gstr3b_quarterly"] == "2027-01-24"
    assert dates("2026-10", "quarterly", "Delhi")["gst_monthly_payment"] == "2026-11-25"
    assert dates("2027-03")["tds_deposit"] == "2027-04-30"


def test_unknown_frequency_or_state_is_asked_not_guessed() -> None:
    plain = due_dates.due_dates("2026-07", "IN")
    assert not any(row["key"].startswith("gst") for row in plain["due_dates"])
    assert "monthly or quarterly" in plain["needs_an_answer"]["ask"] and "GSTR-3B" in " ".join(plain["not_in_rules_file"])
    assert "Professional tax" in " ".join(plain["not_in_rules_file"])
    for state in ("", "Atlantis"):
        result = due_dates.due_dates("2026-12", "IN", "quarterly", state)
        assert "gstr3b_quarterly" not in {row["key"] for row in result["due_dates"]} and "state" in result["needs_an_answer"]["ask"]
    assert due_dates.due_dates("2026-07", "GB", "quarterly")["due_dates"] == []
    assert "gst" not in " ".join(dates("2020-06", "monthly"))


# Money owed by customers

def collections(receipts: list[Result], invoices: list[Result], credits: list[Result] | None = None, **settings: Any) -> Result:
    return check_customer_collections(invoices, receipts, [], credits or [], default_currency="INR", **settings)


def invoice(number: str, amount: str, **more: Any) -> Result:
    return {"invoice_id": number, "available_to_allocate": amount, "invoice_date": "2026-05-01", **more}


RECEIPT = {"receipt_id": "R1", "gross_receipt": "700", "receipt_date": "2026-05-20", "bank_account_id": "B", "bank_reference": "X"}


def test_receipt_without_an_invoice_gets_a_suggestion_that_is_not_posted() -> None:
    result = collections([RECEIPT], [invoice("I1", "700"), invoice("I2", "800")])
    (match,) = result["suggested_matches"]
    assert match["match"] == "one_open_invoice" and match["invoice_ids"] == ["I1"] and match["status"] == "suggested_not_posted"
    assert not result["customer_settlements"] and "collections_receipt_unallocated" in gaps(result)
    several = collections([RECEIPT], [invoice("I1", "700"), invoice("I2", "700")])["suggested_matches"]
    assert several[0]["match"] == "several_choices" and several[0]["invoice_ids"] == ["I1", "I2"]
    credit = collections([], [invoice("I1", "700")], [{"movement_id": "M1", "amount": "700", "date": "2026-05-21"}])
    assert credit["suggested_matches"][0]["record_id"] == "M1"


def test_two_receipts_of_one_amount_do_not_both_claim_the_invoice() -> None:
    result = collections([RECEIPT, {**RECEIPT, "receipt_id": "R2", "bank_reference": "Y"}], [invoice("I1", "700")])
    assert [row["match"] for row in result["suggested_matches"]] == ["several_choices", "several_choices"]


@pytest.mark.parametrize("bill", [
    invoice("I1", "701"), invoice("I1", "700", invoice_date="2026-06-01"), invoice("I1", "700", customer_id="C2"),
])
def test_no_suggestion_for_another_amount_date_or_customer(bill: Result) -> None:
    assert not collections([{**RECEIPT, "customer_id": "C1"}], [bill])["suggested_matches"]


def abroad(as_of: str, **row: Any) -> tuple[list[Result], list[Result]]:
    sale = invoice("E1", "5000", **{"customer_country": "Germany", "invoice_date": "2026-10-05", **row})
    return export_receipt_leads([sale], country="IN", as_of=date.fromisoformat(as_of), currency="USD")


def test_export_money_near_or_past_the_limit_is_a_lead() -> None:
    (near,), _ = abroad("2027-06-01")
    assert near["receive_by"] == "2027-07-05" and near["days_left"] == 34
    (past,), _ = abroad("2027-08-01")
    assert past["days_left"] < 0
    assert past["source"] == "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13277"
    (goods,), _ = abroad("2027-08-01", shipment_date="2026-10-31")
    assert goods["receive_by"] == "2027-07-31"
    (older,), _ = abroad("2026-12-25", invoice_date="2026-02-01")
    assert "exports made before" in older["calculation"]


def test_export_limit_stays_quiet_when_it_should() -> None:
    assert abroad("2027-05-01") == ([], [])
    assert abroad("2027-08-01", outstanding_amount="0") == ([], [])
    assert abroad("2027-08-01", customer_country="India") == ([], [])
    assert abroad("2027-07-01", settlement_currency="INR") == ([], [])
    sale = invoice("E1", "5000", customer_country="Germany")
    findings, notes = export_receipt_leads([sale], country="UK", as_of=date(2028, 1, 1), currency="GBP")
    assert not findings and notes[0]["kind"] == "export_receipt_limit_not_checked"


def test_collections_check_reads_the_company_country_from_its_records() -> None:
    sale = invoice("E1", "5000", customer_country="Germany", invoice_date="2026-10-05", jurisdiction="IN")
    (lead,) = found(collections([], [sale], as_of_date="2027-08-01"), "collections_export_receipt_time_limit")
    assert lead["receive_by"] == "2027-07-05" and "paid in INR, the date is 2027-10-05" in lead["calculation"]
    unknown = collections([], [{**sale, "jurisdiction": ""}], as_of_date="2027-08-01")
    assert not unknown["findings"] and "export_receipt_limit_not_checked" in gaps(unknown)


# Usual payment timing

def forecast(paid: list[Result] | None) -> Result:
    return check_cfo_cashflow_forecast(
        [{"date": "2026-05-01", "amount": "-100", "currency": "INR"}, {"date": "2026-05-31", "amount": "-100", "currency": "INR"}],
        open_invoices=[
            {"invoice_id": "S1", "customer_name": "Slow Co", "ledger_side": "AR", "date": "2026-05-20", "due_date": "2026-06-05", "amount": "1000", "currency": "INR"},
            {"invoice_id": "P1", "vendor_name": "Parts", "ledger_side": "AP", "date": "2026-05-20", "due_date": "2026-06-10", "amount": "900", "currency": "INR"},
        ], paid_invoices=paid, cash_balance="500", as_of_date="2026-06-01", default_currency="INR")


def paid_history(*paid_on: str) -> list[Result]:
    return [{"customer_name": "Slow Co", "due_date": "2026-03-01", "payment_date": day} for day in paid_on]


def test_usual_payment_timing_is_its_own_case() -> None:
    plain, timed = forecast(None), forecast(paid_history("2026-03-21", "2026-03-31", "2026-04-20"))
    cases = timed["input_summary"]["stress_scenarios"]["INR"]
    assert cases["usual_payment_timing"]["breaches_zero"] and cases["usual_payment_timing"]["trough_closing_cash"] == "-400.00"
    assert timed["input_summary"]["usual_payment_timing"]["INR"]["customers"] == [{"customer": "Slow Co", "usual_days_late": 30, "paid_invoices_used": 3}]
    assert timed["input_summary"]["rolling_13_week_forecast"] == plain["input_summary"]["rolling_13_week_forecast"]
    assert timed["findings"] == plain["findings"] and "usual_payment_timing" not in plain["input_summary"]


def test_early_payers_and_short_history_do_not_move_cash() -> None:
    early = forecast(paid_history("2026-02-10", "2026-02-11", "2026-02-12"))["input_summary"]
    assert early["usual_payment_timing"]["INR"]["customers"][0]["usual_days_late"] == 0
    assert not early["stress_scenarios"]["INR"]["usual_payment_timing"]["breaches_zero"]
    short = forecast(paid_history("2026-03-21", "2026-07-01", "2026-03-31"))
    assert "usual_payment_timing" not in short["input_summary"]["stress_scenarios"]["INR"]
    assert {"usual_payment_timing_partial", "paid_invoices_left_out"} <= gaps(short)


# India payroll

def person(name: str = "A", **row: Any) -> Result:
    return {"employee_id": name, "period": "2026-10", "basic_pay": "14000", "gross_pay": "20000", "pf_deducted": "1680", "esi_deducted": "150", "currency": "INR", **row}


def test_esi_employee_share_uses_supplied_daily_wages_and_rounds_up() -> None:
    low = person("L", gross_pay="4400", basic_pay="4000", pf_deducted="480", esi_deducted="0", average_daily_wage="176")
    result = check_india_payroll([person(), low, {**low, "employee_id": "M", "esi_deducted": "33"},
                                  {**low, "employee_id": "H", "gross_pay": "4401", "average_daily_wage": "176.04"}])
    assert [(row["employee"], row["excess_amount"]) for row in result["findings"]] == [("H", "34.00")]
    assert [row["kind"] for row in result["coverage_limitations"]] == ["payroll_esi_daily_exemption"]


def test_payroll_leads_for_missing_or_wrong_deductions() -> None:
    result = check_india_payroll([person(), person("B", pf_deducted="0"), person("C", esi_deducted="0"), person("D", pf_deducted="1000"), person("E", esi_deducted="50"),
                                  person("F", basic_pay="22000", gross_pay="40000", pf_deducted="1800", esi_deducted="0")])
    assert [(row["employee"], row["kind"], row["excess_amount"]) for row in result["findings"]] == [
        ("B", "payroll_pf_not_deducted", "1680.00"), ("C", "payroll_esi_not_deducted", "150.00"), ("D", "payroll_pf_amount_differs", "680.00"),
        ("E", "payroll_esi_amount_differs", "100.00"), ("F", "payroll_pf_amount_differs", "840.00")]
    assert not result["coverage_limitations"]


def test_payroll_stays_quiet_for_right_or_exempt_pay_and_asks_when_unsure() -> None:
    fine = [person(), person("H", basic_pay="30000", gross_pay="50000", pf_deducted="0", esi_deducted="0"), person("L", pf_deducted="1400"),
            person("O", period="2026-08", basic_pay="22000", gross_pay="40000", pf_deducted="1800", esi_deducted="0")]
    clean = check_india_payroll(fine)
    assert not clean["findings"] and not clean["coverage_limitations"]
    assert gaps(check_india_payroll([person(period="2026-09")])) == {"payroll_pf_split_month"}
    assert gaps(check_india_payroll([person(gross_pay="23000", esi_deducted="173")])) == {"payroll_esi_over_limit"}
    assert gaps(check_india_payroll([person(basic_pay="8000", pf_deducted="960")])) == {"payroll_basic_below_share"}
    assert gaps(check_india_payroll([person(pf_deducted="0", esi_deducted="0")])) == {"payroll_pf_not_seen", "payroll_esi_not_seen"}
    bare = check_india_payroll([{"employee_id": "Z", "period": "2026-10", "net_pay": "100", "currency": "INR"}])
    assert gaps(bare) == {"payroll_pf_columns", "payroll_esi_columns"}


def test_rule_on_picks_the_latest_started_row() -> None:
    rates = RULES["income_tax_provisions"]["rbi_bank_rates"]
    assert [india_tds.rule_on(rates, date.fromisoformat(day))["rate_pct"] for day in ("2026-10-06", "2026-10-07", "2026-12-25")] == ["5.50", "5.75", "6.25"]  # type: ignore[index]
    assert india_tds.rule_on(rates, date(2020, 1, 1)) is None
