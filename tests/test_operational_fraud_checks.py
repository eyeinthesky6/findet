from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _csv(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted({key for row in rows for key in row}) or ["id"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def _run(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-X", "utf8", str(_SCRIPTS / script), *map(str, args)], capture_output=True, encoding="utf-8")


def _check(*args: str | Path) -> dict[str, Any]:
    result = _run("verify_checks.py", *args)
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert isinstance(response, dict)
    return response


def test_one_bank_export_reaches_a_reviewed_cash_checkpoint(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
        result = _run(script, *args, "--case-dir", case)
        assert result.returncode == expected, result.stderr or result.stdout
        response = json.loads(result.stdout or result.stderr)
        assert isinstance(response, dict)
        return response

    run("case_manager.py", "init", "--case-id", "first-bank", "--title", "First bank review",
        "--concern", "Understand cash activity", "--period", "2026-04", "--business", "Example business",
        "--objective", "Review the supplied statement", "--authorized-root", tmp_path)
    source = _csv(tmp_path / "statement.csv", [
        {"Posted": "02/04/2026", "Bank ref": "B1", "Currency": "INR", "Received": "100.23", "Paid": ""},
        {"Posted": "03/04/2026", "Bank ref": "B2", "Currency": "INR", "Received": "", "Paid": "20.12"},
        {"Posted": "03/04/2026", "Bank ref": "B2", "Currency": "INR", "Received": "", "Paid": "20.120"},
        {"Posted": "04/04/2026", "Bank ref": "B3", "Currency": "USD", "Received": "8", "Paid": ""},
        {"Posted": "04/04/2026", "Bank ref": "B4", "Currency": "INR", "Received": "", "Paid": "5"},
        {"Posted": "04/04/2026", "Bank ref": "B4", "Currency": "INR", "Received": "", "Paid": "7"},
    ])
    run("case_manager.py", "add-evidence", "--file", source, "--source-owner", "Bank",
        "--period", "2026-04", "--independence", "independent_financial")
    mapped = case / "working" / "bank.csv"
    run("map_table.py", "map", "--input", source, "--out", mapped,
        "--columns-json", json.dumps({"date": "Posted", "movement_id": "Bank ref", "currency": "Currency"}),
        "--date-col", "date", "--date-format", "%d/%m/%Y", "--debit-col", "Paid", "--credit-col", "Received",
        "--debit-credit-sign", "credit_positive")
    row_totals = run("verify_checks.py", "bank-activity", "--input", mapped, "--positive-means", "inflow")
    assert row_totals["input_summary"]["rows_counted"] == 6
    assert row_totals["coverage_limitations"][0]["kind"] == "bank_uniqueness_not_checked"
    checked = run("verify_checks.py", "bank-activity", "--input", mapped, "--positive-means", "inflow",
                  "--movement-id-field", "movement_id", "--out", "working/bank-activity.json")
    assert checked["input_summary"] == {"statement_rows": 6, "rows_counted": 3, "rows_excluded": 2, "repeated_copies": 1}
    inr, usd = checked["statement_activity"]
    assert (inr["inflow"], inr["outflow"], inr["net_cash_movement"]) == ("100.23", "20.12", "80.11")
    assert usd["inflow"] == "8.00"
    assert checked["findings"] == []
    assert "original bank entry" in checked["next_evidence"]
    assert [ref["row"] for ref in checked["coverage_limitations"][0]["citations"]] == [6, 7]
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "Money in INR 100.23, money out INR 20.12" in report
    brief = case / "working" / "brief.md"
    brief.write_text("The supplied rows show INR 100.23 in and INR 20.12 out. Check the conflicting bank entry.", encoding="utf-8")
    assert run("review_report.py", "--strict-evidence", "--summary-file", brief)["passed"]
    receipt = case / "working" / "bank-activity.json"
    receipt.write_text(receipt.read_text(encoding="utf-8").replace("100.23", "900.23"), encoding="utf-8")
    assert "bank_activity_receipt_invalid" in {
        item["kind"] for item in run("review_report.py", "--markdown-only", expected=1)["errors"]
    }


def test_bank_close_carries_timing_and_rechecks_a_missing_cash_book_entry(tmp_path: Path) -> None:
    case = tmp_path / "case"
    entity = {"entity_id": "CO", "bank_account_id": "ACCOUNT-1", "currency": "INR"}

    def run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
        result = _run(script, *args, "--case-dir", case)
        assert result.returncode == expected, result.stderr or result.stdout
        response = json.loads(result.stdout or result.stderr)
        assert isinstance(response, dict)
        return response

    def posting(entry: str, ref: str, day: str, amount: str) -> dict[str, str]:
        return {**entity, "entry_id": entry, "bank_ref": ref, "date": day, "amount": amount}

    def voucher(entry: str, day: str, amount: str) -> dict[str, str]:
        return {**entity, "book_entry_id": entry, "voucher_id": f"V-{entry}", "date": day, "amount": amount}

    def add_source(path: Path, bank: bool = False) -> None:
        run("case_manager.py", "add-evidence", "--file", path, "--period", "2026-03 to 2026-04",
            "--source-owner", "Bank" if bank else "Accounting", "--independence",
            "independent_financial" if bank else "internal_accounting")

    def close(bank: Path, book: Path, start: str, end: str, bank_open: str, bank_close: str,
              book_open: str, book_close: str, *, vouchers: Path | None = None, out: str = "") -> dict[str, Any]:
        controls = _csv(case / "working" / "close-balances.csv", [{
            **entity, "period_from": start, "period_through": end, "bank_source_file": bank.name, "book_source_file": book.name,
            "bank_opening": bank_open, "bank_closing": bank_close, "book_opening": book_open, "book_closing": book_close,
            "bank_balance_row": "statement totals", "book_balance_row": "cash book totals",
        }])
        march_run = start == "2026-03-01"
        extra: list[str | Path] = [] if march_run else ["--previous-close", case / "working" / "march-close.json"]
        if vouchers:
            extra.extend(("--vouchers", vouchers))
        return run("verify_checks.py", "bank-close", "--bank-statement", bank, "--cash-book", book,
                   "--close-balances", controls, "--timing-items", timing,
                   "--out", out or ("working/march-close.json" if march_run else "working/april-close.json"), *extra)

    run("case_manager.py", "init", "--case-id", "cash-close", "--title", "Bank close", "--concern", "Close April",
        "--period", "2026-03 to 2026-04", "--business", "Example", "--objective", "Verify monthly close", "--authorized-root", tmp_path)
    cheque = posting("C3", "CHQ-3", "2026-03-30", "-100")
    timing = _csv(tmp_path / "approved-timing.csv", [{
        **cheque, "timing_kind": "outstanding_cheque", "support_ref": "cheque register CHQ-3", "review_date": "2026-04-10",
    }])
    bank_march = _csv(tmp_path / "bank-march.csv", [posting("B1", "R1", "2026-03-03", "500"), posting("B2", "S2", "2026-03-12", "-200")])
    book_march = _csv(tmp_path / "book-march.csv", [
        posting("C1", "R1", "2026-03-03", "500"), posting("C2", "S2", "2026-03-12", "-200"), cheque,
    ])
    partial = close(bank_march, book_march, "2026-03-01", "2026-03-31", "1000", "1300", "1000", "1200")
    assert partial["bank_close_review"]["state"] == "open"
    assert len(partial["matched_entries"]) == 2
    assert {item["kind"] for item in partial["coverage_limitations"]} == {"bank_close_source_unverified"}
    add_source(bank_march, bank=True)
    add_source(book_march)
    add_source(timing)
    march_vouchers = _csv(tmp_path / "march-vouchers.csv", [
        voucher("C1", "2026-03-03", "500"), voucher("C2", "2026-03-12", "-200"), voucher("C3", "2026-03-30", "-100"),
    ])
    add_source(march_vouchers)
    march = close(bank_march, book_march, "2026-03-01", "2026-03-31", "1000", "1300", "1000", "1200",
                  vouchers=march_vouchers)["bank_close_review"]
    assert (march["state"], march["closing_unexplained_amount"], march["outstanding_timing_items"]) == ("reconciled_with_timing", "0.00", 1)
    assert "CHQ-3 by 2026-04-10" in march["next_action"]["detail"]
    assert march["voucher_review"]["supported_postings"] == 3

    bank_april = _csv(tmp_path / "bank-april.csv", [
        posting("B3", "CHQ-3", "2026-04-02", "-100"), posting("B4", "R4", "2026-04-12", "250"), posting("B5", "FEE-5", "2026-04-30", "-17"),
    ])
    receipt = posting("C4", "R4", "2026-04-12", "250")
    book_april = _csv(tmp_path / "book-april.csv", [receipt])
    add_source(bank_april, bank=True)
    add_source(book_april)
    april = close(bank_april, book_april, "2026-04-01", "2026-04-30", "1300", "1433", "1200", "1450")
    review = april["bank_close_review"]
    assert (review["state"], review["closing_unexplained_amount"], review["cleared_brought_forward"]) == ("open", "17.00", 1)
    assert review["previous_close_verified"]
    assert [item["kind"] for item in april["coverage_limitations"]] == ["bank_close_unexplained_bank_entry"]
    assert review["next_action"]["owner"] == "Accounting"
    assert review["next_action"]["citations"][0]["row"] == 4
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "Remaining difference INR 17.00" in report
    assert "the cash book shows INR 17.00 more than the bank" in report
    assert "Accounting should act next. Find the cash-book voucher for bank entry FEE-5" in report
    brief = case / "working" / "brief.md"
    for unsupported in ("FEE-6 in bank-april.csv", "FEE-5 in book-april.csv", "FEE-5 in bank-april.csv with 50 charges"):
        brief.write_text(f"Accounting needs to verify bank entry {unsupported}.", encoding="utf-8")
        failed = run("review_report.py", "--strict-evidence", "--summary-file", brief, expected=1)
        assert "unsupported_quantity" in {item["kind"] for item in failed["errors"]}
    brief.write_text("Accounting needs to verify bank entry FEE-5 in bank-april.csv.", encoding="utf-8")
    assert run("review_report.py", "--strict-evidence", "--summary-file", brief)["passed"]

    fixed = _csv(tmp_path / "book-april-corrected.csv", [receipt, posting("C5", "FEE-5", "2026-04-30", "-17")])
    add_source(fixed)
    april_incomplete = _csv(tmp_path / "april-vouchers-missing.csv", [voucher("C4", "2026-04-12", "250")])
    add_source(april_incomplete)
    missing = close(bank_april, fixed, "2026-04-01", "2026-04-30", "1300", "1433", "1200", "1433", vouchers=april_incomplete)
    assert missing["bank_close_review"]["closing_unexplained_amount"] == "0.00"
    assert missing["bank_close_review"]["state"] == "open"
    assert [item["kind"] for item in missing["coverage_limitations"]] == ["bank_close_voucher_missing"]
    assert [item["row"] for item in missing["coverage_limitations"][0]["citations"]] == [3]
    april_vouchers = _csv(tmp_path / "april-vouchers.csv", [voucher("C4", "2026-04-12", "250"), voucher("C5", "2026-04-30", "-17")])
    add_source(april_vouchers)
    revised = close(bank_april, fixed, "2026-04-01", "2026-04-30", "1300", "1433", "1200", "1433",
                    vouchers=april_vouchers)["bank_close_review"]
    assert (revised["state"], revised["closing_unexplained_amount"], revised["matched_postings"]) == ("reconciled", "0.00", 3)
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "The bank and cash book reconcile." in report
    assert "Opening balances agree with the prior close. 1 carried item cleared." in report
    assert "Vouchers matched 3 of 3 cash-book postings." in report
    assert "Vouchers matched 2 of 2 cash-book postings." in report
    assert revised["voucher_review"]["brought_forward_supported"] == 1
    brief.write_text("The three bank entries match the supplied cash-book and timing evidence.", encoding="utf-8")
    assert run("review_report.py", "--strict-evidence", "--summary-file", brief)["passed"]

    march_file = case / "working" / "march-close.json"
    original_march = march_file.read_bytes()
    march_file.write_bytes(original_march + b"\n")
    assert "bank_close_previous_receipt_invalid" in {
        issue["kind"] for issue in run("review_report.py", "--markdown-only", expected=1)["errors"]
    }
    march_file.write_bytes(original_march)

    shifted = close(bank_april, fixed, "2026-04-01", "2026-04-30", "1400", "1533", "1300", "1533")
    assert shifted["bank_close_review"]["closing_unexplained_amount"] == "0.00"
    assert shifted["bank_close_review"]["state"] == "open"
    assert [item["kind"] for item in shifted["coverage_limitations"]] == ["bank_close_continuity_unverified"]

    close(bank_march, book_march, "2026-03-01", "2026-03-31", "1000", "1300", "1000", "1200",
          vouchers=march_vouchers, out="working/march-reissued.json")
    superseded = close(bank_april, fixed, "2026-04-01", "2026-04-30", "1300", "1433", "1200", "1433", vouchers=april_vouchers)
    assert superseded["bank_close_review"]["state"] == "open"
    assert "bank_close_continuity_unverified" in {item["kind"] for item in superseded["coverage_limitations"]}


def test_bank_close_keeps_published_balances_open_without_transaction_evidence(tmp_path: Path) -> None:
    bank = _csv(tmp_path / "bank.csv", [])
    book = _csv(tmp_path / "book.csv", [])
    controls = _csv(tmp_path / "balances.csv", [{
        "entity_id": "CO", "bank_account_id": "ACC", "currency": "INR", "period_from": "2026-04-01",
        "period_through": "2026-04-30", "bank_source_file": bank.name, "book_source_file": book.name,
        "bank_closing": "199", "book_closing": "150",
    }])
    result = _check("bank-close", "--bank-statement", bank, "--cash-book", book, "--close-balances", controls)
    review = result["bank_close_review"]
    assert (review["state"], review["closing_unexplained_amount"], review["opening_unexplained_amount"]) == ("open", "-49.00", None)
    assert [item["owner"] for item in result["coverage_limitations"]] == ["Treasury", "Accounting", "Treasury", "Accounting"]


def test_bank_balance_check_finds_row_error_even_when_period_ties(tmp_path: Path) -> None:
    from fractions import Fraction

    case = tmp_path / "case"

    def run(script: str, *args: str | Path) -> dict[str, Any]:
        result = _run(script, *args, "--case-dir", case)
        assert result.returncode == 0, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    run("case_manager.py", "init", "--case-id", "bank-balance", "--title", "Bank balance review",
        "--concern", "Does the statement add up?", "--period", "2026-04", "--business", "Example business",
        "--objective", "Verify the period and the rolling balance", "--authorized-root", tmp_path)
    raw = [
        {"Posted": "Opening balance", "Reference": "", "Amount": "", "Balance": "100.00", "Currency": "INR"},
        {"Posted": "2026-04-03", "Reference": "B3", "Amount": "-10.00", "Balance": "70.00", "Currency": "INR"},
        {"Posted": "2026-04-03", "Reference": "B2", "Amount": "100.00", "Balance": "79.00", "Currency": "INR"},
        {"Posted": "2026-04-02", "Reference": "B1", "Amount": "-120.00", "Balance": "-20.00", "Currency": "INR"},
        {"Posted": "Closing balance", "Reference": "", "Amount": "", "Balance": "70.00", "Currency": "INR"},
    ]
    source = _csv(tmp_path / "newest-first-bank.csv", raw)
    run("case_manager.py", "add-evidence", "--file", source, "--source-owner", "Bank",
        "--period", "2026-04", "--independence", "independent_financial")
    mapped = case / "working" / "bank.csv"
    run("map_table.py", "map", "--input", source, "--out", mapped,
        "--columns-json", json.dumps({"date": "Posted", "movement_id": "Reference", "currency": "Currency",
                                      "amount": "Amount", "running_balance": "Balance"}),
        "--date-col", "date", "--drop-row-regex", "(opening|closing) balance")
    options = ("--positive-means", "inflow", "--movement-id-field", "movement_id", "--opening-balance", "100",
               "--opening-row", "2", "--closing-balance", "70", "--closing-row", "6",
               "--running-balance-field", "running_balance")
    result = run("verify_checks.py", "bank-activity", "--input", mapped, *options, "--statement-order", "newest-first",
                 "--out", "working/bank-activity.json")
    balance = result["statement_balances"][0]
    assert (balance["period_status"], balance["running_status"]) == ("matched", "difference")
    assert result["statement_activity"][0]["first_source"]["row"] == 5
    assert result["statement_activity"][0]["last_source"]["row"] == 3
    expected = Fraction(100) + sum((Fraction(row["Amount"]) for row in raw[1:-1]), Fraction())
    assert Fraction(balance["expected_closing_amount"]) == expected == Fraction(70)
    assert balance["first_difference"]["source"]["row"] == 4
    assert balance["first_difference"]["previous_source"]["row"] == 5
    assert (balance["first_difference"]["expected_amount"], balance["first_difference"]["printed_amount"]) == ("80.00", "79.00")
    assert balance["lowest_printed_balance"] == "-20.00" and balance["printed_negative_balance_rows"] == 1
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "The supplied closing balance ties at INR 70.00" in report
    assert "Expected INR 80.00, printed INR 79.00" in report
    assert run("review_report.py", "--strict-evidence")["passed"]

    wrong_order = _check("bank-activity", "--input", mapped, *options, "--statement-order", "oldest-first")
    assert wrong_order["statement_balances"][0]["period_status"] == "matched"
    assert wrong_order["statement_balances"][0]["running_status"] == "unavailable"
    corrected = tmp_path / "corrected-mapped.csv"
    corrected.write_text(mapped.read_text(encoding="utf-8").replace("79.00", "80.00"), encoding="utf-8")
    clean = _check("bank-activity", "--input", corrected, *options, "--statement-order", "newest-first")
    assert clean["statement_balances"][0]["running_status"] == "matched"
    assert clean["statement_balances"][0]["running_rows_checked"] == 3
    gross = _check("bank-activity", "--input", corrected, *options, "--statement-order", "newest-first",
                   "--printed-debits", "129.00", "--printed-credits", "99.00", "--totals-row", "6")
    controls = gross["statement_balances"][0]
    assert controls["period_status"] == controls["running_status"] == "matched"
    assert [(item["side"], item["status"], item["difference_amount"]) for item in controls["printed_total_comparisons"]] == [
        ("debits", "difference", "1.00"), ("credits", "difference", "1.00"),
    ]
    assert controls["printed_totals_source"]["row"] == "6"
    assert "printed debit and credit totals" in gross["next_evidence"]
    missing = tmp_path / "missing-running.csv"
    missing.write_text(corrected.read_text(encoding="utf-8").replace("80.00", ""), encoding="utf-8")
    partial = _check("bank-activity", "--input", missing, *options, "--statement-order", "newest-first")
    assert partial["statement_balances"][0]["running_status"] == "partial"
    assert partial["statement_balances"][0]["running_rows_checked"] == 1


def test_supplier_credit_reassesses_one_case_through_refund_offset_and_reversal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fractions import Fraction

    monkeypatch.syspath_prepend(str(_SCRIPTS))
    import case_manager
    from state_store import FinDetStateStore

    case = tmp_path / "case"

    def run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
        process = _run(script, *args, "--case-dir", case)
        assert process.returncode == expected, process.stderr or process.stdout
        response = json.loads(process.stdout or process.stderr)
        assert isinstance(response, dict)
        return response

    def cm(*args: str | Path, expected: int = 0) -> dict[str, Any]:
        return run("case_manager.py", *args, expected=expected)

    def add(role: str, file: str, rows: list[dict[str, str]], independence: str, *options: str) -> str:
        return str(cm("add-evidence", "--file", _csv(tmp_path / file, rows), "--source-owner", role,
                      "--role", f"supplier_credit_{role}", "--independence", independence,
                      "--period", "2026-04-01..2026-05-31", *options)["evidence_id"])

    def row(day: str, amount: str, **fields: str) -> dict[str, str]:
        return {"entity_id": "CO", "supplier_id": "V1", "currency": "INR",
                "date": day, "amount": amount, **fields}

    def credit_args(day: str) -> tuple[str, ...]:
        return ("reassess-supplier-credit", "--entity-id", "CO", "--supplier-id", "V1",
                "--currency", "INR", "--credit-id", "CN-1", "--as-of", day)

    def assess(day: str = "2026-04-30") -> dict[str, Any]:
        response = cm(*credit_args(day))["assessment"]
        assert isinstance(response, dict)
        return response

    cm("init", "--case-id", "su-credit", "--title", "Trace a supplier credit",
       "--concern", "Determine settlement", "--period", "2026-04", "--business", "Example business",
       "--objective", "Verify the amount outstanding", "--authorized-root", tmp_path,
       "--store-dir", tmp_path / "company-state", "--company-id", "test-co")
    request = cm("record-input", "--kind", "request", "--text", "Check whether the supplier refund arrived.")
    cm("upsert-task", "--id", "T-1", "--title", "Trace credit CN-1", "--status", "in_progress",
       "--request-ref", request["id"])
    store = FinDetStateStore(tmp_path / "company-state")
    store.upsert_information_need(
        company_id="test-co", case_id="su-credit", need_id="T-1", question="Trace credit CN-1",
        why_it_matters="Needed to complete open investigation task.", smallest_input="Prior information request",
    )
    add("invoice", "invoices.csv", [
        row("2026-04-01", "1000", invoice_id="INV-1"), row("2026-04-15", "250", invoice_id="INV-2"),
    ], "internal_accounting")
    add("note", "credit-note.csv", [
        row("2026-04-02", "100.01", credit_id="CN-1", invoice_id="INV-1"),
    ], "independent_operational")
    def fail_task_write(*args: object, **kwargs: object) -> None:
        raise OSError("simulated task write failure")

    def information_requests() -> list[dict[str, Any]]:
        return [item for item in cm("inbox", "--mode", "advanced")["items"]
                if item["source_kind"] == "information_need"]

    with monkeypatch.context() as fault:
        fault.setattr(case_manager, "upsert_task_record", fail_task_write)
        assert case_manager.main([*credit_args("2026-04-30"), "--task-id", "T-1", "--case-dir", str(case)]) == 2
    assert cm("resume", "--json")["tasks_by_status"] == {"in_progress": 1}

    retry = cm(*credit_args("2026-04-30"))  # Uses the task ID from the already saved assessment.
    pending = retry["assessment"]
    assert not pending["outstanding"] and pending["state"] == "awaiting_evidence"
    assert "supplier statement" in pending["next_action"]
    assert any("bank refund and reversal coverage" in gap for gap in pending["missing_evidence"])
    task = cm("resume", "--json")["blocked_tasks"][0]
    assert (task["id"], task["title"], task["request_ref"], task["blocker"]) == (
        "T-1", "Trace credit CN-1", request["id"], retry["evidence_request"],
    )
    [inbox_item] = information_requests()
    assert inbox_item["source_id"] == "T-1"
    assert retry["evidence_request"] in inbox_item["recommended_action"]
    journal = case / "investigation-log.jsonl"
    checkpoint = journal.read_bytes()
    assert cm(*credit_args("2026-04-30")) == retry
    assert journal.read_bytes() == checkpoint

    coverage = ("--credit-scope", "CO", "V1", "INR")
    add("offset", "supplier-statement.csv", [
        row("2026-04-17", "60.01", event_id="O1", credit_id="CN-1", invoice_id="INV-2"),
    ], "independent_operational", *coverage)
    bank30 = row("2026-04-18", "30", event_id="B1", credit_id="CN-1", direction="credit")
    add("bank", "partial-bank.csv", [bank30], "independent_financial", *coverage,
        "--coverage-gaps", "Only one account was inspected.")
    pending = assess()
    assert (pending["invoice_offsets"], pending["bank_refunds"], pending["outstanding"]) == ("60.01", "30.00", "")

    add("bank", "bank.csv", [{**bank30, "amount": "30.00"}, row("2026-05-01", "10", event_id="B2", credit_id="CN-1", direction="credit")],
        "independent_financial", *coverage)
    open_review = assess()
    assert open_review["state"] == "open"
    assert Fraction(open_review["outstanding"]) == Fraction("100.01") - Fraction("60.01") - Fraction("30")
    journal = case / "investigation-log.jsonl"
    saved = journal.read_bytes()
    assert assess() == open_review and journal.read_bytes() == saved
    report = cm("report", "--xlsx")
    report_path = Path(report["report_path"])
    assert report_path.read_text(encoding="utf-8").count("**Supplier credit `CN-1`") == 1
    assert "Outstanding INR 10.00" in report_path.read_text(encoding="utf-8")
    summary = case / "working" / "brief.md"
    summary.write_text("Ask accounts payable to collect INR 10.00 on supplier credit CN-1.", encoding="utf-8")
    assert run("review_report.py", "--strict-evidence", "--summary-file", summary)["passed"]

    settled = assess("2026-05-02")
    assert (settled["state"], settled["bank_refunds"], settled["outstanding"]) == ("settled", "40.00", "0.00")
    assert cm("resume", "--json")["tasks_by_status"] == {"done": 1}
    assert information_requests() == []
    assert run("review_report.py", "--strict-evidence", expected=1)["passed"] is False
    cm("report", "--xlsx")
    assert run("review_report.py", "--strict-evidence")["passed"]

    bank_reversal = row("2026-05-05", "5", event_id="B3", credit_id="CN-1", direction="debit", reverses_event_id="B1")
    add("bank", "reversal.csv", [bank_reversal], "independent_financial")
    assert [item[4] for item in cm("resume", "--json")["supplier_credit_reviews"]] == ["needs_recheck"]
    stale_report = Path(cm("report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "Recheck needed as of 2026-05-02" in stale_report
    assert "Documented bank refunds INR 40.00" not in stale_report
    assert {error["kind"] for error in run("review_report.py", "--strict-evidence", expected=1)["errors"]} == {"unresolved_gap"}
    partial_reversal = assess("2026-05-06")
    assert (partial_reversal["state"], partial_reversal["bank_refunds"], partial_reversal["outstanding"]) == ("awaiting_evidence", "35.00", "")
    assert cm("resume", "--json")["blocked_tasks"][0]["id"] == "T-1"
    [reopened_request] = information_requests()
    assert reopened_request["source_id"] == inbox_item["source_id"]
    add("bank", "bank-with-reversal.csv", [
        bank30, row("2026-05-01", "10", event_id="B2", credit_id="CN-1", direction="credit"), bank_reversal,
    ], "independent_financial", *coverage)
    reopened = assess("2026-05-06")
    assert (reopened["state"], reopened["bank_refunds"], reopened["outstanding"]) == ("open", "35.00", "5.00")
    cm("report", "--xlsx")
    assert run("review_report.py", "--strict-evidence")["passed"]

    conflicted_source = add("bank", "conflicting-bank-allocation.csv", [
        row("2026-04-18", "30", event_id="B1", credit_id="CN-2", direction="credit"),
    ], "independent_financial")
    conflict = assess("2026-05-06")
    assert conflict["state"] == "awaiting_evidence" and not conflict["outstanding"]
    assert "conflicting settlement event IDs" in conflict["next_action"]
    add("bank", "corrected-bank-allocation.csv", [
        row("2026-04-18", "30", event_id="B9", credit_id="CN-2", direction="credit"),
    ], "independent_financial", "--supersedes-credit-evidence", conflicted_source,
        "--description", "The bank corrected the reused event reference.")
    assert assess("2026-05-06") == reopened
    cm("report", "--xlsx")
    assert run("review_report.py", "--strict-evidence")["passed"]


def test_bank_patterns_verifies_returns_price_changes_and_same_company_transfers(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
        result = _run(script, *args, "--case-dir", case)
        assert result.returncode == expected, result.stderr or result.stdout
        response = json.loads(result.stdout or result.stderr)
        assert isinstance(response, dict)
        return response

    run("case_manager.py", "init", "--case-id", "bank-patterns", "--title", "Bank pattern review",
        "--concern", "Find money still owed and unusual debits", "--period", "2026-01 to 2026-04", "--business", "Example business",
        "--objective", "Review returns, recurring debits and transfers", "--authorized-root", tmp_path)

    def row(movement: str, day: str, amount: str, **extra: str) -> dict[str, str]:
        return {"entity_id": "CO", "bank_account_id": "A", "currency": "INR", "movement_id": movement,
                "date": day, "amount": amount, **extra}

    first = _csv(tmp_path / "posted-a.csv", [
        *(row(f"M{month}", f"2026-0{month}-20", amount, recurring_key="software-plan")
          for month, amount in enumerate(("-100", "-100.00", "-100", "-125"), 1)),
        row("D1", "2026-03-01", "-100", return_kind="failed_transfer", return_due_date="2026-03-05"),
        row("C1", "2026-03-02", "30", reverses_movement_id="D1"),
        row("C2", "2026-03-04", "-5", reverses_movement_id="C1"),
        row("D2", "2026-04-01", "-40", return_kind="failed_transfer", return_due_date="2026-04-07"),
        row("C3", "2026-04-04", "40", return_ref="D2"),
        row("D3", "2026-04-28", "-25", return_kind="failed_transfer", return_due_date="2026-05-03"),
        row("D4", "2026-04-12", "-50"),
        row("C4", "2026-05-01", "50", return_ref="R4"),
        row("C5", "2026-04-29", "50", return_ref="R4", posting_status="pending"),
        row("TX-A", "2026-04-15", "-500", transfer_ref="X", counterparty_account_id="B"),
        row("EXT", "2026-04-16", "-200", transfer_ref="Y"),
    ])
    second = _csv(tmp_path / "posted-b.csv", [
        row("TX-B", "2026-04-16", "500", transfer_ref="X", bank_account_id="B", counterparty_account_id="A"),
        row("OTHER-CCY", "2026-04-16", "200", transfer_ref="Y", bank_account_id="B", currency="USD"),
    ])
    expected = _csv(tmp_path / "approved-refunds.csv", [
        {"entity_id": "CO", "bank_account_id": "A", "currency": "INR", "return_id": "R4",
         "original_movement_id": "D4", "return_kind": "refund", "return_amount": "50", "return_due_date": "2026-04-19"},
    ])
    coverage = _csv(tmp_path / "scope.csv", [
        {"entity_id": "CO", "bank_account_id": "A", "currency": "INR", "statement_file": first.name,
         "coverage_from": "2026-01-01", "coverage_through": "2026-05-03"},
    ])
    owners = _csv(tmp_path / "ownership.csv", [{"entity_id": "CO", "bank_account_id": account} for account in ("A", "B")])
    for file, owner, independence in ((first, "Bank A", "independent_financial"), (second, "Bank B", "independent_financial"),
                                      (expected, "Supplier", "independent_operational"), (coverage, "Bank A", "independent_financial"),
                                      (owners, "Treasury", "internal_accounting")):
        run("case_manager.py", "add-evidence", "--file", file, "--source-owner", owner,
            "--period", "2026", "--independence", independence)
    options = ("bank-patterns", "--bank-statements", first, "--bank-statements", second,
               "--positive-means", "inflow", "--as-of-date", "2026-04-30", "--return-expectations", expected,
               "--bank-coverage", coverage, "--owned-accounts", owners)
    result = run("verify_checks.py", *options, "--out", "working/bank-patterns.json")
    assert result["input_summary"]["overdue_returns"] == 2
    states = {item["return_id"]: item for item in result["return_reviews"]}
    assert (states["D1"]["recorded_return_amount"], states["D1"]["outstanding_amount"]) == ("25.00", "75.00")
    assert (states["D2"]["state"], states["D3"]["state"], states["R4"]["outstanding_amount"]) == ("returned", "not_due", "50.00")
    recurring = next(finding for finding in result["findings"] if finding["kind"] == "bank_recurring_charge_increased")
    assert (recurring["prior_amount"], recurring["posted_amount"], recurring["increase_amount"]) == ("100.00", "125.00", "25.00")
    assert "excess_amount" not in recurring
    assert len(result["own_account_transfers"]) == 1
    assert result["bank_pattern_review"]["internal_transfer_amount_by_currency"] == {"INR": "500.00"}

    solo = _check("bank-patterns", "--bank-statements", first, "--positive-means", "inflow", "--as-of-date", "2026-04-30")
    assert (solo["input_summary"]["recurring_increases"], solo["input_summary"]["own_transfers_confirmed"]) == (1, 0)
    assert all(item["state"] == "awaiting_evidence" and item["outstanding_amount"] is None for item in solo["return_reviews"])
    with first.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    march = _csv(tmp_path / "through-march.csv", [row for row in rows if row["date"] < "2026-04-01"])
    april = _csv(tmp_path / "from-april.csv", [row for row in rows if row["date"] >= "2026-04-01"])
    spans = [{"entity_id": "CO", "bank_account_id": "A", "currency": "INR", "statement_file": file.name,
              "coverage_from": start, "coverage_through": end}
             for file, start, end in ((march, "2026-01-01", "2026-03-31"), (april, "2026-04-01", "2026-04-30"))]
    combined = _csv(tmp_path / "scope-contiguous.csv", spans)
    window = ("bank-patterns", "--bank-statements", march, "--bank-statements", april,
              "--positive-means", "inflow", "--as-of-date", "2026-04-30")
    across = _check(*window, "--bank-coverage", combined)
    assert {item["return_id"]: item["state"] for item in across["return_reviews"]}["D1"] == "overdue"
    gap_scope = _csv(tmp_path / "scope-gap.csv", [spans[0], {**spans[1], "coverage_from": "2026-04-02"}])
    across = _check(*window, "--bank-coverage", gap_scope)
    assert {item["return_id"]: item["state"] for item in across["return_reviews"]}["D1"] == "awaiting_evidence"
    receipt = case / "working" / "bank-patterns.json"
    triaged = run("triage.py", "--input", receipt)
    assert triaged["findings"] == []
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "INR 75.00 has no posted return" in report and "confirmed own-account transfers" in report
    assert run("review_report.py", "--strict-evidence")["passed"]

    later = run("verify_checks.py", *options, "--as-of-date", "2026-05-02", "--out", "working/bank-patterns.json")
    assert {item["return_id"]: item["state"] for item in later["return_reviews"]}["R4"] == "returned"
    assert run("review_report.py", "--markdown-only", expected=1)["passed"] is False
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "Return R4 on debit D4" not in report
    assert run("review_report.py", "--strict-evidence")["passed"]


def test_money_map_traces_splits_and_refund_without_joining_ambiguous_or_wrong_currency_rows(tmp_path: Path) -> None:
    def run(script: str, *args: str | Path) -> dict[str, Any]:
        process = _run(script, *args)
        assert process.returncode == 0, process.stderr or process.stdout
        response = json.loads(process.stdout)
        assert isinstance(response, dict)
        return response

    case = tmp_path / "case"
    run("case_manager.py", "init", "--case-dir", case, "--case-id", "cash-trace", "--title", "Cash trace",
        "--concern", "Trace payment records", "--period", "2026-04", "--business", "Example business",
        "--objective", "Trace obligations, settlements and offsets", "--authorized-root", tmp_path)
    suppliers = _csv(tmp_path / "invoices.csv", [
        {"invoice_id": "I1", "currency": "INR", "amount": "1000"},
        {"invoice_id": "I2", "currency": "INR", "amount": "200"},
        {"invoice_id": "I2", "currency": "INR", "amount": "300"},
    ])
    payouts = _csv(tmp_path / "bank-debits.csv", [
        {"entity": "CO", "payment_id": "P1", "invoice_ref": "I1", "currency": "inr", "amount": "600"},
        {"entity": "CO", "payment_id": "P2", "invoice_ref": "I1", "currency": "INR", "amount": "400"},
        {"entity": "CO", "payment_id": "P3", "invoice_ref": "I1", "currency": "USD", "amount": "5"},
        {"entity": "CO", "payment_id": "P4", "invoice_ref": "N/A", "currency": "INR", "amount": "200"},
        {"entity": "CO", "payment_id": "P5", "invoice_ref": "I2", "currency": "INR", "amount": "200"},
        {"entity": "OTHER", "payment_id": "P1", "invoice_ref": "I1", "currency": "INR", "amount": "600"},
    ])
    returns = _csv(tmp_path / "bank-credits.csv", [
        {"record_id": "R1", "payment_ref": "P1", "currency": "INR", "amount": "50"},
    ])
    stages = []
    for sid, path, kind, key in (
        ("invoice", suppliers, "obligation", "invoice_id"),
        ("payments", payouts, "cash_out", "payment_id"),
        ("refunds", returns, "cash_in", "record_id"),
    ):
        receipt = run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path,
                      "--source-owner", sid, "--period", "2026-04", "--independence",
                      "internal_accounting" if sid == "invoice" else "independent_financial")
        stages.append({"id": sid, "kind": kind, "id_field": key, "evidence_id": receipt["evidence_id"],
                       "amount_field": "amount", "currency_field": "currency"})
    stages[1]["entity_field"] = "entity"
    stages.append({"id": "approvals", "kind": "approval", "id_field": "approval_id"})
    links = [
        {"from": "payments", "to": "invoice", "keys": {"invoice_ref": "invoice_id", "currency": "currency"},
         "cardinality": "many_to_one", "relationship": "settles", "question": "Obtain the invoice or remittance."},
        {"from": "refunds", "to": "payments", "keys": {"payment_ref": "payment_id"},
         "cardinality": "many_to_one", "relationship": "returns against"},
        {"from": "payments", "to": "approvals", "keys": {"payment_id": "payment_ref"},
         "cardinality": "one_to_one", "relationship": "authorized by", "question": "Obtain the approval log."},
    ]
    model = case / "working" / "model.json"
    model_data = {"flows": [{"id": "supplier", "entity_id": "CO", "scope": "April",
                             "trace_stages": stages, "trace_links": links}]}
    model.write_text(json.dumps(model_data), encoding="utf-8")
    args = ("--case-dir", case, "--model", model, "--trace", "supplier/payments/P1")
    result = run("money_map.py", *args, "--out", "working/map.json", "--mermaid-out", "working/map.mmd")
    payment_link, _, approval_link = result["flows"][0]["links"]
    assert payment_link["matches"] == 2 and payment_link["status"] == "partial"
    assert payment_link["currency_mismatch_from"] == 1 and payment_link["blank_from"]["count"] == 1
    assert approval_link["status"] == "needs evidence"
    assert result["flows"][0]["stages"][1]["rows_outside_scope"] == 1
    assert [(entry["record"], entry["kind"], entry["amount"]) for entry in result["trace"]["records"]] == [
        ("I1", "obligation", "1000"), ("P1", "cash_out", "600"), ("P2", "cash_out", "400"), ("R1", "cash_in", "50"),
    ]
    assert len(result["trace"]["links"]) == 3
    assert all(row["citation"]["row"] for row in result["trace"]["records"])
    diagram = (case / "working" / "map.mmd").read_text(encoding="utf-8")
    assert "flowchart LR" in diagram and "-.->|authorized by / needs evidence|" in diagram
    assert "P1" not in diagram and "bank-debits.csv" not in diagram
    report = run("case_manager.py", "report", "--case-dir", case)
    assert "3 relationships checked" in Path(report["report_path"]).read_text(encoding="utf-8")
    assert run("review_report.py", "--case-dir", case, "--markdown-only", "--strict-evidence")["passed"]
    (case / "working" / "map.mmd").write_text(diagram + "%% changed\n", encoding="utf-8")
    rejected = _run("review_report.py", "--case-dir", case, "--markdown-only", "--strict-evidence")
    assert rejected.returncode == 1 and "money_map_receipt_invalid" in rejected.stdout

    links[0]["cardinality"] = "one_to_one"
    model.write_text(json.dumps(model_data), encoding="utf-8")
    ambiguous = run("money_map.py", *args)
    assert ambiguous["flows"][0]["links"][0]["ambiguous_from"]["count"] == 2
    assert {row["record"] for row in ambiguous["trace"]["records"]} == {"P1", "R1"}
    blocked = _run("money_map.py", *args, "--out", "findings.json")
    assert blocked.returncode == 2 and "working directory" in blocked.stderr
    payouts.write_text(payouts.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    degraded = run("money_map.py", *args)
    assert degraded["flows"][0]["stages"][1]["state"] == "source unavailable"
    assert degraded["trace"]["state"] == "needs evidence"


def test_expense_head_inventory_preserves_control_totals_and_missing_heads(tmp_path: Path) -> None:
    def entry(code: str, amount: str, **fields: str) -> dict[str, str]:
        return {"entity_id": "CO", "date": "2026-04-05", "account_code": code, "currency": "INR", "amount": amount, **fields}

    ledger = _csv(tmp_path / "ledger.csv", [
        entry("600", "1000", payment_mode="card"),
        entry("600", "100", direction="CREDIT", entry_kind="expense_credit"),
        entry("600", "1000", entry_kind="card_settlement"),
        entry("600", "12.345", currency="KWD"),
        entry("730", "40", account_head="Petty supplies", payment_mode="petty cash"),
        entry("", "50"),
        entry("400", "25", direction="INFLOW"),
    ])
    heads = _csv(tmp_path / "accounts.csv", [
        {"entity_id": "CO", "account_code": "600", "account_head": "Repairs"},
        {"entity_id": "CO", "account_code": "730", "account_head": "Petty supplies"},
        {"entity_id": "CO", "account_code": "900", "account_head": "Insurance"},
    ])
    result = _check("spend-summary", "--input", ledger, "--expense-heads", heads)
    inventory = {(row["head"], row["currency"]): row for row in result["expense_heads"]}
    repair = inventory["Repairs", "INR"]
    assert (repair["charges"], repair["credits"], repair["net"], repair["rows"]) == ("1000.00", "100.00", "900.00", 2)
    assert inventory["Repairs", "KWD"]["net"] == "12.345"
    assert inventory["Insurance", ""]["state"] == "no rows supplied" and inventory["Insurance", ""]["net"] is None
    assert inventory["Unclassified expense", "INR"]["state"] == "mapping needed"
    assert result["input_summary"]["monthly_totals"] == {"INR": {"2026-04": "990.00"}, "KWD": {"2026-04": "12.345"}}
    assert result["input_summary"]["excluded_non_expense_rows"] == 1
    case = tmp_path / "case"
    init = _run("case_manager.py", "init", "--case-dir", case, "--case-id", "expense-heads", "--title", "Expense review",
                "--concern", "Check head coverage", "--period", "2026-04", "--business", "Fixture",
                "--objective", "Inventory expense heads", "--authorized-root", tmp_path)
    assert init.returncode == 0, init.stderr
    for source in (ledger, heads):
        registered = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
                          "--source-owner", "Finance", "--independence", "internal_accounting", "--period", "2026-04")
        assert registered.returncode == 0, registered.stderr
    saved = case / "working" / "head-check.json"
    _check("spend-summary", "--input", ledger, "--expense-heads", heads, "--case-dir", case, "--out", saved)
    report = _run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert report.returncode == 0, report.stderr
    reviewed = _run("review_report.py", "--case-dir", case, "--strict-evidence")
    assert reviewed.returncode == 0, reviewed.stdout
    saved.write_text(saved.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    rejected = _run("review_report.py", "--case-dir", case, "--strict-evidence")
    assert rejected.returncode == 1 and "expense_head_workbook_drift" in rejected.stdout


def test_cards_cash_and_bank_fees_have_independent_first_checks(tmp_path: Path) -> None:
    basic = {"entity_id": "CO", "date": "2026-04-03", "currency": "INR"}
    card = {**basic, "card_id": "masked-card-a", "merchant": "Supplier One", "amount": "1200", "status": "posted"}
    cards = _csv(tmp_path / "cards.csv", [
        {**card, "record_id": "C1"}, {**card, "record_id": "C1"}, {**card, "record_id": "C2"},
        {**card, "record_id": "C3", "status": "pending"}, {**card, "record_id": "C4", "entity_id": "OTHER"},
    ])
    cash = {**basic, "opening_cash": "1000", "replenishments": "500", "voucher_total": "650", "bank_returns": "0", "cash_count": "800"}
    petty = _csv(tmp_path / "floats.csv", [
        {**cash, "record_id": "FLOAT-A", "float_id": "A"},
        {**cash, "record_id": "FLOAT-B", "float_id": "B", "cash_count": "850"},
        {**cash, "record_id": "FLOAT-C", "float_id": "C", "bank_returns": ""},
    ])
    fee = {**basic, "account_id": "B1", "fee_code": "TRANSFER", "amount": "150", "allowed_amount": "100", "tariff_ref": "Tariff A"}
    fees = _csv(tmp_path / "fees.csv", [
        {**fee, "record_id": "F1"}, {**fee, "record_id": "F2", "tariff_ref": "", "amount": "80"},
        {**fee, "record_id": "F3", "allowed_amount": "KWD 10", "amount": "90"},
    ])
    result = _check("treasury-audit", "--card-txns", cards, "--petty-cash", petty, "--bank-charges", fees)
    by_kind = {item["kind"]: item for item in result["findings"]}
    assert set(by_kind) == {"card_repeat_charge", "petty_cash_count_difference", "bank_fee_above_supplied_rate"}
    assert {c["record_id"] for c in by_kind["card_repeat_charge"]["citations"]} == {"C1", "C2"}
    assert all("INR 50.00" in by_kind[kind]["calculation"] for kind in ("petty_cash_count_difference", "bank_fee_above_supplied_rate"))
    assert all(row["excess_amount"] is None for row in result["findings"])
    assert {"petty_cash_count_support_missing", "bank_fee_terms_missing"} <= {
        row["kind"] for row in result["coverage_limitations"]
    }
    assert result["bank_fee_totals"][0]["amount"] == "320.00"
    model = tmp_path / "bank-only.json"
    model.write_text(json.dumps({"flows": [{
        "id": "fees", "workflow": "payments", "scope": "April bank fees", "process": "Bank account fee debits.",
        "channels": ["bank"],
    }]}), encoding="utf-8")
    plan = _run("propose_hypotheses.py", "--business-model", model)
    assert plan.returncode == 0, plan.stderr
    flow, = json.loads(plan.stdout)["flows"]
    scope_ids = {item["id"] for item in flow["common_leakage"]}
    assert "L18" in scope_ids and not {"L16", "L17"} & scope_ids


def test_common_leakage_plan_asks_for_controls_omitted_from_available_exports(tmp_path: Path) -> None:
    model = tmp_path / "business.json"
    model.write_text(json.dumps({"business": "Field services", "flows": [{
        "id": "staff-claims", "workflow": "reimbursements", "scope": "All April branch claims",
        "process": "Employees submit claims and accounts pay weekly.", "records": {
            "claim_records": "Exported claim register", "approval_history": "Transaction export", "process_rules": "Expenses policy",
        }, "record_gaps": {"approval_history": "Export has no approver IDs."},
    }]}), encoding="utf-8")
    result = _run("propose_hypotheses.py", "--business-model", model)
    assert result.returncode == 0, result.stderr
    flow, = json.loads(result.stdout)["flows"]
    cards = {card["id"]: card for card in flow["common_leakage"]}
    assert {"L03", "L05", "L06", "L07"} <= set(cards)
    assert cards["L06"]["state"] == "candidate" and any("treasury-audit" in cmd for cmd in cards["L06"]["check_commands"])
    questions = {item["check_id"]: item for item in flow["process_questions"]}
    assert questions["L05"]["records_to_request"] == [{
        "role": "approval_history", "reference": "Transaction export", "gap": "Export has no approver IDs.",
    }]
    assert questions["L06"]["records_to_request"] == [{"role": "original_receipts", "reference": None, "gap": None}]
    assert "handwritten" in questions["L07"]["question"]


def test_reimbursement_patterns_find_control_and_reuse_leads_without_calling_them_loss(tmp_path: Path) -> None:
    base = {"entity_id": "CO", "merchant": "Station A", "amount": "500", "currency": "INR"}
    first = {**base, "record_id": "C1", "employee_id": "E1", "approved_by": "e1",
             "receipt_sha256": "a" * 64, "receipt_reviewed": "true", "receipt_format": "handwritten"}
    claims = _csv(tmp_path / "claims.csv", [
        first, first,
        {**base, "record_id": "C2", "employee_id": "E2", "approved_by": "M1", "receipt_sha256": "a" * 64},
        {**base, "record_id": "C3", "employee_id": "E1", "receipt_event_ref": "JOB-8", "receipt_sha256": "b" * 64},
        {**base, "record_id": "C4", "employee_id": "E2", "receipt_event_ref": "JOB-8", "receipt_sha256": "c" * 64},
        {**base, "record_id": "C5", "employee_id": "E1"},
        {**base, "record_id": "C6", "employee_id": "E2"},
        {**base, "record_id": "C7", "employee_id": "E1", "receipt_event_ref": "JOB-9",
         "receipt_number": "28", "receipt_date": "2026-04-15"},
        {**base, "record_id": "C8", "employee_id": "E2", "receipt_event_ref": "JOB-9",
         "receipt_number": "29", "receipt_date": "2026-04-15"},
        {**base, "record_id": "C9", "employee_id": "E3", "receipt_sha256": "a" * 64, "entity_id": "OTHER"},
        {**base, "record_id": "C10", "employee_id": "E3", "receipt_event_ref": "JOB-8", "currency": "KWD"},
    ])
    result = _check("treasury-audit", "--reimbursements", claims)
    assert result["input_summary"]["unique_claims_screened"] == 10
    findings = {item["kind"]: item for item in result["findings"]}
    assert {kind: {cit["record_id"] for cit in row["citations"]} for kind, row in findings.items()} == {
        "expense_claim_self_approval": {"C1"},
        "expense_receipt_support_gap": {"C1"},
        "expense_shared_receipt_attachment": {"C1", "C2"},
        "expense_possible_receipt_reuse": {"C3", "C4"},
    }
    assert all(row["excess_amount"] is None and row["status"] == "unexplained_anomaly" for row in findings.values())
    assert "handwritten" in findings["expense_receipt_support_gap"]["calculation"]
    assert "INR 500.00" in findings["expense_possible_receipt_reuse"]["calculation"]
    assert {"expense_approval_identity_missing", "expense_receipt_link_missing", "expense_card_data_missing"} <= {
        item["kind"] for item in result["coverage_limitations"]
    }
    sparse = _csv(tmp_path / "amounts-only.csv", [
        {"amount": amount, "currency": "INR", "date": "2026-04-15", "branch": "North"}
        for amount in ("500", "500", "750")
    ])
    sampled = _check("treasury-audit", "--reimbursements", sparse, "--expense-samples", "5")
    assert sampled["findings"] == []
    group, = sampled["expense_amount_samples"]
    assert (group["period"], group["branch"], group["recorded_amount"]) == ("2026-04", "North", "500.00")
    assert (group["rows_with_amount"], group["rows_in_comparable_group"]) == (2, 3)
    assert [row["row"] for row in group["example_rows"]] == [2, 3]


def test_business_flow_checks_common_causes_before_deeper_hypotheses(tmp_path: Path) -> None:
    def run(script: str, *args: str | Path, wanted: int = 0) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == wanted, result.stderr or result.stdout
        response = json.loads(result.stdout if wanted == 0 or script == "review_report.py" else result.stderr)
        assert isinstance(response, dict)
        return response

    model = tmp_path / "model.json"
    model.write_text(json.dumps({"business": "Fleet operator", "flows": [
        {
            "id": "north-repairs", "workflow": "billing", "scope": "North branch, April",
            "process": "Repairs invoiced by job and approved against the rate card.",
            "records": {"ledger_export": "AP export", "movement_ledger": "Bank debits"},
            "template_ids": ["B01"],
        },
        {
            "id": "south-fuel", "workflow": "operations", "scope": "South branch, April",
            "process": "Fuel is charged to cards allocated to specific vehicles.",
            "records": {"operating_records": "Dispatch emails"},
            "template_ids": ["O01"],
        },
    ]}), encoding="utf-8")
    plan = run("propose_hypotheses.py", "--business-model", model)
    billing, fuel = plan["flows"]
    replay, = [check for check in billing["first_pass"] if check["id"] == "E01"]
    assert replay["state"] == "candidate"
    assert replay["records_to_check"] == [
        {"role": "ledger_export", "reference": "AP export"}, {"role": "movement_ledger", "reference": "Bank debits"},
    ]
    assert [item["id"] for item in billing["deeper_hypotheses"]] == ["B01"]
    assert [item["id"] for item in fuel["deeper_hypotheses"]] == ["O01"]
    substitution, = [check for check in fuel["first_pass"] if check["id"] == "E08"]
    assert substitution["records_to_check"][0] == {"role": "identity_history", "reference": None}
    assert any(check["id"] == "E01" for check in fuel["first_pass"])
    assert all(check["id"] != "E05" for check in fuel["first_pass"])

    case = tmp_path / "case"
    run("case_manager.py", "init", "--case-dir", case, "--case-id", "explain-payment", "--title", "Repair payout costs",
        "--concern", "Explain a repeated payout record", "--period", "2026-04", "--business", "Fleet operator",
        "--objective", "Determine what moved", "--authorized-root", tmp_path)
    invoice = _csv(tmp_path / "job-invoice.csv", [
        {"invoice_id": "INV-1", "vendor_id": "V1", "amount": "500", "date": "2026-04-01", "currency": "INR"},
    ])
    pay = {"payment_id": "PAY-1", "invoice_ref": "INV-1", "vendor_id": "V1",
           "date": "2026-04-10", "amount": "500", "currency": "INR"}
    export = _csv(tmp_path / "repeated-export.csv", [pay, pay])
    bank = _csv(tmp_path / "bank-debits.csv", [pay])
    for path, owner, independence in (
        (invoice, "Maintenance", "internal_accounting"),
        (export, "AP", "internal_accounting"),
        (bank, "Bank", "independent_financial"),
    ):
        run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path,
            "--source-owner", owner, "--period", "2026-04", "--independence", independence)
    check = _check("match", "--case-dir", case, "--invoices", invoice, "--payments", export, "--out", "working/match.json")
    assert check["input_summary"]["repeated_payment_rows_excluded"] == 1
    assert check["input_summary"]["matched_exact"] == 1 and not check["findings"]
    _check("match", "--case-dir", case, "--invoices", invoice, "--payments", bank, "--out", "working/bank-match.json")

    entries: list[dict[str, Any]] = [
        {"cause": replay["cause"], "scope": "North branch, April, PAY-1", "outcome": "explains",
         "basis": "The AP export repeats PAY-1. The bank extract for the same event contains one debit.",
         "citations": [{"file": export.name, "row": 3, "record_id": "PAY-1"}, {"file": bank.name, "row": 2, "record_id": "PAY-1"}]},
        {"cause": "Two settled debits for PAY-1", "scope": "North branch, April, PAY-1", "outcome": "ruled_out",
         "basis": "The bank records for the event show one debit.", "citations": [{"file": bank.name, "row": 2, "record_id": "PAY-1"}]},
        {"cause": "Special repair rate applied", "scope": "North branch, April, INV-1", "outcome": "needs_evidence",
         "basis": "Ask procurement for the approved April repair rates."},
    ]
    out = case / "working" / "common-causes.json"
    args = ("add-hypothesis", "--case-dir", case, "--id", "H-EXP", "--statement", "Was the payout entry replayed?",
            "--alternative", "Two separate payments", "--required-evidence", "April bank ledger", "--status", "supported",
            "--common-causes-json", out)
    out.write_text(json.dumps([{**entries[0], "citations": []}]), encoding="utf-8")
    assert "Cite the original source rows" in run("case_manager.py", *args, wanted=2)["error"]
    out.write_text(json.dumps(entries), encoding="utf-8")
    run("case_manager.py", *args)
    report = run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    report_path = Path(report["report_path"])
    markdown = report_path.read_text(encoding="utf-8")
    assert all(label in markdown for label in ("Common explanations tested", "Explains the difference", "Ruled out in this scope", "Needs evidence"))
    assert run("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]
    report_path.write_text(markdown.replace("Ruled out in this scope", "All clear"), encoding="utf-8")
    rejected = run("review_report.py", "--case-dir", case, "--strict-evidence", wanted=1)
    assert "common_cause_report_drift" in {item["kind"] for item in rejected["errors"]}
    entries[1]["citations"][0]["row"] = 99
    out.write_text(json.dumps(entries), encoding="utf-8")
    run("case_manager.py", *args)
    run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    rejected = run("review_report.py", "--case-dir", case, "--strict-evidence", wanted=1)
    assert "invalid_common_cause_citation" in {item["kind"] for item in rejected["errors"]}


def test_document_packet_proves_exact_operational_value_and_keeps_gaps_open(tmp_path: Path) -> None:
    def run(script: str, *args: str | Path, exit_code: int = 0) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == exit_code, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    case = tmp_path / "case"
    run("case_manager.py", "init", "--case-dir", case, "--case-id", "document-work", "--title", "Repair fees",
        "--concern", "Check signed repair terms", "--period", "2026-04", "--business", "Example business",
        "--objective", "Review proposed repair fees", "--authorized-root", tmp_path)
    claimed = "Job JOB-1 invoice requests INR 1100 per job."
    other = "2026-04-09 Job JOB-2 invoice requests INR 1000 per job."
    approved = "Job JOB-1 approved rate INR 850 per job."
    mail, terms = tmp_path / "invoice.eml", tmp_path / "approved-terms.txt"
    mail.write_text(
        f"From: billing@example.com\nTo: ops@example.com\nSubject: Repairs\n\n{claimed}\n{other}\n", encoding="utf-8",
    )
    terms.write_text(f"2026-04-08\n{approved}\n", encoding="utf-8")
    ids = [
        run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
            "--independence", independence, "--period", "2026-04")["evidence_id"]
        for path, owner, independence in (
            (mail, "Vendor billing", "internal_accounting"),
            (terms, "Maintenance approver", "independent_operational"),
        )
    ]
    base = {
        "entity_id": "EX", "incident_type": "repair", "scenario": "repair_rate", "unit": "job", "currency": "INR",
        "incident_id": "JOB-1",
    }
    claim_source = {
        "evidence_id": ids[0], "section": "body", "line": 1, "excerpt": claimed, "value_text": "1100",
    }
    proof_source = {
        "evidence_id": ids[1], "line": 2, "date_line": 1, "excerpt": approved, "value_text": "850",
    }
    claim = {**base, "role": "claim", "decision_date": "2026-04-15", "source": claim_source}
    proof = {**base, "role": "proof", "proof_date": "2026-04-08", "source": proof_source}
    other_source = {"evidence_id": ids[0], "section": "body", "line": 2, "excerpt": other, "value_text": "1000"}
    packet = case / "working" / "packet.json"
    packet.write_text(json.dumps({"observations": [
        claim, proof,
        {**claim, "incident_id": "JOB-2", "source": other_source},
        {**proof, "incident_id": "JOB-2", "proof_date": "2026-04-09", "source": other_source},
        {**claim, "source": {**claim_source, "value_text": "110"}},
        {**proof, "source": {**proof_source, "date_line": 2}},
    ]}), encoding="utf-8")
    output = case / "working" / "verified.json"
    result = _check("operational-review", "--evidence-packet", packet, "--as-of-date", "2026-04-10", "--case-dir", case, "--out", output)
    by_event = {finding["incident"]["incident_id"]: finding for finding in result["findings"]}
    assert by_event["JOB-1"]["status"] == "verified_discrepancy"
    assert "Difference INR 250.00" in by_event["JOB-1"]["calculation"]
    assert by_event["JOB-2"]["status"] == "insufficient_evidence"
    assert {entry["kind"] for entry in result["coverage_limitations"]} == {
        "unverified_document_observation", "document_proof_not_independent",
    }
    assert sum(entry["kind"] == "unverified_document_observation" for entry in result["coverage_limitations"]) == 2
    assert by_event["JOB-1"]["citations"][0]["file"].endswith("invoice.eml#body")

    candidates = run("propose_hypotheses.py", "--workflow", "billing", "--check-kind", "repair_rate")["candidates"]
    assert len(candidates) == 1 and candidates[0]["state"] == "candidate" and candidates[0]["check_commands"]
    run("case_manager.py", "add-hypothesis", "--case-dir", case, "--id", "H-REPAIR", "--statement", candidates[0]["question"],
        "--required-evidence", candidates[0]["first_test"], "--alternative", candidates[0]["innocent_alternative"], "--status", "supported")
    triaged = run("triage.py", "--case-dir", case, "--input", output)
    finding, = [item for item in triaged["findings"] if item["status"] == "verified_discrepancy"]
    finding["hypothesis_ids"] = ["H-REPAIR"]
    saved = case / "working" / "linked.json"
    saved.write_text(json.dumps(finding), encoding="utf-8")
    run("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", saved)
    run("case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert run("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]

    original_summary = finding["summary"]
    finding["summary"] = original_summary.replace("250.00", "999.00")
    saved.write_text(json.dumps(finding), encoding="utf-8")
    run("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", saved)
    run("case_manager.py", "report", "--case-dir", case)
    review = run("review_report.py", "--case-dir", case, "--strict-evidence", "--markdown-only", exit_code=1)
    assert "unverified_document_comparison" in {error["kind"] for error in review["errors"]}

    finding["summary"] = original_summary
    finding["citations"][0]["excerpt"] = claimed.replace("1100", "1000")
    saved.write_text(json.dumps(finding), encoding="utf-8")
    run("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", saved)
    run("case_manager.py", "report", "--case-dir", case)
    review = run("review_report.py", "--case-dir", case, "--strict-evidence", "--markdown-only", exit_code=1)
    assert "citation_excerpt_mismatch" in {error["kind"] for error in review["errors"]}


def test_connected_evidence_preserves_approval_scope_and_partial_coverage(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def cm(action: str, *args: str | Path, exit_code: int = 0) -> dict[str, Any]:
        result = _run("case_manager.py", action, "--case-dir", case, *args)
        assert result.returncode == exit_code, result.stderr or result.stdout
        response = json.loads(result.stderr if exit_code else result.stdout)
        assert isinstance(response, dict)
        return response

    cm("init", "--case-id", "discovery", "--title", "Export review", "--concern", "Obtain purchasing records",
       "--period", "2026-04", "--business", "Synthetic", "--objective", "Trace scoped purchase approvals", "--authorized-root", tmp_path)
    request = cm("record-input", "--kind", "request", "--text", "Inspect the April purchase report.")
    cm("upsert-task", "--id", "T-1", "--title", "Inspect April purchase records", "--status", "in_progress", "--request-ref", request["id"])
    evidence = _csv(tmp_path / "purchases.csv", [{"record_id": "PUR-1", "amount": "12500"}])
    receipt_file = tmp_path / "retrieval.json"
    receipt = {
        "mode": "computer_use", "system": "TallyPrime", "workspace": "Company A", "source_locator": "Purchase Register",
        "scope": "April 2026, selected warehouse", "retrieved_at": request["timestamp"],
        "approval_ref": request["id"], "coverage": "partial", "coverage_detail": "One page is unavailable.",
    }

    def save(change: dict[str, str]) -> None:
        receipt_file.write_text(json.dumps({**receipt, **change}), encoding="utf-8")

    args = ("--file", evidence, "--source-owner", "Purchasing", "--period", "2026-04", "--independence", "internal_accounting", "--task-id", "T-1")
    receipt_args = (*args, "--retrieval-json-file", receipt_file)
    save({})
    assert "recorded case approval" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    approval = cm("record-input", "--kind", "approval", "--text", "I authorize read and export of Company A's April warehouse purchase report.")
    receipt.update(approval_ref=approval["id"], retrieved_at=approval["timestamp"])
    save({"retrieved_at": "unknown date"})
    assert "ISO 8601" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({"retrieved_at": "2026-04-01T10:00:00+05:30"})
    assert "precedes the recorded approval" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({"coverage_detail": ""})
    assert "requires a coverage_detail" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({})
    record = cm("add-evidence", *receipt_args)
    assert record["retrieval"] == receipt
    assert "One page is unavailable." in record["coverage_gaps"]
    assert cm("add-evidence", *args)["retrieval"] == receipt
    save({"workspace": "Company B"})
    assert "keep its retrieval record" in cm("add-evidence", *receipt_args, exit_code=2)["error"]

    state = cm("resume", "--json")
    assert state["evidence_integrity"][0]["retrieval"] == receipt
    assert any(row.get("task_id") == "T-1" and row.get("retrieval") == receipt for row in state["recent_journal"])
    cm("log", "--action", "analyze", "--summary", "Compared the available purchase rows.", "--task-id", "T-1", "--inputs-json", json.dumps([str(evidence)]))
    cm("upsert-task", "--id", "T-1", "--title", "Inspect April purchase records", "--status", "insufficient_evidence",
       "--outcome", "The available pages were reviewed. One unavailable page limits coverage.")
    report = case / "reports" / "scope-report.md"
    cm("report", "--out", report)
    content = report.read_text(encoding="utf-8")
    assert "Scoped coverage partial" in content and f"Case approval {approval['id']}" in content
    review_args = ("--case-dir", case, "--report", report, "--allow-open-tasks")
    result = _run("review_report.py", *review_args)
    assert result.returncode == 0, result.stderr or result.stdout
    report.write_text(content.replace("Scoped coverage partial", "Scoped coverage complete"), encoding="utf-8")
    result = _run("review_report.py", *review_args)
    assert result.returncode != 0 and "retrieval_report_drift" in result.stdout

    export = _csv(tmp_path / "delivery.csv", [{"record_id": "GRN-1"}])
    receipt.pop("approval_ref")
    save({"mode": "user_export", "source_locator": "Warehouse receipt export", "coverage": "unknown", "coverage_detail": "Export filters were unavailable."})
    supplied = cm("add-evidence", "--file", export, "--source-owner", "Warehouse", "--period", "2026-04",
                  "--independence", "independent_operational", "--retrieval-json-file", receipt_file)
    assert supplied["retrieval"]["mode"] == "user_export" and "approval_ref" not in supplied["retrieval"]


def test_indian_tender_shared_portal_and_repeat_rotation(tmp_path: Path) -> None:
    bids = []
    awards = []
    for index, winner in enumerate("ABAB", start=1):
        scope = {"buyer_id": "B1", "tender_id": f"T-{index}", "lot_id": "01"}
        for bidder in ("A", "B", "C"):
            bids.append({
                **scope, "bidder_id": bidder, "bid_status": "withdrawn" if bidder == "C" else "qualified",
                "submission_ip": "192.0.2.1" if index == 1 and bidder in {"A", "C"} else "",
                "submission_account": "portal-acct" if index == 1 and bidder in {"A", "B"} else "",
            })
        awards.append({
            **scope, "category_id": "TUBES", "winner_id": winner,
            "award_date": f"2026-04-0{index}", "award_basis": "competitive",
        })
    bids_path = _csv(tmp_path / "bids.csv", bids)
    awards_path = _csv(tmp_path / "awards.csv", awards)
    args = ("procurement", "--bids", bids_path, "--awards", awards_path)
    results = _check(*args)
    findings = {item["kind"]: item for item in results["findings"]}
    assert set(findings) == {"procurement_shared_submission_account", "procurement_repeated_award_rotation", "procurement_shared_submission_ip"}
    assert findings["procurement_shared_submission_ip"]["bidder_ids"] == ["A", "C"]
    assert findings["procurement_shared_submission_ip"]["evidence_confidence"] == "low"
    assert findings["procurement_repeated_award_rotation"]["tender_ids"] == ["T-1", "T-2", "T-3", "T-4"]
    assert {Path(source["file"]).name for source in findings["procurement_repeated_award_rotation"]["citations"]} == {"bids.csv", "awards.csv"}
    assert all("excess_amount" not in finding for finding in findings.values())

    for bid in bids[:3]:
        bid.update(approved_submission_agent_id="agent-01", agent_approval_ref="approved-01")
    for award in awards:
        award.update(award_basis="framework_rotation", approval_ref="RF-02")
    _csv(bids_path, bids)
    _csv(awards_path, awards)
    clean = _check(*args)
    assert not clean["findings"]
    assert len(clean["lookalikes_filtered"]) == 6

    _csv(bids_path, [bid for bid in bids if bid["bidder_id"] == "A"])
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert {row["kind"] for row in incomplete["coverage_limitations"]} >= {
        "procurement_missing_competitor_bids", "procurement_award_history_unresolved",
    }
    assert _run("verify_checks.py", *args, "--out", bids_path).returncode == 2


def test_register_unrecorded_sales_and_settled_refund_support(tmp_path: Path) -> None:
    def movement(event_id: str, kind: str, amount: str, day: str, **extra: str) -> dict[str, str]:
        return {"location_id": "PUNE-1", "event_id": event_id, "event_type": kind, "amount": amount, "date": f"2026-04-{day}", "currency": "INR", **extra}

    sale = movement("S1", "sale", "1200", "01", tender_token="UPI-A")
    refund1 = movement("R1", "refund", "400", "06", original_sale_id="S1", actor_id="clerk01")
    refund2 = movement("R2", "refund", "850", "07", original_sale_id="S1", actor_id="clerk01")
    sale2 = movement("S2", "sale", "200", "03")
    sale3 = movement("S3", "sale", "90", "03")
    recent = movement("S4", "sale", "100", "19")
    void = movement("V1", "void", "0", "06")
    events = _csv(tmp_path / "pos.csv", [sale, refund1, refund2, sale2, recent, void])
    books = _csv(tmp_path / "books.csv", [sale, refund1, refund2])
    settlements = _csv(tmp_path / "settlements.csv", [sale, {**refund1, "tender_token": "UPI-B"}, refund2, sale2, sale3, movement("V1", "sale", "80", "06")])
    returns = _csv(tmp_path / "returns.csv", [{**refund2, "evidence_type": "return", "document_ref": "re-02"}])
    args = ("register", "--pos-events", events, "--bookings", books, "--settlements", settlements,
            "--scope-start", "2026-04-01", "--as-of-date", "2026-04-20")
    results = _check(*args, "--return-evidence", returns)
    findings = {item["kind"]: item for item in results["findings"]}
    assert set(findings) == {
        "register_sale_missing_from_books", "register_settled_sale_missing_from_register", "register_settled_refund_support_gap",
        "register_cumulative_refund_exceeds_sale", "register_void_with_financial_movement",
    }
    assert findings["register_cumulative_refund_exceeds_sale"]["excess_amount"] == "50.00"
    support = findings["register_settled_refund_support_gap"]
    assert (support["event_id"], support["excess_amount"], support["recorded_actor"]) == ("R1", "400.00", "clerk01")
    assert {Path(item["file"]).name for item in support["citations"]} == {"pos.csv", "settlements.csv"}
    assert not any(item["kind"] == "register_settled_refund_support_gap" for item in _check(*args)["findings"])
    assert any(limit["kind"] == "register_independent_input_missing" for limit in _check(*args)["coverage_limitations"])

    refund2["amount"] = "800"
    _csv(events, [sale, refund1, refund2, sale2, recent, void])
    _csv(books, [sale, refund1, refund2, sale2])
    _csv(settlements, [sale, {**refund1, "tender_token": "UPI-B"}, refund2, sale2])
    _csv(returns, [{**refund1, "evidence_type": "approved_exception", "document_ref": "approval-11", "approved_by": "manager01"},
                   {**refund2, "evidence_type": "return", "document_ref": "return-11"}])
    assert not _check(*args, "--return-evidence", returns)["findings"]
    assert _run("verify_checks.py", *args, "--return-evidence", settlements).returncode == 2

    _csv(books, [{**sale, "amount": "1100"}, refund1, refund2])
    _csv(settlements, [
        sale, {**refund1, "amount": "0"}, refund2,
        {**sale2, "event_id": "", "payout_id": "BATCH-01"},
    ])
    partial = _check(*args, "--return-evidence", returns)
    assert {(f["kind"], f["event_id"]) for f in partial["findings"]} == {
        ("register_gross_amount_mismatch", "S1"), ("register_sale_missing_from_books", "S2"),
    }
    assert any(g["kind"] == "register_unlinked_movement_rows" and g["table"] == "settlements" for g in partial["coverage_limitations"])
    assert any(g["kind"] == "register_invalid_movement_rows" and g["table"] == "settlements" for g in partial["coverage_limitations"])


def test_itc_claim_uses_dated_independent_receipt_in_addition_to_gstr2b(tmp_path: Path) -> None:
    invoice = {"supplier_gstin": "27ABCDE1234F1Z0", "recipient_gstin": "27AAACA1234F1ZA", "invoice_no": "INV-01", "invoice_date": "2026-04-01"}
    tax = {**invoice, "taxable_value": "10000", "igst": "1800", "currency": "INR"}
    claim = {**tax, "itc_claim_date": "2026-04-20", "itc_availed_amount": "1800"}
    missing = {**invoice, "receipt_status": "not_received", "evidence_date": "2026-04-18", "document_ref": "warehouse-register-01"}
    received = {**missing, "receipt_status": "received", "evidence_date": "2026-04-22", "document_ref": "grn-111"}
    books = _csv(tmp_path / "purchases.csv", [claim])
    portal = _csv(tmp_path / "2b.csv", [tax])
    evidence = _csv(tmp_path / "receipt_evidence.csv", [missing, received])
    args = ("gst-itc", "--books", books, "--gstr2b", portal, "--receipt-evidence", evidence)
    results = _check(*args)
    assert results["input_summary"]["exact_matches"] == 1
    findings = [item for item in results["findings"] if item["kind"] == "gst_itc_claim_receipt_exception"]
    assert len(findings) == 1 and findings[0]["excess_amount"] == "1800.00"
    assert {(Path(item["file"]).name, item["row"]) for item in findings[0]["citations"]} == {("purchases.csv", 2), ("receipt_evidence.csv", 2)}

    _csv(evidence, [missing, {**received, "receipt_status": "deemed_received", "evidence_date": "2026-04-19"}])
    assert not _check(*args)["findings"]
    _csv(evidence, [{**missing, "recipient_gstin": "OTHER-BRANCH"}, received])
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert any(limit["kind"] == "gst_itc_receipt_evidence_unresolved" for limit in incomplete["coverage_limitations"])
    _csv(books, [tax])
    assert any(limit["kind"] == "gst_itc_explicit_claims_missing" for limit in _check(*args)["coverage_limitations"])


def test_related_party_funding_uses_independent_group_and_approval_records(tmp_path: Path) -> None:
    group = {"entity_id": "SUB-1", "counterparty_id": "HOLDCO-2"}
    scope = {**group, "transaction_id": "ADVANCE-11", "currency": "INR"}
    bank = {**scope, "txn_type": "intercorporate_advance", "date": "2026-04-10", "amount": "250000", "is_related_party": "false"}
    relation = {**group, "effective_from": "2026-04-01", "relationship_ref": "group-register-1", "approval_required": "yes"}
    approval = {**scope, "status": "approved", "approved_amount": "300000", "approval_date": "2026-04-12", "approval_ref": "board-minutes-2"}
    transactions = _csv(tmp_path / "transactions.csv", [bank])
    relationships = _csv(tmp_path / "relationships.csv", [relation])
    approvals = _csv(tmp_path / "approvals.csv", [approval])
    args = ("statutory-audit", "--transactions", transactions, "--relationship-register", relationships)
    with_approvals = (*args, "--rpt-approvals", approvals)

    (finding,) = _check(*with_approvals)["findings"]
    assert (finding["kind"], finding["excess_amount"]) == ("rpt_funding_governance_exception", "250000.00")
    assert "no matching effective approval" in finding["calculation"]
    assert {(Path(item["file"]).name, item["row"]) for item in finding["citations"]} == {
        (transactions.name, 2), (relationships.name, 2), (approvals.name, 2),
    }

    _csv(transactions, [{**bank, "is_related_party": "true"}])
    approved_before = {**approval, "approval_date": "2026-04-08"}
    _csv(approvals, [approved_before])
    assert not _check(*with_approvals)["findings"]
    _csv(approvals, [approved_before, {**approval, "approval_date": "2026-04-09", "status": "revoked"}])
    assert _check(*with_approvals)["findings"][0]["kind"] == "rpt_funding_governance_exception"
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert any(limit["kind"] == "rpt_funding_approval_register_missing" for limit in incomplete["coverage_limitations"])


def test_register_finding_survives_strict_case_report_review(tmp_path: Path) -> None:
    case = tmp_path / "case"
    scripts = ("case_manager.py", "triage.py", "review_report.py")

    def run_json(script: str, *args: str | Path) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    movement = {"location_id": "PUNE-2", "event_id": "S-1", "date": "2026-04-02", "event_type": "sale", "amount": "200", "currency": "INR"}
    register = _csv(tmp_path / "pos.csv", [movement])
    books = _csv(tmp_path / "bookings.csv", [{**movement, "amount": "165"}])
    tender = _csv(tmp_path / "settlements.csv", [movement])
    returns = _csv(tmp_path / "return_evidence.csv", [])
    run_json(scripts[0], "init", "--case-dir", case, "--case-id", "register-stress", "--title", "Register discrepancy",
             "--concern", "Sale posting difference", "--period", "2026-04", "--business", "Synthetic retailer",
             "--objective", "Reconcile register settlement and books", "--authorized-root", tmp_path)
    for path, owner in ((register, "Register"), (books, "Books"), (tender, "Acquirer"), (returns, "Store operations")):
        run_json(scripts[0], "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", "independent_financial")
    run_json(scripts[0], "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "A booked sale amount differs from the register",
             "--alternative", "Excluded fees", "--required-evidence", "Register and sales ledger", "--status", "supported")
    output = case / "working" / "register-check.json"
    _check("register", "--pos-events", register, "--bookings", books, "--settlements", tender, "--return-evidence", returns,
           "--scope-start", "2026-04-01", "--as-of-date", "2026-04-15", "--case-dir", case, "--out", output)
    result = run_json(scripts[1], "--input", output, "--case-dir", case)
    (finding,) = result["findings"]
    assert finding["financial_impact"] == "35.00"
    finding["hypothesis_ids"] = ["H-1"]
    item = tmp_path / "finding.json"
    item.write_text(json.dumps(finding), encoding="utf-8")
    run_json(scripts[0], "upsert-finding", "--case-dir", case, "--json-file", item)
    run_json(scripts[0], "report", "--case-dir", case, "--xlsx")
    assert run_json(scripts[2], "--case-dir", case, "--strict-evidence")["passed"]


def test_founder_queue_consolidates_and_reassesses_operational_incidents(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run_json(script: str, *args: str | Path) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    def review_row(incident_type: str, scenario: str, value: str, **fields: str) -> dict[str, str]:
        return {
            "entity_id": "COMP-A", "incident_type": incident_type, "incident_id": "ITEM-1",
            "scenario": scenario, "claimed_value": value, "decision_date": "2026-04-20", **fields,
        }

    def proof_row(review: dict[str, str], value: str, day: str = "2026-04-09") -> dict[str, str]:
        return {**review, "supported_value": value, "proof_date": day, "document_ref": "Independent record"}

    lease = review_row("lease", "lease_authority", "approved")
    fuel = review_row("fuel_event", "fuel_vehicle", "FLEET-A")
    repair = review_row("repair", "repair_rate", "1100", unit="job excluding GST", currency="INR")
    payroll = review_row("payroll_period", "payroll_hours", "10", unit="overtime hours")
    charging = review_row("charge_session", "charging_vehicle", "TEMP-UNIT")
    review_rows = _csv(tmp_path / "reviews.csv", [lease, fuel, repair, payroll, charging])
    proof = _csv(tmp_path / "proof.csv", [
        proof_row(fuel, "FLEET-B"), proof_row(repair, "850"), proof_row(payroll, "8"),
        proof_row(charging, "TEMP-UNIT"), proof_row(lease, "approved", "2026-04-11"),
    ])
    invoice = _csv(tmp_path / "lines.csv", [{
        "invoice_id": "INV-1", "po_id": "PO-1", "item_code": "REPAIR", "qty": "1", "unit_price": "1100",
        "tax_amount": "0", "line_total": "1100", "currency": "INR",
    }])
    rates = _csv(tmp_path / "orders.csv", [{
        "po_id": "PO-1", "item_code": "REPAIR", "qty": "1", "unit_price": "850", "currency": "INR",
    }])
    index = _csv(tmp_path / "links.csv", [
        {**repair, "function": "Procurement", "flow": "Payables", "check_kind": "rate_overbilling",
         "citation_file": "lines.csv", "citation_row": "2", "link_basis": "shared_approval", "link_ref": "PRIVATE-APPROVER"},
        {**fuel, "function": "Operations", "flow": "Payables", "check_kind": "fuel_vehicle",
         "citation_file": "reviews.csv", "citation_row": "3", "link_basis": "shared_approval", "link_ref": "PRIVATE-APPROVER"},
    ])
    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "founder-review", "--title", "Synthetic review",
             "--concern", "Upcoming commitments", "--period", "2026-04", "--business", "Synthetic operator",
             "--objective", "Verify commitments and related payouts", "--authorized-root", tmp_path)
    for path, owner in ((review_rows, "Requestors"), (proof, "Independent verifier"), (invoice, "Buyers"),
                        (rates, "Contracts"), (index, "Case reviewer")):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", "independent_operational" if path == proof else "internal_accounting")
    run_json("case_manager.py", "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "Check the basis for upcoming commitments and payouts",
             "--alternative", "Approved changes", "--required-evidence", "Independent operational records", "--status", "supported")

    def operational(as_of: str) -> tuple[Path, dict[str, Any]]:
        path = case / "working" / f"operations-{as_of}.json"
        return path, _check("operational-review", "--reviews", review_rows, "--operational-proof", proof,
                            "--as-of-date", as_of, "--case-dir", case, "--out", path)

    ops, results = operational("2026-04-10")
    statuses = {f["kind"]: f["status"] for f in results["findings"]}
    assert statuses == {
        "lease_authority": "insufficient_evidence", "fuel_vehicle": "verified_discrepancy",
        "repair_rate": "verified_discrepancy", "payroll_hours": "verified_discrepancy",
    }
    assert [r["check_kind"] for r in results["cleared_reviews"]] == ["charging_vehicle"]
    finance = case / "working" / "finance.json"
    _check("discrepancies", "--invoice-lines", invoice, "--po-lines", rates, "--case-dir", case, "--out", finance)
    unlinked = run_json("triage.py", "--input", ops, "--input", finance)
    conflicting_index = _csv(tmp_path / "conflicting-links.csv", [
        {**repair, "function": "Procurement", "flow": "Payables", "check_kind": "rate_overbilling",
         "citation_file": "lines.csv", "citation_row": "2"},
        {**fuel, "function": "Operations", "flow": "Payables", "check_kind": "fuel_vehicle",
         "citation_file": "reviews.csv", "citation_row": "3", "incident_id": "OTHER"},
    ])
    for optional_index in (tmp_path / "missing-index.csv", conflicting_index):
        partial = run_json("triage.py", "--input", ops, "--input", finance, "--incident-links", optional_index)
        assert partial["substantive_count"] == unlinked["substantive_count"]
        assert [f for f in partial["findings"] if f["check_kind"] != "incident_links_unavailable"] == unlinked["findings"]
        gap, = [f for f in partial["findings"] if f["check_kind"] == "incident_links_unavailable"]
        assert gap["status"] == "insufficient_evidence" and gap["coverage_gap"]
    triaged = run_json("triage.py", "--input", ops, "--input", finance, "--incident-links", index, "--case-dir", case)
    for finding in triaged["findings"]:
        if finding["status"] != "insufficient_evidence":
            item = tmp_path / "finding.json"
            finding["hypothesis_ids"] = ["H-1"]
            item.write_text(json.dumps(finding), encoding="utf-8")
            run_json("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", item)

    result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    report = Path(result["report_path"])
    markdown = report.read_text(encoding="utf-8")
    overview = markdown.split("<details>", 1)[0]
    assert "4 open incidents from 5 findings" in overview, (overview, [f["check_kind"] for f in triaged["findings"]])
    assert "Procurement · Payables" in overview and "Payroll · Payroll payouts" in overview
    assert "Shared approval record" in overview and "```mermaid" in overview
    assert "PRIVATE-APPROVER" not in overview
    assert "Intent remains undetermined." in overview
    assert run_json("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]

    report.write_text(markdown.replace("4 open incidents", "5 open incidents"), encoding="utf-8")
    rejected = _run("review_report.py", "--case-dir", case, "--strict-evidence")
    assert rejected.returncode != 0 and "founder_overview_drift" in rejected.stdout

    same_day_gap = case / "working" / "same-day-gap.json"
    _check("operational-review", "--reviews", review_rows, "--as-of-date", "2026-04-11", "--case-dir", case,
           "--out", same_day_gap)
    run_json("triage.py", "--input", same_day_gap, "--case-dir", case)
    updated, _ = operational("2026-04-11")
    run_json("triage.py", "--input", updated, "--case-dir", case)
    run_json("triage.py", "--input", ops, "--case-dir", case)
    run_json("triage.py", "--input", same_day_gap, "--case-dir", case)
    result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(result["report_path"]).read_text(encoding="utf-8")
    assert "3 open incidents from 4 findings" in markdown
    assert "Resolved from supporting records on 2026-04-11" in markdown
    assert "Shared approval record" in markdown.split("<details>", 1)[0]
    assert run_json("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]


def test_paid_assets_usage_and_critical_payables_reach_one_report(tmp_path: Path) -> None:
    case = tmp_path / "case"
    entity = {"entity_id": "CO-A"}
    current = {**entity, "snapshot_date": "2026-04-15"}
    assets = _csv(tmp_path / "assets.csv", [
        {**current, "asset_id": asset_id, "asset_state": state, "in_service_since": commissioned}
        for asset_id, state, commissioned in (
            ("A1", "in_service", "2025-12-01"), ("A2", "standby", ""),
            ("A3", "in_service", "2025-12-01"), ("A4", "in_service", "2026-04-01"),
        )
    ])
    purchases = _csv(tmp_path / "settled.csv", [
        {**entity, "acquisition_id": "AC1", "asset_id": "A1", "settled_date": "2025-12-01"},
        {**entity, "acquisition_id": "AC2", "asset_id": "", "settled_date": "2026-04-01"},
        {"entity_id": "CO-B", "acquisition_id": "AC1", "asset_id": "A1", "settled_date": "2026-04-01"},
    ])
    window = {**entity, "window_start": "2026-01-01", "window_end": "2026-04-15", "activity_count": "0"}
    usage = _csv(tmp_path / "usage.csv", [
        {**window, "asset_id": "A1", "coverage_complete": "true"},
        {**window, "asset_id": "A2", "coverage_complete": "true"},
        {**window, "asset_id": "A3", "coverage_complete": "false"},
        {**window, "asset_id": "A4", "coverage_complete": "true"},
    ])
    ap = _csv(tmp_path / "payables.csv", [
        {**current, "payable_id": "AP1", "open_balance": "0.001", "currency": "KWD", "due_date": "2026-04-28"},
        {**current, "payable_id": "AP2", "open_balance": "200000", "currency": "INR", "due_date": "2026-04-01"},
    ])
    terms = _csv(tmp_path / "terms.csv", [
        {**entity, "payable_id": "AP1", "confirmed_date": "2026-04-13", "settle_by": "2026-04-19",
         "continuity_impact": "service_suspension", "payment_lead_days": "2"},
    ])

    def run_json(script: str, *args: str | Path) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "asset-review", "--title", "Asset and continuity review",
             "--concern", "Check settled equipment purchases and essential payments", "--period", "2026-04",
             "--business", "Synthetic operator", "--objective", "Assess assets and operating deadlines", "--authorized-root", tmp_path)
    for path, owner, source_type in (
        (assets, "Asset custodian", "independent_operational"),
        (purchases, "Finance", "internal_accounting"),
        (usage, "Fleet dispatch", "independent_operational"),
        (ap, "Payables", "internal_accounting"),
        (terms, "Facilities", "independent_operational"),
    ):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", source_type)
    output = case / "working" / "asset-continuity.json"
    result = _check("asset-continuity", "--case-dir", case, "--out", output,
                    "--asset-purchases", purchases, "--asset-register", assets, "--asset-usage", usage,
                    "--open-payables", ap, "--operating-dependencies", terms, "--as-of-date", "2026-04-15")
    findings = result["findings"]
    assert [f["incident"]["entity_id"] for f in findings if f["kind"] == "paid_asset_register_link"] == ["CO-A", "CO-B"]
    assert {i["asset_id"]: i["usage_assessment"] for i in result["asset_inventory"]} == {
        "A1": "idle_candidate", "A2": "declared_exception", "A3": "usage_unverified", "A4": "recently_in_service",
    }
    assert result["asset_inventory"][0]["linked_settled_acquisitions"] == 1
    (operating,) = [f for f in findings if f["kind"] == "critical_payable_clearance"]
    assert operating["decision"]["due_date"] == "2026-04-17"
    assert operating["decision"]["open_balance"] == "0.001"
    assert "excess_amount" not in operating
    triaged = run_json("triage.py", "--input", output, "--case-dir", case)
    assert triaged["substantive_count"] == 1
    report_result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(report_result["report_path"]).read_text(encoding="utf-8")
    overview = markdown.split("<details>", 1)[0]
    assert "Issue 1 · Confirm settlement for a critical payable" in overview
    assert "Act by 2026-04-17" in overview and "Service could be suspended" in overview
    assert "Open balance KWD 0.001" in overview and "200,000" not in overview
    assert "Review an idle operating asset" in overview
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    payroll = tmp_path / "payroll-followup.json"
    payroll.write_text(json.dumps({
        "id": "F-900", "check_kind": "payroll_eligibility", "title": "Verify eligibility for this payout",
        "status": "insufficient_evidence", "evidence_confidence": "low", "summary": "Payroll cutoff needs an eligibility check.",
        "alternative_explanations": ["The payout may be an approved settlement."],
        "incident": {**entity, "incident_type": "payroll", "incident_id": "PY1", "function": "Payroll", "flow": "Payroll payouts"},
        "decision": {"as_of": "2026-04-15", "due_date": "2026-04-16", "owner_role": "HR reviewer"},
    }), encoding="utf-8")
    run_json("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", payroll)
    focus = next(f["id"] for f in triaged["findings"] if f["check_kind"] == "paid_asset_register_link")
    focused = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx", "--queue-limit", "3", "--focus-finding", focus)
    report = Path(focused["report_path"])
    overview = report.read_text(encoding="utf-8").split("<details>", 1)[0]
    assert "Showing 3 incidents" in overview
    assert "Issue 1 · Verify eligibility for this payout" in overview
    assert "Issue 2 · Confirm settlement for a critical payable" in overview
    assert f"Issue 3 · Locate the paid asset.** Needs evidence. Verify the asset tag, receiving record and register entry. ({focus})" in overview
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    outside = case / "working" / "outside-lookahead.json"
    _check("asset-continuity", "--case-dir", case, "--out", outside,
           "--open-payables", ap, "--operating-dependencies", terms, "--as-of-date", "2026-04-15", "--horizon-days", "0")
    run_json("triage.py", "--input", outside, "--case-dir", case)
    deferred = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(deferred["report_path"]).read_text(encoding="utf-8")
    assert "Confirm settlement for a critical payable" not in markdown.split("<details>", 1)[0]
    assert "Outside the current lookahead on 2026-04-15" in markdown
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    closed_ap = _csv(tmp_path / "closed-ap.csv", [
        {**current, "snapshot_date": "2026-04-16", "payable_id": "AP1", "open_balance": "0", "currency": "INR"},
    ])
    closed_terms = _csv(tmp_path / "closed-terms.csv", [
        {**entity, "payable_id": "AP1", "confirmed_date": "2026-04-16", "continuity_impact": "service_suspension",
         "settlement_ref": "ACK-1", "settled_date": "2026-04-16"},
    ])
    for path, owner, source_type in (
        (closed_ap, "Payables", "internal_accounting"), (closed_terms, "Facilities", "independent_operational"),
    ):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", source_type)
    closed = case / "working" / "closed-continuity.json"
    _check("asset-continuity", "--case-dir", case, "--out", closed,
           "--open-payables", closed_ap, "--operating-dependencies", closed_terms, "--as-of-date", "2026-04-16")
    run_json("triage.py", "--input", closed, "--case-dir", case)
    run_json("triage.py", "--input", output, "--case-dir", case)
    report_result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(report_result["report_path"]).read_text(encoding="utf-8")
    assert "Confirm settlement for a critical payable" not in markdown.split("<details>", 1)[0]
    assert "Resolved from supporting records on 2026-04-16" in markdown
    assert run_json("review_report.py", "--case-dir", case)["passed"]


def test_asset_continuity_windows_use_profile_and_allow_case_override(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    created = _run("profile_manager.py", "init", "--profile-dir", profile, "--company", "Synthetic operator", "--currency", "INR")
    assert created.returncode == 0, created.stderr
    config = tmp_path / "thresholds.json"
    config.write_text('{"asset_idle_days": 30, "critical_payable_horizon_days": 21}', encoding="utf-8")
    configured = _run("profile_manager.py", "set-thresholds", "--profile-dir", profile, "--thresholds-json", config)
    assert configured.returncode == 0, configured.stderr
    register = _csv(tmp_path / "assets.csv", [
        {"entity_id": "A", "asset_id": "1", "asset_state": "standby", "snapshot_date": "2026-04-15"},
    ])
    args = ("asset-continuity", "--asset-register", register, "--as-of-date", "2026-04-15")
    assert _check(*args)["parameters"] == {"as_of": "2026-04-15", "idle_days": 90, "horizon_days": 14}
    assert _check(*args, "--profile-dir", profile)["parameters"] == {
        "as_of": "2026-04-15", "idle_days": 30, "horizon_days": 21,
    }
    assert _check(*args, "--profile-dir", profile, "--horizon-days", "0")["parameters"]["horizon_days"] == 0
    config.write_text('{"asset_idle_days": 1.5}', encoding="utf-8")
    rejected = _run("profile_manager.py", "set-thresholds", "--profile-dir", profile, "--thresholds-json", config)
    assert rejected.returncode != 0 and "a whole number" in rejected.stderr
    assert _check(*args, "--profile-dir", profile)["parameters"]["idle_days"] == 30


def test_case_taskboard_keeps_blockers_dependencies_and_outcomes(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run_json(script: str, *args: str | Path, wanted: int = 0) -> dict[str, Any]:
        result = _run(script, *args)
        assert result.returncode == wanted, result.stderr or result.stdout
        response = json.loads(result.stdout if script == "review_report.py" or wanted == 0 else result.stderr)
        assert isinstance(response, dict)
        return response

    def cm(command: str, *args: str, wanted: int = 0) -> dict[str, Any]:
        return run_json("case_manager.py", command, "--case-dir", case, *args, wanted=wanted)

    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "taskboard", "--title", "Review delivery",
             "--concern", "Receipt needed", "--period", "2026-04", "--business", "Synthetic buyer",
             "--objective", "Join receiving evidence", "--authorized-root", tmp_path)
    request = cm("record-input", "--kind", "request", "--text", "Check whether the paid equipment arrived.")
    assert any(g["kind"] == "untracked_request" for g in cm("check-gaps", "--json")["gaps"])
    cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "blocked",
       "--request-ref", request["id"], "--blocker", "Await receiving log from the warehouse.")
    cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "pending", "--depends-on", "T-1")
    cm("upsert-task", "--id", "T-3", "--title", "Check vendor age", "--status", "pending")
    assert "requires --blocker" in cm("upsert-task", "--id", "T-4", "--title", "Wait for approval", "--status", "blocked", wanted=2)["error"]
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "pending", "--depends-on", "T-2")
    resumed = cm("resume", "--json")
    assert [t["id"] for t in resumed["ready_tasks"]] == ["T-3"]
    assert [t["unmet_dependencies"] for t in resumed["waiting_on_tasks"]] == [["T-1"], ["T-2"]]
    assert any(g["kind"] == "blocked_task" for g in cm("check-gaps", "--json")["gaps"])
    assert "waiting for: T-1" in cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done", wanted=2)["error"]
    assert "cycle" in cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "pending",
                         "--depends-on", "T-2", wanted=2)["error"]

    register = _csv(tmp_path / "task-assets.csv", [
        {"entity_id": "A", "asset_id": "1", "asset_state": "standby", "snapshot_date": "2026-04-15"},
    ])
    run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", register,
             "--source-owner", "Asset custodian", "--period", "2026-04", "--independence", "internal_accounting")
    output = case / "working" / "task-check.json"
    verify_args = ("asset-continuity", "--asset-register", register, "--as-of-date", "2026-04-15", "--case-dir", case, "--out", output)
    assert "Unknown task ID" in run_json("verify_checks.py", *verify_args, "--task-id", "T-404", wanted=2)["error"]
    assert not output.exists()
    started = cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "in_progress")
    assert started["depends_on"] == ["T-1"] and started["status"] == "in_progress"
    run_json("verify_checks.py", *verify_args, "--task-id", "T-2")
    run_json("triage.py", "--input", output, "--case-dir", case, "--task-id", "T-2")
    assert output.exists()
    cm("log", "--task-id", "T-1", "--action", "evidence_request", "--summary", "Requested the dated receiving log.")
    actions = cm("resume", "--json")["recent_journal"]
    assert {(a["action"], a["task_id"]) for a in actions if a.get("task_id")} >= {
        ("verify_asset-continuity", "T-2"), ("triage", "T-2"), ("evidence_request", "T-1"),
    }

    report = cm("report", "--xlsx")
    markdown = Path(report["report_path"]).read_text(encoding="utf-8")
    assert "Await receiving log" in markdown and "| T-2 | in_progress | Verify delivery | - | T-1 | T-1 |" in markdown
    assert any(g["gap_kind"] == "blocked_task" for g in run_json("review_report.py", "--case-dir", case, wanted=1)["errors"])
    assert run_json("review_report.py", "--case-dir", case, "--allow-open-tasks")["passed"]

    completed = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Receipt received.")
    assert completed["request_ref"] == request["id"] and completed["outcome"] == "Receipt received."
    assert completed["newly_ready_task_ids"] == ["T-2"]
    assert [t["id"] for t in cm("resume", "--json")["ready_tasks"]] == ["T-2", "T-3"]
    stale = run_json("review_report.py", "--case-dir", case, "--allow-open-tasks", wanted=1)["errors"]
    assert {"taskboard_report_drift", "taskboard_xlsx_drift"} <= {entry["kind"] for entry in stale}
    cm("report")
    stale = run_json("review_report.py", "--case-dir", case, "--allow-open-tasks", wanted=1)["errors"]
    assert {entry["kind"] for entry in stale} == {"taskboard_xlsx_drift"}
    cm("report", "--xlsx")
    assert run_json("review_report.py", "--case-dir", case, "--allow-open-tasks")["passed"]
    completed_check = cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done")
    assert completed_check["depends_on"] == ["T-1"]
    cm("upsert-task", "--id", "T-3", "--title", "Check vendor age", "--status", "done")
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "done")
    assert cm("check-gaps", "--json")["ready_for_checkpoint"]

    revised = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Receipt date corrected.")
    assert revised["requeued_task_ids"] == ["T-2", "T-4"]
    assert revised["newly_ready_task_ids"] == ["T-2"]
    assert cm("resume", "--json")["waiting_on_tasks"][0]["id"] == "T-4"
    cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done")
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "done")
    reopened = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "blocked",
                  "--blocker", "A revised receiving log is needed.")
    assert reopened["requeued_task_ids"] == ["T-2", "T-4"]
    assert cm("resume", "--json")["waiting_on_tasks"][0]["status"] == "pending"
    cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Revised log received.")
    assert [task["id"] for task in cm("resume", "--json")["ready_tasks"]] == ["T-2"]
    assert not cm("check-gaps", "--json")["ready_for_checkpoint"]


def test_missing_payment_export_keeps_standalone_checks_useful(tmp_path: Path) -> None:
    vendors = _csv(tmp_path / "vendors.csv", [
        {"vendor_id": "V1", "vendor_name": "First Supplier", "bank_account": "123456789", "ifsc": "invalid"},
        {"vendor_id": "V2", "vendor_name": "Second Supplier", "bank_account": "123456789"},
    ])
    vendor_review = _check("vendors", "--vendors", vendors, "--jurisdiction", "IN")
    findings = {item["kind"]: item for item in vendor_review["findings"]}
    shared = findings["shared_beneficiary_or_tax_id"]
    assert "invalid_vendor_ifsc" in findings
    assert shared["status"] == "unexplained_anomaly"
    assert shared["excess_amount"] is None and shared["currency"] is None
    assert "vendor_payments_missing" in {item["kind"] for item in vendor_review["coverage_limitations"]}

    invoices = _csv(tmp_path / "invoices.csv", [
        {"invoice_id": "INV-1", "vendor_id": "V1", "currency": "INR", "date": "2026-04-01", "amount": "100"},
    ])
    invoice_review = _check("match", "--invoices", invoices)
    assert invoice_review["findings"] == []
    assert [gap["kind"] for gap in invoice_review["coverage_limitations"]] == ["missing_payments"]
    payments = _csv(tmp_path / "payments.csv", [
        {"payment_id": "P1", "invoice_ref": "INV-1", "vendor_id": "V1", "currency": "INR",
         "date": "2026-04-02", "amount": "100", "bank_account": "123456789"},
    ])
    payment_review = _check("match", "--payments", payments)
    assert payment_review["findings"] == []
    assert [gap["kind"] for gap in payment_review["coverage_limitations"]] == ["missing_invoices"]
    assert _check("match", "--invoices", invoices, "--payments", payments)["input_summary"]["matched_exact"] == 1
