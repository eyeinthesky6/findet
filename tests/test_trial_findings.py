"""Faults seen when an agent reviewed a whole company: wrong refusals, a slow answer and a budget total that hides costs."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import answer_figures  # noqa: E402
import answer_rows  # noqa: E402
import quick_answer  # noqa: E402
import record_leads  # noqa: E402
import suspicious_leads  # noqa: E402

BILLS = "Date,Bill_No,Supplier,Amount\n2026-05-04,C-1,Cool Air,₹40000\n2026-06-09,M-7,Mill Stores,₹9000\n2026-07-11,M-8,Mill Stores,₹8000\n"


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "work").mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "work"))
    records = tmp_path / "records"
    records.mkdir()
    (records / "bills.csv").write_text(BILLS, encoding="utf-8")
    (records / "may.csv").write_text("Date,Wages\n2026-05-31,₹500\n2026-05-30,₹700\n", encoding="utf-8")
    return records


def _ask(records: Path, answer: str, *figures: dict[str, Any], **more: Any) -> dict[str, Any]:
    return quick_answer.run({"question": "What stands out in these records?", "business": "Asha Mills", "period": "2026-05 to 2026-07",
                             "currency": "INR", "records": str(records), "figures": list(figures), "answer": answer, **more})


COOLER = {"label": "Cooler bill", "from": "bills.csv", "where": {"Bill_No": "C-1"}, "column": "Amount"}


def test_one_bill_needs_no_month_but_is_pointed_out(folder: Path) -> None:
    result = _ask(folder, "The cooler bill of {Cooler bill} needs an approval.", COOLER)
    assert result["passed"], result
    assert any("Cooler bill (May 2026)" in note for note in result["check"])


@pytest.mark.parametrize("answer", ["Wages cost {Wages}.", "Wages for May to July cost {Wages}."])
def test_a_total_of_one_month_is_still_refused_for_the_whole_period(folder: Path, answer: str) -> None:
    result = _ask(folder, answer, {"label": "Wages", "from": "may.csv", "sum": "Wages"})
    assert not result["passed"] and "May 2026, but not" in str(result["fix_all_of_these"])


@pytest.mark.parametrize("answer", ["The cooler bill for the whole quarter was {Cooler bill}, as in Q2.", "The cooler bill for May to July was {Cooler bill}.",
                                    "The cooler bill in July was {Cooler bill}."])
def test_one_bill_with_a_wrong_or_wider_period_is_refused(folder: Path, answer: str) -> None:
    assert not _ask(folder, answer, COOLER)["passed"]


def test_one_selected_invoice_can_be_summed_but_a_month_filter_is_not_a_document(folder: Path) -> None:
    bill = {"label": "Cooler bill", "from": "bills.csv", "where": {"Bill_No": "C-1", "Date": "2026-05"}, "sum": "Amount"}
    assert _ask(folder, "The cooler bill was {Cooler bill}.", bill)["passed"]
    only_may = {**bill, "where": {"Date": "2026-05"}}
    assert not _ask(folder, "The cooler bill was {Cooler bill}.", only_may)["passed"]


def test_separate_months_named_one_by_one_are_accepted(folder: Path) -> None:
    mill = {"label": "Mill bills", "from": "bills.csv", "where": {"Supplier": "Mill Stores"}, "sum": "Amount"}
    result = _ask(folder, "Hold back {Mill bills} of mill bills from June and July.", mill)
    assert result["passed"], result


def test_a_country_name_works_and_an_unknown_one_is_refused_at_once(folder: Path) -> None:
    assert _ask(folder, "The cooler bill is {Cooler bill}.", COOLER, country="India")["passed"]
    early = _ask(folder, "", COOLER, country="Nowhere land")
    assert "two-letter code" in str(early["fix_all_of_these"])


def test_an_official_helpline_can_be_named_but_not_an_invented_one(folder: Path) -> None:
    text = "The cooler bill is {Cooler bill}. Report the transfer to the cyber helpline %s."
    assert _ask(folder, text % "1930", COOLER, country="IN")["passed"]
    assert not _ask(folder, text % "1931", COOLER, country="IN")["passed"]
    assert not _ask(folder, text % "1930", COOLER, country="GB")["passed"]
    assert not _ask(folder, "Report the cooler bill of {Cooler bill} and an additional loss of 1930.", COOLER, country="IN")["passed"]


def test_a_date_quoted_from_a_letter(tmp_path: Path) -> None:
    def read(quote: str, **more: str) -> str:
        return str(answer_figures._quoted_value({"kind": "date", **more}, quote, "licence.pdf", "INR", "", 2026)["value"])

    assert read("Valid up to: 30-11-2026") == "2026-11-30"
    assert read("Valid up to: 05-11-2026", value="2026-11-05") == "2026-11-05"
    with pytest.raises(ValueError, match="Add \"value\""):
        read("Valid up to: 05-11-2026")
    with pytest.raises(ValueError, match="Add \"value\""):
        read("Valid up to: 05-11-2026", value="2026-12-05")


def _budget(total: tuple[int, int]) -> tuple[tuple[str, ...], tuple[dict[str, Any], ...]]:
    lines = [("Sales", 900, 1000), ("Total sales", 900, 1000), ("Materials", 400, 450), ("Wages", 100, 110), ("Rent", 50, 50), ("Interest", 30, 40), ("Depreciation", 20, 20),
             ("Total costs", *total), ("Profit", 900 - total[0], 1000 - total[1])]
    return ("Line", "Apr", "May"), tuple({"Line": n, "Apr": str(a), "May": str(b), "_source_row": i} for i, (n, a, b) in enumerate(lines, 2))


def test_a_cost_total_that_leaves_lines_out() -> None:
    found = record_leads.short_totals(*_budget((550, 610)))
    assert len(found) == 1 and "leaves out Interest and Depreciation" in found[0] and "60 too low" in found[0]
    assert record_leads.short_totals(*_budget((600, 670))) == []
    # A gap that no lines explain in both months may be rounding or another basis, so nothing is said.
    assert record_leads.short_totals(*_budget((590, 640))) == []


def test_an_unapproved_bank_change_goes_to_the_people_who_pay() -> None:
    rows = [{"Supplier": s, "New bank account": n, "Approved by": who, "_source_row": i} for i, (s, n, who) in enumerate(
        [("A", "111122", "Ravi"), ("B", "333344", "Ravi"), ("C", "555566", "Ravi"), ("D", "777788", "")], 2)]
    table = suspicious_leads.Table("Bank change log.csv", "Bank change log", ("Supplier", "New bank account", "Approved by"), rows, {}, "")
    assert [lead.role for lead in suspicious_leads.no_approval([table]) or []] == ["payables"]


def test_a_loaded_table_is_scanned_once_and_a_chosen_list_every_time() -> None:
    headers = ("Name", "Amount")
    rows = tuple({"Name": f"n{i}", "Amount": str(Decimal(i) + Decimal("0.25")), "_source_row": i} for i in range(2, 502))
    with patch.object(answer_rows, "_text", wraps=answer_rows._text) as read:
        with answer_figures._one_look():
            first = answer_rows.amount_columns(headers, rows)
            calls = read.call_count
            first.append("changed by the caller")
            for _ in range(50):
                assert answer_rows.amount_columns(headers, rows) == ["Amount"]
            assert read.call_count == calls > 0
        assert answer_rows.table_scans.get() is None
        with answer_figures._one_look():
            assert answer_rows.amount_columns(headers, rows) == ["Amount"]
        assert read.call_count > calls
    chosen = [dict(r) for r in rows[:5]]
    assert answer_rows.amount_columns(headers, chosen) == ["Amount"]
    for row in chosen:
        row["Amount"] = "none"
    assert answer_rows.amount_columns(headers, chosen) == []
