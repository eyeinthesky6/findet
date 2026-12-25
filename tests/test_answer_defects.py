"""Wrong answers that once passed, and true ones that were once refused."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import quick_answer  # noqa: E402
import tax_position  # noqa: E402

REGISTER = "Date,Doc,Side,Taxable GBP,VAT GBP\n2026-08-05,S1,Sales,7500,1500\n2026-08-20,CN1,Sales credit note,500,100\n2026-08-21,P1,Purchase,1000,200\n"


class Answers(unittest.TestCase):
    def setUp(self) -> None:
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)

    def result(self, files: dict[str, str], figures: list[dict[str, Any]], answer: str, currency: str = "GBP", **more: Any) -> dict[str, Any]:
        for name, text in files.items():
            (self.root / name).write_text(text, encoding="utf-8")
        return quick_answer.run_unsaved({"question": "What needs doing?", "business": "Example Traders", "period": "2026-08", "currency": currency,
                                         "records": str(self.root), "figures": figures, "answer": answer, **more})

    def passes(self, *args: Any, **more: Any) -> None:
        result = self.result(*args, **more)
        self.assertTrue(result.get("passed"), result.get("fix_all_of_these"))

    def refused(self, words: str, *args: Any, **more: Any) -> None:
        result = self.result(*args, **more)
        self.assertFalse(result.get("passed"), result.get("owner_text"))
        self.assertIn(words, " ".join(p["problem"] for p in result["fix_all_of_these"]))

    def test_short_dates_do_not_let_other_months_in(self) -> None:
        bank = {"bank.csv": "Date,Details,Paid out GBP\n13/06/26,Rent,400\n14/07/26,Rent,500\n28/08/26,Rent,700\n"}
        whole = {"label": "Money out", "from": "bank.csv", "sum": "Paid out GBP"}
        self.refused("dated 2026-06 to 2026-08", bank, [whole], "In August {Money out} left the bank.")
        self.passes(bank, [{**whole, "where": {"Date": "2026-08"}}], "In August {Money out} left the bank.")

    def test_a_loss_stays_a_loss_when_its_sign_is_turned(self) -> None:
        books = {"pl.csv": "Account,Aug 2026 GBP\nSales,500000\nNet profit,-193000\n"}
        figures = [{"label": "Result", "from": "pl.csv", "row": 3, "column": "Aug 2026 GBP"}, {"label": "Shown", "calc": "0 - {Result}"}]
        self.refused("is a loss in the records", books, figures, "August made a profit of {Shown}.")
        self.passes(books, figures, "August made a loss of {Shown}.")

    def test_a_month_column_belongs_to_its_month(self) -> None:
        books = {"sales.csv": "Line,Jul 2026 GBP,Aug 2026 GBP\nShop,610,500\n"}
        july, august = ({"label": name, "from": "sales.csv", "row": 2, "column": f"{name} 2026 GBP"} for name in ("Jul", "Aug"))
        self.refused("comes from 2026-07", books, [july], "Sales were {Jul}.")
        self.passes(books, [july, august], "Sales were {Jul} in July and {Aug} in August.")

    def test_above_and_below_have_to_fit_the_amounts(self) -> None:
        books = {"budget.csv": "Line,Budget GBP,Actual GBP\nMarketing,40000,150000\n"}
        figures = [{"label": "Marketing budget", "from": "budget.csv", "row": 2, "column": "Budget GBP"}, {"label": "Marketing cost", "from": "budget.csv", "row": 2, "column": "Actual GBP"}]
        for word in ("below", "under", "within"):
            self.refused("words do not fit", books, figures, f"The marketing cost of {{Marketing cost}} was {word} the budget of {{Marketing budget}}.")
        self.passes(books, figures, "The marketing cost of {Marketing cost} was above the budget of {Marketing budget}.")

    def test_an_open_bill_does_not_prove_a_payment(self) -> None:
        bills = {"unpaid bills.csv": "Bill,Supplier,Outstanding GBP\nB1,Oak Ltd,900\n"}
        figure = {"label": "Oak bill", "from": "unpaid bills.csv", "row": 2, "column": "Outstanding GBP"}
        self.refused("needs a figure from a bank or payment record", bills, [figure], "The Oak bill of {Oak bill} has been paid.")
        self.passes(bills, [figure], "The Oak bill of {Oak bill} is still unpaid.")

    def test_a_balance_marked_dr_has_to_be_read_as_owed_or_held(self) -> None:
        bank = {"bank.csv": "Date,Details,Balance GBP\n2026-08-15,Opening,900.00 CR\n2026-08-31,Rent,\"1,200.00 DR\"\n"}
        figure = {"label": "Bank balance", "from": "bank.csv", "row": 3, "column": "Balance GBP"}
        self.refused("A bank writes Dr for an overdrawn account", bank, [figure], "The bank balance is {Bank balance}.")
        result = self.result(bank, [{**figure, "value": "-1,200.00"}], "The bank balance is {Bank balance}.")
        self.assertIn("overdrawn", result["owner_text"])

    def test_dates_written_the_american_way(self) -> None:
        bills = {"bills.csv": "Bill,Due Date,Amount USD\nB1,09/07/2026,500\nB2,09/24/2026,80\n"}
        figure = {"label": "Bill one", "from": "bills.csv", "row": 2, "column": "Amount USD"}
        for written in ("7 September 2026", "09/07/2026", "Sept. 7, 2026"):
            self.passes(bills, [figure], f"Bill B1 of {{Bill one}} is due on {written}.", "USD")
        self.refused("is not", bills, [figure], "Bill B1 of {Bill one} is due on 09/30/2026.", "USD")

    def test_a_few_true_statements_pass(self) -> None:
        files = {"bank.csv": "Date,Details,Paid out GBP\n2026-08-20,Rent,900\n", "debtors.csv": "Customer,Invoice,Outstanding GBP\nZenith,Z1,4720\n"}
        out = {"label": "Money out", "from": "bank.csv", "row": 2, "column": "Paid out GBP"}
        owed = {"label": "Zenith owes", "from": "debtors.csv", "row": 2, "column": "Outstanding GBP"}
        self.passes(files, [out], "In the second half of August {Money out} left the bank.")
        self.passes(files, [owed], "First, chase Zenith on 3 September for {Zenith owes}.")

    def test_several_other_months_bring_the_advice_to_widen_the_period(self) -> None:
        book = {"bank.csv": "Date,Details,Paid out GBP\n2026-05-20,Press,900\n2026-06-20,Oven,800\n2026-07-20,Van,700\n2026-08-01,Tea,5\n"}
        figures = [{"label": name, "from": "bank.csv", "row": row, "column": "Paid out GBP"} for row, name in enumerate(("Press", "Oven", "Van"), 2)]
        self.refused('set "period": "2026-05 to 2026-08"', book, figures, "The press cost {Press}. The oven cost {Oven}. The van cost {Van}.")

    def test_credit_notes_lower_the_tax_with_either_sign(self) -> None:
        for text in (REGISTER, REGISTER.replace("500,100", "-500,-100")):
            (self.root / "vat.csv").write_text(text, encoding="utf-8")
            found = tax_position.position(self.root, "2026-08", currency="GBP")
            assert found is not None
            self.assertIn("tax on sales 1,400, tax on purchases 200, net 1,200", found.facts[0])
            result = self.result({"vat.csv": text}, found.figures, "VAT for August is {Net tax to pay}. No calendar gives the date.", question="How much VAT do we owe?")
            self.assertIn("GBP 1,200", result["owner_text"])

    def test_a_calendar_with_a_row_for_each_month_gives_one_date(self) -> None:
        rows = "VAT return July,2026-08-28\nVAT return August,2026-09-28\nVAT return September,2026-10-28\n"
        for text in ("Item,Due Date\n" + rows, "Item,Period,Due Date\n" + "".join(f"VAT return,{m},{d}\n" for m, d in (("Jul-26", "2026-08-28"), ("Aug-26", "2026-09-28"), ("Sep-26", "2026-10-28"))),
                     "Item,Due Date\n" + "".join(f"VAT return,{d}\n" for d in ("2026-08-28", "2026-09-28", "2026-10-28"))):
            self.result({"vat.csv": REGISTER, "compliance_calendar.csv": text}, [], "")
            found = tax_position.position(self.root, "2026-08", currency="GBP")
            assert found is not None
            told = [fact for fact in found.facts if "is due on" in fact]
            self.assertEqual(len(told), 1, told)
            self.assertIn("28 September 2026", told[0])


if __name__ == "__main__":
    unittest.main()
