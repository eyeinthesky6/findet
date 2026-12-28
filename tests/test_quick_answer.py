"""The one-command owner answer: figures from original rows, the normal review, and every problem at once."""
import json
import re
import sys
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import answer_wording  # noqa: E402
import case_manager as cases  # noqa: E402
import discover  # noqa: E402
import finmath  # noqa: E402
import due_dates  # noqa: E402
import quick_answer  # noqa: E402
import review_report  # noqa: E402

GOOD = ("July payroll cost {Payroll cost} for {Staff paid} staff. The fund of {Employer fund} is due on {Fund due}.\n\n"
        "I have not seen proof that it was paid.")


def _month(folder: Path, month: str, next_month: str, gross: tuple[str, ...]) -> None:
    folder.mkdir(parents=True)
    rows = "".join(f'E0{i},"₹{g}","₹1,000"\n' for i, g in enumerate(gross, 1))
    (folder / "payroll.csv").write_text("Emp_Code,Gross_Pay,Employer_Fund\n" + rows, encoding="utf-8")
    (folder / "bank.csv").write_text(
        "Date,Ref,Narration,Paid,Received\n" + "".join(
            f'{day}/{month[5:]}/2026,B{day},TO SUPPLIER INV-10{day},"₹{day},500",\n' for day in (14, 21, 28))
        + f'29/{month[5:]}/2026,B29,FROM CUSTOMER,,"₹90,000"\n', encoding="utf-8")
    (folder / "calendar.csv").write_text(
        f"Item,For_Period,Due_Date\nProvident fund,{month},15/{next_month}/2026\nReturn,{month},20/{next_month}/2026\n", encoding="utf-8")


@pytest.fixture
def company(tmp_path: Path, monkeypatch: Any) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    _month(tmp_path / "records" / "M1", "2026-07", "08", ("50,000", "30,500", "20,250"))
    _month(tmp_path / "records" / "M2", "2026-08", "09", ("60,000", "31,500", "22,250"))
    return tmp_path


def _request(root: Path, answer: str = GOOD, extra: list[dict[str, Any]] | None = None, **changes: Any) -> dict[str, Any]:
    return {"question": "What did July payroll cost?", "business": "Test Traders", "period": "2026-07", "currency": "INR",
            "records": str(root / "records" / "M1"), "answer": answer,
            "figures": [
                {"label": "Gross pay", "from": "payroll.csv", "sum": "Gross_Pay"},
                {"label": "Employer fund", "from": "payroll.csv", "sum": "Employer_Fund"},
                {"label": "Payroll cost", "calc": "{Gross pay} + {Employer fund}"},
                {"label": "Staff paid", "from": "payroll.csv", "count": "rows"},
                {"label": "Fund due", "from": "calendar.csv", "where": {"Item": "Provident fund"}, "column": "Due_Date"},
                *(extra or [])], **changes}


def _problems(result: dict[str, Any]) -> str:
    assert result["passed"] is False, result
    assert "owner_text" not in result and "saved_file" not in result
    return "\n".join(item["problem"] for item in result["fix_all_of_these"])


def test_one_command_calculates_checks_and_saves_the_owner_text(company: Path) -> None:
    result = quick_answer.run(_request(company))
    assert result["passed"], result
    assert result["owner_text"] == ("July payroll cost ₹1,03,750 for 3 staff. The fund of ₹3,000 is due on 15 August 2026.\n\n"
                                    "I have not seen proof that it was paid.\n")
    assert Path(result["saved_file"]).read_text(encoding="utf-8") == result["owner_text"]
    case = company / "findet-cases" / "test-traders-2026-07"
    journal = cases._read_jsonl(case / "investigation-log.jsonl")
    assert [r["passed"] for r in journal if r["action"] == "review_report"] == [True]
    assert {e["filename"] for e in cases.read_json(case / "evidence-manifest.json")["evidence"]} == {"payroll.csv", "calendar.csv"}
    # Repeating the command keeps one case, one request, one task and what was already confirmed about a source.
    cases.cmd_add_evidence(cases.build_parser().parse_args([
        "add-evidence", "--case-dir", str(case), "--file", str(company / "records" / "M1" / "payroll.csv"), "--authorize-file",
        "--period", "2026-07", "--source-owner", "Payroll team", "--independence", "unverified"]))
    assert quick_answer.run(_request(company))["passed"]
    owners = {e["filename"]: e["source_owner"] for e in cases.read_json(case / "evidence-manifest.json")["evidence"]}
    assert owners["payroll.csv"] == "Payroll team"
    assert len(cases.read_json(case / "tasks.json")["tasks"]) == 1


def test_figures_are_shown_without_saving_before_the_answer_is_written(company: Path) -> None:
    result = quick_answer.run(_request(company, answer=""))
    assert result["saved"] is False and result["figures"]["Payroll cost"] == "₹1,03,750"
    assert not (company / "findet-cases").exists()


def test_wrong_and_unsourced_figures_are_refused_together(company: Path) -> None:
    result = quick_answer.run(_request(
        company, "July payroll cost ₹1,03,751 for 4 staff. Fees were {Fees} and rent was ₹9,999, paid in June.",
        [{"label": "Fees", "calc": "{Gross pay} + 5000"}, {"label": "Bonus", "from": "payroll.csv", "sum": "Gross_Pay", "value": "1"}]))
    text = _problems(result)
    for expected in ("₹1,03,751", "₹9,999", "4 staff", "5000 in the arithmetic has no source", "you gave 1, but the records give ₹1,00,750"):
        assert expected in text


def test_amount_from_another_saved_calculation_does_not_support_this_answer(company: Path) -> None:
    assert quick_answer.run(_request(company))["passed"]
    fees: dict[str, Any] = {"question": "What did we pay out?", "figures": [{"label": "Out", "from": "bank.csv", "sum": "Paid"}]}
    assert quick_answer.run(_request(company, "We paid out {Out}.", **fees))["passed"]
    # ₹1,03,750 was checked for the first question, but this request does not calculate it.
    assert "₹1,03,750" in _problems(quick_answer.run(_request(company, "We paid out {Out}, and payroll cost ₹1,03,750.", **fees)))


def test_figure_from_another_month_is_refused_unless_that_month_is_named(company: Path) -> None:
    other = [{"label": "Other gross", "from": "M2/payroll.csv", "sum": "Gross_Pay"},
             {"label": "Other cost", "calc": "{Other gross} * 1"}]
    whole = {"records": str(company / "records")}

    def ask(answer: str) -> dict[str, Any]:
        request = _request(company, answer, other, **whole)
        for figure in request["figures"][:5]:
            if "from" in figure:
                figure["from"] = "M1/" + figure["from"]
        return quick_answer.run(request)

    assert "comes from 2026-08, not 2026-07" in _problems(ask("Payroll cost {Other gross}."))
    assert "comes from 2026-08, not 2026-07" in _problems(ask("Payroll cost {Other cost}."))
    assert ask("Payroll will rise to {Other gross} in August.")["passed"]


def test_rows_dated_after_the_month_are_refused_in_a_running_file(company: Path) -> None:
    (company / "records" / "M1" / "sales.csv").write_text(
        "Date,Amount\n2026-07-05,100\n2026-08-05,900\n2026-08-06,700\n", encoding="utf-8")
    late = [{"label": "Sales", "from": "sales.csv", "where": {"Date": "2026-08"}, "sum": "Amount"}]
    assert "comes from 2026-08" in _problems(quick_answer.run(_request(company, "Sales were {Sales}.", late)))


def test_rows_without_an_amount_must_be_disclosed(company: Path) -> None:
    (company / "records" / "M1" / "bills.csv").write_text(
        "Date,Bill,Amount\n2026-07-05,A,100\n2026-07-06,B,\n2026-07-07,C,TBC\n2026-07-08,D,50\n", encoding="utf-8")
    bills = {"label": "Bills", "from": "bills.csv", "sum": "Amount"}
    assert "2 row(s) in bills.csv have no usable amount (row 3, 4)" in _problems(
        quick_answer.run(_request(company, "Bills came to {Bills}.", [bills])))
    disclosed = {**bills, "gap": "two bills have no amount yet"}
    assert "Put these words in the answer" in _problems(
        quick_answer.run(_request(company, "Bills came to {Bills}.", [disclosed])))
    assert quick_answer.run(_request(company, "Bills came to {Bills}, but two bills have no amount yet.", [disclosed]))["passed"]
    # A bank file leaves money-out blank on money-in rows. That is not a gap.
    assert quick_answer.run(_request(company, "We paid out {Out}.", [{"label": "Out", "from": "bank.csv", "sum": "Paid"}]))["passed"]


def test_open_case_gap_still_blocks_the_quick_answer(company: Path) -> None:
    assert quick_answer.run(_request(company))["passed"]
    case = company / "findet-cases" / "test-traders-2026-07"
    cases.cmd_add_evidence(cases.build_parser().parse_args([
        "add-evidence", "--case-dir", str(case), "--file", str(company / "records" / "M1" / "bank.csv"), "--authorize-file",
        "--period", "2026-07", "--source-owner", "Bank", "--independence", "unverified"]))
    assert "bank.csv" in _problems(quick_answer.run(_request(company)))
    assert quick_answer.run(_request(company, GOOD + " I have not looked at bank.csv yet."))["passed"]


def test_changed_original_and_edited_working_file_are_refused(company: Path) -> None:
    request = _request(company)
    assert quick_answer.run(request)["passed"]
    case = company / "findet-cases" / "test-traders-2026-07"
    draft = next((case / "working").glob("answer-*.txt"))
    working = draft.with_suffix(".json")
    original = working.read_bytes()
    working.write_bytes(original.replace(b'"103750.00"', b'"203750.00"'))

    def kinds() -> set[str]:
        checked = review_report.review_case_deliverables(case_dir=case, summary_file=str(draft), finish=True, allow_open_tasks=True)
        return {e["kind"] for e in checked["errors"]}

    assert "figures_changed" in kinds()
    working.write_bytes(original)
    assert not kinds()
    payroll = company / "records" / "M1" / "payroll.csv"
    payroll.write_text(payroll.read_text(encoding="utf-8").replace("50,000", "80,000"), encoding="utf-8")
    assert {"evidence_integrity", "figures_changed"} <= kinds()
    with pytest.raises(cases.CaseError, match="Registered evidence has changed"):
        quick_answer.run(request)


def test_logged_but_invented_figures_are_recalculated_by_the_review(company: Path) -> None:
    assert quick_answer.run(_request(company))["passed"]
    case = company / "findet-cases" / "test-traders-2026-07"
    draft = next((case / "working").glob("answer-*.txt"))
    working = draft.with_suffix(".json")
    working.write_bytes(working.read_bytes().replace(b'"103750.00"', b'"203750.00"'))
    cases.cmd_log(cases.build_parser().parse_args([
        "log", "--case-dir", str(case), "--action", "analyze", "--summary", "edited",
        "--outputs-json", json.dumps({"out_file": f"working/{working.name}"})]))
    checked = review_report.review_case_deliverables(case_dir=case, summary_file=str(draft), finish=True, allow_open_tasks=True)
    assert any("differ from the original rows" in e["detail"] for e in checked["errors"])


def test_edited_report_is_still_refused(company: Path) -> None:
    assert quick_answer.run(_request(company))["passed"]
    report = next((company / "findet-cases").glob("*/reports/*-report.md"))
    report.write_text(report.read_text(encoding="utf-8") + "\nHand edit\n", encoding="utf-8")
    with pytest.raises(cases.CaseError, match="hand-edited"):
        quick_answer.run(_request(company))


def test_number_from_a_written_rule_must_be_in_that_row(company: Path) -> None:
    (company / "records" / "M1" / "rules.csv").write_text("Topic,Rule\nFund,12% of basic pay\n", encoding="utf-8")
    rate = {"label": "Fund rate", "kind": "percent", "from": "rules.csv", "row": 2}
    assert quick_answer.run(_request(company, "The fund rate is {Fund rate}.", [{**rate, "value": "12"}]))["passed"]
    assert "does not contain 13" in _problems(quick_answer.run(_request(company, "The rate is {Fund rate}.", [{**rate, "value": "13"}])))


def _without_currency(company: Path) -> None:
    for path in (company / "records").glob("*/*.csv"):
        path.write_text(path.read_text(encoding="utf-8").replace("₹", ""), encoding="utf-8")


def test_unstated_currency_is_accepted_and_disclosed_but_figures_are_still_checked(company: Path) -> None:
    _without_currency(company)
    result = quick_answer.run(_request(company, currency="not stated"))
    assert result["passed"], result
    assert "cost 103,750 for" in result["owner_text"] and "do not state a currency" in result["owner_text"]
    text = _problems(quick_answer.run(_request(company, "Payroll cost 103,751 in total, or about 9.9 lakh.", currency="not stated")))
    assert "103,751" in text and "9.9 lakh" in text


def test_counts_need_a_matching_label_and_percentages_need_inputs(company: Path) -> None:
    share = [{"label": "Fund share", "kind": "percent", "calc": "{Employer fund} / {Payroll cost} * 100"}]
    assert quick_answer.run(_request(company, "The fund is {Fund share} of the total.", share))["passed"]
    assert "7%" in _problems(quick_answer.run(_request(company, "The fund is 7% of the total.", share)))
    # Three staff were counted. The same digit cannot support a different claim.
    assert "3 days late" in _problems(quick_answer.run(_request(company, "The deposit was 3 days late.")))


def test_document_numbers_must_exist_in_the_records(company: Path) -> None:
    bank = [{"label": "Paid", "from": "bank.csv", "where": {"Ref": "B14"}, "column": "Paid"}]
    assert quick_answer.run(_request(company, "We paid {Paid} for INV-1014.\n1. Check it.\n2. File it.", bank))["passed"]
    assert "INV-1099" in _problems(quick_answer.run(_request(company, "We paid {Paid} for INV-1099.", bank)))


def test_assumptions_are_disclosed_and_internal_words_are_pointed_out(company: Path) -> None:
    guess = [{"label": "Rise", "assume": "1.1", "kind": "count", "why": "The owner expects a rise."}, {"label": "Next", "calc": "{Payroll cost} * {Rise}"}]
    assert "rests on an assumption" in _problems(quick_answer.run(_request(company, "Next month costs {Next}.", guess)))
    assert quick_answer.run(_request(company, "Assuming the rise you expect, next month costs {Next}.", guess))["passed"]
    rate = [{"label": "Rise", "assume": "12", "kind": "percent", "why": "A guess."}]
    assert "'12%' (Rise) rests on an assumption" in _problems(quick_answer.run(_request(company, "Pay will rise 12%.", rate)))
    unnamed = [{"label": "Rise", "assume": "1.1", "why": "The owner expects a rise."}]
    assert "say what this number is" in _problems(quick_answer.run(_request(company, "It rises {Rise}.", unnamed)))
    # Style is advice. Repeating a right amount or naming a check misleads nobody about the money.
    result = quick_answer.run(_request(company, "Pay cost {Gross pay}. That is {Gross pay} gross, and gross pay of {Gross pay} is final. See EV-001."))
    assert result["passed"] and any("'EV-001'" in note for note in result["check"])


def test_due_dates_must_come_from_a_record_or_a_sourced_rule(company: Path) -> None:
    assert "Due date '16 August 2026' is not in the records" in _problems(
        quick_answer.run(_request(company, "The fund of {Employer fund} is due on 16 August 2026.")))
    rule = [{"label": "Tax due", "rule": "tds_deposit"}]
    assert "due on 7 August 2026" in quick_answer.run(_request(company, "Withheld tax is due on {Tax due}.", rule, country="IN"))["owner_text"]
    assert "no sourced due date for IN called 'pf'" in _problems(
        quick_answer.run(_request(company, "The fund is due on {PF}.", [{"label": "PF", "rule": "pf"}], country="IN")))
    # Another country's company never receives an Indian date, and a missing country is never taken as India.
    assert "belongs to one country" in _problems(quick_answer.run(_request(company, "Withheld tax is due on {Tax due}.", rule)))
    for country in ("GB", "AE", "US"):
        assert f"no sourced due date for {country}" in _problems(
            quick_answer.run(_request(company, "Withheld tax is due on {Tax due}.", rule, country=country)))


def test_review_refuses_a_rule_day_that_contradicts_its_date(company: Path) -> None:
    rule = [{"label": "Tax due", "rule": "tds_deposit"}]
    text = _problems(quick_answer.run(_request(
        company, "Tax is payable by the 7th of the following month, i.e. by 8 August 2026.", rule, country="IN")))
    assert "'7th of the following month' does not match the date beside it, '8 August 2026'" in text
    assert "7 August 2026" in text


@pytest.mark.parametrize(("text", "wrong"), [
    ("by the 7th of the following month, i.e. by 8 August 2026", True),
    ("by the 7th of the following month, i.e. by 7 August 2026", False),
    ("by 7 September 2026 (the 7th of the following month)", True),
    ("last day of the following month, 30 August 2026", True),
    ("the 15th of the following month: 15 July 2026 for June", False),
    ("TDS on the 7th of the following month, the fund on 15 August 2026", False),
    ("the 20th of the following month is a holiday, so 21 August 2026", False),
    ("the 20th of the following month is a Sunday, so 21 August 2026", True),  # It is a Thursday.
])
def test_rule_day_and_date(text: str, wrong: bool) -> None:
    assert bool(due_dates.rule_day_conflicts(text, "2026-07")) is wrong


def test_due_date_command_uses_only_the_rules_file() -> None:
    assert [d["due_date"] for d in due_dates.due_dates("2026-07", "IN")["due_dates"]] == ["2026-08-07", "2026-08-15", "2026-08-15"]
    assert due_dates.due_dates("2027-03", "in")["due_dates"][0]["due_date"] == "2027-04-30"
    assert due_dates.due_dates("2026-12", "IN")["due_dates"][0]["due_date"] == "2027-01-07"
    missing = " ".join(due_dates.due_dates("2026-07", "IN")["not_in_rules_file"])
    assert "GSTR-3B" in missing and "Provident Fund" in missing
    abroad = due_dates.due_dates("2026-07", "GB")
    assert abroad["due_dates"] == [] and "GST" not in str(abroad) and "GB" in abroad["for_the_rest"]
    with pytest.raises(ValueError, match="country"):
        due_dates.due_dates("2026-07", "")


def test_comma_after_an_amount_is_punctuation() -> None:
    mentions = review_report._extract_monetary_mentions("The fund of ₹40,404, tax of INR 4,800, and ₹1,2,3 more")
    assert [str(m["value"]) for m in mentions] == ["40404", "4800", "None"]


def test_profile_describes_a_folder_in_one_call(company: Path) -> None:
    folder = company / "records"
    profile = discover.profile_folder(folder)
    payroll = profile["files"]["M1/payroll.csv"]
    assert "Gross_Pay: total 100750, 20250 to 50000" in payroll["columns"]
    assert payroll["months"].startswith("2026-07 (from the other files")
    assert "Received: total 90000, 90000 to 90000, 3 blank" in profile["files"]["M1/bank.csv"]["columns"]
    assert any("payroll.csv:Emp_Code" in link for link in profile["links"])
    assert profile["files"]["M1/calendar.csv"]["all_rows"][0].startswith("2: Provident fund")


def test_template_is_accepted_by_the_reader(company: Path) -> None:
    folder = company / "records" / "M1"
    folder.joinpath("payroll_register.csv").write_text(
        "Emp_Code,Gross_Pay,Employer_Fund,Net_Pay\nE07,100,10,90\nE08,200,20,180\n", encoding="utf-8")
    folder.joinpath("compliance_calendar.csv").write_text("Key,Due_Date\npayroll,15/08/2026\n", encoding="utf-8")
    folder.joinpath("customer_open_items.csv").write_text("Customer,Outstanding\nA,5\nB,9\n", encoding="utf-8")
    guide = (Path(__file__).resolve().parents[1] / "references" / "checked-work.md").read_text(encoding="utf-8")
    examples: list[dict[str, Any]] = [quick_answer.EXAMPLE, json.loads(guide.split("```json")[1].split("```")[0])]
    for example in examples:
        result = quick_answer.run({**example, "records": str(folder)})
        assert result["passed"], result
        assert "cost ₹330 for 2 staff" in result["owner_text"]


def _file(company: Path, name: str, text: str, month: str = "M1") -> None:
    (company / "records" / month / name).write_text(text, encoding="utf-8")


def _whole(company: Path, answer: str, extra: list[dict[str, Any]] | None = None, **changes: Any) -> dict[str, Any]:
    """Ask with both months in the records folder. The fixture figures come from July."""
    request = _request(company, answer, extra, **{"records": str(company / "records"), **changes})
    for figure in request["figures"]:
        if "from" in figure and "/" not in figure["from"]:
            figure["from"] = "M1/" + figure["from"]
    return quick_answer.run(request)


# --- Percentages

@pytest.mark.parametrize(("calc", "shown"), [
    ("{Employer fund} / {Gross pay}", "3%"), ("{Employer fund} / {Gross pay} * 100", "3%"), ("100 * {Employer fund} / {Gross pay}", "3%"),
    ("{Payroll cost} / {Gross pay} - 1", "3%"), ("{Gross pay} / {Payroll cost}", "97.1%"), ("({Rate} / 100) * {Gross pay} / {Payroll cost}", "9.7%"),
])
def test_plain_division_becomes_a_percentage(company: Path, calc: str, shown: str) -> None:
    extra = [{"label": "Rate", "assume": "10", "kind": "percent", "why": "A round rate."}, {"label": "Share", "kind": "percent", "calc": calc}]
    result = quick_answer.run(_request(company, "", extra))
    assert result["figures"]["Share"] == shown, result
    assert "Gross pay = ₹1,00,750" in result["working"]["Share"]


def test_percentage_that_cannot_be_right_is_refused(company: Path) -> None:
    def ask(calc: str, answer: str = "The employer fund is {Share} of gross pay.", **more: Any) -> str:
        return _problems(quick_answer.run(_request(company, answer, [{"label": "Share", "kind": "percent", "calc": calc, **more}])))

    assert "is not a share of gross pay. It divides by Employer fund" in ask("{Gross pay} / {Employer fund}")
    assert "multiplied or divided by 100 too often" in ask("{Employer fund} / {Gross pay} * 100 * 100")
    _file(company, "small.csv", "Item,Cost\nPin,₹20\n")
    small: list[dict[str, Any]] = [{"label": "Pin", "from": "small.csv", "row": 2, "column": "Cost"}, {"label": "Share", "kind": "percent", "calc": "{Pin} / {Gross pay}"}]
    assert 'would be shown as 0%. Add "decimals": 2' in _problems(quick_answer.run(_request(company, "Pins are {Share} of gross pay.", small)))
    amount = [{"label": "Rate", "assume": "10", "kind": "percent", "why": "x"}, {"label": "Cut", "calc": "{Gross pay} * {Rate}"}]
    assert "this result is a percentage" in _problems(quick_answer.run(_request(company, "Assuming that, the cut is {Cut}.", amount)))


# --- Periods

def test_period_with_a_missing_month_is_not_presented_as_complete(company: Path) -> None:
    # An unpaid-leave column does not make a payroll register an open list of bills.
    for month in ("M1", "M2"):
        path = company / "records" / month / "payroll.csv"
        head, *rows = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join([head + ",Unpaid_Leave_Days", *(row + ",0" for row in rows)]) + "\n", encoding="utf-8")
    second = [{"label": "August gross", "from": "M2/payroll.csv", "sum": "Gross_Pay"},
              {"label": "Two months", "calc": "{Gross pay} + {August gross}"},
              {"label": "Uneven", "calc": "{Two months} + {Employer fund}"}]
    both: dict[str, Any] = {"period": "2026-07 to 2026-08"}
    missing = "covers July 2026, but not August 2026"
    assert missing in _problems(_whole(company, "Payroll for July to August cost {Payroll cost}.", **both))
    assert missing in _problems(_whole(company, "Payroll cost {Payroll cost}.", **both))
    # The same claim is wrong in a request for one month.
    assert missing in _problems(_whole(company, "Payroll for July to August cost {Payroll cost}."))
    # One part of the sum covers both months and the other only July.
    assert missing in _problems(_whole(company, "Payroll for July to August cost {Uneven}.", second, **both))
    assert "not the full year" in _problems(_whole(company, "Gross pay for the full year was {Two months}.", second, **both))
    for answer in ("July payroll cost {Payroll cost}.", "Gross pay for July to August was {Two months}.",
                   "Payroll for July to August cost {Payroll cost}, but the August records are missing."):
        result = _whole(company, answer, second, **both)
        assert result["passed"], result


def test_change_between_two_months_needs_only_those_two(company: Path) -> None:
    _month(company / "records" / "M3", "2026-09", "10", ("70,000", "32,500", "24,250"))
    ends = [{"label": "Later", "from": "M3/payroll.csv", "sum": "Gross_Pay"}, {"label": "Growth", "calc": "({Later} - {Gross pay}) / {Gross pay}", "kind": "percent"},
            {"label": "Both", "calc": "{Later} + {Gross pay}"}]
    period: dict[str, Any] = {"period": "2026-07 to 2026-09"}
    assert _whole(company, "Gross pay grew {Growth} from July to September.", ends, **period)["passed"]
    assert "but not August 2026" in _problems(_whole(company, "Gross pay for July to September was {Both}.", ends, **period))


def test_dated_rows_chosen_for_one_month_do_not_cover_the_period(company: Path) -> None:
    _file(company, "sales.csv", "Date,Customer,Amount\n2026-07-05,A,₹100\n2026-08-05,B,₹900\n")
    both: dict[str, Any] = {"period": "2026-07 to 2026-08"}
    one = [{"label": "Sales", "from": "sales.csv", "where": {"Date": "2026-08"}, "sum": "Amount"}]
    assert "covers August 2026, but not July 2026" in _problems(_whole(company, "Sales for July to August were {Sales}.", one, **both))
    # Customer B bought only in August, but the file covers both months.
    buyer = [{"label": "Sales", "from": "sales.csv", "where": {"Customer": "B"}, "sum": "Amount"}]
    assert _whole(company, "Sales to B for July to August were {Sales}.", buyer, **both)["passed"]


def test_month_must_sit_beside_the_amount(company: Path) -> None:
    other = [{"label": "Other gross", "from": "M2/payroll.csv", "sum": "Gross_Pay"}, {"label": "Rise", "calc": "{Other gross} - {Gross pay}"}]
    for answer in ("July payroll cost {Other gross}, compared with August.", "Compared with August, payroll cost {Other gross}."):
        assert "comes from 2026-08, not 2026-07" in _problems(_whole(company, answer, other)), answer
    for answer in ("Gross pay rose from {Gross pay} in July to {Other gross} in August.", "In August, gross pay was {Other gross}.",
                   "July gross pay was {Gross pay}, against August's {Other gross}.", "August gross pay was {Rise} more than July."):
        result = _whole(company, answer, other)
        assert result["passed"], (answer, result)


# --- Currency

def test_currency_must_agree_with_the_chosen_rows(company: Path) -> None:
    assert "payroll.csv shows INR for these rows, not USD" in _problems(quick_answer.run(_request(company, currency="USD")))
    assert "payroll.csv shows INR for these rows. Set" in _problems(quick_answer.run(_request(company, currency="not stated")))
    _file(company, "receipts.csv", "Date,Customer,Amount,Currency,Foreign_Amount\n2026-07-03,A,₹500,INR,\n2026-07-04,B,₹860,USD,10\n")
    _file(company, "projects.csv", "Project,Currency,Fee\nP1,USD,58\nP2,INR,70000\n")
    abroad: dict[str, Any] = {"label": "Receipts", "from": "receipts.csv", "sum": "Foreign_Amount", "where": {"Currency": "USD"}}
    assert "receipts.csv shows USD for these rows, not INR" in _problems(quick_answer.run(_request(company, "Overseas receipts were {Receipts}.", [abroad])))
    fees: dict[str, Any] = {"label": "Fees", "from": "projects.csv", "sum": "Fee"}
    assert "mixes currencies in Fee (USD in row 2; INR in row 3)" in _problems(quick_answer.run(_request(company, "Fees are {Fees}.", [fees])))
    # The Currency column describes the foreign amount. The home amount is still in rupees.
    home: dict[str, Any] = {"label": "Receipts", "from": "receipts.csv", "sum": "Amount"}
    assert quick_answer.run(_request(company, "Receipts were {Receipts}.", [home]))["passed"]
    request = _request(company, "Overseas receipts were {Receipts}.", currency="USD")
    assert "were USD 10." in quick_answer.run({**request, "figures": [abroad]})["owner_text"]


def test_currency_that_no_record_shows_needs_a_named_source(company: Path) -> None:
    _file(company, "bills.csv", "Bill,Cost\nA,100\n")
    bills = [{"label": "Bills", "from": "bills.csv", "sum": "Cost"}]
    # One currency in the files beside it is enough, and the agent is told which file.
    result = quick_answer.run(_request(company, "Bills cost {Bills}.", bills))
    assert result["passed"] and any("bills.csv shows no currency. INR is taken from" in note for note in result["check"])
    _without_currency(company)
    assert "nothing in payroll.csv shows that Gross_Pay is in INR" in _problems(quick_answer.run(_request(company, business="Second Traders")))
    _file(company, "profile.csv", "Item,Detail\nBooks,Kept in INR\n")
    assert quick_answer.run(_request(company, currency_from="profile.csv", business="Second Traders"))["passed"]
    assert "profile.csv does not state USD" in _problems(quick_answer.run(_request(company, currency="USD", currency_from="profile.csv", business="Third Traders")))


def test_large_amounts_pass_when_no_currency_is_stated(company: Path) -> None:
    _without_currency(company)
    _file(company, "assets.csv", "Item,Cost\nPlant,2316300\nLand,12345678\n")
    assets: list[dict[str, Any]] = [{"label": "Plant", "from": "assets.csv", "row": 2, "column": "Cost"}, {"label": "Land", "from": "assets.csv", "row": 3, "column": "Cost"}]
    result = quick_answer.run(_request(company, "Plant cost {Plant} and land cost {Land}.", assets, currency="not stated"))
    assert result["passed"] and "Plant cost 2,316,300 and land cost 12,345,678." in result["owner_text"], result
    # Indian grouping is read too, and a wrong amount is still refused in either form.
    assert quick_answer.run(_request(company, "Plant cost 23,16,300 and land cost 1,23,45,678.", assets, currency="not stated"))["passed"]
    text = _problems(quick_answer.run(_request(company, "Plant cost 2,316,301 and land cost 1,23,45,679.", assets, currency="not stated")))
    assert "'2,316,301'" in text and "'1,23,45,679'" in text


# --- Numbers from the owner, sums and words

def test_number_from_the_question_is_attributed_to_the_owner(company: Path) -> None:
    question = "Did payroll cost 9900000 in July?"
    said: list[dict[str, Any]] = [{"label": "Payroll guess", "from": "question", "value": 9900000}, {"label": "Payroll twice", "calc": "{Payroll guess} * 2"}]
    for name in ("Payroll guess", "Payroll twice"):
        assert "comes from the owner's question, not from a record" in _problems(
            quick_answer.run(_request(company, f"Payroll cost {{{name}}}.", said, question=question)))
    assert quick_answer.run(_request(company, "You said payroll cost {Payroll guess}. The records show {Payroll cost}.", said, question=question))["passed"]


@pytest.mark.parametrize(("answer", "right"), [
    ("Gross pay {Gross pay} plus employer fund {Employer fund} comes to {Payroll cost}.", True),
    ("Gross pay {Gross pay} plus employer fund {Employer fund} comes to {Net}.", False),
    ("Payroll cost {Payroll cost} less the fund of {Employer fund} leaves {Gross pay}.", True),
    ("Payroll cost {Payroll cost} less the fund of {Employer fund} leaves {Net}.", False),
    ("Gross pay of {Gross pay} and employer fund of {Employer fund} come to {Net}.", False),
    ("July payroll cost {Payroll cost}: {Gross pay} of gross pay plus {Employer fund} of employer fund.", True),
    ("July payroll cost {Payroll cost}: {Gross pay} of gross pay plus {Net} net.", False),
    ("Gross pay was {Gross pay}, the fund was {Employer fund} and payroll cost came to {Payroll cost}.", True),
])
def test_sums_written_in_words_must_add_up(company: Path, answer: str, right: bool) -> None:
    net = [{"label": "Net", "calc": "{Gross pay} - {Employer fund}"}]
    result = quick_answer.run(_request(company, answer, net))
    assert result["passed"] is right, result
    if not right:
        assert "The sum does not add up" in _problems(result)


def test_amounts_in_words_are_refused(company: Path) -> None:
    text = _problems(quick_answer.run(_request(company, "Payroll cost about twenty five lakh rupees, and the bonus was fifty thousand rupees.")))
    assert "twenty five lakh rupees; fifty thousand rupees" in text
    assert answer_wording.amounts_in_words("a million, two and a half crore, ten dollars") == ["a million", "two and a half crore", "ten dollars"]
    assert not answer_wording.amounts_in_words("Two staff left in one month. Two hundred bills are open.")


# --- Names and rows

def test_figure_under_another_name_or_from_another_row_is_refused(company: Path) -> None:
    _file(company, "staff.csv", "Emp_Code,Name,Net_Pay\nE01,Asha Rao,₹40\nE02,Ravi Shah,₹50\nE03,Meera Iyer,₹60\n")
    text = _problems(quick_answer.run(_request(company, "July payroll cost {Gross pay} and the employer fund is {Payroll cost}.")))
    assert "calls this 'Payroll cost', but it is the figure 'Gross pay'" in text
    assert "calls this 'Employer fund', but it is the figure 'Payroll cost'" in text
    pay: list[dict[str, Any]] = [{"label": "Her pay", "from": "staff.csv", "row": 3, "column": "Net_Pay"}]
    for name in ("Asha Rao", "Asha"):
        assert "row 3 of staff.csv belongs to Ravi Shah, not Asha Rao" in _problems(
            quick_answer.run(_request(company, f"{name} earned pay of {{Her pay}}.", pay)))
    right = quick_answer.run(_request(company, "Ravi Shah earned pay of {Her pay}, unlike Asha.", pay))
    assert right["passed"] and right["working"]["Her pay"] == "staff.csv, row 3, Ravi Shah: Net_Pay"


def test_working_shows_where_each_figure_came_from(company: Path) -> None:
    shown = quick_answer.run(_request(company, ""))["working"]
    assert shown["Gross pay"] == "payroll.csv, 3 rows (2 to 4): sum of Gross_Pay"
    assert shown["Payroll cost"] == "Gross pay + Employer fund, where Employer fund = ₹3,000; Gross pay = ₹1,00,750"
    assert shown["Fund due"] == "calendar.csv, row 2: Due_Date"
    odd = quick_answer.run(_request(company, "The company spent {Payroll cost} in July."))
    assert odd["passed"] and any(note.startswith("Payroll cost: no word of this name") for note in odd["check"])


# --- Claims

@pytest.mark.parametrize(("answer", "problem"), [
    ("Ravi has been siphoning money.", "'siphoning'"), ("Ravi was cooking the books.", "'cooking the books'"),
    ("This is a fake invoice.", "'fake'"), ("The supplier is a shell company.", "'shell company'"),
    ("Payroll cost {Payroll cost}. Everything is fully reconciled.", "'fully reconciled' says more"),
    ("Payroll cost {Payroll cost}. There are no issues.", "'no issues' says more"),
    ("The provident fund of {Employer fund} has been paid.", "'has been paid' needs a figure from a bank"),
    ("Payroll cost {Payroll cost} and the return was filed.", "'was filed' needs a figure from a return"),
    ("The provident fund has been paid. The bank shows {Out} paid out.", "'has been paid' needs a figure from a bank"),
])
def test_unsupported_accusations_clearance_and_payment_are_refused(company: Path, answer: str, problem: str) -> None:
    bank = [{"label": "Out", "from": "bank.csv", "sum": "Paid"}]
    assert problem in _problems(quick_answer.run(_request(company, answer, bank)))


def test_supported_or_doubtful_payment_wording_passes(company: Path) -> None:
    bank = [{"label": "Supplier payment", "from": "bank.csv", "where": {"Ref": "B14"}, "column": "Paid"}]
    for answer in ("The supplier payment of {Supplier payment} has been paid.", "I cannot confirm that the fund of {Employer fund} has been paid.",
                   "{Staff paid} staff were paid in July.", "The books are not fully reconciled. Payroll cost {Payroll cost}."):
        result = quick_answer.run(_request(company, answer, bank))
        assert result["passed"], (answer, result)


# --- Due dates

CALENDAR = ("Item,For_Period,Due_Date,Key\nTDS deposit (suppliers and salaries),2026-07,07/08/2026,withholding\n"
            "Provident Fund and Professional Tax deposit,2026-07,15/08/2026,payroll\nReturn,2026-07,20/08/2026,sales\n")


@pytest.mark.parametrize(("answer", "problem"), [
    ("Pay the salary tax by 8 August 2026.", "Due date '8 August 2026' is not in the records"),
    ("Salary tax must reach the government on 25 August 2026.", "Due date '25 August 2026' is not in the records"),
    ("Pay the TDS by the 8th of August 2026.", "Due date '8th of August 2026' is not in the records"),
    ("Pay the TDS by the 8th of the following month.", "Due date 'the 8th of the following month' is not in the records"),
    ("Pay the TDS by 1 July 2026.", "Due date '1 July 2026' is not in the records"),
    ("Salary tax is due by 15 August 2026.", "gives 7 August 2026, not 15 August 2026"),
    ("The fund is {Employer fund}. Salary tax is due by {Fund due}.", "gives 7 August 2026, not 15 August 2026"),
    ("Pay the salary tax by 7 August 2026.", ""), ("By {Fund due}, pay the fund, and by 7 August 2026 pay the TDS.", ""),
    ("The provident fund is {Employer fund}. It is due on {Fund due}.", ""), ("Pay the TDS by the 7th of the following month.", ""),
])
def test_every_future_date_belongs_to_what_the_sentence_names(company: Path, answer: str, problem: str) -> None:
    _file(company, "calendar.csv", CALENDAR)
    request = _request(company, answer)
    request["figures"][4]["where"] = {"Item": "~Provident"}
    result = quick_answer.run(request)
    assert problem in _problems(result) if problem else result["passed"], result


def test_calendar_rule_is_turned_into_a_date(company: Path) -> None:
    _file(company, "filing_calendar.csv", "Filing,How_Often,Due\nGSTR-3B,monthly,Day 20 of the following month\nTDS return,quarterly,31 days after the quarter ends\n")
    rules = [{"label": "GST due", "from": "filing_calendar.csv", "where": {"Filing": "GSTR-3B"}, "column": "Due"},
             {"label": "Quarter due", "from": "filing_calendar.csv", "where": {"Filing": "TDS return"}, "column": "Due"}]
    result = quick_answer.run(_request(company, "GST is due by {GST due}. The TDS return is due by {Quarter due}.", rules))
    assert result["passed"] and "GST is due by 20 August 2026. The TDS return is due by 31 October 2026." in result["owner_text"], result
    assert "GST due: Worked out from 'Day 20 of the following month' for 2026-07." in result["check"]
    assert quick_answer.run(_request(company, "GST is due on day 20 of the following month.", rules))["passed"]
    assert "'day 21 of the following month'" in _problems(quick_answer.run(_request(company, "GST is due on day 21 of the following month.", rules)))
    # Without that figure, the message names the file to use.
    assert "The records folder has calendar.csv, filing_calendar.csv" in _problems(quick_answer.run(_request(company, "GST is due by 21 August 2026.")))


def test_rule_day_for_an_unnamed_earlier_month_is_not_a_conflict() -> None:
    earlier = "The deposit for the earlier month was due by the 7th of the next month, 7 July 2026."
    assert not due_dates.rule_day_conflicts(earlier, "2026-07")
    assert due_dates.rule_day_conflicts(earlier.replace("7 July", "8 July"), "2026-07")
    later = due_dates.rule_day_conflicts(earlier.replace("7 July", "7 October"), "2026-07")
    assert later and "name that month in the sentence" in later[0]
    assert due_dates.rule_day_conflicts("The deposit was due by the 7th of the next month, 7 July 2026.", "2026-07")


def test_guide_examples_for_percentages_and_calendar_rules_work(company: Path) -> None:
    guide = (Path(__file__).resolve().parents[1] / "references" / "answer-request.md").read_text(encoding="utf-8")
    examples = [json.loads(text) for text in re.findall(r"`(\{\"label\".*?\})`", guide)]
    assert [e["label"] for e in examples] == ["Fund share", "GST due"]
    _file(company, "filing_calendar.csv", "Filing,Due\nGSTR-3B,Day 20 of the following month\n")
    shown = quick_answer.run(_request(company, "", examples))["figures"]
    assert (shown["Fund share"], shown["GST due"]) == ("3%", "20 August 2026")

@pytest.mark.skipif(sys.platform != "win32", reason="Windows restricted host")
@pytest.mark.parametrize("fail", [False, True])
def test_disposable_review_stays_in_private_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    private = tmp_path / "private"
    private.mkdir()
    prior = private / "earlier.txt"
    prior.write_text("keep", encoding="utf-8")
    monkeypatch.setenv("FINDET_WORKSPACE", str(private))

    def check(request: dict[str, Any]) -> dict[str, Any]:
        scratch = finmath.configured_workspace()
        assert scratch is not None and scratch.parent == private.resolve()
        assert "case_dir" not in request
        (scratch / "findet-cases").mkdir()
        if fail:
            raise ValueError("incomplete")
        return {"passed": True, "case_dir": str(scratch)}

    monkeypatch.setattr(quick_answer, "run", check)
    if fail:
        with pytest.raises(ValueError, match="incomplete"):
            quick_answer.run_unsaved({})
    else:
        result = quick_answer.run_unsaved({"case_dir": str(private)})
        assert result["saved"] is False and "case_dir" not in result
    assert finmath.configured_workspace() == private.resolve()
    assert list(private.iterdir()) == [prior] and prior.read_text(encoding="utf-8") == "keep"
