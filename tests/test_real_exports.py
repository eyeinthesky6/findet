"""Files as programs and people really export them: titles above the table, dates, several sheets, folders inside folders."""
import io
import json
import os
import sys
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import answer_figures as figures  # noqa: E402
import answer_rows  # noqa: E402
import discover  # noqa: E402
import finance_operations  # noqa: E402
import map_table  # noqa: E402
import quick_answer  # noqa: E402
import record_leads  # noqa: E402
from finmath import FinDataError  # noqa: E402

D = "date"  # A cell written as (number, D) is a number that Excel shows as a date.
TITLES: list[list[Any]] = [["Example Traders Ltd"], ["Sales from 1 Aug 2026"], []]
SALES: list[list[Any]] = [["Date", "Invoice No", "Customer", "Amount"], [(46235, D), "S-1", "Asha", 100], [(46236, D), "S-2", "Ben", 250.5],
                          [(46237, D), "S-3", "Asha", 49.5], ["Total", "", "", 400]]


def workbook(path: Path, sheets: dict[str, list[list[Any]]], *, date1904: bool = False) -> Path:
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def cell(value: Any) -> str:
        if isinstance(value, tuple):
            return f'<c s="1"><v>{value[0]}</v></c>'
        if isinstance(value, str):
            return f'<c t="inlineStr"><is><t>{escape(value)}</t></is></c>' if value else "<c/>"
        return f"<c><v>{value}</v></c>"

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><workbookPr date1904="{int(date1904)}"/><sheets>' + "".join(
            f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
            f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)) + "</Relationships>")
        z.writestr("xl/styles.xml", f'<styleSheet xmlns="{main}"><numFmts><numFmt numFmtId="164" formatCode="dd\\-mmm\\-yy"/></numFmts>'
                                    '<cellXfs><xf numFmtId="0"/><xf numFmtId="164"/></cellXfs></styleSheet>')
        for i, rows in enumerate(sheets.values(), 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{main}"><sheetData>' + "".join(
                f'<row r="{n}">{"".join(map(cell, r))}</row>' for n, r in enumerate(rows, 1)) + "</sheetData></worksheet>")
    return path


def ask(records: Path, figure: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return quick_answer.run({"question": "What did we sell in August?", "business": "Example Traders", "period": "2026-08", "currency": "not stated",
                             "records": str(records), "figures": [{"label": "Sales", **figure}], **changes})


def test_a_titled_workbook_is_read_from_its_real_heading(tmp_path: Path) -> None:
    path = workbook(tmp_path / "Sales.xlsx", {"Sales": TITLES + SALES})
    headers, rows = figures.table(path)
    assert headers == ("Date", "Invoice No", "Customer", "Amount")
    assert [r["Date"] for r in rows[:3]] == ["2026-08-01", "2026-08-02", "2026-08-03"]
    assert [r["_source_row"] for r in rows] == [5, 6, 7, 8]
    assert (figures.layout(path).heading_row, figures.layout(path).titles) == (4, ("Example Traders Ltd", "Sales from 1 Aug 2026"))
    result = ask(tmp_path, {"from": "Sales.xlsx", "sum": "Amount"})
    assert result["figures"] == {"Sales": "400"} and "row 8" in result["check"][0]
    assert ask(tmp_path, {"from": "Sales.xlsx", "row": 6, "column": "Amount"})["figures"] == {"Sales": "250.50"}
    wrong = ask(tmp_path, {"from": "Sales.xlsx", "row": 3, "column": "Amount"})
    assert "run from 5 to 8" in wrong["fix_all_of_these"][0]["problem"]


def test_a_bank_statement_with_account_lines_and_a_footer(tmp_path: Path) -> None:
    (tmp_path / "bank.csv").write_text(
        "EXAMPLE BANK\nAccount No :,XX5530\nBranch : High Street\n\nDate,Narration,Withdrawal,Deposit,Balance\n"
        "03-Aug-26,Rent,500,,1500\n04-Aug-26,Asha,,100,1600\n05-Aug-26,Fee,10,,1590\n*** End of statement ***\n", encoding="utf-8")
    headers, rows = figures.table(tmp_path / "bank.csv")
    assert headers == ("Date", "Narration", "Withdrawal", "Deposit", "Balance")
    assert figures.file_dates(tmp_path / "bank.csv")[0] == "Date" and figures.source_months(tmp_path / "bank.csv") == ["2026-08"]
    assert ask(tmp_path, {"from": "bank.csv", "sum": "Withdrawal"})["figures"] == {"Sales": "510"}


@pytest.mark.parametrize("rows, expected", [
    ([["Name", "Pay"], ["Asha", "10"], ["Ben", "20"]], 0),
    ([["Item"], ["Tea"], ["Salt"]], 0),
    ([["Emp", "2026-04", "2026-05"], ["Asha", "1", "2"], ["Ben", "3", "4"]], 0),
    ([["1", "Asha", "10"], ["2", "Ben", "20"], ["3", "Cy", "30"]], 0),
    ([["Example Ltd"], ["Line", "Apr-26", "May-26", "Total"], ["Rent", "1", "2", "3"], ["Pay", "3", "4", "7"]], 1),
    ([["Pay sheet"] * 4, ["Code", "Name", "Days", "Net"], ["1", "Asha", "30", "10"], ["2", "Ben", "30", "20"]], 1),
    ([["Example Ltd"], ["Customer", "0-30", "31-60", ">90"], ["Asha", "1", "2", "3"], ["Ben", "4", "5", "6"]], 1),
    ([["Example Ltd"], ["1", "Asha", "10"], ["2", "Ben", "20"]], 0),
    ([["Only a title"]], 0), ([], 0),
])
def test_heading_row(rows: list[list[str]], expected: int) -> None:
    assert map_table.find_heading_row(list(enumerate(rows, 1))) == expected


def test_dates_follow_the_cell_format_and_mapping_keeps_the_stored_number(tmp_path: Path) -> None:
    path = workbook(tmp_path / "a.xlsx", {"S": [["When", "Units"], [(46235, D), 46235], [(46235.5, D), 0.30000000000000004]]})
    _, rows = figures.table(path)
    assert [(r["When"], r["Units"]) for r in rows] == [("2026-08-01", "46235"), ("2026-08-01 12:00", "0.3")]
    assert map_table._read_raw_table(path)["records"][0]["When"] == "46235"
    old_mac = workbook(tmp_path / "b.xlsx", {"S": [["When", "Units"], [(44773, D), 1], [(44774, D), 2]]}, date1904=True)
    assert figures.table(old_mac)[1][0]["When"] == "2026-08-01"
    for code, is_date in {"dd/mm/yyyy": True, "[$-409]mmm\\-yy;@": True, "h:mm": False, '#,##0.00 "days"': False, "[Red]0.00": False, "General": False}.items():
        assert map_table._is_date_format(code) is is_date, code


def test_every_sheet_is_listed_and_can_be_named(tmp_path: Path) -> None:
    pay = [["Pay sheet"], ["Name", "Department", "Net Pay"]]
    workbook(tmp_path / "Pay.xlsx", {"Jul-26": [*pay, ["Asha", "Shop", 10], ["Ben", "Shop", 20]], "Aug-26": [*pay, ["Asha", "Shop", 11], ["Ben", "Shop", 22]],
                                     "Notes": [["Joined", "Reason"], ["Cy", "Cover"]], "Blank": []})
    files = discover.profile_folder(tmp_path)["files"]
    assert set(files) == {"Pay.xlsx", "Pay.xlsx#Aug-26", "Pay.xlsx#Notes"}
    assert files["Pay.xlsx"]["sheet"] == "Jul-26" and files["Pay.xlsx#Aug-26"]["months"].startswith("2026-08")
    figure = {"from": "Pay.xlsx", "sum": "Net Pay"}
    assert ask(tmp_path, {**figure, "sheet": "aug-26"})["figures"] == ask(tmp_path, {**figure, "from": "Pay.xlsx#Aug-26"})["figures"] == {"Sales": "33"}
    unnamed = ask(tmp_path, {**figure, "months": "2026-07"})
    assert unnamed["figures"] == {"Sales": "30"} and "first sheet, 'Jul-26'" in unnamed["check"][0] and "Aug-26" in unnamed["check"][0]
    assert "Its sheets are: Jul-26, Aug-26" in ask(tmp_path, {**figure, "sheet": "Sep-26"})["fix_all_of_these"][0]["problem"]
    assert "Add \"sheet\"" in ask(tmp_path, {"from": "Pay.xlsx", "count": "rows", "where": {"Reason": "Cover"}})["fix_all_of_these"][0]["problem"]


def test_an_answer_from_a_later_sheet_is_saved_and_reviewed(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    records = tmp_path / "records"
    workbook(records / "deep" / "deeper" / "Sales.xlsx", {"July": [["Customer", "Amount"], ["Asha", 5], ["Ben", 6]], "August": TITLES + SALES})
    result = ask(records, {"from": "Sales.xlsx", "sheet": "August", "sum": "Amount"}, answer="August sales were {Sales}.")
    assert result["passed"], result
    assert "Sales.xlsx#August, 3 rows (5 to 7)" in result["working"]["Sales"]
    manifest = json.loads(next(tmp_path.glob("findet-cases/*/evidence-manifest.json")).read_text(encoding="utf-8"))
    assert [Path(e["resolved_path"]).name for e in manifest["evidence"]] == ["Sales.xlsx"]
    assert ask(records, {"from": "Sales.xlsx", "sheet": "August", "sum": "Amount"}, answer="Invoice S-2 is part of August sales of {Sales}.")["passed"]


def test_inner_folders_are_covered_and_everything_else_is_named(tmp_path: Path) -> None:
    for name in ("a.csv", "one/b.csv", "one/two/three/c.csv", ".hidden/d.csv"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("Name,Pay\nAsha,1\nBen,2\n", encoding="utf-8")
    (tmp_path / "one" / "note.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "nested.json").write_text('{"data": {"docs": []}}', encoding="utf-8")
    (tmp_path / "huge.csv").write_bytes(b"a,b\n" + b"1,2\n" * 1_100_000)
    found = discover.profile_folder(tmp_path)
    assert {"a.csv", "one/b.csv", "one/two/three/c.csv", "nested.json"} == set(found["files"])
    assert "not_read" in found["files"]["nested.json"]
    assert found["not_in_this_summary"] == {".": {"huge.csv (too large for this summary)": 1}, "one": {".txt": 1}}


def test_a_unit_in_the_title_must_be_applied(tmp_path: Path) -> None:
    workbook(tmp_path / "TB.xlsx", {"S": [["Example Ltd"], ["(Rs. in lakhs)"], ["Head", "Note", "Amount"], ["Rent", "a", 2], ["Pay", "b", 3]]})
    assert 'says its amounts are in lakhs' in ask(tmp_path, {"from": "TB.xlsx", "sum": "Amount"}, currency="INR")["fix_all_of_these"][0]["problem"]
    assert ask(tmp_path, {"from": "TB.xlsx", "sum": "Amount", "unit": "lakhs"}, currency="INR")["figures"] == {"Sales": "₹5,00,000"}
    assert ask(tmp_path, {"from": "TB.xlsx", "sum": "Amount", "unit": "whole"}, currency="INR")["figures"] == {"Sales": "₹5"}
    for title, unit in {"Cash credit limit Rs 2.5 crore": "", "All amounts in £ '000": "thousands", "Figures in USD millions": "millions", "Sales in August": ""}.items():
        assert answer_rows.title_unit([title]) == unit, title
    assert discover.profile_folder(tmp_path)["files"]["TB.xlsx"]["amounts_in"] == "lakhs"


def test_leads_point_to_rows_without_a_conclusion(tmp_path: Path) -> None:
    bills = "Bill No,Date,Supplier,Amount\n" + "".join(f"B-{n:03d},{1 + n % 28:02d}-Aug-26,S{n % 7},{100 + n}\n" for n in range(1, 61) if n != 40)
    (tmp_path / "bills.csv").write_text(bills + "B-005,28-Aug-26,S5,105\nX-9,20-Aug-26,S3,117\n", encoding="utf-8")
    balance, lines = 1000, []
    for n in range(1, 13):
        balance += 10 + (7 if n == 6 else 0)
        lines.append(f"{n:02d}-Aug-26,x,,10,{balance}\n")
    (tmp_path / "bank.csv").write_text("Date,Narration,Paid,Received,Balance\n" + "".join(lines), encoding="utf-8")
    (tmp_path / "Trial balance.csv").write_text("Particulars,Debit,Credit\nCash,10,\nSales,,9\nRent,3,\n", encoding="utf-8")
    for month in ("04", "05", "07", "08"):
        (tmp_path / f"return_{month}2026.txt").write_text("x", encoding="utf-8")
    text = "\n".join(discover.profile_folder(tmp_path)["look_into"])
    for part in ("Bill No B-005 is in rows 6, 61 for the same supplier", "skips B-040", "S3 117 in rows 18, 62", "Balance in row 7 does not follow from the row above. It is off by 7.",
                 "Total Debit and total Credit differ by 4", "but not for 2026-06"):
        assert part in text, text


def test_monthly_names_and_ranges() -> None:
    names = {"GSTR2B_X_062026": "2026-06", "pay 2026-06": "2026-06", "Pay Jun-26": "2026-06", "Sales Apr-Nov 2026": "", "Bank Apr 2026 to Jun 2026": "", "PO 1047": ""}
    assert {n: record_leads.month_named(n) for n in names} == names


def test_a_first_review_needs_no_workspace_and_keeps_nothing(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    records = tmp_path / "records"
    workbook(records / "Sales.xlsx", {"Sales": TITLES + SALES})
    profile = discover.profile_folder(records)
    assert "first review" in profile["if_no_question_was_asked"]
    assert "suspicious transactions" in profile["if_no_question_was_asked"]
    assert profile["next"].index("finance-department.md") < profile["next"].index("quick_answer.py")
    assert finance_operations.main(["next", "--brief"]) == 0
    assert "Do not ask for a workspace first" in json.loads(capsys.readouterr().out)["next"]
    assert finance_operations.main(["next", "--advance"]) != 0
    capsys.readouterr()
    before = sorted(p for p in tmp_path.rglob("*"))
    request = {"question": "What did we sell in August?", "business": "Example Traders", "period": "2026-08", "currency": "not stated", "records": str(records),
               "figures": [{"label": "Sales", "from": "Sales.xlsx", "sum": "Amount"}], "answer": "August sales were {Sales}."}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(request).encode())))
    assert quick_answer.main(["--file", "-", "--no-save"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["passed"] and result["saved"] is False and "saved_file" not in result and "August sales were 400." in result["owner_text"]
    assert "FINDET_WORKSPACE" not in os.environ and sorted(p for p in tmp_path.rglob("*")) == before
    refused = quick_answer.run_unsaved({**request, "answer": "August sales were 999."})
    assert refused["passed"] is False
    with pytest.raises(FinDataError, match="has to be saved"):
        quick_answer.run_unsaved({**request, "remember": {"a": "b"}})


def test_overdue_is_judged_at_the_end_of_the_records_not_of_a_loan_schedule(tmp_path: Path) -> None:
    (tmp_path / "open bills.csv").write_text("Customer,Bill,Bill Date,Due Date,Pending\nA,1,2026-07-01,2026-07-20,5\nB,2,2026-07-02,2026-10-30,6\n", encoding="utf-8")
    (tmp_path / "sales.csv").write_text("Date,No,Amount\n2026-07-01,1,5\n2026-07-09,2,6\n", encoding="utf-8")
    (tmp_path / "loan.csv").write_text("Date,Instalment\n" + "".join(f"20{y}-04-01,5\n" for y in range(27, 34)), encoding="utf-8")
    assert any("1 of 2 rows were past Due Date on 2026-07-31. Their Pending adds up to 5" in x for x in discover.profile_folder(tmp_path)["look_into"])


def test_a_folder_that_cannot_be_opened_is_named(tmp_path: Path, monkeypatch: Any) -> None:
    (tmp_path / "locked").mkdir()
    (tmp_path / "a.csv").write_text("Name,Pay\nAsha,1\n", encoding="utf-8")
    real = Path.iterdir

    def deny(self: Path) -> Any:
        if self.name == "locked":
            raise PermissionError(self)
        return real(self)

    monkeypatch.setattr(Path, "iterdir", deny)
    found = discover.profile_folder(tmp_path)
    assert list(found["files"]) == ["a.csv"] and found["folders_not_opened"] == ["locked"]


def test_a_large_folder_states_what_it_left_out(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(discover, "_MOST_TABLES", 2)
    for n in range(5):
        (tmp_path / f"{n}.csv").write_text("Name,Pay\nAsha,1\n", encoding="utf-8")
    found = discover.profile_folder(tmp_path)
    assert len(found["files"]) == 2 and found["tables_left_out"].startswith("3 more")


def test_a_wrong_path_never_becomes_another_folders_file(tmp_path: Path) -> None:
    (tmp_path / "M2").mkdir()
    (tmp_path / "M2" / "pay.csv").write_text("Name,Pay\nA,70\nB,80\n", encoding="utf-8")
    for source in ("M1/pay.csv", "../else/pay.csv", "M1\\pay.csv"):
        assert "No file" in ask(tmp_path, {"from": source, "sum": "Pay"})["fix_all_of_these"][0]["problem"]
    assert ask(tmp_path, {"from": "pay.csv", "sum": "Pay"})["figures"] == {"Sales": "150"}


def test_the_first_month_sheet_is_not_another_months_figure(tmp_path: Path) -> None:
    pay = [["Name", "Dept", "Net Pay"]]
    workbook(tmp_path / "Pay.xlsx", {"Apr-26": [*pay, ["A", "x", 10], ["B", "x", 20]], "Aug-26": [*pay, ["A", "x", 98], ["B", "x", 99]]})
    request = {"question": "What was August pay?", "business": "X", "period": "2026-08", "currency": "not stated", "records": str(tmp_path), "answer": "August pay was {Net pay}."}
    figure = {"label": "Net pay", "from": "Pay.xlsx", "sum": "Net Pay"}
    assert quick_answer.run_unsaved({**request, "figures": [figure]})["passed"] is False
    right = quick_answer.run_unsaved({**request, "figures": [{**figure, "sheet": "Aug-26"}]})
    assert right["passed"] and "197" in right["owner_text"]


def test_long_numbers_bank_statements_and_sheet_names(tmp_path: Path) -> None:
    workbook(tmp_path / "Books.xlsx", {"Cards": [["Name", "Card"], ["A", 4111111111111111], ["B", 4111111111111112]], "Debtors outstanding": [["Name", "Left"], ["A", 1]]})
    assert [r["Card"] for r in figures.table(tmp_path / "Books.xlsx")[1]] == ["4111111111111111", "4111111111111112"]
    assert figures.subject(tmp_path / "Books.xlsx#Debtors outstanding") == "Books Debtors outstanding" and figures.subject(tmp_path / "Books.xlsx") == "Books Cards"
    assert not answer_rows.is_books(("Date", "Particulars", "Debit", "Credit", "Closing"))
    assert answer_rows.is_books(("Date", "Particulars", "Vch No.", "Debit", "Credit", "Narration")) and answer_rows.is_books(("Particulars", "Debit", "Credit"))


def test_a_long_summary_is_shortened_and_says_so(tmp_path: Path) -> None:
    for n in range(60):
        (tmp_path / f"list {n:02d}.csv").write_text("Name,Role,Pay,Note\n" + "".join(f"Person {i},Role {i},{i},{'long words ' * 8}\n" for i in range(12)), encoding="utf-8")
    found = discover.profile_folder(tmp_path)
    assert len(found["files"]) == 60 and "left out" in found["shortened"] and len(json.dumps(found["files"])) < 26_000


def test_the_guide_starts_with_a_review_when_nothing_was_asked() -> None:
    guide = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
    section = guide.split("## Opened without a question")[1].split("\n## ")[0]
    assert guide.index("## Opened without a question") < guide.index("## Answer an ordinary question")
    assert "before asking anything" in section and "How are we doing?" in section and ".py" not in section
    guide = (Path(__file__).resolve().parents[1] / "references" / "checked-work.md").read_text(encoding="utf-8")
    section = guide.split("## Full checked review")[1].split("\n## ")[0]
    for part in ("before asking anything", "discover.py profile", "--no-save", '"question": "How are we doing?"'):
        assert part in section


def test_a_short_list_shows_repeats_overdrafts_and_late_customers(tmp_path: Path) -> None:
    (tmp_path / "bills.csv").write_text("Bill No,Supplier,Bill Date,Amount\nP-1,Pine,2026-04-04,8400\nP-1,Pine,2026-04-04,8400\nH-7,Hale,2026-04-18,2150\nP-2,Pine,2026-05-09,9100\n", encoding="utf-8")
    (tmp_path / "bank.csv").write_text(
        "Date,Details,Money out,Money in,Balance\n01/04/2026,Opening,,,31500\n08/04/2026,Pine P-1,8400,,23100\n15/04/2026,Pine P-1,8400,,14700\n"
        "17/04/2026,Loan 4471,500,,14200\n17/05/2026,Loan 4471,500,,13700\n18/05/2026,Fuel,90,,13610\n19/05/2026,Fuel,90,,13520\n29/05/2026,Payroll,13870,,-350\n30/05/2026,Sale 9,,900,550\n", encoding="utf-8")
    (tmp_path / "invoices.csv").write_text("Invoice,Customer,Invoice Date,Due,Amount,Received\nS-1,A,2026-04-02,2026-05-12,100,100\nS-2,B,2026-04-30,2026-05-14,140,20\nS-3,C,2026-05-10,2026-07-10,240,0\n", encoding="utf-8")
    text = "\n".join(discover.profile_folder(tmp_path)["look_into"])
    for part in ("Bill No P-1 is in rows 2, 3 for the same supplier", "8,400 left twice with the same details, in rows 3, 4, on 2026-04-08 and 2026-04-15",
                 "Balance went below zero in 1 of 9 rows. The lowest is -350 in row 9 on 2026-05-29", "1 of 3 rows were past Due on 2026-05-31. Their Amount less Received adds up to 120"):
        assert part in text, text
    assert "500 left" not in text and "90 left" not in text


def test_a_payroll_larger_than_the_cash_left_is_named(tmp_path: Path) -> None:
    rows = "Date,Details,Out,In,Balance\n2026-04-01,Opening,,,31500\n2026-04-30,Payroll April,11200,,1350\n2026-05-06,Sale,,18600,19950\n2026-05-29,Payroll May,11200,,8750\n"
    for last, short in ("5650", True), ("15650", False):
        (tmp_path / "bank.csv").write_text(rows.replace("Out,In", "Money out,Money in") + f"2026-06-19,Transfer,3000,,{last}\n", encoding="utf-8")
        text = "\n".join(discover.profile_folder(tmp_path).get("look_into", []))
        assert ("next due soon come to 11,200: Payroll 11,200 (last on 2026-05-29)" in text) is short, text


def test_an_order_with_several_lines_and_an_overdraft_account_are_not_reported(tmp_path: Path) -> None:
    (tmp_path / "bills.csv").write_text("Bill No,Supplier,Date,Item,Amount\nB1,X,2026-04-01,a,5\nB1,X,2026-04-01,b,6\nB2,X,2026-04-02,a,7\nB2,X,2026-04-02,b,8\n", encoding="utf-8")
    (tmp_path / "overdraft.csv").write_text("Date,Details,Paid,Received,Balance\n2026-04-01,x,5,,-5\n2026-04-02,y,5,,-10\n2026-04-03,z,,20,10\n", encoding="utf-8")
    assert "look_into" not in discover.profile_folder(tmp_path)


def test_a_row_number_written_inside_where_still_chooses_the_row(tmp_path: Path) -> None:
    (tmp_path / "bank.csv").write_text("Date,Details,Balance\n2026-08-01,a,10\n2026-08-02,b,7\n", encoding="utf-8")
    request = {"question": "What is in the bank?", "business": "Example Traders", "period": "2026-08", "currency": "not stated", "records": str(tmp_path),
               "figures": [{"label": "Bank balance", "from": "bank.csv", "where": {"row": "last"}, "column": "Balance"}], "answer": "The bank balance is {Bank balance}."}
    result = quick_answer.run_unsaved(request)
    assert result["passed"] and "balance is 7." in result["owner_text"]


def test_an_overall_answer_must_give_the_cash_facts(tmp_path: Path) -> None:
    (tmp_path / "bills.csv").write_text("Bill No,Supplier,Bill Date,Amount,Status\nP-1,Pine,2026-04-04,8400,Open\nH-7,Hale,2026-04-18,2150,Open\n", encoding="utf-8")
    # Two entries on one day, newest first, as many banks export them.
    (tmp_path / "bank.csv").write_text(
        "Date,Details,Money out,Money in,Balance\n2026-04-29,Sale,,900,550\n2026-04-29,Payroll,15050,,-350\n2026-04-15,Pine P-1,8400,,14700\n2026-04-08,Pine P-1,8400,,23100\n2026-04-01,Opening,,,31500\n", encoding="utf-8")
    facts = {fact.topic: fact.text for _, fact in figures.cash_facts(tmp_path)}
    assert set(facts) == {"paid twice", "below zero", "open but paid"} and "Do not count it as still owed" in facts["open but paid"]
    request: dict[str, Any] = {"question": "How are we doing?", "business": "Example Traders", "period": "2026-04", "currency": "not stated", "records": str(tmp_path),
               "figures": [{"label": "Bank balance", "from": "bank.csv", "row": 2, "column": "Balance"}, {"label": "Pine payment", "from": "bank.csv", "row": 4, "column": "Money out"},
                           {"label": "Lowest balance", "from": "bank.csv", "row": 3, "column": "Balance"}],
               "answer": "I cannot tell whether April made a profit or a loss, because there is no ledger. The bank balance is {Bank balance}. First, call Pine because we still owe {Pine payment}."}
    refused = quick_answer.run_unsaved(request)
    problems = json.dumps(refused["fix_all_of_these"])
    assert not refused["passed"] and all(part in problems for part in ("left twice", "went below zero", "marked Open"))
    request["answer"] = ("I cannot tell whether April made a profit or a loss, because there is no ledger. The bank balance is {Bank balance}. It was overdrawn at its lowest balance of {Lowest balance}. "
                         "First, call Pine because the bank shows its payment of {Pine payment} left twice.")
    told = quick_answer.run_unsaved(request)
    assert told["figures_passed"] and not told["passed"] and told["review"]["remaining"], told
    request["answer"] = request["answer"].replace(" It was overdrawn at its lowest balance of {Lowest balance}.", "")
    assert not quick_answer.run_unsaved(request)["figures_passed"]
    explained = quick_answer.run_unsaved({**request, "differences": {"bank.csv below zero": "The owner has an agreed overdraft."}})
    assert explained["figures_passed"] and not explained["review"]["complete"]


def test_a_bill_paid_twice_is_seen_when_the_bank_numbers_every_payment() -> None:
    headers = ["Date", "Narration", "Ref", "Withdrawal", "Deposit", "Balance"]

    def told(*lines: tuple[int, str, str, str]) -> list[str]:
        rows = [{"_source_row": n, "Date": f"2026-08-{day:02d}", "Narration": what, "Ref": ref, "Withdrawal": out, "Deposit": "", "Balance": "9000"}
                for n, (day, what, ref, out) in enumerate(lines, 2)]
        return [f.text for _, f in record_leads.paid_twice([("bank.csv", headers, rows, {n: date(2026, 8, line[0]) for n, line in enumerate(lines, 2)})])]

    found = told((5, "Pine Steel PS-41", "N501", "2360"), (6, "Rent", "N502", "900"), (21, "Pine Steel PS-41", "N567", "2360"))
    assert len(found) == 1 and "in rows 2, 4" in found[0]
    # Either order of the usual British headings is understood.
    for usual in (["Date", "Paid out", "Paid in", "Balance"], ["Date", "Paid in", "Paid out", "Balance"]):
        lines = [{"_source_row": 2, "Date": "2026-08-01", "Paid out": "", "Paid in": "50", "Balance": "150"},
                 {"_source_row": 3, "Date": "2026-08-02", "Paid out": "30", "Paid in": "", "Balance": "120"}]
        read = record_leads.statement(usual, lines, {2: date(2026, 8, 1), 3: date(2026, 8, 2)})
        assert read and [(e.out, e.into) for e in read.accounts[0]] == [(Decimal(0), Decimal(50)), (Decimal(30), Decimal(0))]
    # A different bill, a purchase without a bill number, cash from a machine and a later month are separate payments.
    assert not told((5, "Pine Steel PS-41", "N501", "2360"), (21, "Pine Steel PS-42", "N567", "2360"))
    assert not told((5, "Fuel", "N501", "2000"), (12, "Fuel", "N567", "2000"))
    assert not told((5, "ATM WDL 4471", "N501", "5000"), (12, "ATM WDL 4471", "N567", "5000"))
    assert not told((1, "Pine Steel PS-41", "N501", "2360"), (30, "Pine Steel PS-41", "N567", "2360"))
    # A reference typed by the owner that repeats still counts as part of the details.
    assert told((5, "Pine", "PS-41", "2360"), (9, "Oak", "OK-7", "90"), (15, "Pine", "PS-41", "2360"))
    assert not told((5, "Pine 9", "PS-41", "2360"), (9, "Oak", "OK-7", "90"), (15, "Pine 9", "PS-42", "2360"), (16, "Ash", "OK-7", "80"))
