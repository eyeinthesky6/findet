from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _invoke(tmp_path: Path, command: str, *, extra: tuple[str, ...] = (), **tables: list[dict[str, Any]]) -> subprocess.CompletedProcess[str]:
    args = [sys.executable, "-B", str(SCRIPTS / "verify_checks.py"), command, "--default-currency", "INR", *extra]
    for name, rows in tables.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        args.extend((f"--{name.replace('_', '-')}", str(path)))
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8")


def _check(tmp_path: Path, command: str, *, extra: tuple[str, ...] = (), **tables: list[dict[str, Any]]) -> dict[str, Any]:
    result = _invoke(tmp_path, command, extra=extra, **tables)
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert isinstance(response, dict)
    return response


def test_zero_nrv_is_a_value_but_missing_nrv_is_a_coverage_gap(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", inventory=[
        {"sku": "worthless", "carrying_cost": "8000", "nrv": 0, "net_realizable_value": "9000", "currency": "INR"},
        {"sku": "unvalued", "carrying_cost": "2000", "currency": "INR"},
    ])
    assert {(finding["sku"], finding["excess_amount"]) for finding in result["findings"]} == {("worthless", "8000.00")}
    assert any(gap["kind"] == "inventory_nrv_missing" for gap in result["coverage_limitations"])


def test_us_discovery_connects_sparse_contractor_export_to_w9(tmp_path: Path) -> None:
    payments = tmp_path / "contractors.csv"
    payments.write_text("Contractor,Amount\nExample Services,1250.00\n", encoding="utf-8")
    args = ("--input", str(payments), "--focus", "contractors")
    waiting = _check(tmp_path, "us-discover", extra=args)
    evidence = waiting["evidence_inventory"]["contractor_payments"]
    assert evidence["row_count"] == 1
    assert evidence["sources"] == [{"file": "contractors.csv", "row": "2"}]
    assert waiting["next_check"] is None
    assert "vendor master or W-9" in waiting["critical_question"]

    vendors = tmp_path / "vendors.csv"
    vendors.write_text("Vendor Name,W9 On File\nExample Services,Y\n", encoding="utf-8")
    ready = _check(tmp_path, "us-discover", extra=(*args, "--input", str(vendors)))
    assert ready["next_check"]["check"] == "us-audit contractor payment screen"
    assert ready["critical_question"] is None


def test_us_discovery_keeps_source_provenance_but_rejects_same_input_labels(tmp_path: Path) -> None:
    result = _check(
        tmp_path,
        "us-discover",
        extra=("--default-currency", "USD"),
        input=[
            {"vendor_id": "V-1", "vendor_name": "Synthetic Services", "w9_on_file": "N", "_source_file": "vendors.csv", "_source_row": 2},
            {"vendor_id": "V-1", "vendor_name": "Synthetic Services", "paid_amount": "1250.00", "_source_file": "payments.csv", "_source_row": 7},
        ],
    )
    assert result["mode"] == "discovery_only"
    assert result["evidence_inventory"]["vendor_master_or_w9"]["sources"] == [{"file": "vendors.csv", "row": "2"}]
    contractor = result["recommended_next_checks"][0]
    assert contractor["status"] == "needs_evidence"
    assert contractor["check"] == "us-audit contractor payment screen"
    assert all("verdict" not in item for item in result["recommended_next_checks"])
    assert any("state sales-tax" in limitation for limitation in result["coverage_limitations"])


def test_us_discovery_rejects_two_maps_from_the_same_workbook(tmp_path: Path) -> None:
    payments = tmp_path / "mapped-payments.json"
    vendors = tmp_path / "mapped-w9.json"
    original = tmp_path / "combined.xlsx"
    payments.write_text(json.dumps([
        {"Contractor": "Example Services", "Amount": "1250.00",
         "source_file": f"{original}#Payments", "source_row": 2},
    ]), encoding="utf-8")
    vendor = {"Vendor Name": "Example Services", "W9 On File": "Y", "source_row": 3}
    vendors.write_text(json.dumps([{**vendor, "source_file": "combined.xlsx#Vendor"}]), encoding="utf-8")
    args = ("--input", str(payments), "--input", str(vendors), "--focus", "contractors")
    waiting = _check(tmp_path, "us-discover", extra=args)
    assert waiting["next_check"] is None
    assert waiting["recommended_next_checks"][0]["blocker"] == "independent_source_needed"
    assert "independent" in waiting["critical_question"]
    assert waiting["evidence_inventory"]["vendor_master_or_w9"]["sources"] == [
        {"file": "combined.xlsx#Vendor", "row": "3"},
    ]

    vendors.write_text(json.dumps([{**vendor, "source_file": str(tmp_path / "verified-w9.csv")}]), encoding="utf-8")
    ready = _check(tmp_path, "us-discover", extra=args)
    assert ready["next_check"]["focus"] == "contractors"
    assert ready["critical_question"] is None


def test_uk_and_uae_discovery_route_only_scoped_independent_evidence(tmp_path: Path) -> None:
    for command, country, currency, focus, left, right, question, flags in (
        ("uk-discover", "UK", "GBP", "vat",
         {"evidence_role": "uk_vat_books", "vat_amount": "20.00", "net_amount": "100.00", "side": "output"},
         {"Box 1": "20.00"}, "filed VAT return", ("vat_books", "vat_return")),
        ("uae-discover", "AE", "AED", "payroll",
         {"evidence_role": "uae_payroll_register", "net_pay": "100.00"},
         {"WPS Amount": "100.00"}, "posted WPS transfer", ("payroll_register", "wps_transfers")),
    ):
        scope = {"entity_id": "Co-1", "entity_jurisdiction": country, "currency": currency,
                 "period": "2026-04", "filing_registration_id": "REG-1"}
        row_a = {**scope, **left, "source_file": "first.csv"}
        row_b = {**scope, **right, "source_file": "second.csv"}
        second = tmp_path / "mapped-second.json"
        second.write_text(json.dumps([{**row_b, "entity_jurisdiction": "US"}]), encoding="utf-8")
        bad = tmp_path / "unreadable.json"
        bad.write_text("{", encoding="utf-8")
        args = ("--focus", focus, "--input", str(second), "--input", str(bad))
        missing = _check(tmp_path, command, extra=args, input=[row_a])
        assert missing["next_check"] is None and question in missing["critical_question"]
        assert any(entry["status"] == "could_not_read" for entry in missing["inputs"])
        for rejection, blocker in (
            ({"source_file": "first.csv"}, "independent_source_needed"),
            ({"period": "2026-05"}, "scope_needed"),
            ({"entity_id": ""}, "scope_needed"),
        ):
            second.write_text(json.dumps([{**row_b, **rejection}]), encoding="utf-8")
            result = _check(tmp_path, command, extra=args, input=[row_a])
            candidate = next(item for item in result["recommended_next_checks"] if item["focus"] == focus)
            assert result["next_check"] is None and candidate["blocker"] == blocker

        second.write_text(json.dumps([row_b]), encoding="utf-8")
        ready = _check(tmp_path, command, extra=args, input=[row_a])
        check = command.replace("discover", "audit")
        assert ready["next_check"]["routes"] == [{"command": check, "input_flags": [f"--{flag.replace('_', '-')}" for flag in flags]}]
        column_map = {"Box 1": "box1", "WPS Amount": "wps_amount"}
        mapped_row_b = {column_map.get(header, header): value for header, value in row_b.items()}
        audit = _check(tmp_path, check, extra=("--default-currency", currency), **{flags[0]: [row_a], flags[1]: [mapped_row_b]})
        assert not audit["findings"]
        assert audit["review_status"] == "unvalidated_pending_practitioner_review"


def test_country_discovery_requires_complete_balance_sheet_rows_in_one_scope(tmp_path: Path) -> None:
    scope = {"evidence_role": "balance_sheet", "entity_id": "Entity 1", "currency": "GBP", "period": "2026-04"}
    asset = {**scope, "account_type": "asset", "balance": "100"}
    liability = {**scope, "account_type": "liability", "balance": "-60"}
    equity = {**scope, "account_type": "equity", "balance": "-40"}
    args = ("--focus", "balance-sheet")
    partial = _check(tmp_path, "uk-discover", extra=args, input=[asset, liability, {**equity, "period": "2026-03"}])
    assert partial["next_check"] is None
    complete = _check(tmp_path, "uk-discover", extra=args, input=[asset, liability, equity])
    assert complete["next_check"]["routes"] == [{"command": "controller", "input_flags": ["--balance-sheet"]}]


def test_india_discovery_prepares_local_checks_and_rejects_conflicting_country_fields(tmp_path: Path) -> None:
    scope = {"entity_id": "E", "currency": "INR", "jurisdiction": "IN", "period": "2026-04"}
    books = tmp_path / "mapped-purchases.json"
    portal = tmp_path / "mapped-return.json"
    books.write_text(json.dumps([{**scope, "evidence_role": "india_gst_books", "gstin": "27AABCN1111A1ZE",
                                  "recipient_gstin": "29AABCN1111A1ZA", "invoice_no": "A1", "igst": "18"}]), encoding="utf-8")
    return_row = {**scope, "evidence_role": "india_gstr2b", "recipient_gstin": "29AABCN1111A1ZA", "igst": "18"}
    portal.write_text(json.dumps([{**return_row, "entity_jurisdiction": "GB"}]), encoding="utf-8")
    extra = ("--focus", "gst", "--input", str(books), "--input", str(portal))
    waiting = _check(tmp_path, "in-discover", extra=extra)
    assert waiting["next_check"] is None and "GSTR-2B" in waiting["critical_question"]
    portal.write_text(json.dumps([return_row]), encoding="utf-8")
    ready = _check(tmp_path, "in-discover", extra=extra)
    assert ready["next_check"]["routes"] == [{"command": "gst-itc", "input_flags": ["--books", "--gstr2b"]}]
    assert ready["evidence_inventory"]["india_gstr2b"]["sources"] == [{"file": portal.name, "row": "1"}]
    assert ready["critical_question"] is None


def test_scoped_operational_check_keeps_cross_country_invoice_ids_apart(tmp_path: Path) -> None:
    def run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
        process = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
                                 capture_output=True, text=True, encoding="utf-8")
        assert process.returncode == expected, process.stderr or process.stdout
        response = json.loads(process.stdout or process.stderr)
        assert isinstance(response, dict)
        return response

    case = tmp_path / "case"
    run("case_manager.py", "init", "--case-dir", case, "--case-id", "mixed-group", "--title", "Review group payments",
        "--concern", "Resolve repeated invoice references", "--period", "2026-04", "--business", "Example group",
        "--objective", "Check each legal entity's payments", "--authorized-root", tmp_path)
    row = {"currency": "USD", "period": "2026-04", "invoice_id": "INV-1", "invoice_no": "INV-1", "vendor_id": "V-1",
           "vendor_name": "Example Vendor", "date": "2026-04-04", "amount": "150.00", "record_type": "invoice"}
    us = {**row, "entity_id": "US-1", "jurisdiction": "US"}
    uk = {**row, "entity_id": "UK-1", "jurisdiction": "UK"}
    mixed = tmp_path / "group-invoices.json"
    mixed.write_text(json.dumps([
        {**us, "record_id": "US-I1"}, {**us, "record_id": "US-I2"}, uk,
        {**us, "entity_id": ""}, {**us, "period": "2026-03"},
    ]), encoding="utf-8")
    run("case_manager.py", "add-evidence", "--case-dir", case, "--file", mixed, "--source-owner", "Finance",
        "--period", "2026-04", "--independence", "internal_accounting")

    def scope(entity: str, country: str) -> str:
        return json.dumps({"entity_id": entity, "jurisdiction": country, "currency": "USD", "period": "2026-04"})

    us_out = case / "working" / "us-duplicates.json"
    for entity, country, output, count in (("US-1", "US", us_out, 2), ("UK-1", "UK", "working/uk-duplicates.json", 1)):
        result = run("verify_checks.py", "duplicates", "--case-dir", case, "--input", mixed,
                     "--scope-json", scope(entity, country), "--out", output)
        assert result["scope_state"] == "checked" and result["scope_inputs"][0]["included"] == count
        assert all(finding["review_scope"]["entity_id"] == entity for finding in result["findings"])
        if country == "US":
            assert result["findings"] and result["scope_inputs"][0]["scope_unverified"] == 1
            assert sorted(c["row"] for c in result["findings"][0]["citations"]) == [1, 2]
        else:
            assert not result["findings"]

    result = run("verify_checks.py", "uk-audit", "--case-dir", case, "--vat-books", mixed,
                 "--scope-json", scope("US-1", "US"), expected=2)
    assert "does not apply" in result["error"]
    blocked = run("verify_checks.py", "duplicates", "--case-dir", case, "--input", mixed,
                  "--scope-json", scope("AE-1", "AE"))
    assert blocked["scope_state"] == "blocked" and not blocked["findings"]

    triaged = run("triage.py", "--case-dir", case, "--input", us_out)
    assert triaged["findings"][0]["review_scope"]["entity_id"] == "US-1"
    report = run("case_manager.py", "report", "--case-dir", case)
    text = Path(report["report_path"]).read_text(encoding="utf-8")
    assert "**Review scope:** US-1 / US / USD / 2026-04" in text
    assert "UK-1 / UK / USD / 2026-04 · checked" in text
    assert "AE-1 / AE / USD / 2026-04 · blocked" in text
    assert run("review_report.py", "--case-dir", case, "--markdown-only")["passed"]


def test_india_payment_follow_up_survives_triage_and_reconsiders_the_same_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    scope = {"entity_id": "INDIA-SME", "jurisdiction": "IN", "period": "2026-04", "currency": "INR"}
    case = tmp_path / "case"
    store = tmp_path / "company"

    def run(script: str, *args: str | Path) -> dict[str, Any]:
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0, proc.stderr or proc.stdout
        response = json.loads(proc.stdout)
        assert isinstance(response, dict)
        return response

    run("case_manager.py", "init", "--case-dir", case, "--case-id", "india-april", "--title", "Review April payments",
        "--concern", "Check how suppliers were paid", "--period", scope["period"], "--business", "Small manufacturer",
        "--objective", "Verify supplier approvals", "--authorized-root", tmp_path, "--scope-json", json.dumps(scope),
        "--company-id", "SME", "--store-dir", store)

    def source(name: str, row: dict[str, Any], independence: str) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps([{**scope, **row}]), encoding="utf-8")
        run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", "Finance",
            "--period", scope["period"], "--independence", independence)
        return path

    payment = source("bank.json", {"payment_id": "PAY-17", "amount": "38500", "date": "2026-04-15"}, "independent_financial")
    approvals = source("approvals.json", {"payment_id": "PAY-18"}, "internal_accounting")

    def investigate(*extra: str | Path) -> dict[str, Any]:
        output = case / "working" / "process.json"
        run("verify_checks.py", "process-gaps", "--case-dir", case, "--scope-json", json.dumps(scope),
            "--payments", payment, "--approvals", approvals, "--out", output, *extra)
        run("triage.py", "--case-dir", case, "--input", output)
        findings = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
        matches = [f for f in findings if f["check_kind"] == "process_gap_unapproved_disbursement"]
        assert len(matches) == 1
        response = matches[0]
        assert isinstance(response, dict)
        return response

    first = investigate()
    assert first["gap_type"] == "evidence_incomplete" and first["financial_impact"] is None
    brief_args = ("--company-id", "SME", "--entity", scope["entity_id"], "--period", scope["period"], "--currency", "INR", "--store-dir", store)
    assert "PAY-17" in run("cfo_brief.py", *brief_args)["next_smallest_input"]
    resumed = run("case_manager.py", "resume", "--case-dir", case, "--json")
    assert any("PAY-17" in item["smallest_input"] for item in resumed["continuity_summary"]["open_information_needs"])

    policy = source("confirmed-policy-and-coverage.json", {
        "payment_id": "PAY-17", "policy_status": "pre_payment_required", "approval_records_complete": True,
    }, "independent_operational")
    confirmed = investigate("--approval-evidence", policy)
    assert confirmed["id"] == first["id"]
    assert confirmed["gap_type"] == "policy_not_followed" and confirmed["status"] == "verified_discrepancy"
    assert confirmed["financial_impact"] is None
    assert confirmed["process_exposure"] == {"amount": "38500.00", "currency": "INR"}
    brief = run("cfo_brief.py", *brief_args)
    assert "PAY-17" not in brief["next_smallest_input"]
    assert any(action["title"] == confirmed["title"] and action["impact"] == "Control / review" for action in brief["actions"])
    report = run("case_manager.py", "report", "--case-dir", case)
    assert "Transaction amount under review" in Path(report["report_path"]).read_text(encoding="utf-8")
    assert run("review_report.py", "--case-dir", case, "--markdown-only")["passed"]


def test_overseas_scope_in_rupees_does_not_activate_india_cash_receipt_rules(tmp_path: Path) -> None:
    cash = {"record_id": "R-1", "customer_name": "Customer One", "date": "2026-04-06",
            "currency": "INR", "period": "2026-04", "direction": "inflow", "payment_mode": "cash", "amount": "200000"}
    for country, expected in (("UK", False), ("IN", True)):
        scope = {"entity_id": "Operator", "jurisdiction": country, "currency": "INR", "period": "2026-04"}
        run = _check(tmp_path, "spend-summary", extra=("--scope-json", json.dumps(scope)), input=[{**cash, **scope}])
        assert run["scope_state"] == "checked"
        assert ("sec_269st_cash_receipt_limit_exceeded" in {finding["kind"] for finding in run["findings"]}) is expected


def test_statutory_entry_points_block_explicit_foreign_or_conflicting_inputs(tmp_path: Path) -> None:
    for command, country, currency, table in (
        ("tax-crossfile", "IN", "INR", "sales_register"),
        ("statutory-audit", "IN", "INR", "transactions"),
        ("uk-audit", "UK", "GBP", "vat_books"),
        ("uae-audit", "AE", "AED", "vat_books"),
        ("us-audit", "US", "USD", "vendors"),
    ):
        foreign = "US" if country != "US" else "AE"
        for bad_scope in ({"jurisdiction": foreign}, {"jurisdiction": country, "tax_jurisdiction": foreign}):
            result = _invoke(tmp_path, command, extra=("--default-currency", currency),
                             **{table: [{**bad_scope, "currency": currency}]})
            assert result.returncode == 2 and "foreign or conflicting jurisdiction fields" in result.stderr

    gst_result = _invoke(tmp_path, "gst-itc", books=[{"invoice_no": "I1", "jurisdiction": "GB"}], gstr2b=[])
    assert gst_result.returncode == 2 and "foreign or conflicting jurisdiction fields" in gst_result.stderr


def test_vendor_procurement_forensics_and_cash_rules_respect_country_scope(tmp_path: Path) -> None:
    for country, currency in (("IN", "INR"), ("GB", "GBP"), ("AE", "AED"), ("US", "USD"), ("", "INR")):
        scope = {"jurisdiction": country, "currency": currency, "entity_id": "Company", "period": "2026-04"}
        extra = ("--default-currency", currency)
        vendors = [
            {**scope, "vendor_id": "V1", "vendor_name": "Narmada Logistics Pvt Ltd", "bank_account": "B5",
             "tax_id": "27AABCN1111A1ZE", "gstin": "27AABCN1111A1ZE", "pan": "AAAPA1234A", "ifsc": "NWBKGB2L"},
            {**scope, "vendor_id": "V2", "vendor_name": "Narmada Logistcs Pvt Ltd", "bank_account": "B6",
             "tax_id": "29AABCN1111A1ZA"},
        ]
        payments = [{**scope, "payment_id": "P1", "vendor_id": "V1", "beneficiary_account": "B7",
                     "date": "2026-04-01", "amount": "123.45"}]
        employees = [{**scope, "employee_id": "E1", "pan": "AAAPA1234A"}]
        result = _check(tmp_path, "vendors", extra=extra, vendors=vendors, payments=payments, employees=employees)
        findings = {f["kind"]: f for f in result["findings"]}
        assert findings["beneficiary_account_mismatch"]["excess_amount"] == "123.45"
        india_vendor_kinds = {"invalid_vendor_ifsc", "vendor_gstin_pan_mismatch", "vendor_employee_pan_overlap"}
        assert findings.keys() & india_vendor_kinds == (india_vendor_kinds if country == "IN" else set())

        forensic = _check(tmp_path, "forensics", extra=extra, vendors=[{**vendor, "pan": ""} for vendor in vendors])
        assert any(row["kind"] == "same_pan_interstate_branch_vendor" for row in forensic["lookalikes_filtered"]) == (country == "IN")

        invoices = [
            {**scope, "invoice_id": f"INV-{i}", "vendor_id": f"V{i}", "vendor_name": f"Vendor {i}",
             "pan": "AAAPA1234A", "amount": "600", "date": f"2026-04-0{i}"}
            for i in (1, 2)
        ]
        checks = _check(tmp_path, "completeness", extra=(*extra, "--approval-threshold", "1000"), invoices=invoices)
        assert any(f["kind"] == "possible_approval_threshold_splitting" for f in checks["findings"]) == (country == "IN")

        cash = {**scope, "currency": "INR", "record_id": "R1", "date": "2026-04-06", "amount": "200000",
                "customer_name": "Buyer", "direction": "inflow", "payment_mode": "cash"}
        ap = {**scope, "record_id": "AP-1", "date": "2026-02-01", "amount": "1000", "ledger_side": "AP",
              "vendor_name": "Supplier", "msme_category": "medium"}
        ops = _check(tmp_path, "spend-summary", extra=(*extra, "--ageing-basis", "invoice_date", "--as-of-date", "2026-04-15"),
                     input=[cash], open_invoices=[ap])
        ops_kinds = {f["kind"] for f in ops["findings"]}
        assert ("sec_269st_cash_receipt_limit_exceeded" in ops_kinds) == (country == "IN")
        assert ("overdue_receivable_or_payable" in ops_kinds) == (country != "IN")


def test_four_country_finance_workflows_keep_records_and_claims_in_scope(tmp_path: Path) -> None:
    def exercise(country: str, currency: str) -> None:
        scope = {"entity_id": f"Entity-{country}", "jurisdiction": country, "currency": currency, "period": "2026-04"}

        def run(command: str, *, flags: tuple[str, ...] = (), periods: list[str] | None = None, **inputs: list[dict[str, Any]]) -> dict[str, Any]:
            specification = {**scope, "history_periods": periods} if periods else scope
            tables = {
                name: [
                    *[{**scope, **row} for row in source],
                    {**scope, **source[0], "entity_id": "Unrelated", "amount": "999999.99"},
                    {**scope, **source[0], "period": "2026-01", "amount": "999999.99"},
                ]
                for name, source in inputs.items()
            }
            result = _check(tmp_path, command, extra=("--default-currency", currency, "--scope-json", json.dumps(specification), *flags), **tables)
            assert result["scope_state"] == "checked" and result["review_scope"] == scope
            assert len(result["scope_inputs"]) == len(inputs)
            assert all(item["outside_scope"] == 2 and item["scope_unverified"] == 0 for item in result["scope_inputs"])
            assert all(f["review_scope"] == scope for f in result["findings"])
            return result

        def impact(result: dict[str, Any], kind: str) -> str:
            [finding] = [row for row in result["findings"] if row["kind"] == kind]
            assert finding["currency"] == currency and finding["citations"]
            return str(finding["excess_amount"])

        movement = {"movement_id": "B1", "date": "2026-04-10", "amount": "120.25", "direction": "inflow"}
        bank = run("bank-activity", flags=("--positive-means", "inflow", "--movement-id-field", "movement_id"), input=[movement])
        assert bank["statement_activity"][0]["net_cash_movement"] == "120.25"

        invoice = {"invoice_id": "I1", "vendor_id": "V1", "date": "2026-04-10", "amount": "120.25"}
        payment = {"payment_id": "P1", "invoice_ref": "I1", "vendor_id": "V1", "date": "2026-04-10", "amount": "125.50"}
        match = run("match", invoices=[invoice], payments=[payment])
        assert impact(match, "overpayment") == "5.25"

        payroll = run("payroll", payroll_register=[{"employee_id": "E1", "gross_pay": "120.25", "net_pay": "120.25"}],
                      bank_payments=[{"employee_id": "E1", "amount": "125.50"}])
        assert impact(payroll, "payroll_bank_net_pay_mismatch") == "5.25"

        controller = run("controller", flags=("--bank-closing-cash", "120.25"),
                         trial_balance=[
                             {"account_name": "Current account", "account_type": "asset", "account_role": "cash_bank",
                              "debit": "125.50", "credit": "0"},
                             {"account_name": "Capital", "account_type": "equity", "debit": "0", "credit": "125.50"},
                         ])
        assert impact(controller, "cash_balance_tieout_mismatch") == "5.25"

        pnl = run("controller", pnl=[
            {"account_name": "Sales", "account_type": "revenue", "credit": "200"},
            {"account_name": "Costs", "account_type": "expense", "debit": "100"},
            {"account_name": "Printed profit", "account_role": "reported_net_profit", "amount": "94.75"},
        ])
        assert impact(pnl, "reported_pnl_profit_footing_mismatch") == "5.25"

        collections = run("ar-close", ar_invoices=[{"invoice_id": "I1", "customer_id": "A"}],
                          ar_receipts=[{"invoice_id": "I1", "customer_id": "B", "amount": "125.50", "posted_by": "Operator"}])
        assert impact(collections, "customer_receipt_lapping") == "125.50"

        books = run("fpa-audit", flags=("--tolerance", "0", "--min-variance-amount", "0", "--variance-pct", "0"),
                    budget=[{"account_name": "Widget", "qty": 2, "amount": "120.25"}],
                    actual=[{"account_name": "Widget", "qty": 2, "amount": "125.50"}])
        assert impact(books, "bva_variance_outlier") == "5.25"

        inventory = run("treasury-audit", inventory=[{"sku": "Stock", "carrying_cost": "125.50", "nrv": "120.25"}])
        assert impact(inventory, "slow_moving_or_obsolete_inventory") == "5.25"

        operations = run("process-gaps", payments=[payment])
        assert operations["control_coverage"]["receipt_verified"] == "not_assessable"

        forecast = run(
            "cfo-cashflow", periods=["2026-03", "2026-02"], flags=("--cash-balance", "100", "--as-of-date", "2026-04-15"),
            input=[movement, {**movement, "date": "2026-03-10", "period": "2026-03", "amount": "125.50"}],
            open_invoices=[{"ledger_side": "AR", "date": "2026-04-10", "due_date": "2026-04-16", "amount": "120.25"}],
        )
        history = next(item for item in forecast["scope_inputs"] if "history_periods" in item)
        assert history["included"] == 2 and history["history_periods"] == ["2026-03", "2026-02"]
        assert any(gap["kind"] == "check_history_scope_missing" and gap["periods"] == ["2026-02"]
                   for gap in forecast["coverage_limitations"])
        assert forecast["input_summary"]["rolling_13_week_forecast"][currency][0]["projected_inflows"] == "120.25"

        case_close = _invoke(tmp_path, "cfo-cashflow", extra=("--default-currency", currency, "--as-of-date", "2026-04-15"),
                             input=[{**scope, **movement}, {**scope, **movement, "entity_id": "Unrelated"}])
        assert case_close.returncode == 2 and "one entity" in case_close.stderr

    for country, currency in (("IN", "INR"), ("UK", "GBP"), ("AE", "AED"), ("US", "USD")):
        exercise(country, currency)


def test_forensics_applies_amount_screens_only_with_native_thresholds(tmp_path: Path) -> None:
    payment = {"payment_id": "P-1", "vendor_id": "V1", "date": "2026-04-01", "amount": "100000",
               "currency": "GBP", "jurisdiction": "UK"}
    rows = [payment, {**payment, "payment_id": "P-2", "date": "2026-04-08"}]
    extra = ("--default-currency", "GBP")
    limited = _check(tmp_path, "forensics", extra=extra, payments=rows)
    assert not any(f["kind"] == "round_sum_high_value_anomalies" for f in limited["findings"])
    assert any(gap["kind"] == "forensic_threshold_missing" and gap["currency"] == "GBP"
               for gap in limited["coverage_limitations"])
    checked = _check(tmp_path, "forensics", extra=(*extra, "--min-round-amount", "1000", "--large-amount", "5000"),
                     payments=rows)
    [round_sum] = [f for f in checked["findings"] if f["kind"] == "round_sum_high_value_anomalies"]
    assert round_sum["currency"] == "GBP" and round_sum["excess_amount"] == "200000.00"


def test_spend_thresholds_use_the_review_currency(tmp_path: Path) -> None:
    profile = ("--profile-dir", str(tmp_path / "usd-profile"))
    policy = {"min_spike_amount": "50", "cash_daily_limit": "100", "cash_receipt_daily_limit": "100"}
    for args in (
        ("init", *profile, "--company", "Example", "--currency", "USD", "--allow-non-private-dir"),
        ("set-thresholds", *profile, "--thresholds-json", json.dumps(policy)),
    ):
        command = subprocess.run([sys.executable, "-B", str(SCRIPTS / "profile_manager.py"), *args],
                                 capture_output=True, text=True, encoding="utf-8")
        assert command.returncode == 0, command.stderr
    txn = {"currency": "GBP", "jurisdiction": "UK", "vendor_id": "V1", "payment_mode": "cash"}
    rows = [
        {**txn, "date": "2026-03-01", "amount": "40"},
        {**txn, "date": "2026-04-01", "amount": "125"},
        {**txn, "date": "2026-04-01", "amount": "150", "direction": "inflow", "customer_name": "Customer"},
    ]
    extra = (*profile, "--default-currency", "GBP")
    rejected = _check(tmp_path, "spend-summary", extra=extra, input=rows)
    assert not rejected["findings"]
    assert {gap["kind"] for gap in rejected["coverage_limitations"]} >= {
        "cash_policy_currency_uncovered", "spend_spike_threshold_missing",
    }
    checked = _check(tmp_path, "spend-summary", extra=(
        *extra, "--min-spike-amount", "50", "--cash-daily-limit", "100", "--cash-receipt-daily-limit", "100",
    ), input=rows)
    assert {f["kind"]: f["excess_amount"] for f in checked["findings"]} == {
        "vendor_spend_spike": "85.00", "cash_daily_limit_exceeded": "125.00", "cash_receipt_policy_limit_exceeded": "150.00",
    }


def test_shared_payment_and_payroll_checks_gate_india_rules_on_source_scope(tmp_path: Path) -> None:
    countries = ("IN", "GB", "AE", "US", "")
    cases = [{"entity_id": f"E{i}", "jurisdiction": country, "currency": "INR", "period": "2026-02"}
             for i, country in enumerate(countries)]
    invoice = {"invoice_id": "I1", "vendor_id": "V1", "date": "2026-02-01",
               "amount": "10000.00", "pan": "AAACA1234A", "tds_section": "194C"}
    payment = {"payment_id": "P1", "vendor_id": "V1", "invoice_ref": "I1", "date": "2026-02-10", "amount": "9900.00"}
    invoices = [{**invoice, **scope} for scope in cases]
    payments = [{**payment, **scope} for scope in cases]
    invoices += [{**invoice, **cases[0], "period": "2026-01", "amount": "50000.00"}]
    for i, scope in enumerate(cases):
        extra: tuple[str, ...] = ("--deduction-rates", "0.01")
        if scope["jurisdiction"]:
            extra += ("--scope-json", json.dumps(scope))
            result = _check(tmp_path, "match", extra=extra, invoices=invoices, payments=payments)
            assert result["scope_state"] == "checked"
            assert result["scope_inputs"][0]["included"] == 1
        else:
            result = _check(tmp_path, "match", extra=extra, invoices=[invoices[i]], payments=[payments[i]])
            assert any(gap["kind"] == "tds_jurisdiction_unverified" for gap in result["coverage_limitations"])
        assert result["input_summary"]["matched_net_of_deduction"] == 1
        hits = [row for row in result["findings"] if row["kind"] == "tds_pan_rate_class_mismatch"]
        assert [hit["excess_amount"] for hit in hits] == (["100.00"] if i == 0 else [])
        if hits:
            assert {Path(c["file"]).name for c in hits[0]["citations"]} == {"invoices.json", "payments.json"}
            assert {c["row"] for c in hits[0]["citations"]} == {1}

        payroll = _check(tmp_path, "payroll",
                         payroll_register=[{**scope, "employee_id": "E1", "gross_pay": "1000", "net_pay": "900", "tds": "100"}],
                         bank_payments=[{**scope, "employee_id": "E1", "amount": "850"}],
                         challans=[{**scope, "statutory_head": "tds", "amount": "10"}])
        payroll_hits = [row for row in payroll["findings"] if row["kind"] == "payroll_statutory_deduction_challan_mismatch"]
        assert [hit["excess_amount"] for hit in payroll_hits] == (["90.00"] if i == 0 else [])
        assert any(row["kind"] == "payroll_bank_net_pay_mismatch" and row["excess_amount"] == "50.00"
                   for row in payroll["findings"])

    conflicting = _check(tmp_path, "match", extra=("--deduction-rates", "0.01"),
                         invoices=[invoices[0]], payments=[{**payments[0], "tax_jurisdiction": "GB"}])
    assert not conflicting["findings"]
    assert any(gap["kind"] == "tds_jurisdiction_unverified" for gap in conflicting["coverage_limitations"])


def test_cross_currency_payroll_and_controller_require_local_materiality_and_cash_roles(tmp_path: Path) -> None:
    row = {"currency": "GBP", "jurisdiction": "UK", "entity_id": "UK-1", "period": "2026-04"}
    account = {"account_name": "Axis project deposit", "account_type": "asset", "debit": "1500", "credit": "0"}
    equity = {"account_name": "Capital", "account_type": "equity", "debit": "0", "credit": "1500"}
    trial = [{**row, **account}, {**row, **equity}]
    prior = [{**row, **account, "debit": "500"}, {**row, **equity, "credit": "500"}]
    base = ("--bank-closing-cash", "1000")
    limited = _check(tmp_path, "controller", extra=base, trial_balance=trial, prior_trial_balance=prior)
    assert not limited["findings"]
    assert {"cash_bank_accounts_not_identified", "controller_flux_threshold_missing"} <= {
        gap["kind"] for gap in limited["coverage_limitations"]
    }
    mapped = _check(tmp_path, "controller", extra=(*base, "--flux-min-amount", "100"),
                    trial_balance=[{**trial[0], "account_role": "cash_bank"}, trial[1]], prior_trial_balance=prior)
    cash = next(row for row in mapped["findings"] if row["kind"] == "cash_balance_tieout_mismatch")
    assert cash["excess_amount"] == "500.00" and cash["citations"][0]["row"] == 1
    assert any(row["kind"] == "account_flux_variance_outlier" for row in mapped["findings"])

    mapped_trial = [{**trial[0], "account_role": "cash_bank"}, trial[1]]
    for other_scope in ({"entity_id": "UK-2"}, {"period": "2026-05"}):
        mixed = [*mapped_trial, *[{**account, **other_scope} for account in mapped_trial]]
        result = _check(tmp_path, "controller", extra=base, trial_balance=mixed)
        assert all(finding["kind"] != "cash_balance_tieout_mismatch" for finding in result["findings"])
        assert any(gap["kind"] == "cash_bank_scope_ambiguous" for gap in result["coverage_limitations"])

    employee = {**row, "employee_id": "PAY-1", "gross_pay": "1500", "net_pay": "1400"}
    prior_employee = {**employee, "gross_pay": "1000", "net_pay": "950"}
    payroll = _check(tmp_path, "payroll", payroll_register=[employee], prior_payroll=[prior_employee])
    assert any(gap["kind"] == "payroll_variance_threshold_missing" for gap in payroll["coverage_limitations"])
    payroll = _check(tmp_path, "payroll", extra=("--mom-min-amount", "100"),
                     payroll_register=[employee], prior_payroll=[prior_employee])
    assert any(row["kind"] == "payroll_mom_variance_outlier" and row["excess_amount"] == "500.00"
               for row in payroll["findings"])

    thresholds = json.dumps({"flux_min_amount": "100", "mom_min_amount": "100"})
    for profile_currency in ("GBP", "INR"):
        profile = ("--profile-dir", str(tmp_path / profile_currency))
        for args in (
            ("init", *profile, "--company", "Example", "--currency", profile_currency, "--allow-non-private-dir"),
            ("set-thresholds", *profile, "--thresholds-json", thresholds),
        ):
            cmd = subprocess.run([sys.executable, "-B", str(SCRIPTS / "profile_manager.py"), *args],
                                 capture_output=True, text=True, encoding="utf-8")
            assert cmd.returncode == 0, cmd.stderr
        controller = _check(tmp_path, "controller", extra=profile, trial_balance=mapped_trial, prior_trial_balance=prior)
        payroll = _check(tmp_path, "payroll", extra=profile, payroll_register=[employee], prior_payroll=[prior_employee])
        assert any(f["kind"] == "account_flux_variance_outlier" for f in controller["findings"]) == (profile_currency == "GBP")
        assert any(f["kind"] == "payroll_mom_variance_outlier" for f in payroll["findings"]) == (profile_currency == "GBP")


def test_cross_border_transfer_requires_both_owned_posted_legs_and_dated_fx_terms(tmp_path: Path) -> None:
    debit = {"entity_id": "US-1", "bank_account_id": "US-USD", "currency": "USD", "date": "2026-04-04",
             "movement_id": "D-1", "amount": "-105.00", "movement_kind": "intercompany_transfer"}
    credit = {"entity_id": "UK-1", "bank_account_id": "UK-GBP", "currency": "GBP", "date": "2026-04-05",
              "movement_id": "C-1", "amount": "79.00", "movement_kind": "intercompany_transfer"}
    group = [{"entity_id": row["entity_id"], "bank_account_id": row["bank_account_id"], "group_id": "GROUP"}
             for row in (debit, credit)]
    settlement = {
        "transfer_ref": "X-1", "settlement_date": "2026-04-04", "from_principal": "100.00", "fx_rate": "0.8",
        "from_fee": "5.00", "to_fee": "1.00",
        **{f"{side}_{key}": row[key] for side, row in (("from", debit), ("to", credit))
           for key in ("entity_id", "bank_account_id", "currency", "movement_id")},
    }

    def check(rows: list[dict[str, Any]], terms: list[dict[str, Any]], owners: list[dict[str, Any]] | None = None, *,
              case_args: tuple[str, ...] = ()) -> dict[str, Any]:
        activity = tmp_path / "bank-posted.json"
        activity.write_text(json.dumps(rows), encoding="utf-8")
        return _check(tmp_path, "cross-border-transfers", extra=(
            "--bank-statements", str(activity), "--positive-means", "inflow", "--as-of-date", "2026-04-30", *case_args,
        ), owned_accounts=group if owners is None else owners, settlements=terms)

    verified = check([debit, credit], [settlement])
    [pair] = verified["cross_border_pairs"]
    assert (pair["from_principal"], pair["to_principal"], pair["from_fee"], pair["to_fee"]) == ("100.00", "80.00", "5.00", "1.00")
    assert verified["coverage_limitations"] == [] and len(pair["citations"]) == 5
    one_entity = check([debit, {**credit, "entity_id": "US-1"}], [{**settlement, "to_entity_id": "US-1"}],
                       [{**owner, "entity_id": "US-1", "group_id": ""} for owner in group])
    assert len(one_entity["cross_border_pairs"]) == 1
    reversed_credit = {**credit, "movement_id": "R-1", "amount": "-79.00", "reverses_movement_id": "C-1"}
    for rows, terms, owners, gap in (
        ([debit], [settlement], group, "cross_border_transfer_missing_posted_leg"),
        ([debit, credit, reversed_credit], [settlement], group, "cross_border_transfer_missing_posted_leg"),
        ([debit, credit], [{**settlement, "fx_rate": ""}], group, "cross_border_transfer_terms_missing"),
        ([debit, credit], [{**settlement, "fx_rate": "0.81"}], group, "cross_border_transfer_amount_or_date_unresolved"),
        ([debit, credit], [settlement, {**settlement, "transfer_ref": "X-2"}], group, "cross_border_transfer_reused_reference"),
        ([debit, credit], [settlement], [group[0], {**group[1], "group_id": "OTHER"}], "cross_border_transfer_unverified_ownership"),
    ):
        result = check(rows, terms, owners)
        assert result["cross_border_pairs"] == []
        assert gap in {limitation["kind"] for limitation in result["coverage_limitations"]}


def test_cross_border_report_shows_follow_up_and_verified_fx_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    case = tmp_path / "case"
    case_args = ("--case-dir", str(case))

    def case_command(command: str, *args: str) -> dict[str, Any]:
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "case_manager.py"), command, *case_args, *args],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert result.returncode == 0, result.stderr or result.stdout
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    case_command("init", "--case-id", "fx", "--title", "FX trace", "--concern", "Confirm a transfer",
                 "--period", "2026-04", "--business", "Trial", "--objective", "Cross-border cash",
                 "--authorized-root", str(tmp_path))
    posted = tmp_path / "bank-posted.json"
    posted.write_text("[]", encoding="utf-8")
    args = (*case_args, "--bank-statements", str(posted), "--positive-means", "inflow", "--as-of-date", "2026-04-30")
    current = _check(tmp_path, "cross-border-transfers", extra=(*args, "--out", str(case / "working" / "empty.json")),
                     owned_accounts=[], settlements=[])
    assert {gap["kind"] for gap in current["coverage_limitations"]} == {
        "cross_border_transfer_no_posted_movements", "cross_border_transfer_no_account_ownership",
        "cross_border_transfer_no_confirmations",
    }
    path = case / "reports" / "fx.md"
    case_command("report", "--out", str(path))
    empty_report = path.read_text(encoding="utf-8")
    assert "0 posted movements, 0 transfer records reviewed, 0 confirmed pairs" in empty_report
    assert "Supply original posted bank movements" in empty_report
    assert "Supply account ownership evidence" in empty_report
    assert "Supply dated settlement confirmations" in empty_report

    source = {"entity_id": "US", "bank_account_id": "A", "currency": "USD", "movement_id": "D"}
    destination = {"entity_id": "UK", "bank_account_id": "B", "currency": "GBP", "movement_id": "C"}
    posted.write_text(json.dumps([{**source, "date": "2026-04-04", "amount": "-100"},
                                  {**destination, "date": "2026-04-04", "amount": "80"}]), encoding="utf-8")
    owners = [{"entity_id": leg["entity_id"], "bank_account_id": leg["bank_account_id"], "group_id": "G"}
              for leg in (source, destination)]
    terms = {"transfer_ref": "FX1", "settlement_date": "2026-04-04", "from_principal": "100", "fx_rate": "0.8",
             "from_fee": "0", "to_fee": "0", **{f"from_{key}": value for key, value in source.items()},
             **{f"to_{key}": value for key, value in destination.items()}}
    _check(tmp_path, "cross-border-transfers", extra=(*args, "--out", str(case / "working" / "paired.json")),
           owned_accounts=owners, settlements=[terms])
    case_command("report", "--out", str(path))
    verified_report = path.read_text(encoding="utf-8")
    assert "2 posted movements, 1 transfer records reviewed, 1 confirmed pairs" in verified_report
    assert "Settled 2026-04-04" in verified_report
    assert "FX 0.8 GBP per USD" in verified_report
    assert "Settlement and posted sources settlements.json:1, bank-posted.json:1, bank-posted.json:2" in verified_report
    assert "Supply original posted bank movements" not in verified_report


def test_us_discovery_accepts_one_size_independent_bank_export(tmp_path: Path) -> None:
    result = _check(
        tmp_path,
        "us-discover",
        extra=("--default-currency", "USD"),
        input=[
            {"Date": "2026-01-03", "Amount": "42.00", "Merchant": "Cloud Tools", "Memo": "monthly plan", "_source_file": "checking.csv", "_source_row": 2},
        ],
    )
    assert result["size_independent"] is True
    assert result["critical_question"] is None
    bank = next(item for item in result["recommended_next_checks"] if item["check"] == "universal bank activity screen")
    assert bank["status"] == "ready"
    assert bank["evidence_needed"] == ["bank_activity"]
    assert bank["why"].find("minimum company size") >= 0


def test_us_discovery_accepts_debit_credit_bank_export(tmp_path: Path) -> None:
    result = _check(
        tmp_path,
        "us-discover",
        extra=("--default-currency", "USD"),
        input=[
            {"Date": "2026-01-03", "Description": "Cloud Tools", "Debit": "42.00", "Credit": "", "_source_file": "checking.csv", "_source_row": 2},
        ],
    )
    bank = next(item for item in result["recommended_next_checks"] if item["check"] == "universal bank activity screen")
    assert bank["status"] == "ready"


def test_us_discovery_does_not_treat_payroll_payment_as_form_941(tmp_path: Path) -> None:
    result = _check(
        tmp_path,
        "us-discover",
        extra=("--default-currency", "USD"),
        input=[
            {"Pay Date": "2026-01-31", "Federal Income Tax": "400.00", "_source_file": "payroll.csv", "_source_row": 2},
            {"Period": "2026-01", "Paid Amount": "400.00", "_source_file": "payroll-payments.csv", "_source_row": 2},
        ],
    )
    assert result["evidence_inventory"]["form_941_deposits"]["row_count"] == 0
    assert result["critical_question"] == "Please provide the missing payroll-tax deposit record (clearly identified Form 941 or EFTPS, including deposit dates) to tie out the payroll register."
    assert next(item for item in result["recommended_next_checks"] if item["check"] == "us-audit payroll deposit tie-out")["status"] == "needs_evidence"


def test_us_discovery_requests_one_critical_file_when_no_shape_is_available(tmp_path: Path) -> None:
    result = _check(tmp_path, "us-discover", input=[{"note": "authorized folder reviewed"}])
    assert result["critical_question"] == "Please provide one authorized US business export (bank/card activity, invoices/bills, or general ledger)."


def test_us_discovery_routes_two_independent_payroll_exports(tmp_path: Path) -> None:
    payroll, deposits = tmp_path / "payroll.csv", tmp_path / "deposits.csv"
    payroll.write_text("Employer,Quarter,Federal Withholding\nA,2026-Q1,400\n", encoding="utf-8")
    deposits.write_text("Employer,Quarter,Deposit Date,Tax Type,Amount\nA,2026-Q1,2026-04-15,Form 941,400\n", encoding="utf-8")
    plan = _check(tmp_path, "us-discover", extra=("--default-currency", "USD", "--focus", "payroll",
                                                   "--input", str(payroll), "--input", str(deposits)))
    assert plan["critical_question"] is None
    assert plan["next_check"]["routes"] == [{"command": "us-audit", "input_flags": ["--payroll-register", "--form-941-payments"]}]
    assert plan["evidence_inventory"]["form_941_deposits"]["sources"] == [{"file": "deposits.csv", "row": "2"}]


def test_us_discovery_protects_hard_linked_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    original, alias = tmp_path / "checking.csv", tmp_path / "copy.csv"
    text = "Date,Amount,Description\n2026-01-03,10,Hosting\n"
    original.write_text(text, encoding="utf-8")
    os.link(original, alias)
    args = ("--input", str(original), "--input", str(alias))
    plan = _check(tmp_path, "us-discover", extra=args)
    assert plan["evidence_inventory"]["bank_activity"]["row_count"] == 1
    refused = _invoke(tmp_path, "us-discover", extra=(*args, "--out", str(alias)))
    assert refused.returncode == 2 and "Output is also an input file" in refused.stderr
    assert original.read_text(encoding="utf-8") == alias.read_text(encoding="utf-8") == text


def test_us_first_pass_routes_and_checks_one_bank_export(tmp_path: Path) -> None:
    export = tmp_path / "bank.csv"
    export.write_text("Post Date,Description,Money Out,Money In\n01/03/2026,Tools,42.00,\n01/04/2026,Customer,,100.00\n", encoding="utf-8")
    unreadable = tmp_path / "other.jsonl"
    unreadable.write_text("[]\n", encoding="utf-8")
    env = {**os.environ, "FINDET_WORKSPACE": str(tmp_path)}

    def run(script: str, *args: str) -> dict[str, Any]:
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / script), *args], capture_output=True, text=True, env=env,
        )
        assert result.returncode == 0, result.stderr
        response = json.loads(result.stdout)
        assert isinstance(response, dict)
        return response

    plan = run("verify_checks.py", "us-discover", "--input", str(unreadable), "--input", str(export), "--input", str(export))
    assert plan["critical_question"] is None
    assert plan["next_check"]["routes"] == [{"command": "bank-activity", "input_flags": ["--input"]}]
    assert [source["status"] for source in plan["inputs"]] == ["could_not_read", "inventoried"]
    assert plan["evidence_inventory"]["bank_activity"]["row_count"] == 2

    hints = run("map_table.py", "inspect", "--input", str(export))
    assert hints["suggested_column_map"]["date"] == "Post Date"
    assert hints["suggested_amount_options"] == {"debit_col": "Money Out", "credit_col": "Money In"}
    mapped = tmp_path / "working.csv"
    run("map_table.py", "map", "--input", str(export), "--out", str(mapped),
        "--columns-json", json.dumps(hints["suggested_column_map"]),
        "--date-col", "date", "--date-format", "%m/%d/%Y", "--debit-col", "Money Out",
        "--credit-col", "Money In", "--debit-credit-sign", "credit_positive", "--default-currency", "USD",
        "--allow-non-private-dir")
    report = run("verify_checks.py", "bank-activity", "--input", str(mapped), "--positive-means", "inflow")
    activity = report["statement_activity"][0]
    assert (activity["first_posting"], activity["currency"]) == ("2026-01-03", "USD")
    assert (activity["inflow"], activity["outflow"], activity["net_cash_movement"]) == ("100.00", "42.00", "58.00")
    assert (activity["first_source"]["file"], activity["first_source"]["row"]) == ("bank.csv", 2)


def test_us_discovery_can_start_without_exports(tmp_path: Path) -> None:
    plan = _check(tmp_path, "us-discover", extra=("--focus", "ledger"))
    assert plan["next_check"] is None
    assert plan["critical_question"].startswith("Please provide a general ledger or trial balance")


def test_duplicate_payroll_vendor_and_trial_balance_impacts_keep_minor_units(tmp_path: Path) -> None:
    record = {"date": "2026-04-01", "currency": "KWD"}
    invoice = {**record, "invoice_no": "I", "vendor_id": "V", "amount": "0.001"}
    cases = (
        ("duplicates", {"input": [invoice, invoice]}),
        ("payroll", {
            "payroll_register": [{**record, "employee_id": "E", "net_pay": "1.002"}],
            "bank_payments": [{**record, "employee_id": "E", "amount": "1.001"}],
        }),
        ("vendors", {
            "vendors": [{"vendor_id": "V", "bank_account": "111"}],
            "payments": [{**record, "vendor_id": "V", "beneficiary_account": "222", "amount": "0.001"}],
        }),
        ("controller", {
            "trial_balance": [{**record, "account_name": "Bank", "account_type": "asset", "debit": "0.001"}],
        }),
    )
    for command, tables in cases:
        extra = ("--tolerance", "0") if command in {"payroll", "controller"} else ()
        result = _check(tmp_path, command, extra=extra, **tables)
        assert "0.001" in {f.get("excess_amount") for f in result["findings"]}, command


def test_sequence_gap_between_covered_dates_survives_missing_months(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "completeness", extra=("--expected-start", "2026-01-01", "--expected-end", "2026-03-31"),
        payments=[
            {"payment_id": f"PAY-{number:04d}", "date": date, "amount": "100"}
            for number, date in (
                (1, "2026-01-01"), (2, "2026-01-02"), (4, "2026-01-04"),
                (5, "2026-01-05"), (7, "2026-03-07"), (8, "2026-03-08"),
            )
        ],
    )
    sequence = [f for f in result["findings"] if f["kind"] == "document_sequence_gap"]
    assert [f["missing_ids"] for f in sequence] == [["PAY-0003"]]
    assert [c["record_id"] for c in sequence[0]["citations"]] == ["PAY-0002", "PAY-0004"]
    limits = [item for item in result["coverage_limitations"] if item["kind"] == "sequence_gap_incomplete_period"]
    assert [item["missing_months"] for item in limits] == [["2026-02"]]
    assert limits[0]["missing_ids"] == ["PAY-0006"]


def test_gst_absence_requires_a_usable_supplier_identity(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "gst-itc",
        books=[
            {"supplier_gstin": "29BADGSTIN", "invoice_no": "INV-MALFORMED", "igst": "1800"},
            {"supplier_gstin": "29AABCS1234E1ZP", "invoice_no": "INV-MISSING", "igst": "90"},
            {"supplier_gstin": "29AABCS1234E1ZP", "invoice_no": "CN-MALFORMED", "igst": "-10", "doc_type": "credit_note"},
        ],
        gstr2b=[
            {"supplier_gstin": "29AAFCC4455G1ZK", "invoice_no": "INV-MALFORMED", "igst": "1800"},
            {"supplier_gstin": "29BADGSTIN", "invoice_no": "CN-MALFORMED", "igst": "-10", "doc_type": "credit_note"},
            {"supplier_gstin": "29AAFCC4455G1ZK", "invoice_no": "INV-PORTAL-ONLY", "igst": "45"},
        ],
    )
    absence_kinds = {"in_books_missing_in_gstr2b", "in_gstr2b_missing_in_books",
                     "credit_note_in_books_missing_in_gstr2b", "gstr2b_credit_note_missing_in_books"}
    assert {f["invoice_no"] for f in result["findings"] if f["kind"] in absence_kinds} == {
        "INV-MISSING", "INV-PORTAL-ONLY",
    }
    assert {f["invoice_no"] for f in result["findings"] if f["kind"] == "invalid_gstin_format"} == {
        "INV-MALFORMED", "CN-MALFORMED",
    }
    assert result["input_summary"]["total_itc_at_risk_books_only_and_mismatch"] == "90.00"
    assert any(gap["kind"] == "gst_document_identity_unresolved" for gap in result["coverage_limitations"])


def test_invoice_template_compares_exact_amounts_in_the_same_currency(tmp_path: Path) -> None:
    source = {"description": "Monthly technical services", "date": "2026-04-01"}
    rows = [
        {**source, "vendor_id": vendor, "invoice_id": vendor, "currency": currency, "amount": amount}
        for vendor, currency, amount in (
            ("A", "KWD", "10.001"), ("B", "KWD", "10.002"), ("C", "USD", "10.001"), ("D", "KWD", "10.0010"),
        )
    ]
    rows.append({**source, "vendor_id": "E", "invoice_id": "E", "amount": "10.001"})
    result = _check(tmp_path, "invoice-forensics", invoices=rows)
    suspects = [f for f in result["findings"] if f["kind"] == "cross_vendor_identical_invoice_template"]
    assert [(f["currency"], f["excess_amount"], f["vendor_count"]) for f in suspects] == [("KWD", "10.001", 2)]

    unresolved = _check(tmp_path, "invoice-forensics", extra=("--default-currency", ""), invoices=[
        {**source, "vendor_id": vendor, "invoice_id": vendor, "amount": "10.001"} for vendor in ("E", "F")
    ])
    assert not any(f["kind"] == "cross_vendor_identical_invoice_template" for f in unresolved["findings"])
    assert any(g["kind"] == "invoice_template_currency_missing" and g["count"] == 2 for g in unresolved["coverage_limitations"])


def test_payroll_does_not_give_one_employee_the_shared_account_payment(tmp_path: Path) -> None:
    staff = [
        {"employee_id": "E1", "employee_name": "One", "bank_account": "SHARED", "net_pay": "10000"},
        {"employee_id": "E2", "employee_name": "Two", "bank_account": "SHARED", "net_pay": "20000"},
        {"employee_id": "E3", "employee_name": "Three", "bank_account": "UNIQUE", "net_pay": "30000"},
    ]
    bank = [
        {"bank_account": "SHARED", "amount": "10000"},
        {"employee_id": "OTHER", "bank_account": "SHARED", "amount": "20000"},
        {"employee_id": "E3", "bank_account": "UNIQUE", "amount": "29000"},
    ]
    for register in (staff, list(reversed(staff))):
        result = _check(tmp_path, "payroll", payroll_register=register, bank_payments=bank)
        amounts = {(row["employee_key"], row["excess_amount"]) for row in result["findings"] if row["kind"] == "payroll_bank_net_pay_mismatch"}
        assert amounts == {("ID:E3", "1000.00")}
        assert any(gap["kind"] == "payroll_bank_identity_unresolved" and gap["count"] == 2 for gap in result["coverage_limitations"])


def test_payroll_employee_id_does_not_clear_a_conflicting_destination(tmp_path: Path) -> None:
    staff = [
        {"employee_id": "E1", "bank_account": "APPROVED", "net_pay": "100.00"},
        {"employee_id": "E2", "bank_account": "OTHER", "net_pay": "200.00"},
    ]
    payments = [
        {"employee_id": "E1", "bank_account": "UNLISTED", "amount": "100.00"},
        {"employee_id": "E2", "amount": "195.00"},
    ]

    result = _check(tmp_path, "payroll", payroll_register=staff, bank_payments=payments)
    gap, = [g for g in result["coverage_limitations"] if g["kind"] == "payroll_bank_identity_unresolved"]
    assert (gap["kind"], gap["count"]) == ("payroll_bank_identity_unresolved", 1)
    mismatch, = result["findings"]
    assert (mismatch["employee_key"], mismatch["excess_amount"]) == ("ID:E2", "5.00")

    payments[0]["bank_account"] = "APPROVED"
    result = _check(tmp_path, "payroll", payroll_register=staff, bank_payments=payments)
    assert all(g["kind"] != "payroll_bank_identity_unresolved" for g in result["coverage_limitations"])
    assert result["findings"] == [mismatch]


def test_outward_gst_totals_cannot_offset_across_return_periods(tmp_path: Path) -> None:
    periods = ("2026-01", "2026-02")
    sales = [{"return_period": period, "taxable_value": "1000"} for period in periods]
    gstr1 = [{"return_period": period, "taxable_value": amount} for period, amount in zip(periods, ("600", "1400"))]
    result = _check(tmp_path, "tax-crossfile", sales_register=sales, gstr1=gstr1)
    findings = [f for f in result["findings"] if f["kind"] == "gst_outward_sales_gstr1_3b_mismatch"]
    assert {(f["return_period"], f["excess_amount"]) for f in findings} == {("2026-01", "400.00"), ("2026-02", "400.00")}
    assert all(len(f["citations"]) == 2 for f in findings)
    mixed = _check(tmp_path, "tax-crossfile", sales_register=sales, gstr1=[{"taxable_value": "2000"}])
    assert any(gap["kind"] == "gst_outward_scope_unresolved" for gap in mixed["coverage_limitations"])


def test_outward_gst_retains_negative_tax_heads_and_explicit_zero(tmp_path: Path) -> None:
    result = _check(tmp_path, "tax-crossfile", gstr1=[{"igst": -180, "tax_amount": 0}], gstr3b=[{"outward_tax": 0, "gst_amount": "999"}])
    assert result["findings"][0]["excess_amount"] == "180.00"
    assert "-180.00" in result["findings"][0]["calculation"]


def test_match_as_of_excludes_both_legs_and_late_reversals(tmp_path: Path) -> None:
    invoice = {"invoice_id": "I-1", "date": "2026-08-01", "amount": "100", "vendor_id": "V"}
    payment = {"payment_id": "P-1", "date": "2026-01-01", "amount": "100", "invoice_ref": "I-1", "vendor_id": "V"}
    result = _check(
        tmp_path, "match", extra=("--as-of-date", "2026-07-01"),
        invoices=[{**invoice, "invoice_id": "I-0", "date": "2026-01-01", "amount": "200"}, invoice],
        payments=[payment, {**payment, "payment_id": "R-1", "date": "2026-08-02", "amount": "-100", "record_type": "reversal"}],
    )
    assert result["input_summary"]["matched_exact"] == 0
    assert result["input_summary"]["unmatched_payments"] == 1
    assert any(gap["kind"] == "post_cutoff_match_rows_excluded" and gap["count"] == 2 for gap in result["coverage_limitations"])


def test_matching_retains_minor_units_and_rate_candidates(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "match", extra=("--deduction-rates", "0.10", "--deduction-tolerance", "0"),
        invoices=[
            {"invoice_id": "J", "vendor_id": "VJ", "currency": "JPY", "date": "2026-04-01", "amount": "100"},
            {"invoice_id": "K", "vendor_id": "VK", "currency": "KWD", "date": "2026-04-01", "amount": "10.015"},
            {"invoice_id": "S1", "vendor_id": "VS", "currency": "KWD", "date": "2026-04-01", "amount": "10.015"},
            {"invoice_id": "S2", "vendor_id": "VS", "currency": "KWD", "date": "2026-04-01", "amount": "0.005"},
            {"invoice_id": "C", "vendor_id": "VC", "currency": "CLF", "date": "2026-04-01", "amount": "1"},
        ],
        payments=[
            {"invoice_ref": "J", "vendor_id": "VJ", "currency": "JPY", "date": "2026-04-02", "amount": "101"},
            {"payment_id": "K-P", "vendor_id": "VK", "currency": "KWD", "date": "2026-04-02", "amount": "9.013"},
            {"payment_id": "S-P", "vendor_id": "VS", "currency": "KWD", "date": "2026-04-02", "amount": "9.018"},
            {"invoice_ref": "C", "vendor_id": "VC", "currency": "CLF", "date": "2026-04-02", "amount": "1.0001"},
        ],
    )
    assert result["input_summary"]["matched_net_of_deduction"] == 3
    deducted = [m for m in result["lookalikes_filtered"] if m["kind"] == "matched_net_of_deduction"]
    assert {(m["gross_amount"], m["paid_amount"], m["implied_deduction"]) for m in deducted} == {
        ("10.015", "9.013", "1.002"), ("10.020", "9.018", "1.002"),
    }
    assert {(f["currency"], f["excess_amount"]) for f in result["findings"] if f["kind"] == "overpayment"} == {
        ("JPY", "1"), ("CLF", "0.0001"),
    }


def test_batch_payment_can_use_deductions_recorded_only_on_invoices(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "match", extra=("--deduction-tolerance", "0"),
        invoices=[
            {"invoice_id": "A", "vendor_id": "V", "currency": "KWD", "date": "2026-04-01", "amount": "3.005", "fee_amount": "0.001"},
            {"invoice_id": "B", "vendor_id": "V", "currency": "KWD", "date": "2026-04-01", "amount": "7.014", "fee_amount": "0.002"},
        ],
        payments=[{"payment_id": "P", "vendor_id": "V", "currency": "KWD", "date": "2026-04-02", "amount": "10.016"}],
    )
    assert result["input_summary"]["matched_net_of_deduction"] == 2
    match, = [row for row in result["lookalikes_filtered"] if row["kind"] == "matched_net_of_deduction"]
    assert match["implied_deduction"] == "0.003"


def test_cash_forecast_conserves_minor_units_in_base_and_stress(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "cfo-cashflow",
        extra=("--default-currency", "KWD", "--cash-balance", "0.001", "--as-of-date", "2026-04-01",
               "--horizon-weeks", "2"),
        open_invoices=[
            {"ledger_side": "AR", "date": "2026-04-01", "due_date": "2026-04-02", "amount": "0.006"},
            {"ledger_side": "AP", "date": "2026-04-01", "due_date": "2026-04-02", "amount": "0.007"},
            {"ledger_side": "AP", "date": "2026-04-01", "due_date": "2026-04-08", "amount": "0.001"},
        ],
    )
    summary = result["input_summary"]
    schedule = summary["rolling_13_week_forecast"]["KWD"]
    columns = ("opening_cash", "projected_inflows", "projected_outflows", "closing_cash")
    assert [tuple(week[k] for k in columns) for week in schedule] == [
        ("0.001", "0.006", "0.007", "0.000"),
        ("0.000", "0.000", "0.001", "-0.001"),
    ]
    assert summary["stress_scenarios"]["KWD"]["ar_haircut_20pct"]["trough_closing_cash"] == "-0.002"
    assert summary["stress_scenarios"]["KWD"]["ar_delayed_2_weeks"]["trough_closing_cash"] == "-0.007"
    assert next(f for f in result["findings"] if f["kind"] == "projected_cash_crunch")["excess_amount"] == "0.001"


def test_cash_forecast_refuses_balances_and_buffers_in_a_different_currency(tmp_path: Path) -> None:
    transactions = [{"date": "2026-04-01", "amount": "-100", "currency": "USD"}]
    result = _invoke(tmp_path, "cfo-cashflow", extra=("--cash-balance", "75000", "--as-of-date", "2026-04-01"),
                     input=transactions)
    assert result.returncode == 2 and "Opening cash currency INR" in result.stderr
    result = _invoke(tmp_path, "cfo-cashflow",
                     extra=("--default-currency", "USD", "--min-cash-buffer", "KWD 0.001", "--as-of-date", "2026-04-01"),
                     input=transactions)
    assert result.returncode == 2 and "Minimum cash buffer currency KWD" in result.stderr


def test_purchase_order_rates_follow_the_referenced_line(tmp_path: Path) -> None:
    items = [
        {"po_id": "PO-1", "po_line_no": str(i), "item_code": "ITEM", "vendor_id": "V", "qty": "1", "unit_price": price}
        for i, price in enumerate(("100", "200"), start=1)
    ]
    billed = [{**item, "invoice_id": "INV-1", "line_total": item["unit_price"]} for item in items]
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert not result["findings"]
    billed[1].update(unit_price="220", line_total="220")
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert [(f["kind"], f["excess_amount"]) for f in result["findings"]] == [("rate_overbilling", "20.00")]
    billed[1].pop("po_line_no")
    result = _check(tmp_path, "discrepancies", invoice_lines=billed, po_lines=items)
    assert not result["findings"]
    assert any(gap["kind"] == "purchase_order_rate_scope_unresolved" for gap in result["coverage_limitations"])


def test_invoice_line_evidence_keeps_a_subcent_discrepancy_and_its_rate(tmp_path: Path) -> None:
    item = {"po_id": "PO", "po_line_no": "1", "item_code": "SKU", "vendor_id": "V", "qty": "2", "currency": "KWD"}
    result = _check(
        tmp_path, "discrepancies", extra=("--tolerance", "0"),
        invoice_lines=[{**item, "invoice_id": "I", "unit_price": "1.0005", "line_total": "2.002"}],
        po_lines=[{**item, "unit_price": "1.000"}],
    )
    assert {f["kind"]: f["excess_amount"] for f in result["findings"]} == {
        "line_arithmetic_discrepancy": "0.001",
        "rate_overbilling": "0.001",
    }
    assert all("1.0005" in f["calculation"] for f in result["findings"])


def test_tiered_purchase_quantities_use_the_evidence_available_for_each_comparison(tmp_path: Path) -> None:
    order = {"po_id": "PO-1", "item_code": "ITEM", "vendor_id": "V"}
    items = [
        {**order, "po_line_id": ref, "qty": 10, "unit_price": price}
        for ref, price in (("L1", 100), ("L2", 200))
    ]
    invoices = [
        {**item, "invoice_id": "INV", "qty": qty, "line_total": qty * price}
        for item, (qty, price) in zip(items, ((8, 100), (12, 200)))
    ]
    receipts = [{**order, "po_line_id": ref, "received_qty": 10} for ref in ("L1", "L2")]
    result = _check(
        tmp_path, "discrepancies", extra=("--flag-underbilled-delivery",),
        invoice_lines=invoices, po_lines=items, goods_receipts=receipts,
    )
    assert {(f["kind"], f["po_line_id"], f["excess_amount"]) for f in result["findings"]} == {
        ("quantity_overbilling_vs_delivery", "L2", "400.00"),
        ("quantity_overbilling_vs_po", "L2", "400.00"),
        ("unbilled_delivered_quantity", "L1", "200.00"),
    }
    delivery = next(f for f in result["findings"] if f["kind"] == "quantity_overbilling_vs_delivery")
    assert {(c["file"], c["row"]) for c in delivery["citations"]} == {
        ("invoice_lines.json", 2), ("goods_receipts.json", 2), ("po_lines.json", 2),
    }
    unresolved = _check(
        tmp_path, "discrepancies",
        invoice_lines=invoices, po_lines=items, goods_receipts=[{**order, "received_qty": 18}],
    )
    assert {(f["kind"], f["excess_amount"]) for f in unresolved["findings"]} == {
        ("quantity_overbilling_vs_delivery", None), ("quantity_overbilling_vs_po", "400.00"),
    }
    assert any(g["kind"] == "purchase_delivery_line_scope_unresolved" for g in unresolved["coverage_limitations"])


def test_tds_credit_aggregates_both_sides_per_deductor(tmp_path: Path) -> None:
    tan = {"deductor_tan": "ABCD12345E", "tax_period": "2025-26"}
    result = _check(tmp_path, "tax-crossfile", books_tds=[{**tan, "tds_receivable": 1000}],
                    portal_26as=[{**tan, "tds_deposited": 600}, {**tan, "tds_deposited": 600}])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["excess_amount"], len(finding["citations"])) == ("tds_26as_ais_unbooked_credit", "200.00", 3)
    missing = _check(tmp_path, "tax-crossfile", portal_26as=[{**tan, "tds_deposited": 600}])
    assert not missing["findings"]
    assert any(gap["kind"] == "tds_credit_books_missing" for gap in missing["coverage_limitations"])


def test_msme_interest_screen_uses_outstanding_balance_and_labels_estimate(tmp_path: Path) -> None:
    row = {"msme_category": "micro", "date": "2026-01-01", "amount": 100000, "interest_provided": 0}
    result = _check(tmp_path, "statutory-audit", extra=("--as-of-date", "2026-04-01"), msme_payables=[{**row, "outstanding_amount": 0}])
    assert not result["findings"]
    result = _check(tmp_path, "statutory-audit", extra=("--as-of-date", "2026-04-01"), msme_payables=[{**row, "outstanding_amount": 1000}])
    (finding,) = result["findings"]
    assert finding["status"] == "unexplained_anomaly"
    assert "outstanding amount 1000.00" in finding["calculation"]


def test_financial_checks_reject_a_negative_tolerance(tmp_path: Path) -> None:
    for command in ("duplicates", "tax-crossfile", "treasury-audit"):
        tables = {"input": [{"amount": "100"}]} if command == "duplicates" else {}
        result = _invoke(tmp_path, command, extra=("--tolerance", "-1"), **tables)
        assert result.returncode == 2 and "Tolerance must be nonnegative" in result.stderr


def test_fx_distinguishes_zero_booked_value_from_absent_input(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", fx_open_items=[
        {"fc_amount": 100, "closing_rate": 75, "booked_home_amount": 0, "home_amount": 7500},
        {"fc_amount": 100, "closing_rate": 75},
    ])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["excess_amount"]) == ("fx_revaluation_missing_or_mismatch", "7500.00")
    assert any(gap["kind"] == "fx_revaluation_inputs_missing" for gap in result["coverage_limitations"])


def test_fx_checks_quantize_at_the_home_currency_minor_unit(tmp_path: Path) -> None:
    cases = (
        ("JPY", "10.50", "10", "1", "10.499"),
        ("KWD", "1.2345", "1.234", "0.001", "1.23449"),
        ("CLF", "1.23445", "1.2344", "0.0001", "1.234449"),
    )
    for currency, tie, booked, impact, below_tie in cases:
        result = _check(
            tmp_path, "treasury-audit", extra=("--default-currency", currency, "--tolerance", "0"),
            fx_open_items=[
                {"record_id": "TIE", "fc_amount": "-1", "closing_rate": tie, "booked_home_amount": f"-{booked}"},
                {"record_id": "BELOW", "fc_amount": "1", "closing_rate": below_tie, "booked_home_amount": booked},
                {"record_id": "WRONG-UNIT", "fc_amount": "1", "closing_rate": tie, "booked_home_amount": "EUR 9"},
            ],
        )
        assert [(f["citations"][0]["record_id"], f["currency"], f["excess_amount"]) for f in result["findings"]] == [
            ("TIE", currency, impact),
        ]
        assert next(gap for gap in result["coverage_limitations"] if gap["kind"] == "fx_revaluation_inputs_missing")["count"] == 1


def test_treasury_keeps_distinct_recorded_amounts_and_valuation_differences(tmp_path: Path) -> None:
    result = _check(
        tmp_path, "treasury-audit", extra=("--tolerance", "0"),
        inventory=[{"sku": "KWD-1", "currency": "KWD", "carrying_cost": "50.002", "nrv": "50.001"}],
        card_txns=[
            {"employee_id": "E1", "date": "2026-04-01", "amount": "KWD 10.001"},
            {"employee_id": "E2", "date": "2026-04-01", "amount": "KWD 10.001"},
        ],
        reimbursements=[
            {"employee_id": "E1", "date": "2026-04-01", "amount": "KWD 10.002"},
            {"employee_id": "E2", "date": "2026-04-01", "amount": "KWD 10.0010"},
        ],
    )
    findings = {f["kind"]: f for f in result["findings"]}
    assert findings["slow_moving_or_obsolete_inventory"]["excess_amount"] == "0.001"
    expense, = [f for f in result["findings"] if f["kind"] == "duplicate_card_and_cash_expense_claim"]
    assert expense["employee"] == "e2"
    assert "KWD 10.001" in expense["calculation"]
    assert expense["excess_amount"] is None


def test_fx_checks_zero_foreign_balance_and_keeps_home_amounts_in_currency(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", extra=("--default-currency", "USD", "--tolerance", "0"),
                    fx_open_items=[
                        {"record_id": "CLOSED", "fc_amount": 0, "booked_home_amount": "-150.00"},
                        {"record_id": "HOME-UNIT", "fc_amount": 1, "closing_rate": "1.004", "booked_home_amount": "1.00"},
                        {"record_id": "INR-ONLY", "fc_amount": 10, "closing_rate": 2, "inr_amount": 80},
                        {"record_id": "EMPTY", "fc_amount": 0},
                    ])
    assert [(row["citations"][0]["record_id"], row["currency"], row["excess_amount"]) for row in result["findings"]] == [
        ("CLOSED", "USD", "150.00"),
    ]
    assert next(gap for gap in result["coverage_limitations"] if gap["kind"] == "fx_revaluation_inputs_missing")["count"] == 2


def test_equal_card_and_cash_amounts_are_an_unquantified_lead(tmp_path: Path) -> None:
    amount_match = {"employee_id": "E-1", "date": "2026-04-07", "currency": "INR", "amount": "425.00"}
    result = _check(tmp_path, "treasury-audit",
                    card_txns=[{**amount_match, "record_id": "CARD1"}, {**amount_match, "record_id": "CARD2"}],
                    reimbursements=[{**amount_match, "record_id": "CASH1"}, {**amount_match, "record_id": "CASH2"}])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["status"], finding["excess_amount"]) == (
        "duplicate_card_and_cash_expense_claim", "unexplained_anomaly", None,
    )
    assert {citation["record_id"] for citation in finding["citations"]} == {"CARD1", "CARD2", "CASH1", "CASH2"}


def test_master_delta_preserves_zero_values_and_entity_namespaces(tmp_path: Path) -> None:
    result = _check(tmp_path, "check-delta", extra=("--watch-cols", "credit_limit,on_hold"),
                    prior=[{"vendor_id": 0}, {"employee_id": "SAME", "on_hold": True}],
                    current=[{"vendor_id": 0, "credit_limit": 0, "on_hold": False}, {"vendor_id": "SAME", "on_hold": False}])
    by_kind = {row["kind"]: row for row in result["findings"]}
    assert by_kind["delta_new_master_record"]["record_key"] == "SAME"
    changed = by_kind["delta_sensitive_field_changed"]
    assert changed["record_key"] == "0"
    assert changed["changes"] == ["credit_limit: '' -> '0'", "on_hold: '' -> 'False'"]


def test_invalid_bank_reconciliation_date_leaves_other_treasury_rows_running(tmp_path: Path) -> None:
    result = _check(tmp_path, "treasury-audit", extra=("--as-of-date", "2026-04-15"),
                    brs_items=[
                        {"record_id": "BAD", "date": "invalid", "amount": "900"},
                        {"record_id": "OPEN", "date": "2026-01-01", "item_type": "cheque", "amount": "-400"},
                    ],
                    fx_open_items=[{"record_id": "FX", "fc_amount": 1, "closing_rate": 100, "booked_home_amount": 0}])
    assert {finding["kind"]: finding["excess_amount"] for finding in result["findings"]} == {
        "brs_stale_cheque_or_deposit": "400.00",
        "fx_revaluation_missing_or_mismatch": "100.00",
    }
    assert next(gap for gap in result["coverage_limitations"] if gap["kind"] == "brs_inputs_invalid")["count"] == 1


def test_zero_primary_fields_are_preserved_in_tax_payroll_and_credit(tmp_path: Path) -> None:
    payroll = _check(tmp_path, "payroll",
                     payroll_register=[{"employee_id": "E1", "net_pay": "900", "epf": "100", "overtime": "40", "jurisdiction": "IN"},
                                       {"employee_id": "E1", "net_pay": "50", "allowance": "50", "jurisdiction": "IN"}],
                     challans=[{"head": "epf", "amount": 0, "paid_amount": 100, "jurisdiction": "IN"}])
    assert [(row["kind"], row.get("excess_amount")) for row in payroll["findings"]] == [
        ("payroll_statutory_deduction_challan_mismatch", "100.00"),
    ]
    assert {Path(c["file"]).name for c in payroll["findings"][0]["citations"]} == {"payroll_register.json", "challans.json"}

    tax = _check(tmp_path, "tax-crossfile",
                 gstr3b=[{"rcm_tax_paid": 0, "table_3_1_d": 100, "rcm_itc_claimed": 100}])
    assert [(row["kind"], row["excess_amount"]) for row in tax["findings"]] == [("gst_rcm_3b_table_mismatch", "100.00")]

    credit = _check(tmp_path, "statutory-audit",
                    dp_inputs=[{"eligible_ar": 0, "receivables_under_90d": 2000, "cc_utilized": 500}])
    assert [(row["kind"], row["excess_amount"]) for row in credit["findings"]] == [("drawing_power_shortfall", "500.00")]


def test_statutory_rate_comparison_uses_only_dated_rows_through_cutoff(tmp_path: Path) -> None:
    result = _check(tmp_path, "statutory-audit", extra=("--as-of-date", "2026-03-15"), transactions=[
        {"record_id": "BASE", "date": "2026-03-01", "item_code": "A", "unit_price": 100},
        {"record_id": "IN-SCOPE", "date": "2026-03-15", "item_code": "A", "unit_price": 120,
         "qty": 5, "is_related_party": True},
        {"record_id": "FUTURE", "date": "2026-03-16", "item_code": "A", "unit_price": 500},
        {"record_id": "LOAN", "date": "2026-03-16", "txn_type": "loan_taken", "payment_mode": "cash", "amount": 25000},
    ])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["excess_amount"]) == ("rpt_arms_length_rate_deviation", "100.00")
    assert {item["record_id"] for item in finding["citations"]} == {"BASE", "IN-SCOPE"}
    assert result["input_summary"]["transactions_after_as_of"] == 2


def test_tds_rate_screen_respects_negative_certificate_flags_and_unmapped_sections(tmp_path: Path) -> None:
    result = _check(tmp_path, "tax-crossfile", books_tds=[
        {"tds_section": "194C", "gross_amount": 100000, "tds_deducted": 0, "cert_197": "no"},
        {"tds_section": "393", "gross_amount": 100000, "tds_deducted": 0},
    ])
    (finding,) = result["findings"]
    assert (finding["kind"], finding["status"], finding["excess_amount"]) == ("tds_short_deduction_by_section", "unexplained_anomaly", "1000.00")
    assert any(gap["kind"] == "tds_section_screen_unavailable" for gap in result["coverage_limitations"])

    rounded_screen = _check(tmp_path, "tax-crossfile", extra=("--tolerance", "0"), books_tds=[
        {"tds_section": "194C", "gross_amount": "100.10", "tds_deducted": "1.00"},
        {"tds_section": "194C", "gross_amount": "100.50", "tds_deducted": "1.00"},
    ])
    (finding,) = rounded_screen["findings"]
    assert finding["excess_amount"] == "0.01"
    assert "screening difference is 0.01" in finding["calculation"]
