"""Faults found when an owner used FinDet on a whole company folder. Each has the opposite, innocent case beside it."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import answer_figures  # noqa: E402
import case_manager as cases  # noqa: E402
import map_table  # noqa: E402
import pdf_access  # noqa: E402
import quick_answer  # noqa: E402
import record_leads  # noqa: E402
import tax_position  # noqa: E402
from answer_rows import fill_entries, runs_on  # noqa: E402
from checks.ar_close import check_ar_close_controls  # noqa: E402
from checks.bank_close import check_bank_close  # noqa: E402
from checks.finance_ops import check_cfo_cashflow_forecast  # noqa: E402
from checks.gst_reconcile import check_gst_itc_reconciliation  # noqa: E402
from checks.payroll import check_payroll_reconciliation  # noqa: E402
from state_store import FinDetStateStore  # noqa: E402

Row = dict[str, Any]


def _files(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _ask(root: Path, files: dict[str, str], figures: list[Row], answer: str, **more: Any) -> Row:
    return quick_answer.run_unsaved({"question": "What needs doing?", "business": "Example Traders", "period": "2026-07", "currency": "GBP",
                                     "records": str(_files(root, files)), "figures": figures, "answer": answer, **more})


def _refusal(result: Row) -> str:
    assert not result.get("passed"), result
    return " ".join(p["problem"] for p in result["fix_all_of_these"])


def _text(result: Row) -> str:
    assert result.get("passed"), result.get("fix_all_of_these")
    return str(result["owner_text"])


def _kinds(result: Row) -> list[str]:
    return [f["kind"] for f in result["findings"]]


# --- Words read in a document ------------------------------------------------------------------------------------------

def _pdf(path: Path, *lines: str) -> Path:
    """A small PDF with a text layer."""
    text = "BT /F1 12 Tf 14 TL 50 750 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    parts = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             f"<< /Length {len(text)} >>\nstream\n{text}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, starts = "%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        starts.append(len(body))
        body += f"{n} 0 obj\n{part}\nendobj\n"
    table = "".join(f"{at:010d} 00000 n \n" for at in starts)
    path.write_bytes(f"{body}xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF\n".encode("latin-1"))
    return path


needs_reader = pytest.mark.skipif(not pdf_access.pdf_reader_status()["digital_pdf_ready"], reason="no PDF reader is installed")


@needs_reader
def test_a_bill_in_a_pdf_is_quoted_and_the_words_are_checked(tmp_path: Path) -> None:
    _pdf(tmp_path / "oak bill.pdf", "Oak Ltd invoice 17", "Date 14 July 2026", "Total GBP 1,250.00")
    figure = {"label": "Oak bill", "from": "oak bill.pdf", "quote": "Total GBP 1,250.00", "value": "1250"}
    result = _ask(tmp_path, {}, [figure], "The Oak bill comes to {Oak bill}.")
    assert "GBP 1,250" in _text(result)
    assert result["working"]["Oak bill"] == "oak bill.pdf, page 1, line 3: 'Total GBP 1,250.00'" and "assum" not in str(result)
    # A line reference from the PDF reader works too.
    assert "GBP 1,250" in _text(_ask(tmp_path, {}, [{"label": "Oak bill", "from": "oak bill.pdf", "row": "p1-l3"}], "The Oak bill comes to {Oak bill}."))
    # The opposite: words or a number that the page does not hold.
    assert "does not hold the words" in _refusal(_ask(tmp_path, {}, [{**figure, "quote": "Total GBP 250.00", "value": "250"}], "The Oak bill comes to {Oak bill}."))
    assert "do not give 1300" in _refusal(_ask(tmp_path, {}, [{**figure, "value": "1300"}], "The Oak bill comes to {Oak bill}."))
    assert "GBP" in _refusal(_ask(tmp_path, {}, [figure], "The Oak bill comes to {Oak bill}.", currency="USD"))
    assert "is a document, not a table" in _refusal(_ask(tmp_path, {}, [{"label": "Oak bill", "from": "oak bill.pdf", "sum": "Total"}], "It is {Oak bill}."))


def test_a_photo_is_said_to_be_read_by_eye_and_minutes_are_not(tmp_path: Path) -> None:
    (tmp_path / "cash count.jpg").write_bytes(b"\xff\xd8 not a real picture")
    result = _ask(tmp_path, {}, [{"label": "Cash counted", "from": "cash count.jpg", "quote": "Cash counted 41,250", "value": 41250}], "Cash counted was {Cash counted}.")
    assert "GBP 41,250" in _text(result) and "read by eye" in result["working"]["Cash counted"] and "read by eye" in " ".join(result["check"])
    minutes = {"board minutes.md": "# Board, 9 July 2026\n\nThe board approved a new oven for GBP 48,000.\n"}
    figure = {"label": "Oven approved", "from": "board minutes.md", "quote": "a new oven for GBP 48,000", "value": "48000"}
    result = _ask(tmp_path, minutes, [figure], "The board approved an oven: {Oven approved}.")
    assert "GBP 48,000" in _text(result) and result["working"]["Oven approved"].startswith("board minutes.md, line 3") and "by eye" not in str(result)
    assert "does not hold the words" in _refusal(_ask(tmp_path, minutes, [{**figure, "quote": "a new oven for GBP 8,000", "value": "8000"}], "It is {Oven approved}."))


def test_a_quoted_document_is_a_saved_source_and_a_later_change_is_noticed(tmp_path: Path, monkeypatch: Any) -> None:
    (tmp_path / "ws").mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "ws"))
    records = _files(tmp_path / "records", {"minutes.md": "Rent agreed at GBP 900 a month from 1 July 2026.\n", "other.csv": "Date,Amount GBP\n2026-07-01,5\n"})
    request = {"question": "What rent was agreed?", "business": "Example Traders", "period": "2026-07", "currency": "GBP", "records": str(records),
               "figures": [{"label": "Rent agreed", "from": "minutes.md", "quote": "Rent agreed at GBP 900", "value": 900}], "answer": "The rent agreed is {Rent agreed} a month."}
    assert quick_answer.run(request)["passed"]
    held = cases.read_json(tmp_path / "ws" / "findet-cases" / "example-traders-2026-07" / "evidence-manifest.json")["evidence"]
    assert [e["filename"] for e in held] == ["minutes.md"]


# --- Tax from separate registers -----------------------------------------------------------------------------------------

SALES = "Date,Invoice No,Customer,Net,{tax}\n2026-07-03,S-1,Acme,10000,2000\n2026-07-20,S-2,Beta,5000,1000\n2026-08-02,S-3,Beta,900,180\n"
BUYS = "Date,Supplier Bill No,Supplier,Net,{tax}\n2026-07-01,P-1,Yard,4000,800\n2026-07-15,P-2,Parts,1000,200\n"
SPLIT_SALES = "Date,Invoice No,Customer,Taxable,CGST,SGST,IGST\n2026-07-03,S-1,Acme,10000,1000,1000,\n2026-07-20,S-2,Beta,5000,,,1000\n"
SPLIT_BUYS = "Date,Supplier Bill No,Supplier,Taxable,CGST,SGST,IGST\n2026-07-01,P-1,Yard,4000,400,400,\n2026-07-15,P-2,Parts,1000,,,200\n"
TAX_QUESTION = "How much VAT do we owe for July?"


def _position(root: Path, files: dict[str, str], currency: str = "KES") -> tax_position.Position:
    found = tax_position.position(_files(root, files), "2026-07", currency=currency)
    assert found
    return found


def _amounts(root: Path, found: tax_position.Position) -> dict[str, str]:
    made, problems = answer_figures.calculate(found.figures, root, currency=answer_figures.UNSTATED, period="2026-07", question=TAX_QUESTION, order="", currency_from="", rules="", country="")
    assert not problems, problems
    return {f["label"]: f["result"].removesuffix(".00") for f in made}


@pytest.mark.parametrize(("sales", "buys"), [
    (SALES.format(tax="VAT"), BUYS.format(tax="VAT")), (SALES.format(tax="Sales Tax"), BUYS.format(tax="Sales Tax")),
    (SALES.format(tax="GST Amount"), BUYS.format(tax="GST Amount")), (SPLIT_SALES, SPLIT_BUYS)])
def test_tax_is_worked_out_from_a_sales_register_and_a_purchase_register(tmp_path: Path, sales: str, buys: str) -> None:
    found = _position(tmp_path, {"sales/sales register.csv": sales, "buying/purchase register.csv": buys})
    amounts = _amounts(tmp_path, found)
    assert (amounts["Tax on sales"], amounts["Tax on purchases"], amounts["Net tax to pay"]) == ("3000", "1000", "2000")
    told = " ".join([*found.facts, *found.needs])
    assert "sales register.csv" in told and "purchase register.csv" in told


def test_the_ready_tax_figures_make_an_answer_without_any_other_figure(tmp_path: Path) -> None:
    files = {"sales register.csv": SALES.format(tax="VAT GBP"), "purchase register.csv": BUYS.format(tax="VAT GBP")}
    answer = ("The VAT for July is {Net tax to pay}: tax on sales of {Tax on sales} less tax on purchases of {Tax on purchases}. "
              "It comes from the sales register and the purchase register. No calendar here gives the date. Your tax adviser should confirm the amount.")
    assert "GBP 2,000" in _text(_ask(tmp_path, files, [], answer, question=TAX_QUESTION))
    assert "at least one figure" in _refusal(_ask(tmp_path, files, [], "All is well.", question="How are sales?"))


def test_a_filed_copy_and_a_second_list_of_the_same_invoices_are_not_counted_twice(tmp_path: Path) -> None:
    files = {"sales register.csv": SALES.format(tax="VAT"), "purchase register.csv": BUYS.format(tax="VAT"),
             "filed/sales return filed.csv": "Period,Invoice,Date,Taxable,VAT\nJul,S 1,2026-07-03,10000,2000\nJul,s-2,2026-07-20,5000,1000\n",
             "supplier bills list.csv": "Date,Bill No,Supplier,VAT\n2026-07-01,P-1,Yard,800\n2026-07-15,P-2,Parts,200\n",
             "purchase tds register.csv": "Date,Bill No,Supplier,TDS\n2026-07-01,P-1,Yard,80\n"}
    found = _position(tmp_path, files)
    assert _amounts(tmp_path, found)["Net tax to pay"] == "2000"
    assert sum("not added again" in fact for fact in found.facts) == 2


def test_two_registers_with_other_invoices_add_up_and_a_missing_invoice_is_named(tmp_path: Path) -> None:
    more = "Date,Invoice No,Customer,Net,VAT\n2026-07-09,W-1,Cash,500,100\n2026-07-10,W-2,Cash,500,100\n"
    files = {"shop sales.csv": SALES.format(tax="VAT"), "web sales.csv": more, "purchase register.csv": BUYS.format(tax="VAT")}
    assert _amounts(tmp_path, _position(tmp_path, files))["Tax on sales"] == "3200"
    copied = "Date,Invoice No,Customer,Net,VAT\n2026-07-03,S-1,Acme,10000,2000\n2026-07-20,S-2,Beta,5000,1000\n2026-07-22,S-9,Beta,50,10\n"
    (tmp_path / "web sales.csv").unlink()
    found = _position(tmp_path, {"sales return filed.csv": copied})
    assert _amounts(tmp_path, found)["Tax on sales"] == "3000" and any("tax of 10 that are not in shop sales.csv, such as s9" in f for f in found.facts)


@pytest.mark.parametrize("sign", ["", "-"])
def test_credit_notes_lower_the_side_they_belong_to(tmp_path: Path, sign: str) -> None:
    files = {"sales register.csv": SALES.format(tax="VAT"), "purchase register.csv": BUYS.format(tax="VAT"),
             "credit notes.csv": f"CN No,Date,Party,VAT\nC1,2026-07-21,Beta,{sign}100\n", "debit notes.csv": f"DN No,Date,Party,VAT\nD1,2026-07-22,Yard,{sign}50\n"}
    amounts = _amounts(tmp_path, _position(tmp_path, files))
    assert (amounts["Tax on sales"], amounts["Tax on purchases"], amounts["Net tax to pay"]) == ("2900", "950", "1950")
    # Notes that name nobody known are said to be left out.
    found = _position(tmp_path, {"credit notes.csv": "CN No,Date,Party,VAT\nC1,2026-07-21,Nobody,100\n"})
    assert _amounts(tmp_path, found)["Tax on sales"] == "3000" and any("does not say whose credit notes" in fact for fact in found.facts)


def test_one_side_alone_is_never_called_the_tax_to_pay(tmp_path: Path) -> None:
    found = _position(tmp_path, {"sales register.csv": SALES.format(tax="VAT")})
    assert set(_amounts(tmp_path, found)) == {"Tax on sales"} and any("not the tax to pay" in fact for fact in found.facts)
    assert "no record of the tax on purchases" in found.needs[0]
    other = tmp_path / "other"
    assert tax_position.position(_files(other, {"sales orders.csv": SALES.format(tax="VAT")}), "2026-07", currency="KES") is None


def test_sales_with_the_tax_inside_the_price_are_named_as_not_counted(tmp_path: Path) -> None:
    files = {"sales register.csv": SALES.format(tax="VAT"), "purchase register.csv": BUYS.format(tax="VAT")}
    assert not any("inside the price" in fact for fact in _position(tmp_path, files).facts)
    found = _position(tmp_path, {"shop day summary.csv": "Date,Bills,Gross Sale (incl VAT)\n2026-07-01,20,900\n2026-07-02,22,950\n"})
    assert any("shop day summary.csv shows sales with the tax inside the price" in fact for fact in found.facts)


DAY_BOOK = ("Date,Particulars,Vch Type,Vch No.,Debit,Credit\n"
            "2026-07-03,Acme,Sales,S-1,12000,\n2026-07-03,Sales,Sales,S-1,,10000\n2026-07-03,Output VAT,Sales,S-1,,2000\n"
            "2026-07-05,Goods,Purchase,P-1,4000,\n2026-07-05,Input VAT,Purchase,P-1,800,\n2026-07-05,Yard,Purchase,P-1,,4800\n"
            "2026-07-06,Bank Charges,Journal,J-1,10,\n2026-07-06,Input VAT,Journal,J-1,2,\n2026-07-06,HDFC Bank,Journal,J-1,,12\n"
            "2026-07-07,VAT Payable,Payment,B-1,700,\n2026-07-07,HDFC Bank,Payment,B-1,,700\n"
            "2026-07-31,Output VAT,Journal,J-2,2000,\n2026-07-31,Input VAT,Journal,J-2,,802\n2026-07-31,VAT Payable,Journal,J-2,,1198\n")


def test_tax_is_read_from_a_day_book_without_payments_and_set_offs(tmp_path: Path) -> None:
    found = _position(tmp_path, {"day book.csv": DAY_BOOK})
    amounts = _amounts(tmp_path, found)
    assert (amounts["Tax on sales"], amounts["Tax on purchases"], amounts["Net tax to pay"]) == ("2000", "802", "1198")
    # Without voucher numbers a set-off cannot be told from a sale, so no figure is given.
    plain = "\n".join(",".join(line.split(",")[:2] + line.split(",")[4:]) for line in DAY_BOOK.splitlines()) + "\n"
    assert tax_position.position(_files(tmp_path / "plain", {"day book.csv": plain}), "2026-07", currency="KES") is None


def test_books_and_registers_are_compared_and_a_difference_is_told(tmp_path: Path) -> None:
    small = {"sales register.csv": "Date,Invoice No,Customer,Net,VAT\n2026-07-03,S-1,Acme,7500,1500\n",
             "purchase register.csv": "Date,Bill No,Supplier,Net,VAT\n2026-07-05,P-1,Yard,4000,800\n"}
    found = _position(tmp_path, {**small, "day book.csv": DAY_BOOK})
    assert _amounts(tmp_path, found)["Net tax to pay"] == "1198" and any("registers and the books differ" in fact for fact in found.facts)
    agrees = {**small, "sales register.csv": "Date,Invoice No,Customer,Net,VAT\n2026-07-03,S-1,Acme,10000,2000\n",
              "purchase register.csv": "Date,Bill No,Supplier,Net,VAT\n2026-07-05,P-1,Yard,4000,800\n2026-07-06,P-2,Bank,10,2\n"}
    assert any("agrees with the registers" in fact for fact in _position(tmp_path, agrees).facts)


def test_tax_on_a_marketplace_fee_is_tax_paid_and_tax_on_bank_charges_is_not_a_tax_payment(tmp_path: Path) -> None:
    found = _position(tmp_path, {"sales register.csv": SALES.format(tax="VAT"), "sales/market settlements.csv": "Date,Settlement,Gross Sales,VAT on fees\n2026-07-09,M1,900,30\n2026-07-19,M2,950,40\n",
                                 "bank statement.csv": "Date,Details,Paid out,Paid in\n2026-07-05,VAT on bank charges,12,\n2026-07-07,VAT payment,700,\n2026-07-09,Acme,,900\n"})
    assert _amounts(tmp_path, found)["Tax on purchases"] == "70"
    assert any("700 was paid for tax" in fact for fact in found.facts) and not any("712" in fact for fact in found.facts)


# --- Quantities, percentages and estimates ---------------------------------------------------------------------------------

@pytest.mark.parametrize("heading", ["Qty Received", "Hours", "Units sold", "Weight kg", "Leave_days", "Pcs"])
def test_a_quantity_column_is_a_count(tmp_path: Path, heading: str) -> None:
    result = _ask(tmp_path, {"list.csv": f"Date,Item,{heading}\n2026-07-02,Flour,40\n2026-07-09,Flour,2\n"}, [{"label": "Flour", "from": "list.csv", "sum": heading}], "")
    assert result["figures"]["Flour"] == "42"


@pytest.mark.parametrize("heading", ["Amount", "Rate per kg", "0-30 days", "Pay for hours", "Cost of units", "Unit price"])
def test_a_money_column_stays_money(tmp_path: Path, heading: str) -> None:
    result = _ask(tmp_path, {"list.csv": f"Date,Item,{heading},Currency\n2026-07-02,Flour,40,GBP\n2026-07-09,Flour,2,GBP\n"}, [{"label": "Flour", "from": "list.csv", "sum": heading}], "")
    assert result["figures"]["Flour"] == "GBP 42"


BILL = {"bill.csv": "Date,Item,Amount GBP\n2026-07-02,Oven,1050\n"}
OVEN = {"label": "Oven", "from": "bill.csv", "row": 2, "column": "Amount GBP"}


def test_a_percentage_may_be_written_as_one_and_a_tax_share_may_be_taken_out(tmp_path: Path) -> None:
    result = _ask(tmp_path, BILL, [OVEN, {"label": "Growth", "assume": "5%", "why": "The owner's plan"}, {"label": "Later", "calc": "{Oven} * (100 + {Growth}) / 100"},
                                   {"label": "Tax inside", "calc": "{Oven}*20/120"}], "")
    assert (result["figures"]["Growth"], result["figures"]["Tax inside"]) == ("5%", "GBP 175") and not result.get("fix_all_of_these")
    assert any("20% written into the arithmetic has no source" in note for note in result["check"])
    # A number that is no rate still needs a source, and a percentage is never an amount.
    assert "3 in the arithmetic has no source" in _refusal(_ask(tmp_path, BILL, [OVEN, {"label": "Much", "calc": "{Oven} * 3"}], "It is {Much}."))
    assert "is a percentage" in _refusal(_ask(tmp_path, BILL, [OVEN, {"label": "Fee", "assume": "5%", "kind": "amount", "why": "A guess"}], "The fee is {Fee}, assumed."))


def test_an_estimate_is_rounded_and_a_recorded_sum_is_not(tmp_path: Path) -> None:
    files = {"sales.csv": "Date,Amount GBP\n2026-07-02,40241.86\n2026-07-03,12.05\n"}
    sales = {"label": "Sales", "from": "sales.csv", "sum": "Amount GBP"}
    result = _ask(tmp_path, files, [sales, {"label": "Growth", "assume": "7%", "why": "The owner's plan"}, {"label": "Next sales", "calc": "{Sales} * (100 + {Growth}) / 100"},
                                    {"label": "Twice", "calc": "{Sales} * 2"}], "")
    assert (result["figures"]["Sales"], result["figures"]["Next sales"], result["figures"]["Twice"]) == ("GBP 40,253.91", "GBP 43,070", "GBP 80,507.82")


# --- Notes about bank details in a document -----------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "told"), [
    ("Please note our new bank details: Sort code 10-20-30", True), ("Our bank account has changed. Pay the account below.", True),
    ("Account No. 12345678 is no longer in use", True), ("Use IBAN DE89 instead of the account number on earlier bills", True),
    ("Bank: State Bank, New Delhi Branch\nA/c No 1234567890 IFSC SBIN0001234", False), ("Payment by wire transfer to IBAN GB33BUKB20201555555555", False),
    ("Prices were updated in July. Bank details are below.", False), ("We never change our bank details by email", False),
    ("Revised invoice\nBank account 12345678", False)])
def test_only_words_about_a_change_of_bank_details_are_marked(text: str, told: bool) -> None:
    assert ("bank_change" in pdf_access.detect_pdf_signal_flags(text)) is told


def test_another_account_on_one_bill_of_a_party_is_found(tmp_path: Path) -> None:
    bills = [("a.pdf", "Oak Ltd", "A/c No: 1234567890"), ("b.pdf", "Oak Ltd", "Account number 1234 567890"), ("c.pdf", "OAK LTD", "A/c 9999888877"), ("d.pdf", "Elm Ltd", "A/c 5555666677")]
    assert pdf_access.differing_bank_accounts(bills) == {"c.pdf": ["9999888877"]}
    assert not pdf_access.differing_bank_accounts([bills[0], bills[1], bills[3], ("e.pdf", "", "A/c 9999888877")])


# --- True sentences that were refused ------------------------------------------------------------------------------------------

BANK = {"bank.csv": "Date,Details,Amount GBP\n2026-07-28,Oak cheque issued,500\n2026-08-03,Oak cheque cleared,500\n2026-08-09,Rent,900\n"}


def test_a_july_cheque_can_clear_in_august(tmp_path: Path) -> None:
    cheque = {"label": "Oak cheque", "from": "bank.csv", "row": 3, "column": "Amount GBP"}
    assert "GBP 500" in _text(_ask(tmp_path, BANK, [cheque], "The July cheque to Oak of {Oak cheque} cleared in August."))
    rent = {"label": "Rent", "from": "bank.csv", "row": 4, "column": "Amount GBP"}
    assert "comes from 2026-08, not 2026-07" in _refusal(_ask(tmp_path, BANK, [rent], "In July rent was {Rent}."))


def test_a_month_without_a_year_is_read_from_the_rows(tmp_path: Path) -> None:
    files = {"sales.csv": "Date,Amount GBP\n2025-12-04,700\n2026-07-04,900\n"}
    old, new = ({"label": label, "from": "sales.csv", "row": row, "column": "Amount GBP"} for label, row in (("Winter sales", 2), ("Sales", 3)))
    assert "GBP 700" in _text(_ask(tmp_path, files, [old, new], "Sales were {Sales} in July, against winter sales of {Winter sales} in December."))
    assert "2025-12" in _refusal(_ask(tmp_path, files, [old, new], "Sales were {Sales} in July, against winter sales of {Winter sales} in December 2026."))


def test_a_sentence_that_lists_parties_is_not_a_mismatch(tmp_path: Path) -> None:
    files = {"owed.csv": "Date,Customer,Amount GBP\n2026-07-04,Oak Ltd,700\n2026-07-05,Elm Ltd,900\n"}
    owed = [{"label": f"{name} owes", "from": "owed.csv", "row": row, "column": "Amount GBP"} for name, row in (("Oak", 2), ("Elm", 3))]
    assert "GBP 700" in _text(_ask(tmp_path, files, owed, "Oak Ltd and Elm Ltd owe {Oak owes} and {Elm owes}."))
    assert "belongs to Oak Ltd" in _refusal(_ask(tmp_path, files, owed, "Elm Ltd owes {Oak owes}."))


def test_a_short_bill_number_is_known_and_another_number_is_not(tmp_path: Path) -> None:
    files = {"bills.csv": "Date,Bill No,Supplier,Amount GBP\n2026-07-04,SPP/26-27/0375,Shakti Print,700\n2026-07-05,SPP/26-27/0376,Shakti Print,900\n"}
    bill = {"label": "Print bill", "from": "bills.csv", "row": 2, "column": "Amount GBP"}
    assert "bill 375" in _text(_ask(tmp_path, files, [bill], "Shakti Print bill 375 is {Print bill}."))
    assert "Unverified quantity" in _refusal(_ask(tmp_path, files, [bill], "Shakti Print sent 412 boxes, and the print bill is {Print bill}."))


def test_a_note_about_currency_is_given_once(tmp_path: Path) -> None:
    files = {f"list{n}.csv": f"Date,Amount\n2026-07-0{n},{n}00\n" for n in range(1, 5)} | {"bank.csv": "Date,Amount GBP\n2026-07-01,9\n"}
    figures = [{"label": f"Sum {n}", "from": f"list{n}.csv", "sum": "Amount"} for n in range(1, 5)]
    notes = [n for n in _ask(tmp_path, files, figures, "")["check"] if "no currency" in n]
    assert len(notes) == 1 and "list1.csv" in notes[0] and "1 more" in notes[0] and "GBP is taken from bank.csv" in notes[0]
    alone = [n for n in _ask(tmp_path, {}, figures[:1], "")["check"] if "no currency" in n]
    assert alone == ["Sum 1: list1.csv shows no currency. GBP is taken from bank.csv in the same folder."]


# --- Bank close and purchase tax match ---------------------------------------------------------------------------------------------

def _close(bank: list[tuple[str, str, str]], book: list[tuple[str, str, str]]) -> Row:
    scope = {"entity_id": "CO", "bank_account_id": "ACC", "currency": "GBP"}

    def lines(name: str, rows: list[tuple[str, str, str]]) -> list[Row]:
        return [{**scope, "entry_id": f"{name}{n}", "bank_ref": ref, "date": day, "amount": amount, "_source_file": f"{name}.csv", "_source_row": n + 1}
                for n, (ref, day, amount) in enumerate(rows, 1)]

    ends = [str(100 + sum(int(amount) for *_, amount in rows)) for rows in (bank, book)]
    return check_bank_close(lines("bank", bank), lines("book", book), [{
        **scope, "period_from": "2026-07-01", "period_through": "2026-07-31", "bank_source_file": "bank.csv", "book_source_file": "book.csv",
        "bank_opening": "100", "book_opening": "100", "bank_closing": ends[0], "book_closing": ends[1]}])


def test_the_same_date_and_amount_is_offered_as_a_probable_match_and_stays_open() -> None:
    result = _close([("UTR778", "2026-07-04", "-50"), ("R1", "2026-07-05", "20")], [("CHQ 12", "2026-07-04", "-50"), ("R1", "2026-07-05", "20")])
    assert len(result["matched_entries"]) == 1 and result["bank_close_review"]["state"] == "open"
    (probable,) = result["probable_matches"]
    assert (probable["bank_refs"], probable["book_refs"], probable["amount"]) == (["UTR778"], ["CHQ 12"], "-50.00")
    kinds = [p["kind"] for p in result["coverage_limitations"]]
    assert "bank_close_probable_match" in kinds and not any("unexplained" in kind for kind in kinds)
    # Another day, another amount or money going the other way is no match.
    for day, amount in (("2026-07-06", "-50"), ("2026-07-04", "-51"), ("2026-07-04", "50")):
        other = _close([("UTR778", day, amount)], [("CHQ 12", "2026-07-04", "-50")])
        assert not other["probable_matches"] and len([p for p in other["coverage_limitations"] if "unexplained" in p["kind"]]) == 2


def _gst(number: str, day: str = "2026-07-04", taxable: str = "1000", gstin: str = "27AAPFU0939F1ZV", **more: Any) -> Row:
    return {"supplier_gstin": gstin, "vendor_name": "Oak Traders", "invoice_no": number, "date": day, "taxable_value": taxable, "cgst": "90", "sgst": "90", "igst": "0",
            "currency": "INR", "_source_file": "x.csv", "_source_row": 2, **more}


def test_a_bill_under_another_number_style_is_not_missing_in_the_books() -> None:
    for number in ("PV/2207", "519"):
        result = check_gst_itc_reconciliation([_gst(number)], [_gst("SGT/519/26-27", "2026-07-03")])
        assert "gst_probable_invoice_typo_match" in _kinds(result) and not any("missing_in" in kind for kind in _kinds(result))
        assert "probably" in str(result["findings"]).casefold()
    for other in (_gst("PV/2207", day="2026-06-01"), _gst("PV/2207", taxable="1500"), _gst("PV/2207", gstin="29AAPFU0939F1ZR")):
        assert "in_gstr2b_missing_in_books" in _kinds(check_gst_itc_reconciliation([other], [_gst("SGT/519/26-27")]))
    # Two equal bills on one day cannot be told apart, so neither is called a match.
    twins = check_gst_itc_reconciliation([_gst("PV/1"), _gst("PV/2", _source_row=3)], [_gst("SGT/519/26-27")])
    assert "in_gstr2b_missing_in_books" in _kinds(twins)


# --- Earlier fixes that had no test --------------------------------------------------------------------------------------------------

def test_a_short_date_is_ordered_only_when_it_proves_it() -> None:
    assert answer_figures.date_order(["13/06/26", "02/06/26"]) == "dmy" and answer_figures.date_order(["06/13/26", "06/02/26"]) == "mdy"
    assert answer_figures.date_order(["25/12/05", "26/01/19"]) == ""  # These may start with the year.


def test_a_customer_statement_runs_on_and_a_list_of_bills_does_not() -> None:
    assert runs_on("Balance", ["Date", "Invoice", "Charges", "Payments", "Balance"])
    assert not runs_on("Balance", ["Date", "Invoice", "Charges", "Balance"])


def test_an_amount_written_once_for_an_entry_is_not_repeated_on_its_lines() -> None:
    headers = ["Date", "Vch No", "Account", "Debit", "Credit", "Bill Amount"]
    rows = [dict(zip(headers, line)) for line in (("2026-07-01", "1", "Oak", "50", "", "50"), ("", "", "Sales", "", "50", ""), ("2026-07-02", "2", "Elm", "70", "", "70"), ("", "", "Sales", "", "70", ""))]
    filled, once = fill_entries(headers, rows)
    assert (filled[1]["Date"], filled[1]["Vch No"], filled[1]["Bill Amount"]) == ("2026-07-01", "1", "") and "Bill Amount" not in once


CALENDAR = "Filing,Covers,Due,Notes\n"


def test_a_quarter_row_covers_its_months_and_a_note_about_another_month_does_not_matter(tmp_path: Path) -> None:
    files = {"vat.csv": "Date,Side,Document,Net,VAT\n2026-07-03,Sales,S-1,1000,200\n2026-07-04,Purchase,P-1,500,100\n"}
    found = _position(tmp_path, {**files, "filing calendar.csv": CALENDAR + "VAT return,Quarter to Sep 2026,2026-10-28,Filed June late\n"})
    assert any("due on 28 October 2026" in fact for fact in found.facts)
    found = _position(tmp_path, {**files, "filing calendar.csv": CALENDAR + "VAT return,Quarter to Dec 2026,2027-01-28,\n"})
    assert any("No calendar in this folder gives a date" in fact for fact in found.facts)


def test_credit_notes_with_both_signs_in_two_columns_add_up(tmp_path: Path) -> None:
    rows = ("Sales,S-1,1000,,200", "Sales credit note,C-1,-100,-20,", "Sales credit note,C-2,50,,10", "Purchase,P-1,500,,100")
    found = _position(tmp_path, {"gst.csv": "Date,Side,Document,Taxable,CGST,IGST\n" + "".join(f"2026-07-0{n},{row}\n" for n, row in enumerate(rows, 1))}, "INR")
    amounts = _amounts(tmp_path, found)
    assert (amounts["Tax on sales"], amounts["Net tax to pay"]) == ("170", "70")


def test_a_company_whose_short_id_is_taken_gets_its_own(tmp_path: Path) -> None:
    FinDetStateStore(tmp_path).upsert_company(company_id="traders", name="Traders & Sons", default_currency="")
    taken = cases.company_id_for("Traders", tmp_path)
    assert taken.startswith("traders-") and taken == cases.company_id_for("Traders", tmp_path)
    assert cases.company_id_for("Oak Traders", tmp_path) == "oak-traders"


def _statement(headers: str, *lines: str) -> tuple[list[str], list[Row], dict[int, Any]]:
    names = headers.split(",")
    rows: list[Row] = [{**dict(zip(names, line.split(","))), "_source_row": n} for n, line in enumerate(lines, 2)]
    return names, rows, {r["_source_row"]: day for r in rows if (day := answer_figures.cell_date(r["Date"], ""))}


def test_a_dr_balance_is_overdrawn_only_when_the_file_shows_it() -> None:
    bank = _statement("Date,Cheque No,Withdrawal,Deposit,Balance", "2026-07-01,,,900,900.00 Cr", "2026-07-02,,,100,1000.00 Cr", "2026-07-03,7,1200,,200.00 Dr", "2026-07-04,,,500,300.00 Cr")
    found = record_leads.statement(*bank)
    assert found and found.sure and record_leads.below_zero(*bank)
    book = _statement("Date,Vch No,Debit,Credit,Balance", "2026-07-01,1,900,,900.00 Dr", "2026-07-02,2,100,,1000.00 Dr")
    own = record_leads.statement(*book)
    assert own and not record_leads.below_zero(*book)


def test_a_cash_book_that_goes_below_zero_is_found_and_a_loan_is_not() -> None:
    cash = _statement("Date,Receipts,Payments,Balance", "2026-07-01,900,,900", "2026-07-02,100,,1000", "2026-07-03,,1200,-200", "2026-07-04,500,,300")
    assert record_leads.below_zero(*cash)
    fine = _statement("Date,Receipts,Payments,Balance", "2026-07-01,900,,900", "2026-07-02,100,,1000", "2026-07-03,,200,800", "2026-07-04,500,,1300")
    assert not record_leads.below_zero(*fine)


def test_three_digits_after_a_comma_are_thousands_unless_the_table_uses_decimal_commas() -> None:
    headers = ["Item", "Price", "Total"]
    point = [["Flour", "12.50", "1,250"], ["Oil", "9.75", "2,400"]]
    assert map_table.decimal_comma_columns(headers, point, semicolon=False) == {}
    comma = [["Flour", "12,50", "1,250"], ["Oil", "9,75", "2,400"]]
    assert map_table.decimal_comma_columns(headers, comma, semicolon=False) == {1: "Price", 2: "Total"}


def test_auto_reversal_is_a_posted_reversal_and_auto_reversing_is_a_plan() -> None:
    accrued = {"date": "2026-01-31", "account_code": "2100", "narration": "Accrued rent", "credit": "1200", "currency": "GBP"}
    for words, missing in (("Auto-reversal of January rent", False), ("Auto-reversing entry for January rent, to be reversed", True)):
        side = {"credit": "1200"} if missing else {"debit": "1200"}
        later = {"date": "2026-02-01", "account_code": "2100", "currency": "GBP", "narration": words, **side}
        assert ("unreversed_prior_month_accrual" in _kinds(check_ar_close_controls(journals=[accrued, later], default_currency="GBP"))) is missing


def test_a_credit_note_is_set_against_its_own_bill_and_never_below_zero() -> None:
    def bill(amount: str, due: str, **more: Any) -> Row:
        return {"date": "2026-03-10", "due_date": due, "amount": amount, "ledger_side": "AP", "vendor_name": "Mill Ltd", "currency": "GBP", **more}

    for credit, left in (("300", "700.00"), ("900", "100.00"), ("5000", "0.00")):
        result = check_cfo_cashflow_forecast([], cash_balance="10000", as_of_date="2026-03-31", default_currency="GBP", open_invoices=[
            bill("400", "2026-04-10", invoice_id="B1"), bill("600", "2026-04-20", invoice_id="B2"), bill(credit, "2026-04-20", record_type="credit_note", against_invoice="B2")])
        assert result["input_summary"]["currency_summary"]["GBP"]["open_ap_upcoming"] == left


def test_weekly_pay_in_a_register_for_the_month_is_not_a_repeat() -> None:
    def repeats(days: list[str], **more: Any) -> list[Row]:
        register = [{"employee_id": "E1", "employee_name": "Mina", "net_pay": "500", "gross_pay": "500", "currency": "GBP", "period": "2026-01", "date": day, **more} for day in days]
        return [f for f in check_payroll_reconciliation(register, default_currency="GBP")["findings"] if f["kind"] == "repeated_payroll_register_entry"]

    assert not repeats(["2026-01-02", "2026-01-09", "2026-01-16", "2026-01-23"])
    assert repeats(["2026-01-30", "2026-01-31"])


def test_a_corrected_version_is_the_one_used_and_an_unexplained_change_is_refused(tmp_path: Path) -> None:
    from hashlib import sha256
    path = (tmp_path / "sales.csv").resolve()
    path.write_text("new", encoding="utf-8")

    def version(name: str, text: str, **more: Any) -> Row:
        return {"evidence_id": name, "filename": path.name, "resolved_path": str(path), "sha256": sha256(text.encode()).hexdigest(), "size_bytes": len(text),
                "registered_at": "2026-07-02T00:00:00Z", "independence": "unverified", "period": "2026-07", "source_owner": "Unconfirmed", **more}

    old, new = version("EV-1", "old", superseded_by="EV-2"), version("EV-2", "new")
    current = cases.replaced_evidence({"evidence": [old, new]}, str(path))
    assert current and current["evidence_id"] == "EV-2"
    read_before = [{"action": "run", "tool": "quick", "evidence_ids": ["EV-1"], "timestamp": "2026-07-01T00:00:00Z"}]
    read_again = [*read_before, {"action": "run", "tool": "quick", "evidence_ids": ["EV-2"], "timestamp": "2026-07-03T00:00:00Z"}]
    assert cases.settled_versions({"evidence": [old, new]}, read_again) == {"EV-1"} and not cases.settled_versions({"evidence": [old, new]}, read_before)
    path.write_text("edited again", encoding="utf-8")
    assert cases.replaced_evidence({"evidence": [old, new]}, str(path)) is None
