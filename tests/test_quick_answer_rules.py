"""What an owner answer may add up, which months and dates it may name, and which rules of the owner it keeps."""
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import answer_figures  # noqa: E402
import answer_rows  # noqa: E402
import answer_wording  # noqa: E402
import discover  # noqa: E402
import finance_memory  # noqa: E402
import quick_answer  # noqa: E402
import review_report  # noqa: E402

TRIAL = ("Account,Account_Name,Debit,Credit\n1000,Bank account,\"90,000\",\n2100,Customer deposits held,,\"30,000\"\n3000,Owner capital,,\"72,000\"\n"
         "4000,Sales,,\"50,000\"\n5000,Wages,\"40,000\",\n5100,Rent,\"22,000\",\n")


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: Any) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    (tmp_path / "records").mkdir()
    _write(tmp_path, "shop.csv", "Item,Value\nShop float,₹100\n")
    return tmp_path


def _write(root: Path, name: str, text: str) -> None:
    (root / "records" / name).write_text(text, encoding="utf-8")


def _ask(root: Path, answer: str, figures: list[dict[str, Any]], question: str = "What are the June figures?", **more: Any) -> dict[str, Any]:
    return quick_answer.run({"question": question, "business": "Corner Shop", "period": "2026-06", "currency": "INR",
                             "records": str(root / "records"), "answer": answer, "figures": figures, **more})


def _refused(result: dict[str, Any]) -> str:
    assert result["passed"] is False, result
    return "\n".join(item["problem"] for item in result["fix_all_of_these"])


def _sales(root: Path, *months: int, amount: int = 100) -> None:
    _write(root, "sales.csv", "Date,Customer,Amount\n" + "".join(f"2026-{m:02}-{d},C{d},{amount * m + d}\n" for m in months for d in (14, 21)))


SALES = {"label": "Sales", "from": "sales.csv", "sum": "Amount"}


# --- Months -----------------------------------------------------------------------------------------------------------

def test_total_over_other_months_is_refused_with_the_filter_to_add(shop: Path) -> None:
    _sales(shop, 5, 6, 7)
    problem = _refused(_ask(shop, "June sales were {Sales}.", [SALES]))
    assert '"where": {"Date": "2026-06"}' in problem and "2026-05" in problem and "2026-07" in problem
    fixed = _ask(shop, "June sales were {Sales}.", [{**SALES, "where": {"Date": "2026-06"}}])
    assert fixed["passed"] and "₹1,235" in fixed["owner_text"]
    counted = _refused(_ask(shop, "We made {Orders} sales in June.", [{"label": "Orders", "from": "sales.csv", "count": "rows"}]))
    assert '"where": {"Date": "2026-06"}' in counted


def test_declared_months_must_be_the_months_held_and_named(shop: Path) -> None:
    _sales(shop, 4, 5, 6)
    quarter = {**SALES, "months": "2026-04 to 2026-06"}
    question = "What did we sell from April to June?"
    assert _ask(shop, "Sales from April to June 2026 were {Sales}.", [quarter], question)["passed"]
    assert "covers April 2026, May 2026, June 2026" in _refused(_ask(shop, "June sales were {Sales}.", [quarter], question))
    assert "no rows for 2026-03" in _refused(_ask(shop, "Sales were {Sales}.", [{**SALES, "months": "2026-03 to 2026-06"}], question))
    assert "includes 2026-04" in _refused(_ask(shop, "Sales were {Sales}.", [{**SALES, "months": "2026-05 to 2026-06"}], question))


def test_month_beside_an_amount_must_be_the_month_of_its_rows(shop: Path) -> None:
    _sales(shop, 6)
    assert "comes from June 2026, not May 2026" in _refused(_ask(shop, "May sales were {Sales}.", [SALES]))
    assert "comes from June 2026, not June 2025" in _refused(_ask(shop, "June 2025 sales were {Sales}.", [SALES]))


def test_running_list_is_accepted_to_date_and_worded_so(shop: Path) -> None:
    _write(shop, "deposit_log.csv", "Date,Customer,Amount\n2026-04-14,A,500\n2026-05-15,B,600\n2026-06-16,C,700\n")
    held = [{"label": "Deposits", "from": "deposit_log.csv", "sum": "Amount", "months": "to date"}]
    assert _ask(shop, "Deposits held at the end of June 2026 are {Deposits}.", held)["passed"]
    assert "built up to date" in _refused(_ask(shop, "June 2026 deposits were {Deposits}.", held))


@pytest.mark.parametrize("words", ["for the year", "for the quarter", "in Q2", "so far this year", "over the last three months", "for the half year", "since April"])
def test_wording_for_a_longer_period_needs_those_months(shop: Path, words: str) -> None:
    _sales(shop, 6)
    assert _refused(_ask(shop, f"Sales {words} were {{Sales}}.", [SALES]))


def test_names_of_things_do_not_claim_a_longer_period() -> None:
    for text in ("The quarterly VAT return is next.", "The annual premium is paid.", "This is not the full year.", "It is due 28 days after the quarter ends."):
        assert answer_wording.claimed_span(text) == 0, text


def test_average_divides_by_the_months_its_rows_cover(shop: Path) -> None:
    _sales(shop, 4, 5, 6)
    total = {**SALES, "months": "2026-04 to 2026-06"}
    question = "What do we sell in a month from April to June?"

    def average(by: int) -> dict[str, Any]:
        return _ask(shop, "Average monthly sales from April to June 2026 were {Average}.", [total, {"label": "Average", "calc": f"{{Sales}} / {by}"}], question)

    assert average(3)["passed"]
    assert "divides by 2, but the figures cover 3 months" in _refused(average(2))


# --- Total lines and units --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["Total expenses", "TOTAL DUE", "June total", "Total (GBP)", "Closing total", "Sum", "Totals for June 2026", "Total outstanding", ""])
def test_line_that_repeats_the_rows_above_is_not_added_again(shop: Path, label: str) -> None:
    _write(shop, "costs.csv", f"Date,Item,Amount\n2026-06-14,Rent,500\n2026-06-15,Power,120\n2026-06-16,Water,80\n,{label},700\n")
    result = _ask(shop, "June costs were {Costs} for {Bills} bills.", [{"label": "Costs", "from": "costs.csv", "sum": "Amount"},
                                                                       {"label": "Bills", "from": "costs.csv", "count": "rows"}])
    assert result["passed"], result
    assert "₹700 for 3 bills" in result["owner_text"]


def test_total_that_does_not_add_up_stops_the_sum(shop: Path) -> None:
    _write(shop, "costs.csv", "Date,Item,Amount\n2026-06-14,Rent,500\n2026-06-15,Power,120\n,Total expenses,700\n")
    costs = {"label": "Costs", "from": "costs.csv", "sum": "Amount"}
    assert '"where": {"Item": "!=Total expenses"}' in _refused(_ask(shop, "June costs were {Costs}.", [costs]))
    assert "₹620" in _ask(shop, "June costs were {Costs}.", [{**costs, "where": {"Item": "!=Total expenses"}}])["owner_text"]
    assert "₹1,320" in _ask(shop, "June costs were {Costs}.", [{**costs, "keep_rows": [4]}])["owner_text"]


def test_customer_called_total_is_an_ordinary_row() -> None:
    rows = [{"_source_row": i, "Date": "2026-06-14", "Name": n, "Amount": a} for i, (n, a) in enumerate([("A", "5"), ("Total Energies", "9"), ("C", "3")], 2)]
    assert answer_rows.total_lines(["Date", "Name", "Amount"], rows) == ([], {}, [])


@pytest.mark.parametrize("heading,unit,shown", [("Amount_cents", "cents", "₹1,205"), ("Amount (000)", "thousands", "₹12,05,00,000"), ("Amount in lakhs", "lakhs", "₹12,05,00,00,000")])
def test_scaled_column_is_converted_only_when_its_unit_is_named(shop: Path, heading: str, unit: str, shown: str) -> None:
    _write(shop, "costs.csv", f"Date,Item,{heading}\n2026-06-14,Rent,120000\n2026-06-15,Power,500\n")
    costs = {"label": "Costs", "from": "costs.csv", "sum": heading}
    assert f'"unit": "{unit}"' in _refused(_ask(shop, "June costs were {Costs}.", [costs]))
    assert shown in _ask(shop, "June costs were {Costs}.", [{**costs, "unit": unit}])["owner_text"]
    assert "not crores" in _refused(_ask(shop, "June costs were {Costs}.", [{**costs, "unit": "crores"}]))


# --- Due dates and direction ------------------------------------------------------------------------------------------

BILLS = "Invoice_Date,Supplier,Invoice,Due_Date,Amount\n2026-06-14,Alpha Foods,1001,2026-07-10,500\n2026-06-15,Beta Cleaning,1002,2026-07-24,800\n"


def test_due_date_must_be_in_the_row_of_the_bill(shop: Path) -> None:
    _write(shop, "bills.csv", BILLS)
    alpha = {"label": "Alpha bill", "from": "bills.csv", "where": {"Supplier": "Alpha Foods"}, "column": "Amount"}
    assert _ask(shop, "The Alpha Foods bill of {Alpha bill} is due on 10 July 2026.", [alpha])["passed"]
    assert "is not the due date of" in _refused(_ask(shop, "The Alpha Foods bill of {Alpha bill} is due on 24 July 2026.", [alpha]))


@pytest.mark.parametrize("when", ["by the end of August", "in September", "by mid-August", "by next Friday"])
def test_loose_due_date_needs_the_recorded_day(shop: Path, when: str) -> None:
    _write(shop, "bills.csv", BILLS)
    alpha = {"label": "Alpha bill", "from": "bills.csv", "where": {"Supplier": "Alpha Foods"}, "column": "Amount"}
    assert "is not a recorded due date" in _refused(_ask(shop, f"The Alpha Foods bill of {{Alpha bill}} is due {when}.", [alpha]))


def test_own_suggested_date_is_not_a_due_date(shop: Path) -> None:
    _write(shop, "bills.csv", BILLS)
    alpha = {"label": "Alpha bill", "from": "bills.csv", "where": {"Supplier": "Alpha Foods"}, "column": "Amount"}
    assert _ask(shop, "The Alpha Foods bill is {Alpha bill}. I suggest a review on 1 August 2026.", [alpha])["passed"]


@pytest.mark.parametrize("text,right", [
    ("Sales rose from {May} in May to {June} in June 2026.", True), ("Sales fell from {May} in May to {June} in June 2026.", False),
    ("Sales in June ({June}) were higher than in May ({May}).", True), ("Sales in June ({June}) were lower than in May ({May}).", False),
    ("June sales of {June} beat May sales of {May}.", True), ("May sales of {May} beat June sales of {June}.", False),
    ("Sales doubled from {May} in May to {June} in June 2026.", False), ("June sales were {Change} higher than May.", True),
    ("June sales were {Change} lower than May.", False)])
def test_direction_words_agree_with_the_amounts(shop: Path, text: str, right: bool) -> None:
    _sales(shop, 5, 6)
    result = _ask(shop, text, [{**SALES, "label": "June", "where": {"Date": "2026-06"}}, {**SALES, "label": "May", "where": {"Date": "2026-05"}},
                               {"label": "Change", "calc": "{June} - {May}"}], "How did June sales compare with May?")
    assert result["passed"] is right, result
    if not right:
        assert "The words do not fit" in _refused(result)


def test_difference_may_follow_the_name_of_what_changed(shop: Path) -> None:
    _sales(shop, 5, 6)
    figures: list[dict[str, Any]] = [{**SALES, "label": "June sales", "where": {"Date": "2026-06"}}, {**SALES, "label": "May sales", "where": {"Date": "2026-05"}},
               {"label": "Change", "calc": "{June sales} - {May sales}"}]
    assert _ask(shop, "June sales were {Change} higher than May.", figures)["passed"]
    assert "but it is the figure 'Change'" in _refused(_ask(shop, "June sales were {Change}.", figures))


def test_loss_is_not_called_a_profit(shop: Path) -> None:
    _write(shop, "trial.csv", TRIAL)
    result: list[dict[str, Any]] = [{"label": "Income", "from": "trial.csv", "sum": "Credit", "where": {"Account": "4000"}},
              {"label": "Costs", "from": "trial.csv", "sum": "Debit", "where": {"Account": "5000..5999"}}, {"label": "Result", "calc": "{Income} - {Costs}"}]
    assert "is a loss in the records" in _refused(_ask(shop, "June made a profit of {Result}.", result))
    assert "made a loss of ₹12,000." in _ask(shop, "June made a loss of {Result}.", result)["owner_text"]
    assert "June made a loss of ₹12,000." in _ask(shop, "June made {Result}.", result)["owner_text"]


# --- Overall questions ------------------------------------------------------------------------------------------------

OVERALL: list[dict[str, Any]] = [
    {"label": "Income", "from": "trial.csv", "sum": "Credit", "where": {"Account": "4000"}},
    {"label": "Costs", "from": "trial.csv", "sum": "Debit", "where": {"Account": "5000..5999"}}, {"label": "Profit or loss", "calc": "{Income} - {Costs}"},
    {"label": "Bank", "from": "trial.csv", "column": "Debit", "where": {"Account": "1000"}},
    {"label": "Deposits", "from": "trial.csv", "column": "Credit", "where": {"Account": "2100"}}, {"label": "Own cash", "calc": "{Bank} - {Deposits}"}]
WHOLE = "June 2026 made a loss of {Profit or loss}. The bank holds {Bank}, of which {Own cash} is your own cash. First, review wages, because they take most of sales."


def test_overall_answer_needs_profit_and_own_cash(shop: Path) -> None:
    _write(shop, "trial.csv", TRIAL)
    question = "How are we doing?"
    summary = _ask(shop, WHOLE, OVERALL, question)
    assert summary["figures_passed"] and not summary["passed"] and summary["review"]["remaining"]
    assert len(_ask(shop, "", OVERALL, question)["answer_must"]) == 3
    missing = _refused(_ask(shop, "The bank holds {Bank} at the end of June 2026.", OVERALL, question))
    assert "does not give the profit or loss" in missing and "Customer deposits held" in missing
    partial = [{**f, "where": {"Account": "5000"}} if f["label"] == "Costs" else f for f in OVERALL]
    assert "leaves out 5100 Rent" in _refused(_ask(shop, WHOLE.replace("a loss", "a profit"), partial, question))
    # A narrower question has no such needs, and the same words never borrow the check of another question.
    narrow = "What is in the bank?"
    assert _ask(shop, "The bank holds {Bank} at the end of June 2026.", OVERALL, narrow)["passed"]
    assert "Customer deposits held" in _refused(_ask(shop, "The bank holds {Bank} at the end of June 2026.", OVERALL, question))
    assert _ask(shop, "The bank holds {Bank} at the end of June 2026.", OVERALL, narrow)["passed"]


def test_overall_answer_may_say_why_profit_is_unknown(shop: Path) -> None:
    _write(shop, "bank.csv", "Date,Text,Balance\n2026-06-14,Sale,500\n2026-06-30,Sale,900\n")
    bank = [{"label": "Bank", "from": "bank.csv", "row": "last", "column": "Balance"}]
    said = "I cannot tell the profit or loss, because there is no ledger. The bank held {Bank} at the end of June 2026. First, send the ledger, because it shows the result."
    summary = _ask(shop, said, bank, "How are we doing?")
    assert summary["figures_passed"] and not summary["passed"] and not summary["review"]["complete"]


# --- The owner's rules ------------------------------------------------------------------------------------------------

def test_owner_rule_is_saved_returned_and_replaced_with_history(shop: Path) -> None:
    _sales(shop, 6)
    words = "take deposits out of cash before you tell me what we have"
    first = _ask(shop, "June sales were {Sales}.", [SALES], f"What did we sell? From now on, {words}.", remember={"cash": words})
    assert first["passed"] and first["remembered"][0]["status"] == "saved"
    assert first["remembered"][0]["case"] == "corner-shop-2026-06"
    later = _ask(shop, "June sales were {Sales}.", [SALES], "What did we sell in June?")
    assert next(iter(later)) == "owner_rules" and later["owner_rules"][0]["rule"] == words and later["owner_rules"][0]["said_on"]
    changed = "Show cash before deposits from now on"
    second = _ask(shop, "June sales were {Sales}.", [SALES], f"{changed}. What did we sell?", remember={"cash": changed})
    assert second["remembered"][0]["replaces"] == words
    assert [r["rule"] for r in finance_memory.owner_rules(shop, "Corner Shop", name="cash")] == [changed, words]
    assert [r["rule"] for r in finance_memory.owner_rules(shop, "Corner Shop")] == [changed]
    assert finance_memory.owner_rules(shop, "Another Shop") == []
    case = shop / "findet-cases" / "corner-shop-2026-06"
    assert words in (case / "user-inputs.jsonl").read_text(encoding="utf-8")


def test_owner_rule_holds_across_months_and_from_the_command_line(shop: Path) -> None:
    _sales(shop, 6, 7)
    june, july = ({**SALES, "where": {"Date": m}} for m in ("2026-06", "2026-07"))
    question = "Never include refunds in sales. What did we sell?"
    assert _ask(shop, "June sales were {Sales}.", [june], question, remember={"sales": "Never include refunds in sales"})["remembered"]
    later = _ask(shop, "July sales were {Sales}.", [july], "Always show sales before tax. What did we sell?", period="2026-07",
                 remember={"sales": "Always show sales before tax"})
    assert later["passed"] and later["remembered"][0]["replaces"] == "Never include refunds in sales"
    again = _ask(shop, "June sales were {Sales}.", [june], "What did we sell?")
    assert [r["rule"] for r in again["owner_rules"]] == ["Always show sales before tax"]
    script = Path(finance_memory.__file__)
    done = subprocess.run([sys.executable, str(script), "rules", "--business", "Corner Shop", "--name", "sales"], capture_output=True, check=True)
    assert [r["said_on"] == r["recorded_at"][:10] and r["rule"][:6] for r in json.loads(done.stdout)["rules"]] == ["Always", "Never "]


def test_only_the_owners_words_are_remembered(shop: Path) -> None:
    _sales(shop, 6)
    result = _ask(shop, "June sales were {Sales}.", [SALES], "What did we sell?", remember={"focus": "always collect old debts first"})
    assert "not the owner's words" in _refused(result) and "remembered" not in result
    assert finance_memory.owner_rules(shop, "Corner Shop") == []


def test_standing_words_without_remember_are_reported(shop: Path) -> None:
    _sales(shop, 6)
    result = _ask(shop, "June sales were {Sales}.", [SALES], "What did we sell? From now on show it before tax.")
    assert result["passed"] and "nothing was saved" in result["rule_not_saved"]
    assert "rule_not_saved" not in _ask(shop, "June sales were {Sales}.", [SALES], "What did we sell?")


# --- Lists, credits, quoted numbers and placeholders ------------------------------------------------------------------

def test_split_name_lists_every_row_and_shows_a_credit(shop: Path) -> None:
    _write(shop, "balances.csv", "Customer_ID,Name,Closing\nC1,Asha,900\nC2,Ben,-120\nC3,Chen,0\nC4,Dia,900\n")
    owed = [{"label": "Owed", "from": "balances.csv", "sum": "Closing", "by": "Customer_ID"}]
    question = "How much does each customer owe?"
    result = _ask(shop, "Customers owe these amounts:\n\n- {Owed}", owed, question)
    assert result["passed"], result
    assert result["owner_text"] == "Customers owe these amounts:\n\n- Asha: ₹900\n- Dia: ₹900\n- Ben: ₹120 in credit\n"
    one = _ask(shop, "Asha owes {Owed / Asha}.", owed, question)
    assert any("Write {Owed} to list them all" in note for note in one["check"])


def test_number_in_a_quoted_rule_or_the_question_is_accepted(shop: Path) -> None:
    _sales(shop, 6)
    _write(shop, "profile.csv", "Item,Value\nDeposits,Refundable. Returned within 7 days of a customer leaving\n")
    assert _ask(shop, "June sales were {Sales}. Deposits are returned within 7 days of a customer leaving.", [SALES])["passed"]
    assert "9 days" in _refused(_ask(shop, "June sales were {Sales}. Deposits are returned within 9 days of a customer leaving.", [SALES]))
    asked = "Which customers are more than three days of sales behind?"
    limit = {"label": "Limit", "calc": "{Sales} * 3"}
    assert _ask(shop, "More than 3 days of sales is {Limit} for a customer in June.", [SALES, limit], asked)["passed"]
    assert "3 in the arithmetic has no source" in _refused(_ask(shop, "The limit is {Limit}.", [SALES, limit]))


def test_placeholder_saves_nothing(shop: Path) -> None:
    _sales(shop, 6)
    for answer in ("placeholder", "TODO {Sales}", "{Sales}"):
        result = _ask(shop, answer, [SALES])
        assert result["saved"] is False and "nothing was saved" in result["note"]
    assert not (shop / "findet-cases").exists()


@pytest.mark.parametrize("text,refused", [
    ("Shell company fuel card", True), ("We paid the Shell company card", False), ("The laundry launders uniforms", False),
    ("They launder money", True), ("Watch for fake invoices", False), ("This is a fake invoice", True)])
def test_plain_uses_of_loaded_words(text: str, refused: bool) -> None:
    assert bool(answer_wording.accusation(text)) is refused


def test_weights_are_not_amounts_in_words() -> None:
    assert answer_wording.amounts_in_words("We bought seven pounds of flour.") == []
    assert answer_wording.amounts_in_words("We owe seven pounds of tax and a few hundred pounds.")


def test_plain_invoice_number_from_a_record_is_accepted(shop: Path) -> None:
    _write(shop, "bills.csv", BILLS)
    alpha = {"label": "Alpha bill", "from": "bills.csv", "where": {"Supplier": "Alpha Foods"}, "column": "Amount"}
    assert _ask(shop, "Alpha Foods invoice 1001 is {Alpha bill}.", [alpha])["passed"]
    assert _refused(_ask(shop, "Alpha Foods invoice 1009 is {Alpha bill}.", [alpha]))


# --- Profile ----------------------------------------------------------------------------------------------------------

def test_profile_points_out_a_register_that_differs_from_the_ledger(shop: Path) -> None:
    _write(shop, "trial.csv", TRIAL)
    _write(shop, "deposits_register.csv", "Date,Customer,Movement,Amount\n2026-06-14,A,Received,\"20,000\"\n2026-06-15,B,Received,\"12,000\"\n,Total,,\"32,000\"\n")
    leads = discover.profile_folder(shop / "records")["to_check"]
    assert len(leads) == 1 and "comes to 32,000" in leads[0] and "comes to 30,000" in leads[0] and "The gap is 2,000" in leads[0]
    # Refunds in the register make its plain total something else, and an equal total is no lead.
    _write(shop, "deposits_register.csv", "Date,Customer,Movement,Amount\n2026-06-14,A,Received,\"20,000\"\n2026-06-15,B,Returned,\"12,000\"\n")
    assert "to_check" not in discover.profile_folder(shop / "records")
    _write(shop, "deposits_register.csv", "Date,Customer,Movement,Amount\n2026-06-14,A,Received,\"20,000\"\n2026-06-15,B,Received,\"10,000\"\n")
    assert "to_check" not in discover.profile_folder(shop / "records")


def test_profile_is_compact_and_does_not_add_up_a_running_balance(shop: Path) -> None:
    _write(shop, "bank.csv", "Date,Text,Balance\n2026-06-14,Sale,500\n2026-06-30,Sale,900\n")
    _write(shop, "trial.csv", TRIAL)
    script = Path(discover.__file__)
    done = subprocess.run([sys.executable, str(script), "profile", "--input", str(shop / "records")], capture_output=True, check=True)
    text = done.stdout.decode("utf-8")
    files = json.loads(text)["files"]
    assert any(c.startswith("Balance: running balance, last row 900") for c in files["bank.csv"]["columns"])
    assert len(files["trial.csv"]["all_rows"]) == 6
    assert len(text.splitlines()) < 14


# --- Remembered scans -------------------------------------------------------------------------------------------------

def test_each_file_is_scanned_for_dates_once_per_version(shop: Path, monkeypatch: Any) -> None:
    _sales(shop, 6)
    _write(shop, "notes.csv", "Item,Value\nCounter float,250\n")
    scans: list[int] = []
    scan = answer_figures._columns_with_dates

    def counted(headers: Any, rows: Any) -> Any:
        scans.append(1)
        return scan(headers, rows)

    monkeypatch.setattr(answer_figures, "_columns_with_dates", counted)
    for _ in range(40):
        assert answer_figures.source_months(shop / "records" / "notes.csv") == ["2026-06"]
    assert 0 < len(scans) <= 3


def test_changed_added_and_removed_files_are_never_answered_from_an_old_scan(shop: Path) -> None:
    _sales(shop, 6)
    assert "₹1,235" in _ask(shop, "June sales were {Sales}.", [SALES])["owner_text"]
    text = (shop / "records" / "sales.csv").read_text(encoding="utf-8")
    # The same length, so only the contents and the change time differ.
    _write(shop, "sales.csv", text.replace("2026-06", "2026-05"))
    assert "2026-05" in _refused(_ask(shop, "June sales were {Sales}.", [SALES], case_dir=str(shop / "findet-cases" / "second")))
    undated = shop / "records" / "shop.csv"
    assert answer_figures.source_months(undated) == ["2026-05"]
    _write(shop, "stock.csv", "Date,Item\n" + "".join(f"2026-07-{d:02},A\n" for d in range(1, 20)))
    assert answer_figures.source_months(undated) == ["2026-07"]
    (shop / "records" / "stock.csv").unlink()
    assert answer_figures.source_months(undated) == ["2026-05"]


def test_a_file_changed_between_calculation_and_review_is_refused(shop: Path, monkeypatch: Any) -> None:
    _sales(shop, 6)
    review = review_report.review_case_deliverables

    def change_then_review(**kwargs: Any) -> dict[str, Any]:
        _sales(shop, 6, amount=200)
        return review(**kwargs)

    monkeypatch.setattr(quick_answer, "review_case_deliverables", change_then_review)
    assert _refused(_ask(shop, "June sales were {Sales}.", [SALES]))


def test_extra_spaces_and_blank_lines_do_not_change_the_answer(shop: Path) -> None:
    _write(shop, "sales.csv", "Date,Customer,Amount\n2026-06-14,A,600\n2026-06-21,B,635\n")
    first = _ask(shop, "June sales were {Sales}.", [SALES])
    _write(shop, "sales.csv", "Date,Customer,Amount\n2026-06-14 ,A, 600\n\n2026-06-21, B,635 \n")
    second = _ask(shop, "June sales were {Sales}.", [SALES], case_dir=str(shop / "findet-cases" / "second"))
    assert first["owner_text"] == second["owner_text"] == "June sales were ₹1,235.\n"


# --- Differences in the records behind an answer ----------------------------------------------------------------------

DEPOSIT_TRIAL = "Account,Account_Name,Debit,Credit\n1000,Bank,51000,\n2100,Driver deposits payable,,31000\n4000,Rental income,,30000\n5000,Wages,10000,\n"
JOURNAL = ("Date,Debit_Account,Credit_Account,Amount,Party,Ref\n2026-06-01,1000,2100,11000,D-01,DEP-D-01\n2026-06-02,1000,2100,20000,D-02,DEP-D-02\n"
           "2026-06-03,1000,4000,3000,D-03,DEP-D-03\n2026-06-04,1000,4000,27000,D-01,RENT-1\n")
REGISTER = "Date,Party,Name,Amount,Ref\n2026-06-01,D-01,Ann Lee,11000,DEP-D-01\n2026-06-02,D-02,Bo Park,20000,DEP-D-02\n2026-06-03,D-03,Cy Dale,3000,DEP-D-03\n"
HELD: list[dict[str, Any]] = [{"label": "Deposits", "from": "driver_deposits.csv", "sum": "Amount"}, {"label": "Income", "from": "trial.csv", "column": "Credit", "where": {"Account": "4000"}},
                              {"label": "Gap", "calc": "{Deposits} - {Ledger deposits}"}, {"label": "Ledger deposits", "from": "trial.csv", "column": "Credit", "where": {"Account": "2100"}},
                              {"label": "Wages", "from": "trial.csv", "column": "Debit", "where": {"Account": "5000"}}]


@pytest.mark.parametrize("currency", ["INR", "AED", "GBP"])
def test_a_difference_behind_the_answer_is_traced_and_told(shop: Path, currency: str) -> None:
    for name, text in (("trial.csv", DEPOSIT_TRIAL), ("journal.csv", JOURNAL), ("driver_deposits.csv", REGISTER)):
        _write(shop, name, text)
    lead, trace = answer_figures.differences(shop / "records")[0]
    assert lead.gap == 3000 and trace is not None and trace.rows == (4,) and "Cy Dale" in trace.text and "4000 Rental income is misstated by 3,000" in trace.text
    more = {"currency": currency, "currency_from": ""} if currency == "INR" else {"currency": "not stated"}
    silent = _refused(_ask(shop, "Deposits held are {Deposits} in June.", HELD, **more))
    assert "The records behind this answer disagree" in silent and "Cy Dale" in silent
    # Income holds the deposit that went astray, so an answer about income needs it too. Wages do not.
    assert "disagree" in _refused(_ask(shop, "June income was {Income}.", HELD, **more))
    assert _ask(shop, "June wages were {Wages}.", HELD, **more)["passed"]
    told = _ask(shop, "Deposits held are {Deposits} in June. The ledger deposits are lower by a gap of {Gap}, because one was entered as income.", HELD, **more)
    assert told["passed"], told
    reason = {"driver_deposits.csv": "The owner asked only for the register total."}
    assert _ask(shop, "Deposits held are {Deposits} in June.", HELD, differences=reason, **more)["passed"]


def test_an_overall_answer_is_asked_for_the_corrected_profit(shop: Path) -> None:
    for name, text in (("trial.csv", DEPOSIT_TRIAL), ("journal.csv", JOURNAL), ("driver_deposits.csv", REGISTER)):
        _write(shop, name, text)
    needs = _ask(shop, "", HELD, "How are we doing?")["answer_must"]
    assert "4000 Rental income is misstated by 3,000" in needs[-1] and "profit or loss after correcting it" in needs[-1]


def test_the_profit_is_given_before_and_after_a_traced_correction(shop: Path) -> None:
    for name, text in (("trial.csv", DEPOSIT_TRIAL), ("journal.csv", JOURNAL), ("driver_deposits.csv", REGISTER)):
        _write(shop, name, text)
    figures = [*HELD, {"label": "Net result", "calc": "{Income} - {Wages}"}, {"label": "Corrected result", "calc": "{Net result} - {Gap}"}]
    told = "June made a profit or loss of {Net result}. One deposit of {Gap} was entered as income"
    assert "would be a profit of 17,000 after correcting it" in _refused(_ask(shop, told + ".", figures))
    result = _ask(shop, told + ", so the profit is {Corrected result} after correcting it.", figures)
    assert result["passed"] and "made a profit of ₹20,000" in result["owner_text"], result


@pytest.mark.parametrize(("sentence", "wrong"), [
    ("After a cushion (₹2 plus ₹3), the cash left is ₹9.", False), ("The register shows ₹9 versus the ledger (₹2 + ₹3).", False),
    ("The cushion is ₹9 (₹2 + ₹3).", True), ("Rent of ₹2 plus wages of ₹3 is ₹9.", True),
])
def test_a_bracketed_sum_is_compared_with_the_right_amount(sentence: str, wrong: bool) -> None:
    amounts = [{"value": answer_rows.number(m[1]), "span": m.span(), "raw": m[0]} for m in re.finditer(r"₹(\d)", sentence)]
    assert bool(answer_wording.sum_problems(sentence, amounts)) is wrong


def test_two_corrections_to_one_profit_are_added_together(shop: Path) -> None:
    _write(shop, "trial.csv", DEPOSIT_TRIAL.replace("1000,Bank,51000,", "1000,Bank,76000,").replace("4000,", "2200,Gift cards payable,,25000\n4000,"))
    _write(shop, "journal.csv", JOURNAL.replace("4000,27000,D-01,RENT-1", "4000,25000,D-01,RENT-1") + "2026-06-05,1000,2200,25000,G-01,GC-1\n2026-06-06,1000,4000,2000,G-02,GC-2\n")
    _write(shop, "driver_deposits.csv", REGISTER)
    _write(shop, "gift_cards.csv", "Date,Party,Name,Amount,Ref\n2026-06-05,G-01,Di Fox,25000,GC-1\n2026-06-06,G-02,Ed Gray,2000,GC-2\n")
    figures = [*HELD, {"label": "Net result", "calc": "{Income} - {Wages}"}, {"label": "Register total", "from": "gift_cards.csv", "sum": "Amount"},
               {"label": "Ledger cards", "from": "trial.csv", "column": "Credit", "where": {"Account": "2200"}}, {"label": "Card gap", "calc": "{Register total} - {Ledger cards}"},
               {"label": "Partly corrected", "calc": "{Net result} - {Gap}"}, {"label": "Corrected result", "calc": "{Net result} - {Gap} - {Card gap}"}]
    told = "June made a profit of {Net result}. A deposit of {Gap} and gift cards of {Card gap} were entered as income, so the profit is {%s} after correcting both."
    result = _ask(shop, told % "Corrected result", figures)
    assert result["passed"], result
    assert "would be a profit of 15,000 after correcting all of them" in _refused(_ask(shop, told % "Partly corrected", figures))


@pytest.mark.parametrize(("own", "other", "net", "before", "after"), [
    ("2100,Fuel card payable", "4000,Rental income", "{Sales} - {Wages} + {Other}", "110,000", "107,000"),  # Money owed was entered as income.
    ("4000,Fuel card income", "2100,Deposits held", "{Sales} - {Wages} + {Own}", "111,000", "114,000"),  # Income was entered as money owed.
    ("5000,Fuel card cost", "1500,Prepaid items", "{Sales} - {Wages} - {Own}", "49,000", "46,000"),  # A cost was entered as an asset.
    ("5000,Fuel card cost", "5100,Rent cost", "{Sales} - {Wages} - {Own} - {Other}", "19,000", ""),  # Between two costs the profit stays the same.
])
def test_the_corrected_profit_goes_the_right_way(shop: Path, own: str, other: str, net: str, before: str, after: str) -> None:
    credit = own[0] in "24"
    mine, theirs = own[:4], other[:4]
    side = "Credit" if credit else "Debit"

    def line(account: str, amount: int) -> str:
        return f"{account},,{amount}\n" if credit else f"{account},{amount},\n"

    def post(code: str, amount: int, ref: str) -> str:
        return f"2026-06-01,{'1000' if credit else code},{code if credit else '1000'},{amount},{ref}\n"

    _write(shop, "trial.csv", "Account,Account_Name,Debit,Credit\n4900,Sales,,90000\n5900,Wages,10000,\n" + line(own, 31000) + line(other, 30000))
    _write(shop, "journal.csv", "Date,Debit_Account,Credit_Account,Amount,Ref\n" + post(mine, 11000, "FC-1") + post(mine, 20000, "FC-2") + post(theirs, 3000, "FC-3") + post(theirs, 27000, "XX-1"))
    _write(shop, "fuel_card.csv", "Date,Name,Amount,Ref\n2026-06-01,Ann Lee,11000,FC-1\n2026-06-01,Bo Park,20000,FC-2\n2026-06-01,Cy Dale,3000,FC-3\n")
    figures = [{"label": label, "from": "trial.csv", "column": column, "where": {"Account": code}}
               for label, column, code in (("Sales", "Credit", "4900"), ("Wages", "Debit", "5900"), ("Own", side, mine), ("Other", side, theirs))]
    figures += [{"label": "Register", "from": "fuel_card.csv", "sum": "Amount"}, {"label": "Gap", "calc": "{Register} - {Own}"}, {"label": "Net result", "calc": net}]
    told = "June made a profit of {Net result}. Items of {Gap} were entered in the wrong account"
    plain = _ask(shop, told + ".", figures)
    if not after:
        assert plain["passed"], plain
        assert before in plain["owner_text"]
        return
    assert f"would be a profit of {after} after correcting it" in _refused(plain)
    figures.append({"label": "Corrected result", "calc": f"{{Net result}} {'+' if after > before else '-'} {{Gap}}"})
    result = _ask(shop, told + ", so it is {Corrected result} after correcting them.", figures)
    assert result["passed"], result
    digits = result["owner_text"].replace(",", "")
    assert before.replace(",", "") in digits and after.replace(",", "") in digits


def test_the_gap_is_not_told_by_the_same_number_about_something_else(shop: Path) -> None:
    for name, text in (("trial.csv", DEPOSIT_TRIAL), ("journal.csv", JOURNAL), ("driver_deposits.csv", REGISTER)):
        _write(shop, name, text)
    figures = [*HELD, {"label": "Third deposit", "from": "driver_deposits.csv", "column": "Amount", "where": {"Party": "D-03"}}]
    assert "The gap is 3,000" in _refused(_ask(shop, "Deposits held are {Deposits}. Cy Dale paid {Third deposit} in June.", figures))
    assert _ask(shop, "Deposits held are {Deposits}. The ledger shows {Gap} less.", figures)["passed"]


def test_accounts_and_list_marks_are_not_quantities(shop: Path) -> None:
    for name, text in (("trial.csv", DEPOSIT_TRIAL), ("journal.csv", JOURNAL), ("driver_deposits.csv", REGISTER)):
        _write(shop, name, text)
    told = "Two gaps to fix: (1) deposits differ by {Gap}, and (2) that money is in account 4000 instead of account 2100."
    assert _ask(shop, told, HELD)["passed"]
    assert "9999" in _refused(_ask(shop, told.replace("2100", "9999"), HELD))


def test_an_account_named_earlier_does_not_claim_the_next_figure(shop: Path) -> None:
    _write(shop, "trial.csv", "Account,Account_Name,Debit,Credit\n1000,Bank,51000,\n2000,Trade Payable,,11000\n2100,Indirect Tax Payable,,10000\n4000,Rental income,,30000\n")
    figures = [{"label": label, "from": "trial.csv", "column": "Credit", "where": {"Account": code}} for label, code in (("Suppliers", "2000"), ("Sales tax", "2100"))]
    assert _ask(shop, "Trade Payable is {Suppliers}, sales tax owed is {Sales tax}.", figures)["passed"]
    assert "not Trade Payable" in _refused(_ask(shop, "Trade Payable is {Sales tax}.", figures))
    problem = _refused(_ask(shop, "Suppliers are owed {Suppliers}.", [{"label": "Suppliers", "from": "trial.csv", "where": {"Account": "2000"}}]))
    assert "Say which column of trial.csv to read: add \"column\", such as \"Credit\"" in problem


def test_a_date_that_another_record_contradicts_is_refused() -> None:
    supplier, tax = (answer_wording.DueSource(date(2026, 6, day), text, "", False) for day, text in ((15, "Supplier invoice Northwind"), (20, "VAT payment")))

    def kinds(text: str, *sources: answer_wording.DueSource) -> list[str]:
        start = text.index("15 June 2026")
        return [p["kind"] for p in answer_wording.due_date_problems(text, [(start, start + 12, date(2026, 6, 15))], list(sources), date(2026, 5, 31))]

    assert kinds("The VAT payment is due by 15 June 2026.", supplier, tax) == ["due_date_for_something_else"]
    assert kinds("The Northwind supplier invoice is due by 15 June 2026.", supplier, tax) == []
    assert kinds("The parcel is due by 15 June 2026.", supplier) == ["date_beside_other_words"]


def test_a_gap_given_after_by_is_not_a_second_level() -> None:
    def told(sentence: str) -> list[str]:
        return answer_wording.direction_problems(sentence, [
            {"kind": "amount", "value": answer_rows.number(m[1]), "span": m.span(), "raw": m[0]} for m in re.finditer(r"₹(\d)", sentence)])
    assert not told("The ledger exceeds the hire by ₹3, and the register exceeds the ledger by ₹4.")
    assert told("June was ₹3, higher than ₹4 in May.")


def test_an_untraced_difference_is_told_without_a_cause(shop: Path) -> None:
    _write(shop, "trial.csv", DEPOSIT_TRIAL)
    _write(shop, "driver_deposits.csv", REGISTER)
    lead, trace = answer_figures.differences(shop / "records")[0]
    assert lead.gap == 3000 and trace is None


def test_counts_and_ratios_are_not_shown_as_money(shop: Path) -> None:
    _write(shop, "trips.csv", "Date,Driver,Fare\n2026-06-01,Ann Lee,100\n2026-06-02,Bo Park,140\n")
    figures: list[dict[str, Any]] = [{"label": "Fares", "from": "trips.csv", "sum": "Fare"}, {"label": "Trips", "from": "trips.csv", "count": "rows"},
                                     {"label": "Days", "assume": "22", "kind": "count", "why": "Working days."}, {"label": "Trips per day", "calc": "{Trips} / {Days}"},
                                     {"label": "Fare per trip", "calc": "{Fares} / {Trips}"}, {"label": "Times", "calc": "{Fares} / {Fare per trip}"}]
    shown = _ask(shop, "", figures)["figures"]
    assert (shown["Days"], shown["Trips per day"], shown["Times"], shown["Fare per trip"]) == ("22", "0.09", "2", "₹120")
    words = [{"label": "Who", "from": "trips.csv", "row": 2, "column": "Driver"}]
    assert "Names need no figure" in str(_ask(shop, "", words)["fix_all_of_these"])


def test_the_draft_run_returns_the_finance_questions(shop: Path) -> None:
    _write(shop, "trips.csv", "Date,Fare\n2026-06-01,100\n")
    asked = _ask(shop, "", [{"label": "Fares", "from": "trips.csv", "sum": "Fare"}])["before_you_answer"]
    assert len(asked) >= 18 and any("money held for others" in q for q in asked)
