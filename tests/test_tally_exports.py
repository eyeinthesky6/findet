"""Raw files as accounting programs and banks write them: group lines, day books, footers, European amounts and short dates."""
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

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import answer_figures as figures  # noqa: E402
import discover  # noqa: E402
import quick_answer  # noqa: E402
import record_leads  # noqa: E402

TRIAL_BALANCE = """Example Foods,,
Particulars,Debit,Credit
Capital,,5000
Share Capital,,5000
Bank Accounts,3000,
Oak Bank 5530,3000,
Sundry Debtors,900,
Pine Stores,1000,
Ash Traders,,100
Expenses,2000,
Rent,1500,
Power,500,
Income,,900
Sales,,900
Grand Total (ledgers),6000,6000
"""
DAY_BOOK = """Date,Particulars,Vch Type,Vch No.,Debit,Credit,Narration
2026-08-03,Pine Stores,Sales,S1,118,,August bill
,Sales,,,,100,
,Output tax,,,,18,
2026-08-20,Oak Bank,Receipt,R1,118,,Received
,Pine Stores,,,,118,
2026-09-02,Ash Traders,Sales,S2,50,,September bill
,Sales,,,,50,
"""


class Files(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def ask(self, items: list[dict[str, Any]], answer: str = "", **more: Any) -> dict[str, Any]:
        return quick_answer.run_unsaved({"question": "What needs doing?", "business": "Example Foods", "period": "2026-08", "currency": "not stated",
                                         "records": str(self.root), "figures": items, **({"answer": answer} if answer else {}), **more})

    def profile(self) -> dict[str, Any]:
        return discover.profile_folder(self.root)


class TallyTests(Files):
    def test_group_lines_and_the_grand_total_are_not_added_to_the_accounts(self) -> None:
        path = self.write("Trial Balance.csv", TRIAL_BALANCE)
        self.assertEqual(figures.file_totals(path).left_out, [3, 5, 7, 10, 13, 15])
        result = self.ask([{"label": "Debits", "from": path.name, "sum": "Debit", "months": "to date"}, {"label": "Credits", "from": path.name, "sum": "Credit", "months": "to date"}])
        self.assertEqual(result["figures"], {"Debits": "6,000", "Credits": "6,000"})

    def test_a_trial_balance_without_groups_or_with_a_group_that_does_not_agree_keeps_its_rows(self) -> None:
        plain = self.write("plain.csv", "Account,Debit,Credit\nBank,3000,\nRent,1500,\nPower,500,\nSales,,900\nCapital,,4100\n")
        self.assertEqual(figures.file_totals(plain).left_out, [])
        wrong = self.write("wrong.csv", TRIAL_BALANCE.replace("Power,500", "Power,400"))
        self.assertNotIn(3, figures.file_totals(wrong).left_out)

    def test_every_line_of_a_voucher_has_its_date_and_number(self) -> None:
        path = self.write("DayBook.csv", DAY_BOOK)
        items = [{"label": "Receipt", "from": path.name, "sum": "Credit", "where": {"Vch No.": "R1"}},
                 {"label": "August credits", "from": path.name, "sum": "Credit", "where": {"Date": "2026-08"}}]
        self.assertEqual(self.ask(items)["figures"], {"Receipt": "118", "August credits": "236"})
        self.assertIn("written once for each entry", figures.layout(path).note)

    def test_blank_dates_are_left_blank_when_the_entries_do_not_balance(self) -> None:
        path = self.write("DayBook.csv", DAY_BOOK.replace(",,100,", ",,90,").replace(",,,,118,", ",,,,117,"))
        self.assertEqual([r["Date"] for r in figures.table(path)[1]][1:3], ["", ""])

    def test_the_last_row_of_a_statement_is_not_its_footer(self) -> None:
        self.write("bank.csv", "Date,Narration,Withdrawal,Deposit,Closing Balance\n2026-08-01,Opening,,,900\n2026-08-30,Rent,200,,700\n,*** end of statement ***,,,\n")
        result = self.ask([{"label": "Balance", "from": "bank.csv", "row": "last", "column": "Closing Balance"}])
        self.assertEqual(result["figures"], {"Balance": "700"})

    def test_a_statement_in_another_folder_is_compared_with_the_account_that_has_its_number(self) -> None:
        self.write("Accounts/Trial Balance 31-Aug-26.csv", TRIAL_BALANCE)
        bank = "Date,Narration,Withdrawal,Deposit,Closing Balance\n2026-08-01,Opening,,,3000\n2026-08-31,Charges,50,,2950\n"
        self.write("Bank/OB_CA5530 Aug 2026.csv", bank)
        leads = self.profile()["to_check"]
        self.assertEqual(len(leads), 1)
        self.assertIn("The gap is 50", leads[0])

    def test_a_statement_that_ends_in_another_month_is_not_compared(self) -> None:
        self.write("Accounts/Trial Balance 31-Aug-26.csv", TRIAL_BALANCE)
        self.write("Bank/OB_CA5530 Jul 2026.csv", "Date,Narration,Withdrawal,Deposit,Closing Balance\n2026-07-01,Opening,,,3000\n2026-07-31,Charges,50,,2950\n")
        self.assertNotIn("to_check", self.profile())

    def test_codes_and_rates_are_not_added_up(self) -> None:
        self.write("sales.csv", "Invoice No,HSN,Rate,Rate Amount\nA1,1101,37,370\nA2,1106,40,400\nA3,0910,45,450\n")
        columns = " | ".join(self.profile()["files"]["sales.csv"]["columns"])
        self.assertNotIn("HSN: total", columns)
        self.assertNotIn("Rate: total", columns)
        self.assertIn("Rate Amount: total 1220", columns)

    def test_a_registration_number_is_not_an_amount(self) -> None:
        self.write("tax.csv", "Date,Doc,Party,TRN,VAT\n" + "".join(f"2026-08-{n:02d},D{n},{'Dune' if n in (2, 9) else f'P{n}'},100000000000{n % 7:03d},{n}\n" for n in range(1, 25)))
        self.assertNotIn("same TRN", " ".join(self.profile().get("look_into", [])))


class LeadTests(Files):
    def test_only_the_newest_statement_says_what_is_due_next(self) -> None:
        head = "Date,Narration,Withdrawal,Deposit,Balance\n"
        self.write("bank1.csv", head + "2026-05-05,Rent,500,,900\n2026-06-05,Rent,500,,400\n2026-06-30,Sale,,20,420\n")
        self.write("bank2.csv", head + "2026-07-05,Rent,500,480,400\n2026-08-05,Rent,500,300,200\n2026-08-31,Sale,,20,220\n")
        told = [name for name, fact in figures.cash_facts(self.root) if fact.topic == "next payments"]
        self.assertEqual(told, ["bank2.csv"])

    def test_a_payee_paid_into_a_new_account_is_pointed_out(self) -> None:
        head = "Voucher,Date,Supplier,Amount,Paid to A/c\n"
        steady = "".join(f"P{n},2026-0{m}-1{n},{who},100,{account}\n" for m in (6, 7, 8) for n, (who, account) in enumerate((("Oak", "11223344"), ("Pine", "55667788"), ("Ash", "99001122"))))
        self.write("payments.csv", head + steady + "P9,2026-08-25,Pine,900,77778888\n")
        look = " ".join(self.profile()["look_into"])
        self.assertIn("Pine from 2026-08-25", look)
        self.assertNotIn("Oak from", look)
        self.write("payments.csv", head + steady)
        self.assertNotIn("known, before paying again", " ".join(self.profile().get("look_into", [])))


class NormalizeTests(Files):
    def clean(self, name: str, text: str, *more: str) -> tuple[dict[str, Any], list[str]]:
        path = self.write(name, text)
        run = subprocess.run([sys.executable, "-B", str(SCRIPTS / "discover.py"), "normalize", "--input", str(path), "--workspace-dir", str(self.root / "ws"),
                              "--company-id", "x", *more], capture_output=True, text=True, encoding="utf-8", check=False)
        result = json.loads(run.stdout or run.stderr)
        return result, Path(result["working_csv"]).read_text(encoding="utf-8").splitlines() if "working_csv" in result else []

    def test_amounts_with_a_comma_for_decimals_keep_their_size(self) -> None:
        _, lines = self.clean("de.csv", 'Text,Betrag\nMiete,"1.234,56"\nStrom,"12,50"\nLohn,1.500\n', "--money-cols", "Betrag")
        self.assertEqual(lines[1:4], ["Miete,1234.56", "Strom,12.50", "Lohn,1500"])

    def test_grouped_amounts_still_read_as_before_and_an_odd_one_is_reported(self) -> None:
        result, lines = self.clean("in.csv", 'Text,Amount\nA,"1,00,000.50"\nB,"1,234"\nC,"12,3"\nD,"5,000"\n', "--money-cols", "Amount")
        self.assertEqual(lines[1:5], ["A,100000.50", "B,1234", 'C,"12,3"', "D,5000"])
        self.assertIn("'12,3' in row 4", result["left_unchanged"][0])

    def test_one_date_order_is_used_for_the_whole_column(self) -> None:
        text = "Date,Amount\n08/03/2026,900\n08/25/2026,70\n"
        self.assertEqual(self.clean("us.csv", text, "--date-cols", "Date")[1][1:3], ["2026-08-03,900", "2026-08-25,70"])

    def test_a_date_that_could_be_two_days_is_left_until_the_order_is_given(self) -> None:
        text = "Date,Amount\n08/03/2026,900\n09/04/2026,70\n"
        result, lines = self.clean("short.csv", text, "--date-cols", "Date")
        self.assertEqual(lines[1], "08/03/2026,900")
        self.assertIn("--date-order", result["left_unchanged"][0])
        self.assertEqual(self.clean("short.csv", text, "--date-cols", "Date", "--date-order", "mdy")[1][1], "2026-08-03,900")


class StatementTests(unittest.TestCase):
    def rows(self, headers: list[str], *lines: tuple[str, ...]) -> tuple[list[str], list[dict[str, Any]], dict[int, date]]:
        rows = [{"_source_row": n, **dict(zip(headers, line))} for n, line in enumerate(lines, 2)]
        return headers, rows, {n: date.fromisoformat(line[0]) for n, line in enumerate(lines, 2)}

    def test_signed_amounts_and_sides_read_the_same_as_two_columns(self) -> None:
        signed = self.rows(["Date", "Details", "Amount", "Balance"], ("2026-08-01", "Sale", "500", "900"), ("2026-08-02", "Rent", "-1000", "-100"))
        sided = self.rows(["Date", "Details", "Withdrawal", "Deposit", "Balance"], ("2026-08-01", "Sale", "", "500", "900 Cr"), ("2026-08-02", "Rent", "1000", "", "100 Dr"))
        for headers, rows, days in (signed, sided):
            read = record_leads.statement(headers, rows, days)
            assert read is not None
            self.assertEqual([(e.out, e.into, e.balance) for e in read.accounts[0]], [(Decimal(0), Decimal(500), Decimal(900)), (Decimal(1000), Decimal(0), Decimal(-100))])

    def test_a_break_is_found_in_a_list_with_the_newest_entry_first(self) -> None:
        lines = [(f"2026-08-{day:02d}", f"Item {day}", "10", "", str(1000 - 10 * day + (500 if day > 6 else 0))) for day in range(12, 0, -1)]
        headers, rows, days = self.rows(["Date", "Details", "Withdrawal", "Deposit", "Balance"], *lines)
        found = record_leads.broken_balances(headers, rows, days)
        self.assertEqual(len(found), 1)
        self.assertIn("off by 500", found[0])
        for row, day in zip(rows, range(12, 0, -1)):
            row["Balance"] = str(1000 - 10 * day)
        self.assertEqual(record_leads.broken_balances(headers, rows, days), [])


if __name__ == "__main__":
    unittest.main()
