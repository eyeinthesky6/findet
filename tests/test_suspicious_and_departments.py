"""The suspicious-payment pass on raw exports, and the record of when each department was last reviewed."""

from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import case_manager  # noqa: E402
import department_reviews  # noqa: E402
import discover  # noqa: E402


def _write(folder: Path, name: str, text: str) -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _found(folder: Path) -> str:
    return "\n".join(item["check"] for item in discover.profile_folder(folder)["suspicious_payment_checks"]["found"])


def test_one_account_for_a_supplier_and_a_member_of_staff(tmp_path: Path) -> None:
    _write(tmp_path, "suppliers.csv", "Supplier,Bank A/c\nOak Traders,1234567890\nElm Tools,9988776655\n")
    _write(tmp_path, "staff list.csv", "Employee,Joined,Bank A/c\nAsha Rao,2024-01-01,1234 567890\nBen Low,2024-01-01,5566778899\n")
    text = _found(tmp_path)
    assert "ending 7890 is used for" in text and "Oak Traders" in text and "Asha Rao" in text and "Elm Tools" not in text


def test_one_person_under_two_spellings_is_no_lead(tmp_path: Path) -> None:
    _write(tmp_path, "suppliers.csv", "Supplier,Bank A/c\nRao Asha K,1234567890\nElm Tools,5566001122\n")
    _write(tmp_path, "staff list.csv", "Employee,Joined,Bank A/c\nAsha Rao,2024-01-01,1234567890\n")
    assert "bank account" not in _found(tmp_path)


def test_a_masked_account_is_compared_by_its_last_digits_only(tmp_path: Path) -> None:
    _write(tmp_path, "staff_list.csv", "Employee,Joined,Bank_Account_Last4\nAsha Rao,2024-01-01,7718\nBen Low,2024-01-01,1008\nCy Day,2026-06-01,7718\n")
    text = _found(tmp_path)
    assert "Asha Rao (row 2) and Cy Day (row 4) have bank accounts with the same last four digits, 7718. Compare the full numbers" in text and "Ben Low" not in text


def _orders_and_bills(folder: Path, dearer: int) -> None:
    _write(folder, "purchase_orders.csv", "PO_No,PO_Date,Supplier,Item,Qty,Unit_Price\n" + "".join(f"PO-{n},2026-06-20,Oak,Tape,{100 + n},5\n" for n in range(1, 7)))
    _write(folder, "purchase_register.csv", "Invoice Date,Invoice No.,Party Name,Description,Order_Ref,Qty,Unit_Price,Payable\n"
           + "".join(f"2026-07-{n:02d},B-{n}0,Oak,Tape,PO-{n},{100 + n},{6 if n <= dearer else 5},{(100 + n) * 6}\n" for n in range(1, 7)))


def test_a_few_dear_bills_are_named_but_not_a_price_kept_on_another_basis(tmp_path: Path) -> None:
    _orders_and_bills(tmp_path / "a", 2)
    _orders_and_bills(tmp_path / "b", 6)
    assert "B-20 at 6, ordered at 5" in _found(tmp_path / "a") and "ordered at" not in _found(tmp_path / "b")


def test_one_receipt_claimed_twice(tmp_path: Path) -> None:
    head = "Claim_No,Claim_Date,Name,Category,Receipt_No,Amount\n"
    _write(tmp_path / "a", "expense_claims.csv", head + "C1,2026-07-03,Asha Rao,Hotel,R753,9924\nC2,2026-07-22,Asha Rao,Hotel,R753,9924\nC3,2026-07-23,Ben Low,Meal,K1,50\n")
    _write(tmp_path / "b", "expense_claims.csv", head + "C1,2026-07-03,Asha Rao,Hotel,R753,9924\nC2,2026-07-22,Asha Rao,Hotel,R754,9924\nC3,2026-07-23,Ben Low,Meal,K1,50\n")
    assert "receipt R753 for 9,924 is claimed 2 times, by Asha Rao" in _found(tmp_path / "a") and _found(tmp_path / "b") == ""


def test_cover_that_ran_out_and_cover_that_was_renewed(tmp_path: Path) -> None:
    sales = "Date,Invoice,Customer,Amount\n2026-07-01,S1,A,5\n2026-08-31,S2,B,6\n"
    head = "Vehicle,Policy_No,Insurer,Start_Date,End_Date,Premium\nV-1,M1,Gulf,2025-08-01,2026-07-31,500\nV-2,M2,Gulf,2026-01-01,2026-12-31,500\n"
    for name, more in (("a", ""), ("b", "V-1,M9,Gulf,2026-08-01,2027-07-31,500\n")):
        _write(tmp_path / name, "sales.csv", sales)
        _write(tmp_path / name, "insurance_register.csv", head + more)
    text = _found(tmp_path / "a")
    assert "V-1: the cover, licence or registration ended on 2026-07-31" in text and "V-2" not in text
    assert "ended on" not in _found(tmp_path / "b")


def test_a_receipt_for_an_invoice_still_shown_as_unpaid(tmp_path: Path) -> None:
    _write(tmp_path, "bank.csv", "Date,Narration,Withdrawal,Deposit,Balance\n2026-07-01,Rent,100,,900\n2026-07-02,Fuel,50,,850\n2026-07-03,BY OAK INV-1019,,70,920\n2026-07-04,BY ELM INV-1020,,30,950\n")
    _write(tmp_path, "customer_open_items.csv", "Customer,Invoice,Due,Outstanding\nOak,INV-1019,2026-07-20,70\nElm,INV-1021,2026-07-20,30\n")
    text = _found(tmp_path)
    assert "70 came in on 2026-07-03 naming INV-1019" in text and "INV-1021" not in text


def _one_line_ledger(folder: Path, extra: str) -> None:
    lines = "".join(f"2026-07-{n:02d},E{n},Driver Receivable,Daily Rental Revenue,{n * 10},D-{n},RC-10{n:02d},Hire\n" for n in range(1, 25))
    _write(folder, "general_ledger.csv", "Date,Event_ID,Debit_Account_Name,Credit_Account_Name,Amount,Party,Ref,Memo\n" + lines + extra)


def test_a_ledger_with_both_accounts_on_one_line(tmp_path: Path) -> None:
    _one_line_ledger(tmp_path / "a", "2026-07-25,E30,Bank,Daily Rental Revenue,1500,D-9,DP-0009,Security deposit\n")
    policy = "".join(f"2026-{m}-01,X{m},Insurance,Prepaid,450,V-1,MP-31011,Cover\n" for m in ("05", "06", "07"))
    batch = "".join(f"2026-07-28,Y{n},Pension payable,Bank,{100 + n // 2},Fund,GB-2608,Fund\n" for n in range(6))
    _one_line_ledger(tmp_path / "b", policy + batch)
    assert "puts 1,500 in Daily Rental Revenue, but its text says 'Security deposit'" in _found(tmp_path / "a") and _found(tmp_path / "b") == ""


def _pay(folder: Path, left: str) -> None:
    _write(folder, "employee master.csv", f"Code,Name,Joined,Left on\nE1,Asha Rao,2024-01-01,\nE2,Ben Low,2024-01-01,{left}\n")
    for month in ("2026-06", "2026-07"):
        _write(folder, f"salary register {month}.csv", "Code,Name,Net Pay\nE1,Asha Rao,900\nE2,Ben Low,800\n")


def test_pay_after_leaving_and_a_final_month_that_is_normal(tmp_path: Path) -> None:
    _pay(tmp_path / "a", "2026-05-12")
    _pay(tmp_path / "b", "2026-07-20")
    assert "Ben Low left on 2026-05-12 but the pay records show pay of 1,600" in _found(tmp_path / "a")
    assert "left on" not in _found(tmp_path / "b")


def test_overtime_above_the_clock_and_pay_without_attendance(tmp_path: Path) -> None:
    _write(tmp_path, "attendance 2026-07.csv", "Code,Name,Days Present,OT Hours\nE1,Asha Rao,24,10\nE2,Ben Low,0,0\nE3,Cy Day,24,8\n")
    _write(tmp_path, "salary register 2026-07.csv", "Code,Name,OT Hours,Net Pay\nE1,Asha Rao,40,1200\nE2,Ben Low,0,800\nE3,Cy Day,8,900\n")
    text = _found(tmp_path)
    assert "Asha Rao 2026-07: 40 paid, 10 recorded" in text and "Ben Low has no day present but was paid 800" in text and "Cy Day" not in text


_BILLS = "Date,Bill No,Supplier,Item,Qty,Rate,Bill Total,PO No\n"


def test_one_bill_under_two_number_styles(tmp_path: Path) -> None:
    _write(tmp_path / "a", "purchase register.csv", _BILLS + "2026-07-01,OAK/26-27/0375,Oak,Tape,10,5,50,P1\n2026-07-09,OAK-375,Oak,Tape,10,5,50,P2\n2026-07-10,E-1,Elm,Nails,1,9,9,P3\n")
    _write(tmp_path / "b", "purchase register.csv", _BILLS + "2026-07-01,OAK/26-27/0375,Oak,Tape,10,5,50,P1\n2026-07-09,OAK/26-27/0376,Oak,Tape,10,5,50,P2\n2026-07-10,E-1,Elm,Nails,1,9,9,P3\n")
    assert "same running number" in _found(tmp_path / "a") and "same running number" not in _found(tmp_path / "b")


def _purchases(folder: Path, received: int, billed_rate: str) -> None:
    rows = [f"2026-07-{n:02d},B-{n},Oak,Tape,{100 + n},5,{500 + 5 * n},P{n}" for n in range(1, 11)]
    rows[4] = f"2026-07-05,B-5,Oak,Tape,105,{billed_rate},525,P5"
    _write(folder, "purchase register.csv", _BILLS + "\n".join(rows) + "\n")
    _write(folder, "purchase orders.csv", "PO No,PO Date,Supplier,Item,Qty,Rate\n" + "".join(f"P{n},2026-06-20,Oak,Tape,{100 + n},5\n" for n in range(1, 11)))
    _write(folder, "goods received GRN.csv", "GRN No,Date,PO No,Supplier,Item,Qty Received\n"
           + "".join(f"G{n},2026-06-28,P{n},Oak,Tape,{received if n == 5 else 100 + n}\n" for n in range(1, 11)))


def test_a_bill_above_the_goods_received_and_the_price_ordered(tmp_path: Path) -> None:
    _purchases(tmp_path / "a", 80, "6")
    _purchases(tmp_path / "b", 105, "5")
    text = _found(tmp_path / "a")
    assert "billed 105, received 80" in text and "at 6, ordered at 5" in text
    assert _found(tmp_path / "b") == ""


def test_orders_split_under_a_round_limit(tmp_path: Path) -> None:
    head = "PO No,PO Date,Supplier,Value\n"
    normal = "".join(f"P{n},2026-06-{n:02d},Elm,{n * 137}\n" for n in range(1, 9))
    _write(tmp_path / "a", "purchase orders.csv", head + normal + "P20,2026-07-01,Oak,9650\nP21,2026-07-01,Oak,9420\nP22,2026-07-02,Oak,9180\n")
    _write(tmp_path / "b", "purchase orders.csv", head + normal + "P20,2026-07-01,Oak,9500\nP21,2026-07-01,Oak,9500\nP22,2026-07-02,Oak,9500\n")
    assert "just under 10,000" in _found(tmp_path / "a") and "Together 28,250" in _found(tmp_path / "a")
    assert "just under" not in _found(tmp_path / "b")  # A fixed price, such as a monthly hire.


def test_a_blank_approval_counts_only_where_one_was_needed(tmp_path: Path) -> None:
    _write(tmp_path / "a", "credit notes.csv", "CN No,Date,Customer,Total,Approved by\n" + "".join(f"C{n},2026-07-{n:02d},Shop {n},{n * 100},{'' if n == 3 else 'Ravi'}\n" for n in range(1, 8)))
    _write(tmp_path / "b", "attendance 2026-07.csv", "Code,Name,Overtime Hours,Overtime Approved By\n" + "".join(f"E{n},Person {n},{0 if n == 3 else 4},{'' if n == 3 else 'Ravi'}\n" for n in range(1, 8)))
    assert "is blank for C3 Shop 3 300" in _found(tmp_path / "a") and _found(tmp_path / "b") == ""


def test_money_out_and_back_but_not_a_returned_payment(tmp_path: Path) -> None:
    head = "Date,Narration,Withdrawal,Deposit,Balance\n2026-07-01,Opening rent Birch,100,,9900\n"
    for name, back in (("a", "NEFT CR Ketan Mehta"), ("b", "NEFT RETURN Ketan Mehta")):
        _write(tmp_path / name, "bank.csv", head + f"2026-07-02,NEFT DR Ketan Mehta,2500,,7400\n2026-07-05,{back},,2500,9900\n2026-07-06,Fuel,50,,9850\n2026-07-07,Card sales,,70,9920\n")
    assert "2,500 went out on 2026-07-02" in _found(tmp_path / "a") and "went out" not in _found(tmp_path / "b")


def _day_book(folder: Path, extra: str) -> None:
    lines = "".join(f"2026-07-{n:02d},Asha Sales Agency,Sales,S{n},{n * 100},,Bill INV/{1000 + n}\n2026-07-{n:02d},Sales - Shops,Sales,S{n},,{n * 100},Bill INV/{1000 + n}\n" for n in range(1, 13))
    _write(folder, "day book.csv", "Date,Particulars,Vch Type,Vch No,Debit,Credit,Narration\n" + lines + extra)


def test_a_deposit_in_sales_and_one_import_booked_twice(tmp_path: Path) -> None:
    _day_book(tmp_path / "a", "2026-07-20,Bank,Receipt,R1,5000,,Received from Nim Stores\n2026-07-20,Sales - Shops,Receipt,R1,,5000,Received from Nim Stores\n"
              "2026-07-21,Card company,Sales,S90,700,,Settlement ST-26071\n2026-07-21,Sales - Shops,Sales,S90,,700,Settlement ST-26071\n"
              "2026-07-28,Card company,Sales,S95,700,,Settlement ST-26071\n2026-07-28,Sales - Shops,Sales,S95,,700,Settlement ST-26071\n")
    _day_book(tmp_path / "b", "2026-07-20,Bank,Receipt,R1,5000,,Received from Asha Sales Agency\n2026-07-20,Asha Sales Agency,Receipt,R1,,5000,Received from Asha Sales Agency\n")
    text = _found(tmp_path / "a")
    assert "5,000 received straight into Sales - Shops" in text and "entries S90 and S95" in text
    assert _found(tmp_path / "b") == ""


def test_a_machine_in_repairs_stands_out_from_ordinary_repairs(tmp_path: Path) -> None:
    def repairs(last: int) -> str:
        return "".join(f"2026-07-{20 + n},Repairs and maintenance,Purchase,P{n},{amount},,Work {n}\n2026-07-{20 + n},Oak,Purchase,P{n},,{amount},Work {n}\n" for n, amount in enumerate((210, 180, 240, 260, last)))
    _day_book(tmp_path / "a", repairs(6900))
    _day_book(tmp_path / "b", repairs(690))
    assert "6,900 in Repairs and maintenance is far above" in _found(tmp_path / "a") and "far above" not in _found(tmp_path / "b")


def test_a_count_below_the_books(tmp_path: Path) -> None:
    _write(tmp_path, "stock count.csv", "Item,Counted Qty\nTape,80\nNails,500\n")
    _write(tmp_path, "stock summary.csv", "Month,Item,Closing,Rate\n2026-06,Tape,140,5\n2026-07,Tape,100,5\n2026-07,Nails,500,1\n2026-07,Glue,30,2\n2026-07,Wire,9,2\n2026-07,Rope,9,2\n")
    text = _found(tmp_path)
    assert "Tape 20 short of 100, worth 100" in text and "Nails" not in text


def test_a_sale_cancelled_after_the_month_end(tmp_path: Path) -> None:
    _write(tmp_path, "sales register.csv", "Invoice No,Date,Customer,Total\nS1,2026-06-10,A,50\nS2,2026-06-29,B,900\nS3,2026-07-04,C,70\n")
    _write(tmp_path, "credit notes.csv", "CN No,Date,Customer,Against Invoice,Total\nC1,2026-07-06,B,S2,900\nC2,2026-07-09,A,S1,5\n")
    text = _found(tmp_path)
    assert "S2, a sale of 900 on 2026-06-29, was cancelled" in text and "S1," not in text


def test_a_usual_bill_that_has_not_arrived(tmp_path: Path) -> None:
    rows = "".join(f"2026-{m:02d}-03,PW-{m},City Power,Electricity {name} 2026,{200 + m}\n2026-{m:02d}-28,R-{m},Hill Estates,Rent {name2} 2026,500\n"
                   for m, name, name2 in ((3, "Feb", "Mar"), (4, "Mar", "Apr"), (5, "Apr", "May"), (6, "May", "Jun"), (7, "Jun", "Jul"), (8, "Jul", "Aug")))
    _write(tmp_path, "purchase register.csv", "Date,Bill No,Supplier,Description,Amount\n" + rows)
    text = _found(tmp_path)
    assert "the last bill of City Power covers 2026-07" in text and "Hill Estates" not in text


def test_tests_that_could_not_run_are_named(tmp_path: Path) -> None:
    _write(tmp_path, "notes.csv", "Topic,Note\nA,B\n")
    result = discover.profile_folder(tmp_path)["suspicious_payment_checks"]
    assert result["found"] == [] and result["tested"] == [] and len(result["not_tested_needs"]) >= 15


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "private"
    root.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(root))
    return root


def _records(tmp_path: Path) -> Path:
    folder = tmp_path / "records"
    _write(folder, "salary register 2026-07.csv", "Code,Name,Net Pay\nE1,Asha Rao,900\n")
    _write(folder, "bank statement.csv", "Date,Narration,Withdrawal,Deposit,Balance\n2026-07-01,Rent,100,,900\n2026-07-02,Fuel,50,,850\n2026-07-03,Sale,,70,920\n")
    return folder.resolve()


def _case(root: Path, folder: Path) -> Path:
    return case_manager.company_case(root, "Example Traders", "2026-07", question="How are we doing?", records=folder)


def _due(folder: Path, root: Path, **more: Any) -> dict[str, dict[str, Any]]:
    return {item["department"]: item for item in department_reviews.due(folder, root, "Example Traders", **more)["due"]}


def test_a_department_is_due_until_reviewed_and_again_when_records_change(tmp_path: Path, workspace: Path) -> None:
    folder = _records(tmp_path)
    assert {"payroll", "treasury"} <= _due(folder, workspace).keys()
    case = _case(workspace, folder)
    saved = department_reviews.save(case, {"payroll": "Net pay of 900 agrees with the bank."}, folder)
    assert saved == {"reviewed": ["payroll"]}
    waiting = _due(folder, workspace)
    assert "payroll" not in waiting and waiting["treasury"]["why"] == "never reviewed"
    later = _due(folder, workspace, today=date.today() + timedelta(days=40))["payroll"]
    assert "days ago" in later["why"] and later["last_time"]["found"].startswith("Net pay of 900")
    _write(folder, "salary register 2026-08.csv", "Code,Name,Net Pay\nE1,Asha Rao,950\n")
    assert "salary register 2026-08.csv" in _due(folder, workspace)["payroll"]["why"]


def test_only_the_files_used_count_and_disappearing_records_reopen_review(tmp_path: Path, workspace: Path) -> None:
    folder = _records(tmp_path)
    case = _case(workspace, folder)
    july = folder / "salary register 2026-07.csv"
    _write(folder, "salary register 2026-08.csv", "Code,Name,Net Pay\nE1,Asha Rao,950\n")
    saved = department_reviews.save(case, {"payroll": "July pay agrees.", "cfo": "Compared bank balances."}, folder, [july])
    assert saved["reviewed"] == ["payroll"]
    assert "2026-08" in _due(folder, workspace)["payroll"]["why"]
    department_reviews.save(case, {"payroll": "Compared pay for both months."}, folder)
    assert "payroll" not in _due(folder, workspace)
    july.rename(tmp_path / july.name)
    assert july.name in _due(folder, workspace)["payroll"]["why"]


def test_scoped_activity_and_unrelated_entries_cannot_clear_a_folder(tmp_path: Path, workspace: Path) -> None:
    folder = _records(tmp_path)
    case = _case(workspace, folder)
    case_manager.append_journal_entry(case, {"tool": "finance_department.py", "action": "analysis",
                                            "roles_run": ["payroll"], "summary": "Checked one pay period."})
    case_manager.append_journal_entry(case, {"action": "note", "summary": "Try finance_department.py", "workstreams": ["tax"]})
    assert list(department_reviews.state(workspace, "Example Traders")["reviewed"]) == ["payroll"]
    assert _due(folder, workspace)["payroll"]["why"] == "never reviewed"
    department_reviews.save(case, {"payroll": "July pay agrees."}, folder)
    assert department_reviews.last_reviews(workspace) == {}
    assert department_reviews.last_reviews(workspace, "Example Traders", today=date.today() - timedelta(days=1)) == {}
    assert "payroll" in _due(_records(tmp_path / "other"), workspace)


def test_another_company_does_not_count(tmp_path: Path, workspace: Path) -> None:
    folder = _records(tmp_path)
    other = case_manager.company_case(workspace, "Hill Bakery", "2026-07", question="Payroll?", records=folder)
    department_reviews.save(other, {"payroll": "Checked against the bank."}, folder)
    assert "payroll" in _due(folder, workspace)


def test_a_review_without_its_records_is_not_saved(tmp_path: Path, workspace: Path) -> None:
    folder = _records(tmp_path)
    case = _case(workspace, folder)
    result = department_reviews.save(case, {"payroll": "All fine as far as seen.", "planning": "All fine as far as seen."}, folder, used=[folder / "bank statement.csv"])
    assert result["reviewed"] == [] and "no figure in this answer" in result["not_saved"][0] and "no record" in result["not_saved"][1]


@pytest.mark.parametrize("given", [{}, [], {"wages": "all of it agreed"}, {"payroll": "ok"}])
def test_department_names_and_findings_are_checked(given: Any) -> None:
    with pytest.raises(ValueError):
        department_reviews.check_names(given)


def test_every_department_has_a_guide_section() -> None:
    guide = (ROOT / department_reviews.GUIDE).read_text(encoding="utf-8")
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    routes = (ROOT / "references" / "checked-work.md").read_text(encoding="utf-8")
    assert "references/team-review.md" in skill and "references/checked-work.md" in skill
    for role, card in department_reviews.ROLES.items():
        if role != "cfo":
            assert card.record_hint and card.example_record
        assert f"\n## {role}\n" in guide and f"department-reviews.md#{role})" in routes
    front = skill.split("---")[1]
    assert len(front.split("description: ")[1]) < 1024
    for word in ("fraud", "suspicious", "fake supplier", "changed bank details"):
        assert word in front


def test_the_command_prints_what_is_due(tmp_path: Path, workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert department_reviews.main(["due", "--input", str(_records(tmp_path)), "--business", "Example Traders"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["due"] and "without asking" in shown["next"] and os.environ["FINDET_WORKSPACE"]


def test_recurring_work_accepts_company_history_kept_in_the_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import finance_operations
    from test_finance_close import _case as close_case, _scope

    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = close_case(tmp_path, "2026-04")
    manifest = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    for store, works in ((tmp_path, True), (inbox, False)):
        monkeypatch.setattr(finance_operations, "_case_manifest", lambda _case, store=store: ({**manifest, "store_dir": str(store)}, _scope("2026-04")))
        if works:
            assert finance_operations._get_policy(tmp_path, case, inbox, ["controls"], [], 60)["inbox"] == "company-inbox"
        else:
            with pytest.raises(ValueError, match="separate folders"):
                finance_operations._get_policy(tmp_path, case, inbox, ["controls"], [], 60)


def test_a_checked_answer_saves_the_department_review(tmp_path: Path, workspace: Path) -> None:
    import quick_answer

    records = tmp_path / "records-of-july"
    _write(records, "payroll_register.csv", "Emp_Code,Gross_Pay\nE07,30000\nE08,20000\n")
    request: dict[str, Any] = {
        "question": "What did July payroll cost?", "business": "Asha Traders", "period": "2026-07", "currency": "INR", "currency_from": "",
        "records": str(records), "figures": [{"label": "Gross pay", "from": "payroll_register.csv", "sum": "Gross_Pay"}],
        "answer": "July gross pay was {Gross pay}. I have not seen the bank payment."}
    _write(records, "company.csv", "Item,Value\nCurrency,INR\n")
    request["currency_from"] = "company.csv"
    unknown = quick_answer.run({**request, "departments": {"wages": "two staff agreed with the register"}})
    assert not unknown["passed"] and "wages is not a department" in str(unknown["fix_all_of_these"])
    refused = quick_answer.run({**request, "answer": "July gross pay was INR 99,999.", "departments": {"payroll": "two staff agreed with the register"}})
    assert not refused["passed"] and "payroll" not in department_reviews.last_reviews(workspace, "Asha Traders")
    result = quick_answer.run({**request, "departments": {"payroll": "two staff agreed with the register", "tax": "nothing was compared here"}})
    assert result["passed"], result
    assert result["departments"]["reviewed"] == ["payroll"] and "tax" in result["departments"]["not_saved"][0]
    assert list(department_reviews.last_reviews(workspace, "Asha Traders")) == ["payroll"]


def test_a_narrow_review_links_the_selected_checked_record(tmp_path: Path, workspace: Path) -> None:
    import quick_answer

    folder = tmp_path / "records"
    _write(folder, "bank.csv", "Ref,Amount\nX,950\n")
    _write(folder, "confirmation.txt", "Receipt confirmed INR 850")
    _write(folder, "other.csv", "Amount\n999\n")
    _write(folder, "company.csv", "Item,Value\nCurrency,INR\n")
    request = {
        "question": "Which receipts are confirmed?", "business": "Bay Services", "period": "2026-07",
        "currency": "INR", "currency_from": "company.csv", "records": str(folder),
        "figures": [{"label": "Bank total", "from": "bank.csv", "sum": "Amount"},
                    {"label": "Other", "from": "other.csv", "sum": "Amount"},
                    {"label": "Receipt", "from": "confirmation.txt", "quote": "Receipt confirmed INR 850", "value": "850"},
                    {"label": "Difference", "calc": "{Bank total} - {Receipt}"}],
        "answer": "July bank total was {Bank total}. The difference from the confirmed receipt was {Difference}."}
    finding = "Recipient independently confirmed the receipt."
    mixed = quick_answer.run({**request, "departments": {"treasury": finding}})
    assert mixed["passed"], mixed
    assert not mixed["departments"]["reviewed"]
    assert "files" in mixed["departments"]["not_saved"][0]
    assert not department_reviews.last_reviews(workspace, "Bay Services")

    result = quick_answer.run({**request, "departments": {
        "treasury": {"finding": finding, "files": ["confirmation.txt"]},
        "controls": {"finding": finding, "files": ["company.csv"]},
        "strategy": {"finding": finding, "files": ["other.csv"]},
        "payroll": {"finding": finding, "files": ["bank.csv", "../other.csv"]}}})
    assert result["passed"], result
    assert result["departments"]["reviewed"] == ["treasury"]
    assert len(result["departments"]["not_saved"]) == 3
    latest = department_reviews.last_reviews(workspace, "Bay Services")["treasury"]
    assert latest["found"] == finding
    assert set(latest["records"]) == {"confirmation.txt"}
    due = department_reviews.due(folder, workspace, "Bay Services")["due"]
    assert any(row["department"] == "treasury" and "bank.csv" in row["why"] for row in due)
    _write(folder, "confirmation.txt", "Receipt withdrawn")
    due = department_reviews.due(folder, workspace, "Bay Services")["due"]
    assert any(row["department"] == "treasury" and "confirmation.txt" in row["why"] for row in due)
