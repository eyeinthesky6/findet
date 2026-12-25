"""What code decides and what the agent decides: true statements pass with a note, and statements the records contradict are refused."""
import sys
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import quick_answer  # noqa: E402
import record_leads  # noqa: E402
from answer_wording import direction_problems  # noqa: E402
from pdf_access import pdf_reader_status  # noqa: E402

FILES = {
    "bank/August.csv": "Date,Details,Withdrawal,Deposit,Balance\n2026-08-01,Opening,,,900000\n2026-08-05,Steelmart SM-441,236000,,664000\n"
                       "2026-08-21,Steelmart SM-441,236000,,428000\n2026-08-28,Rent August,90000,,338000\n",
    "books/profit and loss.csv": "Account,Aug 2026 INR,Aug 2026 budget INR\nSales,500000,520000\nMarketing,-150000,-40000\nRent,-90000,-90000\nNet profit,-193000,65000\n",
    "plans/payments due Sept 2026.csv": "Due date,Pay to,Amount INR\n2026-09-07,Acrylic World AW-66,306800\n2026-09-15,PF August,72000\n",
    "sales/invoices.csv": "Date,Invoice,Customer,Total INR,Due,Status\n2026-04-02,INV-790,Zenith Hotels,472000,2026-05-02,Open\n"
                          "2026-08-26,INV-807,Lakeview Mall,365800,2026-09-25,Open\n",
    "letters/accountant.txt": "Please send the loan papers by 12 September.\nThe August bill covers 1,000 parcels.\n",
    "letters/Zenith.txt": "The snag list on kiosk 3 is still open.\nWe offer to repay over 4 years.\n",
    "notes/summary.txt": "July gross margin 71%.\nSales carry tax at 18%.\n",
}
DUE = {"label": "PF August", "from": "payments due Sept 2026.csv", "where": {"Pay to": "PF August"}, "column": "Amount INR"}
ACRYLIC = {"label": "Acrylic bill", "from": "payments due Sept 2026.csv", "row": 2, "column": "Amount INR"}
ZENITH = {"label": "Zenith bill", "from": "invoices.csv", "row": 2, "column": "Total INR"}
STEEL = {"label": "Steelmart payment", "from": "August.csv", "row": 3, "column": "Withdrawal"}
RENT = {"label": "Rent", "from": "August.csv", "row": 5, "column": "Withdrawal"}
NET = {"label": "Result", "from": "profit and loss.csv", "row": 5, "column": "Aug 2026 INR"}


def check(folder: Path, answer: str, *figures: dict[str, Any], country: str = "") -> dict[str, Any]:
    for name, text in FILES.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return quick_answer.run_unsaved({"question": "What needs doing?", "business": "Example Traders", "period": "2026-08", "currency": "INR", "country": country,
                                     "records": str(folder), "figures": list(figures or [DUE]), "answer": answer})


@pytest.mark.parametrize(("answer", "figures", "note"), [
    ("The accountant needs the loan papers by 12 September 2026.", [], "accountant.txt"),
    ("Zenith is waiting for the snag on kiosk 3.", [], "Zenith.txt"),
    ("Zenith offers to repay over 4 years.", [], "Zenith.txt"),
    ("The summary gives a gross margin of 71%.", [], "summary.txt"),
    ("The courier billed 1,000 parcels.", [], "accountant.txt"),
    ("Steelmart was paid {Steelmart payment} on 5 and again on 21 August.", [STEEL], "no currency"),
    ("Zenith Hotels still owes {Zenith bill} on INV-790.", [ZENITH], ""),
    ("August made a loss of {Loss}.", [NET, {"label": "Loss", "calc": "0 - {Result}"}], ""),
    ("The list leaves out September rent. I assume it is {Rent} again, as in August.", [RENT], ""),
    ("Steelmart took {Steelmart payment} on 5 August 2026. The Steelmart bill was paid once before the August order.", [STEEL], ""),
])
def test_a_true_statement_passes_and_the_agent_sees_where_it_stands(tmp_path: Path, answer: str, figures: list[dict[str, Any]], note: str) -> None:
    result = check(tmp_path, answer, *figures)
    assert result["passed"], result["fix_all_of_these"]
    assert note in " ".join(result.get("check", []))


@pytest.mark.parametrize(("answer", "figures"), [
    ("The PF of {PF August} is due on 23 September 2026.", [DUE]),
    ("Acrylic World {Acrylic bill} is due on 25 September 2026.", [ACRYLIC]),
    ("The Acrylic World bill is due on 25 September 2026.", [ZENITH, ACRYLIC]),
    ("GST is due on 7 September 2026.", []),
    ("Zenith is waiting for the snag on kiosk 5.", []),
    ("Zenith offers to repay over 6 years.", []),
    ("The gross margin was 58%.", []),
    ("The gross margin was 18%.", []),  # 18% is written in the notes, but as a tax rate.
    ("The courier billed 1,250 parcels.", []),
    ("Steelmart was paid {Steelmart payment} on 6 and again on 21 August.", [STEEL]),
    ("August sales were {Zenith bill} on INV-790.", [ZENITH]),
    ("Zenith Hotels owes {Zenith bill}.", [ZENITH]),
    ("August made a profit of {Result}.", [NET]),
    ("The PF of {PF August} has been paid.", [DUE]),  # A list of what is due shows nothing paid.
    ("Costs were {X}.", [RENT, {"label": "X", "calc": "{Rent} * 3.7"}]),
    ("Costs were {X}.", [RENT, {"label": "X", "calc": "{Rent} * 0"}]),
    ("New shelves would cost {Guess}. Buy them in October.", [{"label": "Guess", "assume": 5000, "why": "a guess", "kind": "amount"}]),
])
def test_a_statement_the_records_do_not_support_is_refused(tmp_path: Path, answer: str, figures: list[dict[str, Any]]) -> None:
    result = check(tmp_path, answer, *figures)
    assert not result["passed"] and result["fix_all_of_these"]


def test_an_overall_answer_is_asked_to_name_the_overspend(tmp_path: Path) -> None:
    check(tmp_path, "")
    result = quick_answer.run_unsaved({"question": "How are we doing?", "business": "Example Traders", "period": "2026-08", "currency": "INR",
                                       "records": str(tmp_path), "figures": [NET]})
    [need] = [n for n in result["answer_must"] if "budget" in n]
    assert "Marketing -150,000 against -40,000 (row 3)" in need and "Net profit" not in need


def test_a_payment_list_is_totalled_for_the_month_it_falls_due(tmp_path: Path) -> None:
    listed = {"label": "September payments", "from": "payments due Sept 2026.csv", "sum": "Amount INR", "months": "2026-09"}
    assert check(tmp_path, "The September list totals {September payments}.", listed)["passed"]
    assert "2026-09" in str(check(tmp_path, "The list totals {September payments}.", {**listed, "months": "2026-08"})["fix_all_of_these"])


def test_a_past_day_without_a_year_stays_in_the_past(tmp_path: Path) -> None:
    (tmp_path / "staff").mkdir()
    (tmp_path / "staff" / "list.csv").write_text("Name,Last day\nRavi,2026-07-31\n", encoding="utf-8")
    assert check(tmp_path, "Ravi left on 31 July.")["passed"]


def test_a_new_clause_is_not_a_comparison() -> None:
    def amount(text: str, raw: str, value: int) -> dict[str, Any]:
        return {"span": (text.index(raw), text.index(raw) + len(raw)), "raw": raw, "value": Decimal(value), "kind": "amount"}

    text = "That is INR 290 more than the bank holds, so you would depend on INR 1298 from customers."
    assert not direction_problems(text, [amount(text, "INR 290", 290), amount(text, "INR 1298", 1298)])
    text = "Sales were INR 290, higher than INR 1298 in July."
    assert direction_problems(text, [amount(text, "INR 290", 290), amount(text, "INR 1298", 1298)])


def test_an_official_due_date_needs_no_company_record(tmp_path: Path) -> None:
    # 7 September is also the day of a supplier's bill, which has nothing to do with the tax.
    said = "Salary tax (TDS) for August is due on {} September 2026."
    assert check(tmp_path, said.format(7), country="IN")["passed"]
    assert not check(tmp_path, said.format(9), country="IN")["passed"]
    assert not check(tmp_path, "PF is due on 7 September 2026, and so is the salary tax.", country="IN")["passed"]


def test_an_earlier_saved_answer_does_not_prove_a_number(tmp_path: Path) -> None:
    saved = tmp_path / "work" / "findet-cases" / "one"
    saved.mkdir(parents=True)
    (saved / "answer.txt").write_text("The gross margin was 58%. Repay over 6 years by 23 September 2026.", encoding="utf-8")
    assert not check(tmp_path, "The gross margin was 58%.")["passed"]
    assert not check(tmp_path, "Zenith offers to repay over 6 years.")["passed"]


def test_folders_that_state_two_currencies_settle_nothing(tmp_path: Path) -> None:
    (tmp_path / "abroad").mkdir()
    (tmp_path / "abroad" / "sales.csv").write_text("Date,Total USD\n2026-08-02,100\n", encoding="utf-8")
    result = check(tmp_path, "Rent was {Rent}.", RENT)
    assert not result["passed"] and "currency_from" in str(result["fix_all_of_these"])


def test_a_wrong_row_number_is_answered_with_the_right_one(tmp_path: Path) -> None:
    result = check(tmp_path, "", {"label": "Papers", "from": "Zenith.txt", "row": 2, "value": 9, "kind": "count"},
                   {"label": "Zenith bill", "from": "invoices.csv", "row": 3, "value": 472000})
    assert "It is in row 2." in str(result["fix_all_of_these"])


def test_the_first_look_names_the_lines_furthest_from_the_budget() -> None:
    headers = ("Account", "Actual", "Budget")
    rows = [{"_source_row": n, "Account": a, "Actual": b, "Budget": c} for n, (a, b, c) in enumerate(
        [("Sales", "500", "520"), ("Marketing", "150", "40"), ("Rent", "90", "90"), ("Repairs", "30", "0")], 2)]
    [lead] = record_leads.far_from_budget(headers, rows)
    assert "Marketing 150 against 40 (row 3); Repairs 30 against 0 (row 5)" in lead and "Sales" not in lead and "Rent" not in lead
    assert not record_leads.far_from_budget(("Account", "June", "Budget"), [{**r, "June": r["Actual"]} for r in rows])


def _pdf(lines: list[str]) -> bytes:
    text = "BT /F1 12 Tf 72 720 Td " + " ".join(f"({line}) Tj 0 -16 Td" for line in lines) + " ET"
    parts = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
             "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             f"<</Length {len(text)}>>\nstream\n{text}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    body, at = "%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        at.append(len(body))
        body += f"{n} 0 obj\n{part}\nendobj\n"
    table = "".join(f"{a:010d} 00000 n \n" for a in at)
    return (body + f"xref\n0 6\n0000000000 65535 f \n{table}trailer<</Size 6/Root 1 0 R>>\nstartxref\n{len(body)}\n%%EOF").encode()


def test_a_date_in_a_word_or_pdf_letter_is_found(tmp_path: Path) -> None:
    said = "The landlord wants an answer by {} October 2026."
    assert not check(tmp_path, said.format(9))["passed"]
    with zipfile.ZipFile(tmp_path / "letters" / "landlord.docx", "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Please answer by 9 </w:t></w:r><w:r><w:t>October 2026.</w:t></w:r></w:p></w:body></w:document>")
    (tmp_path / "letters" / "broken.docx").write_bytes(b"not a letter")
    result = check(tmp_path, said.format(9))
    assert result["passed"] and "landlord.docx" in str(result["check"])
    assert not check(tmp_path, said.format(10))["passed"]
    if pdf_reader_status()["digital_pdf_ready"]:
        (tmp_path / "letters" / "lease.pdf").write_bytes(_pdf(["Reply needed by 10 October 2026."]))
        result = check(tmp_path, said.format(10))
        assert result["passed"] and "lease.pdf" in str(result["check"])


def test_rows_named_as_a_source_need_no_figure(tmp_path: Path) -> None:
    assert check(tmp_path, "Steelmart was paid {Steelmart payment} twice (August bank file, rows 3 and 4).", STEEL)["passed"]
    assert not check(tmp_path, "Steelmart was paid {Steelmart payment} twice (August bank file, rows 3 and 400).", STEEL)["passed"]


def test_an_undated_file_named_for_a_quarter_covers_that_quarter(tmp_path: Path) -> None:
    (tmp_path / "tax").mkdir()
    (tmp_path / "tax" / "GST purchases Apr-Jun.csv").write_text("Supplier,GST INR\nA,100\nB,200\n", encoding="utf-8")
    listed = {"label": "GST listed", "from": "GST purchases Apr-Jun.csv", "sum": "GST INR", "months": "2026-04 to 2026-06"}
    assert check(tmp_path, "The April to June list supports {GST listed} of GST.", listed)["passed"]
    assert not check(tmp_path, "The list supports {GST listed} of GST.", {**listed, "months": "2026-04 to 2026-07"})["passed"]
