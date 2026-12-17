"""Department acceptance checks with hand-calculated answers."""

from __future__ import annotations
import json
import sys
import unittest
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


from test_finance_close import _case, _run, _scope, _write

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from case_manager import CaseError, _validate_finding_payload
from checks.gst_reconcile import check_gst_itc_reconciliation
from checks.payroll import check_payroll_reconciliation
from checks.treasury_inventory import check_treasury_and_inventory
from eval.owner_records import prepare
from eval.replay_india import public_statements
from finance_close import render_management_pack
from finance_department import _owner_review, _role_questions
from finmath import FinDataError, load_records
from incidents import active_finding


def test_failed_case_review_withholds_unreviewed_figures_and_recommendations() -> None:
    pack = {"scope": _scope("2026-04"), "status": "open", "report": {"status": "failed"},
            "decision_followthrough": {"items": []}, "cfo_brief": {"actions": [{"title": "Renew"}]},
            "modules": {"cash": {"status": "checked", "answer": "Cash INR 400000"}},
            "impact": {"totals_by_currency": {"INR": {"actual_realized": "85000"}}}}
    text = render_management_pack(pack, "Chase the customer")
    assert "review failed" in text and "close.json" in text
    assert all(item not in text for item in ("400000", "85000", "Renew", "Chase the customer"))


def test_owner_bank_mapping_round_trips_across_native_formats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    source = prepare(tmp_path) / "117.csv"
    raw = source.read_bytes()
    for suffix in ("json", "jsonl", "ndjson", "csv"):
        path = tmp_path / f"bank.{suffix}"
        mapped = _run("map_table.py", "map", "--input", source, "--out", path,
                      "--columns-json", json.dumps({"reference": "Ref", "date": "Date", "balance": "Running Balance"}),
                      "--debit-col", "Money Out", "--credit-col", "Money In", "--default-currency", "INR")
        assert mapped["output_format"] == suffix
        rows = load_records(path)
        assert [(row["reference"], row["balance"], row["_source_file"], row["_source_row"]) for row in rows] == [
            ("B71", "500000", "117.csv", 2), ("B72", "480000", "117.csv", 3)]
        assert source.read_bytes() == raw


def test_owner_planner_and_review_use_the_actual_commitment_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    originals = prepare(tmp_path)
    case = _case(tmp_path, "2026-12")
    for source in ("planner.csv", "117.csv", "office.txt"):
        _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", originals / source,
             "--source-owner", "Office", "--period", "2026-12", "--independence", "unverified")
    _run("map_table.py", "map", "--input", originals / "planner.csv", "--case-dir", case,
         "--out", "working/bills.csv", "--columns-json", json.dumps({"due_date": "Due", "amount": "Approved outflow",
                                                                     "reference": "Ref"}),
         "--static-json", json.dumps({"known_on": "2026-12-15", "ledger_side": "AP", "currency": "INR"}))
    bank = load_records(originals / "117.csv")
    forecast = _run("verify_checks.py", "cfo-cashflow", "--case-dir", case, "--out", "working/cash.json",
                    "--cash-balance", bank[-1]["Running Balance"], "--cash-balance-date", "2026-12-15",
                    "--as-of-date", "2026-12-15", "--default-currency", "INR",
                    "--open-invoices", case / "working" / "bills.csv")
    assert forecast["input_summary"]["open_invoices_total"] == 2
    alert, = [f for f in forecast["findings"] if f["kind"] == "projected_cash_crunch"]
    assert alert["excess_amount"] == "120000.00" and len(alert["citations"]) == 2
    _run("case_manager.py", "report", "--case-dir", case)
    review = ("--case-dir", case, "--markdown-only", "--allow-open-tasks")
    assert "--summary-file" in _run("review_report.py", *review)["owner_answer"]
    answer = case / "working" / "answer.md"
    answer.write_text("Without further receipts, the projected shortfall is INR 120000.00.", encoding="utf-8")
    output = _run("review_report.py", *review, "--summary-file", answer)
    assert output["passed"] and output["checked"]["summary_amounts"] == 1, output
    answer.write_text("The projected shortfall is INR 120001.00.", encoding="utf-8")
    assert not _run("review_report.py", *review, "--summary-file", answer, expected=1)["passed"]


def test_owner_follow_up_is_readable_and_preserves_the_request() -> None:
    finding = _validate_finding_payload({
        "id": "Q1", "title": "Check acceptance", "status": "insufficient_evidence", "confidence": "low",
        "summary": "Confirm the payment date.", "alternative_explanations": ["A later approval could be pending."],
        "missing_evidence": [{"item": "Signed acceptance", "owner": "site lead", "why": "Confirm timing", "ref": "A17"},
                             "Check the next bank posting."],
    })
    assert finding["missing_evidence"] == ["Signed acceptance · Ask site lead · Confirm timing · ref = A17",
                                           "Check the next bank posting."]
    assert _validate_finding_payload(finding)["missing_evidence"] == finding["missing_evidence"]


def test_owner_case_validates_month_and_shows_forecasts_as_conditional(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pytest

    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = tmp_path / "owner"
    init: list[str | Path] = ["init", "--department-month", "--case-dir", case, "--case-id", "owner", "--title", "Owner question",
            "--business", "Maker", "--concern", "Cash", "--objective", "What comes first?", "--authorized-root", tmp_path]
    month = ["--period", "2026-12", "--scope-json", json.dumps(_scope("2026-12"))]
    settings: list[str | Path] = ["--store-dir", tmp_path / "store", "--company-id", "IN-MAKER"]
    assert "store-dir" in _run("case_manager.py", *init, *month, expected=2)["error"]
    assert "month" in _run("case_manager.py", *init, *settings, "--period", "2026-12-15",
                          "--scope-json", json.dumps(_scope("2026-12-15")), expected=2)["error"]
    assert not case.exists()
    _run("case_manager.py", *init, *month, *settings)
    _run("case_manager.py", "upsert-finding", "--case-dir", case, "--id", "F1", "--status", "unexplained_anomaly",
         "--basis", "forecast", "--confidence", "medium", "--title", "Cash timing", "--impact", "120000",
         "--currency", "INR", "--summary", "Cash falls short if the buyer pays after wages are due.",
         "--citations-json", json.dumps([{"file": "planner.csv", "row": 2}]),
         "--alternatives-json", json.dumps(["An early receipt would cover this."]))
    finding, = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    assert finding["basis"] == "forecast"
    with pytest.raises(CaseError, match="conditional risk"):
        _validate_finding_payload({**finding, "status": "verified_discrepancy"})
    _run("case_manager.py", "report", "--case-dir", case)
    report = next((case / "reports").glob("*.md")).read_text(encoding="utf-8")
    assert "Forecast." in report and "Verified discrepancy" not in report


class PublicCompanyChecks(unittest.TestCase):
    def test_published_financial_tables(self) -> None:
        results = public_statements()
        self.assertEqual(results["sawaca"]["difference_amount"], "-36000000.00")
        self.assertEqual(results["infosys"]["receivables_days_estimate"], "68.69")
        self.assertEqual(results["infosys"]["cycle"], "unknown")


def test_supplier_registration_conflict_is_one_question_not_two_missing_invoices() -> None:
    base = {"invoice_no": "B-22", "invoice_date": "2026-06-05", "vendor_name": "Example Supplies",
            "taxable_value": "100", "igst": "18", "currency": "INR"}
    book = {**base, "vendor_gstin": "24KVECB9325F4ZB"}
    portal = {**base, "supplier_gstin": "36JDVCC3793Y1ZM"}
    same = check_gst_itc_reconciliation([book], [{**portal, "supplier_gstin": book["vendor_gstin"]}])
    assert same["input_summary"]["exact_matches"] == 1
    result = check_gst_itc_reconciliation([book], [portal])
    issue, = result["findings"]
    assert issue["kind"] == "gst_supplier_registration_difference" and len(issue["citations"]) == 2
    assert result["input_summary"]["exact_matches"] == 0 and issue.get("excess_amount") is None
    assert not result["input_summary"]["in_books_missing_in_gstr2b_count"]
    assert not result["input_summary"]["in_gstr2b_missing_in_books_count"]
    conflict = check_gst_itc_reconciliation([{**book, "supplier_gstin": portal["supplier_gstin"]}], [portal])
    assert conflict["coverage_limitations"] and not conflict["input_summary"]["exact_matches"]
    for change in ({"vendor_name": "Different"}, {"invoice_date": "2026-06-06"}, {"igst": "19"}, {"invoice_date": ""}):
        separate = check_gst_itc_reconciliation([book], [{**portal, **change}])
        assert {f["kind"] for f in separate["findings"]} == {"in_books_missing_in_gstr2b", "in_gstr2b_missing_in_books"}
    ambiguous = check_gst_itc_reconciliation([book], [portal, {**portal, "supplier_gstin": "29AABCS1234E1ZP"}])
    assert ambiguous["input_summary"]["supplier_registration_questions"] == 0
    assert ambiguous["input_summary"]["in_gstr2b_missing_in_books_count"] == 2


def test_payroll_arithmetic_separate_from_disbursement() -> None:
    row = {"emp_id": "E1", "gross_earnings": "10000.25", "total_deductions": "200.25", "net_pay": "9800", "currency": "INR"}
    clean = check_payroll_reconciliation([row])
    assert clean["input_summary"]["net_pay_total"] == "9800.00"
    assert clean["input_summary"]["gross_to_net_checked"] == 1 and not clean["findings"]
    assert any(g["kind"] == "bank_payments_missing" for g in clean["coverage_limitations"])
    wrong = check_payroll_reconciliation([{**row, "net_pay": "9800.01"}])
    gap, = wrong["findings"]
    assert gap["kind"] == "payroll_gross_to_net_difference" and gap["excess_amount"] == "0.01"
    missing = check_payroll_reconciliation([{**row, "net_pay": ""}])
    assert missing["input_summary"]["net_pay_total"] is None
    assert missing["input_summary"]["gross_to_net_checked"] == 0
    ambiguous = check_payroll_reconciliation([{**row, "net_pay": "", "amount": "10000"}])
    assert ambiguous["input_summary"]["net_pay_total"] is None and not ambiguous["findings"]


def test_stock_valuation_distinguishes_zero_missing_and_conflicting_currency() -> None:
    import pytest

    rows = [{"sku": "A", "nrv": "100"}, {"sku": "B", "carrying_cost": "-1", "nrv": "100"},
            {"sku": "C", "carrying_cost": "40", "nrv": "-2", "last_movement_date": "2024-03-01"},
            {"sku": "D", "carrying_cost": "40", "nrv": "0"}]
    result = check_treasury_and_inventory(inventory_items=rows, as_of_date="2026-05-31")
    assert result["input_summary"]["inventory_values_compared"] == 1
    assert {g["kind"]: g["count"] for g in result["coverage_limitations"]} == {
        "inventory_cost_unconfirmed": 2, "inventory_nrv_missing": 1}
    assert [(f["sku"], f["status"]) for f in result["findings"]] == [
        ("C", "unexplained_anomaly"), ("D", "verified_discrepancy")]
    with pytest.raises(FinDataError, match="currency"):
        check_treasury_and_inventory(inventory_items=[{"carrying_cost": "USD 100", "nrv": "10", "currency": "INR"}])


def test_role_tracks_reopened_and_cleared_checks_without_claiming_settlement() -> None:
    task = "finance-close-payroll"
    result: dict[str, Any] = {"cfo_brief": {}, "workstreams": {"payroll": {"status": "checked"}}}
    guidance = _role_questions()["payroll"]
    cleared = _owner_review(["payroll"], result, {task: {"status": "blocked"}}, guidance, include_brief=False)
    assert "Verify the outcome" in cleared["checked"][0]["change"] and not cleared["needs_attention"]
    result["workstreams"]["payroll"].update(status="needs_review", missing=["bank_payments"])
    reopened = _owner_review(["payroll"], result, {task: {"status": "done"}}, guidance, include_brief=False)
    assert "again" in reopened["needs_attention"][0]["change"] and not reopened["checked"]


def test_payroll_team_can_start_from_register_and_resume_with_bank(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-06"
    case = _case(tmp_path, period)
    employee = {**_scope(period), "employee_id": "E1"}
    inputs = {"payroll_register": _write(tmp_path / "salary.json", [
        {**employee, "gross_earnings": "10000.25", "total_deductions": "200.25", "net_pay": "9800"}])}

    def run() -> dict[str, Any]:
        plan = _write(tmp_path / "plan.json", {"modules": {"payroll": {"inputs": inputs}}})
        return _run("finance_department.py", "run", "--case-dir", case, "--plan", plan, "--role", "payroll")

    first = run()
    item = first["workstreams"]["payroll"]
    assert item["status"] == "needs_review" and "Register net pay INR 9800.00" in item["answer"]
    assert "payment unverified" in first["attention"][0]["answer"]
    inputs["bank_payments"] = _write(tmp_path / "paid.json", [{**employee, "amount": "9700"}])
    original = inputs["payroll_register"]
    inputs["payroll_register"] = _write(tmp_path / "another.json", [{**employee, "net_pay": "9700"}])
    incomplete = run()["roles"]["payroll"]["owner_review"]
    assert incomplete["needs_attention"] and not incomplete["checked"]

    def saved(kind: str) -> dict[str, Any]:
        records = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
        record, = [row for row in records if row["check_kind"] == kind]
        response = record
        assert isinstance(response, dict)
        return response

    assert active_finding(saved("bank_payments_missing"))
    inputs["payroll_register"] = original
    resumed = run()
    assert resumed["report"]["status"] == "reviewed"
    later = resumed["workstreams"]["payroll"]
    assert later["findings"] == 1 and "payment unverified" not in later["answer"]
    assert "largest bank-to-register difference INR 100.00" in later["answer"]
    assert "split transfers" in later["next_check"]
    lead, = resumed["roles"]["payroll"]["owner_review"]["needs_attention"]
    assert lead["check"] == later["next_check"]
    assert not any(gap["kind"] == "bank_payments_missing" for gap in later["coverage"])
    assert not active_finding(saved("bank_payments_missing"))
    assert active_finding(saved("payroll_bank_net_pay_mismatch"))
    inputs["bank_payments"] = _write(tmp_path / "copy.json", json.loads(Path(original).read_text(encoding="utf-8")))
    assert run()["workstreams"]["payroll"]["status"] == "error"
    history = json.loads((case / "findings.json").read_text(encoding="utf-8"))
    request, = [row for row in history["findings"] if row["check_kind"] == "bank_payments_missing"]
    request["payroll_evidence"]["sha256"] = "altered"
    _write(case / "findings.json", history)
    rejected = _run("review_report.py", "--case-dir", case, "--report", resumed["report"]["file"],
                    "--markdown-only", "--allow-open-tasks", expected=1)
    assert "payroll_request_proof_mismatch" in json.dumps(rejected)
