"""A question about GST, VAT or sales tax gets the tax worked out from the register and compared with the other records."""
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import answer_figures  # noqa: E402
import quick_answer  # noqa: E402
import tax_position  # noqa: E402
from checks.uae_statutory import check_uae_statutory_audit  # noqa: E402
from checks.uk_statutory import check_uk_statutory_audit  # noqa: E402
from jurisdictions import build_country_discovery_plan  # noqa: E402

# Kenya has no rules in FinDet. Its register must work all the same.
PLACES = {
    "IN": ("INR", "GST", "GSTIN", "Taxable Value", "Tax Amount"),
    "AE": ("AED", "VAT", "TRN", "Taxable Amount (AED)", "VAT Amount (AED)"),
    "GB": ("GBP", "VAT", "VAT Reg No", "Taxable Amount (GBP)", "VAT Amount (GBP)"),
    "KE": ("KES", "VAT", "PIN", "Net", "VAT"),
}
SALES = [("03/07/2026", "Sales", "S-1", "Acme", 10000, 2000), ("20/07/2026", "Sales", "S-2", "Beta", 5000, 1000)]
BUYS = [("01/07/2026", "Purchases", "P-1", "Yard", 4000, 800), ("15/07/2026", "Purchases", "P-2", "Parts", 1000, 200)]
QUESTION = "How much {tax} have we run up for July, and when do I have to pay it?"


def _write(folder: Path, name: str, *rows: Any, currency: str = "KES") -> None:
    rows = tuple(tuple(f"{currency} {c}" if re.fullmatch(r"\d{1,3}(,\d{3})+|\d{2,3}", c) else c for c in row) for row in rows)
    (folder / name).write_text("".join(",".join(f'"{c}"' for c in row) + "\n" for row in rows), encoding="utf-8")


def _company(root: Path, place: str = "KE", *, quarterly: bool = True, paid: int = 0, owed: int = 2000, start: int = 1500, rows: Any = None) -> Path:
    folder = root / "records" / "M1"
    folder.mkdir(parents=True)
    code, tax, number, net, amount = PLACES[place]
    _write(folder, "tax_register.csv", ("Date", "Side", "Document", "Party", number, net, amount),
           *((d, s, doc, p, "X1", f"{n:,}", f"{t:,}") for d, s, doc, p, n, t in (rows or SALES + BUYS)), currency=code)
    _write(folder, "filing_calendar.csv", ("Filing", "How_Often", "Due", "Covers"),
           (f"{tax} Return", "quarterly", "28 days after the quarter ends", f"{tax} return and payment") if quarterly
           else (f"{tax} Return", "monthly", "Day 20 of the following month", f"{tax} return and payment"),
           ("Income tax return", "yearly", "9 months after the year end", "Company return"))
    _write(folder, "trial_balance.csv", ("Account", "Account_Name", "Debit", "Credit"), ("1000", "Bank", "9,000", ""),
           ("2715", f"{tax} Payable", "", f"{owed:,}"), ("2735", "Withholding Tax Payable", "", "77"), ("3000", "Capital", "", f"{8923 - owed:,}"), currency=code)
    _write(folder, "opening_balances.csv", ("Account", "Account_Name", "Detail", "Amount"), ("1000", "Bank", "Cash at bank", "500"),
           ("2715", f"{tax} Payable", f"{tax} due for the last period", f"{start:,}"), ("2735", "Withholding Tax Payable", "June", "60"), currency=code)
    _write(folder, "bank_statement.csv", ("Date", "Ref", "Description", "Money_Out", "Money_In"), ("02/07/2026", "B1", "Customer", "", "9,000"),
           ("07/07/2026", "B2", "Withholding tax payment", "60", ""),
           *([("28/07/2026", "B3", f"{tax} payment", f"{paid:,}", "")] if paid else [("30/07/2026", "B3", "Rent", "400", "")]), currency=code)
    return folder


def _ask(root: Path, place: str, answer: str = "", question: str = "", **changes: Any) -> dict[str, Any]:
    currency, tax = PLACES[place][:2]
    return quick_answer.run({
        "question": question or QUESTION.format(tax=tax), "business": "Test Hire", "period": "2026-07", "currency": currency, "country": place if place != "KE" else "",
        "records": str(root / "records" / "M1"), "answer": answer,
        "figures": [{"label": "Bank in", "from": "bank_statement.csv", "row": 2, "column": "Money_In"}], **changes})


@pytest.fixture
def root(tmp_path: Path, monkeypatch: Any) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    return tmp_path


def _good(tax: str) -> str:
    return (f"July's {tax} comes to {{Net tax to pay}}: tax on sales of {{Tax on sales}} less tax on purchases of {{Tax on purchases}}. "
            f"It belongs to the quarter from July to September, so nothing is due for July alone. The {tax} return is due on {{{tax} Return due}}.\n\n"
            f"The {{Tax payment for an earlier period}} {tax} payment in July was for the earlier period, not for July's tax. "
            "Please ask your tax adviser to confirm the amount.")


@pytest.mark.parametrize("place", sorted(PLACES))
def test_the_tax_is_worked_out_and_ready_to_use_in_any_country(root: Path, place: str) -> None:
    _company(root, place, paid=1500)
    draft = _ask(root, place)
    assert draft["figures"]["Net tax to pay"].endswith("2,000") or "2,000" in draft["figures"]["Net tax to pay"]
    assert "28 October 2026" in draft["figures"][f"{PLACES[place][1]} Return due"]
    assert any("agrees" in fact for fact in draft["tax_check"])
    result = _ask(root, place, _good(PLACES[place][1]))
    assert result["passed"], result.get("fix_all_of_these")
    scope = draft["tax_review"]
    assert scope == result["tax_review"] and scope["purpose"] == "investigation_only"
    assert scope["review_status"] == "unvalidated_pending_practitioner_review"
    assert scope["filing_enabled"] is False and scope["portal_changes_enabled"] is False
    assert result["owner_text"].count(scope["note"]) == 1
    assert "2,000" in result["owner_text"] and "28 October 2026" in result["owner_text"]


def test_an_answer_that_skips_the_tax_facts_is_sent_back(root: Path) -> None:
    _company(root, paid=1500)
    result = _ask(root, "KE", "VAT on sales is {Tax on sales}. Ask your tax adviser to confirm it.")
    said = "\n".join(p["problem"] for p in result["fix_all_of_these"])
    assert not result["passed"]
    for part in ("does not give the tax for July 2026", "{VAT Return due}", "nothing is due for it alone", "paid an earlier period"):
        assert part in said, said


def test_a_written_reason_can_replace_a_required_fact(root: Path) -> None:
    _company(root, quarterly=False, paid=1500)
    found = tax_position.position(root / "records" / "M1", "2026-07", currency="KES")
    assert found
    question = QUESTION.format(tax="VAT")
    before = tax_position.answer_problems(found, question, "VAT is 2,000, due 20 August 2026.", "2026-07", {})
    after = tax_position.answer_problems(found, question, "VAT is 2,000, due 20 August 2026.", "2026-07", {"bank_statement.csv": "The owner asked only about July."})
    assert len(before) == 1 and not after


def test_unpaid_tax_from_before_is_raised_and_explains_the_ledger(root: Path) -> None:
    _company(root, owed=3500)
    found = tax_position.position(root / "records" / "M1", "2026-07", currency="KES")
    assert found
    facts = "\n".join(found.facts)
    assert "1,500 was owed for an earlier period and the bank record shows no payment" in facts and "28 July 2026" in facts
    assert "3,500 owed, which is 2,000 for July 2026 and 1,500 from before" in facts
    draft = _ask(root, "KE")
    assert "1,500" in draft["figures"]["Earlier tax still unpaid"] and draft["figures"]["Earlier tax due"] == "28 July 2026"
    answer = _good("VAT").split("\n\n")[0] + "\n\n{Earlier tax still unpaid} of VAT from the last period has no payment in these records. That earlier amount was due on {Earlier tax due}, so check it first."
    result = _ask(root, "KE", answer)
    assert result["passed"], result.get("fix_all_of_these")
    # The earlier date must not be given for July's own tax.
    wrong = _ask(root, "KE", answer.replace("{VAT Return due}", "{Earlier tax due}"))
    assert "28 October 2026, not 28 July 2026" in "\n".join(p["problem"] for p in wrong["fix_all_of_these"])


def test_part_payment_leaves_the_rest_unpaid(root: Path) -> None:
    _company(root, paid=600, owed=2900)
    draft = _ask(root, "KE")
    assert "900" in draft["figures"]["Earlier tax still unpaid"]
    assert any("agrees" in fact for fact in draft["tax_check"])


def test_a_ledger_that_disagrees_must_be_explained(root: Path) -> None:
    _company(root, paid=1500, owed=2300)
    draft = _ask(root, "KE")
    assert any("The gap is 300" in fact for fact in draft["tax_check"])
    assert not draft.get("fix_all_of_these"), draft
    assert "2,300" in draft["figures"]["Tax in the books"]
    result = _ask(root, "KE", _good("VAT"))
    assert "trial_balance.csv" in "\n".join(p["problem"] for p in result["fix_all_of_these"])


def test_a_ready_figure_that_cannot_be_calculated_does_not_block_the_answer(root: Path) -> None:
    folder = _company(root, paid=1500)
    for path in folder.glob("*.csv"):
        path.write_text(path.read_text(encoding="utf-8").replace("KES ", ""), encoding="utf-8")
    draft = _ask(root, "KE", figures=[{"label": "Bank lines", "from": "bank_statement.csv", "count": "rows"}])
    assert not draft.get("fix_all_of_these"), draft
    assert "Net tax to pay" not in draft["figures"] and any("is in KES" in fact and "left out" in fact for fact in draft["tax_check"])


def test_more_tax_on_purchases_gives_an_amount_to_claim_back(root: Path) -> None:
    _company(root, rows=[*SALES, ("09/07/2026", "Purchases", "P-9", "Cars", 30000, 6000)], owed=0)
    draft = _ask(root, "KE")
    assert "3,000" in draft["figures"]["Net tax to claim back"]
    assert any("net 3,000 (tax on purchases is higher)" in fact for fact in draft["tax_check"])
    assert all("to claim back" not in fact for fact in draft["tax_check"])


def test_a_late_claim_counts_in_the_month_it_is_claimed_and_a_running_list_does_not_leak(root: Path) -> None:
    folder = _company(root, paid=1500, rows=[*SALES, *BUYS, ("28/06/2026", "Purchases", "P-0", "Parts", 500, 100)], owed=1900)
    draft = _ask(root, "KE")
    assert "1,900" in draft["figures"]["Net tax to pay"] and any("dated before July 2026" in f for f in draft["tax_check"])
    result = _ask(root, "KE", _good("VAT").replace("{Tax on purchases}", "{Tax on purchases} on bills dated June 2026 and July 2026"))
    assert result["passed"], result.get("fix_all_of_these")
    _company(root / "second", rows=[*SALES, *BUYS, ("02/06/2026", "Sales", "S-0", "Acme", 500, 100), ("28/06/2026", "Purchases", "P-0", "Parts", 500, 100)])
    found = tax_position.position(root / "second" / "records" / "M1", "2026-07", currency="KES")
    assert found and "net 2,000" in found.facts[0]
    assert folder.is_dir()


def test_the_supplier_statement_and_the_claimed_column_are_used(root: Path) -> None:
    folder = _company(root, paid=1500)
    _write(folder, "tax_register.csv", ("Side", "Date", "Document", "Party", "Taxable", "Rate", "Tax", "Status", "Claimed"),
           ("Output", "03/07/2026", "S-1", "Acme", "10,000", "20%", "2,000", "Charged", ""), ("Input", "15/07/2026", "P-1", "Yard", "4,000", "20%", "800", "Claimed", "800"),
           ("Input", "16/07/2026", "P-2", "Parts", "1,000", "20%", "200", "Carried forward", "0"))
    _write(folder, "supplier_tax_statement.csv", ("Supplier", "Invoice No.", "Invoice Date", "Taxable Value", "Tax Amount"), ("Yard", "P-1", "15/07/2026", "2,500", "500"))
    found = tax_position.position(folder, "2026-07", currency="KES")
    assert found
    facts = "\n".join(found.facts)
    assert "tax on purchases 800, net 1,200" in facts and "200 of purchase tax" in facts
    assert "supports 500 of purchase tax" in facts and "net tax is 1,500" in facts


def test_invoices_missing_from_the_register_or_with_other_tax_are_named(root: Path) -> None:
    folder = _company(root, paid=1500, rows=[*SALES, *BUYS, BUYS[0]], owed=1200)
    _write(folder, "purchase_invoices.csv", ("Invoice Date", "Invoice No.", "Party Name", "Taxable Value", "Tax Amount"),
           ("01/07/2026", "P-1", "Yard", "4,000", "1,600"), ("15/07/2026", "P-2", "Parts", "1,000", "210"), ("16/07/2026", "P-3", "Glass", "100", "20"))
    found = tax_position.position(folder, "2026-07", currency="KES")
    assert found
    facts = "\n".join(found.facts)
    assert "lists P-1 more than once" in facts and "such as P-2: 200 and 210" in facts and "such as P-3" in facts


@pytest.mark.parametrize("sign", [1, -1])
def test_a_trial_balance_with_opening_and_closing_columns_is_read_either_way(root: Path, sign: int) -> None:
    """Some tables show what is owed as a positive number, others as a negative one."""
    folder = _company(root)
    (folder / "opening_balances.csv").unlink()

    def facts(credit: int, closing: int) -> dict[str, Any]:
        _write(folder, "trial_balance.csv", ("Account", "Account_Name", "Opening", "Debit", "Credit", "Closing"),
               ("1610", "Input Tax Recoverable", "0", "1,000", "0", "1,000"), ("1000", "Bank", "100", "50", "20", "130"),
               ("2715", "VAT Payable", f"{sign * 1500:,}", "0", f"{credit:,}", f"{sign * closing:,}"))
        return _ask(root, "KE")

    draft = facts(3000, 4500)
    said = "\n".join(draft["tax_check"])
    assert "1,500 was owed for an earlier period" in said and "3,500 owed, which is 2,000 for July 2026 and 1,500 from before" in said
    assert not draft.get("fix_all_of_these") and "left out" not in said
    assert draft["figures"]["Earlier tax still unpaid"] == "KES 1,500"
    draft = facts(3300, 4800)
    assert draft["figures"]["Tax in the books"] == "KES 3,800" and "left out" not in "\n".join(draft["tax_check"])
    # A table that does not add up is not used.
    assert not any("trial_balance.csv" in fact for fact in facts(3000, 7777)["tax_check"])


def test_the_last_month_of_a_quarter_is_not_told_that_nothing_is_due(root: Path) -> None:
    folder = _company(root, rows=[(d.replace("/07/", "/09/"), *rest) for d, *rest in SALES + BUYS])
    found = tax_position.position(folder, "2026-09", currency="KES")
    assert found
    needs = "\n".join(found.needs)
    assert "nothing is due" not in needs and "whole of July to September" in needs


def test_a_nil_answer_and_a_question_about_the_amount_alone_are_accepted(root: Path) -> None:
    folder = _company(root, rows=[*SALES, ("09/07/2026", "Purchases", "P-9", "Cars", 15000, 3000)], quarterly=False, owed=0, paid=1500)
    found = tax_position.position(folder, "2026-07", currency="KES")
    assert found
    waived = {"bank_statement.csv": "Asked about July only."}
    for answer in ("No VAT is due for July.", "It is a nil return."):
        assert not tax_position.answer_problems(found, "How much VAT is due for July?", answer, "2026-07", waived)
    assert tax_position.answer_problems(found, "How much VAT is due for July?", "Ask your adviser.", "2026-07", waived)
    assert tax_position.answer_problems(found, "How much VAT is due for July, and when?", "No VAT is due for July.", "2026-07", waived)


def test_the_date_order_may_be_written_in_capitals(root: Path) -> None:
    folder = _company(root)
    assert tax_position.position(folder, "2026-07", currency="KES", order="DMY") == tax_position.position(folder, "2026-07", currency="KES", order="dmy")


def test_only_sales_tax_questions_run_the_check(root: Path) -> None:
    for question in ("How much GST do we owe?", "What tax do we pay for August and by when?", "Is our sales tax right?", "How much UTGST is due?"):
        assert tax_position.asks_tax(question), question
    for question in ("How much TDS is due?", "What income tax will I pay?", "What did payroll cost?", "Is our payroll tax paid?"):
        assert not tax_position.asks_tax(question), question
    _company(root)
    ordinary = _ask(root, "KE", question="What came into the bank?")
    assert "tax_check" not in ordinary and "tax_review" not in ordinary


def test_no_register_or_two_registers_never_gives_a_tax_figure(root: Path) -> None:
    folder = _company(root)
    (folder / "tax_register_copy.csv").write_bytes((folder / "tax_register.csv").read_bytes())
    draft = _ask(root, "KE")
    assert draft["tax_review"]["filing_enabled"] is False
    assert "More than one tax register" in draft["tax_check"][0] and "Net tax to pay" not in draft["figures"]
    for name in ("tax_register_copy.csv", "tax_register.csv"):
        (folder / name).unlink()
    assert "was not worked out" in _ask(root, "KE")["tax_check"][0]


@pytest.mark.parametrize("place,kind", [("IN", "india_gst_books"), ("GB", "uk_vat_books"), ("AE", "uae_vat_books")])
def test_country_discovery_recognises_an_ordinary_register(root: Path, place: str, kind: str) -> None:
    folder = _company(root, place)
    headers, rows = answer_figures.table(folder / "tax_register.csv")
    records = [{**{h: r.get(h) for h in headers}, "_source_file": "tax_register.csv", "_source_row": r["_source_row"]} for r in rows]
    assert f"'{kind}': {{'row_count': 4" in str(build_country_discovery_plan(records, jurisdiction=place))


@pytest.mark.parametrize("check,currency,net,vat,wrong", [
    (check_uk_statutory_audit, "GBP", "2111", "422", "424"), (check_uae_statutory_audit, "AED", "2249", "112", "114")])
def test_amounts_kept_in_whole_units_are_not_called_a_wrong_rate(check: Any, currency: str, net: str, vat: str, wrong: str) -> None:
    def kinds(amount: str, base: str = net) -> list[str]:
        row = {"invoice_id": "A1", "side": "sale", "net_amount": base, "vat_amount": amount, "invoice_date": "2026-07-01", "period": "2026-07", "currency": currency}
        return [f["kind"] for f in check(vat_books=[row])["findings"] if "rate_anomaly" in f["kind"]]

    assert not kinds(vat)
    assert kinds(wrong)
    # Pence are shown, so the VAT is held to the usual few pence.
    assert kinds(str(Decimal(vat) + Decimal("0.60")), net + ".10")
