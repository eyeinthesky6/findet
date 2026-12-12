from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import unittest
from decimal import Decimal
from pathlib import Path

try:
    import pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("The bank register workflow tests use pytest fixtures.") from exc

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


def _csv(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=sorted({key for row in rows for key in row}))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _run(script: str, *args: str | Path, expected: int = 0) -> dict:
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(_SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8",
    )
    assert result.returncode == expected, result.stdout or result.stderr
    return json.loads(result.stdout or result.stderr)


def _posted(account: str, ref: str, day: str, amount: str, **evidence: str) -> dict[str, str]:
    return {"entity_id": "CO", "bank_account_id": account, "currency": "INR",
            "movement_id": ref, "date": day, "amount": amount, **evidence}


def test_register_feeds_forecast_and_bills_with_provenance(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run(script: str, *args: str | Path, expected: int = 0) -> dict:
        return _run(script, *args, "--case-dir", case, expected=expected)

    run("case_manager.py", "init", "--case-id", "register", "--title", "Synthetic bank review",
        "--concern", "Explain cash, bills and renewals", "--period", "2026-02 through 2026-05",
        "--business", "Synthetic", "--objective", "Verify exact linked amounts", "--authorized-root", tmp_path)
    owners = _csv(tmp_path / "owners.csv", [
        {"entity_id": "CO", "bank_account_id": account, "account_type": kind}
        for account, kind in [("A", "bank"), ("B", "bank"), ("C", "card")]
    ])
    feb_rows = [_posted("A", "PHONE", "2026-02-03", "-500", payee="Phone"),
                _posted("A", "SUB1", "2026-02-05", "-300", recurring_key="mandate-01", payee="Cloud")]
    statements = [
        ("a-feb", "A", "2026-02-01", "2026-02-28", "20000", "19200", feb_rows),
        ("a-feb-copy", "A", "2026-02-01", "2026-02-28", "20000", "19200", feb_rows),
        ("a-mar", "A", "2026-03-01", "2026-03-31", "19200", "9750", [
            _posted("A", "T-A", "2026-03-02", "-10000", transfer_ref="T"),
            _posted("A", "INC", "2026-03-03", "2000"),
            _posted("A", "SUB2", "2026-03-05", "-300", recurring_key="mandate-01", payee="Cloud"),
            _posted("A", "CARD-PAY", "2026-03-20", "-1000", transfer_ref="CP"),
            _posted("A", "FEE", "2026-03-30", "-150", payee="Bank", fee_code="service fee", fee_basis="tax-inclusive per billed unit"),
        ]),
        ("a-apr", "A", "2026-04-01", "2026-04-30", "9750", "9490", [
            _posted("A", "SUB3", "2026-04-05", "-300", recurring_key="mandate-01", payee="Cloud"),
            _posted("A", "REF40", "2026-04-08", "40", movement_kind="bill_overcharge_refund",
                    return_ref="PHONE-BILL", reverses_movement_id="PHONE"),
        ]),
        ("a-may", "A", "2026-05-01", "2026-05-31", "9490", "9390", [
            _posted("A", "SUB4", "2026-05-05", "-100", recurring_key="mandate-01", payee="Cloud"),
        ]),
        ("b-through-may", "B", "2026-02-01", "2026-05-31", "0", "10000", [_posted("B", "T-B", "2026-03-03", "10000", transfer_ref="T")]),
        ("c-through-may", "C", "2026-02-01", "2026-05-31", "-150", "0", [
            _posted("C", "SHOP", "2026-03-04", "-850"),
            _posted("C", "CARD-CR", "2026-03-20", "1000", transfer_ref="CP"),
        ]),
    ]
    paths: list[str | Path] = []
    controls = []
    for name, account, start, end, opening, closing, rows in statements:
        path = _csv(tmp_path / f"{name}.csv", rows)
        assert Decimal(opening) + sum(Decimal(row["amount"]) for row in rows) == Decimal(closing)
        paths.extend(("--bank-statements", path))
        controls.append({"entity_id": "CO", "bank_account_id": account, "currency": "INR", "statement_file": path.name,
                         "period_from": start, "period_through": end, "opening_balance": opening, "closing_balance": closing})
    control = _csv(tmp_path / "controls.csv", controls)
    register = case / "working" / "cash-register.json"
    register_flags: list[str | Path] = [
        "--owned-accounts", owners, "--statement-controls", control, "--positive-means", "inflow", "--as-of-date", "2026-05-31",
    ]
    registered_statement = Path(paths[1])
    run("case_manager.py", "add-evidence", "--file", registered_statement, "--source-owner", "Bank",
        "--period", "2026-02", "--independence", "independent_financial")
    post = run("verify_checks.py", "bank-register", *paths, *register_flags, "--out", register)
    cash = post["cash_register_review"]
    assert (cash["posted_movements"], cash["paired_transfers"], cash["paired_card_payments"]) == (13, 1, 1)
    assert (cash["verified_statements"], cash["unresolved_movements"]) == (7, 0)
    assert post["coverage_limitations"] == []
    assert cash["by_currency"]["INR"]["observed_outflows"] == "2500.00"
    assert cash["bank_closing_by_currency"] == {"INR": "19390.00"}
    assert cash["bank_accounts_by_currency"] == {"INR": ["A", "B"]}
    projected = run("verify_checks.py", "cfo-cashflow", "--cash-register", register, "--out", "working/forecast.json")
    assert projected["parameters"]["opening_cash"] == "19390.00"
    forecast = projected["input_summary"]
    assert forecast["opening_cash_basis"] == "case_bank_register"
    assert forecast["opening_cash_bank_accounts"] == ["A", "B"]
    assert forecast["currency_summary"]["INR"]["total_inflows"] == "2040.00"
    assert forecast["currency_summary"]["INR"]["total_outflows"] == "2650.00"
    cfo_args = ("--company-id", "synthetic", "--entity", "CO", "--period", "2026-05", "--currency", "INR")
    cash_brief = run("cfo_brief.py", *cfo_args, "--bank-register", register, "--cashflow-json", case / "working" / "forecast.json")
    assert cash_brief["kpis"]["cash_balance"] == "19390.00"
    assert cash_brief["kpis"]["trust"]["cash"] == "verified"
    unrecorded = tmp_path / "unrecorded-register.json"
    unrecorded.write_bytes(register.read_bytes())
    blocked = run("cfo_brief.py", *cfo_args, "--bank-register", unrecorded, expected=2)
    assert "latest saved bank-register" in blocked["error"]
    original_bytes = registered_statement.read_bytes()
    try:
        registered_statement.write_bytes(original_bytes + b"\n")
        stale = run("cfo_brief.py", *cfo_args, "--bank-register", register, expected=2)
        assert "registered source" in stale["error"]
    finally:
        registered_statement.write_bytes(original_bytes)

    def line(bill: str, movement: str, line_id: str, day: str, payee: str, charge: str, amount: str) -> dict[str, str]:
        return {**_posted("A", movement, day, amount), "bill_id": bill, "line_id": line_id, "bill_date": day,
                "payee": payee, "charge_code": charge, "basis": "tax-inclusive per billed unit",
                "quantity": "1", "billed_amount": amount}

    bills = _csv(tmp_path / "bills.csv", [
        line("PHONE-BILL", "PHONE", "BASE", "2026-02-03", "Phone", "base plan", "400"),
        line("PHONE-BILL", "PHONE", "ADD", "2026-02-03", "Phone", "unentitled add-on", "100"),
        line("CLOUD-MAY", "SUB4", "SEATS", "2026-05-05", "Cloud", "monthly plan", "100"),
    ])
    rates = _csv(tmp_path / "rates.csv", [
        {"entity_id": "CO", "currency": "INR", "payee": payee, "charge_code": charge, "basis": "tax-inclusive per billed unit",
         "effective_from": "2026-01-01", "effective_through": "2026-06-30", "unit_rate": amount, "terms_ref": "terms p.1"}
        for payee, charge, amount in [("Phone", "base plan", "400"), ("Phone", "unentitled add-on", "0"),
                                      ("Bank", "service fee", "100"), ("Cloud", "monthly plan", "100")]
    ])
    renewals = _csv(tmp_path / "renewals.csv", [
        {"entity_id": "CO", "currency": "INR", "recurring_key": "mandate-01", "decision": "downgrade",
         "renewal_date": "2026-05-05", "usage_ref": "seat report", "terms_ref": "quote and agreed change",
         "one_off_cost": "50", "monthly_replacement": "100", "change_effective_date": "2026-05-01",
         "after_movement_id": "SUB4", "after_bank_account_id": "A", "after_bill_ref": "CLOUD-MAY"},
    ])
    review = run("verify_checks.py", "bank-review", "--cash-register", register, "--bill-lines", bills,
                 "--rates", rates, "--renewals", renewals, "--out", "working/bank-review.json")
    by_bill = {row["bill_id"]: row for row in review["bill_review"]}
    assert by_bill["PHONE-BILL"]["claim_candidate_amount"] == "60.00"
    assert by_bill["PHONE-BILL"]["linked_refund_amount"] == "40.00"
    assert "INR 60.00" in by_bill["PHONE-BILL"]["claim_draft"]
    assert by_bill["fee/A/FEE"]["claim_candidate_amount"] == "50.00"
    assert review["recurring_inventory"][0]["estimated_first_year_savings_amount"] == "2350.00"
    assert review["recurring_inventory"][0]["observed_monthly_reduction_amount"] == "200.00"
    assert review["recurring_inventory"][0]["merchant"] == "Cloud"
    assert "payment for Cloud" in review["recurring_inventory"][0]["action"]
    assert review["coverage_limitations"] == []
    report = Path(run("case_manager.py", "report", "--xlsx")["report_path"]).read_text(encoding="utf-8")
    assert "1 own-account transfers and 1 card payments linked" in report
    assert "Ask the provider to review 60.00 INR" in report
    brief = case / "working" / "brief.md"
    brief.write_text("Candidates are INR 60.00 and INR 50.00. Estimated first-year savings are INR 2,350.00. "
                     "The linked next bill shows INR 200.00 less.", encoding="utf-8")
    assert run("review_report.py", "--strict-evidence", "--summary-file", brief)["passed"]

    superseded = case / "working" / "register-new.json"
    run("verify_checks.py", "bank-register", *paths, *register_flags, "--out", superseded)
    failure = run("review_report.py", "--strict-evidence", expected=1)
    assert sum(issue["kind"] == "cash_register_consumer_stale" for issue in failure["errors"]) == 2


def test_register_keeps_a_real_inflow_and_reports_unverified_transfer(tmp_path: Path) -> None:
    bank = _csv(tmp_path / "bank.csv", [
        _posted("A", "REAL", "2026-03-04", "200"), _posted("A", "MISSING", "2026-03-05", "500", transfer_ref="X"),
    ])
    accounts = _csv(tmp_path / "owned.csv", [
        {"entity_id": "CO", "account_type": "bank", "bank_account_id": account} for account in ("A", "B")
    ])
    receipt = tmp_path / "register.json"
    post = _run("verify_checks.py", "bank-register", "--bank-statements", bank, "--owned-accounts", accounts,
                "--as-of-date", "2026-03-31", "--positive-means", "inflow", "--out", receipt)
    assert post["cash_register_review"]["by_currency"]["INR"]["observed_inflows"] == "200.00"
    assert post["cash_register_review"]["by_currency"]["INR"]["unclassified_inflows"] == "500.00"
    forecast = _run("verify_checks.py", "cfo-cashflow", "--cash-register", receipt, "--cash-balance", "700")
    assert forecast["input_summary"]["currency_summary"]["INR"]["total_inflows"] == "700.00"
    assert forecast["input_summary"]["cash_history_status"] == "provisional"
    provisional = _run("verify_checks.py", "cfo-cashflow", "--cash-register", receipt)
    assert provisional["parameters"]["opening_cash"] is None
    assert provisional["input_summary"]["rolling_13_week_forecast"]["INR"][0]["closing_cash"] is None
    assert "opening_cash_basis" not in provisional["input_summary"]


def test_bill_review_requires_distinct_postings_for_duplicate_charge(tmp_path: Path) -> None:
    payment = _posted("A", "D1", "2026-04-02", "-100", payee="Phone", bill_ref="B1")
    repeated = _posted("A", "D2", "2026-04-04", "-100", payee="Phone", bill_ref="B1")
    bank = _csv(tmp_path / "bank.csv", [payment, payment, repeated])
    accounts = _csv(tmp_path / "owner.csv", [{"entity_id": "CO", "bank_account_id": "A", "account_type": "bank"}])
    receipt = tmp_path / "register.json"
    _run("verify_checks.py", "bank-register", "--bank-statements", bank, "--owned-accounts", accounts,
         "--as-of-date", "2026-04-30", "--positive-means", "inflow", "--out", receipt)
    bills = _csv(tmp_path / "bill.csv", [{**payment, "bill_id": "B1", "line_id": "line-1", "bill_date": "2026-04-01",
                                         "charge_code": "plan", "quantity": "1", "basis": "total", "billed_amount": "100"}])
    rates = _csv(tmp_path / "terms.csv", [{"entity_id": "CO", "currency": "INR", "payee": "Phone", "charge_code": "plan",
                                          "basis": "total", "unit_rate": "100", "effective_from": "2026-01-01",
                                          "effective_through": "2026-12-31", "terms_ref": "Phone Plan"}])
    result = _run("verify_checks.py", "bank-review", "--cash-register", receipt, "--bill-lines", bills, "--rates", rates)
    assert result["bill_review"][0]["excess_amount"] == "0.00"
    assert result["duplicate_charge_review"][0]["possible_duplicate_amount"] == "100.00"
    assert result["duplicate_charge_review"][0]["citations"][-1]["row"] == 4


def test_statement_totals_cannot_hide_an_opening_balance_break(tmp_path: Path) -> None:
    march = _csv(tmp_path / "march.csv", [_posted("A", "M", "2026-03-10", "20")])
    april = _csv(tmp_path / "april.csv", [_posted("A", "A", "2026-04-10", "20")])
    accounts = _csv(tmp_path / "owner.csv", [{"entity_id": "CO", "bank_account_id": "A", "account_type": "bank"}])
    controls = _csv(tmp_path / "controls.csv", [
        {"entity_id": "CO", "bank_account_id": "A", "currency": "INR", "statement_file": name, "period_from": start,
         "period_through": end, "opening_balance": opening, "closing_balance": closing}
        for name, start, end, opening, closing in [
            (march.name, "2026-03-01", "2026-03-31", "100", "120"),
            (april.name, "2026-04-01", "2026-04-30", "130", "150"),
        ]
    ])
    result = _run("verify_checks.py", "bank-register", "--bank-statements", march, "--bank-statements", april,
                  "--owned-accounts", accounts, "--statement-controls", controls, "--as-of-date", "2026-04-30",
                  "--positive-means", "inflow")
    assert result["cash_register_review"]["verified_statements"] == 2
    assert result["cash_register_review"]["bank_closing_by_currency"] == {}
    assert [gap["kind"] for gap in result["coverage_limitations"]] == ["cash_register_opening_mismatch"]


@pytest.mark.parametrize("posting_count", [0, "0", None])
def test_inactive_statement_requires_explicit_zero_postings(tmp_path: Path, posting_count: int | str | None) -> None:
    active = _csv(tmp_path / "active.csv", [_posted("A", "M", "2026-04-10", "20")])
    inactive = tmp_path / "inactive.json"
    inactive.write_text("[]", encoding="utf-8")
    accounts = _csv(tmp_path / "owner.csv", [
        {"entity_id": "CO", "bank_account_id": account, "account_type": "bank"} for account in ("A", "B")
    ])
    controls = tmp_path / "controls.json"
    period = {"entity_id": "CO", "currency": "INR", "period_from": "2026-04-01", "period_through": "2026-04-30"}
    controls.write_text(json.dumps([
        {**period, "bank_account_id": "A", "statement_file": active.name,
         "opening_balance": "100", "closing_balance": "120", "posting_count": 1},
        {**period, "bank_account_id": "B", "statement_file": inactive.name,
         "opening_balance": "0.44", "closing_balance": "0.44", "posting_count": posting_count},
    ]), encoding="utf-8")
    result = _run("verify_checks.py", "bank-register", "--bank-statements", active, "--bank-statements", inactive,
                  "--owned-accounts", accounts, "--statement-controls", controls, "--as-of-date", "2026-04-30",
                  "--positive-means", "inflow")
    summary = result["cash_register_review"]
    if posting_count is None:
        assert summary["bank_closing_by_currency"] == {}
        assert summary["verified_statements"] == 1
        assert any(gap["kind"] == "cash_register_statement_control_unusable" for gap in result["coverage_limitations"])
    else:
        assert summary["bank_closing_by_currency"] == {"INR": "120.44"}
        assert summary["verified_statements"] == 2 and not result["coverage_limitations"]


def test_invoice_only_review_tracks_provider_credit_and_excludes_historical_late_cost(tmp_path: Path) -> None:
    scope = {"entity_id": "DEMO", "service_account_id": "PHONE", "currency": "INR", "credits": "0"}
    bills = _csv(tmp_path / "invoices.csv", [
        {**scope, "bill_id": "A", "bill_date": "2026-10-03", "due_date": "2026-10-06",
         "previous_balance": "529.82", "payments": "529.82", "current_charges": "628.82", "amount_due": "628.82",
         "net_charges": "532.90", "tax_amount": "95.92", "amount_after_due": "746.82"},
        {**scope, "bill_id": "B", "bill_date": "2026-11-21", "due_date": "2026-12-06",
         "previous_balance": "102.54", "payments": "438.09", "current_charges": "317.90", "amount_due": "-17.65",
         "net_charges": "269.40", "tax_amount": "48.50"},
        {**scope, "bill_id": "C", "bill_date": "2026-11-24", "due_date": "2026-12-06",
         "previous_balance": "-17.65", "payments": "0", "current_charges": "0", "amount_due": "-20"},
    ])
    result = _run("verify_checks.py", "bank-review", "--invoice-summaries", bills, "--as-of-date", "2026-11-27")
    a, b, c = result["invoice_summary_review"]
    assert result["bank_review_summary"]["register_coverage_checks"] is None
    assert result["bill_review"] == []
    assert a["possible_late_cost_amount"] == "118.00"
    assert b["provider_credit_amount"] == "17.65"
    assert "no payment due" in b["action"]
    assert c["due_difference_amount"] == "-2.35"
    assert c["provider_credit_amount"] is None
    assert {row["kind"] for row in result["coverage_limitations"]} == {"bank_review_invoice_balance_difference"}
    assert all("118" not in item["detail"] for item in result["bank_review_summary"]["priority"])


def test_card_financing_explains_carry_and_distinguishes_waiver_from_claim(tmp_path: Path) -> None:
    cycle = {"entity_id": "DEMO", "service_account_id": "Card", "currency": "INR", "statement_kind": "credit_card",
             "bill_id": "October", "bill_date": "2026-10-29", "due_date": "2026-11-15",
             "period_from": "2026-09-29", "period_through": "2026-10-28", "previous_balance": "1000",
             "payments": "60", "credits": "10", "current_charges": "80", "amount_due": "1010",
             "prior_due_date": "2026-10-16", "prior_minimum_due": "75", "first_payment_received_date": "2026-10-20",
             "card_interest": "35", "card_interest_tax": "6.30", "card_late_fee": "10", "card_late_fee_tax": "1.80"}
    bills = _csv(tmp_path / "card.csv", [cycle, {**cycle, "bill_id": "on due date", "first_payment_received_date": "2026-10-16"},
             {**cycle, "bill_id": "after close", "first_payment_received_date": "2026-10-29"}])
    result = _run("verify_checks.py", "bank-review", "--invoice-summaries", bills, "--as-of-date", "2026-11-27")
    late, on_time, after_close = result["invoice_summary_review"]
    analysis = late["card_financing"]
    assert analysis["interest_with_tax_amount"] == "41.30"
    assert analysis["late_fee_with_tax_amount"] == "11.80"
    assert analysis["previous_bill_less_cycle_payments_and_credits_amount"] == "930.00"
    assert analysis["cycle_payment_shortfall_vs_prior_minimum_amount"] == "15.00"
    assert analysis["first_payment_days_after_prior_due"] == 4
    assert "goodwill waiver" in result["bank_review_summary"]["priority"][0]["detail"]
    assert result["findings"] == []
    assert on_time["card_financing"]["first_payment_days_after_prior_due"] == 0
    assert "card_financing" not in after_close and after_close["state"] == "arithmetic_agrees"
    assert {item["kind"] for item in result["coverage_limitations"]} == {"bank_review_card_financing_unusable"}


@pytest.mark.skipif(importlib.util.find_spec("pdfplumber") is None, reason="PDF text intake requires pdfplumber")
def test_bank_card_pdf_overlay_does_not_double_text(tmp_path: Path) -> None:
    layout = b"BT /F1 12 Tf 40 700 Td (Total Amount Due 19.00) Tj ET"
    stream = b"\n".join([layout, layout])
    obj = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, value in enumerate(obj, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii") + value + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    path = tmp_path / "card.pdf"
    path.write_bytes(pdf)
    result = _run("map_table.py", "inspect", "--input", path)
    extracted = [value for row in result["raw_top_rows"] for value in row["values"]]
    assert extracted.count("Total Amount Due 19.00") == 1


def test_pdf_password_prompt_reused_only_for_one_mapping_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import map_table
    import pdf_access

    inputs = [tmp_path / "month-one.pdf", tmp_path / "month-two.pdf"]
    for path in inputs:
        path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    prompts: list[str] = []
    opened: list[Path] = []
    password = "fixture-only"

    def prompt(message: str) -> str:
        prompts.append(message)
        return password

    def read_pdf(path: Path, pdf_password: str) -> tuple[str, list[tuple[int, list[str]]]]:
        assert pdf_password == password
        opened.append(path)
        return "pdf_tables", [(1, ["Amount"]), (2, ["1.00"])]

    monkeypatch.setattr(pdf_access.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(pdf_access.getpass, "getpass", prompt)
    monkeypatch.setattr(map_table, "_read_pdf_rows", read_pdf)
    output = tmp_path / "mapped.csv"
    args = map_table.build_parser().parse_args([
        "map", "--input", str(inputs[0]), "--input", str(inputs[1]), "--out", str(output),
        "--columns-json", '{"amount":"Amount"}', "--prompt-pdf-password",
    ])
    result = map_table.cmd_map(args)
    assert len(prompts) == 1
    assert opened == inputs
    assert password not in (json.dumps(result) + output.read_text(encoding="utf-8"))
    assert not args.pdf_password
    monkeypatch.setattr(pdf_access.sys.stdin, "isatty", lambda: False)
    with pytest.raises(map_table.FinDataError, match="local terminal is required"):
        map_table.cmd_map(args)
